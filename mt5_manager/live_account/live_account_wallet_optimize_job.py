"""La mejora de lotes de una cartera como trabajo de fondo: hilo, log, progreso y guardado.

Mismo patrón que el laboratorio «Experimenta»: una mejora a la vez por
cartera, con su log en memoria, una fase legible y una fracción para la barra.
El motor (`live_account_wallet_optimizer`) sólo ve números; aquí se leen los
lotes de Estrategias y los cierres a 0,01 con las mismas funciones que pintan
Mejorar, y la cartera mejorada se pinta con `history_payload`, así que sus
cifras son las de la pantalla de arriba con otro reparto de lotes.

El mejor reparto se puede guardar **mientras** la mejora sigue: cada
movimiento aceptado cumple el tope, así que siempre hay uno válido.
"""
from __future__ import annotations

import threading
from collections import deque
from math import fsum, isfinite
from typing import Any

from ..common import safe_float, utc_now
from . import live_account_wallet_history as history
from . import live_account_wallet_lots as wallet_lots
from . import live_account_wallet_proposals as saved
from .live_account_wallets import _portfolio_key
from .live_account_wallet_optimizer import Limits, OptimizationCancelled, Strategy, describe, money_text
from .live_account_wallet_optimizer_bnb import ENGINES

LOG_LIMIT = 2000
DEFAULTS: dict[str, Any] = {
    "engine": next(iter(ENGINES)), "locked": [], "max_valley_pct": 15.0, "max_multiple": 3.0, "allow_zero": False,
    "max_combinations": 2000,
}


def normalize(raw: dict[str, Any], wallet: dict[str, Any]) -> dict[str, Any]:
    """Valida el formulario contra los portafolios que tiene hoy la cartera."""
    keys = [_portfolio_key(member) for member in wallet["portfolios"]]
    locked = [key for key in keys if key in {str(value) for value in raw.get("locked") or []}]
    if keys and len(locked) == len(keys):
        raise ValueError("Todos los portafolios tienen los lotes fijos: no queda nada que mover.")
    pct = safe_float(raw.get("max_valley_pct"), float("nan"))
    if not isfinite(pct) or not 0.1 <= pct <= 100:
        raise ValueError("El valle máximo va entre 0,1 % y 100 % del balance.")
    multiple = safe_float(raw.get("max_multiple"), float("nan"))
    if not isfinite(multiple) or not 1 <= multiple <= 20:
        raise ValueError("El lote máximo por estrategia va entre 1 y 20 veces el actual.")
    engine = str(raw.get("engine") or DEFAULTS["engine"])
    if engine not in ENGINES:
        raise ValueError(f"Motor desconocido: {engine}")
    combinations = safe_float(raw.get("max_combinations", DEFAULTS["max_combinations"]), float("nan"))
    if not isfinite(combinations) or not 10 <= combinations <= 100000:
        raise ValueError("El tope de ramas del motor v3 va entre 10 y 100.000.")
    return {"engine": engine, "locked": locked, "max_valley_pct": pct, "max_multiple": multiple,
            "allow_zero": bool(raw.get("allow_zero")), "max_combinations": int(combinations)}


def candidates(lots: dict[str, Any], measured: dict[str, Any], locked: list[str]):
    """Las estrategias que suma Mejorar, como las ve el motor, y su ficha para la pantalla."""
    strategies: list[Strategy] = []
    info: dict[str, dict[str, Any]] = {}
    several = len(lots["portfolios"]) > 1
    for portfolio in lots["portfolios"]:
        rows = measured.get(portfolio["key"]) or {}
        for strategy in portfolio["strategies"]:
            row = rows.get(strategy["history_key"]) or {}
            if history._omission(strategy, row):
                continue
            per_lot = 1 / strategy["lot_factor"] / wallet_lots.HISTORICAL_RISK_LOT
            key = history.strategy_key(portfolio, strategy)
            trades = tuple((closed_at, profit * per_lot) for closed_at, profit in row["trades"])
            strategies.append(Strategy(
                key, history._label(strategy, portfolio, several), strategy["lot"],
                portfolio["key"] in locked, trades,
            ))
            info[key] = {
                "portfolio": portfolio.get("name") or f"#{portfolio.get('portfolio_id')}",
                "name": strategy["name"], "symbol": strategy.get("symbol") or "", "lot": strategy["lot"],
                "locked": portfolio["key"] in locked, "net_per_lot": fsum(profit for _, profit in trades),
            }
    return strategies, info


def changes(info: dict[str, dict[str, Any]], lots: dict[str, float]) -> list[dict[str, Any]]:
    """Antes y después por estrategia, con el net que aporta cada una con su lote nuevo."""
    rows = []
    for key, row in info.items():
        after = lots.get(key, row["lot"])
        rows.append({
            "key": key, "portfolio": row["portfolio"], "name": row["name"], "symbol": row["symbol"],
            "locked": row["locked"], "before": row["lot"], "after": after,
            "delta": round(after - row["lot"], 6),
            "net_before": round(row["net_per_lot"] * row["lot"], 2),
            "net_after": round(row["net_per_lot"] * after, 2),
        })
    return sorted(rows, key=lambda row: (row["portfolio"].casefold(), row["name"].casefold()))


