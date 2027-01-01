<#
.SYNOPSIS
    Materializes a git tag into a self-verifying release root.

.DESCRIPTION
    Turns one tag of the repository this script lives in into
    <ProdRoot>\releases\<tag>\ carrying the code of that tag, its root-world
    and Assessment-world environments, a file inventory and a strict
    manifest (`release.json`, read by <package>/persistence/state_root.py).
    The tag must carry exactly one package of the layout table
    (release-common.ps1 $LAYOUTS, BL-205); every path follows it, and the
    manifest is v1 for the v1 layout, v2 (with `package`) for any other.
    Step 6a puts the ZIP of every host the tag pins for a language adapter
    into the cache. Step 6c builds the Epoptis Observer with the tag's own
    lane command and places binary, receipt and language adapters, their
    pinned hosts included, in the tree as ordinary files; it fetches nothing.
    Steps 1-9, manifest fields, digests, seal and unseal: README.md
    ("materialize", "Seal and unseal").

    Every check that can refuse without touching the disk runs before step 1
    creates anything, and those refusals exit 2. Once releases\<id> exists, a
    failure names its step, removes that directory again and exits 1: a
    release directory either carries a complete, self-checked manifest or it
    does not exist. Nothing outside releases\<id>, the archive cache and one
    temporary directory is written; ProdRoot, releases\ and tools\cache\ are
    created when absent and kept.

    The archive is taken with core.autocrlf=false and core.eol=lf so its bytes
    -- and source_digest -- are a function of the commit and .gitattributes
    alone, not of the materializing machine's git configuration.

    The `url` of caddy.lock and of a host pin may be https:// or file:/// (an
    offline mirror, as the tests use): the hashes, not the transport, are what
    the release trusts.

    The seal is set through .NET, never `icacls /deny`: icacls adds
    SYNCHRONIZE to every deny ACE, which makes the sealed tree unreadable,
    and its plain (W,AD,WD,D) set leaves deletion open wherever the parent
    grants FILE_DELETE_CHILD. The seal is proven before step 9 (a new file in
    the sealed root must fail); step 8 prints the exact unseal command.

.PARAMETER Tag
    The git tag to materialize. Lightweight or annotated; a branch or a bare
    commit is refused.

.PARAMETER ProdRoot
    The production root holding releases\. Required, absolute: there is no
    default root; a call without it is refused before anything is created.

.PARAMETER Rehearsal
    Marks the release as a rehearsal (manifest rehearsal:true, never a
    production root). Refused at a root that shows production authority
    (release-common.ps1 Get-RehearsalTargetProblem), before anything is created.
    Without it the release is a production release, refused at a root that
    holds rehearsal releases or cannot be classified (Get-ProductionTargetProblem),
    before anything is created.

.PARAMETER ReleaseId
    Names the release directory of a rehearsal. Only with -Rehearsal; defaults
    to the tag.

.PARAMETER ForceForwarder
    Replaces an existing <ProdRoot>\os.cmd with this materializer's template.
    Without it an existing forwarder is never touched; an absent one is
    installed. A legacy <ProdRoot>\gepetto.cmd is neither installed nor
    touched (BL-205 WO-R-1: retired; the release flow checks it against its
    pin while it is there).

.PARAMETER NoSeal
    Skips step 8. For tests only, and refused outside -Rehearsal: a release
    that may be activated is always sealed.

.NOTES
    Exit codes: 0 materialized and self-checked; 1 a step failed and the partial
    release was removed (unsealed first when step 8 had begun); 2 refused before
    anything was created.
#>

#Requires -Version 7.4

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Tag,
    [string]$ProdRoot,
    [switch]$Rehearsal,
    [string]$ReleaseId = '',
    [switch]$NoSeal,
    [switch]$ForceForwarder
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

. (Join-Path $PSScriptRoot 'release-common.ps1')

