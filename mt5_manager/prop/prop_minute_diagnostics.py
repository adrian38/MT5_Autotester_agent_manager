"""Compara el margen a eventos con cierres M1 del mismo broker, en el reloj de fase 1."""

import csv
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite


_MINUTE = timedelta(minutes=1)
MINUTE_HISTORY_FILE = "prop_v4_m1_origen.csv"


def load_minute_closes(path, months=()):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        if not {"origin", "symbol", "campaign_minute", "close"}.issubset(rows.fieldnames or ()):
            raise ValueError("M1 requiere origin, symbol, campaign_minute y close en el reloj de fase 1")
        closes = {}
        for row in rows:
            stamp = row["campaign_minute"] or ""
            if stamp and months and stamp[:7] not in months:
                continue
            when = datetime.fromisoformat(stamp)
            price = float(row["close"] or "")
            if when.tzinfo is not None or when.second or when.microsecond or not isfinite(price) or price <= 0:
                raise ValueError("Barra M1 inválida o fuera del reloj de fase 1")
            if not row["origin"] or not row["symbol"]:
                raise ValueError("Barra M1 sin bróker de origen o símbolo")
            closes.setdefault((row["origin"].upper(), row["symbol"]), {})[when] = price
    return closes


def weak_months(evaluation, months):
    ranked = sorted(zip(evaluation.monthly_passes, months))[:4]
    return tuple(dict.fromkeys(("2025-12", *(month for _, month in ranked)))) if ranked else ()


@dataclass(frozen=True)
class _MinuteState:
    when: datetime
    balance: float
    pause: float
    stop: float
    positions: tuple


class MinuteDiagnostics:
    def __init__(self, closes, strategies, months):
        self.closes = closes
        self.months = frozenset(months)
        self.source = {event.position: (item.lab.origin.upper(), item.lab.symbol)
                       for item in strategies for rows in item.position_events.values() for event in rows}
        self.monthly = {month: Counter() for month in sorted(self.months)}
        self.missing = Counter()
        self.worst = {}
        self.examples = {}
        self.previous = None
        self.attempt = 1

    def finish_attempt(self):
        self.previous = None
        self.attempt += 1

    def observe(self, when, balance, pause, stop, positions, marks, equity):
        previous = self.previous
        if previous is not None and when > previous.when and previous.when.date() == when.date():
            self._between(previous, when)
        if positions and equity > max(pause, stop) and when.strftime("%Y-%m") in self.months:
            self.previous = _MinuteState(when, balance, pause, stop, tuple(
                (position, units, marks[position.symbol][1]) for position, units in positions.items()))
        else:
            self.previous = None

    def _between(self, previous, end):
        at = previous.when.replace(second=0, microsecond=0)
        if at < previous.when:
            at += _MINUTE
        month = at.strftime("%Y-%m")
        while at + _MINUTE < end:
            self._compare(previous, month, at)
            at += _MINUTE

    def _compare(self, previous, month, at):
        equity, margin, known = previous.balance, 0.0, 0
        counts = self.monthly[month]
        for position, units, rate in previous.positions:
            origin, symbol = self.source[position]
            close = self.closes.get((origin, symbol), {}).get(at)
            if close is None:
                self.missing[month, origin, symbol] += 1
                continue
            known += 1
            equity += position.floating(close, rate, units)
            margin += position.margin(close, rate, units)
        if known != len(previous.positions):
            counts["partial_minutes" if known else "missing_minutes"] += 1
            return
        counts["complete_minutes"] += 1
        free = equity - margin
        outcome = ("stop_out" if equity <= previous.stop else "pause" if equity <= previous.pause else None)
        if outcome or free < 0:
            counts["crossing_minutes"] += 1
        row = {"time": (at + _MINUTE).isoformat(), "attempt": self.attempt, "equity": round(equity, 2),
               "pause_level": round(previous.pause, 2), "free": round(free, 2), "open_positions": known}
        if month not in self.worst or row["free"] < self.worst[month]["free"]:
            self.worst[month] = row
        for risk in (outcome, "negative_margin" if free < 0 else None):
            if risk:
                counts[risk] += 1
                self.examples.setdefault((month, risk), row)

    def payload(self):
        return {
            "basis": "Cierres M1 entre eventos del mismo día, FX del último evento y posiciones de la campaña a eventos",
            "months": [{"month": month, **counts, "minimum_free": self.worst.get(month),
                        "first_crossings": {risk: row for (when, risk), row in self.examples.items() if when == month}}
                       for month, counts in self.monthly.items()],
            "missing": [{"month": month, "origin": origin, "symbol": symbol, "bars": count}
                        for (month, origin, symbol), count in self.missing.most_common()],
        }
