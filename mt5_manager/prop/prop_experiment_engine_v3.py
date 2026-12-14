"""V3 conserva carteras distintas y cruza bloques probados en la campaña."""

from functools import partial
from heapq import nlargest
from itertools import chain, combinations
from random import Random

from .prop_experiment_engine import Evaluation, evaluate, growth_builder, search_compositions
from .prop_experiment_search import CompositionSearchSpace, _lot_probes
from .prop_position_book import CandidateMarginViolation


def _signature(allocation):
    return tuple(sorted(allocation.items()))


def _scaled(allocation, numerator, denominator):
    return {key: max(1, units * numerator // denominator) for key, units in allocation.items()}


def _coverage_rank(result):
    floor = sorted(min(count, result.approval_target) for count in result.monthly_passes)
    return sum(floor[:4]), result.score


def _compacted_allocation(optimizer, allocations):
    baseline = optimizer.measure(allocations).monthly_passes
    current = allocations
    for key in sorted(allocations.keys() - optimizer.required, key=lambda name: (-allocations[name], name)):
        if len(current) == 1:
            break
        proposal = {name: lots for name, lots in current.items() if name != key}
        result = optimizer._screen_margin(proposal, _signature(proposal))
        if result.margin_feasible and all(actual >= needed for actual, needed in zip(result.monthly_passes, baseline)):
            current = proposal
    return current


def _shortlists(strategies, caps, axis, months, counts):
    weak_months = sorted(zip(counts, months))[:5]
    tiers = []
    for _, month in weak_months:
        days = [index for index, day in enumerate(axis.days) if day.startswith(month)]

        def credit(key):
            units = max(1, caps[key] // 3)
            gains = (strategies[key].series[day] * units for day in days)
            return sum(min(600.0, gain) - .55 * max(0.0, -gain - 140.0) for gain in gains)

        tiers.append(nlargest(110, strategies, key=credit))
    return [*tiers, tuple(strategies)]


def _refine_final_coverage(optimizer, allocations, strategies, axis, months):
    optimizer.stage = "Reajustando composición y cobertura V3"
    current = _compacted_allocation(optimizer, allocations)
    best = max((current, allocations), key=optimizer.rank)
    rng = Random(1)
    for _ in range(3):
        previous = best
        best_score = optimizer.rank(best)
        tracked = optimizer.measure(current)
        shortlists = _shortlists(strategies, optimizer.caps, axis, months, tracked.monthly_passes)
        for _ in range(400):
            proposal = current.copy()
            for _ in range(rng.choice((1, 1, 2, 3))):
                key = rng.choice(rng.choice(shortlists))
                cap = optimizer.caps[key]
                lots = rng.choice((1, max(1, cap // 10), max(1, cap // 5), max(1, cap // 3)))
                proposal[key] = max(proposal.get(key, 0), lots)
            result = optimizer._screen_margin(proposal, _signature(proposal))
            if result.score > best_score:
                best = proposal
                best_score = result.score
        if best == previous:
            break
        current = _compacted_allocation(optimizer, best)
        best = max((current, best), key=optimizer.rank)
    return best


class CoverageCompositionSearch(CompositionSearchSpace):
    ENGINE = "V3"
    ROUNDS = 15
    PATIENCE = 5

    def __init__(self, *args, intraday, probe_minimum=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.intraday = intraday
        self.caps = {key: int((self.capital + 1e-9) / margin) for key, margin in self.margins.items()}
        self.minimum_lot_keys = (
            frozenset(key for key, cap in self.caps.items() if not cap)
            if intraday and probe_minimum else frozenset()
        )
        self.single_lots = {}
        self.month_leaders = ()
        self._screened_out = set()

    def measure(self, allocation):
        signature = _signature(allocation)
        if signature in self._screened_out:
            # A later refinement may need the monthly breakdown of an infeasible parent.
            self.scores[signature] = self.evaluate(allocation)
            self._screened_out.remove(signature)
        return super().measure(allocation)

    def _screen_margin(self, allocation, signature):
        if not self.intraday:
            return self.measure(allocation)
        if signature not in self.scores:
            try:
                result = self.evaluate(allocation, require_feasible_margin=True)
            except CandidateMarginViolation as rejected:
                self._screened_out.add(signature)
                result = Evaluation(0, 0, 0, 0, 0, {}, margin_rejections=rejected.rejections,
                                    minimum_free_margin=rejected.minimum_free)
            self._record_evaluation(signature, result)
        return self.scores[signature]

    def _single_proposals(self, base):
        measured = []
        for key, cap in self.caps.items():
            if not self.intraday:
                cap = self.capacity(key, {name: lots for name, lots in base.items() if name != key})
            if not cap:
                if key in self.minimum_lot_keys:
                    allocation = {**base, key: 1}
                    result = self._screen_margin(allocation, _signature(allocation))
                    if result.margin_feasible:
                        measured.append((key, 1, result))
                continue
            lots = sorted({*_lot_probes(cap), max(1, cap * 2 // 3)})
            results = [(key, units, self.measure({**base, key: units})) for units in lots]
            measured.extend(row for row in results if row[2].margin_feasible)
            self.single_lots[key] = max(results, key=lambda row: row[2].score)[1]
        if measured:
            self.month_leaders = tuple(self._rank_month(measured, index)
                                       for index in range(len(measured[0][2].monthly_passes)))
        return measured

    def _rank_month(self, scored, index):
        best = {}
        for key, units, result in scored:
            count = result.monthly_passes[index]
            if count:
                row = ((count, result.score), units)
                if key not in best or row[0] > best[key][0]:
                    best[key] = row
        return tuple((key, best[key][1]) for key in nlargest(24, best, key=lambda key: best[key][0]))

    def _anchors(self, scored):
        by_score = nlargest(18, scored, key=lambda row: row[2].score)
        by_coverage = nlargest(8, scored, key=lambda row: _coverage_rank(row[2]))
        monthly = (leader for month in self.month_leaders for leader in month[:1])
        seeds = {}
        for key, lots in chain(((row[0], row[1]) for row in by_score[:6]), monthly,
                               ((row[0], row[1]) for row in (*by_coverage, *by_score))):
            seeds.setdefault(key, lots)
        return tuple(seeds.items())[:20]

    def _partners(self, allocation, ranked, *, wide=False):
        measured = self.measure(allocation)
        weak = sorted(range(len(measured.monthly_passes)), key=measured.monthly_passes.__getitem__)[:5]
        by_month = (row for index in weak for row in self.month_leaders[index][:12 if wide else 5])
        minimum_lots = ((key, 1) for key in sorted(self.minimum_lot_keys))
        choices = dict.fromkeys(chain(by_month, ranked[:96 if wide else 12], minimum_lots))
        return [(key, hint) for key, hint in choices if key not in allocation]

    def _additions(self, allocation, partners):
        for key, hint in partners:
            capacity = self.capacity(key, allocation)
            if not self.intraday:
                if not capacity:
                    continue
                hint = min(hint, capacity)
            for units in sorted({1, max(1, hint // 2), hint, min(capacity, hint)} - {0}):
                yield {**allocation, key: units}

    def _neighbors(self, current, ranked):
        partners = self._partners(current, ranked)
        minimum_lots = [row for row in partners if row[0] in self.minimum_lot_keys]
        yield from self._additions(current, partners)
        yield from self._additions(_scaled(current, 2, 3), dict.fromkeys(chain(partners[:12], minimum_lots)))
        yield from self.lot_changes(current, ())
        removable = sorted(current.keys() - self.required,
                           key=lambda key: (-self.margins[key] * current[key], key))
        for key in removable[:3]:
            remaining = {name: units for name, units in current.items() if name != key}
            yield from self._additions(remaining, dict.fromkeys(chain(partners[:10], minimum_lots)))

    def _cross_blocks(self, frontier):
        for left, right in combinations(frontier[:10], 2):
            parents = ((left, right), (right, left))
            for parent, donor in parents:
                new_members = {key: units for key, units in donor.items() if key not in parent}
                if len(new_members) >= 2:
                    yield {**_scaled(parent, 2, 3), **_scaled(new_members, 1, 2)}
                    yield {**_scaled(parent, 1, 2), **_scaled(new_members, 2, 3)}

    def _frontier(self, proposals, seen):
        eligible = {}
        for allocation in proposals:
            signature = _signature(allocation)
            if signature in seen or signature in eligible:
                continue
            if not self.intraday and not self.fits(allocation):
                continue
            measured = self._screen_margin(allocation, signature)
            if measured.margin_feasible:
                eligible[signature] = allocation, measured
        leaders, members_seen = {}, {}
        lanes = (
            (8, lambda result: result.score),
            (5, _coverage_rank),
            (4, lambda result: (result.passed / max(result.median_days, 1), result.score)),
            (4, lambda result: (result.pass_rate, result.passed, result.score)),
        )
        for width, rank in lanes:
            for allocation, _ in nlargest(width * 3, eligible.values(), key=lambda row: rank(row[1])):
                signature = _signature(allocation)
                members = frozenset(allocation)
                if signature not in leaders and members_seen.get(members, 0) < 2:
                    leaders[signature] = allocation
                    members_seen[members] = members_seen.get(members, 0) + 1
                    width -= 1
                    if not width:
                        break
        return tuple(leaders.values())

    def run(self, _incumbent=None):
        base = dict.fromkeys(sorted(self.required), 1)
        self.stage = f"Evaluando estrategias y lotes {self.ENGINE}"
        scored = self._single_proposals(base)
        self.seed_leaders = self._anchors(scored)
        ranked = sorted(self.single_lots.items(), key=lambda row: self.rank({**base, row[0]: row[1]}), reverse=True)
        starts = [{**base, key: units} for key, units in self.seed_leaders]
        if base:
            starts.append(base)
        self.stage = f"Búsqueda {self.ENGINE} de parejas por cobertura mensual"
        pairs = (candidate for anchor in starts for candidate in self._additions(
            anchor, self._partners(anchor, ranked, wide=True)))
        frontier, seen = self._frontier(chain(starts, pairs), set()), set()
        if not frontier:
            raise ValueError("Ninguna composición inicial sostuvo todas sus posiciones con el margen libre")
        stale = 0
        best = max(result.score for result in self.scores.values())
        self.stage = f"Búsqueda {self.ENGINE} de carteras y cruces"
        for _ in range(self.ROUNDS):
            if not frontier or stale >= self.PATIENCE:
                break
            seen.update(map(_signature, frontier))
            neighbors = (proposal for allocation in frontier for proposal in self._neighbors(allocation, ranked))
            frontier = self._frontier(chain(neighbors, self._cross_blocks(frontier)), seen)
            improved = max(result.score for result in self.scores.values())
            stale = 0 if improved > best else stale + 1
            best = improved
        signature = max(self.scores, key=lambda key: self.scores[key].score)
        return dict(signature), self.scores[signature]


def search_v3(strategies, axis, profile, settings, progress=None, required_keys=None, *, monthly_window=None):
    factory = partial(CoverageCompositionSearch,
                      intraday=all(item.position_events is not None for item in strategies),
                      probe_minimum=profile.profile_id == 'the5ers-growth')
    evaluator = partial(evaluate, build_growth_series=growth_builder(strategies))
    return search_compositions(strategies, axis, profile, settings, progress, required_keys,
                               optimizer_factory=factory, evaluator=evaluator,
                               monthly_window=monthly_window, final_refiner=_refine_final_coverage)
