"""Comprobación manual: qué se comprueba, qué se exporta y quién avisa."""
from __future__ import annotations

import ast
import io
import json
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools.package_layout import module_source
from mt5_manager.portfolio.portfolio_service import PortfolioCoordinator
from mt5_manager.live_audit import live_audit_activity
from mt5_manager.portfolio import portfolio_manual_check
from mt5_manager.manual_check import (
    manual_check_watch,
)




def _member(candidate: str, name: str, symbol: str = "XAUUSD", **extra) -> dict:
    return {
        "candidate_id": candidate, "set_name": name, "set_path": f"/data/ic/outputs/{name}",
        "symbol": symbol, "timeframe": "H1", "units": 1, **extra,
    }


class FakeSource:
    def __init__(self, portfolios: dict[int, dict], project: Path | None = None) -> None:
        self.portfolios = portfolios
        self.project = project or Path("/data/ic")

    def saved_portfolio_detail(self, portfolio_id: int, _scope: str) -> dict:
        if portfolio_id not in self.portfolios:
            raise ValueError(f"No existe el portafolio #{portfolio_id}")
        return {"portfolio": self.portfolios[portfolio_id]}


class NewStrategyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source = FakeSource({
            48: {"id": 48, "members": [_member("IC:1", "uno.set")]},
            53: {
                "id": 53,
                "members": [_member("IC:1", "uno.set"), _member("IC:2", "dos.set")],
                "improvement_origin": {"source_id": 48, "root_id": 48, "lineage": [
                    {"portfolio_id": 48},
                ]},
            },
            62: {
                "id": 62, "alias": "Arreglo",
                "members": [
                    _member("IC:1", "uno.set"), _member("IC:2", "dos.set"),
                    _member("IC:3", "tres.set", "EURUSD"),
                ],
                "improvement_origin": {"source_id": 53, "root_id": 48, "lineage": [
                    {"portfolio_id": 48}, {"portfolio_id": 53},
                ]},
            },
        })

    def test_only_what_no_ancestor_already_had_is_new(self) -> None:
        preview = portfolio_manual_check.new_strategies(self.source, 62, "full_history")

        self.assertEqual([row["set_name"] for row in preview["strategies"]], ["tres.set"])
        self.assertEqual(preview["total_members"], 3)
        self.assertEqual(preview["origin_ids"], [53, 48])
        self.assertEqual(preview["unreadable_origins"], [])

    def test_a_portfolio_without_ancestors_is_new_whole(self) -> None:
        preview = portfolio_manual_check.new_strategies(self.source, 48, "full_history")

        self.assertEqual([row["set_name"] for row in preview["strategies"]], ["uno.set"])
        self.assertEqual(preview["origin_ids"], [])

    def test_a_deleted_ancestor_is_declared_instead_of_counted_as_empty(self) -> None:
        del self.source.portfolios[53]

        preview = portfolio_manual_check.new_strategies(self.source, 62, "full_history")

        self.assertEqual(preview["unreadable_origins"], [53])
        # 48 sigue leyendose, asi que `uno.set` no vuelve a MT5 por el fallo.
        self.assertEqual([row["set_name"] for row in preview["strategies"]], ["dos.set", "tres.set"])

    def test_excluded_members_are_not_comprobable(self) -> None:
        self.source.portfolios[62]["members"][2]["excluded"] = True

        preview = portfolio_manual_check.new_strategies(self.source, 62, "full_history")

        self.assertEqual(preview["strategies"], [])

    def test_the_default_period_is_the_year_that_ends_today(self) -> None:
        self.assertEqual(
            portfolio_manual_check.default_period(date(2026, 10, 21)),
            ("2025.10.21", "2026.10.21"),
        )
        self.assertEqual(
            portfolio_manual_check.default_period(date(2024, 2, 29))[0], "2023.02.28",
        )

    def test_the_request_sent_to_the_node_recalculates_the_strategies(self) -> None:
        request = portfolio_manual_check.start_request(self.source, 62, "full_history", {
            "from_date": "2025.01.01", "to_date": "2026.01.01",
            "models": ["tick"], "use_multiterminal": False, "lot": 0.05,
            "strategies": [{"set_path": "/data/ic/outputs/inventado.set"}],
        })

        self.assertEqual([row["set_name"] for row in request["strategies"]], ["tres.set"])
        self.assertEqual(request["models"], ["tick"])
        self.assertFalse(request["use_multiterminal"])
        self.assertEqual(request["lot"], 0.05)

    def test_the_settings_of_the_last_check_come_back_in_the_next_one(self) -> None:
        # Son del agente: el usuario no quiere repetir periodo y lote en cada
        # portafolio del mismo broker.
        remembered = {
            "from_date": "2024.01.01", "to_date": "2024.12.31", "lot": 0.25,
            "use_multiterminal": False, "models": ["tick"],
        }

        preview = portfolio_manual_check.new_strategies(
            self.source, 62, "full_history", remembered,
        )

        self.assertTrue(preview["remembered"])
        self.assertEqual(preview["from_date"], "2024.01.01")
        self.assertEqual(preview["lot"], 0.25)
        self.assertFalse(preview["use_multiterminal"])
        self.assertEqual(preview["models"], ["tick"])
        # Lo que nunca se recuerda: qué estrategias son nuevas.
        self.assertEqual([row["set_name"] for row in preview["strategies"]], ["tres.set"])

    def test_without_anything_remembered_the_defaults_stand(self) -> None:
        preview = portfolio_manual_check.new_strategies(self.source, 62, "full_history", {})

        self.assertFalse(preview["remembered"])
        self.assertEqual(preview["lot"], 0.01)
        self.assertEqual(preview["models"], ["ohlc", "tick"])
        self.assertTrue(preview["use_multiterminal"])

    def test_settings_can_be_configured_before_the_portfolio_exists(self) -> None:
        settings = portfolio_manual_check.check_settings({
            "lot": 0.12, "models": ["tick"], "use_multiterminal": False,
        })

        self.assertEqual(settings["lot"], 0.12)
        self.assertEqual(settings["models"], ["tick"])
        self.assertFalse(settings["use_multiterminal"])
        self.assertTrue(settings["remembered"])
        self.assertIn("from_date", settings)

    def test_the_settings_travel_between_agents_without_mixing(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "manual_check_settings.json"
            portfolio_manual_check.remember_settings(path, "ic", {
                "from_date": "2024.01.01", "to_date": "2024.12.31", "lot": 0.25,
                "use_multiterminal": False, "models": ["tick"],
                "strategies": [{"set_name": "tres.set"}], "portfolio_id": 62,
            })

            self.assertEqual(portfolio_manual_check.saved_settings(path, "ic"), {
                "from_date": "2024.01.01", "to_date": "2024.12.31", "lot": 0.25,
                "use_multiterminal": False, "models": ["tick"],
            })
            # Ni las estrategias ni el portafolio se guardan, y otro agente
            # sigue con sus valores de fábrica.
            self.assertEqual(portfolio_manual_check.saved_settings(path, "axi"), {})

    def test_a_broken_settings_file_does_not_block_the_modal(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "manual_check_settings.json"
            path.write_text("{roto", encoding="utf-8")

            self.assertEqual(portfolio_manual_check.saved_settings(path, "ic"), {})
            portfolio_manual_check.remember_settings(path, "ic", {"lot": 0.02})
            self.assertEqual(portfolio_manual_check.saved_settings(path, "ic"), {"lot": 0.02})

    def test_a_portfolio_without_new_strategies_does_not_start(self) -> None:
        self.source.portfolios[62]["members"] = [_member("IC:1", "uno.set")]

        with self.assertRaises(ValueError):
            portfolio_manual_check.start_request(self.source, 62, "full_history", {})

    def test_only_the_strategies_marked_in_the_modal_are_sent(self) -> None:
        # Relanzar sólo las que se quedaron sin informe; la selección recorta lo
        # recalculado aquí y no puede colar un set que no sea nuevo.
        del self.source.portfolios[53]

        request = portfolio_manual_check.start_request(self.source, 62, "full_history", {
            "selected_set_paths": [
                "/data/ic/outputs/tres.set", "/data/ic/outputs/uno.set",
            ],
        })

        self.assertEqual([row["set_name"] for row in request["strategies"]], ["tres.set"])

    def test_a_selection_with_nothing_new_left_does_not_start(self) -> None:
        for selection in ([], ["/data/ic/outputs/uno.set"], "tres.set"):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                portfolio_manual_check.start_request(
                    self.source, 62, "full_history", {"selected_set_paths": selection},
                )

    def test_generation_keeps_the_automatic_check_out_of_builder_settings(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            coordinator = PortfolioCoordinator(
                [{"id": "ic", "portfolio_broker": "ICTRADING"}],
                Path(temp) / "settings.json",
            )
            changes = {
                "capital": 10000,
                "automatic_save": True,
                "automatic_save_key": "aggressive",
                "automatic_manual_check": {"models": ["tick"], "lot": 0.02},
            }
            with patch.object(
                coordinator, "update_settings", return_value={"capital": 10000},
            ) as update, patch.object(
                coordinator, "_start_job", return_value={"status": "running"},
            ) as start:
                coordinator.start("ic", "full_history", changes)

        update.assert_called_once_with("ic", "full_history", {"capital": 10000})
        self.assertEqual(start.call_args.args[6], {"models": ["tick"], "lot": 0.02})
        self.assertTrue(start.call_args.args[7])
        self.assertEqual(start.call_args.args[8], "aggressive")


class ArchiveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.project = Path(self.temp.name)
        (self.project / "outputs").mkdir()
        (self.project / "outputs" / "tres.set").write_text("StartLots=0.01", encoding="utf-8")
        self.source = FakeSource({
            62: {"id": 62, "members": [
                _member("IC:3", "tres.set"), _member("IC:4", "falta.set"),
            ]},
        }, self.project)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _check_folder(self) -> Path:
        work = self.project / "runtime" / "nodo" / "manual_checks" / "check_20261021_120000_000001"
        (work / "reports" / "ohlc").mkdir(parents=True)
        (work / "reports" / "tick").mkdir(parents=True)
        (work / "check.json").write_text(json.dumps({"portfolio_id": 62}), encoding="utf-8")
        (work / "reports" / "ohlc" / "check_001_tres.htm").write_text("<html>", encoding="utf-8")
        (work / "reports" / "ohlc" / "check_001_tres-hst.png").write_bytes(b"png")
        (work / "reports" / "tick" / "check_001_tres.htm").write_text("<html>", encoding="utf-8")
        return work

    def test_only_the_new_sets_travel_in_their_own_zip(self) -> None:
        with patch.object(
            portfolio_manual_check, "_resolve_source_path",
            side_effect=lambda raw, project: project / "outputs" / Path(str(raw)).name,
        ):
            result = portfolio_manual_check.sets_archive(self.source, 62, "full_history")

        names = zipfile.ZipFile(io.BytesIO(result["content"])).namelist()
        self.assertEqual(names, ["NUEVAS_62/tres.set"])
        self.assertEqual(result["exported"], 1)
        self.assertEqual(result["missing"], ["falta.set"])

    def test_the_reports_zip_carries_the_chart_images_next_to_the_html(self) -> None:
        self._check_folder()

        result = portfolio_manual_check.reports_archive(
            self.project, "check_20261021_120000_000001",
        )

        names = zipfile.ZipFile(io.BytesIO(result["content"])).namelist()
        self.assertIn("COMPROBACION_check_20261021_120000_000001/ohlc/check_001_tres.htm", names)
        self.assertIn("COMPROBACION_check_20261021_120000_000001/ohlc/check_001_tres-hst.png", names)
        self.assertIn("COMPROBACION_check_20261021_120000_000001/tick/check_001_tres.htm", names)
        self.assertEqual(result["exported"], 3)

    def test_the_state_counts_documents_and_reads_the_request(self) -> None:
        self._check_folder()

        state = portfolio_manual_check.check_state(
            self.project, "check_20261021_120000_000001",
        )

        self.assertEqual(state["documents"], 2)
        self.assertEqual(state["request"]["portfolio_id"], 62)
        self.assertEqual(len(state["reports"]["ohlc"]), 2)

    def test_the_latest_check_of_a_portfolio_comes_from_the_agent(self) -> None:
        # El botón de exportar informes no puede fiarse del navegador: la
        # comprobación pudo lanzarse desde otro dispositivo.
        self._check_folder()
        older = (self.project / "runtime" / "nodo"
                 / portfolio_manual_check.CHECKS_DIRNAME / "check_20261001_120000_000001")
        (older / "reports" / "ohlc").mkdir(parents=True)
        (older / "check.json").write_text(
            json.dumps({"portfolio_id": 62, "scope": "full_history"}), encoding="utf-8",
        )

        latest = portfolio_manual_check.latest_check(self.project, 62, "full_history")

        self.assertEqual(latest["check_id"], "check_20261021_120000_000001")
        self.assertEqual(latest["documents"], 2)

    def test_another_portfolio_has_no_check_of_its_own(self) -> None:
        self._check_folder()

        self.assertEqual(portfolio_manual_check.latest_check(self.project, 48, "full_history"), {})

    def test_an_invented_check_identifier_cannot_reach_another_folder(self) -> None:
        for check_id in ("../../etc", "no_existe", ""):
            with self.subTest(check_id=check_id):
                with self.assertRaises(ValueError):
                    portfolio_manual_check.check_dir(self.project, check_id)

    def test_a_check_without_reports_says_so_instead_of_sending_an_empty_zip(self) -> None:
        work = self.project / "runtime" / "nodo" / "manual_checks" / "check_vacia"
        work.mkdir(parents=True)

        with self.assertRaises(ValueError):
            portfolio_manual_check.reports_archive(self.project, "check_vacia")


class NoticeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.notices: list[dict] = []
        self.server = SimpleNamespace(
            nodes=[{"id": "ic", "name": "ICTrading", "url": "http://ic"}],
            live_audit_stop=SimpleNamespace(is_set=lambda: False),
            live_audit_scheduler_path=Path(self.temp.name) / "live_audit_scheduler.json",
            live_audit_notifications=SimpleNamespace(
                add=lambda *args, **kwargs: self.notices.append({"args": args, **kwargs}),
            ),
        )
        self.job = {
            "job_type": "manual_check", "job_id": "manual_check_20261021", "status": "completed",
            "request": {
                "portfolio_id": 62, "scope": "full_history", "models": ["ohlc", "tick"],
                "strategies": [{"set_name": "tres.set"}],
            },
        }

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _tick(self) -> None:
        with patch.object(
            manual_check_watch.manager_http, "node_request",
            return_value=(200, {"job": self.job}),
        ):
            manual_check_watch.tick(self.server)

    def test_a_finished_check_is_announced_once(self) -> None:
        self._tick()
        self._tick()

        self.assertEqual(len(self.notices), 1)
        self.assertEqual(self.notices[0]["args"][1], "Comprobación manual terminada")
        self.assertIn("Portafolio #62", self.notices[0]["args"][2])
        self.assertIn("1 estrategia(s)", self.notices[0]["args"][2])
        self.assertEqual(self.notices[0]["link"], "/portfolios.html?node=ic")
        self.assertEqual(self.notices[0]["kind"], "manual_check")

    def test_a_running_check_is_not_announced(self) -> None:
        self.job["status"] = "running"

        self._tick()

        self.assertEqual(self.notices, [])

    def test_a_failure_is_announced_as_an_error_with_its_reason(self) -> None:
        self.job["status"] = "failed"
        self.job["error"] = "MT5 no generó el reporte"

        self._tick()

        self.assertEqual(self.notices[0]["args"][0], "error")
        self.assertIn("MT5 no generó el reporte", self.notices[0]["args"][2])

    def test_another_job_type_is_none_of_its_business(self) -> None:
        self.job["job_type"] = "generation"

        self._tick()

        self.assertEqual(self.notices, [])


class ServiceWiringTests(unittest.TestCase):
    """El servicio es quien lee y apunta los ajustes; aquí se comprueba eso."""

    def test_the_file_lives_with_the_rest_of_the_manager_state(self) -> None:
        owner = SimpleNamespace(settings_path=Path("/app/runtime/portfolios.json"))

        path = PortfolioCoordinator.manual_check_settings_path.fget(owner)

        self.assertEqual(path, Path("/app/runtime/manual_check_settings.json"))

    def test_starting_a_check_remembers_what_it_was_launched_with(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            # Un doble con la misma propiedad que el servicio: lo que se
            # prueba es el cableado, no la clase entera.
            class Owner:
                settings_path = Path(temp) / "portfolios.json"
                manual_check_settings_path = (
                    PortfolioCoordinator.manual_check_settings_path
                )

                @staticmethod
                def _persistence_source(_node_id, _scope):
                    return FakeSource({
                        62: {"id": 62, "members": [_member("IC:3", "tres.set")]},
                    })

            owner = Owner()

            PortfolioCoordinator.manual_check_request(
                owner, "ic", "full_history", 62,
                {"from_date": "2024.01.01", "to_date": "2024.12.31", "lot": 0.25,
                 "use_multiterminal": False, "models": ["tick"]},
            )
            preview = PortfolioCoordinator.manual_check_preview(owner, "ic", "full_history", 62)

        self.assertTrue(preview["remembered"])
        self.assertEqual(preview["from_date"], "2024.01.01")
        self.assertEqual(preview["lot"], 0.25)
        self.assertEqual(preview["models"], ["tick"])


class ServerSurfaceTests(unittest.TestCase):
    """Lo que el vigilante le pide al servidor tiene que existir de verdad.

    El 2026-10-21 la primera comprobación real terminó sin aviso: `tick` pedía
    `server.live_audit_settings_path`, que es una variable local del
    `__init__` del servidor y no un atributo suyo. El `AttributeError` moría
    en el `try` del bucle —una línea en stderr— y las pruebas pasaban porque
    el doble de prueba sí tenía ese atributo. Un doble no demuestra que el
    servidor lo tenga: lo demuestra el servidor.
    """

    @staticmethod
    def _server_attributes() -> set[str]:
        source = module_source("manager_server")
        tree = ast.parse(source)
        found: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
                if isinstance(node.value, ast.Name) and node.value.id == "self":
                    found.add(node.attr)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found.add(node.name)
        return found

    @staticmethod
    def _requested(module: str) -> set[str]:
        tree = ast.parse(module_source(module))
        return {
            node.attr for node in ast.walk(tree)
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name) and node.value.id == "server"
        }

    def test_the_watcher_only_asks_the_server_for_what_it_has(self) -> None:
        for module in ("manual_check_watch", "live_audit_activity"):
            with self.subTest(module=module):
                missing = sorted(self._requested(module) - self._server_attributes())
                self.assertFalse(
                    missing,
                    f"{module} le pide a ManagerServer atributos que no existen: {missing}",
                )


class HeaderActivityTests(unittest.TestCase):
    """La chapa de progreso de la cabecera también cuenta la comprobación."""

    def setUp(self) -> None:
        self.node = {"id": "ic", "name": "ICTrading", "url": "http://ic"}
        self.job = {
            "job_type": "manual_check", "status": "running",
            "current_stage": "manual_check_tick",
            "pipeline": [{"action": "manual_check_ohlc"}, {"action": "manual_check_tick"}],
            "completed_stages": ["run_None_attempt_None_manual_check_ohlc"],
            "request": {
                "portfolio_id": 62, "scope": "full_history",
                "models": ["ohlc", "tick"], "strategies": [{"set_name": "tres.set"}],
            },
        }

    def _row(self):
        with patch.object(
            manual_check_watch.manager_http, "node_request",
            return_value=(200, {"job": self.job}),
        ):
            return manual_check_watch.running_row(self.node)

    def test_the_row_counts_finished_runs_and_names_the_current_data_model(self) -> None:
        row = self._row()

        self.assertEqual(row["portfolio_id"], 62)
        self.assertEqual(row["stage_label"], "tick a tick")
        self.assertEqual((row["done"], row["total"]), (1, 2))
        self.assertEqual(row["percent"], 50)
        self.assertEqual(row["strategies"], 1)

    def test_a_finished_or_foreign_job_is_not_activity(self) -> None:
        for changes in ({"status": "completed"}, {"job_type": "generation"}):
            with self.subTest(changes=changes):
                self.job.update(changes)
                self.assertIsNone(self._row())

    def test_the_activity_preserves_the_portfolio_label(self) -> None:
        self.job["request"].update(portfolio_id=1, portfolio_label="Portafolio Prop")
        self.assertEqual(self._row()["portfolio_label"], "Portafolio Prop")

    def test_the_snapshot_turns_the_light_on_for_a_check_alone(self) -> None:
        server = SimpleNamespace(
            nodes=[self.node],
            live_audit_settings=SimpleNamespace(state=lambda _node_id: {}),
            live_audit_runs=SimpleNamespace(state=lambda: {}),
        )
        with patch.object(
            live_audit_activity.live_audit_watch, "node_live_audits",
            return_value=({}, "", ""),
        ), patch.object(
            manual_check_watch.manager_http, "node_request",
            return_value=(200, {"job": self.job}),
        ):
            state = live_audit_activity.snapshot(server)

        self.assertTrue(state["active"])
        self.assertEqual(state["running"], [])
        self.assertEqual(state["manual_checks"][0]["portfolio_id"], 62)
