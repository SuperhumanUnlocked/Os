<#
.SYNOPSIS
    The candidate's release flow: runs from the sealed
    <ProdRoot>\releases\<tag>\tools\release\ by absolute path, started by the
    outgoing release's release-prepare.ps1 with absolute -Candidate/-Outgoing.

.DESCRIPTION
    Leg 1 PREPARED: binding, manifest, forwarder pin, candidate production=False,
    the snapshot retention each DB will apply.
    Leg 2 SNAPSHOTTED: typed PL confirmation, release lock, writer check (listed,
    never killed), MainHost stop through the forwarder, port/lock proof, holder
    proof, one verified snapshot per DbSpec.
    Leg 3 SWITCHED: the candidate's own activate.ps1 (the one junction writer,
    behind the shared fence, holding the handed-over lock), then current =
    candidate, previous = outgoing, journal done, services still stopped.
    Leg 4: `<ProdRoot>\gepetto.cmd start --release` once, the candidate as cwd
    (its exit is the MainHost verdict: a planned restore stops it, it never
    runs unattended), then the candidate's own state_root once more:
    production=True for the expected tag @ commit. Nothing else is measured.

    Fail-closed: whatever cannot be proven -- a process whose command line is
    unreadable, a file that cannot be opened exclusively for any reason but a
    sharing/lock violation, a retention that moved after confirmation --
    blocks. Productive data is touched only by the OUTGOING release's code on
    its own interpreter until the cut-over; the candidate reads its own
    manifest. Nothing is restarted, retried, restored or switched back.

    Every end prints the services state, the pointers as they are and the
    commands true for them. Outcome and exit: PASS 0 (READY, identity proven,
    receipt written) · DEGRADED 3 (DEGRADED_USABLE with the identity proven,
    or a receipt write failed) · INCOMPLETE 3 (started, the identity
    unanswerable) · FAILED 1 before the stop · FAILED_AFTER_STOP 1 (every
    failure once the stop was issued: a failed start, an identity naming
    another tag or commit, production=False) · BLOCKED / CANCELLED 2, nothing
    changed. Clients closed for the window are told to reconnect after PASS
    or DEGRADED, or when the stop never ran (the old release still serves);
    never once a stop was issued and the identity is unproven.

    RECEIPT <ProdRoot>\release-ops\<attempt-id>.json, outside releases\ and
    the state root: rewritten atomically after each transition from the moment
    leg 1 has bound this flow to the ProdRoot. A failed write is reported and
    the outcome can no longer be PASS.

    Dot-sourced (`. release-flow.ps1 <args>`) it only defines its functions;
    `Invoke-ReleaseFlow` then runs it. Test seams for what a fixture cannot
    produce on demand: a `Get-CimInstance` function shadowing the cmdlet
    (process tables) and `Get-ProductionAnswer` (identity answers).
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
$RECEIPT_DIR = 'release-ops'
# What the start's output carries for a refused store: the persistence
# report line, possibly joined into the campaign detail with ' | '.
$REFUSED_LINE = '(?<db>[A-Za-z0-9_.-]+) \| REFUSED \| (?<what>[^|]*[^|\s])'
$RECOVERY_COMMAND = 'python -m Gepetto\.persistence recover --db [A-Za-z0-9_.-]+'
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

