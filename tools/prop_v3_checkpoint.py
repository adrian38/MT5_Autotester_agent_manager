"""Reproduce y continúa una cartera de fase 1 de V3 en el inventario OHLC vigente."""

import argparse
import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from mt5_manager.common import load_json, save_json
from mt5_manager.experiment.experiment_service import ExperimentCoordinator
from mt5_manager.live_audit.live_audit_settings import LiveAuditSettingsStore
from mt5_manager.portfolio.portfolio_service import PortfolioCoordinator
from mt5_manager.prop.prop_experiment_engine import SearchResult, evaluate, growth_builder, result_payload
from mt5_manager.prop.prop_experiment_periods import PHASE_ONE_FROM, PHASE_ONE_TO, completed_phase_one
from mt5_manager.prop.prop_experiment_reporting import attempt_analysis
from mt5_manager.prop.prop_experiment_resume_v3 import continue_v3_phase_one
from mt5_manager.prop.prop_experiment_service import PropExperimentCoordinator, normalize_settings
from mt5_manager.prop.prop_phase_one_acceptance import PHASE_ONE_CAMPAIGN, PHASE_ONE_MONTHS, phase_one_acceptance
from mt5_manager.prop.prop_profiles import profile


def read_checkpoint(document):
    settings = document.get("settings") or {}
    if not isinstance(settings, dict) or settings.get("engine_version") != "v3":
        raise ValueError("El punto de partida debe pertenecer a V3")
    if any(settings.get(key) != value for key, value in PHASE_ONE_CAMPAIGN.items()):
        raise ValueError("El punto de partida debe usar la campaña acordada de Hyper Growth")
    nodes = settings.get("source_nodes")
    if not isinstance(nodes, list) or not nodes or not all(isinstance(node, str) and node for node in nodes):
        raise ValueError("El punto de partida debe identificar los brókeres de la criba")
    phase = document.get("phase_one") or {}
    if not isinstance(phase, dict) or (phase.get("status"), phase.get("from"), phase.get("to")) != (
            "completed", PHASE_ONE_FROM, PHASE_ONE_TO):
        raise ValueError("El punto de partida debe identificar la ventana completa de fase 1")
    settings = normalize_settings(settings)
    allocations = {}
    rows = document.get("allocations")
    if not isinstance(rows, list) or not rows:
        raise ValueError("La cartera de partida está vacía o su formato es inválido")
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Cada estrategia necesita una clave y un número de unidades")
        key, units = row.get("key"), row.get("units")
        if not isinstance(key, str) or not key or key in allocations or type(units) is not int or units < 1:
            raise ValueError("La cartera requiere claves únicas y cantidades enteras positivas")
        allocations[key] = units
    return settings, allocations


def _copy_evidence(runtime, scratch):
    source = runtime / "prop_experiment_evidence.sqlite3"
    if source.is_file():
        with closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)) as live:
            with closing(sqlite3.connect(scratch / source.name)) as isolated:
                live.backup(isolated)


def _settings_path(config, field, runtime, filename):
    configured = config.get(field)
    if not configured:
        return runtime / filename
    return runtime.parent / Path(configured).expanduser()


@contextmanager
def eligible_pool(runtime, settings):
    config = load_json(runtime / "manager.docker.json")
    nodes = config["nodes"]
    with TemporaryDirectory(prefix="prop-v3-", dir=runtime) as workspace:
        scratch = Path(workspace)
        _copy_evidence(runtime, scratch)
        portfolio_settings = _settings_path(config, "portfolio_settings_file", runtime, "portfolio_settings.json")
        portfolios = PortfolioCoordinator(nodes, portfolio_settings)
        if settings["active_portfolios_only"]:
            audit = _settings_path(config, "live_audit_settings_file", runtime, "live_audit_settings.json")
            portfolios.live_audit_settings = LiveAuditSettingsStore(
                audit, scratch / "live_audit_credentials.json", scratch / "live_audit_credentials.key",
            )
        experiments = ExperimentCoordinator(nodes, scratch / "experiment_settings.json")
        coordinator = PropExperimentCoordinator(
            nodes, scratch / "prop_experiment_settings.json", experiments.readonly_source,
            portfolios.active_portfolio_members, lambda node: portfolios.settings_for(node, "full_history"),
        )
        if set(settings["source_nodes"]) - set(coordinator._allowed_nodes()):
            raise ValueError("La cartera incluye un bróker que no está disponible para esta fase 1")
        coordinator._note = lambda message: print(message, flush=True)
        entries, axis, *_ = coordinator._phase_one_pool(settings)
        yield {item.lab.key: item for item in entries}, axis


