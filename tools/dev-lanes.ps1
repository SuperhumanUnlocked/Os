<#
.SYNOPSIS
    Fail-closed lifecycle controller for parallel development lanes.

.DESCRIPTION
    Serialises every lane transition through a control state shared by all
    worktrees of one repository, so the operator stops being the data bus
    between one command's output and the next one's arguments.

    Run state lives in a discriminated control state in the git common dir,
    acquired by exclusive create and rewritten atomically thereafter; exactly one
    run is active and terminal runs are archived out of the active slot.

    States: IDLE -> INTEGRATING -> VERIFIED -> RELEASED
            IDLE -> ASSIGNING -> ASSIGN_LOCAL_CREATED_PENDING_PUSH -> ASSIGNED
            IDLE -> SYNC_PREPARING -> SYNC_PREPARED
                                   -> SYNC_COMMITTED_PENDING_PUSH -> SYNCED
                    SYNC_PREPARING -> SYNC_CONFLICT -> SYNC_PREPARED
                                      (after the human resolution)
            IDLE -> RETIRING -> RETIRE_REMOTE_DELETED_PENDING_LOCAL_DELETE
                                   -> RETIRED
            INTEGRATING/VERIFIED/SYNC_PREPARING/SYNC_PREPARED/SYNC_CONFLICT
                                   -> ABORTED -> IDLE
    A command invoked in an illegal phase is a hard error and leaves the control
    state untouched. Every terminal path prints RESULT/EXIT_CODE/RUN_ID/
    RECEIPT_PATH, with EXIT_CODE 0 PASS / 2 BLOCKED / 3 ERROR (1 FAIL is
    reserved: this tool renders no verdict).

    MUTATION MATRIX (D17) - the invariant this header used to state as a blanket
    "never commits, pushes, resets, cleans, stashes, forces, or resolves
    conflicts" no longer holds and is replaced by per-command precision: the
    lifecycle commands publish by design, and a blanket claim the implementation
    contradicts is worse than no claim at all. Each command may perform exactly
    the mutations listed for it; anything unlisted is forbidden FOR THAT COMMAND.

      status          fetch --prune <remote>, and only with -Fetch
      preflight       (none)
      assign          fetch --prune <remote>
                      switch -c <new-branch> --no-track <remote>/<master>
                      push -u <remote> <new-branch>
      sync prepare    fetch <remote>
                      merge --no-ff --no-commit <remote>/<master>
      sync finalize   commit --no-edit
                      push <remote> <branch>            - the bound sync only
      prepare         fetch <remote>; switch <master>; merge --ff-only
                      merge --no-ff --no-commit <branch>
                      merge --ff-only <remote>/<master> on a stale return branch
      integrate start
                      everything `prepare` may do, and nothing beyond it: the
                      batch runs and the bundle assembly are child processes
      integrate elevated
                      (none - it executes one authorized batch and writes a
                      receipt outside the worktree)
      integrate continue
                      fetch <remote>          - the state-hash re-read, as verify
      verify          fetch <remote>
      abort           merge --abort; switch <recorded return branch>
      release         (none)
      retire          fetch --prune <remote>
                      push --force-with-lease=refs/heads/<branch>:<proved sha>
                           <remote> --delete <branch>
                      branch -d <branch>          - never -D, under any proof
      recover lock    control-state ownership only
      recover resume  control-state ownership only; the continuation is PRINTED,
                      never run here, so it keeps its own guard pass (D6)
      recover abort   merge --abort; switch <recorded return branch>

    The retirement delete is leased in git's compare-and-swap form: the SHA the
    run PROVED is sent as the expected old value and the receiving side refuses
    the delete unless the ref still holds it. That is not an unleased force-push
    and is not covered by the row below; the bare --force-with-lease form is,
    because it leases against a remote-tracking ref this command's own fetch has
    just rewritten.

    FORBIDDEN FOR EVERY COMMAND, without exception:
      reset --hard | clean | stash | unleased force-push | branch -D

    Commit and push lines the controller does not own are PRINTED for the
    operator to run; integration still commits and pushes nothing.

    Prepare always creates and locks a fresh candidate-bound T3 EvidencePlan.
    Authorized batches are executed and assembled between prepare and verify.
    Verify independently validates the exact complete IntegrationBundle before
    the candidate can enter VERIFIED.

    `integrate start` is that same ladder driven end to end (D9): it prepares,
    then runs every batch THIS shell's measured privilege authorizes, and for the
    rest prints one command whose only value is the run id - the run already holds
    the fingerprint, the plan path, the policy, the owner and the batch id, so
    none of them is transported by hand again. The fully resolved arguments are
    echoed beside it, marked display-only, because a value that can be copied is a
    value that can be mistyped. `integrate elevated` executes the handed-off
    batches in the shell that holds the privilege; `integrate continue` finds the
    receipts through the run's own payload convention, assembles and verifies. A
    plan with no elevated batch never pauses at all.

    The pause is not a new phase: the run stays INTEGRATING with per-batch state,
    so `abort`, `recover` and the T3 CLI's own control-state check keep working
    across it unchanged, and out-of-band Git during the wait is caught by the same
    D5 binding every other continuation proves.

    Published mutations get declared intermediate phases (D18):
    ASSIGN_LOCAL_CREATED_PENDING_PUSH, SYNC_COMMITTED_PENDING_PUSH and
    RETIRE_REMOTE_DELETED_PENDING_LOCAL_DELETE allow only verified continuation
    or escalation - never automatic rollback, because a mutation that may already
    have reached the remote has no safe pre-run state to return to and pretending
    otherwise would fabricate one.

.PARAMETER Command
    status | preflight | assign | sync <action> | integrate <action> | prepare |
    verify | abort | release | retire | recover <action>

.PARAMETER Action
    Second positional token. `sync` takes prepare | finalize; `integrate` takes
    start | continue | elevated; `recover` takes lock | resume | abort - D6's
    three recoveries and nothing else. Deliberately not a free string, and
    validated against the command it follows.

.PARAMETER RepoRoot
    Worktree to act on. Default: current directory.

.PARAMETER Branch
    Lane branch. Default: the branch currently checked out in -RepoRoot. `retire`
    takes no default: the branch it deletes is named explicitly or not at all.

.PARAMETER NewBranch
    assign only: the branch to create, `Lane<n>_<Type>_BL<number>_<BL_name>`.

.PARAMETER Apply
    Lifecycle and recovery commands (assign, sync, retire, recover) default to a
    preview that prints the command list and a verdict per precondition and
    mutates nothing. -Apply re-proves every precondition itself and verifies the
    postconditions; the two modes share no verdict, only the code that produces
    one (D4). For `retire`, -Apply IS the operator's confirmation of intent.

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
    `integrate start` records it, so no later step of that run asks for it again.

.PARAMETER RunId
    `integrate elevated` only, and mandatory there: the run the elevated shell is
    continuing. It is the WHOLE payload of the handoff (D9) - everything else that
    invocation needs is already recorded in the run it names - and it is checked
    against the run this repository is actually holding, so a stale or mistyped id
    is a refusal rather than a foreign execution.

.NOTES
    PowerShell 5.1 compatible: no ternary, no ?? operator, no && chaining.
#>

param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('status', 'preflight', 'assign', 'sync', 'integrate', 'prepare',
                 'verify', 'abort', 'release', 'retire', 'recover')]
    [string]$Command,

    <# The second positional token: 'sync prepare|finalize' and
       'recover lock|resume|abort'. Deliberately not a free string, and validated
       against the COMMAND below as well, because the two sets overlap in neither
       meaning nor phase and a controller that accepted the wrong pairing would be
       choosing a default where the operator named nothing. #>
    [Parameter(Position = 1)]
    [ValidateSet('lock', 'resume', 'abort', 'prepare', 'finalize',
                 'start', 'continue', 'elevated')]
    [string]$Action,

    [string]$RepoRoot = '.',

    <# Lane branch. Defaults to the branch checked out in -RepoRoot for every
       command that acts on the lane it is standing in. `retire` is the exception
       and refuses the default outright: it deletes what it is given, so the name
       is required rather than inferred. #>
    [string]$Branch,

    <# assign only. A separate parameter from -Branch on purpose: -Branch names a
       branch that exists (and defaults to the checked-out one), while this names
       one that must NOT exist yet. Collapsing them would make the difference
       between "act on" and "create" a matter of context. #>
    [string]$NewBranch,

    [string]$CanonicalPython,
    [string]$MasterRef = 'master',
    [string]$Remote = 'origin',
    [string]$EvidencePlanPath,
    [string]$EvidenceBundlePath,
    [string]$OutputRoot,
    [string]$ExecutionOwner,

    <# `integrate elevated` only. The single value the D9 handoff transports, and
       the only one it needs to: everything else that invocation requires is
       recorded in the run this names. #>
    [string]$RunId,

    <# status only. Performs exactly one named mutation - fetch --prune <remote> -
       and is refused outright while an integration run is in flight (D10). #>
    [switch]$Fetch,

    <# D4, lifecycle commands only. Without it they print what they would do and
       touch nothing; with it they re-prove every precondition themselves. The
       preview never hands the apply a verdict - only the same function does. #>
    [switch]$Apply
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$CONTROL_SCHEMA_VERSION = 1
$CONTROL_STATE_NAME = 'gepetto-run-state.json'
$CONTROL_ARCHIVE_DIR = 'gepetto-run-archive'
$LEGACY_LOCK_NAME = 'gepetto-integration.lock'
$KIND_INTEGRATE = 'integrate'
$KIND_ASSIGN = 'assign'
$KIND_SYNC = 'sync'
$KIND_RETIRE = 'retire'
$KNOWN_KINDS = @($KIND_INTEGRATE, $KIND_ASSIGN, $KIND_SYNC, $KIND_RETIRE)
$PHASE_IDLE = 'IDLE'
$PHASE_INTEGRATING = 'INTEGRATING'
$PHASE_VERIFIED = 'VERIFIED'
$PHASE_RELEASED = 'RELEASED'
$PHASE_ABORTED = 'ABORTED'
$PHASE_ASSIGNING = 'ASSIGNING'
$PHASE_ASSIGN_PENDING_PUSH = 'ASSIGN_LOCAL_CREATED_PENDING_PUSH'
$PHASE_ASSIGNED = 'ASSIGNED'
$PHASE_SYNC_PREPARING = 'SYNC_PREPARING'
$PHASE_SYNC_PREPARED = 'SYNC_PREPARED'
$PHASE_SYNC_CONFLICT = 'SYNC_CONFLICT'
$PHASE_SYNC_PENDING_PUSH = 'SYNC_COMMITTED_PENDING_PUSH'
$PHASE_SYNCED = 'SYNCED'
$PHASE_RETIRING = 'RETIRING'
$PHASE_RETIRE_PENDING_LOCAL = 'RETIRE_REMOTE_DELETED_PENDING_LOCAL_DELETE'
$PHASE_RETIRED = 'RETIRED'
<# D18. A run in one of these has performed a mutation that may already have
   reached the remote, so there is no pre-run state to return to: only verified
   continuation or escalation, never abort and never rollback. #>
$PENDING_PHASES = @($PHASE_ASSIGN_PENDING_PUSH, $PHASE_SYNC_PENDING_PUSH,
                    $PHASE_RETIRE_PENDING_LOCAL)
<# D16's domain, named once and read by both `abort` and `recover abort`: the
   phases whose run has published nothing, so a pre-run state still exists to be
   restored. Everything else is D18's - continuation or escalation. #>
$ABORTABLE_PHASES = @($PHASE_INTEGRATING, $PHASE_VERIFIED, $PHASE_SYNC_PREPARING,
                      $PHASE_SYNC_PREPARED, $PHASE_SYNC_CONFLICT)
$PRODUCTION_T3_POLICY = 'require_full_pytest'

<# Which command opened the integrate run. `prepare` leaves the operator driving
   the T3 CLI by hand (master.md 6.4); `integrate start` owns the whole ladder, so
   its run has a continuation the other one does not - and offering that
   continuation to a hand-driven run would promise receipts nothing ever wrote. #>
$ENTRY_PREPARE = 'prepare'
$ENTRY_INTEGRATE = 'integrate'
<# The payload convention under -OutputRoot (D3): a run's evidence plan, its
   per-batch receipts and its bundle share one directory, so no evidence path is
   ever an argument anyone has to compose. #>
$RECEIPT_NAME_PREFIX = 'receipt-'
$BUNDLE_NAME = 'evidence-bundle.json'
$PRIVILEGE_STANDARD = 'standard'
$PRIVILEGE_ELEVATED = 'elevated'
<# Per-batch state: the granularity `status` reports and the orchestration reads.
   PASS means this controller ran the batch and the T3 CLI reported PASS. RECEIVED
   means a receipt sits at the run's conventional path that this controller did
   not write - evidence to be VALIDATED, never evidence to be trusted, and the
   unchanged assemble is what decides. #>
$BATCH_PENDING = 'PENDING'
$BATCH_AWAITING = 'AWAITING_ELEVATED'
$BATCH_PASS = 'PASS'
$BATCH_RECEIVED = 'RECEIVED'
$BATCH_FAIL = 'FAIL'

<# master.md 2.10.1: Lane<n>_<Type>_BL<number>_<BL_name>, underscores only. The
   <Type> token is guard-significant - Test-MaintenanceBranch reads exactly this
   segment - so the grammar names the authorized tokens instead of accepting any
   word that happens to sit in the right position. #>
$BRANCH_GRAMMAR = '^Lane(?<lane>[1-9][0-9]*)_(?<type>[A-Za-z]+)_BL(?<bl>[0-9]+)_(?<name>[A-Za-z0-9]+(_[A-Za-z0-9]+)*)$'
$BRANCH_TYPES = @('Feature', 'Maintenance')

# --- exit codes -------------------------------------------------------------
<# The exit code IS the D8 RESULT, one code per verdict and no second dialect:

     0 PASS   1 FAIL   2 BLOCKED   3 ERROR

   the same mapping tools\lane-exec.ps1 speaks, so an orchestrator reads one
   contract across the gate and the controller instead of two.

   1 is reserved and never returned here: FAIL is a rendered verdict and this
   tool renders none - it completes, refuses, or crashes.

   A refusal is a refusal whichever guard produced it, so BLOCKED has exactly one
   code. The two names below are call-site intent, not two outcomes: EXIT_BLOCKED
   reads as "a precondition said no", EXIT_ILLEGAL as "wrong phase, or an
   invocation that never made sense". A merge conflict had a third code and a
   third name until the contract was unified; it was always a refusal, and it is
   EXIT_BLOCKED now. #>
$EXIT_OK = 0
$EXIT_BLOCKED = 2     # a precondition said no
$EXIT_ILLEGAL = 2     # wrong phase / bad invocation - the same verdict, named
$EXIT_ERROR = 3       # the controller itself failed

# ============================================================================
# helpers
# ============================================================================

function Write-Step($msg) { Write-Host "[*] $msg" -ForegroundColor Cyan }
function Write-Ok($msg) { Write-Host "  [OK] $msg" -ForegroundColor Green }
function Write-Warn($msg) { Write-Host "  [WARN] $msg" -ForegroundColor Yellow }
function Write-Bad($msg) { Write-Host "  [BLOCK] $msg" -ForegroundColor Red }

function Write-ResultLine {
    <#
        The verdict line, coloured: green PASS, red FAIL and BLOCKED, yellow
        ERROR. Cosmetic, and only that - the verdict becomes recognisable at a
        glance instead of after finding and reading one word among four lines.

        The colour is console STATE, never bytes. The write itself is the same
        Write-Host it always was; the console attribute is set around it and
        restored after it, so a redirected or piped run - which is how the
        orchestrator and every drill read this block - captures exactly the
        bytes it captured before. `-ForegroundColor` would hand the colour to
        the host and let the HOST choose a rendering, and on a VT terminal that
        rendering is escape sequences written into the same stream as the text.
        Both editions strip them again when the stream is redirected, so that
        spelling would capture clean today too - but that is host policy
        ($PSStyle.OutputRendering), not a property of this block, and this block
        is parsed by machine. Setting the attribute keeps the colour out of the
        stream by construction instead of by permission.

        Nothing attached to a console means no colour and no failure: the set is
        skipped when the stream is redirected, and a host that refuses it anyway
        is caught rather than turned into a crash about colour. The restore runs
        in `finally`, so not even an exception mid-write can leak green into the
        operator's next prompt.
    #>
    param(
        [Parameter(Mandatory = $true)]
        [ValidateSet('PASS', 'FAIL', 'BLOCKED', 'ERROR')]
        [string]$Result
    )
    $colour = switch ($Result) {
        'PASS' { [ConsoleColor]::Green }
        'FAIL' { [ConsoleColor]::Red }
        'BLOCKED' { [ConsoleColor]::Red }
        'ERROR' { [ConsoleColor]::Yellow }
    }
    $restore = $null
    if (-not [Console]::IsOutputRedirected) {
        try {
            $restore = [Console]::ForegroundColor
            [Console]::ForegroundColor = $colour
        } catch {
            $restore = $null
        }
    }
    try {
        Write-Host "RESULT=$Result"
    } finally {
        if ($null -ne $restore) {
            try { [Console]::ForegroundColor = $restore } catch { }
        }
    }
}

