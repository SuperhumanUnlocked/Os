<#
.SYNOPSIS
    Activates a materialized release: <ProdRoot>\current -> releases\<Tag>.

.DESCRIPTION
    BL-162 AP-3 (concept v1.4 section 3.2). Re-points the junctions through the
    crash-safe journal <ProdRoot>\activation.json (release-common.ps1):

        intent         {op: activate, target, old_current}
        previous_done  previous -> old_current   (skipped on the first cut-over:
                                                  previous stays absent)
        current_done   current  -> target
        done

    Holds <ProdRoot>\release.lock for its whole run (acquired, or handed over
    with -ReleaseLock). The target checks are: manifest v1, not a rehearsal
    on the default ProdRoot, full verification naming the first mismatching
    path, the interpreter check of materialize step 6b. A pending journal is
    checked (releases exist, pointers match it), its target must pass the
    target checks, and it is finished behind the fence (release-common.ps1
    Assert-CutoverFence). Then -Tag must pass the target checks and not be
    already current; then the fence once more, immediately before the
    cut-over.

    Every refusal exits 2 before anything is changed. This tool never starts,
    stops or restarts a service: it prints the start command and exits.

.PARAMETER Tag
    The release to activate: the directory name under releases\ (the tag, or a
    rehearsal's -ReleaseId). Alias -ReleaseId.

.PARAMETER Commit
    The commit Tag must name (the release flow passes it): its manifest is
    checked against Tag @ Commit, and a pending journal of any other cut-over
    is refused rather than finished.

.PARAMETER ReleaseLock
    The token of a release.lock the calling release flow holds; without it
    this tool takes the lock itself.

.PARAMETER ProdRoot
    The production root. Defaults to D:\Gepetto_Prod.

.PARAMETER Resume
    Only finish an interrupted cut-over recorded in the journal, then exit.

.NOTES
    Exit codes: 0 done; 1 a re-point failed (the journal keeps the step; any
    release tool started again finishes it); 2 refused, nothing changed.
#>

#Requires -Version 7.4

[CmdletBinding(DefaultParameterSetName = 'Activate')]
param(
    [Parameter(ParameterSetName = 'Activate', Mandatory = $true)][Alias('ReleaseId')][string]$Tag,
    [Parameter(ParameterSetName = 'Activate')][string]$Commit = '',
    [Parameter(ParameterSetName = 'Activate')][string]$ReleaseLock = '',
    [Parameter(ParameterSetName = 'Resume', Mandatory = $true)][switch]$Resume,
    [string]$ProdRoot = 'D:\Gepetto_Prod'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'release-common.ps1')

$lock = $null
try {
    $prodFull = [System.IO.Path]::GetFullPath($ProdRoot).TrimEnd('\')
    if (-not (Test-Path -LiteralPath $prodFull -PathType Container)) { Stop-Refused "no ProdRoot at $prodFull" }
    if (-not $Resume -and $Tag -notmatch $SAFE_NAME) { Stop-Refused "release '$Tag' is not a safe release name ($SAFE_NAME)" }
    if ($Commit -and $Commit -cnotmatch $HEX40) { Stop-Refused "commit '$Commit' is not a full commit id" }
    $token = $ReleaseLock
    if (-not $token) {
        $lock = Enter-ReleaseLock $prodFull 'activate' $(if ($Resume) { '' } else { $Tag })
        $token = $lock.Token
    }
    $expected = if ($Commit) { @{ Tag = $Tag; Commit = $Commit } } else { $null }
    $script:Uv = Resolve-Tool 'uv'
    [void](Resume-Journal $prodFull $token $expected -Always:$Resume)
    if ($Resume) {
        Write-Host '[resume] nothing left to finish'
        exit $EXIT_OK
    }

    $current = Get-ReleaseJunction $prodFull 'current'
    [void](Get-ReleaseJunction $prodFull 'previous')   # refuses a foreign previous
    if ($current -ceq $Tag) { Stop-Refused "release $Tag is already current" }
    $manifest = Assert-CutoverPreconditions $prodFull $Tag
    if ($Commit -and ($manifest.tag -cne $Tag -or $manifest.commit -cne $Commit)) {
        Stop-Refused "release $Tag names $($manifest.tag) @ $($manifest.commit), expected $Tag @ $Commit"
    }
    Assert-CutoverFence $prodFull (Get-OutgoingRoot $prodFull $null) $token

    try {
        Start-Cutover $prodFull 'activate' $Tag $current
    } catch {
        [Console]::Error.WriteLine("activate: FAILED during the cut-over: $($_.Exception.Message)")
        [Console]::Error.WriteLine("activate: the journal $(Get-JournalPath $prodFull) keeps the step; run any release tool again to finish it")
        exit $EXIT_FAILED
    }
    Write-Host "[done] current -> releases\$Tag$(if ($current) { "; previous -> releases\$current" })"
    Write-StartHint $prodFull
    exit $EXIT_OK
} catch {
    if (Test-Refused $_) {
        [Console]::Error.WriteLine("activate: refused: $($_.Exception.Message)")
        exit $EXIT_REFUSED
    }
    [Console]::Error.WriteLine("activate: FAILED: $($_.Exception.Message)")
    exit $EXIT_FAILED
} finally {
    if ($lock) { Remove-Item -LiteralPath $lock.Path -Force -ErrorAction SilentlyContinue }
}
