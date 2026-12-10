@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Bitte zuerst setup.bat ausfuehren. & pause & exit /b 1)
.venv\Scripts\python.exe radio_pilot.py
if errorlevel 1 pause
