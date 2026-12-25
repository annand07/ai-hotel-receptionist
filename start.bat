@echo off
title Aarohi AI Hotel Receptionist
cd /d "%~dp0"

if not exist ".venv" (
    echo Creating Python virtual environment...
    python -m venv .venv
)

call ".venv\Scripts\activate.bat"

echo Installing / verifying dependencies...
pip install -r requirements.txt -q

if not exist ".env" (
    copy .env.example .env >nul
    echo Created .env file from .env.example
)

echo.
echo Starting Aarohi AI Hotel Receptionist on http://localhost:8000 ...
start "" http://localhost:8000
python run.py
pause