def current_summary(payload: dict[str, Any]) -> dict[str, Any]:
    """Lo que compara la pantalla de la cartera actual con la mejorada."""
    return {key: payload.get(key) for key in ("net", "drawdown", "monthly_average", "balance", "strategies")}


class Job:
    """Una mejora de una cartera: lo que enseña la pantalla mientras corre y al terminar."""

    def __init__(self, wallet: dict[str, Any], settings: dict[str, Any]) -> None:
        self.wallet = wallet
        self.settings = settings
        self.status = "running"
        self.message = "Preparando"
        self.progress = 0.0
        self.error = ""
        self.started_at = utc_now()
        self.finished_at = ""
        self.log_lines: deque[str] = deque(maxlen=LOG_LIMIT)
        self.cancel = threading.Event()
        self.context: dict[str, Any] | None = None
        self.baseline: dict[str, Any] | None = None
        self.best = None
        self.version = 0
        self.lock = threading.Lock()

    def write(self, message: str) -> None:
        with self.lock:
            self.log_lines.append(f"[{utc_now()[11:19]}] {message}")

    def note(self, message: str, progress: float) -> None:
        self.write(message)
        with self.lock:
            self.message, self.progress = message, progress

    def improved(self, snapshot) -> None:
        with self.lock:
            self.best = snapshot
            self.version += 1
            self.message = snapshot.phase
            self.progress = 0.1 + 0.9 * snapshot.progress

    def state(self, lines: int) -> dict[str, Any]:
        with self.lock:
            best = describe(self.best) if self.best else None
            return {
                "status": self.status, "message": self.message, "progress": round(self.progress, 4),
                "error": self.error, "started_at": self.started_at, "finished_at": self.finished_at,
                "settings": self.settings, "baseline": self.baseline, "best": best, "version": self.version,
                "limit": (self.context or {}).get("limit"), "log": list(self.log_lines)[-lines:],
            }


