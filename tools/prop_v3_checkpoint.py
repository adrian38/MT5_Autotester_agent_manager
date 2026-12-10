"""Reproduce una cartera de fase 1 de V3 en el inventario OHLC vigente."""

import argparse
import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from mt5_manager.common import load_json, save_json
from mt5_manager.experiment.experiment_service import ExperimentCoordinator
from mt5_manager.portfolio.portfolio_service import PortfolioCoordinator
from mt5_manager.prop.prop_experiment_engine import SearchResult, evaluate, growth_builder, result_payload
from mt5_manager.prop.prop_experiment_periods import PHASE_ONE_FROM, PHASE_ONE_TO
from mt5_manager.prop.prop_experiment_reporting import attempt_analysis
from mt5_manager.prop.prop_experiment_service import PropExperimentCoordinator, normalize_settings
from mt5_manager.prop.prop_phase_one_acceptance import PHASE_ONE_CAMPAIGN, PHASE_ONE_MONTHS, phase_one_acceptance
from mt5_manager.prop.prop_profiles import profile


def read_checkpoint(document):
    settings = document.get("settings") or {}
    if not isinstance(settings, dict) or settings.get("engine_version") != "v3":
        raise ValueError("El punto de partida debe pertenecer a V3")
    if any(settings.get(key) != value for key, value in PHASE_ONE_CAMPAIGN.items()):
        raise ValueError("El punto de partida debe usar la campaña acordada de Hyper Growth")
    if not settings.get("source_nodes"):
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


@contextmanager
def eligible_pool(runtime, settings):
    nodes = load_json(runtime / "manager.docker.json")["nodes"]
    with TemporaryDirectory(prefix="prop-v3-", dir=runtime) as workspace:
        scratch = Path(workspace)
        _copy_evidence(runtime, scratch)
        portfolios = PortfolioCoordinator(nodes, runtime / "portfolio_settings.json")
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
        phase_one={"status": "completed", "from": PHASE_ONE_FROM, "to": PHASE_ONE_TO},
        attempt_analysis=attempt_analysis(result, axis, profile(settings["profile_id"]), settings),
    )
    payload["phase_one"]["verdict"] = phase_one_acceptance(payload)
    return payload


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=Path("runtime"))
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if output.parent == args.runtime.resolve() and output.name.lower().startswith("prop_experiment_"):
        parser.error("Usa un archivo independiente para el punto de continuación")
    settings, allocations = read_checkpoint(load_json(args.checkpoint))
    with eligible_pool(args.runtime, settings) as (pool, axis):
        result = replay(settings, allocations, pool, axis)
        payload = checkpoint_payload(result, settings, axis)
    save_json(args.output, payload)
    print(json.dumps({"checkpoint": str(args.output), "evaluation": payload["evaluation"],
                      "verdict": payload["phase_one"]["verdict"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
