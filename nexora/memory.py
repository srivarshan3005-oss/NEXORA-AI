"""Per-user memory. PostgreSQL+pgvector: cosine search inside the database. Otherwise: JSON vectors + Python cosine.
Kinds: general | preference | project (project memories are only recalled in that project's context).
Search is `semantic` only when an embedding model produced the vectors; otherwise it is `lexical` (hashed words/trigrams) - always reported."""
import json
from . import embed
from .core import run, rows, now, has_pgvector, E

MIN = {"lexical": 0.2, "model": 0.4}   # relevance cut-offs; untuned defaults, override with NEXORA_MEMORY_MIN_SCORE
PUBLIC = "id,user_id,body,created,emb_model,kind,project_id"
KINDS = ("general", "preference", "project")

def _write_vec(mid, vec, model):
    if has_pgvector(): run("UPDATE memory SET embedding=CAST(? AS vector), emb_model=? WHERE id=?", (embed.lit(vec), model, mid))
    else: run("UPDATE memory SET embedding=?, emb_model=? WHERE id=?", (json.dumps(vec), model, mid))

def add(uid, body, kind="general", project_id=None):
    if kind not in KINDS: raise ValueError("kind must be one of " + ", ".join(KINDS))
    if kind == "project":
        if not project_id or not rows("SELECT 1 FROM projects WHERE id=? AND user_id=?", (project_id, uid)): raise LookupError("project not found")
    else: project_id = None
    mid = run("INSERT INTO memory(user_id,body,created,kind,project_id) VALUES(?,?,?,?,?)", (uid, body, now(), kind, project_id))
    (v,), model, _ = embed.embed([body]); _write_vec(mid, v, model); return get(uid, mid)
def get(uid, mid):
    r = rows(f"SELECT {PUBLIC} FROM memory WHERE id=? AND user_id=?", (mid, uid)); return _pub(r[0]) if r else None
def _pub(m): m = dict(m); m["kind"] = m.get("kind") or "general"; m["semantic"] = bool(m.get("emb_model") and str(m["emb_model"]).startswith("ollama:")); return m
def edit(uid, mid, body, kind=None, project_id=None):
    cur = get(uid, mid)
    if not cur: return None
    k = kind or cur["kind"]; pid = project_id if kind else cur["project_id"]
    if k not in KINDS: raise ValueError("kind must be one of " + ", ".join(KINDS))
    if k == "project":
        if not pid or not rows("SELECT 1 FROM projects WHERE id=? AND user_id=?", (pid, uid)): raise LookupError("project not found")
    else: pid = None
    run("UPDATE memory SET body=?,kind=?,project_id=? WHERE id=? AND user_id=?", (body, k, pid, mid, uid))
    (v,), model, _ = embed.embed([body]); _write_vec(mid, v, model); return get(uid, mid)
def delete(uid, mid): run("DELETE FROM memory WHERE id=? AND user_id=?", (mid, uid))
def list_all(uid, kind=None, project_id=None):
    q, a = f"SELECT {PUBLIC} FROM memory WHERE user_id=?", [uid]
    if kind: q += " AND kind=?"; a.append(kind)
    if project_id: q += " AND project_id=?"; a.append(project_id)
    return [_pub(x) for x in rows(q + " ORDER BY id DESC", a)]

def reindex(uid, only_stale_for=None, cap=None, dim=None):
    """Re-embed memories. With only_stale_for: rows embedded by another model, never embedded, or (when dim is given) stored with a different
    vector dimension - a same-named model can change dimension, and mixed dimensions cannot be compared."""
    q = "SELECT id,body FROM memory WHERE user_id=?"; a = [uid]
    if only_stale_for:
        q += " AND (emb_model IS NULL OR emb_model<>?"; a.append(only_stale_for)
        if dim and has_pgvector(): q += " OR vector_dims(embedding)<>?"; a.append(dim)
        q += ")"
    r = rows(q + " ORDER BY id" + (f" LIMIT {int(cap)}" if cap else ""), a)
    if only_stale_for and dim and not has_pgvector():      # JSON vectors: compare stored length in Python
        bad = {x["id"] for x in rows("SELECT id,embedding FROM memory WHERE user_id=? AND embedding IS NOT NULL AND emb_model=?", (uid, only_stale_for)) if len(json.loads(x["embedding"])) != dim}
        have = {x["id"] for x in r}; r += [x for x in rows("SELECT id,body FROM memory WHERE user_id=?", (uid,)) if x["id"] in bad and x["id"] not in have]
    if not r: return 0, only_stale_for
    vs, model, _ = embed.embed([x["body"] for x in r])
    for x, v in zip(r, vs): _write_vec(x["id"], v, model)
    return len(r), model

