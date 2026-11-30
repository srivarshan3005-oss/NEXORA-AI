"""Shared, honest model access for studios. Never fabricates: if no real language model answers, LLMUnavailable is raised."""
import json, re
from . import gateway
from .core import run, now

class LLMUnavailable(Exception): pass

def ask(uid, messages, provider=None, model=None, timeout=180, record=True):
    from .memory import get_setting
    model = model or get_setting(uid, "chat_model", "") or None
    try: g = gateway.generate(messages, provider, timeout=timeout, model=model)
    except gateway.ProviderError as e: raise LLMUnavailable(str(e))
    if g["provider"] in ("builtin", "none") or not str(g.get("text", "")).strip():
        raise LLMUnavailable("No language model is connected (install Ollama and pull a model, or configure Provider Settings). No answer was fabricated.")
    if record:
        run("INSERT INTO usage(provider,model,prompt_tokens,completion_tokens,created,user_id) VALUES(?,?,?,?,?,?)",
            (g["provider"], g["model"], int(g.get("prompt_tokens") or 0), int(g.get("completion_tokens") or 0), now(), uid))
    return g

def extract_json(text):
    """Tolerant JSON object extraction from model output (code fences / leading prose). Raises ValueError if none is valid."""
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    try:
        v = json.loads(t)
        if isinstance(v, (dict, list)): return v
    except ValueError: pass
    a, b = t.find("{"), t.rfind("}")
    if a >= 0 and b > a:
        try: return json.loads(t[a:b + 1])
        except ValueError: pass
    raise ValueError("model output was not valid JSON")
