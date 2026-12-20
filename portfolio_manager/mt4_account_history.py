"""Lee el «Statement» que MT4 guarda desde su pestaña Account History.

Es el hermano MT4 de `mt5_account_history.py` y devuelve lo mismo: las
posiciones cerradas del periodo y las que seguían abiertas al acabarlo, con la
forma que el auditor usa para las operaciones reales. Existe porque una
cartera manual puede estar operando en una cuenta MT4 —el gecko de
`axi_select_1` corre en una MT4 de RoboForex—, y MT4 no tiene API Python: el
único historial que se le puede sacar es este HTML.

Lo que lo separa del informe de MT5, y por lo que no puede leerlo aquel:

- Una sola tabla por sección («Closed Transactions», «Open Trades»), una fila
  por ticket con apertura y cierre juntos. No hay tabla de transacciones de
  la que sacar el comentario: **va en el `title` de la celda del ticket**, y
  MT4 le añade el motivo del cierre (`adrian_p1[sl]`).
- El símbolo sale en minúsculas (`xauusd`).
- No trae el `point` de cada símbolo, pero escribe los precios con los dígitos
  del símbolo (`160.737`, `3642.49`), y de ahí sale.

Las horas son las del servidor y se etiquetan UTC sin convertirlas, igual que
el lector de MT5: las dos comparan contra reportes del tester en ese reloj.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Any

from lxml import html

from portfolio_manager.mt5_account_history import NativeAccountHistory


CLOSED_TITLE = "closed transactions"
OPEN_TITLE = "open trades"
SECTION_TITLES = (CLOSED_TITLE, OPEN_TITLE, "working orders", "summary")
TRADE_COLUMNS = 14
MARKET_TYPES = frozenset({"buy", "sell"})
_CLOSE_REASON = re.compile(r"\s*\[(?:sl|tp|so\b[^\]]*)\]\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Mt4AccountHistory(NativeAccountHistory):
    """Lo mismo que el informe de MT5, más lo que MT4 no deja preguntar."""

    points: dict[str, float] = field(default_factory=dict)
    currency: str = ""


def is_mt4_statement(content: bytes) -> bool:
    """Si el HTML es el Statement de MT4 y no el informe de MT5."""
    head = content[:400_000]
    return (
        b"closed transactions" in head.lower()
        or "Closed Transactions".encode("utf-16-le") in head
    )


def read_native_mt4_history(
    path: Path, period_start: datetime, period_end: datetime,
) -> Mt4AccountHistory:
    return _history(html.parse(str(path)), period_start, period_end)


def read_native_mt4_history_bytes(
    content: bytes, period_start: datetime, period_end: datetime,
) -> Mt4AccountHistory:
    """Lo mismo, con el informe en memoria: el manager lo baja del agente."""
    return _history(html.parse(BytesIO(content)), period_start, period_end)


def _history(document: Any, period_start: datetime, period_end: datetime) -> Mt4AccountHistory:
    sections = _sections(document)
    closed_all = [
        trade for row in sections.get(CLOSED_TITLE, [])
        if (trade := _trade(row, closed=True)) is not None
    ]
    still_open = [
        trade for row in sections.get(OPEN_TITLE, [])
        if (trade := _trade(row, closed=False)) is not None
    ]
    closed = [trade for trade in closed_all if period_start <= trade["close_time"] <= period_end]
    # Como en MT5: lo que cerró después del periodo seguía abierto al acabarlo.
    closed_later = [_opening_view(trade) for trade in closed_all if trade["close_time"] > period_end]
    open_at_end = [
        trade for trade in still_open + closed_later if trade["open_time"] <= period_end
    ]
    open_at_end.sort(key=lambda row: (row["open_time"], row["position_id"]))
    points: dict[str, float] = {}
    for row in sections.get(CLOSED_TITLE, []) + sections.get(OPEN_TITLE, []):
        if (measured := _point(row)) is not None:
            symbol, point = measured
            points[symbol] = min(point, points.get(symbol, point))
    return Mt4AccountHistory(
        closed=closed, open_at_end=open_at_end, points=points, currency=_currency(document),
    )


def _sections(document: Any) -> dict[str, list[list[tuple[str, str]]]]:
    """Filas de cada sección como pares (texto, title) por celda."""
    found: dict[str, list[list[tuple[str, str]]]] = {}
    current = ""
    for row in document.xpath("//tr"):
        cells = [
            (" ".join(cell.itertext()).replace("\xa0", " ").strip(), cell.get("title") or "")
            for cell in row.xpath("./td|./th")
        ]
        if len(cells) == 1 and cells[0][0].endswith(":"):
            title = cells[0][0].rstrip(":").strip().casefold()
            if title in SECTION_TITLES:
                current = title
                continue
        if current and cells:
            found.setdefault(current, []).append(cells)
    return found


def _trade(row: list[tuple[str, str]], *, closed: bool) -> dict | None:
    if len(row) != TRADE_COLUMNS:
        return None
    texts = [text for text, _title in row]
    if texts[2].casefold() not in MARKET_TYPES:
        return None
    ticket = _identifier(texts[0])
    open_time = _moment(texts[1])
    close_time = _moment(texts[8]) if closed else None
    if not ticket or open_time is None or (closed and close_time is None):
        return None
    comment = _CLOSE_REASON.sub("", row[0][1]).strip()
    trade = {
        "strategy": comment or str(ticket),
        "symbol": _symbol(texts[4]), "side": "sell" if texts[2].casefold() == "sell" else "buy",
        "open_time": open_time, "open_price": _decimal(texts[5]),
        "volume": _decimal(texts[3]), "position_id": ticket, "comment": comment,
    }
    if not closed:
        return trade
    return {
        **trade, "close_time": close_time, "close_price": _decimal(texts[9]),
        "profit": sum(_decimal(texts[index]) for index in (10, 11, 12, 13)),
        "sl": _decimal(texts[6]), "tp": _decimal(texts[7]),
    }


def _opening_view(trade: dict) -> dict:
    return {
        key: trade[key] for key in (
            "strategy", "symbol", "side", "open_time", "open_price",
            "volume", "position_id", "comment",
        )
    }


def _symbol(value: str) -> str:
    """`xauusd` → `XAUUSD`; el sufijo de cuenta se queda como lo escribió MT4.

    Sólo se sube la raíz: el sufijo en minúsculas es lo que
    `normalize_set_symbol` reconoce como «de cuenta» para quitarlo, y
    subirlo lo convertiría en un código de mercado distinto.
    """
    root, dot, suffix = value.strip().partition(".")
    return root.upper() + dot + suffix


def _point(row: list[tuple[str, str]]) -> tuple[str, float] | None:
    """El `point` del símbolo, por los decimales con que MT4 escribe su precio."""
    if len(row) != TRADE_COLUMNS or row[2][0].casefold() not in MARKET_TYPES:
        return None
    price = row[5][0].replace(" ", "")
    if not re.fullmatch(r"\d+(?:\.\d+)?", price):
        return None
    decimals = len(price.partition(".")[2])
    return _symbol(row[4][0]), round(10.0 ** -decimals, decimals)


def _currency(document: Any) -> str:
    header = " ".join(" ".join(row.itertext()) for row in document.xpath("//tr")[:4])
    match = re.search(r"Currency\s*:\s*([A-Za-z]{3})", header)
    return match.group(1).upper() if match else ""


def _identifier(value: str) -> int:
    digits = value.replace(" ", "")
    return int(digits) if digits.isdigit() else 0


def _decimal(value: str) -> float:
    """Los importes llevan el millar separado por espacio: «5 034.33»."""
    try:
        return float(value.replace(" ", "").replace("−", "-") or 0.0)
    except ValueError:
        return 0.0


def _moment(value: str) -> datetime | None:
    for pattern in ("%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M"):
        try:
            return datetime.strptime(value.strip(), pattern).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None
