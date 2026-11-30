import { useEffect, useRef, useState } from "react";
import { ApiError, api, download, errMsg, stream } from "../api";
import { Btn, Card, Empty, ErrorBox, Loading, Md, Note, useAction, useAsync, useUI } from "../ui";

type Conv = { id: number; title: string; pinned: number; archived: number; project_id?: number | null; model?: string | null; snippet?: string };
type Msg = { id?: number; role: string; content: string; provider?: string; model?: string; attachments?: number[]; streaming?: boolean };

export function Chat() {
  const { toast, confirm } = useUI(); const { busy, run } = useAction();
  const [q, setQ] = useState(""); const [archived, setArchived] = useState(false); const [cur, setCurState] = useState<number | null>(null); const setCur = (id: number | null) => { curRef.current = id; setCurState(id); };
  const [msgs, setMsgs] = useState<Msg[]>([]); const [conv, setConv] = useState<Conv | null>(null); const [text, setText] = useState(""); const [err, setErr] = useState("");
  const [model, setModel] = useState(""); const [atts, setAtts] = useState<number[]>([]); const [ctxInfo, setCtxInfo] = useState<any>(null); const [sending, setSending] = useState(false);
  const abort = useRef<AbortController | null>(null); const openSeq = useRef(0); const inflight = useRef(0); const curRef = useRef<number | null>(null); const creating = useRef<Promise<unknown> | null>(null); const gone = useRef<Set<number>>(new Set()); /* ids deleted in this session are not reopened by late responses; SQLite recycles ids, so the mark is cleared when an id is created or chosen again */
   const end = useRef<HTMLDivElement>(null);
  const list = useAsync<Conv[]>(() => api.get("/conversations?archived=" + archived + (q ? "&q=" + encodeURIComponent(q) : "")), [archived, q]);
  const models = useAsync(() => api.get("/providers/models"), []); const projects = useAsync(() => api.get("/code/projects"), []); const docs = useAsync<any[]>(() => api.get("/documents"), []);
  useEffect(() => { end.current?.scrollIntoView?.({ block: "end" }); }, [msgs]);

  const open = async (id: number, keepContext = false) => {
    if (gone.current.has(id)) return;
    const my = ++openSeq.current; setCur(id); setErr(""); if (!keepContext) setCtxInfo(null);
    try { const c = await api.get(`/conversations/${id}`); if (my !== openSeq.current || inflight.current > 0) return; setConv(c);   // never replace optimistic/streaming state with an older server snapshot; the stream refreshes when it ends
       setMsgs(c.messages); setModel(c.model || ""); } catch (e) { if (my !== openSeq.current) return; if (e instanceof ApiError && e.status === 404) { setCur(null); setConv(null); setMsgs([]); } else setErr(errMsg(e)); }   // a slower, older load must never overwrite a newer one
  };
  const newChat = async () => { const p = run("new", () => api.post("/conversations", {})); creating.current = p; const c = await p; creating.current = null; if (c) { gone.current.delete(c.id); openSeq.current++; setCur(c.id); setConv(c); setMsgs([]); setModel(""); setErr(""); setCtxInfo(null); await list.reload(); } };
  const patch = async (b: object, ok?: string) => { if (!cur) return; await run("patch", () => api.patch(`/conversations/${cur}`, b), ok); await open(cur); await list.reload(); };   // the list refresh goes last: it starts after the change is committed, so it can never be overtaken by an older snapshot
  const rename = async () => { const t = window.prompt("Rename conversation", conv?.title || ""); if (t && t.trim()) await patch({ title: t.trim() }); };
  const del = async () => { if (!cur || !(await confirm({ title: "Delete this conversation?", body: <p>Messages are permanently removed.</p>, danger: true, confirmLabel: "Delete" }))) return; const id = cur; gone.current.add(id); abort.current?.abort(); openSeq.current++; await run("del", () => api.del(`/conversations/${id}`), "Conversation deleted"); setCur(null); setConv(null); setMsgs([]); await list.reload(); };

  const consume = async (convId: number, path: string, body: object, userMsg?: Msg) => {
    setSending(true); setErr(""); setCtxInfo(null); const ac = new AbortController(); abort.current = ac; inflight.current++;
    setMsgs((m) => [...(userMsg ? [...m, userMsg] : m), { role: "assistant", content: "", streaming: true }]);
    try {
      await stream(path, body, (e) => {
        if (e.type === "context") setCtxInfo(e);
        else if (e.type === "token") setMsgs((m) => { const i = m.map((x) => !!x.streaming).lastIndexOf(true); if (i < 0) return m; const c = m.slice(); c[i] = { ...c[i], content: c[i].content + e.t }; return c; });
        else if (e.type === "final" && e.id == null) { setMsgs((m) => m.filter((x) => !x.streaming)); if (e.status === "conversation_deleted") toast("This conversation was deleted while the reply was being generated; the reply was discarded."); }
        else if (e.type === "final") setMsgs((m) => { const i = m.map((x) => !!x.streaming).lastIndexOf(true); if (i < 0) return m; const c = m.slice(); c[i] = { id: e.id, role: "assistant", content: e.content, provider: e.provider, model: e.model }; return c; });
      }, ac.signal);
    } catch (e) { if ((e as Error).name !== "AbortError") setErr(errMsg(e)); }
    finally {
      inflight.current--; setSending(false); abort.current = null; const stopped = ac.signal.aborted;
      if (stopped && !gone.current.has(convId)) {
        // Stop: keep the partial text on screen (it must not vanish), then wait until the server has persisted it before replacing it with the stored message.
        setMsgs((m) => m.map((x) => (x.streaming ? { ...x, streaming: false, content: x.content || "(stopped before any text arrived)" } : x)));
        for (let i = 0; i < 15; i++) {
          try { const c = await api.get(`/conversations/${convId}`); const last = c.messages[c.messages.length - 1]; if (last && last.role === "assistant") break; } catch { break; }
          await new Promise((r) => setTimeout(r, 400));
        }
      }
      await open(convId, true); await list.reload();
    }
  };
  const send = async () => {
    const content = text.trim(); if (!content || sending) return; if (creating.current) await creating.current;      // New chat was just clicked: use that conversation instead of creating a second one
    let id: number;
    if (curRef.current) id = curRef.current; else { const c = await run("new", () => api.post("/conversations", {})); if (!c) return; id = c.id as number; gone.current.delete(id); openSeq.current++; setCur(id); }
    setText(""); const a = atts; setAtts([]);
    await consume(id, `/conversations/${id}/stream`, { content, model: model || undefined, attachments: a }, { role: "user", content, attachments: a });
  };
  const stop = () => { abort.current?.abort(); toast("Generation stopped; the partial answer was kept"); };
  const regenerate = async () => { const id = cur; if (!id || sending) return; setMsgs((m) => { const c = m.slice(); while (c.length && c[c.length - 1].role !== "user") c.pop(); return c; }); await consume(id, `/conversations/${id}/regenerate/stream`, { model: model || undefined }); };
  const copy = async (t: string) => { try { await navigator.clipboard.writeText(t); toast("Copied"); } catch { toast("Copy is not available in this browser", true); } };
  const upload = async (f: File) => { const d = await run("up", () => api.upload(`/documents?name=${encodeURIComponent(f.name)}`, f)); if (d) { setAtts((a) => [...a, d.id]); await docs.reload(); if (d.extract_status !== "ok") toast(`Attached, but extraction status is "${d.extract_status}"`, true); } };
  const exportAs = (fmt: string) => cur && download(`/conversations/${cur}/export?format=${fmt}`, `chat-${cur}.${fmt}`).catch((e) => toast(errMsg(e), true));

  const lastAssistant = msgs.length && msgs[msgs.length - 1].role === "assistant" && !msgs[msgs.length - 1].streaming;
  return (
    <div className="chat">
      <aside className="chat-list card" aria-label="Conversations">
        <div className="row"><Btn kind="primary" onClick={newChat} busy={busy === "new"}>New chat</Btn><label className="small row"><input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} /> Archived</label></div>
        <input placeholder="Search conversations…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search conversations" style={{ margin: ".5rem 0" }} />
        <div style={{ overflow: "auto", flex: 1 }}>
          {list.loading && !list.data ? <Loading /> : list.error ? <ErrorBox error={list.error} retry={list.reload} /> : !list.data?.length ? <Empty>{q ? "No matches." : "No conversations yet. Start one!"}</Empty> :
            list.data.map((c) => (
              <div key={c.id} className={"convitem" + (c.id === cur ? " on" : "")} role="button" tabIndex={0} onClick={() => { gone.current.delete(c.id); void open(c.id); }} onKeyDown={(e) => { if (e.key === "Enter") { gone.current.delete(c.id); void open(c.id); } }}>
                <span className="grow"><span>{c.pinned ? "📌 " : ""}{c.title}</span>{c.snippet && <div className="small muted">…{c.snippet}…</div>}</span>
              </div>))}
        </div>
      </aside>
      <section className="chat-main">
        <div className="card row" style={{ marginBottom: ".5rem" }}>
          <b className="grow">{conv?.title || "New conversation"}</b>
          <select value={model} onChange={(e) => { setModel(e.target.value); if (cur) void api.patch(`/conversations/${cur}`, { model: e.target.value }).catch((x) => toast(errMsg(x), true)); }} aria-label="Model">
            <option value="">Default model</option>{(models.data?.chat || []).map((m: string) => <option key={m} value={m}>{m}</option>)}
          </select>
          <select value={conv?.project_id || 0} disabled={!cur} onChange={(e) => patch({ project_id: Number(e.target.value) }, "Project context updated")} aria-label="Project context">
            <option value={0}>No project</option>{(projects.data?.projects || []).map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          {cur && <>
            <Btn kind="sm" onClick={rename}>Rename</Btn><Btn kind="sm" onClick={() => patch({ pinned: !conv?.pinned })}>{conv?.pinned ? "Unpin" : "Pin"}</Btn>
            <Btn kind="sm" onClick={() => patch({ archived: !conv?.archived }, conv?.archived ? "Unarchived" : "Archived")}>{conv?.archived ? "Unarchive" : "Archive"}</Btn>
            <select aria-label="Export" value="" onChange={(e) => { if (e.target.value) exportAs(e.target.value); }}><option value="">Export…</option><option value="md">Markdown</option><option value="json">JSON</option><option value="txt">Text</option></select>
            <Btn kind="smdanger" onClick={del}>Delete</Btn></>}
        </div>
        {models.data && !models.data.reachable && <Note>No local model is reachable ({models.data.error}). Replies come from the built-in rule engine, not a language model. Install Ollama and pull a model — see Provider Settings.</Note>}
        <div className="msgs" aria-live="polite" aria-label="Messages">
          {!msgs.length && !cur && <Empty>Ask anything. Attach documents to chat about them, or pick a project for context.</Empty>}
          {msgs.map((m, i) => (
            <div key={m.id ?? "t" + i} className={"msg " + m.role} data-message-id={m.id ?? ""}>
              {m.role === "assistant" ? (m.content ? <Md text={m.content} /> : <span className="muted">{m.streaming ? "Thinking…" : "(empty)"}</span>) : <div style={{ whiteSpace: "pre-wrap" }}>{m.content}</div>}
              {!!m.attachments?.length && <div className="small">📎 {m.attachments.map((a) => docs.data?.find((d) => d.id === a)?.name || "document " + a).join(", ")}</div>}
              {m.role === "assistant" && !m.streaming && <div className="row small muted" style={{ marginTop: ".3rem" }}>
                {m.provider && <span>{m.provider}{m.model ? " · " + m.model : ""}</span>}<button className="btn sm" onClick={() => copy(m.content)}>Copy</button>
                {i === msgs.length - 1 && <button className="btn sm" onClick={regenerate} disabled={sending}>Regenerate</button>}</div>}
            </div>))}
          <div ref={end} />
        </div>
        {ctxInfo && (ctxInfo.memories > 0 || ctxInfo.attachments?.length > 0 || ctxInfo.project) && <div className="small muted">Context used: {ctxInfo.project && `project “${ctxInfo.project.name}”; `}{ctxInfo.memories > 0 && `${ctxInfo.memories} memor${ctxInfo.memories > 1 ? "ies" : "y"}; `}{ctxInfo.attachments?.map((a: any) => a.locator).join("; ")}</div>}
        <ErrorBox error={err} />
        <Card>
          {atts.length > 0 && <div className="row small" style={{ marginBottom: ".4rem" }}>{atts.map((a) => <span key={a} className="badge">📎 {docs.data?.find((d) => d.id === a)?.name || a} <button aria-label="Remove attachment" className="btn sm" onClick={() => setAtts(atts.filter((x) => x !== a))}>×</button></span>)}</div>}
          <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} placeholder="Message NEXORA… (Ctrl+Enter to send)" aria-label="Message" onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); void send(); } }} />
          <div className="row" style={{ marginTop: ".4rem" }}>
            <select aria-label="Attach existing document" value="" onChange={(e) => { const v = Number(e.target.value); if (v && !atts.includes(v)) setAtts([...atts, v]); }}><option value="">Attach document…</option>{(docs.data || []).map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select>
            <label className="btn sm">Upload &amp; attach<input type="file" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) void upload(f); e.target.value = ""; }} /></label>
            <span className="grow" />
            {sending ? <Btn kind="danger" onClick={stop}>Stop</Btn> : <Btn kind="primary" onClick={send} disabled={!text.trim()}>Send</Btn>}
          </div>
        </Card>
      </section>
    </div>
  );
}
