@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" if exist "webui\update_core.py" goto source
if exist "JM下载助手.exe" (
    start "" "JM下载助手.exe" --update-core
    exit /b
)
echo Missing .venv or JM application. See README.
pause
exit /b 1
:source
".venv\Scripts\python.exe" -X utf8 "webui\update_core.py"
if errorlevel 1 pause
