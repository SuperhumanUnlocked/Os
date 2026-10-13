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

    Before anything else, an interrupted cut-over found in the journal is
    finished from the journal alone. Then the target must pass, in order:

        * releases\<Tag> exists and its release.json is manifest v1 (the WO-2-C
          reader, by subprocess);
        * not a rehearsal on the default ProdRoot;
        * full verification: the file list is canonical and matches
          tree_digest, every listed file matches its sha256, no unlisted file
          in the digest domain, venv_digest recomputes, caddy.exe matches
          caddy.sha256 -- a failure names the first mismatching path;
        * <ProdRoot>\instance\runtime.local.json exists;
        * services stopped: no listener on any port that instance configures,
          no lifecycle lock held by a live or unverifiable owner;
        * the interpreter check of materialize step 6b;
        * it is not already current.

    Every refusal exits 2 before anything is changed. This tool never starts,
    stops or restarts a service: it prints the start command and exits.

.PARAMETER Tag
    The release to activate: the directory name under releases\ (the tag, or a
    rehearsal's -ReleaseId). Alias -ReleaseId.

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
    [Parameter(ParameterSetName = 'Resume', Mandatory = $true)][switch]$Resume,
    [string]$ProdRoot = 'D:\Gepetto_Prod'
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

    if ($Tag -notmatch $SAFE_NAME) { Stop-Refused "release '$Tag' is not a safe release name ($SAFE_NAME)" }
    $script:Uv = Resolve-Tool 'uv'
    $current = Get-ReleaseJunction $prodFull 'current'
    [void](Get-ReleaseJunction $prodFull 'previous')   # refuses a foreign previous
    if ($current -ceq $Tag) { Stop-Refused "release $Tag is already current" }
    [void](Assert-CutoverPreconditions $prodFull $Tag)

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
}
