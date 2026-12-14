"""V4 explora señales en los tramos que alargaron los ciclos de los meses débiles."""

from datetime import datetime
from functools import partial
from heapq import nlargest
from itertools import chain

from .prop_cycle_diagnostics import cycle_intervals
from .prop_experiment_engine import evaluate, growth_builder, growth_series, search_compositions
from .prop_experiment_engine_v3 import CoverageCompositionSearch, _scaled, _signature
from .the5ers_hyper_growth_budget import simulate_monthly_campaign
from .the5ers_hyper_growth_rules import rules_for_capital


class CycleCompositionSearch(CoverageCompositionSearch):
    ENGINE = "V4"


def _bottlenecks(campaign, days, weak):
    windows = {}
    for _, start, first, end, pauses, _ in cycle_intervals(campaign, days):
        if not any(start.strftime("%Y-%m") <= month <= end.strftime("%Y-%m") for month in weak):
            continue
        waiting_until = first or end
        if (waiting_until - start).total_seconds() >= 3600:
            windows.setdefault("waiting", []).append((start, waiting_until))
        if first and (end - first).total_seconds() >= 24 * 3600:
            windows.setdefault("resolving", []).append((first, end))
        windows.setdefault("paused", []).extend(pauses)
    return {kind: sorted(rows, key=lambda span: span[1] - span[0], reverse=True)[:12]
            for kind, rows in windows.items()}


def _candidate_credit(item, units, days, windows, rules):
    entry_credit = 0
    payoff = 0.0
    for index, day in days:
        rows = (item.position_events or {}).get(index, ())
        if any(start <= event.time < end for start, end in windows.get("waiting", ())
               for event in rows if event.opening):
            entry_credit += 1
        if any(start.date() <= day <= end.date() for start, end in windows.get("resolving", ())):
            value = item.series[index] * units
            payoff += min(value, rules.target_balance - rules.initial_balance)
        if any(start <= event.time < end for start, end in windows.get("paused", ())
               for event in rows if event.opening):
            payoff -= (rules.initial_balance - rules.stop_out_level) / 30
    return payoff, entry_credit


def _cycle_partners(optimizer, strategies, axis, parent, weak, windows, rules):
    days = [(index, datetime.fromisoformat(day).date()) for index, day in enumerate(axis.days)
            if day[:7] in weak]
    credits = [(key, *_candidate_credit(item, max(1, optimizer.caps[key] // 4), days, windows, rules))
               for key, item in strategies.items() if key not in parent and optimizer.caps[key]]
    by_payoff = nlargest(14, (row for row in credits if row[1] > 0), key=lambda row: (row[1], row[2]))
    by_entry = nlargest(14, (row for row in credits if row[2] > 0), key=lambda row: (row[2], row[1]))
    return {key: max(1, optimizer.caps[key] // 4) for key, _, _ in chain(by_payoff, by_entry)}


def refine_cycles(optimizer, allocations, strategies, axis, months, *, settings):
    rules = rules_for_capital(optimizer.capital)
    optimizer.stage = "V4 · probando señales en los ciclos lentos"
    best = allocations
    for _ in range(4):
        parent = best
        scored = optimizer.measure(parent)
        weak = tuple(month for count, month in sorted(zip(scored.monthly_passes, months))[:4]
                     if count < scored.approval_target)
        if not weak:
            break
        series = growth_series(tuple(strategies[key] for key in parent), parent, axis)
        campaign = simulate_monthly_campaign(series, axis.days, rules, float(settings.get("bankroll_eur", 1000)),
                                             float(settings.get("evaluation_fee_eur", 52)),
                                             accept_pending_openings=True)
        windows = _bottlenecks(campaign, axis.days, weak)
        partners = _cycle_partners(optimizer, strategies, axis, parent, weak, windows, rules)
        parents = parent, _scaled(parent, 2, 3)
        proposals = chain(optimizer.lot_changes(parent, ()),
                          *(optimizer._additions(base, partners.items()) for base in parents))
        best_score = scored.score
        for proposal in proposals:
            measured = optimizer._screen_margin(proposal, _signature(proposal))
            if measured.margin_feasible and measured.score > best_score:
                best, best_score = proposal, measured.score
        if best == parent:
            break
    return best


def search_v4(strategies, axis, profile, settings, progress=None, required_keys=None, *, monthly_window=None):
    factory = partial(CycleCompositionSearch,
                      intraday=all(item.position_events is not None for item in strategies),
                      probe_minimum=profile.profile_id == "the5ers-growth")
    evaluator = partial(evaluate, build_growth_series=growth_builder(strategies))
    return search_compositions(strategies, axis, profile, settings, progress, required_keys,
                               optimizer_factory=factory, evaluator=evaluator, monthly_window=monthly_window,
                               final_refiner=partial(refine_cycles, settings=settings))
