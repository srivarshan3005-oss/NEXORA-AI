"""NEXORA live integration diagnostics. Run from repo root with the project venv.

All network/model checks are bounded. Use --live-workflows only when you explicitly
want to run the 12-agent DAG and a real Research project (may take several minutes).
"""
from __future__ import annotations
import argparse, importlib, json, os, platform, shutil, socket, subprocess, sys, tempfile, time, traceback
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=False)
except ImportError:
    pass
RESULTS: list[dict] = []

def record(name, status, detail="", **extra):
    item = {"check": name, "status": status, "detail": str(detail)[:1600], **extra}
    RESULTS.append(item)
    print(f"[{status.upper():8}] {name}: {detail}", flush=True)
    return item

def run_cmd(args, cwd=None, timeout=900, env=None):
    try:
        p = subprocess.run(args, cwd=cwd, env=env, text=True, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=timeout, check=False)
        return p.returncode, p.stdout[-6000:]
    except Exception as exc:
        return 998, f"{type(exc).__name__}: {exc}"

def check_python():
    record("python", "pass" if sys.version_info >= (3, 10) else "fail", sys.version)
    for mod in ("fastapi", "uvicorn", "httpx", "sqlalchemy", "alembic", "psycopg", "pytest", "reportlab", "pdfplumber", "PIL", "cryptography", "openpyxl", "pypdfium2"):
        try:
            m = importlib.import_module(mod)
            record(f"python_dependency:{mod}", "pass", getattr(m, "__version__", "importable"))
        except Exception as exc:
            record(f"python_dependency:{mod}", "fail", exc)   # each package is judged on its own; one blocked DLL never hides the rest
    try:   # DOCX is read by the built-in standard-library reader (no python-docx / lxml)
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        import io, zipfile
        from nexora.docx_reader import read_docx
        ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"; b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z: z.writestr("word/document.xml", f'<w:document xmlns:w="{ns}"><w:body><w:p><w:r><w:t>windows docx check</w:t></w:r></w:p></w:body></w:document>')
        record("python_dependency:docx_reader", "pass" if read_docx(b.getvalue())[0][1] == "windows docx check" else "fail", "built-in DOCX reader")
    except Exception as exc:
        record("python_dependency:docx_reader", "fail", exc)

def check_ollama(base, model, embed_model, do_inference):
    try:
        import httpx
        r = httpx.get(base.rstrip("/") + "/api/tags", timeout=httpx.Timeout(4, connect=2))
        r.raise_for_status()
        names = [x.get("name", "") for x in r.json().get("models", [])]
        record("ollama_http", "pass", f"{base}; installed models={names}", models=names)
        if not names:
            record("ollama_model_inference", "blocked", "Ollama is running but no models are installed; run ollama pull <model>.")
            return None
        selected = model if any(x == model or x.split(":")[0] == model.split(":")[0] for x in names) else names[0]
        embedding_installed = any(x == embed_model or x.split(":")[0] == embed_model.split(":")[0] for x in names)
        if not embedding_installed:
            record("ollama_embedding_inference", "blocked", f"Embedding model {embed_model} is not installed; run: ollama pull {embed_model}")
        elif do_inference:
            try:
                er = httpx.post(base.rstrip("/") + "/api/embed", json={"model": embed_model, "input": "NEXORA semantic memory integration check"}, timeout=httpx.Timeout(90, connect=5))
                er.raise_for_status(); vectors = er.json().get("embeddings", [])
                record("ollama_embedding_inference", "pass" if vectors and vectors[0] else "fail", f"model={embed_model}; dimensions={len(vectors[0]) if vectors else 0}")
            except Exception as exc:
                record("ollama_embedding_inference", "fail", f"{type(exc).__name__}: {exc}")
        else:
            record("ollama_embedding_inference", "not_run", f"Embedding model installed: {embed_model}; pass --inference for actual embedding generation.")
        if not do_inference:
            record("ollama_model_inference", "not_run", f"Model available: {selected}; pass --inference to run an actual generation.")
            return selected
        r = httpx.post(base.rstrip("/") + "/api/generate", json={"model": selected, "prompt": "Reply with exactly NEXORA_OK", "stream": False}, timeout=httpx.Timeout(180, connect=5))
        r.raise_for_status(); body = r.json(); response = (body.get("response") or "").strip()
        if response:
            record("ollama_model_inference", "pass", f"model={selected}; response={response[:300]}", model=selected)
            return selected
        else:
            record("ollama_model_inference", "fail", f"Model returned no response: {body}")
            return None
    except Exception as exc:
        record("ollama_http", "blocked", f"{type(exc).__name__}: {exc}; start Ollama and verify OLLAMA_URL.")
        record("ollama_model_inference", "blocked", "Skipped because Ollama endpoint is unavailable.")
        return None

