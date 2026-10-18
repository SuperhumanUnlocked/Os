<#
.SYNOPSIS
    Prepare stage of `<ProdRoot>\gepetto.cmd release <tag> --source <worktree>`
    (BL-170 AP-2): materializes the approved tag with the tag's own
    materializer, then hands over to the candidate's sealed release-flow.ps1.

.DESCRIPTION
    Called in-process by release-entry.ps1 with -Tag, -Source and -ProdRoot
    (absolute, already checked there). In order, every refusal before the
    clone exists leaves nothing behind:

      1  current is not already <tag>; releases\<tag> does not exist (an
         existing inactive one is refused with its unseal-and-delete
         command, never the previous release); the
         outgoing release (what `current` names) is resolved to its absolute
         releases\<id> path, here and once
      2  <tag> resolves to exactly one commit in the source, and that commit is
         contained in origin/master as present locally -- never fetched; the
         ref, its tip and when it was last updated are printed
      3  the build input is a local clone of the source in a fresh work dir
         under %TEMP% (never inside the source or releases\), detached at the
         commit: a dirty source worktree does not matter, its working files
         are never read
      4  the clone's own tools\release\materialize.ps1 -- the tag's
         materializer, unchanged -- runs against the ProdRoot, never with
         -ForceForwarder; the clone's HEAD is the commit before and after
      5  the work dir is removed and the removal checked, on every path; a
         removal that fails is reported, never fatal
      6  the candidate's releases\<tag>\tools\release\release-flow.ps1 runs by
         its absolute path, in its own pwsh, with the absolute candidate and
         outgoing paths; its exit code is this stage's

    A failed materialization is cleaned up by the materializer itself; this
    stage never deletes a release. Exit codes (D7): 1 workflow failure,
    2 refusal; once handed over, the flow's.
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
