# AI context

Contexto persistente para agentes que trabajan en `MT5_Autotester_agent_manager`.
Recoge las trampas que ni el grafo ni `rg` pueden mostrar, porque no están en el
código de este repositorio.

**Este índice está completo y hay una prueba que lo exige**
(`tests/repository/test_ai_context_index.py`). Al añadir una nota, añadir aquí su línea;
`python -m tools.ai_context_index` dice cuáles faltan. Un índice a medias es
peor que ninguno: quien lo lea creerá que ya ha visto lo que hay.

`AGENTS.md`, en la raíz, contiene el flujo obligatorio de trabajo y verificación.

- `carteras_comerciales.md`: atribución de posiciones a portafolios de distintos agentes por el comentario de apertura.
- `deuda_tecnica.md`: problemas diagnosticados que se dejan sin arreglar a
  propósito, con su causa, el arreglo propuesto y los checkouts que toca.

## El nodo y sus copias bifurcadas

- `node_runtime_is_forked_per_agent.md`: por qué `mt5_manager/node/node.py` y
  `manager_node_runtime/node.py` de cada agente han divergido y cómo portar un
  endpoint nuevo sin romper ninguna de las dos copias.
- `future_branch_frozen.md`: FUTURE está congelado desde el 2026-10-21; no se
  edita, porta, configura ni reinicia hasta autorización explícita del usuario.
- `ficheros_identicos_al_runtime_de_ic.md`: los dos ficheros del protocolo de
  lotes guiados que no admiten ni un import nuevo, y qué implica al refactorizar.
- `guided_batches.md`: lotes Discovery preparados desde el laboratorio y
  ejecutados por el pipeline real, sin relajar criterios.
- `portfolio_write_needs_the_node.md`: por qué el manager no puede escribir la
  memoria de un agente que ve por red o por un bind mount de Docker («disk I/O
  error» del modo WAL) y cómo se delega esa escritura al nodo.
- `manager_snapshot_after_node_writes.md`: por qué el manager lee la memoria del
  nodo por copia y por qué toda escritura confirmada por el nodo tiene que
  invalidarla, o la pantalla sigue enseñando el estado anterior.
- `repair_request_async.md`: el manager contesta al `POST .../repair` antes de
  que la reparación termine; qué garantiza esa respuesta y qué no.
- `symbol_sync_cards.md`: sincronización de símbolos desde las tarjetas de nodo,
  con su proxy HTTP y la conexión real.
- `ubs_agent_cli_split_breaks_option_sniffing.md`: `ubs_agent.py` es una fachada
  sin literales `--opción`, así que el nodo pedía la memoria UBS legacy y daba
  por ausente el sondeo de historial; el criterio único que lo sustituye.

## Portafolio UBS: núcleo compartido y ámbitos

- `portfolio_ubs_parity.md`: separación de aplicaciones y reglas del núcleo estable compartido entre UBS completo y UBS mensual.
- `cross_scope_parity.md`: qué comparten de verdad UBS completo, UBS mensual y
  Grid, y qué corrección tiene que entrar por los tres a la vez.
- `monthly_portfolio_frozen.md`: congelación temporal del Portafolio UBS mensual;
  no modificarlo salvo petición explícita y mantener deshabilitada su generación.
- `grid_portfolio_scope.md`: el ámbito `grid` se persiste como tal y nunca se
  convierte implícitamente a `full_history`.
- `portfolio_alias.md`: el alias es una etiqueta humana opcional y no sustituye
  a `portfolios.id` ni al nombre resuelto.

## Generación, búsqueda y selección

- `reproducible_generation.md`: contrato del reintento cuando MT5 termina sin
  informe y de la semilla reproducible desde el manager hasta los agentes activos.
- `motor_v3_tope_de_activas.md`: la búsqueda local se saltaba el tope de
  estrategias activas y tiraba intentos válidos; qué enciende `engine_v3`, a
  qué caminos llega y por qué no reescribe nada ya guardado.
- `full_history_experimental_candidate_search.md`: `experimental_full_search`,
  la ruta opt-in de Portafolio UBS completo y su torneo por rondas.
