<#
.SYNOPSIS
  Operator helper for the E3 LLMAC. Wraps ONLY the official CLI
  (python -m Gepetto.E3.llmac); it never touches the CLI internals.

.DESCRIPTION
  Two subcommands:

    llmac-run.ps1 new <snapshot-path>
      Runs prepare-prp and prints the run_event_id (UUID) + launch
      instruction prominently, so the operator can start the runtime.

    llmac-run.ps1 ingest <uuid> <wrapper-id>
      scp's the two evidence files for <wrapper-id> from spark-509a into
      D:\Lab.evidence\incoming\llmac, then runs attach-evidence -> execute-prp ->
      status. Any failing step is a HARD STOP with the full error.

  Assumes the SSH tunnel to spark-509a is already up.

  Overridable via environment (defaults in parens):
    LLMAC_REMOTE_HOST  (gepetto@spark-509a)  scp source host / tunnel alias
    LLMAC_REMOTE_DIR   (gate-capture/ap2b)   remote capture directory
    LLMAC_CLI          (uv run --locked python -m Gepetto.E3.llmac)
    LLMAC_SCP          (scp)                 scp executable (shimmed in tests)
    LLMAC_TRANSFER_DIR (D:\Lab.evidence\incoming\llmac)  local landing dir for scp
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('new', 'ingest')]
    [string]$Command,

    [Parameter(Position = 1)]
    [string]$Arg1,

    [Parameter(Position = 2)]
    [string]$Arg2
)

$ErrorActionPreference = 'Stop'

$RepoRoot   = Split-Path $PSScriptRoot -Parent
$TransferDir = if ($env:LLMAC_TRANSFER_DIR) { $env:LLMAC_TRANSFER_DIR } else { 'D:\Lab.evidence\incoming\llmac' }
$RemoteHost = if ($env:LLMAC_REMOTE_HOST) { $env:LLMAC_REMOTE_HOST } else { 'gepetto@spark-509a' }
$RemoteDir  = if ($env:LLMAC_REMOTE_DIR)  { $env:LLMAC_REMOTE_DIR }  else { 'gate-capture/ap2b' }
$ScpExe     = if ($env:LLMAC_SCP) { $env:LLMAC_SCP } else { 'scp' }

function Get-CliInvocation {
    # Flat array @(exe, prefixArgs...). LLMAC_CLI (a single executable) overrides for tests.
    if ($env:LLMAC_CLI) {
        return @($env:LLMAC_CLI)
    }
    return @('uv', 'run', '--locked', 'python', '-m', 'Gepetto.E3.llmac')
}

function Invoke-Cli {
    param([Parameter(Mandatory)][string[]]$CliArgs, [Parameter(Mandatory)][string]$Step)
    $inv = @(Get-CliInvocation)
    $exe = $inv[0]
    $prefix = @()
    if ($inv.Count -gt 1) { $prefix = $inv[1..($inv.Count - 1)] }
    $all = $prefix + $CliArgs
    Push-Location $RepoRoot
    $env:PYTHONPATH = $RepoRoot
    try {
        $output = & $exe @all 2>&1
    } finally {
        Pop-Location
    }
    $text = ($output | Out-String)
    if ($LASTEXITCODE -ne 0) {
        throw "STEP FAILED [$Step] (exit $LASTEXITCODE):`n$text"
    }
    return $text
}

function Invoke-Scp {
    param([Parameter(Mandatory)][string]$RemotePattern, [Parameter(Mandatory)][string]$Step)
    $src = "{0}:{1}" -f $RemoteHost, $RemotePattern
    $output = & $ScpExe $src $TransferDir 2>&1
    $text = ($output | Out-String)
    if ($LASTEXITCODE -ne 0) {
        throw "STEP FAILED [$Step] (scp exit $LASTEXITCODE):`n$text"
    }
    return $text
}

function Write-Banner {
    param([string[]]$Lines)
    $bar = '=' * 68
    Write-Host $bar
    foreach ($line in $Lines) { Write-Host $line }
    Write-Host $bar
}

function Invoke-New {
    param([string]$SnapshotPath)
    if (-not $SnapshotPath) { throw "usage: llmac-run.ps1 new <snapshot-path>" }
    if (-not (Test-Path $SnapshotPath)) { throw "snapshot not found: $SnapshotPath" }

    $out = Invoke-Cli -Step 'prepare-prp' -CliArgs @('prepare-prp', $SnapshotPath)
    Write-Host $out

    $resultLine = ($out -split "`n" | Where-Object { $_ -match '^RESULT\s' } | Select-Object -Last 1)
    if (-not $resultLine) { throw "prepare-prp produced no RESULT line:`n$out" }
    $uuid = ($resultLine.Trim() -split '\s+')[-1]

    $launch = ($out -split "`n" | Where-Object { $_ -match 'launch procedure|endpoint|readiness budget' })
    Write-Banner -Lines (@(
            "RUN READY TO LAUNCH",
            "run_event_id : $uuid",
            "") + $launch + @(
            "",
            "Next: start the runtime, then:",
            "  .\tools\llmac-run.ps1 ingest $uuid <wrapper-id>"))
    return $uuid
}

function Invoke-Ingest {
    param([string]$Uuid, [string]$WrapperId)
    if (-not $Uuid -or -not $WrapperId) {
        throw "usage: llmac-run.ps1 ingest <uuid> <wrapper-id>"
    }
    if (-not (Test-Path $TransferDir)) { New-Item -ItemType Directory -Path $TransferDir | Out-Null }

    Write-Host "[1/4] scp evidence for wrapper-id '$WrapperId' from $RemoteHost ..."
    Invoke-Scp -Step 'scp:init-log' -RemotePattern ("{0}/runtime-init-*-{1}.log" -f $RemoteDir, $WrapperId) | Out-Null
    Invoke-Scp -Step 'scp:device-state' -RemotePattern ("{0}/device-state-{1}.json" -f $RemoteDir, $WrapperId) | Out-Null

    $logMatches = @(Get-ChildItem -Path $TransferDir -Filter ("runtime-init-*-{0}.log" -f $WrapperId))
    if ($logMatches.Count -ne 1) {
        throw "STEP FAILED [resolve:init-log]: expected exactly 1 runtime-init-*-$WrapperId.log in $TransferDir, found $($logMatches.Count)"
    }
    $logPath = $logMatches[0].FullName
    $devicePath = Join-Path $TransferDir ("device-state-{0}.json" -f $WrapperId)
    if (-not (Test-Path $devicePath)) {
        throw "STEP FAILED [resolve:device-state]: not found after scp: $devicePath"
    }

    Write-Host "[2/4] attach-evidence ..."
    Write-Host (Invoke-Cli -Step 'attach-evidence' -CliArgs @('attach-evidence', $Uuid, $logPath, $devicePath))

    Write-Host "[3/4] execute-prp ..."
    Write-Host (Invoke-Cli -Step 'execute-prp' -CliArgs @('execute-prp', $Uuid))

    Write-Host "[4/4] status ..."
    Write-Host (Invoke-Cli -Step 'status' -CliArgs @('status'))
}

switch ($Command) {
    'new'    { Invoke-New   -SnapshotPath $Arg1 | Out-Null }
    'ingest' { Invoke-Ingest -Uuid $Arg1 -WrapperId $Arg2 }
}
