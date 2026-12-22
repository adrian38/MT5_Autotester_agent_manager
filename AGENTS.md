# Instrucciones para agentes

## Alcance obligatorio

- Este repositorio es `MT5_Autotester_agent_manager`.
- **Todos los checkouts de agente montados en el equipo son escribibles, en
  cualquier rama.** El usuario lo autorizó el 2026-10-16; antes sólo lo era la
  copia de ICTrading y sólo en `dev`. Ya no hay matriz de escritura por rama: la
  rama del manager no decide dónde se puede escribir.
- Las rutas cambian de equipo, así que no se escriben aquí: están en `CLAUDE.md`,
  que es lo que depende de la máquina. Confirmarlas antes de usarlas.
- **La copia del agente se debe modificar** cuando el comportamiento pedido se
  ejecuta en su `manager_node_runtime/`. Un cambio equivalente en
  `mt5_manager/node/node.py` o `live_audit_engine.py` **no** lo sustituye.
- Poder escribir no es poder reiniciar. Parar o reiniciar un agente lo hace el
  usuario; la entrega dice qué agentes lo necesitan y por qué.
- Preservar cambios ajenos; limitar cada modificación al objetivo pedido. La
  autorización amplía **la ubicación**, nunca el objetivo.
- Cada checkout tiene su rama y su commit: un cambio que toca varios agentes
  produce un commit hermano por checkout, y la entrega los nombra todos.

## FUTURE está congelado

- **No modificar el checkout ni la rama `future` hasta que el usuario avise
  expresamente que vuelve a estar habilitada.** La autorización general de
  escritura de la sección anterior no alcanza a FUTURE mientras dure esta
  congelación.
- Congelado significa: no editar archivos, no crear commits, no portar cambios,
  no cambiar configuración y no parar ni reiniciar su agente. Se puede leer
  para diagnóstico, siempre que la lectura no altere su árbol ni su runtime.
- Una tarea que afecte a «todos los agentes» se porta a IC, AXI,
  RoboForex/`dev` y Vantage/`vantage`; la entrega declara FUTURE omitido por
  congelación.
- El punto de partida congelado desde el 2026-10-21 es el commit `121831a`.
  Sólo una instrucción posterior y explícita del usuario levanta esta regla.

## Todo lo del manager se commitea en `main`

Este repositorio no tiene ramas de trabajo. Cada unidad se commitea en `main`,
que es donde está el código que se despliega. **Nada de ramas de sesión
(`claude/<nombre>`) ni de worktrees por sesión**: una rama paralela parece
trabajo terminado y no lo está, y nadie la ve hasta que el grafo de commits
delata la bifurcación.

Pasó el 2026-10-20: el arreglo de la primera ejecución del cron —el encadenado
que leía `last_result.period_end` y los usos con autolote que no se archivaban—
se quedó una noche en `claude/keen-kowalevski-df0086`, dentro de
`.claude/worktrees/`, mientras `main` seguía con otros tres commits. Se integró
después con `git cherry-pick` (96cdbc0), sin conflictos pero con tres ficheros
ya tocados por medio.

- Si una sesión arranca con worktree, no se da por terminada hasta que su
  trabajo está en `main` y el worktree ya no existe: `git worktree remove` y
  `git branch -D`.
- **Un worktree vivo rompe la verificación.** `tools/source_files.py` recorre el
  árbol entero, así que con `.claude/worktrees/<algo>/` delante
  `tools.undefined_names` ve dos copias de cada fichero y
  `test_only_the_declared_facades_may_use_star_imports` falla señalando rutas
  `.claude/worktrees/...` que no son del cambio. No se arregla metiéndolas en
  `SKIP_PARTS` —son código nuestro, y esa lista es para el ajeno—: se arregla no
  dejando worktrees.
- Esto no contradice «cada checkout tiene su rama»: eso vale para los agentes,
  que viven en `IC`, `future`, `AXI`, `dev` o `vantage`. El manager es `main`.

## El nodo NO ejecuta este repositorio

Tres reincidencias ya (pausa/reanudación, exclusión del 20-07, exclusión
múltiple mensual). Leer antes de tocar cualquier regla de guardado, exclusión o
escritura en la memoria UBS.

- `mt5_manager/node/node.py`, `scripts/run_node.bat` y `python -m mt5_manager.node` son un
  **señuelo**. Cada agente ejecuta su copia bifurcada en `manager_node_runtime/`,
  embebida en `app_ui.py` vía `manager_node_lifecycle.py`.
- La bifurcación está **renombrada**: ninguna búsqueda por símbolo ni
  `trace_path` la encuentra. Aquí `PortfolioSource` de `portfolio_service.py`;
  allí `exclude_portfolio_members_payload` de `manager_node_runtime/portfolio_save.py`.
- El grafo indexa **un** proyecto por consulta, así que no puede revelar la
  duplicación: por diseño dará una respuesta incompleta y convincente.
- Lo único que une las dos copias es el **texto del error o del mensaje al
  usuario**. Buscar por esa cadena en el proyecto del agente, no por el nombre
  de la función.
- Antes de dar por terminado un cambio del lado del nodo: *¿qué proceso ejecuta
  la línea que he cambiado?* Si escribe el agente, el cambio aquí no hace nada.
- Detalle y estado de cada port: `ai_context/node_runtime_is_forked_per_agent.md`.