- `monthly_experimental_candidate_search.md`: la variante mensual de esa
  búsqueda; por defecto el mensual conserva su ruta UBS actual.
- `experimental_full_search_shrinks_to_survivors.md`: el caso real (2026-09-07)
  en que la composición se encogió a los supervivientes del torneo.
- `ubs_generation_repeated_tournaments.md`: por qué el antirrelleno repetía
  torneos y multiplicaba las horas de una generación (2026-09-06).
- `portfolio_saved_base_improvement.md`: contrato de «Mejorar base», bloqueo de
  originales, puertas de diversificación/Final Tick 6M, separación full/mensual
  y reutilización del verbo transaccional del nodo.
- `portfolio_improvement_recovers_stage_reports.md`: un veredicto que cambia no
  puede borrar el portafolio original (2026-09-17).
- `portfolio_improvement_review_20260905.md`: revisión de «Mejorar base» en UBS
  normal, y que «portafolio» a secas significa UBS completo.
- `portfolio_repair_after_exclusion.md`: contrato de «Arreglar» una variante
  con estrategias excluidas, conservación de las restantes y guardado como un
  portafolio nuevo sin cambiar el protocolo del nodo.
- `patrimonio.md`: la pantalla de patrimonio —el saldo de todas las cuentas mes
  a mes, lo ingresado y lo retirado—, por qué los apuntes de saldo del informe
  nativo son la única fuente posible y por qué la pantalla se calla hasta que
  el sondeo relee cada cuenta entera.
- `cuenta_alternativa_del_sondeo.md`: el icono de configuración de cada tarjeta
  de «Cuentas en real», que guarda otra cuenta y el agente con el que leerla;
  por qué el perfil no se toca, por qué lo leído se archiva bajo la tarjeta y
  no bajo quien lo leyó, y por qué el patrimonio lo hereda sin tocar nada.
- `portfolio_active_strategies_filter.md`: la casilla heredable que limita
  creación, mejora y arreglo a estrategias de los usos `live_trading` del mismo
  broker, y por qué prevalece sobre «Excluir sets usados».
- `portfolio_job_bell_notices.md`: por qué la campana y el aviso del escritorio
  anuncian también el final de una generación, un arreglo o una mejora, y por
  qué esto sí lo ejecuta el manager.

## Riesgo, margen y ejecución

- `axi_margin_files_from_the_agent.md`: qué ficheros del proyecto del agente lee
  el margen AXI, qué campo está en divisa de cuenta y por qué `skipped_symbols`
  bloquea el respaldo por grupo.
- `portfolio_broker_min_lot_vs_margin_profile.md`: el lote mínimo pertenece al
  broker y no al perfil de margen, aunque la interfaz dejara elegirlo.
- `portfolio_execution_rounding_dd.md`: caso límite en el que convertir las
  unidades optimizadas a steps ejecutables reduce una cobertura y eleva el DD
  combinado por encima del límite.
- `estrategias_compartidas_entre_portafolios.md`: qué cuenta como la misma
  estrategia en dos carteras, por qué excluirla en una la excluye en todas las
  del bróker y dónde se guarda el portafolio que lo decidió.
- `detalle_linea_activa_del_auditor.md`: verde y amarillo en el detalle UBS
  frente al portafolio de su línea que opera el auditor, y el lote anterior.
- `probador.md`: la pantalla de estrategias apartadas con «Probar» y su
  exportación con el nombre de la estrategia en `EA_Comment`.
- `no_usar_excluidas_ni_familiares.md`: la casilla de Crear, Mejorar y
  Arreglar que saca del pool lo excluido en el bróker, sus copias y sus hermanos
  de semilla.
- `seeds_aceptadas_en_el_pool_ubs.md`: la casilla que añade al pool de Crear,
  Mejorar y Arreglar las seeds del bróker aceptadas en Final Tick 6M, con el
  criterio de Experimenta Prop.
- `exclusion_verdict.md`: excluir con veredicto —degradación— y por qué OHLC no
  es lo mismo que every tick.

## Inventario, símbolos e informes

