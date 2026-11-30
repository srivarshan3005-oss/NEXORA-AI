"""Per-package dependency check for NEXORA (standard library only; run it with the project's venv python).

    python scripts/check_python_deps.py            human-readable table
    python scripts/check_python_deps.py --json     machine-readable (used by check-environment.ps1 and setup.ps1)

Every package is imported AND exercised in its OWN child process, so one failing native library (for example a DLL that Windows
Application Control refuses to load) is reported against that package only, and can never make the others look missing or crash the checker.
Exit code 1 when a REQUIRED package fails, 0 otherwise. Changes nothing on disk.
"""
import importlib, importlib.metadata as md, io, json, os, re, subprocess, sys, time, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLOCK_RE = re.compile(r"Application Control|Code Integrity|blocked this file|policy has blocked|WDAC|AppLocker|DLL load failed", re.I)


def _png():
    from PIL import Image
    b = io.BytesIO(); Image.new("RGB", (4, 4), "white").save(b, "PNG"); b.seek(0)
    im = Image.open(b); im.load(); assert im.size == (4, 4)
    return "PNG encode/decode ok"


def _pdf_bytes():
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 100] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>"]
    stream = b"BT /F1 12 Tf 10 50 Td (NEXORA check) Tj ET"
    objs += [b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1): offs.append(len(out)); out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out); out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)


def _pdfplumber():
    import pdfplumber
    with pdfplumber.open(io.BytesIO(_pdf_bytes())) as pdf: t = pdf.pages[0].extract_text() or ""
    assert "NEXORA" in t, "text extraction returned %r" % t
    return "PDF text extraction ok"


def _sqlalchemy():
    import sqlalchemy as sa
    with sa.create_engine("sqlite://").connect() as c: assert c.execute(sa.text("select 1")).scalar() == 1
    return "in-memory SQLite query ok"


def _cryptography():
    from cryptography.fernet import Fernet
    k = Fernet.generate_key(); assert Fernet(k).decrypt(Fernet(k).encrypt(b"x")) == b"x"
    return "Fernet encrypt/decrypt ok"


def _openpyxl():
    import openpyxl
    from openpyxl.xml import LXML
    wb = openpyxl.Workbook(); wb.active.append(["a", 1]); b = io.BytesIO(); wb.save(b); b.seek(0)
    assert openpyxl.load_workbook(b).active["B1"].value == 1
    return "XLSX write/read ok (XML parser: %s)" % ("lxml" if LXML else "standard library")


def _reportlab():
    from reportlab.pdfgen import canvas
    b = io.BytesIO(); c = canvas.Canvas(b); c.drawString(10, 10, "x"); c.save(); assert b.getvalue()[:5] == b"%PDF-"
    return "PDF generation ok"


def _docx_reader():
    sys.path.insert(0, ROOT)
    from nexora.docx_reader import read_docx
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"; b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{ns}"><w:body><w:p><w:r><w:t>hello</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>c</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>')
    items = read_docx(b.getvalue()); assert items[0][1] == "hello" and items[1][1] == [["c"]], items
    return "built-in DOCX reader ok (standard library only)"


def _pdfium():
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(_pdf_bytes()); img = pdf[0].render(scale=0.5).to_pil(); assert img.size[0] > 0
    return "PDF page rendering ok (used for OCR of scanned PDFs)"


def _tz():
    import zoneinfo; zoneinfo.ZoneInfo("Europe/Oslo"); return "IANA time zones ok"


def _imp(module, note=""):
    def f(): importlib.import_module(module); return ("import ok" + note)
    return f

# key, pip distribution, import/smoke callable, required?, windows-only?
CHECKS = [
    ("fastapi", "fastapi", _imp("fastapi"), True, False), ("starlette", "starlette", _imp("starlette"), True, False), ("pydantic", "pydantic", _imp("pydantic"), True, False),
    ("uvicorn", "uvicorn", _imp("uvicorn"), True, False), ("httpx", "httpx", _imp("httpx"), True, False), ("sqlalchemy", "SQLAlchemy", _sqlalchemy, True, False),
    ("alembic", "alembic", _imp("alembic"), True, False), ("python-dotenv", "python-dotenv", _imp("dotenv"), True, False),
    ("pdfplumber", "pdfplumber", _pdfplumber, True, False), ("pillow", "pillow", _png, True, False), ("cryptography", "cryptography", _cryptography, True, False),
    ("reportlab", "reportlab", _reportlab, True, False), ("tzdata", "tzdata", _tz, True, True),
    ("docx-reader", None, _docx_reader, True, False),
    ("openpyxl", "openpyxl", _openpyxl, False, False), ("psycopg", "psycopg", _imp("psycopg"), False, False),
    # Native helper libraries pulled in by the packages above. Each ships its own binary, so each is probed on its own.
    ("pypdfium2", "pypdfium2", _pdfium, False, False), ("charset-normalizer", "charset-normalizer", _imp("charset_normalizer"), False, False),
    ("cffi", "cffi", _imp("cffi"), False, False), ("pyyaml", "PyYAML", _imp("yaml"), False, False), ("greenlet", "greenlet", _imp("greenlet"), False, False),
]
LABELS = {"docx-reader": "DOCX reader (built-in)", "python-dotenv": "python-dotenv"}


