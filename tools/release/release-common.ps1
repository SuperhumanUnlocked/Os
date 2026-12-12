<#
.SYNOPSIS
    Shared mechanics of the release tools, dot-sourced by every one of them.
    Defines functions and constants only; dot-sourcing it does nothing else.

.DESCRIPTION
    One definition of each thing more than one tool must agree on:

    * the digest domain and listings (materialize writes them, activate and
      switch-back re-verify them with the same code);
    * the managed-interpreter check (step 6b; re-run before every cut-over);
    * the release fence: <ProdRoot>\release.lock, services stopped, no writer
      of this ProdRoot, no store file held;
    * the activation journal <ProdRoot>\activation.json and its recovery;
    * the current / previous junctions;
    * store generations: the capability test, FREEZE of the outgoing
      generation (freeze record v1, the held files, the comparison an
      end before SWITCH reads), retirement, the standalone cut-over,
      resume and thaw;
    * the production handover record (handover.ps1) the resume, thaw and
      release paths refuse on.

    JOURNAL: shape, steps and resume table in README.md ("activate,
    switch-back, resume"). Its key set is closed because sealed releases read
    it with their own copy of this file: a new key breaks every older release.

    FENCE (Assert-CutoverFence) runs immediately before every journal resume
    and every new cut-over, in every tool. Its probes run on the release
    production last ran on, never on a candidate: a candidate reads no
    productive configuration before it is current.

    Python is reached only by subprocess (`python -I`): the manifest
    reader on the tool's own root, the bootstrap's port and lock probes and
    the DbSpec listing on the release the fence names. No Python module gains
    an import edge.
#>

$EXIT_OK = 0
$EXIT_FAILED = 1
$EXIT_REFUSED = 2
$MANIFEST_NAME = 'release.json'
$FILES_NAME = 'release.files.sha256'
$JOURNAL_NAME = 'activation.json'
$JOURNAL_KEYS = 'old_current,op,started_at,step,target,updated_at'
$JOURNAL_STEPS = @('intent', 'previous_done', 'current_done', 'done')
$JOURNAL_OPS = @('activate', 'switch-back')
# A name that is safe as one directory component and as a git ref argument.
$SAFE_NAME = '^[A-Za-z0-9][A-Za-z0-9._-]*$'
$HEX64 = '^[0-9a-f]{64}$'
$HEX40 = '^[0-9a-f]{40}$'
# Release layouts (BL-205): the package directory a release keeps its code in,
# and the environment prefix that code reads. The same table as the strict
# reader's (persistence/release_manifest.py LAYOUTS). The strict reader is the
# authority on a target's layout; this copy names the packages a tree is
# searched for and the layout of a manifest read as data. Every manifest v1
# states $V1_PACKAGE. No other package name appears in the release tools,
# except the forwarder template, the launch lines and the process patterns.
$LAYOUTS = [ordered]@{ 'Gepetto' = 'GEPETTO_'; 'os_organism' = 'OS_ORGANISM_' }
$V1_PACKAGE = 'Gepetto'
# Below the package (Get-CaddyRelative): the pinned Caddy binary.
$CADDY_IN_PACKAGE = 'EC\caddy\runtime\caddy.exe'
$VENV_DIGEST_DIRS = @('Lib/site-packages', 'Scripts')

$RELEASE_LOCK_NAME = 'release.lock'
# BL-192 AP-9 (D1.2): the Observer lane command of the release or checkout a
# tool belongs to answers the fence's absence proof (`probe`, read-only); below
# the tool root's own package (Get-OwnLayout).
$OBSERVER_PROBE_IN_PACKAGE = 'Epoptis\dependency_reporting\Invoke-Observer.ps1'
$OBSERVER_PORT_OFFSET = 820
# probe's answers: 4 not running (the only pass), 0 running, 5 cannot tell, 2 refused.
$OBSERVER_NOT_RUNNING = 4
# Beside releases\: the release flow's receipts, and the freeze
# (generation-frozen\), cut-over (cutover-*.json) and thaw (thaw-*.json) records.
$RECEIPT_DIR = 'release-ops'
$SIDECARS = @('-wal', '-shm', '-journal')
# The production forwarder beside releases\ (BL-205): $PROD_FORWARDER reaches only
# the release-level entries of `current`, and these tools serve exactly the
# releases whose verified listing names $RELEASE_ENTRY (Get-ForwarderName).
# It is the one forwarder materialize step 9 installs and the one the release
# flow requires. $FORWARDER_NAMES is the integrity set: every forwarder name
# a ProdRoot can hold, the retired gepetto.cmd (which reached a release's
# Gepetto\bin wrappers) included. Each one installed must match its own pin
# instance\<name>.sha256; one without its pin, or a pin without its
# forwarder, is a refusal. A legacy gepetto.cmd is never installed again.
$PROD_FORWARDER = 'os.cmd'
$FORWARDER_NAMES = @('gepetto.cmd', 'os.cmd')
$RELEASE_ENTRY = 'bin/os.cmd'
# Real command lines: start_tunnel.cmd runs `tunnel-client.exe run --mcp.command
# "command=<ProdRoot>/tools/OpenAITunnelclient/start_chatgpt_mcp.cmd"`; MCP
# clients run `<ProdRoot>\os.cmd mcp` (ends in bin\os-mcp.cmd; before BL-205
# `<ProdRoot>\gepetto.cmd mcp`, ending in gepetto-mcp.cmd), then
# `python -m ...file_service.adapters.mcp_adapter` on <ProdRoot>\current\.venv.
# The os names are anchored: a path separator, a quote, a blank or the start
# of the line before them, so `chaos-mcp.cmd` or `pos.cmd mcp` is no adapter.
# The legacy shapes `gepetto-mcp` and `gepetto.cmd mcp` stay on purpose after
# the forwarder's retirement (BL-205 WO-R-1): real processes still carry them
# -- a v1-layout release (v1.12.0, the way back until a later release retires
# it), a dev worktree not yet converted, an MCP client whose configuration
# still names <ProdRoot>\gepetto.cmd. Dropping one would let such an adapter
# pass the writer fence unseen.
$TUNNEL_PATTERN = 'tunnel-client|start_chatgpt_mcp'
$ADAPTER_PATTERN = 'adapters\.mcp_adapter|gepetto-mcp|gepetto\.cmd"?\s+"?mcp\b|(?<![^\\/"\s])os-mcp\.cmd\b|(?<![^\\/"\s])os\.cmd"?\s+"?mcp\b'
# A uv venv's python.exe launches the base interpreter, so the image path says
# nothing about a process's role: only a readable command line can clear it,
# and the base interpreter's command line need not name any root at all.
$WRITER_IMAGE = '^(python\w*|tunnel-client)\.exe$'
$TUNNEL_IMAGE = '^tunnel-client\.exe$'
# A Gepetto root as a path names it: <root>\.venv\, <root>\Gepetto\bin\,
# <root>\tools\OpenAITunnelclient\, <root>\gepetto[-mcp].cmd, a release's
# <root>\bin\os[-mcp].cmd and the forwarder <root>\os.cmd (slashes folded).
# The root is the shortest prefix, so ...\current\bin\os.cmd names ...\current.
# The legacy shapes (Gepetto\bin\, gepetto[-mcp].cmd) stay on purpose: they
# only prove a process to belong to another root; without them a foreign
# v1-layout process could not be cleared and would block as a writer.
$ROOT_PATTERN = '(?i)(?<![A-Za-z0-9])(?<root>[A-Za-z]:\\(?:[^"\\:*?<>|\r\n]+\\)*?)(?:\.venv\\|Gepetto\\bin\\|tools\\OpenAITunnelclient\\|gepetto(?:-mcp)?\.cmd\b|bin\\os(?:-mcp)?\.cmd\b|os\.cmd\b)'
$ANCESTRY_DEPTH = 32
# Win32 codes in an IOException's HResult (0x8007xxxx): sharing / lock violation.
$HELD_CODES = @(32, 33)

$script:UTF8 = [System.Text.UTF8Encoding]::new($false)
# Layouts read in this process: the tool root's own (Get-OwnLayout) and each
# code root's, by full path (Get-ReleaseLayout).
$script:OwnLayout = $null
$script:ReleaseLayouts = @{}  # a literal: no call at load (source-order pin); keys case-insensitive

# --------------------------------------------------------------------------- #
# Refusals
# --------------------------------------------------------------------------- #

function Stop-Refused([string]$Message) {
    <# A refusal: nothing was changed, exit 2. Marked on the exception rather
       than typed, because a PowerShell class defined in a dot-sourced file is
       not resolvable in the caller's catch clause. #>
    $exception = [System.InvalidOperationException]::new($Message)
    $exception.Data['GepettoRefused'] = $true
    throw $exception
}

function Test-Refused($ErrorRecord) {
    return [bool]($ErrorRecord.Exception.Data -and $ErrorRecord.Exception.Data.Contains('GepettoRefused'))
}

# --------------------------------------------------------------------------- #
# Hashing and inventories
# --------------------------------------------------------------------------- #

function Get-Sha256Hex([string]$Path) {
    $stream = [System.IO.File]::OpenRead($Path)
    try {
        return [System.Convert]::ToHexString(
            [System.Security.Cryptography.SHA256]::HashData($stream)).ToLowerInvariant()
    } finally {
        $stream.Dispose()
    }
}

function Get-TextSha256Hex([string]$Text) {
    return [System.Convert]::ToHexString(
        [System.Security.Cryptography.SHA256]::HashData($script:UTF8.GetBytes($Text))).ToLowerInvariant()
}

function Get-RelativeFiles([string]$Root) {
    <# Every file under $Root as a forward-slash relative path, hidden ones
       included. A reparse point is refused rather than followed or skipped:
       an inventory that silently stepped over a junction would describe a
       tree that is not the one on disk. #>
    $options = [System.IO.EnumerationOptions]::new()
    $options.RecurseSubdirectories = $true
    $options.AttributesToSkip = [System.IO.FileAttributes]::None
    $options.IgnoreInaccessible = $false
    foreach ($dir in [System.IO.Directory]::EnumerateDirectories($Root, '*', $options)) {
        if (([System.IO.File]::GetAttributes($dir) -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw "reparse point inside the release: $dir"
        }
    }
    foreach ($file in [System.IO.Directory]::EnumerateFiles($Root, '*', $options)) {
        [System.IO.Path]::GetRelativePath($Root, $file).Replace('\', '/')
    }
}

function Test-BytecodePath([string]$Relative) {
    return ('/' + $Relative + '/').Contains('/__pycache__/')
}

function Get-CaddyRelative([string]$Package) {
    <# The Caddy binary of a release whose layout names $Package. #>
    return "$Package\$CADDY_IN_PACKAGE"
}

function Get-TreeExcludedFiles([string]$Package) {
    <# Outside the tree inventory (materialize step 7) of a release whose
       layout names $Package: the venv has its own digest, bytecode is
       derived, the Caddy binary is pinned by the manifest's caddy.sha256, and
       the two files written last cannot list themselves. #>
    return @((Get-CaddyRelative $Package).Replace('\', '/'), $MANIFEST_NAME, $FILES_NAME)
}

function Get-TreeDomain([string]$ReleaseDir, [string]$Package) {
    if (-not $Package) { throw 'Get-TreeDomain needs the layout package of the release it walks' }
    $excluded = Get-TreeExcludedFiles $Package
    $paths = [System.Collections.Generic.List[string]]::new()
    foreach ($relative in Get-RelativeFiles $ReleaseDir) {
        if ($relative.StartsWith('.venv/')) { continue }
        if (Test-BytecodePath $relative) { continue }
        if ($excluded -contains $relative) { continue }
        $paths.Add($relative)
    }
    $paths.Sort([System.StringComparer]::Ordinal)
    return , $paths
}

function Format-Listing([string]$Base, [System.Collections.Generic.List[string]]$Paths) {
    <# `<sha256>  <path>` per line, in the order given, LF, final LF. #>
    $builder = [System.Text.StringBuilder]::new()
    foreach ($relative in $Paths) {
        $full = Join-Path $Base $relative
        [void]$builder.Append((Get-Sha256Hex $full)).Append('  ').Append($relative).Append("`n")
    }
    return $builder.ToString()
}

function Get-VenvListing([string]$ReleaseDir) {
    <# The venv_digest preimage: every file under .venv\Lib\site-packages and
       .venv\Scripts except bytecode, as `<sha256>  <path relative to .venv>`,
       sorted ordinally. #>
    $venv = Join-Path $ReleaseDir '.venv'
    $paths = [System.Collections.Generic.List[string]]::new()
    foreach ($sub in $VENV_DIGEST_DIRS) {
        $dir = Join-Path $venv $sub
        if (-not (Test-Path -LiteralPath $dir -PathType Container)) {
            throw ".venv\$sub is missing"
        }
        foreach ($relative in Get-RelativeFiles $dir) {
            if (Test-BytecodePath $relative) { continue }
            $paths.Add("$sub/$relative")
        }
    }
    $paths.Sort([System.StringComparer]::Ordinal)
    return Format-Listing $venv $paths
}

function Get-ReleaseIntegrityProblem(
    [string]$ReleaseDir, [string]$TreeDigest, [string]$VenvDigest, [string]$CaddySha256, [string]$Package
) {
    <# The full verification of a release tree against its manifest values.
       $null when the release is intact; otherwise the FIRST problem, naming
       the path it concerns: the file list is canonical and is what
       tree_digest names; every listed file exists with its sha256; no file in
       the digest domain is unlisted; venv_digest recomputes; caddy.exe is the
       binary caddy.sha256 names. $Package is the layout package of that
       release (its verified manifest), which places the Caddy binary and
       the files outside the inventory. The strict reader's layout listing
       check never replaces this verification. #>
    if (-not $Package) { throw 'the integrity check needs the layout package of the release it verifies' }
    $filesPath = Join-Path $ReleaseDir $FILES_NAME
    if (-not (Test-Path -LiteralPath $filesPath -PathType Leaf)) { return "${FILES_NAME}: missing" }
    if (('sha256:' + (Get-Sha256Hex $filesPath)) -cne $TreeDigest) { return "${FILES_NAME}: does not match tree_digest" }
    $written = [System.IO.File]::ReadAllText($filesPath, $script:UTF8)
    if ($written.Length -eq 0 -or -not $written.EndsWith("`n") -or $written.Contains("`r")) {
        return "${FILES_NAME}: not LF-terminated canonical text"
    }
    $listed = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::Ordinal)
    $previous = $null
    $number = 0
    foreach ($line in $written.Substring(0, $written.Length - 1).Split("`n")) {
        $number++
        if ($line -cnotmatch '^([0-9a-f]{64})  (.+)$') { return "${FILES_NAME}: line $number is not '<sha256>  <path>'" }
        $sha = $Matches[1]; $relative = $Matches[2]
        if ($null -ne $previous -and [string]::CompareOrdinal($previous, $relative) -ge 0) {
            return "${FILES_NAME}: line $number ($relative) is not in strict ordinal order"
        }
        $previous = $relative
        $full = Join-Path $ReleaseDir $relative
        if (-not (Test-Path -LiteralPath $full -PathType Leaf)) { return "${relative}: listed but missing" }
        if ((Get-Sha256Hex $full) -cne $sha) { return "${relative}: sha256 does not match ${FILES_NAME}" }
        [void]$listed.Add($relative)
    }
    $domain = Get-TreeDomain $ReleaseDir $Package   # one List object; assign before iterating
    foreach ($relative in $domain) {
        if (-not $listed.Contains($relative)) { return "${relative}: in the release tree but not listed" }
    }
    if (('sha256:' + (Get-TextSha256Hex (Get-VenvListing $ReleaseDir))) -cne $VenvDigest) {
        return '.venv: venv_digest does not recompute'
    }
    $caddyRelative = Get-CaddyRelative $Package
    $caddy = Join-Path $ReleaseDir $caddyRelative
    $caddyName = $caddyRelative.Replace('\', '/')
    if (-not (Test-Path -LiteralPath $caddy -PathType Leaf)) { return "${caddyName}: missing" }
    if ((Get-Sha256Hex $caddy) -cne $CaddySha256) { return "${caddyName}: does not match caddy.sha256" }
    return $null
}

function Get-ForwarderName([string]$ReleaseDir, $Manifest = $null) {
    <# The production forwarder that reaches the release $ReleaseDir (BL-205):
       $PROD_FORWARDER when its verified listing -- release.files.sha256, whose
       sha256 is the manifest's tree_digest -- names $RELEASE_ENTRY. A
       release without it was reached only through the retired gepetto.cmd
       (WO-R-1): no forwarder these tools serve reaches it, and that is a
       refusal, never a fallback. Decided from the listing, never by trying a
       forwarder. $Manifest is the release's manifest when the caller already
       read it (Read-ReleaseManifest); a listing that is missing or does not
       match tree_digest is a refusal. #>
    if ($null -eq $Manifest) { $Manifest = Read-ReleaseManifest $ReleaseDir }
    $filesPath = Join-Path $ReleaseDir $FILES_NAME
    if (-not (Test-Path -LiteralPath $filesPath -PathType Leaf)) {
        Stop-Refused "${ReleaseDir}\${FILES_NAME}: missing; the forwarder of that release cannot be chosen"
    }
    if (('sha256:' + (Get-Sha256Hex $filesPath)) -cne $Manifest.tree_digest) {
        Stop-Refused "${ReleaseDir}\${FILES_NAME}: does not match tree_digest; the forwarder of that release cannot be chosen"
    }
    $listing = [System.IO.File]::ReadAllText($filesPath, $script:UTF8)
    if ($listing -cmatch "(?m)^[0-9a-f]{64}  $([regex]::Escape($RELEASE_ENTRY))$") { return $PROD_FORWARDER }
    Stop-Refused ("${ReleaseDir}: its verified listing names no $RELEASE_ENTRY; such a release was reached only " +
        "through the retired forwarder gepetto.cmd, and no forwarder these release tools serve reaches it")
}

function Write-DurableFile([string]$Path, [string]$Text, [switch]$Replace) {
    <# Beside-then-rename, flushed first: a reader never sees half a file,
       and the rename never outlives its own bytes. The temporary is a sibling, so the rename stays same-volume and
       atomic. -Replace renames over an existing file; without it an existing
       file is an error. #>
    $temporary = "$Path.$([guid]::NewGuid().ToString('N')).tmp"
    $bytes = $script:UTF8.GetBytes($Text)
    $stream = [System.IO.File]::Open($temporary, [System.IO.FileMode]::CreateNew,
        [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    try {
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush($true)
    } finally {
        $stream.Dispose()
    }
    try {
        [System.IO.File]::Move($temporary, $Path, [bool]$Replace)
    } catch {
        Remove-Item -LiteralPath $temporary -Force -ErrorAction SilentlyContinue
        throw
    }
}

# --------------------------------------------------------------------------- #
# External tools
# --------------------------------------------------------------------------- #

function Resolve-Tool([string]$Name) {
    $command = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $command) { Stop-Refused "required tool not found on PATH: $Name" }
    return $command.Source
}

function Invoke-Native([string]$What, [string]$Exe, [string[]]$Arguments, [string]$WorkingDirectory = '') {
    <# Runs one native command, returns its stdout lines, throws with the
       command's own stderr on a non-zero exit. #>
    $errFile = [System.IO.Path]::GetTempFileName()
    try {
        if ($WorkingDirectory) { Push-Location -LiteralPath $WorkingDirectory }
        try {
            $out = & $Exe @Arguments 2> $errFile
            $code = $LASTEXITCODE
        } finally {
            if ($WorkingDirectory) { Pop-Location }
        }
        if ($code -ne 0) {
            $detail = (Get-Content -LiteralPath $errFile -Raw -ErrorAction SilentlyContinue)
            if ($detail) { $detail = $detail.Trim() }
            throw "$What failed (exit $code): $detail"
        }
        return @($out)
    } finally {
        Remove-Item -LiteralPath $errFile -Force -ErrorAction SilentlyContinue
    }
}

# --------------------------------------------------------------------------- #
# Step 6b: the interpreter (materialize, and again before every cut-over)
# --------------------------------------------------------------------------- #

function Assert-ReleaseInterpreter(
    [string]$ReleaseDir, [string]$PythonVersion,
    [string]$VenvDir = '.venv', [string]$PinFile = '.python-version'
) {
    <# The venv's base interpreter is the one the manifest names: uv-managed,
       present, reporting `python`, and equal to the pin beside that venv's
       project. $VenvDir and $PinFile are relative to $ReleaseDir; a nested
       world is held to the same one interpreter as the root.
       Needs $script:Uv. #>
    $cfg = Join-Path $ReleaseDir "$VenvDir\pyvenv.cfg"
    if (-not (Test-Path -LiteralPath $cfg -PathType Leaf)) { throw "$VenvDir\pyvenv.cfg is missing" }
    $homeLine = @(Get-Content -LiteralPath $cfg | Where-Object { $_ -match '^\s*home\s*=' }) | Select-Object -First 1
    if (-not $homeLine) { throw "pyvenv.cfg names no home interpreter" }
    $homeDir = [System.IO.Path]::GetFullPath(($homeLine -split '=', 2)[1].Trim())
    $managedRoot = [System.IO.Path]::GetFullPath(
        "$(Invoke-Native 'uv python dir' $script:Uv @('python', 'dir') | Select-Object -First 1)".Trim()).TrimEnd('\') + '\'
    if (-not $homeDir.StartsWith($managedRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "the venv's interpreter $homeDir is not uv-managed (not under $managedRoot)"
    }
    $base = Join-Path $homeDir 'python.exe'
    if (-not (Test-Path -LiteralPath $base -PathType Leaf)) { throw "the managed interpreter is missing: $base" }
    $reported = "$(Invoke-Native 'python --version' $base @('--version') | Select-Object -First 1)".Trim()
    if ($reported -cne "Python $PythonVersion") {
        throw "the managed interpreter $base reports '$reported', the manifest names $PythonVersion"
    }
    $pinPath = Join-Path $ReleaseDir $PinFile
    $pin = if (Test-Path -LiteralPath $pinPath) {
        @(Get-Content -LiteralPath $pinPath | ForEach-Object { $_.Trim() } | Where-Object { $_ -and -not $_.StartsWith('#') }) |
            Select-Object -First 1
    }
    if ("$pin" -cne $PythonVersion) {
        throw "the release pins Python '$pin' in $PinFile but its interpreter is $PythonVersion; a release names one exact interpreter"
    }
    return $base
}

# --------------------------------------------------------------------------- #
# Python probes, by subprocess on the tool's own root
# --------------------------------------------------------------------------- #

# Every snippet runs as `python -I -c <snippet> <code root> <package> <args...>`
# (Invoke-ToolPython, Invoke-RootPython): the code root first on sys.path and
# the code's modules imported below the layout package it is given (BL-205).
# The called modules, functions and outputs are the same in every release.
$PACKAGE_PREAMBLE = @'
import importlib, sys
sys.path.insert(0, sys.argv[1])
PACKAGE = sys.argv[2]
def package_module(name):
    return importlib.import_module(PACKAGE + "." + name)

'@

# Strict manifest (v1, or v2 since BL-205), then the raw document it validated
# and the layout it states. A release older than BL-205 has no `layout` on its
# identity and reads v1 only: `layout` is then null (layout $V1_PACKAGE).
$READER_SNIPPET = $PACKAGE_PREAMBLE + @'
import json
from pathlib import Path
state_root = package_module("persistence.state_root")
root = Path(sys.argv[3])
try:
    ident = state_root.release_identity(root=root)
except state_root.ReleaseManifestError as error:
    print(json.dumps({"error": error.detail}))
    raise SystemExit(0)
if ident is None:
    print(json.dumps({"error": "no release.json"}))
    raise SystemExit(0)
doc = json.loads((root / "release.json").read_text(encoding="utf-8"))
layout = getattr(ident, "layout", None)
layout = None if layout is None else {"package": layout.package, "env_prefix": layout.env_prefix}
print(json.dumps({"manifest": doc, "root": str(ident.root), "layout": layout}))
'@

# "Services stopped": no listener on any port the instance configures for the
# managed services, and no lifecycle lock held by a live or unverifiable owner.
# The bootstrap's own config loader, port resolution, port observation and
# holder classification -- read-only, as the bootstrap uses them.
# `observation` says whether the port observation was made (F191-12): from the
# probe's own signal (`unobserved`), or -- for an older release whose probe has
# no signal and reads a TCP table it could not read as "no listener" -- from a
# witness read of the TCP table through psutil (the guard's own dependency),
# whose listeners on these ports count as well. A witness that cannot read
# the table is an observation not made. `services` (identity -> effective
# port) is data for the release flow's receipt; no judgement reads it.
$SERVICES_SNIPPET = $PACKAGE_PREAMBLE + @'
import json
probes = package_module("EC.bootstrap.probes")
facts = package_module("EC.bootstrap.facts")
SERVICE_FACTS = facts.SERVICE_FACTS
PortObservation = package_module("EC.bootstrap.observations").PortObservation
expected_port = package_module("EC.bootstrap.ports").expected_port
guard = package_module("EC.mainhost_lifecycle.guard")
LOCK_FILENAME, HolderVerdict, LockHolder = guard.LOCK_FILENAME, guard.HolderVerdict, guard.LockHolder
classify_holder, process_is_live = guard.classify_holder, guard.process_is_live
config, error = probes.load_config_safely()
if config is None:
    print(json.dumps({"error": error}))
    raise SystemExit(0)
# Derived keys: the Epoptis Observer's port is Os + 820 and has
# no config key. An outgoing release older than that has no sixth service and
# no helper; its bare context is then the whole answer.
with_derived_keys = getattr(facts, "with_derived_keys", dict)
context = with_derived_keys(config.as_context())
services = {fact.identity: expected_port(fact, context) for fact in SERVICE_FACTS}
ports = sorted(set(services.values()))
# The Observer port (BL-192 AP-9, D1.2): the fact's own when this code has one,
# else derived here by the local port contract (Caddy + 820), so the port of an
# outgoing release older than the Observer is still checked.
observer_port = services.get("epoptis")
observer_derived = observer_port is None
if observer_derived and isinstance(services.get("caddy"), int):
    observer_port = services["caddy"] + 820
watched = sorted(set(ports) | ({observer_port} if observer_port else set()))
observed = probes.observe_ports(watched)
busy = {str(port): [item.pid for item in seen.listeners] for port, seen in observed.items() if seen.listeners}
owner_unknown = []
if "unobserved" in PortObservation.__dataclass_fields__:
    failed = sorted({seen.unobserved for seen in observed.values() if seen.unobserved})
    observation = {"made": not failed, "by": "probe", "reason": "; ".join(failed)}
    owner_unknown = sorted({item.owner_unknown for seen in observed.values()
                            for item in seen.listeners if item.owner_unknown})
else:
    import psutil
    try:
        table = psutil.net_connections(kind="tcp")
    except Exception as exc:
        table = None
        reason = f"the witness TCP table (psutil) could not be read: {type(exc).__name__}: {exc}"
    else:
        reason = "" if table else "the witness TCP table (psutil) answered without a row"
    observation = {"made": not reason, "by": "witness", "reason": reason}
    for conn in table or ():
        if conn.status == psutil.CONN_LISTEN and conn.laddr and conn.laddr.port in watched:
            pids = busy.setdefault(str(conn.laddr.port), [])
            if conn.pid and conn.pid not in pids:
                pids.append(conn.pid)
lock_path = config.paths.logs_dir.resolve() / LOCK_FILENAME
lock = "absent"
if lock_path.exists():
    try:
        holder = LockHolder.from_dict(json.loads(lock_path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        holder = None
    if holder is None:
        lock = "malformed"
    else:
        lock = classify_holder(holder, process_is_live).value
observer_busy = list(busy.get(str(observer_port), [])) if observer_port else []
if observer_derived and observer_port:
    busy.pop(str(observer_port), None)  # not a service of this code: judged as the Observer's port
print(json.dumps({"ports": ports, "services": services, "busy": busy, "lock": lock, "lock_path": str(lock_path),
                  "stale_ok": lock == HolderVerdict.STALE.value,
                  "observation": observation, "owner_unknown": owner_unknown,
                  "observer": {"port": observer_port, "derived": observer_derived, "busy": observer_busy}}))
'@

# The DbSpec paths and what the next `snapshot` will prune (snapshot._prune
# keeps the newest `keep` per stem+tag; the CLI tags manual), and the release
# restore points earlier releases left beside them (tag `release_<hex>`: one
# per tag, so the retention never deletes one; they go with the base layout
# when it is retired).
$STORES_SNIPPET = $PACKAGE_PREAMBLE + @'
import json
from pathlib import Path
db_registry = package_module("persistence.db_registry")
snapshot = package_module("persistence.snapshot")
out = {}
for name in db_registry.DEFAULT_DB_REGISTRY:
    db = Path(db_registry.DEFAULT_DB_REGISTRY[name].db_path)
    manual = sorted((db.parent / "snapshots").glob(f"{db.stem}.*.manual{snapshot._SNAPSHOT_SUFFIX}"))
    kept = sorted((db.parent / "snapshots").glob(f"{db.stem}.*.release_*{snapshot._SNAPSHOT_SUFFIX}"))
    keep = snapshot._DEFAULT_KEEP
    out[name] = {"db": str(db), "manual": len(manual), "keep": keep,
                 "prune": [f.name for f in manual[: max(0, len(manual) + 1 - keep)]],
                 "release_points": len(kept), "release_bytes": sum(f.stat().st_size for f in kept)}
print(json.dumps(out))
'@

# FREEZE step 1: every outgoing store folded by the OUTGOING
# release's own checkpoint_wal (persistence _db, in every release since
# v1.0.0), on its own interpreter. False for a WAL store SQLite could not
# fold completely.
$FOLD_SNIPPET = $PACKAGE_PREAMBLE + @'
import json
from pathlib import Path
db_registry = package_module("persistence.db_registry")
checkpoint_wal = package_module("persistence._db").checkpoint_wal
out = {}
for name in db_registry.DEFAULT_DB_REGISTRY:
    db = Path(db_registry.DEFAULT_DB_REGISTRY[name].db_path)
    out[name] = {"db": str(db), "folded": bool(checkpoint_wal(db))}
print(json.dumps(out))
'@

function Get-ToolRoot {
    return [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
}

function Set-ProcessEnvironment([hashtable]$Values) {
    <# Sets each variable, removing it for $null ([Environment]::Set... with
       $null would leave it set to ""). Returns the previous values, which
       passed back in restore them. #>
    $saved = @{}
    foreach ($name in $Values.Keys) {
        $saved[$name] = [Environment]::GetEnvironmentVariable($name)
        if ($null -eq $Values[$name]) {
            Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
        } else {
            Set-Item -LiteralPath "Env:$name" -Value $Values[$name]
        }
    }
    return $saved
}

# --------------------------------------------------------------------------- #
# Release layouts (BL-205): which package a code root's modules live in
# --------------------------------------------------------------------------- #

function New-ReleaseLayout([string]$Package, [string]$What) {
    <# @{package; env_prefix} of a layout-table package; anything else is a
       refusal naming the value. #>
    if (@($LAYOUTS.Keys) -cnotcontains $Package) {
        Stop-Refused "${What}: package '$Package' is not a known layout, expected one of $(@($LAYOUTS.Keys) -join ', ')"
    }
    return @{ package = $Package; env_prefix = $LAYOUTS[$Package] }
}

function Get-ManifestPackage([string]$Root) {
    <# The layout package $Root's release.json states, read as data (no
       code): $V1_PACKAGE for schema_version 1, `package` for 2. '' when the
       root carries no release.json. A manifest that states no layout is a
       refusal naming the field and value. Used where no code may run yet:
       the tool root's own layout, and the package a release's own reader is
       started with (that reader then states the layout itself). #>
    $path = Join-Path $Root $MANIFEST_NAME
    if (-not (Test-Path -LiteralPath $path)) { return '' }
    $doc = Read-JsonRecord $path
    if ($null -eq $doc) { Stop-Refused "${path}: not a readable JSON object; it states no layout" }
    $version = if ($doc.Contains('schema_version')) { $doc['schema_version'] } else { $null }
    if (Test-SchemaOne $version) { return $V1_PACKAGE }
    if (($version -is [long] -or $version -is [int]) -and $version -eq 2) {
        $package = if ($doc.Contains('package')) { $doc['package'] } else { $null }
        if ($package -isnot [string]) { Stop-Refused "${path}: schema_version 2 states no package (package: '$package')" }
        return $package
    }
    Stop-Refused "${path}: schema_version '$version' states no known layout (expected 1 or 2)"
}

function Find-TreePackage([string]$Root, [string]$What) {
    <# The one layout-table package whose __init__.py $Root carries: the
       layout of a tree without a manifest. None or several is a refusal. #>
    $found = @(@($LAYOUTS.Keys) | Where-Object { Test-Path -LiteralPath (Join-Path $Root "$_\__init__.py") -PathType Leaf })
    if ($found.Count -ne 1) {
        $seen = if ($found.Count -eq 0) { 'none' } else { $found -join ', ' }
        Stop-Refused "${What}: $Root must carry exactly one layout package of $(@($LAYOUTS.Keys) -join ', ') (<package>\__init__.py); found: $seen"
    }
    return $found[0]
}

function Get-OwnLayout {
    <# The layout of the release or checkout these tools belong to: its own
       release.json when present (read as data), else the one layout-table
       package its tree carries. Read once per process. #>
    if ($null -eq $script:OwnLayout) {
        $root = Get-ToolRoot
        $what = "the release tools' own root"
        $package = Get-ManifestPackage $root
        if (-not $package) { $package = Find-TreePackage $root $what }
        $script:OwnLayout = New-ReleaseLayout $package "$what $root"
    }
    return $script:OwnLayout
}

function Get-ReleaseLayout([string]$Root) {
    <# The layout of the code root $Root: a release's from its manifest
       verified by the strict reader (Read-ReleaseManifest, which records
       it), the tool root's own without a manifest (Get-OwnLayout), any other
       root without a manifest by the one package its tree carries. #>
    $key = [System.IO.Path]::GetFullPath($Root).TrimEnd('\')
    if ($script:ReleaseLayouts.ContainsKey($key)) { return $script:ReleaseLayouts[$key] }
    if (Test-Path -LiteralPath (Join-Path $key $MANIFEST_NAME)) {
        [void](Read-ReleaseManifest $key)
        return $script:ReleaseLayouts[$key]
    }
    if ($key -ieq (Get-ToolRoot).TrimEnd('\')) { return Get-OwnLayout }
    $what = "the code root $key"
    $script:ReleaseLayouts[$key] = New-ReleaseLayout (Find-TreePackage $key $what) $what
    return $script:ReleaseLayouts[$key]
}

function Get-LayoutEnvironment($Layout, [string]$InstanceDir) {
    <# The instance variable of $Layout's prefix set, its root variable
       removed so only the instance dir places configuration. #>
    return @{ "$($Layout.env_prefix)INSTANCE_DIR" = $InstanceDir; "$($Layout.env_prefix)ROOT" = $null }
}

function Invoke-ToolPython([string]$Snippet, [string[]]$Arguments, [hashtable]$Environment = @{}) {
    <# Runs a snippet on the tool root's interpreter with -I (no PYTHON*
       variables, no cwd on sys.path); the snippet puts the tool root on
       sys.path itself and imports below the tool root's own layout package
       (Get-OwnLayout). Returns the parsed JSON of its single stdout line. #>
    $root = Get-ToolRoot
    $python = Join-Path $root '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        Stop-Refused "the release tools need their root's interpreter: $python is missing"
    }
    $package = (Get-OwnLayout).package
    $saved = Set-ProcessEnvironment $Environment
    try {
        $out = Invoke-Native 'python probe' $python (@('-I', '-c', $Snippet, $root, $package) + $Arguments)
    } finally {
        [void](Set-ProcessEnvironment $saved)
    }
    return ($out | Select-Object -Last 1) | ConvertFrom-Json -AsHashtable
}

function Set-ProbeNotRun($ErrorRecord) {
    <# Marks a probe that could not run or failed to run (no interpreter, a
       non-zero exit, no answer that parses) -- never one that ran and
       answered. Only switch-back's emergency proof reads the mark; the
       exception, its message and its refusal class stay what they were. #>
    $ErrorRecord.Exception.Data['GepettoProbeNotRun'] = $true
}

function Test-ProbeNotRun($ErrorRecord) {
    return [bool]($ErrorRecord.Exception.Data -and $ErrorRecord.Exception.Data.Contains('GepettoProbeNotRun'))
}

function Read-ReleaseManifest([string]$ReleaseDir, [switch]$OwnInterpreter) {
    <# The strict manifest reader on the tool root's interpreter and code, or
       -OwnInterpreter: on the release's own interpreter and code, as activate
       reads its target when it runs from that target (switch-back's
       emergency proof, F191-10: no Python of the failed current release).
       The release's own reader is started with the package its manifest
       states as data (Get-ManifestPackage) and must state that same layout.
       Records the verified layout for Get-ReleaseLayout (BL-205); returns
       the manifest. #>
    $boot = ''
    if ($OwnInterpreter) {
        $boot = Get-ManifestPackage $ReleaseDir
        if (-not $boot) { Stop-Refused "${ReleaseDir}\${MANIFEST_NAME}: no release.json" }
        [void](New-ReleaseLayout $boot "${ReleaseDir}\${MANIFEST_NAME}")
        if (-not (Test-Path -LiteralPath (Join-Path (Join-Path $ReleaseDir $boot) '__init__.py') -PathType Leaf)) {
            Stop-Refused "${ReleaseDir}\${MANIFEST_NAME}: contradicting layout: the manifest states package '$boot' as data, the release carries no $boot\__init__.py"
        }
    }
    try {
        if ($OwnInterpreter) {
            $run = Invoke-RootPython $ReleaseDir (Join-Path ([System.IO.Path]::GetDirectoryName([System.IO.Path]::GetDirectoryName($ReleaseDir))) 'instance') $READER_SNIPPET @($ReleaseDir) -Package $boot
            if ($run.Code -ne 0 -or $run.Lines.Count -eq 0) { throw "the manifest reader failed on $ReleaseDir (exit $($run.Code))" }
            $answer = ($run.Lines | Select-Object -Last 1) | ConvertFrom-Json -AsHashtable
        } else {
            $answer = Invoke-ToolPython $READER_SNIPPET @($ReleaseDir)
        }
        if ($answer -isnot [System.Collections.IDictionary]) { throw "the manifest reader answered no JSON object" }
    } catch {
        Set-ProbeNotRun $_
        throw
    }
    if ($answer.ContainsKey('error')) { Stop-Refused "${ReleaseDir}\${MANIFEST_NAME}: $($answer.error)" }
    # A reader older than BL-205 states no layout: it reads manifest v1 only.
    $stated = if ($answer.ContainsKey('layout') -and $answer.layout -is [System.Collections.IDictionary]) { $answer.layout.package } else { $V1_PACKAGE }
    $layout = New-ReleaseLayout $stated "${ReleaseDir}\${MANIFEST_NAME}"
    if ($answer.ContainsKey('layout') -and $answer.layout -is [System.Collections.IDictionary] -and
        $answer.layout.env_prefix -cne $layout.env_prefix) {
        Stop-Refused "${ReleaseDir}\${MANIFEST_NAME}: contradicting layout: the reader states prefix '$($answer.layout.env_prefix)' for package '$stated', the release tools '$($layout.env_prefix)'"
    }
    if ($OwnInterpreter -and $layout.package -cne $boot) {
        Stop-Refused "${ReleaseDir}\${MANIFEST_NAME}: contradicting layout: the manifest states package '$boot' as data, its own reader states '$($layout.package)'"
    }
    $script:ReleaseLayouts[[System.IO.Path]::GetFullPath($ReleaseDir).TrimEnd('\')] = $layout
    return $answer.manifest
}

function Get-VenvBaseInterpreter([string]$Root) {
    <# The base interpreter behind <Root>\.venv (pyvenv.cfg `home`). #>
    $cfg = Join-Path $Root '.venv\pyvenv.cfg'
    if (-not (Test-Path -LiteralPath $cfg -PathType Leaf)) { throw "no venv configuration at $cfg" }
    $homeLine = @(Get-Content -LiteralPath $cfg | Where-Object { $_ -match '^\s*home\s*=' }) | Select-Object -First 1
    if (-not $homeLine) { throw "$cfg names no home interpreter" }
    $base = Join-Path ([System.IO.Path]::GetFullPath(($homeLine -split '=', 2)[1].Trim())) 'python.exe'
    if (-not (Test-Path -LiteralPath $base -PathType Leaf)) { throw "the venv's base interpreter is missing: $base" }
    return $base
}

function Invoke-RootPython([string]$Root, [string]$InstanceDir, [string]$Snippet, [string[]]$Arguments,
                           [switch]$Direct, [switch]$MergeErrors, [string]$Package = '') {
    <# A release's code on its own interpreter: -I with the root first on
       sys.path and the root as cwd, the snippet given the root's layout
       package (Get-ReleaseLayout; -Package: the package Read-ReleaseManifest
       starts a release's own reader with), the instance variable of that
       layout's prefix set and its root variable removed so only the instance
       dir places configuration. Returns @{Code; Lines}.
       -Direct: the interpreter is this pwsh's own child. A venv's
       Scripts\python.exe is a launcher that starts the base interpreter as
       ITS child, so the code's parent would be the launcher; -Direct starts
       the base interpreter itself with __PYVENV_LAUNCHER__ naming the venv's
       python.exe, exactly what the launcher passes it (release admission
       requires the lock holder as the parent). -MergeErrors: stderr lines
       are returned with the stdout lines, in order. #>
    $python = Join-Path $Root '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw "no interpreter at $python" }
    $exe = $python
    $layout = if ($Package) { New-ReleaseLayout $Package "the code root $Root" } else { Get-ReleaseLayout $Root }
    $environment = Get-LayoutEnvironment $layout $InstanceDir
    if ($Direct) {
        $exe = Get-VenvBaseInterpreter $Root
        $environment['__PYVENV_LAUNCHER__'] = $python
    }
    $saved = Set-ProcessEnvironment $environment
    Push-Location -LiteralPath $Root
    try {
        if ($MergeErrors) {
            $lines = @(& $exe -I -B -c $Snippet $Root $layout.package @Arguments 2>&1 | ForEach-Object { "$_" })
        } else {
            $lines = @(& $exe -I -B -c $Snippet $Root $layout.package @Arguments)
        }
        $code = $LASTEXITCODE
    } finally {
        Pop-Location
        [void](Set-ProcessEnvironment $saved)
    }
    return @{ Code = $code; Lines = $lines }
}

function Invoke-OutgoingPython([string]$Snippet, [string[]]$Arguments) {
    return Invoke-RootPython $script:OutgoingFull $script:InstanceDir $Snippet $Arguments
}

function Read-OutgoingJson([string]$What, [string]$Snippet, [string[]]$Arguments) {
    $answer = Invoke-OutgoingPython $Snippet $Arguments
    if ($answer.Code -ne 0 -or $answer.Lines.Count -eq 0) { throw "$What failed on the outgoing release (exit $($answer.Code))" }
    return ($answer.Lines | Select-Object -Last 1) | ConvertFrom-Json -AsHashtable
}

function Get-ServicesProblem($Answer) {
    <# $null when the $SERVICES_SNIPPET answer proves the services stopped.
       A port observation that was not made, or an answer that does not say
       whether it was, proves nothing (F191-12). #>
    if ($Answer.ContainsKey('error')) { return "cannot prove the services stopped: configuration did not load ($($Answer.error))" }
    if (-not $Answer.ContainsKey('observation') -or $Answer.observation -isnot [System.Collections.IDictionary]) {
        return 'cannot prove the services stopped: the port observation does not say whether it was made'
    }
    if ($Answer.observation.made -isnot [bool] -or -not $Answer.observation.made) {
        return "cannot prove the services stopped: the port observation was not made ($($Answer.observation.by): $($Answer.observation.reason))"
    }
    if ($Answer.busy.Count -gt 0) {
        $ports = ($Answer.busy.Keys | Sort-Object | ForEach-Object { "$_ (pid $($Answer.busy[$_] -join ','))" }) -join ', '
        $unknown = @($Answer.owner_unknown | Where-Object { $_ })
        $owner = if ($unknown.Count -gt 0) { "; owner unknown: $($unknown -join '; ')" } else { '' }
        return "services are running: listener on port $ports$owner"
    }
    if ($Answer.lock -ne 'absent' -and -not $Answer.stale_ok) {
        return "a lifecycle lock is held ($($Answer.lock)): $($Answer.lock_path)"
    }
    return $null
}

# --------------------------------------------------------------------------- #
# The ProdRoot argument and the rehearsal guard (BL-203)
# --------------------------------------------------------------------------- #

$PROD_ROOT_REQUIRED = '-ProdRoot is required and must be an absolute path: the release tools have no default root'

function Assert-ProdRootArgument([string]$Value) {
    <# The one rule for a direct call's -ProdRoot: given, not blank, fully
       qualified. Returns the full path without a trailing backslash. Pure:
       string and path arithmetic only, no filesystem access. #>
    if ([string]::IsNullOrWhiteSpace($Value) -or -not [System.IO.Path]::IsPathFullyQualified($Value)) {
        Stop-Refused "$PROD_ROOT_REQUIRED (given: '$Value'); nothing was changed"
    }
    return [System.IO.Path]::GetFullPath($Value).TrimEnd('\')
}

function Get-ManifestRehearsal([string]$ReleaseDir) {
    <# The manifest's rehearsal property read as data, no code: $true or
       $false, or $null when release.json is missing, not a readable JSON
       object, or has no boolean `rehearsal`. #>
    $doc = Read-JsonRecord (Join-Path $ReleaseDir $MANIFEST_NAME)
    if ($null -eq $doc -or -not $doc.Contains('rehearsal') -or $doc['rehearsal'] -isnot [bool]) { return $null }
    return $doc['rehearsal']
}

function Find-ProductiveMarkerEntry([string]$DataDir) {
    <# The productive marker entry governing $DataDir, or $null: any entry
       named gepetto-productive-state-root.json -- valid, damaged, unreadable,
       a directory -- in $DataDir or an ancestor, on its spelled path and on
       its physical path (junctions, symbolic links and short names resolved
       on its deepest existing component), so an alias does not hide it. #>
    $spelled = [System.IO.Path]::GetFullPath($DataDir).TrimEnd('\')
    $candidates = [System.Collections.Generic.List[string]]::new()
    $existing = $null
    for ($p = $spelled; $p; ) {
        $candidates.Add($p)
        if (-not $existing) {
            try {
                if ($null -ne (Get-LinkAttributes $p)) { $existing = $p }
            } catch {
                return $p   # a component whose attributes cannot be read hides nothing: refuse
            }
        }
        $parent = [System.IO.Path]::GetDirectoryName($p)
        if (-not $parent -or $parent -eq $p) { break }
        $p = $parent
    }
    if ($existing) {
        $physical = try { (Resolve-PhysicalPath $existing).TrimEnd('\') } catch { $null }
        if (-not $physical) { return $existing }   # an alias that cannot be resolved hides nothing: refuse
        for ($p = $physical; $p; ) {
            $candidates.Add($p)
            $parent = [System.IO.Path]::GetDirectoryName($p)
            if (-not $parent -or $parent -eq $p) { break }
            $p = $parent
        }
    }
    foreach ($dir in $candidates) {
        $marker = Join-Path $dir $PRODUCTIVE_MARKER_NAME
        try {
            if ($null -ne (Get-LinkAttributes $marker)) { return $marker }
        } catch {
            return $marker   # present but not even its attributes are readable
        }
    }
    return $null
}

function Get-RehearsalTargetProblem([string]$ProdRootFull) {
    <# Why a rehearsal release may not be materialized or made current at
       $ProdRootFull, or $null. The PL invariant: rehearsal and production
       release authority stay separated independently of filesystem location,
       so the root is judged by what it holds, never by its name. Allowed: an
       absent or empty root, or one holding only valid rehearsal releases and
       no productive state binding. Reads data only (no Python of any
       release), so switch-back's emergency proof runs it too. #>
    if ($null -eq (Get-LinkAttributes $ProdRootFull)) { return $null }
    $releases = Join-Path $ProdRootFull 'releases'
    $releasesAttributes = Get-LinkAttributes $releases
    $held = 0
    if ($null -ne $releasesAttributes) {
        if (($releasesAttributes -band [System.IO.FileAttributes]::Directory) -eq 0 -or
                ($releasesAttributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
            return "$releases is not a plain directory"
        }
        foreach ($entry in [System.IO.DirectoryInfo]::new($releases).EnumerateFileSystemInfos()) {
            if (($entry.Attributes -band [System.IO.FileAttributes]::Directory) -eq 0 -or
                    ($entry.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
                return "$($entry.FullName) is not a plain release directory"
            }
            $held++
            $kind = Get-ManifestRehearsal $entry.FullName
            if ($false -eq $kind) { return "release $($entry.Name) is a production release (its manifest says rehearsal: false)" }
            if ($null -eq $kind) { return "release $($entry.Name) has no readable manifest with a rehearsal property" }
        }
    }
    foreach ($name in 'current', 'previous') {
        $link = Join-Path $ProdRootFull $name
        $attributes = Get-LinkAttributes $link
        if ($null -eq $attributes) { continue }
        if (($attributes -band [System.IO.FileAttributes]::ReparsePoint) -eq 0) { return "$link exists but is not a junction" }
        $target = [System.IO.DirectoryInfo]::new($link).LinkTarget
        if (-not $target) { return "$link is a reparse point with no readable target" }
        foreach ($prefix in '\\?\', '\??\') { if ($target.StartsWith($prefix)) { $target = $target.Substring($prefix.Length) } }
        $target = [System.IO.Path]::GetFullPath($target).TrimEnd('\')
        if (-not (Test-SamePath ([System.IO.Path]::GetDirectoryName($target)) $releases) -or
                [System.IO.Path]::GetFileName($target) -notmatch $SAFE_NAME) {
            return "$link names $target, which is not a release of this root"
        }
        if ($null -eq (Get-LinkAttributes $target)) { return "$link names $target, which does not exist" }
        if ((Get-ManifestRehearsal $target) -ne $true) { return "$link names $target, which is not a valid rehearsal release" }
    }
    $instance = Join-Path $ProdRootFull 'instance'
    $config = Join-Path $instance 'runtime.local.json'
    $instanceAttributes = Get-LinkAttributes $instance
    if ($null -ne $instanceAttributes -and ($instanceAttributes -band [System.IO.FileAttributes]::Directory) -eq 0) {
        return "$instance is not a directory"
    }
    if ($null -ne $instanceAttributes -and $null -ne (Get-LinkAttributes $config)) {
        $doc = Read-JsonData $config
        if ($null -eq $doc) { return "the instance configuration $config is not a readable JSON object" }
        # The same reading as Get-StateRoot: a configuration that names no
        # absolute paths.data_dir is invalid here too.
        $paths = $doc['paths']
        $dataDir = if ($paths -is [System.Collections.IDictionary]) { $paths['data_dir'] } else { $null }
        if ($dataDir -isnot [string] -or -not $dataDir -or -not [System.IO.Path]::IsPathFullyQualified($dataDir)) {
            return "the instance configuration $config names no absolute paths.data_dir"
        }
        $marker = Find-ProductiveMarkerEntry $dataDir
        if ($marker) { return "the instance configuration $config binds the state root $dataDir, governed by the productive marker $marker" }
    }
    if ($held -eq 0) {
        # No release (no releases folder, or an empty one) but a journal or
        # handover/adoption records: what is left of production authority.
        foreach ($record in (Join-Path $ProdRootFull $JOURNAL_NAME), (Get-HandoverDir $ProdRootFull)) {
            if ($null -ne (Get-LinkAttributes $record)) { return "$ProdRootFull holds no release but carries $record" }
        }
    }
    return $null
}

function Assert-RehearsalTargetAllowed([string]$ProdRootFull) {
    <# Refuses, before anything is changed, a rehearsal release at a root that
       shows production evidence (Get-RehearsalTargetProblem). #>
    $problem = try {
        Get-RehearsalTargetProblem $ProdRootFull
    } catch {
        if (Test-Refused $_) { throw }
        "$ProdRootFull cannot be read completely ($(@("$($_.Exception.Message)" -split '\r?\n')[0]))"
    }
    if ($problem) {
        Stop-Refused "a rehearsal release is never materialized or activated at a root that shows production authority: $problem; nothing was changed"
    }
}

function Assert-RehearsalAuthorityEarly([string]$ProdRootFull, [string[]]$Ids, [string[]]$Junctions = @(),
                                       [switch]$JournalOldCurrent) {
    <# The same guard before the release lock is taken: when the release a
       tool is about to make current (an id, or the leaf a named junction
       points at), or a pending journal's target, is a rehearsal by its
       manifest (read as data), the root must allow it. A pending journal (any
       step but done; a finished one stays on disk and names nothing to come)
       adds its target, the release a resume makes current; with
       -JournalOldCurrent (switch-back) also its old_current, what `previous`
       names once that resume finished and so what switch-back then makes
       current. Nothing here refuses a damaged junction or journal: the
       tool's own checks do that. Assert-CutoverPreconditions repeats it on
       the verified manifest. #>
    $journal = Read-JsonRecord (Join-Path $ProdRootFull $JOURNAL_NAME)
    $targets = @($Ids)
    if ($null -ne $journal -and $journal['step'] -is [string] -and $journal['step'] -cne 'done') {
        foreach ($key in @('target') + @(if ($JournalOldCurrent) { 'old_current' })) {
            if ($journal[$key] -is [string]) { $targets += $journal[$key] }
        }
    }
    foreach ($name in $Junctions) {
        try {
            $linkTarget = [System.IO.DirectoryInfo]::new((Join-Path $ProdRootFull $name)).LinkTarget
            if ($linkTarget) { $targets += [System.IO.Path]::GetFileName($linkTarget.TrimEnd('\')) }
        } catch {
            continue
        }
    }
    foreach ($id in $targets) {
        if (-not $id -or $id -notmatch $SAFE_NAME) { continue }
        if ((Get-ManifestRehearsal (Join-Path (Join-Path $ProdRootFull 'releases') $id)) -eq $true) {
            Assert-RehearsalTargetAllowed $ProdRootFull
            return
        }
    }
}

function Test-ProductiveStateEvidence([string]$ProdRootFull) {
    <# Positive production evidence of the state binding: the instance
       configuration names a state root (Get-StateRoot) that carries a valid
       productive marker of its own (Get-ProductiveMarkerProblem) -- the
       tools' existing data-only readings, unchanged. Anything unreadable,
       damaged or absent is no evidence ($false); it never grants. #>
    try {
        return $null -eq (Get-ProductiveMarkerProblem (Get-StateRoot $ProdRootFull))
    } catch {
        return $false
    }
}

function Get-ProductionTargetProblem([string]$ProdRootFull, [string]$Target = '') {
    <# Why a NEW production release may not be materialized or made current at
       $ProdRootFull, or $null. The PL invariant, the other direction of
       Get-RehearsalTargetProblem: judged by what the root holds, never by its
       name. Refused: (a) a release under releases\ whose manifest -- read
       through a junction too -- says rehearsal: true; (b) current or previous
       naming a release whose manifest says rehearsal: true; (c) a release
       that cannot be classified (not a plain directory, or no readable
       manifest with a boolean rehearsal), or a current/previous that is no
       junction to a release of this root with such a manifest (F85), at a
       root without positive
       production evidence -- a manifest saying rehearsal: false, or a valid
       productive marker on the state root its instance binds
       (Test-ProductiveStateEvidence). releases\ itself not a plain directory
       is unclassifiable as well; behind a junction its entries are still
       read for (a), but none of them is this root's evidence. $Target, the
       release a cut-over is about to make current, is never its own evidence
       (names compared as Windows does, case ignored). The evidence only classifies the root; it
       replaces no other check. Allowed: an absent or empty root, production
       releases only, production evidence beside damaged releases. Reads data
       only (no Python of any release). #>
    if ($null -eq (Get-LinkAttributes $ProdRootFull)) { return $null }
    $releases = Join-Path $ProdRootFull 'releases'
    $releasesAttributes = Get-LinkAttributes $releases
    $unclassified = $null
    $production = $false
    $foreign = $false
    if ($null -ne $releasesAttributes -and ($releasesAttributes -band [System.IO.FileAttributes]::Directory) -eq 0) {
        $unclassified = "$releases is not a plain directory"
    } elseif ($null -ne $releasesAttributes) {
        if (($releasesAttributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
            $unclassified = "$releases is not a plain directory (a reparse point)"
            $foreign = $true
        }
        foreach ($entry in [System.IO.DirectoryInfo]::new($releases).EnumerateFileSystemInfos()) {
            $kind = Get-ManifestRehearsal $entry.FullName
            if ($true -eq $kind) { return "release $($entry.Name) is a rehearsal release (its manifest says rehearsal: true)" }
            if (($entry.Attributes -band [System.IO.FileAttributes]::Directory) -eq 0 -or
                    ($entry.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
                if (-not $unclassified) { $unclassified = "$($entry.FullName) is not a plain release directory" }
                continue
            }
            if ($false -eq $kind) {
                if (-not $foreign -and $entry.Name -ine $Target) { $production = $true }
                continue
            }
            if (-not $unclassified) { $unclassified = "release $($entry.Name) has no readable manifest with a boolean rehearsal property" }
        }
    }
    foreach ($name in 'current', 'previous') {
        # (b) The manifest behind the pointer, read through it (junction or
        # folder alike). (c) A pointer that is present but no junction to a
        # release of this root with a readable manifest carrying a boolean
        # rehearsal is unclassifiable, never an empty root (F85); the
        # activation and recovery guards (Get-ReleaseJunction) stay binding.
        $link = Join-Path $ProdRootFull $name
        $attributes = Get-LinkAttributes $link
        if ($null -eq $attributes) { continue }
        $kind = Get-ManifestRehearsal $link
        if ($true -eq $kind) { return "$link names a rehearsal release (the manifest behind it says rehearsal: true)" }
        $ofThisRoot = $false
        if (($attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0 -and $null -ne $kind) {
            $linkTarget = [System.IO.DirectoryInfo]::new($link).LinkTarget
            if ($linkTarget) {
                foreach ($prefix in '\\?\', '\??\') { if ($linkTarget.StartsWith($prefix)) { $linkTarget = $linkTarget.Substring($prefix.Length) } }
                if ([System.IO.Path]::IsPathFullyQualified($linkTarget)) {
                    $linkTarget = [System.IO.Path]::GetFullPath($linkTarget).TrimEnd('\')
                    $ofThisRoot = (Test-SamePath ([System.IO.Path]::GetDirectoryName($linkTarget)) $releases) -and
                        [System.IO.Path]::GetFileName($linkTarget) -match $SAFE_NAME
                }
            }
        }
        if (-not $ofThisRoot -and -not $unclassified) {
            $unclassified = "$link is not a junction to a release of this root with a readable manifest carrying a boolean rehearsal"
        }
    }
    if ($unclassified -and -not $production -and -not (Test-ProductiveStateEvidence $ProdRootFull)) {
        return ("$unclassified, and the root shows no production evidence (no manifest saying rehearsal: false, " +
            'no valid productive marker on the state root its instance binds)')
    }
    return $null
}

function Assert-ProductionTargetAllowed([string]$ProdRootFull, [string]$Target = '', [string]$Changed = 'nothing was changed') {
    <# Refuses a new production materialization or cut-over (of $Target) at a
       root that holds rehearsal releases or cannot be classified
       (Get-ProductionTargetProblem). A root that cannot be read completely is
       refused too: a refusal may rest on suspicion, authority never.
       $Changed names truthfully what this run already changed. #>
    $problem = try {
        Get-ProductionTargetProblem $ProdRootFull $Target
    } catch {
        if (Test-Refused $_) { throw }
        "$ProdRootFull cannot be read completely ($(@("$($_.Exception.Message)" -split '\r?\n')[0]))"
    }
    if ($problem) {
        Stop-Refused ("a production release is never materialized or activated at a root that holds rehearsal releases " +
            "or cannot be classified: $problem; $Changed")
    }
}

# --------------------------------------------------------------------------- #
# Junctions
# --------------------------------------------------------------------------- #

function Get-LinkAttributes([string]$Path) {
    <# Attributes of the entry itself, or $null when there is none. A junction
       whose target is gone still exists; Test-Path would call it absent. #>
    try {
        return [System.IO.File]::GetAttributes($Path)
    } catch [System.IO.FileNotFoundException], [System.IO.DirectoryNotFoundException] {
        return $null
    }
}

function Get-ReleaseJunction([string]$ProdRootFull, [string]$Name) {
    <# The release id `current` / `previous` points at, or $null when the
       junction does not exist. Anything that is not a junction into
       <ProdRoot>\releases\<id> is refused. #>
    $link = Join-Path $ProdRootFull $Name
    $attributes = Get-LinkAttributes $link
    if ($null -eq $attributes) { return $null }
    if (($attributes -band [System.IO.FileAttributes]::ReparsePoint) -eq 0) {
        Stop-Refused "$link exists but is not a junction"
    }
    $target = [System.IO.DirectoryInfo]::new($link).LinkTarget
    if (-not $target) { Stop-Refused "$link is a reparse point with no readable target" }
    $target = [System.IO.Path]::GetFullPath($target).TrimEnd('\')
    $releases = Join-Path $ProdRootFull 'releases'
    $parent = [System.IO.Path]::GetDirectoryName($target)
    $id = [System.IO.Path]::GetFileName($target)
    if (-not [string]::Equals($parent, $releases, [System.StringComparison]::OrdinalIgnoreCase) -or $id -notmatch $SAFE_NAME) {
        Stop-Refused "$link points outside $releases ($target)"
    }
    return $id
}

function Set-ReleaseJunction([string]$ProdRootFull, [string]$Name, [string]$Id) {
    <# Re-point by remove + create, never in place. Removing deletes the link
       only, never the release behind it; a real directory under the link's
       name is refused rather than deleted. Idempotent: the same call twice
       leaves the same junction. #>
    $link = Join-Path $ProdRootFull $Name
    $target = Join-Path (Join-Path $ProdRootFull 'releases') $Id
    $attributes = Get-LinkAttributes $link
    if ($null -ne $attributes) {
        if (($attributes -band [System.IO.FileAttributes]::ReparsePoint) -eq 0) {
            throw "refusing to remove ${link}: it is a real directory, not a junction"
        }
        [System.IO.Directory]::Delete($link, $false)
    }
    New-Item -ItemType Junction -Path $link -Target $target | Out-Null
}

# --------------------------------------------------------------------------- #
# The release fence
# --------------------------------------------------------------------------- #

function New-AttemptId([string]$Name) {
    <# `<yyyyMMddTHHmmssZ>-<name>-<8 hex>`: the release flow's receipt name,
       the attempt a lock without a receipt names, and the id of a cut-over
       or thaw record. #>
    $stamp = [DateTime]::UtcNow.ToString("yyyyMMdd'T'HHmmss'Z'", [System.Globalization.CultureInfo]::InvariantCulture)
    return "$stamp-$Name-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
}

function Enter-ReleaseLock([string]$ProdRootFull, [string]$Op, [string]$Tag, [string]$AttemptId = '') {
    <# CreateNew is the exclusion. A lock left by a crash is never broken here:
       only the PL can tell it from a running operation. Returns @{Path;
       Token; AttemptId}; the token hands the lock to a child tool (activate
       -ReleaseLock). Keys: pid, op, tag, host, started_at, token, attempt_id
       (the closed set persistence's release admission reads). The release
       flow passes its receipt's attempt id; a tool without a receipt
       (activate, switch-back) gets `<stamp>-<op>-<8 hex>`, naming no receipt. #>
    $path = Join-Path $ProdRootFull $RELEASE_LOCK_NAME
    $token = [guid]::NewGuid().ToString('N')
    if (-not $AttemptId) { $AttemptId = New-AttemptId $Op }
    $doc = [ordered]@{ pid = $PID; op = $Op; tag = $Tag; host = [Environment]::MachineName
                       started_at = (Get-UtcStamp); token = $token; attempt_id = $AttemptId }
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
    return @{ Path = $path; Token = $token; AttemptId = $AttemptId }
}

function Assert-ReleaseLockHeld([string]$ProdRootFull, [string]$Token) {
    <# The lock is this operation's: its token, written by this process or by
       the parent that handed it over. A token alone could be copied from the
       file; the pid ties it to the live owner. #>
    $path = Join-Path $ProdRootFull $RELEASE_LOCK_NAME
    $text = try { [System.IO.File]::ReadAllText($path, $script:UTF8) } catch { $null }
    if ($null -eq $text) { Stop-Refused "the release lock $path is not held by this operation (it is missing)" }
    $doc = try { $text | ConvertFrom-Json -AsHashtable } catch { $null }
    $owners = @($PID)
    $parent = try { (Get-Process -Id $PID).Parent } catch { $null }
    if ($parent) { $owners += $parent.Id }
    if ($doc -isnot [System.Collections.IDictionary] -or -not $Token -or [string]$doc['token'] -cne $Token -or
            $owners -notcontains [int]$doc['pid']) {
        Stop-Refused ("a release operation holds $path ($($text.Trim())). If no release operation is running " +
            "(check that pid), delete that file by hand and start again; it is never removed automatically")
    }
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
       different root: a git checkout -- production roots never carry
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
    <# Every writer of this ProdRoot outside this process's own ancestry. The
       process table not being readable is a refusal, never an empty list. #>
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
    # A process shows no command line while it exits and while it is still
    # being created: re-ask a few times. One that has exited is dropped; one
    # whose command line has become readable is judged on it; any other stays.
    for ($round = 0; $round -lt 3 -and @($found | Where-Object Kind -eq 'unknown').Count -gt 0; $round++) {
        Start-Sleep -Milliseconds 300
        $found = @(foreach ($item in $found) {
            if ($item.Kind -ne 'unknown') { $item; continue }
            if (Test-ProcessGone $item.Pid) { continue }
            $now = @(Get-CimInstance Win32_Process -Filter "ProcessId=$($item.Pid)" -ErrorAction SilentlyContinue |
                Where-Object { [uint32]$_.ProcessId -eq [uint32]$item.Pid }) | Select-Object -First 1
            if ($null -eq $now -or [string]::IsNullOrWhiteSpace([string]$now.CommandLine)) { $item; continue }
            $kind = Get-WriterVerdict $now $context
            if ($kind) { [pscustomobject]@{ Kind = $kind; Pid = $now.ProcessId; Name = $now.Name; CommandLine = $now.CommandLine } }
        })
    }
    return $found
}

# The process kinds that can reach a root: interpreter (python*), shell
# (pwsh, powershell, cmd: the forwarders), Caddy, the Epoptis
# Observer, the tunnel client, MCP clients (Claude, and node, which runs the
# Claude Desktop MCP servers setup.ps1 installs Node.js for) and ssh (the
# device deploy). Matched on the image name, case ignored.
$ROOT_PROCESS_KINDS = [ordered]@{
    '^python\w*\.exe$' = 'interpreter'; '^(pwsh|powershell|cmd)\.exe$' = 'shell'; '^caddy\.exe$' = 'Caddy'
    '^epoptis-observer\.exe$' = 'Observer'; '^tunnel-client\.exe$' = 'tunnel client'; '^(claude|node)\.exe$' = 'MCP client'
    '^ssh\.exe$' = 'ssh'
}

function Get-RootProcessKind([string]$Name) {
    foreach ($pattern in $ROOT_PROCESS_KINDS.Keys) { if ($Name -imatch $pattern) { return $ROOT_PROCESS_KINDS[$pattern] } }
    return $null
}

function Test-TextNamesRoot([string]$Text, [string[]]$Roots) {
    <# Whether $Text names one of $Roots (either slash, case ignored) as a
       whole path component: the root followed by a separator, a quote,
       whitespace or the end -- `<root>2` is another root. #>
    foreach ($root in $Roots) {
        foreach ($needle in @($root, $root.Replace('\', '/'))) {
            $at = $Text.IndexOf($needle, [System.StringComparison]::OrdinalIgnoreCase)
            while ($at -ge 0) {
                $next = $at + $needle.Length
                if ($next -ge $Text.Length -or $Text[$next] -in [char[]]@('\', '/', '"', "'", ' ', "`t")) { return $true }
                $at = $Text.IndexOf($needle, $at + 1, [System.StringComparison]::OrdinalIgnoreCase)
            }
        }
    }
    return $false
}

function Get-RootReachingProcesses([string[]]$Roots) {
    <# The current user's processes of the kinds of $ROOT_PROCESS_KINDS,
       outside this process's own tree (its ancestors and its descendants),
       whose image path or command line names one of $Roots, and those whose
       command line cannot be read: each @{Kind; Pid; Name; Why}. The process
       table not being readable is a refusal, never an empty list. A command
       line read as empty is asked again a few times (a process shows none
       while it is created or exits); one proven ended is dropped, one whose
       re-query fails or finds nothing stays a finding. Whose a
       process is, is asked only for these findings (GetOwnerSid): another
       identity's is dropped. One whose owner this identity may not read (an
       elevated process of the same account among them) is dropped only when
       its command line cannot be read either -- nothing then ties it to this
       identity or to a root; with a command line naming a root it stays a
       finding. #>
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
    # Descendants, from this process down only (an ancestor's other children
    # are not this run's): a child names its parent and was created after it
    # (a reused pid's "children" are older than it).
    $below = [System.Collections.Generic.HashSet[uint32]]::new()
    [void]$below.Add([uint32]$PID)
    $grown = $true
    while ($grown) {
        $grown = $false
        foreach ($process in $table) {
            $pidValue = [uint32]$process.ProcessId
            if ($below.Contains($pidValue)) { continue }
            $parent = $byId[[uint32]$process.ParentProcessId]
            if ($null -eq $parent -or -not $below.Contains([uint32]$parent.ProcessId) -or [uint32]$parent.ProcessId -eq $pidValue) { continue }
            if ($null -eq $parent.CreationDate -or $null -eq $process.CreationDate -or $process.CreationDate -lt $parent.CreationDate) { continue }
            [void]$below.Add($pidValue); $grown = $true
        }
    }
    foreach ($pidValue in $below) { [void]$own.Add($pidValue) }
    $judge = {
        param($Process)
        $kind = Get-RootProcessKind ([string]$Process.Name)
        if (-not $kind) { return }
        $line = [string]$Process.CommandLine
        if ([string]::IsNullOrWhiteSpace($line)) { return [pscustomobject]@{ Kind = $kind; Pid = $Process.ProcessId; Name = $Process.Name; Why = 'its command line cannot be read' } }
        if (Test-TextNamesRoot "$($Process.ExecutablePath) $line" $Roots) {
            return [pscustomobject]@{ Kind = $kind; Pid = $Process.ProcessId; Name = $Process.Name; Why = "it names the root: $line" }
        }
        return
    }
    $found = @(foreach ($process in $table) {
        if ($own.Contains([uint32]$process.ProcessId)) { continue }
        & $judge $process
    })
    # A finding leaves only on proof: the process has ended (Test-ProcessGone,
    # or its pid now names a younger process -- that one is judged in its
    # place), or a re-read shows a command line that names no root. A re-query
    # that fails or finds no row proves nothing: the finding stays.
    for ($round = 0; $round -lt 3 -and @($found | Where-Object { $_.Why -ceq 'its command line cannot be read' }).Count -gt 0; $round++) {
        Start-Sleep -Milliseconds 300
        $found = @(foreach ($item in $found) {
            if ($item.Why -cne 'its command line cannot be read') { $item; continue }
            if (Test-ProcessGone $item.Pid) { continue }
            $now = try {
                @(Get-CimInstance Win32_Process -Filter "ProcessId=$($item.Pid)" -ErrorAction Stop |
                    Where-Object { [uint32]$_.ProcessId -eq [uint32]$item.Pid }) | Select-Object -First 1
            } catch { $null }
            if ($null -eq $now) { $item; continue }
            & $judge $now
        })
    }
    $me = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    return @(foreach ($item in $found) {
        if (Test-ProcessGone $item.Pid) { continue }
        $record = $byId[[uint32]$item.Pid]
        $owner = try { Invoke-CimMethod -InputObject $record -MethodName GetOwnerSid -ErrorAction Stop } catch { $null }
        $readable = $null -ne $owner -and $owner.ReturnValue -eq 0
        if ($readable -and $owner.Sid -cne $me) { continue }
        if (-not $readable -and $item.Why -ceq 'its command line cannot be read') { continue }
        $item
    })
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

function Get-HolderProblems($Stores, [switch]$AbsentIsFree) {
    <# Every DbSpec file must be FREE, every sidecar FREE or ABSENT. The
       snapshot stage needs the store itself; a pointer switch only needs
       nobody holding it, so -AbsentIsFree lets a missing DbSpec file pass. #>
    $problems = foreach ($name in $Stores.Keys) {
        $db = $Stores[$name].db
        foreach ($suffix in @('') + $SIDECARS) {
            $path = "$db$suffix"
            $hold = Get-FileHold $path
            if ($hold -eq 'FREE' -or ($hold -eq 'ABSENT' -and ($suffix -or $AbsentIsFree))) { continue }
            "$path $hold"
        }
    }
    return @($problems)
}

# --------------------------------------------------------------------------- #
# Store generations: capability, FREEZE, end before SWITCH
# --------------------------------------------------------------------------- #
#
# The same rules as persistence store_generation (tree_is_capable,
# is_base_store, freeze record v1); the Python reader of a record this file
# writes is store_generation.read_freeze_record.

$CAPABILITY_RELATIVE = 'tools\release\store-generations.v1'
$GENERATION_ROLES = @('access', 'assessment', 'governance', 'registry')
$FREEZE_DIR = 'generation-frozen'
$FREEZE_KIND = 'gepetto.generation-freeze'
$BASE_GENERATION = 'base'
$GENERATION_RECORD = 'generation.json'
# Directly below <state root>\<role>\: what a pre-generation release wrote for
# its store (store_generation.is_base_store).
$ROLE_SUBDIRS = @{ registry = 'backups'; access = 'pending_payloads' }
$BASE_PATTERNS = @('recovery_breaker.*.json', 'panic_recovery.*.marker')

function Test-StoreGenerationsCapable([string]$ReleaseDir) {
    <# True iff the tree carries the capability file. Fail closed, as
       tree_is_capable: only a definite "no such entry" is absence. #>
    $path = Join-Path $ReleaseDir $CAPABILITY_RELATIVE
    try {
        [void][System.IO.File]::GetAttributes($path)
        return $true
    } catch [System.IO.FileNotFoundException], [System.IO.DirectoryNotFoundException] {
        return $false
    } catch {
        return $true
    }
}

function Get-FreezeRecordPath([string]$ProdRootFull, [string]$Generation) {
    return Join-Path (Join-Path (Join-Path $ProdRootFull $RECEIPT_DIR) $FREEZE_DIR) "$Generation.json"
}

function Test-BaseStoreName([string]$Role, [string]$First) {
    $name = $First.ToLowerInvariant()
    foreach ($suffix in @('') + $SIDECARS) { if ($name -ceq "$Role.db$suffix") { return $true } }
    if ($name -ceq 'snapshots' -or ($ROLE_SUBDIRS.ContainsKey($Role) -and $name -ceq $ROLE_SUBDIRS[$Role])) { return $true }
    foreach ($pattern in $BASE_PATTERNS) { if ($name -like $pattern) { return $true } }
    return $false
}

function Get-GenerationFiles([string]$Source, [string]$Generation) {
    <# Every file of the outgoing generation as @{Role; Name; Path}: for `base`
       the base-store entries of the four role directories under the state
       root $Source; for a release id every file of the generation directory
       $Source but its generation.json. Names are relative to the role
       directory with forward slashes. A reparse point is an error. #>
    $files = [System.Collections.Generic.List[object]]::new()
    $walk = {
        param([string]$Role, [string]$Directory, [string]$Prefix)
        foreach ($item in @(Get-ChildItem -LiteralPath $Directory -Force -ErrorAction Stop)) {
            if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) { throw "$($item.FullName) is a reparse point" }
            $name = if ($Prefix) { "$Prefix/$($item.Name)" } else { $item.Name }
            if ($item.PSIsContainer) { & $walk $Role $item.FullName $name } else {
                $files.Add([pscustomobject]@{ Role = $Role; Name = $name; Path = $item.FullName })
            }
        }
    }
    foreach ($role in $GENERATION_ROLES) {
        $dir = Join-Path $Source $role
        if (-not (Test-Path -LiteralPath $dir -PathType Container)) { continue }
        foreach ($item in @(Get-ChildItem -LiteralPath $dir -Force -ErrorAction Stop)) {
            if ($Generation -ceq $BASE_GENERATION -and -not (Test-BaseStoreName $role $item.Name)) { continue }
            if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) { throw "$($item.FullName) is a reparse point" }
            if ($item.PSIsContainer) { & $walk $role $item.FullName $item.Name } else {
                $files.Add([pscustomobject]@{ Role = $role; Name = $item.Name; Path = $item.FullName })
            }
        }
    }
    if ($Generation -cne $BASE_GENERATION) {
        foreach ($item in @(Get-ChildItem -LiteralPath $Source -Force -ErrorAction Stop)) {
            if ($item.Name -ceq $GENERATION_RECORD -or ($item.PSIsContainer -and $item.Name -cin $GENERATION_ROLES)) { continue }
            throw "$($item.FullName) is neither the generation record nor a role directory"
        }
    }
    return , $files
}

function Test-ToleratedSidecar([string]$Name, [long]$Bytes) {
    <# Not listed in a freeze record: SQLite's own sidecars of a store at rest. #>
    $lower = $Name.ToLowerInvariant()
    return $lower.EndsWith('-shm') -or ($lower.EndsWith('-wal') -and $Bytes -eq 0)
}

function Get-StreamSha256Hex([System.IO.Stream]$Stream) {
    $Stream.Position = 0
    return [System.Convert]::ToHexString([System.Security.Cryptography.SHA256]::HashData($Stream)).ToLowerInvariant()
}

function Write-FreezeRecord([string]$Path, [string]$Generation, [string]$AttemptId, [bool]$Complete, $Files, [switch]$Replace) {
    $doc = [ordered]@{
        kind = $FREEZE_KIND; schema_version = 1; generation = $Generation
        operation = [ordered]@{ kind = $script:GenerationFreeze.OperationKind; id = $AttemptId }
        frozen_at = $script:GenerationFreeze.FrozenAt; complete = $Complete
        files = [System.Collections.Generic.List[object]]::new()
    }
    foreach ($file in $Files) { $doc.files.Add($file) }
    Write-DurableFile $Path (($doc | ConvertTo-Json -Depth 8) + "`n") -Replace:$Replace
}

function Enter-GenerationFreeze([string]$ProdRootFull, [string]$Source, [string]$Generation, [string]$AttemptId,
                                [string]$OperationKind = 'release', [switch]$AsFound, [switch]$ReplaceStale) {
    <# FREEZE steps 2-5 on a folded outgoing generation (step 1, the fold, is
       the caller's, on the outgoing release's interpreter):
       2. the freeze record, complete=false and no files, written durably --
          from here admission refuses the frozen generation;
       3. every generation file opened read-only with share-read, the handles
          kept: a file anyone holds for writing ends the attempt; while held,
          nobody can write it and any byte reader can still read it;
       4. at rest: a -wal with content, a -journal, a recovery breaker or a
          PANIC marker ends the attempt; no remedy is attempted;
       5. every file hashed through its own handle, the record completed
          durably.
       State in $script:GenerationFreeze (Path, Written, Complete, Sha256,
       Handles, Source, Generation); Exit-GenerationFreeze releases the
       handles. Throws on every failure; the record, once written, stays.
       -OperationKind names the record's operation (release | cutover).
       -AsFound (a standalone cut-over): step 4 is skipped --
       every file, a -wal with content or a recovery marker included, is
       recorded as found; a file held for writing still refuses. #>
    $record = Get-FreezeRecordPath $ProdRootFull $Generation
    $script:GenerationFreeze = [pscustomobject]@{
        Path = $record; Written = $false; Complete = $false; Sha256 = $null; Generation = $Generation
        Source = $Source; FrozenAt = (Get-UtcStamp); Handles = [System.Collections.Generic.List[System.IO.FileStream]]::new()
        Files = @(); OperationKind = $OperationKind
    }
    $dir = [System.IO.Path]::GetDirectoryName($record)
    if (-not (Test-Path -LiteralPath $dir -PathType Container)) { New-Item -ItemType Directory -Path $dir | Out-Null }
    if ((Test-Path -LiteralPath $record) -and $ReplaceStale -and $Generation -ceq $BASE_GENERATION) {
        # A pre-generation tool returned onto the base and left this record:
        # stale. The confirmation named it; FREEZE replaces it.
        Remove-Item -LiteralPath $record -Force -ErrorAction Stop
        Write-Host "[freeze] the stale base freeze record $record is replaced"
    }
    if (Test-Path -LiteralPath $record) {
        throw "the outgoing generation $Generation is already frozen ($record); this attempt froze nothing and removes nothing"
    }
    Write-FreezeRecord $record $Generation $AttemptId $false @()
    $script:GenerationFreeze.Written = $true
    $files = Get-GenerationFiles $Source $Generation
    foreach ($file in $files) {
        try {
            $stream = [System.IO.File]::Open($file.Path, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::Read)
        } catch [System.IO.IOException] {
            if (($_.Exception.HResult -band 0xFFFF) -in $HELD_CODES) { throw "$($file.Path) is held for writing; the outgoing generation is not at rest" }
            throw "$($file.Path) cannot be opened read-only ($($_.Exception.Message))"
        }
        $script:GenerationFreeze.Handles.Add($stream)
        $file | Add-Member -NotePropertyName Stream -NotePropertyValue $stream
    }
    $script:GenerationFreeze.Files = @($files)
    foreach ($file in $(if ($AsFound) { @() } else { $files })) {
        $lower = $file.Name.ToLowerInvariant()
        $leaf = ($lower -split '/')[-1]
        if ($lower.EndsWith('-wal') -and $file.Stream.Length -gt 0) { throw "$($file.Path) holds $($file.Stream.Length) bytes of WAL: the store is not at rest" }
        if ($lower.EndsWith('-journal')) { throw "$($file.Path) is a rollback journal: the store is not at rest" }
        foreach ($pattern in $BASE_PATTERNS) {
            if ($leaf -like $pattern) { throw "$($file.Path) is a recovery marker: the store is not at rest" }
        }
    }
    $entries = [System.Collections.Generic.List[object]]::new()
    foreach ($file in $files) {
        if (-not $AsFound -and (Test-ToleratedSidecar $file.Name $file.Stream.Length)) { continue }
        $entries.Add([ordered]@{ role = $file.Role; name = $file.Name; bytes = $file.Stream.Length; sha256 = (Get-StreamSha256Hex $file.Stream) })
    }
    Write-FreezeRecord $record $Generation $AttemptId $true $entries -Replace
    $script:GenerationFreeze.Complete = $true
    $script:GenerationFreeze.Sha256 = Get-Sha256Hex $record
    return $script:GenerationFreeze
}

function Get-HeldFreezeDifferences {
    <# Frozen integrity of the outgoing generation through the handles FREEZE
       keeps (before the cut-over): the record file is still the one
       the receipt binds, every listed file is held and hashes to its entry
       through its own handle, no held file outside the record is more than a
       tolerated sidecar, and no file has appeared beside them. Returns the
       differences (empty: frozen integrity holds). #>
    $freeze = $script:GenerationFreeze
    $lines = [System.Collections.Generic.List[string]]::new()
    if ($null -eq $freeze -or -not $freeze.Complete -or $freeze.Handles.Count -eq 0) {
        $lines.Add('the outgoing generation is not held by a complete FREEZE')
        return [string[]]$lines
    }
    try {
        if ((Get-Sha256Hex $freeze.Path) -cne $freeze.Sha256) { $lines.Add("the freeze record $($freeze.Path) changed") }
        $doc = [System.IO.File]::ReadAllText($freeze.Path, $script:UTF8) | ConvertFrom-Json -AsHashtable
    } catch {
        $lines.Add("the freeze record $($freeze.Path) is unreadable ($($_.Exception.Message))")
        return [string[]]$lines
    }
    $held = @{}
    foreach ($file in $freeze.Files) { $held["$($file.Role)/$($file.Name)".ToLowerInvariant()] = $file }
    foreach ($entry in @($doc['files'])) {
        $key = "$($entry['role'])/$($entry['name'])".ToLowerInvariant()
        $file = $held[$key]
        $held.Remove($key)
        if ($null -eq $file) { $lines.Add("$($entry['role'])/$($entry['name']): not held"); continue }
        if ($file.Stream.Length -ne [long]$entry['bytes']) {
            $lines.Add("$($entry['role'])/$($entry['name']): $($file.Stream.Length) bytes, recorded $($entry['bytes'])"); continue
        }
        $sha = Get-StreamSha256Hex $file.Stream
        if ($sha -cne $entry['sha256']) { $lines.Add("$($entry['role'])/$($entry['name']): sha256 $sha, recorded $($entry['sha256'])") }
    }
    foreach ($key in @($held.Keys | Sort-Object)) {
        $file = $held[$key]
        if (-not (Test-ToleratedSidecar $file.Name $file.Stream.Length)) { $lines.Add("$($file.Role)/$($file.Name): held but not in the record") }
    }
    $paths = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
    foreach ($file in $freeze.Files) { [void]$paths.Add($file.Path) }
    try {
        foreach ($file in (Get-GenerationFiles $freeze.Source $freeze.Generation)) {
            if ($paths.Contains($file.Path)) { continue }
            $bytes = (Get-Item -LiteralPath $file.Path -Force).Length
            if (-not (Test-ToleratedSidecar $file.Name $bytes)) { $lines.Add("$($file.Role)/$($file.Name): appeared after FREEZE") }
        }
    } catch {
        $lines.Add("the outgoing generation cannot be listed: $($_.Exception.Message)")
    }
    return [string[]]$lines
}

function Exit-GenerationFreeze {
    <# Releases every handle FREEZE keeps; idempotent. The record stays. #>
    $freeze = Get-Variable -Name GenerationFreeze -Scope Script -ValueOnly -ErrorAction SilentlyContinue
    if ($null -eq $freeze) { return }
    foreach ($stream in @($freeze.Handles)) { try { $stream.Dispose() } catch { } }
    $freeze.Handles.Clear()
}

function Get-FreezeComparison([string]$RecordPath, [string]$Source, [string]$Generation) {
    <# What the freeze record proves about the outgoing generation now:
       @{ State = PROVEN | DIFFER | NOT_PROVEN; Lines }. PROVEN: a complete
       v1 record of $Generation and every file equal to it (tolerated
       sidecars aside); DIFFER: a complete record and the listed files differ;
       NOT_PROVEN: no record, an unreadable or incomplete one. #>
    $lines = [System.Collections.Generic.List[string]]::new()
    try {
        $doc = [System.IO.File]::ReadAllText($RecordPath, $script:UTF8) | ConvertFrom-Json -AsHashtable
    } catch {
        $lines.Add("no readable freeze record at $RecordPath ($($_.Exception.Message))")
        return @{ State = 'NOT_PROVEN'; Lines = $lines }
    }
    if ($doc -isnot [System.Collections.IDictionary] -or $doc['kind'] -cne $FREEZE_KIND -or $doc['generation'] -cne $Generation -or
            $doc['complete'] -isnot [bool] -or $doc['files'] -isnot [System.Collections.IList]) {
        $lines.Add("the freeze record $RecordPath is not a v1 record of $Generation")
        return @{ State = 'NOT_PROVEN'; Lines = $lines }
    }
    if (-not $doc['complete']) {
        $lines.Add("the freeze record $RecordPath is incomplete: it lists no hashed files")
        return @{ State = 'NOT_PROVEN'; Lines = $lines }
    }
    $present = @{}
    try {
        foreach ($file in (Get-GenerationFiles $Source $Generation)) { $present["$($file.Role)/$($file.Name)".ToLowerInvariant()] = $file }
    } catch {
        $lines.Add("the outgoing generation cannot be listed: $($_.Exception.Message)")
        return @{ State = 'NOT_PROVEN'; Lines = $lines }
    }
    $differs = $false; $unreadable = $false
    foreach ($entry in $doc['files']) {
        $key = "$($entry['role'])/$($entry['name'])".ToLowerInvariant()
        $file = $present[$key]
        $present.Remove($key)
        if ($null -eq $file) { $lines.Add("$($entry['role'])/$($entry['name']): missing"); $differs = $true; continue }
        $bytes = (Get-Item -LiteralPath $file.Path -Force).Length
        if ($bytes -ne [long]$entry['bytes']) { $lines.Add("$($entry['role'])/$($entry['name']): $bytes bytes, recorded $($entry['bytes'])"); $differs = $true; continue }
        # A file that cannot be read proves nothing: integrity is then not
        # proven, never equal.
        $sha = try { Get-Sha256Hex $file.Path } catch { $null }
        if ($null -eq $sha) { $lines.Add("$($entry['role'])/$($entry['name']): cannot be read"); $unreadable = $true; continue }
        if ($sha -cne $entry['sha256']) { $lines.Add("$($entry['role'])/$($entry['name']): sha256 $sha, recorded $($entry['sha256'])"); $differs = $true }
    }
    foreach ($key in @($present.Keys | Sort-Object)) {
        $file = $present[$key]
        if (-not (Test-ToleratedSidecar $file.Name (Get-Item -LiteralPath $file.Path -Force).Length)) { $lines.Add("$($file.Role)/$($file.Name): not in the record"); $differs = $true }
    }
    $state = if ($differs) { 'DIFFER' } elseif ($unreadable) { 'NOT_PROVEN' } else { 'PROVEN' }
    return @{ State = $state; Lines = $lines }
}

# --------------------------------------------------------------------------- #
# Retirement: what a successful capable release leaves behind
# --------------------------------------------------------------------------- #
#
# After a capable release, the ProdRoot keeps two trees and two generations:
# `current` and `previous` (the base layout counts as one generation while
# `previous` is pre-generation). Everything else of the release trees, the
# store generations and their freeze records -- and the base stores once
# `previous` is capable -- is listed before the confirmation and removed only
# after the started release proved its identity, re-validated first.


function Get-SealSids([string]$Release) {
    <# The SIDs of the seal's explicit Deny ACEs on a release root; the current
       account when they cannot be read. #>
    try {
        $acl = [System.IO.FileSystemAclExtensions]::GetAccessControl([System.IO.DirectoryInfo]::new($Release))
        return @($acl.GetAccessRules($true, $false, [System.Security.Principal.SecurityIdentifier]) |
            Where-Object { $_.AccessControlType -eq 'Deny' } | ForEach-Object { $_.IdentityReference.Value } |
            Select-Object -Unique)
    } catch {
        return @([System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value)
    }
}

function Get-RemoveCommand([string]$Release) {
    <# The unseal-and-remove steps of an inactive release tree as one
       command line (the SIDs: Get-SealSids). #>
    $unseal = @(Get-SealSids $Release | ForEach-Object { "icacls `"$Release`" /remove:d *$_ /t" })
    return (@($unseal) + "Remove-Item -LiteralPath `"$Release`" -Recurse -Force") -join '; '
}

function Get-RetireIdentity([string]$Path) {
    <# What an item is beyond its path: a directory by its NTFS file id,
       creation time and the sha256 of its manifest or generation record; a
       file by its file id, creation and write times, size and sha256. A
       directory replaced under the same name has another identity. #>
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
    # The NTFS file id first: a creation time can be tunnelled to an entry
    # recreated under the same name, an id cannot.
    $id = @(& fsutil file queryfileid $item.FullName 2>$null) -join ''
    $created = "$(if ($id -match '0x[0-9a-fA-F]+') { $Matches[0] } else { 'id?' });$($item.CreationTimeUtc.Ticks)"
    if ($item.PSIsContainer) {
        $marker = 'none'
        foreach ($name in $MANIFEST_NAME, $GENERATION_RECORD) {
            $file = Join-Path $Path $name
            if (Test-Path -LiteralPath $file -PathType Leaf) { $marker = "${name}:$(Get-Sha256Hex $file)"; break }
        }
        return "dir;created=$created;$marker"
    }
    return "file;created=$created;written=$($item.LastWriteTimeUtc.Ticks);bytes=$($item.Length);sha256=$(Get-Sha256Hex $Path)"
}

function Get-ReceiptFiles([string]$ProdRootFull) {
    <# The release flow's receipts in release-ops\: every *.json there except
       the cut-over and thaw records (cutover-*.json, thaw-*.json), which no
       receipt reader reads, readable or not. Any other file counts as a
       receipt, so one that cannot be read still refuses where receipts must
       be judged. #>
    return @(Get-ChildItem -LiteralPath (Join-Path $ProdRootFull $RECEIPT_DIR) -Filter '*.json' -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -notlike 'cutover-*' -and $_.Name -notlike 'thaw-*' })
}

function Get-PendingRetirement([string]$ProdRootFull, [string]$ExcludeAttempt) {
    <# The paths earlier attempts left RETENTION_PENDING (their receipts'
       generation.retire.remaining), keyed by path with the attempt id. #>
    $pending = @{}
    foreach ($file in @(Get-ReceiptFiles $ProdRootFull)) {
        if ($file.BaseName -ceq $ExcludeAttempt) { continue }
        $doc = Read-JsonData $file.FullName
        if ($doc -isnot [System.Collections.IDictionary] -or $doc['generation'] -isnot [System.Collections.IDictionary]) { continue }
        $retire = $doc['generation']['retire']
        if ($retire -isnot [System.Collections.IDictionary] -or $retire['state'] -cne 'RETENTION_PENDING') { continue }
        foreach ($path in @($retire['remaining'])) { if ($path -is [string]) { $pending[$path.ToLowerInvariant()] = $file.BaseName } }
    }
    return $pending
}

function Get-SwitchedReleaseIds([string]$ProdRootFull) {
    <# The release ids a readable receipt names as its candidate at a phase
       of SWITCHED or later: each was made current by its release attempt. A
       receipt survives a return with a pre-generation tool, which writes no
       freeze record. A receipt that cannot be read names nothing. #>
    $ids = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
    foreach ($file in @(Get-ReceiptFiles $ProdRootFull)) {
        $doc = Read-JsonData $file.FullName
        if ($doc -isnot [System.Collections.IDictionary] -or -not (Test-Text $doc['candidate'])) { continue }
        if ($SWITCHED_PHASES -ccontains $doc['phase']) {
            [void]$ids.Add([System.IO.Path]::GetFileName(([string]$doc['candidate']).TrimEnd('\')))
        }
    }
    return , $ids
}

function Get-RetirementPlan([string]$ProdRootFull, [string]$StateRoot, [string]$CandidateId, [string]$OutgoingId,
                            [string]$ExcludeAttempt = '') {
    <# The retirement list of a capable release from $OutgoingId to
       $CandidateId, as items @{ Kind; Path; Release;
       Marked; Pending; Identity }, sorted by path:
       * the tree, generation and freeze record of every release that is
         neither $CandidateId (the new current) nor $OutgoingId (the new
         previous) -- a pre-generation tree only when the outgoing release
         is capable;
       * when the outgoing release is capable: every base-store entry of the
         generation roles (Test-BaseStoreName, the closed list) and base.json;
       Marked: a generation that was active after its build (its later
       writes exist nowhere else): it has a freeze record, or a receipt
       names its release at SWITCHED or later (Get-SwitchedReleaseIds; the
       fact a pre-generation return leaves behind). Pending: the attempt that
       left it RETENTION_PENDING. Never current, previous, a shared role, the
       binding file, the marker or anything outside the closed list. #>
    $keep = @($CandidateId, $OutgoingId)
    $releases = Join-Path $ProdRootFull 'releases'
    $generations = Join-Path $StateRoot 'generations'
    $frozen = Join-Path (Join-Path $ProdRootFull $RECEIPT_DIR) $FREEZE_DIR
    $outgoingCapable = Test-StoreGenerationsCapable (Join-Path $releases $OutgoingId)
    $pending = Get-PendingRetirement $ProdRootFull $ExcludeAttempt
    $switched = Get-SwitchedReleaseIds $ProdRootFull
    $items = [System.Collections.Generic.List[object]]::new()
    $add = {
        param([string]$Kind, [string]$Path, [string]$Release, [bool]$Marked)
        $items.Add([pscustomobject]@{ Kind = $Kind; Path = $Path; Release = $Release; Marked = $Marked
                                     Pending = $pending[$Path.ToLowerInvariant()]; Identity = (Get-RetireIdentity $Path) })
    }
    $ids = [System.Collections.Generic.SortedSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
    foreach ($dir in @(Get-ChildItem -LiteralPath $releases -Directory -Force -ErrorAction SilentlyContinue)) { [void]$ids.Add($dir.Name) }
    foreach ($dir in @(Get-ChildItem -LiteralPath $generations -Directory -Force -ErrorAction SilentlyContinue)) { [void]$ids.Add($dir.Name) }
    foreach ($file in @(Get-ChildItem -LiteralPath $frozen -Filter '*.json' -File -Force -ErrorAction SilentlyContinue)) {
        if ($file.BaseName -cne $BASE_GENERATION) { [void]$ids.Add($file.BaseName) }
    }
    foreach ($id in $ids) {
        if ($keep -icontains $id) { continue }
        $tree = Join-Path $releases $id
        $generation = Join-Path $generations $id
        $record = Get-FreezeRecordPath $ProdRootFull $id
        $treeExists = Test-Path -LiteralPath $tree -PathType Container
        $capable = $treeExists -and (Test-StoreGenerationsCapable $tree)
        $hasStores = (Test-Path -LiteralPath $generation) -or (Test-Path -LiteralPath $record)
        # A pre-generation tree (no generation of its own) goes only once the
        # outgoing release is capable: until then it may run the base layout.
        if (-not $capable -and -not $hasStores -and -not $outgoingCapable) { continue }
        if ($treeExists) { & $add 'tree' $tree $id $false }
        if (Test-Path -LiteralPath $generation) {
            & $add 'generation' $generation $id ((Test-Path -LiteralPath $record) -or $switched.Contains($id))
        }
        if (Test-Path -LiteralPath $record) { & $add 'record' $record $id $false }
    }
    if ($outgoingCapable) {
        foreach ($role in $GENERATION_ROLES) {
            $dir = Join-Path $StateRoot $role
            foreach ($entry in @(Get-ChildItem -LiteralPath $dir -Force -ErrorAction SilentlyContinue)) {
                if (Test-BaseStoreName $role $entry.Name) { & $add 'base' $entry.FullName $BASE_GENERATION $false }
            }
        }
        $baseRecord = Join-Path $frozen "$BASE_GENERATION.json"
        if (Test-Path -LiteralPath $baseRecord -PathType Leaf) { & $add 'record' $baseRecord $BASE_GENERATION $false }
    }
    return , @($items | Sort-Object Path)
}

function Format-RetireItem($Item) {
    $notes = @()
    if ($Item.Marked) { $notes += 'was active after its build: its later writes exist nowhere else' }
    if ($Item.Pending) { $notes += "left RETENTION_PENDING by $($Item.Pending)" }
    return "$($Item.Kind) $($Item.Path)$(if ($notes) { " ($($notes -join '; '))" })"
}

function Test-RetireRoot($Item, [string]$ProdRootFull, [string]$StateRoot) {
    <# The item's root is exactly where its kind lives: releases\<id>,
       generations\<id>, generation-frozen\<id>.json, or a closed-list entry
       directly under <state root>\<generation role>. #>
    $full = [System.IO.Path]::GetFullPath($Item.Path).TrimEnd('\')
    $parent = [System.IO.Path]::GetDirectoryName($full)
    $leaf = [System.IO.Path]::GetFileName($full)
    switch ($Item.Kind) {
        'tree' { return $parent -ieq [System.IO.Path]::GetFullPath((Join-Path $ProdRootFull 'releases')).TrimEnd('\') }
        'generation' { return $parent -ieq [System.IO.Path]::GetFullPath((Join-Path $StateRoot 'generations')).TrimEnd('\') }
        'record' {
            return $leaf.EndsWith('.json', [StringComparison]::OrdinalIgnoreCase) -and
                $parent -ieq [System.IO.Path]::GetFullPath((Join-Path (Join-Path $ProdRootFull $RECEIPT_DIR) $FREEZE_DIR)).TrimEnd('\')
        }
        'base' {
            $role = [System.IO.Path]::GetFileName($parent)
            return ($GENERATION_ROLES -ccontains $role) -and
                [System.IO.Path]::GetDirectoryName($parent) -ieq [System.IO.Path]::GetFullPath($StateRoot).TrimEnd('\') -and
                (Test-BaseStoreName $role $leaf)
        }
    }
    return $false
}

function Find-ReparseInside([string]$Path) {
    <# The first reparse point at or below $Path, or $null. #>
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) { return $item.FullName }
    if (-not $item.PSIsContainer) { return $null }
    $stack = [System.Collections.Generic.Stack[string]]::new()
    $stack.Push($item.FullName)
    while ($stack.Count -gt 0) {
        foreach ($child in @(Get-ChildItem -LiteralPath $stack.Pop() -Force -ErrorAction Stop)) {
            if ($child.Attributes -band [System.IO.FileAttributes]::ReparsePoint) { return $child.FullName }
            if ($child.PSIsContainer) { $stack.Push($child.FullName) }
        }
    }
    return $null
}

function Invoke-Retirement([string]$ProdRootFull, [string]$StateRoot, $Confirmed, $Context) {
    <# Removes the confirmed list after the identity proof.
       Immediately before, re-validates: the release lock ($Context.Token),
       current == $Context.Candidate, previous == $Context.Outgoing, the start
       verdict, and the list recomputed now == the confirmed list, identities
       included. Any mismatch deletes NOTHING. Per item: its root must be
       where its kind lives and no reparse point may lie inside it, else it is
       skipped; trees by the unseal-and-remove steps, generations
       recursively, base entries one by one. A blocked deletion ends no
       process and is not retried: the item stays. Returns @{ State = NONE |
       DONE | RETENTION_PENDING; Removed; Remaining; Reasons }. #>
    $confirmed = @($Confirmed)
    $result = [ordered]@{ State = 'NONE'; Removed = [System.Collections.Generic.List[string]]::new()
                          Remaining = [System.Collections.Generic.List[string]]::new()
                          Reasons = [System.Collections.Generic.List[string]]::new() }
    if ($confirmed.Count -eq 0) { return $result }
    $refuse = {
        param([string]$Why)
        $result.Reasons.Add($Why)
        foreach ($item in $confirmed) { $result.Remaining.Add($item.Path) }
        $result.State = 'RETENTION_PENDING'
        return $result
    }
    try { Assert-ReleaseLockHeld $ProdRootFull $Context.Token } catch { return (& $refuse "the release lock is not held: $($_.Exception.Message)") }
    $current = try { Get-ReleaseJunction $ProdRootFull 'current' } catch { $null }
    $previous = try { Get-ReleaseJunction $ProdRootFull 'previous' } catch { $null }
    if ($current -cne $Context.Candidate -or $previous -cne $Context.Outgoing) {
        return (& $refuse "current is $(Format-Pointer $current) and previous $(Format-Pointer $previous), not $($Context.Candidate) and $($Context.Outgoing)")
    }
    if ($Context.Verdict -cnotin 'READY', 'DEGRADED_USABLE') { return (& $refuse "the start verdict is $($Context.Verdict)") }
    $now = try { Get-RetirementPlan $ProdRootFull $StateRoot $Context.Candidate $Context.Outgoing $Context.Attempt } catch {
        return (& $refuse "the retirement list cannot be recomputed: $($_.Exception.Message)")
    }
    $key = { param($Item) "$($Item.Kind)|$($Item.Path.ToLowerInvariant())|$($Item.Identity)" }
    $was = @($confirmed | ForEach-Object { & $key $_ } | Sort-Object)
    $is = @($now | ForEach-Object { & $key $_ } | Sort-Object)
    if (($was -join "`n") -cne ($is -join "`n")) {
        return (& $refuse 'the retirement list changed since the confirmation (an item was added, removed or replaced)')
    }
    foreach ($item in $confirmed) {
        if (-not (Test-RetireRoot $item $ProdRootFull $StateRoot)) {
            $result.Remaining.Add($item.Path); $result.Reasons.Add("$($item.Path): not where a $($item.Kind) lives; skipped"); continue
        }
        $link = try { Find-ReparseInside $item.Path } catch { "unlistable ($($_.Exception.Message))" }
        if ($link) {
            $result.Remaining.Add($item.Path); $result.Reasons.Add("$($item.Path): a reparse point inside ($link); skipped"); continue
        }
        $errors = $null
        if ($item.Kind -ceq 'tree') {
            foreach ($sid in @(Get-SealSids $item.Path)) {
                & icacls $item.Path /remove:d "*$sid" /t /q *> $null
            }
        }
        Remove-Item -LiteralPath $item.Path -Recurse -Force -ErrorAction SilentlyContinue -ErrorVariable errors
        if (Test-Path -LiteralPath $item.Path) {
            $result.Remaining.Add($item.Path)
            $why = if ($errors) { @($errors)[0].Exception.Message } else { 'still present' }
            $result.Reasons.Add("$($item.Path): not removed ($why); no process was ended, nothing is retried")
        } else {
            $result.Removed.Add($item.Path)
        }
    }
    $result.State = if ($result.Remaining.Count -gt 0) { 'RETENTION_PENDING' } else { 'DONE' }
    return $result
}

function ConvertTo-RetireEntries($Items) {
    return @(foreach ($item in @($Items)) {
        [ordered]@{ kind = $item.Kind; path = $item.Path; release = $item.Release; identity = $item.Identity
                    marked = [bool]$item.Marked; pending_from = $item.Pending }
    })
}

# --------------------------------------------------------------------------- #
# A target's store generation: the rules of state_root /
# store_generation, read without Python
# --------------------------------------------------------------------------- #

$GENERATION_KIND = 'gepetto.store-generation'
$GENERATION_KEYS = @('attempt_id', 'built_from', 'commit', 'completed_at', 'files', 'kind', 'release_id', 'schema_version', 'state')

function Get-StateRoot([string]$ProdRootFull) {
    <# The configured state root: paths.data_dir of
       <ProdRoot>\instance\runtime.local.json (what state_root.resolve_state_root
       answers for that instance), absolute. Refuses when it cannot be read. #>
    $path = Join-Path (Join-Path $ProdRootFull 'instance') 'runtime.local.json'
    $doc = Read-JsonData $path
    $paths = if ($doc -is [System.Collections.IDictionary]) { $doc['paths'] } else { $null }
    $dataDir = if ($paths -is [System.Collections.IDictionary]) { $paths['data_dir'] } else { $null }
    if ($dataDir -isnot [string] -or -not $dataDir -or -not [System.IO.Path]::IsPathFullyQualified($dataDir)) {
        Stop-Refused "the state root cannot be read: $path names no absolute paths.data_dir"
    }
    return [System.IO.Path]::GetFullPath($dataDir).TrimEnd('\', '/')
}

# BL-203: the one value rule of paths.machine_config_dir, as
# <package>/config/models.py machine_config_dir_refusal states it, read without
# Python (the emergency fence runs no Python of any release).
$MACHINE_CONFIG_LEAF = 'machine-config'
$OBSERVER_MACHINE_FILE = 'observer.local.json'

function Get-MachineConfigDirProblem($Value) {
    <# Why $Value is no valid paths.machine_config_dir, or $null when it is:
       a string that is a fully qualified path -- a drive with a root, or a
       UNC share (ntpath.splitroot's drive and root both present) -- whose
       leaf directory is machine-config, ASCII case ignored. Nothing is
       coerced or trimmed. #>
    if ($null -eq $Value) { return 'must be a fully qualified path, not null (omit the key to leave it unset)' }
    if ($Value -isnot [string]) { return "must be a fully qualified path string, not $($Value.GetType().Name)" }
    if ([string]::IsNullOrWhiteSpace($Value)) { return 'must be a fully qualified path, not empty (omit the key to leave it unset)' }
    $norm = $Value.Replace('/', '\')
    $rest = $null
    if ($norm.StartsWith('\\')) {
        # \\server\share\... and \\?\UNC\server\share\...; \\?\D: and \\.\device as ntpath splits them.
        $start = if ($norm.Length -ge 8 -and $norm.Substring(0, 8).ToUpperInvariant() -eq '\\?\UNC\') { 8 } else { 2 }
        $first = $norm.IndexOf('\', $start)
        $second = if ($first -ge 0) { $norm.IndexOf('\', $first + 1) } else { -1 }
        if ($second -ge 0) { $rest = $norm.Substring($second) }
    } elseif ($norm.Length -ge 3 -and $norm[1] -eq ':' -and $norm[2] -eq '\') {
        $rest = $norm.Substring(2)
    }
    if ($null -eq $rest) { return "'$Value' is not a fully qualified path (drive with root, or UNC share)" }
    $trimmed = $rest.TrimEnd('\')
    $leaf = $trimmed.Substring($trimmed.LastIndexOf('\') + 1)
    if ($leaf -cnotmatch '^[Mm][Aa][Cc][Hh][Ii][Nn][Ee]-[Cc][Oo][Nn][Ff][Ii][Gg]$') {
        return "'$Value': the leaf directory must be named $MACHINE_CONFIG_LEAF"
    }
    return $null
}

function Get-MachineConfigFile([string]$ProdRootFull) {
    <# The Observer machine file the instance names: $null when
       <ProdRoot>\instance\runtime.local.json has no paths.machine_config_dir
       (UNSET), else <dir>\observer.local.json (SET). Refuses an unreadable,
       non-JSON or non-object file, a `paths` that is not an object, and every
       invalid value: never read as UNSET. #>
    $path = Join-Path (Join-Path $ProdRootFull 'instance') 'runtime.local.json'
    $doc = Read-JsonData $path
    if ($null -eq $doc) {
        Stop-Refused "paths.machine_config_dir cannot be read: $path is not a readable JSON object"
    }
    if (-not $doc.ContainsKey('paths')) { return $null }
    $paths = $doc['paths']
    if ($paths -isnot [System.Collections.IDictionary]) {
        Stop-Refused "paths.machine_config_dir cannot be read: paths in $path is not an object"
    }
    if (-not $paths.Contains('machine_config_dir')) { return $null }
    $value = $paths['machine_config_dir']
    $problem = Get-MachineConfigDirProblem $value
    if ($problem) { Stop-Refused "paths.machine_config_dir in ${path}: $problem" }
    return (Join-Path ([System.IO.Path]::GetFullPath($value).TrimEnd('\', '/')) $OBSERVER_MACHINE_FILE)
}

function Get-GenerationDir([string]$StateRoot, [string]$Id) {
    <# <state root>\generations\<id> (state_root.generation_dir), a join. #>
    return Join-Path (Join-Path $StateRoot 'generations') $Id
}

function Get-GenerationProblem([string]$StateRoot, [string]$ReleaseDir) {
    <# Why the generation of the release tree $ReleaseDir is not usable, or
       $null (store_generation.validity_problem): generation.json readable, a
       JSON object with exactly the v1 keys, kind and schema_version 1,
       release_id = the directory name = the tree's id, commit = the tree's
       release.json commit, state COMPLETE, and each of the four role stores a
       file. No sizes, no hashes. #>
    $id = [System.IO.Path]::GetFileName($ReleaseDir.TrimEnd('\'))
    $dir = Get-GenerationDir $StateRoot $id
    $record = Join-Path $dir $GENERATION_RECORD
    $doc = try { [System.IO.File]::ReadAllText($record, $script:UTF8) | ConvertFrom-Json -AsHashtable } catch { $null }
    if ($doc -isnot [System.Collections.IDictionary]) { return "$record is missing, unreadable or not a JSON object" }
    $keys = @($doc.Keys | Sort-Object) -join ','
    if ($keys -cne ($GENERATION_KEYS -join ',')) { return "${record}: keys $keys, expected $($GENERATION_KEYS -join ',')" }
    if ($doc['kind'] -cne $GENERATION_KIND) { return "${record}: kind $($doc['kind'])" }
    if (($doc['schema_version'] -isnot [long] -and $doc['schema_version'] -isnot [int]) -or $doc['schema_version'] -ne 1) {
        return "${record}: schema_version $($doc['schema_version']), expected 1"
    }
    if ($doc['release_id'] -cne $id) { return "${record}: release_id $($doc['release_id']), the generation is $id" }
    $manifest = Read-JsonData (Join-Path $ReleaseDir $MANIFEST_NAME)
    $commit = if ($manifest -is [System.Collections.IDictionary]) { $manifest['commit'] } else { $null }
    if ($doc['commit'] -isnot [string] -or $doc['commit'] -cne $commit) { return "${record}: commit $($doc['commit']), the tree's manifest names $commit" }
    if ($doc['state'] -cne 'COMPLETE') { return "${record}: state $($doc['state']), not COMPLETE" }
    $absent = @(foreach ($role in $GENERATION_ROLES) {
        $db = Join-Path (Join-Path $dir $role) "$role.db"
        if (-not (Test-Path -LiteralPath $db -PathType Leaf)) { $db }
    })
    if ($absent.Count -gt 0) { return "store file(s) missing: $($absent -join ', ')" }
    return $null
}

function Get-AttemptTargetProblem([string]$ProdRootFull, [string]$Id, [string]$LockToken) {
    <# Activation of a capable target inside a release attempt (the flow's
       lock token): its generation is valid, was built by THIS attempt (its
       generation.json attempt_id is the lock's), and no freeze record of it
       exists. $null when all hold, else why not. #>
    $lock = Read-JsonData (Join-Path $ProdRootFull $RELEASE_LOCK_NAME)
    if ($lock -isnot [System.Collections.IDictionary] -or [string]$lock['token'] -cne $LockToken) {
        return 'the release lock does not carry the token this activation was given'
    }
    $state = Get-StateRoot $ProdRootFull
    $release = Join-Path (Join-Path $ProdRootFull 'releases') $Id
    $problem = Get-GenerationProblem $state $release
    if ($problem) { return "the store generation of releases\$Id is not valid and COMPLETE: $problem" }
    $doc = [System.IO.File]::ReadAllText((Join-Path (Get-GenerationDir $state $Id) $GENERATION_RECORD), $script:UTF8) | ConvertFrom-Json -AsHashtable
    if ($doc['attempt_id'] -cne $lock['attempt_id']) {
        return "the store generation of releases\$Id was built by attempt $($doc['attempt_id']), not by this attempt $($lock['attempt_id'])"
    }
    $record = Get-FreezeRecordPath $ProdRootFull $Id
    if (Test-Path -LiteralPath $record) { return "the store generation of releases\$Id is frozen ($record)" }
    return $null
}

function Get-GenerationHolderProblems([string]$Directory, [string]$Id) {
    <# Every file of the generation at $Directory must be FREE (an exclusive
       open succeeds); a file that is held refuses. Absent directory: none. #>
    if (-not (Test-Path -LiteralPath $Directory -PathType Container)) { return @() }
    return @(foreach ($file in (Get-GenerationFiles $Directory $Id)) {
        $hold = Get-FileHold $file.Path
        if ($hold -cne 'FREE') { "$($file.Path) $hold" }
    })
}

# --------------------------------------------------------------------------- #
# The standalone cut-over of a capable tool tree: switch-back,
# and activate outside a release attempt
# --------------------------------------------------------------------------- #
#
# Order (the caller's lock, guard and fence around it):
#   target requirement -> [fence, the caller's] -> FREEZE of the generation
#   being left, as found -> frozen integrity of the target (y/n) -> potential
#   data loss (y/n) -> cut-over record, durable -> journal intent -> pointers
#   -> journal done -> thaw of the target -> handles released.
# Content defects of the generation being left never block the return (no
# fold, no at-rest refusal); write exclusion, the lock and the journalled
# pointer move stay mandatory.

function Assert-ToolTreeCapable {
    <# The tree this tool runs from must carry the capability file:
       every release tree built from this code does. One without it is
       refused before anything is locked, read or changed. #>
    $root = Get-ToolRoot
    if (-not (Test-StoreGenerationsCapable $root)) {
        Stop-Refused "the tool tree $root is not capable of store generations (no $CAPABILITY_RELATIVE in it): run the release tools of a release built from this code; nothing was changed"
    }
}

function Get-CutoverSide([string]$ProdRootFull, [string]$StateRoot, [string]$Id) {
    <# Where release $Id keeps its stores: @{ Id; Capable; Generation; Source }
       -- its own generations\<id> when its tree is capable, else the base
       layout (the state root, generation `base`). A tree whose tools\release
       is gone (a way back without the candidate) cannot show
       the capability file: its built generations\<id>\generation.json, which
       only a capable release attempt writes, shows it instead. #>
    $tree = Join-Path (Join-Path $ProdRootFull 'releases') $Id
    $capable = [bool]$Id -and (Test-StoreGenerationsCapable $tree)
    if ([bool]$Id -and -not $capable -and -not (Test-Path -LiteralPath (Join-Path $tree 'tools\release')) -and
            (Test-Path -LiteralPath (Join-Path (Get-GenerationDir $StateRoot $Id) $GENERATION_RECORD) -PathType Leaf)) {
        $capable = $true
    }
    if ($capable) { return @{ Id = $Id; Capable = $true; Generation = $Id; Source = (Get-GenerationDir $StateRoot $Id) } }
    return @{ Id = $Id; Capable = $false; Generation = $BASE_GENERATION; Source = $StateRoot }
}

function Get-MissingBaseStores([string]$StateRoot) {
    <# The base <role>.db files of the generation roles that are absent (callers wrap it in @(): none is $null). #>
    return @(foreach ($role in $GENERATION_ROLES) {
        $db = Join-Path (Join-Path $StateRoot $role) "$role.db"
        if (-not (Test-Path -LiteralPath $db -PathType Leaf)) { $db }
    })
}

function Get-StandaloneTargetProblem([string]$ProdRootFull, [string]$Target) {
    <# A capable target needs a valid generation AND its freeze record
       (it was active and was left); a pre-generation target needs the four
       base <role>.db files AND base.json. Anything else: why not. #>
    $state = Get-StateRoot $ProdRootFull
    $side = Get-CutoverSide $ProdRootFull $state $Target
    $record = Get-FreezeRecordPath $ProdRootFull $side.Generation
    if ($side.Capable) {
        $problem = Get-GenerationProblem $state (Join-Path (Join-Path $ProdRootFull 'releases') $Target)
        if ($problem) { return "the store generation of releases\$Target is not valid and COMPLETE: $problem" }
        if (-not (Test-Path -LiteralPath $record -PathType Leaf)) {
            return "the store generation of releases\$Target has no freeze record ($record): it was never active and left"
        }
        return $null
    }
    $absent = @(Get-MissingBaseStores $state)
    if ($absent.Count -gt 0) { return "the base stores of releases\$Target are missing: $($absent -join ', ')" }
    if (-not (Test-Path -LiteralPath $record -PathType Leaf)) {
        return "the base layout of releases\$Target has no freeze record ($record): it was never left by a capable release"
    }
    return $null
}

function Read-YesNo([string]$Prompt) {
    <# One typed line; y or yes (any case) is yes, everything else -- an empty
       line, end of input -- is no. #>
    [Console]::Out.Write($Prompt)
    $line = [Console]::In.ReadLine()
    [Console]::Out.WriteLine()
    return $null -ne $line -and $line.Trim() -in 'y', 'yes'
}

function Get-DataLossItems($LeftFreeze, $TargetSide) {
    <# Every <role>.db and access pending payload that differs between the
       generation being left (its freeze, hashed as found) and the target, or
       exists on one side only: @{ Name; Why }. A target file that cannot be
       read is "not verifiable", never unchanged. #>
    $relevant = { param($Role, $Name) ($Name -ieq "$Role.db") -or ($Role -ceq 'access' -and $Name -like 'pending_payloads/*') }
    $leftFiles = @{}
    foreach ($file in $LeftFreeze.Files) {
        if (& $relevant $file.Role $file.Name) { $leftFiles["$($file.Role)/$($file.Name)".ToLowerInvariant()] = $file }
    }
    $targetFiles = @{}
    foreach ($file in (Get-GenerationFiles $TargetSide.Source $TargetSide.Generation)) {
        if (& $relevant $file.Role $file.Name) { $targetFiles["$($file.Role)/$($file.Name)".ToLowerInvariant()] = $file }
    }
    $items = [System.Collections.Generic.List[object]]::new()
    foreach ($key in @(@($leftFiles.Keys) + @($targetFiles.Keys) | Sort-Object -Unique)) {
        $l = $leftFiles[$key]; $t = $targetFiles[$key]
        $name = if ($l) { "$($l.Role)/$($l.Name)" } else { "$($t.Role)/$($t.Name)" }
        if (-not $t) { $items.Add([pscustomobject]@{ Name = $name; Why = 'only in the generation being left' }); continue }
        if (-not $l) { $items.Add([pscustomobject]@{ Name = $name; Why = 'only in the target' }); continue }
        $leftSha = try { Get-StreamSha256Hex $l.Stream } catch { $null }
        $targetSha = try { Get-Sha256Hex $t.Path } catch { $null }
        if ($null -eq $leftSha -or $null -eq $targetSha) {
            $items.Add([pscustomobject]@{ Name = $name; Why = 'not verifiable (a file cannot be read)' }); continue
        }
        if ($leftSha -cne $targetSha) { $items.Add([pscustomobject]@{ Name = $name; Why = 'differs' }) }
    }
    return [object[]]$items.ToArray()
}

function Get-FileEntries($Files, [switch]$ThroughHandles) {
    return @(foreach ($file in $Files) {
        $sha = try { if ($ThroughHandles) { Get-StreamSha256Hex $file.Stream } else { Get-Sha256Hex $file.Path } } catch { 'unreadable' }
        $bytes = try { if ($ThroughHandles) { $file.Stream.Length } else { (Get-Item -LiteralPath $file.Path -Force).Length } } catch { -1 }
        [ordered]@{ role = $file.Role; name = $file.Name; bytes = $bytes; sha256 = $sha }
    })
}

function Enter-StandaloneCutover([string]$ProdRootFull, [string]$Op, [string]$Target, $OldCurrent) {
    <# After the caller's lock, guard, target requirement and fence: FREEZE of
       the generation being left (as found), the two questions and the
       durable cut-over record. Returns the context Complete-StandaloneCutover
       needs after the caller's Start-Cutover. A refusal before that (a held
       file, a declined question) thaws the generation being left again and
       releases the handles: nothing moved. #>
    $state = Get-StateRoot $ProdRootFull
    $leftSide = Get-CutoverSide $ProdRootFull $state $OldCurrent
    $targetSide = Get-CutoverSide $ProdRootFull $state $Target
    $targetRecord = Get-FreezeRecordPath $ProdRootFull $targetSide.Generation
    $recordId = New-AttemptId $Op
    $cutoverRecord = Join-Path (Join-Path $ProdRootFull $RECEIPT_DIR) "cutover-$recordId.json"
    $ready = $false
    try {
        try {
            $freeze = Enter-GenerationFreeze $ProdRootFull $leftSide.Source $leftSide.Generation $recordId -OperationKind 'cutover' -AsFound
        } catch {
            # A file held for writing (or one that cannot be opened) at this
            # FREEZE is a refusal: nothing has moved yet, and the finally below
            # thaws what this FREEZE wrote.
            if (Test-Refused $_) { throw }
            Stop-Refused "the generation being left, $($leftSide.Generation), cannot be frozen: $($_.Exception.Message); nothing was changed"
        }
        Write-Host "[freeze] the generation being left, $($leftSide.Generation) ($($leftSide.Source)): $($freeze.Handles.Count) file(s) held read-only and hashed as found; record $($freeze.Path)"
        $integrity = Get-FreezeComparison $targetRecord $targetSide.Source $targetSide.Generation
        $answers = [ordered]@{ integrity = $null; data_loss = $null }
        $declined = $null
        if ($integrity.State -ceq 'PROVEN') {
            Write-Host "[target] integrity proven: every file of $($targetSide.Generation) equals its freeze record"
            $answers.integrity = 'proven'
        } else {
            $label = if ($integrity.State -ceq 'DIFFER') { "INTEGRITY WARNING: $($targetSide.Generation) differs from its freeze record $targetRecord" } else { "integrity not proven for $($targetSide.Generation)" }
            Write-Host "[target] $label"
            foreach ($line in $integrity.Lines) { Write-Host "    $line" }
            $yes = Read-YesNo "[target] switch to releases\$Target anyway? y/yes continues, anything else cancels: "
            $answers.integrity = if ($yes) { 'y' } else { 'declined' }
            if (-not $yes) { $declined = "the target's integrity was not accepted ($($integrity.State))" }
        }
        $loss = @()
        if (-not $declined) {
            $loss = @(Get-DataLossItems $freeze $targetSide)
            if ($loss.Count -eq 0) {
                Write-Host '[data] no store and no pending payload differs between the two generations'
                $answers.data_loss = 'none'
            } else {
                Write-Host "[data] POTENTIAL DATA LOSS: what $($leftSide.Generation) holds and releases\$Target will not see:"
                foreach ($item in $loss) { Write-Host "    $($item.Name): $($item.Why)" }
                $yes = Read-YesNo "[data] accept the potential data loss and switch to releases\${Target}? y/yes continues, anything else cancels: "
                $answers.data_loss = if ($yes) { 'y' } else { 'declined' }
                if (-not $yes) { $declined = 'the potential data loss was not accepted' }
            }
        }
        $doc = [ordered]@{
            record_id = $recordId; operation = $Op; target = $Target; old_current = $OldCurrent
            left = [ordered]@{ generation = $leftSide.Generation; freeze_record = $freeze.Path; files = @(Get-FileEntries $freeze.Files -ThroughHandles) }
            target_side = [ordered]@{ generation = $targetSide.Generation; freeze_record = $targetRecord
                                      freeze_sha256 = $(if (Test-Path -LiteralPath $targetRecord) { Get-Sha256Hex $targetRecord } else { $null })
                                      files = @(Get-FileEntries (Get-GenerationFiles $targetSide.Source $targetSide.Generation)) }
            potential_data_loss = @($loss | ForEach-Object { [ordered]@{ name = $_.Name; why = $_.Why } })
            answers = $answers; outcome = $(if ($declined) { 'DECLINED' } else { 'CONFIRMED' }); written_at = (Get-UtcStamp)
        }
        $dir = [System.IO.Path]::GetDirectoryName($cutoverRecord)
        if (-not (Test-Path -LiteralPath $dir -PathType Container)) { New-Item -ItemType Directory -Path $dir | Out-Null }
        Write-DurableFile $cutoverRecord (($doc | ConvertTo-Json -Depth 8) + "`n")
        Write-Host "[record] $cutoverRecord"
        if ($declined) { Stop-Refused "$declined; nothing was switched, the generation being left is thawed again" }
        $ready = $true
        return @{ TargetRecord = $targetRecord; Target = $Target; Record = $cutoverRecord }
    } finally {
        if (-not $ready) {
            # Nothing moved: the generation being left is thawed again.
            $written = Get-Variable -Name GenerationFreeze -Scope Script -ValueOnly -ErrorAction SilentlyContinue
            Exit-GenerationFreeze
            if ($null -ne $written -and $written.Written -and $written.Path) { Remove-Item -LiteralPath $written.Path -Force -ErrorAction SilentlyContinue }
        }
    }
}

function Complete-StandaloneCutover($Context) {
    <# After the journal is done: the target's freeze record removed (thawed),
       then the handles on the generation being left released. #>
    try {
        if (Test-Path -LiteralPath $Context.TargetRecord) {
            Remove-Item -LiteralPath $Context.TargetRecord -Force -ErrorAction Stop
            Write-Host "[thaw] $($Context.TargetRecord) removed: releases\$($Context.Target) opens its stores again"
        }
    } finally {
        Exit-GenerationFreeze
    }
}

# --------------------------------------------------------------------------- #
# Production handover (handover.ps1)
# --------------------------------------------------------------------------- #
#
# While release-ops\handover\handover.json exists the ProdRoot is handed over:
# its current generation stays frozen for an adoption at another root, so
# nothing here thaws it and no release starts. Only `handover -Revoke` ends
# the handover. The receipt readers list release-ops\ without recursing, so
# the handover directory is no receipt.

$HANDOVER_DIR = 'handover'
$HANDOVER_RECORD = 'handover.json'
$HANDOVER_CLAIM = 'claim.json'
$HANDOVER_KIND = 'gepetto.production-handover'
# The id of a handover, also its freeze record's operation id and its lock's
# attempt id (New-AttemptId 'handover').
$HANDOVER_ID_PATTERN = '^[0-9]{8}T[0-9]{6}Z-handover-[0-9a-f]{8}$'

function Get-HandoverDir([string]$ProdRootFull) {
    return Join-Path (Join-Path $ProdRootFull $RECEIPT_DIR) $HANDOVER_DIR
}

function Get-HandoverRecordPath([string]$ProdRootFull) {
    return Join-Path (Get-HandoverDir $ProdRootFull) $HANDOVER_RECORD
}

function Get-HandoverRefusal([string]$ProdRootFull) {
    <# Why nothing may thaw or release at this ProdRoot, or $null: the
       handover record exists (any entry under its name counts; an error
       other than "not found" is thrown, never read as absence). #>
    $record = Get-HandoverRecordPath $ProdRootFull
    if ($null -eq (Get-LinkAttributes $record)) { return $null }
    return ("the production handover record $record exists: this ProdRoot is handed over and its current " +
        "generation stays frozen; only ``handover -Revoke`` (tools\release\handover.ps1 -Revoke) ends the handover")
}

function Assert-NoHandover([string]$ProdRootFull) {
    $refusal = Get-HandoverRefusal $ProdRootFull
    if ($refusal) { Stop-Refused $refusal }
}

# The shared validation of a handover (handover -Verify / -Revoke, and the
# adoption activate -AdoptFrom prepares), its claim at the handed-over root
# and the adoption's pending record at the target root.
$HANDOVER_PENDING = 'pending.json'
$HANDOVER_RECORD_KEYS = 'commit,created_at,current,freeze_sha256,generation,handover_id,kind,manifest,prod_root,schema_version,state_root'
$HANDOVER_ENTRY_KEYS = 'bytes,path,sha256'
$CLAIM_KIND = 'gepetto.production-claim'
$CLAIM_KEYS = 'created_at,handover_id,kind,schema_version,target_prod_root,target_state_root'
$ADOPTION_KIND = 'gepetto.production-adoption'
# target_prod_root and target_state_root bind the record to the X and Y the PL
# confirmed; relocated_prod_root and relocated_state_root name A' and SA', the
# names the adoption renames A and its state root to (<root>.relocated-<id>),
# so that no later run derives them.
$ADOPTION_KEYS = 'commit,created_at,freeze_record,freeze_sha256,generation,handover_id,kind,manifest,relocated_prod_root,relocated_state_root,schema_version,source_prod_root,source_state_root,target_prod_root,target_state_root'
$PRODUCTIVE_MARKER_NAME = 'gepetto-productive-state-root.json'
$PRODUCTIVE_MARKER_KIND = 'gepetto.productive-state-root'
# Under the state root: what a handover manifest lists besides the productive
# marker and the generation's generation.json.
$MANIFEST_OPTIONAL_FILE = 'deployment_targets.yaml'
$MANIFEST_TREES = @('assessment\inputs', 'assessment\derived', 'release')

function Read-JsonRecord([string]$Path) {
    <# A JSON object read as data, its strings kept as written (-DateKind
       String, PowerShell 7.5+: a timestamp stays a string), or $null. #>
    $dates = if ((Get-Command ConvertFrom-Json).Parameters.ContainsKey('DateKind')) { @{ DateKind = 'String' } } else { @{} }
    $doc = try { [System.IO.File]::ReadAllText($Path, $script:UTF8) | ConvertFrom-Json -AsHashtable @dates } catch { $null }
    if ($doc -isnot [System.Collections.IDictionary]) { return $null }
    return $doc
}

function Test-SchemaOne($Value) { return ($Value -is [long] -or $Value -is [int]) -and $Value -eq 1 }

function Test-SamePath([string]$Left, [string]$Right) {
    return [string]::Equals($Left, $Right, [System.StringComparison]::OrdinalIgnoreCase)
}

function Test-PathWithin([string]$Path, [string]$Root) {
    $p = [System.IO.Path]::GetFullPath($Path).TrimEnd('\')
    $r = [System.IO.Path]::GetFullPath($Root).TrimEnd('\')
    return $p -ieq $r -or $p.StartsWith($r + '\', [System.StringComparison]::OrdinalIgnoreCase)
}

function Resolve-PhysicalPath([string]$Path) {
    <# $Path as the file system holds it: every component's own name (case as
       stored) and every reparse point on the way (junction, symbolic link)
       replaced by its target, again until none is left. Each component is
       found by listing its parent. A component that does not exist under its long name
       (an 8.3 short name included), a reparse point without a readable
       target or more than 32 redirections is a refusal. #>
    $full = [System.IO.Path]::GetFullPath($Path).TrimEnd('\')
    for ($hops = 0; $hops -le 32; $hops++) {
        $root = [System.IO.Path]::GetPathRoot($full)
        $parts = @($full.Substring($root.Length).Split('\', [System.StringSplitOptions]::RemoveEmptyEntries))
        $current = $root.TrimEnd('\')
        $redirected = $false
        for ($i = 0; $i -lt $parts.Count; $i++) {
            $part = $parts[$i]
            $entries = @(if ($part.IndexOfAny([char[]]'*?') -lt 0) {
                try { [System.IO.DirectoryInfo]::new("$current\").EnumerateFileSystemInfos($part) } catch { }
            })
            if ($entries.Count -ne 1) { Stop-Refused "$Path cannot be resolved: $current\$part is not an existing path component (long name)" }
            $entry = $entries[0]
            $next = "$current\$($entry.Name)"
            if ($entry.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
                $target = $entry.LinkTarget
                if (-not $target) { Stop-Refused "$Path cannot be resolved: $next is a reparse point with no readable target" }
                foreach ($prefix in '\\?\', '\??\') { if ($target.StartsWith($prefix)) { $target = $target.Substring($prefix.Length) } }
                if (-not [System.IO.Path]::IsPathRooted($target)) { $target = Join-Path $current $target }
                $rest = @($parts | Select-Object -Skip ($i + 1)) -join '\'
                $full = [System.IO.Path]::GetFullPath($(if ($rest) { Join-Path $target $rest } else { $target })).TrimEnd('\')
                $redirected = $true
                break
            }
            $current = $next
        }
        if (-not $redirected) { return $(if ($parts.Count -eq 0) { $root } else { $current }) }
    }
    Stop-Refused "$Path cannot be resolved: more than 32 reparse points on the way"
}

function Get-ProductiveMarkerProblem([string]$StateRoot) {
    <# Why $StateRoot carries no valid productive marker of its own, or $null:
       a plain file <state root>\gepetto-productive-state-root.json holding
       exactly {kind, schema_version 1} (state_root._marker_problem). #>
    $marker = Join-Path $StateRoot $PRODUCTIVE_MARKER_NAME
    $attributes = Get-LinkAttributes $marker
    if ($null -eq $attributes) { return "no productive marker at $marker" }
    if ($attributes -band ([System.IO.FileAttributes]::Directory -bor [System.IO.FileAttributes]::ReparsePoint)) { return "$marker is not a plain file" }
    $doc = Read-JsonRecord $marker
    if ($null -eq $doc -or (@($doc.Keys | Sort-Object) -join ',') -cne 'kind,schema_version' -or
            $doc['kind'] -cne $PRODUCTIVE_MARKER_KIND -or -not (Test-SchemaOne $doc['schema_version'])) {
        return "the productive marker $marker is not exactly {kind: $PRODUCTIVE_MARKER_KIND, schema_version: 1}"
    }
    return $null
}

function Confirm-ByPL([string]$Token, [string]$What) {
    <# The PL types $Token at the console; anything else, an empty line or
       end of input, is a refusal before any change. #>
    [Console]::Out.Write("[confirm] type '$Token' to $What (anything else cancels): ")
    $line = [Console]::In.ReadLine()
    [Console]::Out.WriteLine()
    if ($line -cne $Token) { Stop-Refused "not confirmed with '$Token'; nothing was changed" }
}

function Get-HandoverCurrent([string]$ProdRootFull) {
    <# `current` as a handover needs it: present, capable of store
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

function Get-HandoverFileEntry([string]$StateRoot, [string]$Path) {
    $relative = [System.IO.Path]::GetRelativePath($StateRoot, $Path).Replace('\', '/')
    return [ordered]@{ path = $relative; bytes = (Get-Item -LiteralPath $Path -Force).Length; sha256 = (Get-Sha256Hex $Path) }
}

function Get-HandoverManifest([string]$StateRoot, [string]$Generation) {
    <# What an adoption copies besides the frozen stores, relative to the
       state root: the productive marker, the generation's generation.json,
       deployment_targets.yaml if present, every file under assessment\inputs,
       assessment\derived and release\ if present. A reparse point refuses. #>
    $marker = Join-Path $StateRoot $PRODUCTIVE_MARKER_NAME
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
    $entries = @(foreach ($path in $paths) { Get-HandoverFileEntry $StateRoot $path })
    return @($entries | Sort-Object { $_.path } -CaseSensitive)
}

function Get-ManifestDifferences([string]$StateRoot, $Manifest, [string]$Generation) {
    <# The manifest as an exact set at $StateRoot, each difference one line
       (none: the manifest holds there). Every entry's file present, a plain
       file with the recorded bytes and sha256; no path listed twice; no
       entry outside what a manifest lists, and the marker and generation.json
       listed; under the manifest trees no file it does not list, and
       deployment_targets.yaml not present unlisted; any reparse point (a
       listed file, a tree, anything under one) is a difference. #>
    $out = [System.Collections.Generic.List[string]]::new()
    $listed = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
    $required = @($PRODUCTIVE_MARKER_NAME, "generations/$Generation/$GENERATION_RECORD")
    $trees = @($MANIFEST_TREES | ForEach-Object { $_.Replace('\', '/') + '/' })
    foreach ($entry in $Manifest) {
        $relative = [string]$entry['path']
        if (-not $listed.Add($relative)) { $out.Add("${relative}: listed twice"); continue }
        $inTree = @($trees | Where-Object { $relative.StartsWith($_, [System.StringComparison]::OrdinalIgnoreCase) }).Count -gt 0
        if (-not $inTree -and @($required + $MANIFEST_OPTIONAL_FILE | Where-Object { Test-SamePath $_ $relative }).Count -eq 0) {
            $out.Add("${relative}: not a path a handover manifest lists"); continue
        }
        $path = Join-Path $StateRoot $relative.Replace('/', '\')
        $attributes = Get-LinkAttributes $path
        if ($null -eq $attributes -or ($attributes -band [System.IO.FileAttributes]::Directory -and -not ($attributes -band [System.IO.FileAttributes]::ReparsePoint))) {
            $out.Add("${relative}: missing"); continue
        }
        if ($attributes -band [System.IO.FileAttributes]::ReparsePoint) { $out.Add("${relative}: a reparse point"); continue }
        $bytes = (Get-Item -LiteralPath $path -Force).Length
        if ($bytes -ne [long]$entry['bytes']) { $out.Add("${relative}: $bytes bytes, recorded $($entry['bytes'])"); continue }
        $sha = try { Get-Sha256Hex $path } catch { $null }
        if ($null -eq $sha) { $out.Add("${relative}: cannot be read"); continue }
        if ($sha -cne $entry['sha256']) { $out.Add("${relative}: sha256 $sha, recorded $($entry['sha256'])") }
    }
    foreach ($name in $required) { if (-not $listed.Contains($name)) { $out.Add("${name}: not listed") } }
    if (-not $listed.Contains($MANIFEST_OPTIONAL_FILE) -and $null -ne (Get-LinkAttributes (Join-Path $StateRoot $MANIFEST_OPTIONAL_FILE))) {
        $out.Add("${MANIFEST_OPTIONAL_FILE}: present, not in the manifest")
    }
    $options = [System.IO.EnumerationOptions]@{ RecurseSubdirectories = $false; AttributesToSkip = 0; IgnoreInaccessible = $false }
    foreach ($tree in $MANIFEST_TREES) {
        $dir = Join-Path $StateRoot $tree
        $top = $tree.Replace('\', '/')
        $attributes = Get-LinkAttributes $dir
        if ($null -eq $attributes) { continue }
        if ($attributes -band [System.IO.FileAttributes]::ReparsePoint) { $out.Add("${top}: a reparse point"); continue }
        if (-not ($attributes -band [System.IO.FileAttributes]::Directory)) { $out.Add("${top}: not a directory"); continue }
        $stack = [System.Collections.Generic.Stack[object]]::new()
        $stack.Push(@($dir, $top))
        while ($stack.Count -gt 0) {
            $folder, $prefix = $stack.Pop()
            try {
                $children = @([System.IO.DirectoryInfo]::new($folder).EnumerateFileSystemInfos('*', $options))
            } catch {
                $out.Add("${prefix}: cannot be listed ($($_.Exception.Message))"); continue
            }
            foreach ($child in $children) {
                $relative = "$prefix/$($child.Name)"
                if ($child.Attributes -band [System.IO.FileAttributes]::ReparsePoint) { $out.Add("${relative}: a reparse point") }
                elseif ($child.Attributes -band [System.IO.FileAttributes]::Directory) { $stack.Push(@($child.FullName, $relative)) }
                elseif (-not $listed.Contains($relative)) { $out.Add("${relative}: not in the manifest") }
            }
        }
    }
    return @($out)
}

function Read-HandoverRecord([string]$ProdRootFull, [string]$HandedOver = '') {
    <# The handover record under $ProdRootFull, its shape checked; any defect
       is a refusal naming the record. It must hand over $HandedOver (default
       $ProdRootFull): an adopted root renamed to A' still names A. #>
    if (-not $HandedOver) { $HandedOver = $ProdRootFull }
    $path = Get-HandoverRecordPath $ProdRootFull
    $doc = Read-JsonRecord $path
    $bad = { param($why) Stop-Refused "the handover record $path is not valid: $why" }
    if ($null -eq $doc) { & $bad 'unreadable or not a JSON object' }
    $keys = @($doc.Keys | Sort-Object) -join ','
    if ($keys -cne $HANDOVER_RECORD_KEYS) { & $bad "keys $keys, expected $HANDOVER_RECORD_KEYS" }
    if ($doc['kind'] -cne $HANDOVER_KIND) { & $bad "kind $($doc['kind'])" }
    if (-not (Test-SchemaOne $doc['schema_version'])) { & $bad "schema_version $($doc['schema_version']), expected 1" }
    foreach ($key in 'handover_id', 'prod_root', 'state_root', 'generation', 'commit', 'current', 'freeze_sha256', 'created_at') {
        if (-not (Test-Text $doc[$key])) { & $bad "$key is not a non-empty string" }
    }
    if ($doc['handover_id'] -cnotmatch $HANDOVER_ID_PATTERN) { & $bad "handover_id $($doc['handover_id'])" }
    if ($doc['freeze_sha256'] -cnotmatch $HEX64) { & $bad "freeze_sha256 $($doc['freeze_sha256'])" }
    if (-not (Test-SamePath $doc['prod_root'] $HandedOver)) { & $bad "it hands over $($doc['prod_root']), not $HandedOver" }
    if ($doc['manifest'] -isnot [System.Collections.IList]) { & $bad 'manifest is not a list' }
    foreach ($entry in $doc['manifest']) {
        if ($entry -isnot [System.Collections.IDictionary] -or (@($entry.Keys | Sort-Object) -join ',') -cne $HANDOVER_ENTRY_KEYS -or
                -not (Test-Text $entry['path']) -or [System.IO.Path]::IsPathRooted([string]$entry['path']) -or
                ([string]$entry['path']).Split('/') -contains '..' -or
                ($entry['bytes'] -isnot [long] -and $entry['bytes'] -isnot [int]) -or [string]$entry['sha256'] -cnotmatch $HEX64) {
            & $bad 'a manifest entry is not {path relative to the state root, bytes, sha256}'
        }
    }
    return $doc
}

function Assert-HandoverRecordCurrent([string]$ProdRootFull, $Doc) {
    <# The one validation handover -Verify and -Revoke share: the record names
       the present state root, current, generation and commit. Returns
       Get-HandoverCurrent's answer. #>
    $record = Get-HandoverRecordPath $ProdRootFull
    $here = Get-HandoverCurrent $ProdRootFull
    foreach ($check in @(@('state_root', $here.State), @('current', $here.Current), @('generation', $here.Side.Generation), @('commit', $here.Commit))) {
        $recorded = [string]$Doc[$check[0]]
        $same = if ($check[0] -ceq 'state_root') { Test-SamePath $recorded $check[1] } else { $recorded -ceq $check[1] }
        if (-not $same) { Stop-Refused "the handover record $record names $($check[0]) $recorded, the ProdRoot has $($check[1])" }
    }
    return $here
}

function Get-HandoverClaimPath([string]$ProdRootFull) {
    return Join-Path (Get-HandoverDir $ProdRootFull) $HANDOVER_CLAIM
}

function Get-AdoptionRecordPath([string]$ProdRootFull) {
    return Join-Path (Get-HandoverDir $ProdRootFull) $HANDOVER_PENDING
}

function Read-HandoverClaim([string]$ProdRootFull) {
    <# The claim at a handed-over root, or $null when there is none; any
       defect is a refusal naming the file. #>
    $path = Get-HandoverClaimPath $ProdRootFull
    if ($null -eq (Get-LinkAttributes $path)) { return $null }
    $doc = Read-JsonRecord $path
    $bad = { param($why) Stop-Refused "the handover claim $path is not valid: $why" }
    if ($null -eq $doc) { & $bad 'unreadable or not a JSON object' }
    $keys = @($doc.Keys | Sort-Object) -join ','
    if ($keys -cne $CLAIM_KEYS) { & $bad "keys $keys, expected $CLAIM_KEYS" }
    if ($doc['kind'] -cne $CLAIM_KIND) { & $bad "kind $($doc['kind'])" }
    if (-not (Test-SchemaOne $doc['schema_version'])) { & $bad "schema_version $($doc['schema_version']), expected 1" }
    foreach ($key in 'handover_id', 'target_prod_root', 'target_state_root', 'created_at') {
        if (-not (Test-Text $doc[$key])) { & $bad "$key is not a non-empty string" }
    }
    if ($doc['handover_id'] -cnotmatch $HANDOVER_ID_PATTERN) { & $bad "handover_id $($doc['handover_id'])" }
    return $doc
}

function Read-AdoptionRecord([string]$ProdRootFull) {
    <# The pending adoption record at a target root, or $null when there is
       none; any defect is a refusal naming the file. Its keys are exactly
       $ADOPTION_KEYS. #>
    $path = Get-AdoptionRecordPath $ProdRootFull
    if ($null -eq (Get-LinkAttributes $path)) { return $null }
    $doc = Read-JsonRecord $path
    $bad = { param($why) Stop-Refused "the pending adoption record $path is not valid: $why" }
    if ($null -eq $doc) { & $bad 'unreadable or not a JSON object' }
    $keys = @($doc.Keys | Sort-Object) -join ','
    if ($keys -cne $ADOPTION_KEYS) { & $bad "keys $keys, expected $ADOPTION_KEYS" }
    if ($doc['kind'] -cne $ADOPTION_KIND) { & $bad "kind $($doc['kind'])" }
    if (-not (Test-SchemaOne $doc['schema_version'])) { & $bad "schema_version $($doc['schema_version']), expected 1" }
    foreach ($key in 'handover_id', 'source_prod_root', 'source_state_root', 'target_prod_root', 'target_state_root',
            'relocated_prod_root', 'relocated_state_root', 'generation', 'commit', 'freeze_sha256', 'freeze_record', 'created_at') {
        if (-not (Test-Text $doc[$key])) { & $bad "$key is not a non-empty string" }
    }
    foreach ($key in 'target_prod_root', 'target_state_root', 'relocated_prod_root', 'relocated_state_root') {
        if (-not [System.IO.Path]::IsPathFullyQualified($doc[$key])) { & $bad "$key is not an absolute path" }
    }
    if ($doc['handover_id'] -cnotmatch $HANDOVER_ID_PATTERN) { & $bad "handover_id $($doc['handover_id'])" }
    foreach ($pair in @(@('relocated_prod_root', 'source_prod_root'), @('relocated_state_root', 'source_state_root'))) {
        $expected = "$([string]$doc[$pair[1]]).relocated-$($doc['handover_id'])"
        if (-not (Test-SamePath $doc[$pair[0]] $expected)) { & $bad "$($pair[0]) $($doc[$pair[0]]), expected $expected" }
    }
    if ($doc['freeze_sha256'] -cnotmatch $HEX64) { & $bad "freeze_sha256 $($doc['freeze_sha256'])" }
    if ($doc['manifest'] -isnot [System.Collections.IList]) { & $bad 'manifest is not a list' }
    return $doc
}

# --------------------------------------------------------------------------- #
# Resume and thaw of a capable tool tree
# --------------------------------------------------------------------------- #
#
# Resume and thaw act only on durable approvals bound to their operation: a
# cut-over record (release-ops\cutover-<id>.json) naming the very freeze
# record that is present. No prompt is repeated for a consent already
# recorded. A thaw decided by -Resume itself is written as a durable thaw
# record (release-ops\thaw-<id>.json) before the freeze record is removed.

function Find-CutoverRecord([string]$ProdRootFull, [string]$Op, [string]$Target, $OldCurrent, [string]$FreezeRecord) {
    <# The confirmed cut-over record of exactly this operation (op, target,
       old_current) that names $FreezeRecord as its target's freeze record,
       with that record's present sha256; $null when there is none. #>
    if (-not (Test-Path -LiteralPath $FreezeRecord -PathType Leaf)) { return $null }
    $sha = Get-Sha256Hex $FreezeRecord
    $full = [System.IO.Path]::GetFullPath($FreezeRecord)
    foreach ($file in @(Get-ChildItem -LiteralPath (Join-Path $ProdRootFull $RECEIPT_DIR) -Filter 'cutover-*.json' -File -ErrorAction SilentlyContinue | Sort-Object Name -Descending)) {
        $doc = Read-JsonData $file.FullName
        if ($doc -isnot [System.Collections.IDictionary] -or $doc['outcome'] -cne 'CONFIRMED') { continue }
        if ($doc['operation'] -cne $Op -or $doc['target'] -cne $Target -or [string]$doc['old_current'] -cne [string]$OldCurrent) { continue }
        $side = $doc['target_side']
        if ($side -isnot [System.Collections.IDictionary] -or $side['freeze_sha256'] -cne $sha -or
                [System.IO.Path]::GetFullPath([string]$side['freeze_record']) -ine $full) { continue }
        return @{ Path = $file.FullName; Id = $doc['record_id'] }
    }
    return $null
}

function Invoke-Thaw([string]$ProdRootFull, [string]$FreezeRecord, [string]$Generation, [string]$Decision, $Detail) {
    <# The thaw record, durable, then the freeze record removed. #>
    $id = New-AttemptId 'thaw'
    $path = Join-Path (Join-Path $ProdRootFull $RECEIPT_DIR) "thaw-$id.json"
    $doc = [ordered]@{ thaw_id = $id; generation = $Generation; freeze_record = $FreezeRecord
                       freeze_sha256 = (Get-Sha256Hex $FreezeRecord); decision = $Decision; detail = $Detail; at = (Get-UtcStamp) }
    Write-DurableFile $path (($doc | ConvertTo-Json -Depth 6) + "`n")
    Remove-Item -LiteralPath $FreezeRecord -Force -ErrorAction Stop
    Write-Host "[thaw] $FreezeRecord removed ($Decision); thaw record $path"
}

function Assert-ResumeStores([string]$ProdRootFull, $Journal) {
    <# The journal's target has stores to run on: a capable target a valid
       generation, a pre-generation target its four base stores. #>
    $state = Get-StateRoot $ProdRootFull
    $side = Get-CutoverSide $ProdRootFull $state $Journal.target
    if ($side.Capable) {
        $problem = Get-GenerationProblem $state (Join-Path (Join-Path $ProdRootFull 'releases') $Journal.target)
        if ($problem) {
            Stop-Refused ("the interrupted $($Journal.op) -> $($Journal.target) is not finished: the store generation of " +
                "releases\$($Journal.target) is not valid and COMPLETE: $problem; the journal and the pointers are left as they are")
        }
        return
    }
    $absent = @(Get-MissingBaseStores $state)
    if ($absent.Count -gt 0) {
        Stop-Refused ("the interrupted $($Journal.op) -> $($Journal.target) is not finished: the base stores are missing: " +
            "$($absent -join ', '); the journal and the pointers are left as they are")
    }
}

function Assert-ResumeFence([string]$ProdRootFull, $Journal, [string]$LockToken) {
    <# The journal's target verified, then the fence on old_current, with
       switch-back's emergency branch: a probe that did not run, in a failed
       attempt proven on disk, opens the emergency proof from that attempt's
       binding (the target then verified on its own interpreter). A capable
       target's store generation is held to the fence as at a new cut-over:
       every file of it free. #>
    $side = Get-CutoverSide $ProdRootFull (Get-StateRoot $ProdRootFull) $Journal.target
    $targetGeneration = if ($side.Capable) { $side.Source } else { '' }
    $verified = $false
    try {
        Assert-ResumeTarget $ProdRootFull $Journal
        $verified = $true
        Assert-CutoverFence $ProdRootFull (Get-OutgoingRoot $ProdRootFull $Journal) $LockToken $targetGeneration
    } catch {
        if (-not (Test-ProbeNotRun $_)) { throw }
        $failure = $_.Exception.Message
        $case = Get-FailedAttemptCase $ProdRootFull $Journal.old_current $Journal.target -Resuming $Journal
        if ($case.Problem) {
            $detail = "$failure (no emergency proof: $($case.Problem))"
            if (Test-Refused $_) { Stop-Refused $detail }
            throw $detail
        }
        Write-Host "[fence] the probes of releases\$($Journal.old_current) did not run: $failure"
        Write-Host "[fence] emergency proof: the failed attempt of releases\$($Journal.old_current), from its receipt $($case.Receipt)"
        if (-not $verified) {
            try {
                [void](Assert-CutoverPreconditions $ProdRootFull $Journal.target -OwnReader)
            } catch {
                if (Test-Refused $_) { throw }
                Stop-Refused "release $($Journal.target) cannot be verified on its own interpreter: $($_.Exception.Message)"
            }
        }
        Assert-EmergencyFence $ProdRootFull $case $LockToken
        if ($targetGeneration) {
            $held = @(Get-GenerationHolderProblems $targetGeneration $Journal.target)
            if ($held.Count -gt 0) { Stop-Refused "BLOCKED: not provably free: $($held -join '; ')" }
        }
    }
}

function Resolve-ResumedTarget([string]$ProdRootFull, $Journal) {
    <# After a resumed journal: the target is thawed only on the cut-over
       record of exactly this operation naming the freeze record present.
       Refused while the ProdRoot is handed over. #>
    Assert-NoHandover $ProdRootFull
    $state = Get-StateRoot $ProdRootFull
    $side = Get-CutoverSide $ProdRootFull $state $Journal.target
    $record = Get-FreezeRecordPath $ProdRootFull $side.Generation
    if (-not (Test-Path -LiteralPath $record -PathType Leaf)) { return }
    $match = Find-CutoverRecord $ProdRootFull $Journal.op $Journal.target $Journal.old_current $record
    if ($match) {
        Invoke-Thaw $ProdRootFull $record $side.Generation "the cut-over record $($match.Id)" ([ordered]@{ cutover_record = $match.Path })
        return
    }
    Write-Host "[resume] releases\$($Journal.target) is current, but its store generation $($side.Generation) stays frozen ($record): no cut-over record of this $($Journal.op) names that freeze record. Run -Resume to decide."
}

function Resolve-FrozenCurrent([string]$ProdRootFull, $Journal) {
    <# -Resume with nothing pending: the current generation is frozen. A
       cut-over record of the journal's last completed operation naming the
       present freeze record thaws it; otherwise its frozen integrity decides
       (PROVEN thaws; DIFFER / NOT_PROVEN ask y/n). Each thaw is recorded
       durably before the freeze record is removed. Refused while the
       ProdRoot is handed over. #>
    Assert-NoHandover $ProdRootFull
    $current = Get-ReleaseJunction $ProdRootFull 'current'
    if (-not $current) { return }
    $state = Get-StateRoot $ProdRootFull
    $side = Get-CutoverSide $ProdRootFull $state $current
    $record = Get-FreezeRecordPath $ProdRootFull $side.Generation
    if (-not (Test-Path -LiteralPath $record -PathType Leaf)) { return }
    Write-Host "[resume] the current store generation $($side.Generation) is frozen ($record)"
    if ($Journal -and $Journal.target -ceq $current) {
        $match = Find-CutoverRecord $ProdRootFull $Journal.op $Journal.target $Journal.old_current $record
        if ($match) {
            Invoke-Thaw $ProdRootFull $record $side.Generation "the cut-over record $($match.Id)" ([ordered]@{ cutover_record = $match.Path })
            return
        }
    }
    $seen = Get-FreezeComparison $record $side.Source $side.Generation
    if ($seen.State -ceq 'PROVEN') {
        Write-Host "[resume] integrity proven: every file of $($side.Generation) equals its freeze record"
        Invoke-Thaw $ProdRootFull $record $side.Generation 'integrity proven' ([ordered]@{ integrity = 'PROVEN' })
        return
    }
    $label = if ($seen.State -ceq 'DIFFER') { "INTEGRITY WARNING: $($side.Generation) differs from its freeze record" } else { "integrity not proven for $($side.Generation)" }
    Write-Host "[resume] $label"
    foreach ($line in $seen.Lines) { Write-Host "    $line" }
    if (Read-YesNo "[resume] thaw $($side.Generation) anyway (remove $record)? y/yes thaws, anything else keeps it frozen: ") {
        Invoke-Thaw $ProdRootFull $record $side.Generation 'y' ([ordered]@{ integrity = $seen.State; differences = @($seen.Lines) })
    } else {
        Write-Host "[resume] $($side.Generation) stays frozen ($record)"
    }
}

function Get-OutgoingRoot([string]$ProdRootFull, $Journal) {
    <# The release production last ran on: a pending journal's old_current,
       else current. The tool's own root only when there is none (a first
       cut-over, no production behind it). #>
    $id = if ($null -ne $Journal -and $Journal.step -cne 'done') { $Journal.old_current } else {
        Get-ReleaseJunction $ProdRootFull 'current'
    }
    if (-not $id) { return Get-ToolRoot }
    return Join-Path (Join-Path $ProdRootFull 'releases') $id
}

function Read-FenceJson([string]$What, [string]$CodeRoot, [string]$InstanceDir, [string]$Snippet) {
    <# Every way this fails is a probe that did not run to an answer, marked
       for switch-back's emergency proof (Set-ProbeNotRun); an answer, even
       one that reports a problem, is returned as it is. #>
    try {
        try {
            $answer = Invoke-RootPython $CodeRoot $InstanceDir $Snippet @()
        } catch {
            Stop-Refused "BLOCKED: $What cannot run on ${CodeRoot}: $($_.Exception.Message)"
        }
        if ($answer.Code -ne 0 -or $answer.Lines.Count -eq 0) { Stop-Refused "BLOCKED: $What failed on $CodeRoot (exit $($answer.Code))" }
        return ($answer.Lines | Select-Object -Last 1) | ConvertFrom-Json -AsHashtable
    } catch {
        Set-ProbeNotRun $_
        throw
    }
}

function Assert-CutoverFence([string]$ProdRootFull, [string]$CodeRoot, [string]$LockToken,
                             [string]$TargetGeneration = '') {
    <# Everything that must hold immediately before a pointer changes, each
       failure a refusal that changed nothing: the release lock is this
       operation's, the instance is configured, no listener and no live
       lifecycle lock, no writer of this ProdRoot, no DbSpec file held (absent counts as free).
       $CodeRoot answers the probes (Get-OutgoingRoot). $TargetGeneration (a
       capable target's store generation): every file of it free too. #>
    Assert-ReleaseLockHeld $ProdRootFull $LockToken
    $instance = Join-Path $ProdRootFull 'instance'
    if (-not (Test-Path -LiteralPath (Join-Path $instance 'runtime.local.json') -PathType Leaf)) {
        Stop-Refused "no instance configuration: $(Join-Path $instance 'runtime.local.json')"
    }
    $services = Read-FenceJson 'the port/lock proof' $CodeRoot $instance $SERVICES_SNIPPET
    $problem = Get-ServicesProblem $services
    if ($problem) { Stop-Refused $problem }
    $observer = if ($services.ContainsKey('observer')) { $services['observer'] } else { $null }
    $observerPort = if ($observer -is [System.Collections.IDictionary]) { $observer['port'] } else { $null }
    if ($observerPort -isnot [long] -and $observerPort -isnot [int]) {
        Stop-Refused "BLOCKED: the Observer cannot be proven absent: the port/lock proof on $CodeRoot names no Observer port"
    }
    $origin = if ($observer['derived']) { "Caddy port + $OBSERVER_PORT_OFFSET, derived: $CodeRoot has no Observer fact" } else { "the Observer fact of $CodeRoot" }
    Assert-ObserverAbsent $ProdRootFull ([int]$observerPort) @($observer['busy']) $origin
    $writers = @(Get-RunningWriters $ProdRootFull)
    if ($writers.Count -gt 0) {
        $named = ($writers | ForEach-Object { "$($_.Kind) $($_.Name) pid $($_.Pid)" }) -join '; '
        Stop-Refused "BLOCKED: writers of this ProdRoot are running: $named; this tool never ends a process"
    }
    $stores = Read-FenceJson 'the store listing' $CodeRoot $instance $STORES_SNIPPET
    $held = @(Get-HolderProblems $stores -AbsentIsFree)
    if ($TargetGeneration) {
        $held += @(Get-GenerationHolderProblems $TargetGeneration ([System.IO.Path]::GetFileName($TargetGeneration)))
    }
    if ($held.Count -gt 0) { Stop-Refused "BLOCKED: not provably free: $($held -join '; ')" }
    if ($TargetGeneration) { Write-Host "[fence] the target's store generation ${TargetGeneration}: every file free" }
    Write-Host "[fence] services stopped (ports $($services.ports -join ', '); lock $($services.lock)); no writer (probes on $CodeRoot)"
    Write-Host "[fence] port observation made (by the $($services.observation.by))"
    foreach ($name in $stores.Keys) {
        $state = if (-not (Test-Path -LiteralPath $stores[$name].db)) { 'ABSENT (not created here; a switch proves nothing about readiness)' } else { 'FREE' }
        Write-Host "[fence] store $name $($stores[$name].db) $state"
    }
}

function Assert-ObserverAbsent([string]$ProdRootFull, [int]$Port, [object[]]$Holders, [string]$Origin) {
    <# BL-192 Part B D1.2: before a pointer changes, the instance's Observer is
       proven absent: the `probe` of the lane command of the release or
       checkout this tool belongs to answers "not running" for the Observer
       port, AND nothing listens on that port. Read-only: probe signals and
       writes nothing, and this tool still stops nothing. Every other answer is
       a refusal naming what was found. BL-203: the probe reads the machine
       file the instance's paths.machine_config_dir names (as -Config).
       F203-02: unset, nothing names the Observer's machine file (the lane
       command has no default), so absence cannot be proven: refused here,
       before the lane command is called. #>
    $machineFile = Get-MachineConfigFile $ProdRootFull
    if (-not $machineFile) {
        $instanceFile = Join-Path (Join-Path $ProdRootFull 'instance') 'runtime.local.json'
        Stop-Refused "paths.machine_config_dir is not set in ${instanceFile}: the Observer cannot be proven absent; nothing was changed"
    }
    $lane = Join-Path (Join-Path (Get-ToolRoot) (Get-OwnLayout).package) $OBSERVER_PROBE_IN_PACKAGE
    if (-not (Test-Path -LiteralPath $lane -PathType Leaf)) {
        Stop-Refused "BLOCKED: the Observer cannot be proven absent: no lane command at $lane"
    }
    $pwsh = [System.Diagnostics.Process]::GetCurrentProcess().MainModule.FileName
    $probeArgs = @('probe', $Port, '-Config', $machineFile)
    $lines = @(& $pwsh -NoProfile -NonInteractive -File $lane @probeArgs 2>&1 | ForEach-Object { "$_" })
    $code = $LASTEXITCODE
    $said = @($lines | Where-Object { $_.Trim() })
    $answer = @($said | Where-Object { $_.StartsWith('[probe]') }) | Select-Object -Last 1
    if (-not $answer) { $answer = $said | Select-Object -Last 1 }
    $what = "the Observer of port $Port ($Origin)"
    if ($code -eq 0) { Stop-Refused "BLOCKED: $what is running: $answer; this tool never stops it (gepetto stop ends it)" }
    if ($code -eq 5) { Stop-Refused "BLOCKED: $what cannot be proven absent, the probe cannot tell: $answer" }
    if ($code -eq 2) { Stop-Refused "BLOCKED: $what cannot be proven absent, the lane command refused: $answer" }
    if ($code -ne $OBSERVER_NOT_RUNNING) { Stop-Refused "BLOCKED: $what cannot be proven absent: the probe exited $code ($answer)" }
    $held = @($Holders | Where-Object { $null -ne $_ })
    if ($held.Count -gt 0) {
        Stop-Refused "BLOCKED: $what is not running, but its port $Port is held (pid $($held -join ','))"
    }
    Write-Host "[fence] Observer absent: port $Port free; $answer ($Origin; probe by $lane -Config $machineFile)"
}

# --------------------------------------------------------------------------- #
# The emergency fence proof (F191-10 part 1): a failed attempt whose current
# release cannot run its probes. Data and OS reads only, no Python of it.
# --------------------------------------------------------------------------- #

$BINDING_WHAT = 'candidate probes before the stop'
# MIGRATING / MIGRATED: phases receipts of earlier flows (switch, then an
# in-place migration) carry; such a receipt is still SWITCHED or later.
$SWITCHED_PHASES = @('SWITCHED', 'MIGRATING', 'MIGRATED', 'STARTED', 'VERIFIED')
$FAILED_TERMINALS = @('FAILED_AFTER_STOP', 'INCOMPLETE')

function Test-Text($Value) { return $Value -is [string] -and $Value.Length -gt 0 }

function Read-JsonData([string]$Path) {
    <# A JSON object read as data (no code), or $null when it is not one. #>
    try {
        $doc = [System.IO.File]::ReadAllText($Path, $script:UTF8) | ConvertFrom-Json -AsHashtable
    } catch {
        return $null
    }
    if ($doc -isnot [System.Collections.IDictionary]) { return $null }
    return $doc
}

function Get-BindingProblem($Binding, [string]$ReleaseId) {
    <# Why a receipt's binding cannot stand in for the probes of $ReleaseId,
       or $null. The shape is the one the release flow writes. #>
    if ($Binding -isnot [System.Collections.IDictionary]) { return 'the binding is not an object' }
    if ($Binding['release_id'] -cne $ReleaseId) { return "the binding is for release '$($Binding['release_id'])', not $ReleaseId" }
    $services = $Binding['services']
    if ($services -isnot [System.Collections.IDictionary] -or $services.Count -eq 0) { return 'the binding names no service ports' }
    foreach ($key in $services.Keys) {
        $port = $services[$key]
        if (($port -isnot [long] -and $port -isnot [int]) -or $port -lt 1 -or $port -gt 65535) { return "the binding has no valid port for $key" }
    }
    $lock = $Binding['lifecycle_lock']
    if (-not (Test-Text $lock) -or -not [System.IO.Path]::IsPathFullyQualified($lock)) { return 'the binding names no lifecycle lock path' }
    $stores = $Binding['stores']
    if ($stores -isnot [System.Collections.IDictionary] -or $stores.Count -eq 0) { return 'the binding names no stores' }
    foreach ($role in $stores.Keys) {
        $entry = $stores[$role]
        $db = if ($entry -is [System.Collections.IDictionary]) { $entry['db'] } else { $null }
        if (-not (Test-Text $db) -or -not [System.IO.Path]::IsPathFullyQualified($db)) { return "the binding names no store path for $role" }
        $expected = @($SIDECARS | ForEach-Object { "$db$_" }) -join '|'
        if ((@($entry['sidecars']) -join '|') -cne $expected) { return "the binding's sidecars of $role are not this tool's sidecar rule" }
    }
    return $null
}

function Get-FailedAttemptCase([string]$ProdRootFull, $Current, $Previous, $Resuming = $null) {
    <# The qualified case, read as data only: `current` is release X whose
       manifest tag and commit equal the newest receipt R naming X; R reached
       SWITCHED or later and ended FAILED_AFTER_STOP or INCOMPLETE; `previous`
       is R's outgoing release; the journal is that activation, done; R binds
       X's probes. Returns @{ Problem } or @{ Receipt; Binding; ReleaseDir }.
       $Resuming (a capable tool tree's resume): the journal is the
       interrupted switch-back X -> previous instead, any step but done. #>
    $no = { param($Why) return @{ Problem = $Why } }
    if (-not $Current) { return & $no 'there is no current release' }
    $releaseDir = Join-Path (Join-Path $ProdRootFull 'releases') $Current
    $manifest = Read-JsonData (Join-Path $releaseDir $MANIFEST_NAME)
    if ($null -eq $manifest -or -not (Test-Text $manifest['tag']) -or -not (Test-Text $manifest['commit'])) {
        return & $no "releases\$Current\$MANIFEST_NAME names no tag and commit"
    }
    $dir = Join-Path $ProdRootFull $RECEIPT_DIR
    $files = @(Get-ReceiptFiles $ProdRootFull | Sort-Object Name)
    $naming = @()
    foreach ($file in $files) {
        $doc = Read-JsonData $file.FullName
        if ($null -eq $doc) { return & $no "the receipt $($file.FullName) is not readable as JSON; which receipt is newest is unknown" }
        if ((Test-Text $doc['candidate']) -and [System.IO.Path]::GetFileName(([string]$doc['candidate']).TrimEnd('\')) -ieq $Current) {
            $naming += , @{ Path = $file.FullName; Doc = $doc }
        }
    }
    if ($naming.Count -eq 0) { return & $no "no receipt in $dir names releases\$Current" }
    $newest = $naming[-1]
    $doc = $newest.Doc
    $where = "the newest receipt naming releases\$Current ($($newest.Path))"
    if ([System.IO.Path]::GetFileNameWithoutExtension($newest.Path) -cne $doc['attempt_id']) { return & $no "$where is not named by its attempt_id" }
    if ($doc['prod_root'] -ine $ProdRootFull) { return & $no "$where is for another ProdRoot" }
    if ($doc['tag'] -cne $manifest['tag'] -or $doc['commit'] -cne $manifest['commit']) {
        return & $no "$where names $($doc['tag']) @ $($doc['commit']), releases\$Current is $($manifest['tag']) @ $($manifest['commit'])"
    }
    if ($SWITCHED_PHASES -cnotcontains $doc['phase']) { return & $no "$where is at phase $($doc['phase']), not SWITCHED or later" }
    if ($FAILED_TERMINALS -cnotcontains $doc['terminal']) { return & $no "$where ended $(if ($doc['terminal']) { $doc['terminal'] } else { 'without a terminal' }), not FAILED_AFTER_STOP or INCOMPLETE" }
    if (-not $Previous -or $doc['outgoing_release_id'] -cne $Previous) {
        return & $no "previous is $(Format-Pointer $Previous), $where names outgoing $($doc['outgoing_release_id'])"
    }
    $journal = Read-Journal $ProdRootFull
    if ($Resuming) {
        if ($null -eq $journal -or $journal.op -cne 'switch-back' -or $journal.target -cne $Previous -or
                $journal.old_current -cne $Current -or $journal.step -ceq 'done') {
            return & $no "the journal is not the interrupted switch-back $Current -> $Previous"
        }
    } elseif ($null -eq $journal -or $journal.op -cne 'activate' -or $journal.target -cne $Current -or
            $journal.old_current -cne $Previous -or $journal.step -cne 'done') {
        return & $no "the journal is not the activation $Previous -> $Current, done"
    }
    $bindings = @(@($doc['observations']) | Where-Object { $_ -is [System.Collections.IDictionary] -and $_['what'] -ceq $BINDING_WHAT })
    if ($bindings.Count -ne 1) { return & $no "$where holds $($bindings.Count) binding(s) '$BINDING_WHAT', not exactly one" }
    $problem = Get-BindingProblem $bindings[0]['value'] $Current
    if ($problem) { return & $no "${where}: $problem" }
    return @{ Problem = $null; Receipt = $newest.Path; Binding = $bindings[0]['value']; ReleaseDir = $releaseDir }
}

function Get-ProcessModulePaths([uint32]$Id) {
    <# The file names of a process's loaded modules, or $null when they
       cannot be read (no access, exited). #>
    try {
        $process = [System.Diagnostics.Process]::GetProcessById([int]$Id)
    } catch {
        return $null
    }
    try {
        return , @($process.Modules | ForEach-Object { [string]$_.FileName })
    } catch {
        return $null
    } finally {
        $process.Dispose()
    }
}

function Get-EmergencyObservation($Binding, [string]$ReleaseDir, [string]$CurrentLink) {
    <# The emergency proof's four OS observations against a binding: bound
       listeners, the bound lifecycle lock, processes of the release (image,
       command line or a loaded module under $ReleaseDir, $CurrentLink or any
       <ProdRoot>\releases\<id> beside it: a process started through a
       release wrapper names its physical tree, never `current`), and the
       holder test of every bound store and sidecar. Judges nothing.
       Throws when an observation cannot be made: an OS query that errors or
       answers nothing readable. #>
    try {
        $tcp = @(Get-NetTCPConnection -State Listen -ErrorAction Stop)
    } catch {
        throw "the TCP listener table cannot be read ($($_.Exception.Message))"
    }
    if ($tcp.Count -eq 0) { throw 'the TCP listener table came back empty' }
    $bound = @{}
    foreach ($key in $Binding['services'].Keys) { $bound[[int]$Binding['services'][$key]] = $key }
    $listeners = @(foreach ($row in $tcp) {
        if ($bound.ContainsKey([int]$row.LocalPort)) { [pscustomobject]@{ Port = [int]$row.LocalPort; Key = $bound[[int]$row.LocalPort]; Pid = [uint32]$row.OwningProcess } }
    })

    $lockPath = [string]$Binding['lifecycle_lock']
    # Absent only when the file system says so; any other failure to look is unreadable.
    $lock = try { [void](Get-Item -LiteralPath $lockPath -Force -ErrorAction Stop); $null } catch [System.Management.Automation.ItemNotFoundException] {
        'absent'
    } catch {
        "unreadable: $($_.Exception.Message)"
    }
    if ($null -eq $lock) {
        $holder = Read-JsonData $lockPath
        $holderPid = if ($null -ne $holder) { $holder['pid'] } else { $null }
        $lock = if (($holderPid -isnot [long] -and $holderPid -isnot [int]) -or $holderPid -le 0 -or $holderPid -gt [uint32]::MaxValue) {
            'unreadable: no holder pid'
        } elseif (Test-ProcessGone ([uint32]$holderPid)) { "holder pid $holderPid gone" } else { "held by live pid $holderPid" }
    }

    try {
        $table = @(Get-CimInstance Win32_Process -ErrorAction Stop)
    } catch {
        throw "BLOCKED: the process table cannot be read ($($_.Exception.Message))"
    }
    if ($table.Count -eq 0) { throw 'BLOCKED: the process table came back empty' }
    $byId = @{}
    foreach ($process in $table) { $byId[[uint32]$process.ProcessId] = $process }
    $own = [System.Collections.Generic.HashSet[uint32]]::new()
    $id = [uint32]$PID
    while ($byId.ContainsKey($id) -and $own.Add($id)) { $id = [uint32]$byId[$id].ParentProcessId }
    $releases = Join-Path ([System.IO.Path]::GetDirectoryName([System.IO.Path]::GetFullPath($CurrentLink).TrimEnd('\'))) 'releases'
    $roots = @(foreach ($root in @($ReleaseDir, $CurrentLink, $releases)) {
        $full = [System.IO.Path]::GetFullPath($root).TrimEnd('\')
        "$full\"; "$($full.Replace('\', '/'))/"
    })
    $under = { param($Text) foreach ($root in $roots) { if ($Text -and $Text.IndexOf($root, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) { return $true } }; return $false }
    # Which release a process of this ProdRoot really is: the
    # releases\<id> its path or a module names, the release `current` names
    # for a `current` spelling, else the release under proof.
    $currentFull = [System.IO.Path]::GetFullPath($CurrentLink).TrimEnd('\')
    $currentId = try { Get-ReleaseJunction ([System.IO.Path]::GetDirectoryName($currentFull)) 'current' } catch { $null }
    $releasePattern = '(?i)' + [regex]::Escape("$([System.IO.Path]::GetFullPath($releases).TrimEnd('\'))\") + '(?<id>[^\\"\s]+)'
    $releaseOf = {
        param($Process)
        $texts = @("$($Process.ExecutablePath) $($Process.CommandLine)") + @(Get-ProcessModulePaths ([uint32]$Process.ProcessId) | Where-Object { $_ })
        foreach ($text in $texts) {
            $normal = ([string]$text).Replace('/', '\')
            $hit = [regex]::Match($normal, $releasePattern)
            if ($hit.Success) { return $hit.Groups['id'].Value }
            if ($currentId -and $normal.IndexOf("$currentFull\", [System.StringComparison]::OrdinalIgnoreCase) -ge 0) { return $currentId }
        }
        return [System.IO.Path]::GetFileName($ReleaseDir.TrimEnd('\'))
    }
    $judge = {
        param($Process)
        $line = [string]$Process.CommandLine
        $modules = Get-ProcessModulePaths ([uint32]$Process.ProcessId)
        if (& $under "$($Process.ExecutablePath) $line") { return 'release' }
        if ($null -ne $modules -and @($modules | Where-Object { & $under $_ }).Count -gt 0) { return 'release' }
        # As the writer check: a python or tunnel-client that cannot be read cannot be cleared.
        if ([string]$Process.Name -match $WRITER_IMAGE -and ([string]::IsNullOrWhiteSpace($line) -or $null -eq $modules)) { return 'unreadable' }
        return $null
    }
    $found = @(foreach ($process in $table) {
        if ($own.Contains([uint32]$process.ProcessId)) { continue }
        $kind = & $judge $process
        if ($kind) { [pscustomobject]@{ Kind = $kind; Pid = [uint32]$process.ProcessId; Name = [string]$process.Name; Release = $(if ($kind -ceq 'release') { & $releaseOf $process }) } }
    })
    for ($round = 0; $round -lt 3 -and @($found | Where-Object Kind -eq 'unreadable').Count -gt 0; $round++) {
        Start-Sleep -Milliseconds 300
        $found = @(foreach ($item in $found) {
            if ($item.Kind -ne 'unreadable') { $item; continue }
            if (Test-ProcessGone $item.Pid) { continue }
            $now = @(Get-CimInstance Win32_Process -Filter "ProcessId=$($item.Pid)" -ErrorAction SilentlyContinue |
                Where-Object { [uint32]$_.ProcessId -eq $item.Pid }) | Select-Object -First 1
            if ($null -eq $now) { $item; continue }
            $kind = & $judge $now
            if ($kind) { [pscustomobject]@{ Kind = $kind; Pid = $item.Pid; Name = [string]$now.Name; Release = $(if ($kind -ceq 'release') { & $releaseOf $now }) } }
        })
    }

    $stores = [ordered]@{}
    foreach ($role in $Binding['stores'].Keys) { $stores[$role] = @{ db = [string]$Binding['stores'][$role]['db'] } }
    return [pscustomobject]@{
        Listeners = $listeners; Lock = $lock; LockPath = $lockPath; Processes = $found
        Held = @(Get-HolderProblems $stores -AbsentIsFree); Stores = $stores
    }
}

function Get-EmergencyProblem($Observation, [string]$ReleaseName) {
    <# The first refusal an emergency observation proves, in today's shapes,
       or $null when every fact holds. #>
    if ($Observation.Listeners.Count -gt 0) {
        $ports = ($Observation.Listeners | Sort-Object Port | ForEach-Object { "$($_.Port) (pid $($_.Pid))" }) -join ', '
        return "services are running: listener on port $ports"
    }
    if ($Observation.Lock -ne 'absent' -and $Observation.Lock -notlike 'holder pid * gone') {
        return "a lifecycle lock is held ($($Observation.Lock)): $($Observation.LockPath)"
    }
    $running = @($Observation.Processes | Where-Object Kind -eq 'release')
    if ($running.Count -gt 0) {
        # Each process is named with the release it really belongs to.
        $of = { param($Item) if ($Item.PSObject.Properties['Release'] -and $Item.Release) { "releases\$($Item.Release)" } else { $ReleaseName } }
        $owners = @($running | ForEach-Object { & $of $_ } | Select-Object -Unique)
        if ($owners.Count -eq 1) {
            $named = ($running | ForEach-Object { "$($_.Name) pid $($_.Pid)" }) -join '; '
            return "BLOCKED: processes of $($owners[0]) are running: $named; this tool never ends a process"
        }
        $named = ($running | ForEach-Object { "$($_.Name) pid $($_.Pid) ($(& $of $_))" }) -join '; '
        return "BLOCKED: processes are running: $named; this tool never ends a process"
    }
    $unreadable = @($Observation.Processes | Where-Object Kind -eq 'unreadable')
    if ($unreadable.Count -gt 0) {
        $named = ($unreadable | ForEach-Object { "$($_.Name) pid $($_.Pid)" }) -join '; '
        return "BLOCKED: processes that cannot be read cannot be cleared: $named; this tool never ends a process"
    }
    if ($Observation.Held.Count -gt 0) { return "BLOCKED: not provably free: $($Observation.Held -join '; ')" }
    return $null
}

function Assert-EmergencyFence([string]$ProdRootFull, $Case, [string]$LockToken) {
    <# The fence's facts proven from the failed attempt's binding with
       PowerShell and OS means only: the release lock is this operation's,
       the instance is configured, no listener on a bound port, the bound
       lifecycle lock absent or its holder gone, no process of the failed
       release, no writer of this ProdRoot (as today), every bound store and
       sidecar free (absent counts as free). Each failure a refusal. #>
    Assert-ReleaseLockHeld $ProdRootFull $LockToken
    $instance = Join-Path $ProdRootFull 'instance'
    if (-not (Test-Path -LiteralPath (Join-Path $instance 'runtime.local.json') -PathType Leaf)) {
        Stop-Refused "no instance configuration: $(Join-Path $instance 'runtime.local.json')"
    }
    $name = "releases\$([System.IO.Path]::GetFileName($Case.ReleaseDir))"
    try {
        $observation = Get-EmergencyObservation $Case.Binding $Case.ReleaseDir (Join-Path $ProdRootFull 'current')
    } catch {
        $message = $_.Exception.Message
        Stop-Refused $(if ($message.StartsWith('BLOCKED: ')) { $message } else { "BLOCKED: the emergency proof cannot observe: $message" })
    }
    $problem = Get-EmergencyProblem $observation $name
    if ($problem) { Stop-Refused $problem }
    # The Observer (D1.2): the bound fact's port, else Caddy + 820 by the port contract.
    $bound = $Case.Binding['services']
    $observerPort = if ($bound.Contains('epoptis')) { $bound['epoptis'] } elseif ($bound.Contains('caddy')) { [long]$bound['caddy'] + $OBSERVER_PORT_OFFSET } else { $null }
    if ($observerPort -isnot [long] -and $observerPort -isnot [int]) {
        Stop-Refused "BLOCKED: the Observer cannot be proven absent: the binding of $($Case.Receipt) names no Observer or Caddy port"
    }
    try {
        $table = @(Get-NetTCPConnection -State Listen -ErrorAction Stop)
    } catch {
        Stop-Refused "BLOCKED: the emergency proof cannot observe: the TCP listener table cannot be read ($($_.Exception.Message))"
    }
    $holders = @($table | Where-Object { [int]$_.LocalPort -eq [int]$observerPort } | ForEach-Object { [uint32]$_.OwningProcess })
    $origin = if ($bound.Contains('epoptis')) { 'the bound Observer port' } else { "Caddy port + $OBSERVER_PORT_OFFSET, derived: the binding has no Observer port" }
    Assert-ObserverAbsent $ProdRootFull ([int]$observerPort) $holders $origin
    $writers = @(Get-RunningWriters $ProdRootFull)
    if ($writers.Count -gt 0) {
        $named = ($writers | ForEach-Object { "$($_.Kind) $($_.Name) pid $($_.Pid)" }) -join '; '
        Stop-Refused "BLOCKED: writers of this ProdRoot are running: $named; this tool never ends a process"
    }
    Write-Host "[fence] emergency proof (receipt $($Case.Receipt)): no listener on $($Case.Binding['services'].Count) bound port(s) ($(@($Case.Binding['services'].Keys | Sort-Object) -join ', ')); lifecycle lock $($observation.Lock); no process of $name or current; no writer"
    foreach ($role in $observation.Stores.Keys) {
        $db = $observation.Stores[$role].db
        $state = if (-not (Test-Path -LiteralPath $db)) { 'ABSENT (not created here; a switch proves nothing about readiness)' } else { 'FREE' }
        Write-Host "[fence] store $role $db $state"
    }
}

# --------------------------------------------------------------------------- #
# A failed release is never a cut-over target (F191-11). Receipts read as
# data: one proves a failure; a missing one proves nothing, not a success.
# --------------------------------------------------------------------------- #

function Get-CutoverTargetProblem([string]$ProdRootFull, [string]$Target, [string]$Current = '',
                                  [switch]$SwitchBack, [string]$ExcludeAttempt = '') {
    <# Why a NEW cut-over to $Target is refused, or $null (never asked on a
       -Resume). Proven failed: the newest readable receipt naming $Target
       has its manifest's tag and commit, reached SWITCHED or later and ended
       FAILED_AFTER_STOP or INCOMPLETE. Not judgeable: any receipt that
       cannot be read -- except the return from a completed activation (a
       switch-back whose journal is `activate`, target = $Current,
       old_current = $Target, done), whose journal is its independent proof.
       $ExcludeAttempt: the release flow's own attempt, not yet a verdict. #>
    $dir = Join-Path $ProdRootFull $RECEIPT_DIR
    $unreadable = [System.Collections.Generic.List[string]]::new()
    $newest = $null
    foreach ($file in @(Get-ReceiptFiles $ProdRootFull | Sort-Object Name)) {
        if ($ExcludeAttempt -and [System.IO.Path]::GetFileNameWithoutExtension($file.Name) -ceq $ExcludeAttempt) { continue }
        $doc = Read-JsonData $file.FullName
        if ($null -eq $doc) { $unreadable.Add($file.FullName); continue }
        if ((Test-Text $doc['candidate']) -and [System.IO.Path]::GetFileName(([string]$doc['candidate']).TrimEnd('\')) -ieq $Target) {
            $newest = @{ Path = $file.FullName; Doc = $doc }
        }
    }
    if ($null -ne $newest) {
        $manifest = Read-JsonData (Join-Path (Join-Path (Join-Path $ProdRootFull 'releases') $Target) $MANIFEST_NAME)
        $doc = $newest.Doc
        if ($null -ne $manifest -and (Test-Text $manifest['tag']) -and $doc['tag'] -ceq $manifest['tag'] -and
                $doc['commit'] -ceq $manifest['commit'] -and $SWITCHED_PHASES -ccontains $doc['phase'] -and
                $FAILED_TERMINALS -ccontains $doc['terminal']) {
            return "release $Target is a failed release attempt: its receipt $($newest.Path) ended $($doc['terminal']) after the cut-over (phase $($doc['phase'])); a failed release is never made current again; release a new tag instead"
        }
    }
    if ($unreadable.Count -eq 0) { return $null }
    if ($SwitchBack -and $Current) {
        $journal = Read-Journal $ProdRootFull
        if ($null -ne $journal -and $journal.op -ceq 'activate' -and $journal.target -ceq $Current -and
                $journal.old_current -ceq $Target -and $journal.step -ceq 'done') {
            Write-Host "[guard] $($unreadable.Count) receipt(s) cannot be read; this is the return from the completed activation $Target -> $Current (the journal), and no readable receipt proves releases\$Target failed"
            return $null
        }
    }
    return "the receipt $($unreadable[0]) cannot be read; whether release $Target failed cannot be judged, so it is not made current$(if ($unreadable.Count -gt 1) { " ($($unreadable.Count) unreadable receipts)" })"
}

# --------------------------------------------------------------------------- #
# The activation journal
# --------------------------------------------------------------------------- #

function Get-JournalPath([string]$ProdRootFull) {
    return Join-Path $ProdRootFull $JOURNAL_NAME
}

function Read-Journal([string]$ProdRootFull) {
    <# The journal, or $null when there is none. Anything that is not exactly
       the journal shape is a refusal naming the file. #>
    $path = Get-JournalPath $ProdRootFull
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        if (Test-Path -LiteralPath $path) { Stop-Refused "unparsable activation journal ${path}: not a file" }
        return $null
    }
    try {
        $journal = [System.IO.File]::ReadAllText($path, $script:UTF8) | ConvertFrom-Json -AsHashtable
    } catch {
        Stop-Refused "unparsable activation journal ${path}: $($_.Exception.Message)"
    }
    if ($journal -isnot [System.Collections.IDictionary]) { Stop-Refused "unparsable activation journal ${path}: not a JSON object" }
    $keys = (@($journal.Keys) | Sort-Object) -join ','
    if ($keys -cne $JOURNAL_KEYS) { Stop-Refused "unparsable activation journal ${path}: keys {$keys}, expected {$JOURNAL_KEYS}" }
    if ($JOURNAL_OPS -cnotcontains $journal.op) { Stop-Refused "unparsable activation journal ${path}: op '$($journal.op)'" }
    if ($JOURNAL_STEPS -cnotcontains $journal.step) { Stop-Refused "unparsable activation journal ${path}: step '$($journal.step)'" }
    if ($journal.target -isnot [string] -or $journal.target -notmatch $SAFE_NAME) {
        Stop-Refused "unparsable activation journal ${path}: target '$($journal.target)'"
    }
    if ($null -ne $journal.old_current -and ($journal.old_current -isnot [string] -or $journal.old_current -notmatch $SAFE_NAME)) {
        Stop-Refused "unparsable activation journal ${path}: old_current '$($journal.old_current)'"
    }
    return $journal
}

function Get-UtcStamp {
    return [DateTime]::UtcNow.ToString("yyyy-MM-dd'T'HH:mm:ss.fff'Z'", [System.Globalization.CultureInfo]::InvariantCulture)
}

function Write-Journal([string]$ProdRootFull, $Journal) {
    $Journal.updated_at = Get-UtcStamp
    $document = [ordered]@{
        op = $Journal.op; target = $Journal.target; old_current = $Journal.old_current
        step = $Journal.step; started_at = $Journal.started_at; updated_at = $Journal.updated_at
    }
    Write-DurableFile (Get-JournalPath $ProdRootFull) (($document | ConvertTo-Json) + "`n") -Replace
}

function Complete-Journal([string]$ProdRootFull, $Journal, [string]$Until = 'done') {
    <# Drives the journal from its recorded step to done. Every decision comes
       from the journal; the junctions on disk are only ever overwritten.
       -Until current_done stops after `current` (an adoption writes its
       cut-over record there; a second call finishes the journal). #>
    if ($Journal.step -ceq 'intent') {
        if ($Journal.old_current) {
            Set-ReleaseJunction $ProdRootFull 'previous' $Journal.old_current
            Write-Host "    previous -> releases\$($Journal.old_current)"
        } else {
            Write-Host '    previous stays absent (first cut-over)'
        }
        $Journal.step = 'previous_done'
        Write-Journal $ProdRootFull $Journal
    }
    if ($Journal.step -ceq 'previous_done') {
        Set-ReleaseJunction $ProdRootFull 'current' $Journal.target
        Write-Host "    current  -> releases\$($Journal.target)"
        $Journal.step = 'current_done'
        Write-Journal $ProdRootFull $Journal
    }
    if ($Journal.step -ceq 'current_done' -and $Until -ceq 'done') {
        $Journal.step = 'done'
        Write-Journal $ProdRootFull $Journal
    }
}

function Format-Pointer($Id) {
    if ($Id) { return "releases\$Id" }
    return 'absent'
}

function Assert-ResumableJournal([string]$ProdRootFull, $Journal, $Expected) {
    <# Read-only. A pending journal is finished only when its releases exist
       here, the pointers are a state an interruption of exactly that journal
       leaves (intent: current untouched; previous_done: previous re-pointed,
       current old, gone or new; current_done: both re-pointed), and -- with
       $Expected @{Tag; Commit}, inside a release operation -- it is that
       operation's own activate of Tag @ Commit. #>
    $path = Get-JournalPath $ProdRootFull
    $what = "$($Journal.op) -> $($Journal.target) at step $($Journal.step)"
    foreach ($id in @($Journal.target, $Journal.old_current)) {
        if (-not $id) { continue }
        $dir = Join-Path (Join-Path $ProdRootFull 'releases') $id
        if (-not (Test-Path -LiteralPath $dir -PathType Container)) {
            Stop-Refused "orphaned activation journal ${path} ($what): releases\$id does not exist; the journal is left as it is"
        }
    }
    $current = Get-ReleaseJunction $ProdRootFull 'current'
    $previous = Get-ReleaseJunction $ProdRootFull 'previous'
    $old = $Journal.old_current
    $previousDone = -not $old -or $previous -ceq $old
    $coherent = switch ($Journal.step) {
        'intent' { $current -ceq $old }
        'previous_done' { $previousDone -and ($null -eq $current -or $current -ceq $old -or $current -ceq $Journal.target) }
        'current_done' { $previousDone -and $current -ceq $Journal.target }
    }
    if (-not $coherent) {
        Stop-Refused ("activation journal ${path} ($what, old current $(Format-Pointer $old)) does not match the pointers " +
            "(current $(Format-Pointer $current), previous $(Format-Pointer $previous)); the journal is left as it is")
    }
    if (-not $Expected) { return }
    $manifest = Read-ReleaseManifest (Join-Path (Join-Path $ProdRootFull 'releases') $Journal.target)
    if ($Journal.op -cne 'activate' -or $Journal.target -cne $Expected.Tag -or
            $manifest.tag -cne $Expected.Tag -or $manifest.commit -cne $Expected.Commit) {
        Stop-Refused ("foreign activation journal ${path} ($what; releases\$($Journal.target) is $($manifest.tag) @ $($manifest.commit)): " +
            "this operation activates $($Expected.Tag) @ $($Expected.Commit) and never finishes another's cut-over; the journal is left as it is")
    }
}

function Assert-ResumeTarget([string]$ProdRootFull, $Journal) {
    <# Finishing a journal makes its target current, so the target must pass
       what a new cut-over's target passes. "Already current" is not among
       them: a current_done journal's target is current by design. A probe
       that did not run is handed on to the emergency branch
       (Assert-ResumeFence). #>
    try {
        [void](Assert-CutoverPreconditions $ProdRootFull $Journal.target)
    } catch {
        if (-not (Test-Refused $_) -or (Test-ProbeNotRun $_)) { throw }
        Stop-Refused ("the interrupted $($Journal.op) -> $($Journal.target) (step $($Journal.step)) is not finished: " +
            "$($_.Exception.Message). $(Get-JournalPath $ProdRootFull) and the pointers are left as they are. Way out: " +
            "tools\release\README.md, activate, switch-back, resume -- repair or re-materialize " +
            "releases\$($Journal.target), or set current/previous by hand and only then remove the journal")
    }
}

function Resume-Journal([string]$ProdRootFull, [string]$LockToken, $Expected, [switch]$Always) {
    <# Runs on every tool start: an interrupted cut-over is finished before
       anything else is decided, and only behind the fence. -Always fences
       even when nothing is pending (-Resume). Returns the journal (or $null). #>
    $journal = Read-Journal $ProdRootFull
    $pending = $null -ne $journal -and $journal.step -cne 'done'
    # A pending journal: the target's stores are checked, the fence on old_current
    # has switch-back's emergency branch, and a thaw follows only a durable
    # approval of its operation. No prompt, no new freeze record, no guard.
    if ($pending -and $null -ne (Get-LinkAttributes (Get-AdoptionRecordPath $ProdRootFull))) {
        # An adoption's cut-over: only the adoption's own -Resume proves the
        # handed-over root unreachable before it finishes the journal.
        Stop-Refused ("the interrupted $($journal.op) -> $($journal.target) at step $($journal.step) is the cut-over of an adoption " +
            "($(Get-AdoptionRecordPath $ProdRootFull)): only activate -Tag $($journal.target) -ProdRoot $ProdRootFull -AdoptFrom <handed-over root> " +
            "-Resume finishes it; the journal and the pointers are left as they are")
    }
    if ($pending) {
        Assert-ResumableJournal $ProdRootFull $journal $Expected
        Assert-ResumeStores $ProdRootFull $journal
        Assert-ResumeFence $ProdRootFull $journal $LockToken
    } elseif ($Always) {
        Assert-CutoverFence $ProdRootFull (Get-OutgoingRoot $ProdRootFull $journal) $LockToken
    }
    if ($pending) {
        Write-Host "[resume] finishing the interrupted $($journal.op) -> $($journal.target) from step $($journal.step) ($(Get-JournalPath $ProdRootFull))"
        Complete-Journal $ProdRootFull $journal
        Write-Host "[resume] $($journal.op) -> $($journal.target) done"
        Resolve-ResumedTarget $ProdRootFull $journal
    } elseif ($Always) {
        Resolve-FrozenCurrent $ProdRootFull $journal
    }
    return $journal
}

function Start-Cutover([string]$ProdRootFull, [string]$Op, [string]$Target, $OldCurrent) {
    $journal = @{
        op = $Op; target = $Target; old_current = $OldCurrent
        step = 'intent'; started_at = (Get-UtcStamp); updated_at = ''
    }
    Write-Journal $ProdRootFull $journal
    Write-Host "[journal] $Op -> $Target (old current: $(if ($OldCurrent) { $OldCurrent } else { 'none' }))"
    Complete-Journal $ProdRootFull $journal
}

# --------------------------------------------------------------------------- #
# The cut-over both tools run
# --------------------------------------------------------------------------- #

function Assert-CutoverPreconditions([string]$ProdRootFull, [string]$Id, [switch]$OwnReader) {
    <# Everything a release must pass to become current, in order; each
       failure is a refusal. Run for a new cut-over's target and for the
       target of every pending journal before it is finished. Needs
       $script:Uv. The state of production is the fence's, run after this.
       -OwnReader: the manifest is read by the target's own interpreter and
       code (Read-ReleaseManifest -OwnInterpreter); every other check is the
       same PowerShell. Returns the verified manifest. #>
    $releaseDir = Join-Path (Join-Path $ProdRootFull 'releases') $Id
    $attributes = Get-LinkAttributes $releaseDir
    if ($null -eq $attributes -or ($attributes -band [System.IO.FileAttributes]::Directory) -eq 0) {
        Stop-Refused "no release $Id at $releaseDir"
    }
    if (($attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) { Stop-Refused "$releaseDir is a reparse point, not a release" }
    $manifest = Read-ReleaseManifest $releaseDir -OwnInterpreter:$OwnReader
    if ($manifest.rehearsal) { Assert-RehearsalTargetAllowed $ProdRootFull }
    try {
        $problem = Get-ReleaseIntegrityProblem $releaseDir $manifest.tree_digest $manifest.venv_digest $manifest.caddy.sha256 (Get-ReleaseLayout $releaseDir).package
    } catch {
        $problem = $_.Exception.Message
    }
    if ($problem) { Stop-Refused "release $Id failed verification: $problem" }
    Write-Host "[verify] release $Id intact ($($manifest.tag) @ $($manifest.commit))"
    try {
        $base = Assert-ReleaseInterpreter $releaseDir $manifest.python
    } catch {
        Stop-Refused "release $Id interpreter check failed: $($_.Exception.Message)"
    }
    Write-Host "[verify] interpreter $base reports Python $($manifest.python)"
    return $manifest
}

function Write-StartHint([string]$ProdRootFull) {
    <# `start --release`, never a bare `start`: only `start --release`
       refuses a planned snapshot/seed restore instead of running it
       unattended. The entry is $PROD_FORWARDER when the release `current` names
       carries $RELEASE_ENTRY (Get-ForwarderName) and the forwarder is
       installed, else that release's own entry behind `current`. A release
       without it (one that predates BL-205, reached only through the retired
       gepetto.cmd) gets no start line: these tools name no entry for it,
       and neither does a `current` that cannot be read. #>
    $currentDir = $null
    $entry = $null
    $why = 'current cannot be read'
    try {
        $currentDir = Join-Path (Join-Path $ProdRootFull 'releases') (Get-ReleaseJunction $ProdRootFull 'current')
        $forwarder = Join-Path $ProdRootFull (Get-ForwarderName $currentDir)
        $entry = if (Test-Path -LiteralPath $forwarder -PathType Leaf) { $forwarder } else { Join-Path $ProdRootFull 'current\bin\os.cmd' }
    } catch { $why = $_.Exception.Message }
    $wayBack = "  way back: switch-back.ps1 of the newest release on disk with -ProdRoot `"$ProdRootFull`", then a start as above (tools\release\README.md, activate, switch-back, resume)"
    if (-not $entry) {
        Write-Host "next (services are NOT started by this tool): no start is named ($why)"
        Write-Host $wayBack
        return
    }
    Write-Host 'next (services are NOT started by this tool), from a directory outside every worktree:'
    Write-Host "  `"$entry`" start --release"
    Write-Host $wayBack
}
