@echo off
title Step 1 - Chrome Kholo
color 0A
echo.
echo ============================================
echo   PEHLA KAAM - Chrome Ko Special Mode Mein Kholo
echo ============================================
echo.
echo Pehle purana Chrome band ho raha hai...
taskkill /f /im chrome.exe >nul 2>&1
timeout /t 2 /nobreak >nul

echo Ab Chrome khul raha hai... thoda wait karo...
start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --user-data-dir=C:\ChromeDebug
timeout /t 4 /nobreak >nul

echo.
echo ============================================
echo  Chrome khul gaya! Ab yeh 2 kaam karo:
echo.
echo  1. Chrome mein Quizlet.com pe jao
echo  2. Apne account se LOGIN karo
echo.
echo  Login hone ke baad:
echo  --) 2_Run_Script.bat double-click karo
echo ============================================
echo.
pause

