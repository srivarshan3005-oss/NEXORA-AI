"""Website Builder tests. AI generation uses an Ollama protocol stub (validates our parsing/safety pipeline, not model quality).
The 'runs independently' test performs a REAL `npm install && npm run build` of a generated React project (skipped when npm/network are unavailable)."""
import io, json, os, re, shutil, subprocess, tempfile, time, zipfile, pytest
from test_app import c, A, B
from fixtures_files import png_bytes
from stubs import OllamaStub
from nexora import core, websites

@pytest.fixture
def stub(monkeypatch):
    h = {}; s = OllamaStub(lambda m, mo: h["reply"]); s.h = h; monkeypatch.setenv("OLLAMA_URL", s.url); core.invalidate_settings(); yield s; s.close(); core.invalidate_settings()
def mk(template="static", name="Site", h=A): return c.post("/api/websites", headers=h, json={"name": name, "template": template}).json()
def put(pid, path, content, h=A): return c.put(f"/api/websites/{pid}/file", headers=h, json={"path": path, "content": content})
GOOD = {"name": "Bakery", "files": {"index.html": '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Bakery</title><link rel="stylesheet" href="styles.css"></head><body><h1>Bakery</h1><script src="script.js"></script></body></html>', "styles.css": "h1{color:#a50}", "script.js": "document.title='Bakery';"}}

def test_static_and_react_templates_are_complete_and_pass_the_reference_check():
    s = mk("static"); r = mk("react", "My App")
    assert set(s["files"]) == {"index.html", "styles.css", "script.js"} and s["kind"] == "static" and s["previewable"] and s["check"]["runnable"] and s["check"]["issues"] == []
    assert {"package.json", "vite.config.js", "index.html", "src/main.jsx", "src/App.jsx", "src/components/Header.jsx", "src/styles.css", "README.md"} <= set(r["files"]) and r["kind"] == "react" and not r["previewable"] and r["check"]["runnable"]
    pj = json.loads(r["files_content"]["package.json"]); assert pj["dependencies"] == {"react": "18.3.1", "react-dom": "18.3.1"} and {"dev", "build"} <= set(pj["scripts"]) and "npm.cmd" in r["files_content"]["README.md"]
    assert "does not execute" not in str(r["check"]) and "nothing was executed" in r["check"]["method"] and "npm install" in r["preview_note"]

def test_reference_checker_finds_missing_files_remote_resources_and_bad_imports():
    p = mk("static")["id"]; put(p, "index.html", '<html><head><link rel="stylesheet" href="nope.css"></head><body><img src="assets/missing.png"><script src="script.js"></script></body></html>')
    chk = c.get(f"/api/websites/{p}/check", headers=A).json(); msgs = " ".join(i["message"] for i in chk["issues"]); assert not chk["runnable"] and "nope.css" in msgs and "missing.png" in msgs
    r = mk("react")["id"]; put(r, "src/App.jsx", "import X from './components/Gone.jsx';\nimport _ from 'lodash';\nexport default function App(){return null}")
    chk = c.get(f"/api/websites/{r}/check", headers=A).json(); msgs = " ".join(i["message"] for i in chk["issues"]); assert not chk["runnable"] and "Gone" in msgs and "lodash" in msgs
    put(r, "package.json", "{not json"); assert any("not valid JSON" in i["message"] for i in c.get(f"/api/websites/{r}/check", headers=A).json()["issues"])

def test_file_crud_move_rename_delete_persist_and_reopen():
    p = mk()["id"]; assert put(p, "pages/about.html", "<h1>About</h1>").json()["path"] == "pages/about.html"
    assert c.post(f"/api/websites/{p}/move", headers=A, json={"src": "pages/about.html", "dst": "about.html"}).status_code == 200 and c.post(f"/api/websites/{p}/move", headers=A, json={"src": "about.html", "dst": "index.html"}).status_code == 409
    assert c.patch(f"/api/websites/{p}", headers=A, json={"name": "Renamed"}).json()["name"] == "Renamed"
    again = c.get(f"/api/websites/{p}", headers=A).json(); assert again["name"] == "Renamed" and "about.html" in again["files"] and again["files_content"]["about.html"] == "<h1>About</h1>"
    assert any(x["id"] == p and x["name"] == "Renamed" for x in c.get("/api/websites", headers=A).json()["projects"])
    assert c.delete(f"/api/websites/{p}/file?path=about.html", headers=A).status_code == 200 and c.delete(f"/api/websites/{p}/file?path=about.html", headers=A).status_code == 404
    assert c.delete(f"/api/websites/{p}", headers=B).status_code == 404 and c.delete(f"/api/websites/{p}", headers=A).status_code == 200 and c.get(f"/api/websites/{p}", headers=A).status_code == 404

