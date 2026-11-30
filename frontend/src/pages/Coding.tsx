import { useEffect, useMemo, useState } from "react";
import { api, download, errMsg } from "../api";
import { Badge, Btn, Card, DiffView, Empty, ErrorBox, Field, Loading, Md, Note, Page, Progress, Tabs, statusKind, useAction, useAsync, usePoll, useUI } from "../ui";

export function Coding() {
  const { toast, confirm } = useUI(); const { busy, run } = useAction(); const [pid, setPid] = useState<number | null>(null);
  const projects = useAsync(() => api.get("/code/projects"), []); const status = useAsync(() => api.get("/code/status"), []);
  const [name, setName] = useState(""); const [tpl, setTpl] = useState("python");
  const create = async () => { const r = await run("c", () => api.post("/code/projects", { name: name.trim(), template: tpl }), "Project created"); if (r) { setName(""); await projects.reload(); setPid(r.project.id); } };
  const del = async (id: number) => { if (!(await confirm({ title: "Delete project?", body: <p>All files, history and project memories are removed.</p>, danger: true, confirmLabel: "Delete" }))) return; await run("d", () => api.del(`/code/projects/${id}`), "Deleted"); if (pid === id) setPid(null); await projects.reload(); };
  const list: any[] = projects.data?.projects || [];
  return (
    <Page title="Coding Studio" sub="Projects with files, diffs, model assistance and sandboxed execution.">
      {status.data && !status.data.execution_available && <Note>Code execution is <b>disabled</b>: {status.data.reason} There is no unrestricted fallback. You can still edit, review and generate code.</Note>}
      <AutoBuild execAvailable={!!status.data?.execution_available} onProject={(id) => { void projects.reload(); setPid(id); }} />
      <div className="grid g2">
        <Card title="Projects">
          <div className="row"><input placeholder="New project name" value={name} onChange={(e) => setName(e.target.value)} aria-label="Project name" maxLength={100} /><select value={tpl} onChange={(e) => setTpl(e.target.value)} aria-label="Template"><option value="python">Python</option><option value="node">Node.js</option><option value="empty">Empty</option></select><Btn kind="primary" onClick={create} busy={busy === "c"} disabled={!name.trim()}>Create</Btn></div>
          {projects.loading && !projects.data ? <Loading /> : projects.error ? <ErrorBox error={projects.error} retry={projects.reload} /> : !list.length ? <Empty>No projects yet.</Empty> :
            list.map((p) => <div key={p.id} className="convitem" role="button" tabIndex={0} onClick={() => setPid(p.id)} onKeyDown={(e) => e.key === "Enter" && setPid(p.id)} style={pid === p.id ? { background: "var(--panel2)" } : undefined}><span className="grow">{p.name}<div className="small muted">updated {p.updated}</div></span><Btn kind="smdanger" onClick={() => del(p.id)}>Delete</Btn></div>)}
        </Card>
      </div>
      {pid && <Workspace key={pid} pid={pid} exec={!!status.data?.execution_available} toast={toast} />}
    </Page>
  );
}

