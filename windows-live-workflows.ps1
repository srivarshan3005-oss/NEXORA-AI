# Opt-in, real-model workflow test. This can take 10-20 minutes with a 12-agent DAG.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$Py = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $Py)) { throw 'Run .\windows-integration.ps1 first to create the venv and install requirements.' }
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) { throw 'Ollama CLI not found. Install Ollama, open it, then run: ollama pull llama3.2' }
Write-Host 'Installed Ollama models:' -ForegroundColor Cyan
ollama list
Write-Host 'Starting actual 12-agent orchestration and Research Engine workflow using a temporary SQLite database.' -ForegroundColor Cyan
& $Py scripts\windows_integration_check.py --inference --live-workflows --workflow-timeout 1200 --report windows-live-workflow-report.json
if ($LASTEXITCODE -ne 0) { throw 'Live workflow diagnostic reported a failure. See windows-live-workflow-report.json.' }
Write-Host "Report: $PSScriptRoot\windows-live-workflow-report.json" -ForegroundColor Green
