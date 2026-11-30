"""Minimal DOCX *writer* for tests, built on the standard library only (zipfile + string templates).

python-docx cannot be used to create fixtures on machines where Application Control blocks lxml's native DLL, so the test
suite generates real, standards-conformant .docx containers itself. tests/test_docx_reader.py additionally opens every
builder output with python-docx wherever python-docx can be loaded, which proves the files are valid Word documents.

Cell spec for table(): a str, or a dict {"text": str | "paras": [str], "span": int, "vmerge": "restart" | "continue" | True}.
Row spec: a list of cells, or {"cells": [...], "grid_before": int}.
Run spec for runs(): a str, or ("tab",) / ("br",) / ("br", "page") / ("cr",) / ("nbh",) / ("ptab",) / ("link", "text").
"""
import io, zipfile
from xml.sax.saxutils import escape

NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

STYLES = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles xmlns:w="{NS_W}">'
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
          '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/></w:style>'
          + "".join(f'<w:style w:type="paragraph" w:styleId="Heading{i}"><w:name w:val="heading {i}"/><w:basedOn w:val="Normal"/></w:style>' for i in range(1, 4)) +
          '<w:style w:type="paragraph" w:styleId="Caption"><w:name w:val="caption"/></w:style>'
          '<w:style w:type="character" w:default="1" w:styleId="DefaultParagraphFont"><w:name w:val="Default Paragraph Font"/></w:style>'
          '<w:style w:type="character" w:styleId="Heading9"><w:name w:val="heading 9"/></w:style>'   # id exists but is NOT a paragraph style
          '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/></w:style>'
          '</w:styles>')


def _t(text): return f'<w:t xml:space="preserve">{escape(text)}</w:t>'


def _run(spec):
    if isinstance(spec, str): return f"<w:r>{_t(spec)}</w:r>"
    kind = spec[0]
    if kind == "tab": return "<w:r><w:tab/></w:r>"
    if kind == "ptab": return '<w:r><w:ptab w:relativeTo="margin" w:alignment="left" w:leader="none"/></w:r>'
    if kind == "br": return f'<w:r><w:br w:type="{spec[1]}"/></w:r>' if len(spec) > 1 else "<w:r><w:br/></w:r>"
    if kind == "cr": return "<w:r><w:cr/></w:r>"
    if kind == "nbh": return "<w:r><w:noBreakHyphen/></w:r>"
    if kind == "link": return f'<w:hyperlink w:anchor="top"><w:r>{_t(spec[1])}</w:r></w:hyperlink>'
    raise ValueError(f"unknown run spec {spec!r}")


def _p(runs, style=None):
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{ppr}{''.join(_run(r) for r in runs)}</w:p>"


class DocxBuilder:
    def __init__(self, styles=True, main_part="word/document.xml", extra_parts=None):
        self.body, self.styles, self.main_part, self.extra_parts = [], styles, main_part, dict(extra_parts or {})

    # ---- content ----
    def title(self, text): self.body.append(_p([text], "Title")); return self
    def heading(self, text, level=1): self.body.append(_p([text], f"Heading{level}")); return self
    def paragraph(self, text="", style=None): self.body.append(_p([text] if text != "" else [], style)); return self
    def runs(self, specs, style=None): self.body.append(_p(specs, style)); return self
    def raw(self, xml): self.body.append(xml); return self

    def table(self, rows):
        norm = [r if isinstance(r, dict) else {"cells": r} for r in rows]
        def width(r): return r.get("grid_before", 0) + sum((c.get("span", 1) if isinstance(c, dict) else 1) for c in r["cells"])
        cols = max((width(r) for r in norm), default=1)
        out = ['<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr><w:tblGrid>' + '<w:gridCol w:w="2000"/>' * cols + "</w:tblGrid>"]
        for r in norm:
            out.append("<w:tr>" + (f'<w:trPr><w:gridBefore w:val="{r["grid_before"]}"/></w:trPr>' if r.get("grid_before") else ""))
            for c in r["cells"]:
                c = c if isinstance(c, dict) else {"text": c}
                pr = ""
                if c.get("span", 1) > 1: pr += f'<w:gridSpan w:val="{c["span"]}"/>'
                vm = c.get("vmerge")
                if vm is True: pr += "<w:vMerge/>"                      # bare element == "continue"
                elif vm in ("restart", "continue"): pr += f'<w:vMerge w:val="{vm}"/>'
                paras = c.get("paras", [c.get("text", "")])
                out.append("<w:tc>" + (f"<w:tcPr>{pr}</w:tcPr>" if pr else "") + "".join(_p([x] if x != "" else []) for x in paras) + "</w:tc>")
            out.append("</w:tr>")
        out.append("</w:tbl>"); self.body.append("".join(out)); return self

    # ---- packaging ----
    def document_xml(self):
        return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{NS_W}" xmlns:r="{NS_R}"><w:body>{"".join(self.body)}<w:sectPr/></w:body></w:document>'

    def to_bytes(self):
        main = self.main_part; base = main.rsplit("/", 1)[0] if "/" in main else ""; name = main.rsplit("/", 1)[-1]
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="{CT}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                       f'<Override PartName="/{main}" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                       + (f'<Override PartName="/{base}/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>' if self.styles else "") + "</Types>")
            z.writestr("_rels/.rels", f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{PKG_REL}"><Relationship Id="rId1" Type="{REL}/officeDocument" Target="{main}"/></Relationships>')
            z.writestr(main, self.document_xml())
            rels = f'<Relationship Id="rId1" Type="{REL}/styles" Target="styles.xml"/>' if self.styles else ""
            z.writestr(f"{base}/_rels/{name}.rels" if base else f"_rels/{name}.rels", f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{PKG_REL}">{rels}</Relationships>')
            if self.styles: z.writestr(f"{base}/styles.xml", STYLES)
            for path, data in self.extra_parts.items(): z.writestr(path, data)
        return b.getvalue()


def quarterly_report():
    """The classic fixture used by the Document Studio API tests."""
    d = DocxBuilder().heading("Quarterly Report", 1).paragraph("Revenue grew strongly in the northern region.").heading("Costs", 2).paragraph("Operating costs were stable.")
    return d.table([["Region", "Revenue"], ["North", "120"], ["South", "80"]]).to_bytes()
