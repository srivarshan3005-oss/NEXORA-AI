import { useEffect, useState } from "react";
import { api, download, errMsg } from "../api";
import { Badge, Btn, Card, DiffView, Empty, ErrorBox, Field, Loading, Note, Page, Tabs, bytes, useAction, useAsync, useUI } from "../ui";

export function Websites() {
  const { confirm } = useUI(); const { busy, run } = useAction(); const [sel, setSel] = useState<string | null>(null);
  const list = useAsync(() => api.get("/websites"), []); const [name, setName] = useState(""); const [tpl, setTpl] = useState("static"); const [desc, setDesc] = useState(""); const [kind, setKind] = useState("static"); const [err, setErr] = useState("");
  const create = async () => { const r = await run("c", () => api.post("/websites", { name: name.trim(), template: tpl }), "Project created"); if (r) { setName(""); await list.reload(); setSel(r.id); } };
  const gen = async () => { setErr(""); try { const r = await api.post("/websites/generate", { description: desc, kind }); setDesc(""); await list.reload(); setSel(r.project.id); } catch (e) { setErr(errMsg(e)); } };
  const del = async (id: string) => { if (!(await confirm({ title: "Delete website project?", danger: true, confirmLabel: "Delete" }))) return; await run("d", () => api.del(`/websites/${id}`), "Deleted"); if (sel === id) setSel(null); await list.reload(); };
  const projects: any[] = list.data?.projects || [];
  return (
    <Page title="Website Builder" sub="Static HTML/CSS/JS or React (Vite) projects you can download and run on their own.">
      <div className="grid g2">
        <Card title="Create from template"><div className="row"><input placeholder="Project name" value={name} onChange={(e) => setName(e.target.value)} aria-label="Project name" maxLength={100} /><select value={tpl} onChange={(e) => setTpl(e.target.value)} aria-label="Template"><option value="static">Static HTML/CSS/JS</option><option value="react">React + Vite</option></select><Btn kind="primary" onClick={create} busy={busy === "c"} disabled={!name.trim()}>Create</Btn></div></Card>
        <Card title="Generate with AI"><textarea rows={3} value={desc} onChange={(e) => setDesc(e.target.value)} placeholder="Describe the website (at least 10 characters)…" aria-label="Website description" maxLength={4000} /><div className="row" style={{ marginTop: ".4rem" }}><select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Project type"><option value="static">Static</option><option value="react">React</option></select><Btn kind="primary" onClick={async () => { await run("g", gen); }} busy={busy === "g"} disabled={desc.trim().length < 10}>Generate</Btn></div><ErrorBox error={err} /><p className="small muted">Output is validated (no remote scripts, iframes, inline handlers or eval) before it is saved.</p></Card>
      </div>
      <Card title="Projects">{list.loading && !list.data ? <Loading /> : list.error ? <ErrorBox error={list.error} retry={list.reload} /> : !projects.length ? <Empty>No projects yet.</Empty> :
        projects.map((p) => <div key={p.id} className="convitem" role="button" tabIndex={0} onClick={() => setSel(p.id)} onKeyDown={(e) => e.key === "Enter" && setSel(p.id)} style={sel === p.id ? { background: "var(--panel2)" } : undefined}><span className="grow">{p.name} <Badge>{p.kind}</Badge><div className="small muted">{p.files.length} files · {p.assets} assets · {p.updated || p.created}</div></span><Btn kind="smdanger" onClick={() => del(p.id)}>Delete</Btn></div>)}</Card>
      {sel && <Editor key={sel} id={sel} onChanged={list.reload} />}
    </Page>
  );
}

