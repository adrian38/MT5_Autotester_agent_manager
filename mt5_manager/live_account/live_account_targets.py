"""A quién alcanza el sondeo diario, para el diálogo que lo arma.

Vivía en `live_account_watch`, que es la vuelta del cron; esto no le pregunta
nada a ningún nodo, sólo lee el inventario del manager. Salió de allí el
2026-11-30 para hacer sitio bajo el techo de 600 líneas.
"""
from __future__ import annotations

from typing import Any

from . import live_account_inventory
from .live_account_ingest import SNAPSHOT_KEY


def targets(server: Any) -> dict[str, Any]:
    """A quién alcanza el sondeo hoy, sin preguntarle nada a ningún nodo.

    Lo enseña el diálogo antes de activarlo, igual que el del cron de
    auditoría: lo bloqueado se ve, en vez de no pasar nada el lunes a las 23:00
    sin que nadie sepa por qué.
    """
    scheduled: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    issues: list[dict[str, str]] = []
    for node in server.nodes:
        node_id = str(node.get("id") or "")
        if not node_id:
            continue
        record = server.live_account_runs.record(
            server.live_account_runs.key(node_id, SNAPSHOT_KEY),
        )
        if record.get("watch_issue"):
            issues.append({
                "node_id": node_id, "node_name": str(node.get("name") or node_id),
                "message": str(record.get("watch_message") or "El agente no responde."),
            })
        for account in live_account_inventory.node_accounts(server, node_id):
            # El desvío manda sobre el bloqueo: una tarjeta sin contraseña en su
            # perfil se lee igual si se le guardó otra cuenta, y el diálogo
            # tiene que decir cuál se lee o enseña una cuenta que nadie abre.
            alternate = server.live_account_alternates.public(
                node_id, account["account_key"],
            )
            reason = "" if alternate["configured"] else account["block_reason"]
            row = {
                "node_id": node_id, "node_name": str(node.get("name") or node_id),
                "account_key": account["account_key"], "login": account["login"],
                "server": account["server"],
                "portfolios": [
                    portfolio.get("name") or f"#{portfolio.get('portfolio_id')}"
                    for portfolio in account["portfolios"]
                ],
                "block_reason": reason, "alternate": alternate,
                "last_day": server.live_accounts.last_day(node_id, account["account_key"]),
            }
            (blocked if reason else scheduled).append(row)
    return {"accounts": scheduled, "blocked": blocked, "scheduler_issues": issues}
