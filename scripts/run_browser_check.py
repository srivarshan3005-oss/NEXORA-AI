#!/usr/bin/env python3
"""Real-browser check: starts a disposable backend (+ Ollama PROTOCOL stub, not a model) and runs scripts/browser_check.mjs in Chrome/Edge/Chromium against it.
Needs: the built web app (frontend/dist), Node, `npm i --no-save puppeteer-core` in ./frontend, and a browser (set CHROME_PATH or install Chrome/Edge). Works on Windows, macOS and Linux.
Usage: python scripts/run_browser_check.py [--shots DIR]"""
import os, shutil, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT / "tests")); sys.path.insert(0, str(ROOT / "scripts"))
from stubs import OllamaStub
from run_ui_integration import free_port

def main(extra):
    node = shutil.which("node")
    if not node: print("node not found"); return 2
    if not (ROOT / "frontend" / "dist" / "index.html").is_file(): print("build the web app first: (cd frontend && npm ci && npm run build)"); return 2
    stub = OllamaStub(lambda msgs, model: "Hello **world**\n"); tmp = tempfile.mkdtemp(prefix="nexora-browser-"); port = free_port()
    env = {**os.environ, "NEXORA_DB": str(Path(tmp) / "b.db"), "NEXORA_WORKSPACE": str(Path(tmp) / "ws"), "NEXORA_BACKUP_DIR": str(Path(tmp) / "bk"), "OLLAMA_URL": stub.url, "OLLAMA_MODEL": "stub",
           "NEXORA_RATE_LIMIT": "100000", "NEXORA_HEAVY_RATE_LIMIT": "100000", "NEXORA_AUTH_RATE_LIMIT": "100000"}
    env.pop("NEXORA_DATABASE_URL", None)
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "nexora.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"], cwd=ROOT, env=env)
    try:
        for _ in range(100):
            try: urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1); break
            except Exception: time.sleep(.2)
        else: print("backend did not start"); return 3
        return subprocess.run([node, str(ROOT / "scripts" / "browser_check.mjs"), f"http://127.0.0.1:{port}", *extra], cwd=ROOT).returncode
    finally:
        srv.terminate()
        try: srv.wait(10)
        except subprocess.TimeoutExpired: srv.kill()
        stub.close(); shutil.rmtree(tmp, ignore_errors=True)

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
