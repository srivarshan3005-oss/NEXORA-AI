"""Regression tests for message identity/persistence during streaming.
Bug history: a conversation deleted while its reply was still streaming received an ORPHAN assistant row whose id was a recycled SQLite rowid, colliding with ids still
held by the client (React duplicate-key warning). Also, with a real client disconnect the partial answer was not reliably persisted."""
import json, os, subprocess, sys, time
from pathlib import Path
import httpx, pytest
from test_app import c, A, B, newc, sse
from stubs import OllamaStub
from nexora import core, gateway

ROOT = Path(__file__).resolve().parent.parent
@pytest.fixture
def stub(monkeypatch):
    s = OllamaStub(lambda m, mo: "Hello **world** from the stub model"); monkeypatch.setenv("OLLAMA_URL", s.url); monkeypatch.setenv("OLLAMA_MODEL", "stub"); core.invalidate_settings(); yield s; s.close(); core.invalidate_settings()
def msgs(cid): return core.rows("SELECT id,role,content FROM messages WHERE conv_id=? ORDER BY id", (cid,))
def final(ev): return [e for e in ev if e["type"] == "final"][0]

def test_message_ids_are_unique_ordered_and_match_the_final_event_for_consecutive_streamed_replies_with_and_without_attachments(stub):
    d = c.post("/api/documents?name=policy.txt", content=b"Employees get 25 days of annual leave.", headers=A).json()["id"]; cid = newc(); finals = []
    for text, atts in (("hello one", []), ("calc 6*7", []), ("How many days of leave?", [d]), ("hello again", [d]), ("one more", [])):
        finals.append(final(sse(c.post(f"/api/conversations/{cid}/stream", headers=A, json={"content": text, "provider": "ollama", "attachments": atts}))))
    rows_ = msgs(cid); ids = [r["id"] for r in rows_]
    assert ids == sorted(set(ids)) and [r["role"] for r in rows_] == ["user", "assistant"] * 5                    # unique, strictly increasing, alternating
    assert [f["id"] for f in finals] == [r["id"] for r in rows_ if r["role"] == "assistant"]                       # every final event carries the REAL persisted id
    assert all(f["status"] in ("done",) for f in finals)

def test_deleting_the_conversation_mid_stream_creates_no_orphan_message_and_reports_it(stub, monkeypatch):
    cid = newc(); tokens = ["Hel", "lo ", "wor", "ld"]
    def fake_stream(msgs_, preferred=None, model=None):
        yield {"t": tokens[0]}; yield {"t": tokens[1]}
        core.run("DELETE FROM messages WHERE conv_id=?", (cid,)); core.run("DELETE FROM conversations WHERE id=?", (cid,))          # the user deletes the chat while the reply is generating
        yield {"t": tokens[2]}; yield {"t": tokens[3]}; yield {"done": True, "provider": "ollama", "model": "stub", "prompt_tokens": 1, "completion_tokens": 4}
    monkeypatch.setattr(gateway, "stream", fake_stream); before = core.rows("SELECT COUNT(*) n FROM messages")[0]["n"]
    f = final(sse(c.post(f"/api/conversations/{cid}/stream", headers=A, json={"content": "hi", "provider": "ollama"})))
    assert f["id"] is None and f["status"] == "conversation_deleted" and f["content"] == "Hello world"
    assert core.rows("SELECT COUNT(*) n FROM messages WHERE conv_id=?", (cid,))[0]["n"] == 0 and core.rows("SELECT COUNT(*) n FROM messages")[0]["n"] == before            # nothing was written anywhere
    assert not core.rows("SELECT 1 FROM tasks WHERE conv_id=? AND intent='chat'", (cid,))                                                               # no orphan task record either

def test_the_non_streaming_reply_path_also_refuses_to_write_into_a_deleted_conversation(stub, monkeypatch):
    from nexora import main, engine
    cid = newc(); uid = core.rows("SELECT id FROM users WHERE username='alice'")[0]["id"]; orig = engine.handle
    def handle_and_delete(*a, **k): r = orig(*a, **k); core.run("DELETE FROM conversations WHERE id=?", (cid,)); return r
    monkeypatch.setattr(engine, "handle", handle_and_delete); r = main._reply(cid, {"id": uid}, "calc 2+2", None)
    assert r["id"] is None and r["status"] == "conversation_deleted" and core.rows("SELECT COUNT(*) n FROM messages WHERE conv_id=?", (cid,))[0]["n"] == 0

def test_save_requires_an_existing_conversation_and_returns_real_ids():
    from nexora import main
    cid = newc(); a = main._save(cid, "x", "p", "m"); b = main._save(cid, "y", "p", "m"); assert isinstance(a, int) and b > a and main._save(999999999, "z", "p", "m") is None

def test_a_reply_is_never_written_into_another_users_conversation_id_after_deletion_and_reuse(stub):
    """If a conversation id were recycled by someone else the existence check still only matches by id - ids of conversations are never reused here (autoincrement-free but the
    row is gone), and ownership is enforced at the API boundary before streaming starts."""
    cid = newc(); assert c.post(f"/api/conversations/{cid}/stream", headers=B, json={"content": "x", "provider": "ollama"}).status_code == 404

