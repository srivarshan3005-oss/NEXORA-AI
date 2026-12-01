"""Provider Settings: server-wide endpoint/model configuration (admin) + per-user chat model choice. Credentials are encrypted and never returned."""
from __future__ import annotations
import ipaddress, os, re
from urllib.parse import urlparse
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from . import auth, gateway, secrets_store
from .auth import user, admin
from .core import cfg, run, rows, now, invalidate_settings, env_cfg
from .memory import get_setting, set_setting
from .research.providers import brave_key

router = APIRouter(prefix="/api/providers", tags=["providers"])
SETTING_KEYS = ("ollama_url", "ollama_model", "embed_model", "external_enabled", "external_url", "external_model", "external_key", "brave_search_key")

def _set(key, value, secret=False):
    stored = secrets_store.encrypt(value) if (secret and value) else value
    if rows("SELECT 1 FROM app_settings WHERE key=?", (key,)):
        run("UPDATE app_settings SET value=?,secret=?,updated=? WHERE key=?", (stored, int(secret), now(), key))
    else: run("INSERT INTO app_settings(key,value,secret,updated) VALUES(?,?,?,?)", (key, stored, int(secret), now()))
def _del(key): run("DELETE FROM app_settings WHERE key=?", (key,))

def _check_url(u: str, what: str, allow_http_remote=False):
    p = urlparse(u)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password: raise HTTPException(422, f"{what} must be an http(s) URL without embedded credentials")
    if p.query or p.fragment: raise HTTPException(422, f"{what} must not contain a query string or fragment")
    return u.rstrip("/")

def _public(uid):
    c = cfg(); k = c["ext_key"]
    return {"ollama_url": c["ollama_url"], "ollama_model": c["ollama_model"], "embed_model": c["embed_model"],
            "external": {"enabled": bool(c["ext_enabled"]), "url": c["ext_url"], "model": c["ext_model"], "key_configured": bool(k), "key_hint": secrets_store.mask(k)},
            "research": {"brave_key_configured": bool(brave_key()), "brave_key_hint": secrets_store.mask(brave_key()), "brave_key_source": "environment" if os.getenv("BRAVE_SEARCH_API_KEY") else ("settings" if brave_key() else "none")},
            "user": {"chat_model": get_setting(uid, "chat_model", "")},
            "source": {k2: ("database" if rows("SELECT 1 FROM app_settings WHERE key=?", (k2,)) else "environment/default") for k2 in SETTING_KEYS if k2 != "external_key"}}

class ProviderSettings(BaseModel):
    ollama_url: str | None = Field(None, max_length=300); ollama_model: str | None = Field(None, max_length=100); embed_model: str | None = Field(None, max_length=100)
    external_enabled: bool | None = None; external_url: str | None = Field(None, max_length=300); external_model: str | None = Field(None, max_length=100)
    external_key: str | None = Field(None, max_length=500)   # write-only; an empty string clears it
    brave_search_key: str | None = Field(None, max_length=300)   # write-only optional research provider key; empty string clears it

@router.get("/settings")
def get_settings(u=Depends(user)):
    d = {**_public(u["id"]), "can_edit_server": u["role"] == "admin"}
    if u["role"] != "admin":   # only administrators see even the last characters of a shared provider key
        d["external"] = {**d["external"], "key_hint": "set" if d["external"]["key_configured"] else ""}
        d["research"] = {**d["research"], "brave_key_hint": "set" if d["research"]["brave_key_configured"] else ""}
    return d

@router.put("/settings")
def put_settings(b: ProviderSettings, a=Depends(admin)):
    changed = []
    if b.ollama_url is not None: _set("ollama_url", _check_url(b.ollama_url, "ollama_url")); changed.append("ollama_url")
    for f in ("ollama_model", "embed_model", "external_model"):
        v = getattr(b, f)
        if v is not None:
            if v and not gateway.MODEL_RE.match(v): raise HTTPException(422, f"invalid {f}")
            _set(f, v); changed.append(f)
    if b.external_url is not None: _set("external_url", _check_url(b.external_url, "external_url") if b.external_url else ""); changed.append("external_url")
    if b.external_key is not None:
        if b.external_key: _set("external_key", b.external_key, secret=True)
        else: _del("external_key")
        changed.append("external_key")
    if b.brave_search_key is not None:
        if b.brave_search_key: _set("brave_search_key", b.brave_search_key, secret=True)
        else: _del("brave_search_key")
        changed.append("brave_search_key")
    if b.external_enabled is not None:
        if b.external_enabled:
            c = cfg(); have_key = bool(b.external_key) or bool(c["ext_key"]); have_url = bool(b.external_url) or bool(c["ext_url"]); have_model = bool(b.external_model) or bool(c["ext_model"])
            if not (have_key and have_url and have_model): raise HTTPException(422, "external provider needs URL, model and API key before it can be enabled")
        _set("external_enabled", "true" if b.external_enabled else "false"); changed.append("external_enabled")
    invalidate_settings()
    auth.audit(a["id"], "provider_settings", "changed: " + ",".join(changed))   # key names only - never values
    return _public(a["id"])

@router.delete("/external-key")
def clear_key(a=Depends(admin)):
    _del("external_key"); _set("external_enabled", "false"); invalidate_settings(); auth.audit(a["id"], "provider_key_cleared"); return _public(a["id"])

class UserModel(BaseModel): chat_model: str = Field("", max_length=100)
@router.put("/user")
def put_user(b: UserModel, u=Depends(user)):
    if b.chat_model and not gateway.MODEL_RE.match(b.chat_model): raise HTTPException(422, "invalid model name")
    set_setting(u["id"], "chat_model", b.chat_model); return _public(u["id"])

def _is_embed(n): return any(x in n.lower() for x in ("embed", "bge", "minilm", "e5-", "gte-"))
@router.get("/models")
def models(u=Depends(user)):
    t = gateway.test_connection()
    names = t.get("models", []) if t["ok"] else []
    return {"reachable": t["ok"], "error": t.get("error"), "chat": [n for n in names if not _is_embed(n)], "embedding": [n for n in names if _is_embed(n)],
            "configured": {"chat": cfg()["ollama_model"], "embedding": cfg()["embed_model"]}, "user_choice": get_setting(u["id"], "chat_model", "")}

@router.post("/test-connection")
def test_conn(u=Depends(user)): return gateway.test_connection()

class GenTest(BaseModel): provider: str = Field("ollama", pattern=r"^(ollama|external)$"); model: str | None = Field(None, max_length=100)
@router.post("/test-generation")
def test_gen(b: GenTest, u=Depends(user)):
    if b.provider == "external" and u["role"] != "admin": raise HTTPException(403, "only an administrator may test the external provider (it may incur cost)")
    return gateway.test_generation(b.provider, b.model)
