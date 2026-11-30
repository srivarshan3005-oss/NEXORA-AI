import json, math, os, re, sqlite3, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
_d = tempfile.mkdtemp()
os.environ.update(NEXORA_DB=_d + "/t.db", NEXORA_WORKSPACE=_d + "/ws", OLLAMA_URL="http://127.0.0.1:9", NEXORA_ENABLE_EXTERNAL="false")
PG = os.environ.get("NEXORA_TEST_DATABASE_URL")   # run the same suite against PostgreSQL when set
if PG: os.environ["NEXORA_DATABASE_URL"] = PG
import pytest
from fastapi.testclient import TestClient
from nexora.main import app
from nexora import tools, engine, auth, core, embed, memory
sqlite_only = pytest.mark.skipif(bool(PG), reason="SQLite upgrade-path test")
c = TestClient(app)

def reg(name, pw="password123"):
    r = c.post("/api/auth/register", json=dict(username=name, password=pw)); assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}
A = reg("alice"); B = reg("bob")   # alice registers first -> admin

def chat(cid, text, h=A, **kw):
    r = c.post(f"/api/conversations/{cid}/messages", json={"content": text, **kw}, headers=h); assert r.status_code == 200, r.text; return r.json()
def newc(h=A): return c.post("/api/conversations", json={}, headers=h).json()["id"]
def sse(r): return [json.loads(x[6:]) for x in r.text.split("\n\n") if x.startswith("data: ")]

CODE = {"rust", "python", "programming", "language", "code", "compiler", "java"}; FOOD = {"pizza", "tea", "coffee", "food", "eat", "cook"}
def _topic(t):  # tiny deterministic "semantic" stub: code-ish / food-ish / other
    w = re.findall(r"[a-z]+", t.lower()); v = [sum(x in CODE for x in w), sum(x in FOOD for x in w), 0]
    if not any(v): v[2] = 1
    n = math.sqrt(sum(x * x for x in v)); return [x / n for x in v]

class Stub(BaseHTTPRequestHandler):  # implements the documented Ollama /api/tags and /api/chat protocol
    last = None
    def log_message(self, *a): pass
    def _j(self, o): self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(o.encode())
    def do_GET(self): self._j(json.dumps({"models": [{"name": "stub"}, {"name": "nomic-embed-text:latest"}]}))
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/embed": return self._j(json.dumps({"embeddings": [_topic(t) for t in body["input"]]}))
        Stub.last = body
        if not body.get("stream"): return self._j(json.dumps({"message": {"content": "Hello world"}, "prompt_eval_count": 3, "eval_count": 2}))
        self._j("".join(json.dumps(x) + "\n" for x in [{"message": {"content": "Hello"}}, {"message": {"content": " world"}},
                {"done": True, "prompt_eval_count": 3, "eval_count": 2}]))
@pytest.fixture
def stub(monkeypatch):
    s = ThreadingHTTPServer(("127.0.0.1", 0), Stub); threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setenv("OLLAMA_URL", f"http://127.0.0.1:{s.server_port}"); yield s; s.shutdown()

# ---- auth ----
def test_roles_and_me():
    assert c.get("/api/auth/me", headers=A).json()["role"] == "admin" and c.get("/api/auth/me", headers=B).json()["role"] == "user"
    assert c.get("/api/admin/users", headers=A).status_code == 200 and c.get("/api/admin/users", headers=B).status_code == 403
def test_register_validation_and_duplicates():
    assert c.post("/api/auth/register", json=dict(username="alice", password="password123")).status_code == 409
    assert c.post("/api/auth/register", json=dict(username="x", password="password123")).status_code == 422
    assert c.post("/api/auth/register", json=dict(username="carol", password="short")).status_code == 422
