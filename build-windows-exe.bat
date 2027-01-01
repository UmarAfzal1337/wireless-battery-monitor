@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>&1
if errorlevel 1 (
    echo Python 3.10+ is required to build the .exe locally.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
)

".venv\Scripts\pip.exe" install -q -r requirements.txt pyinstaller
".venv\Scripts\pyinstaller.exe" ^
    --noconfirm ^
    --clean ^
    --noconsole ^
    --onefile ^
    --name "WirelessBatteryMonitor" ^
    --icon "assets\app.ico" ^
    --add-data "assets\app.ico;assets" ^
    --add-data "battery_monitor\web\index.html;battery_monitor\web" ^
    --hidden-import "hid" ^
    --hidden-import "pystray._win32" ^
    --hidden-import "PIL._tkinter_finder" ^
    --collect-all "hid" ^
    run_app.py

echo.
echo Build complete! Single-file executable: dist\WirelessBatteryMonitor.exe
pause
