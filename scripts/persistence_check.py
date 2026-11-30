#!/usr/bin/env python3
"""Restart + persistence verification against the REAL server process (standard library only; runs on Windows, macOS and Linux).

Starts `python -m nexora` on a temporary (or supplied) database, creates data in every studio through the HTTP API, STOPS the process, starts it again on the same
database and confirms that all data, the schema revision and the login survived. Exit code 0 only if every check passed. Usage:
    python scripts/persistence_check.py                       # temporary SQLite database
    python scripts/persistence_check.py --database-url postgresql+psycopg://user:pw@127.0.0.1:5432/emptydb   # an EMPTY PostgreSQL database you own"""
import argparse, json, os, shutil, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
results = []

def check(name, ok, detail=""):
    results.append({"check": name, "passed": bool(ok), "detail": str(detail)[:300]}); print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail and not ok else ""), flush=True); return ok

class Client:
    def __init__(self, base): self.base, self.token = base, ""
    def call(self, method, path, body=None, raw=None, ctype="application/json"):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={"Content-Type": ctype, **({"Authorization": "Bearer " + self.token} if self.token else {})})
        try:
            with urllib.request.urlopen(req, timeout=60) as r: b = r.read(); return r.status, (json.loads(b) if b[:1] in (b"{", b"[") else b)
        except urllib.error.HTTPError as e:
            b = e.read(); return e.code, (json.loads(b) if b[:1] in (b"{", b"[") else b)

def free_port():
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); return s.getsockname()[1]

def start(env, port):
    p = subprocess.Popen([sys.executable, "-m", "nexora"], cwd=ROOT, env={**env, "NEXORA_PORT": str(port), "NEXORA_HOST": "127.0.0.1"}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for _ in range(150):
        if p.poll() is not None: raise RuntimeError("server exited during startup:\n" + (p.stdout.read() or "")[-1500:])
        try: urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1); return p
        except Exception: time.sleep(.2)
    p.kill(); raise RuntimeError("server did not become healthy in 30 s")

