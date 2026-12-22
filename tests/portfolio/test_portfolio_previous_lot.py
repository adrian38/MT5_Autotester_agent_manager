"""La tabla de un arreglo o una mejora enseña el lote que había en su base."""
from __future__ import annotations

import sqlite3
import unittest

from lxml import html

from mt5_manager.portfolio.portfolio_saved import annotate_previous_lots
from tools.package_layout import static_source


def memory(rows: list[tuple[int, str, str, float]]) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "create table portfolio_allocations (portfolio_id integer, variant_key text,"
        " set_id text, units integer, lot real)"
    )
    conn.executemany(
        "insert into portfolio_allocations values (?,?,?,?,?)",
        [(pid, key, set_id, round(lot / .01), lot) for pid, key, set_id, lot in rows],
    )
    return conn


def child(source_id: int | None, *members: tuple[str, str], mode: str = "aggressive") -> dict:
    return {
        "portfolio_type": mode,
        "revision": {"source_id": source_id} if source_id else {},
        "members": [{"variant_key": key, "set_id": set_id} for key, set_id in members],
    }


class PreviousLotTests(unittest.TestCase):
    def memory(self, rows: list[tuple[int, str, str, float]]) -> sqlite3.Connection:
        conn = memory(rows)
        self.addCleanup(conn.close)
        return conn

    def test_each_member_gets_the_lot_it_had_in_the_base(self) -> None:
        conn = self.memory([(122, "", "a.set", 0.04), (122, "", "b.set", 2.0), (122, "", "gone.set", 0.1)])
        portfolio = child(122, ("", "a.set"), ("", "b.set"), ("", "new.set"))
        annotate_previous_lots(conn, portfolio)
        self.assertEqual(portfolio["previous_portfolio_id"], 122)
        self.assertEqual([m["previous_lot"] for m in portfolio["members"]], [0.04, 2.0, None])

    def test_a_portfolio_without_base_has_no_previous_lot(self) -> None:
        portfolio = child(None, ("", "a.set"))
        annotate_previous_lots(self.memory([]), portfolio)
        self.assertIsNone(portfolio["previous_portfolio_id"])
        self.assertNotIn("previous_lot", portfolio["members"][0])

    def test_a_bundle_base_takes_the_variant_of_the_repaired_mode(self) -> None:
        conn = self.memory([(7, "aggressive", "a.set", 0.3), (7, "conservative", "a.set", 0.1)])
        portfolio = child(7, ("", "a.set"), mode="aggressive")
        annotate_previous_lots(conn, portfolio)
        self.assertEqual(portfolio["members"][0]["previous_lot"], 0.3)


class PreviousLotScreenTests(unittest.TestCase):
    def test_the_detail_table_shows_the_previous_lot_instead_of_the_units(self) -> None:
        page = html.fromstring(static_source("portfolios.html"))
        headers = [th.text_content().strip() for th in page.xpath("//tbody[@id='portfolio-members']/../thead//th")]
        self.assertNotIn("Unidades", headers)
        self.assertEqual(headers[headers.index("Lote") - 2:headers.index("Lote")], ["Introducida aquí", "Lote anterior"])
        script = static_source("portfolios.js")
        self.assertIn("${previousLotCells(member, previousId)}<td>${number(member.lot, 2)}</td>", script)
        self.assertNotIn("<td>${esc(member.timeframe)}</td><td>${number(member.units)}</td>", script)


if __name__ == "__main__":
    unittest.main()
