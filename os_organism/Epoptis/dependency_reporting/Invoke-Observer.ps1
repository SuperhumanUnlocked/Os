<#
.SYNOPSIS
    Lane command for the Epoptis Observer: build it, stage its language
    adapters, check it, start it in this terminal, stop or probe it from
    another one, rebuild its state, or state the active release's evidence.

.DESCRIPTION
    The lane is the checkout this file lives in (three levels above it). Its
    Observer crate is os_organism\Epoptis\observer.

    build   Builds the crate in the release profile under the rules of the
            Observer FACT_SHEET "Commands": run from the crate directory (so its
            rust-toolchain.toml selects the toolchain), RUSTUP_AUTO_INSTALL=0,
            --offline --frozen, --target x86_64-pc-windows-msvc, RUSTC_WRAPPER
            and RUSTFLAGS unset, the linker flag /Brepro (PL ruling H1: two
            clean builds of one commit are byte-identical) through
            CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_RUSTFLAGS. Everything of the
            lane's Observer lives outside the repository and outside every
            temporary directory, under the machine-local root (the directory
            that holds machine-config, i.e. the parent of -Config's directory):

                <machine-local root>\epoptis-observer\<lane key>\target\   CARGO_TARGET_DIR (disposable)
                <machine-local root>\epoptis-observer\<lane key>\bin\      binary and receipt

            where <lane key> is the first 12 hex of sha256(lowercase lane root).
            In a lane, -Config must lie in a directory named machine-config.

            The receipt epoptis-observer.receipt.json names commit, dirty flag
            (of the crate directory), Cargo.lock sha256, binary sha256,
            toolchain, target, profile, lane root and time. Only after cargo,
            the lock check and `--version` succeed are binary and receipt
            promoted together: both are written to bin.staging\, then bin\ is
            moved aside and bin.staging\ takes its place, so a reader finds the
            previous pair, no pair, or the new pair, never a mix. Any failure
            before that leaves the previous pair in bin\ untouched. The
            caller's environment is restored afterwards.

            A lane build then stages the language adapters (next verb).

    stage-adapters
            Lane only; builds nothing. Puts every package of
            os_organism\Epoptis\language_adapters with its receipt at

                <machine-local root>\epoptis-observer\<lane key>\adapters\<id>\

            so that `source-analysis` may launch it. adapter.receipt.json
            binds this lane root, the package's files and its host by SHA-256;
            the Observer refuses the adapter when one of them differs. The
            host is what adapter.json names: the root environment's
            interpreter and its base, or a distribution the product pins. Each package is staged beside
            that directory, started once with --version there, and then takes
            the previous one's place; a failure leaves the previous one.
            Neither the Observer's bin\ nor its receipt is touched, so an
            adapter is replaced without a build.

            A pinned host (language_adapters\<host id>-host.json: version,
            URL, ZIP digest, file count, program digest) becomes the
            package's own copy, adapters\<id>\host\, from

                <machine-local root>\epoptis-observer\cache\<ZIP name of the URL>

            which the lanes share and only this command writes. A ZIP there
            that is not the pinned one is discarded. A missing one is
            downloaded once from the pinned URL and kept only when its digest
            is right. When that fails, the package that needs the host is not
            staged and the one before it stays; the Observer and the other
            packages are staged, and the command ends with exit 1. No
            installer, no PATH change.

    build -ReleaseCommit <sha> [-HostCache <directory>]
            The release build form, run by materialize step
            [6c] on the extracted release tree before its inventory. The same
            build, from the tree's own sources; no git: the commit is the one
            given, `dirty` is false and `lane_root` is the release directory.
            It refuses on a git checkout. It then places the binary and its
            receipt in the tree, as ordinary files:

                <release>\os_organism\Epoptis\observer\bin\epoptis-observer.exe
                <release>\os_organism\Epoptis\observer\bin\epoptis-observer.receipt.json

            stages the language adapters with their receipts, bound to that
            release directory and commit, before them in

                <release>\os_organism\Epoptis\observer\adapters\<id>\

            and removes its CARGO_TARGET_DIR, which belongs to that release
            directory alone (unchanged by BL-194 B0-E: <tree drive>\Temp\
            epoptis-observer\<first 12 hex of sha256(lowercase tree root)>,
            gone when the build ends). It needs no -Config, and a given one
            is neither read nor resolved.

            A pinned host comes from <HostCache>\<ZIP name of the URL>,
            where materialize step [6a] put it. This form fetches, changes
            and discards nothing there: a missing ZIP or another one ends
            the build with exit 1, before the binary is placed.

    Machine file (F203-02): there is no default. Every other verb needs
    -Config <machine-config>\observer.local.json by name (MainHost and the
    release tools take it from paths.machine_config_dir); not given, or
    given as '', it refuses with one line, exit 2, and changes nothing:
        [BLOCKED] no machine file: name -Config <machine-config>\observer.local.json
        (MainHost and the release tools take it from paths.machine_config_dir)

    Instance ownership (F203-02): check, start, stop and rebuild-state act
    only on an instance of this code tree, however it is selected. The
    instance's launcher_root in -Config and this tree (three levels above
    this file, never the working directory) must name the same directory once
    both are resolved physically (junctions followed, so a production
    instance whose launcher_root is <ProdRoot>\current belongs to the release
    current points at). A missing, invalid or unresolvable launcher_root
    refuses too. The check reads only -Config and runs before the binary is
    touched; a refusal is one line, exit 2:
        [BLOCKED] instance <id> belongs to <launcher_root>, not to this tree <code root>; nothing was changed
    build is not concerned. probe is exempt from this comparison alone (the
    release fence asks the running tool's own lane command about the
    outgoing release's instance); its other checks stay.

    Release mode: a `release.json` at the command's root (a materialized
    release). There check, start, stop and rebuild-state use the two tree
    files above and also require the receipt's commit to be release.json's;
    `build` refuses in every form: a sealed release never builds. Without
    release.json (a lane) nothing of this applies.

    Build currency (lane mode, check and start): the build must be the one
    the lane's present sources give. The receipt's commit must be a commit of
    this repository, its `dirty` must be false, and no path of the build's
    input set may differ between that commit and the lane's HEAD or its
    working tree (staged, unstaged and untracked files included). The input
    set ($BUILD_INPUTS below) is what cargo compiles or configures the build
    from, and the reporter launcher whose launch the collector reproduces.
    Otherwise one line, exit 2, that ends with the lane's build command:
        [BLOCKED] the lane build is not current: <reason>; build it: pwsh ... build -Config ...
    Nothing is built. Git only reads (no fetch, no index refresh). stop,
    rebuild-state and probe do not ask: a stale Observer must still be
    stopped before the build can replace it.

    start   Never builds. Refuses when the binary or its receipt is missing or
            unreadable, when the receipt's Cargo.lock sha256 differs from the
            lane's Cargo.lock, when the binary's sha256 differs from the
            receipt, or (in a lane) when the build is not current. Then runs

                epoptis-observer run --config <Config> --instance <Instance>

            in the foreground of THIS terminal (no service, no detached
            process) until it is ended, and returns its exit code. Two ways
            end an instance: Ctrl+C in this terminal (or closing it), or the
            stop verb from another terminal.

    The instance is named by -Instance <id>, or selected by -Port <n>
    (positional after the verb): the one entry under `instances` in -Config
    whose `port` is <n>. MainHost starts and stops the Observer this way
    (Bootstrap FACT_SHEET, service `epoptis`): it knows its Os port and the
    Observer port is Os + 820, but it never reads the machine file. No entry,
    or more than one, with that port is a refusal naming the port. start, stop
    and rebuild-state take exactly one of the two, and so does check.
    -Config may also follow the port positionally (MainHost passes it so,
    or '' when its paths.machine_config_dir is unset: a refusal, see above).

    stop    Never builds; the same refusals as start but build currency.
            Then runs

                epoptis-observer stop --config <Config> --instance <Instance>

            which signals that instance's orderly shutdown (an active
            collection included) and waits until it is gone; it never ends a
            process itself. Prints the Observer's line and returns its exit
            code unchanged: 0 stopped, 4 not running, 5 did not end within
            30 s, 1 configuration or OS error. No retry, no fallback.

    rebuild-state
            The operator verb that clears an AUTO_PAUSED state. Never builds;
            the same refusals as start but build currency. Then runs

                epoptis-observer rebuild-state --config <Config> --instance <Instance>

            and returns its exit code (3 while a live Observer holds the
            instance's state directory).

    check   Starts nothing, builds nothing. The same instance
            selection and the same refusals as start, then one line
            `[OK] check: instance=<id> port=<n> binary verified` and exit 0.
            MainHost runs it before it opens the Observer pane, so a cause
            known before start is a named skip instead of an evidence timeout.

    probe   Starts nothing, builds nothing, signals nothing, writes nothing
            (the release fence's absence proof). The same
            instance selection and refusals as start but build currency and
            the ownership check (an instance of another tree may be asked),
            then one answer:
              exit 0  running: the instance's control pipe answered `status`
                      (so also an Observer without its listener), or no pipe
                      but its stop event exists (starting or shutting down);
              exit 4  not running: no control pipe AND no stop event (or no
                      state directory) -- the evidence on which `stop`
                      reports "not running";
              exit 5  cannot tell: no state_dir in the machine file, control
                      failed otherwise, or the event cannot be looked up.
            The event is opened for SYNCHRONIZE only, under the Observer's
            own name for it (FNV-1a 64 of the canonical state directory).

    release-evidence
            Writes nothing. Prints one JSON line: what `source-analysis
            --installation production --manifest <file>` binds a release
            source to. The release is the one roots.production of -Config
            points at. This tree's own tools\release\release-common.ps1
            decides (Get-ReleaseJunction, Read-ReleaseManifest,
            Get-ReleaseIntegrityProblem, Get-StateRoot); any problem it finds
            is a refusal, exit 2. It runs this tree's interpreter only.

    Exit codes: 0 success (check; start, stop, rebuild-state: the Observer's
    own code), 1 build or tool failure, 2 refused (no machine file, missing or
    conflicting instance argument, no or several instances with the given
    port, an unreadable machine file, an instance of another tree, missing
    binary, receipt or hash mismatch, a lane build that is not current, or
    PowerShell older than 7.1: every verb needs
    the .NET 5 SHA256.HashData of the lane key, and the refusal names the
    required and the found version).

.EXAMPLE
    pwsh -NoProfile -File <lane root>\os_organism\Epoptis\dependency_reporting\Invoke-Observer.ps1 build -Config <machine-config>\observer.local.json

.EXAMPLE
    pwsh -NoProfile -File <lane root>\os_organism\Epoptis\dependency_reporting\Invoke-Observer.ps1 start -Instance lane-1 -Config <machine-config>\observer.local.json

.EXAMPLE
    pwsh -NoProfile -File <lane root>\os_organism\Epoptis\dependency_reporting\Invoke-Observer.ps1 stop -Instance lane-1 -Config <machine-config>\observer.local.json

.EXAMPLE
    pwsh -NoProfile -File <lane root>\os_organism\Epoptis\dependency_reporting\Invoke-Observer.ps1 rebuild-state -Instance lane-1 -Config <machine-config>\observer.local.json

.EXAMPLE
    pwsh -NoProfile -File <lane root>\os_organism\Epoptis\dependency_reporting\Invoke-Observer.ps1 stop 18900 <machine-config>\observer.local.json
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory, Position = 0)]
    [ValidateSet('build', 'check', 'probe', 'start', 'stop', 'rebuild-state', 'stage-adapters', 'release-evidence')]
    [string]$Verb,

    # Positional on purpose: the MainHost pane script quotes every argument,
    # and a quoted '-Port' reaches PowerShell as a value, never a parameter.
    [Parameter(Position = 1)]
    [int]$Port,

    [string]$Instance,

    # Also positional after the port, for the same quoting reason: MainHost
    # passes its paths.machine_config_dir file there, or '' when that is
    # unset. Not given and '' are the same: no machine file (refused below,
    # except by the release build form, which never needs one).
    [Parameter(Position = 2)]
    [string]$Config,

    # build only: the release build form, with the release's tag commit.
    [string]$ReleaseCommit,

    # The release build form only: the directory with the verified ZIPs of the
    # pinned hosts.
    [string]$HostCache
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'
# Read here: inside a function $PSBoundParameters is that function's own.
$PORT_GIVEN = $PSBoundParameters.ContainsKey('Port')
$RELEASE_COMMIT_GIVEN = $PSBoundParameters.ContainsKey('ReleaseCommit')
if ($RELEASE_COMMIT_GIVEN -and $Verb -ne 'build') {
    Write-Host "[BLOCKED] -ReleaseCommit belongs to build only, not to $Verb" -ForegroundColor Red
    exit 2
}
if ($HostCache -and -not $RELEASE_COMMIT_GIVEN) {
    Write-Host "[BLOCKED] -HostCache belongs to build -ReleaseCommit only" -ForegroundColor Red
    exit 2
}

