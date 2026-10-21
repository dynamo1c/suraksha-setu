@echo off
title Suraksha Setu Dashboard
cd /d "%~dp0\dashboard"

echo Starting Suraksha Setu Dashboard on http://localhost:5173 ...
:loop
call npm run dev
echo [Dashboard exited with code %ERRORLEVEL%. Restarting in 2 seconds...]
timeout /t 2 /nobreak >nul
goto loop
