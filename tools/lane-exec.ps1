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

.PARAMETER LaneRoot
    Assigned lane root (worktree). Required.

.PARAMETER Command
    Command line to execute after provenance passes. Required.

.PARAMETER CanonicalPython
    Interpreter used for the provenance check and inherited by -Command.
    Defaults to <LaneRoot>\.venv\Scripts\python.exe.

.PARAMETER NonPrimary
    Lane 2+: additionally assert the lane owns no local .venv.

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
    [switch]$NonPrimary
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

Write-Host "[*] Running: $Command" -ForegroundColor Cyan
& powershell.exe -NoProfile -ExecutionPolicy Bypass -Command $Command
exit $LASTEXITCODE
