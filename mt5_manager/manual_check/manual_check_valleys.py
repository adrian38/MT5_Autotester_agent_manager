"""¿El valle más hondo del periodo nuevo supera alguno de los tres del histórico?

Petición del usuario (2026-12-21): en «Análisis manual», comparar el valle más
grande de la comprobación con los tres valles más hondos que la estrategia
tuvo en su histórico.

- **El histórico es el mismo que usa el Auditor real** para su aviso de valle
  (`live_audit_valleys._reports` y `_measure`): Base + Robustez OOS unidos en
  una sola curva, o el continuo si la estrategia sólo tiene ése, o el informe
  manual en un portafolio manual. Dos pantallas que miden «el valle histórico»
  con reglas distintas acabarían dando dos cifras para la misma estrategia.
- **El valle del periodo es el del informe, sin reescalar**: coincide con su
  «Reducción máxima del balance». El histórico se lleva al **volumen que de
  verdad operó la comprobación** (`beneficio / volumen × volumen operado`), no
  al lote pedido: en TESLA+ se pide 0,01 y el tester opera 1,00, su mínimo, y
  reescalar a 0,01 enseñaba un valle de 0,18 junto a una reducción de 17,84.
- Un valle es la caída del PnL cerrado acumulado desde un máximo hasta que lo
  recupera (`portfolio_curve_math.deepest_valleys`).
- Lo que no se puede medir se dice (`history.available = False` y su motivo),
  no se compara contra cero.
"""
from __future__ import annotations

import math
import sqlite3
from collections import Counter
from typing import Any

from ..common import safe_float
from ..portfolio.portfolio_curve_math import deepest_valleys
from ..portfolio.portfolio_history_detail import HISTORY_STAGES


TOP_HISTORICAL = 3
"""Cuántos valles del histórico se comparan, que es lo que pidió el usuario."""

_READ_ERRORS = (KeyError, OSError, SyntaxError, TypeError, ValueError, sqlite3.Error)


def closed_trades(report: Any) -> list[tuple[Any, float]]:
    """`(cierre, beneficio)` de cada operación cerrada, tal cual el informe."""
    trades = []
    for trade in report.trades:
        closed_at = getattr(trade, "close_time", None)
        profit = float(getattr(trade, "profit_loss", 0.0) or 0.0)
        if closed_at is not None and math.isfinite(profit):
            trades.append((closed_at, profit))
    trades.sort(key=lambda item: item[0])
    return trades


def traded_volume(report: Any) -> float | None:
    """El volumen más repetido de la corrida: el lote que operó de verdad."""
    sizes = [
        round(size, 2) for size in (
            safe_float(getattr(trade, "size", None), math.nan) for trade in report.trades
        )
        if math.isfinite(size) and size > 0
    ]
    return Counter(sizes).most_common(1)[0][0] if sizes else None


def period_valley(report: Any) -> dict[str, Any]:
    """El valle más hondo de la corrida, todavía sin comparar."""
    valleys = deepest_valleys(closed_trades(report), [], limit=1)
    worst = valleys[0] if valleys else {}
    return {
        "depth": float(worst.get("depth", 0.0)),
        "started_at": worst.get("started_at", ""),
        "trough_at": worst.get("trough_at", ""),
        "recovered_at": worst.get("recovered_at", ""),
    }


def compare(depth: float, historical: list[float]) -> dict[str, Any]:
    """Qué valles del histórico supera y en qué puesto quedaría entre ellos.

    `position` 1 es «el más hondo que ha tenido nunca»; `len(historical) + 1`
    es que no supera ninguno.
    """
    ranked = sorted((float(value) for value in historical), reverse=True)[:TOP_HISTORICAL]
    exceeds = [depth > value for value in ranked]
    return {
        "historical": ranked,
        "exceeds": exceeds,
        "exceeds_any": any(exceeds),
        "position": 1 + sum(value >= depth for value in ranked),
    }


def _member_for(members: list[dict[str, Any]], strategy: dict[str, Any]) -> dict[str, Any] | None:
    candidate = str(strategy.get("candidate_id") or "")
    set_name = str(strategy.get("set_name") or "")
    if candidate:
        for member in members:
            if str(member.get("candidate_id") or "") == candidate:
                return member
    for member in members:
        if set_name and str(member.get("set_name") or "") == set_name:
            return member
    return None


