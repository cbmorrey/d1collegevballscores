@echo off
title D1 Volleyball Scores Dashboard
color 0B

echo.
echo  ==========================================
echo   D1 Women's Volleyball Scores Dashboard
echo  ==========================================
echo.

:: Check if PowerShell is available
where powershell >nul 2>&1
if errorlevel 1 (
    echo  ERROR: PowerShell not found. Please install PowerShell.
    pause
    exit /b 1
)

:: Open browser after a short delay (give server time to start)
start "" cmd /c "timeout /t 2 /nobreak >nul && start http://localhost:8080"

echo  Starting server at http://localhost:8080 ...
echo  Opening browser automatically...
echo.
echo  Press Ctrl+C in this window to stop the server.
echo.

powershell -ExecutionPolicy Bypass -File "%~dp0server.ps1" -Port 8080

echo.
echo  Server stopped.
pause
