"""Motor v2 de Mejorar: el óptimo exacto con lotes continuos, y después a pasos de 0,01.

El problema de Mejorar es un programa lineal. Con `w` los lotes, la curva de la
cartera en cada tramo `t` es `c_t(w) = Σ w_i · C_i[t]` (lineal en `w`) y el
valle máximo pide que, para cada pareja máximo → fondo posterior `s ≤ t`,

    Σ w_i · (C_i[s] − C_i[t]) ≤ tope.

El net es `Σ w_i · C_i[fin]`, también lineal. Son millones de parejas, pero en el
óptimo sólo un puñado aprieta. Así que se resuelve por **planos de corte**
(Kelley): se resuelve el problema sin valles, se mide el valle de esa
solución, se añaden como restricción las parejas de los valles que pasan del
tope y se vuelve a resolver. Cada restricción nueva deja la base óptima para el
objetivo, así que se recupera con **símplex dual** en pocas iteraciones. Como
las parejas son finitas, acaba; y acaba en el óptimo del programa lineal.

Ese óptimo continuo es una **cota**: ningún reparto en pasos de 0,01 con los
mismos límites da más net. Se redondea al paso, se recorta si el redondeo pasó
del tope y se pule con la búsqueda local de la v1 en pasos finos. La pantalla
dice a qué parte de la cota llega el resultado.

Mientras se cortan planos, cada solución provisional se acerca por una recta
desde un reparto que ya cumple el tope hasta donde la deja el valle (es
convexo, así que el tramo que cumple es un intervalo): eso da un reparto
guardable en todo momento, aunque el programa lineal todavía no haya acabado.
"""
from __future__ import annotations

from dataclasses import replace
from itertools import repeat
from math import ceil, floor
from operator import add, mul, sub
from random import Random
from time import monotonic
from typing import Callable

from .live_account_wallet_optimizer import (
    EPSILON, LOT_STEP, Limits, MoveLimit, OptimizationCancelled, Search, Snapshot, Strategy,
    lot_text, money_text, valley,
)

#: Tolerancia del símplex sobre filas y costes ya normalizados.
TOLERANCE = 1e-9
#: Valles que entran como corte en cada vuelta: los más hondos de los que pasan del tope.
CUTS_PER_ROUND = 8
#: Tope de vueltas de planos de corte.
MAX_ROUNDS = 400
#: Tope de pivotes de una resolución del símplex.
MAX_PIVOTS = 20000
#: Pivotes de una resolución a partir de los cuales se pasa a la regla de Bland, que no cicla.
BLAND_AFTER = 500
#: Pasos del pulido final, en pasos de lote.
POLISH_STEPS = (4, 2, 1)
#: Pasos con que se pulen las variantes al azar: sólo el fino, que es donde se diferencian.
TRIAL_STEPS = (1,)
#: Pasos hacia cada lado que prueba la inmersión cuando los dos vecinos no caben.
DIVE_REACH = 4
#: Redondeos al azar que se prueban después de la inmersión, el más cercano y hacia abajo.
ROUNDING_TRIALS = 6
#: Tiempo máximo para pulir variantes de redondeo; la primera (la inmersión) se pule siempre.
ROUNDING_SECONDS = 20.0
#: Semilla fija: las mismas variantes al azar cada vez. Cuántas se llegan a pulir depende del
#: tiempo máximo, así que en una máquina cargada puede salir otro reparto de net parecido.
ROUNDING_SEED = 20261220


class Infeasible(RuntimeError):
    """Ningún reparto dentro de los límites cumple el tope."""


