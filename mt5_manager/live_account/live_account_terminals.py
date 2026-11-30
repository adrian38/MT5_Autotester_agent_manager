"""Si una auditoría tiene cogidas las terminales del agente.

El candado del agente es **uno** para auditar y para sondear: su `is_running`
mira las dos cosas, porque el recurso es la cuenta guardada de cada terminal.
El cron de auditoría ya se apartaba de un sondeo en marcha
(`live_audit_watch.node_account_snapshot_running`); las dos citas de cuentas no
miraban el caso contrario.

El 2026-11-30 el manager arrancó a las 07:18 con la auditoría del sábado y la
relectura del patrimonio del domingo pendientes. La auditoría larga de Vantage
entró a las 07:18:18 y la relectura a las 07:18:23: `GET /api/v1/status` sólo
enseña el trabajo de pruebas (`job`), así que el agente parecía libre, contestó
409 «Ya hay una auditoría o un sondeo utilizando las terminales del nodo» y la
cita se dio por cerrada hasta el domingo siguiente.

Sólo un «sí» del agente frena. Uno que no contesta o una respuesta que no se
entiende se dejan pasar: si de verdad estuviera ocupado volvería a rechazarlo,
y el candado de verdad sigue siendo el suyo.
"""
from __future__ import annotations

import urllib.error
from typing import Any

from ..live_audit.live_audit_core import RUNNING_STATUSES
from ..manager import manager_http

BUSY_TEXT = "utilizando las terminales del nodo"
"""Lo que distingue un «ocupado» del agente de cualquier otro rechazo.

El agente contesta 409 a todo lo que rechaza, también a una petición mal
formada (`ValueError`), así que el código no basta. El texto es el mismo en los
cuatro runtimes: «Ya hay una auditoría o un sondeo utilizando las terminales
del nodo» al sondear y «Ya hay una auditoría utilizando …» al auditar.
"""


def rejected_as_busy(status: int, response: Any) -> bool:
    """Si el agente rechazó porque sus terminales estaban ocupadas."""
    error = response.get("error") if isinstance(response, dict) else response
    return status == 409 and BUSY_TEXT in str(error or "")


def audit_running(node: dict[str, Any]) -> str:
    """Por qué las terminales están ocupadas por una auditoría, o cadena vacía."""
    try:
        status, value = manager_http.node_request(
            node, "GET", "/api/v1/live-audits", timeout=10,
        )
    except (OSError, urllib.error.URLError, TimeoutError, ValueError):
        return ""
    if status != 200 or not isinstance(value, dict):
        return ""
    audits = value.get("audits")
    if not isinstance(audits, dict):
        return ""
    running = sorted(
        str(audit_id) for audit_id, audit in audits.items()
        if isinstance(audit, dict) and str(audit.get("status") or "") in RUNNING_STATUSES
    )
    if not running:
        return ""
    return f"hay una auditoría en curso en sus terminales ({', '.join(running)})"
