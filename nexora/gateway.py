"""Cost-aware model gateway: local Ollama first; external only when explicitly enabled AND requested."""
import json, os, re, time, httpx
from .core import cfg

class ProviderError(Exception): pass
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,99}$")
def valid_model(m):
    if m and not MODEL_RE.match(m): raise ProviderError("invalid model name")
    return m or None
def _est(t): return max(1, len(t) // 4)

def ollama_models():
    try:
        r = httpx.get(cfg()["ollama_url"] + "/api/tags", timeout=1.5)
        return [m["name"] for m in r.json().get("models", [])] if r.status_code == 200 else None
    except Exception: return None

def _ollama(msgs, timeout=180, model=None):
    c = cfg(); model = valid_model(model) or c["ollama_model"]
    try:
        r = httpx.post(c["ollama_url"] + "/api/chat", timeout=timeout,
                       json={"model": model, "messages": msgs, "stream": False})
        r.raise_for_status(); d = r.json()
        return d["message"]["content"], model, d.get("prompt_eval_count") or 0, d.get("eval_count") or 0
    except Exception as e: raise ProviderError(f"ollama failed: {e}")

def _external(msgs, timeout=120):
    c = cfg()
    if not (c["ext_enabled"] and c["ext_key"] and c["ext_url"] and c["ext_model"]):
        raise ProviderError("external provider is disabled (needs NEXORA_ENABLE_EXTERNAL=true, URL, KEY, MODEL)")
    try:
        r = httpx.post(c["ext_url"].rstrip("/") + "/chat/completions", timeout=timeout,
                       headers={"Authorization": "Bearer " + c["ext_key"]},
                       json={"model": c["ext_model"], "messages": msgs})
        r.raise_for_status(); d = r.json(); u = d.get("usage", {})
        return d["choices"][0]["message"]["content"], c["ext_model"], u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
    except Exception as e: raise ProviderError(f"external failed: {e}")

def external_ready():
    c = cfg(); return bool(c["ext_enabled"] and c["ext_key"] and c["ext_url"] and c["ext_model"])

def _resolve(preferred):
    """An explicit choice always wins. For 'auto' the operator may opt in to the cloud provider with NEXORA_DEFAULT_PROVIDER=external (hosted servers cannot
    reach a laptop's Ollama). That only applies when the external provider is fully configured and enabled; otherwise behaviour is unchanged (Ollama if reachable,
    else the honest built-in notice). Nothing ever falls back to external on its own."""
    if preferred in (None, "", "auto") and os.environ.get("NEXORA_DEFAULT_PROVIDER", "auto").strip().lower() == "external" and external_ready(): return "external"
    return preferred

def _external_stream(msgs, timeout=120):
    """True token streaming from an OpenAI-compatible /chat/completions endpoint (server-sent events). Token counts are estimates when the provider sends none."""
    c = cfg()
    if not external_ready(): raise ProviderError("external provider is disabled (needs NEXORA_ENABLE_EXTERNAL=true, URL, KEY, MODEL)")
    out = []
    try:
        with httpx.stream("POST", c["ext_url"].rstrip("/") + "/chat/completions", timeout=httpx.Timeout(timeout, connect=10),
                          headers={"Authorization": "Bearer " + c["ext_key"]}, json={"model": c["ext_model"], "messages": msgs, "stream": True}) as r:
            if r.status_code >= 400:
                r.read(); raise ProviderError(f"external failed: HTTP {r.status_code} {r.text[:200]}")
            for line in r.iter_lines():
                if not line.startswith("data:"): continue
                data = line[5:].strip()
                if data == "[DONE]": break
                for ch in json.loads(data).get("choices") or []:
                    t = (ch.get("delta") or {}).get("content")
                    if t: out.append(t); yield {"t": t}
    except (httpx.HTTPError, ValueError) as e: raise ProviderError(f"external failed: {type(e).__name__}: {str(e)[:200]}")
    yield {"done": True, "provider": "external", "model": c["ext_model"], "prompt_tokens": _est(" ".join(m["content"] for m in msgs)), "completion_tokens": _est("".join(out))}

def _builtin(msgs):
    t = ("No language model is connected, so I cannot write free-form answers. Built-in tools still work: "
         "'calc 12*(3+4)', 'note: buy milk', 'list notes', 'what time is it', 'list files', "
         "'read file a.txt', 'write file a.txt: hello'. For chat, install Ollama (free), run "
         "`ollama pull llama3.2`, and reload.")
    return t, "none", _est(msgs[-1]["content"]), _est(t)

def generate(msgs, preferred=None, timeout=None, model=None):
    """Returns dict(text, provider, model, prompt_tokens, completion_tokens). Never falls back to external."""
    preferred = _resolve(preferred)
    if preferred == "external": fn, name = _external, "external"
    elif preferred == "builtin": fn, name = _builtin, "builtin"
    elif preferred == "ollama" or (preferred in (None, "", "auto") and ollama_models() is not None):
        fn, name = _ollama, "ollama"
    else: fn, name = _builtin, "builtin"
    if name == "ollama": text, model, p, c = fn(msgs, timeout or 180, model)
    elif name == "external": text, model, p, c = fn(msgs, timeout or 120)
    else: text, model, p, c = fn(msgs)
    return dict(text=text, provider=name, model=model, prompt_tokens=p, completion_tokens=c)

def status():
    c = cfg(); m = ollama_models()
    return [dict(name="ollama", available=m is not None, models=m or [], configured_model=c["ollama_model"], cost="free/local"),
            dict(name="builtin", available=True, note="tools only, not a language model", cost="free"),
            dict(name="external", available=external_ready(), enabled=bool(c["ext_enabled"]),
                 key_configured=bool(c["ext_key"]), url=c["ext_url"], model=c["ext_model"],
                 note="optional, off by default, never used automatically", cost="may be paid")]

def test_connection():
    """Reach the configured Ollama endpoint. Never raises; returns a structured, honest result."""
    c = cfg(); t = time.monotonic()
    try:
        r = httpx.get(c["ollama_url"] + "/api/tags", timeout=4); r.raise_for_status()
        names = [m["name"] for m in r.json().get("models", [])]
        return {"ok": True, "url": c["ollama_url"], "latency_ms": int((time.monotonic() - t) * 1000), "models": names,
                "chat_model_installed": c["ollama_model"] in names or any(n.split(":")[0] == c["ollama_model"].split(":")[0] for n in names),
                "embed_model_installed": any(n.split(":")[0] == c["embed_model"].split(":")[0] for n in names)}
    except Exception as e:
        return {"ok": False, "url": c["ollama_url"], "error": f"{type(e).__name__}: {str(e)[:200]}"}

def test_generation(preferred="ollama", model=None):
    """Run one tiny real generation. ok is True only if a language model actually answered."""
    t = time.monotonic()
    try:
        g = generate([{"role": "user", "content": "Reply with the single word: ready"}], preferred, timeout=60, model=model)
        real = g["provider"] in ("ollama", "external") and bool(g["text"].strip())
        return {"ok": real, "provider": g["provider"], "model": g["model"], "latency_ms": int((time.monotonic() - t) * 1000),
                "sample": g["text"][:200] if real else "", "error": None if real else "no language model answered"}
    except ProviderError as e:
        return {"ok": False, "provider": preferred, "model": model, "error": str(e)[:300]}

def stream(msgs, preferred=None, model=None):
    """Yields {"t": token} events then one {"done": True, provider, model, prompt_tokens, completion_tokens}."""
    c = cfg(); model = valid_model(model) or c["ollama_model"]; preferred = _resolve(preferred)
    if preferred == "external":
        yield from _external_stream(msgs); return
    if preferred == "ollama" or (preferred in (None, "", "auto") and ollama_models() is not None):
        try:
            with httpx.stream("POST", c["ollama_url"] + "/api/chat", timeout=httpx.Timeout(180, connect=5),
                              json={"model": model, "messages": msgs, "stream": True}) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line: continue
                    d = json.loads(line); t = d.get("message", {}).get("content", "")
                    if t: yield {"t": t}
                    if d.get("done"):
                        yield {"done": True, "provider": "ollama", "model": model,
                               "prompt_tokens": d.get("prompt_eval_count") or 0, "completion_tokens": d.get("eval_count") or 0}
                        return
        except (httpx.HTTPError, ValueError) as e: raise ProviderError(f"ollama failed: {e}")
        return
    g = generate(msgs, preferred)
    yield {"t": g["text"]}
    yield {"done": True, **{k: g[k] for k in ("provider", "model", "prompt_tokens", "completion_tokens")}}
