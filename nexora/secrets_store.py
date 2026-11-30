"""Server-side secret handling. Secrets are encrypted at rest (Fernet / AES-128-CBC + HMAC) with a key that never leaves the server.

Key source, in order: NEXORA_SECRET_KEY (a Fernet key) -> <data dir>/secret.key (created with owner-only permissions on first use).
Secrets are never returned by any API (only a `configured` boolean / last-4 mask is) and are never written to logs or audit rows.
Limitation: anyone with filesystem access to BOTH the database and the key file can decrypt. This is protection against database leaks
and accidental exposure, not against a compromised host."""
import os, stat
from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken
from .core import ROOT, E

class SecretError(Exception): pass
_fernet = None

def _key_path():
    return Path(E("NEXORA_DB", str(ROOT / "data" / "nexora.db"))).parent / "secret.key"

def _f():
    global _fernet
    if _fernet: return _fernet
    key = E("NEXORA_SECRET_KEY")
    if key:
        try: _fernet = Fernet(key.encode()); return _fernet
        except Exception: raise SecretError("NEXORA_SECRET_KEY is not a valid Fernet key (generate one with: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\")")
    p = _key_path(); p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f: f.write(Fernet.generate_key())
    try: os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)
    except OSError: pass
    _fernet = Fernet(p.read_bytes().strip()); return _fernet

def _key_bytes():
    key = E("NEXORA_SECRET_KEY")
    if key: return key.encode()
    _f(); return _key_path().read_bytes().strip()

def signing_key():
    """Derived HMAC key for short-lived signed URLs (e.g. website preview tokens); never the encryption key itself."""
    import hashlib
    return hashlib.sha256(b"nexora-url-signing:" + _key_bytes()).digest()

def reset_cache():
    global _fernet; _fernet = None

def encrypt(s: str) -> str: return _f().encrypt(s.encode()).decode()
def decrypt(t: str) -> str:
    try: return _f().decrypt(t.encode()).decode()
    except InvalidToken: raise SecretError("stored secret cannot be decrypted with the current key")
def mask(s: str) -> str: return ("…" + s[-4:]) if s and len(s) >= 8 else ("set" if s else "")
