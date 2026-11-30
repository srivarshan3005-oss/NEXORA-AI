# Read-only diagnostics: tells you what is installed and what is missing. Changes nothing. Exit code 1 if a REQUIRED item is missing.
$ErrorActionPreference = 'Continue'
Set-Location $PSScriptRoot
$required = 0
function Row($name, $ok, $detail, $isRequired) { $tag = if ($ok) { '[ OK ]' } elseif ($isRequired) { '[FAIL]' } else { '[WARN]' }; $c = if ($ok) { 'Green' } elseif ($isRequired) { 'Red' } else { 'Yellow' }; Write-Host ("{0} {1,-22} {2}" -f $tag, $name, $detail) -ForegroundColor $c; if (-not $ok -and $isRequired) { $script:required++ } }
Write-Host "NEXORA AI environment check ($(Get-Date -Format s))`n"
$pyv = (& python --version 2>&1); $pyok = ($LASTEXITCODE -eq 0 -and "$pyv" -match 'Python 3\.(1[0-9])'); Row 'Python 3.10+' $pyok "$pyv" $true
Row 'Virtual environment' (Test-Path .venv\Scripts\python.exe) '.venv (created by setup.ps1)' $true
if (Test-Path .venv\Scripts\python.exe) {
  # Every package is imported and exercised in its own process (scripts\check_python_deps.py), so ONE blocked/broken package is reported as itself instead of marking all of them missing.
  $raw = & .venv\Scripts\python.exe scripts\check_python_deps.py --json 2>$null; $json = $null
  try { $json = (($raw | Out-String) | ConvertFrom-Json) } catch { $json = $null }
  if ($null -eq $json -or -not $json.results) { Row 'Python packages' $false 'dependency checker could not run - run: .venv\Scripts\python.exe scripts\check_python_deps.py' $true }
  else {
    $blocked = $false
    foreach ($r in $json.results) {
      $ver = if ($r.version) { "$($r.version) " } else { '' }; $txt = if ($r.ok) { "$ver$($r.detail)" } else { "$ver$($r.error)" }
      Row ("pkg: " + $r.label) ([bool]$r.ok) $txt ([bool]$r.required)
      if (-not $r.ok -and $r.blocked_by_policy) { $blocked = $true; if ($r.file) { Write-Host ("       blocked file: " + $r.file) -ForegroundColor Yellow } }
    }
    if ($blocked) { Write-Host '       Windows Application Control / Code Integrity blocked a native file. Do not disable the policy: ask your administrator to allow that signed file, or run NEXORA under WSL2 (see WINDOWS_SETUP.md).' -ForegroundColor Yellow }
  }
}
$node = Get-Command node -ErrorAction SilentlyContinue; Row 'Node.js' ([bool]$node) $(if ($node) { & node --version } else { 'install the LTS from nodejs.org' }) $true
Row 'npm.cmd' ([bool](Get-Command npm.cmd -ErrorAction SilentlyContinue)) 'use npm.cmd in PowerShell if script execution is restricted' $true
Row 'Web app built' (Test-Path frontend\dist\index.html) 'frontend\dist (created by setup.ps1)' $true
Row '.env file' (Test-Path .env) 'copy of .env.example' $false
$ollama = Get-Command ollama -ErrorAction SilentlyContinue; Row 'Ollama installed' ([bool]$ollama) 'https://ollama.com' $false
$url = 'http://localhost:11434'; if (Test-Path .env) { $l = Select-String -Path .env -Pattern '^\s*OLLAMA_URL\s*=\s*(\S+)' | Select-Object -First 1; if ($l) { $url = $l.Matches[0].Groups[1].Value } }
try { $t = Invoke-RestMethod -Uri "$url/api/tags" -TimeoutSec 3; $names = @($t.models | ForEach-Object { $_.name }); Row 'Ollama reachable' $true "$url - models: $($names -join ', ')"  $false
  Row 'Chat model present' ($names.Count -gt 0) 'e.g. ollama pull llama3.2:3b' $false; Row 'Embedding model' (@($names | Where-Object { $_ -like 'nomic-embed-text*' }).Count -gt 0) 'ollama pull nomic-embed-text (otherwise search is lexical, not semantic)' $false
} catch { Row 'Ollama reachable' $false "$url not answering (start the Ollama app)" $false }
$tess = @('C:\Program Files\Tesseract-OCR\tesseract.exe', 'C:\Program Files (x86)\Tesseract-OCR\tesseract.exe') | Where-Object { Test-Path $_ } | Select-Object -First 1
Row 'Tesseract OCR' ([bool]($tess -or (Get-Command tesseract -ErrorAction SilentlyContinue))) 'optional: needed to read scans/images' $false
Row 'PostgreSQL (psql)' ([bool](Get-Command psql -ErrorAction SilentlyContinue)) 'optional: SQLite works out of the box' $false
$inuse = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue; Row 'Port 8000 free' (-not $inuse) $(if ($inuse) { 'in use - NEXORA may already be running, or set NEXORA_PORT' } else { 'available' }) $false
$free = [math]::Round((Get-PSDrive -Name ((Get-Location).Drive.Name)).Free / 1GB, 1); Row 'Disk space' ($free -gt 5) "$free GB free" $false
Write-Host ("RAM: {0} GB. 8 GB suits 1-3B parameter models; larger models need more." -f [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1))
Write-Host 'Code execution: disabled on native Windows by design (needs Linux + bubblewrap). Use WSL2 - see WINDOWS_SETUP.md.'
if ($required -gt 0) { Write-Host "`n$required required item(s) missing." -ForegroundColor Red; exit 1 } else { Write-Host "`nAll required items present." -ForegroundColor Green; exit 0 }
