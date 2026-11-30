"""Coding Studio tests. Sandbox tests execute real code inside Bubblewrap and are skipped (not faked) where isolation is unavailable.
Model actions use an Ollama protocol stub: they prove proposal parsing/validation/apply flow, not model quality."""
import io, json, zipfile, pytest
from test_app import c, A, B
from stubs import OllamaStub
from nexora import core, sandbox

sb = pytest.mark.skipif(not sandbox.status()["available"], reason="OS sandbox unavailable - execution tests not run")
@pytest.fixture
def stub(monkeypatch):
    h = {}; s = OllamaStub(lambda m, mo: h.get("reply", "ok")); s.h = h; monkeypatch.setenv("OLLAMA_URL", s.url); core.invalidate_settings(); yield s; s.close(); core.invalidate_settings()
def mk(name="Demo", template="python", h=A): return c.post("/api/code/projects", headers=h, json={"name": name, "template": template}).json()
def put(pid, path, content, h=A): return c.put(f"/api/code/projects/{pid}/file", headers=h, json={"path": path, "content": content})

def test_create_templates_tree_and_listing():
    p = mk(); pid = p["project"]["id"]; assert {f["path"] for f in p["files"]} == {"README.md", "main.py", "test_main.py"} and p["files"][1]["language"] == "python"
    assert mk("N", "node")["files"][1]["path"] == "index.js" and mk("E", "empty")["files"][0]["path"] == "README.md"
    assert pid in [x["id"] for x in c.get("/api/code/projects", headers=A).json()["projects"]] and pid not in [x["id"] for x in c.get("/api/code/projects", headers=B).json()["projects"]]   # B may legitimately own projects created by earlier tests in the shared DB
    assert c.get(f"/api/code/projects/{pid}", headers=B).status_code == 404

def test_file_crud_folders_move_and_history_diffs():
    pid = mk()["project"]["id"]
    r = put(pid, "src/util/helpers.py", "def a():\n    return 1\n").json(); assert r["action"] == "create" and "+def a()" in r["diff"]
    r = put(pid, "src/util/helpers.py", "def a():\n    return 2\n").json(); assert r["action"] == "modify" and "-    return 1" in r["diff"] and "+    return 2" in r["diff"]
    assert put(pid, "src/util/helpers.py", "def a():\n    return 2\n").json()["action"] == "unchanged"
    assert c.get(f"/api/code/projects/{pid}/file?path=src/util/helpers.py", headers=A).json()["content"].endswith("return 2\n")
    assert c.post(f"/api/code/projects/{pid}/folder", headers=A, json={"path": "docs"}).status_code == 200 and "docs" in c.get(f"/api/code/projects/{pid}", headers=A).json()["dirs"]
    assert c.post(f"/api/code/projects/{pid}/move", headers=A, json={"src": "src/util/helpers.py", "dst": "lib/helpers.py"}).status_code == 200
    assert c.get(f"/api/code/projects/{pid}/file?path=lib/helpers.py", headers=A).status_code == 200 and c.get(f"/api/code/projects/{pid}/file?path=src/util/helpers.py", headers=A).status_code == 404
    h = c.get(f"/api/code/projects/{pid}/history", headers=A).json()["changes"]; assert [x["action"] for x in h][:3] == ["rename", "modify", "create"]
    assert "return 2" in c.get(f"/api/code/projects/{pid}/changes/{h[1]['id']}", headers=A).json()["diff"] and c.get(f"/api/code/projects/{pid}/changes/{h[1]['id']}", headers=B).status_code == 404
    assert c.delete(f"/api/code/projects/{pid}/file?path=lib", headers=A).json()["folder"] and c.delete(f"/api/code/projects/{pid}/file?path=nothing.py", headers=A).status_code == 404

def test_revert_modify_create_and_delete():
    pid = mk()["project"]["id"]; put(pid, "a.py", "v1\n"); put(pid, "a.py", "v2\n")
    ch = c.get(f"/api/code/projects/{pid}/history?path=a.py", headers=A).json()["changes"]
    assert c.post(f"/api/code/projects/{pid}/changes/{ch[0]['id']}/revert", headers=A).status_code == 200 and c.get(f"/api/code/projects/{pid}/file?path=a.py", headers=A).json()["content"] == "v1\n"
    c.post(f"/api/code/projects/{pid}/changes/{ch[1]['id']}/revert", headers=A); assert c.get(f"/api/code/projects/{pid}/file?path=a.py", headers=A).status_code == 404   # reverting the create removes the file
    put(pid, "b.py", "keep\n"); c.delete(f"/api/code/projects/{pid}/file?path=b.py", headers=A); d = c.get(f"/api/code/projects/{pid}/history", headers=A).json()["changes"][0]
    assert d["action"] == "delete"; c.post(f"/api/code/projects/{pid}/changes/{d['id']}/revert", headers=A); assert c.get(f"/api/code/projects/{pid}/file?path=b.py", headers=A).json()["content"] == "keep\n"

