@echo off
title Quizlet Auto Poster
color 0A
cls

echo.
echo  =============================================
echo   QUIZLET AUTO POSTER - Sab Kuch Automatic!
echo  =============================================
echo.
echo  Yeh script automatically karega:
echo   - Google Doc se content padega
echo   - Quizlet pe post karega
echo   - URL Google Sheet mein save karega
echo.
echo  =============================================
echo.
echo  [1/3] Chrome khul raha hai... ruko...
echo.

:: Pehle Chrome band karo
taskkill /f /im chrome.exe >nul 2>&1
timeout /t 2 /nobreak >nul

:: Chrome special mode mein kholo
start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --user-data-dir=C:\ChromeDebug
timeout /t 4 /nobreak >nul

echo  [2/3] Chrome khul gaya!
echo.
echo  =============================================
echo   AB KARO:
echo   Chrome mein Quizlet.com pe jao
echo   Apne account se LOGIN karo
echo   Login hone ke baad yahan wapas aao
echo  =============================================
echo.
pause

cls
echo.
echo  =============================================
echo   QUIZLET AUTO POSTER - Chal Raha Hai...
echo  =============================================
echo.
echo  [3/3] Script shuru ho rahi hai...
echo.
echo  ROKNA HO:     Ctrl+C dabao, phir Y dabao
echo  DOBARA CHALU: Is file ko phir double-click karo
echo                (Jo ho chuka hai woh skip ho jayega)
echo  =============================================
echo.

cd /d %~dp0
.venv\Scripts\python.exe scripts\post_quizlet.py --delay 10

echo.
echo  =============================================
echo   SAB POSTS HO GAYE! Mubarak Ho!
echo.
echo   URLs Google Sheet mein save ho gaye hain.
echo   Sheet check karo:
echo   docs.google.com/spreadsheets
echo  =============================================
echo.
pause

