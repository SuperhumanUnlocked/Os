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
      generation carrying a handover operation id: thawed only; (c) a handover
      record without its freeze record: archived only. DIFFER or NOT_PROVEN
      refuses; no y/n question.

    While the handover record exists, the resume thaws (Resolve-FrozenCurrent,
    Resolve-ResumedTarget), the flow's Resolve-FreezeEnd and `release` before
    its first write refuse (release-common.ps1, release-prepare.ps1).

    PL authorization is the release tools' own: the PL types a token at the
    console, as the release flow's confirmation (anything else cancels, exit
    2, nothing changed).

.PARAMETER ProdRoot
    The production root to hand over. Mandatory: there is no default.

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
    [Parameter(Mandatory = $true)][string]$ProdRoot,
    [Parameter(ParameterSetName = 'Verify', Mandatory = $true)][switch]$Verify,
    [Parameter(ParameterSetName = 'Verify')][string]$ReleaseLock = '',
    [Parameter(ParameterSetName = 'Revoke', Mandatory = $true)][switch]$Revoke
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'release-common.ps1')

$RECORD_KEYS = 'commit,created_at,current,freeze_sha256,generation,handover_id,kind,manifest,prod_root,schema_version,state_root'
$ENTRY_KEYS = 'bytes,path,sha256'
$HEX64 = '^[0-9a-f]{64}$'
# Under the state root: what the manifest lists besides the productive marker
# and the generation's generation.json.
$MANIFEST_OPTIONAL_FILE = 'deployment_targets.yaml'
$MANIFEST_TREES = @('assessment\inputs', 'assessment\derived', 'release')

function Confirm-ByPL([string]$Token, [string]$What) {
    <# The PL types $Token at the console; anything else, an empty line or
       end of input, is a refusal before any change. #>
    [Console]::Out.Write("[confirm] type '$Token' to $What (anything else cancels): ")
    $line = [Console]::In.ReadLine()
    [Console]::Out.WriteLine()
    if ($line -cne $Token) { Stop-Refused "not confirmed with '$Token'; nothing was changed" }
}

function Get-HandoverCurrent([string]$ProdRootFull) {
    <# `current` as the handover needs it: present, capable of store
       generations, its generation valid and COMPLETE. #>
    $current = Get-ReleaseJunction $ProdRootFull 'current'
    if (-not $current) { Stop-Refused "no current release at $(Join-Path $ProdRootFull 'current'): there is nothing to hand over" }
    $state = Get-StateRoot $ProdRootFull
    $side = Get-CutoverSide $ProdRootFull $state $current
    if (-not $side.Capable) {
        Stop-Refused "the current release $current is not capable of store generations: a handover hands over a store generation"
    }
    $release = Join-Path (Join-Path $ProdRootFull 'releases') $current
    $problem = Get-GenerationProblem $state $release
    if ($problem) { Stop-Refused "the store generation of releases\$current is not valid and COMPLETE: $problem" }
    $manifest = Read-JsonData (Join-Path $release $MANIFEST_NAME)
    return @{ Current = $current; State = $state; Side = $side; Release = $release; Commit = [string]$manifest['commit'] }
}

