"""Las rutas de la portada de cuentas y de su cron.

Mismo patrón que `manager_schedule_routes`: funciones que reciben el handler.
Va en su propio módulo y no ahí porque aquél ya ronda el techo de tamaño, y
porque son dos crones distintos: mezclarlos invitaría a compartir el registro,
que es justo lo que no comparten.

`/api/live-accounts` no consulta a ningún agente: lee la serie guardada y la
media que dejó el sondeo nocturno. La portada se repinta cada minuto y no puede
abrir la memoria del agente en cada vuelta.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
from datetime import date, datetime, timezone
from typing import Any
from uuid import uuid4

from ..common import load_json, safe_int, save_json
from ..live_audit.live_audit_comment_links import comment_key
from ..portfolio.portfolio_scope import normalize_portfolio_scope

from ..live_account import (
    live_account_alternate, live_account_collect_lock, live_account_dashboard,
    live_account_inventory, live_account_monthly, live_account_watch,
    live_account_wallet_history, live_account_wallet_lots, live_account_wallets,
    live_account_wealth, live_account_wealth_watch,
)

ACCOUNTS_PATH = "/api/live-accounts"
WALLETS_PATH = "/api/carteras"
WALLET_DEFINITIONS_PATH = f"{WALLETS_PATH}/definiciones"
WALLET_SUMMARY_PATH = f"{WALLETS_PATH}/resumen"
WALLET_STRATEGIES_PATH = f"{WALLETS_PATH}/estrategias"
WALLET_IMPROVE_PATH = f"{WALLETS_PATH}/mejorar"
WALLET_DEFINITIONS_FILE = "wallet_definitions.json"
ALTERNATE_PATH = "/api/live-account-alternate"
WEALTH_PATH = "/api/wealth"
WEALTH_SCHEDULER_PATH = "/api/wealth-scheduler-config"
WEALTH_NOW_PATH = "/api/wealth-snapshot-now"
SCHEDULER_PATH = "/api/live-account-scheduler-config"
SNAPSHOT_NOW_PATH = "/api/live-account-snapshot-now"
TOTAL_SELECTION_PATH = "/api/live-account-total-selection"


def _snapshot_now(handler) -> dict[str, Any]:
    """Lanza el sondeo a mano, en todos los nodos que tengan cuentas.

    Funciona con el interruptor apagado a propósito: es una orden del usuario,
    con alguien delante, que es la diferencia con una cita de madrugada. El
    agente sigue siendo quien decide si puede —`is_running` mira auditorías y
    sondeos—, así que esto nunca ocupa un terminal ya ocupado.
    """
    now = datetime.now(timezone.utc)
    server = handler.server
    launched: list[str] = []
    skipped: list[dict[str, str]] = []
    for node in server.nodes:
        node_id = str(node.get("id") or "")
        if not node_id:
            continue
        if not live_account_inventory.node_accounts(server, node_id) and not (
            live_account_alternate.readings(server, node_id)
        ):
            continue
        state, issue, message = live_account_watch.node_snapshot(node, node_id)
        if state is None:
            skipped.append({"node_id": node_id, "reason": message or issue})
            continue
        if str(state.get("status") or "") in {"queued", "pausing", "extracting", "finalizing", "resuming"}:
            skipped.append({"node_id": node_id, "reason": "Ya hay un sondeo en marcha."})
            continue
        # Y después del estado del agente, que es lo que se acaba de pedir:
        # un sondeo que él ya dio por terminado sigue siendo el único que
        # sirve, así que lanzar encima deja la recogida a medias
        # (`live_account_collect_lock`).
        if reason := live_account_collect_lock.collecting_reason(node_id):
            skipped.append({"node_id": node_id, "reason": reason})
            continue
        runs = server.live_account_runs
        record = runs.record(runs.key(node_id, live_account_watch.DAILY_KEY))
        live_account_watch.launch(
            server, node, node_id,
            str(record.get("window") or now.isoformat()),
            int(record.get("attempts") or 0) + 1, now,
        )
        launched.append(node_id)
    server.live_account_wakeup.set()
    return {"launched": launched, "skipped": skipped}


def _alternate(handler) -> dict[str, Any]:
    """Guarda o quita la cuenta que se sondea en una tarjeta.

    La tarjeta llega con la misma clave que usa «Sumar» (`<nodo>::<cuenta>`),
    que es la que la pantalla ya tiene en la mano. El agente va dentro del
    cuerpo porque es parte de lo que se configura: con qué terminal se entra.
    """
    body = handler._body()
    node_id, account_key = live_account_alternate.split_key(str(body.get("account") or ""))
    handler._node(node_id)
    store = handler.server.live_account_alternates
    if body.get("clear"):
        return store.remove(node_id, account_key)
    handler._node(str(body.get("node_id") or ""))
    return store.save(node_id, account_key, body)


def _handle_alternate_password(handler, parts: list[str]) -> bool:
    """Entrega al ojo la contraseña de una única tarjeta configurada."""
    if len(parts) != 3 or parts[:2] != ["api", "live-account-alternate-password"]:
        return False
    try:
        node_id, account_key = live_account_alternate.split_key(
            urllib.parse.unquote(parts[2])
        )
        handler._node(node_id)
        password = handler.server.live_account_alternates.revealed_password(
            node_id, account_key,
        )
        handler._send_json(200, {"password": password})
    except (KeyError, ValueError) as exc:
        handler._send_json(404, {"error": str(exc) or "No hay contraseña guardada"})
    return True


def _read_wallet_definitions(handler) -> None:
    server = handler.server
    inventory = live_account_wallets.inventory(server)
    accounts = sorted(inventory.values(), key=lambda row: (
        not any(audit["active"] for audit in row["audits"]), row["server"], row["login"],
    ))
    audited = live_account_wallets.audit_accounts(inventory)
    definitions = _wallet_definitions(server.live_accounts.directory / WALLET_DEFINITIONS_FILE)
    handler._send_json(200, {
        "accounts": [{field: row[field] for field in ("key", "login", "server")} for row in accounts],
        "nodes": [{"id": node["id"], "broker": node.get("portfolio_broker") or node.get("broker") or ""}
                  for node in server.nodes],
        "wallets": sorted(definitions.values(), key=lambda row: row["name"].casefold()),
        "audit_accounts": {key: sorted(accounts) for key, accounts in audited.items()},
    })


def _read_wallet_summary(handler, parsed: Any, build=None) -> None:
    wallet_id = urllib.parse.parse_qs(parsed.query).get("wallet", [""])[0]
    server = handler.server
    try:
        wallet = _wallet_definitions(server.live_accounts.directory / WALLET_DEFINITIONS_FILE).get(wallet_id)
        if wallet is None:
            raise KeyError("La cartera ya no está disponible")
        handler._send_json(200, (build or live_account_wallets.wallet_summary)(server, wallet))
    except KeyError as exc:
        handler._send_json(404, {"error": exc.args[0]})
    except (ValueError, OSError) as exc:
        handler._send_json(400, {"error": str(exc)})


def _legacy_wallet_detail(handler, parsed: Any) -> None:
    query = urllib.parse.parse_qs(parsed.query)
    key = query.get("account", [""])[0]
    try:
        value = (
            live_account_wallets.detail(
                handler.server, key, query.get("portfolio", [""])[0],
                safe_int(query.get("page", ["1"])[0], 1, minimum=1),
            )
            if key else live_account_wallets.catalog(handler.server)
        )
        handler._send_json(200, value)
    except KeyError as exc:
        handler._send_json(404, {"error": str(exc)})


def handle_get(handler, parsed: Any, parts: list[str]) -> bool:
    if _handle_alternate_password(handler, parts):
        return True
    if parsed.path == ACCOUNTS_PATH:
        handler._send_json(200, live_account_dashboard.snapshot(handler.server))
        return True
    if parsed.path == WALLET_DEFINITIONS_PATH:
        _read_wallet_definitions(handler)
        return True
    if parsed.path == WALLET_SUMMARY_PATH:
        _read_wallet_summary(handler, parsed)
        return True
    if parsed.path == WALLET_STRATEGIES_PATH:
        _read_wallet_summary(handler, parsed, live_account_wallet_lots.wallet_strategy_lots)
        return True
    if parsed.path == WALLET_IMPROVE_PATH:
        _read_wallet_summary(handler, parsed, live_account_wallet_history.wallet_history)
        return True
    if parsed.path == WALLETS_PATH:
        _legacy_wallet_detail(handler, parsed)
        return True
    # El patrimonio: la vida entera de cada cuenta, mes a mes. Va por su propia
    # ruta y no dentro de `/api/live-accounts` por lo mismo que el gráfico mes
    # a mes: la portada se repinta cada minuto y esto son todos los meses y
    # todos los apuntes de saldo de todas las cuentas.
    if parsed.path == WEALTH_PATH:
        handler._send_json(200, live_account_wealth.snapshot(handler.server))
        return True
    # La serie mes a mes de **una** cuenta: la pide el botón de su tarjeta al
    # abrirse, nunca el refresco de la portada. Son todos los movimientos de la
    # vida de la cuenta, así que no puede viajar cada minuto con las demás.
    if len(parts) == 5 and parts[:2] == ["api", "live-accounts"] and parts[4] == "monthly":
        try:
            node_id = urllib.parse.unquote(parts[2])
            handler._node(node_id)
            handler._send_json(200, live_account_monthly.monthly_history(
                handler.server, node_id, urllib.parse.unquote(parts[3]),
            ))
        except KeyError as exc:
            handler._send_json(404, {"error": str(exc)})
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"error": str(exc)})
        return True
    if parsed.path == SCHEDULER_PATH:
        handler._send_json(200, handler.server.live_account_scheduler_state())
        return True
    # La cita propia del patrimonio: la relectura completa, que es otra cosa
    # que el sondeo diario y por eso tiene su registro y su pantalla.
    if parsed.path == WEALTH_SCHEDULER_PATH:
        handler._send_json(200, live_account_wealth_watch.state(handler.server))
        return True
    return False


def _handle_stop(handler, parts: list[str]) -> None:
    """Le pide al agente que pare su sondeo, y traduce lo que conteste.

    Un 404 del nodo no es una ruta mal escrita: es un agente sin portar, y
    decirlo así es la diferencia entre reiniciarlo y buscar el fallo donde no
    está. Lo demás pasa tal cual, que es lo que el agente sabe y el manager
    no (no hay sondeo, las terminales ya se soltaron).
    """
    try:
        node_id = urllib.parse.unquote(parts[2])
        handler._send_json(200, live_account_watch.stop(
            handler.server, handler._node(node_id), node_id,
        ))
    except KeyError as exc:
        handler._send_json(404, {"error": str(exc)})
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        handler._send_json(400, {"error": str(exc)})
    except (urllib.error.URLError, TimeoutError) as exc:
        handler._send_json(502, {"error": str(exc)})


def _handle_wealth_wait_stop(handler, parts: list[str]) -> None:
    """Cierra la cita del patrimonio que espera turno en ese agente.

    No viaja al nodo: lo que se detiene aquí no es un sondeo en marcha —ése se
    para por la ruta de arriba— sino la cola del manager, que entraría sola en
    cuanto el agente quedase libre.
    """
    try:
        node_id = urllib.parse.unquote(parts[2])
        handler._send_json(200, live_account_wealth_watch.cancel_wait(
            handler.server, handler._node(node_id), node_id,
        ))
    except KeyError as exc:
        handler._send_json(404, {"error": str(exc)})
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        handler._send_json(400, {"error": str(exc)})


def _save_wallet(handler, path: str) -> None:
    if path == WALLET_STRATEGIES_PATH:
        _save_wallet_strategy_lot(handler)
        return
    try:
        body = handler._body()
        if path == WALLET_DEFINITIONS_PATH:
            handler._send_json(200, _save_wallet_definition(handler.server, body))
            return
        live_account_wallets.save_rule(handler.server, str(body.get("account") or ""), body)
        handler._send_json(200, {"saved": True})
    except KeyError as exc:
        handler._send_json(404, {"error": str(exc)})
    except (ValueError, OSError) as exc:
        handler._send_json(400, {"error": str(exc)})


def _wallet_definitions(path) -> dict[str, Any]:
    return load_json(path) if path.is_file() else {}


def _save_wallet_strategy_lot(handler) -> None:
    try:
        body = handler._body()
        server = handler.server
        path = server.live_accounts.directory / WALLET_DEFINITIONS_FILE
        with server.live_accounts.lock:
            wallet = _wallet_definitions(path).get(str(body.get("wallet") or ""))
            if wallet is None:
                raise KeyError("La cartera ya no está disponible")
            live_account_wallet_lots.save_strategy_lot(server, wallet, body)
        handler._send_json(200, {"saved": True})
    except KeyError as exc:
        handler._send_json(404, {"error": exc.args[0]})
    except (ValueError, OSError) as exc:
        handler._send_json(400, {"error": str(exc)})


def _wallet_member_key(row: dict[str, Any]) -> tuple[str, str, int]:
    return row["node_id"], row["scope"], row["portfolio_id"]


def _wallet_member(row: dict[str, Any], node_ids: set[str]) -> dict[str, Any]:
    node_id = str(row.get("node_id") or "")
    portfolio_id = safe_int(str(row.get("portfolio_id")))
    if node_id not in node_ids or portfolio_id < 1:
        raise ValueError("Selecciona un portafolio guardado")
    try:
        added = date.fromisoformat(row["added_on"]).isoformat() if row.get("added_on") else ""
        created = date.fromisoformat(row["created_on"]).isoformat() if row.get("created_on") else ""
    except (TypeError, ValueError) as exc:
        raise ValueError(f"La fecha del portafolio #{portfolio_id} no es válida") from exc
    if not (added or created):
        raise ValueError(f"Indica la fecha de incorporación del portafolio #{portfolio_id}")
    comment = str(row.get("copy_comment") or "").strip()
    if len(comment) > 250:
        raise ValueError("El comentario de copia puede tener hasta 250 caracteres")
    return {
        "node_id": node_id, "scope": normalize_portfolio_scope(row.get("scope")),
        "portfolio_id": portfolio_id, "name": str(row.get("name") or "").strip()[:240],
        "added_on": added, "created_on": created, "start_on": added or created, "copy_comment": comment,
        "receives_remainder": row.get("receives_remainder") is True,
    }


def _validate_wallet_comments(members: list[dict[str, Any]], account: str, accounts: dict[str, Any]) -> None:
    remainder_count = sum(member["receives_remainder"] for member in members)
    if remainder_count > 1:
        raise ValueError("Solo un portafolio puede recibir el resto de operaciones")
    audited = live_account_wallets.audit_accounts(accounts)
    comments = set()
    for member in members:
        comment = comment_key(member["copy_comment"])
        if not comment and live_account_wallets.needs_copy_comment(
            member, account, audited, has_remainder=bool(remainder_count),
        ):
            name = member["name"] or f"#{member['portfolio_id']}"
            raise ValueError(f"Indica el comentario de copia de {name} para esta cuenta")
        if comment:
            if comment in comments:
                raise ValueError("Cada comentario de copia debe identificar un solo portafolio")
            comments.add(comment)


def _wallet_definition(server, body: dict[str, Any]) -> dict[str, Any]:
    name = str(body.get("name") or "").strip()
    if not name or len(name) > 120:
        raise ValueError("Introduce un nombre de hasta 120 caracteres para la cartera")
    accounts = live_account_wallets.inventory(server)
    account = accounts.get(str(body.get("account") or ""))
    if account is None:
        raise ValueError("Selecciona una cuenta real configurada")
    rows = body.get("portfolios")
    if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
        raise ValueError("Añade al menos un portafolio a la cartera")
    node_ids = {str(node["id"]) for node in server.nodes}
    members = [_wallet_member(row, node_ids) for row in rows]
    unique = {_wallet_member_key(row) for row in members}
    if len(unique) != len(members):
        raise ValueError("Cada portafolio solo puede añadirse una vez a la cartera")
    _validate_wallet_comments(members, account["key"], accounts)
    return {
        "name": name, "account": account["key"], "login": account["login"], "server": account["server"],
        "portfolios": members, "start_on": min(row["start_on"] for row in members),
    }


def _save_wallet_definition(server, body: dict[str, Any]) -> dict[str, Any]:
    wallet = _wallet_definition(server, body)
    path = server.live_accounts.directory / WALLET_DEFINITIONS_FILE
    requested_id = str(body.get("id") or "")
    with server.live_accounts.lock:
        definitions = _wallet_definitions(path)
        if requested_id and requested_id not in definitions:
            raise ValueError("La cartera ya no está disponible")
        previous = definitions.get(requested_id, {}).get("portfolios", [])
        previous_keys = {_wallet_member_key(row) for row in previous}
        if any(row["scope"] != "full_history" and _wallet_member_key(row) not in previous_keys
               for row in wallet["portfolios"]):
            raise ValueError("Solo se pueden añadir portafolios UBS")
        if any(row["name"].casefold() == wallet["name"].casefold()
               for key, row in definitions.items() if key != requested_id):
            raise ValueError("Ya hay una cartera con ese nombre")
        wallet["id"] = requested_id or uuid4().hex
        definitions[wallet["id"]] = wallet
        save_json(path, definitions)
    return wallet


def handle_post(handler, parsed: Any, parts: list[str]) -> bool:
    if parsed.path in {WALLETS_PATH, WALLET_DEFINITIONS_PATH, WALLET_STRATEGIES_PATH}:
        _save_wallet(handler, parsed.path)
        return True
    if parsed.path == ALTERNATE_PATH:
        try:
            handler._send_json(200, _alternate(handler))
        except KeyError as exc:
            handler._send_json(404, {"error": str(exc)})
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"error": str(exc)})
        return True
    if parsed.path == TOTAL_SELECTION_PATH:
        try:
            state = handler.server.live_accounts.update_total_selection(handler._body())
            handler._send_json(200, state)
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"error": str(exc)})
        return True
    if parsed.path == SCHEDULER_PATH:
        try:
            handler._send_json(
                200, handler.server.update_live_account_scheduler(handler._body()),
            )
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"error": str(exc)})
        return True
    if parsed.path == SNAPSHOT_NOW_PATH:
        try:
            handler._send_json(202, _snapshot_now(handler))
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"error": str(exc)})
        return True
    if parsed.path == WEALTH_SCHEDULER_PATH:
        try:
            handler._send_json(
                200, live_account_wealth_watch.update(handler.server, handler._body()),
            )
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"error": str(exc)})
        return True
    if (
        len(parts) == 6 and parts[:2] == ["api", "nodes"]
        and parts[3:] == ["live-accounts", "snapshot", "stop"]
    ):
        _handle_stop(handler, parts)
        return True
    if (
        len(parts) == 5 and parts[:2] == ["api", "nodes"]
        and parts[3:] == ["wealth-snapshot", "stop"]
    ):
        _handle_wealth_wait_stop(handler, parts)
        return True
    if parsed.path == WEALTH_NOW_PATH:
        try:
            handler._send_json(202, live_account_wealth_watch.run_now(handler.server))
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"error": str(exc)})
        return True
    return False
