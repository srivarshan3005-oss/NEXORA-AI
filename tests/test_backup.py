"""Backup / restore tests. Non-destructive tests run in the shared database; live-restore scenarios run in an isolated subprocess with a disposable database."""
import io, json, os, subprocess, sys, zipfile, hashlib, pytest
from pathlib import Path
from test_app import c, A, B
from nexora import core, backup, bgtasks, security
UID = lambda n: core.rows("SELECT id FROM users WHERE username=?", (n,))[0]["id"]
def mk(**kw): r = c.post("/api/backups", headers=A, json=kw); assert r.status_code == 200, r.text; return r.json()
def rewrite(bid, mutate):
    p = backup.backup_dir() / f"{bid}.zip"
    with zipfile.ZipFile(p) as z: members = {n: z.read(n) for n in z.namelist()}
    members = mutate(members) or members
    new = f"nexora-backup-20210101-{abs(hash(json.dumps(sorted(members)))) % 1000000:06d}-{hashlib.md5(bid.encode()).hexdigest()[:8]}"
    with zipfile.ZipFile(backup.backup_dir() / f"{new}.zip", "w") as z:
        for n, b in members.items(): z.writestr(n, b)
    return new

def test_create_backup_contents_manifest_and_exclusions():
    c.put("/api/providers/settings", headers=A, json={"external_key": "sk-backup-secret-777777", "external_url": "https://x.invalid", "external_model": "m"})
    c.post("/api/documents?name=bk.txt", content=b"backup me", headers=A); c.post("/api/code/projects", headers=A, json={"name": "bk", "template": "python"}); b = mk(note="unit")
    assert b["valid_container"] and b["rows"] > 0 and b["files"] >= 1 and b["revision"] == "0006" and b["dialect"] == core.engine().dialect.name and b["kind"] == "manual"
    p = backup.backup_dir() / f"{b['id']}.zip"
    with zipfile.ZipFile(p) as z:
        names = z.namelist(); man = json.loads(z.read("manifest.json")); blob = b"".join(z.read(n) for n in names)
    assert "manifest.json" in names and "db/users.jsonl" in names and "db/sessions.jsonl" not in names and "db/alembic_version.jsonl" not in names and any(n.startswith("workspace/") for n in names)
    assert b"sk-backup-secret-777777" not in blob and man["tables"]["users"]["rows"] == len(core.rows("SELECT id FROM users"))
    assert "embedding" in json.loads(z_line(p, "db/memory.jsonl")) if man["tables"]["memory"]["rows"] else True
    if os.name != "nt": assert os.stat(p).st_mode & 0o077 == 0
    nofiles = mk(include_files=False); assert nofiles["files"] == 0 and nofiles["includes_files"] is False
def z_line(p, member):
    with zipfile.ZipFile(p) as z: return z.read(member).decode().split("\n")[0]

def test_listing_download_delete_and_admin_only():
    b = mk(); assert any(x["id"] == b["id"] for x in c.get("/api/backups", headers=A).json()["backups"]) and c.get(f"/api/backups/{b['id']}", headers=A).json()["id"] == b["id"]
    d = c.get(f"/api/backups/{b['id']}/download", headers=A); assert d.status_code == 200 and d.content[:2] == b"PK" and d.headers["content-type"] == "application/zip"
    for m, path in (("get", "/api/backups"), ("post", "/api/backups"), ("get", f"/api/backups/{b['id']}/download"), ("post", f"/api/backups/{b['id']}/validate"), ("post", f"/api/backups/{b['id']}/test-restore"), ("post", f"/api/backups/{b['id']}/restore"), ("delete", f"/api/backups/{b['id']}"), ("get", "/api/database/tables"), ("post", "/api/database/integrity")):
        assert getattr(c, m)(path, headers=B).status_code == 403, path
    for bad in ("../../etc/passwd", "nexora-backup-x", "nexora-backup-20200101-000000-zzzzzzzz"): assert c.get(f"/api/backups/{bad}/download", headers=A).status_code == 404, bad
    assert c.delete(f"/api/backups/{b['id']}", headers=A).status_code == 200 and c.get(f"/api/backups/{b['id']}", headers=A).status_code == 404

