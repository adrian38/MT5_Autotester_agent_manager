import unittest
from dataclasses import replace
from datetime import datetime
from unittest.mock import patch

from mt5_manager.experiment.experiment_lab import LabAxis
from mt5_manager.prop.prop_campaign_clock import phase_one_trade_times
from mt5_manager.prop.prop_execution import destination_contract
from mt5_manager.prop.prop_experiment_engine import PropStrategy
from mt5_manager.prop.prop_experiment_inputs import load_executable
from portfolio_manager.ubs_portfolio import ClosedTrade

from .test_prop_experiment import _strategy


class PropCampaignClockTests(unittest.TestCase):
    def test_only_roboforex_moves_during_the_different_dst_weeks(self):
        cases = (
            ("2025-03-07T15:10:00", "2025-03-07T15:10:00"),
            ("2025-03-10T15:10:00", "2025-03-10T16:10:00"),
            ("2025-03-31T15:10:00", "2025-03-31T15:10:00"),
            ("2025-10-27T15:10:00", "2025-10-27T16:10:00"),
            ("2025-11-03T15:10:00", "2025-11-03T15:10:00"),
            ("2026-03-09T15:10:00", "2026-03-09T16:10:00"),
        )
        for before, after in cases:
            with self.subTest(before=before):
                original, shifted = map(datetime.fromisoformat, (before, after))
                trade = ClosedTrade(None, original, "EURUSD", .01, 1.)
                self.assertEqual(phase_one_trade_times([trade], "ROBOFOREX")[0].close_time, shifted)
                self.assertEqual(phase_one_trade_times([trade], "AXI"), (trade,))

    def test_open_and_close_are_converted_independently_across_dst(self):
        opened = datetime.fromisoformat("2025-10-24T22:30:00")
        closed = datetime.fromisoformat("2025-10-27T23:10:00")
        trade = ClosedTrade(opened, closed, "EURUSD", .01, 1., open_price=1.1, close_price=1.12)
        aligned, = phase_one_trade_times([trade], "RoboForex")
        self.assertEqual(aligned, replace(trade, close_time=datetime.fromisoformat("2025-10-28T00:10:00")))

    def test_phase_one_pool_aligns_exchange_rates_before_using_them(self):
        opened = datetime(2025, 3, 10, 15, 10)
        trade = ClosedTrade(opened, opened.replace(minute=12), "EURUSD", .01, 1.,
                            open_price=1.12, close_price=1.13, currency="USD")
        strategy = PropStrategy(replace(_strategy("seed", 1, (1,)), origin="ROBOFOREX"), "seed", 1., (1,),
                                closed_trades=(trade,), prop_contract=destination_contract("EURUSD"))
        axis = LabAxis(("2025-03-10",), (0,), 1)
        with patch("mt5_manager.prop.prop_experiment_inputs.load_pool", return_value=([strategy], axis, [], {})), patch(
            "mt5_manager.prop.prop_experiment_inputs.credible_pool", side_effect=lambda rows, *_a, **_kw: (rows, []),
        ), patch("mt5_manager.prop.prop_experiment_inputs.load_fx_reference", return_value=[]):
            current, _, _, _, rates, _ = load_executable(
                {"historical": False, "include_grids": False}, None, None, None, None,
            )
            historical, *_ = load_executable(
                {"historical": True, "include_grids": False}, None, None, None, None,
            )
        self.assertEqual(current[0].closed_trades[0].open_time, opened.replace(hour=16))
        self.assertIsNone(rates.at("USD", opened))
        self.assertAlmostEqual(rates.at("USD", opened.replace(hour=16)), 1 / 1.12)
        self.assertEqual(historical[0].closed_trades, (trade,))
