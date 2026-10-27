@echo off
:: Relay DEV chay an (khong co cua so terminal), khoi dong thang vao tray. Log: runtime\dev_hidden.log
set "DYNA_DATA_DIR=%~dp0"
if "%DYNA_DATA_DIR:~-1%"=="\" set "DYNA_DATA_DIR=%DYNA_DATA_DIR:~0,-1%"
set "DYNA_START_HIDDEN=1"

if not exist "%~dp0runtime" mkdir "%~dp0runtime"
powershell -NoProfile -WindowStyle Hidden -Command "Start-Process -WindowStyle Hidden -WorkingDirectory '%~dp0desktop' -FilePath 'cmd.exe' -ArgumentList '/c npm run dev > \"%~dp0runtime\dev_hidden.log\" 2>&1'"
exit
