<#
.SYNOPSIS
    Say whether a passing native proof of one Cargo project still applies.

.DESCRIPTION
    Record writes the identity of everything one project's native proof
    depends on. Compare holds that record against a clean checked-out commit
    or against the staged index and prints one result for the project:

        UNCHANGED  every input is the recorded one
        CHANGED    at least one input differs (each is listed)
        UNKNOWN    the comparison could not be completed or trusted

    The helper reports equivalence only. It runs no Cargo, writes nothing but
    the record file, and reads Git without taking a lock. It does not judge
    whether the proof passed. Contract: tools/rust/FACT_SHEET.md.

.PARAMETER Action
    Record or Compare.

.PARAMETER Project
    observer, rust-adapter or javascript-adapter. A project that has not
    landed is always UNKNOWN.

.PARAMETER RecordFile
    The record: Record creates it, outside this repository, and never
    overwrites one. Compare reads it.

.PARAMETER Commit
    Record: the full id of the commit the proof ran on.

.PARAMETER Procedure
    Record: the qualification script the proof ran. Compare reads the same
    path again.

.PARAMETER Candidate
    Compare: the full id of the candidate commit. It must be checked out here
    and the checkout must be clean.

.PARAMETER Staged
    Compare: judge the staged index instead of a commit.

.NOTES
    Exit: 0 UNCHANGED or recorded, 3 CHANGED, 2 UNKNOWN or refused, 1 the
    parameters did not bind.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Record', 'Compare')][string]$Action,
    [Parameter(Mandatory)][ValidateSet('observer', 'rust-adapter', 'javascript-adapter')][string]$Project,
    [string]$RecordFile,
    [string]$Commit,
    [string]$Procedure,
    [string]$Candidate,
    [switch]$Staged
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

# --- The input table ---------------------------------------------------------
# Raise TABLE_VERSION with every change of the table or of an identity below.
# Paths are repository paths; one that ends in / is a whole directory. A
# Required path must exist in the proven commit. Every project also gets the
# COMMON rows and, by rule, the files Cargo, rustup, rustfmt, clippy and Git
# look up in the directories above its inputs (Test-InputPath).
$TABLE_VERSION = 5
$RECORD_SCHEMA = 'native-proof-inputs/1'
$HELPER = 'tools/rust/Compare-NativeProofInputs.ps1'
$COMMON = @(
    @{ Path = 'tools/rust/tool-pins.toml'; Required = $true }
    @{ Path = 'tools/Invoke-RustProvision.ps1'; Required = $true }
    # Not required: a proof may predate the helper. Its digest is recorded.
    @{ Path = $HELPER; Required = $false }
)
$TABLE = @{
    'observer'           = @{
        Landed = $true
        Root   = 'os_organism/Epoptis/observer/'
        Tools  = @('cargo-nextest', 'cargo-llvm-cov')
        Inputs = @(
            # include_str! in src/source_reporting/tests/captures.rs
            @{ Path = 'os_organism/Epoptis/source_reporting/fixtures/'; Required = $true }
            # read by src/collector/tests.rs
            @{ Path = 'os_organism/Epoptis/dependency_reporting/Invoke-DependencyReport.ps1'; Required = $true }
            # copied and run by tests/support/lane.rs, run in place by
            # tests/adapters.rs; also the build script
            @{ Path = 'os_organism/Epoptis/dependency_reporting/Invoke-Observer.ps1'; Required = $true }
            # copied, staged and started by tests/support/lane.rs
            @{ Path = 'os_organism/Epoptis/language_adapters/python/adapter.json'; Required = $true }
            @{ Path = 'os_organism/Epoptis/language_adapters/python/adapter.py'; Required = $true }
            @{ Path = 'os_organism/Epoptis/language_adapters/powershell/adapter.json'; Required = $true }
            @{ Path = 'os_organism/Epoptis/language_adapters/powershell/adapter.ps1'; Required = $true }
            # the pinned host of tests/support/lane.rs; its digests bind the
            # ZIP the tests take from the machine-local cache
            @{ Path = 'os_organism/Epoptis/language_adapters/powershell-host.json'; Required = $true }
            # dot-sourced by tests/adapters.rs and by Invoke-Observer.ps1
            @{ Path = 'tools/release/release-common.ps1'; Required = $true }
            # absent in a checkout; Invoke-Observer.ps1 takes a tree that has
            # one for a release
            @{ Path = 'release.json'; Required = $false }
        )
    }
    'rust-adapter'       = @{ Landed = $false; Root = 'os_organism/Epoptis/language_adapters/rust/' }
    'javascript-adapter' = @{ Landed = $false; Root = 'os_organism/Epoptis/language_adapters/javascript/' }
}
# Looked up by a tool in each directory above the project root.
$ANCESTOR_FILES = @('Cargo.toml', 'rust-toolchain.toml', 'rust-toolchain',
    'rustfmt.toml', '.rustfmt.toml', 'clippy.toml', '.clippy.toml')

