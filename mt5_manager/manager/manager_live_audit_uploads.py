"""Originales descargables del cuadre, guardados junto al perfil del manager."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import urllib.parse
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..live_audit.live_audit_autolot import MAX_WORKBOOK_BYTES
from ..live_audit.live_audit_comment_links import MAX_DOCUMENT_BYTES


_FORMATS = {
    "attribution": (
        MAX_WORKBOOK_BYTES, "atribucion.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ),
    "manual-pairs": (
        MAX_WORKBOOK_BYTES, "enlaces.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ),
    "comment-links": (
        MAX_DOCUMENT_BYTES, "comentarios.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ),
}
_DIGEST = re.compile(r"[a-f0-9]{64}")
_LOG = logging.getLogger(__name__)


def _directory(settings, node_id: str, audit_id: str, kind: str) -> Path:
    scope = hashlib.sha256(json.dumps([node_id, audit_id]).encode("utf-8")).hexdigest()
    return settings.path.with_suffix(".uploads") / scope / kind


def _remove(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        _LOG.warning("No se pudo retirar el original de auditoría %s", path, exc_info=True)


def _original_bytes(content: str, digest: str, kind: str) -> bytes:
    limit, _, _ = _FORMATS[kind]
    if not isinstance(content, str) or len(content) > 4 * ((limit + 2) // 3):
        raise ValueError("El archivo original supera el límite de 700 KB")
    try:
        raw = base64.b64decode(content, validate=True)
    except ValueError as exc:
        raise ValueError("El archivo original no está codificado correctamente") from exc
    if not raw or len(raw) > limit or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("El archivo original no coincide con el archivo importado")
    return raw


@contextmanager
def updating(settings, node_id: str, audit_id: str, kind: str, source=None, content=None):
    """Publica el original sólo al guardar su criterio y retira los sustituidos."""
    digest = (source or {}).get("source_sha256") if isinstance(source, dict) else None
    raw = _original_bytes(content, digest, kind) if content is not None else None
    with settings.lock:
        previous = settings.reconciliation_sources(node_id, audit_id)[kind]
        directory = _directory(settings, node_id, audit_id, kind)
        created = None
        if raw is not None:
            path = directory / digest
            if not path.is_file():
                directory.mkdir(parents=True, exist_ok=True)
                temporary = path.with_suffix(".tmp")
                try:
                    temporary.write_bytes(raw)
                    temporary.replace(path)
                finally:
                    _remove(temporary)
                created = path
        try:
            yield
        except Exception:
            if created is not None:
                _remove(created)
            raise
        current = settings.reconciliation_sources(node_id, audit_id)[kind]
        removed = previous.keys() - current.keys()
        if created is not None and digest not in current:
            removed.add(digest)
        for digest in removed:
            if _DIGEST.fullmatch(digest):
                _remove(directory / digest)


def with_metadata(handler, node_id: str, audit_id: str, value):
    if not isinstance(value, dict):
        return value
    settings = handler.server.live_audit_settings
    metadata = {}
    with settings.lock:
        stored = settings.reconciliation_sources(node_id, audit_id)
        for kind, sources in stored.items():
            directory = _directory(settings, node_id, audit_id, kind)
            if not sources or not directory.is_dir():
                continue
            dates = {}
            for digest in sources:
                if not _DIGEST.fullmatch(digest):
                    continue
                try:
                    modified = (directory / digest).stat().st_mtime
                except FileNotFoundError:
                    continue
                dates[digest] = datetime.fromtimestamp(modified, timezone.utc).isoformat()
            metadata[kind] = dates
    return {
        **value, "reconciliation_uploads": metadata,
        # Los otros dos viajan dentro de su criterio; las parejas no llevan el
        # nombre de su Excel, así que se publica aquí.
        "reconciliation_pair_sources": stored["manual-pairs"],
    }


def _already_applied(
    settings, node_id: str, audit_id: str, kind: str, source: Any, content: Any,
) -> bool:
    """El mismo Excel otra vez: sólo falta guardar su original.

    Reaplicarlo pisaría lo que corrigió un Excel posterior, y sus `Tn` nombran
    filas de la ejecución que había al exportarlo, no las de la actual.
    """
    if content is None:
        return False
    digest = (source or {}).get("source_sha256")
    return digest in settings.reconciliation_sources(node_id, audit_id)[kind]


def apply_attribution_change(handler, node_id: str, audit_id: str, body: Any) -> None:
    """Suma un Excel, retira uno, o los retira todos."""
    settings = handler.server.live_audit_settings
    change = body if isinstance(body, dict) else {}
    source, content = change.get("real_attribution"), change.get("content_base64")
    with updating(settings, node_id, audit_id, "attribution", source, content):
        if change.get("clear"):
            settings.drop_real_attribution(node_id, audit_id, None)
        elif "remove_source" in change:
            settings.drop_real_attribution(node_id, audit_id, str(change["remove_source"] or ""))
        elif _already_applied(settings, node_id, audit_id, "attribution", source, content):
            return
        elif "manual_pairs" in change:
            settings.set_real_attribution_with_manual_pairs(
                node_id, audit_id, source, change["manual_pairs"],
            )
        else:
            settings.set_real_attribution(node_id, audit_id, source)


def apply_manual_pairs_change(handler, node_id: str, audit_id: str, body: Any) -> None:
    """Sustituye las parejas manuales del uso por las que manda la pantalla.

    Sustituir y no acumular, al revés que la atribución: la pantalla tiene el
    mapa entero delante y deshacer una pareja es mandarlo sin ella. Retirar un
    Excel sí se resuelve aquí, porque quién puso cada pareja lo sabe el perfil.
    """
    settings = handler.server.live_audit_settings
    change = body if isinstance(body, dict) else {}
    source, content = change.get("pair_source"), change.get("content_base64")
    with updating(settings, node_id, audit_id, "manual-pairs", source, content):
        if "remove_source" in change:
            settings.drop_manual_pair_source(node_id, audit_id, str(change["remove_source"] or ""))
        elif _already_applied(settings, node_id, audit_id, "manual-pairs", source, content):
            return
        elif source is not None:
            settings.set_manual_pairs_from_workbook(
                node_id, audit_id, change.get("manual_pairs"), source,
            )
        else:
            settings.set_manual_pairs(node_id, audit_id, change.get("manual_pairs"))


def apply_comment_links_change(handler, node_id: str, audit_id: str, body: Any) -> None:
    settings = handler.server.live_audit_settings
    change = body if isinstance(body, dict) else {}
    source = change.get("comment_links")
    with updating(settings, node_id, audit_id, "comment-links", source, change.get("content_base64")):
        settings.set_comment_links(node_id, audit_id, source)


def handle_get(handler, parts: list[str]) -> bool:
    if not (
        len(parts) == 8 and parts[:2] == ["api", "nodes"]
        and parts[3] == "live-audits" and parts[5] == "reconciliation-files"
    ):
        return False
    node_id, audit_id = map(urllib.parse.unquote, (parts[2], parts[4]))
    kind, digest = parts[6:8]
    try:
        handler._node(node_id)
        if kind not in _FORMATS or not _DIGEST.fullmatch(digest):
            raise KeyError(digest)
        _, fallback, content_type = _FORMATS[kind]
        settings = handler.server.live_audit_settings
        with settings.lock:
            name = settings.reconciliation_sources(node_id, audit_id)[kind][digest]
            body = (_directory(settings, node_id, audit_id, kind) / digest).read_bytes()
    except (KeyError, FileNotFoundError):
        handler._send_json(404, {"error": "El archivo original no está disponible para este uso."})
        return True
    filename = urllib.parse.quote(name or fallback, safe="")
    handler._send_artifact(
        200, body, content_type,
        disposition=f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{filename}",
    )
    return True
