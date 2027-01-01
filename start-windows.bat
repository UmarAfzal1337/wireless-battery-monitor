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

REM Gracefully stop any previous running instance on port 47821 so updates always load cleanly
powershell -NoProfile -NonInteractive -Command "try { Invoke-WebRequest -Method Post -Uri 'http://127.0.0.1:47821/api/shutdown' -TimeoutSec 2 | Out-Null; Start-Sleep -Milliseconds 600 } catch {}" >nul 2>&1

REM Also stop any stale pythonw.exe running battery_monitor from earlier versions without /api/shutdown
powershell -NoProfile -NonInteractive -Command "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe' OR Name='python.exe'\" | Where-Object { $_.CommandLine -like '*battery_monitor*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1

echo Starting Wireless Battery Monitor in the system tray...
start "" ".venv\Scripts\pythonw.exe" -m battery_monitor --open %*
