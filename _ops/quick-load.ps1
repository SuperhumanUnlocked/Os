# Quick Session Load
# Usage: .\quick-load.ps1

Write-Host ""
Write-Host "═══════════════════════════════════════════════════════════" -ForegroundColor Cyan
Write-Host "  📋 GEPETTO SESSION HANDOVER - QUICK LOAD" -ForegroundColor Yellow
Write-Host "═══════════════════════════════════════════════════════════" -ForegroundColor Cyan
Write-Host ""

# Check if CURRENT_STATUS.txt exists
if (-not (Test-Path "_ops\CURRENT_STATUS.txt")) {
    Write-Host "❌ No CURRENT_STATUS.txt found!" -ForegroundColor Red
    Write-Host ""
    Write-Host "Run .\quick-save.ps1 first to create initial status" -ForegroundColor Yellow
    Write-Host ""
    exit 1
}

# Load and display current status
$status = Get-Content "_ops\CURRENT_STATUS.txt" -Raw
Write-Host $status

Write-Host ""
Write-Host "═══════════════════════════════════════════════════════════" -ForegroundColor Cyan
Write-Host "  📝 Copy above content to new chat" -ForegroundColor Yellow
Write-Host "═══════════════════════════════════════════════════════════" -ForegroundColor Cyan
Write-Host ""

# Optional: Show git status
$showGit = Read-Host "Show git status? (y/N)"
if ($showGit -eq "y" -or $showGit -eq "Y") {
    Write-Host ""
    Write-Host "Git Status:" -ForegroundColor Cyan
    git status --short
    Write-Host ""
    Write-Host "Recent Commits:" -ForegroundColor Cyan
    git log --oneline -5
    Write-Host ""
}

# Optional: Show SESSION_NOTES.md
$showNotes = Read-Host "Show CORDIS session notes? (y/N)"
if ($showNotes -eq "y" -or $showNotes -eq "Y") {
    Write-Host ""
    Write-Host "═══════════════════════════════════════════════════════════" -ForegroundColor Cyan
    Write-Host "  📝 CORDIS SESSION NOTES (Last Entry)" -ForegroundColor Yellow
    Write-Host "═══════════════════════════════════════════════════════════" -ForegroundColor Cyan
    Write-Host ""
    
    if (Test-Path "CORDIS\SESSION_NOTES.md") {
        $notes = Get-Content "CORDIS\SESSION_NOTES.md" -Raw
        # Show only the most recent session (first ## Session block)
        $recentSession = ($notes -split '## Session')[1..2] -join '## Session'
        if ($recentSession) {
            Write-Host "## Session$recentSession"
        } else {
            Write-Host "No sessions found in SESSION_NOTES.md" -ForegroundColor Yellow
        }
    } else {
        Write-Host "No CORDIS/SESSION_NOTES.md found" -ForegroundColor Yellow
    }
    Write-Host ""
}

# Optional: Show PROJECT_STATUS.md
$showProject = Read-Host "Show project status? (y/N)"
if ($showProject -eq "y" -or $showProject -eq "Y") {
    Write-Host ""
    Write-Host "═══════════════════════════════════════════════════════════" -ForegroundColor Cyan
    Write-Host "  📊 PROJECT STATUS" -ForegroundColor Yellow
    Write-Host "═══════════════════════════════════════════════════════════" -ForegroundColor Cyan
    Write-Host ""
    
    if (Test-Path "docs\PROJECT_STATUS.md") {
        # Show just the Active Focus and Phase Status sections
        $projectStatus = Get-Content "docs\PROJECT_STATUS.md" -Raw
        $focusSection = ($projectStatus -split '## 🎯 Active Focus')[1]
        $focusSection = ($focusSection -split '---')[0]
        Write-Host "## 🎯 Active Focus" -ForegroundColor Cyan
        Write-Host $focusSection
    } else {
        Write-Host "No docs/PROJECT_STATUS.md found" -ForegroundColor Yellow
    }
    Write-Host ""
}

Write-Host "═══════════════════════════════════════════════════════════" -ForegroundColor Cyan
Write-Host "  🚀 Ready for new session!" -ForegroundColor Green
Write-Host "═══════════════════════════════════════════════════════════" -ForegroundColor Cyan
Write-Host ""