def test_login_logout_and_password_not_stored_plain():
    assert c.post("/api/auth/login", json=dict(username="bob", password="wrongwrong")).status_code == 401
    t = c.post("/api/auth/login", json=dict(username="bob", password="password123")).json()["token"]
    h = {"Authorization": "Bearer " + t}; assert c.get("/api/auth/me", headers=h).status_code == 200
    c.post("/api/auth/logout", headers=h); assert c.get("/api/auth/me", headers=h).status_code == 401
    stored = " ".join(r["pw_hash"] for r in core.rows("SELECT pw_hash FROM users"))
    assert "password123" not in stored and "$" in stored
    assert t not in " ".join(r["token_hash"] for r in core.rows("SELECT token_hash FROM sessions"))
def test_login_rate_limit():
    auth._fails.clear()
    for _ in range(5): assert c.post("/api/auth/login", json=dict(username="bob", password="nopenope1")).status_code == 401
    assert c.post("/api/auth/login", json=dict(username="bob", password="password123")).status_code == 429
    auth._fails.clear()
def test_unauthenticated_and_bad_token():
    for p in ("/api/conversations", "/api/memory", "/api/documents", "/api/notes", "/api/providers"):
        assert c.get(p).status_code == 401
    assert c.get("/api/notes", headers={"Authorization": "Bearer nope"}).status_code == 401
def test_registration_can_be_disabled(monkeypatch):
    monkeypatch.setenv("NEXORA_ALLOW_REGISTRATION", "false")
    assert c.post("/api/auth/register", json=dict(username="dave", password="password123")).status_code == 403

# ---- isolation ----
def test_cross_user_isolation_everywhere():
    cid = newc(A); chat(cid, "note: alice secret"); chat(cid, "write file s.txt: top secret")
    m = c.post("/api/memory", json={"body": "alice likes tea"}, headers=A).json()["id"]
    d = c.post("/api/documents?name=a.txt", content=b"alice document", headers=A).json()["id"]
    assert c.get(f"/api/conversations/{cid}", headers=B).status_code == 404
    assert c.delete(f"/api/conversations/{cid}", headers=B).status_code == 404
    assert c.post(f"/api/conversations/{cid}/messages", json={"content": "hi"}, headers=B).status_code == 404
    assert c.get("/api/conversations", headers=B).json() == []
    assert c.get(f"/api/documents/{d}", headers=B).status_code == 404 and c.get("/api/documents", headers=B).json() == []
    assert c.patch(f"/api/memory/{m}", json={"body": "x"}, headers=B).status_code == 404 and c.get("/api/memory", headers=B).json() == []
    cb = newc(B); assert "No notes" in chat(cb, "list notes", B)["content"]
    assert chat(cb, "read file s.txt", B)["status"] == "failed"
    assert all("alice" not in json.dumps(x) for x in (c.get("/api/audit", headers=B).json(), c.get("/api/tasks", headers=B).json()))

# ---- conversations / tools ----
def test_conversation_crud_search_export_pin_archive():
    cid = newc(); chat(cid, "calc 2+2")
    assert c.get(f"/api/conversations/{cid}", headers=A).json()["messages"][1]["content"] == "4"
    assert any(x["id"] == cid for x in c.get("/api/conversations?q=calc", headers=A).json())
    assert c.patch(f"/api/conversations/{cid}", json={"title": "Maths"}, headers=A).json()["title"] == "Maths"
    assert "Maths" in c.get(f"/api/conversations/{cid}/export", headers=A).text
    other = newc(); c.patch(f"/api/conversations/{cid}", json={"pinned": True}, headers=A)
    assert c.get("/api/conversations", headers=A).json()[0]["id"] == cid
    c.patch(f"/api/conversations/{cid}", json={"archived": True}, headers=A)
    assert cid not in [x["id"] for x in c.get("/api/conversations", headers=A).json()]
    assert cid in [x["id"] for x in c.get("/api/conversations?archived=true", headers=A).json()]
    assert c.delete(f"/api/conversations/{cid}", headers=A).status_code == 200 and c.get(f"/api/conversations/{cid}", headers=A).status_code == 404
