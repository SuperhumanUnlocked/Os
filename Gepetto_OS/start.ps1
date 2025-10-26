---
Title: "Gepetto AI Full System Startup"
DocType: "Code"
CodeType: "Script"
System: "Gepetto"
Subsystem: "Start"
Component: "Gepetto.Start.Main"
FilePath: "Gepetto_OS/start.ps1"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Author: "Mirko Kubin"
Created_Date: "2025-08-17"
Maturity: "4 - Mature"
Status: "Active"
Summary: >
  Main orchestration script for full Gepetto AI system startup.
  Validates Ollama service, initializes RAG indexer, and performs health checks.
LastReviewed: "2025-10-26"

# --- Optional: Security & Governance ---
Security_Level: "Internal"
Criticality: "High"
License: "Proprietary"

# --- Optional: Versioning & Lifecycle ---
Version: "1.5.0"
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
    ref: "Gepetto.RAG.Indexer"

Relates_To:
  - "start_system.ps1"
  - "gateway/security_gateway.py"

Relationships:
  - target: "Ollama.Server"
    type: "depends_on"
    description: "Validates and starts Ollama service if needed"
  - target: "Gepetto.RAG.Indexer"
    type: "uses"
    description: "Initializes local RAG indexing"

# --- Optional: Observability & Identity ---
Test_Coverage: 0
Observed_By: []
DocID: "48542d74e451af0d146f1f6329c71145"
Correlation_ID: null
Visibility: "Visible"
---

# start.ps1
# Gepetto AI FULL Startup Script
# ==============================

param(
    [switch]$DebugMode = $false
)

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
$LogDir   = "$PSScriptRoot\..\logs"
$LogFile  = Join-Path $LogDir ("full_start_" + (Get-Date -Format "yyyyMMdd_HHmmss") + ".log")

if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
}

"=== Gepetto FULL Startup $(Get-Date) ===" | Out-File -FilePath $LogFile -Encoding UTF8

# --- Step 1: Check Ollama service ---
Write-Host "[1] Checking Ollama availability..." -ForegroundColor White
try {
    $tags = Invoke-RestMethod -Method GET -TimeoutSec 5 http://127.0.0.1:11434/api/tags
    $count = $tags.models.Count
    Write-Host "[OK] Ollama reachable: $count models." -ForegroundColor Green
    "Ollama OK: $count models" | Out-File -FilePath $LogFile -Append
}
catch {
    Write-Host "[X] Ollama not responding – trying to start service..." -ForegroundColor Red
    "Ollama not reachable" | Out-File -FilePath $LogFile -Append

    try {
        Start-Service Ollama -ErrorAction Stop
        Start-Sleep -Seconds 5
        Write-Host "[>] Ollama service started." -ForegroundColor Yellow
        "Ollama service started" | Out-File -FilePath $LogFile -Append
    }
    catch {
        Write-Host "[!!] Could not start Ollama service." -ForegroundColor Red
        $_ | Out-File -FilePath $LogFile -Append
    }
}

# --- Step 2: Optional – Start local RAG indexer ---
Write-Host "[2] Starting local RAG indexer (placeholder)..." -ForegroundColor White
"RAG indexer placeholder" | Out-File -FilePath $LogFile -Append

# --- Step 3: Health check summary ---
Write-Host ""
Write-Host "=== FULL Startup Complete ===" -ForegroundColor Cyan
"=== FULL Startup complete $(Get-Date) ===" | Out-File -FilePath $LogFile -Append
