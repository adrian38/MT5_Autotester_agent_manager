# Solo portafolio desde una carpeta de sets

## Contrato

La tarjeta del nodo ofrece `Solo portafolio`, una pantalla independiente de
Portafolio UBS, mensual y Grid. El navegador carga una carpeta mediante
`webkitdirectory`; sólo transporta los `.set` y limita el lote a 35 MB.

No se importan ni se inventan informes o métricas. Al seleccionar la carpeta,
el navegador lee UTF-8 o UTF-16 y muestra `ForceSymbol`, `TimeFrame` y
`StartLots` por estrategia. Símbolo y timeframe son editables; si falta el
timeframe intenta inferirlo del nombre (`ScalpH1_C.set` → `H1`). Antes de subir,
normaliza ambos campos dentro de una copia UTF-16 del set, sin cambiar el
original del usuario. Cada set debe conservar un `StartLots` positivo. La composición se guarda
con una unidad por fichero y el lote exacto de `StartLots`; beneficio y DD
quedan a cero con un aviso explícito de histórico pendiente.

## Asesor por set

Al crear una cartera o subir sets a una existente se puede elegir el bot
predeterminado o un asesor instalado en `MQL5/Experts/Market` de la terminal
principal del nodo. `manual-defaults` devuelve los nombres .ex5 de esa terminal.
Los sets sin elección, incluidos los antiguos, usan `Ultimate_Breakout_EA_WSC_V6.0.ex5`.
El modo Market conserva los inputs del set y
requiere símbolo, temporalidad y el lote fijo declarado por el usuario.

El runtime guarda la elección en un comentario del set persistido, que
acompaña sus copias de histórico y auditoría. `metrics.inputs.manual_experts`
proyecta el nombre en el inventario. El runner dirige los dos tipos de trabajo
al EA correspondiente por set. Si una composición tiene algún asesor de Market,
todo el lote de histórico o auditoría se ejecuta en la primera terminal
habilitada del nodo. Si falta un asesor en esa terminal, el nodo devuelve un
error. Las carteras con Ultimate Breakout conservan el modo multiterminal.

El nombre del histórico de Market incluye una huella del nombre del asesor.
El resumen y la auditoría buscan ese informe de forma exacta para evitar que
un reporte de otro bot aparezca como historial de un set homónimo.

## Quién persiste

El manager reenvía el lote a `POST /api/v1/portfolios/manual`. El runtime real
del nodo guarda las copias estables bajo
`runtime/<node>/manual_portfolios/<uuid>/sets/` y registra las asignaciones en
su memoria UBS local. Guardar los ficheros sólo en el manager no serviría: la
auditoría se ejecuta en el agente y tiene que poder resolver `set_path` allí.

Los nombres de fichero deben ser únicos aunque procedan de subcarpetas, porque
los reportes manuales y los artefactos de auditoría identifican cada estrategia
por el nombre del set.

Esa identidad por nombre es sólo la etiqueta: `set_id` guarda el nombre pelado y
la ruta vive **únicamente** en `set_path`. Un portafolio UBS no distingue entre
las dos columnas —ambas son la ruta `/data/<broker>/…`—, así que cualquier punto
que proyecte miembros y se quede con `set_id` parece correcto hasta que lo usa
un portafolio manual. Si el detalle del nodo pierde `set_path`, el auditor sólo
recibe el nombre y falla con «Se encontraron varios sets distintos para …»:
detalle y estado del port en `node_runtime_is_forked_per_agent.md`.

El mismo mensaje sale con `set_path` intacto **si el checkout cambió de sitio**.
`set_path` guarda la ruta absoluta de Windows de la copia estable, y AXI pasó de
`F:\TRADING` a `G:\TRADING_AXI`: la auditoría semanal de AXI_Select_2
(2026-12-06) recibió `F:\…\manual_portfolios\<uuid>\sets\btcusd_…_v008.set`, no
la pudo abrir y el `rglob` encontró tres homónimos distintos (`outputs/`,
`reports/` y la copia manual). Desde entonces `resolve_portfolio_set` prueba,
antes del `rglob`, el sufijo más largo de la ruta guardada que exista bajo el
proyecto; el nombre pelado sigue sin adivinarse. Está en el manager y en las
cuatro copias del agente (`manager_node_runtime/live_audit_sets.py`), que son
idénticas.