def status(uid):
    _, model, kind = embed.embed(["status"]); mem = list_all(uid)
    stale = rows("SELECT COUNT(*) n FROM memory WHERE user_id=? AND (emb_model IS NULL OR emb_model<>?)", (uid, model))[0]["n"]
    by = {k: sum(1 for m in mem if m["kind"] == k) for k in KINDS}
    backend = "pgvector (cosine distance computed inside PostgreSQL)" if has_pgvector() else "Python cosine similarity over JSON-stored vectors (SQLite / PostgreSQL without pgvector)"
    return {"embedding_model": model, "kind": kind, "semantic": kind == "model", "pgvector": has_pgvector(), "total": len(mem), "stale": stale, "by_kind": by, "search_backend": backend,
            "search_mode": "semantic (embedding model)" if kind == "model" else "lexical fallback (hashed words; cannot match synonyms) - install/pull the embedding model for semantic search",
            "note": None if kind == "model" else "No embedding model is reachable, so memory search is lexical, not semantic."}

def recall(uid, q, k=3, project_id=None):
    if not q.strip(): return []
    (qv,), model, kind = embed.embed([q])
    reindex(uid, only_stale_for=model, cap=200, dim=len(qv))  # keep every row comparable with the current embedding provider
    thr = float(E("NEXORA_MEMORY_MIN_SCORE") or MIN[kind])
    scope = "(kind<>'project' OR project_id=?)"
    if has_pgvector():
        r = rows(f"SELECT id,body,kind,project_id,1 - (embedding <=> CAST(? AS vector)) AS score FROM memory WHERE user_id=? AND emb_model=? AND {scope} "
                 "ORDER BY embedding <=> CAST(? AS vector) LIMIT ?", (embed.lit(qv), uid, model, project_id, embed.lit(qv), k))
    else:
        r = sorted(({"id": x["id"], "body": x["body"], "kind": x["kind"], "project_id": x["project_id"], "score": embed.cos(qv, json.loads(x["embedding"]))}
                    for x in rows(f"SELECT id,body,kind,project_id,embedding FROM memory WHERE user_id=? AND emb_model=? AND embedding IS NOT NULL AND {scope}", (uid, model, project_id))),
                   key=lambda x: -x["score"])[:k]
    return [dict(x, score=round(float(x["score"]), 3), mode="semantic" if kind == "model" else "lexical") for x in r if x["score"] >= thr]

def preferences(uid, limit=10):
    return [x["body"] for x in rows("SELECT body FROM memory WHERE user_id=? AND kind='preference' ORDER BY id DESC LIMIT ?", (uid, limit))]

def get_setting(uid, key, default):
    r = rows("SELECT value FROM user_settings WHERE user_id=? AND key=?", (uid, key)); return r[0]["value"] if r else default
def set_setting(uid, key, value):
    run("INSERT INTO user_settings(user_id,key,value) VALUES(?,?,?) ON CONFLICT(user_id,key) DO UPDATE SET value=excluded.value", (uid, key, value))
def enabled(uid): return get_setting(uid, "memory_enabled", "true") == "true"

STYLES = {"concise": "Keep answers short and direct.", "balanced": "", "detailed": "Give thorough, well-structured answers with reasoning."}
def style_prompt(uid):
    parts = []; s = get_setting(uid, "response_style", "balanced")
    if STYLES.get(s): parts.append(STYLES[s])
    lang = get_setting(uid, "language", "")
    if lang: parts.append(f"Reply in {lang} unless asked otherwise.")
    ci = get_setting(uid, "custom_instructions", "")
    if ci: parts.append("User's standing instructions (follow unless unsafe): " + ci)
    return " ".join(parts)
