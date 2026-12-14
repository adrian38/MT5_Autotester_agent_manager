# Experimenta Prop: tres fuentes para aprobar evaluaciones

Pantalla aislada `/prop_experiment.html`. Su objetivo no es maximizar retorno
ni crear un portafolio UBS: busca una composición cuya simulación histórica
resuelva y apruebe el mayor número de evaluaciones consecutivas en el período,
con el menor tiempo de aprobación posible y respetando sus reglas y bankroll.

## Pool y brokers

- Lee ICTrading, AXI y RoboForex mediante el mismo `readonly_source` de
  Experimenta. Vantage se muestra, pero queda excluido por el valor estable
  `portfolio_broker == VANTAGE` tanto en la interfaz como en el backend.
- La fase 1 usa tres fuentes fijas: candidatas actuales que conservan las cuatro
  etapas aceptadas de `candidate_rows`, incluido Final Tick 6M; seeds UBS que
  tienen aceptada su fase UBS Final Tick 6M; y estrategias de portafolios
  manuales, que son la única excepción sin fases.
- En memorias que tienen la columna de veredicto, Final Tick 6M exige las dos
  condiciones: `status='accepted'` y `accepted=1`. Haber creado o terminado la
  fila de la fase no basta para entrar en el conteo ni en el pool.
- La fuente seed exige además `seed_final_tick_6m.status='accepted'` y
  `accepted=1`, con la misma huella `seed_mtime`/`seed_size` que el sondeo
  `seed_final_tick`. No significa «toda seed aceptada».
- La fuente manual recorre todos los portafolios marcados como manuales, no
  sólo los activos. Si el miembro sólo tiene el histórico OHLC manual completo,
  reutiliza `report_for_set` y `single_pass_report_path` para partir la curva.
- «Solo estrategias presentes en portafolios activos» no es una fuente: es un
  filtro transversal sobre la unión seleccionada. Resuelve los usos
  `live_trading` al iniciar cada cálculo y respeta la variante exacta del bundle.
- Los duplicados se resuelven por identidad lógica del nombre del set, con
  prioridad candidata → seed → manual; una fuente nunca sustituye la candidata.
- La cuarentena es un filtro transversal igual que «sólo activos»: se cruza por
  nombre exacto y por identidad lógica antes de deduplicar. Así una seed o una
  estrategia de portafolio manual no puede reintroducir un set excluido por
  degradación, OHLC, fallo en real o descarte manual. El origen informa cuántas
  filas retiró la cuarentena.
- Los símbolos deshabilitados se leen de los ajustes `full_history` de cada
  broker y se excluyen de sus tres fuentes antes de buscar la composición. La
  pantalla los muestra por broker y abre la misma gestión por símbolo de UBS:
  desde ahí se habilita o deshabilita el símbolo y se cambia el estado de cada
  set usando las rutas existentes de exclusión y reclasificación. La decisión
  nunca se comparte entre brokers.
- El resultado muestra el total utilizable por broker y su desglose entre
  generadas FT6M, seeds UBS FT6M y manuales. Es el pool final después de
  cuarentena, familias, deduplicación, credibilidad y cobertura OHLC de fase 1;
  los brokers seleccionados sin estrategias válidas aparecen con cero.
- Ese resumen no espera a que termine una búsqueda: al abrir la pantalla llama
  a `pool-inventory` para mostrar enseguida las admisiones por broker, sin abrir
  miles de informes. Cuenta fases, familias, símbolos deshabilitados, cuarentena
  y deduplicación. La fase 1 valida después credibilidad y cobertura OHLC;
  cambiar un filtro actualiza la vista previa sin guardar los ajustes.
- Los símbolos sin contrato The5ers configurado son excepciones de las
  familias. El inventario descuenta sus sets y muestra el total general, por
  familia, por broker y por símbolo debajo de los selectores. Candidatas, seeds
  y manuales se filtran antes de abrir sus informes. Este descarte previsto
  queda fuera del monitor de avisos y sigue separado de los fallos de valoración.

`PortfolioSource.saved_portfolios()` devuelve un estado con la lista dentro de
`portfolios`, no la lista directamente. El primer recorrido de portafolios
manuales iteró las claves de ese estado y falló al terminar las seeds con
`'str' object has no attribute 'get'`. El cargador manual consume desde entonces
la clave `portfolios`, y el doble de prueba reproduce la forma real del contrato.

## Simulación

### Motor V4 y tiempos de cada evaluación

V4 parte de su propia búsqueda y usa las esperas observadas y los ciclos
largos de los meses débiles para elegir qué incorporaciones y ajustes
merecen una simulación completa. El resultado de fase 1 ofrece tiempos desde
la activación, la primera entrada y las pausas, y describe el relevo tras
stop-out. Las horas son de calendario e incluyen los cierres de mercado.

