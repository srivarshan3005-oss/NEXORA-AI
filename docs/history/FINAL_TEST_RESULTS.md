# NEXORA AI — Final Test Results (Phase 2 checkpoint)

Date: 2026-11-26

Runtime used: Python 3.13.5, Node.js v22.16.0, npm 10.9.2.

## Executed checks

| Category | Result | Evidence / reason |
|---|---|---|
| Python compilation | Passed | `python -m compileall -q nexora migrations tests scripts` exit 0 |
| Existing + new Python tests | Passed | `python -m pytest -q -rs`: 112 passed, 30 skipped, 0 failed |
| SQLite initialization / persistence | Passed within tests | Existing TestClient suite initializes temp SQLite DB, tests persistence, auth and migrations |
| Data Intelligence calculations | Passed | CSV profile, missing values, duplicate count, numeric mean and CSV export tests |
| Dataset user isolation | Passed | HTTP/API test checks cross-user request returns 404 |
| Website project CRUD / ZIP | Passed | HTTP test creates, reads, edits, exports ZIP and checks isolation |
| Website path traversal | Passed | API test rejects `../` file path |
| Tool approval | Passed | calculator works, unsafe expression rejected, file write requires approval |
| Database health endpoint | Passed | Authenticated SQLite health/revision endpoint test |
| PostgreSQL initialization / persistence | Skipped | No `NEXORA_TEST_DATABASE_URL`; no PostgreSQL server/client present |
| pgvector | Not tested | No live PostgreSQL/pgvector service configured |
| Live Ollama / 12-agent real-model execution | Skipped | No `ollama` executable/service; `NEXORA_LIVE_OLLAMA_TEST=1` not run |
| Agent retry/recovery | Passed within existing tests | Existing durable agent tests included in 112 pass suite; no separate multi-process test |
| Live web search / retrieved-page citations | Not tested | No external live-provider verification performed in this run |
| Research SSRF regression | Passed within existing tests | Existing Research Engine test suite remains green |
| Research worker recovery | Passed within existing tests | Existing recovery/lease tests remain green; no multi-process deployment test |
| PDF / DOCX / OCR | Not tested | No document extraction feature added for these formats |
| XLSX ingestion | Passed | Dedicated in-memory XLSX workbook fixture tested through upload/profile and numeric correlation |
| CSV upload / export | Passed | Actual uploaded CSV rows used by profile and export tests |
| Isolated code execution | Skipped | `bwrap` unavailable; endpoint remains fail-closed |
| Frontend TSX syntax parse | Passed | TypeScript compiler API parsed `frontend/src/main.tsx` with zero parse diagnostics |
| Frontend typecheck / production build | Blocked | React packages/type declarations absent; npm install timed out. `tsc -p frontend/tsconfig.json` reports missing React modules/types |
| Frontend browser workflows | Not tested | No browser automation runtime configured |
| Windows 11 setup/start/stop | Not tested | No PowerShell/Windows host available |
| Clean independent installation | Not tested | npm dependency install blocked; no separate clean Windows machine |
| Backup/restore | Not tested | No restore API implemented; original Phase 1 archive backup verified byte-for-byte copy |

## Exact commands

```bash
python -m compileall -q nexora migrations tests scripts
python -m pytest -q -rs
cd frontend
npm install --ignore-scripts --no-audit --no-fund
npx tsc -p tsconfig.json --noEmit
npm run build
```

The npm install command was attempted and timed out after 300 seconds. Consequently no lockfile or successful frontend build is claimed.

Optional service checks on a configured host:

```powershell
ollama list
$env:NEXORA_LIVE_OLLAMA_TEST = "1"
python -m pytest tests/test_agents.py -q
$env:NEXORA_TEST_DATABASE_URL = "postgresql+psycopg://user:password@localhost:5432/nexora_test"
python -m pytest tests/test_postgres.py -q
```

Do not treat skipped, blocked or not-tested checks as passed.
