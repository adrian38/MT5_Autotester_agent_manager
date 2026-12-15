# Estrategias excluidas de UBS en el auditor

El portafolio guardado conserva la composición que tenía cuando se generó.
El auditor cruza sus sets con la cuarentena vigente y muestra la fecha en
rojo. El origen de la cuarentena puede ser otra cartera del mismo bróker. La
estrategia NAS100 `AXI/STANDARD:10751` del #107, por ejemplo, se excluyó desde
el #105 el 15 de diciembre de 2026.

El runtime del agente lee la cuarentena en la memoria de cada miembro al preparar
el Strategy Tester. El día registrado es el primer día excluido. Si la
ventana cruza esa fecha, agrupa los sets por su fecha de fin y ejecuta el
tramo anterior de cada uno. Si la ventana empieza ese día o después, omite
el set. La ejecución publica el corte para que el manager aplique el mismo
límite al analizar los cierres del tester y los reales que tengan una
atribución conocida. Los resultados archivados conservan su materia prima.
El Strategy Tester usa un límite final exclusivo, así que recibe la fecha
de exclusión como fin de la tanda. [Documentación de MetaTrader 5](https://www.metatrader5.com/en/terminal/help/algotrading/testing#date)

El corte está en los runtimes de ICTrading, AXI, RoboForex (`dev`) y Vantage.
FUTURE queda fuera por congelación. La pantalla consulta la cuarentena
vigente al abrir la configuración, el resultado o el análisis. Así muestra
la exclusión aunque el último resultado sea anterior a ella.
En Análisis, la fecha y el rojo aparecen en las tres tablas: «Demo contra
real», «Demo contra real · Todo el histórico» y «Contra el histórico».
Si una tabla ya tiene métricas de la estrategia, la misma fila muestra la
fecha. Si no tiene métricas, aparece una fila con la fecha de exclusión.

## Portafolios manuales

`Excluir de auditoría` y `Reintegrar` están en cada fila del inventario
manual. Usan la edición de miembros del nodo, bajo el mismo candado que
protege una auditoría en curso. El nodo guarda la fecha en
`inputs.manual_audit_exclusions`, por ruta de set dentro de la cartera, y
publica `excluded_since` en el detalle. El auditor aplica ese campo igual
que en UBS y las tres tablas lo muestran. Repetir una exclusión conserva su
fecha. Eliminar un set retira su marca junto con la asignación.

La exclusión manual conserva los archivos, la composición guardada y el
histórico OHLC. Los perfiles marcados como operando en real reutilizan la
confirmación de cambios para avisar qué cobertura cambia en la auditoría.

## El portafolio desde el que se excluyó

La fecha va con su origen: «Excluida el 15/12/2026 desde el portafolio #105 ·
Port_107_AXI». Excluir en una cartera alcanza a las demás del bróker que tienen
la estrategia, así que el origen puede ser otra. El contrato completo está en
`estrategias_compartidas_entre_portafolios.md`.

## Portafolios activos no las enseña

Petición del usuario (2026-12-15): el rojo es de Auditoría y Análisis; en la
pantalla de Portafolios activos una excluida no sale. Desaparece de las dos
listas de reproducción, de «Contra el histórico», de sus insignias y del
recuento de operaciones del tester sin ejecutar. Los importes acumulados no
cambian, porque ese dinero se movió.

- Manda la cuarentena vigente, no `last_result.excluded_strategies`. Excluir no
  relanza la auditoría: el día de la petición los usos #105, #108 y #109 de AXI
  tenían diez exclusiones y su última ejecución no registraba ninguna. Al
  reintegrarla, la estrategia vuelve a la tarjeta.
- Se lee con `PortfolioSource.excluded_members`, no con el detalle guardado:
  en una cartera manual el detalle abre los históricos OHLC y costaba 13 s en
  la #109, en una pantalla que se refresca cada minuto.
- Si la memoria no se deja leer, o el manager no la ve, queda el corte que
  registró la ejecución.
- El resumen del mes y los avisos al móvil no filtran: `stored()` y
  `summarize()` sólo esconden lo que se les pasa, y sólo se lo pasa la portada.
