<#
.SYNOPSIS
    The candidate's release flow: runs from the sealed
    <ProdRoot>\releases\<tag>\tools\release\ by absolute path, started by the
    outgoing release's release-prepare.ps1 with absolute -Candidate/-Outgoing.

.DESCRIPTION
    Legs, outcomes, end block, receipt and reconnect rules: README.md
    ("release: the host entry").

    Invariants:
    * Fail-closed: whatever cannot be proven blocks.
    * Until SWITCH only the OUTGOING release's code, on its own interpreter,
      opens live productive stores. The candidate's code may read the
      verified snapshots as files, work on copies outside the productive
      state root, and read release trees and local input files
      (release-preview before the confirmation, release-rehearse after the
      snapshots); it writes no productive store and triggers no device
      action before SWITCH. Before SWITCH the candidate also proves that the
      receipt file carries the rehearsal's records and approvals unchanged
      (release-receipt-check).
    * After SWITCH and before the start, the new release's release-migrate
      is the one writer of the stores: one authorization for its
      migrations, Governance ADDs and Registry ADDs, run as a direct child
      of this pwsh (the lock holder); the first failure stops it, and then
      nothing is started.
    * After any end between the cut-over and a proven start, the end block
      states the proven store state (receipt.migration.store_state, from
      release-migrate's own lines) and the attended way back for it, complete
      with paths and flags (README, "The way back"); the flow runs none of it.
    * The flow is the only writer of the receipt, and the receipt is part of
      the release authorization: a write that failed stops the flow at the
      next boundary (before the confirmation, before the snapshots, before
      the cut-over, before release-migrate, before the start).
    * Nothing is restarted, retried, restored or switched back.
    * A candidate capable of store generations (BL-195,
      tools\release\store-generations.v1 in its tree) keeps its snapshots
      where the producer wrote them and FREEZEs the outgoing generation
      after them (Enter-OutgoingFreeze): the outgoing release folds its
      stores, the freeze record is written, every file is held read-only
      until the cut-over call, and the receipt binds the record. An end
      before the cut-over thaws only a proven freeze, or on y
      (Resolve-FreezeEnd); a frozen generation gets no restart line. Any
      other candidate runs this flow exactly as before.

    Dot-sourced (`. release-flow.ps1 <args>`) it only defines its functions;
    `Invoke-ReleaseFlow` then runs it. Test seams for what a fixture cannot
    produce on demand: a `Get-CimInstance` function shadowing the cmdlet
    (process tables) and `Get-ProductionAnswer` (identity answers).

.PARAMETER Tag
    The release tag; the candidate's manifest must name it.

.PARAMETER Commit
    The full commit id the tag resolved to in prepare.

.PARAMETER ProdRoot
    The production root, absolute.

.PARAMETER Candidate
    <ProdRoot>\releases\<Tag>, absolute; this file must run from it.

.PARAMETER Outgoing
    The release `current` named when prepare resolved it, absolute; it must
    still be current.

.NOTES
    Exit: 0 PASS · 3 DEGRADED / INCOMPLETE · 1 FAILED / FAILED_AFTER_STOP ·
    2 BLOCKED / CANCELLED (meanings: README; a declined approval is CANCELLED
    after the stop; a blocking or refused final rehearsal, a failed receipt
    check and a failed or refused release-migrate are FAILED_AFTER_STOP).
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

$EXIT_DEGRADED = 3
$START_VERDICTS = @{ 0 = 'READY'; 3 = 'DEGRADED_USABLE' }
# What the start's output carries for a refused store: the persistence
# report line, possibly joined into the campaign detail with ' | '.
$REFUSED_LINE = '(?<db>[A-Za-z0-9_.-]+) \| REFUSED \| (?<what>[^|]*[^|\s])'
$RECOVERY_COMMAND = 'python -m Gepetto\.persistence recover --db [A-Za-z0-9_.-]+'
# The path of each pre-migration snapshot release-migrate takes (persistence cli._pre_migration_snapshot).
$PRE_MIGRATION_LINE = '^(?<db>[A-Za-z0-9_.-]+): pre-migration snapshot -> (?<path>.+)$'
# One role or one ID of release-migrate: APPLIED / FAILED / UNTOUCHED / NO-OP, or ADD <id> <status>.
$MIGRATE_LINE = '^release-migrate \| (?<what>.+)$'
# The shapes persistence cli.cmd_release_migrate prints (its FACT_SHEET, "release-migrate").
$MIGRATE_REFUSED_LINE = '^release-migrate \| REFUSED \| '
$MIGRATE_NOOP_LINE = '^release-migrate \| NO-OP \| '
$MIGRATE_ROLE_LINE = '^release-migrate \| (?<db>[A-Za-z0-9_.-]+) \| (?<what>APPLIED|FAILED|UNTOUCHED|NO-OP) \| (?<rest>.*)$'
$MIGRATE_ADD_LINE = '^release-migrate \| (?<db>[A-Za-z0-9_.-]+) \| ADD \| (?<id>[^|]+?) \| (?<status>ADDED|FAILED|UNTOUCHED)(?: \| .*)?$'
$PIN_NAME = 'gepetto.cmd.sha256'
$PIN_LINE = '\A(?<sha>[0-9a-f]{64})  gepetto\.cmd\n\z'
$WRITER_CHECKS = 3

# The verdict `release-identity` prints, from the same state_root functions,
# without the CLI module's config imports (a candidate reads one file).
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

# Leg 4's question. `unanswered` when it cannot be asked: is_production_root
# folds an unresolvable state root into False, so the root is resolved first
# (memoized) and only a resolved root makes production=False an answer.
$PRODUCTION_SNIPPET = @'
import json, sys
sys.path.insert(0, sys.argv[1])
from Gepetto.persistence import state_root
def unanswered(reason):
    print(json.dumps({"unanswered": reason}))
    raise SystemExit(0)
try:
    ident = state_root.release_identity()
except state_root.ReleaseManifestError as error:
    unanswered(f"the manifest is unreadable: {getattr(error, 'detail', error)}")
if ident is None:
    unanswered("no release.json beside the candidate code")
try:
    state = state_root.resolve_state_root()
except Exception as error:
    unanswered(f"the state root does not resolve ({type(error).__name__}: {error})")
print(json.dumps({"tag": ident.tag, "commit": ident.commit, "rehearsal": ident.rehearsal, "root": str(ident.root),
                  "state_root": str(state), "production": state_root.is_production_root()}))
'@

# `python -m <persistence> <command> ...` under -I: the code root (the outgoing
# release for `snapshot`, the candidate for `release-preview`,
# `release-rehearse`, `release-receipt-check` and `release-migrate`), never
# the cwd, must be first on sys.path.
$CLI_SNIPPET = @'
import runpy, sys
sys.path.insert(0, sys.argv[1])
sys.argv = ["persistence"] + sys.argv[2:]
runpy.run_module("Gepetto.persistence", run_name="__main__", alter_sys=True)
'@

# A snapshot is a rollback-journal file, so a read-only open writes nothing.
$VERIFY_SNIPPET = @'
import hashlib, json, sqlite3, sys
from pathlib import Path
path = Path(sys.argv[2])
con = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
try:
    result = con.execute("PRAGMA integrity_check").fetchone()[0]
finally:
    con.close()
print(json.dumps({"integrity": result, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                  "bytes": path.stat().st_size}))
'@

# FREEZE step 1 (BL-195): every outgoing store folded by the OUTGOING
# release's own checkpoint_wal (persistence _db, in every release since
# v1.0.0), on its own interpreter. False for a WAL store SQLite could not
# fold completely.
$FOLD_SNIPPET = @'
import json, sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from Gepetto.persistence import db_registry
from Gepetto.persistence._db import checkpoint_wal
out = {}
for name in db_registry.DEFAULT_DB_REGISTRY:
    db = Path(db_registry.DEFAULT_DB_REGISTRY[name].db_path)
    out[name] = {"db": str(db), "folded": bool(checkpoint_wal(db))}
print(json.dumps(out))
'@

# BUILD step 4 (BL-195): the new generation's build integrity and validity,
# judged by the CANDIDATE's own store_generation.
$BUILD_INTEGRITY_SNIPPET = @'
import json, sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from Gepetto.persistence import store_generation
directory = Path(sys.argv[2])
print(json.dumps({"integrity": store_generation.build_integrity_problem(directory),
                  "validity": store_generation.validity_problem(directory, release_id=sys.argv[3], commit=sys.argv[4])}))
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

function Read-Answer([string]$Prompt) {
    <# One typed line from the console, or $null at end of input. #>
    [Console]::Out.Write($Prompt)
    $line = [Console]::In.ReadLine()
    [Console]::Out.WriteLine()
    return $line
}

function Format-Prune($Stores) {
    return @(foreach ($name in $Stores.Keys) { foreach ($file in $Stores[$name].prune) { "${name}: $file" } })
}

function Invoke-OutgoingPython([string]$Snippet, [string[]]$Arguments) {
    return Invoke-RootPython $script:OutgoingFull $script:InstanceDir $Snippet $Arguments
}

function Read-OutgoingJson([string]$What, [string]$Snippet, [string[]]$Arguments) {
    $answer = Invoke-OutgoingPython $Snippet $Arguments
    if ($answer.Code -ne 0 -or $answer.Lines.Count -eq 0) { throw "$What failed on the outgoing release (exit $($answer.Code))" }
    return ($answer.Lines | Select-Object -Last 1) | ConvertFrom-Json -AsHashtable
}

function Read-CandidateProbes {
    <# The fence's own two probes ($SERVICES_SNIPPET, $STORES_SNIPPET) on the
       CANDIDATE's code, through the fence's own invocation (Read-FenceJson),
       before the confirmation and before anything is stopped (F191-10). They
       read config, the lifecycle lock file and the OS tables and resolve
       store paths; neither opens a store or acts on a device. Only that both
       run, answer well-formed and the port observation was made is checked:
       at this moment production runs, so its listeners and its live lock are
       the expected answer and are not judged. Any failure is a refusal
       naming the probe; nothing has been stopped. Returns the binding the
       receipt keeps for the way back. An early warning, not a proof that
       the same code still runs after the cut-over. #>
    $answers = @{}
    foreach ($name in 'the port/lock proof', 'the store listing') {
        $snippet = if ($name -eq 'the port/lock proof') { $SERVICES_SNIPPET } else { $STORES_SNIPPET }
        try {
            $answers[$name] = Read-FenceJson $name $script:CandidateFull $script:InstanceDir $snippet
        } catch {
            Stop-Refused "the candidate's probe $name did not answer: $($_.Exception.Message); nothing was stopped"
        }
    }
    $services = $answers['the port/lock proof']
    $stores = $answers['the store listing']
    $bad = { param($What) Stop-Refused "the candidate's probe the port/lock proof answered $What; nothing was stopped" }
    if ($services -isnot [System.Collections.IDictionary]) { & $bad 'no object' }
    if ($services.ContainsKey('error')) { & $bad "no ports: configuration did not load ($($services.error))" }
    $map = $services['services']
    if ($map -isnot [System.Collections.IDictionary] -or $map.Count -eq 0) { & $bad 'no service ports' }
    foreach ($key in $map.Keys) {
        $port = $map[$key]
        if (($port -isnot [long] -and $port -isnot [int]) -or $port -lt 1 -or $port -gt 65535) { & $bad "no valid port for $key" }
    }
    $listed = @($services['ports'] | Sort-Object)
    $mapped = @($map.Values | Sort-Object -Unique)
    if (($listed -join ',') -cne ($mapped -join ',')) { & $bad 'ports that do not match its service ports' }
    if ($services['lock_path'] -isnot [string] -or -not $services['lock_path'] -or $services['lock'] -isnot [string]) {
        & $bad 'no lifecycle lock path'
    }
    $observation = $services['observation']
    if ($observation -isnot [System.Collections.IDictionary] -or $observation['made'] -isnot [bool]) {
        & $bad 'no port observation outcome'
    }
    if (-not $observation['made']) {
        Stop-Refused "the candidate's probe the port/lock proof could not observe the ports ($($observation['by']): $($observation['reason'])); nothing was stopped"
    }
    if ($stores -isnot [System.Collections.IDictionary] -or $stores.Count -eq 0) {
        Stop-Refused "the candidate's probe the store listing answered no stores; nothing was stopped"
    }
    $bound = [ordered]@{}
    foreach ($role in $stores.Keys) {
        $db = if ($stores[$role] -is [System.Collections.IDictionary]) { $stores[$role]['db'] } else { $null }
        if ($db -isnot [string] -or -not [System.IO.Path]::IsPathFullyQualified($db)) {
            Stop-Refused "the candidate's probe the store listing answered no absolute path for $role; nothing was stopped"
        }
        $bound[$role] = [ordered]@{ db = $db; sidecars = @($SIDECARS | ForEach-Object { "$db$_" }) }
    }
    $ports = [ordered]@{}
    foreach ($key in $map.Keys | Sort-Object) { $ports[$key] = $map[$key] }
    return [ordered]@{
        release_id = $Tag
        read_at = Get-UtcStamp
        services = $ports
        lifecycle_lock = $services['lock_path']
        stores = $bound
        sidecar_rule = "each store's db FREE (ABSENT only at a pointer switch); each sidecar <db>$($SIDECARS -join ', <db>') FREE or ABSENT"
        port_observation = $observation['by']
    }
}

function Invoke-CandidateCommand([string]$Label, [string[]]$Arguments) {
    <# One persistence command on the CANDIDATE's code and interpreter, a
       direct child of this pwsh: every stdout line but the last is echoed as
       operator text, the last is the command's JSON result. Returns @{Code;
       Result; Raw} (Raw: that last line as printed). Exit 0 / 1 / 3 are answers (clean / block / refused); anything
       else, or no JSON object, is a failure of the stage. #>
    Write-Host "[$Label] $(Join-Path $script:CandidateFull '.venv\Scripts\python.exe') -m Gepetto.persistence $($Arguments -join ' ')"
    $run = Invoke-RootPython $script:CandidateFull $script:InstanceDir $CLI_SNIPPET $Arguments
    $lines = @($run.Lines)
    if ($lines.Count -gt 1) { foreach ($line in $lines[0..($lines.Count - 2)]) { Write-Host "    | $line" } }
    $result = $null
    # Strings stay strings (-DateKind, PowerShell 7.5+): the returned records
    # go into the receipt and must still match their record_digest there.
    $dates = if ((Get-Command ConvertFrom-Json).Parameters.ContainsKey('DateKind')) { @{ DateKind = 'String' } } else { @{} }
    if ($lines.Count -gt 0) { $result = try { $lines[-1] | ConvertFrom-Json -AsHashtable @dates } catch { $null } }
    if ($run.Code -notin 0, 1, 3 -or $result -isnot [System.Collections.IDictionary]) {
        throw "the candidate's $Label did not answer (exit $($run.Code)$(if ($null -eq $result) { ', no JSON result' }))"
    }
    return @{ Code = $run.Code; Result = $result; Raw = [string]$lines[-1] }
}

