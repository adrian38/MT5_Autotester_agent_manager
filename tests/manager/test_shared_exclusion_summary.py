"""El resumen de excluidas compartidas y su filtro de portafolios activos."""
from __future__ import annotations

import sqlite3
import unittest
from types import SimpleNamespace
from unittest import mock
from urllib.parse import urlparse

from mt5_manager.manager import shared_exclusion_routes
from mt5_manager.portfolio.portfolio_schema import packed_rows
from mt5_manager.portfolio.portfolio_shared import _superseded, portfolio_notes, saved_copies, shared_exclusions
from tests.portfolio.exclusion_memory_fixture import broker_project
from tests.portfolio.test_shared_exclusions import (
    SharedExclusionTests, add_manual, add_portfolio, manual_set, write_set,
)
from tools.package_layout import static_source


class SharedExclusionSummaryTests(unittest.TestCase):
    def test_only_excluded_strategies_of_several_portfolios_are_listed(self) -> None:
        with broker_project() as (source, _memory):
            first = add_portfolio(
                source, {"portfolio_alias": "Uno"}, [("sets/a.set", "EURUSD"), ("sets/b.set", "GBPUSD")],
            )
            second = add_portfolio(source, {}, [("sets/a.set", "EURUSD")])
            self.assertEqual(shared_exclusions(source), [])
            for name in ("a", "b"):
                source.exclude_strategy({
                    "set_path": f"sets/{name}.set", "portfolio_id": first, "reason_code": "manual",
                })

            (row,) = shared_exclusions(source)

            self.assertEqual(row["set_name"], "a.set")
            self.assertEqual(row["source_portfolio"], f"#{first} · Uno")
            self.assertEqual(row["reason_code"], "manual")
            self.assertEqual([copy["portfolio_id"] for copy in row["portfolios"]], [first, second])
            self.assertTrue(all(copy["excluded_since"] for copy in row["portfolios"]))

    def test_each_portfolio_says_its_alias_and_whether_it_is_an_improvement(self) -> None:
        with broker_project() as (source, _memory):
            members = [("sets/a.set", "EURUSD")]
            base = add_portfolio(source, {}, members)
            better = add_portfolio(source, {
                "improvement_source_portfolio_id": base,
                "improvement_label": f"Mejora del portafolio #{base} | modo Agresivo",
            }, members)
            fixed = add_portfolio(source, {
                "portfolio_alias": "Port_Prop", "improvement_source_portfolio_id": better,
                "improvement_label": f"Arreglo del portafolio #{better} | modo Agresivo",
            }, members)

            notes = portfolio_notes(source)

            self.assertEqual(notes[fixed], {"detail": f"Arreglo del portafolio #{better}"})
            borrowed = {"family_alias": "Port_Prop", "family_alias_from": fixed}
            self.assertEqual(
                notes[better], {"detail": f"Mejora del portafolio #{base}", **borrowed},
            )
            self.assertEqual({**notes[base], "detail": ""}, {"detail": "", **borrowed})
            source.exclude_strategy({
                "set_path": "sets/a.set", "portfolio_id": better, "reason_code": "manual",
            })
            # La base, la mejora y el arreglo son el mismo portafolio en tres momentos.
            self.assertEqual(shared_exclusions(source), [])
            other = add_portfolio(source, {"portfolio_alias": "Otra"}, members)
            (row,) = shared_exclusions(source)
            self.assertEqual(row["source_note"], notes[better])
            self.assertEqual([copy["portfolio_id"] for copy in row["portfolios"]], [fixed, other])
            self.assertEqual(row["portfolios"][0]["detail"], notes[fixed]["detail"])

    def test_a_strategy_the_latest_of_the_family_no_longer_has_is_not_shared(self) -> None:
        with broker_project() as (source, _memory):
            base = add_portfolio(source, {}, [("sets/a.set", "EURUSD")])
            add_portfolio(source, {}, [("sets/a.set", "EURUSD")])
            source.exclude_strategy({
                "set_path": "sets/a.set", "portfolio_id": base, "reason_code": "manual",
            })
            self.assertEqual(len(shared_exclusions(source)), 1)
            add_portfolio(
                source, {"improvement_source_portfolio_id": base}, [("sets/b.set", "GBPUSD")],
            )
            self.assertEqual(shared_exclusions(source), [])

    def test_the_monthly_portfolios_do_not_count(self) -> None:
        with broker_project() as (source, _memory):
            members = [("sets/a.set", "EURUSD")]
            ubs, monthly = (add_portfolio(source, {}, members) for _ in range(2))
            with source.connect(write=True) as conn:
                conn.execute("update portfolios set portfolio_scope='monthly' where id=?", (monthly,))
                conn.commit()
            source.exclude_strategy({
                "set_path": "sets/a.set", "portfolio_id": ubs, "reason_code": "manual",
            })
            self.assertEqual(shared_exclusions(source), [])
            self.assertEqual(
                {copy.portfolio_id: copy.counts for copy in saved_copies(source)},
                {ubs: True, monthly: False},
            )

    def test_a_deleted_link_still_joins_the_family(self) -> None:
        self.assertEqual(
            _superseded({
                10: {"improvement_source_portfolio_id": 7, "improvement_root_portfolio_id": 7},
                12: {"improvement_source_portfolio_id": 11, "improvement_lineage": [
                    {"portfolio_id": 7}, {"portfolio_id": 11},
                ]},
                13: {},
            }),
            {10: 12},
        )

    def test_it_only_opens_the_sets_of_an_excluded_market(self) -> None:
        with broker_project() as (source, _memory):
            first = add_portfolio(
                source, {}, [("sets/a.set", "EURUSD"), ("sets/b.set", "GBPUSD")],
            )
            add_portfolio(source, {}, [("sets/a.set", "EURUSD"), ("sets/b.set", "GBPUSD")])
            source.exclude_strategy({
                "set_path": "sets/a.set", "portfolio_id": first, "reason_code": "manual",
            })
            with mock.patch(
                "mt5_manager.portfolio.portfolio_shared._parameters_digest", return_value="x",
            ) as digest:
                self.assertEqual(len(shared_exclusions(source)), 1)
            self.assertEqual([call.args[0].name for call in digest.call_args_list], ["a.set"])

    def test_a_copy_still_alive_is_listed_without_a_date(self) -> None:
        # Lo excluido antes de propagarse: la otra cartera nunca se enteró.
        with broker_project() as (source, memory):
            first = add_manual(source, "Uno", "aaa", {"oro.set": {}})
            second = add_manual(source, "Dos", "bbb", {"oro.set": {"EA_Comment": "dos"}})
            write_set(source.project / "sets" / "a.set", StopLoss="9")
            add_portfolio(source, {}, [("sets/a.set", "XAUUSD")])
            SharedExclusionTests.write_manual(memory, {
                "operation": "exclude", "portfolio_id": first,
                "set_path": manual_set("oro.set", "aaa"), "source_portfolio_id": first,
            }, True)

            (row,) = shared_exclusions(source)

            self.assertEqual(
                [(copy["portfolio_id"], copy["excluded_since"]) for copy in row["portfolios"]],
                [(first, "2026-12-15"), (second, "")],
            )


