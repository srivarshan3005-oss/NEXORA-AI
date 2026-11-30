#!/usr/bin/env python3
"""Run the frontend integration tests against a REAL backend.

Starts (1) an Ollama *protocol stub* (a tiny local HTTP server speaking Ollama's API - NOT a language model) and (2) the real NEXORA backend (uvicorn) with a
disposable database and workspace, then runs `npm test` (vitest + jsdom rendering the real React app). Everything is torn down afterwards.
Needs: Python deps, Node/npm and `npm ci` already done in ./frontend. Works on Windows, macOS and Linux."""
import json, os, shutil, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from stubs import OllamaStub

BUILD_PLAN = {"name": "Calc", "summary": "Tiny calculator library", "requirements": ["add", "subtract"], "files": [{"path": "calc.py", "purpose": "operations"}, {"path": "test_calc.py", "purpose": "unit tests"}]}
BUILD_FILES = {"calc.py": "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n",
               "test_calc.py": "import unittest\nfrom calc import add, sub\n\n\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n\n    def test_sub(self):\n        self.assertEqual(sub(5, 3), 2)\n"}
def reply(msgs, model):
    last = str(msgs[-1]["content"])
    if "Turn the goal into a small, buildable plan" in str(msgs[0]["content"]): return json.dumps(BUILD_PLAN)      # scripted answers for the autonomous-build UI test (protocol stub, not a model)
    if "Write ONLY these files now" in last: return "".join(f"=== FILE: {p} ===\n{t}=== END FILE ===\n" for p, t in BUILD_FILES.items() if p in last.split("Write ONLY these files now, in full:")[1].split("\n")[0])
    if "PROPOSEFILE" in last: return "Here is a helper.\n=== FILE: util.py ===\nX = 1\n=== END FILE ===\n=== FILE: ../escape.py ===\nevil = True\n=== END FILE ==="
    if "GENWEBSITE" in last: return '```json\n{"name": "Bakery", "files": {"index.html": "<!doctype html><html lang=\\"en\\"><head><meta charset=\\"utf-8\\"><title>Bakery</title><link rel=\\"stylesheet\\" href=\\"styles.css\\"></head><body><h1>Fresh bread daily</h1></body></html>", "styles.css": "h1{color:#a50}"}}\n```'
    if "GENEVIL" in last: return '{"name": "Evil", "files": {"index.html": "<script src=\\"https://evil.example/x.js\\"></script>"}}'
    if "FILE TO REWRITE" in last and "pink" in last: return "body{background:#fee}"
    if "SOURCES:" in last: return "The answer is in the document [S1]."
    if "ROLES:" in last: return '["planning"]'
    if "SLOWSTREAM" in last: return "slow " * 40
    if "FIELDS:" in last: return '{"fields": {}, "evidence": {}}'
    if "COMPUTED PROFILE" in last: return "Data analysis text from the stub."
    if last.startswith("Reply with the single word"): return "ready"
    return "Hello **world**\n\n```python\nprint(1)\n```\n"

def free_port():
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); return s.getsockname()[1]

def main(extra):
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm: print("npm not found"); return 2
    if not (ROOT / "frontend" / "node_modules").is_dir(): print("run `npm ci` in ./frontend first"); return 2
    subprocess.run([sys.executable, str(ROOT / "scripts" / "make_ui_fixtures.py")], cwd=ROOT, check=True, capture_output=True)   # report fixture from the real evidence engine
    stub = OllamaStub(reply); tmp = tempfile.mkdtemp(prefix="nexora-ui-"); port = free_port()
    env = {**os.environ, "NEXORA_DB": str(Path(tmp) / "ui.db"), "NEXORA_WORKSPACE": str(Path(tmp) / "ws"), "NEXORA_BACKUP_DIR": str(Path(tmp) / "bk"), "OLLAMA_URL": stub.url, "OLLAMA_MODEL": "stub",
           "NEXORA_RATE_LIMIT": "100000", "NEXORA_HEAVY_RATE_LIMIT": "100000", "NEXORA_AUTH_RATE_LIMIT": "100000"}
    env.pop("NEXORA_DATABASE_URL", None)
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "nexora.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"], cwd=ROOT, env=env)
    try:
        for _ in range(100):
            try: urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1); break
            except Exception: time.sleep(.2)
        else: print("backend did not start"); return 3
        r = subprocess.run([npm, "test", "--silent", "--", *extra], cwd=ROOT / "frontend", env={**os.environ, "NEXORA_BASE_URL": f"http://127.0.0.1:{port}"})
        return r.returncode
    finally:
        srv.terminate()
        try: srv.wait(10)
        except subprocess.TimeoutExpired: srv.kill()
        stub.close(); shutil.rmtree(tmp, ignore_errors=True)

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
