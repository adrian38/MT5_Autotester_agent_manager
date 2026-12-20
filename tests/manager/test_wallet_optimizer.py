"""Motor de Mejorar: redistribuir lotes sin pasar del valle máximo."""
import random
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mt5_manager.live_account import live_account_wallet_history as history
from mt5_manager.live_account import live_account_wallet_optimize_job as job_module
from mt5_manager.live_account import live_account_wallet_proposals as proposals
from mt5_manager.live_account.live_account_wallet_optimizer import (
    LOT_STEP, Limits, OptimizationCancelled, Search, Strategy, columns, valley,
)
from mt5_manager.portfolio.portfolio_curve_math import drawdown

START = datetime(2024, 1, 1)


def series(seed, count=120, drift=1.0, spread=10.0):
    generator = random.Random(seed)
    return tuple(
        (START + timedelta(hours=generator.randrange(0, 24 * 400)), generator.gauss(drift, spread))
        for _ in range(count)
    )


def strategies(locked=()):
    return [
        Strategy("a", "Buena", 0.05, "a" in locked, series(1, drift=3.0)),
        Strategy("b", "Floja", 0.05, "b" in locked, series(2, drift=0.2)),
        Strategy("c", "Perdedora", 0.03, "c" in locked, series(3, drift=-1.5)),
        Strategy("d", "Media", 0.02, "d" in locked, series(4, drift=1.5, spread=4.0)),
    ]


def official(items, lots):
    """El valle como lo mide Mejorar: todos los cierres escalados, por cierre y estable."""
    trades = sorted(
        ((closed_at, profit * lot) for item, lot in zip(items, lots) for closed_at, profit in item.trades),
        key=lambda trade: trade[0],
    )
    return drawdown(trades)


class EngineTests(unittest.TestCase):
    def test_merged_runs_measure_exactly_the_same_valley(self):
        items = strategies()
        grid = columns(items)
        generator = random.Random(7)
        for _ in range(20):
            lots = [generator.choice([0.0, 0.01, 0.07, 0.3]) for _ in items]
            curve = [sum(lot * column[index] for lot, column in zip(lots, grid)) for index in range(len(grid[0]))]
            self.assertAlmostEqual(valley(curve), official(items, lots), places=6)
        self.assertLess(len(grid[0]), sum(len(item.trades) for item in items) + 1)

    def test_improves_net_within_the_valley_and_the_grid(self):
        items = strategies(locked=("d",))
        start = Search(items, Limits(10_000.0))
        limit = start.drawdown * 1.5
        result = Search(items, Limits(limit, max_multiple=3.0)).run()
        self.assertTrue(result.feasible)
        self.assertLessEqual(result.drawdown, limit + 1e-6)
        self.assertGreater(result.net, start.net)
        self.assertEqual(result.lots["d"], 0.02)
        for item in items:
            lot = result.lots[item.key]
            self.assertAlmostEqual(lot / LOT_STEP, round(lot / LOT_STEP), places=6)
            self.assertLessEqual(lot, item.lot * 3 + 1e-9)
            self.assertGreaterEqual(lot, LOT_STEP - 1e-9)
        self.assertLessEqual(result.lots["c"], 0.03)
        self.assertAlmostEqual(result.drawdown, official(items, [result.lots[i.key] for i in items]), places=6)

    def test_allow_zero_drops_the_losing_strategy(self):
        items = strategies()
        limit = Search(items, Limits(10_000.0)).drawdown
        result = Search(items, Limits(limit, allow_zero=True)).run()
        self.assertEqual(result.lots["c"], 0.0)

    def test_repairs_a_start_above_the_limit(self):
        items = strategies()
        start = Search(items, Limits(10_000.0))
        limit = start.drawdown * 0.5
        lines = []
        result = Search(items, Limits(limit), log=lines.append).run()
        self.assertTrue(result.feasible)
        self.assertLessEqual(result.drawdown, limit + 1e-6)
        self.assertTrue(any("recortando" in line for line in lines))

    def test_locked_portfolios_can_make_it_infeasible(self):
        items = strategies(locked=("a", "b", "c"))
        result = Search(items, Limits(0.01)).run()
        self.assertFalse(result.feasible)
        self.assertEqual(result.phase, "Sin reparto posible")

    def test_cancel_stops_the_search(self):
        with self.assertRaises(OptimizationCancelled):
            Search(strategies(), Limits(10_000.0), cancelled=lambda: True).run()


