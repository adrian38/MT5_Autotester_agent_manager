<#
.SYNOPSIS
    Levanta el manager (Docker) y los cuatro agentes de este equipo.

.DESCRIPTION
    El manager corre dentro de un contenedor y desde ahí no puede abrir
    programas de Windows, así que los agentes se arrancan desde aquí, del lado
    del equipo: cada uno con su propio scripts\run_ui.bat, igual que a mano.

    Las rutas de los agentes NO se escriben en este fichero: salen de las
    variables *_PROJECT_DIR de .env, que son las mismas que monta Docker. Si un
    agente cambia de disco se cambia en un solo sitio.

    Un agente cuyo nodo ya escucha en su puerto (el "port" de su
    manager_node.json) se da por arrancado y no se abre otra vez.

    Al final espera a que cada nodo conteste /api/v1/status con su token y
    apunta cuál quedó respondiendo y cuál no. Un agente con la base grande
    tarda más de 10 min: mientras su ventana siga abierta se le espera (hasta
    NodeTimeoutSeconds, con una línea cada NodeProgressSeconds); si la ventana
    se cierra, es fallo en el acto.

.PARAMETER DryRun
    Sólo dice lo que haría: no arranca Docker ni abre ningún agente.

.PARAMETER SkipManager
    No toca Docker; sólo abre los agentes que falten.

.PARAMETER InstallAtLogon
    Deja un acceso directo en la carpeta Inicio de Windows para que esto se
    ejecute solo al iniciar sesión. No arranca nada.

.PARAMETER UninstallAtLogon
    Quita ese acceso directo. No arranca nada.
