from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from portfolio_manager.ubs_portfolio import (
    PortfolioEvaluation,
    PortfolioResult,
    RobustStrategySet,
    portfolio_symbol_key,
    strategy_correlation_pair,
)

from .stage_reports import recover_base_report, recover_robustness_report


@dataclass(frozen=True)
class ImprovementOptions:
    max_additions: int = 2
    exclude_used_sets: bool = True
    allow_same_symbol: bool = True
    min_efficiency_gain_pct: float = 3.0


IMPROVEMENT_INHERITED_KEYS = frozenset({
    "capital", "valley_dd_pct", "top_k_per_symbol", "max_total_candidates",
    "min_trades_2020_2026", "min_strategy_recent_contribution_pct",
    "max_units_per_set", "max_total_units", "max_units_per_symbol",
    "max_sets_per_symbol", "dd_reserve_pct", "search_restarts",
    "margin_profile", "account_leverage", "max_margin_pct", "max_pair_corr",
    "max_downside_corr", "max_dd_overlap", "max_portfolio_corr",
    "disabled_symbols", "allowed_asset_groups", "run_local_search",
    "deep_optimization", "use_correlation", "validate_margin",
    "require_3_positive_months_6m", "grid_off", "active_portfolios_only",
    "exclude_excluded_families", "include_accepted_seeds",
})


def improvement_inherited_overrides(requested: dict[str, Any]) -> dict[str, Any]:
    overrides = requested.get("improvement_inherited_overrides") or {}
    if not isinstance(overrides, dict):
        raise ValueError("Las características heredadas de la mejora no son válidas")
    unknown = sorted(set(overrides) - IMPROVEMENT_INHERITED_KEYS)
    if unknown:
        raise ValueError(f"Característica heredada desconocida: {', '.join(unknown)}")
    return overrides


def improvement_options(inputs: dict[str, Any]) -> ImprovementOptions:
    max_additions = int(inputs.get("improvement_additions") or 2)
    if not 1 <= max_additions <= 5:
        raise ValueError("La mejora admite un máximo de entre 1 y 5 estrategias nuevas")
    minimum_gain = float(inputs.get("improvement_min_efficiency_gain_pct") or 3.0)
    if not 0 <= minimum_gain <= 25:
        raise ValueError("La mejora mínima beneficio/DD debe estar entre 0 y 25 %")
    return ImprovementOptions(
        max_additions=max_additions,
        exclude_used_sets=(
            False if inputs.get("active_portfolios_only")
            else bool(inputs.get("improvement_exclude_used_sets", True))
        ),
        allow_same_symbol=bool(inputs.get("improvement_allow_same_symbol", True)),
        min_efficiency_gain_pct=minimum_gain,
    )


def unique_original_members(
    detail: dict[str, Any],
    preferred_variant: str = "",
) -> list[dict[str, Any]]:
    """Return one active row per original set, preferring the requested A/M/C variant."""
    selected: dict[str, tuple[int, dict[str, Any]]] = {}
    for member in detail.get("members") or []:
        if int(member.get("units") or 0) <= 0:
            continue
        set_id = str(member.get("set_path") or member.get("set_id") or "").strip()
        if not set_id:
            continue
        variant = str(member.get("variant_key") or "")
        priority = 0 if preferred_variant and variant == preferred_variant else 1
        key = str(Path(set_id)).replace("\\", "/").casefold()
        previous = selected.get(key)
        if previous is None or priority < previous[0]:
            selected[key] = (priority, dict(member))
    return [item[1] for item in selected.values()]


def _set_file_name(value: Any) -> str:
    """El nombre del `.set`, venga la ruta del nodo o del host."""
    return Path(str(value or "").replace("\\", "/")).name


