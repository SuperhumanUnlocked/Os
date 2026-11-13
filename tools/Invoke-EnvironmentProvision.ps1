<#
.SYNOPSIS
    Provisions and verifies the locked Python worlds of one Gepetto lane root.

.DESCRIPTION
    A lane root carries three uv worlds, each with its own pyproject.toml,
    uv.lock, .python-version and .venv:

        Root        <RepoRoot>
        Device      <RepoRoot>\Gepetto\EC\device_agents
        Assessment  <RepoRoot>\Gepetto\E3\assessment

    The lane is named by -RepoRoot and never by this script's own location, so
    one checkout of the tool serves every lane. Every path it touches is
    canonicalized and must lie inside -RepoRoot, with no junction or symbolic
    link on the way to a world's .venv.

    Verify writes nothing into -RepoRoot. For each selected world it:
      * runs the world's own interpreter isolated (-I -B) and compares the
        executed version with .python-version, sys.prefix with the world's
        .venv, and any installed `Gepetto` package with -RepoRoot;
      * asks the Epoptis observer, run by the lane's Root interpreter, for the
        world's lock currency, installed population and interpreter
        conformity (UvWorldObserver.observe; see
        Gepetto/Epoptis/dependency_reporting/FACT_SHEET.md, "Used By"). uv runs
        there offline, frozen or locked, in a neutral temporary cwd and cache.

    Provision, per world: the process guard, then the world's sync
    (`uv sync --locked --managed-python` in the world directory) with
    VIRTUAL_ENV, UV_PROJECT_ENVIRONMENT, UV_PROJECT, PYTHONPATH and PYTHONHOME
    removed for the child and restored afterwards, also when uv fails, then
    Verify. A failed or interrupted sync is never a pass: the world then
    reports BLOCKED, and its next Verify judges whatever the sync left behind.
    There is no retry, no rollback, no process kill and no service start.

.PARAMETER RepoRoot
    Absolute path of the lane root to provision or verify. Required.

.PARAMETER Action
    Provision or Verify. Required.

.PARAMETER Worlds
    One or more of Root, Device, Assessment (default: all three), as an array
    or one comma-separated string. They run in that order; any other name is
    refused. Verify of Device and Assessment needs the Root world's
    interpreter, because the observer runs on it.

.PARAMETER SyncLog
    Optional absolute file path, Provision of exactly one world only. It
    receives the combined uv output of that world's sync, written whether uv
    passes or fails. It is not written when the sync never starts (a refusal
    before it). setup.ps1 passes its per-world uv_sync*.log here.

.NOTES
    Refusals (per world, each reported as BLOCKED with its reason):
      * -RepoRoot not absolute, absent, or without pyproject.toml;
      * a world path outside -RepoRoot, or reached through a reparse point;
      * a missing world directory or contract file (pyproject.toml, uv.lock,
        .python-version), or a missing world interpreter;
      * an executed interpreter version that differs from the pin;
      * a sys.prefix that is not the world's .venv;
      * a `Gepetto` package installed from outside -RepoRoot, or an observer
        that imported Epoptis from outside -RepoRoot;
      * an observer check (lock currency, environment, interpreter
        conformity) whose verdict is not `conforms`;
      * non-empty `projection_duplicates` evidence, even when the environment
        verdict is `conforms`;
      * Provision only: a running process whose ExecutablePath or CommandLine
        lies inside the world's .venv (own ancestry excluded); an unreadable
        process table; a process that may run from the world's .venv
        (python*.exe, or an image name found in .venv\Scripts) whose path or
        command line stays unreadable after three re-asks; a failed uv sync.

    Output: one line per world,
        WORLD=<world> RESULT=<PASS|BLOCKED> ROOT=<root> PYTHON=<interpreter>
        PIN=<pin> LOCK=sha256:<hex> INSTALLED=<verdict> REASON=<text>
    then RESULT=<PASS|BLOCKED> and EXIT_CODE=<n>.

    Exit codes: 0 when every selected world passes; 2 when any world is
    BLOCKED or the invocation is refused. PowerShell itself exits 1 when the
    parameters do not bind.
#>

#Requires -Version 7.4

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$RepoRoot,
    [Parameter(Mandatory = $true)][ValidateSet('Provision', 'Verify')][string]$Action,
    # Not a ValidateSet: `pwsh -File ... -Worlds Root,Device` binds one string,
    # so comma lists are split and checked by the script itself.
    [string[]]$Worlds = @('Root', 'Device', 'Assessment'),
    [string]$SyncLog = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'release\release-common.ps1')

