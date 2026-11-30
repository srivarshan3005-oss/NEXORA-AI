"""DOCX regression tests. Everything here runs WITHOUT python-docx / lxml, so it also runs on machines where Windows Application
Control blocks lxml's native DLL. Parity tests against python-docx run only where python-docx can actually be imported; otherwise they
are reported as skipped with the real import error (never faked as passed)."""
import io, json, os, random, re, subprocess, sys, textwrap, zipfile, pytest
from pathlib import Path
from docx_builder import DocxBuilder, quarterly_report
from nexora import docx_reader as dr
from nexora.docx_reader import DocxError, read_docx, parse_xml

ROOT = Path(__file__).resolve().parent.parent


def _python_docx():
    try:
        import docx
        return docx, None
    except ImportError as e:   # includes "DLL load failed while importing etree"
        return None, f"{type(e).__name__}: {e}"


# ---------------- reading semantics ----------------
def test_headings_paragraphs_and_tables_in_document_order():
    items = read_docx(quarterly_report())
    assert [(k, v if k == "p" else None, s) for k, v, s in items if k == "p"] == [
        ("p", "Quarterly Report", "Heading 1"), ("p", "Revenue grew strongly in the northern region.", "Normal"),
        ("p", "Costs", "Heading 2"), ("p", "Operating costs were stable.", "Normal")]
    assert [k for k, _, _ in items] == ["p", "p", "p", "p", "tbl"]
    assert items[-1][1] == [["Region", "Revenue"], ["North", "120"], ["South", "80"]]


def test_title_style_and_non_paragraph_style_ids_fall_back_to_default():
    items = read_docx(DocxBuilder().title("My Title").raw('<w:p><w:pPr><w:pStyle w:val="Heading9"/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>')
                      .raw('<w:p><w:pPr><w:pStyle w:val="NoSuchStyle"/></w:pPr><w:r><w:t>y</w:t></w:r></w:p>').to_bytes())
    assert [(v, s) for _, v, s in items] == [("My Title", "Title"), ("x", "Normal"), ("y", "Normal")]


def test_missing_styles_part_means_no_headings_but_text_is_still_read():
    items = read_docx(DocxBuilder(styles=False).heading("Intro").paragraph("body").to_bytes())
    assert [(v, s) for _, v, s in items] == [("Intro", ""), ("body", "")]


def test_run_level_text_semantics():
    b = DocxBuilder().runs(["a", ("tab",), "b", ("br",), "c", ("br", "page"), "d", ("cr",), "e", ("nbh",), "f", ("ptab",), "g", ("link", " link"), "<&>"]).to_bytes()
    assert read_docx(b)[0][1] == "a\tb\nc" + "d\ne-f\tg link<&>"


def test_text_inside_tracked_changes_and_content_controls_matches_previous_python_docx_behaviour():
    # python-docx only reads direct runs/hyperlinks; the replacement mirrors that exactly (documented in KNOWN_ISSUES.md).
    b = DocxBuilder().raw('<w:p><w:r><w:t>kept </w:t></w:r><w:ins w:id="1"><w:r><w:t>inserted</w:t></w:r></w:ins></w:p>').to_bytes()
    assert read_docx(b)[0][1] == "kept "


def test_table_spans_vertical_merge_grid_before_and_nested_content():
    b = DocxBuilder().table([
        [{"text": "Wide", "span": 2}, "C"],
        [{"text": "Tall", "vmerge": "restart"}, "r2c2", "r2c3"],
        [{"text": "", "vmerge": True}, "r3c2", "r3c3"],
        {"cells": ["only", "two"], "grid_before": 1},
        [{"paras": ["line1", "line2"]}, "x", "y"],
    ]).to_bytes()
    rows = read_docx(b)[0][1]
    assert rows == [["Wide", "Wide", "C"], ["Tall", "r2c2", "r2c3"], ["Tall", "r3c2", "r3c3"], ["only", "two"], ["line1\nline2", "x", "y"]]


def test_main_part_is_located_through_relationships_not_a_fixed_path():
    b = DocxBuilder(main_part="word/document2.xml").paragraph("found via rels").to_bytes()
    assert read_docx(b)[0][1] == "found via rels"


