"""Las carteras mejoradas que guarda el usuario desde Mejorar, y su último formulario.

Una mejora guardada es un reparto de lotes con nombre: no toca Estrategias ni
el lote que opera la cuenta. Vive en `live_accounts/wallet_lot_proposals.json`,
al lado de las correcciones de Estrategias, por cartera:

    {"<cartera>": {"settings": {...}, "proposals": [{"id", "name", "lots", ...}]}}

Los lotes van por `portafolio|candidato`, la misma clave con la que
`live_account_wallet_history.with_lots` los pone encima de Estrategias.
"""
from __future__ import annotations

from typing import Any
from uuid import uuid4

from ..common import load_json, save_json, utc_now

PROPOSALS_FILE = "wallet_lot_proposals.json"
NAME_LIMIT = 80


def _path(server: Any):
    return server.live_accounts.directory / PROPOSALS_FILE


def _read(server: Any) -> dict[str, Any]:
    path = _path(server)
    return load_json(path) if path.is_file() else {}


def proposals(server: Any, wallet_id: str) -> list[dict[str, Any]]:
    """Las guardadas de una cartera, la más reciente primero."""
    rows = _read(server).get(wallet_id, {}).get("proposals", [])
    return sorted(rows, key=lambda row: row.get("created_at") or "", reverse=True)


def proposal(server: Any, wallet_id: str, proposal_id: str) -> dict[str, Any]:
    found = next((row for row in proposals(server, wallet_id) if row.get("id") == proposal_id), None)
    if found is None:
        raise KeyError("La cartera mejorada ya no existe")
    return found


def settings(server: Any, wallet_id: str) -> dict[str, Any]:
    return dict(_read(server).get(wallet_id, {}).get("settings") or {})


def remember_settings(server: Any, wallet_id: str, value: dict[str, Any]) -> None:
    with server.live_accounts.lock:
        stored = _read(server)
        stored.setdefault(wallet_id, {})["settings"] = value
        save_json(_path(server), stored)


def save(server: Any, wallet_id: str, entry: dict[str, Any]) -> dict[str, Any]:
    name = " ".join(str(entry.get("name") or "").split())[:NAME_LIMIT]
    if not name:
        raise ValueError("Ponle un nombre a la cartera mejorada.")
    with server.live_accounts.lock:
        stored = _read(server)
        rows = stored.setdefault(wallet_id, {}).setdefault("proposals", [])
        if any(str(row.get("name") or "").casefold() == name.casefold() for row in rows):
            raise ValueError(f"Ya hay una cartera mejorada que se llama «{name}».")
        saved = {**entry, "id": uuid4().hex, "name": name, "created_at": utc_now()}
        rows.append(saved)
        save_json(_path(server), stored)
    return saved


def delete(server: Any, wallet_id: str, proposal_id: str) -> None:
    with server.live_accounts.lock:
        stored = _read(server)
        rows = stored.get(wallet_id, {}).get("proposals", [])
        kept = [row for row in rows if row.get("id") != proposal_id]
        if len(kept) == len(rows):
            raise KeyError("La cartera mejorada ya no existe")
        stored[wallet_id]["proposals"] = kept
        save_json(_path(server), stored)


def summary(row: dict[str, Any]) -> dict[str, Any]:
    """Lo que lista la pantalla, sin el reparto entero."""
    return {key: row.get(key) for key in (
        "id", "name", "created_at", "settings", "net", "drawdown", "baseline", "changed", "complete",
    )}