$WORLD_ORDER = @('Root', 'Device', 'Assessment')
$WORLD_RELATIVE = @{
    Root       = ''
    Device     = 'Gepetto\EC\device_agents'
    Assessment = 'Gepetto\E3\assessment'
}
$CONTRACT_FILES = @('pyproject.toml', 'uv.lock', '.python-version')
# The variables that can redirect a uv sync away from the world it is run in,
# or put foreign code on the interpreter's path. Exactly materialize.ps1's set.
$SCRUBBED_VARIABLES = @('VIRTUAL_ENV', 'UV_PROJECT_ENVIRONMENT', 'UV_PROJECT', 'PYTHONPATH', 'PYTHONHOME')
$PYTHON_IMAGE = '^python\w*\.exe$'
$REASK_ROUNDS = 3

# The world's own interpreter describes itself. Isolated: no PYTHON* variable,
# no cwd and no user site on sys.path, so a `Gepetto` it finds is installed.
$INTERPRETER_PY = @'
import importlib.util, json, sys
spec = importlib.util.find_spec('Gepetto')
found = []
if spec is not None:
    found = [str(p) for p in (spec.submodule_search_locations or [])]
    if spec.origin and spec.origin not in ('namespace', 'built-in'):
        found.append(str(spec.origin))
print(json.dumps({'version': '{}.{}.{}'.format(*sys.version_info[:3]), 'prefix': sys.prefix, 'gepetto': found}))
'@

# >>> OBSERVER (Gepetto/Epoptis/dependency_reporting/tests/test_environment_provision_coupling.py executes this block)
$OBSERVER_PY = @'
import json
import sys
from pathlib import Path


def observe_world(repo_root, world_id, world_root, cache_dir):
    """One UvWorldObserver.observe call, reduced to what the provisioner judges."""
    from Gepetto.Epoptis.dependency_reporting import probes, worlds

    root = Path(repo_root).resolve()
    source = Path(worlds.__file__).resolve()
    if not source.is_relative_to(root):
        return {'installed': None, 'refusal': f'observer imported Epoptis from {source}, outside {root}'}
    with probes.child_envelope(Path(cache_dir)):
        state = worlds.UvWorldObserver(origin_root=root).observe(world_id, Path(world_root))
    refusal = None
    for check in state.checks:
        if check.verdict != worlds.CONFORMS:
            refusal = f'{check.check} {check.verdict}: {check.detail}'
            break
    duplicates = list(state.environment.evidence.get('projection_duplicates') or [])
    if refusal is None and duplicates:
        refusal = 'projection_duplicates: ' + '; '.join(duplicates)
    return {'installed': state.environment.verdict, 'groups': state.projection_groups, 'refusal': refusal}


if __name__ == '__main__':
    sys.path.insert(0, sys.argv[1])
    print(json.dumps(observe_world(*sys.argv[1:5])))
'@
# <<< OBSERVER

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #

