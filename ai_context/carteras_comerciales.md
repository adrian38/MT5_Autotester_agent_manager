# Carteras comerciales (2026-12-18)

## Configuración y neto de la cartera

El engranaje abre la configuración de la cartera elegida. Cada portafolio
auditado en otro login o servidor exige el comentario de apertura con el que
se copian sus operaciones a la cuenta de la cartera. La regla se guarda con
ese portafolio en la definición de la cartera. Se compara el comentario
completo, normalizando espacios y mayúsculas, y solo puede
identificar un portafolio de esa cartera.

El neto suma cierres según la fecha de apertura y la incorporación de cada
portafolio. La configuración puede asignar las operaciones cuyo comentario no
coincide con ninguna copia al portafolio elegido para el resto. Si se configura
ese portafolio, los demás requieren su propio comentario. Mientras falte un
comentario obligatorio, quedan pendientes el neto y todos los aportes.

El comentario explícito prevalece sobre la asignación del resto y sobre el
cuadre archivado para que un cierre cuente una sola vez. Si falta el sondeo,
los resultados disponibles proceden de las auditorías archivadas.

El resumen no se guarda: cada petición lo calcula con la definición vigente y
devuelve `calculated_at`, que la pantalla muestra junto al origen. Guardar la
configuración vuelve a pedirlo, y la pantalla también relee definiciones y
resumen al volver a estar visible (sin pisar el diálogo abierto). Así una
pestaña abierta antes de un cambio o de un despliegue no sigue enseñando el
neto anterior; eso es lo que pasó el 2026-12-19 con Profalgo_Robo, que el
servidor ya calculaba desde el 27 de mayo (1.957,64 EUR con el sondeo del 18).

## Drawdown, valles y culpables

El resumen trae `curves`: la cartera y cada portafolio, solo con los cierres
que cuentan en ella (misma atribución y misma fecha de incorporación que el
neto). La curva es el beneficio cerrado acumulado ordenado por cierre, en la
moneda de la cuenta; no hay porcentaje porque no hay un capital por portafolio.
De cada curva salen el DD máximo, el DD actual (distancia al último máximo),
la curva «bajo el agua» con el peor momento de cada día y los cinco peores
valles. Todo lo calcula `portfolio_curve_math`, igual que el histórico de un
portafolio guardado; `live_account_wallet_curves.py` solo añade la curva bajo
el agua y la culpa.

La culpa de un valle de la cartera es lo que aportó cada portafolio **desde el
máximo hasta el fondo**, dividido por la hondura. Las partes suman 100 %; una
negativa es un portafolio que ganó mientras la cartera caía. La recuperación
queda fuera, por el mismo motivo que en el histórico. La pantalla reutiliza
`portfolio_curve_view.js` con `mountValleys(..., {breakdown: 'portfolios'})`
y `renderCurve(..., {underwater: true})`; sin opciones pinta como siempre.

Con el sondeo del 18-12-2026: DD máximo de la cartera 896,47 EUR (del 1 al 29
de octubre, todo de Profalgo_Robo); el valle abierto del 8 de diciembre,
423,28 EUR, es 69,8 % de Port_Prop_ICT y 30,2 % de Profalgo_Robo.

## Lotes por estrategia

General conserva el resumen de la cartera. Estrategias pide
`/api/carteras/estrategias?wallet=<id>` al entrar y al actualizar la cartera.
El lote, símbolo y apertura vienen de la cuenta de la cartera. Para operaciones
auditadas en esa cuenta se usa el ticket y la apertura. Los cuadres antiguos
sin identidad completa se contrastan con el sondeo por ticket, apertura,
símbolo, sentido y cierre si consta en ambos. Si la auditoría lee
una cuenta de origen, el comentario de copia filtra el portafolio en el
sondeo. Se exige una pareja única en ambos sentidos por símbolo normalizado,
sentido y hora de apertura (hasta cinco segundos). Si ambos cierres constan,
se usan para resolver el enlace dentro de diez segundos. Cuando difieren más,
se admite una apertura única en ambos sentidos con hasta un segundo de
diferencia. El volumen de origen nunca
se muestra como volumen de una copia. Cuando falta un enlace, una estrategia
sin otra operación atribuida se muestra como «Sin lectura».

