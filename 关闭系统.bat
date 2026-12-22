@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" -X utf8 start.py --stop
if errorlevel 1 pause
