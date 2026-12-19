import unittest
from datetime import datetime, timedelta, timezone

from mt5_manager.live_account.live_account_wallet_curves import closed_trade, underwater, wallet_curves

START = datetime(2026, 11, 2, 10, tzinfo=timezone.utc)


def trades(*profits, hours=0):
    return [(START + timedelta(hours=hours + index * 24), float(profit)) for index, profit in enumerate(profits)]


class WalletCurvesTests(unittest.TestCase):
    def test_blame_splits_each_valley_and_the_shares_add_up_to_one_hundred(self):
        # A: +10, −6, −2, +20 · B: +5, −4, +1, +2, una hora después cada día.
        result = wallet_curves(
            {"a": trades(10, -6, -2, 20), "b": trades(5, -4, 1, 2, hours=1)},
            {"a": "Robo", "b": "ICT"},
        )
        valley = result["wallet"]["valleys"][0]
        self.assertEqual(valley["depth"], 12)
        self.assertEqual([(row["name"], row["net_profit"], row["share"]) for row in valley["portfolios"]],
                         [("Robo", -8, 66.7), ("ICT", -4, 33.3)])
        self.assertAlmostEqual(sum(row["share"] for row in valley["portfolios"]), 100)
        self.assertNotIn("strategies", valley)

    def test_a_portfolio_that_gained_during_the_valley_has_a_negative_share(self):
        result = wallet_curves({"a": trades(10, -6, -6), "b": trades(0, 2, hours=1)}, {"a": "A", "b": "B"})
        shares = {row["name"]: row["share"] for row in result["wallet"]["valleys"][0]["portfolios"]}
        self.assertEqual(shares, {"A": 120.0, "B": -20.0})

    def test_each_portfolio_has_its_own_drawdown_and_current_distance_to_the_peak(self):
        result = wallet_curves({"a": trades(10, -6, -2), "b": trades(5, -4, 9, hours=1)}, {})
        self.assertEqual((result["portfolios"]["a"]["drawdown"], result["portfolios"]["a"]["current_drawdown"]), (8, 8))
        self.assertEqual((result["portfolios"]["b"]["drawdown"], result["portfolios"]["b"]["current_drawdown"]), (4, 0))
        self.assertNotIn("portfolios", result["portfolios"]["a"]["valleys"][0])
        self.assertEqual(result["wallet"]["drawdown"], 12)

    def test_underwater_keeps_the_worst_moment_of_the_day(self):
        day = [(START, -5.0), (START + timedelta(hours=1), 6.0), (START + timedelta(days=1), -1.0)]
        self.assertEqual(underwater(day), [{"time": "2026-11-02", "value": -5.0}, {"time": "2026-11-03", "value": -1.0}])

    def test_a_close_without_a_readable_time_stays_out_of_the_curve(self):
        self.assertIsNone(closed_trade({"close_time": "", "profit": 3}))
        self.assertEqual(closed_trade({"close_time": "2026-11-02T10:00:00+00:00", "profit": 3})[1], 3.0)


if __name__ == "__main__":
    unittest.main()
