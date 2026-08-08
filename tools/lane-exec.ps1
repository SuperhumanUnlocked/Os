<#
.SYNOPSIS
    Runs a legacy command or one plan-authorized development evidence batch.

.DESCRIPTION
    Sets the working directory and PYTHONPATH to -LaneRoot, proves the lane
    binding with Gepetto.E3.devtools.provenance via the CANONICAL interpreter.
    During the BL-118 bootstrap, T1/T2 preserve their existing -Command behavior
    unless -EvidencePlanPath is supplied. That explicit replacement mode forbids
    -Command and derives execution only from the named authorized ProviderBatch.
    AP-7 removes the temporary legacy T1/T2 branch when plan binding activates.

    The canonical interpreter is <LaneRoot>\.venv\Scripts\python.exe for the
    primary lane. A non-primary lane owns no .venv (D23), so pass
    -CanonicalPython pointing at the primary lane's interpreter.

    -Command always runs in a PowerShell 7 child, resolved once to an absolute
    path and reported before the child starts. The caller's own edition is never
    inherited and there is no fallback to Windows PowerShell: an executor run has
    to be reproducible from any shell, and the shell it used has to be a stated
    fact in the output.

    EXECUTION CONTEXT (master.md section 3). Every run declares a gate, and for a
    test gate a lane. From those labels AND the caller's privilege level the
    wrapper derives the basetemp itself and OWNS it: it removes it before the run
    and hands it to the child as PYTEST_ADDOPTS. T1/T2 also receive the controlled
    `-n auto` xdist default from this same wrapper-owned variable; T0 does not.
    A replacement batch is serial only when its validated execution context sets
    `serialized=true`. The basetemp map below is
    executable policy carried in this file - it is never parsed out of master.md,
    and there is no parameter, no environment variable and no test hook that can
    redirect it.

        -Gate T0     -> D:\Temp\pytest-scoped-lane-<Lane>
        -Gate T1     -> D:\Temp\pytest-exec-lane-<Lane>
        -Gate T2     -> D:\Temp\pytest-exec-lane-<Lane>
        -Gate NoTest -> no basetemp, PYTEST_ADDOPTS left untouched

    An ELEVATED caller gets the same name with "-elevated" appended, and the
    printed basetemp line always states which one was chosen.

    PRIVILEGE SEPARATION, not prohibition. What master.md section 3 requires is
    that privilege levels and lanes never SHARE a basetemp: an elevated run
    otherwise leaves a directory the executor can neither read nor delete, which
    blocks its next gate (F31). Separated names enforce that by construction, so
    an elevated caller needs no refusal - it gets its own directory and runs. The
    difference matters for the gates themselves: a refusal would have to be
    skipped over by every test that exercises it, and the canonical elevated T3
    runs at every integration. Separation costs that gate no coverage. -Gate
    NoTest owns no basetemp and is therefore privilege-independent.

    A CLI --basetemp beats PYTEST_ADDOPTS, and a merged PYTEST_ADDOPTS is just a
    slower bypass, so for a test gate both are refused outright rather than
    reconciled: --basetemp anywhere in -Command, and any non-empty inherited
    PYTEST_ADDOPTS. Caller-owned xdist flags are likewise refused for T1/T2 so
    there is one parallelism authority. -Command is never rewritten or appended to. The
    variable belongs to one run: it is cleared again once the child exits, so
    running the wrapper twice from the same shell does not trip its own guard.

    -Gate NoTest is a CALLER DECLARATION, not a proof. -Command is a free
    PowerShell string; deciding whether such a string will end up invoking pytest
    is NOT decidable here and is NOT guaranteed. The NoTest check rejects obvious
    pytest tokens as misuse protection only. Declaring NoTest for a run that does
    invoke pytest gets a run with no owned basetemp - the caller owns that
    mistake.

.PARAMETER LaneRoot
    Assigned lane root (worktree). Required.

.PARAMETER Command
    Legacy command line to execute after provenance passes. Required for T0,
    NoTest, and pre-activation T1/T2. Forbidden with -EvidencePlanPath.

.PARAMETER EvidencePlanPath
    Explicitly activates the BL-118 replacement path for T1/T2.

.PARAMETER BatchId
    ProviderBatch identity to execute from the EvidencePlan.

.PARAMETER AttestationOutput
    Outside-worktree destination for the transient execution receipt.

