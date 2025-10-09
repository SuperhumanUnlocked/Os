# Gepetto Auto-Commit Script
# Automatically commits changes with timestamp

Param(
    [string]$RepoPath = "D:\ai",
    [string]$Msg = "auto: snapshot $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
)

Write-Host "==================================" -ForegroundColor Cyan
Write-Host "Gepetto Auto-Commit" -ForegroundColor Cyan
Write-Host "==================================" -ForegroundColor Cyan
Write-Host ""

# Change to repo directory
Set-Location $RepoPath

# Check if there are changes
$status = git status --porcelain

if ($status) {
    Write-Host "Changes detected:" -ForegroundColor Yellow
    git status --short
    Write-Host ""
    
    # Stage all changes
    git add -A
    
    # Commit
    git commit -m $Msg
    
    Write-Host ""
    Write-Host "Committed: $Msg" -ForegroundColor Green
    
    # Show latest commit
    git log -1 --oneline
} else {
    Write-Host "No changes to commit" -ForegroundColor Gray
}

Write-Host ""
Write-Host "==================================" -ForegroundColor Cyan
