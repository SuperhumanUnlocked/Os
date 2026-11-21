<#
Purpose: Bootstrap for Gepetto Workbench (system checks, auto-install, world provisioning, config, dirs).
Run: pwsh -ExecutionPolicy Bypass -File .\setup.ps1
Flags: -CheckUpdates  — check for newer versions of installed tools (opt-in, requires winget)
       -ConfigOnly    — the no-sync mode: config templates and runtime directories only;
                        no prerequisite check, no world provisioning
Requires: PowerShell 7.4+.
#>

#Requires -Version 7.4

param(
    [switch]$CheckUpdates,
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
    # Only an explicit Y approves. A run that cannot read input (pwsh -NonInteractive
    # makes Read-Host fail; closed stdin returns nothing) is a decline, never a hang.
    Write-Host "  $Prompt " -ForegroundColor Yellow -NoNewline
    try {
        $response = Read-Host "[Y/N]" -ErrorAction Stop
    } catch {
        Write-Host ""
        Write-Host "  [INFO] No input possible - treated as N." -ForegroundColor Yellow
        Write-Log "approval: no input possible, declined: $Prompt"
        return $false
    }
    return ($response -match '^[Yy]')
}

function Confirm-GitLongPaths {
    # core.longpaths lives in the current user's global Git config, outside the lane
    # root: read it first, write only on approval.
    $current = & git config --global --type=bool --get core.longpaths 2>$null
    if ("$current".Trim() -eq 'true') {
        Write-Host "  [OK] Git core.longpaths is true (global config)" -ForegroundColor Green
        Write-Log "git core.longpaths: true (global), unchanged"
        return
    }
    if (Request-UserApproval "Set core.longpaths=true in your global Git config so Git handles paths longer than 260 characters?") {
        & git config --global core.longpaths true 2>$null
        if ($LASTEXITCODE -eq 0) {
            Write-Host "  [OK] Git core.longpaths set to true (global config)" -ForegroundColor Green
            Write-Log "git config --global core.longpaths true (approved)"
            return
        }
        Write-Log "git config --global core.longpaths true failed (exit $LASTEXITCODE)"
    } else {
        Write-Log "git core.longpaths: not set (declined)"
    }
    $script:Infos += "Git core.longpaths not set - to set it: git config --global core.longpaths true"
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
    # resolves from runtime.json, not wherever winget would default to.
    if ($Location) {
        $wgArgs += @("--location", $Location)
        Write-Log "winget install location: $Location"
    }
    # A pinned version reproduces what this repo was verified against; no -Version
    # resolves to the package's latest.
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
    # Shows the raw `winget upgrade` lines for tracked tools; nothing is upgraded.
    # Returns $true if winget ran successfully, $false otherwise.
    $trackedKeywords = @("Python.Python", "OpenJS.NodeJS", "Git.Git",
                         "Microsoft.WindowsTerminal", "Microsoft.PowerShell",
                         "CaddyServer.Caddy")

    try {
        Write-Host "  [..] Checking for available updates..." -ForegroundColor Yellow
        Write-Log "Running winget upgrade (global check)"
        $output = & winget upgrade --source winget 2>$null
        $wgExit = $LASTEXITCODE

        $wgLog = Join-Path $LogDir "winget_upgrade.log"
        $output | Out-File -FilePath $wgLog -Encoding UTF8
        Write-Log "winget upgrade output saved to $wgLog (exit $wgExit)"

        if (-not $output) {
            Write-Host "  [INFO] winget returned no output — update check skipped" -ForegroundColor Yellow
            return $false
        }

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
    Write-Host "  [MODE] -ConfigOnly: steps 1-11 skipped (no prerequisite checks, no world provisioning)." -ForegroundColor Yellow
    Write-Host "         Run setup.ps1 without -ConfigOnly to provision this lane's three worlds." -ForegroundColor Gray
    Write-Log "MODE: -ConfigOnly (steps 1-11 skipped)"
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
# No system-Python step (BL-132/D13): uv owns interpreter acquisition and each
# world's .python-version owns the patch; the provisioner's syncs pass
# --managed-python so uv provisions the pinned interpreter itself.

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

    Confirm-GitLongPaths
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
                        Confirm-GitLongPaths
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
} else {
    Write-Host "  [INFO] Windows Terminal not found (optional)." -ForegroundColor Yellow
    Write-Log "Windows Terminal: not found"

    if ($WingetAvailable) {
        if (Request-UserApproval "Install Windows Terminal via winget?") {
            $installed = Invoke-WingetInstall "Microsoft.WindowsTerminal"
            if ($installed -and (Get-Command wt -ErrorAction SilentlyContinue)) {
                Write-Host "  [OK] Windows Terminal installed successfully." -ForegroundColor Green
            } else {
                $script:Infos += "Windows Terminal not installed (optional — Start script prefers it for tabbed layout)"
            }
        } else {
            $script:Infos += "Windows Terminal not installed (optional)"
        }
    } else {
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

# No setup-local uv floor (BL-132/D13): each world's [tool.uv] required-version
# is the minimum, and uv enforces it on every project command, failing closed and
# naming the project that set the bound. A second copy here could only drift.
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

Write-Host "  [OK] uv $UvVersion" -ForegroundColor Green
Write-Log "uv: $UvVersion"

# --- [8/13] Project Files -------------------------------------------------

Write-Host "[8/$TotalSteps] Checking project files..." -ForegroundColor White

# All three worlds must be complete before the first is provisioned, so a partial
# checkout never leaves one world synced and the next refused.
$DaRoot = Join-Path (Join-Path $BundleRoot "EC") "device_agents"
$AsRoot = Join-Path (Join-Path $BundleRoot "E3") "assessment"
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

# --- World provisioning ------------------------------------------------------
#
# The three worlds are independent uv projects, never workspace members, each
# with its own pin. tools\Invoke-EnvironmentProvision.ps1 is their only sync path
# (tools\Invoke-EnvironmentProvision.FACT_SHEET.md).
$Provisioner = Join-Path (Join-Path $RepoRoot "tools") "Invoke-EnvironmentProvision.ps1"

function Invoke-SetupWorld([string]$World, [string]$Label, [string]$LogName) {
    $syncLog = Join-Path $LogDir $LogName
    $rerun = "pwsh -NoProfile -File `"$Provisioner`" -RepoRoot `"$RepoRoot`" -Action Provision -Worlds $World"
    if (-not (Test-Path $Provisioner -PathType Leaf)) {
        Write-Host "  [FATAL] $Label world: provisioner missing: $Provisioner" -ForegroundColor Red
        Write-Log "FATAL: provisioner missing: $Provisioner"
        exit 1
    }

    $out = @(& ([System.Environment]::ProcessPath) -NoProfile -NonInteractive -File $Provisioner `
        -RepoRoot $RepoRoot -Action Provision -Worlds $World -SyncLog $syncLog 2>&1 | ForEach-Object { "$_" })
    $code = $LASTEXITCODE
    foreach ($line in $out) { Write-Log "provisioner: $line" }

    $row = $out | Where-Object { $_ -like "WORLD=$World *" } | Select-Object -Last 1
    $result = if ($row -match ' RESULT=(\S+)') { $Matches[1] } else { $null }
    $reason = if ($row -match ' REASON=(.*)$') { $Matches[1] } else { ($out | Select-Object -Last 3) -join ' ' }
    if ($code -ne 0 -or $result -ne 'PASS') {
        Write-Host "  [FATAL] $Label world refused (exit $code): $reason" -ForegroundColor Red
        Write-Host "         uv output, when a sync ran: $syncLog" -ForegroundColor Gray
        Write-Host "         Rerun this world only: $rerun" -ForegroundColor Yellow
        Write-Log "FATAL: $Label world refused (exit $code): $reason"
        exit 1
    }

    # Verify passed, so the executed interpreter version equals the pin.
    $version = if ($row -match ' PIN=(\S+)') { $Matches[1] } else { 'unknown' }
    Write-Host "  [OK] $Label world provisioned and verified (Python $version)." -ForegroundColor Green
    Write-Log "$Label world provisioned and verified: Python $version; uv output in $syncLog"
    return $version
}

# --- [9/13] Root world ------------------------------------------------------

Write-Host "[9/$TotalSteps] Provisioning the root world..." -ForegroundColor White
$script:EnvReport["Venv"] = Invoke-SetupWorld "Root" "Root" "uv_sync.log"

# --- [10/13] Device-Agent world ---------------------------------------------

Write-Host "[10/$TotalSteps] Provisioning the Device-Agent world..." -ForegroundColor White
$script:EnvReport["DaVenv"] = Invoke-SetupWorld "Device" "Device-Agent" "uv_sync_device_agent.log"

# --- [11/13] Assessment world -----------------------------------------------

Write-Host "[11/$TotalSteps] Provisioning the Assessment world..." -ForegroundColor White
$script:EnvReport["AsVenv"] = Invoke-SetupWorld "Assessment" "Assessment" "uv_sync_assessment.log"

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

# Machine-local governance topology (copy-if-absent, never overwrite).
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

# The dev state root var/data holds one directory per store role (BL-162):
# exactly persistence.state_root.STORE_ROLES -- a test in
# Gepetto/persistence/tests/test_state_root.py pins the two lists together.
$DevStoreRoles = @('registry', 'governance', 'access', 'assessment', 'log', 'epoptis', 'dist', 'deploy-locks')
$DirsToCreate = @(
    (Join-Path (Join-Path $BundleRoot "var") "log"),
    (Join-Path (Join-Path $BundleRoot "var") "data")
) + @($DevStoreRoles | ForEach-Object { Join-Path (Join-Path (Join-Path $BundleRoot "var") "data") $_ })

foreach ($dir in $DirsToCreate) {
    if (-not (Test-Path $dir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
        Write-Log "Created: $dir"
    }
}
Write-Host "  [OK] var/log/, var/data/ and var/data/<role>/ exist." -ForegroundColor Green

# Caddy binary + Caddyfile.
# Both come from runtime.json (the marker file already validated above), which is the
# single source of truth for these locations. Rebuilding the paths here would create a
# second truth that silently drifts the next time the layout moves.
$RuntimeConfig   = Get-Content $MarkerFile -Raw | ConvertFrom-Json
$CaddyBin        = Join-Path $BundleRoot $RuntimeConfig.paths.caddy_bin
$CaddyRuntimeDir = Split-Path $CaddyBin
# Version this repo is verified against. Bump deliberately, together
# with Gepetto/EC/caddy/README.md and the Epoptis caddy row.
$CaddyPinnedVersion = "2.11.7"
if (Test-Path $CaddyBin) {
    Write-Host "  [OK] Caddy binary found." -ForegroundColor Green
    Write-Log "Caddy binary: $CaddyBin"
} else {
    Write-Host "  [WARN] Caddy not found: $CaddyBin" -ForegroundColor Yellow
    Write-Log "WARN: Caddy binary not found at $CaddyBin"

    # Caddy is a winget-managed portable package. The whole package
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

# Caddy byte check against the tracked release lock. winget verifies only the archive it
# downloads; tools/release/caddy.lock pins the extracted caddy.exe every release carries,
# so the lane is held to the same bytes. Read-only: a mismatch or an unusable lock is
# reported as a warning, never repaired, and setup continues.
if (Test-Path $CaddyBin) {
    $CaddyLockPath = Join-Path $RepoRoot "tools\release\caddy.lock"
    $caddyLock = $null
    $caddyLockProblem = $null
    if (-not (Test-Path -LiteralPath $CaddyLockPath -PathType Leaf)) {
        $caddyLockProblem = "file missing"
    } else {
        try {
            $caddyLock = Get-Content -LiteralPath $CaddyLockPath -Raw -ErrorAction Stop | ConvertFrom-Json -AsHashtable -ErrorAction Stop
        } catch {
            $caddyLockProblem = "unreadable: $($_.Exception.Message)"
        }
        if (-not $caddyLockProblem -and ($caddyLock -isnot [System.Collections.IDictionary] -or $caddyLock['exe_sha256'] -isnot [string] -or $caddyLock['exe_sha256'] -cnotmatch '^[0-9a-f]{64}$')) {
            $caddyLockProblem = "no exe_sha256 (64 lowercase hex)"
        }
    }
    if ($caddyLockProblem) {
        Write-Host "  [WARN] Caddy bytes not checked: $CaddyLockPath - $caddyLockProblem" -ForegroundColor Yellow
        Write-Log "WARN: Caddy bytes not checked: $CaddyLockPath - $caddyLockProblem"
        $script:Warns += "Caddy bytes not checked: caddy.lock $caddyLockProblem ($CaddyLockPath)"
    } else {
        $caddyLockVersion = $caddyLock['version']
        if ($caddyLockVersion -cne $CaddyPinnedVersion) {
            Write-Host "  [WARN] caddy.lock version $caddyLockVersion differs from setup's pinned $CaddyPinnedVersion" -ForegroundColor Yellow
            Write-Log "WARN: caddy.lock version $caddyLockVersion differs from CaddyPinnedVersion $CaddyPinnedVersion"
            $script:Warns += "caddy.lock version $caddyLockVersion differs from setup's pinned $CaddyPinnedVersion"
        }
        $caddyActual = (Get-FileHash -LiteralPath $CaddyBin -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($caddyActual -ceq $caddyLock['exe_sha256']) {
            Write-Host "  [OK] Caddy bytes match caddy.lock $caddyLockVersion." -ForegroundColor Green
            Write-Log "Caddy bytes match caddy.lock $caddyLockVersion (sha256 $caddyActual)"
        } else {
            Write-Host "  [WARN] Caddy bytes differ from caddy.lock $caddyLockVersion`: $CaddyBin" -ForegroundColor Yellow
            Write-Host "         expected sha256 $($caddyLock['exe_sha256'])" -ForegroundColor Gray
            Write-Host "         actual   sha256 $caddyActual" -ForegroundColor Gray
            Write-Log "WARN: Caddy bytes differ from caddy.lock $caddyLockVersion at $CaddyBin (expected $($caddyLock['exe_sha256']), actual $caddyActual)"
            $script:Warns += "Caddy bytes differ from caddy.lock $caddyLockVersion ($CaddyBin)"
        }
    }
}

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

$envLine = "Python: root $($script:EnvReport['Venv'] ?? 'N/A'), device $($script:EnvReport['DaVenv'] ?? 'N/A'), assessment $($script:EnvReport['AsVenv'] ?? 'N/A') | " +
           "Node: $($script:EnvReport['Node'] ?? 'N/A') | " +
           "Git: $($script:EnvReport['Git'] ?? 'N/A') | " +
           "SSH: $($script:EnvReport['SSH'] ?? 'N/A') | " +
           "PS: $PsVer | " +
           "winget: $($script:EnvReport['winget'] ?? 'N/A') | " +
           "LongPaths: $($script:EnvReport['LongPaths'] ?? 'N/A') | " +
           "ExecPolicy: $($script:EnvReport['ExecPolicy'] ?? 'N/A')"

Write-Log "Environment: $envLine"

if ($script:BlockingWarns.Count -eq 0 -and $script:Warns.Count -eq 0) {
    Write-Host "========================================" -ForegroundColor Green
    Write-Host "  Setup complete!" -ForegroundColor Green
    Write-Host "========================================" -ForegroundColor Green
} elseif ($script:BlockingWarns.Count -gt 0) {
    Write-Host "========================================" -ForegroundColor Red
    Write-Host "  Setup completed with BLOCKING warnings" -ForegroundColor Red
    Write-Host "========================================" -ForegroundColor Red
} else {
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
