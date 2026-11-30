"""Database backup, validation, restore and per-user export.

Format: ZIP containing manifest.json (versions, per-table row counts + SHA-256, per-file SHA-256), db/<table>.jsonl (logical export - works on SQLite and
PostgreSQL, also across dialects) and optionally workspace/<...> files. NOT included on purpose: sessions (everyone signs in again) and the VALUES of stored
secrets (provider keys; they are encrypted with a server-local key that is not part of the backup - re-enter them after restoring on another machine).
Backups contain every user's data and password hashes and are not encrypted: store them like the database itself (files are created owner-only).

Live restore is destructive by nature, so it is admin-only, needs the typed confirmation `RESTORE <backup id>`, first creates and validates a pre-restore
safety backup, swaps workspace files reversibly, and imports all rows in ONE transaction (any error rolls the database back untouched)."""
from __future__ import annotations
import hashlib, io, json, logging, os, re, shutil, tempfile, threading, time, uuid, zipfile
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import MetaData, create_engine, inspect, text, delete, insert, select
from sqlalchemy.types import NullType
from . import auth, bgtasks, core, security
from .auth import admin, user
from .core import ROOT, E, cfg, now, rows

router = APIRouter(tags=["backup"])
log = logging.getLogger("nexora.backup")
FORMAT = 1; ID_RE = re.compile(r"^nexora-backup-\d{8}-\d{6}-[a-f0-9]{8}$")
EXCLUDE_TABLES = {"alembic_version", "sessions"}
_lock = threading.Lock()
class BackupError(Exception): pass

def backup_dir():
    d = Path(E("NEXORA_BACKUP_DIR") or (Path(E("NEXORA_DB", str(ROOT / "data" / "nexora.db"))).parent / "backups")); d.mkdir(parents=True, exist_ok=True)
    try: os.chmod(d, 0o700)
    except OSError: pass
    return d
def _workspace(): return Path(cfg()["workspace"]).resolve()
def _jline(o): return json.dumps(o, ensure_ascii=False, default=str, separators=(",", ":"))

# ------------------------------------------------------------------ export / import primitives
def _reflect(engine):
    md = MetaData(); md.reflect(bind=engine); return md      # foreign keys resolved: sorted_tables gives parents-before-children order
def _vector_cols(table): return [c.name for c in table.columns if isinstance(c.type, NullType) or "vector" in str(c.type).lower()]
def export_tables(engine, redact_secrets=True):
    """-> {table: [row dicts]} for every table except sessions/alembic_version. Vector columns are exported as their text form '[0.1,...]' (valid JSON)."""
    md = _reflect(engine); out = {}
    with engine.connect() as c:
        for name in sorted(md.tables):
            if name in EXCLUDE_TABLES: continue
            t = md.tables[name]; vecs = _vector_cols(t)
            cols = [(text(f'CAST("{col.name}" AS TEXT) AS "{col.name}"') if col.name in vecs and engine.dialect.name == "postgresql" else col) for col in t.columns]
            data = []
            for r in c.execute(select(*cols)).mappings():
                d = {k: (list(v) if isinstance(v, memoryview) else v) for k, v in r.items()}
                if name == "app_settings" and redact_secrets and d.get("secret"): d["value"] = ""
                data.append(d)
            out[name] = data
    return out

def _sync_sequences(conn):
    if conn.dialect.name != "postgresql": return
    for (t,) in conn.execute(text("SELECT table_name FROM information_schema.columns WHERE table_schema='public' AND column_name='id' AND column_default LIKE 'nextval%'")).all():
        conn.execute(text(f'SELECT setval(pg_get_serial_sequence(\'"{t}"\',\'id\'), COALESCE((SELECT MAX(id) FROM "{t}"),0)+1, false)'))

def import_tables(engine, data, keep_live_secrets=True):
    """Replace the contents of every restorable table in ONE transaction. Raises on any problem; the transaction then rolls back and nothing changes."""
    md = _reflect(engine)
    with engine.begin() as conn:
        live_secrets = []
        if keep_live_secrets and "app_settings" in md.tables:
            live_secrets = [dict(r) for r in conn.execute(text("SELECT key,value,secret,updated FROM app_settings WHERE secret=1")).mappings()]
        for t in reversed(md.sorted_tables):                       # children first
            if t.name not in EXCLUDE_TABLES: conn.execute(delete(t))
        for t in md.sorted_tables:                                  # parents first
            name = t.name
            if name not in data or name in EXCLUDE_TABLES: continue
            rws = data[name]; have = {c.name for c in t.columns}; vecs = set(_vector_cols(t)) if conn.dialect.name == "postgresql" else set()
            batch = []
            for r in rws:
                if name == "app_settings" and r.get("secret") and not r.get("value"): continue        # redacted secret: keep whatever the live system has
                row = {k: v for k, v in r.items() if k in have}
                for vc in vecs:
                    if row.get(vc) is not None and not isinstance(row[vc], str): row[vc] = json.dumps(row[vc])
                batch.append(row)
                if len(batch) >= 500:
                    conn.execute(insert(t), batch); batch = []
            if batch: conn.execute(insert(t), batch)
        if live_secrets:
            have_keys = {r[0] for r in conn.execute(text("SELECT key FROM app_settings")).all()}
            for s in live_secrets:
                if s["key"] not in have_keys: conn.execute(text("INSERT INTO app_settings(key,value,secret,updated) VALUES(:key,:value,:secret,:updated)"), s)
        _sync_sequences(conn)

