@echo off
title Find Local Wi-Fi IP and Open Firewall Port 8000
echo ====================================================================
echo   SURAKSHA SETU - LOCAL WI-FI CONNECTION SETUP
echo ====================================================================
echo.
echo Your Laptop's Local IP Addresses:
ipconfig | findstr /i "IPv4"
echo.
echo Opening Windows Firewall port 8000 (requires Administrator)...
netsh advfirewall firewall add rule name="Suraksha Setu API" dir=in action=allow protocol=TCP localport=8000 >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    echo [OK] Windows Firewall rule added for port 8000.
) else (
    echo [NOTE] If connecting over Wi-Fi fails, right-click this script and "Run as administrator".
)
echo.
echo For phones on the SAME Wi-Fi, enter in App Settings:
echo    http://YOUR_IPV4_ADDRESS:8000
echo.
pause
