from __future__ import annotations

import base64
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from mt5_manager.live_audit.live_audit_settings import LiveAuditSettingsStore
from mt5_manager.manager.manager_live_audit_routes import handle_get, handle_post
from tests.live_audit.test_live_audit_attribution import EXPORTED_ROWS, workbook_bytes
from tests.live_audit.test_live_audit_comment_links import document_bytes
from tests.live_audit.test_live_audit_pair_sheet import sheet
from tests.live_audit.test_live_audit_settings import profile
from tests.live_audit.test_live_audit_view_lots import RouteHandler
from tools.package_layout import static_source


class DownloadHandler(RouteHandler):
    def _send_artifact(self, status, content, content_type, *, disposition):
        self.sent = status, (content, content_type, disposition)


class LiveAuditUploadTests(unittest.TestCase):
    BASE = ["api", "nodes", "nodo", "live-audits", "uso"]

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.settings_path = Path(temp.name) / "live_audit_settings.json"
        self.store = LiveAuditSettingsStore(self.settings_path)
        self.store.update("nodo", {
            "selected_audit_ids": ["uso"],
            "profiles": {"uso": profile(
                "111", "222", portfolio_id=1, portfolio_type="balanced",
                source_password="real", tester_password="tester",
            )},
        })

    def parse(self, kind, field, filename, content):
        payload = {"filename": filename, "content_base64": base64.b64encode(content).decode("ascii")}
        handler = RouteHandler(self.store, payload)
        self.assertTrue(handle_post(handler, None, [*self.BASE[:3], f"live-audit-{kind}-import"]))
        status, response = handler.sent
        self.assertEqual(status, 200, response)
        return {field: response[field], "content_base64": payload["content_base64"]}

    def save(self, kind, body, status=200):
        handler = RouteHandler(self.store, body)
        with patch("mt5_manager.manager.manager_http.node_request", return_value=(200, {"audit": {}})):
            self.assertTrue(handle_post(handler, None, [*self.BASE, kind]))
        self.assertEqual(handler.sent[0], status, handler.sent[1])
        return handler.sent[1]

    def get(self, kind, digest, base=None):
        handler = DownloadHandler(self.store)
        self.assertTrue(handle_get(handler, None, [*(base or self.BASE), "reconciliation-files", kind, digest]))
        return handler.sent

    def test_attribution_original_survives_reload_and_can_be_removed_individually(self) -> None:
        kind = "attribution"
        original = workbook_bytes(EXPORTED_ROWS)
        first = self.parse(kind, "real_attribution", "Atribución de diciembre.xlsx", original)
        first_digest = first["real_attribution"]["source_sha256"]
        second = self.parse(kind, "real_attribution", "otro.xlsx", workbook_bytes(EXPORTED_ROWS[:1]))
        second_digest = second["real_attribution"]["source_sha256"]
        self.save(kind, first)
        state = self.save(kind, second)
        timestamp = state["reconciliation_uploads"][kind][first_digest]
        self.assertIsNotNone(datetime.fromisoformat(timestamp).tzinfo)
        self.assertNotIn(first["content_base64"], str(state))
        self.store = LiveAuditSettingsStore(self.settings_path)
        status, (content, mime, disposition) = self.get(kind, first_digest)
        self.assertEqual((status, content), (200, original))
        self.assertTrue(mime.endswith("spreadsheetml.sheet"))
        self.assertIn("filename*=UTF-8''Atribuci%C3%B3n%20de%20diciembre.xlsx", disposition)
        self.assertEqual(self.get(kind, first_digest, [*self.BASE[:-1], "otro-uso"])[0], 404)

        self.save(kind, {"remove_source": first_digest})
        self.assertEqual(self.get(kind, first_digest)[0], 404)
        self.assertEqual(self.get(kind, second_digest)[0], 200)
        self.save(kind, {"clear": True})
        self.assertEqual(self.get(kind, second_digest)[0], 404)
        self.assertFalse(any(path.is_file() for path in self.settings_path.with_suffix(".uploads").rglob("*")))

    def test_reuploading_an_older_workbook_only_recovers_its_original(self) -> None:
        kind = "attribution"
        older = self.parse(kind, "real_attribution", "viejo.xlsx", workbook_bytes(EXPORTED_ROWS))
        digest = older["real_attribution"]["source_sha256"]
        self.save(kind, {"real_attribution": older["real_attribution"]})
        correction = workbook_bytes([(EXPORTED_ROWS[0][0], "otro_set")])
        self.save(kind, self.parse(kind, "real_attribution", "corregido.xlsx", correction))
        before = self.store.state("nodo")["profiles"]["uso"]

        self.save(kind, {**older, "manual_pairs": {"a|b|c|d|e": {"position_id": "111"}}})
        after = self.store.state("nodo")["profiles"]["uso"]
        self.assertEqual(after["real_attribution"], before["real_attribution"])
        self.assertEqual(after["real_attribution"]["rules"]["111"]["strategy_set"], "otro_set")
        self.assertEqual(after["manual_pairs"], before["manual_pairs"])
        self.assertEqual(self.get(kind, digest)[0], 200)

    def test_older_comment_document_can_be_reuploaded_and_then_replaced(self) -> None:
        kind = "comment-links"
        original = document_bytes([("uno.set", "UNO")])
        upload = self.parse(kind, "comment_links", "Comentarios.docx", original)
        digest = upload["comment_links"]["source_sha256"]
        previous = self.save(kind, {"comment_links": upload["comment_links"]})
        self.assertFalse(previous["reconciliation_uploads"])
        self.assertEqual(self.get(kind, digest)[0], 404)

        current = self.save(kind, upload)
        self.assertIn(digest, current["reconciliation_uploads"][kind])
        self.assertEqual(self.get(kind, digest)[1][0], original)
        replacement = document_bytes([("dos.set", "DOS")])
        other = self.parse(kind, "comment_links", "Comentarios nuevos.docx", replacement)
        other_digest = other["comment_links"]["source_sha256"]
        self.save(kind, other)
        self.assertEqual(self.get(kind, digest)[0], 404)
        self.assertEqual(self.get(kind, other_digest)[1][0], replacement)
        self.save(kind, {"comment_links": None})
        self.assertEqual(self.get(kind, other_digest)[0], 404)

    def link_upload(self, filename, ticket, pairs):
        """Lo que manda la pantalla: el mapa entero, con las suyas marcadas."""
        content = base64.b64encode(sheet([("T1", ticket, "")])).decode("ascii")
        handler = RouteHandler(self.store, {"filename": filename, "content_base64": content})
        self.assertTrue(handle_post(handler, None, [*self.BASE[:3], "live-audit-pairs-import"]))
        parsed = handler.sent[1]
        digest = parsed["source_sha256"]
        return digest, {
            "manual_pairs": {**pairs, f"{ticket}|b|c|d|e": {"position_id": ticket, "source": digest}},
            "pair_source": {"source_sha256": digest, "source_name": parsed["source_name"]},
            "content_base64": content,
        }

    def test_link_workbooks_are_kept_and_removing_one_only_takes_its_own_links(self) -> None:
        kind = "manual-pairs"
        by_hand = {"mano|b|c|d|e": {"position_id": "999"}}
        first, body = self.link_upload("Enlaces noviembre.xlsx", "111", by_hand)
        self.save(kind, body)
        second, body = self.link_upload("Enlaces diciembre.xlsx", "222", self.store.manual_pairs("nodo", "uso"))
        state = self.save(kind, body)
        self.assertEqual(state["reconciliation_pair_sources"], {
            first: "Enlaces noviembre.xlsx", second: "Enlaces diciembre.xlsx",
        })
        self.assertEqual(set(state["reconciliation_uploads"][kind]), {first, second})
        self.store = LiveAuditSettingsStore(self.settings_path)
        status, (content, _, disposition) = self.get(kind, first)
        self.assertEqual((status, content), (200, sheet([("T1", "111", "")])))
        self.assertIn("Enlaces%20noviembre.xlsx", disposition)

        self.save(kind, {"remove_source": first})
        self.assertEqual(
            {pair["position_id"] for pair in self.store.manual_pairs("nodo", "uso").values()},
            {"999", "222"},
        )
        self.assertEqual(self.get(kind, first)[0], 404)
        self.assertEqual(self.get(kind, second)[0], 200)
        self.save(kind, {"remove_source": first}, status=400)

    def test_a_link_workbook_survives_losing_its_links_but_is_not_reapplied(self) -> None:
        kind = "manual-pairs"
        digest, body = self.link_upload("Enlaces.xlsx", "111", {})
        self.save(kind, body)
        # Deshacer el enlace desde su fila manda el mapa sin él y sin fichero.
        self.save(kind, {"manual_pairs": {}})
        self.assertEqual(self.get(kind, digest)[0], 200)
        self.save(kind, body)
        self.assertEqual(self.store.manual_pairs("nodo", "uso"), {})

    def test_a_refused_link_workbook_leaves_no_file_behind(self) -> None:
        digest, body = self.link_upload("Enlaces.xlsx", "111", {"otra|b|c|d|e": {"position_id": "111"}})
        self.save("manual-pairs", body, status=400)
        self.assertEqual(self.get("manual-pairs", digest)[0], 404)
        self.assertFalse(any(path.is_file() for path in self.settings_path.with_suffix(".uploads").rglob("*")))

    def test_the_screen_lists_the_link_workbooks_and_marks_their_links(self) -> None:
        script = static_source("live_audit_analysis.js")
        self.assertIn('id="pair-sources"', static_source("live_audit_analysis.html"))
        self.assertEqual(script.count("  renderPairSources();\n"), 2)
        self.assertIn("note: String(cell.note || ''), source}", script)
        self.assertIn("{remove_source: remove.dataset.removePairSource}", script)

    def test_a_mismatched_original_leaves_the_previous_document_intact(self) -> None:
        kind = "comment-links"
        original = document_bytes([("uno.set", "UNO")])
        upload = self.parse(kind, "comment_links", "Comentarios.docx", original)
        digest = upload["comment_links"]["source_sha256"]
        self.save(kind, upload)
        invalid = self.parse(kind, "comment_links", "Nuevos.docx", document_bytes([("dos.set", "DOS")]))
        self.save(kind, {**invalid, "content_base64": upload["content_base64"]}, status=400)
        self.assertEqual(self.store.comment_links("nodo", "uso"), upload["comment_links"])
        self.assertEqual(self.get(kind, digest)[1][0], original)
