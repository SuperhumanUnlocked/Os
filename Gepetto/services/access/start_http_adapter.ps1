# start_http_adapter.ps1
# Ensures correct working directory and consistent startup for HTTP Adapter

$ErrorActionPreference = "Stop"

# Change to service directory
Set-Location "D:\ai\Gepetto\services\access"

Write-Host "Starting Access Service HTTP Adapter..." -ForegroundColor Cyan
Write-Host "Working Directory: $(Get-Location)" -ForegroundColor Gray
Write-Host ""

# Check if config exists
if (-not (Test-Path "config\service.yaml")) {
    Write-Host "ERROR: config\service.yaml not found!" -ForegroundColor Red
    Write-Host "Current directory: $(Get-Location)" -ForegroundColor Yellow
    exit 1
}

# Display config info
$config = Get-Content "config\service.yaml" | ConvertFrom-Yaml
$host_addr = $config.http.host
$port = $config.http.port
$allowed_ips = $config.http.allowed_ips -join ", "

Write-Host "Configuration:" -ForegroundColor Green
Write-Host "  Host: $host_addr" -ForegroundColor Gray
Write-Host "  Port: $port" -ForegroundColor Gray
Write-Host "  Allowed IPs: $allowed_ips" -ForegroundColor Gray
Write-Host ""

# Start adapter
Write-Host "Starting HTTP adapter..." -ForegroundColor Cyan
python adapters\http_adapter.py
