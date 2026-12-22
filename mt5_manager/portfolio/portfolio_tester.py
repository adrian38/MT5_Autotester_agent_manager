"""El probador: estrategias apartadas para probarlas antes de pasarlas a real.

Petición del usuario (2026-12-22): desde la tabla del detalle UBS, «Probar»
aparta una estrategia en una pantalla propia, en tablas por portafolio (por su
alias). Desde ahí se exporta su `.set` con el nombre de la estrategia —el del
fichero sin `.set`— en `EA_Comment`, para reconocer sus operaciones.

- La lista es del manager, no de un agente: vive junto a la configuración de
  la auditoría (`strategy_tester.json`), así que no toca ninguna memoria UBS.
- Lo que se guarda lo lee el servidor del portafolio guardado; la pantalla
  sólo dice qué portafolio y qué `set_path`.
- La exportación sólo cambia `EA_Comment`. El lote no se toca, igual que en
  la exportación del portafolio: la tabla enseña el del portafolio.
"""
from __future__ import annotations

import threading
import uuid
from pathlib import Path, PureWindowsPath
from typing import Any

from ..common import load_json, safe_int, save_json, utc_now
from ..guided_batches import set_text

TESTER_FILE = "strategy_tester.json"
COMMENT_KEY = "EA_Comment"


class StrategyTesterStore:
    """Las estrategias apartadas, por nodo, en un JSON del manager."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.lock = threading.Lock()

    def _read(self) -> dict[str, list[dict[str, Any]]]:
        if not self.path.is_file():
            return {}
        stored = load_json(self.path)
        return {str(node): [dict(row) for row in rows if isinstance(row, dict)]
                for node, rows in stored.items() if isinstance(rows, list)}

    def items(self, node_id: str) -> list[dict[str, Any]]:
        with self.lock:
            return self._read().get(node_id, [])

    def get(self, node_id: str, entry_id: str) -> dict[str, Any]:
        found = next((row for row in self.items(node_id) if row.get("id") == entry_id), None)
        if found is None:
            raise KeyError("Esa estrategia ya no está en el probador")
        return found

    def add(self, node_id: str, entry: dict[str, Any]) -> dict[str, Any]:
        """Aparta la estrategia; si ya estaba de ese portafolio, la devuelve."""
        with self.lock:
            stored = self._read()
            rows = stored.setdefault(node_id, [])
            same = next((row for row in rows if row.get("portfolio_id") == entry["portfolio_id"]
                         and row.get("set_path") == entry["set_path"]), None)
            if same is not None:
                return {**same, "already": True}
            saved = {"id": uuid.uuid4().hex[:12], "added_at": utc_now(), **entry}
            rows.append(saved)
            save_json(self.path, stored)
            return saved

    def remove(self, node_id: str, entry_id: str) -> None:
        with self.lock:
            stored = self._read()
            rows = stored.get(node_id, [])
            kept = [row for row in rows if row.get("id") != entry_id]
            if len(kept) == len(rows):
                raise KeyError("Esa estrategia ya no está en el probador")
            stored[node_id] = kept
            save_json(self.path, stored)


def tester_entry(portfolio: dict[str, Any], set_path: str) -> dict[str, Any]:
    """Lo que se aparta de un miembro del portafolio guardado."""
    member = next((row for row in portfolio.get("members") or []
                   if str(row.get("set_path") or row.get("set_id") or "") == set_path), None)
    if member is None:
        raise ValueError("Esa estrategia no está en el portafolio guardado")
    portfolio_id = safe_int(portfolio.get("id"), 0)
    return {
        "portfolio_id": portfolio_id,
        "portfolio_alias": str(portfolio.get("alias") or ""),
        "portfolio_name": str(portfolio.get("name") or ""),
        "set_path": set_path,
        "set_name": PureWindowsPath(set_path.replace("/", "\\")).name,
        "candidate_id": str(member.get("candidate_id") or ""),
        "symbol": str(member.get("symbol") or ""),
        "timeframe": str(member.get("timeframe") or ""),
        "variant": str(member.get("variant_label") or member.get("variant_key") or ""),
        "lot": float(member.get("lot") or 0),
    }


def strategy_name(set_name: str) -> str:
    """El nombre de la estrategia: el del fichero sin `.set`."""
    return set_name[:-4] if set_name.lower().endswith(".set") else set_name


def with_strategy_comment(raw: bytes, name: str) -> bytes:
    """El mismo `.set` con `EA_Comment=<name>`, en su misma codificación.

    Conserva lo que haya tras `||` (rango de optimización) y los saltos de
    línea. Un `.set` sin `EA_Comment` lo recibe al final.
    """
    text = set_text(raw)
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(newline)
    found = False
    for index, line in enumerate(lines):
        key, separator, value = line.partition("=")
        if separator and key.strip().casefold() == COMMENT_KEY.casefold():
            rest = value.split("||", 1)
            lines[index] = f"{key}={name}" + (f"||{rest[1]}" if len(rest) > 1 else "")
            found = True
    if not found:
        at = len(lines) - 1 if lines and lines[-1] == "" else len(lines)
        lines.insert(at, f"{COMMENT_KEY}={name}")
    updated = newline.join(lines)
    if raw.startswith(b"\xff\xfe"):
        return b"\xff\xfe" + updated.encode("utf-16-le")
    if raw.startswith(b"\xfe\xff"):
        return b"\xfe\xff" + updated.encode("utf-16-be")
    if raw.startswith(b"\xef\xbb\xbf"):
        return b"\xef\xbb\xbf" + updated.encode("utf-8")
    try:
        raw.decode("utf-8")
        return updated.encode("utf-8")
    except UnicodeDecodeError:
        return updated.encode("cp1252", errors="replace")
