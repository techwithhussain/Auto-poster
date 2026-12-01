@echo off
title Odoo Getting Started Auto Poster
color 0D
cls

echo.
echo  =============================================
echo   ODOO AUTO POSTER (Getting Started Forum)
echo  =============================================
echo.
echo  Account: lojem58482@drtall.com
echo  Target : odoo.com/forum/getting-started-3/ask
echo.
echo  [1/3] Chrome khul raha hai... ruko...
echo.

taskkill /f /im chrome.exe >nul 2>&1
timeout /t 2 /nobreak >nul

start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --user-data-dir=C:\ChromeDebugOdoo https://www.odoo.com/web/login
timeout /t 4 /nobreak >nul

echo  [2/3] Chrome khul gaya!
echo.
echo  =============================================
echo   AB KARO:
echo   Chrome mein Odoo pe login karo:
echo     Email   : lojem58482@drtall.com
echo     Password: qwerty7@@
echo   Login hone ke baad yahan ENTER dabao
echo  =============================================
echo.
pause

cls
echo.
echo  =============================================
echo   ODOO AUTO POSTER - Chal Raha Hai...
echo  =============================================
echo.
echo  [3/3] Script shuru ho rahi hai...
echo  ROKNA HO: Ctrl+C dabao
echo  =============================================
echo.

cd /d %~dp0
.venv\Scripts\python.exe scripts\post_odoo_getting_started.py --delay 15

echo.
echo  =============================================
echo   KAAM KHATAM! URLs Google Sheet mein check karo.
echo  =============================================
echo.
pause

