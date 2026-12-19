"""Carteras comerciales y atribución por comentario de apertura."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..common import load_json, safe_int, save_json
from ..live_audit.live_audit_comment_links import comment_key
from ..live_audit.live_audit_watch import live_audit_ids
from ..portfolio.portfolio_scope import normalize_portfolio_scope
from . import live_account_alternate
from .live_account_archive import account_key, identity
from .live_account_wallet_audits import Ticket, audit_operations, ticket_of
from .live_account_wallet_curves import closed_trade, wallet_curves

PAGE_SIZE = 50
UNASSIGNED = "unassigned"


def _portfolio_key(row: dict[str, Any]) -> str:
    return f"{row['node_id']}/{row['scope']}/{row['portfolio_id']}"


def _register(accounts: dict[str, Any], row: dict[str, Any], source: tuple[str, str]) -> dict[str, Any]:
    login, host = identity(row["login"], row["server"])
    key = f"{login}@{host}"
    account = accounts.setdefault(key, {
        "key": key, "login": row["login"], "server": row["server"],
        "sources": [], "portfolios": {}, "audits": [],
    })
    if source not in account["sources"]:
        account["sources"].append(source)
    return account


def _register_audit(
    server: Any, account: dict[str, Any], node_id: str, audit_id: str,
    profile: dict[str, Any], active: bool,
) -> None:
    portfolio_id = safe_int(profile.get("portfolio_id"))
    if not portfolio_id:
        return
    expected = server.live_accounts.read_expectation(node_id, portfolio_id)
    item = {
        "node_id": node_id, "scope": "full_history", "portfolio_id": portfolio_id,
        "name": str(profile.get("deployment_name") or expected.get("portfolio_name") or ""),
        "active_audit": active,
    }
    key = _portfolio_key(item)
    existing = account["portfolios"].get(key)
    if not existing or active and not existing["active_audit"]:
        account["portfolios"][key] = item
    account["audits"].append({
        **item, "audit_id": audit_id, "active": active, "portfolio_key": key,
        "excluded_comments": {comment_key(value) for value in profile.get("non_counting_comments") or []},
    })


def inventory(server: Any) -> dict[str, dict[str, Any]]:
    """Una cuenta por login y servidor, aunque figure en varios nodos."""
    accounts: dict[str, dict[str, Any]] = {}
    for node in server.nodes:
        node_id = str(node["id"])
        state = server.live_audit_settings.state(node_id)
        active = live_audit_ids(state)
        for audit_id, profile in (state.get("profiles") or {}).items():
            login, host = (str(profile.get(field) or "").strip() for field in ("source_login", "source_server"))
            if not login or not host or not safe_int(profile.get("portfolio_id")):
                continue
            row = {"login": login, "server": host, "account_key": account_key(login, host)}
            source = (node_id, row["account_key"])
            account = _register(accounts, row, source)
            _register_audit(server, account, node_id, audit_id, profile, audit_id in active)
            if audit_id in active:
                actual = live_account_alternate.source_identity(server, node_id, row)
                if actual.get("configured") and all(identity(actual["login"], actual["server"])):
                    _register(accounts, actual, source)
    return accounts


def catalog(server: Any) -> dict[str, Any]:
    accounts = inventory(server)
    return {
        "accounts": [
            {"key": row["key"], "login": row["login"], "server": row["server"],
             "names": sorted({item["name"] for item in row["portfolios"].values() if item["name"]})}
            for row in sorted(accounts.values(), key=lambda row: (
                not any(audit["active"] for audit in row["audits"]), row["server"], row["login"],
            ))
        ],
        "nodes": [
            {"id": node["id"], "name": node.get("name") or node["id"]}
            for node in server.nodes
        ],
    }


def audit_accounts(accounts: dict[str, Any]) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for account, row in accounts.items():
        for key in row["portfolios"]:
            result.setdefault(key, set()).add(account)
    return result


def needs_copy_comment(
    portfolio: dict[str, Any], account: str, audited: dict[str, set[str]], *, has_remainder: bool = False,
) -> bool:
    if has_remainder and not portfolio.get("receives_remainder"):
        return True
    sources = audited.get(_portfolio_key(portfolio), set())
    return bool(sources) and account not in sources


def _account(server: Any, key: str) -> dict[str, Any]:
    account = inventory(server).get(key)
    if account is None:
        raise KeyError("La cuenta comercial ya no está disponible en Carteras")
    return account


def _settings(server: Any) -> dict[str, Any]:
    path = server.live_accounts.directory / "wallets.json"
    return load_json(path) if path.is_file() else {}


def save_rule(server: Any, key: str, changes: dict[str, Any]) -> None:
    _account(server, key)
    comment = str(changes.get("comment") or "").strip()
    if not comment or len(comment) > 250:
        raise ValueError("Introduce un comentario de apertura de hasta 250 caracteres")
    normalized = comment_key(comment)
    remove = changes.get("remove") is True
    if not remove:
        node_id = str(changes.get("node_id") or "")
        portfolio_id = safe_int(changes.get("portfolio_id"))
        name = str(changes.get("name") or "").strip()
        if not any(node["id"] == node_id for node in server.nodes) or portfolio_id < 1:
            raise ValueError("Selecciona un portafolio guardado")
        rule = {
            "comment": comment, "node_id": node_id, "portfolio_id": portfolio_id,
            "scope": normalize_portfolio_scope(changes.get("scope")), "name": name[:240],
        }
    archive = server.live_accounts
    with archive.lock:
        settings = _settings(server)
        rules = settings.setdefault(key, {})
        if remove:
            rules.pop(normalized, None)
        else:
            current = rules.get(normalized)
            if current and _portfolio_key(current) != _portfolio_key(rule):
                raise ValueError("Ese comentario ya está asociado a otro portafolio de esta cuenta")
            rules[normalized] = rule
        save_json(archive.directory / "wallets.json", settings)


def _account_record(server: Any, account: dict[str, Any]) -> dict[str, Any]:
    """Escoge una sola lectura de la cuenta comercial, aunque la lean dos nodos."""
    records = (server.live_accounts.read(node, key) for node, key in account["sources"])
    wanted = identity(account["login"], account["server"])
    return max(
        (row for row in records if identity(row.get("login"), row.get("server")) == wanted),
        key=lambda row: (bool(row.get("operations")), row.get("updated_at") or ""),
        default={},
    )


def _groups(account: dict[str, Any], rules: dict[str, Any]) -> dict[str, Any]:
    groups = {
        key: {**item, "key": key, "comments": [], "closed": 0, "open": 0, "net": 0.0}
        for key, item in account["portfolios"].items()
    }
    for rule in rules.values():
        key = _portfolio_key(rule)
        group = groups.setdefault(key, {
            **rule, "key": key, "comments": [], "closed": 0, "open": 0, "net": 0.0,
        })
        group["name"] = rule["name"] or group["name"]
        group["comments"].append(rule["comment"])
    for audit in sorted(account["audits"], key=lambda row: not row["active"]):
        groups[audit["portfolio_key"]].setdefault("audits", []).append({
            "id": audit["audit_id"], "active": audit["active"],
        })
    groups[UNASSIGNED] = {
        "key": UNASSIGNED, "name": "Sin asignar", "comments": [],
        "closed": 0, "open": 0, "net": 0.0,
    }
    return groups


def _operation_history(
    server: Any, account: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[Ticket, str], str]:
    record = _account_record(server, account)
    history = record.get("operations") or {}
    audit_owners, archived = audit_operations(server.live_audit_archive, account)
    data_source = "snapshot" if history else "audit" if archived["closed"] else ""
    if data_source == "audit":
        history = record = archived
    return history, record, audit_owners, data_source


def _owner(
    row: dict[str, Any], owners: dict[str, str], audit_owners: dict[Ticket, str],
) -> tuple[str, str]:
    explicit = owners.get(comment_key(row.get("comment")))
    if explicit:
        return explicit, "comment"
    ticket = ticket_of(row)
    audited = audit_owners.get(ticket) if ticket is not None else None
    return (audited, "audit") if audited else (UNASSIGNED, "")


def wallet_summary(server: Any, wallet: dict[str, Any]) -> dict[str, Any]:
    """Se calcula entero en cada petición, con la definición guardada en ese momento."""
    calculated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    accounts = inventory(server)
    account = accounts.get(wallet["account"])
    if account is None:
        raise KeyError("La cuenta de esta cartera ya no está disponible")
    audited = audit_accounts(accounts)
    remainder = next(
        (_portfolio_key(member) for member in wallet["portfolios"] if member.get("receives_remainder")),
        "",
    )
    groups = {}
    owners = {}
    for member in wallet["portfolios"]:
        key = _portfolio_key(member)
        comment = comment_key(member.get("copy_comment"))
        missing = not comment and needs_copy_comment(member, account["key"], audited, has_remainder=bool(remainder))
        groups[key] = {
            **member, "key": key, "net": 0.0, "missing_comment": missing,
        }
        if comment:
            owners[comment] = key
    if any(group["missing_comment"] for group in groups.values()):
        return {
            "currency": "", "source": "", "updated_at": "", "net": None, "pending_comments": True,
            "calculated_at": calculated_at,
            "portfolios": [{**group, "net": None} for group in groups.values()],
        }
    history, record, audit_owners, source = _operation_history(server, account)
    trades = {key: [] for key in groups}
    for row in history.get("closed", []):
        if remainder:
            key = owners.get(comment_key(row.get("comment")), remainder)
        else:
            key, _ = _owner(row, owners, audit_owners)
        group = groups.get(key)
        # La fecha de incorporación se aplica a la apertura, incluso si se cerró después.
        if group and str(row.get("open_time") or "")[:10] >= group["start_on"]:
            group["net"] += row.get("profit", 0.0)
            trade = closed_trade(row)
            if trade is not None:
                trades[key].append(trade)
    curves = wallet_curves(trades, {key: group["name"] or f"#{group['portfolio_id']}" for key, group in groups.items()})
    for key, group in groups.items():
        group["drawdown"] = curves["portfolios"][key]["drawdown"]
        group["current_drawdown"] = curves["portfolios"][key]["current_drawdown"]
    return {
        "currency": record.get("currency", ""), "source": source, "updated_at": record.get("updated_at", ""),
        "net": sum(group["net"] for group in groups.values()), "pending_comments": False,
        "calculated_at": calculated_at, "portfolios": list(groups.values()), "curves": curves,
    }


def detail(server: Any, key: str, selected: str, page: int) -> dict[str, Any]:
    account = _account(server, key)
    rules = _settings(server).get(key, {})
    groups = _groups(account, rules)
    if selected not in groups:
        selected = ""
    history, record, audit_owners, data_source = _operation_history(server, account)
    owners = {comment: _portfolio_key(rule) for comment, rule in rules.items()}
    start = max(0, page - 1) * PAGE_SIZE
    rows = []
    matched = 0
    for status in ("open", "closed"):
        for row in reversed(history.get(status, [])):
            owner, attribution = _owner(row, owners, audit_owners)
            group = groups[owner]
            group[status] += 1
            group["net"] += row.get("profit", 0.0)
            if selected and selected != owner:
                continue
            if start <= matched < start + PAGE_SIZE:
                rows.append({**row, "portfolio": owner, "status": status, "attribution": attribution})
            matched += 1
    return {
        "currency": record.get("currency", ""), "updated_at": record.get("updated_at", ""),
        "available": bool(data_source), "source": data_source,
        "open_available": history.get("open_available", False),
        "groups": sorted(groups.values(), key=lambda row: (
            row["key"] == UNASSIGNED, not row.get("active_audit"), not row.get("audits"),
        )),
        "operations": rows,
        "total": matched, "page_size": PAGE_SIZE,
    }
