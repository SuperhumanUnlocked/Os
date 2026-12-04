<#
.SYNOPSIS
    Activates a materialized release: <ProdRoot>\current -> releases\<Tag>.

.DESCRIPTION
    Re-points the junctions through the crash-safe journal
    <ProdRoot>\activation.json (journal steps, target checks, fence: README.md
    "activate, switch-back, resume").

    Holds <ProdRoot>\release.lock for its whole run (acquired, or handed over
    with -ReleaseLock). Order matters: a pending journal is finished first --
    only after its target passes the target checks and behind the fence --
    because -Tag is decided against the pointers it leaves; the fence runs
    once more immediately before the new cut-over, so nothing that started
    since the target checks is missed.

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
    With -AdoptFrom: continue an adoption past its commit point (the journal
    intent at -ProdRoot), under X's lock only: every attempt on A, its state
    root and the recorded critical paths must be denied, then #6 and #7 are
    run again and the cut-over is finished; after the journal is done, a
    missing cut-over record or an unarchived pending record is completed.

.PARAMETER AdoptFrom
    Adopt the handed-over root A (handover.ps1) into -ProdRoot X (mandatory
    in this mode), which holds releases\<Tag> and nothing else, its state
    root Y a copy of A's frozen generation and manifest files. A, A's state
    root SA, X and Y must be pairwise disjoint (physical paths). Under X's
    lock, then A's: Y's marker, generation and emptiness; X empty; A bound to
    this adoption (current <Tag> with X's commit, journal settled, handover
    record valid, freeze record unchanged, no claim or this adoption's, a
    pending record equal to what this run writes); `handover -Verify
    -ReleaseLock` of A's current tree as a direct child; preconditions and
    fence at X, no X file naming A; Y PROVEN against the freeze record and the
    manifest an exact set; a read-only access walk of A and SA. Then the PL's
    `adopt <handover_id>`, A's claim.json and X's pending.json; A's verify
    again, no process of this user reaching A or SA, the access backup of A
    and SA (X\release-ops\handover\access-backup.json, named in pending.json)
    and A's lock released; a fresh walk equal to the backup, then A and SA
    denied to this account; every attempt on them denied; #6 and #7 again;
    then the journal intent at X (the commit point), `current`, the cut-over
    record with adopted_from, the journal done, and pending.json and the
    backup archived under X\release-ops\handover\archive. No `previous`, never
    a freeze record at X. pending.json also records X and Y (target_prod_root,
    target_state_root); every later run of the adoption but -Cancel refuses
    when the present X or Y is physically another directory. A re-run is
    decided under X's lock first: a journal at X only -Resume continues; with
    a recorded access backup, A and SA denied completely continue at the
    denial checks after the PL's confirmation again, and anything less (a
    denial part-way or never started) only -Cancel ends; no recorded backup
    runs every check from the start.

.PARAMETER CheckOnly
    With -AdoptFrom: every check up to the confirmation, nothing written but
    the two locks.

.PARAMETER Cancel
    With -AdoptFrom: after the PL's `cancel <handover_id>`, the access of A and
    its state root restored from the backup (when pending.json names one) and
    proven equal to it, X's pending record and backup removed and A's claim
    archived; refused once X has a journal.

.NOTES
    Exit codes: 0 done; 1 a re-point failed (the journal keeps the step; any
    release tool started again finishes it), or an adoption's denial stopped
    part-way (only -Cancel ends it); 2 refused. Outside an adoption, and in
    one before #9, a refusal changed nothing. From #9 on (A's claim and X's
    pending record written) what the earlier steps wrote stays: the claim,
    the pending record, the access backup and any denial. The way on is a
    re-run, decided by the re-run rules above, or -Cancel; the refusals of
    #12 and the denial stopped part-way name it in their message.
#>

#Requires -Version 7.4

[CmdletBinding(DefaultParameterSetName = 'Activate')]
param(
    [Parameter(ParameterSetName = 'Activate', Mandatory = $true)]
    [Parameter(ParameterSetName = 'Adopt', Mandatory = $true)][Alias('ReleaseId')][string]$Tag,
    [Parameter(ParameterSetName = 'Activate')][string]$Commit = '',
    [Parameter(ParameterSetName = 'Activate')][string]$ReleaseLock = '',
    [Parameter(ParameterSetName = 'Resume', Mandatory = $true)][Parameter(ParameterSetName = 'Adopt')][switch]$Resume,
    [Parameter(ParameterSetName = 'Adopt', Mandatory = $true)][string]$AdoptFrom,
    [Parameter(ParameterSetName = 'Adopt')][switch]$CheckOnly,
    [Parameter(ParameterSetName = 'Adopt')][switch]$Cancel,
    [Parameter(ParameterSetName = 'Activate')][Parameter(ParameterSetName = 'Resume')]
    [Parameter(ParameterSetName = 'Adopt', Mandatory = $true)][string]$ProdRoot = 'D:\Gepetto_Prod'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'release-common.ps1')

# --------------------------------------------------------------------------- #
# Adoption of a handed-over ProdRoot (-AdoptFrom)
# --------------------------------------------------------------------------- #
#
# A is the handed-over root (handover.ps1), SA its state root, X a new root
# holding the same release tag and nothing else, Y X's state root holding a
# copy of A's frozen generation and manifest files.
#
#   A1      before any lock: A, SA, X and Y pairwise disjoint (physically).
#   #1-#9   X's lock, then A's; every check; the PL's `adopt <handover_id>`;
#           A's claim and X's pending record, each durable.
#   #10     A's verify again; no process of this user reaching A or SA; the
#           access backup of both beside the pending record, which names it
#           (path, sha256) and the critical paths; A's lock released.
#   #11     a fresh walk of A and SA equal to the backup; then both denied.
#   #12     every attempt on both roots and on the critical paths denied;
#           the process check again.
#   #13     #6 and #7 again (#7 against the pending record: A is unreadable).
#   #14     journal intent (the one commit point) -> `current` -> the cut-over
#           record naming A -> journal done -> pending record and backup
#           archived. No `previous`; never a freeze record at X.
#
# A re-run is decided under X's lock before anything else, after the present
# X and Y are held to those the pending record keeps (physically): a journal
# at X only -Resume continues (X's lock only); with a recorded access backup,
# a complete denial continues at #12 after the PL's confirmation again (X's
# lock only) and anything less only -Cancel ends; no recorded backup runs
# from #1 with every check.

$script:AdoptLocks = [System.Collections.Generic.List[object]]::new()

