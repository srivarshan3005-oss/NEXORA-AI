"""Foundation tests: security middleware, sessions, provider settings and secret handling."""
import os, sqlite3, pytest
from test_app import c, A, B, reg
from stubs import OllamaStub
from nexora import core, security, secrets_store, auth

@pytest.fixture
def stub(monkeypatch):
    s = OllamaStub(); monkeypatch.setenv("OLLAMA_URL", s.url); core.invalidate_settings(); yield s; s.close(); core.invalidate_settings()

# ---- security headers / errors / rate limit ----
def test_security_headers_and_no_store():
    r = c.get("/api/auth/me", headers=A)
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY" and r.headers["cache-control"] == "no-store"
    assert r.headers["referrer-policy"] == "no-referrer"

def test_general_rate_limit_returns_429_with_retry_after(monkeypatch):
    monkeypatch.setenv("NEXORA_RATE_LIMIT", "5"); security.LIMITER.reset()
    codes = [c.get("/api/auth/me", headers=A).status_code for _ in range(8)]
    assert codes[:5] == [200] * 5 and 429 in codes[5:]
    r = c.get("/api/auth/me", headers=A); assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    assert c.get("/api/health").status_code == 200       # health is exempt
    monkeypatch.setenv("NEXORA_RATE_LIMIT", "1000000"); security.LIMITER.reset()

def test_auth_endpoints_have_stricter_limit(monkeypatch):
    monkeypatch.setenv("NEXORA_AUTH_RATE_LIMIT", "3"); security.LIMITER.reset()
    codes = [c.post("/api/auth/login", json=dict(username="nobody_x", password="whateverpw")).status_code for _ in range(5)]
    assert 429 in codes and codes[0] == 401
    monkeypatch.setenv("NEXORA_AUTH_RATE_LIMIT", "1000000"); security.LIMITER.reset(); auth._fails.clear()

def test_cors_wildcard_refused_and_default_is_closed(monkeypatch):
    monkeypatch.setenv("NEXORA_CORS_ORIGINS", "*")
    with pytest.raises(RuntimeError): security.cors_origins()
    monkeypatch.setenv("NEXORA_CORS_ORIGINS", "https://a.example, https://b.example/"); assert security.cors_origins() == ["https://a.example", "https://b.example"]
    monkeypatch.delenv("NEXORA_CORS_ORIGINS"); assert security.cors_origins() == []
    assert "access-control-allow-origin" not in c.get("/api/health", headers={"Origin": "https://evil.example"}).headers

def test_unhandled_errors_do_not_leak_details(monkeypatch):
    from fastapi.testclient import TestClient
    from nexora.main import app
    def boom(*a, **k): raise RuntimeError("secret SQL: SELECT * FROM users /home/x/.env")
    monkeypatch.setattr("nexora.main.memory.list_all", boom)
    r = TestClient(app, raise_server_exceptions=False).get("/api/memory", headers=A)
    assert r.status_code == 500 and "secret" not in r.text and "SELECT" not in r.text and r.json()["error_id"]

# ---- upload validation ----
def test_safe_name_and_sniffing():
    assert security.safe_name("../../etc/passwd") == "passwd" and security.safe_name("C:\\x\\y.txt") == "y.txt"
    assert security.safe_name("CON.txt").startswith("upload") and security.safe_name("..") == "upload"
    assert security.sniff(b"%PDF-1.7 x") == "pdf" and security.sniff(b"\x89PNG\r\n\x1a\n....") == "png" and security.sniff(b"hello") == "text" and security.sniff(b"\x00\x01\xfe\xff") == "binary"

def test_ooxml_screening_rejects_traversal_macros_and_wrong_type():
    import io, zipfile
    def z(names):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as f:
            for n in names: f.writestr(n, "x")
        return b.getvalue()
    assert security.check_ooxml(z(["word/document.xml"]), "word/")
    for bad in (["../evil", "word/document.xml"], ["word/vbaProject.bin", "word/document.xml"], ["xl/workbook.xml"]):
        with pytest.raises(security.UploadError): security.check_ooxml(z(bad), "word/")
    with pytest.raises(security.UploadError): security.check_ooxml(b"PK\x03\x04junk", "word/")

