import unittest
from datetime import datetime
from types import SimpleNamespace

from mt5_manager.prop.prop_cycle_diagnostics import cycle_diagnostics
from mt5_manager.prop.prop_experiment_service import SEARCH_ENGINES
from mt5_manager.prop.prop_experiment_engine_v4 import search_v4
from mt5_manager.prop.prop_minute_diagnostics import MinuteDiagnostics
from mt5_manager.prop.prop_position_book import MarginAudit, PositionEvent, PropPosition
from mt5_manager.prop.the5ers_hyper_growth_budget import simulate_monthly_campaign
from mt5_manager.prop.the5ers_hyper_growth_engine import GrowthDay
from mt5_manager.prop.the5ers_hyper_growth_rules import HYPER_GROWTH_5K


class PropV4Tests(unittest.TestCase):
    def test_v4_is_an_independent_search_entry(self):
        self.assertIs(SEARCH_ENGINES["v4"], search_v4)
        self.assertIsNot(SEARCH_ENGINES["v3"], search_v4)

    def test_cycle_wait_and_m1_crossing_use_the_same_unmodified_campaign(self):
        days = ("2025-11-30", "2025-12-01")
        opened = datetime(2025, 12, 1, 8)
        closed = datetime(2025, 12, 1, 9)
        position = PropPosition("EURUSD", opened, closed, 1.08, 1.09, 1.0, 1.0, 50000, 1, 30, 500)
        events = (PositionEvent(opened, position, True), PositionEvent(closed, position, False))
        observations = (GrowthDay(0, date=days[0], positions=()), GrowthDay(500, date=days[1], positions=events))
        strategy = SimpleNamespace(lab=SimpleNamespace(origin="AXI", symbol="EURUSD.sa"),
                                   position_events={1: events})
        minute = datetime(2025, 12, 1, 8, 30)
        audit = MinuteDiagnostics({("AXI", "EURUSD.sa"): {minute: 1.072}}, (strategy,), ("2025-12",))
        campaign = simulate_monthly_campaign(observations, days, HYPER_GROWTH_5K, 1000, 52,
                                             margin_audit=MarginAudit(minute_audit=audit))
        baseline = simulate_monthly_campaign(observations, days, HYPER_GROWTH_5K, 1000, 52)
        self.assertEqual(campaign, baseline)
        self.assertEqual(campaign.passed, 1)
        self.assertEqual(audit.payload()["months"][0]["stop_out"], 1)
        self.assertEqual(audit.payload()["months"][0]["complete_minutes"], 1)
        rows = [{"month": "2025-11", "passed": 0}, {"month": "2025-12", "passed": 1}]
        analytical = cycle_diagnostics(campaign, days, rows, 15, ("2025-12",))
        self.assertEqual(analytical["attempts"][0]["wait_hours"], 32)
        self.assertEqual(analytical["months"][0]["wait_hours"], 24)
        self.assertIsNone(analytical["months"][0]["shortfall"])
        self.assertEqual(analytical["months"][1]["median_open_to_end_hours"], 1)
        self.assertEqual(analytical["months"][1]["shortfall"], 14)
