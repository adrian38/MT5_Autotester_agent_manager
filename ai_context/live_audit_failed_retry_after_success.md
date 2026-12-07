# Un intento fallido después de una ejecución buena (2026-12-07)

`audit-105` de AXI tenía guardada una ejecución buena, `20261207_043224_161495`
(01/10→06/12, completada a las 04:08 UTC), que cumplía la cita semanal del
05/12. Después llegaron cuatro intentos fallidos:

| Hora UTC | Periodo | Fallo |
| --- | --- | --- |
| 14:51 | 01/10→06/12 | El set `audit_003` de XAUUSD H1 se bloqueó en Model=4 dos veces; los otros 12 terminaron |
| 15:35, 16:01, 16:27 | 06/12→07/12 | «0 barras / 0 ticks» en 11 de 13 sets |

El primero es MT5 (ver `model4_watchdog_mata_su_propia_sincronizacion.md`).
Los otros tres no debieron existir, y los dos fallos que siguen eran nuestros.

## 1. El cron reabría una cita ya cumplida

`live_audit_watch._completion` devolvía `None` en cuanto el **último intento**
estaba `failed`, aunque el payload publicado fuese de una ejecución buena
posterior a la cita. Con eso `pending_window` daba la cita por pendiente, y como
el vigilante ya tenía `outcome: failed` para esa ventana, `due_decision`
contestó `retry` tres veces, con el periodo encadenado desde el final de la
ejecución buena hasta hoy: 06/12→07/12. El tester recibe `ToDate=2026.12.07`,
o sea el domingo 06/12 solo, y sin mercado escribe 0 barras: sólo BTC y ETH
tenían algo.

Ahora es `live_audit_schedule.last_completion`: manda el `completed_at` del
payload (el nodo sólo publica payload al completar y un fallo no lo toca) y
sólo sin él se mira el estado del último intento.

## 2. El nodo escondía los ficheros de la ejecución que el manager analiza

`artifact_path` del nodo sólo servía la ejecución de `audit_id`, que un intento
fallido mueve. `last_payload` se queda en la buena, que es la que el manager
analiza, y al pedirle su HTML nativo el nodo contestaba 404. Sin ese HTML el
manager no puede releer las reales (ver
`live_audit_native_report_comments.md`) ni calcular el autolote, y el análisis
se queda con lo que el agente leyó en su día.

Ahora son visibles las dos: la de `audit_id` y la de `last_payload.audit_id`.
Cualquier otra sigue cerrada. Cambio en `manager_node_runtime/live_audit_state.py`
de los cuatro agentes (idéntico en los cuatro) y en el señuelo
`live_audit_engine.py`; **cada agente necesita reinicio**.

## 3. Un intento fallido borra su carpeta

Pedido por el usuario: quedarse con los ficheros de la ejecución buena y borrar
los de la mala. Al cerrar un intento que no termina en `completed`,
`_discard_unpublished_run` (en `live_audit_outcome.py` de cada agente) borra
`audit_<uso>/<intento>/`, salvo que sea la ejecución de `last_payload`. El
motivo del fallo sigue en `error` y `log_lines` del estado. Las cuatro carpetas
fallidas de `audit-105` de hoy se borraron a mano. Las de semanas anteriores,
buenas viejas y fallidas, siguen ahí: barrerlas es otra decisión.

## Lo que no se cambió

Un set que falla en el tester sigue haciendo fallar la auditoría entera. Los
reportes de los otros doce se quedan en la carpeta de la ejecución, pero no hay
payload. Publicar una ejecución parcial cambiaría el veredicto: las reales del
set sin tester saldrían como sobrantes. Además hay que decidir cómo se presenta,
y eso le toca al usuario.
