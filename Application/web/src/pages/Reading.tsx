// Reading Lists: what to read, which chapter and pages, why, how urgent, and how far it has got.
import { useState } from "react";
import { api, cite, docTitle, fmtDate, fmtMinutes, READ_STATUS_LABEL, TYPE_LABEL, type Doc, type ReadingItem, type ReadingList, type ReadingListRow, type ReadStatus } from "../api";
import { href, nav, useApp } from "../store";
import { ListHint, AutoTextarea, download, Empty, ErrorNote, Field, Icon, IconBtn, Inline, Menu, Modal, PageHeader, UNSAVED_CLS, useDebounced, useFieldSave, useLoad } from "../ui";

export default function Reading() {
  const { route } = useApp();
  return route.parts[1] ? <ListPage key={route.parts[1]} id={Number(route.parts[1])} /> : <Lists />;
}

function Lists() {
  const { boot, fail } = useApp();
  const { data, error } = useLoad<ReadingListRow[]>(() => api.get("/reading-lists"), []);
  const [creating, setCreating] = useState(false);
  const [f, setF] = useState({ name: "", project_id: "" });
  return (
    <>
      <PageHeader kicker="07 · Reading Lists" title="Reading lists" right={<button className="btn-primary" onClick={() => setCreating(true)}><Icon name="plus" size={12} /> New reading list</button>} />
      <div className="flex-1 overflow-auto px-6 py-5">
        {error && <ErrorNote text={error} />}
        {data && data.length === 0 && <Empty title="No reading lists yet">Create a list for a project or a chapter you are writing, then add documents from the library or type in items you still need to find.</Empty>}
        <div className="max-w-[980px] border-t border-line">
          {data?.map((l, i) => (
            <a key={l.id} href={href("reading-lists/" + l.id)} data-reading-list={l.id} className="grid grid-cols-[44px_1fr_auto] gap-4 py-3.5 border-b border-line hover:bg-paper px-2 -mx-2">
              <span className="label pt-1">{String(i + 1).padStart(2, "0")}</span>
              <span><span className="block h-serif text-[18px]">{l.name}</span>{l.description && <span className="block text-muted">{l.description}</span>}</span>
              <span className="mono text-muted text-right whitespace-nowrap">{l.n_done} of {l.n_items} completed{l.minutes_left ? ` · ${fmtMinutes(l.minutes_left)} left` : ""}<br />{l.project_name || "no project"} · changed {fmtDate(l.updated_at)}</span>
            </a>
          ))}
        </div>
      </div>
      {creating && (
        <Modal title="New reading list" onClose={() => setCreating(false)} footer={<><button className="btn" onClick={() => setCreating(false)}>Cancel</button><button className="btn-primary" disabled={!f.name.trim()} onClick={() => api.post<ReadingList>("/reading-lists", { name: f.name, project_id: f.project_id || null }).then((l) => nav("reading-lists/" + l.id)).catch(fail)}>Create list</button></>}>
          <Field label="Name"><input autoFocus className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
          <Field label="Research project"><select className="input" value={f.project_id} onChange={(e) => setF({ ...f, project_id: e.target.value })}><option value="">None</option>{boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
        </Modal>
      )}
    </>
  );
}

const STATUS_COLOR: Record<ReadStatus, string> = { to_read: "var(--muted)", reading: "var(--accent)", completed: "var(--line)", revisit: "var(--accent2)" };

function ListPage({ id }: { id: number }) {
  const { boot, fail, confirm, toast } = useApp();
  const { data: l, error, set } = useLoad<ReadingList>(() => api.get("/reading-lists/" + id), [id]);
  const [status, setStatus] = useState<"" | ReadStatus>("");
  const [picking, setPicking] = useState(false);
  const [manual, setManual] = useState<null | { title: string; author: string }>(null);
  if (error) return <ErrorNote text={error} />;
  if (!l) return <div className="p-6 label">Loading</div>;
  const patch = (body: Record<string, unknown>) => api.patch<ReadingList>("/reading-lists/" + id, body).then(set).catch(fail);
  const patchItem = (it: ReadingItem, body: Record<string, unknown>) => api.patch<ReadingItem>("/reading-items/" + it.id, body).then((x) => set((cur) => (cur ? { ...cur, items: cur.items.map((i) => (i.id === x.id ? x : i)) } : cur))).catch(fail);
  const move = (i: number, d: number) => { const j = i + d; if (j < 0 || j >= l.items.length) return; const o = l.items.map((x) => x.id); [o[i], o[j]] = [o[j], o[i]]; patch({ order: o }); };
  const removeItem = async (it: ReadingItem) => {
    const typed = [it.reason, it.notes, it.pages, it.chapter].some((x) => (x || "").trim());
    if (typed && !(await confirm({ title: "Remove this entry from the list?", body: "Its chapter, pages, reason and personal notes are deleted with it. The document stays in the library.", confirm: "Remove entry", danger: true }))) return;
    api.del("/reading-items/" + it.id).then(() => set((cur) => (cur ? { ...cur, items: cur.items.filter((i) => i.id !== it.id) } : cur))).catch(fail);
  };
  const remove = async () => {
    if (!(await confirm({ title: `Delete the reading list “${l.name}”?`, body: "The list and its entries are deleted. Documents stay in the library.", confirm: "Delete list", danger: true }))) return;
    api.del("/reading-lists/" + id).then(() => { toast("Reading list deleted.", "ok"); nav("reading-lists"); }).catch(fail);
  };
  const shown = l.items.filter((i) => !status || i.status === status);
  const left = l.items.filter((i) => i.status !== "completed").reduce((n, i) => n + (i.est_minutes || 0), 0);
  const done = l.items.filter((i) => i.status === "completed").length;

  return (
    <div className="flex-1 min-h-0 flex flex-col print-flow">
      <header className="px-6 pt-5 pb-3 border-b border-line shrink-0">
        <div className="label mb-1 no-print"><a className="hover:text-ink" href={href("reading-lists")}>07 · Reading Lists</a> / List</div>
        <div className="flex items-start gap-3">
          <div className="flex-1 min-w-0">
            <Inline className="h-serif text-[24px] leading-tight" label="List name" value={l.name} onSave={(v) => v.trim() && patch({ name: v.trim() })} />
            <Inline className="text-muted" label="Description" placeholder="Add a description" value={l.description} onSave={(v) => patch({ description: v })} />
          </div>
          <div className="flex items-center gap-1.5 no-print">
            <button className="btn" onClick={() => window.print()} title="Print this list">Print</button>
            <Menu align="right" title="Export" button={<><Icon name="download" size={12} /> Export <Icon name="chevD" size={10} /></>} items={[
              { label: "Markdown", onClick: () => download(`/api/export/reading-list?id=${id}&format=md&download=1`) },
              { label: "CSV (spreadsheet)", onClick: () => download(`/api/export/reading-list?id=${id}&format=csv&download=1`) },
              { label: "Word document (.docx)", onClick: () => download(`/api/export/reading-list?id=${id}&format=docx&download=1`) },
              { label: "Printable document (HTML)", onClick: () => download(`/api/export/reading-list?id=${id}&format=html&download=1`) },
            ]} />
            <IconBtn icon="trash" title="Delete list" onClick={remove} />
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 mt-3 no-print">
          <button className="btn-primary" onClick={() => setPicking(true)}><Icon name="plus" size={12} /> Add from library</button>
          <button className="btn" onClick={() => setManual({ title: "", author: "" })}><Icon name="plus" size={12} /> Add item not in the library</button>
          <label className="flex items-center gap-2"><span className="label">Project</span>
            <select className="input w-auto max-w-[200px]" aria-label="Research project" value={l.project_id || ""} onChange={(e) => patch({ project_id: e.target.value || null })}><option value="">None</option>{boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
          <select className="input w-auto" aria-label="Show status" value={status} onChange={(e) => setStatus(e.target.value as any)}>
            <option value="">All statuses</option>{(Object.keys(READ_STATUS_LABEL) as ReadStatus[]).map((s) => <option key={s} value={s}>{READ_STATUS_LABEL[s]}</option>)}
          </select>
          <span className="mono text-muted ml-auto" data-reading-summary>{done} of {l.items.length} completed{left ? ` · ${fmtMinutes(left)} of reading left (your estimates)` : ""}</span>
        </div>
      </header>
      <div className="flex-1 overflow-auto px-6 py-4">
        {l.items.length === 0 ? <Empty title="This list is empty">Add documents from your library, or type in something you still have to find.</Empty> : (
          <div className="max-w-[1180px]" data-reading-items>
            {shown.map((it) => {
              const i = l.items.indexOf(it);
              return (
                <article key={it.id} data-item={it.id} className={"grid grid-cols-[34px_minmax(0,1fr)_230px] gap-4 py-4 border-b border-line group " + (it.status === "completed" ? "opacity-60" : "")}>
                  <div className="text-center">
                    <div className="label">{String(i + 1).padStart(2, "0")}</div>
                    <button title={`Priority: ${["", "high", "normal", "low"][it.priority]}. Click to change.`} aria-label="Change priority" className="mt-1 mono text-[10px] w-6 h-6 rounded-full border" style={{ borderColor: it.priority === 1 ? "var(--accent2)" : "var(--line)", color: it.priority === 1 ? "var(--accent2)" : "var(--muted)" }} onClick={() => patchItem(it, { priority: (it.priority % 3) + 1 })}>{["", "H", "N", "L"][it.priority]}</button>
                  </div>
                  <div className="min-w-0">
                    {it.doc_id
                      ? <a className="font-serif text-[16px] leading-snug hover:text-accent" href={href("read/" + it.doc_id)}>{it.shown_title || "Untitled"}</a>
                      : <Inline className="font-serif text-[16px] leading-snug" label="Title" value={it.title} onSave={(v) => v.trim() && patchItem(it, { title: v.trim() })} />}
                    <div className="text-muted">
                      {it.doc_id ? (cite({ authors: it.shown_author, year: it.doc_year }) || "Author not recorded") : <Inline className="text-muted" label="Author" placeholder="Author" value={it.author} onSave={(v) => patchItem(it, { author: v })} />}
                      {!it.doc_id && <span className="chip ml-0 mt-1">not in the library</span>}
                      {it.doc_status === "missing" && <span className="text-accent2"> · file missing</span>}
                    </div>
                    <div className="grid grid-cols-[1fr_170px] gap-x-4 gap-y-1 mt-2">
                      <label><span className="label">Relevant chapter</span><Inline label="Relevant chapter" placeholder="Whole work" value={it.chapter} onSave={(v) => patchItem(it, { chapter: v })} /></label>
                      <label><span className="label">Pages</span>
                        <span className="flex items-center gap-2"><Inline label="Pages" className="mono" placeholder="not given" value={it.pages} onSave={(v) => patchItem(it, { pages: v })} />
                          {it.pages && <label className={"mono text-[10px] uppercase flex items-center gap-1 whitespace-nowrap " + (it.pages_verified ? "text-accent" : "text-accent2")} title="Tick after checking the page range against the source"><input type="checkbox" checked={!!it.pages_verified} onChange={(e) => patchItem(it, { pages_verified: e.target.checked })} />{it.pages_verified ? "verified" : "unverified"}</label>}</span></label>
                      <label className="col-span-2"><span className="label">Reason for reading</span><Inline multiline label="Reason for reading" placeholder="Why this, and what for" value={it.reason} onSave={(v) => patchItem(it, { reason: v })} /></label>
                      <label className="col-span-2"><span className="label">Personal notes</span><NotesBox value={it.notes} onSave={(v) => patchItem(it, { notes: v })} /></label>
                    </div>
                  </div>
                  <div className="space-y-2">
                    <label className="flex items-center gap-2"><span className="w-2 h-2 rounded-full" style={{ background: STATUS_COLOR[it.status] }} />
                      <select className="input" aria-label="Reading status" value={it.status} onChange={(e) => patchItem(it, { status: e.target.value })}>{(Object.keys(READ_STATUS_LABEL) as ReadStatus[]).map((s) => <option key={s} value={s}>{READ_STATUS_LABEL[s]}</option>)}</select></label>
                    <label className="flex items-center gap-2"><span className="label whitespace-nowrap">Est. minutes</span>
                      <MinutesBox value={String(it.est_minutes ?? "")} onSave={(v) => patchItem(it, { est_minutes: v })} />
                      <span className="mono text-muted">{fmtMinutes(it.est_minutes)}</span></label>
                    <div className="flex no-print opacity-0 group-hover:opacity-100 focus-within:opacity-100">
                      <IconBtn icon="up" title="Move up" disabled={i === 0} onClick={() => move(i, -1)} />
                      <IconBtn icon="down" title="Move down" disabled={i === l.items.length - 1} onClick={() => move(i, 1)} />
                      <IconBtn icon="trash" title="Remove from this list (the document stays in the library)" onClick={() => removeItem(it)} />
                    </div>
                  </div>
                </article>
              );
            })}
            {shown.length === 0 && <p className="py-6 text-muted">No entries with this status.</p>}
          </div>
        )}
      </div>
      {picking && <LibraryPicker projectId={l.project_id} exclude={l.items.filter((i) => i.doc_id).map((i) => i.doc_id!)} onClose={() => setPicking(false)} onPick={(doc_ids) => { setPicking(false); api.post<ReadingList>(`/reading-lists/${id}/items`, { doc_ids }).then(set).catch(fail); }} />}
      {manual && (
        <Modal title="Add an item that is not in the library" onClose={() => setManual(null)} footer={<><button className="btn" onClick={() => setManual(null)}>Cancel</button><button className="btn-primary" disabled={!manual.title.trim()} onClick={() => { const m = manual; setManual(null); api.post<ReadingList>(`/reading-lists/${id}/items`, m).then(set).catch(fail); }}>Add</button></>}>
          <p className="text-muted mb-3">For a book or paper you still have to find. Type only what you know.</p>
          <Field label="Title"><input autoFocus className="input" value={manual.title} onChange={(e) => setManual({ ...manual, title: e.target.value })} /></Field>
          <Field label="Author"><input className="input" value={manual.author} onChange={(e) => setManual({ ...manual, author: e.target.value })} /></Field>
        </Modal>
      )}
    </div>
  );
}

function NotesBox({ value, onSave }: { value: string; onSave: (v: string) => unknown }) {
  const f = useFieldSave(value, onSave);
  return <AutoTextarea aria-label="Personal notes" className={"w-full bg-transparent border border-transparent hover:border-line focus:border-accent focus:bg-paper focus:outline-none rounded px-1 -mx-1 text-[12.5px]" + (f.bad ? UNSAVED_CLS : "")} placeholder="Notes" {...f.props} />;
}

function MinutesBox({ value, onSave }: { value: string; onSave: (v: string) => unknown }) {
  const f = useFieldSave(value, onSave);
  return <input className={"input mono w-20" + (f.bad ? UNSAVED_CLS : "")} inputMode="numeric" aria-label="Estimated reading time in minutes" {...f.props} />;
}

function LibraryPicker({ exclude, projectId, onClose, onPick }: { exclude: number[]; projectId: number | null; onClose: () => void; onPick: (ids: number[]) => void }) {
  const { boot } = useApp();
  const [text, setText] = useState("");
  const dq = useDebounced(text, 200);
  const [project, setProject] = useState<string>(projectId ? String(projectId) : "");
  const [sel, setSel] = useState<Set<number>>(new Set());
  const { data } = useLoad<{ items: Doc[]; total?: number }>(() => api.get("/documents", { q: dq, project, limit: 100, sort: dq ? "title" : "added", dir: dq ? "asc" : "desc" }), [dq, project]);
  const rows = data?.items.filter((d) => !exclude.includes(d.id)) || [];
  return (
    <Modal title="Add from the library" width={680} onClose={onClose} footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!sel.size} onClick={() => onPick([...sel])}>Add {sel.size || ""}</button></>}>
      <div className="flex gap-2 mb-3">
        <input autoFocus className="input flex-1" placeholder="Search by title, author or file name" aria-label="Search the library" value={text} onChange={(e) => setText(e.target.value)} />
        <select className="input w-auto max-w-[220px]" aria-label="Project" value={project} onChange={(e) => setProject(e.target.value)}><option value="">All projects</option>{boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
      </div>
      <div className="border-t border-line max-h-[46vh] overflow-auto" data-picker>
        {rows.map((d) => (
          <label key={d.id} className="flex items-baseline gap-2.5 py-1.5 border-b border-line hover:bg-wash cursor-pointer">
            <input type="checkbox" checked={sel.has(d.id)} onChange={(e) => setSel((old) => { const n = new Set(old); e.target.checked ? n.add(d.id) : n.delete(d.id); return n; })} />
            <span className="flex-1 min-w-0 truncate"><span className="font-serif">{docTitle(d)}</span> <span className="text-muted">{cite(d)}</span></span>
            <span className="mono text-muted">{TYPE_LABEL[d.doc_type]}</span>
          </label>
        ))}
        {data && rows.length === 0 && <p className="p-4 text-muted">No further documents match.</p>}
        <ListHint data={data} />
      </div>
    </Modal>
  );
}