def lots_payload():
    def row(name, lot, factor=1.0):
        return {"candidate_id": name, "name": name, "lot": lot, "history_key": f"{name}|{name}.set",
                "lot_factor": factor, "symbol": "EURUSD"}
    return {"currency": "EUR", "balance": 5000.0, "account": "1@srv", "portfolios": [
        {"key": "robo/full_history/1", "name": "Uno", "portfolio_id": 1,
         "strategies": [row("a", 0.05), row("b", 0.05), row("Sin lote", None)]},
        {"key": "ic/full_history/2", "name": "Dos", "portfolio_id": 2,
         "strategies": [row("c", 0.03), row("d", 0.10, factor=5.0)]},
    ]}


def measured_payload():
    items = {item.key: item for item in strategies()}
    as_001 = lambda key: [(closed_at, profit / 100) for closed_at, profit in items[key].trades]  # noqa: E731
    return {
        "robo/full_history/1": {"a|a.set": {"trades": as_001("a")}, "b|b.set": {"trades": as_001("b")}},
        "ic/full_history/2": {"c|c.set": {"trades": as_001("c")}, "d|d.set": {"trades": as_001("d")}},
    }


WALLET = {"id": "w1", "account": "1@srv", "portfolios": [
    {"node_id": "robo", "scope": "full_history", "portfolio_id": 1, "name": "Uno"},
    {"node_id": "ic", "scope": "full_history", "portfolio_id": 2, "name": "Dos"},
]}


class HistoryOverrideTests(unittest.TestCase):
    def test_with_lots_replaces_and_drops(self):
        lots = history.with_lots(lots_payload(), {"robo/full_history/1|a": 0.2, "ic/full_history/2|c": 0.0})
        result = history.combine(lots, measured_payload())
        self.assertEqual(lots["portfolios"][0]["strategies"][0]["lot"], 0.2)
        self.assertIn(("c · Dos", "dropped"), [(row["name"], row["reason"]) for row in result["omitted"]])
        self.assertEqual(lots_payload()["portfolios"][0]["strategies"][0]["lot"], 0.05)

    def test_monthly_average_counts_empty_months(self):
        trades = [(datetime(2025, 1, 10), 30.0), (datetime(2025, 3, 5), 60.0)]
        self.assertEqual(history.monthly_average(trades), 30.0)
        self.assertEqual(history.monthly_average([]), 0.0)

    def test_candidates_scale_to_one_account_lot(self):
        items, info = job_module.candidates(lots_payload(), measured_payload(), ["ic/full_history/2"])
        by_key = {item.key: item for item in items}
        self.assertEqual(set(by_key), {"robo/full_history/1|a", "robo/full_history/1|b",
                                       "ic/full_history/2|c", "ic/full_history/2|d"})
        self.assertTrue(by_key["ic/full_history/2|d"].locked)
        source = strategies()[3].trades[0][1]
        # A 0,01 vale profit/100; por lote de la cuenta ×100, y la plata de IC / 5.
        self.assertAlmostEqual(by_key["ic/full_history/2|d"].trades[0][1], source / 5)
        self.assertEqual(info["ic/full_history/2|d"]["portfolio"], "Dos")


class JobTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.server = SimpleNamespace(live_accounts=SimpleNamespace(directory=Path(folder.name), lock=threading.RLock()))
        for target, value in (("wallet_strategy_lots", lots_payload), ("measured_trades", measured_payload)):
            module = job_module.wallet_lots if target == "wallet_strategy_lots" else job_module.history
            patcher = patch.object(module, target, side_effect=lambda *args, value=value: value())
            patcher.start()
            self.addCleanup(patcher.stop)

    def wait(self, engine):
        for _ in range(400):
            state = engine.state(WALLET)
            if state["job"] and state["job"]["status"] != "running":
                return state
            time.sleep(0.05)
        self.fail("la mejora no terminó")

    def test_normalize_rejects_everything_locked_and_bad_limits(self):
        with self.assertRaises(ValueError):
            job_module.normalize({"locked": ["robo/full_history/1", "ic/full_history/2"],
                                  "max_valley_pct": 10, "max_multiple": 3}, WALLET)
        with self.assertRaises(ValueError):
            job_module.normalize({"max_valley_pct": 0, "max_multiple": 3}, WALLET)
        value = job_module.normalize({"locked": ["otro", "ic/full_history/2"], "max_valley_pct": "12.5",
                                      "max_multiple": 2}, WALLET)
        self.assertEqual(value["locked"], ["ic/full_history/2"])

    def test_every_engine_finishes_and_v2_v3_report_their_bound(self):
        engine = job_module.WalletOptimizer(self.server)
        nets = {}
        for key in ("v1", "v2", "v3"):
            engine.start(WALLET, {"engine": key, "max_valley_pct": 20, "max_multiple": 3, "max_combinations": 50})
            job = self.wait(engine)["job"]
            self.assertEqual(job["status"], "completed", job["error"])
            self.assertTrue(any(line.endswith("Motor: " + job_module.ENGINES[key]["label"]) for line in job["log"]))
            nets[key] = job["best"]["net"]
        self.assertIsNotNone(job["best"]["bound"])
        self.assertGreaterEqual(nets["v2"], nets["v1"] - 0.01)
        self.assertGreaterEqual(nets["v3"], nets["v2"] - 0.01)
        self.assertEqual([row["key"] for row in engine.state(WALLET)["engines"]], ["v3", "v2", "v1"])

    def test_runs_saves_and_reopens_the_improved_wallet(self):
        engine = job_module.WalletOptimizer(self.server)
        engine.start(WALLET, {"locked": ["ic/full_history/2"], "max_valley_pct": 20, "max_multiple": 3})
        state = self.wait(engine)
        job = state["job"]
        self.assertEqual(job["status"], "completed", job["error"])
        self.assertEqual(job["progress"], 1.0)
        self.assertTrue(any("Cartera actual" in line for line in job["log"]))
        self.assertLessEqual(job["best"]["drawdown"], 5000 * 0.20 + 1e-6)
        result = engine.result(WALLET)
        self.assertEqual(result["net"], job["best"]["net"])
        self.assertIn("monthly_average", result)
        locked = [row for row in result["changes"] if row["locked"]]
        self.assertTrue(locked and all(row["delta"] == 0 for row in locked))
        saved = engine.save(WALLET, "  Mejor  reparto ")
        self.assertEqual(saved["name"], "Mejor reparto")
        with self.assertRaises(ValueError):
            engine.save(WALLET, "mejor reparto")
        reopened = engine.saved_view(WALLET, saved["id"])
        self.assertEqual(reopened["net"], result["net"])
        self.assertEqual(reopened["missing"], 0)
        self.assertEqual(engine.state(WALLET)["settings"]["max_valley_pct"], 20)
        proposals.delete(self.server, "w1", saved["id"])
        self.assertEqual(engine.state(WALLET)["proposals"], [])


class RouteTests(unittest.TestCase):
    def setUp(self):
        import json
        import urllib.request

        from mt5_manager.common import save_json
        from mt5_manager.manager.manager import ManagerServer
        from mt5_manager.manager.manager_account_routes import WALLET_DEFINITIONS_FILE

        root = self.enterContext(tempfile.TemporaryDirectory())
        self.manager = ManagerServer(("127.0.0.1", 0), {
            "nodes": [{"id": "robo", "url": "http://127.0.0.1:1", "token": "x"}],
            "preferences_file": str(Path(root) / "launch_preferences.json"),
            "live_audit_settings_file": str(Path(root) / "live_audit_settings.json"),
            "portfolio_settings_file": str(Path(root) / "portfolio_settings.json"),
        })
        save_json(self.manager.live_accounts.directory / WALLET_DEFINITIONS_FILE, {"w1": WALLET})
        self.enterContext(patch.object(job_module.wallet_lots, "wallet_strategy_lots", side_effect=lambda *a: lots_payload()))
        self.enterContext(patch.object(job_module.history, "measured_trades", side_effect=lambda *a: measured_payload()))
        self.addCleanup(self.manager.server_close)
        thread = threading.Thread(target=self.manager.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.manager.shutdown)
        base = f"http://127.0.0.1:{self.manager.server_address[1]}"

        def request(path, body=None):
            data = json.dumps(body).encode() if body is not None else None
            call = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(call, timeout=5) as response:
                return json.load(response) if response.headers.get_content_type() == "application/json" else response.read()
        self.request = request

    def test_start_follow_save_and_reopen(self):
        import urllib.error

        state = self.request("/api/carteras/optimizar?wallet=w1")
        self.assertIsNone(state["job"])
        self.assertEqual([row["key"] for row in state["portfolios"]], ["robo/full_history/1", "ic/full_history/2"])
        with self.assertRaises(urllib.error.HTTPError) as missing:
            self.request("/api/carteras/optimizar/resultado?wallet=w1")
        self.assertEqual(missing.exception.code, 404)
        missing.exception.close()
        self.request("/api/carteras/optimizar/iniciar", {"wallet": "w1", "max_valley_pct": 25, "max_multiple": 2})
        for _ in range(400):
            state = self.request("/api/carteras/optimizar?wallet=w1")
            if state["job"]["status"] != "running":
                break
            time.sleep(0.05)
        self.assertEqual(state["job"]["status"], "completed", state["job"]["error"])
        result = self.request("/api/carteras/optimizar/resultado?wallet=w1")
        self.assertEqual(result["current"]["net"], state["job"]["baseline"]["net"])
        saved = self.request("/api/carteras/optimizar/guardar", {"wallet": "w1", "name": "Uno"})["saved"]
        view = self.request(f"/api/carteras/optimizar/propuesta?wallet=w1&id={saved['id']}")
        self.assertEqual(view["net"], result["net"])
        state = self.request("/api/carteras/optimizar/borrar", {"wallet": "w1", "id": saved["id"]})
        self.assertEqual(state["proposals"], [])
        self.assertTrue(self.request("/carteras_optimize.js").startswith(b"// El motor de Mejorar"))


