@echo off
echo ========================================
echo   Tex's Auto Tune Downloader - Setup
echo ========================================
echo.

REM Check if venv already exists
if exist "venv" (
    echo Virtual environment already exists.
    echo To reinstall, delete the 'venv' folder first.
    echo.
    pause
    exit /b
)

echo Creating virtual environment...
python -m venv venv

echo.
echo Activating virtual environment...
call venv\Scripts\activate.bat

echo.
echo Installing dependencies...
pip install -r requirements.txt

echo.
echo ========================================
echo   Setup Complete!
echo ========================================
echo.
echo Run 'run.bat' to start the app.
echo.
pause
