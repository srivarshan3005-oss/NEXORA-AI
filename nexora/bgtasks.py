"""Background tasks: persistent, leased, recoverable work with start / pause / resume / cancel / retry / schedule, progress and logs.

Coordination model (honest): every state transition is an atomic compare-and-set in the database, and a running task holds a short lease that a heartbeat
thread renews. If a process dies, the lease expires and any live worker process re-queues the task (<= LEASE seconds later), so execution is
AT-LEAST-ONCE: handlers must be idempotent/resumable (ours checkpoint their progress). Several worker processes on ONE database coordinate through these
leases; this is not a distributed scheduler - there is no cross-host clock synchronisation (leases use wall-clock time) and no exactly-once guarantee.
Pause and cancel are cooperative: they take effect at the handler's next checkpoint, and only handlers declared `pausable` can pause."""
from __future__ import annotations
import hashlib, json, os, threading, time, uuid
from concurrent.futures import ThreadPoolExecutor
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from . import auth, deploy
from .auth import user
from .core import now, rows, run, run_count

router = APIRouter(prefix="/api/background", tags=["background"])
LEASE = int(os.environ.get("NEXORA_TASK_LEASE", "45")); HEARTBEAT = max(1.0, LEASE / 4); MAX_LOGS = 500
OWNER = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
ACTIVE = ("queued", "running", "paused", "pausing", "cancelling"); TERMINAL = ("completed", "failed", "cancelled")

class Cancelled(Exception): pass
class Paused(Exception): pass
class Failed(Exception):
    """Permanent failure: no automatic retry (the work itself is invalid, not transiently unavailable). May carry a result so the user can inspect what was done."""
    def __init__(self, msg, result=None): super().__init__(msg); self.result = result
HANDLERS: dict[str, dict] = {}
def register(kind, fn, *, title, admin_only=False, pausable=False, schedulable=False, dedupe=False, params=None, validate=None):
    """`validate(uid, params) -> params` runs inside create() for EVERY creation path (API, tool registry, schedules): it may normalise the parameters or raise HTTPException."""
    HANDLERS[kind] = dict(fn=fn, title=title, admin_only=admin_only, pausable=pausable, schedulable=schedulable, dedupe=dedupe, params=params or {}, validate=validate)

class Ctx:
    def __init__(self, t): self.id = t["id"]; self.uid = t["user_id"]; self.params = json.loads(t["params"] or "{}"); self.checkpoint = self.params.pop("_checkpoint", {}); self.kind = t["kind"]; self._pausable = HANDLERS[t["kind"]]["pausable"]; self._t = 0.0
    def log(self, msg, level="info"):
        run("INSERT INTO bg_task_logs(task_id,user_id,level,message,created) VALUES(?,?,?,?,?)", (self.id, self.uid, level, str(msg)[:500], now()))
        for o in rows("SELECT id FROM bg_task_logs WHERE task_id=? ORDER BY id DESC", (self.id,))[MAX_LOGS:]: run("DELETE FROM bg_task_logs WHERE id=?", (o["id"],))
    def progress(self, pct): run("UPDATE bg_tasks SET progress=?,updated=? WHERE id=?", (max(0, min(100, int(pct))), now(), self.id))
    def save(self, checkpoint):
        p = json.loads(rows("SELECT params FROM bg_tasks WHERE id=?", (self.id,))[0]["params"] or "{}"); p["_checkpoint"] = checkpoint; run("UPDATE bg_tasks SET params=? WHERE id=?", (json.dumps(p), self.id)); self.checkpoint = checkpoint
    def check(self):
        """Call regularly: raises Cancelled / Paused when the user asked for it."""
        st = rows("SELECT status FROM bg_tasks WHERE id=?", (self.id,))[0]["status"]
        if st == "cancelling": raise Cancelled()
        if st == "pausing" and self._pausable: raise Paused()

def _log(tid, uid, msg, level="info"): run("INSERT INTO bg_task_logs(task_id,user_id,level,message,created) VALUES(?,?,?,?,?)", (tid, uid, level, msg[:500], now()))

# ------------------------------------------------------------------ execution
_pool = None; _loop = None; _stop = threading.Event(); _running: dict[int, threading.Thread] = {}; _lock = threading.Lock()
def _get_pool():
    global _pool
    if _pool is None: _pool = ThreadPoolExecutor(max_workers=int(os.environ.get("NEXORA_TASK_WORKERS", "3")), thread_name_prefix="nexora-task")
    return _pool

