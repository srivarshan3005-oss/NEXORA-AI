"""Hosted-deployment support (Render Free + Neon Free).

Everything here is inert for a normal local install: it only acts when NEXORA_ENV=production (or the specific variable named in each function is set).

* validate_startup()  - refuse to start a production instance that would silently lose data or run insecurely (missing NEXORA_SECRET_KEY, SQLite on a
                        disk that Render erases, ...), with a message that tells the operator exactly which variable to set.
* ensure_admin()      - create the first administrator from NEXORA_ADMIN_USERNAME / NEXORA_ADMIN_PASSWORD, so a public URL is never "first visitor becomes admin".
* wait_for_database() - Neon scales its compute to zero; the first connection after a pause can take seconds. Retry instead of crashing at boot.
* touch()/db_may_sleep() - NEXORA_IDLE_DB_SLEEP_SECONDS>0 lets the periodic background loops stop querying the database while nobody uses the app, so Neon
                        can suspend its compute (and stop consuming free CU-hours) while the web service is still awake.
* info()              - honest, read-only description of what this deployment can and cannot do (served at GET /api/deployment).
"""
import logging, os, time
from .core import E

log = logging.getLogger("nexora.deploy")


def production() -> bool:
    return E("NEXORA_ENV", "").strip().lower() == "production"


# ------------------------------------------------------------------ idle gating
_last_activity = [time.monotonic()]


def touch():
    """Record user-driven API activity (called by the security middleware for authenticated-style /api/ traffic, never for /api/health)."""
    _last_activity[0] = time.monotonic()


def idle_window() -> int:
    try:
        return max(0, int(E("NEXORA_IDLE_DB_SLEEP_SECONDS", "0") or 0))
    except ValueError:
        return 0


def db_may_sleep() -> bool:
    """True when idle gating is enabled and no API request arrived within the window. Callers must ALSO check that they have no work in flight."""
    n = idle_window()
    return n > 0 and (time.monotonic() - _last_activity[0]) > n


# ------------------------------------------------------------------ startup validation
def validate_startup():
    """Raise RuntimeError for unsafe production configuration. No-op outside production."""
    if not production():
        return
    problems = []
    key = E("NEXORA_SECRET_KEY", "")
    if not key:
        problems.append("NEXORA_SECRET_KEY is not set. Without it the encryption key is written to the server disk, which Render erases on every restart, "
                        "so saved provider keys could never be decrypted again. Generate one: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\"")
    else:
        try:
            from cryptography.fernet import Fernet
            Fernet(key.encode())
        except Exception:
            problems.append("NEXORA_SECRET_KEY is not a valid Fernet key.")
    url = E("NEXORA_DATABASE_URL", "")
    allow_sqlite = E("NEXORA_ALLOW_SQLITE_IN_PRODUCTION", "").lower() == "true"   # local rehearsal only; never set on Render
    if not url and not allow_sqlite:
        problems.append("NEXORA_DATABASE_URL is not set. Production needs the Neon PostgreSQL connection string; SQLite on Render's disk would be erased on every restart.")
    elif url.startswith("sqlite") and not allow_sqlite:
        problems.append("NEXORA_DATABASE_URL points at SQLite, which is lost whenever Render restarts the service. Use the Neon PostgreSQL URL.")
    if problems:
        raise RuntimeError("Refusing to start in NEXORA_ENV=production:\n - " + "\n - ".join(problems))
    if E("NEXORA_TRUST_PROXY", "false").lower() == "true" and not E("NEXORA_CLIENT_IP_HEADER", ""):
        log.warning("NEXORA_TRUST_PROXY=true without NEXORA_CLIENT_IP_HEADER trusts the first X-Forwarded-For value, which a client can forge. "
                    "On Render set NEXORA_CLIENT_IP_HEADER=cf-connecting-ip.")


def wait_for_database(attempts=8, first_delay=2.0, max_delay=15.0):
    """Open (and migrate) the database, retrying while a Neon compute wakes up. Re-raises the last error when every attempt failed."""
    from . import core
    delay, last = first_delay, None
    for i in range(1, attempts + 1):
        try:
            core.engine()
            core.rows("SELECT 1 x")
            return i
        except Exception as e:  # noqa: BLE001 - any connection-level failure is retried
            last = e
            log.warning("database not ready (attempt %d/%d): %s", i, attempts, type(e).__name__)
            for eng in list(core._engines.values()):
                try: eng.dispose()
                except Exception: pass
            core._engines.clear(); core._migrated.clear()   # a half-built engine must not be reused
            time.sleep(delay); delay = min(max_delay, delay * 1.7)
    raise RuntimeError(f"database unreachable after {attempts} attempts: {type(last).__name__}") from last


# ------------------------------------------------------------------ first administrator
def ensure_admin():
    """If NEXORA_ADMIN_USERNAME and NEXORA_ADMIN_PASSWORD are both set and no account exists yet, create the administrator.
    Returns True when an account was created. Never changes or overwrites an existing account, so removing the variables afterwards is safe."""
    name, pw = E("NEXORA_ADMIN_USERNAME", "").strip().lower(), E("NEXORA_ADMIN_PASSWORD", "")
    if not name and not pw:
        return False
    import re
    from . import auth
    from .core import now, rows, run
    if not (3 <= len(name) <= 32 and re.fullmatch(r"[A-Za-z0-9_.-]+", name)) or not (8 <= len(pw) <= 200):
        raise RuntimeError("NEXORA_ADMIN_USERNAME must be 3-32 letters/digits/._- and NEXORA_ADMIN_PASSWORD 8-200 characters.")
    if rows("SELECT 1 FROM users LIMIT 1"):
        return False
    uid = run("INSERT INTO users(username,pw_hash,role,created) VALUES(?,?,?,?)", (name, auth.hash_pw(pw), "admin", now()))
    for t in ("conversations", "notes", "tasks", "usage"):
        run(f"UPDATE {t} SET user_id=? WHERE user_id=0", (uid,))
    auth.audit(uid, "bootstrap_admin", "created from environment")
    log.info("administrator account '%s' created from environment variables", name)
    return True


def first_account_blocked() -> bool:
    """In production the very first account may only come from ensure_admin(); open 'first visitor becomes administrator' is refused."""
    return production() and E("NEXORA_ALLOW_FIRST_VISITOR_ADMIN", "").lower() != "true"


# ------------------------------------------------------------------ honest capability report
def info() -> dict:
    from . import sandbox, security
    from .core import cfg
    c = cfg(); sb = sandbox.status()
    prod = production()
    return {
        "environment": "production" if prod else "local",
        "ephemeral_storage": E("NEXORA_EPHEMERAL_STORAGE", "true" if prod else "false").lower() == "true",
        "ephemeral_note": ("Uploaded originals, Coding Studio projects, Website Builder projects, Data Intelligence files and backup ZIPs are stored on this server's disk, "
                           "which Render erases on every restart, redeploy and idle spin-down. Database rows (chats, memory, extracted document text) are kept in PostgreSQL. "
                           "Download backups you want to keep.") if E("NEXORA_EPHEMERAL_STORAGE", "true" if prod else "false").lower() == "true" else "",
        "code_sandbox_available": bool(sb["available"]),
        "registration_open": bool(c["allow_reg"]),
        "default_provider": E("NEXORA_DEFAULT_PROVIDER", "auto"),
        "idle_db_sleep_seconds": idle_window(),
        "client_ip_header": security.client_ip_header() or "tcp-peer",
    }
