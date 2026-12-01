# Changelog

## Unreleased (on top of 0.7.0) - public deployment preparation: Render Free + Neon Free

- **Added:** one-service hosted deployment: `render-build.sh` (pinned Python deps, Node 22 from PyPI when absent, `npm ci`, strict TypeScript + Vite build), `render.yaml`, `.python-version`, `.gitattributes` (LF for scripts), `DEPLOY_RENDER_NEON.md` (Windows 11 beginner guide, troubleshooting, rollback).
- **Added:** `nexora/deploy.py` and `NEXORA_ENV=production`: startup refuses a missing/invalid `NEXORA_SECRET_KEY` or a SQLite/absent database URL; first administrator is created from `NEXORA_ADMIN_USERNAME`/`NEXORA_ADMIN_PASSWORD` and "first visitor becomes admin" is refused; database wait/retry for Neon cold starts; read-only `GET /api/deployment`; `GET /api/health/ready` (signed-in); HEAD support for `/` and `/api/health`.
- **Added:** `NEXORA_IDLE_DB_SLEEP_SECONDS`: the 1-second task scheduler and 20-second research recovery loop stop querying the database while nobody is signed in and nothing runs, so Neon can scale to zero. Off by default (local behaviour unchanged).
- **Added:** `NEXORA_CLIENT_IP_HEADER` (use `cf-connecting-ip` on Render) so rate limits and login lockout use the real client address; uvicorn's own X-Forwarded-For handling is off in production (verified by experiment: with it on, a forged header evaded the per-IP limit).
- **Added:** `NEXORA_DEFAULT_PROVIDER=external` (explicit opt-in; never automatic) and real token streaming for OpenAI-compatible providers (previously one chunk at the end).
- **Changed:** `postgresql://` and `postgres://` URLs (as Neon issues them) are rewritten to the psycopg 3 driver; PostgreSQL pool tuned for a suspending database (pre-ping, recycle, small pool, connect timeout, no server-side prepared statements for pooler compatibility). `__main__` honours Render's `PORT` and binds `0.0.0.0` in production.
- **Security:** `/docs`, `/redoc` and `/openapi.json` are not served in production; provider-key hints (last 4 characters) are visible to administrators only; `/api/health/ready` requires sign-in so strangers cannot wake the database.
- **Frontend:** a dismissible "temporary file storage" notice on hosted deployments.
- **Tests:** `tests/test_deployment.py`, `tests/test_external_provider.py`. API.md regenerated.
- **Not verified:** anything that needs a real Render or Neon account (see `DEPLOYMENT_VERIFICATION_REPORT.md`).

## 0.7.0 update - Windows Application Control fix: DOCX without lxml - 2026-11-30

- **Fixed (code level; NOT yet verified on Windows 11):** on a Windows 11 PC whose Application Control / Code Integrity policy refuses `lxml\etree.cp312-win_amd64.pyd`, `import docx` failed because python-docx hard-requires lxml, so Document Studio DOCX uploads and the environment check broke.
  NEXORA only ever *reads* DOCX files, so DOCX extraction now uses `nexora/docx_reader.py`: a standard-library-only reader (`zipfile` + `xml.parsers.expat`). It mirrors python-docx's extraction rules (headings, paragraphs, tabs/breaks, hyperlinks, merged table cells) and was compared against python-docx on 150 randomised documents plus python-docx-authored files (all identical) wherever python-docx could be loaded.
