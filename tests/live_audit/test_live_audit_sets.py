from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mt5_manager.live_audit.live_audit_sets import resolve_portfolio_set


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class LiveAuditSetResolutionTests(unittest.TestCase):
    def test_duplicate_identical_sets_are_resolved_deterministically(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first = _write(root / "run_001" / "strategy.set", "StartLots=0.01\n")
            _write(root / "run_002" / "strategy.set", "StartLots=0.01\n")

            self.assertEqual(resolve_portfolio_set(root, "strategy.set"), first)

    def test_duplicate_different_sets_are_rejected_as_ambiguous(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            _write(root / "run_001" / "strategy.set", "StartLots=0.01\n")
            _write(root / "run_002" / "strategy.set", "StartLots=0.02\n")

            with self.assertRaisesRegex(FileNotFoundError, "varios sets distintos"):
                resolve_portfolio_set(root, "strategy.set")

    def test_an_absolute_path_saved_before_the_project_moved_is_rebased(self) -> None:
        # AXI_Select_2 (2026-12-06): el portafolio manual guardó su set con la
        # ruta de F:, el checkout se movió a G:\TRADING_AXI y la auditoría cayó
        # al rglob por nombre, que encontró tres homónimos distintos.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            relative = Path("runtime", "node", "manual_portfolios", "abc", "sets", "strategy.set")
            saved = _write(root / relative, "StartLots=0.03\n")
            _write(root / "reports" / "STRATEGY.set", "StartLots=0.01\n")
            _write(root / "outputs" / "run" / "strategy.set", "StartLots=0.02\n")
            raw = "F:\\TRADING\\MT5_Autotester_agent_AXI\\" + "\\".join(relative.parts)

            self.assertEqual(resolve_portfolio_set(root, raw), saved)

    def test_a_moved_path_whose_file_is_gone_still_refuses_to_guess(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            _write(root / "reports" / "strategy.set", "StartLots=0.01\n")
            _write(root / "outputs" / "run" / "strategy.set", "StartLots=0.02\n")
            raw = "F:\\TRADING\\agent\\runtime\\gone\\sets\\strategy.set"

            with self.assertRaisesRegex(FileNotFoundError, "varios sets distintos"):
                resolve_portfolio_set(root, raw)


if __name__ == "__main__":
    unittest.main()
