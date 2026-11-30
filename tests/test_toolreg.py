"""Tools Registry tests: typed validation, permissions (user + admin), approvals, audit, timeouts, rate limits, user isolation, real code execution."""
import json, time, pytest
from test_app import c, A, B
from nexora import core, sandbox, security, toolreg
from nexora.research.providers import SearchResult
sb = pytest.mark.skipif(not sandbox.status()["available"], reason="OS sandbox unavailable - execution tests not run")
def ex(name, args=None, approved=False, h=A): return c.post(f"/api/tools/{name}/execute", headers=h, json={"arguments": args or {}, "approved": approved})
def audit(h=A, **q): return c.get("/api/tools/audit", headers=h, params=q).json()["entries"]

def test_catalog_has_typed_schemas_permissions_and_all_required_tools():
    cat = {t["name"]: t for t in c.get("/api/tools", headers=A).json()}
    need = {"calc", "time", "note_add", "notes_list", "files_list", "file_read", "file_write", "document_search", "document_extract", "document_retrieve", "web_search", "data_analyze", "project_list", "project_create", "task_list", "task_create", "task_status", "isolated_code_execution", "website_projects"}
    assert need <= set(cat)
    assert cat["calc"]["input_schema"]["properties"]["expression"]["maxLength"] == 200 and cat["calc"]["input_schema"]["required"] == ["expression"] and cat["calc"]["input_schema"]["additionalProperties"] is False
    assert cat["file_write"]["approval_required"] and cat["isolated_code_execution"]["approval_required"] and not cat["calc"]["approval_required"]
    assert cat["isolated_code_execution"]["permission"] == "execute" and cat["web_search"]["permission"] == "network" and cat["calc"]["enabled"] and all("name" in t and "description" in t for t in cat.values())

def test_calculator_time_and_unknown_tool():
    assert ex("calc", {"expression": "2**10 + 1"}).json()["result"] == "1025" and ex("calc", {"expression": "__import__('os')"}).status_code == 422 and ex("calc", {"expression": "1/0"}).status_code == 422
    assert "UTC" in ex("time", {"timezone": "Europe/Berlin"}).json()["result"] and "server local time" in ex("time").json()["result"] and ex("time", {"timezone": "Mars/Base"}).status_code == 422
    assert ex("nope").status_code == 404

def test_argument_validation_is_strict():
    for name, bad in (("calc", {}), ("calc", {"expression": 5}), ("calc", {"expression": "1", "extra": 1}), ("calc", {"expression": "x" * 201}), ("data_analyze", {"dataset_id": "../etc", "action": "stats"}), ("data_analyze", {"dataset_id": "a" * 32, "action": "drop"}), ("web_search", {"query": "x"}), ("task_status", {"task_id": 0})):
        r = ex(name, bad); assert r.status_code == 422 and "invalid arguments" in r.json()["detail"], (name, bad)

def test_notes_tools_are_user_scoped():
    ex("note_add", {"text": "buy oat milk"}); ex("note_add", {"text": "call dentist"}, h=B)
    assert "oat milk" in ex("notes_list").json()["result"] and "dentist" not in ex("notes_list").json()["result"] and [n["body"] for n in ex("note_search", {"query": "OAT"}).json()["result"]] == ["buy oat milk"] and ex("note_search", {"query": "dentist"}).json()["result"] == []
    nid = ex("note_search", {"query": "oat"}).json()["result"][0]["id"]; assert ex("note_delete", {"id": nid}).status_code == 422 and ex("note_delete", {"id": nid}, True, B).status_code == 422 and ex("note_delete", {"id": nid}, True).status_code == 200 and ex("note_search", {"query": "oat"}).json()["result"] == []

