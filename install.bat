@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title LidarStage - System Installer

echo ============================================================
echo              LIDARSTAGE - SYSTEM INSTALLER
echo ============================================================
echo.

:: ------------------------------------------------------------
:: 1. Locate Python 3.10+
:: ------------------------------------------------------------
set "PYTHON_CMD="
where python >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    for /f "tokens=2 delims= " %%v in ('python --version 2^>^&1') do set "PY_VER=%%v"
    set "PYTHON_CMD=python"
)

if not defined PYTHON_CMD (
    where py >nul 2>&1
    if %ERRORLEVEL% EQU 0 (
        for /f "tokens=2 delims= " %%v in ('py -3 --version 2^>^&1') do set "PY_VER=%%v"
        set "PYTHON_CMD=py -3"
    )
)

if not defined PYTHON_CMD (
    echo [ERROR] Python 3.10+ was not found on this system.
    echo.
    echo Please install Python 3.10 or newer from https://www.python.org/downloads/
    echo IMPORTANT: Check "Add Python to PATH" during installation.
    echo.
    where winget >nul 2>&1
    if %ERRORLEVEL% EQU 0 (
        set /p "INSTALL_PY=Attempt automatic Python 3.12 install via winget? [Y/N]: "
        if /i "!INSTALL_PY!"=="Y" (
            winget install --id Python.Python.3.12 -e --source winget
            echo.
            echo Please close this window, open a new terminal, and run install.bat again.
            pause
            exit /b 1
        )
    )
    pause
    exit /b 1
)

for /f "tokens=1,2 delims=." %%a in ("%PY_VER%") do (
    set "PY_MAJOR=%%a"
    set "PY_MINOR=%%b"
)
echo [OK] Found Python %PY_VER% (%PYTHON_CMD%)
if %PY_MAJOR% LSS 3 (
    echo [ERROR] Python 3.10+ is required. Found %PY_VER%.
    pause
    exit /b 1
)
if %PY_MAJOR% EQU 3 if %PY_MINOR% LSS 10 (
    echo [WARNING] Python 3.10+ is recommended. Found %PY_VER%. Continuing anyway...
)

:: ------------------------------------------------------------
:: 2. Create / Reuse Local Virtual Environment (.venv)
:: ------------------------------------------------------------
echo.
echo [Step 1/5] Setting up Python virtual environment (.venv)...
if not exist ".venv\Scripts\python.exe" (
    %PYTHON_CMD% -m venv .venv
    if errorlevel 1 (
        echo [WARNING] Could not create .venv. Falling back to system Python...
        set "VENV_PYTHON=%PYTHON_CMD%"
    ) else (
        set "VENV_PYTHON="%~dp0.venv\Scripts\python.exe""
        echo [OK] Created .venv
    )
) else (
    set "VENV_PYTHON="%~dp0.venv\Scripts\python.exe""
    echo [OK] Using existing .venv
)

:: ------------------------------------------------------------
:: 3. Install Python Requirements
:: ------------------------------------------------------------
echo.
echo [Step 2/5] Installing Python dependencies from requirements.txt...
%VENV_PYTHON% -m pip install --upgrade pip --quiet
%VENV_PYTHON% -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install Python requirements.
    echo Check your internet connection and try running install.bat again.
    pause
    exit /b 1
)
echo [OK] Python dependencies installed.

:: ------------------------------------------------------------
:: 4. Verify Native C++ Engine (lidar_core.dll)
:: ------------------------------------------------------------
echo.
echo [Step 3/5] Checking Native C++20 HyperCore Engine (lidar_core.dll)...
%VENV_PYTHON% -c "import sys; sys.path.insert(0, '.'); from backend.native_engine import NATIVE_AVAILABLE; print('NATIVE_AVAILABLE=' + str(NATIVE_AVAILABLE)); sys.exit(0 if NATIVE_AVAILABLE else 1)"
if errorlevel 1 (
    echo [WARNING] Native lidar_core.dll could not be loaded.
    echo           This usually means Microsoft Visual C++ 2015-2022 Redistributable ^(x64^) is missing.
    echo           The app will still run in Python fallback mode, or you can install VC++ Redistributable:
    echo           https://aka.ms/vs/17/release/vc_redist.x64.exe
    where winget >nul 2>&1
    if %ERRORLEVEL% EQU 0 (
        set /p "INSTALL_VC=Install Microsoft VC++ Redistributable (x64) via winget now? [Y/N]: "
        if /i "!INSTALL_VC!"=="Y" (
            winget install --id Microsoft.VCRedist.2015+.x64 -e --source winget
        )
    )
) else (
    echo [OK] Native C++20 HyperCore Engine loaded successfully.
)

:: ------------------------------------------------------------
:: 5. Verify Frontend Assets & Desktop Runtime (Edge / Chrome)
:: ------------------------------------------------------------
echo.
echo [Step 4/5] Checking Frontend assets and Desktop runtime...
if exist "frontend\dist\index.html" (
    echo [OK] Pre-built frontend found at frontend\dist\index.html
) else (
    echo [WARNING] frontend\dist\index.html not found. Checking for npm...
    where npm >nul 2>&1
    if %ERRORLEVEL% EQU 0 (
        pushd frontend
        call npm install && call npm run build
        popd
    ) else (
        echo [ERROR] frontend\dist\index.html is missing and Node.js/npm is not installed.
        pause
        exit /b 1
    )
)

set "BROWSER_FOUND=0"
if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" set "BROWSER_FOUND=1"
if exist "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" set "BROWSER_FOUND=1"
if exist "%LocalAppData%\Microsoft\Edge\Application\msedge.exe" set "BROWSER_FOUND=1"
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" set "BROWSER_FOUND=1"
if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" set "BROWSER_FOUND=1"
if "%BROWSER_FOUND%"=="1" (
    echo [OK] Desktop App runtime ^(Edge/Chrome^) found.
) else (
    echo [WARNING] Edge/Chrome not found in standard paths. You can still open http://127.0.0.1:8080 in any browser.
)

:: ------------------------------------------------------------
:: 6. Verify Saved Configuration & Core Imports
:: ------------------------------------------------------------
echo.
echo [Step 5/5] Verifying saved configuration and core modules...
%VENV_PYTHON% -c "import sys; sys.path.insert(0, '.'); from backend.config import load_config; from backend.server import LidarStageCore, LidarStageServer; cfg = load_config(); print('[OK] Config loaded | Preset:', cfg.preset_name, '| Serial Port:', cfg.serial.port)"
if errorlevel 1 (
    echo [ERROR] Configuration or core module verification failed!
    pause
    exit /b 1
)

:: ------------------------------------------------------------
:: 7. Optional Desktop Shortcut
:: ------------------------------------------------------------
echo.
set /p "MAKE_SHORTCUT=Create a Desktop shortcut for LidarStage? [Y/N]: "
if /i "%MAKE_SHORTCUT%"=="Y" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut([Environment]::GetFolderPath('Desktop') + '\LidarStage.lnk'); $s.TargetPath = '%~dp0LidarStage.bat'; $s.WorkingDirectory = '%~dp0'; $s.Description = 'LidarStage Desktop Application'; $s.Save()"
    if %ERRORLEVEL% EQU 0 (
        echo [OK] Desktop shortcut created: LidarStage.lnk
    ) else (
        echo [WARNING] Could not create Desktop shortcut.
    )
)

echo.
echo ============================================================
echo   INSTALLATION COMPLETE!
echo   To start LidarStage, double-click: LidarStage.bat
echo   (If using a physical LiDAR, check your COM port in Device Manager)
echo ============================================================
echo.
pause
