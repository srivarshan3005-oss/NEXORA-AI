import { useState } from "react";
import { api, download, errMsg } from "../api";
import { Badge, Btn, Card, Empty, ErrorBox, Loading, Note, Ok, Page, bytes, useAction, useAsync, useUI } from "../ui";
import { useMe } from "../session";

export function Backups() {
  const { me, logout } = useMe(); const { toast, confirm } = useUI(); const { busy, run } = useAction(); const list = useAsync(() => (me.role === "admin" ? api.get("/backups") : Promise.resolve(null)), [me.role]);
  const [files, setFiles] = useState(true); const [note, setNote] = useState(""); const [rep, setRep] = useState<Record<string, any>>({});
  const create = async () => { const r = await run("c", () => api.post("/backups", { include_files: files, note }), "Backup created"); if (r) { setNote(""); await list.reload(); } };
  const validate = async (id: string) => { const r = await run("v" + id, () => api.post(`/backups/${id}/validate`)); if (r) setRep({ ...rep, [id]: { kind: "validate", ...r } }); };
  const trial = async (id: string) => { const r = await run("t" + id, () => api.post(`/backups/${id}/test-restore`)); if (r) setRep({ ...rep, [id]: { kind: "trial", ...r } }); };
  const del = async (id: string) => { if (await confirm({ title: "Delete this backup file?", danger: true, confirmLabel: "Delete" })) { await run("d", () => api.del(`/backups/${id}`), "Deleted"); await list.reload(); } };
  const restore = async (b: any) => {
    const v = await run("v" + b.id, () => api.post(`/backups/${b.id}/validate`)); if (!v) return; if (!v.ok) { setRep({ ...rep, [b.id]: { kind: "validate", ...v } }); toast("This backup failed validation and cannot be restored.", true); return; }
    const ok = await confirm({ title: "Restore this backup?", danger: true, confirmLabel: "Restore and sign out", typed: `RESTORE ${b.id}`,
      body: <><p><b>This replaces ALL current data</b> (every user's conversations, memory, documents, projects…) with the contents of the backup from {b.created}.</p><p>A validated safety backup of the current state is created first, and the restore is all-or-nothing. All sessions end, so everyone must sign in again.</p>{v.warnings.map((w: string) => <p key={w} className="small">⚠ {w}</p>)}</> });
    if (!ok) return;
    const r = await run("r", () => api.post(`/backups/${b.id}/restore`, { confirm: `RESTORE ${b.id}`, restore_files: true })); if (r) { toast(`Restored. Safety backup: ${r.safety_backup}`); await logout(); }
  };
  const exportMine = () => download("/account/export", "nexora-my-data.zip").catch((e) => toast(errMsg(e), true));
  return (
    <Page title="Backup and Restore" sub="Logical backups (JSON tables + checksums) that work on SQLite and PostgreSQL.">
      <Card title="Your own data"><p className="small muted">Download everything that belongs to you (conversations, memories, documents, projects, files). Passwords, sessions and keys are never included.</p><Btn onClick={exportMine}>Export my data (ZIP)</Btn></Card>
      {me.role !== "admin" ? <Note>System backups contain every user's data, so only administrators can create, validate or restore them.</Note> : <>
        <Note>Backups are <b>not encrypted</b> and exclude sessions and secret values (re-enter provider keys after restoring on another machine). Store them like the database itself. A backup only counts once it has been validated; “Test restore” proves it can be restored by loading it into a throw-away database — your live data is never touched.</Note>
        <Card title="Create backup"><div className="row"><label className="row"><input type="checkbox" checked={files} onChange={(e) => setFiles(e.target.checked)} /> Include workspace files (documents, projects, data, websites)</label><input placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} aria-label="Backup note" /><Btn kind="primary" onClick={create} busy={busy === "c"}>Create backup</Btn></div>{list.data && <p className="small muted">Stored in {list.data.directory}</p>}</Card>
        <Card title="Backups" actions={<Btn kind="sm" onClick={list.reload}>Refresh</Btn>}>
          {list.loading && !list.data ? <Loading /> : list.error ? <ErrorBox error={list.error} retry={list.reload} /> : !list.data?.backups?.length ? <Empty>No backups yet.</Empty> : list.data.backups.map((b: any) => (
            <div key={b.id} className="card">
              <div className="row"><b className="mono small">{b.id}</b><Badge>{b.kind}</Badge>{!b.valid_container && <Badge kind="bad">unreadable</Badge>}<span className="small muted">{b.created} · {bytes(b.bytes)}{b.rows !== undefined && ` · ${b.rows} rows, ${b.files} files · ${b.dialect} rev ${b.revision}`}</span></div>{b.note && <div className="small muted">{b.note}</div>}
              <div className="row" style={{ marginTop: ".4rem" }}><Btn kind="sm" onClick={() => validate(b.id)} busy={busy === "v" + b.id}>Validate</Btn><Btn kind="sm" onClick={() => trial(b.id)} busy={busy === "t" + b.id}>Test restore</Btn><Btn kind="sm" onClick={() => download(`/backups/${b.id}/download`, `${b.id}.zip`).catch((e) => toast(errMsg(e), true))}>Download</Btn><Btn kind="danger" onClick={() => restore(b)} disabled={!b.valid_container}>Restore…</Btn><Btn kind="smdanger" onClick={() => del(b.id)}>Delete</Btn></div>
              {rep[b.id] && (rep[b.id].ok ? <Ok>{rep[b.id].kind === "validate" ? "Valid: every checksum and row count matches." : `Test restore succeeded: ${rep[b.id].restored_rows} rows into ${rep[b.id].target}. Live database untouched.`}{(rep[b.id].warnings || []).map((w: string) => <div key={w} className="small">⚠ {w}</div>)}</Ok> : <ErrorBox error={(rep[b.id].problems || []).join("\n")} />)}
            </div>))}
        </Card></>}
    </Page>
  );
}
