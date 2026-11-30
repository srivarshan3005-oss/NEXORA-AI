import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeHighlight from "rehype-highlight";
import { errMsg } from "./api";

// ---------- hooks ----------
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null); const [error, setError] = useState(""); const [loading, setLoading] = useState(true); const n = useRef(0);
  const fnRef = useRef(fn); fnRef.current = fn;      // reload() captured by an old click handler must still fetch with the CURRENT inputs (e.g. the current search text)
  const load = useCallback(async () => {
    const my = ++n.current; setLoading(true); setError("");
    try { const d = await fnRef.current(); if (my === n.current) setData(d); } catch (e) { if (my === n.current) setError(errMsg(e)); } finally { if (my === n.current) setLoading(false); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => { void load(); }, [load]);
  return { data, error, loading, reload: load, setData };
}
export function usePoll(fn: () => void, ms: number, active = true) {
  const f = useRef(fn); f.current = fn;
  useEffect(() => { if (!active) return; const id = setInterval(() => f.current(), ms); return () => clearInterval(id); }, [ms, active]);
}

// ---------- toasts / confirm ----------
type Toast = { id: number; text: string; bad?: boolean };
const ToastCtx = createContext<{ toast: (t: string, bad?: boolean) => void; confirm: (o: ConfirmOpts) => Promise<boolean> }>({ toast: () => {}, confirm: async () => false });
export type ConfirmOpts = { title: string; body?: ReactNode; confirmLabel?: string; danger?: boolean; typed?: string };
export const useUI = () => useContext(ToastCtx);
export function UIProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]); const [dlg, setDlg] = useState<{ o: ConfirmOpts; res: (b: boolean) => void } | null>(null); const [typed, setTyped] = useState("");
  const toast = useCallback((text: string, bad?: boolean) => { const id = Date.now() + Math.random(); setToasts((t) => [...t, { id, text, bad }]); setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), bad ? 7000 : 3500); }, []);
  const confirm = useCallback((o: ConfirmOpts) => new Promise<boolean>((res) => { setTyped(""); setDlg({ o, res }); }), []);
  const close = (b: boolean) => { dlg?.res(b); setDlg(null); };
  return (
    <ToastCtx.Provider value={{ toast, confirm }}>
      {children}
      <div className="toasts" role="status" aria-live="polite">{toasts.map((t) => <div key={t.id} className={"toast" + (t.bad ? " bad" : "")}>{t.text}</div>)}</div>
      {dlg && (
        <div className="modal-bg" role="dialog" aria-modal="true" aria-label={dlg.o.title} onKeyDown={(e) => e.key === "Escape" && close(false)}>
          <div className="modal">
            <h2>{dlg.o.title}</h2>{dlg.o.body}
            {dlg.o.typed && <label className="col small">Type <b className="mono">{dlg.o.typed}</b> to confirm<input autoFocus value={typed} onChange={(e) => setTyped(e.target.value)} aria-label="confirmation text" /></label>}
            <div className="row" style={{ marginTop: ".8rem", justifyContent: "flex-end" }}>
              <button className="btn" onClick={() => close(false)}>Cancel</button>
              <button className={"btn " + (dlg.o.danger ? "danger" : "primary")} disabled={!!dlg.o.typed && typed !== dlg.o.typed} onClick={() => close(true)}>{dlg.o.confirmLabel || "Confirm"}</button>
            </div>
          </div>
        </div>
      )}
    </ToastCtx.Provider>
  );
}

