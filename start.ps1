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
$LogDir   = "D:\ai\logs"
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
