@echo off
title Falcon EV - Showroom Management System
cd /d "%~dp0"

:: 1. If bundled standalone python runtime is present in this folder, use it immediately!
if exist "%~dp0pythonw.exe" (
    start "" "%~dp0pythonw.exe" "%~dp0main.py"
    exit /b 0
)
if exist "%~dp0python.exe" (
    start "" "%~dp0python.exe" "%~dp0main.py"
    exit /b 0
)

echo ===================================================
echo     FALCON EV - SHOWROOM MANAGEMENT SYSTEM
echo ===================================================
echo.

:: Detect Python
where python >nul 2>nul
if %errorlevel% neq 0 (
    where py >nul 2>nul
    if %errorlevel% neq 0 (
        echo [ERROR] Python is not installed or not added to PATH.
        echo Please download and install Python 3.10 or newer from:
        echo    https://www.python.org/downloads/
        echo.
        echo NOTE: Make sure to check the box "Add Python to PATH" during installation!
        echo.
        pause
        exit /b 1
    ) else (
        set PY_CMD=py
    )
) else (
    set PY_CMD=python
)

:: Check dependencies
%PY_CMD% -c "import PyQt6, reportlab, barcode, PIL" >nul 2>nul
if %errorlevel% neq 0 (
    echo [INFO] First-time setup: Installing required libraries...
    echo This will only take a minute...
    %PY_CMD% -m pip install -r requirements.txt
    if %errorlevel% neq 0 (
        echo.
        echo [ERROR] Failed to install required packages.
        echo Please check your internet connection and try running:
        echo    pip install -r requirements.txt
        echo.
        pause
        exit /b 1
    )
    echo [OK] Setup completed successfully!
    echo.
)

:: Launch the application
echo [INFO] Starting Falcon EV Showroom Manager...
%PY_CMD% main.py

if %errorlevel% neq 0 (
    echo.
    echo [NOTICE] Application closed with an issue.
    pause
)

