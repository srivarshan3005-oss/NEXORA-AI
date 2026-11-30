# Troubleshooting

- **`DLL load failed ... An Application Control policy has blocked this file` (Windows):** Windows Code Integrity (Event IDs 3077/3033 in *Microsoft-Windows-CodeIntegrity/Operational*) refused an unsigned native file. Run `.\.venv\Scripts\python.exe scripts\check_python_deps.py`: it tests every package separately and names the exact package and file. NEXORA itself does **not** need lxml or python-docx (DOCX is read by a built-in reader), so a blocked `lxml\etree*.pyd` is harmless and can be left alone or removed with `.\.venv\Scripts\python.exe -m pip uninstall -y python-docx lxml`. If a *required* package is blocked, do not disable Defender/Application Control: ask your administrator to allow that file, or run NEXORA under WSL2.
- **Ollama unavailable:** Confirm the Ollama service is running, `OLLAMA_URL` is correct, and the configured model appears in `ollama list`. NEXORA does not fabricate a model response.
- **Model not found:** Pull the configured model or update `OLLAMA_MODEL`, then restart the app.
- **Database migration error:** Stop the app, make a byte-for-byte backup of the SQLite database, preserve the error log, and inspect `alembic_version`. Do not delete the database to force startup.
- **Login/registration rejected:** Check whether registration is disabled and whether the username already exists. First-account administrator bootstrap only applies to an empty users table.
- **Research has no results:** Check `/api/research/providers`, internet/DNS access, provider rate limits and the optional Brave key. Search-provider failures are surfaced; a failed provider is not a successful search.
- **Research report has limitations:** A search result snippet is not a full-page citation. Inspect source retrieval status and evidence labels; heuristic matching is not fact verification.
- **Agent job stays active:** Check job events and model/network timeouts. Cancellation is cooperative. Restart recovery is based on persisted job state and worker recovery logic, not a distributed queue guarantee.
- **Sandbox unavailable:** The isolated sandbox fails closed when its required operating-system isolation tools are absent. Do not disable isolation to make tests pass.
- **Frontend build fails:** use Node 22 LTS, delete `frontend/node_modules`, run `npm ci` then `npm run build` and read the first error.
- **PostgreSQL unavailable:** Confirm server reachability, driver installation, database URL, migrations and pgvector extension status. SQLite is the supported no-setup default.

## Web app, data and websites

- The web app is served by the backend at `http://127.0.0.1:8000`. Port 5173 is only used by `.\run.ps1 -Dev` (Vite hot reload). If the page says the app is not built, run `.\setup.ps1` (or `cd frontend; npm ci; npm run build`).
- If Data Intelligence rejects XLSX, confirm `openpyxl==3.1.5` is installed in the active venv.
- Website generation returns 503 when Ollama is unavailable; verify `ollama list`, `OLLAMA_URL` and `OLLAMA_MODEL`.
- Database status is available at authenticated `GET /api/database/status`.
- **Code execution disabled:** the Coding Studio shows the exact reason (not Linux, bubblewrap missing, namespaces forbidden). On Windows use WSL2 (see WINDOWS_SETUP.md). Never set `NEXORA_SANDBOX=none` expecting code to run: it disables execution.
- **Scanned PDF/image has no text:** install Tesseract and set `TESSERACT_CMD` (see WINDOWS_SETUP.md); the file shows `ocr_unavailable` until then.
- **HTTP 429:** a rate limit was hit; wait for the `Retry-After` seconds or raise the `NEXORA_*_RATE_LIMIT` values in `.env`.
- **Server will not start:** read `logs\backend.err.log`; a common cause is the port being in use (set `NEXORA_PORT`).
