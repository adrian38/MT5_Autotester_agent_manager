import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from mt5_manager.prop.prop_experiment_engine import Evaluation, SearchResult
from mt5_manager.prop.prop_experiment_periods import PHASE_ONE_FROM, PHASE_ONE_TO
from mt5_manager.prop.prop_experiment_resume_v3 import continue_v3_phase_one
from mt5_manager.prop.prop_phase_one_acceptance import PHASE_ONE_CAMPAIGN, PHASE_ONE_MONTHS
from mt5_manager.prop.prop_position_book import CandidateMarginViolation
from tools.prop_v3_checkpoint import eligible_pool, main, read_checkpoint, replay


def checkpoint(**settings):
    return {
        "settings": {**PHASE_ONE_CAMPAIGN, "engine_version": "v3", "source_nodes": ["ic"], **settings},
        "phase_one": {"status": "completed", "from": PHASE_ONE_FROM, "to": PHASE_ONE_TO},
        "allocations": [{"key": "seed", "units": 2}],
    }


class PropV3CheckpointTests(unittest.TestCase):
    def test_reads_real_units_and_the_configured_monthly_target(self):
        settings, allocations = read_checkpoint(checkpoint(monthly_approval_target=17))
        self.assertEqual(settings["monthly_approval_target"], 17)
        self.assertEqual(allocations, {"seed": 2})

    def test_rejects_another_engine_and_another_campaign(self):
        for document, message in ((checkpoint(engine_version="v2"), "V3"),
                                  (checkpoint(bankroll_eur=2000), "Hyper Growth")):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                read_checkpoint(document)

    def test_rejects_duplicate_members_and_boolean_units(self):
        for rows in ([{"key": "seed", "units": 2}] * 2, [{"key": "seed", "units": True}]):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, "cantidades enteras positivas"):
                read_checkpoint({**checkpoint(), "allocations": rows})

    def test_replay_rejects_strategy_outside_the_current_pool(self):
        settings, allocations = read_checkpoint(checkpoint())
        with self.assertRaisesRegex(ValueError, "inventario elegible actual"):
            replay(settings, allocations, {}, object())

    def test_active_only_uses_the_same_portfolio_settings_and_no_live_credentials(self):
        settings, _allocations = read_checkpoint(checkpoint(active_portfolios_only=True))
        with TemporaryDirectory() as directory:
            runtime = Path(directory) / "runtime"
            runtime.mkdir()
            config = {"nodes": [{"id": "ic"}], "live_audit_settings_file": "runtime/audit.json"}
            (runtime / "manager.docker.json").write_text(json.dumps(config), encoding="utf-8")
            with patch("tools.prop_v3_checkpoint.PortfolioCoordinator") as portfolios, patch(
                "tools.prop_v3_checkpoint.LiveAuditSettingsStore",
            ) as audit, patch("tools.prop_v3_checkpoint.ExperimentCoordinator"), patch(
                "tools.prop_v3_checkpoint.PropExperimentCoordinator",
            ) as coordinator:
                coordinator.return_value._allowed_nodes.return_value = ["ic"]
                coordinator.return_value._phase_one_pool.return_value = [], object()
                with eligible_pool(runtime, settings):
                    self.assertIs(portfolios.return_value.live_audit_settings, audit.return_value)
                    path, credentials, _key = audit.call_args.args
                    self.assertEqual(path, runtime / "audit.json")
                    self.assertFalse(credentials.is_file())
                    self.assertEqual(credentials.parent.parent, runtime)

    def test_replay_requires_real_margin_and_the_full_set_of_months(self):
        settings, allocations = read_checkpoint(checkpoint(monthly_approval_target=17))
        strategy = SimpleNamespace(lab=SimpleNamespace(key="seed"), position_events={})
        with patch("tools.prop_v3_checkpoint.evaluate") as measure:
            result = replay(settings, allocations, {"seed": strategy}, object())
        self.assertEqual(result.allocations, allocations)
        self.assertEqual(measure.call_args.kwargs["months"], PHASE_ONE_MONTHS)
        self.assertEqual(measure.call_args.kwargs["approval_target"], 17)
        self.assertIs(measure.call_args.kwargs["require_feasible_margin"], True)

    def test_continuation_keeps_best_feasible_result_and_saves_each_improvement(self):
        settings, allocations = read_checkpoint(checkpoint())
        pool = {key: SimpleNamespace(lab=SimpleNamespace(key=key, margin_per_unit=100), position_events={})
                for key in ("seed", "incoming")}
        original = Evaluation(2, 2, 100, 4, 100, {}, monthly_passes=(2,) * 16)
        weaker = Evaluation(1, 1, 100, 4, 100, {}, monthly_passes=(1,) * 16)
        better = Evaluation(3, 3, 100, 4, 100, {}, monthly_passes=(3,) * 16)
        incumbent = SearchResult(allocations, original, (pool["seed"],))
        drafts = [{"seed": 2}, {"seed": 3}, {"seed": 1}, {"incoming": 2}]
        saved = []
        with patch("mt5_manager.prop.prop_experiment_resume_v3._proposals", return_value=iter(drafts)), patch(
            "mt5_manager.prop.prop_experiment_resume_v3.evaluate",
            side_effect=(CandidateMarginViolation(1, -3), weaker, better),
        ) as measure:
            found, compared = continue_v3_phase_one(incumbent, pool, object(), settings, 4, 1,
                                                    lambda result, attempt: saved.append((result, attempt)))
        self.assertEqual(saved, [(found, 4)])
        self.assertEqual(compared, 3)
        self.assertEqual(found.allocations, {"incoming": 2})
        self.assertEqual(measure.call_count, 3)
        self.assertTrue(all(call.kwargs["require_feasible_margin"] for call in measure.call_args_list))

    def test_continuation_can_protect_an_improved_monthly_minimum(self):
        settings, allocations = read_checkpoint(checkpoint())
        seed = SimpleNamespace(lab=SimpleNamespace(key="seed", margin_per_unit=100), position_events={})

        def result(counts):
            total = sum(counts)
            return Evaluation(total, total, 100, 4, 100, {}, monthly_passes=counts)

        incumbent = SearchResult(allocations, result((6,) * 16), (seed,))
        measurements = (result((5,) + (8,) * 15), result((7,) * 16), result((6,) + (9,) * 15))
        saved = []
        with patch("mt5_manager.prop.prop_experiment_resume_v3._proposals",
                   return_value=iter(({"seed": 3}, {"seed": 4}, {"seed": 5}))), patch(
            "mt5_manager.prop.prop_experiment_resume_v3.evaluate", side_effect=measurements,
        ):
            found, compared = continue_v3_phase_one(
                incumbent, {"seed": seed}, object(), settings, 3, 1,
                lambda proposal, index: saved.append((proposal, index)), preserve_minimum=True,
            )
        self.assertEqual((compared, found.allocations), (3, {"seed": 4}))
        self.assertEqual(saved, [(found, 2)])

    def test_continuation_can_protect_each_selected_month(self):
        settings, allocations = read_checkpoint(checkpoint())
        seed = SimpleNamespace(lab=SimpleNamespace(key="seed", margin_per_unit=100), position_events={})

        def result(first, second, rest):
            counts = (first, second) + (rest,) * 14
            total = sum(counts)
            return Evaluation(total, total, 100, 4, 100, {}, monthly_passes=counts)

        incumbent = SearchResult(allocations, result(7, 8, 5), (seed,))
        measurements = (result(6, 9, 8), result(8, 8, 6), result(7, 8, 9), result(9, 7, 9))
        proposals = iter({"seed": lots} for lots in range(3, 7))
        saved = []
        with patch("mt5_manager.prop.prop_experiment_resume_v3._proposals", return_value=proposals), patch(
            "mt5_manager.prop.prop_experiment_resume_v3.evaluate", side_effect=measurements,
        ):
            found, compared = continue_v3_phase_one(
                incumbent, {"seed": seed}, object(), settings, 4, 1,
                lambda proposal, index: saved.append((proposal, index)), preserve_months=PHASE_ONE_MONTHS[:2],
            )
        self.assertEqual((compared, found.allocations), (4, {"seed": 4}))
        self.assertEqual(saved, [(found, 2)])

    def test_continuation_can_combine_independent_monthly_gains(self):
        settings, allocations = read_checkpoint(checkpoint())
        pool = {key: SimpleNamespace(lab=SimpleNamespace(key=key, margin_per_unit=100), position_events={})
                for key in ("seed", "first", "second")}

        def result(first, second, third):
            counts = (first, second, third) + (6,) * 13
            total = sum(counts)
            return Evaluation(total, total, 100, 4, 100, {}, monthly_passes=counts)

        incumbent = SearchResult(allocations, result(6, 6, 6), (pool["seed"],))
        drafts = [{**allocations, "first": 1}, {**allocations, "second": 1}, {"seed": 3}]
        combined = {**allocations, "first": 1, "second": 1}
        measurements = (result(7, 6, 5), result(6, 7, 5), result(6, 6, 5), result(7, 7, 6))
        saved = []
        with patch("mt5_manager.prop.prop_experiment_resume_v3._proposals", return_value=iter(drafts)), patch(
            "mt5_manager.prop.prop_experiment_resume_v3.evaluate", side_effect=measurements,
        ) as measure:
            found, compared = continue_v3_phase_one(
                incumbent, pool, object(), settings, 4, 1,
                lambda proposal, index: saved.append((proposal, index)), combine_observed=True,
            )
        self.assertEqual((compared, found.allocations), (4, combined))
        self.assertEqual(measure.call_args.args[1], combined)
        self.assertIs(measure.call_args.kwargs["require_feasible_margin"], True)
        self.assertEqual(saved, [(found, 4)])

    def test_cli_retains_monthly_protection_from_a_checkpoint(self):
        month = PHASE_ONE_MONTHS[2]
        document = {**checkpoint(), "continuation": {
            "next_seed": 7, "preserve_minimum": True, "preserve_months": [month], "combine_observed": True,
        }}
        with TemporaryDirectory() as directory:
            start = Path(directory) / "start.json"
            start.write_text(json.dumps(document), encoding="utf-8")
            output = Path(directory) / "continue.json"
            args = ["--checkpoint", str(start), "--output", str(output), "--proposals", "1"]
            evaluation = SimpleNamespace(passed=1)
            with patch("tools.prop_v3_checkpoint.eligible_pool") as eligible, patch(
                "tools.prop_v3_checkpoint.replay", return_value=SimpleNamespace(evaluation=evaluation),
            ), patch("tools.prop_v3_checkpoint.write_checkpoint", return_value=False) as save, patch(
                "tools.prop_v3_checkpoint.continue_v3_phase_one",
                return_value=(SimpleNamespace(evaluation=evaluation), 1),
            ) as continue_search:
                eligible.return_value.__enter__.return_value = {}, object()
                main(args)
                self.assertIs(save.call_args.kwargs["preserve_minimum"], True)
                self.assertIs(continue_search.call_args.kwargs["preserve_minimum"], True)
                self.assertEqual(save.call_args.kwargs["preserve_months"], (month,))
                self.assertEqual(continue_search.call_args.kwargs["preserve_months"], (month,))
                self.assertIs(save.call_args.kwargs["combine_observed"], True)
                self.assertIs(continue_search.call_args.kwargs["combine_observed"], True)
                self.assertEqual(continue_search.call_args.args[5], 7)
                main([*args, "--no-preserve-monthly-minimum", "--preserve-months", "--no-combine-observed"])
                self.assertIs(continue_search.call_args.kwargs["preserve_minimum"], False)
                self.assertEqual(continue_search.call_args.kwargs["preserve_months"], ())
                self.assertIs(continue_search.call_args.kwargs["combine_observed"], False)
