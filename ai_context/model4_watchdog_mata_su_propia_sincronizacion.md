# El watchdog de Model=4 mataba la sincronización que él mismo forzaba

**Esto no vive en este repositorio.** El runner del tester es de los agentes
(`run_tests_watchdog.py`, `run_tests_runner.py`, `run_tests_reports.py`); aquí
no hay copia, y `rg` sobre el manager no encuentra nada. Se apunta igual porque
el síntoma llega a la campana del manager como «Auditoría fallida» y la
siguiente vez se va a diagnosticar desde aquí.

## El síntoma

El 20 de octubre de 2026 cayeron tres auditorías de AXI (#67, #105, #109) con:

```
Strategy Tester terminó con código 1: ERROR: MT5 Model=4 volvió a bloquearse
tras el reintento automático.
```

Todas se recuperaron solas en el reintento del cron, así que el daño fue ruido
en la campana y una hora larga de reloj, no datos perdidos.

## La causa: dos mecanismos que se contradicen

- `prepare_model4_history_preflight` **aparta a propósito la caché M1** del
  símbolo (`bases/<servidor>/history/<símbolo>/*.hcc`) para que MT5 tome el
  camino resistente de sincronizar M1 antes de pedir ticks reales. Sin eso, MT5
  arranca la descarga de ticks dentro de una ventana de ~400 ms en la que se
  reconecta, la cancela y escribe un reporte de 0 barras / 0 ticks.
- El detector de Model=4 medía progreso con **dos** señales: que el journal del
  tester se volcara a disco, y que crecieran los `.tkc` de
  `bases/<servidor>/ticks/`.
- La sincronización M1 **no hace ninguna de las dos**: escribe los `.hcc` que el
  preflight acababa de apartar. Así que el detector confundía con un atasco el
  trabajo que él mismo había pedido y mataba el terminal a los 40 s.

El log lo ordena solo, y la pista es cuánta caché hay que rehacer:

| Símbolo | Años en caché | Resultado |
| --- | --- | --- |
| `XAUUSD.sa` | 2014–2026 | muere en los dos intentos → auditoría fallida |
| `USDJPY.sa` | 2015–2026 | muere en el primero, pasa en el segundo |
| `BTCUSD.sa` | 2024–2026 | pasa a la primera |
| `ETHUSD.sa` | 2024–2026 | pasa a la primera |

En los dos intentos de `XAUUSD.sa` los `.tkc` se quedaron clavados en
`36 ficheros / 526,2 MB`: cero descarga de ticks, porque MT5 todavía estaba en
M1. El segundo intento ya dobla el plazo (`kick_after` × 2 = 60 s) y tampoco
llegó.

## El arreglo

El runner pasa al watchdog los `.hcc` que el preflight apartó
(`history_targets`) y rehacerlos cuenta como progreso. Un atasco de verdad sigue
disparando: si no se mueven ni los ticks, ni el journal, ni el histórico, la
firma no cambia, y por encima siguen el `stall_after=300s` y el
`max_runtime=1800s`.

Cuatro commits hermanos, porque el fichero era **idéntico byte a byte** en las
cuatro copias: AXI `3b029a5`, IC `e8a2acd`, FUTURE `49fc819`, RoboForex/dev
`a070020`. **Cada agente necesita reinicio** para cogerlo.

## Para la próxima

- `running_terminal64_count=10` en ese log: diez terminales MT5 vivos en la
  máquina. No es la causa —el detector mata por señal, no por lentitud— pero sí
  alarga cada sincronización y acerca cualquier plazo.
- La evidencia del fallo **no está en el estado del uso**: el reintento
  sobrescribe `log_lines`. Está en el disco del agente, una carpeta por
  ejecución: `runtime/<nodo>/live_audits/audit_<uso>/<marca>/runner.log`, con
  los journals del tester al lado como `watchdog_attempt_N`.
- `prepare_model4_history_preflight` rota **todos** los años del símbolo, no los
  del periodo auditado. Con el arreglo ya no mata, pero sigue siendo una
  resincronización de una década para auditar dos semanas. Si algún día estorba,
  ahí está el siguiente recorte; su docstring explica por qué rotar sólo el año
  del `ToDate` no bastaba.

## Segunda causa, mismo mensaje: el almacén del agente de pruebas, corrupto

Vantage RAW, auditoría #2, del 6 al 19 de diciembre de 2026. Falló en las
citas del 6 y del 19 —en esta última, en los cuatro intentos— con el mismo
«volvió a bloquearse». **No es un atasco y reintentar no sirve.** El test muere
a los 25 ms y el terminal se queda esperando a un agente que ya terminó, hasta
que salta el `stall_after=300s`.

**Dónde mirar.** No en el journal del terminal (`Terminal\<hash>\Tester\logs`),
que sólo enseña el «testing of…» y, 5,5 min después, el relanzamiento. La
causa está en el log del agente de pruebas,
`%APPDATA%\MetaQuotes\Tester\<hash>\Agent-127.0.0.1-300N\logs\<fecha>.log`:

```
XAUUSD+ 2025.03.25, bad container found, must be resynchronized
XAUUSD+,H1: history cache ... contains 1330 bars from 2025.01.02 to 2025.03.24
License found!  EA starting up
XAUUSD+: rates base receive error        (x4)
test ... thread finished                 ← sin «final balance»
```

En cada pasada el agente arregla un trozo y se vuelve a morir, así que la fecha
del «bad container» **avanza** entre pasadas (24-mar → 9-abr → 23-abr → 1-may).
Ésa es la firma: si la fecha se mueve aunque se limpie el terminal, el dañado es
el almacén del agente.

**Qué estaba roto.** El agente no lee los `.hcc` del terminal: tiene su propio
almacén por servidor en `Tester\<hash>\bases\<servidor>\history\<símbolo>\*.hcs`.
El de `VantageMarkets-Live 10` era del 6-dic 00:35, la noche del primer fallo.
Live 14, en el mismo terminal, tiene el suyo y estaba sano: por eso una prueba
manual con otra cuenta del mismo bróker funcionaba y con la de la auditoría no.

**Lo que no era**, comprobado:

- Los `.hcc` del terminal. Apartarlos obligó a MT5 a descargarlos de nuevo, y
  quedaron del mismo tamaño byte a byte, y el agente siguió fallando igual.
- El preflight de Model=4. Una prueba manual, que no pasa por el runner, se
  colgaba igual.
- Mantenimiento del servidor. Live 10 autorizaba y entregaba M1 en 2,7 s.

**Arreglo (2026-12-20).** Con el MT5 cerrado —si queda un `metatester64` vivo
puede volver a escribir el almacén viejo—, apartar
`Tester\<hash>\bases\<servidor>\history\<símbolo>\` entera. Los ticks
(`...\ticks\<símbolo>`) no hace falta tocarlos. En la siguiente pasada el agente
rehízo `2025.hcs` y `2026.hcs`, recibió el H1 entero y llegó a
`final balance` en 54 s.

**Restos que conviene saber.** En `Terminal\<hash>\bases\...\history\XAUUSD+`
había tres `*.model4-preflight-<pid>-<ns>.bak` del 12-dic: un runner que murió
entre la rotación y `finish_model4_history_preflight`. No eran la causa, pero
nada los recoge.

El runner del agente sigue sin distinguir este caso: con `rates base receive
error` o `thread finished` sin `final balance` en el log del agente debería
fallar al momento con ese motivo, en vez de esperar al watchdog y reintentar.