def check_search(brave):
    try:
        sys.path.insert(0, str(ROOT))
        from nexora.research.providers import get_provider
        from nexora.research.retrieval import fetch_page
        provider = get_provider("duckduckgo-html")
        hits = provider.search("Ollama official documentation", limit=3)
        record("duckduckgo_live_search", "pass" if hits else "fail", f"returned {len(hits)} results", results=[{"title":x.title,"url":x.url} for x in hits])
        if hits:
            try:
                page = fetch_page(hits[0].url, timeout=12)
                record("webpage_retrieval", "pass", f"HTTP page retrieved: {page['title']}; chars={len(page['text'])}; url={page['url']}")
                record("citation_provenance", "pass" if page.get("url") == hits[0].url else "review", "Page URL returned by retrieval is recorded as citation target.")
            except Exception as exc: record("webpage_retrieval", "fail", f"{type(exc).__name__}: {exc}")
        if brave:
            try:
                b = get_provider("brave-search-api").search("Ollama official documentation", limit=2)
                record("brave_live_search", "pass" if b else "fail", f"returned {len(b)} results")
            except Exception as exc: record("brave_live_search", "blocked", f"{type(exc).__name__}: {exc}")
        else: record("brave_live_search", "not_run", "Set BRAVE_SEARCH_API_KEY and pass --brave to test Brave.")
    except Exception as exc:
        record("duckduckgo_live_search", "blocked", f"{type(exc).__name__}: {exc}; internet/DNS/provider may be unavailable.")
        record("webpage_retrieval", "blocked", "Skipped because no search result was obtained.")
        record("citation_provenance", "not_run", "No live page was retrieved.")
        record("brave_live_search", "not_run", "Search diagnostics could not import provider module or internet was unavailable.")

def check_sqlite():
    try:
        with tempfile.TemporaryDirectory(prefix="nexora-sqlite-check-") as td:
            env = os.environ.copy(); env["NEXORA_DATABASE_URL"] = "sqlite:///" + str(Path(td) / "integration.sqlite").replace("\\", "/")
            env["NEXORA_DB"] = str(Path(td) / "integration.sqlite")
            code = '''import os,sys; sys.path.insert(0, os.getcwd()); from nexora import core, memory; e=core.engine(); i=core.db_info(); assert i["revision"]==core.head_revision(); uid=1; memory.add(uid,"NEXORA SQLite persistence check"); assert memory.recall(uid,"SQLite persistence",1); print(i)'''
            rc, out = run_cmd([sys.executable, "-c", code], cwd=ROOT, env=env, timeout=60)
            record("sqlite_migrations_and_memory", "pass" if rc == 0 else "fail", out)
    except Exception as exc: record("sqlite_migrations_and_memory", "fail", exc)

