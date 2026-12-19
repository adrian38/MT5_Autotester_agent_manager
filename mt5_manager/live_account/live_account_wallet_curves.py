"""Curva, drawdown y valles de una cartera y de cada uno de sus portafolios.

Las cuentas salen de `portfolio_curve_math`, las mismas que pintan el
histórico de un portafolio guardado: dos fórmulas del drawdown acabarían
dando dos cifras para la misma curva. Aquí sólo se añade lo que una cartera
tiene y un portafolio no: la distancia al máximo día a día y la parte de cada
valle de la que es culpable cada portafolio.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from ..portfolio.portfolio_curve_math import Trade, daily_curve, deepest_valleys, drawdown


def closed_trade(row: dict[str, Any]) -> Trade | None:
    """`(cierre, beneficio)` de una operación cerrada; sin cierre legible no entra en la curva."""
    try:
        closed_at = datetime.fromisoformat(str(row.get("close_time") or ""))
    except ValueError:
        return None
    return closed_at, float(row.get("profit") or 0.0)


def underwater(trades: list[Trade]) -> list[dict[str, Any]]:
    """Distancia al máximo anterior, una parada por día con su peor momento.

    El cierre del día escondería un valle que se abrió y se recuperó en la
    misma sesión; por eso se guarda el mínimo y no el último valor.
    """
    balance = peak = 0.0
    points: list[dict[str, Any]] = []
    for closed_at, profit in trades:
        balance += profit
        peak = max(peak, balance)
        value = round(balance - peak, 2)
        day = closed_at.date().isoformat()
        if points and points[-1]["time"] == day:
            points[-1]["value"] = min(points[-1]["value"], value)
            continue
        points.append({"time": day, "value": value})
    return points


def _blame(valley: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    """Cada portafolio con lo que aportó del máximo al fondo y su parte del valle.

    Lo que aportan todos en esa ventana suma exactamente la hondura, así que
    las partes suman 100 %. Una parte negativa es un portafolio que ganó
    mientras la cartera caía: amortiguó el valle en vez de cavarlo.
    """
    depth = valley["depth"]
    rows = [
        {
            "key": row["set_name"], "name": names.get(row["set_name"], row["set_name"]),
            "trades": row["trades"], "net_profit": round(row["net_profit"], 2),
            "share": round(-row["net_profit"] / depth * 100, 1) if depth else 0.0,
        }
        for row in valley.pop("strategies")
    ]
    return {**valley, "portfolios": rows}


def measure(trades: list[Trade], members: dict[str, list[Trade]] | None = None,
            names: dict[str, str] | None = None) -> dict[str, Any]:
    """Curva, drawdown máximo y actual, y los cinco peores valles."""
    trades = sorted(trades, key=lambda trade: trade[0])
    strategies = [
        {"set_name": key, "trades": sorted(rows, key=lambda trade: trade[0])}
        for key, rows in (members or {}).items()
    ]
    valleys = deepest_valleys(trades, strategies)
    if members is not None:
        valleys = [_blame(valley, names or {}) for valley in valleys]
    else:
        for valley in valleys:
            valley.pop("strategies")
    depth = underwater(trades)
    return {
        "drawdown": round(drawdown(trades), 2),
        "current_drawdown": round(-depth[-1]["value"], 2) if depth else 0.0,
        "trades": len(trades),
        "curve": daily_curve(trades),
        "underwater": depth,
        "valleys": valleys,
    }


def wallet_curves(trades: dict[str, list[Trade]], names: dict[str, str]) -> dict[str, Any]:
    """La cartera entera, con culpables por valle, y cada portafolio por separado."""
    combined = [trade for rows in trades.values() for trade in rows]
    return {
        "wallet": measure(combined, trades, names),
        "portfolios": {key: measure(rows) for key, rows in trades.items()},
    }
