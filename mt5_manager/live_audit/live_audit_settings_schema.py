from __future__ import annotations

import math
from datetime import date
from typing import Any

from .live_audit_attribution import empty_attribution, normalize_attribution
from .live_audit_autolot import empty_autolot, normalize_autolot
from .live_audit_comment_links import empty_comment_links, normalize_comment_links
from .live_audit_non_counting import normalize_non_counting_comments
from .live_audit_degradation_reviews import normalize_reviewed_degradation_strategies
from .live_audit_lot_schedule import empty_lot_schedule, normalize_lot_schedule
from .live_audit_manual_pairs import (
    empty_manual_pairs, normalize_manual_pairs, normalize_pair_sources,
)


DEFAULT_LIVE_AUDIT_PROFILE: dict[str, Any] = {
    "portfolio_id": 0,
    "portfolio_type": "",
    "real_strategy_lots": {},
    # Los lotes que el usuario subió a mano a mitad del periodo, cada uno con
    # la fecha desde la que rige. No sustituyen a `real_strategy_lots`: lo
    # continúan, para que lo ejecutado antes del cambio se siga midiendo con el
    # lote de entonces y lo de después deje de salir como ajeno.
    "real_lot_schedule": empty_lot_schedule(),
    # La reconciliación de lotes que las pantallas aplican al leer. No es
    # `real_strategy_lots`: aquello reanaliza y cambia el veredicto; esto sólo
    # reescala las curvas. Vive aquí, y no en el navegador, porque la portada y
    # Análisis tienen que enseñar lo mismo desde cualquier dispositivo.
    "view_lot_overrides": {},
    # Las estrategias que el usuario ya miró en Análisis. No tocan el
    # veredicto: lo sacan de la portada, que es la lista de lo que queda por
    # mirar. Se guarda el veredicto que tenían al validarlas porque validar no
    # es silenciar para siempre: si la siguiente auditoría empeora el
    # veredicto, la portada tiene que volver a enseñarla.
    "reviewed_strategies": {},
    # Lo mismo sobre la tabla del histórico. Campo aparte y no el mismo: la del
    # periodo dice «ya miré esta semana» y ésta «ya miré la serie entera», así
    # que una marca no puede valer por la otra.
    "reviewed_history_strategies": {},
    # Y lo mismo sobre «contra el histórico», que pregunta otra cosa: si la
    # estrategia sigue haciendo lo de siempre. Una puede reproducir el tester
    # a la perfección y estar degradándose, así que validar aquélla no puede
    # callar esta alarma. Lo decide `live_audit_degradation_reviews`.
    "reviewed_degradation_strategies": {},
    # Las ejecutadas en demo que se quedaron sin real y el usuario ya miró una
    # a una. Es el mismo gesto que el de arriba sobre otra lista: validar la
    # estrategia entera decía «ya miré sus números», y esto dice «ya miré esta
    # operación». La clave es la huella de `tester_pair_key`, no la fila.
    "reviewed_unpaired_tester": {},
    # Las parejas tester–real que decidió el usuario cuando el auditor no
    # encontró ninguna. Sí cambian el veredicto, porque la fila deja de ser
    # «SIN REAL» y pasa a medirse con las tolerancias de siempre.
    "manual_pairs": empty_manual_pairs(),
    # Los Excel de los que salieron. No es criterio, es procedencia: sirve para
    # descargarlos y para retirar uno sin perder las demás parejas.
    "manual_pair_sources": {},
    # La tabla «comentario del EA → .set» que el usuario sube para los usos de
    # AXI. También cambia el veredicto: una real que el comentario reclama deja
    # de ser ajena y puede emparejar una fila que estaba «SIN REAL».
    "comment_links": empty_comment_links(),
    "non_counting_comments": [],
    "autolot": empty_autolot(),
    "real_attribution": empty_attribution(),
    "deployment_name": "",
    "live_trading": False,
    "source_login": "",
    "source_server": "",
    # De qué terminal sale el historial real. MT4 sólo lo ofrece la pantalla a
    # las carteras manuales; el tester sigue siendo MT5 siempre.
    "source_terminal": "mt5",
    "tester_login": "",
    "tester_server": "",
    "active_job_policy": "pause_resume",
    "period_mode": "rolling_days",
    "period_days": 7,
    "period_start_date": "",
    "period_end_date": "",
    "audit_interval_days": 1,
    "use_multiterminal": False,
    "tester_model": "real_ticks",
    "min_tick_history_quality_pct": 80.0,
    "execution_delay_mode": "measured",
    "fixed_delay_ms": 0,
    "trade_time_tolerance_seconds": 120,
    "price_tolerance_points": 15.0,
    "volume_tolerance_pct": 1.0,
    "pnl_deviation_warning_pct": 10.0,
    "drawdown_deviation_warning_pct": 15.0,
}

