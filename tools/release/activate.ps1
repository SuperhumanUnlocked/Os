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

.PARAMETER AdoptFrom
    Prepare the adoption of the handed-over root A (handover.ps1) into
    -ProdRoot X (mandatory in this mode), which holds releases\<Tag> and
    nothing else, its state root Y a copy of A's frozen generation and
    manifest files. Under X's lock, then A's: Y's marker, generation and
    emptiness; X empty; A bound to this adoption (current <Tag> with X's
    commit, journal settled, handover record valid, freeze record unchanged,
    no claim or this adoption's); `handover -Verify -ReleaseLock` of A's
    current tree as a direct child; preconditions and fence at X, no X file
    naming A; Y PROVEN against the freeze record and the manifest an exact
    set; a read-only access walk of A and its state root. Then the PL's
    `adopt <handover_id>`, A's claim.json and X's pending.json, and the end
    state PREPARED. Never a journal, `current`, an access change or a freeze
    record at X. -ProdRoot and -AdoptFrom must not be the same or nested.

.PARAMETER CheckOnly
    With -AdoptFrom: every check, nothing written but the two locks.

.PARAMETER Cancel
    With -AdoptFrom: X's pending record removed and A's claim archived after
    the PL's `cancel <handover_id>`; refused once X has a journal.

.NOTES
    Exit codes: 0 done; 1 a re-point failed (the journal keeps the step; any
    release tool started again finishes it); 2 refused, nothing changed.
#>

#Requires -Version 7.4

[CmdletBinding(DefaultParameterSetName = 'Activate')]
param(
    [Parameter(ParameterSetName = 'Activate', Mandatory = $true)]
    [Parameter(ParameterSetName = 'Adopt', Mandatory = $true)][Alias('ReleaseId')][string]$Tag,
    [Parameter(ParameterSetName = 'Activate')][string]$Commit = '',
    [Parameter(ParameterSetName = 'Activate')][string]$ReleaseLock = '',
    [Parameter(ParameterSetName = 'Resume', Mandatory = $true)][switch]$Resume,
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
# Adoption of a handed-over ProdRoot: prepared up to PREPARED (-AdoptFrom)
# --------------------------------------------------------------------------- #
#
# A is the handed-over root (handover.ps1), X a new root holding the same
# release tag and nothing else, Y X's state root holding a copy of A's frozen
# generation and manifest files. This build writes A's claim and X's pending
# record, nothing more: access denial, a journal and `current` at X are not
# part of it, and never a file under X\release-ops\generation-frozen.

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

function Assert-AdoptionStateRoot([string]$XFull, [string]$AFull, [string]$Id) {
    <# #2: Y = X's paths.data_dir: its own valid productive marker; outside X;
       not A's state root (nor inside it or around it); no base store; under
       generations\ only <id>, valid and COMPLETE for X's tree. #>
    $y = Get-StateRoot $XFull
    $problem = Get-ProductiveMarkerProblem $y
    if ($problem) { Stop-Refused "the state root $y of ${XFull}: $problem" }
    if (Test-PathWithin $y $XFull) { Stop-Refused "the state root $y lies inside the target root $XFull" }
    $aState = Get-StateRoot $AFull
    if ((Test-PathWithin $y $aState) -or (Test-PathWithin $aState $y)) {
        Stop-Refused "the state root $y of $XFull is (or overlaps) the state root $aState of the handed-over root $AFull"
    }
    $base = @(foreach ($role in $GENERATION_ROLES) {
        $db = Join-Path (Join-Path $y $role) "$role.db"
        if ($null -ne (Get-LinkAttributes $db)) { $db }
    })
    if ($base.Count -gt 0) { Stop-Refused "the state root $y holds base stores: $($base -join ', ')" }
    $problem = Get-OnlyEntryProblem (Join-Path $y 'generations') $Id 'generations'
    if ($problem) { Stop-Refused "the state root ${y}: $problem" }
    $problem = Get-GenerationProblem $y (Join-Path (Join-Path $XFull 'releases') $Id)
    if ($problem) { Stop-Refused "the store generation $Id at $y is not valid and COMPLETE for releases\$Id of ${XFull}: $problem" }
    Write-Host "[adopt] Y ${y}: productive marker, only generations\$Id, valid and COMPLETE, no base store"
    return @{ State = $y; AState = $aState }
}

function Assert-AdoptionTargetEmpty([string]$XFull, [string]$Id) {
    <# #3: X holds the release and nothing else: no current, no previous, no
       journal, no top-level file in release-ops, no file in
       generation-frozen, under releases\ only <id>, capable and no
       rehearsal. Its own pending record is tolerated (judged in #4); any
       other entry of release-ops\handover refuses. Returns X's manifest. #>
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

function Assert-AdoptionSource([string]$XFull, [string]$AFull, [string]$Id, [string]$YFull, $XManifest) {
    <# #4: A is bound to this adoption: current = <id> with X's commit, its
       journal settled, its handover record valid and naming the present
       state, the freeze record's sha256 the recorded one, no claim or one
       naming this X and Y. X's pending record, if present, is this
       handover's. #>
    $current = Get-ReleaseJunction $AFull 'current'
    if ($current -cne $Id) { Stop-Refused "the current release of the handed-over root $AFull is $(Format-Pointer $current), not $Id" }
    $aManifest = Read-JsonData (Join-Path (Join-Path (Join-Path $AFull 'releases') $Id) $MANIFEST_NAME)
    $aCommit = if ($null -ne $aManifest) { [string]$aManifest['commit'] } else { '' }
    if ($aCommit -cne [string]$XManifest['commit']) {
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
    if ($null -ne $claim -and ($claim['handover_id'] -cne $id -or -not (Test-SamePath $claim['target_prod_root'] $XFull) -or
            -not (Test-SamePath $claim['target_state_root'] $YFull))) {
        Stop-Refused ("the handover $id is claimed by another adoption ($(Get-HandoverClaimPath $AFull): handover $($claim['handover_id']), " +
            "target $($claim['target_prod_root']), state root $($claim['target_state_root'])); nothing was changed")
    }
    $pending = Read-AdoptionRecord $XFull
    if ($null -ne $pending -and ($pending['handover_id'] -cne $id -or -not (Test-SamePath $pending['source_prod_root'] $AFull))) {
        Stop-Refused ("$XFull is prepared for another adoption ($(Get-AdoptionRecordPath $XFull): handover $($pending['handover_id']) " +
            "of $($pending['source_prod_root'])); nothing was changed")
    }
    Write-Host "[adopt] A ${AFull}: handed over ($id), current $Id @ $aCommit, journal settled, freeze record $freeze unchanged$(if ($claim) { '; claimed by this adoption' })"
    return @{ Doc = $doc; Here = $here; Freeze = $freeze; Claim = $claim; Pending = $pending }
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

function Assert-AdoptionTargetFence([string]$XFull, [string]$AFull, [string]$AState, [string]$Id, [string]$YFull, [string]$Token) {
    <# #6: the cut-over preconditions of releases\<id> and the fence at X (no
       current: the probes run on this tool's tree, as at a first cut-over),
       the generation at Y free; neither X's instance files nor the machine
       file X's instance names name A or A's state root. #>
    $script:Uv = Resolve-Tool 'uv'
    [void](Assert-CutoverPreconditions $XFull $Id)
    Assert-CutoverFence $XFull (Get-OutgoingRoot $XFull $null) $Token (Get-GenerationDir $YFull $Id)
    $files = @(Get-ChildItem -LiteralPath (Join-Path $XFull 'instance') -Filter '*.json' -File -Force | ForEach-Object { $_.FullName })
    $machine = Get-MachineConfigFile $XFull
    if ($machine -and (Test-Path -LiteralPath $machine -PathType Leaf)) { $files += $machine }
    $spellings = @(foreach ($root in $AFull, $AState) { $root; $root.Replace('\', '\\'); $root.Replace('\', '/') })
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

function Assert-AdoptionIntegrity($Source, [string]$YFull) {
    <# #7: Y's generation PROVEN equal to A's freeze record; the manifest an
       exact set at Y. #>
    $doc = $Source.Doc
    $generation = [string]$doc['generation']
    $seen = Get-FreezeComparison $Source.Freeze (Get-GenerationDir $YFull $generation) $generation
    if ($seen.State -cne 'PROVEN') {
        Stop-Refused "the copied generation $(Get-GenerationDir $YFull $generation) is $($seen.State) against the freeze record $($Source.Freeze): $($seen.Lines -join '; ')"
    }
    $differences = @(Get-ManifestDifferences $YFull $doc['manifest'] $generation)
    if ($differences.Count -gt 0) { Stop-Refused "the handover manifest does not hold at ${YFull}: $($differences -join '; ')" }
    Write-Host "[adopt] Y holds the frozen generation $generation (PROVEN) and the manifest as an exact set ($(@($doc['manifest']).Count) file(s))"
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

function Invoke-AdoptionCancel([string]$XFull, [string]$AFull, [string]$Id) {
    <# -Cancel: X's lock; refused with a journal at X; the PL's `cancel
       <handover_id>`; A's lock; X's pending record removed; A's claim (this
       X's only) moved to release-ops\handover\archive. A is handed over
       again (handover -Revoke works). #>
    $xLock = Enter-AdoptionLock $XFull $Id
    $journal = Get-JournalPath $XFull
    if ($null -ne (Get-LinkAttributes $journal)) { Stop-Refused "the journal $journal exists at the target root: the adoption is past PREPARED and is not cancelled here; nothing was changed" }
    $pending = Read-AdoptionRecord $XFull
    if ($null -ne $pending -and -not (Test-SamePath $pending['source_prod_root'] $AFull)) {
        Stop-Refused "the pending record $(Get-AdoptionRecordPath $XFull) adopts $($pending['source_prod_root']), not $AFull; nothing was changed"
    }
    $claim = Read-HandoverClaim $AFull
    $handoverId = if ($null -ne $pending) { [string]$pending['handover_id'] } elseif ($null -ne $claim) { [string]$claim['handover_id'] } else { '' }
    if (-not $handoverId) { Stop-Refused "no pending adoption at $(Get-AdoptionRecordPath $XFull) and no claim at $(Get-HandoverClaimPath $AFull): nothing to cancel" }
    Write-Host "[cancel] adoption of $AFull (handover $handoverId) into $XFull"
    Confirm-ByPL "cancel $handoverId" "cancel the adoption of $AFull into $XFull (the handover $handoverId stays)"
    [void](Enter-AdoptionLock $AFull $Id)
    $claim = Read-HandoverClaim $AFull
    $ours = $null -ne $claim -and $claim['handover_id'] -ceq $handoverId -and (Test-SamePath $claim['target_prod_root'] $XFull)
    if ($null -ne $claim -and -not $ours) {
        Stop-Refused "the claim $(Get-HandoverClaimPath $AFull) names handover $($claim['handover_id']) for $($claim['target_prod_root']), not this adoption; nothing was changed"
    }
    $archive = Join-Path (Join-Path (Get-HandoverDir $AFull) 'archive') "$handoverId-claim-cancelled.json"
    if ($ours -and $null -ne (Get-LinkAttributes $archive)) { Stop-Refused "the archive entry $archive already exists; nothing was changed" }
    if ($null -ne $pending) {
        Remove-Item -LiteralPath (Get-AdoptionRecordPath $XFull) -Force
        Write-Host "[cancel] removed $(Get-AdoptionRecordPath $XFull)"
    }
    if ($ours) {
        $dir = [System.IO.Path]::GetDirectoryName($archive)
        if (-not (Test-Path -LiteralPath $dir -PathType Container)) { New-Item -ItemType Directory -Path $dir | Out-Null }
        [System.IO.File]::Move((Get-HandoverClaimPath $AFull), $archive, $false)
        Write-Host "[cancel] the claim is archived as $archive"
    }
    Write-Host "[cancel] CANCELLED: $AFull is handed over again (handover $handoverId)"
}

function Invoke-Adoption([string]$XFull, [string]$AFull, [string]$Id, [bool]$Check) {
    # 1: X's lock, then A's.
    $xLock = Enter-AdoptionLock $XFull $Id
    $aLock = Enter-AdoptionLock $AFull $Id
    $roots = Assert-AdoptionStateRoot $XFull $AFull $Id                       # 2
    $xManifest = Assert-AdoptionTargetEmpty $XFull $Id                        # 3
    $source = Assert-AdoptionSource $XFull $AFull $Id $roots.State $xManifest # 4
    Invoke-SourceVerify $AFull $Id $aLock.Token                               # 5
    Assert-AdoptionTargetFence $XFull $AFull $roots.AState $Id $roots.State $xLock.Token   # 6
    Assert-AdoptionIntegrity $source $roots.State                             # 7
    Assert-AdoptionAccessable $AFull $roots.AState                            # 7b
    $doc = $source.Doc
    $handoverId = [string]$doc['handover_id']
    if ($Check) {
        Write-Host "[adopt] CHECK PASSED: $AFull (handover $handoverId) can be adopted into $XFull with state root $($roots.State); nothing was written"
        return
    }
    # 8: the PL's confirmation.
    Write-Host "[adopt] A (handed over): $AFull, state root $($roots.AState)"
    Write-Host "[adopt] X (target):      $XFull, releases\$Id"
    Write-Host "[adopt] Y (state root):  $($roots.State)"
    Write-Host "[adopt] handover:        $handoverId"
    Confirm-ByPL "adopt $handoverId" "prepare the adoption of $AFull into $XFull (claims the handover; nothing is switched)"
    # 9: A's claim, then X's pending record, each durable; a re-run keeps
    # what it already wrote (#4 proved both are this adoption's).
    $claimPath = Get-HandoverClaimPath $AFull
    if ($null -eq $source.Claim) {
        $claim = [ordered]@{ kind = $CLAIM_KIND; schema_version = 1; handover_id = $handoverId
                             target_prod_root = $XFull; target_state_root = $roots.State; created_at = (Get-UtcStamp) }
        Write-DurableFile $claimPath (($claim | ConvertTo-Json -Depth 4) + "`n")
        Write-Host "[adopt] claim $claimPath"
    } else {
        Write-Host "[adopt] claim $claimPath already this adoption's"
    }
    $pendingPath = Get-AdoptionRecordPath $XFull
    if ($null -eq $source.Pending) {
        $pending = [ordered]@{
            kind = $ADOPTION_KIND; schema_version = 1; handover_id = $handoverId
            source_prod_root = $AFull; source_state_root = $roots.AState
            generation = [string]$doc['generation']; commit = [string]$doc['commit']; freeze_sha256 = [string]$doc['freeze_sha256']
            freeze_record = [System.IO.File]::ReadAllText($source.Freeze, $script:UTF8)
            manifest = @($doc['manifest']); created_at = (Get-UtcStamp)
        }
        $dir = Get-HandoverDir $XFull
        if (-not (Test-Path -LiteralPath $dir -PathType Container)) { New-Item -ItemType Directory -Path $dir | Out-Null }
        Write-DurableFile $pendingPath (($pending | ConvertTo-Json -Depth 6) + "`n")
        Write-Host "[adopt] pending record $pendingPath"
    } else {
        Write-Host "[adopt] pending record $pendingPath already this adoption's"
    }
    Write-Host 'PREPARED: authorization is not part of this build'
}


$lock = $null
try {
    if ($PSCmdlet.ParameterSetName -ceq 'Adopt') {
        $xFull = Get-AbsoluteRoot $ProdRoot 'ProdRoot'
        $aFull = Get-AbsoluteRoot $AdoptFrom 'AdoptFrom root'
        if ($CheckOnly -and $Cancel) { Stop-Refused '-CheckOnly and -Cancel exclude each other' }
        if ($Tag -notmatch $SAFE_NAME) { Stop-Refused "release '$Tag' is not a safe release name ($SAFE_NAME)" }
        if ((Test-PathWithin $xFull $aFull) -or (Test-PathWithin $aFull $xFull)) {
            Stop-Refused "the target root $xFull and the handed-over root $aFull are the same root or nested"
        }
        Assert-ToolTreeCapable
        if ($Cancel) { Invoke-AdoptionCancel $xFull $aFull $Tag } else { Invoke-Adoption $xFull $aFull $Tag ([bool]$CheckOnly) }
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
