// Research Projects: list, and one workspace per project with editable sections, literature, notes,
// tasks, quotations and the Export Research Context package.
import { useEffect, useState } from "react";
import { api, cite, docTitle, fmtDate, KIND_LABEL, pagePlace, TYPE_LABEL, type Annotation, type Doc, type NoteRow, type PCollectionRow, type PrecedentRow, type Project, type ProjectRow, type Section } from "../api";
import { href, nav, useApp } from "../store";
import { ListHint, AutoTextarea, copyText, download, Empty, ErrorNote, Icon, IconBtn, Inline, Menu, Modal, PageHeader, useDebounced, useLoad } from "../ui";
import { RecoveredBar, SaveLabel, useAutosave } from "../autosave";
import { Markdown } from "../markdown";
import { AddTask, TaskList } from "./Tasks";
import WorkingDocs from "./WorkingDocs";
import Findings from "./Synthesis";

const STATUS: Record<string, string> = { active: "Active", paused: "Paused", archived: "Archived" };

export default function Projects() {
  const { route } = useApp();
  const id = route.parts[1] ? Number(route.parts[1]) : null;
  return id ? <Workspace key={id} id={id} tab={route.parts[2] || "workspace"} /> : <ProjectList />;
}

function ProjectList() {
  const { fail, prompt, reload: reloadBoot } = useApp();
  const { data, error, reload } = useLoad<ProjectRow[]>(() => api.get("/projects"), []);
  const create = async () => {
    const name = await prompt({ title: "New research project", label: "Project name", confirm: "Create project" });
    if (!name?.trim()) return;
    try { const p = await api.post<Project>("/projects", { name: name.trim() }); reloadBoot(); reload(); nav("projects/" + p.id); } catch (e) { fail(e); }
  };
  return (
    <>
      <PageHeader kicker="03 · Research Projects" title="Projects" right={<button className="btn-primary" onClick={create}><Icon name="plus" size={12} /> New project</button>} />
      <div className="flex-1 overflow-auto px-6 py-5">
        {error && <ErrorNote text={error} />}
        {data && data.length === 0 && <Empty title="No projects yet">Create a project to collect its literature, notes and tasks in one place.</Empty>}
        <div className="max-w-[980px] border-t border-line">
          {data?.map((p, i) => (
            <a key={p.id} href={href("projects/" + p.id)} data-project={p.id} className="grid grid-cols-[44px_1fr_auto] gap-4 py-4 border-b border-line hover:bg-paper px-2 -mx-2">
              <span className="label pt-1">{String(i + 1).padStart(2, "0")}</span>
              <span>
                <span className="block h-serif text-[19px] leading-snug">{p.name}</span>
                {p.subtitle && <span className="block text-muted">{p.subtitle}</span>}
              </span>
              <span className="mono text-muted text-right whitespace-nowrap">
                {p.status !== "active" && <span className="chip mr-2">{STATUS[p.status]}</span>}
                {p.n_docs} sources · {p.n_notes} notes · {p.n_tasks} open tasks<br />changed {fmtDate(p.updated_at)}
              </span>
            </a>
          ))}
        </div>
      </div>
    </>
  );
}

const TABS = [["workspace", "Workspace"], ["literature", "Literature"], ["precedents", "Precedents"], ["findings", "Findings"], ["working", "Working Documents"], ["notes", "Notes"], ["tasks", "Tasks"], ["timeline", "Timeline"], ["quotations", "Quotations"], ["export", "Export Research Context"]] as const;

