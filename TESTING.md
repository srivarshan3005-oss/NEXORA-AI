# Testing - NEXORA AI 0.7.0

```bash
pip install -r requirements-dev.txt
python -m pytest -q -rs            # use `python -m pytest` so the project root is importable
```

## Recorded verification (Linux, Python 3.12, Node 22, 2026-11-29, release 0.7.0)

| Run | Result |
|---|---|
| Full backend suite on PostgreSQL 16 + pgvector 0.6.0 with real bubblewrap (`NEXORA_TEST_DATABASE_URL`), all 24 test files, run in 4 groups with the database reset between groups | 505 passed, 3 skipped (live Ollama, 2 SQLite-only upgrade-path tests), 0 failed |
| Full backend suite on SQLite (default), same 4 groups | 499 passed, 9 skipped (live Ollama, 8 PostgreSQL-only), 0 failed |
| UI integration (vitest + jsdom, real React app against a real backend, Ollama *protocol stub*) | 28 of 28 passed |
| Real-browser check (`scripts/run_browser_check.py`, headless Chromium 158): 15 pages, chat streaming, reload persistence, CSP enforcement, 390px overflow | 24 of 24 steps, 0 console/network/page errors |
| Frontend: `npm ci`, strict `tsc`, production build | pass |
| `scripts/persistence_check.py` (stop and restart the real server) | 19/19 on SQLite, 19/19 on PostgreSQL |
| Authorization sweep over every API route (`tests/test_auth_sweep.py`) | all non-public routes refuse missing/forged credentials |
| Independent numerical check of Data Intelligence (`tests/test_data_independent.py`) | 15 statistics match standard-library computation |
| Real Tesseract 5.3.4 OCR tests (`tests/test_documents.py`) | pass |
| `pip-audit` on `requirements.txt` and `requirements-dev.txt`; `npm audit --omit=dev` | no known vulnerabilities (3 dev-only vitest-chain advisories remain) |
| All `.ps1` scripts parsed with PowerShell 7.4 | parse cleanly (static check only; not executed on Windows) |

A test is skipped, never faked, when its prerequisite is absent. The full suite takes about 4 minutes; if your shell limits single commands, run the test files in groups and give each group a freshly created PostgreSQL database, because the suites register users at import time. Model replies in all of these runs come from protocol stubs, so they prove plumbing and guards, not answer quality.

### Real-browser check

`python scripts/run_browser_check.py` starts a disposable backend and drives Chrome, Edge or Chromium (set `CHROME_PATH` if it is not found). One-time setup: `cd frontend && npm i --no-save puppeteer-core`.

## Hosted-deployment verification (Render Free + Neon Free preparation, 2026-12-01)

New files: `tests/test_deployment.py` (33 tests, 4 PostgreSQL-only) and `tests/test_external_provider.py` (14). Final run: 577 passed / 17 skipped / 0 failed on SQLite (29 test files, including the strict TypeScript check, production build and 28 UI tests); 368 passed / 0 failed on local PostgreSQL 16 + pgvector (fresh database per group). Run the PostgreSQL groups with `NEXORA_TEST_DATABASE_URL` pointing at a disposable database, one group at a time. Full details and everything that could not be verified without a real Render/Neon account: [DEPLOYMENT_VERIFICATION_REPORT.md](DEPLOYMENT_VERIFICATION_REPORT.md).

## Prerequisites by test group

* **Sandbox tests** need Linux, `bwrap`, `prlimit`, and a kernel that allows unprivileged namespaces. Without them they skip and code execution is disabled (fail-closed).
* **PostgreSQL tests**: set `NEXORA_TEST_DATABASE_URL` to a *disposable* PostgreSQL database with the pgvector extension (see `postgres-native-setup.md`). Never point it at real data.
* **Frontend tests** need Node and `npm ci` in `frontend/`; otherwise they skip.
* **Live Ollama test**: `NEXORA_LIVE_OLLAMA_TEST=1 python -m pytest tests/test_agents.py -k live_ollama -v` with Ollama running and the model pulled.

* **DOCX parity tests** (`tests/test_docx_reader.py`) compare the built-in reader with python-docx. They run only where python-docx can be imported (Linux/CI: `pip install -r requirements-parity.txt`); elsewhere they are reported as skipped with the real import error. Every other DOCX test needs neither python-docx nor lxml.
* **PowerShell parse test** (`tests/test_check_python_deps.py`) needs `pwsh`; it skips otherwise.

## Simulation versus live

Model-backed paths are tested with deterministic doubles and an Ollama protocol stub. These prove request/response handling, DAG scheduling, persistence and UI behaviour,
**not** model quality. Search provider and retrieval tests use fixtures; they are not live-search evidence.

## Windows

The PowerShell scripts could not be executed in the Linux build environment. On Windows 11 run `.\check-environment.ps1`, then `.\windows-integration.ps1` (writes
`windows-integration-report.json`; a missing service is reported `blocked`/`not_configured`, never passed) and optionally `.\windows-live-workflows.ps1` for real Ollama-backed
12-agent and research runs (up to about 20 minutes). See [WINDOWS_11_INTEGRATION.md](WINDOWS_11_INTEGRATION.md).

## Other scripts

`python scripts/persistence_check.py [--database-url <empty PostgreSQL db>]`, `python scripts/run_ui_integration.py`, `python scripts/gen_api_doc.py` (regenerates the API.md route table).
