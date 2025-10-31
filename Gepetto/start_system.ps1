<#
---
Header_Standard: "V1.2.2"
Title: "Gepetto Debug Control Menu"
DocType: "Code"
CodeType: "Script"
System: "Gepetto"
Subsystem: "Diagnostics"
Component: "Gepetto.Diagnostics.DebugMenu"
FilePath: "Gepetto/start_system.ps1"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: >
  Interactive debug menu for Gepetto AI system.
  Provides manual control over venv, Ollama, logs, and full system startup.
LastReviewed: "2025-10-31"

Author: "Mirko Kubin"
Created_Date: "2025-08-17"
Security_Level: "Internal"
Criticality: "Medium"
License: "Proprietary"
Version: "1.2.0"

Tech_Stack:
  Language: "PowerShell"
  Runtime: "PowerShell 7.4+"
  Platform: ["Windows"]
  Framework: null
  Protocols: ["HTTP"]

Dependencies:
  - type: "Service"
    ref: "Ollama.Server"
  - type: "Component"
    ref: "Gepetto.Start.Main"

Relationships:
  - target: "Ollama.Server"
    type: "depends_on"
    description: "GET /api/tags on 127.0.0.1:11434; start service or CLI"
  - target: "Gepetto.Start.Main"
    type: "uses"
    description: "Invokes start.ps1 when option 5 selected"
  - target: "logs/"
    type: "uses"
    description: "Reads latest log file from logs/"

Usage_Context: >
  Development: Interactive menu for testing and debugging.
  Options: venv activation, Ollama control, log viewing, full system launch.

Test_Coverage: 0
Observed_By: []
DocID: "5643d41283eab3a34c8c929b5944be74"
Correlation_ID: null
Visibility: "Visible"
---

Purpose: Interactive debug menu for Gepetto; venv, Ollama, logs, full startup.
Run: Developer tool; requires PowerShell 7.4+.
#>

#Requires -Version 7.4

# start_system.ps1
# Interactive Debug Menu for Gepetto AI Setup

# Console encoding for proper emoji/umlaut display
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

Clear-Host
Write-Host "===========================" -ForegroundColor Cyan
Write-Host "  Gepetto AI Debug Control  " -ForegroundColor Cyan
Write-Host "===========================`n" -ForegroundColor Cyan

function Pause-And-Wait {
    Write-Host "`nPress any key to continue..."
    $null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
}

$menu = @(
    "1. Activate virtual environment",
    "2. Start Ollama server",
    "3. Test Ollama status",
    "4. Show last log",
    "5. Run Full AI System",
    "6. Exit"
)

function Show-Menu {
    Write-Host "`nAvailable Options:`n"
    $menu | ForEach-Object { Write-Host $_ }
}

function Activate-Venv {
    $venvPath = Join-Path $PSScriptRoot "venv\Scripts\Activate.ps1"
    if (Test-Path $venvPath) {
        try {
            Write-Host "Activating virtual environment..."
            # Dot-source to ensure env changes persist in current session
            . $venvPath
            Write-Host "✅ venv activated." -ForegroundColor Green
        } catch {
            Write-Host ("❌ venv activation failed: {0}" -f $_.Exception.Message) -ForegroundColor Red
        }
    } else {
        Write-Host "Virtual environment not found at $venvPath" -ForegroundColor Red
    }
}

