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
from ..portfolio.portfolio_scope import normalize_portfolio_scope

from ..live_account import (
    live_account_alternate, live_account_collect_lock, live_account_dashboard,
    live_account_inventory, live_account_monthly, live_account_watch,
    live_account_wallets, live_account_wealth, live_account_wealth_watch,
)

ACCOUNTS_PATH = "/api/live-accounts"
WALLETS_PATH = "/api/carteras"
WALLET_DEFINITIONS_PATH = f"{WALLETS_PATH}/definiciones"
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
    accounts = sorted(live_account_wallets.inventory(server).values(), key=lambda row: (
        not any(audit["active"] for audit in row["audits"]), row["server"], row["login"],
    ))
    audit_logins: dict[str, set[str]] = {}
    for row in accounts:
        for key in row["portfolios"]:
            audit_logins.setdefault(key, set()).add(row["login"])
    definitions = _wallet_definitions(server.live_accounts.directory / WALLET_DEFINITIONS_FILE)
    handler._send_json(200, {
        "accounts": [{field: row[field] for field in ("key", "login", "server")} for row in accounts],
        "nodes": [{"id": node["id"]} for node in server.nodes],
        "wallets": sorted(definitions.values(), key=lambda row: row["name"].casefold()),
        "audit_logins": {key: sorted(logins) for key, logins in audit_logins.items()},
    })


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
    if parsed.path == "/carteras.html":
        handler._send_inline_content({
            "filename": "carteras.html", "content_type": "text/html; charset=utf-8",
            "content": WALLET_PAGE.encode("utf-8"),
        })
        return True
    if parsed.path == WALLET_DEFINITIONS_PATH:
        _read_wallet_definitions(handler)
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


def _save_wallet(handler, *, definition: bool) -> None:
    try:
        body = handler._body()
        if definition:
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
    return {
        "node_id": node_id, "scope": normalize_portfolio_scope(row.get("scope")),
        "portfolio_id": portfolio_id, "name": str(row.get("name") or "").strip()[:240],
        "added_on": added, "created_on": created, "start_on": added or created,
    }


def _wallet_definition(server, body: dict[str, Any]) -> dict[str, Any]:
    name = str(body.get("name") or "").strip()
    if not name or len(name) > 120:
        raise ValueError("Introduce un nombre de hasta 120 caracteres para la cartera")
    account = live_account_wallets.inventory(server).get(str(body.get("account") or ""))
    if account is None:
        raise ValueError("Selecciona una cuenta real configurada")
    rows = body.get("portfolios")
    if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
        raise ValueError("Añade al menos un portafolio a la cartera")
    node_ids = {str(node["id"]) for node in server.nodes}
    members = [_wallet_member(row, node_ids) for row in rows]
    unique = {(row["node_id"], row["scope"], row["portfolio_id"]) for row in members}
    if len(unique) != len(members):
        raise ValueError("Cada portafolio solo puede añadirse una vez a la cartera")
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
        if any(row["name"].casefold() == wallet["name"].casefold()
               for key, row in definitions.items() if key != requested_id):
            raise ValueError("Ya hay una cartera con ese nombre")
        wallet["id"] = requested_id or uuid4().hex
        definitions[wallet["id"]] = wallet
        save_json(path, definitions)
    return wallet


def handle_post(handler, parsed: Any, parts: list[str]) -> bool:
    if parsed.path in {WALLETS_PATH, WALLET_DEFINITIONS_PATH}:
        _save_wallet(handler, definition=parsed.path == WALLET_DEFINITIONS_PATH)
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


