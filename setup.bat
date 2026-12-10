@echo off
cd /d "%~dp0"
py -3 -m venv .venv || goto fail
.venv\Scripts\python.exe -m pip install SimConnect || goto fail
echo Setup abgeschlossen. Jetzt start.bat ausfuehren.
pause
exit /b 0
:fail
echo Setup fehlgeschlagen. Python 3 64-bit und Internetverbindung pruefen.
pause
exit /b 1
