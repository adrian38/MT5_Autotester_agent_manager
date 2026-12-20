# Estrategias de una cartera manual que operan en una MT4 (2026-12-20)

El uso #177 de RoboForex (`AXI_select_mt4_ubs`, la «axi_select_1» del usuario)
es una cartera manual de ocho sets. El Gecko (`GA_01.set`, `manual:13`,
USDJPY H1) corre en una **MT4** de RoboForex con **su propio login**; las
otras siete estrategias, en la cuenta MT5 del uso (67187867). El auditor sólo
sabía sacar reales por la API de MT5. El usuario añadió `[MT4Terminal.1]` al
agente de RoboForex y pidió poder decirlo sólo en las carteras manuales; el
tester no cambia.

**La MT4 es de una estrategia, no del portafolio.** El primer diseño
(`source_terminal`, el uso entero leído de una MT4, commit `8d87fef`) se
retiró el mismo día sin desplegarse, a corrección del usuario. Lo que queda
de él: el lector del Statement y la exportación del agente. El campo viejo
se descarta al leer un perfil (`RETIRED_PROFILE_KEYS`).

## El contrato

- El perfil del uso lleva `mt4_strategies` (los `candidate_id` marcados),
  `mt4_login` y `mt4_server` (`live_audit_settings_mt4.py`). La contraseña es
  un tercer secreto del uso, `mt4_password`, cifrado con los otros dos; sólo
  es obligatoria si hay alguna estrategia marcada (`require_mt4_account`,
  `credentials_complete`). Viaja al nodo como el resto: `credentials()`
  devuelve todo `_PROFILE_SECRET_KEYS`, así que vale para el botón y el cron.
- La pantalla (`static/live_audit/live_audit_mt4.js`) sólo aparece en las
  carteras manuales: una columna «Reales desde · MT4» en la tabla de lotes y
  un bloque «Cuenta MT4» que se muestra y se vuelve obligatorio en cuanto hay
  una casilla marcada. El ojo de la contraseña usa `profile:<uso>:mt4`; la
  cuenta MT4 **no** entra en el catálogo de cuentas guardadas, que ofrece
  cuentas para los roles MT5.
- `run_payload` se niega a lanzar un uso con estrategias MT4 contra un agente
  que no anuncie `capabilities.live_audit_mt4_strategies`: uno sin portar
  ignora los campos y esas estrategias saldrían «SIN REAL». El cron no
  consulta capacidades.

## Cómo llegan al análisis

El agente publica lo de la MT4 **aparte**, en `last_payload.mt4_source`
(`strategies`, cierres, abiertas al final, `symbol_points`, login, informe
nativo). No dentro de `real_trades`: `recover_real_trades` reescribe esa lista
con el informe MT5 del uso cada vez que se analiza y lo de la MT4 se perdería.

`live_audit_mt4_trades.merge_mt4_trades` lo junta en `analysed_node_state`,
**después** de `recover_real_trades`: marca cada real de la MT4 con
`account_source="mt4"`, sustituye las que ya hubiera (juntar dos veces no
duplica), pone `request.mt4_strategies` y añade `real_history_detail.mt4_source`
con el resumen. `_may_pair` cierra el paso entre cuentas con
`mt4_pairing_allowed`: una estrategia marcada sólo empareja con reales de la
MT4, y las demás nunca con una real de la MT4. La lista que manda es la de la
ejecución, no la del perfil actual: sólo de ésas tiene el agente las reales.

`_trade_view` **no** lleva `account_source`: la guarda
`test_node_trade_view_parity` exige los mismos campos en los cinco checkouts.
La marca vive en la operación que se empareja, no en su vista.

Sin resolver: el ticket de MT4 y el `position_id` de MT5 son numeraciones
distintas y podrían coincidir; las parejas manuales y la atribución se
indexan por ese número.

## El lector

`portfolio_manager/mt4_account_history.py` lee el Statement nativo de MT4 y
devuelve `closed`, `open_at_end`, `points` y `currency`. Es **el mismo fichero**
en el manager y en el agente; lo vigila `tests/node/test_mt4_reader_parity.py`.
El manager hoy no lo usa en producción —las reales de la MT4 llegan ya leídas
por el agente— y se conserva como referencia de esa paridad.

Lo que obliga a un lector propio, medido sobre informes MT4 reales:

- El comentario del EA va en el `title` de la celda del ticket, con el motivo
  del cierre pegado (`adrian_p1[sl]`); se quita `[sl]`, `[tp]` y `[so: …]`.
- El símbolo sale en minúsculas; se sube sólo la raíz, no el sufijo.
- MT4 no da el `point`, pero escribe cada precio con los dígitos del símbolo.
- Pendientes canceladas y apuntes de caja comparten sección con otro ancho de
  fila; sólo cuentan `buy`/`sell`.

## Un periodo vacío en la MT4 (2026-12-20)

La primera auditoría real del uso #177 falló con «MT4 no abrió Guardar como
para el reporte HTML». El diálogo no tenía nada de raro: **con la tabla vacía,
MT4 ignora «Guardar como informe»**, sin diálogo y sin error. El uso tenía un
periodo fijo del 5 al 25 de octubre, en el que la cuenta MT4 no tenía nada
(1 fila, la del resumen); con la semana del 13 al 19 de diciembre (5 filas) el
informe salió en 7 s. Medido a mano sobre la MT4 61355124 (build 1492).

`mt4_native_history_report._require_operations` cuenta las filas
(`LVM_GETITEMCOUNT`) tras poner el periodo, espera hasta 5 s por si aún se
rellena y, si sólo queda la línea de resumen, lanza `EmptyMt4History`
(subclase de `NativeMt4HistoryReportError`, así que el sondeo de cuentas sigue
viéndolo como un fallo de exportación). La auditoría lo convierte en cero
reales de la MT4 con `native_report.empty_period`, no en una avería.

## Lo que hay que saber del agente

- La terminal es el primer `[MT4Terminal.N]` activo del broker, la misma del
  sondeo de cuentas, y `export_mt4_account_history` **cierra cualquier MT4
  abierta en esa ruta** antes de abrirla con la cuenta del uso. Si esa MT4 es
  la que tiene al Gecko operando en real, la auditoría lo para.
- El agente vuelve a comprobar que el portafolio es manual antes de tocar la
  MT4 (`live_audit_mt4_source.py`).
- AXI, IC y Vantage no lo tienen. Portarlo es `live_audit_mt4_source.py`, el
  lector, la entrada en `_extract_real_account`, `_mt4_fields` de
  `normalize_request` y la capacidad.
