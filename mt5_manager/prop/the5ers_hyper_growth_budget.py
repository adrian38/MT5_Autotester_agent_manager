"""Campaña Hyper Growth limitada por el bankroll que se repone cada mes."""

from __future__ import annotations

import statistics
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Sequence

from .prop_position_book import MarginAudit
from .the5ers_hyper_growth_engine import GrowthAttempt, GrowthDay, simulate_evaluation
from .the5ers_hyper_growth_rules import HyperGrowthRules


@dataclass(frozen=True)
class BudgetAttempt:
    result: GrowthAttempt
    charged_month: str
    fee_eur: float
    activated_on: str
    last_day: str
    activated_at: datetime | None = None

    @property
    def passed(self) -> bool:
        return self.result.passed

    @property
    def days(self) -> int:
        return (date.fromisoformat(self.last_day) - date.fromisoformat(self.activated_on)).days + 1


@dataclass(frozen=True)
class MonthlyCampaign:
    attempts: tuple[BudgetAttempt, ...]
    spent_by_month: dict[str, float]
    unfunded_days: tuple[int, ...] = ()

    @property
    def completed(self) -> int:
        return sum(item.result.completed for item in self.attempts)

    @property
    def passed(self) -> int:
        return sum(item.result.passed for item in self.attempts)

    @property
    def stop_outs(self) -> int:
        return sum(item.result.reason == "stop_out" for item in self.attempts)

    @property
    def unresolved(self) -> int:
        return sum(not item.result.completed for item in self.attempts)

    @property
    def margin_rejections(self) -> int:
        return sum(item.result.margin_rejections for item in self.attempts)

    @property
    def peak_margin(self) -> float | None:
        return max((item.result.peak_margin for item in self.attempts
                    if item.result.peak_margin is not None), default=None)

    @property
    def minimum_free_margin(self) -> float | None:
        return min((item.result.minimum_free_margin for item in self.attempts
                    if item.result.minimum_free_margin is not None), default=None)

    @property
    def mean_peak_progress_pct(self) -> float:
        values = [min(item.result.peak_progress_pct, 100.0) for item in self.attempts]
        return statistics.fmean(values) if values else 0.0


def _next_month(month: str) -> str:
    first = date.fromisoformat(month + "-01")
    return (first + timedelta(days=31)).replace(day=1).isoformat()


def _next_activation(
    series: Sequence[float | GrowthDay], days: Sequence[str], result: GrowthAttempt,
    accept_pending_openings: bool,
) -> tuple[str | None, int, int]:
    """Return the activation date and the first event the new account can see."""
    cursor, event = result.end_index, result.end_event
    if event is None:
        return days[cursor] if cursor < len(days) else None, cursor, 0
    cursor -= 1
    events = series[cursor].positions
    if result.reason != "stop_out":
        if accept_pending_openings and result.pending_openings_at_pass:
            when = events[event - 1].time
            while event > 0 and events[event - 1].time == when:
                event -= 1
        return days[cursor], cursor, event
    ready_at = events[event - 1].time + timedelta(hours=1)
    activated_on = ready_at.date().isoformat()
    if activated_on != days[cursor]:
        cursor = bisect_left(days, activated_on, lo=cursor + 1)
        event = 0
        if cursor == len(days) or days[cursor] != activated_on:
            return activated_on, cursor, event
        events = series[cursor].positions
    while event < len(events) and events[event].time < ready_at:
        event += 1
    return activated_on, cursor, event


def simulate_monthly_campaign(
    series: Sequence[float | GrowthDay], days: Sequence[str], rules: HyperGrowthRules,
    bankroll_eur: float, fee_eur: float,
    *, margin_audit: MarginAudit | None = None, require_feasible_margin: bool = False,
    accept_pending_openings: bool = False,
) -> MonthlyCampaign:
    """Compra pruebas consecutivas y espera una hora tras un stop-out intradía."""
    if len(series) != len(days):
        raise ValueError("La serie Hyper Growth y su calendario no tienen la misma longitud")
    attempts: list[BudgetAttempt] = []
    spent: dict[str, float] = defaultdict(float)
    unfunded = []
    cursor = event = 0
    activated_on = days[0] if days else None
    activated_at = datetime.fromisoformat(activated_on) if activated_on else None
    while activated_on is not None and cursor < len(series):
        month = activated_on[:7]
        if fee_eur <= 0 or spent[month] + fee_eur > bankroll_eur + 1e-9:
            activated_on = _next_month(month)
            activated_at = datetime.fromisoformat(activated_on)
            next_cursor = bisect_left(days, activated_on, lo=cursor)
            unfunded.extend(range(cursor, next_cursor))
            cursor, event = next_cursor, 0
            continue
        spent[month] += fee_eur
        result = simulate_evaluation(series, cursor, rules, start_event=event, margin_audit=margin_audit,
                                     require_feasible_margin=require_feasible_margin)
        attempts.append(BudgetAttempt(result, month, fee_eur, activated_on, days[result.end_index - 1],
                                      activated_at if result.end_event is not None else None))
        if margin_audit is not None and margin_audit.minute_audit is not None:
            margin_audit.minute_audit.finish_attempt()
        if not result.completed:
            break
        activated_on, cursor, event = _next_activation(series, days, result, accept_pending_openings)
        activated_at = (result.resolved_at or datetime.fromisoformat(activated_on)) if activated_on else None
        if activated_at is not None and result.resolved_at is not None and result.reason == "stop_out":
            activated_at += timedelta(hours=1)
    return MonthlyCampaign(tuple(attempts), dict(spent), tuple(unfunded))
