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

    Fail-closed: whatever cannot be proven -- a process whose command line is
    unreadable, a file that cannot be opened exclusively for any reason but a
    sharing/lock violation, a retention that moved after confirmation --
    blocks. Productive data is touched only by the OUTGOING release's code on
    its own interpreter; the candidate reads its own manifest. No re-point,
    start or restore happens here.

    Every end prints the services state: NOT_RUN, ATTEMPTED (stop issued, not
    proven) or STOPPED (exit 0 and port/lock proof), with the restart command
    for the latter two. Exit (D7): 0 PASS · 1 workflow failure, and every end
    once the stop was issued · 2 refused or cancelled, nothing changed ·
    3 incomplete (leg 2 done, later legs absent).

    Dot-sourced (`. release-flow.ps1 <args>`) it only defines its functions;
    `Invoke-ReleaseFlow` then runs it. The test seam for process tables CIM
    cannot produce on demand (a `Get-CimInstance` function shadows the cmdlet).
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

$EXIT_INCOMPLETE = 3
$PIN_NAME = 'gepetto.cmd.sha256'
$PIN_LINE = '\A(?<sha>[0-9a-f]{64})  gepetto\.cmd\n\z'
$LOCK_NAME = 'release.lock'
$WRITER_CHECKS = 3
$SIDECARS = @('-wal', '-shm', '-journal')
# Real command lines: start_tunnel.cmd runs `tunnel-client.exe run --mcp.command
# "command=<ProdRoot>/tools/OpenAITunnelclient/start_chatgpt_mcp.cmd"`; MCP
# clients run `<ProdRoot>\gepetto.cmd mcp`, which ends in gepetto-mcp.cmd and
# `python -m ...file_service.adapters.mcp_adapter` on <ProdRoot>\current\.venv.
$TUNNEL_PATTERN = 'tunnel-client|start_chatgpt_mcp'
$ADAPTER_PATTERN = 'adapters\.mcp_adapter|gepetto-mcp|gepetto\.cmd"?\s+"?mcp\b'
# A uv venv's python.exe launches the base interpreter, so the image path says
# nothing about a process's role: only a readable command line can clear it,
# and the base interpreter's command line need not name any root at all.
$WRITER_IMAGE = '^(python\w*|tunnel-client)\.exe$'
$TUNNEL_IMAGE = '^tunnel-client\.exe$'
# A Gepetto root as a path names it: <root>\.venv\, <root>\Gepetto\bin\,
# <root>\tools\OpenAITunnelclient\, <root>\gepetto[-mcp].cmd (slashes folded).
$ROOT_PATTERN = '(?i)(?<![A-Za-z0-9])(?<root>[A-Za-z]:\\(?:[^"\\:*?<>|\r\n]+\\)*?)(?:\.venv\\|Gepetto\\bin\\|tools\\OpenAITunnelclient\\|gepetto(?:-mcp)?\.cmd\b)'
$ANCESTRY_DEPTH = 32
# Win32 codes in an IOException's HResult (0x8007xxxx): sharing / lock violation.
$HELD_CODES = @(32, 33)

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

# Outgoing code: the DbSpec paths and what the next `snapshot` will prune
# (snapshot._prune keeps the newest `keep` per stem+tag; the CLI tags manual).
$STORES_SNIPPET = @'
import json, sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from Gepetto.persistence import db_registry, snapshot
out = {}
for name in db_registry.DEFAULT_DB_REGISTRY:
    db = Path(db_registry.DEFAULT_DB_REGISTRY[name].db_path)
    manual = sorted((db.parent / "snapshots").glob(f"{db.stem}.*.manual{snapshot._SNAPSHOT_SUFFIX}"))
    keep = snapshot._DEFAULT_KEEP
    out[name] = {"db": str(db), "manual": len(manual), "keep": keep,
                 "prune": [f.name for f in manual[: max(0, len(manual) + 1 - keep)]]}
print(json.dumps(out))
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