# ---- sessions / accounts ----
def test_password_change_revokes_other_sessions_and_old_password():
    h1 = reg("sess_user", "firstpassword1"); r = c.post("/api/auth/login", json=dict(username="sess_user", password="firstpassword1")); h2 = {"Authorization": "Bearer " + r.json()["token"]}
    ss = c.get("/api/auth/sessions", headers=h1).json()["sessions"]; assert len(ss) == 2 and sum(s["current"] for s in ss) == 1
    assert "token" not in str(ss) and all(len(s["id"]) == 12 for s in ss)
    assert c.put("/api/auth/password", headers=h1, json=dict(current_password="wrongwrongx", new_password="secondpassword2")).status_code == 403
    assert c.put("/api/auth/password", headers=h1, json=dict(current_password="firstpassword1", new_password="secondpassword2")).status_code == 200
    assert c.get("/api/auth/me", headers=h1).status_code == 200 and c.get("/api/auth/me", headers=h2).status_code == 401
    assert c.post("/api/auth/login", json=dict(username="sess_user", password="firstpassword1")).status_code == 401
    assert c.post("/api/auth/login", json=dict(username="sess_user", password="secondpassword2")).status_code == 200

def test_revoke_single_session_and_logout_all_and_isolation():
    h1 = reg("sess_user2", "password1234"); h2 = {"Authorization": "Bearer " + c.post("/api/auth/login", json=dict(username="sess_user2", password="password1234")).json()["token"]}
    other = [s for s in c.get("/api/auth/sessions", headers=h1).json()["sessions"] if not s["current"]][0]["id"]
    assert c.delete(f"/api/auth/sessions/{other}", headers=B).status_code == 404            # another user cannot revoke it
    assert c.delete(f"/api/auth/sessions/{other}", headers=h1).status_code == 200 and c.get("/api/auth/me", headers=h2).status_code == 401
    assert c.delete("/api/auth/sessions/abc", headers=h1).status_code == 404                # short prefixes refused
    assert c.post("/api/auth/logout-all", headers=h1).status_code == 200 and c.get("/api/auth/me", headers=h1).status_code == 401

def test_idle_timeout(monkeypatch):
    h = reg("idle_user", "password1234"); monkeypatch.setenv("NEXORA_SESSION_IDLE_HOURS", "1")
    core.run("UPDATE sessions SET last_used='2000-01-01 00:00:00' WHERE user_id=(SELECT id FROM users WHERE username='idle_user')")
    assert c.get("/api/auth/me", headers=h).status_code == 401

def test_persistent_lockout_survives_memory_reset():
    reg("lock_user", "password1234"); security.LIMITER.reset()
    for _ in range(15): core.run("INSERT INTO audit(user_id,action,detail,created) VALUES(0,'login_failed','lock_user',?)", (core.now(),))
    auth._fails.clear()
    r = c.post("/api/auth/login", json=dict(username="lock_user", password="password1234")); assert r.status_code == 429 and "locked" in r.json()["detail"]
    core.run("DELETE FROM audit WHERE action='login_failed' AND detail='lock_user'")

# ---- secrets ----
def test_secret_roundtrip_and_key_file_permissions(tmp_path):
    t = secrets_store.encrypt("sk-supersecret-123456"); assert "supersecret" not in t and secrets_store.decrypt(t) == "sk-supersecret-123456"
    assert secrets_store.mask("sk-supersecret-123456") == "…3456" and secrets_store.mask("") == ""
    kp = secrets_store._key_path(); assert kp.exists() and (os.stat(kp).st_mode & 0o077 == 0 or os.name == "nt")

