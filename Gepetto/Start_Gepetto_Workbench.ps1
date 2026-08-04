<#
.SYNOPSIS
    Gepetto Workbench Launcher - Starts all services with health monitoring

.DESCRIPTION
    Starts Access Service, Router Service, and Caddy reverse proxy with:
    - Windows Terminal panes (if available) or separate windows (fallback)
    - Port availability checks
    - Health monitoring with timeouts
    - Automatic browser launch
    - Clean shutdown on Ctrl+C or service crash

.PARAMETER NoBrowser
    Skip automatic browser launch

.PARAMETER Transcript
    Enable session logging to var\log\

.PARAMETER Legacy
    Force legacy mode (separate windows) even if Windows Terminal is available

.EXAMPLE
    .\Start_Gepetto_Workbench.ps1
    # Standard start with Windows Terminal panes (or fallback)

.EXAMPLE
    .\Start_Gepetto_Workbench.ps1 -Legacy
    # Force separate windows mode

.NOTES
    Version: 2.1.0
    Phase: 2.10b.2 (Bug Fix)
    Author: Claude (Implementation), ChatGPT (Review)
#>

param(
    [switch]$NoBrowser,
    [switch]$Transcript,
    [switch]$Legacy
)

# ============================================================================
# BundleRoot & Config Layer
# ============================================================================

$Root = $PSScriptRoot
$MarkerFile = Join-Path (Join-Path $Root "config") "runtime.json"

if (-not (Test-Path $MarkerFile)) {
    Write-Host "[FATAL] Marker file not found: $MarkerFile" -ForegroundColor Red
    Write-Host "        Start_Gepetto_Workbench.ps1 must be in BundleRoot." -ForegroundColor Red
    exit 1
}

# Load merged config via Python loader (runtime.json + local + ENV)
$RepoRoot = Split-Path $Root -Parent   # repo root - uv project root holds .venv
$VenvPython = Join-Path (Join-Path (Join-Path $RepoRoot ".venv") "Scripts") "python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "[FATAL] Python venv not found: $VenvPython" -ForegroundColor Red
    Write-Host "        Run setup.ps1 first." -ForegroundColor Red
    exit 1
}

$LoaderScript = Join-Path (Join-Path $Root "config") "loader.py"
$ConfigJson = & $VenvPython -c @"
import json, sys
sys.path.insert(0, r'$Root')
from config.loader import load_config, spark_defaulted_warning
cfg = load_config()
warn = spark_defaulted_warning()
print(json.dumps({'config': cfg, 'spark_defaulted_warning': warn}))
"@ 2>&1

if ($LASTEXITCODE -ne 0) {
    Write-Host "[FATAL] Config loader failed:" -ForegroundColor Red
    Write-Host $ConfigJson -ForegroundColor Red
    exit 1
}

try {
    $Parsed = $ConfigJson | ConvertFrom-Json
    $Config = $Parsed.config
    $SparkDefaultedWarning = $Parsed.spark_defaulted_warning
} catch {
    Write-Host "[FATAL] Failed to parse config JSON:" -ForegroundColor Red
    Write-Host $ConfigJson -ForegroundColor Red
    exit 1
}

# BL-062 AP-3.5d-warn: tell the operator when Spark runs on the scrubbed
# 127.0.0.1 default (no runtime.local.json / ENV override) -- degraded, not silent.
if ($SparkDefaultedWarning) {
    Write-Host "  [WARN] $SparkDefaultedWarning" -ForegroundColor Yellow
}

# ============================================================================
# Derived Values from Config
# ============================================================================

$AccessHost  = $Config.services.access.host
$AccessPort  = $Config.services.access.port
$RouterHost  = $Config.services.router.host
$RouterPort  = $Config.services.router.port
$CaddyHost   = $Config.services.caddy.host
$CaddyPort   = $Config.services.caddy.port
$M2Host      = if ($Config.services.m2) { $Config.services.m2.host } else { "127.0.0.1" }
$M2Port      = if ($Config.services.m2) { $Config.services.m2.port } else { 8200 }
$WBHost      = if ($Config.services.workerbee) { $Config.services.workerbee.host } else { "127.0.0.1" }
$WBPort      = if ($Config.services.workerbee) { $Config.services.workerbee.port } else { 8300 }