function Exit-Controller {
    <#
        D8: the single terminal exit of this controller. Every command path ends
        here - PASS, refusal, or crash - so an orchestrator reads four fields
        instead of guessing from prose, and a refusal is distinguishable from a
        red run by more than an exit code nobody sees.

        Four short self-contained lines: Windows PowerShell 5.1 hard-wraps
        console output mid-phrase, so no fact may share a line with another.

        RESULT and the exit code now say the same thing: 0 PASS, 2 BLOCKED,
        3 ERROR, with 1 (FAIL) reserved for a rendered verdict this tool never
        produces. Both are printed anyway - the block is what an orchestrator
        parses, and a shell that swallows the code (`pwsh -Command` collapses any
        non-zero to 1) must not be able to lose the verdict with it.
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
    Write-ResultLine -Result $Result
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
       sibling payload, it never reshapes what is above it.

       lane/branch/return_branch are the substrate EVERY kind carries, because
       the shared machinery reads them by name: New-StateHashes binds a target
       and a return tip, and Invoke-AbortContract restores that return branch.
       -Extra carries the kind's own fields (concept sec.3: integrate ->
       candidate/plan/policy/batches, assign -> new-branch/upstream, sync ->
       base/index/evidence) in declaration order, so the written JSON stays
       readable rather than alphabetised. #>
    param(
        [string]$Kind, [string]$Phase, [string]$Lane,
        [string]$Branch, [string]$ReturnBranch, $Hashes,
        [System.Collections.Specialized.OrderedDictionary]$Extra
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
    }
    if ($null -ne $Extra) {
        foreach ($key in $Extra.Keys) {
            Add-Member -InputObject $payload -NotePropertyName ([string]$key) `
                -NotePropertyValue $Extra[$key]
        }
    }
    Add-Member -InputObject $state -NotePropertyName $Kind -NotePropertyValue $payload
    return $state
}

function New-IntegratePayload {
    <# The integrate payload's own fields, in the order the schema has always
       written them. Named here so the shape lives in one place instead of being
       re-typed at each construction site.

       The last four are what the orchestration needs and `prepare` leaves null: which
       command opened the run, the owner identity every later step would otherwise
       ask for again, the directory the payload convention hangs off, and the
       bundle once one exists. They are written by BOTH entry points, so the shape
       does not depend on which one ran - a state whose keys varied by entry would
       make every reader guess. #>
    return ([ordered]@{
        candidate       = $null
        plan            = $null
        policy          = $null
        batches         = @()
        entry           = $null
        execution_owner = $null
        payload_root    = $null
        bundle          = $null
    })
}

function Get-PayloadField($payload, [string]$name) {
    <# '' for a field this state does not carry. Set-StrictMode 2.0 throws on an
       unassigned property read, and a state written by an older build is a
       missing field, not a crash. #>
    if ($null -eq $payload) { return '' }
    if ($null -eq $payload.PSObject.Properties[$name]) { return '' }
    return [string]$payload.$name
}

function Set-PayloadField($payload, [string]$name, $value) {
    if ($null -eq $payload.PSObject.Properties[$name]) {
        Add-Member -InputObject $payload -NotePropertyName $name -NotePropertyValue $value
    } else {
        $payload.$name = $value
    }
}

function Get-StatePayload($state) {
    <# The discriminated half. An unknown kind yields $null, and every caller
       treats that as a refusal: a state this build cannot interpret must not be
       acted on, and guessing at its shape is how a schema stops being one. #>
    if ($null -eq $state) { return $null }
    if ($null -eq $state.PSObject.Properties['operation_kind']) { return $null }
    $kind = [string]$state.operation_kind
    if ($KNOWN_KINDS -cnotcontains $kind) { return $null }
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
    <# The legacy lock is a flat file with no run id, no owner and no state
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
    <# D8: bind the RUN before the refusal, not after it. An illegal-phase block
       is exactly the moment correlation matters - the operator ran the wrong
       command on a run that exists - and a block naming this invocation instead
       would leave that refusal unattached to the run it was about. With no state
       there is no run and the minted invocation id stands. #>
    Set-BoundRunId $state
    $current = $PHASE_IDLE
    if ($null -ne $state) { $current = [string]$state.phase }
    if ($Allowed -notcontains $current) {
        Write-Bad "illegal phase: '$script:CommandLabel' requires $($Allowed -join '/'), current phase is '$current'"
        Write-Host "        Control state untouched: $script:StatePath" -ForegroundColor Gray
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
    if ($null -ne $state -and $null -eq (Get-StatePayload $state)) {
        Write-Bad "active run has operation_kind '$($state.operation_kind)', which this build cannot act on"
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
    return $current
}

<# The `python -c` entry every T3 subcommand is reached through. `--run-id` is a
   TOP-LEVEL option of that parser, so it has to precede the subcommand, and the
   `-c` form keeps runpy out of the picture for a module that is also imported. #>
$INTEGRATION_ENTRY = 'from Gepetto.E3.quality.integration import _cli; raise SystemExit(_cli())'

function Invoke-CanonicalPython {
    <#
        One convention for every python child this controller spawns: the
        canonical interpreter, this worktree on PYTHONPATH, git's own progress
        chatter demoted from a terminating error, and the child's output relayed
        under the controller's own indent.

        PYTHONPATH is set HERE rather than demanded of the operator. A shell
        variable someone has to remember before the tool works is exactly the kind
        of transported value this BL removes - and the elevated shell the D9
        handoff opens has no way of inheriting it. The worktree is PREPENDED, never
        substituted, so an operator's own entries survive the call.

        Returns the child's exit code and its output; every caller decides what a
        non-zero code means for the step it was running.
    #>
    param([string[]]$Arguments, [switch]$Quiet)
    $py = Resolve-CanonicalPython
    if (-not (Test-Path -LiteralPath $py -PathType Leaf)) {
        Write-Bad "canonical python not found ($py)"
        return [pscustomobject]@{ Code = -1; Lines = @() }
    }
    $hadPath = Test-Path Env:\PYTHONPATH
    $previousPath = ''
    if ($hadPath) { $previousPath = [string]$env:PYTHONPATH }
    if ($previousPath) {
        $env:PYTHONPATH = $script:Root + [System.IO.Path]::PathSeparator + $previousPath
    } else {
        $env:PYTHONPATH = $script:Root
    }
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = @(& $py @Arguments 2>&1)
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
        if ($hadPath) { $env:PYTHONPATH = $previousPath }
        else { Remove-Item Env:\PYTHONPATH -ErrorAction SilentlyContinue }
    }
    if (-not $Quiet) {
        foreach ($line in $out) { Write-Host "      $line" -ForegroundColor Gray }
    }
    return [pscustomobject]@{ Code = $code; Lines = @($out) }
}

function Get-CandidateFingerprint {
    <# Python owns the one canonical staged-index fingerprint algorithm. #>
    $run = Invoke-CanonicalPython @(
        '-m', 'Gepetto.E3.quality.integration', 'fingerprint',
        '--repo-root', $script:Root
    ) -Quiet
    if ($run.Code -eq -1) {
        Write-Host '        candidate fingerprint unavailable' -ForegroundColor Yellow
        return ''
    }
    $lines = @(
        $run.Lines | ForEach-Object { ([string]$_).Trim() } |
            Where-Object { $_ }
    )
    if (
        $run.Code -ne 0 -or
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
       batch later without re-reading a file the operator may have moved, and
       enough for `status` to say where each one stands. The status starts PENDING
       for every batch including the elevated ones - `AWAITING_ELEVATED` is a
       statement about a handoff that has actually been printed, and a run that
       never reached the handoff must not claim it did. #>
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
            status    = $BATCH_PENDING
            receipt   = ''
        }
    }
    return , $records
}

function Get-BatchField($batch, [string]$name) {
    if ($null -eq $batch) { return '' }
    if ($null -eq $batch.PSObject.Properties[$name]) { return '' }
    return [string]$batch.$name
}

function Set-BatchField($batch, [string]$name, [string]$value) {
    if ($null -eq $batch.PSObject.Properties[$name]) {
        Add-Member -InputObject $batch -NotePropertyName $name -NotePropertyValue $value
    } else {
        $batch.$name = $value
    }
}

function Invoke-T3Plan($state) {
    $payload = Get-StatePayload $state
    <# D8: the controller speaks last and owns the block, so the child is handed
       this run's id and stays quiet - two blocks read as two runs. #>
    $run = Invoke-CanonicalPython @(
        '-c', $INTEGRATION_ENTRY, '--run-id', $state.run_id, 'plan',
        '--repo-root', $script:Root,
        '--candidate', $payload.candidate,
        '--execution-owner', $ExecutionOwner,
        '--policy', $PRODUCTION_T3_POLICY,
        '--master-ref', $MasterRef,
        '--output', $script:PlanPath
    )
    if ($run.Code -eq -1) {
        Write-Host '        T3 plan NOT created' -ForegroundColor Yellow
        return $false
    }
    if ($run.Code -ne 0) {
        Write-Bad "candidate-bound T3 plan creation failed (exit $($run.Code))"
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

function Invoke-T3Validation($state, [string]$candidate, [string]$owner) {
    $payload = Get-StatePayload $state
    if (-not (Test-Path -LiteralPath $script:PlanPath -PathType Leaf)) {
        Write-Bad "T3 EvidencePlan not found: $script:PlanPath"
        return $false
    }
    if (-not (Test-Path -LiteralPath $script:BundlePath -PathType Leaf)) {
        Write-Bad "T3 evidence bundle not found: $script:BundlePath"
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
    $run = Invoke-CanonicalPython @(
        '-c', $INTEGRATION_ENTRY, '--run-id', $state.run_id, 'validate',
        '--repo-root', $script:Root,
        '--candidate', $candidate,
        '--execution-owner', $owner,
        '--policy', $payload.policy,
        '--plan', $script:PlanPath,
        '--bundle', $script:BundlePath
    )
    if ($run.Code -eq -1) {
        Write-Host '        T3 bundle NOT validated' -ForegroundColor Yellow
        return $false
    }
    if ($run.Code -ne 0) {
        Write-Bad "candidate-bound T3 bundle validation failed (exit $($run.Code))"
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
       output mid-phrase, so no two facts ever share a line. #>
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
    # verdict below (concept 2.3); a skipped sync is how that went wrong before.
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
    $kind = [string]$state.operation_kind
    if ($kind -ceq $KIND_ASSIGN) {
        Write-Field 'RUN_NEW_BRANCH' ([string]$payload.new_branch)
        Write-Field 'RUN_UPSTREAM' ([string]$payload.upstream)
        Write-Field 'RUN_BASE' ([string]$payload.base)
        return
    }
    if ($kind -ceq $KIND_RETIRE) {
        Write-Field 'RUN_LOCAL_TIP' ([string]$payload.local_tip)
        Write-Field 'RUN_REMOTE_TIP' ([string]$payload.remote_tip)
        Write-Field 'RUN_LEASE' ([string]$payload.lease)
        return
    }
    if ($kind -ceq $KIND_SYNC) {
        Write-Field 'RUN_BASE' ([string]$payload.base)
        if ($null -ne $payload.index) {
            Write-Field 'RUN_SYNC_TREE' ([string]$payload.index.tree)
            Write-Field 'RUN_SYNC_MERGE_HEAD' ([string]$payload.index.merge_head)
        }
        if ($null -ne $payload.evidence) {
            Write-Field 'RUN_SYNC_VERIFICATION' ([string]$payload.evidence.verification)
        }
        if ($payload.commit) { Write-Field 'RUN_SYNC_COMMIT' ([string]$payload.commit) }
        return
    }
    if ($payload.candidate) { Write-Field 'RUN_CANDIDATE' ([string]$payload.candidate) }
    if ($payload.policy) { Write-Field 'RUN_POLICY' ([string]$payload.policy) }
    if ($payload.plan) {
        Write-Field 'RUN_PLAN_PATH' ([string]$payload.plan.path)
        Write-Field 'RUN_PLAN_DIGEST' ([string]$payload.plan.plan_digest)
        Write-Field 'RUN_CATALOG_DIGEST' ([string]$payload.plan.catalog_digest)
    }
    if (Get-PayloadField $payload 'entry') {
        Write-Field 'RUN_ENTRY' (Get-PayloadField $payload 'entry')
    }
    if (Get-PayloadField $payload 'execution_owner') {
        Write-Field 'RUN_EXECUTION_OWNER' (Get-PayloadField $payload 'execution_owner')
    }
    if (Get-PayloadField $payload 'payload_root') {
        Write-Field 'RUN_PAYLOAD_ROOT' (Get-PayloadField $payload 'payload_root')
    }
    if (Get-PayloadField $payload 'bundle') {
        Write-Field 'RUN_BUNDLE' (Get-PayloadField $payload 'bundle')
    }
    <# Per batch, not per run: during an elevated pause the run is INTEGRATING and
       the only thing that distinguishes "still running" from "waiting for a
       different shell" is this line. #>
    foreach ($batch in @($payload.batches)) {
        if ($null -eq $batch) { continue }
        Write-Field 'RUN_BATCH' ("{0} {1} {2} {3}" -f
            (Get-BatchField $batch 'id'), (Get-BatchField $batch 'provider'),
            (Get-BatchField $batch 'privilege'), (Get-BatchField $batch 'status'))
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
    Write-Field 'DECLARED' 'not asserted by this tool - see D:\Gepetto_PM (master.md 2.10, Core\Backlog.md)'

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
    <# execution.py::_external_output: evidence never lands inside the worktree
       it attests to, or the candidate would contain its own proof. #>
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
    <# -Orchestrated is `integrate start` standing here: the ladder is identical
       (D4 gives the integration commands no dry-run layer and no second dialect),
       and the switch changes only what the run RECORDS about itself and who
       prints the next step. A separate copy of this ladder would be the second
       set of guards D2 rejected. #>
    param([string]$branch, [switch]$Orchestrated)
    Assert-NoLegacyLock
    $state = Read-ControlState
    Assert-Phase $state @($PHASE_IDLE) | Out-Null

    $label = 'prepare'
    if ($Orchestrated) { $label = 'integrate start' }
    if (-not $ExecutionOwner) {
        Write-Bad "$label requires -EvidencePlanPath and -ExecutionOwner"
        return $EXIT_ILLEGAL
    }
    $script:PlanPath = Resolve-PlanPath
    if (-not $script:PlanPath) {
        Write-Bad "$label requires -EvidencePlanPath and -ExecutionOwner"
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
       The legacy lock was created only AFTER a successful merge, which left
       every failure between switch and fingerprint with no record at all. #>
    Write-Step 'acquire control state'
    $state = New-ControlState -Kind $KIND_INTEGRATE -Phase $PHASE_INTEGRATING `
        -Lane $script:Root -Branch $branch -ReturnBranch $returnBranch `
        -Hashes (New-StateHashes $branch $returnBranch) -Extra (New-IntegratePayload)
    $state.run_id = $script:InvocationRunId
    if (-not (New-ControlStateAcquisition $state)) {
        Write-Bad "another run acquired the control state first: $script:StatePath"
        return $EXIT_BLOCKED
    }
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    <# Recorded at acquisition, not at the pause: every later step of the run reads
       the owner and the payload directory from here instead of being handed them,
       and a run that died between here and the pause must still be readable. #>
    if ($Orchestrated) { Set-PayloadField $payload 'entry' $ENTRY_INTEGRATE }
    else { Set-PayloadField $payload 'entry' $ENTRY_PREPARE }
    Set-PayloadField $payload 'execution_owner' $ExecutionOwner
    Set-PayloadField $payload 'payload_root' (Split-Path -Parent $script:PlanPath)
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
        return $EXIT_BLOCKED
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
    $script:RunState = $state
    if ($Orchestrated) { return $EXIT_OK }
    Write-Host "phase: $PHASE_INTEGRATING" -ForegroundColor Green
    Write-Host ""
    Write-Host "Next: execute each printed T3 batch with 'python -m Gepetto.E3.quality.integration execute'," -ForegroundColor Gray
    Write-Host "      assemble receipts with the integration 'assemble' command, then verify the bundle." -ForegroundColor Gray
    return $EXIT_OK
}

function Cmd-Verify {
    <# -BundlePath is how `integrate continue` hands over the bundle it just
       assembled. It defaults to the operator's -EvidenceBundlePath, so the
       hand-driven path (master.md 6.4) is byte for byte the one it always was and
       the orchestrated path proves the candidate through the same function rather
       than through a second, shorter one. #>
    param([string]$BundlePath = $EvidenceBundlePath)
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
    <# The owner is a RECORDED fact of the run, so verify asks for it only when
       the run never wrote one - a state an older build opened, or one this build
       did not open at all. An explicitly given owner still wins, and still has to
       match what the catalog context was built with, or the T3 CLI refuses. #>
    $owner = $ExecutionOwner
    if (-not $owner) { $owner = Get-PayloadField $payload 'execution_owner' }
    if (-not $BundlePath -or -not $owner) {
        Write-Bad 'verify requires -EvidenceBundlePath and -ExecutionOwner'
        Write-Host '        (-EvidencePlanPath is optional: the run recorded its plan path)' -ForegroundColor Gray
        return $EXIT_ILLEGAL
    }
    $script:BundlePath = [System.IO.Path]::GetFullPath($BundlePath)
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
    if (-not (Invoke-T3Validation $state $current $owner)) {
        Write-Host "Run stays at $PHASE_INTEGRATING. Fix evidence, or run 'abort'." -ForegroundColor Gray
        return $EXIT_BLOCKED
    }

    $state.phase = $PHASE_VERIFIED
    $state.state_hashes = New-StateHashes ([string]$payload.branch) ([string]$payload.return_branch)
    Write-ControlState $state
    $script:ReceiptPath = $script:BundlePath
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
    <# D18. Named before the phase gate, because "illegal phase" would be the
       wrong answer: these runs are perfectly legal, they simply have no pre-run
       state left to return to, and the operator has to be told that rather than
       shown a list of phases abort happens to accept. #>
    if ($null -ne $state -and $PENDING_PHASES -ccontains [string]$state.phase) {
        Write-Bad "abort is not valid from '$($state.phase)' (D18)"
        Write-Host '        This run performed a mutation that may already have reached the' -ForegroundColor Yellow
        Write-Host '        remote, so there is no pre-run state to restore and no published' -ForegroundColor Yellow
        Write-Host '        mutation is ever rolled back automatically.' -ForegroundColor Yellow
        Write-Host '        Exits: verified continuation (re-run the command with -Apply), or escalation.' -ForegroundColor Yellow
        return $EXIT_ILLEGAL
    }
    Assert-Phase $state $ABORTABLE_PHASES | Out-Null
    Set-BoundRunId $state

    <# D16/D18: neither `integrate` nor `sync prepare` publishes anything - D17
       permits them fetch, switch, fast-forward and merge, and no commit, push or
       delete - so abort's domain runs right up to `release` and to `sync
       finalize`. No state-hash gate here: abort is the exit from a diverged
       state, not another step that needs one.

       For a sync the recorded return branch IS the lane branch, so the same
       contract that restores an integration worktree restores a conflicted sync:
       merge --abort, prove the tip is the pre-run SHA, prove the tree is clean. #>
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
# T3 orchestration - integrate start | elevated | continue (D9)
# ============================================================================

function Get-ShellPrivilege {
    <#
        The privilege THIS shell actually holds, measured the way
        integration.py::_actual_privilege measures it: an administrator token,
        never a claim and never an argument. '' means the measurement failed, a
        refusal - a controller that guessed here would be choosing the execution
        context master.md 6.2 says is a binding provider property.
    #>
    try {
        $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
        $principal = New-Object System.Security.Principal.WindowsPrincipal($identity)
        if ($principal.IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)) {
            return $PRIVILEGE_ELEVATED
        }
        return $PRIVILEGE_STANDARD
    } catch {
        Write-Bad "cannot determine this shell's execution privilege: $($_.Exception.Message)"
        Write-Host '        A batch run in an unproven context is not evidence (master.md 6.2).' -ForegroundColor Yellow
        return ''
    }
}

function Test-ShellPrivilege([string]$Required, [string]$Command) {
    <# One refusal for both directions. A STANDARD batch run from an elevated
       shell is exactly as worthless as an ELEVATED batch run from a standard one
       - master.md 6.2 makes execution authority a property of the BATCH - so the
       controller refuses before it spends a provider run finding out. #>
    $actual = Get-ShellPrivilege
    if (-not $actual) { return $false }
    if ($actual -ceq $Required) { return $true }
    Write-Bad "'$Command' must run at $($Required.ToUpperInvariant()) privilege; this shell holds $($actual.ToUpperInvariant())"
    Write-Host '        Execution authority belongs to the batch, not to the gate (master.md 6.2):' -ForegroundColor Yellow
    Write-Host '        a batch executed in the wrong context does not count as evidence.' -ForegroundColor Yellow
    return $false
}

function Get-PayloadDirectory($state) {
    <# The one directory a run's payload lives in (D3): plan, receipts, bundle.
       Recorded at acquisition; derived from the plan path for a run opened by an
       older build, so a state written by an older build is still readable. #>
    $payload = Get-StatePayload $state
    $recorded = Get-PayloadField $payload 'payload_root'
    if ($recorded) { return $recorded }
    if ($null -eq $payload.PSObject.Properties['plan'] -or $null -eq $payload.plan) { return '' }
    $planPath = [string]$payload.plan.path
    if (-not $planPath) { return '' }
    return (Split-Path -Parent $planPath)
}

function Get-BatchReceiptPath($state, $batch) {
    <# The receipt path is a CONVENTION, not an argument: derived from the run's
       payload directory and the batch's own id, so the same path is computed by
       the shell that writes it and by the shell that reads it, and neither of them
       ever asks anyone to type it. #>
    $directory = Get-PayloadDirectory $state
    if (-not $directory) { return '' }
    $safe = (Get-BatchField $batch 'id') -replace '[^0-9A-Za-z._-]', '-'
    if (-not $safe) { return '' }
    return [System.IO.Path]::GetFullPath((Join-Path $directory ($RECEIPT_NAME_PREFIX + $safe + '.json')))
}

function Get-RunBundlePath($state) {
    $directory = Get-PayloadDirectory $state
    if (-not $directory) { return '' }
    return [System.IO.Path]::GetFullPath((Join-Path $directory $BUNDLE_NAME))
}

function Get-ElevatedCommand($state) {
    <# D9, the whole point: the only value in this line is the run id. No
       fingerprint, no digest, no plan path, no receipt path, no batch id, no
       owner - the run holds all of them and the elevated shell reads them from
       it. The script and the worktree are named because an elevated shell starts
       in neither, and both are printed resolved, so nothing is composed. #>
    return ("& '{0}' integrate elevated -RepoRoot '{1}' -RunId {2}" -f
        $script:ToolPath, $script:Root, [string]$state.run_id)
}

function Get-ContinueCommand {
    <# Same shape and the same claim: a continuation carries no value at all,
       because the repository is holding exactly one run and that run knows the
       rest. #>
    return ("& '{0}' integrate continue -RepoRoot '{1}'" -f $script:ToolPath, $script:Root)
}

function Test-OrchestratedRun($state, [string]$command) {
    $payload = Get-StatePayload $state
    if ([string]$state.operation_kind -cne $KIND_INTEGRATE) {
        Write-Bad "'$command' acts only on an integrate run; this one is '$($state.operation_kind)'"
        return $false
    }
    if ((Get-PayloadField $payload 'entry') -cne $ENTRY_INTEGRATE) {
        Write-Bad "'$command' continues a run opened by 'integrate start'; this one was opened by 'prepare'"
        Write-Host '        A hand-driven run has no recorded payload convention, so there are no' -ForegroundColor Yellow
        Write-Host '        receipts to find. Finish it the way it was started (master.md 6.4):' -ForegroundColor Yellow
        Write-Host '        execute each printed batch, assemble, then run verify with the bundle.' -ForegroundColor Yellow
        return $false
    }
    return $true
}

function Write-BatchLine($batch) {
    <# ELEVATED_BATCH, not BATCH: the T3 `plan` subcommand already prints a BATCH=
       line with a different field set, and two different records under one key is
       how a parser starts guessing. #>
    Write-Host ("ELEVATED_BATCH={0} PROVIDER={1} PRIVILEGE={2} STATUS={3}" -f
        (Get-BatchField $batch 'id'), (Get-BatchField $batch 'provider'),
        (Get-BatchField $batch 'privilege'), (Get-BatchField $batch 'status'))
}

function Write-ElevatedHandoff($state, $pending) {
    <#
        D9. Two things, and the line between them is the contract:

        ELEVATED_COMMAND is what the operator RUNS. It is one line and it carries
        one value.

        The echo under each batch is what the run RESOLVED that line to. It exists
        so the handoff stays auditable - so a reader can see which candidate and
        which plan the elevated shell will bind to - and it is display-only,
        because every value in it is one the operator would otherwise have had to
        transport. --powershell is absent by construction: the elevated shell is
        the only process that can name its own executable, so that argument is
        structurally unknowable here and is resolved there.
    #>
    Write-Host ''
    Write-Host "  -- elevated handoff (D9): $($pending.Count) batch(es) this shell may not run --" -ForegroundColor Yellow
    Write-Host '     Open an ELEVATED PowerShell and run exactly this one line.' -ForegroundColor Gray
    Write-Host ''
    Write-Host ("ELEVATED_COMMAND=" + (Get-ElevatedCommand $state)) -ForegroundColor White
    Write-Host ''
    $payload = Get-StatePayload $state
    foreach ($batch in $pending) {
        Write-BatchLine $batch
        Write-Host '     -- display only: what the run id above already resolves to --' -ForegroundColor DarkGray
        $echo = [ordered]@{
            '--repo-root'       = $script:Root
            '--candidate'       = (Get-PayloadField $payload 'candidate')
            '--execution-owner' = (Get-PayloadField $payload 'execution_owner')
            '--policy'          = (Get-PayloadField $payload 'policy')
            '--plan'            = ([string]$payload.plan.path)
            '--batch'           = (Get-BatchField $batch 'id')
            '--output'          = (Get-BatchReceiptPath $state $batch)
            '--powershell'      = '(resolved by the elevated shell itself)'
        }
        foreach ($key in $echo.Keys) {
            Write-Host ("       {0,-18} {1}" -f $key, $echo[$key]) -ForegroundColor DarkGray
        }
    }
}

function Invoke-IntegrateBatch($state, $batch) {
    <# One authorized batch, through the unchanged T3 CLI. Every argument comes
       from the run; the only value this function contributes is the executable of
       the shell it is standing in, which is the one thing the run cannot know. #>
    $payload = Get-StatePayload $state
    $id = Get-BatchField $batch 'id'
    $receipt = Get-BatchReceiptPath $state $batch
    if (-not $receipt) {
        Write-Bad "the run records no payload directory, so batch $id has no receipt path"
        return $false
    }
    if (-not (Test-ExternalOutput $receipt 'T3 receipt')) { return $false }
    $directory = Split-Path -Parent $receipt
    if (-not (Test-Path -LiteralPath $directory)) {
        New-Item -ItemType Directory -Path $directory -Force | Out-Null
    }
    $shell = ''
    try { $shell = [string](Get-Process -Id $PID).Path } catch { $shell = '' }
    if (-not $shell) {
        Write-Bad 'cannot resolve this PowerShell executable for the provider context'
        return $false
    }
    Write-Step ("execute {0} ({1}, {2})" -f $id, (Get-BatchField $batch 'provider'), (Get-BatchField $batch 'privilege'))
    $run = Invoke-CanonicalPython @(
        '-c', $INTEGRATION_ENTRY, '--run-id', [string]$state.run_id, 'execute',
        '--repo-root', $script:Root,
        '--candidate', (Get-PayloadField $payload 'candidate'),
        '--execution-owner', (Get-PayloadField $payload 'execution_owner'),
        '--policy', (Get-PayloadField $payload 'policy'),
        '--plan', ([string]$payload.plan.path),
        '--batch', $id,
        '--powershell', $shell,
        '--output', $receipt
    )
    if ($run.Code -ne 0) {
        Set-BatchField $batch 'status' $BATCH_FAIL
        Set-BatchField $batch 'receipt' ''
        Write-Bad "T3 batch $id did not PASS (exit $($run.Code))"
        return $false
    }
    Set-BatchField $batch 'status' $BATCH_PASS
    Set-BatchField $batch 'receipt' $receipt
    <# D8: this invocation's evidence artifact. A `start` that pauses at the
       handoff, and every `integrate elevated`, produce a receipt and no bundle -
       naming nothing there would lose the only file the invocation wrote. #>
    $script:ReceiptPath = $receipt
    Write-Ok "batch $id PASS"
    Write-Host "        receipt: $receipt" -ForegroundColor Gray
    return $true
}

function Complete-Integration($state) {
    <#
        The receipts are LOCATED, never handed over: each batch's path is the run's
        own convention, so a wrong paste cannot reach this step and a receipt that
        is present but foreign is refused by the unchanged assemble - which
        re-derives the candidate, re-validates the plan and re-checks that every
        attestation belongs to the batch it claims. Nothing here trusts a file for
        sitting in the right place.
    #>
    $payload = Get-StatePayload $state
    $receipts = @()
    $missing = @()
    foreach ($batch in @($payload.batches)) {
        $receipt = Get-BatchReceiptPath $state $batch
        if (-not $receipt -or -not (Test-Path -LiteralPath $receipt -PathType Leaf)) {
            $missing += (Get-BatchField $batch 'id')
            continue
        }
        $receipts += $receipt
    }
    if ($missing.Count -gt 0) {
        Write-Bad "this run has no receipt for $($missing.Count) of its batches"
        foreach ($id in $missing) { Write-Host "        $id" -ForegroundColor Red }
        return $EXIT_BLOCKED
    }
    $bundle = Get-RunBundlePath $state
    if (-not $bundle) {
        Write-Bad 'the run records no payload directory, so it has no bundle path'
        return $EXIT_ILLEGAL
    }
    if (-not (Test-ExternalOutput $bundle 'T3 evidence bundle')) { return $EXIT_ILLEGAL }

    Write-Step 'assemble the exact candidate-bound T3 bundle'
    $assembleArgs = @(
        '-c', $INTEGRATION_ENTRY, '--run-id', [string]$state.run_id, 'assemble',
        '--repo-root', $script:Root,
        '--candidate', (Get-PayloadField $payload 'candidate'),
        '--execution-owner', (Get-PayloadField $payload 'execution_owner'),
        '--policy', (Get-PayloadField $payload 'policy'),
        '--plan', ([string]$payload.plan.path)
    )
    foreach ($receipt in $receipts) { $assembleArgs += @('--receipt', $receipt) }
    $assembleArgs += @('--output', $bundle)
    $run = Invoke-CanonicalPython $assembleArgs
    if ($run.Code -ne 0) {
        Write-Bad "candidate-bound T3 bundle assembly failed (exit $($run.Code))"
        Write-Host "Run stays at $PHASE_INTEGRATING. Fix the evidence, or run 'abort'." -ForegroundColor Gray
        return $EXIT_BLOCKED
    }
    Set-PayloadField $payload 'bundle' $bundle
    Write-ControlState $state
    Write-Ok "bundle assembled: $bundle"

    <# Verify is not re-implemented here. The candidate check, the mutation
       sentinels, the D5 re-read and the independent bundle validation are the
       same function the hand-driven path calls, so the orchestrated run cannot
       reach VERIFIED on a shorter proof than the manual one. #>
    return (Cmd-Verify -BundlePath $bundle)
}

function Invoke-IntegrateOrchestration($state) {
    <#
        The body `integrate start` and `integrate continue` share, so re-entry is
        the same code as first entry: a run interrupted between two batches
        continues instead of restarting.

        The recorded state hashes are NOT refreshed at the pause. Nothing between
        the prepared candidate and here is allowed to move a ref, so re-reading
        them would only ever absorb an out-of-band move the next step exists to
        catch - the D5 rule is that drift surfaces, never that it settles.
    #>
    $payload = Get-StatePayload $state
    $batches = @($payload.batches)
    if ($batches.Count -eq 0) {
        Write-Bad 'the run recorded no T3 provider batches'
        return $EXIT_BLOCKED
    }

    Write-Step "run the batches this shell is authorized for ($($batches.Count) in the plan)"
    foreach ($batch in $batches) {
        if ((Get-BatchField $batch 'privilege') -cne $PRIVILEGE_STANDARD) { continue }
        $receipt = Get-BatchReceiptPath $state $batch
        if ($receipt -and (Test-Path -LiteralPath $receipt -PathType Leaf)) {
            Write-Ok "batch $(Get-BatchField $batch 'id') already receipted by this run"
            continue
        }
        if (-not (Invoke-IntegrateBatch $state $batch)) {
            Write-ControlState $state
            Write-Host "Run stays at $PHASE_INTEGRATING. Fix, or run 'abort'." -ForegroundColor Gray
            return $EXIT_BLOCKED
        }
        Write-ControlState $state
    }

    <# What is left is what this shell's privilege cannot execute. A receipt that
       is already present is counted as present and nothing more: whether it is
       ACCEPTABLE is assemble's verdict, not this loop's. #>
    $pending = @()
    foreach ($batch in $batches) {
        if ((Get-BatchField $batch 'privilege') -ceq $PRIVILEGE_STANDARD) { continue }
        $receipt = Get-BatchReceiptPath $state $batch
        if ($receipt -and (Test-Path -LiteralPath $receipt -PathType Leaf)) {
            if ((Get-BatchField $batch 'status') -cne $BATCH_PASS) {
                Set-BatchField $batch 'status' $BATCH_RECEIVED
                Set-BatchField $batch 'receipt' $receipt
            }
            continue
        }
        Set-BatchField $batch 'status' $BATCH_AWAITING
        $pending += $batch
    }

    if ($pending.Count -gt 0) {
        Write-ControlState $state
        Write-Host ''
        Write-Host "phase: $PHASE_INTEGRATING (paused - $($pending.Count) elevated batch(es) awaited)" -ForegroundColor Yellow
        Write-ElevatedHandoff $state $pending
        Write-Host ''
        Write-Host 'When the elevated run has finished, continue in THIS shell:' -ForegroundColor Gray
        Write-Host ("  " + (Get-ContinueCommand)) -ForegroundColor White
        return $EXIT_OK
    }

    Write-ControlState $state
    return (Complete-Integration $state)
}

function Cmd-IntegrateStart {
    param([string]$branch)
    if (-not (Test-ShellPrivilege $PRIVILEGE_STANDARD 'integrate start')) { return $EXIT_ILLEGAL }
    $code = Cmd-Prepare -branch $branch -Orchestrated
    if ($code -ne $EXIT_OK) { return $code }
    Write-Host "phase: $PHASE_INTEGRATING" -ForegroundColor Green
    return (Invoke-IntegrateOrchestration $script:RunState)
}

function Cmd-IntegrateContinue {
    Assert-NoLegacyLock
    $state = Read-ControlState
    Assert-Phase $state @($PHASE_INTEGRATING) | Out-Null
    Set-BoundRunId $state
    if (-not (Test-OrchestratedRun $state 'integrate continue')) { return $EXIT_ILLEGAL }
    if ($RunId -and $RunId -cne [string]$state.run_id) {
        Write-Bad '-RunId does not name the run this repository is holding'
        Write-Host "        given:  $RunId" -ForegroundColor Red
        Write-Host "        active: $($state.run_id)" -ForegroundColor Red
        return $EXIT_BLOCKED
    }
    if (-not (Test-ShellPrivilege $PRIVILEGE_STANDARD 'integrate continue')) { return $EXIT_ILLEGAL }
    <# D5, before anything is assembled. The wait is a pause point, and Git during
       a pause is exactly what this BL refuses to absorb: the fetch makes the
       comparison against the real remote, and every ref the run bound to is
       re-read, not just the one that usually moves. #>
    Write-Step "fetch $Remote (state-hash re-read)"
    Invoke-Git @('fetch', $Remote) -AllowFail | Out-Null
    if (-not (Test-StateHashBinding $state 'integrate continue' `
              @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state'))) {
        return $EXIT_BLOCKED
    }
    return (Invoke-IntegrateOrchestration $state)
}

