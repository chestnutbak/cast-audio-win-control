@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-startup.ps1"
if errorlevel 1 (
    echo Could not enable startup.
    pause
    exit /b 1
)
echo Startup enabled for the current Windows user.
pause