# ------------------------------------------------------------------ create
def _sha(b): return hashlib.sha256(b).hexdigest()
def _head_revision(): return core.db_info()["revision"]
def create_backup(include_files=True, kind="manual", note=""):
    if not _lock.acquire(blocking=False): raise BackupError("another backup or restore is already running")
    try:
        bid = f"nexora-backup-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"; path = backup_dir() / f"{bid}.zip"; tmp = path.with_suffix(".partial")
        data = export_tables(core.engine()); man = {"format_version": FORMAT, "id": bid, "created": now(), "kind": kind, "note": note[:200], "app_version": "0.6.0", "dialect": core.engine().dialect.name,
                                                    "revision": _head_revision(), "tables": {}, "files": {}, "includes_files": include_files, "excluded": sorted(EXCLUDE_TABLES) + ["secret values"]}
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh, zipfile.ZipFile(fh, "w", zipfile.ZIP_DEFLATED) as z:
            for name, rws in data.items():
                blob = ("\n".join(_jline(r) for r in rws) + ("\n" if rws else "")).encode(); z.writestr(f"db/{name}.jsonl", blob); man["tables"][name] = {"rows": len(rws), "sha256": _sha(blob)}
            if include_files:
                ws = _workspace(); cap = int(os.environ.get("NEXORA_BACKUP_MAX_MB", "2048")) * 1024 * 1024; total = 0
                if ws.is_dir():
                    for p in sorted(ws.rglob("*")):
                        if not p.is_file() or p.is_symlink(): continue
                        rel = p.relative_to(ws).as_posix(); total += p.stat().st_size
                        if total > cap: raise BackupError(f"workspace files exceed the {cap // 1024 // 1024} MB backup limit (set NEXORA_BACKUP_MAX_MB or back up with include_files=false)")
                        b = p.read_bytes(); z.writestr(f"workspace/{rel}", b); man["files"][rel] = _sha(b)
            z.writestr("manifest.json", json.dumps(man, indent=2))
        os.replace(tmp, path); _prune(bid)
        return summary(path)
    except Exception:
        try: tmp.unlink()
        except Exception: pass
        raise
    finally: _lock.release()

