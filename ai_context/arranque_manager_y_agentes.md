# Arranque conjunto del manager y los agentes

Pedido el 2026-11-30: que al iniciar el manager se levanten también los cuatro
agentes (AXI, RoboForex, Vantage e ICTrading), cada uno con su
`scripts\run_ui.bat`.

## Por qué no lo hace el propio manager

El manager corre en el contenedor `mt5-autotester-manager`. Desde ahí no se
puede abrir un programa de Windows, y los agentes son ventanas Tk
(`app_ui.py`) que tienen que vivir en la sesión del usuario. Así que el
arranque va del lado del equipo, no en Python del manager:

- `scripts/start_manager.ps1` (y `start_manager.bat`, para hacer doble clic)
  espera a Docker (abre Docker Desktop si no responde), hace
  `docker compose up -d` y abre con `Start-Process` el `run_ui.bat` de cada
  agente.
- `-InstallAtLogon` deja un acceso directo en la carpeta Inicio de Windows, que
  no pide permisos de administrador. Con `-UninstallAtLogon` se quita. `-DryRun`
  sólo dice lo que haría, y `-SkipManager` no toca Docker.
- Deja el registro en `runtime/start_manager.log`.

## Las rutas salen de `.env`

El script no lleva ninguna ruta escrita. Usa `IC_PROJECT_DIR`, `AXI_PROJECT_DIR`,
`ROBOFOREX_PROJECT_DIR` y `VANTAGE_PROJECT_DIR`, que son los mismos orígenes que
monta Compose. Si un agente cambia de disco, se cambia en un solo sitio.

Pasó con AXI: se movió de `F:\TRADING` a `G:\TRADING_AXI` y `.env` siguió
apuntando a `F:`, que ya no existe. Con un origen de bind mount que falta,
`docker compose up` se niega a levantar el contenedor, y su error no dice cuál
falta. Por eso el script comprueba las `*_PROJECT_DIR` antes de llamar a Docker y
nombra la que no existe. Aun así abre los agentes que sí existen.

## Cómo sabe que un agente ya corre

Por el puerto de su nodo: el `port` de `<proyecto>\manager_node.json`
(RoboForex 8761, AXI 8762, IC 8763 y Vantage 8764 en este equipo). Si alguien
escucha ahí, no se abre otra ventana. La línea de comandos no sirve para esto:
`py app_ui.py` no lleva la carpeta, así que no distingue a un agente de otro.

Queda un hueco: el nodo tarda en escuchar después de abrir la ventana. IC
tardó unos 4 minutos el 2026-11-30, y los demás menos de uno. Si se lanza el
script dos veces dentro de ese margen, se pueden abrir dos copias.

## Que escuche no es que funcione

Abrir la ventana no basta, y `/api/v1/health` sólo dice que el proceso
contesta. Al final, el script espera a que cada nodo responda `/api/v1/status`
con el token de su `manager_node.json`. Apunta cuál quedó respondiendo y cuál
no, y sale con código 1 si falta alguno.

Cuánto esperar no lo decide un reloj sino la ventana. El 2026-12-01 AXI y
RoboForex tardaron más de 10 minutos en contestar por lo grande de su base, y
el plazo de entonces (600 s) los dio por caídos con la ventana abierta y
cargando: a las 07:02 ya respondían los dos. Ahora:

- `Start-Process -PassThru` guarda el `cmd.exe` de cada `run_ui.bat` que abre
  el script. Ese `cmd` espera a `py app_ui.py`, así que vive lo que la ventana.
  Si se cierra antes de que el nodo conteste, es fallo en el acto.
- Mientras siga abierta, se espera hasta `-NodeTimeoutSeconds` (1800 por
  defecto), que sólo cubre un cuelgue, y cada `-NodeProgressSeconds` (120)
  se apunta «sigue cargando tras N min: …» para que no parezca parado.
- Un agente que ya estaba en marcha no lo abrió el script y no tiene ventana
  que vigilar: para él sólo cuenta el plazo.

Desde el contenedor, el `live-audit-scheduler` registra «No se pudo consultar
el agente» mientras los nodos arrancan. Eso es normal durante esos minutos: sólo
indica un problema si sigue saliendo después de que el script diga
«todo en marcha».

## Dos trampas de PowerShell 5.1

- Lee como ANSI un `.ps1` sin BOM y destroza los acentos de los mensajes. El
  fichero va en UTF-8 **con BOM** y CRLF.
- Compose escribe su progreso («Container … Running») en stderr. Con
  `ErrorActionPreference = 'Stop'`, `& docker compose up -d 2>&1` convierte la
  primera línea en un `NativeCommandError` que corta el script antes de abrir
  ningún agente. Pasó en la primera ejecución real: el contenedor llegó a
  arrancar y los agentes no. Esa llamada va con `Continue`, y lo que manda es
  `$LASTEXITCODE`.

## Instalado en este equipo

El 2026-11-30 quedó el acceso directo
`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\MT5 Autotester - manager y agentes.lnk`.
Ese mismo día se corrigió la ruta de AXI en `.env`, `manager.json` y
`config/axi-192.168.1.152.deploy.json`, todos ignorados por Git.
