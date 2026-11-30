"""El sondeo de cuentas reales en el agente.

Lo que se comprueba aquí es la orquestación, que es lo que puede dejar un
terminal con la cuenta de un tercero: que pausa el pipeline, que lee una cuenta
tras otra, que un fallo no tumba la tanda, que restaura y reanuda pase lo que
pase, y que el estado publicado no lleva contraseñas.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from mt5_manager.live_account import live_account_snapshot
from mt5_manager.live_audit.live_audit_engine import LiveAuditController
from tests.helpers import ASYNC_TIMEOUT, wait_until
from tests.live_audit.live_audit_engine_base import FakeOwner

FINAL = {"completed", "failed", "stopped", "idle"}


def payload(**changes: object) -> dict[str, object]:
    row = {
        "snapshot_key": "2026-10-21T23:00:00+02:00",
        "period_start_date": "2026-10-17",
        "period_end_date": "2026-10-21",
        "restore_login": "333",
        "restore_server": "CapitalPoint-Live",
        "restore_password": "restore-secret",
        "accounts": [
            {"account_key": "111@Axi-US50-Live", "login": "111",
             "server": "Axi-US50-Live", "password": "real-secret"},
            {"account_key": "222@RoboForex-ECN", "login": "222",
             "server": "RoboForex-ECN", "password": "otro-secreto"},
        ],
    }
    row.update(changes)
    return row


class FakeInfo:
    def __init__(self, login: str, server: str) -> None:
        self.login = int(login)
        self.server = server
        self.currency = "EUR"
        self.balance = 1000.0
        self.equity = 1012.5


class FakeTerminal:
    connected = True


class FakeMt5:
    """Lo justo que el sondeo le pide a MT5: quién es y si está conectado.

    La comprobación de la cuenta la hace el propio módulo del sondeo, que no
    la toma del auditor: así el fichero se porta idéntico a los agentes, donde
    esa función no siempre existe suelta. Por eso el doble la tiene que pasar.
    """

    def __init__(self, login: str = "0", server: str = "") -> None:
        self.login = login
        self.server = server
        self.shutdowns = 0
        self.history_deals: tuple[object, ...] = ("un deal",)
        """Lo que el terminal tiene bajado de la cuenta. Vacío es la avería."""

    def history_deals_get(self, *_args: object) -> tuple[object, ...]:
        return self.history_deals

    def account_info(self) -> FakeInfo:
        return FakeInfo(self.login, self.server)

    def terminal_info(self) -> FakeTerminal:
        return FakeTerminal()

    def shutdown(self) -> None:
        self.shutdowns += 1


class RequestTests(unittest.TestCase):
    def test_an_account_without_password_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            live_account_snapshot.normalize_snapshot_request(payload(accounts=[
                {"login": "111", "server": "Axi-US50-Live"},
            ]))

    def test_without_the_final_account_nothing_is_read(self) -> None:
        with self.assertRaises(ValueError) as caught:
            live_account_snapshot.normalize_snapshot_request(payload(restore_login=""))
        self.assertIn("cuenta final", str(caught.exception))

    def test_mt4_keeps_the_read_account_and_needs_no_final_account(self) -> None:
        request = live_account_snapshot.normalize_snapshot_request(payload(
            restore_login="", restore_server="", restore_password="",
            accounts=[{
                "login": "111", "server": "Axi-US50-Live",
                "password": "p", "terminal": "mt4",
            }],
        ))
        self.assertEqual(request["accounts"][0]["terminal"], "mt4")
        self.assertEqual(request["restore_login"], "")

    def test_too_many_accounts_are_refused(self) -> None:
        with self.assertRaises(ValueError):
            live_account_snapshot.normalize_snapshot_request(payload(accounts=[
                {"login": str(index), "server": "S", "password": "p"}
                for index in range(live_account_snapshot.MAXIMUM_ACCOUNTS + 1)
            ]))

    def test_the_account_key_defaults_to_login_and_server(self) -> None:
        request = live_account_snapshot.normalize_snapshot_request(payload(accounts=[
            {"login": "111", "server": "Axi-US50-Live", "password": "p"},
        ]))
        self.assertEqual(request["accounts"][0]["account_key"], "111@Axi-US50-Live")

    def test_a_period_without_start_asks_for_the_whole_life(self) -> None:
        request = live_account_snapshot.normalize_snapshot_request(
            payload(period_start_date=""),
        )
        start, end = live_account_snapshot.snapshot_period(
            request, datetime(2026, 10, 21, 21, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(end.date().isoformat(), "2026-10-21")
        self.assertLess((end - start).days, live_account_snapshot.DEFAULT_HISTORY_DAYS + 1)
        self.assertGreater((end - start).days, 3000)

    def test_the_period_never_reaches_past_the_present(self) -> None:
        now = datetime(2026, 10, 21, 21, 0, tzinfo=timezone.utc)
        _start, end = live_account_snapshot.snapshot_period(
            live_account_snapshot.normalize_snapshot_request(payload()), now,
        )
        self.assertEqual(end, now)

    def test_a_date_that_is_not_a_date_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            live_account_snapshot.normalize_snapshot_request(
                payload(period_end_date="el martes"),
            )


class SnapshotHarness(unittest.TestCase):
    """El arnes del sondeo: un controlador con MT5, exportacion y restauracion
    de mentira. No lleva pruebas; las llevan las dos clases que lo heredan."""

    def setUp(self) -> None:
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.owner = FakeOwner("running")
        self.controller = LiveAuditController(self.owner, Path(self.folder.name))
        self.read: list[str] = []
        self.restored: list[dict[str, object]] = []
        self.controller._login_terminal = self._login
        self.controller._synchronised_history = lambda *_args: ([], {})
        self.controller._export_native_account_report = self._export
        self.controller._close_terminal_pids = lambda *_args: None
        self.controller._restore_tester_login = self._restore
        self.controller.snapshot_retry_pause_seconds = 0.0
        self.failing: set[str] = set()
        self.failing_once: set[str] = set()
        self.history_deals: tuple[object, ...] = ("un deal",)

    def _login(self, login, password, server, remember_for=None):
        self.controller._remember_real_account_terminal(
            str(remember_for), "Terminal.1",
            {"name": "MT5_1", "mt5_path": r"C:\MT5\terminal64.exe"},
        )
        mt5 = FakeMt5(login, server)
        mt5.history_deals = self.history_deals
        return (
            mt5, "Terminal.1",
            {"name": "MT5_1", "mt5_path": r"C:\MT5\terminal64.exe"}, set(),
        )

    def _empty_window(self) -> None:
        """El historial de la ventana vino vacío después de sincronizar."""
        self.controller._synchronised_history = (
            lambda *_args: ([], {"history_empty_after_sync": True})
        )

    def _export(self, *, mt5, request, profile_name, terminal_path, login, server,
                period_start, period_end, destination):
        self.read.append(str(login))
        if str(login) in self.failing:
            raise RuntimeError("MT5 no entregó el HTML nativo")
        if str(login) in self.failing_once:
            self.failing_once.discard(str(login))
            raise RuntimeError("authorization failed (Invalid account)")
        Path(destination).parent.mkdir(parents=True, exist_ok=True)
        Path(destination).write_text("<html></html>", encoding="utf-8")
        return {
            "filename": Path(destination).name, "sha256": "abc", "bytes": 13,
            "native_terminal_report": True,
        }

    def _restore(self, request):
        self.restored.append(dict(request))
        return [{"terminal": "MT5_1", "restored": True, "error": None}]

    def _wait(self) -> dict:
        last: dict = {}

        def finished() -> bool:
            nonlocal last
            last = self.controller.account_snapshot_state()
            return str(last.get("status")) in FINAL

        if not wait_until(finished, interval=.01):
            raise AssertionError(
                f"Plazo de {ASYNC_TIMEOUT:g}s agotado: el sondeo sigue en "
                f"'{last.get('status')}'"
            )
        return last


class SnapshotRunTests(SnapshotHarness):
    def test_it_reads_every_account_and_restores_and_resumes(self) -> None:
        self.controller.start_account_snapshot(payload())
        state = self._wait()
        self.assertEqual(state["status"], "completed")
        self.assertEqual(self.read, ["111", "222"])
        self.assertEqual(self.owner.pause_calls, 1)
        self.assertEqual(self.owner.resume_calls, 1)
        self.assertEqual(self.restored[0]["restore_login"], "333")

    def test_each_account_publishes_its_report_and_its_balance(self) -> None:
        self.controller.start_account_snapshot(payload())
        state = self._wait()
        row = state["accounts"]["111@Axi-US50-Live"]
        self.assertEqual(row["status"], "completed")
        self.assertEqual(row["currency"], "EUR")
        self.assertAlmostEqual(row["balance"], 1000.0)
        self.assertEqual(row["report"]["filename"], "account_111_Axi-US50-Live.html")

    def test_a_failing_account_does_not_take_the_batch_down(self) -> None:
        self.failing = {"111"}
        self.controller.start_account_snapshot(payload())
        state = self._wait()
        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["accounts"]["111@Axi-US50-Live"]["status"], "failed")
        self.assertIn("HTML nativo", state["accounts"]["111@Axi-US50-Live"]["error"])
        self.assertEqual(state["accounts"]["222@RoboForex-ECN"]["status"], "completed")
        self.assertEqual(self.owner.resume_calls, 1)

    def test_a_failed_account_is_read_again_after_the_others(self) -> None:
        """Vantage, 18-30 de noviembre: 34933859 falló seis sondeos seguidos
        de forma intermitente, y cada fallo costaba una semana de patrimonio."""
        self.failing_once = {"111"}
        self.controller.start_account_snapshot(payload())
        state = self._wait()
        self.assertEqual(self.read, ["111", "222", "111"])
        row = state["accounts"]["111@Axi-US50-Live"]
        self.assertEqual((row["status"], row["error"]), ("completed", None))
        self.assertTrue(any("Segundo intento para 111" in line for line in state["log_lines"]))

    def test_the_second_try_is_only_one_and_keeps_its_error(self) -> None:
        self.failing = {"111"}
        self.controller.start_account_snapshot(payload())
        state = self._wait()
        self.assertEqual(self.read, ["111", "222", "111"])
        self.assertEqual(state["accounts"]["111@Axi-US50-Live"]["status"], "failed")

    def test_an_account_whose_history_never_arrived_is_not_published(self) -> None:
        """El 2026-11-09 el informe salió sin una sola fila y se publicó igual.

        Pasaba la validación del HTML —firma del terminal, título y login— y
        la cuenta quedaba `completed` con cero operaciones, indistinguible de
        una semana en calma. Aquí ni se exporta: la cuenta falla y el turno se
        reintenta.
        """
        self._empty_window()
        self.history_deals = ()
        self.controller.start_account_snapshot(payload())
        state = self._wait()
        self.assertEqual(self.read, [])
        row = state["accounts"]["111@Axi-US50-Live"]
        self.assertEqual(row["status"], "failed")
        self.assertIn("historial", row["error"])
        self.assertEqual(self.owner.resume_calls, 1)

    def test_an_account_still_without_funds_is_not_judged(self) -> None:
        """Sin saldo no hay con qué distinguir, así que no se le exige nada.

        Con saldo sí: no existe un saldo sin un solo movimiento, porque hasta
        el ingreso que fundó la cuenta es un deal.
        """
        cold = FakeMt5("111", "Axi-US50-Live")
        cold.history_deals = ()
        detail = {"history_empty_after_sync": True}
        end = datetime(2026, 11, 9, tzinfo=timezone.utc)
        self.controller._require_loaded_history(cold, detail, 0.0, end)
        with self.assertRaises(RuntimeError):
            self.controller._require_loaded_history(cold, detail, 2_060.75, end)

    def test_a_quiet_window_is_read_as_usual_when_the_history_is_there(self) -> None:
        """Una ventana sin cierres es normal: lo anómalo es no tener historial."""
        self._empty_window()
        self.controller.start_account_snapshot(payload())
        state = self._wait()
        self.assertEqual(self.read, ["111", "222"])
        self.assertEqual(state["accounts"]["111@Axi-US50-Live"]["status"], "completed")

    def test_the_terminals_come_back_even_when_the_whole_batch_fails(self) -> None:
        self.controller._login_terminal = lambda *_args, **_kwargs: (_ for _ in ()).throw(
            RuntimeError("ninguna terminal aceptó el login"),
        )
        self.controller.start_account_snapshot(payload())
        state = self._wait()
        self.assertEqual(state["status"], "completed")
        self.assertTrue(self.restored)
        self.assertEqual(self.owner.resume_calls, 1)

    def test_the_published_state_never_carries_a_password(self) -> None:
        self.controller.start_account_snapshot(payload())
        state = self._wait()
        self.assertNotIn("real-secret", repr(state))
        self.assertNotIn("restore-secret", repr(state))
        stored = (Path(self.folder.name) / "live_audits" / "account_snapshot.json").read_text(
            encoding="utf-8",
        )
        self.assertNotIn("real-secret", stored)

    def test_an_idle_pipeline_is_not_paused_nor_resumed(self) -> None:
        owner = FakeOwner("idle")
        controller = LiveAuditController(owner, Path(self.folder.name) / "idle")
        controller._login_terminal = self._login
        controller._synchronised_history = lambda *_args: ([], {})
        controller._export_native_account_report = self._export
        controller._close_terminal_pids = lambda *_args: None
        controller._restore_tester_login = self._restore
        controller.snapshot_retry_pause_seconds = 0.0
        controller.start_account_snapshot(payload())
        self.controller = controller
        self._wait()
        self.assertEqual(owner.pause_calls, 0)
        self.assertEqual(owner.resume_calls, 0)


class StopTests(SnapshotHarness):
    """El botón de parar: corta entre cuentas y no deja terminales prestadas.

    Lo que no puede pasar es que parar sea peor que no parar: un terminal con
    la cuenta de un tercero, un pipeline pausado para siempre, o un «detenido»
    que el cron relance diez minutos después. Lo último se comprueba en la
    recogida (`test_live_account_cron`), que es donde vive la política.
    """

    def _stop_while_reading(self, login: str) -> None:
        """Pide la parada justo cuando el sondeo está dentro de esa cuenta."""
        export = self.controller._export_native_account_report

        def exporting(**kwargs):
            result = export(**kwargs)
            if str(kwargs["login"]) == login:
                self.controller.stop_account_snapshot()
            return result

        self.controller._export_native_account_report = exporting

    def test_stopping_cuts_between_accounts_and_still_gives_the_terminals_back(self) -> None:
        self._stop_while_reading("111")
        self.controller.start_account_snapshot(payload())
        state = self._wait()
        self.assertEqual(state["status"], "stopped")
        self.assertEqual(self.read, ["111"])
        self.assertEqual(state["accounts"]["111@Axi-US50-Live"]["status"], "completed")
        self.assertEqual(state["accounts"]["222@RoboForex-ECN"]["status"], "queued")
        self.assertTrue(self.restored)
        self.assertEqual(self.owner.resume_calls, 1)

    def test_a_stopped_snapshot_is_not_a_failed_one(self) -> None:
        """Sin `error`: es lo que la portada pinta en rojo y lo que reintenta."""
        self._stop_while_reading("111")
        self.controller.start_account_snapshot(payload())
        state = self._wait()
        self.assertIsNone(state.get("error"))
        self.assertIn("detenido", str(state.get("progress_text")).casefold())

    def test_stopping_with_nothing_in_flight_is_refused(self) -> None:
        with self.assertRaises(ValueError) as caught:
            self.controller.stop_account_snapshot()
        self.assertIn("en curso", str(caught.exception))

    def test_the_stop_request_does_not_leak_into_the_next_snapshot(self) -> None:
        """Sin esto, el sondeo siguiente se pararía antes de su primera cuenta."""
        self._stop_while_reading("111")
        self.controller.start_account_snapshot(payload())
        self._wait()
        self.read.clear()
        self.controller._export_native_account_report = self._export
        self.controller.start_account_snapshot(payload())
        state = self._wait()
        self.assertEqual(state["status"], "completed")
        self.assertEqual(self.read, ["111", "222"])


class LockTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.controller = LiveAuditController(FakeOwner("idle"), Path(self.folder.name))

    def test_a_snapshot_in_flight_blocks_an_audit_and_the_other_way_round(self) -> None:
        self.controller.account_snapshot["status"] = "extracting"
        self.assertTrue(self.controller.is_running())
        with self.assertRaises(RuntimeError):
            self.controller.start_account_snapshot(payload())
        self.controller.account_snapshot["status"] = "completed"
        self.assertFalse(self.controller.is_running())
        self.controller.states["9"] = {"status": "testing"}
        with self.assertRaises(RuntimeError) as caught:
            self.controller.start_account_snapshot(payload())
        self.assertIn("terminales del nodo", str(caught.exception))

    def test_an_interrupted_snapshot_does_not_come_back_as_running(self) -> None:
        self.controller.account_snapshot.update(status="extracting", snapshot_id="x")
        self.controller._persist_snapshot()
        again = LiveAuditController(FakeOwner("idle"), Path(self.folder.name))
        self.assertEqual(again.account_snapshot["status"], "failed")
        self.assertFalse(again.is_running())

    def test_the_artifact_is_only_served_for_the_visible_snapshot(self) -> None:
        self.controller.account_snapshot.update(snapshot_id="20261021_230000_000001")
        with self.assertRaises(FileNotFoundError):
            self.controller.account_snapshot_artifact("otro", "account_x.html")
        for name in ("../secreto.html", "informe.exe", ""):
            with self.assertRaises((ValueError, FileNotFoundError)):
                self.controller.account_snapshot_artifact("20261021_230000_000001", name)


if __name__ == "__main__":
    unittest.main()
