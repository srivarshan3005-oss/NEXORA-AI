import os, uvicorn
from pathlib import Path
_env = Path(__file__).resolve().parent.parent / ".env"
if _env.exists():  # minimal .env loader (real environment variables win)
    for _ln in _env.read_text().splitlines():
        _ln = _ln.strip()
        if _ln and not _ln.startswith("#") and "=" in _ln:
            _k, _v = _ln.split("=", 1); os.environ.setdefault(_k.strip(), _v.strip())
uvicorn.run("nexora.main:app", host=os.environ.get("NEXORA_HOST", "127.0.0.1"), port=int(os.environ.get("NEXORA_PORT", "8000")))