# Environment that can change a build, a test or a Git fixture. The record
# keeps the names and a digest of each value, never the value.
$ENVIRONMENT = '^(CARGO|RUST|NEXTEST|LLVM_|CC$|CC_|CXX|AR$|AR_|CFLAGS|CL$|_CL_$|LINK$|_LINK_$|LIB$|LIBPATH$|INCLUDE$|' +
    'VCINSTALLDIR$|VCTOOLS|VSINSTALLDIR$|VSCMD_|WINDOWSSDK|SOURCE_DATE_EPOCH$|PYTHON|GIT_CONFIG|GIT_ATTR)'
# Left out: places (what lies there is bound by content), what only guards
# against an installation, secrets, and two Python output settings that differ
# between a terminal and an agent shell.
$ENVIRONMENT_LEFT_OUT = '^(CARGO_HOME|RUSTUP_HOME|CARGO_TARGET_DIR|RUSTUP_AUTO_INSTALL|PYTHONDONTWRITEBYTECODE|PYTHONIOENCODING)$|TOKEN|SECRET|PASSWORD|CREDENTIAL'
# Left out as well: what the documented procedure (Observer FACT_SHEET, Commands)
# sets for its whole run. It overrides the ambient value, and its digest binds
# the one it sets. A variable it sets for one step only stays bound: an ambient
# value would reach the other steps.
$ENVIRONMENT_OF_PROCEDURE = @('CARGO_NET_OFFLINE', 'CARGO_HTTP_PROXY')
# These would point Git at another repository, index or object store.
$GIT_REDIRECTS = @('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR', 'GIT_OBJECT_DIRECTORY',
    'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE')

$ROOT = (Get-Item -LiteralPath $PSScriptRoot).Parent.Parent.FullName

# --- Reading -----------------------------------------------------------------

function Get-BytesDigest([byte[]]$Bytes) {
    'sha256:' + [Convert]::ToHexString([System.Security.Cryptography.SHA256]::HashData($Bytes)).ToLowerInvariant()
}

function Get-TextDigest([string]$Text) { Get-BytesDigest ([System.Text.Encoding]::UTF8.GetBytes($Text)) }

