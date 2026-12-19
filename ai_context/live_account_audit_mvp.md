# Auditor de cuenta real: MVP de configuración

## Marca informativa de operación real (2026-10-14)

Cada uso auditado guarda `live_trading`, desmarcado por defecto. La casilla
«Este uso está operando en real» distingue por cuenta y variante: dos usos del
mismo portafolio pueden tener estados distintos. El estado público expone
también `live_audit_ids` y `live_portfolio_ids` para que otras pantallas puedan
consultarlo sin reinterpretar perfiles. Es una marca del manager; se elimina
del payload de ejecución y no arranca, detiene ni reconfigura el EA del nodo.

La raíz del manager usa esa marca como inventario operativo: `/` lista una
tarjeta por uso real con Profit y DD de tester/real y sólo las estrategias con
veredicto `AVISO` o `NO REPRODUCE` de la última auditoría. La interfaz anterior
de nodos y generación sigue intacta en `/generation.html`, accesible desde el
botón superior «Generación». El resumen se deriva de la comparación por
operación ya analizada por el manager; una auditoría antigua sin ese detalle se
muestra sin datos, nunca como ceros ni como una reproducción correcta.

## Alcance entregado el 2026-08-20

La primera fase existe únicamente en el manager. Cada tarjeta de nodo ofrece
`Auditor real`, que abre `live_audit.html?node=<id>`. La página configura, en
este orden:

- uno o varios portafolios ya guardados (`scope=full_history`);
- por cada portafolio marcado, un perfil de auditoría independiente con su
  cuenta real de origen y una cuenta para Strategy Tester,
  periodo, tolerancias y contraseñas persistentes;
- la política fija `pause_resume`, reutilizando las rutas multterminal que ya
  posee el agente;
- periodo auditado y una cadencia global expresada únicamente en días;
- calidad histórica mínima de datos tick a tick, modo de ticks/retraso y
  tolerancias de tiempo, precio, volumen, PnL y DD.

El backend expone `GET/POST /api/nodes/<id>/live-audit-config` y persiste por
nodo en `runtime/live_audit_settings.json` mediante `LiveAuditSettingsStore`.
Las contraseñas no entran en ese documento: se cifran con Fernet en
`runtime/live_audit_credentials.json`; la clave está en
`runtime/live_audit_credentials.key` con permisos restringidos, o puede
inyectarse mediante `MT5_MANAGER_LIVE_AUDIT_KEY`. El GET solo devuelve los
booleanos `source_password_saved` y `tester_password_saved` dentro de
`credential_state[portfolio_id]`; un password vacío en POST conserva el secreto
anterior de ese portafolio. Los tres ficheros son estado propio del manager: no
escriben en ningún proyecto de agente.

Un secreto vuelve al navegador por una sola puerta y de uno en uno:
`GET /api/nodes/<id>/live-audit-password/<referencia>`, que es lo que pide el
ojo de cada campo cuando el usuario quiere ver una contraseña ya guardada. La
referencia es un id del catálogo de cuentas (`profile:<uso>:source|tester` o
`restore:terminal`), así que la pantalla pide con lo que ya tiene pintado, y lo
que no esté guardado es un 404. Lo que llega así se marca como prestado en el
campo: al tapar el ojo desaparece, y el POST no lo manda, que un campo vacío
sigue significando «conserva la guardada». El cifrado protege el disco, no a
quien tiene la pantalla delante: quien abre el manager ya puede lanzar la
auditoría con esa cuenta. Con `host` distinto de `127.0.0.1` el manager no pide
credenciales a nadie, así que esa puerta queda abierta a toda la red.

El contrato público es por nodo y por portafolio:

- `selected_portfolio_ids`: portafolios cuyas pruebas están seleccionadas;
- `profiles[portfolio_id]`: cuentas, periodo y tolerancias propias;
- `credential_state[portfolio_id]`: solo indicadores, nunca secretos;
- `configured_portfolio_ids`: perfiles seleccionados que están completos.

Desmarcar un portafolio no borra su perfil, su marca `live_trading` ni sus
credenciales; permite volver a marcarlo sin introducir todo de nuevo. La marca
real es independiente de qué tarjetas estén abiertas en el formulario:
`live_audit_ids` sigue exponiendo el uso y el cron puede ejecutarlo si su perfil
y sus credenciales guardadas están completos. La migración del primer MVP convierte la
configuración compartida en un perfil por cada ID que estuviera seleccionado.

## Límites deliberados del MVP

- `phase=configuration_only`: todavía no conecta con MT5, no recoge deals, no
  lanza Strategy Tester y no modifica operaciones.
- No existe interruptor global de habilitación. Guardar exige que cada
  portafolio marcado tenga dos logins numéricos, ambos servidores y ambas
  contraseñas. Los logins pueden coincidir; sus credenciales siguen guardándose
  de forma independiente. El modelo del tester queda fijado a `real_ticks`.
- `min_tick_history_quality_pct` es una puerta obligatoria por portafolio, no
  una alerta. Usa la misma escala porcentual de `History Quality` que Final Tick
  y vale 80 % por defecto, igual que `ubs_final_tick_min_history_quality`. La
  futura comparación debe devolver `no comparable` cuando MT5 no informe la
  calidad o cuando sea inferior al umbral; nunca calcular discrepancias sobre
  datos que no superaron esta puerta.
- Cada perfil contiene solo su periodo auditado (`period_days`). La programación
  automática tiene una sola cadencia global (`interval_days`). Los campos del primer MVP
  `sync_interval_minutes`, `daily_audit_time` y
  `heartbeat_timeout_minutes` se aceptan únicamente al migrar registros viejos,
  se descartan y no vuelven a guardarse. Un registro migrado parte de una
  auditoría cada día.
- Cada tarjeta reserva su propia interfaz operativa: `Auditar ahora`, barra de
  progreso con preparación/extracción/tester/comparación/finalización, modal de
  último resultado y modal de logs. Mientras `phase=configuration_only`, el
  botón manual permanece visible y deshabilitado; resultados y logs muestran
  un estado vacío real. No se simulan auditorías ni métricas. El contrato futuro
  del frontend espera estado y resultado por ID de portafolio.
- La clave junto al cifrado protege contra exposición accidental y contra que
  el JSON de ajustes filtre secretos. Quien tenga lectura completa de
  `runtime/` puede obtener clave y cifrado; para separarlos en producción se
  debe suministrar `MT5_MANAGER_LIVE_AUDIT_KEY` desde el entorno y no conservar
  el fichero de clave.
- El botón Restablecer solo carga los valores predeterminados en el formulario;
  no los persiste hasta pulsar Guardar y nunca borra credenciales existentes.
- El Portafolio UBS mensual permanece congelado y no fue modificado; esta
  pantalla no muestra explicaciones sobre ese ámbito porque no forman parte de
  su configuración.

## Próxima fase

La recogida real debe ejecutarse en el proceso embebido del agente, no en el
`mt5_manager/node/node.py` señuelo. Antes de apropiarse de los terminales debe
fotografiar el estado del pipeline: si estaba ejecutándose, pausar y esperar la
confirmación de pausa; ejecutar el trabajo dentro de `try/finally`; y reanudar
solo si el auditor fue quien lo pausó. Un pipeline ya pausado por el usuario no
se reanuda. Cualquier endpoint futuro necesita port manual y pruebas en
`manager_node_runtime/` de cada agente autorizado, según
`node_runtime_is_forked_per_agent.md`. El manager debe seguir limitándose a
orquestar y mostrar datos normalizados.

## Conexión real con ICTrading (2026-08-20)

La fase operativa quedó implementada para `ictrading-standard-test`, tanto en el
nodo señuelo del manager como en la copia que realmente carga la aplicación:
`C:\Users\Adrian\Adrian\TRADING\MT5_Autotester_agent_IC\MT5_Autotester_agent\manager_node_runtime`.

- El agente expone `GET /api/v1/live-audits[/<portfolio_id>]` y
  `POST /api/v1/live-audits/<portfolio_id>/run`; anuncia
  `capabilities.live_account_audit`.
- El manager añade el perfil y las dos contraseñas solo al POST interno. El
  agente nunca persiste ese payload: sus estados públicos contienen progreso,
  logs y resultado, pero no secretos. Los INI de MT5 sí necesitan la contraseña
  durante el lanzamiento y se eliminan en `finally`, incluidos los INI que
  genera `run_tests.py`.
- Se trabaja exclusivamente con `scope=full_history`; el mensual continúa
  congelado. En un bundle A/M/C se toma la variante guardada en
  `metrics.inputs.portfolio_type`, no las tres variantes a la vez.
- El auditor prueba las rutas habilitadas en `ui_settings.ini`, prioriza la que
  coincide con el servidor solicitado, y registra/cierra únicamente los
  `terminal64.exe` que él mismo lanzó. Los `.set` se copian a runtime y se
  ajusta `StartLots` al lote del miembro guardado.
- La cuenta real se obtiene mediante MetaTrader5 y la cuenta de pruebas se usa
  en Strategy Tester `Model=4`. La puerta `History Quality` se evalúa antes de
  comparar. La comparación alinea símbolo, dirección y hora; después comprueba
  cierre, precio, volumen y PnL, calcula DD y marca estrategias sin
  coincidencias como detenidas.
- Si el pipeline estaba ejecutándose, el agente lo pausa, espera la confirmación
  y lo reanuda en `finally`. Si ya estaba `paused`/`interrupted`, no llama a
  `resume`. El estado terminal `failed` o `not_comparable` se conserva también
  después de reanudar.
- El manager revisa internamente cada cinco minutos y, cuando vence el único
  `interval_days` global, lanza todos los perfiles configurados. La pantalla sondea cada dos segundos
  y alimenta barra, modal de resultado y logs por portafolio.

Validación: 357 pruebas del manager y 56 pruebas focalizadas del nodo ICTrading.
El pase manual desde la sesión Windows de Adrian confirmó login, extracción,
resolución de los seis sets y selección del perfil ICTrading, pero el tester no
puede leer `C:\Users\test\AppData` desde ese usuario. No se cambiaron permisos:
el pase completo debe ejecutarlo el agente embebido, que corre como `test`.

Activación pendiente en el momento de escribir esto: el manager Docker ya fue
reconstruido, pero el proceso embebido seguía con el módulo anterior y con el
pipeline pausado por el usuario. Cerrar y volver a abrir la aplicación ICTrading
carga el endpoint nuevo y conserva esa pausa; no usar `stop`, porque descartaría
la posición reanudable.

## Auditoría real 2026-08-20 22:12 y correcciones de contrato

La ejecución `portfolio_9/20260820_221214_728726` terminó, pero evidenció que el
primer contrato operativo no era suficiente:

- La configuración del manager solo guardaba `portfolio_id=9`; no guardaba el
  modo A/M/C. El nodo eligió implícitamente `metrics.inputs.portfolio_type`, que
  en ese bundle era `balanced`.
- Los perfiles, credenciales y estados se indexaban por `portfolio_id`. Dos
  usos del mismo bundle en cuentas o modos distintos se sobrescribían.
- El estado público conservó cuatro líneas para un resultado de 72 operaciones
  tester, 8 cierres reales, 1 coincidencia y 80 discrepancias. No persistió el
  reparto por estrategia ni la causa de los emparejamientos fallidos.
- Los `.set` de origen son UTF-16. `live_audit.py` los leyó como UTF-8 y produjo
  copias con miles de NUL; `StartLots` quedó añadido al final en lugar de
  reemplazar el parámetro. Un tester con código 0 no acredita que cargase los
  parámetros correctos.
- `run_tests.py` imprime el INI y, por tanto, la contraseña del tester. El
  auditor guardaba stdout literalmente en `runner.log`, contradiciendo la
  intención de no persistir secretos.
- La extracción real tomaba todos los deals cerrados de la cuenta, sin filtrar
  los `(símbolo, EA_MagicNumber)` de la variante auditada.

El contrato de referencia del manager pasa a usar `selected_audit_ids` y
`configured_audit_ids`. Cada perfil incluye `portfolio_id`, `portfolio_type`,
nombre descriptivo y cuentas. La UI puede añadir el mismo portafolio más de una
vez. El motor de referencia usa `audit_key` para estado y runtime, exige una
variante exacta, detecta UTF-16, filtra cierres por símbolo/magic, detalla
faltantes/extras/desviaciones por estrategia y redacta los secretos de stdout
antes de escribir `runner.log` o construir un error. También sanea los `.log` y
`.txt` que `run_tests.py` escribe por su cuenta; la ejecución observada dejó el
secreto en tres ficheros (`runner.log`, `logs/last_run.log` y el log fechado).

El proceso que ejecuta estas reglas es la copia embebida
`manager_node_runtime/live_audit.py`, no `mt5_manager/live_audit/live_audit_engine.py`.
La aparente contradicción de alcance se resolvió a favor de la regla específica
de la rama de broker y de la confirmación expresa del usuario: la copia IC de
este equipo es escribible. El motor se portó a IC, se reinició la aplicación y
el endpoint con `audit_key` confirmó que ya estaba cargado.