# The lowest PowerShell every verb runs on: the lane key below uses the static
# SHA256.HashData (.NET 5, PowerShell 7.1). Checked first, so an older host
# gets this line instead of a misleading method or parameter error.
$MIN_POWERSHELL = [version]'7.1'
if ($PSVersionTable.PSVersion -lt $MIN_POWERSHELL) {
    Write-Host ("[BLOCKED] Invoke-Observer.ps1 needs PowerShell $MIN_POWERSHELL or later (pwsh); " +
        "this is $($PSVersionTable.PSEdition) PowerShell $($PSVersionTable.PSVersion)") -ForegroundColor Red
    exit 2
}

# F203-02: there is no default machine file. Every verb but the release build
# form needs one by name; that form reads none and derives no path from it.
if ([string]::IsNullOrEmpty($Config) -and -not $RELEASE_COMMIT_GIVEN) {
    Write-Host ("[BLOCKED] no machine file: name -Config <machine-config>\observer.local.json " +
        "(MainHost and the release tools take it from paths.machine_config_dir)") -ForegroundColor Red
    exit 2
}

$TRIPLE = 'x86_64-pc-windows-msvc'
$BINARY_NAME = 'epoptis-observer.exe'
$RECEIPT_NAME = 'epoptis-observer.receipt.json'
$RECEIPT_KEYS = @('schema', 'crate', 'version', 'commit', 'dirty', 'cargo_lock_sha256',
    'binary_sha256', 'toolchain', 'target', 'profile', 'lane_root', 'built_at')
$BUILD_ENV = [ordered]@{
    RUSTUP_AUTO_INSTALL = '0'
    CARGO_NET_OFFLINE   = 'true'
    CARGO_TARGET_DIR    = $null   # set below, per lane
    RUSTC_WRAPPER       = $null
    RUSTFLAGS           = $null
    # H1 (PL 2026-11-24): deterministic PE timestamp and debug GUID. Target-
    # specific, so it is not the RUSTFLAGS cleared above; no path remapping.
    CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_RUSTFLAGS = '-Clink-arg=/Brepro'
}
# A materialized release carries the binary and its receipt as ordinary tree
# files here (relative to the release root), covered by its tree digest.
$TREE_BIN = 'os_organism\Epoptis\observer\bin'
$RELEASE_MANIFEST = 'release.json'
# The language adapters: their packages, and where a release tree carries the
# staged ones (a lane: adapters\ beside its bin\).
$ADAPTER_PACKAGES = 'os_organism\Epoptis\language_adapters'
$TREE_ADAPTERS = 'os_organism\Epoptis\observer\adapters'
$ADAPTER_FILE = 'adapter.json'
$ADAPTER_RECEIPT = 'adapter.receipt.json'
# A pinned host: its pin beside the packages, its copy in the staged package,
# its program, and its environment: what the Observer starts it with
# (PINNED_ENVIRONMENT in analysis/adapter.rs), so that staging writes nothing
# into the user's profile either.
$HOST_PIN = '{0}-host.json'
$HOST_PIN_KEYS = 'exe_sha256,file_count,url,version,zip_sha256'
$HOST_DIR = 'host'
$HOST_PROGRAM = 'pwsh.exe'
$HOST_ENVIRONMENT = @{
    DOTNET_EnableDiagnostics           = '0'
    DOTNET_MultiCoreJitNoProfileGather = '1'
    POWERSHELL_DIAGNOSTICS_OPTOUT      = '1'
    POWERSHELL_TELEMETRY_OPTOUT        = '1'
    POWERSHELL_UPDATECHECK             = 'Off'
    PSModuleAnalysisCachePath          = 'NUL'
}
$RELEASE_TOOLS = 'tools\release\release-common.ps1'
# A lane build's input set, relative to the lane root: a difference in any of
# these since the receipt's commit makes the build stale.
$BUILD_INPUTS = @(
    # What cargo builds from. src is taken whole, its cfg(test) files included:
    # only the compiler knows which of them the binary holds, and a needless
    # rebuild is cheaper than a stale binary called current. build.rs and
    # .cargo do not exist today; cargo would use them unasked, a .cargo from
    # every directory above the crate too.
    'os_organism/Epoptis/observer/Cargo.toml'
    'os_organism/Epoptis/observer/Cargo.lock'
    'os_organism/Epoptis/observer/rust-toolchain.toml'
    'os_organism/Epoptis/observer/src'
    'os_organism/Epoptis/observer/build.rs'
    'os_organism/Epoptis/observer/.cargo'
    'os_organism/Epoptis/.cargo'
    'os_organism/.cargo'
    '.cargo'
    # The collector launch contract's side outside the crate: launcher.rs
    # compiles in this script's interpreter, module and environment names.
    'os_organism/Epoptis/dependency_reporting/Invoke-DependencyReport.ps1'
)

