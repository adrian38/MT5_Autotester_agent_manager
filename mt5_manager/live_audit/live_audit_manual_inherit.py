"""Reaplicar a la ejecución nueva el reporte manual que corrigió a la anterior.

Lo único que descarta un reporte manual es que la ejecución nueva ya traiga el
100 % de calidad por su cuenta. Mientras el backtest siga saliendo con el
historial de ticks incompleto, la corrección que el usuario aportó una vez vale
y se vuelve a aplicar sola: el 20 de octubre de 2026 la primera noche del cron
dejó tres estrategias de XAUUSD otra vez al 40 % y la pantalla volvió a pedir
los tres HTML que ya se habían subido el 13.

No hay nada que portar al agente. Se reenvía el HTML guardado al mismo endpoint
que usa el navegador (`POST /api/v1/live-audits/<uso>/reports`), así que el nodo
lo valida como cualquier carga: nombre exacto del `.set`, símbolo, timeframe y
History Quality 100 %. Si algo no cuadra, el nodo lo rechaza igual que
rechazaría al usuario.

La ventana sí la comprueba este lado, porque el nodo no mira fechas: un reporte
de otra ventana se aplicaría tan campante y el veredicto compararía días que la
auditoría no cubre. Cuando no coincide se deja dicho en la ficha de la
estrategia, para que la pantalla lo cuente en vez de pedir el archivo a secas.
"""
from __future__ import annotations

import base64
import sys
import threading
import urllib.error
import urllib.parse
from pathlib import Path
from typing import Any

from . import live_audit_manual_memory as manual_memory
from .live_audit_exclusions import strategy_starts
from .live_audit_starts import apply_starts
from ..manager import manager_http

MINIMUM_QUALITY = 99.995
"""El mismo umbral que exige el nodo para aceptar un reporte manual."""

MAXIMUM_ATTEMPTS = 3
"""Reintentos por ejecución y proceso: el agente puede estar apagado un rato,
pero un bucle de cargas contra un nodo que siempre falla no ayuda a nadie."""

MAXIMUM_REPORT_BYTES = 500_000
MAXIMUM_TOTAL_BYTES = 700_000
MAXIMUM_REPORTS = 20
"""Los mismos límites por carga que aplica el nodo. Se respetan aquí porque un
uso con muchas estrategias corregidas los pasa sin esfuerzo -siete HTML ya son
700 KB- y el nodo rechaza **el lote entero**: se manda en varias cargas."""

REAPPLY_ERRORS = (KeyError, ValueError, OSError, urllib.error.URLError, TimeoutError)

_attempts: dict[tuple[str, str, str], int] = {}
_attempts_lock = threading.Lock()


def _state(value: Any) -> dict[str, Any]:
    nested = value.get("audit") if isinstance(value, dict) else None
    return nested if isinstance(nested, dict) else (value if isinstance(value, dict) else {})


def _payload(value: Any) -> dict[str, Any]:
    payload = _state(value).get("last_payload")
    return payload if isinstance(payload, dict) else {}


def _quality(artifact: dict[str, Any]) -> float | None:
    value = artifact.get("history_quality_pct")
    return float(value) if isinstance(value, (int, float)) else None