### Diagnóstico de la extracción real de esa ejecución

Una comprobación directa con las credenciales configuradas aclaró que el `1`
mostrado no era el número de operaciones reales: era `matched_trades`. MT5
confirmó el login `52958158`, el servidor `CapitalPointTrading-Demo`, terminal
conectado y negociación permitida. Para el intervalo exacto persistido devolvió
17 deals de mercado: 8 aperturas y 9 cierres, sin posiciones todavía abiertas.
El primer acceso inmediatamente posterior a `initialize` llegó a devolver cero
deals y el siguiente acceso ya devolvió los 17, por lo que no es válido consultar
el historial una sola vez justo después de cambiar de login.

El extractor antiguo informó 8 operaciones porque `_real_trades` solo recibía
los deals comprendidos en el periodo. Uno de los 9 cierres pertenecía a una
posición abierta antes del inicio, así que no encontraba su deal de apertura y
lo descartaba. El motor de referencia ahora:

- exige coincidencia de login y servidor y comprueba `terminal_info.connected`;
- sondea el historial hasta obtener una instantánea no vacía estable (o agotar
  la espera si la cuenta realmente está vacía);
- recupera por `position_id` las aperturas anteriores al periodo;
- persiste y muestra `sync_snapshots`, deals brutos, aperturas, cierres,
  posiciones recuperadas/no resueltas y cierres del portafolio tras el filtro;
- rotula por separado los cierres reales y las coincidencias real-tester.

Para esta cuenta concreta los cierres se repartían entre EURUSD, GBPUSD,
USDJPY, XAGUSD y XAUUSD. El filtrado posterior por las firmas de la variante es
necesario porque no todos esos cierres pertenecen al portafolio 9.

La repetición operativa `20260820_230239_154815`, ya con ambos procesos
reiniciados, sincronizó `[17, 17, 17]`, reconstruyó 9 cierres, conservó los 5 de
la variante `balanced` y descartó 4 cierres ajenos. El tester produjo 39
operaciones y hubo 4 coincidencias. Sus seis copias `.set` quedaron UTF-16 con
un solo `StartLots`; los 27 artefactos `.log`/`.txt` no contenían secretos ni
líneas Password sin redactar.

### El sondeo de estado no debe reconstruir los formularios

La página consulta el estado de las auditorías cada dos segundos. Ese sondeo no
puede llamar a `renderProfiles()`: reemplazar las tarjetas completas cierra un
`select` nativo que el usuario tenga abierto, roba el foco y puede descartar una
edición todavía no capturada. `refreshAuditStates()` actualiza únicamente cada
región `.live-audit-operation` mediante `renderAuditOperations(ids)`. Los
cambios de estructura solicitados por el usuario (añadir o quitar usos) siguen
siendo los únicos que reconstruyen las tarjetas completas.

### El resultado es una página auditable, no un JSON en un modal

`Último resultado` abre `live_audit_result.html?node=<id>&audit=<audit_key>` en
una pestaña nueva. La página separa resumen, metodología, trazabilidad del
historial real, continuidad por estrategia, comparación operación por operación
y cierres reales sin pareja. El JSON queda relegado a un bloque técnico
plegable.

Para que esa interfaz no fabrique explicaciones a partir de agregados, el nodo
persiste `comparison_detail.operation_comparisons`: por cada operación tester
guarda la real elegida (o el candidato no usado más próximo), deltas medidos,
límites aplicados y motivos exactos. También conserva
`unmatched_real_operations`, `strategy_summary`, metodología y validación de
drawdown. `matched_trades` significa parejas alineadas por símbolo/lado/hora;
`within_tolerance_trades` distingue las que además cumplen todos los límites.
Un resultado anterior a este contrato muestra una advertencia y exige repetir
la auditoría, porque sus parejas no pueden reconstruirse honestamente desde los
totales.

### Reportes MT5, reporte real y evidencia del lote ejecutado

El resultado conserva `strategy_artifacts` para cada miembro de la variante:
estrategia, símbolo, magic, lote guardado en el portafolio, `StartLots` releído
de la copia `.set` que se entrega al tester, nombres del set de origen y de la
copia, operaciones, History Quality y nombre del reporte MT5. La UI marca
`COINCIDE` solo cuando el valor releído es numéricamente igual al lote del
portafolio; no se limita a afirmar que el código intentó escribirlo.

La ejecución real `20260821_000733_052028` del uso 9, variante agresiva,
verificó los seis pares: BTCUSD 0.06, XAUUSD 0.03, USDJPY 0.04, XAGUSD 0.04,
EURUSD 0.06 y USTEC 0.01. Los seis reportes informaron History Quality 100%.
Esta verificación demuestra el valor escrito en el set, no debe confundirse con
el volumen finalmente abierto por la EA. Cinco reportes negociaron exactamente
ese volumen; USTEC negoció 0.10 aunque el set usado contenía `StartLots=0.01`.
La UI muestra ambas columnas y marca `REPORTE ≠ SET` para no ocultar esta
diferencia, que puede provenir de lógica interna de tamaño o límites del símbolo.

El reporte de cuenta real ya no se reconstruye en Python. El runtime activa
`Toolbox / History`, abre el comando nativo `Custom Period`, selecciona
explícitamente el modo custom (índice interno 0), fija las dos fechas y ejecuta
`Report / HTML (Internet Explorer)` del propio terminal. Guarda
`real_account_mt5_report.html` y el PNG que MT5 genera a su lado. Antes de
publicarlo exige el título nativo (`Trade History Report` o su localización
oficial `Informe del historial de trading`), la firma
`<meta name="generator" content="client terminal">` y el login auditado; si la
exportación o la firma fallan, la auditoría falla en vez de sustituirla por una
tabla inventada. La reconstrucción de deals sigue existiendo únicamente como
entrada y diagnóstico de la comparación. Los HTML y sus imágenes se sirven
mediante una ruta autenticada del nodo y un proxy del manager.
`artifact_path` restringe el acceso a la carpeta `reports/` de la ejecución
visible y a extensiones de imagen/HTML; nunca sirve sets, INI, logs ni
ejecuciones antiguas. Los HTML llevan CSP en el manager.

El nodo IC puede ejecutarse en una sesión RDP distinta de la terminal que usa
la API. Una ventana de la sesión de consola no se puede automatizar desde ese
nodo. En ese caso el runtime abre temporalmente otra terminal IC configurada
en su propia sesión, conecta la misma cuenta, exporta el HTML y cierra solo el
PID que él inició. El cuadro Guardar como se controla mediante mensajes del
propio control porque `SetForegroundWindow` puede estar bloqueado en RDP. La
ejecución real `20260821_021042_643587` verificó este camino con `MT5_IC_2`:
82.696 bytes UTF-16, firma `client terminal`, login 52958158, periodo custom
2026-08-14 a 2026-08-21 y PNG acompañante.

La implementación que crea y sirve estos archivos se ejecuta en el agente IC:
`manager_node_runtime/live_audit.py` y `manager_node_runtime/node.py`. Las
copias `mt5_manager/live_audit/live_audit_engine.py` y `mt5_manager/node/node.py` se mantienen
como referencia y paridad, pero no son el proceso broker.
## El terminal se queda en la cuenta de pruebas (2026-08-21)

Auditar cambia la cuenta del terminal. `MetaTrader5.initialize(login=...)` no es una
consulta: activa esa cuenta en el terminal y MT5 la recuerda como la última. El
auditor lo hacía en dos sitios y no lo deshacía:

- `_extract_real` activa la cuenta **real** en el primer terminal que la confirma
  —el mismo `MT5_IC_1` que el pipeline usa para probar cada estrategia—;
- el camino aislado de `_export_native_account_report` activa la cuenta real en
  otro terminal IC (`MT5_IC_2` en la ejecución `20260821_021042_643587`).

Consecuencia: al reanudar, el pipeline seguía probando estrategias en un terminal
logueado en la cuenta real en vez de en la demo de pruebas. El orden de las etapas
lo tapaba a veces —el tester loguea después su propia cuenta— pero no cuando la
auditoría fallaba antes de la etapa `testing`, ni nunca en el terminal del reporte.

Ahora cada login de la cuenta real queda anotado (`_remember_real_account_terminal`)
y el `finally` de `_run` los devuelve a la cuenta de pruebas con
`_restore_tester_login` **antes** de reanudar el pipeline, tanto si la auditoría
terminó bien como si falló.

- La restauración se confirma con `account_info()`: login y servidor tienen que
  coincidir con los configurados. No basta con que `initialize` devuelva `True`.
- Los terminales que el auditor arrancó se cierran con
  `_close_terminal_pids_gracefully` (WM_CLOSE, y `/F` solo para quien no obedezca
  en 30 s). `taskkill /F` mata el proceso antes de que MT5 escriba su
  configuración, así que forzarlo perdería justo la cuenta que se acaba de
  restaurar. Un terminal que ya estaba abierto no se cierra: se queda vivo y
  logueado en la cuenta de pruebas.
- El resultado guarda `terminal_restore` (terminal, ruta, cuenta esperada, cuenta
  confirmada, `restored`, error) y la pantalla de resultado lo muestra como
  «Terminal devuelto a la cuenta de pruebas». Una ejecución anterior a este
  contrato dice `NO REGISTRADO` en lugar de fingir que se comprobó.
- Si la restauración falla, la auditoría **no** cambia de veredicto: la
  comparación ya estaba hecha y es válida. El aviso va al `progress_text` de la
  tarjeta («… no quedó en la cuenta de pruebas <login>»), al log y a la pantalla
  de resultado en rojo.
- Un fallo dentro de la restauración se captura: no puede tapar el resultado de la
  auditoría ni el error original.

Límite honesto de lo verificado: las pruebas comprueban que el auditor pide la
cuenta de pruebas, valida `account_info()`, ordena el cierre respetuoso y publica
el resultado. Que MT5 conserve esa cuenta en disco tras cerrarse depende del propio
terminal, y eso solo se puede observar en un pase real del proceso embebido, que
corre como el usuario `test`. Está portado a
`manager_node_runtime/live_audit.py` de ICTrading, con guarda de paridad en
`tests/node/test_node_runtime_fork_parity.py`.

## La auditoría automática queda desarmada (2026-08-23)

`ManagerServer` arrancaba un hilo `live-audit-scheduler` que cada 5 minutos
buscaba auditorías vencidas y las lanzaba solo. Con `active_job_policy`
`pause_resume` eso significa: pausa el pipeline del agente, abre terminales MT5
reales, audita y reanuda, sin nadie delante.

Desactivado por defecto mientras el MVP no esté cerrado. Se rearma con
`live_audit_scheduler_enabled: true` en `manager.json` o
`MT5_MANAGER_LIVE_AUDIT_SCHEDULER=1`; cualquier otro valor —incluido un typo—
cuenta como «no», porque un interruptor que lanza procesos desatendidos no puede
activarse por accidente. El botón de la interfaz sigue funcionando: solo se ha
quitado el disparo automático.

Dos candados, no uno: no se arranca el hilo y `_run_due_live_audits` sale
inmediatamente si el interruptor está apagado.
`test_the_live_audit_scheduler_stays_disarmed_unless_it_is_switched_on` lo
vigila. Al arrancar, el manager imprime una línea diciendo que está desactivado,
para que no parezca que la auditoría falla en silencio.

Por qué: el 2026-08-21 una ejecución desatendida cerró un terminal MT5 con
`taskkill /F`, MT5 murió antes de guardar su configuración y el terminal perdió
la cuenta. Los dos días siguientes ningún backtest generó informe
(`not synchronized with trade server`) y el discovery del 08-22 puntuó 0
supervivientes con 45/45 fallos. La causa del cierre está arreglada en el nodo
—todos los cierres pasan ya por `_close_terminal_pids_gracefully`, ver
«Cerrar el terminal sin matarlo» en el `ai_context/11-live-audit.md` del
agente—, pero mientras la auditoría no esté probada no se lanza sola.

Estado configurado a fecha de hoy, por si hay que restaurarlo: nodo
`ictrading-standard-test`, auditoría `9`, portafolio 9, variante `aggressive`,
cada 30 días, política `pause_resume`
(`runtime/runtime/live_audit_settings.json`). No se ha tocado: sigue ahí, solo
no se dispara.

## Cuenta final y programación visibles (2026-08-29)

La cuenta que queda activa en los terminales ya no se deduce de la cuenta
tester de cada perfil. Es una configuración independiente por nodo, accesible
desde el botón `⚙ Cuenta final` del auditor. El contrato privado que viaja al
nodo usa `restore_login`, `restore_server` y `restore_password`; los perfiles
siguen usando sus propios `tester_*` únicamente para Strategy Tester.