function Editor({ id, onChanged }: { id: string; onChanged: () => Promise<void> }) {
  const { toast } = useUI(); const { busy, run } = useAction(); const p = useAsync(() => api.get(`/websites/${id}`), [id]); const [file, setFile] = useState(""); const [content, setContent] = useState(""); const [saved, setSaved] = useState(""); const [tab, setTab] = useState("preview");
  const d = p.data; useEffect(() => { if (d && !file && d.files.length) { const f = d.files.includes("index.html") ? "index.html" : d.files[0]; setFile(f); setContent(d.files_content[f]); setSaved(d.files_content[f]); } }, [d, file]);
  const pick = (f: string) => { setFile(f); setContent(d.files_content[f] ?? ""); setSaved(d.files_content[f] ?? ""); };
  const save = async () => { const r = await run("s", () => api.put(`/websites/${id}/file`, { path: file, content })); if (r) { setSaved(content); if (r.warnings?.length) toast(r.warnings.join("; "), true); else toast("Saved"); await p.reload(); await onChanged(); } };
  const newFile = async () => { const n = window.prompt("New file path (e.g. about.html or src/components/Footer.jsx)"); if (!n) return; if (await run("n", () => api.put(`/websites/${id}/file`, { path: n.trim(), content: "" }))) { await p.reload(); setFile(n.trim()); setContent(""); setSaved(""); } };
  const delFile = async () => { if (await run("df", () => api.del(`/websites/${id}/file?path=${encodeURIComponent(file)}`), "Deleted")) { setFile(""); await p.reload(); } };
  const rename = async () => { const n = window.prompt("Rename project", d.name); if (n?.trim()) { await run("rn", () => api.patch(`/websites/${id}`, { name: n.trim() }), "Renamed"); await p.reload(); await onChanged(); } };
  if (p.loading && !d) return <Card><Loading /></Card>; if (p.error || !d) return <Card><ErrorBox error={p.error} retry={p.reload} /></Card>;
  return (
    <Card title={d.name} actions={<><Btn kind="sm" onClick={rename}>Rename</Btn><Btn kind="sm" onClick={() => download(`/websites/${id}/export.zip`, `website-${id}.zip`).catch((e) => toast(errMsg(e), true))}>Download ZIP</Btn></>}>
      <div className="row"><Badge>{d.kind}</Badge>{d.check.runnable ? <Badge kind="ok">references resolve</Badge> : <Badge kind="bad">{d.check.issues.filter((i: any) => i.level === "error").length} problem(s)</Badge>}<span className="small muted">{d.check.method}</span></div>
      <div className="grid g2" style={{ gridTemplateColumns: "minmax(160px,220px) minmax(0,1fr)", marginTop: ".6rem" }}>
        <div><div className="row" style={{ marginBottom: ".3rem" }}><b>Files</b><Btn kind="sm" onClick={newFile}>+ File</Btn></div><div className="tree">{d.files.map((f: string) => <div key={f} className={f === file ? "on" : ""} tabIndex={0} role="button" onClick={() => pick(f)} onKeyDown={(e) => e.key === "Enter" && pick(f)}>📄 {f}</div>)}</div></div>
        <div><div className="row" style={{ marginBottom: ".3rem" }}><b className="grow mono">{file}</b><Btn kind="primary" onClick={save} busy={busy === "s"} disabled={!file || content === saved}>Save{content !== saved ? " *" : ""}</Btn>{file && <Btn kind="smdanger" onClick={delFile}>Delete</Btn>}</div>
          <textarea className="editor" rows={14} value={content} onChange={(e) => setContent(e.target.value)} spellCheck={false} aria-label={"Editor for " + file} disabled={!file} /></div>
      </div>
      <Tabs value={tab} onChange={setTab} tabs={[["preview", "Preview"], ["regen", "Regenerate with AI"], ["assets", `Assets (${d.assets.length})`], ["check", "Checks"]]} />
      {tab === "preview" && <Preview id={id} d={d} />}
      {tab === "regen" && <Regen id={id} file={file} onApplied={async (c: string) => { setContent(c); await p.reload(); }} />}
      {tab === "assets" && <Assets id={id} d={d} reload={p.reload} />}
      {tab === "check" && (d.check.issues.length ? <ul>{d.check.issues.map((i: any, k: number) => <li key={k}><Badge kind={i.level === "error" ? "bad" : "warn"}>{i.level}</Badge> <b className="mono">{i.file}</b>: {i.message}</li>)}</ul> : <p className="muted">No issues found.</p>)}
    </Card>
  );
}
function Preview({ id, d }: { id: string; d: any }) {
  const { busy, run } = useAction(); const [url, setUrl] = useState(""); const [key, setKey] = useState(0);
  const go = async () => { const r = await run("p", () => api.post(`/websites/${id}/preview`)); if (r) { setUrl(r.url); setKey(key + 1); } };
  if (!d.previewable) return <Note>{d.preview_note || "This project has no index.html to preview."}</Note>;
  return <div><Note>The preview runs in a <b>browser sandbox</b> (no network access, opaque origin, cannot reach this app). This is not OS-level isolation. The link expires after 10 minutes; unsaved edits are not shown.</Note>
    <Btn kind="primary" onClick={go} busy={busy === "p"}>{url ? "Reload preview" : "Open preview"}</Btn>
    {url && <iframe key={key} className="preview" title="Website preview" src={url} sandbox="allow-scripts allow-forms" referrerPolicy="no-referrer" style={{ marginTop: ".5rem" }} />}</div>;
}
function Regen({ id, file, onApplied }: { id: string; file: string; onApplied: (c: string) => Promise<void> }) {
  const { run } = useAction(); const [ins, setIns] = useState(""); const [r, setR] = useState<any>(null); const [err, setErr] = useState(""); const [wait, setWait] = useState(false);
  const go = async () => { setErr(""); setR(null); setWait(true); try { setR(await api.post(`/websites/${id}/regenerate`, { path: file, instruction: ins })); } catch (e) { setErr(errMsg(e)); } finally { setWait(false); } };
  const apply = async () => { if (await run("a", () => api.put(`/websites/${id}/file`, { path: file, content: r.content }), "Applied")) { await onApplied(r.content); setR(null); } };
  return <div><p className="small muted">Rewrites the selected file ({file || "none selected"}). You review the diff before anything is saved.</p><textarea rows={3} value={ins} onChange={(e) => setIns(e.target.value)} placeholder="e.g. Make the header sticky and add a dark colour scheme" aria-label="Regeneration instruction" /><Btn kind="primary" onClick={go} busy={wait} disabled={!file || ins.trim().length < 3}>Propose rewrite</Btn><ErrorBox error={err} />
    {r && <div style={{ marginTop: ".5rem" }}>{!r.valid && <ErrorBox error={"Rejected by safety checks: " + r.problems.join("; ")} />}<DiffView diff={r.diff || "(no changes)"} />{r.valid && <Btn kind="primary" onClick={apply}>Apply</Btn>}</div>}</div>;
}
function Assets({ id, d, reload }: { id: string; d: any; reload: () => Promise<void> }) {
  const { busy, run } = useAction(); const [urls, setUrls] = useState<Record<string, string>>({});
  useEffect(() => { let alive = true; const made: string[] = []; (async () => { const m: Record<string, string> = {}; for (const a of d.assets) { try { const b = await api.blob(`/websites/${id}/assets/${a.path.split("/").pop()}`); const u = URL.createObjectURL(b); made.push(u); m[a.path] = u; } catch { /* ignore */ } } if (alive) setUrls(m); })(); return () => { alive = false; made.forEach(URL.revokeObjectURL); }; }, [d.assets, id]);
  const up = async (f: File | undefined) => { if (f && (await run("u", () => api.upload(`/websites/${id}/assets?name=${encodeURIComponent(f.name)}`, f), "Asset uploaded"))) await reload(); };
  return <div><label className="btn">{busy === "u" ? "Uploading…" : "Upload image"}<input type="file" hidden accept="image/png,image/jpeg,image/gif,image/webp" onChange={(e) => { void up(e.target.files?.[0]); e.target.value = ""; }} /></label> <span className="small muted">PNG, JPEG, GIF, WEBP up to 2 MB (SVG is refused: it can carry scripts). {d.kind === "react" && "For React/Vite move the file into public/ to serve it."}</span>
    {!d.assets.length ? <Empty>No assets.</Empty> : <div className="grid g3" style={{ marginTop: ".6rem" }}>{d.assets.map((a: any) => <div key={a.path} className="card">{urls[a.path] && <img src={urls[a.path]} alt={a.path} style={{ maxWidth: "100%", maxHeight: 120 }} />}<div className="small mono">{a.path}</div><div className="small muted">{bytes(a.bytes)}</div><Btn kind="smdanger" onClick={async () => { await run("x", () => api.del(`/websites/${id}/assets/${a.path.split("/").pop()}`), "Deleted"); await reload(); }}>Delete</Btn></div>)}</div>}</div>;
}
