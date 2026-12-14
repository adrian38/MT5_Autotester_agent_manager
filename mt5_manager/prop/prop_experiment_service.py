"""Coordinador aislado de Experimenta Prop; nunca escribe en los agentes."""

from __future__ import annotations

import threading
import time
from collections import Counter, deque
from pathlib import Path
from typing import Any, Callable

from ..common import load_json, safe_float, save_json, utc_now
from .prop_compositions import PropCompositionArchive, composition_snapshot
from .prop_execution import SYMBOL_CONTRACT_UNAVAILABLE
from .prop_experiment_cache import PropEvidenceCache
from .prop_experiment_engine import SearchResult, evaluate, result_payload, search
from .prop_experiment_engine_v2 import search_v2
from .prop_experiment_engine_v3 import search_v3
from .prop_experiment_engine_v4 import search_v4
from .prop_experiment_inputs import load_executable
from .prop_experiment_periods import (
    PHASE_ONE_FIRST_DAY, PHASE_ONE_FROM, PHASE_ONE_LAST_DAY, PHASE_ONE_TO,
    PHASE_THREE_FROM, PHASE_THREE_TO,
    PHASE_TWO_FROM, PHASE_TWO_TO, completed_phase_one, replay_window,
)
from .prop_experiment_pool import load_inventory
from .prop_experiment_reporting import attempt_analysis, phase_one_analysis
from .prop_monthly_target import MONTHLY_APPROVAL_TARGET
from .prop_phase_one_acceptance import PHASE_ONE_CAMPAIGN, phase_one_acceptance
from .prop_profiles import EXPERIMENT_PROFILE_IDS, profile, profiles_payload
from .prop_experiment_validation import NodeRequest, PropExperimentCancelled, validate_portfolio


DEFAULT_SETTINGS: dict[str, Any] = {
    **PHASE_ONE_CAMPAIGN,
    "monthly_approval_target": MONTHLY_APPROVAL_TARGET,
    "symbol_families": ["Forex", "Metals", "Indices"],
    "source_nodes": [], "include_candidates": True, "include_seeds": True,
    "include_manual_portfolios": True, "active_portfolios_only": False,
    "include_grids": False, "auto_continue": False, "engine_version": "v1",
}
SEARCH_ENGINES = {"v1": search, "v2": search_v2, "v3": search_v3, "v4": search_v4}
RESULT_SCHEMA_VERSION = 12
PREVIOUS_CAMPAIGN_VERSIONS = (10, 11)

REPLAY_WARNING = (
    "Simulación OHLC en EUR con contratos The5ers y costes de los informes de origen. "
    "Entre observaciones, incluido el rollover, se usa el último precio disponible. "
    "La ejecución con precios, "
    "costes y equity tick a tick de The5ers queda pendiente de comprobar."
)


def _profile_choices(
    value: dict[str, Any], migrate: bool,
) -> tuple[str, float, list[str]]:
    profile_id = str(value["profile_id"])
    if profile_id not in EXPERIMENT_PROFILE_IDS:
        if not migrate:
            raise ValueError(f"Perfil prop no habilitado todavía: {profile_id}")
        profile_id = str(DEFAULT_SETTINGS["profile_id"])
    selected = profile(profile_id)
    capital = safe_float(value["capital"], selected.account_sizes[0])
    if capital not in selected.account_sizes:
        if not migrate:
            offered = ", ".join(f"{item:g}" for item in selected.account_sizes)
            raise ValueError(f"Capital no ofrecido por {selected.firm}: {offered}")
        capital = selected.account_sizes[0]
    raw_families = value.get("symbol_families")
    families = [str(item) for item in raw_families] if isinstance(raw_families, (list, tuple)) else []
    unknown = set(families) - set(selected.symbol_families)
    if unknown:
        if not migrate:
            raise ValueError(f"Familias no permitidas: {', '.join(sorted(unknown))}")
        families = [item for item in families if item in selected.symbol_families]
    if not families:
        if not migrate:
            raise ValueError("Elige al menos una familia de símbolos")
        families = list(selected.symbol_families)
    return profile_id, capital, families