.PARAMETER Gate
    Execution gate: T0, T1, T2 or NoTest. Required - there is no default, because
    a defaulted gate is a silently chosen basetemp.

.PARAMETER Lane
    Lane number, 1 or 2. Required for T0/T1/T2, ignored for NoTest. Lane 3+ is
    deferred and rejected. -Lane is a LABEL used to build the basetemp; the
    checked property of the lane stays -NonPrimary, and the two must agree:
    -Lane 1 with -NonPrimary and -Lane 2 without -NonPrimary are both refused.

.PARAMETER CanonicalPython
    Interpreter used for the provenance check and inherited by -Command.
    Defaults to <LaneRoot>\.venv\Scripts\python.exe.

.PARAMETER NonPrimary
    Lane 2+: additionally assert the lane owns no local .venv.

.PARAMETER PowerShellPath
    Absolute path to the PowerShell 7 executable that runs -Command. Defaults to
    the resolved `pwsh`. Anything reporting a major version below 7 is refused.

.EXAMPLE
    .\tools\lane-exec.ps1 -LaneRoot D:\Gepetto_Os -Gate T1 -Lane 1 `
        -Command "python -m pytest Gepetto\M2 -q"

.EXAMPLE
    .\tools\lane-exec.ps1 -LaneRoot D:\Gepetto_Os_Worktrees\lane-2 -NonPrimary `
        -Gate T1 -Lane 2 -CanonicalPython D:\Gepetto_Os\.venv\Scripts\python.exe `
        -Command "python -m pytest Gepetto\M2 -q"

.EXAMPLE
    .\tools\lane-exec.ps1 -LaneRoot D:\Gepetto_Os -Gate NoTest -Command "python -V"
#>

param(
    [Parameter(Mandatory = $true)][string]$LaneRoot,
    [string]$Command,
    [string]$Gate,
    [string]$Lane,
    [string]$CanonicalPython,
    [switch]$NonPrimary,
    [string]$PowerShellPath,
    [string]$EvidencePlanPath,
    [string]$BatchId,
    [string]$AttestationOutput,
    [string]$ExecutionOwner,
    [switch]$Serialized,
    [string]$TargetIdentity
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$ValidGates = @('T0', 'T1', 'T2', 'NoTest')
$TestGates = @('T0', 'T1', 'T2')
$ValidLanes = @('1', '2')
$BasetempRoot = 'D:\Temp'
$ReplacementMode = [bool]$EvidencePlanPath

function Block {
    param([Parameter(Mandatory = $true)][string[]]$Reason)
    Write-Host "[BLOCKED] $($Reason[0])" -ForegroundColor Red
    for ($i = 1; $i -lt $Reason.Count; $i++) {
        Write-Host "          $($Reason[$i])" -ForegroundColor Yellow
    }
    Write-Host "          Command NOT executed." -ForegroundColor Red
    exit 2
}

$GateGiven = ''
if ($Gate) { $GateGiven = $Gate.Trim() }
$LaneGiven = ''
if ($Lane) { $LaneGiven = $Lane.Trim() }

# === 1. privilege ===
# Read before anything can name a directory: the privilege level is an INPUT to
# the basetemp, not a veto over it. Determining it is fail-closed - if the
# identity cannot be read at all, $ErrorActionPreference terminates the script
# here rather than letting the run pick a directory it cannot justify.
$IsElevated = (New-Object Security.Principal.WindowsPrincipal(
    [Security.Principal.WindowsIdentity]::GetCurrent())).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
$PrivilegeLabel = if ($IsElevated) { 'elevated' } else { 'standard' }

# === 2. gate and lane ===
$GateName = ''
foreach ($candidate in $ValidGates) { if ($candidate -eq $GateGiven) { $GateName = $candidate } }

if (-not $GateGiven) {
    Block @("-Gate is mandatory: T0 | T1 | T2 | NoTest.",
            "A run without a declared gate has no basetemp and no privilege",
            "level - both are execution context, not defaults.")
}
if (-not $GateName) {
    Block @("Unknown -Gate '$GateGiven'. Allowed: T0 | T1 | T2 | NoTest.")
}

if ($LaneGiven -and ($ValidLanes -notcontains $LaneGiven)) {
    Block @("Unknown -Lane '$LaneGiven'. Allowed: 1 | 2.",
            "Lane 3+ is deferred; it owns no basetemp in master.md section 3.")
}
if (($TestGates -contains $GateName) -and (-not $LaneGiven)) {
    Block @("-Lane is mandatory for -Gate $GateName. Allowed: 1 | 2.",
            "The basetemp is per lane; there is no lane-agnostic test run.")
}
# -Lane is the label, -NonPrimary is the checked property. Disagreement is a
# mislabelled run, and a mislabelled run writes into the wrong lane's basetemp.
if (($LaneGiven -eq '1') -and $NonPrimary) {
    Block @("-Lane 1 with -NonPrimary: lane 1 IS the primary lane.")
}
if (($LaneGiven -eq '2') -and (-not $NonPrimary)) {
    Block @("-Lane 2 without -NonPrimary: lane 2 owns no .venv (D23) and must",
            "be proven non-primary by the provenance preflight.")
}

# Bootstrap transition: the explicit plan parameter selects the replacement
# branch. There is no mixed mode and therefore no free-form evidence substitute.
if ($ReplacementMode) {
    if ($GateName -notin @('T1', 'T2')) {
        Block @("-EvidencePlanPath is valid only for replacement-mode T1/T2.")
    }
    if ($Command) {
        Block @("-Command is forbidden with -EvidencePlanPath.",
                "Replacement evidence is derived only from the authorized ProviderBatch.")
    }
    if (-not $BatchId) { Block @("-BatchId is mandatory with -EvidencePlanPath.") }
    if (-not $AttestationOutput) {
        Block @("-AttestationOutput is mandatory with -EvidencePlanPath.")
    }
    if (-not $ExecutionOwner) {
        Block @("-ExecutionOwner is mandatory with -EvidencePlanPath.")
    }
    if (-not (Test-Path -LiteralPath $EvidencePlanPath -PathType Leaf)) {
        Block @("-EvidencePlanPath not found: $EvidencePlanPath")
    }
} else {
    if (-not $Command) {
        Block @("-Command is mandatory unless -EvidencePlanPath activates replacement T1/T2.")
    }
    if ($BatchId -or $AttestationOutput -or $ExecutionOwner -or $Serialized -or $TargetIdentity) {
        Block @("Plan-bound parameters require -EvidencePlanPath.")
    }
}
$ParallelPytest = (($GateName -eq 'T1') -or ($GateName -eq 'T2')) -and
    (-not ($ReplacementMode -and $Serialized))

# === 3. basetemp collisions ===
$InheritedAddopts = ''
if (Test-Path -LiteralPath 'env:PYTEST_ADDOPTS') {
    $InheritedAddopts = ([string]$env:PYTEST_ADDOPTS).Trim()
}

if ($TestGates -contains $GateName) {
    if ((-not $ReplacementMode) -and ($Command -match '--basetemp')) {
        Block @("--basetemp in -Command. The wrapper owns the basetemp for $GateName.",
                "A CLI --basetemp beats PYTEST_ADDOPTS, so this is not merged and",
                "not rewritten - remove it from -Command.")
    }
    if ($ParallelPytest -and (-not $ReplacementMode) -and
        ($Command -match '(?i)(?:^|[\s''"])(?:-n(?=$|[\s=''"0-9]|auto)|--numprocesses(?=$|[\s=''"]))')) {
        Block @("xdist worker selection in -Command. The wrapper owns '-n auto' for $GateName.",
                "Remove caller-owned -n/--numprocesses flags; parallelism is controlled gate policy.")
    }
    if ($InheritedAddopts) {
        Block @("Inherited PYTEST_ADDOPTS is not empty: '$InheritedAddopts'.",
                "Any inherited value is a bypass of the owned basetemp; there is",
                "no merge. Clear PYTEST_ADDOPTS and re-run.")
    }
} else {
    # Misuse protection only - see the NoTest paragraph in .DESCRIPTION.
    if (($Command -match '(?i)(?:^|\s)(?:[^\s]*[\\/])?pytest(?:\.exe)?(?=\s|$)') -or
        ($Command -match '--basetemp')) {
        Block @("-Gate NoTest but -Command looks like a pytest invocation.",
                "NoTest owns no basetemp, so such a run would inherit whatever",
                "the environment offers. Declare T0, T1 or T2 instead.")
    }
}

# === 4. lane binding ===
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

# === 5. own the basetemp ===
$Basetemp = ''
if ($TestGates -contains $GateName) {
    $leaf = if ($GateName -eq 'T0') { "pytest-scoped-lane-$LaneGiven" } else { "pytest-exec-lane-$LaneGiven" }
    # The privilege level is part of the NAME, which is what keeps an elevated
    # run from ever leaving a directory in the executor's path (F31). Nothing
    # downstream has to check privilege again.
    if ($IsElevated) { $leaf = $leaf + '-elevated' }
    $Basetemp = Join-Path $BasetempRoot $leaf

    Write-Host "[*] Gate: $GateName lane $LaneGiven ($PrivilegeLabel)" -ForegroundColor Cyan
    Write-Host "[*] Basetemp: $Basetemp" -ForegroundColor Cyan

    # What has to hold afterwards is that the directory is gone; whether the
    # cmdlet also raised is secondary. Judging the postcondition instead of the
    # error keeps a concurrent remover from being reported as a failure, while
    # still stopping dead on the case that matters - a directory this privilege
    # level cannot delete.
    if (Test-Path -LiteralPath $Basetemp) {
        $removalError = ''
        try {
            Remove-Item -LiteralPath $Basetemp -Recurse -Force -ErrorAction Stop
        } catch {
            $removalError = $_.Exception.Message
        }
        if (Test-Path -LiteralPath $Basetemp) {
            Write-Host "[FATAL] Basetemp removal failed: $Basetemp" -ForegroundColor Red
            if ($removalError) { Write-Host "        $removalError" -ForegroundColor Yellow }
            Write-Host "        The name is separated per privilege level and lane, so this is" -ForegroundColor Yellow
            Write-Host "        not a foreign owner - something still holds the directory open." -ForegroundColor Yellow
            Write-Host "        Command NOT executed." -ForegroundColor Red
            exit 2
        }
    }

    # pytest reads PYTEST_ADDOPTS through shlex.split in POSIX mode, where a
    # backslash escapes the next character - an unquoted D:\Temp\... arrives as
    # D:Temp... The quotes are load-bearing, not decoration.
    $env:PYTEST_ADDOPTS = '--basetemp="' + $Basetemp + '"'
    if ($ParallelPytest) { $env:PYTEST_ADDOPTS += ' -n auto' }
    Write-Host "[*] PYTEST_ADDOPTS: $env:PYTEST_ADDOPTS" -ForegroundColor Cyan
} else {
    Write-Host "[*] Gate: NoTest ($PrivilegeLabel; no basetemp owned, PYTEST_ADDOPTS untouched)" -ForegroundColor Cyan
}

# === 6. provenance ===
$provenanceArgs = @('-m', 'Gepetto.E3.devtools.provenance', '--lane-root', $LaneRoot)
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
if ($ReplacementMode) {
    $planPath = (Resolve-Path -LiteralPath $EvidencePlanPath).Path
    $serializedValue = if ($Serialized) { 'true' } else { 'false' }
    $executionArgs = @(
        '-m', 'Gepetto.E3.quality.execution',
        '--plan', $planPath,
        '--gate', $GateName,
        '--batch', $BatchId,
        '--lane-root', $LaneRoot,
        '--lane', $LaneGiven,
        '--canonical-python', $CanonicalPython,
        '--powershell', $Pwsh,
        '--privilege', $PrivilegeLabel,
        '--execution-owner', $ExecutionOwner,
        '--serialized', $serializedValue,
        '--output', $AttestationOutput
    )
    if ($TargetIdentity) { $executionArgs += @('--target-identity', $TargetIdentity) }
    Write-Host "[*] Running authorized ProviderBatch: $BatchId" -ForegroundColor Cyan
    & $CanonicalPython @executionArgs
    $ChildExit = $LASTEXITCODE
} else {
    Write-Host "[*] Running: $Command" -ForegroundColor Cyan
    & $Pwsh -NoProfile -ExecutionPolicy Bypass -Command $Command
    $ChildExit = $LASTEXITCODE
}

# The child needed the value; the caller must not keep it. Invoked in-process
# (`.\lane-exec.ps1 ...` rather than `pwsh -File`), the assignment above outlives
# the run, and the next run from that same shell would then see an inherited
# PYTEST_ADDOPTS and refuse itself. The variable belongs to one run only.
if ($Basetemp) { Remove-Item -LiteralPath 'env:PYTEST_ADDOPTS' -ErrorAction SilentlyContinue }

exit $ChildExit
