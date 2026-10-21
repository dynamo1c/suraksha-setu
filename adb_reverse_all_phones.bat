@echo off
setlocal enabledelayedexpansion
title Reverse ADB ports for all connected Android devices

echo Detecting connected Android devices...
for /f "tokens=1,2" %%A in ('adb devices') do (
    if "%%B"=="device" (
        echo [%%A] Reversing port 8000 (API) and port 5173 (Dashboard)...
        adb -s %%A reverse tcp:8000 tcp:8000
        adb -s %%A reverse tcp:5173 tcp:5173
    )
)

echo.
echo Active ADB reverse list:
adb reverse --list
echo.
echo All connected phones can now access:
echo   - API:       http://127.0.0.1:8000
echo   - Dashboard: http://127.0.0.1:5173
echo.
pause