def _prune(just_created=None):
    """Only SCHEDULED backups are ever deleted automatically, oldest first (by file modification time), and never the one just created."""
    keep = max(1, int(os.environ.get("NEXORA_BACKUP_KEEP", "20")))
    auto = sorted((p for p in backup_dir().glob("nexora-backup-*.zip") if ID_RE.match(p.stem) and summary(p).get("kind") == "scheduled"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
    for p in auto[keep:]:
        if p.stem != just_created: p.unlink(missing_ok=True)

def summary(path: Path):
    try:
        with zipfile.ZipFile(path) as z: m = json.loads(z.read("manifest.json"))
    except Exception: return {"id": path.stem, "valid_container": False, "bytes": path.stat().st_size, "kind": "unknown", "created": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(path.stat().st_mtime))}
    return {"id": m["id"], "created": m["created"], "kind": m.get("kind"), "note": m.get("note", ""), "bytes": path.stat().st_size, "dialect": m["dialect"], "revision": m["revision"], "app_version": m.get("app_version"),
            "tables": len(m["tables"]), "rows": sum(t["rows"] for t in m["tables"].values()), "files": len(m["files"]), "includes_files": m.get("includes_files"), "valid_container": True}
def list_backups():
    return sorted((summary(p) for p in backup_dir().glob("nexora-backup-*.zip") if ID_RE.match(p.stem)), key=lambda b: b["created"], reverse=True)
def _path(bid):
    if not ID_RE.match(bid or ""): raise HTTPException(404, "backup not found")
    p = backup_dir() / f"{bid}.zip"
    if not p.is_file(): raise HTTPException(404, "backup not found")
    return p

# ------------------------------------------------------------------ validate
def validate(path: Path, check_target_revision=True):
    """Deep validation without touching the database. Returns {ok, problems[], warnings[], manifest}."""
    problems, warnings = [], []; man = None
    try: z = zipfile.ZipFile(path)
    except zipfile.BadZipFile: return {"ok": False, "problems": ["not a valid ZIP archive"], "warnings": [], "manifest": None}
    with z:
        bad = z.testzip()
        if bad: problems.append(f"corrupt archive member: {bad}")
        try: man = json.loads(z.read("manifest.json"))
        except Exception: return {"ok": False, "problems": problems + ["manifest.json missing or unreadable"], "warnings": warnings, "manifest": None}
        if man.get("format_version") != FORMAT: problems.append(f"unsupported backup format {man.get('format_version')} (this version reads format {FORMAT})")
        names = set(z.namelist())
        for n in names:
            if n.startswith("/") or ".." in n.split("/") or "\\" in n: problems.append(f"unsafe path in archive: {n[:80]}")
        for t, info in man.get("tables", {}).items():
            member = f"db/{t}.jsonl"
            if member not in names: problems.append(f"table file missing: {t}"); continue
            blob = z.read(member)
            if _sha(blob) != info["sha256"]: problems.append(f"checksum mismatch in table {t}"); continue
            lines = [l for l in blob.decode("utf-8").split("\n") if l]
            try: [json.loads(l) for l in lines]
            except ValueError: problems.append(f"table {t} contains invalid JSON"); continue
            if len(lines) != info["rows"]: problems.append(f"row count mismatch in {t}: manifest {info['rows']}, file {len(lines)}")
        for rel, sha in man.get("files", {}).items():
            member = f"workspace/{rel}"
            if member not in names: problems.append(f"workspace file missing: {rel[:80]}")
            elif _sha(z.read(member)) != sha: problems.append(f"workspace file checksum mismatch: {rel[:80]}")
        extra = {n for n in names if n.startswith("db/") and n[3:-6] not in man.get("tables", {})} | {n for n in names if n.startswith("workspace/") and n[10:] not in man.get("files", {})}
        if extra: problems.append(f"{len(extra)} archive member(s) are not listed in the manifest")
    if check_target_revision and not problems:
        cur = _head_revision()
        if man["revision"] > cur: problems.append(f"backup was made by a newer schema ({man['revision']}) than this installation ({cur}); upgrade NEXORA first")
        elif man["revision"] < cur: warnings.append(f"backup schema {man['revision']} is older than {cur}; columns/tables added since will be empty or default")
    if man and man.get("dialect") != core.engine().dialect.name: warnings.append(f"backup was made on {man['dialect']}; it will be imported into {core.engine().dialect.name} (supported)")
    return {"ok": not problems, "problems": problems, "warnings": warnings, "manifest": {k: man[k] for k in ("id", "created", "kind", "revision", "dialect", "includes_files")} | {"rows": sum(t["rows"] for t in man["tables"].values()), "tables": {t: i["rows"] for t, i in man["tables"].items()}} if man else None}

def _read_tables(path):
    with zipfile.ZipFile(path) as z:
        man = json.loads(z.read("manifest.json"))
        return man, {t: [json.loads(l) for l in z.read(f"db/{t}.jsonl").decode().split("\n") if l] for t in man["tables"]}

# ------------------------------------------------------------------ test restore (disposable database; live data never touched)
def test_restore(path: Path):
    v = validate(path, check_target_revision=False)
    if not v["ok"]: return {"ok": False, "stage": "validation", **{k: v[k] for k in ("problems", "warnings")}}
    man, data = _read_tables(path); d = Path(tempfile.mkdtemp(prefix="nexora-restore-test-")); eng = None
    try:
        eng = create_engine(f"sqlite:///{(d / 'test.db').as_posix()}"); core.migrate(eng)
        import_tables(eng, data, keep_live_secrets=False)
        got = export_tables(eng, redact_secrets=False); problems = []; skipped = 0
        for t, rws in data.items():
            expected = len(rws)
            if t == "app_settings":                       # redacted secrets are intentionally not imported (the live system keeps its own)
                red = sum(1 for r in rws if r.get("secret") and not r.get("value")); skipped += red; expected -= red
            if t in got and len(got[t]) != expected: problems.append(f"{t}: restored {len(got[t])} rows, expected {expected}")
            if t not in got and rws: problems.append(f"{t}: table does not exist after migration")
        with eng.connect() as c:
            integ = c.execute(text("PRAGMA integrity_check")).scalar()
        if integ != "ok": problems.append(f"integrity check: {integ}")
        return {"ok": not problems, "stage": "restore", "problems": problems, "warnings": v["warnings"], "restored_rows": sum(len(r) for r in got.values()), "redacted_secrets_skipped": skipped, "tables": len(got), "target": "temporary SQLite database (deleted)", "live_database_touched": False}
    except Exception as e: return {"ok": False, "stage": "restore", "problems": [f"{type(e).__name__}: {str(e)[:300]}"], "warnings": v["warnings"], "live_database_touched": False}
    finally:
        if eng: eng.dispose()
        shutil.rmtree(d, ignore_errors=True)

# ------------------------------------------------------------------ live restore
def restore_live(path: Path, bid: str, restore_files=True):
    v = validate(path)
    if not v["ok"]: raise BackupError("backup failed validation: " + "; ".join(v["problems"][:3]))
    man, data = _read_tables(path)
    pre = create_backup(include_files=restore_files, kind="pre-restore", note=f"automatic safety backup before restoring {bid}")        # takes/releases the lock itself
    pv = validate(backup_dir() / f"{pre['id']}.zip", check_target_revision=False)
    if not pv["ok"]: raise BackupError("the pre-restore safety backup failed validation; restore aborted, nothing was changed: " + "; ".join(pv["problems"][:2]))
    if not _lock.acquire(blocking=False): raise BackupError("another backup or restore is already running")
    security.MAINTENANCE = True; aside = None; stage = None; ws = _workspace()
    try:
        if restore_files and man.get("includes_files"):
            stage = Path(tempfile.mkdtemp(prefix="nexora-ws-stage-", dir=str(ws.parent)))
            with zipfile.ZipFile(path) as z:
                for rel in man["files"]:
                    dest = (stage / rel).resolve()
                    if stage.resolve() not in dest.parents: raise BackupError("unsafe path in backup")
                    dest.parent.mkdir(parents=True, exist_ok=True); dest.write_bytes(z.read(f"workspace/{rel}"))
            aside = ws.parent / f"{ws.name}.pre-restore-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
            if ws.exists(): os.replace(ws, aside)
            os.replace(stage, ws); stage = None
        try: import_tables(core.engine(), data)
        except Exception:
            if aside is not None:                                                    # database rolled back; put the old files back
                shutil.rmtree(ws, ignore_errors=True); os.replace(aside, ws); aside = None
            raise
        core.run("DELETE FROM sessions"); core.invalidate_settings()
        return {"restored_from": bid, "rows": sum(len(r) for r in data.values()), "files_restored": len(man["files"]) if aside is not None or restore_files and man.get("includes_files") else 0,
                "safety_backup": pre["id"], "previous_files_kept_at": str(aside) if aside else None, "all_sessions_ended": True, "warnings": v["warnings"]}
    finally:
        if stage: shutil.rmtree(stage, ignore_errors=True)
        security.MAINTENANCE = False; _lock.release()

# ------------------------------------------------------------------ per-user export
USER_TABLES = {"conversations": "user_id", "memory": "user_id", "notes": "user_id", "documents": "user_id", "doc_analyses": "user_id", "projects": "user_id", "tasks": "user_id", "agent_jobs": "user_id", "research_projects": "user_id"}
def user_export(uid):
    buf = io.BytesIO(); u = rows("SELECT id,username,role,created FROM users WHERE id=?", (uid,))[0]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("account.json", json.dumps({"exported": now(), "user": u, "note": "Your own data only. Passwords, sessions and secrets are never exported."}, indent=2, default=str))
        for t, col in USER_TABLES.items():
            try: r = rows(f"SELECT * FROM {t} WHERE {col}=?", (uid,))
            except Exception: continue
            for x in r: x.pop("embedding", None); x.pop("content", None) if t == "documents" and False else None
            z.writestr(f"data/{t}.json", json.dumps(r, indent=2, default=str, ensure_ascii=False))
        convs = [c["id"] for c in rows("SELECT id FROM conversations WHERE user_id=?", (uid,))]
        msgs = [m for cid in convs for m in rows("SELECT * FROM messages WHERE conv_id=? ORDER BY id", (cid,))]; z.writestr("data/messages.json", json.dumps(msgs, indent=2, default=str, ensure_ascii=False))
        base = _workspace() / str(uid)
        if base.is_dir():
            for p in sorted(base.rglob("*")):
                if p.is_file() and not p.is_symlink(): z.write(p, f"files/{p.relative_to(base).as_posix()}")
    return buf.getvalue()

# ------------------------------------------------------------------ database management
def tables_info():
    md = _reflect(core.engine()); out = []
    with core.engine().connect() as c:
        for n in sorted(md.tables): out.append({"table": n, "rows": c.execute(text(f'SELECT COUNT(*) FROM "{n}"')).scalar()})
    return out
def integrity():
    e = core.engine()
    with e.connect() as c:
        if e.dialect.name == "sqlite": r = c.execute(text("PRAGMA integrity_check")).all(); ok = r == [("ok",)]; return {"ok": ok, "method": "PRAGMA integrity_check", "details": [x[0] for x in r][:10]}
        c.execute(text("SELECT 1")); return {"ok": True, "method": "connection + catalog query (PostgreSQL has no integrity_check; use pg_amcheck for deep checks)", "details": []}
def size_bytes():
    e = core.engine()
    if e.dialect.name == "sqlite": p = Path(e.url.database or ""); return p.stat().st_size if p.is_file() else None
    with e.connect() as c: return c.execute(text("SELECT pg_database_size(current_database())")).scalar()

# ------------------------------------------------------------------ API
class NewBackup(BaseModel): include_files: bool = True; note: str = Field("", max_length=200)
class Restore(BaseModel): confirm: str = Field(max_length=100); restore_files: bool = True
@router.get("/api/backups")
def api_list(a=Depends(admin)): return {"backups": list_backups(), "directory": str(backup_dir()), "format": f"zip v{FORMAT}: logical JSONL tables + SHA-256 manifest", "excluded": "sessions and secret values (re-enter provider keys after restoring elsewhere)", "encrypted": False}
@router.post("/api/backups")
def api_create(b: NewBackup, a=Depends(admin)):
    try: r = create_backup(b.include_files, "manual", b.note)
    except BackupError as e: raise HTTPException(409, str(e))
    auth.audit(a["id"], "backup_create", r["id"]); return r
@router.get("/api/backups/{bid}")
def api_get(bid: str, a=Depends(admin)): return summary(_path(bid))
@router.get("/api/backups/{bid}/download")
def api_download(bid: str, a=Depends(admin)):
    auth.audit(a["id"], "backup_download", bid); return FileResponse(_path(bid), media_type="application/zip", filename=f"{bid}.zip")
@router.post("/api/backups/{bid}/validate")
def api_validate(bid: str, a=Depends(admin)): return validate(_path(bid))
@router.post("/api/backups/{bid}/test-restore")
def api_test(bid: str, a=Depends(admin)): r = test_restore(_path(bid)); auth.audit(a["id"], "backup_test_restore", f"{bid} ok={r['ok']}"); return r
@router.post("/api/backups/{bid}/restore")
def api_restore(bid: str, b: Restore, a=Depends(admin)):
    p = _path(bid)
    if b.confirm != f"RESTORE {bid}": raise HTTPException(422, f"confirmation required: send confirm exactly as 'RESTORE {bid}'. This replaces ALL current data (a safety backup is made first).")
    try: r = restore_live(p, bid, b.restore_files)
    except BackupError as e: raise HTTPException(409, str(e))
    except Exception as e:
        log.exception("live restore failed; database transaction rolled back"); raise HTTPException(500, f"restore failed and the database was rolled back: {type(e).__name__}")
    return r
@router.delete("/api/backups/{bid}")
def api_delete(bid: str, a=Depends(admin)): _path(bid).unlink(); auth.audit(a["id"], "backup_delete", bid); return {"deleted": bid}
@router.get("/api/account/export")
def api_user_export(u=Depends(user)):
    auth.audit(u["id"], "account_export"); return Response(user_export(u["id"]), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="nexora-my-data-{u["username"]}.zip"'})
@router.get("/api/database/tables")
def api_tables(a=Depends(admin)): return {"tables": tables_info(), "size_bytes": size_bytes(), **core.db_info()}
@router.post("/api/database/integrity")
def api_integrity(a=Depends(admin)): return integrity()
@router.post("/api/database/optimize")
def api_optimize(a=Depends(admin)):
    e = core.engine()
    with e.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        c.execute(text("VACUUM" if e.dialect.name == "sqlite" else "ANALYZE")); 
        if e.dialect.name == "sqlite": c.execute(text("ANALYZE"))
    auth.audit(a["id"], "db_optimize"); return {"ok": True, "operation": "VACUUM + ANALYZE" if e.dialect.name == "sqlite" else "ANALYZE"}

def _h_backup(ctx):
    r = create_backup(bool(ctx.params.get("include_files", True)), "scheduled", "scheduled backup"); ctx.progress(100); return r
bgtasks.register("db_backup", _h_backup, title="Database backup", admin_only=True, schedulable=True, dedupe=True, params={"include_files": "bool"})