## Histórico y auditorías

Después del guardado, la pantalla ofrece primero `Generar histórico OHLC`. Las
fechas inicial y final se leen de `FromDate` y `ToDate` del `tester_template.ini`
del nodo, se pueden editar y se validan como `YYYY.MM.DD`. La ejecución fuerza
`Model=1`, usa los sets persistidos de ese portafolio y entra en la misma cola
exclusiva que los demás trabajos del agente.

`Auditorías` abre `live_audit.html` con el id del portafolio. La pantalla
reconoce el parámetro `portfolio`, marca esa cartera y crea o recupera su uso de
auditoría. El modo elegido al crearla es una sola variante (`aggressive`,
`balanced` o `conservative`) y no se vuelve a elegir.

El botón no ejecuta MT5 ni inicia una auditoría: deja al usuario en la pantalla
de configuración, donde siguen siendo obligatorias las cuentas, credenciales y
el periodo.

## Inventario separado y progreso

Las filas manuales conservan `metrics.inputs.manual_portfolio=true`. El listado
general proyecta esa marca: `Portafolio UBS` excluye esas filas y
`Portafolios manuales` muestra sólo ellas. Auditorías no aplica el filtro porque
es el inventario común de ambos orígenes.

El histórico sí se ejecuta en el nodo como trabajo `manual_history`. La pantalla
de creación y el inventario manual sondean `/api/nodes` y el log del nodo para
mostrar cola, ejecución, finalización o fallo. Los hitos del log sólo aproximan
el porcentaje durante MT5; el estado `completed` es el único que marca 100 %.

Las dos pantallas permiten elegir entre el multiterminal configurado y la
terminal principal. El nodo conserva la elección en la petición del trabajo:
multiterminal usa el límite de workers configurado; terminal única fuerza un
worker. En ambos casos el runtime añade el mapa y los sufijos del broker al
comando de `run_tests.py`, por ejemplo `.sa` para los símbolos AXI.

En el inventario, el selector siempre queda visible junto a la acción del
histórico. Las fechas y el progreso se despliegan inmediatamente debajo de esa
barra, antes de las métricas y tablas; nunca al final del detalle, porque allí
parece que el botón no respondió. El progreso usa los eventos reales de jobs
del nodo para mostrar completados, activos y pendientes.

Cada lanzamiento queda ligado al `job_id` que devuelve el nodo o, si entra en
cola, a una fecha de solicitud mínima. El sondeo ignora estados cacheados y el
último trabajo anterior del mismo portafolio: de otro modo un fallo viejo se
puede presentar como resultado instantáneo del intento nuevo. Al terminar sólo
se refrescan las métricas y tablas; no se oculta ni se reconstruye el panel de
ejecución.

Si el nodo devuelve `queued`, la pantalla conserva el id de `queue_item` y
muestra su posición real. El runtime considera el histórico manual un lote de
una sola etapa, no resumible tras fallo, y compacta solicitudes repetidas del
mismo portafolio para que un error anterior no bloquee la cola ni un doble clic
duplique los backtests.

El inventario no es una colección de enlaces: replica el patrón maestro-detalle
de UBS. Al seleccionar una cartera consulta su detalle, relaciona cada `.set`
con el HTML homónimo de `<proyecto>/reports` y muestra composición, periodo,
operaciones, beneficio, drawdown, acierto, profit factor, calidad y desglose
mensual. La lectura usa la caché por mtime/tamaño; no recorre el directorio de
reportes, que puede contener miles de artefactos.

Mientras esa consulta prepara el detalle y sus tablas, el panel muestra un
indicador de carga. Si la petición falla, el indicador se sustituye por un
mensaje persistente en el propio panel además del aviso temporal.