$CADDY_LOCK_KEYS = 'exe_sha256,url,version,zip_sha256'
# Every path below is relative to the tag's layout package (BL-205): the one
# layout-table package whose __init__.py the tag carries (Find-TagPackage),
# set once before step 1 as $script:Package.
# The Assessment world's own uv project; every release carries its venv.
$ASSESSMENT_IN_PACKAGE = 'E3\assessment'
$ASSESSMENT_FILES = @('pyproject.toml', 'uv.lock', '.python-version')
# Step 6c: the tag's Observer lane command, and where its release
# build form places the binary and receipt (that command's own layout).
$OBSERVER_LANE_IN_PACKAGE = 'Epoptis\dependency_reporting\Invoke-Observer.ps1'
$OBSERVER_BIN_IN_PACKAGE = 'Epoptis\observer\bin'
# Step 6a: the pins of the hosts the tag's language adapters run on.
$ADAPTERS_IN_PACKAGE = 'Epoptis\language_adapters'
$script:Package = $null
# The seal's Deny mask. No SYNCHRONIZE and no READ_CONTROL: denying either
# makes the tree unreadable. DeleteSubdirectoriesAndFiles is what stops a
# delete granted through the parent's FILE_DELETE_CHILD.
$SEAL_RIGHTS = [System.Security.AccessControl.FileSystemRights](
    'WriteData, AppendData, WriteExtendedAttributes, WriteAttributes, Delete, DeleteSubdirectoriesAndFiles')

$script:SealApplied = $false
$script:OperatorSid = $null

# --------------------------------------------------------------------------- #
# Git
# --------------------------------------------------------------------------- #

function Invoke-Git([string[]]$Arguments) {
    return Invoke-Native "git $($Arguments[0])" $script:Git (@('-C', $script:RepoRoot) + $Arguments)
}

function Find-TagPackage([string]$TagRef, [string]$TagName) {
    <# The one layout-table package whose <package>/__init__.py the tag
       carries, read from the tag before anything is created. None or
       several is a refusal naming what was found. #>
    $candidates = @(@($LAYOUTS.Keys) | ForEach-Object { "$_/__init__.py" })
    $present = @(Invoke-Git (@('ls-tree', '--name-only', $TagRef, '--') + $candidates))
    $found = @(@($LAYOUTS.Keys) | Where-Object { $present -ccontains "$_/__init__.py" })
    if ($found.Count -ne 1) {
        $seen = if ($found.Count -eq 0) { 'none' } else { $found -join ', ' }
        Stop-Refused "tag '$TagName' must carry exactly one layout package of $(@($LAYOUTS.Keys) -join ', ') (<package>/__init__.py); found: $seen"
    }
    return $found[0]
}

function Get-PackagePath([string]$InPackage) {
    <# $InPackage below the tag's layout package. #>
    return "$($script:Package)\$InPackage"
}

# --------------------------------------------------------------------------- #
# Steps 4 and 5b: a world's environment
# --------------------------------------------------------------------------- #

function Invoke-WorldSync([string]$What, [string]$ProjectDir) {
    <# `uv sync` of the release's own project, never an inherited environment.
       Removed, not set to $null: PowerShell hands
       [Environment]::SetEnvironmentVariable an empty string for $null, and uv
       reads an empty UV_PROJECT as a flag that lacks its value.
       `--link-mode copy` is an argument, so it beats any UV_LINK_MODE the
       caller sets: a sealed release must be physically independent of mutable
       dependency caches, wherever they lie. On one volume uv's default links
       venv files to its cache, and the release would then share file objects
       with a cache that uv prunes and rewrites (F203-17/F203-18). #>
    $saved = @{}
    foreach ($name in @('VIRTUAL_ENV', 'UV_PROJECT_ENVIRONMENT', 'UV_PROJECT', 'PYTHONPATH', 'PYTHONHOME')) {
        $saved[$name] = [Environment]::GetEnvironmentVariable($name)
        Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
    }
    try {
        Invoke-Native $What $script:Uv @('sync', '--frozen', '--no-dev', '--link-mode', 'copy',
            '--python-preference', 'only-managed', '--project', $ProjectDir) $ProjectDir | Out-Null
    } finally {
        foreach ($name in $saved.Keys) {
            if ($null -ne $saved[$name]) { Set-Item -LiteralPath "Env:$name" -Value $saved[$name] }
        }
    }
}

# --------------------------------------------------------------------------- #
# Steps 6 and 6a: pinned archives; Caddy
# --------------------------------------------------------------------------- #

