<#
.SYNOPSIS
    Materializes a git tag into a self-verifying Gepetto release root.

.DESCRIPTION
    BL-162 AP-3 (concept v1.4 section 3.2). Turns one tag of the repository this
    script lives in into <ProdRoot>\releases\<tag>\ carrying the code of that
    tag, its root-world environment, a file inventory and a strict manifest v1
    (`release.json`, read by Gepetto/persistence/state_root.py).

        1   refuse when releases\<id> already exists
        2   git archive --format=tar -o <tmp>\<tag>.tar   -> source_digest
        3   tar.exe -xf <tar> -C releases\<id>\
        4   uv sync --frozen --no-dev --python-preference only-managed
        5   python -m compileall -q Gepetto
        6   Caddy: <ProdRoot>\tools\cache\caddy-<version>.zip when its
            zip_sha256 matches (a mismatching cache is discarded), else the
            lock's url downloaded once and verified -> cache; caddy.exe
            extracted, verified against exe_sha256, copied to
            Gepetto\EC\caddy\runtime\caddy.exe
        6b  the uv-managed interpreter the venv was built on exists, lies
            under `uv python dir`, and reports the manifest `python`, which is
            also the release's .python-version pin
        7   release.files.sha256 -> tree_digest; venv_digest; release.json;
            self-check of everything written
        8   seal (below)
        9   print the activate command

    Every check that can refuse without touching the disk runs before step 1
    creates anything, and those refusals exit 2. Once releases\<id> exists, a
    failure names its step, removes that directory again and exits 1: a
    release directory either carries a complete, self-checked manifest or it
    does not exist. Nothing outside releases\<id>, the Caddy cache and one
    temporary directory is written; ProdRoot, releases\ and tools\cache\ are
    created when absent and kept.

    The archive is taken with core.autocrlf=false and core.eol=lf so its bytes
    -- and source_digest -- are a function of the commit and .gitattributes
    alone, not of the materializing machine's git configuration.

    tools\release\caddy.lock ({version,url,zip_sha256,exe_sha256}) pins the
    Caddy the release carries; the manifest's caddy block is {version,
    sha256 = exe_sha256}. `url` is https:// or file:/// (an offline mirror;
    the tests use it so they never touch the network) -- the hashes, not the
    transport, are what the release trusts.

    SEAL (step 8, OD1). One inheritable Deny ACE on the release root for the
    operator principal (the SID of the account running this script) over
    WriteData/AddFile, AppendData/AddSubdirectory, WriteExtendedAttributes,
    WriteAttributes, Delete and DeleteSubdirectoriesAndFiles; every file and
    directory below inherits it. Applied through .NET, not `icacls /deny`:
    icacls adds SYNCHRONIZE to every deny ACE, which makes the sealed tree
    unreadable (measured: Python could not open a sealed file), and its plain
    (W,AD,WD,D) set leaves deletion open wherever the parent directory grants
    FILE_DELETE_CHILD. Read and execute stay untouched; the owner keeps
    WRITE_DAC, so no elevation is needed to seal or to unseal. The seal is
    proven before step 9: creating a file in the sealed root must fail.

    UNSEAL (AP-X-1 cleanup, or before removing a release):

        icacls <ProdRoot>\releases\<id> /remove:d *<operator SID> /t

    The SID and the exact command are printed at step 8.

.PARAMETER Tag
    The git tag to materialize. Lightweight or annotated; a branch or a bare
    commit is refused.

.PARAMETER ProdRoot
    The production root holding releases\. Defaults to D:\Gepetto_Prod.

.PARAMETER Rehearsal
    Marks the release as a rehearsal (manifest rehearsal:true, never a
    production root). Refused on the default ProdRoot.