def normalize_settings(raw: dict[str, Any], *, migrate: bool = False) -> dict[str, Any]:
    unknown = set(raw) - set(DEFAULT_SETTINGS)
    if unknown:
        raise ValueError(f"Campos desconocidos: {', '.join(sorted(unknown))}")
    value = {**DEFAULT_SETTINGS, **raw}
    engine = value["engine_version"]
    if not isinstance(engine, str) or engine not in SEARCH_ENGINES:
        if not migrate:
            raise ValueError("Selecciona el motor V1, V2, V3 o V4")
        engine = DEFAULT_SETTINGS["engine_version"]
    target = value["monthly_approval_target"]
    if type(target) is not int or target < 1:
        if not migrate:
            raise ValueError("Las aprobaciones mínimas por mes deben ser un número entero mayor o igual que 1")
        target = MONTHLY_APPROVAL_TARGET
    profile_id, capital, families = _profile_choices(value, migrate)
    evaluation_fee = safe_float(value["evaluation_fee_eur"], 52.0)
    if migrate and evaluation_fee == 260.0:
        evaluation_fee = 52.0
    return {
        "profile_id": profile_id,
        "capital": capital,
        "bankroll_eur": max(safe_float(value["bankroll_eur"], 1000.0), 0.0),
        "evaluation_fee_eur": max(evaluation_fee, 0.01),
        "symbol_families": families,
        "source_nodes": [str(item) for item in value["source_nodes"] if str(item)],
        "include_candidates": True,
        "include_seeds": True,
        "include_manual_portfolios": True,
        "active_portfolios_only": bool(value["active_portfolios_only"]),
        "include_grids": bool(value["include_grids"]),
        "auto_continue": bool(value["auto_continue"]),
        "engine_version": engine,
        "monthly_approval_target": target,
    }


def _pool_payload(strategies, origins: dict[str, Any], discards=None) -> dict[str, Any]:
    rows = {
        node_id: {
            "node_id": node_id, "broker": str(meta.get("broker") or node_id),
            "candidates": 0, "seeds": 0, "manual": 0, "total": 0,
        }
        for node_id, meta in origins.items()
    }
    for item in strategies:
        node_id = item.lab.origin_node
        row = rows.setdefault(node_id, {
            "node_id": node_id, "broker": item.lab.origin,
            "candidates": 0, "seeds": 0, "manual": 0, "total": 0,
        })
        field = {"candidate": "candidates", "seed": "seeds", "manual": "manual"}[item.source_kind]
        row[field] += 1
        row["total"] += 1
    for (node, kind, reason), count in sorted((discards or {}).items()):
        rows[node].setdefault("discarded", []).append({"source": kind, "reason": reason, "count": count})
    ordered = sorted(rows.values(), key=lambda row: (row["broker"], row["node_id"]))
    return {
        "strategies": sum(row["total"] for row in ordered),
        "candidates": sum(row["candidates"] for row in ordered),
        "seeds": sum(row["seeds"] for row in ordered),
        "manual": sum(row["manual"] for row in ordered),
        "by_broker": ordered,
    }


