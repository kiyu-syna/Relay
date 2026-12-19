@echo off
setlocal
if /i "%~1"=="tray" (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0desktop\scripts\launch-relay.ps1" -Tray
  exit /b
)

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0desktop\scripts\launch-relay.ps1"
if errorlevel 1 (
  echo.
  pause
  exit /b 1
)
