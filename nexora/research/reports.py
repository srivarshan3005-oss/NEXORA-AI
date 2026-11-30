from __future__ import annotations
import io
from urllib.parse import quote

def markdown(report):
    lines=[f"# {report['title']}", '', '**Research question:** '+report['question'], '', '## Model synthesis (claim-level review below)', report.get('summary',''), '', '## Methodology', f"Provider: {report['methodology']['provider']}", f"Queries: {', '.join(report['methodology']['queries'])}", f"Full pages retrieved: {report['methodology'].get('retrieved_sources',0)}", report['methodology']['note'], '', '## Findings']
    for c in report.get('findings',[]):
        lines += [f"- **{c['label'].replace('_',' ').upper()}** — {c['text']}"]
        for e in c.get('evidence',[]):
            if e.get('source_url'):
                safe_url=quote(e['source_url'],safe=":/?#[]@!$&'*+,;=%")
                cite=f"[S{e['source_id']}]({safe_url})"
            else:cite=f"S{e['source_id']}"
            lines += [f"  - Verified retrieval candidate {cite}: “{e['quote']}” (match {e['score']})"]
    lines += ['', '## Potential conflicts']
    for c in report.get('conflicts',[]): lines += [f"- {c['type']}: {c['values']} (sources {c['source_ids']}). {c['note']}"]
    full=[s for s in report.get('sources',[]) if s.get('retrieved_full_text')]
    leads=[s for s in report.get('sources',[]) if not s.get('retrieved_full_text')]
    lines += ['', '## Retrieved sources (citation eligible)']
    for source in full:
        safe_title=source['title'].replace(']', '\\]')
        safe_url=quote(source['url'],safe=":/?#[]@!$&'*+,;=%")
        lines += [f"- [S{source['id']}] [{safe_title}]({safe_url}) — published: {source.get('published') or 'unknown'}; retrieved: {source.get('retrieved_at') or 'unknown'}; provider: {source.get('provider')}"]
    lines += ['', '## Search leads (not verified full-page evidence)']
    for source in leads: lines += [f"- {source['title']} — {source.get('url','')} (not retrieved: {source.get('retrieval_error') or 'no full-page text'})"]
    lines += ['', '## Limitations']+[f'- {x}' for x in report.get('limitations',[])]
    return '\n'.join(lines)+'\n'

def _pdf_inline(raw):
    import re, html
    pattern=re.compile(r'\[([^\]]+)\]\((https?://[^)\s]+)\)')
    out=[]; pos=0
    for m in pattern.finditer(raw):
        out.append(html.escape(raw[pos:m.start()]))
        label=html.escape(m.group(1)); url=m.group(2)
        if len(url)<=2048 and not any(ord(c)<32 for c in url):
            out.append(f'<link href="{html.escape(url,quote=True)}"><u>{label}</u></link>')
        else:out.append(label)
        pos=m.end()
    out.append(html.escape(raw[pos:]))
    text=''.join(out)
    text=re.sub(r'\*\*(.+?)\*\*',r'<b>\1</b>',text)
    return text

def pdf_bytes(md_text):
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.enums import TA_LEFT
        from reportlab.lib.units import mm
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    except ImportError as e: raise RuntimeError('PDF export requires reportlab; install requirements.txt') from e
    buf=io.BytesIO(); styles=getSampleStyleSheet()
    styles.add(ParagraphStyle(name='NexoraTitle',parent=styles['Title'],fontName='Helvetica-Bold',fontSize=17,leading=21,spaceAfter=9*mm,alignment=TA_LEFT))
    styles.add(ParagraphStyle(name='NexoraH2',parent=styles['Heading2'],fontName='Helvetica-Bold',fontSize=12,leading=15,spaceBefore=5*mm,spaceAfter=2*mm))
    styles.add(ParagraphStyle(name='NexoraBody',parent=styles['BodyText'],fontName='Helvetica',fontSize=8.5,leading=12,spaceAfter=2*mm,wordWrap='CJK'))
    styles.add(ParagraphStyle(name='NexoraBullet',parent=styles['BodyText'],fontName='Helvetica',fontSize=8.5,leading=12,leftIndent=5*mm,firstLineIndent=-3*mm,spaceAfter=1.5*mm,wordWrap='CJK'))
    story=[]
    for raw in md_text.splitlines():
        line=raw.strip()
        if not line:story.append(Spacer(1,2*mm));continue
        if line.startswith('# '):story.append(Paragraph(_pdf_inline(line[2:]),styles['NexoraTitle']))
        elif line.startswith('## '):story.append(Paragraph(_pdf_inline(line[3:]),styles['NexoraH2']))
        elif line.startswith('- '):story.append(Paragraph('• '+_pdf_inline(line[2:]),styles['NexoraBullet']))
        else:story.append(Paragraph(_pdf_inline(line),styles['NexoraBody']))
    doc=SimpleDocTemplate(buf,pagesize=A4,leftMargin=16*mm,rightMargin=16*mm,topMargin=16*mm,bottomMargin=16*mm,title='NEXORA Research Report',author='NEXORA AI')
    doc.build(story)
    return buf.getvalue()
