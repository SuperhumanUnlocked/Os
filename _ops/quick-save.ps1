# Ultra-Quick Session Save
# Usage: .\quick-save.ps1 -WorkingOn "task" -Next "next step"

param(
    [Parameter(Mandatory=$false)]
    [string]$WorkingOn = "Unknown task",
    
    [Parameter(Mandatory=$false)]
    [string]$Next = "Continue",
    
    [Parameter(Mandatory=$false)]
    [string]$Phase = "CORDIS Phase 3",
    
    [Parameter(Mandatory=$false)]
    [string]$Files = "[Edit manually if needed]"
)

$timestamp = Get-Date -Format "yyyy-MM-dd HH:mm"

# Get last commit info
$lastCommit = git log -1 --oneline 2>$null
if (-not $lastCommit) {
    $lastCommit = "No commits yet"
}

# Create status content
$status = @"
Gepetto Status | Session: $timestamp
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Phase: $Phase
Last Commit: $lastCommit
Working On: $WorkingOn
Next: $Next
Files: $Files
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"@

# Save to CURRENT_STATUS.txt
$status | Out-File -FilePath "_ops\CURRENT_STATUS.txt" -Encoding UTF8

# Optional: Save git state
git log -10 --oneline 2>$null > _ops/last_commits.txt

# Output success
Write-Host ""
Write-Host "✅ Quick save complete! (15 seconds)" -ForegroundColor Green
Write-Host ""
Write-Host "Saved to: _ops\CURRENT_STATUS.txt" -ForegroundColor Cyan
Write-Host ""
Write-Host "Current Status:" -ForegroundColor Yellow
Write-Host $status
Write-Host ""
Write-Host "💡 Tip: Copy above for new chat session" -ForegroundColor Gray
Write-Host ""

# Optional: Offer to commit
$commit = Read-Host "Commit status update? (y/N)"
if ($commit -eq "y" -or $commit -eq "Y") {
    git add _ops/CURRENT_STATUS.txt _ops/last_commits.txt 2>$null
    git commit -m "session: quick save - $WorkingOn" 2>$null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "✅ Committed!" -ForegroundColor Green
    } else {
        Write-Host "⚠️  No changes to commit or commit failed" -ForegroundColor Yellow
    }
}
