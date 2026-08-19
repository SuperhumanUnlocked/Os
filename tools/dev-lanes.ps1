<#
.SYNOPSIS
    Fail-closed integration guard for parallel development lanes.

.DESCRIPTION
    Serialises integration through a lock shared by every worktree of one
    repository. The tool checks state and prepares a merge candidate; it never
    commits, pushes, resets, cleans, stashes, forces, or resolves conflicts.
    Commit and push lines are PRINTED for the operator to run.

    Run state lives in a discriminated control state in the git common dir,
    acquired by exclusive create and rewritten atomically thereafter; exactly one
    run is active and terminal runs are archived out of the active slot.

    States: IDLE -> INTEGRATING -> VERIFIED -> RELEASED
            INTEGRATING/VERIFIED -> ABORTED -> IDLE
    A command invoked in an illegal phase is a hard error and leaves the control
    state untouched. Every terminal path prints RESULT/EXIT_CODE/RUN_ID/
    RECEIPT_PATH.

    Prepare always creates and locks a fresh candidate-bound T3 EvidencePlan.
    Authorized batches are executed and assembled between prepare and verify.
    Verify independently validates the exact complete IntegrationBundle before
    the candidate can enter VERIFIED.

.PARAMETER Command
    status | preflight | prepare | verify | abort | release | recover <action>

.PARAMETER RepoRoot
    Worktree to act on. Default: current directory.

.PARAMETER Branch
    Lane branch. Default: the branch currently checked out in -RepoRoot.

.PARAMETER CanonicalPython
    Interpreter used for dep_surface / provenance. Default:
    <RepoRoot>\.venv\Scripts\python.exe, falling back to D:\Gepetto_Os's.

.PARAMETER EvidencePlanPath
    Destination for prepare. For verify it is optional and, when given, must
    equal the path the run recorded - the run already knows where its plan is.

.PARAMETER EvidenceBundlePath
    Transient exact T3 bundle required by verify.

.PARAMETER OutputRoot
    Payload root for a run's evidence when no explicit path is given
    (<OutputRoot>\<run-id>\evidence-plan.json). Must lie outside the worktree;
    only control data ever goes into the git common dir.

.PARAMETER ExecutionOwner
    Explicit execution-owner identity used by the live E3 catalog context.

.NOTES
    PowerShell 5.1 compatible: no ternary, no ?? operator, no && chaining.
#>

param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('status', 'preflight', 'prepare', 'verify', 'abort', 'release', 'recover')]
    [string]$Command,

    <# recover only. Deliberately not a free string: 'resume' and 'abort' are
       named in D6 but land in AP-7, and an option that is listed before it works
       is worse than one that is absent. #>
    [Parameter(Position = 1)]
    [ValidateSet('lock')]
    [string]$RecoveryAction,

    [string]$RepoRoot = '.',
    [string]$Branch,
    [string]$CanonicalPython,
    [string]$MasterRef = 'master',
    [string]$Remote = 'origin',
    [string]$EvidencePlanPath,
    [string]$EvidenceBundlePath,
    [string]$OutputRoot,
    [string]$ExecutionOwner,

    <# status only. Performs exactly one named mutation - fetch --prune <remote> -
       and is refused outright while an integration run is in flight (D10). #>
    [switch]$Fetch
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$CONTROL_SCHEMA_VERSION = 1
$CONTROL_STATE_NAME = 'gepetto-run-state.json'
$CONTROL_ARCHIVE_DIR = 'gepetto-run-archive'
$LEGACY_LOCK_NAME = 'gepetto-integration.lock'
$KIND_INTEGRATE = 'integrate'
$PHASE_IDLE = 'IDLE'
$PHASE_INTEGRATING = 'INTEGRATING'
$PHASE_VERIFIED = 'VERIFIED'
$PHASE_RELEASED = 'RELEASED'
$PHASE_ABORTED = 'ABORTED'
$PRODUCTION_T3_POLICY = 'require_full_pytest'

# --- exit codes -------------------------------------------------------------
$EXIT_OK = 0
$EXIT_BLOCKED = 1     # a precondition said no
$EXIT_ILLEGAL = 2     # wrong phase / bad invocation
$EXIT_CONFLICT = 3    # merge conflict, auto-aborted

# ============================================================================
# helpers
# ============================================================================

function Write-Step($msg) { Write-Host "[*] $msg" -ForegroundColor Cyan }
function Write-Ok($msg) { Write-Host "  [OK] $msg" -ForegroundColor Green }
function Write-Warn($msg) { Write-Host "  [WARN] $msg" -ForegroundColor Yellow }
function Write-Bad($msg) { Write-Host "  [BLOCK] $msg" -ForegroundColor Red }

function Exit-Controller {
    <#
        D8: the single terminal exit of this controller. Every command path ends
        here - PASS, refusal, or crash - so an orchestrator reads four fields
        instead of guessing from prose, and a refusal is distinguishable from a
        red run by more than an exit code nobody sees.

        Four short self-contained lines: Windows PowerShell 5.1 hard-wraps
        console output mid-phrase, so no fact may share a line with another.

        RESULT is not derived from the exit code, because the codes predate the
        contract and are unchanged by it: 1/2/3 are all refusals (BLOCKED) and an
        unexpected exception also leaves 1, which only RESULT=ERROR separates.
        FAIL is reserved for a rendered verdict and this tool renders none - it
        completes, refuses, or crashes.
    #>
    param(
        [Parameter(Mandatory = $true)][int]$Code,
        [Parameter(Mandatory = $true)]
        [ValidateSet('PASS', 'FAIL', 'BLOCKED', 'ERROR')]
        [string]$Result,
        [string]$ReceiptPath = ''
    )
    $runId = $script:InvocationRunId
    if ($script:BoundRunId) { $runId = $script:BoundRunId }
    Write-Host ''
    Write-Host "RESULT=$Result"
    Write-Host "EXIT_CODE=$Code"
    Write-Host "RUN_ID=$runId"
    Write-Host "RECEIPT_PATH=$ReceiptPath"
    exit $Code
}

function Set-BoundRunId($state) {
    <# From here on the block names the RUN, not this invocation: a run spans
       several operator commands, and correlating them is the whole point. #>
    if ($null -ne $state -and $null -ne $state.PSObject.Properties['run_id'] -and $state.run_id) {
        $script:BoundRunId = [string]$state.run_id
    }
}

function Invoke-Git {
    <# Read or write git in $script:Root, or in -At for a linked worktree.
       Returns stdout; throws on failure unless -AllowFail. Never called with a
       forbidden verb.

       -At exists because worktree-local facts (HEAD, the index, porcelain
       status) are NOT shared between worktrees: asking the primary lane about
       lane 2's dirtiness answers the wrong question. Refs are shared, so ref
       reads stay on $script:Root. #>
    param([string[]]$GitArgs, [switch]$AllowFail, [string]$At = '')
    # git reports progress on stderr ("Switched to branch ..."); with
    # ErrorActionPreference=Stop PowerShell would promote that to a terminating
    # error. Only the exit code decides success here.
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $cwd = $script:Root
        if ($At) { $cwd = $At }
        $out = & git -C $cwd @GitArgs 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    $text = ($out | Out-String)
    if ($code -ne 0 -and -not $AllowFail) {
        throw ("git " + ($GitArgs -join ' ') + " failed (exit $code): " + $text.Trim())
    }
    $script:LastGitExit = $code
    return $text.Trim()
}

function Get-CommonDir {
    <# The directory shared by every worktree of this repository. Both the
       run control state and FETCH_HEAD live here, which is why a fetch in one
       worktree is freshness evidence for all of them. #>
    $common = Invoke-Git @('rev-parse', '--git-common-dir')
    if (-not [System.IO.Path]::IsPathRooted($common)) {
        $common = Join-Path $script:Root $common
    }
    return (Resolve-Path -LiteralPath $common).Path
}

function Get-ControlStatePath {
    return (Join-Path (Get-CommonDir) $CONTROL_STATE_NAME)
}

function Get-LegacyLockPath {
    return (Join-Path (Get-CommonDir) $LEGACY_LOCK_NAME)
}

function Get-WorktreeGitDir {
    <# THIS worktree's git dir, which is where MERGE_HEAD lives. Not the common
       dir: a linked worktree's merge state sits in .git/worktrees/<name>/, so
       asking the common dir answers about the main worktree instead. #>
    $dir = Invoke-Git @('rev-parse', '--absolute-git-dir')
    return ([string]$dir).Trim()
}

function New-RunId {
    return ('run:' + [guid]::NewGuid().ToString('N'))
}

