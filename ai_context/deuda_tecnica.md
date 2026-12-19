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