- `axi_portfolio_symbol_display.md`: la memoria AXI mezcla candidatos de dos
  épocas y sólo algunos símbolos son ejecutables hoy.
- `portfolio_symbol_disable.md`: deshabilitar símbolos desde «Sets disponibles
  por símbolo» en UBS normal.
- `portfolio_member_reports.md`: abrir el informe de una estrategia guardada sin
  `os.startfile` en el proceso del manager, y el histórico OHLC que leen
  «Detalle / estrategia» y «Detalle / portafolio» —qué informes son, por qué no
  vale el tramo continuo y cómo se cuentan el mensual y los valles—.
- `set_file_name_is_not_an_identity.md`: dos runs reutilizan el nombre entero
  de un `.set` para estrategias con otros parámetros, así que comparar por
  nombre pierde sets que nadie excluyó; y por qué la tarjeta del pool prop
  tiene que descartar los grids igual que el pool ejecutable.
- `portfolio_cross_broker_correlation.md`: `/correlation.html`, la comparación de
  correlación entre portafolios guardados de distintos brokers.
- `portfolio_import.md`: reimportar un portafolio exportado meses después, con
  la memoria ya cambiada.
- `manual_check_new_strategies.md`: el botón «Comprobación manual», qué
  cuenta como estrategia nueva, las dos ejecuciones del tester (OHLC y tick a
  tick), las imágenes que viajan con el informe, el `UseEveryTick` que llevan
  sus sets, la pestaña de análisis que compara los dos informes y quién avisa
  al terminar.
- `manual_runner_needs_the_broker_universe.md`: por qué el histórico OHLC manual
  y la comprobación manual tienen que mandar `--symbol-universe` con los
  sufijos, y qué pasaba sin él (`ForceSymbol: XAUUSD -> XAUUSD.r` en Vantage);
  y por qué además necesitan el mapa por defecto del broker (`USTEC.sa` en AXI).

## Auditoría de cuenta real

- `live_account_audit_mvp.md`: la primera fase vive sólo en el manager; qué
  ofrece cada tarjeta de nodo.
- `live_account_autolot_month_lot.md`: por qué la media del backtest de una
  cuenta con autolote se mide al lote de **cada mes** y no al declarado, de
  dónde sale ese lote y qué cambió en las cuatro carteras reales.
- `live_audit_cuenta_real_mt4.md`: en una cartera manual, las estrategias
  marcadas leen sus reales de una cuenta MT4 aparte (`mt4_strategies`); el resto
  sigue en la cuenta del uso y el tester en MT5. Contrato, cómo se juntan sin
  cruzar cuentas y el lector del Statement.
- `mt4_de_axi_no_tiene_pestanas_estandar.md`: el MT4 de Axi dibuja las pestañas
  del Terminal en un control MFC propio y su menú sólo abre si el clic declara
  el botón; el mapa de paneles y cómo volver a medirlo.
- `live_account_empty_report.md`: un informe nativo sin historial se publicaba
  como bueno y el merge podaba con él la ventana sondeada; las dos guardas, los
  dos casos medidos y por qué uno se reparó solo y el otro no.
- `ictrading_run_86_audit_20260730.md`: auditoría del run 86 de ICTrading, con
  la memoria y los números concretos que se usaron.
- `invalid_stops_agent_results.md`: `no_trades` con stops inválidos en el run 445
  de ICTrading (2026-09-06).
- `live_audit_runner_dirs_after_split.md`: «MT5 no generó el reporte de…» con el
  tester en verde, porque partir `run_tests.py` dejó al lanzador parcheando sólo
  la fachada.
- `live_audit_pairing_20261004.md`: por qué el auditor emparejaba mal los
  cierres reales, la banda de lote que sustituye al lote exacto y el reparto
  global que sustituye al codicioso por operación.
- `live_audit_pair_sheet.md`: el Excel que corrige los enlaces ya hechos, por
  qué el ticket vacío es una decisión y no un dato que falte, y dónde está la
  plantilla que se entrega.