function Get-FileEntry([string]$StateRoot, [string]$Path) {
    $relative = [System.IO.Path]::GetRelativePath($StateRoot, $Path).Replace('\', '/')
    return [ordered]@{ path = $relative; bytes = (Get-Item -LiteralPath $Path -Force).Length; sha256 = (Get-Sha256Hex $Path) }
}

function Get-HandoverManifest([string]$StateRoot, [string]$Generation) {
    <# What an adoption copies besides the frozen stores, relative to the
       state root: the productive marker, the generation's generation.json,
       deployment_targets.yaml if present, every file under assessment\inputs,
       assessment\derived and release\ if present. A reparse point refuses. #>
    $marker = Join-Path $StateRoot 'gepetto-productive-state-root.json'
    if (-not (Test-Path -LiteralPath $marker -PathType Leaf)) { Stop-Refused "no productive marker at ${marker}: the state root is not productive" }
    $paths = [System.Collections.Generic.List[string]]::new()
    $paths.Add($marker)
    $paths.Add((Join-Path (Get-GenerationDir $StateRoot $Generation) $GENERATION_RECORD))
    $optional = Join-Path $StateRoot $MANIFEST_OPTIONAL_FILE
    if (Test-Path -LiteralPath $optional -PathType Leaf) { $paths.Add($optional) }
    foreach ($tree in $MANIFEST_TREES) {
        $dir = Join-Path $StateRoot $tree
        if (-not (Test-Path -LiteralPath $dir -PathType Container)) { continue }
        if ((Get-Item -LiteralPath $dir -Force).Attributes -band [System.IO.FileAttributes]::ReparsePoint) { Stop-Refused "$dir is a reparse point" }
        foreach ($item in @(Get-ChildItem -LiteralPath $dir -Recurse -Force -ErrorAction Stop)) {
            if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) { Stop-Refused "$($item.FullName) is a reparse point" }
            if (-not $item.PSIsContainer) { $paths.Add($item.FullName) }
        }
    }
    $entries = @(foreach ($path in $paths) { Get-FileEntry $StateRoot $path })
    return @($entries | Sort-Object { $_.path } -CaseSensitive)
}

