"""V2 search and persistent evidence use the same Prop campaign contract."""

from __future__ import annotations

import os
import tempfile
import unittest
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from random import Random
from unittest.mock import patch

from mt5_manager.experiment.experiment_lab import LabAxis
from mt5_manager.experiment.experiment_seed_sets import single_report_strategy
from mt5_manager.prop.prop_experiment_cache import PropEvidenceCache
from mt5_manager.prop.prop_experiment_engine import Evaluation, evaluate, executable_pool, result_payload, search
from mt5_manager.prop.prop_experiment_engine_v2 import AdaptiveCompositionSearch, _growth_builder, search_v2
from mt5_manager.prop.prop_experiment_engine_v3 import CoverageCompositionSearch, search_v3
from mt5_manager.prop.prop_experiment_periods import _observed_daily_margins
from mt5_manager.prop.prop_experiment_search import CompositionSearch, CompositionSearchSpace
from mt5_manager.prop.prop_experiment_service import DEFAULT_SETTINGS, PropExperimentCoordinator
from mt5_manager.prop.prop_intraday_search import refine_intraday_composition
from mt5_manager.prop.prop_position_book import CandidateMarginViolation, PositionEvent, PropPosition
from mt5_manager.prop.prop_profiles import profile
from portfolio_manager.ubs_portfolio import ClosedTrade, PeriodReport

from .test_prop_experiment import _strategy


