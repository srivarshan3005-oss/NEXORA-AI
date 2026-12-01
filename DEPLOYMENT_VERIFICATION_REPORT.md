# Deployment verification report - NEXORA AI public deployment preparation (Render Free + Neon Free)

Date: 2026-12-01. Environment: Linux container, Python 3.12.3, Node 22, bubblewrap and PostgreSQL 16 + pgvector installed locally for testing.
**Nothing was deployed. No Render or Neon account was used. The website is NOT live.** Everything below is what was run here; every item under "Externally unverified" needs your real deployment.

## 1. Backend test suite (SQLite) - all 29 test files, final code

| Result | Count |
|---|---|
| Passed | **577** |
| Failed | **0** |
| Skipped | 17 (see below) |

Run in three batches (312 / 144 / 121 passed). Before any change, the first six files passed 252 (1 skipped); no regression was introduced. Two early failures were mine and were fixed: the new `/api/health/ready` route needed auth (the route-sweep test caught it) and `API.md` needed regenerating. Five `test_devengine` tests failed in both the untouched baseline and the modified code until bubblewrap was installed; with it they pass (they cannot run on Render, where the sandbox is disabled).

Skipped (17): 4 + 6 PostgreSQL-only tests (run separately, section 3), 1 PostgreSQL restart-persistence + 1 live-restore (run separately), 3 python-docx parity checks (python-docx not installed - **NOT VERIFIED**), 1 PowerShell syntax check (`pwsh` not installed - **NOT VERIFIED**), 1 live-Ollama test (no model available - **NOT VERIFIED**).

## 2. Frontend

Run through `tests/test_frontend_integration.py` (5 passed): strict TypeScript check (`tsc`), production build (code-split, `frontend/dist`), the **28-test** vitest + jsdom UI suite driving the real React app against a real backend with an Ollama protocol stub, lockfile consistency, and static CSP compatibility. The new "temporary file storage" notice compiles under strict TypeScript. **Not tested:** a real browser (CSP enforcement is static analysis only); a dedicated UI test for the new notice.

## 3. PostgreSQL (local PostgreSQL 16 + pgvector - NOT Neon)

Each group on a freshly created database: 19 passed (`test_postgres`, `test_backup` incl. live restore, `test_persistence` incl. restart); 33 passed (`test_deployment`, including its four PostgreSQL tests); 316 passed, 2 skipped (`test_app`, route sweep, background tasks, chat/memory, external provider, documents, platform, studios, toolreg). **Total 368 passed, 0 failed.** Note: running unrelated groups against one shared database makes two `test_app` tests fail from leftover data; each group needs a fresh database (the baseline code behaves identically).
Verified here: `postgresql://` Neon-style URL normalisation and connection; migrations to revision 0006; pgvector; reconnect after the server killed every connection (`pg_terminate_backend`); startup retry when the database is late; production server on PostgreSQL with admin bootstrap.
**NOT VERIFIED:** Neon itself, TLS (`sslmode=require`, `channel_binding=require`), Neon's `-pooler` endpoint, `CREATE EXTENSION vector` on Neon.

## 4. External AI provider (mock OpenAI-compatible server)

14 tests pass: incomplete configuration (disabled / no URL / no key / no model) raises a clear `ProviderError` for both `generate` and `stream`; with `NEXORA_DEFAULT_PROVIDER=external` but no credentials the answer is the honest built-in "no model connected" notice (`provider: builtin`), never a fake AI reply; HTTP 401 and 429 are reported with status and without echoing the key; unreachable provider errors; true token-by-token streaming (4 chunks then a `done` event, Bearer header, `stream: true` verified at the server); non-streaming generate; the default is opt-in and only applies to "auto" (explicit choices still win); the chat endpoint streams the cloud reply and records provider `external`; with a wrong key the API returns a `failed` result containing "HTTP 401" and stores no fake answer; the key never appears in provider, settings or deployment responses and is stored encrypted; only administrators see the last four characters and only they can change it.
**NOT VERIFIED:** any real provider (availability, free-tier terms, model names, streaming format quirks).

## 5. Production startup, bootstrap, registration, client IP, health, idle gating (33 tests in `tests/test_deployment.py`)

