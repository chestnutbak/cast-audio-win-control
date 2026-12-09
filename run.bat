@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Preparing the app for the first run...
    py -3 -m venv .venv
    if errorlevel 1 goto error
)
".venv\Scripts\python.exe" -c "import pychromecast, pycaw, pystray, PIL" >nul 2>&1
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto error
)
start "" ".venv\Scripts\pythonw.exe" "%~dp0app.py"
exit /b

:error
echo Setup failed. Install Python 3 and try again.
pause
exit /b 1