function Get-CanonicalPath([string]$Path) {
    $text = $Path
    if ($text.StartsWith('\\?\')) { $text = $text.Substring(4) }
    return [System.IO.Path]::GetFullPath($text).TrimEnd('\')
}

function Test-PathInside([string]$Path, [string]$Directory) {
    <# Directory boundary, case-insensitive: D:\a\.venv2 is not inside D:\a\.venv. #>
    if ([string]::IsNullOrWhiteSpace($Path)) { return $false }
    $full = try { Get-CanonicalPath $Path } catch { return $false }
    return $full.Equals($Directory, [System.StringComparison]::OrdinalIgnoreCase) -or
        $full.StartsWith("$Directory\", [System.StringComparison]::OrdinalIgnoreCase)
}

function Assert-NoReparseBelow([string]$Root, [string]$Path) {
    <# Every existing directory from below -RepoRoot down to $Path is a real
       directory: a junction would place the world, or its .venv, elsewhere. #>
    if (-not (Test-PathInside $Path $Root)) { Stop-Refused "$Path lies outside $Root" }
    $current = $Path
    while ($current.Length -gt $Root.Length) {
        if (Test-Path -LiteralPath $current) {
            $item = Get-Item -LiteralPath $current -Force
            if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
                Stop-Refused "$current is a reparse point; the world must lie physically inside $Root"
            }
        }
        $current = Split-Path -Path $current -Parent
    }
}

function Get-WorldLayout([string]$Root, [string]$World) {
    $relative = $WORLD_RELATIVE[$World]
    $dir = if ($relative) { Get-CanonicalPath (Join-Path $Root $relative) } else { $Root }
    $venv = Join-Path $dir '.venv'
    return [pscustomobject]@{
        World  = $World
        Dir    = $dir
        Venv   = $venv
        Python = Join-Path $venv 'Scripts\python.exe'
    }
}

# --------------------------------------------------------------------------- #
# Children
# --------------------------------------------------------------------------- #

function Invoke-JsonPython([string]$What, [string]$Python, [string]$Snippet, [string[]]$Arguments, [string]$Cwd) {
    $out = Invoke-Native $What $Python (@('-I', '-B', '-c', $Snippet) + $Arguments) $Cwd
    $line = $out | Where-Object { "$_".Trim() } | Select-Object -Last 1
    try {
        return "$line" | ConvertFrom-Json -AsHashtable
    } catch {
        Stop-Refused "$What returned no JSON: $line"
    }
}

function New-NeutralDirectory([string]$Root) {
    $dir = Join-Path ([System.IO.Path]::GetTempPath()) ('gepetto-provision-' + [guid]::NewGuid().ToString('N'))
    if (Test-PathInside $dir $Root) { Stop-Refused "the temporary directory $dir lies inside $Root" }
    New-Item -ItemType Directory -Path $dir | Out-Null
    return $dir
}

# --------------------------------------------------------------------------- #
# Process guard
# --------------------------------------------------------------------------- #

function Test-CommandLineNamesDirectory([string]$CommandLine, [string]$Directory) {
    $text = $CommandLine.Replace('/', '\')
    $start = 0
    while ($true) {
        $at = $text.IndexOf($Directory, $start, [System.StringComparison]::OrdinalIgnoreCase)
        if ($at -lt 0) { return $false }
        $before = if ($at -eq 0) { ' ' } else { $text[$at - 1] }
        $end = $at + $Directory.Length
        $after = if ($end -ge $text.Length) { ' ' } else { $text[$end] }
        if (-not [char]::IsLetterOrDigit($before) -and $after -in @('\', '"', "'", ' ', "`t")) { return $true }
        $start = $at + 1
    }
}

function Get-VenvProcessVerdict($Process, [string]$Venv, [System.Collections.Generic.HashSet[string]]$Images) {
    <# 'inside', 'unknown' (may run from the venv and cannot be read), or $null. #>
    $exe = [string]$Process.ExecutablePath
    $line = [string]$Process.CommandLine
    if ($exe -and (Test-PathInside $exe $Venv)) { return 'inside' }
    if ($line -and (Test-CommandLineNamesDirectory $line $Venv)) { return 'inside' }
    $name = [string]$Process.Name
    $possible = $name -match $PYTHON_IMAGE -or $Images.Contains($name)
    if ($possible -and ([string]::IsNullOrWhiteSpace($exe) -or [string]::IsNullOrWhiteSpace($line))) { return 'unknown' }
    return $null
}

function Get-VenvProcesses([string]$Venv) {
    <# Every process inside the venv, or not assignable, outside this
       process's own ancestry. An unreadable process table is a refusal. #>
    try {
        $table = @(Get-CimInstance Win32_Process -ErrorAction Stop)
    } catch {
        Stop-Refused "the process table cannot be read ($($_.Exception.Message))"
    }
    if ($table.Count -eq 0) { Stop-Refused 'the process table came back empty' }
    $byId = @{}
    foreach ($process in $table) { $byId[[uint32]$process.ProcessId] = $process }
    $own = [System.Collections.Generic.HashSet[uint32]]::new()
    $id = [uint32]$PID
    while ($byId.ContainsKey($id) -and $own.Add($id)) { $id = [uint32]$byId[$id].ParentProcessId }
    $images = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::OrdinalIgnoreCase)
    $scripts = Join-Path $Venv 'Scripts'
    if (Test-Path -LiteralPath $scripts -PathType Container) {
        foreach ($file in @(Get-ChildItem -LiteralPath $scripts -Filter '*.exe' -File)) { [void]$images.Add($file.Name) }
    }
    $found = @(foreach ($process in $table) {
        if ($own.Contains([uint32]$process.ProcessId)) { continue }
        $kind = Get-VenvProcessVerdict $process $Venv $images
        if ($kind) { [pscustomobject]@{ Kind = $kind; Pid = $process.ProcessId; Name = $process.Name } }
    })
    # A process shows no path while it is created or exits: re-ask. One that
    # has exited is dropped, one now readable is judged on it, any other stays.
    for ($round = 0; $round -lt $REASK_ROUNDS -and @($found | Where-Object Kind -eq 'unknown').Count -gt 0; $round++) {
        Start-Sleep -Milliseconds 300
        $found = @(foreach ($item in $found) {
            if ($item.Kind -ne 'unknown') { $item; continue }
            if (Test-ProcessGone $item.Pid) { continue }
            $now = @(Get-CimInstance Win32_Process -Filter "ProcessId=$($item.Pid)" -ErrorAction SilentlyContinue) |
                Select-Object -First 1
            if ($null -eq $now) { $item; continue }
            $kind = Get-VenvProcessVerdict $now $Venv $images
            if ($kind) { [pscustomobject]@{ Kind = $kind; Pid = $now.ProcessId; Name = $now.Name } }
        })
    }
    return , $found
}

# --------------------------------------------------------------------------- #
# Verify and Provision of one world
# --------------------------------------------------------------------------- #

function Assert-WorldFiles($Layout, [string]$Root) {
    Assert-NoReparseBelow $Root $Layout.Venv
    if (-not (Test-Path -LiteralPath $Layout.Dir -PathType Container)) { Stop-Refused "world directory missing: $($Layout.Dir)" }
    foreach ($name in $CONTRACT_FILES) {
        $file = Join-Path $Layout.Dir $name
        if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { Stop-Refused "world contract file missing: $file" }
    }
}

function Invoke-WorldVerify($Layout, [string]$Root, $Row) {
    Assert-WorldFiles $Layout $Root
    if (-not (Test-Path -LiteralPath $Layout.Python -PathType Leaf)) { Stop-Refused "world interpreter missing: $($Layout.Python)" }
    $neutral = New-NeutralDirectory $Root
    try {
        $facts = Invoke-JsonPython "$($Layout.World) interpreter" $Layout.Python $INTERPRETER_PY @() $neutral
        if ("$($facts.version)" -ne $Row.Pin) {
            Stop-Refused "executed Python $($facts.version) does not match .python-version $($Row.Pin)"
        }
        if (-not (Get-CanonicalPath "$($facts.prefix)").Equals($Layout.Venv, [System.StringComparison]::OrdinalIgnoreCase)) {
            Stop-Refused "sys.prefix $($facts.prefix) is not the world's .venv $($Layout.Venv)"
        }
        foreach ($location in @($facts.gepetto)) {
            if (-not (Test-PathInside "$location" $Root)) { Stop-Refused "an installed Gepetto package resolves outside ${Root}: $location" }
        }

        $observerPython = Join-Path $Root '.venv\Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $observerPython -PathType Leaf)) {
            Stop-Refused "the observer needs the Root world's interpreter: $observerPython is missing"
        }
        $cache = Join-Path $neutral 'observer'
        $answer = Invoke-JsonPython "$($Layout.World) observer" $observerPython $OBSERVER_PY @($Root, $Layout.World, $Layout.Dir, $cache) $neutral
        $Row.Installed = if ($answer.installed) { "$($answer.installed)" } else { '-' }
        if ($answer.refusal) { Stop-Refused "observer: $($answer.refusal)" }
    } finally {
        Remove-Item -LiteralPath $neutral -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Invoke-WorldSync($Layout) {
    <# The world's sync, with nothing inherited that could redirect it. #>
    $scrub = @{}
    foreach ($name in $SCRUBBED_VARIABLES) { $scrub[$name] = $null }
    $output = @()
    $code = $null
    $saved = Set-ProcessEnvironment $scrub
    try {
        Push-Location -LiteralPath $Layout.Dir
        try {
            $output = @(& $script:Uv sync --locked --managed-python 2>&1 | ForEach-Object { "$_" })
            $code = $LASTEXITCODE
        } finally {
            Pop-Location
        }
    } finally {
        [void](Set-ProcessEnvironment $saved)
        if ($SyncLog) { Set-Content -LiteralPath $SyncLog -Value $output -Encoding utf8 }
    }
    if ($code -ne 0) {
        Stop-Refused "$($Layout.World) uv sync failed (exit $code): $(($output -join ' ').Trim())"
    }
}

function Invoke-WorldProvision($Layout, [string]$Root, $Row) {
    Assert-WorldFiles $Layout $Root
    $holders = Get-VenvProcesses $Layout.Venv
    if ($holders.Count -gt 0) {
        $named = ($holders | ForEach-Object { "$($_.Kind) $($_.Name) pid $($_.Pid)" }) -join ', '
        Stop-Refused "processes in or possibly in $($Layout.Venv): $named"
    }
    Invoke-WorldSync $Layout
    Invoke-WorldVerify $Layout $Root $Row
}

# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

function Format-Field([string]$Value) {
    if ([string]::IsNullOrEmpty($Value)) { return '-' }
    return ($Value -replace '[\r\n]+', ' ').Trim()
}

$rows = [System.Collections.Generic.List[object]]::new()
$exitCode = $EXIT_OK
try {
    if (-not [System.IO.Path]::IsPathRooted($RepoRoot)) { Stop-Refused "-RepoRoot must be absolute: $RepoRoot" }
    $root = Get-CanonicalPath $RepoRoot
    if (-not (Test-Path -LiteralPath (Join-Path $root 'pyproject.toml') -PathType Leaf)) {
        Stop-Refused "-RepoRoot is not a lane root (no pyproject.toml): $root"
    }
    if ($Action -eq 'Provision') { $script:Uv = Resolve-Tool 'uv' }
    $named = @($Worlds | ForEach-Object { "$_" -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    $unknown = @($named | Where-Object { $_ -notin $WORLD_ORDER })
    if ($unknown.Count -gt 0 -or $named.Count -eq 0) {
        Stop-Refused "-Worlds takes Root, Device, Assessment; got: $($Worlds -join ',')"
    }
    $selected = @($WORLD_ORDER | Where-Object { $_ -in $named })
    if ($SyncLog) {
        if ($Action -ne 'Provision' -or $selected.Count -ne 1) { Stop-Refused '-SyncLog needs -Action Provision and exactly one world' }
        if (-not [System.IO.Path]::IsPathRooted($SyncLog)) { Stop-Refused "-SyncLog must be absolute: $SyncLog" }
        $SyncLog = [System.IO.Path]::GetFullPath($SyncLog)
        if (-not (Test-Path -LiteralPath (Split-Path -Path $SyncLog -Parent) -PathType Container)) {
            Stop-Refused "-SyncLog directory does not exist: $SyncLog"
        }
    }

    foreach ($world in $selected) {
        $layout = Get-WorldLayout $root $world
        $row = [pscustomobject]@{
            World = $world; Result = 'BLOCKED'; Root = $root; Python = $layout.Python
            Pin = '-'; Lock = '-'; Installed = '-'; Reason = ''
        }
        try {
            $pinFile = Join-Path $layout.Dir '.python-version'
            if (Test-Path -LiteralPath $pinFile -PathType Leaf) {
                $row.Pin = "$(Get-Content -LiteralPath $pinFile -TotalCount 1)".Trim()
            }
            if ($Action -eq 'Provision') {
                Invoke-WorldProvision $layout $root $row
            } else {
                Invoke-WorldVerify $layout $root $row
            }
            $row.Result = 'PASS'
            $row.Reason = "$Action passed"
        } catch {
            $row.Reason = $_.Exception.Message
        } finally {
            $lock = Join-Path $layout.Dir 'uv.lock'
            if (Test-Path -LiteralPath $lock -PathType Leaf) { $row.Lock = 'sha256:' + (Get-Sha256Hex $lock) }
        }
        if ($row.Result -ne 'PASS') { $exitCode = $EXIT_REFUSED }
        $rows.Add($row)
        Write-Output ('WORLD={0} RESULT={1} ROOT={2} PYTHON={3} PIN={4} LOCK={5} INSTALLED={6} REASON={7}' -f
            $row.World, $row.Result, $row.Root, $row.Python, $row.Pin, $row.Lock, (Format-Field $row.Installed), (Format-Field $row.Reason))
    }
} catch {
    $exitCode = $EXIT_REFUSED
    Write-Output "REFUSED: $(Format-Field $_.Exception.Message)"
}

Write-Output ('RESULT={0}' -f $(if ($exitCode -eq $EXIT_OK) { 'PASS' } else { 'BLOCKED' }))
Write-Output "EXIT_CODE=$exitCode"
exit $exitCode