El valor inicial visible es login `11637157` y servidor
`CapitalPointTrading-MT5-4`. La contraseña nunca está en el código ni en el JSON
público: se guarda como `restore_password` cifrada con la misma clave Fernet en
el registro reservado `__terminal_restore__`. El estado público solo devuelve
`password_saved` y `configured`. Guardar una contraseña vacía conserva el
secreto anterior, y el ojo del diálogo la enseña pidiéndola por la referencia
`restore:terminal`.

El manager no permite lanzar manual ni automáticamente una auditoría sin una
cuenta final completa. El runtime IC registra cada ruta donde activó la cuenta
real, deduplica rutas sin distinguir mayúsculas, restaura todas las rutas
registradas incluso tras un fallo, verifica login y servidor por terminal y
cierra respetuosamente solo los procesos que tuvo que arrancar. La restauración
ocurre antes de reanudar el pipeline.

El antiguo interruptor oculto del programador tuvo primero el botón
`⚙ Programación`, con un diálogo que sólo permitía activar/desactivar y editar
cada cuántos días se ejecutaban las auditorías. Desde 2026-10-19 ese diálogo
quedó sustituido por el único botón general «Auditoría programada»: ofrece
semanal e intervalo sin que dos pantallas escriban el mismo registro. Se
persiste en `runtime/live_audit_scheduler.json` (relativo al directorio de la
configuración efectiva), se aplica sin reiniciar el manager y sigue
desactivado por defecto.
La espera inicial de 30 segundos y el sondeo interno de 5 minutos son detalles
fijos, no opciones públicas. Los antiguos timers y cadencias por perfil solo se
aceptan para migración y no vuelven a guardarse. `MT5_MANAGER_LIVE_AUDIT_SCHEDULER`
mantiene precedencia y la UI lo
declara expresamente como override; mientras está desactivado, el segundo
candado de `_run_due_live_audits` sigue impidiendo solicitudes al nodo.

## Variante, paralelismo y extracción del informe (2026-08-29)

`_portfolio_members` exige coincidencia exacta de `variant_key` con el modo del
uso. No hay fallback ni unión A/M/C: una petición `aggressive` solo copia y
ejecuta los miembros agresivos, y falla si esa variante no existe. El resultado
guarda `tester_execution.portfolio_type`, el número exacto de sets, los workers
y los nombres de terminal para que esta decisión sea visible y auditable.

El tester ya no fuerza `workers=1`. Con más de un worker sigue la semántica del
multiterminal existente: selecciona hasta un perfil configurado del broker por
set aunque sus casillas individuales estén desactivadas, prioriza el perfil cuya
cuenta se validó y pasa el pool al runner. Seis sets con cinco perfiles IC se
ejecutan con cinco workers. Todas esas
rutas se registran para restaurar después la cuenta `restore_*`, incluso si el
tester falla.

La extracción de la cuenta real sigue usando una sola terminal porque el
historial pertenece a la cuenta: repetirlo en cinco terminales duplicaría el
mismo dato y añadiría fallos. La API MetaTrader5 proporciona los deals para la
comparación; el HTML de evidencia debe salir del GUI nativo porque la API no lo
exporta. Se valida tamaño, firma `client terminal`, título nativo, login, periodo
y SHA-256. Si la ventana principal pertenece a otra sesión Windows se prueba,
de forma secuencial, otra terminal configurada del mismo broker. Nunca prueba
un perfil de otro broker.

El runtime compatible anuncia `capabilities.live_audit_restore_account=true`.
El manager bloquea lanzamientos manuales y programados mientras el nodo todavía
no anuncie esa capacidad. Así se puede desplegar primero el manager sin que un
agente ocupado ejecute la restauración antigua antes de poder reiniciarlo.

## Lote mínimo del broker en portfolios antiguos

Desde 2026-08-21 el auditor lee `assets/<broker>_symbol_specs.json` y normaliza
el `StartLots` del tester a `max(lot_guardado, units * volume_min)`, redondeado a
`volume_step`. Esto permite auditar portfolios ICTrading guardados antes de que
la construcción consumiera `volume_min`; USTEC con una unidad y `lot=0.01` se
prueba explícitamente a `0.10`. El artefacto conserva por separado el lote
guardado, el lote ejecutado y la regla del broker.

## Validación y Journal principal por terminal (2026-08-29)

El `Login=` del INI y el Journal del Strategy Tester demuestran qué credenciales
se pidieron y qué servidor/histórico se utilizó, pero MT5 no imprime el número de
cuenta tester en ese Journal. Antes de ejecutar, el runtime IC autentica ahora la
cuenta tester por separado en cada terminal seleccionada y exige simultáneamente
`account_info().login`, servidor exacto y `terminal_info().connected`. Si falla
una sola terminal, no se inicia el pool.

Antes de esas validaciones se fotografían los tamaños de `<data_dir>/logs/*.log`.
Al terminar los testers, y antes de restaurar las cuentas, se copian únicamente
las líneas nuevas del Journal principal a
`logs/main_journal_<terminal>.txt`. Los secretos de origen, tester y restauración
se redactan antes de escribir. El resultado público conserva solo metadatos
seguros en `tester_execution.terminal_validations`. Los Journals no se sirven
como artefactos web.

## Reutilización de cuentas guardadas entre portafolios (2026-08-30)

Las cuentas cifradas de un nodo forman ahora un catálogo reutilizable para todos
sus usos de portafolio. Incluye las cuentas reales, las cuentas de Strategy
Tester y la cuenta final de restauración que ya tengan contraseña guardada. El
estado público `saved_accounts` contiene únicamente un identificador opaco,
login, servidor y procedencia; nunca contiene la contraseña ni el token Fernet.

Cada bloque «Cuenta real» y «Cuenta de pruebas» ofrece un selector de ese
catálogo. Al guardar, `source_saved_account_id` y
`tester_saved_account_id` son referencias transitorias: el manager valida que
pertenezcan al mismo nodo, fija el login/servidor de la cuenta elegida y copia
internamente el token cifrado al nuevo uso. Las referencias no se persisten en
el perfil ni llegan al agente. El payload operativo que recibe
`manager_node_runtime/live_audit.py` no cambia.

El catálogo es por nodo: una referencia obtenida en otro nodo se rechaza.

### Una entrada por cuenta, no por lugar donde se guardó (2026-10-05)

La primera versión listaba cada lugar en el que se guardó una credencial como
opción independiente, sin fusionar nunca. Con varios usos del mismo portafolio
y de la misma cuenta el desplegable repetía el mismo login decenas de veces.

**La identidad de una cuenta es `login` + `server`.** El rol (cuenta real,
cuenta de Strategy Tester, cuenta final de los terminales) y el uso en que se
guardó son procedencia, no identidad. `_account_catalog` fusiona por ese par
—comparando el servidor sin distinguir mayúsculas— y publica:

- el `id` y el token cifrado del **primer** candidato, que es el que se
  reutiliza al referenciar la cuenta: no hay marca de tiempo por credencial, así
  que no se puede elegir «la más reciente»;
- la procedencia del primero, y `uses` con cuántos candidatos la comparten. El
  selector la pinta como `… · y N usos más`.

El mismo login en otro servidor sigue siendo otra cuenta. Lo comprueban
`test_catalog_lists_each_login_and_server_once_whatever_the_role` y
`test_catalog_merges_the_same_account_across_uses_but_not_across_servers`.

Este comportamiento se ejecuta íntegramente en el proceso manager, dueño de
`runtime/live_audit_settings.json` y de las credenciales cifradas. No requiere
port a la bifurcación ICTrading porque el nodo solo recibe la cuenta ya resuelta
al iniciar una auditoría.

## La pertenencia real usa símbolo y lote, no magic (2026-08-30)

Los números mágicos del terminal real pueden diferir de los que conserva el
`.set` importado. Por tanto, el filtro de cierres de la variante seleccionada usa
exclusivamente el par `(símbolo, lote guardado)`; el magic se conserva como dato
diagnóstico, pero no decide la pertenencia al portafolio. La misma regla está en
el motor de referencia y en `manager_node_runtime/live_audit.py` de ICTrading.

El pase real `20260830_140529_983577`, portafolio 16 y variante `balanced`,
reconstruyó 33 cierres en los últimos 7 días y solo encontró una firma de ese
modo (`XAUCHF 0.01`). El HTML nativo mostró que los otros cierres corresponden
exactamente a los lotes de la variante conservadora: BTCUSD 0.08, XAUUSD 0.04,
USDJPY 0.09, GBPUSD 0.01, EURUSD 0.03 y XAGUSD 0.06. El resultado no debe
interpretarse como ausencia de actividad: demuestra que la cuenta ejecutó el
modo conservador y no el equilibrado configurado.

## El resultado prioriza decisiones, no contadores técnicos (2026-08-30)

La primera versión abría con 17 tarjetas que mezclaban cuentas, terminales,
calidad, operaciones y discrepancias no excluyentes. El resultado debe responder
primero cuatro preguntas: cuántos cierres pertenecen al modo, cuántas operaciones
tester cumplen todo, cuántas parejas tienen desviaciones y cuántas operaciones
quedan sin pareja a cada lado. Después muestra el diagnóstico por símbolo/lote y
abre la tabla de operaciones filtrada por problemas. Metodología, terminales,
trazabilidad MT5, archivos, magic y JSON quedan disponibles en bloques
desplegables, pero no compiten con el veredicto.

No presentar `discrepancies` como categoría junto a alineadas/correctas: ese
total agrega motivos y no forma una partición comprensible. Las categorías
operativas mutuamente excluyentes son `within_tolerance`, `deviation` y
`missing` sobre el tester; los reales sin pareja se muestran aparte.

## La cuenta activa no implica contraseña persistida (2026-08-30)

La captura de MT5 con el login `11637157` en el título y el diálogo «Inicio de
sesión» abierto, contraseña vacía y «Guardar contraseña» desmarcado demostró que
la restauración anterior producía un falso positivo. Pasar
`login/password/server` a `MetaTrader5.initialize()` autentica la sesión actual,
pero no acredita que el secreto haya entrado en la base cifrada de cuentas del
terminal. `account_info()` antes de cerrar tampoco prueba una reapertura.

La restauración que se ejecuta realmente en
`manager_node_runtime/live_audit.py` cierra ahora únicamente los procesos de la
ruta MT5 afectada, arranca esa instalación con un INI temporal `[Common]` que
incluye `KeepPrivate=1`, confirma la cuenta, cierra limpiamente para que MT5
escriba su base y elimina el INI. Después abre de nuevo el terminal sin pasar
login, servidor ni contraseña a la API y exige login, servidor y conexión. Solo
entonces publica `restored=true`, `password_persisted=true` y
`reopened_without_password=true`. Si falla la segunda apertura, el resultado
dice `SIN RESTAURAR` aunque la primera sesión hubiese conectado.

La instancia que ya estaba abierta antes de la auditoría se vuelve a dejar
abierta tras la comprobación. Una instancia creada solo para auditar se cierra
limpiamente después de verificarla. Nunca se fuerza el cierre de procesos de
otra instalación y el secreto temporal continúa sujeto a borrado en `finally`.

La reapertura de comprobación no debe llamar a `_launch_terminal` antes de
`MetaTrader5.initialize(path=...)`: `initialize` ya arranca el ejecutable si
está cerrado. En AXI build 6182, el doble arranque produjo `terminal process
already started` en el Journal y después `(-10005, 'IPC timeout')` en los cuatro
terminales de la auditoría del 2026-09-14. El arranque manual se conserva solo
para la primera fase, porque ahí es necesario pasar el INI con `KeepPrivate=1`.

Además, esa reapertura debe pasar `login` y `server` explícitos a `initialize`,
pero nunca `password`. El INI personalizado es de solo lectura: aunque autentica
y guarda el secreto, no sustituye necesariamente el login del `common.ini`. Si
se omite también el login, MT5 reabre la cuenta auditada anterior y muestra su
diálogo de contraseña; indicar la cuenta obliga a recuperar su secreto desde
`accounts.dat` y mantiene verificable la persistencia.

Referencia oficial: `KeepPrivate=1` significa guardar la contraseña entre
conexiones y una contraseña omitida en `initialize()` solo funciona si ya está
guardada en la base del terminal:
https://www.metatrader5.com/en/terminal/help/start_advanced/start
https://www.mql5.com/en/docs/python_metatrader5/mt5initialize_py

## Periodos completos, calendario y lote efectivo (2026-09-02)

La auditoría conserva el campo histórico de «días hacia atrás» cuando el
checkbox «Usar calendario para elegir el periodo» está desmarcado. Al marcarlo,
la interfaz despliega `Desde` y `Hasta` como calendarios nativos. El rango fijo
es inclusivo y exige ambas fechas ordenadas. En ambos modos, extracción real,
HTML nativo y Strategy Tester reciben días completos: inicio a las 00:00:00 y
fin a las 23:59:59.999999 en la convención UTC/hora MT5 del auditor. Así, 7 días
ejecutados el 2026-08-30 conservan el rango de fechas 2026-08-23→2026-08-30,
pero ya no pierden las operaciones de la mañana del día 23.

