import { useState } from "react";
import { api, errMsg } from "../api";
import { Badge, Btn, Card, Empty, ErrorBox, Field, Loading, Note, Page, Progress, statusKind, useAction, useAsync, usePoll, useUI } from "../ui";

export function Tasks() {
  const { confirm } = useUI(); const { busy, run } = useAction(); const kinds = useAsync(() => api.get("/background/kinds"), []); const list = useAsync(() => api.get("/background"), []); const over = useAsync(() => api.get("/background/overview"), []); const st = useAsync(() => api.get("/background/status"), []);
  const [kind, setKind] = useState(""); const [params, setParams] = useState("{}"); const [interval, setInterval_] = useState(""); const [err, setErr] = useState(""); const [sel, setSel] = useState<number | null>(null);
  const tasks: any[] = list.data?.tasks || []; const active = tasks.some((t) => ["queued", "running", "pausing", "cancelling"].includes(t.status));
  usePoll(() => { void list.reload(); void over.reload(); }, 2000, active); const detail = useAsync(() => (sel ? Promise.all([api.get(`/background/${sel}`), api.get(`/background/${sel}/logs`)]) : Promise.resolve(null)), [sel, list.data]);
  const kd = kinds.data?.kinds?.find((k: any) => k.kind === kind);
  const create = async () => { setErr(""); let p: any; try { p = JSON.parse(params || "{}"); } catch { setErr("Parameters must be valid JSON."); return; } try { const t = await api.post("/background", { kind, params: p, interval_s: interval ? Number(interval) : undefined }); setSel(t.id); await list.reload(); } catch (e) { setErr(errMsg(e)); } };
  const act = async (id: number, a: string) => { await run(a + id, () => api.post(`/background/${id}/${a}`)); await list.reload(); await detail.reload(); };
  const del = async (id: number) => { if (!(await confirm({ title: "Delete task record?", confirmLabel: "Delete", danger: true }))) return; await run("del", () => api.del(`/background/${id}`)); if (sel === id) setSel(null); await list.reload(); };
  const d = detail.data;
  return (
    <Page title="Background Tasks" sub="Persistent jobs with leases: they survive restarts and are re-queued if their worker dies.">
      {st.data && <Note>Execution is <b>at-least-once</b>: after a crash a task resumes from its last checkpoint (≤ {st.data.lease_seconds}s lease). Pause and cancel are cooperative and take effect at the next checkpoint; only some task types can pause. This is not a distributed scheduler.</Note>}
      <div className="grid g2">
        <Card title="Start a task">
          <Field label="Task type"><select value={kind} onChange={(e) => { setKind(e.target.value); setParams(JSON.stringify(Object.fromEntries(Object.keys(kinds.data?.kinds?.find((k: any) => k.kind === e.target.value)?.params || {}).map((k) => [k, ""])), null, 1)); }} aria-label="Task type"><option value="">Choose…</option>{(kinds.data?.kinds || []).map((k: any) => <option key={k.kind} value={k.kind}>{k.title}{k.admin_only ? " (admin)" : ""}</option>)}</select></Field>
          {kd && <p className="small muted">{kd.pausable ? "Pausable. " : "Not pausable. "}{kd.schedulable ? "Can be scheduled." : ""}</p>}
          <Field label="Parameters (JSON)"><textarea className="editor" rows={4} value={params} onChange={(e) => setParams(e.target.value)} /></Field>
          {kd?.schedulable && <Field label="Repeat every N seconds (optional, 60 – 2 592 000)"><input type="number" min={60} value={interval} onChange={(e) => setInterval_(e.target.value)} /></Field>}
          <Btn kind="primary" onClick={() => run("create", create)} busy={busy === "create"} disabled={!kind}>{interval ? "Schedule" : "Start"}</Btn><ErrorBox error={err} />
        </Card>
        <Card title="Everything long-running" actions={<Btn kind="sm" onClick={over.reload}>Refresh</Btn>}>
          {over.loading && !over.data ? <Loading /> : !over.data?.items?.length ? <Empty>Nothing yet.</Empty> : over.data.items.slice(0, 12).map((t: any) => <div key={t.source + t.id} className="row small" style={{ marginBottom: ".3rem" }}><Badge>{t.source}</Badge><span className="grow">{t.title}</span><Badge kind={statusKind(t.status)}>{t.status}</Badge></div>)}
          <p className="small muted">Agent jobs and research are controlled on their own pages.</p>
        </Card>
      </div>
      <Card title="Tasks" actions={<Btn kind="sm" onClick={list.reload}>Refresh</Btn>}>
        {list.loading && !list.data ? <Loading /> : list.error ? <ErrorBox error={list.error} retry={list.reload} /> : !tasks.length ? <Empty>No tasks yet.</Empty> :
          <div className="tablewrap"><table><thead><tr><th>#</th><th>Task</th><th>Status</th><th>Progress</th><th /></tr></thead><tbody>{tasks.map((t) => <tr key={t.id}><td>{t.id}</td><td><a href="#/tasks" onClick={(e) => { e.preventDefault(); setSel(t.id); }}>{t.title}</a>{t.scheduled && <Badge kind="warn">every {t.interval_s}s</Badge>}<div className="small muted">attempt {t.attempt}/{t.max_attempts}</div></td><td><Badge kind={statusKind(t.status)}>{t.status}</Badge></td><td style={{ minWidth: 100 }}><Progress value={t.progress} /></td>
            <td><div className="row">{t.pausable && ["queued", "running", "scheduled"].includes(t.status) && <Btn kind="sm" onClick={() => act(t.id, "pause")}>Pause</Btn>}{t.status === "paused" && <Btn kind="sm" onClick={() => act(t.id, "resume")}>Resume</Btn>}{["queued", "running", "paused", "scheduled", "pausing"].includes(t.status) && <Btn kind="smdanger" onClick={() => act(t.id, "cancel")}>Cancel</Btn>}{["failed", "cancelled"].includes(t.status) && <Btn kind="sm" onClick={() => act(t.id, "retry")}>Retry</Btn>}{["completed", "failed", "cancelled", "scheduled", "paused"].includes(t.status) && <Btn kind="sm" onClick={() => del(t.id)}>Delete</Btn>}</div></td></tr>)}</tbody></table></div>}
      </Card>
      {sel && <Card title={`Task #${sel}`}>{detail.loading && !d ? <Loading /> : detail.error ? <ErrorBox error={detail.error} /> : d && <>
        <ErrorBox error={d[0].error || ""} />{d[0].result && <><h3>Result</h3><pre>{JSON.stringify(d[0].result, null, 2)}</pre></>}{d[0].checkpoint && <p className="small muted">Checkpoint: <code>{JSON.stringify(d[0].checkpoint)}</code></p>}
        <h3>Logs</h3><div className="tablewrap"><table><tbody>{d[1].logs.map((l: any, i: number) => <tr key={i}><td className="small">{l.created}</td><td><Badge kind={l.level === "error" ? "bad" : l.level === "warning" ? "warn" : undefined}>{l.level}</Badge></td><td>{l.message}</td></tr>)}</tbody></table></div></>}</Card>}
    </Page>
  );
}
