# Installation - NEXORA AI 0.7.0

## Requirements

Python 3.10-3.13 (64-bit), Node.js 22.12 or newer (22 LTS; npm included). SQLite is the default and needs nothing else. Optional: Ollama (local language models), Tesseract (OCR),
PostgreSQL 16 + pgvector, and on Linux/WSL2 `bubblewrap` (code sandbox). No Docker, GitHub account or paid API is needed.

## Windows 11

1. Extract the ZIP to a user-writable folder and open PowerShell in `NEXORA-AI`.
2. If scripts are blocked: `Set-ExecutionPolicy -Scope Process Bypass` (this session only).
3. `.\setup.ps1` - creates `.venv`, installs pinned Python packages, creates `.env` from `.env.example` (never overwrites an existing one), runs `npm ci` and the production build,
   and creates/migrates the SQLite database. Safe to re-run. `-PullModels` also downloads the default Ollama models.
4. `.\run.ps1` - starts the server and opens `http://127.0.0.1:8000`. `-NoBrowser` skips the browser, `-Dev` also starts the Vite dev server on port 5173 (hot reload).
5. Register the first account: it becomes the administrator. Afterwards set `NEXORA_ALLOW_REGISTRATION=false` in `.env` if others must not self-register.
6. `.\stop.ps1` stops NEXORA. `.\check-environment.ps1` is a read-only diagnostic of what is installed.

See [WINDOWS_SETUP.md](WINDOWS_SETUP.md) for optional components (Ollama, Tesseract, WSL2 sandbox, PostgreSQL).

## Linux / macOS / WSL2

```bash
(cd frontend && npm ci && npm run build)   # once
./run.sh                                   # creates .venv, installs requirements.txt, serves http://127.0.0.1:8000
```

## Frontend development

`npm ci` installs exactly the versions in `frontend/package-lock.json`. `npm run build` type-checks (strict) and builds `frontend/dist`, which the backend serves.
`npm test` runs the UI suite; it needs a backend, so use `python scripts/run_ui_integration.py` (starts one for you).

## Database

SQLite lives at `./data/nexora.db` (`NEXORA_DB` to move it) and is migrated automatically at startup. For PostgreSQL set `NEXORA_DATABASE_URL` - see [DATABASE.md](DATABASE.md) and
[postgres-native-setup.md](postgres-native-setup.md). Back up before upgrading (Backup and Restore page, or copy the stopped database file plus `.env` and the workspace folder).

## Upgrading

Extract the new release beside the old one, copy `.env`, `data/` and `workspace/`, run `.\setup.ps1`. Migrations are additive; never replace a database with an empty file.
