@echo off
setlocal EnableExtensions EnableDelayedExpansion
set PIP_DISABLE_PIP_VERSION_CHECK=1
set PIP_NO_INPUT=1
title Start Gepetto Secure Gateway

rem ===== Skip YAML header when executing =====
goto :START

:HEADER_YAML
---
Header_Standard: "V1.2.2"
Title: "Start Gepetto Secure Gateway"
DocType: "Code"
CodeType: "Script"
System: "Gepetto"
Subsystem: "Start"
Component: "Gepetto.Start.Launcher"
FilePath: "Gepetto/start_gepetto_launcher.bat"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: >
  Primary launcher with venv bootstrap: creates venv if missing, installs dependencies,
  activates environment, starts security gateway (non-blocking), and launches full system.
LastReviewed: "2025-10-31"

Author: "Mirko Kubin"
Created_Date: "2025-08-15"
Security_Level: "Internal"
Criticality: "High"
License: "Proprietary"
Version: "2.5.0"

Tech_Stack:
  Language: "Batch"
  Runtime: "Windows CMD"
  Platform: ["Windows"]
  Framework: null
  Protocols: []

Dependencies:
  - type: "File"
    ref: "Gepetto/venv/Scripts/activate.bat"
  - type: "File"
    ref: "Gepetto/requirements.lock"
  - type: "Component"
    ref: "Gepetto.System.SecurityGateway"
  - type: "Service"
    ref: "PowerShell.7.4+"
  - type: "File"
    ref: "Gepetto/start.ps1"

Relationships:
  - target: "Gepetto/venv/Scripts/activate.bat"
    type: "depends_on"
    description: "Activates Python venv; creates if missing"
  - target: "Gepetto/requirements.lock"
    type: "uses"
    description: "Installs pinned packages on first run via venv python"
  - target: "Gepetto.System.SecurityGateway"
    type: "uses"
    description: "Starts background: python system/gateway/security_gateway.py --noninteractive"
  - target: "Gepetto/start.ps1"
    type: "calls"
    description: "pwsh.exe -ExecutionPolicy Bypass (parallel)"

Usage_Context: >
  User-triggered startup with confirmation; validates Python >= 3.11, creates/activates venv,
  hydrates dependencies from requirements.lock using venv's python, launches Security Gateway
  in background, runs system startup via PowerShell 7.4+ in parallel. Bootstrap-ready for fresh machines.

Test_Coverage: 0
Observed_By: []
DocID: "8576065c7a9691a946ec74706ee71ec2"
Correlation_ID: null
Visibility: "Visible"
---
goto :EOF
rem ===== End of YAML header =====

:START
echo(
echo ========================================
echo   Start Gepetto Secure Gateway
echo ========================================
echo(
pushd "%~dp0"

set /p STARTCONFIRM=Are you sure you want to launch the system? [Y/N] 
if /I not "%STARTCONFIRM%"=="Y" (
    echo [X] Start cancelled.
    popd
    exit /b 0
)

rem ---------- Python presence & version check ----------
where python >nul 2>&1
if errorlevel 1 (
    echo [X] Python not found in PATH. Install Python 3.11+ and retry.
    popd
    exit /b 6
)
python -c "import sys; exit(0 if (sys.version_info[0]>=3 and sys.version_info[1]>=11) else 1)"
if errorlevel 1 (
    echo [X] Python ^>= 3.11 required. Current version is too old.
    popd
    exit /b 6
)

rem ---------- Create venv if missing ----------
if not exist "venv\Scripts\python.exe" (
    echo [!] No venv found. Creating one...
    python -m venv "venv"
    if errorlevel 1 (
        echo [X] Failed to create venv.
        popd
        exit /b 7
    )
)

rem ---------- Validate required project files (always) ----------
if not exist "system\gateway\security_gateway.py" (
    echo [X] Missing: system\gateway\security_gateway.py
    popd
    exit /b 3
)

rem ---------- Activate venv ----------
echo [*] Activating Python virtual environment...
call "venv\Scripts\activate.bat"
if errorlevel 1 (
    echo [X] venv activation failed: %errorlevel%
    popd
    exit /b 4
)

rem ---------- Verify venv activation ----------
echo [*] Verifying venv activation...
where python
where pip
"%CD%\venv\Scripts\python.exe" -c "import sys,site;print('[venv]',sys.executable);print('[site]',*site.getsitepackages(),sep=' ')"
rem ensure pip is available inside venv
"%CD%\venv\Scripts\python.exe" -m pip --version >nul 2>&1
if errorlevel 1 (
    echo [!] pip not found, installing...
    "%CD%\venv\Scripts\python.exe" -m ensurepip --upgrade
)

rem ---------- One-time dependency hydration (idempotent) ----------
call :__deps
if errorlevel 1 (
    echo [X] Dependency step failed. See messages above.
    popd
    exit /b 8
)

rem ---------- Start Security Gateway INTERACTIVELY ----------
echo [>] Launching Security Gateway (interactive mode)...
"%CD%\venv\Scripts\python.exe" "%CD%\System\gateway\security_gateway.py"

rem Gateway handles everything: Trust Level, AI start, Debug Mode
rem Script ends here

echo(
echo ========================================
echo [OK] Gateway session completed
echo ========================================
popd
exit /b 0

rem ============================================================================
rem SUBROUTINES
rem ============================================================================

:__deps
setlocal EnableExtensions EnableDelayedExpansion
if exist "requirements.lock" (
    echo [+] Ensuring dependencies from requirements.lock...
    "%CD%\venv\Scripts\python.exe" -m pip install --disable-pip-version-check --no-warn-script-location -r requirements.lock
    if errorlevel 1 ( echo [ERR] pip failed on requirements.lock & endlocal & exit /b 1 )
) else (
    if exist "requirements.txt" (
        echo [+] Ensuring dependencies from requirements.txt...
        "%CD%\venv\Scripts\python.exe" -m pip install --disable-pip-version-check --no-warn-script-location -r requirements.txt
        if errorlevel 1 ( echo [ERR] pip failed on requirements.txt & endlocal & exit /b 1 )
    ) else (
        echo [!] No requirements.lock/requirements.txt found. Skipping package install.
    )
)
endlocal & exit /b 0