$laneRoot = (Get-Item -LiteralPath $PSScriptRoot).Parent.Parent.Parent.FullName
$crateDir = Join-Path $laneRoot 'os_organism\Epoptis\observer'
$lockPath = Join-Path $crateDir 'Cargo.lock'
$laneKey = -join ([System.Security.Cryptography.SHA256]::HashData(
        [System.Text.Encoding]::UTF8.GetBytes($laneRoot.ToLowerInvariant())) |
    Select-Object -First 6 | ForEach-Object { $_.ToString('x2') })
$treeDir = Join-Path $laneRoot $TREE_BIN
$manifestPath = Join-Path $laneRoot $RELEASE_MANIFEST
# Release mode: a release.json at the root. The lane paths are never consulted then.
$isRelease = Test-Path -LiteralPath $manifestPath -PathType Leaf
# The machine-local root is the one source that also locates the machine file:
# -Config is <machine-local root>\machine-config\observer.local.json. A lane
# keeps its Observer there (BL-194 B0-E: nothing under a temporary directory).
# The release build form keeps its own disposable target, which it removes,
# and never resolves -Config, given or not.
$MACHINE_CONFIG_DIR = 'machine-config'
$OBSERVER_DIR = 'epoptis-observer'
$configDir = $null
$machineRoot = $null
if (-not $RELEASE_COMMIT_GIVEN) {
    $configDir = [System.IO.Path]::GetDirectoryName([System.IO.Path]::GetFullPath($Config))
    $machineRoot = [System.IO.Path]::GetDirectoryName($configDir)
}
$laneDir = if ($machineRoot) { Join-Path $machineRoot "$OBSERVER_DIR\$laneKey" } else { $null }
$laneBinDir = if ($laneDir) { Join-Path $laneDir 'bin' } else { $null }
$targetDir = if ($RELEASE_COMMIT_GIVEN) {
    Join-Path ([System.IO.Path]::GetPathRoot($laneRoot)) "Temp\$OBSERVER_DIR\$laneKey"
} elseif ($laneDir) { Join-Path $laneDir 'target' } else { $null }
$outDir = if ($targetDir) { Join-Path $targetDir "$TRIPLE\release" } else { $null }
$builtBinary = if ($outDir) { Join-Path $outDir $BINARY_NAME } else { $null }
if (-not $isRelease -and -not $RELEASE_COMMIT_GIVEN -and
        ([System.IO.Path]::GetFileName($configDir) -ne $MACHINE_CONFIG_DIR -or -not $machineRoot)) {
    Write-Host ("[BLOCKED] -Config $Config does not lie in a $MACHINE_CONFIG_DIR directory; a lane keeps its " +
        "Observer beside it, under <machine-local root>\$OBSERVER_DIR") -ForegroundColor Red
    exit 2
}
$binDir = if ($isRelease) { $treeDir } else { $laneBinDir }
$binaryPath = if ($binDir) { Join-Path $binDir $BINARY_NAME } else { $null }
$receiptPath = if ($binDir) { Join-Path $binDir $RECEIPT_NAME } else { $null }
$rebuildHint = if ($isRelease) { 'a release is never rebuilt in place; materialize it again' } else { 'run: build' }

function Write-Refusal([string]$Message) {
    Write-Host "[BLOCKED] $Message" -ForegroundColor Red
    exit 2
}

function Write-Failure([string]$Message) {
    Write-Host "[FAIL] $Message" -ForegroundColor Red
    exit 1
}

function Get-Sha256([string]$Path) {
    (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Resolve-Tool([string]$Name) {
    $command = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $command) { Write-Failure "$Name is not on PATH" }
    return $command.Source
}

# $null removes the variable. PowerShell turns a $null argument into '' for a
# [string] parameter, and SetEnvironmentVariable(name, '') leaves the variable
# defined and empty: an empty RUSTFLAGS still wins over the target-specific
# flags in cargo. [NullString]::Value reaches the method as a real null.
function Set-ProcessVariable([string]$Name, $Value) {
    if ($null -eq $Value) {
        [Environment]::SetEnvironmentVariable($Name, [NullString]::Value, 'Process')
    } else {
        [Environment]::SetEnvironmentVariable($Name, [string]$Value, 'Process')
    }
}

# A lane build's promotion: $Staging (binary and receipt, complete) becomes
# bin\. The previous bin\ is first moved aside to bin.previous\ and removed
# only after the new one is in place, so a reader finds the old pair, no pair
# or the new pair. A failed first move (e.g. the binary in bin\ still runs)
# leaves bin\ as it was; a failed second move puts the previous pair back.
function Move-LaneBin([string]$Staging) {
    $previous = "$laneBinDir.previous"
    if (Test-Path -LiteralPath $previous) {
        try {
            Remove-Item -LiteralPath $previous -Recurse -Force -ErrorAction Stop
        } catch {
            Remove-Item -LiteralPath $Staging -Recurse -Force -ErrorAction SilentlyContinue
            Write-Failure "the leftover $previous could not be removed; bin\ is unchanged: $($_.Exception.Message)"
        }
    }
    $hadPrevious = Test-Path -LiteralPath $laneBinDir
    if ($hadPrevious) {
        try {
            [System.IO.Directory]::Move($laneBinDir, $previous)
        } catch {
            Remove-Item -LiteralPath $Staging -Recurse -Force -ErrorAction SilentlyContinue
            Write-Failure ("bin\ could not be replaced, the previous pair stays in $laneBinDir " +
                "(is its Observer still running?): $($_.Exception.Message)")
        }
    }
    try {
        [System.IO.Directory]::Move($Staging, $laneBinDir)
    } catch {
        $why = $_.Exception.Message
        if ($hadPrevious) {
            try {
                [System.IO.Directory]::Move($previous, $laneBinDir)
            } catch {
                Write-Failure ("the new pair in $Staging could not become $laneBinDir ($why), and the previous " +
                    "pair could not be moved back; it is in ${previous}: $($_.Exception.Message)")
            }
        }
        Write-Failure "the new pair in $Staging could not become $laneBinDir; the previous pair is back: $why"
    }
    if ($hadPrevious) {
        try {
            Remove-Item -LiteralPath $previous -Recurse -Force
        } catch {
            Write-Host "[WARN] the previous pair $previous could not be removed: $($_.Exception.Message)" -ForegroundColor Yellow
        }
    }
}

# The root environment's interpreter as the adapters get it: the launcher, its
# settings, and the base interpreter those settings name.
function Get-RootInterpreter {
    $venv = Join-Path $laneRoot '.venv'
    $settings = Join-Path $venv 'pyvenv.cfg'
    $launcher = Join-Path $venv 'Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $settings -PathType Leaf)) {
        Write-Failure "the language adapters need the root environment: $settings is missing"
    }
    $values = @{}
    foreach ($line in [System.IO.File]::ReadAllLines($settings)) {
        $name, $value = $line -split '=', 2
        if ($null -ne $value) { $values[$name.Trim()] = $value.Trim() }
    }
    $version = if ($values.ContainsKey('version_info')) { $values['version_info'] } else { "$($values['version'])" }
    if ($version -cnotmatch '^(\d+)\.(\d+)\.\d+' -or -not $values.ContainsKey('home')) {
        Write-Failure "$settings names no base interpreter and version"
    }
    $library = "python$($Matches[1])$($Matches[2]).dll"
    $files = @($launcher, $settings, (Join-Path $values['home'] 'python.exe'), (Join-Path $values['home'] $library))
    foreach ($file in $files) {
        if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
            Write-Failure "the language adapters need the root environment: $file is missing"
        }
    }
    return @{ Launcher = $launcher; Version = $version; Files = $files }
}

