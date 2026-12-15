"""La misma estrategia en varios portafolios: excluirla en uno es en todos."""
from __future__ import annotations

import contextlib
import json
import sqlite3
import unittest
from pathlib import Path
from unittest import mock

from mt5_manager.live_audit.live_audit_notifications import LiveAuditNotificationStore
from mt5_manager.portfolio.portfolio_service import PortfolioCoordinator
from mt5_manager.portfolio.portfolio_settings import normalize_settings
from mt5_manager.portfolio.portfolio_shared import (
    excluded_elsewhere, portfolio_labels, shared_copies, strategy_signature,
)
from tests.portfolio.exclusion_memory_fixture import broker_project


NODE = "broker-node"
GOLD = {
    "EA_Comment": "gold", "EA_MagicNumber": "111", "OnlyUp": "false",
    "StartLots": "0.01", "ForceSymbol": "XAUUSD", "StopLoss": "50", "Period": "14",
}


def write_set(path: Path, **changes: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(f"{key}={value}" for key, value in {**GOLD, **changes}.items()) + "\n",
        encoding="utf-8",
    )


def add_portfolio(source, inputs: dict, members: list[tuple[str, str]], timeframe: str = "H1") -> int:
    """Guarda una cartera con esos `(ruta, símbolo)` y devuelve su número."""
    with source.connect(write=True) as conn:
        columns = {row[1] for row in conn.execute("pragma table_info(portfolio_allocations)")}
        number = conn.execute(
            "insert into portfolios(created_at, metrics_json) values (?, ?)",
            ("2026-12-15", json.dumps({"inputs": inputs})),
        ).lastrowid
        for index, (path, symbol) in enumerate(members, 1):
            row = {
                "portfolio_id": number, "set_id": path, "set_path": path, "symbol": symbol,
                "candidate_id": f"x:{index}", "timeframe": timeframe, "units": 1, "lot": 0.01,
                "net_profit_contribution": 0, "standalone_valley_dd": 0, "standalone_point_dd": 0,
            }
            row = {key: value for key, value in row.items() if key in columns}
            conn.execute(
                f"insert into portfolio_allocations({','.join(row)})"
                f" values ({','.join('?' * len(row))})", tuple(row.values()),
            )
        conn.commit()
    return number


def manual_set(name: str, folder: str) -> str:
    return rf"runtime\manual_portfolios\{folder}\sets\{name}"


def add_manual(source, alias: str, folder: str, sets: dict[str, dict]) -> int:
    for name, changes in sets.items():
        write_set(source.project / "runtime" / "manual_portfolios" / folder / "sets" / name, **changes)
    return add_portfolio(
        source, {"manual_portfolio": True, "portfolio_alias": alias},
        [(manual_set(name, folder), "XAUUSD") for name in sets],
    )


def inputs_of(memory: Path, portfolio_id: int) -> dict:
    with contextlib.closing(sqlite3.connect(memory)) as conn:
        row = conn.execute("select metrics_json from portfolios where id=?", (portfolio_id,)).fetchone()
    return json.loads(row[0])["inputs"]


class StrategyIdentityTests(unittest.TestCase):
    def signature(self, folder: Path, name: str, symbol: str = "XAUUSD", **changes: str) -> str:
        write_set(folder / name, **changes)
        return strategy_signature(str(folder / name), symbol, "H1")

    def test_comment_direction_magic_and_lot_do_not_make_another_strategy(self) -> None:
        with broker_project() as (source, _memory):
            base = self.signature(source.project, "base.set")
            for key, value in {
                "EA_Comment": "otro", "OnlyUp": "true", "EA_MagicNumber": "9", "StartLots": "0.5",
            }.items():
                with self.subTest(parameter=key):
                    self.assertEqual(self.signature(source.project, f"{key}.set", **{key: value}), base)

    def test_any_other_parameter_symbol_timeframe_or_bot_does(self) -> None:
        with broker_project() as (source, _memory):
            path = source.project / "base.set"
            base = self.signature(source.project, "base.set")
            self.assertNotEqual(self.signature(source.project, "stop.set", StopLoss="51"), base)
            self.assertNotEqual(strategy_signature(str(path), "EURUSD", "H1"), base)
            self.assertNotEqual(strategy_signature(str(path), "XAUUSD", "H4"), base)
            self.assertNotEqual(strategy_signature(str(path), "XAUUSD", "H1", "Otro.ex5"), base)

    def test_an_unreadable_set_matches_nothing(self) -> None:
        with broker_project() as (source, _memory):
            self.assertEqual(strategy_signature(str(source.project / "no.set"), "XAUUSD", "H1"), "")


