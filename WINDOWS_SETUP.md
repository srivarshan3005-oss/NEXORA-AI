# Windows 11 setup - NEXORA AI

Everything runs natively in PowerShell; Docker is not required. These scripts could not be executed in the Linux build environment (see KNOWN_ISSUES.md), so if a step fails,
`.\check-environment.ps1` shows what is missing and `logs\backend.err.log` shows server errors.

## 1. Required

* **Python 3.10-3.13**, 64-bit, from python.org with "Add python.exe to PATH". Check: `python --version`.
* **Node.js 22.12 or newer (22 LTS)** from nodejs.org (includes npm). Check: `node --version`. Use `npm.cmd` in PowerShell if `npm` is blocked.
* Then in the project folder: `Set-ExecutionPolicy -Scope Process Bypass; .\setup.ps1; .\run.ps1`.

## 2. Ollama (local AI, recommended)

Install from https://ollama.com and start it. Then `ollama pull llama3.2:3b` and `ollama pull nomic-embed-text` (or `.\setup.ps1 -PullModels`). Defaults live in `.env`
(`OLLAMA_URL`, `OLLAMA_MODEL`, `OLLAMA_EMBED_MODEL`). Without a model NEXORA says so and only the built-in tools answer; without the embedding model memory uses a labelled lexical fallback.
Pick the model per chat in the Chat page, and test connections on Provider Settings.

## 3. Tesseract OCR (optional)

Install the Windows build from https://github.com/UB-Mannheim/tesseract/wiki. If it is not on PATH set `TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe` in `.env`.
Without it scanned PDFs and images are reported `ocr_unavailable`.

## 4. Code sandbox (optional, WSL2)

Native Windows disables code execution by design. To enable it, run NEXORA inside WSL2 (Ubuntu): `sudo apt install bubblewrap util-linux python3`, then follow the Linux steps in
INSTALLATION.md. Some hosts forbid unprivileged user namespaces; then the self-test fails and execution stays disabled (see SECURITY.md).

## 5. PostgreSQL (optional)

SQLite is the default. For PostgreSQL + pgvector follow [postgres-native-setup.md](postgres-native-setup.md) and set `NEXORA_DATABASE_URL` in `.env`.

## 6. Folders and ports

Defaults: database `data\nexora.db`, workspace `workspace\`, backups next to the database. Override with `NEXORA_DB`, `NEXORA_WORKSPACE`, `NEXORA_BACKUP_DIR`. Change the port with `NEXORA_PORT`
(run.ps1 reads it). Stop with `.\stop.ps1`.

## 7. Verify on your PC

`.\setup.ps1` and `.\check-environment.ps1` run `scripts\check_python_deps.py`, which imports and exercises each Python package in its own process. If Windows Application Control blocks a native file, the report names the package and file; NEXORA never needs you to disable Defender or Application Control. DOCX files are read without lxml/python-docx, so a blocked lxml does not affect NEXORA.

`.\check-environment.ps1` (read-only), then `.\windows-integration.ps1` (writes `windows-integration-report.json`), optionally `.\windows-live-workflows.ps1` (real Ollama runs, up to about 20 minutes).
See [WINDOWS_11_INTEGRATION.md](WINDOWS_11_INTEGRATION.md).
