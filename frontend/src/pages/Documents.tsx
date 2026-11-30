import { useEffect, useState } from "react";
import { api, download, errMsg, raw } from "../api";
import { Badge, Btn, Card, DataTable, Empty, ErrorBox, Field, Loading, Md, Note, Page, Tabs, bytes, statusKind, useAction, useAsync, useUI } from "../ui";

export function Documents() {
  const { toast, confirm } = useUI(); const { busy, run } = useAction(); const [sel, setSel] = useState<number | null>(null); const [tab, setTab] = useState("preview"); const [checked, setChecked] = useState<number[]>([]);
  const docs = useAsync<any[]>(() => api.get("/documents"), []); const caps = useAsync(() => api.get("/documents/capabilities"), []); const hist = useAsync(() => api.get("/documents/history"), []);
  const [sq, setSq] = useState(""); const [sres, setSres] = useState<any>(null);
  const upload = async (files: FileList | null) => {
    if (!files) return;
    for (const f of Array.from(files)) {
      const d = await run("up", () => api.upload(`/documents?name=${encodeURIComponent(f.name)}`, f));
      if (d) { toast(`${d.name}: ${d.extract_status}${d.extract_note ? " — " + d.extract_note : ""}`, d.extract_status !== "ok"); setSel(d.id); }
    }
    await docs.reload();
  };
  const search = async () => { const r = await run("s", () => api.get(`/documents/search?q=${encodeURIComponent(sq)}`)); if (r) setSres(r); };
  const del = async (id: number) => { if (!(await confirm({ title: "Delete document?", body: <p>The document and everything derived from it (passages, summaries, Q&amp;A) is removed.</p>, danger: true, confirmLabel: "Delete" }))) return; await run("d", () => api.del(`/documents/${id}`), "Deleted"); if (sel === id) setSel(null); setChecked(checked.filter((x) => x !== id)); await docs.reload(); await hist.reload(); };
  const list = docs.data || [];
  return (
    <Page title="Document Studio" sub="PDF, DOCX, TXT, Markdown, CSV, XLSX and images (OCR when Tesseract is installed).">
      {caps.data && !caps.data.ocr.available && <Note>OCR is not available: {caps.data.ocr.reason}. Scanned pages and images cannot be read until Tesseract is installed; such documents are flagged, never faked.</Note>}
      <div className="grid g2">
        <Card title="Documents" actions={<label className="btn primary">{busy === "up" ? "Uploading…" : "Upload"}<input type="file" multiple hidden onChange={(e) => { void upload(e.target.files); e.target.value = ""; }} accept=".pdf,.docx,.txt,.md,.csv,.xlsx,.png,.jpg,.jpeg,.tif,.tiff,.bmp,.webp" /></label>}>
          {docs.loading && !docs.data ? <Loading /> : docs.error ? <ErrorBox error={docs.error} retry={docs.reload} /> : !list.length ? <Empty>No documents yet. Upload one to get started.</Empty> :
            <div className="tablewrap"><table><thead><tr><th aria-label="select" /><th>Name</th><th>Status</th><th>Size</th><th /></tr></thead><tbody>{list.map((d) => (
              <tr key={d.id}><td><input type="checkbox" aria-label={"Select " + d.name} checked={checked.includes(d.id)} onChange={(e) => setChecked(e.target.checked ? [...checked, d.id] : checked.filter((x) => x !== d.id))} /></td>
                <td><a href="#/documents" onClick={(e) => { e.preventDefault(); setSel(d.id); setTab("preview"); }}>{d.name}</a><div className="small muted">{d.pages} {d.unit || "unit"}(s) · {d.kind}</div></td>
                <td><Badge kind={statusKind(d.extract_status)}>{d.extract_status}</Badge> <Badge>{d.embed_status}</Badge></td><td className="small">{bytes(d.bytes)}</td><td><Btn kind="smdanger" onClick={() => del(d.id)}>Delete</Btn></td></tr>))}</tbody></table></div>}
          <p className="small muted">Tick documents to scope Q&amp;A, search and comparison to them (none ticked = all).</p>
        </Card>
        <Card title="Search & ask">
          <div className="row"><input className="grow" value={sq} onChange={(e) => setSq(e.target.value)} placeholder="Search or ask across documents…" aria-label="Query" onKeyDown={(e) => e.key === "Enter" && search()} /><Btn onClick={search} busy={busy === "s"} disabled={!sq.trim()}>Search</Btn></div>
          <AskPanel q={sq} ids={checked} />
          {sres && <><p className="small">Retrieval mode: <Badge kind={sres.mode === "semantic" ? "ok" : "warn"}>{sres.mode}</Badge> {sres.mode === "lexical" && <span className="muted">(no embedding model reachable — keyword/hashed matching only)</span>}</p>
            {!sres.results.length ? <Empty>No matching passages.</Empty> : sres.results.map((r: any, i: number) => <div key={i} className="note"><b>{r.locator}</b> <span className="muted small">score {r.score}</span><div className="small">{r.text.slice(0, 280)}…</div></div>)}</>}
        </Card>
      </div>
      {sel && <DocDetail id={sel} tab={tab} setTab={setTab} />}
      <div className="grid g2">
        <Compare ids={checked} />
        <Card title="History" actions={<Btn kind="sm" onClick={hist.reload}>Refresh</Btn>}>
          {!hist.data?.length ? <Empty>No analyses yet.</Empty> : hist.data.slice(0, 12).map((h: any) => <HistoryRow key={h.id} h={h} />)}
        </Card>
      </div>
    </Page>
  );
}
function HistoryRow({ h }: { h: any }) {
  const { toast } = useUI();
  return <div className="row small" style={{ marginBottom: ".3rem" }}><Badge>{h.kind}</Badge><span className="grow">{(h.prompt || "").slice(0, 60) || `docs ${h.document_ids.join(", ")}`}</span><span className="muted">{h.model}</span>
    <Btn kind="sm" onClick={() => download(`/documents/analyses/${h.id}/export.md`, `analysis-${h.id}.md`).catch((e) => toast(errMsg(e), true))}>MD</Btn><Btn kind="sm" onClick={() => download(`/documents/analyses/${h.id}/export.pdf`, `analysis-${h.id}.pdf`).catch((e) => toast(errMsg(e), true))}>PDF</Btn></div>;
}
function AskPanel({ q, ids }: { q: string; ids: number[] }) {
  const { busy, run } = useAction(); const [a, setA] = useState<any>(null); const [err, setErr] = useState("");
  const ask = async () => { setErr(""); setA(null); try { setA(await api.post("/documents/ask", { question: q, document_ids: ids.length ? ids : undefined })); } catch (e) { setErr(errMsg(e)); } };
  return <div style={{ marginTop: ".5rem" }}><Btn onClick={ask} busy={busy === "a"} disabled={!q.trim()}>Ask with citations</Btn><ErrorBox error={err} />
    {a && <div className="note"><Md text={a.answer} />
      <p className="small">{a.grounded ? <Badge kind="ok">cites sources</Badge> : <Badge kind="warn">not grounded in a cited source</Badge>} {a.invalid_citations?.length > 0 && <Badge kind="bad">invalid citations: {a.invalid_citations.join(", ")}</Badge>} <span className="muted">{a.provider} · {a.model} · {a.mode} retrieval</span></p>
      {a.sources.map((s: any) => <div key={s.tag} className="small"><b>[{s.tag}]</b> {s.locator}: <span className="muted">{s.text.slice(0, 160)}…</span></div>)}</div>}</div>;
}
function Compare({ ids }: { ids: number[] }) {
  const [focus, setFocus] = useState(""); const [r, setR] = useState<any>(null); const [err, setErr] = useState(""); const { busy, run } = useAction();
  const go = async () => { setErr(""); setR(null); try { setR(await run("c", () => api.post("/documents/compare", { document_ids: ids, focus }))); } catch (e) { setErr(errMsg(e)); } };
  return <Card title="Compare documents"><p className="small muted">Tick 2–5 documents above.</p><div className="row"><input className="grow" placeholder="Focus (optional)" value={focus} onChange={(e) => setFocus(e.target.value)} aria-label="Comparison focus" /><Btn onClick={go} busy={busy === "c"} disabled={ids.length < 2 || ids.length > 5}>Compare {ids.length || ""}</Btn></div>
    <ErrorBox error={err} />{r && <div><Md text={r.comparison} /><p className="small muted">{r.documents.map((d: any) => `[${d.tag}] ${d.name}${d.truncated ? " (truncated)" : ""}`).join(" · ")}</p></div>}</Card>;
}
function DocDetail({ id, tab, setTab }: { id: number; tab: string; setTab: (t: string) => void }) {
  const { toast } = useUI(); const { busy, run } = useAction(); const p = useAsync(() => api.get(`/documents/${id}/preview`), [id]);
  const [url, setUrl] = useState(""); const [page, setPage] = useState(0); const [style, setStyle] = useState("brief"); const [sum, setSum] = useState<any>(null);
  const [fields, setFields] = useState<[string, string][]>([["title", "document title"], ["date", "main date mentioned"]]); const [ext, setExt] = useState<any>(null);
  useEffect(() => { setSum(null); setExt(null); setUrl(""); setPage(0); }, [id]);
  useEffect(() => { let u = ""; if (tab === "original" && p.data?.has_original) raw(`/documents/${id}/file`).then((r) => r.blob()).then((b) => { u = URL.createObjectURL(b); setUrl(u); }).catch((e) => toast(errMsg(e), true)); return () => { if (u) URL.revokeObjectURL(u); }; }, [tab, id, p.data?.has_original, toast]);
  const d = p.data;
  return (
    <Card title={d ? d.name : "Document"} actions={d && <><Btn kind="sm" onClick={() => download(`/documents/${id}/report.md`, `document-${id}.md`)}>Report MD</Btn><Btn kind="sm" onClick={() => download(`/documents/${id}/report.pdf`, `document-${id}.pdf`)}>Report PDF</Btn></>}>
      {p.loading && !d ? <Loading /> : p.error ? <ErrorBox error={p.error} /> : d && <>
        <div className="row small"><Badge kind={statusKind(d.extract_status)}>{d.extract_status}</Badge><Badge>retrieval: {d.embed_status}</Badge>{d.ocr_pages > 0 && <Badge kind="warn">OCR on {d.ocr_pages} page(s)</Badge>}</div>
        {d.extract_note && <Note>{d.extract_note}</Note>}
        <Tabs value={tab} onChange={setTab} tabs={[["preview", "Text"], ["tables", `Tables (${d.tables.length})`], ["original", "Original"], ["summary", "Summarize"], ["extract", "Extract data"]]} />
        {tab === "preview" && (!d.pages_data.length ? <Empty>No extracted text.</Empty> : <>
          <Field label={`${d.unit || "unit"}`}><select value={page} onChange={(e) => setPage(Number(e.target.value))}><option value={0}>All</option>{d.pages_data.map((x: any) => <option key={x.page} value={x.page}>{x.page}{x.label ? " — " + x.label : ""}</option>)}</select></Field>
          {d.pages_data.filter((x: any) => !page || x.page === page).map((x: any) => <div key={x.page}><h3>{d.unit} {x.page}{x.label ? ` — ${x.label}` : ""}</h3><pre style={{ whiteSpace: "pre-wrap" }}>{x.text || "(no text on this unit)"}</pre></div>)}</>)}
        {tab === "tables" && (!d.tables.length ? <Empty>No tables detected.</Empty> : d.tables.map((t: any, i: number) => <div key={i}><h3>{t.label} <span className="muted small">({t.total_rows} rows{t.rows.length < t.total_rows ? `, first ${t.rows.length} shown` : ""})</span></h3><DataTable headers={t.rows[0].map((_: unknown, j: number) => String(t.rows[0][j] ?? `col ${j + 1}`))} rows={t.rows.slice(1)} /></div>))}
        {tab === "original" && (!d.has_original ? <Empty>The original file is only kept for PDFs and images.</Empty> : !url ? <Loading /> : d.name.toLowerCase().endsWith(".pdf") ? <iframe className="preview" title="PDF preview" src={url} sandbox="" /> : <img src={url} alt={d.name} style={{ maxWidth: "100%" }} />)}
        {tab === "summary" && <><div className="row"><select value={style} onChange={(e) => setStyle(e.target.value)} aria-label="Summary style"><option value="brief">Brief</option><option value="bullets">Bullets</option><option value="detailed">Detailed</option></select>
          <Btn kind="primary" busy={busy === "sum"} onClick={async () => { setSum(await run("sum", () => api.post(`/documents/${id}/summarize`, { style }))); }}>Summarize</Btn></div>
          {sum && <div><Md text={sum.summary} /><p className="small muted">{sum.provider} · {sum.model} · covered {sum.document ? "" : ""}units {sum.pages_covered?.join("–")} in {sum.sections_summarized} section(s)</p></div>}</>}
        {tab === "extract" && <><p className="small muted">Define fields. Every returned value is checked against the document text; unverified values are flagged.</p>
          {fields.map(([k, v], i) => <div key={i} className="row"><input aria-label="field name" value={k} onChange={(e) => setFields(fields.map((f, j) => j === i ? [e.target.value, f[1]] : f))} /><input className="grow" aria-label="field description" value={v} onChange={(e) => setFields(fields.map((f, j) => j === i ? [f[0], e.target.value] : f))} /><Btn kind="smdanger" onClick={() => setFields(fields.filter((_, j) => j !== i))}>×</Btn></div>)}
          <div className="row"><Btn kind="sm" onClick={() => setFields([...fields, ["", ""]])}>Add field</Btn><Btn kind="primary" busy={busy === "ext"} disabled={!fields.length || fields.some(([k]) => !k.trim())} onClick={async () => setExt(await run("ext", () => api.post(`/documents/${id}/extract`, { schema: Object.fromEntries(fields.filter(([k]) => k.trim())) })))}>Extract</Btn></div>
          {ext && <div className="tablewrap"><table><thead><tr><th>Field</th><th>Value</th><th>Evidence</th></tr></thead><tbody>{Object.entries(ext.fields).map(([k, v]: [string, any]) => <tr key={k}><td>{k}</td><td>{v.value === null ? <span className="muted">not found</span> : String(v.value)}</td><td>{v.verified ? <><Badge kind="ok">verified p.{v.page}</Badge> <span className="small">{v.evidence}</span></> : v.value !== null ? <Badge kind="bad">not verified in text</Badge> : "—"}</td></tr>)}</tbody></table></div>}</>}
      </>}
    </Card>
  );
}
