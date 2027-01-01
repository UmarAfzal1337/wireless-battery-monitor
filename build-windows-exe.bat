@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
)

".venv\Scripts\pip.exe" install -q -r requirements.txt pyinstaller
".venv\Scripts\pyinstaller.exe" ^
    --noconsole ^
    --onefile ^
    --name "WirelessBatteryMonitor" ^
    --add-data "battery_monitor\web\index.html;battery_monitor\web" ^
    battery_monitor\__main__.py

echo.
echo Build complete! Standalone executable: dist\WirelessBatteryMonitor.exe
pause
