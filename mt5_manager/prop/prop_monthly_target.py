"""Objetivo de aprobaciones por mes completo de la búsqueda Prop."""

from calendar import monthrange
from datetime import date, timedelta
from statistics import median


MONTHLY_APPROVAL_TARGET = 15


def target_months(window):
    """Usa los límites de cobertura declarados, incluidos festivos sin operaciones."""
    if window is None:
        return ()
    start, end = map(date.fromisoformat, window)
    months = []
    first = start.replace(day=1)
    while first < end:
        last = first.replace(day=monthrange(first.year, first.month)[1])
        if start <= first and last < end:
            months.append(first.isoformat()[:7])
        first = last + timedelta(days=1)
    return tuple(months)


def monthly_approval_rank(counts, target=MONTHLY_APPROVAL_TARGET):
    deficit = sum(max(0, target - count) ** 2 for count in counts)
    return -deficit, sum(count >= target for count in counts)


def monthly_target_payload(months, counts, target=MONTHLY_APPROVAL_TARGET):
    return {
        "target": target,
        "met": monthly_approval_rank(counts, target)[1],
        "median": median(counts),
        "minimum": min(counts),
        "approvals": dict(zip(months, counts)),
    }
