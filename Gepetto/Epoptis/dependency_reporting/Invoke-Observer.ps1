<#
.SYNOPSIS
    Lane command for the Epoptis Observer (BL-192 AP-1, AP-6a): build it, start
    it in this terminal, stop it from another one, or rebuild its state.

.DESCRIPTION
    The lane is the checkout this file lives in (three levels above it). Its
    Observer crate is Gepetto\Epoptis\observer.

    build   Builds the crate in the release profile under the rules of the
            Observer FACT_SHEET "Commands": run from the crate directory (so its
            rust-toolchain.toml selects the toolchain), RUSTUP_AUTO_INSTALL=0,
            --offline --frozen, --target x86_64-pc-windows-msvc, RUSTC_WRAPPER
            and RUSTFLAGS unset, and a short CARGO_TARGET_DIR outside the
            repository:

                <lane drive>\Temp\epoptis-observer\<first 12 hex of sha256(lane root)>

            Beside the binary it writes epoptis-observer.receipt.json: commit,
            dirty flag (of the crate directory), Cargo.lock sha256, binary
            sha256, toolchain, target, profile, lane root and time. The caller's
            environment is restored afterwards.

    start   Never builds. Refuses when the binary or its receipt is missing or
            unreadable, when the receipt's Cargo.lock sha256 differs from the
            lane's Cargo.lock, or when the binary's sha256 differs from the
            receipt. Then runs

                epoptis-observer run --config <Config> --instance <Instance>

            in the foreground of THIS terminal (no service, no detached
            process) until it is ended, and returns its exit code. Two ways
            end an instance: Ctrl+C in this terminal (or closing it), or the
            stop verb from another terminal. -Instance is required; -Config
            defaults to the machine file.

    stop    Never builds; the same refusals as start. Then runs

                epoptis-observer stop --config <Config> --instance <Instance>

            which signals that instance's orderly shutdown (an active
            collection included) and waits until it is gone; it never ends a
            process itself. Prints the Observer's line and returns its exit
            code unchanged: 0 stopped, 4 not running, 5 did not end within
            30 s, 1 configuration or OS error. No retry, no fallback.

    rebuild-state
            The operator verb that clears an AUTO_PAUSED state. Never builds;
            the same refusals as start. Then runs

                epoptis-observer rebuild-state --config <Config> --instance <Instance>

            and returns its exit code (3 while a live Observer holds the
            instance's state directory).

    Exit codes: 0 success (start, stop, rebuild-state: the Observer's own
    code), 1 build or tool failure, 2 refused (missing argument, binary,
    receipt or hash mismatch, or PowerShell older than 7.1: every verb needs
    the .NET 5 SHA256.HashData of the lane key, and the refusal names the
    required and the found version).

.EXAMPLE
    pwsh -NoProfile -File D:\Gepetto_Os\Gepetto\Epoptis\dependency_reporting\Invoke-Observer.ps1 build

.EXAMPLE
    pwsh -NoProfile -File D:\Gepetto_Os\Gepetto\Epoptis\dependency_reporting\Invoke-Observer.ps1 start -Instance lane-1

.EXAMPLE
    pwsh -NoProfile -File D:\Gepetto_Os\Gepetto\Epoptis\dependency_reporting\Invoke-Observer.ps1 stop -Instance lane-1

.EXAMPLE
    pwsh -NoProfile -File D:\Gepetto_Os\Gepetto\Epoptis\dependency_reporting\Invoke-Observer.ps1 rebuild-state -Instance lane-1
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory, Position = 0)]
    [ValidateSet('build', 'start', 'stop', 'rebuild-state')]
    [string]$Verb,

    [string]$Instance,

    [string]$Config = 'D:\Gepetto_Local\machine-config\observer.local.json'
)

Set-StrictMode -Version 3.0
$ErrorActionPreference = 'Stop'

# The lowest PowerShell every verb runs on: the lane key below uses the static
# SHA256.HashData (.NET 5, PowerShell 7.1). Checked first, so an older host
# gets this line instead of a misleading method or parameter error.
$MIN_POWERSHELL = [version]'7.1'
if ($PSVersionTable.PSVersion -lt $MIN_POWERSHELL) {
    Write-Host ("[BLOCKED] Invoke-Observer.ps1 needs PowerShell $MIN_POWERSHELL or later (pwsh); " +
        "this is $($PSVersionTable.PSEdition) PowerShell $($PSVersionTable.PSVersion)") -ForegroundColor Red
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
}

$laneRoot = (Get-Item -LiteralPath $PSScriptRoot).Parent.Parent.Parent.FullName
$crateDir = Join-Path $laneRoot 'Gepetto\Epoptis\observer'
$lockPath = Join-Path $crateDir 'Cargo.lock'
$laneKey = -join ([System.Security.Cryptography.SHA256]::HashData(
        [System.Text.Encoding]::UTF8.GetBytes($laneRoot.ToLowerInvariant())) |
    Select-Object -First 6 | ForEach-Object { $_.ToString('x2') })
