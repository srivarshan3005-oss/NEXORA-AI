import json, sys, re
from contextlib import asynccontextmanager
from pathlib import Path
import logging, secrets as _secrets
from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse, Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from . import engine, gateway, tools, auth, sandbox, memory, agents, studios, security, provider_settings, docstudio, coding, dataint, websites, bgtasks, toolreg, backup, devengine, deploy
from .auth import user, admin
from .core import cfg, run, rows, now, db_info
from .research import service as research_service
from .research.reports import markdown as research_markdown, pdf_bytes as research_pdf

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Recover durable work before serving requests and stop the recovery loop on shutdown."""
    deploy.validate_startup()                                                         # production only: refuse unsafe configuration with a clear message
    deploy.wait_for_database(attempts=8 if deploy.production() else 1)                # Neon may be waking from scale-to-zero
    deploy.ensure_admin()                                                             # NEXORA_ADMIN_USERNAME / NEXORA_ADMIN_PASSWORD, only when no account exists
    agents.recover_jobs()
    research_service.recover_projects()
    research_service.start_recovery_loop()
    bgtasks.start_workers()
    try:
        yield
    finally:
        bgtasks.stop_workers()
        research_service.stop_recovery_loop()

# Production: the interactive API explorer and the OpenAPI schema are not served to strangers (they are for local development; API.md documents the routes).
_NO_DOCS = dict(docs_url=None, redoc_url=None, openapi_url=None) if deploy.production() else {}
app = FastAPI(title="NEXORA AI", version="0.7.0", lifespan=lifespan, **_NO_DOCS)
U = Depends(user)
app.add_middleware(security.SecurityMiddleware)
_origins = security.cors_origins()
if _origins: app.add_middleware(CORSMiddleware, allow_origins=_origins, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Authorization", "Content-Type"], allow_credentials=False, max_age=600)
_log = logging.getLogger("nexora")

@app.exception_handler(Exception)
async def _unhandled(request: Request, exc: Exception):
    """Never leak stack traces, SQL or paths to clients; the error id lets an operator find the server-side log entry."""
    eid = _secrets.token_hex(6); _log.error("unhandled error %s on %s %s", eid, request.method, request.url.path, exc_info=exc)
    return JSONResponse({"detail": "internal server error", "error_id": eid}, status_code=500)

app.include_router(provider_settings.router)
app.include_router(docstudio.router)
app.include_router(coding.router)
app.include_router(dataint.router)
app.include_router(websites.router)
app.include_router(websites.preview_router)
app.include_router(bgtasks.router)
app.include_router(toolreg.router)
app.include_router(backup.router)
app.include_router(devengine.router)
MAX_DOC = 2_000_000

class Msg(BaseModel):
    content: str = Field(min_length=1, max_length=20000); provider: str | None = None
    model: str | None = Field(None, max_length=100); attachments: list[int] = Field(default_factory=list, max_length=10)
class Regen(BaseModel): provider: str | None = None; model: str | None = Field(None, max_length=100)
class Patch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=200); pinned: bool | None = None; archived: bool | None = None
    project_id: int | None = Field(None, ge=0); model: str | None = Field(None, max_length=100)
class Cred(BaseModel):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_.-]+$"); password: str = Field(min_length=8, max_length=200)
class Mem(BaseModel):
    body: str = Field(min_length=1, max_length=2000); kind: str | None = Field(None, pattern=r"^(general|preference|project)$"); project_id: int | None = Field(None, ge=1)

def _conv(cid, uid):  # another user's conversation is indistinguishable from a missing one
    r = rows("SELECT * FROM conversations WHERE id=? AND user_id=?", (cid, uid))
    if not r: raise HTTPException(404, "conversation not found")
    return r[0]
def _sse(o): return f"data: {json.dumps(o)}\n\n"
def _save(cid, text, provider, model):
    """Persist an assistant reply. Returns the new message id, or None if the conversation no longer exists (deleted while the reply was being generated):
    the existence check is part of the INSERT itself, so no orphan row can be written and no recycled rowid can leak into a stale client."""
    return run("INSERT INTO messages(conv_id,role,content,provider,model,created) "
               "SELECT CAST(? AS INTEGER),CAST(? AS TEXT),CAST(? AS TEXT),CAST(? AS TEXT),CAST(? AS TEXT),CAST(? AS TEXT) "
               "WHERE EXISTS (SELECT 1 FROM conversations WHERE id=?)", (cid, "assistant", text, provider, model, now(), cid))
def _reply(cid, u, text, provider, model=None, atts=None):
    r = engine.handle(cid, text, provider, u["id"], model, atts); mid = _save(cid, r["text"], r["provider"], r["model"])
    return {"id": mid, "content": r["text"], "provider": r["provider"], "model": r["model"], "intent": r["intent"],
            "status": r["status"] if mid is not None else "conversation_deleted", "trace": r["trace"], "task_id": r["task_id"]}

_frontend_dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if (_frontend_dist / "assets").is_dir(): app.mount("/assets", StaticFiles(directory=_frontend_dist / "assets"), name="frontend-assets")
@app.get("/research")
def research_page(): return FileResponse(Path(__file__).parent / "static" / "research.html")

@app.head("/", include_in_schema=False)
@app.get("/")
def index():
    built = _frontend_dist / "index.html"
    if built.is_file(): return FileResponse(built, headers={"Content-Security-Policy": security.APP_CSP, "Cache-Control": "no-cache"})     # strict CSP only for the built React app
    return FileResponse(Path(__file__).parent / "static" / "index.html")                                                                   # legacy fallback page uses inline script, so no CSP
@app.head("/api/health", include_in_schema=False)
@app.get("/api/health")
def health():
    """Liveness only: never touches the database, so an uptime probe cannot wake a suspended Neon compute or use free CU-hours."""
    return {"status": "ok", "version": app.version}
@app.get("/api/health/ready")
def health_ready(u=U):
    """Readiness (signed-in only, so strangers cannot wake Neon and burn free CU-hours): opens the database and reports the migration head."""
    try: d = db_info()
    except Exception as e: raise HTTPException(503, f"database not ready: {type(e).__name__}")
    return {"status": "ok", "version": app.version, "database": d["dialect"], "revision": d["revision"]}
@app.get("/api/deployment")
def deployment(u=U): return deploy.info()

# ---- auth ----
@app.post("/api/auth/register")
def register(b: Cred, request: Request):
    name = b.username.lower(); first = not rows("SELECT 1 FROM users LIMIT 1")
    if first and deploy.first_account_blocked(): raise HTTPException(403, "no administrator exists yet: the server operator must set NEXORA_ADMIN_USERNAME and NEXORA_ADMIN_PASSWORD (see the deployment guide)")
    if not first and not cfg()["allow_reg"]: raise HTTPException(403, "registration is disabled")
    try: uid = run("INSERT INTO users(username,pw_hash,role,created) VALUES(?,?,?,?)",
                   (name, auth.hash_pw(b.password), "admin" if first else "user", now()))
    except IntegrityError: raise HTTPException(409, "username already taken")
    if first:  # first account is admin and adopts any pre-accounts (v0.1) data
        for t in ("conversations", "notes", "tasks", "usage"): run(f"UPDATE {t} SET user_id=? WHERE user_id=0", (uid,))
    auth.audit(uid, "register")
    return auth.new_session(dict(id=uid, username=name, role="admin" if first else "user"), security.client_ip(request.scope), request.headers.get("user-agent", ""))
@app.post("/api/auth/login")
def login(b: Cred, request: Request):
    k = b.username.lower(); ip = security.client_ip(request.scope); auth.throttle(k, ip)
    r = rows("SELECT * FROM users WHERE username=?", (k,))
    if not r: auth.burn_time(b.password)
    if not r or not auth.check_pw(b.password, r[0]["pw_hash"]):
        auth.fail(k); auth.audit(r[0]["id"] if r else 0, "login_failed", k); auth.audit(0, "login_failed", "ip:" + ip)
        raise HTTPException(401, "invalid username or password")
    if auth.needs_rehash(r[0]["pw_hash"]): run("UPDATE users SET pw_hash=? WHERE id=?", (auth.hash_pw(b.password), r[0]["id"]))   # transparent upgrade of old hashes; the password itself is unchanged
    auth.audit(r[0]["id"], "login"); return auth.new_session(r[0], ip, request.headers.get("user-agent", ""))
@app.post("/api/auth/logout")
def logout(u=U): run("DELETE FROM sessions WHERE token_hash=?", (u["th"],)); auth.audit(u["id"], "logout"); return {"ok": True}
@app.get("/api/auth/me")
def me(u=U): return {k: u[k] for k in ("id", "username", "role")}
class PwChange(BaseModel): current_password: str = Field(max_length=200); new_password: str = Field(min_length=8, max_length=200)
@app.put("/api/auth/password")
def change_pw(b: PwChange, u=U):
    auth.change_password(u["id"], b.current_password, b.new_password, u["th"]); auth.audit(u["id"], "password_changed"); return {"ok": True, "other_sessions_revoked": True}
@app.get("/api/auth/sessions")
def my_sessions(u=U): return {"sessions": auth.sessions_of(u["id"], u["th"])}
@app.delete("/api/auth/sessions/{sid}")
def revoke_session(sid: str, u=U):
    mine = [s for s in rows("SELECT token_hash FROM sessions WHERE user_id=?", (u["id"],)) if s["token_hash"].startswith(sid) and len(sid) >= 8]
    if len(mine) != 1: raise HTTPException(404, "session not found")
    run("DELETE FROM sessions WHERE token_hash=?", (mine[0]["token_hash"],)); auth.audit(u["id"], "session_revoked"); return {"ok": True}
@app.post("/api/auth/logout-all")
def logout_all(u=U): run("DELETE FROM sessions WHERE user_id=?", (u["id"],)); auth.audit(u["id"], "logout_all"); return {"ok": True}
@app.get("/api/admin/users")
def users(a=Depends(admin)): return rows("SELECT id,username,role,created FROM users ORDER BY id")
@app.get("/api/audit")
def audit_log(u=U):
    if u["role"] == "admin": return rows("SELECT * FROM audit ORDER BY id DESC LIMIT 200")
    return rows("SELECT * FROM audit WHERE user_id=? ORDER BY id DESC LIMIT 200", (u["id"],))

# ---- providers / tools / diagnostics ----
@app.get("/api/providers")
def providers(u=U): return gateway.status()
# ---- evidence-first Research Engine ----
class ResearchCreate(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    provider: str = Field(default="duckduckgo-html", pattern=r"^(duckduckgo-html|brave-search-api)$")
    parent_project_id: int | None = Field(default=None, ge=1)

@app.get("/api/research/providers")
def research_providers(u=U): return {"providers": research_service.provider_status()}

@app.post("/api/research")
def research_create(b: ResearchCreate, u=U):
    try:
        p = research_service.create(u["id"], b.question, b.provider, b.parent_project_id)
    except LookupError: raise HTTPException(404, "parent research project not found")
    except ValueError as e: raise HTTPException(422, str(e))
    auth.audit(u["id"], "research_created", f"project={p['id']} provider={b.provider}")
    return p

@app.get("/api/research")
def research_list(u=U): return {"projects": research_service.list_projects(u["id"])}

@app.get("/api/research/{project_id}")
def research_get(project_id: int, u=U):
    try: return research_service.get_project(project_id, u["id"])
    except LookupError: raise HTTPException(404, "research project not found")

@app.get("/api/research/{project_id}/events")
def research_events(project_id: int, u=U):
    try: return {"events": research_service.events(project_id, u["id"])}
    except LookupError: raise HTTPException(404, "research project not found")

@app.post("/api/research/{project_id}/cancel")
def research_cancel(project_id: int, u=U):
    try:
        result=research_service.cancel(project_id, u["id"]); auth.audit(u["id"], "research_cancel", str(project_id)); return result
    except LookupError: raise HTTPException(404, "research project not found")
    except ValueError as e: raise HTTPException(409, str(e))

@app.post("/api/research/{project_id}/retry")
def research_retry(project_id: int, u=U):
    try:
        p=research_service.retry_project(project_id,u["id"]); auth.audit(u["id"],"research_retry",str(project_id)); return p
    except LookupError: raise HTTPException(404,"research project not found")
    except ValueError as e: raise HTTPException(409,str(e))

@app.post("/api/research/{project_id}/follow-up")
def research_follow_up(project_id: int, b: ResearchCreate, u=U):
    try: p=research_service.create(u["id"], b.question, b.provider, project_id)
    except LookupError: raise HTTPException(404, "research project not found")
    except ValueError as e: raise HTTPException(422, str(e))
    auth.audit(u["id"], "research_follow_up", f"parent={project_id} child={p['id']}")
    return p

@app.get("/api/research/{project_id}/export.md")
def research_export_md(project_id: int, u=U):
    try: p=research_service.get_project(project_id, u["id"])
    except LookupError: raise HTTPException(404, "research project not found")
    if not p.get("report"): raise HTTPException(409, "research report is not ready")
    return PlainTextResponse(research_markdown(p["report"]), media_type="text/markdown", headers={"Content-Disposition": f'attachment; filename="nexora-research-{project_id}.md"'})

@app.get("/api/research/{project_id}/export.pdf")
def research_export_pdf(project_id: int, u=U):
    try: p=research_service.get_project(project_id, u["id"])
    except LookupError: raise HTTPException(404, "research project not found")
    if not p.get("report"): raise HTTPException(409, "research report is not ready")
    try: data=research_pdf(research_markdown(p["report"]))
    except RuntimeError as e: raise HTTPException(503, str(e))
    from fastapi.responses import Response
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="nexora-research-{project_id}.pdf"'})

# ---- multi-agent orchestration ----
class AgentRun(BaseModel):
    task: str = Field(min_length=1, max_length=agents.MAX_TASK_CHARS)
    provider: str | None = None
    conversation_id: int | None = Field(default=None, ge=1)
    roles: list[str] | str | None = Field(default=None, description="None = all 12 specialists; 'auto' = model-routed; or a list of role keys (see /api/agents/roles)")

@app.get("/api/agents")
def agent_catalog(u=U):
    return {"count": len(agents.AGENTS), "agents": agents.catalog(), "execution": "parallel-dependency-aware", "max_parallel": agents.MAX_PARALLEL}

@app.get("/api/agents/roles")
def agent_roles(u=U): return {"roles": agents.roles_catalog(), "note": "Requested specialist roles are mapped onto the 12 persisted legacy agent IDs; IDs are never renamed. fit=composed means several legacy agents jointly serve the role."}

@app.post("/api/agents/run")
def agent_run(b: AgentRun, u=U):
    try:
        result = agents.execute(u["id"], b.task, b.provider, b.conversation_id, b.roles)
    except LookupError:
        raise HTTPException(404, "conversation not found")
    except ValueError as e:
        raise HTTPException(422, str(e))
    except gateway.ProviderError as e:
        raise HTTPException(503, str(e))
    auth.audit(u["id"], "agent_orchestration", f"task={result['task_id']} agents={result['agent_count']} status={result['status']}")
    return result
@app.post("/api/agents/jobs")
def agent_job_create(b: AgentRun, u=U):
    try: return agents.create_job(u["id"], b.task, b.provider, b.conversation_id, b.roles)
    except LookupError: raise HTTPException(404, "conversation not found")
    except ValueError as e: raise HTTPException(422, str(e))

@app.get("/api/agents/jobs")
def agent_jobs(u=U): return {"jobs": agents.list_jobs(u["id"])}

@app.get("/api/agents/jobs/{job_id}")
def agent_job_get(job_id: int, u=U):
    try: return agents.get_job(job_id, u["id"])
    except LookupError: raise HTTPException(404, "job not found")

class AgentJobAction(BaseModel): action: str = Field(pattern=r"^(pause|resume|cancel|retry)$")
@app.post("/api/agents/jobs/{job_id}/control")
def agent_job_control(job_id: int, b: AgentJobAction, u=U):
    try: return agents.control_job(job_id, u["id"], b.action)
    except LookupError: raise HTTPException(404, "job not found")
    except ValueError as e: raise HTTPException(409, str(e))

@app.get("/api/agents/jobs/{job_id}/events")
def agent_job_events(job_id: int, u=U):
    try: agents.get_job(job_id, u["id"])
    except LookupError: raise HTTPException(404, "job not found")
    return {"events": rows("SELECT id,agent_id,kind,payload,created FROM agent_job_events WHERE job_id=? AND user_id=? ORDER BY id", (job_id, u["id"]))}

@app.get("/api/diagnostics")
def diagnostics(u=U):
    n = lambda t: rows(f"SELECT COUNT(*) n FROM {t} WHERE user_id=?", (u["id"],))[0]["n"]
    return {"version": app.version, "python": sys.version.split()[0], "db_ok": rows("SELECT 1 x")[0]["x"] == 1,
            "ollama": gateway.status()[0], "database": db_info(), "memory": memory.status(u["id"]), "yours": {t: n(t) for t in ("conversations", "memory", "documents", "notes")}}

# ---- conversations ----
def _model(u, conv, requested):
    m = requested or conv.get("model") or memory.get_setting(u["id"], "chat_model", "") or None
    try: return gateway.valid_model(m)
    except gateway.ProviderError as e: raise HTTPException(422, str(e))
def _attachments(ids, u):
    ids = list(dict.fromkeys(ids))
    if ids and len(rows("SELECT id FROM documents WHERE user_id=? AND id IN (" + ",".join("?" * len(ids)) + ")", [u["id"]] + ids)) != len(ids): raise HTTPException(404, "attachment document not found")
    return ids

@app.post("/api/conversations")
def new_conv(b: Patch | None = None, u=U):
    pid = b.project_id if b and b.project_id else None
    if pid and not rows("SELECT 1 FROM projects WHERE id=? AND user_id=?", (pid, u["id"])): raise HTTPException(404, "project not found")
    cid = run("INSERT INTO conversations(title,created,user_id,project_id,model) VALUES(?,?,?,?,?)", ((b and b.title) or "New chat", now(), u["id"], pid, (b and b.model) or None))
    return _conv(cid, u["id"])
@app.get("/api/conversations")
def list_conv(q: str = "", archived: bool = False, project_id: int | None = None, u=U):
    sql = "SELECT DISTINCT c.* FROM conversations c LEFT JOIN messages m ON m.conv_id=c.id WHERE c.user_id=? AND c.archived=?"
    a = [u["id"], int(archived)]
    if project_id: sql += " AND c.project_id=?"; a.append(project_id)
    if q: sql += " AND (c.title LIKE ? OR m.content LIKE ?)"; a += [f"%{q}%"] * 2
    out = rows(sql + " ORDER BY c.pinned DESC, c.id DESC", a)
    if q:
        for c_ in out:
            hit = rows("SELECT content FROM messages WHERE conv_id=? AND content LIKE ? ORDER BY id LIMIT 1", (c_["id"], f"%{q}%"))
            if hit: i = hit[0]["content"].lower().find(q.lower()); c_["snippet"] = hit[0]["content"][max(0, i - 60): i + len(q) + 60]
    return out
@app.get("/api/conversations/{cid}")
def get_conv(cid: int, u=U):
    c = _conv(cid, u["id"]); c["messages"] = rows("SELECT * FROM messages WHERE conv_id=? ORDER BY id", (cid,))
    for m in c["messages"]: m["attachments"] = json.loads(m["attachments"]) if m.get("attachments") else []
    return c
@app.patch("/api/conversations/{cid}")
def patch_conv(cid: int, b: Patch, u=U):
    _conv(cid, u["id"])
    for col, v in (("title", b.title), ("pinned", b.pinned), ("archived", b.archived)):
        if v is not None: run(f"UPDATE conversations SET {col}=? WHERE id=?", (int(v) if col != "title" else v, cid))
    if b.project_id is not None:
        if b.project_id and not rows("SELECT 1 FROM projects WHERE id=? AND user_id=?", (b.project_id, u["id"])): raise HTTPException(404, "project not found")
        run("UPDATE conversations SET project_id=? WHERE id=?", (b.project_id or None, cid))
    if b.model is not None:
        try: gateway.valid_model(b.model)
        except gateway.ProviderError as e: raise HTTPException(422, str(e))
        run("UPDATE conversations SET model=? WHERE id=?", (b.model or None, cid))
    return _conv(cid, u["id"])
@app.delete("/api/conversations/{cid}")
def delete(cid: int, u=U):
    _conv(cid, u["id"])
    for t, col in (("messages", "conv_id"), ("tasks", "conv_id"), ("conversations", "id")): run(f"DELETE FROM {t} WHERE {col}=?", (cid,))
    auth.audit(u["id"], "conversation_delete", str(cid)); return {"deleted": cid}

def _start(cid, b, u):
    c = _conv(cid, u["id"]); atts = _attachments(b.attachments, u)
    mid = run("INSERT INTO messages(conv_id,role,content,created,attachments) VALUES(?,?,?,?,?)", (cid, "user", b.content, now(), json.dumps(atts) if atts else None))
    if c["title"] == "New chat": run("UPDATE conversations SET title=? WHERE id=?", (b.content[:40], cid))
    return c, atts, mid

@app.post("/api/conversations/{cid}/messages")
def send(cid: int, b: Msg, u=U):
    c, atts, _ = _start(cid, b, u); return _reply(cid, u, b.content, b.provider, _model(u, c, b.model), atts)

def _last_user(cid, u):
    _conv(cid, u["id"]); last = rows("SELECT id,content,attachments FROM messages WHERE conv_id=? AND role='user' ORDER BY id DESC LIMIT 1", (cid,))
    if not last: raise HTTPException(400, "nothing to regenerate")
    if engine.classify(last[0]["content"])[0] != "chat": raise HTTPException(400, "only model replies can be regenerated")
    return last[0], (json.loads(last[0]["attachments"]) if last[0]["attachments"] else [])

@app.post("/api/conversations/{cid}/regenerate")
def regenerate(cid: int, provider: str | None = None, model: str | None = None, u=U):
    last, atts = _last_user(cid, u); c = _conv(cid, u["id"])
    run("DELETE FROM messages WHERE conv_id=? AND id>?", (cid, last["id"]))
    return _reply(cid, u, last["content"], provider, _model(u, c, model), atts)

_DONE = object()
def _next(it):
    try: return next(it)
    except StopIteration: return _DONE

def _stream(cid, u, text, provider, model, atts):
    """SSE stream. An ASYNC generator on purpose: when the client disconnects (Stop) Starlette cancels it, and the shielded `finally` below ALWAYS runs, so the
    partial answer is persisted deterministically (a plain sync generator is not reliably closed on disconnect). The blocking model iterator is advanced one
    chunk at a time in a worker thread, so no thread is held for the whole stream."""
    import anyio
    async def gen():
        if engine.classify(text)[0] != "chat":
            r = await anyio.to_thread.run_sync(lambda: _reply(cid, u, text, provider, model, atts)); yield _sse({"type": "final", **r}); return
        buf, meta, err, it = [], None, None, None
        try:
            msgs, parts = await anyio.to_thread.run_sync(lambda: engine.build_context(cid, u["id"], text, atts))
            yield _sse({"type": "context", "memories": len(parts["memories"]), "attachments": parts["attachments"], "project": parts["project"]})
            it = iter(gateway.stream(msgs, provider, model=model))
            while True:
                ev = await anyio.to_thread.run_sync(_next, it)
                if ev is _DONE: break
                if "t" in ev: buf.append(ev["t"]); yield _sse({"type": "token", "t": ev["t"]})
                else: meta = ev
        except gateway.ProviderError as e: err = str(e)
        finally:  # runs on completion, error AND client disconnect (cancellation): the partial answer is kept
            def finalize():
                text_out = "".join(buf) or (f"Error: {err}" if err else "")
                prov = (meta or {}).get("provider") or (provider or "auto"); mdl = (meta or {}).get("model", model or "")
                mid = None
                if text_out:
                    mid = _save(cid, text_out, "none" if err and not buf else prov, mdl)
                    if mid is not None:
                        run("INSERT INTO tasks(conv_id,intent,plan,status,result,created,user_id) VALUES(?,?,?,?,?,?,?)",
                            (cid, "chat", "[]", "failed" if err else ("done" if meta else "stopped"), text_out[:2000], now(), u["id"]))
                if meta: run("INSERT INTO usage(provider,model,prompt_tokens,completion_tokens,created,user_id) VALUES(?,?,?,?,?,?)",
                             (prov, mdl, meta["prompt_tokens"], meta["completion_tokens"], now(), u["id"]))
                if it is not None:
                    try: it.close()                                  # release the HTTP connection to the model
                    except Exception: pass
                return text_out, prov, mdl, mid
            with anyio.CancelScope(shield=True): text_out, prov, mdl, mid = await anyio.to_thread.run_sync(finalize)
        status = "conversation_deleted" if (text_out and mid is None) else ("failed" if err else ("done" if meta else "stopped"))
        yield _sse({"type": "final", "id": mid, "content": text_out, "provider": prov, "model": mdl, "status": status,
                    "trace": [{"agent": "planner", "step": "intent=chat"}, {"agent": "writer", "step": "streamed via gateway"}]})
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

@app.post("/api/conversations/{cid}/stream")
def stream(cid: int, b: Msg, u=U):
    c, atts, _ = _start(cid, b, u); return _stream(cid, u, b.content, b.provider, _model(u, c, b.model), atts)
@app.post("/api/conversations/{cid}/regenerate/stream")
def regenerate_stream(cid: int, b: Regen, u=U):
    last, atts = _last_user(cid, u); c = _conv(cid, u["id"]); run("DELETE FROM messages WHERE conv_id=? AND id>?", (cid, last["id"]))
    return _stream(cid, u, last["content"], b.provider, _model(u, c, b.model), atts)

@app.get("/api/conversations/{cid}/export")
def export(cid: int, format: str = "md", u=U):
    c = get_conv(cid, u)
    if format == "json": return Response(json.dumps(c, indent=2, ensure_ascii=False), media_type="application/json", headers={"Content-Disposition": f'attachment; filename="nexora-chat-{cid}.json"'})
    if format == "txt": return PlainTextResponse(f"{c['title']}\n\n" + "\n\n".join(f"{m['role'].upper()}: {m['content']}" for m in c["messages"]), headers={"Content-Disposition": f'attachment; filename="nexora-chat-{cid}.txt"'})
    if format != "md": raise HTTPException(422, "format must be md, json or txt")
    return PlainTextResponse(f"# {c['title']}\n\n" + "\n\n".join(f"**{m['role']}**: {m['content']}" for m in c["messages"]), media_type="text/markdown", headers={"Content-Disposition": f'attachment; filename="nexora-chat-{cid}.md"'})

# ---- memory (semantic: pgvector on PostgreSQL, JSON+cosine otherwise; per user) ----
@app.get("/api/memory")
def mem_list(q: str = "", kind: str | None = None, project_id: int | None = None, u=U):
    if kind and kind not in memory.KINDS: raise HTTPException(422, "invalid kind")
    if q: return memory.recall(u["id"], q, 50, project_id)
    return memory.list_all(u["id"], kind, project_id)
@app.get("/api/memory/status")
def mem_status(u=U): return memory.status(u["id"])
@app.post("/api/memory/reindex")
def mem_reindex(u=U):
    n, model = memory.reindex(u["id"]); auth.audit(u["id"], "memory_reindex", f"{n} -> {model}"); return {"reindexed": n, "embedding_model": model}
@app.post("/api/memory")
def mem_add(b: Mem, u=U):
    try: m = memory.add(u["id"], b.body, b.kind or "general", b.project_id)
    except LookupError: raise HTTPException(404, "project not found")
    except ValueError as e: raise HTTPException(422, str(e))
    auth.audit(u["id"], "memory_add", str(m["id"])); return m
def _mem(mid, u):
    m = memory.get(u["id"], mid)
    if not m: raise HTTPException(404, "memory not found")
    return m
@app.patch("/api/memory/{mid}")
def mem_edit(mid: int, b: Mem, u=U):
    _mem(mid, u)
    try: m = memory.edit(u["id"], mid, b.body, b.kind, b.project_id)
    except LookupError: raise HTTPException(404, "project not found")
    except ValueError as e: raise HTTPException(422, str(e))
    auth.audit(u["id"], "memory_edit", str(mid)); return m
@app.delete("/api/memory/{mid}")
def mem_del(mid: int, u=U):
    _mem(mid, u); memory.delete(u["id"], mid); auth.audit(u["id"], "memory_delete", str(mid)); return {"deleted": mid}
class BulkIds(BaseModel): ids: list[int] = Field(min_length=1, max_length=500)
@app.post("/api/memory/bulk-delete")
def mem_bulk(b: BulkIds, u=U):
    n = 0
    for i in set(b.ids):
        if memory.get(u["id"], i): memory.delete(u["id"], i); n += 1
    auth.audit(u["id"], "memory_bulk_delete", str(n)); return {"deleted": n}
class Prefs(BaseModel):
    response_style: str | None = Field(None, pattern=r"^(concise|balanced|detailed)$"); language: str | None = Field(None, max_length=40)
    custom_instructions: str | None = Field(None, max_length=1000)
@app.get("/api/memory/preferences")
def prefs_get(u=U):
    return {"response_style": memory.get_setting(u["id"], "response_style", "balanced"), "language": memory.get_setting(u["id"], "language", ""),
            "custom_instructions": memory.get_setting(u["id"], "custom_instructions", ""), "memory_enabled": memory.enabled(u["id"]), "preference_memories": memory.preferences(u["id"])}
@app.put("/api/memory/preferences")
def prefs_put(b: Prefs, u=U):
    for k in ("response_style", "language", "custom_instructions"):
        v = getattr(b, k)
        if v is not None: memory.set_setting(u["id"], k, v)
    auth.audit(u["id"], "preferences_update", ",".join(k for k in ("response_style", "language", "custom_instructions") if getattr(b, k) is not None)); return prefs_get(u)
@app.get("/api/memory/context")
def mem_context(q: str = "", conversation_id: int | None = None, u=U):
    """Short-term context inspection: exactly what would be sent to the model for this query (preferences, recalled memories, project, history size)."""
    if conversation_id: _conv(conversation_id, u["id"])
    msgs, parts = engine.build_context(conversation_id, u["id"], q or " ")
    return {**parts, "system_prompt_chars": len(msgs[0]["content"]), "history_chars": sum(len(m["content"]) for m in msgs[1:])}
@app.get("/api/memory/export")
def mem_export(u=U):
    return Response(json.dumps({"exported": now(), "memories": [{k: m[k] for k in ("id", "body", "kind", "project_id", "created")} for m in memory.list_all(u["id"])]}, indent=2), media_type="application/json", headers={"Content-Disposition": 'attachment; filename="nexora-memories.json"'})
class SettingsIn(BaseModel): memory_enabled: bool | None = None
@app.get("/api/settings")
def get_settings(u=U): return {"memory_enabled": memory.enabled(u["id"])}
@app.put("/api/settings")
def put_settings(b: SettingsIn, u=U):
    if b.memory_enabled is not None: memory.set_setting(u["id"], "memory_enabled", "true" if b.memory_enabled else "false"); auth.audit(u["id"], "settings", f"memory_enabled={b.memory_enabled}")
    return get_settings(u)

# ---- history ----
@app.get("/api/tasks")
def tasks(u=U): return rows("SELECT id,conv_id,intent,status,created FROM tasks WHERE user_id=? ORDER BY id DESC LIMIT 100", (u["id"],))
@app.get("/api/notes")
def notes(u=U): return rows("SELECT * FROM notes WHERE user_id=? ORDER BY id", (u["id"],))
@app.get("/api/usage")
def usage(u=U):
    return rows("SELECT provider,model,COUNT(*) calls,SUM(prompt_tokens) prompt_tokens,SUM(completion_tokens) completion_tokens "
                "FROM usage WHERE user_id=? GROUP BY provider,model", (u["id"],))

# ---- code execution sandbox (Bubblewrap; see SECURITY.md) ----
class SandboxRun(BaseModel):
    approve: bool; language: str; files: dict[str, str]; file: str | None = None; mode: str = "run"
    args: list[str] = Field(default_factory=list, max_length=10); stdin: str = Field("", max_length=64_000); timeout: int = Field(10, ge=1, le=60)
@app.get("/api/sandbox")
def sandbox_status(u=U):
    s = sandbox.status(); return {k: s[k] for k in ("available", "backend", "reason", "languages", "limits", "run_as_uid", "selftest")}
@app.post("/api/sandbox/run")
def sandbox_run(b: SandboxRun, u=U):
    if not b.approve: raise HTTPException(422, "execution must be approved explicitly: send approve=true")
    try: res = sandbox.execute(b.files, b.language, b.mode, b.file, b.args, b.stdin, b.timeout)
    except sandbox.SandboxUnavailable as e: raise HTTPException(503, str(e))
    except sandbox.Busy as e: raise HTTPException(429, str(e))
    except ValueError as e: raise HTTPException(422, str(e))
    auth.audit(u["id"], "sandbox_run", f"{b.language}/{b.mode} -> {res['status']} in {res['duration_ms']}ms"); return res


@app.get("/api/database/status")
def database_status(u=U):
    try: return {"status":"ok",**db_info()}
    except Exception as e: raise HTTPException(503,f"database health check failed: {type(e).__name__}")
