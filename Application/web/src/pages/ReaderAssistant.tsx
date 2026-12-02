// Document Research Assistant: the chat panel in the reader's right sidebar. The document stays visible.
// What the author wrote (quotations, verified word for word against the extracted text) is always shown apart
// from what the AI wrote (answer, explanation of the link, interpretation). Page numbers and headings come from
// the library, never from the model.
import { useEffect, useRef, useState } from "react";
import { api, cite, docTitle, type AiSource, type Doc, type DocFull } from "../api";
import { href, nav, useApp } from "../store";
import { ListHint, Icon, Modal, useDebounced, useLoad } from "../ui";
import { useAi } from "./Assistant";

export interface Evidence {
  n: number; doc_id: number; page_index: number; page: number; place: string; title: string; cite: string; headings: string[];
  printed_label: string; printed_status: "verified" | "label" | "unknown"; quote: string; start: number | null; end: number | null; relation: string;
}
interface Meta { scope?: { kind: string; label: string; no_text_pages: number; pages_in_scope: number; warning: string }; mode?: string; sufficient?: boolean; dropped?: { quote: string; why: string }[]; interpretation?: string; unsupported?: boolean; seconds?: number; format_kept?: boolean }
interface DMessage { id: number; role: "user" | "assistant"; content: string; sources: (AiSource & { headings: string[]; printed_status: string })[]; evidence: Evidence[]; meta: Meta; provider: string; model: string }
interface DChat { id: number; messages: DMessage[] }
interface Outline { entries: { level: number; title: string; page_index: number }[]; pages: number; pages_with_text: number; indexed: boolean }
export interface AiRequest { mode: "ask" | "explain" | "summarize" | "related"; text: string; page: number; nonce: number }
type ScopeKind = "selection" | "page" | "range" | "chapter" | "document" | "documents" | "library";

const SCOPE_LABEL: Record<ScopeKind, string> = { document: "Entire document", page: "Current page", selection: "Selected passage", range: "Page range", chapter: "Current chapter", documents: "Selected documents", library: "Entire research library" };

export function printedText(e: { printed_label: string; printed_status: string }): string {
  if (!e.printed_label) return "printed page not known";
  return `printed p. ${e.printed_label} (${e.printed_status === "verified" ? "verified by you" : "page label in the file, not verified"})`;
}