def test_empty_document_returns_no_items_with_text():
    assert [v for k, v, _ in read_docx(DocxBuilder().to_bytes())] == []


# ---------------- malformed / hostile input: explicit errors, never silent success ----------------
def _zip(parts):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, d in parts.items(): z.writestr(n, d)
    return b.getvalue()


def test_corrupt_and_incomplete_packages_raise_docxerror():
    with pytest.raises(DocxError, match="corrupt zip"): read_docx(b"PK\x03\x04 not really a zip")
    with pytest.raises(DocxError, match="no main document"): read_docx(_zip({"hello.txt": "x"}))
    with pytest.raises(DocxError, match="not well-formed"): read_docx(_zip({"word/document.xml": "<w:document"}))
    with pytest.raises(DocxError, match="not well-formed"): read_docx(_zip({"word/document.xml": ""}))


def test_unsupported_strict_namespace_is_reported_not_returned_as_empty():
    strict = '<?xml version="1.0"?><document xmlns="http://purl.oclc.org/ooxml/wordprocessingml/main"><body/></document>'
    with pytest.raises(DocxError, match="unsupported Word document variant"): read_docx(_zip({"word/document.xml": strict}))


def test_dtd_and_entity_declarations_are_refused():
    bomb = ('<?xml version="1.0"?><!DOCTYPE d [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>'
            f'<w:document xmlns:w="{dr.W}"><w:body><w:p><w:r><w:t>&b;</w:t></w:r></w:p></w:body></w:document>')
    with pytest.raises(DocxError, match="DTD or entity"): read_docx(_zip({"word/document.xml": bomb}))
    xxe = f'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/passwd">]><w:document xmlns:w="{dr.W}"><w:body/></w:document>'
    with pytest.raises(DocxError, match="DTD or entity"): parse_xml(xxe.encode(), "probe")


def test_oversized_xml_part_is_refused(monkeypatch):
    monkeypatch.setattr(dr, "MAX_PART_BYTES", 2000)
    big = DocxBuilder().paragraph("x" * 5000).to_bytes()
    with pytest.raises(DocxError, match="too large"): read_docx(big)


def test_utf16_xml_part_is_parsed_and_dtd_still_refused():
    xml = f'<?xml version="1.0" encoding="UTF-16"?><w:document xmlns:w="{dr.W}"><w:body><w:p><w:r><w:t>héllo €</w:t></w:r></w:p></w:body></w:document>'
    assert read_docx(_zip({"word/document.xml": xml.encode("utf-16")}))[0][1] == "héllo €"
    evil = xml.replace("?>", "?><!DOCTYPE d [<!ENTITY a 'x'>]>", 1)
    with pytest.raises(DocxError, match="DTD or entity"): read_docx(_zip({"word/document.xml": evil.encode("utf-16")}))


# ---------------- creation: the stdlib builder emits valid Word packages ----------------
def test_builder_output_is_a_wellformed_ooxml_package():
    z = zipfile.ZipFile(io.BytesIO(quarterly_report())); names = set(z.namelist())
    assert {"[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml", "word/_rels/document.xml.rels"} <= names and z.testzip() is None
    for n in names: parse_xml(z.read(n), n)   # every part is well-formed XML


def test_builder_round_trips_unicode_and_xml_special_characters():
    text = "Tëst – “quotes” & <tags> 日本語 🙂"
    assert read_docx(DocxBuilder().paragraph(text).to_bytes())[0][1] == text


@pytest.mark.skipif(_python_docx()[0] is None, reason=f"python-docx cannot be loaded here ({_python_docx()[1]}); parity with python-docx NOT verified in this environment")
def test_builder_files_open_in_python_docx():
    docx, _ = _python_docx()
    d = docx.Document(io.BytesIO(quarterly_report()))
    assert [p.text for p in d.paragraphs][0] == "Quarterly Report" and len(d.tables) == 1 and d.tables[0].cell(2, 1).text == "80"


