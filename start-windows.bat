@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>&1
if errorlevel 1 (
    echo Python 3.10+ is required. Download it from https://www.python.org/downloads/
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Setting up local virtual environment...
    python -m venv .venv
)

echo Installing/checking dependencies...
".venv\Scripts\pip.exe" install -q -r requirements.txt

echo Starting Wireless Battery Monitor in the system tray...
start "" ".venv\Scripts\pythonw.exe" -m battery_monitor --open %*