def test_validation_passes_clean_backup_and_detects_every_kind_of_tampering():
    c.post("/api/code/projects", headers=A, json={"name": "bkv", "template": "python"}); b = mk(); v = c.post(f"/api/backups/{b['id']}/validate", headers=A).json(); assert v["ok"] and v["problems"] == [] and v["manifest"]["tables"]["users"] >= 2
    def flip(m): m["db/users.jsonl"] = m["db/users.jsonl"].replace(b"alice", b"mallory")
    def drop_table(m): m.pop("db/notes.jsonl")
    def drop_file(m): m.pop(next(n for n in m if n.startswith("workspace/")))
    def tamper_file(m): n = next(n for n in m if n.startswith("workspace/")); m[n] = m[n] + b"x"
    def extra(m): m["db/evil.jsonl"] = b"{}\n"
    def traversal(m): m["../escape.txt"] = b"x"
    def nomanifest(m): m.pop("manifest.json")
    def badfmt(m): j = json.loads(m["manifest.json"]); j["format_version"] = 99; m["manifest.json"] = json.dumps(j).encode()
    def rowcount(m): j = json.loads(m["manifest.json"]); j["tables"]["users"]["rows"] += 1; m["manifest.json"] = json.dumps(j).encode()
    def newer(m): j = json.loads(m["manifest.json"]); j["revision"] = "9999"; m["manifest.json"] = json.dumps(j).encode()
    for fn, needle in ((flip, "checksum mismatch in table users"), (drop_table, "table file missing"), (drop_file, "workspace file missing"), (tamper_file, "workspace file checksum"), (extra, "not listed in the manifest"), (traversal, "unsafe path"),
                       (nomanifest, "manifest"), (badfmt, "unsupported backup format"), (rowcount, "row count mismatch"), (newer, "newer schema")):
        nb = rewrite(b["id"], fn); r = c.post(f"/api/backups/{nb}/validate", headers=A).json(); assert r["ok"] is False and any(needle in p for p in r["problems"]), (fn.__name__, r)
        c.delete(f"/api/backups/{nb}", headers=A)
    older = rewrite(b["id"], lambda m: m.update({"manifest.json": json.dumps({**json.loads(m["manifest.json"]), "revision": "0005"}).encode()})); r = c.post(f"/api/backups/{older}/validate", headers=A).json(); assert r["ok"] and any("older" in w for w in r["warnings"])
    (backup.backup_dir() / "nexora-backup-20190101-000000-aaaaaaaa.zip").write_bytes(b"not a zip"); assert c.post("/api/backups/nexora-backup-20190101-000000-aaaaaaaa/validate", headers=A).json()["problems"] == ["not a valid ZIP archive"]
    assert any(x["valid_container"] is False for x in c.get("/api/backups", headers=A).json()["backups"])

def test_test_restore_proves_restorability_in_a_disposable_database_without_touching_live_data():
    c.post("/api/memory", headers=A, json={"body": "restore me please"}); c.post("/api/conversations", headers=A, json={"title": "restore conv"}); b = mk(); before = {t["table"]: t["rows"] for t in c.get("/api/database/tables", headers=A).json()["tables"]}
    r = c.post(f"/api/backups/{b['id']}/test-restore", headers=A).json(); assert r["ok"] and r["live_database_touched"] is False and r["restored_rows"] + r["redacted_secrets_skipped"] == b["rows"] and r["tables"] >= 20 and "deleted" in r["target"]
    after = {t["table"]: t["rows"] for t in c.get("/api/database/tables", headers=A).json()["tables"]}; assert {k: v for k, v in after.items() if k != "audit"} == {k: v for k, v in before.items() if k != "audit"} and after["audit"] == before["audit"] + 1 and c.get("/api/auth/me", headers=A).status_code == 200      # only the audit entry for this very call was added
    bad = rewrite(b["id"], lambda m: m.update({"db/users.jsonl": m["db/users.jsonl"] + b"{}\n"})); r = c.post(f"/api/backups/{bad}/test-restore", headers=A).json(); assert r["ok"] is False and r["stage"] == "validation"
    # corrupt-but-checksummed content that cannot be imported fails during the trial restore, not on the live system
    def dup(m):
        j = json.loads(m["manifest.json"]); line = m["db/users.jsonl"].decode().split("\n")[0]; blob = m["db/users.jsonl"] + line.encode() + b"\n"; m["db/users.jsonl"] = blob; j["tables"]["users"] = {"rows": j["tables"]["users"]["rows"] + 1, "sha256": hashlib.sha256(blob).hexdigest()}; m["manifest.json"] = json.dumps(j).encode()
    r = c.post(f"/api/backups/{rewrite(b['id'], dup)}/test-restore", headers=A).json(); assert r["ok"] is False and r["stage"] == "restore" and r["problems"] and r["live_database_touched"] is False

def test_restore_confirmation_and_maintenance_mode_guard():
    b = mk(); assert c.post(f"/api/backups/{b['id']}/restore", headers=A, json={"confirm": "RESTORE"}).status_code == 422 and "RESTORE " + b["id"] in c.post(f"/api/backups/{b['id']}/restore", headers=A, json={"confirm": ""}).json()["detail"]
    assert c.get("/api/auth/me", headers=A).status_code == 200                      # nothing happened
    security.MAINTENANCE = True
    try: r = c.get("/api/auth/me", headers=A); assert r.status_code == 503 and "maintenance" in r.json()["detail"] and c.get("/api/health").status_code == 200
    finally: security.MAINTENANCE = False

