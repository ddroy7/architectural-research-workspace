// Publications: your own papers, presentations, proposals, posters and thesis chapters, with status, venue,
// deadlines, co-authors and linked files. Records only. Nothing is ever submitted or published from here.
import { useState } from "react";
import { api, cite, docTitle, fmtDate, PUB_KIND, PUB_STATUS, TYPE_LABEL, type Doc, type Publication, type PublicationRow } from "../api";
import { href, nav, useApp } from "../store";
import { ListHint, download, Empty, ErrorNote, Field, Icon, IconBtn, Inline, Menu, Modal, PageHeader, useDebounced, useLoad } from "../ui";

const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const OPEN = ["draft", "revision"];
const ROLE_LABEL: Record<string, [string, string]> = {
  source: ["Source literature", "Books and papers from your library that this output builds on."],
  draft: ["Draft files", "Manuscript files that sit in a connected research folder."],
  presentation: ["Presentation files", "Slides, posters and handouts in a connected research folder."],
};

export default function Publications() {
  const { route } = useApp();
  return route.parts[1] ? <Detail key={route.parts[1]} id={Number(route.parts[1])} /> : <List />;
}

function List() {
  const { route, boot, fail } = useApp();
  const q = route.query;
  const { data, error } = useLoad<PublicationRow[]>(() => api.get("/publications", { kind: q.kind, project: q.project }), [q.kind, q.project]);
  const [creating, setCreating] = useState(false);
  const [f, setF] = useState({ title: "", kind: "paper", project: "" });
  const setQ = (patch: Record<string, unknown>) => nav("publications", { ...q, ...patch });
  const t = today();
  return (
    <>
      <PageHeader kicker="10 · Publications" title="Publications and academic outputs"
        right={<>
          <Menu align="right" title="Export" button={<><Icon name="download" size={12} /> Export <Icon name="chevD" size={10} /></>} items={[{ label: "List as Markdown", onClick: () => download("/api/export/publications?format=md&download=1") }, { label: "List as CSV", onClick: () => download("/api/export/publications?format=csv&download=1") }]} />
          <button className="btn-primary" onClick={() => setCreating(true)}><Icon name="plus" size={12} /> New output</button>
        </>} />
      <div className="flex items-center gap-2 px-6 h-11 border-b border-line shrink-0">
        <select className="input w-auto" aria-label="Kind" value={q.kind || ""} onChange={(e) => setQ({ kind: e.target.value || undefined })}><option value="">All kinds</option>{Object.entries(PUB_KIND).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <select className="input w-auto max-w-[220px]" aria-label="Project" value={q.project || ""} onChange={(e) => setQ({ project: e.target.value || undefined })}><option value="">All projects</option>{boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
        <span className="text-muted text-[12px] ml-auto">Records only. Research Workspace never submits or publishes anything.</span>
      </div>
      <div className="flex-1 overflow-auto px-6 py-5">
        {error && <ErrorNote text={error} />}
        {data && data.length === 0 && <Empty title="No outputs recorded yet">Add a paper, presentation, proposal, poster or thesis chapter you are working on or have finished.</Empty>}
        <div className="max-w-[1040px]">
          {Object.entries(PUB_STATUS).map(([key, label]) => {
            const rows = (data || []).filter((p) => p.status === key);
            if (!rows.length) return null;
            return (
              <section key={key} className="mb-7" data-status={key}>
                <div className="flex items-center h-8 border-b border-ink/70"><span className="label text-ink">{label}</span><span className="mono text-muted ml-2">{rows.length}</span></div>
                {rows.map((p) => {
                  const late = p.deadline && OPEN.includes(p.status) && p.deadline < t;
                  return (
                    <a key={p.id} href={href("publications/" + p.id)} data-publication={p.id} className="grid grid-cols-[1fr_auto] gap-4 py-3 border-b border-line hover:bg-paper px-2 -mx-2">
                      <span><span className="block h-serif text-[17px] leading-snug">{p.title}</span><span className="block text-muted">{[PUB_KIND[p.kind], p.venue, p.coauthors && "with " + p.coauthors].filter(Boolean).join(" · ")}</span></span>
                      <span className="mono text-right whitespace-nowrap text-muted">
                        {p.deadline && OPEN.includes(p.status) ? <span className={late ? "text-accent2" : "text-ink"}>deadline {fmtDate(p.deadline)}{late ? " (passed)" : ""}</span> : p.published_on ? `published ${fmtDate(p.published_on)}` : p.submitted_on ? `submitted ${fmtDate(p.submitted_on)}` : ""}
                        <br />{p.n_sources} sources{p.doi ? ` · doi ${p.doi}` : ""}
                      </span>
                    </a>
                  );
                })}
              </section>
            );
          })}
        </div>
      </div>
      {creating && (
        <Modal title="New publication or output" onClose={() => setCreating(false)} footer={<><button className="btn" onClick={() => setCreating(false)}>Cancel</button><button className="btn-primary" disabled={!f.title.trim()} onClick={() => api.post<Publication>("/publications", { title: f.title, kind: f.kind, projects: f.project ? [Number(f.project)] : [] }).then((p) => nav("publications/" + p.id)).catch(fail)}>Create</button></>}>
          <Field label="Title (working title is fine)"><input autoFocus className="input" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Kind"><select className="input" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>{Object.entries(PUB_KIND).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
            <Field label="Research project"><select className="input" value={f.project} onChange={(e) => setF({ ...f, project: e.target.value })}><option value="">None</option>{boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
          </div>
        </Modal>
      )}
    </>
  );
}

function Detail({ id }: { id: number }) {
  const { boot, fail, confirm, toast } = useApp();
  const { data: p, error, set } = useLoad<Publication>(() => api.get("/publications/" + id), [id]);
  const [picking, setPicking] = useState<null | "source" | "draft" | "presentation">(null);
  if (error) return <ErrorNote text={error} />;
  if (!p) return <div className="p-6 label">Loading</div>;
  const patch = (body: Record<string, unknown>) => api.patch<Publication>("/publications/" + id, body).then(set).catch(fail);
  const remove = async () => {
    if (!(await confirm({ title: `Delete the record “${p.title}”?`, body: "Only this record is deleted. Linked files and library documents are not touched.", confirm: "Delete record", danger: true }))) return;
    api.del("/publications/" + id).then(() => { toast("Record deleted.", "ok"); nav("publications"); }).catch(fail);
  };
  const date = (k: "deadline" | "submitted_on" | "published_on", label: string) => (
    <label className="block"><div className="label mb-0.5">{label}</div><input type="date" className="input mono" aria-label={label} value={p[k] || ""} onChange={(e) => patch({ [k]: e.target.value || null })} /></label>
  );
  const late = p.deadline && OPEN.includes(p.status) && p.deadline < today();
  return (
    <>
      <header className="px-6 pt-5 pb-3 border-b border-line shrink-0">
        <div className="label mb-1"><a className="hover:text-ink" href={href("publications")}>10 · Publications</a> / {PUB_KIND[p.kind]}</div>
        <div className="flex items-start gap-3">
          <div className="flex-1 min-w-0"><Inline multiline className="h-serif text-[24px] leading-tight" label="Title" value={p.title} onSave={(v) => v.trim() && patch({ title: v.trim() })} /></div>
          <button className="btn" onClick={() => download(`/api/export/publications?format=bibtex&id=${id}&download=1`)} disabled={!p.documents.source.length}>BibTeX of sources</button>
          <IconBtn icon="trash" title="Delete record" onClick={remove} />
        </div>
      </header>
      <div className="flex-1 overflow-auto" data-publication-detail={id}>
        <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_280px] gap-x-10 px-6 py-5 max-w-[1240px]">
          <div className="min-w-0">
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-x-4 gap-y-3 mb-5">
              <label className="block"><div className="label mb-0.5">Kind</div><select className="input" aria-label="Kind" value={p.kind} onChange={(e) => patch({ kind: e.target.value })}>{Object.entries(PUB_KIND).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
              <label className="block"><div className="label mb-0.5">Status</div><select className="input" aria-label="Status" value={p.status} onChange={(e) => patch({ status: e.target.value })}>{Object.entries(PUB_STATUS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
              <label className="block col-span-2"><div className="label mb-0.5">Venue (journal, conference, institution)</div><Inline className="input" label="Venue" placeholder="Not decided" value={p.venue} onSave={(v) => patch({ venue: v })} /></label>
              <label className="block col-span-2"><div className="label mb-0.5">Co-authors</div><Inline className="input" label="Co-authors" placeholder="None" value={p.coauthors} onSave={(v) => patch({ coauthors: v })} /></label>
              <label className="block"><div className="label mb-0.5">DOI</div><Inline className="input mono" label="DOI" placeholder="When assigned" value={p.doi} onSave={(v) => patch({ doi: v })} /></label>
              <label className="block"><div className="label mb-0.5">Link</div><Inline className="input mono" label="Link" placeholder="URL" value={p.url} onSave={(v) => patch({ url: v })} /></label>
              {date("deadline", "Submission deadline")}{date("submitted_on", "Submitted on")}{date("published_on", "Published or presented on")}
              {late && <div className="self-end text-accent2 mono text-[11px] pb-2">The deadline has passed.</div>}
            </div>
            <label className="block mb-5"><div className="label mb-0.5">Abstract</div><Inline multiline className="font-serif text-[15px] leading-relaxed" label="Abstract" placeholder="Paste or write the abstract" value={p.abstract} onSave={(v) => patch({ abstract: v })} /></label>
            {(Object.keys(ROLE_LABEL) as ("source" | "draft" | "presentation")[]).map((role) => (
              <section key={role} className="mb-6" data-role={role}>
                <div className="flex items-center justify-between h-8 border-b border-ink/70 mb-1">
                  <span><span className="label text-ink">{ROLE_LABEL[role][0]}</span><span className="mono text-muted ml-2">{p.documents[role].length}</span></span>
                  <button className="btn-ghost" onClick={() => setPicking(role)}><Icon name="plus" size={11} /> Link from library</button>
                </div>
                {p.documents[role].length === 0 && <p className="text-muted py-1.5">{ROLE_LABEL[role][1]}</p>}
                {p.documents[role].map((d) => (
                  <div key={d.id} className="group flex items-baseline gap-3 py-1.5 border-b border-line">
                    <a className="flex-1 min-w-0 truncate hover:text-accent" href={href("read/" + d.id)}><span className="font-serif text-[14px]">{docTitle(d)}</span> <span className="text-muted">{cite(d)}</span></a>
                    <span className="mono text-muted">{role === "source" ? TYPE_LABEL[d.doc_type] : "." + d.ext}{d.status === "missing" && <span className="text-accent2"> · file missing</span>}</span>
                    {role !== "source" && d.status === "present" && <button className="label hover:text-ink" onClick={() => api.post(`/documents/${d.id}/open`).catch(fail)}>Open original</button>}
                    <button className="opacity-0 group-hover:opacity-100 focus:opacity-100 text-muted hover:text-accent2" aria-label={`Unlink ${docTitle(d)}`} onClick={() => patch({ remove_documents: [d.id], role })}>×</button>
                  </div>
                ))}
              </section>
            ))}
            <label className="block"><div className="label mb-0.5">Notes (reviews, decisions, things to do)</div><Inline multiline label="Notes" placeholder="Notes" value={p.notes} onSave={(v) => patch({ notes: v })} /></label>
          </div>
          <aside className="xl:border-l xl:border-line xl:pl-6 text-[12.5px] space-y-4">
            <div><div className="label mb-1">Related projects</div>
              {boot.projects.map((pr) => <label key={pr.id} className="flex items-center gap-2"><input type="checkbox" checked={p.projects.includes(pr.id)} onChange={(e) => patch({ projects: e.target.checked ? [...p.projects, pr.id] : p.projects.filter((x) => x !== pr.id) })} /><span className="truncate">{pr.name}</span></label>)}</div>
            <p className="text-muted">This page only keeps track. Submitting to a journal or conference is always done by you, outside Research Workspace.</p>
            <div className="mono text-muted text-[10.5px]">Changed {fmtDate(p.updated_at)}</div>
          </aside>
        </div>
      </div>
      {picking && <Picker title={`Link ${ROLE_LABEL[picking][0].toLowerCase()}`} exclude={p.documents[picking].map((d) => d.id)} onClose={() => setPicking(null)} onPick={(ids) => { const role = picking; setPicking(null); patch({ add_documents: ids, role }); }} />}
    </>
  );
}

function Picker({ title, exclude, onClose, onPick }: { title: string; exclude: number[]; onClose: () => void; onPick: (ids: number[]) => void }) {
  const [text, setText] = useState("");
  const dq = useDebounced(text, 200);
  const [sel, setSel] = useState<Set<number>>(new Set());
  const { data } = useLoad<{ items: Doc[]; total?: number }>(() => api.get("/documents", { q: dq, limit: 100, sort: dq ? "title" : "added", dir: dq ? "asc" : "desc" }), [dq]);
  const rows = data?.items.filter((d) => !exclude.includes(d.id)) || [];
  return (
    <Modal title={title} width={660} onClose={onClose} footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!sel.size} onClick={() => onPick([...sel])}>Link {sel.size || ""}</button></>}>
      <input autoFocus className="input mb-3" placeholder="Search the library by title, author or file name" aria-label="Search the library" value={text} onChange={(e) => setText(e.target.value)} />
      <div className="border-t border-line max-h-[46vh] overflow-auto" data-picker>
        {rows.map((d) => (
          <label key={d.id} className="flex items-baseline gap-2.5 py-1.5 border-b border-line hover:bg-wash cursor-pointer">
            <input type="checkbox" checked={sel.has(d.id)} onChange={(e) => setSel((old) => { const n = new Set(old); e.target.checked ? n.add(d.id) : n.delete(d.id); return n; })} />
            <span className="flex-1 min-w-0 truncate"><span className="font-serif">{docTitle(d)}</span> <span className="text-muted">{cite(d)}</span></span><span className="mono text-muted">.{d.ext}</span>
          </label>
        ))}
        {data && rows.length === 0 && <p className="p-4 text-muted">No further documents match.</p>}
        <ListHint data={data} />
      </div>
    </Modal>
  );
}
