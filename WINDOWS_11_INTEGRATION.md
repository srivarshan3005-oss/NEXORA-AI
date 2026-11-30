# Windows 11 real-environment integration runbook

This runbook is for a native Windows 11 installation. Docker is not required. The application, SQLite, Ollama and React build run natively. PostgreSQL is optional and can be installed as a Windows service. The sandbox's strong isolation backend remains Linux/WSL2-only; native Windows code execution stays disabled by design.

## 1. Prerequisites

- 64-bit Python 3.10+ (3.12 recommended) from https://www.python.org/downloads/windows/ . Enable **Add Python to PATH**.
- Node.js LTS from https://nodejs.org/ (includes npm).
- Ollama for Windows from https://ollama.com/download/windows . Open Ollama and pull a model:

```powershell
ollama pull llama3.2
ollama pull nomic-embed-text
ollama list
```

Choose models appropriate to installed RAM/VRAM. Set `OLLAMA_MODEL` and `OLLAMA_EMBED_MODEL` in `.env` or the current PowerShell session. NEXORA now loads `.env` without overriding explicitly set process environment variables. The diagnostic uses `OLLAMA_URL` (default `http://127.0.0.1:11434`).

## 2. Install Python dependencies and run available checks

From the NEXORA project root:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\windows-integration.ps1
```

This creates `.venv`, installs `requirements-dev.txt`, creates `.env` from `.env.example` if missing, runs bounded live Ollama chat and embedding inference, attempts one live DuckDuckGo query and one page retrieval, installs frontend npm dependencies, builds React, compiles Python and runs the full regression suite. It writes `windows-integration-report.json` with per-check `pass`, `fail`, `blocked`, `not_run` or `not_configured` status. A blocked service is never counted as passed.

To run just the environment/live service diagnostic without installing npm packages:

```powershell
.\.venv\Scripts\python.exe scripts\windows_integration_check.py --inference --report windows-integration-report.json
```

To test Brave, configure the key in the current session and pass `--brave`:

```powershell
$env:BRAVE_SEARCH_API_KEY = 'YOUR_BRAVE_KEY'
.\.venv\Scripts\python.exe scripts\windows_integration_check.py --brave --report windows-integration-report.json
```

Never commit the key or put it in a shared diagnostic report. Brave is optional; DuckDuckGo remains the keyless default.

## 3. Run real 12-agent orchestration and Research Engine

After Ollama is running and the configured model is installed:

```powershell
.\windows-live-workflows.ps1
```

This uses an isolated temporary SQLite database, creates a diagnostic-only local user, runs all 12 agents with actual Ollama model calls, then starts a real Research project using DuckDuckGo, bounded full-page retrieval and Ollama synthesis. It may take up to 20 minutes. The report is `windows-live-workflow-report.json`. It does not use or modify your normal NEXORA database. A failed provider/model remains a failed or blocked result.

## 4. PostgreSQL + pgvector (optional native install)

Follow [postgres-native-setup.md](postgres-native-setup.md). Then set a disposable test database URL and run:

```powershell
$env:NEXORA_TEST_DATABASE_URL = 'postgresql+psycopg://nexora_dev:YOUR_PASSWORD@127.0.0.1:5432/nexora_dev'
.\.venv\Scripts\python.exe scripts\windows_integration_check.py --postgres-url $env:NEXORA_TEST_DATABASE_URL --report windows-postgres-report.json
$env:NEXORA_DATABASE_URL = $env:NEXORA_TEST_DATABASE_URL
.\.venv\Scripts\python.exe -m pytest -q tests\test_postgres.py
```

The DB must be disposable. The test migrates it to Alembic the current Alembic head (`0006`), verifies pgvector, persists/recalls semantic memory, checks user isolation, and checks research project/event persistence and expired-lease recovery. If `CREATE EXTENSION vector` is unavailable, the application can fall back to lexical JSON embeddings, but that is **not** a pgvector pass.

## 5. React build and browser workflow

`windows-integration.ps1` runs `npm ci` (`npm install` only if the lockfile is missing) and `npm run build` from `frontend/`. A successful production build creates `frontend/dist`, which FastAPI serves automatically. Start the app:

```powershell
.\run.ps1
```

Open `http://127.0.0.1:8000`, register/sign in, open the Research workspace, create a research question, observe status/progress, open the project history, and try cancel/retry and Markdown/PDF exports. The backend regression tests cover these API contracts; the production build check verifies compilation/bundling. Manual browser interaction should be recorded separately; no browser E2E automation is bundled in this checkpoint.

## 6. SQLite and complete regression suite

SQLite migrations and memory persistence are checked by the diagnostic in a temporary isolated database. The regular suite is:

```powershell
.\.venv\Scripts\python.exe -m compileall -q nexora migrations tests scripts
.\.venv\Scripts\python.exe -m pytest -q
```

PostgreSQL tests are separate and require `NEXORA_TEST_DATABASE_URL`. Sandbox tests may skip on Windows because the strong isolation backend requires Linux/WSL2. Do not change sandbox policy to unrestricted execution to make tests pass.

## 7. Diagnostics to send back

Send `windows-integration-report.json`, `windows-live-workflow-report.json` (if run), and the complete terminal output of `pytest`. Redact credentials, connection strings and API keys before sharing. The JSON reports do not intentionally include secrets.
