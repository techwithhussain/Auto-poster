@echo off
cd /d %~dp0
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "app.py"
) else (
    echo .venv not found! Pehle SETUP_OFFICE_PC.bat chalao.
    pause
)

