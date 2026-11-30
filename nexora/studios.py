"""Local-first data and website workspaces. All paths are scoped to the authenticated user."""
from __future__ import annotations
import csv, io, json, math, re, shutil, zipfile
from collections import Counter
from pathlib import Path
from .core import cfg

MAX_UPLOAD = 8 * 1024 * 1024
MAX_ROWS = 100_000

def _base(uid: int, area: str) -> Path:
    root = (Path(cfg()["workspace"]) / str(uid) / area).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root

def _safe(root: Path, rel: str) -> Path:
    if not rel or '\x00' in rel: raise ValueError('invalid path')
    p = (root / rel).resolve()
    if p != root and root not in p.parents: raise ValueError('path escapes workspace')
    return p

def _slug(s: str) -> str:
    s = re.sub(r'[^a-zA-Z0-9_-]+', '-', s).strip('-_').lower()[:48]
    return s or 'project'

def data_upload(uid: int, name: str, raw: bytes) -> dict:
    name = Path(name).name
    if len(raw) > MAX_UPLOAD: raise ValueError('upload exceeds 8 MB limit')
    ext = Path(name).suffix.lower()
    if ext not in ('.csv', '.xlsx'): raise ValueError('only CSV and XLSX are supported')
    root = _base(uid, 'data')
    import uuid
    ident = uuid.uuid4().hex
    target = root / f'{ident}{ext}'
    if ext == '.csv':
        try:
            text = raw.decode('utf-8-sig')
            list(csv.reader(io.StringIO(text)))
        except (UnicodeDecodeError, csv.Error) as e: raise ValueError(f'invalid CSV: {e}')
    else:
        try:
            from openpyxl import load_workbook
            wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            if not wb.sheetnames: raise ValueError('workbook has no sheets')
            wb.close()
        except ImportError: raise ValueError('XLSX support unavailable: install openpyxl')
        except Exception as e: raise ValueError(f'invalid XLSX: {e}')
    target.write_bytes(raw)
    return {'id': ident, 'name': name, 'format': ext[1:], 'bytes': len(raw)}

def _load(uid: int, ident: str):
    if not re.fullmatch(r'[a-f0-9]{32}', ident): raise ValueError('invalid dataset id')
    root = _base(uid, 'data')
    matches = list(root.glob(ident + '.*'))
    if len(matches) != 1: raise FileNotFoundError('dataset not found')
    p = matches[0]
    if p.suffix == '.csv':
        with p.open(encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f); headers = list(reader.fieldnames or []); rows = list(reader)
    else:
        from openpyxl import load_workbook
        wb = load_workbook(p, read_only=True, data_only=True); ws = wb.active
        it = ws.iter_rows(values_only=True); headers = [str(x) if x is not None else '' for x in next(it, ())]
        rows = [dict(zip(headers, [v for v in r])) for r in it]; wb.close()
    if len(rows) > MAX_ROWS: raise ValueError('dataset exceeds 100,000 row processing limit')
    return p, headers, rows

