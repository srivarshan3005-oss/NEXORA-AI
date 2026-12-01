"""External (cloud) AI provider: opt-in default, true streaming, clear failures, and key protection.
A local mock OpenAI-compatible server stands in for a real provider. This proves NEXORA's request/response handling; it says nothing about any real provider's
quality, free-tier limits or availability."""
import json, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pytest
from test_app import c, A, B
from nexora import gateway

KEY = "sk-test-SECRET-1234567890"


class MockProvider:
    def __init__(self, tokens=("Hello", " from", " the", " cloud"), status=200):
        self.tokens, self.status, self.requests = list(tokens), status, []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append((self.path, self.headers.get("Authorization"), body))
                if self.headers.get("Authorization") != "Bearer " + KEY or outer.status != 200:
                    code = 401 if self.headers.get("Authorization") != "Bearer " + KEY else outer.status
                    self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers()
                    self.wfile.write(json.dumps({"error": {"message": "invalid api key" if code == 401 else "rate limited"}}).encode()); return
                if body.get("stream"):
                    self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
                    for t in outer.tokens:
                        self.wfile.write(("data: " + json.dumps({"choices": [{"delta": {"content": t}}]}) + "\n\n").encode()); self.wfile.flush()
                    self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}]}).encode() + b"\n\ndata: [DONE]\n\n")
                else:
                    self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
                    self.wfile.write(json.dumps({"choices": [{"message": {"content": "".join(outer.tokens)}}], "usage": {"prompt_tokens": 3, "completion_tokens": 4}}).encode())
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}/v1"

    def close(self): self.srv.shutdown()


@pytest.fixture
def mock():
    m = MockProvider(); yield m; m.close()


def configure(monkeypatch, url, key=KEY, enabled="true", model="mock-model", default=None):
    monkeypatch.setenv("NEXORA_ENABLE_EXTERNAL", enabled); monkeypatch.setenv("NEXORA_EXTERNAL_URL", url)
    monkeypatch.setenv("NEXORA_EXTERNAL_KEY", key); monkeypatch.setenv("NEXORA_EXTERNAL_MODEL", model)
    if default: monkeypatch.setenv("NEXORA_DEFAULT_PROVIDER", default)
    else: monkeypatch.delenv("NEXORA_DEFAULT_PROVIDER", raising=False)


MSGS = [{"role": "user", "content": "say hi"}]


# ---------------------------------------------------------------- failures are explicit, never silent success
@pytest.mark.parametrize("enabled,url,key,model", [("false", "http://x/v1", "k", "m"), ("true", "", "k", "m"), ("true", "http://x/v1", "", "m"), ("true", "http://x/v1", "k", "")])
def test_incomplete_configuration_raises_a_clear_error_for_generate_and_stream(monkeypatch, enabled, url, key, model):
    configure(monkeypatch, url, key=key, enabled=enabled, model=model)
    assert gateway.external_ready() is False
    with pytest.raises(gateway.ProviderError, match="external provider is disabled"): gateway.generate(MSGS, "external")
    with pytest.raises(gateway.ProviderError, match="external provider is disabled"): list(gateway.stream(MSGS, "external"))


def test_default_external_without_credentials_never_pretends_a_model_answered(monkeypatch):
    configure(monkeypatch, "", key="", enabled="false", default="external")
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9")
    r = gateway.generate(MSGS, None)
    assert r["provider"] == "builtin" and "No language model is connected" in r["text"]      # the honest built-in notice, not a fake AI reply
    done = [e for e in gateway.stream(MSGS, None) if e.get("done")]; assert done and done[0]["provider"] == "builtin"


def test_provider_http_errors_are_reported_without_leaking_the_key(monkeypatch, mock):
    configure(monkeypatch, mock.url, key="sk-WRONG-KEY-9999")
    with pytest.raises(gateway.ProviderError) as e: gateway.generate(MSGS, "external")
    assert "401" in str(e.value) and "sk-WRONG-KEY-9999" not in str(e.value)
    with pytest.raises(gateway.ProviderError) as e2: list(gateway.stream(MSGS, "external"))
    assert "401" in str(e2.value) and "invalid api key" in str(e2.value) and "sk-WRONG-KEY-9999" not in str(e2.value)
    configure(monkeypatch, mock.url); mock.status = 429          # correct key but the provider is rate limiting (typical on free tiers)
    with pytest.raises(gateway.ProviderError, match="429"): list(gateway.stream(MSGS, "external"))


def test_unreachable_provider_is_a_provider_error(monkeypatch):
    configure(monkeypatch, "http://127.0.0.1:9/v1")
    with pytest.raises(gateway.ProviderError, match="external failed"): list(gateway.stream(MSGS, "external"))
    with pytest.raises(gateway.ProviderError): gateway.generate(MSGS, "external")


