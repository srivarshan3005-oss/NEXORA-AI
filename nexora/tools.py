"""Safe tools: calculator, time, notes, sandboxed workspace files."""
import ast, operator as op, time
from pathlib import Path
from .core import cfg, run, rows, now

class ToolError(Exception): pass
_OPS = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv, ast.Mod: op.mod, ast.Pow: op.pow}

def calc(expr):
    if len(expr) > 200: raise ToolError("expression too long")
    def ev(n):
        if isinstance(n, ast.Expression): return ev(n.body)
        if isinstance(n, ast.Constant) and type(n.value) in (int, float): return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and abs(b) > 100: raise ToolError("exponent too large")
            try: return _OPS[type(n.op)](a, b)
            except ZeroDivisionError: raise ToolError("division by zero")
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            return -ev(n.operand) if isinstance(n.op, ast.USub) else ev(n.operand)
        raise ToolError("unsupported expression")
    try: tree = ast.parse(expr.strip().replace("^", "**"), mode="eval")
    except SyntaxError: raise ToolError("invalid expression")
    v = ev(tree)
    return str(round(v, 10) if isinstance(v, float) else v)

def time_now(): return time.strftime("%A, %d %B %Y, %H:%M:%S (server local time)")

def note_add(text, uid):
    if not text.strip(): raise ToolError("empty note")
    return f"Saved note #{run('INSERT INTO notes(body,created,user_id) VALUES(?,?,?)', (text.strip(), now(), uid))}"

def notes_list(uid):
    r = rows("SELECT id,body,created FROM notes WHERE user_id=? ORDER BY id", (uid,))
    return "\n".join(f"#{n['id']} [{n['created']}] {n['body']}" for n in r) or "No notes yet."

MAX_WRITE = 200_000
def _safe(name, uid):  # each user gets a private directory; tool file operations are confined to <workspace>/<uid>/files so they can never touch project/document/data storage
    base = (Path(cfg()["workspace"]) / str(uid) / "files").resolve(); base.mkdir(parents=True, exist_ok=True)
    if not isinstance(name, str) or "\x00" in name or "\\" in name or ":" in name: raise ToolError("invalid file name")
    p = (base / name).resolve()
    if p != base and base not in p.parents: raise ToolError("path is outside the workspace")
    return p

def files_list(uid):
    base = _safe(".", uid); f = sorted(str(p.relative_to(base)) for p in base.rglob("*") if p.is_file())
    return "\n".join(f) or "Workspace is empty."

def file_read(name, uid):
    p = _safe(name, uid)
    if not p.is_file(): raise ToolError("file not found")
    return p.read_text(errors="replace")[:20000]

def file_delete(name, uid):
    p = _safe(name, uid)
    if not p.is_file(): raise ToolError("file not found")
    p.unlink(); return f"Deleted {name}"

def file_write(name, content, uid):
    if len(content) > MAX_WRITE: raise ToolError("content exceeds 200 KB")
    p = _safe(name, uid)
    if p.is_dir(): raise ToolError("a folder with that name exists")
    p.parent.mkdir(parents=True, exist_ok=True); p.write_text(content)
    return f"Wrote {len(content)} chars to {name}"

USER_TOOLS = {"note_add", "notes_list", "files_list", "file_read", "file_write"}
TOOLS = {"calc": (calc, "Safe arithmetic"), "time": (time_now, "Current date/time"),
         "note_add": (note_add, "Save a note"), "notes_list": (notes_list, "List notes"),
         "files_list": (files_list, "List workspace files"), "file_read": (file_read, "Read workspace file"),
         "file_write": (file_write, "Write workspace file")}