DEFAULT_TERMINAL_RESTORE_ACCOUNT: dict[str, str] = {
    "login": "11637157",
    "server": "CapitalPointTrading-MT5-4",
}

# Alias conservado para consumidores de la primera versión del MVP.
DEFAULT_LIVE_AUDIT_SETTINGS = DEFAULT_LIVE_AUDIT_PROFILE

_TEXT_LIMITS = {
    "portfolio_type": 32,
    "deployment_name": 120,
    "source_login": 32,
    "source_server": 160,
    "tester_login": 32,
    "tester_server": 160,
    "period_start_date": 10,
    "period_end_date": 10,
}
_INT_LIMITS = {
    "period_days": (1, 3650),
    "audit_interval_days": (1, 3650),
    "fixed_delay_ms": (0, 600_000),
    "trade_time_tolerance_seconds": (0, 86_400),
}
_FLOAT_LIMITS = {
    "min_tick_history_quality_pct": (0.0, 100.0),
    "price_tolerance_points": (0.0, 1_000_000.0),
    "volume_tolerance_pct": (0.0, 100.0),
    "pnl_deviation_warning_pct": (0.0, 10_000.0),
    "drawdown_deviation_warning_pct": (0.0, 10_000.0),
}
_BOOL_FIELDS = ("live_trading", "use_multiterminal")
SOURCE_TERMINALS = ("mt5", "mt4")
_LEGACY_SCHEDULE_KEYS = {
    "sync_interval_minutes",
    "daily_audit_time",
    "heartbeat_timeout_minutes",
}


def _text(value: Any, key: str, maximum: int) -> str:
    result = str(value or "").strip()
    if "\n" in result or "\r" in result:
        raise ValueError(f"{key} no puede contener saltos de línea")
    if len(result) > maximum:
        raise ValueError(f"{key} no puede superar {maximum} caracteres")
    return result


def _integer(value: Any, key: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{key} debe ser un entero")
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{key} debe ser un entero") from exc
    if result < minimum or result > maximum:
        raise ValueError(f"{key} debe estar entre {minimum} y {maximum}")
    return result


def _number(value: Any, key: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{key} debe ser numérico")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{key} debe ser numérico") from exc
    if not math.isfinite(result) or result < minimum or result > maximum:
        raise ValueError(f"{key} debe estar entre {minimum:g} y {maximum:g}")
    return result


def _boolean(value: Any, key: str) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value if value is not None else "").strip().casefold()
    if text in {"1", "true", "on", "si", "sí"}:
        return True
    if text in {"", "0", "false", "off", "no"}:
        return False
    raise ValueError(f"{key} debe ser verdadero o falso")


def _real_strategy_lots(value: Any) -> dict[str, float]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("real_strategy_lots debe ser un objeto JSON")
    if len(value) > 500:
        raise ValueError("No se pueden configurar más de 500 lotes de estrategias")
    result: dict[str, float] = {}
    for raw_strategy, raw_lot in value.items():
        strategy = _text(raw_strategy, "identificador de estrategia", 512)
        if not strategy:
            raise ValueError("Cada lote real debe tener un identificador de estrategia")
        result[strategy] = _number(
            raw_lot, f"real_strategy_lots[{strategy}]", 0.00000001, 1_000_000.0,
        )
    return result


def _view_lot_side(strategy: str, sides: Any) -> dict[str, float]:
    if not isinstance(sides, dict):
        raise ValueError(f"view_lot_overrides[{strategy}] debe ser un objeto JSON")
    # Lote 0 es una pregunta válida —«¿y si esto no hubiera operado?»—, así que
    # el mínimo es 0 y no el épsilon de `real_strategy_lots`.
    return {
        side: _number(sides[side], f"view_lot_overrides[{strategy}].{side}", 0.0, 1_000_000.0)
        for side in ("demo", "real") if side in sides
    }