# The pin of the host $Id, closed like tools\release\caddy.lock.
function Read-HostPin([string]$Id) {
    $path = Join-Path $laneRoot $ADAPTER_PACKAGES ($HOST_PIN -f $Id)
    $pin = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json -AsHashtable
    if ((@($pin.Keys | Sort-Object) -join ',') -cne $HOST_PIN_KEYS) { throw "$path must hold exactly {$HOST_PIN_KEYS}" }
    if ($pin['version'] -cnotmatch '^\d+\.\d+\.\d+$' -or
        $pin['url'] -cnotmatch '^(https://|file:///)[^?#]*/[A-Za-z0-9._-]+\.zip$' -or
        $pin['zip_sha256'] -cnotmatch '^[0-9a-f]{64}$' -or $pin['exe_sha256'] -cnotmatch '^[0-9a-f]{64}$' -or
        $pin['file_count'] -isnot [long] -or $pin['file_count'] -lt 1) {
        throw "$path is no pin: version, https:// or file:/// URL of a .zip, two lowercase SHA-256 and a file count"
    }
    return $pin
}

# The one download of a pinned host; file:/// is an offline mirror. The caller
# verifies the bytes before it keeps them.
function Save-HostArchive([string]$Url, [string]$Destination) {
    $uri = [System.Uri]::new($Url)
    if ($uri.Scheme -eq 'file') {
        [System.IO.File]::Copy($uri.LocalPath, $Destination, $true)
        return
    }
    $ProgressPreference = 'SilentlyContinue'
    Invoke-WebRequest -Uri $Url -OutFile $Destination -TimeoutSec 600 | Out-Null
}

# The verified ZIP of $Pin: in the machine-local cache, filled when need be,
# or for a release build in -HostCache, as it is.
function Get-HostArchive($Pin) {
    $name = ($Pin['url'] -split '/')[-1]
    if ($RELEASE_COMMIT_GIVEN) {
        if (-not $HostCache) { throw "no -HostCache names the directory with $name" }
        $cached = Join-Path $HostCache $name
        if (-not (Test-Path -LiteralPath $cached -PathType Leaf)) { throw "$cached is missing, and a release build fetches nothing" }
        $actual = Get-Sha256 $cached
        if ($actual -cne $Pin['zip_sha256']) { throw "$cached has sha256 $actual, pinned is $($Pin['zip_sha256'])" }
        return $cached
    }
    $cacheDir = Join-Path $machineRoot "$OBSERVER_DIR\cache"
    [void][System.IO.Directory]::CreateDirectory($cacheDir)
    $cached = Join-Path $cacheDir $name
    if (Test-Path -LiteralPath $cached -PathType Leaf) {
        $actual = Get-Sha256 $cached
        if ($actual -ceq $Pin['zip_sha256']) { return $cached }
        Write-Host "[*] discarding the cached $cached (sha256 $actual, pinned $($Pin['zip_sha256']))"
        Remove-Item -LiteralPath $cached -Force
    }
    $staging = "$cached.$PID.download"
    try {
        Save-HostArchive $Pin['url'] $staging
        $actual = Get-Sha256 $staging
        if ($actual -cne $Pin['zip_sha256']) {
            throw "$($Pin['url']) gave sha256 $actual, pinned is $($Pin['zip_sha256'])"
        }
        [System.IO.File]::Move($staging, $cached, $true)
    } finally {
        Remove-Item -LiteralPath $staging -Force -ErrorAction SilentlyContinue
    }
    return $cached
}

