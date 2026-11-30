"""Qué se está ejecutando ahora y cuánto le queda.

La petición del usuario (2026-10-20): el cron lanza un uso por agente y sigue
solo, así que entre el clic y el aviso de «terminada» la barra superior estaba
igual de quieta que cuando no pasa nada.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from mt5_manager.live_audit import live_audit_activity, live_audit_watch
from mt5_manager.manager import manager_schedule_routes
from mt5_manager.live_audit.live_audit_watch import LiveAuditRunState
from tests.live_audit.live_audit_cron_base import FakeServer, audit_state


def answers(audits: dict[str, object], broken: bool = False):
    def request(_node, _method, path, _payload=None, timeout=0):
        if broken:
            raise TimeoutError("sin red")
        if path == "/api/v1/status":
            return 200, {"capabilities": {"live_audit_restore_account": True}}
        return 200, {"audits": audits}
    return request


class ActivityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.addCleanup(self.temporary.cleanup)
        self.now = datetime(2026, 10, 20, 12, 0, tzinfo=timezone.utc)

    def _snapshot(self, audits: dict[str, object], broken: bool = False) -> dict[str, object]:
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request", side_effect=answers(audits, broken),
        ):
            return live_audit_activity.snapshot(self.server)

    def test_nothing_running_and_nothing_queued_shows_nothing(self) -> None:
        self.server = FakeServer(self.root, audit_state())
        state = self._snapshot({"11": {"status": "idle"}})
        self.assertFalse(state["active"])
        self.assertEqual(state["running"], [])
        self.assertEqual(state["recovery"], {})

    def test_a_running_use_carries_its_phase_and_percentage(self) -> None:
        # El porcentaje sale de `PROGRESS`, que es el mismo que pinta la
        # pantalla de la auditoría: dos cuentas distintas no pueden coexistir.
        self.server = FakeServer(self.root, audit_state())
        state = self._snapshot({"11": {
            "status": "testing", "progress_text": "Probando 3 de 4",
            "started_at": "2026-10-20T11:00:00+00:00",
        }})
        self.assertTrue(state["active"])
        row = state["running"][0]
        self.assertEqual(
            (row["status"], row["status_label"], row["percent"]), ("testing", "PROBANDO", 55),
        )
        self.assertEqual((row["node_name"], row["progress_text"]), ("Nodo N", "Probando 3 de 4"))

    def test_a_finished_use_is_not_activity(self) -> None:
        self.server = FakeServer(self.root, audit_state())
        self.assertEqual(self._snapshot({"11": {"status": "completed"}})["running"], [])

    def test_the_recovery_counts_how_many_are_left_of_the_batch(self) -> None:
        self.server = FakeServer(self.root, audit_state())
        runs = self.server.live_audit_runs
        for audit_id, status in (("11", "success"), ("22", "pending"), ("33", "pending")):
            runs.update(
                LiveAuditRunState.key("n", audit_id),
                catch_up_until="2026-10-17", catch_up_status=status,
            )
        state = self._snapshot({"11": {"status": "idle"}})
        self.assertEqual(state["recovery"], {
            "target_date": "2026-10-17", "total": 3, "done": 1, "pending": 2,
        })
        # Nada corre todavía, pero quedan dos por lanzar: eso es actividad.
        self.assertTrue(state["active"])

    def test_an_older_batch_does_not_contaminate_the_current_one(self) -> None:
        self.server = FakeServer(self.root, audit_state())
        runs = self.server.live_audit_runs
        runs.update(LiveAuditRunState.key("n", "11"),
                    catch_up_until="2026-10-10", catch_up_status="success")
        runs.update(LiveAuditRunState.key("n", "22"),
                    catch_up_until="2026-10-17", catch_up_status="pending")
        state = self._snapshot({"11": {"status": "idle"}})
        self.assertEqual(
            (state["recovery"]["target_date"], state["recovery"]["total"]), ("2026-10-17", 1),
        )

    def test_a_finished_batch_stops_being_activity(self) -> None:
        self.server = FakeServer(self.root, audit_state())
        self.server.live_audit_runs.update(
            LiveAuditRunState.key("n", "11"),
            catch_up_until="2026-10-17", catch_up_status="success",
        )
        state = self._snapshot({"11": {"status": "idle"}})
        self.assertEqual(state["recovery"]["pending"], 0)
        self.assertFalse(state["active"])

    def test_an_agent_that_does_not_answer_is_reported_not_crashed(self) -> None:
        self.server = FakeServer(self.root, audit_state())
        state = self._snapshot({}, broken=True)
        self.assertEqual(state["running"], [])
        self.assertEqual(state["issues"][0]["node_id"], "n")
        self.assertIn("No se pudo consultar el agente", state["issues"][0]["message"])

    def test_a_running_account_snapshot_is_activity_too(self) -> None:
        """Lo único que ocupa las terminales no puede dejar la barra quieta.

        Un sondeo entra y sale de cada cuenta real y pausa el pipeline
        mientras, así que dura lo suyo. Antes la chapa sólo conocía
        auditorías y comprobaciones: el usuario lanzaba el sondeo y no veía
        «nada activo» (2026-10-24).
        """
        self.server = FakeServer(self.root, audit_state())

        def request(_node, _method, path, _payload=None, timeout=0):
            if path == "/api/v1/status":
                return 200, {"capabilities": {"live_account_snapshot": True}}
            if path == "/api/v1/live-accounts":
                return 200, {"snapshot": {
                    "status": "extracting", "progress_text": "Leyendo la cuenta 3 de 4.",
                    "started_at": "2026-10-24T13:33:00+00:00",
                    "accounts": {
                        "a": {"status": "completed"}, "b": {"status": "completed"},
                        "c": {"status": "extracting"}, "d": {"status": "queued"},
                    },
                }}
            return 200, {"audits": {"11": {"status": "idle"}}}

        with mock.patch("mt5_manager.manager.manager_http.node_request", side_effect=request):
            state = live_audit_activity.snapshot(self.server)

        self.assertTrue(state["active"])
        self.assertEqual(state["running"], [])
        row = state["account_snapshots"][0]
        self.assertEqual(row["status_label"], "LEYENDO CUENTAS")
        self.assertEqual((row["done"], row["total"]), (2, 4))
        # 15 de arranque y el tramo largo repartido por cuentas leídas:
        # 15 + 75 × 2/4.
        self.assertEqual(row["percent"], 52)
        self.assertEqual(row["progress_text"], "Leyendo la cuenta 3 de 4.")

    def test_a_finished_account_snapshot_is_not_activity(self) -> None:
        self.server = FakeServer(self.root, audit_state())

        def request(_node, _method, path, _payload=None, timeout=0):
            if path == "/api/v1/status":
                return 200, {"capabilities": {"live_account_snapshot": True}}
            if path == "/api/v1/live-accounts":
                return 200, {"snapshot": {
                    "status": "completed", "accounts": {"a": {"status": "completed"}},
                }}
            return 200, {"audits": {"11": {"status": "idle"}}}

        with mock.patch("mt5_manager.manager.manager_http.node_request", side_effect=request):
            state = live_audit_activity.snapshot(self.server)

        self.assertEqual(state["account_snapshots"], [])
        self.assertFalse(state["active"])

    def test_the_manager_collection_remains_visible_after_the_agent_finishes(self) -> None:
        """Soltar terminales no es acabar: todavía se archivan los informes."""
        self.server = FakeServer(self.root, audit_state())
        self.server.live_account_runs = LiveAuditRunState(self.root / "accounts.json")
        self.server.live_account_runs.update(
            LiveAuditRunState.key("n", "__snapshot__"),
            owner="__wealth__", manager_status="collecting", manager_done=2,
            manager_total=4, manager_progress_text="Recogida 2 de 4",
            manager_started_at="2026-10-20T12:00:00+00:00",
        )
        state = self._snapshot({"11": {"status": "idle"}})
        row = state["manager_account_processing"][0]
        self.assertTrue(state["active"])
        self.assertEqual((row["node_name"], row["purpose"]), ("Nodo N", "wealth"))
        self.assertEqual((row["status_label"], row["percent"]), ("RECOGIENDO", 45))

    def test_the_manager_finish_cannot_disappear_between_browser_polls(self) -> None:
        """Una recogida rápida sigue visible veinte segundos al 100 %."""
        self.server = FakeServer(self.root, audit_state())
        self.server.live_account_runs = LiveAuditRunState(self.root / "accounts.json")
        key = LiveAuditRunState.key("n", "__snapshot__")
        self.server.live_account_runs.update(
            key, owner="__wealth__", manager_status="done", manager_done=4,
            manager_total=4, manager_progress_text="Patrimonio actualizado",
            manager_visible_until=1020,
        )
        with mock.patch(
            "mt5_manager.live_account.live_account_ingest.time.time", return_value=1001,
        ):
            state = self._snapshot({"11": {"status": "idle"}})
        row = state["manager_account_processing"][0]
        self.assertEqual((row["status_label"], row["percent"]), ("TERMINADO", 100))

        with mock.patch(
            "mt5_manager.live_account.live_account_ingest.time.time", return_value=1021,
        ):
            expired = self._snapshot({"11": {"status": "idle"}})
        self.assertEqual(expired["manager_account_processing"], [])

    def test_the_account_revision_changes_only_after_a_new_daily_ingestion(self) -> None:
        """La portada se repinta con su sondeo; una relectura de Patrimonio no.

        Las dos citas publican su tanda en el agente —el registro es uno por
        nodo— pero archivan en sitios distintos. Si la revisión mirase la
        tanda, una relectura de Patrimonio tiraría la caché de Cuentas en real
        sin haber tocado su archivo.
        """
        self.server = FakeServer(self.root, audit_state())
        self.server.live_account_runs = LiveAuditRunState(self.root / "accounts.json")
        self.assertEqual(self._snapshot({"11": {"status": "idle"}})["account_revision"], "")
        self.server.live_account_runs.update(
            LiveAuditRunState.key("n", "__wealth__"), ingested="wealth-v7",
        )
        self.assertEqual(self._snapshot({"11": {"status": "idle"}})["account_revision"], "")
        self.server.live_account_runs.update(
            LiveAuditRunState.key("n", "__daily__"), ingested="daily-v7",
        )
        revision = self._snapshot({"11": {"status": "idle"}})["account_revision"]
        self.assertIn("daily-v7", revision)

    def test_the_wealth_revision_changes_only_after_a_new_wealth_ingestion(self) -> None:
        """Patrimonio tiene su propia revisión, que el diario no mueve."""
        self.server = FakeServer(self.root, audit_state())
        self.server.live_account_runs = LiveAuditRunState(self.root / "accounts.json")
        self.assertEqual(self._snapshot({"11": {"status": "idle"}})["wealth_revision"], "")
        self.server.live_account_runs.update(
            LiveAuditRunState.key("n", "__daily__"), ingested="daily-v7",
        )
        self.assertEqual(self._snapshot({"11": {"status": "idle"}})["wealth_revision"], "")
        self.server.live_account_runs.update(
            LiveAuditRunState.key("n", "__wealth__"), ingested="wealth-v7",
        )
        revision = self._snapshot({"11": {"status": "idle"}})["wealth_revision"]
        self.assertIn("wealth-v7", revision)
        self.assertNotIn("daily-v7", revision)

    def _wealth(self, waiting: list[dict] = (), launched: list[dict] = ()):
        """La cita del patrimonio, sin tocar el registro de cuentas reales."""
        return mock.patch(
            "mt5_manager.live_account.live_account_wealth_watch.node_rows",
            side_effect=lambda _server, status: list(
                waiting if status == "waiting" else launched,
            ),
        )

    def _running_snapshot(self):
        def request(_node, _method, path, _payload=None, timeout=0):
            if path == "/api/v1/status":
                return 200, {"capabilities": {"live_account_snapshot": True}}
            if path == "/api/v1/live-accounts":
                return 200, {"snapshot": {
                    "status": "extracting", "accounts": {"a": {"status": "queued"}},
                }}
            return 200, {"audits": {"11": {"status": "idle"}}}
        return mock.patch(
            "mt5_manager.manager.manager_http.node_request", side_effect=request,
        )

    def test_the_wealth_reread_is_told_apart_from_the_nightly_snapshot(self) -> None:
        """Son la misma tanda en el agente y no lo mismo para quien espera.

        La diaria lee los últimos días; ésta, la vida entera de cada cuenta.
        Sin esto, Patrimonio no podía saber si lo que corre es lo suyo.
        """
        self.server = FakeServer(self.root, audit_state())
        with self._running_snapshot(), self._wealth(launched=[{"node_id": "n"}]):
            state = live_audit_activity.snapshot(self.server)
        self.assertEqual(state["account_snapshots"][0]["purpose"], "wealth")
        with self._running_snapshot(), self._wealth():
            state = live_audit_activity.snapshot(self.server)
        self.assertEqual(state["account_snapshots"][0]["purpose"], "daily")

    def test_a_wealth_appointment_waiting_shows_without_lighting_the_badge(self) -> None:
        """Esperar no es estar ocupado, y puede durar su tope de horas.

        Sale en el panel de las pantallas, que tiene sitio para decir desde
        cuándo y por qué; encender la chapa de la cabecera todo ese rato la
        convertiría en mobiliario.
        """
        self.server = FakeServer(self.root, audit_state())
        row = {"node_id": "n", "node_name": "Nodo N", "status": "waiting",
               "waiting_reason": "el agente está ocupado (generation)"}
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=answers({"11": {"status": "idle"}}),
        ), self._wealth(waiting=[row]):
            state = live_audit_activity.snapshot(self.server)
        self.assertEqual(state["wealth_waiting"], [row])
        self.assertFalse(state["active"])

    def test_the_route_answers_the_snapshot(self) -> None:
        self.server = FakeServer(self.root, audit_state())
        handler = ActivityHandler(self.server)
        parsed = type("Parsed", (), {"path": manager_schedule_routes.ACTIVITY_PATH})()
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=answers({"11": {"status": "comparing"}}),
        ):
            handled = manager_schedule_routes.handle_get(handler, parsed, [])
        self.assertTrue(handled)
        self.assertEqual(handler.status, 200)
        self.assertEqual(handler.payload["running"][0]["percent"], 85)


class CatchUpProgressTests(unittest.TestCase):
    """La cola y la barra tienen que contar lo mismo."""

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.addCleanup(self.temporary.cleanup)

    def test_the_click_resets_the_batch_so_the_bar_starts_at_zero(self) -> None:
        server = FakeServer(self.root, audit_state())
        server.live_audit_runs.update(
            LiveAuditRunState.key("n", "11"),
            catch_up_until="2026-10-10", catch_up_status="success",
        )
        live_audit_watch.request_catch_up(
            server, datetime(2026, 10, 20, 12, tzinfo=timezone.utc),
        )
        self.assertEqual(live_audit_activity.recovery(server), {
            "target_date": "2026-10-17", "total": 1, "done": 0, "pending": 1,
        })


class ActivityHandler:
    def __init__(self, server: FakeServer) -> None:
        self.server = server
        self.status = 0
        self.payload: dict[str, object] = {}

    def _send_json(self, status: int, payload: dict[str, object]) -> None:
        self.status, self.payload = status, payload


if __name__ == "__main__":
    unittest.main()
