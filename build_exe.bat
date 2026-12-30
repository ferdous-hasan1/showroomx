@echo off
setlocal enabledelayedexpansion
title Falcon EV - Windows Executable Builder
color 0A
cd /d "%~dp0"

echo ==============================================================================
echo           FALCON EV SHOWROOM ERP - WINDOWS STANDALONE BUILDER
echo ==============================================================================
echo.
echo This script compiles Falcon EV into a self-contained Windows executable
echo that runs on any Windows 10 / 11 PC without requiring Python or downloads.
echo.

:: 1. Verify Python
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python is not found in your PATH!
    echo Please install Python 3.10, 3.11, or 3.12 from https://www.python.org
    echo and ensure "Add Python to PATH" is checked.
    echo.
    pause
    exit /b 1
)

echo [OK] Python is installed.
echo.

:: 2. Install / Verify Build Dependencies
echo [1/3] Verifying and installing build dependencies...
python -m pip install --upgrade pip
python -m pip install pyinstaller PyQt6 reportlab python-barcode pillow cryptography
if %errorlevel% neq 0 (
    echo [ERROR] Failed to install build requirements.
    pause
    exit /b 1
)
echo [OK] All dependencies ready.
echo.

:: 3. Clean previous build artifacts
echo [2/3] Cleaning previous build folders...
if exist "build" rmdir /s /q "build"
if exist "dist\FalconEV" rmdir /s /q "dist\FalconEV"
echo [OK] Cleaned.
echo.

:: 4. Build executable using PyInstaller spec
echo [3/3] Compiling Falcon EV Standalone Executable...
python -m PyInstaller --clean --noconfirm falcon_ev.spec
if %errorlevel% neq 0 (
    echo [ERROR] PyInstaller build failed! Check errors above.
    pause
    exit /b 1
)

:: 5. Ensure runtime directories exist in output
if not exist "dist\FalconEV\invoices" mkdir "dist\FalconEV\invoices"
if not exist "dist\FalconEV\barcodes" mkdir "dist\FalconEV\barcodes"
if not exist "dist\FalconEV\reports" mkdir "dist\FalconEV\reports"
if not exist "dist\FalconEV\backups" mkdir "dist\FalconEV\backups"

:: 6. Ensure clean database exists in output
if not exist "dist\FalconEV\falcon_ev.db" (
    if exist "falcon_ev.db" (
        copy /y "falcon_ev.db" "dist\FalconEV\falcon_ev.db" >nul
    )
)

echo.
echo ==============================================================================
echo [SUCCESS] Standalone Windows application built successfully!
echo.
echo Application folder:
echo     %~dp0dist\FalconEV\
echo.
echo Executable file:
echo     %~dp0dist\FalconEV\FalconEV.exe
echo.
echo You can zip the "dist\FalconEV" folder and send it to your friend!
echo Your friend just needs to extract it and double-click FalconEV.exe.
echo Zero installation or downloads required on their PC!
echo ==============================================================================
echo.
pause