# $ServicesDir removed (Phase 2.20 - services/ no longer exists)
$CaddyExe    = $Config.paths.caddy_bin
$Caddyfile   = $Config.paths.caddyfile
$CaddyDir    = Split-Path $CaddyExe
$PythonPathParent = Split-Path -Parent $Root  # RepoRoot for PYTHONPATH

# ============================================================================
# Export ENV for Caddy (reads {$GEPETTO_*} from environment)
# ============================================================================

$env:GEPETTO_ACCESS_HOST      = $AccessHost
$env:GEPETTO_ACCESS_PORT      = $AccessPort
$env:GEPETTO_ROUTER_HOST      = $RouterHost
$env:GEPETTO_ROUTER_PORT      = $RouterPort
$env:GEPETTO_CADDY_PORT       = $CaddyPort
$env:GEPETTO_CADDY_HOST       = $CaddyHost
$env:GEPETTO_M2_HOST          = $M2Host
$env:GEPETTO_M2_PORT          = $M2Port
$env:GEPETTO_WORKERBEE_HOST   = $WBHost
$env:GEPETTO_WORKERBEE_PORT   = $WBPort
$env:GEPETTO_UI_ROOT          = $Config.paths.ui_root

# Export Spark endpoint for Router (if configured beyond default)
$env:GEPETTO_SPARK_ENDPOINT = $Config.spark.endpoint

# Extract host from Spark endpoint for Router ENV Bridge (Decision #17)
$SparkUri = [System.Uri]$Config.spark.endpoint
$env:GEPETTO_SPARK_HOST = $SparkUri.Host

# ============================================================================
# Startup Log
# ============================================================================

$StartupLogDir = $Config.paths.logs_dir
if (-not (Test-Path $StartupLogDir)) {
    New-Item -ItemType Directory -Force -Path $StartupLogDir | Out-Null
}
$StartupLog = Join-Path $StartupLogDir "startup.log"

function Write-StartupLog($msg) {
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    "$ts  $msg" | Out-File -FilePath $StartupLog -Append -Encoding UTF8
}

# Write resolved config to startup log
Write-StartupLog "=== Gepetto Workbench starting ==="
Write-StartupLog "BundleRoot:    $Root"
Write-StartupLog "RepoRoot:      $PythonPathParent"
Write-StartupLog "Python svc cwd: $PythonPathParent"
Write-StartupLog "Caddy cwd:      $CaddyDir"
Write-StartupLog "Access:        ${AccessHost}:${AccessPort}"
Write-StartupLog "Router:        ${RouterHost}:${RouterPort}"
Write-StartupLog "Caddy:         ${CaddyHost}:${CaddyPort}"
Write-StartupLog "M2:            ${M2Host}:${M2Port}"
Write-StartupLog "WorkerBee:     ${WBHost}:${WBPort}"
Write-StartupLog "UI Root:       $($Config.paths.ui_root)"
Write-StartupLog "Spark:         $($Config.spark.endpoint)"
Write-StartupLog "Spark Host:    $($SparkUri.Host)"
if ($SparkDefaultedWarning) {
    Write-StartupLog "WARN: $SparkDefaultedWarning"
}
Write-StartupLog "Python:        $VenvPython"

# Mode detection
$script:useWindowsTerminal = $false
$script:processes = @()
$script:tempScripts = @()

# =============================================================================
# Utility Functions
# =============================================================================

function Test-WindowsTerminalAvailable {
    if ($Legacy) {
        Write-Host "  [i] Legacy mode forced by parameter" -ForegroundColor Gray
        return $false
    }
    
    $wtPath = Get-Command wt.exe -ErrorAction SilentlyContinue
    if ($wtPath) {
        Write-Host "  [+] Windows Terminal available" -ForegroundColor Green
        return $true
    } else {
        Write-Host "  [i] Windows Terminal not found, using legacy mode" -ForegroundColor Yellow
        return $false
    }
}

