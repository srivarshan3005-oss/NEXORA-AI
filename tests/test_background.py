"""Background task tests: lifecycle controls, cooperative pause with checkpoint resume, retry/backoff, duplicate prevention, lease recovery after a
simulated crash, exclusive claiming, scheduling, isolation. Handlers here are real code paths; coordination is tested against the real database."""
import json, threading, time, pytest
from test_app import c, A, B
from stubs import OllamaStub
from nexora import bgtasks, core
UID = lambda name: core.rows("SELECT id FROM users WHERE username=?", (name,))[0]["id"]
ctrl = {"gate": threading.Event(), "seen": [], "calls": 0, "fail_times": 0}

def h_steps(ctx):                      # pausable, checkpointed, cancellable: processes steps 0..9 and records every step it actually executes
    for i in range(int(ctx.checkpoint.get("done", 0)), 10):
        ctx.check()
        if i == 3 and ctrl["gate"] and not ctrl.get("passed"): ctrl["gate"].wait(10)
        ctrl["seen"].append((ctx.id, i)); ctx.save({"done": i + 1}); ctx.progress((i + 1) * 10)
    return {"steps": 10}
def h_count(ctx): ctrl["calls"] += 1; time.sleep(.2); return {"calls": ctrl["calls"]}
def h_flaky(ctx):
    ctrl["calls"] += 1
    if ctrl["calls"] <= ctrl["fail_times"]: raise RuntimeError("boom /secret/path " + "x" * 400)
    return {"ok": True}
bgtasks.register("t_steps", h_steps, title="steps", pausable=True, schedulable=True, dedupe=True)
bgtasks.register("t_count", h_count, title="count", schedulable=True)
bgtasks.register("t_flaky", h_flaky, title="flaky")
bgtasks.register("t_admin", h_count, title="admin only", admin_only=True)
bgtasks.register("t_nopause", h_count, title="no pause")
@pytest.fixture(autouse=True)
def reset():
    core.run("DELETE FROM bg_tasks"); core.run("DELETE FROM bg_task_logs"); ctrl.update(gate=threading.Event(), seen=[], calls=0, fail_times=0, passed=False); yield
    ctrl["gate"].set()
def mk(kind="t_steps", params=None, user="alice", role="admin", **kw): return bgtasks.create(UID(user), role, kind, params or {}, **kw)
def st(tid): return core.rows("SELECT status FROM bg_tasks WHERE id=?", (tid,))[0]["status"]
def wait_for(tid, want, t=15):
    end = time.time() + t
    while time.time() < end:
        if st(tid) in want: return st(tid)
        time.sleep(.05)
    raise AssertionError(f"task {tid} is {st(tid)}, wanted {want}")

def test_run_to_completion_with_progress_logs_and_result():
    ctrl["passed"] = True; t = mk(); assert t["status"] == "queued"; bgtasks.tick(wait=True)
    d = c.get(f"/api/background/{t['id']}", headers=A).json(); assert d["status"] == "completed" and d["progress"] == 100 and d["result"] == {"steps": 10} and d["attempt"] == 1 and d["finished"]
    msgs = [l["message"] for l in c.get(f"/api/background/{t['id']}/logs", headers=A).json()["logs"]]; assert msgs[0] == "queued" and msgs[1].startswith("started") and msgs[-1] == "completed"

def test_api_create_list_filter_kinds_and_status():
    ctrl["passed"] = True; r = c.post("/api/background", headers=A, json={"kind": "t_count", "params": {"x": 1}}); assert r.status_code == 200
    tid = r.json()["id"]; wait_for(tid, ("completed",)); assert any(x["id"] == tid for x in c.get("/api/background?status=completed&kind=t_count", headers=A).json()["tasks"]) and not c.get("/api/background?status=failed", headers=A).json()["tasks"]
    assert c.post("/api/background", headers=A, json={"kind": "nope"}).status_code == 422
    ks = {k["kind"]: k for k in c.get("/api/background/kinds", headers=A).json()["kinds"]}; assert ks["reindex_memory"]["pausable"] and ks["ollama_pull"]["admin_only"] and not ks["document_summarize"]["pausable"]
    s = c.get("/api/background/status", headers=A).json(); assert "at-least-once" in s["guarantees"] and s["worker_owner"] == bgtasks.OWNER

