@echo off
@chcp 65001 >nul 2>&1
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0"

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\launch_flow_chrome.ps1" -Browser edge -Port 9222 %*
set "EXIT_CODE=%errorlevel%"
if not "%EXIT_CODE%"=="0" echo [X] Could not start Edge CDP on port 9222 (code %EXIT_CODE%).
pause
exit /b %EXIT_CODE%
