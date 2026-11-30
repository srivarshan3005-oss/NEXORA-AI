"""Run ONLY via tests/test_backup.py (subprocess with its own disposable database + workspace). Live restore invalidates every session, so it must never run
inside the shared test database. Not collected by the main pytest run (name does not match test_*.py)."""
import io, json, os, sys, tempfile, zipfile, hashlib
_d = tempfile.mkdtemp(prefix="nexora-restore-iso-")
os.environ.update(NEXORA_DB=_d + "/r.db", NEXORA_WORKSPACE=_d + "/ws", NEXORA_BACKUP_DIR=_d + "/bk", OLLAMA_URL="http://127.0.0.1:9", NEXORA_RATE_LIMIT="1000000", NEXORA_AUTH_RATE_LIMIT="1000000", NEXORA_HEAVY_RATE_LIMIT="1000000")
if os.environ.get("RESTORE_PG_URL"): os.environ["NEXORA_DATABASE_URL"] = os.environ["RESTORE_PG_URL"]
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest
from fastapi.testclient import TestClient
from nexora.main import app
from nexora import core, backup, security
c = TestClient(app)
def reg(n, pw="password123"): r = c.post("/api/auth/register", json=dict(username=n, password=pw)); assert r.status_code == 200, r.text; return {"Authorization": "Bearer " + r.json()["token"]}
ROOT_H = reg("root"); ANN = reg("ann")
def conv_titles(h): return sorted(x["title"] for x in c.get("/api/conversations", headers=h).json())

def seed():
    cid = c.post("/api/conversations", json={"title": "Keep me"}, headers=ANN).json()["id"]; c.patch(f"/api/conversations/{cid}", json={"title": "Keep me"}, headers=ANN)
    c.post(f"/api/conversations/{cid}/messages", json={"content": "calc 6*7"}, headers=ANN)
    c.post("/api/memory", json={"body": "ann likes hiking"}, headers=ANN); c.post("/api/documents?name=orig.txt", content=b"original document text", headers=ANN)
    pid = c.post("/api/code/projects", json={"name": "Proj", "template": "python"}, headers=ANN).json()["project"]["id"]
    c.put("/api/providers/settings", json={"external_key": "sk-live-secret-keep-1234", "external_url": "https://api.example.invalid/v1", "external_model": "m"}, headers=ROOT_H)
    import pathlib
    big = pathlib.Path(os.environ["NEXORA_WORKSPACE"]); return cid, pid

