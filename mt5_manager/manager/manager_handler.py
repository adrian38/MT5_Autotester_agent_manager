"""El servidor HTTP del manager: que ruta atiende que, y como responde.

Las rutas de cada area viven en su modulo (`manager_portfolio_routes`,
`manager_live_audit_routes`, `manager_schedule_routes`, `correlation_routes`,
`experiment_routes`, `seed_experiment_routes`, `prop_experiment_routes`); aqui
quedan el despacho, las respuestas y lo que se reenvia al nodo tal cual.
"""
from __future__ import annotations

import json
import mimetypes
import re
import sqlite3
import sys
import threading
import traceback
import urllib.error
import urllib.parse
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any

from . import correlation_routes
from .. import dev_branch
from ..experiment import experiment_routes
from ..experiment import seed_experiment_routes
from .. import guided_batches
from . import manager_http
from . import manager_account_routes
from . import manager_live_audit_routes
from . import manager_login_routes
from . import manager_portfolio_routes
from . import manager_pulse
from . import manager_push_routes
from . import manager_schedule_routes
from . import manager_summary_routes
from . import manager_tls
from . import manager_wallet_optimize_routes
from . import shared_exclusion_routes
from . import tester_routes
from ..prop import prop_experiment_routes
from ..common import json_bytes, safe_int, utc_now
from .manager_http import NODE_CONTROL_ACTIONS, NODE_CONTROL_TIMEOUT, submit_guided_to_node, submit_repair_request
from .manager_restart import RestartAlreadyRunning
from ..portfolio.portfolio_scope import normalize_portfolio_scope
# `STATIC_DIR` se reexporta porque `manager.py` y las pruebas lo importan de
# aqui desde antes de que `static_files` existiera.
from ..static_files import STATIC_DIR, static_path  # noqa: F401

# `mimetypes` no conoce `.webmanifest` en Windows, y ahi `guess_type` devuelve
# `None`: el manifiesto saldria como `application/octet-stream` y el navegador
# no lo leeria, asi que no habria nada que instalar en la pantalla de inicio.
mimetypes.add_type("application/manifest+json", ".webmanifest")

