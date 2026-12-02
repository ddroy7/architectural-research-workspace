// Evidence for writing: saved quotations with one-click citations, passages found in the texts of the library,
// and bibliographic records that describe the same work twice. All three live inside the Research Library.
import { useEffect, useState } from "react";
import { api, checkWords, cite, docTitle, pagePlace, TYPE_LABEL, type Annotation, type Doc } from "../api";
import { href, nav, useApp } from "../store";
import { copyLater, copyText, download, Empty, ErrorNote, Icon, IconBtn, Menu, Snippet, useDebounced, useLoad } from "../ui";

// ---------------------------------------------------------------- citations to paste into another program

interface CitationAnswer { text: string; warnings: string[]; references: string[] }
type ToastFn = (text: string, kind?: "info" | "error" | "ok" | "warn") => void;

/** Asks the server for the text (it knows what is verified), copies it, and says what is not verified. */
export async function copyCitation(body: { annotation_ids?: number[]; doc_ids?: number[]; format?: "quotation" | "citation" | "reference"; with_references?: boolean },
  toast: ToastFn, fail: (e: unknown) => void) {
  try {
    const req = api.post<CitationAnswer>("/citations", body);
    const ok = await copyLater(req.then((x) => x.text));
    const r = await req;                      // a refusal of the server is reported as such
    if (!ok) { toast("The text could not be put on the clipboard.", "error"); return; }
    if (r.warnings.length) toast("Copied. Not verified: " + r.warnings.join(" "), "warn");
    else toast("Copied.", "ok");
  } catch (e) { fail(e); }
}

/** What kind of text this is, in words that cannot be mistaken: the author's, or mine. */
const KIND_WORDS: Record<string, string> = {
  quote: "Exact wording from the source", highlight: "Highlighted wording from the source", region: "Picture captured from the source", note: "My comment on a page",
};

// ---------------------------------------------------------------- quotations view

const QPAGE = 200;

