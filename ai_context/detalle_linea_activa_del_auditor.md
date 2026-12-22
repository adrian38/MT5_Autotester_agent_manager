# Detalle del portafolio: la línea activa del auditor

Petición del usuario (2026-12-22): en la tabla de estrategias del detalle UBS,

- **verde** la estrategia que ya lleva el portafolio de la misma línea
  (arreglos y mejoras) que el auditor tiene activo;
- **amarillo** la que ése no lleva: la nueva.

Va **por estrategia, no por lote**: un lote cambiado sigue en verde. La
excluida sigue en rojo, por encima de los dos colores.

Misma petición, mismo día: la columna Unidades sale de esa tabla y entra «Lote
anterior», el lote de la base del arreglo o la mejora (`annotate_previous_lots`).

## Qué decide cada cosa

| Pregunta | Respuesta | Dónde |
| --- | --- | --- |
| ¿Activo en el auditor? | Uso marcado como real o seleccionado; uno sólo guardado no | `portfolio_active_line.audited_portfolios` |
| ¿Misma línea? | Misma familia de `portfolio_shared._superseded` | `_families` |
| ¿Misma estrategia? | Mismo fichero o misma `strategy_signature` | `_identity` |
| ¿Paquete A/M/C? | Sólo la variante del uso | `_active_strategies` |

Medido en AXI ese día: el #123 (línea de #100 a #126) contra el #105, que opera
en real, salen 7 en verde y 9 en amarillo, en 0,6 s.

## Por qué en la ruta y no en `saved()`

`PortfolioCoordinator.saved` también lo llama el auditor
(`live_audit_lineage.audit_lineage`), y marcar abre cada `.set`. Por eso lo hace
`manager_portfolio_routes._saved_with_active_line`, sólo para la pantalla y sólo
cuando el manager ve la memoria del agente (`portfolio_project_dir`). Por el
camino del nodo el detalle llega sin colores. Un fallo al marcar tampoco lo
tumba: el detalle sale igual, sin colores.