# Extract the pinned host $Id to $Folder: its version and, for the receipt,
# every file with its digest. Throws when the machine cannot supply it.
function Expand-PinnedHost([string]$Id, [string]$Folder) {
    $pin = Read-HostPin $Id
    [System.IO.Compression.ZipFile]::ExtractToDirectory((Get-HostArchive $pin), $Folder)
    $files = @(foreach ($file in [System.IO.Directory]::EnumerateFiles($Folder, '*', 'AllDirectories')) {
            $stream = [System.IO.File]::OpenRead($file)
            try { $hash = [System.Security.Cryptography.SHA256]::HashData($stream) } finally { $stream.Dispose() }
            [ordered]@{
                path   = [System.IO.Path]::GetRelativePath($Folder, $file).Replace('\', '/')
                sha256 = 'sha256:' + [Convert]::ToHexString($hash).ToLowerInvariant()
            }
        })
    $program = $files | Where-Object { $_.path -ceq $HOST_PROGRAM }
    if ($files.Count -ne $pin['file_count'] -or -not $program -or $program.sha256 -cne "sha256:$($pin['exe_sha256'])") {
        throw "the pinned ZIP gave $($files.Count) files and $HOST_PROGRAM $($program.sha256), not those of its pin"
    }
    return @{ Version = $pin['version']; Files = $files }
}

# What a staged PowerShell adapter says for --version, started as the Observer
# starts it: on its own host, with nothing of this environment.
function Get-HostedAnswer([string]$Package, [string]$Executable) {
    $start = [System.Diagnostics.ProcessStartInfo]::new((Join-Path $Package "$HOST_DIR\$HOST_PROGRAM"))
    foreach ($argument in '-NoLogo', '-NoProfile', '-NonInteractive', '-File', (Join-Path $Package $Executable), '--version') {
        $start.ArgumentList.Add($argument)
    }
    $start.WorkingDirectory = $Package
    $start.UseShellExecute = $false
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $start.Environment.Clear()
    foreach ($name in 'SystemRoot', 'TEMP', 'TMP') { $start.Environment[$name] = [Environment]::GetEnvironmentVariable($name) }
    foreach ($name in $HOST_ENVIRONMENT.Keys) { $start.Environment[$name] = $HOST_ENVIRONMENT[$name] }
    $process = [System.Diagnostics.Process]::Start($start)
    try {
        $errors = $process.StandardError.ReadToEndAsync()
        $said = $process.StandardOutput.ReadToEnd().Trim()
        $process.WaitForExit()
        return @{ Code = $process.ExitCode; Said = "$said$($errors.Result)".Trim() }
    } finally { $process.Dispose() }
}

# The analyzer an adapter.json names in the root environment, as its receipt
# binds it: path, digest, the version it says itself, and the settings.
function Get-AdapterTool($Declared, [string]$Id) {
    $path = "$($Declared['path'])"
    if ($path -cnotmatch '^Scripts/[A-Za-z0-9_-]+\.exe$' -or $Declared['id'] -cnotmatch '^[a-z][a-z0-9-]*$') {
        Write-Failure "the adapter $Id names the tool '$($Declared['id'])' at '$path'"
    }
    $file = Join-Path $laneRoot '.venv' $path.Replace('/', '\')
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
        Write-Failure "the adapter $Id needs $($Declared['id']) of the root environment: $file is missing"
    }
    $digest = Get-Sha256 $file
    $said = (& $file --version 2>&1 | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $said -cnotmatch "^$($Declared['id']) (\d+\.\d+\.\d+\S*)") {
        Write-Failure "$file does not say its version: $said"
    }
    return [ordered]@{ path = $path; sha256 = "sha256:$digest"; version = $Matches[1]; settings = $Declared['settings'] }
}

# A virus scanner can still read files that were just written or started.
function Move-NewDirectory([string]$From, [string]$To) {
    for ($attempt = 1; ; $attempt++) {
        try { [System.IO.Directory]::Move($From, $To); return } catch {
            if ($attempt -ge 20) { throw }
            Start-Sleep -Milliseconds 250
        }
    }
}

# Stage every language adapter package of this tree below $Place, each with
# its receipt. $Release: the commit of a release build, '' for a lane. A tree
# without packages has nothing to stage. Ends with exit 1 when the host of a
# package cannot be supplied: a release at once, a lane with all others in
# place.
function Install-LanguageAdapters([string]$Place, [string]$Release) {
    $sources = Join-Path $laneRoot $ADAPTER_PACKAGES
    if (-not (Test-Path -LiteralPath $sources -PathType Container)) { return }
    $packages = @(Get-ChildItem -LiteralPath $sources -Directory |
        Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName $ADAPTER_FILE) -PathType Leaf })
    if (-not $packages.Count) { return }
    $interpreter = $null
    $missing = @()
    $listed = { param([string]$Path, [string]$Name) [ordered]@{ path = $Name; sha256 = "sha256:$(Get-Sha256 $Path)" } }
    # Beside $Place: a half-made package is never in the adapters directory.
    $stagingRoot = "$Place.staging"
    if (Test-Path -LiteralPath $stagingRoot) { Remove-Item -LiteralPath $stagingRoot -Recurse -Force }
    try {
        foreach ($package in $packages) {
            $id = $package.Name
            $declared = Get-Content -LiteralPath (Join-Path $package.FullName $ADAPTER_FILE) -Raw | ConvertFrom-Json -AsHashtable
            $kind = "$($declared['host']?['kind'])"
            $hostId = "$($declared['host']?['id'])"
            $suffix = switch -CaseSensitive ($kind) { 'ROOT_INTERPRETER' { 'py' } 'PINNED' { 'ps1' } default { '' } }
            if ($declared['id'] -cne $id -or -not $suffix -or $hostId -cnotmatch '^[a-z][a-z0-9-]*$' -or
                $declared['executable'] -cnotmatch "^[A-Za-z0-9_]+\.$suffix$") {
                Write-Failure ("$($package.FullName)\$ADAPTER_FILE names id '$($declared['id'])', host '$hostId' " +
                    "of kind '$kind' and executable '$($declared['executable'])'")
            }
            $pinned = $kind -ceq 'PINNED'
            if ($pinned -and $declared['tool']) { Write-Failure "the adapter $id names a tool of the root environment, which is not its host" }
            if ($Release) {
                $commit = $Release
                $dirty = $false
            } else {
                $git = Resolve-Tool 'git'
                $commit = (& $git -C $laneRoot rev-parse HEAD 2>&1 | Out-String).Trim()
                if ($LASTEXITCODE -ne 0) { Write-Failure "git rev-parse HEAD failed: $commit" }
                $status = & $git -C $laneRoot status --porcelain=v1 --untracked-files=all -- "$($ADAPTER_PACKAGES.Replace('\', '/'))/$id"
                if ($LASTEXITCODE -ne 0) { Write-Failure "git status of the adapter package $id failed" }
                $dirty = @(@($status) | Where-Object { $_ }).Count -gt 0
            }
            $staged = Join-Path $stagingRoot $id
            [void][System.IO.Directory]::CreateDirectory($staged)
            $files = @($ADAPTER_FILE, $declared['executable'])
            foreach ($name in $files) {
                [System.IO.File]::Copy((Join-Path $package.FullName $name), (Join-Path $staged $name))
            }
            $target = Join-Path $Place $id
            $hosted = [ordered]@{ kind = $kind; id = $hostId; version = $null; root = $null; files = @() }
            if ($pinned) {
                try {
                    $supplied = Expand-PinnedHost $hostId (Join-Path $staged $HOST_DIR)
                } catch {
                    $why = "the adapter $id is not staged, its host $hostId cannot be supplied: $($_.Exception.Message)"
                    if ($Release) { Write-Failure $why }
                    $missing += $id
                    Write-Host "[FAIL] $why" -ForegroundColor Red
                    continue
                }
                $hosted.version = $supplied.Version
                $hosted.root = Join-Path $target $HOST_DIR
                $hosted.files = $supplied.Files
                $answer = Get-HostedAnswer $staged $declared['executable']
            } else {
                $interpreter ??= Get-RootInterpreter
                $hosted.version = $interpreter.Version
                $hosted.files = @($interpreter.Files | ForEach-Object { & $listed $_ $_ })
                $said = (& $interpreter.Launcher -I -S -B (Join-Path $staged $declared['executable']) --version 2>&1 | Out-String).Trim()
                $answer = @{ Code = $LASTEXITCODE; Said = $said }
            }
            if ($answer.Code -ne 0) { Write-Failure "the adapter $id does not start: $($answer.Said)" }
            $own = $answer.Said | ConvertFrom-Json -AsHashtable
            if ($own['id'] -cne $id -or $own['version'] -cne $declared['version'] -or
                $own['protocol_version'] -ne $declared['protocol_version'] -or
                $own['host']?['id'] -cne $hostId -or $own['host']?['version'] -cne $hosted.version) {
                Write-Failure "the adapter $id calls itself $($answer.Said), which is not its $ADAPTER_FILE on $hostId $($hosted.version)"
            }
            $tool = if ($declared['tool']) { Get-AdapterTool $declared['tool'] $id } else { $null }
            $receipt = [ordered]@{
                schema_version   = 3
                id               = $id
                version          = $declared['version']
                protocol_version = $declared['protocol_version']
                installation     = [ordered]@{ root = $laneRoot; commit = $(if ($Release) { $Release } else { $null }) }
                files            = @($files | ForEach-Object { & $listed (Join-Path $staged $_) $_ })
                host             = $hosted
                tool             = $tool
                source           = [ordered]@{ commit = $commit; dirty = $dirty }
                staged_at        = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')
            }
            $json = ($receipt | ConvertTo-Json -Depth 4) -replace "`r`n", "`n"
            [System.IO.File]::WriteAllText((Join-Path $staged $ADAPTER_RECEIPT), $json + "`n", [System.Text.UTF8Encoding]::new($false))

            # The previous package gives way only to a complete one, and comes
            # back when that one cannot take its place.
            $previous = Join-Path $stagingRoot "$id.previous"
            [void][System.IO.Directory]::CreateDirectory($Place)
            $hadPrevious = Test-Path -LiteralPath $target
            try {
                if ($hadPrevious) { [System.IO.Directory]::Move($target, $previous) }
                Move-NewDirectory $staged $target
            } catch {
                $why = $_.Exception.Message
                if ($hadPrevious -and -not (Test-Path -LiteralPath $target)) { [System.IO.Directory]::Move($previous, $target) }
                Write-Failure "the adapter $id could not take its place in ${Place}, which is as before (does an analysis run?): $why"
            }
            Write-Host "[OK] Adapter: $target version=$($declared['version']) commit=$commit dirty=$dirty"
        }
    } finally {
        if (Test-Path -LiteralPath $stagingRoot) { Remove-Item -LiteralPath $stagingRoot -Recurse -Force }
    }
    if ($missing) { Write-Failure "not staged: $($missing -join ', '); everything else is in place" }
}

function Invoke-StageAdapters {
    if ($isRelease) {
        Write-Refusal ("$laneRoot is a materialized release ($RELEASE_MANIFEST): its adapters were staged when it " +
            "was built, in $(Join-Path $laneRoot $TREE_ADAPTERS)")
    }
    Install-LanguageAdapters (Join-Path $laneDir 'adapters') ''
    exit 0
}