$targetDir = Join-Path ([System.IO.Path]::GetPathRoot($laneRoot)) "Temp\epoptis-observer\$laneKey"
$outDir = Join-Path $targetDir "$TRIPLE\release"
$binaryPath = Join-Path $outDir $BINARY_NAME
$receiptPath = Join-Path $outDir $RECEIPT_NAME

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

function Invoke-Build {
    if (-not (Test-Path -LiteralPath $lockPath -PathType Leaf)) {
        Write-Refusal "no Cargo.lock at $lockPath"
    }
    $fullTarget = [System.IO.Path]::GetFullPath($targetDir)
    if ($fullTarget.StartsWith($laneRoot.TrimEnd('\') + '\', [System.StringComparison]::OrdinalIgnoreCase)) {
        Write-Refusal "target directory $fullTarget lies inside the lane $laneRoot"
    }
    $cargo = Resolve-Tool 'cargo'
    $rustc = Resolve-Tool 'rustc'
    $git = Resolve-Tool 'git'

    $saved = @{}
    foreach ($name in $BUILD_ENV.Keys) {
        $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
    }
    $BUILD_ENV['CARGO_TARGET_DIR'] = $fullTarget
    Push-Location -LiteralPath $crateDir
    try {
        foreach ($name in $BUILD_ENV.Keys) {
            [Environment]::SetEnvironmentVariable($name, $BUILD_ENV[$name], 'Process')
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
        if (-not (Test-Path -LiteralPath $binaryPath -PathType Leaf)) {
            Write-Failure "cargo reported success but $binaryPath is missing"
        }
        $version = (& $binaryPath --version 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) { Write-Failure "$BINARY_NAME --version exited $LASTEXITCODE" }
        $commit = (& $git -C $laneRoot rev-parse HEAD 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) { Write-Failure "git rev-parse HEAD failed: $commit" }
        $status = & $git -C $laneRoot status --porcelain=v1 --untracked-files=all -- 'Gepetto/Epoptis/observer'
        if ($LASTEXITCODE -ne 0) { Write-Failure 'git status of the crate directory failed' }
    } finally {
        Pop-Location
        foreach ($name in $saved.Keys) {
            [Environment]::SetEnvironmentVariable($name, $saved[$name], 'Process')
        }
    }

    $receipt = [ordered]@{
        schema            = 1
        crate             = 'epoptis-observer'
        version           = $version
        commit            = $commit
        dirty             = @(@($status) | Where-Object { $_ }).Count -gt 0
        cargo_lock_sha256 = $lockAfter
        binary_sha256     = Get-Sha256 $binaryPath
        toolchain         = [ordered]@{ rustc = $rustcVersion; cargo = $cargoVersion }
        target            = $TRIPLE
        profile           = 'release'
        lane_root         = $laneRoot
        built_at          = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')
    }
    $json = ($receipt | ConvertTo-Json -Depth 3) -replace "`r`n", "`n"
    $temp = "$receiptPath.tmp"
    [System.IO.File]::WriteAllText($temp, $json + "`n", [System.Text.UTF8Encoding]::new($false))
    [System.IO.File]::Move($temp, $receiptPath, $true)
    Write-Host "[OK] Binary:  $binaryPath"
    Write-Host "[OK] Receipt: $receiptPath"
    Write-Host "[OK] commit=$commit dirty=$($receipt.dirty) lock=$lockAfter binary=$($receipt.binary_sha256)"
    exit 0
}

# The checks start and rebuild-state share: an instance, and the binary that the
# receipt of the last build names, built from this lane's Cargo.lock. Returns the
# receipt.
function Assert-BuiltObserver {
    if ([string]::IsNullOrWhiteSpace($Instance)) { Write-Refusal "$Verb needs -Instance <id>" }
    if (-not (Test-Path -LiteralPath $binaryPath -PathType Leaf)) {
        Write-Refusal "no binary at $binaryPath; run: build"
    }
    if (-not (Test-Path -LiteralPath $receiptPath -PathType Leaf)) {
        Write-Refusal "no build receipt at $receiptPath; run: build"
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
        Write-Refusal "build receipt $receiptPath has keys [$keys]; run: build"
    }
    $lock = Get-Sha256 $lockPath
    if ($receipt['cargo_lock_sha256'] -cne $lock) {
        Write-Refusal ("build receipt lock hash $($receipt['cargo_lock_sha256']) differs from " +
            "$lockPath ($lock); run: build")
    }
    $binary = Get-Sha256 $binaryPath
    if ($receipt['binary_sha256'] -cne $binary) {
        Write-Refusal "binary $binaryPath ($binary) is not the one the receipt names; run: build"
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

switch ($Verb) {
    'build' { Invoke-Build }
    'start' { Invoke-Start }
    'stop' { Invoke-Stop }
    'rebuild-state' { Invoke-RebuildState }
}
