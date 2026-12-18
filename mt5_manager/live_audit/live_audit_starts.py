"""Fechas de inicio de los sets manuales al analizar o reconstruir una auditoría."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

from ..common import safe_int
from ..manager import manager_http
from ..portfolio.portfolio_manual_reports import read_manual_audit_starts
from ..portfolio.portfolio_source import PortfolioSource


def has_manual_members(payload: dict[str, Any]) -> bool:
    return any(
        str(member.get("candidate_id") or "").startswith("manual:")
        for member in payload.get("selected_members") or []
    )


def current_starts(node: dict[str, Any], audit: dict[str, Any]) -> dict[str, str] | None:
    payload = audit.get("last_payload") or {}
    result = audit.get("last_result") or {}
    if not node or not (has_manual_members(payload) or (result.get("analysis") or {}).get("manual_portfolio")):
        return None
    portfolio_id = safe_int((payload.get("request") or {}).get("portfolio_id") or result.get("portfolio_id"), 0)
    if not portfolio_id:
        return None
    try:
        if node.get("portfolio_project_dir"):
            with PortfolioSource(node).connect() as conn:
                return read_manual_audit_starts(conn, portfolio_id)
        if not node.get("url"):
            return None
        status, value = manager_http.node_request(
            node, "GET", f"/api/v1/portfolios/{portfolio_id}?scope=full_history", timeout=10,
        )
        if status != 200 or not isinstance(value, dict):
            return None
        portfolio = value.get("portfolio") or {}
        dates = ((portfolio.get("metrics") or {}).get("inputs") or {}).get("manual_audit_starts") or {}
        return {member["set_path"]: dates.get(member["set_path"], "") for member in portfolio.get("members") or []}
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
        return None


def apply_starts(payload: dict[str, Any], dates: dict[str, str]) -> dict[str, Any]:
    return {**payload, "selected_members": [
        {**member, "audit_started_on": dates[member["set_path"]]}
        if member.get("set_path") in dates else member
        for member in payload.get("selected_members") or []
    ]}


def starts_revision(dates: dict[str, str]) -> str:
    active = {path: stamp for path, stamp in dates.items() if stamp}
    return hashlib.sha256(json.dumps(active, sort_keys=True).encode()).hexdigest() if active else ""


def starts_evidence(payload: dict[str, Any], dates: dict[str, str] | None) -> dict[str, Any]:
    if not has_manual_members(payload):
        return {}
    if dates is None:
        dates = {
            member["set_path"]: member["audit_started_on"] for member in payload.get("selected_members") or []
            if member.get("set_path") and member.get("audit_started_on")
        }
    return {"manual_portfolio": True, "manual_audit_starts_revision": starts_revision(dates)}