const ACTIVE = ["queued", "running", "pausing", "paused", "cancelling"];
function AutoBuild({ execAvailable, onProject }: { execAvailable: boolean; onProject: (id: number) => void }) {
  const { busy, run } = useAction(); const [goal, setGoal] = useState(""); const [lang, setLang] = useState("python"); const [repairs, setRepairs] = useState(3); const [unverified, setUnverified] = useState(false);
  const [tid, setTid] = useState<number | null>(null); const [d, setD] = useState<any>(null); const [err, setErr] = useState("");
  const refresh = async (id: number) => { try { setD(await api.get(`/devbuild/${id}`)); setErr(""); } catch (x) { setErr(errMsg(x)); } };
  useEffect(() => { void api.get("/devbuild").then((r) => { const b = (r.builds || [])[0]; if (b) { setTid(b.id); void refresh(b.id); } }).catch(() => undefined); }, []);
  usePoll(() => { if (tid) void refresh(tid); }, 1500, !!tid && (!d || ACTIVE.includes(d.status)));
  const start = async () => { setErr(""); const r = await run("start", () => api.post("/devbuild", { goal: goal.trim(), language: lang, max_repairs: repairs, allow_unverified: unverified }), "Build queued"); if (r) { setTid(r.id); setD(null); void refresh(r.id); } };
  const act = async (a: string) => { if (tid) { await run(a, () => api.post(`/background/${tid}/${a}`)); await refresh(tid); } };
  const rep = d?.report; const verdict = rep?.verdict as string | undefined; const active = d && ACTIVE.includes(d.status);
  const pid: number | undefined = rep?.project_id || d?.project_id;
  return (
    <Card title="Autonomous build">
      <p className="muted small">Describe what to build. NEXORA plans it, writes the files, runs the tests in the sandbox, repairs failures (limited attempts), re-runs them, and packages the project. A build is only called <b>verified</b> if real tests ran and passed twice.</p>
      {!execAvailable && <Note>Code execution is unavailable, so builds cannot be verified. You may still generate files by ticking “allow unverified”.</Note>}
      <div className="col">
        <textarea rows={3} value={goal} onChange={(e) => setGoal(e.target.value)} placeholder="e.g. A Python library that parses and validates ISO-8601 durations, with unit tests." aria-label="Build goal" maxLength={4000} />
        <div className="row">
          <select value={lang} onChange={(e) => setLang(e.target.value)} aria-label="Build language"><option value="python">Python</option><option value="node">Node.js</option></select>
          <select value={repairs} onChange={(e) => setRepairs(Number(e.target.value))} aria-label="Repair attempts">{[0, 1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n} repair attempt{n === 1 ? "" : "s"}</option>)}</select>
          <label className="row small"><input type="checkbox" checked={unverified} onChange={(e) => setUnverified(e.target.checked)} /> allow unverified</label>
          <Btn kind="primary" onClick={start} busy={busy === "start"} disabled={goal.trim().length < 10 || !!active}>Build</Btn>
        </div>
      </div>
      {err && <div className="err" role="alert">{err}</div>}
      {d && (
        <div className="col" style={{ marginTop: ".8rem" }} aria-label="Build status">
          <div className="row"><b>Build #{d.id}</b> <Badge kind={statusKind(d.status)}>{d.status}</Badge>{verdict && <Badge kind={verdict === "verified" ? "ok" : verdict === "unverified" ? "warn" : "bad"}>{verdict}</Badge>}{d.stage && active && <span className="muted small">stage: {d.stage}</span>}</div>
          {active && <Progress value={d.progress || 0} />}
          {active && <div className="row">{d.status === "running" && <Btn kind="sm" onClick={() => act("pause")} busy={busy === "pause"}>Pause</Btn>}{d.status === "paused" && <Btn kind="sm" onClick={() => act("resume")} busy={busy === "resume"}>Resume</Btn>}<Btn kind="smdanger" onClick={() => act("cancel")} busy={busy === "cancel"}>Cancel</Btn></div>}
          {d.error && <div className="err" role="alert">{d.error}</div>}
          {rep && <p className="small">{rep.tests_executed ?? 0} test(s) in the last run · {rep.repairs_used} repair attempt(s) · {(rep.attempts || []).length} sandbox run(s){rep.model ? ` · model ${rep.provider}/${rep.model}` : ""}{rep.reason && verdict !== "failed" ? ` · ${rep.reason}` : ""}</p>}
          {(rep?.quality || []).length > 0 && <ul className="small">{rep.quality.map((q: any, i: number) => <li key={i}><Badge kind={q.severity === "error" ? "bad" : "warn"}>{q.severity}</Badge> {q.path} {q.issue}</li>)}</ul>}
          {pid && <div className="row"><Btn kind="sm" onClick={() => onProject(pid)}>Open project</Btn><Btn kind="sm" onClick={() => download(`/code/projects/${pid}/export.zip`, `nexora-build-${pid}.zip`)}>Download ZIP</Btn></div>}
          <details><summary className="small">Steps ({(d.steps || []).length})</summary><ol className="small">{(d.steps || []).map((x: any, i: number) => <li key={i}><b>{x.stage}</b> — {x.status}{x.detail ? `: ${x.detail}` : ""}</li>)}</ol></details>
        </div>
      )}
    </Card>
  );
}