def test_path_and_content_safety_on_write_and_create():
    p = mk()["id"]
    for bad in ("../x.html", "/abs.html", "a\\b.html", ".hidden", "a/.env", "x.exe", "logo.svg", "a//b.html", "C:x.html", "x/" * 9 + "y.html"): assert put(p, bad, "x").status_code == 422, bad
    for evil in ('<iframe src="x"></iframe>', '<a href="javascript:alert(1)">x</a>', '<button onclick="x()">b</button>'.replace("onclick", "onclick") ):
        assert put(p, "index.html", evil).status_code == 422, evil
    assert put(p, "script.js", "eval('1')").status_code == 422 and put(p, "script.js", "el.innerHTML = x").status_code == 422 and put(p, "script.js", "fetch('https://evil.example/x')").status_code == 422
    w = put(p, "index.html", '<script src="https://cdn.example/x.js"></script>').json(); assert any("remote" in x for x in w["warnings"])
    assert put(p, "big.js", "x" * 500_001).status_code in (413, 422)
    assert c.post("/api/websites", headers=A, json={"name": "x", "files": {"../escape.txt": "no"}}).status_code == 422 and c.post("/api/websites", headers=A, json={"name": "x"}).status_code == 422
    assert put(p, "index.html", "<p>x</p>", B).status_code == 404

def test_ai_generation_accepts_fenced_json_and_validates_output(stub):
    stub.h["reply"] = "Sure!\n```json\n" + json.dumps(GOOD) + "\n```"
    r = c.post("/api/websites/generate", headers=A, json={"description": "a small bakery landing page"}).json(); assert r["project"]["name"] == "Bakery" and r["project"]["files_content"]["styles.css"] == "h1{color:#a50}" and r["provider"] == "ollama" and r["project"]["check"]["runnable"]
    cases = {"no index": {"name": "x", "files": {"styles.css": "a{}"}}, "iframe": {"name": "x", "files": {"index.html": '<iframe src="a"></iframe>'}}, "remote script": {"name": "x", "files": {"index.html": '<script src="https://evil.example/a.js"></script>'}},
             "inline handler": {"name": "x", "files": {"index.html": '<p onclick="a()">x</p>'}}, "bad path": {"name": "x", "files": {"index.html": "<p>x</p>", "../evil.html": "x"}}, "exe": {"name": "x", "files": {"index.html": "<p>x</p>", "a.exe": "x"}}}
    for label, bad in cases.items():
        stub.h["reply"] = json.dumps(bad); assert c.post("/api/websites/generate", headers=A, json={"description": "a small bakery landing page"}).status_code == 502, label
    stub.h["reply"] = "I cannot do that"; assert c.post("/api/websites/generate", headers=A, json={"description": "a small bakery landing page"}).status_code == 502
    assert c.post("/api/websites/generate", headers=A, json={"description": "short"}).status_code == 422

