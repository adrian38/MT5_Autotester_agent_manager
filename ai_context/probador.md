# Probador

Petición del usuario (2026-12-22): un botón «Probador» en el menú, debajo de
«Generación», que abre una pantalla con las estrategias que quiere probar antes
de pasarlas a real.

- Se añaden con «Probar» en la tabla de estrategias del detalle UBS
  (`portfolios.js`, `testStrategy`). Sólo en el ámbito `full_history`.
- La pantalla (`/probador.html`) enseña una tabla por portafolio, titulada con
  su alias (sin alias, con su número y su nombre), dentro de cada bróker.
- «Exportar .set» descarga el `.set` con `EA_Comment=<nombre del fichero sin
  .set>`. El usuario dijo «la key de comments»: en los `.set` del pipeline la
  única clave de comentario es `EA_Comment` (comprobado en AXI ese día).
- Sólo cambia `EA_Comment`; el lote no se toca, como en la exportación del
  portafolio. La tabla enseña el lote del portafolio. La codificación (UTF-16
  con BOM en los del pipeline) y los saltos de línea se conservan.
- MT5 recorta el comentario de la orden a 31 caracteres, y los nombres de set
  suelen ser más largos: en la operación sólo se verá el principio.

## Dónde vive

| Pieza | Fichero |
| --- | --- |
| Almacén y reescritura del `.set` | `mt5_manager/portfolio/portfolio_tester.py` |
| Rutas (`/api/tester`, `/add`, `/remove`, `/export`) | `mt5_manager/manager/tester_routes.py` |
| Pantalla | `static/portfolio/probador.{html,js,css}` |

La lista es del manager: `strategy_tester.json` junto a
`live_audit_settings.json`. No escribe en ninguna memoria UBS ni en el árbol de
un agente, y el `.set` original no se toca: se reescribe la copia que se
descarga. Lo apartado lo lee el servidor del portafolio guardado; la pantalla
sólo manda el número de portafolio y el `set_path`. Hace falta que el manager
vea la memoria del agente (`portfolio_project_dir`).
