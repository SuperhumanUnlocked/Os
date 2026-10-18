<#
.SYNOPSIS
    Shared mechanics of the release tools (BL-162 AP-3): dot-sourced by
    materialize.ps1, activate.ps1 and switch-back.ps1. Defines functions and
    constants only; dot-sourcing it does nothing else.

.DESCRIPTION
    One definition of each thing more than one tool must agree on:

    * the digest domain and listings (materialize writes them, activate and
      switch-back re-verify them with the same code);
    * the managed-interpreter check (step 6b; re-run before every cut-over);
    * the activation journal <ProdRoot>\activation.json and its recovery;
    * the current / previous junctions.

    JOURNAL. {op, target, old_current, step, started_at, updated_at};
    op = activate | switch-back, step = intent -> previous_done ->
    current_done -> done. Every write is atomic (temporary beside it, flushed,
    renamed over it; never in place). Every tool start that finds a step other
    than done finishes the remaining re-points from the journal alone -- never
    from what the junctions on disk currently say -- and every re-point is
    remove + create, so finishing twice is finishing once. A journal that does
    not parse as exactly this shape stops every tool, naming the file: nothing
    is re-pointed and nothing is started.

    Python is reached only by subprocess (`python -I -c`), on the interpreter
    and code of the tool's own root (<root>\tools\release\..\..): the WO-2-C
    manifest reader and the bootstrap's port and lock probes are reused, not
    restated, and no Python module gains an import edge.
#>

$DEFAULT_PROD_ROOT = 'D:\Gepetto_Prod'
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
$CADDY_RELATIVE = 'Gepetto\EC\caddy\runtime\caddy.exe'
# Outside the tree inventory (concept v1.4 section 3.2 step 7): the venv has its
# own digest, bytecode is derived, the Caddy binary is pinned by the manifest's
# caddy.sha256, and the two files written last cannot list themselves.
$TREE_EXCLUDED_FILES = @(
    'Gepetto/EC/caddy/runtime/caddy.exe',
    $MANIFEST_NAME,
    $FILES_NAME
)
$VENV_DIGEST_DIRS = @('Lib/site-packages', 'Scripts')

$script:UTF8 = [System.Text.UTF8Encoding]::new($false)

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

function Get-TreeDomain([string]$ReleaseDir) {
    $paths = [System.Collections.Generic.List[string]]::new()
    foreach ($relative in Get-RelativeFiles $ReleaseDir) {
        if ($relative.StartsWith('.venv/')) { continue }
        if (Test-BytecodePath $relative) { continue }
        if ($TREE_EXCLUDED_FILES -contains $relative) { continue }
        $paths.Add($relative)
    }
    $paths.Sort([System.StringComparer]::Ordinal)
    return , $paths
}