@pytest.mark.parametrize("expr,out", [("12*(3+4)", "84"), ("2^10", "1024"), ("7/2", "3.5"), ("-3+5", "2")])
def test_calc(expr, out): assert tools.calc(expr) == out
@pytest.mark.parametrize("bad", ["__import__('os')", "1/0", "9**9**9", "2 +", "abs(1)"])
def test_calc_rejects(bad):
    with pytest.raises(tools.ToolError): tools.calc(bad)
def test_intents():
    assert [engine.classify(x)[0] for x in ("what is 3*3", "note: milk", "What's the time?", "explain recursion")] == ["calc", "note_add", "time", "chat"]
def test_notes_files_and_sandbox():
    cid = newc(); assert "Saved note" in chat(cid, "note: buy milk")["content"] and "buy milk" in chat(cid, "list notes")["content"]
    assert "Wrote" in chat(cid, "write file a.txt: hello")["content"] and chat(cid, "read file a.txt")["content"] == "hello"
    r = chat(cid, "read file ../../etc/passwd"); assert r["status"] == "failed" and "outside" in r["content"]
    assert chat(cid, "read file ../2/a.txt")["status"] == "failed"
def test_no_model_is_reported_honestly_and_usage_tracked():
    cid = newc(); r = chat(cid, "Explain recursion")
    assert r["provider"] == "builtin" and "language model" in r["content"]
    assert any(u["provider"] == "builtin" for u in c.get("/api/usage", headers=A).json())
def test_external_off_and_explicit_ollama_failure():
    cid = newc(); r = chat(cid, "hello", provider="external"); assert r["status"] == "failed" and "disabled" in r["content"]
    r = chat(cid, "hello", provider="ollama"); assert r["status"] == "failed" and r["provider"] == "none"
    p = {x["name"]: x for x in c.get("/api/providers", headers=A).json()}; assert not p["ollama"]["available"] and not p["external"]["available"]

# ---- real HTTP model path (stub implements Ollama's protocol) ----
def test_ollama_nonstream_and_regenerate(stub):
    cid = newc(); r = chat(cid, "say hi"); assert r["provider"] == "ollama" and r["content"] == "Hello world" and r["model"] == "llama3.2"
    r2 = c.post(f"/api/conversations/{cid}/regenerate", headers=A).json(); assert r2["content"] == "Hello world"
    msgs = c.get(f"/api/conversations/{cid}", headers=A).json()["messages"]; assert [m["role"] for m in msgs] == ["user", "assistant"]
    chat(cid, "calc 1+1"); assert c.post(f"/api/conversations/{cid}/regenerate", headers=A).status_code == 400
def test_streaming_tokens_persist_and_usage(stub):
    cid = newc(); r = c.post(f"/api/conversations/{cid}/stream", json={"content": "stream please"}, headers=A)
    ev = sse(r); assert [e["t"] for e in ev if e["type"] == "token"] == ["Hello", " world"]
    assert ev[-1]["type"] == "final" and ev[-1]["content"] == "Hello world" and ev[-1]["status"] == "done"
    assert c.get(f"/api/conversations/{cid}", headers=A).json()["messages"][-1]["content"] == "Hello world"
    assert any(u["provider"] == "ollama" and u["completion_tokens"] >= 2 for u in c.get("/api/usage", headers=A).json())
def test_stream_tool_intent_and_failure(stub, monkeypatch):
    cid = newc(); assert sse(c.post(f"/api/conversations/{cid}/stream", json={"content": "calc 5*5"}, headers=A))[-1]["content"] == "25"
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9")
    f = sse(c.post(f"/api/conversations/{cid}/stream", json={"content": "hi", "provider": "ollama"}, headers=A))[-1]
    assert f["status"] == "failed" and "ollama failed" in f["content"]

