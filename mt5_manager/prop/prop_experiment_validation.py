"""Validación MT5 OHLC/Every Tick del Portafolio Prop congelado."""

from __future__ import annotations

import time
from collections import defaultdict
from threading import Event
from typing import Any, Callable

from ..manual_check import manual_check_analysis
from .prop_experiment_periods import PHASE_TWO_FROM, PHASE_TWO_TO


NodeRequest = Callable[[str, str, str, dict[str, Any] | None], tuple[int, Any]]
TERMINAL_STATUSES = {"completed", "failed", "stopped", "cancelled", "interrupted", "unknown_after_restart"}


class PropExperimentCancelled(RuntimeError):
    """El usuario detuvo el cálculo prop."""


def _validation_groups(result: dict[str, Any]) -> list[tuple[str, float, list[dict[str, Any]]]]:
    """Agrupa por broker y lote equivalente de origen, que es el que ejecuta MT5."""
    grouped: dict[tuple[str, float], list[dict[str, Any]]] = defaultdict(list)
    for row in result.get("allocations") or []:
        node_id = str(row.get("origin_node") or "")
        lot = round(float(row.get("source_lot", row.get("lot")) or 0.0), 8)
        if not node_id or lot <= 0:
            raise ValueError("El Portafolio Prop contiene una estrategia sin broker o lote")
        grouped[(node_id, lot)].append({
            "set_path": str(row.get("set_path") or ""),
            "set_name": str(row.get("set_id") or ""),
            "symbol": str(row.get("symbol") or ""),
            "timeframe": str(row.get("timeframe") or ""),
            "candidate_id": str(row.get("key") or ""),
        })
    return [
        (node_id, lot, strategies)
        for (node_id, lot), strategies in sorted(grouped.items())
    ]


def _request(lot: float, strategies: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        # El runtime sólo exige un identificador positivo; esta comprobación no
        # guarda ni modifica un portafolio UBS.
        "portfolio_id": 1, "scope": "full_history",
        "portfolio_label": "Portafolio Prop",
        "from_date": PHASE_TWO_FROM.replace("-", "."), "to_date": PHASE_TWO_TO.replace("-", "."),
        "models": ["ohlc", "tick"], "use_multiterminal": True,
        "lot": lot, "retries": 3, "strategies": strategies,
    }


def _check_state(
    node_id: str, check_id: str, node_request: NodeRequest,
) -> dict[str, Any] | None:
    status, payload = node_request(node_id, "GET", "/api/v1/status", None)
    if status != 200 or not isinstance(payload, dict):
        raise ValueError(f"{node_id}: no se pudo leer el estado de la validación")
    job = payload.get("job") or {}
    request = job.get("request") or {}
    return job if job.get("job_type") == "manual_check" and request.get("check_id") == check_id else None


def _stop_check(node_id: str, check_id: str, node_request: NodeRequest, poll_seconds: float) -> None:
    status, value = node_request(
        node_id, "POST", "/api/v1/jobs/manual-check/stop", {"check_id": check_id},
    )
    if status not in {200, 202}:
        detail = value.get("error") if isinstance(value, dict) else value
        raise ValueError(f"{node_id}: no se pudo detener {check_id}: {detail}")
    while True:
        job = _check_state(node_id, check_id, node_request)
        if job is None or job.get("status") in TERMINAL_STATUSES:
            raise PropExperimentCancelled("Experimento detenido")
        time.sleep(poll_seconds)


def _wait_for_check(
    node_id: str, check_id: str, node_request: NodeRequest, cancel: Event, poll_seconds: float,
) -> dict[str, Any]:
    while True:
        if cancel.is_set():
            _stop_check(node_id, check_id, node_request, poll_seconds)
        job = _check_state(node_id, check_id, node_request)
        if job is None:
            raise ValueError(f"{node_id}: el agente ya no publica la validación {check_id}")
        if job.get("status") in TERMINAL_STATUSES:
            return job
        cancel.wait(poll_seconds)


def validate_portfolio(
    result: dict[str, Any], source_factory: Callable[[str], Any],
    node_request: NodeRequest, checkpoint: Callable[[str], None],
    *, cancel: Event, poll_seconds: float = 2.0,
) -> dict[str, Any]:
    """Ejecuta los dos modelos y devuelve sus curvas por estrategia."""
    groups = _validation_groups(result)
    if not groups:
        raise ValueError("El Portafolio Prop no contiene estrategias validables")
    checks: list[dict[str, Any]] = []
    for index, (node_id, lot, strategies) in enumerate(groups, 1):
        checkpoint(
            f"Fase 2 · lote {index}/{len(groups)} · {node_id} · "
            f"{lot:.2f} lotes · {len(strategies)} estrategia(s)"
        )
        status, response = node_request(
            node_id, "POST", "/api/v1/jobs/manual-check/run-now", _request(lot, strategies),
        )
        if status not in {200, 201, 202} or not isinstance(response, dict):
            detail = response.get("error") if isinstance(response, dict) else response
            raise ValueError(f"{node_id}: no se pudo iniciar la validación: {detail}")
        check_id = str((response.get("request") or {}).get("check_id") or "")
        if not check_id:
            raise ValueError(f"{node_id}: el agente aceptó la validación pero no publicó su identificador")
        job = _wait_for_check(node_id, check_id, node_request, cancel, poll_seconds)
        checkpoint(f"Fase 2 · {node_id} · leyendo informes de {check_id}")
        source = source_factory(node_id)
        analysis = manual_check_analysis.analysis(source.project, check_id)
        checks.append({
            "node_id": node_id, "lot": lot, "check_id": check_id,
            "status": str(job.get("status") or ""),
            "error": job.get("error"), "analysis": analysis,
        })
    return {
        "status": "completed", "from": PHASE_TWO_FROM, "to": PHASE_TWO_TO,
        "checks": checks,
        "failed_checks": sum(1 for item in checks if item["status"] != "completed"),
    }
