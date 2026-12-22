"""Rutas del Probador: su pantalla, apartar, quitar y exportar.

Mismo patrón que `shared_exclusion_routes`: funciones que reciben el handler y
contestan `True` cuando la petición es suya. Qué se guarda y cómo se reescribe
el `.set` está en `portfolio.portfolio_tester`.
"""
from __future__ import annotations

import re
import sqlite3
import threading
import urllib.parse
from pathlib import Path
from typing import Any

from ..common import safe_int, utc_now
from ..portfolio.portfolio_shared import member_file
from ..portfolio.portfolio_tester import (
    TESTER_FILE,
    StrategyTesterStore,
    strategy_name,
    tester_entry,
    with_strategy_comment,
)
from ..static_files import static_path

STATIC_FILES = frozenset({"probador.html", "probador.js", "probador.css"})
API_PATH = "/api/tester"
_store_lock = threading.Lock()


def _store(handler: Any) -> StrategyTesterStore:
    """El almacén, al lado de la configuración de la auditoría."""
    with _store_lock:
        store = getattr(handler.server, "strategy_tester", None)
        if store is None:
            settings = getattr(handler.server, "live_audit_settings", None)
            base = Path(settings.path) if settings is not None else Path.cwd() / "runtime" / "x.json"
            store = StrategyTesterStore(base.with_name(TESTER_FILE))
            handler.server.strategy_tester = store
        return store


def _readable_node(handler: Any, node_id: str) -> dict[str, Any]:
    node = handler._node(node_id)
    if not str(node.get("portfolio_project_dir") or "").strip():
        raise ValueError("El manager no ve la memoria de este nodo: falta portfolio_project_dir")
    return node


def _listing(handler: Any) -> dict[str, Any]:
    store = _store(handler)
    nodes = [{
        "id": str(node.get("id") or ""), "name": str(node.get("name") or node.get("id") or ""),
        "items": store.items(str(node.get("id") or "")),
    } for node in handler.server.nodes]
    return {"nodes": nodes, "observed_at": utc_now()}


def _add(handler: Any, body: dict[str, Any]) -> dict[str, Any]:
    node_id = str(body.get("node") or "")
    _readable_node(handler, node_id)
    portfolio_id = safe_int(body.get("portfolio_id"), 0, minimum=0)
    set_path = str(body.get("set_path") or "")
    if not portfolio_id or not set_path:
        raise ValueError("Faltan el portafolio o la estrategia")
    detail = handler.server.portfolios.saved(node_id, "full_history", portfolio_id)
    return _store(handler).add(node_id, tester_entry(detail["portfolio"], set_path))


def _send_set(handler: Any, query: dict[str, list[str]]) -> None:
    node_id = query.get("node", [""])[0]
    _readable_node(handler, node_id)
    entry = _store(handler).get(node_id, query.get("id", [""])[0])
    source = handler.server.portfolios._persistence_source(node_id, "full_history")
    path = Path(member_file(source, entry["set_path"]))
    if not path.is_file():
        raise ValueError(f"No se encuentra el .set en el agente: {path.name}")
    body = with_strategy_comment(path.read_bytes(), strategy_name(path.name))
    filename = re.sub(r"[^A-Za-z0-9_.+-]+", "_", path.name)
    handler.send_response(200)
    handler.send_header("Content-Type", "application/octet-stream")
    handler.send_header("Content-Disposition", f'attachment; filename="{filename}"')
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def handle_get(handler: Any, parsed: urllib.parse.ParseResult) -> bool:
    relative = parsed.path.lstrip("/")
    if relative in STATIC_FILES:
        handler._send_file(static_path(relative))
        return True
    if parsed.path not in {API_PATH, f"{API_PATH}/export"}:
        return False
    try:
        if parsed.path == API_PATH:
            handler._send_json(200, _listing(handler))
        else:
            _send_set(handler, urllib.parse.parse_qs(parsed.query))
    except KeyError as exc:
        handler._send_json(404, {"error": str(exc).strip("'\"")})
    except (ValueError, OSError, sqlite3.Error) as exc:
        handler._send_json(400, {"error": str(exc)})
    return True


def handle_post(handler: Any, parsed: urllib.parse.ParseResult) -> bool:
    if parsed.path not in {f"{API_PATH}/add", f"{API_PATH}/remove"}:
        return False
    try:
        body = handler._body()
        if parsed.path.endswith("/add"):
            handler._send_json(200, {"item": _add(handler, body)})
        else:
            node_id = str(body.get("node") or "")
            handler._node(node_id)
            _store(handler).remove(node_id, str(body.get("id") or ""))
            handler._send_json(200, {"removed": True})
    except KeyError as exc:
        handler._send_json(404, {"error": str(exc).strip("'\"")})
    except (ValueError, OSError, sqlite3.Error) as exc:
        handler._send_json(400, {"error": str(exc)})
    return True
