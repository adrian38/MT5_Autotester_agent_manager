"""Motor de Mejorar: redistribuye los lotes de la cartera sin pasar de un valle.

El problema es el de Mejorar tal cual: cada estrategia aporta sus cierres del
backtest a 0,01 multiplicados por su lote, y la cartera es la suma. Se busca
el reparto de lotes que da **más net** sin que el valle máximo (la peor caída
de la suma de cierres, `portfolio_curve_math.drawdown`) pase de un tope en
moneda de la cuenta. Los portafolios fijos conservan el lote que tienen.

Con lotes libres el valle es una función convexa de los lotes y el net es
lineal, así que el óptimo continuo es un programa lineal (la formulación
«drawdown» de Chekhlov, Uryasev y Zabarankin). Aquí no hay `scipy` y los lotes
van en pasos de 0,01, así que se resuelve con búsqueda local sobre esa
rejilla: pasos grandes primero, luego más finos; en cada vuelta se acepta el
movimiento que más net da por euro de valle añadido y, cuando ninguno cabe,
se prueba a quitar lote a una estrategia para dárselo a otra.

La curva se mide **exactamente** como la mide Mejorar: mismas operaciones,
mismo orden (por cierre, estable) y el mismo valle. Para que cada prueba
cueste poco, las operaciones consecutivas del mismo signo se funden en una:
con lotes no negativos un tramo sólo de ganancias (o sólo de pérdidas) es
monótono, y el valle sólo mira sus extremos.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import accumulate, repeat
from math import floor
from operator import add, mul, sub
from typing import Any, Callable

#: El paso de lote de la cuenta. Todo lote que propone el motor es múltiplo suyo.
LOT_STEP = 0.01
#: Tamaños de paso, en pasos de lote, de mayor a menor.
STEP_SIZES = (16, 8, 4, 2, 1)
#: Cuántas candidatas de cada lado se cruzan al probar a pasar lote de una a otra.
SWAP_WIDTH = 6
#: Vueltas enteras por los tamaños de paso; la segunda sólo sirve si la primera movió algo fino.
ROUNDS = 3
#: Tope de movimientos aceptados, para que nada pueda girar sin fin.
MAX_MOVES = 20000
EPSILON = 1e-9


class OptimizationCancelled(RuntimeError):
    """El usuario detuvo la mejora."""


class MoveLimit(RuntimeError):
    """Se alcanzó `MAX_MOVES`."""


@dataclass(frozen=True)
class Strategy:
    """Una estrategia de la cartera: `trades` es `(cierre, beneficio por 1 lote de la cuenta)`."""

    key: str
    name: str
    lot: float
    locked: bool
    trades: tuple = ()


@dataclass(frozen=True)
class Limits:
    max_drawdown: float
    max_multiple: float = 3.0
    allow_zero: bool = False
    #: Ramas que puede abrir el motor v3; los otros dos no lo usan.
    max_combinations: int = 2000


@dataclass
class Snapshot:
    """El mejor reparto hasta ahora; siempre cumple el tope una vez reparado."""

    lots: dict[str, float]
    net: float
    drawdown: float
    moves: int
    feasible: bool
    phase: str = ""
    progress: float = 0.0
    #: El net del óptimo con lotes continuos (motor v2): ningún reparto en pasos de 0,01 lo supera.
    bound: float | None = None


def columns(strategies: list[Strategy]) -> list[list[float]]:
    """Acumulado por estrategia (a 1 lote) en cada tramo fundido, empezando en 0."""
    events = sorted(
        ((closed_at, index, profit) for index, strategy in enumerate(strategies)
         for closed_at, profit in strategy.trades),
        key=lambda event: event[0],
    )
    runs: list[tuple[int, dict[int, float]]] = []
    for _closed_at, index, profit in events:
        sign = (profit > 0) - (profit < 0)
        if not sign:
            continue
        if not runs or runs[-1][0] != sign:
            runs.append((sign, {}))
        amounts = runs[-1][1]
        amounts[index] = amounts.get(index, 0.0) + profit
    found = [[0.0] * (len(runs) + 1) for _ in strategies]
    for position, (_sign, amounts) in enumerate(runs, start=1):
        for index, column in enumerate(found):
            column[position] = column[position - 1] + amounts.get(index, 0.0)
    return found


def valley(curve: list[float]) -> float:
    """El valle máximo de una curva que empieza en 0, igual que `drawdown`."""
    return max(map(sub, accumulate(curve, max), curve))


def lot_text(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


def money_text(value: float, sign: bool = False) -> str:
    """Cifra con formato español para el log: 114.842,80."""
    text = f"{value:+,.2f}" if sign else f"{value:,.2f}"
    return text.replace(",", "_").replace(".", ",").replace("_", ".")


class Search:
    """Búsqueda local sobre la rejilla de 0,01 con el valle como tope."""

    def __init__(self, strategies: list[Strategy], limits: Limits,
                 notify: Callable[[Snapshot], None] | None = None,
                 log: Callable[[str], None] | None = None,
                 cancelled: Callable[[], bool] | None = None) -> None:
        self.strategies = strategies
        self.limits = limits
        self.notify = notify or (lambda snapshot: None)
        self.log = log or (lambda message: None)
        self.cancelled = cancelled or (lambda: False)
        self.columns = columns(strategies)
        self.bounds = [self._bounds(strategy) for strategy in strategies]
        self.lots = [self._start(strategy, bounds) for strategy, bounds in zip(strategies, self.bounds)]
        self.curve = self._curve(self.lots)
        self.moves = 0
        self.progress = 0.0
        self.bound: float | None = None

    # ----------------------------------------------------------- rejilla

    def _bounds(self, strategy: Strategy) -> tuple[float, float]:
        if strategy.locked:
            return strategy.lot, strategy.lot
        low = 0.0 if self.limits.allow_zero else LOT_STEP
        high = floor(strategy.lot * self.limits.max_multiple / LOT_STEP + EPSILON) * LOT_STEP
        return low, max(high, low, round(strategy.lot / LOT_STEP) * LOT_STEP)

    @staticmethod
    def _start(strategy: Strategy, bounds: tuple[float, float]) -> float:
        if strategy.locked:
            return strategy.lot
        return min(max(round(strategy.lot / LOT_STEP) * LOT_STEP, bounds[0]), bounds[1])

    def _curve(self, lots: list[float]) -> list[float]:
        curve = [0.0] * len(self.columns[0]) if self.columns else [0.0]
        for lot, column in zip(lots, self.columns):
            if lot:
                curve = list(map(add, curve, map(mul, column, repeat(lot))))
        return curve

    def reset(self, lots: list[float]) -> None:
        """Parte de otro reparto (el del motor v2); los fijos conservan su lote."""
        self.lots = [
            strategy.lot if strategy.locked else round(lot, 6)
            for strategy, lot in zip(self.strategies, lots)
        ]
        self.curve = self._curve(self.lots)

    def movable(self) -> list[int]:
        return [index for index, strategy in enumerate(self.strategies) if not strategy.locked]

    def _shifted(self, moves: list[tuple[int, float]]) -> list[float]:
        curve = self.curve
        for index, delta in moves:
            curve = list(map(add, curve, map(mul, self.columns[index], repeat(delta))))
        return curve

    def _fits(self, index: int, delta: float) -> bool:
        low, high = self.bounds[index]
        lot = self.lots[index] + delta
        return low - EPSILON <= lot <= high + EPSILON

    def measure(self, moves: list[tuple[int, float]]) -> tuple[float, float]:
        """`(net, valle)` de la cartera si se aplicaran estos movimientos."""
        curve = self._shifted(moves)
        return curve[-1], valley(curve)

    # ----------------------------------------------------------- estado

    @property
    def net(self) -> float:
        return self.curve[-1]

    @property
    def drawdown(self) -> float:
        return valley(self.curve)

    def snapshot(self, phase: str) -> Snapshot:
        return Snapshot(
            lots={strategy.key: round(lot, 6) for strategy, lot in zip(self.strategies, self.lots)},
            net=self.net, drawdown=self.drawdown, moves=self.moves,
            feasible=self.drawdown <= self.limits.max_drawdown + EPSILON,
            phase=phase, progress=self.progress, bound=self.bound,
        )

    def _apply(self, moves: list[tuple[int, float]], phase: str) -> None:
        before = self.net
        self.curve = self._shifted(moves)
        for index, delta in moves:
            self.lots[index] = round(self.lots[index] + delta, 6)
        self.moves += 1
        changes = ", ".join(
            f"{'+' if delta > 0 else '−'}{lot_text(abs(delta))} {self.strategies[index].name} → {lot_text(self.lots[index])}"
            for index, delta in moves
        )
        self.log(f"{changes} · net {money_text(self.net - before, True)} → {money_text(self.net)} · valle {money_text(self.drawdown)}")
        self.notify(self.snapshot(phase))
        if self.moves >= MAX_MOVES:
            raise MoveLimit

    def _check(self) -> None:
        if self.cancelled():
            raise OptimizationCancelled("Mejora detenida")

    # ----------------------------------------------------------- reparar

    def _repair_move(self, size: int) -> list[tuple[int, float]] | None:
        """El recorte que más valle quita por euro de net perdido."""
        net, current = self.net, self.drawdown
        best, best_score = None, 0.0
        for index in self.movable():
            delta = -size * LOT_STEP
            if not self._fits(index, delta):
                continue
            self._check()
            moved_net, moved = self.measure([(index, delta)])
            relief = current - moved
            if relief <= EPSILON:
                continue
            score = relief / max(net - moved_net, EPSILON)
            if best is None or score > best_score:
                best, best_score = [(index, delta)], score
        return best

    def repair(self, fine: bool = False) -> bool:
        """Baja el valle hasta el tope recortando lotes; False si con los fijos no se puede.

        La v1 recorta de 0,16 hacia 0,01 sin volver atrás. Con `fine` (la v2,
        que recorta un redondeo a unos céntimos del tope) cada recorte usa el
        paso que hace falta y no más.
        """
        limit = self.limits.max_drawdown
        if self.drawdown <= limit + EPSILON:
            return True
        self.log(f"El reparto de partida tiene un valle de {money_text(self.drawdown)}, por encima de {money_text(limit)}: recortando")
        start = self.drawdown
        sizes = iter(STEP_SIZES)
        size = next(sizes)
        while self.drawdown > limit + EPSILON:
            if fine:
                needed = self._repair_size()
                move = next(filter(None, map(self._repair_move, (step for step in STEP_SIZES if step <= needed))), None)
            else:
                move = self._repair_move(size)
                while move is None and (size := next(sizes, None)) is not None:
                    move = self._repair_move(size)
            if move is None:
                break
            self.progress = 0.1 * min(1.0, (start - self.drawdown) / max(start - limit, EPSILON))
            self._apply(move, "Recortando")
        return self.drawdown <= limit + EPSILON

    def _repair_size(self) -> int:
        """El paso del próximo recorte: tantos pasos como hacen falta con el que más alivia.

        Lejos del tope se recorta a pasos grandes; a unos céntimos, de 0,01 en
        0,01. Recortar 0,16 lotes para quitar diez céntimos de valle tiraba
        el net que el redondeo había ganado.
        """
        move = self._repair_move(1)
        if move is None:
            return 1
        _net, moved = self.measure(move)
        relief = max(self.drawdown - moved, EPSILON)
        needed = (self.drawdown - self.limits.max_drawdown) / relief
        return max((size for size in STEP_SIZES if size <= needed), default=1)

    # ----------------------------------------------------------- mejorar

    def _singles(self, size: int) -> list[tuple[list[tuple[int, float]], float, float]]:
        """Cada subida y cada bajada de un paso, con su `(Δnet, valle)`."""
        found = []
        for index in self.movable():
            for delta in (size * LOT_STEP, -size * LOT_STEP):
                if not self._fits(index, delta):
                    continue
                self._check()
                net, drawdown = self.measure([(index, delta)])
                found.append(([(index, delta)], net - self.net, drawdown))
        return found

    def _best(self, options):
        """La que más net da por euro de valle; las que no añaden valle van primero."""
        limit, current = self.limits.max_drawdown, self.drawdown
        best, best_key = None, None
        for moves, gain, drawdown in options:
            if gain <= EPSILON or drawdown > limit + EPSILON:
                continue
            added = drawdown - current
            key = (1, gain) if added <= EPSILON else (0, gain / added)
            if best_key is None or key > best_key:
                best, best_key = moves, key
        return best

    def _swap(self, size: int, singles) -> list[tuple[int, float]] | None:
        """Quitar un paso a una y dárselo a otra, entre las más prometedoras de cada lado."""
        current = self.drawdown
        downs = [(moves, gain, drawdown) for moves, gain, drawdown in singles if moves[0][1] < 0]
        ups = [(moves, gain, drawdown) for moves, gain, drawdown in singles if moves[0][1] > 0 and gain > EPSILON]
        downs.sort(key=lambda row: (current - row[2]) / max(-row[1], EPSILON), reverse=True)
        ups.sort(key=lambda row: row[1] / max(row[2] - current, EPSILON), reverse=True)
        options = []
        for down, _gain, _drawdown in downs[:SWAP_WIDTH]:
            for up, _gain, _drawdown in ups[:SWAP_WIDTH]:
                if down[0][0] == up[0][0]:
                    continue
                self._check()
                net, drawdown = self.measure(down + up)
                options.append((down + up, net - self.net, drawdown))
        limit = self.limits.max_drawdown
        feasible = [row for row in options if row[1] > EPSILON and row[2] <= limit + EPSILON]
        return max(feasible, key=lambda row: row[1])[0] if feasible else None

    def _climb(self, size: int, band: tuple[float, float]) -> int:
        accepted = 0
        start, limit = self.drawdown, self.limits.max_drawdown
        while True:
            singles = self._singles(size)
            move = self._best(singles) or self._swap(size, singles)
            if move is None:
                return accepted
            used = (self.drawdown - start) / max(limit - start, EPSILON)
            self.progress = band[0] + (band[1] - band[0]) * min(0.95, max(0.0, used))
            self._apply(move, f"Pasos de {lot_text(size * LOT_STEP)}")
            accepted += 1

    def improve(self, sizes: tuple[int, ...], band: tuple[float, float]) -> None:
        """Vueltas por los tamaños de paso hasta que ninguna mueve nada."""
        width = (band[1] - band[0]) / len(sizes)
        for round_number in range(ROUNDS):
            moved = 0
            for position, size in enumerate(sizes):
                if round_number == 0:
                    low, high = band[0] + width * position, band[0] + width * (position + 1)
                else:
                    low, high = band[1], min(0.99, band[1] + 0.04)
                self.progress = low
                moved += self._climb(size, (low, high))
            if not moved:
                return

    def run(self) -> Snapshot:
        """Repara si hace falta y mejora; devuelve el mejor reparto encontrado."""
        self.log(f"Partida (lotes a 0,01): net {money_text(self.net)} · valle {money_text(self.drawdown)} · tope {money_text(self.limits.max_drawdown)}")
        self.notify(self.snapshot("Partida"))
        try:
            if not self.repair():
                self.log("Con los portafolios fijos el valle no baja hasta el tope: no hay reparto que lo cumpla")
                return self.snapshot("Sin reparto posible")
            self.improve(STEP_SIZES, (0.1, 0.95))
        except MoveLimit:
            self.log(f"Tope de {MAX_MOVES} movimientos alcanzado")
        self.progress = 1.0
        return self.snapshot("Terminado")


def describe(snapshot: Snapshot) -> dict[str, Any]:
    return {
        "net": round(snapshot.net, 2), "drawdown": round(snapshot.drawdown, 2),
        "moves": snapshot.moves, "feasible": snapshot.feasible, "phase": snapshot.phase,
        "bound": round(snapshot.bound, 2) if snapshot.bound is not None else None,
    }
