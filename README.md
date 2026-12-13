# MT5 Autotester Agent Manager

MVP distribuido para iniciar generaciones UBS y observar su estado desde un
único panel. Está pensado para el caso real de este entorno: tres brokers en
tres usuarios Windows del mismo equipo, con soporte para nodos en otras PC de
la misma red local.

Cada copia del autotester conserva sus rutas, MT5, multiterminales y memoria
SQLite. El manager coordina las ejecuciones y contiene la interfaz y el motor
de Portafolio UBS y Portafolio UBS mensual. El guardado de portafolios pasa
siempre por la API autenticada del nodo propietario, incluso si hoy comparte
equipo con el manager; una generación en curso no se reinicia.

## Arquitectura

```text
Panel central (puerto 8750)
          |
          +-- HTTP + token --> Usuario robo  (G:) RoboForex : nodo 8761 -> ubs_agent.py
          +-- HTTP + token --> Usuario ic    (I:) ICTrading : nodo 8763 -> ubs_agent.py
          +-- HTTP + token --> Usuario actual (F:) AXI      : nodo 8762 -> ubs_agent.py
                                                        |
                                                        +-> ui_settings.ini
                                                        +-> MT5 de ese usuario
                                                        +-> SQLite de ese broker/cuenta
```

Es importante ejecutar cada nodo dentro del usuario Windows que posee las
instalaciones MT5. Un servicio Windows en otra sesión no puede controlar de
forma fiable los terminales gráficos del usuario.

## Qué incluye el MVP

- Inicio remoto de generaciones con generaciones, variantes, semillas, modo,
  fechas, ejecución real o `dry-run`.
- Selección por nodo de modo `production`/`discovery`, límite de terminales
  MT5 y pipeline opcional Robustez OOS -> Final Tick -> Final Tick 6M.
- Cola FIFO independiente por nodo para generaciones y reparaciones. Las tareas
  pendientes se conservan en `runtime/<node_id>/queue.json`, arrancan
  automáticamente y pueden quitarse desde la tarjeta antes de comenzar.
- Estado de conexión, PC/usuario, PID, resultado y timestamps.
- Último run SQLite y conteos por estado de generación, robustez, Final Tick y
  Final Tick 6M.
- Log remoto de las últimas líneas y detención del proceso.
- Actualización automática del panel cada 5 segundos.
- Autenticación con un token distinto por nodo.
- Botón **Experimenta** en la cabecera: laboratorio aparte (`/experiment.html`)
- Botón **Correlación** junto a Experimenta: compara mediante matriz de calor los incrementos de PnL de portafolios UBS, mensuales y Grid guardados en los brokers (`/correlation.html`).
  que mezcla el pool ya validado de los tres brokers en **una sola cuenta**,
  simula doce meses con los lotes recompuestos por balance y responde a cuánto
  llega, con qué drawdown y qué capital de partida haría falta para terminar en
  el objetivo. No guarda nada en la memoria de ningún agente. Contrato y
  límites en `ai_context/experiment_million_lab.md`.
- Solo biblioteca estándar de Python; no requiere instalar FastAPI/Flask.

## Integración con la aplicación de cada broker

Las ramas actuales pueden alojar el nodo dentro del propio `app_ui.py` mediante
`manager_node_lifecycle.py`. En ese modo no se ejecuta `scripts/run_node.bat`: abrir
MT5 Autotester inicia el servidor HTTP en un hilo interno y cerrar la app lo
detiene. Si existe una generación remota activa, la app pide confirmación antes
de cerrarse.

El Manager central existe una sola vez, únicamente en el equipo de control.
No se copia el proyecto `MT5_Autotester_agent_manager` a los equipos broker.

Cada copia de MT5 Autotester contiene solamente `manager_node_runtime/` y debe
tener su propio `manager_node.json` junto a `app_ui.py`. Ese JSON es local,
contiene el secreto y no se versiona. Se puede crear copiando
`manager_node.example.json`. La integración solo arranca
si el `project_dir` del JSON coincide exactamente con el proyecto de la app
abierta, lo que impide que una rama levante por error el nodo de otro broker.

Para usar un nombre o ubicación diferente también se puede añadir a
`ui_settings.ini`:

```ini
[ManagerNode]
enabled=1
config_file=C:\ruta\configuracion-especifica\node.json
```

`scripts/run_node.bat` queda únicamente como herramienta de diagnóstico o como
compatibilidad para una rama que todavía no tenga integrada esta clase.