El detalle manual no reconstruye `inherited_inputs`: esa normalización exige
capital y límites DD de una construcción UBS, datos que deliberadamente no
existen en una carpeta de sets. Aplicarla deja el panel vacío con «Capital y DD
valle deben ser mayores que 0» aunque el histórico sea válido.

## Acciones sobre los sets seleccionados

La columna «Inicio de uso (opcional)» guarda una fecha por ruta de set y
portafolio en `metrics.inputs.manual_audit_starts`. Borrar la fecha vuelve a
usar la ventana normal del uso. La fecha de creación de la cartera sigue
delimitando el calendario general cuando corresponde. El histórico OHLC y los
cierres reales conservan su propio periodo.

El nodo aplica la fecha en auditorías ordinarias y recuperaciones de huecos.
Agrupa el tester por inicio y fin efectivos, y omite los sets sin tramo activo.
El manager filtra por día de **apertura** antes de emparejar, también con
reportes importados. Puede volver a aplicar la fecha vigente a resultados
archivados con materia prima. Si se adelanta o se borra una fecha después de
ejecutar un tester recortado, las operaciones de esos días se obtienen mediante
otra auditoría o recuperando un informe que los cubra.

Cada fila tiene una casilla y el encabezado permite marcar o desmarcar todas.
La selección limita el histórico OHLC en el momento de iniciarlo. Si no hay
casillas marcadas, la solicitud abarca el portafolio entero. Excluir,
reintegrar y eliminar actúan sobre los seleccionados elegibles y reutilizan
las confirmaciones existentes. Si una operación se detiene a mitad del lote,
el aviso indica cuántos cambios se aplicaron.

El manager comprueba que el agente admite `set_paths` antes de reenviar
un histórico parcial. El agente valida las rutas contra la composición
guardada, conserva la selección en la cola y sólo prepara los archivos del
histórico cuando le toca arrancar. La cola agrupa por portafolio y selección.
Los informes de los demás sets siguen disponibles en el detalle.

## Importar temporalidades desde Word (2026-10-15)

La pantalla de creación admite un DOCX con una tabla que contenga las columnas
`Nombre del archivo` y `Temporalidad`. El manager lee directamente el XML del
documento, admite nombres de reporte `.htm`/`.html` y los relaciona con los
`.set` por su nombre base sin distinguir mayúsculas. Sólo acepta temporalidades
MT5 conocidas y rechaza asignaciones contradictorias para el mismo nombre.

El documento se puede cargar antes o después de la carpeta: la interfaz conserva
el mapa, aplica las coincidencias y muestra cuántos sets cambió y cuántas filas
no encontraron set. La temporalidad importada sigue siendo editable antes de
crear el portafolio. Esto vive sólo en el manager; el nodo recibe los `.set` ya
normalizados por el flujo existente y no necesita un cambio de runtime.

## Detalle por estrategia y combinado (2026-10-15)

El inventario manual conserva como vista inicial `Detalle por estrategia`: la
composición y todas las tablas mensuales siguen sin cambios. `Detalle del
portafolio` suma por año y mes los resultados de todos los reportes disponibles
y añade el total anual. El intervalo mostrado abarca desde el inicio más antiguo
hasta el final más reciente de los históricos combinados.

Es una proyección de los mismos datos ya leídos por el manager: no vuelve a
ejecutar MT5, no altera los reportes y no suma drawdowns individuales. El DD
combinado de la cabecera conserva su cálculo cronológico sobre todas las
operaciones cerradas.

El alta y el inventario comparten `manual_set_drafts.js`. Su URL debe figurar
en `manager_handler.STATIC_FILES`: si devuelve 404, el inventario recibe el
detalle pero falla al preparar los controles de los sets. La comprobación
está en `tests.manager.test_static_assets_served`.

## Editar la composición después de crearla (2026-11-02)

