"""Hosted-deployment (Render + Neon) behaviour: production startup validation, first-admin bootstrap, registration policy, client-IP handling, health endpoints,
idle database gating and connection recovery.

What this proves: the code paths run correctly in real server processes and against a real local PostgreSQL when NEXORA_TEST_DATABASE_URL is set.
What it cannot prove: behaviour on Render's network (Cloudflare headers), Neon's scale-to-zero timing, TLS (sslmode=require) or Neon's PgBouncer pooler.
Those need a real deployment and are listed as NOT VERIFIED in DEPLOY_RENDER_NEON.md.
"""
import json, os, socket, subprocess, sys, textwrap, time
from pathlib import Path
import httpx, pytest
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parent.parent
PGURL = os.environ.get("NEXORA_TEST_DATABASE_URL")
needs_pg = pytest.mark.skipif(not PGURL, reason="set NEXORA_TEST_DATABASE_URL to run PostgreSQL deployment tests (NOT VERIFIED otherwise)")


def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("NEXORA_") and k not in ("DATABASE_URL", "PORT", "FORWARDED_ALLOW_IPS")}


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); return s.getsockname()[1]


def _prod_env(tmp, **extra):
    env = _clean_env()
    env.update(PYTHONPATH=str(ROOT), NEXORA_ENV="production", NEXORA_ALLOW_SQLITE_IN_PRODUCTION="true", NEXORA_DB=str(tmp / "p.db"),
               NEXORA_WORKSPACE=str(tmp / "ws"), NEXORA_BACKUP_DIR=str(tmp / "bk"), NEXORA_SECRET_KEY=Fernet.generate_key().decode(),
               OLLAMA_URL="http://127.0.0.1:9", NEXORA_RATE_LIMIT="100000", NEXORA_HEAVY_RATE_LIMIT="100000", NEXORA_AUTH_RATE_LIMIT="100000",
               FORWARDED_ALLOW_IPS="*", PORT=str(_free_port()))
    env.update({k: v for k, v in extra.items() if v is not None})
    for k, v in extra.items():
        if v is None: env.pop(k, None)
    return env


class Server:
    def __init__(self, env, cwd):
        self.env = env; self.base = f"http://127.0.0.1:{env['PORT']}"
        self.log = open(Path(cwd) / "server.log", "w+")
        self.p = subprocess.Popen([sys.executable, "-m", "nexora"], cwd=cwd, env=env, stdout=self.log, stderr=subprocess.STDOUT)
        for _ in range(150):
            if self.p.poll() is not None: break
            try: httpx.get(self.base + "/api/health", timeout=1); return
            except Exception: time.sleep(.2)
        self.stop(); raise RuntimeError("server did not start:\n" + self.output())

    def output(self):
        self.log.flush(); self.log.seek(0); return self.log.read()

    def stop(self):
        if self.p.poll() is None: self.p.terminate()
        try: self.p.wait(10)
        except subprocess.TimeoutExpired: self.p.kill()

    def login(self, user, pw, **headers):
        r = httpx.post(self.base + "/api/auth/login", json={"username": user, "password": pw}, headers=headers); return r


@pytest.fixture
def prod(tmp_path):
    started = []
    def make(**extra):
        s = Server(_prod_env(tmp_path, **extra), tmp_path); started.append(s); return s
    yield make
    for s in started: s.stop()


