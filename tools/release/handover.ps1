<#
.SYNOPSIS
    Production handover: freezes the current store generation of a ProdRoot
    for an adoption at another root, without moving `current`.

.DESCRIPTION
    Three modes, each under <ProdRoot>\release.lock:

    * handover (default): capable tool tree; the lock; no pending activation
      journal; `current` exists, capable, its generation valid; no handover
      record and no freeze record of that generation; the fence on `current`;
      the PL's typed confirmation; the WAL fold of every store by the current
      release's own checkpoint_wal (a store not folded refuses before any
      record); FREEZE of the current generation in flow mode (operation kind
      `cutover`, the handover id as operation id; the record stays); then the
      handover record release-ops\handover\handover.json, written durably.
      No journal, no pointer change, no thaw.
    * -Verify: writes nothing. The lock is the caller's (-ReleaseLock, as
      activate -ReleaseLock) or taken and released here. Passes only when the
      handover record is valid and names the present `current`, the freeze
      record is present with the recorded sha256, the frozen integrity is
      PROVEN, the fence passes and every manifest file is unchanged.
    * -Revoke: the lock; the fence; refused while release-ops\handover\claim.json
      exists; the PL's typed confirmation; then (a) a handover record and its
      freeze PROVEN: the freeze thawed (thaw record first) and the handover
      record archived as release-ops\handover\archive\<handover_id>-revoked.json;
      (b) no handover record, an incomplete freeze record of the current
      generation carrying a handover operation id: thawed only; (b') no
      handover record, a COMPLETE freeze record of the current generation
      carrying a handover operation id: thawed only when its integrity is
      PROVEN; (c) a handover record without its freeze record: archived
      only. DIFFER or NOT_PROVEN refuses; no y/n question. -Verify and
      -Revoke share one validation of a record: it names the present state
      root, current, generation and commit (Assert-HandoverRecordCurrent).
      The manifest is checked as an exact set (Get-ManifestDifferences): no
      file added under its trees, no path twice, no reparse point.

    While the handover record exists, the resume thaws (Resolve-FrozenCurrent,
    Resolve-ResumedTarget), the flow's Resolve-FreezeEnd and `release` before
    its first write refuse (release-common.ps1, release-prepare.ps1).

    PL authorization is the release tools' own: the PL types a token at the
    console, as the release flow's confirmation (anything else cancels, exit
    2, nothing changed).

.PARAMETER ProdRoot
    The production root to hand over. Required, with no default: a missing,
    blank or relative value is refused (exit 2) before the lock or any
    filesystem access, in every mode, and never prompted for.

.PARAMETER Verify
    Verify a handover; writes nothing.

.PARAMETER ReleaseLock
    With -Verify: the token of a release.lock the calling process (or its
    parent) holds; without it -Verify takes and releases the lock itself.

.PARAMETER Revoke
    End a handover: thaw its freeze and archive its record.

.NOTES
    Exit codes: 0 done / verified; 1 failed (a freeze that failed after its
    record was written leaves that incomplete record: `handover -Revoke`
    thaws it); 2 refused, nothing changed.
#>

#Requires -Version 7.4

[CmdletBinding(DefaultParameterSetName = 'Handover')]
param(
    # Not Mandatory: a mandatory parameter makes PowerShell prompt for a
    # missing value. The check is Assert-ProdRootArgument's, below.
    [string]$ProdRoot = '',
    [Parameter(ParameterSetName = 'Verify', Mandatory = $true)][switch]$Verify,
    [Parameter(ParameterSetName = 'Verify')][string]$ReleaseLock = '',
    [Parameter(ParameterSetName = 'Revoke', Mandatory = $true)][switch]$Revoke
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'release-common.ps1')