function Start-Ollama {
    Write-Host "Starting Ollama server..."
    
    # Try Windows Service first (preferred method)
    $svc = Get-Service -Name 'Ollama' -ErrorAction SilentlyContinue
    if ($null -ne $svc) {
        try {
            if ($svc.Status -ne 'Running') {
                Start-Service -Name 'Ollama' -ErrorAction Stop
                Write-Host "✅ Ollama service started." -ForegroundColor Green
            } else {
                Write-Host "✅ Ollama service is already running." -ForegroundColor Green
            }
        } catch {
            Write-Host ("⚠️ Service start failed: {0}" -f $_.Exception.Message) -ForegroundColor Yellow
        }
    }
    
    # Fallback: Start via CLI if service not available or failed
    if ($null -eq $svc -or $svc.Status -ne 'Running') {
        try {
            Start-Process -NoNewWindow -FilePath "ollama" -ArgumentList "serve"
            Write-Host "✅ Ollama CLI started (serve mode)." -ForegroundColor Green
        } catch {
            Write-Host ("❌ Could not start Ollama: {0}" -f $_.Exception.Message) -ForegroundColor Red
            return
        }
    }
    
    # Quick verification
    Start-Sleep -Seconds 2
    try {
        $null = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -Method GET -TimeoutSec 3 -ErrorAction Stop
        Write-Host "🔎 Verification: API reachable." -ForegroundColor Green
    } catch {
        Write-Host ("⚠️ Verification failed: {0}" -f $_.Exception.Message) -ForegroundColor Yellow
    }
}

function Test-Ollama {
    try {
        $response = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -Method GET -TimeoutSec 3 -ErrorAction Stop
        Write-Host "✅ Ollama is running. Models:" -ForegroundColor Green
        $models = @($response.models)
        if ($models.Count -gt 0) {
            $models | ForEach-Object { Write-Host "  - $($_.name)" }
        } else {
            Write-Host "  (No models installed)" -ForegroundColor Yellow
        }
    } catch {
        Write-Host ("❌ Ollama is NOT responding: {0}" -f $_.Exception.Message) -ForegroundColor Red
    }
}

function Show-Last-Log {
    $logDir = Join-Path $PSScriptRoot "logs"
    
    if (-not (Test-Path $logDir)) {
        Write-Host "Log directory not found: $logDir" -ForegroundColor Yellow
        return
    }
    
    try {
        $lastLog = Get-ChildItem $logDir -File -Filter *.log -ErrorAction Stop | 
                   Sort-Object LastWriteTime -Descending | 
                   Select-Object -First 1
        
        if ($lastLog) {
            Write-Host "`nShowing last log file: $($lastLog.Name)`n" -ForegroundColor Cyan
            Get-Content $lastLog.FullName -ErrorAction Stop | Out-Host
        } else {
            Write-Host "No log files found in $logDir" -ForegroundColor Yellow
        }
    } catch {
        Write-Host ("Error reading logs: {0}" -f $_.Exception.Message) -ForegroundColor Red
    }
}

function Run-Full-System {
    Write-Host "Starting complete Gepetto AI system..." -ForegroundColor Cyan
    $startScript = Join-Path $PSScriptRoot "start.ps1"
    
    if (-not (Test-Path $startScript)) {
        Write-Host "❌ start.ps1 not found at $startScript" -ForegroundColor Red
        return
    }
    
    & $startScript
    $rc = $LASTEXITCODE
    
    if ($rc -eq 0) {
        Write-Host "`n✅ System startup completed successfully." -ForegroundColor Green
    } else {
        Write-Host ("`n⚠️ start.ps1 exited with code {0}" -f $rc) -ForegroundColor Yellow
    }
}

# Menu Loop
while ($true) {
    Show-Menu
    $choice = Read-Host "`nChoose an option (1-6)"
    
    switch ($choice) {
        "1" { Activate-Venv }
        "2" { Start-Ollama }
        "3" { Test-Ollama }
        "4" { Show-Last-Log }
        "5" { Run-Full-System; break }
        "6" { 
            Write-Host "`nExiting debug menu." -ForegroundColor Cyan
            break 
        }
        default { 
            Write-Host "Invalid choice. Please enter 1-6." -ForegroundColor Yellow 
        }
    }
    
    if ($choice -ne "5" -and $choice -ne "6") {
        Pause-And-Wait
        Clear-Host
        Write-Host "===========================" -ForegroundColor Cyan
        Write-Host "  Gepetto AI Debug Control  " -ForegroundColor Cyan
        Write-Host "===========================`n" -ForegroundColor Cyan
    }
}

exit 0
