"""Las reales de las estrategias que operan en una cuenta MT4, junto a las del uso.

El agente publica aparte, en `mt4_source`, lo que leyó de la cuenta MT4 del uso
(`live_audit_settings_mt4`): sus cierres, las posiciones vivas al final del
periodo, los points de cada símbolo y la lista de estrategias que salen de
ella. Aparte y no mezclado en `real_trades` porque `recover_real_trades`
reescribe esa lista con el informe nativo de la cuenta MT5 del uso cada vez
que se analiza: lo de la MT4 se perdería.

Aquí se juntan, marcando cada real de la MT4 con `account_source="mt4"`, y
`mt4_pairing_allowed` cierra el paso entre cuentas: una estrategia en MT4 sólo
empareja con reales de la MT4, y el resto sólo con las de la cuenta del uso.
Sin esa puerta, una USDJPY de la cuenta MT5 que otra estrategia abrió en el
mismo minuto podía quedarse la fila del Gecko.

La lista de estrategias es la de la ejecución (`mt4_source.strategies`), no la
del perfil actual: sólo de esas tiene el agente las reales de la MT4.
"""
from __future__ import annotations

from typing import Any

MT4_ACCOUNT = "mt4"


def _from_mt4(trade: Any) -> bool:
    return isinstance(trade, dict) and trade.get("account_source") == MT4_ACCOUNT


def _tagged(trades: Any) -> list[dict[str, Any]]:
    return [
        {**trade, "account_source": MT4_ACCOUNT}
        for trade in trades or [] if isinstance(trade, dict)
    ]


def _merged(payload: dict[str, Any], key: str, extra: list[dict[str, Any]]) -> None:
    """Sustituye las de la MT4 que hubiera: juntar dos veces no las duplica."""
    payload[key] = [
        trade for trade in payload.get(key) or [] if not _from_mt4(trade)
    ] + extra


def merge_mt4_trades(payload: dict[str, Any]) -> int:
    """Junta en el payload las reales de la MT4; devuelve cuántos cierres trae."""
    source = payload.get("mt4_source") if isinstance(payload, dict) else None
    if not isinstance(source, dict):
        return 0
    closed = _tagged(source.get("real_trades"))
    _merged(payload, "real_trades", closed)
    _merged(
        payload, "open_positions_at_period_end",
        _tagged(source.get("open_positions_at_period_end")),
    )
    request = payload.get("request")
    if not isinstance(request, dict):
        request = payload["request"] = {}
    request["mt4_strategies"] = [str(item) for item in source.get("strategies") or []]
    points = payload.get("symbol_points")
    if not isinstance(points, dict):
        points = payload["symbol_points"] = {}
    for symbol, point in (source.get("symbol_points") or {}).items():
        points.setdefault(str(symbol), point)
    detail = payload.get("real_history_detail")
    if not isinstance(detail, dict):
        detail = payload["real_history_detail"] = {}
    detail["mt4_source"] = mt4_summary(source)
    return len(closed)


def mt4_summary(source: dict[str, Any]) -> dict[str, Any]:
    """Lo que el resultado dice de la cuenta MT4, sin repetir las operaciones."""
    return {
        "login": str(source.get("login") or ""),
        "server": str(source.get("server") or ""),
        "currency": str(source.get("currency") or ""),
        "strategies": [str(item) for item in source.get("strategies") or []],
        "closed_positions": len(source.get("real_trades") or []),
        "open_positions_at_period_end": len(source.get("open_positions_at_period_end") or []),
        "terminal_profile": str(source.get("terminal_profile") or ""),
        "native_report": dict(source.get("native_report") or {}),
    }


def mt4_pairing_allowed(
    expected: dict[str, Any], actual: dict[str, Any], request: dict[str, Any],
) -> bool:
    """Una estrategia en MT4 sólo con reales de la MT4; el resto, al revés."""
    strategies = request.get("mt4_strategies") or ()
    if not strategies:
        return True
    in_mt4 = str(expected.get("strategy") or "") in strategies
    return in_mt4 == _from_mt4(actual)
