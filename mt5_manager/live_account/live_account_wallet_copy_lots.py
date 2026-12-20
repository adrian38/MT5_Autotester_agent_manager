"""Vincula operaciones de origen con sus copias en el sondeo de la cartera."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

from portfolio_manager.ubs_portfolio.symbols import portfolio_symbol_key

from .live_account_series import as_utc
from .live_account_wallet_audits import Ticket

OPEN_SECONDS = 5
CLOSE_SECONDS = 10


def operation_time(value: Any) -> float | None:
    try:
        return as_utc(datetime.fromisoformat(value)).timestamp()
    except (TypeError, ValueError):
        return None


def _signature(row: dict[str, Any]) -> tuple[str, str] | None:
    symbol = portfolio_symbol_key(row.get("symbol") or "")
    side = str(row.get("side") or "").strip().casefold()
    return (symbol, side) if symbol and side in {"buy", "sell"} else None


def _copy_candidates(source, slots):
    signature = _signature(source)
    opened = operation_time(source.get("open_time"))
    if signature is None or opened is None:
        return []
    closed = operation_time(source.get("close_time"))
    slot = int(opened // OPEN_SECONDS)
    candidates = []
    for nearby in range(slot - 1, slot + 2):
        for ticket, copy_open, copy_close in slots.get((signature, nearby), []):
            if abs(copy_open - opened) > OPEN_SECONDS:
                continue
            if closed is not None and copy_close is not None and abs(copy_close - closed) > CLOSE_SECONDS:
                continue
            candidates.append(ticket)
    return candidates


def matched_copies(
    source: dict[Ticket, tuple[str, dict[str, Any]]],
    destination: dict[Ticket, dict[str, Any]],
) -> list[tuple[str, dict[str, Any]]]:
    """Solo acepta parejas únicas en ambos sentidos, sin comparar los lotes."""
    slots = defaultdict(list)
    for ticket, row in destination.items():
        signature = _signature(row)
        opened = operation_time(row.get("open_time"))
        if signature is not None and opened is not None:
            closed = operation_time(row.get("close_time"))
            slots[signature, int(opened // OPEN_SECONDS)].append((ticket, opened, closed))
    candidates = {ticket: _copy_candidates(row, slots) for ticket, (_, row) in source.items()}
    claims = Counter(copy for copies in candidates.values() for copy in copies)
    return [
        (source[ticket][0], destination[copies[0]])
        for ticket, copies in candidates.items() if len(copies) == 1 and claims[copies[0]] == 1
    ]
