"""Corte por estrategia registrado por el nodo al preparar la auditoría."""
from datetime import date, datetime
from typing import Any

from .live_audit_comment_links import comment_key
from .live_audit_core import _member_set_name, _member_strategy_id
from .live_audit_manual_pairs import real_pair_id


def strategy_exclusions(payload: dict[str, Any]) -> dict[str, date]:
    return {
        _member_strategy_id(member): date.fromisoformat(member["excluded_since"])
        for member in payload.get("selected_members") or [] if member.get("excluded_since")
    }


def exclusion_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "strategy": _member_strategy_id(member), "set_name": _member_set_name(member),
            "symbol": member.get("symbol"), "excluded_since": member["excluded_since"],
        }
        for member in payload.get("selected_members") or [] if member.get("excluded_since")
    ]


def current_exclusions(
    members: list[dict[str, Any]], portfolio_type: str,
) -> list[str]:
    """Las estrategias de esa variante que están excluidas ahora mismo.

    Mismo cruce que `LiveAuditReproduction.portfolioExclusions`, que es el que
    pinta el rojo en Análisis: sólo la variante del uso cuando hay varias.
    """
    variants = any(member.get("variant_key") for member in members)
    return sorted({
        _member_strategy_id(member) for member in members
        if member.get("excluded_since")
        and (not variants or member.get("variant_key") == portfolio_type)
    })


def member_in_period(member: dict[str, Any], start: datetime) -> bool:
    cutoff = member.get("excluded_since")
    return not cutoff or start.date() < date.fromisoformat(cutoff)


def before_exclusion(trade: dict[str, Any], strategy: str, exclusions: dict[str, date]) -> bool:
    cutoff = exclusions.get(strategy)
    stamp = trade.get("close_time") or trade.get("open_time")
    return cutoff is None or not isinstance(stamp, datetime) or stamp.date() < cutoff


def filter_excluded_reals(
    trades: list[dict[str, Any]], request: dict[str, Any], exclusions: dict[str, date],
    *, as_of: datetime | None = None,
) -> list[dict[str, Any]]:
    if not exclusions:
        return trades
    kept = []
    for trade in trades:
        rule = request["_real_attribution_by_ticket"].get(real_pair_id(trade))
        if rule is None:
            rule = request["_comment_links_by_comment"].get(comment_key(trade.get("comment"))) or {}
        strategy = str(rule.get("strategy") or trade.get("strategy") or "")
        stamp = as_of or trade.get("close_time") or trade.get("open_time")
        cutoff = exclusions.get(strategy)
        if cutoff is None or not isinstance(stamp, datetime) or stamp.date() < cutoff:
            kept.append(trade)
    return kept


def tester_trades_in_window(
    trades: list[dict[str, Any]], period_start: datetime, period_end: datetime,
) -> list[dict[str, Any]]:
    """Las operaciones del tester que pertenecen a la ventana auditada.

    El lado real son los cierres de la ventana más las posiciones abiertas al
    final; el lado tester tiene que ser lo mismo, o no se comparan las mismas
    operaciones. Con el reporte que ejecuta el propio nodo da igual -MT5 corre
    exactamente la ventana: en las 444 operaciones de las once ejecuciones
    guardadas en los tres agentes no había ni una fuera-, pero es lo que
    permite aprovechar un backtest **más
    ancho** que la ventana: el usuario no tiene que rehacerlo cada noche, basta
    con que cubra las fechas, porque al final se aterriza en operaciones.
    """
    kept = []
    for trade in trades:
        opened, closed = trade.get("open_time"), trade.get("close_time")
        if not isinstance(opened, datetime) or not isinstance(closed, datetime):
            continue
        closed_inside = period_start <= closed <= period_end
        open_at_end = opened <= period_end < closed
        if closed_inside or open_at_end:
            kept.append(trade)
    return kept