def test_pause_queued_resume_and_cancel_queued():
    t = mk(); assert bgtasks.control(UID("alice"), t["id"], "pause")["status"] == "paused"; assert bgtasks.tick() == []         # paused tasks are not claimed
    assert bgtasks.control(UID("alice"), t["id"], "resume")["status"] == "queued"; ctrl["passed"] = True; bgtasks.tick(wait=True); assert st(t["id"]) == "completed"
    t2 = mk("t_count", {"n": 2}); assert bgtasks.control(UID("alice"), t2["id"], "cancel")["status"] == "cancelled" and bgtasks.tick() == [] and ctrl["calls"] == 0
    assert c.post(f"/api/background/{t2['id']}/resume", headers=A).status_code == 409 and c.post(f"/api/background/{t2['id']}/pause", headers=A).status_code == 409

def test_pause_running_saves_checkpoint_and_resume_continues_without_repeating_steps():
    t = mk(); bgtasks.tick(); wait_for_seen = time.time() + 5
    while len(ctrl["seen"]) < 3 and time.time() < wait_for_seen: time.sleep(.02)
    assert c.post(f"/api/background/{t['id']}/pause", headers=A).json()["status"] == "pausing"; ctrl["gate"].set(); wait_for(t["id"], ("paused",))
    d = c.get(f"/api/background/{t['id']}", headers=A).json(); done_before = d["checkpoint"]["done"]; assert 3 <= done_before < 10 and d["progress"] < 100 and not core.rows("SELECT lease_owner FROM bg_tasks WHERE id=?", (t["id"],))[0]["lease_owner"]
    ctrl["passed"] = True; c.post(f"/api/background/{t['id']}/resume", headers=A); bgtasks.tick(wait=True); wait_for(t["id"], ("completed",))
    steps = [i for tid, i in ctrl["seen"] if tid == t["id"]]; assert steps == list(range(10)), steps          # every step exactly once, in order: resumed, not restarted
    assert any("resuming from checkpoint" in l["message"] for l in c.get(f"/api/background/{t['id']}/logs", headers=A).json()["logs"])

def test_cancel_running_is_cooperative_and_final():
    t = mk(); bgtasks.tick(); time.sleep(.3); assert c.post(f"/api/background/{t['id']}/cancel", headers=A).json()["status"] == "cancelling"; ctrl["gate"].set(); wait_for(t["id"], ("cancelled",))
    assert max(i for _, i in ctrl["seen"]) < 9 and c.post(f"/api/background/{t['id']}/retry", headers=A).json()["status"] == "queued"
    ctrl["passed"] = True; ctrl["seen"].clear(); bgtasks.tick(wait=True); assert st(t["id"]) == "completed" and [i for _, i in ctrl["seen"]] == list(range(10))     # retry starts clean

def test_non_pausable_tasks_refuse_to_pause():
    t = mk("t_nopause"); assert c.post(f"/api/background/{t['id']}/pause", headers=A).status_code == 409 and "cannot be paused" in c.post(f"/api/background/{t['id']}/pause", headers=A).json()["detail"]

def test_automatic_retry_with_backoff_then_success_and_sanitised_errors():
    ctrl["fail_times"] = 1; t = mk("t_flaky"); bgtasks.tick(wait=True); r = core.rows("SELECT status,error,next_run,attempt FROM bg_tasks WHERE id=?", (t["id"],))[0]
    assert r["status"] == "queued" and r["attempt"] == 1 and r["next_run"] > time.time() and "boom" in r["error"] and len(r["error"]) < 400
    assert bgtasks.tick() == []                                                                    # not before the backoff elapses
    core.run("UPDATE bg_tasks SET next_run=? WHERE id=?", (time.time() - 1, t["id"])); bgtasks.tick(wait=True); d = c.get(f"/api/background/{t['id']}", headers=A).json(); assert d["status"] == "completed" and d["attempt"] == 2 and d["error"] is None
