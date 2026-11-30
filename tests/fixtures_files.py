"""Generators for real PDF / DOCX / XLSX / PNG fixtures (no binary blobs are committed)."""
import io
from PIL import Image, ImageDraw, ImageFont

def make_pdf(pages, table=None):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from reportlab.platypus import Table, TableStyle
    from reportlab.lib import colors
    b = io.BytesIO(); cv = canvas.Canvas(b, pagesize=A4)
    for i, text in enumerate(pages):
        y = 800
        for line in text.split("\n"): cv.drawString(60, y, line); y -= 16
        if table and i == 0:
            t = Table(table); t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.8, colors.black)])); w, h = t.wrapOn(cv, 400, 300); t.drawOn(cv, 60, 560 - h)
        cv.showPage()
    cv.save(); return b.getvalue()

def text_image(text, size=48, width=1200, height=260):
    im = Image.new("RGB", (width, height), "white"); d = ImageDraw.Draw(im)
    try: f = ImageFont.load_default(size=size)
    except TypeError: f = ImageFont.load_default()
    d.text((30, 60), text, fill="black", font=f); return im

def png_bytes(text="Invoice total 4521 EUR"):
    b = io.BytesIO(); text_image(text).save(b, "PNG"); return b.getvalue()

def scanned_pdf(text="Scanned contract clause seven"):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    b = io.BytesIO(); cv = canvas.Canvas(b, pagesize=A4); cv.drawImage(ImageReader(text_image(text, 60, 1400, 300)), 20, 500, width=550, height=118); cv.showPage(); cv.save(); return b.getvalue()

def make_docx():
    # Built with the standard library only (tests/docx_builder.py): python-docx/lxml may be unloadable under Windows Application Control.
    from docx_builder import quarterly_report
    return quarterly_report()

def make_xlsx():
    import openpyxl
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Sales"; ws.append(["item", "qty", "price"]); ws.append(["apple", 3, 1.5]); ws.append(["pear", 5, 2.25])
    w2 = wb.create_sheet("Notes"); w2.append(["remark"]); w2.append(["quarterly review pending"]); b = io.BytesIO(); wb.save(b); return b.getvalue()
