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

## 3. Sólo se guarda la ejecución publicada

Pedido por el usuario: quedarse con la ejecución buena, borrar la mala y,
después, «si no se usan, bórralas». Al cerrar cada intento,
`_prune_unused_runs` (en `live_audit_outcome.py` de cada agente) deja entera
sólo la carpeta de `last_payload`, que es la que analiza el manager. De las
demás conserva únicamente `reports/manual_*.htm`, porque
`live_audit_manual_inherit._legacy_reports` los busca ahí para reaplicar
reportes subidos antes de que el manager guardase su propia copia. El motivo de
un fallo sigue en `error` y `log_lines`.

Lo que **no** depende de estas carpetas, comprobado tras el barrido: Demo contra
real · todo el histórico y Contra el histórico leen el archivo del manager
(`runtime/runtime/live_audit_history/`, una copia del análisis por ejecución) y
la memoria del agente, y salieron idénticas.

Ese día se barrieron a mano 266 carpetas (830 MB): AXI 103, RoboForex 88, IC 52
y Vantage 23. En AXI quedaron 4 carpetas viejas vacías salvo sus 12 reportes
manuales.

## Lo que no se cambió

Un set que falla en el tester sigue haciendo fallar la auditoría entera, y con
el punto 3 los reportes de los sets que sí terminaron se borran con el intento. Publicar una ejecución parcial cambiaría el veredicto: las reales del
set sin tester saldrían como sobrantes. Además hay que decidir cómo se presenta,
y eso le toca al usuario.
