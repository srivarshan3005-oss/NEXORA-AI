# PROGRESS / HANDOVER (living document)

Baseline: NEXORA-AI-ULTIMATE-COMPLETE.zip (sha256 d835a07d...82fc5): 112 passed / 30 skipped (no bubblewrap, no PG). Preserved in /backup.

## Milestones (this continuation)
| # | Milestone | Status |
|---|-----------|--------|
| 0 | Baseline re-verified, lockfile generated, npm ci/tsc/build of EXISTING frontend OK | done |
| 1 | Foundation: migration 0006, encrypted secrets, runtime provider settings, rate limit, headers, CORS, safe errors, sessions | done + tested |
| 2 | Document Studio (PDF/DOCX/TXT/MD/CSV/XLSX/images+OCR, retrieval, Q&A, summary, compare, extraction, reports) | done + tested |
| 3 | Coding Studio (projects, tree, diffs, revert, AI proposals, sandboxed test/run, ZIP) | done + tested |
| 4 | Chat completion (model select, attachments, project ctx, regenerate stream, export) + Memory (kinds, prefs, ctx inspect) | done + tested |
| 5 | 12 specialist roles mapping + subset/auto-routed orchestration | done + tested |
| 6 | Data Intelligence | done + tested |
| 7 | Website Builder (static+React scaffolds, AI gen, regenerate, assets, signed sandbox preview, real npm build verified) | done + tested |
| 8 | Background tasks (leases, pause/resume/cancel/retry, schedules, recovery) | done + tested |
| 9 | Tools registry (typed, permissions, approvals, audit) | done + tested |
| 10 | Backup/restore (logical ZIP, validation, test-restore, live restore w/ rollback; SQLite+PG) | done + tested |
| 11 | Frontend 15 pages (React/TS), strict TS, code-split build, lockfile, 27 live-backend integration tests | done + tested |
| 12 | Windows scripts (reviewed, NOT executed on Windows), docs rewrite, clean-install verification, packaging | done (see final session) |

## Pre-existing defects found and fixed
* research service compared BOOLEAN `cancel_requested` with integers -> failed on PostgreSQL (3 tests failed on the ORIGINAL checkpoint under PG).
* pgvector: mixed vector dimensions under one model label crashed recall; dimension mismatch now triggers re-embedding.
* empty CSV uploads were accepted.

## Latest session log (checkpoint)
* **Message-id / duplicate-React-key bug: ROOT CAUSE FOUND AND FIXED.** Not a client mapping bug and not caused by attachments. A conversation deleted while its reply was still
  streaming received an ORPHAN assistant row; SQLite recycled a rowid, so the late `final` event carried an id that still existed in the client's list.
  Fixes: (1) `_save()` is one atomic `INSERT ... SELECT ... WHERE EXISTS(conversation)` and returns `None` when the conversation is gone (both reply paths);
  (2) `_stream` is now an async generator with a shielded `finally`, so partial answers are persisted deterministically on client disconnect; (3) UI aborts the stream
  on delete, handles `status: conversation_deleted`, never trusts a recycled id, keeps partial text visible after Stop until the server has stored it,
  prevents "New chat" + "Send" from creating two conversations, never applies an older snapshot while a stream is in flight.
* Regression tests: `tests/test_stream_integrity.py` (7; 4 fail on the old code, verified) and 5 UI tests (identity/ordering/Stop/regenerate/switching/reload/delete-mid-stream/
  double-creation, all asserting NO React key warnings).
* Other real defects found by tests this session: agent-job recovery function did not exist (server could not START under uvicorn in the supplied checkpoint);
  requirements.txt missed new libraries (clean install would crash); Research page bound to wrong report fields; `useAsync.reload` used stale inputs; chat refresh races.
* BLOCKED in this sandbox: live Ollama model (registry unreachable), real browser (no browser installable), Windows runtime (no Windows host).

## Final session (release 0.6.0)
* Verified (not repeated afterwards): SQLite 306 passed / 9 skipped; PostgreSQL 16 + pgvector 312 passed / 3 skipped; sandbox/coding/toolreg 83 passed with real bubblewrap; npm ci, strict tsc, build; 27 UI tests; clean install; persistence 19/19 on both databases.
* Fixed: Windows diagnostic revision pin (0005 -> head) and `npm install` -> `npm ci`; wrong test-count regex in `tests/test_frontend_integration.py`.
* Docs: rewrote README, INSTALLATION, TESTING, KNOWN_ISSUES, RELEASE_NOTES; added WINDOWS_SETUP; patched ARCHITECTURE, DATABASE, SECURITY, USER_GUIDE, TROUBLESHOOTING, WINDOWS_11_INTEGRATION, postgres-native-setup; archived superseded reports in `docs/history/`; API.md generated from the app; added `tests/test_docs.py`.
* Still unverifiable here (listed in KNOWN_ISSUES.md): native Windows execution of the PowerShell scripts, real browser, real Ollama output, Tesseract OCR.