`python -m tools.prop_v4_diagnose --help` explica cómo reproducir dos
carteras guardadas sin sustituir el resultado publicado. El diagnóstico
usa el inventario elegible del manager y conserva las unidades de ambos
puntos al comparar el apalancamiento histórico con el actualizado. Se
guardan por separado las cifras de los dos escenarios.

V4 lee opcionalmente `runtime/prop_v4_m1_origen.csv` al informar el
resultado. El CSV usa las columnas `origin,symbol,campaign_minute,close`.
La hora es la apertura de la vela M1 en el reloj de fase 1. Se usa el
cierre de la vela, una vez completo y entre dos eventos del mismo día.
El informe exige cotización de origen para cada posición abierta en un
minuto comparable. Conserva el FX del último evento y cuenta por separado
los minutos con datos parciales o ausentes. Los cruces son estimaciones
con la secuencia de operaciones de la campaña por eventos. El contraste
queda en fase 1 y las ejecuciones MT5 de fase 2 siguen siendo manuales.

### Motor V3 y objetivo editable

V3 obtiene sus propias anclas por mes y lote a partir de la campaña
completa. Mantiene alternativas por déficit mensual, meses más flojos,
rapidez y tasa de aprobación. Prueba incorporaciones, sustituciones y
cruces de varias estrategias a la vez. La clasificación final conserva
el criterio común y exige el mismo margen intradía simultáneo.

«Aprobaciones mínimas por mes» empieza en 15. La cifra elegida se usa para
puntuar las propuestas y decidir si la fase 1 se supera. Cada ejecución
guarda su mínimo, que se conserva al consultar o recomponer el resultado.
Los resultados guardados antes del cambio mantienen 15.

Comparación del 09-12-2026 con ocho estrategias de
`runtime/prop_bench/pool_current.pkl` por muestra, seleccionadas con
`Random(semilla).sample`. V2 y V3 se ejecutaron por separado con la misma
campaña OHLC y el objetivo de 15. Ambos obtuvieron cero meses en meta y
cero rechazos por margen en las dos muestras.

| Semilla | Motor | Aprobadas | Falladas | Mediana por mes | Días hasta aprobar (mediana) | Margen libre mínimo | Propuestas | Segundos |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | V2 | 24 | 16 | 2 | 13,5 | 88,29 € | 5.722 | 55,16 |
| 1 | V3 | 24 | 16 | 2 | 13,5 | 88,29 € | 10.048 | 116,58 |
| 2 | V2 | 44 | 16 | 3 | 9 | 12,44 € | 6.116 | 93,38 |
| 2 | V3 | 44 | 20 | 2,5 | 7 | 180,41 € | 8.462 | 139,61 |

La primera criba completa de V3 evaluó 107.313 composiciones. De ellas,
48.709 quedaron fuera por margen. V3 interrumpe ahora la simulación de
una propuesta en el primer rechazo de apertura o el primer margen libre
negativo fuera de tolerancia al seleccionar qué carteras expandir.
Si el refinamiento necesita el detalle mensual de una cartera excluida,
se vuelve a simular en la ventana completa.

La reproducción de la semilla 2, con 8.462 propuestas, pasó de 137,24 s
a 92,21 s tras quitar valoraciones duplicadas y cortar las simulaciones
inviables. Las aprobaciones, fallos, meses, mediana, margen y propuestas
coincidieron. El diferencial de 221 carteras del pool real conservó
los resultados y la auditoría completos al eliminar valoraciones repetidas.
El corte temprano descartó las 195 inviables de ese conjunto y dio
el mismo resultado para las 26 viables.

### Diagnóstico del mínimo mensual de V3

En el replay de la cartera de 85 aprobaciones, la única evaluación que
aprobó en julio de 2025 empezó el 30 de junio y terminó el 28 de julio,
tras 29 días y siete pausas diarias. En julio sólo se compró una evaluación
nueva por 52 €. La campaña completa tuvo cero días sin presupuesto.

El diagnóstico del 09-12-2026 mantuvo el pool OHLC de 2.995 estrategias
de `runtime/prop_bench/pool_current.pkl`, las tarifas, el apalancamiento
y el margen intradía. Al optimizar cada mes por separado, las pasadas
ampliadas encontraron 14 aprobaciones en julio, 11 en agosto y 9 en
diciembre de 2025, en 260.905, 273.997 y 245.907 propuestas respectivamente.
Son carteras específicas de cada mes y la simulación aislada comienza sin
una cuenta arrastrada. Son pruebas de búsqueda, no cotas de lo alcanzable.