En el sondeo de RoboForex del 18 de diciembre se enlazaron 15 de las 16
estrategias de Port_Prop_ICT. Por ejemplo, el AUDJPY leyó 0,18 en la cartera.
Al recuperar los cuadres antiguos y admitir cierres independientes en copias,
también aparecen GOLDTRADEPRO_E, GOLDTRADEPRO_H y DaytradePro_EURUSD (0,01),
y DE40 de Port_Prop_ICT (0,60 el 11 de diciembre).

Editar guarda una corrección en `live_accounts/wallet_strategy_lots.json` por
cartera, cuenta, portafolio y candidato. Solo afecta a Estrategias, muestra
la marca «Manual» y admite volver a la lectura automática. También cambia Mejorar.

«Riesgo DD máx.» usa el **DD histórico** de cada estrategia a 0,01 lotes, en
la moneda de la cartera, y el último saldo del sondeo. **DD histórico no es el
valle**: el valle es la peor caída de la suma de cierres y no ve el flotante;
el DD histórico es el «drawdown máximo de equity» del reporte MT5, que sí lo
incluye. Hasta el 2026-12-20 la columna usaba el valle (corte 01-06-2026) y el
usuario lo corrigió: con el valle el US30_VOL_M15_c de Port_Prop_ICT salía con
5,23 € y su DD histórico es 9,70 €.

**Sin cerrar (2026-12-20):** el usuario mide el DD histórico con la reducción
máxima del **balance** (7,35 € para ese US30, de una pasada continua en
CapitalPoint), no con la de la equidad. Balance o equidad y qué reporte está
anotado como deuda en `deuda_tecnica.md`.

- Portafolio UBS: el `max_equity_dd_001` guardado, que ya es el peor tramo
  (Base 2020-2024, Robustez 2025-2026 o Final Tick). Es **por unidad**, y la
  unidad es el lote mínimo del símbolo: 0,01 en EURUSD, pero 0,10 en US30, DE40
  o US500 de ICTrading. Se pasa a 0,01 con `lote / unidades` del miembro
  (97,02 por unidad de 0,10 → 9,70 a 0,01). Coincide con el «DD riesgo máx.» de
  Generación dividido entre su lote, porque ahí manda el flotante.
  **No es una pasada de 2020 a hoy**: sin «Final Tick continuo» son tres
  reportes medidos por separado —Base 01-01-2020→31-12-2024, Robustez
  01-01-2025→01-06-2026 y Final Tick 6M 01-01-2026→30-06-2026 (pasa del corte
  del valle)— y se queda el mayor. Con Final Tick continuo manda sólo esa
  pasada. La pantalla lo decía con el nombre del ganador («Final Tick 6M») y
  el usuario lo leyó como «sólo el 6M» (2026-12-20); desde entonces la celda
  dice «mayor de 3 reportes» y su texto al pasar el ratón lista los tres con
  fechas y DD (`historical_dd_segments`, de `_drawdown_segments`). En la
  cartera Profalgo los 16 miembros UBS cuadran al céntimo con el guardado.
- Portafolio manual: el drawdown máximo de equity del reporte del `.set`,
  dividido por su lote fijo (si el reporte mezcla lotes, no se calcula).

El valle **no se quita, se añade al lado** (petición del usuario, 2026-12-20).
Carteras enseña tres columnas: «Riesgo DD máx.» (con el DD histórico o el
Excel), «DD histórico» (el de los reportes, a 0,01) y «Valle máx.» (peor caída
de la suma de cierres hasta el 01-06-2026, a 0,01). En Profalgo, «DD histórico»
y el DD del riesgo difieren cuando el Excel no cuadra con el reporte. Las tablas
de miembros de Portafolio UBS y UBS mensual llevan «DD histórico 0,01»
(`static/portfolio/portfolio_historical_dd.js`, misma cuenta por unidad), y la
de Portafolios manuales renombra su «DD máx.», que era el valle de cierres, a
«Valle más grande» y añade «DD histórico 0,01» (`historical_dd_001` del
resumen del reporte).

La fórmula es siempre `riesgo = DD a 0,01 × (lote / 0,01) / saldo`, y el
lote es el dato. El DD es el `dd_001` del Excel de autolote de la auditoría (el
`HistoricalMaxDD` que recibe UBS) y, si la estrategia no figura, el de los
reportes. El paso de 0,01 del bróker **no** entra: es una entidad aparte de la
fórmula (lo dejó claro el usuario el 2026-12-20).

