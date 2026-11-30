# Starts NEXORA AI. The backend serves the built web app itself, so one process is enough.
#   .\run.ps1          start the server at http://127.0.0.1:8000 and open the browser
#   .\run.ps1 -Dev     also start the Vite development server (hot reload) at http://127.0.0.1:5173
#   .\run.ps1 -NoBrowser
param([switch]$Dev, [switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path .venv\Scripts\python.exe)) { throw 'Run .\setup.ps1 first.' }
if (-not $Dev -and -not (Test-Path frontend\dist\index.html)) { throw 'The web app is not built yet. Run .\setup.ps1 first (or use .\run.ps1 -Dev).' }
if ($Dev -and -not (Test-Path frontend\node_modules)) { throw 'Frontend dependencies are missing. Run .\setup.ps1 first.' }
if (Test-Path .nexora-backend.pid) { $old = Get-Process -Id ([int](Get-Content .nexora-backend.pid -ErrorAction SilentlyContinue)) -ErrorAction SilentlyContinue; if ($old) { throw 'NEXORA already appears to be running. Use .\stop.ps1 first.' } }
New-Item -ItemType Directory -Force -Path logs | Out-Null
$port = 8000
if (Test-Path .env) { $line = Select-String -Path .env -Pattern '^\s*NEXORA_PORT\s*=\s*(\d+)' | Select-Object -First 1; if ($line) { $port = [int]$line.Matches[0].Groups[1].Value } }
$backend = Start-Process -FilePath (Join-Path $PSScriptRoot '.venv\Scripts\python.exe') -ArgumentList '-m', 'nexora' -WorkingDirectory $PSScriptRoot -PassThru -WindowStyle Hidden -RedirectStandardOutput 'logs\backend.log' -RedirectStandardError 'logs\backend.err.log'
Set-Content -Path '.nexora-backend.pid' -Value $backend.Id
$healthy = $false
for ($i = 0; $i -lt 60; $i++) {
  if ($backend.HasExited) { break }
  try { $h = Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/health" -TimeoutSec 2; if ($h.status -eq 'ok') { $healthy = $true; break } } catch { Start-Sleep -Milliseconds 500 }
}
if (-not $healthy) {
  Write-Host '--- last backend output ---' -ForegroundColor Yellow
  Get-Content logs\backend.err.log -Tail 25 -ErrorAction SilentlyContinue
  Get-Content logs\backend.log -Tail 10 -ErrorAction SilentlyContinue
  & "$PSScriptRoot\stop.ps1"
  throw "The server did not become healthy on port $port. See logs\backend.err.log (a common cause is the port being in use: set NEXORA_PORT in .env)."
}
Write-Host "NEXORA AI is running: http://127.0.0.1:$port   (version $($h.version))" -ForegroundColor Green
if ($Dev) {
  $npm = (Get-Command npm.cmd).Source
  $fe = Start-Process -FilePath $npm -ArgumentList 'run', 'dev' -WorkingDirectory (Join-Path $PSScriptRoot 'frontend') -PassThru -WindowStyle Hidden -RedirectStandardOutput 'logs\frontend.log' -RedirectStandardError 'logs\frontend.err.log'
  Set-Content -Path '.nexora-frontend.pid' -Value $fe.Id
  Write-Host 'Vite dev server: http://127.0.0.1:5173 (proxies /api to the backend)'
}
Write-Host 'Stop with .\stop.ps1. Logs are in .\logs'
if (-not $NoBrowser) { Start-Process "http://127.0.0.1:$port" }
