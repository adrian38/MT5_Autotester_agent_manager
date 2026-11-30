"""Las dos citas de cuentas se apartan de una auditoría en marcha.

El 2026-11-30 el manager arrancó a las 07:18 con la auditoría del sábado y la
relectura del patrimonio del domingo pendientes. En Vantage la auditoría larga
entró a las 07:18:18 y la relectura a las 07:18:23: `node_busy` sólo miraba el
trabajo de pruebas, el agente contestó 409 «Ya hay una auditoría o un sondeo
utilizando las terminales del nodo» y la cita se cerró hasta el domingo
siguiente, con un aviso rojo en la campana.

El sondeo diario tenía el mismo hueco: sólo se apartaba de otro sondeo, así que
una auditoría larga le gastaba los tres reintentos en rechazos ya sabidos.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from mt5_manager.live_account import (
    live_account_inventory, live_account_terminals, live_account_watch,
    live_account_wealth_watch,
)
from mt5_manager.live_account.live_account_ingest import DAILY_KEY

from .live_account_fixtures import FakeServer, node_state, snapshot_state
from .test_live_account_wealth_cron import NODE, SATURDAY, WealthCronBase

NOW = datetime(2026, 10, 21, 23, 30, tzinfo=ZoneInfo("Europe/Madrid"))
BUSY = (409, {"error": "Ya hay una auditoría o un sondeo utilizando las terminales del nodo"})
RUNNING_AUDIT = {"audit-105": {"status": "testing"}, "audit-109": {"status": "completed"}}


class TerminalsTests(unittest.TestCase):
    def ask(self, answer: Any) -> str:
        side = answer if isinstance(answer, Exception) else None
        with mock.patch.object(
            live_account_terminals.manager_http, "node_request",
            side_effect=side, return_value=None if side else answer,
        ):
            return live_account_terminals.audit_running(NODE)

    def test_a_running_audit_is_named(self) -> None:
        reason = self.ask((200, {"audits": RUNNING_AUDIT}))
        self.assertIn("auditoría", reason)
        self.assertIn("audit-105", reason)
        self.assertNotIn("audit-109", reason)

    def test_only_a_yes_from_the_agent_holds_the_appointment_back(self) -> None:
        """Un agente que no contesta no es un agente ocupado: el 409 manda."""
        self.assertEqual(self.ask((200, {"audits": {"a": {"status": "completed"}}})), "")
        self.assertEqual(self.ask((404, {"error": "Ruta no encontrada"})), "")
        self.assertEqual(self.ask(TimeoutError("se agotó")), "")

    def test_a_busy_rejection_is_told_apart_from_any_other_409(self) -> None:
        """El agente contesta 409 también a una petición mal formada."""
        self.assertTrue(live_account_terminals.rejected_as_busy(*BUSY))
        self.assertTrue(live_account_terminals.rejected_as_busy(
            409, {"error": "Ya hay una auditoría utilizando las terminales del nodo"},
        ))
        self.assertFalse(live_account_terminals.rejected_as_busy(
            409, {"error": "Periodo de sondeo no válido"},
        ))
        self.assertFalse(live_account_terminals.rejected_as_busy(500, BUSY[1]))


class DailyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.server = FakeServer(Path(self.folder.name), node_state(), enabled=True)
        self.posts: list[str] = []

    def tick(self, audits: dict[str, Any], now: datetime = NOW) -> None:
        def node_request(node, method, path, payload=None, timeout=10):
            if method == "POST":
                self.posts.append(path)
                return 202, {"snapshot": {"status": "queued"}}
            if path == "/api/v1/status":
                return 200, {"capabilities": {"live_account_snapshot": True}}
            if path == "/api/v1/live-accounts":
                return 200, {"snapshot": snapshot_state("idle")}
            if path == "/api/v1/live-audits":
                return 200, {"audits": audits}
            raise AssertionError(f"ruta inesperada {path}")

        with mock.patch("mt5_manager.manager.manager_http.node_request", node_request), \
                mock.patch(
                    "mt5_manager.live_account.live_account_expectation_refresh."
                    "refresh_expectations", return_value=0,
                ):
            live_account_watch.tick(self.server, now)

    def test_a_running_audit_holds_the_snapshot_without_spending_an_attempt(self) -> None:
        self.tick(RUNNING_AUDIT)
        self.assertEqual(self.posts, [])
        record = self.server.live_account_runs.record(
            self.server.live_account_runs.key("axi", DAILY_KEY),
        )
        self.assertFalse(record.get("attempts"))
        self.assertEqual(self.server.events(), [])

    def test_it_enters_once_the_audit_is_over(self) -> None:
        self.tick(RUNNING_AUDIT)
        self.tick({"audit-105": {"status": "completed"}}, NOW + timedelta(minutes=40))
        self.assertEqual(self.posts, ["/api/v1/live-accounts/snapshot"])


class LaunchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.server = FakeServer(Path(self.folder.name), node_state())

    def launch(self, answer: tuple[int, Any], **extra: Any) -> str:
        with mock.patch.object(
            live_account_watch.manager_http, "node_request", return_value=answer,
        ):
            return live_account_watch.launch(
                self.server, self.server.nodes[0], "axi", "turno", 1, NOW, **extra,
            )

    def test_a_busy_rejection_writes_nothing_for_who_waits(self) -> None:
        self.assertEqual(self.launch(BUSY, wait_if_busy=True), "busy")
        self.assertEqual(self.server.events(), [])
        self.assertEqual(self.server.live_account_runs.record(
            self.server.live_account_runs.key("axi", DAILY_KEY),
        ), {})

    def test_without_waiting_it_is_still_a_failed_attempt(self) -> None:
        self.assertEqual(self.launch(BUSY), "failed")
        self.assertIn("rechazó", self.server.events()[0]["title"])

    def test_another_409_is_a_failure_even_for_who_waits(self) -> None:
        answer = (409, {"error": "Periodo de sondeo no válido"})
        self.assertEqual(self.launch(answer, wait_if_busy=True), "failed")

    def test_an_accepted_snapshot_says_so(self) -> None:
        self.assertEqual(self.launch((202, {"snapshot": {"status": "queued"}})), "launched")


class WealthTests(WealthCronBase):
    def run_tick(
        self, audits: dict[str, Any], now: datetime = SATURDAY, result: str = "",
    ) -> list[Any]:
        """Una vuelta con esas auditorías en el agente y ese final del lanzamiento."""
        launched: list[Any] = []

        def node_request(node, method, path, payload=None, timeout=10):
            if path == "/api/v1/live-audits":
                return 200, {"audits": audits}
            return 200, {"job": {"status": "idle", "job_type": "generation"}}

        def fake_launch(server, node_, node_id, window, attempts, now_, **extra):
            launched.append(extra)
            if result == "busy":
                return "busy"
            self.runs.update(self.runs.key(node_id, extra["cita"]), outcome="running")
            return "launched"

        with mock.patch.object(
            live_account_inventory, "node_accounts", return_value=self.accounts,
        ), mock.patch.object(
            live_account_wealth_watch.manager_http, "node_request", node_request,
        ), mock.patch.object(live_account_watch, "launch", fake_launch):
            live_account_wealth_watch.tick(self.server, now)
        return launched

    def test_a_running_audit_leaves_the_reread_waiting(self) -> None:
        self.assertEqual(self.run_tick(RUNNING_AUDIT), [])
        record = self.record()
        self.assertEqual(record["status"], "waiting")
        self.assertIn("auditoría", record["waiting_reason"])
        self.assertFalse(record.get("completed_at"))

    def test_a_late_busy_rejection_waits_instead_of_closing_the_appointment(self) -> None:
        """Lo de Vantage: el «libre» llegó tarde y el 409 cerraba la semana."""
        self.run_tick({}, result="busy")
        record = self.record()
        self.assertEqual(record["status"], "waiting")
        self.assertEqual(record["waiting_reason"], live_account_wealth_watch.BUSY_REJECTION)
        self.assertFalse(record.get("completed_at"))
        self.assertEqual(self.notifications.rows, [])
        self.assertEqual(len(self.run_tick({}, SATURDAY + timedelta(minutes=5))), 1)
        self.assertEqual(self.record()["status"], "launched")

    def test_the_manual_run_reports_a_busy_rejection_as_skipped(self) -> None:
        with mock.patch.object(
            live_account_inventory, "node_accounts", return_value=self.accounts,
        ), mock.patch.object(
            live_account_wealth_watch.manager_http, "node_request",
            return_value=(200, {"job": {"status": "idle"}, "audits": {}}),
        ), mock.patch.object(live_account_watch, "launch", return_value="busy"):
            answer = live_account_wealth_watch.run_now(self.server)
        self.assertEqual(answer["launched"], [])
        self.assertEqual(
            answer["skipped"],
            [{"node_id": "axi", "reason": live_account_wealth_watch.BUSY_REJECTION}],
        )


if __name__ == "__main__":
    unittest.main()