class PropExperimentCoordinator:
    """Gestiona un cálculo prop en segundo plano y conserva su último resultado."""

    def __init__(
        self, nodes: list[dict[str, Any]], settings_path: Path,
        source_factory: Callable[[str], Any],
        active_members_factory: Callable[[str, Any], list[dict[str, Any]]] | None = None,
        symbol_settings_factory: Callable[[str], dict[str, Any]] | None = None,
        node_request: NodeRequest | None = None,
    ) -> None:
        self.nodes = {str(node.get("id")): node for node in nodes}
        self.settings_path = Path(settings_path)
        self.result_path = self.settings_path.with_name("prop_experiment_last_result.json")
        self.compositions = PropCompositionArchive(self.settings_path.with_name("prop_experiment_compositions.json"))
        self.source_factory = source_factory
        self.active_members_factory = active_members_factory
        self.symbol_settings_factory = symbol_settings_factory
        self.node_request = node_request
        self.lock = threading.RLock()
        self.log_lines: deque[str] = deque(maxlen=4000)
        self.cancel = threading.Event()
        self.job: dict[str, Any] = {"status": "idle", "progress": "", "error": None}
        loaded_result = self._load_optional(self.result_path)
        self.result = (
            loaded_result
            if (loaded_result or {}).get("result_schema_version") in (*PREVIOUS_CAMPAIGN_VERSIONS, RESULT_SCHEMA_VERSION)
            else None
        )
        self.stored = self._load_optional(self.settings_path) or {}

    @staticmethod
    def _load_optional(path: Path) -> dict[str, Any] | None:
        if not path.is_file():
            return None
        try:
            return load_json(path)
        except ValueError:
            return None

    def _allowed_nodes(self) -> list[str]:
        return [
            node_id for node_id, node in self.nodes.items()
            if str(node.get("portfolio_broker") or "").upper() != "VANTAGE"
        ]

    def settings(self) -> dict[str, Any]:
        stored = {key: value for key, value in self.stored.items() if key in DEFAULT_SETTINGS}
        settings = normalize_settings(stored, migrate=True)
        allowed = self._allowed_nodes()
        selected = [item for item in settings["source_nodes"] if item in allowed]
        settings["source_nodes"] = selected or allowed
        return settings

    def update_settings(self, changes: dict[str, Any]) -> dict[str, Any]:
        merged = {**self.settings(), **(changes or {})}
        normalized = normalize_settings(merged)
        allowed = set(self._allowed_nodes())
        normalized["source_nodes"] = [item for item in normalized["source_nodes"] if item in allowed]
        with self.lock:
            self.stored = normalized
        save_json(self.settings_path, normalized)
        return normalized

    def config(self) -> dict[str, Any]:
        nodes = []
        for node_id, node in self.nodes.items():
            broker = str(node.get("portfolio_broker") or "")
            nodes.append({
                "id": node_id, "name": str(node.get("name") or node_id), "broker": broker,
                "excluded": broker.upper() == "VANTAGE",
            })
        return {
            "nodes": nodes, "profiles": profiles_payload(), "settings": self.settings(),
            "phases": [
                {"id": 1, "from": PHASE_ONE_FROM, "to": PHASE_ONE_TO,
                 "label": "Construir Portafolio Prop"},
                {"id": 2, "from": PHASE_TWO_FROM, "to": PHASE_TWO_TO,
                 "label": "Validar OHLC frente a Every Tick"},
                {"id": 3, "from": PHASE_THREE_FROM, "to": PHASE_THREE_TO,
                 "label": "Validación histórica final"},
            ],
            "defaults": dict(DEFAULT_SETTINGS), "state": self.state(), "observed_at": utc_now(),
        }

    def state(self) -> dict[str, Any]:
        with self.lock:
            snapshot = composition_snapshot(self.result)
            result = self.result
            if result and result.get("warnings"):
                result = {**result, "warnings": [
                    warning for warning in result["warnings"]
                    if not str(warning).endswith(f" fuera por {SYMBOL_CONTRACT_UNAVAILABLE}.")
                ]}
            if result and result.get("result_schema_version") in PREVIOUS_CAMPAIGN_VERSIONS:
                result = {**result, "campaign_requires_rebuild": True, "warnings": [
                    "Resultado anterior al cambio de activación. Recalcula la fase 1 antes de validar.",
                    *result.get("warnings", []),
                ]}
            if result and result.get("phase_one"):
                result = {**result, "phase_one": {**result["phase_one"], "verdict": phase_one_acceptance(result)}}
            return {"job": dict(self.job), "result": result,
                    "composition_id": snapshot["id"] if snapshot else None}

    def save_composition(self, composition_id: str) -> dict[str, Any]:
        with self.lock:
            snapshot = composition_snapshot(self.result)
            if not snapshot:
                raise ValueError("Primero hay que construir un Portafolio Prop en la fase 1")
            if composition_id != snapshot["id"]:
                raise ValueError("La composición cambió. Revisa el resultado actual antes de guardarlo")
            return self.compositions.save(snapshot)

    def log(self, lines: int = 400) -> dict[str, Any]:
        with self.lock:
            return {"lines": list(self.log_lines)[-max(lines, 1):]}

    def pool_inventory(self, filters: dict[str, list[str]] | None = None) -> dict[str, Any]:
        """Cuenta rápidamente la admisión por fases antes de abrir los informes OHLC."""
        settings = self.settings()
        if filters:
            choices = {"source_nodes": self._allowed_nodes(),
                       "symbol_families": profile(settings["profile_id"]).symbol_families}
            for key, allowed in choices.items():
                if key in filters:
                    settings[key] = list(dict.fromkeys(item for item in filters[key] if item in allowed))
            for key in ("include_grids", "active_portfolios_only"):
                if key in filters:
                    settings[key] = filters[key][-1:] == ["1"]
        if not settings["symbol_families"]:
            settings["source_nodes"] = []
        return {"pool": load_inventory(
            settings, self.source_factory,
            self.active_members_factory, self.symbol_settings_factory,
        )}

    def _note(self, message: str) -> None:
        with self.lock:
            self.log_lines.append(f"{time.strftime('%H:%M:%S')} {message}")
            self.job["progress"] = message

    def _checkpoint(self, message: str) -> None:
        if self.cancel.is_set():
            raise PropExperimentCancelled("Experimento detenido")
        self._note(message)

    def start(self, changes: dict[str, Any]) -> dict[str, Any]:
        """Fase 1: construye un Portafolio Prop con composición y lotes."""
        changes = dict(changes or {})
        refresh = changes.pop("refresh_pool", False)
        if not isinstance(refresh, bool):
            raise ValueError("Actualizar sets e informes espera una casilla booleana")
        with self.lock:
            if self.job.get("status") == "running":
                raise ValueError("Ya hay un experimento prop en curso")
            settings = self.update_settings(changes)
            if not settings["source_nodes"]:
                raise ValueError("Elige al menos un broker distinto de Vantage")
            self.cancel = threading.Event()
            self.log_lines.clear()
            incumbent = self._incumbent(settings)
            self.result = None
            self.job = {
                "status": "running", "started_at": utc_now(), "finished_at": None,
                "progress": "Preparando candidatas y seeds", "error": None,
                "settings": settings, "phase": 1, "operation": "build",
            }
        threading.Thread(
            target=self._worker, args=("build", settings, {"incumbent": incumbent, "refresh": refresh}), daemon=True,
        ).start()
        return self.state()

    def _incumbent(self, settings):
        previous = {"engine_version": "v1", "monthly_approval_target": MONTHLY_APPROVAL_TARGET,
                    **((self.result or {}).get("settings") or {})}
        if settings["engine_version"] == "v1" and previous == settings:
            return self._current_keys_and_units()[1]
        return None

    def _start_result_operation(self, operation: str, payload: dict[str, Any]) -> dict[str, Any]:
        phase = 2 if operation in {"repair", "validate_mt5"} else 3
        with self.lock:
            if not self.result or not self.result.get("allocations"):
                raise ValueError("Primero hay que construir un Portafolio Prop en la fase 1")
            if self.result.get("result_schema_version") in PREVIOUS_CAMPAIGN_VERSIONS:
                raise ValueError("Recalcula la fase 1 con el nuevo inicio de las evaluaciones antes de validar")
            if self.job.get("status") == "running":
                raise ValueError("Ya hay una fase del Portafolio Prop en curso")
            if operation == "validate_mt5":
                verdict = phase_one_acceptance(self.result)
                if not verdict["accepted"]:
                    raise ValueError("Fase 1 no superada. " + " ".join(verdict["reasons"]))
            phase_two = self.result.get("phase_two") or {}
            if operation == "validate" and (phase_two.get("status") != "completed" or phase_two.get("failed_checks")):
                raise ValueError("Completa la validación OHLC y Every Tick de esta composición antes de la fase 3")
            if payload.get("composition_id") and payload["composition_id"] != composition_snapshot(self.result)["id"]:
                raise ValueError("La composición cambió. Revisa las estrategias antes de excluirlas")
            self.cancel = threading.Event()
            self.log_lines.clear()
            settings = dict(self.result["settings"])
            settings["auto_continue"] = self.settings()["auto_continue"]
            self.job = {
                "status": "running", "started_at": utc_now(), "finished_at": None,
                "progress": "Preparando la recomposición" if phase == 2 else "Preparando validación 2020–2024",
                "error": None, "settings": settings, "phase": phase,
                "operation": operation,
            }
        threading.Thread(
            target=self._worker, args=(operation, settings, payload), daemon=True,
        ).start()
        return self.state()

    def repair(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Recompone lotes y miembros tras exclusiones locales de la fase 2."""
        raw = payload.get("excluded_keys") or []
        excluded = [str(item) for item in raw if str(item)] if isinstance(raw, list) else []
        if not excluded:
            raise ValueError("Marca al menos una estrategia que excluir")
        return self._start_result_operation("repair", {
            "excluded_keys": excluded, "composition_id": payload.get("composition_id"),
        })

    def validate_mt5(self) -> dict[str, Any]:
        """Fase 2: ejecuta el Portafolio Prop en OHLC y Every Tick."""
        if self.node_request is None:
            raise ValueError("El manager no tiene transporte hacia los agentes")
        return self._start_result_operation("validate_mt5", {})

    def validate_history(self) -> dict[str, Any]:
        """Fase 3: valida sin cambiar composición ni lotes."""
        return self._start_result_operation("validate", {})

    def stop(self) -> dict[str, Any]:
        with self.lock:
            if self.job.get("status") != "running":
                raise ValueError("No hay experimento prop en curso")
            self.cancel.set()
            self.job["progress"] = "Deteniendo…"
        return self.state()

    def _load_executable(self, settings: dict[str, Any], *, historical=False, refresh=False):
        pool_settings = {**settings, 'historical': historical}
        args = (pool_settings, self.source_factory, self._checkpoint,
                self.active_members_factory, self.symbol_settings_factory)
        path = self.settings_path.with_name("prop_experiment_evidence.sqlite3")
        self._checkpoint("Actualizando sets e informes OHLC" if refresh else "Preparando sets e informes OHLC guardados")
        with PropEvidenceCache(path, refresh=refresh) as cache:
            loaded = load_executable(*args, cache=cache)
        if cache.error:
            self._checkpoint(f"Caché de sets e informes no disponible: {cache.error}")
        else:
            self._checkpoint(f"Caché de sets e informes · {cache.hits} lecturas reutilizadas · {cache.misses} archivos procesados")
        return loaded

    def _phase_one_pool(self, settings, excluded=frozenset(), *, refresh=False):
        executable, full_axis, warnings, origins, rates, discarded = self._load_executable(settings, refresh=refresh)
        executable, axis, coverage_warnings = replay_window(
            [item for item in executable if item.lab.key not in excluded], full_axis,
            PHASE_ONE_FIRST_DAY, PHASE_ONE_LAST_DAY, rates=rates, discards=discarded, observe_trade_weekends=True,
        )
        check_during_campaign = settings['profile_id'] == 'the5ers-growth'
        eligible = []
        for item in executable:
            if check_during_campaign or item.lab.margin_per_unit <= settings['capital']:
                eligible.append(item)
            else:
                discarded[item.lab.origin_node, item.source_kind, 'lote mínimo excede el capital'] += 1
        return eligible, axis, warnings + coverage_warnings, origins, discarded

    def _run_build(self, settings: dict[str, Any], incumbent: dict[str, int] | None = None, *, refresh=False) -> None:
        executable, axis, warnings, origins, discarded = self._phase_one_pool(settings, refresh=refresh)
        pool = _pool_payload(executable, origins, discarded)
        pool_count = pool["strategies"]
        seed_count = pool["seeds"]
        manual_count = pool["manual"]
        self._checkpoint(
            f"Buscando con {pool_count} estrategias "
            f"({pool_count - seed_count - manual_count} generadas aceptadas FT6M, "
            f"{seed_count} seeds UBS aceptadas FT6M, {manual_count} manuales sin fases)"
        )
        args = executable, axis, profile(settings["profile_id"]), settings, self._checkpoint
        version = settings.get("engine_version", "v1")
        options = {"incumbent": incumbent} if version == "v1" else {}
        found = SEARCH_ENGINES[version](*args, monthly_window=(PHASE_ONE_FROM, PHASE_ONE_TO), **options)
        payload = result_payload(found, axis, float(settings["capital"]))
        payload["attempt_analysis"] = phase_one_analysis(found, axis, settings, warnings, self.settings_path,
                                                         self._checkpoint)
        payload.update({
            "kind": "prop_portfolio", "name": "Portafolio Prop", "revision": 1,
            "result_schema_version": RESULT_SCHEMA_VERSION,
            "profile": profile(settings["profile_id"]).payload(), "settings": settings,
            "pool": pool,
            "origins": origins, "warnings": warnings + [REPLAY_WARNING],
            "axis": {"from": axis.days[0], "to": axis.days[-1], "days": axis.size},
            "phase_one": completed_phase_one(),
            "phase_two": {"status": "pending", "from": PHASE_TWO_FROM, "to": PHASE_TWO_TO},
            "phase_three": {"status": "pending", "from": PHASE_THREE_FROM, "to": PHASE_THREE_TO},
            "finished_at": utc_now(),
        })
        with self.lock:
            self.result = payload
            progress = "Fase 1 superada" if phase_one_acceptance(payload)["accepted"] else "Fase 1 terminada · requisitos pendientes"
            self.job.update({"status": "completed", "finished_at": utc_now(), "progress": progress})
        save_json(self.result_path, payload)

    def _current_keys_and_units(self) -> tuple[set[str], dict[str, int]]:
        rows = self.result.get("allocations") if self.result else []
        allocations = {str(row["key"]): int(row["units"]) for row in rows or []}
        return set(allocations), allocations

    def _run_repair(self, settings: dict[str, Any], payload: dict[str, Any]) -> None:
        newly_excluded = set(payload["excluded_keys"])
        current_keys, _ = self._current_keys_and_units()
        unknown = newly_excluded - current_keys
        if unknown:
            raise ValueError("La exclusión contiene estrategias ajenas al Portafolio Prop")
        excluded = newly_excluded | set((self.result or {}).get("excluded_keys") or ())
        required = current_keys - newly_excluded
        if not required:
            raise ValueError("No se pueden excluir todas las estrategias del Portafolio Prop")
        executable, axis, warnings, origins, discarded = self._phase_one_pool(settings, excluded)
        engine = SEARCH_ENGINES[settings.get("engine_version", "v1")]
        found = engine(
            executable, axis, profile(settings["profile_id"]), settings,
            self._checkpoint, required_keys=required, monthly_window=(PHASE_ONE_FROM, PHASE_ONE_TO),
        )
        updated = result_payload(found, axis, float(settings["capital"]))
        updated["attempt_analysis"] = phase_one_analysis(found, axis, settings, warnings, self.settings_path,
                                                         self._checkpoint)
        previous = dict(self.result or {})
        previous.pop("previous_revision", None)
        updated.update({
            **{key: value for key, value in (self.result or {}).items()
               if key not in {"allocations", "evaluation", "portfolio", "attempt_analysis",
                              "proposals_by_size", "search_base", "axis", "finished_at",
                              "valuation_currency"}},
            "result_schema_version": RESULT_SCHEMA_VERSION,
            "revision": int((self.result or {}).get("revision") or 1) + 1,
            "profile": profile(settings["profile_id"]).payload(),
            "previous_revision": previous,
            "origins": origins, "warnings": warnings + [REPLAY_WARNING],
            "pool": _pool_payload(executable, origins, discarded),
            "excluded_keys": sorted(excluded),
            "axis": {"from": axis.days[0], "to": axis.days[-1], "days": axis.size},
            "phase_one": completed_phase_one(),
            "phase_two": {
                "status": "pending", "from": PHASE_TWO_FROM, "to": PHASE_TWO_TO,
                "excluded_keys": sorted(excluded),
                "message": "Composición reparada; falta validar de nuevo en OHLC y Every Tick",
            },
            "phase_three": {"status": "pending", "from": PHASE_THREE_FROM, "to": PHASE_THREE_TO},
            "finished_at": utc_now(),
        })
        with self.lock:
            self.result = updated
            progress = ("Composición reparada · fase 1 superada" if phase_one_acceptance(updated)["accepted"]
                        else "Composición reparada · requisitos de fase 1 pendientes")
            self.job.update({"status": "completed", "finished_at": utc_now(), "progress": progress})
        save_json(self.result_path, updated)

    def _run_validate_mt5(self) -> None:
        if self.node_request is None:
            raise ValueError("El manager no tiene transporte hacia los agentes")
        phase = validate_portfolio(
            dict(self.result or {}), self.source_factory, self.node_request,
            self._checkpoint, cancel=self.cancel,
        )
        updated = dict(self.result or {})
        updated["phase_two"] = phase
        updated["phase_three"] = {
            "status": "pending", "from": PHASE_THREE_FROM, "to": PHASE_THREE_TO,
        }
        updated["finished_at"] = utc_now()
        with self.lock:
            self.result = updated
            self.job.update({
                "status": "completed", "finished_at": utc_now(),
                "progress": "Validación OHLC/Every Tick terminada",
            })
        save_json(self.result_path, updated)

    def _run_validate(self, settings: dict[str, Any]) -> None:
        executable, full_axis, _warnings, _origins, rates, _discarded = self._load_executable(settings, historical=True)
        current_keys, units = self._current_keys_and_units()
        selected, axis, warnings = replay_window(
            [item for item in executable if item.lab.key in current_keys],
            full_axis, PHASE_THREE_FROM, PHASE_THREE_TO, rates=rates,
        )
        if len(selected) != len(current_keys):
            raise ValueError("Falta histórico verificable 2020–2024 de alguna estrategia: " + " ".join(warnings))
        frozen_lots = {row["key"]: (row["lot"], row["source_lot"]) for row in self.result["allocations"]}
        if any((round(item.lot_per_unit * units[item.lab.key], 8),
                round(item.source_lot_per_unit * units[item.lab.key], 8)) != frozen_lots[item.lab.key]
               for item in selected):
            raise ValueError("Cambió el lote equivalente desde la fase 1. Recalcula el portafolio.")
        measured = evaluate(
            selected, units, axis, profile(settings["profile_id"]),
            float(settings["capital"]), 120,
            float(settings["bankroll_eur"]), float(settings["evaluation_fee_eur"]),
        )
        frozen = SearchResult(units, measured, tuple(selected))
        validation = result_payload(frozen, axis, float(settings["capital"]))
        validation["attempt_analysis"] = attempt_analysis(
            frozen, axis, profile(settings["profile_id"]), settings,
        )
        updated = dict(self.result or {})
        updated["phase_three"] = {
            "status": "completed", "from": PHASE_THREE_FROM, "to": PHASE_THREE_TO,
            **validation,
        }
        updated["finished_at"] = utc_now()
        with self.lock:
            self.result = updated
            self.job.update({"status": "completed", "finished_at": utc_now(), "progress": "Validación 2020–2024 terminada"})
        save_json(self.result_path, updated)

    def _continue_to(self, phase: int, progress: str) -> None:
        with self.lock:
            self.job.update({
                "status": "running", "phase": phase, "progress": progress,
                "finished_at": None, "error": None,
            })

    def _automatic_follow_up(self, operation: str, settings: dict[str, Any]) -> None:
        if operation != "validate_mt5" or not settings.get("auto_continue"):
            return
        if int((self.result or {}).get("phase_two", {}).get("failed_checks") or 0):
            self._note("La fase 3 no se inicia: hay validaciones MT5 fallidas que revisar")
            return
        self._continue_to(3, "Continuando automáticamente con 2020–2024")
        self._run_validate(settings)

    def _worker(self, operation: str, settings: dict[str, Any], payload: dict[str, Any]) -> None:
        try:
            if operation == "build":
                self._run_build(settings, payload.get("incumbent"), refresh=payload.get("refresh", False))
            elif operation == "repair":
                self._run_repair(settings, payload)
            elif operation == "validate_mt5":
                self._run_validate_mt5()
            else:
                self._run_validate(settings)
            self._automatic_follow_up(operation, settings)
        except PropExperimentCancelled:
            with self.lock:
                self.job.update({"status": "cancelled", "finished_at": utc_now(), "progress": "Experimento detenido"})
        except Exception as exc:  # noqa: BLE001 - el error debe llegar a la pantalla
            with self.lock:
                self.job.update({
                    "status": "failed", "finished_at": utc_now(),
                    "progress": "Experimento fallido", "error": str(exc),
                })
            self._note(f"Error: {exc}")