function Save-Archive([string]$Url, [string]$Destination) {
    <# The one download of an archive. https:// goes over the network; file:/// is
       an offline mirror (and the tests' stand-in). Either way the caller
       verifies zip_sha256 before the bytes are trusted or cached. #>
    $uri = [System.Uri]::new($Url)
    if ($uri.Scheme -eq 'file') {
        Copy-Item -LiteralPath $uri.LocalPath -Destination $Destination
        return
    }
    $saved = $ProgressPreference
    $ProgressPreference = 'SilentlyContinue'
    try {
        Invoke-WebRequest -Uri $Url -OutFile $Destination -TimeoutSec 600 | Out-Null
    } finally {
        $ProgressPreference = $saved
    }
}

function Confirm-CachedArchive([string]$Step, [string]$Cached, $Pin, [string]$PinName) {
    <# Has the verified archive of $Pin (url, zip_sha256) at $Cached and says
       where it came from: the cache, or exactly one download. #>
    [void][System.IO.Directory]::CreateDirectory((Split-Path -Parent $Cached))
    if (Test-Path -LiteralPath $Cached -PathType Leaf) {
        $actual = Get-Sha256Hex $Cached
        if ($actual -ceq $Pin.zip_sha256) { return 'cache hit' }
        Write-Host "[$Step] discarding the cached $Cached (sha256 $actual, expected $($Pin.zip_sha256))"
        Remove-Item -LiteralPath $Cached -Force
    }
    # Staged beside the cache entry and moved in only once verified, so a bad
    # download is never cached.
    $staging = "$Cached.$PID.download"
    try {
        Save-Archive $Pin.url $staging
        $actual = Get-Sha256Hex $staging
        if ($actual -cne $Pin.zip_sha256) {
            throw "zip_sha256 mismatch for $($Pin.url): got $actual, $PinName pins $($Pin.zip_sha256)"
        }
        [System.IO.File]::Move($staging, $Cached, $true)
    } finally {
        Remove-Item -LiteralPath $staging -Force -ErrorAction SilentlyContinue
    }
    return "downloaded $($Pin.url)"
}

function Save-ReleaseHosts([string]$ReleaseDir, [string]$CacheDir) {
    <# Step 6a. The ZIP of every <host id>-host.json the release carries, in
       $CacheDir under the name its URL gives it, where the lane command of
       step 6c looks for it. That command judges the rest of the pin and the
       extracted files. Returns how many there are. #>
    $adapters = Join-Path $ReleaseDir (Get-PackagePath $ADAPTERS_IN_PACKAGE)
    if (-not (Test-Path -LiteralPath $adapters -PathType Container)) { return 0 }
    $pins = @(Get-ChildItem -LiteralPath $adapters -Filter '*-host.json' -File)
    foreach ($file in $pins) {
        $pin = Get-Content -LiteralPath $file.FullName -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
        if ("$($pin['url'])" -cnotmatch '^(https://|file:///)[^?#]*/[A-Za-z0-9._-]+\.zip$' -or "$($pin['zip_sha256'])" -cnotmatch $HEX64) {
            throw "$($file.Name) names no https:// or file:/// URL of a .zip with its zip_sha256"
        }
        $source = Confirm-CachedArchive '6a' (Join-Path $CacheDir ($pin['url'] -split '/')[-1]) $pin $file.Name
        Write-Host "[6a] $($file.BaseName) $($pin['version']) ($source), zip $($pin['zip_sha256'])"
    }
    return $pins.Count
}

function Install-ReleaseCaddy([string]$ReleaseDir, $CaddyLock, [string]$CacheDir, [string]$WorkDir) {
    $cached = Join-Path $CacheDir "caddy-$($CaddyLock.version).zip"
    $source = Confirm-CachedArchive '6' $cached $CaddyLock 'caddy.lock'

    $extracted = Join-Path $WorkDir 'caddy.exe'
    $zip = [System.IO.Compression.ZipFile]::OpenRead($cached)
    try {
        $entries = @($zip.Entries | Where-Object { $_.FullName -ceq 'caddy.exe' })
        if ($entries.Count -ne 1) { throw "the Caddy archive carries $($entries.Count) root-level caddy.exe entries, expected 1" }
        [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entries[0], $extracted, $false)
    } finally {
        $zip.Dispose()
    }
    $actual = Get-Sha256Hex $extracted
    if ($actual -cne $CaddyLock.exe_sha256) {
        throw "exe_sha256 mismatch for caddy.exe: got $actual, caddy.lock pins $($CaddyLock.exe_sha256)"
    }
    $caddyRelative = Get-CaddyRelative $script:Package
    $target = Join-Path $ReleaseDir $caddyRelative
    [void][System.IO.Directory]::CreateDirectory((Split-Path -Parent $target))
    if (Test-Path -LiteralPath $target) { throw "the archive already carries $caddyRelative" }
    Copy-Item -LiteralPath $extracted -Destination $target
    if ((Get-Sha256Hex $target) -cne $CaddyLock.exe_sha256) { throw "the copied caddy.exe does not match exe_sha256" }
    Write-Host "[6] Caddy $($CaddyLock.version) ($source), caddy.exe $($CaddyLock.exe_sha256)"
}

# --------------------------------------------------------------------------- #
# Step 8: the seal
# --------------------------------------------------------------------------- #

function Install-ReleaseObserver([string]$ReleaseDir, [string]$Commit, [string]$HostCache) {
    <# Step 6c. Runs `<release>\<lane command> build -ReleaseCommit <commit>`,
       with `-HostCache` when the release pins a host (a tag without one may
       have a lane command that does not know it), and checks what it placed:
       the binary and a receipt naming this commit and that binary. Its output
       is shown; a non-zero exit names its last line. Returns the placed files
       and the toolchain (rustc, cargo) the receipt records as having built
       the binary. #>
    $laneCommand = Get-PackagePath $OBSERVER_LANE_IN_PACKAGE
    $treeBin = Get-PackagePath $OBSERVER_BIN_IN_PACKAGE
    $command = Join-Path $ReleaseDir $laneCommand
    if (-not (Test-Path -LiteralPath $command -PathType Leaf)) {
        throw "the archive carries no $laneCommand; every release carries the Epoptis Observer"
    }
    $pwsh = [System.Diagnostics.Process]::GetCurrentProcess().MainModule.FileName
    $hosts = @(if ($HostCache) { '-HostCache', $HostCache })
    $lines = @(& $pwsh -NoProfile -NonInteractive -File $command build -ReleaseCommit $Commit @hosts 2>&1 |
        ForEach-Object { $line = "$_"; Write-Host "    | $line"; $line })
    $code = $LASTEXITCODE
    if ($code -ne 0) {
        $last = @($lines | Where-Object { $_.Trim() }) | Select-Object -Last 1
        throw "the observer release build failed (exit $code): $last"
    }
    $binary = Join-Path $ReleaseDir "$treeBin\epoptis-observer.exe"
    $receiptFile = Join-Path $ReleaseDir "$treeBin\epoptis-observer.receipt.json"
    foreach ($path in @($binary, $receiptFile)) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "the observer release build placed no $path" }
    }
    $receipt = Get-Content -LiteralPath $receiptFile -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
    $sha = Get-Sha256Hex $binary
    if ($receipt['commit'] -cne $Commit) { throw "the observer receipt names commit $($receipt['commit']), expected $Commit" }
    if ($receipt['binary_sha256'] -cne $sha) { throw "the observer receipt names binary $($receipt['binary_sha256']), the placed one is $sha" }
    return @{ Binary = "$treeBin\epoptis-observer.exe"; Receipt = "$treeBin\epoptis-observer.receipt.json"
              Sha256 = $sha; Version = "$($receipt['version'])"
              Rustc = "$($receipt['toolchain']['rustc'])"; Cargo = "$($receipt['toolchain']['cargo'])" }
}

