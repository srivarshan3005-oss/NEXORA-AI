# NEXORA AI — Prompt 1 Baseline Report

Date: 2026-11-26
Source: `NEXORA-AI-LATEST-CHECKPOINT-2026-11-26.zip`

## Archive and recovery

- Archive integrity: passed (`ZipFile.testzip()` returned no corrupt entry).
- Archive entries: 73.
- Project root: `NEXORA-AI/`.
- An untouched copy of the uploaded ZIP was retained outside the extracted working tree as `untouched_checkpoint_backup.zip`.
- No database file was included in the supplied ZIP, so no live user database was opened or migrated during baseline inspection.

## Inventory

The checkpoint contains FastAPI modules for authentication, persistence, chat, memory, tools, sandbox execution, agent orchestration and Research Engine; Alembic revisions 0001–0005; a React/TypeScript/Vite frontend; Windows setup/run/diagnostic scripts; five test modules; and architecture/API/security/database/testing documentation.

The 12 existing orchestration identities are `orchestrator`, `planner`, `researcher`, `architect`, `developer`, `frontend`, `backend`, `database`, `security`, `tester`, `reviewer`, and `optimizer`. They are model-driven specialists with a dependency graph; the current names and responsibilities do not exactly match all 12 role labels in the new master prompt. This is recorded as an integration gap rather than silently relabelled.

## Baseline test execution

Command: `python -m pytest -q`

Result in this environment: **102 passed, 30 skipped, 0 failed** in 7.97 seconds.

Two deprecation warnings were emitted for FastAPI `@app.on_event("startup")` usage. Skips include live-service / platform-dependent tests; inspect `KNOWN_ISSUES.md` and `TESTING.md` before interpreting them as coverage.

## Environment observed

- Python: 3.13 runtime in this execution environment.
- Node.js: v22.16.0.
- npm: 10.9.2.
- Frontend `node_modules`: absent at baseline.
- PostgreSQL driver: absent in this environment.
- Ollama endpoint and live web-search availability were not established by this baseline run.

## Baseline gaps observed

1. Frontend dependencies were declared as `latest`, contrary to the pinned-dependency requirement.
2. Several requested standalone guides were absent: `INSTALLATION.md`, `USER_GUIDE.md`, `MODEL_SETUP.md`, and `TROUBLESHOOTING.md`.
3. The React workspace source currently presents Research and agent-job views; the requested full chat/conversation, memory, tools and provider-settings UI is not evidenced as complete in this React app.
4. Provider status is exposed, but complete provider configuration management and secure editable credential storage are not evidenced by the current API.
5. The existing agent catalog is genuinely 12-agent and model-driven, but the roles differ from the exact requested role taxonomy.
6. Existing PostgreSQL, pgvector, live Ollama and live-search tests are environment-gated and cannot be treated as passed live integration tests.
7. No frontend lockfile or installed dependency tree was present in the uploaded archive.

## Changes made after baseline

- Replaced unbounded runtime/dev dependency declarations with exact version pins for the Python environment used for the current baseline run.
- Replaced frontend `latest` tags with exact package versions. Frontend installation/build still requires a separate successful dependency installation and build verification.
- Added installation, user, model setup and troubleshooting guides.
- Existing source modules, migrations and database schemas were not rewritten as part of this baseline hardening pass.

## Honest completion status

This report is a baseline and packaging-hardening record, not a declaration that the entire Prompt 1 scope is complete. The remaining integration work and verification gates are listed in `IMPLEMENTATION_STATUS.md` and `KNOWN_ISSUES.md`.


## Phase 1 independent verification update (2026-11-26)

The actual uploaded archive matched the declared SHA-256 `55c23fa29cb78294018f47eb1dfd1d5b8cbffd9bebb3417425d15e353c6f9a08`; ZIP integrity passed; 80 entries and 355,049 uncompressed bytes. Safe extraction yielded 70 files. The test suite independently returned 102 passed, 30 skipped, 0 failed. Python compileall passed. After the FastAPI lifespan refactor, the suite remained 102 passed, 30 skipped, 0 failed. This environment did not verify live Ollama, PostgreSQL, Bubblewrap, live search or frontend build.