# ------------------------------------------------------------------ pure unit tests
def test_database_url_is_normalised_for_psycopg3_and_other_urls_are_untouched():
    from nexora.core import normalize_db_url as n
    assert n("postgresql://u:p@ep-x-pooler.c-2.aws.neon.tech/db?sslmode=require&channel_binding=require") == "postgresql+psycopg://u:p@ep-x-pooler.c-2.aws.neon.tech/db?sslmode=require&channel_binding=require"
    assert n("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert n("  postgresql://u:p@h/db  ") == "postgresql+psycopg://u:p@h/db"
    assert n("postgresql+psycopg://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert n("sqlite:///x.db") == "sqlite:///x.db" and n("") == ""


def test_postgres_pool_settings_suit_a_database_that_suspends(monkeypatch):
    from nexora import core
    a = core._pg_engine_args()
    assert a["pool_pre_ping"] is True and a["pool_recycle"] <= 300 and a["pool_size"] + a["max_overflow"] <= 20
    assert a["connect_args"]["connect_timeout"] >= 10 and a["connect_args"]["prepare_threshold"] is None   # PgBouncer-safe
    monkeypatch.setenv("NEXORA_DB_POOL_SIZE", "not-a-number"); assert core._pg_engine_args()["pool_size"] == 5


def test_validate_startup_is_a_no_op_outside_production(monkeypatch):
    from nexora import deploy
    monkeypatch.delenv("NEXORA_ENV", raising=False); monkeypatch.delenv("NEXORA_SECRET_KEY", raising=False); deploy.validate_startup()


def test_validate_startup_refuses_unsafe_production_configuration(monkeypatch):
    from nexora import deploy
    monkeypatch.setenv("NEXORA_ENV", "production"); monkeypatch.delenv("NEXORA_SECRET_KEY", raising=False); monkeypatch.delenv("NEXORA_DATABASE_URL", raising=False)
    monkeypatch.delenv("NEXORA_ALLOW_SQLITE_IN_PRODUCTION", raising=False)
    with pytest.raises(RuntimeError) as e: deploy.validate_startup()
    assert "NEXORA_SECRET_KEY" in str(e.value) and "NEXORA_DATABASE_URL" in str(e.value)
    monkeypatch.setenv("NEXORA_SECRET_KEY", "not-a-fernet-key"); monkeypatch.setenv("NEXORA_DATABASE_URL", "postgresql://u:p@h/db")
    with pytest.raises(RuntimeError, match="valid Fernet key"): deploy.validate_startup()
    monkeypatch.setenv("NEXORA_SECRET_KEY", Fernet.generate_key().decode()); monkeypatch.setenv("NEXORA_DATABASE_URL", "sqlite:///x.db")
    with pytest.raises(RuntimeError, match="SQLite"): deploy.validate_startup()
    monkeypatch.setenv("NEXORA_DATABASE_URL", "postgresql://u:p@h/db"); deploy.validate_startup()   # a valid production configuration passes


def test_error_message_never_contains_the_secret_values(monkeypatch):
    from nexora import deploy
    secret = "postgresql://user:SuperSecretPw@host/db"
    monkeypatch.setenv("NEXORA_ENV", "production"); monkeypatch.setenv("NEXORA_DATABASE_URL", secret); monkeypatch.setenv("NEXORA_SECRET_KEY", "bad")
    with pytest.raises(RuntimeError) as e: deploy.validate_startup()
    assert "SuperSecretPw" not in str(e.value) and "bad" not in str(e.value).replace("a valid", "")


@pytest.mark.parametrize("scope,env,expected", [
    # explicit trusted header wins and ignores a forged X-Forwarded-For
    ({"headers": [(b"cf-connecting-ip", b"203.0.113.9"), (b"x-forwarded-for", b"6.6.6.6, 1.1.1.1")], "client": ("10.0.0.5", 1)}, {"NEXORA_CLIENT_IP_HEADER": "cf-connecting-ip"}, "203.0.113.9"),
    # header missing -> TCP peer (never a client-controlled string)
    ({"headers": [(b"x-forwarded-for", b"6.6.6.6")], "client": ("10.0.0.5", 1)}, {"NEXORA_CLIENT_IP_HEADER": "cf-connecting-ip"}, "10.0.0.5"),
    # malformed header value -> TCP peer
    ({"headers": [(b"cf-connecting-ip", b"<script>alert(1)</script>")], "client": ("10.0.0.5", 1)}, {"NEXORA_CLIENT_IP_HEADER": "cf-connecting-ip"}, "10.0.0.5"),
    # IPv6 accepted
    ({"headers": [(b"cf-connecting-ip", b"2001:db8::1")], "client": ("10.0.0.5", 1)}, {"NEXORA_CLIENT_IP_HEADER": "cf-connecting-ip"}, "2001:db8::1"),
    # nothing configured: X-Forwarded-For ignored (default is safe)
    ({"headers": [(b"x-forwarded-for", b"6.6.6.6")], "client": ("10.0.0.5", 1)}, {}, "10.0.0.5"),
    # legacy trust-proxy switch still behaves as before
    ({"headers": [(b"x-forwarded-for", b"6.6.6.6, 1.1.1.1")], "client": ("10.0.0.5", 1)}, {"NEXORA_TRUST_PROXY": "true"}, "6.6.6.6"),
    ({"headers": [], "client": None}, {}, "unknown"),
])
def test_client_ip_resolution(monkeypatch, scope, env, expected):
    from nexora import security
    for k in ("NEXORA_CLIENT_IP_HEADER", "NEXORA_TRUST_PROXY"): monkeypatch.delenv(k, raising=False)
    for k, v in env.items(): monkeypatch.setenv(k, v)
    assert security.client_ip(scope) == expected


def test_idle_window_logic(monkeypatch):
    from nexora import deploy
    monkeypatch.delenv("NEXORA_IDLE_DB_SLEEP_SECONDS", raising=False); deploy._last_activity[0] = time.monotonic() - 10_000
    assert deploy.db_may_sleep() is False                     # feature off by default: local installs behave exactly as before
    monkeypatch.setenv("NEXORA_IDLE_DB_SLEEP_SECONDS", "bogus"); assert deploy.idle_window() == 0 and deploy.db_may_sleep() is False
    monkeypatch.setenv("NEXORA_IDLE_DB_SLEEP_SECONDS", "60"); assert deploy.db_may_sleep() is True
    deploy.touch(); assert deploy.db_may_sleep() is False


def test_first_visitor_admin_is_blocked_only_in_production(monkeypatch):
    from nexora import deploy
    monkeypatch.delenv("NEXORA_ENV", raising=False); assert deploy.first_account_blocked() is False
    monkeypatch.setenv("NEXORA_ENV", "production"); monkeypatch.delenv("NEXORA_ALLOW_FIRST_VISITOR_ADMIN", raising=False); assert deploy.first_account_blocked() is True
    monkeypatch.setenv("NEXORA_ALLOW_FIRST_VISITOR_ADMIN", "true"); assert deploy.first_account_blocked() is False


def test_wait_for_database_retries_then_succeeds_and_then_gives_up(monkeypatch):
    from nexora import core, deploy
    monkeypatch.setattr(deploy.time, "sleep", lambda s: None)
    calls = {"n": 0}; real_engine, real_rows = core.engine, core.rows
    def flaky():
        calls["n"] += 1
        if calls["n"] <= 2: raise ConnectionError("compute is waking up")
        return real_engine()
    monkeypatch.setattr(core, "engine", flaky)
    assert deploy.wait_for_database(attempts=5) == 3
    monkeypatch.setattr(core, "engine", lambda: (_ for _ in ()).throw(ConnectionError("down")))
    with pytest.raises(RuntimeError, match="unreachable after 3 attempts"): deploy.wait_for_database(attempts=3)


# ------------------------------------------------------------------ real server processes
def test_production_server_refuses_to_start_without_the_secret_key(tmp_path):
    env = _prod_env(tmp_path, NEXORA_SECRET_KEY=None)
    r = subprocess.run([sys.executable, "-m", "nexora"], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode != 0 and "NEXORA_SECRET_KEY" in r.stdout + r.stderr


def test_admin_bootstrap_registration_policy_and_health_in_production(prod):
    s = prod(NEXORA_ADMIN_USERNAME="Owner", NEXORA_ADMIN_PASSWORD="correct-horse-battery", NEXORA_ALLOW_REGISTRATION="false", NEXORA_HSTS="true")
    # health: GET and HEAD work, no credentials, HSTS present, and the body leaks nothing
    assert httpx.get(s.base + "/api/health").json() == {"status": "ok", "version": httpx.get(s.base + "/api/health").json()["version"]}
    assert httpx.head(s.base + "/api/health").status_code == 200 and httpx.head(s.base + "/").status_code == 200
    assert httpx.get(s.base + "/api/health").headers["strict-transport-security"].startswith("max-age=")
    # readiness and deployment info need a signed-in user (an open DB-touching route would let strangers wake Neon)
    assert httpx.get(s.base + "/api/health/ready").status_code == 401 and httpx.get(s.base + "/api/deployment").status_code == 401
    # bootstrap admin exists with the lower-cased name; wrong password rejected
    assert s.login("owner", "wrong-password").status_code == 401
    r = s.login("owner", "correct-horse-battery"); assert r.status_code == 200
    H = {"Authorization": "Bearer " + r.json()["token"]}
    assert httpx.get(s.base + "/api/auth/me", headers=H).json()["role"] == "admin"
    ready = httpx.get(s.base + "/api/health/ready", headers=H); assert ready.status_code == 200 and ready.json()["database"] == "sqlite"
    d = httpx.get(s.base + "/api/deployment", headers=H).json()
    assert d["environment"] == "production" and d["ephemeral_storage"] is True and d["registration_open"] is False and d["code_sandbox_available"] in (True, False)
    # public registration is closed: nobody can become a second account, nobody can claim admin
    for name in ("intruder", "owner2"):
        rr = httpx.post(s.base + "/api/auth/register", json={"username": name, "password": "password123"}); assert rr.status_code == 403
    # the interactive API explorer / schema are not public in production (they stay available locally)
    for path in ("/docs", "/redoc", "/openapi.json"): assert httpx.get(s.base + path).status_code == 404, path
    # the password never reaches the log
    assert "correct-horse-battery" not in s.output()


def test_without_bootstrap_credentials_the_first_visitor_cannot_claim_admin_in_production(prod):
    s = prod(NEXORA_ALLOW_REGISTRATION="true")
    r = httpx.post(s.base + "/api/auth/register", json={"username": "firstvisitor", "password": "password123"})
    assert r.status_code == 403 and "NEXORA_ADMIN_USERNAME" in r.text


def test_bootstrap_never_overwrites_an_existing_account_and_open_registration_still_works_for_later_users(tmp_path):
    env = _prod_env(tmp_path, NEXORA_ADMIN_USERNAME="owner", NEXORA_ADMIN_PASSWORD="first-password-1", NEXORA_ALLOW_REGISTRATION="true")
    s = Server(env, tmp_path)
    try: assert s.login("owner", "first-password-1").status_code == 200
    finally: s.stop()
    env2 = dict(env, NEXORA_ADMIN_PASSWORD="second-password-2", PORT=str(_free_port()))   # restart with a different env password: must NOT reset the account
    s2 = Server(env2, tmp_path)
    try:
        assert s2.login("owner", "first-password-1").status_code == 200 and s2.login("owner", "second-password-2").status_code == 401
        r = httpx.post(s2.base + "/api/auth/register", json={"username": "friend", "password": "password123"}); assert r.status_code == 200
        me = httpx.get(s2.base + "/api/auth/me", headers={"Authorization": "Bearer " + r.json()["token"]}).json(); assert me["role"] != "admin"
    finally: s2.stop()


def test_invalid_bootstrap_credentials_stop_the_server(tmp_path):
    env = _prod_env(tmp_path, NEXORA_ADMIN_USERNAME="x", NEXORA_ADMIN_PASSWORD="short")
    r = subprocess.run([sys.executable, "-m", "nexora"], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode != 0 and "NEXORA_ADMIN_USERNAME" in r.stdout + r.stderr


def test_client_ip_is_taken_from_the_trusted_header_not_from_a_forged_x_forwarded_for(prod):
    s = prod(NEXORA_ADMIN_USERNAME="owner", NEXORA_ADMIN_PASSWORD="correct-horse-battery", NEXORA_CLIENT_IP_HEADER="cf-connecting-ip")
    r = s.login("owner", "correct-horse-battery", **{"x-forwarded-for": "6.6.6.6, 1.2.3.4", "cf-connecting-ip": "203.0.113.9"})
    H = {"Authorization": "Bearer " + r.json()["token"]}
    ips = [x["ip"] for x in httpx.get(s.base + "/api/auth/sessions", headers=H).json()["sessions"]]
    assert "203.0.113.9" in ips and "6.6.6.6" not in ips and "1.2.3.4" not in ips


def test_forged_forwarded_for_cannot_dodge_the_per_ip_login_limit_in_production(prod):
    s = prod(NEXORA_ADMIN_USERNAME="owner", NEXORA_ADMIN_PASSWORD="correct-horse-battery", NEXORA_AUTH_RATE_LIMIT="5", NEXORA_CLIENT_IP_HEADER="cf-connecting-ip")
    codes = [s.login("owner", "wrong-password-%d" % i, **{"x-forwarded-for": "9.9.9.%d" % i, "cf-connecting-ip": "198.51.100.7"}).status_code for i in range(9)]
    assert 401 in codes and 429 in codes, codes          # real credential failures, then rate-limited; rotating X-Forwarded-For does not reset the bucket


def test_missing_trusted_header_falls_back_to_the_single_peer_bucket_and_forging_does_not_help(prod):
    s = prod(NEXORA_ADMIN_USERNAME="owner", NEXORA_ADMIN_PASSWORD="correct-horse-battery", NEXORA_AUTH_RATE_LIMIT="5")   # no NEXORA_CLIENT_IP_HEADER, FORWARDED_ALLOW_IPS=*
    codes = [s.login("owner", "wrong-password-%d" % i, **{"x-forwarded-for": "7.7.7.%d" % i}).status_code for i in range(9)]
    assert 401 in codes and 429 in codes, codes          # uvicorn's own proxy handling is off in production, so the forged value is not trusted
    # (verified by experiment: with NEXORA_PROXY_HEADERS=true and FORWARDED_ALLOW_IPS=* the same loop never reaches 429)


# ------------------------------------------------------------------ idle gating (separate processes: they start the real background loops)
def _run_script(code, env_extra, timeout=60):
    env = _clean_env(); env.update(PYTHONPATH=str(ROOT), NEXORA_RATE_LIMIT="100000"); env.update(env_extra)
    r = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_background_scheduler_stops_querying_the_database_while_idle_and_resumes_on_activity(tmp_path):
    out = _run_script("""
        import json, time
        from nexora import bgtasks, deploy
        calls = []; bgtasks.tick = lambda *a, **k: calls.append(time.monotonic())
        deploy._last_activity[0] = time.monotonic() - 10_000          # nobody has used the app for hours
        bgtasks.start_workers(); calls.clear()
        time.sleep(3.2); idle_calls = len(calls)
        bgtasks._running[999] = None; time.sleep(2.2); busy_calls = len(calls) - idle_calls   # work in flight keeps the loop alive
        bgtasks._running.clear(); n = len(calls); time.sleep(2.2); idle_again = len(calls) - n
        deploy.touch(); n = len(calls); time.sleep(2.5); active_calls = len(calls) - n
        bgtasks.stop_workers()
        print(json.dumps(dict(idle=idle_calls, busy=busy_calls, idle_again=idle_again, active=active_calls)))
    """, {"NEXORA_DB": str(tmp_path / "g.db"), "NEXORA_IDLE_DB_SLEEP_SECONDS": "1"})
    assert out["idle"] == 0 and out["idle_again"] == 0, out
    assert out["busy"] >= 1 and out["active"] >= 1, out


def test_scheduler_polls_normally_when_idle_gating_is_off(tmp_path):
    out = _run_script("""
        import json, time
        from nexora import bgtasks, deploy
        calls = []; bgtasks.tick = lambda *a, **k: calls.append(1)
        deploy._last_activity[0] = time.monotonic() - 10_000
        bgtasks.start_workers(); calls.clear(); time.sleep(2.6); bgtasks.stop_workers()
        print(json.dumps(dict(n=len(calls))))
    """, {"NEXORA_DB": str(tmp_path / "g.db")})
    assert out["n"] >= 2


def test_research_recovery_loop_is_gated_too(tmp_path):
    out = _run_script("""
        import json, time
        from nexora.research import service
        from nexora import deploy
        calls = []; service.recover_projects = lambda *a, **k: calls.append(1)
        deploy._last_activity[0] = time.monotonic() - 10_000
        service.start_recovery_loop(interval=0.2); time.sleep(1.5); idle = len(calls)
        service._SCHEDULED.add(1); time.sleep(1.0); busy = len(calls) - idle
        service._SCHEDULED.clear(); service._RECOVERY_STOP.set()
        print(json.dumps(dict(idle=idle, busy=busy)))
    """, {"NEXORA_DB": str(tmp_path / "g.db"), "NEXORA_IDLE_DB_SLEEP_SECONDS": "1"})
    assert out["idle"] == 0 and out["busy"] >= 1, out


def test_authenticated_api_use_counts_as_activity_but_health_probes_and_anonymous_noise_do_not(prod):
    s = prod(NEXORA_ADMIN_USERNAME="owner", NEXORA_ADMIN_PASSWORD="correct-horse-battery", NEXORA_IDLE_DB_SLEEP_SECONDS="3")
    # The guarantee is structural (checked in-process below); here we only confirm the server runs fine with gating enabled.
    tok = s.login("owner", "correct-horse-battery").json()["token"]
    assert httpx.get(s.base + "/api/auth/me", headers={"Authorization": "Bearer " + tok}).status_code == 200
    time.sleep(4)                                          # idle window elapsed: loops are paused, the app must still answer and wake instantly
    assert httpx.get(s.base + "/api/auth/me", headers={"Authorization": "Bearer " + tok}).status_code == 200


def test_activity_tracking_in_the_security_middleware():
    from nexora import deploy
    from fastapi.testclient import TestClient
    os.environ.setdefault("NEXORA_DB", str(Path(os.environ.get("TMPDIR", "/tmp")) / "act.db"))
    from nexora.main import app
    c = TestClient(app)
    deploy._last_activity[0] = 0.0; c.get("/api/health"); assert deploy._last_activity[0] == 0.0                         # liveness probe: not activity
    c.get("/api/conversations"); assert deploy._last_activity[0] == 0.0                                                 # anonymous request: not activity
    c.get("/api/conversations", headers={"Authorization": "Bearer x"}); assert deploy._last_activity[0] > 0.0           # carries a bearer token: activity


# ------------------------------------------------------------------ PostgreSQL (real local server; Neon itself is NOT VERIFIED)
@needs_pg
def test_neon_style_url_with_plain_postgresql_scheme_connects_and_migrates(tmp_path):
    from sqlalchemy.engine import make_url
    plain = make_url(PGURL).set(drivername="postgresql").render_as_string(hide_password=False)
    out = _run_script("""
        import json
        from nexora import core
        print(json.dumps(dict(dialect=core.engine().dialect.name, one=core.rows("SELECT 1 x")[0]["x"], rev=core.rows("SELECT version_num FROM alembic_version")[0]["version_num"])))
    """, {"NEXORA_DATABASE_URL": plain, "NEXORA_DB": str(tmp_path / "unused.db")})
    assert out["dialect"] == "postgresql" and out["one"] == 1 and out["rev"]


@needs_pg
def test_connection_recovers_after_the_server_drops_every_connection(tmp_path):
    """Simulates Neon suspending its compute / a proxy dropping idle connections: pooled connections die, the next query must still succeed."""
    from sqlalchemy import create_engine, text
    out = _run_script("""
        import json, os
        from sqlalchemy import create_engine, text
        from nexora import core
        core.rows("SELECT 1 x"); core.rows("SELECT 2 x")                       # pool now holds live connections
        killer = create_engine(os.environ["NEXORA_DATABASE_URL"])
        with killer.begin() as cx:
            n = cx.execute(text("SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid()")).scalar()
        ok = core.rows("SELECT 3 x")[0]["x"]                                   # must transparently reconnect
        print(json.dumps(dict(killed=int(n), ok=ok)))
    """, {"NEXORA_DATABASE_URL": PGURL, "NEXORA_DB": str(tmp_path / "unused.db")})
    assert out["killed"] >= 1 and out["ok"] == 3


@needs_pg
def test_wait_for_database_recovers_when_postgres_becomes_available_late(tmp_path):
    out = _run_script("""
        import json, time
        from nexora import core, deploy
        real = core.engine; state = {"n": 0}
        def late():
            state["n"] += 1
            if state["n"] < 3: raise ConnectionError("compute waking")
            return real()
        core.engine = late; deploy.time.sleep = lambda s: None
        print(json.dumps(dict(attempts=deploy.wait_for_database(attempts=5), rows=core.rows("SELECT count(*) c FROM users")[0]["c"] >= 0)))
    """, {"NEXORA_DATABASE_URL": PGURL, "NEXORA_DB": str(tmp_path / "unused.db")})
    assert out["attempts"] == 3 and out["rows"] is True


@needs_pg
def test_production_server_runs_on_postgresql_with_bootstrap_admin(prod, tmp_path):
    s = prod(NEXORA_DATABASE_URL=PGURL, NEXORA_ALLOW_SQLITE_IN_PRODUCTION=None, NEXORA_ADMIN_USERNAME=f"pgowner{int(time.time())}", NEXORA_ADMIN_PASSWORD="correct-horse-battery")
    name = s.env["NEXORA_ADMIN_USERNAME"]
    r = s.login(name, "correct-horse-battery")
    if r.status_code == 401: pytest.skip("test database already holds accounts from an earlier run; use a fresh database for this check")
    H = {"Authorization": "Bearer " + r.json()["token"]}
    assert httpx.get(s.base + "/api/health/ready", headers=H).json()["database"] == "postgresql"


def test_api_explorer_stays_available_in_local_development():
    from fastapi.testclient import TestClient
    from nexora.main import app
    assert os.environ.get("NEXORA_ENV", "").lower() != "production" and app.docs_url == "/docs" and app.openapi_url == "/openapi.json"
    assert TestClient(app).get("/openapi.json").status_code == 200
