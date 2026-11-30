"""Embeddings. Ollama embedding model when available (semantic); otherwise a deterministic hashed bag-of-words/trigram vector, which is LEXICAL
similarity only (it cannot match synonyms). The kind is always reported."""
import hashlib, math, re
import httpx
from . import gateway
from .core import cfg

DIM = 256
STOP = set("a an the is are was were be to of in on at for and or but if it its this that these those i me my we our you your "
           "what which who how why when where do does did can could should would will with as by from about".split())

def hash_vec(t):
    v = [0.0] * DIM
    for w in re.findall(r"[a-z0-9]+", t.lower()):
        if w in STOP: continue
        for suf in ("ing", "ed", "es", "s"):
            if len(w) > len(suf) + 2 and w.endswith(suf): w = w[:-len(suf)]; break
        p = f"^{w}$"
        for f, wt in [("w:" + w, 1.0)] + [("c:" + p[i:i + 3], 0.3) for i in range(len(p) - 2)]:
            h = int(hashlib.md5(f.encode()).hexdigest(), 16); v[h % DIM] += wt if (h >> 64) & 1 else -wt
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]

def embed(texts):
    """-> (vectors, model_id, kind) with kind in {'model','lexical'}."""
    c = cfg(); m = gateway.ollama_models(); want = c["embed_model"].split(":")[0]
    if m is not None and any(x.split(":")[0] == want for x in m):
        try:
            r = httpx.post(c["ollama_url"] + "/api/embed", json={"model": c["embed_model"], "input": texts}, timeout=60)
            r.raise_for_status(); vs = r.json()["embeddings"]
            if len(vs) == len(texts): return vs, "ollama:" + c["embed_model"], "model"
        except Exception: pass
    return [hash_vec(t) for t in texts], f"hash-{DIM}", "lexical"

def cos(a, b):
    d = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / d if d else 0.0
def lit(v): return "[" + ",".join(f"{x:.6f}" for x in v) + "]"
