from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from mt5_manager.live_audit import live_audit_valleys


class PortfolioValleyTests(unittest.TestCase):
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