| Guarda mecánica | Qué hace |
| --- | --- |
| `tests/node/test_node_runtime_fork_parity.py` | Falla si la copia del agente divergió del criterio del manager. Omite las copias no montadas y lo dice. |
| `tools/hook_node_fork_warning.py` | Hook `PostToolUse`: avisa al editar `portfolio_service.py`/`node.py` y también al revés. |
| Docstrings de `node.py` y de las dos `remove_member*_to_quarantine` | El aviso, en el punto exacto donde se edita. |
| `tests/node/test_guided_routing.py` | Compara **byte a byte** `guided_batches.py` y `guided_controller.py` con la copia de IC. |

**Esos dos ficheros de producción sólo se refactorizan cambiando las dos copias
a la vez**:
son el protocolo de los lotes guiados y tienen que coincidir. Están en
repositorios distintos, así que no es un commit sino dos hermanos, y hasta que
existan los dos la prueba está roja. Y **no
admiten ni un import nuevo**, porque el import tendría que existir también en el
runtime del agente: por eso la cola de `JobController` sigue siendo métodos que
delegan. Así se partió `validate_package`, que era la única función de
producción por encima del techo. Detalle en
`ai_context/ficheros_identicos_al_runtime_de_ic.md`.

Las pruebas propias de cada repositorio no tienen que ser idénticas y se
modifican sólo donde vive el contrato que comprueban. Después de cambiar el
protocolo o el pipeline guiado, ejecutar también en IC:

`python -m unittest tests.guided.test_prepared_candidates tests.guided.test_guided_node tests.guided.test_guided_http tests.manager_node.test_repair_phases`

Ésos son los módulos de la copia de IC, que repartió su `tests/` en
subpaquetes; AXI, RoboForex y Vantage siguen planas (`tests.test_guided_node`).
No hace falta elegir a mano: `tools.verify_project` los localiza por tema con
`tools.agent_projects.agent_test_module`, que encuentra las dos formas.

## Leer `ai_context/` antes de escribir código

**Experimenta Prop.** Antes de investigar, explicar, modificar, desplegar o
lanzar cualquier trabajo de Experimenta Prop o Portafolio Prop, leer completo
[`ai_context/prop_experiment_rules.md`](ai_context/prop_experiment_rules.md).
Actualizar ese archivo en el mismo commit que cualquier cambio del
laboratorio. Si el cambio conserva los acuerdos, anotar qué se cambió.

Es la primera consulta, no un buzón. Recoge trampas que ni el grafo ni `rg`
pueden mostrar porque no están en el código de este repositorio. Antes de tocar
un área: `rg -il <tema> ai_context/` y leer lo que salga. Las tres reincidencias
de arriba tenían la respuesta escrita y sin leer.

## Memoria de código obligatoria

`codebase-memory-mcp` no es opcional. Configuración de este equipo y solución de
sus dos fallos conocidos: `CLAUDE.md`.

1. Indexar el proyecto al empezar una tarea de código.
2. `search_graph` / `search_code` para localizar símbolos y flujos, **en lugar
   de** `rg` o `grep` para definiciones, implementaciones y relaciones.
3. `get_code_snippet` sólo con el `qualified_name` exacto que devolvió el grafo.
4. `trace_path` antes de cambiar código compartido. `mt5_manager/portfolio/portfolio_service.py`
   y el paquete `portfolio_manager/ubs_portfolio/` alimentan los dos scopes y los
   tres nodos: nunca asumir el alcance de un cambio ahí.
5. Reindexar tras cambios estructurales y volver a consultar el grafo.

Si la memoria no arranca, no admite la raíz o queda desactualizada, usar el
grafo existente sólo para orientarse y continuar con lectura directa y `rg` en
el área afectada y en el otro repositorio. Declarar la limitación en la entrega.
Nunca interpretar un resultado negativo del grafo como prueba de ausencia.

`rg`, `git` y PowerShell valen para búsquedas de ficheros y comprobaciones
mecánicas; no sustituyen el análisis con el grafo. Y el grafo cubre **un**
proyecto por consulta: un `trace_path` que sólo devuelve llamadores dentro de
`mt5_manager/` no demuestra que ahí esté el código que se ejecuta. Para todo lo
que escribe en la memoria de un agente, el grafo del manager no es la autoridad.

## Invariante UBS

- `Portafolio UBS` y `Portafolio UBS mensual` tienen interfaz, JavaScript y
  orquestación de cálculo separados.
- Comparten sólo las primitivas estables de carga, evaluación de riesgo,
  serialización y persistencia. Toda corrección común entra por ahí; la lógica
  estacional pertenece a `portfolio_monthly_service.py`.
- Al tocar el paquete `portfolio_manager/ubs_portfolio/` o
  `mt5_manager/portfolio/portfolio_service.py`, comprobar explícitamente **ambos** scopes.
- El pool válido exige las cuatro etapas aceptadas: candidato, robustez, Final
  Tick continuo y Final Tick 6M.
- El mensual conserva los metadatos de riesgo y auditoría al recortar la curva
  al mes objetivo.

## Invariante de la rama `dev`

- `dev` es la rama de pruebas. Lo único escribible del lado de los agentes es el
  nodo ICTrading de este equipo.
