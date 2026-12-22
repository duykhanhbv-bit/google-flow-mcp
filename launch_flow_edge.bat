@echo off
@chcp 65001 >nul 2>&1
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\launch_flow_chrome.ps1" -Browser edge %*
set "EXIT_CODE=%errorlevel%"
if not "%EXIT_CODE%"=="0" (
    echo [X] Khoi dong Microsoft Edge CDP that bai (ma loi %EXIT_CODE%).
    pause
)
exit /b %EXIT_CODE%
