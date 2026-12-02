// Export Research Context: choose exactly what goes into the package you paste into ChatGPT, Claude or
// NotebookLM. Nothing is sent anywhere by the application; you copy or download the text yourself.
import { useEffect, useMemo, useState } from "react";
import { api, cite, docTitle, KIND_LABEL, pagePlace, qs, type Annotation, type Doc, type InterviewRow, type LrMatrixRow, type NoteRow, type PrecedentRow, type Project } from "../api";
import { href, nav, useApp } from "../store";
import { copyText, download, ErrorNote, Icon, Modal, PageHeader, useDebounced, useLoad } from "../ui";

const PARTS: [string, string][] = [
  ["background", "Project background"], ["sources", "Source list"], ["abstracts", "Abstracts"], ["quotes", "Quotations and highlights"],
  ["pages", "Selected source pages (extracted text)"], ["matrices", "Literature review entries"], ["precedents", "Architectural precedents"],
  ["notes", "Notes"], ["bibliography", "Bibliography (BibTeX)"],
];

/** "3, 5-7" -> [3,5,6,7] (PDF page numbers as typed by the user). */
function parsePages(text: string): number[] {
  const out: number[] = [];
  for (const part of text.split(",")) {
    const m = part.trim().match(/^(\d+)(?:\s*-\s*(\d+))?$/);
    if (!m) continue;
    const a = Number(m[1]), b = m[2] ? Number(m[2]) : a;
    for (let i = a; i <= b && i < a + 60; i++) if (i >= 1) out.push(i);
  }
  return out;
}

function Group({ title, count, children, right }: { title: string; count?: string; children: React.ReactNode; right?: React.ReactNode }) {
  const [open, setOpen] = useState(true);
  return (
    <section className="border-b border-line" data-group={title}>
      <div className="flex items-center gap-2 h-9">
        <button className="flex-1 flex items-center gap-2 text-left" aria-expanded={open} onClick={() => setOpen(!open)}>
          <Icon name={open ? "chevD" : "chevR"} size={9} className="text-muted" /><span className="label text-ink">{title}</span>{count && <span className="mono text-muted">{count}</span>}
        </button>
        {right}
      </div>
      {open && <div className="pb-3">{children}</div>}
    </section>
  );
}