function Get-RehearsalScratch($Stores, [string]$Name) {
    <# A fresh scratch directory for a candidate command (`rehearse`, `check`)
       under the system temp directory: never inside the ProdRoot or the
       state root (release-rehearse also refuses one under a productive
       marker). #>
    $scratch = Join-Path ([System.IO.Path]::GetTempPath()) "gepetto-release-$Name-$($script:Receipt.attempt_id)"
    $scratch = [System.IO.Path]::GetFullPath($scratch).TrimEnd('\')
    $roots = @($script:ProdFull) + @(foreach ($role in $Stores.Keys) {
        [System.IO.Path]::GetDirectoryName([System.IO.Path]::GetDirectoryName($Stores[$role].db))
    })
    foreach ($root in $roots | Select-Object -Unique) {
        $full = [System.IO.Path]::GetFullPath($root).TrimEnd('\')
        if ($scratch -ieq $full -or $scratch.StartsWith("$full\", [System.StringComparison]::OrdinalIgnoreCase)) {
            throw "the rehearsal scratch $scratch lies inside $full; set TEMP outside the ProdRoot and the state root"
        }
    }
    if (Test-Path -LiteralPath $scratch) { throw "the rehearsal scratch $scratch already exists" }
    New-Item -ItemType Directory -Path $scratch | Out-Null
    return $scratch
}

function Remove-Scratch([string]$Scratch) {
    Remove-Item -LiteralPath $Scratch -Recurse -Force -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $Scratch) { [Console]::Error.WriteLine("release: WARNING: the scratch $Scratch was not removed") }
}

function Get-OutgoingLayout($Stores) {
    <# Where the outgoing release keeps its stores, from its own DbSpec paths:
       @{ Source; Generation; StateRoot }. A capable outgoing tree:
       <state root>\generations\<its id>; else the base layout, the state root
       itself. Throws when the paths say anything else. #>
    $outgoingCapable = Test-StoreGenerationsCapable $script:OutgoingFull
    $roots = @(@(foreach ($name in $Stores.Keys) {
        [System.IO.Path]::GetDirectoryName([System.IO.Path]::GetDirectoryName([string]$Stores[$name].db))
    }) | Select-Object -Unique)
    if ($roots.Count -ne 1) { throw "the outgoing stores do not lie in one generation ($($roots -join ', '))" }
    $source = $roots[0]
    if (-not $outgoingCapable) { return @{ Source = $source; Generation = $BASE_GENERATION; StateRoot = $source } }
    if ([System.IO.Path]::GetFileName($source) -cne $script:CurrentId -or
            [System.IO.Path]::GetFileName([System.IO.Path]::GetDirectoryName($source)) -cne 'generations') {
        throw "the capable outgoing release releases\$($script:CurrentId) resolves its stores to $source, not to its own generation"
    }
    return @{ Source = $source; Generation = $script:CurrentId; StateRoot = [System.IO.Path]::GetDirectoryName([System.IO.Path]::GetDirectoryName($source)) }
}

function Get-StaleCandidateGeneration([string]$StateRoot) {
    <# A generation of this candidate's id that an earlier attempt left
       (BUILDING, or COMPLETE but never activated): @{ Path; State }, or
       $null. One that cannot be proven to be such a generation refuses
       before anything is stopped. #>
    $path = Join-Path (Join-Path $StateRoot 'generations') $Tag
    if (-not (Test-Path -LiteralPath $path)) { return $null }
    $item = Get-Item -LiteralPath $path -Force
    if (-not $item.PSIsContainer -or ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) {
        Stop-Refused "$path is not a plain directory; nothing was stopped"
    }
    $doc = try { [System.IO.File]::ReadAllText((Join-Path $path $GENERATION_RECORD), $script:UTF8) | ConvertFrom-Json -AsHashtable } catch { $null }
    $state = if ($doc -is [System.Collections.IDictionary] -and $doc['release_id'] -ceq $Tag) { $doc['state'] } else { $null }
    if ($state -cnotin 'BUILDING', 'COMPLETE') {
        Stop-Refused "the store generation $path cannot be proven to be an earlier attempt's (its generation.json is missing, unreadable or names something else); nothing was stopped"
    }
    return @{ Path = $path; State = $state }
}

function Invoke-CandidateBuild([string]$Token) {
    <# BUILD (capable candidate only, BL-195), after the receipt check and
       before the cut-over, each state durable before the next: the stale
       generation removed, phase BUILDING, the candidate's release-build as a
       direct child of this pwsh (the lock holder), its build integrity,
       phase BUILT with the receipt's generation.candidate, then the frozen
       integrity of the outgoing generation through the held handles.
       Returns $null, or what ended it (a fault before SWITCH). #>
    if ($script:StaleGeneration) {
        $stale = $script:StaleGeneration.Path
        try { Remove-Item -LiteralPath $stale -Recurse -Force -ErrorAction Stop } catch {
            return "the stale store generation $stale could not be removed ($($_.Exception.Message))"
        }
        if (Test-Path -LiteralPath $stale) { return "the stale store generation $stale was not removed" }
        Add-Observation 'stale candidate generation removed' ([ordered]@{ path = $stale; state = $script:StaleGeneration.State }) 'this flow, after the receipt check'
        Save-Receipt
        Write-Host "[build] removed the stale store generation $stale ($($script:StaleGeneration.State))"
    }
    Set-Phase 'BUILDING'
    if ($script:ReceiptFailed) { return 'the receipt could not be written at BUILDING; release-build was not started' }
    $command = "$(Join-Path $script:CandidateFull '.venv\Scripts\python.exe') -m Gepetto.persistence release-build --release-lock <the flow's lock token>"
    Write-Host "[build] $command"
    Set-LastCommand $command $script:CandidateFull $null
    $run = Invoke-RootPython $script:CandidateFull $script:InstanceDir $CLI_SNIPPET @('release-build', '--release-lock', $Token) -Direct -MergeErrors
    $lines = @($run.Lines)
    foreach ($line in $lines) { Write-Host "    | $line" }
    Set-LastCommand $command $script:CandidateFull $run.Code
    $ended = @($lines | Where-Object { $_ -match '^release-build \| (FAILED|REFUSED) \| ' }) | Select-Object -First 1
    Add-Observation 'release-build' ([ordered]@{ exit = $run.Code; lines = $lines }) "candidate release-build on $(Join-Path $script:CandidateFull '.venv\Scripts\python.exe')"
    if ($run.Code -ne 0) {
        return $(if ($ended) { "release-build ended: $ended" } else { "release-build failed (exit $($run.Code)); see its lines" })
    }
    $target = Join-Path (Join-Path $script:OutgoingLayout.StateRoot 'generations') $Tag
    $proof = Invoke-RootPython $script:CandidateFull $script:InstanceDir $BUILD_INTEGRITY_SNIPPET @($target, $Tag, $Commit)
    $answer = if ($proof.Code -eq 0 -and $proof.Lines.Count -gt 0) { try { ($proof.Lines | Select-Object -Last 1) | ConvertFrom-Json -AsHashtable } catch { $null } } else { $null }
    if ($answer -isnot [System.Collections.IDictionary]) { return "the build integrity of $target could not be judged (exit $($proof.Code))" }
    if ($answer['integrity']) { return "the new generation $target fails its build integrity: $($answer['integrity'])" }
    if ($answer['validity']) { return "the new generation $target is not valid: $($answer['validity'])" }
    $script:Receipt.generation['candidate'] = [ordered]@{ id = $Tag; state = 'COMPLETE' }
    Set-Phase 'BUILT'
    if ($script:ReceiptFailed) { return 'the receipt could not be written at BUILT; nothing was switched' }
    Write-Host "[BUILT] $target is COMPLETE; its build integrity and validity hold"
    $differences = @(Get-HeldFreezeDifferences)
    Add-Observation 'outgoing generation before the cut-over' ([ordered]@{ generation = $script:GenerationFreeze.Generation; differences = $differences }) 'release-common, through the held handles'
    if ($differences.Count -gt 0) {
        return "the outgoing generation $($script:GenerationFreeze.Generation) changed while frozen: $($differences -join '; ')"
    }
    Write-Host "[build] the outgoing generation $($script:GenerationFreeze.Generation) still equals its freeze record (hashed through the held handles)"
    return $null
}

function Invoke-FlowRetirement([string]$Token, [string]$Verdict) {
    <# Retirement after the identity proof of the started capable release
       (release-common Invoke-Retirement: re-validated first, nothing deleted
       on any mismatch). A blocked item stays RETENTION_PENDING; the release
       stays successful, and the next release's confirmation lists it. #>
    $retire = $script:Receipt.generation.retire
    $done = Invoke-Retirement $script:ProdFull $script:OutgoingLayout.StateRoot $script:Retirement @{
        Token = $Token; Candidate = $Tag; Outgoing = $script:CurrentId; Verdict = $Verdict; Attempt = $script:Receipt.attempt_id }
    $retire.state = $done.State
    $retire.removed = @($done.Removed)
    $retire.remaining = @($done.Remaining)
    $retire.reasons = @($done.Reasons)
    Save-Receipt
    foreach ($path in $done.Removed) { Write-Host "[retire] removed $path" }
    foreach ($why in $done.Reasons) { Write-Host "[retire] $why" }
    switch ($done.State) {
        'NONE' { Write-Host '[retire] nothing to retire' }
        'DONE' { Write-Host "[retire] DONE: $($done.Removed.Count) item(s) retired" }
        default { Write-Host "[retire] RETENTION_PENDING: $($done.Remaining.Count) item(s) stay; the next release lists them (the release itself succeeded)" }
    }
}

function Enter-OutgoingFreeze($Stores) {
    <# FREEZE of the outgoing generation (capable candidate only, BL-195),
       after the snapshots: which generation (a capable outgoing tree: its
       own generations\<id>; else the base layout), the fold on the outgoing
       release's interpreter, then Enter-GenerationFreeze (record, handles,
       at-rest checks, hashes, completed record) and, only then, the
       receipt's generation block. Throws on every failure. #>
    $layout = Get-OutgoingLayout $Stores
    $source = $layout.Source
    $generation = $layout.Generation
    Write-Host "[freeze] folding the outgoing stores on $(Join-Path $script:OutgoingFull '.venv\Scripts\python.exe')"
    $folded = Read-OutgoingJson 'the fold of the outgoing stores' $FOLD_SNIPPET @()
    foreach ($name in $Stores.Keys) {
        if ($folded -isnot [System.Collections.IDictionary] -or -not $folded.ContainsKey($name) -or $folded[$name]['folded'] -ne $true) {
            throw "the outgoing $name store could not be folded completely: it is not at rest; nothing is frozen"
        }
    }
    $freeze = Enter-GenerationFreeze $script:ProdFull $source $generation $script:Receipt.attempt_id -ReplaceStale:([bool]$script:StaleBaseRecord)
    $script:Receipt['generation'] = [ordered]@{
        outgoing = $generation; freeze_sha256 = $freeze.Sha256
        retire = [ordered]@{ items = @(ConvertTo-RetireEntries $script:Retirement); state = 'CONFIRMED'
                             removed = @(); remaining = @(); reasons = @() }
    }
    Add-Observation 'outgoing generation frozen' ([ordered]@{ generation = $generation; record = $freeze.Path; files = $freeze.Handles.Count; sha256 = $freeze.Sha256 }) "release-common FREEZE on $source"
    Save-Receipt
    Write-Host "[FROZEN] $generation ($source): $($freeze.Handles.Count) file(s) held read-only, record $($freeze.Path) (sha256 $($freeze.Sha256))"
}

function Resolve-FreezeEnd {
    <# An attempt that froze the outgoing generation and ends before the
       cut-over call (BL-195): the handles are released, then the record is
       compared with the files. PROVEN: thawed (the record removed) and said
       so. DIFFER: INTEGRITY WARNING with every differing file, thawed only on
       y. NOT_PROVEN (the record missing or incomplete): never called proven,
       thawed only on y. $script:Thawed says whether the record is gone. #>
    $freeze = $script:GenerationFreeze
    if ($null -eq $freeze -or -not $freeze.Written -or $script:CutoverCalled) { return }
    Exit-GenerationFreeze
    $seen = Get-FreezeComparison $freeze.Path $freeze.Source $freeze.Generation
    $thaw = $false
    switch ($seen.State) {
        'PROVEN' {
            Write-Host "    freeze     integrity proven: every file of the outgoing generation $($freeze.Generation) equals its freeze record"
            $thaw = $true
        }
        'DIFFER' {
            Write-Host "    freeze     INTEGRITY WARNING: the outgoing generation $($freeze.Generation) differs from its freeze record $($freeze.Path):"
            foreach ($line in $seen.Lines) { Write-Host "    differs    $line" }
        }
        default {
            Write-Host "    freeze     integrity not proven for the outgoing generation $($freeze.Generation):"
            foreach ($line in $seen.Lines) { Write-Host "    unproven   $line" }
        }
    }
    if (-not $thaw) {
        $reply = Read-Answer "[freeze] thaw the outgoing generation $($freeze.Generation) anyway (remove $($freeze.Path))? y/yes thaws, anything else keeps it frozen: "
        $thaw = $null -ne $reply -and $reply -in 'y', 'yes'
    }
    if ($thaw) {
        try {
            if (Test-Path -LiteralPath $freeze.Path) { Remove-Item -LiteralPath $freeze.Path -Force -ErrorAction Stop }
            $script:Thawed = $true
            Write-Host "    freeze     thawed: $($freeze.Path) removed"
        } catch {
            Write-Host "    freeze     NOT thawed: $($freeze.Path) could not be removed ($($_.Exception.Message))"
        }
    }
    Add-Observation 'outgoing generation at the end' ([ordered]@{ generation = $freeze.Generation; integrity = $seen.State; differences = @($seen.Lines); thawed = $script:Thawed }) "release-common freeze comparison on $($freeze.Source)"
}

function Get-ProductionAnswer {
    <# The candidate's own answer after the start; a probe that cannot run is
       no answer. The test seam for answers a fixture cannot produce. #>
    try {
        return Invoke-ToolPython $PRODUCTION_SNIPPET @() @{ GEPETTO_INSTANCE_DIR = $script:InstanceDir; GEPETTO_ROOT = $null }
    } catch {
        return @{ unanswered = "the identity probe did not run: $($_.Exception.Message)" }
    }
}

function Add-Observation([string]$What, $Value, [string]$Source) {
    if (-not $script:Receipt) { return }
    $script:Receipt.observations.Add([ordered]@{ at = (Get-UtcStamp); what = $What; value = $Value; source = $Source })
}

function Save-Receipt {
    <# Atomic rewrite of the attempt's receipt, the pointers read from disk
       each time. Never throws: a failure is reported once per write and
       remembered, because a result without its receipt is no PASS. #>
    if (-not $script:Receipt) { return }
    foreach ($name in 'current', 'previous') {
        $link = Join-Path $script:ProdFull $name
        $value = try { Format-Pointer (Get-ReleaseJunction $script:ProdFull $name) } catch { "unreadable: $($_.Exception.Message)" }
        $script:Receipt[$name] = [ordered]@{ value = $value; source = "junction $link"; at = (Get-UtcStamp) }
    }
    $dir = Join-Path $script:ProdFull $RECEIPT_DIR
    $path = Join-Path $dir "$($script:Receipt.attempt_id).json"
    try {
        if (-not (Test-Path -LiteralPath $dir -PathType Container)) { New-Item -ItemType Directory -Path $dir | Out-Null }
        # Depth 32: the rehearsal records nest deeper than 8 levels, and a
        # truncated record would no longer match its record_digest.
        Write-DurableFile $path (($script:Receipt | ConvertTo-Json -Depth 32) + "`n") -Replace
    } catch {
        $script:ReceiptFailed = $true
        [Console]::Error.WriteLine("release: WARNING: the receipt $path was not written ($($_.Exception.Message))")
    }
}

function Assert-ReceiptWritten([string]$Boundary) {
    <# The receipt is part of the release authorization: once a write of it
       failed (Save-Receipt only warns and remembers), the flow does not
       cross the next boundary. $Boundary says what is therefore not done. #>
    if (-not $script:ReceiptFailed) { return }
    $path = Join-Path (Join-Path $script:ProdFull $RECEIPT_DIR) "$($script:Receipt.attempt_id).json"
    throw "the receipt $path could not be written (see the warnings); $Boundary"
}

function Set-Phase([string]$Phase) {
    if (-not $script:Receipt) { return }
    $script:Receipt.phase = $Phase
    Save-Receipt
}

function Set-LastCommand([string]$Command, [string]$Cwd, $Code) {
    if (-not $script:Receipt) { return }
    $script:Receipt.last_command = [ordered]@{ command = $Command; cwd = $Cwd; exit = $Code; at = (Get-UtcStamp) }
}

function Get-MigrationEvidence([string[]]$Lines, $Code, [string[]]$Roles) {
    <# What release-migrate's own lines prove, per role and as one store state
       (PL ruling 2026-11-17). Unchanged is proven only by a REFUSED line with
       no role or ID line; exit 0 with only successful lines is COMPLETED; a
       failure after role or ID lines is CHANGED; anything else -- no
       structured line, a traceback, a line for an unknown role, a REFUSED
       line beside role lines, exit 0 beside a failure -- is UNKNOWN and is
       treated as changed. #>
    $byRole = [ordered]@{}
    foreach ($db in $Roles) {
        $byRole[$db] = [ordered]@{ db = $db; from = $null; reached = $null; changed = $false
                                   added_ids = [System.Collections.Generic.List[string]]::new() }
    }
    $structured = 0; $refused = 0; $noop = 0; $failed = 0; $contradiction = $false
    $evidenced = [System.Collections.Generic.HashSet[string]]::new()
    foreach ($line in @($Lines)) {
        if ($line -match $MIGRATE_REFUSED_LINE) { $refused++; continue }
        if ($line -match $MIGRATE_NOOP_LINE) { $noop++; continue }
        if ($line -match $PRE_MIGRATION_LINE) { continue }
        if ($line -match '^Traceback \(most recent call last\)') { $contradiction = $true; continue }
        $add = $line -match $MIGRATE_ADD_LINE
        if (-not $add -and $line -notmatch $MIGRATE_ROLE_LINE) { continue }   # foreign text decides nothing
        $structured++
        $role = $byRole[$Matches['db']]
        if ($null -eq $role) { $contradiction = $true; continue }
        [void]$evidenced.Add($role.db)
        if ($add) {
            switch ($Matches['status']) {
                'ADDED' { $role.added_ids.Add($Matches['id'].Trim()); $role.changed = $true }
                'FAILED' { $failed++ }
            }
            continue
        }
        $rest = $Matches['rest']
        switch ($Matches['what']) {
            'APPLIED' {
                if ($rest -match '^v(?<from>\d+) -> v(?<to>\d+)') {
                    $role.from = [int]$Matches['from']; $role.reached = [int]$Matches['to']; $role.changed = $true
                } else { $contradiction = $true }
            }
            'FAILED' {
                $failed++
                if ($rest -match '^v(?<from>\d+) -> v(?<to>\d+|\?) reached') {
                    $role.from = [int]$Matches['from']
                    if ($Matches['to'] -ceq '?') { $role.changed = $null } else {
                        $role.reached = [int]$Matches['to']
                        # Even v<n> -> v<n> is not proven unwritten: the runner's
                        # write connection sets journal_mode=WAL, a persistent
                        # header change, before the failed transaction begins
                        # (persistence _db.connect_write).
                        $role.changed = if ($role.reached -ne $role.from) { $true } else { $null }
                    }
                } else { $role.changed = $true }   # its IDs were added, the check after them failed
            }
            'UNTOUCHED' {
                if ($rest -match '^v(?<from>\d+)') { $role.from = [int]$Matches['from']; $role.reached = $role.from }
            }
        }
    }
    $state = if ($contradiction) { 'UNKNOWN' }
             elseif ($refused -gt 0) { if ($structured -eq 0 -and $noop -eq 0 -and $Code -ne 0) { 'REFUSED_BEFORE_WRITE' } else { 'UNKNOWN' } }
             elseif ($Code -eq 0) { if ($failed -eq 0 -and ($structured -gt 0 -or $noop -gt 0)) { 'COMPLETED' } else { 'UNKNOWN' } }
             elseif ($structured -gt 0) { 'CHANGED' }
             else { 'UNKNOWN' }
    if ($state -ceq 'UNKNOWN') {
        foreach ($role in $byRole.Values) { if (-not $evidenced.Contains($role.db) -and -not $role.changed) { $role.changed = $null } }
    }
    return [ordered]@{ store_state = $state; roles = @($byRole.Values) }
}

function Resolve-StoreState {
    <# The proven store state of an attempt that reached the cut-over, written
       into receipt.migration (its roles and store_state) and returned. With no
       release-migrate record: NOT_STARTED when it was never launched, UNKNOWN
       when it was launched and left no record. #>
    $roles = @($script:Receipt.snapshots | ForEach-Object { $_.db })
    if ($null -eq $script:Receipt.migration) {
        $state = if ($script:MigrationFailed) { 'UNKNOWN' } else { 'NOT_STARTED' }
        $evidence = Get-MigrationEvidence @() $null $roles
        if ($state -ceq 'UNKNOWN') { foreach ($role in $evidence.roles) { $role.changed = $null } }
        $script:Receipt.migration = [ordered]@{
            exit = $null; lines = @(); pre_migration_snapshots = @(); roles = $evidence.roles; store_state = $state
            source = $(if ($state -ceq 'UNKNOWN') { 'release-migrate was launched and left no output' } else { 'release-migrate was never launched' })
            at = (Get-UtcStamp)
        }
    }
    return $script:Receipt.migration.store_state
}

function Test-NeedsDowngrade($Role, [string]$State) {
    <# Whether a restore of this role crosses a version: its from/reached are
       known and differ, its reached version is unknown, or nothing is proven. #>
    if ($null -ne $Role.from -and $null -ne $Role.reached) { return [int]$Role.reached -gt [int]$Role.from }
    if ($null -ne $Role.from) { return $true }
    return $State -ceq 'UNKNOWN' -or $null -eq $Role.changed
}

function Write-WayBack([System.Collections.Generic.List[string]]$Actions, [switch]$Unchanged) {
    <# The attended way back to the outgoing release, in the order of the PL
       ruling (2026-11-17), complete with paths and flags. Unchanged stores:
       switch-back, then the outgoing checks and start. Changed or unknown:
       stop, prove the four sources, restore all four as the current (new)
       release, prove each restored store, then switch-back, the outgoing
       checks and start. Nothing here is run by the flow. #>
    # `& "<path>"`: the production operator shell is PowerShell, where a quoted
    # path alone is a string, not a call.
    $forwarder = "& `"$(Join-Path $script:ProdFull 'gepetto.cmd')`""
    $gp = Join-Path $script:ProdFull 'current\.venv\Scripts\python.exe'
    $receiptPath = Join-Path (Join-Path $script:ProdFull $RECEIPT_DIR) "$($script:Receipt.attempt_id).json"
    $state = $script:Receipt.migration.store_state
    $steps = [System.Collections.Generic.List[object]]::new()
    if (-not $Unchanged) {
        $steps.Add(@("$forwarder stop", 'whatever may run'))
        $steps.Add(@("& `$GP -m Gepetto.persistence release-store-check --receipt `"$receiptPath`" --sources", 'all four must pass; if one fails, restore nothing'))
        foreach ($snapshot in @($script:Receipt.snapshots)) {
            $role = @($script:Receipt.migration.roles | Where-Object { $_.db -ceq $snapshot.db }) | Select-Object -First 1
            $flag = if (Test-NeedsDowngrade $role $state) { ' --allow-downgrade' } else { '' }
            $steps.Add(@("& `$GP -m Gepetto.persistence restore --db $($snapshot.db) --snapshot `"$($snapshot.path)`"$flag", "as the current release releases\$Tag"))
        }
        $steps.Add(@("& `$GP -m Gepetto.persistence release-store-check --receipt `"$receiptPath`" --restored", 'each must pass; if one fails: no switch-back, no start'))
    }
    $steps.Add(@("pwsh -NoProfile -File `"$(Join-Path $script:CandidateFull 'tools\release\switch-back.ps1')`" -ProdRoot `"$($script:ProdFull)`"", "current -> releases\$($script:CurrentId)$(if ($script:Capable) { "; switch-back of the candidate tree" })"))
    $steps.Add(@("& `$GP -m Gepetto.persistence status", "now the outgoing release releases\$($script:CurrentId)"))
    $steps.Add(@("& `$GP -m Gepetto.persistence preflight --dry-run", 'every boot-gated store action=none'))
    $steps.Add(@("$forwarder start --release", "starts the outgoing release releases\$($script:CurrentId)"))
    Write-Host "    way back   in the production operator shell (Runbook, Golden Path: Production operator shell; `$GP = `"$gp`")$(if ($Unchanged) { ': the stores are unchanged, no restore' })"
    for ($index = 0; $index -lt $steps.Count; $index++) {
        $number = "$($index + 1)".PadRight(10)
        Write-Host "    $number $($steps[$index][0])   ($($steps[$index][1]))"
        $Actions.Add("way back $($index + 1): $($steps[$index][0])")
    }
    if ($script:Capable) {
        Write-Host "    note       if the candidate tree's switch-back cannot run, the outgoing tree's: pwsh -NoProfile -File `"$(Join-Path $script:OutgoingFull 'tools\release\switch-back.ps1')`" -ProdRoot `"$($script:ProdFull)`""
        $Actions.Add("if the candidate's switch-back cannot run: the outgoing tree's switch-back.ps1")
    }
    Write-Host "    note       after the way back, previous names the failed release releases\${Tag}: it is not a safe fallback; the next attempt takes a new tag"
    Write-Host "    note       the stop-state restore points carry the tag $RESTORE_POINT_TAG<attempt hex>, outside the manual pool: no manual snapshot's retention deletes them; they accumulate until BL-195 decides retention"
}

