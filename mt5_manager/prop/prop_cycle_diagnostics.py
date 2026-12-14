"""Mide los tiempos de la campaña de fase 1 en el reloj de las operaciones."""

from collections import defaultdict
from datetime import datetime, timedelta
from statistics import median

from .the5ers_hyper_growth_budget import _next_month


def _hours(start, end):
    return max(0.0, (end - start).total_seconds() / 3600)


def cycle_intervals(campaign, days):
    end = datetime.fromisoformat(days[-1]) + timedelta(days=1)
    for number, attempt in enumerate(campaign.attempts, 1):
        started = attempt.activated_at
        if started is None:
            continue
        result = attempt.result
        finished = result.resolved_at or end
        first = result.first_open_at
        pauses = tuple((stamp, min(finished, stamp.replace(hour=0, minute=0, second=0, microsecond=0)
                                   + timedelta(days=1))) for stamp in result.paused_at)
        yield number, started, first, finished, pauses, result


def _cycle_row(number, start, first, end, pauses, result):
    iso = lambda stamp: stamp.isoformat() if stamp is not None else None
    pause_hours = sum(_hours(*interval) for interval in pauses)
    traded = _hours(first, end) if first else 0
    return {
        "attempt": number, "activated_at": iso(start), "first_open_at": iso(first),
        "resolved_at": iso(result.resolved_at), "observed_until": iso(end),
        "reason": result.reason, "wait_hours": round(_hours(start, first or end), 2),
        "open_to_end_hours": round(traded, 2), "pause_hours": round(pause_hours, 2),
        "pauses_at": [iso(stamp) for stamp, _ in pauses],
        "margin_rejections": result.margin_rejections,
    }


def _month_intervals(start, end, months):
    for month in months:
        begin = datetime.fromisoformat(month + "-01")
        finish = datetime.fromisoformat(_next_month(month))
        low, high = max(start, begin), min(end, finish)
        if low < high:
            yield month, low, high


def _totals_by_month(cycles, months):
    totals = defaultdict(lambda: defaultdict(float))
    for _, start, first, end, pauses, result in cycles:
        available = (("wait_hours", start, first or end),)
        if first:
            available += (("after_first_hours", first, end),)
        available += tuple(("pause_hours", left, right) for left, right in pauses)
        if result.reason == "stop_out":
            available += (("cooldown_hours", end, end + timedelta(hours=1)),)
        for field, begin, finish in available:
            for month, left, right in _month_intervals(begin, finish, months):
                totals[month][field] += _hours(left, right)
    return totals


def cycle_diagnostics(campaign, days, monthly, target, complete_months):
    cycles = tuple(cycle_intervals(campaign, days))
    attempts = [_cycle_row(*cycle) for cycle in cycles]
    totals = _totals_by_month(cycles, [row["month"] for row in monthly])
    by_month = defaultdict(list)
    for row in attempts:
        if row["resolved_at"]:
            by_month[row["resolved_at"][:7]].append(row)
    rows = []
    for row in monthly:
        month = row["month"]
        ended = by_month[month]
        rows.append({
            "month": month, "shortfall": max(0, target - row["passed"]) if month in complete_months else None,
            **{field: round(totals[month][field], 2)
               for field in ("wait_hours", "after_first_hours", "pause_hours", "cooldown_hours")},
            "median_wait_hours": median(a["wait_hours"] for a in ended) if ended else None,
            "median_open_to_end_hours": median(a["open_to_end_hours"] for a in ended) if ended else None,
            "slowest_attempts": [a["attempt"] for a in sorted(
                ended, key=lambda a: a["wait_hours"] + a["open_to_end_hours"], reverse=True)[:3]],
        })
    return {"clock": "campaign", "months": rows, "attempts": attempts}