- Lo hace cumplir `mt5_manager/dev_branch.py`: `apply_manager_config` y
  `apply_node_config` fuerzan esa ruta, y `assert_writable` rechaza con
  `ValueError` cualquier escritura fuera de ella. Únicas excepciones, por no
  pertenecer a ningún agente: `runtime/` de este repositorio y el temporal del
  sistema (`writable_roots`).
- Todo punto de escritura nuevo hacia el proyecto de un agente pasa por
  `assert_writable`. Hoy el punto es `PortfolioSource.connect_memory(write=True)`.
- La carpeta de exportación **no** es dato de un agente: la elige el usuario y
  puede ser el Escritorio o un pendrive. `export_portfolio` usa
  `assert_export_destination`, que aplica la regla sólo si el destino cae dentro
  del proyecto del agente —donde va el destino por defecto, `<proyecto>/exports`—,
  así que un nodo de producción sigue sin poder escribir en su propio árbol.
- La condición es la rama, nunca el fichero de configuración. Fuera de `dev`,
  `main` incluida, las funciones devuelven la configuración intacta y el candado
  no comprueba nada: el merge no puede contaminar producción.
- No convertirlo en una lista de rutas prohibidas. Es una lista de permitidas:
  lo que no está permitido se rechaza.

## Dónde va cada cosa

Esto es una **aplicación**, no una librería que se publique, así que el paquete
vive en la raíz y **no** bajo `src/`: ese layout obliga a instalar el proyecto
antes de poder ejecutarlo, y aquí se arranca sobre el árbol tal cual. Lo que sí
es convención y aquí faltaba: la raíz sólo guarda manifiestos, y cada carpeta
tiene un dueño. Lo hace cumplir `tests/repository/test_repository_layout.py`,
que falla con el nombre del intruso y la carpeta que le toca.

Antes de dejar un fichero nuevo: *¿lo busca alguna herramienta en la raíz por
nombre fijo?* Si no, va a una carpeta. Las trampas de mover lo que sí va en la
raíz están en `ai_context/layout_del_repositorio.md`.

### La raíz es una lista cerrada

| En la raíz | Por qué no puede moverse |
| --- | --- |
| `pyproject.toml` | manifiesto de empaquetado; `setuptools` no lo busca en otro sitio |
| `Dockerfile`, `.dockerignore` | la raíz es el contexto de construcción, y `.dockerignore` sólo se aplica dentro de él |
| `docker-compose.yml`, `docker-compose.dev.yml` | Compose resuelve los bind mounts relativos contra su propia carpeta, y `manager_restart.py` los busca por nombre en `repo_dir` para reiniciarse |
| `Caddyfile` | lo monta el compose como `./Caddyfile` |
| `.env` | Compose lo lee de la raíz del proyecto y de ninguna otra |
| `.gitignore`, `.gitattributes`, `.mcp.json` | contratos de Git y del servidor MCP; el `.gitattributes` del repositorio entero sólo cuenta en la raíz |
| `README.md`, `AGENTS.md`, `CLAUDE.md` | lectura obligatoria; se descubren por nombre en la raíz |
| `manager.json`, `node.json` | configuración viva del equipo, ignorada por Git; es la ruta que documentan el README y los lanzadores |

Nada más. Un respaldo (`*.bak`), un volcado o un JSON de despliegue de una
máquina concreta **no** son manifiestos: van a `config/` si son configuración y
a `runtime/` si son desechables.

Y «no puede moverse» hay que ganárselo. `agent.md` estaba en esta tabla como
lectura obligatoria y no lo leía nadie: 268 bytes diciendo que las
instrucciones están en `AGENTS.md`. `.env.docker.example` estaba junto a `.env`
como si Compose lo necesitara ahí, y es una plantilla que sólo se copia a mano
una vez: vive con las otras dos (`manager.example.json`, `node.example.json`) en
`config/`. Los dos salieron el 2026-11-11, y la pregunta de la tabla no es «¿se
descubre por nombre?» sino «¿lo busca algo **de verdad** aquí?».

### Una carpeta por responsabilidad

| Carpeta | Qué va ahí |
| --- | --- |
| `mt5_manager/` | la aplicación: servidor del manager, nodo señuelo y sus estáticos en `static/`, los tres repartidos por dominio |
| `portfolio_manager/` | el motor de carteras, con `ubs_portfolio/` dentro |
| `ubs/` | espejo del paquete `ubs` del proyecto del agente; **el nombre es el contrato** y no se renombra |
| `tests/` | las pruebas, una carpeta por dueño; ningún `test_*.py` suelto |
| `tools/` | los comandos de verificación y mantenimiento de la tabla de «Las herramientas» |
| `ai_context/` | notas duraderas, con su línea en el índice |
| `config/` | plantillas `*.example.json` y la configuración por nodo de este equipo |
| `assets/` | dato de producción por broker (`<broker>_assets.ini`), que la imagen copia; **no** son estáticos de la interfaz |
| `docs/` | entregables para el usuario, como la plantilla de enlace manual |
| `scripts/` | lanzadores: `run_manager.bat` y `run_node.bat` de diagnóstico, y `start_manager.ps1`/`.bat`, que levanta el manager y los agentes |
| `runtime/` | generado y desechable: logs, estado y lo que se arrincona; ignorado |

### El código se agrupa por dominio, no por prefijo

