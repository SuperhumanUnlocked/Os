---
Title: "Gepetto Debug Control Menu"
DocType: "Code"
CodeType: "Script"
System: "Gepetto"
Subsystem: "Diagnostics"
Component: "Gepetto.Diagnostics.DebugMenu"
FilePath: "Gepetto_OS/start_system.ps1"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Author: "Mirko Kubin"
Created_Date: "2025-08-17"
Maturity: "4 - Mature"
Status: "Active"
Summary: >
  Interactive debug menu for Gepetto AI system.
  Provides manual control over venv, Ollama, logs, and full system startup.
LastReviewed: "2025-10-26"

# --- Optional: Security & Governance ---
Security_Level: "Internal"
Criticality: "Medium"
License: "Proprietary"

# --- Optional: Versioning & Lifecycle ---
Version: "1.0.0"
Deprecated_Date: null
Retired_Date: null

# --- Optional: Technical Context ---
Tech_Stack:
  Language: "PowerShell"
  Runtime: "PowerShell 5.1+"
  Platform: ["Windows"]
  Framework: null
  Protocols: ["HTTP"]

# --- Optional: Dependencies & Relations ---
Dependencies:
  - type: "Service"
    ref: "Ollama.Server"
  - type: "Component"
    ref: "Gepetto.Start.Main"
  - type: "ExternalSystem"
    ref: "VirtualEnv"

Relates_To:
  - "start.ps1"
  - "gateway/security_gateway.py"

Relationships:
  - target: "Ollama.Server"
    type: "depends_on"
    description: "Monitors and controls Ollama service status"
  - target: "Gepetto.Start.Main"
    type: "uses"
    description: "Delegates to full system startup"

# --- Optional: Observability & Identity ---
Test_Coverage: 0
Observed_By: []
DocID: "5643d41283eab3a34c8c929b5944be74"
Correlation_ID: null
Visibility: "Visible"
---

# start_system.ps1
# Interactive Debug Menu for Gepetto AI Setup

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
    "4. Show last security log",
    "5. Run Full AI System",
    "6. Exit"
)

function Show-Menu {
    Write-Host "`nAvailable Options:`n"
    $menu | ForEach-Object { Write-Host $_ }
}

function Activate-Venv {
    $venvPath = "$PSScriptRoot\..\venv\Scripts\Activate.ps1"
    if (Test-Path $venvPath) {
        Write-Host "Activating virtual environment..."
        & $venvPath
    } else {
        Write-Host "Virtual environment not found at $venvPath" -ForegroundColor Red
    }
}

function Start-Ollama {
    Write-Host "Starting Ollama server..."
    Start-Process -NoNewWindow -FilePath "ollama" -ArgumentList "serve"
}

function Test-Ollama {
    try {
        $response = Invoke-RestMethod -Uri "http://localhost:11434/api/tags" -Method Get -TimeoutSec 2
        Write-Host "✅ Ollama is running. Models:" -ForegroundColor Green
        $response.models | ForEach-Object { Write-Host "- $($_.name)" }
    } catch {
        Write-Host "❌ Ollama is NOT responding." -ForegroundColor Red
    }
}

function Show-Last-Log {
    $logDir = "$PSScriptRoot\..\logs\security"
    $lastLog = Get-ChildItem $logDir -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($lastLog) {
        Write-Host "`nShowing last log file: $($lastLog.Name)`n"
        Get-Content $lastLog.FullName | Out-Host
    } else {
        Write-Host "No log files found." -ForegroundColor Yellow
    }
}

function Run-Full-System {
    Write-Host "Starting complete Gepetto AI system..."
    & "$PSScriptRoot\start.ps1"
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
        "6" { break }
        default { Write-Host "Invalid choice. Try again." -ForegroundColor Yellow }
    }
    Pause-And-Wait
    Clear-Host
}
