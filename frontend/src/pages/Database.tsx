import { api } from "../api";
import { Badge, Btn, Card, DataTable, ErrorBox, Loading, Note, Ok, Page, bytes, useAction, useAsync } from "../ui";
import { useMe } from "../session";
import { useState } from "react";

export function Database() {
  const { me } = useMe(); const { busy, run } = useAction(); const diag = useAsync(() => api.get("/diagnostics"), []); const tables = useAsync(() => (me.role === "admin" ? api.get("/database/tables") : Promise.resolve(null)), [me.role]); const [integ, setInteg] = useState<any>(null);
  if (diag.loading && !diag.data) return <Page title="Database Management"><Loading /></Page>; if (diag.error || !diag.data) return <Page title="Database Management"><ErrorBox error={diag.error} retry={diag.reload} /></Page>;
  const db = diag.data.database;
  return (
    <Page title="Database Management" sub="Schema, size and health. Backups and restore are on the next page." actions={<Btn onClick={() => { void diag.reload(); void tables.reload(); }}>Refresh</Btn>}>
      <Card title="Engine">
        <div className="row"><Badge>{db.dialect}</Badge><Badge>schema revision {db.revision}</Badge>{db.pgvector ? <Badge kind="ok">pgvector enabled</Badge> : db.dialect === "postgresql" ? <Badge kind="warn">pgvector not installed</Badge> : <Badge>SQLite (file)</Badge>}{tables.data?.size_bytes != null && <Badge>{bytes(tables.data.size_bytes)}</Badge>}</div>
        <p className="small muted">{db.dialect === "sqlite" ? "SQLite is the zero-setup default and fine for one user or a small team. Memory vectors are stored as JSON and compared in Python." : "PostgreSQL: memory similarity search runs inside the database when pgvector is installed."} Migrations run automatically at startup.</p>
      </Card>
      {me.role !== "admin" ? <Note>Table sizes, integrity checks and optimisation are available to administrators.</Note> : <>
        <Card title="Integrity & maintenance"><div className="row"><Btn onClick={async () => { const r = await run("i", () => api.post("/database/integrity")); if (r) setInteg(r); }} busy={busy === "i"}>Run integrity check</Btn><Btn onClick={async () => { await run("o", () => api.post("/database/optimize"), "Optimised"); await tables.reload(); }} busy={busy === "o"}>Optimise (VACUUM/ANALYZE)</Btn></div>
          {integ && (integ.ok ? <Ok>Integrity OK — {integ.method}</Ok> : <ErrorBox error={`Integrity problems: ${integ.details.join("; ")}`} />)}</Card>
        <Card title="Tables">{tables.loading && !tables.data ? <Loading /> : tables.error ? <ErrorBox error={tables.error} retry={tables.reload} /> : tables.data && <DataTable headers={["Table", "Rows"]} rows={tables.data.tables.map((t: any) => [t.table, t.rows])} />}</Card></>}
    </Page>
  );
}
