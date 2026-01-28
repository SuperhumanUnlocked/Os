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
    Enable session logging to .gepetto\logs\

.PARAMETER Legacy
    Force legacy mode (separate windows) even if Windows Terminal is available

.EXAMPLE
    .\Start_Gepetto_Workbench.ps1
    # Standard start with Windows Terminal panes (or fallback)

.EXAMPLE
    .\Start_Gepetto_Workbench.ps1 -Legacy
    # Force separate windows mode

.NOTES
    Version: 1.1.0
    Phase: 2.9.3.1 (S1)
    Author: Claude (Implementation), ChatGPT (Review)
    Change: Windows Terminal panes support with automatic fallback
#>

param(
    [switch]$NoBrowser,
    [switch]$Transcript,
    [switch]$Legacy
)

# Configuration - Dynamic Paths
$Root = $PSScriptRoot
$ServicesDir = Join-Path $Root "services"
$CaddyExe = Join-Path $Root "tools\caddy\caddy.exe"
$Caddyfile = Join-Path $Root "tools\caddy\Caddyfile"
$CaddyDir = Split-Path $CaddyExe
$VenvPython = Join-Path $Root "venv\Scripts\python.exe"
$PythonPathParent = Split-Path -Parent $Root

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
    
    if (-not (Test-Path $ServicesDir)) {
        $missing += "Services directory: $ServicesDir"
    }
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
        @{Port=8100; Service="Access Service"},
        @{Port=8000; Service="Router Service"},
        @{Port=8080; Service="Caddy Proxy"}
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
        -ArgumentList @("-m", "access.adapters.http_adapter") `
        -WorkingDirectory $ServicesDir | Out-Null
    
    Start-GepettoProcessLegacy `
        -Name "Router Service" `
        -FilePath $VenvPython `
        -ArgumentList @("-m", "uvicorn", "Gepetto.services.router.service:app", "--host", "127.0.0.1", "--port", "8000") `
        -WorkingDirectory $Root | Out-Null
    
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
        -ArgumentList @("-m", "access.adapters.http_adapter") `
        -WorkingDirectory $ServicesDir
    
    $routerScript = New-ServiceScript `
        -Name "Router Service" `
        -FilePath $VenvPython `
        -ArgumentList @("-m", "uvicorn", "Gepetto.services.router.service:app", "--host", "127.0.0.1", "--port", "8000") `
        -WorkingDirectory $Root
    
    $caddyScript = New-ServiceScript `
        -Name "Caddy Proxy" `
        -FilePath $CaddyExe `
        -ArgumentList @("run", "--config", $Caddyfile) `
        -WorkingDirectory $CaddyDir
    
    # Start Windows Terminal with panes
    # Layout: Access | Router
    #         -------+-------
    #              Caddy
    Write-Host "  Launching Windows Terminal with service panes..." -ForegroundColor Gray
    
    # Build wt.exe command as a single string (semicolons must be escaped for cmd)
    # Using cmd /c to avoid PowerShell semicolon interpretation
    $wtCommand = "wt.exe -w 0 new-tab --title `"Access Service`" powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$accessScript`" `; split-pane -V --title `"Router Service`" powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$routerScript`" `; split-pane -H -s 0.5 --title `"Caddy Proxy`" powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$caddyScript`""
    
    # Execute via cmd to handle wt.exe's semicolon syntax
    cmd /c $wtCommand
    
    # Give Windows Terminal time to spawn the panes and start processes
    Write-Host "  [i] Waiting for services to initialize..." -ForegroundColor Gray
    Start-Sleep -Seconds 3
    
    Write-Host "  [+] Windows Terminal started with 3 panes" -ForegroundColor Green
}

function Stop-ServicesWindowsTerminal {
    Write-Host "`n[*] Stopping all services..." -ForegroundColor Yellow
    
    # Kill processes by port (we don't have direct PIDs in WT mode)
    $ports = @(
        @{Port=8100; Name="Access Service (python)"},
        @{Port=8000; Name="Router Service (python)"},
        @{Port=8080; Name="Caddy Proxy"}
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
    $ports = @(8100, 8000, 8080)
    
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
    $logDir = Join-Path $Root ".gepetto\logs"
    if (-not (Test-Path $logDir)) {
        New-Item -ItemType Directory -Path $logDir | Out-Null
    }
    
    $timestamp = Get-Date -Format "yyyy-MM-dd_HHmmss"
    $transcriptPath = Join-Path $logDir "start-gepetto_$timestamp.log"
    Start-Transcript -Path $transcriptPath
    Write-Host "[*] Logging to: $transcriptPath" -ForegroundColor Gray
}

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
    
    if (-not (Test-ServiceHealth "Access Service" "http://127.0.0.1:8100/health")) {
        throw "Access Service failed to start"
    }
    
    if (-not (Test-ServiceHealth "Router Service" "http://127.0.0.1:8000/api/health")) {
        throw "Router Service failed to start"
    }
    
    Write-Host "`n[*] Running health checks (proxy)..." -ForegroundColor Cyan
    
    if (-not (Test-ServiceHealth "Caddy -> Access" "http://127.0.0.1:8080/access/health")) {
        throw "Caddy proxy routing to Access failed"
    }
    
    if (-not (Test-ServiceHealth "Caddy -> Router" "http://127.0.0.1:8080/router/api/health")) {
        throw "Caddy proxy routing to Router failed"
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
    Write-Host "   UI: http://localhost:8080/" -ForegroundColor White
    
    if (-not $NoBrowser) {
        Write-Host "`n[*] Opening Gepetto Workbench in browser..." -ForegroundColor Cyan
        Start-Process "http://localhost:8080/"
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
