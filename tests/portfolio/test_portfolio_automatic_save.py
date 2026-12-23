"""Guardado automático al terminar construcción, mejora o arreglo."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from mt5_manager.manager import manager_http
from mt5_manager.portfolio import portfolio_service
from mt5_manager.portfolio.portfolio_job_notices import manual_check_log_line
from mt5_manager.portfolio.portfolio_service import PortfolioCoordinator
from tools.package_layout import static_source


class AutomaticSaveTests(unittest.TestCase):
    def coordinator(self, root: str) -> PortfolioCoordinator:
        return PortfolioCoordinator(
            [{"id": "ic", "portfolio_broker": "ICTRADING", "url": "http://ic"}],
            Path(root) / "settings.json",
        )

    def test_construction_uses_the_selected_reference_and_keeps_all_proposals(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            coordinator = self.coordinator(temp)
            key = coordinator._key("ic", "full_history")
            coordinator.jobs[key] = {
                "status": "completed", "automatic_save": True,
                "automatic_save_key": "conservative",
            }
            coordinator.proposals[key] = [
                {"key": "aggressive"}, {"key": "balanced"}, {"key": "conservative"},
            ]
            with patch.object(
                coordinator, "save_to_node",
                return_value={"portfolio_id": 81, "portfolio_ids": {"conservative": 81}},
            ) as save:
                result = coordinator.automatic_save_completed(
                    "ic", "full_history", {"portfolio_type": "balanced"},
                )

        save.assert_called_once_with("ic", "full_history", "conservative")
        self.assertEqual(result["status"], "saved")
        self.assertEqual(len(coordinator.proposals[key]), 3)

    def test_a_save_failure_leaves_the_completed_proposal_available(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            coordinator = self.coordinator(temp)
            key = coordinator._key("ic", "full_history")
            coordinator.jobs[key] = {"status": "completed", "automatic_save": True}
            coordinator.proposals[key] = [{"key": "balanced"}]
            with patch.object(
                coordinator, "save_to_node", side_effect=ValueError("nodo apagado"),
            ):
                result = coordinator.automatic_save_completed(
                    "ic", "full_history", {},
                )

        self.assertEqual(result, {"status": "failed", "error": "nodo apagado"})
        self.assertEqual(coordinator.jobs[key]["status"], "completed")
        self.assertEqual(coordinator.proposals[key], [{"key": "balanced"}])

    def test_save_confirms_before_starting_the_inherited_manual_check(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            coordinator = self.coordinator(temp)
            payload = {"request_id": "save-1", "selected_key": "balanced"}
            order: list[str] = []
            with patch.object(coordinator, "prepare_save", return_value=payload), \
                    patch.object(coordinator, "pending_automatic_manual_check", return_value={}), \
                    patch.object(coordinator, "_send_save_payload", return_value=82), \
                    patch.object(coordinator, "confirm_save", side_effect=lambda *_: order.append("save")), \
                    patch.object(
                        coordinator, "start_automatic_manual_check",
                        side_effect=lambda *_: order.append("manual") or {"status": "started"},
                    ):
                result = coordinator.save_to_node("ic", "full_history", "balanced")

        self.assertEqual(order, ["save", "manual"])
        self.assertEqual(result["manual_check"], {"status": "started"})

    def test_inherited_manual_check_is_forwarded_after_the_save(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            coordinator = self.coordinator(temp)
            with patch.object(
                coordinator, "manual_check_preview",
                return_value={"strategies": [{"set_name": "nueva.set"}]},
            ), patch.object(
                coordinator, "manual_check_request", return_value={"portfolio_id": 82},
            ), patch.object(
                manager_http, "node_request", return_value=(202, {"queued": True}),
            ) as request:
                result = coordinator.start_automatic_manual_check(
                    "ic", "full_history", 82, {},
                )

        self.assertEqual(result, {"status": "queued"})
        request.assert_called_once_with(
            coordinator._node("ic"), "POST", "/api/v1/jobs/manual-check",
            {"portfolio_id": 82}, timeout=120,
        )

    def test_manual_check_is_ignored_when_automatic_save_is_off(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            coordinator = self.coordinator(temp)
            changes = {
                "automatic_save": False,
                "automatic_manual_check": {"models": ["tick"]},
            }
            with patch.object(coordinator, "update_settings", return_value={}), \
                    patch.object(coordinator, "_start_job", return_value={}) as start:
                coordinator.start("ic", "full_history", changes)

        self.assertIsNone(start.call_args.args[6])
        self.assertFalse(start.call_args.args[7])


class FinishedJobLogTests(unittest.TestCase):
    """El log y el panel tienen que decir que el cálculo acabó y dónde quedó.

    Visto el 2026-12-22 con una mejora de AXI: guardada como #127 y con su
    comprobación lanzada, el log terminaba en «4/5 · Buscando…» y el panel
    decía «Preparando cálculo UBS». Parecía un cálculo colgado.
    """

    def run_worker(self, temp: str, manual_check: dict | None) -> tuple[PortfolioCoordinator, str, str]:
        coordinator = AutomaticSaveTests.coordinator(self, temp)
        key = coordinator._key("ic", "full_history")
        log_path = Path(temp) / "calculo.log"
        log_path.write_text("", encoding="utf-8")
        coordinator.jobs[key] = {
            "id": "j1", "status": "running", "operation": "improve", "portfolio_id": 9,
            "automatic_save": True, "log_path": str(log_path), "stage": 4, "stage_total": 5,
        }
        source = MagicMock(broker="AXI", account="STANDARD")
        with patch.object(coordinator, "_calculation_source", return_value=source), \
                patch.object(coordinator, "_with_active_portfolio_members", side_effect=lambda *a: a[2]), \
                patch.object(portfolio_service, "_run_portfolio_operation", return_value=({}, [{"key": "aggressive"}])), \
                patch.object(coordinator, "prepare_save", return_value={"request_id": "r1"}), \
                patch.object(coordinator, "_send_save_payload", return_value=127), \
                patch.object(coordinator, "_invalidate_node_snapshots"), \
                patch.object(coordinator, "start_automatic_manual_check", return_value=manual_check):
            coordinator.jobs[key]["save_request_id"] = "r1"
            coordinator._worker("ic", "full_history", {}, "improve", 9)
        return coordinator, key, log_path.read_text(encoding="utf-8")

    def test_the_log_ends_with_the_proposals_the_save_and_the_manual_check(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            _, _, log = self.run_worker(temp, {"status": "started"})

        lines = [line.partition(" | ")[2] for line in log.splitlines()]
        self.assertEqual(lines, [
            "Propuestas listas · 1 propuesta(s)",
            "GUARDADO como portafolio #127",
            "Comprobación manual iniciada en el agente",
        ])

    def test_the_saved_job_keeps_a_finished_message_and_its_stage_count(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            coordinator, key, log = self.run_worker(temp, None)

        job = coordinator.jobs[key]
        self.assertEqual(job["status"], "idle")
        self.assertEqual(job["progress"], "Guardado como portafolio #127")
        self.assertEqual((job["stage"], job["stage_total"]), (5, 5))
        self.assertNotIn("Comprobación manual", log)

    def test_a_failed_manual_check_is_logged_as_an_error(self) -> None:
        self.assertEqual(
            manual_check_log_line({"status": "failed", "error": "nodo apagado"}),
            "ERROR comprobación manual · nodo apagado",
        )

    def test_the_three_monitors_treat_a_saved_job_as_finished(self) -> None:
        for name in ("portfolios.js", "portfolios_grid.js", "portfolios_monthly.js"):
            with self.subTest(page=name):
                script = static_source(name)
                self.assertIn("job.status === 'completed' || Boolean(job.last_saved_id)", script)
                self.assertNotIn("|| job.status === 'completed');", script)


if __name__ == "__main__":
    unittest.main()
