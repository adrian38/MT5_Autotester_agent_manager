"""Net histórico de la cartera con los lotes de Estrategias y sus cinco peores valles.

General mide lo que pasó en la cuenta. Mejorar mide lo que habría dado el
backtest de cada estrategia con el lote que tiene **hoy** en Estrategias: los
mismos cierres a 0,01 que dan la columna «Valle máx.» (hasta el mismo corte),
multiplicados por `lote / 0,01`. Si el reporte es de otro bróker con otro
contrato (`LOT_EQUIVALENCES`), el lote de la cuenta se pasa antes al de ese
bróker, igual que en el riesgo.

Quedan fuera, y se dice cuáles, las estrategias excluidas (la cartera ya no
las opera), las que no tienen lote y las que no tienen reporte. La curva y los
valles salen de `live_account_wallet_curves.measure`, la misma cuenta que
General: dos fórmulas acabarían dando dos cifras para la misma curva.
"""
from __future__ import annotations

from datetime import datetime, timezone
from math import fsum
from typing import Any

from ..portfolio.portfolio_curve_math import monthly_from_trades
from . import live_account_wallet_lots as wallet_lots
from . import live_account_wallets
from .live_account_wallet_curves import measure

#: El calendario mensual empieza aquí y termina en el corte (`VALLEY_CUTOFF`):
#: de enero de 2025 al 1 de junio de 2026, lo que pidió el usuario el 2026-12-20.
MONTHLY_FROM_YEAR = 2025


def _measured_trades(server: Any, wallet: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Por portafolio, los cierres a 0,01 de cada estrategia (`candidato|set`)."""
    positions = wallet_lots._account_positions(server, wallet)
    found = {}
    for member in wallet["portfolios"]:
        executions = wallet_lots._executions(server.live_audit_archive, member)
        latest = executions[-1] if executions else {}
        found[live_account_wallets._portfolio_key(member)] = wallet_lots._historical_valleys(
            server, member, latest, positions, include_trades=True,
        )
    return found


def _omission(strategy: dict[str, Any], measured: dict[str, Any]) -> str:
    if strategy.get("exclusion"):
        return "excluded"
    if not strategy.get("lot"):
        return "no_lot"
    if measured.get("missing_rate"):
        return "missing_rate"
    return "" if measured.get("trades") else "no_history"


def _label(strategy: dict[str, Any], portfolio: dict[str, Any], several: bool) -> str:
    name = portfolio.get("name") or f"#{portfolio.get('portfolio_id')}"
    return f"{strategy['name']} · {name}" if several else strategy["name"]


def monthly(trades: list) -> dict[str, dict[str, float]]:
    """Profit cerrado por mes, contado por la fecha de cierre, desde `MONTHLY_FROM_YEAR`."""
    found = monthly_from_trades([trade for trade in trades if trade[0].year >= MONTHLY_FROM_YEAR])
    return {
        str(year): {str(month): round(value, 2) for month, value in sorted(months.items())}
        for year, months in sorted(found.items())
    }


def combine(lots: dict[str, Any], measured: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Suma el backtest de cada estrategia al lote de Estrategias y lo mide."""
    members: dict[str, list] = {}
    names: dict[str, str] = {}
    omitted: list[dict[str, Any]] = []
    several = len(lots["portfolios"]) > 1
    for portfolio in lots["portfolios"]:
        rows = measured.get(portfolio["key"]) or {}
        for strategy in portfolio["strategies"]:
            row = rows.get(strategy["history_key"]) or {}
            label = _label(strategy, portfolio, several)
            if reason := _omission(strategy, row):
                omitted.append({"name": label, "reason": reason, "currency": row.get("missing_rate") or ""})
                continue
            scale = strategy["lot"] / strategy["lot_factor"] / wallet_lots.HISTORICAL_RISK_LOT
            key = f"{portfolio['key']}|{strategy['history_key']}"
            members[key] = [(closed_at, profit * scale) for closed_at, profit in row["trades"]]
            names[key] = label
    trades = [trade for rows in members.values() for trade in rows]
    curve = measure(trades, members, names)
    curve.pop("underwater")
    return {
        **curve, "net": round(fsum(profit for _, profit in trades), 2),
        "start": curve["curve"][0]["time"] if curve["curve"] else "",
        "end": curve["curve"][-1]["time"] if curve["curve"] else "",
        "strategies": len(members), "omitted": omitted, "monthly": monthly(trades),
    }


def wallet_history(server: Any, wallet: dict[str, Any]) -> dict[str, Any]:
    lots = wallet_lots.wallet_strategy_lots(server, wallet)
    return {
        "calculated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "currency": lots["currency"], "through": wallet_lots.VALLEY_CUTOFF.isoformat(),
        # El último saldo del sondeo: la pantalla dice qué parte de él es cada valle.
        "balance": lots["balance"],
        **combine(lots, _measured_trades(server, wallet)),
    }
