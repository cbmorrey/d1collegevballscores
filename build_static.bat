@echo off
echo ==========================================
echo   Building Static Data Bundles from Cache
echo ==========================================
cd /d "%~dp0"
python python\build_static_data.py
echo.
pause
