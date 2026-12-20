# Cuenta real MT4 en una cartera manual (2026-12-20)

`axi_select_1` es una cartera manual creada en el agente de RoboForex, y el EA
(el gecko) que la opera corre en una **MT4** de RoboForex, no en ninguna MT5.
Hasta aquí el auditor sólo sabía sacar las reales por la API de MT5, así que
ese uso no tenía de dónde leerlas. El usuario añadió `[MT4Terminal.1]` al
agente de RoboForex y pidió poder elegirla sólo en las carteras manuales; el
tester se queda como estaba.

## El contrato

- El perfil del uso lleva `source_terminal` (`mt5` por defecto, o `mt4`),
  normalizado en `live_audit_settings_schema.py`. Viaja al nodo con el resto
  del perfil: no está en `MANAGER_ONLY_PROFILE_KEYS`.
- `live_audit.js` sólo pinta el selector «Terminal de la cuenta real» cuando
  la fila del portafolio trae `manual_portfolio`; en cualquier otro portafolio
  `readCard` manda `mt5` aunque el perfil guardado dijera otra cosa.
- El agente vuelve a comprobar que el portafolio es manual antes de abrir la
  MT4 (`manager_node_runtime/live_audit_mt4_source.py` de RoboForex), porque el
  manager no sabe al normalizar el perfil qué portafolio es manual.
- `run_payload` (botón «Auditar ahora») se niega a lanzar un uso MT4 contra un
  agente que no anuncie `capabilities.live_audit_mt4_source`: uno sin portar
  ignora el campo y entra por la API de MT5 con la cuenta de la MT4. El cron
  (`live_audit_watch.launch`) no consulta capacidades; contra un agente viejo
  el uso fallaría al no confirmar el login en MT5, no publicaría reales falsas.

## El lector

`portfolio_manager/mt4_account_history.py` lee el Statement nativo de MT4 y
devuelve lo mismo que `mt5_account_history.py` (`closed`, `open_at_end`) más
`points` y `currency`. Es **el mismo fichero** en el manager y en el agente;
lo vigila `tests/node/test_mt4_reader_parity.py`. No se metió en
`mt5_account_history.py` porque ése tiene que ser idéntico en los cinco
checkouts y el cambio sólo hace falta en RoboForex.

Lo que tiene el Statement que obliga a un lector propio, medido sobre los
informes MT4 reales de `account_snapshots/` de AXI:

- El comentario del EA no está en ninguna columna: va en el `title` de la
  celda del ticket, y MT4 le pega el motivo del cierre (`adrian_p1[sl]`). Se
  quita `[sl]`, `[tp]` y `[so: …]`.
- El símbolo sale en minúsculas (`xauusd`). Se sube sólo la raíz: un sufijo de
  cuenta en minúsculas es lo que `normalize_set_symbol` quita, y subirlo lo
  convertiría en otro símbolo.
- MT4 no da el `point`, pero escribe cada precio con los dígitos del símbolo
  (`160.737`, `3642.49`, `1.16541`); de ahí sale `symbol_points`, que es lo
  que escala la tolerancia de precio en la comparación.
- Las órdenes pendientes canceladas y los apuntes de caja viven en la misma
  sección con otro ancho de fila; sólo cuentan las de tipo `buy`/`sell`.

El manager despacha por contenido (`is_mt4_statement`) en
`live_audit_executions._native_history`, que es donde relee las reales al
reanalizar, y en `live_audit_autolot._raw_deals`, que saca el saldo para el
autolote con `raw_deals_from_mt4`.

## Lo que no se tocó

- El motor de referencia del manager (`live_audit_extraction.py`) no sabe de
  MT4: el que corre es el del agente.
- AXI, IC y Vantage no tienen el extractor. Si otra cartera manual lo necesita
  en otro broker, se porta `live_audit_mt4_source.py`, el lector y la entrada
  de `_extract_real_account`, y la paridad lo exige idéntico.
- El sondeo de cuentas (`live_account_snapshot`) ya leía MT4 por su cuenta; su
  terminal se elige en la pantalla de cuentas, no en el uso de la auditoría.
