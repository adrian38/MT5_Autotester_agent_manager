"""Compara lo que una estrategia hizo en el periodo auditado con su histórico.

El histórico de un candidato está en la memoria UBS del agente y se mide **por
operación**, no por periodo: `net_profit`, `trades`, `avg_trade` y `sqn` sobre
los cinco años del backtest. Para decidir si una semana concreta se sale de lo
normal hace falta la dispersión, y `sqn` la contiene:

    SQN = media_por_operacion / desviacion_por_operacion * raiz(operaciones)

así que la desviación se despeja. Con media y desviación históricas, la media
observada en el periodo es un contraste de medias al uso y el veredicto deja de
ser una opinión sobre dos números sueltos.

**Todo se normaliza a un lote.** El backtest del candidato corre a
`REFERENCE_LOT` (0,01: es el `StartLots` de los sets que genera el pipeline) y
la auditoría corre al lote del portafolio. Comparar el PnL crudo mediría el
tamaño de la posición, no el comportamiento de la estrategia.
"""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import dataclass
from typing import Any

from ..portfolio import portfolio_manual_reports
from ..portfolio.portfolio_report_cache import cached_report

# `StartLots` de los sets generados por el pipeline UBS. El histórico de la
# memoria está medido a este lote; el periodo auditado, al del portafolio.
REFERENCE_LOT = 0.01

# Por debajo de esto no se opina: con pocas operaciones una sola mala arrastra
# la media y el contraste da «degrada» por ruido. No es un umbral estadístico
# sino el punto donde el aviso dejaría de ser accionable.
MINIMUM_TRADES = 8

# Desviaciones típicas de la media histórica. Dos es el umbral habitual de
# «esto ya no parece la misma estrategia»; una, el de «míralo».
WARNING_SIGMA = 1.0
DEGRADED_SIGMA = 2.0

VERDICT_LABELS = {
    "no_history": "SIN HISTÓRICO",
    "no_trades": "SIN OPERACIONES",
    "insufficient": "INSUFICIENTE",
    "no_dispersion": "SIN DISPERSIÓN HISTÓRICA",
    "degraded": "DEGRADA",
    "warning": "AVISO",
    "normal": "NORMAL",
    "better": "MEJOR QUE EL HISTÓRICO",
}

AVERAGE_DAYS_PER_MONTH = 30.436875


@dataclass(frozen=True)
class StrategyHistory:
    """Lo que la memoria UBS sabe del candidato, medido a `REFERENCE_LOT`."""

    trades: int
    net_profit: float
    average_trade: float
    sqn: float | None
    active_months: float | None
    drawdown: float | None
    profit_factor: float | None
    # El informe del que salieron esas cifras. Es lo que permite contrastar el
    # periodo contra los tramos consecutivos del propio backtest en vez de
    # contra una normal que este histórico no cumple: ver
    # `live_audit_degradation_evidence`.
    report_path: str = ""

    @property
    def trade_deviation(self) -> float | None:
        """Desviación por operación despejada del SQN.

        `SQN = media / desviacion * raiz(n)`, así que
        `desviacion = media * raiz(n) / SQN`. Sin SQN, sin media o con cero
        operaciones no hay dispersión que despejar y no se inventa.
        """
        if not self.sqn or self.trades <= 0 or not self.average_trade:
            return None
        deviation = abs(self.average_trade) * math.sqrt(self.trades) / abs(self.sqn)
        return deviation if deviation > 0 else None