## Instalación manual/fallback en cada usuario

Se puede copiar este proyecto completo a ambas PC o compartirlo como repositorio.
En cada usuario que ejecuta un broker:

1. Copiar `config/node.example.json` a `node.json`.
2. Generar un secreto desde PowerShell:

   ```powershell
   .\tools\new_token.ps1
   ```

3. Editar `node.json`:
   - `node_id`: identificador único.
   - `project_dir`: copia local de `MT5_Autotester_agent` de ese usuario.
   - `broker` y `account_type`: exactamente los usados por el autotester.
   - `port`: debe ser diferente si dos usuarios/nodos comparten la misma PC.
   - `token`: secreto generado en el paso anterior.
4. Si la rama aún no integra el nodo, ejecutar `scripts/run_node.bat` dentro de ese
   usuario. Con la integración activa basta abrir la aplicación MT5 Autotester.

El nodo reutiliza `ui_settings.ini`. Esto incluye directorio de seeds, salida,
plantilla, criterios, fechas por defecto, terminal principal o configuración
multiterminal y rutas MT5. Los campos enviados desde el panel solo sustituyen
los parámetros de la nueva generación.

El nodo también detecta automáticamente las opciones disponibles en el
`ubs_agent.py` de cada rama. La rama legacy de RoboForex no recibe flags nuevos
que no reconoce y, si existe, usa `outputs/ubs_memory.sqlite`; las ramas
multibroker usan `outputs/ubs_memory_<BROKER>_<ACCOUNT>.sqlite`. Se puede forzar
cualquier ruta con `memory_path` en `node.json`.

### Firewall de Windows

Con los tres nodos en el mismo equipo el panel los alcanza por `127.0.0.1` y no
hace falta abrir puertos. Solo si un nodo vive en otra PC hay que permitir su
puerto en el perfil de red privada. Ejemplo desde PowerShell como administrador:

```powershell
New-NetFirewallRule -DisplayName "MT5 Manager nodo 8761" `
  -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8761 `
  -Profile Private -RemoteAddress LocalSubnet
```

No se recomienda exponer estos puertos a Internet. Los tokens protegen las
órdenes, pero el diseño está orientado a una LAN confiable.

### Inicio automático por usuario

Cuando el despliegue manual funcione, crear un acceso directo a `scripts/run_node.bat`
en `shell:startup` dentro de cada usuario. Así el nodo arranca al iniciar sesión,
que es también cuando MT5 puede ejecutarse en esa sesión interactiva.

## Configuración del panel central

1. Copiar `config/manager.example.json` a `manager.json`.
2. Con los tres nodos locales basta `http://127.0.0.1:<puerto>`. Para nodos en
   otra PC, reservar IP fija en el router o usar un nombre DNS local.
3. Configurar en cada entrada de `nodes` la URL y el mismo token de su
   `node.json`.
4. Para habilitar los portafolios centrales de un nodo local, configurar
   `portfolio_project_dir`, `portfolio_broker` y `portfolio_account_type`.
5. Ejecutar `scripts/run_manager.bat`.

### Rama de pruebas `dev`

`dev` es la rama de pruebas y en ella se usa el agente local de ICTrading: al
arrancar, manager y nodo fuerzan la ruta de los nodos `ICTRADING` a
`C:\Users\Adrian\Adrian\TRADING\MT5_Autotester_agent_IC\MT5_Autotester_agent`.
Los demás nodos siguen en el panel con sus rutas de producción, sin tocar. La
consola lo anuncia con líneas `[dev]`.

Estando en `dev` esa es además la **única dirección de nodo en la que se puede
escribir**: cualquier intento de escribir en otra —`X:`, `Y:`, una ruta UNC u otra
copia local del agente— se rechaza con un error visible en el panel, aunque se
abra la tarjeta de un nodo de producción. Se permiten también `runtime/` de este
repositorio y el temporal del sistema, que son estado propio del manager y no
pertenecen a ningún agente.

En cualquier otra rama, `main` incluida, la configuración se usa tal cual y no hay
candado: las rutas de producción no se tocan. Escapes por entorno:
`MT5_MANAGER_DEV_OVERRIDE` (`0` desactiva, `1` fuerza) y
`MT5_MANAGER_DEV_PROJECT_DIR` para apuntar a otra copia del agente de pruebas.

