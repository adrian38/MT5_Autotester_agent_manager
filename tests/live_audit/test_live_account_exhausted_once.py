"""«Reintentos agotados» sale una vez por turno, no una por clic.

El 2026-12-01 a las 07:29 el usuario pulsó «Sondear ahora». La cita de las
23:00 de ICTrading ya había gastado sus cuatro intentos con 52560280 sin
historial, y el botón lanza sobre el mismo turno con un intento más. La cuenta
volvió a fallar, la recogida avisó de ello —con la cuenta y el motivo— y,
detrás, `launch_due` volvió a ver el turno fallido y por encima del tope y
repitió «Reintentos agotados … en todos los intentos de este turno», que tras
un solo clic se lee como un segundo error.
"""
from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from mt5_manager.live_account import live_account_watch
from mt5_manager.live_audit.live_audit_run_state import LiveAuditRunState

NODE = {"id": "ic", "name": "ICTrading Standard", "url": "http://127.0.0.1:1"}
WINDOW = "2026-11-30T23:00:00+01:00"
NOW = datetime(2026, 12, 1, 6, 30, 12, tzinfo=timezone.utc)
SETTINGS = {"retry_attempts": 3, "retry_delay_minutes": 10}


class ExhaustedOnceTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.runs = LiveAuditRunState(Path(folder.name) / "state.json")
        self.notices: list[dict] = []
        self.server = SimpleNamespace(
            live_account_runs=self.runs,
            live_account_scheduler_settings=SETTINGS,
            live_audit_notifications=SimpleNamespace(
                add=lambda *args, **kwargs: self.notices.append(
                    {"args": args, **kwargs},
                ),
            ),
        )
        self.key = self.runs.key("ic", live_account_watch.DAILY_KEY)

    def tick(self, window: str = WINDOW) -> None:
        with mock.patch.object(
            live_account_watch.live_account_schedule, "pending_window",
            return_value=(window, True),
        ), mock.patch.object(live_account_watch, "launch") as launch:
            live_account_watch.launch_due(self.server, NODE, "ic", [], {}, NOW)
        launch.assert_not_called()

    def failed_turn(self, attempts: int, window: str = WINDOW) -> None:
        self.runs.update(
            self.key, window=window, attempts=attempts, outcome="failed",
            last_attempt_at="2026-12-01T06:29:10+00:00",
        )

    def exhausted_notices(self) -> list[dict]:
        return [
            notice for notice in self.notices
            if notice.get("kind") == "account_snapshot_exhausted"
        ]

    def test_the_turn_that_runs_out_says_so(self) -> None:
        self.failed_turn(4)
        self.tick()
        self.assertEqual(len(self.exhausted_notices()), 1)
        self.assertEqual(self.runs.record(self.key)["outcome"], "exhausted")

    def test_the_button_on_a_spent_turn_does_not_repeat_it(self) -> None:
        self.failed_turn(4)
        self.tick()
        # «Sondear ahora»: un intento más sobre el mismo turno, y su recogida
        # vuelve a dejarlo fallido.
        self.failed_turn(5)
        self.tick()
        self.assertEqual(len(self.exhausted_notices()), 1)
        self.assertEqual(self.runs.record(self.key)["outcome"], "exhausted")

    def test_the_next_turn_warns_again(self) -> None:
        self.failed_turn(4)
        self.tick()
        tomorrow = "2026-12-01T23:00:00+01:00"
        self.failed_turn(4, tomorrow)
        self.tick(tomorrow)
        self.assertEqual(len(self.exhausted_notices()), 2)


if __name__ == "__main__":
    unittest.main()