# ---- memory ----
def test_memory_crud_relevance_and_injection(stub):
    m = c.post("/api/memory", json={"body": "My favourite programming language is Rust"}, headers=A).json()["id"]
    c.post("/api/memory", json={"body": "I live near the sea"}, headers=A)
    top = c.get("/api/memory?q=which programming language", headers=A).json(); assert top[0]["id"] == m and top[0]["score"] > 0
    assert c.patch(f"/api/memory/{m}", json={"body": "Favourite language: Rust"}, headers=A).json()["body"].startswith("Favourite")
    cid = newc(); chat(cid, "what language should I use for programming?")
    assert "Rust" in Stub.last["messages"][0]["content"]
    cb = newc(B); chat(cb, "what language should I use for programming?", B); assert "Rust" not in Stub.last["messages"][0]["content"]
    assert c.delete(f"/api/memory/{m}", headers=A).status_code == 200 and c.delete(f"/api/memory/{m}", headers=A).status_code == 404

# ---- documents ----
def test_documents_upload_search_limits():
    d = c.post("/api/documents?name=notes.md", content="# Plan\nThe quarterly budget is approved.".encode(), headers=A).json()
    assert d["chars"] > 10 and c.get("/api/documents?q=BUDGET", headers=A).json()[0]["snippet"].count("budget") == 1
    assert c.get("/api/documents?q=zzz", headers=A).json() == []
    assert c.get(f"/api/documents/{d['id']}", headers=A).json()["content"].startswith("# Plan")
    assert c.post("/api/documents?name=x.exe", content=b"MZ", headers=A).status_code == 415
    assert c.post("/api/documents?name=big.txt", content=b"a" * 2_000_001, headers=A).status_code == 413
    assert c.post("/api/documents?name=bin.txt", content=b"\xff\xfe\x00", headers=A).status_code == 422
    assert c.post("/api/documents?name=../../evil.txt", content=b"x", headers=A).json()["name"] == "evil.txt"

# ---- audit / diagnostics / migration ----
def test_audit_and_diagnostics():
    auth._fails.clear(); c.post("/api/auth/login", json=dict(username="alice", password="badbadbad")); c.post("/api/memory", json={"body": "audit me"}, headers=A); newc()
    a = {x["action"] for x in c.get("/api/audit", headers=A).json()}; assert {"register", "login_failed", "memory_add"} <= a
    bid = c.get("/api/auth/me", headers=B).json()["id"]; assert all(x["user_id"] == bid for x in c.get("/api/audit", headers=B).json())
    d = c.get("/api/diagnostics", headers=A).json(); assert d["db_ok"] and d["version"] == "0.7.0" and d["database"]["revision"] == "0006" and "kind" in d["memory"] and d["yours"]["conversations"] >= 1
@sqlite_only
def test_v01_database_migrates_and_first_user_adopts_data(monkeypatch):
    p = _d + "/old.db"; con = sqlite3.connect(p)
    con.executescript("CREATE TABLE conversations(id INTEGER PRIMARY KEY,title TEXT,created TEXT);"
                      "CREATE TABLE messages(id INTEGER PRIMARY KEY,conv_id INTEGER,role TEXT,content TEXT,provider TEXT,model TEXT,created TEXT);"
                      "INSERT INTO conversations VALUES(1,'old chat','2026-01-01');INSERT INTO messages VALUES(1,1,'user','hello old','','','x');")
    con.commit(); con.close(); monkeypatch.setenv("NEXORA_DB", p)
    h = reg("migrant"); l = c.get("/api/conversations", headers=h).json()
    assert [x["title"] for x in l] == ["old chat"] and c.get("/api/conversations/1", headers=h).json()["messages"][0]["content"] == "hello old"
def test_validation_and_health():
    cid = newc(); assert c.post(f"/api/conversations/{cid}/messages", json={"content": ""}, headers=A).status_code == 422
    assert c.get("/api/health").json()["status"] == "ok" and "NEXORA AI" in c.get("/").text