def _heartbeat(tid, stop):
    while not stop.wait(HEARTBEAT): run_count("UPDATE bg_tasks SET lease_expires=? WHERE id=? AND lease_owner=? AND status IN ('running','pausing','cancelling')", (time.time() + LEASE, tid, OWNER))

def _execute(t):
    tid, uid, h = t["id"], t["user_id"], HANDLERS.get(t["kind"]); stop = threading.Event(); threading.Thread(target=_heartbeat, args=(tid, stop), daemon=True).start()
    def finish(sql, args): return run_count(sql + " AND lease_owner=?", args + (OWNER,))
    try:
        ctx = Ctx(t); _log(tid, uid, f"started (attempt {t['attempt']}, worker {OWNER})")
        if t.get("params") and ctx.checkpoint: _log(tid, uid, f"resuming from checkpoint {json.dumps(ctx.checkpoint)[:120]}")
        res = h["fn"](ctx)
        if not finish("UPDATE bg_tasks SET status='completed',progress=100,result=?,error=NULL,finished=?,updated=?,lease_owner=NULL,lease_expires=NULL WHERE id=? AND status IN ('running','pausing','cancelling')", (json.dumps(res, default=str)[:200000], now(), now(), tid)): _log(tid, uid, "result discarded: the lease was lost to another worker", "warning")
        else: _log(tid, uid, "completed")
    except Cancelled:
        finish("UPDATE bg_tasks SET status='cancelled',finished=?,updated=?,lease_owner=NULL,lease_expires=NULL WHERE id=?", (now(), now(), tid)); _log(tid, uid, "cancelled")
    except Paused:
        finish("UPDATE bg_tasks SET status='paused',updated=?,lease_owner=NULL,lease_expires=NULL WHERE id=?", (now(), tid)); _log(tid, uid, "paused (progress saved)")
    except Failed as e:
        finish("UPDATE bg_tasks SET status='failed',error=?,result=?,finished=?,updated=?,lease_owner=NULL,lease_expires=NULL WHERE id=?", (str(e)[:300], json.dumps(e.result, default=str)[:200000] if e.result is not None else None, now(), now(), tid)); _log(tid, uid, f"failed permanently: {str(e)[:300]}", "error")
    except Exception as e:
        msg = f"{type(e).__name__}: {str(e)[:300]}"; cur = rows("SELECT attempt,max_attempts FROM bg_tasks WHERE id=?", (tid,))[0]
        if cur["attempt"] < cur["max_attempts"]:
            back = min(60, 5 * 2 ** (cur["attempt"] - 1)); finish("UPDATE bg_tasks SET status='queued',error=?,next_run=?,updated=?,lease_owner=NULL,lease_expires=NULL WHERE id=?", (msg, time.time() + back, now(), tid)); _log(tid, uid, f"failed ({msg}); retrying in {back}s ({cur['attempt']}/{cur['max_attempts']})", "warning")
        else:
            finish("UPDATE bg_tasks SET status='failed',error=?,finished=?,updated=?,lease_owner=NULL,lease_expires=NULL WHERE id=?", (msg, now(), now(), tid)); _log(tid, uid, f"failed permanently: {msg}", "error")
    finally:
        stop.set()
        with _lock: _running.pop(tid, None)

def recover():
    """Re-queue tasks whose worker died (lease expired). Returns the number recovered."""
    n = 0
    for t in rows("SELECT id,user_id FROM bg_tasks WHERE status IN ('running','pausing','cancelling') AND (lease_expires IS NULL OR lease_expires<?)", (time.time(),)):
        if run_count("UPDATE bg_tasks SET status=CASE WHEN status='cancelling' THEN 'cancelled' ELSE 'queued' END,lease_owner=NULL,lease_expires=NULL,updated=? WHERE id=? AND status IN ('running','pausing','cancelling') AND (lease_expires IS NULL OR lease_expires<?)", (now(), t["id"], time.time())):
            _log(t["id"], t["user_id"], "worker lease expired (process died or stalled); task recovered", "warning"); n += 1
    return n

