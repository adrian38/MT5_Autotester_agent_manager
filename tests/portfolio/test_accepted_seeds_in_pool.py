"""«Usar seeds aceptadas en Final Tick 6M» en Crear, Mejorar y Arreglar.

El criterio es el de Experimenta Prop y tiene que seguir siéndolo: la prueba
de paridad compara los dos conjuntos sobre la misma memoria.
"""
from __future__ import annotations

import contextlib
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

try:
    from .exclusion_memory_fixture import broker_project
except ImportError:
    from tests.portfolio.exclusion_memory_fixture import broker_project

from mt5_manager.experiment.experiment_seed_sets import accepted_seed_rows  # noqa: E402
from mt5_manager.portfolio.portfolio_improvement_common import IMPROVEMENT_INHERITED_KEYS  # noqa: E402
from mt5_manager.portfolio.portfolio_settings import normalize_settings  # noqa: E402
from portfolio_manager.ubs_portfolio.selection import _RobustSetLoader  # noqa: E402

SEED_SCHEMA = """
create table seed_scores(id integer primary key, seed_path text, seed_mtime real, seed_size integer,
    symbol text, period text, family text, run_strategy text, report_path text, score real,
    accepted integer, metrics_json text, status text, active integer, last_seen text, evaluated_at text);
create table seed_final_tick(seed_id integer primary key, status text, accepted integer,
    ohlc_report_path text, real_tick_report_path text, seed_mtime real, seed_size integer);
create table seed_final_tick_6m(seed_id integer primary key, status text, accepted integer,
    ohlc_report_path text, real_tick_report_path text, real_tick_metrics_json text,
    from_date text, to_date text, seed_mtime real, seed_size integer);
"""

# id, nombre, aceptada, activa, sonda, 6M, 6M aceptada, mismo fichero en 6M
SEEDS = [
    (10, "ok.set", 1, 1, "accepted", "accepted", 1, True),
    (11, "sin_ohlc.set", 1, 1, "pending_ohlc_trades", "accepted", 1, True),
    (12, "rechazada_6m.set", 1, 1, "accepted", "rejected", 0, True),
    (13, "otro_fichero.set", 1, 1, "accepted", "accepted", 1, False),
    (14, "inactiva.set", 1, 0, "accepted", "accepted", 1, True),
    (15, "no_aceptada.set", 0, 1, "accepted", "accepted", 1, True),
    (16, "a.set", 1, 1, "accepted", "accepted", 1, True),
]


def with_seeds(memory: Path) -> None:
    with contextlib.closing(sqlite3.connect(memory)) as conn:
        conn.executescript(SEED_SCHEMA)
        for ident, name, accepted, active, probe, six, six_ok, same in SEEDS:
            conn.execute(
                "insert into seed_scores(id,seed_path,seed_mtime,seed_size,symbol,period,family,report_path,"
                "score,accepted,status,active) values(?,?,1,100,'EURUSD','H1','seed',?,1,?,?,?)",
                (ident, f"seeds/{name}", f"reports/seed_{ident}.htm", accepted,
                 "accepted" if accepted else "rejected", active),
            )
            conn.execute(
                "insert into seed_final_tick values(?,?,?,'o','t',1,100)",
                (ident, probe, int(probe == "accepted")),
            )
            conn.execute(
                "insert into seed_final_tick_6m values(?,?,?,?,?,'{\"symbol\": \"EURUSD\"}',"
                "'2026.01.01','2026.06.30',1,?)",
                (ident, six, six_ok, f"reports/ohlc6m_{ident}.htm", f"reports/tick6m_{ident}.htm",
                 100 if same else 999),
            )
        conn.commit()


def _names(rows: list[dict]) -> list[str]:
    return sorted(Path(str(row["set_path"]).replace("\\", "/")).name for row in rows)