Las configuraciones de ambos constructores se guardan por nodo y tipo en
`runtime/portfolio_settings.json`. Generar, completar o reoptimizar una propuesta
solo lee SQLite y los reportes hasta que el usuario confirma **Guardar** o
**Aplicar**. Guardar, poner en cuarentena, deshacer, borrar y reintegrar usan
transacciones cortas compatibles con la app original. Antes de aplicar una
recomposición se guarda una versión recuperable.

Al guardar una propuesta, el manager envía el paquete completo al nodo y solo
lo da por guardado cuando el nodo confirma el ID escrito en su SQLite local.
No existe una ruta alternativa de escritura directa para proyectos que estén
en el mismo equipo; por eso manager y nodo deben ejecutar una versión compatible.

El constructor combina automáticamente las memorias del broker que existan en
`outputs`: RoboForex `ECN/PRO`, AXI `STANDARD/PREMIUM` e ICTrading `STANDARD`.
Si las memorias están en ubicaciones no estándar, se puede añadir al nodo
`portfolio_memory_paths`, con objetos `{"account_type": "...", "path": "..."}`.
Los cálculos dejan trazas en `portfolio_logs`, y reutilizan la configuración
Telegram del proyecto del broker para avisar al terminar, fallar o guardar.

El navegador abre `http://127.0.0.1:8750`. Por defecto el panel solo escucha en
el equipo central. Para abrir el panel desde otros equipos, cambiar su `host` a
`0.0.0.0` y añadir una regla de firewall para el puerto 8750.

## Ejecución desde consola

```powershell
python -m mt5_manager.node --config node.json
python -m mt5_manager.manager --config manager.json
```

## Abrirlo desde fuera: proxy con certificado de verdad

Si el manager se abre desde la calle —y sobre todo si lo abre una **app**, no un
navegador— la CA propia de la sección siguiente no sirve: **desde Android 7 las
apps ignoran las CA que instalas en Ajustes**, así que una app Java/Kotlin corta
con `Trust anchor for certification path not found` aunque la CA esté instalada
y se vea en la lista. No es que falte un paso; por ese camino no se llega.

La salida es un certificado público, que ya viene en el almacén de todos los
dispositivos. Lo emite y lo renueva Caddy, delante del manager, con tres líneas
en `.env`:

```
COMPOSE_PROFILES=proxy
MANAGER_DOMAIN=casa.ddns.net
ACME_EMAIL=tu@correo
MT5_MANAGER_TLS=off
```

`docker-compose up -d` levanta entonces un segundo contenedor que escucha en el
**443**, pide el certificado a Let's Encrypt y reenvía al manager por la red
interna de Docker. El manager vuelve a hablar `http` ahí dentro: quien termina
TLS es el proxy. Sin esas líneas no cambia nada y Compose levanta sólo el
manager, como siempre.

Requisitos: que `MANAGER_DOMAIN` apunte ya a este equipo y que el **443** llegue
desde fuera. **El 80 no hace falta**, y eso no es un detalle: en Windows ese
puerto suele tenerlo cogido el servicio IP Helper, que contesta un 200 vacío a
cualquier ruta y haría fallar la validación normal. Por eso el `Caddyfile` lleva
`disable_http_challenge`: fuerza el desafío TLS-ALPN-01, que viaja por el mismo
443 que ya se publica.

A partir de ahí hay **una sola URL, dentro y fuera**: `https://casa.ddns.net`,
sin puerto. También desde casa, porque el certificado público no puede decir ser
una IP privada. Y ningún dispositivo vuelve a instalar nada.

- **Con `MANAGER_DOMAIN` puesto, el manager exige contraseña**, y sin ella no deja
  entrar a nadie. Ponerla o cambiarla, con el manager en marcha:
  `docker exec -it mt5-autotester-manager python -m mt5_manager.manager.manager_auth`.
  Detalle en `ai_context/login_del_manager.md`.
- Las renovaciones van solas, dos meses antes de caducar, sin reiniciar nada.
- El certificado y la cuenta viven en el volumen `proxy-data`. Borrarlo obliga a
  emitir de nuevo, y la emisión tiene límite semanal por dominio.
- `docker logs mt5-autotester-proxy` cuenta cada emisión y cada renovación.
- El 8750 sigue publicado para la red local y para `curl` desde este equipo.
  Si el router tiene una DMZ, ese puerto está abierto al mundo en `http`: con
  el proxy puesto, lo suyo es quitar la DMZ y dejar reenviado sólo el 443.