# ---- embeddings / semantic memory ----
def test_hash_embedding_properties():
    a, b, c2 = embed.hash_vec("I enjoy hiking in the mountains"), embed.hash_vec("mountain hiking trip"), embed.hash_vec("quarterly budget spreadsheet")
    assert len(a) == 256 and abs(sum(x * x for x in a) - 1) < 1e-9 and a == embed.hash_vec("I enjoy hiking in the mountains")
    assert embed.cos(a, b) > 0.4 > embed.cos(a, c2)
def test_lexical_memory_without_model_is_labelled_lexical():
    m = c.post("/api/memory", json={"body": "I enjoy hiking in the mountains"}, headers=A).json(); c.post("/api/memory", json={"body": "My cat is called Pixel"}, headers=A)
    st = c.get("/api/memory/status", headers=A).json(); assert st["kind"] == "lexical" and st["semantic"] is False and st["embedding_model"] == "hash-256"
    top = c.get("/api/memory?q=a mountain hiking trip", headers=A).json(); assert top[0]["id"] == m["id"] and top[0]["score"] > 0.2 and all("hiking" in x["body"] for x in top)
def test_model_embeddings_via_stub_match_without_shared_words(stub):
    m = c.post("/api/memory", json={"body": "I love Rust"}, headers=A).json(); assert m["emb_model"] == "ollama:nomic-embed-text"
    r = c.get("/api/memory?q=write some python", headers=A).json(); assert any(x["id"] == m["id"] and x["score"] > 0.9 for x in r) and c.get("/api/memory/status", headers=A).json()["semantic"] is True
def test_stale_memories_are_reembedded_when_provider_changes(stub, monkeypatch):
    live = os.environ["OLLAMA_URL"]; monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9")
    m = c.post("/api/memory", json={"body": "I cook pizza every friday"}, headers=A).json(); assert m["emb_model"] == "hash-256"
    monkeypatch.setenv("OLLAMA_URL", live); assert c.get("/api/memory/status", headers=A).json()["stale"] >= 1
    assert any(x["id"] == m["id"] for x in c.get("/api/memory?q=what food do I eat", headers=A).json())
    assert core.rows("SELECT emb_model FROM memory WHERE id=?", (m["id"],))[0]["emb_model"] == "ollama:nomic-embed-text" and c.get("/api/memory/status", headers=A).json()["stale"] == 0
def test_reindex_endpoint_and_edit_reembeds(stub):
    r = c.post("/api/memory/reindex", headers=A).json(); assert r["embedding_model"] == "ollama:nomic-embed-text" and r["reindexed"] >= 1
    m = c.post("/api/memory", json={"body": "I like tea"}, headers=A).json(); c.patch(f"/api/memory/{m['id']}", json={"body": "I write Python code"}, headers=A)
    assert any(x["id"] == m["id"] for x in c.get("/api/memory?q=compiler", headers=A).json())
def test_memory_can_be_switched_off_by_the_user(stub):
    c.post("/api/memory", json={"body": "My secret codename is Bluebird programming"}, headers=A)
    cid = newc(); chat(cid, "tell me about programming"); assert "Bluebird" in Stub.last["messages"][0]["content"]
    assert c.put("/api/settings", json={"memory_enabled": False}, headers=A).json() == {"memory_enabled": False}
    chat(cid, "tell me about programming again"); assert "Bluebird" not in Stub.last["messages"][0]["content"]
    c.put("/api/settings", json={"memory_enabled": True}, headers=A); assert c.get("/api/settings", headers=B).json() == {"memory_enabled": True}
