"""Objetivo de aprobaciones por mes completo de la búsqueda Prop."""

from calendar import monthrange
from datetime import date
from statistics import median


MONTHLY_APPROVAL_TARGET = 15


def target_months(days, window):
    """Usa los límites de cobertura declarados, incluidos festivos sin operaciones."""
    if window is None:
        return ()
    start, end = map(date.fromisoformat, window)
    months = []
    for month in dict.fromkeys(day[:7] for day in days):
        first = date.fromisoformat(f"{month}-01")
        last = first.replace(day=monthrange(first.year, first.month)[1])
        if start <= first and last < end:
            months.append(month)
    return tuple(months)


def monthly_approval_rank(counts):
    target = MONTHLY_APPROVAL_TARGET
    deficit = sum(max(0, target - count) ** 2 for count in counts)
    return -deficit, sum(count >= target for count in counts)


def monthly_target_payload(months, counts):
    return {
        "target": MONTHLY_APPROVAL_TARGET,
        "met": monthly_approval_rank(counts)[1],
        "median": median(counts),
        "minimum": min(counts),
        "approvals": dict(zip(months, counts)),
    }
