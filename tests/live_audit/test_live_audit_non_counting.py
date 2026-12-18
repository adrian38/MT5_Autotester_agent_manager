from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mt5_manager.live_audit.live_audit_analysis import analyze
from mt5_manager.live_audit.live_audit_manual_pairs import tester_pair_key
from mt5_manager.live_audit.live_audit_settings import LiveAuditSettingsStore
from mt5_manager.manager.manager_live_audit_routes import handle_post
from tests.live_audit.test_live_audit_attribution import audit_payload, profile
from tests.live_audit.test_live_audit_settings import profile as stored_profile
from tests.live_audit.test_live_audit_view_lots import RouteHandler


def copied_payload() -> dict:
    payload = audit_payload()
    payload["real_trades"][0]["comment"] = " Copy  Portfolio "
    payload["real_trades"][1]["comment"] = "Copy Portfolio 2"
    return payload


class AnalysisTests(unittest.TestCase):
    def test_exact_comment_excludes_a_match_even_when_it_was_paired_manually(self) -> None:
        payload = copied_payload()
        key = tester_pair_key(payload["tester_trades"][0])
        result = analyze(payload, profile(
            non_counting_comments=["copy portfolio"], manual_pairs={key: "900"},
        ))
        self.assertEqual(result["matched_trades"], 0)
        detail = result["comparison_detail"]
        rows = {row["real"]["position_id"]: row for row in detail["unmatched_real_operations"]}
        self.assertEqual(rows[900]["attribution"]["source"], "non_counting_comment")
        self.assertTrue(rows[900]["attribution"]["excluded"])
        self.assertNotIn("attribution", rows[111])
        self.assertEqual(detail["real_attribution"]["excluded_profit"], 4.0)
        self.assertEqual(analyze(payload, profile())["matched_trades"], 1)

    def test_open_copy_cannot_replace_the_missing_closed_match(self) -> None:
        payload = copied_payload()
        copied = payload["real_trades"].pop(0)
        payload["open_positions_at_period_end"] = [{**copied, "close_time": None}]
        self.assertEqual(analyze(payload, profile())["open_real_trades"], 1)
        excluded = analyze(payload, profile(non_counting_comments=["copy portfolio"]))
        self.assertEqual(excluded["open_real_trades"], 0)
        self.assertEqual(excluded["real_history_detail"]["open_positions_at_period_end"], [])


class RouteTests(unittest.TestCase):
    PATH = ["api", "nodes", "nodo", "live-audits", "audit-148", "non-counting-comments"]

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "live_audits.json"
        self.store = LiveAuditSettingsStore(self.path)
        self.store.update("nodo", {
            "selected_audit_ids": ["audit-148"],
            "profiles": {"audit-148": {
                **stored_profile("50001", "50002"), "portfolio_id": 148,
                "portfolio_type": "aggressive",
                "source_password": "real", "tester_password": "test",
            }},
        })

    def post(self, previous, comment) -> tuple:
        handler = RouteHandler(self.store, {"previous": previous, "comment": comment})
        raw = {"audit": {"last_payload": copied_payload()}}
        with patch("mt5_manager.manager.manager_http.node_request", return_value=(200, raw)) as node:
            self.assertTrue(handle_post(handler, None, self.PATH))
            node.assert_called_once()
            self.assertEqual(node.call_args.args[1], "GET")
        return handler.sent

    def test_add_edit_and_remove_return_the_recalculated_result(self) -> None:
        for previous, comment, rules, matched in (
            (None, "Copy Portfolio", ["Copy Portfolio"], 0),
            ("Copy Portfolio", "Copy Portfolio 2", ["Copy Portfolio 2"], 1),
            ("Copy Portfolio 2", None, [], 1),
        ):
            status, response = self.post(previous, comment)
            self.assertEqual(status, 200, response)
            result = response["audit"]["last_result"]
            self.assertEqual(result["matched_trades"], matched)
            self.assertEqual(result["analysis"]["tolerances"]["non_counting_comments"], rules)
            reloaded = LiveAuditSettingsStore(self.path).state("nodo")["profiles"]["audit-148"]
            self.assertEqual(reloaded["non_counting_comments"], rules)

    def test_duplicate_after_normalization_preserves_the_saved_rule(self) -> None:
        self.assertEqual(self.post(None, "Copy Portfolio")[0], 200)
        self.assertEqual(self.post(None, "copy   portfolio")[0], 400)
        stored = self.store.state("nodo")["profiles"]["audit-148"]["non_counting_comments"]
        self.assertEqual(stored, ["Copy Portfolio"])
