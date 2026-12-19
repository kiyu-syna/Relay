# Frees Relay's port when the backend holding it is nobody's to keep: left behind by a crashed run, or started in the
# background by the MCP server for an agent and not publishing anything right now. $port is set by the caller.
# A backend of a running Relay app is never touched.
$backend = 'desktop_backend\.api|DynaBackend'
$mcp = 'relay_mcp|DynaBackend(\.exe)?\W+(mcp|agent-setup)'
function Get-Proc($id) { Get-CimInstance Win32_Process -Filter ('ProcessId=' + $id) }
function Test-Backend($p) { $p -and $p.CommandLine -match $backend -and $p.CommandLine -notmatch $mcp }

function Test-Publishing {
  $base = if ($env:DYNA_LINK_DIR) { $env:DYNA_LINK_DIR } else { $env:LOCALAPPDATA }
  try {
    $link = Get-Content -Raw -Encoding UTF8 (Join-Path $base 'Dyna\relay-link.json') | ConvertFrom-Json
    $answer = Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/publisher/jobs?limit=500" -Headers @{ 'X-Dyna-Token' = $link.token } -TimeoutSec 5
  } catch { return $true }  # it cannot be asked, so it is left alone
  return [bool](@($answer.jobs) | Where-Object { @('uploading', 'downloading', 'processing') -contains $_.status })
}

Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue | ForEach-Object {
  $top = Get-Proc $_.OwningProcess
  if (-not (Test-Backend $top)) { return }
  while ($true) {
    $owner = Get-Proc $top.ParentProcessId
    if (Test-Backend $owner) { $top = $owner } else { break }
  }
  if ($owner -and ($owner.CommandLine -notmatch $mcp -or (Test-Publishing))) { return }
  taskkill /PID $top.ProcessId /T /F | Out-Null
}
