"""HTTP hardening: general + per-user rate limiting, security headers, optional CORS allow-list, safe error handling, upload validation.

Honest limits: the rate limiter is in-process (each worker process keeps its own counters); behind several workers or a load balancer use a
reverse-proxy limiter as well. Client IPs come from the TCP peer unless NEXORA_TRUST_PROXY=true (then the first X-Forwarded-For hop)."""
import hashlib, io, json, logging, os, re, secrets, threading, time, zipfile
from . import deploy as _deploy
from collections import defaultdict, deque

log = logging.getLogger("nexora.security")

def _env_int(name, default):
    try: return int(os.environ.get(name, default))
    except ValueError: return default

class Limiter:
    def __init__(self): self.hits = defaultdict(deque); self.lock = threading.Lock()
    def check(self, key, limit, window=60.0):
        """-> (allowed, retry_after_seconds)."""
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > window: q.popleft()
            if len(q) >= limit: return False, max(1, int(window - (now - q[0])) + 1)
            q.append(now)
            if len(self.hits) > 20000:   # bound memory under key-spraying
                for k in [k for k, v in self.hits.items() if not v or now - v[-1] > window][:10000]: self.hits.pop(k, None)
            return True, 0
    def reset(self):
        with self.lock: self.hits.clear()
LIMITER = Limiter()
MAINTENANCE = False   # set during a live restore: every API call except /api/health gets a 503

def client_ip_header():
    """Name (lower case) of a request header that a TRUSTED edge sets to the real client address, or ''. On Render use cf-connecting-ip: Render's traffic passes
    through Cloudflare, which overwrites that header, whereas the left-most X-Forwarded-For value can be forged by the client (Render appends to it)."""
    return os.environ.get("NEXORA_CLIENT_IP_HEADER", "").strip().lower()

def _valid_ip(v):
    import ipaddress
    try: ipaddress.ip_address(v); return True
    except ValueError: return False

def client_ip(scope):
    hdr = client_ip_header()
    if hdr:   # explicit trusted header; a missing or malformed value falls back to the TCP peer (strict, never a client-controlled string)
        want = hdr.encode("latin-1", "ignore")
        for k, v in scope.get("headers", []):
            if k.lower() == want:
                val = v.decode("latin-1").split(",")[0].strip()
                if _valid_ip(val): return val[:64]
                break
        c = scope.get("client"); return c[0] if c else "unknown"
    if os.environ.get("NEXORA_TRUST_PROXY", "false").lower() == "true":
        for k, v in scope.get("headers", []):
            if k == b"x-forwarded-for": return v.decode("latin-1").split(",")[0].strip()[:64]
    c = scope.get("client"); return c[0] if c else "unknown"

HEAVY = re.compile(r"^/api/(conversations/\d+/(messages|stream|regenerate)|agents/(run|jobs)|research|sandbox/run|documents/(\d+/(ask|summarize|extract)|compare|upload)|websites/generate|devbuild|code/.*/(ai|test|run)|data/.*/ai-analysis|tools/.*/execute|providers/test.*)")

class SecurityMiddleware:
    """Pure ASGI (does not buffer or interfere with streaming responses)."""
    def __init__(self, app): self.app = app
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http": return await self.app(scope, receive, send)
        path, method = scope["path"], scope["method"]
        if MAINTENANCE and path.startswith("/api/") and path != "/api/health":
            body = json.dumps({"detail": "maintenance: a database restore is in progress; retry in a moment"}).encode()
            await send({"type": "http.response.start", "status": 503, "headers": [(b"content-type", b"application/json"), (b"retry-after", b"5"), (b"content-length", str(len(body)).encode())]})
            return await send({"type": "http.response.body", "body": body})
        if path.startswith("/api/") and path != "/api/health" and method != "OPTIONS":
            ip = client_ip(scope); hdrs = dict(scope.get("headers", []))
            if hdrs.get(b"authorization"): _deploy.touch()    # signed-in activity keeps the background loops (and so the database) awake; anonymous noise does not
            tok = hdrs.get(b"authorization", b"").decode("latin-1")
            checks = [(f"g:{ip}", _env_int("NEXORA_RATE_LIMIT", 600))]
            if path in ("/api/auth/login", "/api/auth/register"): checks.append((f"a:{ip}", _env_int("NEXORA_AUTH_RATE_LIMIT", 30)))
            if method in ("POST", "PUT") and HEAVY.match(path):
                checks.append((f"h:{hashlib.sha256((tok or ip).encode()).hexdigest()[:16]}", _env_int("NEXORA_HEAVY_RATE_LIMIT", 120)))
            for key, limit in checks:
                ok, retry = LIMITER.check(key, limit)
                if not ok:
                    body = json.dumps({"detail": "rate limit exceeded; slow down and retry later"}).encode()
                    await send({"type": "http.response.start", "status": 429, "headers": [(b"content-type", b"application/json"), (b"retry-after", str(retry).encode()), (b"content-length", str(len(body)).encode())]})
                    return await send({"type": "http.response.body", "body": body})
        async def send_wrapped(msg):
            if msg["type"] == "http.response.start":
                h = msg.setdefault("headers", []); have = {k.lower() for k, _ in h}
                add = [(b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer"), (b"cross-origin-opener-policy", b"same-origin"),
                       (b"permissions-policy", b"camera=(), microphone=(), geolocation=()")]
                if not path.startswith("/preview/"): add.append((b"x-frame-options", b"DENY"))
                if path.startswith("/api/"): add.append((b"cache-control", b"no-store"))
                if os.environ.get("NEXORA_HSTS", "false").lower() == "true": add.append((b"strict-transport-security", b"max-age=31536000"))   # only behind HTTPS (Render terminates TLS)
                h.extend(x for x in add if x[0] not in have)
            await send(msg)
        await self.app(scope, receive, send_wrapped)

APP_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; "
           "connect-src 'self'; frame-src 'self' blob:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")

