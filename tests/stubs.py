"""Configurable Ollama *protocol* stub for tests (NOT a real model: it proves our request/response handling, never model quality)."""
import json, math, re, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

class OllamaStub:
    def __init__(self, reply=None, models=("stub", "nomic-embed-text:latest", "other-model")):
        self.reply = reply or (lambda msgs, model: "Hello world"); self.models = list(models); self.requests = []; self.pull_lines = [{"status": "pulling manifest"}, {"status": "downloading", "total": 100, "completed": 40}, {"status": "downloading", "total": 100, "completed": 100}, {"status": "success"}]; outer = self
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def _j(self, o, code=200): self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(o.encode())
            def do_GET(self): self._j(json.dumps({"models": [{"name": m} for m in outer.models]}))
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); outer.requests.append((self.path, body))
                if self.path == "/api/pull": return self._j("".join(json.dumps(x) + "\n" for x in outer.pull_lines))
                if self.path == "/api/embed": return self._j(json.dumps({"embeddings": [outer.embed(t) for t in body["input"]]}))
                text = outer.reply(body["messages"], body.get("model"))
                if not body.get("stream"): return self._j(json.dumps({"message": {"content": text}, "prompt_eval_count": 5, "eval_count": 7}))
                parts = [text[i:i + 8] for i in range(0, len(text), 8)] or [""]
                slow = "SLOWSTREAM" in str(body["messages"][-1].get("content"))       # marker used by UI tests to exercise Stop
                if not slow: return self._j("".join(json.dumps(x) + "\n" for x in [{"message": {"content": p}} for p in parts] + [{"done": True, "prompt_eval_count": 5, "eval_count": 7}]))
                import time
                self.send_response(200); self.send_header("Content-Type", "application/x-ndjson"); self.end_headers()
                try:
                    for p in parts: self.wfile.write((json.dumps({"message": {"content": p}}) + "\n").encode()); self.wfile.flush(); time.sleep(0.25)
                    self.wfile.write((json.dumps({"done": True, "prompt_eval_count": 5, "eval_count": 7}) + "\n").encode())
                except (BrokenPipeError, ConnectionResetError): pass
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
    @staticmethod
    def embed(t, dim=64):
        """Deterministic bag-of-words vector so retrieval tests can show real vector ranking."""
        v = [0.0] * dim
        for w in re.findall(r"[a-z0-9]+", t.lower()): v[hash_w(w) % dim] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0; return [x / n for x in v]
    def close(self): self.srv.shutdown()

def hash_w(w):  # stable across processes (Python's hash() is salted)
    h = 0
    for ch in w: h = (h * 131 + ord(ch)) % 1_000_003
    return h
