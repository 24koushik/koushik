@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Run setup.bat first. & exit /b 1)
if not defined ADB if exist "..\scrcpy-win64-v5.0.1\adb.exe" set "ADB=%~dp0..\scrcpy-win64-v5.0.1\adb.exe"
if not defined VOSK_MODEL if exist "..\controller-models\vosk-model-small-en-in-0.4\am\final.mdl" set "VOSK_MODEL=%~dp0..\controller-models\vosk-model-small-en-in-0.4"
if defined ADB (
    "%ADB%" start-server
) else (
    where adb >nul 2>nul && adb start-server
)
.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --loop asyncio
