# Gepetto Google Drive Prep Script
Write-Host "Gepetto Cleanup Analyse" -ForegroundColor Cyan
$aiPath = "D:\ai"
$excludeDirs = @("models", "venv", "cache")
foreach ($dir in $excludeDirs) {
    $fullPath = Join-Path $aiPath $dir
    if (Test-Path $fullPath) {
        $size = (Get-ChildItem -Path $fullPath -Recurse -Force -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum
        $sizeMB = [math]::Round($size / 1MB, 2)
        Write-Host "EXCLUDE: $dir - $sizeMB MB" -ForegroundColor Red
    }
}
