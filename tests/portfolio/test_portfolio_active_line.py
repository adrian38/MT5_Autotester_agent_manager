"""Verde lo que ya opera la línea en el auditor, amarillo lo nuevo."""
from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing, contextmanager
from pathlib import Path

from lxml import html

from mt5_manager.portfolio.portfolio_active_line import audited_portfolios, mark_active_line
from tools.package_layout import static_source


class FakeSource:
    def __init__(self, project: Path) -> None:
        self.project = project
        self.db = project / "memory.sqlite"

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.row_factory = sqlite3.Row
            yield conn

    @staticmethod
    def _path_key(path) -> str:
        return str(path).casefold()


class ActiveLineTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = FakeSource(Path(folder.name))
        (self.source.project / "sets").mkdir()
        with self.source.connect() as conn:
            conn.execute("create table portfolios (id integer, portfolio_type text, metrics_json text)")
            conn.execute(
                "create table portfolio_allocations (portfolio_id integer, variant_key text,"
                " set_id text, set_path text, symbol text, timeframe text, units integer, lot real)"
            )
            conn.commit()

    def set_file(self, name: str, text: str = "Lots=1\nPeriod=14\n") -> str:
        path = self.source.project / "sets" / name
        path.write_text(text, encoding="utf-8")
        return str(path)

    def portfolio(self, portfolio_id: int, members: list[tuple[str, str]], parent: int = 0,
                  kind: str = "aggressive") -> None:
        inputs = {"repair_source_portfolio_id": parent} if parent else {}
        with self.source.connect() as conn:
            conn.execute("insert into portfolios values (?,?,?)",
                         (portfolio_id, kind, json.dumps({"inputs": inputs})))
            conn.executemany(
                "insert into portfolio_allocations values (?,?,?,?,?,?,?,?)",
                [(portfolio_id, key, path, path, "XAUUSD", "H1", 1, .01) for key, path in members],
            )
            conn.commit()

    def shown(self, portfolio_id: int, *paths: str) -> dict:
        return {"id": portfolio_id, "metrics": {}, "members": [
            {"set_path": path, "set_id": path, "symbol": "XAUUSD", "timeframe": "H1"} for path in paths
        ]}

    def live(self, portfolio_id: int, kind: str = "aggressive") -> dict:
        return {"profiles": {"a": {"portfolio_id": portfolio_id, "portfolio_type": kind, "live_trading": True}}}

    def test_kept_strategies_are_green_and_new_ones_yellow(self) -> None:
        old, new = self.set_file("old.set"), self.set_file("new.set", "Lots=1\nPeriod=99\n")
        self.portfolio(10, [("", old)])
        self.portfolio(11, [("", old), ("", new)], parent=10)
        detail = self.shown(11, old, new)
        mark_active_line(self.source, detail, self.live(10))
        self.assertEqual([m["active_line"] for m in detail["members"]], ["kept", "new"])
        self.assertEqual(detail["active_line_portfolio_ids"], [10])

    def test_the_same_strategy_in_another_file_is_still_green(self) -> None:
        old = self.set_file("old.set", "EA_Comment=uno\nPeriod=14\n")
        copy = self.set_file("copy.set", "EA_Comment=dos\nPeriod=14\n")
        self.portfolio(10, [("", old)])
        self.portfolio(11, [("", copy)], parent=10)
        detail = self.shown(11, copy)
        mark_active_line(self.source, detail, self.live(10))
        self.assertEqual(detail["members"][0]["active_line"], "kept")

    def test_another_line_in_the_auditor_marks_nothing(self) -> None:
        path = self.set_file("a.set")
        self.portfolio(10, [("", path)])
        self.portfolio(20, [("", path)])
        detail = self.shown(20, path)
        mark_active_line(self.source, detail, self.live(10))
        self.assertNotIn("active_line", detail["members"][0])
        self.assertNotIn("active_line_portfolio_ids", detail)

    def test_a_bundle_counts_only_the_variant_of_the_use(self) -> None:
        a, c = self.set_file("a.set"), self.set_file("c.set", "Lots=1\nPeriod=77\n")
        self.portfolio(10, [("aggressive", a), ("conservative", c)], kind="bundle")
        self.portfolio(11, [("", a), ("", c)], parent=10)
        detail = self.shown(11, a, c)
        mark_active_line(self.source, detail, self.live(10, "aggressive"))
        self.assertEqual([m["active_line"] for m in detail["members"]], ["kept", "new"])

    def test_only_live_or_selected_uses_are_active(self) -> None:
        state = {"selected_audit_ids": ["b"], "profiles": {
            "a": {"portfolio_id": 1, "portfolio_type": "aggressive", "live_trading": True},
            "b": {"portfolio_id": 2, "portfolio_type": "balanced"},
            "c": {"portfolio_id": 3, "portfolio_type": "aggressive"},
        }}
        self.assertEqual(audited_portfolios(state), [(1, "aggressive"), (2, "balanced")])


class ActiveLineScreenTests(unittest.TestCase):
    def test_the_rows_take_the_colour_and_the_page_explains_it(self) -> None:
        page = html.fromstring(static_source("portfolios.html"))
        self.assertTrue(page.xpath("//p[@id='detail-active-line']"))
        script = static_source("portfolios.js")
        self.assertIn("return `<tr${memberRowClass(member)}>", script)
        self.assertIn("memberIsExcluded(member) ? excludedRowClass(member)", script)
        styles = static_source("styles.css")
        for name in (".member-line-kept>", ".member-line-new>"):
            self.assertIn(name, styles)


if __name__ == "__main__":
    unittest.main()
