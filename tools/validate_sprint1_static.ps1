# Sprint-1 Static Validation (No Server Required)
# Purpose: Deterministic checks for Gateway Sprint-1 deliverables
# Run: .\tools\validate_sprint1_static.ps1
# Exit: Non-zero on any failure

$ErrorActionPreference = "Stop"

Write-Host "`n=== Sprint-1 Static Validation ===" -ForegroundColor Cyan

# Step 0: Verify we're in repo root
if (-not (Test-Path "tools/build_structurizr_map.py")) {
    Write-Error "Must run from repo root (D:\ai)"
}

# Step 1: Ensure __init__.py files exist
Write-Host "`n[1/7] Ensuring __init__.py files..." -ForegroundColor Yellow

$gatewayBase = "Gepetto/System/gateway"
$subpackages = @("", "auth", "api", "adapters", "observability", "config")

foreach ($pkg in $subpackages) {
    $pkgPath = if ($pkg) { Join-Path $gatewayBase $pkg } else { $gatewayBase }
    
    # Create directory if needed
    if (-not (Test-Path $pkgPath)) {
        New-Item -ItemType Directory -Force -Path $pkgPath | Out-Null
        Write-Host "  Created: $pkgPath/" -ForegroundColor Gray
    }
    
    # Create __init__.py if missing
    $initFile = Join-Path $pkgPath "__init__.py"
    if (-not (Test-Path $initFile)) {
        New-Item -ItemType File -Force -Path $initFile | Out-Null
        Write-Host "  Created: $initFile" -ForegroundColor Gray
    }
}

Write-Host "  ✓ All __init__.py files present" -ForegroundColor Green

# Step 2: Ensure minimal trust_policy.json
Write-Host "`n[2/7] Ensuring trust_policy.json..." -ForegroundColor Yellow

$policyPath = "Gepetto/System/gateway/config/trust_policy.json"
if (-not (Test-Path $policyPath)) {
    $minimalPolicy = @'
{
  "external_clients": {
    "chatgpt": {},
    "gateway": {}
  }
}
'@
    $minimalPolicy | Out-File -Encoding UTF8 -FilePath $policyPath
    Write-Host "  Created: $policyPath" -ForegroundColor Gray
}

Write-Host "  ✓ trust_policy.json present" -ForegroundColor Green

# Step 3: Header validation
Write-Host "`n[3/7] Validating V1.4 headers..." -ForegroundColor Yellow

python tools/check_sprint1_headers.py
if ($LASTEXITCODE -ne 0) {
    Write-Error "Header validation failed (see JSON output above)"
}

Write-Host "  ✓ All headers valid" -ForegroundColor Green

# Step 4: Builder check
Write-Host "`n[4/7] Running builder..." -ForegroundColor Yellow

$builderOutput = python tools/build_structurizr_map.py
$report = $builderOutput | ConvertFrom-Json

# Check for duplicates
$dupes = $report.debug.duplicate_components
if ($dupes -and $dupes.PSObject.Properties.Count -gt 0) {
    Write-Host "Duplicate components detected:" -ForegroundColor Red
    $dupes | ConvertTo-Json | Write-Host
    throw "Builder found duplicate components"
}

Write-Host "  Builder report:" -ForegroundColor Gray
Write-Host "    Components: $($report.components_count)" -ForegroundColor Gray
Write-Host "    Files processed: $($report.files_processed)" -ForegroundColor Gray
Write-Host "    Skipped: $($report.skipped_count)" -ForegroundColor Gray
Write-Host "  ✓ Builder clean (0 duplicates)" -ForegroundColor Green

# Step 5: Setup PYTHONPATH for tests
Write-Host "`n[5/7] Setting PYTHONPATH..." -ForegroundColor Yellow

$env:PYTHONPATH = "$PWD;$env:PYTHONPATH"
Write-Host "  PYTHONPATH: $env:PYTHONPATH" -ForegroundColor Gray
Write-Host "  ✓ PYTHONPATH configured" -ForegroundColor Green

# Step 6: Run pytest
Write-Host "`n[6/7] Running pytest..." -ForegroundColor Yellow

# Run as module to enable relative imports
python -m pytest Gepetto/System/gateway/tests/test_auth.py -v --import-mode=importlib
if ($LASTEXITCODE -ne 0) {
    throw "Pytest failed"
}

Write-Host "  ✓ All tests passed" -ForegroundColor Green

# Step 7: ENV validation
Write-Host "`n[7/7] Validating ENV handling..." -ForegroundColor Yellow

# Negative test: Short secret should fail
$env:GATEWAY_HMAC_SECRET = "too-short"
$env:GATEWAY_PORT = "8082"

$negOutput = python -c "from Gepetto.System.gateway.api.server import app" 2>&1
$negString = $negOutput -join " "  # Convert to single string
if ($LASTEXITCODE -eq 0) {
    throw "Expected ValueError for short secret, but import succeeded"
}
if ($negString -notmatch "(32|GATEWAY_HMAC_SECRET)") {
    throw "Wrong error message (expected ENV validation error): $negOutput"
}

Write-Host "  ✓ ENV validation (negative): Short secret rejected" -ForegroundColor Green

# Positive test: Valid secret should succeed
$env:GATEWAY_HMAC_SECRET = "this-is-a-very-long-32-char-secret-minimum-length-OK!"
$env:GATEWAY_PORT = "8082"

$posOutput = python -c "from Gepetto.System.gateway.api.server import app" 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "Import failed with valid secret:" -ForegroundColor Red
    Write-Host $posOutput
    throw "ENV validation (positive) failed"
}

Write-Host "  ✓ ENV validation (positive): Valid secret accepted" -ForegroundColor Green

# All done
Write-Host "`n=== All Static Checks Passed ===" -ForegroundColor Green
Write-Host "Next: Run smoke_test.ps1 to test runtime behavior" -ForegroundColor Cyan
