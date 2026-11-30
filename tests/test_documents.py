"""Document Studio tests. Extraction/validation/retrieval tests use real generated files. Model-backed tests use an Ollama *protocol stub*
(proves our request/citation/validation handling, not model quality). OCR tests run real Tesseract when installed and are skipped otherwise."""
import io, json, re, zipfile, pytest
from test_app import c, A, B
from stubs import OllamaStub
from fixtures_files import make_pdf, make_docx, make_xlsx, png_bytes, scanned_pdf
from nexora import core, docstudio

def up(name, raw, h=A):
    return c.post(f"/api/documents?name={name}", content=raw, headers=h)
@pytest.fixture
def stub(monkeypatch):
    holder = {}
    def reply(msgs, model):
        last = msgs[-1]["content"]
        if "FIELDS:" in last:
            return holder.get("extract", '{"fields": {}, "evidence": {}}')
        if "partial summaries" in last: return "COMBINED SUMMARY"
        if "SOURCES:" in last: return holder.get("qa", "The budget was approved [S1].")
        if "=== D1" in last: return "Similar topics [D1] [D2]. They differ in scope."
        if "TEXT:" in last: return holder.get("sum", "A short summary (p.1).")
        return "ok"
    s = OllamaStub(reply); s.h = holder; monkeypatch.setenv("OLLAMA_URL", s.url); core.invalidate_settings(); yield s; s.close(); core.invalidate_settings()
@pytest.fixture
def nomodel(monkeypatch): monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9"); core.invalidate_settings()
tess = pytest.mark.skipif(not docstudio.ocr_status()["available"], reason="Tesseract not installed - OCR tests not run")

# ---------------- extraction ----------------
def test_txt_and_markdown_sections_and_page_refs():
    r = up("guide.md", b"# Intro\nHello world.\n\n# Budget\nThe quarterly budget is approved.").json()
    assert r["kind"] == "md" and r["extract_status"] == "ok" and r["pages"] == 2 and r["unit"] == "section"
    p = c.get(f"/api/documents/{r['id']}/preview", headers=A).json()
    assert [x["label"] for x in p["pages_data"]] == ["Intro", "Budget"] and "approved" in p["pages_data"][1]["text"]

def test_csv_table_extraction_and_row_blocks():
    rows_ = "\n".join(f"{i},name{i}" for i in range(450)); r = up("t.csv", ("id,name\n" + rows_).encode()).json()
    assert r["pages"] == 3 and r["tables"] == 1
    p = c.get(f"/api/documents/{r['id']}/preview", headers=A).json(); assert p["tables"][0]["total_rows"] == 450 and len(p["tables"][0]["rows"]) == docstudio.MAX_TABLE_ROWS and p["labels"]["1"] == "rows 1-200"

def test_xlsx_sheets_and_tables():
    r = up("book.xlsx", make_xlsx()).json(); assert r["extract_status"] == "ok" and r["pages"] == 2 and r["unit"] == "sheet"
    p = c.get(f"/api/documents/{r['id']}/preview", headers=A).json(); assert [x["label"] for x in p["pages_data"]] == ["Sales", "Notes"]
    assert "apple" in p["pages_data"][0]["text"] and p["tables"][0]["rows"][1] == ["apple", 3, 1.5]

def test_docx_headings_paragraphs_and_tables():
    r = up("report.docx", make_docx()).json(); assert r["extract_status"] == "ok" and r["tables"] == 1 and r["pages"] >= 2
    p = c.get(f"/api/documents/{r['id']}/preview", headers=A).json(); labels = [x["label"] for x in p["pages_data"]]
    assert "Quarterly Report" in labels and any(l.startswith("Costs") for l in labels)
    assert p["tables"][0]["rows"] == [["Region", "Revenue"], ["North", "120"], ["South", "80"]]

def test_pdf_pages_text_and_table():
    pdf = make_pdf(["Alpha page one about solar energy", "Beta page two about wind turbines"], table=[["city", "pop"], ["Oslo", "700"], ["Rome", "2800"]])
    r = up("energy.pdf", pdf).json(); assert r["extract_status"] == "ok" and r["pages"] == 2 and r["unit"] == "page"
    p = c.get(f"/api/documents/{r['id']}/preview?page=2", headers=A).json(); assert "wind turbines" in p["pages_data"][0]["text"] and p["pages_data"][0]["page"] == 2
    full = c.get(f"/api/documents/{r['id']}/preview", headers=A).json(); assert full["tables"] and any(cell == "Oslo" for t in full["tables"] for row in t["rows"] for cell in row) and full["tables"][0]["page"] == 1
    f = c.get(f"/api/documents/{r['id']}/file", headers=A); assert f.status_code == 200 and f.content[:5] == b"%PDF-" and "sandbox" in f.headers["content-security-policy"]