`mt5_manager/` eran 167 módulos planos cuyo único agrupamiento era el prefijo
del nombre. Un prefijo no es estructura: `ls` devolvía 167 líneas, nada impedía
el módulo 168 sin dominio y para saber qué formaba el auditor real había que
leerse la lista entera. Desde el 2026-11-11 son diez subpaquetes, `static/` y
cinco módulos.

| Subpaquete | Módulos | Qué contiene |
| --- | --- | --- |
| `mt5_manager/portfolio/` | 54 | portafolios: generación, mejora, importación y persistencia |
| `mt5_manager/live_audit/` | 42 | auditoría de cuentas reales: emparejado, degradación y lotes |
| `mt5_manager/manager/` | 21 | proceso manager: configuración, rutas HTTP, servidor y arranque |
| `mt5_manager/live_account/` | 17 | cuentas reales: ingesta, inventario, series, patrimonio y presentación |
| `mt5_manager/node/` | 11 | el nodo de **este** repositorio, que ningún agente ejecuta |
| `mt5_manager/monthly_summary/` | 8 | resumen mensual: construcción, cobertura y evidencia |
| `mt5_manager/experiment/` | 10 | los dos laboratorios del millón: búsqueda, simulación, el pool de seeds y sus rutas |
| `mt5_manager/prop/` | 5 | experimentos de cuentas prop: pool, motor y perfiles |
| `mt5_manager/web_push/` | 4 | avisos push al móvil: sobre RFC 8291, VAPID y envío |
| `mt5_manager/manual_check/` | 2 | comprobación manual de estrategias nuevas |
| `mt5_manager/static/` | — | la interfaz que sirve el manager (HTML, JS y CSS) |

En la raíz del paquete quedan cinco módulos, y están ahí por no ser de ningún
dominio: `common.py` (las primitivas que usan todos), `dev_branch.py` (el
candado de escritura), `docker_entrypoint.py` (el arranque del contenedor) y los
dos ficheros congelados.

Cinco reglas, y las cuatro primeras son las que hacen que el reparto aguante:

- **El nombre del módulo no cambia al moverlo.** `live_audit_settings.py` sigue
  llamándose así dentro de `live_audit/`, y se importa
  `from mt5_manager.live_audit import live_audit_settings`. Quitarle el prefijo
  habría sido más bonito y habría roto a la vez las guardas que nombran ficheros
  y los `patch()` de las pruebas, sin añadir información: el prefijo ya decía el
  dominio.
- **El `__init__.py` de cada dominio está vacío a propósito.** Si reexportara su
  dominio, importar un submódulo arrastraría el resto y abriría ciclos reales:
  `live_account_watch` importa `manager_http`, y el manager importa
  `live_account_watch`. Un `__init__` cargado habría convertido eso en un
  `ImportError` por paquete a medio inicializar.
- **Los dos ficheros idénticos al runtime de IC no se mueven.**
  `guided_controller.py` tiene `from .node import read_settings, memory_path` y
  no admite ni una edición: desde un `guided/` ese import apuntaría a
  `mt5_manager.guided.node`, que no existe. Se quedan en la raíz del paquete y
  `node/__init__.py` reexporta esos dos nombres para que la línea congelada siga
  resolviendo. Es el único `__init__` con contenido, y ése es su motivo entero.
- **Nadie localiza un módulo construyendo su ruta.** Media docena de guardas
  hacían `ROOT / "mt5_manager" / f"{name}.py"`, y eso dejó de resolver de las
  dos maneras: con `FileNotFoundError` donde leía el fichero, y **en verde**
  comprobando la cadena vacía donde alimentaba un `glob`. Ahora se pide a
  `tools/package_layout.py`: `module_path`, `module_source` y `domain_sources`.
- **El arranque sigue siendo `python -m mt5_manager.manager`.** Lo sirve
  `manager/__main__.py`, dos líneas que llaman al `main()` de
  `manager/manager.py`; igual el nodo. Así el `Dockerfile`, los `.bat` y el
  `README` no cambian de comando, aunque el import sí:
  `from mt5_manager.manager.manager import ...`.

Al mover un módulo hay que mirar además tres cosas que el import no delata:

- **`Path(__file__)` cambia de profundidad.** Cinco módulos calculaban ahí su
  `STATIC_DIR` o la raíz del repositorio, y desde un dominio sobra un nivel.
- **Las guardas que citan sus imports**, no sólo su ruta: el criterio de que las
  dos pantallas de una cuenta midan con la misma primitiva exigía literalmente
  `from .live_account_performance import`, y el prefijo relativo depende de
  dónde viva el fichero.
- **Repartir un import con paréntesis entre dos dominios alarga el fichero.**
  `live_account_ingest.py` se pasó del techo de 600 líneas por seis.

Lo hace cumplir `tests/repository/test_repository_layout.py`: módulo nuevo en la
raíz del paquete, carpeta de dominio sin declarar o tabla de arriba que no
coincide, y falla. El detalle de las trampas está en
`ai_context/layout_del_repositorio.md`.

### `static/` también, y su URL sigue siendo plana

Eran 75 ficheros sueltos de 18 pantallas. Ahora son diez carpetas —las mismas
del paquete, más `generation/` (el `index.html` histórico y Universo) y
`correlation/`, que no tienen subpaquete propio— y **ni un fichero en la raíz**.
`shared/` es el armazón (`app.js`, `styles.css`, `sw.js`, el manifiesto y los
iconos) más lo que montan varias pantallas: la campana, el ojo de las
contraseñas, los tres botones de cita y las primitivas compartidas a propósito.

