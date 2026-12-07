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

## 3. El intento fallido borra su carpeta; las buenas antiguas NO

Al cerrar un intento que no termina en `completed`, `_discard_unpublished_run`
(`live_audit_outcome.py` de cada agente) borra su carpeta, salvo que sea la de
`last_payload`. El motivo del fallo sigue en `error` y `log_lines`.

Se probó también limpiar las ejecuciones **buenas** antiguas y se revirtió el
mismo día: es un error. Las tablas «Demo contra real · todo el histórico» y
«Contra el histórico» (`strategy_history` → `accumulate`, `series`, la campana
de degradación) leen sólo `live_audit_archive`, que guarda **el veredicto** de
cada ejecución, no su materia prima. Las carpetas del agente (HTML nativo,
reportes del tester, sets) eran lo único con lo que recalcular esa serie con un
criterio corregido, como el comentario de Tesla.

**Daño hecho:** el 2026-12-07 se borraron a mano 266 carpetas (830 MB) de los
cuatro agentes (AXI 103, RoboForex 88, IC 52, Vantage 23), sin papelera. Las
tablas siguen saliendo iguales porque el veredicto archivado no cambia. Lo que
se perdió es el HTML y los reportes en bruto, **no las operaciones**: cada
veredicto archivado lleva todas las del tester y todas las reales (en la de las
04:32, 359 y 340 + 15). En `audit-105` no se pierde nada: la tabla elige en
cada solape la ejecución que más cubre (`live_audit_history._ordered`), y la
publicada `20261207_043224_161495` cubre 01/10→06/12 con su carpeta intacta.

## 4. Cómo se rehacen las tablas sin el agente

Desde `7199b65` el archivo del manager guarda, una vez por ejecución, su
materia prima junto al veredicto: el payload del agente y el HTML nativo, en
`live_audit_history/<nodo>/raw/`. Si el HTML existe y el agente no lo entrega,
no se guarda nada y se reintenta en la vuelta siguiente.

Cada veredicto archivado lleva `criterion_version`
(`live_audit_analysis.CRITERION_VERSION`). **Al corregir la lógica del
análisis, se sube ese número**: el vigilante, en su vuelta, rehace desde el
archivo cada ejecución de otra versión que tenga materia prima
(`live_audit_executions.rebuild_stale_executions`), sin preguntar al agente, y
con ella las dos tablas. Las archivadas antes de `7199b65` no tienen materia
prima y se quedan con el veredicto de su día.

Y tras un intento fallido el uso se archiva como la ejecución que sigue
publicando (`_published_view`): antes la de las 04:32 de `audit-105` no podía
sustituir su veredicto viejo de Tesla porque el uso estaba `failed`.

## Lo que no se cambió

Un set que falla en el tester sigue haciendo fallar la auditoría entera, y con
el punto 3 los reportes de los sets que sí terminaron se borran con el intento.
Publicar una ejecución parcial cambiaría el veredicto: las reales del
set sin tester saldrían como sobrantes. Además hay que decidir cómo se presenta,
y eso le toca al usuario.
