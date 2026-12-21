# «No usar excluidas ni sus familiares»

Petición del usuario (2026-12-21): en Crear, Mejorar y Arreglar del Portafolio
UBS, una casilla que no deje usar estrategias excluidas por cualquier motivo ni
a sus familiares, **dentro del bróker**.

## Qué saca del pool

La cuarentena UBS ya quitaba el fichero excluido (`candidate_rows(include_quarantined=False)`).
La casilla quita además:

| Qué | Cómo se reconoce |
| --- | --- |
| Lo excluido en cualquier cartera del bróker | ruta en `portfolio_quarantine` de cualquiera de sus memorias, o miembro guardado con `excluded_since` (incluidas las manuales, que no pasan por la cuarentena) |
| Sus copias con otro fichero | misma huella de `portfolio_shared.strategy_signature`, **sin el bot**: la manual lo guarda y la cuarentena UBS no, y con él no casaban nunca |
| Sus hermanos | misma `candidates.seed_path` y mismo símbolo, el mismo criterio de `sibling_candidates` al excluir |

Una copia encontrada por huella arrastra también a sus hermanos. La semilla de
una excluida se lee de `candidates` y no de `candidate_rows`: con veredicto
perdió sus etapas y ya no está en el pool.

Sólo se abre el `.set` de un candidato si comparte símbolo y timeframe con
alguna excluida, como hace el resumen de compartidas.

## Qué no toca

- En Mejorar las originales y en Arreglar las no excluidas siguen siendo
  obligatorias aunque sean familiares de una excluida: el filtro va sobre las
  candidatas nuevas, que es el pool.
- Grid tiene su propia cuarentena y no tiene la casilla.
- El mensual sigue congelado y no la tiene.
- Otro bróker no cuenta: todo sale de un `PortfolioSource`.

## Dónde vive

- `portfolio_source_families.PortfolioSourceFamiliesMixin.without_excluded_families`,
  un mixin de `PortfolioSource` entre `portfolio_source_quarantine` y
  `portfolio_source_saved` en la pila. Es método del source porque
  `portfolio_generation` va por debajo de `portfolio_shared` y no puede
  importarlo, ni siquiera dentro de una función: la guarda de capas mira todo
  el AST.
- Lo llaman `_eligible_generation_rows` y las dos `_candidate_rows_for_improvement`
  (base y cadena; Arreglar usa la de base).
- El ajuste es `exclude_excluded_families`, apagado por defecto. Está en
  `BOOLEAN_SETTINGS`, se guarda en los inputs y se hereda: en Mejorar viaja en
  `improvement_inherited_overrides` (`IMPROVEMENT_INHERITED_KEYS`).

Todo lo ejecuta el manager con contratos ya existentes del nodo: no hay nada que
portar a `manager_node_runtime/`.