class LinearEngineTests(unittest.TestCase):
    def test_simplex_solves_a_known_program_and_detects_infeasible_cuts(self):
        from mt5_manager.live_account.live_account_wallet_optimizer_lp import Infeasible, Simplex

        # máx. 3x + 2y; x + y ≤ 4; x + 3y ≤ 6; 0 ≤ x ≤ 3; 0 ≤ y ≤ 10 → x = 3, y = 1, valor 11.
        simplex = Simplex([3.0, 2.0], [3.0, 10.0])
        simplex.add([1.0, 1.0], 4.0)
        simplex.add([1.0, 3.0], 6.0)
        x, y = simplex.solution()
        self.assertAlmostEqual(x, 3.0)
        self.assertAlmostEqual(y, 1.0)
        self.assertAlmostEqual(simplex.value, 11.0)
        trial = simplex.clone()
        with self.assertRaises(Infeasible):
            trial.add([-1.0, 0.0], -3.5)  # x ≥ 3,5 con x ≤ 3
        self.assertAlmostEqual(simplex.solution()[0], 3.0)

    def test_deepest_valleys_are_ordered_and_the_first_is_the_drawdown(self):
        from mt5_manager.live_account.live_account_wallet_optimizer_lp import deepest_valleys

        curve = [0.0, 5.0, 1.0, 6.0, 4.0, 9.0, 2.0, 3.0]
        self.assertEqual(deepest_valleys(curve, 0.5, 5), [(7.0, 5, 6), (4.0, 1, 2), (2.0, 3, 4)])
        self.assertEqual(deepest_valleys(curve, 0.5, 5)[0][0], valley(curve))
        self.assertEqual(deepest_valleys(curve, 7.0, 5), [])

    def test_matches_the_brute_force_optimum_on_a_small_grid(self):
        from itertools import product

        from mt5_manager.live_account.live_account_wallet_optimizer_lp import LinearSearch

        items = strategies(locked=("d",))
        limit = Search(items, Limits(10_000.0)).drawdown * 1.2
        engine = LinearSearch(items, Limits(limit, max_multiple=3.0))
        result = engine.run()
        grids = [
            [round(LOT_STEP * units, 2) for units in range(1, round(item.lot * 3 / LOT_STEP) + 1)] if not item.locked else [item.lot]
            for item in items
        ]
        best = max(
            (official_net(items, lots), lots) for lots in product(*grids) if official(items, lots) <= limit
        )
        self.assertTrue(result.feasible)
        self.assertLessEqual(result.drawdown, limit + 1e-6)
        self.assertGreaterEqual(result.bound + 1e-6, best[0])
        self.assertGreaterEqual(result.net, best[0] * 0.995)
        self.assertEqual(result.lots["d"], 0.02)

    def test_beats_or_ties_the_local_search_and_respects_the_grid(self):
        from mt5_manager.live_account.live_account_wallet_optimizer_lp import LinearSearch

        items = strategies()
        for factor in (0.6, 1.0, 1.5):
            limit = Search(items, Limits(10_000.0)).drawdown * factor
            v1 = Search(items, Limits(limit)).run()
            v2 = LinearSearch(items, Limits(limit)).run()
            self.assertGreaterEqual(v2.net, v1.net - 1e-6)
            self.assertLessEqual(v2.drawdown, limit + 1e-6)
            for item in items:
                self.assertAlmostEqual(v2.lots[item.key] / LOT_STEP, round(v2.lots[item.key] / LOT_STEP), places=6)

    def test_reports_no_solution_and_honours_cancel(self):
        from mt5_manager.live_account.live_account_wallet_optimizer_lp import LinearSearch

        result = LinearSearch(strategies(locked=("a", "b", "c")), Limits(0.01)).run()
        self.assertFalse(result.feasible)
        self.assertIsNone(result.bound)
        with self.assertRaises(OptimizationCancelled):
            LinearSearch(strategies(), Limits(10_000.0), cancelled=lambda: True).run()

    def test_job_runs_each_engine_and_rejects_an_unknown_one(self):
        with self.assertRaises(ValueError):
            job_module.normalize({"engine": "v9", "max_valley_pct": 10, "max_multiple": 3}, WALLET)
        value = job_module.normalize({"max_valley_pct": 10, "max_multiple": 3}, WALLET)
        self.assertEqual((value["engine"], value["max_combinations"]), ("v3", 2000))
        with self.assertRaises(ValueError):
            job_module.normalize({"max_valley_pct": 10, "max_multiple": 3, "max_combinations": 5}, WALLET)


