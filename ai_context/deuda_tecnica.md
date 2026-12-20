# Deuda técnica

Problemas ya diagnosticados que se dejan sin arreglar a propósito. Cada entrada
dice qué falla, por qué, qué habría que hacer y dónde. Al arreglar una, se
borra de aquí en el mismo commit y se deja anotado en la nota de su tema.

## El runner confunde un tester que muere al arrancar con uno bloqueado

**Anotada el 2026-12-20.** Pendiente por decisión del usuario.

**Qué pasa.** Si el agente de pruebas de MT5 (`metatester64`) muere a los pocos
milisegundos de empezar el test, el terminal se queda esperando un resultado que
no va a llegar. El runner no lo distingue de un atasco: espera al watchdog
(`stall_after=300s`), reintenta igual y acaba con

```
ERROR: MT5 Model=4 volvio a bloquearse tras el reintento automatico.
```

En ese caso el mensaje es falso y los reintentos no sirven. La auditoría #2 de
Vantage RAW perdió así las citas del 6 y del 19 de diciembre de 2026: cuatro
intentos de ~12 min cada uno, sin ninguna posibilidad de salir bien.

**Cómo se reconoce.** No en el journal del terminal, sino en el del agente,
`%APPDATA%\MetaQuotes\Tester\<hash>\Agent-127.0.0.1-300N\logs\<fecha>.log`:
`bad container found`, `rates base receive error` y `test ... thread finished`
sin `final balance`. La causa y el arreglo manual (apartar
`Tester\<hash>\bases\<servidor>\history\<símbolo>\*.hcs` con MT5 cerrado) están
en `model4_watchdog_mata_su_propia_sincronizacion.md`.

**Qué habría que hacer.**

1. Leer el log del agente de la pasada en curso, no sólo el journal del
   terminal. Si aparece `rates base receive error`, o `thread finished` sin
   `final balance`, dar la pasada por muerta al momento, sin esperar al
   watchdog.
2. Fallar con un motivo que lleve a la causa: símbolo, servidor, la fecha del
   `bad container` y la ruta del almacén `.hcs` afectado.
3. Opcional: apartar ese almacén y reintentar **una** vez, que es exactamente el
   arreglo manual que funcionó. Sólo si el `metatester64` de la pasada ya no
   existe, porque uno vivo vuelve a escribir el almacén viejo.

**Dónde.** `backtest/runner.py` (`_after_watchdog` y el bucle de intentos) y
`backtest/reports.py`, en los checkouts de IC, AXI, RoboForex/`dev` y
Vantage/`vantage`. Es un commit hermano por checkout; FUTURE no se toca mientras
esté congelado. Cada agente necesita reinicio para cogerlo.

**Relacionado, visto en el mismo diagnóstico:**

- Las cuatro ejecuciones fallidas del 19-dic no dejaron carpeta en
  `runtime/<nodo>/live_audits/audit_<uso>/` (la del 6-dic sí, con sus
  `watchdog_attempt_N`). Sin ella, la única evidencia fueron los logs del propio
  MT5. Falta averiguar por qué.
- `prepare_model4_history_preflight` deja `*.model4-preflight-<pid>-<ns>.bak`
  en `bases\<servidor>\history\<símbolo>\` del terminal si el runner muere entre
  la rotación y `finish_model4_history_preflight`. Nada los recoge: en Vantage
  había tres del 12-dic, unos 60 MB.
- En `live_audit.html`, el botón «Auditar ahora» se rehace en cada sondeo de
  estado, y un clic puede caer sobre el botón que se acaba de quitar y perderse
  sin aviso. Pasó el 2026-12-20 con el uso en estado final.

## El DD histórico de Carteras no está decidido: balance o equidad, y de qué reporte

**Anotada el 2026-12-20.** Pendiente por decisión del usuario.

**Qué pasa.** La columna «DD histórico» de Carteras (y con ella «Riesgo DD
máx.» cuando no hay Excel de autolote, y la columna «DD histórico 0,01» de
Portafolio UBS, UBS mensual y manuales) usa la **reducción máxima de la
equidad** del reporte MT5. El usuario mide su DD histórico con la **reducción
máxima del balance** y no salen iguales. Caso medido: US30_VOL_M15_c_g001_s005_v001
de Port_Prop_ICT (IC #62, lote 0,60, saldo 6.318,59 €):

| Número | De dónde sale | A 0,1 lotes | A 0,01 |
| --- | --- | --- | --- |
| 9,70 (lo que enseña hoy) | equidad, ICTrading, tramo Robustez 2025-2026 | 97,02 | 9,70 |
| 5,23 (columna «Valle máx.») | balance, ICTrading, peor tramo | 52,30 | 5,23 |
| 7,35 (el del usuario) | balance, CapitalPointTrading-Demo, pasada continua 2020-01-01 → 2026-06-01 | 73,52 | 7,35 |
| 9,50 | equidad, ese mismo reporte de CapitalPoint | 94,97 | 9,50 |

Tramos de ICTrading para esa estrategia (balance / equidad a 0,1): Base
2020-2024 39,15 / 57,84; Robustez 2025-2026 52,30 / 97,02; Final Tick 6M
52,30 / 79,22.

**Por qué no está decidido.**

- El manual de UBS (v9.8, OneChartSetup) sólo dice «max historical drawdown»,
  en $, a 0,01 lotes; en índices, oro y Bitcoin, backtest a 0,1 y dividir entre
  10. No dice balance ni equidad ni qué línea del reporte. La parte de los
  métodos de riesgo no se pudo leer literalmente (página cortada).
- La reducción máxima del balance **es** el valle de los cierres: el balance
  sólo se mueve al cerrar. Con los reportes de ICTrading, pasar a balance deja
  «DD histórico» igual que «Valle máx.» (5,23).
- El 7,35 sale de una pasada continua 2020-2026 en otro bróker. El manager no
  tiene ese reporte: ICTrading sólo guarda tramos (`*.htm`, `robust_*`,
  `tick6m_*`, `ohlc*`) y ninguna pasada continua 2020-2026.

**Qué habría que hacer**, según lo que elija el usuario:

1. Balance con los reportes que hay: tomar `maximal_drawdowns_from_report(report)[0]`
   en lugar de `[1]` (peor tramo) y decidir si «Valle máx.» sobra o se queda.
2. Pasada continua 2020-2026: que el agente genere y guarde un reporte de toda
   la historia por miembro, y medir sobre él (balance o equidad, a decidir).
3. Dejar la equidad y explicarlo en el tooltip, si el usuario lo acepta.

**Dónde.** `mt5_manager/live_account/live_account_wallet_lots.py`
(`_equity_drawdown`), `static/portfolio/portfolio_historical_dd.js`
(`max_equity_dd_001` por unidad), `mt5_manager/portfolio/portfolio_manual_reports.py`
(`_historical_dd_001`) y los tooltips de `static/live_account/carteras.html` y
`carteras_strategies.js`. Contexto en `carteras_comerciales.md`. Sólo manager:
no toca ningún agente salvo la opción 2.