function Cmd-IntegrateElevated {
    <#
        The other side of the D9 handoff. It is handed one value and proves
        everything else for itself: that the id names the run this repository is
        actually holding, that the shell really is elevated, and that the run is
        still bound to the Git state it recorded. Only then does it execute, and
        it executes through the same unchanged CLI every other batch goes through.
    #>
    Assert-NoLegacyLock
    if (-not $RunId) {
        Write-Bad "'integrate elevated' requires -RunId"
        Write-Host '        It is the only value the handoff carries; run the printed line verbatim.' -ForegroundColor Yellow
        return $EXIT_ILLEGAL
    }
    $state = Read-ControlState
    if ($null -eq $state) {
        Write-Bad "no active run in this repository: $script:StatePath"
        Write-Host "        -RunId $RunId names a run this repository is not holding." -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    Assert-Phase $state @($PHASE_INTEGRATING) | Out-Null
    Set-BoundRunId $state
    if ($RunId -cne [string]$state.run_id) {
        Write-Bad '-RunId does not name the run this repository is holding'
        Write-Host "        given:  $RunId" -ForegroundColor Red
        Write-Host "        active: $($state.run_id)" -ForegroundColor Red
        Write-Host '        Nothing was executed. Re-read the handoff line from the run that printed it.' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    if (-not (Test-OrchestratedRun $state 'integrate elevated')) { return $EXIT_ILLEGAL }
    if (-not (Test-ShellPrivilege $PRIVILEGE_ELEVATED 'integrate elevated')) { return $EXIT_ILLEGAL }
    if (-not (Test-StateHashBinding $state 'integrate elevated' `
              @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state'))) {
        return $EXIT_BLOCKED
    }

    $payload = Get-StatePayload $state
    $pending = @()
    foreach ($batch in @($payload.batches)) {
        if ((Get-BatchField $batch 'privilege') -cne $PRIVILEGE_ELEVATED) { continue }
        $receipt = Get-BatchReceiptPath $state $batch
        if ($receipt -and (Test-Path -LiteralPath $receipt -PathType Leaf)) { continue }
        $pending += $batch
    }
    if ($pending.Count -eq 0) {
        Write-Bad 'this run has no elevated batch awaiting a receipt'
        Write-Host ("        Continue it instead: " + (Get-ContinueCommand)) -ForegroundColor Yellow
        return $EXIT_ILLEGAL
    }
    foreach ($batch in $pending) {
        if (-not (Invoke-IntegrateBatch $state $batch)) {
            Write-ControlState $state
            Write-Host "Run stays at $PHASE_INTEGRATING. Fix, or abort in the standard shell." -ForegroundColor Gray
            return $EXIT_BLOCKED
        }
        Write-ControlState $state
    }
    Write-Host "phase: $PHASE_INTEGRATING ($($pending.Count) elevated batch(es) receipted)" -ForegroundColor Green
    Write-Host ''
    Write-Host 'Back in the STANDARD shell, finish the run:' -ForegroundColor Gray
    Write-Host ("  " + (Get-ContinueCommand)) -ForegroundColor White
    return $EXIT_OK
}


# ============================================================================
# lifecycle commands - assign, sync (D2, D4, D17, D18)
# ============================================================================

function Test-BranchGrammar {
    <#
        master.md 2.10.1: Lane<n>_<Type>_BL<number>_<BL_name>, underscores only.

        The <Type> segment is the same one Test-MaintenanceBranch reads to decide
        dependency authority, so "structured enough to parse" is not the bar: the
        token has to be one this project actually defines. A branch whose type
        segment is a typo would parse, would never be Maintenance, and would fail
        that guard silently months later - which is the F13 shape.

        Returns a verdict object; an empty Problem means the name is well formed.
    #>
    param([string]$Name)
    $verdict = [pscustomobject]@{ Problem = ''; Lane = ''; Type = ''; BL = ''; BLName = '' }
    if (-not $Name) {
        $verdict.Problem = 'no branch name given'
        return $verdict
    }
    if ($Name -cmatch '[^A-Za-z0-9_]') {
        $verdict.Problem = ("branch name '$Name' uses a character outside [A-Za-z0-9_] " +
                            '(master.md 2.10.1: underscores only)')
        return $verdict
    }
    if (-not ($Name -cmatch $BRANCH_GRAMMAR)) {
        $verdict.Problem = ("branch name '$Name' does not match " +
                            'Lane<n>_<Type>_BL<number>_<BL_name> (master.md 2.10.1)')
        return $verdict
    }
    $verdict.Lane = [string]$Matches['lane']
    $verdict.Type = [string]$Matches['type']
    $verdict.BL = [string]$Matches['bl']
    $verdict.BLName = [string]$Matches['name']
    if ($BRANCH_TYPES -cnotcontains $verdict.Type) {
        $verdict.Problem = ("branch type token '$($verdict.Type)' is not one of: " +
                            ($BRANCH_TYPES -join ', ') +
                            ' - the token is guard-significant (master.md 2.10.1)')
        return $verdict
    }
    return $verdict
}

function Write-Verdict {
    <# One precondition, one line, with the same [OK]/[BLOCK] prefixes the rest of
       the tool uses - preview and apply print the identical line because they
       call the identical function (D4). #>
    param([string]$Key, [bool]$Ok, [string]$Detail)
    if ($Ok) { Write-Ok "$Key - $Detail" } else { Write-Bad "$Key - $Detail" }
}

function Write-PlannedCommands([string[]]$Commands) {
    Write-Host ''
    Write-Host '  -- commands -Apply would run --' -ForegroundColor DarkGray
    foreach ($line in $Commands) { Write-Host "    $line" -ForegroundColor White }
}

function Complete-Preview([string[]]$Problems) {
    Write-Host ''
    if ($Problems.Count -gt 0) {
        Write-Host "PREVIEW BLOCKED ($($Problems.Count)):" -ForegroundColor Red
        foreach ($problem in $Problems) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host 'PREVIEW ONLY - nothing was mutated.' -ForegroundColor Gray
        return $EXIT_BLOCKED
    }
    Write-Host 'PREVIEW OK' -ForegroundColor Green
    <# The sentence matters as much as the verdict: a preview is a statement about
       the repository a moment ago, and -Apply proves everything again from
       scratch rather than trusting what this run just printed (D4). #>
    Write-Host 'PREVIEW ONLY - nothing was mutated.' -ForegroundColor Gray
    Write-Host '-Apply re-proves every precondition itself; this verdict is not carried over.' -ForegroundColor Gray
    return $EXIT_OK
}

function Get-IndexDigest {
    <#
        `git write-tree` is git's own answer to "what exactly would a commit from
        this index contain": it writes the index out as a tree object and prints
        that tree's id, moving no ref, no HEAD and nothing in the worktree.

        That is what makes it the digest a prepared sync can be BOUND to. The
        finalize commit is built from the same index, so an equal tree id proves
        the commit carries the state that was verified and nothing else - an
        unrelated staged file changes the tree and the binding refuses.

        Returns '' while the index still carries unmerged entries, which is also
        git's own behaviour: a conflicted index has no single tree.
    #>
    $tree = Invoke-Git @('write-tree') -AllowFail
    if ($script:LastGitExit -ne 0) { return '' }
    return ([string]$tree).Trim()
}

function Get-MergeHead {
    <# The commit an open merge is merging IN, read from the file that is the only
       durable record of it. '' means no merge is open. #>
    $path = Join-Path (Get-WorktreeGitDir) 'MERGE_HEAD'
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return '' }
    $raw = (Get-Content -LiteralPath $path -Raw)
    $parts = @(([string]$raw) -split '\s+' | Where-Object { $_ })
    if ($parts.Count -eq 0) { return '' }
    return $parts[0]
}

function Get-WorktreeResidue {
    <# What a commit from the current index would leave BEHIND: tracked files
       modified but not staged, and files not tracked at all. Both are recorded at
       prepare and required unchanged at finalize - not because a commit would
       swallow them (it would not), but because the clean-worktree postcondition
       is unreachable if they appear in between, and because the verification the
       operator ran covered the state as it was measured. #>
    $unstaged = @(Invoke-Git @('diff', '--name-only') -split "`n" |
        ForEach-Object { $_.Trim() } | Where-Object { $_ })
    $untracked = @(Invoke-Git @('ls-files', '--others', '--exclude-standard') -split "`n" |
        ForEach-Object { $_.Trim() } | Where-Object { $_ })
    return [pscustomobject]@{ Unstaged = $unstaged; Untracked = $untracked }
}

function Write-FetchEvidenceField([switch]$Fresh) {
    if ($Fresh) {
        Write-Field 'FETCH_EVIDENCE' 'fetch ran in this invocation'
        return
    }
    $evidence = Get-FetchEvidence
    if ($evidence.Proven) {
        Write-Field 'FETCH_EVIDENCE' ('FETCH_HEAD ' + $evidence.Stamp + ' (age ' + $evidence.Age +
                                      ') - remote-relative verdicts are UNVERIFIED_FRESHNESS')
    } else {
        Write-Field 'FETCH_EVIDENCE' 'none - remote-relative verdicts are UNVERIFIED_FRESHNESS'
    }
}

# --- assign ----------------------------------------------------------------

function Get-AssignPlan([string]$newBranch) {
    $originMaster = $Remote + '/' + $MasterRef
    return @(
        "git -C $script:Root fetch --prune $Remote",
        "git -C $script:Root switch -c $newBranch --no-track $originMaster",
        "git -C $script:Root push -u $Remote $newBranch",
        ("git -C $script:Root rev-parse --abbrev-ref --symbolic-full-name " + '"@{u}"')
    )
}

function Test-AssignPreconditions {
    <#
        Every precondition of a fresh assignment, evaluated in one pass so the
        operator sees all of them rather than the first one. -Apply calls this
        after its own fetch; preview calls it without one and says so.
    #>
    param([string]$NewBranch, [switch]$Fresh)
    $problems = @()
    $qualifier = ''
    if (-not $Fresh) { $qualifier = ' (UNVERIFIED_FRESHNESS)' }
    $originMaster = $Remote + '/' + $MasterRef
    $expectedUpstream = $Remote + '/' + $NewBranch

    Write-FetchEvidenceField -Fresh:$Fresh

    $grammar = Test-BranchGrammar -Name $NewBranch
    if ($grammar.Problem) {
        $problems += $grammar.Problem
        Write-Verdict -Key 'GRAMMAR' -Ok $false -Detail $grammar.Problem
    } else {
        Write-Verdict -Key 'GRAMMAR' -Ok $true -Detail (
            "lane $($grammar.Lane), type $($grammar.Type), BL $($grammar.BL), name $($grammar.BLName)")
    }

    if (Test-CleanWorktree) {
        Write-Verdict -Key 'WORKTREE' -Ok $true -Detail 'clean'
    } else {
        $problems += 'worktree has uncommitted changes'
        Write-Verdict -Key 'WORKTREE' -Ok $false -Detail 'has uncommitted changes'
    }

    <# Local and remote are named SEPARATELY. They fail for different reasons and
       are repaired differently - a local leftover is the operator's to remove, a
       remote one means the branch is already assigned somewhere - and collapsing
       them into "branch exists" is the message collapse this BL exists to undo. #>
    $localSha = Get-RefSha ('refs/heads/' + $NewBranch)
    if ($localSha) {
        $problems += "local branch '$NewBranch' already exists"
        Write-Verdict -Key 'BRANCH_LOCAL' -Ok $false -Detail "refs/heads/$NewBranch already exists at $localSha"
    } else {
        Write-Verdict -Key 'BRANCH_LOCAL' -Ok $true -Detail "refs/heads/$NewBranch absent"
    }

    $remoteSha = Get-RefSha ('refs/remotes/' + $expectedUpstream)
    if ($remoteSha) {
        $problems += "remote branch '$expectedUpstream' already exists"
        Write-Verdict -Key 'BRANCH_REMOTE' -Ok $false -Detail "$expectedUpstream already exists at $remoteSha$qualifier"
    } else {
        Write-Verdict -Key 'BRANCH_REMOTE' -Ok $true -Detail "$expectedUpstream absent$qualifier"
    }

    $baseSha = Get-RefSha ('refs/remotes/' + $originMaster)
    if (-not $baseSha) {
        $problems += "cannot resolve $originMaster"
        Write-Verdict -Key 'BASE' -Ok $false -Detail "$originMaster does not resolve"
    } else {
        Write-Verdict -Key 'BASE' -Ok $true -Detail "$originMaster at $baseSha$qualifier"
    }

    return $problems
}

function Invoke-AssignPush($state, [string]$newBranch) {
    <# The published half of assign, reached by a first attempt and by a verified
       continuation alike - one code path, so a retry cannot become a weaker check
       than the original. #>
    $payload = Get-StatePayload $state
    $expectedUpstream = [string]$payload.upstream

    Write-Step "push -u $Remote $newBranch"
    $pushed = Invoke-Git @('push', '-u', $Remote, $newBranch) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "push -u $Remote $newBranch failed - run stays at $PHASE_ASSIGN_PENDING_PUSH"
        Write-GitDetail $pushed
        <# D18. The local branch is NOT deleted, and that is not caution: a push
           that failed after the remote accepted the ref is indistinguishable from
           one that never arrived, so deleting on this evidence would be a guess
           about published state. branch -D is forbidden outright (D17); even -d
           would be a rollback of a possibly-published mutation. #>
        Write-Host '        The local branch is kept: a push that failed after the remote' -ForegroundColor Yellow
        Write-Host '        accepted the ref looks exactly like one that never arrived, so' -ForegroundColor Yellow
        Write-Host '        deleting it would be a guess about published state (D18).' -ForegroundColor Yellow
        Write-Host "        Verified continuation (re-proves the run's SHAs, then re-pushes):" -ForegroundColor Yellow
        Write-Host "          .\tools\dev-lanes.ps1 assign -NewBranch $newBranch -RepoRoot $script:Root -Apply" -ForegroundColor White
        Write-Host "        Otherwise escalate; the run is recorded at $script:StatePath" -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    Write-Step 'prove the assignment'
    $problems = @()
    $upstream = Invoke-Git @('rev-parse', '--abbrev-ref', '--symbolic-full-name',
                             ($newBranch + '@{upstream}')) -AllowFail
    if ($script:LastGitExit -ne 0) { $upstream = '' }
    $upstream = ([string]$upstream).Trim()
    <# Echoed, not assumed: an upstream of origin/master inherited from the start
       point is the exact failure --no-track exists to prevent, and the one
       master.md 2.10.6 asked the operator to eyeball by hand. #>
    Write-Field 'ASSIGNED_UPSTREAM' $upstream
    if ($upstream -cne $expectedUpstream) {
        $problems += "upstream is '$upstream'; expected '$expectedUpstream'"
        Write-Verdict -Key 'UPSTREAM' -Ok $false -Detail "'$upstream' is not '$expectedUpstream'"
    } else {
        Write-Verdict -Key 'UPSTREAM' -Ok $true -Detail $upstream
    }

    $tip = Get-RefSha ('refs/heads/' + $newBranch)
    $base = [string]$payload.base
    Write-Field 'ASSIGNED_TIP' $tip
    if ($tip -cne $base) {
        $problems += "'$newBranch' is at $tip, not the $Remote/$MasterRef tip $base this run cut from"
        Write-Verdict -Key 'TIP' -Ok $false -Detail "$tip is not the recorded base $base"
    } else {
        Write-Verdict -Key 'TIP' -Ok $true -Detail "$tip == $Remote/$MasterRef at cut time"
    }

    $remoteTip = Get-RefSha ('refs/remotes/' + $expectedUpstream)
    if ($remoteTip -cne $tip) {
        $problems += "'$expectedUpstream' is at '$remoteTip', not the local tip $tip"
        Write-Verdict -Key 'PUBLISHED' -Ok $false -Detail "$expectedUpstream is at '$remoteTip', not $tip"
    } else {
        Write-Verdict -Key 'PUBLISHED' -Ok $true -Detail "$expectedUpstream == $tip"
    }

    $checkedOut = Get-CheckedOutBranch
    if ($checkedOut -cne $newBranch) {
        $problems += "'$newBranch' is not the checked-out branch (worktree is on '$checkedOut')"
        Write-Verdict -Key 'CHECKED_OUT' -Ok $false -Detail "worktree is on '$checkedOut'"
    } else {
        Write-Verdict -Key 'CHECKED_OUT' -Ok $true -Detail $checkedOut
    }

    if (Test-CleanWorktree) {
        Write-Verdict -Key 'WORKTREE' -Ok $true -Detail 'clean'
    } else {
        $problems += 'worktree is not clean after the assignment'
        Write-Verdict -Key 'WORKTREE' -Ok $false -Detail 'not clean'
    }

    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "ASSIGN POSTCONDITIONS FAILED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host "Run stays at ${PHASE_ASSIGN_PENDING_PUSH}: the push was published and is not" -ForegroundColor Yellow
        Write-Host 'rolled back (D18). Repair, then re-run with -Apply, or escalate.' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    Close-ControlState $state $PHASE_ASSIGNED | Out-Null
    Write-Host "phase: $PHASE_ASSIGNED (run closed and archived)" -ForegroundColor Green
    return $EXIT_OK
}

function Invoke-AssignContinuation($state, [string]$newBranch) {
    <#
        D18's only forward exit. Not a retry: the run re-proves that the
        repository is still exactly where it left it before it touches the remote
        again, and refuses on any drift.

        origin/master is deliberately NOT part of the binding here. The branch is
        already cut from the SHA the run recorded as its base, and master moving
        afterwards changes nothing about what has to be pushed - the postcondition
        compares the tip against that recorded base, never against a live ref.
    #>
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    $recorded = [string]$payload.new_branch
    if ($newBranch -and $newBranch -cne $recorded) {
        Write-Bad "the pending run created '$recorded', not '$newBranch'"
        Write-Host '        A continuation continues its own run; it never adopts another name.' -ForegroundColor Yellow
        return $EXIT_ILLEGAL
    }
    if (-not $Apply) {
        Write-Step "assign $recorded (preview - continuation of $($state.run_id))"
        Write-Field 'RUN_PHASE' $PHASE_ASSIGN_PENDING_PUSH
        Write-Field 'RUN_BASE' ([string]$payload.base)
        Write-PlannedCommands @("git -C $script:Root push -u $Remote $recorded")
        return (Complete-Preview @())
    }

    Write-Step "continue $($state.run_id) from $PHASE_ASSIGN_PENDING_PUSH"
    Write-Step "fetch --prune $Remote"
    Invoke-Git @('fetch', '--prune', $Remote) -AllowFail | Out-Null
    if (-not (Test-StateHashBinding $state 'assign' @('head', 'target_tip', 'return_tip', 'index_state'))) {
        return $EXIT_BLOCKED
    }
    if (-not (Test-CleanWorktree)) {
        Write-Bad 'worktree is not clean - the pending push is not re-attempted'
        return $EXIT_BLOCKED
    }
    Write-Ok 'worktree clean'
    return (Invoke-AssignPush $state $recorded)
}

function Cmd-Assign {
    param([string]$newBranch)
    Assert-NoLegacyLock
    $state = Read-ControlState
    if ($null -ne $state -and [string]$state.operation_kind -ceq $KIND_ASSIGN -and
        [string]$state.phase -ceq $PHASE_ASSIGN_PENDING_PUSH) {
        return (Invoke-AssignContinuation $state $newBranch)
    }
    if (-not $newBranch) {
        Write-Bad 'assign requires -NewBranch <Lane<n>_<Type>_BL<number>_<BL_name>>'
        return $EXIT_ILLEGAL
    }
    Assert-Phase $state @($PHASE_IDLE) | Out-Null

    if (-not $Apply) {
        Write-Step "assign $newBranch (preview - nothing is mutated)"
        $problems = @(Test-AssignPreconditions -NewBranch $newBranch)
        Write-PlannedCommands (Get-AssignPlan $newBranch)
        return (Complete-Preview $problems)
    }

    Write-Step "assign $newBranch (-Apply)"
    Write-Step "fetch --prune $Remote"
    $fetched = Invoke-Git @('fetch', '--prune', $Remote) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "fetch --prune $Remote failed - no branch was created"
        Write-GitDetail $fetched
        return $EXIT_BLOCKED
    }
    $problems = @(Test-AssignPreconditions -NewBranch $newBranch -Fresh)
    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "ASSIGN BLOCKED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        return $EXIT_BLOCKED
    }

    $originMaster = $Remote + '/' + $MasterRef
    $baseSha = Get-RefSha ('refs/remotes/' + $originMaster)
    $returnBranch = Get-CheckedOutBranch

    <# Acquisition at the mutation boundary, as prepare does: from here the run
       owns the lane, and every failure after this point is a RECORDED one. #>
    Write-Step 'acquire control state'
    $state = New-ControlState -Kind $KIND_ASSIGN -Phase $PHASE_ASSIGNING `
        -Lane $script:Root -Branch $newBranch -ReturnBranch $returnBranch `
        -Hashes (New-StateHashes $newBranch $returnBranch) `
        -Extra ([ordered]@{
            new_branch = $newBranch
            base       = $baseSha
            upstream   = ($Remote + '/' + $newBranch)
        })
    $state.run_id = $script:InvocationRunId
    if (-not (New-ControlStateAcquisition $state)) {
        Write-Bad "another run acquired the control state first: $script:StatePath"
        return $EXIT_BLOCKED
    }
    Set-BoundRunId $state
    Write-Ok "run $($state.run_id) acquired"

    Write-Step "create $newBranch from $originMaster (--no-track)"
    $created = Invoke-Git @('switch', '-c', $newBranch, '--no-track', $originMaster) -AllowFail
    if ($script:LastGitExit -ne 0) {
        <# Nothing was created and nothing published, so this run holds no partial
           mutation open - it closes itself instead of leaving behind a phase the
           next command would have to reason about. #>
        Write-Bad "could not create '$newBranch' from $originMaster - nothing was created or published"
        Write-GitDetail $created
        Close-ControlState $state $PHASE_ABORTED | Out-Null
        return $EXIT_BLOCKED
    }
    Write-Ok "$newBranch created at $(Get-RefSha ('refs/heads/' + $newBranch))"

    $state.phase = $PHASE_ASSIGN_PENDING_PUSH
    $state.state_hashes = New-StateHashes $newBranch $returnBranch
    Write-ControlState $state
    return (Invoke-AssignPush $state $newBranch)
}

# --- sync ------------------------------------------------------------------

function Get-SyncPreparePlan {
    $originMaster = $Remote + '/' + $MasterRef
    return @(
        "git -C $script:Root fetch $Remote",
        "git -C $script:Root merge --no-ff --no-commit $originMaster"
    )
}

function Get-SyncFinalizePlan([string]$branch) {
    return @(
        "git -C $script:Root commit --no-edit",
        "git -C $script:Root push $Remote $branch"
    )
}

function Test-SyncPreconditions {
    <#
        The preconditions of `sync prepare`, plus the classification that decides
        whether there is anything to do at all.

        Two of D14's three target conditions are reused verbatim - the upstream is
        exactly <remote>/<branch>, and the branch is level with it. The third
        (contains origin/master) is deliberately NOT a precondition here: it is
        what sync exists to establish, so it becomes the classification instead.

        Classification: SYNC_NOT_REQUIRED (origin/master already contained - a
        named no-op, not a failure) | SYNC_REQUIRED (behind origin/master, the
        merge proceeds) | UNDERIVABLE (a ref did not resolve).
    #>
    param([string]$Branch, [switch]$Fresh)
    $problems = @()
    $classification = 'UNDERIVABLE'
    $qualifier = ''
    if (-not $Fresh) { $qualifier = ' (UNVERIFIED_FRESHNESS)' }
    $originMaster = $Remote + '/' + $MasterRef
    $expectedUpstream = $Remote + '/' + $Branch

    Write-FetchEvidenceField -Fresh:$Fresh

    if ($Branch -ceq $MasterRef) {
        $problems += "'$MasterRef' is not a lane branch and is never synced"
        Write-Verdict -Key 'TARGET' -Ok $false -Detail "'$MasterRef' is integration state, not a lane branch"
        return [pscustomobject]@{ Problems = @($problems); Classification = $classification; Base = '' }
    }

    <# The merge lands in THIS worktree, so the branch it lands on is the one
       checked out here. Accepting a -Branch that is not checked out would name
       one branch and mutate a different one. #>
    $checkedOut = Get-CheckedOutBranch
    if ($checkedOut -cne $Branch) {
        $problems += "'$Branch' is not the branch checked out in $script:Root (that is '$checkedOut')"
        Write-Verdict -Key 'CHECKED_OUT' -Ok $false -Detail "worktree is on '$checkedOut', not '$Branch'"
    } else {
        Write-Verdict -Key 'CHECKED_OUT' -Ok $true -Detail $checkedOut
    }

    if (Test-CleanWorktree) {
        Write-Verdict -Key 'WORKTREE' -Ok $true -Detail 'clean'
    } else {
        $problems += 'worktree has uncommitted changes'
        Write-Verdict -Key 'WORKTREE' -Ok $false -Detail 'has uncommitted changes'
    }

    if (-not (Get-RefSha ('refs/heads/' + $Branch))) {
        $problems += "target branch '$Branch' does not resolve to a local branch"
        Write-Verdict -Key 'TARGET' -Ok $false -Detail "refs/heads/$Branch does not resolve"
        return [pscustomobject]@{ Problems = @($problems); Classification = $classification; Base = '' }
    }

    $upstream = Invoke-Git @('rev-parse', '--abbrev-ref', '--symbolic-full-name',
                             ($Branch + '@{upstream}')) -AllowFail
    if ($script:LastGitExit -ne 0) { $upstream = '' }
    $upstream = ([string]$upstream).Trim()
    if (-not $upstream) {
        $problems += "SYNC_ANOMALY_NO_UPSTREAM: '$Branch' has no upstream; expected '$expectedUpstream'"
        Write-Verdict -Key 'UPSTREAM' -Ok $false -Detail "none; expected '$expectedUpstream'"
    } elseif ($upstream -cne $expectedUpstream) {
        <# Fatal rather than cosmetic: finalize pushes to the upstream, and a lane
           branch tracking origin/master would push a lane merge onto master. #>
        $problems += "SYNC_ANOMALY_FOREIGN_UPSTREAM: '$Branch' tracks '$upstream'; expected '$expectedUpstream'"
        Write-Verdict -Key 'UPSTREAM' -Ok $false -Detail "'$upstream'; expected '$expectedUpstream'"
    } else {
        Write-Verdict -Key 'UPSTREAM' -Ok $true -Detail $upstream
        $tracking = Get-AheadBehind $Branch $upstream
        if ($null -eq $tracking) {
            $problems += "cannot measure '$Branch' against '$upstream'"
            Write-Verdict -Key 'UPSTREAM_STATE' -Ok $false -Detail 'unmeasurable'
        } elseif ($tracking.Ahead -gt 0 -and $tracking.Behind -gt 0) {
            $problems += ("SYNC_ANOMALY_DIVERGED_FROM_UPSTREAM: '$Branch' is ahead $($tracking.Ahead) " +
                          "and behind $($tracking.Behind) of '$upstream'")
            Write-Verdict -Key 'UPSTREAM_STATE' -Ok $false -Detail (
                "DIVERGED (ahead $($tracking.Ahead), behind $($tracking.Behind))$qualifier")
        } elseif ($tracking.Ahead -gt 0) {
            $problems += ("SYNC_ANOMALY_UNPUSHED: '$Branch' carries $($tracking.Ahead) commit(s) " +
                          "not on '$upstream'")
            Write-Verdict -Key 'UPSTREAM_STATE' -Ok $false -Detail "AHEAD $($tracking.Ahead)$qualifier"
        } elseif ($tracking.Behind -gt 0) {
            $problems += ("SYNC_ANOMALY_BEHIND_UPSTREAM: '$Branch' is behind '$upstream' by " +
                          "$($tracking.Behind) commit(s)")
            Write-Verdict -Key 'UPSTREAM_STATE' -Ok $false -Detail "BEHIND $($tracking.Behind)$qualifier"
        } else {
            Write-Verdict -Key 'UPSTREAM_STATE' -Ok $true -Detail "LEVEL$qualifier"
        }
    }

    $baseSha = Get-RefSha ('refs/remotes/' + $originMaster)
    if (-not $baseSha) {
        $problems += "cannot resolve $originMaster"
        Write-Verdict -Key 'BASE' -Ok $false -Detail "$originMaster does not resolve"
        return [pscustomobject]@{ Problems = @($problems); Classification = $classification; Base = '' }
    }
    Write-Verdict -Key 'BASE' -Ok $true -Detail "$originMaster at $baseSha$qualifier"

    if (Test-Ancestor $originMaster ('refs/heads/' + $Branch)) {
        $classification = 'SYNC_NOT_REQUIRED'
    } else {
        $classification = 'SYNC_REQUIRED'
    }
    Write-Field 'SYNC_CLASSIFICATION' ($classification + $qualifier)
    if ($classification -ceq 'SYNC_REQUIRED') {
        $missing = Get-ExclusiveCount ('refs/heads/' + $Branch) ('refs/remotes/' + $originMaster)
        Write-Field 'BEHIND_ORIGIN_MASTER' ([string]$missing + $qualifier)
        $exclusive = Get-ExclusiveCount ('refs/remotes/' + $originMaster) ('refs/heads/' + $Branch)
        if ($exclusive -eq 0) {
            <# master.md 2.10.5 retirement-pending exemption: such a lane carries
               no unmerged work, and its sync would merge an already-verified
               master into a branch that is deleted at retirement. Stated, not
               enforced - the exemption is the PL's call, not the tool's (D7). #>
            Write-Warn ("'$Branch' carries no commits outside $originMaster - master.md 2.10.5 " +
                        'exempts a retirement-pending lane from the sync')
        }
    }
    return [pscustomobject]@{ Problems = @($problems); Classification = $classification; Base = $baseSha }
}

function Complete-SyncPrepare($state, [string]$branch) {
    <# The pause point: the exact uncommitted state is measured and recorded, so
       finalize can prove it is still the one the operator verified (D5). #>
    $payload = Get-StatePayload $state
    $unmerged = Invoke-Git @('diff', '--name-only', '--diff-filter=U') -AllowFail
    if ($script:LastGitExit -ne 0 -or -not [string]::IsNullOrWhiteSpace($unmerged)) {
        Write-Bad 'the index still carries unmerged entries - the staged sync has no single tree'
        Write-GitDetail $unmerged
        return $EXIT_BLOCKED
    }
    $tree = Get-IndexDigest
    if (-not $tree) {
        Write-Bad 'git write-tree refused - the staged sync cannot be bound to a digest'
        return $EXIT_BLOCKED
    }
    $mergeHead = Get-MergeHead
    if (-not $mergeHead) {
        Write-Bad 'no MERGE_HEAD after a merge that reported success'
        return $EXIT_BLOCKED
    }
    $residue = Get-WorktreeResidue
    $payload.index = [pscustomobject]@{
        tree       = $tree
        merge_head = $mergeHead
        unstaged   = @($residue.Unstaged)
        untracked  = @($residue.Untracked)
    }
    <# D7. The tool records that a verification is OWED and what it is owed
       against; it never records that one happened. Whether the operator ran the
       master.md 6.3 procedure is organizational fact, and a tool that stored a
       verdict for it would be inventing evidence. #>
    $payload.evidence = [pscustomobject]@{
        verification = 'DECLARED - not asserted by this tool (master.md 6.3, D7)'
        bound_tree   = $tree
        bound_at     = (Get-UtcStamp)
    }
    $state.phase = $PHASE_SYNC_PREPARED
    $state.state_hashes = New-StateHashes $branch $branch
    Write-ControlState $state

    Write-Ok "staged sync bound to tree $tree"
    Write-Field 'SYNC_TREE' $tree
    Write-Field 'SYNC_MERGE_HEAD' $mergeHead
    Write-Host "phase: $PHASE_SYNC_PREPARED" -ForegroundColor Green
    Write-Host ''
    Write-Host 'The merge is staged and uncommitted. Run the master.md 6.3 verification' -ForegroundColor Gray
    Write-Host 'against exactly this state; this tool never asserts that you did.' -ForegroundColor Gray
    Write-Host 'After PASS:' -ForegroundColor Gray
    Write-Host "  .\tools\dev-lanes.ps1 sync finalize -RepoRoot $script:Root -Apply" -ForegroundColor White
    return $EXIT_OK
}

function Invoke-SyncResolution($state) {
    <#
        Re-entry from SYNC_CONFLICT. The human resolution is this operation's
        declared decision point - D2 leaves judgment with people, and D14 removed
        conflicts from `prepare` precisely because they belong to lane sync -
        so without this path the phase would be a dead end with only `abort` out
        of it, and the tool would stop one step short of what it exists for.

        It is a verified continuation, not an adoption: every SHA the run bound to
        must still hold, the open merge must still be the merge it started, and
        only the index class may have moved - MERGING_CONFLICTED -> MERGING.
    #>
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    $branch = [string]$payload.branch
    if (-not $Apply) {
        Write-Step "sync prepare $branch (preview - resolution of $($state.run_id))"
        Write-Field 'RUN_PHASE' $PHASE_SYNC_CONFLICT
        Write-Field 'RUN_MERGE_HEAD' ([string]$state.state_hashes.origin_master)
        Write-Field 'LIVE_INDEX_STATE' (Get-IndexStateClass)
        Write-Host ''
        Write-Host "  -- yours, not this tool's --" -ForegroundColor DarkGray
        Write-Host '    resolve the conflicted paths and git add them' -ForegroundColor White
        Write-PlannedCommands @(
            "git -C $script:Root fetch $Remote",
            "(re-prove the run's SHAs and the open merge, then record the tree digest)"
        )
        return (Complete-Preview @())
    }

    Write-Step "adopt the resolution of $($state.run_id) (-Apply)"
    Write-Step "fetch $Remote"
    Invoke-Git @('fetch', $Remote) -AllowFail | Out-Null
    if (-not (Test-StateHashBinding $state 'sync prepare' @('head', 'target_tip', 'return_tip', 'origin_master'))) {
        return $EXIT_BLOCKED
    }
    $mergeHead = Get-MergeHead
    $expected = [string]$state.state_hashes.origin_master
    if ($mergeHead -cne $expected) {
        Write-Bad "the open merge is merging '$mergeHead', not the '$expected' this run started"
        Write-Host '        A resolution belongs to the merge that produced the conflict.' -ForegroundColor Yellow
        Write-Host "        Exit: .\tools\dev-lanes.ps1 abort -RepoRoot $script:Root" -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    Write-Ok "open merge still carries $mergeHead"
    $indexState = Get-IndexStateClass
    if ($indexState -cne 'MERGING') {
        Write-Bad "merge/index state is '$indexState'; the resolution is not staged"
        $unmerged = Invoke-Git @('diff', '--name-only', '--diff-filter=U') -AllowFail
        Write-GitDetail $unmerged
        Write-Host '        Resolve every conflicted path and git add it, then re-run.' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    Write-Ok 'conflict resolved and staged'
    return (Complete-SyncPrepare $state $branch)
}

function Cmd-SyncPrepare {
    param([string]$branch)
    Assert-NoLegacyLock
    $state = Read-ControlState
    if ($null -ne $state -and [string]$state.operation_kind -ceq $KIND_SYNC -and
        [string]$state.phase -ceq $PHASE_SYNC_CONFLICT) {
        return (Invoke-SyncResolution $state)
    }
    Assert-Phase $state @($PHASE_IDLE) | Out-Null
    $originMaster = $Remote + '/' + $MasterRef

    if (-not $Apply) {
        Write-Step "sync prepare $branch (preview - nothing is mutated)"
        $verdict = Test-SyncPreconditions -Branch $branch
        if ($verdict.Classification -ceq 'SYNC_NOT_REQUIRED') {
            Write-PlannedCommands @("(none - '$branch' already contains $originMaster)")
        } else {
            Write-PlannedCommands (Get-SyncPreparePlan)
        }
        return (Complete-Preview $verdict.Problems)
    }

    Write-Step "sync prepare $branch (-Apply)"
    Write-Step "fetch $Remote"
    $fetched = Invoke-Git @('fetch', $Remote) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "fetch $Remote failed - nothing was merged"
        Write-GitDetail $fetched
        return $EXIT_BLOCKED
    }
    $verdict = Test-SyncPreconditions -Branch $branch -Fresh
    if ($verdict.Problems.Count -gt 0) {
        Write-Host ''
        Write-Host "SYNC BLOCKED ($($verdict.Problems.Count)):" -ForegroundColor Red
        foreach ($problem in $verdict.Problems) { Write-Host "  - $problem" -ForegroundColor Red }
        return $EXIT_BLOCKED
    }
    if ($verdict.Classification -ceq 'SYNC_NOT_REQUIRED') {
        <# A named no-op, not a refusal and not a merge: the branch already
           contains origin/master, so there is nothing to stage, no run to acquire
           and nothing for anyone to verify. #>
        Write-Ok "SYNC_NOT_REQUIRED - '$branch' already contains $originMaster; no run was started"
        return $EXIT_OK
    }

    $returnBranch = $branch
    Write-Step 'acquire control state'
    <# Acquired at SYNC_PREPARING, not at SYNC_PREPARED: nothing is staged yet,
       and a phase that named the pause point before the merge reached it would
       tell `status` something untrue for exactly as long as the merge takes. #>
    $state = New-ControlState -Kind $KIND_SYNC -Phase $PHASE_SYNC_PREPARING `
        -Lane $script:Root -Branch $branch -ReturnBranch $returnBranch `
        -Hashes (New-StateHashes $branch $returnBranch) `
        -Extra ([ordered]@{
            base     = [string]$verdict.Base
            index    = $null
            evidence = $null
            commit   = $null
        })
    $state.run_id = $script:InvocationRunId
    if (-not (New-ControlStateAcquisition $state)) {
        Write-Bad "another run acquired the control state first: $script:StatePath"
        return $EXIT_BLOCKED
    }
    Set-BoundRunId $state
    Write-Ok "run $($state.run_id) acquired ('$branch' at $($state.state_hashes.return_tip))"

    Write-Step "merge --no-ff --no-commit $originMaster"
    $merged = Invoke-Git @('merge', '--no-ff', '--no-commit', $originMaster) -AllowFail
    $mergeExit = $script:LastGitExit
    $indexState = Get-IndexStateClass

    if ($mergeExit -ne 0 -and $indexState -ceq 'MERGING_CONFLICTED') {
        <# Reachable BY DESIGN. D14 made conflicts structurally impossible in
           `prepare` - once origin/master is contained in the target and master is
           fast-forwarded, the merge base IS master - and D20 recorded that they
           belong here instead. This is the mission decision point: the tool stops,
           keeps the MERGING state, and leaves the resolution to a person. #>
        $state.phase = $PHASE_SYNC_CONFLICT
        $state.state_hashes = New-StateHashes $branch $returnBranch
        Write-ControlState $state
        Write-Bad "merge conflict - run held at $PHASE_SYNC_CONFLICT"
        Write-GitDetail $merged
        Write-Field 'RUN_PRE_SYNC_TIP' ([string]$state.state_hashes.return_tip)
        Write-Field 'RUN_MERGE_HEAD' (Get-MergeHead)
        Write-Host ''
        Write-Host 'The MERGING state is left in place: resolving it is a human decision' -ForegroundColor Yellow
        Write-Host 'this tool does not make (master.md 2.10.6).' -ForegroundColor Yellow
        Write-Host '  resolve the conflicted paths, then stage them:' -ForegroundColor Gray
        Write-Host "    git -C $script:Root add <paths>" -ForegroundColor White
        Write-Host '  then continue:' -ForegroundColor Gray
        Write-Host "    .\tools\dev-lanes.ps1 sync prepare -RepoRoot $script:Root -Apply" -ForegroundColor White
        Write-Host '  or give up on this sync:' -ForegroundColor Gray
        Write-Host "    .\tools\dev-lanes.ps1 abort -RepoRoot $script:Root" -ForegroundColor White
        return $EXIT_BLOCKED
    }

    if ($mergeExit -ne 0) {
        <# Not a conflict: a held index lock, an untracked file in the way. The D16
           contract restores identically for both, which is exactly why it
           tolerates "no merge to abort". #>
        Write-Bad "merge $originMaster failed without a conflict - restoring '$branch'"
        Write-GitDetail $merged
        if (-not (Invoke-AbortContract $state)) { return $EXIT_BLOCKED }
        Write-Host "phase: $PHASE_ABORTED (run closed)" -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    return (Complete-SyncPrepare $state $branch)
}

function Test-SyncFinalizePreconditions($state) {
    <#
        Everything finalize has to be true before it commits, proven from live
        Git. The bound tree is the centre of it: the finalize commit is built from
        the same index, so an equal tree id is the proof that what gets committed
        is what was verified - and every deviation prints both digests, because
        "something changed" is not a diagnosis.
    #>
    $payload = Get-StatePayload $state
    $branch = [string]$payload.branch
    $problems = @()

    if (-not (Test-StateHashBinding $state 'sync finalize' `
              @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state'))) {
        $problems += 'state-hash binding broken'
    }

    $checkedOut = Get-CheckedOutBranch
    if ($checkedOut -cne $branch) {
        $problems += "'$branch' is not the branch checked out in $script:Root (that is '$checkedOut')"
        Write-Verdict -Key 'CHECKED_OUT' -Ok $false -Detail "worktree is on '$checkedOut'"
    } else {
        Write-Verdict -Key 'CHECKED_OUT' -Ok $true -Detail $checkedOut
    }

    $recordedTree = ''
    $recordedMergeHead = ''
    if ($null -ne $payload.index) {
        $recordedTree = [string]$payload.index.tree
        $recordedMergeHead = [string]$payload.index.merge_head
    }
    if (-not $recordedTree) {
        $problems += 'the run recorded no index digest'
        Write-Verdict -Key 'BOUND_SYNC' -Ok $false -Detail 'the run recorded no index digest'
        return $problems
    }

    $liveMergeHead = Get-MergeHead
    if ($liveMergeHead -cne $recordedMergeHead) {
        $problems += "the open merge carries '$liveMergeHead', not the recorded '$recordedMergeHead'"
        Write-Verdict -Key 'MERGE_HEAD' -Ok $false -Detail "'$liveMergeHead' is not the recorded '$recordedMergeHead'"
    } else {
        Write-Verdict -Key 'MERGE_HEAD' -Ok $true -Detail $liveMergeHead
    }

    $liveTree = Get-IndexDigest
    Write-Field 'RECORDED_TREE' $recordedTree
    Write-Field 'LIVE_TREE' $liveTree
    if (-not $liveTree) {
        $problems += 'git write-tree refuses: the index carries unmerged entries'
        Write-Verdict -Key 'BOUND_SYNC' -Ok $false -Detail 'the index has no single tree'
    } elseif ($liveTree -cne $recordedTree) {
        $problems += ("the staged tree is $liveTree, not the $recordedTree this run bound - " +
                      'the index moved after prepare')
        Write-Verdict -Key 'BOUND_SYNC' -Ok $false -Detail "$liveTree is not the bound $recordedTree"
    } else {
        Write-Verdict -Key 'BOUND_SYNC' -Ok $true -Detail "staged tree == bound tree $recordedTree"
    }

    <# Recorded at prepare and required unchanged, for two reasons: the clean
       postcondition is unreachable if either grew, and the verification the
       operator ran covered the state as it was measured. Both digests are printed
       above whatever the deviation is, so every refusal here names them. #>
    $residue = Get-WorktreeResidue
    $recordedUnstaged = @()
    $recordedUntracked = @()
    if ($null -ne $payload.index) {
        $recordedUnstaged = @($payload.index.unstaged)
        $recordedUntracked = @($payload.index.untracked)
    }
    $unstagedNow = (@($residue.Unstaged) -join ' ')
    $unstagedThen = ($recordedUnstaged -join ' ')
    if ($unstagedNow -cne $unstagedThen) {
        $problems += "unstaged tracked changes differ from prepare (now: '$unstagedNow', then: '$unstagedThen')"
        Write-Verdict -Key 'UNSTAGED' -Ok $false -Detail "'$unstagedNow' is not the recorded '$unstagedThen'"
    } else {
        Write-Verdict -Key 'UNSTAGED' -Ok $true -Detail 'unchanged since prepare'
    }
    $untrackedNow = (@($residue.Untracked) -join ' ')
    $untrackedThen = ($recordedUntracked -join ' ')
    if ($untrackedNow -cne $untrackedThen) {
        $problems += "untracked files differ from prepare (now: '$untrackedNow', then: '$untrackedThen')"
        Write-Verdict -Key 'UNTRACKED' -Ok $false -Detail "'$untrackedNow' is not the recorded '$untrackedThen'"
    } else {
        Write-Verdict -Key 'UNTRACKED' -Ok $true -Detail 'unchanged since prepare'
    }

    return $problems
}

function Invoke-SyncPush($state) {
    <# The published half of finalize, reached by a first attempt and by a
       verified continuation alike. #>
    $payload = Get-StatePayload $state
    $branch = [string]$payload.branch
    $head = [string]$payload.commit

    Write-Step "push $Remote $branch"
    $pushed = Invoke-Git @('push', $Remote, $branch) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "push $Remote $branch failed - run stays at $PHASE_SYNC_PENDING_PUSH"
        Write-GitDetail $pushed
        <# D18. The commit is not rolled back. Resetting it would be forbidden
           anyway (D17), but the reason is that a push which failed after the
           remote accepted the ref is indistinguishable from one that never
           arrived, and undoing the commit under that uncertainty would destroy
           the local copy of work that may already be published. #>
        Write-Host '        The commit is kept: it may already be on the remote, and undoing it' -ForegroundColor Yellow
        Write-Host '        under that uncertainty would destroy the local copy of published work (D18).' -ForegroundColor Yellow
        Write-Host '        Verified continuation (re-proves the commit, then re-pushes):' -ForegroundColor Yellow
        Write-Host "          .\tools\dev-lanes.ps1 sync finalize -RepoRoot $script:Root -Apply" -ForegroundColor White
        Write-Host "        Otherwise escalate; the run is recorded at $script:StatePath" -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    Write-Step 'prove the sync'
    $problems = @()
    $base = [string]$payload.base
    <# Containment is proven against the base this run merged, not against a live
       origin/master: if master moved after the merge the state-hash binding has
       already refused, and measuring against a ref that moved would turn a
       correct sync into a false failure. #>
    if (-not (Test-Ancestor $base ('refs/heads/' + $branch))) {
        $problems += "'$branch' does not contain the $base it merged"
        Write-Verdict -Key 'CONTAINS_BASE' -Ok $false -Detail "$base is not an ancestor of '$branch'"
    } else {
        Write-Verdict -Key 'CONTAINS_BASE' -Ok $true -Detail "'$branch' contains $base"
    }

    $tip = Get-RefSha ('refs/heads/' + $branch)
    $remoteTip = Get-RefSha ('refs/remotes/' + $Remote + '/' + $branch)
    Write-Field 'SYNC_COMMIT' $tip
    if ($tip -cne $head) {
        $problems += "'$branch' is at $tip, not the $head this run committed"
        Write-Verdict -Key 'TIP' -Ok $false -Detail "$tip is not the committed $head"
    } else {
        Write-Verdict -Key 'TIP' -Ok $true -Detail $tip
    }
    if ($remoteTip -cne $tip) {
        $problems += "'$Remote/$branch' is at '$remoteTip', not the local tip $tip"
        Write-Verdict -Key 'PUBLISHED' -Ok $false -Detail "$Remote/$branch is at '$remoteTip', not $tip"
    } else {
        Write-Verdict -Key 'PUBLISHED' -Ok $true -Detail "$Remote/$branch == $tip"
    }
    if (Get-MergeHead) {
        $problems += 'a merge is still open after the commit'
        Write-Verdict -Key 'MERGE_STATE' -Ok $false -Detail 'MERGE_HEAD still present'
    } else {
        Write-Verdict -Key 'MERGE_STATE' -Ok $true -Detail 'no merge in progress'
    }
    if (Test-CleanWorktree) {
        Write-Verdict -Key 'WORKTREE' -Ok $true -Detail 'clean'
    } else {
        $problems += 'worktree is not clean after the sync'
        Write-Verdict -Key 'WORKTREE' -Ok $false -Detail 'not clean'
    }

    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "SYNC POSTCONDITIONS FAILED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host "Run stays at $PHASE_SYNC_PENDING_PUSH; nothing is rolled back (D18)." -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    Close-ControlState $state $PHASE_SYNCED | Out-Null
    Write-Host "phase: $PHASE_SYNCED (run closed and archived)" -ForegroundColor Green
    return $EXIT_OK
}

function Invoke-SyncPushContinuation($state) {
    <# D18's forward exit for a commit that is published, or may be. #>
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    $branch = [string]$payload.branch
    $head = [string]$payload.commit
    if (-not $Apply) {
        Write-Step "sync finalize $branch (preview - continuation of $($state.run_id))"
        Write-Field 'RUN_PHASE' $PHASE_SYNC_PENDING_PUSH
        Write-Field 'RUN_SYNC_COMMIT' $head
        Write-PlannedCommands @("git -C $script:Root push $Remote $branch")
        return (Complete-Preview @())
    }
    Write-Step "continue $($state.run_id) from $PHASE_SYNC_PENDING_PUSH"
    Write-Step "fetch $Remote"
    Invoke-Git @('fetch', $Remote) -AllowFail | Out-Null
    $problems = @()
    $tip = Get-RefSha ('refs/heads/' + $branch)
    if ($tip -cne $head) {
        $problems += "'$branch' is at $tip, not the $head this run committed"
        Write-Verdict -Key 'TIP' -Ok $false -Detail "$tip is not the committed $head"
    } else {
        Write-Verdict -Key 'TIP' -Ok $true -Detail $tip
    }
    if (Get-MergeHead) {
        $problems += 'a merge is open; this run already committed its own'
        Write-Verdict -Key 'MERGE_STATE' -Ok $false -Detail 'MERGE_HEAD present'
    } else {
        Write-Verdict -Key 'MERGE_STATE' -Ok $true -Detail 'no merge in progress'
    }
    if (Test-CleanWorktree) {
        Write-Verdict -Key 'WORKTREE' -Ok $true -Detail 'clean'
    } else {
        $problems += 'worktree is not clean'
        Write-Verdict -Key 'WORKTREE' -Ok $false -Detail 'not clean'
    }
    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "CONTINUATION BLOCKED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        return $EXIT_BLOCKED
    }
    return (Invoke-SyncPush $state)
}

function Cmd-SyncFinalize {
    Assert-NoLegacyLock
    $state = Read-ControlState
    if ($null -ne $state -and [string]$state.operation_kind -ceq $KIND_SYNC -and
        [string]$state.phase -ceq $PHASE_SYNC_PENDING_PUSH) {
        return (Invoke-SyncPushContinuation $state)
    }
    Assert-Phase $state @($PHASE_SYNC_PREPARED) | Out-Null
    Set-BoundRunId $state
    if ([string]$state.operation_kind -cne $KIND_SYNC) {
        Write-Bad "phase $PHASE_SYNC_PREPARED on operation_kind '$($state.operation_kind)'"
        return $EXIT_ILLEGAL
    }
    $payload = Get-StatePayload $state
    $branch = [string]$payload.branch

    if (-not $Apply) {
        <# No fetch here - a preview mutates nothing, not even a remote-tracking
           ref - so origin/master is compared as it stands and may be stale. That
           is exactly why -Apply proves it again after fetching. #>
        Write-Step "sync finalize $branch (preview - nothing is mutated)"
        Write-FetchEvidenceField
        $problems = @(Test-SyncFinalizePreconditions $state)
        Write-PlannedCommands (Get-SyncFinalizePlan $branch)
        return (Complete-Preview $problems)
    }

    Write-Step "sync finalize $branch (-Apply)"
    Write-Step "fetch $Remote"
    $fetched = Invoke-Git @('fetch', $Remote) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "fetch $Remote failed - nothing was committed"
        Write-GitDetail $fetched
        return $EXIT_BLOCKED
    }
    $problems = @(Test-SyncFinalizePreconditions $state)
    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "SYNC FINALIZE BLOCKED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host "Run stays at $PHASE_SYNC_PREPARED. Restore the verified state, or run 'abort'." -ForegroundColor Gray
        return $EXIT_BLOCKED
    }

    $boundTree = [string]$payload.index.tree
    Write-Step 'commit --no-edit'
    $committed = Invoke-Git @('commit', '--no-edit') -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad 'commit --no-edit failed - nothing was committed or pushed'
        Write-GitDetail $committed
        Write-Host "        Run stays at $PHASE_SYNC_PREPARED; the staged merge is untouched." -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    $head = Get-RefSha 'HEAD'
    $payload.commit = $head
    $state.phase = $PHASE_SYNC_PENDING_PUSH
    $state.state_hashes = New-StateHashes $branch $branch
    Write-ControlState $state
    Write-Ok "committed $head"

    <# Defence in depth on the one claim finalize makes: the commit carries the
       bound tree and nothing else. It cannot fail once the checks above passed,
       which is exactly why an unexpected failure here escalates instead of
       pushing - and the commit is still not rolled back (D18). #>
    $committedTree = Invoke-Git @('rev-parse', 'HEAD^{tree}') -AllowFail
    if ($script:LastGitExit -ne 0) { $committedTree = '' }
    $committedTree = ([string]$committedTree).Trim()
    if ($committedTree -cne $boundTree) {
        Write-Bad "the commit carries tree $committedTree, not the bound $boundTree - nothing is pushed"
        Write-Host "        The commit stands (D18) and this run holds at $PHASE_SYNC_PENDING_PUSH." -ForegroundColor Yellow
        Write-Host '        Escalate: the committed state is not the verified one.' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    Write-Ok "commit carries the bound tree $boundTree"

    return (Invoke-SyncPush $state)
}

# ============================================================================
# retirement - master.md 2.10.6, tool-guarded (D13, D17, D18)
# ============================================================================

function Get-RemotePushUrl {
    <# The URL a push would actually go to. `git remote get-url --push` answers
       with pushurl when one is configured and with the fetch URL otherwise, which
       is the distinction that matters here: after a refused delete the only
       honest question is what the remote WE PUSHED TO holds, and asking the
       fetch URL would answer about a different endpoint whenever they differ. #>
    $url = Invoke-Git @('remote', 'get-url', '--push', $Remote) -AllowFail
    if ($script:LastGitExit -ne 0) { return '' }
    return ([string]$url).Trim()
}

function Get-PublishedBranchSha([string]$branch) {
    <# What the remote holds for refs/heads/<branch> RIGHT NOW, read from the
       remote itself rather than from a remote-tracking ref this process may have
       fetched minutes ago. Read-only: ls-remote moves nothing on either side.

       Three outcomes, and they are not collapsed: a SHA, 'ABSENT' (the remote
       answered and has no such ref), 'UNKNOWN' (the remote did not answer, so
       nothing at all is proven). A tool that reported an unreachable remote as
       "the branch is gone" would turn a network failure into a deletion claim. #>
    $url = Get-RemotePushUrl
    if (-not $url) { return 'UNKNOWN' }
    $raw = Invoke-Git @('ls-remote', $url, ('refs/heads/' + $branch)) -AllowFail
    if ($script:LastGitExit -ne 0) { return 'UNKNOWN' }
    foreach ($line in (([string]$raw) -split "`n")) {
        $parts = @(-split $line.Trim())
        if ($parts.Count -ge 2 -and $parts[1] -ceq ('refs/heads/' + $branch)) {
            return $parts[0]
        }
    }
    return 'ABSENT'
}

function New-RetireLease([string]$branch, [string]$remoteTip) {
    <#
        The lease git enforces, built from the SHA THIS RUN PROVED.

        `--force-with-lease=<ref>:<sha>` sends that sha to the receiving side as
        the expected old value, and the receiving side refuses the update unless
        the ref still holds it - a compare-and-swap performed where the ref lives,
        not a comparison this process makes and then hopes stays true until the
        push arrives.

        The bare `--force-with-lease` form is deliberately NOT used: it leases
        against the remote-tracking ref, which this command's own `fetch --prune`
        has just rewritten, so it would lease against whatever the remote said a
        moment ago instead of against the tip the containment proof was taken on.
    #>
    return ('refs/heads/' + $branch + ':' + $remoteTip)
}

function Get-RetirePlan([string]$branch, [string]$remoteTip) {
    $originMaster = $Remote + '/' + $MasterRef
    $lease = New-RetireLease $branch $remoteTip
    return @(
        "git -C $script:Root fetch --prune $Remote",
        "git -C $script:Root rev-list --count $originMaster..refs/heads/$branch (must be 0)",
        "git -C $script:Root rev-list --count $originMaster..refs/remotes/$Remote/$branch (must be 0)",
        "git -C $script:Root push --force-with-lease=$lease $Remote --delete $branch",
        "git -C $script:Root branch -d $branch"
    )
}

function Test-RetirePreconditions {
    <#
        master.md 2.10.6 as a proof rather than as a reading. Every condition is
        evaluated in one pass so the operator sees all of them, and the two
        containment measurements are reported SEPARATELY: a local tip carrying
        unmerged work and a remote tip carrying unmerged work are different
        situations with different repairs, and a single "not contained" line
        would be exactly the message collapse this BL exists to undo.
    #>
    param([string]$Branch, [switch]$Fresh)
    $problems = @()
    $qualifier = ''
    if (-not $Fresh) { $qualifier = ' (UNVERIFIED_FRESHNESS)' }
    $originMaster = $Remote + '/' + $MasterRef
    $remoteRef = $Remote + '/' + $Branch
    $verdict = [pscustomobject]@{ Problems = @(); LocalTip = ''; RemoteTip = '' }

    Write-FetchEvidenceField -Fresh:$Fresh

    if ($Branch -ceq $MasterRef) {
        $problems += "'$MasterRef' is not a retirable branch"
        Write-Verdict -Key 'TARGET' -Ok $false -Detail "'$MasterRef' is the integration target, not a lane branch"
        $verdict.Problems = $problems
        return $verdict
    }
    $grammar = Test-BranchGrammar -Name $Branch
    if ($grammar.Problem) {
        <# The same token that authorizes a branch authorizes its retirement. A
           branch this tool could never have created - `assign` refuses the same
           name - is not one it will delete on the operator's behalf: deletion is
           the one mutation with no undo, so the target is held to the naming
           grammar rather than to whatever string was typed. #>
        $problems += $grammar.Problem
        Write-Verdict -Key 'GRAMMAR' -Ok $false -Detail $grammar.Problem
    } else {
        Write-Verdict -Key 'GRAMMAR' -Ok $true -Detail (
            "lane $($grammar.Lane), type $($grammar.Type), BL $($grammar.BL), name $($grammar.BLName)")
    }

    $localTip = Get-RefSha ('refs/heads/' + $Branch)
    $verdict.LocalTip = $localTip
    if (-not $localTip) {
        $problems += "local branch '$Branch' does not exist"
        Write-Verdict -Key 'BRANCH_LOCAL' -Ok $false -Detail "refs/heads/$Branch does not resolve"
    } else {
        Write-Verdict -Key 'BRANCH_LOCAL' -Ok $true -Detail "refs/heads/$Branch at $localTip"
    }

    <# `git worktree list` is the enumeration source (master.md 2.10.5). Asking
       only this worktree would miss the lane that actually holds the branch, and
       `branch -d` would then refuse at mutation time with git's message instead
       of this command's - after the remote delete had already happened. #>
    $occupant = $null
    foreach ($worktree in (Get-Worktrees)) {
        if ($worktree.Branch -ceq $Branch) { $occupant = $worktree; break }
    }
    if ($null -ne $occupant) {
        $problems += "'$Branch' is checked out in $($occupant.Path)"
        Write-Verdict -Key 'WORKTREE_OCCUPANCY' -Ok $false -Detail "checked out in $($occupant.Path)"
    } else {
        Write-Verdict -Key 'WORKTREE_OCCUPANCY' -Ok $true -Detail 'checked out in no worktree'
    }

    $remoteTip = Get-RefSha ('refs/remotes/' + $remoteRef)
    $verdict.RemoteTip = $remoteTip
    if (-not $remoteTip) {
        <# Not a silent local-only retirement. Half the proof lives on the remote
           tip, and a branch with no remote tip has no lease to take either - so
           the one case where this is legitimate (this tool already deleted the
           remote) is a PHASE, reached by continuation, never by a fresh run. #>
        $problems += "no $remoteRef to prove or lease"
        Write-Verdict -Key 'BRANCH_REMOTE' -Ok $false -Detail "$remoteRef does not resolve$qualifier"
    } else {
        Write-Verdict -Key 'BRANCH_REMOTE' -Ok $true -Detail "$remoteRef at $remoteTip$qualifier"
    }

    $baseSha = Get-RefSha ('refs/remotes/' + $originMaster)
    if (-not $baseSha) {
        $problems += "cannot resolve $originMaster"
        Write-Verdict -Key 'BASE' -Ok $false -Detail "$originMaster does not resolve"
        $verdict.Problems = $problems
        return $verdict
    }
    Write-Verdict -Key 'BASE' -Ok $true -Detail "$originMaster at $baseSha$qualifier"

    if ($localTip) {
        $exclusiveLocal = Get-ExclusiveCount $originMaster ('refs/heads/' + $Branch)
        if ($exclusiveLocal -ne 0) {
            $problems += "local '$Branch' carries $exclusiveLocal commit(s) outside $originMaster"
            Write-Verdict -Key 'CONTAINMENT_LOCAL' -Ok $false -Detail (
                "$exclusiveLocal commit(s) in $originMaster..refs/heads/$Branch$qualifier")
        } else {
            Write-Verdict -Key 'CONTAINMENT_LOCAL' -Ok $true -Detail (
                "0 commits in $originMaster..refs/heads/$Branch$qualifier")
        }
    }
    if ($remoteTip) {
        $exclusiveRemote = Get-ExclusiveCount $originMaster ('refs/remotes/' + $remoteRef)
        if ($exclusiveRemote -ne 0) {
            $problems += "$remoteRef carries $exclusiveRemote commit(s) outside $originMaster"
            Write-Verdict -Key 'CONTAINMENT_REMOTE' -Ok $false -Detail (
                "$exclusiveRemote commit(s) in $originMaster..refs/remotes/$remoteRef$qualifier")
        } else {
            Write-Verdict -Key 'CONTAINMENT_REMOTE' -Ok $true -Detail (
                "0 commits in $originMaster..refs/remotes/$remoteRef$qualifier")
        }
    }

    $verdict.Problems = $problems
    return $verdict
}

function Invoke-RetireLocalDelete($state, [string]$branch) {
    <#
        The second half of the retirement, reached by a first attempt and by a
        verified continuation alike - one code path, so a retry cannot become a
        weaker check than the original.

        `-d` is git's own merged-ness check and it is kept even though this run
        has already proven double containment: defence in depth beats
        proof-replaces-check (D13). When it refuses anyway the answer is BLOCKED
        and escalation - never `-D`, which is forbidden outright (D17) and which
        would settle a disagreement between two safety checks by deleting.
    #>
    $payload = Get-StatePayload $state
    Write-Step "branch -d $branch"
    $deleted = Invoke-Git @('branch', '-d', $branch) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "branch -d $branch refused - run stays at $PHASE_RETIRE_PENDING_LOCAL"
        Write-GitDetail $deleted
        Write-Host '        The remote branch IS deleted; only the local ref is left, and it is' -ForegroundColor Yellow
        Write-Host '        not force-deleted: git refusing -d after this run proved 0/0' -ForegroundColor Yellow
        Write-Host '        containment is two safety checks disagreeing, and -D would settle' -ForegroundColor Yellow
        Write-Host '        that by deleting. -D is forbidden for every command (D17); it was' -ForegroundColor Yellow
        Write-Host '        NOT attempted here and no fallback exists.' -ForegroundColor Yellow
        Write-Host '        Verified continuation (re-proves the tip and the deleted remote):' -ForegroundColor Yellow
        Write-Host "          .\tools\dev-lanes.ps1 retire -Branch $branch -RepoRoot $script:Root -Apply" -ForegroundColor White
        Write-Host "        Otherwise escalate; the run is recorded at $script:StatePath" -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    Write-Step 'prove the retirement'
    $problems = @()
    $localTip = Get-RefSha ('refs/heads/' + $branch)
    if ($localTip) {
        $problems += "refs/heads/$branch still resolves at $localTip after branch -d reported success"
        Write-Verdict -Key 'LOCAL_DELETED' -Ok $false -Detail "refs/heads/$branch is still at $localTip"
    } else {
        Write-Verdict -Key 'LOCAL_DELETED' -Ok $true -Detail "refs/heads/$branch is gone"
    }
    $published = Get-PublishedBranchSha $branch
    if ($published -cne 'ABSENT') {
        $problems += "$Remote still holds refs/heads/$branch ($published)"
        Write-Verdict -Key 'REMOTE_DELETED' -Ok $false -Detail "$Remote reports $published"
    } else {
        Write-Verdict -Key 'REMOTE_DELETED' -Ok $true -Detail "$Remote has no refs/heads/$branch"
    }
    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "RETIRE POSTCONDITIONS FAILED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host "Run stays at $PHASE_RETIRE_PENDING_LOCAL; nothing is recreated (D18)." -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }

    Write-Field 'RETIRED_BRANCH' $branch
    Write-Field 'RETIRED_TIP' ([string]$payload.local_tip)
    Close-ControlState $state $PHASE_RETIRED | Out-Null
    Write-Host "phase: $PHASE_RETIRED (run closed and archived)" -ForegroundColor Green
    return $EXIT_OK
}

function Invoke-RetireRemoteDelete($state, [string]$branch) {
    <#
        The published half. The lease is the whole safety property here, so the
        refusal path is written first-class rather than as an error handler: when
        the push fails, what the remote holds is READ AGAIN and reported beside
        what the run proved, because "the delete was refused" without both SHAs
        does not tell the operator whether they raced a colleague or lost a
        connection.
    #>
    $payload = Get-StatePayload $state
    $lease = [string]$payload.lease
    $remoteTip = [string]$payload.remote_tip
    $returnBranch = [string]$payload.return_branch

    Write-Step "push --force-with-lease=$lease $Remote --delete $branch"
    $pushed = Invoke-Git @('push', ('--force-with-lease=' + $lease), $Remote,
                           '--delete', $branch) -AllowFail
    if ($script:LastGitExit -ne 0) {
        $actual = Get-PublishedBranchSha $branch
        Write-GitDetail $pushed
        Write-Field 'LEASE_EXPECTED' $remoteTip
        Write-Field 'LEASE_ACTUAL' $actual
        if ($actual -ceq 'ABSENT') {
            <# The delete landed and the report of it did not. Recreating the ref
               is not an option (D18: no automatic rollback of a published
               mutation) and neither is pretending nothing happened - the run
               moves to the declared partial state and finishes the local half. #>
            Write-Warn "the push reported failure but $Remote no longer holds refs/heads/$branch"
            Write-Warn 'the remote delete IS published; the run continues at the declared partial state'
            $state.phase = $PHASE_RETIRE_PENDING_LOCAL
            $state.state_hashes = New-StateHashes $branch $returnBranch
            Write-ControlState $state
            return (Invoke-RetireLocalDelete $state $branch)
        }
        if ($actual -ceq 'UNKNOWN') {
            Write-Bad "the leased remote delete failed and $Remote could not be re-read"
            Write-Host '        Whether the delete landed is therefore UNPROVEN, and this run will' -ForegroundColor Yellow
            Write-Host '        not guess: nothing local is deleted and the run is held open.' -ForegroundColor Yellow
            Write-Host "        Re-run when the remote answers: .\tools\dev-lanes.ps1 retire -Branch $branch -RepoRoot $script:Root -Apply" -ForegroundColor White
            Write-Host "        Otherwise escalate; the run is recorded at $script:StatePath" -ForegroundColor Yellow
            return $EXIT_BLOCKED
        }
        if ($actual -cne $remoteTip) {
            Write-Bad "lease refused: $Remote/$branch moved after this run proved it"
            Write-Host "        proved:  $remoteTip" -ForegroundColor Red
            Write-Host "        remote:  $actual" -ForegroundColor Red
            Write-Host '        Nothing was deleted, locally or remotely. The commits that arrived' -ForegroundColor Yellow
            Write-Host '        after the proof have never been shown to be contained in' -ForegroundColor Yellow
            Write-Host "        $Remote/$MasterRef, and a retirement proves that before it deletes." -ForegroundColor Yellow
            Write-Host "        Re-run to re-prove against the new tip:" -ForegroundColor Yellow
            Write-Host "          .\tools\dev-lanes.ps1 retire -Branch $branch -RepoRoot $script:Root -Apply" -ForegroundColor White
        } else {
            Write-Bad "the leased remote delete failed while $Remote/$branch still holds the proved tip"
            Write-Host '        The lease held; the push itself did not. Nothing was deleted.' -ForegroundColor Yellow
        }
        Close-ControlState $state $PHASE_ABORTED | Out-Null
        return $EXIT_BLOCKED
    }

    $published = Get-PublishedBranchSha $branch
    if ($published -cne 'ABSENT') {
        <# The push reported success and the ref is still there - the one claim
           this half makes is false, so it is not carried forward. Nothing local
           is deleted on a remote state that contradicts its own report. #>
        Write-Bad "push reported success but $Remote still holds refs/heads/$branch ($published)"
        Write-Host '        The local branch is NOT deleted: the remote half of the retirement' -ForegroundColor Yellow
        Write-Host '        is unproven, and a local delete on that evidence would be a guess.' -ForegroundColor Yellow
        Close-ControlState $state $PHASE_ABORTED | Out-Null
        return $EXIT_BLOCKED
    }
    Write-Ok "$Remote/$branch deleted under the lease on $remoteTip"
    $tracking = Get-RefSha ('refs/remotes/' + $Remote + '/' + $branch)
    if ($tracking) {
        Write-Warn "refs/remotes/$Remote/$branch still resolves locally at $tracking (stale tracking ref)"
    } else {
        Write-Ok "refs/remotes/$Remote/$branch pruned"
    }

    <# D18. From here the retirement is half published: the remote ref is gone and
       cannot be put back by this tool, so the run declares the partial state
       BEFORE the local delete is attempted rather than after it fails. #>
    $state.phase = $PHASE_RETIRE_PENDING_LOCAL
    $state.state_hashes = New-StateHashes $branch $returnBranch
    Write-ControlState $state
    Write-Ok "phase: $PHASE_RETIRE_PENDING_LOCAL"

    return (Invoke-RetireLocalDelete $state $branch)
}

function Invoke-RetireContinuation($state, [string]$branch) {
    <#
        D18's forward exit for a retirement whose remote half is published.

        What it re-proves is deliberately not the full state-hash set: a local
        `-d` refusal is repaired by making HEAD contain the tip - a merge or a
        fast-forward of the return branch - so binding HEAD or the return tip
        would refuse exactly the repair that unblocks the run, leaving a pending
        state with no forward exit, which is what D18 forbids.

        What must still hold is what the deletion depends on: the branch is still
        the tip this run proved, that tip is still contained in a freshly fetched
        origin/master, and the remote half is still gone.
    #>
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    $recorded = [string]$payload.branch
    if ($branch -and $branch -cne $recorded) {
        Write-Bad "the pending run is retiring '$recorded', not '$branch'"
        Write-Host '        A continuation continues its own run; it never adopts another name.' -ForegroundColor Yellow
        return $EXIT_ILLEGAL
    }
    if (-not $Apply) {
        Write-Step "retire $recorded (preview - continuation of $($state.run_id))"
        Write-Field 'RUN_PHASE' $PHASE_RETIRE_PENDING_LOCAL
        Write-Field 'RUN_LOCAL_TIP' ([string]$payload.local_tip)
        Write-Field 'RUN_REMOTE_TIP' ([string]$payload.remote_tip)
        Write-PlannedCommands @("git -C $script:Root branch -d $recorded")
        return (Complete-Preview @())
    }

    Write-Step "continue $($state.run_id) from $PHASE_RETIRE_PENDING_LOCAL"
    Write-Step "fetch --prune $Remote"
    Invoke-Git @('fetch', '--prune', $Remote) -AllowFail | Out-Null
    if (-not (Test-StateHashBinding $state 'retire' @('target_tip'))) {
        return $EXIT_BLOCKED
    }
    $problems = @()
    $originMaster = $Remote + '/' + $MasterRef
    $exclusiveLocal = Get-ExclusiveCount $originMaster ('refs/heads/' + $recorded)
    if ($exclusiveLocal -ne 0) {
        $problems += "local '$recorded' carries $exclusiveLocal commit(s) outside $originMaster"
        Write-Verdict -Key 'CONTAINMENT_LOCAL' -Ok $false -Detail (
            "$exclusiveLocal commit(s) in $originMaster..refs/heads/$recorded")
    } else {
        Write-Verdict -Key 'CONTAINMENT_LOCAL' -Ok $true -Detail (
            "0 commits in $originMaster..refs/heads/$recorded")
    }
    $published = Get-PublishedBranchSha $recorded
    if ($published -cne 'ABSENT') {
        $problems += "$Remote holds refs/heads/$recorded again ($published)"
        Write-Verdict -Key 'REMOTE_DELETED' -Ok $false -Detail "$Remote reports $published"
    } else {
        Write-Verdict -Key 'REMOTE_DELETED' -Ok $true -Detail "$Remote has no refs/heads/$recorded"
    }
    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "CONTINUATION BLOCKED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        return $EXIT_BLOCKED
    }
    return (Invoke-RetireLocalDelete $state $recorded)
}

function Invoke-RetireInterrupted($state, [string]$branch) {
    <#
        A run whose process died between acquiring the lane and learning what its
        push did. RETIRING is the only phase where this tool does not know whether
        a published mutation happened, and the answer is not guessed from the
        phase: the remote is ASKED.

        Without this path the phase would be a dead end - `retire` refuses outside
        IDLE and `abort` refuses outside its pre-publication domain - and a dead
        end is what D18 forbids: continuation or escalation, never a run nobody
        can move.
    #>
    Set-BoundRunId $state
    $payload = Get-StatePayload $state
    $recorded = [string]$payload.branch
    $remoteTip = [string]$payload.remote_tip
    if ($branch -and $branch -cne $recorded) {
        Write-Bad "the interrupted run is retiring '$recorded', not '$branch'"
        Write-Host '        A continuation continues its own run; it never adopts another name.' -ForegroundColor Yellow
        return $EXIT_ILLEGAL
    }
    if (-not $Apply) {
        Write-Step "retire $recorded (preview - interrupted run $($state.run_id))"
        Write-Field 'RUN_PHASE' $PHASE_RETIRING
        Write-Field 'RUN_REMOTE_TIP' $remoteTip
        Write-PlannedCommands @(
            "git -C $script:Root fetch --prune $Remote",
            "git -C $script:Root ls-remote <push url> refs/heads/$recorded",
            "(gone -> finish the local half; still at $remoteTip -> close the run, nothing happened)"
        )
        return (Complete-Preview @())
    }

    Write-Step "resolve interrupted run $($state.run_id) at $PHASE_RETIRING"
    Write-Step "fetch --prune $Remote"
    Invoke-Git @('fetch', '--prune', $Remote) -AllowFail | Out-Null
    $published = Get-PublishedBranchSha $recorded
    Write-Field 'LEASE_EXPECTED' $remoteTip
    Write-Field 'LEASE_ACTUAL' $published

    if ($published -ceq 'UNKNOWN') {
        Write-Bad "$Remote could not be read, so whether the delete landed is UNPROVEN"
        Write-Host '        Nothing local is deleted and the run is held open.' -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    if ($published -ceq 'ABSENT') {
        Write-Ok "$Remote no longer holds refs/heads/$recorded - the remote half is published"
        if (-not (Test-StateHashBinding $state 'retire' @('target_tip'))) {
            return $EXIT_BLOCKED
        }
        $state.phase = $PHASE_RETIRE_PENDING_LOCAL
        $state.state_hashes = New-StateHashes $recorded ([string]$payload.return_branch)
        Write-ControlState $state
        Write-Ok "phase: $PHASE_RETIRE_PENDING_LOCAL"
        return (Invoke-RetireLocalDelete $state $recorded)
    }
    if ($published -cne $remoteTip) {
        Write-Bad "$Remote/$recorded is at $published, not the $remoteTip this run proved"
        Write-Host '        The delete did not land and the tip has moved since; nothing this run' -ForegroundColor Yellow
        Write-Host '        proved still holds. The run is closed without any mutation.' -ForegroundColor Yellow
        Close-ControlState $state $PHASE_ABORTED | Out-Null
        return $EXIT_BLOCKED
    }
    Write-Ok "$Remote/$recorded still holds $remoteTip - nothing was deleted"
    Close-ControlState $state $PHASE_ABORTED | Out-Null
    Write-Host ''
    Write-Host 'The interrupted run published nothing. Start a fresh retirement, which' -ForegroundColor Gray
    Write-Host 'proves both containments again from a fresh fetch:' -ForegroundColor Gray
    Write-Host "  .\tools\dev-lanes.ps1 retire -Branch $recorded -RepoRoot $script:Root -Apply" -ForegroundColor White
    return $EXIT_OK
}

function Cmd-Retire {
    param([string]$branch)
    Assert-NoLegacyLock
    $state = Read-ControlState
    if ($null -ne $state -and [string]$state.operation_kind -ceq $KIND_RETIRE) {
        if ([string]$state.phase -ceq $PHASE_RETIRE_PENDING_LOCAL) {
            return (Invoke-RetireContinuation $state $branch)
        }
        if ([string]$state.phase -ceq $PHASE_RETIRING) {
            return (Invoke-RetireInterrupted $state $branch)
        }
    }
    <# retire never defaults to the checked-out branch. Every other command acts
       on the lane it is standing in; this one DELETES what it is given, so the
       branch has to be named out loud - and a default that could only ever name
       a branch this command refuses (a checked-out one) is a default that exists
       to be wrong. #>
    if (-not $script:BranchWasGiven) {
        Write-Bad 'retire requires -Branch <branch>; it never defaults to the checked-out branch'
        Write-Host '        The branch this command deletes is named explicitly, never inferred.' -ForegroundColor Yellow
        return $EXIT_ILLEGAL
    }
    Assert-Phase $state @($PHASE_IDLE) | Out-Null

    if (-not $Apply) {
        Write-Step "retire $branch (preview - nothing is mutated)"
        $verdict = Test-RetirePreconditions -Branch $branch
        Write-PlannedCommands (Get-RetirePlan $branch $verdict.RemoteTip)
        Write-Host ''
        Write-Host '  -Apply is the operator confirming intent. It proves all of this again' -ForegroundColor Gray
        Write-Host '  from a fresh fetch and leases the delete on the tip it proved (D13).' -ForegroundColor Gray
        return (Complete-Preview $verdict.Problems)
    }

    Write-Step "retire $branch (-Apply)"
    Write-Step "fetch --prune $Remote"
    $fetched = Invoke-Git @('fetch', '--prune', $Remote) -AllowFail
    if ($script:LastGitExit -ne 0) {
        Write-Bad "fetch --prune $Remote failed - nothing was deleted"
        Write-GitDetail $fetched
        return $EXIT_BLOCKED
    }
    <# D13's second proof. The preview's verdict is never carried in: this call
       re-measures both containments against the refs the fetch just moved, and
       the lease below is built from the tip THIS measurement saw. #>
    $verdict = Test-RetirePreconditions -Branch $branch -Fresh
    if ($verdict.Problems.Count -gt 0) {
        Write-Host ''
        Write-Host "RETIRE BLOCKED ($($verdict.Problems.Count)):" -ForegroundColor Red
        foreach ($problem in $verdict.Problems) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host 'Nothing was deleted, locally or remotely.' -ForegroundColor Gray
        return $EXIT_BLOCKED
    }

    $returnBranch = Get-CheckedOutBranch
    $lease = New-RetireLease $branch $verdict.RemoteTip

    Write-Step 'acquire control state'
    $state = New-ControlState -Kind $KIND_RETIRE -Phase $PHASE_RETIRING `
        -Lane $script:Root -Branch $branch -ReturnBranch $returnBranch `
        -Hashes (New-StateHashes $branch $returnBranch) `
        -Extra ([ordered]@{
            local_tip  = [string]$verdict.LocalTip
            remote_tip = [string]$verdict.RemoteTip
            lease      = $lease
        })
    $state.run_id = $script:InvocationRunId
    if (-not (New-ControlStateAcquisition $state)) {
        Write-Bad "another run acquired the control state first: $script:StatePath"
        return $EXIT_BLOCKED
    }
    Set-BoundRunId $state
    Write-Ok "run $($state.run_id) acquired"
    Write-Field 'RETIRE_LOCAL_TIP' ([string]$verdict.LocalTip)
    Write-Field 'RETIRE_REMOTE_TIP' ([string]$verdict.RemoteTip)
    Write-Field 'RETIRE_LEASE' $lease

    return (Invoke-RetireRemoteDelete $state $branch)
}

# ============================================================================
# recovery (D6)
# ============================================================================

function Get-RecoveryRoute($state) {
    <#
        What this run's OWN continuation is, per operation kind and phase (D6).

        `recover` re-owns and routes; it never performs the routed operation. That
        is not timidity, it is the D17 matrix: `recover` may touch the control
        state and (for abort) restore a worktree, and nothing else - so a resume
        that pushed would be `recover` publishing under another command's name,
        and the "full normal guard pass" D6 requires after every recovery would be
        the one this process had just skipped. The route is therefore the exact
        command line, and the operator runs it with every guard it owns.

        Fields are the state-hash fields THAT continuation binds. Copying them
        here rather than demanding all five is deliberate: `assign`'s continuation
        does not bind origin/master (the branch is already cut from its recorded
        base), and a resume that refused where the continuation itself would
        proceed would make recovery useless in exactly the common case - a run
        that sat still while master moved.
    #>
    $payload = Get-StatePayload $state
    $kind = [string]$state.operation_kind
    $phase = [string]$state.phase
    $branch = [string]$payload.branch
    $route = [pscustomobject]@{
        ResumeAvailable = $false
        ResumeReason    = ''
        ResumeCommand   = ''
        Fields          = @()
        AbortAvailable  = ($ABORTABLE_PHASES -ccontains $phase)
        AbortReason     = ''
    }
    if (-not $route.AbortAvailable) {
        if ($PENDING_PHASES -ccontains $phase) {
            $route.AbortReason = "'$phase' published a mutation; D18 allows continuation or escalation only"
        } else {
            $route.AbortReason = "abort is not defined from '$phase'"
        }
    }

    $tool = '.\tools\dev-lanes.ps1'
    $root = " -RepoRoot $script:Root"
    if ($kind -ceq $KIND_INTEGRATE) {
        if ($phase -ceq $PHASE_INTEGRATING) {
            $route.ResumeAvailable = $true
            $route.Fields = @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state')
            <# The continuation is the one the run's OWN entry point defines. An
               orchestrated run resumes through `integrate continue`, which re-runs
               whatever batches are still missing and assembles from the run's own
               payload convention; a hand-driven run has no such convention, so
               offering it that command would promise receipts nobody wrote. #>
            if ((Get-PayloadField $payload 'entry') -ceq $ENTRY_INTEGRATE) {
                $route.ResumeCommand = "$tool integrate continue$root"
            } else {
                $route.ResumeCommand = "$tool verify$root -EvidenceBundlePath <the exact T3 bundle>"
            }
        } elseif ($phase -ceq $PHASE_VERIFIED) {
            $route.ResumeAvailable = $true
            $route.Fields = @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state')
            $route.ResumeCommand = "$tool release$root"
        } else {
            $route.ResumeReason = "no continuation is defined from '$phase'"
        }
    } elseif ($kind -ceq $KIND_ASSIGN) {
        if ($phase -ceq $PHASE_ASSIGN_PENDING_PUSH) {
            $route.ResumeAvailable = $true
            $route.Fields = @('head', 'target_tip', 'return_tip', 'index_state')
            $route.ResumeCommand = "$tool assign -NewBranch $([string]$payload.new_branch)$root -Apply"
        } else {
            $route.ResumeReason = ("'$phase' is a transient phase of a run that died before it " +
                                   'published or recorded anything continuable')
        }
    } elseif ($kind -ceq $KIND_SYNC) {
        if ($phase -ceq $PHASE_SYNC_CONFLICT) {
            $route.ResumeAvailable = $true
            $route.Fields = @('head', 'target_tip', 'return_tip', 'origin_master')
            $route.ResumeCommand = "$tool sync prepare$root -Apply"
        } elseif ($phase -ceq $PHASE_SYNC_PREPARED) {
            $route.ResumeAvailable = $true
            $route.Fields = @('head', 'target_tip', 'return_tip', 'origin_master', 'index_state')
            $route.ResumeCommand = "$tool sync finalize$root -Apply"
        } elseif ($phase -ceq $PHASE_SYNC_PENDING_PUSH) {
            <# The committed sync's continuation re-proves the tip, the merge state
               and the worktree itself rather than the recorded hash set; target_tip
               is the one recorded SHA it depends on. #>
            $route.ResumeAvailable = $true
            $route.Fields = @('target_tip')
            $route.ResumeCommand = "$tool sync finalize$root -Apply"
        } else {
            $route.ResumeReason = ("'$phase' is a transient phase of a run that died before it " +
                                   'staged anything continuable')
        }
    } elseif ($kind -ceq $KIND_RETIRE) {
        if ($phase -ceq $PHASE_RETIRE_PENDING_LOCAL -or $phase -ceq $PHASE_RETIRING) {
            $route.ResumeAvailable = $true
            $route.Fields = @('target_tip')
            $route.ResumeCommand = "$tool retire -Branch $branch$root -Apply"
        } else {
            $route.ResumeReason = "no continuation is defined from '$phase'"
        }
    } else {
        $route.ResumeReason = "operation_kind '$kind' has no continuation in this build"
    }
    if (-not $route.ResumeAvailable -and -not $route.ResumeReason) {
        $route.ResumeReason = "no continuation is defined from '$phase'"
    }
    return $route
}

function Show-RecoveryOptions($route) {
    <# D6 names exactly three recoveries and this block shows which of them this
       phase actually has, with the reason attached to the ones it does not. An
       option list that offered `abort` from a published state would be offering
       a rollback that cannot happen. #>
    Write-Host ''
    Write-Host '  -- recoveries available from this phase --' -ForegroundColor DarkGray
    if ($route.ResumeAvailable) {
        Write-Host "    resume: $($route.ResumeCommand)" -ForegroundColor White
        Write-Host "            (requires state-hash match on: $($route.Fields -join ', '))" -ForegroundColor Gray
    } else {
        Write-Host "    resume: NOT AVAILABLE - $($route.ResumeReason)" -ForegroundColor Yellow
    }
    if ($route.AbortAvailable) {
        Write-Host "    abort:  $('.\tools\dev-lanes.ps1') recover abort -RepoRoot $script:Root -Apply" -ForegroundColor White
        Write-Host '            (D16: merge --abort, restore the recorded return branch, prove it)' -ForegroundColor Gray
    } else {
        Write-Host "    abort:  NOT AVAILABLE - $($route.AbortReason)" -ForegroundColor Yellow
    }
}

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

function Test-RecoveryEligibility($state) {
    <#
        May this run's control state change hands at all? Both halves of D6 -
        the owner triple AND live Git - and neither of them is a timeout. Shared
        by all three recoveries, because "the owner is gone" is the same question
        whichever one the operator picked.
    #>
    $problems = @()
    $verdict = Test-RecordedOwner $state.owner
    Write-Field 'OWNER_PID' ([string]$state.owner.pid)
    Write-Field 'OWNER_HOST' ([string]$state.owner.host)
    Write-Field 'OWNER_STARTED' ([string]$state.owner.process_start_time)
    Write-Field 'OWNER_VERDICT' $verdict.Reason
    $indexState = Show-GitResidue

    if (-not $verdict.Decided) {
        Write-Bad 'the recorded owner cannot be PROVEN gone - the lock does not change hands'
        Write-Host '        Elapsed time is never evidence here (D6).' -ForegroundColor Yellow
        $problems += 'the recorded owner cannot be proven gone'
    } elseif ($verdict.Alive) {
        <# The live-PID case, and the reason the triple exists in both directions:
           a recorded pid that is running AND started when the record says it did
           is the owner itself, not a collision, so recovery is refused rather than
           taking a lock out from under a working process. #>
        Write-Bad 'the recorded owner is still running - the lock does not change hands'
        Write-Host '        Let that run finish, or stop it, before recovering.' -ForegroundColor Yellow
        $problems += 'the recorded owner is still running'
    }

    $recordedIndex = ''
    if ($null -ne $state.state_hashes.PSObject.Properties['index_state']) {
        $recordedIndex = [string]$state.state_hashes.index_state
    }
    if ($indexState -cne $recordedIndex) {
        Write-Bad "live merge/index state '$indexState' is not the '$recordedIndex' this run recorded"
        Write-Host '        The owner is gone but the repository is not where the run left it;' -ForegroundColor Yellow
        Write-Host '        that is out-of-band Git and is never adopted (D5). Resolve by hand.' -ForegroundColor Yellow
        $problems += "live merge/index state '$indexState' is not the recorded '$recordedIndex'"
    }
    return $problems
}

function Get-RecoverPlan([string]$action, $route) {
    $mine = Get-OwnerIdentity
    if ($action -ceq 'abort') {
        return @(
            "(re-own the control state as pid $($mine.pid) on $($mine.host))",
            "git -C $script:Root merge --abort   (tolerated when no merge is open)",
            "git -C $script:Root switch <the recorded return branch>",
            '(prove tip == the recorded pre-run SHA and the worktree clean, then archive)'
        )
    }
    if ($action -ceq 'resume') {
        return @(
            "(re-own the control state as pid $($mine.pid) on $($mine.host))",
            '(prove the state-hash binding this run''s continuation requires)',
            "(print the continuation; it is run separately and proves everything itself)"
        )
    }
    return @("(re-own the control state as pid $($mine.pid) on $($mine.host))")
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

    if (-not $Apply) {
        <# D4. The re-derivation above is read-only and is shown in full, because a
           migration the operator cannot inspect before it happens is the silent
           adoption D5 forbids - the preview IS where those hashes get read. #>
        Write-PlannedCommands @(
            "(write a schema $CONTROL_SCHEMA_VERSION control state at phase $phase from the fields above)",
            "(archive $LEGACY_LOCK_NAME beside it; it is never deleted)"
        )
        return (Complete-Preview @())
    }

    $state = New-ControlState -Kind $KIND_INTEGRATE -Phase $phase -Lane $script:Root `
        -Branch $branch -ReturnBranch $returnBranch -Hashes $hashes `
        -Extra (New-IntegratePayload)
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

function Cmd-Recover {
    <#
        D6: recovery, not override. One inspection - the owner triple plus live
        Git, never a timeout - and then exactly the three recoveries D6 names:

          lock    re-own the control state and stop there.
          resume  re-own only after the run's own state-hash binding still holds,
                  then print that run's continuation for the operator to run.
          abort   re-own, then the D16 contract, and only where the run has
                  published nothing (D18).

        `resume` prints instead of executes on purpose: the D17 matrix lets
        `recover` touch the control state and restore a worktree, nothing else, so
        a resume that pushed would be this command publishing under another
        command's name - and the full normal guard pass D6 requires after every
        recovery would be exactly the one it had skipped.
    #>
    param([string]$action)
    if (Test-Path -LiteralPath (Get-LegacyLockPath)) {
        if ($action -cne 'lock') {
            Write-Bad "a legacy integration lock is present; only 'recover lock' can migrate it"
            Write-Host "        $(Get-LegacyLockPath)" -ForegroundColor Yellow
            return $EXIT_ILLEGAL
        }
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
    $problems = @(Test-RecoveryEligibility $state)
    $route = Get-RecoveryRoute $state
    Show-RecoveryOptions $route

    if ($action -ceq 'resume') {
        if (-not $route.ResumeAvailable) {
            Write-Bad "resume is not available from '$($state.phase)' - $($route.ResumeReason)"
            $problems += "resume is not available from '$($state.phase)'"
        } else {
            <# The gate resume adds on top of the shared eligibility (D6): the
               repository must still be where the run left it, or the continuation
               would re-enter on proofs taken against SHAs that have since moved. #>
            Write-Step 'prove the resume binding'
            if (-not (Test-StateHashBinding $state 'recover resume' $route.Fields)) {
                $problems += 'state-hash binding broken'
            }
        }
    } elseif ($action -ceq 'abort') {
        if (-not $route.AbortAvailable) {
            Write-Bad "abort is not available from '$($state.phase)' - $($route.AbortReason)"
            $problems += "abort is not available from '$($state.phase)'"
        }
    }

    if (-not $Apply) {
        Write-PlannedCommands (Get-RecoverPlan $action $route)
        return (Complete-Preview $problems)
    }
    if ($problems.Count -gt 0) {
        Write-Host ''
        Write-Host "RECOVER $($action.ToUpperInvariant()) BLOCKED ($($problems.Count)):" -ForegroundColor Red
        foreach ($problem in $problems) { Write-Host "  - $problem" -ForegroundColor Red }
        Write-Host 'The control state is untouched and still holds the lane.' -ForegroundColor Gray
        return $EXIT_BLOCKED
    }

    $state.owner = Get-OwnerIdentity
    Write-ControlState $state
    Write-Ok "owner proven gone; run $($state.run_id) re-owned by pid $($state.owner.pid)"

    if ($action -ceq 'abort') {
        Write-Step 'abort run'
        if (-not (Invoke-AbortContract $state)) { return $EXIT_BLOCKED }
        Write-Host "phase: $PHASE_ABORTED (run closed and archived)" -ForegroundColor Yellow
        return $EXIT_OK
    }
    if ($action -ceq 'resume') {
        Write-Ok "resume authorized for $($state.operation_kind) at phase $($state.phase)"
        Write-Field 'RESUME_ROUTE' $route.ResumeCommand
        Write-Host ''
        Write-Host 'Recovery is not a decision. This run continues through its own command,' -ForegroundColor Gray
        Write-Host 'which proves every precondition again (D6):' -ForegroundColor Gray
        Write-Host "  $($route.ResumeCommand)" -ForegroundColor White
        return $EXIT_OK
    }
    Write-Host ''
    Write-Host 'Recovery is not a decision. Choose one, and it runs the full guard pass:' -ForegroundColor Gray
    if ($route.ResumeAvailable) {
        Write-Host "  .\tools\dev-lanes.ps1 recover resume -RepoRoot $script:Root -Apply" -ForegroundColor White
    }
    if ($route.AbortAvailable) {
        Write-Host "  .\tools\dev-lanes.ps1 recover abort -RepoRoot $script:Root -Apply" -ForegroundColor White
    }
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
$script:BundlePath = ''
$script:LastGitExit = 0
<# The state `integrate start` hands to the orchestration without re-reading it
   from disk, and the resolved path of THIS script - which is what the D9 handoff
   prints, because the elevated shell has to be told which controller to run and
   the one that is running is the only honest answer. #>
$script:RunState = $null
$script:ToolPath = $PSCommandPath
<# What the operator typed, for the messages that quote it back. A two-token
   command refused as '$Command' alone would name a command that does not exist:
   there is no bare `integrate`, only `integrate start|continue|elevated`. #>
$script:CommandLabel = $Command
if ($Action) { $script:CommandLabel = "$Command $Action" }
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
if (-not $script:ToolPath) {
    $script:ToolPath = Join-Path (Join-Path $script:Root 'tools') 'dev-lanes.ps1'
}

try {
    $script:StatePath = Get-ControlStatePath
} catch {
    Write-Bad "not a git repository: $script:Root"
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}

<# Recorded BEFORE the default is filled in, because one command has to be able
   to tell "the operator named this branch" from "this is the branch we happen to
   be standing in", and after the line below the two are indistinguishable. #>
$script:BranchWasGiven = -not [string]::IsNullOrWhiteSpace($Branch)
if (-not $Branch) {
    $Branch = Invoke-Git @('rev-parse', '--abbrev-ref', 'HEAD')
}

if (($Command -notin @('prepare', 'verify', 'integrate')) -and
    ($EvidencePlanPath -or $EvidenceBundlePath -or $OutputRoot -or $ExecutionOwner)) {
    Write-Bad "T3 evidence parameters are not valid for '$Command'"
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
<# `integrate start` opens the run, so it is the one action that still takes the
   plan destination and the owner. Its continuations take neither: the run
   recorded both, and a continuation that accepted them again would re-open the
   transcription vector this command exists to close (D9). #>
if ($Command -ceq 'integrate' -and $Action -cne 'start' -and
    ($EvidencePlanPath -or $EvidenceBundlePath -or $OutputRoot -or $ExecutionOwner)) {
    Write-Bad "T3 evidence parameters are not valid for 'integrate $Action'"
    Write-Host '        The run already records its plan, its payload root and its owner.' -ForegroundColor Yellow
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
if ($Command -ceq 'integrate' -and $EvidenceBundlePath) {
    Write-Bad '-EvidenceBundlePath is valid only for verify'
    Write-Host '        An orchestrated run assembles its bundle where its receipts live.' -ForegroundColor Yellow
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
if ($RunId -and $Command -cne 'integrate') {
    Write-Bad "-RunId is valid only for 'integrate elevated' and 'integrate continue'"
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
if ($RunId -and $Command -ceq 'integrate' -and $Action -ceq 'start') {
    Write-Bad "-RunId is not valid for 'integrate start': that command mints the run"
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
<# The second positional token is validated against the command as well as
   against its own set: 'sync lock' and 'recover finalize' parse but mean
   nothing, and a controller that accepted them would be choosing a default. #>
if ($Command -ceq 'recover') {
    if (@('lock', 'resume', 'abort') -cnotcontains $Action) {
        Write-Bad "recover requires an action: lock | resume | abort"
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
} elseif ($Command -ceq 'sync') {
    if (@('prepare', 'finalize') -cnotcontains $Action) {
        Write-Bad "sync requires an action: prepare | finalize"
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
} elseif ($Command -ceq 'integrate') {
    if (@('start', 'continue', 'elevated') -cnotcontains $Action) {
        Write-Bad "integrate requires an action: start | continue | elevated"
        Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
    }
} elseif ($Action) {
    Write-Bad "'$Command' takes no second action token (got '$Action')"
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
if ($NewBranch -and $Command -cne 'assign') {
    Write-Bad "-NewBranch is valid only for 'assign'"
    Exit-Controller -Code $EXIT_ILLEGAL -Result 'BLOCKED'
}
<# D4 scopes preview/apply to the lifecycle and recovery commands. The
   integration commands keep the phase model as their safety mechanism - a merge
   preview is the merge - so they take no -Apply and never gain one. #>
if ($Apply -and @('assign', 'sync', 'retire', 'recover') -cnotcontains $Command) {
    Write-Bad "-Apply is valid only for: assign, sync, retire, recover"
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
        'integrate' {
            if ($Action -ceq 'start') { $code = Cmd-IntegrateStart -branch $Branch }
            elseif ($Action -ceq 'elevated') { $code = Cmd-IntegrateElevated }
            else { $code = Cmd-IntegrateContinue }
        }
        'abort'     { $code = Cmd-Abort }
        'release'   { $code = Cmd-Release }
        'recover'   { $code = Cmd-Recover -action $Action }
        'retire'    { $code = Cmd-Retire -branch $Branch }
        'assign'    { $code = Cmd-Assign -newBranch $NewBranch }
        'sync'      {
            if ($Action -ceq 'prepare') { $code = Cmd-SyncPrepare -branch $Branch }
            else { $code = Cmd-SyncFinalize }
        }
    }
} catch {
    Write-Bad "unexpected controller failure: $($_.Exception.Message)"
    Write-Host "        $($_.ScriptStackTrace)" -ForegroundColor Gray
    Exit-Controller -Code $EXIT_ERROR -Result 'ERROR'
}

$result = 'BLOCKED'
if ($code -eq $EXIT_OK) { $result = 'PASS' }
Exit-Controller -Code $code -Result $result -ReceiptPath $script:ReceiptPath
