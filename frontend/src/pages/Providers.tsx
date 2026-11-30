import { useEffect, useState } from "react";
import { api, errMsg } from "../api";
import { Badge, Btn, Card, ErrorBox, Field, Loading, Note, Ok, Page, useAction, useAsync, useUI } from "../ui";
import { useMe } from "../session";

export function Providers() {
  const { me } = useMe(); const { toast, confirm } = useUI(); const { busy, run } = useAction(); const s = useAsync(() => api.get("/providers/settings"), []); const models = useAsync(() => api.get("/providers/models"), []);
  const [f, setF] = useState<any>(null); const [conn, setConn] = useState<any>(null); const [gen, setGen] = useState<any>(null); const [genModel, setGenModel] = useState(""); const [extKey, setExtKey] = useState(""); const [brave, setBrave] = useState(""); const [pull, setPull] = useState("");
  useEffect(() => { if (s.data) setF({ ollama_url: s.data.ollama_url, ollama_model: s.data.ollama_model, embed_model: s.data.embed_model, external_url: s.data.external.url || "", external_model: s.data.external.model || "", external_enabled: s.data.external.enabled }); }, [s.data]);
  const admin = me.role === "admin"; const d = s.data;
  const saveServer = async (extra: object = {}, ok = "Settings saved") => { const body: any = { ollama_url: f.ollama_url, ollama_model: f.ollama_model, embed_model: f.embed_model, external_url: f.external_url, external_model: f.external_model, ...extra }; const r = await run("save", () => api.put("/providers/settings", body), ok); if (r) { setExtKey(""); setBrave(""); await s.reload(); await models.reload(); } };
  const testConn = async () => { setConn(null); const r = await run("tc", () => api.post("/providers/test-connection")); if (r) { setConn(r); await models.reload(); } };
  const testGen = async (provider: string) => { setGen(null); const r = await run("tg", () => api.post("/providers/test-generation", { provider, model: provider === "ollama" ? genModel || undefined : undefined })); if (r) setGen(r); };
  const setMine = async (m: string) => { await run("um", () => api.put("/providers/user", { chat_model: m }), "Your chat model was saved"); await s.reload(); await models.reload(); };
  const startPull = async () => { const t = await run("pull", () => api.post("/background", { kind: "ollama_pull", params: { model: pull.trim() } }), "Download started"); if (t) toast("Follow progress in Background Tasks"); };
  if (s.loading && !d) return <Page title="Provider Settings"><Loading /></Page>; if (s.error || !d || !f) return <Page title="Provider Settings"><ErrorBox error={s.error} retry={s.reload} /></Page>;
  const m = models.data;
  return (
    <Page title="Provider Settings" sub="Local Ollama first. Paid external providers stay off until you configure and enable them.">
      <div className="grid g2">
        <Card title="Ollama (local, free)">
          <Field label="Endpoint"><input value={f.ollama_url} onChange={(e) => setF({ ...f, ollama_url: e.target.value })} disabled={!admin} aria-label="Ollama endpoint" /></Field>
          <div className="row" style={{ margin: ".5rem 0" }}><Btn onClick={testConn} busy={busy === "tc"}>Test connection</Btn></div>
          {conn && (conn.ok ? <Ok>Connected in {conn.latency_ms} ms · {conn.models.length} model(s) installed{!conn.chat_model_installed && " · configured chat model is NOT installed"}{!conn.embed_model_installed && " · configured embedding model is NOT installed (memory/document search is lexical)"}</Ok> : <ErrorBox error={`Cannot reach Ollama: ${conn.error}`} />)}
          <h3>Models</h3>{models.loading && !m ? <Loading /> : m && !m.reachable ? <Note>Ollama is not reachable ({m.error}). Start it (<code>ollama serve</code>) and press Test connection.</Note> : <>
            <Field label="Chat model (server default)"><select value={f.ollama_model} onChange={(e) => setF({ ...f, ollama_model: e.target.value })} disabled={!admin}>{[...new Set([f.ollama_model, ...(m?.chat || [])])].map((x) => <option key={x}>{x}</option>)}</select></Field>
            <Field label="Embedding model"><select value={f.embed_model} onChange={(e) => setF({ ...f, embed_model: e.target.value })} disabled={!admin}>{[...new Set([f.embed_model, ...(m?.embedding || [])])].map((x) => <option key={x}>{x}</option>)}</select></Field></>}
          {admin ? <div className="row" style={{ marginTop: ".5rem" }}><Btn kind="primary" onClick={() => saveServer()} busy={busy === "save"}>Save server settings</Btn></div> : <p className="small muted">Only an administrator can change server-wide settings.</p>}
          <h3>Your chat model</h3><select value={d.user.chat_model} onChange={(e) => setMine(e.target.value)} aria-label="Your chat model"><option value="">Use server default</option>{(m?.chat || []).map((x: string) => <option key={x} value={x}>{x}</option>)}</select>
          {admin && <><h3>Install a model</h3><div className="row"><input placeholder="e.g. llama3.2:3b or nomic-embed-text" value={pull} onChange={(e) => setPull(e.target.value)} aria-label="Model to download" /><Btn onClick={startPull} busy={busy === "pull"} disabled={!pull.trim()}>Download</Btn></div></>}
        </Card>
        <Card title="Generation test">
          <p className="small muted">Runs one tiny real generation. It only succeeds if a language model actually answered.</p>
          <div className="row"><select value={genModel} onChange={(e) => setGenModel(e.target.value)} aria-label="Model to test"><option value="">Default model</option>{(m?.chat || []).map((x: string) => <option key={x}>{x}</option>)}</select><Btn kind="primary" onClick={() => testGen("ollama")} busy={busy === "tg"}>Test Ollama</Btn></div>
          {gen && (gen.ok ? <Ok>{gen.provider} · {gen.model} answered in {gen.latency_ms} ms: “{gen.sample}”</Ok> : <ErrorBox error={`No model answered: ${gen.error}`} />)}
        </Card>
      </div>
      <Card title="External provider (optional, may cost money)">
        <div className="row"><Badge kind={d.external.enabled ? "warn" : undefined}>{d.external.enabled ? "enabled" : "disabled"}</Badge><Badge kind={d.external.key_configured ? "ok" : undefined}>{d.external.key_configured ? `key saved (${d.external.key_hint})` : "no key"}</Badge></div>
        <p className="small muted">An OpenAI-compatible endpoint. The key is stored encrypted on the server and is never shown again. It is only used when you explicitly choose the “external” provider.</p>
        {admin ? <div className="grid g3"><Field label="Base URL"><input value={f.external_url} onChange={(e) => setF({ ...f, external_url: e.target.value })} placeholder="https://api.example.com/v1" /></Field><Field label="Model"><input value={f.external_model} onChange={(e) => setF({ ...f, external_model: e.target.value })} /></Field><Field label={d.external.key_configured ? "Replace API key (write-only)" : "API key (write-only)"}><input type="password" autoComplete="off" value={extKey} onChange={(e) => setExtKey(e.target.value)} /></Field></div> : <p className="small">Only an administrator can configure it.</p>}
        {admin && <div className="row" style={{ marginTop: ".5rem" }}><Btn kind="primary" onClick={() => saveServer(extKey ? { external_key: extKey } : {}, "External provider saved")} busy={busy === "save"}>Save</Btn>
          <Btn onClick={async () => { if (d.external.enabled || await confirm({ title: "Enable the external provider?", body: <p>Requests sent to it may be billed by that provider. It is still only used when selected explicitly.</p>, confirmLabel: "Enable" })) await saveServer({ external_enabled: !d.external.enabled }, d.external.enabled ? "Disabled" : "Enabled"); }}>{d.external.enabled ? "Disable" : "Enable"}</Btn>
          {d.external.key_configured && <Btn kind="danger" onClick={async () => { if (await confirm({ title: "Remove the saved API key?", danger: true, confirmLabel: "Remove" })) { await run("ck", () => api.del("/providers/external-key"), "Key removed"); await s.reload(); } }}>Remove key</Btn>}
          {d.external.enabled && <Btn onClick={() => testGen("external")} busy={busy === "tg"}>Test external (may cost)</Btn>}</div>}
      </Card>
      <Card title="Research search provider (optional)"><p className="small">DuckDuckGo HTML needs no key. Brave Search API: {d.research.brave_key_configured ? <Badge kind="ok">configured via {d.research.brave_key_source} {d.research.brave_key_hint}</Badge> : <Badge>not configured</Badge>}</p>
        {admin && <div className="row"><input type="password" autoComplete="off" placeholder="Brave API key (write-only)" value={brave} onChange={(e) => setBrave(e.target.value)} aria-label="Brave API key" /><Btn onClick={() => saveServer({ brave_search_key: brave }, "Saved")} disabled={!brave}>Save key</Btn>{d.research.brave_key_source === "settings" && <Btn kind="danger" onClick={() => saveServer({ brave_search_key: "" }, "Key removed")}>Remove</Btn>}</div>}</Card>
    </Page>
  );
}
