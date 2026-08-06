<#
.SYNOPSIS
    Runs a command inside a development lane, fail-closed on provenance.

.DESCRIPTION
    Sets the working directory and PYTHONPATH to -LaneRoot, proves the lane
    binding with Gepetto.EC.devtools.provenance via the CANONICAL interpreter,
    and only then executes -Command. On a provenance FAIL the command is never
    run and the script exits non-zero.

    The canonical interpreter is <LaneRoot>\.venv\Scripts\python.exe for the
    primary lane. A non-primary lane owns no .venv (D23), so pass
    -CanonicalPython pointing at the primary lane's interpreter.

    -Command always runs in a PowerShell 7 child, resolved once to an absolute
    path and reported before the child starts. The caller's own edition is never
    inherited and there is no fallback to Windows PowerShell: an executor run has
    to be reproducible from any shell, and the shell it used has to be a stated
    fact in the output.

.PARAMETER LaneRoot
    Assigned lane root (worktree). Required.

.PARAMETER Command
    Command line to execute after provenance passes. Required.

.PARAMETER CanonicalPython
    Interpreter used for the provenance check and inherited by -Command.
    Defaults to <LaneRoot>\.venv\Scripts\python.exe.

.PARAMETER NonPrimary
    Lane 2+: additionally assert the lane owns no local .venv.

.PARAMETER PowerShellPath
    Absolute path to the PowerShell 7 executable that runs -Command. Defaults to
    the resolved `pwsh`. Anything reporting a major version below 7 is refused.

.EXAMPLE
    .\tools\lane-exec.ps1 -LaneRoot D:\Gepetto_Os -Command "python -m pytest Gepetto\M2 -q"

.EXAMPLE
    .\tools\lane-exec.ps1 -LaneRoot D:\Gepetto-Worktrees\lane-2 -NonPrimary `
        -CanonicalPython D:\Gepetto_Os\.venv\Scripts\python.exe -Command "python -V"
#>

param(
    [Parameter(Mandatory = $true)][string]$LaneRoot,
    [Parameter(Mandatory = $true)][string]$Command,
    [string]$CanonicalPython,
    [switch]$NonPrimary,
    [string]$PowerShellPath
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

if (-not (Test-Path -LiteralPath $LaneRoot -PathType Container)) {
    Write-Host "[FATAL] Lane root not found: $LaneRoot" -ForegroundColor Red
    exit 2
}
$LaneRoot = (Resolve-Path -LiteralPath $LaneRoot).Path

if (-not $CanonicalPython) {
    $CanonicalPython = Join-Path (Join-Path (Join-Path $LaneRoot '.venv') 'Scripts') 'python.exe'
}
if (-not (Test-Path -LiteralPath $CanonicalPython -PathType Leaf)) {
    Write-Host "[FATAL] Canonical interpreter not found: $CanonicalPython" -ForegroundColor Red
    Write-Host "        A non-primary lane owns no .venv (D23) - pass -CanonicalPython." -ForegroundColor Yellow
    exit 2
}
$CanonicalPython = (Resolve-Path -LiteralPath $CanonicalPython).Path

# The lane binding IS cwd + PYTHONPATH; set both before proving anything.
Set-Location -LiteralPath $LaneRoot
$env:PYTHONPATH = $LaneRoot

$provenanceArgs = @('-m', 'Gepetto.EC.devtools.provenance', '--lane-root', $LaneRoot)
if ($NonPrimary) { $provenanceArgs += '--non-primary' }

Write-Host "[*] Provenance: $LaneRoot" -ForegroundColor Cyan
& $CanonicalPython @provenanceArgs
$provenanceExit = $LASTEXITCODE

if ($provenanceExit -ne 0) {
    Write-Host "[BLOCKED] Provenance failed (exit $provenanceExit) - command NOT executed." -ForegroundColor Red
    exit $provenanceExit
}

# A bare "python" in -Command must never resolve to whatever PATH happens to
# offer: lane 2 owns no .venv, so the system interpreter would silently run the
# command without the project's dependencies (D23).
$CanonicalScripts = Split-Path -Parent $CanonicalPython
$env:PATH = $CanonicalScripts + ';' + $env:PATH

# PowerShell 7 is the canonical automation shell (operator ruling 2026-08-06).
# Resolve it ONCE to an absolute path: PATH resolution at spawn time, or the
# caller's own edition, would make the same work order run differently depending
# on who launched it. There is deliberately NO fallback to Windows PowerShell -
# a missing 7 blocks the command rather than silently downgrading it.
$Pwsh = ''
if ($PowerShellPath) {
    if (-not (Test-Path -LiteralPath $PowerShellPath -PathType Leaf)) {
        Write-Host "[FATAL] -PowerShellPath not found: $PowerShellPath" -ForegroundColor Red
        Write-Host "        Command NOT executed." -ForegroundColor Red
        exit 2
    }
    $Pwsh = (Resolve-Path -LiteralPath $PowerShellPath).Path
} else {
    $found = Get-Command -Name 'pwsh' -CommandType Application -ErrorAction SilentlyContinue
    if (-not $found) {
        Write-Host "[FATAL] PowerShell 7 (pwsh) not found - command NOT executed." -ForegroundColor Red
        Write-Host "        PowerShell 7 is the canonical automation shell; there is no" -ForegroundColor Yellow
        Write-Host "        fallback to Windows PowerShell. Install it, or pass" -ForegroundColor Yellow
        Write-Host "        -PowerShellPath <absolute path>." -ForegroundColor Yellow
        exit 2
    }
    $Pwsh = @($found)[0].Source
}

# Asking the executable for its own version proves three things at once: the path
# is runnable, it really is 7+, and the number we print is measured rather than
# assumed. An override aimed at powershell.exe fails here, as it should.
$PwshVersion = ''
try {
    $PwshVersion = (& $Pwsh -NoProfile -NonInteractive -Command '$PSVersionTable.PSVersion.ToString()' | Select-Object -Last 1)
} catch {
    $PwshVersion = ''
}
$PwshMajor = 0
if ($PwshVersion) {
    try { $PwshMajor = ([version](([string]$PwshVersion).Trim())).Major } catch { $PwshMajor = 0 }
}
if ($PwshMajor -lt 7) {
    Write-Host "[FATAL] Not a usable PowerShell 7 executable: $Pwsh" -ForegroundColor Red
    Write-Host "        Reported version: '$PwshVersion' - command NOT executed." -ForegroundColor Red
    Write-Host "        There is no fallback to Windows PowerShell." -ForegroundColor Yellow
    exit 2
}

Write-Host "[*] Shell: $Pwsh (PowerShell $PwshVersion)" -ForegroundColor Cyan
Write-Host "[*] Running: $Command" -ForegroundColor Cyan
& $Pwsh -NoProfile -ExecutionPolicy Bypass -Command $Command
exit $LASTEXITCODE
