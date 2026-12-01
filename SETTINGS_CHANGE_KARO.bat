@echo off
title Settings Change Karo - Google Doc aur Sheet
color 0E
cls

echo.
echo  =============================================
echo   SETTINGS CHANGE KARO
echo   Google Doc ID aur Sheet ID badalna
echo  =============================================
echo.
echo  Notepad khul raha hai...
echo  Wahan 2 cheezein change karni hain:
echo.
echo   GOOGLE_DOC_ID  = Aapka Google Doc ID
echo   GOOGLE_SHEET_ID = Aapka Google Sheet ID
echo.
echo  ID kahan milti hai?
echo  Doc link:   docs.google.com/document/d/ [YEH ID HAI] /edit
echo  Sheet link: docs.google.com/spreadsheets/d/ [YEH ID HAI] /edit
echo.
echo  Change karo -- File -- Save (Ctrl+S) -- Notepad band karo
echo  =============================================
echo.
pause

:: .env file Notepad mein kholo
notepad "%~dp0.env"

echo.
echo  =============================================
echo   Settings save ho gayi!
echo   Ab START_KARO.bat se script chalao.
echo  =============================================
echo.
pause

