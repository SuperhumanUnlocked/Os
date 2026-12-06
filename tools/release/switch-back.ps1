<#
.SYNOPSIS
    Switches back to the previous release: current <-> previous.

.DESCRIPTION
    The same journaled cut-over as activate.ps1 (op switch-back), with target
    = the release `previous` points at, under the same lock, journal resume,
    target checks and fence. Refused when there is no previous release.
    When the current release's probes cannot run and current is a failed
    release attempt proven by its receipt and the journal, the fence's facts
    are proven from that attempt's bound data with PowerShell and OS reads
    instead (the emergency proof, README); otherwise the refusal stands.
    Every refusal exits 2 before anything is changed. Never starts a service;
    prints the start command.

.PARAMETER ProdRoot
    The production root. Required, absolute: there is no default root; a
    call without it is refused before anything is created or changed.

.PARAMETER Resume
    Only finish an interrupted cut-over recorded in the journal, then exit.

.NOTES
    Exit codes: 0 done; 1 a re-point failed (the journal keeps the step; any
    release tool started again finishes it); 2 refused, nothing changed.
#>

#Requires -Version 7.4

[CmdletBinding()]
param(
    [string]$ProdRoot,
    [switch]$Resume
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'release-common.ps1')

$lock = $null
try {
    # No default root (BL-203): a missing, blank or relative -ProdRoot is
    # refused here, before any filesystem access.
    $prodFull = Assert-ProdRootArgument $ProdRoot
    if (-not (Test-Path -LiteralPath $prodFull -PathType Container)) { Stop-Refused "no ProdRoot at $prodFull" }
    Assert-ToolTreeCapable
    # The rehearsal guard before the lock or any journal step (BL-203); it is
    # checked again, under the lock, in Assert-CutoverPreconditions.
    Assert-RehearsalAuthorityEarly $prodFull @() -Junctions @('previous') -JournalOldCurrent:(-not $Resume)
    $lock = Enter-ReleaseLock $prodFull 'switch-back' ''
    $script:Uv = Resolve-Tool 'uv'
    [void](Resume-Journal $prodFull $lock.Token $null -Always:$Resume)
    if ($Resume) {
        Write-Host '[resume] nothing left to finish'
        exit $EXIT_OK
    }

    $current = Get-ReleaseJunction $prodFull 'current'
    $previous = Get-ReleaseJunction $prodFull 'previous'
    if (-not $previous) { Stop-Refused "there is no previous release to switch back to ($(Join-Path $prodFull 'previous') is absent)" }
    if ($previous -ceq $current) { Stop-Refused "previous and current are the same release ($previous)" }
    # F191-11: previous names the failed release after a way back; it is
    # never switched back into (a -Resume never gets here).
    $guard = Get-CutoverTargetProblem $prodFull $previous $current -SwitchBack
    if ($guard) { Stop-Refused $guard }
    # The target must have stores to return to, its generation's
    # files are held to the fence, the generation being left is frozen as
    # found, and the two questions are asked before the journal.
    $targetGeneration = ''
    $problem = Get-StandaloneTargetProblem $prodFull $previous
    if ($problem) { Stop-Refused $problem }
    $side = Get-CutoverSide $prodFull (Get-StateRoot $prodFull) $previous
    if ($side.Capable) { $targetGeneration = $side.Source }
    # The normal proof first. Only a probe that did not run to an answer, in
    # a failed attempt proven on disk, opens the emergency proof (F191-10):
    # the same facts from the attempt's binding, by PowerShell and OS reads,
    # no Python of the failed release. A probe that answered a problem
    # refuses as always; anything not qualified refuses with the reason.
    $verified = $false
    try {
        [void](Assert-CutoverPreconditions $prodFull $previous)
        $verified = $true
        Assert-CutoverFence $prodFull (Get-OutgoingRoot $prodFull $null) $lock.Token $targetGeneration
    } catch {
        if (-not (Test-ProbeNotRun $_)) { throw }
        $failure = $_.Exception.Message
        $case = Get-FailedAttemptCase $prodFull $current $previous
        if ($case.Problem) {
            $detail = "$failure (no emergency proof: $($case.Problem))"
            if (Test-Refused $_) { Stop-Refused $detail }
            throw $detail
        }
        Write-Host "[fence] the probes of releases\$current did not run: $failure"
        Write-Host "[fence] emergency proof: the failed attempt of releases\$current, from its receipt $($case.Receipt)"
        if (-not $verified) {
            try {
                [void](Assert-CutoverPreconditions $prodFull $previous -OwnReader)
            } catch {
                if (Test-Refused $_) { throw }
                Stop-Refused "release $previous cannot be verified on its own interpreter: $($_.Exception.Message)"
            }
        }
        Assert-EmergencyFence $prodFull $case $lock.Token
        if ($targetGeneration) {
            $held = @(Get-GenerationHolderProblems $targetGeneration $previous)
            if ($held.Count -gt 0) { Stop-Refused "BLOCKED: not provably free: $($held -join '; ')" }
        }
    }
    $context = Enter-StandaloneCutover $prodFull 'switch-back' $previous $current

    try {
        Start-Cutover $prodFull 'switch-back' $previous $current
    } catch {
        [Console]::Error.WriteLine("switch-back: FAILED during the cut-over: $($_.Exception.Message)")
        [Console]::Error.WriteLine("switch-back: the journal $(Get-JournalPath $prodFull) keeps the step; run any release tool again to finish it")
        exit $EXIT_FAILED
    }
    Complete-StandaloneCutover $context
    Write-Host "[done] current -> releases\$previous$(if ($current) { "; previous -> releases\$current" })"
    Write-StartHint $prodFull
    exit $EXIT_OK
} catch {
    if (Test-Refused $_) {
        [Console]::Error.WriteLine("switch-back: refused: $($_.Exception.Message)")
        exit $EXIT_REFUSED
    }
    [Console]::Error.WriteLine("switch-back: FAILED: $($_.Exception.Message)")
    exit $EXIT_FAILED
} finally {
    Exit-GenerationFreeze
    if ($lock) { Remove-Item -LiteralPath $lock.Path -Force -ErrorAction SilentlyContinue }
}