# Lo que un vigilante externo necesita para detectar que algo terminó o falló.
# `/api/nodes` ronda los 400 KB porque lleva el comando completo, el pipeline y
# el snapshot de la base de cada nodo; sondear eso cada medio minuto desde un
# móvil no es razonable, así que `/api/pulse` proyecta solo estos campos.
STATIC_FILES = {
    "app.js", "styles.css", "dashboard.js", "dashboard.css", "dashboard_metrics.js",
    # La portada de cuentas reales, que es la raiz. `dashboard.html` sigue
    # servido en `/live_portfolios.html`, con su enlace en la cabecera.
    "accounts.js", "accounts.css",
    "carteras.html", "carteras.js", "carteras.css", "carteras_page.js", "carteras_strategies.js",
    "carteras_improve.js", "carteras_optimize.js",
    # El ojo de las contraseñas, en las dos pantallas que piden una cuenta de
    # terminal: la portada (sincronizar simbolos) y la de auditoria.
    "password_reveal.js",
    "live_audit_reproduction.js",
    # El boton superior «Auditoria programada» y su campana: los montan la
    # portada y Generacion, porque la cita es del manager entero.
    "live_audit_schedule.js", "live_audit_schedule.css",
    # Y el del sondeo diario de cuentas, que se monta en las mismas
    # cabeceras: lanzarlo no puede exigir pasar antes por la portada.
    "live_account_schedule.js",
    # El panel centralizado de actividad de las tres pantallas de real. Si no
    # se sirve, el resto de la pagina sigue funcionando y el 404 sólo borra la
    # barra de progreso y su botón único de detener.
    "process_monitor.js",
    # La navegacion comun: los seis destinos que toda pantalla ofrece, en el
    # mismo orden. Lo cargan las dieciocho, delante de la campana.
    "main_nav.js",
    # El resumen del mes cerrado, que es una pantalla propia: su boton lo pone
    # el bloque comun de arriba, con la chapa de meses sin leer, y abre una
    # ventana nueva. Hasta el 2026-11-13 lo montaba `monthly_summary_button.js`
    # y solo en las dos pantallas de operacion real.
    "monthly_summary.html", "monthly_summary.js", "monthly_summary.css",
    # El grafico mes a mes de una cuenta: beneficio contra drawdown desde su
    # primer cierre. Solo lo carga la portada, que es donde esta el boton.
    "live_account_monthly.js",
    # El dialogo que elige a que cuenta se sondea cada tarjeta y con que
    # agente. Tambien solo en la portada: el icono que lo abre esta ahi.
    "live_account_alternate.js",
    # El patrimonio: el saldo de todas las cuentas mes a mes, lo ingresado y lo
    # retirado. Pantalla propia, la primera del bloque comun de navegacion.
    "patrimonio.html", "patrimonio.js", "patrimonio.css",
    # Los avisos del dispositivo. `sw.js` se sirve desde la raiz a proposito:
    # un service worker solo manda en su carpeta y en las de debajo, asi que
    # colgado de cualquier subruta no veria el resto del manager. El manifiesto
    # y los iconos son lo que iOS exige para instalarlo en la pantalla de
    # inicio, que es el unico modo de que Safari acepte avisos.
    "sw.js", "web_push.js", "manifest.webmanifest",
    # El boton «Reiniciar manager» de las pantallas que no lo traen escrito
    # en su HTML. Se carga antes que la campana, que se coloca delante de el.
    "manager_restart.js",
    "icon-192.png", "icon-512.png", "icon-180.png",
    "universe.html", "universe.js",
    "live_audit.html", "live_audit.js", "live_audit_autolot.js", "live_audit.css",
    # Las estrategias de una cartera manual que operan en una cuenta MT4.
    "live_audit_mt4.js",
    "live_audit_result.html", "live_audit_result.js", "live_audit_result.css",
    "excel_workbook.js",
    "live_audit_analysis.html", "live_audit_analysis.js", "live_audit_analysis.css",
    # La serie de auditorias archivadas: tabla propia, debajo de la del periodo.
    "live_audit_history.js",
    "live_audit_history_verdicts.js",
    "portfolios.html", "portfolios.js",
    "portfolios_monthly.html", "portfolios_monthly.js",
    "portfolio_improvement.js", "portfolio_monthly_improvement.js", "portfolio_repair.js",
    "portfolio_comparison.js", "portfolio_manual_check.js",
    # El analisis de una comprobacion manual, en su propia pestana: las cifras
    # de los dos informes de cada estrategia y sus dos curvas.
    "manual_check_analysis.html", "manual_check_analysis.js", "manual_check_analysis.css",
    # El historico OHLC guardado del portafolio, por estrategia y combinado.
    "portfolio_history.html", "portfolio_history.js", "portfolio_history.css",
    # La curva y los valles, compartidos con la pantalla de manuales: las dos
    # dibujan lo mismo y dos copias acabarian enseñando dos cosas distintas.
    "portfolio_curve_view.js",
    "portfolios_grid.html", "portfolios_grid.js",
    "portfolio_manual.html", "portfolio_manual.js", "manual_set_drafts.js",
    "manual_portfolios.html", "manual_portfolios.js",
    # Primitiva compartida por los tres ambitos: el dialogo del motivo de
    # exclusion y las etiquetas de sus tres codigos. La interfaz de cada
    # ambito sigue siendo suya; lo que no puede divergir es el codigo que
    # viaja al nodo y decide que se escribe en la memoria del agente.
    "exclusion_reason.js",
    # Importar es el reflejo de exportar y hereda su transporte: la lectura del
    # ZIP y el resumen del resultado no pueden divergir entre pantallas.
    "portfolio_transfer.js",
    # El DD historico a 0,01 de cada miembro, que pintan las dos pantallas UBS
    # en la tabla de detalle. Sin servirlo, `historicalDdCell` no existe y el
    # detalle de un portafolio guardado se queda en blanco.
    "portfolio_historical_dd.js",
}