def unreconstructed_originals(
    consequence: str,
    originals: Iterable[dict[str, Any]],
    rebuilt: Iterable[Any],
    warnings: Iterable[str],
) -> ValueError:
    """El aborto de la base, nombrando el original que falta y qué lo impidió.

    `load_robust_sets_from_rows` ya dice el set y la causa —un informe ausente,
    uno ilegible, dos períodos que se solapan—, pero esos avisos viajan junto a
    los sets cargados y se perdían al lanzar la excepción: la pantalla leía
    «no se pudieron reconstruir» y nada más. Averiguar que un histórico OHLC
    había sustituido el tramo 2020-2024 de cuatro candidatos de AXI por uno
    2020-2026 costó abrir la memoria del agente y medir los informes a mano,
    teniendo el motor la respuesta en la variable de al lado.
    """
    loaded = {
        name.casefold() for item in rebuilt
        if (name := _set_file_name(getattr(item, "set_path", "") or getattr(item, "set_id", "")))
    }
    missing = [
        name for member in originals
        if (name := _set_file_name(member.get("set_path") or member.get("set_id")))
        and name.casefold() not in loaded
    ]
    parts = [f"No se pudieron reconstruir todas las estrategias originales; {consequence}"]
    if missing:
        parts.append("Sin reconstruir: " + ", ".join(missing))
    parts.extend(str(warning) for warning in warnings if warning)
    # Los avisos del cargador ya vienen con punto final y el separador pone
    # otro: «curva invalida.. Ejemplos» se lee como una errata del motor.
    return ValueError(". ".join(part.rstrip(". ") for part in parts))


def member_rows(
    members: Iterable[dict[str, Any]],
    *,
    resolve_path: Callable[[Any], str] | None = None,
    project: Path | None = None,
) -> list[dict[str, Any]]:
    """Rebuild the accepted-pipeline row shape without querying candidate status again.

    Con ``project`` se recuperan además del disco los dos informes obligatorios
    —base y robustez— cuando el miembro guardado no los tiene. Un portafolio
    guardado antes de que el agente rechazara el candidato puede haber perdido
    la ruta de robustez junto con la fila de la etapa; el informe sigue en
    ``reports/``. Sin esta recuperación la estrategia no se reconstruye y la
    mejora aborta, que es exactamente retirar un original por un cambio de
    veredicto: lo contrario del invariante de la base original.

    No se recuperan Final Tick continuo ni Final Tick 6M: son opcionales y
    añadirlos cambiaría el riesgo y el aporte reciente con los que se guardó el
    portafolio. La fila recuperada queda marcada con
    ``historical_reports_recovered`` para que el motor pueda avisarlo.
    """
    resolve = resolve_path or (lambda value: str(value or ""))
    rows: list[dict[str, Any]] = []
    for item in members:
        set_path = resolve(item.get("set_path") or item.get("set_id"))
        is_report_path = resolve(item.get("is_report_path"))
        oos_report_path = resolve(item.get("oos_report_path"))
        recovered = False
        if project is not None:
            if not is_report_path:
                is_report_path = recover_base_report(project, set_path)
                recovered = recovered or bool(is_report_path)
            if not oos_report_path:
                oos_report_path = recover_robustness_report(
                    project, item.get("candidate_id"), set_path,
                )
                recovered = recovered or bool(oos_report_path)
        rows.append({
            "candidate_id": item.get("candidate_id"),
            "set_path": set_path,
            "symbol": item.get("symbol"),
            "target_symbol": item.get("symbol"),
            "period": item.get("timeframe"),
            "family": "",
            "is_report_path": is_report_path,
            "oos_report_path": oos_report_path,
            "final_tick_report_path": resolve(item.get("final_tick_report_path")),
            "full_history_report_path": resolve(item.get("full_history_report_path")),
            "max_balance_dd_001": item.get("max_balance_dd_001"),
            "max_equity_dd_001": item.get("max_equity_dd_001"),
            "floating_dd_source": item.get("floating_dd_source"),
            "recent_net_profit_001": item.get("recent_net_profit_001"),
            "recent_equity_dd_001": item.get("recent_equity_dd_001"),
            "has_recent_performance": item.get("has_recent_performance"),
            "historical_reports_recovered": recovered,
        })
    return rows


