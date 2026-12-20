"""Mejorar de Carteras: el backtest de la cartera con los lotes de Estrategias."""
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mt5_manager.live_account import live_account_wallet_history as history
from mt5_manager.manager import manager_account_routes


def strategy(name, lot, *, factor=1.0, exclusion=None):
    row = {"name": name, "lot": lot, "history_key": f"{name}|{name}.set", "lot_factor": factor}
    if exclusion:
        row["exclusion"] = exclusion
    return row


def day(value):
    return datetime.fromisoformat(value)


class WalletHistoryTests(unittest.TestCase):
    def lots(self):
        return {"currency": "EUR", "portfolios": [
            {"key": "robo/full_history/19", "name": "Profalgo", "portfolio_id": 19, "strategies": [
                strategy("Gold", 0.03), strategy("Sin lote", None), strategy("Fuera", 0.02, exclusion={"set_name": "x"}),
            ]},
            {"key": "ic/full_history/280", "name": "Prop", "portfolio_id": 280, "strategies": [
                strategy("Silver", 0.05, factor=5.0), strategy("Sin reporte", 0.01),
            ]},
        ]}

    def measured(self):
        at_001 = [(day("2024-01-02"), 10.0), (day("2024-01-05"), -4.0), (day("2024-02-01"), 3.0)]
        return {
            "robo/full_history/19": {
                "Gold|Gold.set": {"trades": at_001},
                "Fuera|Fuera.set": {"trades": at_001},
            },
            "ic/full_history/280": {
                "Silver|Silver.set": {"trades": [(day("2024-01-03"), 2.0), (day("2024-01-04"), -6.0)]},
                "Sin reporte|Sin reporte.set": {"lot": 0.01, "depths": None},
            },
        }

    def test_backtest_is_scaled_to_the_strategy_lot(self):
        result = history.combine(self.lots(), self.measured())
        # Gold a 0,03 = ×3; plata de ICTrading en cuenta RoboForex: 0,05 / 5 = 0,01 → ×1.
        self.assertEqual(result["net"], round(3 * (10 - 4 + 3) + (2 - 6), 2))
        self.assertEqual(result["strategies"], 2)
        self.assertEqual((result["start"], result["end"]), ("2024-01-02", "2024-02-01"))
        self.assertEqual(
            [(row["name"], row["reason"]) for row in result["omitted"]],
            [("Sin lote · Profalgo", "no_lot"), ("Fuera · Profalgo", "excluded"),
             ("Sin reporte · Prop", "no_history")],
        )
        self.assertNotIn("underwater", result)

    def test_valleys_blame_each_strategy(self):
        result = history.combine(self.lots(), self.measured())
        # Curva: 30, 32, 26, 14, 23 → máximo 32, fondo 14: hondura 18.
        worst = result["valleys"][0]
        self.assertEqual(worst["depth"], 18)
        self.assertEqual(result["drawdown"], 18)
        self.assertEqual({row["name"]: row["share"] for row in worst["portfolios"]},
                         {"Gold · Profalgo": 66.7, "Silver · Prop": 33.3})

    def test_monthly_calendar_starts_in_2025_and_counts_each_close_by_month(self):
        trades = [(day("2024-12-31"), 99.0), (day("2025-01-10"), 5.0), (day("2025-01-20"), -1.255),
                  (day("2026-05-29"), 7.0), (day("2026-06-01"), 2.0)]
        self.assertEqual(history.monthly(trades), {"2025": {"1": 3.75}, "2026": {"5": 7.0, "6": 2.0}})
        self.assertEqual(history.combine(self.lots(), self.measured())["monthly"], {})

    def test_single_portfolio_labels_omit_the_portfolio(self):
        lots = self.lots()
        lots["portfolios"] = lots["portfolios"][:1]
        result = history.combine(lots, self.measured())
        self.assertEqual(result["omitted"][0]["name"], "Sin lote")
        self.assertEqual(result["strategies"], 1)

    def test_missing_rate_is_reported(self):
        lots = self.lots()
        measured = self.measured()
        measured["robo/full_history/19"]["Gold|Gold.set"] = {"lot": 0.01, "depths": None, "missing_rate": "USD"}
        result = history.combine(lots, measured)
        self.assertIn({"name": "Gold · Profalgo", "reason": "missing_rate", "currency": "USD"}, result["omitted"])

    def test_history_carries_the_current_balance_and_the_cutoff(self):
        with (
            patch.object(history.wallet_lots, "wallet_strategy_lots", return_value={**self.lots(), "balance": 6_318.59}),
            patch.object(history, "_measured_trades", return_value=self.measured()),
        ):
            result = history.wallet_history(SimpleNamespace(), {"portfolios": []})
        self.assertEqual((result["balance"], result["currency"], result["through"]), (6_318.59, "EUR", "2026-06-01"))
        self.assertEqual(result["drawdown"], 18)

    def test_route_serves_the_history_of_the_wallet(self):
        sent = []
        handler = SimpleNamespace(server=SimpleNamespace(live_accounts=SimpleNamespace(directory=Path("."))),
                                  _send_json=lambda code, body: sent.append((code, body)))
        parsed = SimpleNamespace(path=manager_account_routes.WALLET_IMPROVE_PATH, query="wallet=w1")
        with (
            patch.object(manager_account_routes, "_wallet_definitions", return_value={"w1": {"id": "w1"}}),
            patch.object(history, "wallet_history", return_value={"net": 1}) as build,
        ):
            self.assertTrue(manager_account_routes.handle_get(handler, parsed, []))
        build.assert_called_once()
        self.assertEqual(sent, [(200, {"net": 1})])


if __name__ == "__main__":
    unittest.main()
