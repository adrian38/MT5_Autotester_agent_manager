from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from mt5_manager.live_audit import live_audit_valleys


class PortfolioValleyTests(unittest.TestCase):
    def test_equal_trade_windows_keep_order_and_count_net_and_drawdown_separately(self):
        windows = live_audit_valleys._comparable_windows([3, -4] * 20, 9, -6, 8)
        self.assertEqual(windows, {
            "count": 32, "trades": 9, "median_net": -4.5,
            "net_at_least_as_low": 16, "depth_at_least_as_high": 16,
        })
        self.assertIsNone(live_audit_valleys._comparable_windows([3, -4] * 18, 9, -6, 8))

    def test_tester_can_exceed_the_historical_valley_with_positive_net_profit(self):
        trades = [
            {"close_time": f"2026-12-0{day}", "volume": volume, "profit": profit}
            for day, volume, profit in [(3, 5, 95), (1, 5, 30), (2, 4, -85.104)]
        ]
        reference = {"lot": 5, "depths": [63.50, 52.75, 50.15]}
        result = live_audit_valleys.tester_valley(trades, reference)
        self.assertEqual((result["depth"], result["net"]), (106.38, 18.62))
        self.assertTrue(result["exceeded"])
        self.assertFalse(live_audit_valleys.tester_valley(
            trades, {**reference, "depths": [106.38]},
        )["exceeded"])

    def test_tester_valley_marks_missing_inputs_without_inventing_a_comparison(self):
        trade = {"close_time": "2026-12-01", "volume": 5, "profit": -100}
        result = live_audit_valleys.tester_valley([trade], {"lot": 5, "depths": None})
        self.assertEqual(result["depth"], 100)
        self.assertFalse(result["exceeded"])
        result = live_audit_valleys.tester_valley(
            [{**trade, "volume": 0}], {"lot": 5, "depths": [63.50]},
        )
        self.assertIsNone(result["depth"])
        self.assertFalse(result["exceeded"])

    def test_scales_each_closed_trade_to_the_saved_lot_of_the_audited_variant(self):
        matching = {
            "candidate_id": "AXI/STANDARD:10751", "set_name": "nasdaq.set",
            "variant_key": "balanced", "lot": 0.04, "set_path": "nasdaq.set",
        }
        source = Mock(project=Path("agent"))
        source.saved_portfolio_detail.return_value = {"portfolio": {
            "manual_portfolio": True,
            "members": [{**matching, "variant_key": "aggressive", "lot": 0.12}, matching],
        }}
        start = datetime(2026, 1, 1)
        trades = [
            SimpleNamespace(close_time=start + timedelta(days=day), size=size, profit_loss=profit)
            for day, (size, profit) in enumerate([
                (0.01, -10), (0.01, 12), (0.02, -10), (0.02, 12),
                (0.04, -8), (0.04, 10), (0.04, -5),
            ])
        ]
        report = SimpleNamespace(currency="USD", trades=list(reversed(trades)))
        with patch.object(live_audit_valleys, "report_for_set", return_value=Path("nasdaq.htm")):
            with patch.object(live_audit_valleys, "cached_report", return_value=report):
                result = live_audit_valleys.portfolio_valleys(source, {
                    "portfolio_id": 105, "portfolio_type": "balanced",
                    "account": {"currency": "EUR"},
                }, {"display_currency": "EUR", "exchange_rates": {"USD": 0.9}})
        self.assertEqual(result, {
            "AXI/STANDARD:10751|nasdaq.set": {"lot": 0.04, "depths": [36, 18, 7.2]},
        })

    def test_keeps_the_lot_when_the_reports_cannot_be_compared(self):
        report = SimpleNamespace(currency="USD", trades=[])
        with patch.object(live_audit_valleys, "cached_report", return_value=report):
            row = live_audit_valleys._measure([Path("nasdaq.htm")], 0.04, "EUR", {})
        self.assertEqual(row, {"lot": 0.04, "depths": None, "missing_rate": "USD"})
