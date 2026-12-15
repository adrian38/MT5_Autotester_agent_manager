"""Excluir una estrategia en todos los portafolios del bróker que la tienen.

`portfolio_shared` dice quién la comparte; aquí se escribe en cada uno y se
deja el aviso en la campana. La exclusión que pidió el usuario no pasa por
aquí: se hace antes, por su camino de siempre, y un fallo al propagarla nunca
la deshace. Se cuenta, en la respuesta y en el aviso.
"""
from __future__ import annotations

import sqlite3
import sys
import urllib.error
import urllib.parse
from typing import Any, Callable

from . import candidate_verdict
from ..common import safe_int
from .portfolio_job_notices import notice_link
from .portfolio_scope import normalize_portfolio_scope
from .portfolio_shared import excluded_elsewhere, portfolio_labels, shared_copies, shared_exclusions
from .portfolio_source import PortfolioSource

READ_ERRORS = (ValueError, OSError, sqlite3.Error)
WRITE_ERRORS = (*READ_ERRORS, urllib.error.URLError, TimeoutError)
MAXIMUM_NAMED = 6
ORIGIN_NOT_STORED = "excluida, pero hay que reiniciar el agente para que guarde desde dónde"


def _named(labels: list[str]) -> str:
    """«#1, #2 y #3», sin volcar veinte mensuales en un aviso de escritorio."""
    shown = list(labels[:MAXIMUM_NAMED])
    if len(labels) > MAXIMUM_NAMED:
        shown.append(f"{len(labels) - MAXIMUM_NAMED} más")
    return shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} y {shown[-1]}"