function Workspace({ id, tab }: { id: number; tab: string }) {
  const { fail, confirm, reload: reloadBoot, toast } = useApp();
  const { data: p, error, set, reload } = useLoad<Project>(() => api.get("/projects/" + id), [id]);
  if (error) return <ErrorNote text={error} />;
  if (!p) return <div className="p-6 label">Loading</div>;
  const patch = async (body: Record<string, unknown>, boot = false) => {
    try { set(await api.patch<Project>("/projects/" + id, body)); if (boot) reloadBoot(); } catch (e) { fail(e); }
  };
  const remove = async () => {
    if (!(await confirm({ title: `Delete the project “${p.name}”?`, body: "The project workspace and its section texts are deleted. Its documents, notes and annotations stay in the library; its tasks lose their project.", confirm: "Delete project", danger: true }))) return;
    try { await api.del("/projects/" + id); reloadBoot(); nav("projects"); toast("Project deleted.", "ok"); } catch (e) { fail(e); }
  };
  return (
    <>
      <header className="px-6 pt-5 border-b border-line shrink-0">
        <div className="flex items-center gap-2 label mb-1"><a href={href("projects")} className="hover:text-ink">03 · Research Projects</a><span>/</span><span>{STATUS[p.status]}</span></div>
        <div className="flex items-start gap-4">
          <div className="flex-1 min-w-0">
            <Inline className="h-serif text-[24px] leading-tight" label="Project name" value={p.name} onSave={(v) => v.trim() && patch({ name: v.trim() }, true)} />
            <Inline className="text-muted" label="Subtitle" placeholder="Add a subtitle" value={p.subtitle} onSave={(v) => patch({ subtitle: v }, true)} />
          </div>
          <Menu align="right" title="Project actions" button={<>{STATUS[p.status]} <Icon name="chevD" size={10} /></>} items={[
            ...Object.entries(STATUS).map(([k, v]) => ({ label: v, checked: p.status === k, onClick: () => patch({ status: k }, true) })),
            { sep: true, label: "" }, { label: "Delete project…", danger: true, onClick: remove },
          ]} />
        </div>
        <nav className="flex mt-3 -mb-px">
          {TABS.map(([k, l]) => {
            const n = k === "literature" ? p.documents.length : k === "notes" ? p.notes.length : k === "tasks" ? p.tasks.filter((t) => !t.done).length : k === "quotations" ? p.quotes : null;
            return <a key={k} href={href(`projects/${id}/${k}`)} className={"tab flex items-center gap-1.5 " + (tab === k ? "tab-on" : "")}>{l}{n != null && <span className="text-muted">{n}</span>}</a>;
          })}
        </nav>
      </header>
      <div className={"flex-1 min-h-0 " + (tab === "working" || tab === "findings" ? "overflow-hidden" : "overflow-auto")}>
        {tab === "working" && <WorkingDocs projectId={id} />}
        {tab === "findings" && <Findings projectId={id} />}
        {tab === "workspace" && <><Sections p={p} save={async (sections) => { const x = await api.patch<Project>("/projects/" + id, { sections }); set((cur) => (cur ? { ...cur, sections: x.sections, updated_at: x.updated_at } : cur)); }} /><Connections id={id} /></>}
        {tab === "timeline" && <ProjectTimeline id={id} />}
        {tab === "literature" && <Literature p={p} patch={patch} />}
        {tab === "precedents" && <ProjectPrecedents id={id} />}
        {tab === "notes" && <ProjectNotes p={p} patch={patch} reload={reload} />}
        {tab === "tasks" && <div className="max-w-[920px] px-6 py-5"><div className="mb-6"><AddTask projectId={id} onAdded={reload} /></div>{p.tasks.length === 0 ? <Empty title="No tasks in this project" /> : <TaskList tasks={p.tasks} reload={reload} showProject={false} />}</div>}
        {tab === "quotations" && <ProjectQuotes id={id} />}
        {tab === "export" && <ExportContext p={p} />}
      </div>
    </>
  );
}

// ---------- connections between projects

interface ProjectLink { id: number; note: string; project_id: number; name: string; subtitle: string; status: string; shared_documents: number; shared_precedents: number }