function Format-Listing([string]$Base, [System.Collections.Generic.List[string]]$Paths, [string]$Prefix = '') {
    <# `<sha256>  <path>` per line, in the order given, LF, final LF. #>
    $builder = [System.Text.StringBuilder]::new()
    foreach ($relative in $Paths) {
        $full = Join-Path $Base ($Prefix + $relative)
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
    [string]$ReleaseDir, [string]$TreeDigest, [string]$VenvDigest, [string]$CaddySha256
) {
    <# The full verification of a release tree against its manifest values.
       $null when the release is intact; otherwise the FIRST problem, naming
       the path it concerns: the file list is canonical and is what
       tree_digest names; every listed file exists with its sha256; no file in
       the digest domain is unlisted; venv_digest recomputes; caddy.exe is the
       binary caddy.sha256 names. #>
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
    $domain = Get-TreeDomain $ReleaseDir   # one List object; assign before iterating
    foreach ($relative in $domain) {
        if (-not $listed.Contains($relative)) { return "${relative}: in the release tree but not listed" }
    }
    if (('sha256:' + (Get-TextSha256Hex (Get-VenvListing $ReleaseDir))) -cne $VenvDigest) {
        return '.venv: venv_digest does not recompute'
    }
    $caddy = Join-Path $ReleaseDir $CADDY_RELATIVE
    $caddyName = $CADDY_RELATIVE.Replace('\', '/')
    if (-not (Test-Path -LiteralPath $caddy -PathType Leaf)) { return "${caddyName}: missing" }
    if ((Get-Sha256Hex $caddy) -cne $CaddySha256) { return "${caddyName}: does not match caddy.sha256" }
    return $null
}

function Write-DurableFile([string]$Path, [string]$Text, [switch]$Replace) {
    <# Beside-then-rename, flushed first (pattern copied from
       tools/dev-lanes.core.ps1 Write-DurableFile / Write-ControlState): a
       reader never sees half a file, and the rename never outlives its own
       bytes. The temporary is a sibling, so the rename stays same-volume and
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

function Assert-ReleaseInterpreter([string]$ReleaseDir, [string]$PythonVersion) {
    <# The venv's base interpreter is the one the manifest names: uv-managed,
       present, reporting `python`, and equal to the release's own pin.
       Needs $script:Uv. #>
    $cfg = Join-Path $ReleaseDir '.venv\pyvenv.cfg'
    if (-not (Test-Path -LiteralPath $cfg -PathType Leaf)) { throw ".venv\pyvenv.cfg is missing" }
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
    $pinFile = Join-Path $ReleaseDir '.python-version'
    $pin = if (Test-Path -LiteralPath $pinFile) {
        @(Get-Content -LiteralPath $pinFile | ForEach-Object { $_.Trim() } | Where-Object { $_ -and -not $_.StartsWith('#') }) |
            Select-Object -First 1
    }
    if ("$pin" -cne $PythonVersion) {
        throw "the release pins Python '$pin' in .python-version but its interpreter is $PythonVersion; a release names one exact interpreter"
    }
    return $base
}

# --------------------------------------------------------------------------- #
# Python probes, by subprocess on the tool's own root
# --------------------------------------------------------------------------- #

# The WO-2-C reader: strict manifest v1, then the raw document it validated.
$READER_SNIPPET = @'
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from Gepetto.persistence import state_root
root = Path(sys.argv[2])
try:
    ident = state_root.release_identity(root=root)
except state_root.ReleaseManifestError as error:
    print(json.dumps({"error": error.detail}))
    raise SystemExit(0)
if ident is None:
    print(json.dumps({"error": "no release.json"}))
    raise SystemExit(0)
doc = json.loads((root / "release.json").read_text(encoding="utf-8"))
print(json.dumps({"manifest": doc, "root": str(ident.root)}))
'@

# "Services stopped": no listener on any port the instance configures for the
# managed services, and no lifecycle lock held by a live or unverifiable owner.
# The bootstrap's own config loader, port resolution, port observation and
# holder classification -- read-only, as the bootstrap uses them.
$SERVICES_SNIPPET = @'
import json, sys
sys.path.insert(0, sys.argv[1])
from Gepetto.EC.bootstrap import probes
from Gepetto.EC.bootstrap.facts import SERVICE_FACTS
from Gepetto.EC.bootstrap.ports import expected_port
from Gepetto.EC.mainhost_lifecycle.guard import (
    LOCK_FILENAME, HolderVerdict, LockHolder, classify_holder, process_is_live,
)
config, error = probes.load_config_safely()
if config is None:
    print(json.dumps({"error": error}))
    raise SystemExit(0)
context = config.as_context()
ports = sorted({expected_port(fact, context) for fact in SERVICE_FACTS})
observed = probes.observe_ports(ports)
busy = {str(port): [item.pid for item in seen.listeners] for port, seen in observed.items() if seen.listeners}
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
print(json.dumps({"ports": ports, "busy": busy, "lock": lock, "lock_path": str(lock_path),
                  "stale_ok": lock == HolderVerdict.STALE.value}))
'@

function Get-ToolRoot {
    return [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
}

function Invoke-ToolPython([string]$Snippet, [string[]]$Arguments, [hashtable]$Environment = @{}) {
    <# Runs a snippet on the tool root's interpreter with -I (no PYTHON*
       variables, no cwd on sys.path); the snippet puts the tool root on
       sys.path itself. Returns the parsed JSON of its single stdout line. #>
    $root = Get-ToolRoot
    $python = Join-Path $root '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        Stop-Refused "the release tools need their root's interpreter: $python is missing"
    }
    $saved = @{}
    foreach ($name in $Environment.Keys) {
        $saved[$name] = [Environment]::GetEnvironmentVariable($name)
        if ($null -eq $Environment[$name]) {
            Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
        } else {
            Set-Item -LiteralPath "Env:$name" -Value $Environment[$name]
        }
    }
    try {
        $out = Invoke-Native 'python probe' $python (@('-I', '-c', $Snippet, $root) + $Arguments)
    } finally {
        foreach ($name in $saved.Keys) {
            if ($null -eq $saved[$name]) {
                Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
            } else {
                Set-Item -LiteralPath "Env:$name" -Value $saved[$name]
            }
        }
    }
    return ($out | Select-Object -Last 1) | ConvertFrom-Json -AsHashtable
}

function Read-ReleaseManifest([string]$ReleaseDir) {
    $answer = Invoke-ToolPython $READER_SNIPPET @($ReleaseDir)
    if ($answer.ContainsKey('error')) { Stop-Refused "${ReleaseDir}\${MANIFEST_NAME}: $($answer.error)" }
    return $answer.manifest
}

function Assert-ServicesStopped([string]$InstanceDir) {
    $answer = Invoke-ToolPython $SERVICES_SNIPPET @() @{ GEPETTO_INSTANCE_DIR = $InstanceDir; GEPETTO_ROOT = $null }
    if ($answer.ContainsKey('error')) { Stop-Refused "cannot prove the services stopped: configuration did not load ($($answer.error))" }
    if ($answer.busy.Count -gt 0) {
        $ports = ($answer.busy.Keys | Sort-Object | ForEach-Object { "$_ (pid $($answer.busy[$_] -join ','))" }) -join ', '
        Stop-Refused "services are running: listener on port $ports; stop them first (gepetto stop)"
    }
    if ($answer.lock -ne 'absent' -and -not $answer.stale_ok) {
        Stop-Refused "a lifecycle lock is held ($($answer.lock)): $($answer.lock_path)"
    }
    return $answer
}

function Assert-NotRehearsalOnDefault([bool]$IsRehearsal, [string]$ProdRootFull) {
    if ($IsRehearsal -and [string]::Equals($ProdRootFull.TrimEnd('\'), $DEFAULT_PROD_ROOT,
            [System.StringComparison]::OrdinalIgnoreCase)) {
        Stop-Refused "a rehearsal release is never materialized or activated on the default ProdRoot ($DEFAULT_PROD_ROOT)"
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

function Complete-Journal([string]$ProdRootFull, $Journal) {
    <# Drives the journal from its recorded step to done. Every decision comes
       from the journal; the junctions on disk are only ever overwritten. #>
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
    if ($Journal.step -ceq 'current_done') {
        $Journal.step = 'done'
        Write-Journal $ProdRootFull $Journal
    }
}

function Resume-Journal([string]$ProdRootFull) {
    <# Runs on every tool start: an interrupted cut-over is finished before
       anything else is decided. Returns the journal (or $null). #>
    $journal = Read-Journal $ProdRootFull
    if ($null -ne $journal -and $journal.step -cne 'done') {
        Write-Host "[resume] finishing the interrupted $($journal.op) -> $($journal.target) from step $($journal.step) ($(Get-JournalPath $ProdRootFull))"
        Complete-Journal $ProdRootFull $journal
        Write-Host "[resume] $($journal.op) -> $($journal.target) done"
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

function Assert-CutoverPreconditions([string]$ProdRootFull, [string]$Id) {
    <# Everything activate and switch-back require of their target, in order;
       each failure is a refusal. Returns the verified manifest. #>
    $releaseDir = Join-Path (Join-Path $ProdRootFull 'releases') $Id
    $attributes = Get-LinkAttributes $releaseDir
    if ($null -eq $attributes -or ($attributes -band [System.IO.FileAttributes]::Directory) -eq 0) {
        Stop-Refused "no release $Id at $releaseDir"
    }
    if (($attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) { Stop-Refused "$releaseDir is a reparse point, not a release" }
    $manifest = Read-ReleaseManifest $releaseDir
    Assert-NotRehearsalOnDefault ([bool]$manifest.rehearsal) $ProdRootFull
    try {
        $problem = Get-ReleaseIntegrityProblem $releaseDir $manifest.tree_digest $manifest.venv_digest $manifest.caddy.sha256
    } catch {
        $problem = $_.Exception.Message
    }
    if ($problem) { Stop-Refused "release $Id failed verification: $problem" }
    Write-Host "[verify] release $Id intact ($($manifest.tag) @ $($manifest.commit))"
    $instance = Join-Path $ProdRootFull 'instance'
    if (-not (Test-Path -LiteralPath (Join-Path $instance 'runtime.local.json') -PathType Leaf)) {
        Stop-Refused "no instance configuration: $(Join-Path $instance 'runtime.local.json')"
    }
    $services = Assert-ServicesStopped $instance
    Write-Host "[verify] services stopped (ports $($services.ports -join ', '); lock $($services.lock))"
    try {
        $base = Assert-ReleaseInterpreter $releaseDir $manifest.python
    } catch {
        Stop-Refused "release $Id interpreter check failed: $($_.Exception.Message)"
    }
    Write-Host "[verify] interpreter $base reports Python $($manifest.python)"
    return $manifest
}

function Write-StartHint([string]$ProdRootFull) {
    $forwarder = Join-Path $ProdRootFull 'gepetto.cmd'
    $entry = if (Test-Path -LiteralPath $forwarder -PathType Leaf) { $forwarder } else {
        Join-Path $ProdRootFull 'current\Gepetto\bin\gepetto.cmd'
    }
    Write-Host "next (services are NOT started by this tool): `"$entry`" start"
}
