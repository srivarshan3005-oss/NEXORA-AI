"""Tools Registry: typed (JSON-Schema from pydantic), permission-controlled tools with approval gates, timeouts, rate limits, output caps and an audit log.

Policy: a tool runs only if (admin global switch ON) AND (user switch ON) AND (approval given when the tool requires it). Every call - allowed, denied, failed or
timed out - is written to `tool_audit` (arguments are summarised and truncated; file contents and secrets are never stored).
Timeouts: handlers run in worker threads; on timeout the caller gets 504 immediately but a Python thread cannot be force-killed, so handlers are bounded
by design (network/file limits). Code execution is delegated to the fail-closed OS sandbox and is the only tool that runs untrusted code."""
from __future__ import annotations
import json, threading, time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
from dataclasses import dataclass, field
from typing import Any, Callable
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from . import auth, bgtasks, coding, dataint, docstudio, sandbox, security, studios, tools as legacy
from .auth import admin, user
from .core import now, rows, run
from .research import providers as search_providers

router = APIRouter(prefix="/api/tools", tags=["tools"])
MAX_OUTPUT = 200_000
class Args(BaseModel): model_config = ConfigDict(extra="forbid")

@dataclass
class Tool:
    name: str; description: str; category: str; permission: str; args: type[Args]; fn: Callable[[dict, Any], Any]
    approval: bool = False; timeout: int = 15; rate: int = 60; default_enabled: bool = True; legacy: bool = False
REG: dict[str, Tool] = {}
def tool(name, description, category, permission, args, **kw):
    def deco(fn): REG[name] = Tool(name, description, category, permission, args, fn, **kw); return fn
    return deco
def _uid(u): return u["id"]
def _http(fn, *a, **k):
    try: return fn(*a, **k)
    except HTTPException as e: raise legacy.ToolError(str(e.detail))

# ---- calculator / time ----
class CalcA(Args): expression: str = Field(min_length=1, max_length=200)
@tool("calc", "Safe arithmetic (+ - * / % ** and parentheses)", "utility", "read", CalcA, legacy=True)
def t_calc(a, u): return legacy.calc(a["expression"])
class TimeA(Args): timezone: str | None = Field(None, max_length=64, description="IANA name, e.g. Europe/Berlin; default is the server's local time")
@tool("time", "Current date and time, optionally in an IANA time zone", "utility", "read", TimeA, legacy=True)
def t_time(a, u):
    if not a.get("timezone"): return legacy.time_now()
    from datetime import datetime
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(a["timezone"])).strftime("%A, %d %B %Y, %H:%M:%S %Z (UTC%z)")
    except Exception: raise legacy.ToolError("unknown time zone (on Windows the 'tzdata' package must be installed)")
# ---- notes ----
class NoteA(Args): text: str = Field(min_length=1, max_length=4000)
@tool("note_add", "Save a note", "notes", "write", NoteA, legacy=True)
def t_note_add(a, u): return legacy.note_add(a["text"], _uid(u))
class NoneA(Args): pass
@tool("notes_list", "List your notes", "notes", "read", NoneA, legacy=True)
def t_notes_list(a, u): return legacy.notes_list(_uid(u))
class NoteSearchA(Args): query: str = Field(min_length=1, max_length=200)
@tool("note_search", "Search your notes (substring)", "notes", "read", NoteSearchA)
def t_note_search(a, u): return [{"id": n["id"], "body": n["body"], "created": n["created"]} for n in rows("SELECT id,body,created FROM notes WHERE user_id=? AND body LIKE ? ORDER BY id DESC LIMIT 50", (_uid(u), f"%{a['query']}%"))]
class NoteDelA(Args): id: int = Field(ge=1)
@tool("note_delete", "Delete one of your notes", "notes", "write", NoteDelA, approval=True)
def t_note_del(a, u):
    if not rows("SELECT 1 FROM notes WHERE id=? AND user_id=?", (a["id"], _uid(u))): raise legacy.ToolError("note not found")
    run("DELETE FROM notes WHERE id=? AND user_id=?", (a["id"], _uid(u))); return f"Deleted note #{a['id']}"
