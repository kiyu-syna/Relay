# Build a signed installer plus latest.json, and with -Publish upload them as a GitHub release.
# Installed copies of Relay read latest.json from the newest non-pre-release.
#   npm run release -- -Version 0.2.0
#   npm run release -- -Version 0.2.0 -Publish -Notes "..."
# -Bridge also puts the release in the source repository, where copies up to 0.2.0 still look. Needed once,
# before that repository is made private.
param(
  [Parameter(Mandatory = $true)]
  [ValidatePattern('^\d+\.\d+\.\d+$')]
  [string]$Version,
  [string]$Notes = "",
  [switch]$Publish,
  [switch]$Bridge
)

$ErrorActionPreference = "Stop"
$repo = "kiyu-syna/Relay-Releases"
$oldRepo = "kiyu-syna/Relay"
$desktopDir = Split-Path -Parent $PSScriptRoot
$projectDir = Split-Path -Parent $desktopDir

$keyFile = Join-Path $env:USERPROFILE ".tauri\relay.key"
if (-not (Test-Path -LiteralPath $keyFile)) {
  throw "Khong tim thay khoa ky: $keyFile. Chep lai tu ban sao luu; khoa moi se khong cap nhat duoc cac may da cai."
}

$utf8 = New-Object System.Text.UTF8Encoding($false)
function Set-VersionText([string]$Path, [string]$Pattern) {
  $text = [IO.File]::ReadAllText($Path)
  $regex = New-Object System.Text.RegularExpressions.Regex($Pattern, "Multiline")
  if (-not $regex.IsMatch($text)) { throw "Khong thay so phien ban trong $Path" }
  [IO.File]::WriteAllText($Path, $regex.Replace($text, "`${1}$Version`${2}", 1), $utf8)
}

Set-VersionText (Join-Path $desktopDir "src-tauri\tauri.conf.json") '("version":\s*")[^"]*(")'
Set-VersionText (Join-Path $desktopDir "src-tauri\Cargo.toml") '(^version = ")[^"]*(")'
Set-VersionText (Join-Path $projectDir "desktop_backend\api.py") '(^APP_VERSION = ")[^"]*(")'
Push-Location $desktopDir
try {
  & npm.cmd version $Version --no-git-tag-version --allow-same-version | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "npm version that bai." }
} finally {
  Pop-Location
}

$env:TAURI_SIGNING_PRIVATE_KEY = $keyFile
& powershell.exe -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "run-tauri.ps1") `
  build --bundles nsis --config src-tauri/tauri.release.conf.json --ci
if ($LASTEXITCODE -ne 0) { throw "Build that bai voi ma $LASTEXITCODE." }

$bundleDir = Join-Path $desktopDir "src-tauri\target\release\bundle\nsis"
$installerName = "Relay_${Version}_x64-setup.exe"
$installer = Join-Path $bundleDir $installerName
$signature = "$installer.sig"
$manifest = Join-Path $bundleDir "latest.json"
$content = [ordered]@{
  version   = $Version
  notes     = $Notes
  pub_date  = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
  platforms = @{
    "windows-x86_64" = [ordered]@{
      signature = [IO.File]::ReadAllText($signature).Trim()
      url       = "https://github.com/$repo/releases/download/v$Version/$installerName"
    }
  }
} | ConvertTo-Json -Depth 5
[IO.File]::WriteAllText($manifest, $content, $utf8)

if (-not $Publish) {
  Write-Host "Da build xong, CHUA dang. File nam trong: $bundleDir"
  return
}
& gh release create "v$Version" $installer $signature $manifest --repo $repo --title "Relay $Version" --notes "$Notes" --latest
if ($LASTEXITCODE -ne 0) { throw "Dang ban phat hanh that bai." }
if ($Bridge) {
  # The same latest.json: its download address is in the releases repository, which stays public.
  & gh release create "v$Version" $installer $signature $manifest --repo $oldRepo --title "Relay $Version" --notes "$Notes" --latest
  if ($LASTEXITCODE -ne 0) { throw "Dang ban chuyen tiep that bai." }
}
Write-Host "Da dang v$Version."