def test_file_tools_confined_to_files_folder_with_approval_and_limits():
    assert ex("file_write", {"name": "a/b.txt", "content": "hi"}).status_code == 422 and ex("file_write", {"name": "a/b.txt", "content": "hi"}, True).status_code == 200
    assert ex("file_read", {"name": "a/b.txt"}).json()["result"] == "hi" and "a/b.txt" in ex("files_list").json()["result"] and ex("file_read", {"name": "a/b.txt"}, h=B).status_code == 422
    for bad in ("../x.txt", "/etc/passwd", "a\\b", "C:x", "../../" * 3 + "etc/passwd"): assert ex("file_read", {"name": bad}).status_code == 422 and ex("file_write", {"name": bad, "content": "x"}, True).status_code == 422, bad
    assert ex("file_write", {"name": "big.txt", "content": "x" * 200_001}, True).status_code == 422
    c.post("/api/code/projects", headers=A, json={"name": "tools-iso", "template": "python"}); assert "main.py" not in ex("files_list").json()["result"] and "projects" not in ex("files_list").json()["result"]       # other storage is unreachable
    assert ex("file_delete", {"name": "a/b.txt"}).status_code == 422 and ex("file_delete", {"name": "a/b.txt"}, True).status_code == 200 and ex("file_read", {"name": "a/b.txt"}).status_code == 422

def test_document_tools_extract_search_retrieve_with_isolation():
    d = c.post("/api/documents?name=tooldoc.txt", content=b"The orbital velocity of the satellite is seven kilometres per second.", headers=A).json()["id"]
    e = ex("document_extract", {"document_id": d}).json()["result"]; assert e["extract_status"] == "ok" and "orbital velocity" in e["pages"][0]["text"] and "tables" not in e
    assert ex("document_extract", {"document_id": d, "include_tables": True}).json()["result"]["tables"] == [] and ex("document_extract", {"document_id": d}, h=B).status_code == 422
    assert ex("document_search", {"query": "SATELLITE"}).json()["result"][0]["id"] == d and ex("document_search", {"query": "satellite"}, h=B).json()["result"] == []
    r = ex("document_retrieve", {"query": "satellite orbital velocity"}).json()["result"]; assert r["results"][0]["document_id"] == d and r["mode"] in ("semantic", "lexical") and r["results"][0]["locator"].startswith("tooldoc.txt")

def test_web_search_uses_provider_and_reports_errors(monkeypatch):
    class P:
        def search(self, q, n): return [SearchResult("Title", "https://example.org/x", "snippet", None, "duckduckgo-html")][:n]
    monkeypatch.setattr("nexora.research.providers.get_provider", lambda name: P())
    assert ex("web_search", {"query": "nexora test"}).json()["result"] == [{"title": "Title", "url": "https://example.org/x", "snippet": "snippet", "provider": "duckduckgo-html"}]
    from nexora.research.providers import SearchError
    class Bad:
        def search(self, q, n): raise SearchError("provider down")
    monkeypatch.setattr("nexora.research.providers.get_provider", lambda name: Bad()); r = ex("web_search", {"query": "nexora test"}); assert r.status_code == 422 and "provider down" in r.json()["detail"]
    assert ex("web_search", {"query": "nexora test", "provider": "bing"}).status_code == 422

def test_data_analysis_tool_uses_real_rows():
    ds = c.post("/api/data/upload?name=tool.csv", content=b"a,b\n1,2\n2,4\n3,6\n4,8\n", headers=A).json()["id"]
    assert ex("data_analyze", {"dataset_id": ds, "action": "stats"}).json()["result"]["columns"][0]["mean"] == 2.5 and ex("data_analyze", {"dataset_id": ds, "action": "correlations"}).json()["result"][0]["r"] == 1.0
    assert ex("data_analyze", {"dataset_id": ds, "action": "preview", "limit": 2}).json()["result"]["rows"] == [[1, 2], [2, 4]] and ex("data_analyze", {"dataset_id": ds, "action": "quality"}).json()["result"]["missing_cells"] == 0
    assert ex("data_analyze", {"dataset_id": ds, "action": "stats"}, h=B).status_code == 422

