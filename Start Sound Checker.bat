@echo off
title Windows Sound Checker
cd /d "%~dp0"
echo ====================================================
echo   Windows Sound Checker - Audio Glitch Diagnostic
echo ====================================================
echo.

set "PY_CMD="
where python >nul 2>nul && set "PY_CMD=python"
if "%PY_CMD%"=="" (
    where py >nul 2>nul && set "PY_CMD=py -3"
)
if "%PY_CMD%"=="" (
    echo ERROR: Python 3 is not installed or not in PATH.
    echo Download Python 3 from https://www.python.org/downloads/
    echo Make sure to check "Add python.exe to PATH" during installation.
    echo.
    pause
    exit /b 1
)

if not exist "bin\WasapiHelper.exe" (
    echo Compiling native Windows WASAPI audio helper from src\WasapiHelper.cs ...
    mkdir bin 2>nul
    set "CSC_EXE=C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    if not exist "%CSC_EXE%" set "CSC_EXE=C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"
    if not exist "%CSC_EXE%" (
        echo ERROR: Built-in Windows .NET Framework csc.exe compiler was not found.
        pause
        exit /b 1
    )
    "%CSC_EXE%" /nologo /target:exe /optimize+ /out:bin\WasapiHelper.exe src\WasapiHelper.cs
    if errorlevel 1 (
        echo ERROR: Failed to compile WasapiHelper.exe
        pause
        exit /b 1
    )
)

echo Starting Sound Checker at http://127.0.0.1:8765 ...
echo Keep this window open while using the Sound Checker dashboard.
echo.
%PY_CMD% src\server.py --port 8765
pause