- `live_audit_pairing_20261023.md`: la huella SL/TP era un sí/no y el lote
  simulado del autolote decidía el reparto, la real que abrió antes de la
  ventana que acabó siendo pareja, y dónde está la frontera de lo que el Excel
  puede cambiar.
- `live_audit_pairing_20261026.md`: la huella SL/TP le ganaba a 24 horas de
  distancia y cruzaba las filas dentro de la estrategia que el comentario ya
  había autorizado; el tiempo pasa delante y la huella queda de desempate.
- `live_audit_reproduction_verdict.md`: el censo de las 53 filas que demostró
  que 24 de los 26 avisos no eran déficits, los cinco falsos «MEJOR QUE EL
  TESTER» de cuentas que no ejecutaron nada, y por qué promediar el porcentaje
  en los dos sentidos empeoraba la pantalla.
- `live_audit_sets_every_tick.md`: por qué todo set que la auditoría manda al
  tester sale con `UseEveryTick=true`, dónde se marca en cada copia del agente
  y qué cuesta en tiempo de corrida.
- `live_audit_excluded_strategies.md`: fecha visible de cuarentena UBS y corte
  por estrategia en las auditorías de AXI.
- `live_audit_manual_pairs.md`: el censo que encontró tres de cuatro filas «SIN
  REAL» con su real descartada por la banda de lote, y por qué la pareja que
  decide el usuario se mide con las mismas tolerancias en vez de darse por
  buena; también conserva como pareja el ticket correspondiente escrito en la
  propia fila del Excel, sin pedir la misma decisión dos veces. Y por qué la
  atribución sola no empareja una real que cerró antes de que el tester abriera.
- `live_audit_reviewed_unpaired_tester.md`: por qué una fila «SIN REAL» se
  valida una a una y no validando su estrategia entera, qué huella la
  identifica entre reanálisis y cómo se ejecutó la pantalla de verdad sin
  runtime de JavaScript.
- `live_audit_retired_profile_field.md`: quitar un campo del perfil es una
  migración de datos; si no, el cargador descarta el nodo entero en silencio
  y la portada amanece diciendo que no hay portafolios activos.
- `live_audit_comment_links.md`: una tabla de dos columnas enlaza las reales
  por el comentario de la orden en cualquier broker
  sin conjeturar ni teclear; por qué resuelve a la misma forma que el Excel en
  vez de abrir un camino propio, por qué manda sobre él y por qué hizo falta
  que el nodo publicara el comentario.
- `live_audit_comment_table_contradiction.md`: un comentario repetido con dos
  `.set` pisaba al primero en silencio; en el portafolio #186 llevó reales
  ajenas al importe Real de dos estrategias y dejó a otras dos «SIN REAL» con
  su real a 0 s delante y el motivo acusando a la tolerancia.
- `live_audit_native_report_comments.md`: el lector del HTML del terminal
  casaba el comentario por segundo de apertura y daba el de la última
  transacción a todas las posiciones de ese segundo; ahora casa por la columna
  «Orden», y la copia de cada agente tiene que ser idéntica. El manager relee
  ese HTML al analizar, así que corregir el lector corrige lo ya guardado.
- `live_audit_failed_retry_after_success.md`: un intento fallido después de
  una ejecución buena escondía sus ficheros (404 del nodo) y reabría la cita
  semanal ya cumplida; el cron relanzó tres veces un domingo sin mercado. El intento fallido
  borra su carpeta; borrar las buenas antiguas fue un error (ver la nota).
- `live_audit_manual_lot_change.md`: subir el lote de la cuenta real a mitad del
  periodo sin borrar el anterior; por qué la banda admite todos los lotes
  declarados y el veredicto sólo el vigente en la apertura.
- `live_audit_cross_account_symbol_aliases.md`: cuentas real y tester del mismo
  broker con símbolos distintos (`BTCUSD`/`BTCUSD.sa`) y canonización basada en
  el miembro del portfolio, sin adivinar sufijos.
- `live_audit_autolot.md`: importación del DD/riesgo por estrategia, saldo
  histórico del HTML nativo y lote dinámico por apertura, sólo en el manager.