def allocation_units(
    detail: dict[str, Any],
    variant_key: str = "",
    *,
    resolve_path: Callable[[Any], str] | None = None,
) -> dict[str, int]:
    resolve = resolve_path or (lambda value: str(value or ""))
    units: dict[str, int] = {}
    for member in detail.get("members") or []:
        member_variant = str(member.get("variant_key") or "")
        if variant_key and member_variant != variant_key:
            continue
        set_id = resolve(member.get("set_path") or member.get("set_id"))
        if set_id and int(member.get("units") or 0) > 0:
            units[set_id] = int(member["units"])
    if not units and variant_key:
        return allocation_units(detail, resolve_path=resolve_path)
    return units


def used_paths_for_improvement(
    source: Any,
    current_scope: str,
    portfolio_id: int,
) -> list[str]:
    """Exclude sets used by any other normal or monthly UBS portfolio."""
    paths: set[str] = set()
    for scope in ("full_history", "monthly"):
        excluded = portfolio_id if scope == current_scope else None
        paths.update(source.used_set_paths(scope, exclude_portfolio_id=excluded))
    return sorted(paths)


def recent_positive_candidates(
    candidates: Iterable[RobustStrategySet],
    original_ids: set[str],
) -> list[RobustStrategySet]:
    return [
        strategy
        for strategy in candidates
        if strategy.set_id in original_ids
        or (
            strategy.has_recent_performance
            and float(strategy.recent_net_profit_001) > 0
        )
    ]


def portfolio_efficiency(net_profit: float, drawdown: float) -> float:
    if net_profit <= 0:
        return float(net_profit)
    return float(net_profit) / max(float(drawdown), 1e-9)


def _max_or_zero(values: Iterable[float]) -> float:
    return max((float(value) for value in values), default=0.0)


@dataclass(frozen=True)
class _ImprovementMembers:
    original_set: set[str]
    added_ids: list[str]
    by_id: dict[str, RobustStrategySet]
    originals: list[RobustStrategySet]
    active_sets: list[RobustStrategySet]


@dataclass(frozen=True)
class _CorrelationLimits:
    pearson: float
    downside: float
    overlap: float


def _improvement_members(
    result: PortfolioResult,
    all_sets: Sequence[RobustStrategySet],
    original_ids: Sequence[str],
    options: ImprovementOptions,
) -> _ImprovementMembers:
    active_ids = {
        allocation.set_id for allocation in result.allocations if allocation.units > 0
    }
    original_set = set(original_ids)
    missing_originals = sorted(original_set - active_ids)
    if missing_originals:
        raise ValueError(
            "La mejora intentó retirar estrategias originales: "
            + ", ".join(Path(value).name for value in missing_originals)
        )
    added_ids = sorted(active_ids - original_set)
    if not 1 <= len(added_ids) <= options.max_additions:
        raise ValueError(
            "La mejora debe añadir al menos una estrategia y no superar el máximo "
            f"de {options.max_additions}; añadió {len(added_ids)}"
        )
    by_id = {strategy.set_id: strategy for strategy in all_sets}
    return _ImprovementMembers(
        original_set=original_set,
        added_ids=added_ids,
        by_id=by_id,
        originals=[by_id[set_id] for set_id in original_ids if set_id in by_id],
        active_sets=[by_id[set_id] for set_id in active_ids if set_id in by_id],
    )


def _correlation_limits(inputs: dict[str, Any]) -> _CorrelationLimits:
    return _CorrelationLimits(
        pearson=float(
            inputs.get("max_pair_corr")
            if inputs.get("max_pair_corr") is not None else 0.35
        ),
        downside=float(
            inputs.get("max_downside_corr")
            if inputs.get("max_downside_corr") is not None else 0.25
        ),
        overlap=float(
            inputs.get("max_dd_overlap")
            if inputs.get("max_dd_overlap") is not None else 0.35
        ),
    )


