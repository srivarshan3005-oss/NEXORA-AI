# NEXORA AI 0.7.0

A free-first, local-first AI workspace for Windows 11 (also runs on Linux/macOS/WSL2). FastAPI + SQLAlchemy/Alembic (SQLite by default, PostgreSQL + pgvector optional),
Ollama for local models, and a React/TypeScript web app served by the backend itself. No Docker, paid service or cloud account is required.

## What is included

| Area | Capability |
|---|---|
| **Chat** | Streaming replies, Markdown + highlighted code, model selection, attachments, project context, regenerate, conversation rename/pin/archive/export/delete. Built-in tools (calculator, notes, time, files) work even with no model. |
| **12-agent system** | Orchestrator, Planner, Researcher, Architect, Developer, Frontend, Backend, Database, Security, Test Engineer, Independent Reviewer, Optimizer: a dependency-aware DAG with durable jobs, pause/resume/cancel/retry and restart recovery. The 12 requested role names are mapped onto them (`GET /api/agents/roles`); run all, a chosen subset, or let the router choose. |
| **Autonomous build** | One goal -> plan -> files -> sandboxed test run -> bounded repair -> regression run -> ZIP, as a durable background task with a build report. `verified` means real tests ran and passed twice; without the sandbox (native Windows) builds can only be `unverified`. |
| **Research Engine** | Evidence-first web research: SSRF-hardened retrieval, provenance, claim labels, Markdown/PDF reports. |
| **Document Studio** | PDF, DOCX, TXT, MD, CSV, XLSX and images (OCR if Tesseract is installed); page-cited search, Q&A, summaries, comparison, extraction. |
| **Coding Studio** | Projects, file tree, diffs, revert, AI change proposals (never auto-applied), sandboxed test/run (Linux + bubblewrap), ZIP export. |
| **Website Builder** | Static and React scaffolds, AI generation/regeneration, assets, sandboxed preview, ZIP export. |
| **Data Intelligence** | CSV/XLSX profiling, quality checks, transforms into new versions, charts, CSV/XLSX export. |
| **Memory** | Semantic memory (Ollama embeddings; labelled lexical fallback), preferences, context inspector. |
| **Platform** | Background tasks and schedules, typed tool registry with approvals and audit, encrypted provider settings, backup/validate/test-restore/live-restore, rate limiting, security headers, per-user isolation. |

The web app has 15 pages: Dashboard, Chat, Agent Workspace, Research, Document Studio, Coding Studio, Website Builder, Data Intelligence, Memory, Background Tasks,
Tools Registry, Provider Settings, Database Management, Backup and Restore, Account Settings.

NEXORA never fabricates model output: with no model connected it says so, and unavailable capabilities (OCR, code sandbox, search provider) are reported as unavailable.

## Install (Windows 11)

Prerequisites: Python 3.10-3.13 (tick "Add python.exe to PATH") and Node.js 22.12+ (22 LTS). Optional: Ollama (local AI), Tesseract (OCR).

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\setup.ps1          # venv, dependencies, .env, web app build, database
.\run.ps1            # starts the server and opens http://127.0.0.1:8000
```

The first account you register becomes the administrator. For local AI install [Ollama](https://ollama.com), then `ollama pull llama3.2:3b` and
`ollama pull nomic-embed-text` (or `.\setup.ps1 -PullModels`). Details: [INSTALLATION.md](INSTALLATION.md), [WINDOWS_SETUP.md](WINDOWS_SETUP.md), [MODEL_SETUP.md](MODEL_SETUP.md).

Linux/macOS/WSL2: `(cd frontend && npm ci && npm run build)` once, then `./run.sh`.

## Public deployment (Render Free + Neon Free, ₹0)

One Render Free web service serves the built React app and the FastAPI API on a single URL; accounts, chats and memory live in a Neon Free PostgreSQL database.
Follow **[DEPLOY_RENDER_NEON.md](DEPLOY_RENDER_NEON.md)** (Windows 11, beginner level). Exact settings: build `bash render-build.sh`, start `python -m nexora`, health check `/api/health`; a `render.yaml` Blueprint lists the same values.

**Not available or limited on Render Free:** local Ollama (Render cannot reach your PC; use an optional OpenAI-compatible cloud provider), the code sandbox (no bubblewrap, so Coding Studio execution and autonomous builds are disabled), file storage (uploaded originals, Coding/Website/Data files and backup ZIPs live on a disk that is erased on restart, redeploy and sleep), background jobs and schedules (they run only while the service is awake; it sleeps after 15 minutes), OCR, semantic embeddings (lexical fallback) and heavy workloads (512 MB RAM). Details: [KNOWN_ISSUES.md](KNOWN_ISSUES.md). Nothing in this repository has been deployed to Render or Neon by the author; see `DEPLOYMENT_VERIFICATION_REPORT.md` for what was and was not tested.

## Documentation

[DEPLOY_RENDER_NEON](DEPLOY_RENDER_NEON.md) | [INSTALLATION](INSTALLATION.md) | [WINDOWS_SETUP](WINDOWS_SETUP.md) | [USER_GUIDE](USER_GUIDE.md) | [API](API.md) | [ARCHITECTURE](ARCHITECTURE.md) | [DATABASE](DATABASE.md) |
[SECURITY](SECURITY.md) | [TESTING](TESTING.md) | [KNOWN_ISSUES](KNOWN_ISSUES.md) | [TROUBLESHOOTING](TROUBLESHOOTING.md) | [CHANGELOG](CHANGELOG.md) | [RELEASE_NOTES](RELEASE_NOTES.md).
Earlier checkpoint reports are archived, and superseded, in `docs/history/`.

## Verification status (exact figures in [TESTING.md](TESTING.md))

Verified on Linux (Python 3.12, Node 22): the full backend suite on SQLite and on PostgreSQL 16 + pgvector, the OS code sandbox with real bubblewrap, strict TypeScript,
the production build, 27 UI tests against a real backend, and clean-install and restart-persistence checks on both databases.
**Not verifiable in the build environment, so not claimed:** running the PowerShell scripts on a real Windows 11 machine, a real browser, real Ollama model output, and Tesseract OCR.
See [KNOWN_ISSUES.md](KNOWN_ISSUES.md); on your PC run `.\check-environment.ps1` and `.\windows-integration.ps1`.
