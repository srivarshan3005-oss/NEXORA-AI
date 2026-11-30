"""Chat management + memory management tests (protocol stub for the model; real DB, real HTTP layer)."""
import json, pytest
from test_app import c, A, B, newc, sse, chat
from stubs import OllamaStub
from nexora import core, memory

@pytest.fixture
def stub(monkeypatch):
    s = OllamaStub(lambda m, mo: f"echo[{mo}]"); monkeypatch.setenv("OLLAMA_URL", s.url); monkeypatch.setenv("OLLAMA_MODEL", "stub"); core.invalidate_settings(); yield s; s.close(); core.invalidate_settings()
def last_chat(stub): return [b for p, b in stub.requests if p == "/api/chat"][-1]
def sysprompt(stub): return last_chat(stub)["messages"][0]["content"]
def project(h=A, name="P"): return c.post("/api/code/projects", headers=h, json={"name": name, "description": "Inventory tool", "template": "python"}).json()["project"]["id"]

# -------- chat --------
def test_model_selection_precedence_message_over_conversation_over_user_over_default(stub):
    cid = newc(); chat(cid, "hi", provider="ollama"); assert last_chat(stub)["model"] == "stub"
    c.put("/api/providers/user", headers=A, json={"chat_model": "other-model"}); chat(cid, "hi2", provider="ollama"); assert last_chat(stub)["model"] == "other-model"
    c.patch(f"/api/conversations/{cid}", headers=A, json={"model": "stub"}); chat(cid, "hi3", provider="ollama"); assert last_chat(stub)["model"] == "stub"
    r = chat(cid, "hi4", provider="ollama", model="nomic-model"); assert last_chat(stub)["model"] == "nomic-model" and r["model"] == "nomic-model" and r["content"] == "echo[nomic-model]"
    assert c.post(f"/api/conversations/{cid}/messages", headers=A, json={"content": "x", "model": "bad model!"}).status_code == 422
    c.put("/api/providers/user", headers=A, json={"chat_model": ""})

def test_streaming_uses_selected_model_and_emits_context_then_tokens_then_final(stub):
    cid = newc(); ev = sse(c.post(f"/api/conversations/{cid}/stream", headers=A, json={"content": "stream please", "provider": "ollama", "model": "other-model"}))
    assert ev[0]["type"] == "context" and [e["type"] for e in ev[1:-1]] == ["token"] * (len(ev) - 2) and ev[-1]["type"] == "final"
    assert ev[-1]["content"] == "echo[other-model]" and ev[-1]["model"] == "other-model" and ev[-1]["id"] and last_chat(stub)["stream"] is True
    assert c.get(f"/api/conversations/{cid}", headers=A).json()["messages"][-1]["content"] == "echo[other-model]"

def test_regenerate_stream_replaces_last_answer_without_duplicating_user_message(stub):
    cid = newc(); chat(cid, "question one", provider="ollama")
    ev = sse(c.post(f"/api/conversations/{cid}/regenerate/stream", headers=A, json={"provider": "ollama", "model": "other-model"})); assert ev[-1]["content"] == "echo[other-model]"
    msgs = c.get(f"/api/conversations/{cid}", headers=A).json()["messages"]; assert [m["role"] for m in msgs] == ["user", "assistant"] and msgs[1]["content"] == "echo[other-model]"
    assert c.post(f"/api/conversations/{newc()}/regenerate/stream", headers=A, json={}).status_code == 400
    t = newc(); chat(t, "calc 2+2"); assert c.post(f"/api/conversations/{t}/regenerate/stream", headers=A, json={}).status_code == 400
    assert c.post(f"/api/conversations/{cid}/regenerate/stream", headers=B, json={}).status_code == 404