class PortfolioCoordinatorSharedMixin:
    def shared_strategies(
        self, node_id: str, scope: str, payload: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Lo que se le enseña al usuario antes de excluir: sólo los vigentes.

        Una mejora o un arreglo deja atrás al portafolio del que sale. A los
        superados la exclusión les llega igual, pero no son «otro portafolio».
        Los mensuales tampoco entran.
        """
        rows = [
            {**row, "portfolios": [
                copy for copy in row["portfolios"] if copy["counts"]
            ]}
            for row in self._every_copy(node_id, scope, payload)
        ]
        return [row for row in rows if row["portfolios"]]

    def _every_copy(
        self, node_id: str, scope: str, payload: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Las estrategias pedidas que están en más portafolios, y en cuáles.

        Grid queda fuera: su cuarentena es sólo suya y no toca a nadie más.
        """
        node = self._node(node_id)
        if normalize_portfolio_scope(scope) == "grid" or not str(
            node.get("portfolio_project_dir") or ""
        ).strip():
            return []
        paths = payload.get("set_paths") or [payload.get("set_path") or payload.get("set_id")]
        origin = safe_int(payload.get("portfolio_id") or payload.get("source_portfolio_id"), 0)
        return [
            row for row in shared_copies(PortfolioSource(node), paths, origin) if row["portfolios"]
        ]

    def shared_exclusions(self, node_id: str) -> list[dict[str, Any]]:
        """Lo excluido en ese bróker que está en más de un portafolio."""
        node = self._node(node_id)
        if not str(node.get("portfolio_project_dir") or "").strip():
            raise ValueError("El manager no tiene acceso a los portafolios de este bróker")
        return shared_exclusions(PortfolioSource(node))

    def shared_plan(self, node_id: str, scope: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Lo que habrá que propagar, leído **antes** de excluir.

        Después ya no se distingue a quien acaba de quedar excluido de quien lo
        estaba. No poder leerlo no impide excluir, pero tiene que decirse.
        """
        origin = safe_int(payload.get("portfolio_id") or payload.get("source_portfolio_id"), 0)
        plan = {"origin_id": origin, "strategies": [], "error": ""}
        try:
            plan["strategies"] = self._every_copy(node_id, scope, payload)
        except READ_ERRORS as exc:
            plan["error"] = f"No se pudo comprobar si está en otros portafolios: {exc}"
            sys.stderr.write(f"[exclusion] {node_id}: {plan['error']}\n")
        return plan

    def quarantined_plan(self, node_id: str, scope: str, quarantine_key: Any) -> dict[str, Any]:
        """El plan de una reintegración, que sólo trae la clave de cuarentena."""
        empty = {"origin_id": 0, "strategies": [], "error": ""}
        node = self._node(node_id)
        if normalize_portfolio_scope(scope) == "grid" or not node.get("portfolio_project_dir"):
            return empty
        try:
            row = next((
                item for item in PortfolioSource(node).quarantine_rows()
                if str(quarantine_key) in {str(item["quarantine_key"]), str(item["id"])}
            ), None)
        except READ_ERRORS:
            return empty
        return self.shared_plan(node_id, scope, {"set_path": row["set_path"]}) if row else empty

    def propagate_exclusion(
        self, node_id: str, plan: dict[str, Any], reason_code: Any = candidate_verdict.MANUAL,
    ) -> dict[str, Any]:
        """Excluye la estrategia en los demás portafolios y lo avisa."""
        origin = int(plan["origin_id"])

        def write(copy: dict[str, Any]) -> str:
            if copy["manual"]:
                value = self._manual_exclusion(node_id, copy, "exclude", origin)
                return "" if value.get("source_portfolio_id") == origin else ORIGIN_NOT_STORED
            self._write_on_node(node_id, "/api/v1/portfolios/exclude", {
                "scope": copy["scope"], "set_path": copy["set_path"],
                "reason_code": candidate_verdict.normalize_reason_code(reason_code),
                "source_portfolio_id": origin,
                "pool_member": {
                    key: copy[key] for key in ("set_path", "candidate_id", "symbol", "timeframe")
                },
            })
            return ""

        return self._propagate(
            node_id, plan, write, exclude=True,
            pending=lambda copy: not copy["excluded_since"],
        )

    def propagate_reinstatement(self, node_id: str, plan: dict[str, Any]) -> dict[str, Any]:
        """Reintegra las copias, menos las que llevan su propio veredicto.

        Un rechazo por degradación borró etapas del candidato: lo decidió otra
        pantalla y se levanta allí, no porque vuelva una copia manual.
        """
        def write(copy: dict[str, Any]) -> str:
            if copy["manual"]:
                self._manual_exclusion(node_id, copy, "reinstate", 0)
                return ""
            if copy["reason_code"] != candidate_verdict.MANUAL:
                raise ValueError(
                    f"sigue excluida por «{candidate_verdict.REASON_LABELS[copy['reason_code']]}»"
                )
            self.requalify(node_id, "full_history", copy["quarantine_key"], "pool")
            return ""

        return self._propagate(
            node_id, plan, write, exclude=False,
            # Las del mismo fichero vuelven solas al levantarse la cuarentena.
            pending=lambda copy: bool(copy["excluded_since"]) and not copy["same_file"],
        )

    def _propagate(
        self, node_id: str, plan: dict[str, Any], write: Callable[[dict[str, Any]], str],
        *, exclude: bool, pending: Callable[[dict[str, Any]], bool],
    ) -> dict[str, Any]:
        outcome: dict[str, Any] = {"applied": [], "failed": [], "error": plan["error"]}
        changed = False
        for strategy in plan["strategies"]:
            applied: list[str] = []
            failed: list[str] = []
            written: dict[str, str] = {}
            for copy in filter(pending, strategy["portfolios"]):
                key = copy["file_key"]
                if not copy["same_file"] and key not in written:
                    try:
                        written[key] = write(copy)
                    except WRITE_ERRORS as exc:
                        failed.append(f"{copy['label']}: {exc}")
                        continue
                changed = True
                # Al superado y al mensual les llega, pero no se anuncia.
                if copy["counts"]:
                    applied.append(copy["label"])
                if note := written.get(key):
                    failed.append(f"{copy['label']}: {note}")
            outcome["applied"].extend(label for label in applied if label not in outcome["applied"])
            outcome["failed"].extend(failed)
            if applied or failed:
                self._announce_shared(node_id, plan, strategy, applied, failed, exclude)
        if changed:
            self.invalidate_after_exclusion(node_id)
        return outcome

    def _manual_exclusion(
        self, node_id: str, copy: dict[str, Any], operation: str, origin: int,
    ) -> dict[str, Any]:
        return self._write_on_node(node_id, "/api/v1/portfolios/manual-members", {
            "operation": operation, "portfolio_id": copy["portfolio_id"],
            "set_path": copy["set_path"], "source_portfolio_id": origin,
        })

    def _write_on_node(self, node_id: str, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        status, value = self._post_to_node(self._node(node_id), path, payload, timeout=120)
        if status >= 400 or not isinstance(value, dict):
            error = value.get("error") if isinstance(value, dict) else value
            raise ValueError(str(error or f"el nodo devolvió HTTP {status}"))
        return value

    def _announce_shared(
        self, node_id: str, plan: dict[str, Any], strategy: dict[str, Any],
        applied: list[str], failed: list[str], exclude: bool,
    ) -> None:
        """Deja en la campana a qué otros portafolios ha llegado el cambio."""
        if self.notifications is None:
            return
        action = "excluida" if exclude else "reintegrada"
        origin_id = int(plan["origin_id"])
        node = self._node(node_id)
        origin = portfolio_labels(PortfolioSource(node), [origin_id]).get(origin_id, "")
        market = " ".join(filter(None, (strategy["symbol"], strategy["timeframe"])))
        message = f"{market} · {strategy['set_name']}: {action} desde " + (
            f"el portafolio {origin}." if origin else "la gestión de estrategias."
        )
        if applied:
            message += f" Queda {action} también en {_named(applied)}."
        if failed:
            message += f" Pendiente en {_named(failed)}."
        # El enlace, al primero que cuenta; si sólo falló otro, a ése.
        first = min(strategy["portfolios"], key=lambda copy: not copy["counts"])
        link = (
            f"/manual_portfolios.html?node={urllib.parse.quote(node_id, safe='')}"
            f"&portfolio={first['portfolio_id']}"
            if first["manual"] else notice_link(first["scope"], node_id)
        )
        self.notifications.add(
            "warning" if failed else "info",
            f"Estrategia {action} en varios portafolios", message,
            node_id=node_id, node_name=str(node.get("name") or node_id),
            portfolio_id=origin_id, kind="strategy_shared_exclusion",
            link=link, link_text="Ver el portafolio",
        )

    def already_excluded(self, node_id: str, portfolio_id: int) -> list[dict[str, Any]]:
        """Lo que trae una cartera recién tocada y ya estaba excluido en el bróker."""
        node = self._node(node_id)
        if not str(node.get("portfolio_project_dir") or "").strip() or portfolio_id < 1:
            return []
        try:
            return list(excluded_elsewhere(PortfolioSource(node), portfolio_id).values())
        except READ_ERRORS:
            return []
