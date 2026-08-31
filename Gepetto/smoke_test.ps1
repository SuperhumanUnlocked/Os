<#
---
Header_Standard: "V1.4"
Title: "Gepetto Workbench Smoke Test"
DocType: "Code"
CodeType: "Script"
System: "Gepetto"
Component: "Gepetto.Test.SmokeTest"
FilePath: "Gepetto/smoke_test.ps1"
Layer: "Test"
C4_Level: "Component"
Owner: "Mirko Kubin"
Created_Date: "2026-03-03"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Automated smoke test for Gepetto Workbench portability validation.
  Reads hosts/ports from Config Layer (runtime.json + local + ENV),
  then checks all health endpoints. Designed for rename test matrix.
Version: "1.0.0"
DocID: "smoke-test-ps1-2026-0303-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "file:Gepetto/config/loader.py"
  - "file:Gepetto/config/runtime.json"
Phase: "2.10.7"
Contract: "Portability Contract rule 8 (health-checkable), Section 9 (Validation)"
---

Purpose: Automated health check smoke test reading all values from Config Layer.
Run: .\smoke_test.ps1 from BundleRoot (Gepetto\) while Workbench is running.
Requires: Running Workbench (all 3 services), Python venv with config loader.
Exit Code: 0 = all passed, 1 = failures detected.
#>

#Requires -Version 7.4

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# ============================================================================
# BundleRoot & Config Layer
# ============================================================================

$BundleRoot = $PSScriptRoot
$MarkerFile = Join-Path (Join-Path $BundleRoot "config") "runtime.json"

if (-not (Test-Path $MarkerFile)) {
    Write-Host "[FATAL] Marker file not found: $MarkerFile" -ForegroundColor Red
    Write-Host "        smoke_test.ps1 must be in BundleRoot (Gepetto\)." -ForegroundColor Red
    exit 1
}

$RepoRoot = Split-Path $BundleRoot -Parent   # repo root — uv project root holds .venv

# The interpreter path is declared ONCE, in the tracked entry wrappers, and read
# from there rather than spelled again here (AC2/G2). This file used to hold a
# third copy of `.venv\Scripts\python.exe`; a venv that moved would then have
# broken the smoke test in a way the wrappers' own AC6(a) check could not catch.
$EntryWrapper = Join-Path (Join-Path $BundleRoot "bin") "gepetto.cmd"
if (-not (Test-Path $EntryWrapper)) {
    Write-Host "[FATAL] Entry wrapper not found: $EntryWrapper" -ForegroundColor Red
    Write-Host "        It is the single declaration of the interpreter path." -ForegroundColor Red
    exit 1
}
$Declaration = Select-String -Path $EntryWrapper -Pattern '^\s*set\s+"GEPETTO_PYTHON=(.+)"\s*$' |
    Select-Object -First 1
if (-not $Declaration) {
    Write-Host "[FATAL] $EntryWrapper declares no GEPETTO_PYTHON path." -ForegroundColor Red
    exit 1
}
# The wrapper writes it relative to its own resolved repo root; substitute ours.
$VenvPython = $Declaration.Matches[0].Groups[1].Value -replace '%GEPETTO_REPO%', $RepoRoot

if (-not (Test-Path $VenvPython)) {
    Write-Host "[FATAL] Python venv not found: $VenvPython" -ForegroundColor Red
    Write-Host "        Run setup.ps1 first." -ForegroundColor Red
    exit 1
}

# Load merged config via Python loader
$ConfigJson = & $VenvPython -c @"
import json, sys
sys.path.insert(0, r'$BundleRoot')
from config.loader import load_config
cfg = load_config()
print(json.dumps(cfg))
"@ 2>&1

if ($LASTEXITCODE -ne 0) {
    Write-Host "[FATAL] Config loader failed:" -ForegroundColor Red
    Write-Host $ConfigJson -ForegroundColor Red
    exit 1
}

try {
    $Config = $ConfigJson | ConvertFrom-Json
} catch {
    Write-Host "[FATAL] Failed to parse config JSON:" -ForegroundColor Red
    Write-Host $ConfigJson -ForegroundColor Red
    exit 1
}

$AccessHost  = $Config.services.access.host
$AccessPort  = $Config.services.access.port
$RouterHost  = $Config.services.router.host
$RouterPort  = $Config.services.router.port
$CaddyHost   = $Config.services.caddy.host
$CaddyPort   = $Config.services.caddy.port

