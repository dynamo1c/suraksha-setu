@echo off
title Suraksha Setu Dashboard
cd /d "%~dp0\dashboard"

echo Starting Suraksha Setu Dashboard on http://localhost:5173 ...
echo Server output goes to dashboard\vite.log (clicking in this window can no longer freeze it).
:loop
rem Vite writes to a file, not this console: a text selection in a console window pauses
rem the program on its next write, which froze the dashboard ("API not reachable").
call npm run dev > vite.log 2>&1
echo [Dashboard exited with code %ERRORLEVEL%. Restarting in 2 seconds... see dashboard\vite.log]
timeout /t 2 /nobreak >nul
goto loop
