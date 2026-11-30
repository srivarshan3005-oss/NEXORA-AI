"""Specialist-role mapping, subset orchestration and model-backed routing. Model outputs come from a protocol stub (contract tests, not live AI)."""
import json, time, pytest
from test_app import c, A, B
from stubs import OllamaStub
from nexora import agents, core

LEGACY = {"orchestrator", "planner", "researcher", "architect", "developer", "frontend", "backend", "database", "security", "tester", "reviewer", "optimizer"}
@pytest.fixture
def stub(monkeypatch):
    h = {"routing": '["debugging", "security_review"]'}
    def reply(msgs, model):
        u = msgs[-1]["content"]
        if u.startswith("ROLES:"): return h["routing"]
        return "OUT:" + (u.split("ROLE: ")[1].split("\n")[0] if "ROLE: " in u else "x")
    s = OllamaStub(reply); s.h = h; monkeypatch.setenv("OLLAMA_URL", s.url); core.invalidate_settings(); monkeypatch.setattr(agents.memory, "enabled", lambda uid: False); yield s; s.close(); core.invalidate_settings()
def wait(jid, h=A, t=30):
    end = time.time() + t
    while time.time() < end:
        j = c.get(f"/api/agents/jobs/{jid}", headers=h).json()
        if j["status"] in ("completed", "failed", "cancelled"): return j
        time.sleep(.1)
    raise AssertionError("job did not finish")

def test_all_requested_roles_exist_and_map_only_to_legacy_ids():
    r = c.get("/api/agents/roles", headers=A).json()["roles"]
    assert [x["role"] for x in r] == ["orchestrator", "research", "reasoning", "coding", "debugging", "planning", "data_analysis", "document", "website_builder", "security_review", "testing", "quality_assurance"]
    assert all(set(x["agent_ids"]) <= LEGACY and x["fit"] in ("exact", "composed") for x in r)
    assert {x["role"] for x in r if x["fit"] == "exact"} >= {"orchestrator", "research", "planning", "security_review", "testing"}
    assert {a["id"] for a in c.get("/api/agents", headers=A).json()["agents"]} == LEGACY           # persisted ids untouched

def test_select_agents_closure_and_focus_overlays():
    s = {a["id"]: a for a in agents.select_agents(["planning"])}; assert set(s) == {"planner", "orchestrator"}
    s = {a["id"]: a for a in agents.select_agents(["debugging"])}
    assert {"developer", "tester", "architect", "planner", "researcher", "orchestrator"} <= set(s) and "root cause" in s["developer"]["focus"] and s["planner"]["focus"] == ""
    assert all(set(a["deps"]) <= set(s) for a in s.values())
    assert len(agents.select_agents(None)) == 12 and len(agents.select_agents(["quality_assurance"])) >= 10
    with pytest.raises(ValueError): agents.select_agents(["nope"])

def test_subset_job_runs_only_selected_specialists_with_model_calls(stub):
    j = c.post("/api/agents/jobs", headers=A, json={"task": "plan a launch", "provider": "ollama", "roles": ["planning"]}).json(); done = wait(j["id"])
    assert done["status"] == "completed", done.get("error"); ids = [x["agent_id"] for x in done["result"]["agents"]]; assert ids == ["orchestrator", "planner"]
    assert done["result"]["verification"]["passed"] and sum(1 for p, _ in stub.requests if p == "/api/chat") == 2 and [a["id"] for a in done["plan"]] == ["orchestrator", "planner"]
    assert all(x["provider"] == "ollama" for x in done["result"]["agents"])

def test_role_focus_reaches_the_model_prompt(stub):
    j = c.post("/api/agents/jobs", headers=A, json={"task": "fix crash", "provider": "ollama", "roles": ["debugging"]}).json(); wait(j["id"])
    prompts = [b["messages"][-1]["content"] for p, b in stub.requests if p == "/api/chat"]; assert any("SPECIALIST ROLE FOCUS" in x and "root cause" in x for x in prompts)

def test_auto_routing_is_done_by_the_model_and_recorded(stub):
    j = c.post("/api/agents/jobs", headers=A, json={"task": "review this crash", "provider": "ollama", "roles": "auto"}).json(); done = wait(j["id"]); assert done["status"] == "completed", done.get("error")
    ids = {x["agent_id"] for x in done["result"]["agents"]}; assert {"security", "developer", "tester"} <= ids and "optimizer" not in ids and len(ids) < 12
    ev = c.get(f"/api/agents/jobs/{j['id']}/events", headers=A).json()["events"]; r = [json.loads(e["payload"]) for e in ev if e["kind"] == "routing"][0]
    assert r["mode"] == "model" and r["roles"] == ["debugging", "security_review"]

