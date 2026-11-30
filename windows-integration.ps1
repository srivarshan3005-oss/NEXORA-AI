# Run from a normal PowerShell 5.1/7 window. Does not require Docker or administrator rights.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
Write-Host '=== NEXORA AI Windows 11 integration setup ===' -ForegroundColor Cyan

if (-not (Get-Command python -ErrorAction SilentlyContinue)) { throw 'Python 3.10+ not found. Install Python from https://www.python.org/downloads/windows/ and enable Add Python to PATH.' }
python --version
if (-not (Test-Path '.venv\Scripts\python.exe')) { python -m venv .venv }
$Py = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
& $Py -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw 'pip upgrade failed.' }
& $Py -m pip install -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed.' }
if (-not (Test-Path '.env')) { Copy-Item '.env.example' '.env'; Write-Host 'Created .env. Edit it only if you need custom settings.' }

Write-Host "`n=== Environment and live service diagnostics ===" -ForegroundColor Cyan
$DiagArgs = @('scripts/windows_integration_check.py', '--inference', '--install-frontend', '--report', 'windows-integration-report.json')
if ($env:NEXORA_TEST_DATABASE_URL) { $DiagArgs += @('--postgres-url', $env:NEXORA_TEST_DATABASE_URL) }
if ($env:BRAVE_SEARCH_API_KEY) { $DiagArgs += '--brave' }
& $Py @DiagArgs
$DiagExit = $LASTEXITCODE

Write-Host "`n=== Full regression suite ===" -ForegroundColor Cyan
& $Py -m compileall -q nexora migrations tests scripts
if ($LASTEXITCODE -ne 0) { throw 'Python compilation failed.' }
& $Py -m pytest -q
$TestExit = $LASTEXITCODE

Write-Host "`n=== Result files ===" -ForegroundColor Cyan
Write-Host "Diagnostic JSON: $PSScriptRoot\windows-integration-report.json"
if ($DiagExit -ne 0 -or $TestExit -ne 0) {
  Write-Warning "One or more checks failed. Inspect windows-integration-report.json and the test output. No integration is marked passed unless it actually ran."
  exit 1
}
Write-Host 'Setup and available checks completed. Review report statuses for blocked/not_run integrations.' -ForegroundColor Green
