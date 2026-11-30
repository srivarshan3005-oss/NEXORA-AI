import { useEffect, useState } from "react";
import { api, download, errMsg } from "../api";
import { Badge, Btn, Card, DataTable, Empty, ErrorBox, Field, Loading, Md, Note, Page, Tabs, fmtNum, useAction, useAsync, useUI } from "../ui";

type OpDef = { label: string; fields: { k: string; l: string; t: "col" | "cols" | "text" | "num" | "sel" | "check"; opts?: string[]; opt?: boolean }[] };
const OPS: Record<string, OpDef> = {
  drop_duplicates: { label: "Remove duplicate rows", fields: [{ k: "subset", l: "Compare columns (empty = all)", t: "cols", opt: true }, { k: "keep", l: "Keep (default: first)", t: "sel", opts: ["first", "last"], opt: true }] },
  drop_missing: { label: "Drop rows with missing values", fields: [{ k: "columns", l: "Columns (empty = all)", t: "cols", opt: true }, { k: "how", l: "Drop when (default: any)", t: "sel", opts: ["any", "all"], opt: true }] },
  fill_missing: { label: "Fill missing values", fields: [{ k: "column", l: "Column", t: "col" }, { k: "strategy", l: "Strategy", t: "sel", opts: ["mean", "median", "mode", "constant", "ffill", "bfill"] }, { k: "value", l: "Constant value", t: "text", opt: true }] },
  trim: { label: "Trim whitespace", fields: [{ k: "columns", l: "Columns (empty = all text)", t: "cols", opt: true }] },
  case: { label: "Change text case", fields: [{ k: "columns", l: "Columns", t: "cols" }, { k: "mode", l: "Case", t: "sel", opts: ["lower", "upper", "title"] }] },
  cast: { label: "Convert column type", fields: [{ k: "column", l: "Column", t: "col" }, { k: "to", l: "To", t: "sel", opts: ["int", "float", "text", "date", "bool"] }] },
  filter: { label: "Filter rows", fields: [{ k: "column", l: "Column", t: "col" }, { k: "op", l: "Operator", t: "sel", opts: ["eq", "ne", "gt", "ge", "lt", "le", "contains", "startswith", "is_missing", "not_missing"] }, { k: "value", l: "Value", t: "text", opt: true }] },
  sort: { label: "Sort", fields: [{ k: "column", l: "Column", t: "col" }, { k: "desc", l: "Descending", t: "check" }] },
  derive: { label: "Calculated column", fields: [{ k: "name", l: "New column name", t: "text" }, { k: "expression", l: "Expression, e.g. {price} * {qty}", t: "text" }] },
  clip_outliers: { label: "Clip outliers (IQR)", fields: [{ k: "column", l: "Column", t: "col" }, { k: "factor", l: "IQR factor", t: "num", opt: true }] },
  rename: { label: "Rename a column", fields: [{ k: "from", l: "Column", t: "col" }, { k: "to", l: "New name", t: "text" }] },
  drop_columns: { label: "Drop columns", fields: [{ k: "columns", l: "Columns", t: "cols" }] },
  keep_columns: { label: "Keep only columns", fields: [{ k: "columns", l: "Columns", t: "cols" }] },
  group_aggregate: { label: "Group & aggregate", fields: [{ k: "by", l: "Group by", t: "cols" }, { k: "column", l: "Aggregate column", t: "col" }, { k: "fn", l: "Function", t: "sel", opts: ["sum", "mean", "min", "max", "median", "count", "nunique"] }, { k: "as", l: "Output name", t: "text", opt: true }] },
};
function buildOp(op: string, v: Record<string, any>): any {
  if (op === "rename") return { op, mapping: { [v.from]: v.to } };
  if (op === "filter") { const num = v.value !== undefined && v.value !== "" && !isNaN(Number(v.value)) ? Number(v.value) : v.value; return { op, conditions: [{ column: v.column, op: v.op, value: ["is_missing", "not_missing"].includes(v.op) ? undefined : num }] }; }
  if (op === "sort") return { op, by: [{ column: v.column, desc: !!v.desc }] };
  if (op === "group_aggregate") return { op, by: v.by, aggregations: [{ column: v.column, fn: v.fn, as: v.as || undefined }] };
  const o: any = { op };
  for (const f of OPS[op].fields) { const x = v[f.k]; if (x === undefined || x === "" || (Array.isArray(x) && !x.length)) continue; o[f.k] = f.t === "num" ? Number(x) : f.k === "value" && !isNaN(Number(x)) ? Number(x) : x; }
  return o;
}