def test_permanent_failure_after_max_attempts_and_manual_retry():
    ctrl["fail_times"] = 99; t = mk("t_flaky")
    for _ in range(3): core.run("UPDATE bg_tasks SET next_run=NULL WHERE id=?", (t["id"],)); bgtasks.tick(wait=True)
    d = c.get(f"/api/background/{t['id']}", headers=A).json(); assert d["status"] == "failed" and d["attempt"] == 3 and "boom" in d["error"] and ctrl["calls"] == 3 and c.get(f"/api/background/{t['id']}/logs", headers=A).json()["logs"][-1]["level"] == "error"
    ctrl["fail_times"] = 0; assert c.post(f"/api/background/{t['id']}/retry", headers=A).json()["attempt"] == 0; bgtasks.tick(wait=True); assert st(t["id"]) == "completed"
    assert c.post(f"/api/background/{t['id']}/retry", headers=A).status_code == 409

def test_duplicate_prevention_for_identical_active_tasks():
    a = mk("t_steps", {"p": 1}); assert a["dedupe_key"]
    with pytest.raises(Exception) as e: mk("t_steps", {"p": 1})
    assert "already active" in str(e.value.detail) and mk("t_steps", {"p": 2})["id"] != a["id"]
    assert c.post("/api/background", headers=A, json={"kind": "t_steps", "params": {"p": 1}}).status_code == 409
    bgtasks.control(UID("alice"), a["id"], "cancel"); assert mk("t_steps", {"p": 1})["id"] != a["id"]                 # allowed again once the first is terminal
    assert mk("t_steps", {"p": 1}, user="bob", role="user")["id"]                                                     # dedupe is per user

def test_recovery_requeues_expired_leases_only():
    ctrl["passed"] = True; t = mk(); live = mk("t_count", {"l": 1}); dead_cancel = mk("t_count", {"c": 1})
    core.run("UPDATE bg_tasks SET status='running',lease_owner='dead-proc-1',lease_expires=?,attempt=1 WHERE id=?", (time.time() - 5, t["id"]))
    core.run("UPDATE bg_tasks SET status='running',lease_owner='other-live-proc',lease_expires=?,attempt=1 WHERE id=?", (time.time() + 300, live["id"]))
    core.run("UPDATE bg_tasks SET status='cancelling',lease_owner='dead-proc-2',lease_expires=?,attempt=1 WHERE id=?", (time.time() - 5, dead_cancel["id"]))
    assert bgtasks.recover() == 2 and st(t["id"]) == "queued" and st(live["id"]) == "running" and st(dead_cancel["id"]) == "cancelled"
    assert any("lease expired" in l["message"] for l in c.get(f"/api/background/{t['id']}/logs", headers=A).json()["logs"])
    ids = bgtasks.tick(wait=True); assert t["id"] in ids and st(t["id"]) == "completed" and st(live["id"]) == "running"

def test_restart_recovery_resumes_from_persisted_checkpoint():
    t = mk(); core.run("UPDATE bg_tasks SET status='running',lease_owner='dead',lease_expires=?,attempt=1,params=? WHERE id=?", (time.time() - 1, json.dumps({"_checkpoint": {"done": 6}}), t["id"]))
    ctrl["passed"] = True; bgtasks.tick(wait=True); assert [i for _, i in ctrl["seen"]] == [6, 7, 8, 9] and st(t["id"]) == "completed"          # simulated crash at step 6 -> resumed at step 6

def test_concurrent_workers_claim_a_task_exactly_once():
    t = mk("t_count", {"race": 1}); res = []
    def go(): res.append(bgtasks.tick(wait=True))
    ths = [threading.Thread(target=go) for _ in range(6)]; [x.start() for x in ths]; [x.join() for x in ths]
    assert sum(t["id"] in r for r in res) == 1 and ctrl["calls"] == 1 and st(t["id"]) == "completed"