def test_project_and_task_management_tools():
    p = ex("project_create", {"name": "ToolProj", "template": "python"}).json()["result"]; assert p["name"] == "ToolProj"
    assert any(x["id"] == p["id"] for x in ex("project_list").json()["result"]) and all(x["id"] != p["id"] for x in ex("project_list", h=B).json()["result"])
    assert "main.py" in [f["path"] for f in ex("project_tree", {"project_id": p["id"]}).json()["result"]["files"]] and "def greet" in ex("project_read_file", {"project_id": p["id"], "path": "main.py"}).json()["result"]
    assert ex("project_tree", {"project_id": p["id"]}, h=B).status_code == 422 and ex("project_read_file", {"project_id": p["id"], "path": "../x"}).status_code == 422
    t = ex("task_create", {"kind": "reindex_memory", "params": {"tool": 1}}).json()["result"]; assert t["kind"] == "reindex_memory"
    assert ex("task_status", {"task_id": t["id"]}).json()["result"]["id"] == t["id"] and ex("task_status", {"task_id": t["id"]}, h=B).status_code == 422 and ex("task_cancel", {"task_id": t["id"]}).status_code == 422
    r = ex("task_create", {"kind": "ollama_pull", "params": {"model": "x"}}, h=B); assert r.status_code == 422 and "administrator" in r.json()["detail"]       # admin-only kind is refused through the tool too
    assert ex("task_list").status_code == 200 and ex("website_projects").status_code == 200

def test_user_permission_toggle_blocks_execution_and_is_per_user_and_audited():
    assert c.put("/api/tools/calc/permission", headers=A, json={"enabled": False}).json()["enabled"] is False
    r = ex("calc", {"expression": "1+1"}); assert r.status_code == 403 and "your tool permissions" in r.json()["detail"] and ex("calc", {"expression": "1+1"}, h=B).status_code == 200
    assert {t["name"]: t for t in c.get("/api/tools", headers=A).json()}["calc"]["user_enabled"] is False and audit(tool="calc")[0]["status"] == "denied" and audit(tool="calc")[0]["error"] == "disabled by user"
    c.put("/api/tools/calc/permission", headers=A, json={"enabled": True}); assert ex("calc", {"expression": "1+1"}).status_code == 200 and c.put("/api/tools/nope/permission", headers=A, json={"enabled": True}).status_code == 404

def test_admin_global_policy_overrides_user_and_requires_admin():
    assert c.put("/api/tools/time/policy", headers=B, json={"enabled": False}).status_code == 403
    assert c.put("/api/tools/time/policy", headers=A, json={"enabled": False}).json()["globally_enabled"] is False
    for h in (A, B): r = ex("time", h=h); assert r.status_code == 403 and "administrator" in r.json()["detail"]
    c.put("/api/tools/time/policy", headers=A, json={"enabled": True}); assert ex("time", h=B).status_code == 200

def test_audit_log_records_every_outcome_without_leaking_content_and_is_scoped():
    ex("file_write", {"name": "secret.txt", "content": "TOP-SECRET-CONTENT"}, True); ex("calc", {"expression": "bad bad"}); ex("calc", {"expression": 5}); ex("file_write", {"name": "z.txt", "content": "x"})
    ent = audit(limit=20); st = [e["status"] for e in ent]; assert {"completed", "error", "invalid", "denied"} <= set(st)
    assert "TOP-SECRET-CONTENT" not in json.dumps(ent) and any('"content": "<omitted>"' in e["input_summary"] for e in ent) and all(e["duration_ms"] is not None for e in ent)
    assert all(e["user_id"] == core.rows("SELECT id FROM users WHERE username='alice'")[0]["id"] for e in ent) and "secret.txt" not in json.dumps(audit(h=B, limit=500))
    assert c.get("/api/tools/audit?all=true", headers=A).json()["entries"] and {e["user_id"] for e in c.get("/api/tools/audit?all=true&limit=500", headers=B).json()["entries"]} == {core.rows("SELECT id FROM users WHERE username='bob'")[0]["id"]}

