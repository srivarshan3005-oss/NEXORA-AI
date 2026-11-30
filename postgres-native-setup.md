# Native PostgreSQL + pgvector on Windows 11 (no Docker)

Use a dedicated disposable development/test database. Never use a production database for integration tests.

1. Install PostgreSQL for Windows from the official PostgreSQL installer: https://www.postgresql.org/download/windows/ . Keep the default service and port `5432` unless you have a reason to change them.
2. Install pgvector for the same PostgreSQL major version using the pgvector Windows build/instructions: https://github.com/pgvector/pgvector . The extension must be installed on the server before `CREATE EXTENSION vector` can succeed.
3. In SQL Shell (`psql`) or pgAdmin, create a dedicated user and database:

```sql
CREATE USER nexora_dev WITH PASSWORD 'REPLACE_WITH_A_LOCAL_STRONG_PASSWORD';
CREATE DATABASE nexora_dev OWNER nexora_dev;
```

4. Verify the extension is available in that database:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
SELECT extversion FROM pg_extension WHERE extname = 'vector';
```

5. In PowerShell, set the disposable test URL for this session (URL-encode special characters in the password):

```powershell
$env:NEXORA_TEST_DATABASE_URL = 'postgresql+psycopg://nexora_dev:YOUR_PASSWORD@127.0.0.1:5432/nexora_dev'
```

6. Run the NEXORA integration check and PostgreSQL tests:

```powershell
.\.venv\Scripts\python.exe scripts\windows_integration_check.py --postgres-url $env:NEXORA_TEST_DATABASE_URL --report windows-integration-report.json
$env:NEXORA_DATABASE_URL = $env:NEXORA_TEST_DATABASE_URL
.\.venv\Scripts\python.exe -m pytest -q tests\test_postgres.py
```

The app's Alembic migration chain is applied by NEXORA at startup. The diagnostic applies migrations through the current head revision (`0006`) and verifies the memory embedding column is PostgreSQL `vector`. If the extension is unavailable or the database user lacks permission, the migration intentionally falls back to text/JSON embeddings; the PostgreSQL+pgvector check must then be reported as failed, not passed.
