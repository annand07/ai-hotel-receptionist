@echo off
title Aarohi AI — LiveKit +1 Phone Worker
cd /d "%~dp0"

if not exist ".venv" (
    echo Creating Python virtual environment...
    python -m venv .venv
)

call ".venv\Scripts\activate.bat"
echo Checking LiveKit plugin...
python -c "import livekit.agents, livekit.plugins.google" 2>nul
if errorlevel 1 (
    echo Installing livekit-agents[google]...
    pip install "livekit-agents[google]"
)

echo.
echo Starting Aarohi LiveKit Phone Worker (agent_name=aarohi-receptionist)...
python -m backend.livekit_worker start
pause