# ---- workspace files (confined to <workspace>/<uid>/files) ----
@tool("files_list", "List files in your tool workspace", "files", "read", NoneA, legacy=True)
def t_files_list(a, u): return legacy.files_list(_uid(u))
class PathA(Args): name: str = Field(min_length=1, max_length=200)
@tool("file_read", "Read a text file from your tool workspace", "files", "read", PathA, legacy=True)
def t_file_read(a, u): return legacy.file_read(a["name"], _uid(u))
class WriteA(Args): name: str = Field(min_length=1, max_length=200); content: str = Field(max_length=200_000)
@tool("file_write", "Write a text file in your tool workspace", "files", "write", WriteA, approval=True, legacy=True)
def t_file_write(a, u): return legacy.file_write(a["name"], a["content"], _uid(u))
@tool("file_delete", "Delete a file from your tool workspace", "files", "write", PathA, approval=True)
def t_file_delete(a, u): return legacy.file_delete(a["name"], _uid(u))
# ---- documents ----
class DocSearchA(Args): query: str = Field(min_length=1, max_length=200)
@tool("document_search", "Substring search across your uploaded documents", "documents", "read", DocSearchA, legacy=True)
def t_doc_search(a, u):
    q = a["query"]; out = []
    for d in rows("SELECT id,name,content FROM documents WHERE user_id=?", (_uid(u),)):
        i = (d["content"] or "").lower().find(q.lower())
        if i >= 0: out.append({"id": d["id"], "name": d["name"], "snippet": d["content"][max(0, i - 80): i + len(q) + 80]})
    return out
class DocRetrA(Args): query: str = Field(min_length=1, max_length=500); k: int = Field(5, ge=1, le=15); document_ids: list[int] | None = Field(None, max_length=50)
@tool("document_retrieve", "Semantic passage retrieval with page/section references (reports whether search was semantic or lexical)", "documents", "read", DocRetrA, timeout=60)
def t_doc_retrieve(a, u):
    r = docstudio.retrieve(_uid(u), a["query"], a.get("document_ids"), a["k"])
    for x in r["results"]: x["locator"] = docstudio._locator(x)
    return r
class DocExtractA(Args): document_id: int = Field(ge=1); page: int | None = Field(None, ge=1); include_tables: bool = False
@tool("document_extract", "Return the already-extracted text (and optionally tables) of one of your documents", "documents", "read", DocExtractA)
def t_doc_extract(a, u):
    d = rows("SELECT name,kind,extract_status,extract_note,tables_json,meta FROM documents WHERE id=? AND user_id=?", (a["document_id"], _uid(u)))
    if not d: raise legacy.ToolError("document not found")
    d = d[0]; pg = rows("SELECT page,text FROM doc_pages WHERE document_id=? AND user_id=?" + (" AND page=?" if a.get("page") else "") + " ORDER BY page LIMIT 100", (a["document_id"], _uid(u)) + ((a["page"],) if a.get("page") else ()))
    out = {"name": d["name"], "kind": d["kind"], "extract_status": d["extract_status"], "extract_note": d["extract_note"], "pages": [{"page": p["page"], "text": p["text"][:20000]} for p in pg]}
    if a.get("include_tables"): out["tables"] = json.loads(d["tables_json"] or "[]")[:10]
    return out
# ---- web search ----
class WebA(Args): query: str = Field(min_length=2, max_length=300); count: int = Field(5, ge=1, le=10); provider: str = Field("duckduckgo-html", pattern=r"^(duckduckgo-html|brave-search-api)$")
@tool("web_search", "Public web search (results are untrusted text; no pages are fetched)", "network", "network", WebA, timeout=25, rate=20)
def t_web(a, u):
    try: res = search_providers.get_provider(a["provider"]).search(a["query"], a["count"])
    except search_providers.SearchError as e: raise legacy.ToolError(str(e)[:300])
    return [{"title": r.title, "url": r.url, "snippet": r.snippet, "provider": r.provider} for r in res]
