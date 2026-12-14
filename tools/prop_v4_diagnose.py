"""Reproduce dos carteras de Prop y mide sus ciclos con el margen histórico y el vigente."""

import argparse
from dataclasses import replace
from pathlib import Path

from mt5_manager.common import load_json, save_json
from mt5_manager.prop.prop_experiment_engine import SearchResult, evaluate, result_payload
from mt5_manager.prop.prop_experiment_periods import completed_phase_one
from mt5_manager.prop.prop_experiment_reporting import attempt_analysis
from mt5_manager.prop.prop_minute_diagnostics import MinuteDiagnostics, load_minute_closes, weak_months
from mt5_manager.prop.prop_phase_one_acceptance import PHASE_ONE_MONTHS, phase_one_acceptance
from mt5_manager.prop.prop_profiles import profile
from tools.prop_v3_checkpoint import eligible_pool, read_checkpoint


def _at_leverage(item, leverage):
    if item.prop_contract.leverage == leverage:
        return item
    ratio = item.prop_contract.leverage / leverage
    positions = {}
    events = {}
    for day, rows in item.position_events.items():
        scaled = []
        for event in rows:
            position = event.position
            if position not in positions:
                positions[position] = replace(position, leverage=leverage)
            scaled.append(replace(event, position=positions[position]))
        events[day] = tuple(scaled)
    return replace(item, position_events=events, prop_contract=replace(item.prop_contract, leverage=leverage),
                   margin_by_day=tuple(value * ratio for value in item.margin_by_day),
                   lab=replace(item.lab, margin_per_unit=item.lab.margin_per_unit * ratio))


def _frozen_portfolio(document, pool, historical_leverage):
    rows = document["allocations"]
    missing = {row["key"] for row in rows} - pool.keys()
    if missing:
        raise ValueError(f"Faltan {len(missing)} estrategias de la cartera en el inventario elegible")
    selected = []
    for row in rows:
        item = pool[row["key"]]
        units = row["units"]
        lots = round(item.lot_per_unit * units, 8), round(item.source_lot_per_unit * units, 8)
        if lots != (row["lot"], row["source_lot"]):
            raise ValueError(f"Cambió la equivalencia del lote de {row['key']}")
        if historical_leverage:
            item = _at_leverage(item, row["prop_leverage"])
        selected.append(item)
    return tuple(selected)


def diagnose(document, pool, axis, settings, *, historical_leverage, closes=None, months=()):
    selected = _frozen_portfolio(document, pool, historical_leverage)
    allocations = {row["key"]: row["units"] for row in document["allocations"]}
    program = profile(settings["profile_id"])
    measured = evaluate(
        selected, allocations, axis, program, settings["capital"], 120,
        settings["bankroll_eur"], settings["evaluation_fee_eur"],
        months=PHASE_ONE_MONTHS, approval_target=settings["monthly_approval_target"],
    )
    result = SearchResult(allocations, measured, selected, target_months=PHASE_ONE_MONTHS)
    if closes is not None and not months:
        months = weak_months(measured, PHASE_ONE_MONTHS)
    minute_audit = MinuteDiagnostics(closes, selected, months) if closes is not None else None
    payload = result_payload(result, axis, settings["capital"])
    payload.update(
        axis={"from": axis.days[0], "to": axis.days[-1], "days": axis.size},
        settings=settings, phase_one=completed_phase_one(),
        attempt_analysis=attempt_analysis(result, axis, program, settings, minute_audit=minute_audit),
    )
    if not historical_leverage:
        payload["phase_one"]["verdict"] = phase_one_acceptance(payload)
    return payload


def _run(args, documents, settings):
    comparisons = []
    closes = load_minute_closes(args.m1, args.month or ()) if args.m1 else None
    with eligible_pool(args.runtime, settings) as (pool, axis):
        for path, document in zip(args.checkpoints, documents):
            print(f"{path.name} · reproduciendo {len(document['allocations'])} estrategias", flush=True)
            options = {"closes": closes, "months": args.month or ()}
            comparisons.append({
                "checkpoint": path.name, "historical": diagnose(document, pool, axis, settings,
                                                                 historical_leverage=True, **options),
                "current": diagnose(document, pool, axis, settings, historical_leverage=False, **options),
            })
        return {"engine": "v4", "inventory": len(pool), "comparisons": comparisons}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=Path("runtime"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--m1", type=Path, help="CSV de cierres M1 ya alineados al reloj de fase 1")
    parser.add_argument("--month", action="append", choices=PHASE_ONE_MONTHS,
                        help="Mes completo para el contraste M1. Por defecto, diciembre y los cuatro más flojos")
    parser.add_argument("checkpoints", type=Path, nargs=2)
    args = parser.parse_args(argv)
    output = args.output.resolve()
    protected = {path.resolve() for path in args.checkpoints}
    if output in protected or output.name.casefold().startswith("prop_experiment_"):
        parser.error("Usa una salida independiente de la configuración, del resultado y de los puntos guardados")
    documents = [load_json(path) for path in args.checkpoints]
    original = [read_checkpoint(document)[0] for document in documents]
    if original[0] != original[1]:
        parser.error("Las dos carteras deben usar la misma configuración")
    settings = {**original[0], "engine_version": "v4"}
    save_json(output, _run(args, documents, settings))
    print(output, flush=True)


if __name__ == "__main__":
    main()