def run_one(key):
    """Child-process body: exercise one package and print a JSON result."""
    spec = next(c for c in CHECKS if c[0] == key); r = {"key": key, "ok": False}
    try:
        r["detail"] = spec[2](); r["ok"] = True
    except BaseException as e:   # includes ImportError('DLL load failed ...'), OSError, AssertionError
        r["error"] = f"{type(e).__name__}: {str(e)[:400]}"; r["blocked_by_policy"] = bool(BLOCK_RE.search(str(e)))
        for attr in ("path", "name", "filename"):
            if getattr(e, attr, None): r["file" if attr != "name" else "module"] = str(getattr(e, attr))
    print(json.dumps(r))


def check(key, dist, timeout=90):
    t = time.time()
    try: p = subprocess.run([sys.executable, os.path.abspath(__file__), "--child", key], capture_output=True, text=True, timeout=timeout, cwd=ROOT)
    except subprocess.TimeoutExpired: return {"key": key, "ok": False, "error": f"timed out after {timeout}s"}
    try: r = json.loads(p.stdout.strip().splitlines()[-1])
    except Exception: r = {"key": key, "ok": False, "error": f"child process died (exit {p.returncode}): {(p.stderr or p.stdout).strip()[-300:] or 'no output'}"}
    if dist:
        try: r["version"] = md.version(dist)
        except md.PackageNotFoundError: r["version"] = None; r.setdefault("not_installed", not r["ok"])
    r["seconds"] = round(time.time() - t, 2); return r


def lxml_info():
    """lxml is NOT required by NEXORA. It is reported only so a blocked copy sitting in the venv is explained instead of alarming."""
    code = "import lxml.etree as e; print(e.LXML_VERSION)"
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, timeout=60)
    if p.returncode == 0: return {"key": "lxml", "ok": True, "detail": f"installed and loadable (v{p.stdout.strip()}); NEXORA does not need it", "required": False, "info": True}
    msg = (p.stderr.strip().splitlines() or [""])[-1]
    try: md.version("lxml"); present = True
    except md.PackageNotFoundError: present = False
    if not present: return {"key": "lxml", "ok": True, "detail": "not installed (not required by NEXORA)", "required": False, "info": True}
    return {"key": "lxml", "ok": True, "detail": ("installed but cannot be loaded here (" + msg[:160] + "); harmless - NEXORA does not use lxml"), "required": False, "info": True, "blocked_by_policy": bool(BLOCK_RE.search(msg))}


def main(argv):
    if len(argv) >= 3 and argv[1] == "--child": return run_one(argv[2]) or 0
    results = []
    for key, dist, _f, req, win_only in CHECKS:
        if win_only and os.name != "nt": continue
        r = check(key, dist); r.update(required=req, label=LABELS.get(key, key)); results.append(r)
    results.append({**lxml_info(), "label": "lxml (not needed)"})
    failed = [r for r in results if not r["ok"] and r["required"]]
    out = {"python": sys.version.split()[0], "executable": sys.executable, "results": results, "required_failed": [r["key"] for r in failed], "ok": not failed}
    if "--json" in argv: print(json.dumps(out)); return 1 if failed else 0
    print(f"Python {out['python']}  ({sys.executable})\n")
    for r in results:
        tag = "[ OK ]" if r["ok"] else ("[FAIL]" if r["required"] else "[WARN]"); v = f" {r['version']}" if r.get("version") else ""
        print(f"{tag} {r['label']:<24}{v:<12} {r.get('detail') or r.get('error')}")
        if r.get("blocked_by_policy") and not r["ok"]:
            print("       Windows Application Control / Code Integrity blocked a native file" + (f": {r['file']}" if r.get("file") else "") +
                  ".\n       Do not disable the policy. Ask your administrator to allow that signed file, or run NEXORA under WSL2/Linux (see WINDOWS_SETUP.md).")
    print(f"\n{len(failed)} required package(s) failing." if failed else "\nAll required Python packages work.")
    return 1 if failed else 0


if __name__ == "__main__": sys.exit(main(sys.argv))
