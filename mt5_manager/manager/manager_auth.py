"""La contraseña del manager y la sesion que abre. Sin HTTP: eso es de
`manager_login_routes`.

Hasta el 2026-12-12 el manager no preguntaba quien era nadie. Con el proxy
publicado eso queria decir que cualquiera con la direccion veia las cuentas,
lanzaba trabajos y leia las contraseñas de los terminales, que el ojo de las
pantallas pide a una ruta GET.

Tres decisiones que no se ven en el codigo:

- **La contraseña no se guarda**, se guarda su `scrypt`. La pone el usuario con
  `python -m mt5_manager.manager.manager_auth`, sin pasar por `.env` ni por un
  argumento, que acaban en el historial de la consola.
- **La sesion es una cookie firmada, no una lista en memoria.** El manager se
  reinicia a menudo y una lista en memoria echaria a todos los dispositivos
  cada vez. El secreto que la firma se renueva al cambiar la contraseña: eso si
  los echa a todos, que es lo que se espera de cambiarla.
- **Publicado y sin contraseña, cerrado.** `MANAGER_DOMAIN` dice que hay un
  proxy delante. Un equipo que no publica nada y no ha puesto contraseña sigue
  abierto, como siempre.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..common import save_json

FILE_NAME = "manager_login.json"
SESSION_SECONDS = 90 * 24 * 3600
MIN_PASSWORD = 10
MAX_PASSWORD = 512

MAX_FAILURES = 20
FAILURE_WINDOW_SECONDS = 15 * 60
"""El limite es comun a todos, no por direccion: Docker Desktop entrega todas
las conexiones con la IP de su puerta de enlace, asi que contar por direccion
seria contar lo mismo. Las sesiones ya abiertas no pasan por aqui."""

RELOAD_SECONDS = 2.0
"""Cada cuanto se vuelve a mirar el fichero. En cada peticion no: preguntar por
un fichero del volumen montado cuesta milisegundos
(`ai_context/manager_bind_mount_stat_cost.md`)."""

_SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1}


class TooManyAttempts(Exception):
    """Demasiadas contraseñas malas en la ventana."""


def _digest(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, **_SCRYPT).hex()


def new_record(password: str) -> dict[str, str]:
    """Lo que se escribe en disco. Rechaza la que no llega al minimo."""
    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        raise ValueError(
            f"La contraseña tiene que tener entre {MIN_PASSWORD} y {MAX_PASSWORD} caracteres"
        )
    salt = secrets.token_bytes(16)
    return {
        "salt": salt.hex(),
        "hash": _digest(password, salt),
        "session_secret": secrets.token_hex(32),
    }


def _valid_record(value: Any) -> dict[str, str]:
    """El fichero, o `ValueError` si le falta algo: a medias no se usa."""
    if not isinstance(value, dict):
        raise ValueError("no es un objeto")
    record = {key: str(value.get(key) or "") for key in ("salt", "hash", "session_secret")}
    if not all(record.values()):
        raise ValueError("incompleto")
    bytes.fromhex(record["salt"])
    return record


class ManagerLogin:
    def __init__(
        self, path: Path | None, *, published: bool = False,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._path = path
        self._published = published
        self._clock = clock
        self._record: dict[str, str] | None = None
        self._broken = False
        self._read_at: float | None = None
        self._failures: list[float] = []
        # Uno solo: `scrypt` reserva 16 MB por intento, y en paralelo una
        # rafaga de contraseñas malas seria tambien una rafaga de memoria.
        self._lock = threading.Lock()

    def _current(self, *, fresh: bool = False) -> dict[str, str] | None:
        now = time.monotonic()
        if self._path is None:
            return None
        if not fresh and self._read_at is not None and now - self._read_at < RELOAD_SECONDS:
            return self._record
        try:
            self._record = _valid_record(json.loads(self._path.read_text(encoding="utf-8")))
            self._broken = False
        except FileNotFoundError:
            self._record, self._broken = None, False
        except (OSError, ValueError) as exc:
            # Ilegible no es «sin contraseña»: abrir por un fichero roto seria
            # la peor forma de fallar. Se queda con la ultima que leyo.
            if not self._broken:
                print(f"[manager] No se pudo leer {self._path}: {exc}", file=sys.stderr, flush=True)
            self._broken = True
        self._read_at = now
        return self._record

    @property
    def configured(self) -> bool:
        return self._current() is not None

    @property
    def required(self) -> bool:
        return self.configured or self._broken or self._published

    def _sign(self, record: dict[str, str], payload: str) -> str:
        key = record["session_secret"].encode("utf-8")
        return hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()

    def open_session(self, password: str) -> str | None:
        """La sesion si la contraseña es buena, `None` si no."""
        with self._lock:
            now = self._clock()
            self._failures = [at for at in self._failures if now - at < FAILURE_WINDOW_SECONDS]
            if len(self._failures) >= MAX_FAILURES:
                raise TooManyAttempts()
            record = self._current(fresh=True)
            if record is None:
                return None
            good = len(password) <= MAX_PASSWORD and hmac.compare_digest(
                _digest(password, bytes.fromhex(record["salt"])), record["hash"],
            )
            if not good:
                self._failures.append(now)
                return None
        payload = f"{int(now) + SESSION_SECONDS}.{secrets.token_hex(16)}"
        return f"{payload}.{self._sign(record, payload)}"

    def valid_session(self, token: str) -> bool:
        record = self._current()
        payload, _, signature = token.rpartition(".")
        if record is None or not payload:
            return False
        if not hmac.compare_digest(
            self._sign(record, payload).encode("utf-8"), signature.encode("utf-8"),
        ):
            return False
        # La firma ya es nuestra, asi que lo de dentro tiene nuestra forma.
        return int(payload.partition(".")[0]) > self._clock()


def from_config(config: dict[str, Any]) -> ManagerLogin:
    """Como el certificado: **sin `config_dir` no se busca en ningun sitio**, y
    un `ManagerServer` de una prueba no hereda la contraseña de quien la corre."""
    configured = str(config.get("login_file") or "").strip()
    directory = str(config.get("config_dir") or "").strip()
    if configured:
        path = Path(configured)
    elif directory:
        path = Path(directory) / "runtime" / FILE_NAME
    else:
        return ManagerLogin(None)
    published = bool(str(os.environ.get("MANAGER_DOMAIN") or "").strip())
    return ManagerLogin(path, published=published)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pone o cambia la contraseña del manager")
    # Relativa a proposito: en el contenedor se trabaja en `/app` y en el
    # equipo en la raiz del repositorio, y `runtime/` es el mismo en los dos.
    parser.add_argument("--file", default=str(Path("runtime") / FILE_NAME))
    args = parser.parse_args(argv)
    password = getpass.getpass("Contraseña nueva del manager: ")
    if password != getpass.getpass("Repítela: "):
        print("No coinciden. No se ha cambiado nada.", file=sys.stderr)
        return 1
    try:
        save_json(args.file, new_record(password))
    except ValueError as exc:
        print(f"{exc}. No se ha cambiado nada.", file=sys.stderr)
        return 1
    print("Contraseña guardada. Vale desde ya, y cierra las sesiones que hubiera abiertas.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
