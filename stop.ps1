# Stops only the processes started and recorded by run.ps1 (and their child processes).
Set-Location $PSScriptRoot
foreach ($file in @('.nexora-frontend.pid', '.nexora-backend.pid')) {
  if (Test-Path $file) {
    $raw = Get-Content $file -ErrorAction SilentlyContinue
    $pidValue = 0
    if ([int]::TryParse([string]$raw, [ref]$pidValue)) {
      $proc = Get-Process -Id $pidValue -ErrorAction SilentlyContinue
      if ($proc) { & taskkill.exe /PID $pidValue /T /F 2>$null | Out-Null }
    }
    Remove-Item $file -Force -ErrorAction SilentlyContinue
  }
}
Write-Host 'NEXORA processes stopped (if they were still running). Your data is kept.'