WALLET_PAGE = """<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Carteras · MT5 Manager</title>
  <link rel="stylesheet" href="/styles.css">
  <style>
    fieldset { min-width: 0; margin: 0; padding: 16px; border: 1px solid var(--line); border-radius: 10px; }
    .wallet-picker { display: flex; flex-wrap: wrap; gap: 12px; align-items: end; }
    .wallet-picker label { flex: 1 1 220px; min-width: 0; }
    .wallet-members { list-style: none; padding: 0; margin: 12px 0 0; }
    .wallet-members li { display: grid; grid-template-columns: minmax(0, 1fr) minmax(150px, 1fr) auto;
      align-items: center; gap: 12px; padding: 12px 0; border-top: 1px solid var(--line); }
    #wallet-error { color: var(--danger); margin-top: 10px; }
    @media (max-width: 560px) { .wallet-members li { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
  <header>
    <h1>Carteras</h1>
    <a class="dashboard-link" href="/">Volver</a>
  </header>
  <main>
    <form id="wallet-form">
      <fieldset id="wallet-fields" disabled aria-label="Configuración de la cartera">
        <legend><label>Cartera<select id="wallet" disabled><option value="">Nueva cartera</option></select></label></legend>
        <div class="form-grid">
          <label>Nombre de la cartera<input id="wallet-name" required maxlength="120"></label>
          <label>Cuenta real<select id="wallet-account" required></select></label>
        </div>
        <fieldset>
          <legend>Portafolios</legend>
          <div class="wallet-picker">
            <label>Portafolio guardado<select id="wallet-portfolio" disabled></select></label>
            <button type="button" class="secondary" id="wallet-add" disabled>Añadir portafolio</button>
          </div>
          <ul class="wallet-members" id="wallet-members"></ul>
        </fieldset>
        <button type="submit">Guardar cartera</button>
        <span id="wallet-start"></span>
        <span id="wallet-status" role="status"></span>
      </fieldset>
    </form>
    <p id="wallet-error" role="alert"></p>
  </main>
  <script>
    (() => {
      const byId = id => document.getElementById(id);
      const select = byId('wallet');
      const fields = byId('wallet-fields');
      const name = byId('wallet-name');
      const account = byId('wallet-account');
      const picker = byId('wallet-portfolio');
      const add = byId('wallet-add');
      const error = byId('wallet-error');
      const status = byId('wallet-status');
      const path = '/api/carteras/definiciones';
      let definitions = new Map();
      let memberRows = [];
      let available = [];
      let auditLogins = {};
      const brokers = new Map();

      async function request(url, options = {}) {
        const response = await fetch(url, {cache: 'no-store', ...options});
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || 'HTTP ' + response.status);
        return data;
      }

      function showWalletOptions(selected = '') {
        select.replaceChildren(new Option('Nueva cartera', ''),
          ...Array.from(definitions.values(), row => new Option(row.name, row.id)));
        select.value = selected;
      }

      function showStart() {
        const dates = memberRows.map(row => row.added_on || row.created_on);
        const start = dates.length && dates.every(Boolean) ? dates.sort()[0] : '';
        byId('wallet-start').textContent = start ? 'Inicio de la cartera: ' + start : '';
      }

      function portfolioLabel(row) {
        const key = [row.node_id, row.scope, row.portfolio_id].join('/');
        const logins = auditLogins[key] || [];
        return [row.name || '#' + row.portfolio_id, logins.join(', '), brokers.get(row.node_id)].filter(Boolean).join(' · ');
      }

      function memberItem(row) {
        const item = document.createElement('li');
        const title = document.createElement('strong');
        title.textContent = portfolioLabel(row);
        const label = document.createElement('label');
        label.textContent = row.created_on ? 'Incorporación (si se omite: ' + row.created_on + ')' : 'Incorporación';
        const date = document.createElement('input');
        date.type = 'date';
        date.value = row.added_on || '';
        date.required = !row.created_on;
        date.setAttribute('aria-label', label.textContent + ' de ' + title.textContent);
        date.addEventListener('input', () => { row.added_on = date.value; showStart(); });
        label.append(date);
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'secondary';
        remove.textContent = 'Quitar';
        remove.setAttribute('aria-label', 'Quitar ' + title.textContent);
        remove.addEventListener('click', () => { memberRows = memberRows.filter(member => member !== row); renderMembers(); });
        item.append(title, label, remove);
        return item;
      }

      function renderMembers() {
        byId('wallet-members').replaceChildren(...memberRows.map(memberItem));
        showStart();
      }

      function showWallet() {
        const wallet = definitions.get(select.value);
        name.value = wallet?.name || '';
        account.value = wallet?.account || '';
        memberRows = (wallet?.portfolios || []).map(row => ({...row}));
        error.textContent = wallet && !account.value ? 'La cuenta guardada ya no está disponible.' : '';
        status.textContent = '';
        renderMembers();
      }

      async function readPortfolios(node, scope) {
        const url = '/api/nodes/' + encodeURIComponent(node.id) + '/portfolios?scope=' + scope;
        const data = await request(url);
        if (data.node?.broker) brokers.set(node.id, data.node.broker);
        return (data.portfolios || []).map(row => ({
          node_id: node.id, scope, portfolio_id: Number(row.id), name: row.alias || row.name || '',
          created_on: String(row.created_at || '').slice(0, 10), added_on: '',
        }));
      }

      async function loadPortfolios(nodes) {
        picker.replaceChildren(new Option('Cargando portafolios…', ''));
        const scopes = ['full_history', 'monthly', 'grid'];
        const results = await Promise.allSettled(nodes.flatMap(node => scopes.map(scope => readPortfolios(node, scope))));
        const loaded = results.filter(result => result.status === 'fulfilled');
        const partial = loaded.length !== results.length;
        available = loaded.flatMap(result => result.value)
          .sort((a, b) => portfolioLabel(a).localeCompare(portfolioLabel(b), 'es'));
        const empty = partial ? 'Portafolios no disponibles' : 'Sin portafolios guardados';
        const prompt = partial ? 'Selecciona un portafolio (lista parcial)' : 'Selecciona un portafolio';
        picker.replaceChildren(new Option(available.length ? prompt : empty, ''),
          ...available.map((row, index) => new Option(portfolioLabel(row), String(index))));
        picker.disabled = !available.length;
        renderMembers();
      }

      function addMember() {
        const row = {...available[picker.value]};
        if (memberRows.some(member => member.node_id === row.node_id &&
            member.scope === row.scope && member.portfolio_id === row.portfolio_id)) {
          error.textContent = 'Ese portafolio ya está en la cartera.';
          return;
        }
        error.textContent = '';
        memberRows.push(row);
        renderMembers();
      }

      async function saveWallet(event) {
        event.preventDefault();
        error.textContent = '';
        status.textContent = '';
        if (!memberRows.length) {
          error.textContent = 'Añade al menos un portafolio a la cartera.';
          picker.focus();
          return;
        }
        fields.disabled = select.disabled = true;
        try {
          const wallet = await request(path, {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({id: select.value, name: name.value, account: account.value, portfolios: memberRows}),
          });
          definitions.set(wallet.id, wallet);
          showWalletOptions(wallet.id);
          showWallet();
          status.textContent = 'Cartera guardada.';
        } catch (failure) {
          error.textContent = failure.message;
        } finally {
          fields.disabled = select.disabled = false;
        }
      }

      async function initialize() {
        try {
          const data = await request(path);
          definitions = new Map(data.wallets.map(row => [row.id, row]));
          auditLogins = data.audit_logins;
          account.replaceChildren(new Option(data.accounts.length ? 'Selecciona una cuenta real' : 'Sin cuentas configuradas', ''),
            ...data.accounts.map(row => new Option(row.login + ' · ' + row.server, row.key)));
          showWalletOptions(data.wallets[0]?.id);
          showWallet();
          fields.disabled = select.disabled = false;
          await loadPortfolios(data.nodes);
        } catch (failure) {
          error.textContent = failure.message;
        }
      }
      select.addEventListener('change', showWallet);
      picker.addEventListener('change', () => { add.disabled = !picker.value; });
      add.addEventListener('click', addMember);
      byId('wallet-form').addEventListener('submit', saveWallet);
      initialize();
    })();
  </script>
</body>
</html>
"""