export function DataIntel() {
  const { busy, run } = useAction(); const { confirm, toast } = useUI(); const [sel, setSel] = useState<string | null>(null); const ds = useAsync(() => api.get("/data"), []);
  const upload = async (f?: File) => { if (!f) return; const r = await run("u", () => api.upload(`/data/upload?name=${encodeURIComponent(f.name)}`, f), "Dataset uploaded"); if (r) { await ds.reload(); setSel(r.id); } };
  const del = async (id: string) => { if (!(await confirm({ title: "Delete dataset?", body: <p>Derived datasets keep their own copy.</p>, danger: true, confirmLabel: "Delete" }))) return; await run("d", () => api.del(`/data/${id}`), "Deleted"); if (sel === id) setSel(null); await ds.reload(); };
  const list: any[] = ds.data?.datasets || [];
  return (
    <Page title="Data Intelligence" sub="CSV and XLSX analysis computed from your actual rows. Transformations create new versions; originals are never modified.">
      <Card title="Datasets" actions={<label className="btn primary">{busy === "u" ? "Uploading…" : "Upload CSV / XLSX"}<input type="file" hidden accept=".csv,.xlsx" onChange={(e) => { void upload(e.target.files?.[0]); e.target.value = ""; }} /></label>}>
        {ds.loading && !ds.data ? <Loading /> : ds.error ? <ErrorBox error={ds.error} retry={ds.reload} /> : !list.length ? <Empty>No datasets yet. Upload a CSV or XLSX file (first sheet is used).</Empty> :
          list.map((d) => <div key={d.id} className="convitem" role="button" tabIndex={0} onClick={() => setSel(d.id)} onKeyDown={(e) => e.key === "Enter" && setSel(d.id)} style={sel === d.id ? { background: "var(--panel2)" } : undefined}><span className="grow">{d.name}{d.parent && <Badge>derived · {d.steps} step(s)</Badge>}<div className="small muted">{d.rows ?? "?"} rows · {d.created}</div></span><Btn kind="smdanger" onClick={() => del(d.id)}>Delete</Btn></div>)}
      </Card>
      {sel && <Detail key={sel} id={sel} onNew={async (id: string) => { await ds.reload(); setSel(id); toast("Opened the new dataset version"); }} />}
    </Page>
  );
}

