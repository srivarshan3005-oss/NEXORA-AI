"""Dependency-free DOCX reader used by Document Studio.

Why this exists: python-docx hard-requires lxml, and lxml ships a native extension (``etree*.pyd``) that Windows
Application Control / Code Integrity policies can refuse to load (``ImportError: DLL load failed while importing etree``).
NEXORA only needs to READ headings, paragraphs and tables out of uploaded .docx files, which needs nothing beyond the
standard library: ``zipfile`` (the OPC container) and ``xml.parsers.expat`` (the XML parser that ships inside python.exe).

Behaviour deliberately mirrors python-docx 1.2 so that existing extraction results do not change:
  * the body is walked in document order, only direct ``w:p`` / ``w:tbl`` children of ``w:body`` (as python-docx does),
  * paragraph text = text of direct ``w:r`` and ``w:hyperlink/w:r`` runs (``w:t``, ``w:tab`` -> TAB, ``w:br`` -> newline
    unless it is a page/column break, ``w:cr`` -> newline, ``w:noBreakHyphen`` -> "-", ``w:ptab`` -> TAB),
  * a paragraph's style name comes from styles.xml (``heading 1`` is reported as ``Heading 1`` like python-docx does),
  * table rows expand ``gridSpan`` (same cell repeated) and ``vMerge`` continuation (cell from the row above),
  * cell text = direct paragraphs joined with newlines.
tests/test_docx_reader.py proves this equivalence against python-docx wherever python-docx can be loaded.

Safety: XML parts larger than MAX_PART_BYTES are refused, and any DTD / entity declaration is refused (legitimate Word
files never contain one), which removes entity-expansion ("billion laughs") and XXE attack surface entirely.
Malformed input raises DocxError (a ValueError), which Document Studio reports as HTTP 422.
"""
from __future__ import annotations
import io, posixpath, zipfile
import xml.etree.ElementTree as ET
from xml.parsers import expat

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MAX_PART_BYTES = 64 * 1024 * 1024
_REL_TAIL_MAIN, _REL_TAIL_STYLES = "/officeDocument", "/styles"
_UI_NAMES = {"caption": "Caption", "footer": "Footer", "header": "Header", **{f"heading {i}": f"Heading {i}" for i in range(1, 10)}}


class DocxError(ValueError):
    """The file is not a readable Word document (corrupt, unsupported variant, or unsafe)."""


def _q(local): return "{%s}%s" % (W, local)


def parse_xml(data: bytes, what: str = "XML part"):
    """Parse bytes into an ElementTree element with expat directly, refusing DTDs/entities."""
    if len(data) > MAX_PART_BYTES: raise DocxError(f"{what} is too large to process ({len(data) // 1024 // 1024} MB)")
    p = expat.ParserCreate(namespace_separator="}"); p.buffer_text = True; p.ordered_attributes = False
    stack, root = [], []
    def refuse(*_a): raise DocxError(f"{what} contains a DTD or entity declaration, which is not allowed in Office documents")
    def name(n): return "{" + n if "}" in n else n          # expat gives 'uri}local'
    def start(n, attrs):
        e = ET.Element(name(n), {name(k): v for k, v in attrs.items()})
        if stack: stack[-1].append(e)
        elif root: raise DocxError(f"{what} has more than one root element")
        else: root.append(e)
        stack.append(e)
    def end(_n): stack.pop()
    def chars(t):
        if not stack: return
        top = stack[-1]
        if len(top): last = top[-1]; last.tail = (last.tail or "") + t
        else: top.text = (top.text or "") + t
    p.StartDoctypeDeclHandler = refuse; p.EntityDeclHandler = refuse; p.NotationDeclHandler = refuse
    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, end, chars
    try: p.Parse(data, True)
    except DocxError: raise
    except expat.ExpatError as e: raise DocxError(f"{what} is not well-formed XML ({expat.errors.messages[e.code] if e.code in expat.errors.messages else 'parse error'})") from None
    if not root: raise DocxError(f"{what} is empty")
    return root[0]


class _Package:
    def __init__(self, raw: bytes):
        try: self.z = zipfile.ZipFile(io.BytesIO(raw))
        except zipfile.BadZipFile: raise DocxError("not a valid .docx file (corrupt zip container)") from None
        self._ci = {n.lower(): n for n in self.z.namelist()}

    def has(self, path): return path.lower() in self._ci

    def read(self, path) -> bytes:
        real = self._ci.get(path.lower())
        if real is None: raise DocxError(f"the .docx file is missing the part '{path}'")
        info = self.z.getinfo(real)
        if info.file_size > MAX_PART_BYTES: raise DocxError(f"part '{path}' is too large to process")
        try:
            with self.z.open(real) as f: data = f.read(MAX_PART_BYTES + 1)
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, OSError, ValueError) as e:
            raise DocxError(f"part '{path}' cannot be read from the zip container ({type(e).__name__})") from None
        if len(data) > MAX_PART_BYTES: raise DocxError(f"part '{path}' is too large to process")
        return data

    def rels(self, source_part: str):
        """[(type, resolved_part_path)] for internal relationships of a part ('' = the package itself)."""
        d, b = posixpath.split(source_part)
        rp = posixpath.join(d, "_rels", b + ".rels") if source_part else "_rels/.rels"
        if not self.has(rp): return []
        out = []
        for r in parse_xml(self.read(rp), rp):
            if not r.tag.endswith("}Relationship") or r.get("TargetMode") == "External": continue
            t, tgt = r.get("Type") or "", r.get("Target") or ""
            if not tgt: continue
            path = tgt.lstrip("/") if tgt.startswith("/") else posixpath.normpath(posixpath.join(d, tgt))
            out.append((t, path))
        return out


