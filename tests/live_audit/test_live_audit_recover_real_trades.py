"""Rellenar o releer con el informe nativo las reales de una ejecución guardada.

El uso #170 del 18→24/10 quedó guardado con `real_trades` vacío porque
`history_deals_get` devolvió una caché vacía, y su propio HTML traía 50
posiciones cerradas. El veredicto lo calcula el manager al leer, así que esas
ejecuciones se pueden arreglar sin relanzar la auditoría.
"""
from __future__ import annotations

import hashlib
import unittest
import unittest.mock

from mt5_manager.live_audit import live_audit_executions
from mt5_manager.manager import manager_http

CLOSED = (
    '<tr align="right"><td>2026.10.19 15:34:30</td><td>772438775</td><td>XOM</td>'
    '<td>buy</td><td class="hidden" colspan="8"></td><td>0.01</td><td>176.51</td>'
    "<td>177.11</td><td>187.00</td><td>2026.10.19 16:31:18</td><td>177.04</td>"
    '<td>-0.06</td><td>-0.08</td><td colspan="2">0.47</td></tr>'
)

REPORT = (
    "<html><head><title>77049426: Informe del historial de trading</title></head><body>"
    '<table><tr align="center"><th colspan="14"><b>Posiciones</b></th></tr>'
    '<tr align="center" bgcolor="#E5F0FC"><td><b>Fecha/Hora</b></td>'
    "<td><b>Posición</b></td><td><b>Símbolo</b></td><td><b>Tipo</b></td>"
    "<td><b>Volumen</b></td><td><b>Precio</b></td><td><b>S / L</b></td>"
    "<td><b>T / P</b></td><td><b>Fecha/Hora</b></td><td><b>Precio</b></td>"
    "<td><b>Comisión</b></td><td><b>Swap</b></td>"
    '<td colspan="2"><b>Beneficio</b></td></tr>' + CLOSED + "</table></body></html>"
)

DEALS = (
    '<tr align="center"><th colspan="14"><b>Transacciones</b></th></tr>'
    '<tr align="center" bgcolor="#E5F0FC">'
    "<td><b>Fecha/Hora</b></td><td><b>Transacción</b></td><td><b>Símbolo</b></td>"
    "<td><b>Tipo</b></td><td><b>Dirección</b></td><td><b>Volumen</b></td>"
    "<td><b>Precio</b></td><td><b>Orden</b></td><td><b>Comisión</b></td>"
    "<td><b>Tasa</b></td><td><b>Swap</b></td><td><b>Beneficio</b></td>"
    "<td><b>Balance</b></td><td><b>Comentario</b></td></tr>"
    '<tr align="right"><td>2026.10.19 15:34:30</td><td>583811744</td><td>XOM</td>'
    "<td>buy</td><td>in</td><td>0.01</td><td>176.51</td><td>772438775</td><td>0.00</td>"
    "<td>0.00</td><td>0.00</td><td>0.00</td><td>2 319.81</td><td>xom_001</td></tr>"
)

CONTENT = REPORT.encode("utf-16")
COMMENTED = REPORT.replace("</table>", DEALS + "</table>").encode("utf-16")
NODE = {"id": "roboforex", "url": "http://node", "token": "t"}


def _state(real_trades=(), content: bytes = CONTENT) -> dict:
    return {
        "last_payload": {
            "audit_id": "20261025_003002_773621",
            "audit_key": "audit-170-mvdscovr-2",
            "period_start": "2026-10-18T00:00:00+00:00",
            "period_end": "2026-10-24T23:59:59.999999+00:00",
            "real_trades": list(real_trades),
            "real_account_report": {
                "filename": "real_account_mt5_report.html",
                "native_terminal_report": True,
                "sha256": hashlib.sha256(content).hexdigest(),
            },
        },
    }


def _from_report(content: bytes, comment: str) -> dict:
    """Una ejecución cuyas reales ya salieron del informe, con el comentario que leyó el nodo."""
    state = _state([{
        "strategy": comment, "symbol": "XOM", "position_id": 772438775, "comment": comment,
    }], content=content)
    state["last_payload"]["real_history_detail"] = {"real_trades_source": "native_terminal_report"}
    return state


