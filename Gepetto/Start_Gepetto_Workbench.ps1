<#
.SYNOPSIS
    Gepetto Workbench Launcher - Starts all services with health monitoring

.DESCRIPTION
    Starts Access Service, Router Service, and Caddy reverse proxy with:
    - Port availability checks
    - Health monitoring with timeouts
    - Separate console windows per service
    - Automatic browser launch
    - Clean shutdown on Ctrl+C or service crash

.PARAMETER NoBrowser
    Skip automatic browser launch

.PARAMETER Transcript
    Enable session logging to .gepetto\logs\

.EXAMPLE
    .\Start_Gepetto_Workbench.ps1
    # Standard start with browser

.EXAMPLE
    .\Start_Gepetto_Workbench.ps1 -NoBrowser
    # Start services only, no browser

.EXAMPLE
    .\Start_Gepetto_Workbench.ps1 -Transcript
    # Start with session logging

.NOTES
    Version: 1.0.2
    Phase: 2.9 WP-5
    Author: Claude (Implementation), ChatGPT & Gemini (Review)
    Fixed: Unicode characters causing parse errors
#>

param(
    [switch]$NoBrowser,
    [switch]$Transcript
)

# Configuration - Dynamic Paths
$Root = $PSScriptRoot
$ServicesDir = Join-Path $Root "services"
$CaddyExe = Join-Path $Root "tools\caddy\caddy.exe"
$Caddyfile = Join-Path $Root "tools\caddy\Caddyfile"
$VenvPython = Join-Path $Root "venv\Scripts\python.exe"

# Process tracking
$script:processes = @()

# Functions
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

function Start-GepettoProcess {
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
    
    # Set PYTHONPATH for child process
    $pythonPathParent = Split-Path -Parent $PSScriptRoot
    
    # Command to run in separate window
    $command = @"
`$env:PYTHONPATH = '$pythonPathParent'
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

function Test-ServiceHealth {
    param(
        [string]$Name,
        [string]$Url,
        [int]$MaxWaitSeconds = 10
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

function Stop-AllProcesses {
    Write-Host "`n[*] Stopping all services..." -ForegroundColor Yellow
    
    foreach ($proc in $script:processes) {
        try {
            if (-not $proc.HasExited) {
                Write-Host "  Stopping PID $($proc.Id) and children..." -ForegroundColor Gray
                # Use taskkill /T to kill process tree (wrapper + child processes)
                # /T = terminate all child processes
                # /F = force terminate
                taskkill /T /F /PID $proc.Id 2>$null | Out-Null
            }
        }
        catch {
            # Process already stopped
        }
    }
    
    Write-Host "[+] All services stopped" -ForegroundColor Green
}

# Main Script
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
    # Phase 1: Prerequisites
    Test-Prerequisites
    Test-AllPortsAvailable
    
    # Phase 2: Start Backend Services
    Write-Host "`n[*] Starting backend services..." -ForegroundColor Cyan
    
    $accessProc = Start-GepettoProcess `
        -Name "Access Service" `
        -FilePath $VenvPython `
        -ArgumentList @("-m", "access.adapters.http_adapter") `
        -WorkingDirectory $ServicesDir
    
    $routerProc = Start-GepettoProcess `
        -Name "Router Service" `
        -FilePath $VenvPython `
        -ArgumentList @("-m", "uvicorn", "Gepetto.services.router.service:app", "--host", "127.0.0.1", "--port", "8000") `
        -WorkingDirectory $Root
    
    # Phase 3: Direct Health Checks
    Write-Host "`n[*] Running health checks (backends)..." -ForegroundColor Cyan
    
    if (-not (Test-ServiceHealth "Access Service" "http://127.0.0.1:8100/health")) {
        throw "Access Service failed to start"
    }
    
    if (-not (Test-ServiceHealth "Router Service" "http://127.0.0.1:8000/api/health")) {
        throw "Router Service failed to start"
    }
    
    # Phase 4: Start Caddy
    Write-Host "`n[*] Starting reverse proxy..." -ForegroundColor Cyan
    
    $caddyProc = Start-GepettoProcess `
        -Name "Caddy Proxy" `
        -FilePath $CaddyExe `
        -ArgumentList @("run", "--config", $Caddyfile) `
        -WorkingDirectory (Split-Path $CaddyExe)
    
    # Phase 5: Proxy Health Checks
    Write-Host "`n[*] Running health checks (proxy)..." -ForegroundColor Cyan
    
    if (-not (Test-ServiceHealth "Caddy -> Access" "http://127.0.0.1:8080/access/health")) {
        throw "Caddy proxy routing to Access failed"
    }
    
    if (-not (Test-ServiceHealth "Caddy -> Router" "http://127.0.0.1:8080/router/api/health")) {
        throw "Caddy proxy routing to Router failed"
    }
    
    # Phase 6: Success
    Write-Host "`n========================================" -ForegroundColor Green
    Write-Host " [+] All services healthy!" -ForegroundColor Green
    Write-Host "========================================" -ForegroundColor Green
    Write-Host "`n   UI: http://localhost:8080/" -ForegroundColor White
    
    if (-not $NoBrowser) {
        Write-Host "`n[*] Opening Gepetto Workbench in browser..." -ForegroundColor Cyan
        Start-Process "http://localhost:8080/"
    }
    
    Write-Host "`nPress Ctrl+C to stop all services" -ForegroundColor Gray
    Write-Host ""
    
    # Phase 7: Monitoring Loop
    while ($true) {
        Start-Sleep -Seconds 5
        
        foreach ($proc in $script:processes) {
            if ($proc.HasExited) {
                Write-Host "`n[!] Service crashed (PID $($proc.Id), Exit Code: $($proc.ExitCode))" -ForegroundColor Red
                throw "Service failure detected"
            }
        }
    }
}
finally {
    Stop-AllProcesses
    
    if ($Transcript) {
        Stop-Transcript
    }
}
