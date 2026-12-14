"""Mark open OHLC positions at observed fills and enforce the account's margin."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from itertools import groupby
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .prop_minute_diagnostics import MinuteDiagnostics


@dataclass(frozen=True, eq=False)
class PropPosition:
    symbol: str
    opened: datetime
    closed: datetime
    open_price: float
    close_price: float
    open_quote_rate: float
    close_quote_rate: float
    quantity: float
    direction: int
    leverage: float
    closed_pnl: float
    lot: float | None = None

    def margin(self, price: float, rate: float, units: int) -> float:
        return self.quantity * price * rate * units / self.leverage

    def floating(self, price: float, rate: float, units: int) -> float:
        return (price - self.open_price) * self.direction * self.quantity * rate * units


@dataclass(frozen=True)
class PositionEvent:
    time: datetime
    position: PropPosition
    opening: bool
    units: int = 1

    @property
    def mark(self) -> tuple[float, float]:
        position = self.position
        return ((position.open_price, position.open_quote_rate) if self.opening
                else (position.close_price, position.close_quote_rate))


@dataclass
class MarginAudit:
    peak_used: dict | None = None
    minimum_free: dict | None = None
    minute_audit: MinuteDiagnostics | None = None

    def observe(self, when, equity, margin, positions, marks) -> None:
        if not positions:
            return
        free = equity - margin
        new_peak = self.peak_used is None or margin > self.peak_used["used"]
        new_minimum = self.minimum_free is None or free < self.minimum_free["free"]
        if not (new_peak or new_minimum):
            return
        row = {
            "time": when.isoformat(), "used": margin, "equity": equity, "free": free,
            "positions": [
                {"symbol": position.symbol, "lot": position.lot * units if position.lot else None,
                 "opened": position.opened.isoformat(),
                 "used": position.margin(*marks[position.symbol], units)}
                for position, units in positions.items()
            ],
        }
        if new_peak:
            self.peak_used = row
        if new_minimum:
            self.minimum_free = row


class CandidateMarginViolation(Exception):
    def __init__(self, rejections: int, minimum_free: float) -> None:
        self.rejections = rejections
        self.minimum_free = minimum_free


class PositionBook:
    def __init__(self, capital: float, margin_audit: MarginAudit | None = None) -> None:
        self.balance = capital
        self.open_positions: dict[PropPosition, int] = {}
        self.marks: dict[str, tuple[float, float]] = {}
        self.rejections = 0
        self.peak_margin = 0.0
        self.minimum_free = capital
        self.has_opened = False
        self.first_open_at: datetime | None = None
        self.pending_openings_at_pass = False
        self.margin_audit = margin_audit
        self.require_feasible_margin = False

    def snapshot(self) -> tuple[float, float]:
        equity, margin = self.balance, 0.0
        for position, units in self.open_positions.items():
            price, rate = self.marks[position.symbol]
            equity += position.floating(price, rate, units)
            margin += position.margin(price, rate, units)
        return equity, margin

    def _observe_margin(self, when: datetime, equity: float, margin: float) -> None:
        self.peak_margin = max(self.peak_margin, margin)
        self.minimum_free = min(self.minimum_free, equity - margin)
        if self.minimum_free < -1e-9 and self.require_feasible_margin:
            raise CandidateMarginViolation(self.rejections, self.minimum_free)
        if self.margin_audit is not None:
            self.margin_audit.observe(when, equity, margin, self.open_positions, self.marks)

    def _loss_event(self, when: datetime, equity: float, margin: float, pause: float, stop_out: float) -> str:
        self._observe_margin(when, equity, margin)
        if self.margin_audit is not None and self.margin_audit.minute_audit is not None:
            self.margin_audit.minute_audit.observe(when, self.balance, pause, stop_out,
                                                   self.open_positions, self.marks, equity)
        if equity <= max(pause, stop_out):
            self.balance = equity
            self.open_positions.clear()
            return 'stop_out' if equity <= stop_out else 'daily_pause'
        return 'traded'

    def _close(self, events: list[PositionEvent]) -> None:
        for event in events:
            units = self.open_positions.pop(event.position, 0)
            self.balance += event.position.closed_pnl * units

    def _open(self, events: list[PositionEvent], equity: float, margin: float) -> tuple[float, float]:
        # With simultaneous entries, test the whole batch against the same equity.
        # A composition that needs to reject any order cannot win the search.
        added = sum(event.position.margin(*self.marks[event.position.symbol], event.units)
                    for event in events)
        if margin + added > equity + 1e-9:
            self.rejections += len(events)
            if self.require_feasible_margin:
                raise CandidateMarginViolation(self.rejections, self.minimum_free)
            return equity, margin
        # Marks stay fixed within the batch. Append valuations in book order.
        replaced = False
        for event in events:
            position, units = event.position, event.units
            replaced |= position in self.open_positions
            self.open_positions[position] = units
            price, rate = self.marks[position.symbol]
            equity += position.floating(price, rate, units)
            margin += position.margin(price, rate, units)
        if not self.has_opened:
            self.first_open_at = events[0].time
            self.has_opened = True
        return self.snapshot() if replaced else (equity, margin)

    def trade_day(self, events, rules, may_pass: bool) -> tuple[str, float, int]:
        equity, _margin = self.snapshot()
        pause = max(self.balance, equity) * (1.0 - rules.daily_pause_pct / 100.0)
        stop_out, target = rules.stop_out_level, rules.target_balance
        peak = self.balance
        consumed = 0
        for when, group in groupby(events, key=lambda item: item.time):
            openings, closings = [], []
            for event in group:
                self.marks[event.position.symbol] = event.mark
                (openings if event.opening else closings).append(event)
            consumed += len(openings) + len(closings)
            equity, margin = self.snapshot()
            status = self._loss_event(when, equity, margin, pause, stop_out)
            if status != 'traded':
                return status, peak, consumed
            held_closings = [event for event in closings if event.position in self.open_positions]
            if held_closings:
                self._close(held_closings)
                equity, margin = self.snapshot()
                status = self._loss_event(when, equity, margin, pause, stop_out)
                peak = max(peak, self.balance)
            if status != 'traded' or (may_pass and self.balance + 1e-9 >= target):
                self.pending_openings_at_pass = status == 'traded' and bool(openings)
                return status, peak, consumed
            if openings:
                equity, margin = self._open(openings, equity, margin)
            instant_closings = [event for event in closings if event.position.opened == event.time]
            if openings or instant_closings:
                if instant_closings:
                    self._observe_margin(when, equity, margin)
                    self._close(instant_closings)
                    equity, margin = self.snapshot()
                status = self._loss_event(when, equity, margin, pause, stop_out)
                peak = max(peak, self.balance)
                if status != 'traded' or (may_pass and self.balance + 1e-9 >= target):
                    return status, peak, consumed
        return 'traded', peak, consumed
