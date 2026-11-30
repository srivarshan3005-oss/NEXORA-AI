# NEXORA AI 0.7.0 - release notes

Final complete release of the NEXORA AI platform, built on the Phase 1/2 checkpoints. All 12 agents, existing APIs, data and migrations 0001-0005 are preserved.

## New since the previous checkpoints

* **Platform foundation** (migration 0006, additive): encrypted secret store and runtime provider settings, request rate limiting, security headers, CORS allow-list, safe errors, session management.
* **Studios**: Document Studio (PDF/DOCX/TXT/MD/CSV/XLSX/images, OCR when available, cited Q&A), Coding Studio (projects, diffs, revert, AI proposals, sandboxed run/test),
  Data Intelligence (quality, transforms, charts, XLSX export), Website Builder (static and React, signed preview).
* **Chat completion**: model selection, attachments, project context, regenerate, export; Memory kinds, preferences and context inspector.
* **12 requested role names** mapped onto the 12 agents; subset and auto-routed orchestration.
* **Background tasks, tool registry, backup/restore** (validated ZIPs, test-restore, live restore with typed confirmation and rollback; SQLite and PostgreSQL).
* **Frontend**: 15 React/TypeScript pages, strict TypeScript, code-split build, committed lockfile (`npm ci` works), 27 integration tests against a live backend.
* **Windows 11 scripts**: `setup.ps1`, `run.ps1`, `stop.ps1`, `check-environment.ps1`, `restart-test.ps1`.
* **Documentation tests** keep `API.md` (generated from the app) and doc links from drifting.

## Defects fixed

* Chat: duplicate/recycled message ids when a conversation was deleted mid-stream (atomic save, deterministic partial-answer persistence on disconnect, UI hardening).
* Server could not start under uvicorn because agent-job recovery was missing; research service compared a BOOLEAN with integers on PostgreSQL; mixed pgvector dimensions crashed recall;
  empty CSV uploads were accepted; `requirements.txt` missed libraries a clean install needs; Research page bound to wrong fields.
* Windows integration diagnostic asserted schema revision 0005 instead of head; a frontend test asserted the wrong test count.

## Upgrade

Run `.\setup.ps1` (or start the server): migrations apply automatically and add only new tables/columns. Back up first. See [KNOWN_ISSUES.md](KNOWN_ISSUES.md) for what remains unverified.
