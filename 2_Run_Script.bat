@echo off
title Step 2 - Posting Chal Raha Hai...
color 0B
echo.
echo ============================================
echo   DOOSRA KAAM - Quizlet Pe Post Karna Shuru
echo ============================================
echo.
echo Yeh script automatically:
echo  - Google Doc se content padegi
echo  - Quizlet pe post karegi
echo  - URL Google Sheet mein save karegi
echo.
echo ROKNA HO BEECH MEIN: Ctrl+C dabao
echo DOBARA CHALAO: Wahan se shuru hogi jahan ruki thi
echo ============================================
echo.

cd /d %~dp0
.venv\Scripts\python.exe scripts\post_quizlet.py --delay 10

echo.
echo ============================================
echo  SAB POSTS HO GAYE!
echo  Live URLs Google Sheet mein save ho gaye hain.
echo  Sheet check karo: docs.google.com/spreadsheets
echo ============================================
echo.
pause

