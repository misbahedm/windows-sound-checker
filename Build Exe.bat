@echo off
title Build WindowsSoundChecker.exe
cd /d "%~dp0"
echo Building standalone WindowsSoundChecker.exe ...
echo (Requires PyInstaller: pip install pyinstaller)
echo.
python build_exe.py
echo.
pause
