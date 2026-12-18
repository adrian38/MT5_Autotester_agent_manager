"""Posiciones observadas en los informes del sondeo de cuentas."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from portfolio_manager.mt5_account_history import read_native_account_history_bytes

from .live_account_mt4_report import is_mt4_report, raw_deals_from_mt4
from .live_account_series import as_utc, is_market_movement


def report_operations(contents: bytes) -> dict[str, list[dict[str, Any]]]:
    if is_mt4_report(contents):
        return {"closed": [
            {
                "position_id": deal.ticket, "symbol": deal.symbol,
                "side": deal.trade_type, "volume": deal.volume,
                "close_time": as_utc(deal.timestamp).isoformat(),
                "profit": deal.net_profit, "comment": deal.comment,
            }
            for deal in raw_deals_from_mt4(contents) if is_market_movement(deal)
        ]}
    history = read_native_account_history_bytes(
        contents, datetime.min.replace(tzinfo=timezone.utc),
        datetime.max.replace(tzinfo=timezone.utc),
    )
    return {
        "closed": [_operation(row) for row in history.closed],
        "open": [_operation(row) for row in history.open_at_end],
    }


def _operation(position: dict[str, Any]) -> dict[str, Any]:
    row = {key: position[key] for key in ("symbol", "side", "volume", "comment")}
    row["position_id"] = str(position["position_id"])
    row["open_time"] = position["open_time"].isoformat()
    if "close_time" in position:
        row["close_time"] = position["close_time"].isoformat()
        row["profit"] = position["profit"]
    return row


def merge_operations(
    stored: dict[str, Any], fresh: dict[str, list[dict[str, Any]]] | None,
    start: str, end: str, maximum: int,
) -> dict[str, Any]:
    previous = stored.get("operations") or {}
    if fresh is None:
        return previous
    before = previous.get("closed", [])
    known = {
        row["position_id"]: row["comment"]
        for row in [*before, *previous.get("open", [])] if row.get("comment")
    }

    def inside(row: dict[str, Any]) -> bool:
        return not start or start <= row["close_time"][:10] <= (end or "9999-12-31")

    def with_comment(row: dict[str, Any]) -> dict[str, Any]:
        return {**row, "comment": row["comment"] or known.get(row["position_id"], "")}

    arrived = {row["position_id"]: with_comment(row) for row in fresh["closed"] if inside(row)}
    if arrived:
        kept = {row["position_id"]: row for row in before if not inside(row)}
        kept.update(arrived)
        before = sorted(kept.values(), key=lambda row: row["close_time"])[-maximum:]
    return {
        "closed": before,
        "open": [with_comment(row) for row in fresh.get("open", [])],
        "open_available": "open" in fresh,
    }