# What the release owner's own checks say about the release roots.production
# points at, as one JSON line. Nothing is decided here.
function Invoke-ReleaseEvidence {
    $tools = Join-Path $laneRoot $RELEASE_TOOLS
    if (-not (Test-Path -LiteralPath $tools -PathType Leaf)) { Write-Refusal "no release tools at $tools" }
    try {
        $machine = Get-Content -LiteralPath $Config -Raw -ErrorAction Stop | ConvertFrom-Json -AsHashtable
        $current = $machine['roots']['production']
    } catch {
        Write-Refusal "machine file $Config names no roots.production: $($_.Exception.Message)"
    }
    if ($current -isnot [string] -or -not [System.IO.Path]::IsPathFullyQualified($current)) {
        Write-Refusal "machine file $Config names no roots.production"
    }
    $pointer = [System.IO.Path]::GetFullPath($current).TrimEnd('\')
    $prodRoot = [System.IO.Path]::GetDirectoryName($pointer)
    $name = [System.IO.Path]::GetFileName($pointer)
    try {
        . $tools
        $id = Get-ReleaseJunction $prodRoot $name
        if (-not $id) { throw "$pointer does not exist" }
        $releaseDir = Join-Path $prodRoot "releases\$id"
        $manifest = Read-ReleaseManifest $releaseDir
        if ($manifest['rehearsal']) { throw "$releaseDir is a rehearsal" }
        $problem = Get-ReleaseIntegrityProblem $releaseDir $manifest['tree_digest'] $manifest['venv_digest'] `
            $manifest['caddy']['sha256'] (Get-ReleaseLayout $releaseDir).package
        if ($problem) { throw "$releaseDir is not intact: $problem" }
        $evidence = [ordered]@{
            schema_version = 1
            kind           = 'release'
            repository     = 'Os'
            environment    = 'production'
            current        = $pointer
            root           = Get-PhysicalPath $releaseDir
            tag            = $manifest['tag']
            commit         = $manifest['commit']
            tree_digest    = $manifest['tree_digest']
            state_root     = Get-StateRoot $prodRoot
        }
        if ((Get-ReleaseJunction $prodRoot $name) -cne $id) { throw "$pointer moved while $id was verified" }
    } catch {
        Write-Refusal "no release evidence: $($_.Exception.Message)"
    }
    Write-Output ($evidence | ConvertTo-Json -Compress)
    exit 0
}

function Invoke-Build {
    if ($isRelease) {
        Write-Refusal ("$laneRoot is a materialized release ($RELEASE_MANIFEST): a sealed release never " +
            "builds; its binary is $binaryPath")
    }
    $releaseBuild = $RELEASE_COMMIT_GIVEN
    if ($releaseBuild) {
        if ($ReleaseCommit -cnotmatch '^[0-9a-f]{40}$') {
            Write-Refusal "-ReleaseCommit '$ReleaseCommit' is not a full lowercase commit id"
        }
        if (Test-Path -LiteralPath (Join-Path $laneRoot '.git')) {
            Write-Refusal ("the release build form builds an extracted release tree; $laneRoot is a git " +
                "checkout (use: build)")
        }
    }
    if (-not (Test-Path -LiteralPath $lockPath -PathType Leaf)) {
        Write-Refusal "no Cargo.lock at $lockPath"
    }
    if (-not $targetDir) {
        Write-Refusal "-Config $Config names no machine-local root for the build target"
    }
    $fullTarget = [System.IO.Path]::GetFullPath($targetDir)
    if ($fullTarget.StartsWith($laneRoot.TrimEnd('\') + '\', [System.StringComparison]::OrdinalIgnoreCase)) {
        Write-Refusal "target directory $fullTarget lies inside the lane $laneRoot"
    }
    $cargo = Resolve-Tool 'cargo'
    $rustc = Resolve-Tool 'rustc'
    $git = if ($releaseBuild) { $null } else { Resolve-Tool 'git' }

    $saved = @{}
    foreach ($name in $BUILD_ENV.Keys) {
        $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
    }
    $BUILD_ENV['CARGO_TARGET_DIR'] = $fullTarget
    Push-Location -LiteralPath $crateDir
    try {
        foreach ($name in $BUILD_ENV.Keys) {
            Set-ProcessVariable $name $BUILD_ENV[$name]
        }
        $lockBefore = Get-Sha256 $lockPath
        $rustcVersion = (& $rustc -V 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) { Write-Failure "rustc -V failed: $rustcVersion" }
        $cargoVersion = (& $cargo -V 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) { Write-Failure "cargo -V failed: $cargoVersion" }

        Write-Host "[*] Lane:   $laneRoot"
        Write-Host "[*] Crate:  $crateDir"
        Write-Host "[*] Target: $fullTarget"
        Write-Host "[*] Tools:  $rustcVersion | $cargoVersion"
        & $cargo build --release --offline --frozen --target $TRIPLE
        if ($LASTEXITCODE -ne 0) { Write-Failure "cargo build exited $LASTEXITCODE" }

        $lockAfter = Get-Sha256 $lockPath
        if ($lockAfter -ne $lockBefore) { Write-Failure "Cargo.lock changed during the build" }
        if (-not (Test-Path -LiteralPath $builtBinary -PathType Leaf)) {
            Write-Failure "cargo reported success but $builtBinary is missing"
        }
        $version = (& $builtBinary --version 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) { Write-Failure "$BINARY_NAME --version exited $LASTEXITCODE" }
        if ($releaseBuild) {
            # R2 (PL 2026-11-24): the caller's tag commit; an archive has no work tree to be dirty.
            $commit = $ReleaseCommit
            $dirty = $false
        } else {
            $commit = (& $git -C $laneRoot rev-parse HEAD 2>&1 | Out-String).Trim()
            if ($LASTEXITCODE -ne 0) { Write-Failure "git rev-parse HEAD failed: $commit" }
            $status = & $git -C $laneRoot status --porcelain=v1 --untracked-files=all -- 'os_organism/Epoptis/observer'
            if ($LASTEXITCODE -ne 0) { Write-Failure 'git status of the crate directory failed' }
            $dirty = @(@($status) | Where-Object { $_ }).Count -gt 0
        }
    } finally {
        Pop-Location
        foreach ($name in $saved.Keys) {
            Set-ProcessVariable $name $saved[$name]
        }
    }

    # The release build form places both in the tree, and its target directory
    # (this release's alone) goes. A lane writes both to bin.staging\ and then
    # promotes that directory to bin\ (Move-LaneBin below).
    if ($releaseBuild) {
        # First: without its adapters the tree gets no Observer either.
        Install-LanguageAdapters (Join-Path $laneRoot $TREE_ADAPTERS) $ReleaseCommit
        $placeDir = $treeDir
        [void][System.IO.Directory]::CreateDirectory($placeDir)
    } else {
        $placeDir = "$laneBinDir.staging"
        if (Test-Path -LiteralPath $placeDir) { Remove-Item -LiteralPath $placeDir -Recurse -Force }
        [void][System.IO.Directory]::CreateDirectory($placeDir)
    }
    $placedBinary = Join-Path $placeDir $BINARY_NAME
    $placedReceipt = Join-Path $placeDir $RECEIPT_NAME
    [System.IO.File]::Copy($builtBinary, $placedBinary, $true)
    $receipt = [ordered]@{
        schema            = 1
        crate             = 'epoptis-observer'
        version           = $version
        commit            = $commit
        dirty             = $dirty
        cargo_lock_sha256 = $lockAfter
        binary_sha256     = Get-Sha256 $placedBinary
        toolchain         = [ordered]@{ rustc = $rustcVersion; cargo = $cargoVersion }
        target            = $TRIPLE
        profile           = 'release'
        lane_root         = $laneRoot
        built_at          = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')
    }
    if ($receipt.binary_sha256 -cne (Get-Sha256 $builtBinary)) {
        Write-Failure "the binary placed at $placedBinary differs from cargo's $builtBinary"
    }
    $json = ($receipt | ConvertTo-Json -Depth 3) -replace "`r`n", "`n"
    $temp = "$placedReceipt.tmp"
    [System.IO.File]::WriteAllText($temp, $json + "`n", [System.Text.UTF8Encoding]::new($false))
    [System.IO.File]::Move($temp, $placedReceipt, $true)
    if (-not $releaseBuild) {
        Move-LaneBin $placeDir
        $placedBinary = $binaryPath
        $placedReceipt = $receiptPath
        if ((Get-Sha256 $placedBinary) -cne $receipt.binary_sha256) {
            Write-Failure "the promoted binary $placedBinary is not the one its receipt names"
        }
    }
    if ($releaseBuild) {
        try {
            Remove-Item -LiteralPath $fullTarget -Recurse -Force
        } catch {
            Write-Host "[WARN] the target directory $fullTarget could not be removed: $($_.Exception.Message)" -ForegroundColor Yellow
        }
    }
    Write-Host "[OK] Binary:  $placedBinary"
    Write-Host "[OK] Receipt: $placedReceipt"
    Write-Host "[OK] commit=$commit dirty=$($receipt.dirty) lock=$lockAfter binary=$($receipt.binary_sha256)"
    if (-not $releaseBuild) { Install-LanguageAdapters (Join-Path $laneDir 'adapters') '' }
    exit 0
}

# The instance id for check, start, stop and rebuild-state: -Instance as given, or the
# one machine-file entry whose port is -Port. Only the instance keys and their
# ports are read here; the Observer itself still validates the whole file.
function Resolve-Instance {
    $byPort = $PORT_GIVEN
    $named = -not [string]::IsNullOrWhiteSpace($Instance)
    if ($byPort -and $named) { Write-Refusal "$Verb takes -Instance <id> or -Port <n>, not both" }
    if ($named) { return $Instance }
    if (-not $byPort) { Write-Refusal "$Verb needs -Instance <id> or -Port <n>" }
    if ($Port -lt 1 -or $Port -gt 65535) { Write-Refusal "port $Port is not a TCP port (1..65535)" }
    try {
        $machine = Get-Content -LiteralPath $Config -Raw -ErrorAction Stop | ConvertFrom-Json -AsHashtable
    } catch {
        Write-Refusal "port ${Port}: machine file $Config is not readable JSON: $($_.Exception.Message)"
    }
    $instances = if ($machine -is [System.Collections.IDictionary]) { $machine['instances'] } else { $null }
    if ($instances -isnot [System.Collections.IDictionary]) {
        Write-Refusal "port ${Port}: machine file $Config has no instances object"
    }
    $matched = @(
        foreach ($key in $instances.Keys) {
            $entry = $instances[$key]
            $value = if ($entry -is [System.Collections.IDictionary]) { $entry['port'] } else { $null }
            if (($value -is [long] -or $value -is [int]) -and $value -eq $Port) { $key }
        }
    )
    if ($matched.Count -eq 0) { Write-Refusal "port ${Port}: no instance in $Config has this port" }
    if ($matched.Count -gt 1) {
        Write-Refusal "port ${Port}: instances $($matched -join ', ') in $Config all have this port"
    }
    return $matched[0]
}

# A directory as the file system finally names it (GetFinalPathNameByHandle,
# junctions and other links followed), without the `\\?\` prefix. Throws when
# it cannot be opened.
function Get-PhysicalPath([string]$Path) {
    if (-not ('EpoptisStopEventProbe' -as [type])) { Add-Type -TypeDefinition $STOP_EVENT_PROBE -Language CSharp }
    $final = [EpoptisStopEventProbe]::Canonical($Path)
    if ($final.StartsWith('\\?\UNC\', [System.StringComparison]::OrdinalIgnoreCase)) {
        $final = '\\' + $final.Substring(8)
    } elseif ($final.StartsWith('\\?\')) {
        $final = $final.Substring(4)
    }
    return $final.TrimEnd('\')
}

# F203-02: check, start, stop and rebuild-state act only on an instance of this
# code tree. The instance's launcher_root (the root whose Dependency Reporter
# it collects, a lane root or a production `current`) and this tree (three
# levels above $PSScriptRoot, never the working directory) must be the same
# directory once both are resolved physically, so production passes through
# its `current` junction. Read-only; it runs before the binary is touched.
function Assert-OwnInstance {
    $unchanged = 'nothing was changed'
    try {
        $machine = Get-Content -LiteralPath $Config -Raw -ErrorAction Stop | ConvertFrom-Json -AsHashtable
    } catch {
        Write-Refusal "instance ${Instance}: machine file $Config is not readable JSON ($($_.Exception.Message)); $unchanged"
    }
    $instances = if ($machine -is [System.Collections.IDictionary]) { $machine['instances'] } else { $null }
    $entry = if ($instances -is [System.Collections.IDictionary] -and $instances.Contains($Instance)) {
        $instances[$Instance]
    } else { $null }
    if ($entry -isnot [System.Collections.IDictionary]) {
        Write-Refusal "instance $Instance is not an entry of instances in $Config, so it names no launcher_root; $unchanged"
    }
    $launcherRoot = if ($entry.Contains('launcher_root')) { $entry['launcher_root'] } else { $null }
    if ($launcherRoot -isnot [string] -or -not [System.IO.Path]::IsPathFullyQualified($launcherRoot)) {
        $shown = if ($null -eq $launcherRoot) { 'missing' } else { "'$launcherRoot' is not a fully qualified path" }
        Write-Refusal "instance $Instance has no valid launcher_root in $Config ($shown); $unchanged"
    }
    try {
        $physicalLauncher = Get-PhysicalPath $launcherRoot
    } catch {
        Write-Refusal "instance ${Instance}: its launcher_root $launcherRoot cannot be resolved ($($_.Exception.Message)); $unchanged"
    }
    try {
        $physicalTree = Get-PhysicalPath $laneRoot
    } catch {
        Write-Refusal "instance ${Instance}: this tree $laneRoot cannot be resolved ($($_.Exception.Message)); $unchanged"
    }
    if (-not [string]::Equals($physicalLauncher, $physicalTree, [System.StringComparison]::OrdinalIgnoreCase)) {
        Write-Refusal "instance $Instance belongs to $launcherRoot, not to this tree $laneRoot; $unchanged"
    }
}

# A lane build is current only if git proves it: see "Build currency" above.
# Whatever cannot be verified is refused like a stale build.
function Assert-CurrentBuild([System.Collections.IDictionary]$Receipt) {
    $command = "pwsh -NoProfile -File `"$PSCommandPath`" build -Config `"$([System.IO.Path]::GetFullPath($Config))`""
    $refuse = { param([string]$Why) Write-Refusal "the lane build is not current: $Why; build it: $command" }
    $commit = $Receipt['commit']
    if ($commit -isnot [string] -or $commit -cnotmatch '^[0-9a-f]{40}$') {
        & $refuse "its receipt names no full commit id ('$commit')"
    }
    if ($Receipt['dirty'] -isnot [bool] -or $Receipt['dirty']) {
        & $refuse "it was built from uncommitted changes (receipt commit $commit, dirty=$($Receipt['dirty']))"
    }
    $git = Resolve-Tool 'git'
    # One line per path; git's own message is the reason when it fails.
    $read = {
        param([string]$What, [string[]]$Arguments)
        $output = @(& $git --no-optional-locks -C $laneRoot @Arguments 2>&1)
        if ($LASTEXITCODE -ne 0) {
            $said = ($output | ForEach-Object { "$_".Trim() } | Where-Object { $_ }) -join ' '
            & $refuse "$What ($said)"
        }
        $output | Where-Object { $_ -isnot [System.Management.Automation.ErrorRecord] -and $_ }
    }
    $null = & $read "its receipt commit $commit is not known in $laneRoot" @('cat-file', '-e', "$commit^{commit}")
    $committed = @(& $read "commit $commit cannot be compared with HEAD" (
            @('diff-tree', '-r', '--name-only', '--no-renames', $commit, 'HEAD', '--') + $BUILD_INPUTS))
    $pending = @(& $read 'the working tree cannot be compared with HEAD' (
            @('status', '--porcelain=v1', '--no-renames', '--untracked-files=all', '--') + $BUILD_INPUTS) |
        ForEach-Object { $_.Substring(3) })
    $changes = @(
        if ($committed.Count) { "$($committed.Count) committed: $(($committed | Select-Object -First 3) -join ', ')" }
        if ($pending.Count) { "$($pending.Count) uncommitted: $(($pending | Select-Object -First 3) -join ', ')" }
    )
    if ($changes.Count) { & $refuse "its inputs changed since commit $commit ($($changes -join '; '))" }
}

# The checks check, start, stop, rebuild-state and probe share: an instance (of
# this tree, except for probe), and the binary that the receipt of the last
# build names, built from this lane's Cargo.lock; for a lane's check and start
# also that this build is current. Returns the receipt.
function Assert-BuiltObserver {
    $script:Instance = Resolve-Instance
    # probe alone may ask about another tree's instance: the release fence
    # proves an outgoing release's Observer absent with the running tool's own
    # lane command, and probe starts, signals and writes nothing.
    if ($Verb -ne 'probe') { Assert-OwnInstance }
    if (-not (Test-Path -LiteralPath $binaryPath -PathType Leaf)) {
        Write-Refusal "no binary at $binaryPath; $rebuildHint"
    }
    if (-not (Test-Path -LiteralPath $receiptPath -PathType Leaf)) {
        Write-Refusal "no build receipt at $receiptPath; $rebuildHint"
    }
    try {
        # No -DateKind (PowerShell 7.5+): `built_at` may come back as a
        # DateTime, which only the banner below shows; it is formatted back.
        $receipt = Get-Content -LiteralPath $receiptPath -Raw | ConvertFrom-Json -AsHashtable
    } catch {
        Write-Refusal "build receipt $receiptPath is not JSON: $($_.Exception.Message)"
    }
    if ($receipt -isnot [System.Collections.IDictionary]) {
        Write-Refusal "build receipt $receiptPath is not a JSON object"
    }
    $keys = (@($receipt.Keys) | Sort-Object) -join ','
    if ($keys -cne (($RECEIPT_KEYS | Sort-Object) -join ',')) {
        Write-Refusal "build receipt $receiptPath has keys [$keys]; $rebuildHint"
    }
    # Before the lock hash: a changed Cargo.lock is one of the stale inputs.
    if (-not $isRelease -and $Verb -in 'check', 'start') { Assert-CurrentBuild $receipt }
    $lock = Get-Sha256 $lockPath
    if ($receipt['cargo_lock_sha256'] -cne $lock) {
        Write-Refusal ("build receipt lock hash $($receipt['cargo_lock_sha256']) differs from " +
            "$lockPath ($lock); $rebuildHint")
    }
    $binary = Get-Sha256 $binaryPath
    if ($receipt['binary_sha256'] -cne $binary) {
        Write-Refusal "binary $binaryPath ($binary) is not the one the receipt names; $rebuildHint"
    }
    if ($isRelease) {
        # The receipt must name the commit this release was materialized from.
        try {
            $manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json -AsHashtable
        } catch {
            Write-Refusal "release manifest $manifestPath is not JSON: $($_.Exception.Message)"
        }
        $released = if ($manifest -is [System.Collections.IDictionary]) { $manifest['commit'] } else { $null }
        if ($released -isnot [string] -or $released -cnotmatch '^[0-9a-f]{40}$') {
            Write-Refusal "release manifest $manifestPath names no commit"
        }
        if ($receipt['commit'] -cne $released) {
            Write-Refusal ("build receipt $receiptPath names commit $($receipt['commit']), but the release " +
                "$manifestPath is $released; $rebuildHint")
        }
    }
    $builtAt = $receipt['built_at']
    if ($builtAt -is [datetime]) {
        $builtAt = $builtAt.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    }
    Write-Host "[*] Observer: $binaryPath"
    Write-Host "[*] Built:    commit=$($receipt['commit']) dirty=$($receipt['dirty']) at $builtAt"
    return $receipt
}

function Invoke-Start {
    $null = Assert-BuiltObserver
    Write-Host ("[*] Run:      instance=$Instance config=$Config " +
        "(end it with Ctrl+C here, or from another terminal: Invoke-Observer.ps1 stop -Instance $Instance)")
    & $binaryPath run --config $Config --instance $Instance
    exit $LASTEXITCODE
}

function Invoke-Stop {
    $null = Assert-BuiltObserver
    Write-Host "[*] Stop:     instance=$Instance config=$Config"
    & $binaryPath stop --config $Config --instance $Instance
    exit $LASTEXITCODE
}

function Invoke-RebuildState {
    $null = Assert-BuiltObserver
    Write-Host "[*] Rebuild:  instance=$Instance config=$Config"
    & $binaryPath rebuild-state --config $Config --instance $Instance
    exit $LASTEXITCODE
}

function Invoke-Check {
    $null = Assert-BuiltObserver
    $portText = if ($PORT_GIVEN) { " port=$Port" } else { '' }
    Write-Host "[OK] check: instance=$Instance$portText binary verified"
    exit 0
}

# probe: the release fence's question, read-only. The stop event
# is opened for SYNCHRONIZE only -- never set -- under the name the Observer
# gives it (`epoptis-observer` stop.rs: `Local\epoptis-observer-stop-` + the
# 16-hex FNV-1a 64 of the canonical, lowercased state directory, the hash
# of state/lock.rs). The canonical form is what Rust's fs::canonicalize
# returns on Windows: GetFinalPathNameByHandle, `\\?\` prefix included. The
# same Canonical serves the instance ownership check (Get-PhysicalPath).
$STOP_EVENT_PROBE = @'
using System;
using System.Runtime.InteropServices;
using System.Text;

public static class EpoptisStopEventProbe {
    const uint SYNCHRONIZE = 0x00100000;
    const uint FILE_FLAG_BACKUP_SEMANTICS = 0x02000000;
    const uint OPEN_EXISTING = 3;
    const uint SHARE_ALL = 7;
    const int ERROR_FILE_NOT_FOUND = 2;

    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern IntPtr OpenEventW(uint access, bool inherit, string name);
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern IntPtr CreateFileW(string name, uint access, uint share, IntPtr security, uint disposition, uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern uint GetFinalPathNameByHandleW(IntPtr handle, StringBuilder path, uint length, uint flags);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool CloseHandle(IntPtr handle);

    public static string Canonical(string directory) {
        IntPtr handle = CreateFileW(directory, 0, SHARE_ALL, IntPtr.Zero, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, IntPtr.Zero);
        if (handle == new IntPtr(-1)) { throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error()); }
        try {
            var path = new StringBuilder(1024);
            uint length = GetFinalPathNameByHandleW(handle, path, (uint)path.Capacity, 0);
            if (length == 0 || length >= path.Capacity) { throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error()); }
            return path.ToString();
        } finally { CloseHandle(handle); }
    }

    public static string EventName(string canonical) {
        ulong hash = 0xcbf29ce484222325UL;
        foreach (byte value in Encoding.UTF8.GetBytes(canonical.ToLowerInvariant())) {
            hash ^= value;
            hash = unchecked(hash * 0x00000100000001b3UL);
        }
        return "Local\\epoptis-observer-stop-" + hash.ToString("x16");
    }

    // 1 the event exists, 0 it does not, otherwise the negated Win32 error.
    public static int Exists(string name) {
        IntPtr handle = OpenEventW(SYNCHRONIZE, false, name);
        if (handle == IntPtr.Zero) {
            int error = Marshal.GetLastWin32Error();
            return error == ERROR_FILE_NOT_FOUND ? 0 : -error;
        }
        CloseHandle(handle);
        return 1;
    }
}
'@

# The instance's state directory as the machine file names it (the Observer
# itself validates the whole file again in `control`).
function Get-InstanceStateDir {
    try {
        $machine = Get-Content -LiteralPath $Config -Raw -ErrorAction Stop | ConvertFrom-Json -AsHashtable
        $entry = $machine['instances'][$Instance]
        $dir = $entry['state_dir']
    } catch {
        return $null
    }
    if ($dir -isnot [string] -or [string]::IsNullOrWhiteSpace($dir)) { return $null }
    return $dir
}

function Invoke-Probe {
    $null = Assert-BuiltObserver
    $portText = if ($PORT_GIVEN) { " port=$Port" } else { '' }
    $head = "[probe] instance=$Instance$portText"
    $cannotTell = {
        param([string]$Why)
        Write-Host "$head cannot tell: $Why"
        exit 5
    }
    $stateDir = Get-InstanceStateDir
    if (-not $stateDir) { & $cannotTell "no state_dir for instances.$Instance in $Config" }

    # 1. The control pipe, asked `status` (a read; nothing is queued or written).
    $answer = @(& $binaryPath control --config $Config --instance $Instance --action status 2>&1 | ForEach-Object { "$_" })
    $control = $LASTEXITCODE
    $last = @($answer | Where-Object { $_.Trim() }) | Select-Object -Last 1
    if ($control -in 0, 6, 7) {
        Write-Host "$head running: its control pipe answered ($last)"
        exit 0
    }
    if ($control -ne 4) { & $cannotTell "control exited $control ($last)" }

    # 2. The stop event: the evidence on which `stop` reports "not running".
    if (-not (Test-Path -LiteralPath $stateDir -PathType Container)) {
        Write-Host "$head not running: no control pipe, and no state directory $stateDir"
        exit 4
    }
    try {
        if (-not ('EpoptisStopEventProbe' -as [type])) { Add-Type -TypeDefinition $STOP_EVENT_PROBE -Language CSharp }
        $name = [EpoptisStopEventProbe]::EventName([EpoptisStopEventProbe]::Canonical($stateDir))
        $exists = [EpoptisStopEventProbe]::Exists($name)
    } catch {
        & $cannotTell "the stop event of $stateDir cannot be looked up: $($_.Exception.Message)"
    }
    if ($exists -eq 1) {
        Write-Host "$head running: no control pipe, but its stop event $name exists (starting or shutting down)"
        exit 0
    }
    if ($exists -ne 0) { & $cannotTell "opening the stop event $name failed with Win32 error $(-$exists)" }
    Write-Host "$head not running: no control pipe and no stop event ($name) for $stateDir"
    exit 4
}

switch ($Verb) {
    'build' { Invoke-Build }
    'check' { Invoke-Check }
    'probe' { Invoke-Probe }
    'start' { Invoke-Start }
    'stop' { Invoke-Stop }
    'rebuild-state' { Invoke-RebuildState }
    'stage-adapters' { Invoke-StageAdapters }
    'release-evidence' { Invoke-ReleaseEvidence }
}
