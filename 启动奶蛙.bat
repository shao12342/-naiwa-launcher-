@echo off
rem Start the frog launcher without a console window.
rem Uses the project venv when present, otherwise the system pythonw.
setlocal
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\pythonw.exe"
if not exist "%PY%" set "PY=pythonw.exe"
start "" "%PY%" "%~dp0run.py"
endlocal