**Reutilizar los componentes visuales existentes.** Antes de tocar una pantalla,
localiza y usa el marcado, las clases y los scripts compartidos de cabeceras,
paneles, formularios, botones, tablas y estados que ya existan. Conserva sus
márgenes, alineación y comportamiento adaptable. Limita los estilos locales a
la distribución específica de la pantalla y verifica el resultado en el navegador
con los tamaños de escritorio y móvil pertinentes.

Lo raro de este reparto es que **el espacio de nombres de la URL no se movió**:
cada página referencia a sus hermanos en absoluto (`src="/app.js"`), `sw.js`
sólo manda desde su carpeta hacia abajo y el manifiesto declara `scope: "/"`.
Así que `/app.js` sigue siendo `/app.js` aunque el fichero viva en
`static/shared/`, y de eso se encarga `mt5_manager/static_files.py`.

- **Nadie construye la ruta de un estático.** Se pide por su nombre de URL con
  `static_source`, `static_path` o `static_matching`, que es además lo que el
  navegador recibe. Es el trinquete que hace que mover un estático sea un
  `git mv`: la primera vez costó 258 sitios en 39 ficheros de prueba.
- **`glob` sobre un solo nivel, nunca.** Diez guardas recorrían las pantallas
  con `STATIC.glob("*.html")`, que repartidas habría devuelto una lista vacía
  dejándolas **verdes sin comprobar nada**. Para eso está `static_matching`.
- **Dos estáticos no pueden llamarse igual** en dos carpetas: comparten URL y
  uno taparía al otro. El índice revienta al importar, nombrando las dos rutas.
- **`package-data` necesita `**`.** Con `static/*.html` el paquete instalado se
  queda sin interfaz, y en silencio, porque la imagen los copia aparte.

Lo hacen cumplir `tests/repository/test_static_layout.py` y
`tests/repository/test_packaging.py`.

## `ubs_portfolio` es un paquete en pila

`portfolio_manager/ubs_portfolio/` eran 6.800 líneas en un fichero: cambiar el
modelo de margen costaba leer ~70k tokens. Ahora son veintiocho módulos y **el orden
es el de dependencia** — cada uno sólo importa de los anteriores:

`symbols` → `models` → `rows` → `curves` → `monthly_validation` → `reports` →
`reports_monthly` → `selection` →
`evaluation` → `margin_models` → `margin_loaders` → `margin_profiles` →
`margin_summary` → `margin` → `limits` → `constraints` → `execution` →
`greedy_increment` → `greedy_swap` → `greedy_deep` → `greedy` →
`optimize_search` → `optimize_results` → `optimize_flow` → `optimize` →
`strict_monthly_candidates` → `strict_monthly_refinement` → `strict_monthly`

- **Los llamantes no cambian.** `__init__.py` reexporta todos los nombres, privados
  incluidos; se sigue importando `from portfolio_manager.ubs_portfolio import X`.
- **Nunca importar hacia arriba.** Si dos módulos se necesitan, la definición
  compartida baja en la pila; no se invierte la dependencia.
- **`unittest.mock.patch` necesita el módulo consumidor**, no el paquete:
  `...ubs_portfolio.selection.period_report_from_strategy_report`, porque
  `selection` tiene su propia referencia al nombre.
- Lo hace cumplir `tests/repository/test_ubs_package_layering.py`: módulo fuera de `ORDER`,
  import hacia arriba o nombre sin reexportar, y falla.

## `portfolio_service` también es una pila

`mt5_manager/portfolio/portfolio_service.py` eran 6.045 líneas. Ahora son trece módulos y,
como en `ubs_portfolio`, **el orden es el de dependencia**:

`portfolio_scope` → `portfolio_curve_math` → `portfolio_schema` →
`portfolio_report_cache` →
`portfolio_manual_files` → `portfolio_manual_reports` →
`portfolio_identity` → `portfolio_settings` → `portfolio_transfer` →
`portfolio_persistence` → `portfolio_valley_floor` → `portfolio_antifiller` →
`portfolio_generation_search` → `portfolio_generation` →
`portfolio_completion` → `portfolio_proposals` → `portfolio_saved` →
`portfolio_shared` →
`portfolio_source_connection` → `portfolio_source_inventory` →
`portfolio_source_seeds` → `portfolio_source_lineage` →
`portfolio_source_quarantine` → `portfolio_source_families` →
`portfolio_source_saved` → `portfolio_source_reports` → `portfolio_source` →
`portfolio_manual_check` → `portfolio_job_notices` →
`portfolio_coordinator_core` → `portfolio_coordinator_saved` →
`portfolio_coordinator_shared` →
`portfolio_coordinator_manual_check` →
`portfolio_import_match` → `portfolio_import_build` → `portfolio_service`

- **Los llamantes no cambian:** `portfolio_service` reexporta lo que movió.
- Los módulos de abajo declaran el tipo `PortfolioSource` con
  `if TYPE_CHECKING:`. Eso no es una dependencia: no existe en ejecución.
- Lo hace cumplir `tests/repository/test_module_layering.py`, que vigila esta pila y la
  del servidor HTTP.

