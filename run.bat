@echo off
REM Check if venv exists
if not exist "venv" (
    echo Error: Virtual environment not found!
    echo Please run setup.bat first.
    pause
    exit /b
)

REM Activate venv and run the app
call venv\Scripts\activate.bat
python suno_helper.py
