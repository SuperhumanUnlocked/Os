<#
.SYNOPSIS
    Fail-closed integration guard for parallel development lanes.

.DESCRIPTION
    Serialises integration through a lock shared by every worktree of one
    repository. The tool checks state and prepares a merge candidate; it never
    commits, pushes, resets, cleans, stashes, forces, or resolves conflicts.
    Commit and push lines are PRINTED for the operator to run.

    States: IDLE -> INTEGRATING -> VERIFIED -> RELEASED
            INTEGRATING/VERIFIED -> ABORTED -> IDLE
    A command invoked in an illegal phase is a hard error and leaves the lock
    untouched.

    Prepare always creates and locks a fresh candidate-bound T3 EvidencePlan.
    Authorized batches are executed and assembled between prepare and verify.
    Verify independently validates the exact complete IntegrationBundle before
    the candidate can enter VERIFIED.

.PARAMETER Command
    status | preflight | prepare | verify | abort | release

.PARAMETER RepoRoot
    Worktree to act on. Default: current directory.

.PARAMETER Branch
    Lane branch. Default: the branch currently checked out in -RepoRoot.

.PARAMETER CanonicalPython
    Interpreter used for dep_surface / provenance. Default:
    <RepoRoot>\.venv\Scripts\python.exe, falling back to D:\Gepetto_Os's.

.PARAMETER EvidencePlanPath
    Required destination for prepare and exact locked plan for verify.

.PARAMETER EvidenceBundlePath
    Transient exact T3 bundle required by verify.

.PARAMETER ExecutionOwner
    Explicit execution-owner identity used by the live E3 catalog context.

.NOTES
    PowerShell 5.1 compatible: no ternary, no ?? operator, no && chaining.
#>

param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('status', 'preflight', 'prepare', 'verify', 'abort', 'release')]
    [string]$Command,

    [string]$RepoRoot = '.',
    [string]$Branch,
    [string]$CanonicalPython,
    [string]$MasterRef = 'master',
    [string]$Remote = 'origin',
    [string]$EvidencePlanPath,
    [string]$EvidenceBundlePath,
    [string]$ExecutionOwner
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$SCHEMA_VERSION = 1
$LOCK_NAME = 'gepetto-integration.lock'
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

