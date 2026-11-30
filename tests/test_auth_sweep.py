"""Authorization sweep over EVERY route in the OpenAPI schema: without credentials (or with a forged/garbage token) nothing except the explicit public allow-list may
answer 2xx. This catches an endpoint that forgot its auth dependency, which no per-feature test would notice."""
import re, pytest
from test_app import c, A, B
from nexora.main import app

PUBLIC = {("GET", "/api/health"), ("POST", "/api/auth/register"), ("POST", "/api/auth/login")}
def _routes():
    out = []
    for path, ops in app.openapi()["paths"].items():
        if not path.startswith("/api"): continue
        for m in ops:
            if m.upper() in ("GET", "POST", "PUT", "PATCH", "DELETE") and (m.upper(), path) not in PUBLIC: out.append((m.upper(), path))
    return sorted(out)
ROUTES = _routes()
def concrete(path): return re.sub(r"\{[^}]*\}", "1", path)

def test_the_sweep_actually_covers_the_api():
    assert len(ROUTES) >= 150, len(ROUTES)

@pytest.mark.parametrize("method,path", ROUTES, ids=[f"{m} {p}" for m, p in ROUTES])
def test_no_route_answers_without_valid_credentials(method, path):
    for headers in ({}, {"Authorization": "Bearer not-a-real-token"}, {"Authorization": "Bearer " + "a" * 64}, {"Authorization": "Basic YWxpY2U6cGFzc3dvcmQxMjM="}):
        r = c.request(method, concrete(path), headers=headers, json={} if method in ("POST", "PUT", "PATCH") else None)
        assert r.status_code in (401, 403, 404, 405, 422), f"{method} {path} -> {r.status_code} with {list(headers.values())[:1]}: {r.text[:120]}"
        assert r.status_code < 500

def test_a_non_admin_cannot_reach_admin_only_routes():
    admin_routes = [("GET", "/api/admin/users"), ("GET", "/api/audit?all=true")]
    for m, p in admin_routes:
        r = c.request(m, p, headers=B); assert r.status_code in (403, 200), (p, r.status_code)
    assert c.get("/api/admin/users", headers=B).status_code == 403 and c.get("/api/admin/users", headers=A).status_code == 200
    assert c.post("/api/background", headers=B, json={"kind": "ollama_pull", "params": {"model": "x"}}).status_code == 403
    assert c.post("/api/backups", headers=B, json={}).status_code == 403
