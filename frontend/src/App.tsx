import { Suspense, lazy, useCallback, useEffect, useState, type ComponentType } from "react";
import { api, clearToken, errMsg, getToken, setToken } from "./api";
import { MeCtx, type Me } from "./session";
import { Btn, ErrorBox, Field, Loading, UIProvider } from "./ui";
const page = (load: () => Promise<Record<string, ComponentType>>, name: string) => lazy(() => load().then((m) => ({ default: m[name] })));
const Dashboard = page(() => import("./pages/Dashboard"), "Dashboard"), Chat = page(() => import("./pages/Chat"), "Chat"), Agents = page(() => import("./pages/Agents"), "Agents"), Research = page(() => import("./pages/Research"), "Research");
const Documents = page(() => import("./pages/Documents"), "Documents"), Coding = page(() => import("./pages/Coding"), "Coding"), Websites = page(() => import("./pages/Websites"), "Websites"), DataIntel = page(() => import("./pages/Data"), "DataIntel");
const Memory = page(() => import("./pages/Memory"), "Memory"), Tasks = page(() => import("./pages/Tasks"), "Tasks"), Tools = page(() => import("./pages/Tools"), "Tools"), Providers = page(() => import("./pages/Providers"), "Providers");
const Database = page(() => import("./pages/Database"), "Database"), Backups = page(() => import("./pages/Backups"), "Backups"), Account = page(() => import("./pages/Account"), "Account");

export const PAGES: [string, string, ComponentType][] = [
  ["dashboard", "Dashboard", Dashboard], ["chat", "Chat", Chat], ["agents", "Agent Workspace", Agents], ["research", "Research", Research], ["documents", "Document Studio", Documents],
  ["coding", "Coding Studio", Coding], ["websites", "Website Builder", Websites], ["data", "Data Intelligence", DataIntel], ["memory", "Memory", Memory], ["tasks", "Background Tasks", Tasks],
  ["tools", "Tools Registry", Tools], ["providers", "Provider Settings", Providers], ["database", "Database Management", Database], ["backups", "Backup and Restore", Backups], ["account", "Account Settings", Account],
];
const pageFromHash = () => { const k = window.location.hash.replace(/^#\/?/, "").split("/")[0]; return PAGES.some((p) => p[0] === k) ? k : "dashboard"; };

function applyTheme(t: string) {
  const dark = t === "dark" || (t === "system" && window.matchMedia?.("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}
function useTheme(): [string, (t: string) => void] {
  const [t, setT] = useState(() => { try { return localStorage.getItem("nexora_theme") || "system"; } catch { return "system"; } });
  useEffect(() => { applyTheme(t); }, [t]);
  useEffect(() => { const m = window.matchMedia?.("(prefers-color-scheme: dark)"); const h = () => t === "system" && applyTheme("system"); m?.addEventListener?.("change", h); return () => m?.removeEventListener?.("change", h); }, [t]);
  return [t, (v) => { try { localStorage.setItem("nexora_theme", v); } catch { /* ignore */ } setT(v); }];
}

function AuthScreen({ onAuth }: { onAuth: (m: Me) => void }) {
  const [mode, setMode] = useState<"login" | "register">("login"); const [u, setU] = useState(""); const [p, setP] = useState(""); const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr("");
    try { const r = await api.post<{ token: string }>("/auth/" + mode, { username: u, password: p }); setToken(r.token); onAuth(await api.get<Me>("/auth/me")); } catch (x) { setErr(errMsg(x)); } finally { setBusy(false); }
  };
  return (
    <main className="auth"><div className="card">
      <h1>NEXORA AI</h1><p className="muted">Local-first AI workspace. {mode === "login" ? "Sign in to continue." : "The first account created becomes the administrator."}</p>
      <form className="col" onSubmit={submit}>
        <Field label="Username"><input value={u} onChange={(e) => setU(e.target.value)} autoComplete="username" required minLength={3} maxLength={40} /></Field>
        <Field label={mode === "register" ? "Password (min. 8 characters)" : "Password"}><input type="password" value={p} onChange={(e) => setP(e.target.value)} autoComplete={mode === "login" ? "current-password" : "new-password"} required minLength={8} /></Field>
        <ErrorBox error={err} />
        <Btn kind="primary" type="submit" busy={busy}>{mode === "login" ? "Sign in" : "Create account"}</Btn>
        <button type="button" className="btn sm" onClick={() => { setMode(mode === "login" ? "register" : "login"); setErr(""); }}>{mode === "login" ? "Need an account? Register" : "Have an account? Sign in"}</button>
      </form>
    </div></main>
  );
}

// Hosted deployments (Render Free): say plainly that files on the server disk do not survive restarts. Renders nothing on a normal local install.
function DeploymentNotice() {
  const [note, setNote] = useState(""); const [hidden, setHidden] = useState(false);
  useEffect(() => { api.get<{ ephemeral_storage?: boolean; ephemeral_note?: string }>("/deployment").then((d) => setNote(d.ephemeral_storage ? d.ephemeral_note || "" : "")).catch(() => setNote("")); }, []);
  if (!note || hidden) return null;
  return <div className="note" role="note" style={{ margin: "8px 16px" }}><b>Temporary file storage.</b> {note} <button className="btn sm" onClick={() => setHidden(true)}>Hide</button></div>;
}

export function App() {
  const [theme, setTheme] = useTheme(); const [me, setMe] = useState<Me | null>(null); const [booting, setBooting] = useState(!!getToken()); const [page, setPage] = useState(pageFromHash()); const [open, setOpen] = useState(false);
  useEffect(() => { if (!getToken()) return; api.get<Me>("/auth/me").then(setMe).catch(() => clearToken()).finally(() => setBooting(false)); }, []);
  useEffect(() => { const h = () => { setPage(pageFromHash()); setOpen(false); }; window.addEventListener("hashchange", h); return () => window.removeEventListener("hashchange", h); }, []);
  useEffect(() => { const h = () => setMe(null); window.addEventListener("nexora:unauth", h); return () => window.removeEventListener("nexora:unauth", h); }, []);
  const logout = useCallback(async () => { try { await api.post("/auth/logout"); } catch { /* token may already be invalid */ } clearToken(); setMe(null); }, []);
  const Current = PAGES.find((p) => p[0] === page)![2]; const title = PAGES.find((p) => p[0] === page)![1];
  return (
    <UIProvider>
      {booting ? <Loading label="Starting…" /> : !me ? <AuthScreen onAuth={setMe} /> : (
        <MeCtx.Provider value={{ me, logout, theme, setTheme }}>
          <div className="app">
            <aside className={"side" + (open ? " open" : "")} aria-label="Sidebar">
              <div className="brand">NEXORA AI</div>
              <nav className="nav" aria-label="Main navigation">{PAGES.map(([k, l]) => <a key={k} href={"#/" + k} className={page === k ? "active" : ""} aria-current={page === k ? "page" : undefined}>{l}</a>)}</nav>
              <div className="side-foot"><span>Signed in as <b>{me.username}</b>{me.role === "admin" && " (admin)"}</span><Btn kind="sm" onClick={logout}>Sign out</Btn></div>
            </aside>
            <div className="main">
              <header className="topbar"><button className="btn" onClick={() => setOpen(!open)} aria-label="Toggle navigation" aria-expanded={open}>☰</button><b>{title}</b></header>
              <DeploymentNotice /><div className="content" id="content" key={page}><Suspense fallback={<Loading />}><Current /></Suspense></div>
            </div>
          </div>
        </MeCtx.Provider>
      )}
    </UIProvider>
  );
}