Al probar esas tres carteras sin reajuste en toda la ventana, surgieron
112, 116 y 45 rechazos por margen, respectivamente. Una búsqueda de lotes
fijos más bajos para cada una (siete escalados conjuntos y 250 asignaciones
deterministas por cartera) obtuvo 6, 5 y 5 aprobaciones en su mes
objetivo, respectivamente, con cero rechazos en la ventana completa.
El registro está en `target15_specialists_global.log`.

En la campaña completa, ponderar los tramos de evaluación estancada dio
una cartera de 88 aprobaciones y 44 fallos que siguió en una aprobación
en julio y dos en agosto. Al explorar cambios por símbolo e incorporar
los bloques de los meses aislados, una alternativa subió ambos meses a
tres y cayó a 67 aprobaciones totales, con un mínimo de una en junio.
Los resultados son experimentales y todas esas carteras quedaron por
debajo del mínimo de 15. Los registros de reproducción son
`target15_wide_*.log`, `target15_stalled_campaign.log` y
`target15_merged_wide_final.log` en `runtime/prop_bench/`.

Una segunda carga del inventario de fase 1 confirmó las mismas 2.995
estrategias, señales OHLC y fechas. Las 2.995 estrategias ocupan 1.745
grupos si se compara símbolo, instante, apertura o cierre y dirección de
cada evento. Esa comparación mide diversidad temporal y admite diferencias
de lotes y costes entre las estrategias de cada grupo.

El barrido fuera del servicio amplió los lotes y las sustituciones de
carteras completas. También probó propuestas con margen aproximado por
franjas intradía y reservó puestos en la búsqueda a secuencias de señales
distintas. El simulador del manager repitió las mejores propuestas con los
mismos lotes fijos y el inventario recién cargado. El cruce por símbolos,
familias y aportes a los meses débiles llegó a 105 aprobaciones, 17 fallos,
cinco días de mediana y 53,42 € de margen libre mínimo. Sus meses completos
fueron `[6, 5, 5, 6, 5, 6, 6, 6, 5, 6, 7, 3, 10, 7, 10, 8]`, con 101 de
las 240 aprobaciones exigidas. Otras cuatro se aprobaron en mayo
parcial. La candidata más pareja verificada llegó a cinco aprobaciones en
su peor mes y a 93 en la campaña. Las búsquedas específicas obtuvieron ocho
en diciembre de 2025, doce en enero de 2026 y catorce en marzo de 2026, en
carteras distintas y repetidas en la ventana completa con margen viable.
Todas quedaron en cero de 16 meses con 15 aprobaciones. Las reproducciones
están en `target15_verificacion_actual.log` en el directorio local
`runtime/prop_bench/`. La criba de control de V3 repitió las 85 aprobaciones,
41 fallos y 107.313 composiciones del resultado guardado.

La búsqueda posterior usó el avance del saldo durante las primeras 48 horas
y el tiempo de ocupación de las cuentas largas para elegir qué combinaciones
probar. También evaluó posibles ciclos rápidos desde tres horas de activación
por día del calendario. Esas activaciones hipotéticas sirven para elegir
propuestas. Las compras y los veredictos de cada candidata se calcularon
con la campaña consecutiva y los mismos requisitos. El simulador del manager
reprodujo 107 aprobaciones, 20 fallos y una mediana de 4 días. De las 107,
103 ocurrieron en meses completos. El peor mes quedó en tres y ningún mes
completo alcanzó 15. La evidencia está en `target15_verificacion_actual.log`
y el contraste de los ciclos cortos en `target15_verificar_ciclos.log`.

Se revisaron las ocho estrategias que quedaban fuera por el máximo diario
de margen estimado. Una estrategia de US30 quedó viable al reproducir su
lote mínimo con el simulador oficial durante toda la ventana. Su estimación
era de 5.087,29 €, porque el cálculo diario acota cada posición con el mayor
margen de sus precios de apertura y cierre. Hyper Growth entrega estas
estrategias con datos completos al buscador. V3 ensaya el lote mínimo tanto
por separado como junto a otras estrategias y exige margen en cada apertura.

### Búsqueda de V1

La búsqueda evalúa varias escalas de lote de cada estrategia elegible, hasta
el margen disponible. La base toma una representante por cada combinación de
aprobaciones y mediana de días que ninguna otra supera en ambos criterios.
Si empatan en esos dos valores, usa los desempates de la campaña. El tamaño
sale de los resultados. Cada base se cruza con todo el pool a varios lotes.
Esto permite encontrar complementos que rindieron poco por separado.

El resultado guarda las bases que realmente se usaron, su broker, símbolo,
lote y la matriz de Pearson sobre PnL diario OHLC en EUR. El calendario es
común y los días cubiertos sin cierres cuentan como cero. Una serie constante
deja el coeficiente sin valor. La correlación es diagnóstica y queda fuera
del ranking. Las ejecuciones antiguas siguen disponibles con su resultado.

