# start_system.ps1
# Interactive Debug Menu for Gepetto AI Setup

Clear-Host
Write-Host "===========================" -ForegroundColor Cyan
Write-Host "  Gepetto AI Debug Control  " -ForegroundColor Cyan
Write-Host "===========================`n" -ForegroundColor Cyan

function Pause-And-Wait {
    Write-Host "`nPress any key to continue..."
    $null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
}

$menu = @(
    "1. Activate virtual environment",
    "2. Start Ollama server",
    "3. Test Ollama status",
    "4. Show last security log",
    "5. Run Full AI System",
    "6. Exit"
)

function Show-Menu {
    Write-Host "`nAvailable Options:`n"
    $menu | ForEach-Object { Write-Host $_ }
}

function Activate-Venv {
    $venvPath = "D:/ai/venv/Scripts/Activate.ps1"
    if (Test-Path $venvPath) {
        Write-Host "Activating virtual environment..."
        & $venvPath
    } else {
        Write-Host "Virtual environment not found at $venvPath" -ForegroundColor Red
    }
}

function Start-Ollama {
    Write-Host "Starting Ollama server..."
    Start-Process -NoNewWindow -FilePath "ollama" -ArgumentList "serve"
}

function Test-Ollama {
    try {
        $response = Invoke-RestMethod -Uri "http://localhost:11434/api/tags" -Method Get -TimeoutSec 2
        Write-Host "✅ Ollama is running. Models:" -ForegroundColor Green
        $response.models | ForEach-Object { Write-Host "- $($_.name)" }
    } catch {
        Write-Host "❌ Ollama is NOT responding." -ForegroundColor Red
    }
}

function Show-Last-Log {
    $logDir = "D:/ai/logs/security"
    $lastLog = Get-ChildItem $logDir | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($lastLog) {
        Write-Host "`nShowing last log file: $($lastLog.Name)`n"
        Get-Content $lastLog.FullName | Out-Host
    } else {
        Write-Host "No log files found." -ForegroundColor Yellow
    }
}

function Run-Full-System {
    Write-Host "Starting complete Gepetto AI system..."
    & "D:/ai/start.ps1"
}

# Menu Loop
while ($true) {
    Show-Menu
    $choice = Read-Host "`nChoose an option (1-6)"
    switch ($choice) {
        "1" { Activate-Venv }
        "2" { Start-Ollama }
        "3" { Test-Ollama }
        "4" { Show-Last-Log }
        "5" { Run-Full-System; break }
        "6" { break }
        default { Write-Host "Invalid choice. Try again." -ForegroundColor Yellow }
    }
    Pause-And-Wait
    Clear-Host
}
