@echo off
cd /d "%~dp0"
title LidarStage Desktop Application
echo ===================================================
echo             Starting LidarStage System             
echo ===================================================
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" desktop.py
) else (
    python desktop.py
)
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Application exited with code %ERRORLEVEL%.
    pause
)
