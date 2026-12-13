"""La puerta del manager: que se sirve sin sesion, y la pantalla de acceso.

`guard` corre antes que cualquier ruta, asi que **una ruta nueva nace cerrada**:
lo que se puede ver sin sesion es la lista `PUBLIC`, no al reves.

La pantalla vive aqui y no en `static/` a proposito. Alli cada `.html` es una
pantalla del manager y media docena de guardas le exigen la navegacion comun,
la campana y el reinicio, que es justo lo que no puede llevar la de acceso.
"""
from __future__ import annotations

import html
import urllib.parse
from http import HTTPStatus
from typing import Any

from ..common import safe_int
from .manager_auth import SESSION_SECONDS, TooManyAttempts

LOGIN_PATH = "/login"
COOKIE = "mt5_manager_session"
LOGIN_HEADER = "X-Manager-Login"
"""Distingue este 401 del que pueda reenviar un agente. `main_nav.js` lo mira."""

PUBLIC = frozenset({
    # El navegador pide el manifiesto sin cookies, y el `sw.js` y los iconos
    # los pide por su cuenta. Ninguno dice nada de las cuentas.
    "/manifest.webmanifest", "/sw.js",
    "/icon-192.png", "/icon-512.png", "/icon-180.png",
    # La parte publica de la CA local: hace falta antes de poder entrar.
    "/ca.crt",
})

MAX_FORM = 8_192
MAX_DRAIN = 65_536

SET_PASSWORD = (
    "docker exec -it mt5-autotester-manager python -m mt5_manager.manager.manager_auth"
)