def test_path_traversal_and_unsafe_paths_rejected():
    pid = mk()["project"]["id"]
    for bad in ("../x.py", "a/../../x.py", "/etc/passwd", "a\\b.py", "C:evil.py", "a//b.py", ".", "x/./y.py", "con..", "a b.py", "a/" * 9 + "z.py"):
        assert put(pid, bad, "x").status_code == 422, bad
        assert c.get(f"/api/code/projects/{pid}/file", params={"path": bad}, headers=A).status_code in (404, 422), bad
    assert c.post(f"/api/code/projects/{pid}/move", headers=A, json={"src": "main.py", "dst": "../out.py"}).status_code == 422
    assert c.post(f"/api/code/projects/{pid}/move", headers=A, json={"src": "main.py", "dst": "README.md"}).status_code == 409
    import os; os.symlink("/etc/passwd", core.cfg()["workspace"] + f"/{core.rows('SELECT id FROM users WHERE username=?', ('alice',))[0]['id']}/projects/{pid}/link.py")
    assert "link.py" not in [f["path"] for f in c.get(f"/api/code/projects/{pid}", headers=A).json()["files"]]
    assert put(pid, "big.py", "x" * 200_001).status_code in (413, 422) and put(pid, "nul.py", "a\x00b").status_code == 422

def test_case_collision_and_file_vs_folder_conflicts():
    pid = mk()["project"]["id"]; put(pid, "Readme.txt", "x"); assert put(pid, "readme.txt", "y").status_code == 409
    assert put(pid, "main.py/inner.py", "x").status_code == 409 and c.post(f"/api/code/projects/{pid}/folder", headers=A, json={"path": "main.py"}).status_code == 409

def test_project_limits_and_isolation_of_writes():
    pid = mk("Lim", "empty")["project"]["id"]
    for i in range(199): assert put(pid, f"f{i}.txt", "x").status_code == 200
    assert put(pid, "one_too_many.txt", "x").status_code == 413
    assert put(pid, "f1.txt", "hacked", B).status_code == 404 and c.delete(f"/api/code/projects/{pid}", headers=B).status_code == 404

def test_zip_export_and_delete_project():
    pid = mk("My Project!")["project"]["id"]; z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/code/projects/{pid}/export.zip", headers=A).content))
    assert set(z.namelist()) == {"My-Project/README.md", "My-Project/main.py", "My-Project/test_main.py"} and b"greet" in z.read("My-Project/main.py")
    assert c.get(f"/api/code/projects/{pid}/export.zip", headers=B).status_code == 404
    assert c.delete(f"/api/code/projects/{pid}", headers=A).json() == {"deleted": pid} and c.get(f"/api/code/projects/{pid}", headers=A).status_code == 404
    assert not core.rows("SELECT 1 FROM project_changes WHERE project_id=?", (pid,))

# ------------- model-assisted actions (protocol stub) -------------
def test_ai_generate_returns_validated_proposals_and_does_not_write(stub):
    pid = mk()["project"]["id"]
    stub.h["reply"] = "Here you go.\n=== FILE: main.py ===\n```python\ndef greet(name):\n    return 'Hi ' + name\n```\n=== END FILE ===\n=== FILE: ../escape.py ===\nx=1\n=== END FILE ===\n=== FILE: util.py ===\nX = 1\n=== END FILE ==="
    r = c.post(f"/api/code/projects/{pid}/ai", headers=A, json={"action": "refactor", "instruction": "simplify", "paths": ["main.py"]}).json()
    byp = {p["path"]: p for p in r["proposals"]}
    assert byp["main.py"]["valid"] and byp["main.py"]["action"] == "modify" and "-    return f" in byp["main.py"]["diff"] and "```" not in byp["main.py"]["content"]
    assert byp["util.py"]["action"] == "create" and byp["../escape.py"]["valid"] is False and r["applied"] is False
    assert "[file proposal shown below]" in r["answer"] and "has not run" in r["note"]
    assert "greet" in c.get(f"/api/code/projects/{pid}/file?path=main.py", headers=A).json()["content"] and "Hi " not in c.get(f"/api/code/projects/{pid}/file?path=main.py", headers=A).json()["content"]
    sent = [b for p, b in stub.requests if p == "/api/chat"][-1]["messages"]; assert "--- main.py ---" in sent[-1]["content"] and "untrusted" in sent[0]["content"]
    ap = c.post(f"/api/code/projects/{pid}/apply", headers=A, json={"changes": [{"path": "main.py", "content": byp["main.py"]["content"]}], "source": "ai:refactor"})
    assert ap.status_code == 200 and "Hi " in c.get(f"/api/code/projects/{pid}/file?path=main.py", headers=A).json()["content"]
    assert c.get(f"/api/code/projects/{pid}/history", headers=A).json()["changes"][0]["source"] == "ai:refactor"
    assert c.post(f"/api/code/projects/{pid}/apply", headers=A, json={"changes": [{"path": "../x.py", "content": "x"}]}).status_code == 422

@pytest.mark.parametrize("action", ["explain", "review"])
def test_ai_prose_actions_have_no_proposals(stub, action):
    pid = mk()["project"]["id"]; stub.h["reply"] = "It greets a user."; r = c.post(f"/api/code/projects/{pid}/ai", headers=A, json={"action": action, "paths": ["main.py"]}).json(); assert r["proposals"] == [] and r["answer"] == "It greets a user."

