"""La ejecucion que publica el nodo, vista por el manager: nombre, veredicto y diario.

Los dos caminos que leen una ejecucion -la pantalla de Analisis y el vigilante
del cron- tienen que hacer **lo mismo** con ella, y por eso viven aqui las tres
piezas: como se llama el uso, como se convierte la materia prima en veredicto y
como se archiva ese veredicto en la serie historica.

Estaban separadas y se vio el 2026-10-20 con los datos reales: la ruta de
pantalla bajaba del agente el saldo historico del informe nativo de MT5 antes
de analizar, y el vigilante no. Con el autolote activo el analisis se niega -con
razon- a inventar el lote esperado sin ese saldo, asi que el archivado del
vigilante volvia en silencio y los usos con autolote (#109, #173, #170 y #148)
no entraron nunca en la serie. El nodo guarda **un** payload por uso, asi que
cada cita que pasaba borraba para siempre la semana anterior.
"""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.error
import urllib.parse
from collections import OrderedDict
from datetime import datetime
from typing import Any, Callable

from portfolio_manager import mt4_account_history, mt5_account_history

from . import live_audit_analysis, live_audit_autolot, live_audit_manual_inherit
from ..manager import manager_http
from ..common import safe_int
from .live_audit_archive import NON_ARCHIVABLE_STATUSES
from .live_audit_comment_links import comment_links_supported
from .live_audit_core import RUNNING_STATUSES
from .live_audit_starts import current_starts, starts_revision

BALANCE_ERRORS = (KeyError, ValueError, OSError, urllib.error.URLError, TimeoutError)
"""Lo que puede fallar al bajar el informe nativo. No impide analizar: queda
anotado en el perfil y el analisis explica por que no hay lote esperado."""


def audit_label(profile: dict[str, Any], audit_id: str) -> str:
    name = str(profile.get("deployment_name") or "").strip()
    portfolio_id = safe_int(profile.get("portfolio_id"), 0, minimum=1)
    return name or (f"Portafolio #{portfolio_id}" if portfolio_id else f"Uso {audit_id}")


def _node_payload(value: Any) -> dict[str, Any]:
    state = value.get("audit") if isinstance(value, dict) and isinstance(
        value.get("audit"), dict,
    ) else value
    payload = state.get("last_payload") if isinstance(state, dict) else None
    return payload if isinstance(payload, dict) else {}


def _native_report_source(
    node: dict[str, Any], payload: dict[str, Any], purpose: str,
) -> tuple[Callable[[], bytes], str]:
    """Como bajar del agente el HTML nativo de esta ejecucion, y su clave.

    El sha256 guardado es lo que ata el archivo al uso: sin comprobarlo, una
    ejecucion podria analizarse con el informe de otra.

    Al recalcular desde el archivo (`rebuild_stale_executions`) el HTML ya
    está en el manager y llega en `node["_archived_native"]`: no se pide al
    agente, que puede no tenerlo ya. Pasa por la misma comprobación de sha.
    """
    report = payload.get("real_account_report") or {}
    filename = str(report.get("filename") or "")
    audit_key = str((payload.get("request") or {}).get("audit_key") or payload.get("audit_key") or "")
    execution_id = str(payload.get("audit_id") or "")
    if not filename or not audit_key or not execution_id:
        raise ValueError(f"La ejecución no publicó el HTML nativo necesario para {purpose}")
    encoded = [urllib.parse.quote(item, safe="") for item in (audit_key, execution_id, filename)]

    archived = node.get("_archived_native")

    def load() -> bytes:
        if isinstance(archived, bytes):
            status, body = 200, archived
        else:
            status, body, _content_type = manager_http.node_artifact_request(
                node, f"/api/v1/live-audits/{encoded[0]}/artifacts/{encoded[1]}/{encoded[2]}",
                timeout=120,
            )
        if status != 200:
            raise ValueError(f"El nodo devolvió {status} al leer el HTML nativo para {purpose}")
        expected_sha = str(report.get("sha256") or "").lower()
        if expected_sha and hashlib.sha256(body).hexdigest() != expected_sha:
            raise ValueError(f"El HTML nativo de {purpose} no coincide con la ejecución guardada")
        return body

    return load, str(report.get("sha256") or f"{audit_key}:{execution_id}:{filename}")