export default function ReaderAssistant({ doc, page, numPages, isPdf, selection, request, show, saveQuote }: {
  doc: DocFull; page: number; numPages: number; isPdf: boolean; selection: { text: string; page: number } | null; request: AiRequest | null;
  show: (docId: number, page: number, quote: string) => Promise<number[][] | null>;
  saveQuote: (e: Evidence, rects: number[][] | null) => Promise<void>;
}) {
  const ai = useAi();
  const { fail, toast } = useApp();
  const { data: outline } = useLoad<Outline>(() => api.get(`/documents/${doc.id}/outline`), [doc.id]);
  const { data: chats, reload: reloadChats } = useLoad<{ id: number; title: string }[]>(() => (ai ? api.get("/ai/doc-chats", { doc_id: doc.id }) : Promise.resolve([])), [doc.id, !!ai]);
  const [chat, setChat] = useState<DChat | null>(null);
  const [kind, setKind] = useState<ScopeKind>("document");
  const [range, setRange] = useState<[string, string]>(["", ""]);
  const [docIds, setDocIds] = useState<number[]>([doc.id]);
  const [picking, setPicking] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState("");
  const [where, setWhere] = useState<null | { query: string; reading_list: { doc_id: number; title: string; chapter: string; pages: number[]; passages: (AiSource & { headings: string[] })[] }[]; scope: Meta["scope"] }>(null);
  const end = useRef<HTMLDivElement>(null);
  const seen = useRef(0);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [chat, busy, where]);

  const chapter = (() => {
    const es = outline?.entries || [];
    if (!es.length) return null;
    const top = Math.min(...es.map((e) => e.level));
    return es.filter((e) => e.level === top && e.page_index <= page - 1).pop() || null;
  })();
  const scopeOf = (k: ScopeKind, sel?: { text: string; page: number } | null) => k === "page" ? { kind: k, doc_id: doc.id, page: page - 1 }
    : k === "selection" ? { kind: k, doc_id: doc.id, page: (sel || selection)!.page - 1, text: (sel || selection)!.text }
    : k === "range" ? { kind: k, doc_id: doc.id, from: Math.max(1, Number(range[0]) || page) - 1, to: Math.max(1, Number(range[1]) || Number(range[0]) || page) - 1 }
    : k === "chapter" ? { kind: k, doc_id: doc.id, page: page - 1 } : k === "documents" ? { kind: k, doc_ids: docIds } : k === "library" ? { kind: k } : { kind: "document", doc_id: doc.id };

  const ask = async (question: string, mode = "ask", k: ScopeKind = kind, sel?: { text: string; page: number }) => {
    if (busy) return;
    if (k === "selection" && !(sel || selection)) { toast("Select some text in the document first.", "info"); return; }
    setBusy(mode === "ask" ? question : `${mode}: ${(sel || selection)?.text.slice(0, 80) || question}`); setWhere(null);
    try {
      const c = await api.post<DChat>("/ai/doc-ask", { question, mode, scope: scopeOf(k, sel), chat_id: chat?.id });
      setChat(c); setText(""); reloadChats();
    } catch (e) { fail(e); } finally { setBusy(""); }
  };
  const find = async (query: string) => {
    if (busy || !query.trim()) return;
    setBusy("Looking for passages: " + query.slice(0, 80));
    try { const r = await api.post<any>("/ai/doc-passages", { query, scope: scopeOf(kind === "selection" || kind === "page" ? "document" : kind) }); setWhere({ query, ...r }); } catch (e) { fail(e); } finally { setBusy(""); }
  };
  // Actions started from selected text in the document.
  useEffect(() => {
    if (!request || request.nonce === seen.current || !ai) return;
    seen.current = request.nonce;
    const sel = { text: request.text, page: request.page };
    if (request.mode === "related") find(request.text);
    else if (request.mode === "ask") { setKind("selection"); toast("The selected passage is the scope. Type your question about it.", "info"); }
    else ask("", request.mode, "selection", sel);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [request, ai]);

  if (!ai) return (
    <div className="p-4 text-[12.5px]" data-reader-ai="off">
      <p className="mb-2">The document assistant is part of the optional AI, which is switched off.</p>
      <p className="text-muted mb-3">It runs on this Mac with a free local model and answers questions about the open document with exact quotations and pages.</p>
      <a className="btn" href={href("settings/ai")}>Open Settings, AI</a>
    </div>
  );
  const noText = outline && outline.pages_with_text === 0;
  const partScan = outline && outline.pages_with_text > 0 && outline.pages_with_text < outline.pages;

  return (
    <div className="flex-1 min-h-0 flex flex-col" data-reader-ai="on">
      <div className="px-3 py-2 border-b border-line shrink-0">
        <div className="flex items-center gap-1.5">
          <select className="input h-7 flex-1 min-w-0" aria-label="What the assistant reads" value={kind} onChange={(e) => setKind(e.target.value as ScopeKind)}>
            {(Object.keys(SCOPE_LABEL) as ScopeKind[]).map((k) => <option key={k} value={k} disabled={(k === "chapter" && !chapter) || (k === "selection" && !selection)}>{SCOPE_LABEL[k]}{k === "page" ? ` (${page})` : k === "chapter" && !chapter ? " (file has no outline)" : k === "selection" && !selection ? " (select text first)" : ""}</option>)}
          </select>
          {chat && <button className="btn h-7" title="Start a new conversation about this document" onClick={() => { setChat(null); setWhere(null); }}>New</button>}
        </div>
        {kind === "range" && <div className="flex items-center gap-1.5 mt-1.5 mono text-[11.5px]">pages <input className="input h-6 w-14" aria-label="First page" placeholder={String(page)} value={range[0]} onChange={(e) => setRange([e.target.value, range[1]])} /> to <input className="input h-6 w-14" aria-label="Last page" placeholder={String(page)} value={range[1]} onChange={(e) => setRange([range[0], e.target.value])} /> of {numPages}</div>}
        {kind === "chapter" && chapter && <div className="mono text-[11px] text-muted mt-1 truncate" title={chapter.title}>{chapter.title}</div>}
        {kind === "selection" && selection && <div className="text-[11.5px] text-muted mt-1 line-clamp-2">{isPdf ? "PDF p." : "section"} {selection.page}: “{selection.text.slice(0, 140)}”</div>}
        {kind === "documents" && <button className="label hover:text-ink mt-1" onClick={() => setPicking(true)}>{docIds.length} document{docIds.length === 1 ? "" : "s"} chosen · change</button>}
        {noText && <p className="text-accent2 text-[12px] mt-1.5" data-ocr>This file has no text layer. It looks like a scan and needs OCR (text recognition) before it can be searched or questioned. Research Workspace has no OCR.</p>}
        {partScan && <p className="text-accent2 text-[12px] mt-1.5" data-ocr>{outline!.pages - outline!.pages_with_text} of {outline!.pages} pages have no text (scanned). The assistant cannot read those pages; they would need OCR.</p>}
        {outline && !noText && !outline.indexed && <p className="text-muted text-[11.5px] mt-1.5">Not in the index for search by meaning yet: passages are found by words only. <a className="underline" href={href("settings/ai")}>Build the index</a></p>}
      </div>

      <div className="flex-1 overflow-auto px-3 py-3" data-reader-chat>
        {!chat && !busy && !where && (
          <div className="text-[12.5px] text-muted">
            <p className="mb-2">Ask about <span className="text-ink">{docTitle(doc)}</span>. Each answer shows the author's exact words with their page; “Show in source” takes you to the passage.</p>
            <div className="flex flex-wrap gap-1.5">
              {["What is the main argument?", "Which method is used?", "What are the stated limitations?"].map((q) => <button key={q} className="chip hover:border-muted text-ink" onClick={() => ask(q)}>{q}</button>)}
            </div>
            {chats && chats.length > 0 && <div className="mt-4"><div className="label mb-1">Earlier conversations</div>{chats.map((c) => <button key={c.id} className="block w-full text-left truncate py-1 border-b border-line hover:text-accent" onClick={() => api.get<DChat>("/ai/doc-chats/" + c.id).then(setChat).catch(fail)}>{c.title}</button>)}</div>}
          </div>
        )}
        {chat?.messages.map((m) => m.role === "user"
          ? <div key={m.id} className="mt-4 first:mt-0 mb-2"><div className="label">You · {m.meta.scope?.label}</div><div className="font-serif text-[14.5px]">{m.content}</div></div>
          : <AnswerCard key={m.id} m={m} here={doc.id} show={show} saveQuote={saveQuote} />)}
        {where && (
          <div data-where>
            <div className="label mb-1">Where “{where.query.slice(0, 60)}” is discussed · {where.scope?.label}</div>
            <p className="text-muted text-[11.5px] mb-2">Real passages found by search, grouped by chapter. No text was generated.</p>
            {where.reading_list.length === 0 && <p className="text-muted">No passage found.</p>}
            {where.reading_list.map((g, i) => (
              <div key={i} className="mb-3" data-reading-group>
                <div className="font-medium text-[12.5px]">{g.doc_id !== doc.id ? g.title + (g.chapter ? " · " : "") : ""}{g.chapter || (g.doc_id === doc.id ? "No chapter heading in the file" : "")}</div>
                <div className="mono text-[11px] text-muted mb-1">read {isPdf ? "PDF " : ""}page{g.pages.length === 1 ? "" : "s"} {g.pages.join(", ")}</div>
                {g.passages.map((s) => (
                  <button key={s.n} className="block w-full text-left py-1.5 border-t border-line hover:bg-wash" onClick={() => show(s.doc_id, s.page, s.text.slice(0, 220))} title="Show in source">
                    <span className="mono text-[10.5px] text-accent">{s.place} · found by {s.found_by}</span>
                    <span className="block text-[12px] line-clamp-3">{s.text}</span>
                  </button>
                ))}
              </div>
            ))}
          </div>
        )}
        {busy && <div className="mt-4" data-busy><div className="label">{ai.provider === "ollama" ? "Working on this Mac" : ai.provider === "codex" ? "Asking ChatGPT through Codex (external)" : "Asking " + ai.provider + " (external)"}</div><div className="text-[12.5px] text-muted">{busy}</div></div>}
        <div ref={end} />
      </div>

      <form className="px-3 py-2 border-t border-line shrink-0" onSubmit={(e) => { e.preventDefault(); if (text.trim()) ask(text.trim()); }} data-reader-ask>
        <textarea className="input min-h-[52px] text-[13px]" aria-label="Question about this document" placeholder={kind === "selection" ? "Ask about the selected passage" : "Ask about this document"} value={text} disabled={!!noText && kind !== "library" && kind !== "documents"}
          onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); if (text.trim()) ask(text.trim()); } }} />
        <div className="flex gap-1.5 mt-1.5">
          <button className="btn-primary" disabled={!text.trim() || !!busy}>Ask</button>
          <button type="button" className="btn" disabled={!text.trim() || !!busy} title="Lists the passages and the chapters and pages to read. Nothing is generated." onClick={() => find(text.trim())}>Where is this discussed?</button>
          <button type="button" className="btn" disabled={!text.trim() || !!busy} title="Compare what the author argues about this in different places of the document" onClick={() => ask(text.trim(), "compare")}>Compare</button>
        </div>
      </form>
      {picking && <DocsPicker chosen={docIds} onClose={() => setPicking(false)} onDone={(ids) => { setDocIds(ids); setPicking(false); }} />}
    </div>
  );
}

