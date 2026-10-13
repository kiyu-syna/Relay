$ErrorActionPreference = "Stop"

$desktopDir = Split-Path -Parent $PSScriptRoot
$projectDir = Split-Path -Parent $desktopDir
$python = Join-Path $projectDir ".venv\Scripts\python.exe"
$backendDist = Join-Path $desktopDir "build\backend"
$backendWork = Join-Path $desktopDir "build\pyinstaller"
$backendSpec = Join-Path $desktopDir "build"
$playwrightDriverSource = Join-Path $projectDir ".venv\Lib\site-packages\playwright\driver"
$playwrightDriverOutput = Join-Path $desktopDir "build\playwright-driver"

if (-not (Test-Path -LiteralPath $python)) {
  throw "Không tìm thấy Python virtual environment: $python"
}
if (-not (Test-Path -LiteralPath (Join-Path $playwrightDriverSource "node.exe"))) {
  throw "Không tìm thấy Playwright driver: $playwrightDriverSource"
}

$telegramEnvSource = Join-Path $projectDir "payment_server\.env"
$telegramEnvStage = Join-Path $desktopDir "build\telegram-env"
if (-not (Test-Path -LiteralPath $telegramEnvSource)) {
  throw "Thiếu payment_server\.env chứa TELEGRAM_BOT_TOKEN; bản đóng gói sẽ không liên kết được Telegram."
}
# Only ship the Telegram settings, never other secrets from the developer's .env.
$telegramLines = Get-Content -LiteralPath $telegramEnvSource -Encoding UTF8 |
  Where-Object { $_ -match '^\s*(TELEGRAM_[A-Z_]+)\s*=' }
if (-not ($telegramLines | Where-Object { $_ -match '^\s*TELEGRAM_BOT_TOKEN\s*=\s*\S' })) {
  throw "TELEGRAM_BOT_TOKEN trong payment_server\.env đang trống."
}
New-Item -ItemType Directory -Force -Path (Join-Path $telegramEnvStage "payment_server") | Out-Null
[System.IO.File]::WriteAllLines((Join-Path $telegramEnvStage "payment_server\.env"), [string[]]$telegramLines, (New-Object System.Text.UTF8Encoding($false)))

Push-Location $projectDir
try {
  & $python -m PyInstaller --noconfirm --clean --onedir --name DynaBackend `
    --paths $projectDir --paths (Join-Path $projectDir "payment_server") `
    --distpath $backendDist --workpath $backendWork `
    --specpath $backendSpec --collect-all playwright --collect-all rich `
    --exclude-module cv2 --exclude-module tkinter --exclude-module _tkinter `
    --exclude-module customtkinter `
    --add-data ("$(Join-Path $telegramEnvStage "payment_server\.env");payment_server") `
    "desktop_backend\api.py"
  if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller backend build thất bại với mã $LASTEXITCODE."
  }
} finally {
  Pop-Location
}

if (Test-Path -LiteralPath $playwrightDriverOutput) {
  Remove-Item -LiteralPath $playwrightDriverOutput -Recurse -Force
}
Copy-Item -LiteralPath $playwrightDriverSource -Destination $playwrightDriverOutput -Recurse

Write-Host "Backend và Playwright driver đã được cập nhật."