function Enter-ReleaseLock([string]$ProdRootFull) {
    <# CreateNew is the exclusion. A lock left by a crash is never broken here:
       only the PL can tell it from a running operation. #>
    $path = Join-Path $ProdRootFull $LOCK_NAME
    $doc = [ordered]@{ pid = $PID; tag = $Tag; host = [Environment]::MachineName; started_at = (Get-UtcStamp) }
    try {
        $stream = [System.IO.File]::Open($path, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::Read)
    } catch [System.IO.IOException] {
        $holder = try { [System.IO.File]::ReadAllText($path, $script:UTF8).Trim() } catch { '(unreadable)' }
        Stop-Refused ("a release operation holds $path ($holder). If no release operation is running " +
            "(check that pid), delete that file by hand and start again; it is never removed automatically")
    }
    try {
        $bytes = $script:UTF8.GetBytes((($doc | ConvertTo-Json -Compress) + "`n"))
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush($true)
    } finally {
        $stream.Dispose()
    }
    return $path
}

function Get-OwnManifests([string]$ProdRootFull) {
    <# sha256 of every release.json under this ProdRoot: a root found in a
       command line is this ProdRoot's by content, whatever path spelling
       (junction, short name) reached it. #>
    $set = [System.Collections.Generic.HashSet[string]]::new()
    foreach ($file in @(Get-ChildItem -LiteralPath (Join-Path $ProdRootFull 'releases') -Directory -ErrorAction SilentlyContinue)) {
        $manifest = Join-Path $file.FullName $MANIFEST_NAME
        if (Test-Path -LiteralPath $manifest -PathType Leaf) { [void]$set.Add((Get-Sha256Hex $manifest)) }
    }
    return , $set
}

