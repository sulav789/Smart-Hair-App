@echo off
setlocal
cd /d "%~dp0"

echo ============================================================
echo   Smart Student Hair-Length Monitoring System (Windows 11)
echo ============================================================
echo.

set "PYTHON_EXE="
if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else (
    where python >nul 2>&1
    if %errorlevel%==0 (
        set "PYTHON_EXE=python"
    )
)

if "%PYTHON_EXE%"=="" (
    echo [ERROR] Python 3.10+ or .venv was not found.
    echo Run the setup instructions in README.md to create .venv and install requirements.txt.
    pause
    exit /b 1
)

echo Checking required Python packages...
"%PYTHON_EXE%" -c "import flask, cv2, numpy, openpyxl, reportlab" >nul 2>&1
if errorlevel 1 (
    echo Installing dependencies from requirements.txt...
    "%PYTHON_EXE%" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Failed to install required dependencies.
        pause
        exit /b 1
    )
)

echo.
echo Starting local server at http://127.0.0.1:5000
echo Press CTRL+C in this window to stop the server.
echo.

start "" http://127.0.0.1:5000
"%PYTHON_EXE%" app.py

if errorlevel 1 (
    echo.
    echo [ERROR] Application exited unexpectedly.
    pause
)
endlocal