def balance_history(node: dict[str, Any], value: Any) -> list[dict[str, Any]]:
    """El saldo historico del informe nativo de MT5 que el autolote necesita."""
    payload = _node_payload(value)
    if not payload:
        raise ValueError("La ejecución no publicó materia prima para calcular el autolote")
    load, cache_key = _native_report_source(node, payload, "el autolote")
    return live_audit_autolot.cached_balance_history(cache_key, load)


def recover_real_trades(node: dict[str, Any], value: Any) -> int:
    """Rellena o relee con el informe nativo las reales de una ejecucion guardada.

    Dos casos, y los dos se arreglan aqui sin relanzar nada porque el veredicto
    lo calcula el manager al leer:

    - **Sin ninguna real.** Las ejecuciones anteriores al contraste del nodo
      quedaron guardadas con `real_trades` vacio porque `history_deals_get`
      devolvio una cache vacia: el uso #170 del 18→24/10 publico cero con 50
      posiciones cerradas en su propio HTML.
    - **Reales que ya salieron de ese informe.** El HTML es el hecho observado
      (atado a la ejecucion por su sha256); leerlo es criterio. Cuando el
      lector se corrige, la ejecucion guardada tiene que verlo: el 2026-12-07
      `audit-105` de AXI llevaba tres comentarios mal casados por segundo de
      apertura, y obligar a repetir la auditoria para arreglar una lectura es
      lo que el reparto nodo/manager vino a evitar.

    Las reales que dio la API no se tocan: su comentario viene de cada deal.
    Devuelve cuantas operaciones quedaron leidas del informe; 0 si no habia
    nada que leer. No levanta: una ejecucion guardada tiene que poder leerse
    aunque su agente este apagado, y entonces se queda con lo que publico.
    """
    payload = _node_payload(value)
    if not payload or not payload.get("real_account_report"):
        return 0
    from_report = (
        (payload.get("real_history_detail") or {}).get("real_trades_source")
        == "native_terminal_report"
    )
    if payload.get("real_trades") and not from_report:
        return 0
    try:
        native = _native_history(node, payload)
    except (*BALANCE_ERRORS, SyntaxError) as exc:
        payload.setdefault("real_history_detail", {})["native_history_error"] = str(exc)
        return 0
    if not (native.closed or native.open_at_end):
        return 0
    payload["real_trades"] = [_transportable(trade) for trade in native.closed]
    detail = payload.setdefault("real_history_detail", {})
    detail["real_trades_source"] = "native_terminal_report"
    detail["native_closed_positions"] = len(native.closed)
    detail["trades_reconstructed"] = len(native.closed)
    detail["positions_open_at_period_end"] = len(native.open_at_end)
    # La clave que lee el análisis es ésta y está al nivel del payload, no en
    # `real_history_detail` ni con el prefijo `real_`: ahí la pone después él
    # mismo. Escribirla donde no es deja las posiciones vivas sin contar y sus
    # operaciones del tester salen como faltantes.
    payload["open_positions_at_period_end"] = [
        _transportable(row) for row in native.open_at_end
    ]
    return len(native.closed)


_NATIVE_CACHE: "OrderedDict[tuple[str, str, str], Any]" = OrderedDict()