**Lo que sí entra es el contrato, cuando el DD es de otro bróker.** La plata
(XAGUSD) de ICTrading lleva cinco veces el contrato de la de RoboForex: 0,01
lotes de ICTrading equivalen a 0,05 de RoboForex (lo dijo el usuario el
2026-12-20). En la cartera Profalgo (cuenta RoboForex-ECN) las estrategias de
plata de Port_Prop_ICT llegan con el lote de RoboForex y el DD histórico de los
reportes de ICTrading, así que el riesgo divide el lote entre 5 antes de
multiplicar: `XAGUSD_H4_GOLD_Goldtrade_Pro_e4ebe827_g002_s024_v010` a 0,05 con
DD 30,10 € daba 2,38 % y es 0,48 % (0,01 de ICTrading). El lote al objetivo se
devuelve en lotes de la cuenta (× 5). La celda lleva un botón «i» con la
explicación (`lot_equivalence.note`).

La tabla es `LOT_EQUIVALENCES` de `live_account/live_account_wallet_lots.py`:
`(bróker del DD, bróker de la cuenta, símbolo) → lotes de la cuenta por lote
del DD`. El bróker del DD es el `portfolio_broker` del nodo del portafolio; el
de la cuenta, el `portfolio_broker` de un nodo cuyo nombre aparece en el
servidor de la cuenta (`RoboForex-ECN` → `ROBOFOREX`). Sólo se aplica al DD de
los reportes: el `dd_001` del Excel de autolote ya está en lotes de la cuenta
donde opera el bot. Otro símbolo o bróker con contratos distintos es una línea
más en esa tabla, y sólo con la equivalencia que confirme el usuario.

De dónde sale el lote lo decide cada portafolio y la pantalla lo dice con su
motivo (`lot_basis`):

- **Fórmula** (`autolot`): la auditoría opera en la propia cuenta de la
  cartera, sin comentario de copia, y tiene el Excel de autolote activo. El bot
  corre en UBS con OneChartSetup y «Max Risk per Strategy»; el lote es
  `saldo × riesgo × 0,01 / dd_001` y el riesgo devuelve el del Excel (3 % en
  Profalgo_Robo, `dd_Historico_estrategia.xlsx`). Esas filas no se editan.
  Con el saldo de 6.318,59 €, dailyK da 0,0182 lotes y 3 %.
- **Leído o manual** (`observed`): copias de otra cuenta (Port_Prop_ICT llega
  con `p280`), auditoría sin autolote o que lee otra cuenta. Esas operaciones
  no se dimensionan con este saldo, así que manda el lote leído o el que
  corrige el usuario, y el riesgo es el de ese lote.

Una estrategia sin fila en el Excel cae al lote leído aunque su portafolio sea
de fórmula. Las correcciones manuales guardadas en un portafolio de fórmula se
conservan en el fichero pero no se aplican.

El Excel de Profalgo_Robo **no** coincide con el DD histórico de sus reportes
manuales (medido el 2026-12-20): DaytradePro_EURUSD 150 frente a 149,58, pero
Gold_a 30 frente a 124,86 y NAS_VOL_M15_C 110 frente a 20,32. Se respeta el
Excel porque es lo que recibe el bot; la diferencia es del Excel, no del cálculo.
La celda muestra un guion cuando falta algún dato.

Estrategias usa el resaltado rojo de Análisis para las exclusiones vigentes de
la variante del portafolio. Muestra su fecha y, si figura en la memoria, su
portafolio de origen. Si la memoria está inaccesible, queda la fecha archivada
en la materia prima de la ejecución. El resaltado conserva el último lote
observado, incluso si es anterior al corte.

## Mejorar: net histórico con los lotes de Estrategias (2026-12-20)

Mejorar pide `/api/carteras/mejorar?wallet=<id>` al entrar
(`live_account_wallet_history.py`, `static/live_account/carteras_improve.js`).
General mide la cuenta; Mejorar mide **el backtest**: los cierres de cada
estrategia a 0,01 (los mismos que dan «Valle máx.», mismo corte 01-06-2026,
Base + Robustez o la pasada continua o el reporte manual) multiplicados por
`lote / 0,01` con el lote que muestra Estrategias (fórmula, leído o manual),
sumados por fecha de cierre en la moneda de la cuenta. Enseña el net, el valle
máximo, la curva y los cinco peores valles con la culpa **por estrategia**
(`measure` de `live_account_wallet_curves`, la misma cuenta que General).