- **Changed:** `python-docx` removed from `requirements.txt` and `requirements-verified.txt`; `lxml` is no longer a runtime dependency at all. `requirements-parity.txt` (Linux/CI only) re-adds both so the parity tests can run.
- **Security:** the reader refuses DTD/entity declarations (no entity-expansion or XXE surface), refuses XML parts over 64 MB, and reports corrupt/unsupported files as HTTP 422 with a clear message instead of an empty success.
- **Added:** `scripts/check_python_deps.py` - imports AND exercises each Python package in its own process and reports the exact failing package (and blocked file) instead of marking everything missing. `check-environment.ps1` and `setup.ps1` use it; `windows_integration_check.py` now covers the whole document stack. `/api/documents/capabilities` reports each parser separately (`parsers`).
- **Added: tests** (`tests/test_docx_reader.py`, `tests/test_check_python_deps.py`): DOCX creation (standard-library builder), reading, malformed/hostile input, API upload flow, a simulated lxml block (the whole document pipeline must work with lxml unloadable), per-package checker behaviour, and guards against re-adding python-docx/lxml.
- **Changed:** `tests/fixtures_files.make_docx` no longer needs python-docx.
- **Security: password hashing.** New hashes are `pbkdf2_sha256$600000$<salt>$<hash>` (OWASP 2023 cost). Existing accounts keep working: legacy `<salt>$<hash>` (200,000 iterations) hashes verify unchanged and are re-hashed at the user's next successful login (a failed login never rewrites anything). `NEXORA_PBKDF2_ITERATIONS` can raise the cost but never lower it below 200,000. Malformed stored hashes fail closed; logins for unknown usernames spend equal hashing time. Tests: `tests/test_password_hashing.py`.
- **Security: frontend dev tooling.** `vite` 5.4.14 -> 7.3.8, `vitest` 2.1.8 -> 5.1.2, `@vitejs/plugin-react` 4.3.4 -> 5.2.0 (exact pins) clear all five `npm audit` advisories (dev-only: vitest/@vitest/mocker, esbuild, tinypool, vite). Node.js 22.12+ is now required (checked by `setup.ps1`).
- **Test fix:** `test_coding` no longer assumes user B owns no projects in the shared test database.
- No DOCX *export* exists in NEXORA (reports are PDF/Markdown/XLSX); nothing was removed.

## 0.7.0 - Master audit, autonomous development engine, verification - 2026-11-29

- **Added: Autonomous Development Engine** (`nexora/devengine.py`, `POST /api/devbuild`, panel in Coding Studio). One natural-language goal -> plan -> files -> real sandbox test run -> bounded repair loop -> second (regression) run -> quality checks -> a build-report file -> ZIP.
  Durable background task (pause/resume/cancel/retry/restart recovery). A build is `verified` only if >= 1 real test ran and passed twice and the test count never fell; no sandbox or no model = refusal or an explicitly `unverified` result, never a claimed pass.
- **Added: agents can invoke registry tools** (previously they never did). Default-deny read-only allowlist per agent, one bounded round, executed as the job owner through the registry (schema validation, per-user switches, audit log).
- **Added: real-browser check** (`scripts/run_browser_check.py`): all 15 pages, chat streaming, reload persistence, CSP enforcement, mobile overflow, console/network error capture.
- **Added: tests** for the engine (19), agent tools (3), an authorization sweep over every API route (164), independent numerical verification of Data Intelligence statistics (1) and a UI test for the build panel.
- **Security: patched runtime dependencies** (starlette 0.50.0 -> 1.10.0, anyio 4.13.0 -> 4.16.0, fastapi 0.165.0, pydantic 2.14.4, uvicorn 0.54.0): `pip-audit` reported 12 advisories on the previous pins, none on the new ones. Frontend runtime dependencies have 0 advisories (3 dev-only vitest-chain advisories remain, see KNOWN_ISSUES).
- **Fixed:** the API-route documentation generator relied on `app.routes` being flat, which newer FastAPI no longer guarantees (it silently dropped every included route); it now reads the OpenAPI schema.
- **Changed:** background tasks gained a non-retryable `Failed` outcome carrying a result, and a per-kind `validate` hook so every creation path (API, tool registry, schedules) is validated identically. No schema change (head still 0006).

## 0.6.0 - Final complete release - 2026-11-29

