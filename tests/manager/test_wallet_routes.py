import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mt5_manager.common import load_json, save_json
from mt5_manager.live_account import live_account_wallet_lots, live_account_wallets
from mt5_manager.live_account.live_account_operations import report_operations
from mt5_manager.live_audit import live_audit_valleys
from mt5_manager.manager.manager_account_routes import WALLET_DEFINITIONS_FILE
from mt5_manager.manager.manager import ManagerServer
from tests.portfolio.test_mt5_account_history import DEALS, _closed_row, _report
from tools.package_layout import static_source

ACCOUNT = "100@commercial-live"
SOURCE_KEY = "100@Commercial-Live"


class WalletRoutesTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.manager = ManagerServer(("127.0.0.1", 0), {
            "nodes": [
                {"id": "commercial", "url": "http://127.0.0.1:1", "token": "x"},
                {"id": "ic", "url": "http://127.0.0.1:1", "token": "x"},
            ],
            "preferences_file": str(Path(root) / "launch_preferences.json"),
            "live_audit_settings_file": str(Path(root) / "live_audit_settings.json"),
            "portfolio_settings_file": str(Path(root) / "portfolio_settings.json"),
        })
        self.profile = {
            "source_login": "100", "source_server": "Commercial-Live",
            "portfolio_id": 19, "deployment_name": "Profalgo",
            "non_counting_comments": ["p280"],
        }
        self.enterContext(patch.object(self.manager.live_audit_settings, "state", return_value={
            "live_audit_ids": ["audit-19"], "profiles": {"audit-19": self.profile},
        }))
        self.addCleanup(self.manager.server_close)
        thread = threading.Thread(target=self.manager.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.manager.shutdown)
        self.base = f"http://127.0.0.1:{self.manager.server_address[1]}"

    def request(self, path, body=None):
        request = urllib.request.Request(
            self.base + path, data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            if response.headers.get_content_type() == "application/json":
                return json.load(response)
            return response.read().decode()

    def archive(self, operations, *, node="commercial", start="", end="", balance=None):
        self.manager.live_accounts.merge(
            node, SOURCE_KEY, login="100", server="Commercial-Live", currency="EUR",
            movements=[], period_start=start, period_end=end, operations=operations, balance=balance,
        )

    def detail(self, **filters):
        return self.request("/api/carteras?" + urllib.parse.urlencode({"account": ACCOUNT, **filters}))

    def copied_wallet(self):
        copied_profile = {**self.profile, "source_server": "IC-Live", "portfolio_id": 280}
        self.manager.live_audit_settings.state.side_effect = lambda node: (
            {"profiles": {"copy": copied_profile}} if node == "ic"
            else {"profiles": {"audit-19": self.profile}, "live_audit_ids": ["audit-19"]}
        )
        today = {"created_on": "2026-10-12", "scope": "full_history"}
        direct = {**today, "node_id": "commercial", "portfolio_id": 19, "name": "Directo"}
        copied = {**today, "node_id": "ic", "portfolio_id": 280, "name": "IC Prop", "added_on": "2026-11-27"}
        return {"name": "Mi cartera", "account": ACCOUNT, "portfolios": [direct, copied]}

    def test_copy_comment_required_for_different_audit_server_and_unique_after_normalization(self):
        path = "/api/carteras/definiciones"
        body = self.copied_wallet()
        self.assertEqual(self.request(path)["audit_accounts"]["ic/full_history/280"], ["100@ic-live"])
        direct, copied = body["portfolios"]
        for portfolios in ([direct, copied],
                           [{**direct, "copy_comment": "P280"}, {**copied, "copy_comment": " p280 "}]):
            with self.assertRaises(urllib.error.HTTPError) as failure:
                self.request(path, {**body, "portfolios": portfolios})
            with failure.exception as response:
                self.assertEqual(response.code, 400)
        self.assertEqual(self.request(path)["wallets"], [])

    def test_wallet_summary_counts_closed_positions_from_each_incorporation_date(self):
        body = self.copied_wallet()
        self.profile["non_counting_comments"] = []
        body["portfolios"][1]["copy_comment"] = " p280 "
        wallet = self.request("/api/carteras/definiciones", body)
        base = {"position_id": 10, "open_time": "2026-11-27T15:00:00+00:00",
                "close_time": "2026-11-30T14:00:00+00:00", "comment": "direct", "profit": -2}
        copy = {**base, "position_id": 11, "comment": "P280", "profit": 9}
        old_copy = {**copy, "position_id": 12, "open_time": "2026-11-26T15:00:00+00:00", "profit": 30}
        other = {**base, "position_id": 13, "comment": "otro", "profit": 100}
        self.archive({"open": [{**copy, "position_id": 14, "profit": 20}],
                      "closed": [base, copy, old_copy, other]})
        self.manager.live_audit_archive.remember("commercial", {
            "audit_key": "audit-19", "execution_id": "run", "source_login": "100",
            "source_server": "Commercial-Live", "portfolio_id": 19,
            "executed_at": "2026-12-01T01:00:00+00:00", "currency": "EUR",
        }, {"operation_comparisons": [{"real": base}, {"real": copy}]})
        result = self.request("/api/carteras/resumen?wallet=" + wallet["id"])
        self.assertEqual((result["source"], result["currency"], result["net"]), ("snapshot", "EUR", 7))
        self.assertEqual([(row["name"], row["net"]) for row in result["portfolios"]],
                         [("Directo", -2), ("IC Prop", 9)])
        self.assertEqual([(row["drawdown"], row["current_drawdown"]) for row in result["portfolios"]], [(2, 2), (0, 0)])
        wallet = result["curves"]["wallet"]
        self.assertEqual((wallet["trades"], wallet["drawdown"]), (2, 2))
        self.assertEqual(set(result["curves"]["portfolios"]), {row["key"] for row in result["portfolios"]})

    def test_wallet_remainder_only_counts_closes_without_a_configured_copy_comment(self):
        body = self.copied_wallet()
        direct, copied = body["portfolios"]
        direct["receives_remainder"] = True
        copied["copy_comment"] = "p280"
        wallet = self.request("/api/carteras/definiciones", body)
        default = {"position_id": 1, "open_time": "2026-11-27T15:00:00+00:00",
                   "close_time": "2026-11-30T14:00:00+00:00", "comment": "", "profit": 11}
        copy = {**default, "position_id": 2, "comment": " P280 ", "profit": 6}
        before_copy = {**copy, "position_id": 3, "open_time": "2026-11-26T14:00:00+00:00", "profit": 40}
        other = {**default, "position_id": 4, "comment": "p280 antiguo", "profit": -2}
        self.archive({"closed": [default, copy, before_copy, other]})
        path = "/api/carteras/resumen?wallet=" + wallet["id"]
        result = self.request(path)
        self.assertEqual(result["net"], 15)
        self.assertEqual([row["net"] for row in result["portfolios"]], [9, 6])

        # Reproduce una definición anterior sin comentario y sin auditoría de la copia.
        storage = self.manager.live_accounts.directory / WALLET_DEFINITIONS_FILE
        definitions = load_json(storage)
        definitions[wallet["id"]]["portfolios"][1]["copy_comment"] = ""
        save_json(storage, definitions)
        self.manager.live_audit_settings.state.side_effect = lambda node: (
            {"profiles": {"audit-19": self.profile}} if node == "commercial" else {"profiles": {}}
        )
        with patch.object(live_account_wallets, "_operation_history") as history:
            result = self.request(path)
        history.assert_not_called()
        self.assertTrue(result["pending_comments"])
        self.assertIsNone(result["net"])
        self.assertEqual([row["net"] for row in result["portfolios"]], [None, None])

    def wallet_lot_fixture(self, *, balance=None):
        body = self.copied_wallet()
        body["portfolios"][1]["copy_comment"] = "p280"
        wallet = self.request("/api/carteras/definiciones", body)
        strategy = {"strategy": "manual:1", "strategy_set": "Breakout.set"}
        idle = {"strategy": "manual:2", "strategy_set": "Idle.set"}
        open_strategy = {"strategy": "manual:3", "strategy_set": "StillOpen.set"}
        old_open = "2026-11-28T15:00:00+00:00"
        latest_open = "2026-12-01T11:00:00+00:00"
        copied_open = "2026-12-01T11:00:01+00:00"
        closed_at = "2026-12-01T11:30:00+00:00"
        ambiguous_open = "2026-12-01T12:00:00+00:00"
        direct = {"audit_key": "audit-19", "portfolio_id": 19,
                  "source_login": "100", "source_server": "Commercial-Live"}
        copied = {"audit_key": "copy", "portfolio_id": 280,
                  "source_login": "100", "source_server": "IC-Live"}
        archive = self.manager.live_audit_archive
        direct_trade = {"position_id": 1, "open_time": old_open, "close_time": closed_at,
                        "volume": 0.06, "symbol": "EURUSD", "side": "buy", "profit": 1, "comment": "direct"}
        origin_trade = {"position_id": 2, "open_time": latest_open, "close_time": closed_at,
                        "volume": 0.125, "symbol": "US30", "side": "buy"}
        ambiguous_trade = {"position_id": 3, "open_time": ambiguous_open,
                           "volume": 0.125, "symbol": "US30", "side": "buy"}
        open_trade = {**ambiguous_trade, "position_id": 4, "symbol": "EURUSD", "side": "sell"}
        late_trade = {**origin_trade, "position_id": 5, "open_time": "2026-12-01T12:30:00+00:00",
                      "close_time": "2026-12-01T14:00:00+00:00"}
        archive.remember("commercial", {
            **direct, "source_login": "", "source_server": "", "execution_id": "previous", "executed_at": old_open,
        }, {"operation_comparisons": [{**strategy, "real": direct_trade}]})
        archive.remember("commercial", {
            **direct, "execution_id": "latest", "executed_at": latest_open,
        }, {"strategy_summary": [strategy, idle]})
        archive.remember("ic", {
            **copied, "execution_id": "latest", "executed_at": latest_open,
        }, {"operation_comparisons": [
            {**strategy, "real": origin_trade},
            {**strategy, "real": late_trade},
            {**strategy, "real_position_still_open": ambiguous_trade},
            {**open_strategy, "real_position_still_open": open_trade},
        ], "strategy_summary": [idle]})
        copy = {**origin_trade, "position_id": 20, "open_time": copied_open,
                "close_time": "2026-12-01T11:10:00+00:00", "volume": 0.32,
                "symbol": ".US30Cash", "comment": " P280 ", "profit": 1}
        ambiguous = {**ambiguous_trade, "position_id": 21, "volume": 0.91, "comment": "p280"}
        open_copy = {**open_trade, "position_id": 23, "volume": 0.41, "comment": "p280"}
        unrelated = {**copy, "position_id": 24, "volume": 0.72, "comment": "otro"}
        late_copy = {**copy, "position_id": 25, "open_time": "2026-12-01T12:30:03+00:00",
                     "close_time": "2026-12-01T13:00:00+00:00", "volume": 0.99}
        self.archive({"open": [ambiguous, {**ambiguous, "position_id": 22, "volume": 0.95}, open_copy],
                      "closed": [{**direct_trade, "volume": 0.07}, copy, unrelated, late_copy]}, balance=balance)
        return wallet

    def test_wallet_strategy_lots_come_from_the_selected_account(self):
        wallet = self.wallet_lot_fixture()
        path = "/api/carteras/estrategias?wallet="
        result = self.request(path + wallet["id"])
        direct, copied = result["portfolios"]
        self.assertEqual((result["login"], result["server"]), ("100", "Commercial-Live"))
        self.assertEqual((direct["name"], copied["name"]), ("Directo", "IC Prop"))
        self.assertEqual(direct["strategies"][0], {
            "candidate_id": "manual:1", "name": "Breakout", "lot": 0.07, "lot_source": "observed",
            "lot_is_manual": False, "opened_at": "2026-11-28T15:00:00+00:00", "symbol": "EURUSD", "historical_risk": None,
            "historical_dd_001": None, "historical_dd_period": "", "historical_dd_segments": [],
            "valley_001": None, "valley_through": "",
            "history_key": "manual:1|Breakout.set", "lot_factor": 1.0,
        })
        self.assertEqual(copied["strategies"][0], {
            "candidate_id": "manual:1", "name": "Breakout", "lot": 0.32, "lot_source": "observed",
            "lot_is_manual": False, "opened_at": "2026-12-01T11:00:01+00:00", "symbol": ".US30Cash", "historical_risk": None,
            "historical_dd_001": None, "historical_dd_period": "", "historical_dd_segments": [],
            "valley_001": None, "valley_through": "",
            "history_key": "manual:1|Breakout.set", "lot_factor": 1.0,
        })
        for portfolio in (direct, copied):
            self.assertIsNone(portfolio["strategies"][1]["lot"])
        self.assertEqual(copied["strategies"][2]["lot"], 0.41)
        with self.assertRaises(urllib.error.HTTPError) as failure:
            self.request(path + "missing")
        with failure.exception as response:
            self.assertEqual(response.code, 404)

    def test_wallet_risk_uses_the_shown_lot_and_the_historical_equity_drawdown(self):
        wallet = self.wallet_lot_fixture(balance=1_000)
        for node in self.manager.nodes:
            node["portfolio_project_dir"] = "mock"
        self.profile["autolot"] = {"enabled": True, "rules": {"Breakout": {"dd_001": 50, "risk_pct": 3}}}
        report = SimpleNamespace(currency="EUR", trades=[SimpleNamespace(size=0.02), SimpleNamespace(size=0.02)])
        closes = SimpleNamespace(
            currency="EUR", backtest_end="2026-06-02",
            trades=[
                SimpleNamespace(close_time=datetime(2026, 5, 28), size=0.02, profit_loss=100),
                SimpleNamespace(close_time=datetime(2026, 5, 30), size=0.02, profit_loss=-60),
                SimpleNamespace(close_time=datetime(2026, 6, 1, 23), size=0.02, profit_loss=-30),
                SimpleNamespace(close_time=datetime(2026, 6, 2), size=0.02, profit_loss=-200),
            ],
        )
        path = "/api/carteras/estrategias"
        with (
            patch.object(live_account_wallet_lots, "PortfolioSource") as source,
            patch.object(live_account_wallet_lots, "report_for_set", return_value=Path("historical.htm")),
            patch.object(live_account_wallet_lots, "cached_report", return_value=report),
            patch.object(live_account_wallet_lots, "maximal_drawdowns_from_report", return_value=(10, 25)),
            patch.object(live_audit_valleys, "_reports", return_value=[Path("historical.htm")]),
            patch.object(live_audit_valleys, "cached_report", return_value=closes),
        ):
            source.return_value.excluded_members.return_value = []
            source.return_value.saved_portfolio_detail.return_value = {"portfolio": {
                "manual_portfolio": True, "members": [{"candidate_id": "manual:1", "set_name": "Breakout.set"}],
            }}
            url = path + "?wallet=" + wallet["id"]
            direct, copied = self.request(url)["portfolios"]
            self.assertEqual(direct["lot_basis"]["mode"], "autolot")
            self.assertEqual(copied["lot_basis"]["mode"], "observed")
            self.assertIn("«p280»", copied["lot_basis"]["reason"])
            excel = direct["strategies"][0]
            self.assertEqual(excel["lot_source"], "autolot")
            self.assertAlmostEqual(excel["lot"], 1_000 * 0.03 * 0.01 / 50)
            self.assertAlmostEqual(excel["historical_risk"].pop("percent"), 3)
            self.assertAlmostEqual(excel["historical_risk"].pop("target_lot"), 0.006)
            self.assertEqual(excel["historical_risk"], {
                "max_drawdown_at_001": 50, "drawdown_source": "autolot", "target_percent": 3, "report_period": "",
            })
            rows = copied["strategies"]
            self.assertEqual(rows[0]["lot"], 0.32)
            self.assertEqual((rows[0]["historical_dd_001"], rows[0]["historical_dd_period"]), (12.5, "reporte manual"))
            self.assertAlmostEqual(rows[0]["valley_001"], 45)
            self.assertEqual(rows[0]["valley_through"], "2026-06-01")
            self.assertAlmostEqual(rows[0]["historical_risk"].pop("target_lot"), 0.024)
            self.assertEqual(rows[0]["historical_risk"], {
                "percent": 40.0, "max_drawdown_at_001": 12.5, "drawdown_source": "reports",
                "target_percent": 3, "report_period": "reporte manual",
            })
            self.assertIsNone(rows[1]["historical_risk"])
            self.request(path, {"wallet": wallet["id"], "account": ACCOUNT, "portfolio": "ic/full_history/280",
                                "candidate_id": "manual:1", "lot": 0.1})
            risk = self.request(url)["portfolios"][1]["strategies"][0]["historical_risk"]
            self.assertAlmostEqual(risk["percent"], 12.5)

    def test_ubs_equity_drawdown_is_per_unit_and_becomes_per_hundredth(self):
        row = {"units": 2, "lot": 0.2, "max_equity_dd_001": 97.02, "floating_dd_source": "2025-2026",
               "is_report_path": "/data/ic/reports/us30.htm"}
        with (
            patch.object(live_account_wallet_lots, "_report_path", return_value=Path("us30.htm")),
            patch.object(live_account_wallet_lots, "cached_report", return_value=SimpleNamespace(currency="EUR")),
        ):
            measured = live_account_wallet_lots._equity_drawdown(SimpleNamespace(), row, 62, False, "EUR", {})
            self.assertEqual(measured, {"max_drawdown": 9.7, "period": "2025-2026"})
            self.assertIsNone(live_account_wallet_lots._equity_drawdown(
                SimpleNamespace(), {**row, "max_equity_dd_001": 0}, 62, False, "EUR", {},
            ))

    def test_ubs_historical_drawdown_lists_every_report_it_is_the_largest_of(self):
        # Sin Final Tick continuo, el DD histórico es el mayor de tres reportes
        # medidos por separado; enseñar sólo «Final Tick 6M» confundía.
        def report(start, end, equity_dd):
            return SimpleNamespace(currency="EUR", backtest_start=start, backtest_end=end,
                                   trades=[SimpleNamespace(size=0.01)], equity_dd=equity_dd)
        reports = {
            "base.htm": report("2020-01-01", "2024-12-31", 6.79),
            "robust.htm": report("2025-01-01", "2026-06-01", 27.95),
            "tick6m.htm": report("2026-01-01", "2026-06-30", 30.10),
            "continuo.htm": report("2020-01-01", "2026-06-01", 31.0),
        }
        row = {"is_report_path": "base.htm", "oos_report_path": "robust.htm",
               "final_tick_report_path": "tick6m.htm", "full_history_report_path": "continuo.htm",
               "floating_dd_source": "Final Tick 6M"}
        with (
            patch.object(live_account_wallet_lots, "_report_path", side_effect=lambda _, path: Path(path)),
            patch.object(live_account_wallet_lots, "cached_report", side_effect=lambda path: reports[path.name]),
            patch.object(live_account_wallet_lots, "maximal_drawdowns_from_report",
                         side_effect=lambda found: (0, found.equity_dd)),
        ):
            segments = live_account_wallet_lots._drawdown_segments(SimpleNamespace(), row, "EUR", {})
            continuous = live_account_wallet_lots._drawdown_segments(
                SimpleNamespace(), {**row, "floating_dd_source": "Final Tick continuo 2020-hoy"}, "EUR", {},
            )
        self.assertEqual(segments, [
            {"label": "Base", "start": "2020-01-01", "end": "2024-12-31", "max_drawdown": 6.79},
            {"label": "Robustez", "start": "2025-01-01", "end": "2026-06-01", "max_drawdown": 27.95},
            {"label": "Final Tick 6M", "start": "2026-01-01", "end": "2026-06-30", "max_drawdown": 30.1},
        ])
        self.assertEqual(continuous, [
            {"label": "Final Tick continuo", "start": "2020-01-01", "end": "2026-06-01", "max_drawdown": 31.0},
        ])

    def test_wallet_risk_of_daily_k_follows_the_entered_lot(self):
        positions = SimpleNamespace(balance=6_318.59)
        rule = {"dd_001": 104, "risk_pct": 3}
        risk = live_account_wallet_lots._risk({}, 0.01, positions, rule)
        self.assertAlmostEqual(risk["percent"], 1.645937, places=6)
        self.assertAlmostEqual(risk["target_lot"], 0.0182267, places=7)
        entered = live_account_wallet_lots._risk({}, risk["target_lot"], positions, rule)
        self.assertAlmostEqual(entered["percent"], 3)
        self.assertIsNone(live_account_wallet_lots._risk({"max_drawdown": 0}, 0.01, positions, {}))

    def test_ictrading_silver_risk_converts_the_roboforex_lot(self):
        # 0,01 de plata de ICTrading son 0,05 de RoboForex: el lote de la fila
        # es de RoboForex y el DD histórico de ICTrading (usuario, 2026-12-20).
        server = SimpleNamespace(nodes=[
            {"id": "ic", "portfolio_broker": "ICTRADING"}, {"id": "robo", "portfolio_broker": "ROBOFOREX"},
        ])
        broker = live_account_wallet_lots._account_broker(server, "RoboForex-ECN")
        self.assertEqual(broker, "ROBOFOREX")
        positions = SimpleNamespace(balance=6_323.0, broker=broker)
        silver = live_account_wallet_lots._lot_equivalence(server, {"node_id": "ic"}, positions, "XAGUSD")
        self.assertEqual(silver["factor"], 5.0)
        for node, symbol in (("ic", "XAUUSD"), ("robo", "XAGUSD")):
            self.assertIsNone(live_account_wallet_lots._lot_equivalence(server, {"node_id": node}, positions, symbol))
        drawdown = {"max_drawdown": 30.10, "period": "2025-2026"}
        risk = live_account_wallet_lots._risk(drawdown, 0.05, positions, {}, silver)
        plain = live_account_wallet_lots._risk(drawdown, 0.05, positions, {})
        self.assertAlmostEqual(plain["percent"], 2.380199, places=5)
        self.assertAlmostEqual(risk["percent"], plain["percent"] / 5)
        self.assertAlmostEqual(risk["target_lot"], plain["target_lot"] * 5)
        self.assertAlmostEqual(risk["lot_equivalence"]["measured_lot"], 0.01)
        self.assertIn("0,01 lotes de ICTrading equivalen a 0,05 de RoboForex", risk["lot_equivalence"]["note"])
        self.assertIn("(0,05 de RoboForex = 0,01 de ICTrading)", risk["lot_equivalence"]["note"])
        excel = live_account_wallet_lots._risk(drawdown, 0.05, positions, {"dd_001": 30.10}, silver)
        self.assertNotIn("lot_equivalence", excel)

    def test_wallet_strategy_lot_can_be_corrected_and_restored(self):
        wallet = self.wallet_lot_fixture()
        path = "/api/carteras/estrategias"
        body = {"wallet": wallet["id"], "account": ACCOUNT, "portfolio": "ic/full_history/280",
                "candidate_id": "manual:1", "lot": 0.55}
        self.assertEqual(self.request(path, body), {"saved": True})
        result = self.request(path + "?wallet=" + wallet["id"])["portfolios"]
        self.assertEqual([row["strategies"][0]["lot"] for row in result], [0.07, 0.55])
        self.assertTrue(result[1]["strategies"][0]["lot_is_manual"])
        for changes, code in (({"lot": -1}, 400), ({"account": "other"}, 400),
                              ({"candidate_id": "missing"}, 404)):
            with self.assertRaises(urllib.error.HTTPError) as failure:
                self.request(path, {**body, **changes})
            with failure.exception as response:
                self.assertEqual(response.code, code)
        self.request(path, {**body, "lot": None})
        latest = self.request(path + "?wallet=" + wallet["id"])["portfolios"][1]["strategies"][0]
        self.assertEqual(latest["lot"], 0.32)
        self.assertFalse(latest["lot_is_manual"])

    def test_legacy_audit_needs_matching_account_evidence_to_show_lots(self):
        wallet = self.wallet_lot_fixture()
        original = {"position_id": 1, "open_time": "2026-11-28T15:00:00+00:00",
                    "close_time": "2026-12-01T11:30:00+00:00", "symbol": "EURUSD", "side": "buy", "volume": 0.07}
        meta = {"audit_key": "audit-19", "portfolio_id": 19, "executed_at": "2026-12-01T10:00:00+00:00"}
        cases = [
            ({}, {"side": "sell"}),
            ({}, {"symbol": "GBPUSD"}),
            ({}, {"position_id": 999}),
            ({}, {"close_time": "2026-12-01T11:40:00+00:00"}),
            ({"source_login": "999"}, {}),
        ]
        for index, (account, changes) in enumerate(cases):
            self.manager.live_audit_archive.remember("commercial", {**meta, **account, "execution_id": f"legacy-{index}"}, {
                "operation_comparisons": [
                    {"strategy": "manual:2", "strategy_set": "Idle.set", "real": {**original, **changes}},
                ],
            })
        path = "/api/carteras/estrategias?wallet=" + wallet["id"]
        rows = self.request(path)["portfolios"][0]["strategies"]
        self.assertEqual([(row["name"], row["lot"]) for row in rows], [("Breakout", 0.07), ("Idle", None)])

    def test_strategies_mark_live_exclusions_and_keep_the_observed_lot(self):
        wallet = self.wallet_lot_fixture()
        archive = self.manager.live_audit_archive
        copied = next(row for row in archive.index("ic") if row["portfolio_id"] == 280)
        archive.keep_raw("ic", copied["audit_key"], copied["execution_id"], {
            "selected_members": [{"candidate_id": "manual:1", "set_name": "Breakout.set",
                                  "excluded_since": "2026-12-03"}],
        }, None)
        path = "/api/carteras/estrategias?wallet=" + wallet["id"]
        row = self.request(path)["portfolios"][1]["strategies"][0]
        self.assertEqual(row["exclusion"]["excluded_since"], "2026-12-03")
        for node in self.manager.nodes:
            if node["id"] == "ic":
                node["portfolio_project_dir"] = "mock"
        self.manager.live_audit_settings.state("ic")["profiles"]["copy"]["portfolio_type"] = "base"
        with patch.object(live_account_wallet_lots, "PortfolioSource") as source, patch.object(
            live_account_wallet_lots, "with_origin_labels", side_effect=lambda _, rows: rows,
        ):
            members = source.return_value.excluded_members
            members.return_value = [
                {"candidate_id": "manual:1", "excluded_since": "2026-12-04",
                 "source_portfolio_id": 280, "source_portfolio": "#280 · IC Prop", "variant_key": "base"},
                {"candidate_id": "manual:4", "set_name": "Removed.set", "excluded_since": "2026-12-05",
                 "source_portfolio_id": 280, "variant_key": "base"},
                {"candidate_id": "manual:2", "excluded_since": "2026-12-04", "variant_key": "other"},
            ]
            strategies = {row["name"]: row for row in self.request(path)["portfolios"][1]["strategies"]}
            self.assertEqual(strategies["Breakout"]["lot"], 0.32)
            self.assertEqual(strategies["Breakout"]["exclusion"]["source_portfolio"], "#280 · IC Prop")
            self.assertEqual(strategies["Breakout"]["exclusion"]["excluded_since"], "2026-12-04")
            self.assertIn("exclusion", strategies["Removed"])
            self.assertNotIn("exclusion", strategies["Idle"])
            members.return_value = []
            self.assertNotIn("exclusion", self.request(path)["portfolios"][1]["strategies"][0])

    def test_wallet_summary_recalculates_after_the_configuration_changes(self):
        body = self.copied_wallet()
        direct, copied = body["portfolios"]
        direct["receives_remainder"] = True
        copied["copy_comment"] = "p280"
        wallet = self.request("/api/carteras/definiciones", body)
        default = {"position_id": 1, "open_time": "2026-11-27T15:00:00+00:00",
                   "close_time": "2026-11-30T14:00:00+00:00", "comment": "", "profit": 11}
        copy = {**default, "position_id": 2, "comment": "p280", "profit": 6}
        self.archive({"closed": [default, copy]})
        path = "/api/carteras/resumen?wallet=" + wallet["id"]
        first = self.request(path)
        self.assertEqual(first["net"], 17)
        self.assertTrue(first["calculated_at"])

        direct["added_on"] = "2026-11-28"
        self.request("/api/carteras/definiciones", {**body, "id": wallet["id"]})
        result = self.request(path)
        self.assertEqual(result["net"], 6)
        self.assertEqual([row["net"] for row in result["portfolios"]], [0, 6])

    def test_wallet_definitions_reject_new_grid_and_monthly_members(self):
        path = "/api/carteras/definiciones"
        ubs = {"node_id": "commercial", "scope": "full_history", "portfolio_id": 19,
               "created_on": "2026-10-12"}
        body = {"name": "Mi cartera", "account": ACCOUNT, "portfolios": [ubs]}
        saved = self.request(path, body)
        for scope in ("grid", "monthly"):
            excluded = {**ubs, "scope": scope, "portfolio_id": 28}
            for changes in (
                {**body, "name": "Cartera nueva", "portfolios": [excluded]},
                {**body, "id": saved["id"], "portfolios": [ubs, excluded]},
            ):
                with self.subTest(scope=scope, editing="id" in changes):
                    with self.assertRaises(urllib.error.HTTPError) as failure:
                        self.request(path, changes)
                    with failure.exception as response:
                        self.assertEqual(response.code, 400)
                        self.assertEqual(json.load(response)["error"], "Solo se pueden añadir portafolios UBS")
        self.assertEqual(self.request(path)["wallets"], [saved])

    def test_commercial_account_groups_native_positions_across_brokers(self):
        copied = _closed_row("2026.10.19 15:34:30", "772603812", "EURUSD", "buy", "0.08",
                             "1.1", "0", "0", "2026.10.22 22:08:39", "1.2", "-1", "0", "10")
        earlier = _closed_row("2026.10.18 15:34:30", "2", "EURUSD", "buy", "0.08",
                              "1.1", "0", "0", "2026.10.22 22:08:39", "1.2", "0", "0", "-2")
        html = _report([copied, earlier], deals=DEALS.replace("NAS_VOL_M15_C", "P280"))
        operations = report_operations(html.encode("utf-16"))
        self.archive(operations)
        self.archive(operations, node="ic")
        self.assertEqual(self.request("/carteras.html").splitlines(), static_source("carteras.html").splitlines())
        self.assertEqual(len(self.request("/api/carteras")["accounts"]), 1)
        rule = {"account": ACCOUNT, "comment": " p280 ", "node_id": "ic",
                "scope": "full_history", "portfolio_id": 280, "name": "Port_Prop_ICT"}
        self.request("/api/carteras", rule)
        result = self.detail()
        self.assertEqual(result["total"], 2)
        groups = {item["key"]: item for item in result["groups"]}
        self.assertEqual(groups["ic/full_history/280"]["net"], 9)
        self.assertEqual(groups["unassigned"]["closed"], 1)
        self.assertEqual(self.detail(portfolio="ic/full_history/280")["operations"][0]["comment"], "P280")
        with self.assertRaises(urllib.error.HTTPError) as conflict:
            self.request("/api/carteras", {**rule, "node_id": "commercial"})
        self.assertEqual(conflict.exception.code, 400)
        conflict.exception.close()
        self.request("/api/carteras", {**rule, "remove": True})
        self.assertEqual(self.detail(portfolio="unassigned")["total"], 2)
        self.assertEqual(self.profile["non_counting_comments"], ["p280"])

    def test_incremental_close_keeps_the_comment_observed_on_open_position(self):
        opened = {"position_id": "7", "open_time": "2026-10-19T15:34:30+00:00",
                  "comment": "p280", "symbol": "EURUSD", "side": "buy", "volume": 0.1}
        self.archive({"open": [opened], "closed": []})
        closed = {**opened, "close_time": "2026-10-24T09:10:00+00:00", "comment": "", "profit": 9}
        for _ in range(2):
            self.archive({"open": [], "closed": [closed]}, start="2026-10-23", end="2026-10-24")
        operations = self.detail()["operations"]
        self.assertEqual([(row["status"], row["comment"]) for row in operations], [("closed", "p280")])

    def test_audit_supplies_verified_tickets_and_preserves_account_specific_comments(self):
        second = {**self.profile, "source_login": "200", "live_trading": False, "portfolio_id": 20}
        self.manager.live_audit_settings.state.return_value["profiles"]["audit-20"] = second
        real = {"position_id": 7, "open_time": "2026-10-19T15:34:30+00:00",
                "close_time": "2026-10-24T09:10:00+00:00", "comment": "base",
                "profit": 9, "symbol": "EURUSD", "volume": 0.1, "side": "buy"}
        copied = {**real, "position_id": 8, "comment": "p280"}
        archive = self.manager.live_audit_archive
        for node, audit, login, portfolio in (
            ("commercial", "audit-19", "", 19), ("ic", "audit-19", "999", 19),
            ("commercial", "audit-20", "200", 20),
        ):
            archive.remember(node, {
                "audit_key": audit, "execution_id": "run", "source_login": login,
                "source_server": "Commercial-Live", "portfolio_id": portfolio,
                "executed_at": "2026-10-25T01:00:00+00:00", "currency": "EUR",
            }, {"operation_comparisons": [{"real": real}, {"real": copied}]})
        archive.keep_raw("commercial", "audit-19", "run", {
            "account": {"login": "100", "server": "Commercial-Live"},
        }, None)
        rule = {"comment": "p280", "node_id": "ic", "scope": "full_history",
                "portfolio_id": 62, "name": "Port_Prop_ICT"}
        self.request("/api/carteras", {**rule, "account": ACCOUNT})
        second_key = "200@commercial-live"
        self.request("/api/carteras", {**rule, "account": second_key, "comment": "other-code"})
        first_result = self.detail()
        self.assertEqual(first_result["source"], "audit")
        self.assertEqual(first_result["groups"][0]["audits"], [{"id": "audit-19", "active": True}])
        first_owners = {r["comment"]: (r["portfolio"], r["attribution"]) for r in first_result["operations"]}
        self.assertEqual(first_owners, {"base": ("commercial/full_history/19", "audit"),
                                        "p280": ("ic/full_history/62", "comment")})
        result = self.request("/api/carteras?" + urllib.parse.urlencode({"account": second_key}))
        groups = {r["key"]: r for r in result["groups"]}
        self.assertEqual(groups["ic/full_history/62"]["comments"], ["other-code"])
        self.assertEqual(groups["unassigned"]["closed"], 1)
