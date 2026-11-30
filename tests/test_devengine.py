"""Autonomous Development Engine tests. The language model is an Ollama PROTOCOL STUB with scripted replies (it proves orchestration, validation, repair,
verification and packaging - not model quality). Generated code is executed for real inside the Bubblewrap sandbox; those tests are skipped (not faked) where
isolation is unavailable."""
import hashlib, io, json, threading, time, zipfile, pytest
from test_app import c, A, B
from stubs import OllamaStub
from nexora import bgtasks, core, sandbox, devengine

sb = pytest.mark.skipif(not sandbox.status()["available"], reason="OS sandbox unavailable - execution tests not run")
UID = lambda n: core.rows("SELECT id FROM users WHERE username=?", (n,))[0]["id"]
GOOD_CALC = "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n"
BUG_CALC = "def add(a, b):\n    return a - b\n\n\ndef sub(a, b):\n    return a - b\n"
TESTS2 = ("import unittest\nfrom calc import add, sub\n\n\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n\n"
          "    def test_sub(self):\n        self.assertEqual(sub(5, 3), 2)\n\n\nif __name__ == '__main__':\n    unittest.main()\n")
TESTS1 = "import unittest\nfrom calc import sub\n\n\nclass T(unittest.TestCase):\n    def test_sub(self):\n        self.assertEqual(sub(5, 3), 2)\n"
EMPTY_TESTS = "import unittest\n\n\nclass T(unittest.TestCase):\n    pass\n"
PLAN = {"name": "Calc", "summary": "Tiny calculator library", "requirements": ["add numbers", "subtract numbers"], "files": [{"path": "calc.py", "purpose": "operations"}, {"path": "test_calc.py", "purpose": "unit tests"}]}
def blocks(**files): return "".join(f"=== FILE: {p} ===\n{t}=== END FILE ===\n" for p, t in files.items())
GOAL = "Build a tiny Python calculator library with add and subtract and unit tests."

class Script:
    """Scripted model: reply depends on the pipeline phase, recognised from the system prompt."""
    def __init__(self): self.impl = GOOD_CALC; self.tests = TESTS2; self.repair = None; self.calls = []; self.gate = None; self.plan = PLAN
    def __call__(self, msgs, model):
        sysm, usr = msgs[0]["content"], msgs[-1]["content"]
        if "Turn the goal into a small, buildable plan" in sysm: self.calls.append("plan"); (self.gate.wait(10) if self.gate else None); return json.dumps(self.plan) if not isinstance(self.plan, str) else self.plan
        if "did not pass" in sysm: self.calls.append("repair"); return self.repair(usr) if self.repair else "I cannot fix this."
        if "Write ONLY these files now" in usr:
            self.calls.append("generate"); want = usr.split("Write ONLY these files now, in full:")[1].split("\n")[0]
            return blocks(**{k: v for k, v in {"calc.py": self.impl, "test_calc.py": self.tests}.items() if k in want})
        return "ok"

@pytest.fixture
def model(monkeypatch):
    s = Script(); st = OllamaStub(s); monkeypatch.setenv("OLLAMA_URL", st.url); core.invalidate_settings(); core.run("DELETE FROM bg_tasks"); yield s
    st.close(); core.invalidate_settings()

def post(body=None, h=A, **kw):
    return c.post("/api/devbuild", headers=h, json={"goal": GOAL, **(body or {}), **kw})
def finish(tid, h=A, t=90):
    end = time.time() + t
    while time.time() < end:
        bgtasks.tick(wait=True); d = c.get(f"/api/devbuild/{tid}", headers=h).json()
        if d["status"] in ("completed", "failed", "cancelled"): return d
        time.sleep(.1)
    raise AssertionError("build did not finish: " + json.dumps(c.get(f"/api/devbuild/{tid}", headers=h).json())[:500])
def run_build(**kw): r = post(**kw); assert r.status_code == 200, r.text; return finish(r.json()["id"])