function Invoke-Handover([string]$ProdRootFull) {
    Assert-ToolTreeCapable
    $id = New-AttemptId 'handover'
    $script:Lock = Enter-ReleaseLock $ProdRootFull 'activate' '' $id
    $token = $script:Lock.Token
    $journal = Read-Journal $ProdRootFull
    if ($null -ne $journal -and $journal.step -cne 'done') {
        Stop-Refused ("the activation journal $(Get-JournalPath $ProdRootFull) is pending ($($journal.op) -> $($journal.target) at step " +
            "$($journal.step)): a handover never finishes a cut-over; finish it with activate -Resume first; nothing was changed")
    }
    $here = Get-HandoverCurrent $ProdRootFull
    $generation = $here.Side.Generation
    $record = Get-HandoverRecordPath $ProdRootFull
    if ($null -ne (Get-LinkAttributes $record)) { Stop-Refused "this ProdRoot is already handed over: the handover record $record exists; nothing was changed" }
    $freezeRecord = Get-FreezeRecordPath $ProdRootFull $generation
    if ($null -ne (Get-LinkAttributes $freezeRecord)) {
        Stop-Refused "the current store generation $generation is already frozen ($freezeRecord); a handover freezes it itself; nothing was changed"
    }
    Assert-CutoverFence $ProdRootFull (Get-OutgoingRoot $ProdRootFull $journal) $token
    Write-Host "[handover] releases\$($here.Current) ($($here.Commit)), store generation $generation ($($here.Side.Source)); current stays where it is"
    Confirm-ByPL "handover $($here.Current)" "hand over $ProdRootFull, freezing the store generation $generation until it is adopted or the handover is revoked"

    $script:OutgoingFull = $here.Release
    $script:InstanceDir = Join-Path $ProdRootFull 'instance'
    Write-Host "[freeze] folding the current stores on $(Join-Path $here.Release '.venv\Scripts\python.exe')"
    $folded = Read-OutgoingJson 'the fold of the current stores' $FOLD_SNIPPET @()
    if ($folded -isnot [System.Collections.IDictionary] -or $folded.Count -eq 0) { Stop-Refused 'the fold of the current stores answered no store; nothing was frozen' }
    foreach ($name in @($folded.Keys | Sort-Object)) {
        if ($folded[$name] -isnot [System.Collections.IDictionary] -or $folded[$name]['folded'] -ne $true) {
            Stop-Refused "the $name store could not be folded completely ($($folded[$name]['db'])): it is not at rest; nothing was frozen"
        }
    }
    try {
        $freeze = Enter-GenerationFreeze $ProdRootFull $here.Side.Source $generation $id -OperationKind 'cutover'
    } catch {
        $written = Get-Variable -Name GenerationFreeze -Scope Script -ValueOnly -ErrorAction SilentlyContinue
        if ($null -ne $written -and $written.Written) {
            throw ("the store generation $generation could not be frozen: $($_.Exception.Message); its incomplete freeze record " +
                "$($written.Path) stays, no handover record was written; handover -Revoke thaws it")
        }
        throw
    }
    Write-Host "[freeze] $generation ($($here.Side.Source)): $($freeze.Handles.Count) file(s) held read-only and hashed; record $($freeze.Path) (sha256 $($freeze.Sha256))"
    $doc = [ordered]@{
        kind = $HANDOVER_KIND; schema_version = 1; handover_id = $id
        prod_root = $ProdRootFull; state_root = $here.State; generation = $generation
        commit = $here.Commit; current = $here.Current; freeze_sha256 = $freeze.Sha256
        created_at = (Get-UtcStamp); manifest = @(Get-HandoverManifest $here.State $generation)
    }
    $dir = Get-HandoverDir $ProdRootFull
    if (-not (Test-Path -LiteralPath $dir -PathType Container)) { New-Item -ItemType Directory -Path $dir | Out-Null }
    Write-DurableFile $record (($doc | ConvertTo-Json -Depth 6) + "`n")
    Exit-GenerationFreeze
    Write-Host "[handover] record $record ($($doc.manifest.Count) manifest file(s)); $generation stays frozen ($($freeze.Path))"
    Write-Host "next: verify with `"$PSCommandPath`" -ProdRoot `"$ProdRootFull`" -Verify; end it with -Revoke"
}

