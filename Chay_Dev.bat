@echo off
:: Dyna Tool - Chay ban DEV (hot reload frontend), dung chung data voi ban Release
set "DYNA_DATA_DIR=%~dp0"
if "%DYNA_DATA_DIR:~-1%"=="\" set "DYNA_DATA_DIR=%DYNA_DATA_DIR:~0,-1%"

title Relay DEV - dong cua so nay se tat app
cd /d "%~dp0desktop"
call npm run dev
echo.
echo App da dung. Nhan phim bat ky de dong.
pause >nul
