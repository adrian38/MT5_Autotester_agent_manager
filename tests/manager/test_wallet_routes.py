import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest.mock import patch

from mt5_manager.live_account.live_account_operations import report_operations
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

    def archive(self, operations, *, node="commercial", start="", end=""):
        self.manager.live_accounts.merge(
            node, SOURCE_KEY, login="100", server="Commercial-Live", currency="EUR",
            movements=[], period_start=start, period_end=end, operations=operations,
        )

    def detail(self, **filters):
        return self.request("/api/carteras?" + urllib.parse.urlencode({"account": ACCOUNT, **filters}))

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
