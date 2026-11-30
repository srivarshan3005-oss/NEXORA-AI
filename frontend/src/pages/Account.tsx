import { useState } from "react";
import { api, download, errMsg } from "../api";
import { Badge, Btn, Card, Empty, ErrorBox, Field, Loading, Ok, Page, useAction, useAsync, useUI } from "../ui";
import { useMe } from "../session";

export function Account() {
  const { me, logout, theme, setTheme } = useMe(); const { toast, confirm } = useUI(); const { busy, run } = useAction(); const sess = useAsync(() => api.get("/auth/sessions"), []); const audit = useAsync(() => api.get("/audit"), []);
  const [cur, setCur] = useState(""); const [nw, setNw] = useState(""); const [nw2, setNw2] = useState(""); const [msg, setMsg] = useState(""); const [err, setErr] = useState("");
  const change = async (e: React.FormEvent) => { e.preventDefault(); setErr(""); setMsg(""); if (nw !== nw2) { setErr("The new passwords do not match."); return; } try { await api.put("/auth/password", { current_password: cur, new_password: nw }); setMsg("Password changed. Other devices were signed out."); setCur(""); setNw(""); setNw2(""); await sess.reload(); } catch (x) { setErr(errMsg(x)); } };
  const revoke = async (id: string) => { await run("r", () => api.del(`/auth/sessions/${id}`), "Session revoked"); await sess.reload(); };
  const all = async () => { if (await confirm({ title: "Sign out everywhere?", body: <p>Includes this device.</p>, confirmLabel: "Sign out all" })) { await api.post("/auth/logout-all"); await logout(); } };
  const entries: any[] = Array.isArray(audit.data) ? audit.data : audit.data?.entries || [];
  return (
    <Page title="Account Settings" sub={`${me.username} · ${me.role}`}>
      <div className="grid g2">
        <Card title="Appearance"><Field label="Theme"><select value={theme} onChange={(e) => setTheme(e.target.value)} aria-label="Theme"><option value="system">Follow system</option><option value="light">Light</option><option value="dark">Dark</option></select></Field></Card>
        <Card title="Change password"><form className="col" onSubmit={change}>
          <Field label="Current password"><input type="password" value={cur} onChange={(e) => setCur(e.target.value)} autoComplete="current-password" required /></Field>
          <Field label="New password (min. 8 characters)"><input type="password" value={nw} onChange={(e) => setNw(e.target.value)} autoComplete="new-password" required minLength={8} /></Field>
          <Field label="Repeat new password"><input type="password" value={nw2} onChange={(e) => setNw2(e.target.value)} autoComplete="new-password" required minLength={8} /></Field>
          <ErrorBox error={err} />{msg && <Ok>{msg}</Ok>}<Btn kind="primary" type="submit">Change password</Btn></form></Card>
      </div>
      <Card title="Active sessions" actions={<Btn kind="smdanger" onClick={all}>Sign out everywhere</Btn>}>
        {sess.loading && !sess.data ? <Loading /> : sess.error ? <ErrorBox error={sess.error} retry={sess.reload} /> : <div className="tablewrap"><table><thead><tr><th>Started</th><th>Last used</th><th>Address</th><th>Device</th><th /></tr></thead><tbody>{sess.data.sessions.map((s: any) => <tr key={s.id}><td className="small">{s.created}</td><td className="small">{s.last_used}</td><td>{s.ip}</td><td className="small">{(s.agent || "").slice(0, 60)}</td><td>{s.current ? <Badge kind="ok">this device</Badge> : <Btn kind="smdanger" onClick={() => revoke(s.id)} busy={busy === "r"}>Revoke</Btn>}</td></tr>)}</tbody></table></div>}
      </Card>
      <Card title="Your data"><p className="small muted">Download a ZIP with everything that belongs to you.</p><Btn onClick={() => download("/account/export", "nexora-my-data.zip").catch((e) => toast(errMsg(e), true))}>Export my data</Btn></Card>
      <Card title="Recent account activity (audit log)" actions={<Btn kind="sm" onClick={audit.reload}>Refresh</Btn>}>{audit.loading && !audit.data ? <Loading /> : audit.error ? <ErrorBox error={audit.error} /> : !entries.length ? <Empty>No activity yet.</Empty> : <div className="tablewrap"><table><tbody>{entries.slice(0, 40).map((a: any, i: number) => <tr key={a.id ?? i}><td className="small">{a.created}</td><td>{a.action}</td><td className="small">{a.detail}</td></tr>)}</tbody></table></div>}</Card>
    </Page>
  );
}