export function Quotes() {
  const { boot, route, fail, confirm, toast } = useApp();
  const [text, setText] = useState("");
  const dq = useDebounced(text, 250);
  const project = route.query.project || "";
  const [kinds, setKinds] = useState("quote,highlight,region");
  const [only, setOnly] = useState<"" | "check" | "unverified">("");
  const [items, setItems] = useState<Annotation[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sel, setSel] = useState<Set<number>>(new Set());
  const [n, setN] = useState(0);
  const load = (offset: number) => api.get<{ total: number; items: Annotation[] }>("/annotations", { kind: kinds, q: dq, project, limit: QPAGE, offset, paged: 1 })
    .then((r) => { setTotal(r.total); setItems((cur) => (offset ? [...cur, ...r.items] : r.items)); setError(null); })
    .catch((e) => setError(e.message || String(e)));
  useEffect(() => { setSel(new Set()); load(0); /* eslint-disable-next-line */ }, [dq, project, kinds, n]);
  const shown = items.filter((a) => only === "check" ? (a.check?.state === "other_page" || a.check?.state === "not_found")
    : only === "unverified" ? (a.doc_ext === "pdf" && !a.printed_verified) : true);
  const toggle = (id: number) => setSel((s) => { const x = new Set(s); if (x.has(id)) x.delete(id); else x.add(id); return x; });
  const remaining = total === null ? 0 : total - items.length;
  return (
    <div className="flex-1 min-h-0 flex flex-col">
      <div className="flex items-center gap-2 px-6 py-2 border-b border-line shrink-0 flex-wrap">
        <div className="relative w-[260px]">
          <Icon name="search" size={12} className="absolute left-2 top-2 text-muted" />
          <input className="input pl-7" placeholder="Search in quotations and comments" aria-label="Search quotations" value={text} onChange={(e) => setText(e.target.value)} />
        </div>
        <select className="input w-auto" aria-label="Kind" value={kinds} onChange={(e) => setKinds(e.target.value)}>
          <option value="quote,highlight,region">Quotations, highlights, captures</option>
          <option value="quote">Saved quotations only</option>
          <option value="highlight">Highlights only</option>
          <option value="region">Captured regions only</option>
          <option value="note">Page comments only</option>
        </select>
        <select className="input w-auto" aria-label="Project" value={project} onChange={(e) => nav("library", { mode: "quotes", project: e.target.value || undefined })}>
          <option value="">All projects</option>
          {boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <select className="input w-auto" aria-label="Show" value={only} onChange={(e) => setOnly(e.target.value as any)}>
          <option value="">All</option>
          <option value="unverified">Printed page not verified</option>
          <option value="check">Wording to check against the file</option>
        </select>
        <div className="flex-1" />
        <span className="mono text-muted" data-quote-count>{total === null ? "…" : only ? `${shown.length} of ${items.length} loaded` : `${items.length} of ${total}`}</span>
        {sel.size > 0 && <Menu title="Copy the ticked entries" align="right" button={<><Icon name="copy" size={12} /> Copy {sel.size} ticked <Icon name="chevD" size={10} /></>} items={[
          { label: "Quotations with citations", onClick: () => copyCitation({ annotation_ids: [...sel] }, toast, fail) },
          { label: "Quotations with citations and list of sources", onClick: () => copyCitation({ annotation_ids: [...sel], with_references: true }, toast, fail) },
          { label: "List of sources only", onClick: () => copyCitation({ annotation_ids: [...sel], format: "reference" }, toast, fail) },
        ]} />}
        <button className="btn" onClick={() => download("/api/export/annotations?format=md" + (project ? "&project=" + project : ""))}><Icon name="download" size={12} /> Export</button>
      </div>
      <div className="flex-1 overflow-auto">
        {error ? <ErrorNote text={error} /> : total === 0 ? (
          <Empty title="No quotations yet">Open a document, select text and choose Quote or a highlight colour. Each entry keeps its exact wording and its page.</Empty>
        ) : (
          <ul className="max-w-[900px] px-6">
            {shown.map((a) => {
              const bad = a.check?.state === "other_page" || a.check?.state === "not_found";
              return (
                <li key={a.id} data-quote={a.id} className="py-4 border-b border-line grid grid-cols-[auto_1fr_auto] gap-x-3">
                  <input type="checkbox" className="mt-1.5" aria-label="Tick for copying" checked={sel.has(a.id)} onChange={() => toggle(a.id)} />
                  <div className="min-w-0">
                    <div className="label mb-1" style={{ color: a.kind === "note" ? undefined : "var(--accent2)" }}>{KIND_WORDS[a.kind] || a.kind}</div>
                    {a.image && <img src={a.image} alt="Captured region" className="max-h-56 border border-line mb-2" />}
                    {a.text && <blockquote className="font-serif text-[15px] leading-relaxed border-l-2 pl-3" style={{ borderColor: a.kind === "highlight" ? `var(--hl-${a.color || "yellow"})` : a.kind === "note" ? "var(--line)" : "var(--accent2)" }}>{a.kind === "note" ? a.text : `“${a.text}”`}</blockquote>}
                    {bad && <div data-quote-check={a.check!.state} className="mt-1.5 pl-3.5 text-[12px] text-accent2 flex items-start gap-1.5"><Icon name="warn" size={12} className="mt-0.5 shrink-0" /><span>{checkWords(a.check, a.doc_ext)}</span></div>}
                    {a.comment && <p className="mt-1.5 pl-3.5 text-[13px]"><span className="label mr-1.5">My comment</span>{a.comment}</p>}
                    <div className="mono text-muted mt-2 pl-3.5">
                      <a className="hover:text-accent underline-offset-2 hover:underline" href={href("read/" + a.doc_id, { page: a.page_index + 1, ann: a.id })} title="Open the original at this place">
                        {cite({ authors: a.doc_authors, year: a.doc_year })}{cite({ authors: a.doc_authors, year: a.doc_year }) ? ", " : ""}{docTitle({ title: a.doc_title })}
                      </a>
                      {" · "}{pagePlace(a, true)}
                      {a.doc_ext === "pdf" && (a.printed_page ? <> · printed p. {a.printed_page} <span className={a.printed_verified ? "" : "text-accent2"}>({a.printed_verified ? "verified" : "unverified"})</span></> : <> · printed page not recorded</>)}
                      {a.doc_status === "missing" && <span className="text-accent2"> · source file missing</span>}
                    </div>
                  </div>
                  <div className="flex items-start gap-1">
                    {a.text && a.kind !== "note" && <button className="btn h-6" title="Copy the wording with its citation, ready to paste into Word or another program" onClick={() => copyCitation({ annotation_ids: [a.id] }, toast, fail)}><Icon name="copy" size={11} /> Copy with citation</button>}
                    <a className="btn h-6" href={href("read/" + a.doc_id, { page: a.page_index + 1, ann: a.id })} title="Open the original at this place">Open</a>
                    <IconBtn icon="trash" title="Delete" onClick={async () => { if (await confirm({ title: "Delete this entry?", body: "Only the saved annotation is deleted. The document is not changed. Answers and cells that were verified with it as evidence become unverified again.", confirm: "Delete", danger: true })) api.del("/annotations/" + a.id).then(() => setN((x) => x + 1)).catch(fail); }} />
                  </div>
                </li>
              );
            })}
            {remaining > 0 && <li className="py-4 text-center"><button className="btn" data-more onClick={() => load(items.length)}>Show more ({remaining} remaining)</button></li>}
          </ul>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- passages: search inside the texts

interface Passage { start: number; end: number; text: string; hits: number[][]; saved: boolean }
interface PassageHit {
  doc_id: number; page_index: number; label: string | null; title: string | null; filename: string; authors: string | null; year: string | null;
  ext: string; doc_type: string; status: string; snippet: string; place: string; cite: string; unverified_metadata: string[]; passages: Passage[];
}
interface PassageAnswer { total: number; documents: number; items: PassageHit[]; note?: string }
const PPAGE = 40;

function Marked({ p }: { p: Passage }) {
  const out: (string | JSX.Element)[] = [];
  let at = 0;
  p.hits.forEach(([a, b], i) => { if (a >= at) { out.push(p.text.slice(at, a)); out.push(<mark key={i} className="hit">{p.text.slice(a, b)}</mark>); at = b; } });
  out.push(p.text.slice(at));
  return <>{out}</>;
}

export function Passages() {
  const { boot, route, fail, toast } = useApp();
  const q = route.query;
  const [text, setText] = useState(q.q || "");
  const dq = useDebounced(text, 350);
  const [items, setItems] = useState<PassageHit[]>([]);
  const [meta, setMeta] = useState<{ total: number; documents: number; note?: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (patch: Record<string, unknown>) => nav("library", { ...q, mode: "passages", ...patch }, true);
  useEffect(() => { if ((q.q || "") !== dq) set({ q: dq || undefined }); /* eslint-disable-next-line */ }, [dq]);
  const params = { q: q.q, project: q.project, type: q.type, year_from: q.year_from, year_to: q.year_to, sort: q.sort, doc: q.doc };
  const load = (offset: number) => {
    if (!q.q) { setItems([]); setMeta(null); return; }
    setBusy(true);
    api.get<PassageAnswer>("/passages", { ...params, limit: PPAGE, offset })
      .then((r) => { setMeta({ total: r.total, documents: r.documents, note: r.note }); setItems((cur) => (offset ? [...cur, ...r.items] : r.items)); setError(null); })
      .catch((e) => setError(e.message || String(e))).finally(() => setBusy(false));
  };
  useEffect(() => { load(0); /* eslint-disable-next-line */ }, [q.q, q.project, q.type, q.year_from, q.year_to, q.sort, q.doc]);
  const saveQuote = async (h: PassageHit, p: Passage) => {
    try {
      await api.post("/annotations", { doc_id: h.doc_id, kind: "quote", page_index: h.page_index, text: p.text });
      setItems((cur) => cur.map((x) => (x === h ? { ...x, passages: x.passages.map((y) => (y === p ? { ...y, saved: true } : y)) } : x)));
      toast("Saved as a quotation. Check the wording on the page before you use it.", "ok");
    } catch (e) { fail(e); }
  };
  const copyPassage = async (h: PassageHit, p: Passage) => {
    const ref = [h.cite ? h.cite.replace(" (", ", ").replace(/\)$/, "") : docTitle(h), h.place + (h.ext === "pdf" ? "; printed page not verified" : "")].join(", ");
    if (await copyText(`“${p.text}” (${ref})`)) toast(h.unverified_metadata.length ? "Copied. Not verified: author or year of this source were read from the file." : "Copied. The wording comes from the text read from the file: check it on the page.", h.unverified_metadata.length ? "warn" : "ok");
  };
  const remaining = meta ? meta.total - items.length : 0;
  return (
    <div className="flex-1 min-h-0 flex flex-col" data-passages>
      <div className="flex items-center gap-2 px-6 py-2 border-b border-line shrink-0 flex-wrap">
        <div className="relative w-[320px]">
          <Icon name="search" size={12} className="absolute left-2 top-2 text-muted" />
          <input autoFocus className="input pl-7" placeholder={'Words or "an exact phrase" to find in the texts'} aria-label="Search in the texts of all documents" value={text} onChange={(e) => setText(e.target.value)} />
        </div>
        <select className="input w-auto" aria-label="Project" value={q.project || ""} onChange={(e) => set({ project: e.target.value || undefined })}>
          <option value="">All projects</option>
          {boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <select className="input w-auto" aria-label="Document type" value={q.type || ""} onChange={(e) => set({ type: e.target.value || undefined })}>
          <option value="">All types</option>
          {boot.doc_types.map((t) => <option key={t} value={t}>{TYPE_LABEL[t] || t}</option>)}
        </select>
        <input className="input w-[74px] mono" inputMode="numeric" placeholder="from year" aria-label="From year" defaultValue={q.year_from || ""} onBlur={(e) => set({ year_from: e.target.value.trim() || undefined })} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} />
        <input className="input w-[74px] mono" inputMode="numeric" placeholder="to year" aria-label="To year" defaultValue={q.year_to || ""} onBlur={(e) => set({ year_to: e.target.value.trim() || undefined })} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} />
        <select className="input w-auto" aria-label="Order" value={q.sort || ""} onChange={(e) => set({ sort: e.target.value || undefined })}>
          <option value="">Best match first</option>
          <option value="document">By author and document</option>
        </select>
        {q.doc && <button className="chip" onClick={() => set({ doc: undefined })}>one document only ×</button>}
        <div className="flex-1" />
        <span className="mono text-muted" data-passage-count>{meta ? `${items.length} of ${meta.total} places in ${meta.documents} document${meta.documents === 1 ? "" : "s"}` : busy ? "…" : ""}</span>
      </div>
      <div className="flex-1 overflow-auto">
        {error ? <ErrorNote text={error} /> : !q.q ? (
          <Empty title="Search inside the documents">Type words to find the passages themselves, across every indexed document. Each passage shows its source, author, year and place in the file, opens the original there, and can be saved as a quotation. No AI is used.</Empty>
        ) : meta && meta.total === 0 ? (
          <Empty title="Nothing found">No indexed text contains these words. Scanned documents without a text layer cannot be searched.</Empty>
        ) : (
          <ul className="max-w-[900px] px-6">
            {meta?.note && <li className="py-2 text-[12px] text-muted border-b border-line">{meta.note}</li>}
            {items.map((h) => (
              <li key={h.doc_id + ":" + h.page_index} data-passage={h.doc_id + ":" + h.page_index} className="py-4 border-b border-line">
                <div className="mono text-muted mb-1.5 flex items-baseline gap-2 flex-wrap">
                  <a className="text-ink hover:text-accent font-sans text-[13px] font-medium" href={href("read/" + h.doc_id, { page: h.page_index + 1, find: q.q })} title="Open the original at this place">{h.cite ? h.cite + ". " : ""}{docTitle(h)}</a>
                  <span>{h.place}{h.label ? ` · page label in the file: ${h.label} (unverified)` : ""}</span>
                  {h.unverified_metadata.length > 0 && <span className="text-accent2" title="Read automatically from the file. Check and correct it in the document details.">{h.unverified_metadata.join(", ")} not verified</span>}
                  {h.status === "missing" && <span className="text-accent2">file missing</span>}
                  <button className="underline hover:text-ink" onClick={() => set({ doc: h.doc_id })}>only this document</button>
                </div>
                {h.passages.length === 0 && <p className="font-serif text-[14.5px] leading-relaxed pl-3 border-l-2 border-line"><Snippet text={h.snippet} /></p>}
                {h.passages.map((p) => (
                  <div key={p.start} className="mt-2 grid grid-cols-[1fr_auto] gap-x-3">
                    <blockquote className="font-serif text-[15px] leading-relaxed border-l-2 border-accent2 pl-3"><Marked p={p} /></blockquote>
                    <div className="flex items-start gap-1">
                      {p.saved ? <span className="chip" title="This wording is already among your saved quotations">saved</span>
                        : <button className="btn h-6" onClick={() => saveQuote(h, p)} title="Keep this passage as a saved quotation with its place in the file">Save as quotation</button>}
                      <button className="btn h-6" onClick={() => copyPassage(h, p)} title="Copy the passage with its source"><Icon name="copy" size={11} /> Copy</button>
                      <a className="btn h-6" href={href("read/" + h.doc_id, { page: h.page_index + 1, find: q.q })}>Open</a>
                    </div>
                  </div>
                ))}
              </li>
            ))}
            {remaining > 0 && <li className="py-4 text-center"><button className="btn" data-more disabled={busy} onClick={() => load(items.length)}>Show more ({remaining} remaining)</button></li>}
          </ul>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- the same work recorded twice

interface DupDoc extends Doc { isbn: string | null; folder_label: string | null; n_annotations: number }
interface DupGroup { reason: "doi" | "isbn" | "title"; key: string; same_file: boolean; documents: DupDoc[] }
const REASON: Record<string, string> = { doi: "Same DOI", isbn: "Same ISBN", title: "Same title" };

export function Duplicates() {
  const { fail, toast, confirm, reload: reloadBoot } = useApp();
  const { data, error, reload } = useLoad<{ groups: DupGroup[]; method: string }>(() => api.get("/duplicates/bibliographic"), []);
  const merge = async (src: DupDoc, dst: DupDoc) => {
    if (!(await confirm({ title: "Merge the reference into the other record?", body: `“${docTitle(src)}” (a reference without a file) is removed. Its projects, tags, collections, literature rows, reading list entries, precedent sources and notes then belong to “${docTitle(dst)}”. Empty fields there are filled from the reference. This cannot be undone, except by restoring a backup.`, confirm: "Merge", danger: true }))) return;
    try {
      const r = await api.post<{ filled: string[] }>(`/documents/${src.id}/merge-into`, { target: dst.id });
      toast(r.filled.length ? `Merged. Filled from the reference: ${r.filled.join(", ")}.` : "Merged.", "ok");
      reload(); reloadBoot();
    } catch (e) { fail(e); }
  };
  const different = (g: DupGroup) => api.post("/duplicates/bibliographic/dismiss", { ids: g.documents.map((d) => d.id) }).then(reload).catch(fail);
  if (error) return <ErrorNote text={error} />;
  return (
    <div className="flex-1 overflow-auto" data-duplicates>
      <div className="max-w-[900px] px-6">
        <p className="py-3 text-[12.5px] text-muted border-b border-line">{data?.method || "Looking for records of the same work"} Files with identical content are listed under Library, Needs attention, Duplicates.</p>
        {data && data.groups.length === 0 && <Empty title="No doubled records found">No two records share a DOI, an ISBN, or a title with matching author and year.</Empty>}
        {data?.groups.map((g) => (
          <section key={g.reason + g.documents.map((d) => d.id).join("-")} data-dup-group className="py-4 border-b border-line">
            <div className="flex items-center gap-2 mb-2">
              <span className="chip">{REASON[g.reason]}</span>
              <span className="mono text-muted truncate">{g.key}</span>
              {g.same_file && <span className="chip">identical files</span>}
              <div className="flex-1" />
              <button className="btn h-6" onClick={() => different(g)} title="Remember that these are different works and do not show this group again">These are different works</button>
            </div>
            {g.documents.map((d) => {
              const target = g.documents.find((o) => o.id !== d.id && o.status !== "nofile") || g.documents.find((o) => o.id !== d.id);
              return (
                <div key={d.id} className="grid grid-cols-[1fr_auto] gap-x-3 py-1.5">
                  <div className="min-w-0">
                    <a className="font-serif text-[14.5px] hover:text-accent" href={href("read/" + d.id)}>{docTitle(d)}</a>
                    <div className="mono text-muted">
                      {cite(d) || "author and year not recorded"} · {d.status === "nofile" ? "reference without a file" : d.status === "missing" ? "file missing" : `${d.folder_label || "folder"} / ${d.rel_path}`}
                      {d.n_annotations ? ` · ${d.n_annotations} annotation${d.n_annotations === 1 ? "" : "s"}` : ""}{d.projects.length ? ` · in ${d.projects.length} project${d.projects.length === 1 ? "" : "s"}` : ""}
                    </div>
                  </div>
                  <div className="flex items-start gap-1">
                    <a className="btn h-6" href={href("library", { sel: d.id, state: d.status === "nofile" ? "nofile" : undefined, q: d.title || undefined })}>Details</a>
                    {d.status === "nofile" && target && <button className="btn h-6" data-merge onClick={() => merge(d, target)} title={`Move everything from this reference to “${docTitle(target)}” and remove the reference`}>Merge into the other record</button>}
                  </div>
                </div>
              );
            })}
            {g.documents.every((d) => d.status !== "nofile") && <p className="text-[12px] text-muted mt-1">Both records have a file. Records with files are not merged, because their annotations belong to the pages of each file. Keep one and exclude the other in its details.</p>}
          </section>
        ))}
      </div>
    </div>
  );
}