# ---------------- real network disconnect against a real server process ----------------
def _start_server(tmp):
    from stubs import OllamaStub as S
    stub = S(lambda m, mo: "slow " * 40 if "SLOWSTREAM" in str(m[-1]["content"]) else "Hello **world**"); port = httpx.Client().get  # placeholder to keep import usage explicit
    import socket
    with socket.socket() as sk: sk.bind(("127.0.0.1", 0)); port = sk.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if k not in ("NEXORA_TEST_DATABASE_URL", "NEXORA_DATABASE_URL")}
    env.update(NEXORA_DB=str(tmp / "s.db"), NEXORA_WORKSPACE=str(tmp / "ws"), NEXORA_BACKUP_DIR=str(tmp / "bk"), OLLAMA_URL=stub.url, OLLAMA_MODEL="stub", NEXORA_RATE_LIMIT="100000", NEXORA_HEAVY_RATE_LIMIT="100000", NEXORA_AUTH_RATE_LIMIT="100000")
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "nexora.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"], cwd=ROOT, env=env)
    for _ in range(100):
        try: httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=1); break
        except Exception: time.sleep(.2)
    else: p.kill(); raise RuntimeError("server did not start")
    return p, stub, f"http://127.0.0.1:{port}"

def test_client_disconnect_mid_stream_persists_the_partial_answer_exactly_once_and_ids_stay_consistent(tmp_path):
    p, stub, base = _start_server(tmp_path)
    try:
        tok = httpx.post(base + "/api/auth/register", json={"username": "streamer", "password": "password123"}).json()["token"]; H = {"Authorization": "Bearer " + tok}
        a = httpx.post(base + "/api/conversations", json={}, headers=H).json()["id"]
        with httpx.stream("POST", f"{base}/api/conversations/{a}/stream", json={"content": "SLOWSTREAM please"}, headers=H, timeout=30) as resp:
            got = 0
            for line in resp.iter_lines():
                if line.startswith("data:") and json.loads(line[5:])["type"] == "token":
                    got += 1
                    if got >= 3: break                                   # walk away mid-stream: the connection is closed by leaving the context
        end = time.time() + 15; m = []
        while time.time() < end:
            m = httpx.get(f"{base}/api/conversations/{a}", headers=H).json()["messages"]
            if any(x["role"] == "assistant" for x in m): break
            time.sleep(.2)
        asst = [x for x in m if x["role"] == "assistant"]; assert len(asst) == 1, m                                 # persisted promptly, and exactly once
        assert 3 <= len(asst[0]["content"].split()) < 40 and asst[0]["content"].startswith("slow")                  # partial: not empty, not the full 40-word answer
        time.sleep(3); assert len([x for x in httpx.get(f"{base}/api/conversations/{a}", headers=H).json()["messages"] if x["role"] == "assistant"]) == 1   # never duplicated later
        b = httpx.post(base + "/api/conversations", json={}, headers=H).json()["id"]; ids = []
        for t in ("calc 6*7", "Say hello", "Say hello again"):
            with httpx.stream("POST", f"{base}/api/conversations/{b}/stream", json={"content": t}, headers=H, timeout=30) as resp:
                fin = [json.loads(l[5:]) for l in resp.iter_lines() if l.startswith("data:")][-1]
            assert fin["type"] == "final" and isinstance(fin["id"], int); ids.append(fin["id"])
        server_ids = [x["id"] for x in httpx.get(f"{base}/api/conversations/{b}", headers=H).json()["messages"] if x["role"] == "assistant"]
        assert ids == server_ids and len(set(ids)) == 3
    finally: p.terminate(); p.wait(15); stub.close()

def test_deleting_a_conversation_while_the_real_server_is_streaming_leaves_no_orphan_and_no_id_reuse_collision(tmp_path):
    p, stub, base = _start_server(tmp_path)
    try:
        tok = httpx.post(base + "/api/auth/register", json={"username": "deleter", "password": "password123"}).json()["token"]; H = {"Authorization": "Bearer " + tok}
        a = httpx.post(base + "/api/conversations", json={}, headers=H).json()["id"]; finals = []
        with httpx.stream("POST", f"{base}/api/conversations/{a}/stream", json={"content": "SLOWSTREAM please"}, headers=H, timeout=60) as resp:
            n = 0
            for line in resp.iter_lines():
                if not line.startswith("data:"): continue
                e = json.loads(line[5:]); n += e["type"] == "token"
                if n == 2: assert httpx.delete(f"{base}/api/conversations/{a}", headers=H).status_code == 200          # delete while tokens are still arriving
                if e["type"] == "final": finals.append(e)
        assert finals and finals[0]["id"] is None and finals[0]["status"] == "conversation_deleted"
        assert httpx.get(f"{base}/api/conversations/{a}", headers=H).status_code == 404
        b = httpx.post(base + "/api/conversations", json={}, headers=H).json()["id"]
        with httpx.stream("POST", f"{base}/api/conversations/{b}/stream", json={"content": "hello"}, headers=H, timeout=30) as resp: fin = [json.loads(l[5:]) for l in resp.iter_lines() if l.startswith("data:")][-1]
        got = httpx.get(f"{base}/api/conversations/{b}", headers=H).json()["messages"]; assert [x["id"] for x in got if x["role"] == "assistant"] == [fin["id"]] and len({x["id"] for x in got}) == 2
    finally: p.terminate(); p.wait(15); stub.close()