def normalize_view_lot_overrides(value: Any) -> dict[str, Any]:
    """Valida la reconciliación de lotes que la vista aplica al leer.

    Dos formas: `$mode`, que dice qué columna del diálogo lleva la batuta, y un
    lote demo/real por estrategia escrito a mano. La columna marcada no se
    toca; se mueve la otra. `autolot` lleva cada operación demo al lote que la
    cuenta real ejecutó —se llama así porque fue el único sentido que existió y
    hay perfiles guardados con ese nombre— y `tester` baja cada cierre real al
    lote con el que su pareja abrió en el backtest.
    """
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("view_lot_overrides debe ser un objeto JSON")
    if len(value) > 500:
        raise ValueError("No se pueden reescalar más de 500 estrategias")
    normalized: dict[str, Any] = {}
    for raw_strategy, raw_sides in value.items():
        if raw_strategy == "$mode":
            mode = _text(raw_sides, "view_lot_overrides[$mode]", 16)
            if mode not in {"", "autolot", "tester"}:
                raise ValueError("view_lot_overrides[$mode] solo admite 'autolot' o 'tester'")
            if mode:
                normalized["$mode"] = mode
            continue
        strategy = _text(raw_strategy, "identificador de estrategia", 512)
        if not strategy:
            raise ValueError("Cada lote reescalado debe tener un identificador de estrategia")
        sides = _view_lot_side(strategy, raw_sides)
        if sides:
            normalized[strategy] = sides
    return normalized


# Los mismos veredictos que `SEVERITY` de `live_audit_reproduction.js`. Se
# validan aquí para que un cliente no pueda grabar una etiqueta que la portada
# no sepa comparar: ahí decidiría «no ha empeorado» sobre algo desconocido.
_REVIEW_VERDICTS = frozenset({
    "NO REPRODUCE", "AVISO", "POCO IMPORTE",
    "REPRODUCE", "MEJOR QUE EL TESTER", "SIN DATOS",
})


def _reviewed_pct(field: str, strategy: str, value: Any) -> float | None:
    """El déficit que la fila tenía al validarla, si la pantalla lo mandó.

    Es lo que permite retirar la marca cuando la fila empeora **sin cambiar de
    etiqueta**: un AVISO validado al 24 % y otro al 55 % son la misma palabra y
    no son el mismo hecho. Opcional porque las marcas guardadas antes de que
    existiera el campo no lo llevan, y esas siguen comparándose sólo por
    veredicto en vez de desaparecer.
    """
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field}[{strategy}].pct debe ser un número") from None
    if number != number or number in (float("inf"), float("-inf")):
        raise ValueError(f"{field}[{strategy}].pct debe ser un número")
    return number


def _reviewed_mark(field: str, strategy: str, mark: Any) -> dict[str, Any]:
    if not isinstance(mark, dict):
        raise ValueError(f"{field}[{strategy}] debe ser un objeto JSON")
    verdict = _text(mark.get("verdict"), f"{field}[{strategy}].verdict", 32)
    if verdict not in _REVIEW_VERDICTS:
        raise ValueError(f"{field}[{strategy}].verdict no es un veredicto conocido")
    normalized: dict[str, Any] = {
        "verdict": verdict,
        "at": _text(mark.get("at"), f"{field}[{strategy}].at", 40),
    }
    pct = _reviewed_pct(field, strategy, mark.get("pct"))
    if pct is not None:
        normalized["pct"] = pct
    return normalized


def _reviewed_strategies(field: str, value: Any) -> dict[str, dict[str, Any]]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{field} debe ser un objeto JSON")
    if len(value) > 500:
        raise ValueError("No se pueden validar más de 500 estrategias")
    normalized: dict[str, dict[str, Any]] = {}
    for raw_strategy, raw_mark in value.items():
        strategy = _text(raw_strategy, "identificador de estrategia", 512)
        if not strategy:
            raise ValueError("Cada estrategia validada debe tener un identificador")
        normalized[strategy] = _reviewed_mark(field, strategy, raw_mark)
    return normalized


def normalize_reviewed_strategies(value: Any) -> dict[str, dict[str, Any]]:
    """Valida las estrategias que el usuario dio por revisadas en Análisis.

    De cada una se guarda el veredicto que tenía al marcarla y cuándo se marcó.
    El veredicto no es decorado: es lo que permite que la portada vuelva a
    avisar si la auditoría siguiente la empeora.
    """
    return _reviewed_strategies("reviewed_strategies", value)


