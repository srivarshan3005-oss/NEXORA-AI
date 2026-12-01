# Database (v0.7.0, schema revision 0006)
## Backends
- **SQLite** (default): `data/nexora.db` (`NEXORA_DB`), WAL mode. Semantic memory stores JSON vectors and computes cosine similarity in Python.
- **PostgreSQL 14+**: set `NEXORA_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST:5432/DBNAME`. With the **pgvector** extension, memory search runs inside the database (`<=>` cosine distance); without it the schema falls back to a text column and Python cosine automatically.
## PostgreSQL + pgvector setup
Create a database and user; as a superuser run once `CREATE EXTENSION vector;` in that database (a non-superuser app user cannot, and the migration then uses the non-vector fallback). Start the app: migrations run automatically. Manual: `alembic upgrade head` (same environment variables). Verified on PostgreSQL 16.15 + pgvector 0.6.0 on Linux only; installation on Windows is untested.
## Neon (hosted PostgreSQL)

Set `NEXORA_DATABASE_URL` to the string Neon gives you (`postgresql://...?sslmode=require`); NEXORA rewrites the scheme to `postgresql+psycopg://`. The engine uses pre-ping, a 240 s recycle, a pool of 5 (+5 overflow), a 20 s connect timeout and no server-side prepared statements (safe through PgBouncer). Tune with `NEXORA_DB_POOL_SIZE`, `NEXORA_DB_MAX_OVERFLOW`, `NEXORA_DB_POOL_RECYCLE`, `NEXORA_DB_POOL_TIMEOUT`, `NEXORA_DB_CONNECT_TIMEOUT`. In production, startup retries the first connection while a suspended compute wakes. Migrations run automatically (`alembic upgrade head` does the same by hand). Verified against local PostgreSQL 16 + pgvector only; Neon itself is not verified. See [DEPLOY_RENDER_NEON.md](DEPLOY_RENDER_NEON.md).

## Migrations (`migrations/`)
- `0001` baseline: creates missing tables/indexes, adds missing columns to existing ones, never alters or drops data (a v0.1/v0.2 SQLite file is adopted in place; test-covered).
- `0002` semantic memory: `memory.embedding` (`vector` with pgvector, text otherwise), `memory.emb_model`, `user_settings`.
- Downgrades are intentionally unsupported (they would destroy user data). No backup/restore tooling exists yet: back up before upgrading.
- Fresh PostgreSQL databases get a foreign key `messages.conv_id -> conversations.id ON DELETE CASCADE`; upgraded SQLite files do not (SQLite cannot add it in place).
## Semantic memory
Embeddings come from an Ollama embedding model (`OLLAMA_EMBED_MODEL`, default `nomic-embed-text`) when available, otherwise from a built-in hashed word/trigram vector. **The fallback is lexical (word-form overlap), not semantic**; `/api/memory/status` reports which one is active. Each memory records its embedding model; rows made by another provider are re-embedded automatically on the next search (or `POST /api/memory/reindex`). Search is exact (no ANN index). Relevance cut-offs (0.2 lexical, 0.4 model) are untuned defaults. All queries are scoped by user. Users can switch memory off (`PUT /api/settings {"memory_enabled": false}`).

## Migration 0004 — Research Engine

`research_projects` stores each user's question, provider, JSON plan, status and final report. `research_sources` stores provider-derived URL/title/snippet/date plus bounded extracted page text, content hash and retrieval error. `research_events` stores per-project lifecycle events. All API reads filter by both project ID and authenticated user ID. Research project/source/event rows are durable in SQLite and PostgreSQL via the existing SQLAlchemy Core adapter. Migration revision after the Research Engine schema is `0004`; the Research worker revision is `0005`; the current head is `0006` (below).

## Migration 0005 — Research worker coordination

Migration `0005_research_worker_leases.py` adds a durable `cancel_requested` flag and `lease_owner` / `lease_until` fields. A partial unique index prevents duplicate active work for the same user, provider and submitted question while allowing completed work to be repeated. Workers atomically claim queued or expired jobs; the API periodically resubmits queued and expired work. This coordinates research jobs across API processes but is not a replacement for a dedicated distributed queue. Back up the database before upgrading; downgrade remains intentionally unsupported.

## Workspace files

Migration 0006 (below) is the only schema change since. Data Intelligence uploads and Website Builder project files are stored under per-user workspace directories rather than in SQL tables. `/api/database/status` returns the active dialect and Alembic revision. Use the Backup and Restore page (or `/api/backups`) for backups and restores; do not manually overwrite a live SQLite database file while the application is running.

## Migration 0006 - platform completion

`0006_platform.py` is purely additive and idempotent: no data is altered or dropped, and downgrade is intentionally unsupported. It creates `app_settings` (runtime settings; secret values are
stored encrypted), `doc_pages`, `doc_chunks`, `doc_analyses` (Document Studio), `projects`, `project_changes`, `project_runs` (Coding Studio), `bg_tasks`, `bg_task_logs` (background tasks),
`tool_permissions`, `tool_audit` (tool registry), and adds nullable/defaulted columns to `agent_jobs`, `conversations`, `messages`, `sessions`, `memory` and `documents`.
Run `python -c "from nexora import core; print(core.head_revision())"` to print the head shipped in `./migrations`.

## Backup and restore

Backups are logical ZIP archives (JSONL tables + workspace files + SHA-256 manifest) that work across SQLite and PostgreSQL. They can be validated, trial-restored into a disposable database, and
restored live (admin only, typed confirmation `RESTORE <backup id>`, a validated safety backup first, automatic rollback on failure). Only *scheduled* backups are pruned automatically
(`NEXORA_BACKUP_KEEP`, default 20). Secret settings (provider API keys) are blanked inside backups; a restore keeps the secrets already stored in the live system, so re-enter them after restoring onto a new installation.
