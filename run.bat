@echo off
:: Chay Relay tu ma nguon, khong hien terminal. Log: runtime\dev_hidden.log
::   run.bat        mo cua so Relay
::   run.bat tray   nam duoi khay (khoi dong cung Windows)
set "DYNA_DATA_DIR=%~dp0"
if "%DYNA_DATA_DIR:~-1%"=="\" set "DYNA_DATA_DIR=%DYNA_DATA_DIR:~0,-1%"
set "DYNA_START_HIDDEN="
if /i "%~1"=="tray" set "DYNA_START_HIDDEN=1"

:: Dang chay san: mo lai file exe chi lam cua so Relay hien len (single instance).
set "EXE=%~dp0desktop\src-tauri\target\debug\dyna.exe"
tasklist /fi "imagename eq dyna.exe" | find /i "dyna.exe" >nul
if not errorlevel 1 if exist "%EXE%" (
  if not defined DYNA_START_HIDDEN start "" "%EXE%"
  exit /b
)

if not exist "%~dp0runtime" mkdir "%~dp0runtime"
powershell -NoProfile -WindowStyle Hidden -Command "Start-Process -WindowStyle Hidden -WorkingDirectory '%~dp0desktop' -FilePath 'cmd.exe' -ArgumentList '/c npm run dev > \"%~dp0runtime\dev_hidden.log\" 2>&1'"