def _number(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def history_from_metrics(metrics: dict[str, Any] | None) -> StrategyHistory | None:
    """Lee el `metrics_json` del candidato; `None` si no trae lo imprescindible.

    Se usa `raw_net_profit` cuando está: `net_profit` puede venir normalizado
    por nocional en algunos brokers y entonces no es dinero comparable con el
    de una cuenta.
    """
    if not isinstance(metrics, dict):
        return None
    trades = _number(metrics.get("trades"))
    if trades is None or trades <= 0:
        return None
    net = _number(metrics.get("raw_net_profit"))
    if net is None:
        net = _number(metrics.get("net_profit"))
    if net is None:
        return None
    average = _number(metrics.get("avg_trade"))
    if average is None:
        average = net / trades
    return StrategyHistory(
        trades=int(trades), net_profit=net, average_trade=average,
        sqn=_number(metrics.get("sqn")),
        active_months=_number(metrics.get("active_months")),
        drawdown=_number(metrics.get("drawdown")),
        profit_factor=_number(metrics.get("profit_factor")),
        report_path=str(metrics.get("report_path") or ""),
    )


def _sqn(profits: list[float]) -> float | None:
    """`media / desviación * raíz(n)`, calculado sobre el propio backtest.

    La memoria UBS lo guarda ya hecho; un informe OHLC no, así que se saca de
    sus operaciones. Es la misma cifra, no una aproximación: la memoria la
    calculó del mismo modo sobre el mismo backtest.
    """
    if len(profits) < 2:
        return None
    mean = sum(profits) / len(profits)
    variance = sum((value - mean) ** 2 for value in profits) / (len(profits) - 1)
    deviation = math.sqrt(variance)
    if deviation <= 0 or not mean:
        return None
    return mean / deviation * math.sqrt(len(profits))


def history_from_report(report: Any) -> StrategyHistory | None:
    """El histórico de un set que no es candidato del pool, leído de su informe.

    Un portafolio manual no sale del pool: sus miembros son `manual:N` y la
    memoria UBS no los conoce, así que `read_histories` no encontraba nada y
    las 27 filas de `Christmas_Axi` contestaban «SIN HISTÓRICO». Pero el
    histórico existe —lo genera el botón «Generar histórico OHLC» de la
    pantalla del portafolio manual, y deja el informe en `<proyecto>/reports/`
    con el nombre del set—: las 32 estrategias de ese portafolio lo tenían.

    Lo que la memoria guarda en `metrics_json` se saca aquí de las operaciones
    del informe, que es de donde salió allí. El `report_path` se conserva para
    que el contraste contra tramos consecutivos del propio backtest
    (`live_audit_degradation_evidence`) funcione igual que con un candidato.
    """
    trades = [float(trade.profit_loss or 0) for trade in getattr(report, "trades", [])]
    if not trades:
        return None
    net = sum(trades)
    gross_profit = sum(value for value in trades if value > 0)
    gross_loss = abs(sum(value for value in trades if value < 0))
    return StrategyHistory(
        trades=len(trades), net_profit=net, average_trade=net / len(trades),
        sqn=_sqn(trades), active_months=_active_months(report),
        drawdown=_report_drawdown(report),
        profit_factor=gross_profit / gross_loss if gross_loss else None,
        report_path=str(getattr(report, "path", "") or ""),
    )


def _active_months(report: Any) -> float | None:
    start, end = getattr(report, "period_start", None), getattr(report, "period_end", None)
    try:
        days = (end - start).days
    except (TypeError, AttributeError):
        return None
    return days / AVERAGE_DAYS_PER_MONTH if days > 0 else None


def _report_drawdown(report: Any) -> float | None:
    """Descenso máximo de la curva de balance, en orden de cierre.

    El orden importa y no es el del informe: una curva recorrida en otro orden
    da otro valle. Es el mismo cálculo que `manual_history_summary` hace para
    la pantalla del portafolio manual.
    """
    closed = sorted(
        (trade.close_time, float(trade.profit_loss or 0))
        for trade in getattr(report, "trades", [])
        if getattr(trade, "close_time", None) is not None
    )
    balance = peak = float(getattr(report, "initial_deposit", 0.0) or 0.0)
    worst = 0.0
    for _moment, profit in closed:
        balance += profit
        peak = max(peak, balance)
        worst = max(worst, peak - balance)
    return worst or None


def observed_per_lot(trades: list[dict[str, Any]]) -> tuple[float, float] | None:
    """PnL medio por lote y volumen total de las operaciones del periodo.

    Cada operación se lleva primero a un lote y después se promedian esos
    rendimientos. Así todos los cierres pesan igual que en la media histórica,
    aunque la estrategia haya operado volúmenes distintos durante el periodo.
    """
    profit_per_lot = 0.0
    volume = 0.0
    count = 0
    for trade in trades:
        size = _number(trade.get("volume"))
        gain = _number(trade.get("profit"))
        if size is None or gain is None or size <= 0:
            continue
        profit_per_lot += gain / size
        volume += size
        count += 1
    return (profit_per_lot / count, volume) if count else None


def expected_trades(history: StrategyHistory, period_days: float) -> float | None:
    """Operaciones que el histórico haría en un periodo de esa longitud."""
    months = history.active_months
    if not months or months <= 0 or period_days <= 0:
        return None
    return history.trades / (months * AVERAGE_DAYS_PER_MONTH) * period_days


def _verdict_for(deviations: float) -> str:
    if deviations <= -DEGRADED_SIGMA:
        return "degraded"
    if deviations <= -WARNING_SIGMA:
        return "warning"
    if deviations >= DEGRADED_SIGMA:
        return "better"
    return "normal"


def compare(
    history: StrategyHistory | None, trades: list[dict[str, Any]],
    period_days: float, reference_lot: float = REFERENCE_LOT,
) -> dict[str, Any]:
    """Veredicto de una estrategia en el periodo frente a su histórico.

    `trades` son las operaciones del tester tal como se ejecutaron: no se les
    aplica la simulación de lotes porque la comparación ya es por lote y el
    tamaño que se hubiera operado no cambia el comportamiento medido.
    """
    count = len(trades)
    base = {
        "trades": count, "reference_lot": reference_lot,
        "history": None, "expected_trades": None,
        "observed_per_lot": None, "history_per_lot": None,
        "observed_at_reference_lot": None, "history_at_reference_lot": None,
        "deviation_per_lot": None, "deviations": None,
        "difference_pct": None, "observed_volume": None,
    }
    if history is None:
        return {**base, "verdict": "no_history"}
    per_lot = history.average_trade / reference_lot if reference_lot > 0 else None
    base = {
        **base,
        "history": {
            "trades": history.trades, "net_profit": round(history.net_profit, 2),
            "average_trade": history.average_trade, "sqn": history.sqn,
            "active_months": history.active_months, "drawdown": history.drawdown,
            "profit_factor": history.profit_factor,
        },
        "expected_trades": expected_trades(history, period_days),
        "history_per_lot": per_lot,
        "history_at_reference_lot": history.average_trade,
    }
    observed = observed_per_lot(trades)
    if not count or observed is None:
        return {**base, "verdict": "no_trades"}
    base["observed_per_lot"], base["observed_volume"] = observed
    base["observed_at_reference_lot"] = observed[0] * reference_lot
    if per_lot:
        base["difference_pct"] = (observed[0] - per_lot) / abs(per_lot) * 100
    if count < MINIMUM_TRADES:
        return {**base, "verdict": "insufficient", "minimum_trades": MINIMUM_TRADES}
    deviation = history.trade_deviation
    if deviation is None or per_lot is None:
        return {**base, "verdict": "no_dispersion"}
    deviation_per_lot = deviation / reference_lot
    base["deviation_per_lot"] = deviation_per_lot
    deviations = (observed[0] - per_lot) / (deviation_per_lot / math.sqrt(count))
    base["deviations"] = deviations
    return {**base, "verdict": _verdict_for(deviations)}


def tester_findings(row: dict[str, Any]) -> dict[str, float]:
    """Señales del tester y su magnitud por lote para revisar su evolución."""
    findings = {}
    valley = row.get("tester_valley") or {}
    lot = valley.get("lot") or 1.0
    depth = valley.get("depth") or 0.0
    if valley.get("exceeded"):
        findings["record_drawdown"] = depth / lot
        findings["unusual_drawdown"] = depth / lot
    comparable = valley.get("comparable")
    if comparable:
        count = comparable["count"]
        # Es una frecuencia descriptiva de tramos solapados. El 5 % identifica
        # episodios poco frecuentes y no sustituye al contraste de degradación.
        if depth > 0 and comparable["depth_at_least_as_high"] / count <= 0.05:
            findings["unusual_drawdown"] = depth / lot
        if valley["net"] < 0 and comparable["net_at_least_as_low"] / count <= 0.05:
            findings["unusual_loss"] = -valley["net"] / lot
    recent = row.get("recent") or {}
    if "tester_valley" in row and recent.get("verdict") == "warning":
        findings["recent_warning"] = abs(recent.get("deviations") or 0.0)
    return findings


def historical_decision(row: dict[str, Any]) -> str:
    """Conclusión de Análisis a partir de las señales de su propia fila."""
    verdict = row.get("verdict")
    if verdict == "degraded":
        return "degraded"
    findings = tester_findings(row)
    if "record_drawdown" in findings:
        return "record_drawdown"
    if "unusual_drawdown" in findings and "unusual_loss" in findings:
        return "unusual_loss_and_drawdown"
    for kind in ("unusual_drawdown", "unusual_loss"):
        if kind in findings:
            return kind
    if (row.get("rate") or {}).get("flagged"):
        return "slow"
    if verdict == "warning" or "recent_warning" in findings:
        return "watch_profit"
    if verdict in {"normal", "better"} and (row.get("tester_valley") or {}).get("comparable"):
        return "within_history"
    return "insufficient"


def split_candidate_id(candidate_id: str) -> tuple[str, int] | None:
    """`AXI/STANDARD:3813` -> (`AXI/STANDARD`, 3813); `None` si no es del pool.

    La estrategia de una operación puede ser el magic de la cuenta o cualquier
    texto de una ejecución antigua: lo que no tenga esta forma no se busca.
    """
    label, separator, number = str(candidate_id or "").rpartition(":")
    if not separator or not label:
        return None
    try:
        return label, int(number)
    except ValueError:
        return None


def read_histories(
    source: Any, candidate_ids: list[str], set_names: dict[str, str] | None = None,
    portfolio_id: Any = None, *, market_experts: dict[str, str] | None = None,
) -> dict[str, StrategyHistory]:
    """Histórico de cada candidato, leído de la memoria UBS del agente.

    `source` es un `PortfolioSource`: aporta `memory_sources` —cada cuenta del
    broker con su base— y `connect_memory`, que ya resuelve el acceso de sólo
    lectura y las instantáneas de las bases remotas. Aquí no se abre nada a
    mano ni se escribe nunca.
    """
    wanted: dict[str, dict[int, str]] = {}
    for candidate_id in candidate_ids:
        parsed = split_candidate_id(candidate_id)
        if parsed is None:
            continue
        label, number = parsed
        wanted.setdefault(label, {})[number] = candidate_id
    histories: dict[str, StrategyHistory] = {}
    for label, memory in getattr(source, "memory_sources", []):
        rows = wanted.get(label)
        if not rows:
            continue
        histories.update(_read_memory(source, memory, rows))
    histories.update(
        _manual_histories(source, candidate_ids, set_names, histories, portfolio_id, market_experts)
    )
    return histories


def _manual_histories(
    source: Any, candidate_ids: list[str], set_names: dict[str, str] | None,
    found: dict[str, StrategyHistory], portfolio_id: Any = None,
    market_experts: dict[str, str] | None = None,
) -> dict[str, StrategyHistory]:
    """El histórico de lo que la memoria no conoce, leído de su informe OHLC.

    Un portafolio manual no sale del pool: sus miembros son `manual:N` y el
    scope `manual` no es ninguna memoria, así que arriba no se encuentra nada.
    El histórico sí existe en `<proyecto>/reports/`, que es donde lo deja
    «Generar histórico OHLC». Se busca con la misma regla que usa la pantalla
    del portafolio manual, no con una propia; por eso hace falta el número del
    portafolio, que es parte del nombre del informe desde que el histórico
    corre sobre una copia renombrada del `.set`.

    Sólo para lo que la memoria no contestó: un candidato del pool sigue
    midiéndose contra lo que la memoria guarda de él.
    """
    project = getattr(source, "project", None)
    if project is None or not set_names:
        return {}
    histories: dict[str, StrategyHistory] = {}
    for candidate_id in candidate_ids:
        name = set_names.get(candidate_id)
        if candidate_id in found or not name:
            continue
        path = portfolio_manual_reports.report_for_set(
            project, name, portfolio_id, market_expert=(market_experts or {}).get(candidate_id, ""),
        )
        if path is None:
            continue
        try:
            history = history_from_report(cached_report(path))
        except (OSError, ValueError, TypeError):
            # Un informe ilegible no puede tumbar la pantalla: esa estrategia
            # sale «sin histórico», que es exactamente lo que se sabe.
            continue
        if history is not None:
            histories[candidate_id] = history
    return histories


def _read_memory(
    source: Any, memory: Any, rows: dict[int, str],
) -> dict[str, StrategyHistory]:
    found: dict[str, StrategyHistory] = {}
    placeholders = ",".join("?" for _ in rows)
    try:
        with source.connect_memory(memory) as conn:
            selected = conn.execute(
                f"select id, metrics_json from candidates where id in ({placeholders})",
                tuple(rows),
            ).fetchall()
    except (sqlite3.Error, OSError, ValueError):
        # Una memoria ilegible no puede tumbar la pantalla: esas estrategias
        # salen como «sin histórico», que es exactamente lo que se sabe.
        return found
    for row in selected:
        try:
            metrics = json.loads(row[1] or "{}")
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        history = history_from_metrics(metrics)
        if history is not None:
            found[rows[int(row[0])]] = history
    return found


__all__ = [name for name in globals() if not name.startswith("_")]