# ---------------- parity with python-docx (only where it can be loaded) ----------------
def _docx_items(raw):
    docx, _ = _python_docx()
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    d = docx.Document(io.BytesIO(raw)); out = []
    for child in d.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(child, d); out.append(("p", p.text, (p.style.name if p.style is not None else "") or ""))
        elif tag == "tbl": out.append(("tbl", [[c.text for c in r.cells] for r in Table(child, d).rows], None))
    return out


def _random_doc(rng):
    b = DocxBuilder()
    for _ in range(rng.randint(1, 8)):
        k = rng.random()
        if k < .25: b.heading(f"H{rng.randint(1, 3)} {rng.random():.3f}", rng.randint(1, 3))
        elif k < .35: b.title("Title " + str(rng.random())[:6])
        elif k < .6: b.runs([rng.choice(["alpha", "béta", ("tab",), ("br",), ("br", "page"), ("cr",), ("nbh",), ("link", "lnk"), ""]) for _ in range(rng.randint(0, 6))], rng.choice([None, "Heading2", "Caption", "Heading9", "Ghost"]))
        else:
            cols, rows = rng.randint(1, 4), []
            for r in range(rng.randint(1, 4)):
                cells, used = [], 0
                while used < cols:
                    span = min(rng.randint(1, 2), cols - used); c = {"text": f"r{r}c{used}", "span": span}
                    if r > 0 and span == 1 and rng.random() < .3: c["vmerge"] = True
                    elif span == 1 and rng.random() < .2: c["vmerge"] = "restart"
                    cells.append(c); used += span
                rows.append(cells)
            for r in range(1, len(rows)):          # a vMerge continuation must sit under a cell with identical grid offset and span
                for i, c in enumerate(rows[r]):
                    if c.get("vmerge") is True:
                        off = sum(x["span"] for x in rows[r][:i]); above = 0; ok = False
                        for x in rows[r - 1]:
                            if above == off and x["span"] == c["span"]: ok = True
                            above += x["span"]
                        if not ok: c.pop("vmerge")
            b.table(rows)
    return b.to_bytes()


@pytest.mark.skipif(_python_docx()[0] is None, reason=f"python-docx cannot be loaded here ({_python_docx()[1]}); parity with python-docx NOT verified in this environment")
def test_parity_with_python_docx_on_randomised_documents():
    rng = random.Random(20261129)
    for i in range(150):
        raw = _random_doc(rng)
        assert read_docx(raw) == _docx_items(raw), f"document #{i} differs"


@pytest.mark.skipif(_python_docx()[0] is None, reason=f"python-docx cannot be loaded here ({_python_docx()[1]}); parity with python-docx NOT verified in this environment")
def test_parity_with_documents_authored_by_python_docx_itself():
    docx, _ = _python_docx()
    d = docx.Document(); d.add_heading("Quarterly Report", 1); d.add_paragraph("Body ").add_run("bold").bold = True
    d.add_heading("Costs", 2); t = d.add_table(rows=3, cols=3); t.cell(0, 0).merge(t.cell(0, 1)); t.cell(1, 2).merge(t.cell(2, 2)); t.cell(0, 0).text = "Merged"; t.cell(1, 2).text = "Tall"
    d.add_paragraph("x\ty").add_run().add_break(); d.add_paragraph("Quote", style="Quote"); d.add_page_break()
    b = io.BytesIO(); d.save(b)
    assert read_docx(b.getvalue()) == _docx_items(b.getvalue())


# ---------------- through the real API ----------------
def test_api_upload_preview_and_search_of_a_docx():
    from test_app import c, A
    r = c.post("/api/documents?name=report.docx", content=quarterly_report(), headers=A).json()
    assert r["extract_status"] == "ok" and r["tables"] == 1 and r["pages"] >= 2
    p = c.get(f"/api/documents/{r['id']}/preview", headers=A).json()
    assert "Quarterly Report" in [x["label"] for x in p["pages_data"]] and p["tables"][0]["rows"][2] == ["South", "80"]
    assert any("northern region" in x["text"] for x in p["pages_data"])


