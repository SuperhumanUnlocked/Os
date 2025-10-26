---
Title: "Start Gepetto Secure Gateway"
DocType: "Code"
CodeType: "Script"
System: "Gepetto"
Subsystem: "Start"
Component: "Gepetto.Start.Launcher"
FilePath: "Gepetto_OS/start_gepetto_launcher.bat"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Author: "Mirko Kubin"
Created_Date: "2025-08-15"
Maturity: "4 - Mature"
Status: "Active"
Summary: >
  Primary launcher activating venv and security gateway.
  Entry point for runtime initialization.
LastReviewed: "2025-10-26"

# --- Optional: Security & Governance ---
Security_Level: "Internal"
Criticality: "High"
License: "Proprietary"

# --- Optional: Versioning & Lifecycle ---
Version: "2.1.0"
Deprecated_Date: null
Retired_Date: null

# --- Optional: Technical Context ---
Tech_Stack:
  Language: "Batch"
  Runtime: "Windows CMD"
  Platform: ["Windows"]
  Framework: null
  Protocols: []

# --- Optional: Dependencies & Relations ---
Dependencies:
  - type: "Component"
    ref: "Gepetto.Security.Gateway"
  - type: "Service"
    ref: "Windows.PowerShell"
  - type: "Package"
    ref: "pip:virtualenv==20.26.2"

Relates_To:
  - "docs/3.1_Gepetto_OS.md"
  - "docs/3.1.2_Gepetto_OS_Start.md"

Relationships:
  - target: "Gepetto.Security.Gateway"
    type: "uses"
    description: "Initializes and validates access"
  - target: "Windows.PowerShell"
    type: "depends_on"
    description: "Executes AI startup script"

# --- Optional: Observability & Identity ---
Test_Coverage: 0
Observed_By: []
DocID: "8576065c7a9691a946ec74706ee71ec2"
Correlation_ID: null
Visibility: "Visible"
---

@echo off
title 🚀 Start Gepetto Secure Gateway
echo 🚀 Start Gepetto Secure Gateway
echo ---------------------------------------------
set /p STARTCONFIRM=Are you sure you want to launch the system? [Y/N] 
if /I not "%STARTCONFIRM%"=="Y" (
    echo ❌ Start cancelled.
    pause
    exit /b
)

:: Start the Security Gateway
echo 🛡️ Launching Security Gateway...
call "%~dp0..\venv\Scripts\activate.bat"
python "%~dp0..\gateway\security_gateway.py"

:: Start optional AI script if it exists
if exist "%~dp0start.ps1" (
    echo 🧠 Launching AI start script...
    powershell -ExecutionPolicy Bypass -File "%~dp0start.ps1"
) else (
    echo ⚠️ AI start script not found: start.ps1
)

echo ---------------------------------------------
pause
