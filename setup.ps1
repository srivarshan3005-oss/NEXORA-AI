# NEXORA AI first-run setup for Windows 11 (native Python + Node; Docker is NOT required). Safe to re-run.
#   .\setup.ps1                  install everything, build the UI, create/migrate the SQLite database
#   .\setup.ps1 -PullModels      additionally download the default Ollama models (needs Ollama installed)
param([switch]$PullModels, [string]$ChatModel = 'llama3.2:3b', [string]$EmbedModel = 'nomic-embed-text')
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Step($t) { Write-Host "`n== $t" -ForegroundColor Cyan }

Step 'Checking Python'
$pyv = & python --version 2>&1
if ($LASTEXITCODE -ne 0) { throw 'Python not found. Install Python 3.10-3.13 from python.org and tick "Add python.exe to PATH", then reopen PowerShell.' }
if ("$pyv" -notmatch 'Python (\d+)\.(\d+)') { throw "Could not read the Python version from: $pyv" }
if ([int]$Matches[1] -lt 3 -or ([int]$Matches[1] -eq 3 -and [int]$Matches[2] -lt 10)) { throw "Python 3.10 or newer is required (found $pyv)." }
Write-Host $pyv

Step 'Checking Node.js'
if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) { throw 'Node.js (with npm) not found. Install the LTS release from https://nodejs.org, then reopen PowerShell.' }
$nodev = (& node --version).Trim(); Write-Host ("Node $nodev, npm " + (& npm.cmd --version))
if ($nodev -notmatch '^v(\d+)\.(\d+)' -or [int]$Matches[1] -lt 22 -or ([int]$Matches[1] -eq 22 -and [int]$Matches[2] -lt 12)) { throw "Node.js 22.12 or newer is required (found $nodev). Install the current 22 LTS (or newer) from https://nodejs.org and reopen PowerShell." }

Step 'Python environment'
if (-not (Test-Path .venv)) { python -m venv .venv; if ($LASTEXITCODE -ne 0) { throw 'Creating the virtual environment failed.' } }
$Py = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
& $Py -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw 'pip bootstrap failed (check your network connection).' }
& $Py -m pip install -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed. Read the error above; fix it and re-run setup.ps1.' }

Step 'Verifying Python packages (each one is imported and exercised separately)'
& $Py scripts\check_python_deps.py
if ($LASTEXITCODE -ne 0) { throw 'One or more required Python packages cannot be used on this machine (see the [FAIL] lines above, which name the exact package and file). If Windows Application Control blocked a native file, do NOT disable it: ask your administrator to allow that file, or use WSL2 (WINDOWS_SETUP.md). Fix it and re-run setup.ps1.' }

Step 'Configuration'
if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host 'Created .env (defaults: local SQLite + Ollama on this PC).' } else { Write-Host '.env already exists - left unchanged.' }

Step 'Frontend (install + production build)'
Push-Location frontend
try {
  if (Test-Path package-lock.json) { & npm.cmd ci } else { & npm.cmd install }
  if ($LASTEXITCODE -ne 0) { throw 'Frontend dependency installation failed (npm). Check Node/npm and your network, then re-run setup.ps1.' }
  & npm.cmd run build
  if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed. See the TypeScript/Vite error above.' }
} finally { Pop-Location }

Step 'Database (creates/migrates the SQLite file)'
& $Py -c "from nexora import core; core.engine(); print('Database ready, schema revision', core.db_info()['revision'])"
if ($LASTEXITCODE -ne 0) { throw 'Database initialisation failed.' }

Step 'Optional components'
if (Get-Command ollama -ErrorAction SilentlyContinue) {
  Write-Host 'Ollama found.'
  if ($PullModels) {
    & ollama pull $ChatModel;  if ($LASTEXITCODE -ne 0) { Write-Warning "Could not download $ChatModel (is the Ollama app running?)." }
    & ollama pull $EmbedModel; if ($LASTEXITCODE -ne 0) { Write-Warning "Could not download $EmbedModel." }
  } else { Write-Host "Models are not downloaded automatically. Run: ollama pull $ChatModel ; ollama pull $EmbedModel   (or re-run .\setup.ps1 -PullModels)" }
} else { Write-Warning 'Ollama is not installed. Install it from https://ollama.com for local AI chat; until then NEXORA answers only with its built-in rule engine and says so.' }
$tess = @('C:\Program Files\Tesseract-OCR\tesseract.exe', 'C:\Program Files (x86)\Tesseract-OCR\tesseract.exe') | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($tess -or (Get-Command tesseract -ErrorAction SilentlyContinue)) { Write-Host 'Tesseract OCR found.' } else { Write-Warning 'Tesseract OCR not found: scanned PDFs and images will be reported as "ocr_unavailable" (never faked). Installer: https://github.com/UB-Mannheim/tesseract/wiki' }
Write-Host 'Code execution: disabled on native Windows by design (needs Linux + bubblewrap). Use WSL2 to enable it - see WINDOWS_SETUP.md.'

Write-Host "`nSetup complete. Start NEXORA with .\run.ps1 and open http://127.0.0.1:8000" -ForegroundColor Green