- Platform completion on top of the preserved 12-agent system and migrations 0001-0005: migration 0006 (additive), encrypted secrets and runtime provider settings, rate limiting, security headers, CORS allow-list, safe errors, session management.
- Document Studio, Coding Studio (with the OS sandbox), Data Intelligence, Website Builder, chat completion and memory, 12-role mapping, background tasks, tool registry, backup/restore (SQLite and PostgreSQL).
- Frontend: 15 React/TypeScript pages, strict TypeScript, code-split production build, committed lockfile (`npm ci`), 27 integration tests against a live backend.
- Fixed: recycled/duplicate chat message ids on delete-during-stream; server startup under uvicorn (agent-job recovery); BOOLEAN vs integer comparison on PostgreSQL; mixed pgvector dimensions; empty CSV accepted; missing runtime requirements; Research page field binding.
- Fixed (final pass): the Windows integration diagnostic asserted schema revision 0005 (now compares with `core.head_revision()`) and used `npm install` (now `npm ci` when a lockfile exists); a frontend test asserted the wrong test count.
- Documentation: current documents rewritten to the verified state; superseded checkpoint reports moved to `docs/history/`; `API.md` route table generated from the app (`scripts/gen_api_doc.py`); `WINDOWS_SETUP.md` added; `tests/test_docs.py` guards against drift.
- Verification: see TESTING.md. Not verifiable in the build environment: native Windows execution, a real browser, real Ollama output, Tesseract.

## Windows 11 integration preparation — 2026-11-26

- Added native Windows PowerShell setup and integration runner; no Docker requirement for the main application or native PostgreSQL path.
- Added `.env` loading with process-environment precedence and `python-dotenv` runtime dependency.
- Extended Ollama diagnostics to exercise chat and embedding inference; live workflow verifies persisted/recalled memory and labels lexical fallback as degraded.
- Added bounded JSON diagnostics for Python dependencies, Ollama model inventory/real inference, SQLite migrations and memory, PostgreSQL+pgvector migration/tests, DuckDuckGo, full-page retrieval/citation provenance, optional Brave and React production build.
- Added opt-in actual Ollama-backed 12-agent orchestration and Research Engine workflow using an isolated temporary SQLite database.
- Added native PostgreSQL + pgvector setup guide and Windows 11 integration runbook with exact commands and report collection.
- Added PostgreSQL regression coverage for research project/event persistence and expired-lease recovery scheduling.
- Windows laptop integrations remain unverified until the scripts are run on the target machine; no unavailable integration is marked passed.

## 0.5.1 — Research Engine security and reliability upgrade

- Replaced DNS-check-then-HTTP-client behavior with validated DNS address selection and direct socket pinning; HTTPS still verifies the original hostname.
- Added strict malformed URL/scheme/credential/port/host validation, mixed-answer rejection, bounded DNS wait, per-redirect revalidation, redirect cap, total retrieval timeout and response-size limit.
- Improved extraction filtering and explicit untrusted-page-text boundaries in the Ollama synthesis prompt.
- Improved claim matching and numeric agreement checks; claims are labelled `direct_evidence`, `inference` or `unsupported`.
- Excluded snippets from evidence; reports and both workspaces distinguish retrieved full pages from search-only leads.
- Added source publication metadata where available, final redirect URL, retrieval timestamps and provenance details.
- Added contextual numeric conflict candidates, active job deduplication, durable cancellation, atomic expiring leases, periodic recovery and research retry API.
- Added frontend retry controls and explicit citation eligibility labels.
- Added Alembic migration 0005 for cancellation and worker lease fields plus active-job uniqueness.
- Final local regression: 102 passed, 30 skipped, 0 failed. Live Ollama/search/PostgreSQL+pgvector and React production build remain blocked/unverified.

## 0.5.0 — Research Engine milestone

- Added persistent research projects, search provider adapters, retrieval, evidence/report generation, authenticated APIs and a React workspace.

## 0.4.0 — Orchestration milestone

- 12-specialist dependency-aware orchestration, persistent jobs/events, pause/resume/cancel/retry and restart recovery.
- React agent console.

## 2026-11-26 — Phase 2 incremental checkpoint

- Added user-scoped data profiling and website project foundations, model-driven generation, source editing, sandboxed preview and ZIP export.
- Added authenticated tool execution and database status APIs.
- Added connected React panels for selected existing/new APIs.
- Added API and unit tests; latest suite 112 passed, 30 skipped.
- No DB migration; frontend lockfile/build, full studio features and live integrations remain outstanding.