class SharedCopiesTests(unittest.TestCase):
    def test_a_homonymous_set_with_other_parameters_is_not_shared(self) -> None:
        # Las rutas de un manual se aplanan a `sets/<nombre>` al resolverlas como
        # las de UBS: por ahí dos «oro.set» distintos parecían el mismo fichero.
        with broker_project() as (source, _memory):
            first = add_manual(source, "Uno", "aaa", {"oro.set": {}})
            add_manual(source, "Dos", "bbb", {"oro.set": {"StopLoss": "99"}})
            same = add_manual(source, "Tres", "ccc", {"renombrado.set": {"EA_Comment": "tres"}})

            row = shared_copies(source, [manual_set("oro.set", "aaa")], first)[0]

            self.assertEqual([copy["portfolio_id"] for copy in row["portfolios"]], [same])
            self.assertEqual(row["portfolios"][0]["label"], f"#{same} · Tres")
            self.assertFalse(row["portfolios"][0]["same_file"])

    def test_ubs_portfolios_share_by_path(self) -> None:
        with broker_project() as (source, _memory):
            first = add_portfolio(source, {}, [("sets/a.set", "EURUSD")])
            second = add_portfolio(source, {}, [("sets/a.set", "EURUSD"), ("sets/b.set", "GBPUSD")])

            shared, alone = shared_copies(source, ["sets/a.set", "sets/b.set"], first)

            self.assertEqual([copy["portfolio_id"] for copy in shared["portfolios"]], [second])
            self.assertTrue(shared["portfolios"][0]["same_file"])
            self.assertEqual([copy["portfolio_id"] for copy in alone["portfolios"]], [second])

    def test_a_deleted_origin_says_so(self) -> None:
        with broker_project() as (source, _memory):
            number = add_portfolio(source, {"portfolio_alias": "Port_105"}, [])
            self.assertEqual(
                portfolio_labels(source, [number, 900, 0, None]),
                {number: f"#{number} · Port_105", 900: "#900 (borrado)"},
            )


