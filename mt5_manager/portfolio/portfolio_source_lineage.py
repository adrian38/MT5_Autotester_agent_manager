"""El árbol de un candidato: padre, hermanos, hijos y las demás ramas.

El agente enlaza a un hijo con su padre de dos formas, y las dos cuentan:

- **Generación normal:** `candidates.seed_path` es la ruta del padre. Si esa
  ruta es el set de otro candidato, el padre es ése; si es un fichero de
  semillas (`sets/ubs_ready/...`), es la raíz y no hay nada por encima.
- **Lote guiado:** el lote deja una copia del padre **por hijo**, llamada como
  el hijo (`outputs/guided_batches/<lote>/<huella>.parent.set`), así que esa
  ruta no enlaza nada. El padre de verdad es el `parent_candidate_id` del
  `batch.json` del lote, y el número del hijo en la memoria sale de su
  `run.json` (`candidate_ids`).

Esto sólo **lee**: excluir a los que se marquen es la llamada `exclude` de
siempre, una por estrategia, así que no hay nada que portar al nodo.
"""
from __future__ import annotations

import json
from collections import deque
from pathlib import Path
from typing import Any, Callable

from ..common import safe_int

PROJECT_ROOTS = ("outputs", "sets", "reports", "configs", "assets")

RELATION_LABELS = {
    "parent": "Padre",
    "ancestor": "Antecesor",
    "child": "Hijo",
    "descendant": "Descendiente",
    "branch": "Otra rama",
}
RELATION_ORDER = tuple(RELATION_LABELS)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def guided_parents(project: Path) -> dict[int, int]:
    """Hijo → padre de todos los lotes guiados del proyecto.

    Se recorren todos porque el mismo padre se explora en varios: en AXI, 107
    de 337 padres guiados aparecen en más de uno. Un lote sin manifiesto o sin
    `run.json` no aporta nada: mejor no ofrecer parientes que inventarlos.
    """
    folder = Path(project) / "outputs" / "guided_batches"
    try:
        lots = sorted(folder.iterdir())
    except OSError:
        return {}
    parents: dict[int, int] = {}
    for lot in lots:
        numbers = {
            str(key).casefold(): safe_int(value, 0)
            for key, value in (_read_json(lot / "run.json").get("candidate_ids") or {}).items()
        }
        for item in _read_json(lot / "batch.json").get("candidates") or []:
            child = numbers.get(str(item.get("fingerprint") or "").casefold(), 0)
            parent = safe_int(item.get("parent_candidate_id"), 0)
            if child > 0 and parent > 0:
                parents[child] = parent
    return parents


def lineage_key(path: Any) -> str:
    """La ruta comparable entre la memoria del agente y la del manager.

    Igual que `_resolve_source_path`, se corta desde la carpeta conocida del
    proyecto: la memoria trae la letra de unidad de la máquina del agente.
    """
    parts = [part for part in str(path or "").replace("\\", "/").casefold().split("/") if part]
    for root in PROJECT_ROOTS:
        if root in parts:
            return "/".join(parts[parts.index(root):])
    return "/".join(parts)


class Lineage:
    """Quién es padre de quién en una memoria, con las dos formas de enlace."""

    def __init__(self, rows: list[dict[str, Any]], guided: dict[int, int]) -> None:
        self.rows = {safe_int(row.get("id"), 0): row for row in rows}
        by_set = {lineage_key(row.get("set_path")): ident for ident, row in self.rows.items()}
        self.parent_of: dict[int, tuple[str, Any]] = {}
        self.children_of: dict[tuple[str, Any], list[int]] = {}
        for ident, row in self.rows.items():
            seed = lineage_key(row.get("seed_path"))
            if ident in guided:
                key: tuple[str, Any] = ("candidate", guided[ident])
            elif not seed:
                # Sin padre anotado no hay parentesco: cada uno, solo.
                key = ("orphan", ident)
            elif seed in by_set and by_set[seed] != ident:
                key = ("candidate", by_set[seed])
            else:
                key = ("seed", seed)
            self.parent_of[ident] = key
            self.children_of.setdefault(key, []).append(ident)

    def climb(self, origin: int, same: Callable[[int], bool]) -> tuple[list[int], tuple[str, Any]]:
        """Los antecesores del mismo símbolo, del padre hacia arriba, y la raíz."""
        chain: list[int] = []
        key = self.parent_of.get(origin, ("seed", ""))
        while key[0] == "candidate" and key[1] in self.rows and same(key[1]) and key[1] not in chain:
            chain.append(key[1])
            key = self.parent_of[key[1]]
        return chain, key

    def _below(self, start: tuple[str, Any], same: Callable[[int], bool]) -> list[int]:
        """Todo lo que cuelga de `start` sin salir del símbolo."""
        found: list[int] = []
        seen: set[int] = set()
        queue = deque([start])
        while queue:
            for child in self.children_of.get(queue.popleft(), []):
                if child not in seen and same(child):
                    seen.add(child)
                    found.append(child)
                    queue.append(("candidate", child))
        return found

    def tree(self, origin: int, same: Callable[[int], bool]) -> dict[int, str]:
        """Cada pariente del árbol con su relación; ni el origen ni sus hermanos.

        Se queda dentro del símbolo **a propósito**, como los hermanos: un
        mismo padre explora varios, y arrastrar a ésos por lo que hizo otro
        símbolo sería otra decisión.
        """
        if origin not in self.rows:
            return {}
        chain, root = self.climb(origin, same)
        mine = set(self._below(("candidate", origin), same))
        siblings_key = self.parent_of[origin]
        relations: dict[int, str] = {}
        for ident in self._below(root, same):
            if ident == origin or self.parent_of[ident] == siblings_key:
                continue
            if chain and ident == chain[0]:
                relations[ident] = "parent"
            elif ident in chain:
                relations[ident] = "ancestor"
            elif ident in mine:
                is_child = self.parent_of[ident] == ("candidate", origin)
                relations[ident] = "child" if is_child else "descendant"
            else:
                relations[ident] = "branch"
        return relations
