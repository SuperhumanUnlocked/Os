<#
.SYNOPSIS
    Canonical launcher for the BL-121 dependency reporter. No uv in the startup path.

.DESCRIPTION
    Resolves the repository root from this script's own location, resolves that
    root's canonical interpreter at <repo-root>\.venv\Scripts\python.exe, and
    executes `-m Gepetto.Epoptis.dependency_reporting.report` with every argument
    passed straight through.

    WHY THIS FILE EXISTS
    On 2026-08-16 the reporter was started with a bare `uv run`. uv reconciled the
    project environment against a drifted pin before Python started and deleted
    roughly 34 of 113 packages from the canonical .venv. uv reconciles BEFORE the
    interpreter exists, so no in-process guard can prevent that; the only place the
    line can be held is the startup path itself. This launcher therefore never
    invokes uv. It resolves the interpreter directly and runs it.

    THIS IS NOT A GUARD, AND MUST NOT BECOME ONE.
    It fails closed on exactly one thing: whether the reporter can be executed at
    all. It does NOT compare .python-version against the interpreter, does not look
    at uv.lock, and does not inspect installed packages. All of that is the
    reporter's observation target — a launcher that refused to start on drift would
    make the one condition worth reporting the one condition that cannot be
    reported. Executability is a precondition; drift is the subject.

.PARAMETER (none)
    Every argument is forwarded verbatim to the reporter module. Run with --help to
    see the reporter's own parameter surface (--manifest, --repo-root,
    --tools-root, --instance-root, --reports-dir, --cache-dir, --print-md).
    -ReportsDir, -CacheDir, -ToolsRoot and -InstanceRoot <dir> are accepted as
    PowerShell-style spellings of --reports-dir / --cache-dir / --tools-root /
    --instance-root.

    --repo-root retargets WHAT IS OBSERVED. It never retargets which interpreter
    runs: the interpreter is always this worktree's canonical .venv. That split is
    what lets a drift fixture in a throwaway directory be observed without the
    canonical environment being touched to create the condition. The observed
    root's release.json or .git selects each world's expected projection.

    Production form (BL-168 AP-3): observe the release, the machine-local tools
    and the instance explicitly, and write outside the release. The reporter
    refuses (exit 4) any reports or cache directory inside a release root,
    defaulted or given.

.EXAMPLE
    .\Invoke-DependencyReport.ps1

.EXAMPLE
    .\Invoke-DependencyReport.ps1 --print-md

.EXAMPLE
    .\Invoke-DependencyReport.ps1 --repo-root D:\Temp\bl121-fixture --reports-dir D:\Temp\bl121-out

.EXAMPLE
    .\Invoke-DependencyReport.ps1 --repo-root D:\Gepetto_Prod\current -ToolsRoot D:\Gepetto_Prod\tools -InstanceRoot D:\Gepetto_Prod\instance -ReportsDir D:\Gepetto_State\epoptis\reports -CacheDir D:\Gepetto_State\epoptis\cache

.NOTES
    Exit codes
      0        the reporter ran and succeeded
      2, 3     the reporter's own failures (manifest rejected / invariant broken)
      4        a reports or cache directory lies inside a release root; nothing written
      64       <repo-root>\.venv is absent
      65       the canonical interpreter is absent
      66       the interpreter cannot run the reporter module
    64-66 are the fail-closed set and are raised BEFORE anything is written.
#>

#Requires -Version 7

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

# No param() block on purpose. An advanced-function parameter block makes
# PowerShell try to bind `--repo-root` as a parameter name and fail; with no
# param() every token lands in $args verbatim, which is exactly the pass-through
# this launcher promises.
$reportArgs = @($args)

# -CacheDir / -ReportsDir (BL-162), -ToolsRoot / -InstanceRoot (BL-168): the
# productive invocation passes the output dirs and the machine-local roots
# explicitly. Rewritten to the reporter's flags here, token by token, so the
# verbatim pass-through above stays intact; without them nothing changes and the
# reporter keeps its module-local output defaults and leaves both roots unset.
$flagAliases = @{
    '-CacheDir' = '--cache-dir'; '-ReportsDir' = '--reports-dir'
    '-ToolsRoot' = '--tools-root'; '-InstanceRoot' = '--instance-root'
}
$reportArgs = @(foreach ($token in $reportArgs) {
    if ($token -is [string] -and $flagAliases.ContainsKey($token)) { $flagAliases[$token] } else { $token }
})

# Gepetto\Epoptis\dependency_reporting -> Gepetto\Epoptis -> Gepetto -> repo root
$repoRoot = (Get-Item $PSScriptRoot).Parent.Parent.Parent.FullName
$venvDir = Join-Path $repoRoot '.venv'
$python = Join-Path $venvDir 'Scripts\python.exe'
$module = 'Gepetto.Epoptis.dependency_reporting.report'

if (-not (Test-Path -LiteralPath $venvDir -PathType Container)) {
    Write-Error -Message "FAIL-CLOSED (64): no environment at $venvDir. The reporter has no interpreter to run in. Create the canonical environment in the primary worktree; this launcher will not create, sync or repair one." -ErrorAction Continue
    exit 64
}

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    Write-Error -Message "FAIL-CLOSED (65): $venvDir exists but the interpreter $python does not. This is an incomplete environment, not dependency drift." -ErrorAction Continue
    exit 65
}

# The child envelope (BL-168 WO-3-C). The reporter itself runs every child it
# starts against an observed environment in an empty cwd under --cache-dir, with
# PYTHONDONTWRITEBYTECODE=1, its own uv cache and the variables below removed —
# from any entry point, this one included. The launcher applies the same
# variable rule to the reporter process: REMOVED, never set to $null, because
# pwsh leaves an EMPTY variable behind and uv reads an empty UV_PROJECT as
# `--project` without a value. The Push-Location below only lets `-m` import
# this checkout's reporter; no observed-environment child inherits that cwd.
# A script runs inside the caller's session, so every change is restored in
# `finally`: the operator's shell leaves this launcher as it entered it.
$savedEnv = @{}
foreach ($name in 'PYTHONPATH', 'PYTHONHOME', 'PYTHONSTARTUP', 'VIRTUAL_ENV', 'UV_PROJECT', 'UV_PROJECT_ENVIRONMENT', 'PYTHONDONTWRITEBYTECODE') {
    $savedEnv[$name] = [Environment]::GetEnvironmentVariable($name)
    Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
}
$env:PYTHONDONTWRITEBYTECODE = '1'

Push-Location -LiteralPath $repoRoot
try {
    # Executability preflight, and nothing else. An import failure here means the
    # reporter cannot run at all — a missing yaml, a broken interpreter — which is
    # a precondition failure, not an observation. It is taken BEFORE the run so the
    # failure cannot arrive half-way through writing a report.
    $preflight = & $python -c "import $module" 2>&1
    if ($LASTEXITCODE -ne 0) {
        Write-Error -Message "FAIL-CLOSED (66): $python cannot run $module.`n$($preflight -join [Environment]::NewLine)" -ErrorAction Continue
        exit 66
    }

    & $python -m $module @reportArgs
    exit $LASTEXITCODE
}
finally {
    Pop-Location
    foreach ($name in $savedEnv.Keys) {
        Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
        if ($null -ne $savedEnv[$name]) { Set-Item -LiteralPath "Env:$name" -Value $savedEnv[$name] }
    }
}
