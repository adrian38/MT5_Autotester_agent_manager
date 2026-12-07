# El informe nativo repartía el comentario por segundo de apertura (2026-12-07)

El usuario llegó con Análisis de `audit-105` en AXI (ejecución
`20261207_043224_161495`, 01/10→06/12) y un Excel de enlace manual corrigiendo
dos filas de Tesla: «¿por qué está enlazando mal las operaciones por
comentario?». Su documento de comentarios (`Stocks_comentarios.docx`) estaba
bien: `tesla_001`, `tesla_003` y `tesla_006` nombraban los tres `.set`
correctos. Yo empecé culpando al comentario de MT5 y al emparejado; el usuario
tenía razón y el fallo estaba antes.

## Lo que pasaba

En esa ejecución `history_deals_get` devolvió 0 transacciones y las 355 reales
salieron del HTML del terminal (`real_trades_source: native_terminal_report`,
ver `_contrasted_with_native_report`). La tabla de posiciones de ese HTML no
trae el comentario; lo trae la de transacciones, y `_entry_comments` las casaba
**por símbolo y segundo de apertura**. Un diccionario construido en un bucle:
varias posiciones del mismo símbolo que abren en el mismo segundo se quedaban
todas con el comentario de la **última** transacción de ese segundo.

En Tesla pasa a diario: las órdenes stop de varias estrategias saltan a la vez
en la apertura de las 16:30:00.

| Real | Informe de MT5 | Publicado | Consecuencia |
| --- | --- | --- | --- |
| 49291725 (30/11) | `tesla_001` | `tesla_006` | T204 (H4) se la quedó; T280 (M15) se emparejó con 48999920, de siete días antes |
| 47845653, 47858920 (04/11) | `tesla_003` | `tesla_001` | T186/T187 (M30) «SIN REAL»; T288 se llevó 47858920, de un mes antes |

El auditor hizo lo que debía —el comentario manda (`_may_pair`)— con un
comentario equivocado. Comparando las 355 reales contra la tabla de
transacciones del propio informe, sólo esas tres no coincidían.

## El arreglo

Cada transacción de entrada lleva la columna «Orden», y en MT5 el número de la
posición es el de la orden que la abrió (49291725 en las dos columnas). Se casa
por ahí. La hora queda de suplente sólo para una transacción sin orden legible
y sólo si en ese símbolo y segundo hay un único comentario: sin comentario la
real se reparte por geometría; con el de otra, el comentario le cierra la
puerta a su estrategia.

Medido sobre los 267 informes nativos guardados en los cuatro agentes montados:
14.502 lecturas de reales (los informes se solapan), **1.994 cambian de
comentario y ninguno se pierde**. RoboForex lo sufría mucho más que AXI: en
`audit-186` del 01/11, 75 de 148 —seis `Gold Phantom`/`TGR` abren en el mismo
segundo—, lo que probablemente también enturbió el caso de
[live_audit_comment_table_contradiction.md](live_audit_comment_table_contradiction.md).
Vantage, ninguno.

## Dónde vive y por qué hay que reiniciar

`portfolio_manager/mt5_account_history.py` es **el mismo fichero** en el manager
(que lo usa al reanalizar, vía `read_native_account_history_bytes`) y en cada
agente (que lo usa al extraer). Commits hermanos en IC, AXI, RoboForex/`dev` y
Vantage; FUTURE omitido por congelación. La guarda de
`tests/node/test_node_runtime_fork_parity_live.py` exige ahora que cada copia
montada sea idéntica a la del manager: con la copia vieja en cualquiera de los
cuatro, falla.

Las ejecuciones ya guardadas llevan el comentario malo dentro de
`last_payload.real_trades`. ~~Para corregirlas hay que volver a ejecutar el
uso.~~ Ya no: ver la sección siguiente.

## Corregir el lector corrige lo guardado (2026-12-07)

Repetir la auditoría para arreglar una *lectura* no tiene sentido —y ese mismo
día las cuatro repeticiones de `audit-105` fallaron en el tester por motivos
ajenos—. El HTML nativo es el hecho observado y está atado a la ejecución por
su sha256; leerlo es criterio, y el criterio vive en el manager.

`live_audit_executions.recover_real_trades` ya rellenaba las ejecuciones sin
ninguna real. Ahora además **relee** las que dicen
`real_trades_source: native_terminal_report`, con el lector del manager, cada
vez que se analizan (con caché por sha y periodo: el HTML pesa megas). Las
reales que dio la API no se tocan, porque su comentario viene de cada deal. Si
el agente no contesta, se queda lo que publicó.

Reanalizando así la ejecución guardada `20261207_043224_161495`, **sin las 18
parejas manuales del perfil**, el comentario solo ya da lo que el usuario
corrigió a mano: T204→49284385 y T280→49291725, T186/T187 dejan de salir
«SIN REAL» (47845653 y 47858920, `tesla_003`), T288 pasa a la posición aún
abierta 49617169 abierta en el mismo segundo y T237 a 47859105. Emparejadas
339→342, sin real 20→17.

Queda una pareja de la segunda pasada a mirar: T247 (09/11 16:32) se lleva
48999920, abierta el 23/11, la real que antes robaba T280.

## Lo que no se tocó

La segunda pasada (`attributed_assignment`) sigue sin límite de tiempo. Con el
comentario bien, T280 y T288 dejan de necesitarla, y el usuario confirmó que
las parejas de Airbus que forma (T160, T165, T177) son correctas.