def test_concurrent_backup_is_refused_not_corrupted():
    assert backup._lock.acquire(False)
    try: assert c.post("/api/backups", headers=A, json={}).status_code == 409
    finally: backup._lock.release()
    assert not list(backup.backup_dir().glob("*.partial"))

def test_scheduled_backup_via_background_tasks_and_pruning(monkeypatch):
    core.run("DELETE FROM bg_tasks"); t = bgtasks.create(UID("alice"), "admin", "db_backup", {"include_files": False}); bgtasks.tick(wait=True)
    d = c.get(f"/api/background/{t['id']}", headers=A).json(); assert d["status"] == "completed" and d["result"]["id"]
    with pytest.raises(Exception): bgtasks.create(UID("bob"), "user", "db_backup", {})                                         # admin only
    sched = bgtasks.create(UID("alice"), "admin", "db_backup", {"include_files": False}, interval_s=3600); assert sched["scheduled"]
    c.delete(f"/api/background/{sched['id']}", headers=A)
    monkeypatch.setenv("NEXORA_BACKUP_KEEP", "1"); kept_manual = {b["id"] for b in backup.list_backups() if b["kind"] == "manual"}
    backup.create_backup(False, "scheduled"); backup.create_backup(False, "scheduled"); sch = [b for b in backup.list_backups() if b["kind"] == "scheduled"]
    assert len(sch) == 1 and kept_manual <= {b["id"] for b in backup.list_backups()}          # only scheduled backups are pruned; manual ones are never deleted automatically

def test_database_management_endpoints():
    t = c.get("/api/database/tables", headers=A).json(); names = {x["table"] for x in t["tables"]}; assert {"users", "messages", "doc_chunks", "bg_tasks", "tool_audit"} <= names and t["revision"] == "0006" and t["size_bytes"]
    assert "alembic_version" in names and {x["table"]: x["rows"] for x in t["tables"]}["users"] >= 2
    i = c.post("/api/database/integrity", headers=A).json(); assert i["ok"] and i["method"]
    assert c.post("/api/database/optimize", headers=A).json()["ok"] is True

def test_user_export_contains_only_own_data_and_no_secrets():
    c.post("/api/memory", headers=B, json={"body": "bob private memory xyz"}); c.post("/api/documents?name=bobdoc.txt", content=b"bob document text", headers=B)
    z = zipfile.ZipFile(io.BytesIO(c.get("/api/account/export", headers=B).content)); blob = b"".join(z.read(n) for n in z.namelist()).decode("utf-8", "ignore")
    assert "bob private memory xyz" in blob and "bobdoc.txt" in blob and "alice" not in json.loads(z.read("account.json"))["user"]["username"] and "pw_hash" not in blob and "embedding" not in blob
    za = zipfile.ZipFile(io.BytesIO(c.get("/api/account/export", headers=A).content)); assert "bob private memory xyz" not in b"".join(za.read(n) for n in za.namelist()).decode("utf-8", "ignore")
    assert c.get("/api/account/export").status_code == 401

def _run_isolated(extra_env, timeout=240):
    env = {**os.environ, **extra_env}; env.pop("NEXORA_TEST_DATABASE_URL", None); env.pop("NEXORA_DATABASE_URL", None); env.pop("NEXORA_DB", None); env.pop("NEXORA_WORKSPACE", None)
    if "RESTORE_PG_URL" not in extra_env: env.pop("RESTORE_PG_URL", None)
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", str(Path(__file__).parent / "isolated" / "live_restore_scenarios.py")], capture_output=True, text=True, env=env, timeout=timeout, cwd=str(Path(__file__).parent.parent))
def test_live_restore_in_isolated_sqlite_database():
    r = _run_isolated({}); assert r.returncode == 0 and "2 passed" in r.stdout, r.stdout[-3000:] + r.stderr[-1500:]
@pytest.mark.skipif(not os.environ.get("NEXORA_TEST_DATABASE_URL"), reason="set NEXORA_TEST_DATABASE_URL to also test live restore on PostgreSQL")
def test_live_restore_in_isolated_postgresql_database():
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    u = make_url(os.environ["NEXORA_TEST_DATABASE_URL"]); admin_eng = create_engine(u.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin_eng.connect() as k: k.execute(text("DROP DATABASE IF EXISTS nexora_restore_iso WITH (FORCE)")); k.execute(text("CREATE DATABASE nexora_restore_iso"))
    iso = create_engine(u.set(database="nexora_restore_iso"), isolation_level="AUTOCOMMIT")
    with iso.connect() as k: k.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    iso.dispose()
    try: r = _run_isolated({"RESTORE_PG_URL": u.set(database="nexora_restore_iso").render_as_string(hide_password=False)}); assert r.returncode == 0 and "2 passed" in r.stdout, r.stdout[-3000:] + r.stderr[-1500:]
    finally:
        with admin_eng.connect() as k: k.execute(text("DROP DATABASE IF EXISTS nexora_restore_iso WITH (FORCE)"))
