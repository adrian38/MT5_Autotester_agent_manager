# Carteras comerciales (2026-12-18)

Carteras reúne por login y servidor los portafolios asociados a una cuenta
comercial. El inventario parte de los usos en real del sondeo. Un portafolio
copiado desde otro broker se puede enlazar con el comentario de apertura en
esta cuenta, eligiendo su agente, ámbito e ID. Por ejemplo, en la cuenta de
Profalgo, `p280` identifica a `Port_Prop_ICT`.

El mapa vive en `live_accounts/wallets.json` al lado del archivo del sondeo.
Compara el comentario completo, normalizando espacios y mayúsculas. Cada
comentario tiene un único destino por cuenta y puede quedar sin asignar.
La auditoría individual conserva sus exclusiones por comentario y sus reglas.

La versión v8 del archivo pide una lectura de toda la vida de la cuenta.
Guarda las posiciones del informe nativo con su comentario de apertura y su
resultado neto observado. Para un cierre incremental sin comentario se
recupera el que ya constaba en una lectura del mismo ticket y cuenta. Si dos
nodos han leído la misma cuenta se usa una sola lectura. Una lectura de una
cuenta alternativa se distingue por su propio login y servidor.