NODE_ACTION_TARGETS = {
    "start": "/api/v1/jobs/generation",
    "stop": "/api/v1/jobs/stop",
    "pause": "/api/v1/jobs/pause",
    "resume": "/api/v1/jobs/resume",
    "restart": "/api/v1/application/restart",
    "repair": "/api/v1/jobs/repair",
    "regression": "/api/v1/jobs/regression",
    "cleanup": "/api/v1/jobs/cleanup",
    "universe": "/api/v1/universe/symbols",
    "universe-sync": "/api/v1/universe/sync",
    "universe-history-preview": "/api/v1/universe/history-preview",
    "universe-history": "/api/v1/jobs/universe-history",
    "universe-disable-preview": "/api/v1/universe/disable-preview",
    "universe-disable-no-history": "/api/v1/universe/disable-no-history",
    "universe-trade-disabled-preview": "/api/v1/universe/trade-disabled-preview",
    "universe-disable-trade-disabled": "/api/v1/universe/disable-trade-disabled",
}

class ManagerHandler(BaseHTTPRequestHandler):
    server: "ManagerServer"

    # Lo que escapa de una ruta no llega al navegador: `socketserver` imprime
    # la traza y cierra la conexion **sin respuesta**, y ahi `fetch` sólo sabe
    # decir «Failed to fetch». Le pasa a cualquier reenvio al agente que tarde
    # mas que su timeout o se quede sin red -la captura esta puesta ruta a ruta
    # y 15 de los 45 reenvios no la tienen-, y tambien lo provoco un valor no
    # serializable colado en un POST. La red va aqui, en el despacho, para que
    # el motivo viaje como JSON: es lo que las pantallas saben enseñar.
    _answered = False

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stdout.write("[manager-http] " + (fmt % args) + "\n")

    def send_response(self, code: int, message: str | None = None) -> None:
        # El unico sitio por el que pasan todas las respuestas, `send_error`
        # incluido: desde aqui se sabe si aun queda algo que contestar.
        self._answered = True
        super().send_response(code, message)

    def _dispatch(self, route: Callable[[], None]) -> None:
        self._answered = False
        try:
            route()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            self._answer_failure(502, f"El agente no respondio: {exc}")
        except Exception as exc:  # la alternativa es cortar la conexion
            self._answer_failure(500, f"Error interno del manager: {exc}")

    def _answer_failure(self, status: int, message: str) -> None:
        """Deja la traza en el log y contesta, si aun se puede contestar."""
        sys.stderr.write(f"[manager-http] {self.command} {self.path}: {message}\n")
        sys.stderr.write(traceback.format_exc())
        if self._answered:
            return
        try:
            self._send_json(status, {"error": message})
        except OSError:
            pass

    def _send_json(self, status: int, value: Any) -> None:
        body = json_bytes(value)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_download(self, value: dict[str, Any]) -> None:
        body = bytes(value.get("content") or b"")
        filename = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value.get("filename") or "portafolio.zip"))
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Exported-Sets", str(safe_int(value.get("exported"), 0, minimum=0)))
        self.send_header("X-Exported-Files", str(safe_int(value.get("exported"), 0, minimum=0)))
        self.send_header("X-Missing-Sets", str(len(value.get("missing") or [])))
        self.end_headers()
        self.wfile.write(body)

    def _send_inline_content(self, value: dict[str, Any]) -> None:
        body = bytes(value.get("content") or b"")
        filename = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value.get("filename") or "reporte.html"))
        self.send_response(200)
        self.send_header("Content-Type", str(value.get("content_type") or "application/octet-stream"))
        self.send_header("Content-Disposition", f'inline; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path) -> None:
        if not path.is_file() or STATIC_DIR not in path.resolve().parents:
            self.send_error(404)
            return
        body = path.read_bytes()
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", content_type + ("; charset=utf-8" if content_type.startswith("text/") else ""))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_artifact(
        self, status: int, body: bytes, content_type: str, *, disposition: str = "",
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type or "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if disposition:
            self.send_header("Content-Disposition", disposition)
        if (content_type or "").casefold().startswith("text/html"):
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'",
            )
        self.end_headers()
        self.wfile.write(body)

    def _body(self, maximum: int = 1_000_000) -> dict[str, Any]:
        length = safe_int(self.headers.get("Content-Length"), 0, minimum=0, maximum=maximum)
        value = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        if not isinstance(value, dict):
            raise ValueError("El cuerpo debe ser un objeto JSON")
        return value

    def _node(self, node_id: str) -> dict[str, Any]:
        for node in self.server.nodes:
            if str(node.get("id")) == node_id:
                return node
        raise KeyError(f"Nodo desconocido: {node_id}")

    def _all_status(self) -> Any:
        return manager_pulse.all_status(self)

    def _pulse(self) -> Any:
        return manager_pulse.pulse(self)

    def _get_manager_routes(self, parsed: Any, parts: list[str]) -> bool:
        """Estado del manager entero: reinicio, nodos y pulso."""
        if parsed.path == "/api/manager/restart":
            query = urllib.parse.parse_qs(parsed.query)
            lines = safe_int(query.get("lines", [120])[0], 120, minimum=1, maximum=1000)
            self._send_json(200, self.server.manager_restart.status(log_lines=lines))
            return True
        if parsed.path == "/api/nodes":
            self._send_json(200, {"nodes": self._all_status(), "observed_at": utc_now()})
            return True
        if parsed.path == "/api/pulse":
            self._send_json(200, self._pulse())
            return True
        return False

    def _get_node_proxy_routes(self, parsed: Any, parts: list[str]) -> bool:
        """Lo que se le pregunta al nodo tal cual: lotes, logs, runs y universo."""
        if len(parts)==5 and parts[:2]==["api","nodes"] and parts[3]=="guided-batches":
            try:
                batch_id = parts[4]
                if not re.fullmatch("[a-f0-9]{64}", batch_id):
                    raise ValueError("Identificador de lote inválido")
                status, value = manager_http.node_request(self._node(urllib.parse.unquote(parts[2])), "GET", "/api/v1/guided-batches/"+batch_id, timeout=30)
                self._send_json(status, value)
            except (KeyError, ValueError, OSError, urllib.error.URLError, TimeoutError) as exc:
                self._send_json(400, {"error": str(exc)})
            return True
        if parsed.path.startswith("/api/nodes/") and parsed.path.endswith("/logs"):
            parts = parsed.path.strip("/").split("/")
            try:
                node = self._node(urllib.parse.unquote(parts[2]))
                query = urllib.parse.parse_qs(parsed.query)
                lines = safe_int(query.get("lines", [200])[0], 200, minimum=1, maximum=2000)
                status, value = manager_http.node_request(node, "GET", f"/api/v1/logs?lines={lines}")
                self._send_json(status, value)
            except (KeyError, ValueError, urllib.error.URLError, TimeoutError) as exc:
                self._send_json(502, {"error": str(exc)})
            return True
        if len(parts) == 4 and parts[:2] == ["api", "nodes"] and parts[3] == "runs":
            try:
                node = self._node(urllib.parse.unquote(parts[2]))
                query = urllib.parse.parse_qs(parsed.query)
                limit = safe_int(query.get("limit", [100])[0], 100, minimum=1, maximum=100)
                offset = safe_int(query.get("offset", [0])[0], 0, minimum=0)
                status, value = manager_http.node_request(
                    node, "GET", f"/api/v1/runs?limit={limit}&offset={offset}", timeout=120
                )
                self._send_json(status, value)
            except (KeyError, ValueError, urllib.error.URLError, TimeoutError) as exc:
                self._send_json(502, {"error": str(exc)})
            return True
        if len(parts) == 4 and parts[:2] == ["api", "nodes"] and parts[3] == "universe":
            try:
                node = self._node(urllib.parse.unquote(parts[2]))
                status, value = manager_http.node_request(node, "GET", "/api/v1/universe")
                self._send_json(status, value)
            except (KeyError, ValueError, urllib.error.URLError, TimeoutError) as exc:
                self._send_json(502, {"error": str(exc)})
            return True
        return False

    def _get_portfolio_routes(self, parsed: Any, parts: list[str]) -> bool:
        return manager_portfolio_routes.handle_get(self, parsed, parts)

    def _get_live_audit_routes(self, parsed: Any, parts: list[str]) -> bool:
        return (
            manager_push_routes.handle_get(self, parsed, parts)
            or manager_schedule_routes.handle_get(self, parsed, parts)
            or manager_summary_routes.handle_get(self, parsed, parts)
            or manager_wallet_optimize_routes.handle_get(self, parsed, parts)
            or manager_account_routes.handle_get(self, parsed, parts)
            or manager_live_audit_routes.handle_get(self, parsed, parts)
        )

    def _post_live_audit_routes(self, parsed: Any, parts: list[str]) -> bool:
        return (
            manager_push_routes.handle_post(self, parsed, parts)
            or manager_schedule_routes.handle_post(self, parsed, parts)
            or manager_summary_routes.handle_post(self, parsed, parts)
            or manager_wallet_optimize_routes.handle_post(self, parsed, parts)
            or manager_account_routes.handle_post(self, parsed, parts)
            or manager_live_audit_routes.handle_post(self, parsed, parts)
        )

    def _send_authority(self) -> bool:
        """La CA local, para instalarla desde el dispositivo que la necesita.

        Sin esto hay que llegar al disco del manager, y desde un movil o desde
        otro PC eso no es una instruccion, es un problema. Se publica solo el
        certificado -nunca la clave-, y el nombre es fijo.
        """
        path = manager_tls.authority(getattr(self.server, "tls_certificate", None))
        if path is None:
            return False
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/x-x509-ca-cert")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Disposition", 'attachment; filename="ca.crt"')
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
        return True

    def _get_static_routes(self, parsed: Any, parts: list[str]) -> bool:
        if parsed.path == "/ca.crt" and self._send_authority():
            return True
        # La portada es la de cuentas reales desde que existe: es la primera
        # pregunta («como va la cuenta hoy»), y la comparacion con el tester
        # vive un clic mas alla, en «Portafolios activos».
        if parsed.path in {"/", "/index.html"}:
            self._send_file(static_path("accounts.html"))
            return True
        if parsed.path == "/live_portfolios.html":
            self._send_file(static_path("dashboard.html"))
            return True
        if parsed.path == "/generation.html":
            self._send_file(static_path("index.html"))
            return True
        relative = parsed.path.lstrip("/")
        if relative in STATIC_FILES:
            self._send_file(static_path(relative))
            return True
        return False

    def do_GET(self) -> None:
        self._dispatch(self._route_get)

    def _route_get(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        parts = parsed.path.strip("/").split("/")
        # La sesión, antes que ninguna ruta: una nueva nace cerrada.
        if manager_login_routes.guard(self, parsed):
            return
        # Comparador de correlación: GET de solo lectura, aislado de las rutas
        # operativas y capaz de usar los mounts especiales de dev.
        if correlation_routes.handle_get(self, parsed):
            return
        # Resumen de excluidas compartidas: pantalla y lectura, en su módulo.
        if shared_exclusion_routes.handle_get(self, parsed):
            return
        # Probador: estrategias apartadas antes de pasarlas a real.
        if tester_routes.handle_get(self, parsed):
            return
        # Laboratorio «Experimenta»: pantalla y endpoints propios, en su módulo.
        if experiment_routes.handle_get(self, parsed):
            return
        if seed_experiment_routes.handle_get(self, parsed):
            return
        if prop_experiment_routes.handle_get(self, parsed):
            return
        for route in (
            self._get_node_proxy_routes,
            self._get_manager_routes,
            self._get_live_audit_routes,
            self._get_portfolio_routes,
            self._get_static_routes,
        ):
            if route(parsed, parts):
                return
        self.send_error(404)

    def _post_manager_routes(self, parsed: Any, parts: list[str]) -> bool:
        """Lotes guiados, reinicio, cola y preferencias."""
        if len(parts)==4 and parts[:2]==["api","nodes"] and parts[3]=="guided-batches":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= guided_batches.MAX_BODY:
                    raise ValueError("Lote demasiado grande o vacío")
                package = json.loads(self.rfile.read(length).decode("utf-8"))
                status, value = submit_guided_to_node(self._node(urllib.parse.unquote(parts[2])), package)
                self._send_json(status, value)
            except (KeyError, ValueError, OSError, urllib.error.URLError, TimeoutError) as exc:
                self._send_json(400, {"error": str(exc)})
            return True
        if parsed.path == "/api/manager/restart":
            try:
                self._send_json(202, self.server.manager_restart.start())
            except RestartAlreadyRunning as exc:
                self._send_json(409, {"error": str(exc)})
            except (ValueError, OSError, RuntimeError) as exc:
                self._send_json(503, {"error": str(exc)})
            return True
        if len(parts) == 5 and parts[:2] == ["api", "nodes"] and parts[3:] == ["queue", "cancel"]:
            try:
                node = self._node(urllib.parse.unquote(parts[2]))
                status, value = manager_http.node_request(node, "POST", "/api/v1/jobs/queue/cancel", self._body())
                self._send_json(status, value)
            except (KeyError, ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
            except (urllib.error.URLError, TimeoutError) as exc:
                self._send_json(502, {"error": str(exc)})
            return True
        if len(parts) == 4 and parts[:2] == ["api", "nodes"] and parts[3] == "preferences":
            try:
                node_id = urllib.parse.unquote(parts[2])
                self._node(node_id)
                saved = self.server.update_preferences(node_id, self._body())
                self._send_json(200, {"preferences": saved})
            except (KeyError, ValueError, OSError, sqlite3.Error, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
            return True
        return False

    def _submit_repair_async(self, node: dict[str, Any], body: Any) -> None:
        """La reparacion se acepta y se envia en segundo plano: el nodo tarda."""
        worker = threading.Thread(
            target=submit_repair_request,
            args=(node, body),
            daemon=True,
            name=f"repair-submit-{node.get('id')}",
        )
        worker.start()
        self._send_json(202, {
            "job_type": "repair",
            "status": "submitting",
            "queued": False,
            "request": body,
        })

    def _post_node_action(self, parts: list[str]) -> None:
        """Las acciones que el manager reenvia al nodo con su propio tiempo."""
        try:
            node_id = urllib.parse.unquote(parts[2])
            node = self._node(node_id)
            target = NODE_ACTION_TARGETS[parts[3]]
            body = self._body()
            if parts[3] == "repair":
                self._submit_repair_async(node, body)
                return
            if parts[3].startswith("universe-"):
                project = node.get("portfolio_project_dir")
                if dev_branch.is_active() and not project:
                    raise ValueError("Falta portfolio_project_dir para verificar el destino en dev")
                if project:
                    dev_branch.assert_writable(project, "sincronización de símbolos")
                # MT5 initialization can exceed the normal status timeout. Never
                # retry a mutation: the node may already have applied it.
                status, value = manager_http.node_request(node, "POST", target, body, timeout=120)
            elif parts[3] in NODE_CONTROL_ACTIONS:
                status, value = manager_http.node_request(
                    node, "POST", target, body, timeout=NODE_CONTROL_TIMEOUT,
                )
            else:
                status, value = manager_http.node_request(node, "POST", target, body)
            if parts[3] == "start" and status < 400:
                self.server.remember_launch_request(node_id, body)
            self._send_json(status, value)
        except (KeyError, ValueError, json.JSONDecodeError) as exc:
            self._send_json(400, {"error": str(exc)})
        except (urllib.error.URLError, TimeoutError) as exc:
            self._send_json(502, {"error": str(exc)})

    def do_POST(self) -> None:
        self._dispatch(self._route_post)

    def _route_post(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        parts = parsed.path.strip("/").split("/")
        if manager_login_routes.guard(self, parsed):
            return
        if experiment_routes.handle_post(self, parsed):
            return
        if seed_experiment_routes.handle_post(self, parsed):
            return
        if prop_experiment_routes.handle_post(self, parsed):
            return
        if tester_routes.handle_post(self, parsed):
            return
        for route in (self._post_manager_routes, self._post_live_audit_routes):
            if route(parsed, parts):
                return
        if len(parts) == 5 and parts[:2] == ["api", "nodes"] and parts[3] == "portfolio-manager":
            manager_portfolio_routes.handle_post(self, parts)
            return
        if len(parts) != 4 or parts[:2] != ["api", "nodes"] or parts[3] not in NODE_ACTION_TARGETS:
            self._send_json(404, {"error": "Ruta no encontrada"})
            return
        self._post_node_action(parts)