# `python -m <persistence> snapshot --db <name>` under -I: the outgoing root,
# never the cwd, must be first on sys.path.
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
        Write-DurableFile $path (($script:Receipt | ConvertTo-Json -Depth 8) + "`n") -Replace
    } catch {
        $script:ReceiptFailed = $true
        [Console]::Error.WriteLine("release: WARNING: the receipt $path was not written ($($_.Exception.Message))")
    }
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
    $forwarder = "`"$(Join-Path $script:ProdFull 'gepetto.cmd')`""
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
        Write-Host "    restart    $forwarder start   (current is unchanged: releases\$($script:CurrentId))"
        $actions.Add("$forwarder start")
        return , $actions
    }
    Write-Host "    current    $(Format-Pointer $current)"
    Write-Host "    previous   $(Format-Pointer $previous)"
    $tools = Join-Path $script:CandidateFull 'tools\release'
    $root = "-ProdRoot `"$($script:ProdFull)`""
    if ($current -ceq $Tag -and $previous -ceq $script:CurrentId -and $null -ne $journal -and $journal.step -ceq 'done') {
        $started = $state -in 'READY', 'DEGRADED_USABLE'
        if ($started -and $script:IdentityProven) { return , $actions }
        $back = "pwsh -NoProfile -File `"$(Join-Path $tools 'switch-back.ps1')`" $root"
        if ($started) {
            # Running but unproven: switch-back's fence needs the services stopped.
            Write-Host "    stop       $forwarder stop   (before switching back; nothing reconnects to an unproven release)"
            $actions.Add("$forwarder stop")
            $actions.Add("then switch back: $back")
        } else {
            $label = if ($state -eq 'STOPPED') { 'start    ' } else { 'start again' }
            Write-Host "    $label  $forwarder start --release   (starts the NEW release releases\$Tag)"
            $actions.Add("$forwarder start --release")
            $actions.Add("or switch back: $back")
        }
        Write-Host "    back       $back   (current -> releases\$($script:CurrentId); re-points only, the stores stay as they are)"
        Write-Host "    runbook    $(Join-Path $tools 'README.md')   (release: the host entry; nothing is retried automatically)"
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
    $script:ProdFull = $null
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
        $attempt = "$([DateTime]::UtcNow.ToString("yyyyMMdd'T'HHmmss'Z'", [System.Globalization.CultureInfo]::InvariantCulture))-$Tag-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
        $script:Receipt = [ordered]@{
            attempt_id = $attempt; tag = $Tag; commit = $Commit; prod_root = $script:ProdFull
            candidate = $candidateFull; outgoing = $script:OutgoingFull; started_at = (Get-UtcStamp)
            confirmed_at = $null; phase = 'BOUND'; terminal = $null
            current = $null; previous = $null; last_command = $null
            snapshots = [System.Collections.Generic.List[object]]::new()
            start = $null; identity = $null; manual_actions = @()
            observations = [System.Collections.Generic.List[object]]::new()
        }
        Save-Receipt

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

        # == leg 2: confirmation, window, quiescence, snapshots ======================
        $token = if ($prune.Count -gt 0) { "$Tag prune" } else { $Tag }
        $answer = Read-Answer "[confirm] type '$token' to stop production at $($script:ProdFull) and snapshot its databases$(if ($prune.Count -gt 0) { ', deleting the restore points listed under prunes' }) (anything else cancels): "
        if ($answer -cne $token) {
            exit (Complete-Attempt 'CANCELLED' "not confirmed with '$token'; nothing was stopped, snapshotted, pruned or re-pointed")
        }
        $script:Receipt.confirmed_at = Get-UtcStamp
        Add-Observation 'PL confirmation' $token 'typed at the console'
        Set-Phase 'CONFIRMED'
        $lock = Enter-ReleaseLock $script:ProdFull 'release' $Tag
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
            [void]$done.Add($name)
            $script:Taken.Add("${name}: $path (integrity ok, $($verified.bytes) bytes, sha256 $($verified.sha256))")
            $script:Receipt.snapshots.Add([ordered]@{
                db = $name; path = $path; integrity = $verified.integrity; bytes = $verified.bytes; sha256 = $verified.sha256
                source = "persistence snapshot + PRAGMA integrity_check on $($script:OutgoingFull)"; at = (Get-UtcStamp)
            })
            Save-Receipt
            Write-Host "[snapshot] $($script:Taken[-1])"
        }

        Set-Phase 'SNAPSHOTTED'
        Write-Host "[SNAPSHOTTED] tag=$Tag commit=$Commit"

        # == leg 3: the cut-over ===================================================
        # The candidate's own activate is the only junction writer; it runs the
        # shared fence under the lock this flow hands it, by absolute path and
        # with the candidate as cwd (the pointer it moves is under `current`).
        $activate = Join-Path $candidateFull 'tools\release\activate.ps1'
        Write-Host "[cutover] $activate -Tag $Tag -Commit $Commit"
        $pwsh = [System.Diagnostics.Process]::GetCurrentProcess().MainModule.FileName
        Set-LastCommand "$activate -Tag $Tag -Commit $Commit -ProdRoot $($script:ProdFull)" $candidateFull $null
        Save-Receipt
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
        if ($lock) { Remove-Item -LiteralPath $lock.Path -Force -ErrorAction SilentlyContinue }
    }
}

if ($MyInvocation.InvocationName -ne '.') { Invoke-ReleaseFlow }
