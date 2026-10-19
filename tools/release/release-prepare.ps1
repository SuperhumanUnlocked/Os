<#
.SYNOPSIS
    Prepare stage of `<ProdRoot>\gepetto.cmd release <tag> --source <worktree>`,
    run in-process by release-entry.ps1: the approved tag, materialized by the
    tag's own materializer from a clone, then the candidate's sealed
    release-flow.ps1 by absolute path.

.DESCRIPTION
    The outgoing release is resolved here, once, to its absolute
    releases\<id> path: after the cut-over `current` names the candidate,
    so nothing downstream may derive a path from it. Approval is the tag's
    commit inside the LOCAL origin/master (never fetched; its age is
    printed). The clone lives under %TEMP%, so a dirty source never reaches
    a release, and is removed on every path. This stage never deletes a
    release: a failed materialization cleans up after itself, a refused
    candidate stays inactive (an existing inactive one is named with its
    unseal + delete line).

    Exit 2 refused (nothing built) · 1 failed · after the hand-over, the flow's.
#>

param(
    [Parameter(Mandatory = $true)][string]$Tag,
    [Parameter(Mandatory = $true)][string]$Source,
    [Parameter(Mandatory = $true)][string]$ProdRoot
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'release-common.ps1')

$ORIGIN_MASTER = 'refs/remotes/origin/master'
$WORK_PREFIX = 'gepetto-release-prepare-'

function Invoke-SourceGit([string]$Repo, [string[]]$Arguments) {
    return Invoke-Native "git $($Arguments[0])" $script:Git (@('-C', $Repo) + $Arguments)
}

function Test-GitAncestor([string]$Repo, [string]$Ancestor, [string]$Descendant) {
    <# merge-base --is-ancestor: 0 yes, 1 no, anything else is a failure. #>
    & $script:Git -C $Repo merge-base --is-ancestor $Ancestor $Descendant 2>$null
    $code = $LASTEXITCODE
    if ($code -eq 0) { return $true }
    if ($code -eq 1) { return $false }
    throw "git merge-base --is-ancestor $Ancestor $Descendant failed (exit $code)"
}

function Get-OriginMasterAge([string]$Repo) {
    <# When the local origin/master was last updated, from its reflog; the
       tip's commit date when there is no reflog. #>
    $line = "$(& $script:Git -C $Repo log -g -1 --date=iso-strict --format=%gd $ORIGIN_MASTER 2>$null | Select-Object -First 1)"
    if ($LASTEXITCODE -eq 0 -and $line -match '@\{(.+)\}$') {
        return @{ At = [DateTimeOffset]::Parse($Matches[1]); Basis = 'ref updated' }
    }
    $date = "$(Invoke-SourceGit $Repo @('log', '-1', '--format=%cI', $ORIGIN_MASTER) | Select-Object -First 1)"
    return @{ At = [DateTimeOffset]::Parse($date); Basis = 'tip committed (no reflog)' }
}

function Format-Age([DateTimeOffset]$At) {
    $span = [DateTimeOffset]::UtcNow - $At
    if ($span.TotalDays -ge 1) { return '{0:N1} d' -f $span.TotalDays }
    if ($span.TotalHours -ge 1) { return '{0:N1} h' -f $span.TotalHours }
    return '{0:N0} min' -f [Math]::Max(0, $span.TotalMinutes)
}