def official_net(items, lots):
    return sum(lot * sum(profit for _, profit in item.trades) for item, lot in zip(items, lots))


class CombinationEngineTests(unittest.TestCase):
    def setUp(self):
        from mt5_manager.live_account.live_account_wallet_optimizer_bnb import CombinationSearch

        self.engine = CombinationSearch

    def brute_force(self, items, limit, multiple):
        from itertools import product

        grids = [
            [round(LOT_STEP * units, 2) for units in range(1, round(item.lot * multiple / LOT_STEP) + 1)]
            if not item.locked else [item.lot]
            for item in items
        ]
        return max((official_net(items, lots) for lots in product(*grids) if official(items, lots) <= limit), default=None)

    def test_proves_the_brute_force_optimum_on_small_grids(self):
        for locked, factor in (((), 0.8), (("d",), 1.2), (("b",), 0.9), (("a",), 0.6)):
            items = strategies(locked=locked)
            limit = Search(items, Limits(10_000.0)).drawdown * factor
            lines = []
            result = self.engine(items, Limits(limit, max_multiple=3.0, max_combinations=5000), log=lines.append).run()
            best = self.brute_force(items, limit, 3.0)
            if best is None:
                self.assertFalse(result.feasible)
                continue
            self.assertLessEqual(result.drawdown, limit + 1e-6)
            self.assertAlmostEqual(result.net, best, delta=0.011)
            self.assertAlmostEqual(result.bound, result.net, delta=0.011)
            self.assertTrue(any("Óptimo demostrado" in line or "Óptimo con lotes" in line for line in lines))

    def test_a_tight_cap_stops_early_and_reports_the_gap(self):
        items = strategies()
        limit = Search(items, Limits(10_000.0)).drawdown * 0.8
        lines = []
        result = self.engine(items, Limits(limit, max_combinations=10), log=lines.append).run()
        self.assertTrue(result.feasible)
        self.assertGreaterEqual(result.bound + 1e-6, result.net)
        closing = [line for line in lines if line.startswith(("Tope alcanzado", "Combinaciones:")) and "ramas" in line]
        self.assertTrue(closing)

    def test_never_worse_than_v2_and_cancels(self):
        from mt5_manager.live_account.live_account_wallet_optimizer_lp import LinearSearch

        items = strategies()
        limit = Search(items, Limits(10_000.0)).drawdown
        v2 = LinearSearch(items, Limits(limit)).run()
        v3 = self.engine(items, Limits(limit, max_combinations=200)).run()
        self.assertGreaterEqual(v3.net, v2.net - 1e-6)
        with self.assertRaises(OptimizationCancelled):
            self.engine(items, Limits(limit), cancelled=lambda: True).run()
