<#
---
Header_Standard: "V1.4"
Title: "Gepetto Workbench Setup"
DocType: "Code"
CodeType: "Script"
System: "Gepetto"
Component: "Gepetto.Setup"
FilePath: "Gepetto/setup.ps1"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Created_Date: "2026-03-03"
Maturity: "3 - Stable"
Status: "Active"
Summary: >
  Bootstrap script for Gepetto Workbench. Checks system prerequisites,
  offers winget-based auto-install, syncs dependencies via uv,
  copies config template, creates runtime directories.
  Two modes: Interactive (winget available) or Diagnostic (print-only).
  Golden Path: pwsh -ExecutionPolicy Bypass -File .\setup.ps1
Version: "2.0.0"
DocID: "setup-ps1-2026-0303-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "file:Gepetto/config/runtime.json"
  - "file:pyproject.toml"
  - "file:uv.lock"
Phase: "2.11.1"
Contract: "Portability Contract rules 5, 6, 7"
---

Purpose: Bootstrap for Gepetto Workbench (system checks, auto-install, uv sync, config, dirs).
Run: pwsh -ExecutionPolicy Bypass -File .\setup.ps1
Flags: -CheckUpdates  — check for newer versions of installed tools (opt-in, requires winget)
Requires: PowerShell 7.4+.
#>

#Requires -Version 7.4

param(
    [switch]$CheckUpdates,
    # Linked (lane-2) worktrees own no .venv and must never run uv (D23). This
    # skips every prerequisite/sync step and does only config templates + dirs.
    [switch]$ConfigOnly
)

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# ============================================================================
# BundleRoot Resolution
# ============================================================================

$BundleRoot = $PSScriptRoot
$RepoRoot = Split-Path $BundleRoot -Parent   # repo root — uv project root (.venv + pyproject)
$MarkerFile = Join-Path (Join-Path $BundleRoot "config") "runtime.json"

if (-not (Test-Path $MarkerFile)) {
    Write-Host "[FATAL] Marker file not found: $MarkerFile" -ForegroundColor Red
    Write-Host "        setup.ps1 must be run from BundleRoot (<RepoRoot>\Gepetto\)." -ForegroundColor Red
    Write-Host "        Expected: $MarkerFile" -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  Gepetto Workbench Setup v2.0" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "  BundleRoot: $BundleRoot" -ForegroundColor Gray
Write-Host ""

# ============================================================================
# Setup Log
# ============================================================================

$LogDir = Join-Path (Join-Path $BundleRoot "var") "log"
if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
}
$LogFile = Join-Path $LogDir "setup.log"

function Write-Log($msg) {
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    "$ts  $msg" | Out-File -FilePath $LogFile -Append -Encoding UTF8
}

Write-Log "=== Gepetto Setup v2.0 started ==="
Write-Log "BundleRoot: $BundleRoot"
Write-Log "PowerShell: $($PSVersionTable.PSVersion)"
Write-Log "CheckUpdates: $CheckUpdates"

# ============================================================================
# Section A — Helper Functions
# ============================================================================

# Tracking lists for summary
$script:BlockingWarns = @()
$script:Warns = @()
$script:Infos = @()
$script:EnvReport = @{}

function Refresh-Path {
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [System.Environment]::GetEnvironmentVariable("Path", "User")
}

function Test-MinVersion([string]$Current, [string]$Minimum) {
    # Compare Major.Minor version strings. Returns $true if Current >= Minimum.
    # Robust: extracts only first two numeric parts, ignores suffixes like -nightly, -rc1, etc.
    if ($Current -match '^(\d+)\.(\d+)') {
        $cMajor = [int]$Matches[1]; $cMinor = [int]$Matches[2]
    } else { return $false }
    if ($Minimum -match '^(\d+)\.(\d+)') {
        $mMajor = [int]$Matches[1]; $mMinor = [int]$Matches[2]
    } else { return $false }
    if ($cMajor -gt $mMajor) { return $true }
    if ($cMajor -lt $mMajor) { return $false }
    return $cMinor -ge $mMinor
}

function Request-UserApproval([string]$Prompt) {
    Write-Host "  $Prompt " -ForegroundColor Yellow -NoNewline
    $response = Read-Host "[Y/N]"
    return ($response -match '^[Yy]')
}

function Invoke-WingetInstall([string]$PackageId, [string]$Location, [string]$Version) {
    Write-Host "  [..] Installing $PackageId..." -ForegroundColor Yellow
    Write-Host "       (If winget hangs: Ctrl+C, then re-run setup.ps1)" -ForegroundColor Gray
    Write-Log "winget install: $PackageId"

    $wgArgs = @(
        "install", "--id", $PackageId,
        "--accept-source-agreements",
        "--accept-package-agreements",
        "--silent"
    )
    # Portable packages (e.g. CaddyServer.Caddy) must land on the path Gepetto already
    # resolves from runtime.json, not wherever winget would default to. Callers that
    # pass no -Location keep the previous behaviour unchanged.
    if ($Location) {
        $wgArgs += @("--location", $Location)
        Write-Log "winget install location: $Location"
    }
    # Pinning the version makes provisioning reproducible: a fresh machine gets the
    # version this repo was verified against, not whatever is current that day.
    # Callers that pass no -Version keep resolving to the package's latest.
    if ($Version) {
        $wgArgs += @("--version", $Version)
        Write-Log "winget install version: $Version"
    }

    $proc = Start-Process -FilePath "winget" -ArgumentList $wgArgs -NoNewWindow -Wait -PassThru

    $exitCode = $proc.ExitCode
    Write-Log "winget exit code: $exitCode for $PackageId"

    if ($exitCode -ne 0) {
        Write-Host "  [FAIL] winget exited with code $exitCode." -ForegroundColor Red
        Write-Host "         Try: winget source update" -ForegroundColor Gray
        Write-Host "         Then: winget install --id $PackageId" -ForegroundColor Gray
        Write-Log "FAIL: winget install $PackageId (exit $exitCode)"
        return $false
    }

    Write-Host "  [..] Refreshing PATH..." -ForegroundColor Yellow
    Refresh-Path
    return $true
}