def _native_history(node: dict[str, Any], payload: dict[str, Any]) -> Any:
    """El informe nativo leido con el lector actual, una vez por informe y periodo.

    Cada apertura de Analisis pasa por aqui; sin cache bajaria del agente un
    HTML de megas cada vez.
    """
    load, cache_key = _native_report_source(node, payload, "las operaciones reales")
    key = (cache_key, str(payload.get("period_start")), str(payload.get("period_end")))
    if key in _NATIVE_CACHE:
        _NATIVE_CACHE.move_to_end(key)
        return _NATIVE_CACHE[key]
    content = load()
    # Una cartera manual puede leer su cuenta real de una MT4 (`source_terminal`),
    # y el Statement de MT4 no es el informe de MT5: cada uno con su lector.
    reader = (
        mt4_account_history.read_native_mt4_history_bytes
        if mt4_account_history.is_mt4_statement(content)
        else mt5_account_history.read_native_account_history_bytes
    )
    native = reader(
        content, _moment(payload.get("period_start")), _moment(payload.get("period_end")),
    )
    _NATIVE_CACHE[key] = native
    while len(_NATIVE_CACHE) > 32:
        _NATIVE_CACHE.popitem(last=False)
    return native


def _moment(value: Any) -> datetime:
    return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))


def _transportable(trade: dict[str, Any]) -> dict[str, Any]:
    """La materia prima viaja en JSON, así que las horas van en ISO."""
    return {
        key: value.isoformat() if isinstance(value, datetime) else value
        for key, value in trade.items()
    }


def analysed_node_state(
    node: dict[str, Any], value: Any, profile: dict[str, Any],
    memory: Any = None, node_id: str = "",
) -> Any:
    """Aplica el criterio vigente del manager a la materia prima del nodo.

    Es la **unica** forma de analizar una ejecucion: con el autolote activo hay
    que bajar antes el saldo historico del agente, y un camino que se lo salte
    produce un analisis fallido en vez de un veredicto.

    Y es tambien donde se hereda el reporte manual, por lo mismo: la ejecucion
    nueva tiene que llegar corregida tanto a la pantalla como al archivado del
    vigilante, o la serie historica guardaria un veredicto peor del real.
    """
    if not live_audit_analysis.has_raw_material(value):
        return value
    profile = dict(profile)
    if "_manual_audit_starts" not in profile:
        audit = (value.get("audit") or value) if isinstance(value, dict) else {}
        dates = current_starts(node or {}, audit)
        if dates is not None:
            profile["_manual_audit_starts"] = dates
    fresh = live_audit_manual_inherit.reapply(node or {}, node_id, memory, value, dates=profile.get("_manual_audit_starts"))
    if fresh is not None:
        value = (
            {**value, "audit": fresh}
            if isinstance(value, dict) and isinstance(value.get("audit"), dict) else fresh
        )
    # Conservado en el resultado por compatibilidad con análisis archivados.
    # La capacidad ya no depende del broker.
    profile["_comment_links_supported"] = comment_links_supported(node or {})
    recover_real_trades(node or {}, value)
    if (profile.get("autolot") or {}).get("enabled"):
        try:
            profile["_autolot_balance_history"] = balance_history(node or {}, value)
        except BALANCE_ERRORS as exc:
            profile["_autolot_balance_error"] = str(exc)
    return live_audit_analysis.analyse_node_state(value, profile)


def _execution_id(audit: dict[str, Any]) -> str:
    result = audit.get("last_result") if isinstance(audit.get("last_result"), dict) else {}
    payload = audit.get("last_payload") if isinstance(audit.get("last_payload"), dict) else {}
    return str(
        audit.get("audit_id") or payload.get("audit_id") or result.get("audit_id")
        or result.get("completed_at") or ""
    )


def manual_evidence(audit: dict[str, Any]) -> str:
    """Qué reportes manuales lleva esta ejecución, en una sola cadena.

    Una ejecución archivada no se vuelve a archivar, y así es como Análisis
    seguía enseñando el 40 % de unas estrategias que ya se habían corregido a
    mano: el veredicto cambia sin que cambie la ejecución. Esto es lo que lo
    distingue sin tener que analizar otra vez para enterarse.
    """
    artifacts: list[Any] = []
    for holder in ("last_payload", "last_result"):
        value = audit.get(holder) if isinstance(audit, dict) else None
        if isinstance(value, dict):
            artifacts.extend(value.get("strategy_artifacts") or [])
    marks = sorted({
        f"{artifact.get('source_set')}:{artifact.get('manual_report_sha256')}"
        for artifact in artifacts
        if isinstance(artifact, dict) and artifact.get("manual_report_sha256")
    })
    return hashlib.sha1("|".join(marks).encode("utf-8")).hexdigest()[:16] if marks else ""


