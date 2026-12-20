"""Valles del backtest al lote con el que se guardó la estrategia."""
from __future__ import annotations

import math
import sqlite3
from datetime import date
from itertools import accumulate
from pathlib import Path
from statistics import median
from typing import Any

from ..common import safe_float, safe_int
from ..live_account.live_account_schedule import convert
from ..portfolio.portfolio_curve_math import deepest_valleys, drawdown
from ..portfolio.portfolio_history_detail import HISTORY_STAGES, _report_path
from ..portfolio.portfolio_manual_reports import report_for_set
from ..portfolio.portfolio_report_cache import cached_report
from .live_audit_archive import composite
from .live_audit_core import _member_set_name, _member_strategy_id
from .live_audit_degradation import MINIMUM_TRADES, read_histories
from .live_audit_degradation_evidence import MINIMUM_WINDOWS
from .live_audit_schedule import parse_timestamp


def _join_curves(left: tuple, right: tuple) -> tuple:
    """Une dos tramos de saldo conservando el máximo, mínimo y peor caída."""
    high_left, low_left, depth_left = left
    high_right, low_right, depth_right = right
    return max(high_left, high_right), min(low_left, low_right), max(
        depth_left, depth_right, high_left - low_right,
    )


def _window_depths(balances: list[float], width: int):
    """Caída de cada ventana, incluida la base antes de su primera operación.

    Cada ventana abarca como máximo dos bloques de su ancho. Sus prefijos y
    sufijos permiten calcular todas las caídas en tiempo lineal.
    """
    prefixes, suffixes = [], []
    for start in range(0, len(balances), width):
        points = [(value, value, 0.0) for value in balances[start:start + width]]
        prefixes.extend(accumulate(points, _join_curves))
        tails = accumulate(reversed(points), lambda tail, head: _join_curves(head, tail))
        suffixes.extend(reversed(list(tails)))
    for end in range(width - 1, len(balances)):
        start = end - width + 1
        summary = suffixes[start]
        if start % width:
            summary = _join_curves(summary, prefixes[end])
        yield round(summary[2], 2)


def _comparable_windows(
    series: list[float], count: int, net: float, depth: float,
) -> dict[str, Any] | None:
    windows = len(series) - count + 1
    if count < MINIMUM_TRADES or windows < MINIMUM_WINDOWS:
        return None
    balances = [0.0, *accumulate(series)]
    nets = [round(balances[end] - balances[end - count], 2) for end in range(count, len(balances))]
    return {
        "count": windows, "trades": count, "median_net": round(median(nets), 2),
        "net_at_least_as_low": sum(value <= net for value in nets),
        "depth_at_least_as_high": sum(value >= depth for value in _window_depths(balances, count + 1)),
    }


def tester_valley(trades: list[dict[str, Any]], historical: dict[str, Any]) -> dict[str, Any]:
    """Mide los cierres auditados al mismo lote fijo que el backtest."""
    lot = historical.get("lot")
    depths = historical.get("depths")
    result = {
        "lot": lot, "historical_depths": depths, "depth": None, "net": None,
        "started_at": None, "trough_at": None, "recovered_at": None,
        "exceeded": False, "comparable": None,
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
    net = round(math.fsum(profit for _, profit in scaled), 2)
    return {
        **result, "depth": depth, "net": net,
        "started_at": worst.get("started_at"), "trough_at": worst.get("trough_at"),
        "recovered_at": worst.get("recovered_at"),
        "exceeded": depths is not None and depth > max(depths, default=0.0),
        "comparable": _comparable_windows(historical.get("series") or [], len(scaled), net, depth),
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


def _measure(
    paths: list[Path], lot: float, currency: str, settings: dict[str, Any], *,
    include_series: bool = False, through: date | None = None, include_trades: bool = False,
) -> dict:
    row: dict[str, Any] = {"lot": lot or None, "depths": None}
    if not lot or not paths:
        return row
    trades = []
    report_ends = []
    for path in paths:
        report = cached_report(path)
        if through is not None:
            if not report.currency:
                return row
            if report.backtest_end:
                report_ends.append(report.backtest_end)
        factor = _currency_factor(report.currency, currency, settings)
        if factor is None:
            return {**row, "missing_rate": report.currency}
        for trade in report.trades:
            if trade.close_time is None or not math.isfinite(trade.size) or trade.size <= 0:
                continue
            if through is not None and trade.close_time.date() > through:
                continue
            profit = trade.profit_loss / trade.size * lot * factor
            if math.isfinite(profit):
                trades.append((trade.close_time, profit))
    if trades:
        trades.sort(key=lambda trade: trade[0])
        if through is not None:
            row["max_drawdown"] = drawdown(trades)
            row["history_through"] = min(
                through.isoformat(), max(report_ends, default=trades[-1][0].date().isoformat()),
            )
        else:
            row["depths"] = [valley["depth"] for valley in deepest_valleys(trades, [], limit=3)]
        if include_series:
            row["series"] = [profit for _, profit in trades]
        if include_trades:
            row["trades"] = trades
    return row


def portfolio_valleys(
    source, result: dict[str, Any], settings: dict[str, Any], *, include_series: bool = False,
    through: date | None = None, reference_lot: float | None = None, include_excluded: bool = False,
    include_trades: bool = False,
) -> dict:
    """Umbrales por candidato y .set de la variante auditada.

    `include_trades` añade `(cierre, beneficio)` de cada operación al lote de
    referencia: con él Carteras suma el histórico de la cartera.
    """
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
    if not include_excluded:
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
        lot = reference_lot if reference_lot is not None else safe_float(member.get("lot"))
        if not math.isfinite(lot) or lot <= 0:
            lot = 0.0
        try:
            paths = _reports(source, member, portfolio_id, manual, histories)
            rows[key] = _measure(
                paths, lot, currency, settings, include_series=include_series, through=through,
                include_trades=include_trades,
            )
        except (OSError, SyntaxError, TypeError, ValueError):
            rows[key] = {"lot": lot or None, "depths": None}
    return rows
