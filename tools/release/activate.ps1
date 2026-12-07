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
    since the target checks is missed. Only the authority guards come before
    this run's lock (the release flow's is held already) and that resume
    (BL-203): a rehearsal target at a root showing
    production authority, and a new production target at a root that holds
    rehearsal releases or cannot be classified (README.md "Rehearsal mode"),
    are refused there and again under the lock on the verified manifest.

    Every refusal exits 2. It leaves what it found as it was, with one
    exception: an adoption run that wrote A's claim and X's pending record
    (#9) leaves them, and any rename of #11, when a later step refuses; that
    refusal names the way on (NOTES). This tool never
    starts, stops or restarts a service: it prints the start command and
    exits.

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
    The production root. Required, absolute: there is no default root; a
    call without it is refused before anything is created or changed.

.PARAMETER Resume
    Only finish an interrupted cut-over recorded in the journal, then exit.
    With -AdoptFrom: continue an adoption past its commit point (the journal
    intent at -ProdRoot), under X's lock only: A and its state root must be
    absent and their renamed counterparts present (#12), then #6 and #7 are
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
    manifest an exact set; A' = <A>.relocated-<handover id> and SA' =
    <SA>.relocated-<handover id> absent, A and SA their own physical paths.
    Then the PL's `adopt <handover_id>`, A's claim.json and X's pending.json
    (naming A' and SA'); A's verify again, no process of this user naming A,
    SA, A' or SA', A's lock released; A renamed to A', then SA to SA'; A and SA
    absent, A' and SA' carrying this adoption's claim and handover record,
    the process check again; #6 and #7 again (#7 against the freeze record
    and manifest at A', equal to the pending record's copies); then A and SA
    still absent, the journal intent at X (the commit point), `current`, the
    cut-over record with adopted_from, the journal done, and pending.json
    archived under X\release-ops\handover\archive. No `previous`, never a
    freeze record at X. pending.json also records X and Y (target_prod_root,
    target_state_root); every later run of the adoption but -Cancel refuses
    when the present X or Y is physically another directory. A re-run is
    decided under X's lock first, from the pending record and the four paths
    A, SA, A', SA': an old path present beside its renamed counterpart
    refuses every run, -Cancel included; a journal at X only -Resume
    continues; A and SA present runs every check from the start; both renamed
    continue at #12 after the PL's confirmation again; only A renamed only
    -Cancel ends.

.PARAMETER CheckOnly
    With -AdoptFrom: every check up to the confirmation, nothing written but
    the two locks.

.PARAMETER Cancel
    With -AdoptFrom: after the PL's `cancel <handover_id>`, SA' renamed back
    to SA, then A' to A (each only if renamed and its old name absent), X's
    pending record removed and A's claim archived; refused once X has a
    journal, and while an old path exists beside its renamed counterpart.

.NOTES
    Exit codes: 0 done; 1 a re-point failed (the journal keeps the step; any
    release tool started again finishes it), or an adoption's second rename
    failed and renaming A' back failed too (only -Cancel ends it); 2 refused.
    Outside an adoption, and in one before #9, a refusal changed nothing.
    From #9 on (A's claim and X's pending record written) what the earlier
    steps wrote stays: the claim, the pending record and any rename. The way
    on is a re-run, decided by the re-run rules above, or -Cancel; a refusal
    that leaves a rename names it in its message.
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
    [Parameter(ParameterSetName = 'Adopt')][string]$ProdRoot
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
# copy of A's frozen generation and manifest files. A' and SA' are
# <A>.relocated-<handover id> and <SA>.relocated-<handover id>, beside them.
#
#   A1      before any lock: A, SA, X and Y pairwise disjoint (physically).
#   #1-#9   X's lock, then A's; every check (#7: A' and SA' absent); the PL's
#           `adopt <handover_id>`; A's claim and X's pending record (naming
#           A' and SA'), each durable.
#   #10     A's verify again; no process of this user reaching A or SA; A's
#           lock released.
#   #11     A renamed to A', then SA to SA' (a failed second rename renames
#           A' back at once).
#   #12     A and SA absent, A' and SA' carrying this adoption's claim and
#           handover record; the process check again.
#   #13     #6 and #7 again (#7 against the freeze record and manifest at A',
#           equal to the pending record's copies).
#   #14     A and SA still absent -> journal intent (the one commit point) ->
#           `current` -> the cut-over record naming A, SA, A', SA' -> journal
#           done -> pending record archived. No `previous`; never a freeze
#           record at X.
#
# A re-run is decided under X's lock before anything else, after the present
# X and Y are held to those the pending record keeps (physically), from the
# pending record and the four paths: an old path beside its renamed
# counterpart refuses every run; a journal at X only -Resume continues (X's
# lock only); A and SA present run from #1 with every check; both renamed
# continue at #12 after the PL's confirmation again (X's lock only); only A
# renamed only -Cancel ends.

$script:AdoptLocks = [System.Collections.Generic.List[object]]::new()

function Get-AbsoluteRoot([string]$Value, [string]$Name, [switch]$MayBeAbsent) {
    if (-not [System.IO.Path]::IsPathFullyQualified($Value)) { Stop-Refused "$Name '$Value' is not an absolute path" }
    $full = [System.IO.Path]::GetFullPath($Value).TrimEnd('\')
    if (-not $MayBeAbsent -and -not (Test-Path -LiteralPath $full -PathType Container)) { Stop-Refused "no $Name at $full" }
    return $full
}

function Test-Entry([string]$Path) {
    <# Whether any entry exists under $Path (a dangling junction counts). #>
    return $null -ne (Get-LinkAttributes $Path)
}

function Get-RecordedRoot($Value, [string]$What) {
    if (-not (Test-Text $Value) -or -not [System.IO.Path]::IsPathFullyQualified($Value)) { Stop-Refused "$What names no absolute path; nothing was changed" }
    return [System.IO.Path]::GetFullPath($Value).TrimEnd('\')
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
       to, inside or around another. A renamed root is held by its present
       name A' (SA'); one that exists under neither name overlaps nothing. #>
    $roots = [ordered]@{}
    foreach ($pair in @(@('the handed-over root A', $Ctx.A, $Ctx.ARel), @('its state root SA', $Ctx.AState, $Ctx.SARel))) {
        $label, $old, $renamed = $pair
        if (Test-Entry $old) { $roots["$label ($old)"] = $old }
        elseif ($renamed -and (Test-Entry $renamed)) { $roots["$label, renamed ($renamed)"] = $renamed }
    }
    $roots["the target root X ($($Ctx.X))"] = $Ctx.X
    $roots["the state root Y ($($Ctx.Y))"] = $Ctx.Y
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
    Write-Host "[adopt] $(if ($names.Count -eq 4) { 'A, SA, X and Y' } else { 'the roots' }) are disjoint (physically $($physical -join ', '))"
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
       rehearsal. Its own pending record is tolerated (judged in #4); any
       other entry of release-ops\handover refuses. Returns X's manifest. #>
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
            $other = @(Get-ChildItem -LiteralPath $handover -Force | Where-Object { $_.Name -cne $HANDOVER_PENDING -or $_.PSIsContainer })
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

function Get-AdoptionArchivePath([string]$XFull, [string]$HandoverId, [string]$What) {
    return Join-Path (Join-Path (Get-HandoverDir $XFull) 'archive') "$HandoverId-$What-adopted.json"
}

function New-AdoptionRecordCore($Ctx, $Doc, [string]$FreezeText) {
    <# The pending record as this run writes it, created_at aside. #>
    return [ordered]@{
        kind = $ADOPTION_KIND; schema_version = 1; handover_id = [string]$Doc['handover_id']
        source_prod_root = $Ctx.A; source_state_root = (Get-StateRoot $Ctx.A)
        target_prod_root = $Ctx.X; target_state_root = $Ctx.Y
        relocated_prod_root = $Ctx.ARel; relocated_state_root = $Ctx.SARel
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
       confirmed, which the record keeps: by physical path, else a
       refusal. #>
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
       would write; the roots by path, X and Y by physical path. #>
    $json = { param($Value) ConvertTo-Json -InputObject $Value -Depth 8 -Compress }
    $differences = [System.Collections.Generic.List[string]]::new()
    foreach ($key in $Expected.Keys) {
        $same = if ($key -cin 'source_prod_root', 'source_state_root', 'relocated_prod_root', 'relocated_state_root') {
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
       equals in every field what this run would write (A2). Sets A' and SA'
       from the handover id. #>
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
    $hid = [string]$doc['handover_id']
    $Ctx.ARel = "$AFull.relocated-$hid"
    $Ctx.SARel = "$($Ctx.AState).relocated-$hid"
    $freeze = Get-FreezeRecordPath $AFull $doc['generation']
    if (-not (Test-Path -LiteralPath $freeze -PathType Leaf)) { Stop-Refused "the freeze record $freeze of the handover $hid is missing" }
    $sha = Get-Sha256Hex $freeze
    if ($sha -cne $doc['freeze_sha256']) { Stop-Refused "the freeze record $freeze has sha256 $sha, the handover $hid recorded $($doc['freeze_sha256'])" }
    $claim = Read-HandoverClaim $AFull
    if ($null -ne $claim -and ($claim['handover_id'] -cne $hid -or $null -ne (Get-PhysicalRootProblem $claim['target_prod_root'] $XFull) -or
            $null -ne (Get-PhysicalRootProblem $claim['target_state_root'] $Ctx.Y))) {
        Stop-Refused ("the handover $hid is claimed by another adoption ($(Get-HandoverClaimPath $AFull): handover $($claim['handover_id']), " +
            "target $($claim['target_prod_root']), state root $($claim['target_state_root'])); nothing was changed")
    }
    $pending = Read-AdoptionRecord $XFull
    if ($null -ne $pending -and ($pending['handover_id'] -cne $hid -or -not (Test-SamePath $pending['source_prod_root'] $AFull))) {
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
    Write-Host "[adopt] A ${AFull}: handed over ($hid), current $Id @ $aCommit, journal settled, freeze record $freeze unchanged$(if ($claim) { '; claimed by this adoption' })$(if ($pending) { '; pending record this adoption''s in every field' })"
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
       file X's instance names name A or A's state root, under either
       name. #>
    $XFull = $Ctx.X
    $script:Uv = Resolve-Tool 'uv'
    [void](Assert-CutoverPreconditions $XFull $Ctx.Id)
    Assert-CutoverFence $XFull (Get-OutgoingRoot $XFull $null) $Ctx.XLock.Token (Get-GenerationDir $Ctx.Y $Ctx.Id)
    $files = @(Get-ChildItem -LiteralPath (Join-Path $XFull 'instance') -Filter '*.json' -File -Force | ForEach-Object { $_.FullName })
    $machine = Get-MachineConfigFile $XFull
    if ($machine -and (Test-Path -LiteralPath $machine -PathType Leaf)) { $files += $machine }
    $spellings = @(foreach ($root in @($Ctx.A, $Ctx.AState, $Ctx.ARel, $Ctx.SARel) | Where-Object { $_ }) {
        $root; $root.Replace('\', '\\'); $root.Replace('\', '/') })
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

function Assert-AdoptionRenameFree($Ctx) {
    <# #7, the rename's preconditions: A' and SA' do not exist (a rename
       never meets an existing name), and A and SA are each their own
       physical path (renaming a junction, or a path through one, would move
       a link and leave the tree reachable), neither around the running tool
       tree (the run would rename its own tools away). #>
    $tool = Resolve-PhysicalPath (Get-ToolRoot)
    foreach ($pair in @(@($Ctx.A, $Ctx.ARel), @($Ctx.AState, $Ctx.SARel))) {
        $root, $renamed = $pair
        if (Test-Entry $renamed) { Stop-Refused "$renamed exists: $root cannot be renamed to it; nothing was changed" }
        $physical = Resolve-PhysicalPath $root
        if (-not (Test-SamePath $physical $root)) {
            Stop-Refused "$root is physically ${physical}: renaming it would move a link and leave the tree reachable; nothing was changed"
        }
        if (Test-PathWithin $tool $physical) {
            Stop-Refused "$root holds the running tool tree ${tool}: run the adoption from a tool tree outside A and SA; nothing was changed"
        }
    }
    Write-Host "[adopt] $($Ctx.ARel) and $($Ctx.SARel) are free; A and SA are their own physical paths"
}

function Invoke-WithWay([scriptblock]$Body, [string]$Way) {
    <# $Body run; a refusal from it re-raised with $Way (what stays and the
       way on) appended, unless it names it already. #>
    try {
        & $Body
    } catch {
        if (-not (Test-Refused $_) -or $_.Exception.Message.Contains($Way)) { throw }
        Stop-Refused "$($_.Exception.Message); $Way"
    }
}

function Assert-NoSourceProcess($Ctx) {
    <# #10 and #12: no process of this user of the kinds that can reach a root
       (interpreter, shell, Caddy, Observer, tunnel client, MCP client, ssh)
       names A or SA under either name, this run's own process tree aside;
       one of those kinds whose command line cannot be read refuses too. #>
    $found = @(Get-RootReachingProcesses @(@($Ctx.A, $Ctx.AState, $Ctx.ARel, $Ctx.SARel) | Where-Object { $_ }))
    if ($found.Count -gt 0) {
        $named = ($found | ForEach-Object { "$($_.Kind) $($_.Name) pid $($_.Pid) ($($_.Why))" }) -join '; '
        Stop-Refused "BLOCKED: processes may reach the handed-over root or its state root: $named; this tool never ends a process"
    }
    Write-Host "[adopt] no interpreter, shell, Caddy, Observer, tunnel client, MCP client or ssh process of this user names $($Ctx.A), $($Ctx.AState) or their renamed names"
}

function Invoke-AdoptionRename($Ctx) {
    <# #11: A renamed to A', then SA to SA' (one rename each, beside the
       original, never onto an existing name: #7 proved A' and SA' absent).
       A failed rename refuses naming the root; when the second fails, A' is
       renamed back at once (failing that too: exit 1, both paths named). No
       retry; nothing else is written to either root. The order never leaves
       SA under its old name without A. #>
    $way = "activate -Tag $($Ctx.Id) -ProdRoot $($Ctx.X) -AdoptFrom $($Ctx.A) -Cancel"
    try {
        [System.IO.Directory]::Move($Ctx.A, $Ctx.ARel)
    } catch {
        Stop-Refused ("the handed-over root $($Ctx.A) cannot be renamed to $($Ctx.ARel): $($_.Exception.Message) " +
            "(for example an open handle under it, or the new name taken); nothing was renamed")
    }
    Write-Host "[adopt] renamed $($Ctx.A) -> $($Ctx.ARel)"
    try {
        [System.IO.Directory]::Move($Ctx.AState, $Ctx.SARel)
    } catch {
        $why = $_.Exception.Message
        try {
            [System.IO.Directory]::Move($Ctx.ARel, $Ctx.A)
        } catch {
            throw ("the state root $($Ctx.AState) cannot be renamed to $($Ctx.SARel) ($why), and renaming $($Ctx.ARel) back to " +
                "$($Ctx.A) failed too ($($_.Exception.Message)): the handed-over root is at $($Ctx.ARel), its state root at " +
                "$($Ctx.AState); a re-run refuses, $way renames it back")
        }
        Stop-Refused ("the state root $($Ctx.AState) cannot be renamed to $($Ctx.SARel): $why (for example an open handle " +
            "under it, or the new name taken); $($Ctx.ARel) was renamed back to $($Ctx.A): nothing is renamed")
    }
    Write-Host "[adopt] renamed $($Ctx.AState) -> $($Ctx.SARel)"
}

function Assert-AdoptionRenamed($Ctx, $Pending) {
    <# #12: A and SA absent; A' and SA' present, A' carrying this adoption's
       claim (handover id; X and Y physically) and its handover record of A;
       then the process check again. Anything else refuses (the callers
       append the way on). #>
    $hid = [string]$Pending['handover_id']
    $back = @(@($Ctx.A, $Ctx.AState) | Where-Object { Test-Entry $_ })
    if ($back.Count -gt 0) { Stop-Refused "$($back -join ' and ') exist(s) again under the old name" }
    $missing = @(@($Ctx.ARel, $Ctx.SARel) | Where-Object { -not (Test-Path -LiteralPath $_ -PathType Container) })
    if ($missing.Count -gt 0) { Stop-Refused "$($missing -join ' and ') is missing (no directory)" }
    $claim = Read-HandoverClaim $Ctx.ARel
    if ($null -eq $claim -or $claim['handover_id'] -cne $hid -or $null -ne (Get-PhysicalRootProblem $claim['target_prod_root'] $Ctx.X) -or
            $null -ne (Get-PhysicalRootProblem $claim['target_state_root'] $Ctx.Y)) {
        Stop-Refused "$($Ctx.ARel) carries no claim of this adoption ($(Get-HandoverClaimPath $Ctx.ARel))"
    }
    $doc = Read-HandoverRecord $Ctx.ARel $Ctx.A
    if ($doc['handover_id'] -cne $hid) {
        Stop-Refused "the handover record $(Get-HandoverRecordPath $Ctx.ARel) names handover $($doc['handover_id']), not $hid"
    }
    Write-Host "[adopt] $($Ctx.A) and $($Ctx.AState) are absent; $($Ctx.ARel) and $($Ctx.SARel) carry this adoption's claim and handover record"
    Assert-NoSourceProcess $Ctx
    return $doc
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

function Assert-AdoptionRecheck($Ctx, $Pending, $Doc) {
    <# #13: #6 and #7 again in full; #7 against the freeze record and the
       handover manifest at A' ($Doc: #12's read), which must equal the
       copies the pending record keeps. Also #2 (Y) and X's release bound to
       the pending record's commit: a continuation and -Resume come here
       without #1-#4. #>
    Assert-AdoptionStateRoot $Ctx
    Assert-AdoptionTargetRelease $Ctx $Pending
    Assert-AdoptionTargetFence $Ctx
    $generation = [string]$Pending['generation']
    $freeze = Get-FreezeRecordPath $Ctx.ARel $generation
    if (-not (Test-Path -LiteralPath $freeze -PathType Leaf)) { Stop-Refused "the freeze record $freeze is missing" }
    $json = { param($Value) ConvertTo-Json -InputObject $Value -Depth 8 -Compress }
    $differences = @(
        if ([System.IO.File]::ReadAllText($freeze, $script:UTF8) -cne [string]$Pending['freeze_record']) { "the freeze record $freeze" }
        if ([string]$Doc['generation'] -cne $generation) { "the handover record's generation $($Doc['generation'])" }
        if ((& $json @($Doc['manifest'])) -cne (& $json @($Pending['manifest']))) { "the handover record's manifest" }
    )
    if ($differences.Count -gt 0) {
        Stop-Refused "$($differences -join ', ') at $($Ctx.ARel) differ(s) from the copy in $(Get-AdoptionRecordPath $Ctx.X)"
    }
    Assert-AdoptionIntegrity $freeze $generation $Doc['manifest'] $Ctx.Y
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
       (once), journal done, then the pending record moved to
       release-ops\handover\archive. #>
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
            adopted_from = [ordered]@{ prod_root = $Ctx.A; state_root = $Ctx.AState; relocated_prod_root = $Ctx.ARel
                                       relocated_state_root = $Ctx.SARel; handover_id = $hid; freeze_sha256 = [string]$Pending['freeze_sha256'] }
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
    $from = Get-AdoptionRecordPath $XFull
    if (Test-Entry $from) {
        $to = Get-AdoptionArchivePath $XFull $hid 'pending'
        [System.IO.File]::Move($from, $to, $false)
        Write-Host "[archive] $from -> $to"
    }
    Write-Host "[done] current -> releases\$($Ctx.Id) at $XFull (no previous); $($Ctx.A) and $($Ctx.AState) stay renamed to $($Ctx.ARel) and $($Ctx.SARel)"
    Write-Host "ADOPTED: $XFull runs releases\$($Ctx.Id) on $($Ctx.Y), adopted from $($Ctx.A) (handover $hid)"
    Write-StartHint $XFull
}

function Get-AdoptionWay($Ctx) {
    <# What a refusal after #11 and before the journal leaves, and the way on. #>
    return ("$($Ctx.A) and $($Ctx.AState) stay renamed to $($Ctx.ARel) and $($Ctx.SARel), no journal was written: a re-run " +
        "continues at #12, activate -Tag $($Ctx.Id) -ProdRoot $($Ctx.X) -AdoptFrom $($Ctx.A) -Cancel renames them back")
}

function Invoke-AdoptionCommit($Ctx, $Pending) {
    <# #12, #13, then #14 from the journal intent: the one commit point,
       written only while A and SA are absent. A refusal before it names
       the way on. #>
    Invoke-WithWay {
        $doc = Assert-AdoptionRenamed $Ctx $Pending
        Assert-AdoptionRecheck $Ctx $Pending $doc
        $back = @(@($Ctx.A, $Ctx.AState) | Where-Object { Test-Entry $_ })
        if ($back.Count -gt 0) { Stop-Refused "$($back -join ' and ') exist(s) again under the old name" }
    } (Get-AdoptionWay $Ctx)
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
    Write-Host "[adopt] renamed to:      $($Ctx.ARel), $($Ctx.SARel)"
    Write-Host "[adopt] handover:        $HandoverId"
}

function Invoke-Adoption($Ctx, [bool]$Check) {
    <# A and SA under their names: from #1 with every check. X's lock is
       held. #>
    $AFull = $Ctx.A; $Id = $Ctx.Id
    $aLock = Enter-AdoptionLock $AFull $Id                                     # 1 (X's first)
    Assert-AdoptionStateRoot $Ctx                                              # 2
    $xManifest = Assert-AdoptionTargetEmpty $Ctx                               # 3
    $source = Assert-AdoptionSource $Ctx $xManifest                            # 4
    Invoke-SourceVerify $AFull $Id $aLock.Token                                # 5
    Assert-AdoptionTargetFence $Ctx                                            # 6
    Assert-AdoptionIntegrity $source.Freeze ([string]$source.Doc['generation']) $source.Doc['manifest'] $Ctx.Y   # 7
    Assert-AdoptionRenameFree $Ctx                                             # 7
    $handoverId = [string]$source.Doc['handover_id']
    if ($Check) {
        Write-Host "[adopt] CHECK PASSED: $AFull (handover $handoverId) can be adopted into $($Ctx.X) with state root $($Ctx.Y); nothing was written"
        return
    }
    # 8: the PL's confirmation.
    Write-AdoptionSummary $Ctx $handoverId
    Confirm-ByPL "adopt $handoverId" "adopt $AFull into $($Ctx.X): rename A and its state root to $($Ctx.ARel) and $($Ctx.SARel), then switch current at X to releases\$Id"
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
    # 10: A's verify again, the process check; A's lock released.
    Invoke-SourceVerify $AFull $Id $aLock.Token
    Assert-NoSourceProcess $Ctx
    Exit-AdoptionLock $aLock
    # 11: the renames.
    Invoke-AdoptionRename $Ctx
    # 12-14
    Invoke-AdoptionCommit $Ctx (Read-AdoptionRecord $Ctx.X)
}

function Invoke-AdoptionContinue($Ctx, $Pending, [bool]$Check) {
    <# Both renamed and no journal: X's lock only; the PL's confirmation
       again; then #12 onwards. #>
    $hid = [string]$Pending['handover_id']
    if ($Check) {
        Stop-Refused ("-CheckOnly checks an adoption from #1, and $($Ctx.A) and $($Ctx.AState) are renamed already (handover $hid): " +
            "a re-run without -CheckOnly continues at #12, -Cancel renames both back; nothing was changed")
    }
    Write-Host "[adopt] $($Ctx.A) and $($Ctx.AState) are renamed and X has no journal: the adoption continues at #12 (X's lock only)"
    Invoke-WithWay {
        # #3 again: nothing (a `current` above all) appeared at X since run 1.
        [void](Assert-AdoptionTargetEmpty $Ctx)
        Write-AdoptionSummary $Ctx $hid
        Confirm-ByPL "adopt $hid" "continue the adoption of $($Ctx.A) into $($Ctx.X): switch current at X to releases\$($Ctx.Id) (A and its state root stay renamed)"
    } (Get-AdoptionWay $Ctx)
    Invoke-AdoptionCommit $Ctx $Pending
}

function Invoke-AdoptionResume($Ctx, $Journal, $Pending, [bool]$Resume, [bool]$Check) {
    <# A journal at X: only -Resume continues, under X's lock only, and only
       while A and SA are absent. A pending journal: #12, #13, then the rest
       of #14. A done journal: a missing cut-over record or an unarchived
       pending record completed after #12. #>
    $XFull = $Ctx.X
    $what = "$($Journal.op) -> $($Journal.target) at step $($Journal.step)"
    if ($null -eq $Pending) {
        $record = Find-AdoptionCutoverRecord $XFull $Ctx.A '' $Ctx.Id
        if ($Journal.step -ceq 'done' -and $record) {
            $back = @(@($Ctx.A, $Ctx.AState) | Where-Object { Test-Entry $_ })
            if ($Resume -and -not $Check -and $back.Count -gt 0) {
                Stop-Refused "$XFull has adopted $($Ctx.A) ($record), and $($back -join ' and ') exist(s) again under the old name; nothing was changed"
            }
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
    Write-Host "[resume] the adoption of $($Ctx.A) (handover $($Pending['handover_id'])): journal $what"
    $way = "-Resume continues only while A and SA are absent and A' and SA' hold them; the journal and the pointers are left as they are"
    $doc = Invoke-WithWay { Assert-AdoptionRenamed $Ctx $Pending } $way
    if ($Journal.step -cne 'done') {
        Assert-ResumableJournal $XFull $Journal $null
        Invoke-WithWay { Assert-AdoptionRecheck $Ctx $Pending $doc } $way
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

function Format-AdoptionLayout($Ctx, $Layout) {
    return (@(foreach ($pair in @(@('A', $Ctx.A), @('ARel', $Ctx.ARel), @('SA', $Ctx.AState), @('SARel', $Ctx.SARel))) {
        "$($pair[1]) $(if ($Layout[$pair[0]]) { 'present' } else { 'absent' })"
    }) -join ', ')
}

function Get-AdoptionLayout($Ctx) {
    <# Which of A, A', SA and SA' exist (any entry under the name). An old
       path present beside its renamed counterpart refuses every run, naming
       both: something re-created it, and nothing is overwritten. #>
    $layout = @{ A = (Test-Entry $Ctx.A); ARel = (Test-Entry $Ctx.ARel); SA = (Test-Entry $Ctx.AState); SARel = (Test-Entry $Ctx.SARel) }
    foreach ($pair in @(@('A', 'ARel', $Ctx.A, $Ctx.ARel), @('SA', 'SARel', $Ctx.AState, $Ctx.SARel))) {
        if ($layout[$pair[0]] -and $layout[$pair[1]]) {
            Stop-Refused ("$($pair[2]) exists beside $($pair[3]), its renamed counterpart: something re-created the old path; " +
                "no run of the adoption overwrites either; nothing was changed")
        }
    }
    return $layout
}

function Invoke-AdoptionCancel($Ctx, $Journal, $Pending, $Layout) {
    <# -Cancel: X's lock; refused with a journal at X (past the commit point
       nothing takes the adoption back) and while an old path exists beside
       its renamed counterpart (Invoke-AdoptionEntry); a claim of another
       adoption refuses before anything; the PL's `cancel <handover_id>`;
       then SA' renamed back to SA, then A' to A, each only if renamed and
       its old name absent; then A's lock, X's pending record removed, A's
       claim archived under a name unique to this adoption, A's lock
       released. A is handed over again (handover -Revoke works). Never
       overwrites. #>
    $XFull = $Ctx.X; $AFull = $Ctx.A
    $journalPath = Get-JournalPath $XFull
    if ($null -ne $Journal -or (Test-Entry $journalPath)) {
        Stop-Refused "the journal $journalPath exists at the target root: the adoption is past its commit point and no tool takes it back; nothing was changed"
    }
    if ($null -ne $Pending -and -not (Test-SamePath $Pending['source_prod_root'] $AFull)) {
        Stop-Refused "the pending record $(Get-AdoptionRecordPath $XFull) adopts $($Pending['source_prod_root']), not $AFull; nothing was changed"
    }
    # Where A and SA are now: under their names, or (a pending record of A
    # names A' and SA') renamed.
    $renames = @()
    if ($null -ne $Pending) {
        foreach ($pair in @(@('SA', 'SARel', $Ctx.AState, $Ctx.SARel), @('A', 'ARel', $AFull, $Ctx.ARel))) {
            if ($Layout[$pair[0]]) { continue }
            if (-not $Layout[$pair[1]]) { Stop-Refused "neither $($pair[2]) nor $($pair[3]) exists; nothing was changed" }
            $renames += , @($pair[3], $pair[2])
        }
    } elseif (-not (Test-Entry $AFull)) {
        Stop-Refused "no pending adoption at $(Get-AdoptionRecordPath $XFull) and no root at ${AFull}: nothing to cancel"
    }
    $aNow = if ($null -ne $Pending -and -not $Layout['A']) { $Ctx.ARel } else { $AFull }
    $claim = Invoke-WithWay { Read-HandoverClaim $aNow } 'nothing was changed'
    $handoverId = if ($null -ne $Pending) { [string]$Pending['handover_id'] } elseif ($null -ne $claim) { [string]$claim['handover_id'] } else { '' }
    if (-not $handoverId) { Stop-Refused "no pending adoption at $(Get-AdoptionRecordPath $XFull) and no claim at $(Get-HandoverClaimPath $AFull): nothing to cancel" }
    $ours = $null -ne $claim -and $claim['handover_id'] -ceq $handoverId -and $null -eq (Get-PhysicalRootProblem $claim['target_prod_root'] $XFull)
    if ($null -ne $claim -and -not $ours) {
        Stop-Refused "the claim $(Get-HandoverClaimPath $aNow) names handover $($claim['handover_id']) for $($claim['target_prod_root']), not this adoption; nothing was changed"
    }
    $name = if ($ours) { "$handoverId-claim-$([regex]::Replace([string]$claim['created_at'], '[^0-9A-Za-z]', ''))-cancelled.json" } else { '' }
    if ($ours -and (Test-Entry (Join-Path (Join-Path (Get-HandoverDir $aNow) 'archive') $name))) {
        Stop-Refused "the archive entry $(Join-Path (Join-Path (Get-HandoverDir $aNow) 'archive') $name) already exists; nothing was changed"
    }
    Write-Host "[cancel] adoption of $AFull (handover $handoverId) into $XFull"
    $what = if ($renames.Count -gt 0) { ", renaming back $(@($renames | ForEach-Object { "$($_[0]) -> $($_[1])" }) -join ' and ')" } else { '' }
    Confirm-ByPL "cancel $handoverId" "cancel the adoption of $AFull into $XFull$what (the handover $handoverId stays)"
    $done = [System.Collections.Generic.List[string]]::new()
    $way = { "$(if ($done.Count -gt 0) { "renamed back: $($done -join ', ')" } else { 'nothing was renamed back' }); the pending record stays, -Cancel again continues" }
    foreach ($rename in $renames) {
        $from, $to = $rename
        try {
            [System.IO.Directory]::Move($from, $to)
        } catch {
            Stop-Refused "$from cannot be renamed back to ${to}: $($_.Exception.Message); $(& $way)"
        }
        $done.Add("$from -> $to")
        Write-Host "[cancel] renamed $from -> $to"
    }
    $aLock = Invoke-WithWay {
        $held = Enter-AdoptionLock $AFull $Ctx.Id
        $now = Read-HandoverClaim $AFull
        if (($null -eq $now) -ne ($null -eq $claim) -or ($null -ne $now -and $now['created_at'] -cne $claim['created_at'])) {
            Stop-Refused "the claim $(Get-HandoverClaimPath $AFull) changed while this run waited"
        }
        $held
    } (& $way)
    if ($null -ne $Pending) {
        Remove-Item -LiteralPath (Get-AdoptionRecordPath $XFull) -Force
        Write-Host "[cancel] removed $(Get-AdoptionRecordPath $XFull)"
    }
    if ($ours) {
        $archive = Join-Path (Join-Path (Get-HandoverDir $AFull) 'archive') $name
        $dir = [System.IO.Path]::GetDirectoryName($archive)
        if (-not (Test-Path -LiteralPath $dir -PathType Container)) { New-Item -ItemType Directory -Path $dir | Out-Null }
        [System.IO.File]::Move((Get-HandoverClaimPath $AFull), $archive, $false)
        Write-Host "[cancel] the claim is archived as $archive"
    }
    Exit-AdoptionLock $aLock
    Write-Host "[cancel] CANCELLED: $AFull is handed over again (handover $handoverId)"
}

function Invoke-AdoptionEntry([string]$XFull, [string]$AFull, [string]$Id, [bool]$Check, [bool]$CancelIt, [bool]$Resume) {
    # A1, before any lock. SA, A' and SA' are read from X's pending record
    # when that names A, or from X's cut-over record of an adoption of A that
    # is done; otherwise SA from A's instance (A' and SA' follow at #4).
    $ctx = @{ X = $XFull; A = $AFull; AState = $null; ARel = $null; SARel = $null; Y = (Get-StateRoot $XFull); Id = $Id; XLock = $null }
    $early = Read-AdoptionRecord $XFull
    $adopted = Find-AdoptionCutoverRecord $XFull $AFull '' $Id
    $known = if ($null -ne $early -and (Test-SamePath $early['source_prod_root'] $AFull)) {
        @{ State = $early['source_state_root']; ARel = $early['relocated_prod_root']; SARel = $early['relocated_state_root']; From = Get-AdoptionRecordPath $XFull }
    } elseif ($adopted) {
        $from = (Read-JsonData $adopted)['adopted_from']
        @{ State = $from['state_root']; ARel = $from['relocated_prod_root']; SARel = $from['relocated_state_root']; From = $adopted }
    } else { $null }
    if ($null -ne $known) {
        $ctx.AState = Get-RecordedRoot $known.State "$($known.From) (source state root)"
        $ctx.ARel = Get-RecordedRoot $known.ARel "$($known.From) (relocated_prod_root)"
        $ctx.SARel = Get-RecordedRoot $known.SARel "$($known.From) (relocated_state_root)"
    } elseif (Test-Entry $AFull) {
        $ctx.AState = Get-StateRoot $AFull
    } else {
        Stop-Refused "no AdoptFrom root at $AFull and no adoption of it recorded at ${XFull}; nothing was changed"
    }
    Assert-AdoptionRootsDisjoint $ctx
    # The re-run rules, decided under X's lock before anything else.
    $ctx.XLock = Enter-AdoptionLock $XFull $Id
    # -Cancel asks only whether a journal exists (any journal refuses it).
    $journal = if ($CancelIt) { $null } else { Read-Journal $XFull }
    $pending = Read-AdoptionRecord $XFull
    $ofA = $null -ne $pending -and (Test-SamePath $pending['source_prod_root'] $AFull)
    if ($ofA -and ($null -eq $early -or -not (Test-SamePath ([string]$pending['source_state_root']) ([string]$early['source_state_root'])) -or
            -not (Test-SamePath ([string]$pending['relocated_prod_root']) ([string]$early['relocated_prod_root'])) -or
            -not (Test-SamePath ([string]$pending['relocated_state_root']) ([string]$early['relocated_state_root'])))) {
        Stop-Refused "the pending record $(Get-AdoptionRecordPath $XFull) changed while this run waited for the lock; nothing was changed"
    }
    $layout = if ($ctx.ARel) { Get-AdoptionLayout $ctx } else { $null }
    if ($CancelIt) { Invoke-AdoptionCancel $ctx $journal $pending $layout; return }
    # Item 1: the X and Y the PL confirmed (kept in the pending record) bind
    # every later run of this adoption but -Cancel.
    if ($ofA) { Assert-AdoptionTargetBound $ctx $pending }
    if ($null -ne $journal) { Invoke-AdoptionResume $ctx $journal $pending $Resume $Check; return }
    if ($Resume) {
        Stop-Refused "nothing to resume at ${XFull}: there is no journal; -Resume continues an adoption past its commit point only"
    }
    if ($ofA -and -not ($layout['A'] -and $layout['SA'])) {
        if ($layout['ARel'] -and $layout['SARel']) { Invoke-AdoptionContinue $ctx $pending $Check; return }
        Stop-Refused ("the adoption of $AFull stopped part-way through its renames ($(Format-AdoptionLayout $ctx $layout)): " +
            "only -Cancel ends it: activate -Tag $Id -ProdRoot $XFull -AdoptFrom $AFull -Cancel renames back what was renamed; nothing was changed")
    }
    if (-not (Test-Entry $AFull)) { Stop-Refused "no AdoptFrom root at ${AFull}; nothing was changed" }
    Invoke-Adoption $ctx $Check
}


$lock = $null
try {
    # No default root (BL-203): a missing, blank or relative -ProdRoot is
    # refused here, before any filesystem access.
    $prodFull = Assert-ProdRootArgument $ProdRoot
    if ($PSCmdlet.ParameterSetName -ceq 'Adopt') {
        $xFull = Get-AbsoluteRoot $prodFull 'ProdRoot'
        $aFull = Get-AbsoluteRoot $AdoptFrom 'AdoptFrom root' -MayBeAbsent
        if (@($CheckOnly, $Cancel, $Resume | Where-Object { $_ }).Count -gt 1) { Stop-Refused '-CheckOnly, -Cancel and -Resume exclude each other' }
        if ($Tag -notmatch $SAFE_NAME) { Stop-Refused "release '$Tag' is not a safe release name ($SAFE_NAME)" }
        Assert-ToolTreeCapable
        Invoke-AdoptionEntry $xFull $aFull $Tag ([bool]$CheckOnly) ([bool]$Cancel) ([bool]$Resume)
        exit $EXIT_OK
    }
    if (-not (Test-Path -LiteralPath $prodFull -PathType Container)) { Stop-Refused "no ProdRoot at $prodFull" }
    Assert-ToolTreeCapable
    if (-not $Resume -and $Tag -notmatch $SAFE_NAME) { Stop-Refused "release '$Tag' is not a safe release name ($SAFE_NAME)" }
    if ($Commit -and $Commit -cnotmatch $HEX40) { Stop-Refused "commit '$Commit' is not a full commit id" }
    # The rehearsal guard before the lock or any journal step (BL-203); it is
    # checked again, under the lock, in Assert-CutoverPreconditions.
    Assert-RehearsalAuthorityEarly $prodFull @($Tag)
    # A new production cut-over (a target whose manifest, read as data, is not
    # rehearsal: true) is refused at a root that holds rehearsal releases or
    # cannot be classified -- before this run takes the lock (the release
    # flow already holds its own) and before the implicit resume below, so a
    # pending journal stays for an explicit -Resume. The target is never its
    # own production evidence. Checked again under the lock on the verified
    # manifest. An explicit -Resume is no new cut-over and is not judged here.
    $newProduction = -not $Resume -and
        (Get-ManifestRehearsal (Join-Path (Join-Path $prodFull 'releases') $Tag)) -ne $true
    if ($newProduction) { Assert-ProductionTargetAllowed $prodFull $Tag }
    $token = $ReleaseLock
    if (-not $token) {
        $lock = Enter-ReleaseLock $prodFull 'activate' $(if ($Resume) { '' } else { $Tag })
        $token = $lock.Token
    }
    $expected = if ($Commit) { @{ Tag = $Tag; Commit = $Commit } } else { $null }
    $script:Uv = Resolve-Tool 'uv'
    # What the implicit resume finishes, for a truthful refusal under the lock.
    $before = Read-JsonRecord (Get-JournalPath $prodFull)
    $resumed = if ($null -ne $before -and $before['step'] -is [string] -and $before['step'] -cne 'done') {
        ("the interrupted $($before['op']) -> $($before['target']) was finished first, as every tool start finishes it " +
            '(the pointers, its journal and any thaw that resume makes); nothing else was changed')
    } else { 'nothing was changed' }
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
    # The production rule again, under the lock on the verified manifest, as
    # the last check before the fence and the cut-over.
    if (-not $manifest.rehearsal) { Assert-ProductionTargetAllowed $prodFull $Tag $resumed }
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
