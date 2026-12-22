@echo off
@chcp 65001 >nul 2>&1
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "PY_EXE=C:\Python312\tools\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=python"

"%PY_EXE%" "%~dp0scripts\install_antigravity_mcp.py" %*
set "EXIT_CODE=%errorlevel%"
if not "%EXIT_CODE%"=="0" (
    echo [X] Cai dat MCP that bai (ma loi %EXIT_CODE%).
)
pause
exit /b %EXIT_CODE%