- `live_audit_empty_history_20261024.md`: `history_deals_get` devolvió una caché
  vacía y la auditoría publicó «0 reales» con 50 operaciones en el HTML nativo;
  el lector del informe del terminal como red y por qué sólo salta con la API a
  cero.
- `lectura_nativa_sin_reintento.md`: tres auditorías muertas en el mismo minuto
  al exportar el HTML nativo; la ventana del terminal se miraba sin esperar, el
  reintento sólo cubría la memoria remota y un uso de una sola terminal no
  tiene dónde recuperarse.
- `agentes_se_cierran_las_terminales.md`: por qué la ventana no estaba: el
  agente de RoboForex cerraba la terminal del de Vantage, porque
  `_terminal_pids()` es de toda la máquina; la prueba con los dos Journals y el
  acotado por ruta de instalación.
- `live_audit_not_comparable_20261012.md`: un uso NO COMPARABLE se leía como
  COINCIDE; la caché de ticks incompleta de una terminal, la casilla del
  multiterminal y por qué `completed_at` no es la hora de la ejecución.
- `live_audit_manual_reports.md`: contrato de nombres y validación para sustituir
  reportes tester al 100 % sin relanzar MT5 ni alterar otras estrategias.
- `live_audit_manual_report_inheritance.md`: por qué esa corrección la guarda el
  manager y cuándo se reaplica sola a la ejecución siguiente.
- `live_audit_history_series.md`: el diario de auditorías del manager, la
  segunda tabla con toda la serie, la tabla «contra el histórico» ya
  acumulativa, y los dos candados de la herencia —genealogía del portafolio e
  identidad de la estrategia— que también mueven la ventana del cron.
- `live_account_monthly_chart.md`: el botón «Mes a mes» de cada tarjeta de la
  portada; por qué el tramo es la serie de la cuenta y no el `created_at` del
  portafolio, por qué el drawdown del tramo no es el máximo de los mensuales y
  qué pasa con los meses que no operaron.
- `live_account_real_lots_are_per_use.md`: por qué `real_strategy_lots` no se
  puede agrupar por cuenta; las claves `manual:N` son posicionales y dos
  carteras manuales sobre un mismo login se medían con los lotes de la otra.
- `live_portfolio_set_removal.md`: cambiar los sets de una cartera que opera en
  real se admite con confirmación, y el aviso no dice lo mismo al quitar que al
  añadir; qué se recoloca solo al hacerlo y qué no.
- `live_audit_full_period_empty_window.md`: por qué la larga de un uso creado el
  mismo día de la cita pedía `FromDate=ToDate` y MT5 contestaba «tester didn't
  start», leído como ocho «no se encontró ningún reporte».
- `live_audit_cron_and_bell.md`: el cron general de los portafolios activos y
  la hoja de estilos sin la cual la campana se abre fuera de la vista
- `cambio_de_divisa_del_sondeo.md`: por qué el cambio EUR/USD lo refresca cada
  sondeo desde el BCE y no la cotización del bróker, y por qué un fallo
  conserva el número viejo en vez de borrarlo.
- `dos_citas_un_sondeo.md`: el sondeo diario y la relectura del patrimonio
  comparten la tanda del agente pero no su registro, por qué una relectura
  incompleta gastaba los reintentos del diario y una completa daba su cita por
  cumplida, y qué significa `owner` en `__snapshot__`.
- `citas_de_cuentas_y_auditorias.md`: por qué el sondeo diario y la relectura
  del patrimonio esperan a que acabe una auditoría, y cómo se distingue el 409
  de «terminales ocupadas» de cualquier otro rechazo.
- `lanzar_sobre_la_recogida.md`: por qué un sondeo lanzado mientras el manager
  baja los informes del anterior devuelve 404 por cuenta, por qué preguntarle
  al agente no lo detecta y dónde está el candado que lo cierra.
- `deleted_portfolio_leaves_live_audit_profile.md`: por qué borrar una cartera
  debe retirar también todos sus usos de auditoría, credenciales y marca activa.
