# NEXORA AI architecture

## Runtime layers

- **FastAPI (`nexora/main.py`)**: authenticated APIs, owner scoping, lifecycle recovery, static frontend serving and audit events.
- **Identity (`nexora/auth.py`)**: PBKDF2-HMAC-SHA256 password hashes (600,000 iterations, self-describing format; older 200,000-iteration hashes are upgraded transparently at next login), hashed bearer tokens, expiry, login throttling and audit.
- **Persistence (`nexora/core.py`, `migrations/`)**: SQLAlchemy Core adapter for SQLite/PostgreSQL and Alembic migrations 0001–0006.
- **Model gateway (`nexora/gateway.py`)**: Ollama-first local HTTP API and explicit optional external compatible endpoint. Built-in mode is tools-only, not a language model.
- **Agent orchestration (`nexora/agents.py`)**: dependency-aware parallel specialist DAG, durable job/event records, controls, checkpointing and synthesis.
- **Research (`nexora/research/`)**: fixed search provider adapters → URL/DNS policy → pinned socket retrieval → extraction → provenance → evidence classification/conflict candidates → optional Ollama synthesis → Markdown/PDF reports.
- **Platform modules**: `docstudio.py` (documents), `coding.py` + `sandbox.py` (projects, OS sandbox), `dataint.py` (data), `websites.py`, `bgtasks.py` (leased background workers), `toolreg.py` (tool registry, approvals, audit), `backup.py`, `provider_settings.py` + `secrets_store.py` (encrypted settings), `security.py` (rate limits, headers, CORS), `memory.py`.
- **Frontend (`frontend/`)**: React/TypeScript SPA with 15 code-split pages, built to `frontend/dist` and served by FastAPI (strict CSP, no inline scripts). The static fallback pages remain if it is not built.

## Autonomous development engine and agent tools (0.7.0)

`nexora/devengine.py` registers the background task kind `dev_build`. Stages (`analyze, scaffold, generate, test_gate, verify, regression, finish`) are checkpointed in the task row, so a crashed or restarted
process resumes at the first unfinished stage without re-planning or creating a second project. All file writes go through the Coding Studio write path (path validation, size limits, change history, revert);
all execution goes through `coding.run_in_sandbox` (fail-closed). `bgtasks.Failed` marks a permanent, non-retried failure that still carries the report. Creation is validated by the task kind's `validate` hook
(parameters, sandbox availability, at most 2 active builds per user) for every creation path.

Agents (`nexora/agents.py`) may request registry tools: a model reply of `{"tool_calls": [...]}` is checked against the per-agent default-deny allowlist (`REGISTRY_TOOLS`, read-only tools only), executed as the job owner through
`toolreg.execute` (schema validation, per-user switches, audit), limited to 3 calls and one round, and the results are fed back as untrusted data. Denied and failed calls are returned to the model, never raised.

## Research data flow

1. Authenticated user submits a question and provider.
2. Planner stores three query angles and relevant specialist-role assignments.
3. Fixed search adapter returns actual search results. URLs are validated and deduplicated; snippets are discovery leads only.
4. For each page, URL parsing and DNS resolution reject non-public destinations. All DNS answers must be global. The retrieval transport connects directly to a validated IP; HTTPS certificate/SNI verification uses the original hostname. Redirects are followed manually and the entire validation/pinning process repeats at every hop.
5. Retrieval enforces default-port policy, redirect count, content types, bounded DNS/connect/read/total timeout and a 1.5 MB response cap. Text extraction removes active/instruction-like HTML elements.
6. Full-page text is passed to Ollama as untrusted JSON-encoded evidence data; page instructions are explicitly not instructions to the model. If Ollama is unavailable, no synthesis is invented.
7. Claim matching uses weighted token coverage and numeric agreement. Each claim is labelled direct-evidence candidate, inference or unsupported. Snippets cannot support claims. Model-generated citation tokens are discarded; application-generated evidence links refer only to stored full-page source IDs.
8. Numeric differences with shared subject vocabulary are marked as possible conflicts with contexts, never asserted as definitive contradictions.
9. Project/source/event records persist in the database. Cancellation is durable; active duplicate work is constrained; atomic expiring worker leases coordinate claims across API processes; a periodic recovery loop resubmits queued and expired work.
10. Reports distinguish retrieved full-page sources (citation eligible) from search-only leads. Markdown and PDF exports preserve those distinctions.

## Trust boundaries and limitations

Search results and all page text are untrusted. Removing HTML script/style/form-like elements and explicit prompt boundaries reduce prompt-injection risk but do not prove model immunity. Evidence and conflict detection are heuristics, not semantic entailment or authoritative fact-checking. Search-provider endpoints are fixed configuration; user-controlled page URLs use pinned retrieval. Worker leases coordinate research jobs but are not a general-purpose durable queue. Operational egress firewalling, rate limits, monitoring and Windows/production validation remain necessary before public deployment.


## Windows 11 integration diagnostics

Native Windows setup is driven by `windows-integration.ps1`. The Python diagnostic script runs isolated SQLite migration/memory checks, probes Ollama and optionally generates a real response, performs one live DuckDuckGo query and bounded full-page retrieval, optionally tests Brave, verifies PostgreSQL migrations/pgvector when given a disposable test URL, and invokes the React production build. The opt-in `windows-live-workflows.ps1` creates a temporary SQLite database to run the actual 12-agent DAG and a Research project through real Ollama/search integrations. These scripts report independent statuses; unavailable services are never counted as passes.

## Data and website storage

`nexora/studios.py` stores uploaded data and website projects below `NEXORA_WORKSPACE/<user-id>/data` and `.../websites`. IDs are opaque UUID hex strings, path resolution is constrained to the user/project root, CSV/XLSX profiling runs against actual uploaded rows, and website source generation calls the existing Ollama gateway. No SQL migration was needed. Generated preview content is rendered by the React UI in an iframe with an opaque sandbox origin and restrictive CSP; this is not an OS-level sandbox.
