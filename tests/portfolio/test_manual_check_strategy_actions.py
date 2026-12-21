"""Exportar y excluir una estrategia desde «Análisis manual».

Petición del usuario (2026-12-21): en el desglose de la comprobación, por
estrategia, un botón para excluirla y otro para exportar su set con los
informes OHLC M1 y tick a tick.
"""
from __future__ import annotations

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

from mt5_manager.manager import manager_portfolio_routes
from mt5_manager.portfolio import portfolio_manual_check
from mt5_manager.portfolio.portfolio_coordinator_manual_check import (
    PortfolioCoordinatorManualCheckMixin,
)
from tools.package_layout import static_source


CHECK_ID = "check_20261221_165544_082400"
STEM = "check_001_USDJPY_H1"


class StrategyArchiveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.project = Path(self.temp.name)
        work = self.project / "runtime" / "axi" / "manual_checks" / CHECK_ID
        (work / "sets").mkdir(parents=True)
        (work / "sets" / f"{STEM}.set").write_text(
            "StartLots=0.01\nUseEveryTick=true\n", encoding="utf-8",
        )
        for model in ("ohlc", "tick"):
            reports = work / "reports" / model
            reports.mkdir(parents=True)
            for suffix in (".htm", ".png", "-hst.png", ".mt5log.txt", ".set"):
                (reports / f"{STEM}{suffix}").write_text(model, encoding="utf-8")
            # Otra estrategia de la misma comprobación: no viaja.
            (reports / "check_002_TESLA_D1.htm").write_text("otra", encoding="utf-8")
        (work / "check.json").write_text(json.dumps({"strategies": [{
            "set_path": "/data/axi/outputs/USDJPY_H1_Advanced_Scalper_v009.set",
            "runtime_set": f"{STEM}.set", "report_stem": STEM,
        }]}), encoding="utf-8")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _names(self) -> list[str]:
        result = portfolio_manual_check.strategy_archive(self.project, CHECK_ID, STEM)
        return sorted(zipfile.ZipFile(io.BytesIO(result["content"])).namelist())

    def test_the_set_mt5_ran_travels_with_its_original_name_and_both_reports(self) -> None:
        folder = "USDJPY_H1_Advanced_Scalper_v009"
        self.assertEqual(self._names(), sorted([
            f"{folder}/USDJPY_H1_Advanced_Scalper_v009.set",
            *(f"{folder}/{model}/{STEM}{suffix}"
              for model in ("ohlc", "tick") for suffix in (".htm", ".png", "-hst.png")),
            *(f"{folder}/{model}/journals/{STEM}.mt5log.txt" for model in ("ohlc", "tick")),
        ]))

    def test_the_exported_set_is_the_one_with_every_tick_marked(self) -> None:
        result = portfolio_manual_check.strategy_archive(self.project, CHECK_ID, STEM)
        archive = zipfile.ZipFile(io.BytesIO(result["content"]))
        text = archive.read(
            "USDJPY_H1_Advanced_Scalper_v009/USDJPY_H1_Advanced_Scalper_v009.set"
        ).decode("utf-8")
        self.assertIn("UseEveryTick=true", text)
        self.assertEqual(result["missing"], [])

    def test_a_strategy_outside_the_check_is_refused(self) -> None:
        for stem in ("check_002_TESLA_D1", "", "../check_001_USDJPY_H1"):
            with self.subTest(stem=stem), self.assertRaises(ValueError):
                portfolio_manual_check.strategy_archive(self.project, CHECK_ID, stem)

    def test_an_invented_check_cannot_reach_another_folder(self) -> None:
        with self.assertRaises(ValueError):
            portfolio_manual_check.strategy_archive(self.project, "../../etc", STEM)


class RouteTests(unittest.TestCase):
    def test_the_download_names_the_check_and_the_report_of_the_strategy(self) -> None:
        calls = []
        portfolios = SimpleNamespace(manual_check_strategy_archive=lambda *args: calls.append(args) or {})
        handler = SimpleNamespace(server=SimpleNamespace(portfolios=portfolios))
        handler._send_download = lambda value: calls.append(("sent", value))

        handled = manager_portfolio_routes.manual_check_action(
            handler, "manual-check-strategy-download", {}, "axi", "full_history",
            {"check_id": CHECK_ID, "report_stem": STEM},
        )

        self.assertTrue(handled)
        self.assertEqual(calls[0], ("axi", CHECK_ID, STEM))


class ExclusionMarkTests(unittest.TestCase):
    attach = staticmethod(PortfolioCoordinatorManualCheckMixin._attach_manual_check_exclusions)

    def test_each_strategy_says_whether_the_broker_already_excluded_it(self) -> None:
        def mark(rows):
            return [
                {**row, "excluded": row["set_path"].endswith("dos.set"), "reason_code": "degradation",
                 "reason_label": "Degradación", "excluded_since": "2026-12-21", "quarantine_key": "AXI|7"}
                for row in rows
            ]
        result = {"strategies": [{"set_path": "/data/uno.set"}, {"identity": "/data/dos.set"}]}

        self.attach(result, SimpleNamespace(_mark_excluded_members=mark))

        self.assertFalse(result["strategies"][0]["exclusion"]["excluded"])
        self.assertTrue(result["strategies"][1]["exclusion"]["excluded"])
        self.assertEqual(result["strategies"][1]["exclusion"]["quarantine_key"], "AXI|7")

    def test_an_unreadable_quarantine_does_not_break_the_analysis(self) -> None:
        def broken(_rows):
            raise OSError("memoria no montada")
        result = {"strategies": [{"set_path": "/data/uno.set"}]}

        self.attach(result, SimpleNamespace(_mark_excluded_members=broken))

        self.assertNotIn("exclusion", result["strategies"][0])


class ScreenTests(unittest.TestCase):
    def test_each_strategy_offers_export_and_exclusion(self) -> None:
        page = static_source("manual_check_analysis.html")
        script = static_source("manual_check_analysis.js")

        # El mismo diálogo de motivo, familiares y compartidas que el detalle.
        self.assertLess(page.index("/exclusion_reason.js"), page.index("/manual_check_analysis.js"))
        self.assertIn("planExclusion(", script)
        self.assertIn("runExclusion(", script)
        self.assertIn("reinstateMember(", script)
        self.assertIn("manual-check-strategy-download", script)
        self.assertIn('data-strategy-action="export"', script)
        self.assertIn('data-strategy-action="exclude"', script)

    def test_an_excluded_strategy_goes_red_as_everywhere_else(self) -> None:
        script = static_source("manual_check_analysis.js")
        style = static_source("manual_check_analysis.css")

        self.assertIn("heading.classList.toggle('excluded'", script)
        self.assertIn("strategy.exclusion?.excluded ? 'excluded'", script)
        # Los colores de `.member-excluded`, el rojo de las tablas de portafolio.
        self.assertIn("#strategy-list button.excluded { background: #2a151a; }", style)
        self.assertIn(".audit-analysis-strategy-heading.excluded { background: #2a151a; }", style)


if __name__ == "__main__":
    unittest.main()