- `model4_watchdog_mata_su_propia_sincronizacion.md`: por qué fallaban las
  auditorías con «MT5 Model=4 volvió a bloquearse» —el watchdog matando la
  resincronización M1, o el almacén `.hcs` del agente de pruebas corrupto
  («bad container»)—, y dónde está la evidencia
  —sábado a las 23:00 con reintentos—, la campana de avisos, por qué el hilo
  vigila siempre pero sólo lanza con el interruptor, y el periodo que se
  engancha con el de la auditoría anterior. Incluye los dos fallos de la
  primera ejecución real (el periodo que nunca se encadenaba y los usos con
  autolote que no se archivaban) y por qué el suite no los veía.
- `web_push_avisos_en_cada_dispositivo.md`: por qué los avisos salían en una
  sola PC y nunca en el móvil, y el Web Push que los lleva a cada dispositivo
  con el navegador cerrado —sobre cifrado, clave VAPID, service worker y qué
  tiene que hacer el usuario una vez por dispositivo—.
- `live_dashboard_uses_analysis.md`: portada y Análisis comparten el mismo
  veredicto y simulación de lotes; el reinicio inicial sondea y recarga.
- `live_audit_reviewed_strategies.md`: la casilla «Validada» de Análisis saca
  una fila de Portafolios activos sin tocar su veredicto, y por qué la marca
  guarda el veredicto del momento en vez de un simple «sí». Incluye la casilla
  de la tabla del histórico y por qué es un campo aparte.
- `live_audit_degradation_alert.md`: el veredicto DEGRADA sale de Análisis a la
  tarjeta de la portada y al push; por qué se mide sobre el archivo y no sobre
  el nodo, por qué `AVISO` se cuenta pero no se anuncia y por qué una
  estrategia se anuncia una sola vez.
- `live_audit_degradation_evidence.md`: por qué cruzar −2 σ no basta para decir
  DEGRADA; los tramos consecutivos del propio backtest, el reparto entre las
  estrategias comparadas y la frontera que aguanta mirar cada semana. Incluye
  **cuánto detecta de verdad** cada regla, por qué se mira también la ventana
  reciente y por qué el ritmo de operaciones es la única señal rápida.
- `monthly_summary.md`: el resumen del mes cerrado que el cron del día 1 deja en
  la campana; qué mide y por qué (racha, drawdown inédito, cobertura que tapa
  al resto), por qué la unidad es la cuenta y no el portafolio, por qué se
  guarda el resultado y no la receta, y por qué el veredicto de reproducción se
  pide prestado al JavaScript en vez de portarse.

## Manager: interfaz y operación

- `manual_portfolio_upload.md`: creación de una cartera auditable desde una
  carpeta arbitraria de `.set`, inventario separado de UBS y progreso del histórico.
- `manual_history_overwrote_pool_reports.md`: el histórico OHLC de un portafolio
  manual sustituía el informe base de un candidato homónimo y dejaba sin base
  reconstruible a las carteras que lo usaban (2026-11-08).
- `manual_portfolio_files_survive_delete.md`: por qué borrar un portafolio
  manual dejaba sus `.set` huérfanos en el disco del agente, la regla estrecha
  que ahora los retira y el estado del port en cada copia.
- `ictrading_regression_button.md`: contrato de interfaz y proxy para ejecutar únicamente la prueba regresiva en ICTrading.
- `historical_cleanup_cards.md`: contrato del botón manual y de la limpieza
  automática de datos históricos al terminar cada run.
- `arranque_manager_y_agentes.md`: `scripts/start_manager.ps1` levanta el
  manager en Docker y abre los cuatro agentes desde el lado del equipo. Las
  rutas salen de `.env` y un agente cuyo nodo ya escucha no se abre otra vez.
- `manager_self_restart.md`: secuencia Git/Compose del botón de reinicio del
  manager, trabajador Docker auxiliar y persistencia del estado/log.
- `failed_to_fetch_es_una_excepcion_sin_respuesta.md`: el aviso «Failed to
  fetch» de la web es una excepción que escapó de una ruta y dejó la conexión
  sin respuesta —casi siempre un agente que no contesta dentro de su timeout—,
  la red de seguridad del despacho que la convierte en un 502 legible, y por
  qué un corte del sondeo ya no se enseña como error: el agente se desconecta
  a ratos y vuelve solo.