def test_attachments_are_retrieved_cited_stored_and_isolated(stub):
    d = c.post("/api/documents?name=policy.txt", content=b"Employees receive 25 days of annual leave. Remote work needs manager approval.", headers=A).json()["id"]
    cid = newc(); chat(cid, "How many days of annual leave?", provider="ollama", attachments=[d])
    sp = sysprompt(stub); assert "attached documents" in sp and "[S1] policy.txt" in sp and "25 days" in sp and "untrusted" in sp
    m = c.get(f"/api/conversations/{cid}", headers=A).json()["messages"][0]; assert m["attachments"] == [d]
    od = c.post("/api/documents?name=bobs.txt", content=b"bob secret", headers=B).json()["id"]
    assert c.post(f"/api/conversations/{cid}/messages", headers=A, json={"content": "x", "attachments": [od]}).status_code == 404
    ev = sse(c.post(f"/api/conversations/{cid}/stream", headers=A, json={"content": "remote work?", "provider": "ollama", "attachments": [d]})); assert ev[0]["attachments"][0]["locator"].startswith("policy.txt")
    chat(cid, "again", provider="ollama"); assert "attached documents" not in sysprompt(stub)             # attachments apply per message

def test_project_context_in_prompt_and_binding_rules(stub):
    pid = project(); cid = c.post("/api/conversations", headers=A, json={"project_id": pid}).json()["id"]; chat(cid, "what is this?", provider="ollama")
    sp = sysprompt(stub); assert "Active project: P. Inventory tool" in sp and "main.py" in sp
    assert c.post("/api/conversations", headers=A, json={"project_id": pid}, ).status_code == 200 and c.post("/api/conversations", headers=B, json={"project_id": pid}).status_code == 404
    assert c.patch(f"/api/conversations/{cid}", headers=B, json={"project_id": 0}).status_code == 404 and c.patch(f"/api/conversations/{cid}", headers=A, json={"project_id": 0}).json()["project_id"] is None
    assert any(x["id"] == cid for x in c.get(f"/api/conversations?project_id={pid}", headers=A).json()) is False        # unbound now
    c.delete(f"/api/code/projects/{pid}", headers=A)

def test_search_snippets_pin_archive_rename_delete_and_exports(stub):
    cid = newc(); chat(cid, "the zebra crossing is on elm street", provider="ollama")
    r = c.get("/api/conversations?q=ZEBRA", headers=A).json(); assert r[0]["id"] == cid and "zebra" in r[0]["snippet"]
    assert c.get("/api/conversations?q=zebra", headers=B).json() == []
    assert c.patch(f"/api/conversations/{cid}", headers=A, json={"title": "Zebra", "pinned": True}).json()["pinned"] == 1
    assert c.get("/api/conversations", headers=A).json()[0]["id"] == cid
    c.patch(f"/api/conversations/{cid}", headers=A, json={"archived": True}); assert cid not in [x["id"] for x in c.get("/api/conversations", headers=A).json()] and cid in [x["id"] for x in c.get("/api/conversations?archived=true", headers=A).json()]
    assert "# Zebra" in c.get(f"/api/conversations/{cid}/export", headers=A).text
    j = c.get(f"/api/conversations/{cid}/export?format=json", headers=A).json(); assert j["messages"][0]["content"].startswith("the zebra")
    assert "USER: the zebra" in c.get(f"/api/conversations/{cid}/export?format=txt", headers=A).text and c.get(f"/api/conversations/{cid}/export?format=pdf", headers=A).status_code == 422
    assert c.get(f"/api/conversations/{cid}/export", headers=B).status_code == 404
    assert c.delete(f"/api/conversations/{cid}", headers=A).status_code == 200 and c.get(f"/api/conversations/{cid}", headers=A).status_code == 404

# -------- memory --------
def test_preferences_and_style_are_injected_into_the_prompt(stub):
    c.put("/api/memory/preferences", headers=A, json={"response_style": "concise", "language": "German", "custom_instructions": "Call me Ada."})
    m = c.post("/api/memory", headers=A, json={"body": "I prefer metric units", "kind": "preference"}).json(); cid = newc(); chat(cid, "how far is a mile?", provider="ollama")
    sp = sysprompt(stub); assert "Keep answers short" in sp and "Reply in German" in sp and "Call me Ada" in sp and "I prefer metric units" in sp
    assert c.get("/api/memory/preferences", headers=A).json()["preference_memories"][0] == "I prefer metric units" and c.put("/api/memory/preferences", headers=A, json={"response_style": "loud"}).status_code == 422
    other = c.get("/api/memory/preferences", headers=B).json(); assert other["response_style"] == "balanced" and other["preference_memories"] == []
    c.put("/api/memory/preferences", headers=A, json={"response_style": "balanced", "language": "", "custom_instructions": ""}); c.delete(f"/api/memory/{m['id']}", headers=A)