**Al mover código, el `patch()` de un test se queda sin efecto y el test sigue
en verde.** No basta con comprobar que el *nombre movido* no se parchea: hay que
mirar los nombres que el *código movido consume*. Los 13
`patch("mt5_manager.portfolio_service.load_robust_sets_from_rows")` de
`test_portfolio_import.py` dejaron de interceptar al mover el consumidor a
`portfolio_import_build`: cinco pruebas fallaron y **ocho siguieron pasando
ejecutando la función real**.

## `manager.py` es la fachada de su servidor

El servidor HTTP eran 1.585 líneas en `manager.py`. Ahora son ocho módulos, en
orden de dependencia:

`manager_config` → `manager_auth` → `manager_login_routes` →
`manager_http` → `manager_pulse` →
`manager_live_audit_reports` → `manager_live_audit_uploads` → `manager_live_audit_routes` →
`manager_manual_portfolio` → `manager_portfolio_routes` →
`manager_schedule_routes` → `manager_account_routes` →
`manager_push_routes` → `manager_handler` →
`manager_server` → `manager`

- `manager.py` sólo arranca y **reexporta**, y vive en `mt5_manager/manager/`
  con los otros diecinueve: los llamantes importan
  `from mt5_manager.manager.manager import ManagerServer, ManagerHandler,
  PULSE_JOB_KEYS, ...`. El comando no cambió —`python -m mt5_manager.manager`
  lo sirve `manager/__main__.py`—, pero el import sí, porque el `__init__.py`
  del dominio está vacío a propósito.
- Las rutas de cada área son funciones de módulo que reciben el handler, igual
  que `correlation_routes` y `experiment_routes`.
- **Todo reenvío al nodo pasa por `manager_http.node_request`, llamado como
  atributo del módulo**, nunca con `from ... import node_request`. Así un doble
  puesto ahí alcanza a todos los consumidores, estén en el fichero que estén, y
  los tests tienen un único punto que parchear. `manager_http` se importa a sí
  mismo por ese motivo.
- Lo hace cumplir `tests/repository/test_module_layering.py`.

## El nodo también es una pila (y sigue siendo un señuelo)

`mt5_manager/node/node.py` eran 2.174 líneas. Ahora son once módulos en orden de
dependencia, y `node.py` es la fachada de 56 líneas que arranca y reexporta:

`node_statuses` → `node_settings` → `node_snapshots` → `node_commands` →
`node_job_runtime` → `node_job_starts` → `node_job_queue` →
`node_portfolio_api` → `node_jobs` → `node_http` → `node`

- Sigue sin ejecutarlo ningún agente: el aviso de la sección «El nodo NO
  ejecuta este repositorio» vale igual para los once.
- La guarda de paridad ya no lee `node.py`: `manager_node_source()` concatena
  todos los `node*.py` **buscándolos por el paquete entero**
  (`tools.package_layout.domain_sources`). Compara **criterios**, no ficheros,
  y así ni partirlos ni moverlos la deja comprobando la cadena vacía en verde.
- `node.py` vive en `mt5_manager/node/` y se importa
  `from mt5_manager.node.node import JobController, NodeServer, ...`;
  `python -m mt5_manager.node` lo sirve `node/__main__.py`. El `__init__.py` de
  este dominio es el único con contenido del paquete, y sólo reexporta
  `read_settings` y `memory_path`, que es lo que pide la línea congelada de
  `guided_controller.py`.
- **`mt5_manager/guided_controller.py` tiene que ser idéntico byte a byte** al
  del runtime de IC, y hay una prueba que lo compara. No se le puede añadir ni
  un import: por eso `_normalize_generation`, `_enqueue` y el resto de la cola
  siguen siendo métodos de `JobController` que delegan.
- Lo hace cumplir `tests/repository/test_module_layering.py`.

## Tamaño del código: 60 líneas por función, 600 por fichero

No es estética, es el coste de leer. Una función de 60 líneas son ~700 tokens y
tres caben en la ventana sin pensarlo; un fichero de 600 son ~7k y entra entero
junto a sus llamantes. Por encima, cambiar tres líneas obliga a cargar todo.

| Techo | Medida | Guarda | Perdonados |
| --- | --- | --- | --- |
| 60 líneas por función | `tools/function_length.py` | `tests/repository/test_function_length.py` | `tests/function_length_baseline.json` |
| 600 líneas por fichero | `tools/file_length.py` | `tests/repository/test_file_length.py` | `tests/file_length_baseline.json` |

El alcance y el trinquete son comunes: `tools/source_files.py`.

**Los dos baselines están vacíos.** Ninguna función pasa de 60 ni ningún fichero
de 600. Una entrada nueva ya no es una herencia: es una regresión.

- **Lo nuevo cumple.** Función o fichero nuevo por encima del techo: se parte.
  No se añade al baseline.
- **El baseline sólo encoge.** Como ahora está vacío, no se ejecuta `--write`
  de rutina: toda entrada nueva es una regresión. Sólo se regenera para retirar
  una excepción preexistente real, si vuelve a existir alguna vez.
- **No se toca `SKIP_PARTS`** para esquivar una guarda. Está para excluir código
  ajeno (`runtime/` son 232 ficheros de node-gyp), no el nuestro.
- Cuando una firma enorme hace imposible el techo —`optimize_portfolio` tenía 44
  parámetros—, el objetivo es **bajar el número registrado**. Si el número no
  baja, la causa está en la firma, no en el cuerpo.
