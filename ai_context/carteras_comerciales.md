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