## Avisos en cada dispositivo

Cuando un portafolio termina de generarse, arreglarse o mejorarse, y cuando una
auditoría acaba, falla o el cron no puede lanzarla, el manager **manda el aviso
al dispositivo**: no hace falta tener ninguna pestaña abierta ni el navegador
encendido. Lo entrega el servicio de push del propio navegador, así que el
móvil lo recibe también fuera de casa.

Los permisos del navegador son **por dirección y por dispositivo**, así que hay
que activarlos una vez en cada uno. No hay forma de hacerlo desde otro:

1. Abre el manager por su dirección **https** —la del proxy, sin puerto—. Por
   IP y en `http` el navegador no ofrece el permiso, y el botón lo dice.
2. Campana → «Activar avisos en este dispositivo» → permitir.
3. «Probar aviso» entrega uno en el momento y dice qué contestó cada
   dispositivo. Es la forma de saber que funciona sin esperar a un cálculo.

En **iPhone y iPad** hay un paso antes: Compartir → «Añadir a pantalla de
inicio», y abrir el manager desde ese icono. Safari no da avisos en una pestaña
normal, sólo en una web instalada. En **Android** y en el escritorio no hace
falta instalar nada.

Lo que guarda el manager de cada dispositivo es sólo lo que el navegador le da
para poder avisarle, en `runtime/web_push_subscriptions.json`, y su identidad de
firma en `runtime/web_push_key.pem`. **Borrar esa clave obliga a volver a
activar los avisos en todos los dispositivos**, así que no se regenera sola: si
el fichero no se puede leer, el manager lo dice y no lo toca. Detalle y motivos
en `ai_context/web_push_avisos_en_cada_dispositivo.md`.

## HTTPS con tu propia CA (opcional)

El manager sirve `http` mientras no encuentre un certificado, y así se queda si
sólo lo abres en este equipo: `http://localhost:8750` ya es contexto seguro y
los avisos de escritorio funcionan ahí.

Abierto desde el móvil u otro ordenador por la IP de la red local
(`http://192.168.1.152:8750`) **no** lo es, y el navegador niega las
notificaciones. Para arreglarlo, una CA tuya:

```powershell
python -m tools.make_local_cert
```

Escribe en `runtime/tls/` —que es lo que el contenedor ve montado— una CA
(`ca.crt`) y el certificado del manager para `localhost`, `127.0.0.1`, el
nombre del equipo y sus IPv4. Puedes añadir más: `python -m tools.make_local_cert
192.168.1.152 manager.casa`.

Después, en **cada dispositivo** desde el que abras el manager, instala la CA
como entidad de certificación raíz de confianza. Desde otro equipo no hace
falta llegar al disco del manager: él mismo la sirve en **`/ca.crt`** —sólo el
certificado; la clave no se publica nunca— y la campana enseña el enlace
mientras falte. En ese equipo, con PowerShell:

```powershell
[Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
Invoke-WebRequest https://192.168.1.152:8750/ca.crt -OutFile "$env:TEMP\ca.crt"
Import-Certificate -FilePath "$env:TEMP\ca.crt" -CertStoreLocation Cert:\CurrentUser\Root
```

Cierra el navegador del todo y vuelve a abrirlo: lee el almacén al arrancar.
En el móvil, abre `https://<ip>:8750/ca.crt`, acepta el aviso y instálalo desde
Ajustes. Las claves privadas no se copian a ningún sitio.

Al reiniciar, el manager detecta el certificado y pasa a `https://…:8750` en el
mismo puerto. Vuelve a ejecutar la herramienta cuando añadas una IP: la CA se
reutiliza y no hay que reinstalar nada.

### Si entras desde fuera de casa

El certificado sale con `localhost`, el nombre del equipo y las IP **privadas**
de la máquina: eso es todo lo que ésta sabe deducir. Si el manager se abre desde
la calle por un dominio dinámico, ese nombre hay que dárselo a mano **una vez**:

```powershell
python -m tools.make_local_cert ringaping.ddns.net
```

Sin él, el puerto responde pero el navegador corta con
`ERR_CERT_COMMON_NAME_INVALID` aunque la CA esté instalada, porque el
certificado no dice ser ese nombre. Y como desde el reinicio el puerto **sólo**
habla TLS, un `http://…:8750` guardado en el móvil deja de responder del todo:
hay que cambiarlo a `https://`.