function Invoke-Verify([string]$ProdRootFull, [string]$CallerLock) {
    if ($CallerLock) {
        Assert-ReleaseLockHeld $ProdRootFull $CallerLock
        $token = $CallerLock
    } else {
        $script:Lock = Enter-ReleaseLock $ProdRootFull 'activate' '' (New-AttemptId 'handover-verify')
        $token = $script:Lock.Token
    }
    $record = Get-HandoverRecordPath $ProdRootFull
    if ($null -eq (Get-LinkAttributes $record)) { Stop-Refused "no handover record at ${record}: this ProdRoot is not handed over" }
    $doc = Read-HandoverRecord $ProdRootFull
    $here = Assert-HandoverRecordCurrent $ProdRootFull $doc
    $generation = $doc['generation']
    $freezeRecord = Get-FreezeRecordPath $ProdRootFull $generation
    if (-not (Test-Path -LiteralPath $freezeRecord -PathType Leaf)) { Stop-Refused "the freeze record $freezeRecord of the handover $($doc['handover_id']) is missing" }
    $sha = Get-Sha256Hex $freezeRecord
    if ($sha -cne $doc['freeze_sha256']) { Stop-Refused "the freeze record $freezeRecord has sha256 $sha, the handover recorded $($doc['freeze_sha256'])" }
    $seen = Get-FreezeComparison $freezeRecord $here.Side.Source $generation
    if ($seen.State -cne 'PROVEN') { Stop-Refused "the frozen integrity of $generation is $($seen.State): $($seen.Lines -join '; ')" }
    Write-Host "[verify] integrity proven: every file of $generation equals its freeze record $freezeRecord"
    Assert-CutoverFence $ProdRootFull (Get-OutgoingRoot $ProdRootFull $null) $token
    $differences = @(Get-ManifestDifferences $doc['state_root'] $doc['manifest'] $generation)
    if ($differences.Count -gt 0) { Stop-Refused "the handover manifest differs: $($differences -join '; ')" }
    Write-Host "[verify] the manifest holds as an exact set: every file unchanged, none added ($(@($doc['manifest']).Count) file(s))"
    Write-Host "[verify] PASS: handover $($doc['handover_id']) of releases\$($doc['current']), generation $generation"
}

