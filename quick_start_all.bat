@echo off
title Suraksha Setu - All Systems Starter
cd /d "%~dp0"

echo ===================================================
echo   SURAKSHA SETU - LAUNCHING ALL SERVICES
echo ===================================================

echo.
echo [1/3] Ensuring Docker services (db, api, graphhopper) are running...
docker compose up -d
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Docker command failed. Please ensure Docker Desktop is running!
    pause
    exit /b %ERRORLEVEL%
)

echo.
echo [2/3] Checking API health...
timeout /t 3 /nobreak >nul
curl -s http://localhost:8000/api/health
echo.

echo.
echo [3/3] Launching Dashboard Dev Server on http://localhost:5173 ...
echo (Keep this window open while using the dashboard)
echo.

cd dashboard
:loop
call npm run dev
echo [Dashboard exited. Restarting in 2 seconds...]
timeout /t 2 /nobreak >nul
goto loop
