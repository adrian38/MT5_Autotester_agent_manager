"""Las rutas del motor de Mejorar: arrancar, seguir, detener y guardar la cartera mejorada.

Van aparte de `manager_account_routes`, que ronda el techo de tamaño. El
coordinador se crea la primera vez que se pide, colgado del servidor: no
guarda nada al arrancar y así `manager_server` (en el techo) no cambia.
"""
from __future__ import annotations

import threading
import urllib.parse
from typing import Any

from ..live_account import live_account_wallet_proposals as saved
from ..live_account.live_account_wallet_optimize_job import WalletOptimizer
from .manager_account_routes import WALLET_DEFINITIONS_FILE, WALLETS_PATH, _wallet_definitions

OPTIMIZE_PATH = f"{WALLETS_PATH}/optimizar"
RESULT_PATH = f"{OPTIMIZE_PATH}/resultado"
PROPOSAL_PATH = f"{OPTIMIZE_PATH}/propuesta"
ACTIONS = {"iniciar", "detener", "guardar", "borrar"}
_CREATE_LOCK = threading.Lock()


def optimizer(server: Any) -> WalletOptimizer:
    with _CREATE_LOCK:
        found = getattr(server, "wallet_optimizer", None)
        if found is None:
            found = server.wallet_optimizer = WalletOptimizer(server)
        return found


def _wallet(server: Any, wallet_id: str) -> dict[str, Any]:
    wallet = _wallet_definitions(server.live_accounts.directory / WALLET_DEFINITIONS_FILE).get(wallet_id)
    if wallet is None:
        raise KeyError("La cartera ya no está disponible")
    return wallet


def _answer(handler, build) -> None:
    try:
        handler._send_json(200, build())
    except KeyError as exc:
        handler._send_json(404, {"error": exc.args[0] if exc.args else str(exc)})
    except (ValueError, OSError) as exc:
        handler._send_json(400, {"error": str(exc)})


def handle_get(handler, parsed: Any, parts: list[str]) -> bool:
    if parsed.path not in {OPTIMIZE_PATH, RESULT_PATH, PROPOSAL_PATH}:
        return False
    query = urllib.parse.parse_qs(parsed.query)
    server = handler.server

    def build():
        wallet = _wallet(server, query.get("wallet", [""])[0])
        if parsed.path == RESULT_PATH:
            return optimizer(server).result(wallet)
        if parsed.path == PROPOSAL_PATH:
            return optimizer(server).saved_view(wallet, query.get("id", [""])[0])
        return optimizer(server).state(wallet)

    _answer(handler, build)
    return True


def handle_post(handler, parsed: Any, parts: list[str]) -> bool:
    action = parsed.path[len(OPTIMIZE_PATH) + 1:] if parsed.path.startswith(OPTIMIZE_PATH + "/") else ""
    if action not in ACTIONS:
        return False
    server = handler.server

    def build():
        body = handler._body()
        wallet = _wallet(server, str(body.get("wallet") or ""))
        engine = optimizer(server)
        if action == "iniciar":
            return engine.start(wallet, body)
        if action == "detener":
            return engine.stop(wallet)
        if action == "guardar":
            return {"saved": engine.save(wallet, str(body.get("name") or ""))}
        saved.delete(server, wallet["id"], str(body.get("id") or ""))
        return engine.state(wallet)

    _answer(handler, build)
    return True