def check_postgres(url):
    if not url:
        record("postgres_pgvector", "not_configured", "Set NEXORA_TEST_DATABASE_URL to a disposable PostgreSQL database; no production DB.")
        return
    env = os.environ.copy(); env["NEXORA_DATABASE_URL"] = url; env["NEXORA_DB"] = str(ROOT / "data" / "pg-integration-unused.db")
    code = '''import sys; sys.path.insert(0, "."); from nexora import core, memory; i=core.db_info(); print(i); assert i["dialect"]=="postgresql"; assert i["revision"]==core.head_revision(); assert i["pgvector"] is True; print("PostgreSQL + pgvector + Alembic head verified")'''
    rc, out = run_cmd([sys.executable, "-c", code], cwd=ROOT, env=env, timeout=120)
    record("postgres_pgvector_migrations", "pass" if rc == 0 else "fail", out)
    # Full isolation/vector/memory test suite uses the test module's own disposable setup.
    env["NEXORA_TEST_DATABASE_URL"] = url
    rc, out = run_cmd([sys.executable, "-m", "pytest", "-q", "tests/test_postgres.py"], cwd=ROOT, env=env, timeout=600)
    record("postgres_integration_tests", "pass" if rc == 0 else "fail", out)

def check_frontend(install):
    front = ROOT / "frontend"
    npm = shutil.which("npm")
    node = shutil.which("node")
    if not npm or not node:
        record("frontend_npm", "blocked", "Node.js/npm not found; install Node.js LTS.")
        return
    nrc, nout = run_cmd([node, "--version"], cwd=front, timeout=10)
    erc, eout = run_cmd([npm, "--version"], cwd=front, timeout=10)
    record("frontend_runtime", "pass" if nrc == 0 and erc == 0 else "fail", f"node={nout.strip()}; npm={eout.strip()}")
    if install:
        rc, out = run_cmd([npm, "ci" if (front / "package-lock.json").is_file() else "install", "--no-audit", "--no-fund"], cwd=front, timeout=1200)   # npm ci = exact, reproducible install from the lockfile
        record("frontend_dependency_install", "pass" if rc == 0 else "fail", out)
        if rc != 0:
            record("frontend_production_build", "blocked", "Build not attempted because npm dependency installation failed.")
            return
    elif not (front / "node_modules").exists():
        record("frontend_dependency_install", "not_run", "node_modules missing; rerun with --install-frontend.")
        record("frontend_production_build", "blocked", "Install frontend dependencies first.")
        return
    rc, out = run_cmd([npm, "run", "build"], cwd=front, timeout=600)
    record("frontend_production_build", "pass" if rc == 0 else "fail", out)

