@echo off
echo ==========================================
echo   D1 Volleyball Scores Dashboard (Python)
echo ==========================================

cd /d "%~dp0python"

echo Installing dependencies...
pip install -r requirements.txt

echo.
echo Starting server...
python server.py

pause