def _candidate_improvement_audit(
    added_id: str,
    members: _ImprovementMembers,
    options: ImprovementOptions,
    limits: _CorrelationLimits,
    enforce_general_correlation: bool,
) -> dict[str, Any]:
    strategy = members.by_id.get(added_id)
    if strategy is None:
        raise ValueError(f"No se pudo auditar la estrategia nueva {Path(added_id).name}")
    if not strategy.has_recent_performance or strategy.recent_net_profit_001 <= 0:
        raise ValueError(f"{Path(added_id).name} no aporta beneficio positivo en Final Tick 6M")
    peers = [peer for peer in members.active_sets if peer.set_id != added_id]
    pairs = [strategy_correlation_pair(strategy, peer) for peer in peers]
    pearson = _max_or_zero(max(pair.pearson_corr, 0.0) for pair in pairs)
    downside = _max_or_zero(max(pair.downside_corr, 0.0) for pair in pairs)
    overlap = _max_or_zero(pair.dd_overlap for pair in pairs)
    same_symbol = any(
        portfolio_symbol_key(peer.symbol) == portfolio_symbol_key(strategy.symbol)
        for peer in members.originals
    )
    if (same_symbol or enforce_general_correlation) and (
        pearson > limits.pearson + 1e-9
        or downside > limits.downside + 1e-9
        or overlap > limits.overlap + 1e-9
    ):
        raise ValueError(
            f"{Path(added_id).name} no justifica su diversificación: "
            f"corr {pearson:.2f}/{limits.pearson:.2f}, "
            f"downside {downside:.2f}/{limits.downside:.2f}, "
            f"solapamiento DD {overlap:.2f}/{limits.overlap:.2f}"
        )
    if same_symbol and not options.allow_same_symbol:
        raise ValueError(f"{Path(added_id).name} repite símbolo y la opción no está marcada")
    return {
        "set_id": added_id,
        "set_name": Path(added_id).name,
        "symbol": strategy.symbol,
        "same_symbol_as_original": same_symbol,
        "recent_net_profit_001": round(float(strategy.recent_net_profit_001), 6),
        "max_pearson_corr": round(pearson, 6),
        "max_downside_corr": round(downside, 6),
        "max_dd_overlap": round(overlap, 6),
        "justification": (
            "Mismo símbolo aceptado por baja dependencia"
            if same_symbol else "Nueva exposición aceptada por baja dependencia"
        ),
    }


def _improvement_efficiency(
    result: PortfolioResult,
    baseline: PortfolioEvaluation,
    options: ImprovementOptions,
    minimum_gain_pct: float | None,
) -> tuple[float, float, float, float]:
    baseline_efficiency = portfolio_efficiency(baseline.total_net_profit, baseline.valley_dd)
    improved_efficiency = portfolio_efficiency(result.total_net_profit, result.actual_valley_dd)
    if baseline_efficiency > 0:
        gain_pct = (improved_efficiency / baseline_efficiency - 1.0) * 100.0
    elif result.total_net_profit > baseline.total_net_profit:
        gain_pct = 100.0
    else:
        gain_pct = -100.0
    required_gain = (
        options.min_efficiency_gain_pct
        if minimum_gain_pct is None else float(minimum_gain_pct)
    )
    if gain_pct + 1e-9 < required_gain:
        raise ValueError(
            "La propuesta no mejora suficientemente beneficio/DD: "
            f"{gain_pct:.2f}% frente al mínimo {required_gain:.2f}%"
        )
    if result.actual_valley_dd > result.target_valley_dd + 1e-9:
        raise ValueError("La propuesta mejorada supera el DD valle permitido")
    return baseline_efficiency, improved_efficiency, gain_pct, required_gain