def test_auto_routing_falls_back_to_all_specialists_visibly(stub):
    stub.h["routing"] = "I think everything"; j = c.post("/api/agents/jobs", headers=A, json={"task": "anything", "provider": "ollama", "roles": "auto"}).json(); done = wait(j["id"], t=60)
    assert done["status"] == "completed" and len(done["result"]["agents"]) == 12
    assert any(e["kind"] == "routing_fallback" for e in c.get(f"/api/agents/jobs/{j['id']}/events", headers=A).json()["events"])

def test_role_validation_and_isolation():
    assert c.post("/api/agents/jobs", headers=A, json={"task": "x", "roles": ["wizard"]}).status_code == 422
    assert c.post("/api/agents/jobs", headers=A, json={"task": "x", "roles": []}).status_code == 422
    assert c.post("/api/agents/jobs", headers=A, json={"task": "x", "roles": 5}).status_code == 422
    j = c.post("/api/agents/jobs", headers=A, json={"task": "iso", "provider": "ollama", "roles": ["planning"]}).json(); assert c.get(f"/api/agents/jobs/{j['id']}", headers=B).status_code == 404

def test_orphaned_agent_jobs_are_recovered_after_a_restart_and_complete(stub):
    """Simulates a crash: rows left 'running' with no live thread. Startup recovery must re-queue and finish them; repeatedly interrupted jobs are failed, not looped forever."""
    uid = core.rows("SELECT id FROM users WHERE username='alice'")[0]["id"]
    jid = core.run("INSERT INTO agent_jobs(user_id,task,provider,status,plan,messages,created,updated,attempt,roles) VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (uid, "recover me", "ollama", "running", json.dumps(agents.select_agents(["planning"])), "[]", core.now(), core.now(), 1, json.dumps(["planning"])))
    dead = core.run("INSERT INTO agent_jobs(user_id,task,provider,status,plan,messages,created,updated,attempt) VALUES(?,?,?,?,?,?,?,?,?)", (uid, "give up", "ollama", "running", "[]", "[]", core.now(), core.now(), agents.MAX_RECOVERIES))
    assert agents.recover_jobs() == 1
    done = wait(jid); assert done["status"] == "completed" and [x["agent_id"] for x in done["result"]["agents"]] == ["orchestrator", "planner"]
    assert any(e["kind"] == "recovered_after_restart" for e in c.get(f"/api/agents/jobs/{jid}/events", headers=A).json()["events"])
    d = c.get(f"/api/agents/jobs/{dead}", headers=A).json(); assert d["status"] == "failed" and "restarts" in d["error"]
    assert agents.recover_jobs() == 0                                        # nothing left to recover

def test_all_twelve_persisted_specialists_each_make_their_own_real_model_call(stub):
    """Full default job through the REAL gateway/HTTP path (Ollama protocol stub, not a monkeypatched function): every one of the 12 persisted agent IDs must produce its own
    model request carrying its own system prompt, and the orchestrator must run last and receive the specialists' outputs."""
    before = len(stub.requests); j = c.post("/api/agents/jobs", headers=A, json={"task": "Design a small inventory app", "provider": "ollama"}).json(); done = wait(j["id"], t=90)
    assert done["status"] == "completed", done.get("error"); calls = [b for p, b in stub.requests[before:] if p == "/api/chat"]
    assert len(calls) == 12 and {a["agent_id"] for a in done["result"]["agents"]} == LEGACY and all(a["provider"] == "ollama" for a in done["result"]["agents"])
    users = [b["messages"][-1]["content"] for b in calls]                                                       # role identity lives in each specialist's own prompt
    for a in agents.AGENTS: assert sum(f"ROLE: {a['name']}\n" in u for u in users) == 1, a["name"]                # exactly one call per persisted agent
    assert "ROLE: Orchestrator" in users[-1] and "OUT:" in users[-1]                                           # the orchestrator ran last and was given specialist output
    assert done["result"]["verification"]["passed"] and [e["kind"] for e in c.get(f"/api/agents/jobs/{j['id']}/events", headers=A).json()["events"]].count("agent_message") == 12
