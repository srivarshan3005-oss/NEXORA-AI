import { useState } from "react";
import { api, download, errMsg } from "../api";
import { Badge, Btn, Card, Empty, ErrorBox, Field, Loading, Note, Page, Tabs, useAction, useAsync, useUI } from "../ui";

export function Memory() {
  const { confirm, toast } = useUI(); const { busy, run } = useAction(); const [tab, setTab] = useState("memories"); const [kind, setKind] = useState(""); const [q, setQ] = useState(""); const [sel, setSel] = useState<number[]>([]);
  const status = useAsync(() => api.get("/memory/status"), []); const items = useAsync<any[]>(() => api.get(`/memory?${q ? "q=" + encodeURIComponent(q) + "&" : ""}${kind ? "kind=" + kind : ""}`), [q, kind]); const projects = useAsync(() => api.get("/code/projects"), []);
  const [body, setBody] = useState(""); const [nk, setNk] = useState("general"); const [np, setNp] = useState(0);
  const add = async () => { if (await run("a", () => api.post("/memory", { body: body.trim(), kind: nk, project_id: nk === "project" ? np : undefined }), "Memory saved")) { setBody(""); await items.reload(); await status.reload(); } };
  const edit = async (m: any) => { const t = window.prompt("Edit memory", m.body); if (t && t.trim() && t !== m.body) { await run("e", () => api.patch(`/memory/${m.id}`, { body: t.trim() }), "Updated"); await items.reload(); } };
  const del = async (id: number) => { if (!(await confirm({ title: "Delete this memory?", danger: true, confirmLabel: "Delete" }))) return; await run("d", () => api.del(`/memory/${id}`), "Deleted"); setSel(sel.filter((x) => x !== id)); await items.reload(); await status.reload(); };
  const bulk = async () => { if (!(await confirm({ title: `Delete ${sel.length} memories?`, danger: true, confirmLabel: "Delete all selected" }))) return; await run("b", () => api.post("/memory/bulk-delete", { ids: sel }), "Deleted"); setSel([]); await items.reload(); await status.reload(); };
  const reindex = async () => { const t = await run("r", () => api.post("/background", { kind: "reindex_memory", params: {} }), "Re-embedding started in the background"); if (t) toast("Follow progress in Background Tasks"); };
  const s = status.data; const list = items.data || [];
  return (
    <Page title="Memory" sub="What NEXORA remembers about you. Memories are per user; project memories only apply inside their project.">
      {s && <Card title="Search mode"><div className="row"><Badge kind={s.semantic ? "ok" : "warn"}>{s.semantic ? "Semantic search" : "Lexical fallback"}</Badge><Badge>{s.embedding_model}</Badge>{s.pgvector && <Badge kind="ok">pgvector</Badge>}<Badge kind={s.stale ? "warn" : "ok"}>{s.stale} stale</Badge><Badge>{s.total} total</Badge></div><p className="small muted">{s.search_mode}. Backend: {s.search_backend}.</p>{s.note && <Note>{s.note}</Note>}{s.stale > 0 && <Btn onClick={reindex} busy={busy === "r"}>Re-embed in background</Btn>}</Card>}
      <Tabs value={tab} onChange={setTab} tabs={[["memories", "Memories"], ["prefs", "Preferences"], ["context", "Context inspector"]]} />
      {tab === "memories" && <>
        <Card title="Add memory"><textarea rows={2} value={body} onChange={(e) => setBody(e.target.value)} placeholder="e.g. I prefer metric units" aria-label="Memory text" maxLength={2000} /><div className="row" style={{ marginTop: ".4rem" }}><select value={nk} onChange={(e) => setNk(e.target.value)} aria-label="Kind"><option value="general">General</option><option value="preference">Preference (always used)</option><option value="project">Project</option></select>
          {nk === "project" && <select value={np} onChange={(e) => setNp(Number(e.target.value))} aria-label="Project"><option value={0}>Choose project…</option>{(projects.data?.projects || []).map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>}<Btn kind="primary" onClick={add} busy={busy === "a"} disabled={!body.trim() || (nk === "project" && !np)}>Save</Btn></div></Card>
        <Card title="Saved memories" actions={<><Btn kind="sm" onClick={() => download("/memory/export", "nexora-memories.json").catch((e) => toast(errMsg(e), true))}>Export JSON</Btn>{sel.length > 0 && <Btn kind="smdanger" onClick={bulk}>Delete {sel.length}</Btn>}</>}>
          <div className="row"><input className="grow" placeholder="Search memories (uses the mode above)…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search memories" /><select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Filter kind" disabled={!!q}><option value="">All kinds</option><option value="general">General</option><option value="preference">Preference</option><option value="project">Project</option></select></div>
          {items.loading && !items.data ? <Loading /> : items.error ? <ErrorBox error={items.error} retry={items.reload} /> : !list.length ? <Empty>{q ? "Nothing relevant found." : "No memories yet."}</Empty> :
            <div className="tablewrap"><table><tbody>{list.map((m) => <tr key={m.id}><td><input type="checkbox" aria-label={"Select memory " + m.id} checked={sel.includes(m.id)} onChange={(e) => setSel(e.target.checked ? [...sel, m.id] : sel.filter((x) => x !== m.id))} /></td><td>{m.body}<div className="small muted">{m.created}{m.score !== undefined && ` · score ${m.score} (${m.mode})`}</div></td><td><Badge>{m.kind}</Badge>{m.semantic === false && <Badge kind="warn">lexical</Badge>}</td><td><Btn kind="sm" onClick={() => edit(m)}>Edit</Btn> <Btn kind="smdanger" onClick={() => del(m.id)}>Delete</Btn></td></tr>)}</tbody></table></div>}
        </Card></>}
      {tab === "prefs" && <Prefs />}{tab === "context" && <ContextInspector />}
    </Page>
  );
}
function Prefs() {
  const { busy, run } = useAction(); const p = useAsync(() => api.get("/memory/preferences"), []); const set = useAsync(() => api.get("/settings"), []);
  const [f, setF] = useState<any>(null); if (p.data && !f) setF({ response_style: p.data.response_style, language: p.data.language, custom_instructions: p.data.custom_instructions });
  if (p.loading || !f) return <Loading />; if (p.error) return <ErrorBox error={p.error} />;
  return <Card title="Preferences"><div className="col">
    <Field label="Response style"><select value={f.response_style} onChange={(e) => setF({ ...f, response_style: e.target.value })}><option value="concise">Concise</option><option value="balanced">Balanced</option><option value="detailed">Detailed</option></select></Field>
    <Field label="Reply language (blank = same as you)"><input value={f.language} onChange={(e) => setF({ ...f, language: e.target.value })} maxLength={40} /></Field>
    <Field label="Standing instructions"><textarea rows={3} value={f.custom_instructions} onChange={(e) => setF({ ...f, custom_instructions: e.target.value })} maxLength={1000} /></Field>
    <label className="row"><input type="checkbox" checked={!!set.data?.memory_enabled} onChange={async (e) => { await run("m", () => api.put("/settings", { memory_enabled: e.target.checked }), e.target.checked ? "Memory on" : "Memory off"); await set.reload(); }} /> Use memories in chat (turn off to stop recalling and injecting them)</label>
    <div><Btn kind="primary" busy={busy === "p"} onClick={() => run("p", () => api.put("/memory/preferences", f), "Preferences saved")}>Save preferences</Btn></div></div></Card>;
}
function ContextInspector() {
  const [q, setQ] = useState(""); const [cid, setCid] = useState(0); const convs = useAsync<any[]>(() => api.get("/conversations"), []); const [r, setR] = useState<any>(null); const [err, setErr] = useState("");
  const go = async () => { setErr(""); try { setR(await api.get(`/memory/context?q=${encodeURIComponent(q)}${cid ? "&conversation_id=" + cid : ""}`)); } catch (e) { setErr(errMsg(e)); } };
  return <Card title="What would the model see?"><p className="small muted">Shows exactly which preferences, memories and project context would be added to a prompt for this message.</p>
    <div className="row"><input className="grow" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type a message…" aria-label="Message" /><select value={cid} onChange={(e) => setCid(Number(e.target.value))} aria-label="Conversation"><option value={0}>No conversation</option>{(convs.data || []).map((c) => <option key={c.id} value={c.id}>{c.title}</option>)}</select><Btn kind="primary" onClick={go}>Inspect</Btn></div><ErrorBox error={err} />
    {r && <div style={{ marginTop: ".5rem" }}><p>Style: {r.style || <span className="muted">default</span>}</p><p>Preferences: {r.preferences.length ? r.preferences.join("; ") : <span className="muted">none</span>}</p>
      <p>Recalled memories: {r.memories.length ? r.memories.map((m: any) => `${m.body} (${m.kind}, ${m.score}, ${m.mode})`).join("; ") : <span className="muted">none</span>}</p><p>Project: {r.project ? `${r.project.name} (${r.project.files} files)` : <span className="muted">none</span>}</p><p>History: {r.history_messages} messages · system prompt {r.system_prompt_chars} chars</p></div>}</Card>;
}