def _improvement_audit_payload(
    *,
    result: PortfolioResult,
    baseline: PortfolioEvaluation,
    members: _ImprovementMembers,
    options: ImprovementOptions,
    scope: str,
    limits: _CorrelationLimits,
    candidate_audit: list[dict[str, Any]],
    efficiencies: tuple[float, float, float, float],
) -> dict[str, Any]:
    baseline_efficiency, improved_efficiency, gain_pct, required_gain = efficiencies
    return {
        "scope": scope, "verdict": "ACEPTADA", "originals_locked": True,
        "original_count": len(members.original_set), "removed_original_ids": [],
        "added_count": len(members.added_ids), "maximum_additions": options.max_additions,
        "added_set_ids": members.added_ids, "exclude_used_sets": options.exclude_used_sets,
        "allow_same_symbol": options.allow_same_symbol,
        "baseline": {
            "net_profit": round(float(baseline.total_net_profit), 6),
            "valley_dd": round(float(baseline.valley_dd), 6),
            "profit_dd": round(float(baseline_efficiency), 6),
        },
        "improved": {
            "net_profit": round(float(result.total_net_profit), 6),
            "valley_dd": round(float(result.actual_valley_dd), 6),
            "profit_dd": round(float(improved_efficiency), 6),
        },
        "efficiency_gain_pct": round(float(gain_pct), 6),
        "minimum_efficiency_gain_pct": round(float(required_gain), 6),
        "correlation_limits": {
            "pearson": limits.pearson,
            "downside": limits.downside,
            "drawdown_overlap": limits.overlap,
        },
        "candidates": candidate_audit,
    }


def validate_and_attach_improvement_audit(
    *,
    result: PortfolioResult,
    baseline: PortfolioEvaluation,
    all_sets: Sequence[RobustStrategySet],
    original_ids: Sequence[str],
    options: ImprovementOptions,
    inputs: dict[str, Any],
    scope: str,
    minimum_gain_pct: float | None = None,
) -> dict[str, Any]:
    members = _improvement_members(result, all_sets, original_ids, options)
    limits = _correlation_limits(inputs)
    candidate_audit = [
        _candidate_improvement_audit(
            added_id,
            members,
            options,
            limits,
            bool(inputs.get("_improvement_enforce_general_correlation", True)),
        )
        for added_id in members.added_ids
    ]
    efficiencies = _improvement_efficiency(result, baseline, options, minimum_gain_pct)
    audit = _improvement_audit_payload(
        result=result, baseline=baseline, members=members, options=options,
        scope=scope, limits=limits, candidate_audit=candidate_audit,
        efficiencies=efficiencies,
    )
    result.seasonal_validation = dict(result.seasonal_validation or {})
    result.seasonal_validation["portfolio_improvement"] = audit
    result.warnings.insert(
        0,
        "Mejora controlada: "
        f"{len(members.original_set)} originales bloqueadas, "
        f"{len(members.added_ids)} nueva(s), beneficio/DD {efficiencies[2]:+.2f}%.",
    )
    return audit


#: Lo que el greedy escribe en ``stop_reason``, en castellano. Es el mismo
#: diccionario que ``friendlyReason`` aplica en la pantalla a los
#: portafolios ya guardados; aqui hace falta porque el motivo viaja dentro
#: del texto de un error, que acaba en el log del trabajo sin pasar por el
#: navegador. Si se amplia ``_greedy_stop_reason``, ampliar los dos.
_STOP_REASON_WORDS = (
    ("No valid +0.01 increment left in the candidate pool",
     "no queda ningun incremento de 0,01 en el pool"),
    ("No valid +0.01 increment:", "bloqueado por:"),
    ("Max optimizer iterations reached", "se agoto el limite de iteraciones"),
    ("DD limits", "limite de DD"),
    ("correlation limits", "correlacion entre pares"),
    ("portfolio correlation", "correlacion con otros portafolios"),
    ("unit/group/margin caps", "topes de unidades/grupo/margen"),
    ("multi-start search improved the local solution",
     "el multi-start mejoro la solucion local"),
)


def stop_reason_text(reason: str) -> str:
    """El motivo por el que la busqueda se detuvo, listo para leer.

    El motor ya cuenta quien bloqueo cada paso -DD, correlacion o topes- y
    hasta ahora ese recuento se tiraba: el usuario leia que el selector no
    habia anadido nada y no por que. Devuelve cadena vacia si no hay motivo,
    para que el llamante no escriba un parentesis vacio.
    """
    text = str(reason or "").strip()
    for english, spanish in _STOP_REASON_WORDS:
        text = text.replace(english, spanish)
    return text