.PARAMETER ReleaseId
    Names the release directory of a rehearsal. Only with -Rehearsal; defaults
    to the tag.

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
    [string]$ProdRoot = 'D:\Gepetto_Prod',
    [switch]$Rehearsal,
    [string]$ReleaseId = '',
    [switch]$NoSeal
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$DEFAULT_PROD_ROOT = 'D:\Gepetto_Prod'
$EXIT_OK = 0
$EXIT_FAILED = 1
$EXIT_REFUSED = 2
$MANIFEST_NAME = 'release.json'
$FILES_NAME = 'release.files.sha256'
# A name that is safe as one directory component and as a git ref argument.
$SAFE_NAME = '^[A-Za-z0-9][A-Za-z0-9._-]*$'
$HEX64 = '^[0-9a-f]{64}$'
$HEX40 = '^[0-9a-f]{40}$'
# Outside the tree inventory (concept v1.4 section 3.2 step 7): the venv has its
# own digest, bytecode is derived, the Caddy binary is pinned by caddy.lock, and
# the two files written last cannot list themselves.
$TREE_EXCLUDED_FILES = @(
    'Gepetto/EC/caddy/runtime/caddy.exe',
    $MANIFEST_NAME,
    $FILES_NAME
)
$VENV_DIGEST_DIRS = @('Lib/site-packages', 'Scripts')
$CADDY_RELATIVE = 'Gepetto\EC\caddy\runtime\caddy.exe'
$CADDY_LOCK_KEYS = 'exe_sha256,url,version,zip_sha256'
# The seal's Deny mask. No SYNCHRONIZE and no READ_CONTROL: denying either
# makes the tree unreadable. DeleteSubdirectoriesAndFiles is what stops a
# delete granted through the parent's FILE_DELETE_CHILD.
$SEAL_RIGHTS = [System.Security.AccessControl.FileSystemRights](
    'WriteData, AppendData, WriteExtendedAttributes, WriteAttributes, Delete, DeleteSubdirectoriesAndFiles')

$script:SealApplied = $false
$script:OperatorSid = $null

$script:UTF8 = [System.Text.UTF8Encoding]::new($false)

class RefusedException : System.Exception {
    RefusedException([string]$message) : base($message) {}
}

