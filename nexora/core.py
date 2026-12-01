"""Config + persistence: SQLAlchemy Core over SQLite (default) or PostgreSQL, schema managed by Alembic migrations (data-preserving)."""
import os, re, threading, time
from pathlib import Path
from sqlalchemy import create_engine, event, text

ROOT = Path(__file__).resolve().parent.parent
# Windows setup creates .env from .env.example. Load it without overriding explicit
# process environment variables (PowerShell session values always take precedence).
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=False)
except ImportError:
    pass  # requirements.txt installs python-dotenv; environment variables still work without it.
E = os.environ.get

def normalize_db_url(url):
    """Neon (and most hosts) hand out `postgresql://user:pw@host/db?sslmode=require`. SQLAlchemy would pick the psycopg2 driver for that, which is not installed
    (the project uses psycopg 3), so rewrite the scheme. `postgres://` is accepted too. Anything else (sqlite:///..., an explicit +driver) is left alone."""
    url = (url or "").strip()
    for old in ("postgresql://", "postgres://"):
        if url.startswith(old): return "postgresql+psycopg://" + url[len(old):]
    return url

def env_cfg():
    """Environment-only configuration (used to bootstrap the database connection; must never touch the database)."""
    db = E("NEXORA_DB", str(ROOT / "data" / "nexora.db"))
    return dict(
        db=db, db_url=normalize_db_url(E("NEXORA_DATABASE_URL")) or "sqlite:///" + Path(db).as_posix(),
        workspace=E("NEXORA_WORKSPACE", str(ROOT / "workspace")),
        ollama_url=E("OLLAMA_URL", "http://localhost:11434"), ollama_model=E("OLLAMA_MODEL", "llama3.2"),
        embed_model=E("OLLAMA_EMBED_MODEL", "nomic-embed-text"),
        allow_reg=E("NEXORA_ALLOW_REGISTRATION", "true").lower() == "true",
        ext_enabled=E("NEXORA_ENABLE_EXTERNAL", "false").lower() == "true",
        ext_url=E("NEXORA_EXTERNAL_URL", ""), ext_key=E("NEXORA_EXTERNAL_KEY", ""), ext_model=E("NEXORA_EXTERNAL_MODEL", ""))

_OVR = {"ollama_url": "ollama_url", "ollama_model": "ollama_model", "embed_model": "embed_model",
        "ext_enabled": "external_enabled", "ext_url": "external_url", "ext_model": "external_model", "ext_key": "external_key"}   # cfg key -> app_settings key
_ovr_cache = {"t": 0.0, "url": None, "v": {}}
_in_ovr = threading.local()

def invalidate_settings(): _ovr_cache["t"] = 0.0

def _overrides():
    """Server-wide settings saved through the Provider Settings page (app_settings table); they take precedence over the environment."""
    url = env_cfg()["db_url"]
    if getattr(_in_ovr, "busy", False): return {}
    if _ovr_cache["url"] == url and time.time() - _ovr_cache["t"] < 3: return _ovr_cache["v"]
    _in_ovr.busy = True
    try:
        v = {}
        try:
            for r in rows("SELECT key,value,secret FROM app_settings"):
                if r["secret"]:
                    from . import secrets_store
                    try: v[r["key"]] = secrets_store.decrypt(r["value"]) if r["value"] else ""
                    except secrets_store.SecretError: v[r["key"]] = ""
                else: v[r["key"]] = r["value"]
        except Exception: v = {}      # table not migrated yet / database unavailable: fall back to the environment
        _ovr_cache.update(t=time.time(), url=url, v=v); return v
    finally: _in_ovr.busy = False

def cfg():
    c = env_cfg(); o = _overrides()
    for ck, sk in _OVR.items():
        if sk in o and o[sk] != "":
            c[ck] = (o[sk] == "true") if ck == "ext_enabled" else o[sk]
    if "external_enabled" in o and o["external_enabled"] != "": c["ext_enabled"] = o["external_enabled"] == "true"
    return c

def now(): return time.strftime("%Y-%m-%d %H:%M:%S")

_engines, _migrated, _pgv, _lock = {}, set(), {}, threading.Lock()