# ---- data analysis ----
class DataA(Args): dataset_id: str = Field(pattern=r"^[a-f0-9]{32}$"); action: str = Field(pattern=r"^(preview|stats|quality|correlations)$"); limit: int = Field(20, ge=1, le=100)
@tool("data_analyze", "Analyse one of your datasets: preview, stats, quality or correlations (computed from the real rows)", "data", "read", DataA, timeout=30)
def t_data(a, u):
    try: t = dataint.load(_uid(u), a["dataset_id"])
    except FileNotFoundError: raise legacy.ToolError("dataset not found")
    if a["action"] == "preview": return {"headers": t.headers, "types": t.types, "rows": [[dataint._jsonable(v) for v in r] for r in t.rows[:a["limit"]]], "total_rows": len(t.rows)}
    if a["action"] == "stats": return {"rows": len(t.rows), "columns": [dataint.col_stats(t, h) for h in t.headers]}
    if a["action"] == "quality": return dataint.quality(t)
    return dataint.correlations(t)["pairs"]
# ---- project management ----
@tool("project_list", "List your coding projects", "projects", "read", NoneA)
def t_proj_list(a, u): return rows("SELECT id,name,description,updated FROM projects WHERE user_id=? AND kind='code' ORDER BY updated DESC", (_uid(u),))
class ProjCreateA(Args): name: str = Field(min_length=1, max_length=100); description: str = Field("", max_length=1000); template: str = Field("empty", pattern=r"^(empty|python|node)$")
@tool("project_create", "Create a coding project", "projects", "write", ProjCreateA)
def t_proj_create(a, u):
    pid = run("INSERT INTO projects(user_id,name,description,kind,created,updated) VALUES(?,?,?,?,?,?)", (_uid(u), a["name"].strip(), a["description"], "code", now(), now()))
    for rel, content in coding.TEMPLATES[a["template"]].items(): _http(coding.write_file, _uid(u), pid, rel, content.replace("@@NAME@@", a["name"].strip()), "template")
    return {"id": pid, "name": a["name"]}
class ProjIdA(Args): project_id: int = Field(ge=1)
@tool("project_tree", "List the files of one of your coding projects", "projects", "read", ProjIdA)
def t_proj_tree(a, u): return _http(coding.tree, _uid(u), a["project_id"])
class ProjFileA(Args): project_id: int = Field(ge=1); path: str = Field(max_length=200)
@tool("project_read_file", "Read a file from one of your coding projects", "projects", "read", ProjFileA)
def t_proj_read(a, u):
    proj, root = _http(coding._root, _uid(u), a["project_id"]); p = _http(coding._safe, root, a["path"])
    if not p.is_file(): raise legacy.ToolError("file not found")
    t = coding._text(p)
    if t is None: raise legacy.ToolError("binary file")
    return t[:50000]
@tool("website_projects", "List your saved website projects", "projects", "read", NoneA, legacy=True)
def t_sites(a, u): return studios.website_list(_uid(u))
# ---- task management ----
@tool("task_list", "List your recent chat task records", "tasks", "read", NoneA, legacy=True)
def t_task_list(a, u): return rows("SELECT id,conv_id,intent,status,created FROM tasks WHERE user_id=? ORDER BY id DESC LIMIT 100", (_uid(u),))
class BgCreateA(Args): kind: str = Field(max_length=50); params: dict = Field(default_factory=dict)
@tool("task_create", "Start a background task (see /api/background/kinds)", "tasks", "write", BgCreateA)
def t_bg_create(a, u): return _http(bgtasks.create, _uid(u), u["role"], a["kind"], a["params"])
class BgIdA(Args): task_id: int = Field(ge=1)
@tool("task_status", "Status, progress and result of a background task", "tasks", "read", BgIdA)
def t_bg_status(a, u): return _http(lambda: bgtasks._pub(bgtasks._get(_uid(u), a["task_id"]), True))
@tool("task_cancel", "Cancel a background task", "tasks", "write", BgIdA, approval=True)
def t_bg_cancel(a, u): return _http(bgtasks.control, _uid(u), a["task_id"], "cancel")
# ---- isolated code execution ----
class CodeA(Args):
    language: str = Field(pattern=r"^(python|node)$"); files: dict[str, str] = Field(min_length=1, max_length=20); file: str = Field(max_length=200)
    args: list[str] = Field(default_factory=list, max_length=10); stdin: str = Field("", max_length=64000); timeout: int = Field(10, ge=1, le=60)