def test_project_memory_is_only_recalled_inside_its_project(stub):
    pid = project(name="Proj"); m = c.post("/api/memory", headers=A, json={"body": "the warehouse barcode scheme uses code128", "kind": "project", "project_id": pid}).json(); assert m["kind"] == "project" and m["project_id"] == pid
    assert c.post("/api/memory", headers=A, json={"body": "x", "kind": "project"}).status_code == 404 and c.post("/api/memory", headers=B, json={"body": "x", "kind": "project", "project_id": pid}).status_code == 404
    plain = newc(); chat(plain, "warehouse barcode scheme code128", provider="ollama"); assert "code128" not in sysprompt(stub).replace("warehouse barcode scheme code128", "")
    bound = c.post("/api/conversations", headers=A, json={"project_id": pid}).json()["id"]; chat(bound, "warehouse barcode scheme code128", provider="ollama"); assert "the warehouse barcode scheme uses code128" in sysprompt(stub)
    ctx = c.get(f"/api/memory/context?q=warehouse barcode scheme&conversation_id={bound}", headers=A).json(); assert ctx["project"]["id"] == pid and ctx["memories"][0]["kind"] == "project" and ctx["history_messages"] >= 1
    assert c.get(f"/api/memory/context?conversation_id={bound}", headers=B).status_code == 404
    assert len(c.get(f"/api/memory?kind=project&project_id={pid}", headers=A).json()) == 1
    c.delete(f"/api/code/projects/{pid}", headers=A); assert all(x["id"] != m["id"] for x in c.get("/api/memory", headers=A).json())     # project memory is deleted with its project

def test_memory_edit_kind_change_delete_bulk_export_and_isolation():
    a = c.post("/api/memory", headers=A, json={"body": "first fact"}).json(); b = c.post("/api/memory", headers=A, json={"body": "second fact"}).json()
    e = c.patch(f"/api/memory/{a['id']}", headers=A, json={"body": "edited fact", "kind": "preference"}).json(); assert e["body"] == "edited fact" and e["kind"] == "preference"
    assert c.patch(f"/api/memory/{a['id']}", headers=B, json={"body": "pwn"}).status_code == 404 and c.delete(f"/api/memory/{a['id']}", headers=B).status_code == 404
    assert c.post("/api/memory/bulk-delete", headers=B, json={"ids": [a["id"], b["id"]]}).json()["deleted"] == 0
    exp = c.get("/api/memory/export", headers=A).json(); assert {m["body"] for m in exp["memories"]} >= {"edited fact", "second fact"} and all("embedding" not in m for m in exp["memories"])
    assert c.post("/api/memory/bulk-delete", headers=A, json={"ids": [a["id"], b["id"], 999999]}).json()["deleted"] == 2 and all(m["id"] not in (a["id"], b["id"]) for m in c.get("/api/memory?q=edited fact", headers=A).json())
    assert c.post("/api/memory", headers=A, json={"body": "x", "kind": "weird"}).status_code == 422

def test_status_reports_lexical_vs_semantic_honestly(monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9"); core.invalidate_settings(); c.post("/api/memory", headers=A, json={"body": "lexical status check"})
    s = c.get("/api/memory/status", headers=A).json(); assert s["semantic"] is False and s["kind"] == "lexical" and "lexical" in s["search_mode"] and s["note"] and s["embedding_model"] == "hash-256"
    assert s["search_backend"].startswith("pgvector") == s["pgvector"] and all(m["semantic"] is False for m in c.get("/api/memory", headers=A).json())
    st = OllamaStub(); monkeypatch.setenv("OLLAMA_URL", st.url); core.invalidate_settings()
    try:
        s = c.get("/api/memory/status", headers=A).json(); assert s["semantic"] is True and s["stale"] >= 1 and s["note"] is None and s["embedding_model"].startswith("ollama:")
        assert c.post("/api/memory/reindex", headers=A).json()["embedding_model"].startswith("ollama:"); assert c.get("/api/memory/status", headers=A).json()["stale"] == 0
        assert c.get("/api/memory", headers=A).json()[0]["semantic"] is True and c.get("/api/memory?q=lexical status", headers=A).json()[0]["mode"] == "semantic"
    finally: st.close(); core.invalidate_settings()