function Invoke-Git {
    <# Read or write git in $script:Root. Returns stdout; throws on failure
       unless -AllowFail. Never called with a forbidden verb. #>
    param([string[]]$GitArgs, [switch]$AllowFail)
    # git reports progress on stderr ("Switched to branch ..."); with
    # ErrorActionPreference=Stop PowerShell would promote that to a terminating
    # error. Only the exit code decides success here.
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & git -C $script:Root @GitArgs 2>&1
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

function Get-LockPath {
    $common = Invoke-Git @('rev-parse', '--git-common-dir')
    if (-not [System.IO.Path]::IsPathRooted($common)) {
        $common = Join-Path $script:Root $common
    }
    return (Join-Path ((Resolve-Path -LiteralPath $common).Path) $LOCK_NAME)
}

function Read-Lock {
    if (-not (Test-Path -LiteralPath $script:LockPath)) { return $null }
    try {
        return (Get-Content -LiteralPath $script:LockPath -Raw | ConvertFrom-Json)
    } catch {
        throw "Integration lock is unreadable/corrupt: $script:LockPath"
    }
}

function Write-Lock($lock) {
    $lock | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $script:LockPath -Encoding ASCII
}

function Clear-Lock {
    if (Test-Path -LiteralPath $script:LockPath) {
        Remove-Item -LiteralPath $script:LockPath -Force
    }
}

function New-Lock($lane, $branch, $returnBranch, $masterSha, $phase) {
    return [pscustomobject]@{
        schema_version    = $SCHEMA_VERSION
        lane              = $lane
        branch            = $branch
        return_branch     = $returnBranch
        tested_master_sha = $masterSha
        phase             = $phase
        timestamp_utc     = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
        candidate         = $null
        t3_plan_digest    = $null
        t3_catalog_digest = $null
        t3_policy         = $null
    }
}

function Assert-Phase($lock, [string[]]$Allowed) {
    $current = $PHASE_IDLE
    if ($null -ne $lock) { $current = $lock.phase }
    if ($Allowed -notcontains $current) {
        Write-Bad "illegal phase: '$Command' requires $($Allowed -join '/'), current phase is '$current'"
        Write-Host "        Lock untouched: $script:LockPath" -ForegroundColor Gray
        exit $EXIT_ILLEGAL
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

function Get-ValidatedReturnBranch($lock) {
    if ($null -eq $lock.PSObject.Properties['return_branch']) { return '' }
    $candidate = ([string]$lock.return_branch).Trim()
    if (-not (Test-LocalBranch $candidate)) { return '' }
    return $candidate
}

function Restore-ReturnBranch([string]$returnBranch, [switch]$LockExists) {
    Invoke-Git @('switch', $returnBranch) -AllowFail | Out-Null
    $restored = (
        $script:LastGitExit -eq 0 -and
        (Get-CheckedOutBranch) -ceq $returnBranch
    )
    if ($restored) {
        Write-Ok "back on $returnBranch"
        return $true
    }
    Write-Bad "could not restore return branch '$returnBranch'"
    if ($LockExists) {
        Write-Host "        Integration lock retained for recovery: $script:LockPath" -ForegroundColor Yellow
    } else {
        Write-Host '        Recovery is incomplete; no durable integration lock was created.' -ForegroundColor Yellow
    }
    Write-Host "        Manual recovery required: git -C $script:Root switch $returnBranch" -ForegroundColor Yellow
    return $false
}

function Invoke-T3Plan($lock) {
    $py = Resolve-CanonicalPython
    if (-not (Test-Path -LiteralPath $py -PathType Leaf)) {
        Write-Bad "canonical python not found ($py) - T3 plan NOT created"
        return $false
    }
    $entry = 'from Gepetto.E3.quality.integration import _cli; raise SystemExit(_cli())'
    $t3Args = @(
        '-c', $entry, 'plan',
        '--repo-root', $script:Root,
        '--candidate', $lock.candidate,
        '--execution-owner', $ExecutionOwner,
        '--policy', $PRODUCTION_T3_POLICY,
        '--master-ref', $MasterRef,
        '--output', $EvidencePlanPath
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
        $plan = Get-Content -LiteralPath $EvidencePlanPath -Raw | ConvertFrom-Json
        $lock.t3_plan_digest = $plan.plan_digest
        $lock.t3_catalog_digest = $plan.catalog_digest
        $lock.t3_policy = $PRODUCTION_T3_POLICY
        Write-Lock $lock
    } catch {
        Write-Bad "created T3 plan is unreadable: $($_.Exception.Message)"
        return $false
    }
    Write-Ok "fresh T3 plan $($lock.t3_plan_digest.Substring(0,19))"
    return $true
}

function Invoke-T3Validation($lock, [string]$candidate) {
    if (-not (Test-Path -LiteralPath $EvidencePlanPath -PathType Leaf)) {
        Write-Bad "T3 EvidencePlan not found: $EvidencePlanPath"
        return $false
    }
    if (-not (Test-Path -LiteralPath $EvidenceBundlePath -PathType Leaf)) {
        Write-Bad "T3 evidence bundle not found: $EvidenceBundlePath"
        return $false
    }
    try {
        $plan = Get-Content -LiteralPath $EvidencePlanPath -Raw | ConvertFrom-Json
    } catch {
        Write-Bad "T3 EvidencePlan is unreadable: $($_.Exception.Message)"
        return $false
    }
    if ($plan.plan_digest -ne $lock.t3_plan_digest) {
        Write-Bad 'T3 EvidencePlan does not match the plan recorded at prepare'
        return $false
    }
    if ($plan.catalog_digest -ne $lock.t3_catalog_digest) {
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
        '-c', $entry, 'validate',
        '--repo-root', $script:Root,
        '--candidate', $candidate,
        '--execution-owner', $ExecutionOwner,
        '--policy', $lock.t3_policy,
        '--plan', $EvidencePlanPath,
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
    param([string]$branch, [string]$base)
    $py = Resolve-CanonicalPython
    if (-not (Test-Path -LiteralPath $py)) {
        Write-Warn "canonical python not found ($py) - dependency surface NOT checked"
        return 'UNKNOWN'
    }
    <# Diff the branch under integration, never the worktree HEAD - the primary
       worktree usually holds a different branch while integrating a foreign lane.
       The base is supplied by the caller and is never local master: a stale local
       master attributes master's own dependency commits to the lane (concept 2.3). #>
    $out = & $py -m Gepetto.E3.devtools.dep_surface --repo-root $script:Root --ref-range "$base..$branch" 2>&1
    $code = $LASTEXITCODE
    foreach ($l in $out) { Write-Host "      $l" -ForegroundColor Gray }
    if ($code -eq 0) { return 'CLEAN' }
    if ($code -eq 1) { return 'UNDECLARED' }
    return 'UNKNOWN'
}

function Get-DepSurfaceProblem {
    <# One decision shared by the advisory preflight run and the binding
       post-fetch run. Maintenance-token semantics are unchanged. Returns '' when
       the surface is acceptable, otherwise the problem text. #>
    param([string]$branch, [string]$base)
    $range = $base + '..' + $branch
    $verdict = Invoke-DepSurface -branch $branch -base $base
    if ($verdict -eq 'CLEAN') {
        Write-Ok "dependency surface CLEAN ($range)"
        return ''
    }
    if ($verdict -eq 'UNDECLARED') {
        if (Test-MaintenanceBranch -branch $branch) {
            Write-Ok "dependency surface UNDECLARED but branch is a Maintenance lane ($range)"
            return ''
        }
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

    $existing = Read-Lock
    if ($null -ne $existing) {
        $problems += "integration lock held by lane '$($existing.lane)' (phase $($existing.phase))"
        Write-Bad "integration lock held by lane '$($existing.lane)' (phase $($existing.phase))"
    } else {
        Write-Ok 'no integration lock'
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

function Cmd-Status {
    $lock = Read-Lock
    Write-Host "lock file : $script:LockPath"
    if ($null -eq $lock) {
        Write-Host "phase     : $PHASE_IDLE (no lock)"
        return $EXIT_OK
    }
    Write-Host "phase     : $($lock.phase)"
    Write-Host "lane      : $($lock.lane)"
    Write-Host "branch    : $($lock.branch)"
    if ($null -ne $lock.PSObject.Properties['return_branch']) {
        Write-Host "return    : $($lock.return_branch)"
    }
    Write-Host "master sha: $($lock.tested_master_sha)"
    Write-Host "since     : $($lock.timestamp_utc)"
    if ($lock.candidate) { Write-Host "candidate : $($lock.candidate)" }
    return $EXIT_OK
}

function Cmd-Prepare {
    param([string]$branch)
    $lock = Read-Lock
    Assert-Phase $lock @($PHASE_IDLE) | Out-Null

    if (-not $EvidencePlanPath -or -not $ExecutionOwner) {
        Write-Bad 'prepare requires -EvidencePlanPath and -ExecutionOwner'
        return $EXIT_ILLEGAL
    }
    if ($EvidenceBundlePath) {
        Write-Bad '-EvidenceBundlePath is valid only for verify'
        return $EXIT_ILLEGAL
    }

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
    if (-not (Test-ReturnBranchFreshness $returnBranch)) {
        return $EXIT_BLOCKED
    }

    Write-Step "switch to $MasterRef"
    Invoke-Git @('switch', $MasterRef) | Out-Null

    Write-Step "fast-forward $MasterRef"
    Invoke-Git @('merge', '--ff-only', ($Remote + '/' + $MasterRef)) -AllowFail | Out-Null
    if ($script:LastGitExit -ne 0) {
        Write-Bad "$MasterRef could not be fast-forwarded - diverged from $Remote"
        if (-not (Restore-ReturnBranch $returnBranch)) {
            return $EXIT_BLOCKED
        }
        return $EXIT_BLOCKED
    }
    $masterSha = Invoke-Git @('rev-parse', $MasterRef)
    Write-Ok "$MasterRef at $masterSha"

    Write-Step "merge $branch --no-ff --no-commit"
    Invoke-Git @('merge', '--no-ff', '--no-commit', $branch) -AllowFail | Out-Null
    if ($script:LastGitExit -ne 0) {
        Write-Bad "merge conflict - aborting and restoring return branch '$returnBranch'"
        Invoke-Git @('merge', '--abort') -AllowFail | Out-Null
        if ($script:LastGitExit -ne 0) {
            Write-Bad 'merge abort failed; recovery is incomplete'
            Write-Host "        Manual recovery required in $script:Root" -ForegroundColor Yellow
            return $EXIT_BLOCKED
        }
        if (-not (Restore-ReturnBranch $returnBranch)) {
            return $EXIT_BLOCKED
        }
        Write-Host "phase: $PHASE_ABORTED -> $PHASE_IDLE (no lock created)" -ForegroundColor Yellow
        return $EXIT_CONFLICT
    }

    $candidate = Get-CandidateFingerprint
    if (-not $candidate) {
        Invoke-Git @('merge', '--abort') -AllowFail | Out-Null
        if ($script:LastGitExit -ne 0) {
            Write-Bad 'candidate abort failed after fingerprint failure'
            Write-Host "        Manual recovery required in $script:Root" -ForegroundColor Yellow
            return $EXIT_BLOCKED
        }
        if (-not (Restore-ReturnBranch $returnBranch)) {
            return $EXIT_BLOCKED
        }
        Write-Host "phase: $PHASE_ABORTED -> $PHASE_IDLE (no lock created)" -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    $lock = New-Lock $script:Root $branch $returnBranch $masterSha $PHASE_INTEGRATING
    $lock.candidate = $candidate
    Write-Lock $lock
    Write-Ok "candidate fingerprint $($lock.candidate.Substring(0,12))"
    Write-Step 'create fresh candidate-bound T3 EvidencePlan'
    if (-not (Invoke-T3Plan $lock)) {
        Invoke-Git @('merge', '--abort') -AllowFail | Out-Null
        if ($script:LastGitExit -ne 0) {
            Write-Bad 'candidate abort failed; integration lock retained for recovery'
            Write-Host "        Manual recovery required; lock: $script:LockPath" -ForegroundColor Yellow
            return $EXIT_BLOCKED
        }
        if (-not (Restore-ReturnBranch $returnBranch -LockExists)) {
            return $EXIT_BLOCKED
        }
        Clear-Lock
        Write-Host "phase: $PHASE_ABORTED -> $PHASE_IDLE (lock cleared)" -ForegroundColor Yellow
        return $EXIT_BLOCKED
    }
    Write-Host "phase: $PHASE_INTEGRATING" -ForegroundColor Green
    Write-Host ""
    Write-Host "Next: execute each printed T3 batch with 'python -m Gepetto.E3.quality.integration execute'," -ForegroundColor Gray
    Write-Host "      assemble receipts with the integration 'assemble' command, then verify the bundle." -ForegroundColor Gray
    return $EXIT_OK
}

function Cmd-Verify {
    $lock = Read-Lock
    Assert-Phase $lock @($PHASE_INTEGRATING) | Out-Null
    $problems = @()
    if (-not (Get-ValidatedReturnBranch $lock)) {
        Write-Bad 'integration lock has no valid non-master return branch'
        return $EXIT_ILLEGAL
    }
    if (-not $lock.t3_plan_digest -or -not $lock.t3_catalog_digest) {
        Write-Bad 'integration lock has no candidate-bound T3 EvidencePlan'
        return $EXIT_ILLEGAL
    }
    if ($lock.t3_policy -ne $PRODUCTION_T3_POLICY) {
        Write-Bad 'integration lock does not carry the mandatory production T3 policy'
        return $EXIT_ILLEGAL
    }
    if (-not $EvidencePlanPath -or -not $EvidenceBundlePath -or -not $ExecutionOwner) {
        Write-Bad 'verify requires -EvidencePlanPath, -EvidenceBundlePath, and -ExecutionOwner'
        return $EXIT_ILLEGAL
    }

    Write-Step 'verify staged candidate'

    $current = Get-CandidateFingerprint
    if ($current -ne $lock.candidate) {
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

    Write-Step "fetch $Remote (origin/$MasterRef race check)"
    Invoke-Git @('fetch', $Remote) -AllowFail | Out-Null
    $originSha = Invoke-Git @('rev-parse', ($Remote + '/' + $MasterRef)) -AllowFail
    if ($script:LastGitExit -eq 0 -and $originSha -ne $lock.tested_master_sha) {
        $problems += "$Remote/$MasterRef moved since prepare ($($lock.tested_master_sha) -> $originSha)"
        Write-Bad "$Remote/$MasterRef moved since prepare"
    } else {
        Write-Ok "$Remote/$MasterRef unchanged"
    }

    if ($problems.Count -gt 0) {
        Write-Host ""
        Write-Host "VERIFY FAILED ($($problems.Count)):" -ForegroundColor Red
        foreach ($p in $problems) { Write-Host "  - $p" -ForegroundColor Red }
        Write-Host "Lock stays at $PHASE_INTEGRATING. Fix, or run 'abort'." -ForegroundColor Gray
        return $EXIT_BLOCKED
    }

    Write-Step 'validate candidate-bound T3 evidence bundle'
    if (-not (Invoke-T3Validation $lock $current)) {
        Write-Host "Lock stays at $PHASE_INTEGRATING. Fix evidence, or run 'abort'." -ForegroundColor Gray
        return $EXIT_BLOCKED
    }

    $lock.phase = $PHASE_VERIFIED
    $lock.timestamp_utc = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    Write-Lock $lock
    Write-Host "phase: $PHASE_VERIFIED" -ForegroundColor Green
    Write-Host ""
    Write-Host "Operator commands (this tool never runs them):" -ForegroundColor Gray
    Write-Host "  git -C $script:Root commit --no-edit" -ForegroundColor White
    Write-Host "  git -C $script:Root push $Remote $MasterRef" -ForegroundColor White
    Write-Host "  .\tools\dev-lanes.ps1 release -Branch $($lock.branch)" -ForegroundColor White
    return $EXIT_OK
}

function Cmd-Abort {
    $lock = Read-Lock
    Assert-Phase $lock @($PHASE_INTEGRATING, $PHASE_VERIFIED) | Out-Null
    $returnBranch = Get-ValidatedReturnBranch $lock
    if (-not $returnBranch) {
        Write-Bad 'integration lock has no valid non-master return branch'
        return $EXIT_ILLEGAL
    }

    Write-Step 'abort integration'
    $mergeHead = Join-Path (Split-Path -Parent $script:LockPath) 'MERGE_HEAD'
    if (Test-Path -LiteralPath $mergeHead) {
        Invoke-Git @('merge', '--abort') -AllowFail | Out-Null
        if ($script:LastGitExit -ne 0) {
            Write-Bad 'merge abort failed; integration lock retained for recovery'
            Write-Host "        Manual recovery required; lock: $script:LockPath" -ForegroundColor Yellow
            return $EXIT_BLOCKED
        }
        Write-Ok 'merge aborted'
    } else {
        Write-Ok 'no merge in progress'
    }

    if (-not (Restore-ReturnBranch $returnBranch -LockExists)) {
        return $EXIT_BLOCKED
    }

    Clear-Lock
    Write-Host "phase: $PHASE_ABORTED -> $PHASE_IDLE (lock cleared)" -ForegroundColor Yellow
    return $EXIT_OK
}

function Cmd-Release {
    $lock = Read-Lock
    Assert-Phase $lock @($PHASE_VERIFIED) | Out-Null
    $returnBranch = Get-ValidatedReturnBranch $lock
    if (-not $returnBranch) {
        Write-Bad 'integration lock has no valid non-master return branch'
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
    if ($parents[1] -ne $lock.tested_master_sha) {
        Write-Bad "merge commit's first parent $($parents[1]) != tested master $($lock.tested_master_sha)"
        return $EXIT_BLOCKED
    }
    Write-Ok "merge commit $head on top of tested master"

    $current = Get-CandidateFingerprint
    if ($current -ne $lock.candidate) {
        Write-Bad 'released tree does not match the verified candidate fingerprint'
        return $EXIT_BLOCKED
    }
    Write-Ok 'candidate fingerprint matches'

    Clear-Lock
    Write-Host "phase: $PHASE_RELEASED (lock cleared)" -ForegroundColor Green
    Write-Host ""
    Write-Host "Leave master:" -ForegroundColor Gray
    Write-Host "  git -C $script:Root switch $returnBranch" -ForegroundColor White
    return $EXIT_OK
}

# ============================================================================
# main
# ============================================================================

if (-not (Test-Path -LiteralPath $RepoRoot -PathType Container)) {
    Write-Bad "repo root not found: $RepoRoot"
    exit $EXIT_ILLEGAL
}
$script:Root = (Resolve-Path -LiteralPath $RepoRoot).Path
$script:LastGitExit = 0

try {
    $script:LockPath = Get-LockPath
} catch {
    Write-Bad "not a git repository: $script:Root"
    exit $EXIT_ILLEGAL
}

if (-not $Branch) {
    $Branch = Invoke-Git @('rev-parse', '--abbrev-ref', 'HEAD')
}

if (($Command -notin @('prepare', 'verify')) -and
    ($EvidencePlanPath -or $EvidenceBundlePath -or $ExecutionOwner)) {
    Write-Bad "T3 evidence parameters are not valid for '$Command'"
    exit $EXIT_ILLEGAL
}

switch ($Command) {
    'status'    { exit (Cmd-Status) }
    'preflight' { if (Invoke-Preflight -branch $Branch) { exit $EXIT_OK } else { exit $EXIT_BLOCKED } }
    'prepare'   { exit (Cmd-Prepare -branch $Branch) }
    'verify'    { exit (Cmd-Verify) }
    'abort'     { exit (Cmd-Abort) }
    'release'   { exit (Cmd-Release) }
}
