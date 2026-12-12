"""Continuación de una cartera de V3 revalidada con la campaña de fase 1."""

from collections import Counter, defaultdict
from functools import partial
from itertools import chain, combinations, zip_longest
from random import Random
from statistics import median

from .prop_experiment_engine import SearchResult, evaluate, growth_builder
from .prop_experiment_engine_v3 import _shortlists, _signature
from .prop_monthly_target import monthly_approval_rank
from .prop_phase_one_acceptance import PHASE_ONE_MONTHS
from .prop_position_book import CandidateMarginViolation
from .prop_profiles import profile


def _opening_pattern(strategy):
    openings = [event for rows in strategy.position_events.values() for event in rows if event.opening]
    entries = {(event.time.replace(second=0, microsecond=0), event.position.direction) for event in openings}
    return entries, median(event.position.quantity for event in openings) if openings else 0.0


def _similar_openings(allocation, pool):
    by_market = defaultdict(lambda: defaultdict(list))
    original = {}
    for key in sorted(allocation):
        item = pool[key]
        entries, quantity = _opening_pattern(item)
        if quantity > 0:
            original[key] = len(entries), quantity
            for entry in entries:
                by_market[item.prop_contract.symbol][entry].append(key)
    matches = defaultdict(list)
    for key, item in pool.items():
        market = by_market.get(item.prop_contract.symbol)
        if key in allocation or not market:
            continue
        entries, quantity = _opening_pattern(item)
        if quantity <= 0:
            continue
        shared = Counter(chain.from_iterable(market.get(entry, ()) for entry in entries))
        for previous, count in shared.items():
            length, source_quantity = original[previous]
            overlap = count / (length + len(entries) - count)
            if overlap >= .35:
                matches[previous].append((overlap, key, source_quantity / quantity))
    return matches


def _replacements(allocation, old, choices):
    kept = {key: units for key, units in allocation.items() if key != old}
    original = allocation[old]
    for overlap, new, ratio in sorted(choices, reverse=True)[:60]:
        sizes = dict.fromkeys(round(original * ratio * factor) for factor in (1, .78, 1.22, .60, 1.4, .9, 1.1))
        for units in sizes:
            if units > 0:
                yield {**kept, new: units}
        if overlap >= .5 and original > 1:
            yield {**kept, old: original // 2, new: max(1, round(original * ratio / 2))}


def _add_or_resize(allocation, shortlists, caps, rng):
    candidate = allocation.copy()
    for key in rng.sample(sorted(candidate), min(len(candidate), rng.choice((0, 1, 1, 2, 3)))):
        units = candidate[key]
        updated = rng.choice((0, units // 2, units - 1, units + 1, units + 2))
        if updated > 0:
            candidate[key] = updated
        else:
            candidate.pop(key)
    for _ in range(rng.choice((1, 1, 2, 3))):
        key = rng.choice(rng.choice(shortlists))
        cap = caps[key]
        lots = rng.choice((1, max(1, cap // 10), max(1, cap // 5), max(1, cap // 3)))
        candidate[key] = max(candidate.get(key, 0), lots)
    return candidate


def _proposals(result, pool, axis, caps, rng):
    allocations = result.allocations
    counts = result.evaluation.monthly_passes
    shortlists = _shortlists(pool, caps, axis, PHASE_ONE_MONTHS, counts)
    matches = _similar_openings(allocations, pool)
    old_keys = sorted(matches)
    rng.shuffle(old_keys)
    replacements = (_replacements(allocations, key, matches[key]) for key in old_keys)
    substitutions = (item for row in zip_longest(*replacements) for item in row if item)
    while True:
        yield next(substitutions, None) or _add_or_resize(allocations, shortlists, caps, rng)
        yield _add_or_resize(allocations, shortlists, caps, rng)


class _ObservedChanges:
    def __init__(self, source, target):
        self.source = source.allocations
        self.counts = source.evaluation.monthly_passes
        self.target = target
        self.by_month = {}

    def record(self, proposal, evaluation):
        counts = evaluation.monthly_passes
        gained = [index for index, (old, new) in enumerate(zip(self.counts, counts)) if new > old]
        if not gained:
            return
        changes = tuple((key, proposal.get(key, 0)) for key in sorted(self.source.keys() | proposal.keys())
                        if proposal.get(key, 0) != self.source.get(key, 0))
        score = evaluation.score
        for month in gained:
            rank = counts[month], score
            previous = self.by_month.get(month)
            if previous is None or rank > previous[0]:
                self.by_month[month] = rank, changes, counts

    def proposal(self, tried):
        records = dict((changes, counts) for _, changes, counts in self.by_month.values())
        best, best_rank = None, None
        for (left, first), (right, second) in combinations(records.items(), 2):
            changes = dict(left + right)
            if len(changes) < len(left) + len(right):
                continue
            predicted = tuple(max(0, one + two - base) for base, one, two in zip(self.counts, first, second))
            rank = monthly_approval_rank(predicted, self.target)
            if best_rank is not None and rank <= best_rank:
                continue
            proposal = {key: units for key, units in {**self.source, **changes}.items() if units}
            if proposal and _signature(proposal) not in tried:
                best, best_rank = proposal, rank
        return best


def continue_v3_phase_one(incumbent, pool, axis, settings, budget, seed, on_improvement, *,
                          preserve_minimum=False, preserve_months=(), combine_observed=False):
    """Prueba cantidades fijas y guarda cada mejora tras volver a medir toda la campaña."""
    capital = settings["capital"]
    cache_size = max(128, 2 * len(incumbent.allocations))
    measure = partial(
        evaluate, axis=axis, profile=profile(settings["profile_id"]), capital=capital, max_days=120,
        bankroll_eur=settings["bankroll_eur"], evaluation_fee_eur=settings["evaluation_fee_eur"],
        build_growth_series=growth_builder(pool.values(), cache_size=cache_size), months=PHASE_ONE_MONTHS,
        approval_target=settings["monthly_approval_target"], require_feasible_margin=True,
    )
    caps = {key: int((capital + 1e-9) / item.lab.margin_per_unit) for key, item in pool.items()}
    rng = Random(seed)
    best = incumbent
    minimum = min(incumbent.evaluation.monthly_passes) if preserve_minimum else 0
    protected = tuple(PHASE_ONE_MONTHS.index(month) for month in preserve_months)
    source = best
    proposals = _proposals(source, pool, axis, caps, rng)
    observed = _ObservedChanges(source, settings["monthly_approval_target"]) if combine_observed else None
    tried = {_signature(best.allocations)}
    for index in range(1, budget + 1):
        if index % 120 == 1 and best is not source:
            source = best
            proposals = _proposals(source, pool, axis, caps, rng)
            if observed is not None:
                observed = _ObservedChanges(source, observed.target)
        combined = observed.proposal(tried) if observed is not None and index % 4 == 0 else None
        proposal = combined or next(proposals)
        signature = _signature(proposal)
        if signature in tried:
            continue
        tried.add(signature)
        strategies = tuple(pool[key] for key, _ in signature)
        try:
            evaluation = measure(strategies, proposal)
        except CandidateMarginViolation:
            continue
        if observed is not None:
            observed.record(proposal, evaluation)
        counts = evaluation.monthly_passes
        if minimum and min(counts) < minimum:
            continue
        if any(counts[month] < best.evaluation.monthly_passes[month] for month in protected):
            continue
        if evaluation.score > best.evaluation.score:
            best = SearchResult(proposal, evaluation, strategies, target_months=PHASE_ONE_MONTHS)
            if preserve_minimum:
                minimum = min(counts)
            if on_improvement(best, index):
                break
    return best, len(tried) - 1