def _from_runs(strategy: dict[str, Any], key: str) -> Any:
    for model in (strategy.get("models") or {}).values():
        if model.get("available") and model.get(key):
            return model[key]
    return None


def _saved_members(source: Any, portfolio_id: int, scope: str) -> tuple[list[dict[str, Any]], bool]:
    """Los miembros del portafolio, o ninguno si ya no se puede leer.

    La comprobación sobrevive al portafolio: el #113 de AXI se borró y su
    comprobación del 2026-11-20 sigue en disco. Sin portafolio, el histórico de
    cada estrategia se busca por su candidato en la memoria del agente.
    """
    try:
        detail = source.saved_portfolio_detail(portfolio_id, scope)["portfolio"]
    except _READ_ERRORS:
        return [], False
    return list(detail.get("members") or []), bool(detail.get("manual_portfolio"))


def _orphan(strategy: dict[str, Any]) -> dict[str, Any]:
    """Un miembro hecho con lo que la comprobación apuntó de la estrategia."""
    return {
        key: str(strategy.get(key) or "")
        for key in ("candidate_id", "set_name", "set_path")
    }


def _histories(source: Any, members: list[dict[str, Any]], manual: bool) -> dict[str, Any]:
    # Import tardío: `live_audit` importa del paquete `portfolio`, y este
    # módulo lo carga el coordinador de portafolios al arrancar.
    from ..live_audit.live_audit_core import _member_strategy_id
    from ..live_audit.live_audit_degradation import read_histories

    candidates = [
        _member_strategy_id(member) for member in members
        if not any(member.get(key) for key, _label in HISTORY_STAGES)
        and not member.get("full_history_report_path")
    ]
    if manual or not candidates:
        return {}
    try:
        return read_histories(source, candidates)
    except _READ_ERRORS:
        return {}


def _measure_member(source, member, portfolio_id, manual, histories, lot, currency) -> dict[str, Any]:
    from ..live_audit.live_audit_valleys import _measure, _reports

    paths = _reports(source, member, portfolio_id, manual, histories)
    row = _measure(paths, lot, currency, {})
    row["reports"] = [path.name for path in paths]
    return row


def _history_row(row: dict[str, Any], lot: float) -> dict[str, Any]:
    reports = row.get("reports", [])
    if row.get("missing_rate"):
        return {
            "available": False, "reports": reports,
            "reason": f"Su histórico está en {row['missing_rate']} y la comprobación en otra divisa",
        }
    if not row.get("depths"):
        return {
            "available": False, "reports": reports,
            "reason": "No tiene informe histórico con operaciones cerradas",
        }
    return {"available": True, "depths": row["depths"], "reports": reports, "lot": lot}


def attach_history(result: dict[str, Any], source: Any) -> dict[str, Any]:
    """Añade a cada estrategia su top 3 histórico y lo compara con cada corrida."""
    strategies = result.get("strategies") or []
    requested_lot = safe_float(result.get("lot"), 0.0)
    portfolio_id = int(result.get("portfolio_id") or 0)
    saved, manual = _saved_members(source, portfolio_id, str(result.get("scope") or ""))
    found = [_member_for(saved, strategy) for strategy in strategies]
    members = [member or _orphan(strategy) for member, strategy in zip(found, strategies)]
    histories = _histories(source, members, manual)
    for strategy, member, saved_member in zip(strategies, members, found):
        # Excluir desde el análisis lo apunta al portafolio sólo si sigue en él.
        strategy["in_portfolio"] = saved_member is not None
        lot = safe_float(_from_runs(strategy, "volume"), requested_lot)
        currency = str(_from_runs(strategy, "currency") or "").upper()
        try:
            history = _history_row(_measure_member(
                source, member, portfolio_id, manual, histories, lot, currency,
            ), lot)
        except _READ_ERRORS as exc:
            history = {"available": False, "reason": f"No se pudo leer su histórico: {exc}"}
        strategy["history_valleys"] = history
        for model in (strategy.get("models") or {}).values():
            valley = model.get("valley")
            if valley is not None and history["available"]:
                valley.update(compare(valley["depth"], history["depths"]))
    return result