function Workspace({ pid, exec, toast }: { pid: number; exec: boolean; toast: (t: string, bad?: boolean) => void }) {
  const { confirm } = useUI(); const { busy, run } = useAction(); const tree = useAsync(() => api.get(`/code/projects/${pid}`), [pid]);
  const [file, setFile] = useState(""); const [content, setContent] = useState(""); const [saved, setSaved] = useState(""); const [tab, setTab] = useState("ai");
  const files: any[] = tree.data?.files || []; const dirty = file !== "" && content !== saved;
  const openFile = async (p: string) => { if (dirty && !(await confirm({ title: "Discard unsaved changes?", confirmLabel: "Discard", danger: true }))) return; try { const f = await api.get(`/code/projects/${pid}/file?path=${encodeURIComponent(p)}`); setFile(p); setContent(f.content); setSaved(f.content); } catch (e) { toast(errMsg(e), true); } };
  const save = async () => { const r = await run("save", () => api.put(`/code/projects/${pid}/file`, { path: file, content }), "Saved"); if (r) { setSaved(content); await tree.reload(); } };
  const newFile = async () => { const p = window.prompt("New file path (e.g. src/util.py)"); if (!p) return; const r = await run("nf", () => api.put(`/code/projects/${pid}/file`, { path: p.trim(), content: "" })); if (r) { await tree.reload(); await openFile(p.trim()); } };
  const newDir = async () => { const p = window.prompt("New folder path"); if (p) { await run("nd", () => api.post(`/code/projects/${pid}/folder`, { path: p.trim() }), "Folder created"); await tree.reload(); } };
  const move = async () => { const d = window.prompt("Move/rename to", file); if (d && d !== file) { await run("mv", () => api.post(`/code/projects/${pid}/move`, { src: file, dst: d.trim() }), "Moved"); setFile(""); await tree.reload(); } };
  const del = async () => { if (!(await confirm({ title: `Delete ${file}?`, danger: true, confirmLabel: "Delete" }))) return; await run("del", () => api.del(`/code/projects/${pid}/file?path=${encodeURIComponent(file)}`), "Deleted"); setFile(""); await tree.reload(); };
  const rows = useMemo(() => { const dirs: string[] = tree.data?.dirs || []; const all = [...dirs.map((d) => ({ p: d, dir: true })), ...files.map((f) => ({ p: f.path, dir: false }))].sort((a, b) => a.p.localeCompare(b.p)); return all; }, [tree.data, files]);
  useEffect(() => { const h = (e: BeforeUnloadEvent) => { if (dirty) e.preventDefault(); }; window.addEventListener("beforeunload", h); return () => window.removeEventListener("beforeunload", h); }, [dirty]);
  return (
    <div className="grid g2" style={{ gridTemplateColumns: "minmax(200px,260px) minmax(0,1fr)" }}>
      <Card title="Files" actions={<><Btn kind="sm" onClick={newFile}>+ File</Btn><Btn kind="sm" onClick={newDir}>+ Folder</Btn></>}>
        {tree.loading && !tree.data ? <Loading /> : tree.error ? <ErrorBox error={tree.error} /> : !rows.length ? <Empty>Empty project.</Empty> : <div className="tree" role="tree">{rows.map((r) => <div key={r.p} role="treeitem" className={file === r.p ? "on" : ""} style={{ paddingLeft: (r.p.split("/").length - 1) * 12 + 4 }} tabIndex={0} onClick={() => !r.dir && openFile(r.p)} onKeyDown={(e) => e.key === "Enter" && !r.dir && openFile(r.p)}>{r.dir ? "📁 " : "📄 "}{r.p.split("/").pop()}</div>)}</div>}
        <hr /><Btn kind="sm" onClick={() => download(`/code/projects/${pid}/export.zip`, `project-${pid}.zip`).catch((e) => toast(errMsg(e), true))}>Download ZIP</Btn>
      </Card>
      <div>
        <Card title={file || "Editor"} actions={file ? <><Btn kind="primary" onClick={save} busy={busy === "save"} disabled={!dirty}>Save{dirty ? " *" : ""}</Btn><Btn kind="sm" onClick={move}>Rename/move</Btn><Btn kind="smdanger" onClick={del}>Delete</Btn></> : undefined}>
          {file ? <textarea className="editor" value={content} onChange={(e) => setContent(e.target.value)} spellCheck={false} aria-label={"Editor for " + file} rows={16} onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key === "s") { e.preventDefault(); if (dirty) void save(); } }} /> : <Empty>Select a file to edit.</Empty>}
        </Card>
        <Tabs value={tab} onChange={setTab} tabs={[["ai", "AI assistant"], ["run", "Run & test"], ["history", "History"]]} />
        {tab === "ai" && <AiPanel pid={pid} file={file} onApplied={async () => { await tree.reload(); if (file) await openFile(file); }} />}
        {tab === "run" && <RunPanel pid={pid} exec={exec} file={file} onFix={() => setTab("ai")} />}
        {tab === "history" && <History pid={pid} onChanged={async () => { await tree.reload(); }} />}
      </div>
    </div>
  );
}