def normalize_reviewed_history_strategies(value: Any) -> dict[str, dict[str, Any]]:
    """Lo mismo, pero sobre la serie archivada en vez de sobre el periodo.

    Es otro campo y no el mismo porque las dos tablas contestan preguntas
    distintas: la del periodo dice «ya miré esta semana» y ésta «ya miré la
    serie entera». Validar una no puede validar la otra, o la portada
    escondería un aviso que nadie ha mirado.
    """
    return _reviewed_strategies("reviewed_history_strategies", value)


def normalize_reviewed_unpaired_tester(value: Any) -> dict[str, dict[str, str]]:
    """Valida las ejecutadas en demo sin real que el usuario ya miró una a una.

    Aquí no hay veredicto que guardar, al revés que en `reviewed_strategies`:
    una fila «SIN REAL» no se mide, está o no está. Lo que se guarda es cuándo
    se validó, que es lo que la pantalla enseña al lado de la casilla.

    La clave es la **huella** de la operación del tester, la misma que
    `tester_pair_key` de `live_audit_manual_pairs.py` y por el mismo motivo: el
    Strategy Tester no exporta ticket y el `#T6` de la pantalla es la posición
    en la lista, que se mueve en cuanto la auditoría se vuelve a ejecutar. Con
    la huella, lo validado sigue validado si el uso se reanaliza.
    """
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("reviewed_unpaired_tester debe ser un objeto JSON")
    if len(value) > 2000:
        raise ValueError("No se pueden validar más de 2000 operaciones del tester")
    normalized: dict[str, dict[str, Any]] = {}
    for raw_key, raw_mark in value.items():
        key = _text(raw_key, "huella de la operación del tester", 256)
        if not key:
            raise ValueError("Cada operación validada debe tener su huella")
        if not isinstance(raw_mark, dict):
            raise ValueError(f"reviewed_unpaired_tester[{key}] debe ser un objeto JSON")
        normalized[key] = {
            "at": _text(raw_mark.get("at"), f"reviewed_unpaired_tester[{key}].at", 40),
        }
    return normalized


def _portfolio_ids(value: Any) -> list[int]:
    if not isinstance(value, list):
        raise ValueError("selected_portfolio_ids debe ser una lista")
    if len(value) > 100:
        raise ValueError("No se pueden seleccionar más de 100 portafolios")
    result: list[int] = []
    for raw in value:
        portfolio_id = _integer(raw, "selected_portfolio_ids", 1, 2_147_483_647)
        if portfolio_id not in result:
            result.append(portfolio_id)
    return result


def _audit_ids(value: Any) -> list[str]:
    if not isinstance(value, list):
        raise ValueError("selected_audit_ids debe ser una lista")
    if len(value) > 100:
        raise ValueError("No se pueden configurar más de 100 usos de portafolio")
    result: list[str] = []
    for raw in value:
        audit_id = str(raw or "").strip()
        if not audit_id or len(audit_id) > 120 or not all(char.isalnum() or char in "-_." for char in audit_id):
            raise ValueError("Cada selected_audit_id debe ser un identificador seguro de hasta 120 caracteres")
        if audit_id not in result:
            result.append(audit_id)
    return result


def normalize_terminal_restore_account(value: dict[str, Any]) -> dict[str, str]:
    """Valida la cuenta independiente que debe quedar activa en cada terminal usado."""
    if not isinstance(value, dict):
        raise ValueError("La cuenta de restauración debe ser un objeto JSON")
    unknown = set(value) - {"login", "server"}
    if unknown:
        raise ValueError(f"Campos desconocidos: {', '.join(sorted(unknown))}")
    normalized = dict(DEFAULT_TERMINAL_RESTORE_ACCOUNT)
    if "login" in value:
        normalized["login"] = _text(value["login"], "login de restauración", 32)
    if "server" in value:
        normalized["server"] = _text(value["server"], "servidor de restauración", 160)
    if not normalized["login"] or not normalized["login"].isdigit():
        raise ValueError("El login de restauración debe contener solo dígitos")
    if not normalized["server"]:
        raise ValueError("Falta el servidor de restauración")
    return normalized