export default function ContextBuilder() {
  const { route, boot, fail, toast } = useApp();
  const projectId = route.query.project ? Number(route.query.project) : null;
  const [fmt, setFmt] = useState<"md" | "txt" | "json">("md");
  const [parts, setParts] = useState<Set<string>>(new Set(PARTS.map((p) => p[0])));
  const [docs, setDocs] = useState<Doc[]>([]);
  const [docSel, setDocSel] = useState<Set<number>>(new Set());
  const [pageText, setPageText] = useState<Record<number, string>>({});
  const [quoteOff, setQuoteOff] = useState<Set<number>>(new Set());
  const [notes, setNotes] = useState<{ id: number; title: string; kind: string }[]>([]);
  const [noteSel, setNoteSel] = useState<Set<number>>(new Set());
  const [precSel, setPrecSel] = useState<Set<number>>(new Set());
  const [matSel, setMatSel] = useState<Set<number>>(new Set());
  const [ivSel, setIvSel] = useState<Set<number>>(new Set());
  const [picker, setPicker] = useState<null | "docs" | "notes">(null);
  const [ready, setReady] = useState(false);
  const [text, setText] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const { data: precedents } = useLoad<{ items: PrecedentRow[] }>(() => api.get("/precedents"), []);
  const { data: matrices } = useLoad<LrMatrixRow[]>(() => api.get("/matrices"), []);
  const { data: interviews } = useLoad<InterviewRow[]>(() => api.get("/interviews"), []);
  const { data: anns } = useLoad<Annotation[]>(() => api.get("/annotations", { kind: "quote,highlight,note,region", limit: 5000 }), []);

  // Start from the project's own material, everything ticked. Without a project, start empty.
  useEffect(() => {
    setReady(false);
    if (!projectId) { setDocs([]); setDocSel(new Set()); setNotes([]); setNoteSel(new Set()); setPrecSel(new Set()); setMatSel(new Set()); setReady(true); return; }
    api.get<Project>("/projects/" + projectId).then((p) => {
      setDocs(p.documents); setDocSel(new Set(p.documents.map((d) => d.id)));
      setNotes(p.notes); setNoteSel(new Set(p.notes.map((n) => n.id)));
      setReady(true);
    }).catch(fail);
  }, [projectId, fail]);
  useEffect(() => { if (projectId && precedents) setPrecSel(new Set(precedents.items.filter((p) => p.projects.includes(projectId)).map((p) => p.id))); }, [projectId, precedents]);
  useEffect(() => { if (projectId && matrices) setMatSel(new Set(matrices.filter((m) => m.project_id === projectId).map((m) => m.id))); }, [projectId, matrices]);

  const quotes = useMemo(() => (anns || []).filter((a) => docSel.has(a.doc_id)), [anns, docSel]);
  const pagesParam = useMemo(() => Object.entries(pageText).flatMap(([id, t]) => docSel.has(Number(id)) ? parsePages(t).map((n) => `${id}:${n}`) : []), [pageText, docSel]);
  const query = useMemo(() => ({
    project: parts.has("background") && projectId ? projectId : undefined, explicit: 1, format: fmt,
    ids: [...docSel].join(","), notes: [...noteSel].join(","), precedents: [...precSel].join(","), matrices: [...matSel].join(","),
    parts: [...parts].join(","), pages: pagesParam.join(","), interviews: [...ivSel].join(","),
    quotes: quoteOff.size ? (quotes.filter((a) => !quoteOff.has(a.id)).map((a) => a.id).join(",") || "0") : undefined,
  }), [parts, projectId, fmt, docSel, noteSel, precSel, matSel, ivSel, pagesParam, quoteOff, quotes]);
  const dquery = useDebounced(query, 350);
  useEffect(() => {
    if (!ready) return;
    let live = true;
    api.get<{ text: string }>("/export/context", dquery).then((r) => { if (live) { setText(r.text); setErr(null); } }).catch((e) => live && setErr(e.message));
    return () => { live = false; };
  }, [dquery, ready]);

  const tog = (set: Set<number>, fn: (s: Set<number>) => void, id: number) => { const n = new Set(set); n.has(id) ? n.delete(id) : n.add(id); fn(n); };
  const words = text ? text.split(/\s+/).filter(Boolean).length : 0;
  const url = (extra: Record<string, unknown>) => "/api/export/context" + qs({ ...query, ...extra });

  return (
    <>
      <PageHeader kicker="Export Research Context" title="Research context package"
        sub="Choose what to include, then copy or download. You paste it into ChatGPT, Claude or NotebookLM yourself. Nothing is sent by Research Workspace."
        right={<>
          <button className="btn-primary" disabled={!text} onClick={async () => (await copyText(text || "")) ? toast("Research context copied to the clipboard.", "ok") : toast("Copying was blocked by the browser. Use Download instead.", "error")}><Icon name="copy" size={12} /> Copy Research Context</button>
          <button className="btn" onClick={() => download(url({ download: 1 }))}><Icon name="download" size={12} /> Download</button>
        </>} />
      <div className="flex-1 min-h-0 flex">
        <div className="w-[400px] shrink-0 border-r border-line overflow-y-auto px-5 py-3" data-context-builder>
          <label className="block mb-3"><div className="label mb-1">Research project</div>
            <select className="input" aria-label="Research project" value={projectId || ""} onChange={(e) => nav("context", e.target.value ? { project: e.target.value } : {})}>
              <option value="">No project: build the selection by hand</option>{boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select></label>

          <Group title="Sections">
            {PARTS.map(([k, l]) => <label key={k} className="flex items-center gap-2"><input type="checkbox" checked={parts.has(k)} disabled={k === "background" && !projectId} onChange={() => { const n = new Set(parts); n.has(k) ? n.delete(k) : n.add(k); setParts(n); }} />{l}</label>)}
          </Group>

          <Group title="Books and papers" count={`${docSel.size} of ${docs.length}`} right={<button className="btn-ghost" onClick={() => setPicker("docs")}><Icon name="plus" size={11} /> Add</button>}>
            {docs.length === 0 && <p className="text-muted">No documents chosen. Add them from the library.</p>}
            {docs.map((d) => (
              <div key={d.id} className="py-1" data-ctx-doc={d.id}>
                <label className="flex items-baseline gap-2"><input type="checkbox" checked={docSel.has(d.id)} onChange={() => tog(docSel, setDocSel, d.id)} />
                  <span className="flex-1 min-w-0"><span className="font-serif">{docTitle(d)}</span> <span className="text-muted">{cite(d)}</span></span></label>
                {docSel.has(d.id) && parts.has("pages") && d.ext === "pdf" && (
                  <input className="input mono h-6 mt-1 ml-5 w-[calc(100%-1.25rem)]" aria-label={`PDF pages of ${docTitle(d)} to include as text`} placeholder="Add extracted text of PDF pages, e.g. 3, 5-7" value={pageText[d.id] || ""} onChange={(e) => setPageText({ ...pageText, [d.id]: e.target.value })} />
                )}
              </div>
            ))}
            {pagesParam.length > 40 && <p className="text-accent2 text-[12px]">Only the first 40 pages are included, to keep the package small.</p>}
          </Group>

          <Group title="Quotations" count={`${quotes.length - quotes.filter((a) => quoteOff.has(a.id)).length} of ${quotes.length}`}
            right={quotes.length > 0 ? <button className="btn-ghost" onClick={() => setQuoteOff(quoteOff.size ? new Set() : new Set(quotes.map((a) => a.id)))}>{quoteOff.size ? "All" : "None"}</button> : undefined}>
            {quotes.length === 0 && <p className="text-muted">The chosen documents have no saved quotations, highlights or comments.</p>}
            {quotes.map((a) => (
              <label key={a.id} className="flex items-baseline gap-2 py-0.5" data-ctx-quote={a.id}><input type="checkbox" checked={!quoteOff.has(a.id)} onChange={() => tog(quoteOff, setQuoteOff, a.id)} />
                <span className="flex-1 min-w-0"><span className="font-serif text-[12.5px] line-clamp-2">{a.text ? `“${a.text}”` : a.kind === "region" ? "Captured region" : a.comment}</span>
                  <span className="mono text-[10px] text-muted">{cite({ authors: a.doc_authors, year: a.doc_year }) || docTitle({ title: a.doc_title })} · {pagePlace(a)} · {a.kind}</span></span></label>
            ))}
          </Group>

          <Group title="Literature review entries" count={`${matSel.size} of ${matrices?.length ?? 0}`}>
            {matrices && matrices.length === 0 && <p className="text-muted">No matrices yet. <a className="underline" href={href("review")}>Literature Review</a></p>}
            {matrices?.map((m) => <label key={m.id} className="flex items-baseline gap-2"><input type="checkbox" checked={matSel.has(m.id)} onChange={() => tog(matSel, setMatSel, m.id)} /><span className="flex-1">{m.name}</span><span className="mono text-[10px] text-muted">{m.n_rows} docs</span></label>)}
          </Group>

          <Group title="Architectural precedents" count={`${precSel.size} of ${precedents?.items.length ?? 0}`}>
            {precedents && precedents.items.length === 0 && <p className="text-muted">No precedents yet. <a className="underline" href={href("precedents")}>Precedent archive</a></p>}
            {precedents?.items.map((p) => <label key={p.id} className="flex items-baseline gap-2"><input type="checkbox" checked={precSel.has(p.id)} onChange={() => tog(precSel, setPrecSel, p.id)} /><span className="flex-1">{p.name}</span><span className="mono text-[10px] text-muted">{p.n_answers} answers</span></label>)}
          </Group>

          <Group title="Notes" count={`${noteSel.size} of ${notes.length}`} right={<button className="btn-ghost" onClick={() => setPicker("notes")}><Icon name="plus" size={11} /> Add</button>}>
            {notes.length === 0 && <p className="text-muted">No notes chosen.</p>}
            {notes.map((n) => <label key={n.id} className="flex items-baseline gap-2"><input type="checkbox" checked={noteSel.has(n.id)} onChange={() => tog(noteSel, setNoteSel, n.id)} /><span className="flex-1 truncate">{n.title || "Untitled note"}</span><span className={"mono text-[10px] " + (n.kind === "ai" ? "text-accent2" : "text-muted")}>{KIND_LABEL[n.kind]}</span></label>)}
          </Group>
          <Group title="Interview findings" count={`${ivSel.size} of ${interviews?.length ?? 0}`}>
            <p className="text-muted text-[12px] mb-1">Off by default. Only interviews whose participant has given consent are included, always under the participant code, never with names. Think before pasting interview material into a cloud service.</p>
            {interviews && interviews.length === 0 && <p className="text-muted">No interviews yet.</p>}
            {interviews?.map((i) => <label key={i.id} className={"flex items-baseline gap-2 " + (i.consent === "given" ? "" : "opacity-60")} data-ctx-interview={i.id}><input type="checkbox" checked={ivSel.has(i.id)} onChange={() => tog(ivSel, setIvSel, i.id)} /><span className="flex-1">{i.participant_code || "no code"} · {i.title}</span><span className={"mono text-[10px] " + (i.consent === "given" ? "text-accent" : "text-accent2")}>{i.consent === "given" ? "consent given" : "no consent: left out"}</span></label>)}
          </Group>
          <p className="text-muted text-[12px] mt-3">Knowledge graph relationships are exported from the Knowledge Graph page.</p>
        </div>

        <div className="flex-1 min-w-0 flex flex-col">
          <div className="flex items-center gap-1.5 px-5 h-11 border-b border-line shrink-0">
            <div className="flex border border-line rounded overflow-hidden">
              {([["md", "Markdown"], ["txt", "Plain text"], ["json", "JSON"]] as const).map(([f, l]) => <button key={f} aria-pressed={fmt === f} className={"h-7 px-3 text-[12px] " + (fmt === f ? "bg-accent text-paper" : "bg-paper hover:bg-wash")} onClick={() => setFmt(f)}>{l}</button>)}
            </div>
            <button className="btn" disabled={!docSel.size} onClick={() => download("/api/export/bibtex?ids=" + [...docSel].join(","))}>BibTeX</button>
            <button className="btn" disabled={!docSel.size} onClick={() => download(url({ format: "csv", download: 1 }))}>Sources CSV</button>
            <div className="flex-1" />
            <span className="mono text-muted" data-context-size>{text ? `${words} words · ${text.length} characters` : "…"}</span>
          </div>
          {err ? <ErrorNote text={err} /> : <pre className="flex-1 overflow-auto bg-paper p-5 font-mono text-[12px] leading-relaxed whitespace-pre-wrap" data-context-text>{text ?? "Preparing"}</pre>}
        </div>
      </div>
      {picker === "docs" && <AddList kind="docs" exclude={docs.map((d) => d.id)} onClose={() => setPicker(null)} onPick={(items) => { setDocs([...docs, ...(items as Doc[])]); setDocSel(new Set([...docSel, ...items.map((i) => i.id)])); setPicker(null); }} />}
      {picker === "notes" && <AddList kind="notes" exclude={notes.map((n) => n.id)} onClose={() => setPicker(null)} onPick={(items) => { setNotes([...notes, ...(items as NoteRow[])]); setNoteSel(new Set([...noteSel, ...items.map((i) => i.id)])); setPicker(null); }} />}
    </>
  );
}

function AddList({ kind, exclude, onClose, onPick }: { kind: "docs" | "notes"; exclude: number[]; onClose: () => void; onPick: (items: (Doc | NoteRow)[]) => void }) {
  const [text, setText] = useState("");
  const dq = useDebounced(text, 200);
  const [sel, setSel] = useState<Map<number, Doc | NoteRow>>(new Map());
  const { data } = useLoad<(Doc | NoteRow)[]>(async () => kind === "docs"
    ? (await api.get<{ items: Doc[] }>("/documents", { q: dq, limit: 80, sort: dq ? "title" : "added", dir: dq ? "asc" : "desc" })).items
    : api.get<NoteRow[]>("/notes", { q: dq, limit: 80 }), [dq, kind]);
  const rows = (data || []).filter((r) => !exclude.includes(r.id));
  return (
    <Modal title={kind === "docs" ? "Add books and papers" : "Add notes"} width={640} onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!sel.size} onClick={() => onPick([...sel.values()])}>Add {sel.size || ""}</button></>}>
      <input autoFocus className="input mb-3" placeholder="Search" aria-label="Search" value={text} onChange={(e) => setText(e.target.value)} />
      <div className="border-t border-line max-h-[46vh] overflow-auto" data-picker>
        {rows.map((r) => (
          <label key={r.id} className="flex items-baseline gap-2.5 py-1.5 border-b border-line hover:bg-wash cursor-pointer">
            <input type="checkbox" checked={sel.has(r.id)} onChange={(e) => { const n = new Map(sel); e.target.checked ? n.set(r.id, r) : n.delete(r.id); setSel(n); }} />
            <span className="flex-1 min-w-0 truncate font-serif">{kind === "docs" ? docTitle(r as Doc) : (r as NoteRow).title || (r as NoteRow).excerpt || "Untitled note"}</span>
            <span className="mono text-muted">{kind === "docs" ? cite(r as Doc) : KIND_LABEL[(r as NoteRow).kind]}</span>
          </label>
        ))}
        {data && rows.length === 0 && <p className="p-4 text-muted">Nothing further matches.</p>}
      </div>
    </Modal>
  );
}