function AiPanel({ pid, file, onApplied }: { pid: number; file: string; onApplied: () => Promise<void> }) {
  const { busy, run } = useAction(); const [action, setAction] = useState("explain"); const [ins, setIns] = useState(""); const [err, setErr] = useState(""); const [r, setR] = useState<any>(null); const [pick, setPick] = useState<Record<string, boolean>>({});
  const go = async () => { setErr(""); setR(null); try { const x = await api.post(`/code/projects/${pid}/ai`, { action, instruction: ins, paths: file ? [file] : undefined }); setR(x); setPick(Object.fromEntries(x.proposals.filter((p: any) => p.valid).map((p: any) => [p.path, true]))); } catch (e) { setErr(errMsg(e)); } };
  const apply = async () => { const ch = r.proposals.filter((p: any) => p.valid && pick[p.path]).map((p: any) => ({ path: p.path, content: p.content })); if (!ch.length) return; await run("ap", () => api.post(`/code/projects/${pid}/apply`, { changes: ch, source: "ai:" + action }), `Applied ${ch.length} file(s)`); setR(null); await onApplied(); };
  return <Card><div className="row"><select value={action} onChange={(e) => setAction(e.target.value)} aria-label="Action"><option value="explain">Explain</option><option value="review">Review</option><option value="debug">Debug</option><option value="refactor">Refactor</option><option value="tests">Generate tests</option><option value="generate">Generate code</option></select><span className="small muted">context: {file || "first project files"}</span></div>
    <textarea rows={3} value={ins} onChange={(e) => setIns(e.target.value)} placeholder="Instruction (what should the model do?)" aria-label="Instruction" style={{ marginTop: ".4rem" }} /><div className="row" style={{ marginTop: ".4rem" }}><Btn kind="primary" onClick={go} disabled={!!busy}>{busy === "ai" ? "Working…" : "Run"}</Btn></div>
    <ErrorBox error={err} />
    {r && <div style={{ marginTop: ".6rem" }}><Note>{r.note}</Note><Md text={r.answer} /><p className="small muted">{r.provider} · {r.model}</p>
      {r.proposals.map((p: any) => <div key={p.path} className="note"><label className="row"><input type="checkbox" disabled={!p.valid} checked={!!pick[p.path]} onChange={(e) => setPick({ ...pick, [p.path]: e.target.checked })} /> <b className="mono">{p.path}</b> <Badge kind={p.valid ? (p.action === "create" ? "ok" : "warn") : "bad"}>{p.valid ? p.action : "invalid: " + p.reason}</Badge></label>{p.valid && <details><summary>Diff</summary><DiffView diff={p.diff} /></details>}</div>)}
      {r.proposals.some((p: any) => p.valid) && <Btn kind="primary" onClick={apply} busy={busy === "ap"}>Apply selected</Btn>}</div>}</Card>;
}

