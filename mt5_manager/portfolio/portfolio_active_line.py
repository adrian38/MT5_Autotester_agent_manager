"""Qué estrategias de un portafolio opera ya su línea en el auditor.

Petición del usuario (2026-12-22): en el detalle de un portafolio, en verde las
estrategias que también lleva el portafolio de su misma línea —arreglos y
mejoras— que el auditor tiene activo, y en amarillo las que ése no lleva, las
nuevas. Va por estrategia, no por lote: un lote cambiado sigue en verde.

- «Activo en el auditor» es el uso marcado como real o el seleccionado; un uso
  sólo guardado no cuenta. De un paquete vale la variante del uso.
- La línea es la familia de `portfolio_shared._superseded`, que une por el
  linaje guardado también a través de eslabones borrados.
- La misma estrategia es el mismo fichero o la misma huella del `.set`
  (`strategy_signature`, que no cuenta `EA_Comment`, `OnlyUp` ni el magic).
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..common import safe_int
from .portfolio_manual_reports import market_fields_for_set
from .portfolio_saved import _saved_member_rows, _stored_metrics
from .portfolio_schema import _table_exists, packed_rows
from .portfolio_shared import _superseded, member_file, strategy_signature

if TYPE_CHECKING:
    from .portfolio_source import PortfolioSource


def audited_portfolios(state: dict[str, Any]) -> list[tuple[int, str]]:
    """Los portafolios que el auditor opera o tiene seleccionados, con su variante."""
    profiles = state.get("profiles") or {}
    selected = set(state.get("selected_audit_ids") or [])
    return list(dict.fromkeys(
        (safe_int(profile.get("portfolio_id"), 0), str(profile.get("portfolio_type") or ""))
        for audit_id, profile in profiles.items()
        if (profile.get("live_trading") or audit_id in selected)
        and safe_int(profile.get("portfolio_id"), 0) > 0
    ))


def _families(rows: list[Any]) -> dict[int, int]:
    """Cada portafolio, con el último creado de su línea como nombre de familia."""
    superseded = _superseded({row["id"]: _stored_metrics(row).get("inputs") or {} for row in rows})
    return {row["id"]: superseded.get(row["id"], row["id"]) for row in rows}


def _identity(source: "PortfolioSource", metrics: dict[str, Any], member: dict[str, Any]) -> tuple[str, str]:
    set_path = member.get("set_path") or member.get("set_id")
    path = member_file(source, set_path)
    expert = str(market_fields_for_set(metrics, set_path).get("market_expert", "") or "")
    return source._path_key(path), strategy_signature(path, member.get("symbol"), member.get("timeframe"), expert)


def _active_strategies(
    source: "PortfolioSource", rows: dict[int, Any], active: list[tuple[int, str]],
) -> tuple[set[str], set[str]]:
    """Ficheros y huellas de las estrategias de los portafolios activos."""
    files: set[str] = set()
    signatures: set[str] = set()
    with source.connect() as conn:
        for portfolio_id, variant in active:
            row = rows[portfolio_id]
            bundle = str(row.get("portfolio_type") or "") == "bundle"
            metrics = _stored_metrics(row)
            for member in _saved_member_rows(conn, portfolio_id):
                if bundle and variant and str(member.get("variant_key") or "") != variant:
                    continue
                file_key, signature = _identity(source, metrics, member)
                files.add(file_key)
                signatures.add(signature)
    signatures.discard("")
    return files, signatures


def mark_active_line(source: "PortfolioSource", portfolio: dict[str, Any], state: dict[str, Any]) -> None:
    """Pone `active_line` = `kept` o `new` en cada miembro, si su línea está activa."""
    portfolio_id = safe_int(portfolio.get("id"), 0)
    with source.connect() as conn:
        rows = packed_rows(
            conn, "portfolios", ("id", "portfolio_type", "metrics_json"), "order by id",
        ) if _table_exists(conn, "portfolios") else []
    families = _families(rows)
    family = families.get(portfolio_id, portfolio_id)
    active = [
        (active_id, variant) for active_id, variant in audited_portfolios(state)
        if active_id in families and families[active_id] == family
    ]
    if not active:
        return
    files, signatures = _active_strategies(source, {row["id"]: row for row in rows}, active)
    metrics = portfolio.get("metrics") or {}
    for member in portfolio.get("members") or []:
        file_key, signature = _identity(source, metrics, member)
        kept = file_key in files or (signature and signature in signatures)
        member["active_line"] = "kept" if kept else "new"
    portfolio["active_line_portfolio_ids"] = sorted({active_id for active_id, _variant in active})