function Show-AvailableUpdates {
    # Run 'winget upgrade' once, filter output for tracked tool keywords, display to user.
    # No automatic parsing/matching — just honest, transparent output.
    # Returns $true if winget ran successfully, $false otherwise.
    $trackedKeywords = @("Python.Python", "OpenJS.NodeJS", "Git.Git",
                         "Microsoft.WindowsTerminal", "Microsoft.PowerShell",
                         "CaddyServer.Caddy")

    try {
        Write-Host "  [..] Checking for available updates..." -ForegroundColor Yellow
        Write-Log "Running winget upgrade (global check)"
        $output = & winget upgrade --source winget 2>$null
        $wgExit = $LASTEXITCODE

        # Save full output to log
        $wgLog = Join-Path $LogDir "winget_upgrade.log"
        $output | Out-File -FilePath $wgLog -Encoding UTF8
        Write-Log "winget upgrade output saved to $wgLog (exit $wgExit)"

        if (-not $output) {
            Write-Host "  [INFO] winget returned no output — update check skipped" -ForegroundColor Yellow
            return $false
        }

        # Filter lines matching tracked keywords
        $matchedLines = @()
        foreach ($line in $output) {
            foreach ($kw in $trackedKeywords) {
                if ($line -match [regex]::Escape($kw)) {
                    $matchedLines += $line
                    break
                }
            }
        }

        if ($matchedLines.Count -gt 0) {
            Write-Host ""
            Write-Host "  Available updates for tracked tools:" -ForegroundColor Cyan
            foreach ($ml in $matchedLines) {
                Write-Host "     $($ml.Trim())" -ForegroundColor White
            }
            Write-Host ""
            Write-Host "  To upgrade: winget upgrade --id <PackageId>" -ForegroundColor Gray
        } else {
            Write-Host "  [OK] No updates found for tracked tools in winget output" -ForegroundColor Green
        }

        # Check for installed tools not appearing in winget output (may not be winget-managed)
        $notListed = @()
        if ($GitVersion -and -not ($matchedLines | Where-Object { $_ -match "Git\.Git" })) {
            $notListed += "Git $GitVersion — check https://git-scm.com for updates"
        }
        if ($NodeVersion -and -not ($matchedLines | Where-Object { $_ -match "OpenJS\.NodeJS" })) {
            $notListed += "Node.js $NodeVersion — check https://nodejs.org for updates"
        }

        if ($notListed.Count -gt 0) {
            Write-Host "  Not listed by winget (either up to date or not winget-managed):" -ForegroundColor Yellow
            foreach ($nl in $notListed) {
                Write-Host "     $nl" -ForegroundColor Yellow
            }
            Write-Host ""
        }

        return $true
    } catch {
        Write-Log "WARN: winget upgrade check failed: $_"
        Write-Host "  [INFO] Update check failed — skipped" -ForegroundColor Yellow
        return $false
    }
}

# ============================================================================
# Section B — Pre-Flight Checks
# ============================================================================

$TotalSteps = 13

if ($ConfigOnly) {
    Write-Host "  [MODE] -ConfigOnly: steps 1-12 skipped (no prerequisite checks, no uv sync)." -ForegroundColor Yellow
    Write-Host "         Use this in a linked worktree - it owns no .venv (D23)." -ForegroundColor Gray
    Write-Log "MODE: -ConfigOnly (steps 1-12 skipped)"
    $script:EnvReport["Mode"] = "ConfigOnly"
}