@tool("isolated_code_execution", "Run code inside the OS-level sandbox (no network, no host files, resource-limited). Disabled if isolation is unavailable - never falls back.", "code", "execute", CodeA, approval=True, timeout=90, rate=10)
def t_code(a, u):
    try: return sandbox.execute(a["files"], a["language"], "run", a["file"], a["args"], a["stdin"], a["timeout"])
    except sandbox.SandboxUnavailable as e: raise HTTPException(503, f"Code execution is disabled on this server: {e}")
    except sandbox.Busy as e: raise HTTPException(429, str(e))
    except ValueError as e: raise legacy.ToolError(str(e))

# ---------------------------------------------------------------- policy, execution, audit
def _global_enabled(name):
    r = rows("SELECT value FROM app_settings WHERE key=?", (f"tool_disabled:{name}",)); return not (r and r[0]["value"] == "true")
def _user_enabled(uid, t):
    r = rows("SELECT enabled FROM tool_permissions WHERE user_id=? AND tool=?", (uid, t.name)); return bool(r[0]["enabled"]) if r else t.default_enabled
def _summary(name, args):
    d = {k: ("<omitted>" if k in ("content", "stdin") or (k == "files") else (str(v)[:120])) for k, v in args.items()}; return json.dumps(d)[:300]
def _audit(uid, name, status, ms, args, err=None):
    run("INSERT INTO tool_audit(user_id,tool,status,duration_ms,input_summary,error,created) VALUES(?,?,?,?,?,?,?)", (uid, name, status, ms, _summary(name, args or {}), (err or "")[:300] or None, now()))
_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="nexora-tool"); _slots = threading.BoundedSemaphore(16)

def catalog(u):
    out = []
    for t in REG.values():
        ge, ue = _global_enabled(t.name), _user_enabled(u["id"], t)
        out.append({"name": t.name, "description": t.description, "category": t.category, "permission": t.permission, "approval_required": t.approval, "enabled": ge and ue, "user_enabled": ue, "globally_enabled": ge,
                    "timeout_s": t.timeout, "rate_limit_per_min": t.rate, "input_schema": t.args.model_json_schema(), "legacy_name": t.legacy})
    return out