Real server processes (`python -m nexora`) plus unit tests: refuses to start without/with invalid `NEXORA_SECRET_KEY`, with SQLite, or with invalid bootstrap credentials, without leaking secret values; admin bootstrap creates a lower-cased administrator, never overwrites an existing account, never logs the password; first visitor cannot claim admin; registration closed returns 403; open registration still creates non-admin users; client IP taken from `cf-connecting-ip` and not from a forged `X-Forwarded-For` (7 resolution cases incl. IPv6, malformed, missing); per-address login limit holds against rotating forged headers - and **by experiment the same loop evades the limit when uvicorn's proxy handling is on** (what Render's `FORWARDED_ALLOW_IPS=*` would otherwise produce); GET/HEAD health, HSTS, readiness and deployment info require sign-in, `/docs` `/redoc` `/openapi.json` are 404 in production and still served locally; idle gating verified for the task scheduler and research recovery loop (stops when idle, keeps running with work in flight, resumes on signed-in activity, off by default); connection retry and recovery.

## 6. Measured behaviour (local, not Render)

- **Build rehearsal** from a clean copy of exactly the shipped files, in a fresh virtualenv: `bash render-build.sh` succeeded in 25-32 s on both Node branches (system Node and the PyPI Node wheel); the largest process peaked at about 342 MB RSS during the build. Render's build machines, time and memory are **NOT VERIFIED**.
- **Production rehearsal** with the Render variables, a Neon-style `postgresql://` URL and local PostgreSQL: health GET/HEAD OK; SPA and bundle served; CSP, `X-Frame-Options`, HSTS present; docs hidden; admin login; revision 0006; `/api/deployment` correct; registration refused; calculator tool answered; no secrets in the log; server RSS about 101 MB.
- **Memory:** about 88 MB idle, about 110 MB after 30 chats and 1-3 MB uploads. Upload caps enforced (30 MB file -> 413, 3 MB text -> 413).
- **Idle database activity (PostgreSQL transaction counter):** gating off 122 transactions in 20 idle seconds; gating on **0**; a signed-in request resumes polling at once.

## 7. Externally unverified (need your real deployment)

Render: that the build works on Render's machines (Node/PyPI install, time, memory); that `render.yaml` is accepted by Render's Blueprint feature (never validated against Render's schema; the manual dashboard steps are the primary path); that `cf-connecting-ip` carries the true client address (Render documents `CF-Connecting-Ip` and an appended `X-Forwarded-For`; not tested live); Server-Sent-Events streaming through Render's proxy (headers `no-store` and `X-Accel-Buffering: no` are set); free-tier sign-up requirements (whether a card is requested); memory under real load on 512 MB; cold-start timing; whether `/tmp` counts toward memory.
Neon: free-plan numbers (about 1 GB / 100 CU-hours, 5-minute suspend per Neon pages checked in Nov 2026 - an older page said 0.5 GiB); that compute really suspends given the idle gating; TLS and channel binding; pooled endpoint; pgvector availability.
Other: DuckDuckGo reachability from Render IPs; any cloud AI provider's free tier; Windows-native PowerShell scripts; a real browser run; python-docx parity.

## 8. Security review summary (details in SECURITY.md)

Secrets: none committed (scan over the exact shipped file list: only the guide's `USER:PASSWORD` placeholder and pre-existing test fixtures such as `first-boot-pass-1` and the new tests' obviously fake `sk-test-...` / `correct-horse-battery`). Passwords: PBKDF2-SHA256 600,000 iterations, unchanged. Sessions, throttling, user isolation (route sweep + cross-user tests, SQLite and PostgreSQL), upload limits, provider-key encryption and masking, admin bootstrap, closed registration by default - reviewed and tested as above. Three hardening changes found by review: API docs hidden in production; key hint limited to admins; `/api/health/ready` requires sign-in. Remaining risks: open registration plus a shared cloud key lets any visitor spend its quota; rate limits are per process; no third-party penetration test.

## 9. Repository hygiene

The archive is built from `git ls-files` (tracked + untracked, non-ignored) only. No `.env`, database, log, cache, `node_modules`, `dist` or test output is included; checks are repeated on the final ZIP (see the delivery message).