**La plata sigue la equivalencia de contrato.** Los reportes son del bróker del
nodo, así que el lote de la cuenta se pasa antes al de ese bróker con
`LOT_EQUIVALENCES` (fila `lot_factor`): XAGUSD de ICTrading en cuenta de
RoboForex suma `lote / 5`. A diferencia del riesgo, aquí se aplica siempre,
también si el DD sale del Excel, porque los cierres son siempre del reporte.

Debajo de la curva va el **profit cerrado por mes** (año × mes, por fecha de
cierre) de enero de 2025 al corte del 1 de junio de 2026, lo que pidió el
usuario el 2026-12-20 (`MONTHLY_FROM_YEAR`); junio sólo cuenta su primer día y
los meses posteriores al corte salen con guion, no con cero. Cada valle dice
también qué **% del balance actual** es: el último saldo del sondeo de la cuenta
(`balance` de la respuesta, el mismo del riesgo). Con el sondeo del 18-12-2026,
2025 suma 24.827,65 €, 2026 hasta el corte 10.662,80 € (febrero −42,84 €) y el
peor valle, 957 €, es el 15,15 % de 6.318,59 €. El % lo pinta
`portfolio_curve_view.js` con `mountValleys(..., {balance})`; sin saldo no sale.

Quedan fuera, listadas en «Fuera del cálculo»: las excluidas (la cartera ya no
las opera), las que no tienen lote, las que no tienen reporte y las que no
tienen cambio de divisa. Con el sondeo del 18-12-2026, Cartera_Profalgo_IC_Prop
suma 37 estrategias del 02-01-2020 al 29-05-2026: net 94.209,65 EUR y peor
valle 957,00 EUR (11 al 14-05-2026, 32,8 % de US30_VOL_M15_c de Port_Prop_ICT).
Fuera sólo la plata XAGUSD de Port_Prop_ICT, que está excluida.

**Los índices no llevan equivalencia.** Port_Prop_ICT copia índices de
ICTrading a RoboForex (US500 a 4,5 lotes aporta 8.122 € de ese net). El usuario
confirmó el 2026-12-20 que US500, US30 y DE40 tienen el mismo contrato en los
dos brókeres, así que su lote se suma tal cual. Sólo la plata cambia.

## Mejorar: motor de distribución de lotes (2026-12-20)

Debajo del net histórico, Mejorar tiene un motor que busca el reparto de lotes
con **más net histórico** sin que el valle máximo pase de un tope, que el
usuario da como **% del balance actual** (el mismo saldo del sondeo con el que
se pinta el % de cada valle). Entradas: el tope, los portafolios cuyos lotes no
se tocan, el lote máximo por estrategia como múltiplo del actual (3× por
defecto) y si se permite lote 0 (sacar la estrategia). Lo pidió el usuario el
2026-12-20, con la comparación final actual frente a mejorada en valle, % del
balance, net profit y net medio mensual.

- **Misma cuenta que arriba.** Los dos motores
  usan los cierres a 0,01 de `measured_trades` y el lote de Estrategias, con la
  misma equivalencia de contrato (`lot_factor`); la cartera mejorada se pinta
  con `history_payload` y `with_lots`, así que sus cifras son las de Mejorar
  con otro reparto. Las operaciones consecutivas del mismo signo se funden:
  con lotes ≥ 0 el tramo es monótono y el valle no cambia (hay prueba que lo
  compara con `drawdown` sobre lotes al azar).
- **Tres motores, a elegir en la pantalla** (`settings.engine`, guardado con
  cada propuesta; las de antes del selector son de la v1). El usuario dijo el
  mismo día que la v1 probaba pocas variantes y era «a palos», y pidió la v2;
  después, que la v2 no mejoraba y que hiciera combinaciones con tope: la v3.
  El registro `ENGINES` vive en `live_account_wallet_optimizer_bnb.py`, el
  último de la pila (v1 → v2 → v3); el primero es el de por defecto.