def pending_artifacts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Las estrategias cuyo backtest no acredita el 100 % por sí mismo."""
    pending = []
    for artifact in payload.get("strategy_artifacts") or []:
        if not isinstance(artifact, dict) or not artifact.get("source_set"):
            continue
        if str(artifact.get("report_source") or "") == manual_memory.MANUAL_SOURCE:
            continue
        quality = _quality(artifact)
        if quality is not None and quality < MINIMUM_QUALITY:
            pending.append(artifact)
    return pending


def covers_window(record: dict[str, Any], span: tuple[str, str], *, start_on: str = "") -> bool:
    """¿El backtest guardado abarca la ventana que se está auditando?

    No hace falta que sea la misma ventana: lo que se compara son operaciones,
    y el análisis ya se queda sólo con las de la ventana auditada. Un backtest
    más ancho sirve igual, y así una corrección manual aguanta las citas
    siguientes del cron en vez de caducar cada noche.

    Lo que no sirve es un backtest que no llegue a esas fechas: ahí no hay
    operaciones que aportar, y pedir el reporte otra vez es lo correcto.
    """
    start = str(record.get("backtest_start") or "")
    end = str(record.get("backtest_end") or "")
    if not start or not end:
        # Una ficha sin rango -un HTML que no se dejó interpretar- sólo se
        # hereda sobre la misma ventana para la que se aceptó.
        return (str(record.get("period_start") or ""), str(record.get("period_end") or "")) == span
    return start <= max(span[0][:10], start_on) and end >= span[1][:10]


def _project_roots(node: dict[str, Any]) -> list[Path]:
    """Raices visibles para el manager, dentro y fuera del contenedor."""
    roots: list[Path] = []
    for field in ("portfolio_project_dir", "node_project_dir"):
        value = str(node.get(field) or "").strip()
        if not value:
            continue
        try:
            root = Path(value).expanduser().resolve()
        except OSError:
            continue
        if root.is_dir() and root not in roots:
            roots.append(root)
    return roots


def _legacy_reports(
    node: dict[str, Any], node_id: str, audit_key: str, source_set: str,
) -> list[Path]:
    """Cargas aceptadas antes de que el manager conservara su propia copia."""
    stem = Path(source_set).stem
    expected = {f"manual_{stem}.htm".casefold(), f"manual_{stem}.html".casefold()}
    found: list[Path] = []
    for root in _project_roots(node):
        audit_dir = root / "runtime" / node_id / "live_audits" / f"audit_{audit_key}"
        try:
            executions = sorted(
                (path for path in audit_dir.iterdir() if path.is_dir()), reverse=True,
            )
        except OSError:
            continue
        for execution in executions:
            reports = execution / "reports"
            try:
                # El nombre antes del `stat`, y no al revés: aquí sólo se
                # buscan dos nombres, pero estas carpetas guardan además un
                # artefacto automático por estrategia y ejecución. Preguntar
                # por todos cuesta 3,4 ms cada uno sobre el bind mount del
                # proyecto del agente -0,05 ms en el host-, y la portada
                # repite el barrido por estrategia pendiente cada 60 s: el uso
                # 109 de AXI eran 7.584 preguntas, 22 de sus 24 segundos.
                # Medido en `ai_context/manager_bind_mount_stat_cost.md`.
                found.extend(
                    path for path in reports.iterdir()
                    if path.name.casefold() in expected and path.is_file()
                )
            except OSError:
                continue
    return found


def _legacy_content(
    node: dict[str, Any], node_id: str, audit_key: str, source_set: str,
    span: tuple[str, str], *, start_on: str,
) -> bytes | None:
    """El HTML histórico más reciente que realmente cubra esta ejecución."""
    for path in _legacy_reports(node, node_id, audit_key, source_set):
        start, end = manual_memory.backtest_range(path)
        if not covers_window({"backtest_start": start, "backtest_end": end}, span, start_on=start_on):
            continue
        try:
            return path.read_bytes()
        except OSError:
            continue
    return None


def _claim(node_id: str, audit_key: str, execution_id: str) -> bool:
    key = (node_id, audit_key, execution_id)
    with _attempts_lock:
        if _attempts.get(key, 0) >= MAXIMUM_ATTEMPTS:
            return False
        _attempts[key] = _attempts.get(key, 0) + 1
    return True


def _upload(
    memory: Any, node: dict[str, Any], node_id: str, audit_key: str, artifact: dict[str, Any],
    span: tuple[str, str], execution_id: str, *, start_on: str,
) -> dict[str, Any] | None:
    """El HTML guardado de esa estrategia, listo para reenviar, si procede."""
    source_set = str(artifact.get("source_set") or "")
    record = memory.lookup(node_id, audit_key, source_set)
    content: bytes | None = None
    covered = record and covers_window(record, span, start_on=start_on)
    if covered and str(record.get("execution_id") or "") != execution_id:
        try:
            content = memory.content(node_id, audit_key, source_set)
        except REAPPLY_ERRORS as exc:
            artifact["manual_report_error"] = str(exc)
    elif record and not covered:
        artifact["manual_report_other_window"] = {
            "backtest_start": str(record.get("backtest_start") or ""),
            "backtest_end": str(record.get("backtest_end") or ""),
            "period_start": str(record.get("period_start") or ""),
            "period_end": str(record.get("period_end") or ""),
            "uploaded_at": str(record.get("uploaded_at") or ""),
        }
    if content is None:
        content = _legacy_content(node, node_id, audit_key, source_set, span, start_on=start_on)
    if content is None:
        return None
    artifact.pop("manual_report_error", None)
    artifact.pop("manual_report_other_window", None)
    if len(content) > MAXIMUM_REPORT_BYTES:
        artifact["manual_report_error"] = (
            f"El reporte guardado ocupa {len(content)} bytes y el nodo acepta "
            f"{MAXIMUM_REPORT_BYTES} como máximo"
        )
        return None
    return {
        "filename": manual_memory.canonical_name(source_set),
        "content_base64": base64.b64encode(content).decode("ascii"),
        "content": content,
        "bytes": len(content),
    }


def reapply(
    node: dict[str, Any], node_id: str, memory: Any, value: Any, *, dates: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """Devuelve el estado del nodo ya corregido, o `None` si no había nada que hacer."""
    payload = _payload(value)
    audit_key = str(
        payload.get("audit_key") or (payload.get("request") or {}).get("audit_key") or ""
    )
    execution_id = str(payload.get("audit_id") or "")
    if memory is None or not audit_key or not execution_id:
        return None
    span = manual_memory.window(payload)
    starts = strategy_starts(apply_starts(payload, dates) if dates is not None else payload)
    reports = []
    for artifact in pending_artifacts(payload):
        first = starts.get(str(artifact.get("strategy") or ""))
        start_on = first.isoformat() if first else ""
        if first and start_on > span[1][:10]:
            continue
        upload = _upload(memory, node, node_id, audit_key, artifact, span, execution_id, start_on=start_on)
        if upload:
            reports.append(upload)
    if not reports or not _claim(node_id, audit_key, execution_id):
        return None
    return _send(node, node_id, audit_key, memory, reports)


def _batches(reports: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Cargas que el nodo puede aceptar: ni más de 20 ni más de 700 KB."""
    batches: list[list[dict[str, Any]]] = []
    total = 0
    for report in reports:
        if (
            not batches or len(batches[-1]) >= MAXIMUM_REPORTS
            or total + report["bytes"] > MAXIMUM_TOTAL_BYTES
        ):
            batches.append([])
            total = 0
        batches[-1].append(report)
        total += report["bytes"]
    return batches