@sb
def test_goal_to_verified_project_with_plan_files_two_real_test_runs_report_and_zip(model):
    d = run_build(); assert d["status"] == "completed", d; r = d["report"]
    assert r["verdict"] == "verified" and r["tests_executed"] == 2 and r["repairs_used"] == 0
    assert [a["kind"] for a in r["attempts"]] == ["test", "regression"] and all(a["status"] == "ok" and a["exit_code"] == 0 and a["tests"] == 2 for a in r["attempts"])
    assert model.calls == ["plan", "generate"]                                    # one plan, one generation batch (2 files), no repair
    pid = r["project_id"]; tree = c.get(f"/api/code/projects/{pid}", headers=A).json(); assert {f["path"] for f in tree["files"]} == {"calc.py", "test_calc.py", "README.md", "BUILD_REPORT.md"}
    assert c.get(f"/api/code/projects/{pid}/file?path=calc.py", headers=A).json()["content"] == GOOD_CALC
    assert "Verdict: verified" in c.get(f"/api/code/projects/{pid}/file?path=BUILD_REPORT.md", headers=A).json()["content"] and "does not prove" in c.get(f"/api/code/projects/{pid}/file?path=BUILD_REPORT.md", headers=A).json()["content"]
    runs = c.get(f"/api/code/projects/{pid}/runs", headers=A).json()["runs"]; assert len(runs) == 2                       # the runs are real, persisted sandbox runs
    z = c.get(r["package"]["download"], headers=A)
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist(); assert len(names) == r["package"]["entries"] == 4 and any(n.endswith("/calc.py") for n in names)
    assert any("analyze" in s["stage"] for s in d["steps"]) and d["progress"] == 100

@sb
def test_failing_tests_trigger_root_cause_repair_then_pass_and_history_records_the_repair(model):
    model.impl = BUG_CALC; model.repair = lambda usr: blocks(**{"calc.py": GOOD_CALC})
    d = run_build(); r = d["report"]; assert d["status"] == "completed" and r["verdict"] == "verified" and r["repairs_used"] == 1 and model.calls == ["plan", "generate", "repair"]
    assert [(a["kind"], a["status"]) for a in r["attempts"]] == [("test", "error"), ("test", "ok"), ("regression", "ok")] and r["attempts"][0]["tests"] == 2
    hist = c.get(f"/api/code/projects/{r['project_id']}/history?path=calc.py", headers=A).json()["changes"]; assert [h["source"] for h in hist][:2] == ["devengine-repair", "devengine"]   # revertable, attributed

@sb
def test_repair_may_not_pass_by_deleting_tests(model):
    model.impl = BUG_CALC; model.repair = lambda usr: blocks(**{"calc.py": BUG_CALC, "test_calc.py": TESTS1})        # drops the failing test and keeps 1 of 2
    d = run_build(max_repairs=2); assert d["status"] == "failed" and "fell from 2 to 1" in d["error"], d["error"]
    assert d["report"]["verdict"] == "failed" and d["report"]["project_id"]                                            # the attempt is preserved for inspection
    pid = d["report"]["project_id"]; assert "Verdict: failed" in c.get(f"/api/code/projects/{pid}/file?path=BUILD_REPORT.md", headers=A).json()["content"]

@sb
def test_a_test_file_with_zero_test_cases_is_not_a_pass(model):
    model.tests = EMPTY_TESTS; d = run_build(max_repairs=0)
    assert d["status"] == "failed" and "no test cases" in d["error"] and d["report"]["attempts"][0]["tests"] == 0 and d["report"]["verdict"] == "failed"

@sb
def test_repair_budget_is_respected_and_failure_is_reported_not_hidden(model):
    model.impl = BUG_CALC; model.repair = lambda usr: blocks(**{"calc.py": BUG_CALC}); d = run_build(max_repairs=2)
    assert d["status"] == "failed" and "after 2 repair attempt" in d["error"] and model.calls.count("repair") == 2 and d["report"]["verdict"] == "failed"

def test_invalid_plan_is_retried_once_then_fails_without_creating_a_project(model):
    model.plan = "I would love to help but here is prose, not JSON."; n = core.rows("SELECT COUNT(*) AS n FROM projects")[0]["n"]; d = run_build()
    assert d["status"] == "failed" and "valid plan" in d["error"] and model.calls == ["plan", "plan"] and core.rows("SELECT COUNT(*) AS n FROM projects")[0]["n"] == n

@pytest.mark.parametrize("bad", [{"files": [{"path": "calc.py"}, {"path": "../evil.py"}]}, {"files": [{"path": "calc.py"}, {"path": "helper.py"}]},          # traversal / no test file
                                 {"files": [{"path": "calc.py"}, {"path": "calc.py"}, {"path": "test_calc.py"}]}])                                         # duplicate
def test_plans_with_unsafe_paths_missing_tests_or_duplicates_are_rejected(model, bad):
    model.plan = {**PLAN, **bad}; d = run_build(); assert d["status"] == "failed" and model.calls == ["plan", "plan"]

