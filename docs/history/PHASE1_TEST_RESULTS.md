# NEXORA AI — Phase 1 Test Results

Date: 2026-11-26

## Test run

Command:
```powershell
python -m pytest -q -rs
```

Result: **102 passed, 30 skipped, 0 failed** (7.63 seconds on the final recorded run).

| Classification | Count | Detail |
|---|---:|---|
| Passed | 102 | Existing Python regression suite |
| Failed | 0 | No failing tests |
| Skipped | 30 | 1 live Ollama; 6 PostgreSQL; 23 sandbox |
| Not tested | — | Browser E2E and real Windows host integration |
| Blocked | — | Frontend production build; npm dependency install did not complete within the execution window |

## Skip reasons

- **Live Ollama: 1 skipped.** Requires `NEXORA_LIVE_OLLAMA_TEST=1` and a running model. The environment's Ollama endpoint was not available.
- **PostgreSQL: 6 skipped.** `NEXORA_TEST_DATABASE_URL` was not configured; no PostgreSQL+pgvector live integration result is claimed.
- **Sandbox: 23 skipped.** `bwrap` (Bubblewrap) is not installed. The sandbox reports unavailable and refuses execution rather than falling back to unrestricted host execution.

## Additional checks

| Check | Status | Evidence |
|---|---|---|
| Archive integrity | Passed | `ZipFile.testzip()` returned `None` |
| Archive hash | Passed | Exact supplied SHA-256 |
| Python compilation | Passed | `python -m compileall -q nexora migrations tests scripts` exit 0 |
| SQLite application regression | Passed | Existing suite includes application/database/auth persistence tests |
| Alembic existing migration path | Passed within covered tests | Existing migration and SQLite tests in suite |
| FastAPI lifespan refactor | Passed | Full suite rerun after change |
| PostgreSQL compatibility | Skipped | Missing disposable DB URL and service |
| Ollama inference | Skipped | Local Ollama unavailable |
| Research live provider | Not verified | Live DNS/provider access unavailable in environment; fixture/provider-double tests pass |
| Frontend build | Blocked | Node v22.16.0 and npm 10.9.2 exist; no node_modules or lockfile; npm install did not finish in available execution window |
| Windows 11 integration | Not tested | This execution environment is not the target Windows 11 host |

## Commands for reproducibility

```powershell
# Python syntax compilation
python -m compileall -q nexora migrations tests scripts

# Regression suite
python -m pytest -q -rs

# Optional live Ollama test
$env:NEXORA_LIVE_OLLAMA_TEST = "1"
python -m pytest tests/test_agents.py -q

# Optional PostgreSQL test (use a disposable database only)
$env:NEXORA_TEST_DATABASE_URL = "postgresql+psycopg://user:password@localhost:5432/nexora_test"
python -m pytest tests/test_postgres.py -q

# Frontend build after dependency install and lockfile generation
cd frontend
npm install
npm run build
```

Skipped tests remain skipped; they are not counted as passes.