El buscador refina varios puntos de partida añadiendo, quitando, sustituyendo
miembros y reajustando unidades. Es una búsqueda acotada y determinista.
Si se repiten los mismos ajustes y la composición anterior sigue siendo
elegible, se prueba también con retoques de lote antes de decidir. El buscador
devuelve la mejor de las propuestas evaluadas.
La ampliación vuelve a recorrer el pool entero desde una composición de varios
miembros. Prueba también añadir y reducir conjuntamente los lotes existentes,
y continúa más allá de una ampliación que pierde contra el mejor resultado.
El número de miembros queda fuera del ranking. El resultado guarda las
propuestas comparadas, viables y la mejor puntuación observada para cada tamaño.

### Motor V2 y reutilización de evidencia

El selector conserva V1 como valor por defecto para los ajustes anteriores.
Durante el cálculo, el selector y la cabecera de progreso muestran el motor
de la ejecución activa. El selector se bloquea hasta que termine el cálculo.
V2 vive en `prop_experiment_engine_v2.py` y busca por separado según las
[`reglas de Experimenta Prop`](prop_experiment_rules.md). Parte de sus propias
evaluaciones individuales y de parejas. Conserva varias composiciones a la
vez mientras busca adiciones, cambios de lote, sustituciones y estrategias
que aportan PnL en los días más débiles. Los reinicios exploran otras
combinaciones a partir de las composiciones de su propia ejecución.
Ambos motores usan la misma campaña The5ers. En fase 1 la clasificación
prioriza acercar cada mes completo al mínimo configurado y mantiene el criterio
por total y rapidez como desempate. El informe muestra el cumplimiento
mensual y conserva mayo de 2026 como tramo parcial. V2 prepara los eventos
diarios cuando la campaña los necesita y reutiliza los eventos por estrategia
y lote en la misma búsqueda.

La fase 1 sólo se considera superada si todos los meses completos llegan
al mínimo de esa ejecución y el informe acredita el caso acordado, su
ventana, las exposiciones equivalentes, el presupuesto y el margen intradía. El mismo veredicto se
aplica al consultar un resultado guardado o al intentar lanzar MT5. Guardar
el informe de una búsqueda incompleta conserva la evidencia para comparar.

La caché de sets e informes es de los dos motores, porque los dos se nutren de
los mismos archivos: guarda los informes OHLC normalizados y la lectura de
`EnableGrid` en `prop_experiment_evidence.sqlite3`, junto a los ajustes del
manager. Reutiliza cada archivo por ruta, tamaño y fecha de modificación. La
casilla de actualización vale para V1 y V2, se aplica a la siguiente
construcción y fuerza una lectura de los archivos que usa esa ejecución. Hasta
el 2026-11-25 la caché y la casilla eran sólo de V2, y con V1 guardado la
casilla salía gris y parecía rota. Las admisiones, las cuarentenas y los
símbolos deshabilitados se consultan cada vez. La recomposición usa la versión
de la cartera guardada y la validación histórica reutiliza su propia evidencia
OHLC por ruta.

Primera comparación independiente del 2026-12-08. Ocho estrategias elegidas
con `Random(1).sample` del pool OHLC archivado de 3.007, con el mismo eje de
360 sesiones y las mismas condiciones para ambos motores. V1 y V2 aprobaron
18 pruebas. La mediana fue de 17 y 16,5 días respectivamente, con un mínimo
libre de 705,69 € y 600,50 €. Ambos tuvieron cero rechazos por margen. V1
midió 481 propuestas en 5,79 segundos. V2 midió 8.510 en 97,57 segundos.

Con el objetivo de 15 aprobaciones, se reprodujo el mismo muestreo
`Random(1).sample(pool, 8)` de `runtime/prop_bench/pool.pkl`, por separado,
sin composiciones iniciales. La ventana tiene 16 meses completos y mayo
de 2026 parcial. La ejecución de cada motor usó el mismo historial,
The5ers Hyper Growth, 5.000 € de capital, 1.000 € al mes y 52 € por activación.

| Motor y clasificación | Meses con 15 | Meses con cero | Aprobadas | Falladas | Mediana de días | Margen libre mínimo | Rechazos por margen | Propuestas | Segundos |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| V1 por total | 0 | 4 | 18 | 11 | 17 | 705,69 € | 0 | 481 | 8,54 |
| V1 mensual | 0 | 3 | 21 | 10 | 15 | 446,65 € | 0 | 901 | 14,28 |
| V2 por total | 0 | 6 | 18 | 12 | 16,5 | 600,50 € | 0 | 8.510 | 103,94 |
| V2 mensual | 0 | 2 | 21 | 17 | 14 | 134,76 € | 0 | 4.979 | 52,64 |

