@echo off
cd /d "%~dp0"
if exist "RadioPilot.exe" (start "" "RadioPilot.exe" %* & exit /b)
if exist "dist\RadioPilot.exe" (start "" "dist\RadioPilot.exe" %* & exit /b)
if not exist ".venv\Scripts\pythonw.exe" (call setup.bat || exit /b 1)
start "" ".venv\Scripts\pythonw.exe" "radio_pilot.py" %*
