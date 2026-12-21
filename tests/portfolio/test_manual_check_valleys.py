"""El valle de una comprobación manual frente al top 3 del histórico.

Petición del usuario (2026-12-21): en «Análisis manual», ver si el valle más
hondo del periodo nuevo supera alguno de los tres valles más hondos del
histórico de la estrategia. Vive aparte de `test_manual_check_analysis.py`
para que cada fichero pruebe una pregunta.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mt5_manager.live_audit import live_audit_degradation
from mt5_manager.manual_check import manual_check_valleys
from mt5_manager.manual_check.manual_check_analysis import analysis
from tools.package_layout import static_source


def _report(profits: list[float], volume: str, start_day: int = 1) -> str:
    """Un .htm de MT5 con una operación cerrada por beneficio, un día cada una."""
    headers = [
        "Time", "Deal", "Symbol", "Type", "Direction", "Volume", "Price",
        "Order", "Commission", "Swap", "Profit", "Balance", "Comment",
    ]
    rows = []
    for index, profit in enumerate(profits):
        day = f"2026.01.{start_day + index:02d}"
        rows.append([f"{day} 10:00:00", str(2 * index + 1), "XAUUSD", "buy", "in",
                     volume, "2000", str(2 * index + 1), "0", "0", "0", "1000", ""])
        rows.append([f"{day} 12:00:00", str(2 * index + 2), "XAUUSD", "sell", "out",
                     volume, "2010", str(2 * index + 2), "0", "0", f"{profit:.2f}", "1000", ""])
    cells = lambda values: "<tr>" + "".join(f"<td>{value}</td>" for value in values) + "</tr>"
    return (
        "<html><body><table>"
        "<tr><td>Expert:</td><td>EA</td></tr>"
        "<tr><td>Symbol:</td><td>XAUUSD</td></tr>"
        "<tr><td>Period:</td><td>H1 2026.01.01 - 2026.02.01</td></tr>"
        + cells(["Resultados"])
        + "<tr><td>Beneficio Neto:</td><td>0</td><td>Beneficio Bruto:</td><td>0</td></tr>"
        + cells(["Deals"]) + cells(headers)
        + "".join(cells(row) for row in rows)
        + "</table></body></html>"
    )


class CompareTests(unittest.TestCase):
    def test_it_says_which_historical_valleys_it_beats_and_where_it_would_rank(self) -> None:
        result = manual_check_valleys.compare(30.0, [20.0, 40.0, 25.0, 10.0])

        self.assertEqual(result["historical"], [40.0, 25.0, 20.0])
        self.assertEqual(result["exceeds"], [False, True, True])
        self.assertTrue(result["exceeds_any"])
        self.assertEqual(result["position"], 2)

    def test_equalling_a_valley_does_not_beat_it(self) -> None:
        result = manual_check_valleys.compare(20.0, [40.0, 25.0, 20.0])

        self.assertFalse(result["exceeds_any"])
        self.assertEqual(result["position"], 4)

    def test_a_history_with_fewer_than_three_valleys_compares_with_what_there_is(self) -> None:
        result = manual_check_valleys.compare(50.0, [12.0])

        self.assertEqual(result["exceeds"], [True])
        self.assertEqual(result["position"], 1)


class HistoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.project = Path(self.temp.name)
        self.check_id = "check_20261221_120000_000001"
        work = self.project / "runtime" / "nodo" / "manual_checks" / self.check_id
        for model in ("ohlc", "tick"):
            (work / "reports" / model).mkdir(parents=True)
        (work / "check.json").write_text(json.dumps({
            "portfolio_id": 105, "scope": "full_history", "lot": 0.01,
            "from_date": "2026.01.01", "to_date": "2026.02.01", "models": ["ohlc", "tick"],
            "strategies": [{
                "set_name": "tres.set", "symbol": "XAUUSD", "timeframe": "H1",
                "candidate_id": "AXI:3", "report_stem": "check_001_tres",
            }],
        }), encoding="utf-8")
        # El tester operó 1,00 aunque se pidiera 0,01: el mínimo del símbolo.
        (work / "reports" / "ohlc" / "check_001_tres.htm").write_text(
            _report([10, -30, -5, 50], "1.00"), encoding="utf-8")
        (work / "reports" / "tick" / "check_001_tres.htm").write_text(
            _report([10, -12, 20], "1.00"), encoding="utf-8")
        history = self.project / "reports" / "history"
        history.mkdir(parents=True)
        # Valles del histórico a 0,01: 0,40, 0,25 y 0,20 → a 1,00: 40, 25 y 20.
        (history / "base.htm").write_text(
            _report([1, -0.40, 0.50, -0.25, 0.30], "0.01"), encoding="utf-8")
        (history / "oos.htm").write_text(
            _report([0.10, -0.20, 0.30, -0.05], "0.01", start_day=10), encoding="utf-8")
        self.member = {
            "candidate_id": "AXI:3", "set_name": "tres.set",
            "is_report_path": str(history / "base.htm"),
            "oos_report_path": str(history / "oos.htm"),
        }

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _source(self, members=None, missing: bool = False):
        def detail(portfolio_id, scope):
            if missing:
                raise ValueError(f"No existe el portafolio #{portfolio_id} en este ambito")
            return {"portfolio": {"members": members if members is not None else [self.member]}}
        return SimpleNamespace(project=self.project, saved_portfolio_detail=detail)

    def test_the_period_valley_is_the_one_the_report_shows(self) -> None:
        ohlc = analysis(self.project, self.check_id)["strategies"][0]["models"]["ohlc"]

        self.assertEqual(ohlc["valley"]["depth"], 35.0)
        self.assertEqual(ohlc["volume"], 1.0)

    def test_the_history_is_taken_to_the_volume_the_check_really_traded(self) -> None:
        result = manual_check_valleys.attach_history(
            analysis(self.project, self.check_id), self._source(),
        )
        strategy = result["strategies"][0]

        self.assertTrue(strategy["history_valleys"]["available"])
        self.assertEqual(strategy["history_valleys"]["depths"], [40.0, 25.0, 20.0])
        self.assertEqual(strategy["history_valleys"]["reports"], ["base.htm", "oos.htm"])
        ohlc = strategy["models"]["ohlc"]["valley"]
        self.assertEqual(ohlc["exceeds"], [False, True, True])
        self.assertEqual(ohlc["position"], 2)
        tick = strategy["models"]["tick"]["valley"]
        self.assertEqual(tick["depth"], 12.0)
        self.assertFalse(tick["exceeds_any"])

    def test_a_deleted_portfolio_still_finds_the_history_of_its_candidate(self) -> None:
        # El #113 de AXI se borró y su comprobación sigue en disco.
        history = SimpleNamespace(report_path=self.member["oos_report_path"])
        with patch.object(
            live_audit_degradation, "read_histories", return_value={"AXI:3": history},
        ) as read:
            result = manual_check_valleys.attach_history(
                analysis(self.project, self.check_id), self._source(missing=True),
            )

        read.assert_called_once()
        self.assertEqual(read.call_args.args[1], ["AXI:3"])
        self.assertEqual(result["strategies"][0]["history_valleys"]["reports"], ["oos.htm"])
        self.assertTrue(result["strategies"][0]["history_valleys"]["available"])

    def test_a_strategy_without_history_says_so_instead_of_comparing_with_zero(self) -> None:
        with patch.object(live_audit_degradation, "read_histories", return_value={}):
            result = manual_check_valleys.attach_history(
                analysis(self.project, self.check_id), self._source(members=[]),
            )
        strategy = result["strategies"][0]

        self.assertFalse(strategy["history_valleys"]["available"])
        self.assertTrue(strategy["history_valleys"]["reason"])
        self.assertNotIn("exceeds", strategy["models"]["ohlc"]["valley"])


class CoordinatorTests(unittest.TestCase):
    def test_the_analysis_route_adds_the_history_when_there_is_a_portfolio(self) -> None:
        from mt5_manager.portfolio import portfolio_coordinator_manual_check as module
        from mt5_manager.portfolio.portfolio_coordinator_manual_check import (
            PortfolioCoordinatorManualCheckMixin, manual_check_analysis,
        )

        class Coordinator(PortfolioCoordinatorManualCheckMixin):
            def _node(self, node_id):
                return {"id": node_id}

            def _persistence_source(self, node_id, scope):
                return ("source", node_id, scope)

        base = {"portfolio_id": 105, "scope": "full_history", "strategies": []}
        with patch.object(manual_check_analysis, "analysis", return_value=dict(base)), \
                patch.object(module, "PortfolioSource", return_value=SimpleNamespace(project=".")), \
                patch.object(manual_check_valleys, "attach_history") as attach:
            Coordinator().manual_check_analysis("axi", "check_x")

        attach.assert_called_once()
        self.assertEqual(attach.call_args.args[1], ("source", "axi", "full_history"))


class ScreenTests(unittest.TestCase):
    def test_the_screen_shows_the_period_valley_against_the_top_three(self) -> None:
        page = static_source("manual_check_analysis.html")
        script = static_source("manual_check_analysis.js")

        self.assertIn('id="strategy-valleys"', page)
        self.assertIn("top 3 histórico", page)
        self.assertIn("renderValleys(strategy)", script)
        self.assertIn("history_valleys", script)
        self.assertIn("valley.exceeds", script)


if __name__ == "__main__":
    unittest.main()
