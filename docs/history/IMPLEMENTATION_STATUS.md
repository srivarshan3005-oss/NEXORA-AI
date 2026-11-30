# Implementation status — NEXORA AI

| Area | Status | Evidence / limitation |
|---|---|---|
| Accounts, sessions, audit, isolation | Implemented | Existing owner-scoped API tests pass |
| Chat and Ollama gateway | Implemented; live dependency pending | Live Ollama connection refused here |
| SQLite persistence and Alembic | Implemented | Migrations 0001–0005 applied by tests |
| PostgreSQL + pgvector | Implemented path; not live-verified | No test database URL; driver/vector package absent |
| 12-agent orchestration | Implemented | Existing DAG/job regression tests; live model execution unavailable |
| Research search-provider interface | Implemented; live providers unverified | Mocked provider tests pass; DDG DNS failed; Brave key absent |
| Source retrieval / SSRF | Hardened | DNS resolution, IP classification, direct socket pinning, TLS hostname verification, redirect revalidation and limits; regression tests pass |
| Prompt-injection boundary | Hardened at synthesis boundary | Retrieved page text treated as untrusted data; not a formal model isolation guarantee |
| Evidence/citations | Improved heuristic | Full-page-only evidence; weighted lexical matching; numeric agreement; snippet leads separated; not semantic fact-checking |
| Publication/retrieval provenance | Implemented | Publication metadata when present; retrieval timestamp and content hash persisted |
| Conflicting-source analysis | Heuristic candidate detection | Numeric disagreement with shared subject terms and contexts; human review required |
| Persistent research jobs | Improved | DB cancellation flags, dedupe index, expiring leases, retry endpoint and periodic recovery; not a distributed queue |
| Research Markdown export | Implemented | Regression/API tests passed |
| Research PDF export | Implemented | ReportLab local smoke test passed; API export test passed |
| React Research workspace | Source integrated | Retry/cancel and search-lead/full-page labels added; production build blocked by npm install timeout |
| Windows 11 integration preparation | Scripts/runbook prepared; target machine unverified | `windows-integration.ps1`, `windows-live-workflows.ps1`, JSON diagnostic script and native PostgreSQL guide added; must run on the user laptop |
| Advanced Document Studio | Not started | Explicitly gated on Research Engine live integration completion |
| Other product studios and backup/restore | Not implemented | Roadmap items |

Latest local Python regression after Windows integration tooling and PostgreSQL test addition: **102 passed, 30 skipped, 0 failed**. The 30 skips are 1 live Ollama, 6 PostgreSQL and 23 sandbox tests (bubblewrap unavailable). React build, live web search, Brave and PostgreSQL+pgvector are not verified. NEXORA AI remains a development milestone, not a complete or production-certified product.

## Windows integration preparation

The native Windows 11 runbook and scripts are present (`WINDOWS_11_INTEGRATION.md`, `windows-integration.ps1`, `windows-live-workflows.ps1`, `scripts/windows_integration_check.py`, `postgres-native-setup.md`). They are source-reviewed and Python-compiled, but not executed on Windows. Actual Ollama inference, 12-agent execution, live research, PostgreSQL+pgvector and React production build remain user-laptop verification gates.

- `.env` configuration loading: implemented using `python-dotenv`; explicit process environment values override file values. Windows diagnostic now tests actual chat and embedding inference and records semantic-memory persistence/retrieval as model-backed or degraded lexical fallback.

## Prompt 1 recovery and baseline hardening (2026-11-26)

- Supplied ZIP integrity verified; 73 archive entries. Untouched archive copy retained in the working recovery directory.
- Full project file inventory completed. No live database file was present in the supplied archive.
- Baseline and post-change Python suite: **102 passed, 30 skipped, 0 failed**. Python compilation passed.
- Runtime Python dependencies and frontend package declarations are now exact-version pinned; frontend dependency installation/build remains unverified because npm package-lock generation timed out in this environment.
- Added `BASELINE_REPORT.md`, `INSTALLATION.md`, `USER_GUIDE.md`, `MODEL_SETUP.md`, and `TROUBLESHOOTING.md`.

### Prompt 1 remains incomplete

The supplied checkpoint does not yet demonstrate all master-prompt requirements. In particular, the React UI does not expose the complete chat/history/memory/tool/provider-settings experience; provider configuration and secure editable credential management need additional implementation; the existing 12-agent role taxonomy differs from the requested names; attachment-to-chat/workspace-context workflows need integration; and live Ollama, web search, PostgreSQL/pgvector, Windows 11 and frontend production build gates remain unverified. These are not marked complete. See `BASELINE_REPORT.md` and `KNOWN_ISSUES.md`.


## Phase 1 verification update (2026-11-26)

The extracted supplied checkpoint was re-tested: **102 passed, 30 skipped, 0 failed**. Python compilation passed. FastAPI startup recovery was moved to a lifespan handler; agent/research recovery remains active at startup and the research recovery loop is signalled at shutdown. This does not complete the outstanding product studios or live integration gates. See `PHASE1_IMPLEMENTATION_STATUS.md`.

## Phase 2 status

See `FINAL_IMPLEMENTATION_STATUS.md` for the full feature matrix. This checkpoint adds tested data/website foundations and selected frontend/API integrations. It does not complete the master product scope. Latest backend test suite: 112 passed, 30 skipped, 0 failed. Frontend production build is blocked because npm dependency installation timed out and no lockfile is present.
