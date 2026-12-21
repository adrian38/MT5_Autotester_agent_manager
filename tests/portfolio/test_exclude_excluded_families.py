"""«No usar excluidas ni sus familiares» en Crear, Mejorar y Arreglar.

La cuarentena ya saca del pool el fichero excluido. La casilla saca además a
sus hermanos —misma semilla y mismo símbolo— y a las copias de la misma
estrategia guardadas con otro fichero. Todo dentro del bróker del origen.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

try:
    from .exclusion_memory_fixture import broker_project
    from .test_exclusion_siblings import with_siblings
except ImportError:
    from tests.portfolio.exclusion_memory_fixture import broker_project
    from tests.portfolio.test_exclusion_siblings import with_siblings

from mt5_manager.portfolio import portfolio_source_families  # noqa: E402
from mt5_manager.portfolio.portfolio_improvement_common import IMPROVEMENT_INHERITED_KEYS  # noqa: E402
from mt5_manager.portfolio.portfolio_settings import normalize_settings  # noqa: E402


def _names(rows: list[dict]) -> list[str]:
    return sorted(Path(str(row["set_path"])).name for row in rows)


class ExcludedFamiliesTests(unittest.TestCase):
    def test_nothing_excluded_leaves_the_pool_untouched(self) -> None:
        with broker_project() as (source, memory):
            with_siblings(memory)
            rows = source.candidate_rows(include_quarantined=False)
            self.assertEqual(source.without_excluded_families(rows), rows)

    def test_an_exclusion_drags_its_siblings_of_the_same_symbol(self) -> None:
        with broker_project() as (source, memory):
            with_siblings(memory)
            source.exclude_strategy({"set_path": "sets/a_v2.set", "reason_code": "degradation"})
            rows = source.candidate_rows(include_quarantined=False)
            warnings: list[str] = []

            kept = source.without_excluded_families(rows, warnings)

            # a.set y a_v3.set son de la misma semilla y del mismo EURUSD. El
            # GBPUSD sale del mismo padre pero es otra estrategia; b.set es de
            # otra semilla.
            self.assertNotIn("a.set", _names(kept))
            self.assertNotIn("a_v3.set", _names(kept))
            self.assertIn("a_v4.set", _names(kept))
            self.assertIn("b.set", _names(kept))
            self.assertEqual(len(warnings), 1)
            self.assertIn("familiares", warnings[0])

    def test_a_copy_with_another_file_is_the_same_strategy(self) -> None:
        # Una cartera manual guarda su propia copia del `.set`: la cuarentena
        # no la ve. La huella sí, y la copia arrastra a sus hermanos.
        with broker_project() as (source, memory):
            with_siblings(memory)
            rows = source.candidate_rows(include_quarantined=False)
            a_set = next(row for row in rows if Path(row["set_path"]).name == "a.set")
            target = Path(portfolio_source_families.member_file(source, a_set["set_path"]))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("StartLots=0.01\nTakeProfit=120\nStopLoss=80\n", encoding="utf-8")
            signature = portfolio_source_families.strategy_signature(
                portfolio_source_families.member_file(source, a_set["set_path"]),
                a_set.get("target_symbol") or a_set.get("symbol"), a_set.get("period"),
            )
            self.assertTrue(signature, "el fixture debe traer un .set legible")
            with mock.patch.object(
                portfolio_source_families, "_quarantined_signatures",
                return_value={signature: {}},
            ):
                kept = source.without_excluded_families(rows)

            self.assertNotIn("a.set", _names(kept))
            self.assertNotIn("a_v3.set", _names(kept))
            self.assertIn("b.set", _names(kept))

    def test_the_setting_is_a_saved_and_inherited_boolean(self) -> None:
        self.assertIn("exclude_excluded_families", IMPROVEMENT_INHERITED_KEYS)
        values = normalize_settings("full_history", {
            "capital": 1000, "valley_dd_pct": 10, "exclude_excluded_families": "yes",
        })
        self.assertIs(values["exclude_excluded_families"], True)
        self.assertIs(
            normalize_settings("full_history", {"capital": 1000, "valley_dd_pct": 10})[
                "exclude_excluded_families"
            ],
            False,
        )


class ScreensOfferTheCheckboxTests(unittest.TestCase):
    def test_create_improve_and_repair_send_it(self) -> None:
        from tools.package_layout import static_source

        self.assertIn('name="exclude_excluded_families"', static_source("portfolios.html"))
        self.assertIn("'exclude_excluded_families'", static_source("portfolios.js"))
        repair = static_source("portfolio_repair.js")
        self.assertIn('name="exclude_excluded_families"', repair)
        self.assertIn("'exclude_excluded_families'", repair)
        improvement = static_source("portfolio_improvement.js")
        self.assertIn('name="exclude_excluded_families"', improvement)
        self.assertIn("exclude_excluded_families: fields.exclude_excluded_families.checked", improvement)


if __name__ == "__main__":
    unittest.main()