def data_profile(uid: int, ident: str) -> dict:
    p, headers, rows = _load(uid, ident); n = len(rows)
    columns = []
    for h in headers:
        vals = [r.get(h) for r in rows]
        present = [v for v in vals if v not in (None, '')]
        nums=[]
        for v in present:
            try: nums.append(float(str(v).replace(',', '')))
            except (ValueError, TypeError): pass
        numeric = bool(present) and len(nums) == len(present)
        item={'name':h,'missing':n-len(present),'unique':len({str(v) for v in present}), 'type':'numeric' if numeric else 'text'}
        if numeric:
            s=sorted(nums); item.update(min=min(nums),max=max(nums),mean=sum(nums)/len(nums),median=s[len(s)//2] if len(s)%2 else (s[len(s)//2-1]+s[len(s)//2])/2)
        else: item['top_values']=[{'value':v,'count':c} for v,c in Counter(str(x) for x in present).most_common(5)]
        columns.append(item)
    dup = n-len({json.dumps(r,sort_keys=True,default=str) for r in rows})
    numeric = {c['name']:[float(str(r.get(c['name'])).replace(',', '')) for r in rows if r.get(c['name']) not in (None, '')] for c in columns if c['type']=='numeric'}
    correlations = {}
    names=list(numeric)
    for a in names:
        correlations[a]={}
        for b in names:
            pairs=[]
            for r in rows:
                try: pairs.append((float(str(r[a]).replace(',','')),float(str(r[b]).replace(',',''))))
                except (ValueError,TypeError,KeyError): pass
            if len(pairs)<2: corr=None
            else:
                xs=[v[0] for v in pairs]; ys=[v[1] for v in pairs]; mx=sum(xs)/len(xs); my=sum(ys)/len(ys)
                dx=[v-mx for v in xs]; dy=[v-my for v in ys]; den=math.sqrt(sum(v*v for v in dx)*sum(v*v for v in dy))
                corr=(sum(x*y for x,y in zip(dx,dy))/den) if den else None
            correlations[a][b]=corr
    return {'id':ident,'name':p.name,'rows':n,'columns':columns,'duplicates':dup,'correlations':correlations,'preview':rows[:25]}

def data_export_csv(uid: int, ident: str) -> bytes:
    p, headers, rows = _load(uid, ident); out=io.StringIO(); w=csv.DictWriter(out,fieldnames=headers); w.writeheader(); w.writerows(rows); return out.getvalue().encode('utf-8')

def website_list(uid: int):
    root=_base(uid,'websites'); out=[]
    for p in sorted(root.iterdir()):
        if p.is_dir():
            meta=p/'project.json'
            if meta.is_file():
                try: out.append(json.loads(meta.read_text('utf-8')))
                except Exception: continue
    return out

def website_create(uid: int, name: str, files: dict[str,str]):
    import uuid
    ident=uuid.uuid4().hex; root=_base(uid,'websites')/ident; root.mkdir()
    for rel, content in files.items():
        if not isinstance(content,str) or len(content)>500_000: raise ValueError('invalid or oversized file')
        if rel.startswith('.') or rel.lower().endswith(('.exe','.dll','.bat','.ps1','.sh')): raise ValueError('unsupported website asset path')
        p=_safe(root,rel); p.parent.mkdir(parents=True,exist_ok=True); p.write_text(content,encoding='utf-8')
    meta={'id':ident,'name':name[:100],'files':sorted(files.keys())}
    (root/'project.json').write_text(json.dumps(meta,indent=2),encoding='utf-8'); return meta

def website_get(uid: int, ident: str):
    if not re.fullmatch(r'[a-f0-9]{32}',ident): raise FileNotFoundError('project not found')
    root=_base(uid,'websites')/ident
    if not root.is_dir(): raise FileNotFoundError('project not found')
    meta=json.loads((root/'project.json').read_text('utf-8')); files={}
    for p in root.rglob('*'):
        if p.is_file() and p.name!='project.json' and p.stat().st_size<=500_000: files[str(p.relative_to(root)).replace('\\','/')]=p.read_text('utf-8',errors='replace')
    meta['files_content']=files; return meta

def website_write(uid: int, ident: str, rel: str, content: str):
    if len(content)>500_000: raise ValueError('file exceeds 500 KB')
    project=website_get(uid,ident); root=_base(uid,'websites')/ident
    if rel.startswith('.') or rel.lower().endswith(('.exe','.dll','.bat','.ps1','.sh')): raise ValueError('unsupported file path')
    p=_safe(root,rel); p.parent.mkdir(parents=True,exist_ok=True); p.write_text(content,encoding='utf-8')
    meta=json.loads((root/'project.json').read_text('utf-8'))
    if rel not in meta['files']: meta['files'].append(rel); meta['files'].sort()
    (root/'project.json').write_text(json.dumps(meta,indent=2),encoding='utf-8')
    return {'path':rel,'chars':len(content)}

def website_zip(uid: int, ident: str) -> bytes:
    website_get(uid,ident); root=_base(uid,'websites')/ident; b=io.BytesIO()
    with zipfile.ZipFile(b,'w',zipfile.ZIP_DEFLATED) as z:
        for p in root.rglob('*'):
            if p.is_file() and p.name!='project.json': z.write(p,p.relative_to(root))
    return b.getvalue()