El déficit cuadrático bajó de 3.090 a 3.007 en V1 y de 3.094 a 3.005 en V2.
En la primera implementación mensual, V1 podía saltarse la mejor ruta por
volumen y empeorar ese indicador en esta muestra. Mantener ambas rutas con
la misma caché de simulaciones corrigió esa regresión.

El V1 del pool completo de 2.995 estrategias terminó el 08-12-2026 a
las 21:31 con 46 aprobaciones y 0 de 16 meses completos en meta.
La reproducción de refinamiento se hace desde cada composición guardada
de su propio motor, con los mismos ajustes y la captura de lectura
`runtime/prop_bench/pool_current.pkl`. Se repite primero el ajuste de
lotes, después la búsqueda de complementos y por último la auditoría
de la cartera elegida en la campaña completa. Esta medición comprueba
el refinamiento; no es una búsqueda completa desde cero.

La cartera V1 pasó de 46 a 51 aprobaciones y de 34 a 47 fallos en
15.091 propuestas y 303,3 segundos. Su carga máxima de margen observada
fue de 4.841,68 € y su mínimo libre de 33,38 €, sin rechazos. La suma
de máximos diarios de los miembros habría estimado hasta 7.312,83 €.
V2 pasó de 59 a 76 aprobaciones y de 23 a 48 fallos en 15.106 propuestas
y 705,6 segundos. Su peor mes pasó de 0 a 1 y el mejor de 8 a 9. El margen
libre mínimo bajó de 1.072,46 € a 6,52 €, sin rechazos. En el pico del
15-09-2025 a las 18:49:40 del informe usó 5.228,13 € con 5.770,92 € de
patrimonio. Los informes detallados de la reproducción quedan en
`runtime/prop_bench/verified_intraday_refinement_v1.json` y
`runtime/prop_bench/verified_intraday_refinement_v2.json`.
Los 16 meses de ambas carteras siguieron por debajo de 15. En los diagnósticos por
separado con ese pool, agosto de 2025 dio hasta 8 aprobaciones en
60.067 propuestas y febrero de 2026 hasta 13 en 57.859 propuestas.
Combinar sus composiciones finalistas con las carteras guardadas no
mejoró la clasificación de la campaña completa.

Las mediciones siguientes corresponden al motor anterior, que ejecutaba V1
como parte de V2. Sirven de historial y se excluyen de la comparación de
motores independientes.

Medición del 2026-11-24 con informes reales de ICTrading y la ventana de fase 1.
Al preparar 85 estrategias, V2 pasó de unos 25 a unos 3 segundos al reutilizar
177 lecturas. En la búsqueda sobre 24 de esas estrategias y la cuenta de 5.000 €,
V1 aprobó 32 pruebas con mediana de 9 días y V2 aprobó 33 con mediana de 10 días.
La prueba controlada de `test_prop_experiment_v2.py` cubre un caso distinto en
el que V2 mejora ambas medidas.

Segunda medición del mismo día, con V1 como suelo, sobre ocho subconjuntos
deterministas de 24 estrategias del pool real de ICTrading (1.967), cuenta de
5.000 € (aprobaciones / mediana de días):

| Semilla | V1 | V2 |
| --- | --- | --- |
| 1 | 25 / 6 | 28 / 6 |
| 2 | 33 / 8 | 33 / 7 |
| 3 | 34 / 10,5 | 34 / 10,5 |
| 4 | 24 / 15 | 28 / 15 |
| 5 | 38 / 4 | 40 / 5 |
| 6 | 19 / 13 | 22 / 14 |
| 7 | 26 / 15 | 29 / 9 |
| 8 | 30 / 14 | 31 / 13 |

Sin el suelo, la semilla 3 bajaba a 32 / 12 y la frontera se quedaba en cinco
miembros. En las semillas 5 y 6 la ganancia de aprobaciones cuesta un día, y no
es un fallo de búsqueda: entre todo lo evaluado no hay 39 o 40 aprobaciones por
debajo de 5 días, y ni triplicando anchura y rondas aparece. Lo que sí aparece
es una composición que domina la de V1 en las dos medidas (38 / 3 y 19 / 12),
que el orden por aprobaciones descarta. Cambiar ese orden es una decisión de
producto, no del motor. V2 compara entre 4.000 y 11.000 composiciones frente a
las 500-3.000 de V1 y tarda en proporción.

#### Reinicios sobre el pool real (2026-11-26)

