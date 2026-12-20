"""Motor v3 de Mejorar: las combinaciones en pasos de 0,01, por ramificación y poda.

La v2 da el óptimo con lotes continuos y lo redondea. Entre ese redondeo y la
cota continua queda un hueco, y en él están las combinaciones en pasos de 0,01
que el redondeo no visita. Probarlas todas no se puede: con quince estrategias
movibles son del orden de 10²⁴.

La v3 las recorre por **ramificación y poda** (Land y Doig), que es lo que
hacen los resolvedores enteros. Una rama es un conjunto de combinaciones: las
que tienen cada lote dentro de un intervalo. Su programa lineal, con los mismos
planos de corte, dice cuánto net puede dar como mucho cualquiera de ellas. Si
eso no supera al mejor reparto ya encontrado, la rama entera se descarta sin
mirar ninguna de sus combinaciones. Si lo supera, se elige el lote más lejos de
su paso de 0,01 y se parte en dos: «como mucho el paso de abajo» y «como poco
el de arriba». Siempre se abre primero la rama que más promete, así que la
cota global baja en cada paso y, si se acaban las ramas, el mejor reparto está
**demostrado** óptimo.

El usuario fija el tope de ramas que se abren. Al llegar, el resultado dice
entre qué dos cifras está el mejor reparto posible.

Los planos de corte valen para todas las ramas, así que los que aparecen en una
se añaden a la raíz y las siguientes ya nacen con ellos. Cada rama se
reconstruye desde la raíz con sus intervalos: guardar la tabla de cada rama
abierta costaría cientos de megas.
"""
from __future__ import annotations

import heapq
from dataclasses import replace
from math import ceil, floor
from time import monotonic

from .live_account_wallet_optimizer import EPSILON, LOT_STEP, Search, Snapshot, money_text, valley
from .live_account_wallet_optimizer_lp import Infeasible, LinearSearch, Simplex

#: Tiempo máximo de la exploración, por si el tope de ramas es demasiado para la máquina.
MAX_SECONDS = 900.0
#: Cada cuántas ramas se escribe una línea de log y se mueve la barra.
LOG_EVERY = 25
#: Una rama que no puede dar ni un céntimo más que el mejor reparto no se abre.
MIN_GAIN = 0.01
#: Distancia a su paso de 0,01, en pasos, por debajo de la cual un lote ya está en él.
ON_STEP = 1e-6
#: Parte de la barra que ocupa la v2 antes de explorar.
LINEAR_SHARE = 0.4