- **v1, búsqueda local** (`live_account_wallet_optimizer.py`): pasos de
  0,16 → 0,01, aceptando el movimiento con más net por euro de valle añadido,
  y cuando nada cabe pasa un paso de una estrategia a otra. Si el reparto de
  partida ya pasa del tope, primero recorta de 0,16 hacia 0,01. La v2 recorta
  con `repair(fine=True)`, que usa en cada recorte el paso que hace falta:
  quitar 0,16 por diez céntimos de valle tiraba el net del redondeo. Ese
  recorte no se le pone a la v1 porque le cambia el resultado, unas veces a
  mejor y otras a peor (15 %: 128.481 → 125.663).
- **v2, programación lineal** (`live_account_wallet_optimizer_lp.py`). Con
  lotes libres el problema es lineal: la curva es lineal en los lotes y el
  valle pide `Σ w_i (C_i[máximo] − C_i[fondo]) ≤ tope` para cada pareja
  (formulación de Chekhlov, Uryasev y Zabarankin). Son millones de parejas, así
  que va por **planos de corte**: se resuelve sin valles, se añaden como
  restricción los 8 valles más hondos que pasan del tope y se vuelve a
  resolver con **símplex dual** desde la base anterior. Símplex propio en
  tabla densa (no hay `scipy` ni `numpy` en la imagen). Acaba en el óptimo
  continuo, que es una **cota**: ningún reparto en pasos de 0,01 da más net,
  y la pantalla dice a qué parte llega. Después lo lleva a 0,01 por
  **inmersión** (clava la estrategia más cercana a su paso, reoptimiza las
  demás y repite), al más cercano, hacia abajo y seis veces al azar
  (Raghavan–Thompson); cada variante se recorta y se pule con la v1, con 20 s
  de tope para las que no son las tres primeras. Mientras corta planos, cada
  solución provisional se acerca por una recta desde un reparto que cumple
  hasta el tope, así que siempre hay algo guardable.
- **Medido con Cartera_Profalgo_IC_Prop (sondeo del 18-12-2026, saldo
  6.318,59 €; net actual 94.209,65 € con valle 957 €):**

  | Tope | Fijo | v1 | v2 | Cota continua | v2 frente a v1 |
  | --- | --- | --- | --- | --- | --- |
  | 10 % | — | 87.284 | 99.442 | 101.836 | +13,9 % |
  | 15 % | — | 128.481 | 140.534 | 142.093 | +9,4 % |
  | 15 % | Profalgo_Robo | 114.843 | 124.054 | 124.378 | +8,0 % |
  | 20 % | — | 158.362 | 176.860 | 178.502 | +11,7 % |
  | 20 % | Profalgo_Robo | 151.348 | 155.655 | 156.039 | +2,8 % |

  La v2 llega al 97,6–99,8 % de la cota en 20–45 s (la v1, 8–18 s). Cuántas
  variantes al azar se pulen depende del tiempo máximo, así que con la
  máquina cargada el mismo caso puede dar unas décimas distinto (20 %: 176.860
  y 177.772 en dos pasadas). Con el
  10 % y Profalgo_Robo fijo no hay reparto: lo fijo ya pasa del tope. Las
  variantes exhaustivas de la v1 (pasos de 1, cruces de las 37) no pasaban
  de un 0,3 % más: el techo era el método, no el número de variantes.
- **«La v2 no mejora» (2026-12-20) no era el motor.** Las dos guardadas del
  usuario, repintadas con el código desplegado: v1 114.842,92 € y v2
  124.053,85 €, mismo valle. Con Profalgo_Robo fijo, sus 22 estrategias solas
  ya tienen 887,50 € de valle de los 947,79 € del tope: a las 15 movibles les
  quedan 60 €. El techo lo ponen los ajustes (sin fijo y con 5×, la cota
  continua sube a 157.123 €).
- **v3, combinaciones por ramificación y poda**
  (`live_account_wallet_optimizer_bnb.py`, `CombinationSearch`). Hace la v2 y,
  sobre su mejor redondeo, recorre las combinaciones en pasos de 0,01: una
  rama es un intervalo por lote, su programa lineal acota lo que puede dar y
  se descarta entera si no supera al mejor; si no, se parte por el lote más
  lejos de su paso. Primero la que más promete. Si se acaban las ramas, el
  reparto está **demostrado** óptimo; si llega al tope de ramas
  (`max_combinations`, 10–100.000, 2.000 por defecto; y 15 min como mucho),
  dice entre qué dos cifras está el mejor posible. Los planos de corte de
  cada rama se suben a la raíz, y cada rama se reconstruye desde ella con sus
  intervalos: guardar la tabla de cada abierta costaba cientos de megas.
  Las ramas que mejoran se pulen con pasos de 0,01 de la v1.