La regla anterior de esta nota que hablaba de `(símbolo, lote guardado)` queda
corregida: la pertenencia usa `(símbolo, lote efectivo)`. El lote efectivo es el
guardado ajustado como mínimo a `volume_min` y después al `volume_step` del
broker. `units` se conserva como metadato de asignación y no multiplica el lote
mínimo. Ejemplo ICTrading: lote guardado 0.03, 3 unidades y mínimo 0.10 produce
0.10, nunca 0.30. El resultado marca el lote guardado inferior al mínimo como
inválido y muestra por separado lote guardado, efectivo, StartLots y volumen
observado en el reporte.

La tolerancia horaria predeterminada pasa de 60 a 120 segundos; los perfiles
heredados con el antiguo valor por defecto se migran a 120 al adquirir el nuevo
contrato de periodo. Esto permite alinear una diferencia admisible de 82
segundos sin convertirla falsamente en `SIN REAL`. Los tiempos de operaciones y
del periodo se representan como hora MT5 literal, sin aplicar el desplazamiento
`+02:00` del navegador; solo `completed_at` sigue mostrándose como hora local.

Estas reglas están duplicadas a propósito en el motor de referencia del manager
y en el proceso que realmente las ejecuta en este equipo:
`C:\Users\Adrian\Adrian\TRADING\MT5_Autotester_agent_IC\MT5_Autotester_agent\manager_node_runtime\live_audit.py`.
La prueba de paridad falla si el port de ICTrading vuelve a perderlas.

## La validación debe mostrar todas las filas y no disfrazar resultados antiguos (2026-09-02)

La validación manual `transcripcion_Auditor_02.xlsx` reveló dos errores de
presentación que parecían errores de extracción. En el resultado
`20260831_165713_001648`, XAGUSD 2026-08-28 09:49:52 y USDJPY
2026-08-26 21:30:49 / 2026-08-27 12:25:46 sí estaban alineadas con operaciones
reales, pero el filtro inicial «Problemas» ocultaba las filas `matched`. El
resultado abre ahora en «Todas»; los filtros siguen disponibles para acotar la
tabla sin ocultar de entrada operaciones auditadas.

La ejecución posterior del 2026-09-02 extrajo correctamente 23 cierres reales
(DE40 7, EURUSD 1, US30 1, USDJPY 8, XAGUSD 2 y XAUUSD 4), pero falló al iniciar
la cuenta tester y no produjo una comparación nueva. El estado conservó
`last_result` de la ejecución anterior y la página lo presentaba sin advertirlo.
Cuando `audit_id` y `last_result.audit_id` difieren, la página indica ahora de
forma explícita que el resultado es anterior, identifica ambas ejecuciones y
muestra el error de la última. No se debe interpretar un `last_result`
conservado como salida de una ejecución fallida posterior.

La diferencia de apertura XAUUSD observada fue 11 puntos y la validación del
usuario la considera admisible. El valor predeterminado de precio pasa de 10 a
15 puntos y el valor heredado de 10 se migra junto al contrato antiguo de
periodo; una configuración moderna establecida explícitamente en 10 se respeta.
Hay una regresión directa con 4566.63 real frente a 4566.74 tester y punto 0.01.

## El botón manual debe ejecutar el formulario visible y los deals se ordenan (2026-09-02)

La validación `transcripcion_auditor_03.xlsx` se hizo seleccionando en pantalla
el calendario 2026-08-23→2026-08-30. Sin embargo, la ejecución
`20260902_140828_006007` persistió `period_mode=rolling_days`,
`period_days=7` y auditó realmente 2026-08-26→2026-09-02. La causa no estaba
en `_audit_period`: `Auditar ahora` enviaba un POST vacío y el manager construía
la orden con el último perfil guardado. Los cambios visibles solo se capturaban
al pulsar el botón independiente «Guardar configuración».

El botón manual valida y persiste ahora todo el formulario visible mediante
`saveAuditSettings()` antes de solicitar `/live-audits/<id>/run`. Por tanto, el
checkbox, Desde/Hasta, tolerancias y cuentas que ve el usuario son exactamente
los valores de la ejecución. La prueba de interfaz exige que el guardado ocurra
antes que el arranque. El subtítulo del resultado muestra el periodo efectivo
en primer plano, no solo dentro del diagnóstico técnico.

La misma ejecución expuso otro fallo independiente. El HTML tester de XAUUSD
enumeró la apertura de las 16:12 antes que la de las 11:09. `_build_trades`
consumía el orden del documento y cruzó los cierres: produjo 11:09→16:13 y
16:12→11:12, incluida una operación imposible con cierre anterior. Los deals
se ordenan ahora de forma estable por timestamp antes de reconstruir posiciones.
La regresión reproduce esos cuatro deals y exige 11:09→11:12 y 16:12→16:13.
Esta corrección está tanto en `portfolio_manager/mt5_report.py` del manager como
en la copia ICTrading, que es la que lee los reportes durante la auditoría real.

Las demás observaciones de la hoja derivan del periodo equivocado: las filas
del 31 de agosto y 1 de septiembre estaban fuera del calendario solicitado; y
los tickets reales de los días 24 y 25 quedaron fuera porque el rolling efectivo
comenzó el día 26. El reporte tester independiente 24→28 confirma para USDJPY
que la posición abierta el 28 a las 17:00:07 se cierra por fin de prueba a las
23:56:53; el cierre del 31 a las 04:43:37 pertenecía al tester de la ejecución
rolling, no al rango solicitado.

## La tolerancia de precio tiene pisos por familia de instrumento (2026-09-03)

La validación `transcripcion_auditor_04.xlsx` confirmó que el calendario ya
ejecutó exactamente 2026-08-23 00:00:00→2026-08-30 23:59:59.999999 en la
auditoría `20260902_232450_778028`. Las 19 primeras filas fueron validadas por
el usuario; la única clasificación nueva incorrecta fue US30: 53472.5 tester
frente a 53472 real. El delta absoluto era 0.5, pero el motor lo convirtió en
50 puntos y aplicó el único límite configurado de 15 puntos (0.15), aunque esa
diferencia es admisible para el índice.

Un número fijo de puntos no es comparable entre escalas. La tolerancia efectiva
es ahora el máximo entre los puntos configurados y estos pisos absolutos
validados: US30/DE40/USTEC(H) 10.5; XAU 2.05; XAG 0.02; pares con cotización JPY
0.05; otros pares formados por divisas conocidas 0.0005. Símbolos sin familia
validada conservan exclusivamente el límite configurado en puntos; no se inventa
una tolerancia relativa. Se reconocen sufijos de broker separados por signos.

Cada comparación persiste el límite efectivo en valor absoluto y puntos, los
puntos configurados y la regla que ganó. La metodología de la página avisa que
el precio es adaptativo y cada fila muestra su límite absoluto. Las diferencias
exactamente iguales al límite usan una epsilon derivada del punto para evitar
falsos rechazos por representación binaria; una diferencia realmente superior
sigue siendo desviación. La misma función y sus regresiones viven en el motor
de referencia y en `manager_node_runtime/live_audit.py` de ICTrading.

## El PnL solo alerta cuando el resultado real empeora (2026-09-04)

La validación `transcripcion_auditor_05.xlsx` sobre la auditoría
`20260903_104841_727259` mostró que el motor trataba como desviación cualquier
diferencia absoluta de PnL. Eso marcaba también resultados favorables: más
beneficio, pasar de pérdida a beneficio o una pérdida real menor que la del
tester. La política correcta es direccional: solo el déficit
`max(PnL tester - PnL real, 0)` se compara con el porcentaje configurado. La
diferencia total sigue guardándose para trazabilidad.

En esa ejecución T4, T6, T7, T11, T13 y T14 tienen PnL real mejor que el tester;
dejan de aportar el motivo `pnl`, aunque conservan `DESVIACIÓN` porque el cierre
supera 120 segundos. T1 y T12 sí empeoran. T9 también empeora (tester `+1.80`,
real `-1.12`), por lo que la anotación que lo consideraba admisible era
incorrecta y el motivo `pnl` debe permanecer. El total de parejas desviadas de
esa ejecución seguiría siendo 9 por los cierres; las causas PnL bajarían de 9 a
3.

Las filas nuevas persisten `pnl_change`, `pnl_change_pct`, déficit adverso y
dirección (`favorable`, `unfavorable`, `equal`). La página muestra «A favor ·
admisible» o «En contra · límite» y la metodología declara
`pnl_policy=adverse_shortfall_only`. Resultados históricos sin estos campos
siguen usando la visualización absoluta antigua, sin reinterpretar datos que no
guardaron la decisión direccional. La implementación está tanto en el motor de
referencia como en `manager_node_runtime/live_audit.py` de ICTrading.

## La tabla por operación se descarga en Excel (2026-10-27)

La página de resultado ofrece `Descargar tabla Excel` junto a los filtros. El
archivo contiene siempre las operaciones completas de
`comparison_detail.operation_comparisons`, no solo las filas visibles tras
filtrar o buscar. Conserva por columnas ID, estado, mercado, apertura, cierre,
precio, volumen, PnL y motivo, y añade `Validación / observaciones` vacía para
que el usuario pueda devolver su revisión sin reconstruir la tabla a mano.

El navegador construye un libro OOXML `.xlsx` nativo, con cabecera fija,
autofiltro, texto ajustado y anchos legibles. Todas las celdas se escriben como
texto, así que un valor que empiece por `=`, `+`, `-` o `@` no puede convertirse
en fórmula. El nombre incluye ejecución y periodo. El botón queda deshabilitado
en resultados antiguos sin detalle por operación. Es una descarga enteramente
cliente: no añade endpoint ni modifica el runtime de ningún agente.

### Filtro por fecha de apertura

En «Comparación tester ↔ real», «Apertura desde» y «Apertura hasta» acotan
las filas visibles y el contador. Los límites son opcionales e incluyen el día
completo. Se usa el día de apertura del tester, o el de la real en «Real sin
tester», tal como figura en la tabla. El rango se combina con estado y búsqueda.

## Lote real independiente por estrategia (2026-09-14)

El lote guardado en el portafolio describe la ejecución del Strategy Tester,
pero un EA puede usar otro lote en la cuenta real. Cada perfil de auditoría
guarda ahora `real_strategy_lots`, indexado por `candidate_id`. La pantalla
muestra únicamente las estrategias del modo seleccionado y propone como valor
inicial el lote del portafolio; el usuario puede editar cada lote real sin
cambiar `StartLots` del tester.

El runtime ejecutado en el agente filtra el historial real después de leer los
reportes del tester. Esto permite combinar el lote real configurado con el
símbolo efectivo del broker que aparece en el reporte (por ejemplo
`NAS100.fs` aunque el portafolio guarde `NAS100`). Los perfiles antiguos sin el
nuevo mapa conservan el lote efectivo del tester como fallback. La evidencia
por estrategia registra por separado `configured_lot`, `tester_lot` y
`real_account_lot`.

## Una mejora se audita en el modo que heredó de su base (2026-10-01)

