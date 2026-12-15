"""El resumen de estrategias excluidas que están en varios portafolios.

Mismo patrón que `correlation_routes`: funciones que reciben el handler. Sólo
lee; excluir y reintegrar siguen en sus pantallas.
"""
from __future__ import annotations

import sqlite3
import urllib.parse
from typing import Any

from ..common import utc_now
from ..static_files import static_path
from .manager_manual_portfolio import live_trading_uses


STATIC_FILES = frozenset({
    "shared_exclusions.html", "shared_exclusions.js", "shared_exclusions.css",
})
API_PATH = "/api/shared-exclusions"


def _node_summary(handler: Any, node: dict[str, Any]) -> dict[str, Any]:
    """Un bróker. Que no se deje leer se dice y no esconde a los demás."""
    node_id = str(node.get("id") or "")
    summary = {
        "id": node_id, "name": str(node.get("name") or node_id), "strategies": [], "error": "",
    }
    try:
        strategies = handler.server.portfolios.shared_exclusions(node_id)
        live: dict[int, bool] = {}
        for copy in (copy for strategy in strategies for copy in strategy["portfolios"]):
            number = copy["portfolio_id"]
            if number not in live:
                live[number] = bool(live_trading_uses(handler, node_id, number))
            copy["live"] = live[number]
        summary["strategies"] = strategies
    except (ValueError, OSError, sqlite3.Error) as exc:
        summary["error"] = str(exc)
    return summary


def handle_get(handler: Any, parsed: urllib.parse.ParseResult) -> bool:
    relative = parsed.path.lstrip("/")
    if relative in STATIC_FILES:
        handler._send_file(static_path(relative))
        return True
    if parsed.path != API_PATH:
        return False
    # Sin `node`, sólo qué brókers hay: la pantalla pide cada uno por separado
    # y enseña el que llega sin esperar al más lento.
    wanted = urllib.parse.parse_qs(parsed.query).get("node", [""])[0]
    nodes = handler.server.nodes
    if not wanted:
        handler._send_json(200, {
            "nodes": [
                {"id": str(node.get("id") or ""), "name": str(node.get("name") or node.get("id") or "")}
                for node in nodes
            ],
        })
        return True
    node = next((node for node in nodes if str(node.get("id") or "") == wanted), None)
    if node is None:
        handler._send_json(404, {"error": "Nodo no encontrado"})
    else:
        handler._send_json(200, {**_node_summary(handler, node), "observed_at": utc_now()})
    return True
