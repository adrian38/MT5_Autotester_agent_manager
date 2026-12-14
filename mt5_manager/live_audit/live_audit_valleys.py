"""Valles del backtest al lote con el que se guardó la estrategia."""
from __future__ import annotations

import math
import sqlite3
from pathlib import Path
from typing import Any

from ..common import safe_float, safe_int
from ..live_account.live_account_schedule import convert
from ..portfolio.portfolio_curve_math import deepest_valleys
from ..portfolio.portfolio_history_detail import HISTORY_STAGES, _report_path
from ..portfolio.portfolio_manual_reports import report_for_set
from ..portfolio.portfolio_report_cache import cached_report
from .live_audit_archive import composite
from .live_audit_core import _member_set_name, _member_strategy_id
from .live_audit_degradation import read_histories
from .live_audit_schedule import parse_timestamp


def tester_valley(trades: list[dict[str, Any]], historical: dict[str, Any]) -> dict[str, Any]:
    """Mide los cierres auditados al mismo lote fijo que el backtest."""
    lot = historical.get("lot")
    depths = historical.get("depths")
    result = {
        "lot": lot, "historical_depths": depths, "depth": None, "net": None,
        "trough_at": None, "exceeded": False,
    }
    if not lot or not trades:
        return result
    scaled = []
    for trade in trades:
        closed_at = parse_timestamp(trade.get("close_time"))
        volume = safe_float(trade.get("volume"), math.nan)
        profit = safe_float(trade.get("profit"), math.nan)
        if closed_at is None or not math.isfinite(volume) or volume <= 0 or not math.isfinite(profit):
            return result
        scaled.append((closed_at, profit / volume * lot))
    scaled.sort(key=lambda item: item[0])
    valleys = deepest_valleys(scaled, [], limit=1)
    worst = valleys[0] if valleys else {}
    depth = worst.get("depth", 0.0)
    return {
        **result, "depth": depth, "net": round(math.fsum(profit for _, profit in scaled), 2),
        "trough_at": worst.get("trough_at"),
        "exceeded": depths is not None and depth > max(depths, default=0.0),
    }


def _reports(source, member, portfolio_id, manual, histories):
    if manual:
        path = report_for_set(
            source.project, _member_set_name(member), portfolio_id,
            market_expert=member.get("market_expert") or "",
        )
        return [path] if path else []
    stages = [_report_path(source, member.get(key)) for key, _label in HISTORY_STAGES]
    if all(stages):
        return stages
    continuous = _report_path(source, member.get("full_history_report_path"))
    if continuous:
        return [continuous]
    if any(member.get(key) for key, _label in HISTORY_STAGES):
        return []
    history = histories.get(_member_strategy_id(member))
    path = _report_path(source, history.report_path) if history else None
    return [path] if path else []


def _currency_factor(source: str, target: str, settings: dict[str, Any]) -> float | None:
    if not source or source == target:
        return 1.0
    source_rate = convert(1.0, source, settings)
    target_rate = convert(1.0, target, settings)
    return source_rate / target_rate if source_rate and target_rate else None


def _measure(paths: list[Path], lot: float, currency: str, settings: dict[str, Any]) -> dict:
    row: dict[str, Any] = {"lot": lot or None, "depths": None}
    if not lot or not paths:
        return row
    trades = []
    for path in paths:
        report = cached_report(path)
        factor = _currency_factor(report.currency, currency, settings)
        if factor is None:
            return {**row, "missing_rate": report.currency}
        trades.extend(
            (trade.close_time, trade.profit_loss / trade.size * lot * factor)
            for trade in report.trades if trade.close_time is not None and trade.size > 0
        )
    if trades:
        trades.sort(key=lambda trade: trade[0])
        row["depths"] = [valley["depth"] for valley in deepest_valleys(trades, [], limit=3)]
    return row


def portfolio_valleys(source, result: dict[str, Any], settings: dict[str, Any]) -> dict:
    """Umbrales por candidato y .set de la variante auditada."""
    portfolio_id = safe_int(result.get("portfolio_id"), 0, minimum=0)
    if not portfolio_id:
        return {}
    try:
        detail = source.saved_portfolio_detail(portfolio_id, "full_history")["portfolio"]
    except (KeyError, OSError, ValueError, sqlite3.Error):
        return {}
    variant = str(result.get("portfolio_type") or "")
    members = detail.get("members") or []
    if any(member.get("variant_key") for member in members):
        members = [member for member in members if member.get("variant_key") == variant]
    members = [member for member in members if not member.get("excluded")]
    manual = bool(detail.get("manual_portfolio"))
    currency = str((result.get("account") or {}).get("currency") or "EUR").upper()
    candidates = [
        _member_strategy_id(member) for member in members
        if not any(member.get(key) for key, _label in HISTORY_STAGES)
        and not member.get("full_history_report_path")
    ]
    histories = read_histories(source, candidates) if candidates and not manual else {}
    rows = {}
    for member in members:
        key = composite(_member_strategy_id(member), _member_set_name(member))
        lot = safe_float(member.get("lot"))
        if not math.isfinite(lot) or lot <= 0:
            lot = 0.0
        try:
            paths = _reports(source, member, portfolio_id, manual, histories)
            rows[key] = _measure(paths, lot, currency, settings)
        except (OSError, SyntaxError, TypeError, ValueError):
            rows[key] = {"lot": lot or None, "depths": None}
    return rows