def analysis_revision(result: dict[str, Any]) -> str:
    """Huella del detalle que Análisis está enseñando ahora."""
    detail = result.get("comparison_detail") if isinstance(result, dict) else {}
    packed = json.dumps(detail or {}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha1(packed.encode("utf-8")).hexdigest()[:16]


def _archive_entry(
    audit: dict[str, Any], profile: dict[str, Any], audit_key: str, execution_id: str,
    result: dict[str, Any],
) -> dict[str, Any]:
    account = result.get("account") or {}
    return {
        "audit_key": audit_key, "execution_id": execution_id,
        "manual_reports": manual_evidence(audit),
        "analysis_revision": analysis_revision(result),
        "portfolio_id": safe_int(result.get("portfolio_id"), 0, minimum=0),
        "portfolio_type": str(result.get("portfolio_type") or ""),
        "deployment_name": str(profile.get("deployment_name") or ""),
        "executed_at": str(
            (result.get("analysis") or {}).get("executed_at") or result.get("completed_at") or ""
        ),
        "completed_at": str(result.get("completed_at") or ""),
        "period_start": str(result.get("period_start") or ""),
        "period_end": str(result.get("period_end") or ""),
        "currency": str(account.get("currency") or ""),
        "source_login": str(account.get("login") or ""),
        "source_server": str(account.get("server") or ""),
        "status": str(audit.get("status") or ""),
        "criterion_version": live_audit_analysis.CRITERION_VERSION,
        "manual_audit_starts_revision": (result.get("analysis") or {}).get("manual_audit_starts_revision", ""),
    }


def _archive_failure(
    server: Any, node: dict[str, Any], node_id: str, audit_key: str,
    profile: dict[str, Any], execution_id: str, reason: str,
) -> None:
    """Un archivado imposible deja rastro, una vez por ejecucion.

    Volver callando es lo que dejo la serie semanal a medias sin que nadie
    pudiera enterarse: el nodo sustituye su unico payload en la cita siguiente.
    """
    message = reason or "El análisis del manager no produjo una comparación que archivar."
    runs = getattr(server, "live_audit_runs", None)
    notifications = getattr(server, "live_audit_notifications", None)
    key = runs.key(node_id, audit_key) if runs is not None else ""
    if runs is not None and str(runs.record(key).get("archive_issue") or "") == execution_id:
        return
    sys.stderr.write(f"[live-audit-archive] {node_id}/{audit_key}: {message}\n")
    if runs is None or notifications is None:
        return
    runs.update(key, archive_issue=execution_id, archive_message=message)
    notifications.add(
        "warning", f"No se pudo archivar la auditoría: {audit_label(profile, audit_key)}",
        message, node_id=node_id, node_name=str(node.get("name") or node_id),
        audit_id=audit_key, portfolio_id=safe_int(profile.get("portfolio_id"), 0, minimum=0),
        kind="archive_failed",
    )


def _archivable_execution(audit: dict[str, Any], execution_id: str) -> bool:
    """¿Es `execution_id` una ejecución terminada y con materia prima suya?

    Dos formas de que no lo sea, y las dos llegaban aquí como «no se pudo
    archivar», que es el mismo aviso que se da cuando el análisis falla de
    verdad. La ruta de pantalla y la de la portada archivan en cada sondeo,
    miren el uso como lo miren, así que las dos salen a los pocos segundos de
    lanzar una auditoría:

    - **Sigue corriendo.** El agente escribe el `audit_id` nuevo al arrancar y
      no hay nada que archivar hasta que termine. Pasó con #185 y #186 de
      RoboForex el 2026-10-31: tres y dos lanzamientos, un aviso cada uno,
      siempre entre 19 y 36 segundos después del arranque.
    - **La materia prima es de otra ejecución.** El agente conserva el
      `last_payload` anterior mientras la nueva trabaja, así que analizarlo
      archivaría el veredicto de la semana pasada con el identificador de hoy.
      Es la misma trampa que dejó fuera a `failed`, `stopped` e `idle` el
      2026-10-20, por la otra puerta.
    """
    status = str(audit.get("status") or "")
    if status in NON_ARCHIVABLE_STATUSES or status in RUNNING_STATUSES:
        return False
    for holder in ("last_payload", "last_result"):
        value = audit.get(holder)
        evidence = str(value.get("audit_id") or "") if isinstance(value, dict) else ""
        if evidence:
            return evidence == execution_id
    # Sin materia prima no hay con qué contradecir la ejecución visible: se
    # deja pasar y el aviso de «no se pudo archivar» vuelve a decir la verdad.
    return True


def _published_view(audit: dict[str, Any]) -> dict[str, Any]:
    """El uso visto desde la ejecución que sigue publicando.

    Un intento fallido o detenido deja `audit_id` en él, y la última ejecución
    buena en `last_payload` (o en `last_result`, ya analizada: el análisis
    quita el payload). Archivarla con el identificador del intento era la
    trampa del 2026-10-20; no archivarla, la del 2026-12-07: `audit-105` de
    AXI quedó `failed` con la buena de las 04:32 publicada, y su análisis
    corregido —las parejas de Tesla— no podía sustituir al archivado. Esa
    ejecución cubre 01/10→06/12 y, por cubrir más, es la que pone todas las
    operaciones de las tablas del histórico.
    """
    published = ""
    for holder in ("last_payload", "last_result"):
        value = audit.get(holder)
        if isinstance(value, dict) and value.get("audit_id"):
            published = str(value["audit_id"])
            break
    if (
        published and published != str(audit.get("audit_id") or "")
        and str(audit.get("status") or "") in NON_ARCHIVABLE_STATUSES
    ):
        return {**audit, "status": "completed", "audit_id": published}
    return audit


def rebuild_stale_executions(
    server: Any, node_id: str, audit_key: str, profile: dict[str, Any],
    *, dates: dict[str, str] | None = None,
) -> int:
    """Rehace desde su materia prima lo archivado con un criterio anterior.

    Es la respuesta a «si se borra la carpeta del agente, ¿cómo se reconstruyen
    las tablas del histórico?»: con el payload y el HTML que guarda el propio
    archivo, sin preguntar al agente. Sólo toca las entradas de otra
    `CRITERION_VERSION` que tengan materia prima; las demás se quedan con el
    veredicto de su día. Aplica el perfil de hoy, porque recalcular con la
    lógica corregida es justo lo que se pide. Devuelve cuántas rehizo.
    """
    archive = getattr(server, "live_audit_archive", None)
    if archive is None:
        return 0
    portfolio_id = safe_int(profile.get("portfolio_id"), 0)
    revision = starts_revision(dates) if dates is not None else None
    rebuilt = 0
    for entry in list(archive.index(node_id)):
        execution_id = str(entry.get("execution_id") or "")
        if str(entry.get("audit_key") or "") != audit_key:
            continue
        same_portfolio = revision is not None and portfolio_id == entry.get("portfolio_id")
        dates_changed = same_portfolio and revision != entry.get("manual_audit_starts_revision", "")
        if entry.get("criterion_version") == live_audit_analysis.CRITERION_VERSION and not dates_changed:
            continue
        raw = archive.raw(node_id, audit_key, execution_id)
        if raw is None:
            continue
        payload, native = raw
        state = {"status": "completed", "audit_id": execution_id, "last_payload": payload}
        analysed = analysed_node_state(
            {"_archived_native": native} if native else {}, {"audit": state},
            {**profile, "_manual_audit_starts": dates} if same_portfolio else profile,
        )
        result = ((analysed or {}).get("audit") or {}).get("last_result")
        if not isinstance(result, dict) or not result.get("comparison_detail"):
            continue
        archive.remember(
            node_id, _archive_entry(state, profile, audit_key, execution_id, result),
            dict(result["comparison_detail"]),
        )
        rebuilt += 1
    return rebuilt


def _keep_raw_material(
    archive: Any, node: dict[str, Any], node_id: str, audit_key: str,
    execution_id: str, audit: dict[str, Any],
) -> None:
    """Guarda una vez el payload del agente y su HTML nativo junto al veredicto.

    Se copia antes de analizar, tal como lo publicó el agente: el análisis
    relee las reales encima del mismo diccionario. Si la ejecución tiene HTML
    nativo y el agente no lo entrega (apagado, o el 404 de un agente sin
    reiniciar), no se guarda nada y se reintenta en la vuelta siguiente: un
    payload sin su HTML ya no podría releer el comentario de sus reales.
    """
    payload = audit.get("last_payload")
    if (
        not isinstance(payload, dict) or str(payload.get("audit_id") or "") != execution_id
        or archive.has_raw(node_id, audit_key, execution_id)
    ):
        return
    original = json.loads(json.dumps(payload, default=str))
    native: bytes | None = None
    if payload.get("real_account_report"):
        try:
            native = _native_report_source(node, payload, "el archivo")[0]()
        except BALANCE_ERRORS:
            return
    try:
        archive.keep_raw(node_id, audit_key, execution_id, original, native)
    except OSError as exc:
        sys.stderr.write(
            f"[live-audit-archive] {node_id}/{audit_key}: materia prima sin guardar: {exc}\n"
        )


def archive_execution(
    server: Any, node: dict[str, Any], node_id: str, audit_key: str,
    audit: dict[str, Any], profile: dict[str, Any], *, refresh: bool = False,
) -> None:
    """Guarda en el diario la ejecución terminada que el nodo enseña.

    Se guarda **el veredicto del manager**, no la materia prima: el Excel de
    atribución y las parejas decididas a mano ya están aplicados, y así la
    serie histórica enseña lo mismo que enseñó Análisis ese día. Por eso hace
    falta el `node`: con el autolote activo el veredicto no existe sin el saldo
    histórico que vive en el informe nativo del agente.

    El vigilante es idempotente por ejecución, que es lo que lo convierte
    también en la forma de rescatar lo que ya existía. La ruta histórica usa
    ``refresh`` porque acaba de recalcular esa ejecución y tiene que sustituir
    una copia archivada con un criterio anterior.
    """
    archive = getattr(server, "live_audit_archive", None)
    audit = _published_view(audit)
    execution_id = _execution_id(audit)
    if archive is None or not execution_id or not _archivable_execution(audit, execution_id):
        return
    _keep_raw_material(archive, node, node_id, audit_key, execution_id, audit)
    dates = current_starts(node, audit)
    rebuild_stale_executions(server, node_id, audit_key, profile, dates=dates)
    if not refresh and archive.knows(
        node_id, audit_key, execution_id, manual_evidence(audit),
    ):
        return
    if refresh:
        state = dict(audit)
    else:
        analysed = analysed_node_state(
            node, {"audit": dict(audit)}, {**profile, "_manual_audit_starts": dates},
            memory=getattr(server, "live_audit_manual_memory", None), node_id=node_id,
        )
        state = (analysed or {}).get("audit") or {}
    result = state.get("last_result")
    if not isinstance(result, dict) or not result.get("comparison_detail"):
        _archive_failure(
            server, node, node_id, audit_key, profile, execution_id,
            str(state.get("analysis_error") or ""),
        )
        return
    if refresh and archive.knows(
        node_id, audit_key, execution_id, manual_evidence(audit), analysis_revision(result),
    ):
        return
    archive.remember(
        node_id, _archive_entry(audit, profile, audit_key, execution_id, result),
        dict(result.get("comparison_detail") or {}),
    )