El inventario manual permite subir varios `.set` a una cartera ya guardada y
eliminar un miembro concreto. No es una edición local del manager:
`POST /api/v1/portfolios/manual-members` se ejecuta en el runtime del agente,
que es quien posee tanto la memoria SQLite como
`runtime/<nodo>/manual_portfolios/<uuid>/sets/`.

Al añadir, el runtime reutiliza la carpeta estable de la cartera, rechaza
nombres repetidos, aplica la normalización manual existente e inserta el
miembro en `portfolio_allocations` y `portfolio_members`. Al eliminar, exige la
ruta exacta publicada por el detalle, retira ambas filas y el fichero mediante
un renombrado previo al commit. En ambos casos recalcula estrategias, unidades
y lote total. El último set no se puede eliminar: una composición vacía se
retira con «Borrar portafolio».

Tras la respuesta del nodo, el manager invalida su snapshot remoto de SQLite.
Sin esa invalidación, el refresco inmediato puede volver a leer durante al
menos 30 segundos la composición anterior aunque el commit del agente ya esté
hecho.

Los informes OHLC no se borran al retirar un set. Siguen compartiendo el
directorio general `reports/` y un nombre homónimo puede pertenecer a otro
candidato, igual que al borrar la cartera completa.

## Qué protege esa edición del lado real (2026-11-02)

Cambiar la composición de una cartera que ya se audita o ya opera en real no
es una edición de ficheros: hay tres cosas que dependen de esos miembros y que
no se enteran solas.

**No se edita una cartera marcada «operando en real».** Lo comprueba el
manager en `guard_manual_members`, con el mismo criterio que la portada y el
cron —`live_audit_ids`, que mira el **perfil** y no las tarjetas abiertas en
el formulario del nodo—. Un uso en real tiene su cuenta sondeada, su promesa
medida contra esa composición y sus lotes declarados por estrategia: añadir o
quitar un set por debajo deja la cuenta operando una cosa y la auditoría
midiendo otra. Se pide desmarcarlo primero, que es la decisión del usuario.

**No se edita mientras las terminales están ocupadas.** Lo comprueba el nodo,
que es quien lo sabe, y **con el candado de `live_audits` tomado**, no sólo
preguntándole: el auditor lee la composición al empezar, otra vez antes del
tester y otra al publicar el resultado, así que un cambio colado entre dos de
esas lecturas mezclaría dos composiciones en una ejecución. Con el candado, o
la edición entra antes de que arranque la auditoría o espera a que termine. Es
el mismo trato que ya se dan entre sí la auditoría y el sondeo de cuentas,
porque el recurso compartido es la cuenta guardada de cada terminal.

**La promesa guardada de la cuenta real se borra.** `live_account_expectation`
tiene una firma que sí cubre los miembros, pero no decide *cuándo* se vuelve a
medir: `_needs_rebuild` deja pasar hasta `EXPECTATION_MAX_AGE_HOURS` antes de
abrir la memoria UBS del agente, que es lo que esa caché existe para evitar.
Por eso el manager llama a `LiveAccountArchive.discard_expectation` después de
cada cambio aceptado: el fichero describe una composición que ya no existe, y
un `read_expectation` vacío es exactamente lo que `_needs_rebuild` entiende
como «mídelo otra vez». Hace falta aunque el uso esté desmarcado: desmarcar,
editar y volver a marcar es justo el camino que deja la promesa vieja viva.

**El histórico pendiente se dice en pantalla.** El aviso sale de los datos del
detalle —`expected` son los miembros y `available` los que encontraron su
HTML—, así que sobrevive al refresco y no depende de haber visto el alta. Un
set recién subido no tiene reporte OHLC hasta regenerarlo; hasta entonces la
expectativa de la cuenta mediría menos estrategias de las que opera.

Lo que esto **no** arregla: `real_strategy_lots` del perfil sigue siendo una
declaración manual. Un set nuevo entra sin lote declarado y uno retirado deja
su clave antigua en el perfil, donde ya no se usa. Revisarlo es parte de
volver a marcar el uso como operando en real.
