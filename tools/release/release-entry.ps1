<#
.SYNOPSIS
    Host entry of `<ProdRoot>\gepetto.cmd release <tag> --source <worktree>`
    (BL-170 AP-1): binds the release operation to an explicit ProdRoot and an
    explicit source worktree, then hands both to the next stage.

.DESCRIPTION
    The forwarder runs THIS file from the active release
    (`<ProdRoot>\current\tools\release\`) and passes its own location as the
    first two arguments: `-ProdRoot <ProdRoot>`. Everything after them is the
    operator's line as typed. The pair is checked for its shape only: it is
    how the ProdRoot is bound, not proof of who called. Authority is the PL
    at the console and, before any change, the forwarder pin the candidate
    checks (release-flow.ps1).

    Deliberately no param block: PowerShell would bind `-ProdRoot`, `-Tag` or
    `-Source` from anywhere on the operator's line, so a typed argument could
    re-point the ProdRoot. `$args` arrives exactly as the forwarder passed it
    (empty and quoted arguments included; only PowerShell's own `--%` token is
    swallowed by pwsh before any script runs), and this file reads it alone.

    Accepted line, in any order after the forwarder's pair:
        <tag> --source <absolute path of the source worktree>
    Nothing is taken from the current directory or the environment. The source
    is a git worktree root carrying tools\release\materialize.ps1, and never
    lies inside the ProdRoot (a release root is no source).

    Every refusal comes before any further action (exit 2). The only action
    after the checks is the hand-off to the next stage, `release-prepare.ps1`
    beside this file, called in-process as
        & release-prepare.ps1 -Tag <tag> -Source <worktree> -ProdRoot <ProdRoot>
    whose `exit` code becomes this tool's. A release that carries no such
    stage refuses: the entry itself never materializes, stops a service or
    moves a junction.

    Exit codes: 0 done (the stage's) · 1 failed · 2 refused.
#>

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'release-common.ps1')

$USAGE = 'usage: <ProdRoot>\gepetto.cmd release <tag> --source <source worktree>'
$NEXT_STAGE = 'release-prepare.ps1'

function Read-EntryLine([object[]]$Arguments) {
    <# The forwarder's pair (shape only), then the operator's tag and --source,
       each once. #>
    $line = @($Arguments | ForEach-Object { [string]$_ })
    if ($line.Count -lt 2 -or $line[0] -cne '-ProdRoot' -or -not $line[1]) {
        Stop-Refused "the release entry expects '-ProdRoot <ProdRoot>' first, as <ProdRoot>\gepetto.cmd passes it; $USAGE"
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