class Simplex:
    """Máx. `c·x` con `A·x ≤ b` y `0 ≤ x ≤ u`, en tabla densa.

    Las cotas superiores son filas desde el principio, así que la base de
    holguras arranca factible. Cada corte añade una fila y una holgura; si
    deja la solución fuera, el símplex dual la devuelve dentro sin perder la
    optimalidad.
    """

    def __init__(self, costs: list[float], uppers: list[float]) -> None:
        self.n = count = len(costs)
        self.rows: list[list[float]] = []
        self.basis: list[int] = []
        for index, upper in enumerate(uppers):
            row = [0.0] * (2 * count + 1)
            row[index] = row[count + index] = 1.0
            row[-1] = upper
            self.rows.append(row)
            self.basis.append(count + index)
        self.objective = [-cost for cost in costs] + [0.0] * (count + 1)
        self.pivots = 0
        self._primal()

    @property
    def value(self) -> float:
        return self.objective[-1]

    def solution(self) -> list[float]:
        found = [0.0] * self.n
        for row, column in zip(self.rows, self.basis):
            if column < self.n:
                found[column] = max(0.0, row[-1])
        return found

    def _pivot(self, position: int, column: int) -> None:
        pivot = self.rows[position][column]
        row = [value / pivot for value in self.rows[position]]
        self.rows[position] = row
        for index, other in enumerate(self.rows):
            factor = other[column]
            if index != position and factor:
                self.rows[index] = list(map(sub, other, map(mul, row, repeat(factor))))
        factor = self.objective[column]
        if factor:
            self.objective = list(map(sub, self.objective, map(mul, row, repeat(factor))))
        self.basis[position] = column
        self.pivots += 1

    def _primal(self) -> None:
        for step in range(MAX_PIVOTS):
            costs = self.objective[:-1]
            if step < BLAND_AFTER:
                column = min(range(len(costs)), key=costs.__getitem__)
            else:
                column = next((index for index, cost in enumerate(costs) if cost < -TOLERANCE), 0)
            if costs[column] >= -TOLERANCE:
                return
            ratios = [(row[-1] / row[column], index) for index, row in enumerate(self.rows) if row[column] > TOLERANCE]
            if not ratios:
                raise RuntimeError("Programa lineal sin cota: falta un límite de lote")
            self._pivot(min(ratios)[1], column)
        raise RuntimeError("El símplex no converge")

    def _dual(self) -> None:
        for _ in range(MAX_PIVOTS):
            position = min(range(len(self.rows)), key=lambda index: self.rows[index][-1])
            row = self.rows[position]
            if row[-1] >= -TOLERANCE:
                return
            ratios = [
                (self.objective[column] / -value, column)
                for column, value in enumerate(row[:-1]) if value < -TOLERANCE
            ]
            if not ratios:
                raise Infeasible("Ningún reparto dentro de los límites cumple el tope")
            self._pivot(position, min(ratios)[1])
        raise RuntimeError("El símplex dual no converge")

    def clone(self) -> "Simplex":
        """Copia para probar un paso que puede dejar el problema sin solución."""
        copy = object.__new__(Simplex)
        copy.n, copy.pivots = self.n, self.pivots
        copy.rows = [row[:] for row in self.rows]
        copy.basis = self.basis[:]
        copy.objective = self.objective[:]
        return copy

    def fix(self, column: int, value: float) -> None:
        """Clava una variable en un valor: dos cortes, `x ≤ v` y `−x ≤ −v`."""
        unit = [0.0] * self.n
        unit[column] = 1.0
        self.add(unit, value)
        unit[column] = -1.0
        self.add(unit, -value)

    def add(self, coefficients: list[float], bound: float) -> None:
        """Añade `coeficientes · x ≤ cota`, ya expresada en la base actual."""
        for row in self.rows:
            row.insert(-1, 0.0)
        self.objective.insert(-1, 0.0)
        width = len(self.objective) - 1
        row = list(coefficients) + [0.0] * (width - self.n) + [bound]
        row[width - 1] = 1.0
        for position, column in enumerate(self.basis):
            factor = row[column]
            if factor:
                row = list(map(sub, row, map(mul, self.rows[position], repeat(factor))))
        self.rows.append(row)
        self.basis.append(width - 1)
        self._dual()
        self._primal()


def deepest_valleys(curve: list[float], limit: float, count: int) -> list[tuple[float, int, int]]:
    """`(hondura, máximo, fondo)` de los valles que pasan del tope, el más hondo primero.

    Un valle va de un máximo hasta que la curva lo recupera; su fondo es el
    punto más bajo entre medias. El más hondo es exactamente el valle máximo.
    """
    found = []
    peak = trough = 0
    depth = 0.0
    for index, value in enumerate(curve):
        if value >= curve[peak]:
            if depth > limit:
                found.append((depth, peak, trough))
            peak, trough, depth = index, index, 0.0
        elif curve[peak] - value > depth:
            depth, trough = curve[peak] - value, index
    if depth > limit:
        found.append((depth, peak, trough))
    return sorted(found, reverse=True)[:count]