def replay(settings, allocations, pool, axis):
    missing = allocations.keys() - pool.keys()
    if missing:
        raise ValueError(f"Hay {len(missing)} estrategias de la cartera fuera del inventario elegible actual")
    selected = tuple(pool[key] for key in allocations)
    if any(item.position_events is None for item in selected):
        raise ValueError("Faltan posiciones intradía reproducibles en la cartera")
    program = profile(settings["profile_id"])
    capital, bankroll, fee = (settings[key] for key in ("capital", "bankroll_eur", "evaluation_fee_eur"))
    measured = evaluate(
        selected, allocations, axis, program, capital, 120, bankroll, fee,
        build_growth_series=growth_builder(selected), months=PHASE_ONE_MONTHS,
        approval_target=settings["monthly_approval_target"], require_feasible_margin=True,
    )
    return SearchResult(allocations, measured, selected, target_months=PHASE_ONE_MONTHS)


def checkpoint_payload(result, settings, axis):
    payload = result_payload(result, axis, settings["capital"])
    payload.update(
        kind="prop_v3_checkpoint", settings=settings,
        axis={"from": axis.days[0], "to": axis.days[-1], "days": axis.size},
        phase_one=completed_phase_one(),
        attempt_analysis=attempt_analysis(result, axis, profile(settings["profile_id"]), settings),
    )
    payload["phase_one"]["verdict"] = phase_one_acceptance(payload)
    return payload


def write_checkpoint(output, result, settings, axis, seed, proposal, *,
                     preserve_minimum=False, preserve_months=(), combine_observed=False):
    payload = checkpoint_payload(result, settings, axis)
    payload["continuation"] = {
        "seed": seed, "next_seed": seed + 1, "proposal": proposal, "preserve_minimum": preserve_minimum,
        "preserve_months": list(preserve_months),
        "combine_observed": combine_observed,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="prop-checkpoint-", dir=output.parent) as scratch:
        staged = Path(scratch) / output.name
        save_json(staged, payload)
        staged.replace(output)
    verdict = payload["phase_one"]["verdict"]
    print(json.dumps({"checkpoint": str(output), "proposal": proposal, "evaluation": payload["evaluation"],
                      "verdict": verdict}, ensure_ascii=False), flush=True)
    return verdict["accepted"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=Path("runtime"))
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--proposals", type=int, default=0, help="Propuestas para continuar tras reproducir la cartera")
    parser.add_argument("--seed", type=int, help="Semilla opcional para reproducir las propuestas")
    parser.add_argument("--preserve-monthly-minimum", action=argparse.BooleanOptionalAction,
                        help="Conserva el mínimo mensual de cada cartera guardada durante la continuación")
    parser.add_argument("--preserve-months", nargs="*", metavar="AAAA-MM",
                        help="Conserva las aprobaciones de esos meses completos. Sin valores, quita la selección guardada")
    parser.add_argument("--combine-observed", action=argparse.BooleanOptionalAction,
                        help="Prueba conjuntamente ajustes que ya mejoraron algún mes en la simulación")
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if output.parent == args.runtime.resolve() and output.name.lower().startswith("prop_experiment_"):
        parser.error("Usa un archivo independiente para el punto de continuación")
    if args.proposals < 0:
        parser.error("El número de propuestas debe ser mayor o igual que cero")
    document = load_json(args.checkpoint)
    settings, allocations = read_checkpoint(document)
    stored = document.get("continuation")
    continuation = stored if isinstance(stored, dict) else {}
    saved_seed = continuation.get("next_seed")
    seed = args.seed if args.seed is not None else saved_seed if type(saved_seed) is int else 1
    preserve_minimum = args.preserve_monthly_minimum
    if preserve_minimum is None:
        preserve_minimum = continuation.get("preserve_minimum") is True
    months = args.preserve_months if args.preserve_months is not None else continuation.get("preserve_months", [])
    if not isinstance(months, list) or any(month not in PHASE_ONE_MONTHS for month in months):
        parser.error("--preserve-months requiere meses completos de fase 1 en formato AAAA-MM")
    preserve_months = tuple(dict.fromkeys(months))
    combine_observed = args.combine_observed
    if combine_observed is None:
        combine_observed = continuation.get("combine_observed") is True
    with eligible_pool(args.runtime, settings) as (pool, axis):
        result = replay(settings, allocations, pool, axis)

        def persist(candidate, proposal):
            return write_checkpoint(output, candidate, settings, axis, seed, proposal,
                                    preserve_minimum=preserve_minimum, preserve_months=preserve_months,
                                    combine_observed=combine_observed)

        accepted = persist(result, 0)
        if args.proposals and not accepted:
            started = perf_counter()
            best, compared = continue_v3_phase_one(result, pool, axis, settings, args.proposals, seed, persist,
                                                   preserve_minimum=preserve_minimum, preserve_months=preserve_months,
                                                   combine_observed=combine_observed)
            print(json.dumps({"compared": compared, "passed": best.evaluation.passed,
                              "seconds": round(perf_counter() - started, 2)}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