@sqlite_only
def test_v02_database_upgrades_in_place_and_memories_get_embedded(monkeypatch):
    p = _d + "/v02.db"; con = sqlite3.connect(p)
    con.executescript("""CREATE TABLE conversations(id INTEGER PRIMARY KEY,title TEXT,created TEXT,user_id INT DEFAULT 0,pinned INT DEFAULT 0,archived INT DEFAULT 0);
CREATE TABLE messages(id INTEGER PRIMARY KEY,conv_id INTEGER,role TEXT,content TEXT,provider TEXT,model TEXT,created TEXT);
CREATE TABLE users(id INTEGER PRIMARY KEY,username TEXT UNIQUE,pw_hash TEXT,role TEXT,created TEXT);
CREATE TABLE memory(id INTEGER PRIMARY KEY,user_id INT,body TEXT,created TEXT);""")
    con.execute("INSERT INTO users VALUES(1,'oldtimer',?, 'admin','x')", (auth.hash_pw("password123", n=auth.LEGACY_ITERATIONS).split("$", 1)[1].split("$", 1)[1],)); con.execute("INSERT INTO conversations(id,title,created,user_id) VALUES(7,'kept chat','x',1)")
    con.execute("INSERT INTO memory VALUES(1,1,'I enjoy hiking in the mountains','x')"); con.commit(); con.close(); monkeypatch.setenv("NEXORA_DB", p)
    t = c.post("/api/auth/login", json=dict(username="oldtimer", password="password123")).json()["token"]; h = {"Authorization": "Bearer " + t}
    assert [x["title"] for x in c.get("/api/conversations", headers=h).json()] == ["kept chat"] and core.rows("SELECT emb_model FROM memory")[0]["emb_model"] is None
    assert c.get("/api/memory?q=hiking mountains", headers=h).json()[0]["id"] == 1 and core.rows("SELECT emb_model FROM memory")[0]["emb_model"] == "hash-256" and core.db_info()["revision"] == "0006"

# ---- twelve-agent orchestration ----
def test_agent_catalog_requires_auth_and_exposes_twelve_specialists():
    assert c.get('/api/agents').status_code == 401
    r = c.get('/api/agents', headers=A)
    assert r.status_code == 200 and r.json()['count'] == 12
    assert len({x['id'] for x in r.json()['agents']}) == 12
    assert r.json()['execution'] == 'parallel-dependency-aware'

def test_agent_orchestration_runs_all_specialists_and_persists_user_scoped_task(monkeypatch):
    from nexora import agents
    calls = []
    monkeypatch.setattr(agents.memory, 'enabled', lambda uid: False)
    def fake_generate(msgs, provider=None, timeout=None):
        calls.append((msgs, provider))
        return {'text': f"Output {len(calls)}", 'provider': 'ollama', 'model': 'test-model',
                'prompt_tokens': 10, 'completion_tokens': 5}
    monkeypatch.setattr(agents.gateway, 'generate', fake_generate)
    cid = newc(A)
    r = c.post('/api/agents/run', json={'task': 'Build a secure sample application', 'conversation_id': cid}, headers=A)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data['status'] == 'done' and data['agent_count'] == 12
    assert len(data['agents']) == len(calls) == len(data['trace']) == 12
    assert data['agents'][0]['agent_id'] == 'orchestrator'
    assert data['agents'][-1]['agent_id'] == 'optimizer'
    task = core.rows('SELECT * FROM tasks WHERE id=? AND user_id=?', (data['task_id'], 1))[0]
    assert task['status'] == 'done' and task['intent'] == 'agent_orchestration'
    assert len(json.loads(task['plan'])) == 12
    assert len(core.rows('SELECT * FROM usage WHERE user_id=? AND model=?', (1, 'test-model'))) >= 12
    assert data['task_id'] not in [x['id'] for x in c.get('/api/tasks', headers=B).json()]