@tess
def test_image_ocr_really_runs():
    r = up("scan.png", png_bytes("Invoice total 4521 EUR")).json()
    assert r["extract_status"] == "ok" and r["ocr_pages"] == 1
    t = c.get(f"/api/documents/{r['id']}/preview", headers=A).json()["pages_data"][0]["text"]; assert "4521" in t and "Invoice" in t
    assert "OCR" in r["extract_note"]

@tess
def test_scanned_pdf_uses_ocr():
    r = up("scanned.pdf", scanned_pdf("Scanned contract clause seven")).json()
    assert r["ocr_pages"] == 1 and r["extract_status"] == "ok"; assert "contract" in c.get(f"/api/documents/{r['id']}/preview", headers=A).json()["pages_data"][0]["text"].lower()

def test_ocr_unavailable_is_reported_honestly_never_claimed(monkeypatch):
    monkeypatch.setattr(docstudio, "tesseract_cmd", lambda: None)
    r = up("scan2.png", png_bytes()).json(); assert r["extract_status"] == "ocr_unavailable" and r["chars"] == 0 and r["ocr_pages"] == 0 and "not installed" in r["extract_note"]
    r2 = up("scanned2.pdf", scanned_pdf()).json(); assert r2["extract_status"] == "ocr_unavailable" and "OCR is unavailable" in r2["extract_note"]
    assert c.get(f"/api/documents/{r['id']}/file", headers=A).status_code == 200             # image is still stored and viewable
    assert c.get("/api/documents/capabilities", headers=A).json()["ocr"]["available"] is False
    r3 = up("mixed.pdf", make_pdf(["Has text on this first page", ""])).json(); assert r3["extract_status"] == "partial"

# ---------------- validation / security ----------------
def test_validation_rejects_mismatches_corruption_and_dangerous_files():
    assert up("x.exe", b"MZ").status_code == 415 and up("noext", b"abc").status_code == 415
    assert up("fake.pdf", b"just text").status_code == 422 and up("fake.docx", make_pdf(["x"])).status_code == 422
    assert up("book.docx", make_xlsx()).status_code == 422                       # a real zip, but an xlsx masquerading as docx
    assert up("corrupt.pdf", b"%PDF-1.4 garbage").status_code == 422 and up("corrupt.png", b"\x89PNG\r\n\x1a\nxxxx").status_code == 422
    assert up("x.png", b"plain text").status_code == 422 and up("big.pdf", b"%PDF-" + b"0" * (docstudio.BIN_LIMIT + 1)).status_code == 413
    assert up("a.txt", b"a" * 2_000_001).status_code == 413 and up("b.txt", b"\xff\xfe\x00\x01").status_code == 422
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z: z.writestr("word/document.xml", "x"); z.writestr("word/vbaProject.bin", "x")
    r = up("macro.docx", b.getvalue()); assert r.status_code == 422 and "macro" in r.json()["detail"]
    assert up("../../evil.txt", b"hi").json()["name"] == "evil.txt"

def test_user_isolation_everywhere(nomodel):
    d = up("secret.txt", b"alice private budget numbers").json()["id"]
    for path in (f"/api/documents/{d}", f"/api/documents/{d}/preview", f"/api/documents/{d}/file", f"/api/documents/{d}/report.md"):
        assert c.get(path, headers=B).status_code == 404, path
    assert c.get("/api/documents/search?q=budget", headers=B).json()["results"] == [] and all(x["id"] != d for x in c.get("/api/documents", headers=B).json())
    assert c.delete(f"/api/documents/{d}", headers=B).status_code == 404
    assert c.post("/api/documents/ask", headers=B, json={"question": "budget?", "document_ids": [d]}).status_code == 404
    assert c.post(f"/api/documents/{d}/summarize", headers=B, json={}).status_code == 404

# ---------------- retrieval ----------------
def test_lexical_retrieval_reports_mode_and_finds_exact_terms(nomodel):
    a = up("solar.txt", b"Solar panels convert sunlight into electricity using photovoltaic cells.").json()["id"]; up("cook.txt", b"Bake the bread at 220 degrees for thirty minutes.")
    r = c.get("/api/documents/search?q=photovoltaic electricity", headers=A).json()
    assert r["mode"] == "lexical" and r["results"][0]["document_id"] == a and r["results"][0]["locator"].startswith("solar.txt")

