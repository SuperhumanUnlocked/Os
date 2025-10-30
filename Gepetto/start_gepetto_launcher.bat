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
  Primary launcher activating venv and security gateway.
  Entry point for runtime initialization with user confirmation.
LastReviewed: "2025-10-30"

Author: "Mirko Kubin"
Created_Date: "2025-08-15"
Security_Level: "Internal"
Criticality: "High"
License: "Proprietary"
Version: "2.3.0"

Tech_Stack:
  Language: "Batch"
  Runtime: "Windows CMD"
  Platform: ["Windows"]
  Framework: null
  Protocols: []

Dependencies:
  - type: "File"
    ref: "Gepetto/venv/Scripts/activate.bat"
  - type: "Component"
    ref: "Gepetto.Security.Gateway"
  - type: "Service"
    ref: "PowerShell.7.4+"
  - type: "File"
    ref: "Gepetto/start.ps1"

Relationships:
  - target: "Gepetto/venv/Scripts/activate.bat"
    type: "depends_on"
    description: "Activates Python venv"
  - target: "Gepetto.Security.Gateway"
    type: "uses"
    description: "start \"Gateway\" cmd /c python gateway/security_gateway.py"
  - target: "Gepetto/start.ps1"
    type: "calls"
    description: "pwsh.exe -ExecutionPolicy Bypass (parallel)"

Usage_Context: >
  User-triggered startup with confirmation; validates deps, activates venv,
  launches Security Gateway in background, runs system startup via PowerShell 7.4+ in parallel.

Test_Coverage: 0
Observed_By: []
DocID: "8576065c7a9691a946ec74706ee71ec2"
Correlation_ID: null
Visibility: "Visible"
---

@echo off
setlocal enabledelayedexpansion
title 🚀 Start Gepetto Secure Gateway
echo 🚀 Start Gepetto Secure Gateway
echo ---------------------------------------------

set /p STARTCONFIRM=Are you sure you want to launch the system? [Y/N] 
if /I not "%STARTCONFIRM%"=="Y" (
    echo ❌ Start cancelled.
    exit /b 0
)

rem Validate deps
if not exist "%~dp0venv\Scripts\activate.bat" (
    echo ❌ Missing: venv\Scripts\activate.bat
    exit /b 2
)
if not exist "%~dp0system\gateway\security_gateway.py" (
    echo ❌ Missing: system\gateway\security_gateway.py
    exit /b 3
)

rem Check PowerShell 7.4+ availability
where pwsh.exe >nul 2>&1 || (
    echo ❌ PowerShell 7.4+ ^(pwsh.exe^) not found
    echo    Install from: https://github.com/PowerShell/PowerShell/releases
    exit /b 5
)

rem Activate venv
echo 🐍 Activating Python virtual environment...
call "%~dp0venv\Scripts\activate.bat"
if errorlevel 1 (
    echo ❌ venv activation failed: %errorlevel%
    exit /b 4
)

rem Start gateway in background window (non-blocking, noninteractive)
echo 🛡️ Launching Security Gateway (background)...
start "Gepetto Gateway" cmd /c "\"%~dp0venv\Scripts\python.exe\" \"%~dp0system\gateway\security_gateway.py\" --noninteractive --trust-level 3 --no-launch"

rem Small delay to let gateway come up (optional)
timeout /t 2 /nobreak >nul

rem Run system startup in parallel via PowerShell 7.4+
if exist "%~dp0start.ps1" (
    echo 🧠 Launching AI start script (PowerShell 7.4+)...
    pwsh.exe -ExecutionPolicy Bypass -File "%~dp0start.ps1"
    if errorlevel 1 echo ⚠️ start.ps1 exited with code %errorlevel%
) else (
    echo ⚠️ AI start script not found: start.ps1
)

echo ---------------------------------------------
echo ✅ Startup sequence triggered
exit /b 0