def test_result_is_discarded_if_the_lease_was_taken_over():
    def h_slow(ctx): time.sleep(.5); return {"x": 1}
    bgtasks.register("t_slow", h_slow, title="slow"); t = mk("t_slow"); bgtasks.tick(); time.sleep(.15)
    core.run("UPDATE bg_tasks SET lease_owner='another-worker' WHERE id=?", (t["id"],)); time.sleep(.8)
    r = core.rows("SELECT status,result FROM bg_tasks WHERE id=?", (t["id"],))[0]; assert r["status"] == "running" and r["result"] is None
    assert any("lease was lost" in l["message"] for l in c.get(f"/api/background/{t['id']}/logs", headers=A).json()["logs"])

def test_scheduling_spawns_each_slot_once_and_can_pause_and_stop():
    ctrl["passed"] = True; s = mk("t_count", {"s": 1}, interval_s=60); assert s["status"] == "scheduled" and s["scheduled"] and s["next_run"] > time.time() + 50
    for bad in (30, 99 * 86400): 
        with pytest.raises(Exception): mk("t_count", {"s": 2}, interval_s=bad)
    with pytest.raises(Exception): mk("t_flaky", interval_s=60)                                                    # not schedulable
    assert bgtasks.tick() == [] and not core.rows("SELECT 1 FROM bg_tasks WHERE dedupe_key LIKE 'sched:%'")
    core.run("UPDATE bg_tasks SET next_run=? WHERE id=?", (time.time() - 1, s["id"])); assert bgtasks.spawn_due_schedules() == 1 and bgtasks.spawn_due_schedules() == 0
    ids = bgtasks.tick(wait=True); assert len(ids) == 1 and ctrl["calls"] == 1 and core.rows("SELECT next_run FROM bg_tasks WHERE id=?", (s["id"],))[0]["next_run"] > time.time() + 50
    bgtasks.control(UID("alice"), s["id"], "pause"); core.run("UPDATE bg_tasks SET next_run=? WHERE id=?", (time.time() - 1, s["id"])); assert bgtasks.spawn_due_schedules() == 0
    assert bgtasks.control(UID("alice"), s["id"], "resume")["status"] == "scheduled"; assert bgtasks.control(UID("alice"), s["id"], "cancel")["status"] == "cancelled"
    assert c.delete(f"/api/background/{s['id']}", headers=A).status_code == 200
def test_schedule_does_not_pile_up_runs_while_previous_is_active():
    s = mk("t_count", {"s": 9}, interval_s=60); core.run("UPDATE bg_tasks SET next_run=? WHERE id=?", (time.time() - 1, s["id"])); assert bgtasks.spawn_due_schedules() == 1
    core.run("UPDATE bg_tasks SET next_run=? WHERE id=?", (time.time() - 1, s["id"])); assert bgtasks.spawn_due_schedules() == 0 and core.rows("SELECT COUNT(*) n FROM bg_tasks WHERE status='queued'")[0]["n"] == 1

def test_isolation_and_admin_only_kinds():
    t = mk("t_count", {"iso": 1}); assert c.get(f"/api/background/{t['id']}", headers=B).status_code == 404 and c.get(f"/api/background/{t['id']}/logs", headers=B).status_code == 404
    for a in ("cancel", "pause", "resume", "retry"): assert c.post(f"/api/background/{t['id']}/{a}", headers=B).status_code == 404
    assert c.delete(f"/api/background/{t['id']}", headers=B).status_code == 404 and t["id"] not in [x["id"] for x in c.get("/api/background", headers=B).json()["tasks"]]
    assert c.post("/api/background", headers=B, json={"kind": "t_admin"}).status_code == 403 and "t_admin" not in [k["kind"] for k in c.get("/api/background/kinds", headers=B).json()["kinds"]]
    assert c.post(f"/api/background/{t['id']}/explode", headers=A).status_code == 404 and c.delete(f"/api/background/{t['id']}", headers=A).status_code == 409   # active tasks must be cancelled first

def test_real_scheduler_thread_picks_up_work_without_manual_ticks():
    t = mk("t_count", {"thread": 1}); bgtasks.start_workers()
    try: wait_for(t["id"], ("completed",), 12)
    finally: bgtasks.stop_workers()
    assert c.get("/api/background/status", headers=A).json()["scheduler_running"] in (True, False)