- **Medido con la v3:** en el caso del usuario (fijo, 15 %) abrió 2.456 ramas
  en 4 min y no dejó ninguna: **124.053,73 € es el óptimo exacto** en pasos
  de 0,01, el mismo reparto que ya daba la v2. La diferencia con la cota
  continua (124.378 €) es sólo de lotes indivisibles. Con Profalgo_Robo
  libre (15 %, 3.000 ramas, 8 min) sí gana: 140.534,10 → 141.024,30 €
  (+490,20) y deja el mejor posible acotado en 141.819,59 €, por debajo de
  la cota continua de 142.093 €. Va a unos 0,1–0,2 s por rama con 7.097
  tramos y 15 estrategias movibles. En la cartera sintética
  de las pruebas sí encuentra más (+87,88 € sobre el redondeo, demostrado en
  332 ramas). Prueba contra fuerza bruta en `CombinationEngineTests`.
- **Trabajo de fondo** (`live_account_wallet_optimize_job.py`): una mejora a la
  vez por cartera, hilo con log, fase y fracción para la barra, igual que
  «Experimenta». Rutas en `manager/manager_wallet_optimize_routes.py`
  (`/api/carteras/optimizar`, `/resultado`, `/propuesta`, `iniciar`,
  `detener`, `guardar`, `borrar`); el coordinador se cuelga del servidor la
  primera vez, porque `manager_server.py` está en el techo de 600 líneas.
- **Guardar** es posible a mitad de búsqueda: en la v1, tras recortar, cada movimiento
  aceptado cumple el tope; en la v2, el mejor reparto que cumple de cada vuelta. Una cartera mejorada guardada es un reparto con
  nombre en `live_accounts/wallet_lot_proposals.json` (con el último
  formulario de cada cartera); **no** cambia Estrategias ni el lote que opera la
  cuenta. Al abrirla se repinta con los lotes y cierres de hoy, y dice cuántas
  de sus estrategias ya no están.
- La pantalla pinta la actual y la mejorada con la misma plantilla
  (`#wallet-history-template`, `WalletImprove.render`); el motor vive en
  `static/live_account/carteras_optimize.js`.

## Atribución anterior por cuenta comercial

Carteras reúne por login y servidor los portafolios asociados a una cuenta
comercial. El inventario parte de los perfiles de auditoría con cuenta y
portafolio, con los usos que operan en real primero. Un portafolio
copiado desde otro broker se puede enlazar con el comentario de apertura en
esta cuenta, eligiendo su agente, ámbito e ID. Por ejemplo, en la cuenta de
Profalgo, `p280` identifica a `Port_Prop_ICT`.

El mapa vive en `live_accounts/wallets.json` al lado del archivo del sondeo.
Compara el comentario completo, normalizando espacios y mayúsculas. Cada
comentario tiene un único destino por cuenta y puede quedar sin asignar.
La auditoría individual conserva sus exclusiones por comentario y sus reglas.

El mismo portafolio de origen puede tener otro comentario en otra cuenta.
La regla explícita de la cuenta prevalece sobre la atribución por auditoría.
Para esa atribución se usan las parejas y reales atribuidas del cuadre
archivado, verificando el login y el servidor observados por la ejecución y
la apertura del ticket. En caso de conflicto, se da prioridad al uso activo.
Si aún hay más de un portafolio con la misma prioridad, el ticket queda sin
asignar. Los descartes y las exclusiones vigentes por comentario no atribuyen
al portafolio auditado.

Si todavía no hay posiciones del sondeo, la pantalla muestra los cierres que
constan en los cuadres archivados e indica que el alcance es el de la auditoría.

La versión v8 del archivo pide una lectura de toda la vida de la cuenta.
Guarda las posiciones del informe nativo con su comentario de apertura y su
resultado neto observado. Para un cierre incremental sin comentario se
recupera el que ya constaba en una lectura del mismo ticket y cuenta. Si dos
nodos han leído la misma cuenta se usa una sola lectura. Una lectura de una
cuenta alternativa se distingue por su propio login y servidor.
