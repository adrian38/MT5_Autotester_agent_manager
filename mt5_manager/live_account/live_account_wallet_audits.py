"""Evidencia de pertenencia a partir del cuadre archivado de una auditoría."""
from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from typing import Any

from ..live_audit.live_audit_archive import LiveAuditArchive
from ..live_audit.live_audit_comment_links import comment_key
from .live_account_archive import identity
from .live_account_series import as_utc

Ticket = tuple[str, str]


def ticket_of(row: dict[str, Any]) -> Ticket | None:
    position, opened = str(row.get("position_id") or ""), row.get("open_time")
    if not position or not opened:
        return None
    try:
        return position, as_utc(datetime.fromisoformat(opened)).isoformat()
    except (TypeError, ValueError):
        return None


def _verdicts(detail: dict[str, Any]) -> dict[Ticket, tuple[dict[str, Any], bool]]:
    found = {}
    for key in ("operation_comparisons", "unmatched_real_operations", "discarded_real_operations"):
        for row in detail.get(key) or []:
            real = row.get("real") or {}
            ticket = ticket_of(real)
            if ticket is None:
                continue
            attribution = row.get("attribution") or {}
            counted = not attribution.get("excluded") and (
                key == "operation_comparisons"
                or key == "unmatched_real_operations" and bool(attribution.get("strategy"))
            )
            # Un rechazo explícito del cuadre prevalece sobre una pareja vieja.
            if ticket not in found or counted or attribution.get("excluded") or key == "discarded_real_operations":
                found[ticket] = (real, counted)
    return found


@lru_cache(maxsize=256)
def _evidence(
    archive: LiveAuditArchive, node_id: str, audit_id: str, execution_id: str,
    file: str, revision: str, login: str, host: str, raw_available: bool,
) -> tuple[tuple[str, str], dict[Ticket, tuple[dict[str, Any], bool]]]:
    if raw_available:
        raw = archive.raw_payload(node_id, audit_id, execution_id) or {}
        account = raw.get("account") or {}
        login, host = account.get("login"), account.get("server")
    account_identity = identity(login, host)
    return account_identity, _verdicts(archive.detail(node_id, {"file": file})) if all(account_identity) else {}


def _decisions(
    archive: LiveAuditArchive, audit: dict[str, Any],
    entries: list[dict[str, Any]], wanted: tuple[str, str],
) -> tuple[dict[Ticket, tuple[dict[str, Any], bool]], dict[str, Any]]:
    decisions = {}
    latest = {}
    for entry in sorted(entries, key=lambda row: row.get("executed_at") or ""):
        if entry.get("audit_key") != audit["audit_id"] or entry.get("portfolio_id") != audit["portfolio_id"]:
            continue
        node_id, audit_id, execution_id = audit["node_id"], audit["audit_id"], entry["execution_id"]
        login, host = identity(entry.get("source_login"), entry.get("source_server"))
        raw_available = not (login and host) and archive.has_raw(node_id, audit_id, execution_id)
        account, rows = _evidence(
            archive, node_id, audit_id, execution_id,
            entry["file"], str(entry.get("analysis_revision") or ""),
            login, host, raw_available,
        )
        if account == wanted:
            for ticket, (row, counted) in rows.items():
                previous = decisions.get(ticket)
                chosen = previous[0] if previous and previous[0].get("close_time") and not row.get("close_time") else row
                decisions[ticket] = (chosen, counted)
            latest = entry
    return decisions, latest


def audit_operations(
    archive: LiveAuditArchive, account: dict[str, Any],
) -> tuple[dict[Ticket, str], dict[str, Any]]:
    """Reúne los tickets verificados de la cuenta y resuelve las coincidencias."""
    wanted = identity(account["login"], account["server"])
    claims: dict[Ticket, dict[int, set[str]]] = {}
    closed: dict[Ticket, dict[str, Any]] = {}
    indexes = {}
    latest: dict[str, Any] = {}
    for audit in account["audits"]:
        node_id = audit["node_id"]
        if node_id not in indexes:
            indexes[node_id] = archive.index(node_id)
        decisions, entry = _decisions(archive, audit, indexes[node_id], wanted)
        if (entry.get("executed_at") or "") > (latest.get("executed_at") or ""):
            latest = entry
        for ticket, (row, counted) in decisions.items():
            if row.get("close_time") and row.get("profit") is not None:
                closed[ticket] = row
            if counted and comment_key(row.get("comment")) not in audit["excluded_comments"]:
                priority = int(audit["active"])
                claims.setdefault(ticket, {}).setdefault(priority, set()).add(audit["portfolio_key"])
    owners = {}
    for ticket, candidates in claims.items():
        preferred = candidates[max(candidates)]
        if len(preferred) == 1:
            owners[ticket] = next(iter(preferred))
    return owners, {
        "closed": sorted(closed.values(), key=lambda row: row["close_time"]),
        "updated_at": latest.get("executed_at", ""), "currency": latest.get("currency", ""),
    }
