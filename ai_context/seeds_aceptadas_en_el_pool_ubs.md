# Seeds aceptadas en Final Tick 6M dentro del pool UBS

Petición del usuario (2026-12-21): en Crear, Mejorar y Arreglar del Portafolio
UBS, una casilla que permita usar las seeds, pero sólo las aceptadas al
terminar su etapa Final Tick 6M, como hace Experimenta Prop, y sólo las del
bróker.

## Qué seeds entran

Las mismas que `experiment_seed_sets.accepted_seed_rows(require_final_tick_6m=True)`:

- `seed_scores`: `active=1`, `accepted=1`, `status='accepted'`;
- su sonda `seed_final_tick` en `accepted` o `pending_ohlc_trades` (la sonda
  OHLC de un mes sin operaciones no es un rechazo, igual que en candidatas);
- su `seed_final_tick_6m` en `accepted` con `accepted=1`, **sobre el mismo
  fichero**: `seed_mtime` y `seed_size` iguales a los de la sonda.

El SQL está repetido en `portfolio_source_seeds._accepted_seed_sql` porque
necesita más columnas (informes y fechas del 6M) y porque `portfolio` no debe
importar de `experiment`, que ya importa de `portfolio`. Lo ata
`tests/portfolio/test_accepted_seeds_in_pool.py`, que compara los dos
conjuntos. Medido el 2026-12-21: AXI 145 y 145, RoboForex 133 y 133.

Después, como en Prop: fuera las de cuarentena, y una seed que ya está como
candidata (`robust_AAAAMM_<seed>`) no entra dos veces, gana la candidata.

## Cómo entran al embudo

Una seed no tiene el par IS/OOS: tiene su backtest propio, una pasada
2020-01-01 → mayo de 2026. Viaja en `single_pass_report_path` y el cargador
UBS la parte por año, el mismo camino que un set manual en real
(`portfolio_active_strategies_filter.md`). **El tramo 2025-2026 no es un fuera
de muestra reservado**, y el aviso del pool lo dice.

Su Final Tick 6M ocupa el sitio del de una candidata (`final_tick_report_path`,
`final_tick_to_date`), así que «3 meses positivos», el aporte mínimo 6M y la
recuperación reciente la miden igual. Todos los demás filtros (grupos,
símbolos deshabilitados, Grid OFF, sets usados, portafolios activos, mínimo de
operaciones y «No usar excluidas ni sus familiares») se aplican después, igual
que a las candidatas.

`source_seed_path` es la propia ruta de la seed: así forma familia con sus
hijas, y excluir una hija deja fuera a la seed cuando la otra casilla está
marcada, y al revés.

Medido el 2026-12-21: cargan las 145 de AXI y las 133 de RoboForex; con 100
operaciones mínimas quedan 102 y 76. Leer sus informes en frío tarda unos dos
minutos por bróker.

## El miembro guardado

Una estrategia cargada de una pasada única guarda el mismo fichero como
informe base y de robustez. Leído como par, contaría dos veces todo el
histórico al recargarla (detalle, Mejorar, Arreglar).
`_RobustSetLoader._candidate_report_paths` trata ahora un par de un solo
fichero como pasada única. En las memorias de AXI, RoboForex e ICTrading no
había ninguna asignación así, así que no cambia nada guardado.

## Dónde vive

- `portfolio_source_seeds.PortfolioSourceSeedsMixin`, entre
  `portfolio_source_inventory` y `portfolio_source_quarantine` en la pila.
- Lo llaman `_eligible_generation_rows` y las dos `_candidate_rows_for_improvement`.
- El ajuste es `include_accepted_seeds`, apagado por defecto, guardado y
  heredado como `exclude_excluded_families`.

Lo ejecuta el manager: nada que portar a `manager_node_runtime/`. Experimenta
Prop no cambia.