function Test-Within([string]$Path, [string]$Root) {
    $full = [System.IO.Path]::GetFullPath($Path).TrimEnd('\')
    $base = [System.IO.Path]::GetFullPath($Root).TrimEnd('\')
    return $full -ieq $base -or $full.StartsWith($base + '\', [System.StringComparison]::OrdinalIgnoreCase)
}

function Get-RemoveCommand([string]$Release) {
    <# Unseal (the seal's explicit Deny ACEs, by the SIDs actually on the
       root; the current account when they cannot be read), then delete. #>
    $sids = try {
        $acl = [System.IO.FileSystemAclExtensions]::GetAccessControl([System.IO.DirectoryInfo]::new($Release))
        @($acl.GetAccessRules($true, $false, [System.Security.Principal.SecurityIdentifier]) |
            Where-Object { $_.AccessControlType -eq 'Deny' } | ForEach-Object { $_.IdentityReference.Value } |
            Select-Object -Unique)
    } catch {
        @([System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value)
    }
    $unseal = @($sids | ForEach-Object { "icacls `"$Release`" /remove:d *$_ /t" })
    return (@($unseal) + "Remove-Item -LiteralPath `"$Release`" -Recurse -Force") -join '; '
}

function Remove-WorkDir([string]$Path) {
    <# Never fatal: the work dir holds a disposable clone. A failure is named. #>
    if (-not $Path -or -not (Test-Path -LiteralPath $Path)) { return }
    try {
        Remove-Item -LiteralPath $Path -Recurse -Force
    } catch {
        [Console]::Error.WriteLine("release: WARNING: the work dir could not be removed: $Path ($($_.Exception.Message))")
        return
    }
    if (Test-Path -LiteralPath $Path) {
        [Console]::Error.WriteLine("release: WARNING: the work dir is still present after removal: $Path")
    } else {
        Write-Host "[prepare] work dir removed: $Path"
    }
}

$work = $null
try {
    if ($Tag -notmatch $SAFE_NAME) { Stop-Refused "release tag '$Tag' is not a safe release name ($SAFE_NAME)" }
    $prodFull = [System.IO.Path]::GetFullPath($ProdRoot).TrimEnd('\')
    $sourceFull = [System.IO.Path]::GetFullPath($Source).TrimEnd('\')
    $script:Git = Resolve-Tool 'git'

    # -- 1: target and outgoing release ----------------------------------------
    $releases = Join-Path $prodFull 'releases'
    $current = Get-ReleaseJunction $prodFull 'current'
    if (-not $current) { Stop-Refused "no current release at $(Join-Path $prodFull 'current'); the first release goes live by the manual Golden Path" }
    if ($current -ceq $Tag) { Stop-Refused "release $Tag is already current" }
    $candidate = Join-Path $releases $Tag
    if (Test-Path -LiteralPath $candidate) {
        if ((Get-ReleaseJunction $prodFull 'previous') -ceq $Tag) {
            Stop-Refused "release already exists: $candidate (it is the previous release, which switch-back needs; never delete it)"
        }
        Stop-Refused ("release already exists: $candidate (inactive: neither current nor previous). To remove it, " +
            "after checking nothing of it runs:`n  $(Get-RemoveCommand $candidate)")
    }
    $outgoing = Join-Path $releases $current
    if (-not (Test-Path -LiteralPath $outgoing -PathType Container)) { Stop-Refused "the current release is missing: $outgoing" }

    # -- 2: tag -> commit, contained in origin/master ----------------------------
    $commit = "$(& $script:Git -C $sourceFull rev-parse --verify --quiet "refs/tags/$Tag^{commit}" 2>$null | Select-Object -First 1)"
    if ($LASTEXITCODE -ne 0 -or $commit -cnotmatch $HEX40) { Stop-Refused "no tag '$Tag' in $sourceFull" }
    $tip = "$(& $script:Git -C $sourceFull rev-parse --verify --quiet "$ORIGIN_MASTER^{commit}" 2>$null | Select-Object -First 1)"
    if ($LASTEXITCODE -ne 0 -or $tip -cnotmatch $HEX40) {
        Stop-Refused "the source has no origin/master ($ORIGIN_MASTER); nothing is fetched, so the approval cannot be checked"
    }
    $age = Get-OriginMasterAge $sourceFull
    Write-Host "[prepare] tag $Tag -> $commit"
    Write-Host "[prepare] origin/master $tip (local ref, not fetched; $($age.Basis) $($age.At.ToString('yyyy-MM-ddTHH:mm:sszzz')), $(Format-Age $age.At) ago)"
    if (-not (Test-GitAncestor $sourceFull $commit $tip)) {
        Stop-Refused "tag $Tag ($commit) is not contained in origin/master ($tip) as present locally"
    }

    # -- 3: the build input, a clone outside the source and releases\ ------------
    $work = Join-Path ([System.IO.Path]::GetTempPath()) "$WORK_PREFIX$([guid]::NewGuid().ToString('N'))"
    if ((Test-Within $work $sourceFull) -or (Test-Within $work $releases)) {
        $work = $null
        Stop-Refused "the temporary directory lies inside the source or releases\; set TEMP elsewhere"
    }
    New-Item -ItemType Directory -Path $work | Out-Null
    Write-Host "[prepare] work dir $work"
    $clone = Join-Path $work 'source'
    # No hardlinks: the clone is deleted again, and a read-only object file
    # shared with the source would lose its attribute on the way.
    Invoke-Native 'git clone' $script:Git @('clone', '--local', '--no-hardlinks', '--no-checkout', '--quiet', $sourceFull, $clone) | Out-Null
    Invoke-SourceGit $clone @('-c', 'advice.detachedHead=false', 'checkout', '--quiet', '--detach', $commit) | Out-Null
    $head = "$(Invoke-SourceGit $clone @('rev-parse', 'HEAD') | Select-Object -First 1)"
    $cloneTag = "$(Invoke-SourceGit $clone @('rev-parse', '--verify', "refs/tags/$Tag^{commit}") | Select-Object -First 1)"
    if ($head -cne $commit -or $cloneTag -cne $commit) {
        throw "the clone is not at $commit (HEAD $head, tag $cloneTag)"
    }
    $materializer = Join-Path $clone 'tools\release\materialize.ps1'
    if (-not (Test-Path -LiteralPath $materializer -PathType Leaf)) { Stop-Refused "tag $Tag carries no tools\release\materialize.ps1" }

    # -- 4: the tag's own materializer --------------------------------------------
    $pwsh = [System.Diagnostics.Process]::GetCurrentProcess().MainModule.FileName
    Write-Host "[prepare] materialize $Tag with $materializer"
    & $pwsh -NoProfile -File $materializer -Tag $Tag -ProdRoot $prodFull
    $materialized = $LASTEXITCODE
    $after = "$(Invoke-SourceGit $clone @('rev-parse', 'HEAD') | Select-Object -First 1)"
    if ($after -cne $commit) { throw "the clone moved during materialization (HEAD $after, expected $commit)" }
    if ($materialized -eq $EXIT_REFUSED) { Stop-Refused "the materializer refused $Tag (exit 2); nothing was created" }
    if ($materialized -ne $EXIT_OK) {
        throw "the materializer failed (exit $materialized); it removed its partial release itself"
    }
    if (-not (Test-Path -LiteralPath $candidate -PathType Container)) { throw "the materializer reported success but $candidate is missing" }
} catch {
    Remove-WorkDir $work
    if (Test-Refused $_) {
        [Console]::Error.WriteLine("release: refused: $($_.Exception.Message)")
        exit $EXIT_REFUSED
    }
    [Console]::Error.WriteLine("release: FAILED: $($_.Exception.Message)")
    exit $EXIT_FAILED
}
Remove-WorkDir $work

# -- 6: hand over to the candidate, by absolute path only ----------------------
$flow = Join-Path $candidate 'tools\release\release-flow.ps1'
if (-not (Test-Path -LiteralPath $flow -PathType Leaf)) {
    [Console]::Error.WriteLine("release: refused: the candidate $candidate carries no release-flow.ps1; it stays materialized and inactive")
    exit $EXIT_REFUSED
}
Write-Host "[prepare] hand-over to $flow"
& $pwsh -NoProfile -File $flow -Tag $Tag -Commit $commit -ProdRoot $prodFull -Candidate $candidate -Outgoing $outgoing
exit $LASTEXITCODE
