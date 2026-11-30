# Las citas de cuentas se apartan de las auditorías (2026-11-30)

El agente tiene **un** candado para auditar y para sondear (`is_running` en
`manager_node_runtime/live_audit_state.py`): el recurso es la cuenta guardada
de cada terminal. Quien llega segundo recibe 409 «Ya hay una auditoría o un
sondeo utilizando las terminales del nodo».

| Quién lanza | Se apartaba de | Ahora también de |
| --- | --- | --- |
| Cron de auditoría (`live_audit_watch.tick`, recuperación incluida) | auditorías y sondeos en marcha | — |
| Sondeo diario (`live_account_watch.launch_due`) | otro sondeo | auditorías |
| Relectura del patrimonio (`live_account_wealth_watch.node_busy`) | pruebas (`job`) y sondeos | auditorías |

Las pruebas, las comprobaciones manuales y los arreglos **no** chocan: el
agente los encola detrás de la auditoría (`node_jobs_queue`), no los rechaza.

## Lo que pasó

El manager arrancó a las 07:18 con la auditoría del sábado y la relectura del
domingo pendientes. Las dos entraron en la primera vuelta de cada nodo, con
segundos de diferencia: Vantage a las 07:18:18 / 07:18:23, AXI y RoboForex a
las 07:23 / 07:24 en cuanto sus agentes contestaron. `node_busy` sólo miraba
`GET /api/v1/status`, cuyo `job` es el trabajo de pruebas: las auditorías viven
en `GET /api/v1/live-audits`. Los tres 409 se escribieron como relectura
fallida **con `completed_at`**, que es lo que `pending_window` lee como cita
cumplida, así que las tres quedaron cerradas hasta el domingo siguiente.

## Cómo queda

- `live_account_terminals.audit_running(node)`: sólo un «sí» del agente frena.
  Uno que no contesta o una respuesta rara se deja pasar; el candado de verdad
  sigue siendo el suyo.
- `live_account_terminals.rejected_as_busy`: el 409 solo no basta, porque el
  agente contesta 409 a cualquier `ValueError` o `RuntimeError`. Se reconoce
  por el texto «utilizando las terminales del nodo», igual en los cuatro
  runtimes.
- La relectura lanza con `wait_if_busy=True`: si aun así llega el 409 (el cron
  de auditoría corre en otro hilo y puede entrar entre la pregunta y el
  lanzamiento), `launch` devuelve `busy` sin escribir ni avisar y la cita queda
  en `waiting` con `BUSY_REJECTION`, sujeta al mismo tope de `wait_hours`.
- El diario no lanza mientras haya una auditoría y no gasta intento. Si el 409
  llega igualmente, cuesta un intento, como en el cron de auditoría.

Lo prueba `tests/live_audit/test_live_account_busy_terminals.py`.
