@echo off
cd /d "%~dp0"
where python >nul 2>nul || (echo Python 3.11 is required. & exit /b 1)
if not exist .venv\Scripts\python.exe python -m venv .venv || exit /b 1
set "DEPS=requirements.txt"
if /i "%~1"=="hardware" set "DEPS=requirements-hardware.txt"
.venv\Scripts\python.exe -m pip install -r "%DEPS%"