def head_revision():
    """The newest Alembic revision shipped in ./migrations (what a fully migrated database must report)."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    c = Config(); c.set_main_option("script_location", str(ROOT / "migrations")); return ScriptDirectory.from_config(c).get_current_head()

def migrate(e):
    from alembic import command
    from alembic.config import Config
    c = Config(); c.set_main_option("script_location", str(ROOT / "migrations"))
    with e.begin() as conn:
        c.attributes["connection"] = conn
        command.upgrade(c, "head")

def _pg_engine_args():
    """PostgreSQL pool settings suited to a serverless database (Neon scales its compute to zero and drops idle connections):
    pre-ping discards dead connections, recycle keeps pooled ones young, a small pool stays far below the free plan's connection limit,
    a connect timeout covers a cold start, and server-side prepared statements are off so the same code also works through PgBouncer (-pooler hosts)."""
    def n(name, d):
        try: return max(1, int(E(name, d)))
        except ValueError: return int(d)
    return dict(pool_pre_ping=True, pool_size=n("NEXORA_DB_POOL_SIZE", "5"), max_overflow=n("NEXORA_DB_MAX_OVERFLOW", "5"), pool_recycle=n("NEXORA_DB_POOL_RECYCLE", "240"),
                pool_timeout=n("NEXORA_DB_POOL_TIMEOUT", "30"), connect_args={"connect_timeout": n("NEXORA_DB_CONNECT_TIMEOUT", "20"), "prepare_threshold": None})

def engine():
    url = env_cfg()["db_url"]
    with _lock:
        if url not in _engines:
            if url.startswith("sqlite"):
                Path(url.split("///", 1)[1]).parent.mkdir(parents=True, exist_ok=True)
                _engines[url] = create_engine(url, pool_pre_ping=True, connect_args={"timeout": 30})   # WAL: API threads and background workers write concurrently
                event.listen(_engines[url], "connect", lambda con, _r: con.execute("PRAGMA journal_mode=WAL"))
            else: _engines[url] = create_engine(url, **_pg_engine_args())
        if url not in _migrated:
            migrate(_engines[url]); _migrated.add(url)
            if _engines[url].dialect.name == "postgresql":
                with _engines[url].connect() as c:
                    _pgv[url] = c.execute(text("SELECT udt_name FROM information_schema.columns WHERE table_name='memory' AND column_name='embedding'")).scalar() == "vector"
    return _engines[url]

def is_pg(): return engine().dialect.name == "postgresql"
def has_pgvector(): engine(); return _pgv.get(env_cfg()["db_url"], False)

_NOID = {"sessions", "user_settings", "app_settings", "tool_permissions"}        # tables without an `id` column (INSERT ... RETURNING id would fail)
def _tr(sql, a):
    p, i = {}, [0]
    def rep(_): k = f"p{i[0]}"; p[k] = a[i[0]]; i[0] += 1; return ":" + k
    out = re.sub(r"\?", rep, sql)
    return (re.sub(r"\bLIKE\b", "ILIKE", out) if is_pg() else out), p

def run(sql, a=()):
    s, p = _tr(sql, a); m = re.match(r"\s*INSERT\s+INTO\s+(\w+)", sql, re.I)
    with engine().begin() as c:
        if m and m.group(1).lower() not in _NOID: return c.execute(text(s + " RETURNING id"), p).scalar()
        c.execute(text(s), p)

def run_count(sql, a=()):
    """Execute an UPDATE/DELETE and return the number of affected rows (used for atomic compare-and-set claims)."""
    s, p = _tr(sql, a)
    with engine().begin() as c: return c.execute(text(s), p).rowcount

def run_many(sql, seq):
    """One statement for many parameter tuples, in a single transaction."""
    if not seq: return
    s, _ = _tr(sql, seq[0])
    with engine().begin() as c: c.execute(text(s), [_tr(sql, a)[1] for a in seq])

def rows(sql, a=()):
    s, p = _tr(sql, a)
    with engine().connect() as c: return [dict(r) for r in c.execute(text(s), p).mappings()]

def db_info():
    e = engine(); u = e.url
    d = {"dialect": e.dialect.name, "revision": rows("SELECT version_num v FROM alembic_version")[0]["v"], "pgvector": has_pgvector()}
    if e.dialect.name == "postgresql": d.update(database=f"{u.host}:{u.port}/{u.database}", server=rows("SELECT version() v")[0]["v"].split(",")[0])
    else:
        import sqlite3; d.update(database=Path(u.database or "").name, sqlite=sqlite3.sqlite_version)
    return d