class PropEvidenceCacheTests(unittest.TestCase):
    def test_report_round_trip_refresh_and_file_change(self):
        opened = datetime(2025, 1, 2, 8)
        closed = opened + timedelta(hours=2)
        trade = ClosedTrade(opened, closed, 'EURUSD', 0.01, 45.0, commission=-1.0,
                            open_price=1.09, close_price=1.1, side='buy', currency='USD')
        period = PeriodReport('OHLC', 2025, 2026, 'EURUSD', 'H1', [0.0, 44.0],
                              44.0, 0.0, 0.0, float('inf'), 44.0, 1,
                              closed_trades=[trade], pnl_points_001=[(closed, 44.0)],
                              backtest_start='2025-01-01', backtest_end='2026-05-21')
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'prop.sqlite3'
            report = path.with_suffix('.htm')
            report.write_text('first', encoding='utf-8')
            with patch('mt5_manager.prop.prop_experiment_cache._load_period', return_value=period) as load:
                with PropEvidenceCache(path) as cold:
                    self.assertEqual(cold.read_period(report), period)
                with PropEvidenceCache(path) as warm:
                    restored = warm.read_period(report)
                    self.assertEqual(restored, period)
                    self.assertEqual((warm.hits, warm.misses), (1, 0))
                load.assert_called_once_with(report)
                seed = single_report_strategy(restored, {}, 'a.set', 'a', 'seed_accepted', report_path=str(report))
                self.assertEqual(seed.report_2025_2026.period_name, 'seed')
                self.assertEqual(seed.closed_trades_2020_2026, [trade])
                with PropEvidenceCache(path, refresh=True) as forced:
                    forced.read_period(report)
                    forced.read_period(report)
                self.assertEqual(load.call_count, 2)
                report.write_text('replaced with a new report', encoding='utf-8')
                with PropEvidenceCache(path) as changed:
                    changed.read_period(report)
                self.assertEqual(load.call_count, 3)

    def test_grid_refresh_reads_the_set_even_when_its_signature_does_not_change(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'prop.sqlite3'
            set_path = path.with_name('strategy.set')
            set_path.write_text('EnableGrid=0', encoding='utf-8')
            stamp = set_path.stat().st_mtime_ns
            with PropEvidenceCache(path) as cold:
                self.assertFalse(cold.is_grid(str(set_path)))
            set_path.write_text('EnableGrid=1', encoding='utf-8')
            os.utime(set_path, ns=(stamp, stamp))
            with PropEvidenceCache(path, refresh=True) as forced:
                self.assertTrue(forced.is_grid(str(set_path)))
            with PropEvidenceCache(path) as warm:
                self.assertTrue(warm.is_grid(str(set_path)))
                self.assertEqual(warm.hits, 1)


class PropV2SearchTests(unittest.TestCase):
    def test_intraday_refinement_considers_switches_outside_the_daily_margin_limit(self):
        days = ("2025-01-02", "2025-01-03")
        axis = LabAxis(days, (0, 0), 1)
        items = executable_pool([_strategy(key, 1, (100, 100)) for key in ("a", "b", "c")], set(), set())
        by_key = {item.lab.key: replace(item, position_events={}) for item in items}

        def replay(allocation):
            rejected = "c" in allocation
            passes = 15 if rejected else 8 if "b" in allocation else 2
            return Evaluation(passes, passes, 100, 1, 100, {}, margin_rejections=int(rejected),
                              monthly_passes=(passes,))

        optimizer = CompositionSearchSpace(dict.fromkeys(by_key, 3000), 5000, {"a"}, replay, None)
        winner = refine_intraday_composition(optimizer, {"a": 1}, by_key, axis, ("2025-01",))
        self.assertEqual(winner, {"a": 1, "b": 1})
        self.assertFalse(optimizer.fits(winner))
        self.assertTrue(optimizer.measure(winner).margin_feasible)

    def test_v2_partner_selection_looks_for_approvals_in_the_month_with_a_deficit(self):
        keys = ["current", *(str(index) for index in range(25))]
        evaluation = Evaluation(15, 15, 100, 1, 100, {}, monthly_passes=(15, 0))
        optimizer = AdaptiveCompositionSearch(
            dict.fromkeys(keys, 1), 5000, set(), lambda _proposal: evaluation, None,
            series=dict.fromkeys(keys, (0.0,)), symbols=dict.fromkeys(keys, "EURUSD"),
        )
        ranked = [(key, 1) for key in keys]
        optimizer.single_months = dict.fromkeys(keys, (2, 0))
        optimizer.single_months["24"] = (0, 3)
        self.assertIn(("24", 1), optimizer._partners({"current": 1}, ranked))

    def test_all_engines_favor_monthly_target_over_total_and_exclude_partial_month(self):
        days = tuple((date(2025, 1, 1) + timedelta(days=i)).isoformat() for i in range(84))
        axis = LabAxis(days, (0,) * 31 + (1,) * 28 + (2,) * 25, 3)
        burst = (500,) * 20 + (0,) * 39 + (500,) * 25
        steady = (500,) * 15 + (0,) * 16 + (500,) * 15 + (0,) * 38
        labs = [replace(_strategy(key, 10, series), margin_per_unit=5000)
                for key, series in (("burst", burst), ("steady", steady))]
        items = executable_pool(labs, set(), set())
        program = profile('the5ers-growth')
        settings = {'capital': 5000}

        for engine in (search, search_v2, search_v3):
            with self.subTest(engine=engine.__name__):
                by_total = engine(items, axis, program, settings)
                by_month = engine(items, axis, program, settings, monthly_window=('2025-01-01', '2025-03-26'))
                self.assertEqual(by_total.allocations, {"burst": 1})
                self.assertEqual(by_month.allocations, {"steady": 1})
                self.assertGreater(by_total.evaluation.passed, by_month.evaluation.passed)
                self.assertEqual(result_payload(by_month)["evaluation"]["monthly_target"], {
                    "target": 15, "met": 2, "median": 15, "minimum": 15,
                    "approvals": {"2025-01": 15, "2025-02": 15},
                })
                with_higher_target = engine(items, axis, program, {**settings, "monthly_approval_target": 16},
                                            monthly_window=('2025-01-01', '2025-03-26'))
                self.assertEqual(with_higher_target.evaluation.monthly_rank, (-2, 0))
                self.assertEqual(result_payload(with_higher_target)["evaluation"]["monthly_target"]["target"], 16)

    def test_v3_runs_independently_and_keeps_required_strategies(self):
        days = tuple((date(2025, 1, 1) + timedelta(days=i)).isoformat() for i in range(31))
        axis = LabAxis(days, (0,) * 31, 1)
        items = executable_pool([_strategy("a", 500, (200,) * 31), _strategy("b", 500, (300,) * 31)],
                                set(), set())
        with patch.object(CompositionSearch, "run", side_effect=AssertionError("V3 ejecutó V1")), \
                patch.object(AdaptiveCompositionSearch, "run", side_effect=AssertionError("V3 ejecutó V2")):
            found = search_v3(items, axis, profile("the5ers-growth"), {"capital": 5000}, required_keys={"a"},
                              monthly_window=("2025-01-01", "2025-02-01"))
        self.assertIn("a", found.allocations)
        self.assertGreater(found.evaluation.passed, 0)

    def test_v3_checks_the_real_minimum_lot_when_daily_margin_overestimates_it(self):
        axis = LabAxis(("2025-01-02",), (0,), 1)
        start = datetime(2025, 1, 2, 8)
        middle, end = start + timedelta(hours=1), start + timedelta(hours=2)
        first = PropPosition("EURUSD", start, middle, 100, 100.4, 1, 1, 750, 1, 25, 300)
        second = PropPosition("EURUSD", middle, end, 100.4, 100.8, 1, 1, 750, 1, 25, 300)
        blocked = PropPosition("EURUSD", start, end, 100, 101, 1, 1, 2000, 1, 25, 2000)
        groups = {
            "admitted": (PositionEvent(start, first, True), PositionEvent(middle, second, True),
                         PositionEvent(middle, first, False), PositionEvent(end, second, False)),
            "blocked": (PositionEvent(start, blocked, True), PositionEvent(end, blocked, False)),
        }
        items = []
        for key, events in groups.items():
            daily = _observed_daily_margins({0: events}, 1)
            lab = replace(_strategy(key, 0, (0,)), margin_per_unit=daily[0])
            items.append(replace(executable_pool([lab], set(), set())[0], position_events={0: events},
                                 margin_by_day=daily))
            self.assertGreater(daily[0], 5000)

        settings = {**DEFAULT_SETTINGS, "engine_version": "v3"}
        with tempfile.TemporaryDirectory() as temporary:
            coordinator = PropExperimentCoordinator([], Path(temporary) / "prop.json", lambda _: None)
            with (patch.object(coordinator, "_load_executable", return_value=(items, axis, [], {}, None, Counter())),
                  patch("mt5_manager.prop.prop_experiment_service.replay_window", return_value=(items, axis, []))):
                candidates, _, _, _, discarded = coordinator._phase_one_pool(settings)
                self.assertEqual(candidates, items)
                self.assertEqual(discarded, Counter())
                self.assertEqual(coordinator._phase_one_pool({**settings, "engine_version": "v2"})[0], items)
        result = search_v3(candidates, axis, profile("the5ers-growth"), settings,
                           monthly_window=("2025-01-01", "2025-02-01"))
        self.assertEqual(result.allocations, {"admitted": 1})
        self.assertEqual(result.evaluation.monthly_passes, (1,))
        self.assertTrue(result.evaluation.margin_feasible)

    def test_v3_tries_more_than_one_lot_when_daily_margin_overestimates_it(self):
        axis = LabAxis(("2025-01-02",), (0,), 1)
        start = datetime(2025, 1, 2, 8)
        middle, end = start + timedelta(hours=1), start + timedelta(hours=2)
        first = PropPosition("EURUSD", start, middle, 100, 100.6, 1, 1, 500, 1, 25, 300)
        second = PropPosition("EURUSD", middle, end, 100.6, 101.2, 1, 1, 500, 1, 25, 300)
        later, close = end + timedelta(hours=1), end + timedelta(hours=2)
        third = PropPosition("EURUSD", later, close, 101.2, 101.8, 1, 1, 500, 1, 25, 300)
        events = {0: (PositionEvent(start, first, True), PositionEvent(middle, second, True),
                      PositionEvent(middle, first, False), PositionEvent(end, second, False),
                      PositionEvent(later, third, True), PositionEvent(close, third, False))}
        daily = _observed_daily_margins(events, 1)
        self.assertGreater(daily[0], 2500)
        self.assertLess(daily[0], 5000)
        lab = replace(_strategy("a", 0, (0,)), margin_per_unit=daily[0])
        item = executable_pool([lab], set(), set())[0]
        item = replace(item, position_events=events, margin_by_day=daily)

        result = search_v3([item], axis, profile("the5ers-growth"), {"capital": 5000},
                           monthly_window=("2025-01-01", "2025-02-01"))

        self.assertEqual(result.allocations, {"a": 2})
        self.assertEqual(result.evaluation.monthly_passes, (2,))
        self.assertTrue(result.evaluation.margin_feasible)

    def test_v3_tries_the_minimum_lot_with_another_strategy(self):
        def replay(allocation, *, require_feasible_margin=False):
            if allocation == {"b": 1}:
                if require_feasible_margin:
                    raise CandidateMarginViolation(1, 200)
                return Evaluation(1, 1, 100, 1, 100, {}, margin_rejections=1, monthly_passes=(1,))
            passed = 15 if allocation == {"a": 1, "b": 1} else 2
            return Evaluation(passed, passed, 100, 1, 100, {}, monthly_passes=(passed,))

        optimizer = CoverageCompositionSearch({"a": 3000, "b": 8000}, 5000, set(), replay, None,
                                              intraday=True, probe_exact_lots=True)
        allocation, result = optimizer.run()
        self.assertEqual(allocation, {"a": 1, "b": 1})
        self.assertEqual(result.monthly_passes, (15,))
        self.assertTrue(result.margin_feasible)

    def test_v3_tries_an_extra_lot_in_a_combination_with_zero_estimated_capacity(self):
        def replay(allocation, *, require_feasible_margin=False):
            if allocation.get("a", 0) > 1 or allocation.get("b", 0) > (2 if "a" in allocation else 1):
                if require_feasible_margin:
                    raise CandidateMarginViolation(1, -100)
                return Evaluation(1, 1, 100, 1, 100, {}, margin_rejections=1, monthly_passes=(1,))
            passed = 15 if allocation == {"a": 1, "b": 2} else 2 * len(allocation)
            return Evaluation(passed, passed, 100, 1, 100, {}, monthly_passes=(passed,))

        optimizer = CoverageCompositionSearch({"a": 3000, "b": 3000}, 5000, set(), replay, None,
                                              intraday=True, probe_exact_lots=True)
        self.assertEqual(optimizer.capacity("b", {"a": 1}), 0)

        allocation, result = optimizer.run()

        self.assertEqual(allocation, {"a": 1, "b": 2})
        self.assertEqual(result.monthly_passes, (15,))
        self.assertTrue(result.margin_feasible)

    def test_v3_replays_an_infeasible_parent_when_its_monthly_breakdown_is_needed(self):
        calls = []

        def replay(_allocation, *, require_feasible_margin=False):
            calls.append(require_feasible_margin)
            if require_feasible_margin:
                raise CandidateMarginViolation(1, 200)
            return Evaluation(1, 1, 100, 1, 100, {}, margin_rejections=1, monthly_passes=(1,))

        optimizer = CoverageCompositionSearch({"a": 100}, 5000, set(), replay, None, intraday=True)
        candidate, signature = {"a": 1}, (("a", 1),)
        self.assertFalse(optimizer._screen_margin(candidate, signature).margin_feasible)
        optimizer._screen_margin(candidate, signature)
        self.assertEqual(optimizer.measure(candidate).monthly_passes, (1,))
        self.assertEqual(len(optimizer.scores), 1)
        self.assertEqual(calls, [True, False])

    def test_adjustment_checks_when_positions_overlap_instead_of_summing_daily_peaks(self):
        days = tuple((date(2025, 1, 1) + timedelta(days=i)).isoformat() for i in range(31))
        axis = LabAxis(days, (0,) * 31, 1)
        labs = [replace(_strategy(key, 10, (155,) * 31), margin_per_unit=2500) for key in ("a", "b")]
        items = executable_pool(labs, set(), set())
        for index, item in enumerate(items):
            events = {}
            for day, date_value in enumerate(days):
                opened = datetime.fromisoformat(date_value).replace(hour=8 + 4 * index)
                closed = opened + timedelta(hours=1)
                position = PropPosition(item.lab.key, opened, closed, 100, 100.25, 1, 1, 600, 1, 25, 155)
                events[day] = (PositionEvent(opened, position, True), PositionEvent(closed, position, False))
            items[index] = replace(item, position_events=events, margin_by_day=(2500,) * 31)

        for engine in (search, search_v2):
            with self.subTest(engine=engine.__name__):
                program = profile('the5ers-growth')
                settings = {'capital': 5000}
                before = engine(items, axis, program, settings, required_keys={"a", "b"})
                after = engine(items, axis, program, settings, required_keys={"a", "b"},
                               monthly_window=('2025-01-01', '2025-02-01'))
                self.assertEqual(before.allocations, {"a": 1, "b": 1})
                self.assertGreater(sum(after.allocations.values()), 2)
                self.assertGreater(after.evaluation.passed, before.evaluation.passed)
                self.assertTrue(after.evaluation.margin_feasible)

    def test_finds_a_composition_with_more_and_faster_approvals(self):
        days = tuple((date(2025, 1, 1) + timedelta(days=i)).isoformat() for i in range(32))
        axis = LabAxis(days, (0,) * 31 + (1,), 2)
        rng = Random(1)
        labs = [replace(_strategy(str(i), 10, tuple(rng.randrange(-180, 270, 20) for _ in days)),
                        margin_per_unit=750) for i in range(5)]
        items = executable_pool(labs, set(), set())
        program = profile('the5ers-growth')
        settings = {'capital': 5000}
        before = search(items, axis, program, settings)
        after = search_v2(items, axis, program, settings)
        self.assertGreater(after.evaluation.passed, before.evaluation.passed)
        self.assertLess(after.evaluation.median_days, before.evaluation.median_days)
        repaired = search_v2(items, axis, program, settings, required_keys={'2'})
        self.assertIn('2', repaired.allocations)

    def test_v2_searches_independently_of_v1(self):
        days = tuple((date(2025, 1, 1) + timedelta(days=i)).isoformat() for i in range(32))
        axis = LabAxis(days, (0,) * 31 + (1,), 2)
        program = profile('the5ers-growth')
        settings = {'capital': 5000}
        rng = Random(33)
        labs = [replace(_strategy(str(i), 10, tuple(rng.randrange(-180, 270, 20) for _ in days)),
                        margin_per_unit=rng.choice((300, 500, 750, 1000))) for i in range(8)]
        items = executable_pool(labs, set(), set())
        with patch.object(CompositionSearch, 'run', side_effect=AssertionError('V2 ejecutó V1')):
            result = search_v2(items, axis, program, settings)
        self.assertTrue(result.evaluation.margin_feasible)
        self.assertGreater(result.evaluation.passed, 0)

    def test_restarts_end_when_kicks_stop_measuring_new_compositions(self):
        days = tuple((date(2025, 1, 1) + timedelta(days=i)).isoformat() for i in range(32))
        axis = LabAxis(days, (0,) * 31 + (1,), 2)
        rng = Random(33)
        labs = [replace(_strategy(str(i), 10, tuple(rng.randrange(-180, 270, 20) for _ in days)),
                        margin_per_unit=rng.choice((300, 500, 750, 1000))) for i in range(8)]
        items = executable_pool(labs, set(), set())
        messages = []
        # On the real pool the budget was never reached and the kicks spun all night on known ground.
        with patch.object(AdaptiveCompositionSearch, 'RESTART_BUDGET', 10 ** 9), \
                patch.object(AdaptiveCompositionSearch, 'RESTART_KICKS', 10 ** 4):
            search_v2(items, axis, profile('the5ers-growth'), {'capital': 5000}, messages.append)
        restarts = [message for message in messages if message.startswith('Reinicios V2 · ')]
        self.assertTrue(restarts)
        self.assertLess(len(restarts), 100)

    def test_lazy_position_days_match_the_original_campaign(self):
        start = datetime(2025, 1, 31, 8)
        end = start + timedelta(hours=2)
        days = ('2025-01-31', '2025-02-03', '2025-02-04')
        axis = LabAxis(days, (0, 1, 1), 2)
        items = executable_pool([_strategy(key, 10, (0, 0, 0)) for key in ('a', 'b')], set(), set())
        for index, (item, pnl) in enumerate(zip(items, (-150.0, 600.0))):
            position = PropPosition(item.lab.key, start, end, 100, 100 + pnl / 100, 1, 1, 100, 1, 25, pnl)
            items[index] = replace(item, position_events={0: (
                PositionEvent(start, position, True), PositionEvent(end, position, False),
            )})
        build = _growth_builder(items)
        program = profile('the5ers-growth')
        for units in ({'a': 1, 'b': 1}, {'a': 2, 'b': 1}, {'a': 10, 'b': 1}):
            expected = evaluate(items, units, axis, program, 5000, 120)
            self.assertEqual(evaluate(items, units, axis, program, 5000, 120, build_growth_series=build), expected)