def test_api_reports_empty_docx_honestly_and_rejects_broken_ones_with_422_not_500():
    from test_app import c, A
    up = lambda n, raw: c.post(f"/api/documents?name={n}", content=raw, headers=A)
    r = up("empty.docx", DocxBuilder().to_bytes()).json(); assert r["extract_status"] == "empty"
    for name, raw in {"bad_xml.docx": _zip({"word/document.xml": "<w:document"}), "bomb.docx": _zip({"word/document.xml": '<!DOCTYPE d [<!ENTITY a "x">]><d/>'}),
                      "norels.docx": _zip({"word/styles.xml": "<x/>"}), "truncated.docx": quarterly_report()[:200]}.items():
        resp = up(name, raw); assert resp.status_code == 422, (name, resp.status_code, resp.text[:200])


def test_capabilities_report_each_parser_independently():
    from test_app import c, A
    cap = c.get("/api/documents/capabilities", headers=A).json()
    assert set(cap["parsers"]) == {"pdf", "xlsx", "images", "docx"} and cap["parsers"]["docx"]["available"] is True


# ---------------- the actual Windows failure mode, simulated ----------------
BLOCKED_LXML_PROBE = textwrap.dedent('''
    import sys, importlib.abc, io, json
    class Block(importlib.abc.MetaPathFinder):
        # Reproduces what Windows Application Control does to lxml: the import fails with ImportError, exactly like "DLL load failed while importing etree".
        def find_spec(self, name, path=None, target=None):
            if name == "lxml" or name.startswith("lxml."): raise ImportError("DLL load failed while importing etree: An Application Control policy has blocked this file.")
    sys.meta_path.insert(0, Block())
    sys.path[:0] = [sys.argv[1], sys.argv[2]]
    try:
        import lxml.etree; raise SystemExit("lxml unexpectedly importable")
    except ImportError: pass
    import openpyxl; from openpyxl.xml import LXML; assert LXML is False, "openpyxl must fall back to the standard library parser"
    from fixtures_files import make_docx, make_xlsx, make_pdf, png_bytes
    from nexora import docstudio
    d = docstudio.x_docx(make_docx()); x = docstudio.x_xlsx(make_xlsx()); p = docstudio.x_pdf(make_pdf(["Alpha page"], table=[["a", "b"], ["1", "2"]])); i = docstudio.x_image(png_bytes(), "png")
    ext, ex = docstudio.validate_and_extract("report.docx", make_docx())
    assert ext == "docx" and len(d.tables) == 1 and d.tables[0]["rows"][1] == ["North", "120"] and len(x.pages) == 2 and "Alpha" in p.pages[0][2]
    assert "lxml" not in sys.modules and "docx" not in sys.modules, sorted(m for m in sys.modules if m.split(".")[0] in ("lxml", "docx"))
    print(json.dumps({"ok": True}))
''')


def test_document_pipeline_works_when_lxml_cannot_be_loaded():
    r = subprocess.run([sys.executable, "-c", BLOCKED_LXML_PROBE, str(ROOT), str(ROOT / "tests")], capture_output=True, text=True, timeout=120, env={**os.environ, "NEXORA_DB": ":memory:"}, cwd=str(ROOT))
    assert r.returncode == 0 and '"ok": true' in r.stdout, r.stdout[-1500:] + r.stderr[-3000:]


# ---------------- guard rails against re-introducing the blocked dependency ----------------
def test_application_code_does_not_import_python_docx_or_lxml():
    pat = re.compile(r"^\s*(import|from)\s+(docx|lxml)\b", re.M)
    offenders = [str(p.relative_to(ROOT)) for p in (ROOT / "nexora").rglob("*.py") if pat.search(p.read_text(encoding="utf-8"))]
    assert offenders == []


def test_runtime_requirements_do_not_pull_in_lxml_or_python_docx():
    for f in ("requirements.txt", "requirements-dev.txt"):
        names = {re.split(r"[=<>!~\[; #]", l.strip(), 1)[0].lower() for l in (ROOT / f).read_text().splitlines() if l.strip() and not l.lstrip().startswith(("#", "-r"))}
        assert not names & {"lxml", "python-docx", "docx"}, f
