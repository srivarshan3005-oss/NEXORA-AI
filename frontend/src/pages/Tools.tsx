import { useState } from "react";
import { api, errMsg } from "../api";
import { Badge, Btn, Card, DataTable, Empty, ErrorBox, Loading, Note, Page, Tabs, statusKind, useAction, useAsync, useUI } from "../ui";
import { useMe } from "../session";

function example(schema: any): string {
  const props = schema?.properties || {}; const o: Record<string, unknown> = {};
  for (const [k, v] of Object.entries<any>(props)) { if (!(schema.required || []).includes(k)) continue; o[k] = v.type === "integer" ? 1 : v.type === "boolean" ? false : v.type === "array" ? [] : v.type === "object" ? {} : v.enum ? v.enum[0] : ""; }
  return JSON.stringify(o, null, 1);
}
export function Tools() {
  const { me } = useMe(); const { toast } = useUI(); const { run } = useAction(); const [tab, setTab] = useState("tools"); const tools = useAsync<any[]>(() => api.get("/tools"), []); const audit = useAsync(() => api.get("/tools/audit?limit=100" + (me.role === "admin" ? "&all=true" : "")), []);
  const [sel, setSel] = useState<any>(null); const [args, setArgs] = useState("{}"); const [approved, setApproved] = useState(false); const [out, setOut] = useState<any>(null); const [err, setErr] = useState(""); const [wait, setWait] = useState(false);
  const pick = (t: any) => { setSel(t); setArgs(example(t.input_schema)); setApproved(false); setOut(null); setErr(""); };
  const exec = async () => { setErr(""); setOut(null); let a: any; try { a = JSON.parse(args || "{}"); } catch { setErr("Arguments must be valid JSON."); return; } setWait(true); try { setOut(await api.post(`/tools/${sel.name}/execute`, { arguments: a, approved })); } catch (e) { setErr(errMsg(e)); } finally { setWait(false); await audit.reload(); } };
  const toggle = async (t: any, kind: "permission" | "policy") => { await run("t", () => api.put(`/tools/${t.name}/${kind}`, { enabled: kind === "permission" ? !t.user_enabled : !t.globally_enabled }), "Updated"); await tools.reload(); };
  const list = tools.data || [];
  return (
    <Page title="Tools Registry" sub="Typed tools with permissions, approvals, timeouts and an audit log.">
      <Tabs value={tab} onChange={setTab} tabs={[["tools", `Tools (${list.length})`], ["audit", "Audit log"]]} />
      {tab === "tools" && <div className="grid g2" style={{ gridTemplateColumns: "minmax(0,1.2fr) minmax(0,1fr)" }}>
        <Card>{tools.loading && !tools.data ? <Loading /> : tools.error ? <ErrorBox error={tools.error} retry={tools.reload} /> : !list.length ? <Empty>No tools.</Empty> :
          <div className="tablewrap"><table><thead><tr><th>Tool</th><th>Permission</th><th>Enabled</th></tr></thead><tbody>{list.map((t) => <tr key={t.name} style={sel?.name === t.name ? { background: "var(--panel2)" } : undefined}>
            <td><a href="#/tools" onClick={(e) => { e.preventDefault(); pick(t); }}>{t.name}</a><div className="small muted">{t.description}</div></td>
            <td><Badge kind={t.permission === "execute" || t.permission === "network" ? "warn" : undefined}>{t.permission}</Badge>{t.approval_required && <Badge kind="warn">approval</Badge>}</td>
            <td><label className="row small"><input type="checkbox" checked={t.user_enabled} onChange={() => toggle(t, "permission")} aria-label={"Enable " + t.name + " for me"} /> me</label>{me.role === "admin" && <label className="row small"><input type="checkbox" checked={t.globally_enabled} onChange={() => toggle(t, "policy")} aria-label={"Enable " + t.name + " for everyone"} /> everyone</label>}</td></tr>)}</tbody></table></div>}</Card>
        <Card title={sel ? sel.name : "Run a tool"}>
          {!sel ? <Empty>Select a tool.</Empty> : <>
            <p className="small">{sel.description}</p><p className="small muted">Timeout {sel.timeout_s}s · {sel.rate_limit_per_min}/min</p>{!sel.enabled && <Note>This tool is disabled for you.</Note>}
            <details><summary className="small">Input schema</summary><pre className="small">{JSON.stringify(sel.input_schema.properties, null, 1)}</pre></details>
            <textarea className="editor" rows={6} value={args} onChange={(e) => setArgs(e.target.value)} aria-label="Arguments JSON" />
            {sel.approval_required && <label className="row"><input type="checkbox" checked={approved} onChange={(e) => setApproved(e.target.checked)} /> I approve this action</label>}
            <Btn kind="primary" onClick={exec} busy={wait} disabled={!sel.enabled || (sel.approval_required && !approved)}>Execute</Btn><ErrorBox error={err} />
            {out && <><p className="small"><Badge kind="ok">{out.status}</Badge> {out.duration_ms} ms{out.truncated && " · output truncated"}</p><pre>{typeof out.result === "string" ? out.result : JSON.stringify(out.result, null, 2)}</pre></>}</>}
        </Card></div>}
      {tab === "audit" && <Card title="Audit log" actions={<Btn kind="sm" onClick={audit.reload}>Refresh</Btn>}>{audit.loading && !audit.data ? <Loading /> : audit.error ? <ErrorBox error={audit.error} /> : !audit.data?.entries?.length ? <Empty>No tool calls recorded yet.</Empty> :
        <div className="tablewrap"><table><thead><tr><th>When</th>{me.role === "admin" && <th>User</th>}<th>Tool</th><th>Status</th><th>ms</th><th>Input (summarised)</th><th>Error</th></tr></thead><tbody>{audit.data.entries.map((e: any) => <tr key={e.id}><td className="small">{e.created}</td>{me.role === "admin" && <td>{e.user_id}</td>}<td>{e.tool}</td><td><Badge kind={statusKind(e.status === "completed" ? "ok" : e.status === "denied" || e.status === "timeout" ? "paused" : "failed")}>{e.status}</Badge></td><td>{e.duration_ms}</td><td className="small mono">{e.input_summary}</td><td className="small">{e.error}</td></tr>)}</tbody></table></div>}</Card>}
    </Page>
  );
}