def spawn_due_schedules():
    n = 0
    for s in rows("SELECT * FROM bg_tasks WHERE status='scheduled' AND interval_s IS NOT NULL AND next_run<=?", (time.time(),)):
        nxt = time.time() + s["interval_s"]
        if run_count("UPDATE bg_tasks SET next_run=?,updated=? WHERE id=? AND status='scheduled' AND next_run=?", (nxt, now(), s["id"], s["next_run"])):   # only one process wins this slot
            params = json.loads(s["params"] or "{}"); key = f"sched:{s['id']}:{int(s['next_run'])}"
            if not rows("SELECT 1 FROM bg_tasks WHERE dedupe_key=? AND user_id=?", (key, s["user_id"])) and not rows(f"SELECT 1 FROM bg_tasks WHERE user_id=? AND kind=? AND params=? AND status IN ('queued','running','pausing','paused') AND interval_s IS NULL", (s["user_id"], s["kind"], s["params"])):
                tid = run("INSERT INTO bg_tasks(user_id,kind,title,params,status,progress,attempt,max_attempts,dedupe_key,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)", (s["user_id"], s["kind"], f"{s['title']} (scheduled run)", json.dumps(params), "queued", 0, 0, 2, key, now(), now()))
                _log(tid, s["user_id"], f"created by schedule #{s['id']}"); n += 1
    return n

def tick(wait=False):
    """One scheduler pass: recover dead leases, spawn due scheduled runs, claim queued tasks. Returns claimed task ids. With wait=True, blocks until they finish (tests)."""
    recover(); spawn_due_schedules(); claimed = []; cap = int(os.environ.get("NEXORA_TASK_WORKERS", "3"))
    with _lock: free = cap - len(_running)
    if free <= 0: return claimed
    for t in rows("SELECT * FROM bg_tasks WHERE status='queued' AND interval_s IS NULL AND (next_run IS NULL OR next_run<=?) ORDER BY id LIMIT ?", (time.time(), free)):
        if t["kind"] not in HANDLERS: run_count("UPDATE bg_tasks SET status='failed',error='unknown task kind',finished=?,updated=? WHERE id=? AND status='queued'", (now(), now(), t["id"])); continue
        if run_count("UPDATE bg_tasks SET status='running',lease_owner=?,lease_expires=?,attempt=attempt+1,started=COALESCE(started,?),updated=?,error=NULL WHERE id=? AND status='queued'", (OWNER, time.time() + LEASE, now(), now(), t["id"])):
            t = rows("SELECT * FROM bg_tasks WHERE id=?", (t["id"],))[0]
            with _lock: _running[t["id"]] = None
            f = _get_pool().submit(_execute, t); claimed.append((t["id"], f))
    if wait:
        for _, f in claimed: f.result(timeout=120)
    return [i for i, _ in claimed]

def start_workers():
    global _loop
    if _loop and _loop.is_alive(): return
    _stop.clear(); recover()
    def loop():
        while not _stop.wait(1.0):
            if deploy.db_may_sleep() and not _running: continue   # hosted mode: nobody is using the app and nothing runs here -> do not touch the database, so Neon can suspend
            try: tick()
            except Exception: pass
    _loop = threading.Thread(target=loop, name="nexora-task-scheduler", daemon=True); _loop.start()
def stop_workers(): _stop.set()

# ------------------------------------------------------------------ control
def _get(uid, tid):
    r = rows("SELECT * FROM bg_tasks WHERE id=? AND user_id=?", (tid, uid))
    if not r: raise HTTPException(404, "task not found")
    return r[0]
def _pub(t, detail=False):
    h = HANDLERS.get(t["kind"], {}); d = {k: t[k] for k in ("id", "kind", "title", "status", "progress", "attempt", "max_attempts", "interval_s", "created", "updated", "started", "finished", "error")}
    d.update(pausable=bool(h.get("pausable")), scheduled=t["interval_s"] is not None, next_run=t["next_run"] if t["interval_s"] is not None else None, dedupe_key=t["dedupe_key"] if detail else None)
    if detail:
        d["params"] = {k: v for k, v in json.loads(t["params"] or "{}").items() if k != "_checkpoint"}; d["result"] = json.loads(t["result"]) if t["result"] else None
        d["checkpoint"] = json.loads(t["params"] or "{}").get("_checkpoint")
    return d