class PackedRowsTests(unittest.TestCase):
    def test_it_reads_the_whole_table_in_one_step(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.execute("create table cosas (id integer, name text)")
        conn.executemany("insert into cosas values (?,?)", [(1, 'ñ "a"'), (2, None), (3, "c")])
        self.assertEqual(
            packed_rows(conn, "cosas", ("id", "name", "nueva"), "where id<? order by id desc", (3,)),
            [{"id": 2, "name": None, "nueva": None}, {"id": 1, "name": 'ñ "a"', "nueva": None}],
        )
        self.assertEqual(packed_rows(conn, "no_existe", ("id",)), [])
        conn.close()


class SharedExclusionSummaryRouteTests(unittest.TestCase):
    def handler(self, shared: object) -> SimpleNamespace:
        handler = SimpleNamespace(
            _send_json=lambda status, value: setattr(handler, "sent", (status, value)),
        )
        handler.server = SimpleNamespace(
            nodes=[{"id": "axi", "name": "AXI"}, {"id": "roto", "name": "Roto"}],
            portfolios=SimpleNamespace(shared_exclusions=shared),
            live_audit_settings=SimpleNamespace(state=lambda _node_id: {
                "profiles": {"7-balanced": {"portfolio_id": 7, "live_trading": True}},
            }),
        )
        return handler

    def test_it_marks_the_active_portfolios_and_survives_a_broken_broker(self) -> None:
        def shared(node_id: str) -> list[dict]:
            if node_id == "roto":
                raise OSError("sin red")
            return [{"portfolios": [{"portfolio_id": 7}, {"portfolio_id": 9}]}]

        handler = self.handler(shared)
        def read(query: str = "") -> tuple[int, dict]:
            url = urlparse(f"/api/shared-exclusions{query}")
            self.assertTrue(shared_exclusion_routes.handle_get(handler, url))
            return handler.sent

        # La lista de brókers no lee ninguna memoria: la pantalla se pinta ya.
        self.assertEqual(
            read()[1], {"nodes": [{"id": "axi", "name": "AXI"}, {"id": "roto", "name": "Roto"}]},
        )
        axi, broken = read("?node=axi")[1], read("?node=roto")[1]
        self.assertEqual(read("?node=nadie")[0], 404)
        self.assertEqual([copy["live"] for copy in axi["strategies"][0]["portfolios"]], [True, False])
        self.assertEqual((broken["strategies"], broken["error"]), ([], "sin red"))

    def test_it_serves_its_own_files_and_leaves_the_rest(self) -> None:
        handler = self.handler(mock.Mock())
        handler._send_file = mock.Mock()
        for name in shared_exclusion_routes.STATIC_FILES:
            self.assertTrue(shared_exclusion_routes.handle_get(handler, urlparse(f"/{name}")))
        self.assertEqual(handler._send_file.call_count, 3)
        self.assertFalse(shared_exclusion_routes.handle_get(handler, urlparse("/api/nodes")))

    def test_the_button_lives_in_active_portfolios_and_the_filter_in_the_screen(self) -> None:
        self.assertIn('href="/shared_exclusions.html"', static_source("dashboard.html"))
        page = static_source("shared_exclusions.html")
        self.assertIn('data-filter="live">Portafolios activos', page)
        self.assertLess(
            page.index('src="/exclusion_reason.js"'), page.index('src="/shared_exclusions.js"'),
        )


if __name__ == "__main__":
    unittest.main()
