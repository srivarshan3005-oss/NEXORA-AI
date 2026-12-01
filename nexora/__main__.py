import os, uvicorn
from pathlib import Path
_env = Path(__file__).resolve().parent.parent / ".env"
if _env.exists():  # minimal .env loader (real environment variables win)
    for _ln in _env.read_text().splitlines():
        _ln = _ln.strip()
        if _ln and not _ln.startswith("#") and "=" in _ln:
            _k, _v = _ln.split("=", 1); os.environ.setdefault(_k.strip(), _v.strip())
_prod = os.environ.get("NEXORA_ENV", "").strip().lower() == "production"
# Hosted (Render): bind all interfaces on the platform's $PORT. NEXORA_PORT still wins when set.
_host = os.environ.get("NEXORA_HOST") or ("0.0.0.0" if _prod else "127.0.0.1")
_port = int(os.environ.get("NEXORA_PORT") or os.environ.get("PORT") or 8000)
# uvicorn's X-Forwarded-For handling is OFF in production. Render sets FORWARDED_ALLOW_IPS=*, which would make uvicorn trust a client-supplied header and let anyone
# pick the "client address" the rate limiter and login lockout see. The app reads the real address itself (NEXORA_CLIENT_IP_HEADER, see nexora/security.py).
_proxy = os.environ.get("NEXORA_PROXY_HEADERS", "false" if _prod else "true").strip().lower() == "true"
uvicorn.run("nexora.main:app", host=_host, port=_port, proxy_headers=_proxy)
