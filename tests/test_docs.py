"""Documentation guards: the API route table is generated from the app and must be current; every referenced document exists; version/revision claims match the code;
and claims that were true only at earlier checkpoints must not reappear in the current documents."""
import importlib.util, re
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
CURRENT = ["README.md", "INSTALLATION.md", "WINDOWS_SETUP.md", "USER_GUIDE.md", "API.md", "ARCHITECTURE.md", "DATABASE.md", "SECURITY.md", "TESTING.md",
           "KNOWN_ISSUES.md", "TROUBLESHOOTING.md", "CHANGELOG.md", "RELEASE_NOTES.md", "MODEL_SETUP.md", "WINDOWS_11_INTEGRATION.md", "postgres-native-setup.md", "PROGRESS.md"]

def _gen():
    spec = importlib.util.spec_from_file_location("gen_api_doc", ROOT / "scripts" / "gen_api_doc.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m

def test_current_documents_exist_and_historical_ones_are_archived():
    for n in CURRENT: assert (ROOT / n).is_file(), f"missing {n}"
    assert (ROOT / "docs" / "history" / "README.md").is_file()
    for old in ("FINAL_KNOWN_ISSUES.md", "FINAL_TEST_RESULTS.md", "PHASE2_HANDOVER.md", "BASELINE_REPORT.md"): assert not (ROOT / old).exists(), f"{old} belongs in docs/history"

def test_api_route_table_is_generated_and_current():
    g = _gen(); text = (ROOT / "API.md").read_text()
    block = text[text.index(g.START) + len(g.START): text.index(g.END)].strip()
    assert block == g.table().strip(), "API.md is stale: run `python scripts/gen_api_doc.py`"
    n = sum(len(v) for v in g.routes().values()); assert n >= 150 and len(re.findall(r"^\| (GET|POST|PUT|PATCH|DELETE) \|", block, re.M)) == n

def test_every_referenced_document_or_script_exists():
    names = set()
    for n in CURRENT + ["setup.ps1", "run.ps1", "stop.ps1", "check-environment.ps1", "windows-integration.ps1", "windows-live-workflows.ps1", "restart-test.ps1", ".env.example", "run.sh"]:
        t = (ROOT / n).read_text(encoding="utf-8")
        names |= set(re.findall(r"\]\(([A-Za-z0-9_./-]+\.md)\)", t)) | set(re.findall(r"\b([A-Z][A-Z0-9_]{2,}\.md)\b", t))
    missing = sorted(x for x in names if not (ROOT / x).exists() and not (ROOT / "docs" / "history" / x).exists() and not x.startswith("/"))
    assert not missing, f"documents referenced but absent: {missing}"
    # docs that point at root files must not point at archived ones
    for n in CURRENT:
        t = (ROOT / n).read_text(encoding="utf-8")
        if n != "PROGRESS.md" and n != "CHANGELOG.md": assert not re.search(r"\b(FINAL_KNOWN_ISSUES|FINAL_TEST_RESULTS|PHASE2_HANDOVER|FINAL_IMPLEMENTATION_STATUS|BASELINE_REPORT)\.md", t), n

def test_version_and_schema_revision_claims_match_the_code():
    from nexora import core
    from nexora.main import app
    assert app.version == "0.7.0" and core.head_revision() == "0006"
    for n in ("README.md", "API.md", "RELEASE_NOTES.md", "TESTING.md"): assert app.version in (ROOT / n).read_text(encoding="utf-8"), n
    assert "0006" in (ROOT / "DATABASE.md").read_text(encoding="utf-8") and "0001–0006" in (ROOT / "ARCHITECTURE.md").read_text(encoding="utf-8")
    assert "# Changelog" in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8") and "0.7.0" in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")[:600]

def test_current_docs_do_not_repeat_claims_that_are_no_longer_true():
    stale = [r"npm install (did not complete|timed out)", r"no (package )?lockfile", r"has no verified package lock", r"23 (sandbox )?tests", r"Backup/restore is not implemented",
             r"102 passed", r"http://127\.0\.0\.1:5173`?\.? ?The backend", r"not yet integrated with a dev studio", r"encrypted provider credential storage remain outstanding", r"revision `0005`"]
    for n in CURRENT:
        if n in ("CHANGELOG.md", "PROGRESS.md"): continue          # history lives there
        t = (ROOT / n).read_text(encoding="utf-8")
        for pat in stale: assert not re.search(pat, t, re.I), f"{n}: stale claim /{pat}/"

def test_environment_example_documents_every_setting_the_docs_name():
    env = (ROOT / ".env.example").read_text(encoding="utf-8")
    for var in ("NEXORA_RATE_LIMIT", "NEXORA_AUTH_RATE_LIMIT", "NEXORA_HEAVY_RATE_LIMIT", "NEXORA_SECRET_KEY", "TESSERACT_CMD", "NEXORA_BACKUP_KEEP", "NEXORA_DATABASE_URL", "NEXORA_WORKSPACE", "NEXORA_BACKUP_DIR", "NEXORA_TRUST_PROXY"):
        assert var in env, var
