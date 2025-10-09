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