class CombinationSearch(LinearSearch):
    """La v2 hasta el redondeo y, después, ramificación y poda sobre los pasos de 0,01."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.pool: list[tuple[list[float], float]] = []
        self.shared = 0
        self.recording = False
        self.explored = 0
        self.started = 0.0
        self.tops = [round((high - low) / LOT_STEP) for high, low in zip(self.highs, self.lows)]

    # -------------------------------------------------------------- avisos

    def _share(self) -> float:
        """Fracción de la exploración hecha: por ramas o por tiempo, lo que vaya antes."""
        budget = max(1, self.limits.max_combinations)
        return min(1.0, max(self.explored / budget, (monotonic() - self.started) / MAX_SECONDS))

    def _progress(self) -> float:
        if self.recording:
            return LINEAR_SHARE + (0.99 - LINEAR_SHARE) * self._share()
        return LINEAR_SHARE * self.grid.progress

    def _notify(self, snapshot: Snapshot) -> None:
        super()._notify(replace(snapshot, progress=self._progress()))

    def _pulse(self, bound: float, open_count: int) -> None:
        """Mueve la barra y la cota aunque no haya reparto nuevo, y escribe cómo va."""
        self.grid.bound = max(bound, self.best.net)
        self.best = replace(self.best, progress=self._progress(), bound=self.grid.bound,
                            moves=self.explored, phase="Combinaciones en pasos de 0,01")
        self.outer(self.best)
        self.grid.log(f"Combinaciones: {self.explored} ramas · {open_count} abiertas · mejor net "
                      f"{money_text(self.best.net)} · el mejor posible no pasa de {money_text(self.grid.bound)}")

    # -------------------------------------------------------------- ramas

    def _cut(self, simplex: Simplex, peak: int, trough: int) -> None:
        row = self._cut_row(peak, trough)
        if self.recording:
            self.pool.append(row)
        simplex.add(*row)
        self.cuts += 1

    def _branch(self, offsets: list[float]) -> int | None:
        """El lote más lejos de su paso de 0,01; None si todos están en el suyo."""
        distance = [abs(offset / LOT_STEP - round(offset / LOT_STEP)) for offset in offsets]
        column = max(range(len(offsets)), key=distance.__getitem__, default=None)
        return column if column is not None and distance[column] > ON_STEP else None

    def _node(self, root: Simplex, box: dict[int, tuple[int, int]]) -> list[float]:
        """Resuelve una rama desde la raíz: cortes compartidos, intervalos de la rama y planos nuevos."""
        while self.shared < len(self.pool):
            root.add(*self.pool[self.shared])
            self.shared += 1
        simplex = root.clone()
        for column, (low, high) in box.items():
            if low > 0:
                row = [0.0] * len(self.movable)
                row[column] = -1.0
                simplex.add(row, -low * LOT_STEP)
            if high < self.tops[column]:
                row = [0.0] * len(self.movable)
                row[column] = 1.0
                simplex.add(row, high * LOT_STEP)
        return self._tighten(simplex)

    def _candidate(self, offsets: list[float]) -> None:
        """La rama redondeada al paso más cercano; si cumple y gana, se pule y pasa a ser el mejor."""
        lots = self._on_grid(self._lots(offsets))
        curve = self.grid._curve(lots)
        if valley(curve) > self.limits.max_drawdown + EPSILON or curve[-1] <= self.best.net + MIN_GAIN:
            return
        before = self.best.net
        self.grid.moves = 0  # el tope de movimientos es por pulido, no por toda la exploración
        self._trial(lots, (1,))
        if self.best.net > before + EPSILON:
            self.grid.log(f"Rama {self.explored}: nuevo mejor reparto, net {money_text(self.best.net)} "
                          f"(+{money_text(self.best.net - before)})")

    def _children(self, root: Simplex, box: dict, offsets: list[float], column: int):
        """Las dos mitades de una rama, partida por el lote `column`, con su cota y su solución."""
        units = offsets[column] / LOT_STEP
        low, high = box.get(column, (0, self.tops[column]))
        for part in ((low, floor(units)), (ceil(units), high)):
            self._check()
            self.explored += 1
            child = {**box, column: part}
            try:
                solution = self._node(root, child)
            except Infeasible:
                continue
            self._candidate(solution)
            yield self._curve(solution)[-1], child, solution

    def _explore(self, root: Simplex) -> None:
        if not self.best or not self.best.feasible or self.limits.max_combinations <= 0:
            return
        self.pool, self.recording, self.shared, self.started = [], True, 0, monotonic()
        start, solution = self.best.net, root.solution()
        heap = [(-self._curve(solution)[-1], 0, {}, solution)]
        counter = 0
        self.grid.log(f"Combinaciones en pasos de 0,01: hasta {self.limits.max_combinations} ramas, "
                      f"partiendo del mejor redondeo ({money_text(start)})")
        pulse = LOG_EVERY
        while heap and -heap[0][0] > self.best.net + MIN_GAIN and self._share() < 1.0:
            _bound, _order, box, offsets = heapq.heappop(heap)
            column = self._branch(offsets)
            if column is None:
                continue
            for bound, child, solution in self._children(root, box, offsets, column):
                if bound > self.best.net + MIN_GAIN and self._branch(solution) is not None:
                    counter += 1
                    heapq.heappush(heap, (-bound, counter, child, solution))
            if self.explored >= pulse:
                pulse = self.explored + LOG_EVERY
                self._pulse(-heap[0][0] if heap else self.best.net, len(heap))
        self._close(heap, start)

    def _close(self, heap: list, start: float) -> None:
        """Cota final y resumen: demostrado óptimo si no quedan ramas que puedan ganar."""
        pending = [-entry[0] for entry in heap if -entry[0] > self.best.net + MIN_GAIN]
        self.grid.bound = max(pending + [self.best.net])
        gain = money_text(self.best.net - start)
        if not pending:
            self.grid.log(f"Combinaciones: {self.explored} ramas y ninguna queda abierta. Óptimo demostrado: "
                          f"ningún reparto en pasos de 0,01 da más de {money_text(self.best.net)} (+{gain} sobre el redondeo)")
        else:
            self.grid.log(f"Tope alcanzado tras {self.explored} ramas: el mejor reparto posible está entre "
                          f"{money_text(self.best.net)} y {money_text(self.grid.bound)} (+{gain} sobre el redondeo)")
        self.recording = False


#: Los motores que elige la pantalla; el primero es el de por defecto.
ENGINES = {
    "v3": {"label": "v3 · Combinaciones", "search": CombinationSearch},
    "v2": {"label": "v2 · Programación lineal", "search": LinearSearch},
    "v1": {"label": "v1 · Búsqueda por pasos", "search": Search},
}