function Test-Prerequisites {
    Write-Host "`n[*] Checking prerequisites..." -ForegroundColor Cyan
    
    $missing = @()
    
    # Services directory check removed (Phase 2.20 - Access Service now starts from BundleRoot)
    if (-not (Test-Path $CaddyExe)) {
        $missing += "Caddy executable: $CaddyExe"
    }
    if (-not (Test-Path $Caddyfile)) {
        $missing += "Caddyfile: $Caddyfile"
    }
    if (-not (Test-Path $VenvPython)) {
        $missing += "Python venv: $VenvPython"
    }
    
    if ($missing.Count -gt 0) {
        Write-Host "`n[!] Missing prerequisites:" -ForegroundColor Red
        foreach ($item in $missing) {
            Write-Host "   - $item" -ForegroundColor Red
        }
        Write-Host "`nPlease ensure Gepetto is properly installed." -ForegroundColor Yellow
        exit 1
    }
    
    Write-Host "  [+] All prerequisites found" -ForegroundColor Green
    
    # Check Windows Terminal availability
    $script:useWindowsTerminal = Test-WindowsTerminalAvailable
}

function Test-PortInUse {
    param([int]$Port)
    
    try {
        $listener = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
        return ($null -ne $listener)
    }
    catch {
        try {
            $tcpListener = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, $Port)
            $tcpListener.Start()
            $tcpListener.Stop()
            return $false
        }
        catch {
            return $true
        }
    }
}

function Test-AllPortsAvailable {
    Write-Host "`n[*] Checking port availability..." -ForegroundColor Cyan
    
    $ports = @(
        @{Port=$AccessPort; Service="Access Service"},
        @{Port=$RouterPort; Service="Router Service"},
        @{Port=$M2Port;     Service="M2 Service"},
        @{Port=$WBPort;     Service="S5 Worker Bee"},
        @{Port=$CaddyPort;  Service="Caddy Proxy"}
    )
    
    $blocked = @()
    
    foreach ($portInfo in $ports) {
        if (Test-PortInUse $portInfo.Port) {
            $blocked += "$($portInfo.Port) ($($portInfo.Service))"
        }
        else {
            Write-Host "  [+] Port $($portInfo.Port) available" -ForegroundColor Green
        }
    }
    
    if ($blocked.Count -gt 0) {
        Write-Host "`n[!] Ports already in use: $($blocked -join ', ')" -ForegroundColor Red
        Write-Host "Gepetto services may already be running." -ForegroundColor Yellow
        Write-Host "Please stop existing instances or check for port conflicts." -ForegroundColor Yellow
        exit 1
    }
}

function Test-ServiceHealth {
    param(
        [string]$Name,
        [string]$Url,
        [int]$MaxWaitSeconds = 15
    )
    
    Write-Host "  Checking $Name..." -ForegroundColor Gray
    
    for ($i = 0; $i -lt $MaxWaitSeconds; $i++) {
        try {
            $response = Invoke-WebRequest -Uri $Url -TimeoutSec 2 -UseBasicParsing -ErrorAction Stop
            if ($response.StatusCode -eq 200) {
                Write-Host "  [+] $Name healthy" -ForegroundColor Green
                return $true
            }
        }
        catch {
            # Retry silently
        }
        Start-Sleep -Seconds 1
    }
    
    Write-Host "  [!] $Name timeout after ${MaxWaitSeconds}s" -ForegroundColor Red
    return $false
}

# =============================================================================
# Legacy Mode (Separate Windows)
# =============================================================================

