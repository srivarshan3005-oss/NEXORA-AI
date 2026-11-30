import { useState } from "react";
import { api } from "../api";
import { Badge, Btn, Card, Empty, ErrorBox, Loading, Md, Note, Page, Progress, statusKind, useAction, useAsync, usePoll } from "../ui";

export function Agents() {
  const { busy, run } = useAction();
  const roles = useAsync(() => api.get("/agents/roles"), []); const jobs = useAsync(() => api.get("/agents/jobs"), []);
  const [task, setTask] = useState(""); const [mode, setMode] = useState<"all" | "auto" | "choose">("all"); const [picked, setPicked] = useState<string[]>([]); const [sel, setSel] = useState<number | null>(null);
  const job = useAsync(() => (sel ? api.get(`/agents/jobs/${sel}`) : Promise.resolve(null)), [sel]); const events = useAsync(() => (sel ? api.get(`/agents/jobs/${sel}/events`) : Promise.resolve(null)), [sel]);
  const active = (jobs.data?.jobs || jobs.data || []).some?.((j: any) => ["queued", "running", "retrying", "paused"].includes(j.status));
  usePoll(() => { void jobs.reload(); if (sel) { void job.reload(); void events.reload(); } }, 2000, !!active || (!!job.data && ["queued", "running", "retrying"].includes(job.data.status)));
  const list: any[] = jobs.data?.jobs || (Array.isArray(jobs.data) ? jobs.data : []);

  const start = async () => {
    const body: any = { task: task.trim(), roles: mode === "all" ? undefined : mode === "auto" ? "auto" : picked };
    const j = await run("start", () => api.post("/agents/jobs", body), "Job started"); if (j) { setTask(""); setSel(j.id); await jobs.reload(); }
  };
  const ctl = async (action: string) => { await run(action, () => api.post(`/agents/jobs/${sel}/control`, { action })); await job.reload(); await jobs.reload(); };
  const j = job.data; const res = j?.result;
  return (
    <Page title="Agent Workspace" sub="An orchestrator coordinates specialist agents; each specialist is a separate model call.">
      <div className="grid g2">
        <Card title="New job">
          <textarea rows={4} value={task} onChange={(e) => setTask(e.target.value)} placeholder="Describe the task for the agent team…" aria-label="Task" maxLength={12000} />
          <fieldset style={{ border: 0, padding: 0, margin: ".5rem 0" }}><legend className="small muted">Which specialists?</legend>
            <label className="row"><input type="radio" checked={mode === "all"} onChange={() => setMode("all")} /> All 12 agents</label>
            <label className="row"><input type="radio" checked={mode === "auto"} onChange={() => setMode("auto")} /> Let the orchestrator choose (model-routed; falls back to all and says so)</label>
            <label className="row"><input type="radio" checked={mode === "choose"} onChange={() => setMode("choose")} /> Choose roles</label>
          </fieldset>
          {mode === "choose" && (roles.data ? <div className="row">{roles.data.roles.filter((r: any) => r.role !== "orchestrator").map((r: any) => (
            <label key={r.role} className="badge" title={`${r.fit}: ${r.agent_ids.join(", ")}`}><input type="checkbox" checked={picked.includes(r.role)} onChange={(e) => setPicked(e.target.checked ? [...picked, r.role] : picked.filter((x) => x !== r.role))} /> {r.name}</label>))}</div> : <Loading />)}
          {mode === "choose" && <p className="small muted">Selected roles map onto the persisted agent IDs; their dependencies run too, and the orchestrator always synthesises the answer.</p>}
          <Btn kind="primary" onClick={start} busy={busy === "start"} disabled={!task.trim() || (mode === "choose" && !picked.length)}>Start job</Btn>
        </Card>
        <Card title="Jobs" actions={<Btn kind="sm" onClick={jobs.reload}>Refresh</Btn>}>
          {jobs.loading && !jobs.data ? <Loading /> : jobs.error ? <ErrorBox error={jobs.error} retry={jobs.reload} /> : !list.length ? <Empty>No jobs yet.</Empty> :
            list.slice(0, 15).map((x) => <div key={x.id} className="convitem" role="button" tabIndex={0} onClick={() => setSel(x.id)} onKeyDown={(e) => e.key === "Enter" && setSel(x.id)} style={sel === x.id ? { background: "var(--panel2)" } : undefined}><span className="grow">{String(x.task).slice(0, 70)}</span><Badge kind={statusKind(x.status)}>{x.status}</Badge></div>)}
        </Card>
      </div>
      {sel && <Card title={`Job #${sel}`} actions={<>
        {j && ["running"].includes(j.status) && <Btn kind="sm" onClick={() => ctl("pause")}>Pause</Btn>}{j?.status === "paused" && <Btn kind="sm" onClick={() => ctl("resume")}>Resume</Btn>}
        {j && ["queued", "running", "paused", "retrying"].includes(j.status) && <Btn kind="smdanger" onClick={() => ctl("cancel")}>Cancel</Btn>}{j && ["failed", "cancelled"].includes(j.status) && <Btn kind="sm" onClick={() => ctl("retry")}>Retry</Btn>}</>}>
        {job.loading && !j ? <Loading /> : job.error ? <ErrorBox error={job.error} /> : j && <>
          <div className="row"><Badge kind={statusKind(j.status)}>{j.status}</Badge>{j.current_agent && <span className="small muted">working: {j.current_agent}</span>}<div className="grow"><Progress value={j.progress || 0} /></div></div>
          <ErrorBox error={j.error || ""} />
          {res && <>
            {res.agents?.some((a: any) => a.provider === "builtin") && <Note>Some outputs came from the built-in rule engine because no language model answered. They are placeholders, not model analysis.</Note>}
            <h3>Answer</h3><Md text={res.answer || ""} />
            <p className="small">Structural verification: {res.verification?.passed ? <Badge kind="ok">passed</Badge> : <Badge kind="bad">failed</Badge>} <span className="muted">(checks that every selected specialist returned non-empty output — not a fact check)</span></p>
            <h3>Specialist outputs</h3>
            {res.agents?.map((a: any) => <details key={a.agent_id}><summary><b>{a.agent_name}</b> <span className="muted small">{a.provider}{a.model ? " · " + a.model : ""}</span></summary><Md text={a.output} /></details>)}</>}
          <details><summary>Event log ({events.data?.events?.length || 0})</summary>
            <div className="tablewrap"><table><tbody>{(events.data?.events || []).map((e: any) => <tr key={e.id}><td className="small">{e.created}</td><td>{e.agent_id}</td><td>{e.kind}</td><td className="small mono">{String(e.payload).slice(0, 160)}</td></tr>)}</tbody></table></div></details>
        </>}
      </Card>}
    </Page>
  );
}