class LinearSearch:
    """Planos de corte hasta el óptimo continuo, redondeo y pulido en la rejilla de la v1."""

    def __init__(self, strategies: list[Strategy], limits: Limits,
                 notify: Callable[[Snapshot], None] | None = None,
                 log: Callable[[str], None] | None = None,
                 cancelled: Callable[[], bool] | None = None) -> None:
        self.grid = Search(strategies, limits, None, log, cancelled)
        # La rejilla avisa de cada reparto que prueba; fuera sólo sale el mejor que cumple.
        self.outer = notify or (lambda snapshot: None)
        self.grid.notify = self._notify
        self.limits = limits
        self.movable = self.grid.movable()
        self.lows = [self.grid.bounds[index][0] for index in self.movable]
        self.highs = [self.grid.bounds[index][1] for index in self.movable]
        self.columns = [self.grid.columns[index] for index in self.movable]
        self.base = self.grid._curve(self._lots([0.0] * len(self.movable)))
        self.best: Snapshot | None = None
        self.cuts = 0
        self.trials = 0

    def _notify(self, snapshot: Snapshot) -> None:
        """Deja pasar el reparto si es el primero, si es el primero que cumple o si cumple y da más net."""
        best = self.best
        if best is None or snapshot.feasible and (not best.feasible or snapshot.net > best.net + EPSILON):
            self.best = snapshot
            self.outer(snapshot)

    def _lots(self, offsets: list[float]) -> list[float]:
        """Lotes de todas las estrategias a partir de lo que suma cada móvil sobre su mínimo."""
        lots = [strategy.lot for strategy in self.grid.strategies]
        for index, low, offset in zip(self.movable, self.lows, offsets):
            lots[index] = low + offset
        return lots

    def _curve(self, offsets: list[float]) -> list[float]:
        curve = self.base
        for column, offset in zip(self.columns, offsets):
            if offset:
                curve = list(map(add, curve, map(mul, column, repeat(offset))))
        return curve

    def _cut_row(self, peak: int, trough: int) -> tuple[list[float], float]:
        """La pareja máximo → fondo como restricción `fila · x ≤ cota`, normalizada para el símplex."""
        coefficients = [column[peak] - column[trough] for column in self.columns]
        bound = self.limits.max_drawdown - (self.base[peak] - self.base[trough])
        scale = max(map(abs, coefficients), default=0.0) or 1.0
        return [value / scale for value in coefficients], bound / scale

    def _cut(self, simplex: Simplex, peak: int, trough: int) -> None:
        simplex.add(*self._cut_row(peak, trough))
        self.cuts += 1

    def _on_grid(self, lots: list[float]) -> list[float]:
        return [
            min(max(round(lot / LOT_STEP) * LOT_STEP, low), high) if not strategy.locked else lot
            for lot, strategy, (low, high) in zip(lots, self.grid.strategies, self.grid.bounds)
        ]

    def _offer(self, anchor: list[float], target: list[float]) -> None:
        """El mejor reparto que cumple el tope en la recta del ancla a la solución provisional."""
        start, end = self._curve(anchor), self._curve(target)
        limit, low, high = self.limits.max_drawdown, 0.0, 1.0
        step = list(map(sub, end, start))

        def fits(share: float) -> bool:
            return valley(list(map(add, start, map(mul, step, repeat(share))))) <= limit

        if fits(high):
            low = high
        else:
            for _ in range(30):
                middle = (low + high) / 2
                low, high = (middle, high) if fits(middle) else (low, middle)
        lots = self._on_grid(self._lots([a + low * (b - a) for a, b in zip(anchor, target)]))
        curve = self.grid._curve(lots)
        self._notify(Snapshot(
            lots={strategy.key: round(lot, 6) for strategy, lot in zip(self.grid.strategies, lots)},
            net=curve[-1], drawdown=valley(curve), moves=self.cuts,
            feasible=valley(curve) <= limit + EPSILON, phase="Programación lineal: planos de corte",
            progress=self.grid.progress, bound=self.grid.bound,
        ))

    def _anchor(self) -> list[float] | None:
        """Un reparto que ya cumple el tope: el actual, recortado si hace falta."""
        if not self.grid.repair(fine=True):
            return None
        self._notify(self.grid.snapshot("Reparto de partida dentro del tope"))
        return [self.grid.lots[index] - low for index, low in zip(self.movable, self.lows)]

    def _check(self) -> None:
        if self.grid.cancelled():
            raise OptimizationCancelled("Mejora detenida")

    def _tighten(self, simplex: Simplex, report=None) -> list[float]:
        """Planos de corte hasta que la solución del programa lineal cumple el tope."""
        for round_number in range(1, MAX_ROUNDS + 1):
            self._check()
            offsets = simplex.solution()
            curve = self._curve(offsets)
            valleys = deepest_valleys(curve, self.limits.max_drawdown * (1 + 1e-9) + 1e-7, CUTS_PER_ROUND)
            if report:
                report(round_number, offsets, curve, valleys, simplex)
            if not valleys:
                return offsets
            for _depth, peak, trough in valleys:
                self._cut(simplex, peak, trough)
        self.grid.log(f"Tope de {MAX_ROUNDS} vueltas: se sigue con la última solución provisional")
        return simplex.solution()

    def solve(self, anchor: list[float] | None) -> tuple[Simplex, list[float]]:
        """El óptimo con lotes continuos, avisando de cada vuelta y del reparto guardable."""
        costs = [column[-1] for column in self.columns]
        scale = max(map(abs, costs), default=0.0) or 1.0
        simplex = Simplex([cost / scale for cost in costs], [high - low for high, low in zip(self.highs, self.lows)])
        first: list[float] = []

        def report(round_number, offsets, curve, valleys, simplex):
            excess = valleys[0][0] - self.limits.max_drawdown if valleys else 0.0
            first.append(max(excess, EPSILON)) if not first else None
            self.grid.progress = max(self.grid.progress, 0.1 + 0.5 * (1 - min(1.0, excess / first[0])))
            self.grid.bound = curve[-1]
            self.grid.log(
                f"Vuelta {round_number}: óptimo provisional net {money_text(curve[-1])} · valle "
                f"{money_text(valleys[0][0] if valleys else valley(curve))} · {self.cuts} cortes · {simplex.pivots} pivotes"
            )
            if anchor is not None:
                self._offer(anchor, offsets)

        return simplex, self._tighten(simplex, report)

    def _fix_step(self, simplex: Simplex, column: int, offset: float):
        """Clava una variable en el paso que cabe más cerca del óptimo; `(símplex, solución)` o None.

        Primero los dos pasos que la rodean; si ninguno cabe con lo ya clavado,
        los siguientes hacia los dos lados, hasta `DIVE_REACH` pasos.
        """
        units = offset / LOT_STEP
        top = round((self.highs[column] - self.lows[column]) / LOT_STEP)
        nearby = range(max(0, floor(units) - DIVE_REACH), min(top, ceil(units) + DIVE_REACH) + 1)
        for value in sorted(nearby, key=lambda candidate: abs(candidate - units)):
            target = value * LOT_STEP
            trial = simplex.clone()
            try:
                trial.fix(column, target)
                return trial, self._tighten(trial)
            except Infeasible:
                continue
        return None

    def dive(self, simplex: Simplex, offsets: list[float]) -> list[float] | None:
        """Lleva el óptimo continuo a 0,01 lote a lote, reoptimizando el resto tras cada paso.

        Es la inmersión de los resolvedores enteros: se clava la variable más
        cercana a su paso, el programa lineal recoloca las demás para
        compensar, y se repite. Las que ya caen en su paso se clavan juntas.
        """
        free = set(range(len(self.movable)))
        while free:
            self._check()
            distance = {column: abs(offsets[column] / LOT_STEP - round(offsets[column] / LOT_STEP)) for column in free}
            settled = [column for column in free if distance[column] < 1e-7]
            for column in settled:
                simplex.fix(column, round(offsets[column] / LOT_STEP) * LOT_STEP)
            free -= set(settled)
            if not free:
                break
            column = min(free, key=distance.get)
            step = self._fix_step(simplex, column, offsets[column])
            if step is None:
                self.grid.log(f"Inmersión: {self.grid.strategies[self.movable[column]].name} no cabe en ningún paso "
                              "cercano; el recorte y el pulido terminan las que faltan")
                return offsets
            simplex, offsets = step
            free.discard(column)
            done = len(self.movable) - len(free)
            self.grid.progress = 0.6 + 0.1 * done / len(self.movable)
            self.grid.log(f"Inmersión {done}/{len(self.movable)}: {self.grid.strategies[self.movable[column]].name} → "
                          f"{lot_text(self.lows[column] + offsets[column])} · óptimo con lo fijado net "
                          f"{money_text(self._curve(offsets)[-1])}")
        return self._tighten(simplex)

    def roundings(self, offsets: list[float], dived: list[float] | None) -> list[tuple[str, list[float]]]:
        """El óptimo continuo llevado a 0,01 de varias maneras: al más cercano, hacia abajo y al azar.

        En el redondeo al azar cada lote sube al paso de arriba con probabilidad
        igual a lo que le falta para llegar (Raghavan y Thompson): en media se
        queda en el óptimo continuo, y cada tirada cae en otra esquina.
        """
        continuous = self._lots(offsets)
        found = [("por inmersión", self._on_grid(self._lots(dived)))] if dived is not None else []
        found += [("al más cercano", self._on_grid(continuous)),
                 ("hacia abajo", self._on_grid([floor(lot / LOT_STEP + EPSILON) * LOT_STEP for lot in continuous]))]
        generator = Random(ROUNDING_SEED)
        for number in range(1, ROUNDING_TRIALS + 1):
            lots = []
            for lot in continuous:
                steps = lot / LOT_STEP
                lots.append((floor(steps) + (generator.random() < steps - floor(steps))) * LOT_STEP)
            found.append((f"al azar {number}", self._on_grid(lots)))
        return found

    def _trial(self, lots: list[float], sizes: tuple[int, ...]) -> tuple[float, bool]:
        """Recorta y pule una variante en silencio; `(net redondeado, cabe en el tope)`."""
        grid, log = self.grid, self.grid.log
        grid.log = lambda message: None
        try:
            grid.reset(lots)
            start = grid.net
            if not grid.repair(fine=True):
                return start, False
            grid.improve(sizes, (grid.progress, grid.progress))
        finally:
            grid.log = log
        self.trials += 1
        self._notify(grid.snapshot("Redondeo y pulido"))
        return start, True

    def _finish(self, simplex: Simplex, offsets: list[float]) -> None:
        """Inmersión y redondeos, cada uno recortado y pulido, dentro de un tiempo máximo."""
        grid, log = self.grid, self.grid.log
        try:
            dived = self.dive(simplex.clone(), offsets)
        except Infeasible:
            log("Inmersión sin salida: se sigue con los redondeos directos")
            dived = None
        candidates = self.roundings(offsets, dived)
        deadline = monotonic() + ROUNDING_SECONDS
        for number, (label, lots) in enumerate(candidates):
            self._check()
            if number and monotonic() > deadline:
                log(f"Tiempo de redondeo agotado tras {number} de {len(candidates)} variantes")
                break
            grid.progress = 0.7 + 0.28 * number / len(candidates)
            start, fits = self._trial(lots, POLISH_STEPS if number < 3 else TRIAL_STEPS)
            if not fits:
                log(f"Redondeo {label}: {money_text(start)} · no vuelve a caber en el tope")
                continue
            best = " · el mejor hasta ahora" if self.best and abs(self.best.net - grid.net) <= EPSILON else ""
            log(f"Redondeo {label}: {money_text(start)} → pulido {money_text(grid.net)} · valle "
                f"{money_text(grid.drawdown)}{best}")

    def _final(self, phase: str) -> Snapshot:
        best = self.best or self.grid.snapshot(phase)
        return replace(best, phase=phase, progress=1.0, bound=self.grid.bound, moves=self.cuts)

    def run(self) -> Snapshot:
        grid = self.grid
        grid.log(f"Partida (lotes a 0,01): net {money_text(grid.net)} · valle {money_text(grid.drawdown)} · "
                 f"tope {money_text(self.limits.max_drawdown)}")
        self._notify(grid.snapshot("Partida"))
        if not self.movable:
            return self._final("Sin lotes que mover")
        try:
            simplex, offsets = self.solve(self._anchor())
            grid.log(f"Óptimo con lotes continuos: net {money_text(grid.bound)} tras {self.cuts} cortes; "
                     "ningún reparto en pasos de 0,01 lo supera")
            self._finish(simplex, offsets)
            self._explore(simplex)
        except Infeasible as exc:
            grid.log(str(exc))
            grid.bound = None
            return self._final("Sin reparto posible")
        except MoveLimit:
            grid.log("Tope de movimientos alcanzado en el pulido")
        final = self._final("Terminado")
        share = final.net / final.bound if final.bound and final.bound > 0 else None
        grid.log(f"Final en pasos de 0,01: net {money_text(final.net)} · valle {money_text(final.drawdown)} · "
                 f"{self.trials} redondeos pulidos" + (f" · {money_text(share * 100)} % de la cota" if share else ""))
        return final

    def _explore(self, simplex: Simplex) -> None:
        """Después del redondeo la v2 termina; la v3 recorre aquí las combinaciones."""
