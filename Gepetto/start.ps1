<#
---
Header_Standard: "V1.2.2"
Title: "Gepetto AI Full System Startup"
DocType: "Code"
CodeType: "Script"
System: "Gepetto"
Subsystem: "Start"
Component: "Gepetto.Start.Main"
FilePath: "Gepetto/start.ps1"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: >
  Main orchestration script for full Gepetto AI system startup.
  Validates Ollama service, initializes RAG indexer, and performs health checks.
LastReviewed: "2025-10-31"

Author: "Mirko Kubin"
Created_Date: "2025-08-17"
Security_Level: "Internal"
Criticality: "High"
License: "Proprietary"
Version: "1.6.3"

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
    ref: "Gepetto.RAG.Indexer"

Relationships:
  - target: "Ollama.Server"
    type: "depends_on"
    description: "GET /api/tags on 127.0.0.1:11434; start service if down"
  - target: "Gepetto.RAG.Indexer"
    type: "uses"
    description: "Triggers local RAG rebuild (placeholder)"
  - target: "Gepetto/logs/"
    type: "uses"
    description: "Writes timestamped logs to logs/"

Usage_Context: >
  Full system initialization with Ollama validation and RAG indexing.
  Invoked manually or via start_system.ps1 option 5.

Test_Coverage: 0
Observed_By: []
DocID: "48542d74e451af0d146f1f6329c71145"
Correlation_ID: null
Visibility: "Visible"
---
#>

# Purpose: Orchestrates full Gepetto startup; validates Ollama, logs to logs/.
# Run: Manual or via start_system.ps1 (option 5); requires PowerShell 7.4+.

#Requires -Version 7.4

# start.ps1
# Gepetto AI FULL Startup Script
# ==============================

param(
    [switch]$DebugMode = $false
)

# Console encoding for proper emoji/umlaut display
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# Silent progress for cleaner output
$ProgressPreference = 'SilentlyContinue'

Clear-Host
Write-Host "=============================" -ForegroundColor Cyan
Write-Host "  Gepetto AI FULL Startup    " -ForegroundColor Cyan
Write-Host "=============================" -ForegroundColor Cyan
Write-Host ""

if ($DebugMode) {
    Write-Host "[!] FULL startup refuses to run in debug chaining." -ForegroundColor Yellow
    exit 2
}

# --- Config ---
$LogDir  = Join-Path $PSScriptRoot "logs"
$LogFile = Join-Path $LogDir ("full_start_{0}.log" -f (Get-Date -Format "yyyyMMdd_HHmmss"))

if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
}

# Helper function for consistent logging
function Write-Log($msg) {
    $msg | Out-File -FilePath $LogFile -Append -Encoding UTF8
}

Write-Log "=== Gepetto FULL Startup $(Get-Date) ==="

# --- Step 1: Check Ollama service ---
Write-Host "[1] Checking Ollama availability..." -ForegroundColor White
$ollamaUri = 'http://127.0.0.1:11434/api/tags'
$ollamaOk = $false

try {
    $tags = Invoke-RestMethod -Method GET -Uri $ollamaUri -TimeoutSec 5 -ErrorAction Stop
    $ollamaOk = $true
    $count = @($tags.models).Count
    Write-Host "[OK] Ollama reachable: $count models." -ForegroundColor Green
    Write-Log "Ollama OK: $count models"
}
catch {
    Write-Host "[X] Ollama not responding – attempting service start..." -ForegroundColor Red
    Write-Log ("Ollama not reachable: {0}" -f $_.Exception.Message)
    
    $svc = Get-Service -Name 'Ollama' -ErrorAction SilentlyContinue
    if ($null -ne $svc) {
        try {
            Start-Service -Name 'Ollama' -ErrorAction Stop
            Write-Host "[>] Ollama service started, verifying..." -ForegroundColor Yellow
            Start-Sleep -Seconds 5
            
            # Verify service actually came up
            $tags = Invoke-RestMethod -Method GET -Uri $ollamaUri -TimeoutSec 5 -ErrorAction Stop
            $ollamaOk = $true
            $count = @($tags.models).Count
            Write-Host "[OK] Ollama reachable after restart: $count models." -ForegroundColor Green
            Write-Log "Ollama started successfully: $count models"
        }
        catch {
            Write-Host "[!!] Ollama still unavailable after start attempt." -ForegroundColor Red
            Write-Log ("Ollama start failed: {0}" -f $_.Exception.Message)
        }
    }
    else {
        Write-Host "[!!] Ollama service not installed." -ForegroundColor Red
        Write-Log "Ollama service not found on system"
    }
}

# --- Step 2: Optional – Start local RAG indexer ---
Write-Host "[2] Starting local RAG indexer (placeholder)..." -ForegroundColor White
Write-Log "RAG indexer placeholder"

try {
    # Future: Actual RAG indexer call here
    # For now: placeholder
}
catch {
    Write-Host ("[!!] RAG indexer failed: {0}" -f $_.Exception.Message) -ForegroundColor Red
    Write-Log ("RAG indexer error: {0}" -f $_.Exception.Message)
}

# --- Step 3: Health check summary ---
Write-Host ""
Write-Host "=== FULL Startup Complete ===" -ForegroundColor Cyan
Write-Log "=== FULL Startup complete $(Get-Date) ==="

# --- Exit with appropriate code ---
$ExitCode = if ($ollamaOk) { 0 } else { 10 }
Write-Log "Exit code: $ExitCode"

exit $ExitCode
