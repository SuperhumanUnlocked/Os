# WP-4 Sprint-3: Run Tests
# Tests for Audit modules and Gateway endpoints

Write-Host "`n=== WP-4 Sprint-3 Test Suite ===" -ForegroundColor Cyan
Write-Host "Running tests for Audit + Stats + Gateway edges`n" -ForegroundColor Cyan

$ErrorActionPreference = "Stop"

# Change to project root
Set-Location "D:\ai"

# Set test environment variables BEFORE activating venv
$env:GATEWAY_HMAC_SECRET = "test_secret_1234567890abcdefghijklmnopqrstuvwxyz"
$env:GATEWAY_PORT = "8082"
$env:GATEWAY_WORKERBEE_URL = "http://127.0.0.1:8083"
$env:GATEWAY_CORDIS_URL = "http://127.0.0.1:8081"
$env:GATEWAY_TRUST_POLICY_PATH = "Gepetto/System/gateway/config/trust_policy.json"

# Activate venv
Write-Host "[1/5] Activating venv..." -ForegroundColor Yellow
& "D:\ai\Gepetto\venv\Scripts\Activate.ps1"

# Run tests
Write-Host "`n[2/5] Running Audit Sink tests..." -ForegroundColor Yellow
python -m pytest Gepetto/System/gateway/tests/test_audit_sink.py -v --tb=short

Write-Host "`n[3/5] Running Audit Writer tests..." -ForegroundColor Yellow
python -m pytest Gepetto/System/gateway/tests/test_audit_writer.py -v --tb=short

Write-Host "`n[4/5] Running Stats Endpoint tests..." -ForegroundColor Yellow
python -m pytest Gepetto/System/gateway/tests/test_stats_endpoint.py -v --tb=short

Write-Host "`n[5/5] Running Local Query Edge tests..." -ForegroundColor Yellow
python -m pytest Gepetto/System/gateway/tests/test_local_query_edges.py -v --tb=short

Write-Host "`n=== Test Suite Complete ===" -ForegroundColor Green