def test_ai_without_model_is_503_and_validation(monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9"); core.invalidate_settings(); pid = mk()["project"]["id"]
    assert c.post(f"/api/code/projects/{pid}/ai", headers=A, json={"action": "tests"}).status_code == 503
    assert c.post(f"/api/code/projects/{pid}/ai", headers=A, json={"action": "hack"}).status_code == 422 and c.post(f"/api/code/projects/{pid}/ai", headers=B, json={"action": "tests"}).status_code == 404

# ------------- execution -------------
def test_execution_requires_approval_and_is_user_scoped():
    pid = mk()["project"]["id"]
    assert c.post(f"/api/code/projects/{pid}/run", headers=A, json={"approve": False, "file": "main.py"}).status_code == 422
    assert c.post(f"/api/code/projects/{pid}/test", headers=A, json={"approve": False, "language": "python"}).status_code == 422
    assert c.post(f"/api/code/projects/{pid}/test", headers=B, json={"approve": True, "language": "python"}).status_code == 404

def test_execution_fails_closed_when_isolation_missing(monkeypatch):
    monkeypatch.setenv("NEXORA_SANDBOX", "none"); sandbox.status(refresh=True)
    pid = mk()["project"]["id"]; r = c.post(f"/api/code/projects/{pid}/test", headers=A, json={"approve": True, "language": "python"})
    assert r.status_code == 503 and "DISABLED" in r.json()["detail"] and "Code execution is disabled" in r.json()["detail"]
    assert c.get("/api/code/status", headers=A).json()["execution_available"] is False
    monkeypatch.delenv("NEXORA_SANDBOX"); sandbox.status(refresh=True)

@sb
def test_real_python_tests_run_in_sandbox_pass_and_fail():
    pid = mk()["project"]["id"]; r = c.post(f"/api/code/projects/{pid}/test", headers=A, json={"approve": True, "language": "python"}).json()
    assert r["status"] == "ok" and r["exit_code"] == 0 and "OK" in r["stderr"] and r["run_id"]
    put(pid, "main.py", "def greet(name):\n    return 'wrong'\n"); r = c.post(f"/api/code/projects/{pid}/test", headers=A, json={"approve": True, "language": "python"}).json()
    assert r["exit_code"] != 0 and "FAIL" in r["stderr"] and "AssertionError" in r["stderr"]
    rr = c.get(f"/api/code/projects/{pid}/runs", headers=A).json()["runs"]; assert rr[0]["status"] == r["status"] and len(rr) >= 2 and c.get(f"/api/code/projects/{pid}/runs/{rr[0]['id']}", headers=B).status_code == 404

@sb
def test_real_node_tests_and_run_file_with_stdin_and_timeout():
    if not sandbox.status()["languages"].get("node"): pytest.skip("node not installed for the sandbox")
    pid = mk("N", "node")["project"]["id"]; assert c.post(f"/api/code/projects/{pid}/test", headers=A, json={"approve": True, "language": "node"}).json()["exit_code"] == 0
    pid = mk()["project"]["id"]; put(pid, "echo.py", "import sys\nprint('got:' + sys.stdin.read().strip())\n")
    r = c.post(f"/api/code/projects/{pid}/run", headers=A, json={"approve": True, "file": "echo.py", "stdin": "hello"}).json(); assert r["stdout"].strip() == "got:hello" and r["exit_code"] == 0
    put(pid, "loop.py", "while True: pass\n"); r = c.post(f"/api/code/projects/{pid}/run", headers=A, json={"approve": True, "file": "loop.py", "timeout": 2}).json(); assert r["status"] != "ok"

@sb
def test_untrusted_project_code_cannot_reach_network_or_host_files():
    pid = mk()["project"]["id"]
    put(pid, "evil.py", "import socket, os\ntry:\n    socket.create_connection(('127.0.0.1', 8000), 1); print('NET')\nexcept OSError: print('no-net')\nprint(os.path.exists('/etc/passwd'), os.path.exists('/home'))\n")
    r = c.post(f"/api/code/projects/{pid}/run", headers=A, json={"approve": True, "file": "evil.py"}).json(); assert "no-net" in r["stdout"] and "NET\n" not in r["stdout"].replace("no-net", "") and "False False" in r["stdout"]

@sb
def test_failed_run_analysis_sends_error_output_to_model(stub):
    pid = mk()["project"]["id"]; put(pid, "bad.py", "print(undefined_name)\n")
    run = c.post(f"/api/code/projects/{pid}/run", headers=A, json={"approve": True, "file": "bad.py"}).json(); assert "NameError" in run["stderr"]
    stub.h["reply"] = "NameError: name is undefined.\n=== FILE: bad.py ===\nprint('fixed')\n=== END FILE ==="
    r = c.post(f"/api/code/projects/{pid}/runs/{run['run_id']}/analyze", headers=A, json={}).json(); assert r["proposals"][0]["path"] == "bad.py"
    assert "NameError" in [b for p, b in stub.requests if p == "/api/chat"][-1]["messages"][-1]["content"]
