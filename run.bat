@echo off
title LidarStage Desktop Application
echo ===================================================
echo             Starting LidarStage System             
echo ===================================================
python desktop.py
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Application exited with code %ERRORLEVEL%.
    pause
)