#>
[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$SkipManager,
    [switch]$InstallAtLogon,
    [switch]$UninstallAtLogon,
    [int]$DockerTimeoutSeconds = 300,
    [int]$NodeTimeoutSeconds = 1800,
    [int]$NodeProgressSeconds = 120
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$LogPath = Join-Path $RepoRoot 'runtime\start_manager.log'
$ShortcutName = 'MT5 Autotester - manager y agentes.lnk'
# cmd.exe de cada run_ui.bat abierto aquí, por nombre de agente.
$Launchers = @{}

# Orden en que se abren. La clave es el prefijo de <CLAVE>_PROJECT_DIR en .env.
$Agents = @(
    @{ Key = 'AXI';       Name = 'AXI' },
    @{ Key = 'ROBOFOREX'; Name = 'RoboForex' },
    @{ Key = 'VANTAGE';   Name = 'Vantage' },
    @{ Key = 'IC';        Name = 'ICTrading' }
)

function Write-Log([string]$Message) {
    $line = '{0:yyyy-MM-dd HH:mm:ss}  {1}' -f (Get-Date), $Message
    Write-Host $line
    $dir = Split-Path -Parent $LogPath
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
    Add-Content -Path $LogPath -Value $line -Encoding UTF8
}

function Get-StartupShortcutPath {
    Join-Path ([Environment]::GetFolderPath('Startup')) $ShortcutName
}

function Install-LogonShortcut {
    $target = Join-Path $PSScriptRoot 'start_manager.bat'
    $path = Get-StartupShortcutPath
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $target
    $link.WorkingDirectory = $RepoRoot
    $link.WindowStyle = 7   # minimizada
    $link.Description = 'Levanta el manager MT5 Autotester y sus agentes'
    $link.Save()
    Write-Host "Acceso directo creado: $path"
}

function Uninstall-LogonShortcut {
    $path = Get-StartupShortcutPath
    if (Test-Path $path) {
        Remove-Item -LiteralPath $path
        Write-Host "Acceso directo quitado: $path"
    } else {
        Write-Host "No había acceso directo en $path"
    }
}

function Read-DotEnv([string]$Path) {
    $values = @{}
    if (-not (Test-Path $Path)) { return $values }
    foreach ($raw in Get-Content -Path $Path -Encoding UTF8) {
        $line = $raw.Trim()
        if (-not $line -or $line.StartsWith('#')) { continue }
        $eq = $line.IndexOf('=')
        if ($eq -lt 1) { continue }
        $value = $line.Substring($eq + 1).Trim().Trim('"').Trim("'")
        $values[$line.Substring(0, $eq).Trim()] = $value
    }
    return $values
}

function Test-PortListening([int]$Port) {
    $found = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
    return [bool]$found
}

function Get-NodePort([string]$ProjectDir) {
    $node = Get-NodeConfig $ProjectDir
    if ($node -and $node.port) { return [int]$node.port }
    return $null
}

function Get-NodeConfig([string]$ProjectDir) {
    $config = [IO.Path]::Combine($ProjectDir, 'manager_node.json')
    if (-not (Test-Path -LiteralPath $config)) { return $null }
    return Get-Content -LiteralPath $config -Raw -Encoding UTF8 | ConvertFrom-Json
}

function Test-NodeAnswers($Node) {
    # /health sólo dice que el proceso escucha; /status exige el token y
    # recorre el estado del nodo, que es lo que usa el manager.
    try {
        $status = Invoke-RestMethod -Uri "http://127.0.0.1:$($Node.port)/api/v1/status" `
            -Headers @{ Authorization = "Bearer $($Node.token)" } -TimeoutSec 15
        return [bool]$status.node
    } catch {
        return $false
    }
}

function Test-LauncherClosed([string]$Name) {
    # Sólo se sabe de los agentes abiertos por este script: run_ui.bat espera
    # a `py app_ui.py`, así que su cmd.exe vive mientras viva la ventana.
    $process = $Launchers[$Name]
    if (-not $process) { return $false }
    $process.Refresh()
    return $process.HasExited
}

function Wait-Nodes([hashtable]$Env) {
    # El nodo tarda en escuchar después de abrir la ventana: IC unos 4 min el
    # 2026-11-30 y AXI y RoboForex más de 10 el 2026-12-01, por lo grande de
    # su base. Mientras la ventana siga abierta está cargando, no fallando:
    # el fallo inmediato es que se cierre, y el plazo sólo cubre un cuelgue.
    $pending = @{}
    foreach ($agent in $Agents) {
        $dir = $Env["$($agent.Key)_PROJECT_DIR"]
        if (-not $dir) { continue }
        $node = Get-NodeConfig $dir
        if ($node -and $node.port) { $pending[$agent.Name] = $node }
    }
    $started = Get-Date
    $deadline = $started.AddSeconds($NodeTimeoutSeconds)
    $nextProgress = $started.AddSeconds($NodeProgressSeconds)
    $failed = 0
    while ($pending.Count -and (Get-Date) -lt $deadline) {
        foreach ($name in @($pending.Keys)) {
            if (Test-NodeAnswers $pending[$name]) {
                Write-Log "$($name): nodo respondiendo en $($pending[$name].port)."
                $pending.Remove($name)
            } elseif (Test-LauncherClosed $name) {
                Write-Log "$($name): SE CERRÓ LA VENTANA sin que el nodo respondiera en $($pending[$name].port)."
                $pending.Remove($name)
                $failed++
            }
        }
        if ($pending.Count -and (Get-Date) -ge $nextProgress) {
            $minutes = [int]((Get-Date) - $started).TotalMinutes
            Write-Log ("sigue cargando tras $minutes min: " + (($pending.Keys | Sort-Object) -join ', '))
            $nextProgress = (Get-Date).AddSeconds($NodeProgressSeconds)
        }
        if ($pending.Count) { Start-Sleep -Seconds 5 }
    }
    foreach ($name in $pending.Keys) {
        Write-Log "$($name): EL NODO NO RESPONDE en $($pending[$name].port) tras $NodeTimeoutSeconds s con la ventana abierta."
    }
    return ($pending.Count -eq 0 -and $failed -eq 0)
}

function Test-DockerReady {
    & docker info --format '{{.ServerVersion}}' *> $null
    return ($LASTEXITCODE -eq 0)
}

function Wait-Docker {
    if (Test-DockerReady) { return $true }
    $desktop = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
    if (-not (Get-Process 'Docker Desktop' -ErrorAction SilentlyContinue) -and (Test-Path $desktop)) {
        Write-Log 'Docker no responde: abro Docker Desktop.'
        Start-Process -FilePath $desktop | Out-Null
    }
    $deadline = (Get-Date).AddSeconds($DockerTimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-DockerReady) { return $true }
        Start-Sleep -Seconds 5
    }
    return $false
}

function Start-Manager([hashtable]$Env) {
    # Docker se niega a levantar el contenedor si falta el origen de un bind
    # mount, y su error no dice cuál: se comprueba antes y se nombra.
    $missing = @()
    foreach ($key in ($Env.Keys | Where-Object { $_ -like '*_PROJECT_DIR' } | Sort-Object)) {
        if (-not (Test-Path -LiteralPath $Env[$key])) { $missing += "$key=$($Env[$key])" }
    }
    if ($missing) {
        Write-Log ("MANAGER NO ARRANCADO: en .env hay rutas que no existen -> " + ($missing -join '; '))
        return $false
    }
    if ($DryRun) {
        Write-Log '[simulado] docker compose up -d'
        return $true
    }
    if (-not (Wait-Docker)) {
        Write-Log "MANAGER NO ARRANCADO: Docker no respondió en $DockerTimeoutSeconds s."
        return $false
    }
    # Compose escribe su progreso en stderr. En PowerShell 5.1, con
    # ErrorActionPreference=Stop, `2>&1` convierte la primera línea en un error
    # que corta el script: aquí se baja a Continue y manda el código de salida.
    Push-Location $RepoRoot
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $output = & docker compose up -d 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
        Pop-Location
    }
    foreach ($line in $output) { Write-Log "  docker: $($line.ToString().Trim())" }
    if ($code -ne 0) {
        Write-Log "MANAGER NO ARRANCADO: docker compose up -d salió con código $code."
        return $false
    }
    Write-Log 'Manager en marcha (docker compose up -d).'
    return $true
}

function Start-Agent([hashtable]$Agent, [hashtable]$Env) {
    $key = "$($Agent.Key)_PROJECT_DIR"
    $dir = $Env[$key]
    if (-not $dir) {
        Write-Log "$($Agent.Name): falta $key en .env; no se abre."
        return $false
    }
    # Join-Path revienta si el disco no existe; Combine no mira el disco.
    $bat = [IO.Path]::Combine($dir, 'scripts', 'run_ui.bat')
    if (-not (Test-Path -LiteralPath $bat)) {
        Write-Log "$($Agent.Name): no existe $bat; no se abre."
        return $false
    }
    $port = Get-NodePort $dir
    if ($port -and (Test-PortListening $port)) {
        Write-Log "$($Agent.Name): ya está en marcha (escucha en $port)."
        return $true
    }
    if ($DryRun) {
        Write-Log "$($Agent.Name): [simulado] abriría $bat"
        return $true
    }
    $Launchers[$Agent.Name] = Start-Process -FilePath $bat -WorkingDirectory (Split-Path -Parent $bat) -PassThru
    Write-Log "$($Agent.Name): abierto $bat (nodo en el puerto $port)."
    return $true
}

if ($InstallAtLogon) { Install-LogonShortcut; exit 0 }
if ($UninstallAtLogon) { Uninstall-LogonShortcut; exit 0 }

Write-Log ('--- start_manager' + $(if ($DryRun) { ' (simulado)' } else { '' }) + ' ---')
$envValues = Read-DotEnv (Join-Path $RepoRoot '.env')
$ok = $true
if (-not $SkipManager) { $ok = (Start-Manager $envValues) -and $ok }
foreach ($agent in $Agents) {
    # Un agente roto no puede dejar sin abrir a los siguientes.
    try {
        $ok = (Start-Agent $agent $envValues) -and $ok
    } catch {
        Write-Log "$($agent.Name): error al abrirlo -> $($_.Exception.Message)"
        $ok = $false
    }
}
if (-not $DryRun) { $ok = (Wait-Nodes $envValues) -and $ok }
Write-Log $(if ($ok) { '--- todo en marcha ---' } else { '--- terminado con fallos ---' })
if ($ok) { exit 0 } else { exit 1 }