Con el pool real entero las cuentas de arriba no se cumplen. Son 3.007
estrategias de ICTrading, AXI y RoboForex en la ventana de fase 1 (360 días).
Sobre él, V1 mide 377.551 composiciones en 53 minutos, y las rondas de V2
añadían unas 5.000 alrededor de su resultado sin mejorarlo. Por eso V2 termina
con reinicios (`_restart`):

- quita 2 o 3 miembros al azar, con semilla fija, a la composición en curso;
- vuelve a subir con los mismos vecinos de V2;
- acepta el resultado si tiene **al menos** las mismas aprobaciones, porque el
  empate permite avanzar por la meseta hacia otro vecindario.

Presupuesto: 30.000 composiciones nuevas, 300 reinicios como mucho y fin tras 25
seguidos que no midan nada nuevo. Ese último corte no es opcional: sin él, dos
mediciones del banco se quedaron toda la noche girando sobre composiciones ya
conocidas, sin llegar nunca al presupuesto.

Banco del 2026-11-25/26, con el mismo pool y la misma configuración
(aprobaciones / mediana de días):

| Punto de partida | V1 | V2 sin reinicios | V2 con reinicios |
| --- | --- | --- | --- |
| Sin resultado previo | 46 / 2,5 | 50 / 6 | 54 / 6 (semilla 1), 55 / 5 (semilla 2) |
| Composición guardada de 52 / 6 | — | 52 / 6 | 55 / 5, tasa 75 % frente al 63 % |

Los reinicios suman unos 10 minutos a la hora de V1. En pools sintéticos
pequeños no ganan nada, porque V1 ya los recorre casi enteros, así que la
prueba fija sólo que la fase termina.

**La composición previa se arrastraba en el motor anterior.**
`PropExperimentCoordinator._incumbent` pasaba la composición del resultado
anterior como punto de partida, incluso de V1 a V2. Las
mejoras se acumulan de una ejecución a otra: los 52 / 6 que veía el usuario no
salen de una ejecución limpia, que con V1 da 46 / 2,5. Al comparar motores hay
que fijarse en el punto de partida de cada uno.

El banco no está en el repositorio. Se montó dentro del contenedor con
`PYTHONPATH=/workspace/manager-repo`:

- se guarda el pool con `_phase_one_pool` y la configuración de
  `/app/runtime/manager.docker.json`, no con la de `/app/config/manager.json`,
  que no trae las rutas `/data/...` y deja el pool vacío;
- se guardan `scores` de V1;
- cada variante arranca con esas puntuaciones precargadas y con
  `CompositionSearch.run` sustituido por una función que devuelve la
  composición base.

Así cada prueba tarda minutos, no una hora. Desde Git Bash, `docker exec -w`
necesita `MSYS_NO_PATHCONV=1`.

El simulador exige cobertura de la ventana con las fechas declaradas de las
pasadas que construyeron la serie. Un día laborable cubierto sin cierres
consume tiempo y conserva el saldo. Si falta un tramo de evidencia, la
estrategia queda fuera y el resultado informa cuántas quedaron excluidas.

El progreso no se oculta en un `<details>`: la pantalla mantiene visible el
mismo monitor de cinco etapas que generación (fuentes, histórico, evaluación,
composición y resultado), junto con el log vivo. La evaluación base registra
cada estrategia y la construcción registra cada posición añadida.

El resultado conserva una copia completa del perfil prop. Los perfiles son
datos versionados en `prop_profiles.py`; cuando una firma cambie reglas se
actualiza el perfil y la fecha, no se mueve lógica a UBS.

La campaña procesa aperturas y cierres netos por hora del informe. Las órdenes
simultáneas comparten una comprobación de margen libre. La prueba empieza sin
posiciones arrastradas. Una pausa liquida la posición simulada a los últimos
precios observados y el siguiente día opera únicamente aperturas nuevas. La
equity se estima en los eventos y al rollover, con la última observación de
cada símbolo. El OHLC de origen aporta costes y horarios aproximados. Spreads,
costes, tiempos de servidor y equity tick a tick de The5ers requieren la cuenta
de destino. La fase 1 presenta la campaña, su duración y su coste mensual.

## Escrituras y ejecución

No escribe en memorias ni proyectos de agentes. Sólo persiste
`prop_experiment_settings.json` y `prop_experiment_last_result.json` junto a la
configuración runtime del manager. Tampoco copia operaciones: devuelve la
composición y separa visualmente `Seed` de `Candidata`. El puente entre demos y
cuenta de fondeo sigue siendo una unidad posterior.

Los endpoints viven bajo `/api/prop-experiment/` (`config`, `state`, `log`,
`settings`, `run`, `stop`). El servicio, motor, carga de seeds, perfiles, rutas
y tres estáticos son ficheros nuevos; los únicos contactos con el manager son
el registro del coordinador, dos delegaciones HTTP y el enlace de cabecera.

