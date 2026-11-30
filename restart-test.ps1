# Proves persistence on YOUR machine: starts a temporary NEXORA server, creates data in every studio, stops it, starts it again and verifies everything survived.
# Uses a temporary database; your real data is not touched.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path .venv\Scripts\python.exe)) { throw 'Run .\setup.ps1 first.' }
& .venv\Scripts\python.exe scripts\persistence_check.py
exit $LASTEXITCODE