function AnswerCard({ m, here, show, saveQuote }: { m: DMessage; here: number; show: (docId: number, page: number, quote: string) => Promise<number[][] | null>; saveQuote: (e: Evidence, rects: number[][] | null) => Promise<void> }) {
  const { fail, toast } = useApp();
  const [open, setOpen] = useState(false);
  const meta = m.meta;
  const dropped = meta.dropped || [];
  return (
    <div className="mb-3" data-doc-answer={m.id}>
      {meta.sufficient === false && <div className="border border-accent2 text-accent2 px-2 py-1.5 mb-2 text-[12.5px]" data-insufficient>The {meta.scope?.kind === "library" ? "library" : "chosen text"} does not contain enough evidence to answer this.</div>}
      <div className="label"><span className="text-accent2">AI answer, not verified</span> · {m.provider === "ollama" ? "on this Mac" : m.provider === "codex" ? "ChatGPT through Codex, external" : m.provider + ", external"} · {m.model}{meta.seconds ? ` · ${meta.seconds} s` : ""}</div>
      <div className="font-serif text-[14.5px] leading-relaxed whitespace-pre-wrap" data-answer-text>{m.content}</div>
      {m.evidence.length > 0 && <div className="label mt-3 mb-1">The author's words · checked word for word against the text</div>}
      {m.evidence.map((e, i) => (
        <div key={i} className="mb-3 pl-2.5 border-l-2 border-accent" data-evidence={i}>
          <blockquote className="font-serif text-[13.5px] leading-snug">“{e.quote}”</blockquote>
          <div className="mono text-[10.5px] text-muted mt-1">
            {e.doc_id !== here && <div className="text-ink">{e.cite ? e.cite + ". " : ""}{e.title}</div>}
            {e.headings.length > 0 && <div data-headings>{e.headings.join(" › ")}</div>}
            <div><span className="text-ink">{e.place}</span> · <span className={e.printed_status === "verified" ? "text-ink" : ""}>{printedText(e)}</span></div>
          </div>
          {e.relation && <div className="text-[12px] mt-1"><span className="label text-accent2">AI on the link</span> {e.relation}</div>}
          <div className="flex gap-3 mt-1">
            <button className="label text-accent hover:text-ink" data-show onClick={async () => { const r = await show(e.doc_id, e.page, e.quote); if (e.doc_id === here && !r) toast("The page is open, but the passage could not be marked on it (the page's text layer differs from the extracted text).", "info"); }}><Icon name="eye" size={11} /> Show in source</button>
            <button className="label hover:text-ink" data-save-quote onClick={async () => { try { const r = e.doc_id === here ? await show(e.doc_id, e.page, e.quote) : null; await saveQuote(e, r); } catch (x) { fail(x); } }}>Save quotation</button>
          </div>
        </div>
      ))}
      {meta.sufficient !== false && m.evidence.length === 0 && <div className="text-accent2 text-[12px] mt-2" data-unsupported>No quotation could be verified in the text, so this answer has no confirmed support. Treat it with caution.</div>}
      {dropped.length > 0 && <div className="text-accent2 text-[12px] mt-1" data-dropped>{dropped.length} quotation{dropped.length === 1 ? "" : "s"} offered by the model {dropped.length === 1 ? "was" : "were"} removed: not found word for word in the text.</div>}
      {meta.interpretation && <div className="mt-2 p-2 bg-wash text-[12.5px]" data-interpretation><div className="label text-accent2 mb-0.5">AI interpretation · not the author's words</div>{meta.interpretation}</div>}
      {meta.scope?.warning && <div className="text-muted text-[11.5px] mt-1">{meta.scope.warning}</div>}
      {(meta.scope?.no_text_pages || 0) > 0 && <div className="text-accent2 text-[11.5px] mt-1">{meta.scope!.no_text_pages} of {meta.scope!.pages_in_scope} pages in this scope have no text (scanned) and were not read. They need OCR.</div>}
      <div className="flex gap-3 mt-2">
        <button className="label hover:text-ink" onClick={() => api.post<{ note_id: number }>(`/ai/messages/${m.id}/evidence-note`).then((r) => toast("Saved as a research note with its quotations and pages.", "ok", { label: "Open", run: () => nav("notes/" + r.note_id) })).catch(fail)}>Save as note</button>
        <button className="label hover:text-ink" onClick={() => setOpen(!open)}>{open ? "Hide" : "Show"} the {m.sources.length} passages read</button>
      </div>
      {open && m.sources.map((s) => (
        <button key={s.n} className="block w-full text-left py-1.5 border-t border-line hover:bg-wash" onClick={() => show(s.doc_id, s.page, s.text.slice(0, 220))}>
          <span className="mono text-[10.5px] text-muted">S{s.n} · {s.doc_id !== here ? s.title + " · " : ""}{s.place} · found by {s.found_by}</span>
          <span className="block text-[12px] text-muted line-clamp-3">{s.text}</span>
        </button>
      ))}
    </div>
  );
}

function DocsPicker({ chosen, onClose, onDone }: { chosen: number[]; onClose: () => void; onDone: (ids: number[]) => void }) {
  const [text, setText] = useState("");
  const dq = useDebounced(text, 200);
  const [sel, setSel] = useState<Set<number>>(new Set(chosen));
  const { data } = useLoad<{ items: Doc[]; total?: number }>(() => api.get("/documents", { q: dq, limit: 60, sort: dq ? "title" : "added", dir: dq ? "asc" : "desc" }), [dq]);
  return (
    <Modal title="Documents the assistant may read" width={620} onClose={onClose} footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!sel.size} onClick={() => onDone([...sel])}>Use {sel.size}</button></>}>
      <input autoFocus className="input mb-2" placeholder="Search the library" aria-label="Search the library" value={text} onChange={(e) => setText(e.target.value)} />
      <div className="max-h-[44vh] overflow-auto border-t border-line">
        {data?.items.map((d) => (
          <label key={d.id} className="flex items-baseline gap-2.5 py-1.5 border-b border-line hover:bg-wash cursor-pointer">
            <input type="checkbox" checked={sel.has(d.id)} onChange={() => setSel((o) => { const n = new Set(o); n.has(d.id) ? n.delete(d.id) : n.add(d.id); return n; })} />
            <span className="flex-1 min-w-0 truncate"><span className="font-serif">{docTitle(d)}</span> <span className="text-muted">{cite(d)}</span></span>
          </label>
        ))}
        <ListHint data={data} />
      </div>
    </Modal>
  );
}
