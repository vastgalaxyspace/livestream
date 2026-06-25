@echo off
setlocal
cd /d "%~dp0"
set "VENV_PY=venv\Scripts\python.exe"

if not exist "%VENV_PY%" (
    echo First run detected. Setting up this PC...
    call setup_and_run.bat
    exit /b %ERRORLEVEL%
)

"%VENV_PY%" -c "import playwright" >nul 2>&1
if errorlevel 1 (
    echo Project environment needs setup or repair...
    call setup_and_run.bat
    exit /b %ERRORLEVEL%
)

"%VENV_PY%" main.py
pause