def test_builtin_reindex_memory_runs_pausable_and_updates_embeddings(monkeypatch):
    s = OllamaStub(); monkeypatch.setenv("OLLAMA_URL", s.url); core.invalidate_settings()
    try:
        for i in range(20): c.post("/api/memory", headers=A, json={"body": f"bg memory fact number {i} about topic{i}"})
        monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9"); core.invalidate_settings(); c.post("/api/memory", headers=A, json={"body": "lexical one"}); monkeypatch.setenv("OLLAMA_URL", s.url); core.invalidate_settings()
        t = bgtasks.create(UID("alice"), "admin", "reindex_memory", {}); bgtasks.tick(wait=True); d = c.get(f"/api/background/{t['id']}", headers=A).json()
        assert d["status"] == "completed" and d["result"]["embedding_model"].startswith("ollama:") and d["result"]["reindexed"] >= 21 and c.get("/api/memory/status", headers=A).json()["stale"] == 0
    finally: s.close(); core.invalidate_settings()
def test_builtin_ollama_pull_reports_progress_and_errors(monkeypatch):
    s = OllamaStub(); monkeypatch.setenv("OLLAMA_URL", s.url); core.invalidate_settings()
    try:
        t = bgtasks.create(UID("alice"), "admin", "ollama_pull", {"model": "llama3.2:3b"}); bgtasks.tick(wait=True); d = c.get(f"/api/background/{t['id']}", headers=A).json(); assert d["status"] == "completed" and d["result"] == {"model": "llama3.2:3b", "status": "success"}
        logs = [l["message"] for l in c.get(f"/api/background/{t['id']}/logs", headers=A).json()["logs"]]; assert "pulling manifest" in logs and "downloading" in logs
        s.pull_lines = [{"error": "pull model manifest: file does not exist"}]; t2 = bgtasks.create(UID("alice"), "admin", "ollama_pull", {"model": "ghost:1"}); core.run("UPDATE bg_tasks SET max_attempts=1 WHERE id=?", (t2["id"],)); bgtasks.tick(wait=True)
        assert c.get(f"/api/background/{t2['id']}", headers=A).json()["status"] == "failed" and "does not exist" in c.get(f"/api/background/{t2['id']}", headers=A).json()["error"]
        t3 = bgtasks.create(UID("alice"), "admin", "ollama_pull", {"model": "bad model!"}); core.run("UPDATE bg_tasks SET max_attempts=1 WHERE id=?", (t3["id"],)); bgtasks.tick(wait=True); assert st(t3["id"]) == "failed"
        assert c.post("/api/background", headers=B, json={"kind": "ollama_pull", "params": {"model": "x"}}).status_code == 403
    finally: s.close(); core.invalidate_settings()
def test_builtin_document_summarize_and_code_test_and_overview(monkeypatch):
    s = OllamaStub(lambda m, mo: "BG SUMMARY"); monkeypatch.setenv("OLLAMA_URL", s.url); core.invalidate_settings()
    try:
        d = c.post("/api/documents?name=bg.txt", content=b"Text for the background summary job.", headers=A).json()["id"]
        t = bgtasks.create(UID("alice"), "user", "document_summarize", {"document_id": d, "style": "brief"}); bgtasks.tick(wait=True); assert c.get(f"/api/background/{t['id']}", headers=A).json()["result"]["summary"] == "BG SUMMARY"
        from nexora import sandbox
        if sandbox.status()["available"]:
            pid = c.post("/api/code/projects", headers=A, json={"name": "bg", "template": "python"}).json()["project"]["id"]; t = bgtasks.create(UID("alice"), "user", "code_test", {"project_id": pid, "language": "python"}); bgtasks.tick(wait=True)
            assert c.get(f"/api/background/{t['id']}", headers=A).json()["result"]["exit_code"] == 0
        assert {x["source"] for x in c.get("/api/background/overview", headers=A).json()["items"]} >= {"task"}
    finally: s.close(); core.invalidate_settings()