function Get-UnsealCommand([string]$ReleaseDir) {
    return "icacls `"$ReleaseDir`" /remove:d *$($script:OperatorSid) /t"
}

function Protect-ReleaseRoot([string]$ReleaseDir) {
    $sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
    $script:OperatorSid = $sid.Value
    $rule = [System.Security.AccessControl.FileSystemAccessRule]::new(
        $sid, $SEAL_RIGHTS,
        [System.Security.AccessControl.InheritanceFlags]'ContainerInherit, ObjectInherit',
        [System.Security.AccessControl.PropagationFlags]::None,
        [System.Security.AccessControl.AccessControlType]::Deny)
    $root = [System.IO.DirectoryInfo]::new($ReleaseDir)
    $acl = [System.IO.FileSystemAclExtensions]::GetAccessControl($root)
    $acl.AddAccessRule($rule)
    $script:SealApplied = $true   # from here on, cleanup must unseal first
    [System.IO.FileSystemAclExtensions]::SetAccessControl($root, $acl)

    # Proof, not assumption: a sealed root refuses a new file and an append.
    $probe = Join-Path $ReleaseDir '.seal-probe'
    try {
        [System.IO.File]::WriteAllText($probe, 'x')
        Remove-Item -LiteralPath $probe -Force -ErrorAction SilentlyContinue
        throw 'the seal did not hold: a new file could be created in the release root'
    } catch [System.UnauthorizedAccessException] { }
    try {
        [System.IO.File]::AppendAllText((Join-Path $ReleaseDir $MANIFEST_NAME), '')
        throw "the seal did not hold: $MANIFEST_NAME could be opened for append"
    } catch [System.UnauthorizedAccessException] { }
    $principal = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    Write-Host "[8] sealed for $principal ($($sid.Value)); unseal: $(Get-UnsealCommand $ReleaseDir)"
}

function Unprotect-ReleaseRoot([string]$ReleaseDir) {
    if (-not $script:OperatorSid) { return }
    $icacls = Join-Path $env:SystemRoot 'System32\icacls.exe'
    & $icacls $ReleaseDir /remove:d "*$($script:OperatorSid)" /t /c /q | Out-Null
}

# --------------------------------------------------------------------------- #
# Step 9: the forwarder
# --------------------------------------------------------------------------- #

function Install-Forwarder([string]$ProdRootDir, [string]$Name, [bool]$Force) {
    <# <ProdRoot>\<Name>, the stable production entry, byte for byte from
       tools\release\<Name>: $PROD_FORWARDER (BL-205: only the release-level
       entries of `current`). It names no release, so an existing one is kept
       unless -ForceForwarder asks for this template; the write is atomic
       either way. The release flow checks it against its own pin. #>
    $template = Join-Path $PSScriptRoot $Name
    if (-not (Test-Path -LiteralPath $template -PathType Leaf)) { throw "the forwarder template is missing: $template" }
    $target = Join-Path $ProdRootDir $Name
    $exists = Test-Path -LiteralPath $target
    if ($exists -and -not $Force) {
        $same = (Get-Sha256Hex $target) -ceq (Get-Sha256Hex $template)
        Write-Host "[9] forwarder kept: $target$(if (-not $same) { ' (differs from this template; -ForceForwarder replaces it)' })"
        return
    }
    $text = [System.IO.File]::ReadAllText($template, $script:UTF8)
    Write-DurableFile $target $text -Replace:$exists
    Write-Host "[9] forwarder $(if ($exists) { 'replaced' } else { 'installed' }): $target"
}

# --------------------------------------------------------------------------- #
# Preflight: everything that can refuse before anything is created
# --------------------------------------------------------------------------- #

function Read-CaddyLock([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        Stop-Refused "caddy.lock missing: $Path"
    }
    try {
        $lock = Get-Content -LiteralPath $Path -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
    } catch {
        Stop-Refused "caddy.lock is not valid JSON: $Path ($($_.Exception.Message))"
    }
    if ($lock -isnot [System.Collections.IDictionary]) { Stop-Refused "caddy.lock is not a JSON object: $Path" }
    $keys = @($lock.Keys | Sort-Object)
    if (($keys -join ',') -cne $CADDY_LOCK_KEYS) {
        Stop-Refused "caddy.lock must hold exactly {$CADDY_LOCK_KEYS}, found {$($keys -join ',')}"
    }
    if ($lock.version -isnot [string] -or $lock.version -notmatch $SAFE_NAME) { Stop-Refused 'caddy.lock version must be a non-empty version string' }
    if ($lock.url -isnot [string] -or -not ($lock.url.StartsWith('https://') -or $lock.url.StartsWith('file:///'))) {
        Stop-Refused 'caddy.lock url must be an https:// or file:/// URL'
    }
    foreach ($key in @('zip_sha256', 'exe_sha256')) {
        if ($lock[$key] -isnot [string] -or $lock[$key] -cnotmatch $HEX64) { Stop-Refused "caddy.lock $key must be 64 lowercase hex" }
    }
    return $lock
}

function Get-UvVersion {
    $line = (Invoke-Native 'uv --version' $script:Uv @('--version') | Select-Object -First 1)
    if ("$line" -notmatch '^uv (\S+)') { throw "unexpected uv --version output: $line" }
    return $Matches[1]
}

# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

$script:CurrentStep = 'preflight'
$releaseDir = $null
$created = $false
$workDir = $null

try {
    # -- arguments -----------------------------------------------------------
    if ($Tag -notmatch $SAFE_NAME) { Stop-Refused "tag '$Tag' is not a safe release name ($SAFE_NAME)" }
    $prodFull = Assert-ProdRootArgument $ProdRoot
    # The shared rehearsal guard (release-common.ps1), before anything is
    # created: it only reads what the target root holds.
    if ($Rehearsal) { Assert-RehearsalTargetAllowed $prodFull }
    # The other direction: a production release only at a root that holds no
    # rehearsal release and can be classified.
    if (-not $Rehearsal) { Assert-ProductionTargetAllowed $prodFull }
    if ($ReleaseId -and -not $Rehearsal) { Stop-Refused '-ReleaseId names a rehearsal release; it needs -Rehearsal' }
    if ($NoSeal -and -not $Rehearsal) { Stop-Refused '-NoSeal is for tests only and needs -Rehearsal; a release that may be activated is always sealed' }
    $id = if ($ReleaseId) { $ReleaseId } else { $Tag }
    if ($id -notmatch $SAFE_NAME) { Stop-Refused "release id '$id' is not a safe release name ($SAFE_NAME)" }

    # -- tools ---------------------------------------------------------------
    $script:Git = Resolve-Tool 'git'
    $script:Uv = Resolve-Tool 'uv'
    # bsdtar from System32 by path: a GNU tar earlier on PATH (Git for Windows)
    # reads `C:` in an archive path as a remote host.
    $script:Tar = Join-Path $env:SystemRoot 'System32\tar.exe'
    if (-not (Test-Path -LiteralPath $script:Tar -PathType Leaf)) { Stop-Refused "tar.exe not found: $($script:Tar)" }

    # -- repository, tag, materializer ---------------------------------------
    $script:RepoRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
    $topLevel = (Invoke-Native 'git rev-parse' $script:Git @('-C', $script:RepoRoot, 'rev-parse', '--show-toplevel') |
        Select-Object -First 1)
    if ([System.IO.Path]::GetFullPath("$topLevel").TrimEnd('\') -ne $script:RepoRoot.TrimEnd('\')) {
        Stop-Refused "the materializer is not at <repo>\tools\release (git top level: $topLevel)"
    }
    $caddyLock = Read-CaddyLock (Join-Path $PSScriptRoot 'caddy.lock')
    $dirty = @(Invoke-Git @('status', '--porcelain', '--untracked-files=all', '--', 'tools/release'))
    if ($dirty.Count -gt 0) {
        Stop-Refused "tools/release has uncommitted changes; materializer_version would name no commit:`n$($dirty -join "`n")"
    }
    $materializerVersion = "$(Invoke-Git @('rev-parse', 'HEAD:tools/release') | Select-Object -First 1)"
    if ($materializerVersion -cnotmatch $HEX40) { Stop-Refused "cannot resolve the tools/release tree: $materializerVersion" }
    $tagRef = "refs/tags/$Tag"
    try {
        $commit = "$(Invoke-Git @('rev-parse', '--verify', '--quiet', "$tagRef^{commit}") | Select-Object -First 1)"
    } catch {
        Stop-Refused "no tag '$Tag' in $($script:RepoRoot)"
    }
    if ($commit -cnotmatch $HEX40) { Stop-Refused "tag '$Tag' does not resolve to a commit: $commit" }
    # The tag's layout (BL-205), read from the tag before step 1: every path
    # below and the manifest's schema follow it.
    $script:Package = Find-TagPackage $tagRef $Tag
    $assessmentProject = Get-PackagePath $ASSESSMENT_IN_PACKAGE
    # Read from the tag, not from the extracted tree: a missing project file can
    # still refuse before step 1 creates anything.
    $assessmentPaths = @($ASSESSMENT_FILES | ForEach-Object { "$($assessmentProject.Replace('\', '/'))/$_" })
    $present = @(Invoke-Git (@('ls-tree', '--name-only', $tagRef, '--') + $assessmentPaths))
    foreach ($path in $assessmentPaths) {
        if ($present -cnotcontains $path) { Stop-Refused "tag '$Tag' carries no ${path}; every release carries the Assessment venv" }
    }
    $uvVersion = Get-UvVersion

    # -- step 1: refuse an existing release ------------------------------------
    $script:CurrentStep = '1 (refuse an existing release)'
    $releases = Join-Path $prodFull 'releases'
    $releaseDir = Join-Path $releases $id
    if (Test-Path -LiteralPath $releaseDir) {
        $releaseDir = $null
        Stop-Refused "release already exists: $(Join-Path $releases $id)"
    }
    [void][System.IO.Directory]::CreateDirectory($releases)
    New-Item -ItemType Directory -Path $releaseDir | Out-Null
    $created = $true
    Write-Host "[1] release directory $releaseDir"

    # -- step 2: archive -----------------------------------------------------
    $script:CurrentStep = '2 (git archive)'
    $workDir = Join-Path ([System.IO.Path]::GetTempPath()) "gepetto-materialize-$([guid]::NewGuid().ToString('N'))"
    New-Item -ItemType Directory -Path $workDir | Out-Null
    $tarPath = Join-Path $workDir "$Tag.tar"
    Invoke-Git @('-c', 'core.autocrlf=false', '-c', 'core.eol=lf',
        'archive', '--format=tar', '-o', $tarPath, $tagRef) | Out-Null
    $sourceDigest = 'sha256:' + (Get-Sha256Hex $tarPath)
    Write-Host "[2] archive $tagRef -> $sourceDigest"

    # -- step 3: extract -----------------------------------------------------
    $script:CurrentStep = '3 (extract)'
    Invoke-Native 'tar.exe -xf' $script:Tar @('-xf', $tarPath, '-C', $releaseDir) | Out-Null
    foreach ($required in @('pyproject.toml', 'uv.lock', $script:Package)) {
        if (-not (Test-Path -LiteralPath (Join-Path $releaseDir $required))) {
            throw "the archive carries no $required"
        }
    }
    $lockDigest = 'sha256:' + (Get-Sha256Hex (Join-Path $releaseDir 'uv.lock'))
    Write-Host "[3] extracted; uv.lock $lockDigest"

    # -- step 4: environment -------------------------------------------------
    $script:CurrentStep = '4 (uv sync)'
    Invoke-WorldSync 'uv sync' $releaseDir
    $python = Join-Path $releaseDir '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw "uv sync produced no $python" }
    $pythonVersion = "$(Invoke-Native 'python version' $python @('-I', '-c', 'import platform; print(platform.python_version())') | Select-Object -First 1)".Trim()
    Write-Host "[4] environment: Python $pythonVersion, uv $uvVersion"

    # -- step 5: bytecode ----------------------------------------------------
    $script:CurrentStep = '5 (compileall)'
    Invoke-Native 'compileall' $python @('-I', '-m', 'compileall', '-q', $script:Package) $releaseDir | Out-Null
    Write-Host "[5] compiled $($script:Package)"

    # -- step 5b: Assessment environment ---------------------------------------
    # After step 5, never before: compileall walks the package directory and
    # would compile the nested venv's site-packages with the root interpreter.
    # --no-dev as in step 4: a release carries no test tooling in either world.
    $script:CurrentStep = '5b (assessment uv sync)'
    $assessmentDir = Join-Path $releaseDir $assessmentProject
    foreach ($required in $ASSESSMENT_FILES) {
        if (-not (Test-Path -LiteralPath (Join-Path $assessmentDir $required) -PathType Leaf)) {
            throw "the archive carries no $assessmentProject\$required"
        }
    }
    Invoke-WorldSync 'uv sync (assessment)' $assessmentDir
    $assessmentPython = Join-Path $assessmentDir '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $assessmentPython -PathType Leaf)) { throw "uv sync produced no $assessmentPython" }
    Write-Host "[5b] assessment environment: $assessmentProject\.venv"

    # -- step 6: Caddy ---------------------------------------------------------
    $script:CurrentStep = '6 (caddy)'
    $cacheDir = Join-Path $prodFull 'tools\cache'
    Install-ReleaseCaddy $releaseDir $caddyLock $cacheDir $workDir

    # -- step 6a: hosts of the language adapters -------------------------------
    $script:CurrentStep = '6a (adapter hosts)'
    $hostCount = Save-ReleaseHosts $releaseDir $cacheDir

    # -- step 6b: interpreter -------------------------------------------------
    $script:CurrentStep = '6b (interpreter check)'
    $baseInterpreter = Assert-ReleaseInterpreter $releaseDir $pythonVersion
    Write-Host "[6b] interpreter $baseInterpreter reports Python $pythonVersion (uv-managed, matches .python-version)"
    $assessmentBase = Assert-ReleaseInterpreter $releaseDir $pythonVersion "$assessmentProject\.venv" "$assessmentProject\.python-version"
    Write-Host "[6b] assessment interpreter $assessmentBase reports Python $pythonVersion (uv-managed, matches $assessmentProject\.python-version)"

    # -- step 6c: Epoptis Observer ---------------------------------------------
    # The tag's own lane command, from the release directory, builds the
    # Observer from the extracted sources and places binary, receipt and
    # language adapters in the tree. Before step 7, so all are ordinary listed
    # files of tree_digest; nothing writes under the release after that.
    $script:CurrentStep = '6c (observer)'
    $observer = Install-ReleaseObserver $releaseDir $commit $(if ($hostCount) { $cacheDir } else { '' })
    Write-Host "[6c] observer $($observer.Binary) sha256 $($observer.Sha256) ($($observer.Version)); built by $($observer.Rustc) | $($observer.Cargo); receipt $($observer.Receipt)"

    # -- step 7: inventory, digests, manifest, self-check ----------------------
    $script:CurrentStep = '7 (inventory and manifest)'
    $domain = Get-TreeDomain $releaseDir $script:Package
    $listing = Format-Listing $releaseDir $domain
    $filesPath = Join-Path $releaseDir $FILES_NAME
    Write-DurableFile $filesPath $listing
    $treeDigest = 'sha256:' + (Get-Sha256Hex $filesPath)
    $venvDigest = 'sha256:' + (Get-TextSha256Hex (Get-VenvListing $releaseDir))

    # Manifest v1 for the v1 layout, v2 (v1 plus `package`) for any other
    # (persistence/release_manifest.py, BL-205).
    $manifest = [ordered]@{
        schema_version       = $(if ($script:Package -ceq $V1_PACKAGE) { 1 } else { 2 })
        tag                  = $Tag
        commit               = $commit
        source_digest        = $sourceDigest
        tree_digest          = $treeDigest
        lock_digest          = $lockDigest
        python               = $pythonVersion
        uv_version           = $uvVersion
        materializer_version = $materializerVersion
        caddy                = [ordered]@{ version = $caddyLock.version; sha256 = $caddyLock.exe_sha256 }
        venv_digest          = $venvDigest
        rehearsal            = [bool]$Rehearsal
        materialized_at      = [DateTime]::UtcNow.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", [System.Globalization.CultureInfo]::InvariantCulture)
    }
    if ($manifest.schema_version -eq 2) { $manifest['package'] = $script:Package }
    $manifestPath = Join-Path $releaseDir $MANIFEST_NAME
    Write-DurableFile $manifestPath (($manifest | ConvertTo-Json -Depth 3) + "`n")

    # Self-check: the same full verification activate and switch-back run, on
    # what was just written, from disk, against a fresh walk.
    $problem = Get-ReleaseIntegrityProblem $releaseDir $treeDigest $venvDigest $caddyLock.exe_sha256 $script:Package
    if ($problem) { throw "self-check failed: $problem" }
    $reread = Get-Content -LiteralPath $manifestPath -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
    foreach ($key in @('tree_digest', 'venv_digest', 'commit', 'source_digest', 'lock_digest')) {
        if ($reread[$key] -cne $manifest[$key]) { throw "release.json $key does not read back" }
    }
    Write-Host "[7] $($domain.Count) files, tree $treeDigest, venv $venvDigest; self-check passed"

    # -- step 8: seal ----------------------------------------------------------
    $script:CurrentStep = '8 (seal)'
    if ($NoSeal) {
        Write-Host '[8] NOT sealed (-NoSeal, rehearsal only)'
    } else {
        Protect-ReleaseRoot $releaseDir
    }

    # -- step 9 ----------------------------------------------------------------
    $script:CurrentStep = '9 (forwarder)'
    # The install set: only the forwarder this release is reached through
    # (this tree ships $RELEASE_ENTRY at its root); the retired gepetto.cmd is never
    # installed, and one already there is left as found.
    Install-Forwarder $prodFull $PROD_FORWARDER ([bool]$ForceForwarder)

    $script:CurrentStep = '9 (report)'
    $kind = if ($Rehearsal) { 'rehearsal release' } else { 'release' }
    Write-Host "[9] materialized $kind $id ($Tag @ $commit)"
    $activate = "pwsh -NoProfile -File tools\release\activate.ps1 -ReleaseId $id -ProdRoot `"$prodFull`""
    Write-Host "next: $activate"
    exit $EXIT_OK
} catch {
    if (Test-Refused $_) {
        [Console]::Error.WriteLine("materialize: refused: $($_.Exception.Message)")
        exit $EXIT_REFUSED
    }
    [Console]::Error.WriteLine("materialize: FAILED at step $($script:CurrentStep): $($_.Exception.Message)")
    if ($created -and $releaseDir -and (Test-Path -LiteralPath $releaseDir)) {
        try {
            if ($script:SealApplied) { Unprotect-ReleaseRoot $releaseDir }
            Remove-Item -LiteralPath $releaseDir -Recurse -Force
            [Console]::Error.WriteLine("materialize: removed the partial release $releaseDir")
        } catch {
            [Console]::Error.WriteLine("materialize: could NOT remove the partial release ${releaseDir}: $($_.Exception.Message)")
        }
    }
    exit $EXIT_FAILED
} finally {
    if ($workDir -and (Test-Path -LiteralPath $workDir)) {
        Remove-Item -LiteralPath $workDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}
