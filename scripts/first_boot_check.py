"""First-boot verification against a REAL server process and an EMPTY data directory (never touches your ./data or .env).

    python scripts/first_boot_check.py

Starts uvicorn with NEXORA_DB pointing into a brand-new temporary folder (which does not exist yet), then checks: automatic database creation,
registration (first account = admin), login, creating data, uploading a DOCX and a text file, a hard server stop and restart, and that
accounts, the old session token, and all data are still there. Exit code 0 = all checks passed.
"""
import io, json, os, signal, socket, subprocess, sys, tempfile, time, zipfile
from pathlib import Path
import httpx

ROOT = Path(__file__).resolve().parent.parent
NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

def tiny_docx():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{NS}"><w:body><w:p><w:r><w:t>First boot DOCX paragraph</w:t></w:r></w:p></w:body></w:document>')
    return b.getvalue()

def free_port():
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); return s.getsockname()[1]

class Server:
    def __init__(self, env, port): self.env, self.port, self.p, self.log = env, port, None, env["NEXORA_LOG"]
    def start(self):
        self.p = subprocess.Popen([sys.executable, "-m", "uvicorn", "nexora.main:app", "--host", "127.0.0.1", "--port", str(self.port), "--log-level", "warning"],
                                  cwd=str(ROOT), env=self.env, stdout=open(self.log, "ab"), stderr=subprocess.STDOUT)
        for _ in range(100):
            try:
                if httpx.get(f"http://127.0.0.1:{self.port}/api/health", timeout=2).json().get("status") == "ok": return
            except Exception: time.sleep(0.3)
        raise SystemExit("server did not become healthy:\n" + Path(self.log).read_text()[-2000:])
    def stop(self):
        self.p.terminate()   # SIGTERM on Linux/macOS, TerminateProcess on Windows
        try: self.p.wait(15)
        except subprocess.TimeoutExpired: self.p.kill(); self.p.wait()

results = []
def check(name, ok, detail=""):
    results.append(ok); print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f": {detail}" if detail and not ok else ""), flush=True)

def main():
    tmp = Path(tempfile.mkdtemp(prefix="nexora-firstboot-")); data = tmp / "data"        # 'data' does not exist yet on purpose
    env = {k: v for k, v in os.environ.items() if not k.startswith("NEXORA_")}
    env.update(NEXORA_DB=str(data / "nexora.db"), NEXORA_WORKSPACE=str(tmp / "workspace"), NEXORA_LOG=str(tmp / "server.log"), OLLAMA_URL="http://127.0.0.1:9", PYTHONPATH=str(ROOT))
    port = free_port(); base = f"http://127.0.0.1:{port}"; srv = Server(env, port)
    try:
        check("data directory absent before first start", not data.exists())
        srv.start()
        check("database file created automatically", (data / "nexora.db").is_file())
        check("web UI or API root responds", httpx.get(base + "/api/health").status_code == 200)
        r = httpx.post(base + "/api/auth/register", json=dict(username="firstuser", password="first-boot-pass-1")); check("first registration succeeds", r.status_code == 200, r.text)
        tok = r.json().get("token", ""); H = {"Authorization": "Bearer " + tok}
        me = httpx.get(base + "/api/auth/me", headers=H).json(); check("first account is admin", me.get("role") == "admin", str(me))
        check("wrong password rejected", httpx.post(base + "/api/auth/login", json=dict(username="firstuser", password="nope-nope-nope")).status_code == 401)
        r = httpx.post(base + "/api/auth/login", json=dict(username="firstuser", password="first-boot-pass-1")); check("login succeeds", r.status_code == 200, r.text)
        mem = httpx.post(base + "/api/memory", headers=H, json={"body": "first boot memory marker"}); check("memory saved", mem.status_code == 200, mem.text)
        d1 = httpx.post(base + "/api/documents?name=first.docx", headers=H, content=tiny_docx(), timeout=60); check("DOCX upload extracted", d1.status_code == 200 and d1.json().get("extract_status") == "ok", d1.text[:200])
        d2 = httpx.post(base + "/api/documents?name=note.txt", headers=H, content=b"plain text first boot document", timeout=60); check("text upload extracted", d2.status_code == 200 and d2.json().get("extract_status") == "ok", d2.text[:200])
        check("database stores a modern password hash", __import__("sqlite3").connect(str(data / "nexora.db")).execute("select pw_hash from users").fetchone()[0].startswith("pbkdf2_sha256$600000$"))
        srv.stop(); srv.start()
        check("session token survives a server restart", httpx.get(base + "/api/auth/me", headers=H).status_code == 200)
        r = httpx.post(base + "/api/auth/login", json=dict(username="firstuser", password="first-boot-pass-1")); check("login works after restart", r.status_code == 200, r.text)
        H2 = {"Authorization": "Bearer " + r.json().get("token", "")}
        check("memory persisted", "first boot memory marker" in httpx.get(base + "/api/memory", headers=H2).text)
        docs = httpx.get(base + "/api/documents", headers=H2).json(); names = sorted(x["name"] for x in (docs if isinstance(docs, list) else docs.get("documents", [])))
        check("documents persisted", names == ["first.docx", "note.txt"], str(names))
        r = httpx.post(base + "/api/auth/register", json=dict(username="second", password="second-boot-pass-1")); check("second registration follows the registration policy", r.status_code in (200, 403), r.text)
    finally:
        try: srv.stop()
        except Exception: pass
    ok = all(results); print(f"\n{sum(results)}/{len(results)} first-boot checks passed" + ("" if ok else f" - see {tmp / 'server.log'}")); return 0 if ok else 1

if __name__ == "__main__": sys.exit(main())
