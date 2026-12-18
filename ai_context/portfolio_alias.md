# Alias adicional de Portafolio UBS

- El alias es una etiqueta humana opcional; no sustituye `portfolios.id`, `name`,
  `portfolio_uid` ni el linaje de mejora.
- Se guarda en `metrics_json.inputs.portfolio_alias` para evitar una migración de
  esquema y para que sobreviva a reoptimización/completado, que reconstruyen los
  inputs guardados.
- Solo pertenece a `full_history`. El mensual continúa congelado y Grid mantiene
  su interfaz independiente.
- La escritura remota la ejecuta el nodo propietario mediante
  `POST /api/v1/portfolios/alias`. En `dev`, la implementación efectiva está en la
  copia ICTrading `manager_node_runtime/`; `mt5_manager/node/node.py` es únicamente el
  nodo local de pruebas.
- El texto se recorta en los extremos, colapsa espacios, admite borrado con cadena
  vacía y tiene un máximo de 80 caracteres.
- La portada también lo muestra y lo deja editar en cada tarjeta. Lo lee por
  `GET /api/nodes/<id>/portfolio-aliases?ids=…`, que devuelve solo las etiquetas
  de los portafolios pedidos: el sondeo de 60 s no puede abrir la memoria del
  agente, y `saved_portfolios` arrastraría `metrics_json` de la tabla entera.
  El navegador lo pide una vez por nodo y repinta al guardar; la escritura es la
  misma de siempre, `POST …/portfolio-manager/alias`.
- «Cuentas en real» reutiliza esa misma ruta y muestra el alias en la etiqueta
  de cada portafolio asociado a la cuenta. Conserva `deployment_name` como
  respaldo y como `title`, pero no vuelve a abrir la memoria UBS en cada
  refresco: pide los aliases una vez por nodo y los mantiene en memoria hasta
  recargar la página.
- La exportación escribe `Alias:` en el resumen y la importación lo reinserta en
  todas las propuestas reconstruidas, por lo que la etiqueta vuelve con el
  portafolio sin alterar su identidad técnica.
- «Análisis de auditoría» toma el alias de la ficha que ya lee para resolver
  las exclusiones. Lo muestra en el encabezado junto al número y el modo, y
  en el título de la pestaña. Si la ficha no está disponible, usa el número.
