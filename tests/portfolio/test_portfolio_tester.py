"""Probador: apartar una estrategia del detalle UBS y exportar su `.set`."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

from lxml import html

from mt5_manager.manager import tester_routes
from mt5_manager.portfolio.portfolio_tester import (
    StrategyTesterStore,
    strategy_name,
    tester_entry,
    with_strategy_comment,
)
from tools.package_layout import static_source

SET_TEXT = "EA_MagicNumber=1007||1000||1||10000||N\r\nEA_Comment=Ultimate Breakout System_k\r\nStartLots=0.01||0.01||0.001||0.1||N\r\n"


class SetCommentTests(unittest.TestCase):
    def test_the_comment_is_the_strategy_name_and_nothing_else_changes(self) -> None:
        raw = b"\xff\xfe" + SET_TEXT.encode("utf-16-le")
        updated = with_strategy_comment(raw, "XAUUSD_D1_Goldbot")
        self.assertTrue(updated.startswith(b"\xff\xfe"))
        text = updated[2:].decode("utf-16-le")
        self.assertEqual(text, SET_TEXT.replace("Ultimate Breakout System_k", "XAUUSD_D1_Goldbot"))

    def test_a_set_without_comment_gets_one(self) -> None:
        updated = with_strategy_comment(b"Period=14\nLots=1\n", "abc").decode("utf-8")
        self.assertEqual(updated, "Period=14\nLots=1\nEA_Comment=abc\n")

    def test_the_optimisation_range_after_the_value_is_kept(self) -> None:
        updated = with_strategy_comment(b"EA_Comment=old||x||N\n", "new").decode("utf-8")
        self.assertEqual(updated, "EA_Comment=new||x||N\n")

    def test_the_name_is_the_file_without_set(self) -> None:
        self.assertEqual(strategy_name("Sets__EURUSD_i.set"), "Sets__EURUSD_i")


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = StrategyTesterStore(Path(folder.name) / "strategy_tester.json")

    def test_the_same_strategy_of_the_same_portfolio_is_kept_once(self) -> None:
        entry = {"portfolio_id": 7, "set_path": "/data/sets/a.set"}
        first = self.store.add("axi", entry)
        again = self.store.add("axi", entry)
        self.assertTrue(again["already"])
        self.assertEqual(again["id"], first["id"])
        self.assertEqual(len(self.store.items("axi")), 1)
        self.store.remove("axi", first["id"])
        self.assertEqual(self.store.items("axi"), [])
        with self.assertRaises(KeyError):
            self.store.remove("axi", first["id"])

    def test_the_entry_comes_from_the_saved_portfolio(self) -> None:
        portfolio = {"id": 123, "alias": "Port_107_AXI", "name": "Arreglo", "members": [
            {"set_path": "/data/axi/sets/XAUUSD_D1.set", "symbol": "XAUUSD", "timeframe": "D1", "lot": .04,
             "candidate_id": "AXI/STANDARD:1437"},
        ]}
        entry = tester_entry(portfolio, "/data/axi/sets/XAUUSD_D1.set")
        self.assertEqual((entry["portfolio_alias"], entry["set_name"], entry["lot"]), ("Port_107_AXI", "XAUUSD_D1.set", .04))
        with self.assertRaises(ValueError):
            tester_entry(portfolio, "/data/axi/sets/otra.set")


class FakeHandler:
    def __init__(self, server) -> None:
        self.server, self.body, self.sent, self.headers_out = server, {}, None, {}
        self.wfile = io.BytesIO()

    def _node(self, node_id):
        return next(node for node in self.server.nodes if node["id"] == node_id)

    def _body(self):
        return self.body

    def _send_json(self, status, value):
        self.sent = (status, value)

    def send_response(self, status):
        self.sent = (status, None)

    def send_header(self, key, value):
        self.headers_out[key] = value

    def end_headers(self):
        pass


class RouteTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "sets").mkdir()
        self.set_path = root / "sets" / "XAUUSD_D1_Goldbot.set"
        self.set_path.write_bytes(b"\xff\xfe" + SET_TEXT.encode("utf-16-le"))
        portfolio = {"id": 123, "alias": "Port_107_AXI", "members": [
            {"set_path": str(self.set_path), "symbol": "XAUUSD", "timeframe": "D1", "lot": .04},
        ]}
        portfolios = SimpleNamespace(
            saved=lambda node_id, scope, pid: {"portfolio": portfolio},
            _persistence_source=lambda node_id, scope: SimpleNamespace(project=root),
        )
        self.server = SimpleNamespace(
            nodes=[{"id": "axi", "name": "AXI", "portfolio_project_dir": str(root)}],
            portfolios=portfolios,
            live_audit_settings=SimpleNamespace(path=root / "live_audit_settings.json"),
        )

    def request(self, method: str, url: str, body: dict | None = None) -> FakeHandler:
        handler = FakeHandler(self.server)
        handler.body = body or {}
        route = tester_routes.handle_post if method == "POST" else tester_routes.handle_get
        self.assertTrue(route(handler, urllib.parse.urlparse(url)))
        return handler

    def test_add_list_export_and_remove(self) -> None:
        added = self.request("POST", "/api/tester/add", {"node": "axi", "portfolio_id": 123, "set_path": str(self.set_path)})
        self.assertEqual(added.sent[0], 200, added.sent)
        item = added.sent[1]["item"]
        listing = self.request("GET", "/api/tester").sent[1]
        self.assertEqual([row["id"] for row in listing["nodes"][0]["items"]], [item["id"]])
        stored = json.loads((self.set_path.parent.parent / "strategy_tester.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["axi"][0]["portfolio_alias"], "Port_107_AXI")
        exported = self.request("GET", f"/api/tester/export?node=axi&id={item['id']}")
        self.assertEqual(exported.sent[0], 200)
        self.assertIn("EA_Comment=XAUUSD_D1_Goldbot\r\n", exported.wfile.getvalue()[2:].decode("utf-16-le"))
        # El original del agente no se toca.
        self.assertIn("Ultimate Breakout System_k", self.set_path.read_bytes()[2:].decode("utf-16-le"))
        self.assertEqual(self.request("POST", "/api/tester/remove", {"node": "axi", "id": item["id"]}).sent[0], 200)

    def test_a_strategy_outside_the_portfolio_is_refused(self) -> None:
        refused = self.request("POST", "/api/tester/add", {"node": "axi", "portfolio_id": 123, "set_path": "/x/otra.set"})
        self.assertEqual(refused.sent[0], 400)

    def test_other_paths_are_not_ours(self) -> None:
        self.assertFalse(tester_routes.handle_get(FakeHandler(self.server), urllib.parse.urlparse("/api/otra")))


class ScreenTests(unittest.TestCase):
    def test_the_detail_has_a_probar_button_and_the_menu_the_screen(self) -> None:
        script = static_source("portfolios.js")
        self.assertIn('onclick="testStrategy(${index})">Probar</button>', script)
        self.assertIn("fetch('/api/tester/add'", script)
        nav = static_source("main_nav.js")
        self.assertLess(nav.index("label: 'Generación'"), nav.index("label: 'Probador', url: '/probador.html'"))
        self.assertLess(nav.index("label: 'Probador'"), nav.index("label: 'Experimenta 1M'"))

    def test_the_screen_groups_by_portfolio_and_exports(self) -> None:
        page = html.fromstring(static_source("probador.html"))
        self.assertTrue(page.xpath("//div[@id='tester-brokers']"))
        script = static_source("probador.js")
        for expression in ("byPortfolio(node.items)", "item.portfolio_alias", "/api/tester/export?node=", "/api/tester/remove"):
            with self.subTest(expression=expression):
                self.assertIn(expression, script)


if __name__ == "__main__":
    unittest.main()
