@echo off
chcp 65001 >nul
title Editor Lo v2.0 (RealCore Windows) - Quick Launch
cd /d "%~dp0.."
where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [LOI] May chua cai Python 3.11+.
    echo Hay cai Python 3.11+ hoac tai file EditorLo-v2.0.0-Windows-Setup.exe tu GitHub Actions!
    pause
    exit /b 1
)
python -c "import webview, psutil, PIL" >nul 2>nul
if %errorlevel% neq 0 (
    echo [SETUP] Dang cai thu vien giao dien Windows (pywebview, psutil, pillow)...
    python -m pip install --upgrade pywebview psutil pillow
)
python Windows\editorlo_launcher.py
if %errorlevel% neq 0 pause