class AcceptedSeedRowsTests(unittest.TestCase):
    def test_same_seeds_as_experimenta_prop(self) -> None:
        with broker_project() as (source, memory):
            with_seeds(memory)
            prop = {int(row["id"]) for row in accepted_seed_rows(source, require_final_tick_6m=True)}
            ours = {int(row["candidate_id"].rsplit(":", 1)[1]) for row in source.accepted_seed_candidate_rows()}
            self.assertEqual(prop, ours)
            self.assertEqual(ours, {10, 11, 16})

    def test_a_seed_row_carries_its_pass_and_its_6m(self) -> None:
        with broker_project() as (source, memory):
            with_seeds(memory)
            row = next(r for r in source.accepted_seed_candidate_rows() if r["set_path"].endswith("ok.set"))
            self.assertTrue(row["single_pass_report_path"].endswith("seed_10.htm"))
            self.assertTrue(row["final_tick_report_path"].endswith("tick6m_10.htm"))
            self.assertEqual(row["final_tick_to_date"], "2026.06.30")
            self.assertEqual(row["executable_symbol"], "EURUSD")
            self.assertFalse(row.get("is_report_path"))

    def test_the_candidate_wins_over_its_own_seed(self) -> None:
        # Como en Experimenta Prop: `a.set` ya es candidata, la seed homónima no entra.
        with broker_project() as (source, memory):
            with_seeds(memory)
            rows = source.candidate_rows(include_quarantined=False)
            warnings: list[str] = []
            pool = source.with_accepted_seeds(rows, warnings)
            self.assertEqual(_names(pool), ["a.set", "b.set", "ok.set", "sin_ohlc.set"])
            self.assertIn("2 seed(s)", warnings[0])

    def test_a_quarantined_seed_stays_out(self) -> None:
        with broker_project() as (source, memory):
            with_seeds(memory)
            path = next(r["set_path"] for r in source.accepted_seed_candidate_rows() if r["set_path"].endswith("ok.set"))
            with contextlib.closing(sqlite3.connect(memory)) as conn:
                conn.execute(
                    "create table if not exists portfolio_quarantine(id integer primary key, set_path text,"
                    " symbol text, timeframe text, quarantined_at text, reason_code text, source_portfolio_id integer)"
                )
                conn.execute("insert into portfolio_quarantine(set_path, quarantined_at) values(?, '2026-12-21')", (path,))
                conn.commit()
            self.assertEqual(_names(source.accepted_seed_candidate_rows()), ["a.set", "sin_ohlc.set"])

    def test_a_memory_without_seed_tables_adds_nothing(self) -> None:
        with broker_project() as (source, _memory):
            rows = source.candidate_rows(include_quarantined=False)
            self.assertEqual(source.with_accepted_seeds(rows), rows)


class SinglePassReloadTests(unittest.TestCase):
    def test_a_pair_that_is_one_file_is_split_like_a_single_pass(self) -> None:
        # Lo que guarda un miembro que entró como seed: el mismo informe en los
        # dos tramos. Leído como par contaría dos veces el histórico.
        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder) / "seed.htm"
            report.write_text("x", encoding="utf-8")
            other = Path(folder) / "oos.htm"
            other.write_text("x", encoding="utf-8")
            same = {"is_report_path": str(report), "oos_report_path": str(report)}
            pair = {"is_report_path": str(report), "oos_report_path": str(other)}
            self.assertTrue(_RobustSetLoader._candidate_report_paths(same)[2])
            self.assertFalse(_RobustSetLoader._candidate_report_paths(pair)[2])


class SettingAndScreensTests(unittest.TestCase):
    def test_the_setting_is_a_saved_and_inherited_boolean(self) -> None:
        self.assertIn("include_accepted_seeds", IMPROVEMENT_INHERITED_KEYS)
        base = {"capital": 1000, "valley_dd_pct": 10}
        self.assertIs(normalize_settings("full_history", {**base, "include_accepted_seeds": 1})["include_accepted_seeds"], True)
        self.assertIs(normalize_settings("full_history", base)["include_accepted_seeds"], False)

    def test_create_improve_and_repair_send_it(self) -> None:
        from tools.package_layout import static_source

        self.assertIn('name="include_accepted_seeds"', static_source("portfolios.html"))
        self.assertIn("'include_accepted_seeds'", static_source("portfolios.js"))
        repair = static_source("portfolio_repair.js")
        self.assertIn('name="include_accepted_seeds"', repair)
        self.assertIn("'include_accepted_seeds'", repair)
        improvement = static_source("portfolio_improvement.js")
        self.assertIn('name="include_accepted_seeds"', improvement)
        self.assertIn("include_accepted_seeds: fields.include_accepted_seeds.checked", improvement)


if __name__ == "__main__":
    unittest.main()