class WalletOptimizer:
    """Las mejoras de todas las carteras; como mucho una en marcha por cartera."""

    def __init__(self, server: Any) -> None:
        self.server = server
        self.lock = threading.Lock()
        self.jobs: dict[str, Job] = {}

    def settings(self, wallet: dict[str, Any]) -> dict[str, Any]:
        stored = {**DEFAULTS, **saved.settings(self.server, wallet["id"])}
        try:
            return normalize(stored, wallet)
        except ValueError:
            return dict(DEFAULTS)

    def start(self, wallet: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        settings = normalize(body, wallet)
        with self.lock:
            running = self.jobs.get(wallet["id"])
            if running and running.status == "running":
                raise ValueError("Ya hay una mejora en marcha para esta cartera.")
            job = self.jobs[wallet["id"]] = Job(wallet, settings)
        saved.remember_settings(self.server, wallet["id"], settings)
        threading.Thread(target=self._run, args=(job,), name=f"wallet-optimize-{wallet['id']}", daemon=True).start()
        return self.state(wallet)

    def stop(self, wallet: dict[str, Any]) -> dict[str, Any]:
        job = self.jobs.get(wallet["id"])
        if job and job.status == "running":
            job.cancel.set()
            job.note("Deteniendo…", job.progress)
        return self.state(wallet)

    def state(self, wallet: dict[str, Any], lines: int = 400) -> dict[str, Any]:
        job = self.jobs.get(wallet["id"])
        portfolios = [
            {"key": _portfolio_key(member), "name": member.get("name") or f"#{member.get('portfolio_id')}"}
            for member in wallet["portfolios"]
        ]
        return {
            "wallet": wallet["id"], "portfolios": portfolios, "settings": job.settings if job else self.settings(wallet),
            "engines": [{"key": key, "label": engine["label"]} for key, engine in ENGINES.items()],
            "job": job.state(lines) if job else None,
            "proposals": [saved.summary(row) for row in saved.proposals(self.server, wallet["id"])],
        }

    # ------------------------------------------------------------- el hilo

    def _prepare(self, job: Job) -> None:
        job.note("Leyendo los lotes de Estrategias", 0.01)
        lots = wallet_lots.wallet_strategy_lots(self.server, job.wallet)
        job.note("Leyendo los cierres a 0,01 de cada estrategia", 0.04)
        measured = history.measured_trades(self.server, job.wallet)
        balance = lots.get("balance")
        if not balance or balance <= 0:
            raise ValueError("Falta el saldo del sondeo de la cuenta: sin él no hay % de valle que medir.")
        strategies, info = candidates(lots, measured, job.settings["locked"])
        if not any(not strategy.locked for strategy in strategies):
            raise ValueError("Ninguna estrategia con lote y reporte queda en un portafolio que se pueda mover.")
        limit = balance * job.settings["max_valley_pct"] / 100
        current = history.history_payload(lots, measured)
        job.context = {"lots": lots, "measured": measured, "info": info, "strategies": strategies,
                       "limit": limit, "current": current_summary(current)}
        job.baseline = {"net": current["net"], "drawdown": current["drawdown"], "balance": balance,
                        "currency": lots["currency"]}
        movable = sum(not strategy.locked for strategy in strategies)
        job.note(
            f"Cartera actual: net {money_text(current['net'])} {lots['currency']} · valle {money_text(current['drawdown'])} "
            f"({money_text(current['drawdown'] / balance * 100)} % de {money_text(balance)}) · {movable} de "
            f"{len(strategies)} estrategias se pueden mover · tope {money_text(limit)} "
            f"({money_text(job.settings['max_valley_pct'])} %)", 0.08,
        )

    def _run(self, job: Job) -> None:
        try:
            self._prepare(job)
            settings = job.settings
            limits = Limits(job.context["limit"], settings["max_multiple"], settings["allow_zero"],
                            settings["max_combinations"])
            engine = ENGINES[settings["engine"]]
            job.write(f"Motor: {engine['label']}")
            search = engine["search"](job.context["strategies"], limits, notify=job.improved, log=job.write,
                                      cancelled=job.cancel.is_set)
            final = search.run()
            job.improved(final)
            status = "completed" if final.feasible else "infeasible"
            message = "Mejora terminada" if final.feasible else "No hay reparto que cumpla el tope"
        except OptimizationCancelled:
            status, message = "stopped", "Mejora detenida: el mejor reparto encontrado se puede guardar"
        except Exception as exc:  # noqa: BLE001 - el hilo no puede morir sin decirlo
            status, message = "failed", "Mejora fallida"
            job.error = str(exc) or exc.__class__.__name__
            job.write(f"Error: {job.error}")
        with job.lock:
            job.status, job.message, job.finished_at = status, message, utc_now()
            if status == "completed":
                job.progress = 1.0
        job.write(message)

    # ------------------------------------------------------------- resultado

    def _view(self, context: dict[str, Any], lots: dict[str, float]) -> dict[str, Any]:
        overrides = {key: value for key, value in lots.items() if key in context["info"]}
        payload = history.history_payload(history.with_lots(context["lots"], overrides), context["measured"])
        rows = changes(context["info"], overrides)
        return {**payload, "changes": rows, "limit": context["limit"], "current": context["current"],
                "changed": sum(1 for row in rows if abs(row["delta"]) > 1e-9)}

    def result(self, wallet: dict[str, Any]) -> dict[str, Any]:
        job = self.jobs.get(wallet["id"])
        if not job or not job.best or not job.context:
            raise KeyError("Todavía no hay cartera mejorada")
        with job.lock:
            best, version = job.best, job.version
        return {**self._view(job.context, best.lots), "version": version, "feasible": best.feasible}

    def save(self, wallet: dict[str, Any], name: str) -> dict[str, Any]:
        job = self.jobs.get(wallet["id"])
        if not job or not job.best or not job.context:
            raise KeyError("Todavía no hay cartera mejorada que guardar")
        best = job.best
        if not best.feasible:
            raise ValueError("El reparto todavía pasa del valle máximo; espera a que el motor lo baje.")
        view = self._view(job.context, best.lots)
        entry = saved.save(self.server, wallet["id"], {
            "name": name, "settings": job.settings, "lots": best.lots, "account": job.context["lots"]["account"],
            "net": view["net"], "drawdown": view["drawdown"], "baseline": job.baseline,
            "changed": view["changed"], "complete": job.status != "running",
        })
        job.write(f"Guardada como «{entry['name']}» (net {money_text(view['net'])} · valle {money_text(view['drawdown'])})")
        return saved.summary(entry)

    def saved_view(self, wallet: dict[str, Any], proposal_id: str) -> dict[str, Any]:
        """Una guardada, pintada con los lotes y cierres de hoy."""
        row = saved.proposal(self.server, wallet["id"], proposal_id)
        lots = wallet_lots.wallet_strategy_lots(self.server, wallet)
        measured = history.measured_trades(self.server, wallet)
        locked = row.get("settings", {}).get("locked") or []
        _strategies, info = candidates(lots, measured, locked)
        balance = lots.get("balance") or 0
        limit = balance * float(row.get("settings", {}).get("max_valley_pct") or 0) / 100
        current = current_summary(history.history_payload(lots, measured))
        context = {"lots": lots, "measured": measured, "info": info, "limit": limit, "current": current}
        view = self._view(context, row.get("lots") or {})
        missing = [key for key in row.get("lots") or {} if key not in info]
        return {**view, "proposal": saved.summary(row), "missing": len(missing)}