function Start-GepettoProcessLegacy {
    param(
        [string]$Name,
        [string]$FilePath,
        [string[]]$ArgumentList,
        [string]$WorkingDirectory
    )
    
    Write-Host "  Starting $Name..." -ForegroundColor Gray
    
    # Build argument string
    $argArray = @()
    foreach ($arg in $ArgumentList) {
        if ($arg -match '\s') {
            $argArray += "`"$arg`""
        } else {
            $argArray += $arg
        }
    }
    $argString = $argArray -join " "
    
    # Command to run in separate window
    $command = @"
`$env:PYTHONPATH = '$PythonPathParent'
Set-Location '$WorkingDirectory'
Write-Host '========================================' -ForegroundColor Cyan
Write-Host ' $Name' -ForegroundColor Cyan
Write-Host '========================================' -ForegroundColor Cyan
Write-Host ''
& '$FilePath' $argString
if (`$LASTEXITCODE -ne 0) {
    Write-Host ''
    Write-Host '[!] Process exited with code: ' -NoNewline -ForegroundColor Red
    Write-Host `$LASTEXITCODE -ForegroundColor Yellow
    Start-Sleep -Seconds 3
}
"@
    
    $proc = Start-Process `
        -FilePath "powershell.exe" `
        -ArgumentList "-NoProfile", "-Command", $command `
        -PassThru `
        -WindowStyle Normal
    
    $script:processes += $proc
    Write-Host "  [+] $Name started (PID: $($proc.Id))" -ForegroundColor Green
    
    return $proc
}

function Start-ServicesLegacy {
    Write-Host "`n[*] Starting services (legacy mode - separate windows)..." -ForegroundColor Cyan
    
    $script:processes = @()
    
    Start-GepettoProcessLegacy `
        -Name "Access Service" `
        -FilePath $VenvPython `
        -ArgumentList @("-m", "Gepetto.EC.file_service.adapters.http_adapter") `
        -WorkingDirectory $PythonPathParent | Out-Null
    
    Start-GepettoProcessLegacy `
        -Name "Router Service" `
        -FilePath $VenvPython `
        -ArgumentList @("-m", "uvicorn", "Gepetto.EC.router.service:app", "--host", $RouterHost, "--port", $RouterPort) `
        -WorkingDirectory $PythonPathParent | Out-Null
    
    # WP 3.3: S5 Worker Bee + M2 Service (no hard dependency between them)
    Start-GepettoProcessLegacy `
        -Name "S5 Worker Bee" `
        -FilePath $VenvPython `
        -ArgumentList @("-m", "Gepetto.EC.workerbee.http_adapter") `
        -WorkingDirectory $PythonPathParent | Out-Null
    
    Start-GepettoProcessLegacy `
        -Name "M2 Service" `
        -FilePath $VenvPython `
        -ArgumentList @("-m", "Gepetto.M2.service") `
        -WorkingDirectory $PythonPathParent | Out-Null
    
    Start-GepettoProcessLegacy `
        -Name "Caddy Proxy" `
        -FilePath $CaddyExe `
        -ArgumentList @("run", "--config", $Caddyfile) `
        -WorkingDirectory $CaddyDir | Out-Null
}

function Stop-ServicesLegacy {
    Write-Host "`n[*] Stopping all services..." -ForegroundColor Yellow
    
    foreach ($proc in $script:processes) {
        try {
            if (-not $proc.HasExited) {
                Write-Host "  Stopping PID $($proc.Id) and children..." -ForegroundColor Gray
                taskkill /T /F /PID $proc.Id 2>$null | Out-Null
            }
        }
        catch {
            # Process already stopped
        }
    }
    
    Write-Host "[+] All services stopped" -ForegroundColor Green
}

function Test-ServicesRunningLegacy {
    foreach ($proc in $script:processes) {
        if ($proc.HasExited) {
            Write-Host "`n[!] Service crashed (PID $($proc.Id), Exit Code: $($proc.ExitCode))" -ForegroundColor Red
            return $false
        }
    }
    return $true
}

# =============================================================================
# Windows Terminal Mode (Panes)
# =============================================================================

function New-ServiceScript {
    param(
        [string]$Name,
        [string]$FilePath,
        [string[]]$ArgumentList,
        [string]$WorkingDirectory
    )
    
    # Build argument string
    $argArray = @()
    foreach ($arg in $ArgumentList) {
        if ($arg -match '\s') {
            $argArray += "`"$arg`""
        } else {
            $argArray += $arg
        }
    }
    $argString = $argArray -join " "
    
    # Create temp script
    $tempScript = Join-Path $env:TEMP "gepetto_$($Name -replace '\s','_')_$(Get-Random).ps1"
    
    $scriptContent = @"
`$Host.UI.RawUI.WindowTitle = '$Name'
`$env:PYTHONPATH = '$PythonPathParent'
Set-Location '$WorkingDirectory'
Write-Host '========================================' -ForegroundColor Cyan
Write-Host ' $Name' -ForegroundColor Cyan
Write-Host '========================================' -ForegroundColor Cyan
Write-Host ''
& '$FilePath' $argString
Write-Host ''
Write-Host '[!] Service stopped. Press Enter to close...' -ForegroundColor Yellow
Read-Host
"@
    
    Set-Content -Path $tempScript -Value $scriptContent -Encoding UTF8
    $script:tempScripts += $tempScript
    
    return $tempScript
}

function Start-ServicesWindowsTerminal {
    Write-Host "`n[*] Starting services (Windows Terminal panes)..." -ForegroundColor Cyan
    
    # Create temp scripts for each service
    $accessScript = New-ServiceScript `
        -Name "Access Service" `
        -FilePath $VenvPython `
        -ArgumentList @("-m", "Gepetto.EC.file_service.adapters.http_adapter") `
        -WorkingDirectory $PythonPathParent
    
    $routerScript = New-ServiceScript `
        -Name "Router Service" `
        -FilePath $VenvPython `
        -ArgumentList @("-m", "uvicorn", "Gepetto.EC.router.service:app", "--host", $RouterHost, "--port", $RouterPort) `
        -WorkingDirectory $PythonPathParent
    
    # WP 3.3: S5 Worker Bee + M2 Service
    $workerScript = New-ServiceScript `
        -Name "S5 Worker Bee" `
        -FilePath $VenvPython `
        -ArgumentList @("-m", "Gepetto.EC.workerbee.http_adapter") `
        -WorkingDirectory $PythonPathParent
    
    $m2Script = New-ServiceScript `
        -Name "M2 Service" `
        -FilePath $VenvPython `
        -ArgumentList @("-m", "Gepetto.M2.service") `
        -WorkingDirectory $PythonPathParent
    
    $caddyScript = New-ServiceScript `
        -Name "Caddy Proxy" `
        -FilePath $CaddyExe `
        -ArgumentList @("run", "--config", $Caddyfile) `
        -WorkingDirectory $CaddyDir
    
    # Start Windows Terminal with panes
    # Layout: Access | Router  | S5 Worker
    #         -------+---------+----------
    #           M2   |     Caddy
    Write-Host "  Launching Windows Terminal with service panes..." -ForegroundColor Gray
    
    # Build wt.exe command as a single string (semicolons must be escaped for cmd)
    # Using cmd /c to avoid PowerShell semicolon interpretation
    $wtCommand = "wt.exe -w 0 new-tab --title `"Access Service`" powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$accessScript`" `; split-pane -V --title `"Router Service`" powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$routerScript`" `; split-pane -V --title `"S5 Worker Bee`" powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$workerScript`" `; split-pane -H -s 0.5 --title `"M2 Service`" powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$m2Script`" `; split-pane -V --title `"Caddy Proxy`" powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$caddyScript`""
    
    # Execute via cmd to handle wt.exe's semicolon syntax
    cmd /c $wtCommand
    
    # Give Windows Terminal time to spawn the panes and start processes
    Write-Host "  [i] Waiting for services to initialize..." -ForegroundColor Gray
    Start-Sleep -Seconds 4
    
    Write-Host "  [+] Windows Terminal started with 5 panes" -ForegroundColor Green
}

function Stop-ServicesWindowsTerminal {
    Write-Host "`n[*] Stopping all services..." -ForegroundColor Yellow
    
    # Kill processes by port (we don't have direct PIDs in WT mode)
    $ports = @(
        @{Port=$AccessPort; Name="Access Service (python)"},
        @{Port=$RouterPort; Name="Router Service (python)"},
        @{Port=$M2Port;     Name="M2 Service (python)"},
        @{Port=$WBPort;     Name="S5 Worker Bee (python)"},
        @{Port=$CaddyPort;  Name="Caddy Proxy"}
    )
    
    foreach ($portInfo in $ports) {
        try {
            $connections = Get-NetTCPConnection -LocalPort $portInfo.Port -State Listen -ErrorAction SilentlyContinue
            foreach ($conn in $connections) {
                $proc = Get-Process -Id $conn.OwningProcess -ErrorAction SilentlyContinue
                if ($proc) {
                    Write-Host "  Stopping $($portInfo.Name) (PID $($proc.Id))..." -ForegroundColor Gray
                    taskkill /T /F /PID $proc.Id 2>$null | Out-Null
                }
            }
        }
        catch {
            # Port not in use or process already stopped
        }
    }
    
    # Cleanup temp scripts
    foreach ($script in $script:tempScripts) {
        if (Test-Path $script) {
            Remove-Item $script -Force -ErrorAction SilentlyContinue
        }
    }
    
    Write-Host "[+] All services stopped" -ForegroundColor Green
}

function Test-ServicesRunningWindowsTerminal {
    # In WT mode, we check if ports are still listening
    $ports = @($AccessPort, $RouterPort, $M2Port, $WBPort, $CaddyPort)
    
    foreach ($port in $ports) {
        if (-not (Test-PortInUse $port)) {
            Write-Host "`n[!] Service on port $port is no longer running" -ForegroundColor Red
            return $false
        }
    }
    return $true
}

# =============================================================================
# Main Script
# =============================================================================

Write-Host "`n========================================" -ForegroundColor Cyan
Write-Host " Starting Gepetto Workbench" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

# Optional transcript logging
if ($Transcript) {
    $transcriptDir = $Config.paths.logs_dir
    if (-not (Test-Path $transcriptDir)) {
        New-Item -ItemType Directory -Path $transcriptDir -Force | Out-Null
    }
    
    $timestamp = Get-Date -Format "yyyy-MM-dd_HHmmss"
    $transcriptPath = Join-Path $transcriptDir "start-gepetto_$timestamp.log"
    Start-Transcript -Path $transcriptPath
    Write-Host "[*] Logging to: $transcriptPath" -ForegroundColor Gray
}

# Phase 0: Database integrity preflight (BL-054 B2) - bounded auto-recovery of
# every managed DB before any service starts.
Write-Host "`n[*] Database integrity preflight..." -ForegroundColor Cyan
$env:PYTHONPATH = $PythonPathParent
$PreflightResult = & $VenvPython -m Gepetto.persistence preflight 2>&1
$PreflightExit = $LASTEXITCODE
$PreflightResult | ForEach-Object { Write-Host "  $_" -ForegroundColor Gray }
if ($PreflightExit -ne 0) {
    Write-Host "  [!] Preflight failed (exit $PreflightExit) - auto-recovery could not make all databases bootable." -ForegroundColor Red
    $PreflightResult | ForEach-Object { Write-StartupLog "PREFLIGHT: $_" }
    Write-StartupLog "Preflight:     FAILED (exit $PreflightExit)"
    # Hold the window open: the operator must read the panic marker path +
    # recovery command before this console closes on exit.
    Write-Host ""
    Write-Host "Press Enter to close..." -ForegroundColor Yellow
    Read-Host | Out-Null
    exit 1
}
Write-Host "  [+] All databases bootable" -ForegroundColor Green
Write-StartupLog "Preflight:     OK"

try {
    # Phase 1: Prerequisites & Mode Detection
    Test-Prerequisites
    Test-AllPortsAvailable
    
    # Phase 2: Start Services (mode-dependent)
    if ($script:useWindowsTerminal) {
        Start-ServicesWindowsTerminal
    } else {
        Start-ServicesLegacy
    }
    
    # Phase 3: Health Checks (same for both modes)
    Write-Host "`n[*] Running health checks (backends)..." -ForegroundColor Cyan
    
    if (-not (Test-ServiceHealth "Access Service" "http://${AccessHost}:${AccessPort}/health")) {
        throw "Access Service failed to start"
    }
    
    if (-not (Test-ServiceHealth "Router Service" "http://${RouterHost}:${RouterPort}/api/health")) {
        throw "Router Service failed to start"
    }
    
    # WP 3.3: S5 and M2 health checks (non-fatal - M2 tolerates S5 being down per AD-3.9)
    $s5Healthy = Test-ServiceHealth "S5 Worker Bee" "http://${WBHost}:${WBPort}/health"
    if (-not $s5Healthy) {
        Write-Host "  [!] S5 Worker Bee not available - worker execution degraded" -ForegroundColor Yellow
        Write-StartupLog "WARNING: S5 Worker Bee not healthy"
    }
    
    $m2Healthy = Test-ServiceHealth "M2 Service" "http://${M2Host}:${M2Port}/health"
    if (-not $m2Healthy) {
        Write-Host "  [!] M2 Service not available - execution routing unavailable" -ForegroundColor Yellow
        Write-StartupLog "WARNING: M2 Service not healthy"
    }
    
    Write-Host "`n[*] Running health checks (proxy)..." -ForegroundColor Cyan
    
    if (-not (Test-ServiceHealth "Caddy -> Access" "http://${CaddyHost}:${CaddyPort}/access/health")) {
        throw "Caddy proxy routing to Access failed"
    }
    
    if (-not (Test-ServiceHealth "Caddy -> Router" "http://${CaddyHost}:${CaddyPort}/router/api/health")) {
        throw "Caddy proxy routing to Router failed"
    }
    
    # WP 3.3: Caddy -> M2 (non-fatal, M2 may not be running)
    if ($m2Healthy) {
        if (-not (Test-ServiceHealth "Caddy -> M2" "http://${CaddyHost}:${CaddyPort}/m2/health")) {
            Write-Host "  [!] Caddy -> M2 routing not working" -ForegroundColor Yellow
        }
    }
    
    # Phase 4: Success
    Write-Host "`n========================================" -ForegroundColor Green
    Write-Host " [+] All services healthy!" -ForegroundColor Green
    Write-Host "========================================" -ForegroundColor Green
    
    if ($script:useWindowsTerminal) {
        Write-Host "`n   Mode: Windows Terminal (panes)" -ForegroundColor Gray
    } else {
        Write-Host "`n   Mode: Legacy (separate windows)" -ForegroundColor Gray
    }
    Write-Host "   UI: http://${CaddyHost}:${CaddyPort}/" -ForegroundColor White
    
    if (-not $NoBrowser) {
        Write-Host "`n[*] Opening Gepetto Workbench in browser..." -ForegroundColor Cyan
        Start-Process "http://${CaddyHost}:${CaddyPort}/"
    }
    
    Write-Host "`nPress Ctrl+C to stop all services" -ForegroundColor Gray
    Write-Host ""
    
    # Phase 5: Monitoring Loop
    while ($true) {
        Start-Sleep -Seconds 5
        
        if ($script:useWindowsTerminal) {
            if (-not (Test-ServicesRunningWindowsTerminal)) {
                throw "Service failure detected"
            }
        } else {
            if (-not (Test-ServicesRunningLegacy)) {
                throw "Service failure detected"
            }
        }
    }
}
finally {
    if ($script:useWindowsTerminal) {
        Stop-ServicesWindowsTerminal
    } else {
        Stop-ServicesLegacy
    }
    
    if ($Transcript) {
        Stop-Transcript
    }
}