function Get-ManifestDifferences([string]$StateRoot, $Manifest) {
    return @(foreach ($entry in $Manifest) {
        $path = Join-Path $StateRoot ([string]$entry['path']).Replace('/', '\')
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { "$($entry['path']): missing"; continue }
        $bytes = (Get-Item -LiteralPath $path -Force).Length
        if ($bytes -ne [long]$entry['bytes']) { "$($entry['path']): $bytes bytes, recorded $($entry['bytes'])"; continue }
        $sha = try { Get-Sha256Hex $path } catch { $null }
        if ($null -eq $sha) { "$($entry['path']): cannot be read"; continue }
        if ($sha -cne $entry['sha256']) { "$($entry['path']): sha256 $sha, recorded $($entry['sha256'])" }
    })
}

function Read-HandoverRecord([string]$ProdRootFull) {
    <# The handover record, its shape checked; any defect is a refusal
       naming the record. #>
    $path = Get-HandoverRecordPath $ProdRootFull
    # Strings stay strings (-DateKind, PowerShell 7.5+): created_at is a
    # timestamp string, not a date to be re-rendered.
    $dates = if ((Get-Command ConvertFrom-Json).Parameters.ContainsKey('DateKind')) { @{ DateKind = 'String' } } else { @{} }
    $doc = try { [System.IO.File]::ReadAllText($path, $script:UTF8) | ConvertFrom-Json -AsHashtable @dates } catch { $null }
    $bad = { param($why) Stop-Refused "the handover record $path is not valid: $why" }
    if ($doc -isnot [System.Collections.IDictionary]) { & $bad 'unreadable or not a JSON object' }
    $keys = @($doc.Keys | Sort-Object) -join ','
    if ($keys -cne $RECORD_KEYS) { & $bad "keys $keys, expected $RECORD_KEYS" }
    if ($doc['kind'] -cne $HANDOVER_KIND) { & $bad "kind $($doc['kind'])" }
    if (($doc['schema_version'] -isnot [long] -and $doc['schema_version'] -isnot [int]) -or $doc['schema_version'] -ne 1) {
        & $bad "schema_version $($doc['schema_version']), expected 1"
    }
    foreach ($key in 'handover_id', 'prod_root', 'state_root', 'generation', 'commit', 'current', 'freeze_sha256', 'created_at') {
        if (-not (Test-Text $doc[$key])) { & $bad "$key is not a non-empty string" }
    }
    if ($doc['handover_id'] -cnotmatch $HANDOVER_ID_PATTERN) { & $bad "handover_id $($doc['handover_id'])" }
    if ($doc['freeze_sha256'] -cnotmatch $HEX64) { & $bad "freeze_sha256 $($doc['freeze_sha256'])" }
    if (-not [string]::Equals($doc['prod_root'], $ProdRootFull, [System.StringComparison]::OrdinalIgnoreCase)) {
        & $bad "it hands over $($doc['prod_root']), not $ProdRootFull"
    }
    if ($doc['manifest'] -isnot [System.Collections.IList]) { & $bad 'manifest is not a list' }
    foreach ($entry in $doc['manifest']) {
        if ($entry -isnot [System.Collections.IDictionary] -or (@($entry.Keys | Sort-Object) -join ',') -cne $ENTRY_KEYS -or
                -not (Test-Text $entry['path']) -or [System.IO.Path]::IsPathRooted([string]$entry['path']) -or
                ([string]$entry['path']).Split('/') -contains '..' -or
                ($entry['bytes'] -isnot [long] -and $entry['bytes'] -isnot [int]) -or [string]$entry['sha256'] -cnotmatch $HEX64) {
            & $bad 'a manifest entry is not {path relative to the state root, bytes, sha256}'
        }
    }
    return $doc
}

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
    $here = Get-HandoverCurrent $ProdRootFull
    foreach ($check in @(@('state_root', $here.State), @('current', $here.Current), @('generation', $here.Side.Generation), @('commit', $here.Commit))) {
        $recorded = [string]$doc[$check[0]]
        $same = if ($check[0] -ceq 'state_root') { [string]::Equals($recorded, $check[1], [System.StringComparison]::OrdinalIgnoreCase) } else { $recorded -ceq $check[1] }
        if (-not $same) { Stop-Refused "the handover record $record names $($check[0]) $recorded, the ProdRoot has $($check[1])" }
    }
    $generation = $doc['generation']
    $freezeRecord = Get-FreezeRecordPath $ProdRootFull $generation
    if (-not (Test-Path -LiteralPath $freezeRecord -PathType Leaf)) { Stop-Refused "the freeze record $freezeRecord of the handover $($doc['handover_id']) is missing" }
    $sha = Get-Sha256Hex $freezeRecord
    if ($sha -cne $doc['freeze_sha256']) { Stop-Refused "the freeze record $freezeRecord has sha256 $sha, the handover recorded $($doc['freeze_sha256'])" }
    $seen = Get-FreezeComparison $freezeRecord $here.Side.Source $generation
    if ($seen.State -cne 'PROVEN') { Stop-Refused "the frozen integrity of $generation is $($seen.State): $($seen.Lines -join '; ')" }
    Write-Host "[verify] integrity proven: every file of $generation equals its freeze record $freezeRecord"
    Assert-CutoverFence $ProdRootFull (Get-OutgoingRoot $ProdRootFull $null) $token
    $differences = @(Get-ManifestDifferences $doc['state_root'] $doc['manifest'])
    if ($differences.Count -gt 0) { Stop-Refused "the handover manifest differs: $($differences -join '; ')" }
    Write-Host "[verify] every manifest file is unchanged ($(@($doc['manifest']).Count) file(s))"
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
            $freeze['complete'] -ne $false -or $operationId -cnotmatch $HANDOVER_ID_PATTERN) {
        Stop-Refused ("no handover record at $record and no incomplete freeze record of a handover for the current generation " +
            "$($side.Generation) ($freezeRecord): nothing to revoke; nothing was changed")
    }
    Write-Host "[revoke] the freeze record $freezeRecord is the incomplete freeze of the handover $operationId (no handover record was written)"
    Confirm-ByPL "revoke $($side.Generation)" "thaw $($side.Generation), frozen by the unfinished handover $operationId"
    Invoke-Thaw $ProdRootFull $freezeRecord $side.Generation "handover $operationId revoked (incomplete freeze)" ([ordered]@{ handover_record = $null; integrity = 'NOT_PROVEN'; complete = $false })
}

$script:Lock = $null
try {
    if (-not [System.IO.Path]::IsPathFullyQualified($ProdRoot)) { Stop-Refused "ProdRoot '$ProdRoot' is not an absolute path" }
    $prodFull = [System.IO.Path]::GetFullPath($ProdRoot).TrimEnd('\')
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