def _normalize_scalar_fields(value: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(DEFAULT_LIVE_AUDIT_PROFILE)
    if "portfolio_id" in value:
        normalized["portfolio_id"] = _integer(value["portfolio_id"], "portfolio_id", 0, 2_147_483_647)
    for key, maximum in _TEXT_LIMITS.items():
        if key in value:
            normalized[key] = _text(value[key], key, maximum)
    for key, (minimum, maximum) in _INT_LIMITS.items():
        if key in value:
            normalized[key] = _integer(value[key], key, minimum, maximum)
    for key, (minimum, maximum) in _FLOAT_LIMITS.items():
        if key in value:
            normalized[key] = _number(value[key], key, minimum, maximum)
    for key in _BOOL_FIELDS:
        if key in value:
            normalized[key] = _boolean(value[key], key)
    if "real_strategy_lots" in value:
        normalized["real_strategy_lots"] = _real_strategy_lots(value["real_strategy_lots"])
    if "view_lot_overrides" in value:
        normalized["view_lot_overrides"] = normalize_view_lot_overrides(value["view_lot_overrides"])
    if "reviewed_strategies" in value:
        normalized["reviewed_strategies"] = normalize_reviewed_strategies(
            value["reviewed_strategies"],
        )
    if "reviewed_history_strategies" in value:
        normalized["reviewed_history_strategies"] = normalize_reviewed_history_strategies(
            value["reviewed_history_strategies"],
        )
    if "reviewed_degradation_strategies" in value:
        normalized["reviewed_degradation_strategies"] = (
            normalize_reviewed_degradation_strategies(
                value["reviewed_degradation_strategies"],
            )
        )
    if "reviewed_unpaired_tester" in value:
        normalized["reviewed_unpaired_tester"] = normalize_reviewed_unpaired_tester(
            value["reviewed_unpaired_tester"],
        )
    normalized["autolot"] = normalize_autolot(value.get("autolot"))
    normalized["real_attribution"] = normalize_attribution(value.get("real_attribution"))
    normalized["manual_pairs"] = normalize_manual_pairs(value.get("manual_pairs"))
    normalized["manual_pair_sources"] = normalize_pair_sources(value.get("manual_pair_sources"))
    normalized["comment_links"] = normalize_comment_links(value.get("comment_links"))
    normalized["non_counting_comments"] = normalize_non_counting_comments(
        value.get("non_counting_comments"),
    )
    normalized["real_lot_schedule"] = normalize_lot_schedule(value.get("real_lot_schedule"))
    return normalized


def _apply_legacy_tolerances(normalized: dict[str, Any], legacy_period_contract: bool) -> None:
    if legacy_period_contract and normalized["trade_time_tolerance_seconds"] == 60:
        normalized["trade_time_tolerance_seconds"] = 120
    if legacy_period_contract and normalized["price_tolerance_points"] == 10.0:
        normalized["price_tolerance_points"] = 15.0


def _normalize_enum_fields(value: dict[str, Any], normalized: dict[str, Any]) -> None:
    if "tester_model" in value:
        tester_model = _text(value["tester_model"], "tester_model", 32).lower()
        if tester_model != "real_ticks":
            raise ValueError("tester_model debe ser real_ticks en este MVP")
        normalized["tester_model"] = tester_model
    if "period_mode" in value:
        period_mode = _text(value["period_mode"], "period_mode", 32).lower()
        if period_mode not in {"rolling_days", "fixed_dates"}:
            raise ValueError("period_mode debe ser rolling_days o fixed_dates")
        normalized["period_mode"] = period_mode
    if normalized["portfolio_type"]:
        normalized["portfolio_type"] = normalized["portfolio_type"].lower()
        if normalized["portfolio_type"] not in {"aggressive", "balanced", "conservative"}:
            raise ValueError("portfolio_type debe ser aggressive, balanced o conservative")
    if "source_terminal" in value:
        terminal = _text(value["source_terminal"], "source_terminal", 8).lower() or "mt5"
        if terminal not in SOURCE_TERMINALS:
            raise ValueError("source_terminal debe ser mt5 o mt4")
        normalized["source_terminal"] = terminal
    if "execution_delay_mode" in value:
        delay_mode = _text(value["execution_delay_mode"], "execution_delay_mode", 32).lower()
        if delay_mode not in {"none", "measured", "fixed"}:
            raise ValueError("execution_delay_mode debe ser none, measured o fixed")
        normalized["execution_delay_mode"] = delay_mode


def _validate_period(normalized: dict[str, Any]) -> None:
    parsed_dates: dict[str, date] = {}
    for key in ("period_start_date", "period_end_date"):
        raw = normalized[key]
        if not raw:
            continue
        try:
            parsed_dates[key] = date.fromisoformat(raw)
        except ValueError as exc:
            raise ValueError(f"{key} debe tener formato AAAA-MM-DD") from exc
    if normalized["period_mode"] != "fixed_dates":
        return
    if set(parsed_dates) != {"period_start_date", "period_end_date"}:
        raise ValueError("El periodo por calendario requiere fecha desde y fecha hasta")
    if parsed_dates["period_start_date"] > parsed_dates["period_end_date"]:
        raise ValueError("La fecha desde no puede ser posterior a la fecha hasta")
    if (parsed_dates["period_end_date"] - parsed_dates["period_start_date"]).days > 3650:
        raise ValueError("El periodo por calendario no puede superar 3650 días")


def _validate_fixed_policy_and_logins(value: dict[str, Any], normalized: dict[str, Any]) -> None:
    if "active_job_policy" in value and value["active_job_policy"] != "pause_resume":
        raise ValueError("active_job_policy debe ser pause_resume")
    normalized["active_job_policy"] = "pause_resume"
    for key in ("source_login", "tester_login"):
        login = normalized[key]
        if login and not login.isdigit():
            raise ValueError(f"{key} debe contener solo dígitos")


def normalize_live_audit_settings(value: dict[str, Any]) -> dict[str, Any]:
    """Normaliza el perfil independiente de un portafolio."""
    if not isinstance(value, dict):
        raise ValueError("La configuración del portafolio debe ser un objeto JSON")
    legacy_period_contract = "period_mode" not in value
    value = {key: item for key, item in value.items() if key not in _LEGACY_SCHEDULE_KEYS}
    unknown = set(value) - set(DEFAULT_LIVE_AUDIT_PROFILE)
    if unknown:
        raise ValueError(f"Campos desconocidos: {', '.join(sorted(unknown))}")
    normalized = _normalize_scalar_fields(value)
    _apply_legacy_tolerances(normalized, legacy_period_contract)
    _normalize_enum_fields(value, normalized)
    _validate_period(normalized)
    _validate_fixed_policy_and_logins(value, normalized)
    return normalized


def live_profile_ids(profiles: dict[str, dict[str, Any]]) -> tuple[list[str], list[int]]:
    """Resume los usos y portafolios que el usuario marcó como reales."""
    audit_ids = [audit_id for audit_id, profile in profiles.items() if profile.get("live_trading")]
    portfolio_ids = list(dict.fromkeys(
        int(profiles[audit_id]["portfolio_id"])
        for audit_id in audit_ids if profiles[audit_id].get("portfolio_id")
    ))
    return audit_ids, portfolio_ids


def _require_complete_profile(audit_id: str, profile: dict[str, Any]) -> None:
    portfolio_id = int(profile.get("portfolio_id") or 0)
    if not portfolio_id:
        raise ValueError(f"Falta el portafolio del uso {audit_id}")
    if not profile.get("portfolio_type"):
        raise ValueError(f"Selecciona Agresivo, Moderado o Conservador para el portafolio #{portfolio_id}")
    for key, label in (
        ("source_login", "login de la cuenta real"),
        ("source_server", "servidor de la cuenta real"),
        ("tester_login", "login de la cuenta de pruebas"),
        ("tester_server", "servidor de la cuenta de pruebas"),
    ):
        if not profile[key]:
            raise ValueError(f"Falta el {label} del portafolio #{portfolio_id} ({audit_id})")


def _public_legacy_profile(raw: dict[str, Any]) -> dict[str, Any]:
    legacy = dict(raw)
    legacy["source_login"] = legacy.get("source_login") or legacy.get("account_login") or ""
    legacy["source_server"] = legacy.get("source_server") or legacy.get("account_server") or ""
    for key in ("enabled", "selected_portfolio_ids", "account_login", "account_server", "terminal_path"):
        legacy.pop(key, None)
    return normalize_live_audit_settings(legacy)
