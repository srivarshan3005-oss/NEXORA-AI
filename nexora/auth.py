"""Accounts, PBKDF2 password hashing, server-side sessions, login throttling, audit log."""
import hashlib, hmac, os, secrets, time
from fastapi import Depends, Header, HTTPException, Request
from .core import run, rows, now

_fails = {}
SESSION_DAYS = lambda: max(1, int(os.environ.get("NEXORA_SESSION_DAYS", "7") or 7))
IDLE_HOURS = lambda: max(0, int(os.environ.get("NEXORA_SESSION_IDLE_HOURS", "0") or 0))   # 0 = no idle timeout
SCHEME = "pbkdf2_sha256"
LEGACY_ITERATIONS = 200_000          # hashes written before 0.7.0-update were "<salt hex>$<hash hex>" at this cost
def iterations():
    """Current PBKDF2-HMAC-SHA256 cost (OWASP 2023 guidance: 600,000). NEXORA_PBKDF2_ITERATIONS may raise it, never below the legacy cost."""
    try: n = int(os.environ.get("NEXORA_PBKDF2_ITERATIONS", "600000"))
    except ValueError: n = 600_000
    return min(max(n, LEGACY_ITERATIONS), 5_000_000)
def _derive(pw, salt, n): return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, n).hex()
def hash_pw(pw, salt=None, n=None):
    """-> 'pbkdf2_sha256$<iterations>$<salt hex>$<hash hex>' (self-describing so the cost can be raised again later)."""
    salt = salt or os.urandom(16); n = n or iterations()
    return f"{SCHEME}${n}${salt.hex()}${_derive(pw, salt, n)}"
def _parse(stored):
    """-> (iterations, salt bytes, hash hex) for both formats, or None when the stored value is malformed."""
    try:
        parts = (stored or "").split("$")
        if len(parts) == 2: return LEGACY_ITERATIONS, bytes.fromhex(parts[0]), parts[1]                          # legacy: salt$hash
        if len(parts) == 4 and parts[0] == SCHEME and 1 <= int(parts[1]) <= 10_000_000: return int(parts[1]), bytes.fromhex(parts[2]), parts[3]
    except ValueError: pass
    return None
def check_pw(pw, stored):
    p = _parse(stored)
    if p is None: return False
    n, salt, h = p
    return hmac.compare_digest(_derive(pw, salt, n), h)
def needs_rehash(stored):
    """True for legacy hashes and for hashes below the current cost; call only after check_pw succeeded."""
    p = _parse(stored); return p is not None and (len(stored.split("$")) == 2 or p[0] < iterations())
_DUMMY = None
def burn_time(pw):
    """Unknown username: spend the same hashing time as a real check so login timing does not reveal which usernames exist."""
    global _DUMMY
    if _DUMMY is None: _DUMMY = hash_pw("nexora-dummy-password")
    check_pw(pw, _DUMMY)
def _recent_failures(detail, seconds=900):
    cut = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - seconds))
    return rows("SELECT COUNT(*) n FROM audit WHERE action='login_failed' AND detail=? AND created>=?", (detail, cut))[0]["n"]
def throttle(k, ip=""):
    """Fast in-memory throttle (5 failures/minute per username) plus a persistent, restart-proof lockout derived from audit rows
    (15 failures per 15 minutes per username, 60 per 15 minutes per client address)."""
    _fails[k] = [t for t in _fails.get(k, []) if time.time() - t < 60]
    if len(_fails[k]) >= 5: raise HTTPException(429, "too many failed logins; try again in a minute")
    if _recent_failures(k) >= 15 or (ip and _recent_failures("ip:" + ip) >= 60):
        raise HTTPException(429, "too many failed logins; temporarily locked, try again in 15 minutes")
def fail(k): _fails.setdefault(k, []).append(time.time())
def audit(uid, action, detail=""):
    run("INSERT INTO audit(user_id,action,detail,created) VALUES(?,?,?,?)", (uid, action, detail[:300], now()))
def _th(t): return hashlib.sha256(t.encode()).hexdigest()  # only a hash of the token is stored
def new_session(u, ip="", ua=""):
    t = secrets.token_urlsafe(32)
    run("INSERT INTO sessions(token_hash,user_id,expires,created,last_used,ua,ip) VALUES(?,?,?,?,?,?,?)",
        (_th(t), u["id"], time.time() + SESSION_DAYS() * 86400, now(), now(), (ua or "")[:200], (ip or "")[:64]))
    run("DELETE FROM sessions WHERE expires<?", (time.time(),))   # opportunistic cleanup of expired sessions
    return {"token": t, "user": {"id": u["id"], "username": u["username"], "role": u["role"]}}
def user(authorization: str = Header(default="")):
    if not authorization.startswith("Bearer "): raise HTTPException(401, "authentication required")
    th = _th(authorization[7:])
    r = rows("SELECT u.id,u.username,u.role,s.last_used FROM sessions s JOIN users u ON u.id=s.user_id "
             "WHERE s.token_hash=? AND s.expires>?", (th, time.time()))
    if not r: raise HTTPException(401, "invalid or expired session")
    lu = r[0].pop("last_used", None)
    idle = IDLE_HOURS()
    if idle and lu:
        try:
            if time.time() - time.mktime(time.strptime(lu, "%Y-%m-%d %H:%M:%S")) > idle * 3600:
                run("DELETE FROM sessions WHERE token_hash=?", (th,)); raise HTTPException(401, "session expired due to inactivity")
        except ValueError: pass
    if not lu or lu[:16] != now()[:16]: run("UPDATE sessions SET last_used=? WHERE token_hash=?", (now(), th))   # at most one write per minute
    return dict(r[0], th=th)
def admin(u: dict = Depends(user)):
    if u["role"] != "admin": raise HTTPException(403, "admin only")
    return u

def change_password(uid, current, new, keep_th):
    r = rows("SELECT pw_hash FROM users WHERE id=?", (uid,))
    if not r or not check_pw(current, r[0]["pw_hash"]): raise HTTPException(403, "current password is incorrect")
    run("UPDATE users SET pw_hash=? WHERE id=?", (hash_pw(new), uid))
    run("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (uid, keep_th))   # every other device is signed out
def sessions_of(uid, keep_th):
    return [{"id": s["token_hash"][:12], "created": s["created"], "last_used": s["last_used"], "ip": s["ip"], "agent": s["ua"], "current": s["token_hash"] == keep_th}
            for s in rows("SELECT token_hash,created,last_used,ip,ua FROM sessions WHERE user_id=? AND expires>? ORDER BY created DESC", (uid, time.time()))]
