"""La tanda del sondeo: una cuenta tras otra, y las que fallan, otra vez al final.

Vantage tiene una sola cuenta real, 34933859, y su sondeo falló seis veces
entre el 18 y el 30 de noviembre: cinco con `Invalid account` medio segundo
después de arrancar el terminal en frío —la misma cuenta entra a la primera
casi siempre, con la misma contraseña— y una «sin historial» cuando contestó
otro terminal. La relectura del patrimonio es semanal, así que cada fallo le
costaba una semana de datos: el 30 de noviembre llevaba ocho días atrasada.
Lo mismo le pasó esa noche a una cuenta de AXI y a dos de RoboForex, y en las
tres tandas la cuenta siguiente entró sin problema.

Por eso una cuenta que falla no se da por perdida en la primera vuelta: se
vuelve a leer **después de las demás**, con un login nuevo. Una sola vez: una
contraseña mala falla las dos veces y se anota igual que antes, con el error
de la segunda.
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any


class _SnapshotBatchMixin:
    """Recorre las cuentas de la petición; lo mezcla `_AccountSnapshotMixin`."""

    snapshot_retry_pause_seconds = 15.0

    def _read_all_accounts(self, request: dict[str, Any], snapshot_id: str) -> None:
        """Una cuenta tras otra. Un fallo se anota y no detiene la tanda."""
        period = (
            datetime.fromisoformat(str(self.account_snapshot["period_start"])),
            datetime.fromisoformat(str(self.account_snapshot["period_end"])),
        )
        accounts = request["accounts"]
        failed = [
            account for index, account in enumerate(accounts, start=1)
            if not self._read_snapshot_account(
                request, account, snapshot_id, period, f"{index} de {len(accounts)}",
            )
        ]
        if not failed:
            return
        self._honour_snapshot_stop()
        logins = ", ".join(str(account["login"]) for account in failed)
        self._snapshot_update(
            "extracting", f"Reintentando al final {len(failed)} cuenta(s) que fallaron.",
            f"Segundo intento para {logins}",
        )
        time.sleep(self.snapshot_retry_pause_seconds)
        for index, account in enumerate(failed, start=1):
            self._read_snapshot_account(
                request, account, snapshot_id, period,
                f"{index} de {len(failed)} (segundo intento)",
            )

    def _read_snapshot_account(
        self, request: dict[str, Any], account: dict[str, str], snapshot_id: str,
        period: tuple[datetime, datetime], position: str,
    ) -> bool:
        """Lee una cuenta y anota el resultado; dice si quedó leída."""
        self._honour_snapshot_stop()
        key = account["account_key"]
        self._snapshot_update(
            "extracting", f"Leyendo la cuenta {position}: {account['login']}.",
            f"Entrando en {account['login']} ({account['server']})",
        )
        self._snapshot_account_update(key, status="extracting")
        try:
            result = self._read_account(request, account, snapshot_id, *period)
        except Exception as exc:
            self._snapshot_account_update(key, status="failed", error=str(exc))
            self._snapshot_update(
                "extracting", f"La cuenta {account['login']} no se pudo leer: {exc}",
                f"{account['login']}: {exc}",
            )
            return False
        self._snapshot_account_update(key, **result)
        return True
