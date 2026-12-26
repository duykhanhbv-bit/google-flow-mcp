@echo off
@chcp 65001 >nul 2>&1
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0"

if not exist "%~dp0.venv\Scripts\python.exe" (
    echo [X] Not installed yet. Run 1_CAI_DAT.bat first.
    pause
    exit /b 1
)
"%~dp0.venv\Scripts\python.exe" "%~dp0scripts\check_install.py"
set "EXIT_CODE=%errorlevel%"
pause
exit /b %EXIT_CODE%
