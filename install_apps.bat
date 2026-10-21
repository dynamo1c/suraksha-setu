@echo off
title Suraksha Setu - install apps on phones
rem Installs the citizen/gateway app and the rescue app on EVERY phone plugged in by USB.
rem Installed from a file on the phone (Files app, browser, APKMirror), Android 16/17 blocks the
rem app from sending SMS (seen: "getSmsMmsDisabled"); installed from here over adb, SMS works.
rem Phone: Settings > About phone > tap Build number 7x, then Developer options > USB debugging ON.
set ADB=C:\andstu\platform-tools\adb.exe
set APKS=C:\dev\suraksha-apks
"%ADB%" start-server >nul 2>&1
set FOUND=0
for /f "skip=1 tokens=1,2" %%A in ('"%ADB%" devices') do (
  if "%%B"=="device" (
    set FOUND=1
    echo.
    echo === Phone %%A ===
    "%ADB%" -s %%A install -r -g -i com.android.vending "%APKS%\citizen-arm64-release.apk"
    "%ADB%" -s %%A install -r -g -i com.android.vending "%APKS%\rescue-arm64-release.apk"
  )
  if "%%B"=="unauthorized" echo Phone %%A: tap "Allow USB debugging" on its screen, then run this again.
)
if "%FOUND%"=="0" echo No phone found. Plug it in with USB debugging on.
echo.
pause