function Write-StateBlock {
    <# The truth about the services, snapshots and pointers, printed on every
       end; returns the manual actions it named. #>
    $actions = [System.Collections.Generic.List[string]]::new()
    $state = $script:StopState
    $what = switch ($state) {
        'NOT_RUN' { 'not stopped by this run' }
        'ATTEMPTED' { 'stop issued but NOT proven: some services may still run' }
        'STOPPED' { 'proven stopped; not restarted by this tool' }
        { $_ -in 'READY', 'DEGRADED_USABLE' } {
            "started by start --release: $state$(if (-not $script:IdentityProven) { '; the release identity is NOT proven' })"
        }
        default { "start --release did not succeed ($state); as that start left them, not restarted by this tool" }
    }
    $shown = if ($state -in 'NOT_RUN', 'ATTEMPTED', 'STOPPED', 'READY', 'DEGRADED_USABLE') { $state } else { 'START_FAILED' }
    Write-Host "    services   $shown ($what)"
    foreach ($line in $script:Taken) { Write-Host "    snapshot   $line" }
    foreach ($line in $script:Refused) { Write-Host "    refused    $line" }
    foreach ($line in $script:Recovery) {
        Write-Host "    recovery   $line   (attended restore of that store; then start again)"
        $actions.Add($line)
    }
    if ($state -eq 'NOT_RUN') { return , $actions }
    # Read from disk, not from what this run meant to do: the end block must
    # stay true when the cut-over refused, failed half-way or never ran.
    # `& "<path>"`: the production operator shell is PowerShell (see Write-WayBack).
    $forwarder = "& `"$(Join-Path $script:ProdFull 'gepetto.cmd')`""
    try {
        $current = Get-ReleaseJunction $script:ProdFull 'current'
        $previous = Get-ReleaseJunction $script:ProdFull 'previous'
        $journal = Read-Journal $script:ProdFull
    } catch {
        Write-Host "    pointers   unreadable ($($_.Exception.Message)); start nothing before they are checked"
        $actions.Add('check the pointers before starting anything')
        return , $actions
    }
    if ($current -ceq $script:CurrentId -and ($null -eq $journal -or $journal.step -ceq 'done')) {
        $freeze = $script:GenerationFreeze
        if ($null -ne $freeze -and $freeze.Written -and -not $script:Thawed) {
            # No restart of a frozen generation (BL-195): its record stays until thawed.
            Write-Host "    frozen     the outgoing generation $($freeze.Generation) stays frozen ($($freeze.Path)); no restart before that record is removed"
            $actions.Add("the outgoing generation $($freeze.Generation) stays frozen: $($freeze.Path)")
            return , $actions
        }
        if ($script:Capable) {
            # A capable attempt names the full start (Write-StartHint), never a bare `start`.
            Write-StartHint $script:ProdFull
            $actions.Add("start the unchanged release releases\$($script:CurrentId) as Write-StartHint names it")
            Write-Host "    rerun      a rerun of $Tag needs the candidate tree $($script:CandidateFull) removed first"
            return , $actions
        }
        Write-Host "    restart    $forwarder start   (current is unchanged: releases\$($script:CurrentId))"
        $actions.Add("$forwarder start")
        return , $actions
    }
    Write-Host "    current    $(Format-Pointer $current)"
    Write-Host "    previous   $(Format-Pointer $previous)"
    $tools = Join-Path $script:CandidateFull 'tools\release'
    $root = "-ProdRoot `"$($script:ProdFull)`""
    $switched = $current -ceq $Tag -and $previous -ceq $script:CurrentId -and $null -ne $journal -and $journal.step -ceq 'done'
    if ($switched) {
        $started = $state -in 'READY', 'DEGRADED_USABLE'
        if ($started -and $script:IdentityProven) { return , $actions }
        # The way back is chosen from what is proven about the stores, never
        # from the exit code or the terminal alone (PL ruling 2026-11-17).
        $evidence = Resolve-StoreState
        $ran = $null -ne $script:Receipt.migration.exit
        foreach ($line in $(if ($ran) { @($script:Receipt.migration.lines) } else { @() })) {
            if ($line -match $MIGRATE_LINE) { Write-Host "    migration  $($Matches['what'])" }
        }
        foreach ($item in @($script:Receipt.migration.pre_migration_snapshots | Where-Object { $_ })) {
            Write-Host "    snapshot   $($item.db): $($item.path) (pre-migration restore point)"
        }
        foreach ($role in @($script:Receipt.migration.roles)) {
            $from = if ($null -ne $role.from) { "v$($role.from)" } else { '-' }
            $reached = if ($null -ne $role.reached) { "v$($role.reached)" } else { '-' }
            $changed = if ($null -eq $role.changed) { 'unknown' } else { "$($role.changed)".ToLowerInvariant() }
            $added = if (@($role.added_ids).Count) { " | added $(@($role.added_ids) -join ', ')" } else { '' }
            Write-Host "    store      $($role.db) | $from -> $reached | changed=$changed$added"
        }
        if ($script:ReceiptHalt -ceq 'BEFORE_MIGRATE') {
            Write-Host "    receipt    not written at SWITCHED / MIGRATING (see the warnings): release-migrate was not started"
        }
        if ($script:ReceiptHalt -ceq 'AFTER_MIGRATE') {
            Write-Host "    receipt    incomplete: its writes after release-migrate failed (see the warnings); the migration is recorded only in this output"
        }
        $meaning = switch ($evidence) {
            'NOT_STARTED' { if ($script:Capable) { 'unchanged: releases\' + $Tag + ' runs on its own store generation; the outgoing generation stays as it was frozen' } else { 'unchanged: release-migrate was never started' } }
            'REFUSED_BEFORE_WRITE' { 'unchanged: release-migrate refused before any write' }
            'COMPLETED' { "at the state of releases\${Tag}: release-migrate completed$(if ($state -ne 'STOPPED') { '; the start may have written too' })" }
            'CHANGED' { 'changed: release-migrate failed after it began; the stores stand as the lines above leave them' }
            default { 'unknown: the evidence of release-migrate is incomplete or contradictory; treated as changed' }
        }
        Write-Host "    stores     $evidence ($meaning)"
        if ($evidence -cin 'NOT_STARTED', 'REFUSED_BEFORE_WRITE') {
            Write-WayBack -Unchanged $actions
        } elseif ($evidence -ceq 'COMPLETED') {
            Write-Host "    option A   diagnose (the output above), then start the NEW release releases\$Tag again:"
            if ($state -ne 'STOPPED') {
                Write-Host "    A1         $forwarder stop"
                $actions.Add("option A: $forwarder stop")
            }
            Write-Host "    A$(if ($state -ne 'STOPPED') { 2 } else { 1 })         $forwarder start --release"
            $actions.Add("option A: $forwarder start --release")
            Write-Host '    option B   the full way back to the outgoing release:'
            Write-WayBack $actions
        } else {
            Write-WayBack $actions
        }
        Write-Host "    runbook    $(Join-Path $tools 'README.md')   (release: the way back; nothing is retried automatically)"
    } else {
        $resume = "pwsh -NoProfile -File `"$(Join-Path $tools 'activate.ps1')`" -Resume $root"
        Write-Host "    journal    $(if ($journal) { "$($journal.op) -> $($journal.target) at step $($journal.step)" } else { '(none)' })"
        Write-Host "    resume     $resume   (finishes the recorded cut-over; start nothing before it)"
        $actions.Add($resume)
    }
    return , $actions
}

function Complete-Attempt([string]$Terminal, [string]$Detail) {
    <# The one end of every path after leg 1 bound the flow: state block,
       reopen list or diagnosis, receipt, outcome line. Returns the exit
       code. Clients are sent back only to a production that is proven or
       was never stopped. #>
    if ($Terminal -in 'INCOMPLETE', 'FAILED_AFTER_STOP') {
        Write-Host "    diagnosis  $(if ($script:Diagnosis) { $script:Diagnosis } else { $Detail })"
    }
    Resolve-FreezeEnd
    $actions = Write-StateBlock
    $proven = $script:IdentityProven -and $Terminal -in 'PASS', 'DEGRADED'
    if ($script:WindowOpened -and ($proven -or $script:StopState -eq 'NOT_RUN')) {
        $reopen = @('reopen Claude Desktop and every other MCP client of this production',
                    'start the tunnel again if it ran before the window')
        Write-Host '[reopen] not part of the services verdict:'
        foreach ($line in $reopen) { Write-Host "    $line"; $actions.Add($line) }
        foreach ($line in $script:Closed) { Write-Host "    closed for the window: $line" }
    }
    if ($script:Receipt) {
        $script:Receipt.manual_actions = @($actions)
        $script:Receipt.terminal = $Terminal
        Save-Receipt
        if ($script:ReceiptFailed -and $Terminal -eq 'PASS') {
            $Terminal = 'DEGRADED'
            $Detail = "$Detail; the receipt is incomplete, so this is not PASS"
            $script:Receipt.terminal = $Terminal
            Save-Receipt
        }
        Write-Host "    receipt    $(Join-Path (Join-Path $script:ProdFull $RECEIPT_DIR) "$($script:Receipt.attempt_id).json")$(if ($script:ReceiptFailed) { ' (NOT completely written, see the warnings)' })"
    }
    Write-Host "[$Terminal] $Detail"
    switch ($Terminal) {
        'PASS' { return $EXIT_OK }
        { $_ -in 'DEGRADED', 'INCOMPLETE' } { return $EXIT_DEGRADED }
        { $_ -in 'BLOCKED', 'CANCELLED' } { return $EXIT_REFUSED }
        default { return $EXIT_FAILED }
    }
}

function Invoke-ReleaseFlow {
    $lock = $null
    $script:StopState = 'NOT_RUN'
    $script:Taken = [System.Collections.Generic.List[string]]::new()
    $script:Refused = @()
    $script:Recovery = @()
    $script:Closed = [System.Collections.Generic.List[string]]::new()
    $script:WindowOpened = $false
    $script:Receipt = $null
    $script:ReceiptFailed = $false
    $script:IdentityProven = $false
    $script:Diagnosis = $null
    $script:MigrationFailed = $false
    $script:ReceiptHalt = $null
    $script:ProdFull = $null
    $script:Capable = $false
    $script:GenerationFreeze = $null
    $script:Thawed = $false
    $script:CutoverCalled = $false
    $script:StaleGeneration = $null
    $script:OutgoingLayout = $null
    $script:Retirement = @()
    $script:StaleBaseRecord = $null
    try {
        # == leg 1: PREPARED =========================================================
        $script:ProdFull = Assert-Absolute 'ProdRoot' $ProdRoot
        $candidateFull = Assert-Absolute 'candidate' $Candidate
        $script:CandidateFull = $candidateFull
        $script:OutgoingFull = Assert-Absolute 'outgoing release' $Outgoing
        $script:InstanceDir = Join-Path $script:ProdFull 'instance'
        if ($Tag -notmatch $SAFE_NAME) { Stop-Refused "release tag '$Tag' is not a safe release name ($SAFE_NAME)" }
        if ($Commit -cnotmatch $HEX40) { Stop-Refused "commit '$Commit' is not a full commit id" }
        $releases = Join-Path $script:ProdFull 'releases'
        $expected = Join-Path $releases $Tag
        if ($candidateFull -ine $expected) { Stop-Refused "the candidate $candidateFull is not $expected" }
        $toolRoot = (Get-ToolRoot).TrimEnd('\')
        if ($toolRoot -ine $candidateFull) {
            Stop-Refused "release-flow runs only from the candidate by its absolute path; it runs from $toolRoot"
        }
        $script:CurrentId = Get-ReleaseJunction $script:ProdFull 'current'
        $previous = Get-ReleaseJunction $script:ProdFull 'previous'
        if (-not $script:CurrentId -or $script:OutgoingFull -ine (Join-Path $releases $script:CurrentId)) {
            Stop-Refused "current no longer names the outgoing release $($script:OutgoingFull) (current: $(if ($script:CurrentId) { "releases\$($script:CurrentId)" } else { 'none' }))"
        }
        Write-Host "[flow] $PSCommandPath"
        $attempt = New-AttemptId $Tag
        # receipt_version, outgoing_release_id, rehearsals and approvals are
        # the fields persistence's release admission reads (with attempt_id,
        # tag, commit, phase and snapshots); outgoing_release_id is the
        # outgoing release's directory id under releases\, not a tag.
        $script:Receipt = [ordered]@{
            attempt_id = $attempt; tag = $Tag; commit = $Commit; prod_root = $script:ProdFull
            candidate = $candidateFull; outgoing = $script:OutgoingFull; started_at = (Get-UtcStamp)
            confirmed_at = $null; phase = 'BOUND'; terminal = $null
            current = $null; previous = $null; last_command = $null
            snapshots = [System.Collections.Generic.List[object]]::new()
            start = $null; identity = $null; manual_actions = @(); migration = $null
            observations = [System.Collections.Generic.List[object]]::new()
            receipt_version = 1
            outgoing_release_id = $script:CurrentId
            rehearsals = [System.Collections.Generic.List[object]]::new()
            approvals = [System.Collections.Generic.List[object]]::new()
        }
        Save-Receipt
        Assert-ReceiptWritten 'nothing was stopped, snapshotted or re-pointed'

        $manifest = Read-ReleaseManifest $candidateFull
        if ($manifest.tag -cne $Tag -or $manifest.commit -cne $Commit) {
            Stop-Refused "the candidate manifest names $($manifest.tag) @ $($manifest.commit), expected $Tag @ $Commit"
        }
        $forwarderSha = Assert-ForwarderPin $script:ProdFull
        Write-Host "[flow] forwarder matches its pin ($forwarderSha)"
        $identity = Invoke-ToolPython $IDENTITY_SNIPPET @()
        if ($identity.ContainsKey('error')) { Stop-Refused "the candidate's release identity is unreadable: $($identity.error)" }
        if ($identity.tag -cne $Tag -or $identity.commit -cne $Commit) {
            Stop-Refused "the candidate's code reports $($identity.tag) @ $($identity.commit), expected $Tag @ $Commit"
        }
        if ($identity.production) { Stop-Refused "the candidate reports production=True before any re-point; refusing" }
        Write-Host "[flow] release | OK | tag=$($identity.tag) | commit=$($identity.commit) | rehearsal=$($identity.rehearsal) | root=$($identity.root) | production=False"
        # Store generations (BL-195) apply to a capable candidate only; any
        # other candidate runs this flow exactly as before.
        $script:Capable = Test-StoreGenerationsCapable $candidateFull
        if ($script:Capable) { Write-Host "[flow] releases\$Tag is capable of store generations: the outgoing generation is frozen after the snapshots" }
        Add-Observation 'candidate identity before the cut-over' $identity "candidate state_root on $(Join-Path $candidateFull '.venv\Scripts\python.exe')"
        $confirmed = Read-OutgoingJson 'the snapshot retention check' $STORES_SNIPPET @()
        $prune = @(Format-Prune $confirmed)
        Add-Observation 'snapshot retention' $confirmed "persistence db_registry/snapshot on $($script:OutgoingFull)"
        Set-Phase 'PREPARED'
        Write-Host "[PREPARED] tag=$Tag commit=$Commit"
        Write-Host "    candidate  $candidateFull"
        Write-Host "    current    releases\$($script:CurrentId) (outgoing $($script:OutgoingFull))"
        Write-Host "    previous   $(if ($previous) { "releases\$previous" } else { '(none)' })"
        if ($prune.Count -eq 0) { Write-Host '    prunes     (none: no existing restore point is deleted)' }
        foreach ($item in $prune) { Write-Host "    prunes     $item (oldest manual restore point; the snapshot retention deletes it)" }
        foreach ($store in $confirmed.Keys) {
            Write-Host "    kept       ${store}: $([int]$confirmed[$store].release_points) release restore point(s), $([long]$confirmed[$store].release_bytes) bytes (outside the manual pool; never pruned until BL-195 decides retention)"
        }

        # The candidate's preview: release trees and instance files only, no
        # store opened. A block or a refused command ends here, nothing stopped.
        $preview = Invoke-CandidateCommand 'preview' @('release-preview', '--outgoing-root', $script:OutgoingFull,
                                                        '--instance-dir', $script:InstanceDir)
        Add-Observation 'release preview' ([ordered]@{ exit = $preview.Code; result = $preview.Result }) "candidate release-preview on $(Join-Path $candidateFull '.venv\Scripts\python.exe')"
        if ($preview.Code -eq 3) {
            Stop-Refused "the candidate's release-preview refused: $($preview.Result['refused']): $($preview.Result['detail']); nothing was stopped"
        }
        $counts = $preview.Result['counts']
        if ($counts -isnot [System.Collections.IDictionary]) { throw "the candidate's release-preview answered no counts" }
        if ($preview.Code -eq 1) {
            Stop-Refused "the candidate's release-preview blocks this release ($($counts['BLOCK']) BLOCK line(s) above); nothing was stopped"
        }
        Set-Phase 'PREVIEWED'
        Write-Host "[PREVIEWED] $($counts['WARN']) WARN, $($counts['INFO']) INFO, no BLOCK; changes expected: $($preview.Result['changes_expected'])"

        # The candidate's own fence probes, before anything is stopped: a
        # release whose code cannot answer them would leave switch-back no
        # probe to run after a failed attempt (F191-10). The printed line shows
        # keys and counts only; the receipt keeps the full binding.
        $probes = Read-CandidateProbes
        Add-Observation $BINDING_WHAT $probes "fence probes on $candidateFull"
        Save-Receipt
        Write-Host "[probes] releases\$Tag answers its fence probes: $($probes.services.Count) service port(s) ($($probes.services.Keys -join ', ')), the lifecycle lock, $($probes.stores.Count) store(s) ($($probes.stores.Keys -join ', ')) with $($SIDECARS.Count) sidecar(s) each; port observation made (by the $($probes.port_observation))"
        Write-Host '[probes] listeners and the lifecycle lock are production''s and not judged here; an early warning, not a proof that this code still runs after the cut-over'
        # Switch-back's emergency proof, exercised once against this binding
        # and the future target (the outgoing release, read on its own
        # interpreter): it must run to an answer; what it sees of a running
        # production is not judged.
        try {
            [void](Read-ReleaseManifest $script:OutgoingFull -OwnInterpreter)
            $exercise = Get-EmergencyObservation $probes $candidateFull (Join-Path $script:ProdFull 'current')
        } catch {
            Stop-Refused "the emergency proof cannot run before the stop: $($_.Exception.Message); nothing was stopped"
        }
        $lockClass = switch -Wildcard ($exercise.Lock) {
            'absent' { 'absent' } 'holder pid * gone' { 'holder gone' } 'held by live pid *' { 'held' } default { 'unreadable' }
        }
        Add-Observation 'emergency proof exercise' ([ordered]@{
            listeners = @($exercise.Listeners).Count; lock = $lockClass
            processes = @($exercise.Processes).Count; not_free = @($exercise.Held).Count
        }) "release-common emergency proof on $candidateFull and $($script:OutgoingFull)"
        Save-Receipt
        # F191-11 for the candidate, while production still runs: a release
        # an earlier attempt proved failed, or one a receipt that cannot be
        # read leaves unjudgeable, ends here (this attempt's own receipt is
        # no verdict yet).
        $guard = Get-CutoverTargetProblem $script:ProdFull $Tag -ExcludeAttempt $script:Receipt.attempt_id
        if ($guard) { Stop-Refused "$guard; nothing was stopped" }
        Write-Host "[probes] the emergency proof runs: the outgoing release's own manifest reader answered; $(@($exercise.Listeners).Count) listener(s) on bound ports, lifecycle lock $lockClass, $(@($exercise.Processes).Count) process(es) of the release or current, $(@($exercise.Held).Count) store file(s) not free; not judged before the stop"

        # A capable candidate: where the outgoing stores lie, and a generation
        # of this id an earlier attempt left (named here, removed at BUILD).
        $staleText = ''
        if ($script:Capable) {
            $script:OutgoingLayout = Get-OutgoingLayout $confirmed
            $script:StaleGeneration = Get-StaleCandidateGeneration $script:OutgoingLayout.StateRoot
            if ($script:StaleGeneration) {
                Write-Host "    stale      $($script:StaleGeneration.Path) ($($script:StaleGeneration.State), left by an earlier attempt; removed before the build)"
                $staleText = ", removing the stale store generation $($script:StaleGeneration.Path) ($($script:StaleGeneration.State))"
            }
            # A pre-generation outgoing release and a base.json: stale (a
            # pre-generation tool returned onto the base). FREEZE replaces it.
            $baseRecord = Get-FreezeRecordPath $script:ProdFull $BASE_GENERATION
            if ($script:OutgoingLayout.Generation -ceq $BASE_GENERATION -and (Test-Path -LiteralPath $baseRecord -PathType Leaf)) {
                $script:StaleBaseRecord = $baseRecord
                Write-Host "    stale      $baseRecord (a freeze record a pre-generation return left behind; FREEZE replaces it)"
                $staleText += ", replacing the stale base freeze record $baseRecord"
            }
            # What the release retires after a proven start (BL-195): this one
            # confirmation covers it; there is no second prompt.
            $script:Retirement = Get-RetirementPlan $script:ProdFull $script:OutgoingLayout.StateRoot $Tag $script:CurrentId $script:Receipt.attempt_id
            foreach ($item in $script:Retirement) { Write-Host "    retire     $(Format-RetireItem $item)" }
            if (@($script:Retirement).Count -gt 0) {
                $staleText += ", and retiring the $(@($script:Retirement).Count) item(s) listed under retire once releases\$Tag has started and proven its identity"
            } else {
                Write-Host '    retire     (nothing: no release tree, store generation or base store is retired by this release)'
            }
        }

        # == leg 2: confirmation, window, quiescence, snapshots ======================
        Assert-ReceiptWritten 'the confirmation is not asked; nothing was stopped, snapshotted or re-pointed'
        $token = if ($prune.Count -gt 0) { "$Tag prune" } else { $Tag }
        $answer = Read-Answer "[confirm] type '$token' to stop production at $($script:ProdFull) and snapshot its databases$(if ($prune.Count -gt 0) { ', deleting the restore points listed under prunes' })$staleText (anything else cancels): "
        if ($answer -cne $token) {
            exit (Complete-Attempt 'CANCELLED' "not confirmed with '$token'; nothing was stopped, snapshotted, pruned or re-pointed")
        }
        $script:Receipt.confirmed_at = Get-UtcStamp
        Add-Observation 'PL confirmation' $token 'typed at the console'
        Set-Phase 'CONFIRMED'
        $lock = Enter-ReleaseLock $script:ProdFull 'release' $Tag $script:Receipt.attempt_id
        Write-Host "[window] release lock $($lock.Path)"
        Write-Host '[window] close Claude Desktop and every other MCP client of this production now'
        $script:WindowOpened = $true

        for ($check = 1; ; $check++) {
            $writers = @(Get-RunningWriters $script:ProdFull)
            if ($writers.Count -eq 0) { break }
            foreach ($writer in $writers) {
                $shown = if ($writer.CommandLine) { $writer.CommandLine } else { '(command line unreadable: cannot be cleared)' }
                Write-Host "[window] still running: $($writer.Kind) $($writer.Name) pid $($writer.Pid): $shown"
                if ($writer.Kind -eq 'tunnel') { Write-Host "[window]   to end it yourself: taskkill /PID $($writer.Pid) /T /F" }
                if ($check -eq 1) { $script:Closed.Add("$($writer.Kind) $($writer.Name): $shown") }
            }
            Add-Observation 'writers at the window' @($writers | ForEach-Object { "$($_.Kind) $($_.Name) pid $($_.Pid)" }) 'process table (Win32_Process)'
            if ($check -ge $WRITER_CHECKS) {
                Stop-Refused "BLOCKED: writers of this ProdRoot are still running or cannot be cleared after $WRITER_CHECKS checks; this tool never ends a process; nothing was stopped"
            }
            $reply = Read-Answer "[window] end them yourself, then press Enter to check again, or type 'abort': "
            if ($null -eq $reply -or $reply -ieq 'abort') {
                exit (Complete-Attempt 'CANCELLED' 'aborted at the writer check; nothing was stopped, snapshotted or re-pointed')
            }
        }
        Write-Host '[window] no tunnel, MCP adapter or uninspectable python of this host blocks'

        $forwarder = Join-Path $script:ProdFull 'gepetto.cmd'
        Write-Host "[stop] `"$forwarder`" stop"
        $script:StopState = 'ATTEMPTED'
        Set-LastCommand "`"$forwarder`" stop" $script:OutgoingFull $null
        Set-Phase 'STOP_ISSUED'
        # The outgoing root as cwd: a release older than the wrappers' -P runs
        # `python -m` with the cwd ahead of its PYTHONPATH.
        Push-Location -LiteralPath $script:OutgoingFull
        try {
            & $forwarder stop
            $stopCode = $LASTEXITCODE
        } finally {
            Pop-Location
        }
        Set-LastCommand "`"$forwarder`" stop" $script:OutgoingFull $stopCode
        # STOP exit 3 is ISOLATED_NOT_STOPPED: the five services
        # stopped, the Observer did not. Named, and never past this point.
        if ($stopCode -eq 3) {
            throw ("MainHost stop returned exit 3: the Observer was not stopped (MainHost stopped the other services only); " +
                "nothing was snapshotted or switched -- close the Observer's pane, then run the release again" +
                $(if ($script:Capable) { "; a rerun of $Tag needs the candidate tree $($script:CandidateFull) removed first" } else { '' }))
        }
        if ($stopCode -ne 0) { throw "MainHost stop returned exit $stopCode" }
        $services = Read-OutgoingJson 'the port/lock proof' $SERVICES_SNIPPET @()
        Add-Observation 'services after the stop' $services "bootstrap port/lock probes on $($script:OutgoingFull)"
        $problem = Get-ServicesProblem $services
        if ($problem) { throw "after the stop: $problem" }
        $script:StopState = 'STOPPED'
        Set-Phase 'STOPPED'
        Write-Host "[stop] services stopped (ports $($services.ports -join ', '); lock $($services.lock))"

        # The binding proof, fresh, immediately before the snapshots: nothing
        # may have started since the window (no prompt, no retry), and no file
        # may be held.
        $late = @(Get-RunningWriters $script:ProdFull)
        if ($late.Count -gt 0) {
            throw "BLOCKED: a writer appeared after the stop: $(($late | ForEach-Object { "$($_.Kind) $($_.Name) pid $($_.Pid)" }) -join '; '); no snapshot was taken"
        }
        $problems = @(Get-HolderProblems $confirmed)
        if ($problems.Count -gt 0) { throw "BLOCKED: not provably free: $($problems -join '; '); no snapshot was taken" }
        Write-Host "[quiet] every file of $(@($confirmed.Keys) -join ', ') opens exclusively; no sidecar is held"

        # Every write since the confirmation (STOP_ISSUED, STOPPED) must have
        # landed before a restore point is made or pruned.
        Assert-ReceiptWritten 'no snapshot was taken, nothing was pruned or re-pointed'
        $made = "^(?<name>\S+): snapshot -> (?<path>.+) \(v\d+, restore-eligible\)$"
        $done = [System.Collections.Generic.HashSet[string]]::new()
        foreach ($name in $confirmed.Keys) {
            # Retention may only delete what the PL confirmed: re-read before every snapshot.
            $now = Read-OutgoingJson 'the snapshot retention re-check' $STORES_SNIPPET @()
            foreach ($other in $confirmed.Keys) {
                if ($done.Contains($other)) { continue }
                $was = @($confirmed[$other].prune) -join ','
                $is = if ($now.ContainsKey($other)) { @($now[$other].prune) -join ',' } else { '(gone)' }
                if ($was -cne $is) {
                    throw "retention of $other changed since the confirmation ([$was] -> [$is]); no further snapshot or deletion"
                }
            }
            $run = Invoke-OutgoingPython $CLI_SNIPPET @('snapshot', '--db', $name)
            $lines = @($run.Lines | Where-Object { $_ -match $made -and $Matches['name'] -ceq $name })
            if ($run.Code -ne 0 -or $lines.Count -ne 1) { throw "snapshot of $name failed (exit $($run.Code)); no later step runs" }
            [void]($lines[0] -match $made)
            $path = $Matches['path']
            $verified = Read-OutgoingJson "the verification of $path" $VERIFY_SNIPPET @($path)
            if ($verified.integrity -cne 'ok') { throw "snapshot $path failed integrity_check: $($verified.integrity)" }
            if ($script:Capable) {
                # A capable candidate keeps the snapshot where the producer
                # wrote it: the frozen generation holds it as it is.
                [void]$done.Add($name)
                $script:Taken.Add("${name}: $path (integrity ok, $($verified.bytes) bytes, sha256 $($verified.sha256))")
                $script:Receipt.snapshots.Add([ordered]@{
                    db = $name; path = $path; integrity = $verified.integrity; bytes = $verified.bytes; sha256 = $verified.sha256
                    source = "persistence snapshot + PRAGMA integrity_check on $($script:OutgoingFull)"; at = (Get-UtcStamp)
                })
                Save-Receipt
                Write-Host "[snapshot] $($script:Taken[-1])"
                continue
            }
            # The verified snapshot leaves the manual pool, so no later manual
            # snapshot's retention can delete it. The rename never overwrites;
            # only the renamed file, proven again, goes into the receipt.
            $point = Get-RestorePointPath $path $script:Receipt.attempt_id
            $beside = @('-wal', '-shm', '-journal' | ForEach-Object { "$path$_" } | Where-Object { Test-Path -LiteralPath $_ })
            if ($beside.Count -gt 0) {
                throw "the snapshot $path has sidecars ($($beside -join ', ')); it stays in the manual pool and is not recorded; no later step runs"
            }
            if (Test-Path -LiteralPath $point) {
                throw "the restore point $point already exists; nothing was overwritten, $path stays in the manual pool and is not recorded; no later step runs"
            }
            try { [System.IO.File]::Move($path, $point, $false) } catch {
                throw "the snapshot $path could not leave the manual pool ($($_.Exception.Message)); it is not recorded; no later step runs"
            }
            $kept = try { Read-OutgoingJson "the verification of $point" $VERIFY_SNIPPET @($point) } catch {
                throw "the restore point $point was renamed but could not be verified ($($_.Exception.Message)); it is not recorded; no later step runs"
            }
            if ($kept.integrity -cne 'ok' -or $kept.sha256 -cne $verified.sha256) {
                throw "the restore point $point does not match the snapshot it was renamed from; it is not recorded; no later step runs"
            }
            [void]$done.Add($name)
            $script:Taken.Add("${name}: $point (integrity ok, $($kept.bytes) bytes, sha256 $($kept.sha256))")
            $script:Receipt.snapshots.Add([ordered]@{
                db = $name; path = $point; integrity = $kept.integrity; bytes = $kept.bytes; sha256 = $kept.sha256
                source = "persistence snapshot + PRAGMA integrity_check on $($script:OutgoingFull); renamed out of the manual pool"; at = (Get-UtcStamp)
            })
            Save-Receipt
            Write-Host "[snapshot] $($script:Taken[-1])"
        }

        Set-Phase 'SNAPSHOTTED'
        Write-Host "[SNAPSHOTTED] tag=$Tag commit=$Commit"
        # FREEZE (capable candidate only): from here the outgoing generation
        # is frozen and held read-only; this flow opens no outgoing store with
        # SQLite until it ends.
        if ($script:Capable) { Enter-OutgoingFreeze $confirmed }

        # == the final rehearsal and the PL approvals, before the cut-over =========
        # The candidate's release-rehearse reads the receipt's snapshots as
        # files and works on copies in a scratch directory outside the ProdRoot
        # and the state root, which is removed afterwards. Only what it returns
        # is written, and only by this flow.
        $unchanged = "production is stopped on the unchanged release releases\$($script:CurrentId); nothing was switched"
        # The receipt file is what the rehearsal, the receipt check and the
        # migration's admission read: one that could not be written ends the
        # attempt here (the rehearsal refuses it), before the cut-over.
        $receiptPath = Join-Path (Join-Path $script:ProdFull $RECEIPT_DIR) "$($script:Receipt.attempt_id).json"
        $scratch = Get-RehearsalScratch $confirmed 'rehearse'
        try {
            $rehearsal = Invoke-CandidateCommand 'rehearse' @('release-rehearse', '--receipt', $receiptPath,
                '--outgoing-root', $script:OutgoingFull, '--scratch-dir', $scratch, '--instance-dir', $script:InstanceDir)
        } finally {
            Remove-Scratch $scratch
        }
        # Keys by index: a refusal's result carries no verdict, and StrictMode
        # turns a missing key read by property into an error.
        $verdict = $rehearsal.Result['verdict']
        $approvals = @($rehearsal.Result['approvals'] | Where-Object { $null -ne $_ })
        Add-Observation 'final rehearsal' ([ordered]@{ exit = $rehearsal.Code; verdict = $verdict; refused = $rehearsal.Result['refused']; approvals = $approvals.Count }) "candidate release-rehearse on $(Join-Path $candidateFull '.venv\Scripts\python.exe')"
        if ($rehearsal.Code -eq 3) {
            $script:Diagnosis = "the candidate's release-rehearse refused: $($rehearsal.Result['refused']): $($rehearsal.Result['detail'])"
            exit (Complete-Attempt 'FAILED_AFTER_STOP' "the final rehearsal of releases\$Tag was refused; $unchanged")
        }
        if ($rehearsal.Code -eq 1) {
            $script:Diagnosis = "the final rehearsal blocks releases\${Tag}: verdict $verdict (the BLOCK record lines above)"
            exit (Complete-Attempt 'FAILED_AFTER_STOP' "the final rehearsal of releases\$Tag blocks; $unchanged")
        }
        if ($verdict -ceq 'NO-CHANGE') {
            Write-Host '[REHEARSED] NO-CHANGE: nothing to rehearse; rehearsals stay empty'
        } elseif ($verdict -cin 'PASS', 'APPROVAL_REQUIRED') {
            if (($verdict -ceq 'APPROVAL_REQUIRED') -ne ($approvals.Count -gt 0)) {
                throw "the final rehearsal answered $verdict with $($approvals.Count) approval(s)"
            }
            # Each approval is one y/n question; `y` or `yes` (any case)
            # approves, anything else declines (an empty line and end of input
            # included). Nothing is written before the last one is approved.
            $accepted = [System.Collections.Generic.List[object]]::new()
            for ($index = 0; $index -lt $approvals.Count; $index++) {
                $approval = $approvals[$index]
                $number = "$($index + 1)/$($approvals.Count)"
                Write-Host "[approval $number] $($approval.kind) $($approval.db)"
                foreach ($line in @($approval.text)) { Write-Host "    $line" }
                $reply = Read-Answer "[approval $number] approve this $($approval.kind) for $($approval.db)? y/yes approves, anything else declines: "
                $answer = if ($null -ne $reply -and $reply -in 'y', 'yes') { 'y' } else { 'declined' }
                Add-Observation "PL approval $number" ([ordered]@{ kind = $approval.kind; db = $approval.db; answer = $answer }) 'typed at the console'
                if ($answer -cne 'y') {
                    exit (Complete-Attempt 'CANCELLED' "approval $number ($($approval.kind) $($approval.db)) declined; no approval written, $unchanged")
                }
                $accepted.Add($approval.entry)
            }
            foreach ($entry in $accepted) { $script:Receipt.approvals.Add($entry) }
            foreach ($item in @($rehearsal.Result['rehearsals'] | Where-Object { $null -ne $_ })) { $script:Receipt.rehearsals.Add($item) }
            Write-Host "[REHEARSED] $verdict`: $($script:Receipt.rehearsals.Count) record(s) and $($accepted.Count) approval(s) in the receipt"
        } else {
            throw "the final rehearsal answered an unknown verdict '$verdict'"
        }
        Set-Phase 'REHEARSED'

        # The receipt check: the candidate reads the receipt file just written
        # against the rehearsal's own result line. A value this flow's JSON
        # round trip changed would otherwise surface only in the admission,
        # after the cut-over.
        $scratch = Get-RehearsalScratch $confirmed 'check'
        try {
            $returned = Join-Path $scratch 'rehearsal-result.json'
            Write-DurableFile $returned ($rehearsal.Raw + "`n")
            $check = Invoke-CandidateCommand 'receipt check' @('release-receipt-check', '--receipt', $receiptPath,
                                                               '--rehearsal-result', $returned)
        } finally {
            Remove-Scratch $scratch
        }
        Add-Observation 'receipt check' ([ordered]@{ exit = $check.Code; ok = $check.Result['ok']; mismatches = $check.Result['mismatches']; refused = $check.Result['refused'] }) "candidate release-receipt-check on $(Join-Path $candidateFull '.venv\Scripts\python.exe')"
        if ($check.Code -ne 0) {
            $what = if ($check.Code -eq 3) { "refused: $($check.Result['refused']): $($check.Result['detail'])" } else { "found: $(@($check.Result['mismatches']) -join '; ')" }
            $script:Diagnosis = "the receipt check of releases\$Tag $what"
            exit (Complete-Attempt 'FAILED_AFTER_STOP' "the receipt does not carry what the final rehearsal returned; $unchanged")
        }
        if ($script:Capable) {
            $fault = Invoke-CandidateBuild $lock.Token
            if ($fault) {
                $script:Diagnosis = $fault
                exit (Complete-Attempt 'FAILED_AFTER_STOP' "the store generation of releases\$Tag was not built and proven; $unchanged")
            }
        }

        # == leg 3: the cut-over ===================================================
        # Every write of this stretch (each snapshot, SNAPSHOTTED, the
        # rehearsal's records and approvals, REHEARSED) must have landed.
        Assert-ReceiptWritten 'nothing was switched'
        # The candidate's own activate is the only junction writer; it runs the
        # shared fence under the lock this flow hands it, by absolute path and
        # with the candidate as cwd (the pointer it moves is under `current`).
        $activate = Join-Path $candidateFull 'tools\release\activate.ps1'
        Write-Host "[cutover] $activate -Tag $Tag -Commit $Commit"
        $pwsh = [System.Diagnostics.Process]::GetCurrentProcess().MainModule.FileName
        Set-LastCommand "$activate -Tag $Tag -Commit $Commit -ProdRoot $($script:ProdFull)" $candidateFull $null
        Save-Receipt
        # The frozen generation's handles end immediately before the cut-over
        # call; from it on, the end handling is the cut-over's.
        Exit-GenerationFreeze
        $script:CutoverCalled = $true
        Push-Location -LiteralPath $candidateFull
        try {
            & $pwsh -NoProfile -NonInteractive -File $activate -Tag $Tag -Commit $Commit -ProdRoot $script:ProdFull -ReleaseLock $lock.Token
            $activated = $LASTEXITCODE
        } finally {
            Pop-Location
        }
        Set-LastCommand "$activate -Tag $Tag -Commit $Commit -ProdRoot $($script:ProdFull)" $candidateFull $activated
        if ($activated -ne $EXIT_OK) { throw "the candidate's activate.ps1 returned exit $activated" }
        $current = Get-ReleaseJunction $script:ProdFull 'current'
        $previous = Get-ReleaseJunction $script:ProdFull 'previous'
        $journal = Read-Journal $script:ProdFull
        $recorded = if ($journal) { "$($journal.op) -> $($journal.target) (old current $($journal.old_current)) at step $($journal.step)" } else { 'none' }
        if ($current -cne $Tag -or $previous -cne $script:CurrentId -or $null -eq $journal -or $journal.op -cne 'activate' -or
                $journal.target -cne $Tag -or $journal.old_current -cne $script:CurrentId -or $journal.step -cne 'done') {
            throw "the cut-over is not proven: current $(Format-Pointer $current), previous $(Format-Pointer $previous), journal $recorded"
        }
        $services = Read-OutgoingJson 'the port/lock proof after the cut-over' $SERVICES_SNIPPET @()
        Add-Observation 'services after the cut-over' $services "bootstrap port/lock probes on $($script:OutgoingFull)"
        $problem = Get-ServicesProblem $services
        if ($problem) { throw "after the cut-over: $problem" }
        Set-Phase 'SWITCHED'
        Write-Host "[SWITCHED] current -> releases\$Tag; previous -> releases\$($script:CurrentId); journal done"

        if ($script:Capable) {
            # Its stores were built and migrated in its own generation before
            # the cut-over: release-migrate is not run (it refuses a capable tree).
            Write-Host "[migrate] not run: releases\$Tag migrated its own store generation in the build"
        } else {
        # == the migration: the new release's release-migrate, once ================
        # One authorization (lock, receipt, rehearsal records, live re-checks)
        # for its migrations, Governance ADDs and Registry ADDs; the first
        # failure stops it. Its admission requires this pwsh, the lock holder,
        # as its parent: the base interpreter runs as a direct child (-Direct).
        $migrate = "$(Join-Path $candidateFull '.venv\Scripts\python.exe') -m Gepetto.persistence release-migrate --release-lock <the flow's lock token>"
        Set-LastCommand $migrate $candidateFull $null
        Set-Phase 'MIGRATING'
        # Admission reads the phase from disk and would accept a SWITCHED that
        # is still there: unless SWITCHED and MIGRATING were both written,
        # release-migrate is not started.
        if ($script:ReceiptFailed) {
            $script:ReceiptHalt = 'BEFORE_MIGRATE'
            $script:Diagnosis = "the receipt could not be written at SWITCHED or MIGRATING; release-migrate was not started"
            [Console]::Error.WriteLine("release: FAILED: the receipt of releases\$Tag could not be written after the cut-over; release-migrate was not started, nothing is started, retried, restored or switched back")
            exit (Complete-Attempt 'FAILED_AFTER_STOP' "the receipt could not be written after the cut-over; current is the new release, release-migrate was not started, no store was changed")
        }
        $script:MigrationFailed = $true  # until it returns 0: any end from here is the migration's
        Write-Host "[migrate] $migrate"
        $run = Invoke-RootPython $candidateFull $script:InstanceDir $CLI_SNIPPET @('release-migrate', '--release-lock', $lock.Token) -Direct -MergeErrors
        $migrated = @($run.Lines)
        foreach ($line in $migrated) { Write-Host "    | $line" }
        Set-LastCommand $migrate $candidateFull $run.Code
        $evidence = Get-MigrationEvidence $migrated $run.Code @($script:Receipt.snapshots | ForEach-Object { $_.db })
        $script:Receipt.migration = [ordered]@{
            exit = $run.Code; lines = $migrated
            pre_migration_snapshots = @($migrated | ForEach-Object { if ($_ -match $PRE_MIGRATION_LINE) { [ordered]@{ db = $Matches['db']; path = $Matches['path'] } } })
            roles = $evidence.roles; store_state = $evidence.store_state
            source = "exit code and output of the candidate's release-migrate"; at = (Get-UtcStamp)
        }
        if ($run.Code -ne 0) {
            $refused = @($migrated | Where-Object { $_ -match $MIGRATE_REFUSED_LINE })
            $script:Diagnosis = if ($refused.Count -gt 0) { "release-migrate refused before writing any store: $($refused[0])" } else { "release-migrate failed (exit $($run.Code)); see the migration lines" }
            [Console]::Error.WriteLine("release: FAILED: release-migrate of releases\$Tag returned exit $($run.Code); nothing is started, retried, restored or switched back")
            exit (Complete-Attempt 'FAILED_AFTER_STOP' "release-migrate of releases\$Tag failed (exit $($run.Code)); current is the new release, it was not started")
        }
        $script:MigrationFailed = $false
        Set-Phase 'MIGRATED'
        if ($script:ReceiptFailed) {
            # The stores are at the new release's state; what is missing is
            # the record of it. The start is the operator's, after reading.
            $script:ReceiptHalt = 'AFTER_MIGRATE'
            $script:Diagnosis = "release-migrate returned 0, but the receipt could not be written afterwards"
            [Console]::Error.WriteLine("release: FAILED: the receipt of releases\$Tag could not be written after release-migrate; the release is not started")
            exit (Complete-Attempt 'FAILED_AFTER_STOP' "release-migrate of releases\$Tag succeeded, but the receipt could not be written; the release was not started")
        }
        Write-Host "[MIGRATED] release-migrate exit 0"
        }

        # == leg 4: start once, verify once ========================================
        # The start's own verdict is the evidence for the services (preflight,
        # reconcile, startup evidence); only the identity is asked afterwards.
        $command = "`"$forwarder`" start --release"
        Write-Host "[start] $command   (cwd $candidateFull)"
        Set-LastCommand $command $candidateFull $null
        Save-Receipt
        $script:StopState = 'START_ISSUED'
        Push-Location -LiteralPath $candidateFull
        try {
            $output = @(& $forwarder start --release 2>&1 | ForEach-Object { $line = "$_"; Write-Host "    | $line"; $line })
            $startCode = $LASTEXITCODE
        } finally {
            Pop-Location
        }
        Set-LastCommand $command $candidateFull $startCode
        $verdict = if ($START_VERDICTS.ContainsKey($startCode)) { $START_VERDICTS[$startCode] } else { "FAILED (exit $startCode)" }
        $script:StopState = if ($START_VERDICTS.ContainsKey($startCode)) { $verdict } else { 'START_FAILED' }
        $text = $output -join "`n"
        $script:Refused = @([regex]::Matches($text, $REFUSED_LINE) | ForEach-Object { "$($_.Groups['db'].Value) | REFUSED | $($_.Groups['what'].Value)" } | Select-Object -Unique)
        $script:Recovery = @([regex]::Matches($text, $RECOVERY_COMMAND) | ForEach-Object { $_.Value } | Select-Object -Unique)
        $script:Receipt.start = [ordered]@{
            exit = $startCode; verdict = $verdict; refused = $script:Refused; recovery = $script:Recovery
            source = "exit code and output of $command"; at = (Get-UtcStamp)
        }
        Set-Phase 'STARTED'
        if (-not $START_VERDICTS.ContainsKey($startCode)) {
            $why = if ($script:Refused.Count -gt 0) { "a planned restore was refused: $($script:Refused -join '; ')" } else { 'see its output above' }
            $script:Diagnosis = "start --release exited $startCode, expected 0 (READY) or 3 (DEGRADED_USABLE): $why"
            [Console]::Error.WriteLine("release: FAILED: start --release returned exit $startCode ($why); nothing is restarted, retried, restored or switched back")
            exit (Complete-Attempt 'FAILED_AFTER_STOP' "start --release of releases\$Tag failed (exit $startCode); current is the new release, its services did not start")
        }

        # No answer is an incomplete proof; an answer naming another release,
        # or production=False, is a wrong production and fails.
        $source = "candidate state_root on $(Join-Path $candidateFull '.venv\Scripts\python.exe')"
        $expected = "$Tag @ $Commit, production=True"
        $answer = Get-ProductionAnswer
        $problem = $null
        if ($answer.ContainsKey('unanswered')) {
            $problem = "no identity answer: $($answer.unanswered)"
            $script:Diagnosis = "expected $expected; answered nothing ($($answer.unanswered))"
        } elseif ($answer.tag -cne $Tag -or $answer.commit -cne $Commit -or $answer.production -ne $true) {
            $problem = "the identity answers $($answer.tag) @ $($answer.commit), production=$($answer.production)"
            $script:Diagnosis = "expected $expected; answered $($answer.tag) @ $($answer.commit), production=$($answer.production) (root $($answer.root), state root $($answer.state_root))"
        }
        $script:IdentityProven = $null -eq $problem
        $script:Receipt.identity = [ordered]@{ answer = $answer; proven = $script:IdentityProven; problem = $problem; source = $source; at = (Get-UtcStamp) }
        if ($script:IdentityProven) {
            Set-Phase 'VERIFIED'
            Write-Host "[verify] release | OK | tag=$Tag | commit=$Commit | production=True"
            if ($script:Capable) { Invoke-FlowRetirement $lock.Token $verdict }
        } else {
            Save-Receipt
            Write-Host "[verify] NOT proven: $problem"
        }
        if ($answer.ContainsKey('unanswered')) {
            exit (Complete-Attempt 'INCOMPLETE' "releases\$Tag is current and started (MainHost $verdict); $problem")
        }
        if ($problem) {
            [Console]::Error.WriteLine("release: FAILED: $problem, expected $expected; nothing is restarted, retried, restored or switched back")
            exit (Complete-Attempt 'FAILED_AFTER_STOP' "releases\$Tag is current and started (MainHost $verdict), but $problem")
        }
        if ($verdict -eq 'READY') {
            exit (Complete-Attempt 'PASS' "releases\$Tag is current, READY and production=True")
        }
        exit (Complete-Attempt 'DEGRADED' "releases\$Tag is current, production=True; MainHost $verdict")
    } catch {
        $afterStop = $script:StopState -ne 'NOT_RUN'
        $refused = Test-Refused $_
        if (-not $afterStop -and $refused) {
            [Console]::Error.WriteLine("release: refused: $($_.Exception.Message)")
        } else {
            [Console]::Error.WriteLine("release: FAILED: $($_.Exception.Message)")
        }
        $terminal = if ($afterStop) { 'FAILED_AFTER_STOP' } elseif ($refused) { 'BLOCKED' } else { 'FAILED' }
        if ($script:ProdFull) { exit (Complete-Attempt $terminal $_.Exception.Message) }
        exit $(if ($refused) { $EXIT_REFUSED } else { $EXIT_FAILED })
    } finally {
        Exit-GenerationFreeze
        if ($lock) { Remove-Item -LiteralPath $lock.Path -Force -ErrorAction SilentlyContinue }
    }
}

if ($MyInvocation.InvocationName -ne '.') { Invoke-ReleaseFlow }
