"""El lector del Statement de MT4 es el mismo fichero en el manager y en el agente.

El agente lo usa para publicar las reales de las estrategias que un uso marca
en una cuenta MT4 (`mt4_strategies`), y el del manager es la referencia de esa
lectura. Si las dos copias leen distinto, el veredicto que se ve no es el de
las reales que se publicaron. Es lo que pasó con `mt5_account_history.py`, que ya tiene su propia
paridad en `test_node_runtime_fork_parity_live`.

Hoy sólo RoboForex audita desde MT4: los demás forks pueden no tener el lector,
pero si lo tienen —o si tienen el extractor que lo usa— tiene que ser éste.
"""
from __future__ import annotations

import unittest

try:
    from .node_runtime_parity_base import FORK_CANDIDATES, MANAGER_ROOT
except ImportError:
    from tests.node.node_runtime_parity_base import FORK_CANDIDATES, MANAGER_ROOT

READER = "portfolio_manager/mt4_account_history.py"
EXTRACTOR = "manager_node_runtime/live_audit_mt4_source.py"


class Mt4ReaderParityTests(unittest.TestCase):
    def test_every_fork_that_reads_mt4_uses_the_manager_reader(self) -> None:
        reference = (MANAGER_ROOT / READER).read_text(encoding="utf-8").splitlines()
        checked = []
        for project in FORK_CANDIDATES:
            reader, extractor = project / READER, project / EXTRACTOR
            if not reader.is_file() and not extractor.is_file():
                continue
            with self.subTest(project=str(project)):
                self.assertTrue(
                    reader.is_file(),
                    f"{project}: tiene {EXTRACTOR} pero no el lector {READER}.",
                )
                self.assertEqual(
                    reader.read_text(encoding="utf-8").splitlines(), reference,
                    f"{project}: su {READER} no es el del manager; copiarlo tal cual.",
                )
            checked.append(project)
        if not checked:
            self.skipTest("Ningún fork montado audita todavía desde MT4.")


if __name__ == "__main__":
    unittest.main()