function Stop-Refused([string]$Message) {
    throw [RefusedException]::new($Message)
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

function Write-DurableFile([string]$Path, [string]$Text) {
    <# Beside-then-rename, flushed first (pattern: tools/dev-lanes.core.ps1
       Write-DurableFile / Write-ControlState): a reader never sees half a
       manifest, and the rename never outlives its own bytes. #>
    $temporary = "$Path.$PID.tmp"
    $bytes = $script:UTF8.GetBytes($Text)
    $stream = [System.IO.File]::Open($temporary, [System.IO.FileMode]::CreateNew,
        [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    try {
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush($true)
    } finally {
        $stream.Dispose()
    }
    [System.IO.File]::Move($temporary, $Path, $false)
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

function Invoke-Git([string[]]$Arguments) {
    return Invoke-Native "git $($Arguments[0])" $script:Git (@('-C', $script:RepoRoot) + $Arguments)
}

# --------------------------------------------------------------------------- #
# Step 6: Caddy
# --------------------------------------------------------------------------- #

function Save-CaddyArchive([string]$Url, [string]$Destination) {
    <# The one download of step 6. https:// goes over the network; file:/// is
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

function Install-ReleaseCaddy([string]$ReleaseDir, $CaddyLock, [string]$ProdRootDir, [string]$WorkDir) {
    $cacheDir = Join-Path $ProdRootDir 'tools\cache'
    [void][System.IO.Directory]::CreateDirectory($cacheDir)
    $cached = Join-Path $cacheDir "caddy-$($CaddyLock.version).zip"

    $source = $null
    if (Test-Path -LiteralPath $cached -PathType Leaf) {
        $actual = Get-Sha256Hex $cached
        if ($actual -ceq $CaddyLock.zip_sha256) {
            $source = 'cache hit'
        } else {
            Write-Host "[6] discarding the cached $cached (sha256 $actual, expected $($CaddyLock.zip_sha256))"
            Remove-Item -LiteralPath $cached -Force
        }
    }
    if (-not $source) {
        # Exactly one download. Staged beside the cache entry and moved in only
        # once verified, so a bad download is never cached.
        $staging = "$cached.$PID.download"
        try {
            Save-CaddyArchive $CaddyLock.url $staging
            $actual = Get-Sha256Hex $staging
            if ($actual -cne $CaddyLock.zip_sha256) {
                throw "zip_sha256 mismatch for $($CaddyLock.url): got $actual, caddy.lock pins $($CaddyLock.zip_sha256)"
            }
            [System.IO.File]::Move($staging, $cached, $true)
        } finally {
            Remove-Item -LiteralPath $staging -Force -ErrorAction SilentlyContinue
        }
        $source = "downloaded $($CaddyLock.url)"
    }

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
    $target = Join-Path $ReleaseDir $CADDY_RELATIVE
    [void][System.IO.Directory]::CreateDirectory((Split-Path -Parent $target))
    if (Test-Path -LiteralPath $target) { throw "the archive already carries $CADDY_RELATIVE" }
    Copy-Item -LiteralPath $extracted -Destination $target
    if ((Get-Sha256Hex $target) -cne $CaddyLock.exe_sha256) { throw "the copied caddy.exe does not match exe_sha256" }
    Write-Host "[6] Caddy $($CaddyLock.version) ($source), caddy.exe $($CaddyLock.exe_sha256)"
}

# --------------------------------------------------------------------------- #
# Step 6b: the interpreter
# --------------------------------------------------------------------------- #

function Assert-ReleaseInterpreter([string]$ReleaseDir, [string]$PythonVersion) {
    <# The venv's base interpreter is the one the manifest names: uv-managed,
       present, reporting `python`, and equal to the release's own pin. #>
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
    Write-Host "[6b] interpreter $base reports Python $PythonVersion (uv-managed, matches .python-version)"
}

# --------------------------------------------------------------------------- #
# Step 8: the seal
# --------------------------------------------------------------------------- #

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
    $prodFull = [System.IO.Path]::GetFullPath($ProdRoot).TrimEnd('\')
    $isDefaultRoot = [string]::Equals($prodFull, $DEFAULT_PROD_ROOT, [System.StringComparison]::OrdinalIgnoreCase)
    if ($Rehearsal -and $isDefaultRoot) {
        Stop-Refused "a rehearsal needs a non-default -ProdRoot (refusing $DEFAULT_PROD_ROOT)"
    }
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
    foreach ($required in @('pyproject.toml', 'uv.lock', 'Gepetto')) {
        if (-not (Test-Path -LiteralPath (Join-Path $releaseDir $required))) {
            throw "the archive carries no $required"
        }
    }
    $lockDigest = 'sha256:' + (Get-Sha256Hex (Join-Path $releaseDir 'uv.lock'))
    Write-Host "[3] extracted; uv.lock $lockDigest"

    # -- step 4: environment -------------------------------------------------
    $script:CurrentStep = '4 (uv sync)'
    # The release's own project, never an inherited environment. Removed, not
    # set to $null: PowerShell hands [Environment]::SetEnvironmentVariable an
    # empty string for $null, and uv reads an empty UV_PROJECT as a flag that
    # lacks its value.
    $saved = @{}
    foreach ($name in @('VIRTUAL_ENV', 'UV_PROJECT_ENVIRONMENT', 'UV_PROJECT', 'PYTHONPATH', 'PYTHONHOME')) {
        $saved[$name] = [Environment]::GetEnvironmentVariable($name)
        Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
    }
    try {
        Invoke-Native 'uv sync' $script:Uv @('sync', '--frozen', '--no-dev',
            '--python-preference', 'only-managed', '--project', $releaseDir) $releaseDir | Out-Null
    } finally {
        foreach ($name in $saved.Keys) {
            if ($null -ne $saved[$name]) { Set-Item -LiteralPath "Env:$name" -Value $saved[$name] }
        }
    }
    $python = Join-Path $releaseDir '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw "uv sync produced no $python" }
    $pythonVersion = "$(Invoke-Native 'python version' $python @('-I', '-c', 'import platform; print(platform.python_version())') | Select-Object -First 1)".Trim()
    Write-Host "[4] environment: Python $pythonVersion, uv $uvVersion"

    # -- step 5: bytecode ----------------------------------------------------
    $script:CurrentStep = '5 (compileall)'
    Invoke-Native 'compileall' $python @('-I', '-m', 'compileall', '-q', 'Gepetto') $releaseDir | Out-Null
    Write-Host '[5] compiled Gepetto'

    # -- step 6: Caddy ---------------------------------------------------------
    $script:CurrentStep = '6 (caddy)'
    Install-ReleaseCaddy $releaseDir $caddyLock $prodFull $workDir

    # -- step 6b: interpreter -------------------------------------------------
    $script:CurrentStep = '6b (interpreter check)'
    Assert-ReleaseInterpreter $releaseDir $pythonVersion

    # -- step 7: inventory, digests, manifest, self-check ----------------------
    $script:CurrentStep = '7 (inventory and manifest)'
    $domain = Get-TreeDomain $releaseDir
    $listing = Format-Listing $releaseDir $domain
    $filesPath = Join-Path $releaseDir $FILES_NAME
    Write-DurableFile $filesPath $listing
    $treeDigest = 'sha256:' + (Get-Sha256Hex $filesPath)
    $venvDigest = 'sha256:' + (Get-TextSha256Hex (Get-VenvListing $releaseDir))

    $manifest = [ordered]@{
        schema_version       = 1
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
    $manifestPath = Join-Path $releaseDir $MANIFEST_NAME
    Write-DurableFile $manifestPath (($manifest | ConvertTo-Json -Depth 3) + "`n")

    # Self-check: re-read what was written, from disk, against a fresh walk.
    $written = [System.IO.File]::ReadAllText($filesPath, $script:UTF8)
    $lines = if ($written.Length -gt 0) { $written.Substring(0, $written.Length - 1).Split("`n") } else { @() }
    if ($written.Length -eq 0 -or -not $written.EndsWith("`n") -or $written.Contains("`r")) {
        throw "$FILES_NAME is not LF-terminated canonical text"
    }
    $listed = [System.Collections.Generic.List[string]]::new()
    foreach ($line in $lines) {
        if ($line -cnotmatch '^([0-9a-f]{64})  (.+)$') { throw "$FILES_NAME line is not '<sha256>  <path>': $line" }
        $sha = $Matches[1]; $relative = $Matches[2]
        $full = Join-Path $releaseDir $relative
        if (-not (Test-Path -LiteralPath $full -PathType Leaf)) { throw "listed file is missing: $relative" }
        if ((Get-Sha256Hex $full) -cne $sha) { throw "listed file does not match its sha256: $relative" }
        $listed.Add($relative)
    }
    $sorted = [System.Collections.Generic.List[string]]::new($listed)
    $sorted.Sort([System.StringComparer]::Ordinal)
    $fresh = Get-TreeDomain $releaseDir
    if (($listed -join "`n") -cne ($sorted -join "`n")) { throw "$FILES_NAME is not sorted ordinally" }
    if ((@($fresh) -join "`n") -cne ($listed -join "`n")) { throw "$FILES_NAME does not list exactly the release tree" }
    if (('sha256:' + (Get-Sha256Hex $filesPath)) -cne $treeDigest) { throw 'tree_digest does not recompute' }
    if (('sha256:' + (Get-TextSha256Hex (Get-VenvListing $releaseDir))) -cne $venvDigest) { throw 'venv_digest does not recompute' }
    if ((Get-Sha256Hex (Join-Path $releaseDir $CADDY_RELATIVE)) -cne $caddyLock.exe_sha256) { throw 'caddy.exe does not match exe_sha256' }
    $reread = Get-Content -LiteralPath $manifestPath -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
    foreach ($key in @('tree_digest', 'venv_digest', 'commit', 'source_digest', 'lock_digest')) {
        if ($reread[$key] -cne $manifest[$key]) { throw "release.json $key does not read back" }
    }
    Write-Host "[7] $($listed.Count) files, tree $treeDigest, venv $venvDigest; self-check passed"

    # -- step 8: seal ----------------------------------------------------------
    $script:CurrentStep = '8 (seal)'
    if ($NoSeal) {
        Write-Host '[8] NOT sealed (-NoSeal, rehearsal only)'
    } else {
        Protect-ReleaseRoot $releaseDir
    }

    # -- step 9 ----------------------------------------------------------------
    $script:CurrentStep = '9 (report)'
    $kind = if ($Rehearsal) { 'rehearsal release' } else { 'release' }
    Write-Host "[9] materialized $kind $id ($Tag @ $commit)"
    $activate = "pwsh -NoProfile -File tools\release\activate.ps1 -ReleaseId $id"
    if (-not $isDefaultRoot) { $activate += " -ProdRoot `"$prodFull`"" }
    Write-Host "next: $activate"
    exit $EXIT_OK
} catch [RefusedException] {
    [Console]::Error.WriteLine("materialize: refused: $($_.Exception.Message)")
    exit $EXIT_REFUSED
} catch {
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