- Un fichero que no cabe no se aprieta: se convierte en **paquete en pila**,
  ordenado por dependencia y no por tema, como `portfolio_manager/ubs_portfolio/`.
  La forma está en la sección anterior; la reexportación la regenera
  `python -m tools.sync_ubs_exports`.

## Cómo se parte sin cambiar comportamiento

Partir es **pasos con nombre**, no trocear por líneas. Lo que ha rendido aquí:

- **Agrupar los argumentos que viajan juntos** en un dataclass congelado
  (`SearchLimits`, `CandidateFunnel`, `SearchPlan`, `_LockedComposition`). Es lo
  único que bajó `optimize_portfolio` de 44 parámetros a 8.
- **Extraer la secuencia repetida**, no sólo el bloque largo: `_worker` repetía
  palabra por palabra el bloque de «detenido por el usuario» en sus dos `except`.
- **Mover el bloque literal.** No reescribir de paso: un refactor y un cambio de
  comportamiento nunca van en el mismo commit.
- **Renombrar al mover rompe una guarda de texto.** Al sacar los métodos del
  nodo les quité el guion bajo y el token `def _honour_stop_request` dejó de
  existir en el manager: la paridad con el fork lo buscaba literalmente. Se
  mueve con el nombre puesto.
- **Los nombres de los parámetros son contrato.** Renombrar al extraer
  (`candidates` por `candidate_pool`) rompe en silencio a quien llama con
  keyword. Pasar un kwarg que el destino no acepta también: el diferencial pilló
  `minimum_active_strategies` yendo a una función que no lo declara, y los 620
  tests pasaban.
- **Comprobar los imports del módulo nuevo** con `python -m tools.undefined_names`,
  no con `import`: una extracción deja fuera helpers y constantes, el módulo
  importa igual y el `NameError` sólo salta al ejecutar esa rama. En una
  extracción faltaban tres y el suite sólo delataba uno; en su primera pasada
  sobre el proyecto entero encontró un cuarto que llevaba meses ahí
  (`_integer` en `live_audit_settings.py`).
- **`import *` sólo en `tools.undefined_names.ALLOWED_STAR_IMPORTS`.** Un módulo
  nuevo con importación estrella no queda «no comprobable»: rompe la guarda.
- **Al partir un fichero, buscar las guardas que lo nombran.** La paridad con el
  fork leía `node.py`; partido en once módulos habría **seguido pasando**
  mientras comprobaba una fracción de lo que comprobaba antes. Se arregló con
  `manager_node_source()`, que concatena todos los `node*.py`. Una guarda que se
  debilita en silencio es peor que una que se rompe: `rg -l <fichero> tests/
  tools/` antes de dar por hecho el reparto.
- **Partir un fichero en más funciones lo hace crecer.** Los dos techos tiran en
  direcciones opuestas: cada tanda de particiones necesita su extracción de
  módulo, y ése es el trabajo que de verdad baja el coste de lectura.
- **El andamiaje muerto que aparezca se borra**, pero comprobándolo con AST y
  diciéndolo en el commit: `_locked_full_proposals` tenía un `while True:` sin
  `continue` ni `break` propios.
- **Tres errores de indentación seguidos en un fichero: parar.** Es la señal de
  que se está editando a ciegas, no una racha de mala suerte. Verificar lo hecho
  y dejar para otra sesión la función más arriesgada.
- **Un commit por unidad**, con su verificación pasada antes de crearlo.

### El código fuente no se edita a través del shell

Reescribir con un script está bien —así se movieron los módulos— pero el texto
no puede pasar por el shell, y el resultado hay que mirarlo:

- **Un heredoc convierte los `\n` de un literal Python en saltos reales.** Tres
  `SyntaxError` por esto en una sola sesión, siempre «cadena sin cerrar». El
  texto se escribe con la herramienta de edición o, dentro de un script, con
  `chr(10)`.
- **En el reemplazo de `re.sub`, un `\1` se convierte en el carácter U+0001.**
  La peor de las dos: en vez de insertar una línea, *sustituyó*
  `from mt5_manager.manager import PULSE_JOB_KEYS, ManagerServer` en un test. El
  suite no dijo nada; lo delató un `NameError` mucho después.
- **Después de cualquier reescritura por script, leer el diff.** Es lo único que
  caza las dos de arriba y la sobre-captura: una extracción por AST se llevó 180
  líneas de helpers ajenos y sólo se vio al medir el fichero resultante.

## Estrategia y organización de pruebas

- **Durante la iteración se ejecuta sólo el alcance afectado**: primero el caso
  o la clase, después los módulos del mismo comportamiento. No se repite la
  suite completa después de cada edición y se evita `-v` salvo diagnóstico.
- Al cerrar la iteración se puede ejecutar `python -m tools.verify_project`:
  conserva auditorías, guardas y el contrato focal de IC, pero no ejecuta el
  suite completo del manager. `--quick` sigue siendo un alias compatible.
- La suite completa se ejecuta con `python -m tools.verify_project --full`
  **sólo cuando el usuario lo pida explícitamente**. Ni el cierre de una unidad,
  ni el commit, ni la entrega autorizan por sí solos esa ejecución.