- `manager_bind_mount_stat_cost.md`: preguntar por un fichero del proyecto de
  un agente cuesta 3,4 ms desde el contenedor y 0,053 ms en el host; por qué
  «Portafolios activos» tardaba 24 s sólo en AXI, y cómo se diagnostica.
- `manager_https_desde_fuera.md`: los tres fallos encadenados al abrir el
  manager desde la calle —el puerto deja de hablar `http`, el certificado no
  incluye el nombre DDNS y las apps de Android ignoran las CA instaladas a
  mano—, y el proxy Caddy con certificado de Let's Encrypt que los cierra sin
  tocar el puerto 80, que en Windows tiene cogido el IP Helper.
- `login_del_manager.md`: la contraseña única del manager, cómo se pone, por qué
  publicado y sin contraseña está cerrado, qué rutas se ven sin sesión, por qué
  no está en Caddy y qué recibe ahora un `curl` al 8750.
- `experiment_million_lab.md`: laboratorio «Experimenta» —pool cruzado de los
  tres brokers en una cuenta, simulación a doce meses con recomposición de
  lotes, drawdown relativo a la equity y por qué vive en ficheros aparte.
- `experimenta_seeds_lab.md`: la misma pantalla con el pool hecho sólo de seeds
  aceptadas —qué hereda del laboratorio 1M y por eso no se duplica, por qué el
  cargador de seeds bajó de `prop/` a `experiment/` y qué obliga a que las dos
  páginas compartan JavaScript.
- `prop_experiment.md`: laboratorio aislado para evaluaciones prop; añade las
  seeds UBS con Final Tick 6M y las estrategias manuales al pool actual, aplica
  aparte el filtro de portafolios activos y registra lotes equivalentes, margen
  libre y resultados por tamaño de composición.
- `prop_experiment_rules.md`: lectura y actualización obligatorias para
  Experimenta Prop. Fija objetivos, campaña, margen, independencia de motores,
  comparación de resultados y fases de trabajo.
- `experiment_dev_remote_read.md`: cómo «Experimenta» lee AXI y RoboForex desde
  `dev`, que corre en Docker en la cuenta de ICTrading, sin abrir sus operaciones.
- `dev_branch_test_paths.md`: por qué en la rama `dev` la ruta del nodo ICTrading
  se fuerza al agente local sin quitar las demás tarjetas, y cómo se garantiza
  que el merge a `main` no toque las rutas de producción.

## Forma del código y verificación

- `layout_del_repositorio.md`: por qué el paquete no va bajo `src/`, los cuatro
  ficheros que parecen movibles de la raíz y rompen producción en silencio, y en
  qué estado quedó el reparto por dominios.
- `project_verification_contract.md`: puerta única de verificación, estabilidad
  de Git, lista cerrada de `import *` y formato obligatorio de entrega.
- `ubs_portfolio_package.md`: por qué las 6.800 líneas de `ubs_portfolio` son
  ahora un paquete ordenado por dependencia, y qué rompe al parchear el
  paquete en vez del módulo consumidor.
- `function_length_ratchet.md`: los dos techos de tamaño (60 líneas por
  función, 600 por fichero), sus trinquetes, y el banco diferencial contra
  `HEAD` para refactorizar lo que no tiene tests.
- `test_symbol_sync_intermitente.md`: por qué esa prueba falla a veces en el
  suite completo y pasa sola, y qué no hay que depurar por ello.

## Herramientas del equipo

- `codebase_memory_mcp_no_arranca.md`: el servidor MCP se queda en «connecting»
  sin dar error, y cómo se arregla.
- `codebase_memory_indice_a_medias.md`: tras mover ficheros en bloque,
  `mode: "full"` no reindexa y el grafo contesta con rutas viejas; se borra el
  proyecto.

---

Actualizar estos documentos cuando cambien invariantes, contratos de datos o decisiones arquitectónicas. No guardar secretos, tokens ni datos de producción.
