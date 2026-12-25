$ErrorActionPreference = "Stop"

$desktopDir = Split-Path -Parent $PSScriptRoot
$projectDir = Split-Path -Parent $desktopDir
$python = Join-Path $projectDir ".venv\Scripts\python.exe"
$backendDist = Join-Path $desktopDir "build\backend"
$backendWork = Join-Path $desktopDir "build\pyinstaller"
$backendSpec = Join-Path $desktopDir "build"
$patchrightDriverSource = Join-Path $projectDir ".venv\Lib\site-packages\patchright\driver"
$patchrightDriverOutput = Join-Path $desktopDir "build\patchright-driver"

if (-not (Test-Path -LiteralPath $python)) {
  throw "Không tìm thấy Python virtual environment: $python"
}
if (-not (Test-Path -LiteralPath (Join-Path $patchrightDriverSource "node.exe"))) {
  throw "Không tìm thấy Patchright driver: $patchrightDriverSource"
}

Push-Location $projectDir
try {
  # Prepare both driver copies before packaging so an installed app can run from a read-only directory.
  $driverBundle = Join-Path $patchrightDriverSource "package\lib\coreBundle.js"
  & $python -c "import sys; from pathlib import Path; from core.patchright_runtime import patch_driver_bundle; patch_driver_bundle(Path(sys.argv[1]))" $driverBundle
  if ($LASTEXITCODE -ne 0) {
    throw "Không chuẩn bị được Patchright driver."
  }

  & $python -m PyInstaller --noconfirm --clean --onedir --name DynaBackend `
    --paths $projectDir `
    --add-data "$projectDir\mcp_server\SKILL.md;mcp_server" `
    --add-data "$projectDir\application\processing\dynacut_headless.py;application\processing" `
    --distpath $backendDist --workpath $backendWork `
    --specpath $backendSpec --collect-all patchright --collect-all rich `
    --exclude-module cv2 --exclude-module tkinter --exclude-module _tkinter `
    --exclude-module customtkinter `
    "desktop_backend\api.py"
  if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller backend build thất bại với mã $LASTEXITCODE."
  }
} finally {
  Pop-Location
}

if (Test-Path -LiteralPath $patchrightDriverOutput) {
  Remove-Item -LiteralPath $patchrightDriverOutput -Recurse -Force
}
Copy-Item -LiteralPath $patchrightDriverSource -Destination $patchrightDriverOutput -Recurse

# FFmpeg goes into the installer, with its licence: a customer's computer does not have it.
$ffmpegSource = if ($env:RELAY_FFMPEG_DIR) { $env:RELAY_FFMPEG_DIR } else { "C:\ffmpeg" }
$ffmpegOutput = Join-Path $desktopDir "build\ffmpeg"
if (Test-Path -LiteralPath $ffmpegOutput) {
  Remove-Item -LiteralPath $ffmpegOutput -Recurse -Force
}
New-Item -ItemType Directory -Force $ffmpegOutput | Out-Null
foreach ($file in "bin\ffmpeg.exe", "bin\ffprobe.exe", "LICENSE", "README.txt") {
  $source = Join-Path $ffmpegSource $file
  if (-not (Test-Path -LiteralPath $source)) {
    throw "Thiếu $source. Đặt RELAY_FFMPEG_DIR trỏ tới thư mục FFmpeg."
  }
  Copy-Item -LiteralPath $source -Destination $ffmpegOutput
}

& $python (Join-Path $PSScriptRoot "third-party-notices.py")
if ($LASTEXITCODE -ne 0) {
  throw "Không tạo được THIRD_PARTY_NOTICES.txt."
}

Write-Host "Backend và Patchright driver đã được cập nhật."
