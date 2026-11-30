"""Frontend verification: strict TypeScript, production build, and the UI integration suite (vitest + jsdom rendering the REAL React app against a REAL backend
started by scripts/run_ui_integration.py; the model is an Ollama *protocol stub*). Skipped - not faked - when Node/npm or `npm ci` are not available."""
import os, re, shutil, subprocess, sys
from pathlib import Path
import pytest
ROOT = Path(__file__).resolve().parent.parent; FE = ROOT / "frontend"
NPM = shutil.which("npm.cmd" if os.name == "nt" else "npm"); NPX = shutil.which("npx.cmd" if os.name == "nt" else "npx")
ready = pytest.mark.skipif(not (NPM and NPX and (FE / "node_modules").is_dir()), reason="Node/npm or `npm ci` in ./frontend missing - frontend tests not run")

def sh(cmd, **kw): return subprocess.run(cmd, cwd=FE, capture_output=True, text=True, timeout=900, **kw)
@ready
def test_typescript_strict_typecheck_passes(): r = sh([NPX, "tsc", "-p", "tsconfig.json", "--noEmit"]); assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-1000:]
@ready
def test_production_build_succeeds_and_is_code_split():
    r = sh([NPM, "run", "build"]); assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-1000:]
    assets = list((FE / "dist" / "assets").glob("*.js")); assert len(assets) >= 15 and (FE / "dist" / "index.html").is_file()
@ready
def test_ui_integration_suite_against_live_backend():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "run_ui_integration.py")], cwd=ROOT, capture_output=True, text=True, timeout=1500)
    out = re.sub(r"\x1b\[[0-9;]*m", "", r.stdout + r.stderr); assert r.returncode == 0 and re.search(r"Tests\s+28 passed \(28\)", out), out[-4000:]   # vitest 5 colours its summary line
def test_lockfile_is_present_and_consistent_with_package_json():
    import json
    lock = json.loads((FE / "package-lock.json").read_text()); pkg = json.loads((FE / "package.json").read_text())
    declared = {**pkg["dependencies"], **pkg["devDependencies"]}; assert lock["lockfileVersion"] >= 2
    root = lock["packages"][""]; assert {**root.get("dependencies", {}), **root.get("devDependencies", {})} == declared
    assert all(re.fullmatch(r"\d+\.\d+\.\d+", v) for v in declared.values()), "frontend dependencies must be pinned exactly"

@ready
def test_built_app_is_served_with_strict_csp_and_is_csp_compatible_statically():
    """Static analysis only: a real browser is NOT used here, so CSP enforcement itself is untested in this environment."""
    from fastapi.testclient import TestClient
    from nexora.main import app
    sh([NPM, "run", "build"]); r = TestClient(app).get("/"); csp = r.headers["content-security-policy"]
    assert r.status_code == 200 and "script-src 'self'" in csp and "'unsafe-eval'" not in csp and "frame-ancestors 'none'" in csp and "object-src 'none'" in csp and r.headers["x-content-type-options"] == "nosniff"
    html = (FE / "dist" / "index.html").read_text(); assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html), "inline <script> would be blocked by the CSP"
    for js in (FE / "dist" / "assets").glob("*.js"): assert not re.search(r"new Function\(|[^a-zA-Z_.]eval\(", js.read_text(errors="ignore")), f"{js.name} needs unsafe-eval"