# ---------------------------------------------------------------- real streaming
def test_external_streaming_yields_tokens_incrementally_then_a_done_event(monkeypatch, mock):
    configure(monkeypatch, mock.url)
    ev = list(gateway.stream(MSGS, "external"))
    toks = [e["t"] for e in ev if "t" in e]; done = ev[-1]
    assert toks == ["Hello", " from", " the", " cloud"] and len(toks) > 1           # several chunks, not one blob at the end
    assert done["done"] is True and done["provider"] == "external" and done["model"] == "mock-model" and done["completion_tokens"] > 0
    path, auth, body = mock.requests[-1]
    assert path == "/v1/chat/completions" and auth == "Bearer " + KEY and body["stream"] is True and body["model"] == "mock-model"


def test_external_non_streaming_generate(monkeypatch, mock):
    configure(monkeypatch, mock.url)
    r = gateway.generate(MSGS, "external"); assert r["text"] == "Hello from the cloud" and r["provider"] == "external"


# ---------------------------------------------------------------- opt-in default
def test_default_provider_is_opt_in_and_only_applies_to_auto(monkeypatch, mock):
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9")
    configure(monkeypatch, mock.url)                                         # configured but NOT opted in: auto never selects the cloud provider
    assert gateway.generate(MSGS, None)["provider"] == "builtin" and gateway.generate(MSGS, "auto")["provider"] == "builtin"
    configure(monkeypatch, mock.url, default="external")                     # explicit operator opt-in
    assert gateway.generate(MSGS, None)["provider"] == "external" and gateway.generate(MSGS, "auto")["provider"] == "external"
    assert [e for e in gateway.stream(MSGS, None) if e.get("done")][0]["provider"] == "external"
    with pytest.raises(gateway.ProviderError): gateway.generate(MSGS, "ollama")   # an explicit choice still wins over the default (Ollama is unreachable here)


# ---------------------------------------------------------------- through the real HTTP API
def sse(r): return [json.loads(x[6:]) for x in r.text.split("\n\n") if x.startswith("data: ")]


def test_chat_stream_endpoint_uses_the_cloud_provider_when_opted_in(monkeypatch, mock):
    configure(monkeypatch, mock.url, default="external")
    cid = c.post("/api/conversations", json={}, headers=A).json()["id"]
    r = c.post(f"/api/conversations/{cid}/stream", json={"content": "tell me something"}, headers=A); assert r.status_code == 200, r.text
    ev = sse(r); text = "".join(e["t"] for e in ev if e.get("type") == "token")
    assert "Hello from the cloud" in text
    msgs = c.get(f"/api/conversations/{cid}", headers=A).json()["messages"]; last = [m for m in msgs if m["role"] == "assistant"][-1]
    assert last["provider"] == "external" and "Hello from the cloud" in last["content"]


def test_chat_with_broken_credentials_does_not_record_a_fake_ai_answer(monkeypatch, mock):
    configure(monkeypatch, mock.url, key="sk-wrong-credential-0000", default="external")
    cid = c.post("/api/conversations", json={}, headers=A).json()["id"]
    r = c.post(f"/api/conversations/{cid}/stream", json={"content": "tell me something"}, headers=A)
    body = r.text
    assert "Hello from the cloud" not in body and "sk-wrong-credential-0000" not in body
    final = [e for e in sse(r) if e.get("type") == "final"][0]
    assert final["status"] == "failed" and "HTTP 401" in final["content"]          # the user is told it failed, and why
    msgs = c.get(f"/api/conversations/{cid}", headers=A).json()["messages"]
    assert not any(m["role"] == "assistant" and "Hello from the cloud" in m["content"] for m in msgs)


def test_the_provider_key_is_never_returned_by_any_api(monkeypatch, mock):
    configure(monkeypatch, mock.url, default="external")
    for path in ("/api/providers", "/api/providers/settings", "/api/deployment", "/api/diagnostics"):
        r = c.get(path, headers=A)
        if r.status_code == 200: assert KEY not in r.text and "SECRET-1234567890" not in r.text, path
    # a key saved through the admin settings API is stored encrypted and only a short hint comes back
    r = c.put("/api/providers/settings", json={"external_key": "sk-saved-via-api-ABCDEFGH"}, headers=A); assert r.status_code == 200, r.text
    assert "sk-saved-via-api-ABCDEFGH" not in r.text and "sk-saved-via-api-ABCDEFGH" not in c.get("/api/providers/settings", headers=A).text
    from nexora import core
    stored = core.rows("SELECT value FROM app_settings WHERE key='external_key'")
    assert stored and "sk-saved-via-api-ABCDEFGH" not in stored[0]["value"]
    c.delete("/api/providers/external-key", headers=A)


def test_only_administrators_see_any_part_of_the_shared_provider_key(monkeypatch, mock):
    configure(monkeypatch, mock.url)
    admin = c.get("/api/providers/settings", headers=A).json(); user = c.get("/api/providers/settings", headers=B)
    assert admin["can_edit_server"] is True and admin["external"]["key_hint"].endswith(KEY[-4:])
    assert user.status_code == 200 and user.json()["can_edit_server"] is False
    assert KEY[-4:] not in user.text and user.json()["external"]["key_hint"] == "set"
    assert c.put("/api/providers/settings", json={"external_key": "x" * 20}, headers=B).status_code == 403     # and a normal user cannot change it