def test_semantic_retrieval_uses_embedding_model_and_reports_it(stub):
    d = up("wind.txt", b"Wind turbines generate power from moving air across large blades.").json()
    assert d["embed_status"] == "semantic"
    assert core.rows("SELECT emb_model FROM doc_chunks WHERE document_id=?", (d["id"],))[0]["emb_model"].startswith("ollama:")
    r = c.get("/api/documents/search?q=turbines blades power", headers=A).json(); assert r["mode"] == "semantic" and r["results"][0]["document_id"] == d["id"] and r["results"][0]["cosine"] > 0.3
    assert any(p == "/api/embed" for p, _ in stub.requests)

def test_stale_chunks_are_reembedded_when_model_changes(stub, monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9"); core.invalidate_settings()
    d = up("old.txt", b"Glaciers melt slowly under warming temperatures.").json(); assert d["embed_status"] == "lexical"
    monkeypatch.setenv("OLLAMA_URL", stub.url); core.invalidate_settings()
    r = c.get("/api/documents/search?q=glaciers warming", headers=A).json(); assert r["mode"] == "semantic" and r["results"]
    assert core.rows("SELECT emb_model FROM doc_chunks WHERE document_id=?", (d["id"],))[0]["emb_model"].startswith("ollama:")

def test_legacy_substring_search_still_works():
    up("legacy.md", b"# Plan\nThe quarterly budget is approved."); assert c.get("/api/documents?q=BUDGET", headers=A).json()[0]["snippet"].count("budget") == 1

# ---------------- model-backed features (protocol stub) ----------------
def test_qa_returns_sources_citation_mapping_and_saves_history(stub):
    d = up("minutes.pdf", make_pdf(["Meeting minutes\nThe quarterly budget is approved by the board.", "Appendix\nNothing else."])).json()["id"]
    r = c.post("/api/documents/ask", headers=A, json={"question": "Was the budget approved?", "document_ids": [d]}).json()
    assert r["cited"] == [1] and r["grounded"] and r["sources"][0]["page"] == 1 and "minutes.pdf — page 1" in r["sources"][0]["locator"] and r["provider"] == "ollama"
    prompt = [b for p, b in stub.requests if p == "/api/chat"][-1]["messages"]; assert "[S1]" in prompt[-1]["content"] and "ONLY the numbered SOURCES" in prompt[0]["content"]
    h = c.get("/api/documents/history", headers=A).json(); assert h[0]["kind"] == "qa" and h[0]["document_ids"] == [d]
    assert c.get(f"/api/documents/analyses/{r['analysis_id']}", headers=B).status_code == 404 and all(x["id"] != r["analysis_id"] for x in c.get("/api/documents/history", headers=B).json())
    md = c.get(f"/api/documents/analyses/{r['analysis_id']}/export.md", headers=A).text; assert "[S1]" in md and "minutes.pdf" in md
    pdf = c.get(f"/api/documents/analyses/{r['analysis_id']}/export.pdf", headers=A); assert pdf.content[:5] == b"%PDF-"

def test_qa_flags_invented_citations(stub):
    d = up("one.txt", b"The budget is approved.").json()["id"]; stub.h["qa"] = "Approved [S1] and also [S9]."
    r = c.post("/api/documents/ask", headers=A, json={"question": "budget approved?", "document_ids": [d]}).json(); assert r["invalid_citations"] == [9] and r["grounded"] is False
    stub.h["qa"] = "Approved with no citation."; r = c.post("/api/documents/ask", headers=A, json={"question": "budget approved?", "document_ids": [d]}).json(); assert r["cited"] == [] and r["grounded"] is False

def test_qa_without_model_is_503_not_fabricated(nomodel):
    d = up("m.txt", b"The budget is approved.").json()["id"]
    r = c.post("/api/documents/ask", headers=A, json={"question": "budget?", "document_ids": [d]}); assert r.status_code == 503 and "fabricated" in r.json()["detail"]
    assert c.post(f"/api/documents/{d}/summarize", headers=A, json={}).status_code == 503

def test_qa_with_no_matching_passage_does_not_call_model(stub):
    d = up("m2.txt", b"Bananas are yellow.").json()["id"]; n = len(stub.requests)
    r = c.post("/api/documents/ask", headers=A, json={"question": "quantum chromodynamics lattice", "document_ids": [d]}).json()
    assert r["sources"] == [] and r["grounded"] is False and not any(p == "/api/chat" for p, _ in stub.requests[n:])

def test_summarize_single_and_map_reduce(stub):
    d = up("s.txt", b"Short text about trees.").json()["id"]; r = c.post(f"/api/documents/{d}/summarize", headers=A, json={"style": "bullets"}).json()
    assert r["summary"].startswith("A short summary") and r["sections_summarized"] == 1 and r["pages_covered"] == [1, 1]
    n0 = len([1 for p, _ in stub.requests if p == "/api/chat"])
    big = up("long.pdf", make_pdf([("word " * 40 + "\n") * 40 for _ in range(10)])).json()["id"]
    r = c.post(f"/api/documents/{big}/summarize", headers=A, json={"style": "detailed"}).json()
    assert r["sections_summarized"] > 1 and r["summary"] == "COMBINED SUMMARY" and len([1 for p, _ in stub.requests if p == "/api/chat"]) - n0 == r["sections_summarized"] + 1
    assert c.post(f"/api/documents/{d}/summarize", headers=A, json={"style": "bad"}).status_code == 422

def test_summarize_empty_document_is_422_not_invented(stub, monkeypatch):
    monkeypatch.setattr(docstudio, "tesseract_cmd", lambda: None); d = up("blank.png", png_bytes()).json()["id"]
    r = c.post(f"/api/documents/{d}/summarize", headers=A, json={}); assert r.status_code == 422 and "no extracted text" in r.json()["detail"]

def test_compare_documents(stub):
    a = up("a.txt", b"Document A discusses solar power.").json()["id"]; b = up("b.txt", b"Document B discusses wind power.").json()["id"]
    r = c.post("/api/documents/compare", headers=A, json={"document_ids": [a, b], "focus": "energy"}).json(); assert r["cited_documents"] == [1, 2] and [d["name"] for d in r["documents"]] == ["a.txt", "b.txt"]
    assert c.post("/api/documents/compare", headers=A, json={"document_ids": [a]}).status_code == 422
    assert c.post("/api/documents/compare", headers=B, json={"document_ids": [a, b]}).status_code == 404

def test_structured_extraction_verifies_evidence_against_document(stub):
    d = up("inv.txt", b"Invoice 77 issued to ACME Corp. Total due: 4521 EUR by 2026-12-01.").json()["id"]
    stub.h["extract"] = json.dumps({"fields": {"customer": "ACME Corp", "total": "4521 EUR", "po_number": "PO-9"}, "evidence": {"customer": "issued to ACME Corp", "total": "Total due: 4521 EUR", "po_number": "PO number PO-9"}})
    r = c.post(f"/api/documents/{d}/extract", headers=A, json={"schema": {"customer": "buyer", "total": "amount due", "po_number": "purchase order"}}).json()
    f = r["fields"]; assert f["customer"]["verified"] and f["total"]["verified"] and f["total"]["page"] == 1
    assert f["po_number"]["verified"] is False and f["po_number"]["evidence"] is None and r["unverified_fields"] == ["po_number"]
    stub.h["extract"] = "I could not do that"; assert c.post(f"/api/documents/{d}/extract", headers=A, json={"schema": {"x": "y"}}).status_code == 502
    assert c.post(f"/api/documents/{d}/extract", headers=A, json={"schema": {"bad/name": "y"}}).status_code == 422

def test_reports_and_delete_removes_derived_data(stub):
    d = up("rep.xlsx", make_xlsx()).json()["id"]; c.post(f"/api/documents/{d}/summarize", headers=A, json={})
    md = c.get(f"/api/documents/{d}/report.md", headers=A).text; assert "extraction status: **ok**" in md and "apple" in md and "Latest summary" in md
    assert c.get(f"/api/documents/{d}/report.pdf", headers=A).content[:5] == b"%PDF-" and c.get(f"/api/documents/{d}/report.docx", headers=A).status_code == 404
    assert c.delete(f"/api/documents/{d}", headers=A).status_code == 200
    assert not core.rows("SELECT 1 FROM doc_chunks WHERE document_id=?", (d,)) and not core.rows("SELECT 1 FROM doc_pages WHERE document_id=?", (d,))
    assert all(d not in x["document_ids"] for x in c.get("/api/documents/history", headers=A).json())

def test_duplicate_detection_and_capabilities():
    raw = b"identical content here"; first = up("d1.txt", raw).json(); second = up("d2.txt", raw).json(); assert second["duplicate_of"] == first["id"]
    cap = c.get("/api/documents/capabilities", headers=A).json(); assert "pdf" in cap["types"] and cap["parsers_installed"] and cap["limits"]["binary_bytes"] == docstudio.BIN_LIMIT
