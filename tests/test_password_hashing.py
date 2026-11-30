"""Password hashing: PBKDF2-HMAC-SHA256 at the current cost for new hashes, legacy 200k-iteration hashes keep working and are upgraded on login."""
import hashlib, os, pytest
from test_app import c, A
from nexora import auth, core

def legacy_hash(pw, salt=b"\x01" * 16):   # independent re-implementation of the pre-upgrade format "<salt hex>$<hash hex>" (200,000 iterations)
    return salt.hex() + "$" + hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000).hex()

def mkuser(name, stored):
    core.run("INSERT INTO users(username,pw_hash,role,created) VALUES(?,?,?,?)", (name, stored, "user", "2026-01-01 00:00:00"))
    return core.rows("SELECT id FROM users WHERE username=?", (name,))[0]["id"]
def stored(name): return core.rows("SELECT pw_hash FROM users WHERE username=?", (name,))[0]["pw_hash"]
def login(name, pw): return c.post("/api/auth/login", json=dict(username=name, password=pw))

def test_new_hashes_are_self_describing_salted_and_at_least_600k_iterations():
    h1, h2 = auth.hash_pw("correct horse"), auth.hash_pw("correct horse")
    scheme, n, salt, digest = h1.split("$")
    assert scheme == "pbkdf2_sha256" and int(n) >= 600_000 and len(bytes.fromhex(salt)) == 16 and h1 != h2
    assert auth.check_pw("correct horse", h1) and not auth.check_pw("correct horsf", h1)

def test_legacy_hashes_still_verify_and_are_flagged_for_upgrade():
    old = legacy_hash("password123")
    assert auth.check_pw("password123", old) and not auth.check_pw("password124", old)
    assert auth.needs_rehash(old) and not auth.needs_rehash(auth.hash_pw("x"))
    assert auth.needs_rehash(auth.hash_pw("x", n=300_000))          # new format but below the current cost

def test_malformed_stored_values_fail_closed_without_raising():
    for bad in ("", None, "garbage", "a$b$c", "pbkdf2_sha256$abc$00$00", "pbkdf2_sha256$99999999999$00$00", "zz$zz", "md5$1$00$00"):
        assert auth.check_pw("anything", bad) is False and auth.needs_rehash(bad) is False

def test_iteration_setting_cannot_be_lowered_below_legacy_cost(monkeypatch):
    monkeypatch.setenv("NEXORA_PBKDF2_ITERATIONS", "1"); assert auth.iterations() == 200_000
    monkeypatch.setenv("NEXORA_PBKDF2_ITERATIONS", "nonsense"); assert auth.iterations() == 600_000
    monkeypatch.setenv("NEXORA_PBKDF2_ITERATIONS", "700000"); assert int(auth.hash_pw("x").split("$")[1]) == 700_000

def test_existing_account_with_legacy_hash_can_log_in_and_is_upgraded_transparently():
    uid = mkuser("legacy_user", legacy_hash("password123")); other = mkuser("legacy_other", legacy_hash("otherpass123", b"\x02" * 16))
    assert login("legacy_user", "wrongwrong").status_code == 401 and stored("legacy_user") == legacy_hash("password123")   # failed login never rewrites the hash
    r = login("legacy_user", "password123"); assert r.status_code == 200 and r.json()["user"]["username"] == "legacy_user"
    new = stored("legacy_user"); assert new.startswith("pbkdf2_sha256$") and int(new.split("$")[1]) >= 600_000
    assert login("legacy_user", "password123").status_code == 200 and stored("legacy_user") == new       # already current: not rewritten again
    assert stored("legacy_other") == legacy_hash("otherpass123", b"\x02" * 16)                              # other accounts untouched until they log in
    assert login("legacy_other", "otherpass123").status_code == 200 and stored("legacy_other").startswith("pbkdf2_sha256$")
    assert core.rows("SELECT COUNT(*) n FROM users WHERE id=?", (uid,))[0]["n"] == 1

def test_password_change_writes_the_current_format_and_old_password_stops_working():
    mkuser("changer", legacy_hash("password123")); t = login("changer", "password123").json()["token"]; h = {"Authorization": "Bearer " + t}
    assert c.put("/api/auth/password", headers=h, json=dict(current_password="password123", new_password="brandnewpass1")).status_code == 200
    assert stored("changer").startswith("pbkdf2_sha256$") and login("changer", "password123").status_code == 401 and login("changer", "brandnewpass1").status_code == 200

def test_unknown_user_login_spends_hashing_time(monkeypatch):
    calls = []; real = auth.burn_time; monkeypatch.setattr(auth, "burn_time", lambda pw: (calls.append(1), real(pw))[1])
    assert login("no_such_user_xyz", "whateverpass1").status_code == 401 and calls == [1]
