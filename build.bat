@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Bitte zuerst setup.bat ausfuehren. & pause & exit /b 1)
.venv\Scripts\python.exe -m pip install pyinstaller || goto fail
.venv\Scripts\python.exe -m PyInstaller --noconfirm --onedir --windowed --name RadioPilot --collect-all SimConnect radio_pilot.py || goto fail
echo Fertig: dist\RadioPilot\RadioPilot.exe
pause
exit /b 0
:fail
echo Build fehlgeschlagen.
pause
exit /b 1