def test_per_tool_rate_limit_and_timeout(monkeypatch):
    t = toolreg.REG["calc"]; monkeypatch.setattr(t, "rate", 3); security.LIMITER.reset()
    codes = [ex("calc", {"expression": "1+1"}).status_code for _ in range(5)]; assert codes[:3] == [200] * 3 and codes[3:] == [429, 429] and audit(tool="calc")[0]["error"] == "rate limited"; security.LIMITER.reset()
    @toolreg.tool("t_slow", "slow", "test", "read", toolreg.NoneA, timeout=1)
    def slow(a, u): time.sleep(2); return "late"
    t0 = time.time(); r = ex("t_slow"); assert r.status_code == 504 and time.time() - t0 < 1.9 and "timed out" in r.json()["detail"] and audit(tool="t_slow")[0]["status"] == "timeout"
    @toolreg.tool("t_boom", "boom", "test", "read", toolreg.NoneA)
    def boom(a, u): raise RuntimeError("/etc/secret leaked? SELECT *")
    r = ex("t_boom"); assert r.status_code == 500 and "secret" not in r.text and "SELECT" not in r.text and audit(tool="t_boom")[0]["error"] == "RuntimeError"
    @toolreg.tool("t_big", "big", "test", "read", toolreg.NoneA)
    def big(a, u): return "y" * 300_000
    r = ex("t_big").json(); assert r["truncated"] is True and len(r["result"]) == 200_000
    for n in ("t_slow", "t_boom", "t_big"): toolreg.REG.pop(n)

@sb
def test_isolated_code_execution_tool_really_runs_in_the_sandbox_with_approval():
    a = {"language": "python", "files": {"main.py": "import socket\nprint(21*2)\ntry:\n    socket.create_connection(('1.1.1.1', 80), 1)\nexcept OSError: print('no network')\n"}, "file": "main.py"}
    assert ex("isolated_code_execution", a).status_code == 422
    r = ex("isolated_code_execution", a, True).json()["result"]; assert r["exit_code"] == 0 and r["stdout"].splitlines() == ["42", "no network"] and r["status"] == "ok"
    assert ex("isolated_code_execution", {**a, "files": {"main.py": "while True: pass"}, "timeout": 2}, True).json()["result"]["status"] != "ok"
    assert ex("isolated_code_execution", {**a, "file": "missing.py"}, True).status_code == 422 and ex("isolated_code_execution", {**a, "language": "ruby"}, True).status_code == 422
    last = [e for e in audit(limit=20) if e["tool"] == "isolated_code_execution" and e["status"] == "completed"][0]; assert "socket" not in last["input_summary"] and "<omitted>" in last["input_summary"]   # source code is not stored in the audit log

def test_code_tool_fails_closed_when_isolation_missing(monkeypatch):
    monkeypatch.setenv("NEXORA_SANDBOX", "none"); sandbox.status(refresh=True)
    r = ex("isolated_code_execution", {"language": "python", "files": {"m.py": "print(1)"}, "file": "m.py"}, True); assert r.status_code == 503 and "disabled" in r.json()["detail"].lower()
    monkeypatch.delenv("NEXORA_SANDBOX"); sandbox.status(refresh=True)

def test_brave_key_can_be_saved_server_side_and_is_never_returned():
    key = "BSA-brave-secret-123456"; r = c.put("/api/providers/settings", headers=A, json={"brave_search_key": key}); assert r.status_code == 200 and key not in r.text and r.json()["research"]["brave_key_configured"] and r.json()["research"]["brave_key_source"] == "settings"
    assert any(p["id"] == "brave-search-api" and p["available"] for p in c.get("/api/research/providers", headers=A).json()["providers"]) and key not in c.get("/api/research/providers", headers=A).text
    assert core.rows("SELECT secret,value FROM app_settings WHERE key='brave_search_key'")[0]["value"] != key
    c.put("/api/providers/settings", headers=A, json={"brave_search_key": ""}); assert not c.get("/api/providers/settings", headers=A).json()["research"]["brave_key_configured"]