_PAGE = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#091019">
<title>Acceso · MT5 Manager</title>
<link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" href="/icon-192.png">
<link rel="apple-touch-icon" href="/icon-180.png">
<style>
:root{{color-scheme:dark;font-family:"Segoe UI",system-ui,sans-serif}}
*{{box-sizing:border-box}}
body{{margin:0;min-height:100vh;display:grid;place-items:center;padding:20px;background:#091019;color:#edf5f7}}
main{{width:100%;max-width:380px;padding:28px;background:#111b27;border:1px solid #27394b;border-radius:14px}}
h1{{margin:0 0 6px;font-size:22px}}
p{{margin:0 0 18px;color:#91a4b5;line-height:1.5}}
label{{display:block;margin-bottom:6px;font-weight:600}}
input{{width:100%;padding:12px;font-size:16px;color:inherit;background:#172433;border:1px solid #27394b;border-radius:8px}}
button{{width:100%;margin-top:16px;padding:12px;font-size:16px;font-weight:700;color:#091019;background:#20c997;border:0;border-radius:8px;cursor:pointer}}
a{{color:#63e6be}}
code{{display:block;padding:12px;overflow-wrap:anywhere;color:#edf5f7;background:#172433;border-radius:8px}}
.error{{color:#ff6b6b}}
:focus-visible{{outline:2px solid #63e6be;outline-offset:2px}}
</style>
</head>
<body><main><h1>MT5 Manager</h1>{body}</main></body>
</html>
"""

_FORM = """<p>Escribe la contraseña del manager para entrar.</p>
{error}<form method="post" action="/login">
<input type="hidden" name="next" value="{next}">
<label for="password">Contraseña</label>
<input id="password" name="password" type="password" autocomplete="current-password" required autofocus>
<button type="submit">Entrar</button>
</form>"""

_SIGNED_IN = """<p>Ya has entrado en este dispositivo.</p>
<p><a href="/">Ir al manager</a></p>
<form method="post" action="/login">
<input type="hidden" name="action" value="logout">
<button type="submit">Cerrar sesión</button>
</form>"""

_NOT_CONFIGURED = """<p>Este manager está publicado y todavía no tiene contraseña,
así que no deja entrar a nadie. Ponla desde el equipo donde corre Docker:</p>
<code>{command}</code>"""


def safe_next(value: str) -> str:
    """Solo una ruta de este manager: ni otro dominio ni la propia entrada."""
    if not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/"
    if any(ord(character) < 33 or ord(character) > 126 for character in value):
        return "/"
    return "/" if urllib.parse.urlsplit(value).path == LOGIN_PATH else value


def _session_tokens(handler: Any) -> list[str]:
    """Todas las que lleguen con el nombre. A mano: `SimpleCookie` descarta la
    cabecera entera si otra aplicacion del dominio puso una que no entiende."""
    found = []
    for header in handler.headers.get_all("Cookie") or []:
        for item in header.split(";"):
            name, _, value = item.strip().partition("=")
            if name == COOKIE and value:
                found.append(value)
    return found


def _set_cookie(handler: Any, token: str, seconds: int) -> tuple[str, str]:
    secure = (
        getattr(handler.server, "scheme", "http") == "https"
        or str(handler.headers.get("X-Forwarded-Proto") or "").casefold() == "https"
    )
    # `Lax` y no `Strict`: con `Strict`, abrir el manager desde el enlace de
    # otra aplicacion pediria la contraseña teniendo la sesion abierta.
    return "Set-Cookie", (
        f"{COOKIE}={token}; Path=/; Max-Age={seconds}; HttpOnly; SameSite=Lax"
        + ("; Secure" if secure else "")
    )


def _answer(handler: Any, status: int, headers: list[tuple[str, str]], body: bytes = b"") -> None:
    handler.send_response(status)
    for name, value in headers:
        handler.send_header(name, value)
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def _page(handler: Any, status: int, body: str, headers: tuple[tuple[str, str], ...] = ()) -> None:
    _answer(handler, status, [
        ("Content-Type", "text/html; charset=utf-8"),
        ("X-Frame-Options", "DENY"),
        ("Referrer-Policy", "same-origin"),
        *headers,
    ], _PAGE.format(body=body).encode("utf-8"))


def _form(handler: Any, status: int, target: str, error: str = "") -> None:
    message = f'<p class="error" role="alert">{html.escape(error)}</p>\n' if error else ""
    _page(handler, status, _FORM.format(next=html.escape(target, quote=True), error=message))


def _not_configured(handler: Any, status: int) -> None:
    _page(handler, status, _NOT_CONFIGURED.format(command=html.escape(SET_PASSWORD)))


def _show(handler: Any, login: Any, parsed: Any, signed_in: bool) -> None:
    asked = urllib.parse.parse_qs(parsed.query).get("next", [""])[0]
    if signed_in and asked:
        _answer(handler, HTTPStatus.SEE_OTHER, [("Location", safe_next(asked))])
    elif signed_in:
        _page(handler, 200, _SIGNED_IN)
    elif not login.configured:
        # Un 200: es la pagina que mira el `HEALTHCHECK` de la imagen, y el
        # proceso esta sano aunque nadie haya puesto todavia la contraseña.
        _not_configured(handler, 200)
    else:
        _form(handler, 200, safe_next(asked))


def _foreign_origin(handler: Any) -> bool:
    origin = str(handler.headers.get("Origin") or "")
    return bool(origin) and urllib.parse.urlsplit(origin).netloc != handler.headers.get("Host")


def _submit(handler: Any, login: Any) -> None:
    length = safe_int(handler.headers.get("Content-Length"), 0, minimum=0)
    if length > MAX_FORM or _foreign_origin(handler):
        _form(handler, 400, "/", "No se pudo leer el formulario. Vuelve a intentarlo.")
        return
    raw = handler.rfile.read(length).decode("utf-8", "replace")
    fields = urllib.parse.parse_qs(raw, keep_blank_values=True)
    if fields.get("action", [""])[0] == "logout":
        _answer(handler, HTTPStatus.SEE_OTHER, [
            ("Location", LOGIN_PATH), _set_cookie(handler, "", 0),
        ])
        return
    if not login.configured:
        _not_configured(handler, 503)
        return
    target = safe_next(fields.get("next", ["/"])[0])
    try:
        token = login.open_session(fields.get("password", [""])[0])
    except TooManyAttempts:
        _form(handler, 429, target, "Demasiados intentos. Espera 15 minutos.")
        return
    if token is None:
        _form(handler, 401, target, "La contraseña no es correcta.")
        return
    _answer(handler, HTTPStatus.SEE_OTHER, [
        ("Location", target), _set_cookie(handler, token, SESSION_SECONDS),
    ])


def _refuse(handler: Any, parsed: Any) -> None:
    """Sin sesion: a la entrada si es una pantalla, y un 401 legible si no."""
    page = parsed.path == "/" or parsed.path.endswith(".html")
    if handler.command == "GET" and page:
        asked = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        location = LOGIN_PATH
        if asked != "/":
            location += "?next=" + urllib.parse.quote(safe_next(asked), safe="")
        _answer(handler, HTTPStatus.SEE_OTHER, [("Location", location)])
        return
    # Cerrar con el cuerpo sin leer corta la conexion antes de que llegue la
    # respuesta, y la pantalla sólo sabria decir «Failed to fetch».
    length = safe_int(handler.headers.get("Content-Length"), 0, minimum=0)
    if length:
        handler.rfile.read(min(length, MAX_DRAIN))
    _answer(handler, 401, [
        ("Content-Type", "application/json; charset=utf-8"), (LOGIN_HEADER, "required"),
    ], '{"error":"La sesión del manager no está abierta. Vuelve a entrar."}'.encode("utf-8"))


def guard(handler: Any, parsed: Any) -> bool:
    """`True` si la peticion ya esta contestada y ninguna ruta debe verla."""
    login = getattr(handler.server, "login", None)
    if login is None or not login.required:
        if parsed.path == LOGIN_PATH:
            _answer(handler, HTTPStatus.SEE_OTHER, [("Location", "/")])
            return True
        return False
    signed_in = any(login.valid_session(token) for token in _session_tokens(handler))
    if parsed.path == LOGIN_PATH:
        if handler.command == "POST":
            _submit(handler, login)
        else:
            _show(handler, login, parsed, signed_in)
        return True
    if signed_in or (handler.command == "GET" and parsed.path in PUBLIC):
        return False
    _refuse(handler, parsed)
    return True