def cors_origins():
    """Explicit allow-list only (NEXORA_CORS_ORIGINS=https://a.example,https://b.example). '*' is refused. Default: no CORS (same-origin)."""
    out = [o.strip().rstrip("/") for o in os.environ.get("NEXORA_CORS_ORIGINS", "").split(",") if o.strip()]
    if any(o == "*" for o in out): raise RuntimeError("NEXORA_CORS_ORIGINS must list explicit origins; '*' is not allowed")
    return out

# ---------------- uploads ----------------
class UploadError(ValueError): pass
_WIN_RESERVED = {"con", "prn", "aux", "nul", *{f"com{i}" for i in range(1, 10)}, *{f"lpt{i}" for i in range(1, 10)}}
def safe_name(name: str, default="upload") -> str:
    n = re.split(r"[\\/]", name or "")[-1]
    n = re.sub(r"[\x00-\x1f<>:\"|?*]", "", n).strip().strip(".")
    n = n[:200]
    if not n or n.split(".")[0].lower() in _WIN_RESERVED: n = default + ("." + n.rsplit(".", 1)[-1] if "." in n else "")
    return n

def sniff(raw: bytes) -> str:
    """Content-based type detection (the extension is never trusted)."""
    h = raw[:16]
    if h.startswith(b"%PDF-"): return "pdf"
    if h.startswith(b"\x89PNG\r\n\x1a\n"): return "png"
    if h[:3] == b"\xff\xd8\xff": return "jpeg"
    if h[:6] in (b"GIF87a", b"GIF89a"): return "gif"
    if h[:4] == b"RIFF" and raw[8:12] == b"WEBP": return "webp"
    if h[:2] == b"BM": return "bmp"
    if h[:4] in (b"II*\x00", b"MM\x00*"): return "tiff"
    if h[:4] == b"PK\x03\x04": return "zip"
    if h[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1": return "ole"
    sample = raw[:8192]
    if b"\x00" in sample: return "binary"
    import codecs
    try: codecs.getincrementaldecoder("utf-8")().decode(sample, final=len(raw) <= 8192); return "text"   # a multibyte char cut at the sniff boundary is fine
    except UnicodeDecodeError: pass
    return "binary"

def check_ooxml(raw: bytes, expect_prefix: str, max_uncompressed=120 * 1024 * 1024, max_entries=3000, max_ratio=250):
    """Zip-bomb / traversal / macro screening for DOCX & XLSX containers. Raises UploadError."""
    try: z = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile: raise UploadError("file is not a valid Office document (corrupt zip container)")
    infos = z.infolist()
    if len(infos) > max_entries: raise UploadError("document container has too many entries")
    total = 0
    for i in infos:
        if i.filename.startswith(("/", "\\")) or ".." in re.split(r"[\\/]", i.filename): raise UploadError("document container contains an unsafe path")
        total += i.file_size
        if i.compress_size and i.file_size / max(i.compress_size, 1) > max_ratio and i.file_size > 1_000_000: raise UploadError("document container has a suspicious compression ratio")
        if i.flag_bits & 0x1: raise UploadError("encrypted Office documents are not supported")
    if total > max_uncompressed: raise UploadError("document expands beyond the allowed size")
    names = {i.filename for i in infos}
    if any(n.lower().endswith("vbaproject.bin") for n in names): raise UploadError("macro-enabled documents are rejected")
    if not any(n.startswith(expect_prefix) for n in names): raise UploadError("file extension does not match its content")
    return True