function Get-UtcStamp {
    return (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
}

function Get-OwnerIdentity {
    <# The triple D6 recovery is decided on. Start time is what separates "the
       owner is still running" from "some other process inherited its PID"; a
       PID alone has never been an identity. #>
    $started = 'unavailable'
    try {
        $started = (Get-Process -Id $PID).StartTime.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss.fffZ')
    } catch {
        $started = 'unavailable'
    }
    return [pscustomobject]@{
        pid                = $PID
        host               = [System.Net.Dns]::GetHostName()
        process_start_time = $started
    }
}

function Get-IndexStateClass {
    <# The merge/index class a pause point binds to (D5). MERGE_HEAD is the only
       durable record that a merge is open; unmerged index entries separate a
       stopped-clean merge from a conflicted one. #>
    if (-not (Test-Path -LiteralPath (Join-Path (Get-WorktreeGitDir) 'MERGE_HEAD'))) {
        return 'CLEAN'
    }
    $unmerged = Invoke-Git @('diff', '--name-only', '--diff-filter=U') -AllowFail
    if ($script:LastGitExit -eq 0 -and -not [string]::IsNullOrWhiteSpace($unmerged)) {
        return 'MERGING_CONFLICTED'
    }
    return 'MERGING'
}

function New-StateHashes([string]$targetBranch, [string]$returnBranch) {
    <# D5: everything the run depends on, read live, at the moment the run pauses.
       '' means "did not resolve" - a continuing step must be able to tell an
       absent ref from a ref that happens to match. #>
    return [pscustomobject]@{
        head          = (Get-RefSha 'HEAD')
        target_tip    = (Get-RefSha ('refs/heads/' + $targetBranch))
        return_tip    = (Get-RefSha ('refs/heads/' + $returnBranch))
        origin_master = (Get-RefSha ($Remote + '/' + $MasterRef))
        index_state   = (Get-IndexStateClass)
    }
}

function New-ControlState {
    <# The common block is exactly the seven keys of concept sec.3; everything
       else hangs off the operation_kind's own payload key. A later kind adds a
       sibling payload, it never reshapes what is above it. #>
    param(
        [string]$Kind, [string]$Phase, [string]$Lane,
        [string]$Branch, [string]$ReturnBranch, $Hashes
    )
    $now = Get-UtcStamp
    $state = [pscustomobject]@{
        schema_version = $CONTROL_SCHEMA_VERSION
        run_id         = (New-RunId)
        operation_kind = $Kind
        phase          = $Phase
        owner          = (Get-OwnerIdentity)
        state_hashes   = $Hashes
        timestamps     = [pscustomobject]@{ created = $now; updated = $now }
    }
    $payload = [pscustomobject]@{
        lane          = $Lane
        branch        = $Branch
        return_branch = $ReturnBranch
        candidate     = $null
        plan          = $null
        policy        = $null
        batches       = @()
    }
    Add-Member -InputObject $state -NotePropertyName $Kind -NotePropertyValue $payload
    return $state
}

function Get-StatePayload($state) {
    <# The discriminated half. An unknown kind yields $null, and every caller
       treats that as a refusal: a state this build cannot interpret must not be
       acted on, and guessing at its shape is how a schema stops being one. #>
    if ($null -eq $state) { return $null }
    if ($null -eq $state.PSObject.Properties['operation_kind']) { return $null }
    $kind = [string]$state.operation_kind
    if ($kind -cne $KIND_INTEGRATE) { return $null }
    if ($null -eq $state.PSObject.Properties[$kind]) { return $null }
    return $state.$kind
}

function ConvertTo-StateJson($state) {
    return ($state | ConvertTo-Json -Depth 8)
}

function New-ControlStateAcquisition($state) {
    <# Atomic acquisition (D3): CreateNew is the exclusive-create the filesystem
       itself arbitrates, so two acquirers racing on one common dir cannot both
       win. A rewrite could never do this - it would overwrite the other run's
       state and leave both processes believing they hold the lock. #>
    $payload = [System.Text.Encoding]::UTF8.GetBytes((ConvertTo-StateJson $state) + [Environment]::NewLine)
    try {
        $stream = [System.IO.File]::Open(
            $script:StatePath, [System.IO.FileMode]::CreateNew,
            [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    } catch [System.IO.IOException] {
        return $false
    }
    try {
        $stream.Write($payload, 0, $payload.Length)
        $stream.Flush($true)
    } finally {
        $stream.Dispose()
    }
    return $true
}

function Write-ControlState($state) {
    <# Atomic rewrite of an already-acquired state: write beside it, then replace
       in one filesystem operation, so a reader never sees a half-written run. #>
    $state.timestamps.updated = Get-UtcStamp
    $temporary = $script:StatePath + '.' + $PID + '.tmp'
    [System.IO.File]::WriteAllText($temporary, (ConvertTo-StateJson $state) + [Environment]::NewLine)
    if (Test-Path -LiteralPath $script:StatePath) {
        [System.IO.File]::Replace($temporary, $script:StatePath, [NullString]::Value)
    } else {
        [System.IO.File]::Move($temporary, $script:StatePath)
    }
}

function Read-ControlState {
    <# $null = no active run. A present-but-unreadable state is never treated as
       absent - that would let a corrupt file be overwritten by a fresh run - and
       never as a crash either: it is a refusal, and refusals name their cause.

       The common block is validated here, once, so every caller downstream can
       read the seven keys without re-proving they exist. #>
    if (-not (Test-Path -LiteralPath $script:StatePath)) { return $null }
    $state = $null
    try {
        $state = (Get-Content -LiteralPath $script:StatePath -Raw | ConvertFrom-Json)
    } catch {
        Write-Bad "control state is unreadable/corrupt: $script:StatePath"
        Write-Host "        $($_.Exception.Message)" -ForegroundColor Gray
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
    foreach ($key in @('schema_version', 'run_id', 'operation_kind', 'phase',
                       'owner', 'state_hashes', 'timestamps')) {
        if ($null -eq $state.PSObject.Properties[$key]) {
            Write-Bad "control state is missing the required field '$key': $script:StatePath"
            Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
        }
    }
    foreach ($key in @('pid', 'host', 'process_start_time')) {
        if ($null -eq $state.owner.PSObject.Properties[$key]) {
            Write-Bad "control state owner is missing '$key': $script:StatePath"
            Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
        }
    }
    foreach ($key in @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state')) {
        if ($null -eq $state.state_hashes.PSObject.Properties[$key]) {
            Write-Bad "control state state_hashes is missing '$key': $script:StatePath"
            Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
        }
    }
    if ([int]$state.schema_version -ne $CONTROL_SCHEMA_VERSION) {
        Write-Bad ("control state schema_version $($state.schema_version) is not understood " +
                   "by this build (expects $CONTROL_SCHEMA_VERSION): $script:StatePath")
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
    return $state
}

function Close-ControlState($state, [string]$TerminalPhase) {
    <# Terminal states leave the active slot and are archived, so the next run can
       acquire while the closed one stays readable evidence (D3). #>
    $state.phase = $TerminalPhase
    $state.timestamps.updated = Get-UtcStamp
    $archiveDir = Join-Path (Get-CommonDir) $CONTROL_ARCHIVE_DIR
    if (-not (Test-Path -LiteralPath $archiveDir)) {
        New-Item -ItemType Directory -Path $archiveDir -Force | Out-Null
    }
    $safeRun = ([string]$state.run_id) -replace '[^0-9A-Za-z._-]', '-'
    $archive = Join-Path $archiveDir ($safeRun + '.json')
    [System.IO.File]::WriteAllText($archive, (ConvertTo-StateJson $state) + [Environment]::NewLine)
    if (Test-Path -LiteralPath $script:StatePath) {
        Remove-Item -LiteralPath $script:StatePath -Force
    }
    Write-Ok "run $($state.run_id) closed $TerminalPhase and archived: $archive"
    return $archive
}

function Test-StateHashBinding($state, [string]$Continuation, [string[]]$Fields) {
    <# D5. Every continuing step re-reads git first and refuses on any drift,
       naming the ref that moved. Adoption is never an option: the proofs the run
       already recorded were taken against the recorded SHAs, so a step that
       silently re-based them would certify evidence it never checked. #>
    $recorded = $state.state_hashes
    $payload = Get-StatePayload $state
    $live = New-StateHashes ([string]$payload.branch) ([string]$payload.return_branch)
    $labels = @{
        head          = 'HEAD'
        target_tip    = ('refs/heads/' + [string]$payload.branch)
        return_tip    = ('refs/heads/' + [string]$payload.return_branch)
        origin_master = ($Remote + '/' + $MasterRef)
        index_state   = 'merge/index state'
    }
    $diverged = @()
    foreach ($field in $Fields) {
        $was = ''
        if ($null -ne $recorded.PSObject.Properties[$field]) { $was = [string]$recorded.$field }
        $now = [string]$live.$field
        if ($was -cne $now) {
            $diverged += ('{0} moved since the run recorded it ({1} -> {2})' -f $labels[$field], $was, $now)
        }
    }
    if ($diverged.Count -eq 0) {
        Write-Ok "state-hash binding holds ($($Fields -join ', '))"
        return $true
    }
    Write-Bad "state-hash binding broken - '$Continuation' refuses to continue"
    foreach ($line in $diverged) { Write-Host "        $line" -ForegroundColor Red }
    Write-Host "        Out-of-band Git is never adopted. Exits: 'abort', or 'recover lock'." -ForegroundColor Yellow
    return $false
}

function Assert-NoLegacyLock {
    <# The pre-BL-129 lock is a flat file with no run id, no owner and no state
       hashes, so no command can continue on it - and none may ignore it either,
       because an active legacy run is a real run. Named migration only. #>
    $legacy = Get-LegacyLockPath
    if (-not (Test-Path -LiteralPath $legacy)) { return }
    Write-Bad "legacy integration lock present (pre-BL-129 format): $legacy"
    Write-Host "        It carries no run id, owner or state hashes, so no command can" -ForegroundColor Yellow
    Write-Host "        continue on it and none of them will silently discard it." -ForegroundColor Yellow
    Write-Host "        Named migration: dev-lanes.ps1 recover lock -RepoRoot $script:Root" -ForegroundColor Yellow
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}

function Assert-Phase($state, [string[]]$Allowed) {
    $current = $PHASE_IDLE
    if ($null -ne $state) { $current = [string]$state.phase }
    if ($Allowed -notcontains $current) {
        Write-Bad "illegal phase: '$Command' requires $($Allowed -join '/'), current phase is '$current'"
        Write-Host "        Control state untouched: $script:StatePath" -ForegroundColor Gray
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
    if ($null -ne $state -and $null -eq (Get-StatePayload $state)) {
        Write-Bad "active run has operation_kind '$($state.operation_kind)', which this build cannot act on"
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
    return $current
}

function Get-CandidateFingerprint {
    <# Python owns the one canonical staged-index fingerprint algorithm. #>
    $py = Resolve-CanonicalPython
    if (-not (Test-Path -LiteralPath $py -PathType Leaf)) {
        Write-Bad "canonical python not found ($py) - candidate fingerprint unavailable"
        return ''
    }
    $fingerprintArgs = @(
        '-m', 'Gepetto.E3.quality.integration', 'fingerprint',
        '--repo-root', $script:Root
    )
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = @(& $py @fingerprintArgs 2>&1)
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    $lines = @(
        $out | ForEach-Object { ([string]$_).Trim() } |
            Where-Object { $_ }
    )
    if (
        $code -ne 0 -or
        $lines.Count -ne 1 -or
        $lines[0] -cnotmatch '^[0-9a-f]{64}$'
    ) {
        foreach ($line in $lines) {
            Write-Host "      $line" -ForegroundColor Gray
        }
        Write-Bad 'canonical candidate fingerprint production failed'
        return ''
    }
    return $lines[0]
}

function Test-CleanWorktree {
    $porcelain = Invoke-Git @('status', '--porcelain')
    return [string]::IsNullOrWhiteSpace($porcelain)
}

function Get-MasterOccupant {
    <# Path of any worktree that has $MasterRef checked out, else $null. #>
    $raw = Invoke-Git @('worktree', 'list', '--porcelain')
    $current = $null
    foreach ($line in ($raw -split "`n")) {
        $t = $line.Trim()
        if ($t.StartsWith('worktree ')) { $current = $t.Substring(9) }
        if ($t -eq ('branch refs/heads/' + $MasterRef)) { return $current }
    }
    return $null
}

function Resolve-CanonicalPython {
    if ($CanonicalPython) { return $CanonicalPython }
    $local = Join-Path (Join-Path (Join-Path $script:Root '.venv') 'Scripts') 'python.exe'
    if (Test-Path -LiteralPath $local) { return $local }
    return 'D:\Gepetto_Os\.venv\Scripts\python.exe'
}

function Get-CheckedOutBranch {
    $current = Invoke-Git @('symbolic-ref', '--quiet', '--short', 'HEAD') -AllowFail
    if ($script:LastGitExit -ne 0) { return '' }
    return ([string]$current).Trim()
}

function Test-LocalBranch([string]$branch) {
    if (-not $branch -or $branch -ceq $MasterRef) { return $false }
    Invoke-Git @('show-ref', '--verify', '--quiet', ('refs/heads/' + $branch)) -AllowFail | Out-Null
    return ($script:LastGitExit -eq 0)
}

function Test-HookActivation {
    $configured = Invoke-Git @('config', '--get', 'core.hooksPath') -AllowFail
    if ($script:LastGitExit -ne 0 -or ([string]$configured).Trim() -cne '.githooks') {
        Write-Bad 'master guards inactive: core.hooksPath must equal .githooks'
        return $false
    }
    foreach ($name in @('prepare-commit-msg', 'pre-push')) {
        $relative = '.githooks/' + $name
        $path = Join-Path $script:Root ('.githooks\' + $name)
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            Write-Bad "master guard missing: $relative"
            return $false
        }
        $first = @(Get-Content -LiteralPath $path -TotalCount 1 -ErrorAction SilentlyContinue)
        if ($first.Count -ne 1 -or ([string]$first[0]).Trim() -cne '#!/bin/sh') {
            Write-Bad "master guard unusable: $relative must be POSIX sh"
            return $false
        }
        $stage = Invoke-Git @('ls-files', '--stage', '--', $relative) -AllowFail
        if ($script:LastGitExit -ne 0 -or ([string]$stage) -notmatch '^100755\s') {
            Write-Bad "master guard not versioned executable: $relative"
            return $false
        }
    }
    <# D12: hooks run only in their side-effect-free self-test mode. The previous
       smoke executed real policy code, which on master + break-glass appends the
       audit log - a write out of a read-only preflight. The marker line is
       required, so a hook that ignored the mode cannot pass as activated. #>
    $hadSelfTest = Test-Path Env:\GEPETTO_HOOK_SELFTEST
    $previousSelfTest = ''
    if ($hadSelfTest) { $previousSelfTest = $env:GEPETTO_HOOK_SELFTEST }
    $env:GEPETTO_HOOK_SELFTEST = '1'
    try {
        $probes = @(
            @{ Name = 'prepare-commit-msg'
               Call = @('hook', 'run', 'prepare-commit-msg', '--', 'NUL') },
            @{ Name = 'pre-push'
               Call = @('hook', 'run', '--to-stdin=NUL', 'pre-push', '--', 'origin', $Remote) }
        )
        foreach ($probe in $probes) {
            $reported = Invoke-Git $probe.Call -AllowFail
            if ($script:LastGitExit -ne 0) {
                Write-Bad "master guard unusable: $($probe.Name) self-test failed"
                return $false
            }
            $marker = 'GEPETTO_HOOK_SELFTEST ok hook=' + $probe.Name + ' guard=refs/heads/master'
            <# Windows PowerShell surfaces git's hook output as an ErrorRecord and
               Out-String hard-wraps it at the console width, so the marker arrives
               split across lines. Whitespace is normalised before matching; the
               whole marker is still required. #>
            $flat = ([string]$reported) -replace '\s+', ' '
            if ($flat -notmatch [regex]::Escape($marker)) {
                Write-Bad "master guard unusable: $($probe.Name) reported no self-test marker"
                return $false
            }
        }
    } finally {
        if ($hadSelfTest) { $env:GEPETTO_HOOK_SELFTEST = $previousSelfTest }
        else { Remove-Item Env:\GEPETTO_HOOK_SELFTEST -ErrorAction SilentlyContinue }
    }
    Write-Ok 'master guards active (.githooks, self-test mode)'
    return $true
}

function Test-Ancestor([string]$older, [string]$newer) {
    Invoke-Git @('merge-base', '--is-ancestor', $older, $newer) -AllowFail | Out-Null
    return ($script:LastGitExit -eq 0)
}

function Get-RefSha([string]$ref) {
    <# '' means "does not resolve". Callers decide explicitly instead of letting
       an unresolvable ref fall through -AllowFail as a false verdict. #>
    $sha = Invoke-Git @('rev-parse', '--verify', '--quiet', $ref) -AllowFail
    if ($script:LastGitExit -ne 0) { return '' }
    return ([string]$sha).Trim()
}

function Test-TargetIntegrity([string]$branch) {
    <# D14. Three conditions on the INTEGRATION TARGET, proven after the fetch and
       before any further mutation. Every command here is read-only: rev-parse,
       rev-list, merge-base. The target was never tested before - the two
       Test-Ancestor call sites both measure the RETURN branch (concept 2.1). #>
    $originMaster = $Remote + '/' + $MasterRef
    $expectedUpstream = $Remote + '/' + $branch
    Write-Step "target integrity ($branch)"

    if (-not (Get-RefSha ('refs/heads/' + $branch))) {
        Write-Bad "target branch '$branch' does not resolve to a local branch"
        Write-Host "        Operator command: git -C $script:Root fetch $Remote ; git -C $script:Root branch $branch $expectedUpstream" -ForegroundColor Yellow
        return $false
    }

    $upstream = Invoke-Git @('rev-parse', '--abbrev-ref', '--symbolic-full-name', ($branch + '@{upstream}')) -AllowFail
    if ($script:LastGitExit -ne 0 -or -not $upstream) {
        Write-Bad "target '$branch' has no upstream; expected '$expectedUpstream'"
        Write-Host "        Operator command: git -C $script:Root push -u $Remote $branch" -ForegroundColor Yellow
        return $false
    }
    $upstream = ([string]$upstream).Trim()
    if ($upstream -cne $expectedUpstream) {
        Write-Bad "target '$branch' tracks '$upstream'; expected '$expectedUpstream'"
        if (Get-RefSha ('refs/remotes/' + $expectedUpstream)) {
            Write-Host "        Operator command: git -C $script:Root branch --set-upstream-to=$expectedUpstream $branch" -ForegroundColor Yellow
        } else {
            Write-Host "        Operator command: git -C $script:Root push -u $Remote $branch" -ForegroundColor Yellow
        }
        return $false
    }
    Write-Ok "target upstream: $upstream"

    $counts = Invoke-Git @('rev-list', '--left-right', '--count', ($branch + '...' + $upstream)) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "cannot measure target '$branch' against '$upstream'"
        Write-Host "        Operator command: git -C $script:Root fetch $Remote" -ForegroundColor Yellow
        return $false
    }
    $parts = @(-split ([string]$counts))
    if ($parts.Count -ne 2) {
        Write-Bad "unreadable ahead/behind measurement for target '$branch' against '$upstream'"
        return $false
    }
    $ahead = [int]$parts[0]
    $behind = [int]$parts[1]
    if ($ahead -ne 0 -or $behind -ne 0) {
        Write-Bad "target '$branch' is not level with '$upstream' (ahead $ahead, behind $behind)"
        if ($ahead -gt 0) {
            Write-Host "        Operator command: git -C $script:Root push $Remote $branch" -ForegroundColor Yellow
        }
        if ($behind -gt 0) {
            Write-Host "        Operator command: git -C $script:Root fetch $Remote ${branch}:${branch}" -ForegroundColor Yellow
        }
        return $false
    }
    Write-Ok "target level with $upstream (ahead 0, behind 0)"

    if (-not (Get-RefSha ('refs/remotes/' + $originMaster))) {
        Write-Bad "cannot resolve $originMaster after fetch"
        Write-Host "        Operator command: git -C $script:Root fetch $Remote" -ForegroundColor Yellow
        return $false
    }
    if (-not (Test-Ancestor $originMaster $branch)) {
        $missing = Invoke-Git @('rev-list', '--count', ($branch + '..' + $originMaster)) -AllowFail
        if ($script:LastGitExit -ne 0) { $missing = '?' }
        Write-Bad "target '$branch' does not contain $originMaster ($missing commit(s) missing) - SYNC REQUIRED"
        Write-Host "        Operator command (master.md 2.10.6, in the worktree holding '$branch'):" -ForegroundColor Yellow
        Write-Host "          git fetch $Remote ; git merge --no-ff --no-commit $originMaster ; git commit --no-edit ; git push" -ForegroundColor Yellow
        return $false
    }
    Write-Ok "target contains $originMaster"
    return $true
}

function Test-ReturnBranchFreshness([string]$returnBranch) {
    $originMaster = $Remote + '/' + $MasterRef
    Write-Step "classify return branch against $originMaster"
    $old = Invoke-Git @('rev-parse', $returnBranch) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "cannot resolve return branch '$returnBranch'"
        return $false
    }
    Invoke-Git @('rev-parse', '--verify', $originMaster) -AllowFail | Out-Null
    if ($script:LastGitExit -ne 0) {
        Write-Bad "cannot resolve $originMaster after fetch"
        return $false
    }
    if (Test-Ancestor $originMaster $returnBranch) {
        Write-Ok "return branch contains $originMaster (ancestry A)"
        return $true
    }
    if (-not (Test-Ancestor $returnBranch $originMaster)) {
        Write-Bad "return branch '$returnBranch' diverges from $originMaster - SYNC REQUIRED"
        Write-Host "        Operator command: git -C $script:Root merge --no-ff --no-commit $originMaster" -ForegroundColor Yellow
        return $false
    }

    Write-Step "fast-forward stale return branch '$returnBranch'"
    Invoke-Git @('merge', '--ff-only', $originMaster) -AllowFail | Out-Null
    if ($script:LastGitExit -ne 0) {
        Write-Bad 'return branch fast-forward failed; no recovery mutation attempted'
        Write-Host "        Operator command: git -C $script:Root merge --ff-only $originMaster" -ForegroundColor Yellow
        return $false
    }
    $new = Invoke-Git @('rev-parse', $returnBranch)
    Write-Warn "return branch fast-forwarded $old -> $new (not pushed)"
    Write-Bad 'RETRY REQUIRED - integration did not continue in this PowerShell process'
    return $false
}

function Get-ValidatedReturnBranch($state) {
    $payload = Get-StatePayload $state
    if ($null -eq $payload) { return '' }
    if ($null -eq $payload.PSObject.Properties['return_branch']) { return '' }
    $candidate = ([string]$payload.return_branch).Trim()
    if (-not (Test-LocalBranch $candidate)) { return '' }
    return $candidate
}

function Invoke-AbortContract($state) {
    <#
        D16 in one place, so the explicit `abort` command and every failure path
        of `prepare` restore identically instead of two dialects drifting apart.

        (1) merge --abort, TOLERATED when no merge is open: a merge that failed
            before git recorded MERGE_HEAD (an index lock, an untracked file in
            the way) leaves nothing to abort, and treating that as a failure
            would strand the run one step short of a clean restore.
        (2) switch to the RECORDED return branch - never the branch that happens
            to be checked out, never the integration target.
        (3) prove it: tip == the pre-run SHA the run recorded, worktree clean.
            Abort is not journal deletion; without this it would only be a claim.
        (4) only then close and archive.

        Any failure returns $false with the control state PRESERVED, because a
        worktree that could not be proven restored is exactly the state a
        recovery needs to still be able to read. No reset --hard (D17).
    #>
    $returnBranch = Get-ValidatedReturnBranch $state
    if (-not $returnBranch) {
        Write-Bad 'control state has no valid non-master return branch'
        Write-Host "        Control state retained: $script:StatePath" -ForegroundColor Yellow
        return $false
    }

    if (Test-Path -LiteralPath (Join-Path (Get-WorktreeGitDir) 'MERGE_HEAD')) {
        $aborted = Invoke-Git @('merge', '--abort') -AllowFail
        if ($script:LastGitExit -ne 0) {
            Write-Bad 'merge --abort failed; control state retained for recovery'
            foreach ($line in ($aborted -split "`n")) {
                if ($line.Trim()) { Write-Host "        $($line.Trim())" -ForegroundColor Gray }
            }
            Write-Host "        Manual recovery required in $script:Root" -ForegroundColor Yellow
            return $false
        }
        Write-Ok 'merge aborted'
    } else {
        Write-Ok 'no merge in progress (merge --abort not required)'
    }

    Invoke-Git @('switch', $returnBranch) -AllowFail | Out-Null
    if ($script:LastGitExit -ne 0 -or (Get-CheckedOutBranch) -cne $returnBranch) {
        Write-Bad "could not restore return branch '$returnBranch'"
        Write-Host "        Control state retained for recovery: $script:StatePath" -ForegroundColor Yellow
        Write-Host "        Manual recovery required: git -C $script:Root switch $returnBranch" -ForegroundColor Yellow
        return $false
    }
    Write-Ok "back on $returnBranch"

    $recorded = ''
    if ($null -ne $state.state_hashes.PSObject.Properties['return_tip']) {
        $recorded = [string]$state.state_hashes.return_tip
    }
    $problems = @()
    if (-not $recorded) {
        $problems += 'the run recorded no pre-run SHA for the return branch'
    } else {
        $live = Get-RefSha ('refs/heads/' + $returnBranch)
        if ($live -cne $recorded) {
            $problems += "'$returnBranch' is at $live, not the recorded pre-run SHA $recorded"
        }
    }
    if (-not (Test-CleanWorktree)) { $problems += 'worktree is not clean after restore' }

    if ($problems.Count -gt 0) {
        Write-Bad 'abort could not PROVE the pre-run state was restored'
        foreach ($problem in $problems) { Write-Host "        $problem" -ForegroundColor Red }
        Write-Host "        Control state retained for recovery: $script:StatePath" -ForegroundColor Yellow
        return $false
    }
    Write-Ok "return branch verified at pre-run SHA $recorded, worktree clean"

    Close-ControlState $state $PHASE_ABORTED | Out-Null
    return $true
}

function Get-PlanBatchRecord($plan) {
    <# What the run needs to remember about the plan it locked: enough to name a
       batch later without re-reading a file the operator may have moved. #>
    $records = @()
    if ($null -eq $plan.PSObject.Properties['batches']) { return , $records }
    foreach ($batch in $plan.batches) {
        $privilege = ''
        if ($null -ne $batch.PSObject.Properties['required_context']) {
            $privilege = [string]$batch.required_context.privilege
        }
        $records += [pscustomobject]@{
            id        = [string]$batch.id
            provider  = [string]$batch.provider
            privilege = $privilege
        }
    }
    return , $records
}

function Invoke-T3Plan($state) {
    $payload = Get-StatePayload $state
    $py = Resolve-CanonicalPython
    if (-not (Test-Path -LiteralPath $py -PathType Leaf)) {
        Write-Bad "canonical python not found ($py) - T3 plan NOT created"
        return $false
    }
    $entry = 'from Gepetto.E3.quality.integration import _cli; raise SystemExit(_cli())'
    <# D8: the controller speaks last and owns the block, so the child is handed
       this run's id and stays quiet - two blocks read as two runs. --run-id is a
       top-level option of that parser, so it has to precede the subcommand. #>
    $t3Args = @(
        '-c', $entry, '--run-id', $state.run_id, 'plan',
        '--repo-root', $script:Root,
        '--candidate', $payload.candidate,
        '--execution-owner', $ExecutionOwner,
        '--policy', $PRODUCTION_T3_POLICY,
        '--master-ref', $MasterRef,
        '--output', $script:PlanPath
    )
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $py @t3Args 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    foreach ($line in $out) { Write-Host "      $line" -ForegroundColor Gray }
    if ($code -ne 0) {
        Write-Bad "candidate-bound T3 plan creation failed (exit $code)"
        return $false
    }
    try {
        $plan = Get-Content -LiteralPath $script:PlanPath -Raw | ConvertFrom-Json
        $payload.plan = [pscustomobject]@{
            path           = $script:PlanPath
            plan_digest    = $plan.plan_digest
            catalog_digest = $plan.catalog_digest
        }
        $payload.policy = $PRODUCTION_T3_POLICY
        $payload.batches = (Get-PlanBatchRecord $plan)
        Write-ControlState $state
    } catch {
        Write-Bad "created T3 plan is unreadable: $($_.Exception.Message)"
        return $false
    }
    Write-Ok "fresh T3 plan $($payload.plan.plan_digest.Substring(0,19))"
    return $true
}

function Invoke-T3Validation($state, [string]$candidate) {
    $payload = Get-StatePayload $state
    if (-not (Test-Path -LiteralPath $script:PlanPath -PathType Leaf)) {
        Write-Bad "T3 EvidencePlan not found: $script:PlanPath"
        return $false
    }
    if (-not (Test-Path -LiteralPath $EvidenceBundlePath -PathType Leaf)) {
        Write-Bad "T3 evidence bundle not found: $EvidenceBundlePath"
        return $false
    }
    try {
        $plan = Get-Content -LiteralPath $script:PlanPath -Raw | ConvertFrom-Json
    } catch {
        Write-Bad "T3 EvidencePlan is unreadable: $($_.Exception.Message)"
        return $false
    }
    if ($plan.plan_digest -ne $payload.plan.plan_digest) {
        Write-Bad 'T3 EvidencePlan does not match the plan recorded at prepare'
        return $false
    }
    if ($plan.catalog_digest -ne $payload.plan.catalog_digest) {
        Write-Bad 'T3 EvidencePlan catalog does not match the catalog recorded at prepare'
        return $false
    }
    $py = Resolve-CanonicalPython
    if (-not (Test-Path -LiteralPath $py -PathType Leaf)) {
        Write-Bad "canonical python not found ($py) - T3 bundle NOT validated"
        return $false
    }
    $entry = 'from Gepetto.E3.quality.integration import _cli; raise SystemExit(_cli())'
    $t3Args = @(
        '-c', $entry, '--run-id', $state.run_id, 'validate',
        '--repo-root', $script:Root,
        '--candidate', $candidate,
        '--execution-owner', $ExecutionOwner,
        '--policy', $payload.policy,
        '--plan', $script:PlanPath,
        '--bundle', $EvidenceBundlePath
    )
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $py @t3Args 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    foreach ($line in $out) { Write-Host "      $line" -ForegroundColor Gray }
    if ($code -ne 0) {
        Write-Bad "candidate-bound T3 bundle validation failed (exit $code)"
        return $false
    }
    Write-Ok 'candidate-bound T3 evidence bundle PASS'
    return $true
}

function Test-MaintenanceBranch {
    <# Branch naming: Lane<n>_<Type>_BL<number>_<BL_name>. Authorization comes
       from the <Type> segment only, so a BL whose name happens to contain
       "Maintenance" cannot self-authorize. #>
    param([string]$branch)
    $segments = $branch -split '_'
    if ($segments.Count -lt 2) { return $false }
    return ($segments[1] -ceq 'Maintenance')
}

function Invoke-DepSurface {
    param([string]$branch, [string]$base, [switch]$Quiet)
    $py = Resolve-CanonicalPython
    if (-not (Test-Path -LiteralPath $py)) {
        if (-not $Quiet) {
            Write-Warn "canonical python not found ($py) - dependency surface NOT checked"
        }
        return 'UNKNOWN'
    }
    <# Diff the branch under integration, never the worktree HEAD - the primary
       worktree usually holds a different branch while integrating a foreign lane.
       The base is supplied by the caller and is never local master: a stale local
       master attributes master's own dependency commits to the lane (concept 2.3). #>
    $out = & $py -m Gepetto.E3.devtools.dep_surface --repo-root $script:Root --ref-range "$base..$branch" 2>&1
    $code = $LASTEXITCODE
    if (-not $Quiet) {
        foreach ($l in $out) { Write-Host "      $l" -ForegroundColor Gray }
    }
    if ($code -eq 0) { return 'CLEAN' }
    if ($code -eq 1) { return 'UNDECLARED' }
    return 'UNKNOWN'
}

function Get-DepSurfaceVerdict {
    <# The dependency-surface classification, with no output and no policy.

       Extracted so `status` and `prepare` cannot drift into two opinions: the
       gate below and the projection in Cmd-Status both read THIS verdict.
       CLEAN | DECLARED_MAINTENANCE | UNDECLARED | UNKNOWN - the Maintenance
       token is what separates the second from the third, exactly as before. #>
    param([string]$branch, [string]$base, [switch]$Quiet)
    $verdict = Invoke-DepSurface -branch $branch -base $base -Quiet:$Quiet
    if ($verdict -eq 'UNDECLARED' -and (Test-MaintenanceBranch -branch $branch)) {
        return 'DECLARED_MAINTENANCE'
    }
    return $verdict
}

function Get-DepSurfaceProblem {
    <# One decision shared by the advisory preflight run and the binding
       post-fetch run. Maintenance-token semantics are unchanged. Returns '' when
       the surface is acceptable, otherwise the problem text. #>
    param([string]$branch, [string]$base)
    $range = $base + '..' + $branch
    $verdict = Get-DepSurfaceVerdict -branch $branch -base $base
    if ($verdict -eq 'CLEAN') {
        Write-Ok "dependency surface CLEAN ($range)"
        return ''
    }
    if ($verdict -eq 'DECLARED_MAINTENANCE') {
        Write-Ok "dependency surface UNDECLARED but branch is a Maintenance lane ($range)"
        return ''
    }
    if ($verdict -eq 'UNDECLARED') {
        Write-Bad "UNDECLARED_DEPENDENCY_MAINTENANCE on $range (use a Lane<n>_Maintenance_... branch)"
        return 'UNDECLARED_DEPENDENCY_MAINTENANCE'
    }
    Write-Bad "dependency surface could not be determined on $range"
    return 'dependency surface could not be determined'
}

function Invoke-Provenance {
    $py = Resolve-CanonicalPython
    if (-not (Test-Path -LiteralPath $py)) {
        Write-Warn "canonical python not found ($py) - provenance NOT checked"
        return $false
    }
    $out = & $py -m Gepetto.E3.devtools.provenance --lane-root $script:Root 2>&1
    $code = $LASTEXITCODE
    if ($code -ne 0) { foreach ($l in $out) { Write-Host "      $l" -ForegroundColor Gray } }
    return ($code -eq 0)
}

# ============================================================================
# preflight
# ============================================================================

function Invoke-Preflight {
    param([string]$branch, [switch]$Quiet)
    $problems = @()

    Write-Step "preflight ($branch)"

    $returnBranch = Get-CheckedOutBranch
    if (-not $returnBranch) {
        $problems += 'integration worktree is detached; no return branch'
        Write-Bad 'integration worktree is detached; no return branch'
    } elseif ($returnBranch -ceq $MasterRef) {
        $problems += "$MasterRef is already checked out in the integration worktree"
        Write-Bad "$MasterRef is already checked out in the integration worktree"
    } elseif (-not (Test-LocalBranch $returnBranch)) {
        $problems += "return branch '$returnBranch' is not a valid local branch"
        Write-Bad "return branch '$returnBranch' is not a valid local branch"
    } else {
        Write-Ok "return branch: $returnBranch"
    }

    if (Test-CleanWorktree) { Write-Ok 'worktree clean' }
    else { $problems += 'worktree has uncommitted changes'; Write-Bad 'worktree has uncommitted changes' }

    if (-not (Test-HookActivation)) { $problems += 'master guards inactive or unusable' }

    <# A target that does not exist has no upstream either, and reporting only the
       missing upstream sends the operator to the wrong repair (concept 2.7 cause
       collapse). The real cause is named first; the same text is what the D14
       gate reports post-fetch. #>
    if (-not (Get-RefSha ('refs/heads/' + $branch))) {
        $problems += "target branch '$branch' does not resolve to a local branch"
        Write-Bad "target branch '$branch' does not resolve to a local branch"
    } else {
        $upstream = Invoke-Git @('rev-parse', '--abbrev-ref', '--symbolic-full-name', ($branch + '@{upstream}')) -AllowFail
        if ($script:LastGitExit -ne 0 -or -not $upstream) {
            $problems += "branch '$branch' has no upstream"
            Write-Bad "branch '$branch' has no upstream"
        } else {
            Write-Ok "upstream: $upstream"
            $ahead = Invoke-Git @('rev-list', '--count', ($upstream + '..' + $branch))
            if ([int]$ahead -gt 0) {
                $problems += "$ahead unpushed commit(s) on '$branch'"
                Write-Bad "$ahead unpushed commit(s) on '$branch'"
            } else {
                Write-Ok 'no unpushed commits'
            }
        }
    }

    $occupant = Get-MasterOccupant
    if ($occupant) {
        $occResolved = (Resolve-Path -LiteralPath $occupant -ErrorAction SilentlyContinue)
        $isSelf = $false
        if ($occResolved) { $isSelf = ($occResolved.Path -eq $script:Root) }
        if (-not $isSelf) {
            $problems += "$MasterRef is checked out in $occupant"
            Write-Bad "$MasterRef is checked out in $occupant"
        } else {
            $problems += "$MasterRef is already checked out in the integration worktree"
            Write-Bad "$MasterRef is already checked out in the integration worktree"
        }
    } else {
        Write-Ok "$MasterRef unoccupied"
    }

    $existing = Read-ControlState
    if ($null -ne $existing) {
        $holder = [string]$existing.operation_kind
        $existingPayload = Get-StatePayload $existing
        if ($null -ne $existingPayload) { $holder = [string]$existingPayload.lane }
        $problems += "active run '$($existing.run_id)' held by '$holder' (phase $($existing.phase))"
        Write-Bad "active run '$($existing.run_id)' held by '$holder' (phase $($existing.phase))"
    } else {
        Write-Ok 'no active run'
    }

    <# Advisory occurrence: preflight runs before the fetch, so origin/master may
       lag the real remote. prepare re-runs this as the binding verdict once the
       fetch has landed. #>
    $depProblem = Get-DepSurfaceProblem -branch $branch -base ($Remote + '/' + $MasterRef)
    if ($depProblem) { $problems += $depProblem }

    if (Invoke-Provenance) { Write-Ok 'provenance PASS' }
    else { $problems += 'provenance FAIL'; Write-Bad 'provenance FAIL' }

    if ($problems.Count -gt 0) {
        Write-Host ""
        Write-Host "PREFLIGHT BLOCKED ($($problems.Count)):" -ForegroundColor Red
        foreach ($p in $problems) { Write-Host "  - $p" -ForegroundColor Red }
        return $false
    }
    Write-Host "PREFLIGHT OK" -ForegroundColor Green
    return $true
}

# ============================================================================
# commands
# ============================================================================

function Get-Worktrees {
    <# Every worktree of this repository, in git's own order.

       `git worktree list` is the enumeration source (master.md 2.10.5): there is
       no lane-state document, and a lane IS a worktree. Reading it means a lane
       added or removed outside this tool appears without anyone updating a list. #>
    $raw = Invoke-Git @('worktree', 'list', '--porcelain')
    $items = @()
    $current = $null
    foreach ($line in ($raw -split "`n")) {
        $t = $line.Trim()
        if ($t.StartsWith('worktree ')) {
            if ($null -ne $current) { $items += $current }
            # git prints forward slashes even on Windows; normalise so the
            # block header and ROOT are visibly the same kind of path.
            $reported = $t.Substring(9)
            try { $reported = [System.IO.Path]::GetFullPath($reported) } catch { }
            $current = [pscustomobject]@{
                Path = $reported; Branch = ''; Detached = $false; Bare = $false
            }
        } elseif ($null -ne $current) {
            if ($t -ceq 'bare') { $current.Bare = $true }
            elseif ($t -ceq 'detached') { $current.Detached = $true }
            elseif ($t.StartsWith('branch refs/heads/')) {
                $current.Branch = $t.Substring(18)
            }
        }
    }
    if ($null -ne $current) { $items += $current }
    return $items
}

function Get-FetchEvidence {
    <# What this repository can actually PROVE about its own freshness.

       FETCH_HEAD's mtime is the only local record that a fetch ran at all. It
       does not prove WHICH refs were fetched, and nothing local can - so the
       field is named after the evidence rather than after the conclusion, and a
       missing FETCH_HEAD reports UNPROVEN instead of implying currency
       (concept 2.10, IST honesty). #>
    $path = Join-Path (Get-CommonDir) 'FETCH_HEAD'
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        return [pscustomobject]@{ Proven = $false; Stamp = ''; Age = '' }
    }
    $written = (Get-Item -LiteralPath $path).LastWriteTimeUtc
    $span = ([DateTime]::UtcNow - $written)
    $age = '{0}h{1:00}m' -f [int]$span.TotalHours, $span.Minutes
    return [pscustomobject]@{
        Proven = $true
        Stamp  = $written.ToString('yyyy-MM-ddTHH:mm:ssZ')
        Age    = $age
    }
}

function Get-AheadBehind([string]$branch, [string]$other) {
    <# "<behind> <ahead>" measured with the symmetric range, so one call answers
       both directions and neither is inferred from the other. #>
    $raw = Invoke-Git @('rev-list', '--left-right', '--count', ($other + '...' + $branch)) -AllowFail
    if ($script:LastGitExit -ne 0) { return $null }
    $parts = ([string]$raw).Trim() -split '\s+'
    if ($parts.Count -lt 2) { return $null }
    return [pscustomobject]@{ Behind = [int]$parts[0]; Ahead = [int]$parts[1] }
}

function Get-ExclusiveCount([string]$base, [string]$branch) {
    $raw = Invoke-Git @('rev-list', '--count', ($base + '..' + $branch)) -AllowFail
    if ($script:LastGitExit -ne 0) { return -1 }
    return [int](([string]$raw).Trim())
}

function Get-BranchType([string]$branch) {
    <# Lane<n>_<Type>_BL<number>_<name>; the type segment and nothing else. This
       is a NAME token, never an authorization - see the DECLARED line. #>
    if (-not $branch) { return 'NONE' }
    if ($branch -ceq $MasterRef) { return 'master' }
    $segments = $branch -split '_'
    if ($segments.Count -lt 2) { return 'UNSTRUCTURED' }
    return $segments[1]
}

function Write-Field([string]$key, [string]$value) {
    <# One short KEY: value per line. Windows PowerShell 5.1 hard-wraps long
       output mid-phrase, so no two facts ever share a line (AP-2 section 9). #>
    Write-Host ("  {0}: {1}" -f $key, $value)
}

function Write-LaneBlock($worktree, $fresh, $state) {
    Write-Host ""
    Write-Host ("=== worktree " + $worktree.Path + " ===") -ForegroundColor Cyan

    # D7 in the output, not just in the code: a reader must be able to see which
    # lines git asserted and which ones this tool concluded.
    Write-Host "  -- observed (git) --" -ForegroundColor DarkGray
    $branch = $worktree.Branch
    if ($worktree.Bare) {
        Write-Field 'BRANCH' '(bare)'
        return
    }
    if ($worktree.Detached -or -not $branch) {
        Write-Field 'BRANCH' 'DETACHED'
        Write-Field 'HEAD_SHA' (Invoke-Git @('rev-parse', 'HEAD') -At $worktree.Path)
        Write-Field 'NOTE' 'detached HEAD carries no lane verdicts'
        return
    }

    Write-Field 'BRANCH' $branch
    Write-Field 'BRANCH_TYPE' (Get-BranchType $branch)

    $porcelain = Invoke-Git @('--no-optional-locks', 'status', '--porcelain') -At $worktree.Path
    if ([string]::IsNullOrWhiteSpace($porcelain)) {
        Write-Field 'WORKTREE_STATE' 'CLEAN'
    } else {
        $count = @($porcelain -split "`n" | Where-Object { $_.Trim() }).Count
        Write-Field 'WORKTREE_STATE' ("DIRTY ($count entr" + $(if ($count -eq 1) { 'y' } else { 'ies' }) + ")")
    }

    $head = Get-RefSha ('refs/heads/' + $branch)
    Write-Field 'HEAD_SHA' $head

    $upstream = Invoke-Git @('rev-parse', '--abbrev-ref', ($branch + '@{upstream}')) -AllowFail
    if ($script:LastGitExit -ne 0) { $upstream = '' }
    $upstream = ([string]$upstream).Trim()
    if (-not $upstream) {
        Write-Field 'UPSTREAM' 'NONE'
    } else {
        Write-Field 'UPSTREAM' $upstream
        $upstreamSha = Get-RefSha $upstream
        if (-not $upstreamSha) {
            Write-Field 'UPSTREAM_SHA' 'UNRESOLVABLE'
        } else {
            Write-Field 'UPSTREAM_SHA' $upstreamSha
        }
        $expected = $Remote + '/' + $branch
        if ($upstream -cne $expected) {
            Write-Field 'UPSTREAM_EXPECTED' ($expected + ' (MISMATCH)')
        }
    }

    # Local master is never a base: a stale local master silently rewrites every
    # verdict below (concept 2.3, and the BL-121 skipped-sync incident).
    $originMaster = $Remote + '/' + $MasterRef
    $originMasterSha = Get-RefSha $originMaster
    Write-Field 'ORIGIN_MASTER' $originMaster
    if (-not $originMasterSha) {
        Write-Field 'ORIGIN_MASTER_SHA' 'UNRESOLVABLE'
    } else {
        Write-Field 'ORIGIN_MASTER_SHA' $originMasterSha
    }

    Write-Host "  -- derived (computed here) --" -ForegroundColor DarkGray
    # Every verdict from here down is remote-relative, so each one carries the
    # freshness qualifier rather than trusting the reader to remember it.
    $qualifier = ''
    if (-not $fresh.Proven) { $qualifier = ' (UNVERIFIED_FRESHNESS)' }

    if ($branch -ceq $MasterRef) {
        Write-Field 'LANE_VERDICTS' 'n/a (master is not a lane branch)'
    } elseif (-not $originMasterSha) {
        Write-Field 'LANE_VERDICTS' ('UNDERIVABLE (no ' + $originMaster + ')' + $qualifier)
    } else {
        if ($upstream) {
            $tracking = Get-AheadBehind $branch $upstream
            if ($null -eq $tracking) {
                Write-Field 'UPSTREAM_STATE' ('UNMEASURABLE' + $qualifier)
            } elseif ($tracking.Ahead -eq 0 -and $tracking.Behind -eq 0) {
                Write-Field 'UPSTREAM_STATE' ('LEVEL' + $qualifier)
            } else {
                Write-Field 'UPSTREAM_STATE' (
                    ('AHEAD {0} BEHIND {1}' -f $tracking.Ahead, $tracking.Behind) + $qualifier)
            }
        }

        $exclusiveLocal = Get-ExclusiveCount $originMaster $branch
        Write-Field 'EXCLUSIVE_COMMITS' ([string]$exclusiveLocal + $qualifier)

        $contains = Test-Ancestor $originMaster ('refs/heads/' + $branch)
        if ($contains) {
            Write-Field 'CONTAINS_ORIGIN_MASTER' ('yes' + $qualifier)
        } else {
            Write-Field 'CONTAINS_ORIGIN_MASTER' ('no' + $qualifier)
        }

        # A branch that is behind origin/master but carries no unmerged work is
        # exempt from the sync and goes straight to retirement (master.md 2.10.5,
        # retirement-pending exemption). The two verdicts are therefore exclusive.
        if ((-not $contains) -and $exclusiveLocal -gt 0) {
            Write-Field 'SYNC_REQUIRED' ('yes' + $qualifier)
        } else {
            Write-Field 'SYNC_REQUIRED' ('no' + $qualifier)
        }

        # Retirement needs the double containment proof of master.md 2.10.6:
        # the local tip AND the remote tip each carry zero commits outside
        # origin/master. An unpushed local-only branch is deliberately not
        # eligible - there is no remote tip to prove anything about.
        $remoteRef = $Remote + '/' + $branch
        $remoteSha = Get-RefSha $remoteRef
        if ($exclusiveLocal -ne 0) {
            Write-Field 'RETIREMENT_ELIGIBLE' ('no (local carries ' + $exclusiveLocal + ' exclusive)' + $qualifier)
        } elseif (-not $remoteSha) {
            Write-Field 'RETIREMENT_ELIGIBLE' ('no (no ' + $remoteRef + ' to prove)' + $qualifier)
        } else {
            $exclusiveRemote = Get-ExclusiveCount $originMaster $remoteRef
            if ($exclusiveRemote -eq 0) {
                Write-Field 'RETIREMENT_ELIGIBLE' ('yes' + $qualifier)
            } else {
                Write-Field 'RETIREMENT_ELIGIBLE' ('no (remote carries ' + $exclusiveRemote + ' exclusive)' + $qualifier)
            }
        }

        $dep = Get-DepSurfaceVerdict -branch $branch -base $originMaster -Quiet
        Write-Field 'DEP_SURFACE' ($dep + $qualifier)
    }

    # --- run phase, from the control state ---------------------------------
    $payload = Get-StatePayload $state
    if ($null -eq $state) {
        Write-Field 'PHASE' $PHASE_IDLE
    } elseif ($null -eq $payload) {
        Write-Field 'PHASE' ([string]$state.phase + ' (kind ' + [string]$state.operation_kind + ', not interpretable here)')
    } elseif ([string]$payload.branch -ceq $branch) {
        Write-Field 'PHASE' ([string]$state.phase + ' (this branch)')
    } else {
        Write-Field 'PHASE' ([string]$state.phase + ' (holder: ' + [string]$payload.branch + ')')
    }
}

function Write-RunStateFields($state) {
    <# The control state, one fact per line. Field names say RUN, not LOCK: the
       artifact is a run's control state and a projection that keeps calling it a
       lock is the doc drift this BL exists to remove (concept 2.11). #>
    Write-Field 'RUN_STATE_FILE' $script:StatePath
    $legacy = Get-LegacyLockPath
    if (Test-Path -LiteralPath $legacy) {
        Write-Field 'LEGACY_LOCK' ('PRESENT - migration required: ' + $legacy)
    }
    if ($null -eq $state) {
        Write-Field 'PHASE_SOURCE' 'control state (absent)'
        return
    }
    Write-Field 'PHASE_SOURCE' 'control state'
    Write-Field 'RUN_ID' ([string]$state.run_id)
    Write-Field 'OPERATION' ([string]$state.operation_kind)
    Write-Field 'RUN_PHASE' ([string]$state.phase)
    Write-Field 'RUN_OWNER_PID' ([string]$state.owner.pid)
    Write-Field 'RUN_OWNER_HOST' ([string]$state.owner.host)
    Write-Field 'RUN_OWNER_STARTED' ([string]$state.owner.process_start_time)
    Write-Field 'RUN_CREATED' (Format-StoredStamp $state.timestamps.created)
    Write-Field 'RUN_UPDATED' (Format-StoredStamp $state.timestamps.updated)
    foreach ($field in @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state')) {
        if ($null -ne $state.state_hashes.PSObject.Properties[$field]) {
            Write-Field ('RUN_BOUND_' + $field.ToUpperInvariant()) ([string]$state.state_hashes.$field)
        }
    }
    $payload = Get-StatePayload $state
    if ($null -eq $payload) {
        Write-Field 'RUN_PAYLOAD' ('not interpretable by this build (kind ' + [string]$state.operation_kind + ')')
        return
    }
    Write-Field 'RUN_LANE' ([string]$payload.lane)
    Write-Field 'RUN_BRANCH' ([string]$payload.branch)
    Write-Field 'RUN_RETURN_BRANCH' ([string]$payload.return_branch)
    if ($payload.candidate) { Write-Field 'RUN_CANDIDATE' ([string]$payload.candidate) }
    if ($payload.policy) { Write-Field 'RUN_POLICY' ([string]$payload.policy) }
    if ($payload.plan) {
        Write-Field 'RUN_PLAN_PATH' ([string]$payload.plan.path)
        Write-Field 'RUN_PLAN_DIGEST' ([string]$payload.plan.plan_digest)
        Write-Field 'RUN_CATALOG_DIGEST' ([string]$payload.plan.catalog_digest)
    }
    foreach ($batch in @($payload.batches)) {
        if ($null -eq $batch) { continue }
        Write-Field 'RUN_BATCH' ("{0} {1} {2}" -f $batch.id, $batch.provider, $batch.privilege)
    }
}

function Format-StoredStamp($value) {
    <# ConvertFrom-Json turns a stored ISO stamp into a DateTime, which then
       renders in the operator's locale - a UTC fact displayed as local text.
       Put it back in the form it was written in. #>
    if ($value -is [DateTime]) {
        return $value.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    }
    return [string]$value
}

function Cmd-Status {
    <# The lane-state projection: Observed git facts and Derived verdicts, one
       block per worktree, read-only unless -Fetch is given (D7, D10).

       Every value printed here is recomputed from git on this run. Nothing is
       cached, and nothing is read from a PM document - see the DECLARED line for
       the boundary this tool refuses to cross. #>
    $state = Read-ControlState
    Set-BoundRunId $state

    if ($Fetch) {
        # D10: a fetch mid-run moves origin/master under proofs the run already
        # recorded, so the mutation is refused and the run-bound state is shown
        # instead. The refusal is the answer, so it is also the exit code.
        if ($null -ne $state -and $state.phase -cne $PHASE_IDLE) {
            Write-Bad ("-Fetch refused: active run phase is " + [string]$state.phase)
            Write-Host "          A fetch would move $Remote/$MasterRef under the proofs this run" -ForegroundColor Yellow
            Write-Host "          already recorded. Showing the run-bound state instead." -ForegroundColor Yellow
            $script:FetchRefused = $true
        } else {
            Write-Step "fetch --prune $Remote"
            Invoke-Git @('fetch', '--prune', $Remote) | Out-Null
            $script:FetchPerformed = $true
        }
    }

    $fresh = Get-FetchEvidence

    Write-Host ""
    Write-Host "=== repository ===" -ForegroundColor Cyan
    Write-Field 'ROOT' $script:Root
    Write-Field 'REMOTE' $Remote
    if ($script:FetchPerformed) {
        Write-Field 'FETCH_THIS_RUN' ('yes (fetch --prune ' + $Remote + ')')
    } else {
        Write-Field 'FETCH_THIS_RUN' 'no (read-only)'
    }
    if ($fresh.Proven) {
        Write-Field 'FETCH_EVIDENCE' ('FETCH_HEAD ' + $fresh.Stamp + ' (age ' + $fresh.Age + ')')
        Write-Field 'REMOTE_BASIS' 'PROVEN (a fetch ran; which refs it covered is not recorded)'
    } else {
        Write-Field 'FETCH_EVIDENCE' 'none (no FETCH_HEAD in the common dir)'
        Write-Field 'REMOTE_BASIS' 'UNPROVEN (remote-relative verdicts marked UNVERIFIED_FRESHNESS)'
    }
    Write-RunStateFields $state
    # D7. The tool reports what git can prove and stops there. Assignment and
    # Maintenance approval are organizational authority, not technical facts, and
    # a tool that guessed at them would be inventing permission.
    Write-Field 'DECLARED' 'not asserted by this tool - see D:\Gepetto_PM (master.md 2.10, BacklogMaster.md)'

    foreach ($worktree in (Get-Worktrees)) {
        Write-LaneBlock $worktree $fresh $state
    }

    Write-Host ""
    if ($script:FetchRefused) { return $EXIT_BLOCKED }
    return $EXIT_OK
}

function Write-GitDetail($text) {
    <# D8: when a Git operation fails at mutation time the operator sees WHICH
       check caught them, not a generic controller verdict. #>
    foreach ($line in (([string]$text) -split "`n")) {
        if ($line.Trim()) { Write-Host "        $($line.Trim())" -ForegroundColor Gray }
    }
}

function Test-ExternalOutput([string]$path, [string]$label) {
    <# _external_output (execution.py:721): evidence never lands inside the
       worktree it attests to, or the candidate would contain its own proof. #>
    $full = [System.IO.Path]::GetFullPath($path)
    $root = [System.IO.Path]::GetFullPath($script:Root)
    if (-not $root.EndsWith([System.IO.Path]::DirectorySeparatorChar)) {
        $root = $root + [System.IO.Path]::DirectorySeparatorChar
    }
    if ($full.StartsWith($root, [System.StringComparison]::OrdinalIgnoreCase)) {
        Write-Bad "$label must be outside the source worktree: $full"
        Write-Host "        Worktree: $script:Root" -ForegroundColor Yellow
        Write-Host "        Use -OutputRoot, or a path under $env:TEMP." -ForegroundColor Yellow
        return $false
    }
    return $true
}

function Resolve-PlanPath {
    <# One resolved plan path per run, from the explicit path or from -OutputRoot,
       so the payload lands where D3 says it may and the run records where that
       was. Returns '' when the caller gave the controller nothing to resolve. #>
    if ($EvidencePlanPath) { return [System.IO.Path]::GetFullPath($EvidencePlanPath) }
    if ($OutputRoot) {
        $safeRun = $script:InvocationRunId -replace '[^0-9A-Za-z._-]', '-'
        return [System.IO.Path]::GetFullPath((Join-Path (Join-Path $OutputRoot $safeRun) 'evidence-plan.json'))
    }
    return ''
}

function Cmd-Prepare {
    param([string]$branch)
    Assert-NoLegacyLock
    $state = Read-ControlState
    Assert-Phase $state @($PHASE_IDLE) | Out-Null

    if (-not $ExecutionOwner) {
        Write-Bad 'prepare requires -EvidencePlanPath and -ExecutionOwner'
        return $EXIT_ILLEGAL
    }
    $script:PlanPath = Resolve-PlanPath
    if (-not $script:PlanPath) {
        Write-Bad 'prepare requires -EvidencePlanPath and -ExecutionOwner'
        Write-Host '        (-OutputRoot may stand in for -EvidencePlanPath)' -ForegroundColor Gray
        return $EXIT_ILLEGAL
    }
    if ($EvidenceBundlePath) {
        Write-Bad '-EvidenceBundlePath is valid only for verify'
        return $EXIT_ILLEGAL
    }
    if (-not (Test-ExternalOutput $script:PlanPath 'T3 EvidencePlan')) { return $EXIT_ILLEGAL }

    $returnBranch = Get-CheckedOutBranch
    if (-not (Invoke-Preflight -branch $branch)) { return $EXIT_BLOCKED }
    if (-not $returnBranch -or (Get-CheckedOutBranch) -cne $returnBranch) {
        Write-Bad 'integration return branch changed during preflight'
        return $EXIT_BLOCKED
    }

    Write-Step "fetch $Remote while on return branch '$returnBranch'"
    Invoke-Git @('fetch', $Remote) -AllowFail | Out-Null
    if ($script:LastGitExit -ne 0) {
        Write-Bad "fetch $Remote failed; still on return branch '$returnBranch'"
        return $EXIT_BLOCKED
    }
    if ((Get-CheckedOutBranch) -cne $returnBranch) {
        Write-Bad 'integration return branch changed during fetch'
        return $EXIT_BLOCKED
    }
    <# D14 + concept 2.3: the last point at which nothing has been mutated yet and
       origin/master is already fresh. Both checks are read-only, so a block here
       leaves the worktree exactly as the fetch found it. #>
    if (-not (Test-TargetIntegrity $branch)) {
        return $EXIT_BLOCKED
    }
    if (Get-DepSurfaceProblem -branch $branch -base ($Remote + '/' + $MasterRef)) {
        return $EXIT_BLOCKED
    }
    <# Runs BEFORE acquisition on purpose: this is the one gate that may still
       fast-forward the return branch, and a run must not record a pre-run SHA it
       is about to move itself. On a ff it blocks and demands a retry, so the
       acquiring run always sees a settled return branch. #>
    if (-not (Test-ReturnBranchFreshness $returnBranch)) {
        return $EXIT_BLOCKED
    }

    <# D3 acquisition, placed at the mutation boundary: from here the run owns the
       lane, and D16 has a recorded return branch and pre-run SHA to restore to.
       The pre-BL-129 lock was created only AFTER a successful merge, which left
       every failure between switch and fingerprint with no record at all. #>
    Write-Step 'acquire control state'
    $state = New-ControlState -Kind $KIND_INTEGRATE -Phase $PHASE_INTEGRATING `
        -Lane $script:Root -Branch $branch -ReturnBranch $returnBranch `
        -Hashes (New-StateHashes $branch $returnBranch)
    $state.run_id = $script:InvocationRunId
    if (-not (New-ControlStateAcquisition $state)) {
        Write-Bad "another run acquired the control state first: $script:StatePath"
        return $EXIT_BLOCKED
    }
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    Write-Ok "run $($state.run_id) acquired (return branch $returnBranch at $($state.state_hashes.return_tip))"

    Write-Step "switch to $MasterRef"
    $switched = Invoke-Git @('switch', $MasterRef) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "could not switch to $MasterRef"
        Write-GitDetail $switched
        if (-not (Invoke-AbortContract $state)) { return $EXIT_BLOCKED }
        return $EXIT_BLOCKED
    }

    Write-Step "fast-forward $MasterRef"
    $ff = Invoke-Git @('merge', '--ff-only', ($Remote + '/' + $MasterRef)) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "$MasterRef could not be fast-forwarded - diverged from $Remote"
        Write-GitDetail $ff
        if (-not (Invoke-AbortContract $state)) { return $EXIT_BLOCKED }
        return $EXIT_BLOCKED
    }
    $masterSha = Invoke-Git @('rev-parse', $MasterRef)
    Write-Ok "$MasterRef at $masterSha"

    Write-Step "merge $branch --no-ff --no-commit"
    $merged = Invoke-Git @('merge', '--no-ff', '--no-commit', $branch) -AllowFail
    if ($script:LastGitExit -ne 0) {
        <# D14 makes a content conflict structurally unreachable here, but a merge
           can still fail for reasons that are not conflicts - a held index lock,
           an untracked file in the way. Both land here and both are restored by
           the same D16 contract, which is why it tolerates "no merge to abort". #>
        Write-Bad "merge $branch failed - restoring return branch '$returnBranch'"
        Write-GitDetail $merged
        if (-not (Invoke-AbortContract $state)) { return $EXIT_BLOCKED }
        Write-Host "phase: $PHASE_ABORTED (run closed)" -ForegroundColor Yellow
        return $EXIT_CONFLICT
    }

    $candidate = Get-CandidateFingerprint
    if (-not $candidate) {
        if (-not (Invoke-AbortContract $state)) { return $EXIT_BLOCKED }
        Write-Host "phase: $PHASE_ABORTED (run closed)" -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    $payload.candidate = $candidate
    $state.state_hashes = New-StateHashes $branch $returnBranch
    Write-ControlState $state
    Write-Ok "candidate fingerprint $($candidate.Substring(0,12))"

    Write-Step 'create fresh candidate-bound T3 EvidencePlan'
    if (-not (Invoke-T3Plan $state)) {
        if (-not (Invoke-AbortContract $state)) { return $EXIT_BLOCKED }
        Write-Host "phase: $PHASE_ABORTED (run closed)" -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    <# The pause point: what the next command binds to is re-read here, after the
       last mutation, not inherited from the acquisition snapshot (D5). #>
    $state.state_hashes = New-StateHashes $branch $returnBranch
    Write-ControlState $state
    Write-Host "phase: $PHASE_INTEGRATING" -ForegroundColor Green
    Write-Host ""
    Write-Host "Next: execute each printed T3 batch with 'python -m Gepetto.E3.quality.integration execute'," -ForegroundColor Gray
    Write-Host "      assemble receipts with the integration 'assemble' command, then verify the bundle." -ForegroundColor Gray
    return $EXIT_OK
}

function Cmd-Verify {
    Assert-NoLegacyLock
    $state = Read-ControlState
    Assert-Phase $state @($PHASE_INTEGRATING) | Out-Null
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    $problems = @()
    if (-not (Get-ValidatedReturnBranch $state)) {
        Write-Bad 'control state has no valid non-master return branch'
        return $EXIT_ILLEGAL
    }
    if ($null -eq $payload.plan -or -not $payload.plan.plan_digest -or -not $payload.plan.catalog_digest) {
        Write-Bad 'control state has no candidate-bound T3 EvidencePlan'
        return $EXIT_ILLEGAL
    }
    if ($payload.policy -ne $PRODUCTION_T3_POLICY) {
        Write-Bad 'control state does not carry the mandatory production T3 policy'
        return $EXIT_ILLEGAL
    }
    if (-not $EvidenceBundlePath -or -not $ExecutionOwner) {
        Write-Bad 'verify requires -EvidenceBundlePath and -ExecutionOwner'
        Write-Host '        (-EvidencePlanPath is optional: the run recorded its plan path)' -ForegroundColor Gray
        return $EXIT_ILLEGAL
    }
    <# The plan path is a RECORDED fact of the run, so verify does not need it
       retyped - and if it is retyped it must agree. Re-pointing verify at a
       different plan file is the transcription vector this BL exists to close. #>
    $recordedPlan = [string]$payload.plan.path
    if ($EvidencePlanPath) {
        $given = [System.IO.Path]::GetFullPath($EvidencePlanPath)
        if ($given -ne $recordedPlan) {
            Write-Bad '-EvidencePlanPath does not match the plan this run locked'
            Write-Host "        recorded: $recordedPlan" -ForegroundColor Red
            Write-Host "        given:    $given" -ForegroundColor Red
            return $EXIT_BLOCKED
        }
    }
    $script:PlanPath = $recordedPlan

    Write-Step 'verify staged candidate'

    $current = Get-CandidateFingerprint
    if ($current -ne $payload.candidate) {
        $problems += 'candidate fingerprint changed since prepare'
        Write-Bad 'candidate fingerprint changed since prepare'
    } else {
        Write-Ok 'candidate fingerprint unchanged'
    }

    $unmerged = Invoke-Git @('diff', '--name-only', '--diff-filter=U')
    if ($unmerged) {
        $problems += 'unresolved index entries'
        Write-Bad 'unresolved index entries'
    } else {
        Write-Ok 'index fully resolved'
    }

    $unstaged = Invoke-Git @('diff', '--name-only')
    if ($unstaged) {
        $problems += 'unstaged changes to tracked files'
        Write-Bad 'unstaged changes to tracked files'
    } else {
        Write-Ok 'no unstaged tracked changes'
    }

    $untracked = Invoke-Git @('ls-files', '--others', '--exclude-standard')
    if ($untracked) {
        $problems += 'new non-ignored untracked file(s)'
        Write-Bad 'new non-ignored untracked file(s)'
    } else {
        Write-Ok 'no new untracked files'
    }

    <# D5: the fetch comes first so the comparison is against the real remote, and
       every ref the run bound to is re-read - not just origin/master. An
       out-of-band commit on HEAD or on the target moves proofs this run already
       recorded just as surely as a race on master does. #>
    Write-Step "fetch $Remote (state-hash re-read)"
    Invoke-Git @('fetch', $Remote) -AllowFail | Out-Null
    if (-not (Test-StateHashBinding $state 'verify' @('head', 'target_tip', 'origin_master'))) {
        $problems += 'state-hash binding broken'
    }

    if ($problems.Count -gt 0) {
        Write-Host ""
        Write-Host "VERIFY FAILED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host "Run stays at $PHASE_INTEGRATING. Fix, or run 'abort'." -ForegroundColor Gray
        return $EXIT_BLOCKED
    }

    Write-Step 'validate candidate-bound T3 evidence bundle'
    if (-not (Invoke-T3Validation $state $current)) {
        Write-Host "Run stays at $PHASE_INTEGRATING. Fix evidence, or run 'abort'." -ForegroundColor Gray
        return $EXIT_BLOCKED
    }

    $state.phase = $PHASE_VERIFIED
    $state.state_hashes = New-StateHashes ([string]$payload.branch) ([string]$payload.return_branch)
    Write-ControlState $state
    $script:ReceiptPath = [System.IO.Path]::GetFullPath($EvidenceBundlePath)
    Write-Host "phase: $PHASE_VERIFIED" -ForegroundColor Green
    Write-Host ""
    Write-Host "Operator commands (this tool never runs them):" -ForegroundColor Gray
    Write-Host "  git -C $script:Root commit --no-edit" -ForegroundColor White
    Write-Host "  git -C $script:Root push $Remote $MasterRef" -ForegroundColor White
    Write-Host "  .\tools\dev-lanes.ps1 release -Branch $($payload.branch)" -ForegroundColor White
    return $EXIT_OK
}

function Cmd-Abort {
    Assert-NoLegacyLock
    $state = Read-ControlState
    Assert-Phase $state @($PHASE_INTEGRATING, $PHASE_VERIFIED) | Out-Null
    Set-BoundRunId $state

    <# D16/D18: `integrate` publishes nothing - D17 permits it fetch, switch,
       fast-forward and merge, and no commit, push or delete - so abort's domain
       is the whole run right up to `release`. No state-hash gate here: abort is
       the exit from a diverged state, not another step that needs one. #>
    Write-Step 'abort run'
    if (-not (Invoke-AbortContract $state)) { return $EXIT_BLOCKED }
    Write-Host "phase: $PHASE_ABORTED (run closed and archived)" -ForegroundColor Yellow
    return $EXIT_OK
}

function Cmd-Release {
    Assert-NoLegacyLock
    $state = Read-ControlState
    Assert-Phase $state @($PHASE_VERIFIED) | Out-Null
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    $returnBranch = Get-ValidatedReturnBranch $state
    if (-not $returnBranch) {
        Write-Bad 'control state has no valid non-master return branch'
        return $EXIT_ILLEGAL
    }

    Write-Step 'release'
    $head = Invoke-Git @('rev-parse', 'HEAD')
    $parents = (Invoke-Git @('rev-list', '--parents', '-n', '1', 'HEAD')) -split "\s+"
    if ($parents.Count -lt 3) {
        Write-Bad "HEAD is not a merge commit - the operator's merge commit is missing"
        Write-Host "        Run 'git commit --no-edit' first, then release." -ForegroundColor Gray
        return $EXIT_BLOCKED
    }
    <# D5 at the one pause point where HEAD is SUPPOSED to have moved: the
       operator's commit is the expected mutation, so the binding is proven
       through the merge commit's parents instead of through HEAD itself. Both
       recorded SHAs are checked - a merge of the right master with the wrong
       target tip is exactly as wrong as the reverse. #>
    if ($parents[1] -ne $state.state_hashes.head) {
        Write-Bad "merge commit's first parent $($parents[1]) != the master this run tested $($state.state_hashes.head)"
        return $EXIT_BLOCKED
    }
    if ($parents[2] -ne $state.state_hashes.target_tip) {
        Write-Bad "merge commit's second parent $($parents[2]) != the target tip this run merged $($state.state_hashes.target_tip)"
        return $EXIT_BLOCKED
    }
    Write-Ok "merge commit $head on top of the tested master, carrying the verified target tip"

    $current = Get-CandidateFingerprint
    if ($current -ne $payload.candidate) {
        Write-Bad 'released tree does not match the verified candidate fingerprint'
        return $EXIT_BLOCKED
    }
    Write-Ok 'candidate fingerprint matches'

    Close-ControlState $state $PHASE_RELEASED | Out-Null
    Write-Host "phase: $PHASE_RELEASED (run closed and archived)" -ForegroundColor Green
    Write-Host ""
    Write-Host "Leave master:" -ForegroundColor Gray
    Write-Host "  git -C $script:Root switch $returnBranch" -ForegroundColor White
    return $EXIT_OK
}

# ============================================================================
# recovery (D6)
# ============================================================================

function Test-RecordedOwner($owner) {
    <#
        Is the process that acquired this run still running? Three fields decide
        it and elapsed time decides nothing: a run that paused overnight is not
        abandoned, and a run whose PID was recycled ten seconds ago is.

        Decided=$false means "cannot prove either way", which is a refusal, not a
        default. Alive=$true is the other refusal. Only a PROVEN dead owner opens
        the door, and even then the Git inspection still has to agree.
    #>
    $mine = Get-OwnerIdentity
    $recordedHost = [string]$owner.host
    if ($recordedHost -ine $mine.host) {
        return [pscustomobject]@{
            Decided = $false; Alive = $false
            Reason  = "owner recorded on host '$recordedHost'; liveness is not inspectable from '$($mine.host)'"
        }
    }
    $recordedPid = 0
    if (-not [int]::TryParse([string]$owner.pid, [ref]$recordedPid) -or $recordedPid -le 0) {
        return [pscustomobject]@{
            Decided = $false; Alive = $false
            Reason  = "owner pid '$($owner.pid)' is not a pid"
        }
    }
    $process = Get-Process -Id $recordedPid -ErrorAction SilentlyContinue
    if ($null -eq $process) {
        return [pscustomobject]@{
            Decided = $true; Alive = $false
            Reason  = "pid $recordedPid is not running"
        }
    }
    $recordedStart = [string]$owner.process_start_time
    $liveStart = ''
    try {
        $liveStart = $process.StartTime.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss.fffZ')
    } catch {
        $liveStart = ''
    }
    if (-not $liveStart) {
        return [pscustomobject]@{
            Decided = $false; Alive = $false
            Reason  = "pid $recordedPid is running but its start time is not readable"
        }
    }
    $parsedRecorded = [datetime]::MinValue
    $culture = [System.Globalization.CultureInfo]::InvariantCulture
    $styles = [System.Globalization.DateTimeStyles]::AdjustToUniversal -bor
              [System.Globalization.DateTimeStyles]::AssumeUniversal
    if (-not [datetime]::TryParse($recordedStart, $culture, $styles, [ref]$parsedRecorded)) {
        return [pscustomobject]@{
            Decided = $false; Alive = $false
            Reason  = "recorded process_start_time '$recordedStart' is unreadable, so pid $recordedPid cannot be identified"
        }
    }
    $parsedLive = [datetime]::Parse($liveStart, $culture, $styles)
    <# Two clocks and two APIs wrote these stamps; a second of slack keeps a
       formatting difference from being reported as a different process, and a
       recycled PID is never a second old. #>
    if ([math]::Abs(($parsedLive - $parsedRecorded).TotalSeconds) -le 1.5) {
        return [pscustomobject]@{
            Decided = $true; Alive = $true
            Reason  = "pid $recordedPid is running and started at $liveStart, as recorded"
        }
    }
    return [pscustomobject]@{
        Decided = $true; Alive = $false
        Reason  = ("pid $recordedPid is running but started at $liveStart, not the recorded " +
                   "$recordedStart - the recorded process is gone and its pid was reused")
    }
}

function Show-GitResidue {
    <# The second half of D6's proof. A dead owner says the run has no process; it
       says nothing about what the run left in the worktree, and recovering a lock
       without looking would hand the next command a repository mid-merge. #>
    $indexState = Get-IndexStateClass
    Write-Field 'LIVE_BRANCH' (Get-CheckedOutBranch)
    Write-Field 'LIVE_HEAD' (Get-RefSha 'HEAD')
    Write-Field 'LIVE_INDEX_STATE' $indexState
    if (Test-CleanWorktree) {
        Write-Field 'LIVE_WORKTREE' 'CLEAN'
    } else {
        Write-Field 'LIVE_WORKTREE' 'DIRTY'
    }
    return $indexState
}

function Convert-LegacyLock {
    <# The named migration Assert-NoLegacyLock points at. Everything the legacy
       file actually recorded is carried over; everything it never recorded is
       re-derived from live Git and PRINTED, so no hash is adopted silently
       (D5). The legacy file is archived, never deleted. #>
    $legacy = Get-LegacyLockPath
    Write-Step 'migrate legacy integration lock'
    try {
        $old = Get-Content -LiteralPath $legacy -Raw | ConvertFrom-Json
    } catch {
        Write-Bad "legacy lock is unreadable/corrupt: $legacy"
        Write-Host '        Nothing can be migrated from it. Inspect it by hand.' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    if (Test-Path -LiteralPath $script:StatePath) {
        Write-Bad 'both a legacy lock and an active control state exist'
        Write-Host "        legacy:  $legacy" -ForegroundColor Red
        Write-Host "        control: $script:StatePath" -ForegroundColor Red
        Write-Host '        Two runs cannot be active. Resolve by hand; nothing was changed.' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    $branch = ''
    $returnBranch = ''
    if ($null -ne $old.PSObject.Properties['branch']) { $branch = ([string]$old.branch).Trim() }
    if ($null -ne $old.PSObject.Properties['return_branch']) { $returnBranch = ([string]$old.return_branch).Trim() }
    $phase = ''
    if ($null -ne $old.PSObject.Properties['phase']) { $phase = ([string]$old.phase).Trim() }
    if (@($PHASE_INTEGRATING, $PHASE_VERIFIED) -notcontains $phase) {
        Write-Bad "legacy lock is in phase '$phase', which is not a continuable run"
        Write-Host "        Remove it by hand once you have checked the worktree: $legacy" -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    if (-not (Test-LocalBranch $returnBranch)) {
        Write-Bad "legacy lock's return branch '$returnBranch' is not a valid local branch"
        return $EXIT_BLOCKED
    }

    $hashes = New-StateHashes $branch $returnBranch
    Write-Warn 'the legacy lock recorded no state hashes; these are RE-DERIVED from live Git now:'
    foreach ($field in @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state')) {
        Write-Field ('MIGRATED_' + $field.ToUpperInvariant()) ([string]$hashes.$field)
    }
    Write-Warn 'the pre-run SHA D16 restores to is therefore the CURRENT return-branch tip, not a recorded one'

    $state = New-ControlState -Kind $KIND_INTEGRATE -Phase $phase -Lane $script:Root `
        -Branch $branch -ReturnBranch $returnBranch -Hashes $hashes
    $state.run_id = $script:InvocationRunId
    $payload = Get-StatePayload $state
    if ($null -ne $old.PSObject.Properties['candidate']) { $payload.candidate = $old.candidate }
    if ($null -ne $old.PSObject.Properties['t3_policy']) { $payload.policy = $old.t3_policy }
    if ($null -ne $old.PSObject.Properties['t3_plan_digest'] -and $old.t3_plan_digest) {
        $payload.plan = [pscustomobject]@{
            path           = ''
            plan_digest    = $old.t3_plan_digest
            catalog_digest = $old.t3_catalog_digest
        }
        Write-Warn 'the legacy lock recorded no plan PATH; pass -EvidencePlanPath to verify'
    }
    if (-not (New-ControlStateAcquisition $state)) {
        Write-Bad "another run acquired the control state during migration: $script:StatePath"
        return $EXIT_BLOCKED
    }
    Set-BoundRunId $state

    $archiveDir = Join-Path (Get-CommonDir) $CONTROL_ARCHIVE_DIR
    if (-not (Test-Path -LiteralPath $archiveDir)) {
        New-Item -ItemType Directory -Path $archiveDir -Force | Out-Null
    }
    $archived = Join-Path $archiveDir ($LEGACY_LOCK_NAME + '.migrated-' + ($script:InvocationRunId -replace '[^0-9A-Za-z._-]', '-'))
    Move-Item -LiteralPath $legacy -Destination $archived -Force
    Write-Ok "legacy lock archived: $archived"
    Write-Ok "run $($state.run_id) now holds the lane at phase $phase"
    Show-GitResidue | Out-Null
    return $EXIT_OK
}

function Cmd-RecoverLock {
    <#
        D6: recovery, not override. This command answers exactly one question -
        may this lane's control state change hands - and it answers it with the
        owner triple plus live Git, never with a timeout. It re-owns; it never
        decides what happens next. `abort` (and, from AP-7, `resume`) do that,
        and they run their full normal guard pass.
    #>
    if (Test-Path -LiteralPath (Get-LegacyLockPath)) {
        return (Convert-LegacyLock)
    }
    $state = Read-ControlState
    if ($null -eq $state) {
        Write-Bad "no active run to recover: $script:StatePath"
        return $EXIT_ILLEGAL
    }
    Set-BoundRunId $state
    if ($null -eq (Get-StatePayload $state)) {
        Write-Bad "active run has operation_kind '$($state.operation_kind)', which this build cannot act on"
        return $EXIT_ILLEGAL
    }

    Write-Step "inspect run $($state.run_id) (phase $($state.phase))"
    $verdict = Test-RecordedOwner $state.owner
    Write-Field 'OWNER_PID' ([string]$state.owner.pid)
    Write-Field 'OWNER_HOST' ([string]$state.owner.host)
    Write-Field 'OWNER_STARTED' ([string]$state.owner.process_start_time)
    Write-Field 'OWNER_VERDICT' $verdict.Reason
    $indexState = Show-GitResidue

    if (-not $verdict.Decided) {
        Write-Bad 'the recorded owner cannot be PROVEN gone - the lock does not change hands'
        Write-Host '        Elapsed time is never evidence here (D6).' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    if ($verdict.Alive) {
        Write-Bad 'the recorded owner is still running - the lock does not change hands'
        Write-Host '        Let that run finish, or stop it, before recovering.' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    $recordedIndex = ''
    if ($null -ne $state.state_hashes.PSObject.Properties['index_state']) {
        $recordedIndex = [string]$state.state_hashes.index_state
    }
    if ($indexState -cne $recordedIndex) {
        Write-Bad "live merge/index state '$indexState' is not the '$recordedIndex' this run recorded"
        Write-Host '        The owner is gone but the repository is not where the run left it;' -ForegroundColor Yellow
        Write-Host '        that is out-of-band Git and is never adopted (D5). Resolve by hand.' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    $state.owner = Get-OwnerIdentity
    Write-ControlState $state
    Write-Ok "owner proven gone; run $($state.run_id) re-owned by pid $($state.owner.pid)"
    Write-Host ""
    Write-Host 'Recovery is not a decision. Choose one, and it runs the full guard pass:' -ForegroundColor Gray
    Write-Host "  .\tools\dev-lanes.ps1 abort -RepoRoot $script:Root" -ForegroundColor White
    Write-Host "  .\tools\dev-lanes.ps1 verify -RepoRoot $script:Root ..." -ForegroundColor White
    return $EXIT_OK
}

# ============================================================================
# main
# ============================================================================

# D8: minted before anything can refuse, so even an invocation that never reaches
# a control state carries an identity the orchestrator can correlate. Once a run
# is read or acquired, Set-BoundRunId promotes the RUN's id over this one.
$script:InvocationRunId = 'run:' + [guid]::NewGuid().ToString('N')
$script:BoundRunId = ''
$script:ReceiptPath = ''
$script:PlanPath = ''
$script:LastGitExit = 0
# Assigned only on the branches that take them, but read unconditionally when
# status reports itself - and Set-StrictMode 2.0 throws on an unassigned read.
$script:FetchPerformed = $false
$script:FetchRefused = $false

if (-not (Test-Path -LiteralPath $RepoRoot -PathType Container)) {
    Write-Bad "repo root not found: $RepoRoot"
    $script:Root = $RepoRoot
    $script:StatePath = ''
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
$script:Root = (Resolve-Path -LiteralPath $RepoRoot).Path

try {
    $script:StatePath = Get-ControlStatePath
} catch {
    Write-Bad "not a git repository: $script:Root"
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}

if (-not $Branch) {
    $Branch = Invoke-Git @('rev-parse', '--abbrev-ref', 'HEAD')
}

if (($Command -notin @('prepare', 'verify')) -and
    ($EvidencePlanPath -or $EvidenceBundlePath -or $OutputRoot -or $ExecutionOwner)) {
    Write-Bad "T3 evidence parameters are not valid for '$Command'"
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
if ($Command -cne 'recover' -and $RecoveryAction) {
    Write-Bad "a recovery action is valid only for 'recover'"
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
if ($Command -ceq 'recover' -and -not $RecoveryAction) {
    Write-Bad "recover requires an action: lock"
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}

# One try around the dispatch, so an unexpected exception is a REPORTED crash
# rather than a raw PowerShell trace with no result block behind it. The exit
# code stays 1, exactly what an unhandled exception produced before; RESULT is
# what separates the two (D8).
try {
    $code = $EXIT_ILLEGAL
    switch ($Command) {
        'status'    { $code = Cmd-Status }
        'preflight' {
            if (Invoke-Preflight -branch $Branch) { $code = $EXIT_OK } else { $code = $EXIT_BLOCKED }
        }
        'prepare'   { $code = Cmd-Prepare -branch $Branch }
        'verify'    { $code = Cmd-Verify }
        'abort'     { $code = Cmd-Abort }
        'release'   { $code = Cmd-Release }
        'recover'   { $code = Cmd-RecoverLock }
    }
} catch {
    Write-Bad "unexpected controller failure: $($_.Exception.Message)"
    Write-Host "        $($_.ScriptStackTrace)" -ForegroundColor Gray
    Exit-Controller -Code $EXIT_BLOCKED -Result 'ERROR'
}

$result = 'BLOCKED'
if ($code -eq $EXIT_OK) { $result = 'PASS' }
Exit-Controller -Code $code -Result $result -ReceiptPath $script:ReceiptPath