function RunPanel({ pid, exec, file, onFix }: { pid: number; exec: boolean; file: string; onFix: () => void }) {
  const { busy, run } = useAction(); const [lang, setLang] = useState("python"); const [ok, setOk] = useState(false); const [out, setOut] = useState<any>(null); const [stdin, setStdin] = useState(""); const [ana, setAna] = useState<any>(null);
  const runs = useAsync(() => api.get(`/code/projects/${pid}/runs`), [pid]);
  const doTest = async () => { setOut(null); setAna(null); const r = await run("t", () => api.post(`/code/projects/${pid}/test`, { approve: ok, language: lang })); if (r) setOut(r); await runs.reload(); };
  const doRun = async () => { setOut(null); setAna(null); const r = await run("r", () => api.post(`/code/projects/${pid}/run`, { approve: ok, file, stdin })); if (r) setOut(r); await runs.reload(); };
  const analyze = async () => { const r = await run("a", () => api.post(`/code/projects/${pid}/runs/${out.run_id}/analyze`, {})); if (r) setAna(r); };
  if (!exec) return <Card><Empty>Execution is disabled on this server (no OS-level isolation available).</Empty></Card>;
  return <Card><Note>Code runs inside a Bubblewrap sandbox: no network, no host files, CPU/memory/time limits. You must approve each execution.</Note>
    <label className="row"><input type="checkbox" checked={ok} onChange={(e) => setOk(e.target.checked)} /> I approve running this project's code in the sandbox</label>
    <div className="row" style={{ marginTop: ".4rem" }}><select value={lang} onChange={(e) => setLang(e.target.value)} aria-label="Test language"><option value="python">Python (unittest)</option><option value="node">Node (node --test)</option></select><Btn kind="primary" onClick={doTest} busy={busy === "t"} disabled={!ok}>Run tests</Btn><Btn onClick={doRun} busy={busy === "r"} disabled={!ok || !file}>Run {file || "file"}</Btn></div>
    <Field label="stdin for file runs"><input value={stdin} onChange={(e) => setStdin(e.target.value)} /></Field>
    {out && <div style={{ marginTop: ".5rem" }}><div className="row"><Badge kind={out.status === "ok" ? "ok" : "bad"}>{out.status}</Badge><span className="small muted">exit {out.exit_code} · {out.duration_ms} ms</span>{out.status !== "ok" && <Btn kind="sm" onClick={analyze} busy={busy === "a"}>Analyse error with AI</Btn>}</div>
      {out.stdout && <><h3>stdout</h3><pre>{out.stdout}</pre></>}{out.stderr && <><h3>stderr</h3><pre>{out.stderr}</pre></>}</div>}
    {ana && <div className="note"><Md text={ana.answer} />{ana.proposals.length > 0 && <p className="small">Proposed fixes are in the AI assistant tab flow — re-run “Debug” there to review and apply. <button className="btn sm" onClick={onFix}>Open AI assistant</button></p>}</div>}
    <h3>Recent runs</h3>{runs.data?.runs?.length ? <div className="tablewrap"><table><tbody>{runs.data.runs.slice(0, 8).map((r: any) => <tr key={r.id}><td>{r.created}</td><td>{r.kind} {r.file || r.language}</td><td><Badge kind={statusKind(r.status)}>{r.status}</Badge></td><td>{r.duration_ms} ms</td></tr>)}</tbody></table></div> : <p className="muted small">None yet.</p>}</Card>;
}

function History({ pid, onChanged }: { pid: number; onChanged: () => Promise<void> }) {
  const { confirm } = useUI(); const { run } = useAction(); const h = useAsync(() => api.get(`/code/projects/${pid}/history`), [pid]); const [sel, setSel] = useState<any>(null);
  const show = async (id: number) => setSel(await api.get(`/code/projects/${pid}/changes/${id}`));
  const revert = async (id: number) => { if (!(await confirm({ title: "Revert this change?", body: <p>The file returns to its state before this change (recorded as a new change).</p>, confirmLabel: "Revert" }))) return; await run("rv", () => api.post(`/code/projects/${pid}/changes/${id}/revert`), "Reverted"); await h.reload(); await onChanged(); };
  return <Card>{h.loading && !h.data ? <Loading /> : h.error ? <ErrorBox error={h.error} /> : !h.data?.changes?.length ? <Empty>No changes recorded.</Empty> :
    <div className="tablewrap"><table><thead><tr><th>When</th><th>Path</th><th>Action</th><th>Source</th><th /></tr></thead><tbody>{h.data.changes.slice(0, 40).map((c: any) => <tr key={c.id}><td className="small">{c.created}</td><td className="mono">{c.path}</td><td>{c.action}</td><td>{c.source}</td><td><Btn kind="sm" onClick={() => show(c.id)}>Diff</Btn> {c.action !== "rename" && <Btn kind="sm" onClick={() => revert(c.id)}>Revert</Btn>}</td></tr>)}</tbody></table></div>}
    {sel && <><h3>{sel.path} — {sel.action}</h3>{sel.diff ? <DiffView diff={sel.diff} /> : <p className="muted">No textual diff.</p>}</>}</Card>;
}