function Connections({ id }: { id: number }) {
  const { boot, fail, confirm } = useApp();
  const { data, set, reload } = useLoad<ProjectLink[]>(() => api.get(`/projects/${id}/links`), [id]);
  const [other, setOther] = useState("");
  const linked = new Set((data || []).map((l) => l.project_id));
  const free = boot.projects.filter((p) => p.id !== id && !linked.has(p.id));
  const add = () => other && api.post<ProjectLink[]>(`/projects/${id}/links`, { project_id: Number(other) }).then((l) => { set(l); setOther(""); }).catch(fail);
  const remove = async (l: ProjectLink) => {
    if (!(await confirm({ title: `Remove the connection to “${l.name}”?`, body: "Only the connection and its note are removed. Both projects stay as they are.", confirm: "Remove connection", danger: true }))) return;
    api.del("/project-links/" + l.id).then(reload).catch(fail);
  };
  return (
    <section className="max-w-[820px] px-6 pb-8" data-connections>
      <div className="flex items-center justify-between min-h-9 border-b border-ink/70 mb-1 gap-3">
        <h2 className="h-serif text-[18px]">Connected projects</h2>
        {free.length > 0 && (
          <div className="flex items-center gap-1.5">
            <select className="input w-auto max-w-[260px]" aria-label="Project to connect" value={other} onChange={(e) => setOther(e.target.value)}>
              <option value="">Choose a project</option>{free.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
            <button className="btn" disabled={!other} onClick={add}><Icon name="link" size={12} /> Connect</button>
          </div>
        )}
      </div>
      {data && data.length === 0 && <p className="text-muted py-2">No connections yet. Connect this project to another one and note in your own words how they relate. The connection also appears in the other project.</p>}
      {data?.map((l) => (
        <div key={l.id} className="group grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 py-3 border-b border-line" data-link={l.project_id}>
          <div className="min-w-0">
            <a className="h-serif text-[16px] hover:text-accent" href={href("projects/" + l.project_id)}>{l.name}</a>
            {l.status !== "active" && <span className="chip ml-2">{STATUS[l.status]}</span>}
            <Inline multiline label="How the projects relate" className="text-[13px]" placeholder="Note how the two projects relate" value={l.note} onSave={(v) => api.patch("/project-links/" + l.id, { note: v }).then(reload).catch(fail)} />
          </div>
          <div className="flex items-start gap-2">
            <span className="mono text-muted text-[11px] text-right whitespace-nowrap pt-1" title="Counted from the library documents and precedents assigned to both projects">{l.shared_documents} shared source{l.shared_documents === 1 ? "" : "s"}<br />{l.shared_precedents} shared precedent{l.shared_precedents === 1 ? "" : "s"}</span>
            <IconBtn icon="x" title="Remove this connection (both projects stay)" className="opacity-0 group-hover:opacity-100 focus:opacity-100" onClick={() => remove(l)} />
          </div>
        </div>
      ))}
    </section>
  );
}

// ---------- timeline of dated records

interface TimelineEvent { date: string; kind: string; title: string; ref: "task" | "publication" | "interview"; ref_id: number; done: number; detail: string }
const EVENT_LABEL: Record<string, string> = { milestone: "Milestone", deadline: "Deadline", submission_deadline: "Submission deadline", submitted: "Submitted", published: "Published", interview: "Interview" };

function ProjectTimeline({ id }: { id: number }) {
  const { data, error } = useLoad<{ events: TimelineEvent[]; undated_milestones: number }>(() => api.get(`/projects/${id}/timeline`), [id]);
  const d = new Date();
  const today = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  if (error) return <ErrorNote text={error} />;
  const events = data?.events || [];
  const years = [...new Set(events.map((e) => e.date.slice(0, 4)))];
  const firstFuture = events.findIndex((e) => e.date >= today);
  const link = (e: TimelineEvent) => e.ref === "task" ? href(`projects/${id}/tasks`) : e.ref === "publication" ? href("publications/" + e.ref_id) : href("interviews/" + e.ref_id);
  return (
    <div className="max-w-[820px] px-6 py-5" data-project-timeline>
      <p className="text-muted mb-4">Built only from dates you have already recorded: tasks of kind milestone or deadline, the deadlines and dates of this project's publications, and the dates of its interviews. Nothing is estimated.</p>
      {data && events.length === 0 && <Empty title="Nothing dated yet">Give a milestone or deadline a due date under Tasks, link a publication with a deadline to this project, or date an interview.</Empty>}
      {years.map((y) => (
        <section key={y} className="grid grid-cols-[64px_minmax(0,1fr)] gap-x-4 border-t border-ink/70 pt-2 mb-5" data-year={y}>
          <div className="h-serif text-[18px]">{y}</div>
          <div>
            {events.map((e, i) => e.date.slice(0, 4) !== y ? null : (
              <div key={i}>
                {i === firstFuture && <div className="flex items-center gap-2 my-1" data-today><span className="label text-accent">Today, {fmtDate(today)}</span><span className="flex-1 border-t border-accent" /></div>}
                <a href={link(e)} data-event={e.kind} className="flex items-baseline gap-3 py-1.5 border-b border-line hover:bg-wash">
                  <span className="mono w-[92px] shrink-0">{fmtDate(e.date)}</span>
                  <span className={"label w-[150px] shrink-0 " + (!e.done && e.date < today ? "text-accent2" : "")}>{EVENT_LABEL[e.kind] || e.kind}{!e.done && e.date < today ? " · passed" : ""}</span>
                  <span className={"flex-1 min-w-0 font-serif text-[14.5px] " + (e.ref === "task" && e.done ? "line-through text-muted" : "")}>{e.title}</span>
                  {e.detail && <span className="mono text-muted text-[11px] truncate max-w-[220px]">{e.ref === "interview" ? "participant " + e.detail : e.detail}</span>}
                </a>
              </div>
            ))}
          </div>
        </section>
      ))}
      {data && events.length > 0 && firstFuture < 0 && <div className="flex items-center gap-2" data-today><span className="label text-accent">Today, {fmtDate(today)}</span><span className="flex-1 border-t border-accent" /></div>}
      {data && data.undated_milestones > 0 && <p className="mono text-muted mt-3" data-undated>{data.undated_milestones} milestone{data.undated_milestones === 1 ? "" : "s"} or deadline{data.undated_milestones === 1 ? "" : "s"} of this project without a date not shown</p>}
    </div>
  );
}

// ---------- editable sections

function Sections({ p, save }: { p: Project; save: (s: Section[]) => Promise<unknown> }) {
  const { confirm } = useApp();
  const [secs, setSecs] = useState<Section[]>(p.sections);
  const [base] = useState<Section[]>(p.sections);          // what the server held when this editor opened
  const [editing, setEditing] = useState<number | null>(null);
  // Saved after a pause in typing, when another tab or page is opened, and when the window is hidden or closed.
  // "Saved" is shown only after the server answered; a failed save is shown and tried again (autosave.tsx).
  const auto = useAutosave(`project-sections:${p.id}`, secs, base, save, { label: `Section texts of \u201c${p.name}\u201d`, ms: 700 });
  const change = (next: Section[]) => setSecs(next);
  const move = (i: number, d: number) => { const j = i + d; if (j < 0 || j >= secs.length) return; const n = [...secs]; [n[i], n[j]] = [n[j], n[i]]; change(n); setEditing(null); };
  return (
    <div className="max-w-[820px] px-6 py-5" data-sections>
      <RecoveredBar a={auto} onRestore={(v) => setSecs(v)} describe={(v) => `(${v.length} sections)`} />
      <div className="flex justify-end mb-1"><SaveLabel a={auto} /></div>
      {secs.map((s, i) => (
        <section key={i} className="grid grid-cols-[44px_1fr] gap-4 py-4 border-t border-line group" data-section={i}>
          <div className="label pt-1">{String(i + 1).padStart(2, "0")}</div>
          <div className="min-w-0">
            <div className="flex items-center gap-1">
              <input className="flex-1 bg-transparent h-serif text-[18px] focus:outline-none border-b border-transparent focus:border-accent" aria-label="Section title" value={s.title} onChange={(e) => change(secs.map((x, k) => (k === i ? { ...x, title: e.target.value } : x)))} />
              <div className="flex opacity-0 group-hover:opacity-100 focus-within:opacity-100">
                <IconBtn icon={editing === i ? "check" : "edit"} title={editing === i ? "Finish editing" : "Edit text"} onClick={() => setEditing(editing === i ? null : i)} />
                <IconBtn icon="up" title="Move section up" disabled={i === 0} onClick={() => move(i, -1)} />
                <IconBtn icon="down" title="Move section down" disabled={i === secs.length - 1} onClick={() => move(i, 1)} />
                <IconBtn icon="trash" title="Remove section" onClick={async () => { if (!s.body.trim() || await confirm({ title: `Remove the section “${s.title}”?`, body: "Its text is deleted.", confirm: "Remove", danger: true })) { change(secs.filter((_, k) => k !== i)); setEditing(null); } }} />
              </div>
            </div>
            {editing === i ? (
              <AutoTextarea autoFocus className="input mt-2 font-mono text-[13px] leading-[1.7] min-h-[120px]" aria-label={`Text of ${s.title}`} placeholder="Write in Markdown" value={s.body}
                onChange={(e) => change(secs.map((x, k) => (k === i ? { ...x, body: e.target.value } : x)))} />
            ) : s.body.trim() ? (
              <div className="mt-2 cursor-text" onDoubleClick={() => setEditing(i)} title="Double-click to edit"><Markdown source={s.body} /></div>
            ) : (
              <button className="mt-1 text-muted hover:text-ink" onClick={() => setEditing(i)}>Write this section</button>
            )}
          </div>
        </section>
      ))}
      <div className="border-t border-line pt-3">
        <button className="btn" onClick={() => { change([...secs, { title: "New section", body: "" }]); setEditing(secs.length); }}><Icon name="plus" size={12} /> Add section</button>
      </div>
    </div>
  );
}

// ---------- literature

function Literature({ p, patch }: { p: Project; patch: (b: Record<string, unknown>) => Promise<void> }) {
  const [picking, setPicking] = useState(false);
  return (
    <div className="px-6 py-5">
      <div className="flex items-center gap-1.5 mb-3">
        <button className="btn-primary" onClick={() => setPicking(true)}><Icon name="plus" size={12} /> Add documents</button>
        <a className="btn" href={href("library", { project: p.id })}>Open in library</a>
        <div className="flex-1" />
        <button className="btn" disabled={!p.documents.length} onClick={() => download(`/api/export/bibtex?project=${p.id}`)}>BibTeX</button>
        <button className="btn" disabled={!p.documents.length} onClick={() => download(`/api/export/ris?project=${p.id}`)}>RIS</button>
      </div>
      {p.documents.length === 0 ? <Empty title="No literature in this project yet">Add documents from your library. A document can belong to several projects; nothing is copied.</Empty> : (
        <table className="w-full border-collapse text-[12.5px]" data-literature>
          <thead><tr className="label text-left border-b border-line"><th className="font-normal h-7 w-[26%]">Author</th><th className="font-normal w-12">Year</th><th className="font-normal">Title</th><th className="font-normal w-32">Type</th><th className="w-8" /></tr></thead>
          <tbody>
            {p.documents.map((d) => (
              <tr key={d.id} className="border-b border-line hover:bg-wash align-baseline group">
                <td className="py-1.5 pr-3">{d.authors || <span className="text-muted">Unknown author</span>}</td>
                <td className="mono pr-3">{d.year}</td>
                <td className="pr-3"><a className="font-serif text-[13.5px] hover:text-accent" href={href("read/" + d.id)}>{docTitle(d)}</a>{d.status === "missing" && <span className="text-accent2"> · file missing</span>}</td>
                <td className="text-muted">{TYPE_LABEL[d.doc_type] || d.doc_type}</td>
                <td><IconBtn icon="x" title="Remove from this project (the document stays in the library)" className="opacity-0 group-hover:opacity-100 focus:opacity-100" onClick={() => patch({ remove_documents: [d.id] })} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {picking && <DocPicker exclude={p.documents.map((d) => d.id)} onClose={() => setPicking(false)} onPick={async (ids) => { await patch({ add_documents: ids }); setPicking(false); }} />}
    </div>
  );
}

function DocPicker({ exclude, onClose, onPick }: { exclude: number[]; onClose: () => void; onPick: (ids: number[]) => void }) {
  const [text, setText] = useState("");
  const dq = useDebounced(text, 200);
  const [sel, setSel] = useState<Set<number>>(new Set());
  const { data } = useLoad<{ items: Doc[]; total: number }>(() => api.get("/documents", { q: dq, limit: 60, sort: dq ? "title" : "added", dir: dq ? "asc" : "desc" }), [dq]);
  return (
    <Modal title="Add documents to the project" onClose={onClose} width={640}
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!sel.size} onClick={() => onPick([...sel])}>Add {sel.size || ""}</button></>}>
      <input autoFocus className="input mb-3" placeholder="Search the library by title, author or file name" aria-label="Search the library" value={text} onChange={(e) => setText(e.target.value)} />
      <div className="border-t border-line max-h-[46vh] overflow-auto" data-picker>
        {data?.items.filter((d) => !exclude.includes(d.id)).map((d) => (
          <label key={d.id} className="flex items-baseline gap-2.5 py-1.5 border-b border-line hover:bg-wash cursor-pointer">
            <input type="checkbox" checked={sel.has(d.id)} onChange={(e) => { const n = new Set(sel); e.target.checked ? n.add(d.id) : n.delete(d.id); setSel(n); }} />
            <span className="flex-1 min-w-0 truncate"><span className="font-serif">{docTitle(d)}</span> <span className="text-muted">{cite(d)}</span></span>
            <span className="mono text-muted">{TYPE_LABEL[d.doc_type]}</span>
          </label>
        ))}
        {data && data.items.length === 0 && <p className="p-4 text-muted">No documents match.</p>}
        <ListHint data={data} />
      </div>
    </Modal>
  );
}

// ---------- precedents

function ProjectPrecedents({ id }: { id: number }) {
  const { data } = useLoad<{ items: PrecedentRow[] }>(() => api.get("/precedents", { project: id }), [id]);
  const { data: colls } = useLoad<PCollectionRow[]>(() => api.get("/precedent-collections"), []);
  const mine = (colls || []).filter((c) => c.project_id === id);
  return (
    <div className="px-6 py-5 max-w-[1100px]" data-project-precedents>
      <div className="flex gap-1.5 mb-4">
        <a className="btn-primary" href={href("precedents", { project: id })}>Open in the precedent archive</a>
        {data && data.items.length > 1 && <a className="btn" href={href("precedents/compare", { ids: data.items.map((p) => p.id).join(",") })}>Compare all side by side</a>}
      </div>
      {mine.length > 0 && <div className="mb-5"><div className="label mb-1">Collections of this project</div>{mine.map((c) => <a key={c.id} className="block font-serif text-[15px] hover:text-accent" href={href("precedents/collections/" + c.id)}>{c.name} <span className="mono text-muted text-[11px]">{c.n_precedents} precedents · {c.n_questions} questions</span></a>)}</div>}
      {data && data.items.length === 0 ? <Empty title="No precedents in this project yet">Open a precedent and tick this project in its side column, or create one from the archive.</Empty> : (
        <div className="grid gap-x-5 gap-y-6" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))" }}>
          {data?.items.map((p) => (
            <a key={p.id} href={href("precedents/" + p.id)} className="block group">
              <div className="aspect-[4/3] bg-paper border border-line group-hover:border-muted overflow-hidden flex items-center justify-center">{p.cover ? <img src={p.cover} alt="" loading="lazy" className="w-full h-full object-cover" /> : <span className="label">No image yet</span>}</div>
              <div className="h-serif text-[15px] mt-1.5">{p.name}</div>
              <div className="mono text-muted text-[10.5px] uppercase">{[p.architect, p.location, p.year].filter(Boolean).join(" · ")}</div>
            </a>
          ))}
        </div>
      )}
    </div>
  );
}

// ---------- notes

function ProjectNotes({ p, patch, reload }: { p: Project; patch: (b: Record<string, unknown>) => Promise<void>; reload: () => void }) {
  const { fail } = useApp();
  const [picking, setPicking] = useState(false);
  const create = async () => {
    try { const n = await api.post("/notes", { title: "", kind: "idea", projects: [p.id] }); reload(); nav("notes/" + n.id, { project: p.id }); } catch (e) { fail(e); }
  };
  return (
    <div className="max-w-[860px] px-6 py-5">
      <div className="flex gap-1.5 mb-3">
        <button className="btn-primary" onClick={create}><Icon name="plus" size={12} /> New note in this project</button>
        <button className="btn" onClick={() => setPicking(true)}>Add existing notes</button>
      </div>
      {p.notes.length === 0 ? <Empty title="No notes in this project yet" /> : p.notes.map((n) => (
        <div key={n.id} className="flex items-start gap-3 py-2.5 border-b border-line group">
          <a className="flex-1 min-w-0 hover:text-accent" href={href("notes/" + n.id, { project: p.id })}>
            <div className="font-serif text-[15px]">{n.title || "Untitled note"}</div>
            {n.excerpt && <div className="text-muted text-[12px] line-clamp-2">{n.excerpt}</div>}
          </a>
          <span className={"mono whitespace-nowrap " + (n.kind === "ai" && !n.verified ? "text-accent2" : "text-muted")}>{KIND_LABEL[n.kind]}{n.kind === "ai" && !n.verified ? " · unverified" : ""} · {fmtDate(n.updated_at)}</span>
          <IconBtn icon="x" title="Remove from this project (the note is kept)" className="opacity-0 group-hover:opacity-100 focus:opacity-100" onClick={() => patch({ remove_notes: [n.id] })} />
        </div>
      ))}
      {picking && <NotePicker exclude={p.notes.map((n) => n.id)} onClose={() => setPicking(false)} onPick={async (ids) => { await patch({ add_notes: ids }); setPicking(false); }} />}
    </div>
  );
}

function NotePicker({ exclude, onClose, onPick }: { exclude: number[]; onClose: () => void; onPick: (ids: number[]) => void }) {
  const [text, setText] = useState("");
  const dq = useDebounced(text, 200);
  const [sel, setSel] = useState<Set<number>>(new Set());
  const { data } = useLoad<NoteRow[]>(() => api.get("/notes", { q: dq, limit: 80 }), [dq]);
  return (
    <Modal title="Add existing notes" onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!sel.size} onClick={() => onPick([...sel])}>Add {sel.size || ""}</button></>}>
      <input autoFocus className="input mb-3" placeholder="Search notes" aria-label="Search notes" value={text} onChange={(e) => setText(e.target.value)} />
      <div className="border-t border-line max-h-[46vh] overflow-auto">
        {data?.filter((n) => !exclude.includes(n.id)).map((n) => (
          <label key={n.id} className="flex items-baseline gap-2.5 py-1.5 border-b border-line hover:bg-wash cursor-pointer">
            <input type="checkbox" checked={sel.has(n.id)} onChange={(e) => { const s = new Set(sel); e.target.checked ? s.add(n.id) : s.delete(n.id); setSel(s); }} />
            <span className="flex-1 truncate font-serif">{n.title || n.excerpt || "Untitled note"}</span>
            <span className="mono text-muted">{KIND_LABEL[n.kind]}</span>
          </label>
        ))}
      </div>
    </Modal>
  );
}

