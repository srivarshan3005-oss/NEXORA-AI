import { useState } from "react";
import { api, download } from "../api";
import { Badge, Btn, Card, Empty, ErrorBox, Loading, Md, Note, Page, Progress, statusKind, useAction, useAsync, usePoll } from "../ui";

const LABELS: Record<string, string> = { direct_evidence: "Direct evidence", inference: "Inference (weak overlap)", unsupported: "Unsupported by retrieved text" };
export function Research() {
  const { busy, run } = useAction(); const [q, setQ] = useState(""); const [provider, setProvider] = useState("duckduckgo-html"); const [sel, setSel] = useState<number | null>(null);
  const provs = useAsync(() => api.get("/research/providers"), []); const list = useAsync(() => api.get("/research"), []);
  const proj = useAsync(() => (sel ? api.get(`/research/${sel}`) : Promise.resolve(null)), [sel]);
  const projects: any[] = list.data?.projects || (Array.isArray(list.data) ? list.data : []); const p = proj.data;
  usePoll(() => { void list.reload(); void proj.reload(); }, 2500, !!p && ["queued", "running"].includes(p.status));
  const start = async () => { const r = await run("go", () => api.post("/research", { question: q.trim(), provider }), "Research started"); if (r) { setQ(""); setSel(r.id); await list.reload(); } };
  const rep = p?.report;
  return (
    <Page title="Research" sub="Evidence-first: every claim is labelled by how well retrieved sources support it.">
      <div className="grid g2">
        <Card title="New research">
          <textarea rows={3} value={q} onChange={(e) => setQ(e.target.value)} placeholder="What do you want to find out?" aria-label="Research question" maxLength={2000} />
          <div className="row" style={{ marginTop: ".4rem" }}>
            <select value={provider} onChange={(e) => setProvider(e.target.value)} aria-label="Search provider">{(provs.data?.providers || []).map((x: any) => <option key={x.id} value={x.id} disabled={!x.available}>{x.name || x.id}{x.available ? "" : " (not configured)"}</option>)}</select>
            <Btn kind="primary" onClick={start} busy={busy === "go"} disabled={q.trim().length < 5}>Start</Btn>
          </div>
          <p className="small muted">Uses live web search; pages are fetched through SSRF-protected, DNS-pinned requests. Results depend on the search provider and are never presented as verified fact.</p>
        </Card>
        <Card title="Projects" actions={<Btn kind="sm" onClick={list.reload}>Refresh</Btn>}>
          {list.loading && !list.data ? <Loading /> : list.error ? <ErrorBox error={list.error} retry={list.reload} /> : !projects.length ? <Empty>No research yet.</Empty> :
            projects.slice(0, 15).map((x) => <div key={x.id} className="convitem" role="button" tabIndex={0} onClick={() => setSel(x.id)} onKeyDown={(e) => e.key === "Enter" && setSel(x.id)}><span className="grow">{String(x.question).slice(0, 70)}</span><Badge kind={statusKind(x.status)}>{x.status}</Badge></div>)}
        </Card>
      </div>
      {sel && <Card title={p?.question ? String(p.question).slice(0, 100) : `Research #${sel}`} actions={<>
        {p && ["queued", "running"].includes(p.status) && <Btn kind="smdanger" onClick={async () => { await run("c", () => api.post(`/research/${sel}/cancel`)); await proj.reload(); }}>Cancel</Btn>}
        {p && ["failed", "cancelled", "completed_with_limits"].includes(p.status) && <Btn kind="sm" onClick={async () => { await run("r", () => api.post(`/research/${sel}/retry`)); await proj.reload(); }}>Retry</Btn>}
        {rep && <><Btn kind="sm" onClick={() => download(`/research/${sel}/export.md`, `research-${sel}.md`)}>Markdown</Btn><Btn kind="sm" onClick={() => download(`/research/${sel}/export.pdf`, `research-${sel}.pdf`)}>PDF</Btn></>}</>}>
        {proj.loading && !p ? <Loading /> : proj.error ? <ErrorBox error={proj.error} /> : p && <>
          <div className="row"><Badge kind={statusKind(p.status)}>{p.status}</Badge>{["queued", "running"].includes(p.status) && <><Loading label="Researching…" /><div className="grow"><Progress value={p.status === "queued" ? 5 : 50} /></div></>}</div>
          <ErrorBox error={p.error || ""} />
          {rep && <>
            <Note>The summary is model-written and <b>unverified</b>. Each finding below is labelled by how well retrieved full-page text supports it; matching is heuristic and is not proof of truth.</Note>
            <h3>Summary</h3><Md text={rep.summary || ""} />
            <details><summary><b>Methodology</b></summary><p className="small">Provider: {rep.methodology?.provider} · {rep.methodology?.retrieved_sources} of {rep.methodology?.search_results} results retrieved as full text</p><ul className="small">{(rep.methodology?.queries || []).map((q: string, i: number) => <li key={i}>{q}</li>)}</ul><p className="small muted">{rep.methodology?.note}</p></details>
            <h3>Findings ({(rep.findings || []).length})</h3>
            {(rep.findings || []).map((f: any, i: number) => <div key={i} className="note"><Badge kind={f.label === "direct_evidence" ? "ok" : f.label === "unsupported" ? "bad" : "warn"}>{LABELS[f.label] || f.label}</Badge> {f.text}
              {(f.evidence || []).map((e: any, j: number) => <div key={j} className="small muted" style={{ marginTop: ".25rem" }}>“{e.quote}” — <b>source {e.source_id}</b>{e.source_title ? `, ${e.source_title}` : ""} (match {e.score})</div>)}</div>)}
            {(rep.conflicts || []).length > 0 && <><h3>Possible conflicts between sources ({rep.conflicts.length})</h3>{rep.conflicts.map((c: any, i: number) => <div key={i} className="note"><Badge kind="warn">{String(c.type).replace(/_/g, " ")}</Badge> sources {c.source_ids.join(" vs ")}: {c.values.map((v: unknown) => JSON.stringify(v)).join(" vs ")}<div className="small muted">{(c.contexts || []).map((x: string, k: number) => <div key={k}>“{x.slice(0, 200)}”</div>)}{c.note}</div></div>)}</>}
            <h3>Sources ({(rep.sources || []).length})</h3>
            <div className="tablewrap"><table><thead><tr><th>#</th><th>Title</th><th>Evidence status</th><th>Provider</th><th>Retrieved</th></tr></thead><tbody>{(rep.sources || []).map((x: any) => <tr key={x.id}><td>{x.id}</td><td><a href={x.url} target="_blank" rel="noopener noreferrer">{x.title}</a><div className="small muted">{x.url}</div>{x.published && <div className="small">published {x.published}</div>}{x.retrieval_error && <div className="small" style={{ color: "var(--danger)" }}>retrieval failed: {x.retrieval_error}</div>}</td>
              <td>{x.evidence_eligible ? <Badge kind="ok">full page retrieved</Badge> : <Badge kind="warn">search snippet only — not evidence</Badge>}</td><td>{x.provider}</td><td className="small">{x.retrieved_at}</td></tr>)}</tbody></table></div>
            {(rep.limitations || []).length > 0 && <details><summary><b>Limitations</b></summary><ul className="small">{rep.limitations.map((l: string, i: number) => <li key={i}>{l}</li>)}</ul></details>}</>}
        </>}
      </Card>}
    </Page>
  );
}