def stop(p):
    p.terminate()
    try: p.wait(15)
    except subprocess.TimeoutExpired: p.kill(); p.wait(10)
    return (p.stdout.read() or "") if p.stdout else ""

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--database-url"); a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="nexora-persist-")); env = {**os.environ, "NEXORA_DB": str(tmp / "p.db"), "NEXORA_WORKSPACE": str(tmp / "ws"), "NEXORA_BACKUP_DIR": str(tmp / "bk"),
        "OLLAMA_URL": "http://127.0.0.1:9", "NEXORA_RATE_LIMIT": "100000", "NEXORA_AUTH_RATE_LIMIT": "100000"}
    env.pop("NEXORA_DATABASE_URL", None)
    if a.database_url: env["NEXORA_DATABASE_URL"] = a.database_url
    port = free_port(); base = f"http://127.0.0.1:{port}"; log1 = log2 = ""; ids = {}
    try:
        p = start(env, port); c = Client(base)
        st, r = c.call("POST", "/api/auth/register", {"username": "persist", "password": "persist-pass-1"}); check("register first user", st == 200, r); c.token = r["token"]
        st, me = c.call("GET", "/api/auth/me"); check("first user is admin", me.get("role") == "admin", me)
        st, conv = c.call("POST", "/api/conversations", {}); ids["conv"] = conv["id"]; c.call("POST", f"/api/conversations/{ids['conv']}/messages", {"content": "calc 6*7"}); c.call("PATCH", f"/api/conversations/{ids['conv']}", {"title": "Persisted chat", "pinned": True})
        st, m = c.call("POST", "/api/memory", {"body": "persistence check fact about otters"}); ids["mem"] = m["id"]
        st, d = c.call("POST", "/api/documents?name=persist.md", raw=b"# Persist\nThe otter document survives restarts.", ctype="application/octet-stream"); ids["doc"] = d["id"]; check("document extracted", d.get("extract_status") == "ok", d)
        st, pr = c.call("POST", "/api/code/projects", {"name": "PersistProj", "template": "python"}); ids["proj"] = pr["project"]["id"]; c.call("PUT", f"/api/code/projects/{ids['proj']}/file", {"path": "notes.txt", "content": "kept"})
        st, ds = c.call("POST", "/api/data/upload?name=p.csv", raw=b"a,b\n1,2\n3,4\n", ctype="application/octet-stream"); ids["ds"] = ds["id"]
        st, ws = c.call("POST", "/api/websites", {"name": "PersistSite", "template": "static"}); ids["site"] = ws["id"]
        st, bg = c.call("POST", "/api/background", {"kind": "reindex_memory", "params": {}}); ids["bg"] = bg["id"]
        for _ in range(60):
            if c.call("GET", f"/api/background/{ids['bg']}")[1]["status"] == "completed": break
            time.sleep(.25)
        st, bk = c.call("POST", "/api/backups", {"include_files": True}); check("backup created before restart", st == 200 and bk.get("valid_container"), bk); ids["backup"] = bk["id"]
        rev1 = c.call("GET", "/api/database/tables")[1]["revision"]; files1 = sorted(f["path"] for f in c.call("GET", f"/api/code/projects/{ids['proj']}")[1]["files"])
        log1 = stop(p); check("server stopped cleanly", p.returncode is not None)
        p = start(env, port); c = Client(base)
        st, r = c.call("POST", "/api/auth/login", {"username": "persist", "password": "persist-pass-1"}); check("login works after restart (password hash persisted)", st == 200, r); c.token = r["token"]
        st, cv = c.call("GET", f"/api/conversations/{ids['conv']}"); check("conversation, messages and pin persisted", st == 200 and cv["title"] == "Persisted chat" and cv["pinned"] == 1 and any("42" in x["content"] for x in cv["messages"]), cv)
        st, mem = c.call("GET", "/api/memory?q=otters"); check("memory persisted and searchable", st == 200 and any(x["id"] == ids["mem"] for x in mem), mem)
        st, dp = c.call("GET", f"/api/documents/{ids['doc']}/preview"); check("document text persisted", st == 200 and "otter document" in json.dumps(dp), dp)
        st, hits = c.call("GET", "/api/documents/search?q=otter"); check("document passages (retrieval index) persisted", st == 200 and any(x["document_id"] == ids["doc"] for x in hits["results"]), hits)
        st, f = c.call("GET", f"/api/code/projects/{ids['proj']}"); check("code project files persisted", st == 200 and sorted(x["path"] for x in f["files"]) == files1, f)
        check("project file content persisted", c.call("GET", f"/api/code/projects/{ids['proj']}/file?path=notes.txt")[1].get("content") == "kept")
        st, pv = c.call("GET", f"/api/data/{ids['ds']}/preview"); check("dataset persisted", st == 200 and pv["total_rows"] == 2, pv)
        st, w = c.call("GET", f"/api/websites/{ids['site']}"); check("website project persisted", st == 200 and "index.html" in w["files"], w)
        st, t = c.call("GET", f"/api/background/{ids['bg']}"); check("background task state persisted", st == 200 and t["status"] == "completed", t)
        st, bks = c.call("GET", "/api/backups"); check("backup file persisted and valid", any(b["id"] == ids["backup"] for b in bks["backups"]) and c.call("POST", f"/api/backups/{ids['backup']}/validate")[1].get("ok") is True)
        check("schema revision unchanged", c.call("GET", "/api/database/tables")[1]["revision"] == rev1 == "0006", rev1)
        check("no unhandled server errors in logs", "Traceback" not in log1)
        log2 = stop(p); check("no unhandled server errors after restart", "Traceback" not in log2, log2[-400:])
    except Exception as e:
        check("persistence run completed without exception", False, repr(e))
    finally: shutil.rmtree(tmp, ignore_errors=True)
    ok = all(r["passed"] for r in results); print(f"\n{sum(r['passed'] for r in results)}/{len(results)} checks passed"); print(json.dumps({"ok": ok, "database": "postgresql" if a.database_url else "sqlite"}))
    return 0 if ok else 1

if __name__ == "__main__": sys.exit(main())
