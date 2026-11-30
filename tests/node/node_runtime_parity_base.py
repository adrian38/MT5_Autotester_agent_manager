from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.agent_projects import IC_PROJECT_CANDIDATES  # noqa: E402
# Reexportado: las pruebas de paridad localizaban los modulos del manager con
# `MANAGER_ROOT / "mt5_manager" / f"{name}.py"`, que dejo de resolver al
# repartir el paquete por dominios. Entran por la misma puerta que ya usaban.
from tools.package_layout import (  # noqa: E402,F401
    domain_sources, module_path, module_source,
)

MANAGER_ROOT = Path(__file__).parents[2]
MANAGER_RULES = tuple(
    module_path(name)
    for name in (
        "portfolio_service",
        "portfolio_proposals",
        "portfolio_source_connection",
        "portfolio_source_saved",
        "portfolio_source_quarantine",
        "portfolio_coordinator_saved",
    )
)
def manager_node_source() -> str:
    """El nodo del manager entero, sea cual sea el numero de ficheros.

    `node.py` se partio en `node_settings`, `node_commands` y `node_snapshots`,
    y despues los once bajaron a `mt5_manager/node/`. La paridad compara
    criterios, no ficheros: se leen todos juntos para que ni partirlos ni
    moverlos vuelva a romper la guarda. `domain_sources` recorre el paquete
    entero, asi que el `glob("node*.py")` sobre la raiz —que al mover el dominio
    habria devuelto cero ficheros **y seguido en verde**— ya no decide nada.
    """
    return domain_sources("node")


def _fork_source(project: Path, pattern: str) -> str:
    """Todos los módulos del runtime del agente que empiezan por `pattern`.

    La copia de cada agente también se parte: ICTrading repartió `node.py` en
    once `node*.py` y `live_audit.py` en nueve `live_audit*.py`. Leer un solo
    fichero hacía fallar la paridad por criterios que el fork sí tiene, que es
    la cara ruidosa del mismo fallo que vuelve verde una guarda vacía.
    """
    runtime = project / "manager_node_runtime"
    return "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in sorted(runtime.glob(f"{pattern}*.py"))
    )


def fork_node_source(project: Path) -> str:
    """El nodo del agente entero, sea cual sea el número de ficheros."""
    return _fork_source(project, "node")


def fork_node_tests(project: Path, topic: str = "") -> list[Path]:
    """Las pruebas del nodo embebido del agente, planas o repartidas.

    ICTrading repartió su `tests/` en subpaquetes el 2026-11-11 y sus pruebas
    del nodo pasaron de `tests/test_manager_node_lifecycle.py` a
    `tests/manager_node/test_lifecycle.py`; AXI, RoboForex y Vantage siguen
    planas. El `glob("test_manager_node_*.py")` sobre un solo nivel dejó de
    encontrarlas: donde alimentaba un `assertTrue` la guarda se puso roja —doce
    pruebas— y donde sólo alimentaba un bucle habría pasado en vacío. Lo que
    identifica una prueba del nodo es que `manager_node` esté en su ruta, en el
    nombre del fichero o en la carpeta que lo contiene, así que las dos formas
    entran y la guarda deja de depender del reparto.

    `topic` es el trozo de nombre que comparten las dos formas: `lifecycle`
    vale para `test_manager_node_lifecycle.py` y para
    `manager_node/test_lifecycle.py`.
    """
    root = project / "tests"
    return [
        path for path in sorted(root.rglob("test_*.py"))
        if "manager_node" in path.relative_to(root).as_posix() and topic in path.stem
    ]


def fork_node_tests_source(project: Path, topic: str = "") -> str:
    """El texto de esas pruebas, o sólo de las que tratan un tema.

    Devuelve la cadena vacía cuando no hay ninguna, de modo que el `assertIn`
    de quien llama falle con su propio mensaje en vez de reventar con
    `FileNotFoundError` por una ruta que ya no existe.
    """
    return "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in fork_node_tests(project, topic)
    )


