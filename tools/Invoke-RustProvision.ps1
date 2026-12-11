<#
.SYNOPSIS
    Verifies and provisions the pinned Rust toolchain and cargo tools of this host.

.DESCRIPTION
    The pins live in <RepoRoot>\tools\rust\tool-pins.toml, their single owner:
    toolchain version, target, profile and components, and per cargo tool its
    crates.io version, features, binaries and .crate checksum.

    Verify is read-only everywhere: it reads files, the registry and Cargo's
    own install record, and runs only version queries (rustup --version with
    RUSTUP_AUTO_INSTALL=0, the toolchain's rustc.exe addressed inside its
    directory, each installed tool's --version, vswhere). It never runs
    `cargo install --list`, which writes Cargo's install record.

    Provision refuses without -PlAuthorized. With it, it installs exactly the
    pinned toolchain and components through rustup and each missing or
    differing tool through `cargo +<toolchain> install <crate>@<version>`,
    refusing a crate whose checksum differs from the pin, then runs the full
    Verify. -Plan prints the commands Provision would run and executes none.
    No retry, rollback, update beyond the pins or fallback version.
    Behaviour, refusals and limits: tools/rust/FACT_SHEET.md.

.PARAMETER RepoRoot
    Absolute path of the repository whose tools\rust\tool-pins.toml is read.
    Nothing is written into it.

.PARAMETER Action
    Verify or Provision. Required.

.PARAMETER Plan
    With -Action Provision: print the commands and downloads Provision would
    run against the current state, run none of them. Needs no -PlAuthorized.

.PARAMETER PlAuthorized
    With -Action Provision: the explicit PL authorization to install.

.NOTES
    Output: PINS=<file> SHA256=<hex>, HOMES=..., then one line per item,
        ITEM=<item> RESULT=<PASS|BLOCKED> PATH=<path> FOUND=<value>
        EXPECTED=<value> OWNER=<owner> REASON=<text>
    (Plan adds PLAN=<n> lines; Provision adds STEP= and CRATE= lines), then
    RESULT=<PASS|BLOCKED|PLAN> and EXIT_CODE=<n>.

    Exit codes: 0 when every item passes (Plan: when a plan could be made);
    2 when any item is BLOCKED or the invocation is refused. PowerShell itself
    exits 1 when the parameters do not bind.
#>

#Requires -Version 7.4

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$RepoRoot,
    [Parameter(Mandatory = $true)][ValidateSet('Provision', 'Verify')][string]$Action,
    [switch]$Plan,
    [switch]$PlAuthorized
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$EXIT_OK = 0
$EXIT_REFUSED = 2
$PINS_RELATIVE = 'tools\rust\tool-pins.toml'
# Key of the pairs before the first [table]; a header can never produce it.
$ROOT_TABLE = ' root'
$USER_AGENT = 'os-organism-rust-provisioner/1'
$NETWORK_PAUSE_SECONDS = 1
$CRATES_IO_SOURCES = @('registry+https://github.com/rust-lang/crates.io-index', 'sparse+https://index.crates.io/')
$VC_TOOLS_COMPONENT = 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64'
# Files each known component must place in the toolchain; {target} is the pinned target.
$COMPONENT_FILES = @{
    'rustfmt'    = @('bin\rustfmt.exe', 'bin\cargo-fmt.exe')
    'clippy'     = @('bin\cargo-clippy.exe', 'bin\clippy-driver.exe')
    'llvm-tools' = @('lib\rustlib\{target}\bin\llvm-profdata.exe', 'lib\rustlib\{target}\bin\llvm-cov.exe')
}
# Variables that would redirect a child to another toolchain, install root,
# compiler or target; children get none of them, and both homes explicitly.
$SCRUBBED_VARIABLES = @('RUSTUP_TOOLCHAIN', 'CARGO_INSTALL_ROOT', 'RUSTC', 'RUSTC_WRAPPER',
    'CARGO_BUILD_RUSTC', 'CARGO_BUILD_RUSTC_WRAPPER', 'CARGO_BUILD_TARGET')

# --------------------------------------------------------------------------- #
# Basics
# --------------------------------------------------------------------------- #

function Stop-Refused([string]$Message) { throw [System.InvalidOperationException]::new($Message) }

function Get-Sha256Hex([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Format-Field([string]$Value) {
    if ([string]::IsNullOrEmpty($Value)) { return '-' }
    return ($Value -replace '[\r\n]+', ' ').Trim()
}

function Test-ReparsePoint([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    return [bool]($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint)
}

function Resolve-Home([string]$Variable, [string]$Default) {
    $value = [Environment]::GetEnvironmentVariable($Variable, 'Process')
    if ([string]::IsNullOrWhiteSpace($value)) { return $Default }
    if (-not [System.IO.Path]::IsPathRooted($value)) { Stop-Refused "$Variable must be absolute: $value" }
    return [System.IO.Path]::GetFullPath($value).TrimEnd('\')
}

function Get-ChildEnvironment {
    $environment = @{ RUSTUP_AUTO_INSTALL = '0'; CARGO_HOME = $script:CargoHome; RUSTUP_HOME = $script:RustupHome }
    foreach ($name in $SCRUBBED_VARIABLES) { $environment[$name] = $null }
    return $environment
}

function Set-ProcessVariable([string]$Name, $Value) {
    <# $null removes the variable. PowerShell binds a bare $null to a .NET string
       parameter as '', and SetEnvironmentVariable(name, '') leaves the name
       present and empty in every child (cargo reads an empty
       CARGO_BUILD_TARGET as build.target = "" and fails with "target was
       empty"); [NullString]::Value passes a real null. #>
    $text = if ($null -eq $Value) { [NullString]::Value } else { [string]$Value }
    [Environment]::SetEnvironmentVariable($Name, $text, 'Process')
}

function Assert-ProcessEnvironment([hashtable]$Environment) {
    <# Every name is exactly as the child must see it: absent for $null. #>
    foreach ($name in $Environment.Keys) {
        $actual = [Environment]::GetEnvironmentVariable($name, 'Process')
        if ($null -eq $Environment[$name]) {
            if ($null -ne $actual) { Stop-Refused "child environment: $name is present ('$actual'), must be absent" }
        } elseif ($actual -cne $Environment[$name]) {
            Stop-Refused "child environment: $name is '$actual', must be '$($Environment[$name])'"
        }
    }
}

function Invoke-Child([string]$Exe, [string[]]$Arguments, [switch]$Stream) {
    <# Runs one child in a directory that names no toolchain override, with the
       child environment set process-locally, checked before the start and
       restored afterwards (an absent name is restored as absent). #>
    $environment = Get-ChildEnvironment
    $saved = @{}
    foreach ($name in $environment.Keys) {
        $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
        Set-ProcessVariable $name $environment[$name]
    }
    $output = [System.Collections.Generic.List[string]]::new()
    $code = $null
    Push-Location -LiteralPath ([Environment]::SystemDirectory)
    try {
        Assert-ProcessEnvironment $environment
        & $Exe @Arguments 2>&1 | ForEach-Object {
            $line = "$_"
            $output.Add($line)
            if ($Stream) { Write-Output "  | $line" }
        }
        $code = $LASTEXITCODE
    } catch {
        $output.Add($_.Exception.Message)
        if ($Stream) { Write-Output "  | $($_.Exception.Message)" }
        $code = -1
    } finally {
        Pop-Location
        foreach ($name in $saved.Keys) { Set-ProcessVariable $name $saved[$name] }
    }
    $script:LastChild = [pscustomobject]@{ Code = $code; Output = @($output) }
}

function Find-Line($Child, [string]$Pattern) {
    <# The first output line matching $Pattern (stdout and stderr arrive merged), else the first line. #>
    $lines = @($Child.Output | ForEach-Object { "$_".Trim() } | Where-Object { $_ })
    $hit = @($lines | Where-Object { $_ -match $Pattern }) | Select-Object -First 1
    if ($null -ne $hit) { return $hit }
    return "$(@($lines) | Select-Object -First 1)"
}

function ConvertTo-StringList($Value) {
    return @(@($Value) | Where-Object { $null -ne $_ } | ForEach-Object { "$_" })
}

# --------------------------------------------------------------------------- #
# Pins
# --------------------------------------------------------------------------- #

function ConvertFrom-PinValue([string]$Text, [int]$Number) {
    if ($Text -match '^"([^"\\]*)"$') { return $Matches[1] }
    if ($Text -ceq 'true') { return $true }
    if ($Text -ceq 'false') { return $false }
    if ($Text -match '^[0-9]+$') { return [int]$Text }
    if ($Text -match '^\[\s*("[^"\\]*"\s*(,\s*"[^"\\]*"\s*)*,?\s*)?\]$') {
        return , @([regex]::Matches($Text, '"([^"\\]*)"') | ForEach-Object { $_.Groups[1].Value })
    }
    Stop-Refused "tool-pins.toml line ${Number}: unsupported value: $Text"
}

function Read-PinTables([string]$Path) {
    <# The closed TOML subset of tool-pins.toml: [table] headers and one-line
       key = value pairs. Returns the root pairs under $ROOT_TABLE and each table. #>
    $tables = [ordered]@{ $ROOT_TABLE = [ordered]@{} }
    $current = $tables[$ROOT_TABLE]
    $number = 0
    foreach ($raw in [System.IO.File]::ReadAllLines($Path)) {
        $number++
        $line = $raw.Trim()
        if ($line -eq '' -or $line.StartsWith('#')) { continue }
        if ($line -match '^\[([A-Za-z0-9_.-]+)\]$') {
            $name = $Matches[1]
            if ($tables.Contains($name)) { Stop-Refused "tool-pins.toml line ${number}: table [$name] repeated" }
            $current = [ordered]@{}
            $tables[$name] = $current
            continue
        }
        if ($line -notmatch '^([A-Za-z0-9_-]+)\s*=\s*(.+)$') { Stop-Refused "tool-pins.toml line ${number}: not a key = value line" }
        $key = $Matches[1]
        $text = $Matches[2].Trim()
        if ($current.Contains($key)) { Stop-Refused "tool-pins.toml line ${number}: key $key repeated" }
        $current[$key] = ConvertFrom-PinValue $text $number
    }
    return $tables
}

function Assert-Keys([string]$What, $Table, [string[]]$Keys) {
    $have = @($Table.Keys | Sort-Object)
    $want = @($Keys | Sort-Object)
    if (($have -join ',') -cne ($want -join ',')) {
        Stop-Refused "tool-pins.toml [$What] has keys $($have -join ','); expected exactly $($want -join ',')"
    }
}

function Assert-Text([string]$What, $Value, [string]$Pattern) {
    if ($Value -isnot [string] -or $Value -cnotmatch $Pattern) { Stop-Refused "tool-pins.toml ${What}: '$Value' does not match $Pattern" }
}

function Assert-List([string]$What, $Value, [string]$Pattern, [switch]$AllowEmpty) {
    if ($Value -isnot [array]) { Stop-Refused "tool-pins.toml ${What}: not an array of strings" }
    if (-not $AllowEmpty -and $Value.Count -eq 0) { Stop-Refused "tool-pins.toml ${What}: empty" }
    foreach ($item in $Value) { Assert-Text $What $item $Pattern }
}

function Read-Pins([string]$Path) {
    $tables = Read-PinTables $Path
    Assert-Keys 'root' $tables[$ROOT_TABLE] @('schema')
    if ($tables[$ROOT_TABLE]['schema'] -isnot [int] -or $tables[$ROOT_TABLE]['schema'] -ne 1) { Stop-Refused 'tool-pins.toml schema must be 1' }
    if (-not $tables.Contains('toolchain')) { Stop-Refused 'tool-pins.toml has no [toolchain]' }
    $chain = $tables['toolchain']
    Assert-Keys 'toolchain' $chain @('version', 'target', 'profile', 'components')
    Assert-Text 'toolchain.version' $chain['version'] '^[0-9]+\.[0-9]+\.[0-9]+$'
    Assert-Text 'toolchain.target' $chain['target'] '^[a-z0-9_]+(-[a-z0-9_]+){2,3}$'
    Assert-Text 'toolchain.profile' $chain['profile'] '^(minimal|default|complete)$'
    Assert-List 'toolchain.components' $chain['components'] '^[a-z][a-z0-9-]*$'
    $tools = [System.Collections.Generic.List[object]]::new()
    foreach ($name in $tables.Keys) {
        if ($name -in @($ROOT_TABLE, 'toolchain')) { continue }
        if ($name -cnotmatch '^tool\.([a-z0-9][a-z0-9_-]*)$') { Stop-Refused "tool-pins.toml: unknown table [$name]" }
        $crate = $Matches[1]
        $table = $tables[$name]
        Assert-Keys $name $table @('version', 'default_features', 'features', 'bins', 'checksum')
        Assert-Text "$name.version" $table['version'] '^[0-9]+\.[0-9]+\.[0-9]+$'
        if ($table['default_features'] -isnot [bool]) { Stop-Refused "tool-pins.toml $name.default_features: not true/false" }
        Assert-List "$name.features" $table['features'] '^[A-Za-z0-9_/-]+$' -AllowEmpty
        Assert-List "$name.bins" $table['bins'] '^[A-Za-z0-9_-]+$'
        Assert-Text "$name.checksum" $table['checksum'] '^[0-9a-f]{64}$'
        $tools.Add([pscustomobject]@{
            Crate           = $crate
            Version         = $table['version']
            DefaultFeatures = $table['default_features']
            Features        = @($table['features'])
            Bins            = @($table['bins'])
            Checksum        = $table['checksum']
        })
    }
    if ($tools.Count -eq 0) { Stop-Refused 'tool-pins.toml pins no [tool.<crate>]' }
    return [pscustomobject]@{
        Version    = $chain['version']
        Target     = $chain['target']
        Profile    = $chain['profile']
        Components = @($chain['components'])
        Toolchain  = "$($chain['version'])-$($chain['target'])"
        Tools      = @($tools)
    }
}

# --------------------------------------------------------------------------- #
# Observation (read-only)
# --------------------------------------------------------------------------- #

function New-Row([string]$Item, [string]$Path, [string]$Expected) {
    return [pscustomobject]@{
        Item = $Item; Result = 'BLOCKED'; Path = $Path; Found = ''; Expected = $Expected
        Owner = ''; Reason = ''; State = 'missing'
    }
}

function Set-Pass($Row, [string]$Reason) {
    $Row.Result = 'PASS'
    $Row.State = 'ok'
    $Row.Reason = $Reason
}

function Set-Blocked($Row, [string]$State, [string]$Reason) {
    $Row.Result = 'BLOCKED'
    $Row.State = $State
    $Row.Reason = $Reason
}

function Test-Rustup {
    $exe = Join-Path $script:CargoHome 'bin\rustup.exe'
    $row = New-Row 'rustup' $exe 'present'
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
        Set-Blocked $row 'prerequisite' 'rustup missing; install it from https://rustup.rs (not done by this script)'
        return $row
    }
    $settings = Join-Path $script:RustupHome 'settings.toml'
    $row.Owner = if (Test-Path -LiteralPath $settings -PathType Leaf) { "rustup self-install ($settings)" } else { 'rustup self-install (no settings.toml yet)' }
    Invoke-Child $exe @('--version')
    $first = Find-Line $script:LastChild '^rustup \S+'
    if ($script:LastChild.Code -ne 0 -or $first -notmatch '^rustup (\S+)') {
        Set-Blocked $row 'prerequisite' "rustup --version failed (exit $($script:LastChild.Code)): $first"
        return $row
    }
    $row.Found = $Matches[1]
    Set-Pass $row 'rustup answers'
    return $row
}

function Read-ManifestFacts([string]$Path) {
    <# [renames.<name>] to = ... and [pkg.<name>] version = ... of a channel manifest. #>
    $renames = @{}
    $versions = @{}
    $kind = $null
    $name = $null
    foreach ($line in [System.IO.File]::ReadLines($Path)) {
        if ($line.StartsWith('[')) {
            $kind = $null
            if ($line -match '^\[(renames|pkg)\.([A-Za-z0-9_-]+)\]$') { $kind = $Matches[1]; $name = $Matches[2] }
            continue
        }
        if ($kind -eq 'renames' -and $line -match '^to = "([^"]*)"$') { $renames[$name] = $Matches[1] }
        if ($kind -eq 'pkg' -and $line -match '^version = "([^"]*)"$') { $versions[$name] = $Matches[1] }
    }
    return [pscustomobject]@{ Renames = $renames; Versions = $versions }
}

function Get-ToolchainFacts($Pins) {
    $dir = Join-Path $script:RustupHome "toolchains\$($Pins.Toolchain)"
    $facts = [pscustomobject]@{ Dir = $dir; Present = $false; Installed = @(); Manifest = $null }
    if (-not (Test-Path -LiteralPath $dir -PathType Container)) { return $facts }
    $facts.Present = $true
    $components = Join-Path $dir 'lib\rustlib\components'
    if (Test-Path -LiteralPath $components -PathType Leaf) {
        $facts.Installed = @([System.IO.File]::ReadAllLines($components) | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    }
    $manifest = Join-Path $dir 'lib\rustlib\multirust-channel-manifest.toml'
    if (Test-Path -LiteralPath $manifest -PathType Leaf) { $facts.Manifest = Read-ManifestFacts $manifest }
    return $facts
}

function Test-Toolchain($Pins, $Facts) {
    $rustc = Join-Path $Facts.Dir 'bin\rustc.exe'
    $row = New-Row "toolchain:$($Pins.Toolchain)" $Facts.Dir $Pins.Version
    if (-not $Facts.Present) {
        Set-Blocked $row 'missing' "toolchain $($Pins.Toolchain) not installed"
        return $row
    }
    if (Test-ReparsePoint $Facts.Dir) {
        Set-Blocked $row 'foreign' 'toolchain directory is a reparse point (a linked custom toolchain), not a rustup install'
        return $row
    }
    $config = Join-Path $Facts.Dir 'lib\rustlib\multirust-config.toml'
    if (-not (Test-Path -LiteralPath $config -PathType Leaf)) {
        Set-Blocked $row 'foreign' "no $config; the directory was not installed by rustup"
        return $row
    }
    $row.Owner = 'rustup (multirust-config.toml)'
    if (-not (Test-Path -LiteralPath $rustc -PathType Leaf)) {
        Set-Blocked $row 'foreign' "rustc.exe missing: $rustc"
        return $row
    }
    Invoke-Child $rustc @('--version')
    $first = Find-Line $script:LastChild '^rustc \S+'
    if ($script:LastChild.Code -ne 0 -or $first -notmatch '^rustc (\S+)') {
        Set-Blocked $row 'foreign' "rustc --version failed (exit $($script:LastChild.Code)): $first"
        return $row
    }
    $row.Found = $Matches[1]
    if ($row.Found -cne $Pins.Version) {
        Set-Blocked $row 'foreign' "rustc reports $($row.Found), pin $($Pins.Version)"
        return $row
    }
    Set-Pass $row $first
    return $row
}

function Test-Target($Pins, $Facts) {
    $lib = Join-Path $Facts.Dir "lib\rustlib\$($Pins.Target)\lib"
    $row = New-Row "target:$($Pins.Target)" $lib "rust-std-$($Pins.Target)"
    if (-not $Facts.Present) { Set-Blocked $row 'missing' "toolchain $($Pins.Toolchain) not installed"; return $row }
    $row.Owner = 'rustup (lib\rustlib\components)'
    if ("rust-std-$($Pins.Target)" -notin $Facts.Installed) { Set-Blocked $row 'missing' 'rust-std not listed in lib\rustlib\components'; return $row }
    if (-not (Test-Path -LiteralPath $lib -PathType Container)) { Set-Blocked $row 'foreign' 'listed as installed, but its lib directory is missing'; return $row }
    $row.Found = "rust-std-$($Pins.Target)"
    Set-Pass $row 'listed and present'
    return $row
}

function Test-Component($Pins, $Facts, [string]$Component) {
    $row = New-Row "component:$Component" $Facts.Dir "listed in toolchain $($Pins.Version)"
    if (-not $Facts.Present) { Set-Blocked $row 'missing' "toolchain $($Pins.Toolchain) not installed"; return $row }
    $row.Owner = 'rustup (lib\rustlib\components)'
    $package = $Component
    if ($null -ne $Facts.Manifest -and $Facts.Manifest.Renames.ContainsKey($Component)) { $package = $Facts.Manifest.Renames[$Component] }
    $entry = @("$Component-$($Pins.Target)", "$package-$($Pins.Target)") | Where-Object { $_ -in $Facts.Installed } | Select-Object -First 1
    if (-not $entry) { Set-Blocked $row 'missing' "not listed in lib\rustlib\components (as $Component or $package)"; return $row }
    $files = @()
    if ($COMPONENT_FILES.ContainsKey($Component)) {
        $files = @($COMPONENT_FILES[$Component] | ForEach-Object { Join-Path $Facts.Dir ($_.Replace('{target}', $Pins.Target)) })
    }
    if ($files.Count -gt 0) { $row.Path = $files[0] }
    $missing = @($files | Where-Object { -not (Test-Path -LiteralPath $_ -PathType Leaf) })
    if ($missing.Count -gt 0) { Set-Blocked $row 'foreign' "listed as $entry, but files are missing: $($missing -join ', ')"; return $row }
    $row.Found = if ($null -ne $Facts.Manifest -and $Facts.Manifest.Versions.ContainsKey($package)) { $Facts.Manifest.Versions[$package] } else { $entry }
    Set-Pass $row "listed as $entry"
    return $row
}

function Read-InstallRecords {
    <# Cargo's own install record, .crates2.json, read as a file. #>
    $file = Join-Path $script:CargoHome '.crates2.json'
    $records = [pscustomobject]@{ File = $file; Present = $false; Problem = ''; Installs = @{} }
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { return $records }
    $records.Present = $true
    try {
        $json = [System.IO.File]::ReadAllText($file) | ConvertFrom-Json -AsHashtable
        foreach ($key in $json['installs'].Keys) {
            if ($key -notmatch '^(\S+) (\S+) \((.+)\)$') { continue }
            $crate = $Matches[1]
            if (-not $records.Installs.ContainsKey($crate)) { $records.Installs[$crate] = [System.Collections.Generic.List[object]]::new() }
            $records.Installs[$crate].Add([pscustomobject]@{ Version = $Matches[2]; Source = $Matches[3]; Info = $json['installs'][$key] })
        }
    } catch {
        $records.Problem = "unreadable install record ${file}: $($_.Exception.Message)"
    }
    return $records
}

function Get-VersionArguments([string]$Bin) {
    # A cargo-<x> subcommand binary is called by cargo as `cargo-<x> <x> ...`.
    if ($Bin.StartsWith('cargo-')) { return @($Bin.Substring(6), '--version') }
    return @('--version')
}

function Test-Tool($Pins, $Tool, $Records) {
    $binDir = Join-Path $script:CargoHome 'bin'
    $paths = @($Tool.Bins | ForEach-Object { Join-Path $binDir "$_.exe" })
    $row = New-Row "tool:$($Tool.Crate)" $paths[0] $Tool.Version
    $row | Add-Member -NotePropertyName Tool -NotePropertyValue $Tool
    if ($Records.Problem) { Set-Blocked $row 'foreign' $Records.Problem; return $row }
    $present = @($paths | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf })
    $installs = @(if ($Records.Installs.ContainsKey($Tool.Crate)) { $Records.Installs[$Tool.Crate] })
    if ($installs.Count -eq 0) {
        if ($present.Count -gt 0) { Set-Blocked $row 'foreign' "binary present without a Cargo install record ($($Records.File)): $($present -join ', ')" }
        else { Set-Blocked $row 'missing' 'not installed' }
        return $row
    }
    if ($installs.Count -gt 1) { Set-Blocked $row 'foreign' "several install records: $(($installs | ForEach-Object { "$($_.Version) ($($_.Source))" }) -join '; ')"; return $row }
    $record = $installs[0]
    $info = $record.Info
    $row.Found = $record.Version
    $row.Owner = "cargo install ($($record.Source); .crates2.json)"
    if ($record.Source -notin $CRATES_IO_SOURCES) { Set-Blocked $row 'foreign' "installed from $($record.Source), not crates.io"; return $row }
    if ($record.Version -cne $Tool.Version) { Set-Blocked $row 'differs' "installed $($record.Version), pin $($Tool.Version)"; return $row }
    $features = @(ConvertTo-StringList $info['features'] | Sort-Object)
    $wantFeatures = @($Tool.Features | Sort-Object)
    $noDefault = [bool]$info['no_default_features']
    if (($features -join ',') -cne ($wantFeatures -join ',') -or $noDefault -ne (-not $Tool.DefaultFeatures) -or [bool]$info['all_features']) {
        Set-Blocked $row 'differs' ("built with features [{0}] no_default_features={1} all_features={2}; pin [{3}] no_default_features={4}" -f
            ($features -join ','), $noDefault, [bool]$info['all_features'], ($wantFeatures -join ','), (-not $Tool.DefaultFeatures))
        return $row
    }
    $rustc = "$(@("$($info['rustc'])" -split "`n")[0])".Trim()
    if ($rustc -notmatch "^rustc $([regex]::Escape($Pins.Version)) ") { Set-Blocked $row 'differs' "built with '$rustc', pin rustc $($Pins.Version)"; return $row }
    $bins = @(ConvertTo-StringList $info['bins'] | Sort-Object)
    $wantBins = @($Tool.Bins | ForEach-Object { "$_.exe" } | Sort-Object)
    if (($bins -join ',') -cne ($wantBins -join ',')) { Set-Blocked $row 'differs' "record lists bins [$($bins -join ',')], pin [$($wantBins -join ',')]"; return $row }
    $missing = @($paths | Where-Object { $_ -notin $present })
    if ($missing.Count -gt 0) { Set-Blocked $row 'differs' "recorded binaries missing: $($missing -join ', ')"; return $row }
    $pattern = "(?<![0-9.])$([regex]::Escape($Tool.Version))(?![0-9.])"
    foreach ($index in 0..($paths.Count - 1)) {
        Invoke-Child $paths[$index] (Get-VersionArguments $Tool.Bins[$index])
        $first = Find-Line $script:LastChild $pattern
        if ($script:LastChild.Code -ne 0 -or $first -notmatch $pattern) {
            Set-Blocked $row 'foreign' "$($paths[$index]) --version answers '$first' (exit $($script:LastChild.Code)), record says $($Tool.Version)"
            return $row
        }
    }
    Set-Pass $row "recorded, built with $rustc, answers $($Tool.Version)"
    return $row
}

function Get-VisualStudio {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    $facts = [pscustomobject]@{ Vswhere = $vswhere; Problem = ''; Owner = ''; Toolset = ''; ToolsetDir = '' }
    if (-not (Test-Path -LiteralPath $vswhere -PathType Leaf)) {
        $facts.Problem = "vswhere missing ($vswhere): no Visual Studio Installer; install MSVC Build Tools with the x64 toolset (not done by this script)"
        return $facts
    }
    Invoke-Child $vswhere @('-latest', '-products', '*', '-requires', $VC_TOOLS_COMPONENT, '-format', 'json', '-utf8')
    $instances = @()
    try { $instances = @(($script:LastChild.Output -join "`n") | ConvertFrom-Json) } catch { $instances = @() }
    if ($script:LastChild.Code -ne 0 -or $instances.Count -eq 0) {
        $facts.Problem = "no Visual Studio instance with $VC_TOOLS_COMPONENT; install MSVC Build Tools with the x64 toolset (not done by this script)"
        return $facts
    }
    $instance = $instances[0]
    $facts.Owner = "Visual Studio Installer: $($instance.displayName) $($instance.installationVersion)"
    $default = Join-Path $instance.installationPath 'VC\Auxiliary\Build\Microsoft.VCToolsVersion.default.txt'
    if (-not (Test-Path -LiteralPath $default -PathType Leaf)) { $facts.Problem = "no default MSVC toolset: $default missing"; return $facts }
    $facts.Toolset = "$([System.IO.File]::ReadAllText($default))".Trim()
    $facts.ToolsetDir = Join-Path $instance.installationPath "VC\Tools\MSVC\$($facts.Toolset)"
    return $facts
}

function Test-MsvcTool($VisualStudio, [string]$Name) {
    $path = if ($VisualStudio.ToolsetDir) { Join-Path $VisualStudio.ToolsetDir "bin\Hostx64\x64\$Name.exe" } else { $VisualStudio.Vswhere }
    $row = New-Row "msvc:$Name" $path 'x64 host and target'
    $row.Owner = $VisualStudio.Owner
    if ($VisualStudio.Problem) { Set-Blocked $row 'prerequisite' $VisualStudio.Problem; return $row }
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        Set-Blocked $row 'prerequisite' "$Name.exe missing in toolset $($VisualStudio.Toolset); add the x64 MSVC toolset (not done by this script)"
        return $row
    }
    $row.Found = "$([System.Diagnostics.FileVersionInfo]::GetVersionInfo($path).ProductVersion) (toolset $($VisualStudio.Toolset))"
    Set-Pass $row 'present'
    return $row
}

function Test-WindowsSdk {
    $row = New-Row 'sdk:windows' 'HKLM:\SOFTWARE\Microsoft\Windows Kits\Installed Roots' 'Windows 10/11 SDK with um and ucrt x64 libraries'
    $roots = Get-ItemProperty -LiteralPath 'HKLM:\SOFTWARE\Microsoft\Windows Kits\Installed Roots' -ErrorAction SilentlyContinue
    $kits = if ($null -ne $roots -and $roots.PSObject.Properties['KitsRoot10']) { "$($roots.KitsRoot10)" } else { '' }
    if (-not $kits -or -not (Test-Path -LiteralPath (Join-Path $kits 'Lib') -PathType Container)) {
        Set-Blocked $row 'prerequisite' 'no Windows 10/11 SDK (KitsRoot10); install it with the MSVC Build Tools (not done by this script)'
        return $row
    }
    $row.Owner = "Windows Kits (KitsRoot10 $kits)"
    $usable = @(Get-ChildItem -LiteralPath (Join-Path $kits 'Lib') -Directory | Where-Object {
            $_.Name -match '^10\.[0-9.]+$' -and
            (Test-Path -LiteralPath (Join-Path $_.FullName 'um\x64\kernel32.lib') -PathType Leaf) -and
            (Test-Path -LiteralPath (Join-Path $_.FullName 'ucrt\x64\ucrt.lib') -PathType Leaf)
        } | Sort-Object { [version]$_.Name } -Descending)
    if ($usable.Count -eq 0) { Set-Blocked $row 'prerequisite' "no SDK version under $(Join-Path $kits 'Lib') has um\x64\kernel32.lib and ucrt\x64\ucrt.lib"; return $row }
    $row.Path = $usable[0].FullName
    $row.Found = $usable[0].Name
    Set-Pass $row 'um and ucrt x64 libraries present'
    return $row
}

function Get-State($Pins) {
    $facts = Get-ToolchainFacts $Pins
    $records = Read-InstallRecords
    $visualStudio = Get-VisualStudio
    $rows = [System.Collections.Generic.List[object]]::new()
    $rows.Add((Test-Rustup))
    $rows.Add((Test-Toolchain $Pins $facts))
    $rows.Add((Test-Target $Pins $facts))
    foreach ($component in $Pins.Components) { $rows.Add((Test-Component $Pins $facts $component)) }
    foreach ($tool in $Pins.Tools) { $rows.Add((Test-Tool $Pins $tool $records)) }
    $rows.Add((Test-MsvcTool $visualStudio 'cl'))
    $rows.Add((Test-MsvcTool $visualStudio 'link'))
    $rows.Add((Test-WindowsSdk))
    return , @($rows)
}

function Write-Rows($Rows) {
    foreach ($row in $Rows) {
        Write-Output ('ITEM={0} RESULT={1} PATH={2} FOUND={3} EXPECTED={4} OWNER={5} REASON={6}' -f
            $row.Item, $row.Result, (Format-Field $row.Path), (Format-Field $row.Found), (Format-Field $row.Expected),
            (Format-Field $row.Owner), (Format-Field $row.Reason))
    }
}

# --------------------------------------------------------------------------- #
# Plan
# --------------------------------------------------------------------------- #

function Assert-CargoConfig {
    <# A Cargo config in CARGO_HOME that replaces the crates.io source or sets
       the install root would build or place something other than the pins. #>
    foreach ($name in @('config.toml', 'config')) {
        $file = Join-Path $script:CargoHome $name
        if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { continue }
        $text = [System.IO.File]::ReadAllText($file)
        if ($text -match '(?m)^\s*\[(source|install)[\].]|replace-with|^\s*install\.root|^\s*source\.') {
            Stop-Refused "$file replaces a source or sets the install root; Provision builds only from crates.io into $($script:CargoHome)"
        }
    }
}

function Format-Command([string]$Exe, [string[]]$Arguments) {
    $parts = @($Exe) + $Arguments | ForEach-Object { if ($_ -match '\s') { "`"$_`"" } else { $_ } }
    return $parts -join ' '
}

function Get-ProvisionPlan($Pins, $Rows) {
    <# The steps Provision runs against the observed state, or a refusal. #>
    $blockers = @($Rows | Where-Object { $_.State -in @('prerequisite', 'foreign') })
    if ($blockers.Count -gt 0) {
        Stop-Refused ('Provision cannot fix: ' + (($blockers | ForEach-Object { "$($_.Item): $($_.Reason)" }) -join '; '))
    }
    Assert-CargoConfig
    $rustup = Join-Path $script:CargoHome 'bin\rustup.exe'
    $cargo = Join-Path $script:CargoHome 'bin\cargo.exe'
    $steps = [System.Collections.Generic.List[object]]::new()
    $chainRow = $Rows | Where-Object { $_.Item -like 'toolchain:*' }
    if ($chainRow.State -eq 'missing') {
        $steps.Add([pscustomobject]@{ Kind = 'rustup'; Tool = $null; Exe = $rustup; Arguments = @(
                    'toolchain', 'install', $Pins.Toolchain, '--profile', $Pins.Profile,
                    '--component', ($Pins.Components -join ','), '--target', $Pins.Target, '--no-self-update') })
    } else {
        $targetRow = $Rows | Where-Object { $_.Item -like 'target:*' }
        if ($targetRow.State -eq 'missing') {
            $steps.Add([pscustomobject]@{ Kind = 'rustup'; Tool = $null; Exe = $rustup; Arguments = @('target', 'add', $Pins.Target, '--toolchain', $Pins.Toolchain) })
        }
        $missing = @($Rows | Where-Object { $_.Item -like 'component:*' -and $_.State -eq 'missing' } | ForEach-Object { $_.Item.Substring(10) })
        if ($missing.Count -gt 0) {
            $steps.Add([pscustomobject]@{ Kind = 'rustup'; Tool = $null; Exe = $rustup; Arguments = @('component', 'add') + $missing + @('--toolchain', $Pins.Toolchain) })
        }
    }
    foreach ($row in @($Rows | Where-Object { $_.Item -like 'tool:*' -and $_.State -in @('missing', 'differs') })) {
        $tool = $row.Tool
        $arguments = @("+$($Pins.Toolchain)", 'install', "$($tool.Crate)@$($tool.Version)")
        if (-not $tool.DefaultFeatures) { $arguments += '--no-default-features' }
        if ($tool.Features.Count -gt 0) { $arguments += @('--features', ($tool.Features -join ',')) }
        $steps.Add([pscustomobject]@{ Kind = 'cargo'; Tool = $tool; Exe = $cargo; Arguments = $arguments })
    }
    return , @($steps)
}

function Get-IndexUrl([string]$Crate) {
    $name = $Crate.ToLowerInvariant()
    $prefix = switch ($name.Length) { 1 { '1' } 2 { '2' } 3 { "3/$($name[0])" } default { "$($name.Substring(0, 2))/$($name.Substring(2, 2))" } }
    return "https://index.crates.io/$prefix/$name"
}

function Get-CrateUrl($Tool) { return "https://static.crates.io/crates/$($Tool.Crate)/$($Tool.Crate)-$($Tool.Version).crate" }

function Write-Plan($Steps) {
    if ($Steps.Count -eq 0) { Write-Output 'PLAN=none everything is installed as pinned' ; return }
    $number = 0
    foreach ($step in $Steps) {
        if ($step.Kind -eq 'cargo') {
            $tool = $step.Tool
            $number++; Write-Output "PLAN=$number READ $(Get-IndexUrl $tool.Crate) (cksum of $($tool.Version) must be $($tool.Checksum))"
            $number++; Write-Output "PLAN=$number FETCH $(Get-CrateUrl $tool) (SHA-256 must be $($tool.Checksum); it must carry Cargo.lock)"
        }
        $number++; Write-Output "PLAN=$number RUN $(Format-Command $step.Exe $step.Arguments)"
        if ($step.Kind -eq 'cargo') {
            $number++; Write-Output "PLAN=$number CHECK cached .crate and unpacked Cargo.lock under $(Join-Path $script:CargoHome 'registry') are the verified bytes"
        }
    }
}

# --------------------------------------------------------------------------- #
# Provision
# --------------------------------------------------------------------------- #

function Invoke-Download([string]$Url, [string]$OutFile) {
    Start-Sleep -Seconds $NETWORK_PAUSE_SECONDS
    $arguments = @{ Uri = $Url; Headers = @{ 'User-Agent' = $USER_AGENT }; TimeoutSec = 120 }
    if ($OutFile) { Invoke-WebRequest @arguments -OutFile $OutFile | Out-Null; return $null }
    return (Invoke-WebRequest @arguments).Content
}

function Write-Check([string]$Check, $Tool, [string]$Expected, [string]$Found, [string]$Result) {
    Write-Output ('CHECK={0} CRATE={1}@{2} EXPECTED={3} FOUND={4} RESULT={5}' -f
        $Check, $Tool.Crate, $Tool.Version, (Format-Field $Expected), (Format-Field $Found), $Result)
}

function Assert-CrateSource($Tool, [string]$Scratch) {
    <# Before the build, in this order: the crates.io index cksum, the SHA-256 of
       the downloaded .crate, and the Cargo.lock packaged in it. Writes one
       CHECK= line each and refuses (throws) at the first failure, so nothing is
       built. Leaves the packaged Cargo.lock's SHA-256 in $script:LockSha. #>
    $script:LockSha = ''
    $label = "$($Tool.Crate)@$($Tool.Version)"

    $content = Invoke-Download (Get-IndexUrl $Tool.Crate) ''
    $text = if ($content -is [byte[]]) { [System.Text.Encoding]::UTF8.GetString($content) } else { "$content" }
    $entry = @($text -split "`n" | Where-Object { $_.Trim() } | ForEach-Object { $_ | ConvertFrom-Json } |
            Where-Object { "$($_.vers)" -ceq $Tool.Version }) | Select-Object -First 1
    $found = if ($null -eq $entry) { 'version not in the index' } elseif ($entry.yanked) { "$($entry.cksum) (yanked)" } else { "$($entry.cksum)" }
    $pass = $null -ne $entry -and -not $entry.yanked -and "$($entry.cksum)" -ceq $Tool.Checksum
    Write-Check 'index-cksum' $Tool $Tool.Checksum $found $(if ($pass) { 'PASS' } else { 'REFUSED' })
    if (-not $pass) { Stop-Refused "${label}: crates.io index cksum $found, pin $($Tool.Checksum); nothing built" }

    $crateFile = Join-Path $Scratch "$($Tool.Crate)-$($Tool.Version).crate"
    Invoke-Download (Get-CrateUrl $Tool) $crateFile | Out-Null
    $actual = Get-Sha256Hex $crateFile
    $pass = $actual -ceq $Tool.Checksum
    Write-Check 'crate-sha256' $Tool $Tool.Checksum $actual $(if ($pass) { 'PASS' } else { 'REFUSED' })
    if (-not $pass) { Stop-Refused "${label}: downloaded .crate SHA-256 $actual, pin $($Tool.Checksum); nothing built" }

    $extract = Join-Path $Scratch "$($Tool.Crate)-src"
    New-Item -ItemType Directory -Path $extract | Out-Null
    $tar = Join-Path ([Environment]::SystemDirectory) 'tar.exe'
    $member = "$($Tool.Crate)-$($Tool.Version)/Cargo.lock"
    $null = & $tar -xzf $crateFile -C $extract $member 2>&1
    $lock = Join-Path $extract ($member.Replace('/', '\'))
    $pass = $LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $lock -PathType Leaf)
    $found = if ($pass) { 'sha256:' + (Get-Sha256Hex $lock) } else { 'absent' }
    Write-Check 'cargo-lock' $Tool "packaged $member" $found $(if ($pass) { 'PASS' } else { 'REFUSED' })
    if (-not $pass) { Stop-Refused "${label}: the .crate carries no $member; nothing built" }
    $script:LockSha = Get-Sha256Hex $lock
}

function Test-BuiltSource($Tool, [string]$LockSha) {
    <# After the install: the .crate cargo cached and the Cargo.lock it unpacked
       are the verified bytes. Writes one CHECK= line each; leaves the first
       problem in $script:BuildProblem. #>
    $script:BuildProblem = ''
    $registry = Join-Path $script:CargoHome 'registry'
    $name = "$($Tool.Crate)-$($Tool.Version)"
    $cached = @(Get-ChildItem -LiteralPath (Join-Path $registry 'cache') -Directory -Filter 'index.crates.io-*' -ErrorAction SilentlyContinue |
            ForEach-Object { Join-Path $_.FullName "$name.crate" } | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf })
    $hashes = @($cached | ForEach-Object { Get-Sha256Hex $_ })
    $pass = $hashes.Count -gt 0 -and @($hashes | Where-Object { $_ -cne $Tool.Checksum }).Count -eq 0
    $found = if ($hashes.Count -gt 0) { ($hashes -join ',') + " ($($cached -join ', '))" } else { "no $name.crate under $registry\cache" }
    Write-Check 'cached-crate' $Tool $Tool.Checksum $found $(if ($pass) { 'PASS' } else { 'BLOCKED' })
    if (-not $pass) { $script:BuildProblem = "cached .crate: $found, pin $($Tool.Checksum)"; return }
    $locks = @(Get-ChildItem -LiteralPath (Join-Path $registry 'src') -Directory -Filter 'index.crates.io-*' -ErrorAction SilentlyContinue |
            ForEach-Object { Join-Path $_.FullName "$name\Cargo.lock" } | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf })
    $hashes = @($locks | ForEach-Object { Get-Sha256Hex $_ })
    $pass = $hashes.Count -gt 0 -and @($hashes | Where-Object { $_ -cne $LockSha }).Count -eq 0
    $found = if ($hashes.Count -gt 0) { (($hashes | ForEach-Object { "sha256:$_" }) -join ',') + " ($($locks -join ', '))" } else { "no $name\Cargo.lock under $registry\src" }
    Write-Check 'unpacked-lock' $Tool "sha256:$LockSha" $found $(if ($pass) { 'PASS' } else { 'BLOCKED' })
    if (-not $pass) { $script:BuildProblem = "unpacked Cargo.lock: $found, packaged sha256:$LockSha" }
}

function Invoke-Provision($Pins, $Steps) {
    <# Runs the steps in order, writing their lines, and stops at the first
       failure or refusal, which it records in $script:Problems; the caller
       runs the full Verify either way. A cargo step runs only after its three
       source checks passed. #>
    $problems = $script:Problems
    $scratch = Join-Path ([System.IO.Path]::GetTempPath()) ('os-organism-rust-provision-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $scratch | Out-Null
    try {
        $number = 0
        foreach ($step in $Steps) {
            $number++
            if ($step.Kind -eq 'cargo') {
                try {
                    Assert-CrateSource $step.Tool $scratch
                } catch {
                    $problems.Add("step ${number} refused: $($_.Exception.Message)")
                    break
                }
            }
            Write-Output "STEP=$number RUN $(Format-Command $step.Exe $step.Arguments)"
            Invoke-Child $step.Exe $step.Arguments -Stream
            Write-Output "STEP=$number EXIT=$($script:LastChild.Code)"
            if ($script:LastChild.Code -ne 0) { $problems.Add("step $number exited $($script:LastChild.Code)"); break }
            if ($step.Kind -eq 'cargo') {
                $tool = $step.Tool
                $lockSha = $script:LockSha
                Test-BuiltSource $tool $lockSha
                if ($script:BuildProblem) { $problems.Add("$($tool.Crate): $($script:BuildProblem)"); break }
                Write-Output "CRATE=$($tool.Crate)@$($tool.Version) CHECKSUM=sha256:$($tool.Checksum) CARGO_LOCK=sha256:$lockSha"
            }
        }
    } finally {
        Remove-Item -LiteralPath $scratch -Recurse -Force -ErrorAction SilentlyContinue
    }
}

# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

$exitCode = $EXIT_OK
$resultWord = 'PASS'
try {
    if (-not [System.IO.Path]::IsPathRooted($RepoRoot)) { Stop-Refused "-RepoRoot must be absolute: $RepoRoot" }
    if ($Plan -and $Action -ne 'Provision') { Stop-Refused '-Plan applies to -Action Provision only' }
    if ($PlAuthorized -and ($Action -ne 'Provision' -or $Plan)) { Stop-Refused '-PlAuthorized applies to -Action Provision without -Plan only' }
    if ($Action -eq 'Provision' -and -not $Plan -and -not $PlAuthorized) {
        Stop-Refused 'Provision installs into CARGO_HOME and RUSTUP_HOME and needs explicit PL authorization: add -PlAuthorized, or -Plan to print the commands'
    }
    $pinsFile = Join-Path ([System.IO.Path]::GetFullPath($RepoRoot)) $PINS_RELATIVE
    if (-not (Test-Path -LiteralPath $pinsFile -PathType Leaf)) { Stop-Refused "pin file missing: $pinsFile" }
    $pins = Read-Pins $pinsFile
    $script:CargoHome = Resolve-Home 'CARGO_HOME' (Join-Path $env:USERPROFILE '.cargo')
    $script:RustupHome = Resolve-Home 'RUSTUP_HOME' (Join-Path $env:USERPROFILE '.rustup')
    Write-Output "PINS=$pinsFile SHA256=$(Get-Sha256Hex $pinsFile)"
    Write-Output "HOMES=CARGO_HOME:$($script:CargoHome) RUSTUP_HOME:$($script:RustupHome) TOOLCHAIN=$($pins.Toolchain)"

    $rows = Get-State $pins
    if ($Action -eq 'Verify') {
        Write-Rows $rows
        if (@($rows | Where-Object Result -ne 'PASS').Count -gt 0) { $exitCode = $EXIT_REFUSED }
    } elseif ($Plan) {
        Write-Rows $rows
        Write-Plan (Get-ProvisionPlan $pins $rows)
        $resultWord = 'PLAN'
    } else {
        $steps = Get-ProvisionPlan $pins $rows
        $script:Problems = [System.Collections.Generic.List[string]]::new()
        Invoke-Provision $pins $steps
        $problems = @($script:Problems)
        foreach ($problem in $problems) { Write-Output "PROBLEM=$(Format-Field $problem)" }
        $rows = Get-State $pins
        Write-Rows $rows
        if ($problems.Count -gt 0 -or @($rows | Where-Object Result -ne 'PASS').Count -gt 0) { $exitCode = $EXIT_REFUSED }
    }
} catch {
    $exitCode = $EXIT_REFUSED
    Write-Output "REFUSED: $(Format-Field $_.Exception.Message)"
}

if ($exitCode -ne $EXIT_OK) { $resultWord = 'BLOCKED' }
Write-Output "RESULT=$resultWord"
Write-Output "EXIT_CODE=$exitCode"
exit $exitCode