function Get-FileDigest([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "missing: $Path" }
    'sha256:' + (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

# One digest over the names and contents of several files.
function Get-SetDigest([string]$Base, [System.IO.FileInfo[]]$Files) {
    if (-not $Files) { throw "no files under $Base" }
    $lines = foreach ($file in $Files) {
        '{0} {1}' -f (Get-FileDigest $file.FullName), [System.IO.Path]::GetRelativePath($Base, $file.FullName)
    }
    Get-TextDigest (($lines | Sort-Object -CaseSensitive) -join "`n")
}

function Find-Program([string]$Name) {
    $found = Get-Command $Name -CommandType Application -TotalCount 1 -ErrorAction SilentlyContinue
    if (-not $found) { throw "$Name is not on PATH" }
    $found.Source
}

# Git's raw standard output; anything but exit 0 is an error.
function Read-GitBytes([string[]]$Arguments) {
    $start = [System.Diagnostics.ProcessStartInfo]::new((Find-Program 'git.exe'))
    $start.UseShellExecute = $false
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    foreach ($argument in @('--no-optional-locks', '--no-replace-objects', '-c', 'core.fsmonitor=false',
            '-c', 'diff.relative=false', '-c', 'diff.ignoreSubmodules=none', '-C', $ROOT) + $Arguments) {
        $start.ArgumentList.Add($argument)
    }
    $process = [System.Diagnostics.Process]::Start($start)
    try {
        $said = $process.StandardError.ReadToEndAsync()
        $buffer = [System.IO.MemoryStream]::new()
        $process.StandardOutput.BaseStream.CopyTo($buffer)
        $process.WaitForExit()
        if ($process.ExitCode -ne 0) {
            throw "git $($Arguments[0]) exit $($process.ExitCode): $($said.Result.Trim() -replace '\s+', ' ')"
        }
        , $buffer.ToArray()
    } finally { $process.Dispose() }
}

# Strict UTF-8: a path that does not decode is unreadable, not approximated.
function Read-GitText([string[]]$Arguments) {
    [System.Text.UTF8Encoding]::new($false, $true).GetString((Read-GitBytes $Arguments))
}

function Read-GitPaths([string[]]$Arguments) {
    $text = Read-GitText $Arguments
    if ($text -and -not $text.EndsWith("`0")) { throw "git $($Arguments[0]) gave an incomplete list" }
    $text.Split("`0", [System.StringSplitOptions]::RemoveEmptyEntries)
}

# --- The table against Git ---------------------------------------------------

function Get-Inputs($Row) {
    @(@{ Path = $Row.Root; Required = $true }) + $Row.Inputs + $COMMON
}

# The directories above a repository path, '' for the root.
function Get-Ancestors([string]$Path) {
    $parts = $Path.TrimEnd('/').Split('/')
    for ($n = $parts.Count - 1; $n -ge 0; $n--) {
        if ($n -eq 0) { '' } else { ($parts[0..($n - 1)] -join '/') + '/' }
    }
}

# Every path of the table that is no plain row: what tools look up above.
function Get-LookedUp($Row) {
    $names = foreach ($above in Get-Ancestors $Row.Root) {
        "$above.cargo/"
        foreach ($name in $ANCESTOR_FILES) { "$above$name" }
    }
    $attributes = foreach ($entry in Get-Inputs $Row) {
        foreach ($above in Get-Ancestors $entry.Path) { "$above.gitattributes" }
    }
    @($names) + @($attributes) | Sort-Object -Unique
}

# Windows opens a file under any casing, so case does not make a path another.
function Test-InputPath([string]$Path, [string[]]$Bound) {
    foreach ($entry in $Bound) {
        if ($entry.EndsWith('/')) {
            if ($Path.StartsWith($entry, 'OrdinalIgnoreCase')) { return $true }
            # a file or link in the place of the directory
            if ($Path.Equals($entry.TrimEnd('/'), 'OrdinalIgnoreCase')) { return $true }
        } elseif ($Path.Equals($entry, 'OrdinalIgnoreCase') -or
            # a directory in the place of the file
            $Path.StartsWith("$entry/", 'OrdinalIgnoreCase')) { return $true }
    }
    $false
}

# What the commit itself says about the project.
function Get-CommitFacts($Row, [string]$Id) {
    if ($Id -cnotmatch '^[0-9a-f]{40}$') { throw "not a full commit id: '$Id'" }
    if ((Read-GitText @('cat-file', '-t', $Id)).Trim() -cne 'commit') { throw "$Id is not a commit" }
    foreach ($entry in Get-Inputs $Row | Where-Object { $_.Required }) {
        if (-not (Read-GitPaths @('ls-tree', '-r', '-z', '--name-only', $Id, '--', $entry.Path))) {
            throw "commit $Id has no $($entry.Path)"
        }
    }
    $blob = { param($Path) , (Read-GitBytes @('cat-file', 'blob', "${Id}:$Path")) }
    $toolchain = [System.Text.Encoding]::UTF8.GetString((& $blob "$($Row.Root)rust-toolchain.toml"))
    $pins = [System.Text.Encoding]::UTF8.GetString((& $blob 'tools/rust/tool-pins.toml'))
    if ($toolchain -cnotmatch '(?m)^channel = "([0-9.]+)"\s*$') { throw 'rust-toolchain.toml names no exact channel' }
    $channel = $Matches[1]
    if ($toolchain -cnotmatch '(?m)^targets = \["([a-z0-9_-]+)"\]\s*$') { throw 'rust-toolchain.toml names no single target' }
    $target = $Matches[1]
    if ($pins -cnotmatch '(?m)^\[toolchain\]\s*\nversion = "([^"]+)"\s*\ntarget = "([^"]+)"' -or
        $Matches[1] -cne $channel -or $Matches[2] -cne $target) {
        throw "rust-toolchain.toml ($channel, $target) and tool-pins.toml name different toolchains"
    }
    [ordered]@{
        commit      = $Id
        tree        = (Read-GitText @('rev-parse', '--verify', "$Id^{tree}")).Trim()
        lock_sha256 = Get-BytesDigest (& $blob "$($Row.Root)Cargo.lock")
        toolchain   = $channel
        target      = $target
    }
}

# --- Identities outside the tree ---------------------------------------------

function Get-CargoTool([string]$CargoHome, [string]$Name) {
    $installed = Get-Content -LiteralPath (Join-Path $CargoHome '.crates2.json') -Raw | ConvertFrom-Json -AsHashtable
    $entries = @($installed['installs'].Keys | Where-Object { $_.StartsWith("$Name ") })
    if ($entries.Count -ne 1) { throw "$Name has $($entries.Count) entries in Cargo's install record" }
    $features = @($installed['installs'][$entries[0]]['features']) -join ','
    '{0} features={1} {2}' -f $entries[0].Split(' ')[1], $features, (Get-FileDigest (Join-Path $CargoHome "bin\$Name.exe"))
}

function Get-VisualCpp {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    $installs = @(& $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 `
            -property installationPath -utf8)
    if ($LASTEXITCODE -ne 0 -or -not $installs) { throw 'no Visual Studio instance with the x64 toolset' }
    $install = $installs[0]
    $toolset = (Get-Content -LiteralPath (Join-Path $install 'VC\Auxiliary\Build\Microsoft.VCToolsVersion.default.txt') -Raw).Trim()
    '{0} {1}' -f $toolset, (Get-FileDigest (Join-Path $install "VC\Tools\MSVC\$toolset\bin\Hostx64\x64\link.exe"))
}

function Get-WindowsSdk {
    $kits = (Get-ItemProperty -LiteralPath 'HKLM:\SOFTWARE\Microsoft\Windows Kits\Installed Roots').KitsRoot10
    $newest = Get-ChildItem -LiteralPath (Join-Path $kits 'Lib') -Directory |
        Where-Object { $_.Name -match '^10\.[0-9.]+$' -and (Test-Path -LiteralPath (Join-Path $_.FullName 'um\x64\kernel32.lib')) } |
        Sort-Object { [version]$_.Name } | Select-Object -Last 1
    if (-not $newest) { throw 'no Windows SDK with x64 libraries' }
    '{0} {1}' -f $newest.Name, (Get-FileDigest (Join-Path $newest.FullName 'um\x64\kernel32.lib'))
}

# The PowerShell the tests start by name. The one on PATH can be a Store alias
# that cannot be read as a file, so it is asked where it lives.
function Get-PowerShell {
    $place = (& (Find-Program 'pwsh') -NoProfile -NonInteractive -Command '$PSHOME' | Select-Object -Last 1)
    if ($LASTEXITCODE -ne 0 -or -not $place) { throw 'pwsh did not answer' }
    Get-SetDigest $place @('pwsh.exe', 'pwsh.dll', 'System.Management.Automation.dll' |
            ForEach-Object { Get-Item -LiteralPath (Join-Path $place $_) })
}

function Get-EnvironmentIdentity {
    $lines = foreach ($variable in Get-ChildItem Env:) {
        $name = $variable.Name.ToUpperInvariant()
        if ($name -match $ENVIRONMENT -and $name -notmatch $ENVIRONMENT_LEFT_OUT -and
            $name -notin $ENVIRONMENT_OF_PROCEDURE) {
            '{0}={1}' -f $name, (Get-TextDigest "$($variable.Value)").Substring(7, 16)
        }
    }
    ($lines | Sort-Object -CaseSensitive) -join ' '
}

# Configuration outside the repository that the proof's tools read unasked.
function Get-ConfigIdentity([string]$CargoHome, [string]$RustupHome) {
    $files = @(
        "$CargoHome\config.toml", "$CargoHome\config", "$RustupHome\settings.toml"
        "$env:APPDATA\nextest\config.toml"
        "$env:APPDATA\rustfmt\rustfmt.toml", "$env:APPDATA\rustfmt\.rustfmt.toml"
        "$env:USERPROFILE\rustfmt.toml", "$env:USERPROFILE\.rustfmt.toml"
        for ($above = [System.IO.Directory]::GetParent($ROOT); $above; $above = $above.Parent) {
            foreach ($name in @('.cargo\config.toml', '.cargo\config') + $ANCESTOR_FILES) { Join-Path $above.FullName $name }
        }
    )
    $lines = foreach ($file in $files) {
        if (Test-Path -LiteralPath $file) { '{0}={1}' -f $file, (Get-FileDigest $file) }
    }
    ($lines | Sort-Object -Unique) -join ' '
}

# Name -> value of every identity the tree does not hold. One that cannot be
# read ends the run: there is no partial set.
function Get-Identities($Row, [string]$Channel, [string]$Target, [string]$ProcedurePath) {
    $cargoHome = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $env:USERPROFILE '.cargo' }
    $rustupHome = if ($env:RUSTUP_HOME) { $env:RUSTUP_HOME } else { Join-Path $env:USERPROFILE '.rustup' }
    $toolchain = Join-Path $rustupHome "toolchains\$Channel-$Target"
    $library = Join-Path $toolchain 'lib\rustlib'
    $manifest = Get-Content -LiteralPath (Join-Path $library 'multirust-channel-manifest.toml') -Raw
    if ($manifest -cnotmatch '(?m)^\[pkg\.rustc\]\s*\nversion = "([^"]+)"') { throw "no rustc version in the manifest of $toolchain" }
    $rustc = $Matches[1]
    if (-not $rustc.StartsWith("$Channel ")) { throw "toolchain $toolchain holds rustc $rustc" }

    $venv = Join-Path $ROOT '.venv'
    $settings = Join-Path $venv 'pyvenv.cfg'
    $settingsDigest = Get-FileDigest $settings
    $text = Get-Content -LiteralPath $settings -Raw
    if ($text -notmatch '(?m)^home\s*=\s*(.+?)\s*$') { throw "$settings names no home" }
    $base = $Matches[1]
    if ($text -notmatch '(?m)^version(?:_info)?\s*=\s*(.+?)\s*$') { throw "$settings names no version" }
    $python = $Matches[1]
    $git = Find-Program 'git.exe'
    $system = Join-Path $env:SystemRoot 'System32'

    $found = [ordered]@{
        'procedure'            = Get-FileDigest $ProcedurePath
        'toolchain.rustc'      = $rustc
        'toolchain.files'      = Get-SetDigest $toolchain @(
            Get-ChildItem -LiteralPath (Join-Path $toolchain 'bin'), (Join-Path $library $Target) -Recurse -File |
                Where-Object Extension -ne '.pdb')
        'rustup'               = Get-FileDigest (Join-Path $cargoHome 'bin\rustup.exe')
        'msvc.link'            = Get-VisualCpp
        'windows.sdk'          = Get-WindowsSdk
        'python.launcher'      = Get-FileDigest (Join-Path $venv 'Scripts\python.exe')
        'python.settings'      = $settingsDigest
        'python.base'          = '{0} {1}' -f $python, (Get-SetDigest $base @(
                Get-Item -LiteralPath (Join-Path $base 'python.exe')
                Get-ChildItem -LiteralPath $base -Filter 'python3*.dll' -File))
        # The analyzer of the Python adapter: tests/support/lane.rs copies it.
        'python.ty'            = Get-FileDigest (Join-Path $venv 'Scripts\ty.exe')
        'pwsh'                 = Get-PowerShell
        'git'                  = '{0} {1}' -f (Read-GitText @('version')).Trim(), (Get-FileDigest $git)
        'windows.cmd'          = Get-FileDigest (Join-Path $system 'cmd.exe')
        'windows.taskkill'     = Get-FileDigest (Join-Path $system 'taskkill.exe')
        'settings.environment' = Get-EnvironmentIdentity
        'settings.config'      = Get-ConfigIdentity $cargoHome $rustupHome
    }
    foreach ($tool in $Row.Tools) { $found["tool.$tool"] = Get-CargoTool $cargoHome $tool }
    $found
}

# --- Record ------------------------------------------------------------------

function Write-Record($Row) {
    if (-not $Commit -or -not $Procedure) { throw 'Record needs -Commit and -Procedure' }
    if ($Candidate -or $Staged) { throw '-Candidate and -Staged belong to Compare' }
    $file = [System.IO.Path]::GetFullPath($RecordFile, $PWD.ProviderPath)
    if ("$file\".StartsWith("$ROOT\", 'OrdinalIgnoreCase')) { throw "the record must lie outside the repository: $file" }
    if (Test-Path -LiteralPath $file) { throw "exists already: $file" }
    $script = (Resolve-Path -LiteralPath $Procedure).ProviderPath
    $facts = Get-CommitFacts $Row $Commit
    $record = [ordered]@{
        schema         = $RECORD_SCHEMA
        table_version  = $TABLE_VERSION
        helper_sha256  = $helperDigest
        project        = $Project
        recorded_utc   = [datetime]::UtcNow.ToString('yyyy-MM-dd HH:mm:ss')
        procedure_path = $script
    }
    foreach ($name in $facts.Keys) { $record[$name] = $facts[$name] }
    $record['identities'] = Get-Identities $Row $facts.toolchain $facts.target $script
    $bytes = [System.Text.UTF8Encoding]::new($false).GetBytes(($record | ConvertTo-Json -Depth 4) + "`n")
    $stream = [System.IO.File]::Open($file, 'CreateNew', 'Write', 'None')
    try { $stream.Write($bytes) } finally { $stream.Dispose() }
    "PROJECT=$Project RESULT=RECORDED COMMIT=$($facts.commit) TREE=$($facts.tree)"
    "RECORD=$file SHA256=$((Get-BytesDigest $bytes).Substring(7))"
}

# --- Compare -----------------------------------------------------------------

function Read-Record {
    if (-not (Test-Path -LiteralPath $RecordFile -PathType Leaf)) { throw "no record: $RecordFile" }
    try { $record = Get-Content -LiteralPath $RecordFile -Raw | ConvertFrom-Json -AsHashtable } catch {
        throw "the record is not readable JSON: $RecordFile"
    }
    if ($record -isnot [System.Collections.IDictionary]) { throw 'the record is incomplete' }
    foreach ($name in 'schema', 'table_version', 'helper_sha256', 'project', 'procedure_path', 'commit', 'tree',
        'lock_sha256', 'toolchain', 'target', 'identities') {
        if (-not $record.Contains($name) -or -not $record[$name]) { throw "the record is incomplete: no $name" }
    }
    if ($record['schema'] -cne $RECORD_SCHEMA) { throw "the record has schema $($record['schema'])" }
    if ($record['project'] -cne $Project) { throw "the record is of project $($record['project'])" }
    if ("$($record['table_version'])" -cne "$TABLE_VERSION") {
        throw "the record was made with table version $($record['table_version']), this is $TABLE_VERSION"
    }
    if ($record['helper_sha256'] -cne $helperDigest) {
        throw "the record was made by another helper ($($record['helper_sha256']), this is $helperDigest)"
    }
    if ($record['identities'] -isnot [System.Collections.IDictionary]) { throw 'the record is incomplete: identities' }
    $record
}

# HEAD, the resolved index and the checkout's state. Everything that makes the
# checkout differ from the candidate is an error.
function Get-CheckoutState($Row, [string[]]$Bound) {
    if (Read-GitPaths @('ls-files', '--unmerged', '-z')) { throw 'the index has unresolved entries' }
    foreach ($entry in Read-GitPaths @('status', '--porcelain=v1', '-z', '--untracked-files=all', '--no-renames')) {
        if (-not $Staged -or $entry[1] -cne ' ') {
            throw "the checkout is not clean: $($entry.Substring(0, 2)) $($entry.Substring(3))"
        }
    }
    # Flags that make Git report an edited file as clean.
    foreach ($entry in Read-GitPaths @('ls-files', '-v', '-z')) {
        if ($entry[0] -cne 'H' -and (Test-InputPath $entry.Substring(2) $Bound)) {
            throw "Git does not check this input (flag $($entry[0])): $($entry.Substring(2))"
        }
    }
    # An ignored file is invisible above, but Cargo or a test would use it.
    $hidden = Read-GitPaths (@('ls-files', '--others', '--ignored', '--exclude-standard', '-z', '--') +
        $Bound + ":(exclude)$($Row.Root)target")
    if ($hidden) { throw "an ignored file lies among the inputs: $(@($hidden)[0])" }
    [pscustomobject]@{
        Head  = (Read-GitText @('rev-parse', '--verify', 'HEAD^{commit}')).Trim()
        Index = Get-BytesDigest (Read-GitBytes @('ls-files', '--stage', '-z'))
    }
}

function Compare-Inputs($Row) {
    if ([bool]$Candidate -eq [bool]$Staged) { throw 'Compare needs either -Candidate or -Staged' }
    if ($Commit -or $Procedure) { throw '-Commit and -Procedure belong to Record' }
    $record = Read-Record
    $proven = $record['commit']
    $facts = Get-CommitFacts $Row $proven
    foreach ($name in $facts.Keys) {
        if ($record[$name] -cne $facts[$name]) { throw "the record and commit $proven differ in $name" }
    }

    $bound = @(Get-Inputs $Row | ForEach-Object { $_.Path }) + @(Get-LookedUp $Row)
    $before = Get-CheckoutState $Row $bound
    $paths = @(if ($Staged) {
        Read-GitPaths @('diff', '--cached', '--name-only', '-z', '--no-renames', $proven, '--')
    } else {
        if ($Candidate -cnotmatch '^[0-9a-f]{40}$') { throw "not a full commit id: '$Candidate'" }
        if ($before.Head -cne $Candidate) { throw "the candidate is not checked out here (HEAD $($before.Head))" }
        Read-GitPaths @('diff-tree', '-r', '--name-only', '-z', '--no-renames', $proven, $Candidate, '--')
    })
    $changed = @($paths | Where-Object { Test-InputPath $_ $bound })

    $known = $record['identities']
    $now = Get-Identities $Row $record['toolchain'] $record['target'] $record['procedure_path']
    if (Compare-Object @($known.Keys) @($now.Keys)) { throw 'the record is incomplete: its identities are not those of the table' }
    foreach ($name in $now.Keys) {
        if ($known[$name] -isnot [string]) { throw "the record is incomplete: identity $name" }
    }
    $drift = @($now.Keys | Where-Object { $known[$_] -cne $now[$_] })

    $after = Get-CheckoutState $Row $bound
    if ($after.Head -cne $before.Head -or $after.Index -cne $before.Index) { throw 'the checkout changed during the comparison' }

    "PROVEN=$proven TREE=$($record['tree']) RECORDED=$($record['recorded_utc'])Z"
    if ($Staged) { "CANDIDATE=INDEX HEAD=$($after.Head) INDEX_LISTING=$($after.Index)" } else { "CANDIDATE=$Candidate" }
    "DELTA=$($paths.Count) INPUT_PATHS=$($changed.Count) IDENTITIES=$($now.Count) DIFFERENT=$($drift.Count)"
    foreach ($path in $changed) { "PATH=$path" }
    foreach ($name in $drift) { "IDENTITY=$name RECORDED=[$($known[$name])] FOUND=[$($now[$name])]" }
    $script:Verdict = if ($changed.Count -or $drift.Count) { 'CHANGED' } else { 'UNCHANGED' }
    "PROJECT=$Project RESULT=$script:Verdict"
}

# --- Run ---------------------------------------------------------------------

$script:Verdict = 'RECORDED'
try {
    $row = $TABLE[$Project]
    if (-not $row.Landed) { throw "$Project has not landed: the table has no inputs for it" }
    if (-not $RecordFile) { throw 'no -RecordFile' }
    foreach ($name in $GIT_REDIRECTS) {
        if (Test-Path -LiteralPath "Env:$name") { throw "$name is set: Git would read another repository or index" }
    }
    if ((Read-GitText @('rev-parse', '--show-prefix')).Trim()) { throw "$ROOT is not the top of a checkout" }
    $helperDigest = Get-FileDigest $PSCommandPath
    "HELPER=$helperDigest TABLE_VERSION=$TABLE_VERSION"
    if ($Action -eq 'Record') { Write-Record $row } else { Compare-Inputs $row }
} catch {
    $result = if ($Action -eq 'Compare') { 'UNKNOWN' } else { 'REFUSED' }
    "PROJECT=$Project RESULT=$result REASON=$($_.Exception.Message)"
    exit 2
}
exit $(if ($script:Verdict -ceq 'CHANGED') { 3 } else { 0 })
