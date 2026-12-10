import unittest
from types import SimpleNamespace
from unittest.mock import patch

from mt5_manager.prop.prop_experiment_periods import PHASE_ONE_FROM, PHASE_ONE_TO
from mt5_manager.prop.prop_phase_one_acceptance import PHASE_ONE_CAMPAIGN, PHASE_ONE_MONTHS
from tools.prop_v3_checkpoint import read_checkpoint, replay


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

    def test_replay_requires_real_margin_and_the_full_set_of_months(self):
        settings, allocations = read_checkpoint(checkpoint(monthly_approval_target=17))
        strategy = SimpleNamespace(lab=SimpleNamespace(key="seed"), position_events={})
        with patch("tools.prop_v3_checkpoint.evaluate") as measure:
            result = replay(settings, allocations, {"seed": strategy}, object())
        self.assertEqual(result.allocations, allocations)
        self.assertEqual(measure.call_args.kwargs["months"], PHASE_ONE_MONTHS)
        self.assertEqual(measure.call_args.kwargs["approval_target"], 17)
        self.assertIs(measure.call_args.kwargs["require_feasible_margin"], True)