def fork_live_audit_source(project: Path) -> str:
    """El auditor real del agente entero, sea cual sea el número de ficheros."""
    return _fork_source(project, "live_audit")


def fork_live_account_source(project: Path) -> str:
    """El sondeo de cuentas del agente, que no entra en `live_audit*`.

    Son dos familias de ficheros a propósito: el sondeo se mantiene **sin un
    solo import del auditor** para poder portarse idéntico. Por eso tampoco lo
    alcanzaba ninguna paridad hasta que una tuvo algo que comprobar ahí.
    """
    return _fork_source(project, "live_account")


def manager_snapshot_source() -> str:
    """El sondeo del manager entero, la otra mitad de `fork_live_account_source`.

    La tanda salió a `live_account_snapshot_batch` el 2026-11-30, y con ella
    `self._honour_snapshot_stop()`: una guarda que leyera sólo
    `live_account_snapshot` daría por perdido lo que sólo cambió de fichero.
    """
    return module_source("live_account_snapshot") + module_source("live_account_snapshot_batch")


def fork_portfolio_source(project: Path) -> str:
    """Las reglas de portafolio del agente, `portfolio_save` y lo que salió de él."""
    return _fork_source(project, "portfolio")


FORK_CANDIDATES = IC_PROJECT_CANDIDATES + (
    Path(r"G:\TRADING_AXI\MT5_Autotester_agent_AXI"),
    Path(r"F:\TRADING\MT5_Autotester_agent_AXI"),
    Path(r"G:\TRADING\MT5_Autotester_agent"),
    Path(r"I:\TRADING\MT5_Autotester_agent_Vantage"),
)
"""Las copias de IC primero: varias pruebas usan `FORK_CANDIDATES[0]` como «IC».

Las rutas de IC viven en `tools.agent_projects` porque `tools/verify_project.py`
necesita las mismas para ejecutar su contrato focal, y dos listas se separan.
"""


def _reachable_forks() -> list[tuple[Path, str]]:
    """Las copias que esta sesión puede **leer**, no sólo las que existen.

    Un checkout de otro perfil de Windows se deja mirar (`is_file()` dice que
    sí) y niega la lectura: `glob` devuelve la carpeta vacía sin error, así que
    la copia entraba con el fuente en blanco y cada prueba reventaba con
    `PermissionError` en su primer `read_text`. Eso no es divergencia, es una
    copia inalcanzable: se omite y `_assert_on_every_fork` la nombra.
    """
    found: list[tuple[Path, str]] = []
    for project in FORK_CANDIDATES:
        rules = project / "manager_node_runtime" / "portfolio_save.py"
        try:
            if rules.is_file():
                rules.read_text(encoding="utf-8", errors="replace")
                found.append((project, fork_portfolio_source(project)))
        except OSError:
            continue
    return found


class NodeRuntimeForkParityBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manager_source = "\n".join(
            path.read_text(encoding="utf-8") for path in MANAGER_RULES
        )
        cls.forks = _reachable_forks()

    def _assert_absent(self, source: str, pattern: str, message: str) -> None:
        if re.search(pattern, source):
            self.fail(message)

    def _assert_present(self, source: str, pattern: str, message: str) -> None:
        if not re.search(pattern, source):
            self.fail(message)

    def _assert_on_every_fork(self, check, description: str) -> None:
        if not self.forks:
            self.skipTest(
                "Ninguna copia de manager_node_runtime/ es alcanzable en este equipo; "
                f"buscadas: {', '.join(str(path) for path in FORK_CANDIDATES)}"
            )
        for project, source in self.forks:
            with self.subTest(fork=str(project)):
                check(project, source)
        verified = {str(project) for project, _ in self.forks}
        missing = [str(path) for path in FORK_CANDIDATES if str(path) not in verified]
        if missing:
            print(
                f"\n[paridad] {description}: copias no verificadas por no estar montadas "
                "o no dejarse leer: "
                f"{', '.join(missing)}"
            )
