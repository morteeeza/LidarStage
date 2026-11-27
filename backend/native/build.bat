@echo off
setlocal
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul 2>&1
if errorlevel 1 (
    call "C:\Program Files\Microsoft Visual Studio\18\Community\VC\Auxiliary\Build\vcvars64.bat" >nul 2>&1
)
cd /d "%~dp0"
cl.exe /nologo /O2 /Oi /Ot /arch:AVX2 /std:c++20 /EHsc /W4 /WX- /MD /LD lidar_core.cpp /Fe:lidar_core.dll /link /OPT:REF /OPT:ICF ws2_32.lib winmm.lib
if errorlevel 1 (
    echo BUILD FAILED
    exit /b 1
)
del /q *.obj *.exp 2>nul
echo BUILD SUCCEEDED: %~dp0lidar_core.dll
