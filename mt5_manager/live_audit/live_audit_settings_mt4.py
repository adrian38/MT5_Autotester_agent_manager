"""Las estrategias de un uso cuyas reales salen de una cuenta MT4.

Una cartera manual puede mezclar EAs que corren en cuentas distintas: en el
uso #177 de RoboForex (`AXI_select_mt4_ubs`) el Gecko (`GA_01.set`) opera en
una MT4 de RoboForex con su propio login, y las otras siete estrategias en la
cuenta MT5 del uso. **La cuenta del uso no cambia**: sigue siendo de donde
salen las reales de todo lo demás. Esto sólo añade una segunda cuenta, MT4,
y la lista de estrategias que se leen de ella. El tester no cambia nunca.

La contraseña de esa cuenta es un secreto más del uso (`mt4_password`) y se
guarda cifrada con las otras dos; aquí sólo se normaliza lo público.

`source_terminal` fue el primer diseño —el uso entero leído de una MT4— y se
retiró el mismo día sin llegar a desplegarse: la MT4 es de una estrategia, no
del portafolio. Se descarta al leer por si quedó guardado en algún perfil.
"""
from __future__ import annotations

from typing import Any

MT4_PROFILE_DEFAULTS: dict[str, Any] = {
    "mt4_strategies": [],
    "mt4_login": "",
    "mt4_server": "",
}
RETIRED_PROFILE_KEYS = frozenset({"source_terminal"})
_MAX_STRATEGIES = 500


def _mt4_text(value: Any, key: str, maximum: int) -> str:
    text = str(value or "").strip()
    if "\n" in text or "\r" in text or len(text) > maximum:
        raise ValueError(f"{key} debe ser una línea de hasta {maximum} caracteres")
    return text


def _mt4_strategies(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise ValueError("mt4_strategies debe ser una lista de estrategias")
    if len(value) > _MAX_STRATEGIES:
        raise ValueError(f"No se pueden marcar más de {_MAX_STRATEGIES} estrategias en MT4")
    strategies = [_mt4_text(item, "mt4_strategies", 512) for item in value]
    return list(dict.fromkeys(strategy for strategy in strategies if strategy))


def normalize_mt4_source(value: dict[str, Any], normalized: dict[str, Any]) -> None:
    """Copia a `normalized` la cuenta MT4 y sus estrategias, ya validadas."""
    if "mt4_strategies" in value:
        normalized["mt4_strategies"] = _mt4_strategies(value["mt4_strategies"])
    if "mt4_login" in value:
        login = _mt4_text(value["mt4_login"], "mt4_login", 32)
        if login and not login.isdigit():
            raise ValueError("mt4_login debe contener solo dígitos")
        normalized["mt4_login"] = login
    if "mt4_server" in value:
        normalized["mt4_server"] = _mt4_text(value["mt4_server"], "mt4_server", 160)


def require_mt4_account(
    audit_id: str, profile: dict[str, Any], password_saved: bool,
) -> None:
    """Con alguna estrategia en MT4, la cuenta MT4 tiene que estar completa."""
    if not profile.get("mt4_strategies"):
        return
    portfolio_id = int(profile.get("portfolio_id") or 0)
    for key, label in (("mt4_login", "login"), ("mt4_server", "servidor")):
        if not profile.get(key):
            raise ValueError(
                f"Falta el {label} de la cuenta MT4 del portafolio #{portfolio_id} ({audit_id})"
            )
    if not password_saved:
        raise ValueError(
            f"Guarda la contraseña de la cuenta MT4 del portafolio #{portfolio_id} ({audit_id})"
        )


def credentials_complete(profile: dict[str, Any], flags: dict[str, bool]) -> bool:
    """Las dos contraseñas siempre; la de la MT4 sólo si alguna estrategia sale de ella."""
    required = ["source_password_saved", "tester_password_saved"]
    if profile.get("mt4_strategies"):
        required.append("mt4_password_saved")
    return all(flags.get(key) for key in required)