def test_ai_generation_without_model_is_503(monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9"); core.invalidate_settings(); r = c.post("/api/websites/generate", headers=A, json={"description": "a small bakery landing page"}); assert r.status_code == 503 and ("ollama failed" in r.json()["detail"] or "fabricated" in r.json()["detail"])

def test_react_generation_merges_into_the_scaffold_and_restricts_imports_and_paths(stub):
    app = "import { useState } from 'react';\nimport Card from './components/Card.jsx';\nexport default function App(){const [n,setN]=useState(0);return <Card n={n} onInc={()=>setN(n+1)} />}\n"
    stub.h["reply"] = json.dumps({"name": "Counter", "files": {"src/App.jsx": app, "src/components/Card.jsx": "export default function Card({n,onInc}){return <button type=\"button\" onClick={onInc}>{n}</button>}\n"}})
    r = c.post("/api/websites/generate", headers=A, json={"description": "a counter app in react", "kind": "react"}).json(); p = r["project"]
    assert p["kind"] == "react" and {"package.json", "vite.config.js", "src/main.jsx"} <= set(p["files"]) and "Card" in p["files_content"]["src/App.jsx"] and r["generated_files"] == ["src/App.jsx", "src/components/Card.jsx"] and p["check"]["runnable"]
    for bad in ({"src/App.jsx": "import _ from 'lodash';\nexport default function App(){}"}, {"src/App.jsx": "export default function App(){return <div dangerouslySetInnerHTML={{__html:x}}/>}"}, {"package.json": "{}"}, {"src/evil.js": "x"}):
        stub.h["reply"] = json.dumps({"name": "x", "files": bad}); assert c.post("/api/websites/generate", headers=A, json={"description": "a counter app in react", "kind": "react"}).status_code == 502, bad

def test_regenerate_component_returns_validated_diff_and_does_not_apply(stub):
    p = mk("static")["id"]; stub.h["reply"] = "```css\nbody{background:#fee}\n```"
    r = c.post(f"/api/websites/{p}/regenerate", headers=A, json={"path": "styles.css", "instruction": "pink background"}).json()
    assert r["valid"] and r["applied"] is False and "+body{background:#fee}" in r["diff"] and "```" not in r["content"] and "background" not in c.get(f"/api/websites/{p}", headers=A).json()["files_content"]["styles.css"]
    stub.h["reply"] = "<script>eval('x')</script>"; r = c.post(f"/api/websites/{p}/regenerate", headers=A, json={"path": "script.js", "instruction": "do things"}).json(); assert r["valid"] is False and r["problems"]
    assert c.post(f"/api/websites/{p}/regenerate", headers=A, json={"path": "nope.css", "instruction": "x y z"}).status_code == 404 and c.post(f"/api/websites/{p}/regenerate", headers=B, json={"path": "styles.css", "instruction": "x y z"}).status_code == 404
    assert c.post(f"/api/websites/{p}/regenerate", headers=A, json={"path": "../x", "instruction": "x y z"}).status_code == 422

def test_asset_upload_validation_listing_zip_and_isolation():
    p = mk()["id"]; png = png_bytes("logo"); up = lambda name, raw, h=A: c.post(f"/api/websites/{p}/assets?name={name}", content=raw, headers=h)
    r = up("logo.png", png).json(); assert r["path"] == "assets/logo.png" and r["bytes"] == len(png) and r["reference"] == "assets/logo.png"
    assert [a["path"] for a in c.get(f"/api/websites/{p}", headers=A).json()["assets"]] == ["assets/logo.png"] and "assets/logo.png" not in c.get(f"/api/websites/{p}", headers=A).json()["files"]
    g = c.get(f"/api/websites/{p}/assets/logo.png", headers=A); assert g.content == png and g.headers["content-type"] == "image/png" and "sandbox" in g.headers["content-security-policy"] and c.get(f"/api/websites/{p}/assets/logo.png", headers=B).status_code == 404
    for name, raw in (("evil.svg", b"<svg onload=alert(1)/>"), ("fake.png", b"not an image"), ("x.png", b"GIF89a....."), ("a.exe", png), ("big.png", png + b"0" * 2_100_000), ("bad name.png", png), ("corrupt.png", b"\x89PNG\r\n\x1a\ntruncated")): assert up(name, raw).status_code in (413, 422), name
    put(p, "index.html", '<img src="assets/logo.png" alt="logo">'); assert c.get(f"/api/websites/{p}/check", headers=A).json()["runnable"]
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/websites/{p}/export.zip", headers=A).content)); assert "assets/logo.png" in z.namelist() and z.read("assets/logo.png") == png and "project.json" not in z.namelist() and c.get(f"/api/websites/{p}/export.zip", headers=B).status_code == 404
    assert c.delete(f"/api/websites/{p}/assets/logo.png", headers=B).status_code == 404 and c.delete(f"/api/websites/{p}/assets/logo.png", headers=A).status_code == 200 and not c.get(f"/api/websites/{p}", headers=A).json()["assets"]
    assert not c.get(f"/api/websites/{p}/check", headers=A).json()["runnable"]            # the <img> now dangles

def test_preview_serves_real_files_in_a_sandbox_with_signed_expiring_tokens():
    p = mk()["id"]; put(p, "about.html", "<h1>About page</h1>"); c.post(f"/api/websites/{p}/assets?name=pic.png", content=png_bytes("pic"), headers=A)
    r = c.post(f"/api/websites/{p}/preview", headers=A).json(); assert r["url"].startswith("/preview/") and "NOT OS-level" in r["isolation"]
    page = c.get(r["url"]); assert page.status_code == 200 and "Say hello" in page.text and page.headers["content-type"].startswith("text/html")
    csp = page.headers["content-security-policy"]; assert csp.startswith("sandbox allow-scripts") and "allow-same-origin" not in csp and "connect-src 'none'" in csp and "default-src 'none'" in csp and page.headers["x-content-type-options"] == "nosniff"
    base = r["url"].rsplit("/", 1)[0]
    assert c.get(base + "/styles.css").headers["content-type"].startswith("text/css") and c.get(base + "/about.html").text == "<h1>About page</h1>" and c.get(base + "/assets/pic.png").content[:4] == b"\x89PNG"
    for bad in ("project.json", "../project.json", "%2e%2e/project.json", ".hidden", "nothing.html", "x.exe"): assert c.get(f"{base}/{bad}").status_code == 404, bad
    tok = base.split("/preview/")[1]; assert c.get("/preview/" + tok[:-3] + "xyz/index.html").status_code == 404 and c.get("/preview/garbage/index.html").status_code == 404
    uid, pid, exp, sig = tok.split("."); assert c.get(f"/preview/{uid}.{pid}.{int(exp) + 999}.{sig}/index.html").status_code == 404           # tampered expiry
    other = mk("static", "Other", B)["id"]; assert c.get(f"/preview/{uid}.{other}.{exp}.{sig}/index.html").status_code == 404                    # token is bound to its project
    expired, _ = websites.make_token(int(uid), pid, ttl=-5); assert c.get(f"/preview/{expired}/index.html").status_code == 404
    assert c.post(f"/api/websites/{p}/preview", headers=B).status_code == 404 and c.post(f"/api/websites/{mk('react')['id']}/preview", headers=A).status_code == 409

def test_legacy_studio_functions_still_work_with_new_projects():
    from nexora import studios
    uid = core.rows("SELECT id FROM users WHERE username='alice'")[0]["id"]; p = mk()["id"]; g = studios.website_get(uid, p); assert g["files_content"]["index.html"] and studios.website_zip(uid, p)[:2] == b"PK"

@pytest.mark.skipif(not shutil.which("npm"), reason="npm not installed - React build test not run")
def test_generated_react_project_really_installs_and_builds_independently():
    r = mk("react", "Build Check"); z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/websites/{r['id']}/export.zip", headers=A).content)); d = tempfile.mkdtemp(prefix="nexora-react-")
    try:
        z.extractall(d)
        try: i = subprocess.run(["npm", "install", "--no-audit", "--no-fund"], cwd=d, capture_output=True, text=True, timeout=240)
        except subprocess.TimeoutExpired: pytest.skip("npm install timed out (no network?)")
        if i.returncode != 0 and re.search(r"ENOTFOUND|ETIMEDOUT|EAI_AGAIN|network", i.stderr): pytest.skip("npm registry unreachable - React build test not run")
        assert i.returncode == 0, i.stderr[-500:]
        b = subprocess.run(["npm", "run", "build"], cwd=d, capture_output=True, text=True, timeout=240); assert b.returncode == 0, b.stdout[-500:] + b.stderr[-500:]
        assert os.path.isfile(os.path.join(d, "dist", "index.html")) and any(f.endswith(".js") for f in os.listdir(os.path.join(d, "dist", "assets")))
    finally: shutil.rmtree(d, ignore_errors=True)