def test_agent_orchestration_refuses_fake_builtin_output_and_records_failure(monkeypatch):
    from nexora import agents, gateway
    monkeypatch.setattr(agents.memory, 'enabled', lambda uid: False)
    monkeypatch.setattr(agents.gateway, 'generate', lambda *a, **k: {
        'text': 'Built-in informational fallback', 'provider': 'builtin', 'model': 'none',
        'prompt_tokens': 1, 'completion_tokens': 1})
    r = c.post('/api/agents/run', json={'task': 'Do actual research'}, headers=A)
    assert r.status_code == 503 and 'No language model' in r.text
    failed = core.rows("SELECT * FROM tasks WHERE intent='agent_orchestration' AND user_id=? ORDER BY id DESC LIMIT 1", (1,))[0]
    assert failed['status'] == 'failed'

def test_agent_orchestration_rejects_other_users_conversation_and_invalid_provider(monkeypatch):
    from nexora import agents
    monkeypatch.setattr(agents.memory, 'enabled', lambda uid: False)
    cid = newc(A)
    assert c.post('/api/agents/run', json={'task': 'hello', 'conversation_id': cid}, headers=B).status_code == 404
    assert c.post('/api/agents/run', json={'task': 'hello', 'provider': 'surprise'}, headers=A).status_code == 422

def test_data_intelligence_http_api_is_authenticated_and_user_scoped():
    raw=b'city,population\nA,10\nB,20\nB,20\n'
    up=c.post('/api/data/upload?name=demo.csv',content=raw,headers=A)
    assert up.status_code==200,up.text
    did=up.json()['id']
    profile=c.get(f'/api/data/{did}/profile',headers=A).json()
    assert profile['rows']==3 and profile['duplicates']==1
    assert next(x for x in profile['columns'] if x['name']=='population')['mean']==pytest.approx(50/3)
    assert c.get(f'/api/data/{did}/profile',headers=B).status_code==404
    assert c.get(f'/api/data/{did}/export.csv',headers=A).status_code==200
    assert c.post('/api/data/upload?name=bad.exe',content=b'x',headers=A).status_code==422
    assert c.get(f'/api/data/{did}/profile').status_code==401

def test_website_project_http_crud_zip_and_isolation():
    r=c.post('/api/websites',json={'name':'API Test','files':{'index.html':'<h1>Hello</h1>','styles.css':'h1{color:blue}'}},headers=A)
    assert r.status_code==200,r.text
    pid=r.json()['id']
    assert c.get(f'/api/websites/{pid}',headers=A).json()['files_content']['index.html']=='<h1>Hello</h1>'
    assert c.put(f'/api/websites/{pid}/file',json={'path':'app.js','content':'console.log(1)'},headers=A).status_code==200
    z=c.get(f'/api/websites/{pid}/export.zip',headers=A)
    assert z.status_code==200 and z.content[:2]==b'PK'
    assert c.get(f'/api/websites/{pid}',headers=B).status_code==404
    assert c.post('/api/websites',json={'name':'bad','files':{'../outside.txt':'x'}},headers=A).status_code==422

def test_provider_and_database_status_require_auth():
    assert c.get('/api/database/status').status_code==401
    assert c.get('/api/database/status',headers=A).json()['status']=='ok'

def test_tools_registry_executes_only_validated_user_scoped_tools():
    r=c.post('/api/tools/calc/execute',json={'arguments':{'expression':'12*7'}},headers=A)
    assert r.status_code==200 and r.json()['result']=='84'
    assert c.post('/api/tools/calc/execute',json={'arguments':{'expression':"__import__('os')"}},headers=A).status_code==422
    assert c.post('/api/tools/file_write/execute',json={'arguments':{'name':'safe.txt','content':'ok'}},headers=A).status_code==422
    w=c.post('/api/tools/file_write/execute',json={'approved':True,'arguments':{'name':'safe.txt','content':'ok'}},headers=A)
    assert w.status_code==200
    assert c.post('/api/tools/isolated_code_execution/execute',json={'approved':True},headers=A).status_code==422   # v0.6: real sandboxed tool; missing arguments are invalid (was a 503 stub)