// ---------- quotations

function ProjectQuotes({ id }: { id: number }) {
  const { data, error } = useLoad<Annotation[]>(() => api.get("/annotations", { project: id, kind: "quote,highlight,region", limit: 20000 }), [id]);
  if (error) return <ErrorNote text={error} />;
  return (
    <div className="max-w-[860px] px-6 py-5">
      <div className="flex justify-end mb-2"><button className="btn" disabled={!data?.length} onClick={() => download(`/api/export/annotations?format=md&project=${id}`)}><Icon name="download" size={12} /> Export</button></div>
      {data && data.length === 0 && <Empty title="No quotations yet">Quotations and highlights made in this project's documents appear here with their pages.</Empty>}
      {data?.map((a) => (
        <div key={a.id} className="py-3 border-b border-line">
          {a.image && <img src={a.image} alt="Captured region" className="max-h-48 border border-line mb-2" />}
          {a.text && <blockquote className="font-serif text-[15px] leading-relaxed border-l-2 border-accent2 pl-3">“{a.text}”</blockquote>}
          {a.comment && <p className="pl-3.5 mt-1"><span className="label mr-1.5">My comment</span>{a.comment}</p>}
          <div className="mono text-muted mt-1.5 pl-3.5">
            <a className="hover:text-accent" href={href("read/" + a.doc_id, { page: a.page_index + 1, ann: a.id })}>{cite({ authors: a.doc_authors, year: a.doc_year }) || docTitle({ title: a.doc_title })}</a> · {pagePlace(a, true)}
            {a.printed_page && <> · printed p. {a.printed_page} <span className={a.printed_verified ? "" : "text-accent2"}>({a.printed_verified ? "verified" : "unverified"})</span></>}
          </div>
        </div>
      ))}
    </div>
  );
}

// ---------- Export Research Context

function ExportContext({ p }: { p: Project }) {
  const { fail, toast } = useApp();
  const [fmt, setFmt] = useState<"md" | "txt" | "json">("md");
  const [text, setText] = useState<string | null>(null);
  useEffect(() => {
    setText(null);
    api.get<{ text: string }>("/export/context", { project: p.id, format: fmt }).then((r) => setText(r.text)).catch(fail);
  }, [p.id, fmt, p.updated_at, fail]);
  const words = text ? text.split(/\s+/).filter(Boolean).length : 0;
  return (
    <div className="px-6 py-5 max-w-[980px]" data-context>
      <p className="font-serif text-[15px] leading-relaxed max-w-[68ch] mb-4">
        The whole project as one package: background, sources, exact quotations with pages, literature review entries, precedents, notes and bibliography. Copy it and paste it into ChatGPT, Claude or NotebookLM yourself. Nothing is sent anywhere by Research Workspace.
      </p>
      <p className="mb-4"><a className="btn" href={href("context", { project: p.id })}>Choose exactly what to include…</a></p>
      <div className="flex items-center gap-1.5 mb-3">
        <div className="flex border border-line rounded overflow-hidden">
          {(["md", "txt", "json"] as const).map((f) => <button key={f} aria-pressed={fmt === f} className={"h-7 px-3 text-[12px] " + (fmt === f ? "bg-accent text-paper" : "bg-paper hover:bg-wash")} onClick={() => setFmt(f)}>{f === "md" ? "Markdown" : f === "txt" ? "Plain text" : "JSON"}</button>)}
        </div>
        <button className="btn-primary" disabled={!text} onClick={async () => (await copyText(text || "")) ? toast("Research context copied to the clipboard.", "ok") : toast("Copying was blocked by the browser. Use Download instead.", "error")}><Icon name="copy" size={12} /> Copy Research Context</button>
        <button className="btn" onClick={() => download(`/api/export/context?project=${p.id}&format=${fmt}&download=1`)}><Icon name="download" size={12} /> Download</button>
        <button className="btn" onClick={() => download(`/api/export/bibtex?project=${p.id}`)}>BibTeX</button>
        <button className="btn" onClick={() => download(`/api/export/annotations?format=csv&project=${p.id}`)}>Quotations CSV</button>
        <div className="flex-1" />
        <span className="mono text-muted">{text ? `${words} words · ${text.length} characters` : "…"}</span>
      </div>
      <pre className="border border-line bg-paper p-4 font-mono text-[12px] leading-relaxed whitespace-pre-wrap max-h-[62vh] overflow-auto" data-context-text>{text ?? "Preparing"}</pre>
    </div>
  );
}