if (-not $ConfigOnly) {

# --- winget Availability (pre-step) ----------------------------------------

Write-Host "Checking winget availability..." -ForegroundColor White

$WingetAvailable = $null -ne (Get-Command winget -ErrorAction SilentlyContinue)

if ($WingetAvailable) {
    Write-Host "  [OK] winget available — Interactive Mode" -ForegroundColor Green
    Write-Log "winget: available (Interactive Mode)"
    $script:EnvReport["winget"] = "Interactive Mode"

} else {
    Write-Host "  [INFO] winget not found — Diagnostic Mode (no auto-install)" -ForegroundColor Yellow
    Write-Host "         To enable auto-install: update 'App Installer' in Microsoft Store" -ForegroundColor Gray
    Write-Log "winget: not found (Diagnostic Mode)"
    $script:EnvReport["winget"] = "Diagnostic Mode"
    $script:Infos += "winget not found — running in Diagnostic Mode (no auto-install)"
}

# --- [1/13] Execution Policy ----------------------------------------------

Write-Host "[1/$TotalSteps] Checking Execution Policy..." -ForegroundColor White

$ExecPolicy = Get-ExecutionPolicy
Write-Log "Execution Policy: $ExecPolicy"
$script:EnvReport["ExecPolicy"] = "$ExecPolicy"

if ($ExecPolicy -eq "Restricted") {
    Write-Host "  [INFO] Execution Policy is Restricted." -ForegroundColor Yellow
    Write-Host "         You're running now (Bypass flag worked). For permanent fix:" -ForegroundColor Gray
    Write-Host "         Set-ExecutionPolicy RemoteSigned -Scope CurrentUser" -ForegroundColor Gray
    $script:Infos += "Execution Policy is Restricted (running via Bypass)"
} else {
    Write-Host "  [OK] Execution Policy: $ExecPolicy" -ForegroundColor Green
}

# --- Python -----------------------------------------------------------------
#
# There is no system-Python step (BL-132 AP-4, D13). uv owns interpreter
# acquisition and each project's .python-version owns the patch; the syncs below
# pass --managed-python so uv provisions the pinned interpreter itself. Nothing
# in this script, and no productive Windows consumer, runs an interpreter other
# than the canonical per-project .venv.

# --- [2/13] Node.js -------------------------------------------------------

Write-Host "[2/$TotalSteps] Checking Node.js..." -ForegroundColor White

$NodeVersion = $null
try {
    $nodeOut = & node --version 2>$null
    if ($LASTEXITCODE -eq 0 -and $nodeOut) {
        $NodeVersion = $nodeOut.TrimStart("v")
    }
} catch { }

# Built-in JUnit file attribution (E3 node_test) requires Node 24.11.1.
if ($NodeVersion -match '^\d+\.\d+\.\d+$' -and ([version]$NodeVersion -ge [version]'24.11.1')) {
    Write-Host "  [OK] Node.js $NodeVersion" -ForegroundColor Green
    Write-Log "Node.js: $NodeVersion"
    $script:EnvReport["Node"] = $NodeVersion
} else {
    $reason = if ($NodeVersion) { "Node.js $NodeVersion found, but need >= 24.11.1 for JUnit file attribution" } else { "Node.js not found" }
    Write-Host "  [!!] $reason" -ForegroundColor Red
    Write-Log "$reason"

    $resolved = $false
    if ($WingetAvailable) {
        if (Request-UserApproval "Install Node.js LTS via winget?") {
            $installed = Invoke-WingetInstall "OpenJS.NodeJS.LTS"
            if ($installed) {
                try {
                    $nodeOut = & node --version 2>$null
                    if ($LASTEXITCODE -eq 0 -and $nodeOut) {
                        $NodeVersion = $nodeOut.TrimStart("v")
                        if ([version]$NodeVersion -lt [version]'24.11.1') {
                            throw 'Installed Node is below the 24.11.1 reporter minimum'
                        }
                        Write-Host "  [OK] Node.js $NodeVersion installed successfully." -ForegroundColor Green
                        Write-Log "Node.js installed: $NodeVersion"
                        $script:EnvReport["Node"] = $NodeVersion
                        $resolved = $true
                    }
                } catch { }
            }
        }
    }
    if (-not $resolved) {
        $script:EnvReport["Node"] = "NOT FOUND"
        $script:BlockingWarns += "Node.js not available — MCP servers (fs-local, git-local) in Claude Desktop will not work"
        Write-Host "  [BLOCKING WARN] MCP servers will not work without Node.js." -ForegroundColor Red
        if (-not $WingetAvailable) {
            Write-Host "         Install: winget install OpenJS.NodeJS.LTS" -ForegroundColor Gray
        }
    }
}

# --- [3/13] Git -----------------------------------------------------------

Write-Host "[3/$TotalSteps] Checking Git..." -ForegroundColor White

$GitVersion = $null
try {
    $gitOut = & git --version 2>$null
    if ($LASTEXITCODE -eq 0 -and $gitOut -match '(\d+\.\d+\.\d+)') {
        $GitVersion = $Matches[1]
    }
} catch { }

if ($GitVersion) {
    Write-Host "  [OK] Git $GitVersion" -ForegroundColor Green
    Write-Log "Git: $GitVersion"
    $script:EnvReport["Git"] = $GitVersion

    # Set core.longpaths while we're at it
    & git config --global core.longpaths true 2>$null
    Write-Log "git config --global core.longpaths true"
} else {
    Write-Host "  [!!] Git not found." -ForegroundColor Red
    Write-Log "Git: not found"

    $resolved = $false
    if ($WingetAvailable) {
        if (Request-UserApproval "Install Git via winget?") {
            $installed = Invoke-WingetInstall "Git.Git"
            if ($installed) {
                try {
                    $gitOut = & git --version 2>$null
                    if ($LASTEXITCODE -eq 0 -and $gitOut -match '(\d+\.\d+\.\d+)') {
                        $GitVersion = $Matches[1]
                        Write-Host "  [OK] Git $GitVersion installed successfully." -ForegroundColor Green
                        Write-Log "Git installed: $GitVersion"
                        $script:EnvReport["Git"] = $GitVersion
                        & git config --global core.longpaths true 2>$null
                        $resolved = $true
                    }
                } catch { }
            }
        }
    }
    if (-not $resolved) {
        $script:EnvReport["Git"] = "NOT FOUND"
        $script:BlockingWarns += "Git not available — Repo operations and Spark deployment will fail"
        Write-Host "  [BLOCKING WARN] Repo operations will fail without Git." -ForegroundColor Red
        if (-not $WingetAvailable) {
            Write-Host "         Install: winget install Git.Git" -ForegroundColor Gray
        }
    }
}

# --- [4/13] SSH Client ----------------------------------------------------

Write-Host "[4/$TotalSteps] Checking SSH Client..." -ForegroundColor White

$SshAvailable = $null -ne (Get-Command ssh -ErrorAction SilentlyContinue)

if ($SshAvailable) {
    $sshVer = "present"
    try {
        $sshOut = & ssh -V 2>&1
        if ($sshOut -match 'OpenSSH[_\s]for[_\s]Windows[_\s](\S+)') {
            $sshVer = $Matches[1]
        } elseif ($sshOut -match 'OpenSSH[_\s](\S+)') {
            $sshVer = $Matches[1]
        }
    } catch { }
    Write-Host "  [OK] SSH Client ($sshVer)" -ForegroundColor Green
    Write-Log "SSH: $sshVer"
    $script:EnvReport["SSH"] = $sshVer
} else {
    Write-Host "  [!!] SSH Client not found." -ForegroundColor Red
    Write-Log "SSH: not found"

    $resolved = $false
    if ($WingetAvailable) {
        Write-Host "  [INFO] SSH is a Windows Optional Feature, not a winget package." -ForegroundColor Gray
        if (Request-UserApproval "Enable OpenSSH Client (requires Admin)?") {
            try {
                $cap = Add-WindowsCapability -Online -Name "OpenSSH.Client~~~~0.0.1.0" -ErrorAction Stop
                if ($cap.RestartNeeded) {
                    Write-Host "  [WARN] SSH installed but restart may be required." -ForegroundColor Yellow
                }
                $SshAvailable = $null -ne (Get-Command ssh -ErrorAction SilentlyContinue)
                if ($SshAvailable) {
                    Write-Host "  [OK] SSH Client enabled successfully." -ForegroundColor Green
                    Write-Log "SSH: enabled via Add-WindowsCapability"
                    $script:EnvReport["SSH"] = "enabled"
                    $resolved = $true
                }
            } catch {
                Write-Host "  [FAIL] Failed (Admin required). Run as Admin:" -ForegroundColor Red
                Write-Host "         Add-WindowsCapability -Online -Name OpenSSH.Client~~~~0.0.1.0" -ForegroundColor Gray
            }
        }
    }
    if (-not $resolved) {
        $script:EnvReport["SSH"] = "NOT FOUND"
        $script:BlockingWarns += "SSH Client not available — Spark deployment will fail"
        Write-Host "  [BLOCKING WARN] Spark deployment will fail without SSH." -ForegroundColor Red
        if (-not $WingetAvailable) {
            Write-Host "         Enable: Add-WindowsCapability -Online -Name OpenSSH.Client~~~~0.0.1.0" -ForegroundColor Gray
        }
    }
}

# --- [5/13] Windows Terminal -----------------------------------------------

Write-Host "[5/$TotalSteps] Checking Windows Terminal..." -ForegroundColor White

$WtAvailable = $null -ne (Get-Command wt -ErrorAction SilentlyContinue)

if ($WtAvailable) {
    Write-Host "  [OK] Windows Terminal available" -ForegroundColor Green
    Write-Log "Windows Terminal: available"
    $script:EnvReport["WT"] = "available"
} else {
    Write-Host "  [INFO] Windows Terminal not found (optional)." -ForegroundColor Yellow
    Write-Log "Windows Terminal: not found"

    if ($WingetAvailable) {
        if (Request-UserApproval "Install Windows Terminal via winget?") {
            $installed = Invoke-WingetInstall "Microsoft.WindowsTerminal"
            if ($installed -and (Get-Command wt -ErrorAction SilentlyContinue)) {
                Write-Host "  [OK] Windows Terminal installed successfully." -ForegroundColor Green
                $script:EnvReport["WT"] = "installed"
            } else {
                $script:EnvReport["WT"] = "not installed"
                $script:Infos += "Windows Terminal not installed (optional — Start script prefers it for tabbed layout)"
            }
        } else {
            $script:EnvReport["WT"] = "not installed"
            $script:Infos += "Windows Terminal not installed (optional)"
        }
    } else {
        $script:EnvReport["WT"] = "not installed"
        $script:Infos += "Windows Terminal not installed — Install: winget install Microsoft.WindowsTerminal"
    }
}

# --- [6/13] Long Paths Registry -------------------------------------------

Write-Host "[6/$TotalSteps] Checking Long Paths..." -ForegroundColor White

$LongPathsEnabled = $false
try {
    $regVal = Get-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" -Name "LongPathsEnabled" -ErrorAction Stop
    $LongPathsEnabled = $regVal.LongPathsEnabled -eq 1
} catch { }

if ($LongPathsEnabled) {
    Write-Host "  [OK] Long Paths enabled" -ForegroundColor Green
    Write-Log "LongPaths: enabled"
    $script:EnvReport["LongPaths"] = "enabled"
} else {
    Write-Host "  [!!] Long Paths not enabled." -ForegroundColor Red
    Write-Log "LongPaths: disabled"

    $resolved = $false
    if (Request-UserApproval "Enable Long Paths (requires Admin)?") {
        try {
            $null = reg add "HKLM\SYSTEM\CurrentControlSet\Control\FileSystem" /v LongPathsEnabled /t REG_DWORD /d 1 /f 2>&1
            # Verify
            $regVal = Get-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" -Name "LongPathsEnabled" -ErrorAction Stop
            if ($regVal.LongPathsEnabled -eq 1) {
                Write-Host "  [OK] Long Paths enabled successfully." -ForegroundColor Green
                Write-Host "  [INFO] Close shell / re-login for full effect. Reboot may be needed." -ForegroundColor Yellow
                Write-Log "LongPaths: enabled (may need restart)"
                $script:EnvReport["LongPaths"] = "enabled (restart recommended)"
                $script:Infos += "Long Paths enabled — close shell / re-login, may need reboot"
                $resolved = $true
            }
        } catch {
            Write-Host "  [FAIL] Failed (Admin required). Run in Admin shell:" -ForegroundColor Red
            Write-Host "         reg add `"HKLM\SYSTEM\CurrentControlSet\Control\FileSystem`" /v LongPathsEnabled /t REG_DWORD /d 1 /f" -ForegroundColor Gray
        }
    }
    if (-not $resolved) {
        $script:EnvReport["LongPaths"] = "DISABLED"
        $script:BlockingWarns += "Long Paths disabled — Git/Python may fail on deep paths. Enable (Admin): reg add `"HKLM\SYSTEM\CurrentControlSet\Control\FileSystem`" /v LongPathsEnabled /t REG_DWORD /d 1 /f"
        Write-Host "  [BLOCKING WARN] Long Paths disabled. Deep paths will fail." -ForegroundColor Red
    }
}

# --- Update Check (after all tools detected) --------------------------------

if ($CheckUpdates -and $WingetAvailable) {
    Show-AvailableUpdates | Out-Null
} elseif ($CheckUpdates -and -not $WingetAvailable) {
    Write-Host ""
    Write-Host "  [INFO] -CheckUpdates requires winget — skipped" -ForegroundColor Yellow
}

# ============================================================================
# Section C — Workbench Setup
# ============================================================================

# --- [7/13] uv toolchain --------------------------------------------------

Write-Host "[7/$TotalSteps] Checking uv toolchain..." -ForegroundColor White

# No setup-local uv floor (BL-132 AP-4, D13). The minimum lives in each
# project's [tool.uv] required-version, and uv enforces it itself on every
# project command below -- a second copy here could only drift from it.
$UvVersion = $null
try {
    $uvOut = & uv --version 2>$null
    if ($LASTEXITCODE -eq 0 -and $uvOut -match '(\d+\.\d+\.\d+)') {
        $UvVersion = $Matches[1]
    }
} catch { }

if (-not $UvVersion) {
    Write-Host "  [!!] uv not found." -ForegroundColor Red
    Write-Log "uv: not found"
    if ($WingetAvailable) {
        if (Request-UserApproval "Install uv via winget?") {
            $installed = Invoke-WingetInstall "astral-sh.uv"
            if ($installed) {
                try {
                    $uvOut = & uv --version 2>$null
                    if ($LASTEXITCODE -eq 0 -and $uvOut -match '(\d+\.\d+\.\d+)') {
                        $UvVersion = $Matches[1]
                    }
                } catch { }
            }
        }
    }
    if (-not $UvVersion) {
        Write-Host "  [FATAL] uv is required. Install: winget install astral-sh.uv" -ForegroundColor Red
        Write-Log "FATAL: uv not available"
        exit 1
    }
}

# Version adequacy is NOT checked here. Every uv project command run below
# validates [tool.uv] required-version and fails closed with uv's own message,
# naming the project that set the bound.
Write-Host "  [OK] uv $UvVersion" -ForegroundColor Green
Write-Log "uv: $UvVersion"
$script:EnvReport["uv"] = $UvVersion

# --- [8/13] Project Files -------------------------------------------------

Write-Host "[8/$TotalSteps] Checking project files..." -ForegroundColor White

# All three dependency worlds must be complete BEFORE any sync: a missing lock or
# interpreter pin makes `uv sync --locked` fail with a message that reads like
# a network problem rather than a missing file.
$DaRoot = Join-Path (Join-Path (Join-Path $BundleRoot "EC") "device_agents") ""
# BL-147 AP-1b: the Assessment Center's own world.
$AsRoot = Join-Path (Join-Path (Join-Path $BundleRoot "E3") "assessment") ""
$RequiredProjectFiles = @(
    (Join-Path $RepoRoot "pyproject.toml"),
    (Join-Path $RepoRoot ".python-version"),
    (Join-Path $RepoRoot "uv.lock"),
    (Join-Path $DaRoot "pyproject.toml"),
    (Join-Path $DaRoot ".python-version"),
    (Join-Path $DaRoot "uv.lock"),
    (Join-Path $AsRoot "pyproject.toml"),
    (Join-Path $AsRoot ".python-version"),
    (Join-Path $AsRoot "uv.lock")
)

$missingProject = @()
foreach ($file in $RequiredProjectFiles) {
    if (-not (Test-Path $file -PathType Leaf)) {
        $missingProject += "missing: $file"
        continue
    }
    try {
        Get-Content -Path $file -TotalCount 1 -ErrorAction Stop | Out-Null
    } catch {
        $missingProject += "unreadable: $file"
    }
}

if ($missingProject.Count -gt 0) {
    Write-Host "  [FATAL] Project files incomplete:" -ForegroundColor Red
    foreach ($m in $missingProject) {
        Write-Host "     - $m" -ForegroundColor Red
        Write-Log "FATAL: project file $m"
    }
    Write-Host "         The checkout is incomplete. Re-clone or restore before setup." -ForegroundColor Yellow
    exit 1
}

$PinnedPython = (Get-Content -Path (Join-Path $RepoRoot ".python-version") -TotalCount 1).Trim()
Write-Host "  [OK] All three dependency worlds present (pinned Python $PinnedPython)." -ForegroundColor Green
Write-Log "Project files OK; .python-version = $PinnedPython"
$script:EnvReport["PyPin"] = $PinnedPython

# --- Interpreter conformity helper -----------------------------------------
#
# Asserts the version the venv's interpreter REPORTS, not the version its
# pyvenv.cfg records. The two diverge: a system base upgraded in place under a
# venv leaves version_info stale while the interpreter moves (observed on this
# machine, BL-132 AP-4 WO-1A). Only the executed value is evidence.
function Assert-VenvPython {
    param(
        [Parameter(Mandatory)][string]$VenvDir,
        [Parameter(Mandatory)][string]$Pin,
        [Parameter(Mandatory)][string]$Label
    )
    $venvPy = Join-Path (Join-Path $VenvDir "Scripts") "python.exe"
    if (-not (Test-Path $venvPy -PathType Leaf)) {
        Write-Host "  [FATAL] $Label - uv sync reported success but $venvPy is missing." -ForegroundColor Red
        Write-Log "FATAL: $Label venv interpreter missing after successful sync"
        exit 1
    }

    $actual = & $venvPy -c "import sys; print('{}.{}.{}'.format(*sys.version_info[:3]))" 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $actual) {
        Write-Host "  [FATAL] $Label - could not run $venvPy to read its version." -ForegroundColor Red
        Write-Log "FATAL: $Label venv interpreter unrunnable"
        exit 1
    }
    $actual = $actual.Trim()

    if ($actual -ne $Pin) {
        Write-Host "  [FATAL] $Label - venv Python $actual does not match .python-version $Pin." -ForegroundColor Red
        Write-Host "         Recreate: Remove-Item -Recurse -Force `"$VenvDir`" then re-run setup.ps1" -ForegroundColor Gray
        Write-Log "FATAL: $Label venv $actual != pin $Pin"
        exit 1
    }

    Write-Host "  [OK] $Label venv Python $actual matches the pin." -ForegroundColor Green
    Write-Log "$Label venv Python $actual matches .python-version"
    return $actual
}

# --- [9/13] Dependencies (root uv sync) -----------------------------------

Write-Host "[9/$TotalSteps] Syncing dependencies (uv sync)..." -ForegroundColor White

$syncLog = Join-Path $LogDir "uv_sync.log"
Push-Location $RepoRoot
# --managed-python: uv provisions the interpreter its .python-version pins,
# downloading it if absent, instead of adopting whatever CPython happens to be
# on PATH. One patch truth per project (D13).
& uv sync --locked --managed-python 2>&1 | Out-File -FilePath $syncLog -Encoding UTF8
$syncExit = $LASTEXITCODE
Pop-Location

if ($syncExit -ne 0) {
    Write-Host "  [FATAL] uv sync failed. See: $syncLog" -ForegroundColor Red
    Write-Host "         Or run manually from ${RepoRoot}: uv sync --locked --managed-python" -ForegroundColor Yellow
    Write-Log "FATAL: uv sync failed (exit $syncExit) — details in $syncLog"
    exit 1
}

Write-Host "  [OK] Dependencies synced to .venv." -ForegroundColor Green
Write-Log "uv sync completed successfully"

# The env must match the pin, not merely exist: a .venv left over from an older
# pin still imports, then fails at runtime on version-specific behavior.
$VenvPyVersion = Assert-VenvPython -VenvDir (Join-Path $RepoRoot ".venv") -Pin $PinnedPython -Label "root"
$script:EnvReport["Venv"] = $VenvPyVersion

# --- [10/13] Device-Agent Dependencies -------------------------------------

Write-Host "[10/$TotalSteps] Syncing Device-Agent dependencies (uv sync)..." -ForegroundColor White

# Second canonical environment: the device-agent is its own uv project (own
# pyproject + lock), never a workspace member of the root project.
$daSyncLog = Join-Path $LogDir "uv_sync_device_agent.log"
Push-Location $DaRoot
& uv sync --locked --managed-python 2>&1 | Out-File -FilePath $daSyncLog -Encoding UTF8
$daSyncExit = $LASTEXITCODE
Pop-Location

if ($daSyncExit -ne 0) {
    Write-Host "  [FATAL] Device-Agent uv sync failed. See: $daSyncLog" -ForegroundColor Red
    Write-Host "         Or run manually from ${DaRoot}: uv sync --locked --managed-python" -ForegroundColor Yellow
    Write-Log "FATAL: device-agent uv sync failed (exit $daSyncExit) — details in $daSyncLog"
    exit 1
}

Write-Host "  [OK] Device-Agent dependencies synced." -ForegroundColor Green
Write-Log "device-agent uv sync completed successfully"

# Same conformity gate as the root world. Its absence is why a stale device venv
# went unnoticed until BL-132 AP-4 WO-1A; each project owns its own pin, so each
# is read from its own .python-version.
$DaPinnedPython = (Get-Content -Path (Join-Path $DaRoot ".python-version") -TotalCount 1).Trim()
$DaVenvPyVersion = Assert-VenvPython -VenvDir (Join-Path $DaRoot ".venv") -Pin $DaPinnedPython -Label "Device-Agent"
$script:EnvReport["DaVenv"] = $DaVenvPyVersion

# --- [11/13] Assessment Dependencies ---------------------------------------

Write-Host "[11/$TotalSteps] Syncing Assessment dependencies (uv sync)..." -ForegroundColor White

# BL-147 AP-1b. Third canonical environment: the Assessment Center runs from its
# own uv project (own pyproject + lock), never a workspace member and never
# installed into the root venv. It runs no service. `Gepetto` itself is not
# installed here either -- the Test Center puts the lane root on PYTHONPATH.
$asSyncLog = Join-Path $LogDir "uv_sync_assessment.log"
Push-Location $AsRoot
& uv sync --locked --managed-python 2>&1 | Out-File -FilePath $asSyncLog -Encoding UTF8
$asSyncExit = $LASTEXITCODE
Pop-Location

if ($asSyncExit -ne 0) {
    Write-Host "  [FATAL] Assessment uv sync failed. See: $asSyncLog" -ForegroundColor Red
    Write-Host "         Or run manually from ${AsRoot}: uv sync --locked --managed-python" -ForegroundColor Yellow
    Write-Log "FATAL: assessment uv sync failed (exit $asSyncExit) — details in $asSyncLog"
    exit 1
}

Write-Host "  [OK] Assessment dependencies synced." -ForegroundColor Green
Write-Log "assessment uv sync completed successfully"

$AsPinnedPython = (Get-Content -Path (Join-Path $AsRoot ".python-version") -TotalCount 1).Trim()
$AsVenvPyVersion = Assert-VenvPython -VenvDir (Join-Path $AsRoot ".venv") -Pin $AsPinnedPython -Label "Assessment"
$script:EnvReport["AsVenv"] = $AsVenvPyVersion

}  # end if (-not $ConfigOnly)

# --- [12/13] Config Template ----------------------------------------------

Write-Host "[12/$TotalSteps] Config files..." -ForegroundColor White

$LocalConfig = Join-Path (Join-Path $BundleRoot "config") "runtime.local.json"
$TemplateConfig = Join-Path (Join-Path $BundleRoot "config") "runtime.local.template.json"

if (Test-Path $LocalConfig) {
    Write-Host "  [OK] runtime.local.json exists (not overwritten)." -ForegroundColor Green
    Write-Log "runtime.local.json exists, skipped"
} elseif (Test-Path $TemplateConfig) {
    Copy-Item $TemplateConfig $LocalConfig
    Write-Host "  [OK] runtime.local.json created from template." -ForegroundColor Green
    Write-Host "       Edit to configure Spark address, ports, etc." -ForegroundColor Gray
    Write-Log "runtime.local.json created from template"
} else {
    Write-Host "  [WARN] Template not found: $TemplateConfig" -ForegroundColor Yellow
    Write-Log "WARN: runtime.local.template.json not found"
    $script:Warns += "runtime.local.template.json not found"
}

# BL-062 AP-3.5: machine-local governance topology (copy-if-absent, never overwrite).
$GovConfigDir = Join-Path (Join-Path (Join-Path $BundleRoot "MK") "governance") "config"
$LocalTopology = Join-Path $GovConfigDir "client_topology.local.json"
$TemplateTopology = Join-Path $GovConfigDir "client_topology.local.template.json"

if (Test-Path $LocalTopology) {
    Write-Host "  [OK] client_topology.local.json exists (not overwritten)." -ForegroundColor Green
    Write-Log "client_topology.local.json exists, skipped"
} elseif (Test-Path $TemplateTopology) {
    Copy-Item $TemplateTopology $LocalTopology
    Write-Host "  [OK] client_topology.local.json created from template." -ForegroundColor Green
    Write-Host "  [WARN] LOCAL_TOPOLOGY_TEMPLATE_ONLY: bootstrap-only (internal_0 loopback)." -ForegroundColor Yellow
    Write-Host "         Edit to declare this machine's active clients + bindings, then run:" -ForegroundColor Gray
    Write-Host "         python -m Gepetto.MK.governance apply-topology" -ForegroundColor Gray
    Write-Log "client_topology.local.json created from template (LOCAL_TOPOLOGY_TEMPLATE_ONLY)"
    $script:Warns += "client_topology.local.json is template-only (LOCAL_TOPOLOGY_TEMPLATE_ONLY)"
} else {
    Write-Host "  [WARN] Template not found: $TemplateTopology" -ForegroundColor Yellow
    Write-Log "WARN: client_topology.local.template.json not found"
    $script:Warns += "client_topology.local.template.json not found"
}

# --- [13/13] Runtime Directories + Caddy + Ports --------------------------

Write-Host "[13/$TotalSteps] Runtime directories & prerequisites..." -ForegroundColor White

# Runtime dirs
$DirsToCreate = @(
    (Join-Path (Join-Path $BundleRoot "var") "log"),
    (Join-Path (Join-Path $BundleRoot "var") "data")
)

foreach ($dir in $DirsToCreate) {
    if (-not (Test-Path $dir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
        Write-Log "Created: $dir"
    }
}
Write-Host "  [OK] var/log/, var/data/ exist." -ForegroundColor Green

# Caddy binary + Caddyfile.
# Both come from runtime.json (the marker file already validated above), which is the
# single source of truth for these locations. Rebuilding the paths here would create a
# second truth that silently drifts the next time the layout moves.
$RuntimeConfig   = Get-Content $MarkerFile -Raw | ConvertFrom-Json
$CaddyBin        = Join-Path $BundleRoot $RuntimeConfig.paths.caddy_bin
$CaddyRuntimeDir = Split-Path $CaddyBin
# Version this repo is verified against (BL-132 AP-2). Bump deliberately, together
# with Gepetto/EC/caddy/README.md and the Epoptis caddy row.
$CaddyPinnedVersion = "2.11.4"
if (Test-Path $CaddyBin) {
    Write-Host "  [OK] Caddy binary found." -ForegroundColor Green
    Write-Log "Caddy binary: $CaddyBin"
} else {
    Write-Host "  [WARN] Caddy not found: $CaddyBin" -ForegroundColor Yellow
    Write-Log "WARN: Caddy binary not found at $CaddyBin"

    # Caddy is a winget-managed portable package (BL-132 AP-2). The whole package
    # payload is installed into paths.caddy_bin's directory (EC/caddy/runtime/), which
    # winget owns outright — the repo owns only Caddyfile and README.md one level up.
    # A portable install extracts the entire archive, so sharing that directory with
    # tracked files lets vendor members overwrite them. Version is pinned so a fresh
    # machine reproduces the version this repo was verified against.
    $caddyResolved = $false
    if ($WingetAvailable) {
        if (Request-UserApproval "Install Caddy $CaddyPinnedVersion via winget into $CaddyRuntimeDir?") {
            $installed = Invoke-WingetInstall "CaddyServer.Caddy" $CaddyRuntimeDir $CaddyPinnedVersion
            if ($installed -and (Test-Path $CaddyBin)) {
                $caddyVer = (& $CaddyBin version 2>$null | Select-Object -First 1)
                Write-Host "  [OK] Caddy installed: $caddyVer" -ForegroundColor Green
                Write-Log "Caddy installed via winget: $caddyVer"
                $caddyResolved = $true
            }
        }
    }
    if (-not $caddyResolved) {
        if (-not $WingetAvailable) {
            Write-Host "         Install: winget install --id CaddyServer.Caddy --exact --version $CaddyPinnedVersion --location $CaddyRuntimeDir" -ForegroundColor Gray
        }
        $script:Warns += "Caddy binary not found (winget install --id CaddyServer.Caddy)"
    }
}

# Caddyfile
$Caddyfile = Join-Path $BundleRoot $RuntimeConfig.paths.caddyfile
if (Test-Path $Caddyfile) {
    Write-Host "  [OK] Caddyfile found." -ForegroundColor Green
    Write-Log "Caddyfile: $Caddyfile"
} else {
    Write-Host "  [WARN] Caddyfile not found: $Caddyfile" -ForegroundColor Yellow
    Write-Log "WARN: Caddyfile not found"
    $script:Warns += "Caddyfile not found"
}

# Port availability check (informational)
$PortsToCheck = @(8100, 8000, 8080)
foreach ($port in $PortsToCheck) {
    $listener = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($listener) {
        $portPid = $listener[0].OwningProcess
        $proc = Get-Process -Id $portPid -ErrorAction SilentlyContinue
        $procName = if ($proc) { $proc.ProcessName } else { "unknown" }
        Write-Host "  [INFO] Port $port in use by $procName (PID $portPid)" -ForegroundColor Yellow
        Write-Log "INFO: Port $port in use by $procName (PID $portPid)"
    }
}

# ============================================================================
# Summary
# ============================================================================

Write-Host ""
Write-Log "=== Setup completed ==="

$PsVer = "$($PSVersionTable.PSVersion.Major).$($PSVersionTable.PSVersion.Minor).$($PSVersionTable.PSVersion.Patch)"
$script:EnvReport["PS"] = $PsVer

# Environment Report one-liner
$envLine = "Python: $($script:EnvReport['Python'] ?? 'N/A') | " +
           "Node: $($script:EnvReport['Node'] ?? 'N/A') | " +
           "Git: $($script:EnvReport['Git'] ?? 'N/A') | " +
           "SSH: $($script:EnvReport['SSH'] ?? 'N/A') | " +
           "PS: $PsVer | " +
           "winget: $($script:EnvReport['winget'] ?? 'N/A') | " +
           "LongPaths: $($script:EnvReport['LongPaths'] ?? 'N/A') | " +
           "ExecPolicy: $($script:EnvReport['ExecPolicy'] ?? 'N/A')"

Write-Log "Environment: $envLine"

if ($script:BlockingWarns.Count -eq 0 -and $script:Warns.Count -eq 0) {
    # All clear
    Write-Host "========================================" -ForegroundColor Green
    Write-Host "  Setup complete!" -ForegroundColor Green
    Write-Host "========================================" -ForegroundColor Green
} elseif ($script:BlockingWarns.Count -gt 0) {
    # Has blocking warnings
    Write-Host "========================================" -ForegroundColor Red
    Write-Host "  Setup completed with BLOCKING warnings" -ForegroundColor Red
    Write-Host "========================================" -ForegroundColor Red
} else {
    # Warnings only
    Write-Host "========================================" -ForegroundColor Yellow
    Write-Host "  Setup completed with warnings" -ForegroundColor Yellow
    Write-Host "========================================" -ForegroundColor Yellow
}

Write-Host ""

if ($script:BlockingWarns.Count -gt 0) {
    Write-Host "  BLOCKING WARNINGS (will cause failures):" -ForegroundColor Red
    foreach ($bw in $script:BlockingWarns) {
        Write-Host "     - $bw" -ForegroundColor Red
    }
    Write-Host ""
}

if ($script:Warns.Count -gt 0) {
    Write-Host "  Warnings:" -ForegroundColor Yellow
    foreach ($w in $script:Warns) {
        Write-Host "     - $w" -ForegroundColor Yellow
    }
    Write-Host ""
}

if ($script:Infos.Count -gt 0) {
    Write-Host "  Info:" -ForegroundColor Gray
    foreach ($i in $script:Infos) {
        Write-Host "     - $i" -ForegroundColor Gray
    }
    Write-Host ""
}

Write-Host "  Environment Report:" -ForegroundColor Cyan
Write-Host "     $envLine" -ForegroundColor White
Write-Host ""
Write-Host "  Log: $LogFile" -ForegroundColor Gray

if ($script:BlockingWarns.Count -eq 0 -and $script:Warns.Count -eq 0) {
    Write-Host ""
    Write-Host "  Next steps:" -ForegroundColor Gray
    Write-Host "  1. Edit config\runtime.local.json (Spark address, etc.)" -ForegroundColor Gray
    Write-Host "  2. Run Gepetto\bin\gepetto.cmd start" -ForegroundColor Gray
} elseif ($script:BlockingWarns.Count -gt 0) {
    Write-Host ""
    Write-Host "  Next steps:" -ForegroundColor Gray
    Write-Host "  1. Fix BLOCKING warnings above first — Workbench will not fully function!" -ForegroundColor Red
    Write-Host "  2. Re-run setup.ps1 to verify fixes" -ForegroundColor Gray
    Write-Host "  3. Then: Gepetto\bin\gepetto.cmd start" -ForegroundColor Gray
}

Write-Host ""

$exitCode = if ($script:BlockingWarns.Count -gt 0) { 2 } elseif ($script:Warns.Count -gt 0) { 1 } else { 0 }
Write-Log "Result: exit $exitCode (BLOCKING=$($script:BlockingWarns.Count) WARN=$($script:Warns.Count) INFO=$($script:Infos.Count))"
exit $exitCode