## Portafolio Prop y flujo en tres fases (2026-11-23)

La primera fase ya no se llama sólo «búsqueda»: su salida persistente es un
**Portafolio Prop**, con composición, broker de origen y lote por estrategia.
El lote The5ers y su equivalente en el broker representan la misma exposición.
Se parte del contrato y del paso de lote de cada lado. La plata del caso del
23-11-2026 usaba 1.000 onzas por lote en ICTrading y 5.000 en The5ers. En ese
caso, 0,01 en The5ers equivale a 0,05 en ICTrading. Con los 0,56 lotes de la
captura, una apertura a 117,685 exigía 13.180,72 USD a 1:25. El nocional EUR de
la ficha de ICTrading describía otro contrato y otro precio.

La unidad se escala sobre el volumen fijo observado. Los descartes por
contrato, valoración o volumen quedan registrados por broker y fuente. La
simulación usa capital nominal en EUR. El PnL de los informes en EUR entra
directamente y el de otras divisas se valora con la última cotización OHLC
disponible hacia EUR, directa o vía USD. El margen y el flotante se valoran
desde la divisa de cotización del símbolo. Cada cruce debe tener una observación
reciente. Si falta una cotización al abrir la ventana, los informes OHLC
anteriores sólo aportan precios FX observados hasta ese momento.
Para un cruce FX sin una cotización reciente de su divisa cotizada, el motor
puede usar la tasa a EUR de la divisa base dividida por el precio observado
de la propia operación. Así se reproduce el cierre AUDCAD del 08-04-2026
en AXI aunque el siguiente USD/CAD llegue 41 segundos después.
Las fichas de [The5ers](https://lp.the5ers.com/hub-assets-specifications/)
y [RoboForex ECN](https://roboforex.com/help/faq/trading-vocabulary/what-is-a-lot/)
son el respaldo del tamaño de contrato publicado. Las fichas del terminal de
origen prevalecen cuando están disponibles.

La selección usa exclusivamente aperturas y cierres del OHLC OOS del periodo
`[2025-01-01, 2026-05-21)`. La reproducción empieza el primer día de mercado,
2025-01-02; el corte 2026-05-21 es exclusivo y el último día de mercado exigido
es 2026-05-20. **Hasta el 2026-11-24 la ventana cerraba el 2026-06-01**, con
2026-05-29 como último día exigido, y eso descartaba por «cobertura OHLC
incompleta» a seeds cuyo informe terminaba sólo unos días antes: el eje exige
**todos** sus días de mercado, así que faltar uno basta para quedarse fuera.
Acortar la ventana al 20 de mayo las admite. Final Tick 6M decide la elegibilidad de las candidatas, pero su
curva Every Tick no se incorpora a la simulación de fase 1. Cada tramo lee su
informe OHLC directamente. Un IS solapado o ausente ya no descarta un OOS válido.
`seed_scores.report_path` lo escribe el lanzador de seeds UBS con modelo 1.
El histórico manual viene de la pasada generada para el portafolio manual o
de su tramo OHLC existente. Se descarta cualquier modelo distinto de OHLC
declarado en el informe.

La suma de márgenes máximos por día acota la búsqueda inicial de lotes.
El ajuste final prueba cambios de una o dos unidades en uno o dos miembros y
deja que la campaña intradía compruebe el margen. Esto permite aprovechar
capital cuando dos estrategias abren a horas distintas del mismo día.
Después cada motor busca incorporaciones y sustituciones desde su propia
cartera. Reduce o retira miembros de mayor margen para abrir nuevas
combinaciones y da preferencia en la lista de prueba a estrategias con
beneficio o actividad en los meses donde la cartera quedó más lejos de 15.
Las propuestas se vuelven a simular en la ventana completa, con sus lotes
fijos y el calendario original de activaciones. El
margen se calcula con las posiciones abiertas, los precios observados y el
apalancamiento The5ers. Una cartera con órdenes rechazadas o margen libre
negativo observado queda fuera de la clasificación utilizable.
La prueba usa 1:7,5 para metales e índices y 1:30 para Forex desde el
2026-12-14. Los diagnósticos de las carteras anteriores también reproducen
el 1:25 con el que se guardaron. El valor de una cuenta concreta se comprueba
en MT5.
La campaña muestra el margen utilizado máximo y el margen libre mínimo, con
fecha, patrimonio y posiciones que coincidieron en cada uno. Si aprobaciones,
duración y tasa empatan, el buscador elige el mayor margen libre mínimo.

La fase 2 congela esa composición y ejecuta en el agente los dos modelos de la
comprobación manual existente —OHLC M1 y Every Tick— entre 2025-11-20 y
2026-11-20. El runtime sólo admite un lote común por trabajo. El manager
agrupa por broker y lote equivalente de origen para validar la misma exposición.
Cada estrategia conserva las dos curvas para compararlas en la misma pantalla.
El manager convierte las fechas ISO al formato `YYYY.MM.DD` que exige el
runtime de la comprobación manual.

La exclusión de esta pantalla es local al Portafolio Prop: no escribe la
cuarentena UBS. Al arreglar, las supervivientes son obligatorias, sus lotes se
reconstruyen desde la unidad mínima y el buscador puede incorporar sustitutas.
La composición reparada vuelve a dejar la fase 2 pendiente: no puede saltar a
2020–2024 sin validar también las sustituciones en OHLC y Every Tick.

La fase 3 usa 2020-01-01 → 2024-12-31 y no optimiza: evalúa exactamente las
estrategias y unidades de la revisión que terminó la fase 2. Cada fase tiene su
botón manual. `auto_continue` encadena 1→2→3 y se detiene antes de la tercera si
alguna comprobación MT5 acabó fallida.

El Portafolio Prop no admite por defecto estrategias Grid: el checkbox
`include_grids` empieza desmarcado y cruza tanto `EnableGrid=true` como el
nombre del set. Activarlo sólo cambia ese filtro; no añade límites inventados de
número de estrategias, concentración o drawdown cerrado.

El bankroll es **mensual**, no un saldo único para todo el histórico. La propia
búsqueda usa `simulate_monthly_campaign`: el coste editable se descuenta del
mes de inicio y el presupuesto se repone al cambiar de mes. Sólo hay una
prueba activa. Con aperturas y cierres verificables, la siguiente se activa y
se cobra al aprobar la anterior, si queda presupuesto. Tras un stop-out se
activa una hora después del evento de pérdida. Si falta presupuesto, se activa
al comenzar el primer mes que pueda pagarla. Estas fechas no dependen de la
siguiente señal. La cuenta arranca con saldo nuevo, sin posiciones anteriores,
y los días hasta su primera operación cuentan como «En curso · aún sin
operaciones». La activación después de una aprobación consume únicamente
eventos posteriores al bloque que resolvió la cuenta anterior.
La simulación sobre agregados diarios reanuda al día siguiente. Esa misma
campaña alimenta el calendario y el resumen mensual.

La campaña llama al motor independiente `the5ers_hyper_growth_engine`. Una
pausa diaria del 3% termina el día pero no falla la cuenta; sólo el stop-out
estático del 6% cuenta como fallo. Cada celda del calendario muestra las
pruebas que estuvieron activas ese día. El final del histórico queda «en
curso» si la cuenta todavía está abierta. La fase 1 minimiza primero la suma
de los déficits mensuales al cuadrado respecto al mínimo. En empate cuentan los
meses que alcanzan la meta, el total de aprobaciones, la mediana de días
naturales para aprobar y la tasa de aprobación.
En la tabla mensual, las compras se cuentan en su fecha de inicio, los
resultados en su fecha de cierre y las cuentas en curso al cierre del mes.
Para la cuenta de 5.000 el valor inicial del campo es 52 €. La primera versión
usó por error 260 €; al cargar esos ajustes concretos se migran a 52 €, pero
cualquier otro coste introducido expresamente por el usuario se conserva.

## Plan de validación prop v1

Los dos documentos «Hello traders» aportan experiencias e hipótesis, no
instrucciones ni evidencia suficiente para comprar cuentas. La hipótesis de una
tasa mecánica cercana al 28–30% sirve sólo como baseline que el laboratorio debe
superar de forma repetible.

La primera cohorte ya configurada es FTMO 1-Step, FTMO 2-Step, The5ers Hyper
Growth, The5ers High Stakes y The Trading Pit CFD Prime 1-Phase. Sus reglas se
verifican de nuevo en la fuente oficial antes de cada compra; el resultado guarda
la copia del perfil que realmente simuló.

1. Cribado histórico: comparar cada fuente por separado y sus combinaciones con
   el mismo riesgo, muchos puntos de inicio y registro de rachas de fallos.
2. Fuera de muestra: congelar composición y multiplicadores, y repetir en un
   tramo temporal que no intervino en la búsqueda.
3. MT5 exacto: validar equity e intradía, rollover, spreads, swaps y margen. El
   PnL diario cerrado de la pantalla no autoriza una compra.
4. Lote real controlado: pocas evaluaciones, presupuesto máximo previo y ficha
   por intento con perfil, versión de cartera, resultado y primera regla rota.
5. Fondeo y payout: medirlos aparte. Aprobar una evaluación no demuestra que la
   composición sobreviva las reglas operativas ni alcance un retiro.
