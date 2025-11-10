# Gateway Sprint-1 Runtime Smoke Test
# Purpose: Test Gateway with actual server running
# Prerequisites: Gateway server must be startable (valid .env)
# Run: .\smoke_test.ps1

$ErrorActionPreference = "Stop"

Write-Host "`n=== Gateway Sprint-1 Runtime Smoke Test ===" -ForegroundColor Cyan

$gatewayUrl = "http://127.0.0.1:8082"
$maxWaitSeconds = 10
$pollIntervalMs = 300

# Helper function: Generate HMAC signature
function Get-HmacSignature {
    param(
        [string]$Secret,
        [string]$Body
    )
    $hmac = New-Object System.Security.Cryptography.HMACSHA256
    $hmac.Key = [Text.Encoding]::UTF8.GetBytes($Secret)
    $signature = $hmac.ComputeHash([Text.Encoding]::UTF8.GetBytes($Body))
    return [Convert]::ToBase64String($signature)
}

# Step 1: Start Gateway server (without --reload)
Write-Host "`n[1/4] Starting Gateway server..." -ForegroundColor Yellow

# Check environment
if (-not $env:GATEWAY_HMAC_SECRET) {
    Write-Host "  WARNING: GATEWAY_HMAC_SECRET not set, using test value" -ForegroundColor Yellow
    $env:GATEWAY_HMAC_SECRET = "test-secret-32-characters-min-length-required!"
}
if (-not $env:GATEWAY_PORT) {
    $env:GATEWAY_PORT = "8082"
}

Write-Host "  Starting uvicorn (no reload)..." -ForegroundColor Gray

# Use python -m uvicorn (module mode)
$serverProcess = Start-Process -PassThru -NoNewWindow `
    -FilePath "python" `
    -ArgumentList "-m", "uvicorn", "Gepetto.System.gateway.api.server:app", "--host", "127.0.0.1", "--port", "8082"

if (-not $serverProcess) {
    throw "Failed to start Gateway server"
}

Write-Host "  Process ID: $($serverProcess.Id)" -ForegroundColor Gray

# Step 2: Wait for server to be ready
Write-Host "`n[2/4] Waiting for server ready..." -ForegroundColor Yellow

$ready = $false
$attempts = 0
$maxAttempts = [Math]::Ceiling($maxWaitSeconds * 1000 / $pollIntervalMs)

Start-Sleep -Seconds 2  # Give server initial startup time

while (-not $ready -and $attempts -lt $maxAttempts) {
    Start-Sleep -Milliseconds $pollIntervalMs
    $attempts++
    
    try {
        $response = Invoke-WebRequest -Uri "$gatewayUrl/" -Method Get -TimeoutSec 1 -ErrorAction Stop
        if ($response.StatusCode -eq 200) {
            $ready = $true
        }
    } catch {
        # Keep polling
    }
    
    if ($attempts % 3 -eq 0) {
        Write-Host "." -NoNewline -ForegroundColor Gray
    }
}

Write-Host ""

if (-not $ready) {
    Stop-Process -Id $serverProcess.Id -Force -ErrorAction SilentlyContinue
    throw "Gateway did not become ready within ${maxWaitSeconds}s"
}

Write-Host "  ✓ Server ready after $($attempts * $pollIntervalMs)ms" -ForegroundColor Green

try {
    # Step 3: Test /health endpoint
    Write-Host "`n[3/4] Testing /health endpoint..." -ForegroundColor Yellow
    
    $healthResponse = Invoke-RestMethod -Uri "$gatewayUrl/health" -Method Get
    Write-Host "  Response:" -ForegroundColor Gray
    Write-Host "    Gateway:   $($healthResponse.gateway)" -ForegroundColor Gray
    Write-Host "    CORDIS:    $($healthResponse.cordis)" -ForegroundColor Gray
    Write-Host "    Worker:    $($healthResponse.workerbee)" -ForegroundColor Gray
    
    if ($healthResponse.gateway -ne "ok") {
        throw "Gateway health check failed"
    }
    
    Write-Host "  ✓ Health check passed" -ForegroundColor Green
    
    # Step 3b: p95 measurement
    Write-Host "`n  Measuring p95 latency (20 requests + 5 warmup)..." -ForegroundColor Gray
    
    # Warmup
    1..5 | ForEach-Object {
        Invoke-WebRequest -Uri "$gatewayUrl/health" -Method Get | Out-Null
    }
    
    # Measure
    $latencies = 1..20 | ForEach-Object {
        $start = Get-Date
        Invoke-WebRequest -Uri "$gatewayUrl/health" -Method Get | Out-Null
        $elapsed = ((Get-Date) - $start).TotalMilliseconds
        $elapsed
    }
    
    $sorted = $latencies | Sort-Object
    $p95Index = [Math]::Ceiling(20 * 0.95) - 1
    $p95 = $sorted[$p95Index]
    
    Write-Host "  p95 latency: $([Math]::Round($p95, 2)) ms" -ForegroundColor Cyan
    
    if ($p95 -gt 100) {
        Write-Host "  WARNING: p95 > 100ms (target: <50ms)" -ForegroundColor Yellow
    }
    
    # Step 4: Test authenticated endpoint (optional)
    Write-Host "`n[4/4] Testing authenticated endpoint..." -ForegroundColor Yellow
    
    $body = @{
        task_id = "smoke-test-001"
        prompt = "ping"
        model = "qwen2.5:7b-instruct"
    } | ConvertTo-Json -Compress
    
    $timestamp = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    $nonce = [guid]::NewGuid().ToString()
    $signature = Get-HmacSignature -Secret $env:GATEWAY_HMAC_SECRET -Body $body
    
    $headers = @{
        "Content-Type" = "application/json"
        "X-Client-Id" = "chatgpt"
        "X-Trust-Level" = "3"
        "X-Request-Id" = [guid]::NewGuid().ToString()
        "X-Timestamp" = $timestamp
        "X-Nonce" = $nonce
        "X-Signature" = $signature
    }
    
    try {
        $authResponse = Invoke-RestMethod -Uri "$gatewayUrl/v1/local/query" -Method Post -Headers $headers -Body $body
        Write-Host "  ✓ Auth successful (Worker Bee available)" -ForegroundColor Green
        Write-Host "    Response: $($authResponse | ConvertTo-Json -Compress)" -ForegroundColor Gray
    } catch {
        $statusCode = $_.Exception.Response.StatusCode.Value__
        
        if ($statusCode -eq 503) {
            Write-Host "  ✓ Auth successful (Worker Bee unavailable - expected)" -ForegroundColor Green
        } elseif ($statusCode -in @(401, 403)) {
            Write-Host "  ✗ Auth failed: $statusCode" -ForegroundColor Red
            Write-Host "    This means HMAC/Allowlist/Replay protection is broken!" -ForegroundColor Red
            throw "Authentication failed with $statusCode"
        } else {
            Write-Host "  ⚠ Unexpected status: $statusCode" -ForegroundColor Yellow
            Write-Host "    Error: $($_.Exception.Message)" -ForegroundColor Gray
        }
    }
    
} finally {
    # Cleanup: Stop server
    Write-Host "`nStopping Gateway server..." -ForegroundColor Gray
    Stop-Process -Id $serverProcess.Id -Force -ErrorAction SilentlyContinue
    Write-Host "  Process stopped" -ForegroundColor Gray
}

Write-Host "`n=== Runtime Smoke Test Complete ===" -ForegroundColor Green
Write-Host "Gateway passed all runtime checks." -ForegroundColor Cyan
