"""El último lote leído en real de cada estrategia de una cartera.

Sale de los cuadres archivados de la auditoría de cada portafolio, que es lo
único que sabe a qué estrategia pertenece cada operación real: el sondeo de
la cuenta trae las posiciones, pero no su estrategia. De cada estrategia se
toma el volumen de la operación real más reciente por apertura, esté cerrada
o abierta todavía, buscando en todas las ejecuciones guardadas de esa
auditoría y no sólo en la última, que cubre un periodo corto y deja sin lote
a la estrategia que no operó esa semana.

La auditoría lee **su** cuenta, que no tiene por qué ser la de la cartera: un
portafolio copiado desde otro bróker se audita en su cuenta de origen. Por
eso cada portafolio dice en qué cuenta se leyó el lote.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..common import safe_int
from ..live_audit.live_audit_archive import LiveAuditArchive
from .live_account_archive import identity

Reading = tuple[str, float, str]
"""`(apertura, lote, símbolo)` de una operación real."""


def _moment(entry: dict[str, Any]) -> str:
    return str(entry.get("completed_at") or entry.get("executed_at") or "")


def _executions(archive: LiveAuditArchive, member: dict[str, Any]) -> list[dict[str, Any]]:
    """Las ejecuciones de la auditoría vigente del portafolio, de vieja a nueva.

    La vigente es la de la ejecución más reciente. Las de otra auditoría o de
    otra cuenta no se mezclan: el lote de otra cuenta es otro lote.
    """
    portfolio_id = safe_int(member.get("portfolio_id"))
    found = sorted(
        (row for row in archive.index(str(member["node_id"]))
         if safe_int(row.get("portfolio_id")) == portfolio_id),
        key=_moment,
    )
    if not found:
        return []
    latest = found[-1]
    account = identity(latest.get("source_login"), latest.get("source_server"))
    return [
        row for row in found
        if row.get("audit_key") == latest.get("audit_key")
        and identity(row.get("source_login"), row.get("source_server")) == account
    ]


def _attributed(detail: dict[str, Any]):
    """`(estrategia, operación real)` de cada real que el cuadre atribuye."""
    for row in detail.get("operation_comparisons") or []:
        real = row.get("real") or row.get("real_position_still_open") or {}
        if not (row.get("attribution") or {}).get("excluded"):
            yield str(row.get("strategy") or ""), real
    for row in detail.get("unmatched_real_operations") or []:
        attribution = row.get("attribution") or {}
        if not attribution.get("excluded"):
            yield str(attribution.get("strategy") or ""), row.get("real") or {}


def _reading(real: dict[str, Any]) -> Reading | None:
    opened = str(real.get("open_time") or "")
    try:
        lot = float(real.get("volume") or 0.0)
    except (TypeError, ValueError):
        return None
    return (opened, lot, str(real.get("symbol") or "")) if opened and lot > 0 else None


def latest_lots(archive: LiveAuditArchive, node_id: str, executions: list[dict[str, Any]]) -> dict[str, Reading]:
    """La operación real más reciente de cada estrategia en esas ejecuciones."""
    found: dict[str, Reading] = {}
    for entry in executions:
        for strategy, real in _attributed(archive.detail(node_id, entry)):
            reading = _reading(real)
            if strategy and reading and (strategy not in found or reading[0] > found[strategy][0]):
                found[strategy] = reading
    return found


def _strategy_name(set_name: str, candidate: str) -> str:
    name = set_name or candidate
    return name[:-4] if name.casefold().endswith(".set") else name


def _strategies(latest: dict[str, Any], lots: dict[str, Reading]) -> list[dict[str, Any]]:
    """Las estrategias de la última ejecución, que es la composición vigente."""
    rows = []
    for composite in latest.get("strategies") or []:
        candidate, _, set_name = str(composite).partition("|")
        reading = lots.get(candidate)
        rows.append({
            "candidate_id": candidate, "name": _strategy_name(set_name, candidate),
            "lot": reading[1] if reading else None,
            "opened_at": reading[0] if reading else "",
            "symbol": reading[2] if reading else "",
        })
    return sorted(rows, key=lambda row: row["name"].casefold())


def portfolio_lots(archive: LiveAuditArchive, member: dict[str, Any]) -> dict[str, Any]:
    key = f"{member['node_id']}/{member['scope']}/{member['portfolio_id']}"
    row = {
        "key": key, "node_id": member["node_id"], "portfolio_id": member["portfolio_id"],
        "name": member.get("name") or "", "audit_id": "", "login": "", "server": "",
        "audited_at": "", "strategies": [],
    }
    executions = _executions(archive, member)
    if not executions:
        return row
    latest = executions[-1]
    lots = latest_lots(archive, str(member["node_id"]), executions)
    return {
        **row, "audit_id": str(latest.get("audit_key") or ""),
        "login": str(latest.get("source_login") or ""), "server": str(latest.get("source_server") or ""),
        "audited_at": _moment(latest), "strategies": _strategies(latest, lots),
    }


def wallet_strategy_lots(server: Any, wallet: dict[str, Any]) -> dict[str, Any]:
    """Se lee entero en cada petición, como el resumen de la cartera."""
    archive = server.live_audit_archive
    return {
        "calculated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "portfolios": [portfolio_lots(archive, member) for member in wallet["portfolios"]],
    }
