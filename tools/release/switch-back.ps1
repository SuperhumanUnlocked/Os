<#
.SYNOPSIS
    Switches back to the previous release: current <-> previous.

.DESCRIPTION
    BL-162 AP-3 (concept v1.4 section 3.2). The same journaled cut-over as
    activate.ps1 with target = the release `previous` points at:

        intent         {op: switch-back, target: previous, old_current}
        previous_done  previous -> old_current
        current_done   current  -> target
        done

    An interrupted cut-over found in the journal is finished first, from the
    journal alone. Refused when there is no previous release. The target must
    pass the same preconditions as activate (manifest, rehearsal rule, full
    verification naming the first mismatching path, instance configuration,
    services stopped, interpreter check). Every refusal exits 2 before anything
    is changed. Never starts a service; prints the start command.

.PARAMETER ProdRoot
    The production root. Defaults to D:\Gepetto_Prod.

.PARAMETER Resume
    Only finish an interrupted cut-over recorded in the journal, then exit.

.NOTES
    Exit codes: 0 done; 1 a re-point failed (the journal keeps the step; any
    release tool started again finishes it); 2 refused, nothing changed.
#>

#Requires -Version 7.4

[CmdletBinding()]
param(
    [string]$ProdRoot = 'D:\Gepetto_Prod',
    [switch]$Resume
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'release-common.ps1')

try {
    $prodFull = [System.IO.Path]::GetFullPath($ProdRoot).TrimEnd('\')
    if (-not (Test-Path -LiteralPath $prodFull -PathType Container)) { Stop-Refused "no ProdRoot at $prodFull" }
    [void](Resume-Journal $prodFull)
    if ($Resume) {
        Write-Host '[resume] nothing left to finish'
        exit $EXIT_OK
    }

    $script:Uv = Resolve-Tool 'uv'
    $current = Get-ReleaseJunction $prodFull 'current'
    $previous = Get-ReleaseJunction $prodFull 'previous'
    if (-not $previous) { Stop-Refused "there is no previous release to switch back to ($(Join-Path $prodFull 'previous') is absent)" }
    if ($previous -ceq $current) { Stop-Refused "previous and current are the same release ($previous)" }
    [void](Assert-CutoverPreconditions $prodFull $previous)

    try {
        Start-Cutover $prodFull 'switch-back' $previous $current
    } catch {
        [Console]::Error.WriteLine("switch-back: FAILED during the cut-over: $($_.Exception.Message)")
        [Console]::Error.WriteLine("switch-back: the journal $(Get-JournalPath $prodFull) keeps the step; run any release tool again to finish it")
        exit $EXIT_FAILED
    }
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
}