class RecoverRealTradesTests(unittest.TestCase):
    def setUp(self) -> None:
        live_audit_executions._NATIVE_CACHE.clear()

    def _recover(self, state: dict, body: bytes = CONTENT, status: int = 200):
        with unittest.mock.patch.object(
            manager_http, "node_artifact_request", return_value=(status, body, "text/html"),
        ) as artifact:
            return live_audit_executions.recover_real_trades(NODE, state), artifact

    def test_an_execution_without_reals_is_rebuilt_from_its_own_report(self) -> None:
        state = _state()
        recovered, _artifact = self._recover(state)

        self.assertEqual(recovered, 1)
        payload = state["last_payload"]
        trade = payload["real_trades"][0]
        self.assertEqual(trade["position_id"], 772438775)
        self.assertEqual(trade["symbol"], "XOM")
        self.assertEqual(trade["sl"], 177.11)
        # La materia prima viaja en JSON: las horas salen en ISO, como las
        # publica el nodo, y `_revive` las devuelve a datetime al analizar.
        self.assertEqual(trade["open_time"], "2026-10-19T15:34:30+00:00")
        self.assertEqual(trade["close_time"], "2026-10-19T16:31:18+00:00")
        detail = payload["real_history_detail"]
        self.assertEqual(detail["real_trades_source"], "native_terminal_report")
        self.assertEqual(detail["native_closed_positions"], 1)
        # `analyse` lee las posiciones vivas de esta clave del payload, no de
        # `real_history_detail` ni de `real_positions_open_at_period_end`.
        self.assertIn("open_positions_at_period_end", payload)

    def test_an_execution_that_already_has_reals_is_never_touched(self) -> None:
        state = _state([{"position_id": 1, "symbol": "EURUSD"}])
        recovered, artifact = self._recover(state)

        self.assertEqual(recovered, 0)
        self.assertEqual(state["last_payload"]["real_trades"], [{"position_id": 1, "symbol": "EURUSD"}])
        artifact.assert_not_called()

    def test_reals_read_from_the_report_are_read_again_with_the_current_reader(self) -> None:
        """`audit-105` de AXI: el lector viejo casaba el comentario por segundo.

        La ejecución guardada llevaba el comentario de otra posición; corregir
        el lector tiene que bastar para corregirla, sin repetir la auditoría.
        """
        state = _from_report(COMMENTED, "el_de_otra")
        recovered, artifact = self._recover(state, body=COMMENTED)

        self.assertEqual(recovered, 1)
        trade = state["last_payload"]["real_trades"][0]
        self.assertEqual((trade["comment"], trade["strategy"]), ("xom_001", "xom_001"))
        artifact.assert_called_once()

        # La segunda lectura del mismo informe no vuelve a bajarlo del agente.
        again = _from_report(COMMENTED, "el_de_otra")
        self._recover(again, body=COMMENTED)[1].assert_not_called()
        self.assertEqual(again["last_payload"]["real_trades"][0]["comment"], "xom_001")

    def test_reals_from_the_report_survive_an_agent_that_does_not_answer(self) -> None:
        state = _from_report(COMMENTED, "el_que_publico")
        with unittest.mock.patch.object(
            manager_http, "node_artifact_request", side_effect=TimeoutError("apagado"),
        ):
            recovered = live_audit_executions.recover_real_trades(NODE, state)

        self.assertEqual(recovered, 0)
        self.assertEqual(state["last_payload"]["real_trades"][0]["comment"], "el_que_publico")

    def test_a_report_from_another_execution_is_refused_by_its_sha(self) -> None:
        state = _state()
        recovered, _artifact = self._recover(state, body=b"otro informe distinto")

        self.assertEqual(recovered, 0)
        self.assertEqual(state["last_payload"]["real_trades"], [])
        self.assertIn(
            "no coincide con la ejecución guardada",
            state["last_payload"]["real_history_detail"]["native_history_error"],
        )

    def test_an_agent_that_does_not_answer_still_lets_the_execution_be_read(self) -> None:
        state = _state()
        with unittest.mock.patch.object(
            manager_http, "node_artifact_request", side_effect=TimeoutError("apagado"),
        ):
            recovered = live_audit_executions.recover_real_trades(NODE, state)

        self.assertEqual(recovered, 0)
        self.assertIn(
            "apagado", state["last_payload"]["real_history_detail"]["native_history_error"],
        )

    def test_an_account_that_did_not_trade_keeps_its_empty_execution(self) -> None:
        empty = REPORT.replace(CLOSED, "").encode("utf-16")
        state = _state(content=empty)
        recovered, _artifact = self._recover(state, body=empty)

        self.assertEqual(recovered, 0)
        self.assertEqual(state["last_payload"]["real_trades"], [])
        self.assertNotIn("real_history_detail", state["last_payload"])


if __name__ == "__main__":
    unittest.main()
