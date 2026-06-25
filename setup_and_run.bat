@echo off
setlocal
set "VENV_DIR=venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"

echo ========================================
echo LiveStreamData Application Setup
echo ========================================
echo.

:: Check if Python is installed
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python is not installed or not in PATH
    echo Please install Python 3.8+ and try again
    pause
    exit /b 1
)

echo Python found
python --version

:: Create or repair the virtual environment.
if exist "%VENV_PY%" (
    "%VENV_PY%" -c "import sys" >nul 2>&1
    if errorlevel 1 (
        echo.
        echo Existing virtual environment is broken. Recreating it...
        python -m venv --clear "%VENV_DIR%"
        if errorlevel 1 (
            echo ERROR: Failed to recreate virtual environment
            pause
            exit /b 1
        )
        echo Virtual environment recreated
    ) else (
        echo Virtual environment already works
    )
) else (
    echo.
    echo Creating virtual environment...
    python -m venv "%VENV_DIR%"
    if errorlevel 1 (
        echo ERROR: Failed to create virtual environment
        pause
        exit /b 1
    )
    echo Virtual environment created
)

:: Verify the project Python can start.
"%VENV_PY%" -c "import sys; print(sys.executable)"
if errorlevel 1 (
    echo ERROR: Project Python is not usable
    pause
    exit /b 1
)

:: Upgrade pip
echo.
echo Upgrading pip...
"%VENV_PY%" -m pip install --upgrade pip
if errorlevel 1 (
    echo ERROR: Failed to upgrade pip
    pause
    exit /b 1
)
echo Pip upgraded

:: Install requirements
echo.
echo Installing requirements...
"%VENV_PY%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo ERROR: Failed to install requirements
    pause
    exit /b 1
)
echo Requirements installed

:: Install Playwright browsers
echo.
echo Installing Playwright browsers...
"%VENV_PY%" -m playwright install chromium
if errorlevel 1 (
    echo ERROR: Failed to install Playwright browsers
    pause
    exit /b 1
)
echo Playwright browsers installed

:: Check if configuration files exist
echo.
echo Checking configuration files...
if not exist "app\config\users.json" (
    echo ERROR: app\config\users.json not found
    echo Please ensure your configuration files are in place
    pause
    exit /b 1
)
echo Configuration files found

:: Check if credentials exist
if not exist ".env" (
    echo WARNING: .env not found
    echo OCR functionality may not work without Google Cloud credentials
) else (
    findstr /C:"GOOGLE_SERVICE_ACCOUNT_JSON=" ".env" >nul
    if errorlevel 1 (
        echo WARNING: GOOGLE_SERVICE_ACCOUNT_JSON not found in .env
        echo OCR functionality may not work without Google Cloud credentials
    )
)

echo.
echo ========================================
echo Starting Application...
echo ========================================
echo.

:: Start main application
echo Starting main application...
"%VENV_PY%" main.py

echo.
echo ========================================
echo Application stopped
echo ========================================
pause
