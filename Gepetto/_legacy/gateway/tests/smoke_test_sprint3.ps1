# WP-4 Sprint-3 Smoke Test
# Test Gateway with Audit trail

Write-Host "`n=== WP-4 Sprint-3 Smoke Test ===" -ForegroundColor Cyan
Write-Host "Testing Gateway + Audit trail`n" -ForegroundColor Cyan

$ErrorActionPreference = "Continue"

# Test 1: Gateway /health
Write-Host "[1/4] Testing /health endpoint..." -ForegroundColor Yellow
try {
    $health = Invoke-RestMethod -Method GET -Uri "http://127.0.0.1:8082/health"
    Write-Host "  ✓ Gateway: $($health.gateway)" -ForegroundColor Green
    Write-Host "  ✓ CORDIS: $($health.cordis)" -ForegroundColor Green
    Write-Host "  ✓ WorkerBee: $($health.workerbee)" -ForegroundColor Green
} catch {
    Write-Host "  ✗ Health check failed: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "  → Make sure Gateway is running on port 8082" -ForegroundColor Yellow
    exit 1
}

# Test 2: Stats endpoint (Prometheus format)
Write-Host "`n[2/4] Testing /stats (Prometheus)..." -ForegroundColor Yellow
try {
    $stats = Invoke-RestMethod -Method GET -Uri "http://127.0.0.1:8082/stats"
    if ($stats -like "*gateway_requests_total*") {
        Write-Host "  ✓ Prometheus metrics available" -ForegroundColor Green
    } else {
        Write-Host "  ⚠ Metrics present but gateway_requests_total missing" -ForegroundColor Yellow
    }
} catch {
    Write-Host "  ✗ Stats check failed: $($_.Exception.Message)" -ForegroundColor Red
}

# Test 3: Stats endpoint (JSON format)
Write-Host "`n[3/4] Testing /stats?format=json..." -ForegroundColor Yellow
try {
    $statsJson = Invoke-RestMethod -Method GET -Uri "http://127.0.0.1:8082/stats?format=json"
    Write-Host "  ✓ JSON stats available" -ForegroundColor Green
    Write-Host "  → audit_writes_total: $($statsJson.audit_writes_total)" -ForegroundColor Cyan
    Write-Host "  → audit_queue_depth: $($statsJson.audit_queue_depth)" -ForegroundColor Cyan
} catch {
    Write-Host "  ✗ JSON stats check failed: $($_.Exception.Message)" -ForegroundColor Red
}

# Test 4: Invalid JSON request (should trigger audit)
Write-Host "`n[4/4] Testing invalid JSON (audit trail)..." -ForegroundColor Yellow
$headers = @{
    "X-Client-Id" = "test"
    "X-Api-Key" = "k"
    "X-Timestamp" = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    "X-Nonce" = [guid]::NewGuid().ToString()
    "X-Signature" = "sig"
    "X-Trust-Level" = "2"
}

try {
    Invoke-RestMethod -Method POST -Uri "http://127.0.0.1:8082/v1/local/query" -Headers $headers -Body "}{"
    Write-Host "  ⚠ Expected 400 error but got success" -ForegroundColor Yellow
} catch {
    $statusCode = $_.Exception.Response.StatusCode.value__
    if ($statusCode -eq 400) {
        Write-Host "  ✓ Got expected 400 error (audit should be recorded)" -ForegroundColor Green
    } elseif ($statusCode -eq 401) {
        Write-Host "  ⚠ Got 401 (auth failed) - expected but means no trust_policy.json?" -ForegroundColor Yellow
    } else {
        Write-Host "  ⚠ Got unexpected status: $statusCode" -ForegroundColor Yellow
    }
}

# Check if CORDIS trust_log has entries
Write-Host "`n[Bonus] Checking CORDIS trust_log..." -ForegroundColor Yellow
try {
    $db = "D:\ai\Gepetto\CORDIS\data\cordis.db"
    if (Test-Path $db) {
        $count = & sqlite3 $db "SELECT COUNT(*) FROM trust_log"
        Write-Host "  ✓ trust_log entries: $count" -ForegroundColor Green
        
        if ($count -gt 0) {
            Write-Host "`n  Recent audit entries:" -ForegroundColor Cyan
            & sqlite3 $db "SELECT created_at, client_id, status, error_code FROM trust_log ORDER BY created_at DESC LIMIT 5" | ForEach-Object {
                Write-Host "    $_" -ForegroundColor Gray
            }
        }
    } else {
        Write-Host "  ⚠ CORDIS DB not found at $db" -ForegroundColor Yellow
    }
} catch {
    Write-Host "  ⚠ Could not check trust_log: $($_.Exception.Message)" -ForegroundColor Yellow
}

Write-Host "`n=== Smoke Test Complete ===" -ForegroundColor Green
Write-Host "If all checks passed, Sprint-3 is ready for merge!" -ForegroundColor Green