def test_live_restore_end_to_end():
    cid, pid = seed(); n_users = len(core.rows("SELECT id FROM users"))
    bk = c.post("/api/backups", json={"include_files": True, "note": "e2e"}, headers=ROOT_H).json(); bid = bk["id"]
    assert bk["files"] > 0 and bk["rows"] > 0 and bk["valid_container"]
    with zipfile.ZipFile(backup.backup_dir() / f"{bid}.zip") as z:
        allbytes = b"".join(z.read(n) for n in z.namelist()); assert b"sk-live-secret-keep-1234" not in allbytes and "db/sessions.jsonl" not in z.namelist()
    if os.name != "nt": assert (os.stat(backup.backup_dir() / f"{bid}.zip").st_mode & 0o077) == 0
    # ---- mutate everything the backup covers
    c.delete(f"/api/conversations/{cid}", headers=ANN); c.post("/api/conversations", json={"title": "Created after backup"}, headers=ANN)
    c.post("/api/memory", json={"body": "post-backup memory"}, headers=ANN); c.put(f"/api/code/projects/{pid}/file", json={"path": "main.py", "content": "# changed after backup\n"}, headers=ANN)
    c.post("/api/documents?name=late.txt", content=b"late doc", headers=ANN); assert conv_titles(ANN) == ["Created after backup"]
    # ---- wrong / missing confirmation changes nothing
    assert c.post(f"/api/backups/{bid}/restore", json={"confirm": "yes"}, headers=ROOT_H).status_code == 422 and c.post(f"/api/backups/{bid}/restore", json={"confirm": "RESTORE"}, headers=ROOT_H).status_code == 422
    assert c.post(f"/api/backups/{bid}/restore", json={"confirm": f"RESTORE {bid}"}, headers=ANN).status_code == 403 and conv_titles(ANN) == ["Created after backup"]
    # ---- real restore
    r = c.post(f"/api/backups/{bid}/restore", json={"confirm": f"RESTORE {bid}"}, headers=ROOT_H); assert r.status_code == 200, r.text; res = r.json()
    assert res["all_sessions_ended"] and res["safety_backup"] != bid and res["rows"] > 0 and res["previous_files_kept_at"] and os.path.isdir(res["previous_files_kept_at"])
    assert c.get("/api/auth/me", headers=ROOT_H).status_code == 401 and c.get("/api/auth/me", headers=ANN).status_code == 401                       # sessions are gone
    root = {"Authorization": "Bearer " + c.post("/api/auth/login", json=dict(username="root", password="password123")).json()["token"]}
    ann = {"Authorization": "Bearer " + c.post("/api/auth/login", json=dict(username="ann", password="password123")).json()["token"]}
    assert conv_titles(ann) == ["Keep me"] and len(core.rows("SELECT id FROM users")) == n_users
    assert any(m["body"] == "ann likes hiking" for m in c.get("/api/memory", headers=ann).json()) and not any(m["body"] == "post-backup memory" for m in c.get("/api/memory", headers=ann).json())
    assert [d["name"] for d in c.get("/api/documents", headers=ann).json()] == ["orig.txt"]
    assert "def greet" in c.get(f"/api/code/projects/{pid}/file?path=main.py", headers=ann).json()["content"]                                     # workspace file restored
    assert core.cfg()["ext_key"] == "sk-live-secret-keep-1234"                                                                                    # live secret survived (it was never in the backup)
    new = c.post("/api/conversations", json={"title": "after restore"}, headers=ann); assert new.status_code == 200 and new.json()["id"] > max(x["id"] for x in core.rows("SELECT id FROM conversations WHERE title<>'after restore'"))
    sb = [b for b in c.get("/api/backups", headers=root).json()["backups"] if b["kind"] == "pre-restore"]; assert sb and c.post(f"/api/backups/{sb[0]['id']}/validate", headers=root).json()["ok"]
    assert c.get("/api/health").status_code == 200 and security.MAINTENANCE is False
    # the safety backup really can undo the restore
    r2 = c.post(f"/api/backups/{sb[0]['id']}/restore", json={"confirm": f"RESTORE {sb[0]['id']}"}, headers=root); assert r2.status_code == 200
    root = {"Authorization": "Bearer " + c.post("/api/auth/login", json=dict(username="root", password="password123")).json()["token"]}; ann = {"Authorization": "Bearer " + c.post("/api/auth/login", json=dict(username="ann", password="password123")).json()["token"]}
    assert "Created after backup" in conv_titles(ann) and "Keep me" not in conv_titles(ann) and "changed after backup" in c.get(f"/api/code/projects/{pid}/file?path=main.py", headers=ann).json()["content"]

def test_failed_import_rolls_back_database_and_files():
    root = {"Authorization": "Bearer " + c.post("/api/auth/login", json=dict(username="root", password="password123")).json()["token"]}
    ann = {"Authorization": "Bearer " + c.post("/api/auth/login", json=dict(username="ann", password="password123")).json()["token"]}
    bid = c.post("/api/backups", json={"include_files": True}, headers=root).json()["id"]; p = backup.backup_dir() / f"{bid}.zip"
    # craft a backup that passes validation (checksums recomputed) but violates a primary key on import
    with zipfile.ZipFile(p) as z: members = {n: z.read(n) for n in z.namelist()}
    man = json.loads(members["manifest.json"]); line = members["db/users.jsonl"].decode().split("\n")[0]; blob = (members["db/users.jsonl"].decode() + line + "\n").encode()
    members["db/users.jsonl"] = blob; man["tables"]["users"] = {"rows": man["tables"]["users"]["rows"] + 1, "sha256": hashlib.sha256(blob).hexdigest()}; members["manifest.json"] = json.dumps(man).encode()
    bad = "nexora-backup-20200101-000000-deadbeef"
    with zipfile.ZipFile(backup.backup_dir() / f"{bad}.zip", "w") as z:
        for n, b in members.items(): z.writestr(n, b)
    assert c.post(f"/api/backups/{bad}/validate", headers=root).json()["ok"] is True
    before = (conv_titles(ann), core.rows("SELECT COUNT(*) n FROM users")[0]["n"], sorted(f["path"] for f in c.get("/api/code/projects/1", headers=ann).json()["files"]))
    r = c.post(f"/api/backups/{bad}/restore", json={"confirm": f"RESTORE {bad}"}, headers=root); assert r.status_code == 500 and "rolled back" in r.json()["detail"]
    assert c.get("/api/auth/me", headers=root).status_code == 200                                                    # sessions untouched: nothing was committed
    assert (conv_titles(ann), core.rows("SELECT COUNT(*) n FROM users")[0]["n"], sorted(f["path"] for f in c.get("/api/code/projects/1", headers=ann).json()["files"])) == before
    assert security.MAINTENANCE is False and not [d for d in os.listdir(os.environ["NEXORA_WORKSPACE"] + "/..") if d.startswith("nexora-ws-stage")]