def create(uid, role, kind, params, title=None, interval_s=None, dedupe_key=None):
    h = HANDLERS.get(kind)
    if not h: raise HTTPException(422, f"unknown task kind; available: {', '.join(sorted(HANDLERS))}")
    if h["admin_only"] and role != "admin": raise HTTPException(403, "this task requires an administrator")
    if interval_s is not None and not h["schedulable"]: raise HTTPException(422, f"'{kind}' cannot be scheduled")
    if interval_s is not None and not 60 <= interval_s <= 30 * 86400: raise HTTPException(422, "interval_s must be between 60 seconds and 30 days")
    if h.get("validate"): params = h["validate"](uid, params)
    pj = json.dumps(params, sort_keys=True, default=str)
    if len(pj) > 20000: raise HTTPException(413, "parameters too large")
    key = dedupe_key or (f"{kind}:{hashlib.sha256(pj.encode()).hexdigest()[:16]}" if h["dedupe"] and interval_s is None else None)
    if key and interval_s is None:
        dup = rows("SELECT id FROM bg_tasks WHERE user_id=? AND dedupe_key=? AND status IN ('queued','running','paused','pausing','cancelling')", (uid, key))
        if dup: raise HTTPException(409, f"an identical task is already active (id {dup[0]['id']})")
    if interval_s is not None:
        tid = run("INSERT INTO bg_tasks(user_id,kind,title,params,status,progress,attempt,max_attempts,interval_s,next_run,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (uid, kind, title or h["title"], pj, "scheduled", 0, 0, 2, interval_s, time.time() + interval_s, now(), now()))
        _log(tid, uid, f"scheduled every {interval_s}s")
    else:
        tid = run("INSERT INTO bg_tasks(user_id,kind,title,params,status,progress,attempt,max_attempts,dedupe_key,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)", (uid, kind, title or h["title"], pj, "queued", 0, 0, 3, key, now(), now()))
        _log(tid, uid, "queued")
    auth.audit(uid, "bg_task_create", f"{tid} {kind}"); return _pub(_get(uid, tid), True)

def control(uid, tid, action):
    t = _get(uid, tid); st = t["status"]; h = HANDLERS.get(t["kind"], {})
    def cas(new, frm, extra=""): return run_count(f"UPDATE bg_tasks SET status=?,updated=?{extra} WHERE id=? AND status IN ({','.join('?' * len(frm))})", (new, now(), tid, *frm))
    if action == "cancel":
        if st in ("queued", "paused", "scheduled"): ok = cas("cancelled", ("queued", "paused", "scheduled"), ",finished='" + now() + "'")
        elif st == "running": ok = cas("cancelling", ("running", "pausing"))
        elif st == "pausing": ok = cas("cancelling", ("pausing",))
        else: raise HTTPException(409, f"cannot cancel a task that is {st}")
    elif action == "pause":
        if st in ("scheduled",): ok = cas("paused", ("scheduled",))
        elif not h.get("pausable"): raise HTTPException(409, "this task type cannot be paused (cancel it, or let it finish)")
        elif st == "queued": ok = cas("paused", ("queued",))
        elif st == "running": ok = cas("pausing", ("running",))
        else: raise HTTPException(409, f"cannot pause a task that is {st}")
    elif action == "resume":
        if st != "paused": raise HTTPException(409, f"cannot resume a task that is {st}")
        ok = cas("scheduled" if t["interval_s"] is not None else "queued", ("paused",))
    elif action == "retry":
        if st not in ("failed", "cancelled"): raise HTTPException(409, f"only failed or cancelled tasks can be retried (this one is {st})")
        clean = {k: v for k, v in json.loads(t["params"] or "{}").items() if k != "_checkpoint"}     # manual retry restarts clean; only resume/crash-recovery use the checkpoint
        ok = run_count("UPDATE bg_tasks SET status='queued',attempt=0,progress=0,error=NULL,result=NULL,finished=NULL,next_run=NULL,params=?,updated=? WHERE id=? AND status IN ('failed','cancelled')", (json.dumps(clean, sort_keys=True, default=str), now(), tid))
        if ok and t["dedupe_key"] and rows("SELECT 1 FROM bg_tasks WHERE user_id=? AND dedupe_key=? AND id<>? AND status IN ('queued','running','paused','pausing','cancelling')", (uid, t["dedupe_key"], tid)):
            run_count("UPDATE bg_tasks SET status=?,updated=? WHERE id=?", (st, now(), tid)); raise HTTPException(409, "an identical task is already active")
    else: raise HTTPException(404, "unknown action")
    if not ok: raise HTTPException(409, "the task changed state; refresh and try again")
    _log(tid, uid, action + " requested"); auth.audit(uid, "bg_task_" + action, str(tid)); return _pub(_get(uid, tid), True)

# ------------------------------------------------------------------ built-in handlers
def h_reindex_memory(ctx):
    from . import embed, memory
    ids = [r["id"] for r in rows("SELECT id FROM memory WHERE user_id=? ORDER BY id", (ctx.uid,))]; start = int(ctx.checkpoint.get("done", 0)); model = None
    ctx.log(f"re-embedding {len(ids)} memories from #{start}")
    for i in range(start, len(ids), 16):
        ctx.check(); batch = ids[i:i + 16]; bodies = {r["id"]: r["body"] for r in rows("SELECT id,body FROM memory WHERE user_id=? AND id IN (" + ",".join("?" * len(batch)) + ")", [ctx.uid] + batch)}
        vs, model, kind = embed.embed([bodies[b] for b in batch if b in bodies])
        for b, v in zip([b for b in batch if b in bodies], vs): memory._write_vec(b, v, model)
        ctx.save({"done": i + len(batch)}); ctx.progress(100 * (i + len(batch)) / max(len(ids), 1))
    return {"reindexed": len(ids), "embedding_model": model}
def h_reindex_documents(ctx):
    from . import embed
    ids = [r["id"] for r in rows("SELECT id FROM doc_chunks WHERE user_id=? ORDER BY id", (ctx.uid,))]; start = int(ctx.checkpoint.get("done", 0)); model = None
    for i in range(start, len(ids), 32):
        ctx.check(); batch = ids[i:i + 32]; texts = {r["id"]: r["text"] for r in rows("SELECT id,text FROM doc_chunks WHERE user_id=? AND id IN (" + ",".join("?" * len(batch)) + ")", [ctx.uid] + batch)}
        keep = [b for b in batch if b in texts]; vs, model, kind = embed.embed([texts[b] for b in keep])
        for b, v in zip(keep, vs): run("UPDATE doc_chunks SET embedding=?,emb_model=? WHERE id=? AND user_id=?", (json.dumps(v), model, b, ctx.uid))
        ctx.save({"done": i + len(batch)}); ctx.progress(100 * (i + len(batch)) / max(len(ids), 1))
    for d in rows("SELECT DISTINCT document_id FROM doc_chunks WHERE user_id=?", (ctx.uid,)): run("UPDATE documents SET embed_status=? WHERE id=?", ("semantic" if model and str(model).startswith("ollama:") else "lexical", d["document_id"]))
    return {"chunks": len(ids), "embedding_model": model}
def h_ollama_pull(ctx):
    import httpx
    from . import gateway
    from .core import cfg
    model = ctx.params.get("model", ""); gateway.valid_model(model)
    if not model: raise ValueError("model is required")
    ctx.log(f"pulling {model} from {cfg()['ollama_url']}"); last = ""
    with httpx.stream("POST", cfg()["ollama_url"] + "/api/pull", json={"name": model, "stream": True}, timeout=httpx.Timeout(None, connect=5)) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            ctx.check()
            if not line: continue
            d = json.loads(line)
            if d.get("error"): raise RuntimeError(str(d["error"])[:200])
            if d.get("status") != last: last = d.get("status", ""); ctx.log(last)
            if d.get("total"): ctx.progress(100 * d.get("completed", 0) / d["total"])
    return {"model": model, "status": last}
def h_document_summarize(ctx):
    from . import docstudio
    from fastapi import HTTPException as HE
    try: return docstudio.summarize(ctx.uid, int(ctx.params["document_id"]), ctx.params.get("style", "brief"))
    except HE as e: raise RuntimeError(str(e.detail))
def h_code_test(ctx):
    from . import coding
    from fastapi import HTTPException as HE
    try: r = coding.run_in_sandbox(ctx.uid, int(ctx.params["project_id"]), "test", ctx.params.get("language", "python"), timeout=int(ctx.params.get("timeout", 30)))
    except HE as e: raise RuntimeError(str(e.detail))
    return {k: r.get(k) for k in ("run_id", "status", "exit_code", "duration_ms")}
register("reindex_memory", h_reindex_memory, title="Re-embed memories", pausable=True, schedulable=True, dedupe=True)
register("reindex_documents", h_reindex_documents, title="Re-embed document passages", pausable=True, schedulable=True, dedupe=True)
register("ollama_pull", h_ollama_pull, title="Download Ollama model", admin_only=True, dedupe=True, params={"model": "e.g. llama3.2:3b"})
register("document_summarize", h_document_summarize, title="Summarize document", params={"document_id": "int", "style": "brief|detailed|bullets"})
register("code_test", h_code_test, title="Run project tests (sandbox)", params={"project_id": "int", "language": "python|node"})

# ------------------------------------------------------------------ API
class NewTask(BaseModel):
    kind: str = Field(max_length=50); params: dict = Field(default_factory=dict); title: str | None = Field(None, max_length=120); interval_s: int | None = None; dedupe_key: str | None = Field(None, max_length=100)
@router.get("/kinds")
def kinds(u=Depends(user)):
    return {"kinds": [{"kind": k, "title": v["title"], "admin_only": v["admin_only"], "pausable": v["pausable"], "schedulable": v["schedulable"], "params": v["params"]} for k, v in sorted(HANDLERS.items()) if not v["admin_only"] or u["role"] == "admin"]}
@router.get("/status")
def status(u=Depends(user)):
    own = rows("SELECT status,COUNT(*) n FROM bg_tasks WHERE user_id=? GROUP BY status", (u["id"],))
    return {"worker_owner": OWNER, "scheduler_running": bool(_loop and _loop.is_alive()), "running_here": len(_running), "lease_seconds": LEASE, "counts": {r["status"]: r["n"] for r in own},
            "guarantees": "at-least-once execution; atomic DB claims + expiring leases coordinate worker processes on one database; pause/cancel are cooperative; not a distributed scheduler"}
@router.get("")
def list_(status: str | None = None, kind: str | None = None, u=Depends(user)):
    q, a = "SELECT * FROM bg_tasks WHERE user_id=?", [u["id"]]
    if status: q += " AND status=?"; a.append(status)
    if kind: q += " AND kind=?"; a.append(kind)
    return {"tasks": [_pub(t) for t in rows(q + " ORDER BY id DESC LIMIT 200", a)]}
@router.get("/overview")
def overview(u=Depends(user)):
    """Everything long-running for this user in one list: generic tasks, agent jobs and research projects (controlled via their own endpoints)."""
    out = [dict(_pub(t), source="task") for t in rows("SELECT * FROM bg_tasks WHERE user_id=? AND interval_s IS NULL ORDER BY id DESC LIMIT 50", (u["id"],))]
    out += [{"source": "agent_job", "id": j["id"], "title": (j["task"] or "")[:80], "status": j["status"], "progress": j.get("progress"), "created": j["created"], "updated": j["updated"]} for j in rows("SELECT id,task,status,progress,created,updated FROM agent_jobs WHERE user_id=? ORDER BY id DESC LIMIT 25", (u["id"],))]
    out += [{"source": "research", "id": r["id"], "title": (r["question"] or "")[:80], "status": r["status"], "progress": None, "created": r["created"], "updated": r["updated"]} for r in rows("SELECT id,question,status,created,updated FROM research_projects WHERE user_id=? ORDER BY id DESC LIMIT 25", (u["id"],))]
    return {"items": sorted(out, key=lambda x: x.get("updated") or "", reverse=True)}
@router.post("")
def create_ep(b: NewTask, u=Depends(user)):
    t = create(u["id"], u["role"], b.kind, b.params, b.title, b.interval_s, b.dedupe_key); tick(); return _pub(_get(u["id"], t["id"]), True)
@router.get("/{tid}")
def get(tid: int, u=Depends(user)): return _pub(_get(u["id"], tid), True)
@router.get("/{tid}/logs")
def logs(tid: int, u=Depends(user)): _get(u["id"], tid); return {"logs": rows("SELECT level,message,created FROM bg_task_logs WHERE task_id=? AND user_id=? ORDER BY id", (tid, u["id"]))}
@router.post("/{tid}/{action}")
def act(tid: int, action: str, u=Depends(user)): return control(u["id"], tid, action)
@router.delete("/{tid}")
def delete(tid: int, u=Depends(user)):
    t = _get(u["id"], tid)
    if t["status"] not in TERMINAL + ("scheduled", "paused") and not (t["interval_s"] is not None): raise HTTPException(409, "cancel the task before deleting it")
    run("DELETE FROM bg_task_logs WHERE task_id=?", (tid,)); run("DELETE FROM bg_tasks WHERE id=? AND user_id=?", (tid, u["id"])); return {"deleted": tid}