El auditor se diseñó contra bundles A/M/C, donde cada miembro declara su
`variant_key`. Al marcar el #148 de ICTrading —`Mejora del portafolio #137 |
modo Agresivo`— la tarjeta decía «Este portafolio no contiene estrategias para
el modo seleccionado» con Agresivo ya elegido, y sin lotes no se puede
configurar el uso.

No era un dato corrupto. `save_proposal` detecta `standalone_improvement`
(`scope=full_history`, una sola propuesta y `improvement_source_portfolio_id`) y
guarda sus miembros con `variant_key` y `variant_label` **vacíos**: la variante
es la fila entera, igual que en un mensual. El modo no se pierde, vive en la
columna `portfolio_type` de la fila (`aggressive` para el #148) y en
`improvement_origin.mode`, que el manager reconstruye desde los metadatos. Es la
misma regla que ya documenta «El modo no cambia al mejorar una mejora» en
`portfolio_saved_base_improvement.md`: una mejora, y la mejora de una mejora,
sólo existe en el modo de su base. Por tanto aquí no hay nada que elegir.

- `live_audit_engine.single_variant_mode(detail)` resuelve ese modo:
  `improvement_origin.mode` primero, `portfolio_type` después, y sólo si cae en
  A/M/C. Un bundle devuelve cadena vacía y conserva el comportamiento anterior.
- `_portfolio_members` acepta la fila entera **sólo** cuando ningún miembro
  declara `variant_key` y el modo pedido coincide con el resuelto. Pedir otro
  modo falla con «guarda una sola variante, modo X», no con la lista vacía de
  variantes disponibles, que mandaba a buscar donde no estaba el problema.
- La pantalla muestra el modo bloqueado y explicado para esos portafolios, en
  vez de un selector A/M/C con dos opciones que no existen; un uso guardado
  antes con otro modo se corrige al guardar. `variantMembers` aplica la misma
  condición que el motor, así que la tabla de lotes nunca enseña miembros de un
  modo que el nodo rechazaría.
- El detalle del portafolio ya no espera a que el usuario elija modo: si el modo
  está resuelto, `ensureSelectionDetails()` lo pide al seleccionar el uso.

Quien ejecuta la auditoría es `manager_node_runtime/live_audit.py` del agente,
así que el cambio en el manager por sí solo no habría servido de nada: sin él,
`Auditar ahora` sobre una mejora falla con «no contiene la variante aggressive;
disponibles: ninguna» antes de abrir un terminal. El port está hecho en la rama
`IC` del agente, con su prueba en `tests/test_manager_node_live_audit.py`. El
nodo no publica `improvement_origin`, así que allí manda el respaldo
`portfolio_type` de la fila; por eso `single_variant_mode` mira los dos.

**No buscar la copia IC por el nombre de la carpeta.** En este equipo no existe
`I:\TRADING\MT5_Autotester_agent_IC` pese a que `manager.json` lo declare: la
rama `IC` está en el checkout de `F:\TRADING\MT5_Autotester_agent_AXI`, que el
2026-10-01 tenía `IC` como rama activa. `git branch` de cualquier checkout del
agente es la autoridad, no el árbol de directorios.

`test_the_auditor_accepts_a_single_variant_improvement_on_every_ported_fork`
vigila las dos piezas (`single_variant_mode` y la rama de `_portfolio_members`)
en cada copia alcanzable. Hoy falla a propósito para
`G:\TRADING\MT5_Autotester_agent` (RoboForex, rama `dev`), que todavía no ha
recibido el merge desde `IC`; el port a AXI y RoboForex lo hace el usuario.

## Validación p54: NAS100/BTCUSD y cierres solapados (2026-09-14)

La revisión `auditor_v1_p54_antes.xlsx` / `auditor_v1_p54_despues.xlsx` no
comparaba dos ejecuciones: ambas contenían las mismas 11 parejas y el segundo
archivo añadía observaciones manuales. Esas observaciones validaron dos pisos
absolutos nuevos para el precio de apertura: NAS100/US100 ±5 unidades y BTC
±10 unidades. El límite configurado en puntos puede ampliarlos, pero no
reducirlos. Así, NAS100.fs con una diferencia de 0,66 deja de ser una falsa
desviación; BTCUSD con diferencias de 13,65 o 35,68 sigue correctamente fuera
del límite.

Las dos ventas BTCUSD del 1 de septiembre se solapaban. El lector del HTML de
MT5 ordenaba los deals por fecha, pero consumía cierres FIFO y produjo dos
operaciones imposibles: asignó el cierre `sl 77006.22` a la entrada cuya orden
tenía otro SL, y el `tp 76466.87` a la otra entrada. La tabla `Órdenes` del mismo
reporte contiene el SL/TP de cada orden de entrada. `mt5_report.parse_report`
ahora extrae esos niveles y `_build_trades` usa el comentario `sl`/`tp` del deal
de salida para enlazarlo con la entrada correcta; si esa evidencia no existe,
conserva el fallback FIFO anterior. En el reporte real
`20260914_165719_908377`, el ticket 2 queda 21:27:18→21:45:34 con +75,28 y el
ticket 3 queda 21:28:01→21:29:48 con -17,03.

Este arreglo necesita dos piezas al portarlo al agente: el lector compartido
`portfolio_manager/mt5_report.py` y los nuevos pisos de
`manager_node_runtime/live_audit.py`. Cambiar solo el motor de referencia del
manager no altera la auditoría que ejecuta el nodo broker.

## Una posición real abierta no es una operación ausente (2026-10-01)

Las filas AMZN y WFC de `auditor_01.10.2026_v2.xlsx` mostraban `SIN REAL` aunque
el HTML real contenía los tickets 760842306 y 759105632. Ambos se habían abierto
dentro de la tolerancia y seguían abiertos al final del periodo; el tester los
cerró artificialmente al terminar su rango. El manager ya encontraba esas
posiciones, pero las dejaba dentro del contador `missing_real_trades`.

El contrato distingue ahora cuatro estados por operación: cerrada correcta,
real abierta, desviación y sin real. Una posición abierta alineada:

- incrementa `matched_trades` y `open_real_trades`, nunca
  `missing_real_trades`;
- se consume una sola vez, igual que un cierre real;
- valida apertura, precio y volumen contra el lote real configurado;
- no inventa cierre ni PnL: ambos quedan explícitamente pendientes;
- puede ser desviación si el precio o el volumen observable incumplen su límite.

La página la rotula `REAL ABIERTA`, ofrece filtro propio y no la incluye en
`Problemas` mientras los límites observables se cumplan. El nodo RoboForex ya
publica `open_positions_at_period_end`; por tanto, este cambio vive en el
manager y puede reanalizar la materia prima guardada sin repetir Strategy Tester.

## Un basename puede identificar varias copias idénticas del mismo set (2026-10-03)

La auditoría AXI `20261003_130834_877490` del portafolio #106 falló después de
extraer la cuenta real con «No se encontró el set del portafolio» para
`ETHUSD.sa_H4_Client_sets_Nio_M30_Client_e333ccb6_g002_s004_v002.set`. El set
no faltaba: el miembro guardado conservaba solo el basename y había dos copias,
procedentes de `run_20260818_013024` y `run_20260818_023204`, con el mismo SHA-256
`d5358ddf...e1515b`. `_resolve_set` exigía exactamente una coincidencia y
presentaba cualquier duplicado como ausencia.

El resolver acepta ahora varias coincidencias solo cuando sus bytes son
idénticos y elige la primera ruta en orden estable. Si los contenidos difieren,
falla con un error explícito de ambigüedad en vez de ejecutar una estrategia
arbitraria. La regla está en `live_audit_sets.py`, consumida por la referencia
del manager y, de forma imprescindible, por
`F:\TRADING\MT5_Autotester_agent_AXI\manager_node_runtime\live_audit.py`, que es
el proceso embebido que ejecuta la auditoría AXI. Hay pruebas tanto para el
duplicado idéntico como para el conflicto real.

## `initialize()` autoriza el login antes de que el terminal cambie de cuenta (2026-10-01)

La auditoría `20261001_005310_756706` (RoboForex, uso `audit-148-muon8rbd-1`,
portafolio #148 agresivo) extrajo bien la cuenta real —33 cierres y HTML
nativo— y murió después con «No se confirmó la cuenta tester en todo el pool:
MT5_4 … MT5_7 … MT5_8: confirmó el login 67188517».

El mensaje induce a error de dos maneras y conviene leerlo con cuidado:

- **El pool no eran tres terminales, eran diez.** `_verify_tester_terminals`
  solo enumera los que fallan. Siete confirmaron el login tester correctamente.
- **`67188517` no es una cuenta ajena ni un dato corrupto.** Es la cuenta final
  de restauración configurada para ese nodo, es decir, exactamente la que una
  auditoría anterior dejó guardada en esos terminales.

El Journal de los tres que fallaron da la causa sin ambigüedad:

```
00:54:37.424  '77049426': authorized on RoboForex-ECN
00:54:37.916  '67188517': terminal synchronized with RoboForex Ltd: 5 positions, 44 orders
00:54:39.647  '77049426': scanning network for access points
00:54:40.208  exit with code 0
```

MT5 **sí** autorizó la cuenta tester. Lo que devuelve `initialize()` es esa
autorización del servidor, no la cuenta activa del terminal. Los siete
terminales que pasaron ya tenían `77049426` guardada, así que no había nada que
conmutar; los tres que fallaron venían de una restauración previa. Por eso el
fallo es **intermitente y depende de la ejecución anterior**, no de la
configuración.

### Esperar no era el arreglo (corrección del mismo día)

La primera conclusión fue que se trataba de una carrera, como la ya documentada
para el historial de deals, y se añadió un sondeo de 30 s
(`tester_login_settle_seconds`). **Es falso y la prueba está en el Journal.** En
el pase `20261001_023955_464006`, con el sondeo ya cargado —el `.pyc` del agente
se recompiló—, MT5_2 registró:

```
02:40:46.649  started
02:40:47.099  '77049426': authorized on RoboForex-ECN
02:40:47.546  '67188517': terminal synchronized with RoboForex Ltd
02:41:19.793  exit with code 0
```

32,7 segundos entre la autorización y el cierre, contra los 2,8 de antes: el
sondeo corrió entero y la cuenta no cambió nunca. No hay carrera que ganar.

`initialize(login=...)` autentica las credenciales, pero **no obliga al terminal
a abandonar la cuenta que tiene guardada**. La llamada que conmuta la cuenta de
un terminal ya conectado es `login()`, y no se usaba en ninguna parte del
proyecto: todo el auditor dependía de los parámetros de `initialize`.

`_activate_account` hace ahora lo correcto: sondeo corto —`account_probe_seconds`,
2 s, solo para cubrir el arranque de `initialize`—, y si la cuenta no es la
pedida, `mt5.login(...)` explícito y entonces sí el plazo completo. El orden
importa: con el plazo largo antes de conmutar, un pool de diez terminales pagaba
hasta diez minutos antes de intentar lo único que funciona.

Se aplica en los dos sitios con el mismo patrón, no solo en el que falló:
`_verify_tester_terminals` y `_login_terminal`. El segundo descartaba en silencio
terminales válidos con «el terminal no confirmó el login» y podía agotar el pool
entero por la misma causa.

Si `login()` devuelve falso, el error lo dice —«MT5 no cambió a la cuenta
tester»— en vez de atribuirlo a la cuenta confirmada, que es un síntoma y no la
causa.

Coste de equivocarse aquí: un solo terminal perdido aborta el pool entero
**antes** de lanzar el Strategy Tester, después de haber abierto la cuenta real,
extraído el historial y copiado los sets. No degrada el resultado, lo destruye.

Portado a `G:\TRADING\MT5_Autotester_agent\manager_node_runtime\live_audit.py`
(rama `IC`), que es el proceso que ejecutó esta auditoría. `AXI` lo tiene
pendiente y la guarda
`test_the_tester_login_check_waits_for_the_switch_on_every_ported_fork` falla a
propósito hasta que el usuario porte el commit.

### Pero sí hay que esperar cuando la cuenta ya es la pedida (2026-10-31)

La sección de arriba dice que esperar no arreglaba nada, y es cierto **para su
caso**: allí la cuenta activa era otra y ningún plazo la iba a cambiar. Leído
sin el matiz, el criterio se convierte en «no esperes nunca», y eso tiene su
propio fallo.

El sondeo de cuentas `20261031_144830_417108` (RoboForex ECN, aviso de las
14:53:45) volvió con cuatro cuentas leídas y `67315100@RoboForex-ECN` sin leer
por «MT5 confirmó el login local, pero el terminal no está conectado al broker».
El Journal no registra un solo error:

```
14:49:36.842  Terminal   RoboForex MT5 Terminal x64 build 6230 started
14:49:37.700  Network    '67315100': authorized on RoboForex-ECN through United Kingdom
14:49:38.629  Network    '67315100': terminal synchronized: 0 positions, 15 orders, 90 symbols
14:49:38.852  Network    '67315100': scanning network for access points
14:49:41.801  Terminal   (arranca ya el terminal de la cuenta siguiente)
```

Autorizó y sincronizó, y 223 ms después abrió su barrido de puntos de acceso.
Mientras barre, `terminal_info().connected` vale `False`. Entre sincronizar y
pasar a la cuenta siguiente hay 3,2 s, frente a los ~10 s de las cuatro que sí
se leyeron: el fallo fue inmediato, antes de exportar nada. El reintento de las
14:58:48 leyó las cinco sin que nadie tocara nada, y esa vez el Journal no tiene
ni una línea de `scanning network for access points`.

La carrera estaba en dos sitios encadenados:

- `_activate_account` sondeaba `account_probe_seconds` —2 s— y, si el login
  coincidía, devolvía el `connected` que hubiera, también `False`.
- `_login_terminal` sólo miraba el login y el error de conmutación: tiraba ese
  dato.
- `_confirmed_account` comprobaba entonces `connected` **una vez y sin
  reintento**, y lanzaba el error del aviso.

`_active_account_settled` separa los dos casos y es lo único que cambió: si el
login activo no es el pedido, devuelve el sondeo corto tal cual —el orden de la
sección anterior se conserva intacto, no se paga el plazo largo en cada
terminal del pool antes del `login()`—; si ya es el pedido y lo único que falta
es la conexión, espera `tester_login_settle_seconds`. No hay nada que conmutar
ahí, así que esperar es lo único que puede salir bien.

Fijan el criterio `tests/live_audit/test_live_audit_terminal_connection.py`
—las dos mitades, incluida la de no esperar antes de conmutar— y el token
`def _active_account_settled` añadido a la guarda
`test_the_tester_login_check_waits_for_the_switch_on_every_ported_fork`.

### Faltaba la relectura de después (2026-11-01)

La sección anterior arregló la espera, pero no quien decide. `_login_terminal`
devuelve en cuanto el login coincide y **tira el `connected`** que trae
`_active_account_settled`; quien decide si la cuenta se lee es la comprobación
de después —`_confirmed_account` en el sondeo, el bloque de cabecera de
`_extract_real` en la auditoría—, y ésa seguía muestreando `terminal_info()`
**una sola vez**. Entre la espera y esa muestra cabe un barrido nuevo.

Pasó dos veces en el mismo turno de AXI, sobre cuentas distintas:

- Sondeo `20261101_155020_027664`: «Entrando en 10068103» a las 14:51:18 y el
  error a las 14:51:25. Siete segundos no caben en los 30 s de
  `tester_login_settle_seconds`, así que la espera **sí** había devuelto
  `connected=True`; el parpadeo llegó después. La tanda volvió con 4 de 5
  cuentas y, como `UNFINISHED_OUTCOMES` cuenta un sondeo parcial como fallido,
  gastó el cuarto intento de la cita del viernes y quedó «Reintentos agotados».
- Uso 109 (`audit-109-mvaqt8xd-1`), 15:28:28, misma frase. Pero sobre
  `60357303@Axi-US50-Live`, que ese mismo turno el sondeo había leído sin una
  queja, y que el reintento de las 15:33 leyó otra vez bien. No es una cuenta
  rota: es el mismo parpadeo en la otra mitad del código.

La pista de que no era la cuenta está en el cruce: el uso 108, que audita
precisamente `10068103`, completó a las 15:23:11.

Ahora las dos mitades **reasientan** en vez de muestrear. El sondeo lleva su
propio `_settled_connection`, de ocho líneas, por lo mismo que `_confirmed_account`
está copiado y no importado: `live_account_snapshot.py` se mantiene sin un solo
import del auditor para poder portarse idéntico. La auditoría reutiliza
`_settled_account`, que ya tenía, y le pasa lo que MT5 acaba de confirmar
—`str(info.login)` y `actual_server`— en vez de lo pedido, para que la espera no
se cuelgue por cómo esté escrito el mismo número.

Una cuenta que de verdad no conecta sigue fallando, sólo que 30 s más tarde; y
una cuenta que no es la pedida falla en el acto, porque ahí no hay nada que
esperar. Ambas cosas están fijadas en
`tests/live_audit/test_live_audit_terminal_connection.py`.

Portado a las cuatro copias (IC, AXI, RoboForex y Vantage), que eran idénticas
salvo fin de línea. Lo vigila la guarda nueva
`test_the_account_read_waits_out_the_access_point_scan_on_every_fork`, que es la
primera que mira también `live_account_snapshot.py`: para eso está
`fork_live_account_source`, porque el glob `live_audit*` no alcanza a ese
fichero y hasta ahora el sondeo no tenía paridad ninguna.

## El lote real configurado no llegaba a la comparación (2026-10-01)

Validación `auditor_01.10.2026_v1.xlsx` sobre la auditoría
`20261001_012810_063790` (RoboForex, uso 148, modo agresivo). El usuario anotó
23 de las 26 filas con «no se está teniendo en cuenta el volumen configurado
para real» y concluyó que el auditor no recogía los lotes manuales.

**Los lotes sí se recogían.** `real_account_lot` coincidía exactamente con las 15
entradas de `real_strategy_lots`, y el filtro de pertenencia
`(símbolo, lote real)` ya los usaba: todos los volúmenes reales de la hoja son el
lote configurado. Conviene decirlo porque la reacción natural —volver a
introducir los lotes— no habría cambiado nada.

Lo que los ignoraba era `_compare`, que nunca recibió el mapa:

- `volume_limit` se calculaba sobre `expected["volume"]`, el `StartLots` del
  tester. Con EURUSD a 0,08 en tester y 0,04 en real, y tolerancia del 1 %, el
  límite era 0,0008: imposible de cumplir. `volume` salió en las 22 desviaciones.
- El déficit adverso de PnL se medía entre PnL absolutos de tamaños distintos.
  Media posición da medio beneficio, así que «En contra ~50 %» era aritmética.

Ahora `_expected_real_volume` resuelve la expectativa —lote real configurado, y
el del tester si no hay— y el PnL del tester se escala por `lote_real /
lote_tester` antes de `_pnl_comparison`. Sin mapa configurado el comportamiento
es idéntico al anterior, y una EA que opera un lote distinto del configurado
sigue marcando `volume`: el chequeo no se debilita, se le da la referencia
correcta. El resultado persiste `volume_expected_real`, `volume_expected_source`,
`pnl_scale` y `tester_profit_scaled`, y la página los muestra; si no, la tabla
enseñaría 0,08 contra 0,04 y un porcentaje que el motor ya no usa para decidir.

Reproducido sobre las 26 operaciones de esa ejecución: **de 1 dentro de
tolerancia y 22 desviadas se pasa a 18 y 5.** Las cinco que quedan son reales
—T1 por PnL −19 % y T7, T10, T18 y T20 por cierres de 24 min a 22 h— y coinciden
con las que el usuario no objetó.

### Los símbolos con prefijo de broker se quedaban sin piso de precio

`adaptive_price_tolerance_floor` partía por el primer separador y se quedaba con
lo de delante. RoboForex cotiza `.DE40Cash`, `.USTECHCash` y `.JP225Cash`: la
raíz salía **vacía** y el símbolo no recibía ningún piso, ni siquiera el de
índices que `DE40Cash` sin punto sí recibe. La nota de 2026-09-03 hablaba de
«sufijos de broker separados por signos»; los prefijos nunca se contemplaron.

Se limpia el prefijo antes de partir y se añade la familia `nikkei` (5,0), que
tampoco existía: JP225 no empieza por ninguno de los prefijos de índice
conocidos. Las tres causas `open_price` de esa ejecución desaparecen, incluidas
las dos que el usuario había marcado como admisibles a mano.

### «SIN REAL» no puede significar «no existe»

Las filas 6 y 26 decían «No existe una real libre con el mismo símbolo y lado».
El usuario encontró los tickets `760842306` (AMZN) y `759105632` (WFC) en MT5 y
dedujo que el auditor había perdido datos. El informe nativo lo aclara: las dos
posiciones abrieron dentro del periodo y **cerraron el 28/09, fuera de él**. No
hay cierre que comparar, así que el veredicto era correcto y el motivo falso.

El dato ya estaba a mano: `opening_positions - closing_positions` es el espejo
exacto de la recuperación de aperturas anteriores que ya existía. Esas posiciones
se publican en `open_positions_at_period_end` con su `position_id`, y una fila
`missing` que coincide en símbolo, lado y apertura pasa a
`real_position_still_open_at_period_end`, con el ticket en el motivo para poder
abrirla en MT5. El veredicto no cambia: sigue siendo SIN REAL.

Portado a la copia `IC` de `G:\TRADING\MT5_Autotester_agent`, con dos guardas de
paridad: `test_the_real_lot_drives_volume_and_pnl_on_every_ported_fork` y
`test_broker_prefixed_symbols_keep_their_price_floor_on_every_ported_fork`. AXI
las falla a propósito hasta que el usuario porte el commit.

## El nodo ejecuta, el manager juzga (2026-10-01)

Hasta aquí el nodo hacía las dos cosas y el manager era un proxy literal:
`node_request(...)` seguido de `self._send_json(status, value)`. El motor
`mt5_manager/live_audit/live_audit_engine.py` solo lo importaba `mt5_manager/node/node.py`, el
nodo señuelo; nunca se ejecutaba. Lo que la pantalla mostraba era el veredicto
que ya venía calculado del agente.

Eso costaba dos cosas a diario:

- Cada regla había que portarla a mano a la copia de cada broker. Bastaba
  olvidar una para que ese agente auditase con otro criterio sin decirlo.
- **Cambiar una tolerancia exigía repetir la auditoría entera**: parar el
  pipeline, abrir terminales, reejecutar el Strategy Tester. Tres ejecuciones
  del 2026-10-01 murieron antes de comparar y el usuario nunca llegó a ver el
  efecto de los arreglos; exportó tres veces el mismo resultado viejo porque
  `last_result` se conserva cuando la ejecución siguiente falla.

Reparto nuevo:

| Dónde | Qué |
| --- | --- |
| Nodo | Pausar el pipeline, extraer el historial con la API MT5, ejecutar el Strategy Tester, exportar los informes nativos, restaurar las cuentas. Publica `last_payload`. |
| Manager | Filtro de pertenencia, puerta de History Quality, tolerancias, comparación y veredicto, en `mt5_manager/live_audit/live_audit_analysis.py`. |

`last_payload` lleva lo observado: `real_trades` **sin filtrar**, `tester_trades`,
`symbol_points`, `strategies`, `qualities`, `strategy_artifacts`, posiciones
abiertas al cerrar el periodo, y las dos cosas que solo el nodo sabe —
`selected_members` de la variante y las `volume_rules` de su broker.

`analyze(payload, perfil)` toma las tolerancias del **perfil vigente** y el
periodo, las cuentas y los informes del **payload**. Esa asimetría es
deliberada: se puede reanalizar con otro criterio, no con otro periodo. Cambiar
el periodo cambia lo que el Strategy Tester ejecutó, así que exige repetir la
auditoría; dejar que la configuración de hoy lo reescribiese daría un resultado
que dice auditar unas fechas sobre operaciones de otras.
`test_the_period_comes_from_the_execution_and_not_from_the_profile` lo fija.

Comprobado sobre `20261001_012810_063790`, sin abrir un solo terminal:

| Criterio | DENTRO | Desviadas |
| --- | --- | --- |
| Tolerancias actuales | 18 | 5 |
| Sin lotes reales configurados | 1 | 22 |
| Sin lotes reales, volumen al 60 % | 5 | 18 |

Detalles que no son obvios:

- El sondeo de la pantalla de configuración va cada dos segundos y solo pinta
  barra, estado y logs. `last_payload` son miles de operaciones, así que se
  elimina ahí y se sustituye por `has_payload`. Solo viaja entero a la página de
  resultado, que pide una auditoría concreta.
- La materia prima tampoco llega al navegador en esa página:
  `analyse_node_state` la sustituye por el veredicto y hace `pop`.
- **Un agente sin portar sigue funcionando.** Si no hay `last_payload`, el
  manager respeta su `last_result`. Por eso las guardas de paridad de las reglas
  de comparación siguen vigentes: AXI y cualquier copia sin portar todavía
  comparan por su cuenta y necesitan las reglas correctas. Se podrán retirar
  cuando las tres copias publiquen materia prima.
- El criterio vive en `live_audit_analysis.py` y no en `manager.py` también por
  una razón práctica: `manager.py` importa `cryptography` para las credenciales
  y en este workspace no está instalado, así que nada que se importe desde ahí
  es testeable. El handler es una envoltura de cinco líneas.
- Si el análisis falla, el resultado es `None` y se publica `analysis_error`. La
  página lo dice en vez de «todavía no hay una auditoría terminada», que sería
  falso cuando el nodo sí ejecutó.

## El pool del tester respeta el tope del nodo y no repite instalación (2026-10-05)

Medición del 2026-10-05 sobre la auditoría del portafolio #53: 16 sets, cinco
terminales, cinco backtests simultáneos de 01:31:31 a 01:33:20. El tester **sí
es paralelo**. Lo que es monoterminal por diseño —y ocupa los otros tres de los
cinco minutos— es conectar la cuenta real, bajar su HTML nativo, verificar el
login del tester y restaurar la cuenta final: la cuenta real es una.

Dos cosas estaban mal en `_tester_terminal_pool`, las dos invisibles mientras el
número de terminales coincidiera con el de workers:

- **Ignoraba `[Multiterminal] workers`.** El pipeline lo pasa a `run_tests` como
  `--max-workers` (`node_jobs_api.py`, `node_commands.py`); el auditor abría una
  terminal por set hasta agotar las del broker. Con `workers=5` y nueve
  terminales declaradas habría abierto nueve. Ahora `_multiterminal_worker_limit`
  lee esa sección: ausente o ilegible no inventa tope (manda el número de sets),
  `enabled=0` significa una sola terminal, y si no, el número configurado.
- **No deduplicaba por `mt5_path`.** Cuatro secciones apuntando a la misma
  instalación eran cuatro «workers» peleándose por una única instancia de MT5 y
  por su cuenta guardada. `_unique_terminal_paths` se queda con la primera, que
  tras la ordenación es la terminal ya validada para el tester.

Queda a propósito una asimetría: `_login_terminal` —cuenta real y verificación
del tester— sólo mira las terminales **habilitadas**, mientras que el pool las
ignora en cuanto hay más de un set, igual que la UI. Es lo que hizo que una
entrada marcada ICTRADING pero apuntando al terminal de RoboForex, la única
habilitada, devolviera `(-10003, "IPC initialize failed, Pipe server didn't
answer in 60 sec")` tras 60 segundos: el auditor intentó meter una cuenta de
CapitalPoint en un terminal de RoboForex. El error nombra la carpeta de la
instalación, que es lo que delató el caso.

## La restauración reintenta: el arranque con el INI es una carrera (2026-10-05)

Una auditoría del 2026-10-05 01:56 dejó `MT5_IC_2` sin restaurar y la siguiente
—idéntica— restauró las cinco terminales. El mensaje exacto no se pudo
recuperar: `state.json` guarda un solo resultado por uso y la ejecución buena
lo sobrescribió, `log_lines` se reinicia en cada ejecución, y los Journals de
MT5 viven bajo el perfil del usuario `test`, al que esta sesión no tiene
acceso. Los `main_journal_*.txt` que copia la auditoría cubren la fase del
tester, no la restauración, que es posterior.

Lo que sí se puede demostrar leyendo el código es que esa fase tiene dos
defectos, los dos intermitentes y los dos en el camino de una sola terminal:

- **`_close_terminal_pids_gracefully` no esperaba al cierre forzado.** Tras los
  30 s de WM_CLOSE llama a `taskkill /F`, que vuelve en cuanto pide la
  terminación, y devolvía el control enseguida. `_persist_terminal_account`
  consulta los procesos en la línea siguiente, veía el proceso todavía vivo y
  lanzaba «MT5 no se cerró limpiamente antes de guardar la cuenta final» sin
  haber intentado nada. Ahora espera hasta diez segundos a que Windows lo
  retire.
- **El arranque manual con el INI sigue compitiendo con el IPC de MT5.** Es el
  patrón que el 2026-09-14 dejó cuatro terminales de AXI en `(-10005, 'IPC
  timeout')`. De la reapertura se pudo quitar el arranque manual; de la primera
  fase no, porque `KeepPrivate=1` sólo entra por el INI de arranque. Como la
  operación se verifica sola y es idempotente,
  `_persist_terminal_account_retrying` la repite una vez sobre la instalación
  ya cerrada. Un rechazo real falla los dos intentos y se reporta igual, con
  los dos errores por delante (`intento 1: …; intento 2: …`).

No está demostrado que alguno de los dos sea el fallo del 01:56; son los dos
defectos reales que hay en ese camino. Para la próxima: el error por terminal
vive en `terminal_restore[].error` del `state.json` del agente y lo pinta la
pantalla de resultado, así que conviene copiarlo antes de relanzar la
auditoría, porque la siguiente ejecución lo borra.

## La pestaña Análisis deriva sus curvas del veredicto (2026-10-10)

Cada uso con resultado ofrece `Análisis`, además de `Último resultado`. La nueva
pestaña no ejecuta otra auditoría ni pide la materia prima que el manager retira
antes de responder al navegador: deriva el PnL cerrado acumulado de
`comparison_detail.operation_comparisons`.

- La curva Demo contiene una vez cada operación tester de esas comparaciones.
- La curva Real global contiene las reales emparejadas y también
  `unmatched_real_operations`; omitir estas últimas falsearía la ganancia real.
- El desglose por estrategia atribuye cada operación real a la estrategia
  tester con la que el auditor la emparejó. Las reales sin pareja sólo pueden
  figurar en el global porque no hay base fiable para inventarles estrategia.
- El periodo se toma del resultado ya calculado. PnL y drawdown se calculan
  sobre las operaciones cerradas que dibuja cada curva; el drawdown repite el
  criterio de `_drawdown` del motor (equity desde cero, mayor caída pico-valle)
  y a lotes ejecutados coincide con el del veredicto. Comprobado con AXI #67:
  24,78 y 69,12 en los dos sitios.

Tres decisiones que no se ven en el código y cuesta volver a deducir:

- **Se agrupa por `strategy`, nunca por `strategy_set`.** El nombre del `.set`
  es la etiqueta legible, pero dos estrategias pueden compartirlo: agrupando por
  él se funden en una fila y desaparece la que peor reproduce. La identidad que
  usa el auditor —y la tabla por estrategia de la pantalla de resultado— es
  `strategy`.
- **El eje de tiempo es el periodo auditado, no la extensión de las
  operaciones.** Así las curvas de dos estrategias son comparables entre sí y
  con la global. Con la extensión, una auditoría de una sola operación ponía la
  demo en un extremo y la real en el otro por los segundos de diferencia entre
  sus cierres, que es cierto y a la vez ilegible.
- **Sin `operation_comparisons` la pantalla no se dibuja: se explica.** Una
  ejecución antigua daría curvas planas y PnL cero, que se lee como «la cuenta
  no ganó nada» en vez de «no hay con qué dibujarlo». Igual que la pantalla de
  resultado, un `analysis_error` del manager se enseña tal cual en vez de
  «todavía no hay auditoría», que sería falso cuando el nodo sí la ejecutó.

El botón se habilita con `last_result` **o** `has_payload`: el manager retira la
materia prima y sólo calcula el veredicto al abrir el detalle, así que el estado
de la pantalla de configuración puede traer una sola de las dos señales.

La página vive sólo en el manager (`live_audit_analysis.html/js/css`) y reutiliza
el endpoint del detalle. No requiere port del runtime ni reinicio del agente.

## La tabla de operaciones era asimétrica (2026-10-10)

El veredicto decía «1 tester · 3 reales» sin pareja, pero la tabla de la
pantalla de resultado **estaba indexada por operación del tester**: una real que
ningún resultado reclamó no podía salir en ella por construcción. Sólo vivía en
la sección «4 · REALES SIN PAREJA», más abajo. Visto en AXI, portafolio 67
(`audit-67-muzhv8jq-1`): 58 filas del tester y 3 reales huérfanas fuera.

Lo caro no era la tabla, era todo lo que colgaba de ella:

- Los filtros tenían «Sin real» y ningún simétrico, y «Problemas» no las contaba.
- El contador decía «58 FILAS» cuando los hechos auditados eran 61.
- La búsqueda por símbolo no las alcanzaba.
- **El CSV se las dejaba fuera**, así que uno se descargaba la auditoría
  creyéndola completa justo sin las operaciones que la cuenta hizo por su cuenta.

Ahora son filas de la misma tabla, con estado `extra` («REAL SIN TESTER»), su
filtro, dentro de «Problemas», en el contador y en el CSV. La sección 4 se
conserva como vista dedicada y dice dónde están las mismas filas.

Dos detalles al tocar esto:

- **El aviso de «resultado antiguo» mira sólo `operation_comparisons`.** Si
  mirase la lista combinada, una real huérfana en una ejecución sin trazabilidad
  por operación apagaría el aviso.
- Una real huérfana trae `reason` en singular, no `reasons`; y su `strategy` es
  el magic de la cuenta, no una estrategia del portafolio. Se etiqueta «Sin
  estrategia del tester» y el magic va aparte.

## Simulación de lotes en Análisis (2026-10-10)

«Lotes por estrategia» abre un diálogo con un lote demo y un lote real por
estrategia y reescala las curvas. Es **sólo de la vista**: no reanaliza, no
toca el detalle de operaciones ni los lotes con los que se auditó
(`real_strategy_lots`, que sí cambian el veredicto porque el manager reanaliza
con ellos). Aviso «SIMULACIÓN» visible y botón de restablecer.

**Dónde vive cambió el 2026-10-17** (ver «El escalado aplicado se guarda en el
uso» más abajo): estuvo en `localStorage` bajo `live-audit-lots:<nodo>:<uso>` y
ahora está en `view_lot_overrides` del perfil del uso.

Para qué sirve, con el caso que lo motivó: en AXI #67 la estrategia de BTCUSD
corrió **0,03 en el tester y 0,1 en la cuenta real**. El PnL demo era 22,85 € y
el real 101,79 €, que leído de frente parece una divergencia enorme de
comportamiento. Simulando la demo a 0,1 sube a **104,80 €**: casi todo el hueco
era el lote, no la estrategia.

- **Se reescala operación a operación**, `profit / volume * lote`, no con un
  factor único por estrategia. Si una estrategia operó varios volúmenes, el
  factor común daría un PnL que nunca existió. Por eso el grupo guarda
  `demoLots`/`realLots` —la lista de volúmenes observados— y no un lote solo.
- **Las reales sin pareja nunca se reescalan**: no pertenecen a ninguna
  estrategia del tester. Sumadas al global, intactas.
- **El drawdown hay que recalcularlo.** Con otro lote el del veredicto deja de
  valer. Al hacerlo se vuelve obligatorio recalcularlo también sin simulación,
  o el mismo número cambiaría de origen según el modo.
- El modelo es lineal: supone que el mismo precio se habría llenado con
  cualquier tamaño. No modela deslizamiento, margen ni stop out, y el diálogo lo
  dice. Lote 0 es válido y responde «¿y si no hubiera operado esto?».
- No confundirlo con «Lotes usados en la cuenta real» de la pantalla de
  configuración, que **sí** cambia el veredicto porque el manager reanaliza con
  esos lotes (tolerancia de volumen y escalado de PnL).

## Qué se guarda y qué se pierde al desmarcar (2026-10-11)

Pregunta del usuario: ¿marcar otro portafolio me hace perder lo configurado y
su última auditoría? **No**, pero había una trampa cerca.

Lo que persiste, comprobado:

- **Los perfiles no se borran nunca al guardar.** La pantalla manda sólo los
  usos seleccionados, pero `_update_context` parte de *todos* los perfiles
  guardados y `update` sólo pisa los enviados: el servidor fusiona, no
  reemplaza. Un uso desmarcado conserva cuentas, periodo, tolerancias, lotes
  por estrategia y las dos contraseñas cifradas, que siguen descifrando.
- **Las auditorías viven en el agente y no se podan.** Una entrada por uso en
  `runtime/<nodo>/live_audits/state.json`, más una carpeta por ejecución. AXI
  guardaba cuatro usos, el más viejo del 13 de septiembre, con todas sus
  ejecuciones.
- Cada portafolio marcado crea un uso independiente: marcar otro no toca los
  que ya existen.

Lo que sí pierde algo:

- **Repetir una auditoría pisa el resultado anterior de ese uso.** Sólo se
  conserva el último. Los ficheros de las ejecuciones previas siguen en disco,
  pero `artifact_path` sólo sirve los del `audit_id` visible.
- **Desmarcar y volver a marcar creaba un uso nuevo en blanco** (arreglado).
  `newAuditId` mina siempre un identificador nuevo y la comprobación sólo
  miraba los *seleccionados*, así que el perfil viejo y su última auditoría
  quedaban huérfanos: en disco, pero invisibles para siempre. Ahora
  `savedAuditFor` recupera el uso guardado de **ese** portafolio.
  - La pertenencia la decide `portfolio_id` del perfil, **no** el texto del
    identificador: `audit-64-...` es cosmético y un perfil reasignado lo
    desmentiría.
  - Con varios huérfanos del mismo portafolio gana el más reciente, ordenando
    por la marca de tiempo en base 36 del identificador y el número de secuencia.
  - «Añadir otro uso» sigue creando uno nuevo a propósito: es su función.

## ¿La estrategia sigue haciendo lo de siempre? (2026-10-11)

La última tabla de Análisis compara lo que cada estrategia hizo en la demo
durante el periodo con su backtest guardado en la memoria UBS del agente.
`mt5_manager/live_audit/live_audit_degradation.py` tiene el criterio;
`GET /api/nodes/<nodo>/live-audits/<uso>/strategy-history` lo sirve.

**Es sólo del manager.** `/api/v1/portfolios` lo sirve el runtime bifurcado del
agente, así que por ahí habría hecho falta un port; pero el manager ya lee la
memoria UBS del agente directamente con `PortfolioSource` —`memory_sources` más
`connect_memory`, lo mismo que hace `portfolio_source_inventory`— y de ahí sale
`candidates.metrics_json`. Sin tocar los nodos.

Cuatro cosas que costó averiguar y no están en el código:

- **El histórico está a `StartLots=0,01`.** Comprobado leyendo los `.set`
  originales de AXI. El periodo auditado corre al lote del portafolio, así que
  todo se normaliza **por lote** (`beneficio / volumen`): el PnL crudo mediría
  el tamaño de la posición y no el comportamiento.
- **La dispersión sale del SQN.** La memoria no guarda la desviación por
  operación, pero `SQN = media / desviación * raíz(n)` la despeja. Sin ella el
  veredicto sería una opinión sobre dos medias sueltas.
- **Por eso el porcentaje a secas engaña.** En AXI #67, ETHUSD cayó un −171 %
  frente a su media y sale NORMAL: su SQN de 1,83 dice que siempre fue así de
  ruidosa. XAUUSD cayó un −97 %, menos en porcentaje, y sale AVISO porque su
  SQN de 8,91 la hacía muy estable. Un umbral sobre el porcentaje habría dado
  la alarma en la estrategia equivocada.
- **`raw_net_profit` antes que `net_profit`.** En algunos brokers `net_profit`
  viene normalizado por nocional (`net_profit_basis:
  axi_notional_normalization_ref1000`) y entonces no es dinero comparable con
  el de una cuenta. En AXI coinciden, pero no hay que confiarse.

Decisiones de producto, por si hay que moverlas: los umbrales son ±1σ (aviso) y
±2σ (degrada/mejor), y por debajo de 8 operaciones no se opina —no es un umbral
estadístico sino el punto donde el aviso deja de ser accionable—. Están en
constantes con nombre al principio del módulo.

La tabla **no** depende de la simulación de lotes: la comparación ya es por lote
y el tamaño que se hubiera operado no cambia el comportamiento medido. Va en su
propia petición y después de pintar las curvas, porque abre la base del agente y
esa puede estar bloqueada por una generación; si falla, la tabla lo dice y el
resto de la pantalla sigue en pie. Y es ruta aparte, no parte del detalle,
porque la pantalla de configuración sondea el detalle en bucle.

La presentación original decía «por lote» y enseñaba euros a un lote entero,
aunque el histórico se hubiera ejecutado a 0,01. Era matemáticamente equivalente
pero no permitía comprobar la escala a simple vista. La tabla enseña ahora la
media del periodo y la histórica **ambas a 0,01 lotes**, y declara que las dos
proceden del Strategy Tester. Si el periodo trae volúmenes distintos, cada
operación se normaliza por separado antes de promediar: sumar primero PnL y
volumen daba más peso a los cierres grandes que a los pequeños, incompatible con
la media por operación y el error estándar históricos.

El veredicto también expresa la acción prudente: mantener, vigilar, revisar o no
decidir aún. Los casos sin muestra, histórico o dispersión cuentan como «sin
conclusión» en la cabecera; nunca vuelven a quedar resumidos como «sin avisos».

## El escalado aplicado se guarda en el uso (2026-10-17)

La simulación de lotes vivía en `localStorage` del navegador y la portada leía
esa misma clave, así que la reconciliación era **por dispositivo**: en el
escritorio, con «Escalar demo al lote real» aplicado, la tarjeta de RoboForex
#148 daba Profit Test 174,64 € y 2 estrategias críticas; en el móvil, sin nada
aplicado, 335,00 € y 5 críticas, con los mismos datos y el mismo lado Real. El
usuario lo leyó como un error de la portada, y con razón: una misma auditoría
no puede contestar dos cosas según desde dónde se mire.

Ahora el escalado aplicado es `view_lot_overrides` en el perfil del uso:

- `GET`/`POST /api/nodes/<id>/live-audits/<uso>/view-lots`. Análisis lo lee al
  cargar y lo guarda al aplicar o restablecer; si el manager lo rechaza, la
  pantalla vuelve al anterior en vez de enseñar curvas que nadie más verá.
- La portada **no** pide nada extra: el perfil ya viaja en cada entrada de
  `/api/nodes/<id>/live-dashboard`.
- Dos formas, las mismas que antes: `$mode: autolot` —cada operación demo al
  lote que la cuenta real ejecutó— y un lote demo/real por estrategia. Lote 0
  sigue siendo válido.
- **No es normalización automática.** Los dos intentos que se rechazaron
  (`ai_context/live_dashboard_uses_analysis.md`) escalaban por su cuenta y
  escondían los `NO REPRODUCE` con comparación parcial. Aquí sigue decidiendo
  el usuario; lo único que cambió es dónde se guarda su decisión.
- Sigue sin ser `real_strategy_lots`: el nodo no recibe este campo
  —`run_payload` lo excluye— y no se reanaliza nada.
- La pantalla de configuración no manda el campo, así que guardar ahí lo
  conserva. Hay prueba de ello: era la forma silenciosa de perderlo.

## BTC y ETH de la cuenta AXI 10010194 se presentan a 0,01 (2026-10-21)

El informe nativo confirma que `10010194@Axi-US50-Demo` ejecuta BTCUSD y
ETHUSD a 0,10. El perfil de auditoría también guarda esos dos lotes reales a
0,10; por tanto el auditor no estaba forzando la ejecución real a 0,01. Lo que
sí hace su comparación histórica es llevar cada cierre a la base 0,01 del
Strategy Tester. La tarjeta de cuentas reales aplica ahora esa misma regla sólo
a esos dos símbolos de esa cuenta: multiplica comisión, swap y beneficio de
cada cierre por `0,01 / volumen ejecutado` antes de construir la serie.

No se altera el volumen observado, el saldo, la equidad, el número de cierres,
otros símbolos ni otras cuentas. Sobre el informe completo del sondeo del
2026-10-21, la medida cambia octubre de 173,55 a 69,825 EUR, septiembre de
68,42 a 26,201 EUR y el 20 de octubre de -14,16 a -1,416 EUR. Es una
normalización de presentación e histórico; no cambia cómo opera el EA.

El archivo persistente lleva una versión de normalización. Al desplegar este
criterio, la captura completa visible se ingiere de nuevo una sola vez; si sólo
hubiera una captura parcial, la siguiente cita pide toda la vida de la cuenta
antes de marcar la versión, para no mezclar meses a dos escalas.

El `attempts=2` visto ese día tampoco prueba un error del primer intento: el
contador registra lanzamientos del turno, incluidos los manuales. En AXI había
dos directorios completos, `20261021_011450_162145` y
`20261021_011604_350654`, ambos con los cuatro HTML y sus PNG. El segundo empezó
unos treinta segundos después de que el primero terminara; el estado final sólo
conserva la última captura. Sin los logs anteriores al reinicio no se puede
atribuir quién hizo el segundo clic, pero la evidencia descarta que faltara el
resultado del primer sondeo.

### La otra mitad de esa normalización llegó tarde (2026-10-23)

La serie real se llevó a 0,01 el 21 de octubre, pero **la media del backtest se
siguió midiendo a 0,10**: la tarjeta comparaba una cuenta presentada a una
escala contra una promesa medida a otra. Lo levantó el usuario mirando su
tarjeta: «esta cuenta en BTC y Ethereum usaba el lote definido en el auditor,
que era 0,01».

Y había un segundo error encima, independiente del lote. El #67 es un
**bundle**: «A/M/C | Base Moderado | 4 sets» son cuatro estrategias en **doce
filas**, una por variante. La auditoría mide la variante del uso —sus
`selected_members` son los cuatro agresivos— pero `live_account_expectation`
recorría las doce. Cada estrategia contaba tres veces.

Medido el 2026-10-23 sobre la memoria de AXI, media de octubre:

| Qué se mide | Media de octubre | DD media |
| --- | --- | --- |
| Las 12 filas, lotes del perfil (lo que se enseñaba) | 86,27 € | 62,07 € |
| Sólo `aggressive`, lotes del perfil | 28,76 € | 20,69 € |
| Sólo `aggressive`, BTC y ETH a la base 0,01 | **24,05 €** | **6,02 €** |

Septiembre pasa de 93,48 € a 13,09 €, y con eso el mes deja de parecer un
fracaso: la cuenta hizo 26,20 €, el doble de lo prometido.

Dos piezas, cada una donde ya vivía su mitad:

- `live_account_expectation.audited_members` filtra por `variant_key`, igual que
  `live_audit_lineage.member_strategies` y por la misma razón. Sin
  `variant_key` no hay variantes que separar —una mejora guarda la fila
  entera—, así que se miden todas. La variante entra en `signature`: es lo
  primero que cambia la media.
- `live_account_report.base_lots` traduce el mapa de normalización a lotes por
  candidato, y `live_account_ingest._measured_lots` los pone **por encima** de
  `real_strategy_lots`. Vive junto a `normalized_deal` a propósito: son las dos
  mitades de la misma comparación y separarlas es exactamente lo que falló.

De los nueve usos en real sólo cambia el #67; los otros ocho guardan
`variant_key` vacío y ninguna de sus cuentas normaliza símbolos. Comprobado uno
a uno: su media de octubre sale idéntica a la guardada.

La media no se repinta sola al desplegar: `EXPECTATION_MAX_AGE_HOURS` la
recalcula como mucho una vez al día, y la firma nueva la fuerza en esa vuelta.

#### Y no se repintó: la edad se traga el criterio nuevo (2026-10-23)

El arreglo de arriba se desplegó y la tarjeta siguió enseñando 86,27 €, con un
sondeo manual de por medio que no cambió nada. El sondeo no tenía nada que ver:
`refresh_expectations` corre en **cada vuelta** del vigilante, y quien la paró
fue `_needs_rebuild`. La media guardada era de 18,0 horas antes y el umbral son
24, así que ni se miraba la firma —calcularla exige abrir la memoria del
agente, que es justo lo que la edad evita—. Habría esperado hasta la
medianoche.

Por eso la media lleva ahora `criterion`, con el mismo gesto que
`live_account_report.NORMALIZATION_VERSION` hace con la serie real: lo guardado
con otro criterio se vuelve a medir en la vuelta siguiente, sin esperar al
reloj. La edad sigue decidiendo cada cuánto se comprueba la firma; el criterio
decide si lo guardado todavía vale.

Se sube `CRITERION_VERSION` al cambiar **qué** se mide. Las nueve medias
guardadas se recalculan una vez en la primera vuelta tras el despliegue: ocho
salen idénticas —comprobado una a una— y sólo cambia el #67.

### El informe trae fechas de fuera de la ventana y se contaban dos veces (2026-10-23)

Lo levantó el usuario: «octubre dice 140 de beneficio, ¿no dijimos que las
cryptos contaban por 0,01?». La normalización estaba bien —noviembre de 2025,
agosto y septiembre cuadran al céntimo con el informe escalado—. Lo que estaba
mal era octubre, y por otra cosa.

`LiveAccountArchive._kept` poda **exactamente el periodo pedido** y conserva el
resto; lo que entraba era el informe **entero**. Y el informe nativo no se
limita a lo pedido: MT5 lo arma por posición, así que una abierta antes de la
ventana imprime su cierre con la fecha de fuera. El sondeo del 2026-10-21 pidió
del 17 al 21 y su informe traía un cierre del **15**: ese día no se podaba y el
cierre se añadía encima del que ya estaba desde la lectura de toda la vida.

Medido contra las cuatro cuentas de AXI, comparando lo guardado con el informe
completo del 2026-10-21 hasta el día 20:

| Cuenta | Guardados | Informe | De más |
| --- | --- | --- | --- |
| 10010194@Axi-US50-Demo | 361 | 360 | +66,30 € (15-10 16:54:43) |
| 10068103@Axi-US50-Demo | 23 | 22 | −1,40 € (el mismo instante) |
| 60082017@Axi-US50-Live | 333 | 330 | +101,43 € |
| 60357303@Axi-US50-Live | 663 | 672 | — |

Octubre de 10010194 eran 140,53 € guardados contra 74,23 € reales: 66,30 € de
un USDJPY duplicado. No tenía nada que ver con BTC ni con ETH.

`_inside` recorta el informe al periodo pedido, que es lo que hace que las dos
mitades sean complementarias: lo guardado de fuera más lo leído de dentro. La
otra opción —ensanchar la poda hasta la fecha más vieja del informe— perdería
el resto de ese día: el informe sólo traía de él la operación que la ventana
rozó. Sin periodo no se recorta: una lectura de toda la vida manda sobre todo.

**Y lo guardado se repara solo.** `SERIES_VERSION` la lleva **toda** cuenta,
normalice o no: antes la versión existía sólo para las del mapa de lotes, así
que `_period` nunca habría pedido toda la vida de las demás y sus duplicados se
habrían quedado hasta que alguien borrase el fichero a mano. Con la versión
nueva, el primer sondeo tras el despliegue relee la vida entera de cada cuenta,
una sola vez.

## La tarjeta conserva el último día cerrado (2026-10-27)

La fila diaria de las cuentas reales y su total muestran **ayer**, no hoy. El
sondeo nocturno se ejecuta poco después de medianoche: enseñar el día actual
dejaba los datos recién recogidos visibles apenas una hora y sustituía el resto
de la jornada por ceros. El backend toma el día UTC anterior, igual que la serie
que archiva, y la interfaz lo rotula explícitamente como «Ayer». El mes actual
y el mes anterior no cambian.

## Una reserva remota nula rompía la primera cuenta del sondeo (2026-10-30)

Los sondeos simultáneos de AXI y RoboForex devolvieron el mismo error crudo en
su primera cuenta: `argument 4: TypeError: 'NoneType' object cannot be
interpreted as an integer`. Las cuentas siguientes y la restauración final
terminaron correctamente. No era login ni broker: `VirtualAllocEx` devolvió
nulo al preparar el rectángulo de la pestaña History y `_select_history_tab`
pasó ese nulo como cuarto argumento de `SendMessageW`.

Toda reserva remota de `mt5_native_history_report.py` pasa ahora por
`_remote_allocation`. Un resultado nulo se convierte en
`NativeHistoryReportError` antes de llamar a Win32; cubre tanto la selección
inicial de History como la restauración de pestaña y la escritura de buffers.
El cambio vive también en `manager_node_runtime/` de IC, AXI, RoboForex y
Vantage; FUTURE queda omitido mientras siga congelado.