Los nombres dados a mano se anotan en `runtime/tls/names.txt` y vuelven a entrar
en cada renovación, así que un `python -m tools.make_local_cert` sin argumentos
ya no los pierde. Para quitar uno, borra su línea.

- Volver a `http`: borra `runtime/tls/` o arranca con `MT5_MANAGER_TLS=off`.
- Si lo pruebas con `curl` de Windows dirá «the revocation status is unknown»:
  es cosa de schannel con cualquier CA propia, no del certificado. Añade
  `--ssl-revoke-best-effort`. Los navegadores no hacen esa comprobación con una
  CA instalada a mano.
- **Un vigilante externo que sondee `/api/pulse`** necesita la sesión del
  manager si hay contraseña, y por `http` **dejará de
  responder** al cambiar de esquema: apunta ese sondeo a `https` y dale el
  `ca.crt`, o deja el manager en `http`.
- Rutas propias: `tls_cert_file` y `tls_key_file` en `manager.json`, o
  `MT5_MANAGER_TLS_CERT` y `MT5_MANAGER_TLS_KEY`.

## Manager central con Docker

Dockeriza únicamente el manager central. Los nodos y MT5 continúan ejecutándose
en la sesión Windows interactiva de cada broker; no deben entrar en el
contenedor.

1. Mantener el `manager.json` local ya configurado con las URL y tokens reales.
   Compose lo monta como solo lectura; nunca se copia dentro de la imagen.
2. Crear el archivo de rutas para Docker:

   ```powershell
   Copy-Item config\.env.docker.example .env
   ```

3. Editar `.env` con las tres carpetas de proyecto (`IC_PROJECT_DIR`,
   `AXI_PROJECT_DIR`, `ROBOFOREX_PROJECT_DIR`). Como los tres viven en unidades
   locales de este equipo, Compose las monta con bind directo y no hacen falta
   credenciales SMB. El archivo `.env` está ignorado por Git y no entra en la
   imagen.
4. Construir y arrancar:

   ```powershell
   docker-compose up -d --build
   docker-compose ps
   ```

5. Abrir desde otro equipo de la LAN:

   ```text
   http://IP-DEL-PC-CENTRAL:8750
   ```

El arranque genera en `runtime/manager.docker.json` una copia adaptada: escucha
en `0.0.0.0`, traduce las carpetas a `/data/*` y convierte automáticamente las
URLs locales `127.0.0.1`/`localhost` a `host.docker.internal`. El volumen
`./runtime` conserva preferencias, configuraciones y colas entre reinicios.
Los tres proyectos se montan para que el motor central pueda leer memorias y
reportes y mantener las operaciones existentes. No se incluyen `manager.json`,
tokens ni datos de ejecución dentro de la imagen.

En Docker, **Exportar sets** genera un ZIP y lo descarga en el navegador del
equipo que está usando el panel. En ejecución Windows local se mantiene el
selector nativo de carpetas.

Para limitar el panel a la red privada, crear una regla de firewall solo para
la subred local. No se debe publicar el puerto 8750 en Internet: por ahí la
contraseña del manager viaja en `http`, sin cifrar.

```powershell
New-NetFirewallRule -DisplayName "MT5 Manager web 8750" `
  -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8750 `
  -Profile Private -RemoteAddress LocalSubnet
```

## API del nodo

Todas las rutas requieren `Authorization: Bearer <token>`.

| Método | Ruta | Uso |
|---|---|---|
| `GET` | `/api/v1/health` | Salud básica |
| `GET` | `/api/v1/status` | Proceso y snapshot SQLite |
| `GET` | `/api/v1/logs?lines=200` | Cola del log |
| `POST` | `/api/v1/jobs/generation` | Iniciar generación |
| `POST` | `/api/v1/jobs/stop` | Detener generación |
| `POST` | `/api/v1/portfolios/save` | Guardar una propuesta en la SQLite local del nodo |

## Pruebas

```powershell
python -m compileall -q mt5_manager tests
python -m unittest discover -s tests -v
```

Las pruebas no abren MT5 ni modifican las memorias reales.

## Siguiente alcance previsto

Este primer corte cubre iniciar generaciones y ver estados. La API deja la
separación necesaria para añadir después robustez, Final Tick, colas
programadas, notificaciones y comparación consolidada entre brokers sin tener
que rediseñar la comunicación entre PC.
