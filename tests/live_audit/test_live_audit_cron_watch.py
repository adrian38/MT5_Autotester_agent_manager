"""Una vuelta del vigilante: avisos siempre, lanzamiento solo si toca.

Salio de `test_live_audit_cron.py` al pasar ese fichero de 600 lineas. Aqui no
hay aritmetica de citas: se mira lo que el vigilante lee del agente, lo que le
manda y lo que deja escrito en la campana.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from mt5_manager.live_audit import live_audit_schedule, live_audit_watch
from mt5_manager.live_audit.live_audit_watch import LiveAuditRunState
from tests.live_audit.live_audit_cron_base import FakeServer, audit_state, published_audit


class WatchTickTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.addCleanup(self.temporary.cleanup)

    @staticmethod
    def node_answers(audits: dict[str, object], posted: list[object] | None = None):
        def request(_node, method, path, payload=None, timeout=0):
            if path == "/api/v1/status":
                return 200, {"capabilities": {"live_audit_restore_account": True}}
            if method == "GET":
                return 200, {"audits": audits}
            if posted is not None:
                posted.append((path, payload))
            return 202, {"audit": {"status": "queued"}}
        return request

    def test_the_bell_only_speaks_when_a_running_audit_finishes(self) -> None:
        server = FakeServer(self.root, audit_state())
        running = {"11": {"status": "testing"}, "22": {"status": "completed"}}
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request", side_effect=self.node_answers(running),
        ):
            live_audit_watch.tick(server)
        # Primera vuelta: sólo recuerda. Un resultado de hace tres semanas no
        # es una noticia.
        self.assertEqual([], server.events())
        finished = {
            "11": {"status": "completed", "finished_at": "2026-10-24T22:10:00+00:00"},
            "22": {"status": "completed"},
        }
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request", side_effect=self.node_answers(finished),
        ):
            live_audit_watch.tick(server)
        events = server.events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["level"], "success")
        self.assertIn("Cartera viva", events[0]["title"])
        self.assertEqual(events[0]["audit_id"], "11")

    def test_a_use_whose_card_is_closed_is_watched_just_the_same(self) -> None:
        # El 2026-10-19 AXI tenía una sola tarjeta abierta y cuatro usos reales:
        # los otros tres terminaron en el agente sin un aviso, y su turno se
        # quedó en «corriendo» para siempre porque nadie miraba su estado.
        server = FakeServer(self.root, audit_state(configured_audit_ids=["22"]))
        for audits in ({"11": {"status": "testing"}}, {"11": {"status": "completed"}}):
            with mock.patch(
                "mt5_manager.manager.manager_http.node_request",
                side_effect=self.node_answers(audits),
            ):
                live_audit_watch.tick(server)
        events = server.events()
        self.assertEqual([event["audit_id"] for event in events], ["11"])
        self.assertIn("Cartera viva", events[0]["title"])
        self.assertEqual(
            "success",
            server.live_audit_runs.record(LiveAuditRunState.key("n", "11"))["outcome"],
        )

    def test_completion_is_announced_when_the_general_status_times_out(self) -> None:
        server = FakeServer(self.root, audit_state(), enabled=True)
        key = LiveAuditRunState.key("n", "11")
        server.live_audit_runs.update(key, last_status="testing", outcome="running")
        posted: list[object] = []
        answer = self.node_answers({"11": {"status": "completed"}, "22": {"status": "idle"}}, posted)

        def request(node, method, path, payload=None, timeout=0):
            if path == "/api/v1/status":
                raise TimeoutError("estado general")
            return answer(node, method, path, payload, timeout)

        with mock.patch("mt5_manager.manager.manager_http.node_request", side_effect=request):
            live_audit_watch.tick(server)
            live_audit_watch.tick(server)

        self.assertEqual([], posted)
        self.assertEqual("success", server.live_audit_runs.record(key)["outcome"])
        self.assertEqual(["audit_completed"], [event["kind"] for event in server.events()])

    def test_a_failure_is_an_error_with_the_reason_of_the_agent(self) -> None:
        server = FakeServer(self.root, audit_state())
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self.node_answers({"11": {"status": "testing"}}),
        ):
            live_audit_watch.tick(server)
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self.node_answers(
                {"11": {"status": "failed", "error": "MT5 no entregó el HTML"}},
            ),
        ):
            live_audit_watch.tick(server)
        event = server.events()[0]
        self.assertEqual(event["level"], "error")
        self.assertEqual(event["message"], "MT5 no entregó el HTML")

    def test_watching_never_launches_while_the_switch_is_off(self) -> None:
        server = FakeServer(self.root, audit_state())
        posted: list[object] = []
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self.node_answers({"11": {"status": "idle"}}, posted),
        ):
            live_audit_watch.tick(server)
        self.assertEqual([], posted)

    def test_only_the_portfolios_marked_as_active_are_audited(self) -> None:
        server = FakeServer(self.root, audit_state(), enabled=True)
        posted: list[object] = []
        audits = {"11": {"status": "idle"}, "22": {"status": "idle"}}
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self.node_answers(audits, posted),
        ):
            live_audit_watch.tick(server)
        self.assertEqual([path for path, _payload in posted], ["/api/v1/live-audits/11/run"])

    def test_what_the_manager_decides_does_not_travel_to_the_agent(self) -> None:
        # El Excel de atribución, las parejas a mano y las estrategias ya
        # revisadas se aplican al leer: siguen en el perfil después de que el
        # cron vuelva a auditar, y por eso no se le mandan al nodo.
        server = FakeServer(self.root, audit_state(), enabled=True)
        posted: list[object] = []
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self.node_answers({"11": published_audit()}, posted),
        ):
            live_audit_watch.tick(server)
        _path, payload = posted[0]
        for key in live_audit_schedule.MANAGER_ONLY_PROFILE_KEYS:
            self.assertNotIn(key, payload)
        self.assertEqual(payload["period_mode"], "fixed_dates")
        self.assertEqual(payload["period_start_date"], "2026-01-01")
        self.assertEqual(payload["audit_key"], "11")
        self.assertEqual(payload["restore_password"], "r")
        # Y el aviso de la campana cuenta ese periodo como lo que es.
        started = [row for row in server.events() if row["kind"] == "audit_started"]
        self.assertIn("periodo 2026-01-01 a", started[0]["message"])
        self.assertIn("enganchado al final de la última auditoría", started[0]["message"])
        self.assertIn("Auditoría semanal lanzada", started[0]["title"])
        # Y el perfil guardado conserva lo que no viajó.
        profile = server.live_audit_settings.state("n")["profiles"]["11"]
        self.assertEqual(profile["manual_pairs"], {"1": "2"})

    def test_the_cron_decides_the_terminals_over_the_checkbox_of_the_use(self) -> None:
        # La casilla del perfil es la del botón «Auditar ahora», que se marca
        # con alguien delante. Una cita de madrugada es otra cosa: manda la
        # política del programador, y por defecto es la terminal principal.
        state = audit_state()
        state["profiles"]["11"]["use_multiterminal"] = True
        server = FakeServer(self.root, state, enabled=True)
        posted: list[object] = []
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self.node_answers({"11": published_audit()}, posted),
        ):
            live_audit_watch.tick(server)
        self.assertIs(posted[0][1]["use_multiterminal"], False)

    def test_the_cron_can_hand_the_night_the_whole_multiterminal(self) -> None:
        server = FakeServer(
            self.root, audit_state(), enabled=True, use_multiterminal=True,
        )
        posted: list[object] = []
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self.node_answers({"11": published_audit()}, posted),
        ):
            live_audit_watch.tick(server)
        self.assertIs(posted[0][1]["use_multiterminal"], True)

    def test_the_last_saturday_accumulates_from_the_oldest_active_start(self) -> None:
        state = audit_state()
        state["profiles"]["11"].update({
            "period_mode": "fixed_dates", "period_start_date": "2026-09-01",
            "period_end_date": "2026-10-24",
        })
        portfolios = mock.Mock()
        portfolios.saved.return_value = {
            "portfolio": {"created_at": "2026-09-09T00:07:00+00:00"},
        }
        server = FakeServer(
            self.root, state, portfolios=portfolios, enabled=True,
            monthly_full_audit=True,
        )
        posted: list[object] = []
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self.node_answers({"11": published_audit()}, posted),
        ):
            live_audit_watch.launch_due(
                server, server.nodes[0], "n", state, {"11": published_audit()},
                datetime(2026, 10, 31, 22, 1, tzinfo=timezone.utc),
            )
        _path, payload = posted[0]
        self.assertEqual(payload["period_mode"], "fixed_dates")
        self.assertEqual(payload["period_start_date"], "2026-09-09")
        self.assertEqual(payload["period_end_date"], "2026-10-31")
        started = [row for row in server.events() if row["kind"] == "audit_started"]
        self.assertIn("auditoría larga acumulada", started[0]["message"])
        self.assertIn("Auditoría larga lanzada", started[0]["title"])
        live_audit_watch.record_transitions(
            server, server.nodes[0], "n", state, {"11": published_audit()},
        )
        finished = [row for row in server.events() if row["kind"] == "audit_completed"]
        self.assertIn("Auditoría larga completada", finished[0]["title"])
        record = server.live_audit_runs.record(LiveAuditRunState.key("n", "11"))
        self.assertEqual(record["last_full_audit_end"], "2026-10-31")
        following = live_audit_watch.live_audit_full_period.audit_period(
            server, "n", state["profiles"]["11"], record,
            "2026-11-28T22:00:00+00:00", live_audit_watch.scheduled_audit_ids,
        )
        self.assertEqual(following["period_start_date"], "2026-10-31")
        self.assertEqual(following["period_end_date"], "2026-11-28")
        portfolios.saved.return_value = {
            "portfolio": {"created_at": "2026-11-10T09:00:00+00:00"},
        }
        new_use = live_audit_watch.live_audit_full_period.audit_period(
            server, "n", state["profiles"]["11"], {},
            "2026-11-28T22:00:00+00:00", live_audit_watch.scheduled_audit_ids,
        )
        self.assertEqual(new_use["period_start_date"], "2026-11-10")

    def test_a_long_audit_born_on_the_day_of_the_appointment_is_not_launched(self) -> None:
        # El uso nació el mismo sábado de la cita, así que el tramo acumulado
        # empieza y termina el 31. Lanzarlo mandaba al tester FromDate=ToDate y
        # MT5 no arrancaba: ocho «no se encontró ningún reporte» y dos
        # reintentos con la misma ventana vacía.
        state = audit_state()
        state["profiles"]["11"].update({
            "period_mode": "fixed_dates", "period_start_date": "2026-09-01",
            "period_end_date": "2026-10-24",
        })
        portfolios = mock.Mock()
        portfolios.saved.return_value = {
            "portfolio": {"created_at": "2026-10-31T20:40:04+00:00"},
        }
        server = FakeServer(
            self.root, state, portfolios=portfolios, enabled=True,
            monthly_full_audit=True,
        )
        posted: list[object] = []
        now = datetime(2026, 10, 31, 22, 1, tzinfo=timezone.utc)
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self.node_answers({"11": published_audit()}, posted),
        ):
            live_audit_watch.launch_due(
                server, server.nodes[0], "n", state, {"11": published_audit()}, now,
            )
        self.assertEqual([], posted)
        events = server.events()
        self.assertEqual([row["kind"] for row in events], ["full_audit_empty"])
        self.assertEqual(events[0]["level"], "info")
        self.assertIn("2026-10-31", events[0]["message"])
        record = server.live_audit_runs.record(LiveAuditRunState.key("n", "11"))
        self.assertEqual(record["last_full_audit_end"], "2026-10-31")
        self.assertEqual(record["outcome"], "success")
        # El turno queda cumplido: la vuelta siguiente no reintenta la misma
        # ventana vacía ni repite el aviso.
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self.node_answers({"11": published_audit()}, posted),
        ):
            live_audit_watch.launch_due(
                server, server.nodes[0], "n", state, {"11": published_audit()}, now,
            )
        self.assertEqual([], posted)
        self.assertEqual(len(server.events()), 1)
        # Y la larga del mes siguiente arranca donde habría terminado ésta.
        following = live_audit_watch.live_audit_full_period.audit_period(
            server, "n", state["profiles"]["11"], record,
            "2026-11-28T22:00:00+00:00", live_audit_watch.scheduled_audit_ids,
        )
        self.assertEqual(following["period_start_date"], "2026-10-31")
        self.assertEqual(following["period_end_date"], "2026-11-28")

    def test_the_bell_only_claims_the_chain_when_the_period_comes_from_it(self) -> None:
        # «fixed_dates» es justo lo que trae un perfil con fechas fijas. Leerlo
        # como prueba de encadenado hacía que el aviso jurase arrancar donde
        # terminó la última auditoría mientras repetía la ventana del perfil.
        state = audit_state()
        state["profiles"]["11"].update({
            "period_mode": "fixed_dates", "period_start_date": "2026-10-01",
            "period_end_date": "2026-10-11",
        })
        server = FakeServer(self.root, state, enabled=True)
        posted: list[object] = []
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self.node_answers({"11": {"status": "idle"}}, posted),
        ):
            live_audit_watch.tick(server)
        _path, payload = posted[0]
        self.assertEqual(payload["period_start_date"], "2026-10-01")
        started = [row for row in server.events() if row["kind"] == "audit_started"]
        self.assertIn("periodo configurado en el uso", started[0]["message"])
        self.assertNotIn("enganchado", started[0]["message"])

    def test_one_audit_at_a_time_per_agent(self) -> None:
        state = audit_state(live_audit_ids=["11", "22"])
        state["profiles"]["22"]["live_trading"] = True
        server = FakeServer(self.root, state, enabled=True)
        posted: list[object] = []
        idle = {"11": {"status": "idle"}, "22": {"status": "idle"}}
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self.node_answers(idle, posted),
        ):
            live_audit_watch.tick(server)
        self.assertEqual([path for path, _payload in posted], ["/api/v1/live-audits/11/run"])
        # Mientras esa corre, el agente tiene su pipeline pausado: la otra
        # espera a la vuelta siguiente, aunque también le toque.
        running = {"11": {"status": "testing"}, "22": {"status": "idle"}}
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self.node_answers(running, posted),
        ):
            live_audit_watch.tick(server)
        self.assertEqual(len(posted), 1)

    @staticmethod
    def _answers_with_snapshot(snapshot: object, posted: list[object]):
        """Como `node_answers`, pero el nodo contesta también por su sondeo."""
        def request(_node, method, path, payload=None, timeout=0):
            if path == "/api/v1/status":
                return 200, {"capabilities": {"live_audit_restore_account": True}}
            if path == "/api/v1/live-accounts":
                return (200, {"snapshot": snapshot}) if snapshot is not None else (404, {})
            if method == "GET":
                return 200, {"audits": {"11": {"status": "idle"}}}
            posted.append((path, payload))
            return 202, {"audit": {"status": "queued"}}
        return request

    def test_the_cron_waits_while_the_account_snapshot_holds_the_terminals(self) -> None:
        # El candado del agente es uno para auditar y para sondear. Pedirlo
        # mientras sondea no es una auditoría: es un 409, un intento perdido y
        # diez minutos de espera (AXI y RoboForex, 2026-11-01).
        server = FakeServer(self.root, audit_state(), enabled=True)
        posted: list[object] = []
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self._answers_with_snapshot({"status": "extracting"}, posted),
        ):
            live_audit_watch.tick(server)
        self.assertEqual([], posted, "se lanzó encima del sondeo de cuentas")
        self.assertEqual([], server.events(), "esperar no es noticia para la campana")
        record = server.live_audit_runs.record(LiveAuditRunState.key("n", "11"))
        self.assertNotEqual(record.get("outcome"), "failed", "esperar no gasta un intento")
        # Terminado el sondeo, la vuelta siguiente lanza sin que nadie toque nada.
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self._answers_with_snapshot({"status": "completed"}, posted),
        ):
            live_audit_watch.tick(server)
        self.assertEqual([path for path, _payload in posted], ["/api/v1/live-audits/11/run"])

    def test_an_agent_that_cannot_answer_about_its_snapshot_is_launched_as_before(self) -> None:
        # Sólo un «sí» frena. Un agente antiguo sin la ruta del sondeo no puede
        # quedarse sin auditar para siempre: si estuviera ocupado lo rechazaría.
        server = FakeServer(self.root, audit_state(), enabled=True)
        posted: list[object] = []
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self._answers_with_snapshot(None, posted),
        ):
            live_audit_watch.tick(server)
        self.assertEqual([path for path, _payload in posted], ["/api/v1/live-audits/11/run"])

    def test_asking_about_the_snapshot_is_a_get_with_the_switch_off(self) -> None:
        # La pregunta nueva no puede convertir una vuelta de vigilancia en una
        # escritura: sin el interruptor, el barrido sigue siendo sólo lectura.
        server = FakeServer(self.root, audit_state())
        methods: list[str] = []

        def request(_node, method, path, payload=None, timeout=0):
            methods.append(method)
            if path == "/api/v1/status":
                return 200, {"capabilities": {"live_audit_restore_account": True}}
            if path == "/api/v1/live-accounts":
                return 200, {"snapshot": {"status": "extracting"}}
            return 200, {"audits": {"11": {"status": "idle"}}}

        with mock.patch("mt5_manager.manager.manager_http.node_request", side_effect=request):
            live_audit_watch.tick(server)
        self.assertEqual(set(methods), {"GET"})

    def test_the_modern_use_id_keeps_its_creation_time(self) -> None:
        created = live_audit_watch._audit_use_created_at("audit-170-mvdscovr-2")
        self.assertEqual(created.isoformat(), "2026-10-18T12:12:24.183000+00:00")
        self.assertIsNone(live_audit_watch._audit_use_created_at("170"))

    def test_a_409_rejected_launch_counts_as_a_failed_attempt(self) -> None:
        server = FakeServer(self.root, audit_state(), enabled=True)

        def rejecting(_node, method, path, payload=None, timeout=0):
            if path == "/api/v1/status":
                return 200, {"capabilities": {"live_audit_restore_account": True}}
            if method == "GET":
                return 200, {"audits": {"11": {"status": "idle"}}}
            return 409, {"error": "El agente está ocupado"}

        with mock.patch("mt5_manager.manager.manager_http.node_request", side_effect=rejecting):
            live_audit_watch.tick(server)
        event = server.events()[0]
        self.assertEqual(event["level"], "error")
        self.assertEqual(event["kind"], "launch_rejected")
        record = server.live_audit_runs.record(LiveAuditRunState.key("n", "11"))
        self.assertEqual((record["outcome"], record["attempts"]), ("failed", 1))

    def test_a_finished_failure_remains_pending_for_the_second_attempt(self) -> None:
        server = FakeServer(self.root, audit_state(), enabled=True)
        now = datetime(2026, 11, 7, 23, 12, tzinfo=timezone.utc)
        window, pending = live_audit_schedule.pending_window(
            server.live_audit_scheduler_settings, None, now,
        )
        self.assertTrue(pending)
        key = LiveAuditRunState.key("n", "11")
        server.live_audit_runs.update(
            key, window=window, outcome="failed", attempts=1,
            last_attempt_at="2026-11-07T22:00:57+00:00",
        )
        failed = {
            "status": "failed", "last_result": None,
            "finished_at": "2026-11-07T22:01:48+00:00",
        }
        posted: list[object] = []
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self.node_answers({"11": failed}, posted),
        ):
            live_audit_watch.launch_due(
                server, server.nodes[0], "n", audit_state(), {"11": failed}, now,
            )
        self.assertEqual([path for path, _payload in posted], ["/api/v1/live-audits/11/run"])
        self.assertEqual(server.live_audit_runs.record(key)["attempts"], 2)

    def test_a_failed_retry_does_not_reopen_an_appointment_already_met(self) -> None:
        """`audit-105` de AXI, 2026-12-07: la cita del 05/12 ya estaba cumplida.

        Un relanzamiento posterior falló y el cron lo tomó por la cita
        sin hacer: tres reintentos con un periodo de un domingo.
        """
        server = FakeServer(self.root, audit_state(), enabled=True)
        now = datetime(2026, 12, 7, 16, 0, tzinfo=timezone.utc)
        window, _pending = live_audit_schedule.pending_window(
            server.live_audit_scheduler_settings, None, now,
        )
        key = LiveAuditRunState.key("n", "11")
        server.live_audit_runs.update(
            key, window=window, outcome="failed", attempts=1,
            last_attempt_at="2026-12-07T14:51:43+00:00",
        )
        failed = {
            "status": "failed", "audit_id": "20261207_155143_834611",
            "finished_at": "2026-12-07T15:12:00+00:00",
            "last_payload": {
                "audit_id": "20261207_043224_161495",
                "completed_at": "2026-12-07T04:08:46+00:00",
            },
        }
        posted: list[object] = []
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self.node_answers({"11": failed}, posted),
        ):
            live_audit_watch.launch_due(
                server, server.nodes[0], "n", audit_state(), {"11": failed}, now,
            )
        self.assertEqual(posted, [])

    def test_an_unreachable_node_warns_once_and_reports_its_recovery(self) -> None:
        server = FakeServer(self.root, audit_state(), enabled=True)
        with mock.patch("mt5_manager.manager.manager_http.node_request", side_effect=OSError("sin red")):
            live_audit_watch.tick(server)
        self.assertEqual([], server.events())
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self.node_answers({"11": {"status": "testing"}}),
        ):
            live_audit_watch.tick(server)
        self.assertEqual([], server.events())
        with mock.patch("mt5_manager.manager.manager_http.node_request", side_effect=OSError("sin red")):
            live_audit_watch.tick(server)
            live_audit_watch.tick(server)
        self.assertEqual([], server.events())
        with mock.patch("mt5_manager.manager.manager_http.node_request", side_effect=OSError("sin red")):
            live_audit_watch.tick(server)
            live_audit_watch.tick(server)
        self.assertEqual(
            [event["kind"] for event in server.events()], ["scheduler_node_unavailable"],
        )
        with mock.patch(
            "mt5_manager.manager.manager_http.node_request",
            side_effect=self.node_answers({"11": {"status": "testing"}}),
        ):
            live_audit_watch.tick(server)
        self.assertEqual(
            [event["kind"] for event in server.events()],
            ["scheduler_node_recovered", "scheduler_node_unavailable"],
        )

    def test_an_old_runtime_warning_does_not_wait_for_network_confirmation(self) -> None:
        server = FakeServer(self.root, audit_state(), enabled=True)
        live_audit_watch.record_node_issue(
            server, server.nodes[0], "n", "old_runtime", "Hay que reiniciar el agente.",
        )
        self.assertEqual(
            [event["kind"] for event in server.events()], ["scheduler_node_unavailable"],
        )

    def test_the_dialog_can_see_what_is_marked_but_not_configured(self) -> None:
        state = audit_state(
            configured_audit_ids=["22"], live_audit_ids=["11"],
            credential_state={"11": {
                "source_password_saved": True, "tester_password_saved": False,
            }},
        )
        state["profiles"]["11"]["tester_server"] = ""
        server = FakeServer(self.root, state)
        rows = live_audit_watch.targets(server)
        self.assertEqual([row["audit_id"] for row in rows["audits"]], [])
        self.assertEqual([row["audit_id"] for row in rows["blocked"]], ["11"])
        self.assertEqual(rows["blocked"][0]["label"], "Cartera viva")
        self.assertIn("servidor tester", rows["blocked"][0]["block_reason"])
        self.assertIn("contraseña tester", rows["blocked"][0]["block_reason"])

    def test_a_saved_live_use_does_not_need_to_stay_open_in_the_form(self) -> None:
        state = audit_state(configured_audit_ids=["22"], live_audit_ids=["11"])
        state["profiles"]["11"].update({
            "portfolio_type": "balanced", "source_login": "1",
            "source_server": "Real", "tester_login": "2", "tester_server": "Tester",
        })
        state["credential_state"] = {"11": {
            "source_password_saved": True, "tester_password_saved": True,
        }}
        server = FakeServer(self.root, state)

        self.assertEqual(live_audit_watch.scheduled_audit_ids(
            state, server.live_audit_scheduler_settings,
        ), ["11"])
        rows = live_audit_watch.targets(server)
        self.assertEqual([row["audit_id"] for row in rows["audits"]], ["11"])
        self.assertEqual(rows["blocked"], [])

    def test_a_missing_final_account_is_visible_before_the_appointment(self) -> None:
        server = FakeServer(
            self.root, audit_state(restore_account={"configured": False}),
        )
        rows = live_audit_watch.targets(server)
        self.assertEqual([row["audit_id"] for row in rows["audits"]], [])
        self.assertEqual([row["audit_id"] for row in rows["blocked"]], ["11"])
        self.assertIn("cuenta final", rows["blocked"][0]["block_reason"])


if __name__ == "__main__":
    unittest.main()