def _on(v, default=False):
    if v is None: return default
    return v in ("1", "true", "on")


def _style_table(pkg: _Package, main_part: str):
    """-> ({paragraph styleId: ui name}, default paragraph style name or None). Missing styles part -> nothing resolvable."""
    sp = next((p for t, p in pkg.rels(main_part) if t.endswith(_REL_TAIL_STYLES) and pkg.has(p)), None)
    if sp is None: return {}, None
    names, seen, default = {}, set(), None
    for s in parse_xml(pkg.read(sp), sp):
        if s.tag != _q("style"): continue
        sid, ptype = s.get(_q("styleId")), s.get(_q("type")) or "paragraph"
        nm = s.find(_q("name")); raw = nm.get(_q("val")) if nm is not None else None
        ui = _UI_NAMES.get(raw, raw) if raw is not None else None
        if ptype != "paragraph":
            if sid is not None: seen.add(sid)          # id exists but is not a paragraph style -> python-docx falls back to the default
            continue
        if sid is not None and sid not in names and sid not in seen: names[sid] = ui or ""
        if default is None and _on(s.get(_q("default"))): default = ui or ""
    return names, default


def _run_text(r) -> str:
    out = []
    for e in r:
        t = e.tag
        if t == _q("t"): out.append(e.text or "")
        elif t == _q("tab") or t == _q("ptab"): out.append("\t")
        elif t == _q("br"):
            if (e.get(_q("type")) or "textWrapping") == "textWrapping": out.append("\n")
        elif t == _q("cr"): out.append("\n")
        elif t == _q("noBreakHyphen"): out.append("-")
    return "".join(out)


def paragraph_text(p) -> str:
    out = []
    for e in p:
        if e.tag == _q("r"): out.append(_run_text(e))
        elif e.tag == _q("hyperlink"): out.extend(_run_text(r) for r in e if r.tag == _q("r"))
    return "".join(out)


def _int(el, default):
    try: return int(el.get(_q("val"))) if el is not None and el.get(_q("val")) is not None else default
    except ValueError: return default


def _grid_span(tc) -> int:
    pr = tc.find(_q("tcPr")); gs = pr.find(_q("gridSpan")) if pr is not None else None
    return max(_int(gs, 1), 1)


def _grid_before(tr) -> int:
    pr = tr.find(_q("trPr")); gb = pr.find(_q("gridBefore")) if pr is not None else None
    return max(_int(gb, 0), 0)


def _vmerge(tc):
    pr = tc.find(_q("tcPr")); vm = pr.find(_q("vMerge")) if pr is not None else None
    if vm is None: return None
    return vm.get(_q("val")) or "continue"       # a bare <w:vMerge/> means continue


def _tc_at(tr, offset):
    pos = _grid_before(tr)
    for tc in tr.findall(_q("tc")):
        if pos == offset: return tc
        if pos > offset: return None
        pos += _grid_span(tc)
    return None


def _cell_text(tc) -> str: return "\n".join(paragraph_text(p) for p in tc.findall(_q("p")))


def table_rows(tbl) -> list[list[str]]:
    """Rows of cell text with python-docx's span semantics (gridSpan repeats the cell, vMerge continuation reads the cell above)."""
    trs = tbl.findall(_q("tr")); rows = []
    def root_text(i, tc, depth=0):
        if _vmerge(tc) == "continue":
            if i == 0 or depth > len(trs): return ""
            above = _tc_at(trs[i - 1], _offset(trs[i], tc))
            return root_text(i - 1, above, depth + 1) if above is not None else ""
        return _cell_text(tc)
    def _offset(tr, tc):
        pos = _grid_before(tr)
        for x in tr.findall(_q("tc")):
            if x is tc: return pos
            pos += _grid_span(x)
        return pos
    for i, tr in enumerate(trs):
        row = []
        for tc in tr.findall(_q("tc")): row.extend([root_text(i, tc)] * _grid_span(tc))
        rows.append(row)
    return rows


def read_docx(raw: bytes):
    """Yield ('p', text, style_name) and ('tbl', rows, None) items in document order."""
    pkg = _Package(raw)
    main = next((p for t, p in pkg.rels("") if t.endswith(_REL_TAIL_MAIN) and pkg.has(p)), None)
    if main is None and pkg.has("word/document.xml"): main = "word/document.xml"
    if main is None: raise DocxError("not a Word document: no main document part found")
    root = parse_xml(pkg.read(main), main)
    if root.tag != _q("document"):
        raise DocxError("unsupported Word document variant (only the standard 'Transitional' .docx format is supported; re-save the file from Word as a regular .docx)")
    body = root.find(_q("body"))
    if body is None: raise DocxError("the Word document has no body")
    names, default = _style_table(pkg, main)
    items = []
    for child in body:
        if child.tag == _q("p"):
            ps = child.find(_q("pPr")); st = ps.find(_q("pStyle")) if ps is not None else None
            sid = st.get(_q("val")) if st is not None else None
            sn = names.get(sid, default) if sid is not None else default
            items.append(("p", paragraph_text(child), sn or ""))
        elif child.tag == _q("tbl"): items.append(("tbl", table_rows(child), None))
    return items
