---
Title: "Start Gepetto Secure Gateway"
DocType: "Script"
System: "3.1_Gepetto_OS.md"
System_Ref: "docs/3.1_Gepetto_OS.md"
Subsystem: "3.1.2_Gepetto_OS_Start.md"
Subsystem_Ref: "docs/3.1.2_Gepetto_OS_Start.md"
Component: "GepettoOS.Start.Launcher"
Layer: "Presentation"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Summary: "Primary launcher activating venv and security gateway."
LastReviewed: "2025-10-24"
Status: "Active"
Criticality: "High"
Security_Level: "Internal"
Dependencies: ["Python 3.11", "venv", "PowerShell"]
Tech: ["Batch"]
Version: "2.1.0"
---

@echo off
title 🚀 Start Gepetto Secure Gateway
echo ­ƒÜÇ Start Gepetto Secure Gateway
echo ---------------------------------------------
set /p STARTCONFIRM=Are you sure you want to launch the system? [Y/N] 
if /I not "%STARTCONFIRM%"=="Y" (
    echo ❌ Start cancelled.
    pause
    exit /b
)

:: Start the Security Gateway
echo 🛡️ Launching Security Gateway...
call "%~dp0venv\Scripts\activate.bat"
python "%~dp0gateway\security_gateway.py"

:: Start optional AI script if it exists
if exist "%~dp0start.ps1" (
    echo 🧠 Launching AI start script...
    powershell -ExecutionPolicy Bypass -File "%~dp0start.ps1"
) else (
    echo ⚠️ AI start script not found: start.ps1
)

echo ---------------------------------------------
pause