function Get-AbsoluteRoot([string]$Value, [string]$Name) {
    if (-not [System.IO.Path]::IsPathFullyQualified($Value)) { Stop-Refused "$Name '$Value' is not an absolute path" }
    $full = [System.IO.Path]::GetFullPath($Value).TrimEnd('\')
    if (-not (Test-Path -LiteralPath $full -PathType Container)) { Stop-Refused "no $Name at $full" }
    return $full
}

function Enter-AdoptionLock([string]$ProdRootFull, [string]$Id) {
    $held = Enter-ReleaseLock $ProdRootFull 'activate' $Id (New-AttemptId 'adopt')
    $script:AdoptLocks.Add($held)
    return $held
}

function Exit-AdoptionLock($Held) {
    Remove-Item -LiteralPath $Held.Path -Force
    [void]$script:AdoptLocks.Remove($Held)
    Write-Host "[adopt] released $($Held.Path)"
}

function Get-OnlyEntryProblem([string]$Directory, [string]$Id, [string]$What) {
    <# Why $Directory does not hold exactly one entry, the real directory $Id,
       or $null. #>
    if (-not (Test-Path -LiteralPath $Directory -PathType Container)) { return "no $What directory at $Directory" }
    $entries = @(Get-ChildItem -LiteralPath $Directory -Force)
    $names = ($entries | ForEach-Object { $_.Name }) -join ', '
    if ($entries.Count -ne 1 -or $entries[0].Name -cne $Id -or -not $entries[0].PSIsContainer -or
            ($entries[0].Attributes -band [System.IO.FileAttributes]::ReparsePoint)) {
        return "$Directory holds $(if ($names) { $names } else { 'nothing' }); expected only the directory $Id"
    }
    return $null
}

function Assert-AdoptionRootsDisjoint($Ctx) {
    <# A1, before any lock: A, SA, X and Y resolved to their physical paths
       (every reparse point on the way followed, long names) and none equal
       to, inside or around another. #>
    $roots = [ordered]@{
        "the handed-over root A ($($Ctx.A))" = $Ctx.A; "its state root SA ($($Ctx.AState))" = $Ctx.AState
        "the target root X ($($Ctx.X))" = $Ctx.X; "the state root Y ($($Ctx.Y))" = $Ctx.Y
    }
    $names = @($roots.Keys)
    $physical = @(foreach ($name in $names) { Resolve-PhysicalPath $roots[$name] })
    for ($i = 0; $i -lt $names.Count; $i++) {
        for ($j = $i + 1; $j -lt $names.Count; $j++) {
            if ((Test-PathWithin $physical[$i] $physical[$j]) -or (Test-PathWithin $physical[$j] $physical[$i])) {
                Stop-Refused ("$($names[$i]) and $($names[$j]) are not disjoint: physically $($physical[$i]) and $($physical[$j]) " +
                    "are the same directory or one lies inside the other; nothing was changed")
            }
        }
    }
    Write-Host "[adopt] A, SA, X and Y are disjoint (physically $($physical -join ', '))"
}

function Assert-AdoptionStateRoot($Ctx) {
    <# #2: Y = X's paths.data_dir: its own valid productive marker; no base
       store; under generations\ only <id>, valid and COMPLETE for X's tree.
       (Y apart from X, A and SA: A1.) #>
    $y = $Ctx.Y
    $problem = Get-ProductiveMarkerProblem $y
    if ($problem) { Stop-Refused "the state root $y of $($Ctx.X): $problem" }
    $base = @(foreach ($role in $GENERATION_ROLES) {
        $db = Join-Path (Join-Path $y $role) "$role.db"
        if ($null -ne (Get-LinkAttributes $db)) { $db }
    })
    if ($base.Count -gt 0) { Stop-Refused "the state root $y holds base stores: $($base -join ', ')" }
    $problem = Get-OnlyEntryProblem (Join-Path $y 'generations') $Ctx.Id 'generations'
    if ($problem) { Stop-Refused "the state root ${y}: $problem" }
    $problem = Get-GenerationProblem $y (Join-Path (Join-Path $Ctx.X 'releases') $Ctx.Id)
    if ($problem) { Stop-Refused "the store generation $($Ctx.Id) at $y is not valid and COMPLETE for releases\$($Ctx.Id) of $($Ctx.X): $problem" }
    Write-Host "[adopt] Y ${y}: productive marker, only generations\$($Ctx.Id), valid and COMPLETE, no base store"
}

function Assert-AdoptionTargetEmpty($Ctx) {
    <# #3: X holds the release and nothing else: no current, no previous, no
       journal, no top-level file in release-ops, no file in
       generation-frozen, under releases\ only <id>, capable and no
       rehearsal. Its own pending record and the access backup of step #10
       are tolerated (judged in #4); any other entry of release-ops\handover
       refuses. Returns X's manifest. #>
    $XFull = $Ctx.X; $Id = $Ctx.Id
    foreach ($name in 'current', 'previous') {
        $link = Join-Path $XFull $name
        if ($null -ne (Get-LinkAttributes $link)) { Stop-Refused "$link exists: the target root is not empty" }
    }
    $journal = Get-JournalPath $XFull
    if ($null -ne (Get-LinkAttributes $journal)) { Stop-Refused "the journal $journal exists: the target root is not empty" }
    $ops = Join-Path $XFull $RECEIPT_DIR
    if (Test-Path -LiteralPath $ops -PathType Container) {
        $files = @(Get-ChildItem -LiteralPath $ops -File -Force)
        if ($files.Count -gt 0) { Stop-Refused "$ops holds files ($(($files | ForEach-Object { $_.Name }) -join ', ')): the target root is not empty" }
        $frozen = Join-Path $ops $FREEZE_DIR
        if (Test-Path -LiteralPath $frozen) {
            $held = @(Get-ChildItem -LiteralPath $frozen -Recurse -File -Force)
            if ($held.Count -gt 0) { Stop-Refused "$frozen holds files ($(($held | ForEach-Object { $_.Name }) -join ', ')): the target root is not empty" }
        }
        $handover = Get-HandoverDir $XFull
        if (Test-Path -LiteralPath $handover) {
            $other = @(Get-ChildItem -LiteralPath $handover -Force | Where-Object { $_.Name -cnotin $HANDOVER_PENDING, $ADOPTION_ACCESS_BACKUP -or $_.PSIsContainer })
            if ($other.Count -gt 0) { Stop-Refused "$handover holds $(($other | ForEach-Object { $_.Name }) -join ', '): the target root is not empty" }
        }
    }
    $releases = Join-Path $XFull 'releases'
    $problem = Get-OnlyEntryProblem $releases $Id 'releases'
    if ($problem) { Stop-Refused "the target root is not empty: $problem" }
    $tree = Join-Path $releases $Id
    if (-not (Test-StoreGenerationsCapable $tree)) { Stop-Refused "releases\$Id of $XFull is not capable of store generations" }
    $manifest = Read-JsonData (Join-Path $tree $MANIFEST_NAME)
    if ($null -eq $manifest) { Stop-Refused "releases\$Id of $XFull has no readable $MANIFEST_NAME" }
    if ($manifest['rehearsal'] -ne $false) { Stop-Refused "releases\$Id of $XFull is a rehearsal (or names no rehearsal false): an adoption adopts production" }
    Write-Host "[adopt] X ${XFull}: only releases\$Id ($($manifest['commit'])), capable, no rehearsal; no current, previous, journal or freeze record"
    return $manifest
}

function Get-AdoptionBackupPath([string]$XFull) {
    return Join-Path (Get-HandoverDir $XFull) $ADOPTION_ACCESS_BACKUP
}

function Get-AdoptionArchivePath([string]$XFull, [string]$HandoverId, [string]$What) {
    return Join-Path (Join-Path (Get-HandoverDir $XFull) 'archive') "$HandoverId-$What-adopted.json"
}

function New-AdoptionRecordCore($Ctx, $Doc, [string]$FreezeText) {
    <# The pending record as this run writes it, created_at aside. #>
    return [ordered]@{
        kind = $ADOPTION_KIND; schema_version = 1; handover_id = [string]$Doc['handover_id']
        source_prod_root = $Ctx.A; source_state_root = (Get-StateRoot $Ctx.A)
        target_prod_root = $Ctx.X; target_state_root = $Ctx.Y
        generation = [string]$Doc['generation']; commit = [string]$Doc['commit']; freeze_sha256 = [string]$Doc['freeze_sha256']
        freeze_record = $FreezeText; manifest = @($Doc['manifest'])
    }
}

function Get-PhysicalRootProblem([string]$Recorded, [string]$Present) {
    <# $null when the recorded root and the present one are physically the
       same directory (Resolve-PhysicalPath: every reparse point followed),
       else why not. A path that cannot be resolved is a difference. #>
    $resolve = { param($Path) try { Resolve-PhysicalPath $Path } catch { if (-not (Test-Refused $_)) { throw }; $null } }
    $left = & $resolve $Recorded
    $right = & $resolve $Present
    if ($null -eq $left) { return "$Recorded cannot be resolved" }
    if ($null -eq $right) { return "$Present cannot be resolved" }
    if (-not (Test-SamePath $left $right)) { return "physically $left, not $right" }
    return $null
}

function Assert-AdoptionTargetBound($Ctx, $Pending) {
    <# Item 1: every run that finds a pending record of A (#4, the
       continuation, -Resume) holds the present X and Y to the target the PL
       confirmed, which the record keeps (A's claim is unreadable once A is
       denied): by physical path, else a refusal. #>
    $problems = @(foreach ($pair in @(@('target_prod_root', 'X', $Ctx.X), @('target_state_root', 'Y', $Ctx.Y))) {
        $key, $label, $present = $pair
        $problem = Get-PhysicalRootProblem ([string]$Pending[$key]) $present
        if ($problem) { "$key $($Pending[$key]) is not this run's $label $present ($problem)" }
    })
    if ($problems.Count -gt 0) {
        Stop-Refused "the pending record $(Get-AdoptionRecordPath $Ctx.X) was written for another target: $($problems -join '; '); nothing was changed"
    }
}

function Get-AdoptionRecordDifferences($Pending, $Expected) {
    <# A2: every field of the present pending record against what this run
       would write; the roots by path, X and Y by physical path. (A record
       that names an access backup never reaches #4: the re-run rules in
       Invoke-AdoptionEntry decide it.) #>
    $json = { param($Value) ConvertTo-Json -InputObject $Value -Depth 8 -Compress }
    $differences = [System.Collections.Generic.List[string]]::new()
    foreach ($key in $Expected.Keys) {
        $same = if ($key -cin 'source_prod_root', 'source_state_root') {
            Test-SamePath ([string]$Pending[$key]) ([string]$Expected[$key])
        } elseif ($key -cin 'target_prod_root', 'target_state_root') {
            $null -eq (Get-PhysicalRootProblem ([string]$Pending[$key]) ([string]$Expected[$key]))
        } else {
            (& $json $Pending[$key]) -ceq (& $json $Expected[$key])
        }
        if (-not $same) { $differences.Add($key) }
    }
    return $differences.ToArray()
}

function Assert-AdoptionSource($Ctx, $XManifest) {
    <# #4: A is bound to this adoption: current = <id> with X's commit, its
       journal settled, its handover record valid and naming the present
       state, the freeze record's sha256 the recorded one, no claim or one
       naming this X and Y (physically). X's pending record, if present,
       equals in every field what this run would write (A2). #>
    $AFull = $Ctx.A; $XFull = $Ctx.X; $Id = $Ctx.Id
    $current = Get-ReleaseJunction $AFull 'current'
    if ($current -cne $Id) { Stop-Refused "the current release of the handed-over root $AFull is $(Format-Pointer $current), not $Id" }
    $aManifest = Read-JsonData (Join-Path (Join-Path (Join-Path $AFull 'releases') $Id) $MANIFEST_NAME)
    $aCommit = if ($null -ne $aManifest) { [string]$aManifest['commit'] } else { '' }
    if (-not $aCommit -or $aCommit -cne [string]$XManifest['commit']) {
        Stop-Refused "releases\$Id of $AFull names commit $aCommit, releases\$Id of $XFull names $($XManifest['commit'])"
    }
    $journal = Read-Journal $AFull
    if ($null -ne $journal -and $journal.step -cne 'done') {
        Stop-Refused "the activation journal $(Get-JournalPath $AFull) of the handed-over root is pending ($($journal.op) -> $($journal.target) at step $($journal.step))"
    }
    $record = Get-HandoverRecordPath $AFull
    if ($null -eq (Get-LinkAttributes $record)) { Stop-Refused "no handover record at ${record}: $AFull is not handed over" }
    $doc = Read-HandoverRecord $AFull
    $here = Assert-HandoverRecordCurrent $AFull $doc
    $id = [string]$doc['handover_id']
    $freeze = Get-FreezeRecordPath $AFull $doc['generation']
    if (-not (Test-Path -LiteralPath $freeze -PathType Leaf)) { Stop-Refused "the freeze record $freeze of the handover $id is missing" }
    $sha = Get-Sha256Hex $freeze
    if ($sha -cne $doc['freeze_sha256']) { Stop-Refused "the freeze record $freeze has sha256 $sha, the handover $id recorded $($doc['freeze_sha256'])" }
    $claim = Read-HandoverClaim $AFull
    if ($null -ne $claim -and ($claim['handover_id'] -cne $id -or $null -ne (Get-PhysicalRootProblem $claim['target_prod_root'] $XFull) -or
            $null -ne (Get-PhysicalRootProblem $claim['target_state_root'] $Ctx.Y))) {
        Stop-Refused ("the handover $id is claimed by another adoption ($(Get-HandoverClaimPath $AFull): handover $($claim['handover_id']), " +
            "target $($claim['target_prod_root']), state root $($claim['target_state_root'])); nothing was changed")
    }
    $pending = Read-AdoptionRecord $XFull
    if ($null -ne $pending -and ($pending['handover_id'] -cne $id -or -not (Test-SamePath $pending['source_prod_root'] $AFull))) {
        Stop-Refused ("$XFull is prepared for another adoption ($(Get-AdoptionRecordPath $XFull): handover $($pending['handover_id']) " +
            "of $($pending['source_prod_root'])); nothing was changed")
    }
    $freezeText = [System.IO.File]::ReadAllText($freeze, $script:UTF8)
    $expected = New-AdoptionRecordCore $Ctx $doc $freezeText
    if ($null -ne $pending) {
        $differences = @(Get-AdoptionRecordDifferences $pending $expected)
        if ($differences.Count -gt 0) {
            Stop-Refused "the pending record $(Get-AdoptionRecordPath $XFull) differs from what this adoption writes: $($differences -join ', '); nothing was changed"
        }
    }
    Write-Host "[adopt] A ${AFull}: handed over ($id), current $Id @ $aCommit, journal settled, freeze record $freeze unchanged$(if ($claim) { '; claimed by this adoption' })$(if ($pending) { '; pending record this adoption''s in every field' })"
    return @{ Doc = $doc; Here = $here; Freeze = $freeze; Claim = $claim; Pending = $pending; Expected = $expected }
}

function Invoke-SourceVerify([string]$AFull, [string]$Current, [string]$Token) {
    <# #5: handover -Verify of A's current tree under A's lock, run as a
       direct child of this process (the lock's pid is this process: the
       child's parent). Exit 0 required. #>
    $script = Join-Path (Join-Path (Join-Path $AFull 'releases') $Current) 'tools\release\handover.ps1'
    if (-not (Test-Path -LiteralPath $script -PathType Leaf)) { Stop-Refused "no handover tool in the current release of the handed-over root ($script)" }
    $exe = [Environment]::ProcessPath
    Write-Host "[adopt] verifying the handover with $script (direct child, A's lock)"
    $errFile = [System.IO.Path]::GetTempFileName()
    try {
        $out = & $exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $script -ProdRoot $AFull -Verify -ReleaseLock $Token 2> $errFile
        $code = $LASTEXITCODE
        $detail = (Get-Content -LiteralPath $errFile -Raw -ErrorAction SilentlyContinue)
    } finally {
        Remove-Item -LiteralPath $errFile -Force -ErrorAction SilentlyContinue
    }
    foreach ($line in @($out)) { Write-Host "  | $line" }
    if ($code -ne 0) {
        $why = if ($detail) { $detail.Trim() } else { '(no message)' }
        Stop-Refused "the handed-over root $AFull is not silent and unchanged since the handover: handover -Verify exited ${code}: $why"
    }
}

function Assert-AdoptionTargetFence($Ctx) {
    <# #6: the cut-over preconditions of releases\<id> and the fence at X (no
       current: the probes run on this tool's tree, as at a first cut-over),
       the generation at Y free; neither X's instance files nor the machine
       file X's instance names name A or A's state root. #>
    $XFull = $Ctx.X
    $script:Uv = Resolve-Tool 'uv'
    [void](Assert-CutoverPreconditions $XFull $Ctx.Id)
    Assert-CutoverFence $XFull (Get-OutgoingRoot $XFull $null) $Ctx.XLock.Token (Get-GenerationDir $Ctx.Y $Ctx.Id)
    $files = @(Get-ChildItem -LiteralPath (Join-Path $XFull 'instance') -Filter '*.json' -File -Force | ForEach-Object { $_.FullName })
    $machine = Get-MachineConfigFile $XFull
    if ($machine -and (Test-Path -LiteralPath $machine -PathType Leaf)) { $files += $machine }
    $spellings = @(foreach ($root in $Ctx.A, $Ctx.AState) { $root; $root.Replace('\', '\\'); $root.Replace('\', '/') })
    foreach ($file in $files) {
        $text = [System.IO.File]::ReadAllText($file, $script:UTF8)
        foreach ($spelling in $spellings) {
            if ($text.IndexOf($spelling, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) {
                Stop-Refused "$file names $spelling (the handed-over root or its state root): the target must not reach the source"
            }
        }
    }
    Write-Host "[adopt] no instance or machine file of X names A or its state root ($($files.Count) file(s))"
}

function Assert-AdoptionIntegrity([string]$FreezeRecord, [string]$Generation, $Manifest, [string]$YFull) {
    <# #7: Y's generation PROVEN equal to the freeze record; the manifest an
       exact set at Y. #>
    $seen = Get-FreezeComparison $FreezeRecord (Get-GenerationDir $YFull $Generation) $Generation
    if ($seen.State -cne 'PROVEN') {
        Stop-Refused "the copied generation $(Get-GenerationDir $YFull $Generation) is $($seen.State) against the freeze record ${FreezeRecord}: $($seen.Lines -join '; ')"
    }
    $differences = @(Get-ManifestDifferences $YFull $Manifest $Generation)
    if ($differences.Count -gt 0) { Stop-Refused "the handover manifest does not hold at ${YFull}: $($differences -join '; ')" }
    Write-Host "[adopt] Y holds the frozen generation $Generation (PROVEN) and the manifest as an exact set ($(@($Manifest).Count) file(s))"
}

function Assert-AdoptionIntegrityFromRecord($Ctx, $Pending) {
    <# #7 once A is denied: against the freeze record text and the manifest
       the pending record keeps; the text must still have the recorded
       sha256. #>
    $text = [string]$Pending['freeze_record']
    $sha = Get-TextSha256Hex $text
    if ($sha -cne $Pending['freeze_sha256']) {
        Stop-Refused "the freeze record kept in $(Get-AdoptionRecordPath $Ctx.X) has sha256 $sha, recorded $($Pending['freeze_sha256'])"
    }
    $copy = [System.IO.Path]::GetTempFileName()
    try {
        [System.IO.File]::WriteAllText($copy, $text, $script:UTF8)
        Assert-AdoptionIntegrity $copy ([string]$Pending['generation']) $Pending['manifest'] $Ctx.Y
    } finally {
        Remove-Item -LiteralPath $copy -Force -ErrorAction SilentlyContinue
    }
}

function Get-LinkTargetFull([string]$Path) {
    $target = (Get-Item -LiteralPath $Path -Force).LinkTarget
    if (-not $target) { return $null }
    if (-not [System.IO.Path]::IsPathRooted($target)) { $target = Join-Path ([System.IO.Path]::GetDirectoryName($Path)) $target }
    return [System.IO.Path]::GetFullPath($target).TrimEnd('\')
}

function Assert-AdoptionAccessable([string]$AFull, [string]$AState) {
    <# #7b, read-only: no item of A or A's state root owned by another
       identity (its access could not be denied and restored by this one);
       no reparse point whose target lies outside both roots (it would stay
       reachable). #>
    $problems = [System.Collections.Generic.List[string]]::new()
    foreach ($root in $AFull, $AState) {
        $walk = try { Get-AccessWalk $root } catch { Stop-Refused "the access walk of $root failed: $($_.Exception.Message)" }
        foreach ($path in $walk.Foreign) { $problems.Add("$root\$($path.Replace('/', '\')): owned by another identity") }
        foreach ($item in $walk.Items) {
            if ($item.kind -cne 'reparse') { continue }
            $full = Join-Path $root ([string]$item.path).Replace('/', '\')
            $target = try { Get-LinkTargetFull $full } catch { $null }
            if (-not $target) { $problems.Add("${full}: a reparse point with no readable target"); continue }
            if (-not (Test-PathWithin $target $AFull) -and -not (Test-PathWithin $target $AState)) {
                $problems.Add("${full}: a reparse point to $target, outside $AFull and $AState")
            }
        }
        Write-Host "[adopt] access of ${root}: $($walk.Walked) item(s) walked"
    }
    if ($problems.Count -gt 0) { Stop-Refused "the access of the handed-over root cannot be denied completely: $($problems -join '; ')" }
}

function Assert-NoSourceProcess($Ctx) {
    <# #10 and #12: no process of this user of the kinds that can reach a root
       (interpreter, shell, Caddy, Observer, tunnel client, MCP client, ssh)
       names A or SA, this run's own process tree aside; one of those kinds
       whose command line cannot be read refuses too. #>
    $found = @(Get-RootReachingProcesses @($Ctx.A, $Ctx.AState))
    if ($found.Count -gt 0) {
        $named = ($found | ForEach-Object { "$($_.Kind) $($_.Name) pid $($_.Pid) ($($_.Why))" }) -join '; '
        Stop-Refused "BLOCKED: processes may reach the handed-over root or its state root: $named; this tool never ends a process"
    }
    Write-Host "[adopt] no interpreter, shell, Caddy, Observer, tunnel client, MCP client or ssh process of this user names $($Ctx.A) or $($Ctx.AState)"
}

function Get-AdoptionBackupFile($Ctx, $Pending) {
    <# The access backup the pending record names: at its place beside the
       record, or (once #14 archived it) in the archive, with the recorded
       sha256. Anything else refuses. #>
    $named = [string]$Pending['access_backup']
    $live = Get-AdoptionBackupPath $Ctx.X
    if (-not (Test-SamePath $named $live)) { Stop-Refused "the pending record $(Get-AdoptionRecordPath $Ctx.X) names the access backup $named, not $live" }
    foreach ($candidate in $live, (Get-AdoptionArchivePath $Ctx.X ([string]$Pending['handover_id']) 'access-backup')) {
        if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) { continue }
        $sha = Get-Sha256Hex $candidate
        if ($sha -cne $Pending['access_backup_sha256']) {
            Stop-Refused "the access backup $candidate has sha256 $sha, the pending record recorded $($Pending['access_backup_sha256'])"
        }
        return $candidate
    }
    Stop-Refused "the access backup $live the pending record names is missing"
}

function Save-AdoptionAccess($Ctx) {
    <# #10, after the verify and the process check: the access backup of A and
       SA (Save-AccessState: durable, read back) beside the pending record,
       then the pending record rewritten durably with its path, sha256 and
       the critical paths, read back. (A record that names a backup never
       gets here: the re-run rules in Invoke-AdoptionEntry decide it.) A
       backup file the record does not name was left by a run that stopped
       before the rewrite: nothing was denied on it, it is written anew.
       Returns the pending record. #>
    $XFull = $Ctx.X
    $pendingPath = Get-AdoptionRecordPath $XFull
    $pending = Read-AdoptionRecord $XFull
    $path = Get-AdoptionBackupPath $XFull
    if ($pending.Contains('access_backup')) { throw "the pending record $pendingPath names an access backup at #10" }
    if ($null -ne (Get-LinkAttributes $path)) {
        Remove-Item -LiteralPath $path -Force
        Write-Host "[adopt] removed ${path}: an earlier run wrote it and stopped before recording it; nothing was denied on it"
    }
    $critical = Get-AdoptionCriticalPaths $Ctx.A $Ctx.AState ([string]$pending['generation'])
    $saved = Save-AccessState @($Ctx.A, $Ctx.AState) $path
    Write-Host "[adopt] access backup ${path}: $($saved.Walked) item(s) walked, $($saved.Recorded) recorded ($($saved.Milliseconds) ms)"
    $doc = [ordered]@{}
    foreach ($key in $pending.Keys) { $doc[$key] = $pending[$key] }
    $doc['access_backup'] = $path
    $doc['access_backup_sha256'] = Get-Sha256Hex $path
    $doc['critical_paths'] = @($critical)
    $text = ($doc | ConvertTo-Json -Depth 8) + "`n"
    Write-DurableFile $pendingPath $text -Replace
    if ([System.IO.File]::ReadAllText($pendingPath, $script:UTF8) -cne $text) { throw "the pending record $pendingPath does not read back as written" }
    $pending = Read-AdoptionRecord $XFull
    Write-Host "[adopt] pending record $pendingPath names the backup (sha256 $($pending['access_backup_sha256'])) and $(@($critical).Count) critical path(s)"
    return $pending
}

function Invoke-AdoptionDeny($Ctx, $Pending) {
    <# #11: a fresh walk of A and SA against the backup -- rules, owners and
       structure; this run's own released lock file at A is the only
       tolerated difference -- then the Deny on both roots. A difference
       refuses with nothing denied; a Deny that stops part-way fails (exit
       1) and leaves the partial denial for -Cancel. #>
    $file = Get-AdoptionBackupFile $Ctx $Pending
    $backup = Read-AccessBackup $file
    $lock = Join-Path $Ctx.A $RELEASE_LOCK_NAME
    $drift = @(Get-AccessDrift $backup -Structure -Tolerated @($lock))
    if ($drift.Count -gt 0) {
        Stop-Refused "the access of the handed-over root changed since its backup ${file}: $($drift -join '; '); nothing was denied"
    }
    Write-Host "[adopt] a fresh walk of A and SA equals the backup: rules, owners and structure (this run's released lock $lock aside)"
    try {
        $denied = @(Deny-Access $file)
    } catch {
        if (Test-Refused $_) { throw }
        throw ("the denial of $($Ctx.A) and $($Ctx.AState) stopped part-way: $($_.Exception.Message); a re-run refuses until " +
            "activate -Tag $($Ctx.Id) -ProdRoot $($Ctx.X) -AdoptFrom $($Ctx.A) -Cancel restores both from $file")
    }
    Write-Host "[adopt] denied: $($denied.Count) item(s) of $($Ctx.A) and $($Ctx.AState) carry this account's Deny"
}

function Assert-AdoptionDenied($Ctx, $Pending, [string]$Way) {
    <# #12: every attempt on both roots, every recorded item and every
       critical path the pending record keeps denied (directories listed and
       created in; files opened for read, for write, for execute); then the
       process check again. Anything else refuses; $Way names what is left. #>
    $file = Get-AdoptionBackupFile $Ctx $Pending
    $seen = Test-AccessDenied $file @() $Pending['critical_paths']
    if ($seen.State -cne 'DENIED') {
        $open = @($seen.Findings | Where-Object { $_.Outcome -cne 'denied' } | ForEach-Object { "$($_.Path) $($_.Operation): $($_.Outcome)" })
        Stop-Refused "the handed-over root is reachable ($($seen.State)): $($open -join '; '); $Way"
    }
    Write-Host "[adopt] access denied: all $(@($seen.Findings).Count) attempt(s) on A, SA and $(@($Pending['critical_paths']).Count) critical path(s)"
    Assert-NoSourceProcess $Ctx
}

function Assert-AdoptionTargetRelease($Ctx, $Pending) {
    <# X's releases\<id> still the tree the PL confirmed: its manifest names
       the commit the pending record keeps, and rehearsal false. #>
    $tree = Join-Path (Join-Path $Ctx.X 'releases') $Ctx.Id
    $manifest = Read-JsonData (Join-Path $tree $MANIFEST_NAME)
    if ($null -eq $manifest) { Stop-Refused "releases\$($Ctx.Id) of $($Ctx.X) has no readable $MANIFEST_NAME" }
    if (-not (Test-Text $manifest['commit']) -or [string]$manifest['commit'] -cne [string]$Pending['commit']) {
        Stop-Refused "releases\$($Ctx.Id) of $($Ctx.X) names commit $($manifest['commit']), the pending record $(Get-AdoptionRecordPath $Ctx.X) $($Pending['commit'])"
    }
    if ($manifest['rehearsal'] -ne $false) { Stop-Refused "releases\$($Ctx.Id) of $($Ctx.X) is a rehearsal (or names no rehearsal false): an adoption adopts production" }
}

function Assert-AdoptionRecheck($Ctx, $Pending) {
    <# #13: #6 and #7 again in full; #7 against the pending record (A is
       unreadable); #7b does not apply to a denied root. Also #2 (Y) and X's
       release bound to the pending record's commit: a continuation and
       -Resume come here without #1-#4. #>
    Assert-AdoptionStateRoot $Ctx
    Assert-AdoptionTargetRelease $Ctx $Pending
    Assert-AdoptionTargetFence $Ctx
    Assert-AdoptionIntegrityFromRecord $Ctx $Pending
}

function Find-AdoptionCutoverRecord([string]$XFull, [string]$AFull, [string]$HandoverId, [string]$Id) {
    <# X's cut-over record of this adoption (adopted_from naming A and, when
       given, the handover), or $null. A record that cannot be read refuses:
       it may be this adoption's, and a second one is never written. #>
    $ops = Join-Path $XFull $RECEIPT_DIR
    if (-not (Test-Path -LiteralPath $ops -PathType Container)) { return $null }
    foreach ($file in @(Get-ChildItem -LiteralPath $ops -Filter 'cutover-*.json' -File | Sort-Object Name)) {
        $doc = Read-JsonData $file.FullName
        if ($doc -isnot [System.Collections.IDictionary]) { Stop-Refused "the cut-over record $($file.FullName) cannot be read; nothing was changed" }
        if ($doc['operation'] -cne 'activate' -or $doc['target'] -cne $Id) { continue }
        $from = $doc['adopted_from']
        if ($from -isnot [System.Collections.IDictionary] -or -not (Test-SamePath ([string]$from['prod_root']) $AFull)) { continue }
        if ($HandoverId -and $from['handover_id'] -cne $HandoverId) { continue }
        return $file.FullName
    }
    return $null
}

function Complete-AdoptionCommit($Ctx, $Pending, $Journal) {
    <# #14 after the journal intent: `current` through the first-cut-over
       branch (previous stays absent), the cut-over record with adopted_from
       (once), journal done, then the backup and the pending record moved to
       release-ops\handover\archive (the record last: it marks what is left). #>
    $XFull = $Ctx.X; $hid = [string]$Pending['handover_id']
    Complete-Journal $XFull $Journal 'current_done'
    $record = Find-AdoptionCutoverRecord $XFull $Ctx.A $hid $Ctx.Id
    if ($record) {
        Write-Host "[record] $record (already written)"
    } else {
        $recordId = New-AttemptId 'activate'
        $record = Join-Path (Join-Path $XFull $RECEIPT_DIR) "cutover-$recordId.json"
        $generation = [string]$Pending['generation']
        # Y as the PL confirmed it (the pending record; Assert-AdoptionTargetBound
        # proved the present Y physically the same).
        $y = [string]$Pending['target_state_root']
        $doc = [ordered]@{
            record_id = $recordId; operation = 'activate'; target = $Ctx.Id; old_current = $null
            adopted_from = [ordered]@{ prod_root = $Ctx.A; state_root = $Ctx.AState; handover_id = $hid; freeze_sha256 = [string]$Pending['freeze_sha256'] }
            left = $null
            target_side = [ordered]@{ generation = $generation; state_root = $y; freeze_record = $null; freeze_sha256 = $null
                                      files = @(Get-FileEntries (Get-GenerationFiles (Get-GenerationDir $y $generation) $generation)) }
            potential_data_loss = @(); answers = [ordered]@{ adopt = 'confirmed' }; outcome = 'CONFIRMED'; written_at = (Get-UtcStamp)
        }
        Write-DurableFile $record (($doc | ConvertTo-Json -Depth 8) + "`n")
        Write-Host "[record] $record (adopted from $($Ctx.A), handover $hid)"
    }
    Complete-Journal $XFull $Journal
    $archive = Join-Path (Get-HandoverDir $XFull) 'archive'
    if (-not (Test-Path -LiteralPath $archive -PathType Container)) { New-Item -ItemType Directory -Path $archive | Out-Null }
    foreach ($move in @(@((Get-AdoptionBackupPath $XFull), (Get-AdoptionArchivePath $XFull $hid 'access-backup')),
                         @((Get-AdoptionRecordPath $XFull), (Get-AdoptionArchivePath $XFull $hid 'pending')))) {
        $from, $to = $move
        if ($null -eq (Get-LinkAttributes $from)) { continue }
        [System.IO.File]::Move($from, $to, $false)
        Write-Host "[archive] $from -> $to"
    }
    Write-Host "[done] current -> releases\$($Ctx.Id) at $XFull (no previous); $($Ctx.A) and $($Ctx.AState) stay denied"
    Write-Host "ADOPTED: $XFull runs releases\$($Ctx.Id) on $($Ctx.Y), adopted from $($Ctx.A) (handover $hid)"
    Write-StartHint $XFull
}

function Invoke-AdoptionCommit($Ctx, $Pending) {
    <# #12, #13, then #14 from the journal intent: the one commit point. #>
    Assert-AdoptionDenied $Ctx $Pending "the access stays as it is; activate -Tag $($Ctx.Id) -ProdRoot $($Ctx.X) -AdoptFrom $($Ctx.A) -Cancel restores both roots from the backup"
    Assert-AdoptionRecheck $Ctx $Pending
    $journal = @{ op = 'activate'; target = $Ctx.Id; old_current = $null; step = 'intent'; started_at = (Get-UtcStamp); updated_at = '' }
    Write-Journal $Ctx.X $journal
    Write-Host "[journal] activate -> $($Ctx.Id) (old current: none): the adoption's commit point; from here only -Resume continues, nothing takes it back"
    try {
        Complete-AdoptionCommit $Ctx $Pending $journal
    } catch {
        [Console]::Error.WriteLine("activate: FAILED after the commit point: $($_.Exception.Message)")
        [Console]::Error.WriteLine("activate: the journal $(Get-JournalPath $Ctx.X) keeps the step; activate -Tag $($Ctx.Id) -ProdRoot $($Ctx.X) -AdoptFrom $($Ctx.A) -Resume finishes it")
        exit $EXIT_FAILED
    }
}

function Write-AdoptionSummary($Ctx, [string]$HandoverId) {
    Write-Host "[adopt] A (handed over): $($Ctx.A), state root $($Ctx.AState)"
    Write-Host "[adopt] X (target):      $($Ctx.X), releases\$($Ctx.Id)"
    Write-Host "[adopt] Y (state root):  $($Ctx.Y)"
    Write-Host "[adopt] handover:        $HandoverId"
}

function Invoke-Adoption($Ctx, [bool]$Check) {
    <# No denial (C4): from #1 with every check. X's lock is held. #>
    $AFull = $Ctx.A; $Id = $Ctx.Id
    $aLock = Enter-AdoptionLock $AFull $Id                                     # 1 (X's first)
    Assert-AdoptionStateRoot $Ctx                                              # 2
    $xManifest = Assert-AdoptionTargetEmpty $Ctx                               # 3
    $source = Assert-AdoptionSource $Ctx $xManifest                            # 4
    Invoke-SourceVerify $AFull $Id $aLock.Token                                # 5
    Assert-AdoptionTargetFence $Ctx                                            # 6
    Assert-AdoptionIntegrity $source.Freeze ([string]$source.Doc['generation']) $source.Doc['manifest'] $Ctx.Y   # 7
    Assert-AdoptionAccessable $AFull $Ctx.AState                               # 7b
    $handoverId = [string]$source.Doc['handover_id']
    if ($Check) {
        Write-Host "[adopt] CHECK PASSED: $AFull (handover $handoverId) can be adopted into $($Ctx.X) with state root $($Ctx.Y); nothing was written"
        return
    }
    # 8: the PL's confirmation.
    Write-AdoptionSummary $Ctx $handoverId
    Confirm-ByPL "adopt $handoverId" "adopt $AFull into $($Ctx.X): deny every access to A and its state root, then switch current at X to releases\$Id"
    # 9: A's claim, then X's pending record, each durable; a re-run keeps
    # what it already wrote (#4 proved both are this adoption's).
    $claimPath = Get-HandoverClaimPath $AFull
    if ($null -eq $source.Claim) {
        $claim = [ordered]@{ kind = $CLAIM_KIND; schema_version = 1; handover_id = $handoverId
                             target_prod_root = $Ctx.X; target_state_root = $Ctx.Y; created_at = (Get-UtcStamp) }
        Write-DurableFile $claimPath (($claim | ConvertTo-Json -Depth 4) + "`n")
        Write-Host "[adopt] claim $claimPath"
    } else {
        Write-Host "[adopt] claim $claimPath already this adoption's"
    }
    $pendingPath = Get-AdoptionRecordPath $Ctx.X
    if ($null -eq $source.Pending) {
        $pending = [ordered]@{}
        foreach ($key in $source.Expected.Keys) { $pending[$key] = $source.Expected[$key] }
        $pending['created_at'] = Get-UtcStamp
        $dir = Get-HandoverDir $Ctx.X
        if (-not (Test-Path -LiteralPath $dir -PathType Container)) { New-Item -ItemType Directory -Path $dir | Out-Null }
        Write-DurableFile $pendingPath (($pending | ConvertTo-Json -Depth 6) + "`n")
        Write-Host "[adopt] pending record $pendingPath"
    } else {
        Write-Host "[adopt] pending record $pendingPath already this adoption's"
    }
    Write-Host '[adopt] PREPARED: claim and pending record written'
    # 10: A's verify again, the process check, the access backup; A's lock released.
    Invoke-SourceVerify $AFull $Id $aLock.Token
    Assert-NoSourceProcess $Ctx
    $pending = Save-AdoptionAccess $Ctx
    Exit-AdoptionLock $aLock
    # 11: the walk against the backup, then the denial.
    Invoke-AdoptionDeny $Ctx $pending
    # 12-14
    Invoke-AdoptionCommit $Ctx $pending
}

function Invoke-AdoptionContinue($Ctx, $Pending, [bool]$Check) {
    <# A complete denial and no journal (C2): X's lock only; the PL's
       confirmation again; then #12 onwards. #>
    $hid = [string]$Pending['handover_id']
    if ($Check) {
        Stop-Refused ("-CheckOnly checks an adoption from #1, and $($Ctx.A) and $($Ctx.AState) are denied already (handover $hid): " +
            "a re-run without -CheckOnly continues at #12, -Cancel restores both; nothing was changed")
    }
    Write-Host "[adopt] $($Ctx.A) and $($Ctx.AState) are denied completely and X has no journal: the adoption continues at #12 (X's lock only)"
    # #3 again: nothing (a `current` above all) appeared at X since run 1.
    [void](Assert-AdoptionTargetEmpty $Ctx)
    Write-AdoptionSummary $Ctx $hid
    Confirm-ByPL "adopt $hid" "continue the adoption of $($Ctx.A) into $($Ctx.X): switch current at X to releases\$($Ctx.Id) (A and its state root stay denied)"
    Invoke-AdoptionCommit $Ctx $Pending
}

function Invoke-AdoptionResume($Ctx, $Journal, $Pending, [bool]$Resume, [bool]$Check) {
    <# A journal at X (C1): only -Resume continues, under X's lock only. A
       pending journal: #12 completely (A reachable in any attempt refuses),
       #13, then the rest of #14. A done journal: a missing cut-over record or
       an unarchived pending record completed after #12. #>
    $XFull = $Ctx.X
    $what = "$($Journal.op) -> $($Journal.target) at step $($Journal.step)"
    if ($null -eq $Pending) {
        $record = Find-AdoptionCutoverRecord $XFull $Ctx.A '' $Ctx.Id
        if ($Journal.step -ceq 'done' -and $record) {
            if ($Resume -and -not $Check) { Write-Host "[adopt] nothing left to finish: $XFull adopted $($Ctx.A) ($record)"; return }
            Stop-Refused "$XFull has adopted $($Ctx.A) already ($record); nothing was changed"
        }
        Stop-Refused "the journal $(Get-JournalPath $XFull) exists ($what) and no adoption of $($Ctx.A) is pending at ${XFull}: the target root is not empty; nothing was changed"
    }
    if (-not (Test-SamePath $Pending['source_prod_root'] $Ctx.A)) {
        Stop-Refused "$XFull is in the adoption of $($Pending['source_prod_root']) ($(Get-AdoptionRecordPath $XFull)), not of $($Ctx.A); nothing was changed"
    }
    if ($Check -or -not $Resume) {
        Stop-Refused ("the adoption of $($Ctx.A) into $XFull is past its commit point (the journal $(Get-JournalPath $XFull): $what): " +
            "only -Resume continues it: activate -Tag $($Ctx.Id) -ProdRoot $XFull -AdoptFrom $($Ctx.A) -Resume; nothing was changed")
    }
    if ($Journal.op -cne 'activate' -or $Journal.target -cne $Ctx.Id -or $null -ne $Journal.old_current) {
        Stop-Refused "the journal $(Get-JournalPath $XFull) ($what, old current $(Format-Pointer $Journal.old_current)) is not this adoption's first cut-over to $($Ctx.Id); it is left as it is"
    }
    if (-not $Pending.Contains('access_backup')) {
        Stop-Refused "the pending record $(Get-AdoptionRecordPath $XFull) names no access backup: no adoption reaches its journal without one; the journal is left as it is"
    }
    Write-Host "[resume] the adoption of $($Ctx.A) (handover $($Pending['handover_id'])): journal $what"
    Assert-AdoptionDenied $Ctx $Pending "-Resume continues only while both roots are unreachable; the journal and the pointers are left as they are"
    if ($Journal.step -cne 'done') {
        Assert-ResumableJournal $XFull $Journal $null
        Assert-AdoptionRecheck $Ctx $Pending
    } else {
        # A done journal: the pointers must still be what it left.
        $current = Get-ReleaseJunction $XFull 'current'
        $previous = Get-ReleaseJunction $XFull 'previous'
        if ($current -cne $Ctx.Id -or $null -ne $previous) {
            Stop-Refused ("the journal $(Get-JournalPath $XFull) is done, and current is $(Format-Pointer $current), previous $(Format-Pointer $previous) " +
                "(expected releases\$($Ctx.Id), absent); nothing was changed")
        }
    }
    Complete-AdoptionCommit $Ctx $Pending $Journal
}

function Invoke-AdoptionCancel($Ctx, $Journal, $Pending) {
    <# -Cancel (D): X's lock; refused with a journal at X (past the commit
       point nothing takes the adoption back); the PL's `cancel
       <handover_id>`; a pending record that names an access backup: its
       sha256, Restore-Access of both roots, proven equal to the backup (a
       failure refuses and keeps the record and the backup); then A's lock,
       X's pending record and backup removed, A's claim archived under a
       name unique to this adoption, A's lock released. A is handed over
       again (handover -Revoke works). From PREPARED, a complete or a
       partial denial alike. #>
    $XFull = $Ctx.X; $AFull = $Ctx.A
    $journalPath = Get-JournalPath $XFull
    if ($null -ne $Journal -or $null -ne (Get-LinkAttributes $journalPath)) {
        Stop-Refused "the journal $journalPath exists at the target root: the adoption is past its commit point and no tool takes it back; nothing was changed"
    }
    if ($null -ne $Pending -and -not (Test-SamePath $Pending['source_prod_root'] $AFull)) {
        Stop-Refused "the pending record $(Get-AdoptionRecordPath $XFull) adopts $($Pending['source_prod_root']), not $AFull; nothing was changed"
    }
    $handoverId = if ($null -ne $Pending) { [string]$Pending['handover_id'] } else {
        $claim = try { Read-HandoverClaim $AFull } catch { if (Test-Refused $_) { throw }; Stop-Refused "no pending adoption at $(Get-AdoptionRecordPath $XFull) and the claim at $AFull cannot be read: $($_.Exception.Message)" }
        if ($null -ne $claim) { [string]$claim['handover_id'] } else { '' }
    }
    if (-not $handoverId) { Stop-Refused "no pending adoption at $(Get-AdoptionRecordPath $XFull) and no claim at $(Get-HandoverClaimPath $AFull): nothing to cancel" }
    $restore = $null -ne $Pending -and $Pending.Contains('access_backup')
    if ($null -eq $Pending -and $null -ne (Get-LinkAttributes (Get-AdoptionBackupPath $XFull))) {
        # #10 writes the backup only beside a pending record: without one,
        # nothing says whether A was denied, and the backup may be the only
        # way back. It is never removed here.
        Stop-Refused ("the access backup $(Get-AdoptionBackupPath $XFull) exists and no pending record names it: A may be denied; " +
            "Restore-Access of that file restores A and its state root; nothing was changed")
    }
    Write-Host "[cancel] adoption of $AFull (handover $handoverId) into $XFull"
    Confirm-ByPL "cancel $handoverId" "cancel the adoption of $AFull into $XFull$(if ($restore) { ', restoring the access of A and its state root from the backup' }) (the handover $handoverId stays)"
    $backup = Get-AdoptionBackupPath $XFull
    if ($restore) {
        $file = try { Get-AdoptionBackupFile $Ctx $Pending } catch {
            if (Test-Refused $_) { Stop-Refused "$($_.Exception.Message); the pending record and the backup stay" }
            throw
        }
        try {
            $restored = Restore-Access $file
        } catch {
            if (Test-Refused $_) { Stop-Refused "$($_.Exception.Message); the pending record $(Get-AdoptionRecordPath $XFull) and the backup $file stay" }
            throw
        }
        Write-Host "[cancel] access restored from ${file}: $($restored.Restored) item(s); the present state equals the backup"
    }
    $aLock = Enter-AdoptionLock $AFull $Ctx.Id
    $claim = Read-HandoverClaim $AFull
    $ours = $null -ne $claim -and $claim['handover_id'] -ceq $handoverId -and $null -eq (Get-PhysicalRootProblem $claim['target_prod_root'] $XFull)
    if ($null -ne $claim -and -not $ours) {
        Stop-Refused "the claim $(Get-HandoverClaimPath $AFull) names handover $($claim['handover_id']) for $($claim['target_prod_root']), not this adoption; nothing was changed"
    }
    $archive = $null
    if ($ours) {
        $stamp = [regex]::Replace([string]$claim['created_at'], '[^0-9A-Za-z]', '')
        $archive = Join-Path (Join-Path (Get-HandoverDir $AFull) 'archive') "$handoverId-claim-$stamp-cancelled.json"
        if ($null -ne (Get-LinkAttributes $archive)) { Stop-Refused "the archive entry $archive already exists; nothing was changed" }
    }
    if ($null -ne $Pending) {
        Remove-Item -LiteralPath (Get-AdoptionRecordPath $XFull) -Force
        Write-Host "[cancel] removed $(Get-AdoptionRecordPath $XFull)"
    }
    if ($null -ne (Get-LinkAttributes $backup)) {
        Remove-Item -LiteralPath $backup -Force
        Write-Host "[cancel] removed $backup"
    }
    if ($ours) {
        $dir = [System.IO.Path]::GetDirectoryName($archive)
        if (-not (Test-Path -LiteralPath $dir -PathType Container)) { New-Item -ItemType Directory -Path $dir | Out-Null }
        [System.IO.File]::Move((Get-HandoverClaimPath $AFull), $archive, $false)
        Write-Host "[cancel] the claim is archived as $archive"
    }
    Exit-AdoptionLock $aLock
    Write-Host "[cancel] CANCELLED: $AFull is handed over again (handover $handoverId)"
}

function Invoke-AdoptionEntry([string]$XFull, [string]$AFull, [string]$Id, [bool]$Check, [bool]$CancelIt, [bool]$Resume) {
    # A1, before any lock. SA is read from A's instance, or -- A denied --
    # from X's pending record when that names A (#4 holds it to A's), or
    # from X's cut-over record of an adoption of A that is done.
    $early = Read-AdoptionRecord $XFull
    $adopted = Find-AdoptionCutoverRecord $XFull $AFull '' $Id
    $aState = if ($null -ne $early -and (Test-SamePath $early['source_prod_root'] $AFull)) {
        [System.IO.Path]::GetFullPath([string]$early['source_state_root']).TrimEnd('\')
    } elseif ($adopted) {
        [System.IO.Path]::GetFullPath([string](Read-JsonData $adopted)['adopted_from']['state_root']).TrimEnd('\')
    } else { Get-StateRoot $AFull }
    $ctx = @{ X = $XFull; A = $AFull; AState = $aState; Y = (Get-StateRoot $XFull); Id = $Id; XLock = $null }
    Assert-AdoptionRootsDisjoint $ctx
    # The re-run rules, decided under X's lock before anything else.
    $ctx.XLock = Enter-AdoptionLock $XFull $Id
    # -Cancel asks only whether a journal exists (any journal refuses it).
    $journal = if ($CancelIt) { $null } else { Read-Journal $XFull }
    $pending = Read-AdoptionRecord $XFull
    if ($null -ne $pending -and (Test-SamePath $pending['source_prod_root'] $AFull) -and
            -not (Test-SamePath ([System.IO.Path]::GetFullPath([string]$pending['source_state_root']).TrimEnd('\')) $aState)) {
        Stop-Refused "the pending record $(Get-AdoptionRecordPath $XFull) changed while this run waited for the lock; nothing was changed"
    }
    if ($CancelIt) { Invoke-AdoptionCancel $ctx $journal $pending; return }
    $ofA = $null -ne $pending -and (Test-SamePath $pending['source_prod_root'] $AFull)
    # Item 1: the X and Y the PL confirmed (kept in the pending record) bind
    # every later run of this adoption; the cancel restores A whatever they are.
    if ($ofA) { Assert-AdoptionTargetBound $ctx $pending }
    if ($null -ne $journal) { Invoke-AdoptionResume $ctx $journal $pending $Resume $Check; return }
    if ($Resume) {
        Stop-Refused "nothing to resume at ${XFull}: there is no journal; -Resume continues an adoption past its commit point only"
    }
    if ($ofA -and $pending.Contains('access_backup')) {
        # A recorded backup: only a complete denial continues. Anything less
        # -- part-way, or never started (release trees carry the seal, so an
        # undenied A reads PARTIAL as well as OPEN) -- only -Cancel ends.
        $file = Get-AdoptionBackupFile $ctx $pending
        $seen = Test-AccessDenied $file @() $pending['critical_paths']
        $denied = @($seen.Findings | Where-Object { $_.Outcome -ceq 'denied' }).Count
        Write-Host "[adopt] access of A and SA: $($seen.State) ($denied of $(@($seen.Findings).Count) attempt(s) denied)"
        if ($seen.State -ceq 'DENIED') { Invoke-AdoptionContinue $ctx $pending $Check; return }
        Stop-Refused ("the denial of $AFull and $aState is incomplete or was never started ($($seen.State): $denied of $(@($seen.Findings).Count) attempt(s) denied): " +
            "only -Cancel ends it: activate -Tag $Id -ProdRoot $XFull -AdoptFrom $AFull -Cancel restores both from $file; nothing was changed")
    }
    Invoke-Adoption $ctx $Check
}


$lock = $null
try {
    if ($PSCmdlet.ParameterSetName -ceq 'Adopt') {
        $xFull = Get-AbsoluteRoot $ProdRoot 'ProdRoot'
        $aFull = Get-AbsoluteRoot $AdoptFrom 'AdoptFrom root'
        if (@($CheckOnly, $Cancel, $Resume | Where-Object { $_ }).Count -gt 1) { Stop-Refused '-CheckOnly, -Cancel and -Resume exclude each other' }
        if ($Tag -notmatch $SAFE_NAME) { Stop-Refused "release '$Tag' is not a safe release name ($SAFE_NAME)" }
        Assert-ToolTreeCapable
        Invoke-AdoptionEntry $xFull $aFull $Tag ([bool]$CheckOnly) ([bool]$Cancel) ([bool]$Resume)
        exit $EXIT_OK
    }
    $prodFull = [System.IO.Path]::GetFullPath($ProdRoot).TrimEnd('\')
    if (-not (Test-Path -LiteralPath $prodFull -PathType Container)) { Stop-Refused "no ProdRoot at $prodFull" }
    Assert-ToolTreeCapable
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
    $pending = Get-AdoptionRecordPath $prodFull
    if ($null -ne (Get-LinkAttributes $pending)) {
        Stop-Refused "this ProdRoot is PREPARED for an adoption ($pending): only activate -AdoptFrom continues or cancels it; nothing was changed"
    }

    $current = Get-ReleaseJunction $prodFull 'current'
    [void](Get-ReleaseJunction $prodFull 'previous')   # refuses a foreign previous
    if ($current -ceq $Tag) { Stop-Refused "release $Tag is already current" }
    # F191-11: a proven-failed release, or one no receipt lets us judge, is
    # not made current by a new cut-over (a -Resume never gets here).
    $guard = Get-CutoverTargetProblem $prodFull $Tag
    if ($guard) { Stop-Refused $guard }
    $manifest = Assert-CutoverPreconditions $prodFull $Tag
    if ($Commit -and ($manifest.tag -cne $Tag -or $manifest.commit -cne $Commit)) {
        Stop-Refused "release $Tag names $($manifest.tag) @ $($manifest.commit), expected $Tag @ $Commit"
    }
    # A capable target: its store generation is judged before the journal
    # intent and its files are held to the fence. Inside a release attempt
    # (the flow's lock token) it must be the attempt's own valid, unfrozen
    # generation; outside one (the standalone cut-over) the target must
    # have stores to return to.
    $targetGeneration = ''
    $standalone = -not $ReleaseLock
    if ($standalone) {
        $problem = Get-StandaloneTargetProblem $prodFull $Tag
        if ($problem) { Stop-Refused $problem }
    }
    if (Test-StoreGenerationsCapable (Join-Path (Join-Path $prodFull 'releases') $Tag)) {
        $targetGeneration = Get-GenerationDir (Get-StateRoot $prodFull) $Tag
        if ($ReleaseLock) {
            $problem = Get-AttemptTargetProblem $prodFull $Tag $token
            if ($problem) { Stop-Refused $problem }
            Write-Host "[target] the store generation $targetGeneration is this attempt's, valid, COMPLETE and not frozen"
        }
    }
    Assert-CutoverFence $prodFull (Get-OutgoingRoot $prodFull $null) $token $targetGeneration
    $context = if ($standalone) { Enter-StandaloneCutover $prodFull 'activate' $Tag $current } else { $null }

    try {
        Start-Cutover $prodFull 'activate' $Tag $current
    } catch {
        [Console]::Error.WriteLine("activate: FAILED during the cut-over: $($_.Exception.Message)")
        [Console]::Error.WriteLine("activate: the journal $(Get-JournalPath $prodFull) keeps the step; run any release tool again to finish it")
        exit $EXIT_FAILED
    }
    if ($context) { Complete-StandaloneCutover $context }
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
    Exit-GenerationFreeze
    if ($lock) { Remove-Item -LiteralPath $lock.Path -Force -ErrorAction SilentlyContinue }
    foreach ($held in $script:AdoptLocks) { Remove-Item -LiteralPath $held.Path -Force -ErrorAction SilentlyContinue }
}