function Get-RootVerdict([string]$Root, $Context) {
    <# 'this' (this ProdRoot, or a path to its content), 'other' (provably a
       different Gepetto root: a git checkout -- production roots never carry
       .git -- or a release / ProdRoot none of whose manifests is ours), or
       'unknown'. #>
    $full = [System.IO.Path]::GetFullPath($Root).TrimEnd('\')
    $prod = $Context.ProdRoot
    if ($full -ieq $prod -or $full.StartsWith("$prod\", [System.StringComparison]::OrdinalIgnoreCase)) { return 'this' }
    if (-not (Test-Path -LiteralPath $full -PathType Container)) { return 'unknown' }
    $manifests = @(foreach ($candidate in @((Join-Path $full $MANIFEST_NAME), (Join-Path $full "current\$MANIFEST_NAME"))) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { $candidate }
    }) + @(Get-ChildItem -Path (Join-Path $full "releases\*\$MANIFEST_NAME") -File -ErrorAction SilentlyContinue | ForEach-Object FullName)
    foreach ($manifest in $manifests) {
        if ($Context.OwnManifests.Contains((Get-Sha256Hex $manifest))) { return 'this' }
    }
    if ($manifests.Count -gt 0 -or (Test-Path -LiteralPath (Join-Path $full '.git'))) { return 'other' }
    return 'unknown'
}

function Test-ForeignRoot($Process, $Context) {
    <# Whether the process, or failing that its nearest ancestor that names
       any root, names only provably different roots. The nearest naming
       process decides; an unreadable command line, a missing parent or a
       "parent" younger than its child (a reused pid) ends the walk unproven. #>
    $node = $Process
    $seen = [System.Collections.Generic.HashSet[uint32]]::new()
    for ($depth = 0; $depth -lt $ANCESTRY_DEPTH -and $null -ne $node; $depth++) {
        if (-not $seen.Add([uint32]$node.ProcessId)) { return $false }
        if ([string]::IsNullOrWhiteSpace([string]$node.CommandLine)) { return $false }
        $text = "$($node.ExecutablePath) $($node.CommandLine)".Replace('/', '\')
        $roots = @([regex]::Matches($text, $ROOT_PATTERN) | ForEach-Object { $_.Groups['root'].Value })
        if ($roots.Count -gt 0) {
            return @($roots | Where-Object { (Get-RootVerdict $_ $Context) -ne 'other' }).Count -eq 0
        }
        $parent = $Context.ById[[uint32]$node.ParentProcessId]
        if ($null -eq $parent -or $null -eq $parent.CreationDate -or $null -eq $node.CreationDate -or
            $parent.CreationDate -gt $node.CreationDate) { return $false }
        $node = $parent
    }
    return $false
}

function Get-WriterVerdict($Process, $Context) {
    <# One process record -> 'tunnel', 'mcp adapter', 'unknown' or $null.
       Bound = its path or command line names this ProdRoot (either slash; the
       trailing separator keeps sibling roots out). Unbound, an adapter
       command line or any tunnel-client is still a writer unless
       Test-ForeignRoot proves it belongs elsewhere. A python/tunnel-client
       whose command line is unreadable cannot be cleared at all. #>
    $line = [string]$Process.CommandLine
    if ([string]::IsNullOrWhiteSpace($line)) {
        if ([string]$Process.Name -match $WRITER_IMAGE) { return 'unknown' }
        return $null
    }
    $text = "$($Process.ExecutablePath) $line"
    $prod = $Context.ProdRoot
    $needles = @("$prod\", "$($prod.Replace('\', '/'))/")
    $bound = @($needles | Where-Object { $text.IndexOf($_, [System.StringComparison]::OrdinalIgnoreCase) -ge 0 }).Count -gt 0
    $tunnel = $text -match $TUNNEL_PATTERN -or [string]$Process.Name -match $TUNNEL_IMAGE
    $adapter = $text -match $ADAPTER_PATTERN
    if (-not ($tunnel -or $adapter)) { return $null }
    if (-not $bound -and (Test-ForeignRoot $Process $Context)) { return $null }
    if ($tunnel) { return 'tunnel' }
    return 'mcp adapter'
}

function Test-ProcessGone([uint32]$Id) {
    <# A process that has terminated holds no file handles, even while another
       process still holds its object -- and the process table lists such a
       process with an unreadable command line (measured: the release tools'
       own short-lived python probes). Anything that cannot be asked stays. #>
    try {
        $process = [System.Diagnostics.Process]::GetProcessById([int]$Id)
    } catch [System.ArgumentException] {
        return $true
    }
    try { return $process.HasExited } catch { return $false } finally { $process.Dispose() }
}

function Get-RunningWriters([string]$ProdRootFull) {
    try {
        $table = @(Get-CimInstance Win32_Process -ErrorAction Stop)
    } catch {
        Stop-Refused "BLOCKED: the process table cannot be read ($($_.Exception.Message))"
    }
    if ($table.Count -eq 0) { Stop-Refused 'BLOCKED: the process table came back empty' }
    $byId = @{}
    foreach ($process in $table) { $byId[[uint32]$process.ProcessId] = $process }
    $own = [System.Collections.Generic.HashSet[uint32]]::new()
    $id = [uint32]$PID
    while ($byId.ContainsKey($id) -and $own.Add($id)) { $id = [uint32]$byId[$id].ParentProcessId }
    $context = @{ ProdRoot = $ProdRootFull; ById = $byId; OwnManifests = (Get-OwnManifests $ProdRootFull) }
    $found = @(foreach ($process in $table) {
        if ($own.Contains([uint32]$process.ProcessId)) { continue }
        $kind = Get-WriterVerdict $process $context
        if ($kind) {
            [pscustomobject]@{ Kind = $kind; Pid = $process.ProcessId; Name = $process.Name; CommandLine = $process.CommandLine }
        }
    })
    if (@($found | Where-Object Kind -eq 'unknown').Count -gt 0) {
        Start-Sleep -Milliseconds 300   # lets an exiting process finish; a live one stays
        $found = @($found | Where-Object { $_.Kind -ne 'unknown' -or -not (Test-ProcessGone $_.Pid) })
    }
    return $found
}

function Get-FileHold([string]$Path) {
    <# FREE (exclusive open succeeded), HELD (sharing/lock violation), ABSENT
       (not found) or UNKNOWN:<reason>. Opens no SQLite connection, so it
       cannot fold a WAL; the handle is closed at once. #>
    try {
        $stream = [System.IO.File]::Open($Path, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::None)
        $stream.Dispose()
        return 'FREE'
    } catch [System.IO.FileNotFoundException], [System.IO.DirectoryNotFoundException] {
        return 'ABSENT'
    } catch [System.IO.IOException] {
        if (($_.Exception.HResult -band 0xFFFF) -in $HELD_CODES) { return 'HELD' }
        return "UNKNOWN:$($_.Exception.Message)"
    } catch {
        return "UNKNOWN:$($_.Exception.Message)"
    }
}

function Get-HolderProblems($Stores) {
    <# Every DbSpec file must be FREE, every sidecar FREE or ABSENT. #>
    $problems = foreach ($name in $Stores.Keys) {
        $db = $Stores[$name].db
        foreach ($suffix in @('') + $SIDECARS) {
            $path = "$db$suffix"
            $hold = Get-FileHold $path
            if ($hold -eq 'FREE' -or ($hold -eq 'ABSENT' -and $suffix)) { continue }
            "$path $hold"
        }
    }
    return @($problems)
}

function Format-Prune($Stores) {
    return @(foreach ($name in $Stores.Keys) { foreach ($file in $Stores[$name].prune) { "${name}: $file" } })
}

function Invoke-OutgoingPython([string]$Snippet, [string[]]$Arguments) {
    <# The outgoing release's code on its own interpreter, -I with the release
       root first on sys.path and the root as cwd; GEPETTO_ROOT removed so only
       the instance dir places configuration. Returns @{Code; Lines}. #>
    $python = Join-Path $script:OutgoingFull '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw "the outgoing release has no interpreter: $python" }
    $saved = @{ GEPETTO_INSTANCE_DIR = $env:GEPETTO_INSTANCE_DIR; GEPETTO_ROOT = $env:GEPETTO_ROOT }
    $env:GEPETTO_INSTANCE_DIR = $script:InstanceDir
    Remove-Item -LiteralPath Env:GEPETTO_ROOT -ErrorAction SilentlyContinue
    Push-Location -LiteralPath $script:OutgoingFull
    try {
        $lines = @(& $python -I -B -c $Snippet $script:OutgoingFull @Arguments)
        $code = $LASTEXITCODE
    } finally {
        Pop-Location
        foreach ($name in $saved.Keys) {
            if ($null -eq $saved[$name]) { Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue }
            else { Set-Item -LiteralPath "Env:$name" -Value $saved[$name] }
        }
    }
    return @{ Code = $code; Lines = $lines }
}

function Read-OutgoingJson([string]$What, [string]$Snippet, [string[]]$Arguments) {
    $answer = Invoke-OutgoingPython $Snippet $Arguments
    if ($answer.Code -ne 0 -or $answer.Lines.Count -eq 0) { throw "$What failed on the outgoing release (exit $($answer.Code))" }
    return ($answer.Lines | Select-Object -Last 1) | ConvertFrom-Json -AsHashtable
}

function Write-StateBlock {
    <# The truth about the services and snapshots, printed on every end. #>
    $state = $script:StopState
    $what = switch ($state) {
        'NOT_RUN' { 'not stopped by this run' }
        'ATTEMPTED' { 'stop issued but NOT proven: some services may still run' }
        default { 'proven stopped; not restarted by this tool' }
    }
    Write-Host "    services   $state ($what)"
    foreach ($line in $script:Taken) { Write-Host "    snapshot   $line" }
    if ($state -ne 'NOT_RUN') {
        Write-Host "    restart    `"$(Join-Path $script:ProdFull 'gepetto.cmd')`" start   (current is unchanged: releases\$($script:CurrentId))"
    }
}

function Invoke-ReleaseFlow {
    $lock = $null
    $script:StopState = 'NOT_RUN'
    $script:Taken = [System.Collections.Generic.List[string]]::new()
    $script:ProdFull = $null
    try {
        # == leg 1: PREPARED =========================================================
        $script:ProdFull = Assert-Absolute 'ProdRoot' $ProdRoot
        $candidateFull = Assert-Absolute 'candidate' $Candidate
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
        $confirmed = Read-OutgoingJson 'the snapshot retention check' $STORES_SNIPPET @()
        $prune = @(Format-Prune $confirmed)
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
            Write-Host "[CANCELLED] not confirmed with '$token'; nothing was stopped, snapshotted, pruned or re-pointed"
            Write-StateBlock
            exit $EXIT_REFUSED
        }
        $lock = Enter-ReleaseLock $script:ProdFull
        Write-Host "[window] release lock $lock"
        Write-Host '[window] close Claude Desktop and every other MCP client of this production now'

        for ($check = 1; ; $check++) {
            $writers = @(Get-RunningWriters $script:ProdFull)
            if ($writers.Count -eq 0) { break }
            foreach ($writer in $writers) {
                $shown = if ($writer.CommandLine) { $writer.CommandLine } else { '(command line unreadable: cannot be cleared)' }
                Write-Host "[window] still running: $($writer.Kind) $($writer.Name) pid $($writer.Pid): $shown"
                if ($writer.Kind -eq 'tunnel') { Write-Host "[window]   to end it yourself: taskkill /PID $($writer.Pid) /T /F" }
            }
            if ($check -ge $WRITER_CHECKS) {
                Stop-Refused "BLOCKED: writers of this ProdRoot are still running or cannot be cleared after $WRITER_CHECKS checks; this tool never ends a process; nothing was stopped"
            }
            $reply = Read-Answer "[window] end them yourself, then press Enter to check again, or type 'abort': "
            if ($null -eq $reply -or $reply -ieq 'abort') {
                Write-Host '[CANCELLED] aborted at the writer check; nothing was stopped, snapshotted or re-pointed'
                Write-StateBlock
                exit $EXIT_REFUSED
            }
        }
        Write-Host '[window] no tunnel, MCP adapter or uninspectable python of this host blocks'

        $forwarder = Join-Path $script:ProdFull 'gepetto.cmd'
        Write-Host "[stop] `"$forwarder`" stop"
        $script:StopState = 'ATTEMPTED'
        # The release wrapper runs `python -m` without -I, which puts the cwd ahead
        # of its PYTHONPATH: from a worktree cwd it would import the worktree's
        # code. The outgoing root as cwd keeps the stop on the outgoing code.
        Push-Location -LiteralPath $script:OutgoingFull
        try {
            & $forwarder stop
            $stopCode = $LASTEXITCODE
        } finally {
            Pop-Location
        }
        if ($stopCode -ne 0) { throw "MainHost stop returned exit $stopCode" }
        $services = Read-OutgoingJson 'the port/lock proof' $SERVICES_SNIPPET @()
        if ($services.ContainsKey('error')) { throw "cannot prove the services stopped: $($services.error)" }
        if ($services.busy.Count -gt 0) { throw "services still listen after stop: $(($services.busy.Keys | Sort-Object) -join ', ')" }
        if ($services.lock -ne 'absent' -and -not $services.stale_ok) { throw "a lifecycle lock is held ($($services.lock)): $($services.lock_path)" }
        $script:StopState = 'STOPPED'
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
            Write-Host "[snapshot] $($script:Taken[-1])"
        }

        Write-Host "[SNAPSHOTTED] tag=$Tag commit=$Commit; the cut-over and start legs are not part of this flow yet"
        Write-StateBlock
        exit $EXIT_INCOMPLETE
    } catch {
        $afterStop = $script:StopState -ne 'NOT_RUN'
        if (-not $afterStop -and (Test-Refused $_)) {
            [Console]::Error.WriteLine("release: refused: $($_.Exception.Message)")
        } else {
            [Console]::Error.WriteLine("release: FAILED: $($_.Exception.Message)")
        }
        if ($script:ProdFull) { Write-StateBlock }
        exit $(if ($afterStop -or -not (Test-Refused $_)) { $EXIT_FAILED } else { $EXIT_REFUSED })
    } finally {
        if ($lock) { Remove-Item -LiteralPath $lock -Force -ErrorAction SilentlyContinue }
    }
}

if ($MyInvocation.InvocationName -ne '.') { Invoke-ReleaseFlow }
