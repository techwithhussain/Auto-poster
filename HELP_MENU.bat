@echo off
title CMD - Yeh Kya Hai?
color 0F
cls

echo.
echo  =============================================
echo   CMD (Command Prompt) Kya Hota Hai?
echo  =============================================
echo.
echo  CMD ek black screen hai jisme commands type karte hain.
echo  Hamari automation isi se chalti hai.
echo.
echo  AAPKO CMD USE NAHI KARNA - sirf .bat files
echo  double-click karo, kaam ho jayega!
echo.
echo  =============================================
echo   YAHAN SE KYA KYA KHUL SAKTA HAI:
echo  =============================================
echo.
echo  [1] START_KARO.bat      = Script chalao (main kaam)
echo  [2] SETTINGS_CHANGE_KARO.bat = Doc/Sheet ID badlo
echo  [3] README_GUIDE.txt    = Poori guide padho
echo.
echo  =============================================
echo   AGAR KUCH PROBLEM AAYE:
echo  =============================================
echo.
echo  Problem 1: "Chrome connect nahi hua"
echo  Solution : START_KARO.bat dobara chalao
echo.
echo  Problem 2: "Login nahi hua"
echo  Solution : Chrome mein Quizlet.com pe login karo
echo             phir Enter dabao
echo.
echo  Problem 3: Script beech mein ruk gayi
echo  Solution : START_KARO.bat dobara chalao
echo             Jo posts ho chuke the woh SKIP ho jayenge
echo.
echo  Problem 4: Kuch samajh nahi aaya
echo  Solution : Manager ko batao :)
echo.
echo  =============================================
echo.
echo  Koi bhi file open karna ho toh number type karo:
echo  1 = START_KARO.bat
echo  2 = SETTINGS_CHANGE_KARO.bat  
echo  3 = README_GUIDE.txt
echo  0 = Band karo
echo.

:menu
set /p choice=  Apna choice daalo (0-3): 

if "%choice%"=="1" (
    start "" "%~dp0START_KARO.bat"
    goto end
)
if "%choice%"=="2" (
    start "" "%~dp0SETTINGS_CHANGE_KARO.bat"
    goto end
)
if "%choice%"=="3" (
    start notepad "%~dp0README_GUIDE.txt"
    goto end
)
if "%choice%"=="0" goto end

echo  Galat number! 0 se 3 ke beech daalo.
goto menu

:end
echo.
echo  Khul raha hai...
timeout /t 2 /nobreak >nul

