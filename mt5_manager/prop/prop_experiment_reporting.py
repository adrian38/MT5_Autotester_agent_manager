"""Presentación del calendario producido por la campaña Hyper Growth real."""

from __future__ import annotations

from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from .prop_cycle_diagnostics import cycle_diagnostics
from .prop_experiment_engine import SearchResult, growth_series
from .prop_minute_diagnostics import MINUTE_HISTORY_FILE, MinuteDiagnostics, load_minute_closes, weak_months
from .prop_position_book import MarginAudit
from .prop_profiles import PropProfile, profile
from .the5ers_hyper_growth_budget import BudgetAttempt, simulate_monthly_campaign
from .the5ers_hyper_growth_rules import rules_for_capital


def _empty_month(bankroll: float) -> dict[str, Any]:
    return {
        "bankroll_eur": bankroll, "spent_eur": 0.0, "remaining_eur": bankroll,
        "started": 0, "passed": 0, "failed": 0, "in_progress": 0,
        "daily_pauses": 0, "failures": {},
    }


def _calendar_rows(
    days: tuple[str, ...], attempts: tuple[BudgetAttempt, ...], unfunded_days: tuple[int, ...],
) -> list[dict[str, Any]]:
    unfunded = set(unfunded_days)
    rows = {day: {"date": day, "status": "no_budget" if index in unfunded else "idle", "attempts": []}
            for index, day in enumerate(days)}
    for number, funded in enumerate(attempts, 1):
        attempt = funded.result
        first_open = days[attempt.first_open_index] if attempt.first_open_index is not None else None
        start = date.fromisoformat(funded.activated_on)
        active_dates = (
            [(start + timedelta(days=offset)).isoformat() for offset in range(funded.days)]
            if attempt.end_event is not None else days[attempt.start_index:attempt.end_index]
        )
        for day in active_dates:
            row = rows.setdefault(day, {"date": day, "attempts": []})
            row["attempts"].append({
                "status": "in_progress",
                "attempt": number, "started": funded.activated_on,
                "awaiting_first_trade": attempt.end_event is not None and (first_open is None or day < first_open),
            })
        if attempt.completed:
            rows[funded.last_day]["attempts"][-1].update({
                "status": "passed" if attempt.passed else "failed",
                "days": funded.days,
                "reason": attempt.reason,
                "peak_progress_pct": attempt.peak_progress_pct,
            })
    ordered = [rows[day] for day in sorted(rows)]
    for row in ordered:
        entries = row["attempts"]
        if entries:
            row.update(entries[-1])
        if len(entries) > 1:
            row["status"] = "multiple"
    return ordered


def _month_ends(days: tuple[str, ...], months: dict) -> dict[str, str]:
    ends = {}
    for month in months:
        first = date.fromisoformat(month + "-01")
        end = first.replace(day=monthrange(first.year, first.month)[1]).isoformat()
        ends[month] = min(end, days[-1])
    return ends


def _monthly_rows(
    days: tuple[str, ...], attempts: tuple[BudgetAttempt, ...],
    spent: dict[str, float], bankroll: float,
) -> list[dict[str, Any]]:
    months: dict[str, dict[str, Any]] = defaultdict(lambda: _empty_month(bankroll))
    for day in days:
        months[day[:7]]
    for month, value in spent.items():
        months[month]["spent_eur"] = value
        months[month]["remaining_eur"] = bankroll - value
    month_ends = _month_ends(days, months)
    for funded in attempts:
        months[funded.charged_month]["started"] += 1
        attempt = funded.result
        outcome = months[funded.last_day[:7]]
        for index in attempt.pause_indices:
            months[days[index][:7]]["daily_pauses"] += 1
        for month, day in month_ends.items():
            active_at_end = day < funded.last_day or (day == funded.last_day and not attempt.completed)
            if funded.activated_on <= day and active_at_end:
                months[month]["in_progress"] += 1
        if funded.result.passed:
            outcome["passed"] += 1
        elif funded.result.completed:
            outcome["failed"] += 1
            outcome["failures"]["stop_out"] = outcome["failures"].get("stop_out", 0) + 1
    return [{"month": month, **values} for month, values in sorted(months.items())]


def attempt_analysis(
    result: SearchResult, axis: Any, profile: PropProfile, settings: dict[str, Any],
    *, minute_audit=None,
) -> dict[str, Any]:
    """Usa exactamente la misma campaña financiada con la que se puntuó la cartera."""
    bankroll = float(settings["bankroll_eur"])
    fee = float(settings["evaluation_fee_eur"])
    audit = MarginAudit(minute_audit=minute_audit)
    campaign = simulate_monthly_campaign(
        growth_series(result.strategies, result.allocations, axis), axis.days,
        rules_for_capital(float(settings["capital"])), bankroll, fee, margin_audit=audit,
        accept_pending_openings=bool(result.target_months),
    )
    monthly = _monthly_rows(axis.days, campaign.attempts, campaign.spent_by_month, bankroll)
    analysis = {
        "calendar": _calendar_rows(axis.days, campaign.attempts, campaign.unfunded_days),
        "monthly": monthly,
        "execution": {
            "margin_rejections": campaign.margin_rejections,
            "peak_margin": campaign.peak_margin,
            "minimum_free_margin": campaign.minimum_free_margin,
            "margin_events": {"peak_used": audit.peak_used, "minimum_free": audit.minimum_free},
        },
        "totals": {
            "started": len(campaign.attempts), "passed": campaign.passed,
            "failed": campaign.stop_outs, "in_progress": campaign.unresolved,
            "daily_pauses": sum(item.result.daily_pauses for item in campaign.attempts),
        },
        "bankroll": {
            "monthly_eur": bankroll, "fee_per_attempt_eur": fee,
            "max_attempts_per_month": int((bankroll + 1e-9) / fee) if fee > 0 else 0,
        },
    }
    if settings.get("engine_version") == "v4":
        analysis["cycles"] = cycle_diagnostics(campaign, axis.days, monthly, result.evaluation.approval_target,
                                               result.target_months)
        if minute_audit is not None:
            analysis["m1"] = minute_audit.payload()
    return analysis


def phase_one_analysis(found, axis, settings, warnings, settings_path, progress):
    minute_audit = None
    path = settings_path.with_name(MINUTE_HISTORY_FILE)
    if settings["engine_version"] == "v4" and path.is_file():
        progress("V4 · contrastando los meses flojos con los cierres M1 disponibles")
        try:
            months = weak_months(found.evaluation, found.target_months)
            minute_audit = MinuteDiagnostics(load_minute_closes(path, months), found.strategies, months)
        except (OSError, ValueError) as error:
            warnings.append(f"Contraste M1 pendiente: {error}")
    return attempt_analysis(found, axis, profile(settings["profile_id"]), settings, minute_audit=minute_audit)
