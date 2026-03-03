<#
---
Header_Standard: "V1.4"
Title: "Gepetto Workbench Setup"
DocType: "Code"
CodeType: "Script"
System: "Gepetto"
Component: "Gepetto.Setup"
FilePath: "Gepetto/setup.ps1"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Created_Date: "2026-03-03"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Bootstrap script for Gepetto Workbench. Run once per machine or after
  repo clone. Creates venv, installs dependencies, copies config template,
  creates runtime directories, validates prerequisites.
Version: "1.0.0"
DocID: "setup-ps1-2026-0303-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "file:Gepetto/config/runtime.json"
  - "file:Gepetto/requirements.txt"
Phase: "2.10.5"
Contract: "Portability Contract rules 5, 6, 7"
---

Purpose: One-time bootstrap for Gepetto Workbench (venv, deps, config, dirs).
Run: .\setup.ps1 from BundleRoot (Gepetto\).
Requires: Python >= 3.12, PowerShell 7.4+.
#>

#Requires -Version 7.4

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# ============================================================================
# BundleRoot Resolution
# ============================================================================

$BundleRoot = $PSScriptRoot
$MarkerFile = Join-Path (Join-Path $BundleRoot "config") "runtime.json"

if (-not (Test-Path $MarkerFile)) {
    Write-Host "[FATAL] Marker file not found: $MarkerFile" -ForegroundColor Red
    Write-Host "        setup.ps1 must be located in BundleRoot (Gepetto\)." -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  Gepetto Workbench Setup" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "  BundleRoot: $BundleRoot" -ForegroundColor Gray
Write-Host ""

# ============================================================================
# Setup Log
# ============================================================================

$LogDir = Join-Path (Join-Path $BundleRoot "var") "log"
if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
}
$LogFile = Join-Path $LogDir "setup.log"

function Write-Log($msg) {
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    "$ts  $msg" | Out-File -FilePath $LogFile -Append -Encoding UTF8
}

Write-Log "=== Gepetto Setup started ==="
Write-Log "BundleRoot: $BundleRoot"
Write-Log "PowerShell: $($PSVersionTable.PSVersion)"

# Track overall success
$SetupOk = $true

# ============================================================================
# Step 1: Python Version Check
# ============================================================================

Write-Host "[1/6] Checking Python..." -ForegroundColor White

$PythonCmd = $null
foreach ($cmd in @("python3", "python")) {
    try {
        $ver = & $cmd -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
        if ($LASTEXITCODE -eq 0 -and $ver) {
            $parts = $ver.Split(".")
            $major = [int]$parts[0]
            $minor = [int]$parts[1]
            if ($major -ge 3 -and $minor -ge 12) {
                $PythonCmd = $cmd
                break
            }
        }
    } catch {
        # Try next command
    }
}

if (-not $PythonCmd) {
    Write-Host "  [FATAL] Python >= 3.12 not found." -ForegroundColor Red
    Write-Log "FATAL: Python >= 3.12 not found"
    exit 1
}

$PythonVersion = & $PythonCmd -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')"
Write-Host "  [OK] $PythonCmd $PythonVersion" -ForegroundColor Green
Write-Log "Python: $PythonCmd $PythonVersion"

# ============================================================================
# Step 2: Create / Verify venv
# ============================================================================

Write-Host "[2/6] Virtual environment..." -ForegroundColor White

$VenvDir = Join-Path $BundleRoot "venv"
$VenvPython = Join-Path (Join-Path $VenvDir "Scripts") "python.exe"

if (Test-Path $VenvPython) {
    Write-Host "  [OK] venv exists: $VenvDir" -ForegroundColor Green
    Write-Log "venv exists: $VenvDir"
} else {
    Write-Host "  [..] Creating venv..." -ForegroundColor Yellow
    Write-Log "Creating venv..."
    & $PythonCmd -m venv $VenvDir
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $VenvPython)) {
        Write-Host "  [FATAL] Failed to create venv." -ForegroundColor Red
        Write-Log "FATAL: venv creation failed"
        exit 1
    }
    Write-Host "  [OK] venv created." -ForegroundColor Green
    Write-Log "venv created: $VenvDir"
}

# ============================================================================
# Step 3: Install Dependencies
# ============================================================================

Write-Host "[3/6] Installing dependencies..." -ForegroundColor White

$RequirementsFile = Join-Path $BundleRoot "requirements.txt"

if (-not (Test-Path $RequirementsFile)) {
    Write-Host "  [FATAL] requirements.txt not found: $RequirementsFile" -ForegroundColor Red
    Write-Log "FATAL: requirements.txt not found"
    exit 1
}

Write-Log "Installing from: $RequirementsFile"
& $VenvPython -m pip install --disable-pip-version-check --no-warn-script-location -q -r $RequirementsFile 2>&1 | Out-Null

