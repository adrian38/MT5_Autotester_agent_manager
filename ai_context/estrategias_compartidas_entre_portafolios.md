# La misma estrategia en varios portafolios

Petición del usuario (2026-12-15): excluir una estrategia en un portafolio la
excluye en todos los del mismo bróker que la tienen, incluidos los familiares
que se marquen. Antes de hacerlo se avisa de a cuáles llega, después queda en
la campana, y Análisis dice la fecha y el portafolio desde el que se decidió.

## Qué es «la misma estrategia»

Dos copias lo son si comparten fichero, o si coinciden en símbolo, timeframe,
bot y parámetros del `.set`, sin contar estos:

| Parámetro | Por qué no distingue |
| --- | --- |
| `EA_Comment`, `OnlyUp` | lo fijó el usuario el 2026-12-15 |
| `EA_MagicNumber` | el magic no decide nada en este proyecto |
| `StartLots` | el lote es de cada cartera |
| `ForceSymbol` | el símbolo se compara aparte; un set puede traerlo vacío |

Los rótulos de sección (`----- filters -----`) también quedan fuera: cambian
con la versión del bot y no configuran nada. La lista vive en
`portfolio_shared.NOT_IDENTITY`. Un `.set` ilegible no casa con nadie.

Medido ese día en las memorias reales:

- UBS comparte por ruta: AXI 12 estrategias, ICTrading 16, RoboForex 41 y
  Vantage ninguna. A esas ya les llegaba la exclusión, porque la cuarentena va
  por ruta; faltaba decirlo.
- Entre carteras manuales, 15 estrategias de RoboForex (#173, #185, #186 y
  #187) tenían una copia en otra y la exclusión **no** llegaba. Cada cartera
  manual guarda su propio `.set` y su propia fecha.

## De cada familia sólo cuenta el último

Mejorar o arreglar crea otro portafolio sobre el anterior. Son el mismo en dos
momentos, así que compartir estrategias con él se da por hecho y **el último
creado es el que vale** (el usuario, 2026-12-15). `portfolio_shared._superseded`
une la familia por el linaje guardado, también a través de eslabones borrados,
y deja a los demás con `counts=False`.

- El resumen sólo mira los vigentes: si el último ya no lleva la estrategia, la
  familia no cuenta. Ese día pasó de 11 filas a 4,
  y a 1 sin los mensuales.
- El diálogo y la campana no nombran a los superados. La exclusión sí les
  llega, para que volver a uno no la resucite.
- Excluir desde un superado avisa del vigente de su propia familia.
- Las carteras manuales no tienen linaje: cada una es su familia.
- **Los mensuales no entran** (el usuario, 2026-12-15): son ocho versiones de
  un mismo mes. Van con `counts=False`, como los superados: no salen en el
  resumen, el diálogo ni la campana, y la exclusión les llega igual.

## Cómo se propaga

1. La pantalla pregunta con `shared-strategies`, que sólo lee, y enseña los
   portafolios afectados, marcando los que operan en real.
2. La ruta lee el plan **antes** de excluir. Leído después, quien acaba de caer
   no se distingue de quien ya estaba excluido.
3. La exclusión pedida va por su camino de siempre.
4. El manager escribe en las demás copias por los mismos endpoints del nodo: no
   hay ninguno nuevo. Las que comparten fichero no se escriben.
5. Un fallo al propagar no deshace lo pedido: sale en el aviso de la pantalla
   y en la campana (`strategy_shared_exclusion`, en nivel `warning`).

Reintegrar hace el camino inverso, con una salvedad: una copia UBS excluida con
veredicto (degradación, OHLC, real) sigue excluida y se dice. Ese rechazo lo
decidió otra pantalla y borró etapas del candidato.

Grid queda fuera en los dos sentidos: su cuarentena es propia.

## El portafolio de origen

- UBS: `portfolio_quarantine.source_portfolio_id`, que ya existía. Un familiar
  o una copia no pertenecen al portafolio pulsado, así que el manager manda
  `source_portfolio_id` aparte de `portfolio_id`.
- Manual: `inputs.manual_audit_exclusion_sources`, en paralelo a
  `manual_audit_exclusions`. Lo escribe el agente en
  `manager_node_runtime/manual_portfolio.py`; sin reiniciarlo la exclusión llega
  igual, sin el origen, y la campana lo avisa.
- Las exclusiones de familiares anteriores no guardaron el origen y no se puede
  recuperar: enseñan sólo la fecha. Un portafolio borrado sale como
  `#105 (borrado)`.

## El resumen

«Resumen excluidas compartidas», en el menú de Portafolios activos, abre
`/shared_exclusions.html` (`shared_exclusion_routes`, sólo lectura). Lista por
bróker lo excluido que está en más de un portafolio vigente, con su fecha, su
origen y en cuáles está. «Portafolios activos» deja las que tiene alguno
marcado operando en real, con el criterio de `live_trading_uses`, y sigue
enseñando el resto de carteras de cada una.

Cada portafolio lleva su alias y, debajo, si es mejora o arreglo y de cuál
(`portfolio_notes`, de `improvement_label`). El que no tiene alias enseña el de
su descendiente más cercano diciendo de quién es, y si no hay, su nombre guardado.

«Sin excluir» señala la copia que sigue viva. Sale en lo excluido antes del
2026-12-15, cuando una cartera manual no avisaba a las demás; abrir esa copia
y excluirla la pone al día.

Pide la lista de brókers y después cada uno por separado, con su círculo de
carga. La primera versión los leía todos en una petición y tardó 53 s: con el
manager recalculando paneles, cada vez que se suelta el intérprete hay que
esperar turno para recuperarlo, y `sqlite3` lo suelta **en cada fila**. Con
tres hilos ocupados, las 195 filas de miembros de RoboForex tardaban 40 s y en
una sola fila JSON, 0,3 s: eso hace `portfolio_schema.packed_rows`, para textos
y enteros. Lo mismo vale para los ficheros, así que sólo se abren los `.set`
del mercado de alguna excluida, y una vez cada uno. Medir estas lecturas con
hilos ocupados: aislada, aquélla tardaba 4 s y no delataba nada.

## Trampas

- `_resolve_source_path` aplana las rutas manuales a `<proyecto>/sets/x.set`.
  Con ella, dos ficheros homónimos de carteras distintas parecen el mismo. Para
  un miembro guardado se usa `portfolio_shared.member_file`.
- `guided_batches.set_params` rechaza parámetros repetidos, y hay `.set` reales
  que los traen. La huella tiene su propio lector.
- Crear una cartera manual con una estrategia ya excluida no la bloquea ni le
  pone fecha: se avisa al crearla y en su detalle («Ya excluida el…»).
