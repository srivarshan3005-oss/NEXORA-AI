"""Restart + persistence: runs scripts/persistence_check.py (real server process, stopped and started again on the same database)."""
import os, subprocess, sys
from pathlib import Path
import pytest
ROOT = Path(__file__).resolve().parent.parent
def run(*extra):
    env = {k: v for k, v in os.environ.items() if k not in ("NEXORA_TEST_DATABASE_URL", "NEXORA_DATABASE_URL", "NEXORA_DB", "NEXORA_WORKSPACE")}
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "persistence_check.py"), *extra], cwd=ROOT, capture_output=True, text=True, timeout=300, env=env)
def test_data_survives_server_restart_sqlite():
    r = run(); assert r.returncode == 0 and '"ok": true' in r.stdout, r.stdout[-3000:] + r.stderr[-1500:]
@pytest.mark.skipif(not os.environ.get("NEXORA_TEST_DATABASE_URL"), reason="set NEXORA_TEST_DATABASE_URL to also test restart persistence on PostgreSQL")
def test_data_survives_server_restart_postgresql():
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    u = make_url(os.environ["NEXORA_TEST_DATABASE_URL"]); adm = create_engine(u.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with adm.connect() as k: k.execute(text("DROP DATABASE IF EXISTS nexora_persist_iso WITH (FORCE)")); k.execute(text("CREATE DATABASE nexora_persist_iso"))
    iso = create_engine(u.set(database="nexora_persist_iso"), isolation_level="AUTOCOMMIT")
    with iso.connect() as k: k.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    iso.dispose()
    try: r = run("--database-url", u.set(database="nexora_persist_iso").render_as_string(hide_password=False)); assert r.returncode == 0 and '"database": "postgresql"' in r.stdout and '"ok": true' in r.stdout, r.stdout[-3000:] + r.stderr[-1500:]
    finally:
        with adm.connect() as k: k.execute(text("DROP DATABASE IF EXISTS nexora_persist_iso WITH (FORCE)"))