if ($LASTEXITCODE -ne 0) {
    Write-Host "  [FAIL] pip install failed. Run manually for details:" -ForegroundColor Red
    Write-Host "         $VenvPython -m pip install -r $RequirementsFile" -ForegroundColor Yellow
    Write-Log "FAIL: pip install failed (exit code $LASTEXITCODE)"
    $SetupOk = $false
} else {
    Write-Host "  [OK] Dependencies installed." -ForegroundColor Green
    Write-Log "Dependencies installed successfully"
}

# ============================================================================
# Step 4: Config Template
# ============================================================================

Write-Host "[4/6] Config files..." -ForegroundColor White

$LocalConfig = Join-Path (Join-Path $BundleRoot "config") "runtime.local.json"
$TemplateConfig = Join-Path (Join-Path $BundleRoot "config") "runtime.local.template.json"

if (Test-Path $LocalConfig) {
    Write-Host "  [OK] runtime.local.json exists (not overwritten)." -ForegroundColor Green
    Write-Log "runtime.local.json exists, skipped"
} elseif (Test-Path $TemplateConfig) {
    Copy-Item $TemplateConfig $LocalConfig
    Write-Host "  [OK] runtime.local.json created from template." -ForegroundColor Green
    Write-Host "       Edit to configure Spark address, ports, etc." -ForegroundColor Gray
    Write-Log "runtime.local.json created from template"
} else {
    Write-Host "  [WARN] Template not found: $TemplateConfig" -ForegroundColor Yellow
    Write-Log "WARN: runtime.local.template.json not found"
}

# ============================================================================
# Step 5: Runtime Directories
# ============================================================================

Write-Host "[5/6] Runtime directories..." -ForegroundColor White

$DirsToCreate = @(
    (Join-Path (Join-Path $BundleRoot "var") "log"),
    (Join-Path (Join-Path $BundleRoot "var") "data")
)

foreach ($dir in $DirsToCreate) {
    if (-not (Test-Path $dir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
        Write-Log "Created: $dir"
    }
}
Write-Host "  [OK] var/log/, var/data/ exist." -ForegroundColor Green

# ============================================================================
# Step 6: Validate Prerequisites
# ============================================================================

Write-Host "[6/6] Validating prerequisites..." -ForegroundColor White

# Caddy binary
$CaddyBin = Join-Path (Join-Path (Join-Path $BundleRoot "tools") "caddy") "caddy.exe"
if (Test-Path $CaddyBin) {
    Write-Host "  [OK] Caddy binary found." -ForegroundColor Green
    Write-Log "Caddy binary: $CaddyBin"
} else {
    Write-Host "  [WARN] Caddy not found: $CaddyBin" -ForegroundColor Yellow
    Write-Host "         Download from https://caddyserver.com/download" -ForegroundColor Gray
    Write-Log "WARN: Caddy binary not found at $CaddyBin"
    $SetupOk = $false
}

# Caddyfile
$Caddyfile = Join-Path (Join-Path (Join-Path $BundleRoot "tools") "caddy") "Caddyfile"
if (Test-Path $Caddyfile) {
    Write-Host "  [OK] Caddyfile found." -ForegroundColor Green
    Write-Log "Caddyfile: $Caddyfile"
} else {
    Write-Host "  [WARN] Caddyfile not found: $Caddyfile" -ForegroundColor Yellow
    Write-Log "WARN: Caddyfile not found"
    $SetupOk = $false
}

# Port availability check (informational, not blocking)
$PortsToCheck = @(8100, 8000, 8080)
foreach ($port in $PortsToCheck) {
    $listener = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($listener) {
        $pid = $listener[0].OwningProcess
        $proc = Get-Process -Id $pid -ErrorAction SilentlyContinue
        $procName = if ($proc) { $proc.ProcessName } else { "unknown" }
        Write-Host "  [INFO] Port $port in use by $procName (PID $pid)" -ForegroundColor Yellow
        Write-Log "INFO: Port $port in use by $procName (PID $pid)"
    }
}

# ============================================================================
# Summary
# ============================================================================

Write-Host ""
Write-Log "=== Setup completed ==="

if ($SetupOk) {
    Write-Host "========================================" -ForegroundColor Green
    Write-Host "  Setup complete!" -ForegroundColor Green
    Write-Host "========================================" -ForegroundColor Green
    Write-Host ""
    Write-Host "  Next steps:" -ForegroundColor Gray
    Write-Host "  1. Edit config\runtime.local.json (Spark address, etc.)" -ForegroundColor Gray
    Write-Host "  2. Run .\Start_Gepetto_Workbench.ps1" -ForegroundColor Gray
    Write-Host ""
    Write-Log "Result: SUCCESS"
    exit 0
} else {
    Write-Host "========================================" -ForegroundColor Yellow
    Write-Host "  Setup completed with warnings." -ForegroundColor Yellow
    Write-Host "========================================" -ForegroundColor Yellow
    Write-Host "  Check messages above and $LogFile" -ForegroundColor Gray
    Write-Host ""
    Write-Log "Result: COMPLETED WITH WARNINGS"
    exit 0
}