- Las pruebas se agrupan por dueño y comportamiento, y **la migración terminó el
  2026-11-10**: `tests/repository/` guarda las guardas del propio repositorio y
  los grupos de producto viven en `portfolio/`, `live_audit/`, `manager/`,
  `node/` e `integration/`. Cada carpeta lleva `__init__.py`. La raíz de
  `tests/` ya sólo guarda piezas compartidas (`helpers.py`) y los dos baselines
  de tamaño; un `test_*.py` suelto lo rechaza
  `tests/repository/test_repository_layout.py`.
- Un traslado de pruebas es una unidad mecánica: mueve un comportamiento
  completo, actualiza imports y comandos, conserva el recuento de casos y no se
  mezcla con cambios de producción. La convención completa vive en
  `tests/README.md`.

## Verificación

- Primero pruebas focalizadas con `python -m unittest`.
- Después `python -m tools.verify_project` al cerrar la iteración si aporta
  valor al alcance tocado.
- `python -m unittest discover -s tests` sólo se ejecuta por petición explícita
  del usuario, directamente o mediante `python -m tools.verify_project --full`.
- `pytest` no está entre las dependencias instaladas del workspace.
- **Un suite verde no prueba equivalencia.** Antes de refactorizar algo
  compartido, medir con `python -m tools.coverage_probe <módulo>:<nombre>` si
  alguna prueba lo alcanza: `optimize_strict_monthly_portfolio` tenía cero
  cobertura y los 620 tests pasaban igual. Lo mismo `_recalculate_saved` y
  `generate_completion_proposal`. Sin cobertura, el cambio es **movimiento
  literal** y nada más. Si el informe dice que no quedó envuelto en ningún
  módulo, la medida no vale: repetirla.
- En un refactor sin comportamiento nuevo, **comparar contra
  `git show HEAD:<fichero>` cargado como paquete aparte** sobre las mismas
  entradas, campo a campo. Si una rama no se deja alcanzar —cero cobertura—,
  `python -m tools.call_trace <fichero> <función> <ayudante...>` compara la
  **secuencia de llamadas** contra `HEAD` expandiendo en su sitio los pasos
  nuevos: nombre, argumentos y nombres de los kwargs, en orden. Idéntica
  significa que no se ha caído ni reordenado nada. Tres trampas ya vistas en ese arnés: construir las entradas con las
  clases nuevas (el `isinstance` de HEAD falla), dejar que el parcheo alcance la
  copia HEAD (recursión), y contar como divergencia un aviso duplicado por
  dobles inserciones sobre el mismo `list` de un doble de prueba.
- **Otras sesiones escriben en este árbol.** Capturar `HEAD` y `git status
  --porcelain --untracked-files=no` antes de una medición larga y compararlos al
  terminar. Si cambia `HEAD`, parar; si cambia el estado tracked, revisar y no
  absorberlo. Los cambios ajenos se conservan y se commitean aparte.
- `test_symbol_sync` falla de vez en cuando en el suite completo y pasa sola:
  habla por HTTP con el fork de IC y deja un hilo contestando tarde. Volver a
  correrla aislada antes de darle importancia —
  `ai_context/test_symbol_sync_intermitente.md`.
- `python -m tools.verify_project` sincroniza las reexportaciones UBS y ejecuta
  auditorías, guardas y el contrato focal de IC. `--full` añade el suite completo
  únicamente cuando el usuario lo haya pedido de forma explícita.
- Documentar decisiones y hallazgos duraderos en `ai_context/`, **y añadir su
  línea al `README.md` de esa carpeta**: se presenta como índice y lo exige
  `tests/repository/test_ai_context_index.py`.

### Las herramientas

Las reglas de arriba no son consejos: cada una tiene su comando. Lo que no está
en `tools/` se reescribe distinto en cada sesión, así que aquí vive todo.

| Comando | Para qué |
| --- | --- |
| `tools.function_length` / `tools.file_length` | Los dos techos; con baselines vacíos no se usa `--write` de rutina. |
| `tools.undefined_names` | Nombres que un módulo usa y nadie define. Lo que deja fuera una extracción. |
| `tools.package_layout` | No es un comando: `module_path`, `module_source` y `domain_sources` para localizar un módulo sin construir su ruta, y `static_source`, `static_path` y `static_matching` para pedir un estático por su nombre de URL. |
| `tools.make_push_icons` | Regenera los tres iconos del manifiesto en `static/shared/`. |
| `tools.call_trace` | La secuencia de llamadas contra `HEAD`, para lo que no tiene cobertura. |
| `tools.coverage_probe` | Cuántas veces el suite entero alcanza una función. |
| `tools.sync_ubs_exports` | Regenera la reexportación de `ubs_portfolio`. |
| `tools.ai_context_index` | Notas de `ai_context/` que el índice no menciona. |
| `tools.verify_project` | Contrato completo: auditorías, guardas, suite manager, IC si está montado y estabilidad de Git. |

## Definición de terminado y entrega

Una tarea no está terminada hasta que el comando completo aplicable queda verde,
el diff se ha leído y cada unidad pertenece a su repositorio y commit correctos.
La entrega final siempre indica:

- commit del manager y, si se tocó, commit hermano de IC;
- comandos ejecutados y número de pruebas aprobadas;
- copias opcionales no montadas u omitidas;
- porting o reinicio que debe hacer el usuario;
- estado limpio o cambios ajenos que permanecen en cada checkout.