def execute(u, name, arguments, approved=False):
    t = REG.get(name)
    if not t: raise HTTPException(404, "tool not found")
    uid = _uid(u); args = arguments or {}; t0 = time.monotonic(); ms = lambda: int((time.monotonic() - t0) * 1000)
    if not _global_enabled(name): _audit(uid, name, "denied", 0, args, "disabled by administrator"); raise HTTPException(403, "this tool has been disabled by an administrator")
    if not _user_enabled(uid, t): _audit(uid, name, "denied", 0, args, "disabled by user"); raise HTTPException(403, "this tool is disabled in your tool permissions")
    try: parsed = t.args.model_validate(args).model_dump(exclude_none=False)
    except ValidationError as e:
        msg = "; ".join(f"{'.'.join(map(str, x['loc'])) or 'arguments'}: {x['msg']}" for x in e.errors()[:5]); _audit(uid, name, "invalid", 0, args, msg); raise HTTPException(422, "invalid arguments: " + msg)
    if t.approval and not approved: _audit(uid, name, "denied", 0, args, "approval required"); raise HTTPException(422, f"{name} requires explicit approval (send approved=true)")
    ok, retry = security.LIMITER.check(f"tool:{uid}:{name}", t.rate)
    if not ok: _audit(uid, name, "denied", 0, args, "rate limited"); raise HTTPException(429, f"rate limit for {name} exceeded; retry in {retry}s")
    if not _slots.acquire(blocking=False): raise HTTPException(429, "too many tool executions in progress")
    fut = _pool.submit(t.fn, parsed, u)
    try: result = fut.result(timeout=t.timeout)
    except FutTimeout: _audit(uid, name, "timeout", ms(), args, f"exceeded {t.timeout}s"); fut.add_done_callback(lambda f: _slots.release()); raise HTTPException(504, f"{name} timed out after {t.timeout}s")
    except legacy.ToolError as e: _slots.release(); _audit(uid, name, "error", ms(), args, str(e)); raise HTTPException(422, str(e))
    except HTTPException as e: _slots.release(); _audit(uid, name, "error", ms(), args, str(e.detail)); raise
    except Exception as e: _slots.release(); _audit(uid, name, "error", ms(), args, f"{type(e).__name__}"); raise HTTPException(500, f"{name} failed unexpectedly")
    _slots.release(); truncated = False
    if len(json.dumps(result, default=str)) > MAX_OUTPUT:
        truncated = True; result = (result[:MAX_OUTPUT] if isinstance(result, str) else {"truncated_preview": json.dumps(result, default=str)[:MAX_OUTPUT]})
    _audit(uid, name, "completed", ms(), args); auth.audit(uid, "tool_execute", f"{name} {ms()}ms")
    return {"tool": name, "result": result, "duration_ms": ms(), "status": "completed", "truncated": truncated}

# ---------------------------------------------------------------- API
class Exec(BaseModel): arguments: dict = Field(default_factory=dict); approved: bool = False
class UserPerm(BaseModel): enabled: bool
class GlobalPerm(BaseModel): enabled: bool
@router.get("")
def list_tools(u=Depends(user)): return catalog(u)
@router.get("/audit")
def audit_log(limit: int = 100, tool: str | None = None, all: bool = False, u=Depends(user)):
    q, a = "SELECT id,user_id,tool,status,duration_ms,input_summary,error,created FROM tool_audit WHERE 1=1", []
    if not (all and u["role"] == "admin"): q += " AND user_id=?"; a.append(u["id"])
    if tool: q += " AND tool=?"; a.append(tool)
    return {"entries": rows(q + f" ORDER BY id DESC LIMIT {min(max(limit, 1), 500)}", a)}
@router.put("/{name}/permission")
def set_user_permission(name: str, b: UserPerm, u=Depends(user)):
    if name not in REG: raise HTTPException(404, "tool not found")
    if rows("SELECT 1 FROM tool_permissions WHERE user_id=? AND tool=?", (u["id"], name)): run("UPDATE tool_permissions SET enabled=? WHERE user_id=? AND tool=?", (int(b.enabled), u["id"], name))
    else: run("INSERT INTO tool_permissions(user_id,tool,enabled) VALUES(?,?,?)", (u["id"], name, int(b.enabled)))
    auth.audit(u["id"], "tool_permission", f"{name}={b.enabled}"); return next(x for x in catalog(u) if x["name"] == name)
@router.put("/{name}/policy")
def set_global_policy(name: str, b: GlobalPerm, a=Depends(admin)):
    if name not in REG: raise HTTPException(404, "tool not found")
    key = f"tool_disabled:{name}"
    if rows("SELECT 1 FROM app_settings WHERE key=?", (key,)): run("UPDATE app_settings SET value=?,updated=? WHERE key=?", ("false" if b.enabled else "true", now(), key))
    else: run("INSERT INTO app_settings(key,value,secret,updated) VALUES(?,?,0,?)", (key, "false" if b.enabled else "true", now()))
    auth.audit(a["id"], "tool_policy", f"{name} enabled={b.enabled}"); return next(x for x in catalog(a) if x["name"] == name)
@router.post("/{name}/execute")
def execute_ep(name: str, b: Exec, u=Depends(user)): return execute(u, name, b.arguments, b.approved)