# ---- provider settings ----
def test_provider_settings_admin_only_and_secret_never_returned_or_logged_or_plaintext():
    key = "sk-test-VERYSECRET-9876"
    assert c.put("/api/providers/settings", headers=B, json={"ollama_model": "x"}).status_code == 403
    r = c.put("/api/providers/settings", headers=A, json={"external_url": "https://api.example.invalid/v1", "external_model": "m1", "external_key": key})
    assert r.status_code == 200 and key not in r.text and r.json()["external"] == {"enabled": False, "url": "https://api.example.invalid/v1", "model": "m1", "key_configured": True, "key_hint": "…9876"}
    for path in ("/api/providers", "/api/providers/settings", "/api/diagnostics", "/api/audit"):
        assert key not in c.get(path, headers=A).text, path
    raw = core.rows("SELECT value,secret FROM app_settings WHERE key='external_key'")[0]; assert raw["secret"] == 1 and key not in raw["value"]
    assert key not in " ".join(x["detail"] or "" for x in core.rows("SELECT detail FROM audit"))
    assert c.put("/api/providers/settings", headers=A, json={"external_enabled": True}).json()["external"]["enabled"] is True
    assert core.cfg()["ext_key"] == key                                  # server side can use it
    assert c.delete("/api/providers/external-key", headers=A).json()["external"] == {"enabled": False, "url": "https://api.example.invalid/v1", "model": "m1", "key_configured": False, "key_hint": ""}
    assert core.cfg()["ext_enabled"] is False

def test_external_cannot_be_enabled_without_credentials_and_urls_validated():
    c.delete("/api/providers/external-key", headers=A); c.put("/api/providers/settings", headers=A, json={"external_url": "", "external_model": ""})
    assert c.put("/api/providers/settings", headers=A, json={"external_enabled": True}).status_code == 422
    for bad in ("ftp://x", "http://user:pw@host/", "https://h/?a=1", "not a url"):
        assert c.put("/api/providers/settings", headers=A, json={"ollama_url": bad}).status_code == 422, bad
    assert c.put("/api/providers/settings", headers=A, json={"ollama_model": "bad model!"}).status_code == 422

def test_models_discovery_connection_and_generation_with_protocol_stub(stub):
    m = c.get("/api/providers/models", headers=B).json()
    assert m["reachable"] and "stub" in m["chat"] and "nomic-embed-text:latest" in m["embedding"]
    t = c.post("/api/providers/test-connection", headers=B).json(); assert t["ok"] and t["embed_model_installed"] and t["latency_ms"] >= 0
    g = c.post("/api/providers/test-generation", headers=B, json={"provider": "ollama", "model": "other-model"}).json()
    assert g["ok"] and g["model"] == "other-model" and any(r[1].get("model") == "other-model" for r in stub.requests)
    assert c.post("/api/providers/test-generation", headers=B, json={"provider": "external"}).status_code == 403

def test_connection_and_generation_report_failure_honestly(monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9"); core.invalidate_settings()
    t = c.post("/api/providers/test-connection", headers=A).json(); assert t["ok"] is False and t["error"]
    g = c.post("/api/providers/test-generation", headers=A, json={"provider": "ollama"}).json(); assert g["ok"] is False and g["error"]

def test_db_settings_override_environment_and_user_model_choice(stub):
    c.put("/api/providers/settings", headers=A, json={"ollama_model": "other-model", "embed_model": "nomic-embed-text"})
    assert core.cfg()["ollama_model"] == "other-model"
    s = c.get("/api/providers/settings", headers=A).json(); assert s["source"]["ollama_model"] == "database" and s["can_edit_server"]
    assert c.put("/api/providers/user", headers=B, json={"chat_model": "stub"}).json()["user"]["chat_model"] == "stub"
    assert c.get("/api/providers/settings", headers=A).json()["user"]["chat_model"] != "stub"     # per-user
    c.put("/api/providers/settings", headers=A, json={"ollama_model": "llama3.2"})

# ---- application lifespan (regression: the supplied checkpoint crashed at startup, undetected because TestClient was never used as a context manager) ----
def test_application_lifespan_really_starts_runs_recovery_and_stops_cleanly():
    from fastapi.testclient import TestClient
    from nexora.main import app
    from nexora import bgtasks
    with TestClient(app) as live:                          # executes startup + shutdown hooks exactly as uvicorn does
        assert live.get("/api/health").json()["status"] == "ok"
        assert bgtasks._loop is not None and bgtasks._loop.is_alive()
    assert bgtasks._stop.is_set()
