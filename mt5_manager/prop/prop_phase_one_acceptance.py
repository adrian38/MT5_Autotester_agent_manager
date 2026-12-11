"""Aceptación de la fase 1 a partir del informe de la campaña OHLC."""

from math import isclose, isfinite

from .prop_campaign_clock import PHASE_ONE_CAMPAIGN_CLOCK
from .prop_execution import destination_contract
from .prop_experiment_periods import (
    PHASE_ONE_FIRST_DAY, PHASE_ONE_FROM, PHASE_ONE_HANDOFF, PHASE_ONE_LAST_DAY, PHASE_ONE_TO,
)
from .prop_monthly_target import MONTHLY_APPROVAL_TARGET, target_months


PHASE_ONE_CAMPAIGN = {
    "profile_id": "the5ers-growth", "capital": 5000.0, "bankroll_eur": 1000.0, "evaluation_fee_eur": 52.0,
}
PHASE_ONE_MONTHS = target_months((PHASE_ONE_FROM, PHASE_ONE_TO))


def _executable_allocation(row):
    contract = destination_contract(row.get("symbol") or "")
    if not contract or row.get("prop_contract_size") != contract.volume.contract:
        return False
    lot, source_lot, source_contract = (row.get(key) for key in ("lot", "source_lot", "source_contract_size"))
    if not all(isinstance(value, (int, float)) and isfinite(value) and value > 0
               for value in (lot, source_lot, source_contract)):
        return False
    steps = lot / contract.volume.step
    return (
        row.get("prop_leverage") == contract.leverage
        and lot >= contract.volume.minimum and isclose(steps, round(steps), rel_tol=0, abs_tol=1e-8)
        and isclose(lot * contract.volume.contract, source_lot * source_contract, rel_tol=1e-8)
    )


def _funded_month(row):
    spent, started = row.get("spent_eur"), row.get("started")
    return (
        isinstance(spent, (float, int))
        and type(started) is int and started >= 0
        and 0 <= spent <= PHASE_ONE_CAMPAIGN["bankroll_eur"]
        and isclose(spent, started * PHASE_ONE_CAMPAIGN["evaluation_fee_eur"], abs_tol=1e-9)
    )


def phase_one_acceptance(result):
    settings = result.get("settings") or {}
    target = settings.get("monthly_approval_target", MONTHLY_APPROVAL_TARGET)
    analysis = result.get("attempt_analysis") or {}
    rows = analysis.get("monthly") or ()
    months = {row.get("month"): row for row in rows}
    under_target, missing = [], []
    for month in PHASE_ONE_MONTHS:
        passed = months.get(month, {}).get("passed")
        if type(passed) is not int or passed < 0:
            missing.append(month)
        elif passed < target:
            under_target.append({"month": month, "passed": passed})

    reasons = []
    if missing:
        reasons.append("Falta evidencia de aprobaciones en meses completos de la fase 1.")
    if under_target:
        reasons.append(f"{len(under_target)} meses completos quedaron por debajo de {target} aprobaciones.")
    phase = result.get("phase_one") or {}
    axis = result.get("axis") or {}
    if ((phase.get("status"), phase.get("from"), phase.get("to")) != ("completed", PHASE_ONE_FROM, PHASE_ONE_TO)
            or (axis.get("from"), axis.get("to")) != (PHASE_ONE_FIRST_DAY, PHASE_ONE_LAST_DAY)):
        reasons.append("Falta la ventana OHLC OOS acordada para la fase 1.")
    if any(settings.get(key) != value for key, value in PHASE_ONE_CAMPAIGN.items()):
        reasons.append("La campaña exige Hyper Growth, 5.000 € de capital, 1.000 € al mes y 52 € por prueba.")
    if any(not _funded_month(row) for row in rows):
        reasons.append("El informe contiene meses sin gasto acreditado o por encima del presupuesto.")
    execution = analysis.get("execution") or {}
    audit = execution.get("margin_events") or {}
    free = execution.get("minimum_free_margin")
    if (execution.get("margin_rejections") != 0 or not isinstance(free, (int, float))
            or not isfinite(free) or free < -1e-9
            or not all(audit.get(event) for event in ("peak_used", "minimum_free"))):
        reasons.append("Falta margen intradía acreditado para todas las aperturas o hubo rechazos por margen.")
    allocations = result.get("allocations") or ()
    if not allocations or not all(_executable_allocation(row) for row in allocations):
        reasons.append("Hay exposiciones o lotes sin equivalencia ejecutable con el apalancamiento acordado.")
    if (phase.get("clock") != PHASE_ONE_CAMPAIGN_CLOCK
            and any(str(row.get("origin", "")).strip().upper() == "ROBOFOREX" for row in allocations)):
        reasons.append("Repite la fase 1 con los horarios OHLC de RoboForex alineados.")
    if phase.get("handoff") != PHASE_ONE_HANDOFF:
        reasons.append("Repite la fase 1 para verificar las aperturas pendientes al activar la cuenta siguiente.")
    return {
        "accepted": not reasons, "target": target, "complete_months": len(PHASE_ONE_MONTHS),
        "months_at_target": len(PHASE_ONE_MONTHS) - len(under_target) - len(missing),
        "months_below_target": under_target, "months_missing": missing, "reasons": reasons,
    }
