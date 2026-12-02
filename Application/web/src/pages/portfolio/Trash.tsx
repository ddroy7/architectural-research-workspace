// Portfolio Studio trash: one kind at a time, search, select several, restore or delete for good. Each row says what
// deleting for good does to files: a record only (your files stay), or copies Portfolio Studio made.
import { useEffect, useState } from "react";
import { api, type ApiError } from "../../api";
import { useApp } from "../../store";
import { day, Empty, mb, PfHead, Switch } from "./pfui";

type Kind = "project" | "file" | "version" | "portfolio" | "cover" | "extra" | "export";
const TITLES: Record<Kind, string> = { project: "Projects", file: "Files", version: "Versions", portfolio: "Portfolios", cover: "Covers", extra: "Pages", export: "Exports" };

interface Row { kind: Kind; id: number; ids?: number[]; label: string; sub: string; when: string; files: string }

export default function Trash() {
  const { fail, confirm, toast } = useApp();
  const [t, setT] = useState<Record<Kind, any[]> | null>(null);
  const [runs, setRuns] = useState<any[]>([]);
  const [kind, setKind] = useState<Kind>("project");
  const [q, setQ] = useState("");
  const [sel, setSel] = useState<Set<string>>(new Set());
  const load = () => {
    api.get<Record<Kind, any[]>>("/pf/trash").then((r) => { setT(r); setKind((k) => r[k]?.length ? k : ((Object.keys(TITLES) as Kind[]).find((x) => r[x]?.length) || k)); }).catch(fail);
    api.get<any>("/pf/exports/groups", { trash: 1 }).then((r) => setRuns(r.groups)).catch(fail);
    setSel(new Set());
  };
  useEffect(() => { load(); }, []);
  if (!t) return <div className="p-8 text-muted">Loading…</div>;
  const rowsOf = (k: Kind): Row[] => k === "export"
    ? runs.map((g) => ({ kind: k, id: g.files[0].id, ids: g.files.map((f: any) => f.id), label: `${g.portfolio} · ${day(g.created_at)}`,
        sub: g.files.map((f: any) => f.kind).join(", ") + ` · ${g.folder_name}`, when: g.deleted_at,
        files: !g.exists ? "files already gone" : g.inside ? `deletes its folder (${mb(g.folder_size)})` : "record only (folder outside this Data folder)" }))
    : t[k].map((r: any) => ({ kind: k, id: r.id, when: r.deleted_at,
        label: k === "project" ? `${r.atlas_id} ${r.name}` : k === "file" ? r.filename : k === "version" ? r.name : k === "extra" ? `${r.name}${r.version_label ? ` (${r.version_label})` : ""}` : `${r.name}${r.is_template ? " (template)" : ""}`,
        sub: k === "file" ? `${r.atlas_id} ${r.project} · ${r.mode}` : k === "version" ? `${r.atlas_id} ${r.project}` : "",
        files: k === "file" ? (r.mode === "managed" ? "deletes the copy stored in Portfolio Studio" : "record only; your file stays where it is")
          : k === "project" ? "records; linked files stay, copies stored in Portfolio Studio go" : k === "cover" || k === "extra" ? "record, and its stored file if it was imported" : "record only" }));
  const counts = Object.fromEntries((Object.keys(TITLES) as Kind[]).map((k) => [k, k === "export" ? runs.length : t[k].length])) as Record<Kind, number>;
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  const rows = rowsOf(kind).filter((r) => !q || (r.label + " " + r.sub).toLowerCase().includes(q.toLowerCase()));
  const key = (r: Row) => `${r.kind}:${r.id}`;
  const items = (rs: Row[]) => rs.flatMap((r) => (r.ids || [r.id]).map((id) => ({ kind: r.kind, id })));
  const run = async (action: "restore" | "purge", rs: Row[]) => {
    if (!rs.length) return;
    if (action === "purge" && !(await confirm({ title: `Delete ${rs.length} item${rs.length > 1 ? "s" : ""} for good?`,
      body: <div><p className="mb-2">This cannot be undone.</p>{rs.slice(0, 8).map((r) => <div key={key(r)} className="text-[12px]">{r.label}: <span className="text-muted">{r.files}</span></div>)}{rs.length > 8 && <div className="text-muted">and {rs.length - 8} more</div>}<p className="mt-2 text-muted">Linked original files on your disk are never deleted.</p></div> as any,
      confirm: "Delete for good", danger: true }))) return;
    try {
      const r = await api.post<any>("/pf/trash/bulk", { action, items: items(rs), confirm: action === "purge" });
      toast(`${action === "restore" ? "Restored" : "Deleted"}: ${r.done.length}${r.failed.length ? `; not done: ${r.failed.map((f: any) => f.message).join("; ")}` : ""}`, r.failed.length ? "warn" : "info");
    } catch (e) { fail(e as ApiError); }
    load();
  };
  const chosen = rows.filter((r) => sel.has(key(r)));
  return (
    <div className="flex-1 flex flex-col min-h-0">
      <PfHead title="Trash" sub={`${total} item${total === 1 ? "" : "s"}. Deleting a record never deletes your own files; only copies Portfolio Studio made itself (stored files, exports) are removed with it.`}>
        <input className="input !w-56" placeholder="Search the trash" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search the trash" />
      </PfHead>
      <div className="px-8 pt-3 flex items-center gap-4 flex-wrap">
        <Switch label="Kind" value={kind} onChange={(k) => { setKind(k); setSel(new Set()); }} options={(Object.keys(TITLES) as Kind[]).map((k) => [k, `${TITLES[k]} ${counts[k]}`] as [Kind, string])} />
      </div>
      <div className="flex-1 overflow-auto px-8 py-3">
        {rows.length === 0 ? <Empty title={`No ${TITLES[kind].toLowerCase()} in the trash`}>{q ? "Nothing matches the search." : "Deleted items of this kind appear here."}</Empty> : <>
          <div className="flex items-center gap-4 py-1.5 border-b border-ink">
            <input type="checkbox" aria-label="Select all shown" checked={chosen.length === rows.length} onChange={(e) => setSel(new Set(e.target.checked ? rows.map(key) : []))} />
            <span className="label flex-1">{chosen.length ? `${chosen.length} chosen` : `${rows.length} shown`}</span>
            <button className="btn" disabled={!chosen.length} onClick={() => run("restore", chosen)}>Restore</button>
            <button className="btn-danger" disabled={!chosen.length} onClick={() => run("purge", chosen)}>Delete for good</button>
          </div>
          {rows.map((r) => (
            <div key={key(r)} className="pf-row grid grid-cols-[20px_1fr_230px_120px_auto] gap-4 items-center py-1.5">
              <input type="checkbox" checked={sel.has(key(r))} aria-label={`Choose ${r.label}`} onChange={() => setSel((s) => { const n = new Set(s); n.has(key(r)) ? n.delete(key(r)) : n.add(key(r)); return n; })} />
              <span className="min-w-0"><span className="truncate block">{r.label}</span>{r.sub && <span className="text-muted text-[11px] truncate block">{r.sub}</span>}</span>
              <span className="text-muted text-[11px]">{r.files}</span>
              <span className="font-mono text-[11px] text-muted">{day(r.when)}</span>
              <span className="flex gap-3"><button className="pf-link" onClick={() => run("restore", [r])}>Restore</button><button className="pf-link text-accent2" onClick={() => run("purge", [r])}>Delete</button></span>
            </div>
          ))}
        </>}
      </div>
    </div>
  );
}