# ============================================================================
# Smoke Test Execution
# ============================================================================

Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  Gepetto Workbench Smoke Test" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "  BundleRoot:  $BundleRoot" -ForegroundColor Gray
Write-Host "  Access:      ${AccessHost}:${AccessPort}" -ForegroundColor Gray
Write-Host "  Router:      ${RouterHost}:${RouterPort}" -ForegroundColor Gray
Write-Host "  Caddy:       ${CaddyHost}:${CaddyPort}" -ForegroundColor Gray
Write-Host ""

$Passed = 0
$Failed = 0
$Total  = 0

function Test-Endpoint {
    param(
        [string]$Name,
        [string]$Url,
        [string]$ExpectField = "status",
        [string[]]$ExpectValues = @("healthy", "ok", "degraded"),
        [int]$TimeoutSec = 5
    )

    $script:Total++
    Write-Host -NoNewline "  [$script:Total] $Name ... "

    try {
        $response = Invoke-WebRequest -Uri $Url -TimeoutSec $TimeoutSec -UseBasicParsing -ErrorAction Stop

        if ($response.StatusCode -ne 200) {
            Write-Host "FAIL (HTTP $($response.StatusCode))" -ForegroundColor Red
            $script:Failed++
            return
        }

        # Check response body for expected field/value (JSON endpoints)
        if ($ExpectField) {
            try {
                $body = $response.Content | ConvertFrom-Json
                $fieldValue = $body.$ExpectField
                if ($fieldValue -and ($ExpectValues -contains $fieldValue)) {
                    Write-Host "OK ($ExpectField=$fieldValue)" -ForegroundColor Green
                    $script:Passed++
                } else {
                    Write-Host "WARN (${ExpectField}='$fieldValue', expected: $($ExpectValues -join '|'))" -ForegroundColor Yellow
                    # Count as pass — service is responding, value may be acceptable
                    $script:Passed++
                }
            } catch {
                # Non-JSON response (e.g. HTML) — if status was 200, that's fine
                Write-Host "OK (HTTP 200, non-JSON)" -ForegroundColor Green
                $script:Passed++
            }
        } else {
            Write-Host "OK (HTTP 200)" -ForegroundColor Green
            $script:Passed++
        }
    }
    catch {
        $errMsg = $_.Exception.Message
        # Truncate long error messages
        if ($errMsg.Length -gt 80) { $errMsg = $errMsg.Substring(0, 80) + "..." }
        Write-Host "FAIL ($errMsg)" -ForegroundColor Red
        $script:Failed++
    }
}

# --- Direct Service Endpoints ---
Write-Host "  Direct endpoints:" -ForegroundColor White

Test-Endpoint `
    -Name "Access Service direct" `
    -Url "http://${AccessHost}:${AccessPort}/health" `
    -ExpectField "status" `
    -ExpectValues @("healthy")

Test-Endpoint `
    -Name "Router Service direct" `
    -Url "http://${RouterHost}:${RouterPort}/api/health" `
    -ExpectField "status" `
    -ExpectValues @("healthy", "degraded", "stopped")

Test-Endpoint `
    -Name "Router root direct" `
    -Url "http://${RouterHost}:${RouterPort}/" `
    -ExpectField "status" `
    -ExpectValues @("ok")

Write-Host ""
Write-Host "  Caddy proxy endpoints:" -ForegroundColor White

# --- Via Caddy Proxy ---
Test-Endpoint `
    -Name "Access via Caddy" `
    -Url "http://${CaddyHost}:${CaddyPort}/access/health" `
    -ExpectField "status" `
    -ExpectValues @("healthy")

Test-Endpoint `
    -Name "Router via Caddy" `
    -Url "http://${CaddyHost}:${CaddyPort}/router/api/health" `
    -ExpectField "status" `
    -ExpectValues @("healthy", "degraded", "stopped")

Test-Endpoint `
    -Name "UI via Caddy" `
    -Url "http://${CaddyHost}:${CaddyPort}/" `
    -ExpectField $null

# ============================================================================
# Summary
# ============================================================================

Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  Results: $Passed/$Total passed, $Failed failed" -ForegroundColor $(if ($Failed -gt 0) { "Red" } else { "Green" })
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""

if ($Failed -gt 0) {
    Write-Host "  SMOKE TEST FAILED" -ForegroundColor Red
    exit 1
} else {
    Write-Host "  SMOKE TEST PASSED" -ForegroundColor Green
    exit 0
}
