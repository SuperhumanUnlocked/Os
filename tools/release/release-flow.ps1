<#
.SYNOPSIS
    The candidate's release flow (BL-170): runs from the sealed
    <ProdRoot>\releases\<tag>\tools\release\ by its absolute path, started by
    the outgoing release's release-prepare.ps1.

.DESCRIPTION
    Leg 1, PREPARED (AP-2). Every path it uses arrives as an absolute argument;
    none is derived from `current` or from the caller's location:

      1  this file runs from -Candidate (its own release root), which is
         <ProdRoot>\releases\<tag>
      2  the candidate's manifest names -Tag and -Commit
      3  the installed forwarder <ProdRoot>\gepetto.cmd hashes to the operator
         pin <ProdRoot>\instance\gepetto.cmd.sha256 (one ASCII line
         `<64 lowercase hex>  gepetto.cmd` + LF); missing, malformed or
         different is a refusal
      4  the candidate's own code reports its release identity with
         production=False -- the predicate `release-identity` prints, asked of
         the candidate's state_root on the candidate's interpreter; it reads
         one file and opens no store
      5  the PREPARED summary: tag, commit, candidate, current and previous

    The later legs (writer stop, snapshots, re-point, start) are not part of
    this flow yet: nothing is stopped, snapshotted, re-pointed or started, and
    leg 1 ends with exit 0 PREPARED. Exit codes (D7): 0 PREPARED, 1 workflow
    failure, 2 refusal.
#>

param(
    [Parameter(Mandatory = $true)][string]$Tag,
    [Parameter(Mandatory = $true)][string]$Commit,
    [Parameter(Mandatory = $true)][string]$ProdRoot,
    [Parameter(Mandatory = $true)][string]$Candidate,
    [Parameter(Mandatory = $true)][string]$Outgoing
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'release-common.ps1')

$PIN_NAME = 'gepetto.cmd.sha256'
$PIN_LINE = '\A(?<sha>[0-9a-f]{64})  gepetto\.cmd\n\z'

# The verdict `python -m Gepetto.persistence release-identity` prints, from the
# same two state_root functions, without the CLI module's imports.
$IDENTITY_SNIPPET = @'
import json, sys
sys.path.insert(0, sys.argv[1])
from Gepetto.persistence import state_root
try:
    ident = state_root.release_identity()
except state_root.ReleaseManifestError as error:
    print(json.dumps({"error": str(getattr(error, "detail", error))}))
    raise SystemExit(0)
if ident is None:
    print(json.dumps({"error": "no release.json beside the candidate code"}))
    raise SystemExit(0)
print(json.dumps({"tag": ident.tag, "commit": ident.commit, "rehearsal": ident.rehearsal,
                  "root": str(ident.root), "production": state_root.is_production_root()}))
'@

function Assert-Absolute([string]$What, [string]$Path) {
    if (-not [System.IO.Path]::IsPathFullyQualified($Path)) { Stop-Refused "$What '$Path' is not an absolute path" }
    return [System.IO.Path]::GetFullPath($Path).TrimEnd('\')
}

function Assert-ForwarderPin([string]$ProdRootFull) {
    $pin = Join-Path (Join-Path $ProdRootFull 'instance') $PIN_NAME
    $forwarder = Join-Path $ProdRootFull 'gepetto.cmd'
    if (-not (Test-Path -LiteralPath $pin -PathType Leaf)) { Stop-Refused "no forwarder pin at $pin (the one-time bridge writes it)" }
    $text = [System.IO.File]::ReadAllText($pin, $script:UTF8)
    if ($text -cnotmatch $PIN_LINE) { Stop-Refused "the forwarder pin $pin is not one line '<sha256>  gepetto.cmd'" }
    $pinned = $Matches['sha']
    if (-not (Test-Path -LiteralPath $forwarder -PathType Leaf)) { Stop-Refused "no installed forwarder at $forwarder" }
    $installed = Get-Sha256Hex $forwarder
    if ($installed -cne $pinned) { Stop-Refused "the installed forwarder $forwarder (sha256 $installed) does not match its pin $pinned" }
    return $installed
}

try {
    # -- 1: bound by absolute arguments only ----------------------------------
    $prodFull = Assert-Absolute 'ProdRoot' $ProdRoot
    $candidateFull = Assert-Absolute 'candidate' $Candidate
    $outgoingFull = Assert-Absolute 'outgoing release' $Outgoing
    if ($Tag -notmatch $SAFE_NAME) { Stop-Refused "release tag '$Tag' is not a safe release name ($SAFE_NAME)" }
    if ($Commit -cnotmatch $HEX40) { Stop-Refused "commit '$Commit' is not a full commit id" }
    $expected = Join-Path (Join-Path $prodFull 'releases') $Tag
    if ($candidateFull -ine $expected) { Stop-Refused "the candidate $candidateFull is not $expected" }
    $toolRoot = (Get-ToolRoot).TrimEnd('\')
    if ($toolRoot -ine $candidateFull) {
        Stop-Refused "release-flow runs only from the candidate by its absolute path; it runs from $toolRoot"
    }
    Write-Host "[flow] $PSCommandPath"

    # -- 2: the candidate's manifest ----------------------------------------------
    $manifest = Read-ReleaseManifest $candidateFull
    if ($manifest.tag -cne $Tag -or $manifest.commit -cne $Commit) {
        Stop-Refused "the candidate manifest names $($manifest.tag) @ $($manifest.commit), expected $Tag @ $Commit"
    }

    # -- 3: the installed forwarder against the operator pin ----------------------
    $forwarderSha = Assert-ForwarderPin $prodFull
    Write-Host "[flow] forwarder matches its pin ($forwarderSha)"

    # -- 4: the candidate is not production -------------------------------------
    $identity = Invoke-ToolPython $IDENTITY_SNIPPET @()
    if ($identity.ContainsKey('error')) { Stop-Refused "the candidate's release identity is unreadable: $($identity.error)" }
    if ($identity.tag -cne $Tag -or $identity.commit -cne $Commit) {
        Stop-Refused "the candidate's code reports $($identity.tag) @ $($identity.commit), expected $Tag @ $Commit"
    }
    if ($identity.production) { Stop-Refused "the candidate reports production=True before any re-point; refusing" }
    Write-Host "[flow] release | OK | tag=$($identity.tag) | commit=$($identity.commit) | rehearsal=$($identity.rehearsal) | root=$($identity.root) | production=False"

    # -- 5: PREPARED -------------------------------------------------------------
    $current = Get-ReleaseJunction $prodFull 'current'
    $previous = Get-ReleaseJunction $prodFull 'previous'
    Write-Host "[PREPARED] tag=$Tag commit=$Commit"
    Write-Host "    candidate  $candidateFull"
    Write-Host "    current    $(if ($current) { "releases\$current" } else { '(none)' }) (outgoing $outgoingFull)"
    Write-Host "    previous   $(if ($previous) { "releases\$previous" } else { '(none)' })"
    Write-Host '    nothing was stopped, snapshotted, re-pointed or started'
    exit $EXIT_OK
} catch {
    if (Test-Refused $_) {
        [Console]::Error.WriteLine("release: refused: $($_.Exception.Message)")
        exit $EXIT_REFUSED
    }
    [Console]::Error.WriteLine("release: FAILED: $($_.Exception.Message)")
    exit $EXIT_FAILED
}