// ---------- primitives ----------
export function Page({ title, actions, children, sub }: { title: string; actions?: ReactNode; children: ReactNode; sub?: string }) {
  return <div><div className="page-head"><div><h1>{title}</h1>{sub && <div className="muted small">{sub}</div>}</div><div className="row">{actions}</div></div>{children}</div>;
}
export const Card = ({ title, children, actions }: { title?: string; children: ReactNode; actions?: ReactNode }) => (
  <section className="card">{(title || actions) && <div className="row" style={{ justifyContent: "space-between", marginBottom: ".4rem" }}><h2 style={{ margin: 0 }}>{title}</h2><div className="row">{actions}</div></div>}{children}</section>
);
export const Spinner = ({ label = "Loading" }: { label?: string }) => <span role="status" aria-label={label}><span className="spinner" /></span>;
export const Loading = ({ label = "Loading…" }: { label?: string }) => <div className="empty"><Spinner label={label} /> <span>{label}</span></div>;
export const Empty = ({ children }: { children: ReactNode }) => <div className="empty">{children}</div>;
export const ErrorBox = ({ error, retry }: { error: string; retry?: () => void }) => error ? <div className="err" role="alert">{error}{retry && <> <button className="btn sm" onClick={retry}>Retry</button></>}</div> : null;
export const Note = ({ children }: { children: ReactNode }) => <div className="note">{children}</div>;
export const Ok = ({ children }: { children: ReactNode }) => <div className="okmsg" role="status">{children}</div>;
export const Badge = ({ children, kind }: { children: ReactNode; kind?: "ok" | "bad" | "warn" }) => <span className={"badge" + (kind ? " " + kind : "")}>{children}</span>;
export const Progress = ({ value }: { value: number }) => <div className="progress" role="progressbar" aria-valuenow={Math.round(value)} aria-valuemin={0} aria-valuemax={100}><i style={{ width: Math.max(0, Math.min(100, value)) + "%" }} /></div>;
export function statusKind(s: string): "ok" | "bad" | "warn" | undefined {
  if (["completed", "ok", "done", "completed_with_limits"].includes(s)) return "ok";
  if (["failed", "error", "cancelled"].includes(s)) return "bad";
  if (["running", "queued", "paused", "pausing", "cancelling", "retrying", "partial", "ocr_unavailable", "empty", "scheduled"].includes(s)) return "warn";
  return undefined;
}
export function Tabs({ tabs, value, onChange }: { tabs: [string, string][]; value: string; onChange: (v: string) => void }) {
  return <div className="tabs" role="tablist">{tabs.map(([k, l]) => <button key={k} role="tab" aria-selected={value === k} className="tab" onClick={() => onChange(k)}>{l}</button>)}</div>;
}
export const Field = ({ label, children }: { label: string; children: ReactNode }) => <label className="col small"><span className="muted">{label}</span>{children}</label>;
export function Btn({ onClick, children, kind, disabled, busy, title, type = "button" }: { onClick?: () => void | Promise<void>; children: ReactNode; kind?: "primary" | "danger" | "sm" | "smdanger"; disabled?: boolean; busy?: boolean; title?: string; type?: "button" | "submit" }) {
  const cls = "btn " + (kind === "smdanger" ? "sm danger" : kind || "");
  return <button type={type} className={cls} onClick={onClick} disabled={disabled || busy} title={title} aria-busy={busy}>{busy ? <Spinner /> : null} {children}</button>;
}
// Runs an async action with a busy flag + error toast.
export function useAction() {
  const { toast } = useUI(); const [busy, setBusy] = useState("");
  const run = useCallback(async <T,>(key: string, fn: () => Promise<T>, ok?: string): Promise<T | undefined> => {
    setBusy(key);
    try { const r = await fn(); if (ok) toast(ok); return r; } catch (e) { toast(errMsg(e), true); return undefined; } finally { setBusy(""); }
  }, [toast]);
  return { busy, run };
}

export function Md({ text }: { text: string }) {
  return <div className="md"><ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[[rehypeHighlight, { detect: true, ignoreMissing: true }]]}
    components={{ a: ({ href, children }) => <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>, pre: ({ children }) => <CodeBlock>{children}</CodeBlock> }}>{text}</ReactMarkdown></div>;
}
function nodeText(n: ReactNode): string { if (n == null || typeof n === "boolean") return ""; if (typeof n === "string" || typeof n === "number") return String(n); if (Array.isArray(n)) return n.map(nodeText).join(""); if (typeof n === "object" && "props" in n) return nodeText((n as { props: { children?: ReactNode } }).props.children); return ""; }
export function CodeBlock({ children }: { children: ReactNode }) {
  const { toast } = useUI();
  const copy = async () => { try { await navigator.clipboard.writeText(nodeText(children)); toast("Code copied"); } catch { toast("Copy is not available in this browser", true); } };
  return <div style={{ position: "relative" }}><button className="btn sm" style={{ position: "absolute", right: 6, top: 6 }} onClick={copy} aria-label="Copy code">Copy</button><pre>{children}</pre></div>;
}
export const DiffView = ({ diff }: { diff: string }) => <pre className="diff">{diff.split("\n").map((l, i) => <div key={i} className={l.startsWith("+") && !l.startsWith("+++") ? "a" : l.startsWith("-") && !l.startsWith("---") ? "d" : ""}>{l || " "}</div>)}</pre>;
export function DataTable({ headers, rows }: { headers: string[]; rows: unknown[][] }) {
  return <div className="tablewrap"><table><thead><tr>{headers.map((h) => <th key={h}>{h}</th>)}</tr></thead><tbody>{rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j}>{v === null || v === undefined ? <span className="muted">∅</span> : String(v)}</td>)}</tr>)}</tbody></table></div>;
}
export const bytes = (n?: number | null) => (n == null ? "—" : n < 1024 ? n + " B" : n < 1048576 ? (n / 1024).toFixed(1) + " KB" : (n / 1048576).toFixed(1) + " MB");
export const fmtNum = (v: unknown) => (typeof v === "number" ? (Number.isInteger(v) ? String(v) : v.toPrecision(5).replace(/\.?0+$/, "")) : v === undefined || v === null ? "—" : String(v));
