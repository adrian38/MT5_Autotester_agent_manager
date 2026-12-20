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
OPEN_ONLY_SECONDS = 1


def operation_time(value: Any) -> float | None:
    try:
        return as_utc(datetime.fromisoformat(value)).timestamp()
    except (TypeError, ValueError):
        return None


def operation_signature(row: dict[str, Any]) -> tuple[str, str] | None:
    symbol = portfolio_symbol_key(row.get("symbol") or "")
    side = str(row.get("side") or "").strip().casefold()
    return (symbol, side) if symbol and side in {"buy", "sell"} else None


def _copy_candidates(source, slots):
    signature = operation_signature(source)
    opened = operation_time(source.get("open_time"))
    if signature is None or opened is None:
        return []
    closed = operation_time(source.get("close_time"))
    slot = int(opened // OPEN_SECONDS)
    candidates = []
    for nearby in range(slot - 1, slot + 2):
        for ticket, copy_open, copy_close in slots.get((signature, nearby), []):
            gap = abs(copy_open - opened)
            if gap > OPEN_SECONDS:
                continue
            close_matches = closed is None or copy_close is None or abs(copy_close - closed) <= CLOSE_SECONDS
            candidates.append((ticket, gap, close_matches))
    return candidates


def _unique_pairs(candidates):
    claims = Counter(copy for copies in candidates.values() for copy in copies)
    return {
        ticket: copies[0] for ticket, copies in candidates.items() if len(copies) == 1 and claims[copies[0]] == 1
    }


def matched_copies(
    source: dict[Ticket, tuple[str, dict[str, Any]]],
    destination: dict[Ticket, dict[str, Any]],
) -> list[tuple[str, dict[str, Any]]]:
    """Solo acepta parejas únicas en ambos sentidos, sin comparar los lotes."""
    slots = defaultdict(list)
    for ticket, row in destination.items():
        signature = operation_signature(row)
        opened = operation_time(row.get("open_time"))
        if signature is not None and opened is not None:
            closed = operation_time(row.get("close_time"))
            slots[signature, int(opened // OPEN_SECONDS)].append((ticket, opened, closed))
    candidates = {ticket: _copy_candidates(row, slots) for ticket, (_, row) in source.items()}
    pairs = _unique_pairs({
        ticket: [copy for copy, _, close_matches in copies if close_matches]
        for ticket, copies in candidates.items()
    })
    # Una copia puede cerrar antes o después del origen. En ese caso la
    # apertura tiene que coincidir casi exactamente y por sí sola ser única.
    by_open = _unique_pairs({ticket: [copy for copy, _, _ in copies] for ticket, copies in candidates.items()})
    for ticket, copy in by_open.items():
        if candidates[ticket][0][1] <= OPEN_ONLY_SECONDS:
            pairs.setdefault(ticket, copy)
    return [(source[ticket][0], destination[copy]) for ticket, copy in pairs.items()]