class SharedExclusionTests(unittest.TestCase):
    """El coordinador contra una memoria real y un nodo que escribe en ella."""

    @contextlib.contextmanager
    def broker(self, *, stores_origin: bool = True, fails: bool = False):
        with broker_project() as (source, memory):
            coordinator = PortfolioCoordinator([{
                "id": NODE, "name": "Bróker", "portfolio_project_dir": str(source.project),
                "portfolio_broker": "ICTRADING", "portfolio_account_type": "STANDARD",
                "url": "http://127.0.0.1:9",
            }], source.project / "settings.json")
            coordinator.notifications = LiveAuditNotificationStore(source.project / "avisos.json")
            calls: list[tuple[str, dict]] = []

            def post(_self, _node, path, payload, timeout=60):
                calls.append((path, payload))
                if fails:
                    return 409, {"error": "El nodo está auditando"}
                if not path.endswith("manual-members"):
                    source.exclude_strategy(payload)
                    return 200, {"quarantine_id": 1}
                return 200, self.write_manual(memory, payload, stores_origin)

            with mock.patch.object(PortfolioCoordinator, "_post_to_node", post):
                yield coordinator, source, memory, calls

    @staticmethod
    def write_manual(memory: Path, payload: dict, stores_origin: bool) -> dict:
        number, path = payload["portfolio_id"], payload["set_path"]
        inputs = inputs_of(memory, number)
        dates = inputs.setdefault("manual_audit_exclusions", {})
        origins = inputs.setdefault("manual_audit_exclusion_sources", {})
        if payload["operation"] == "exclude":
            dates[path] = "2026-12-15"
            if stores_origin:
                origins[path] = payload["source_portfolio_id"]
        else:
            dates.pop(path, None)
            origins.pop(path, None)
        with contextlib.closing(sqlite3.connect(memory)) as conn:
            conn.execute(
                "update portfolios set metrics_json=? where id=?", (json.dumps({"inputs": inputs}), number),
            )
            conn.commit()
        return {"portfolio_id": number, "source_portfolio_id": origins.get(path, 0)}

    @staticmethod
    def exclude(coordinator, memory: Path, number: int, path: str) -> dict:
        """Lo que hace la ruta: plan, la exclusión pedida y el arrastre."""
        body = {"portfolio_id": number, "set_path": path}
        plan = coordinator.shared_plan(NODE, "full_history", body)
        SharedExclusionTests.write_manual(
            memory, {**body, "operation": "exclude", "source_portfolio_id": number}, True,
        )
        return coordinator.propagate_exclusion(NODE, plan)

    def test_excluding_in_one_manual_portfolio_reaches_the_other_and_rings_the_bell(self) -> None:
        with self.broker() as (coordinator, source, memory, calls):
            first = add_manual(source, "Uno", "aaa", {"oro.set": {}})
            second = add_manual(source, "Dos", "bbb", {"copia.set": {"OnlyUp": "true"}})

            outcome = self.exclude(coordinator, memory, first, manual_set("oro.set", "aaa"))

            self.assertEqual(outcome, {"applied": [f"#{second} · Dos"], "failed": [], "error": ""})
            self.assertEqual(calls, [("/api/v1/portfolios/manual-members", {
                "operation": "exclude", "portfolio_id": second,
                "set_path": manual_set("copia.set", "bbb"), "source_portfolio_id": first,
            })])
            notice = coordinator.notifications.state()["events"][0]
            self.assertEqual(notice["kind"], "strategy_shared_exclusion")
            self.assertEqual(notice["level"], "info")
            self.assertIn(f"excluida desde el portafolio #{first} · Uno", notice["message"])
            self.assertIn(f"también en #{second} · Dos", notice["message"])

            detail = source.saved_portfolio_detail(second, "full_history")["portfolio"]
            self.assertEqual(detail["members"][0]["excluded_since"], "2026-12-15")
            self.assertEqual(detail["members"][0]["source_portfolio"], f"#{first} · Uno")

    def test_an_already_excluded_copy_is_left_alone(self) -> None:
        with self.broker() as (coordinator, source, memory, calls):
            first = add_manual(source, "Uno", "aaa", {"oro.set": {}})
            add_manual(source, "Dos", "bbb", {"oro.set": {}})
            path = manual_set("oro.set", "aaa")
            self.exclude(coordinator, memory, first, path)
            calls.clear()

            outcome = self.exclude(coordinator, memory, first, path)

            self.assertEqual((outcome["applied"], calls), ([], []))
            self.assertEqual(len(coordinator.notifications.state()["events"]), 1)

    def test_a_manual_exclusion_reaches_the_ubs_portfolio_that_has_it(self) -> None:
        with self.broker() as (coordinator, source, memory, calls):
            write_set(source.project / "sets" / "a.set")
            ubs = add_portfolio(source, {"portfolio_alias": "UBS"}, [("sets/a.set", "XAUUSD")])
            manual = add_manual(source, "Uno", "aaa", {"oro.set": {"EA_Comment": "subida"}})

            self.exclude(coordinator, memory, manual, manual_set("oro.set", "aaa"))

            path, payload = calls[0]
            self.assertEqual(path, "/api/v1/portfolios/exclude")
            self.assertEqual(payload["source_portfolio_id"], manual)
            self.assertNotIn("portfolio_id", payload)
            member = source.saved_portfolio_detail(ubs, "full_history")["portfolio"]["members"][0]
            self.assertTrue(member["excluded"])
            self.assertEqual(member["source_portfolio"], f"#{manual} · Uno")

    def test_a_ubs_exclusion_only_writes_on_the_manual_copy(self) -> None:
        # La cuarentena va por ruta: la otra cartera UBS ya la cumple sola, pero
        # el usuario tiene que saber que también le ha llegado.
        with self.broker() as (coordinator, source, _memory, calls):
            write_set(source.project / "sets" / "a.set")
            first = add_portfolio(source, {}, [("sets/a.set", "XAUUSD")])
            second = add_portfolio(source, {}, [("sets/a.set", "XAUUSD")])
            manual = add_manual(source, "Uno", "aaa", {"oro.set": {}})
            body = {"portfolio_id": first, "set_path": "sets/a.set", "reason_code": "manual"}

            plan = coordinator.shared_plan(NODE, "full_history", body)
            source.exclude_strategy(body)
            outcome = coordinator.propagate_exclusion(NODE, plan, "manual")

            self.assertEqual(outcome["applied"], [f"#{second}", f"#{manual} · Uno"])
            self.assertEqual([payload["portfolio_id"] for _path, payload in calls], [manual])

    def test_only_the_latest_of_each_family_is_announced(self) -> None:
        # Una mejora es el mismo portafolio más tarde: el que deja atrás no es «otro».
        with self.broker() as (coordinator, source, _memory, _calls):
            write_set(source.project / "sets" / "a.set")
            members = [("sets/a.set", "XAUUSD")]
            base = add_portfolio(source, {}, members)
            latest = add_portfolio(source, {"improvement_source_portfolio_id": base}, members)
            body = {"portfolio_id": latest, "set_path": "sets/a.set", "reason_code": "manual"}

            self.assertEqual(coordinator.shared_strategies(NODE, "full_history", body), [])
            (from_base,) = coordinator.shared_strategies(
                NODE, "full_history", {**body, "portfolio_id": base},
            )
            self.assertEqual([copy["portfolio_id"] for copy in from_base["portfolios"]], [latest])
            plan = coordinator.shared_plan(NODE, "full_history", body)
            source.exclude_strategy(body)
            self.assertEqual(coordinator.propagate_exclusion(NODE, plan, "manual")["applied"], [])
            self.assertEqual(coordinator.notifications.state()["events"], [])

    def test_a_superseded_portfolio_with_its_own_copy_is_excluded_too(self) -> None:
        with self.broker() as (coordinator, source, _memory, calls):
            for name in ("a", "b"):
                write_set(source.project / "sets" / f"{name}.set")
            base = add_portfolio(source, {}, [("sets/b.set", "XAUUSD")])
            latest = add_portfolio(
                source, {"improvement_source_portfolio_id": base}, [("sets/a.set", "XAUUSD")],
            )
            body = {"portfolio_id": latest, "set_path": "sets/a.set", "reason_code": "manual"}
            plan = coordinator.shared_plan(NODE, "full_history", body)
            source.exclude_strategy(body)

            coordinator.propagate_exclusion(NODE, plan, "manual")

            self.assertEqual([payload["set_path"] for _path, payload in calls], ["sets/b.set"])

    def test_a_sibling_outside_the_portfolio_keeps_the_portfolio_that_dragged_it(self) -> None:
        with self.broker() as (coordinator, source, _memory, calls):
            write_set(source.project / "sets" / "b.set")
            first = add_portfolio(source, {"portfolio_alias": "Origen"}, [("sets/a.set", "EURUSD")])
            other = add_portfolio(source, {}, [("sets/b.set", "GBPUSD")])
            body = {"set_path": "sets/b.set", "reason_code": "manual", "source_portfolio_id": first}

            plan = coordinator.shared_plan(NODE, "full_history", body)
            source.exclude_strategy(body)
            outcome = coordinator.propagate_exclusion(NODE, plan)

            self.assertEqual((outcome["applied"], calls), ([f"#{other}"], []))
            member = source.saved_portfolio_detail(other, "full_history")["portfolio"]["members"][0]
            self.assertEqual(member["source_portfolio"], f"#{first} · Origen")
            inventory = source.inventory("full_history", normalize_settings("full_history", {}))
            self.assertEqual(inventory["quarantine"][0]["source_portfolio"], f"#{first} · Origen")

    def test_a_copy_that_could_not_be_written_is_said(self) -> None:
        with self.broker(fails=True) as (coordinator, source, memory, _calls):
            first = add_manual(source, "Uno", "aaa", {"oro.set": {}})
            second = add_manual(source, "Dos", "bbb", {"oro.set": {}})

            outcome = self.exclude(coordinator, memory, first, manual_set("oro.set", "aaa"))

            self.assertEqual(outcome["applied"], [])
            self.assertEqual(outcome["failed"], [f"#{second} · Dos: El nodo está auditando"])
            notice = coordinator.notifications.state()["events"][0]
            self.assertEqual(notice["level"], "warning")
            self.assertIn("Pendiente en", notice["message"])

    def test_an_agent_without_the_port_is_named_as_pending_a_restart(self) -> None:
        with self.broker(stores_origin=False) as (coordinator, source, memory, _calls):
            first = add_manual(source, "Uno", "aaa", {"oro.set": {}})
            add_manual(source, "Dos", "bbb", {"oro.set": {}})

            outcome = self.exclude(coordinator, memory, first, manual_set("oro.set", "aaa"))

            self.assertEqual(len(outcome["applied"]), 1)
            self.assertIn("hay que reiniciar el agente", outcome["failed"][0])

    def test_reinstating_brings_the_copies_back_except_those_with_a_verdict(self) -> None:
        with self.broker() as (coordinator, source, memory, _calls):
            write_set(source.project / "sets" / "a.set")
            add_portfolio(source, {}, [("sets/a.set", "XAUUSD")])
            first = add_manual(source, "Uno", "aaa", {"oro.set": {}})
            second = add_manual(source, "Dos", "bbb", {"oro.set": {}})
            path = manual_set("oro.set", "aaa")
            source.exclude_strategy({"set_path": "sets/a.set", "reason_code": "degradation"})
            self.exclude(coordinator, memory, first, path)

            body = {"portfolio_id": first, "set_path": path}
            plan = coordinator.shared_plan(NODE, "full_history", body)
            outcome = coordinator.propagate_reinstatement(NODE, plan)

            self.assertEqual(outcome["applied"], [f"#{second} · Dos"])
            self.assertEqual(inputs_of(memory, second)["manual_audit_exclusions"], {})
            self.assertEqual(len(outcome["failed"]), 1)
            self.assertIn("sigue excluida por", outcome["failed"][0])
            self.assertEqual(len(source.quarantine_rows()), 1)

    def test_grid_has_its_own_quarantine_and_shares_nothing(self) -> None:
        with self.broker() as (coordinator, source, _memory, _calls):
            first = add_portfolio(source, {}, [("sets/a.set", "EURUSD")])
            add_portfolio(source, {}, [("sets/a.set", "EURUSD")])
            body = {"portfolio_id": first, "set_path": "sets/a.set"}
            self.assertEqual(coordinator.shared_strategies(NODE, "grid", body), [])
            self.assertEqual(len(coordinator.shared_strategies(NODE, "full_history", body)), 1)

    def test_a_new_manual_portfolio_says_what_the_broker_had_excluded(self) -> None:
        with self.broker() as (coordinator, source, memory, _calls):
            first = add_manual(source, "Uno", "aaa", {"oro.set": {}})
            self.exclude(coordinator, memory, first, manual_set("oro.set", "aaa"))
            new = add_manual(source, "Nueva", "bbb", {"oro.set": {}, "plata.set": {"StopLoss": "7"}})

            found = coordinator.already_excluded(NODE, new)

            self.assertEqual([row["set_name"] for row in found], ["oro.set"])
            self.assertEqual(found[0]["source_portfolio"], f"#{first} · Uno")
            self.assertEqual(list(excluded_elsewhere(source, new)), [manual_set("oro.set", "bbb")])


if __name__ == "__main__":
    unittest.main()
