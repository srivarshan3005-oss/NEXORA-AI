"""Agents invoking registry tools: default-deny allowlist, execution as the job owner through the registry (validation, permissions, audit), one bounded round.
The model is an Ollama protocol stub that asks for tools on purpose; this proves the mechanism, not model judgement."""
import json, time, pytest
from test_app import c, A, B
from stubs import OllamaStub
from nexora import agents, core

SECRET_B = "BOB-ONLY-SECRET-CONTENT"
def wait(jid, t=30):
    end = time.time() + t
    while time.time() < end:
        j = c.get(f"/api/agents/jobs/{jid}", headers=A).json()
        if j["status"] in ("completed", "failed", "cancelled"): return j
        time.sleep(.1)
    raise AssertionError("job did not finish")

@pytest.fixture
def env(monkeypatch):
    mine = c.post("/api/code/projects", headers=A, json={"name": "mine", "template": "python"}).json()["project"]["id"]
    c.put(f"/api/code/projects/{mine}/file", headers=A, json={"path": "notes.txt", "content": "ALICE-FILE-CONTENT\n"})
    theirs = c.post("/api/code/projects", headers=B, json={"name": "theirs", "template": "python"}).json()["project"]["id"]
    c.put(f"/api/code/projects/{theirs}/file", headers=B, json={"path": "secret.txt", "content": SECRET_B + "\n"})
    seen = {"followups": []}
    def reply(msgs, model):
        u = msgs[-1]["content"]
        if "ROLE: Developer" in u and "TOOL RESULTS" not in u:
            return json.dumps({"tool_calls": [{"tool": "project_read_file", "arguments": {"project_id": mine, "path": "notes.txt"}},
                                              {"tool": "file_write", "arguments": {"name": "x.txt", "content": "nope"}},                       # not on the allowlist
                                              {"tool": "project_read_file", "arguments": {"project_id": theirs, "path": "secret.txt"}}]})   # another user's project
        if "TOOL RESULTS" in u: seen["followups"].append(u); return "Developer final answer using tools."
        return "OUT"
    s = OllamaStub(reply); monkeypatch.setenv("OLLAMA_URL", s.url); core.invalidate_settings(); monkeypatch.setattr(agents.memory, "enabled", lambda uid: False)
    yield dict(mine=mine, theirs=theirs, seen=seen); s.close(); core.invalidate_settings()

def _audit(tool):
    a = c.get("/api/tools/audit?limit=500&tool=" + tool, headers=A).json(); return a["entries"]

def test_agent_requests_tools_allowed_one_runs_denied_one_is_blocked_and_other_users_data_is_unreachable(env):
    before_read, before_write = len(_audit("project_read_file")), len(_audit("file_write"))
    jid = c.post("/api/agents/jobs", headers=A, json={"task": "Inspect my project", "roles": ["coding"]}).json()["id"]; j = wait(jid); assert j["status"] == "completed", j.get("error")
    dev = next(a for a in j["result"]["agents"] if a["agent_id"] == "developer")
    assert [(t["tool"], t["status"]) for t in dev["tool_calls"]] == [("project_read_file", "completed"), ("file_write", "denied"), ("project_read_file", "error")]
    fu = env["seen"]["followups"][0]; assert "ALICE-FILE-CONTENT" in fu and SECRET_B not in fu and "is not permitted to use file_write" in fu     # the model only saw its own user's data
    assert dev["output"] == "Developer final answer using tools."
    ev = [json.loads(e["payload"]) for e in c.get(f"/api/agents/jobs/{jid}/events", headers=A).json()["events"] if e["kind"] == "tool_call"]; assert [e["status"] for e in ev] == ["completed", "denied", "error"]
    assert len(_audit("file_write")) == before_write                                                  # the denied call never reached the registry
    new = _audit("project_read_file")[: len(_audit("project_read_file")) - before_read]; assert sorted(r["status"] for r in new)[:1] and any(r["status"] == "completed" for r in new)   # the allowed call is audited

def test_user_level_tool_switch_is_honoured_for_agent_calls(env):
    assert c.put("/api/tools/project_read_file/permission", headers=A, json={"enabled": False}).status_code == 200
    try:
        jid = c.post("/api/agents/jobs", headers=A, json={"task": "Inspect my project", "roles": ["coding"]}).json()["id"]; j = wait(jid)
        dev = next(a for a in j["result"]["agents"] if a["agent_id"] == "developer"); assert dev["tool_calls"][0] == {"tool": "project_read_file", "status": "error"}
        assert "ALICE-FILE-CONTENT" not in env["seen"]["followups"][0]
    finally: c.put("/api/tools/project_read_file/permission", headers=A, json={"enabled": True})

def test_allowlist_is_default_deny_and_read_only():
    assert not agents.registry_allowed("orchestrator", "project_read_file") and not agents.registry_allowed("developer", "file_write") and not agents.registry_allowed("unknown", "calc")
    from nexora import toolreg
    for aid, names in agents.REGISTRY_TOOLS.items():
        for n in names: assert n in toolreg.REG and toolreg.REG[n].permission == "read" and not toolreg.REG[n].approval, (aid, n)