function Detail({ id, onNew }: { id: string; onNew: (id: string) => Promise<void> }) {
  const [tab, setTab] = useState("preview"); const prev = useAsync(() => api.get(`/data/${id}/preview?limit=200`), [id]); const headers: string[] = prev.data?.headers || [];
  const { toast } = useUI();
  return (
    <Card title="Dataset" actions={<><Btn kind="sm" onClick={() => download(`/data/${id}/export.csv`, `data-${id}.csv`).catch((e) => toast(errMsg(e), true))}>CSV</Btn><Btn kind="sm" onClick={() => download(`/data/${id}/export.xlsx`, `data-${id}.xlsx`).catch((e) => toast(errMsg(e), true))}>XLSX</Btn><Btn kind="sm" onClick={() => download(`/data/${id}/report.md`, `report-${id}.md`).catch((e) => toast(errMsg(e), true))}>Report MD</Btn><Btn kind="sm" onClick={() => download(`/data/${id}/report.pdf`, `report-${id}.pdf`).catch((e) => toast(errMsg(e), true))}>Report PDF</Btn></>}>
      <Tabs value={tab} onChange={setTab} tabs={[["preview", "Preview"], ["quality", "Quality"], ["stats", "Statistics"], ["transform", "Clean & transform"], ["charts", "Charts"], ["ai", "AI analysis"], ["lineage", "Lineage"]]} />
      {tab === "preview" && (prev.loading && !prev.data ? <Loading /> : prev.error ? <ErrorBox error={prev.error} /> : <><p className="small muted">{prev.data.total_rows} rows total (first {prev.data.rows.length} shown) · types: {headers.map((h, i) => `${h}:${prev.data.types[i]}`).join(", ")}</p><DataTable headers={headers} rows={prev.data.rows} /></>)}
      {tab === "quality" && <Quality id={id} />}{tab === "stats" && <Stats id={id} />}
      {tab === "transform" && <Transform id={id} headers={headers} onNew={onNew} />}{tab === "charts" && <Charts id={id} headers={headers} types={prev.data?.types || []} />}
      {tab === "ai" && <AI id={id} />}{tab === "lineage" && <Lineage id={id} />}
    </Card>
  );
}
function Quality({ id }: { id: string }) {
  const q = useAsync(() => api.get(`/data/${id}/quality`), [id]); if (q.loading) return <Loading />; if (q.error || !q.data) return <ErrorBox error={q.error} />; const d = q.data;
  return <div><div className="row"><Badge>{d.rows} rows</Badge><Badge>{d.columns} columns</Badge><Badge kind={d.missing_cells ? "warn" : "ok"}>{d.missing_cells} missing cells</Badge><Badge kind={d.duplicates.duplicate_rows ? "warn" : "ok"}>{d.duplicates.duplicate_rows} duplicate rows</Badge></div>
    <h3>Missing values</h3>{d.columns_with_missing.length ? <DataTable headers={["Column", "Missing", "%"]} rows={d.columns_with_missing.map((m: any) => [m.column, m.missing, m.pct])} /> : <p className="muted">None.</p>}
    <h3>Duplicates</h3><p className="small">Duplicate rows (all columns): {d.duplicates.duplicate_rows}{d.duplicates.example_row_indexes.length ? ` — e.g. row indexes ${d.duplicates.example_row_indexes.join(", ")}` : ""}</p>
    <h3>Outliers (IQR rule)</h3>{d.outliers_iqr.length ? <DataTable headers={["Column", "Outliers"]} rows={d.outliers_iqr.map((o: any) => [o.column, o.count])} /> : <p className="muted">None detected.</p>}
    {d.constant_columns.length > 0 && <p className="small">Constant columns: {d.constant_columns.join(", ")}</p>}</div>;
}
function Stats({ id }: { id: string }) {
  const s = useAsync(() => api.get(`/data/${id}/stats`), [id]); if (s.loading) return <Loading />; if (s.error || !s.data) return <ErrorBox error={s.error} />; const d = s.data;
  return <div><div className="tablewrap"><table><thead><tr><th>Column</th><th>Type</th><th>Count</th><th>Missing</th><th>Unique</th><th>Min</th><th>Mean</th><th>Median</th><th>Max</th><th>Std</th></tr></thead><tbody>{d.columns.map((c: any) => <tr key={c.name}><td>{c.name}</td><td>{c.type}</td><td>{c.count}</td><td>{c.missing}</td><td>{c.unique}</td><td>{fmtNum(c.min)}</td><td>{fmtNum(c.mean)}</td><td>{fmtNum(c.median)}</td><td>{fmtNum(c.max)}</td><td>{fmtNum(c.std)}</td></tr>)}</tbody></table></div>
    <h3>Correlations</h3><p className="small muted">{d.correlations.method}</p>{d.correlations.pairs.length ? <DataTable headers={["A", "B", "r", "n", "strength"]} rows={d.correlations.pairs.slice(0, 20).map((p: any) => [p.a, p.b, p.r, p.n, p.strength])} /> : <p className="muted">Needs at least two numeric columns with overlapping values.</p>}</div>;
}
function Transform({ id, headers, onNew }: { id: string; headers: string[]; onNew: (id: string) => Promise<void> }) {
  const { busy, run } = useAction(); const [op, setOp] = useState("drop_duplicates"); const [v, setV] = useState<Record<string, any>>({}); const [steps, setSteps] = useState<any[]>([]); const [res, setRes] = useState<any>(null); const [err, setErr] = useState(""); const [name, setName] = useState(""); const [raw, setRaw] = useState(false); const [rawText, setRawText] = useState("[]");
  useEffect(() => setV({}), [op]);
  const def = OPS[op]; const missing = def.fields.filter((f) => !f.opt && (v[f.k] === undefined || v[f.k] === "" || (Array.isArray(v[f.k]) && !v[f.k].length)) && f.t !== "check");
  const effective = (): any[] | null => { if (!raw) return steps; try { const a = JSON.parse(rawText); return Array.isArray(a) ? a : null; } catch { return null; } };
  const go = async (preview: boolean) => { setErr(""); const ops = effective(); if (!ops || !ops.length) { setErr("Add at least one valid step."); return; } try { const r = await api.post(`/data/${id}/transform`, { operations: ops, preview, name: name || undefined }); setRes(r); if (!preview) await onNew(r.id); } catch (e) { setErr(errMsg(e)); } };
  return <div>
    <div className="row"><select value={op} onChange={(e) => setOp(e.target.value)} aria-label="Operation">{Object.entries(OPS).map(([k, d]) => <option key={k} value={k}>{d.label}</option>)}</select></div>
    <div className="grid g3" style={{ margin: ".5rem 0" }}>{def.fields.map((f) => <Field key={f.k} label={f.l}>
      {f.t === "col" ? <select value={v[f.k] || ""} onChange={(e) => setV({ ...v, [f.k]: e.target.value })}><option value="">—</option>{headers.map((h) => <option key={h}>{h}</option>)}</select> :
        f.t === "cols" ? <select multiple size={Math.min(5, headers.length)} value={v[f.k] || []} onChange={(e) => setV({ ...v, [f.k]: Array.from(e.target.selectedOptions).map((o) => o.value) })}>{headers.map((h) => <option key={h}>{h}</option>)}</select> :
          f.t === "sel" ? <select value={v[f.k] || ""} onChange={(e) => setV({ ...v, [f.k]: e.target.value })}><option value="">—</option>{f.opts!.map((o) => <option key={o}>{o}</option>)}</select> :
            f.t === "check" ? <input type="checkbox" checked={!!v[f.k]} onChange={(e) => setV({ ...v, [f.k]: e.target.checked })} /> : <input type={f.t === "num" ? "number" : "text"} value={v[f.k] ?? ""} onChange={(e) => setV({ ...v, [f.k]: e.target.value })} />}</Field>)}</div>
    <Btn onClick={() => setSteps([...steps, buildOp(op, v)])} disabled={missing.length > 0}>Add step</Btn>
    <h3>Steps ({steps.length})</h3>{!steps.length ? <p className="muted small">No steps yet. Steps run in order on a copy of this dataset.</p> : <ol>{steps.map((s, i) => <li key={i}><code>{JSON.stringify(s)}</code> <Btn kind="smdanger" onClick={() => setSteps(steps.filter((_, j) => j !== i))}>×</Btn></li>)}</ol>}
    <label className="small row"><input type="checkbox" checked={raw} onChange={(e) => { setRaw(e.target.checked); if (e.target.checked) setRawText(JSON.stringify(steps, null, 1)); }} /> Edit raw JSON</label>{raw && <textarea className="editor" rows={6} value={rawText} onChange={(e) => setRawText(e.target.value)} aria-label="Raw operations JSON" />}
    <div className="row" style={{ marginTop: ".5rem" }}><input placeholder="Name for the new version (optional)" value={name} onChange={(e) => setName(e.target.value)} aria-label="New dataset name" /><Btn onClick={() => run("pv", () => go(true))} busy={busy === "pv"}>Preview</Btn><Btn kind="primary" onClick={() => run("sv", () => go(false))} busy={busy === "sv"}>Apply &amp; save as new dataset</Btn></div>
    <ErrorBox error={err} />
    {res && <div><h3>{res.saved ? "Saved" : "Preview"} — {res.rows} rows</h3><ul className="small">{res.reports.map((r: any, i: number) => <li key={i}>{r.warning ? <b>{r.warning}</b> : <><b>{r.op}</b>: {r.rows_before} → {r.rows_after} rows{r.removed !== undefined ? `, ${r.removed} removed` : ""}{r.filled !== undefined ? `, ${r.filled} filled` : ""}{r.clipped !== undefined ? `, ${r.clipped} clipped` : ""}{r.changed !== undefined ? `, ${r.changed} changed` : ""}</>}</li>)}</ul><DataTable headers={res.headers} rows={res.preview} /></div>}</div>;
}
function Charts({ id, headers, types }: { id: string; headers: string[]; types: string[] }) {
  const [type, setType] = useState("hist"); const [x, setX] = useState(""); const [y, setY] = useState(""); const [agg, setAgg] = useState("sum"); const [out, setOut] = useState<any>(null); const [err, setErr] = useState(""); const { busy, run } = useAction();
  const dark = document.documentElement.dataset.theme === "dark"; const num = headers.filter((_, i) => ["int", "float"].includes(types[i]));
  const go = async () => { setErr(""); setOut(null); try { setOut(await api.post(`/data/${id}/chart`, { type, x, y: y || undefined, agg, theme: dark ? "dark" : "light" })); } catch (e) { setErr(errMsg(e)); } };
  const needsY = ["scatter", "line"].includes(type) || type === "bar";
  return <div><div className="row"><select value={type} onChange={(e) => setType(e.target.value)} aria-label="Chart type"><option value="hist">Histogram</option><option value="bar">Bar</option><option value="line">Line</option><option value="scatter">Scatter</option><option value="pie">Pie (counts)</option></select>
    <select value={x} onChange={(e) => setX(e.target.value)} aria-label="X column"><option value="">X column…</option>{headers.map((h) => <option key={h}>{h}</option>)}</select>
    {needsY && <select value={y} onChange={(e) => setY(e.target.value)} aria-label="Y column"><option value="">Y column{type === "bar" ? " (optional: count)" : ""}…</option>{num.map((h) => <option key={h}>{h}</option>)}</select>}
    {type === "bar" && y && <select value={agg} onChange={(e) => setAgg(e.target.value)} aria-label="Aggregation"><option>sum</option><option>mean</option><option>count</option><option>min</option><option>max</option></select>}
    <Btn kind="primary" onClick={() => run("c", go)} busy={busy === "c"} disabled={!x}>Draw</Btn></div><ErrorBox error={err} />
    {out && <div style={{ marginTop: ".6rem" }}><img alt={out.title} style={{ maxWidth: "100%", border: "1px solid var(--border)", borderRadius: 8 }} src={"data:image/svg+xml;charset=utf-8," + encodeURIComponent(out.svg)} /><div className="row"><Btn kind="sm" onClick={() => { const b = new Blob([out.svg], { type: "image/svg+xml" }); const u = URL.createObjectURL(b); const a = document.createElement("a"); a.href = u; a.download = "chart.svg"; a.click(); setTimeout(() => URL.revokeObjectURL(u), 500); }}>Download SVG</Btn></div></div>}</div>;
}
function AI({ id }: { id: string }) {
  const [q, setQ] = useState(""); const [r, setR] = useState<any>(null); const [err, setErr] = useState(""); const [wait, setWait] = useState(false); const past = useAsync(() => api.get(`/data/${id}/analyses`), [id]);
  const go = async () => { setErr(""); setR(null); setWait(true); try { setR(await api.post(`/data/${id}/ai-analysis`, { question: q })); await past.reload(); } catch (e) { setErr(errMsg(e)); } finally { setWait(false); } };
  const shown = r || past.data?.analyses?.[0];
  return <div><Note>The statistics given to the model are computed from your rows by NEXORA; the narrative is model-written — verify it. Suggested cleaning steps are validated but never applied automatically.</Note>
    <textarea rows={2} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask about this dataset (optional)…" aria-label="Question" /><Btn kind="primary" onClick={go} busy={wait}>Analyse</Btn><ErrorBox error={err} />
    {shown && <div style={{ marginTop: ".5rem" }}><Md text={shown.analysis} /><p className="small muted">{shown.provider} · {shown.model} · {shown.created}</p>
      {shown.suggested_operations?.length > 0 && <><h3>Suggested steps</h3><ul>{shown.suggested_operations.map((s: any, i: number) => <li key={i}><Badge kind={s.valid ? "ok" : "bad"}>{s.valid ? "valid" : "invalid"}</Badge> <code>{JSON.stringify(s.operation)}</code>{s.reason && <span className="small muted"> — {s.reason}</span>}</li>)}</ul><p className="small muted">Copy valid steps into the Clean &amp; transform tab (raw JSON) to apply them.</p></>}</div>}</div>;
}
function Lineage({ id }: { id: string }) {
  const l = useAsync(() => api.get(`/data/${id}/lineage`), [id]); if (l.loading) return <Loading />; if (l.error || !l.data) return <ErrorBox error={l.error} />;
  return <div><ol>{l.data.chain.map((c: any) => <li key={c.id}>{c.name || c.id}</li>)}</ol><h3>Operations applied (oldest first)</h3>{l.data.operations.length ? <ol>{l.data.operations.map((o: any, i: number) => <li key={i}><code>{JSON.stringify(o)}</code></li>)}</ol> : <p className="muted">This is an original upload.</p>}</div>;
}