def test_no_language_model_fails_honestly_and_nothing_is_fabricated(monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9"); core.invalidate_settings(); core.run("DELETE FROM bg_tasks"); n = core.rows("SELECT COUNT(*) AS n FROM projects")[0]["n"]
    d = run_build() if sandbox.status()["available"] else finish(post(allow_unverified=True).json()["id"])
    assert d["status"] == "failed" and "no language model" in d["error"].lower() and core.rows("SELECT COUNT(*) AS n FROM projects")[0]["n"] == n; core.invalidate_settings()

def test_without_a_sandbox_the_build_refuses_unless_unverified_is_requested_and_is_then_labelled_unverified(model, monkeypatch):
    monkeypatch.setattr(sandbox, "status", lambda refresh=False: {"available": False, "backend": "none", "reason": "bubblewrap (bwrap) is not installed", "languages": {}, "limits": {}})
    r = post(); assert r.status_code == 503 and "unavailable" in r.json()["detail"] and "allow_unverified" in r.json()["detail"]
    r = post(allow_unverified=True); assert r.status_code == 200; d = finish(r.json()["id"]); rep = d["report"]
    assert d["status"] == "completed" and rep["verdict"] == "unverified" and "NOT executed" in rep["reason"] and rep["attempts"] == [] and rep["tests_executed"] is None
    assert core.rows("SELECT COUNT(*) AS n FROM project_runs WHERE project_id=?", (rep["project_id"],))[0]["n"] == 0                 # nothing was executed outside a sandbox
    assert "Verdict: unverified" in c.get(f"/api/code/projects/{rep['project_id']}/file?path=BUILD_REPORT.md", headers=A).json()["content"]

def test_every_creation_path_validates_parameters_and_isolation_between_users(model):
    assert post(goal="short").status_code == 422 and post(language="cobol").status_code == 422 and post(max_repairs=9).status_code == 422
    assert c.post("/api/background", headers=A, json={"kind": "dev_build", "params": {"goal": "x"}}).status_code == 422         # the generic endpoint cannot bypass validation
    assert c.post("/api/background", headers=A, json={"kind": "dev_build", "params": {"goal": GOAL, "language": "rust"}}).status_code == 422
    assert c.post("/api/devbuild", json={"goal": GOAL}).status_code in (401, 403)
    t = post(); assert t.status_code == 200 if sandbox.status()["available"] else True
    if t.status_code == 200:
        tid = t.json()["id"]; assert c.get(f"/api/devbuild/{tid}", headers=B).status_code == 404 and tid not in [x["id"] for x in c.get("/api/devbuild", headers=B).json()["builds"]]
        d = finish(tid); pid = (d["report"] or {}).get("project_id") or d["project_id"]
        if pid: assert c.get(f"/api/code/projects/{pid}", headers=B).status_code == 404 and c.get(f"/api/code/projects/{pid}/export.zip", headers=B).status_code == 404

def test_at_most_two_active_builds_per_user(model):
    model.gate = threading.Event(); ids = []
    try:
        for _ in range(2): r = post(); assert r.status_code == 200, r.text; ids.append(r.json()["id"])
        assert post().status_code == 429 and "at most 2" in post().json()["detail"]
    finally:
        for i in ids: c.post(f"/api/background/{i}/cancel", headers=A)
        model.gate.set()

@sb
def test_cancel_stops_the_build_at_the_next_checkpoint_and_creates_nothing_afterwards(model):
    model.gate = threading.Event(); n = core.rows("SELECT COUNT(*) AS n FROM projects")[0]["n"]; tid = post().json()["id"]; th = threading.Thread(target=bgtasks.tick, kwargs={"wait": True}); th.start()
    for _ in range(100):
        if "plan" in model.calls: break
        time.sleep(.05)
    assert c.post(f"/api/background/{tid}/cancel", headers=A).json()["status"] == "cancelling"; model.gate.set(); th.join(30)
    d = c.get(f"/api/devbuild/{tid}", headers=A).json(); assert d["status"] == "cancelled" and "generate" not in model.calls and core.rows("SELECT COUNT(*) AS n FROM projects")[0]["n"] == n

@sb
def test_pause_then_resume_continues_from_the_checkpoint_without_replanning(model):
    model.gate = threading.Event(); tid = post().json()["id"]; th = threading.Thread(target=bgtasks.tick, kwargs={"wait": True}); th.start()
    for _ in range(100):
        if "plan" in model.calls: break
        time.sleep(.05)
    assert c.post(f"/api/background/{tid}/pause", headers=A).json()["status"] == "pausing"; model.gate.set(); th.join(30)
    assert c.get(f"/api/devbuild/{tid}", headers=A).json()["status"] == "paused"
    assert c.post(f"/api/background/{tid}/resume", headers=A).json()["status"] == "queued"; d = finish(tid)
    assert d["status"] == "completed" and d["report"]["verdict"] == "verified"

@sb
def test_crash_recovery_resumes_after_scaffold_without_replanning_or_creating_a_second_project(model):
    uid = UID("alice"); pid = core.run("INSERT INTO projects(user_id,name,description,kind,created,updated) VALUES(?,?,?,?,?,?)", (uid, "Calc", "x", "code", core.now(), core.now()))
    cp = {"done": ["analyze", "scaffold"], "stage": "scaffold", "plan": PLAN, "project_id": pid, "steps": []}
    t = bgtasks.create(uid, "admin", "dev_build", {"goal": GOAL, "language": "python", "max_repairs": 3, "allow_unverified": False})
    core.run("UPDATE bg_tasks SET status='running',lease_owner='dead-proc',lease_expires=?,attempt=1,params=? WHERE id=?", (time.time() - 1, json.dumps({**json.loads(core.rows("SELECT params FROM bg_tasks WHERE id=?", (t["id"],))[0]["params"]), "_checkpoint": cp}), t["id"]))
    n = core.rows("SELECT COUNT(*) AS n FROM projects")[0]["n"]; d = finish(t["id"])
    assert d["status"] == "completed" and d["report"]["verdict"] == "verified" and d["report"]["project_id"] == pid and "plan" not in model.calls and core.rows("SELECT COUNT(*) AS n FROM projects")[0]["n"] == n
    assert any("resuming from checkpoint" in l["message"] for l in c.get(f"/api/background/{t['id']}/logs", headers=A).json()["logs"])

def test_quality_gate_flags_syntax_errors_and_secret_like_tokens_deterministically():
    q = devengine._quality("python", {"a.py": "def broken(:\n    pass\n", "test_a.py": "import unittest\n", "conf.py": "KEY = 'sk-" + "a" * 30 + "'\n"})
    kinds = {(x["path"], x["severity"]) for x in q}; assert ("a.py", "error") in kinds and ("conf.py", "error") in kinds and any(x["issue"] == "no README.md" for x in q)
    assert devengine._quality("node", {"index.js": "x", "index.test.js": "y", "README.md": "r"}) == []

def test_test_counting_understands_unittest_and_node_runner_output():
    assert devengine.count_tests("python", {"stderr": "..\n----\nRan 7 tests in 0.002s\n\nOK\n"}) == 7 and devengine.count_tests("python", {"stderr": "Ran 1 test in 0.001s"}) == 1
    assert devengine.count_tests("node", {"stdout": "# tests 4\n# pass 4\n"}) == 4 and devengine.count_tests("node", {"stdout": "ℹ tests 3\nℹ pass 3\n"}) == 3
    assert devengine.count_tests("python", {"stderr": "Traceback...", "stdout": ""}) == 0

@sb
def test_node_projects_are_built_and_tested_too(model):
    node_plan = {"name": "Greeter", "summary": "greet", "requirements": ["greet"], "files": [{"path": "index.js", "purpose": "impl"}, {"path": "index.test.js", "purpose": "tests"}]}
    st = model; st.plan = node_plan
    orig = st.__call__.__func__
    def node_reply(self, msgs, mdl):
        usr = msgs[-1]["content"]
        if "Write ONLY these files now" in usr: self.calls.append("generate"); return blocks(**{"index.js": "function greet(n) { return `Hi ${n}`; }\nmodule.exports = { greet };\n", "index.test.js": "const test = require('node:test');\nconst assert = require('node:assert');\nconst { greet } = require('./index');\ntest('greet', () => assert.strictEqual(greet('A'), 'Hi A'));\n"})
        return orig(self, msgs, mdl)
    import types; st.__class__ = type("NodeScript", (Script,), {"__call__": node_reply})
    if not sandbox.status()["languages"].get("node"): pytest.skip("node is not available inside the sandbox")
    d = run_build(language="node"); assert d["status"] == "completed" and d["report"]["verdict"] == "verified" and d["report"]["tests_executed"] == 1