def live_workflows(base, model, embed_model, timeout):
    """Runs actual API-backed 12-agent DAG and Research project in isolated SQLite."""
    try:
        with tempfile.TemporaryDirectory(prefix="nexora-live-workflows-") as td:
            db = Path(td) / "workflow.sqlite"
            os.environ["NEXORA_DATABASE_URL"] = "sqlite:///" + db.as_posix()
            os.environ["NEXORA_DB"] = str(db)
            os.environ["OLLAMA_URL"] = base
            os.environ["OLLAMA_MODEL"] = model
            os.environ["OLLAMA_EMBED_MODEL"] = embed_model
            sys.path.insert(0, str(ROOT))
            from fastapi.testclient import TestClient
            from nexora.main import app
            from nexora.research import service
            try:
                with TestClient(app) as client:
                    reg = client.post("/api/auth/register", json={"username":"live-integration","password":"temporary-diagnostic-password"})
                    if reg.status_code != 200:
                        record("live_workflow_auth", "fail", f"HTTP {reg.status_code}: {reg.text[:500]}")
                        return
                    headers = {"Authorization": "Bearer " + reg.json()["token"]}
                    mem_add = client.post("/api/memory", headers=headers, json={"body":"NEXORA semantic memory integration persistence check"})
                    mem_status = client.get("/api/memory/status", headers=headers)
                    mem_query = client.get("/api/memory", headers=headers, params={"q":"NEXORA semantic memory integration persistence check"})
                    semantic = mem_status.status_code == 200 and mem_status.json().get("semantic") is True
                    memory_ok = mem_add.status_code == 200 and mem_query.status_code == 200 and bool(mem_query.json())
                    record("live_semantic_memory_persistence", "pass" if memory_ok and semantic else ("degraded" if memory_ok else "fail"), f"persisted_and_recalled={memory_ok}; embedding_kind={mem_status.json().get('kind') if mem_status.status_code == 200 else 'unavailable'}; pgvector={mem_status.json().get('pgvector') if mem_status.status_code == 200 else 'n/a'}")
                    catalog = client.get("/api/agents", headers=headers)
                    record("live_agent_catalog", "pass" if catalog.status_code == 200 and catalog.json().get("count") == 12 else "fail", f"HTTP {catalog.status_code}; count={catalog.json().get('count') if catalog.status_code == 200 else 'n/a'}")
                    created = client.post("/api/agents/jobs", headers=headers, json={"task":"Produce a concise factual checklist explaining what Ollama is. State uncertainty explicitly.","provider":"ollama"})
                    if created.status_code != 200:
                        record("live_12_agent_orchestration", "fail", f"Create API HTTP {created.status_code}: {created.text[:500]}")
                    else:
                        jid = created.json()["id"]; deadline = time.monotonic() + timeout; job = created.json()
                        while time.monotonic() < deadline:
                            response = client.get(f"/api/agents/jobs/{jid}", headers=headers)
                            if response.status_code != 200: break
                            job = response.json()
                            if job["status"] in ("completed", "failed", "cancelled"): break
                            time.sleep(2)
                        result = job.get("result") or {}
                        passed = job.get("status") == "completed" and len(result.get("agents", [])) == 12
                        record("live_12_agent_orchestration", "pass" if passed else "fail", f"job={jid}; status={job.get('status')}; agent_results={len(result.get('agents', []))}; error={job.get('error')}")
                        ev = client.get(f"/api/agents/jobs/{jid}/events", headers=headers)
                        record("live_agent_job_events", "pass" if ev.status_code == 200 and len(ev.json().get("events", [])) >= 12 else "fail", f"HTTP {ev.status_code}; events={len(ev.json().get('events', [])) if ev.status_code == 200 else 0}")

                    project_create = client.post("/api/research", headers=headers, json={"question":"What is Ollama and how does its local model runtime work?","provider":"duckduckgo-html"})
                    if project_create.status_code != 200:
                        record("live_research_plan_and_report", "fail", f"Create API HTTP {project_create.status_code}: {project_create.text[:500]}")
                    else:
                        pid = project_create.json()["id"]; deadline = time.monotonic() + timeout; project = project_create.json()
                        while time.monotonic() < deadline:
                            response = client.get(f"/api/research/{pid}", headers=headers)
                            if response.status_code != 200: break
                            project = response.json()
                            if project["status"] in ("completed", "completed_with_limits", "failed", "cancelled"): break
                            time.sleep(2)
                        report = project.get("report") or {}
                        plan = project.get("plan") or {}
                        plan_ok = bool(plan.get("queries")) and bool(plan.get("assignments"))
                        model_state = str(report.get("methodology", {}).get("model_synthesis", ""))
                        report_ok = project.get("status") in ("completed", "completed_with_limits") and bool(report)
                        model_ok = model_state.startswith("ollama:")
                        research_status = "pass" if report_ok and plan_ok and model_ok else ("degraded" if report_ok else "fail")
                        record("live_research_plan_and_report", research_status, f"project={pid}; status={project.get('status')}; plan_ok={plan_ok}; sources={len(project.get('sources', []))}; findings={len(report.get('findings', []))}; model_synthesis={model_state}; error={project.get('error')}")
                        if report:
                            report_sources = {str(x.get("id")): x for x in report.get("sources", [])}
                            citation_items = [ev for finding in report.get("findings", []) for ev in finding.get("evidence", [])]
                            invalid = []
                            for ev in citation_items:
                                src = report_sources.get(str(ev.get("source_id")))
                                if not src or not src.get("retrieved_full_text") or ev.get("source_url") != src.get("url"):
                                    invalid.append(ev)
                            if citation_items:
                                record("live_citation_validation", "pass" if not invalid else "fail", f"verified={len(citation_items)-len(invalid)}; invalid={len(invalid)}; only stored full-page source IDs and exact retrieved URLs accepted")
                            else:
                                record("live_citation_validation", "not_run", "The live report contained no claim-level evidence citations to validate; do not interpret this as citation verification.")
                        hist = client.get("/api/research", headers=headers)
                        events = client.get(f"/api/research/{pid}/events", headers=headers)
                        record("live_research_history_and_events", "pass" if hist.status_code == 200 and any(x['id'] == pid for x in hist.json().get('projects', [])) and events.status_code == 200 else "fail", f"history_http={hist.status_code}; events_http={events.status_code}")
                        if report:
                            md = client.get(f"/api/research/{pid}/export.md", headers=headers)
                            pdf = client.get(f"/api/research/{pid}/export.pdf", headers=headers)
                            record("live_research_markdown_export", "pass" if md.status_code == 200 and len(md.content) > 0 else "fail", f"HTTP {md.status_code}; bytes={len(md.content)}")
                            record("live_research_pdf_export", "pass" if pdf.status_code == 200 and pdf.content.startswith(b"%PDF") else "fail", f"HTTP {pdf.status_code}; bytes={len(pdf.content)}")
            finally:
                service.stop_recovery_loop()
    except Exception as exc: record("live_workflows", "fail", f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=2)}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ollama-url", default=os.getenv("OLLAMA_URL", "http://127.0.0.1:11434"))
    ap.add_argument("--ollama-model", default=os.getenv("OLLAMA_MODEL", "llama3.2"))
    ap.add_argument("--embedding-model", default=os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text"))
    ap.add_argument("--inference", action="store_true", help="perform real chat and embedding inference")
    ap.add_argument("--brave", action="store_true", help="test Brave if BRAVE_SEARCH_API_KEY is configured")
    ap.add_argument("--install-frontend", action="store_true")
    ap.add_argument("--postgres-url", default=os.getenv("NEXORA_TEST_DATABASE_URL", ""))
    ap.add_argument("--live-workflows", action="store_true", help="run real 12-agent DAG and live research using isolated SQLite")
    ap.add_argument("--workflow-timeout", type=int, default=1200)
    ap.add_argument("--report", default="integration-report.json")
    args = ap.parse_args()
    print(f"NEXORA Windows integration diagnostics | {datetime.now(timezone.utc).isoformat()} | {platform.platform()}")
    check_python(); live_model = check_ollama(args.ollama_url, args.ollama_model, args.embedding_model, args.inference)
    check_sqlite(); check_postgres(args.postgres_url); check_search(args.brave or bool(os.getenv("BRAVE_SEARCH_API_KEY")))
    check_frontend(args.install_frontend)
    if args.live_workflows:
        if any(x["check"] == "ollama_model_inference" and x["status"] == "pass" for x in RESULTS):
            live_workflows(args.ollama_url, live_model or args.ollama_model, args.embedding_model, args.workflow_timeout)
        else: record("live_workflows", "blocked", "Requires a successful live Ollama inference check; rerun with --inference and an installed model.")
    summary = {"created_at": datetime.now(timezone.utc).isoformat(), "platform": platform.platform(),
               "results": RESULTS, "counts": {s: sum(1 for x in RESULTS if x["status"] == s) for s in sorted({x["status"] for x in RESULTS})}}
    path = Path(args.report); path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\nDiagnostic report:", path.resolve()); print(json.dumps(summary["counts"], indent=2))
    return 1 if any(x["status"] == "fail" for x in RESULTS) else 0

if __name__ == "__main__": raise SystemExit(main())