function Invoke-Revoke([string]$ProdRootFull) {
    Assert-ToolTreeCapable
    $script:Lock = Enter-ReleaseLock $ProdRootFull 'activate' '' (New-AttemptId 'handover-revoke')
    $token = $script:Lock.Token
    Assert-CutoverFence $ProdRootFull (Get-OutgoingRoot $ProdRootFull (Read-Journal $ProdRootFull)) $token
    $claim = Join-Path (Get-HandoverDir $ProdRootFull) $HANDOVER_CLAIM
    if ($null -ne (Get-LinkAttributes $claim)) {
        Stop-Refused "the handover is claimed ($claim): an adoption has started at another root, so it is not revoked here; nothing was changed"
    }
    $record = Get-HandoverRecordPath $ProdRootFull
    $state = Get-StateRoot $ProdRootFull
    if ($null -ne (Get-LinkAttributes $record)) {
        $doc = Read-HandoverRecord $ProdRootFull
        [void](Assert-HandoverRecordCurrent $ProdRootFull $doc)
        $id = $doc['handover_id']
        $generation = $doc['generation']
        $archive = Join-Path (Join-Path (Get-HandoverDir $ProdRootFull) 'archive') "$id-revoked.json"
        if ($null -ne (Get-LinkAttributes $archive)) { Stop-Refused "the archive entry $archive already exists; nothing was changed" }
        $freezeRecord = Get-FreezeRecordPath $ProdRootFull $generation
        $thaw = $false
        if (Test-Path -LiteralPath $freezeRecord -PathType Leaf) {
            $sha = Get-Sha256Hex $freezeRecord
            if ($sha -cne $doc['freeze_sha256']) {
                Stop-Refused "the freeze record $freezeRecord has sha256 $sha, the handover $id recorded $($doc['freeze_sha256']): not its freeze; nothing was changed"
            }
            $seen = Get-FreezeComparison $freezeRecord (Get-GenerationDir $state $generation) $generation
            if ($seen.State -cne 'PROVEN') {
                Stop-Refused "the frozen integrity of $generation is $($seen.State): $($seen.Lines -join '; '); the handover $id is not revoked; nothing was changed"
            }
            Write-Host "[revoke] integrity proven: every file of $generation equals its freeze record $freezeRecord"
            $thaw = $true
        } else {
            Write-Host "[revoke] the freeze record $freezeRecord of the handover $id is gone: the record is archived only"
        }
        Confirm-ByPL "revoke $generation" "revoke the handover $id$(if ($thaw) { ", thawing $generation" })"
        if ($thaw) {
            Invoke-Thaw $ProdRootFull $freezeRecord $generation "handover $id revoked" ([ordered]@{ handover_record = $record; integrity = 'PROVEN' })
        }
        $dir = [System.IO.Path]::GetDirectoryName($archive)
        if (-not (Test-Path -LiteralPath $dir -PathType Container)) { New-Item -ItemType Directory -Path $dir | Out-Null }
        [System.IO.File]::Move($record, $archive, $false)
        Write-Host "[revoke] the handover record is archived as $archive"
        return
    }
    $current = Get-ReleaseJunction $ProdRootFull 'current'
    if (-not $current) { Stop-Refused "no handover record at $record and no current release: nothing to revoke" }
    $side = Get-CutoverSide $ProdRootFull $state $current
    $freezeRecord = Get-FreezeRecordPath $ProdRootFull $side.Generation
    $freeze = if (Test-Path -LiteralPath $freezeRecord -PathType Leaf) { Read-JsonData $freezeRecord } else { $null }
    $operation = if ($freeze -is [System.Collections.IDictionary]) { $freeze['operation'] } else { $null }
    $operationId = if ($operation -is [System.Collections.IDictionary]) { [string]$operation['id'] } else { '' }
    if ($null -eq $freeze -or $freeze['kind'] -cne $FREEZE_KIND -or $freeze['generation'] -cne $side.Generation -or
            $freeze['complete'] -isnot [bool] -or $operationId -cnotmatch $HANDOVER_ID_PATTERN) {
        Stop-Refused ("no handover record at $record and no freeze record of a handover for the current generation " +
            "$($side.Generation) ($freezeRecord): nothing to revoke; nothing was changed")
    }
    if ($freeze['complete']) {
        # A handover whose record is gone (archived by hand, or never
        # written after a complete freeze): thawed only on PROVEN.
        $seen = Get-FreezeComparison $freezeRecord $side.Source $side.Generation
        if ($seen.State -cne 'PROVEN') {
            Stop-Refused ("the frozen integrity of $($side.Generation) is $($seen.State): $($seen.Lines -join '; '); the freeze of the " +
                "handover $operationId is not thawed; nothing was changed")
        }
        Write-Host "[revoke] the freeze record $freezeRecord is the complete freeze of the handover $operationId, without its handover record; integrity proven"
        Confirm-ByPL "revoke $($side.Generation)" "thaw $($side.Generation), frozen by the handover $operationId whose record is gone"
        Invoke-Thaw $ProdRootFull $freezeRecord $side.Generation "handover $operationId revoked (no handover record)" ([ordered]@{ handover_record = $null; integrity = 'PROVEN'; complete = $true })
        return
    }
    Write-Host "[revoke] the freeze record $freezeRecord is the incomplete freeze of the handover $operationId (no handover record was written)"
    Confirm-ByPL "revoke $($side.Generation)" "thaw $($side.Generation), frozen by the unfinished handover $operationId"
    Invoke-Thaw $ProdRootFull $freezeRecord $side.Generation "handover $operationId revoked (incomplete freeze)" ([ordered]@{ handover_record = $null; integrity = 'NOT_PROVEN'; complete = $false })
}

$script:Lock = $null
try {
    # No default root: a missing, blank or relative -ProdRoot is refused
    # here, before the lock or any filesystem access.
    $prodFull = Assert-ProdRootArgument $ProdRoot
    if (-not (Test-Path -LiteralPath $prodFull -PathType Container)) { Stop-Refused "no ProdRoot at $prodFull" }
    if ($Verify) {
        Invoke-Verify $prodFull $ReleaseLock
    } elseif ($Revoke) {
        Invoke-Revoke $prodFull
    } else {
        Invoke-Handover $prodFull
    }
    exit $EXIT_OK
} catch {
    if (Test-Refused $_) {
        [Console]::Error.WriteLine("handover: refused: $($_.Exception.Message)")
        exit $EXIT_REFUSED
    }
    [Console]::Error.WriteLine("handover: FAILED: $($_.Exception.Message)")
    exit $EXIT_FAILED
} finally {
    Exit-GenerationFreeze
    if ($script:Lock) { Remove-Item -LiteralPath $script:Lock.Path -Force -ErrorAction SilentlyContinue }
}
