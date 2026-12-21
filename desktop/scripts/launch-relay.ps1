param([switch] $Tray)

$ErrorActionPreference = 'Stop'
$desktop = Split-Path -Parent $PSScriptRoot
$root = Split-Path -Parent $desktop
$runtime = Join-Path $root 'runtime'
$app = Join-Path $desktop 'src-tauri\target\debug\dyna.exe'
$env:DYNA_DATA_DIR = $root
$env:DYNA_START_HIDDEN = if ($Tray) { '1' } else { '' }

function Get-RelayProcess {
  Get-Process -Name dyna -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -eq $app } |
    Select-Object -First 1
}

function Show-ExistingRelay {
  if (-not $Tray) {
    # The single-instance handler shows and focuses the original window.
    Start-Process -FilePath $app -WindowStyle Hidden
  }
}

if (Get-RelayProcess) {
  Show-ExistingRelay
  return
}

New-Item -ItemType Directory -Path $runtime -Force | Out-Null
$log = Join-Path $runtime 'dev_hidden.log'
$lockPath = Join-Path $runtime 'dev_start.lock'
try {
  $lock = [System.IO.File]::Open($lockPath, 'OpenOrCreate', 'ReadWrite', 'None')
} catch [System.IO.IOException] {
  if (($_.Exception.GetBaseException().HResult -band 0xffff) -ne 32) { throw }
  if (-not $Tray) { Write-Host "Relay dang khoi dong. Nhat ky: $log" }
  return
}

try {
  if (Get-RelayProcess) {
    Show-ExistingRelay
    return
  }
  # A crashed app can leave children holding the previous launch log open.
  # cmd.exe would fail its redirection before npm starts, then we'd print stale errors.
  try {
    $logProbe = [System.IO.File]::Open($log, 'OpenOrCreate', 'Write', 'ReadWrite')
    $logProbe.Dispose()
  } catch [System.IO.IOException] {
    if (($_.Exception.GetBaseException().HResult -band 0xffff) -ne 32) { throw }
    $log = Join-Path $runtime ("dev_hidden_{0}_{1}.log" -f (Get-Date -Format 'yyyyMMdd_HHmmss_fff'), $PID)
  }
  if (-not $Tray) {
    Write-Host 'Dang khoi dong Relay. Hay doi cua so ung dung hien len.'
    Write-Host "Nhat ky: $log"
  }

  $env:DYNA_LAUNCH_LOG = $log
  $launcher = Start-Process -FilePath $env:ComSpec -WorkingDirectory $desktop -WindowStyle Hidden -PassThru `
    -ArgumentList '/d /v:off /c npm.cmd run dev > "%DYNA_LAUNCH_LOG%" 2>&1'

  $timer = [System.Diagnostics.Stopwatch]::StartNew()
  while ($timer.Elapsed.TotalMinutes -lt 5) {
    $process = Get-RelayProcess
    if ($process -and ($Tray -or ($process.MainWindowHandle -ne 0 -and $process.Responding))) { return }
    if ($launcher.HasExited) {
      if (-not $Tray -and (Test-Path -LiteralPath $log)) { Get-Content -LiteralPath $log -Tail 20 }
      throw "Relay thoat truoc khi hien cua so (ma $($launcher.ExitCode)). Nhat ky: $log"
    }
    Start-Sleep -Milliseconds 500
  }
  throw "Relay chua mo cua so sau 5 phut. Xem tien trinh khoi dong tai: $log"
} finally {
  $lock.Dispose()
}