def _send(
    node: dict[str, Any], node_id: str, audit_key: str, memory: Any, reports: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Reenvía los reportes al nodo y anota la ejecución donde quedaron."""
    path = f"/api/v1/live-audits/{urllib.parse.quote(audit_key, safe='')}/reports"
    applied: dict[str, Any] | None = None
    for batch in _batches(reports):
        body = {"reports": [
            {"filename": report["filename"], "content_base64": report["content_base64"]}
            for report in batch
        ]}
        try:
            status, value = manager_http.node_request(node, "POST", path, body, timeout=120)
        except REAPPLY_ERRORS as exc:
            sys.stderr.write(f"[live-audit-manual] {node_id}/{audit_key}: no se pudo reaplicar: {exc}\n")
            break
        if status != 200:
            detail = value.get("error") if isinstance(value, dict) else value
            sys.stderr.write(
                f"[live-audit-manual] {node_id}/{audit_key}: el nodo rechazó la herencia: {detail}\n"
            )
            break
        contents = {report["filename"].casefold(): report["content"] for report in batch}
        memory.remember(node_id, audit_key, _payload(value), contents)
        applied = _state(value)
        sys.stderr.write(
            f"[live-audit-manual] {node_id}/{audit_key}: {len(batch)} reporte(s) manual(es) "
            "reaplicados a la ejecución nueva.\n"
        )
    return applied
