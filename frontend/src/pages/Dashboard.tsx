import { api } from "../api";
import { Badge, Card, ErrorBox, Loading, Page, Progress, statusKind, useAsync } from "../ui";
import { navigate } from "../session";

export function Dashboard() {
  const d = useAsync(async () => {
    const [diag, prov, code, docs, over] = await Promise.all([api.get("/diagnostics"), api.get("/providers"), api.get("/code/status"), api.get("/documents/capabilities"), api.get("/background/overview")]);
    return { diag, prov, code, docs, over };
  });
  if (d.loading && !d.data) return <Page title="Dashboard"><Loading /></Page>;
  if (d.error || !d.data) return <Page title="Dashboard"><ErrorBox error={d.error} retry={d.reload} /></Page>;
  const { diag, prov, code, docs, over } = d.data;
  const ollama = (prov as any[]).find((p) => p.name === "ollama"); const ext = (prov as any[]).find((p) => p.name === "external");
  const mem = diag.memory || {}; const mine = diag.yours || {}; const items: any[] = (over.items || []).slice(0, 6);
  return (
    <Page title="Dashboard" sub={`NEXORA AI ${diag.version || ""}`} actions={<button className="btn" onClick={d.reload}>Refresh</button>}>
      <div className="grid g3">
        <Card title="Language model">
          <p>{ollama?.available ? <Badge kind="ok">Ollama connected</Badge> : <Badge kind="bad">Ollama unreachable</Badge>}</p>
          <p className="small muted">{ollama?.available ? `Models: ${(ollama.models || []).join(", ") || "none installed"}` : "Chat falls back to the built-in rule engine until a model is available. See Provider Settings."}</p>
          <p className="small">External provider: {ext?.available ? <Badge kind="warn">enabled (may cost money)</Badge> : <Badge>off</Badge>}</p>
          <button className="btn sm" onClick={() => navigate("providers")}>Provider settings</button>
        </Card>
        <Card title="Code execution">
          <p>{code.execution_available ? <Badge kind="ok">Sandbox ready</Badge> : <Badge kind="bad">Disabled</Badge>}</p>
          <p className="small muted">{code.execution_available ? `Backend: ${code.backend}` : code.reason}</p>
        </Card>
        <Card title="Documents & OCR">
          <p>{docs.ocr?.available ? <Badge kind="ok">OCR available</Badge> : <Badge kind="warn">OCR not installed</Badge>}</p>
          <p className="small muted">{docs.ocr?.available ? docs.ocr.version : docs.ocr?.reason}</p>
        </Card>
        <Card title="Memory search">
          <p>{mem.semantic ? <Badge kind="ok">Semantic</Badge> : <Badge kind="warn">Lexical fallback</Badge>}</p>
          <p className="small muted">{mem.search_mode}</p>
        </Card>
        <Card title="Database">
          <p><Badge>{diag.database?.dialect}</Badge> <Badge>rev {diag.database?.revision}</Badge> {diag.database?.pgvector && <Badge kind="ok">pgvector</Badge>}</p>
        </Card>
        <Card title="Your data">
          <table><tbody>{Object.entries(mine).map(([k, v]) => <tr key={k}><td>{k}</td><td>{String(v)}</td></tr>)}</tbody></table>
        </Card>
      </div>
      <Card title="Recent background work">
        {items.length === 0 ? <p className="muted">Nothing running or recently finished.</p> : items.map((t) => (
          <div key={t.source + t.id} className="row" style={{ marginBottom: ".4rem" }}>
            <Badge>{t.source}</Badge><span className="grow">{t.title}</span><Badge kind={statusKind(t.status)}>{t.status}</Badge>
            {typeof t.progress === "number" && <div style={{ width: 90 }}><Progress value={t.progress} /></div>}
          </div>))}
        <button className="btn sm" onClick={() => navigate("tasks")}>Open task manager</button>
      </Card>
    </Page>
  );
}
