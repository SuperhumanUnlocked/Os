@echo off
setlocal EnableExtensions EnableDelayedExpansion
set PIP_DISABLE_PIP_VERSION_CHECK=1
set PIP_NO_INPUT=1
title Start Gepetto Secure Gateway

rem ===== Skip YAML header when executing =====
goto :START

:HEADER_YAML
---
Header_Standard: "V1.3"
Title: "Start Gepetto Secure Gateway"
DocType: "Code"
System: "Gepetto"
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
DocID: "9f2c3ad0b3f54f2c9a8d2a7e4a1b77a1"
Visibility: "Visible"

Calls:
  - "Gepetto.System.SecurityGateway"
  - "Gepetto.Start.Main"

DependsOn:
  - "service:PowerShell.7.4+"
  - "file:Gepetto/venv/Scripts/activate.bat"
  - "file:Gepetto/requirements.lock"

Author: "Mirko Kubin"
Created_Date: "2025-08-15"
Version: "2.5.0"
CodeType: "Script"
Security_Level: "Internal"
Criticality: "High"
License: "Proprietary"
Tech: ["Batch", "CMD"]
Usage_Context: >
  User entry point: double-click to start full Gepetto system with security checks.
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
