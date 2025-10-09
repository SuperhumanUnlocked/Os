# gepetto_file_scanner.ps1
# Scans Project Gepetto directory and lists all relevant files

Clear-Host
Write-Host "=====================================" -ForegroundColor Cyan
Write-Host "  Gepetto Project File Scanner      " -ForegroundColor Cyan
Write-Host "=====================================" -ForegroundColor Cyan
Write-Host ""

# Set project root (adjust if needed)
$ProjectRoot = "D:\ai"

# Check if directory exists
if (-not (Test-Path $ProjectRoot)) {
    Write-Host "[ERROR] Directory not found: $ProjectRoot" -ForegroundColor Red
    exit 1
}

Write-Host "[SCANNING] $ProjectRoot`n" -ForegroundColor Green

# File categories
$Categories = @{
    "Config Files" = @("*.json", "*.yaml", "*.yml", "*.toml", "*.ini", "*.cfg")
    "Python Scripts" = @("*.py")
    "PowerShell Scripts" = @("*.ps1")
    "Batch Scripts" = @("*.bat", "*.cmd")
    "Documentation" = @("*.md", "*.txt", "README*")
    "Requirements" = @("requirements*.txt", "Pipfile", "pyproject.toml")
    "Environment" = @(".env*", "*.env")
}

# Exclusions
$ExcludeDirs = @("venv", "__pycache__", ".git", "node_modules", ".vscode", "logs")
$ExcludeFiles = @("*.pyc", "*.pyo", "*.log", "*.tmp")

# Collect all files
$AllFiles = @{}

foreach ($Category in $Categories.Keys) {
    $Files = @()
    foreach ($Pattern in $Categories[$Category]) {
        $Found = Get-ChildItem -Path $ProjectRoot -Filter $Pattern -Recurse -File -ErrorAction SilentlyContinue | 
            Where-Object { 
                $exclude = $false
                foreach ($dir in $ExcludeDirs) {
                    if ($_.FullName -like "*\$dir\*") {
                        $exclude = $true
                        break
                    }
                }
                -not $exclude
            }
        $Files += $Found
    }
    if ($Files.Count -gt 0) {
        $AllFiles[$Category] = $Files | Sort-Object FullName -Unique
    }
}

# Display results
$TotalFiles = 0
foreach ($Category in $AllFiles.Keys | Sort-Object) {
    Write-Host "========================================" -ForegroundColor Yellow
    Write-Host "[CATEGORY] $Category" -ForegroundColor Cyan
    Write-Host "========================================" -ForegroundColor Yellow
    
    $Count = 1
    foreach ($File in $AllFiles[$Category]) {
        $RelativePath = $File.FullName.Replace($ProjectRoot, "").TrimStart("\")
        $Size = if ($File.Length -lt 1KB) { 
            "$($File.Length) B" 
        } elseif ($File.Length -lt 1MB) { 
            "{0:N1} KB" -f ($File.Length / 1KB) 
        } else { 
            "{0:N2} MB" -f ($File.Length / 1MB) 
        }
        
        Write-Host "  $Count. " -NoNewline -ForegroundColor Gray
        Write-Host "$RelativePath" -NoNewline -ForegroundColor White
        Write-Host " ($Size)" -ForegroundColor DarkGray
        $Count++
        $TotalFiles++
    }
    Write-Host ""
}

# Summary
Write-Host "========================================" -ForegroundColor Green
Write-Host "[SUMMARY]" -ForegroundColor Green
Write-Host "========================================" -ForegroundColor Green
Write-Host "Total Files Found: $TotalFiles" -ForegroundColor White
Write-Host "Project Root: $ProjectRoot" -ForegroundColor White
Write-Host ""

# Export to file
$ExportPath = Join-Path $ProjectRoot "gepetto_file_list.txt"
$ExportContent = "Gepetto Project File Scan`n"
$ExportContent += "Generated: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')`n"
$ExportContent += "Project Root: $ProjectRoot`n"
$ExportContent += "Total Files: $TotalFiles`n`n"

foreach ($Category in $AllFiles.Keys | Sort-Object) {
    $ExportContent += "========================================`n"
    $ExportContent += "$Category`n"
    $ExportContent += "========================================`n"
    foreach ($File in $AllFiles[$Category]) {
        $RelativePath = $File.FullName.Replace($ProjectRoot, "").TrimStart("\")
        $ExportContent += "  $RelativePath`n"
    }
    $ExportContent += "`n"
}

$ExportContent | Out-File -FilePath $ExportPath -Encoding UTF8
Write-Host "[EXPORTED] File list saved to: $ExportPath" -ForegroundColor Green
Write-Host ""

# Recommendations
Write-Host "========================================" -ForegroundColor Magenta
Write-Host "[RECOMMENDATIONS]" -ForegroundColor Magenta
Write-Host "========================================" -ForegroundColor Magenta
Write-Host ""
Write-Host "Priority 1 (Core System):" -ForegroundColor Yellow
Write-Host "  - All *.py files (Python modules)" -ForegroundColor White
Write-Host "  - All *.json files (Config & policies)" -ForegroundColor White
Write-Host "  - requirements.txt (Dependencies)" -ForegroundColor White
Write-Host ""
Write-Host "Priority 2 (Documentation):" -ForegroundColor Yellow
Write-Host "  - README.md or similar docs" -ForegroundColor White
Write-Host "  - Any .txt files with notes" -ForegroundColor White
Write-Host ""
Write-Host "Priority 3 (Optional):" -ForegroundColor Yellow
Write-Host "  - .env files (check for secrets first!)" -ForegroundColor White
Write-Host ""
Write-Host "[NOTE] Already filtered: logs, venv, __pycache__" -ForegroundColor DarkYellow
Write-Host ""
Write-Host "[NEXT STEP] Copy the output above and share with Claude!" -ForegroundColor Cyan