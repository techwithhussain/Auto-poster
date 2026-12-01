@echo off
title AutoPoster Pro - First Time Office PC Setup
color 0A
cls

echo.
echo  =============================================
echo   AUTOPOSTER PRO - First Time Setup
echo  =============================================
echo.
echo  Yeh sirf EK BAAR chalana hai naye PC par!
echo  Make sure Python 3.11+ installed hai (Add to PATH ticked).
echo.
pause

cd /d %~dp0

echo [1/3] Creating .venv ...
python -m venv .venv
if errorlevel 1 (
    echo.
    echo  ERROR: Python nahi mila! Pehle python.org se Python install karo ("Add Python to PATH" tick karke).
    pause
    exit /b 1
)

echo [2/3] Installing libraries ...
.venv\Scripts\pip.exe install -r requirements.txt

echo [3/3] Installing Playwright Chromium ...
.venv\Scripts\playwright.exe install chromium

echo.
echo  =============================================
echo   SETUP COMPLETE!
echo   Ab LAUNCH_APP.bat double-click karo!
echo  =============================================
echo.
pause

