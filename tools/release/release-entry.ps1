<#
.SYNOPSIS
    Host entry of `<ProdRoot>\<forwarder> release <tag> --source <worktree>`:
    binds the operation to an explicit ProdRoot and source worktree, then
    hands both, in-process, to `release-prepare.ps1` beside it (its exit code
    is this tool's; a release without it refuses).

.DESCRIPTION
    The forwarder valid for this release -- os.cmd when it carries the
    release-level entry bin\os.cmd (BL-205), else gepetto.cmd -- passes
    `-ProdRoot <its own directory>` first; the rest is the
    operator's line: `<tag> --source <absolute worktree>`, any order. The pair
    is checked for its shape only -- it binds the ProdRoot, it does not prove
    the caller; authority is the PL at the console and the forwarder pin the
    candidate checks before any change.

    No param block on purpose: PowerShell would bind `-ProdRoot` / `-Tag` /
    `-Source` from anywhere on the typed line and so let it re-point the
    ProdRoot. `$args` arrives as the forwarder passed it (pwsh swallows only
    its own `--%`). Nothing is read from the cwd or the environment.

    Every refusal (exit 2) comes before any action; this file never
    materializes, stops a service or moves a junction. Exit 1 = failed.
#>

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'release-common.ps1')

# The forwarder this release is reached through: its tree is sealed and was
# verified at activation, so the file on disk is its listing's answer.
$FORWARDER = if (Test-Path -LiteralPath (Join-Path (Get-ToolRoot) 'bin\os.cmd') -PathType Leaf) { 'os.cmd' } else { 'gepetto.cmd' }
$USAGE = "usage: <ProdRoot>\$FORWARDER release <tag> --source <source worktree>"
$NEXT_STAGE = 'release-prepare.ps1'

function Read-EntryLine([object[]]$Arguments) {
    <# The forwarder's pair (shape only), then the operator's tag and --source,
       each once. #>
    $line = @($Arguments | ForEach-Object { [string]$_ })
    if ($line.Count -lt 2 -or $line[0] -cne '-ProdRoot' -or -not $line[1]) {
        Stop-Refused "the release entry expects '-ProdRoot <ProdRoot>' first, as <ProdRoot>\$FORWARDER passes it; $USAGE"
    }
    $parsed = @{ ProdRoot = $line[1]; Tag = $null; Source = $null }
    for ($i = 2; $i -lt $line.Count; $i++) {
        $item = $line[$i]
        if ($item -ceq '--source') {
            if ($null -ne $parsed.Source) { Stop-Refused "--source is given more than once; $USAGE" }
            if ($i + 1 -ge $line.Count -or -not $line[$i + 1]) { Stop-Refused "--source needs a path; $USAGE" }
            $i++
            $parsed.Source = $line[$i]
        } elseif ($item.StartsWith('-') -or -not $item) {
            Stop-Refused "unknown argument '$item'; $USAGE"
        } elseif ($null -ne $parsed.Tag) {
            Stop-Refused "more than one tag given ('$($parsed.Tag)', '$item'); $USAGE"
        } else {
            $parsed.Tag = $item
        }
    }
    if ($null -eq $parsed.Tag) { Stop-Refused "no release tag given; $USAGE" }
    if ($parsed.Tag -notmatch $SAFE_NAME) { Stop-Refused "release tag '$($parsed.Tag)' is not a safe release name ($SAFE_NAME)" }
    if ($null -eq $parsed.Source) { Stop-Refused "no source worktree given (--source); $USAGE" }
    return $parsed
}

function Resolve-BoundDirectory([string]$What, [string]$Path) {
    <# An absolute, existing directory, normalised; never resolved against the
       current directory. #>
    if (-not [System.IO.Path]::IsPathFullyQualified($Path)) {
        Stop-Refused "$What '$Path' is not an absolute path"
    }
    $full = [System.IO.Path]::GetFullPath($Path).TrimEnd('\')
    if (-not (Test-Path -LiteralPath $full -PathType Container)) { Stop-Refused "no $What at $full" }
    return $full
}

function Assert-SourceWorktree([string]$Source, [string]$ProdRootFull) {
    if (-not (Test-Path -LiteralPath (Join-Path $Source '.git'))) {
        Stop-Refused "source $Source is not a git worktree root (no .git)"
    }
    if (-not (Test-Path -LiteralPath (Join-Path $Source 'tools\release\materialize.ps1') -PathType Leaf)) {
        Stop-Refused "source $Source carries no tools\release\materialize.ps1"
    }
    $prefix = $ProdRootFull + '\'
    if ($Source -ieq $ProdRootFull -or $Source.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        Stop-Refused "source $Source lies inside the ProdRoot $ProdRootFull; a release root is no source"
    }
}

try {
    $entry = Read-EntryLine $args
    $prodFull = Resolve-BoundDirectory 'ProdRoot' $entry.ProdRoot
    $source = Resolve-BoundDirectory 'source worktree' $entry.Source
    Assert-SourceWorktree $source $prodFull

    $stage = Join-Path $PSScriptRoot $NEXT_STAGE
    if (-not (Test-Path -LiteralPath $stage -PathType Leaf)) {
        Stop-Refused "this release carries no release flow yet ($stage); nothing was done"
    }
    $global:LASTEXITCODE = 0
    & $stage -Tag $entry.Tag -Source $source -ProdRoot $prodFull
    exit $LASTEXITCODE
} catch {
    if (Test-Refused $_) {
        [Console]::Error.WriteLine("release: refused: $($_.Exception.Message)")
        exit $EXIT_REFUSED
    }
    [Console]::Error.WriteLine("release: FAILED: $($_.Exception.Message)")
    exit $EXIT_FAILED
}
