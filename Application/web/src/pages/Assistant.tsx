// AI Research Assistant (optional, off by default). Conversations grounded in passages of the library, semantic
// search, and the list of AI suggestions waiting for a decision. Every AI text is labelled and unverified.
// Document and page of each passage come from the database; the model only points at passages with [S1], [S2] ...
import { useEffect, useRef, useState } from "react";
import { api, fmtDateTime, TYPE_LABEL, type AiChat, type AiChatRow, type AiMessage, type AiSettings, type AiSource, type AiSuggestion } from "../api";
import { href, nav, useApp } from "../store";
import { Empty, ErrorNote, Icon, IconBtn, PageHeader, useLoad } from "../ui";

// ---------- the browser's own built-in model (Chrome: Gemini Nano). Optional; never required.

declare global { interface Window { LanguageModel?: any } }
export const browserModelName = () => (/Edg\//.test(navigator.userAgent) ? "Edge built-in model (Phi)" : /Chrome\//.test(navigator.userAgent) ? "Gemini Nano (Chrome built-in)" : "browser built-in model");
/** 'none' when this browser has no built-in model (Safari, Firefox); otherwise what the browser reports. */
export async function browserModelState(): Promise<"none" | "unavailable" | "downloadable" | "downloading" | "available"> {
  try {
    if (!window.LanguageModel) return "none";
    return await window.LanguageModel.availability();
  } catch { return "none"; }
}
async function browserAnswer(messages: { role: string; content: string }[]): Promise<string> {
  const system = messages.filter((m) => m.role === "system").map((m) => m.content).join("\n");
  const rest = messages.filter((m) => m.role !== "system");
  const session = await window.LanguageModel.create({ initialPrompts: [{ role: "system", content: system }, ...rest.slice(0, -1)] });
  try { return await session.prompt(rest[rest.length - 1].content); } finally { session.destroy?.(); }
}

export function useAi(): AiSettings | null {
  const { settings } = useApp();
  const ai = (settings as any).ai as AiSettings | undefined;
  return ai && ai.enabled ? ai : null;
}

export default function Assistant() {
  const { route } = useApp();
  const ai = useAi();
  const tab = route.query.tab === "search" || route.query.tab === "suggestions" ? route.query.tab : "chat";
  return (
    <>
      <PageHeader kicker="12 · AI Research Assistant" title="Assistant"
        sub={ai ? <>Answers are built from passages of your library and are labelled AI-generated, not verified. Provider: <span className="text-ink">{providerLabel(ai)}</span></> : "Optional. Switched off."}
        right={ai ? (
          <div className="flex border border-line rounded overflow-hidden" role="tablist">
            {([["chat", "Conversation"], ["search", "Search by meaning"], ["suggestions", "Suggestions"]] as const).map(([k, l]) => (
              <button key={k} role="tab" aria-selected={tab === k} onClick={() => nav("assistant", k === "chat" ? {} : { tab: k })} className={"h-7 px-3 text-[12px] " + (tab === k ? "bg-accent text-paper" : "bg-paper hover:bg-wash")}>{l}</button>
            ))}
          </div>
        ) : undefined} />
      {!ai ? (
        <div className="flex-1 overflow-auto"><div className="max-w-[640px] px-10 pt-12" data-ai-off>
          <p className="font-serif text-[15.5px] leading-relaxed mb-4">The assistant is switched off. Research Workspace works completely without it, and nothing is sent to any AI model.</p>
          <p className="mb-4">It can run entirely on this Mac with a free local model (Google Gemma through the free program Ollama). Setting it up is described in Settings.</p>
          <a className="btn-primary" href={href("settings/ai")}>Open Settings, AI</a>
        </div></div>
      ) : tab === "search" ? <Search /> : tab === "suggestions" ? <Suggestions /> : <Chat ai={ai} />}
    </>
  );
}

const providerLabel = (ai: AiSettings) => ai.provider === "ollama" ? `on this Mac, ${ai.chat_model || "no model chosen"}` : ai.provider === "browser" ? `in this browser, ${browserModelName()}`
  : ai.provider === "codex" ? `ChatGPT through Codex (external), ${ai.codex_model || "the model of your Codex application"}`
  : ai.provider === "openai" ? `OpenAI (external), ${ai.openai_model}` : `Anthropic (external), ${ai.anthropic_model}`;

// ---------- conversation

function Chat({ ai }: { ai: AiSettings }) {
  const { boot, fail, toast, confirm } = useApp();
  const { data: chats, reload: reloadChats } = useLoad<AiChatRow[]>(() => api.get("/ai/chats"), []);
  const [chat, setChat] = useState<AiChat | null>(null);
  const [text, setText] = useState("");
  const [project, setProject] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [since, setSince] = useState(0);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [chat, busy]);
  useEffect(() => { if (!busy) return; const t0 = Date.now(); const i = window.setInterval(() => setSince(Math.round((Date.now() - t0) / 1000)), 1000); return () => { window.clearInterval(i); setSince(0); }; }, [busy]);
  const open = (id: number) => api.get<AiChat>("/ai/chats/" + id).then((c) => { setChat(c); setProject(c.project_id ? String(c.project_id) : ""); }).catch(fail);
  const ask = async () => {
    const question = text.trim();
    if (!question || busy) return;
    setBusy(question); setText("");
    try {
      const body = { question, project: project || undefined, chat_id: chat?.id };
      let c: AiChat;
      if (ai.provider === "browser") {
        if ((await browserModelState()) !== "available") throw new Error("This browser has no built-in model ready. Choose the local model in Settings, AI, or open Research Workspace in Chrome.");
        const prep = await api.post<{ sources: AiSource[]; messages: { role: string; content: string }[] }>("/ai/prepare", body);
        const t0 = Date.now();
        const answer = await browserAnswer(prep.messages);
        c = await api.post<AiChat>("/ai/chats/save", { ...body, answer, sources: prep.sources, model: browserModelName(), ms: Date.now() - t0 });
      } else c = await api.post<AiChat>("/ai/ask", body);
      setChat(c); reloadChats();
      if (c.warning) toast(c.warning, "info");
    } catch (e) { fail(e); setText(question); } finally { setBusy(null); }
  };
  const remove = async (c: AiChatRow) => {
    if (!(await confirm({ title: "Delete this conversation?", body: "Answers you kept as notes stay in your notes.", confirm: "Delete", danger: true }))) return;
    api.del("/ai/chats/" + c.id).then(() => { if (chat?.id === c.id) setChat(null); reloadChats(); }).catch(fail);
  };
  return (
    <div className="flex-1 min-h-0 flex">
      <aside className="w-[230px] shrink-0 border-r border-line overflow-auto bg-paper" data-chats>
        <div className="p-2 border-b border-line"><button className="btn w-full justify-center" onClick={() => { setChat(null); setText(""); }}><Icon name="plus" size={12} /> New conversation</button></div>
        {chats?.map((c) => (
          <div key={c.id} className={"group flex items-start gap-1 px-3 py-2 border-b border-line cursor-pointer " + (chat?.id === c.id ? "bg-wash" : "hover:bg-wash")} onClick={() => open(c.id)}>
            <div className="flex-1 min-w-0"><div className="truncate text-[12.5px]">{c.title || "Untitled"}</div><div className="mono text-muted text-[10px]">{fmtDateTime(c.updated_at)}</div></div>
            <button className="opacity-0 group-hover:opacity-100 text-muted hover:text-accent2" aria-label="Delete conversation" onClick={(e) => { e.stopPropagation(); remove(c); }}>×</button>
          </div>
        ))}
      </aside>
      <div className="flex-1 min-w-0 flex flex-col">
        <div className="flex-1 overflow-auto" data-chat>
          <div className="mx-auto px-8 py-6" style={{ maxWidth: "86ch" }}>
            {!chat && !busy && <Empty title="Ask your library">The assistant looks up the passages that fit your question, shows them with document and page, and answers only from them. Check each statement against its page before you use it.</Empty>}
            {chat?.messages.map((m) => m.role === "user"
              ? <div key={m.id} className="mb-3 mt-6 first:mt-0"><div className="label mb-0.5">Question</div><div className="font-serif text-[16px]">{m.content}</div></div>
              : <Answer key={m.id} m={m} />)}
            {busy && <div className="mt-6"><div className="label mb-0.5">Question</div><div className="font-serif text-[16px]">{busy}</div><div className="label mt-3" data-busy>Looking up passages and writing an answer on {ai.provider === "browser" ? "this browser" : ai.provider === "ollama" ? "this Mac" : ai.provider} · {since} s</div></div>}
            <div ref={end} />
          </div>
        </div>
        <form className="flex items-end gap-2 px-6 py-3 border-t border-line shrink-0" onSubmit={(e) => { e.preventDefault(); ask(); }} data-ask>
          <textarea className="input flex-1 min-h-[38px] max-h-40" rows={1} aria-label="Question" placeholder="Ask a question about your sources" value={text} onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); } }} />
          <select className="input w-auto max-w-[200px]" aria-label="Limit to project" value={project} onChange={(e) => setProject(e.target.value)} disabled={!!chat}>
            <option value="">Whole library</option>{boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <button className="btn-primary" disabled={!text.trim() || !!busy}>Ask</button>
        </form>
      </div>
    </div>
  );
}

function Answer({ m }: { m: AiMessage }) {
  const { fail, toast } = useApp();
  const [open, setOpen] = useState(false);
  const byN = new Map(m.sources.map((s) => [s.n, s]));
  const parts = m.content.split(/(\[S\d+\])/g);
  const c = m.checks;
  const problems = [
    c.no_sources && "No passage was found in the library, so nothing here is backed by a source.",
    c.invalid_tags?.length > 0 && `${c.invalid_tags.length} source tag${c.invalid_tags.length === 1 ? "" : "s"} point${c.invalid_tags.length === 1 ? "s" : ""} at a passage that does not exist (${c.invalid_tags.map((n) => "S" + n).join(", ")}).`,
    c.unverified_quotes > 0 && `${c.unverified_quotes} quotation${c.unverified_quotes === 1 ? " is" : "s are"} not found word for word in the cited passage.`,
    c.sentences_without_source > 0 && `${c.sentences_without_source} of ${c.sentences} sentences carry no source tag.`,
  ].filter(Boolean) as string[];
  return (
    <div className="mb-2 pl-4 border-l-2 border-line" data-answer={m.id}>
      <div className="label mb-1"><span className="text-accent2">AI-generated, not verified</span> · {m.provider === "ollama" ? "on this Mac" : m.provider === "browser" ? "in the browser" : m.provider === "codex" ? "ChatGPT through Codex (external)" : m.provider + " (external)"} · {m.model}</div>
      <div className="font-serif text-[15.5px] leading-relaxed whitespace-pre-wrap">
        {parts.map((p, i) => {
          const t = /^\[S(\d+)\]$/.exec(p);
          if (!t) return <span key={i}>{p}</span>;
          const s = byN.get(Number(t[1]));
          return s
            ? <a key={i} href={href("read/" + s.doc_id, { page: s.page })} title={`${s.title}, ${s.place}`} className="mono text-[11px] align-baseline px-1 border border-line rounded-sm hover:border-accent hover:text-accent mx-0.5" data-cite={s.n}>{s.cite || s.title.slice(0, 28)}, {s.place.replace("PDF page", "PDF p.")}</a>
            : <span key={i} className="mono text-[11px] px-1 border border-accent2 text-accent2 rounded-sm mx-0.5" title="The model named a passage that was not given to it">{p} does not exist</span>;
        })}
      </div>
      <div className={"mt-2 text-[12px] " + (problems.length ? "text-accent2" : "text-muted")} data-checks>
        <div className="label mb-0.5">{problems.length ? "Automatic check found problems" : "Automatic check"}</div>
        {problems.length ? problems.map((p) => <div key={p}>{p}</div>) : <div>Every source tag points at a passage shown below{c.quotes?.length ? ", and every quotation stands word for word in its passage" : ""}. This does not prove that the statements are right: read the pages.</div>}
      </div>
      <div className="flex items-center gap-3 mt-2">
        <button className="label hover:text-ink" onClick={() => setOpen(!open)} aria-expanded={open}>{open ? "Hide" : "Show"} the {m.sources.length} passages given to the model</button>
        <button className="label hover:text-ink" onClick={() => api.post<{ note_id: number }>(`/ai/messages/${m.id}/note`).then((r) => toast("Kept as a note, labelled AI-generated and unverified.", "ok", { label: "Open", run: () => nav("notes/" + r.note_id) })).catch(fail)}>Keep as note</button>
      </div>
      {open && <div className="mt-2" data-sources>{m.sources.map((s) => <SourceCard key={s.n} s={s} cited={c.cited?.includes(s.n)} />)}</div>}
    </div>
  );
}

function SourceCard({ s, cited }: { s: AiSource; cited?: boolean }) {
  return (
    <div className="py-2 border-t border-line" data-source={s.n}>
      <a className="mono text-[11px] hover:text-accent" href={href("read/" + s.doc_id, { page: s.page })}>
        <span className={cited ? "text-accent" : "text-muted"}>S{s.n}</span> · {s.cite ? s.cite + ". " : ""}{s.title} · {s.place}{s.printed_label ? ` · printed p. ${s.printed_label} (label in the file, unverified)` : ""} · found by {s.found_by}{s.similarity != null ? ` (${s.similarity})` : ""}
      </a>
      <div className="text-[12.5px] text-muted mt-0.5 whitespace-pre-wrap">{s.text}</div>
    </div>
  );
}

// ---------- search by meaning

function Search() {
  const { boot } = useApp();
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [project, setProject] = useState("");
  const { data, error, loading } = useLoad<{ results: AiSource[]; warning: string }>(() => (q ? api.get("/ai/search", { q, project, k: 15 }) : Promise.resolve({ results: [], warning: "" })), [q, project]);
  return (
    <div className="flex-1 overflow-auto"><div className="max-w-[900px] px-6 py-5" data-ai-search>
      <form className="flex gap-2 mb-2" onSubmit={(e) => { e.preventDefault(); setQ(text.trim()); }}>
        <input className="input flex-1" autoFocus aria-label="Search by meaning" placeholder="Describe what you are looking for, in your own words" value={text} onChange={(e) => setText(e.target.value)} />
        <select className="input w-auto max-w-[200px]" aria-label="Limit to project" value={project} onChange={(e) => setProject(e.target.value)}><option value="">Whole library</option>{boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
        <button className="btn-primary" disabled={!text.trim()}>Search</button>
      </form>
      <p className="text-muted mb-4">Finds passages that mean something similar, even with other words, and combines that with the normal word search. Each result is a real passage with its document and page. No text is generated here.</p>
      {error && <ErrorNote text={error} />}
      {data?.warning && <p className="text-accent2 mb-3" data-warning>{data.warning}</p>}
      {q && loading && <p className="label">Searching</p>}
      {q && data && !loading && data.results.length === 0 && <p className="text-muted">No passage found.</p>}
      {data?.results.map((s) => <SourceCard key={s.n} s={s} />)}
    </div></div>
  );
}

// ---------- suggestions waiting for a decision

export function SuggestionCard({ s, onDone }: { s: AiSuggestion; onDone: () => void }) {
  const { fail, toast } = useApp();
  const [picked, setPicked] = useState<Set<string>>(new Set(s.kind === "keywords" ? s.payload.keywords.filter((k: any) => k.in_text).map((k: any) => k.term) : []));
  const decide = (action: "approve" | "reject") => api.post<AiSuggestion>("/ai/suggestions/" + s.id, { action, keywords: s.kind === "keywords" ? [...picked] : undefined })
    .then((r) => { toast(action === "approve" ? (r.note_id ? "Kept as a note, labelled AI-generated and unverified." : "Applied and marked as coming from AI.") : "Rejected. Nothing was changed.", "ok"); onDone(); }).catch(fail);
  const p = s.payload;
  return (
    <div className="py-3 border-b border-line" data-suggestion={s.id}>
      <div className="label mb-1"><span className="text-accent2">AI suggestion, not verified</span> · {s.model} · {s.kind === "doc_type" ? "document type" : s.kind}</div>
      <a className="font-serif text-[14.5px] hover:text-accent" href={href("read/" + s.doc_id)}>{s.doc_title || s.doc_filename}</a>
      {s.kind === "doc_type" && <div className="mt-1">Type: <b>{TYPE_LABEL[p.type] || p.type}</b> <span className="text-muted">(now: {TYPE_LABEL[p.current] || p.current})</span><div className="text-muted text-[12.5px]">Reason given by the model: {p.reason}</div></div>}
      {s.kind === "keywords" && (
        <div className="mt-1">
          <div className="flex flex-wrap gap-1.5">{p.keywords.map((k: any) => (
            <label key={k.term} className={"chip cursor-pointer " + (k.in_text ? "" : "border-accent2 text-accent2")} title={k.in_text ? "This term occurs in the text" : "This term does not occur in the text that was read"}>
              <input type="checkbox" className="mr-1" checked={picked.has(k.term)} onChange={() => setPicked((o) => { const n = new Set(o); n.has(k.term) ? n.delete(k.term) : n.add(k.term); return n; })} />{k.term}{k.in_text ? "" : " (not in the text)"}
            </label>))}</div>
          <div className="text-muted text-[12.5px] mt-1">Approving replaces the keywords of the document{p.current ? ` (now: ${p.current})` : ""} with the ticked ones.</div>
        </div>
      )}
      {s.kind === "summary" && (
        <div className="mt-1">
          <div className="font-serif text-[14.5px] leading-relaxed whitespace-pre-wrap">{p.summary.split(/(\[p\. ?\d+\])/g).map((x: string, i: number) => {
            const t = /^\[p\. ?(\d+)\]$/.exec(x);
            if (!t) return <span key={i}>{x}</span>;
            return p.invalid_pages.includes(Number(t[1])) ? <span key={i} className="mono text-[11px] text-accent2 border border-accent2 px-1 rounded-sm mx-0.5">{x} was not read</span>
              : <a key={i} className="mono text-[11px] border border-line px-1 rounded-sm mx-0.5 hover:text-accent" href={href("read/" + s.doc_id, { page: t[1] })}>{p.place} {t[1]}</a>;
          })}</div>
          <div className={"text-[12.5px] mt-1 " + (p.invalid_pages.length ? "text-accent2" : "text-muted")}>The model read {p.pages_read} of {p.pages_total} pages.{p.invalid_pages.length ? ` It cites ${p.invalid_pages.length} page number(s) that it was not given.` : ""} Approving keeps the summary as a note marked AI-generated.</div>
        </div>
      )}
      {s.status === "pending" ? (
        <div className="flex gap-1.5 mt-2"><button className="btn-primary" onClick={() => decide("approve")} disabled={s.kind === "keywords" && picked.size === 0}>Approve</button><button className="btn" onClick={() => decide("reject")}>Reject</button></div>
      ) : <div className="label mt-1">{s.status}</div>}
    </div>
  );
}

function Suggestions() {
  const [status, setStatus] = useState("pending");
  const { data, error, reload } = useLoad<AiSuggestion[]>(() => api.get("/ai/suggestions", { status }), [status]);
  return (
    <div className="flex-1 overflow-auto"><div className="max-w-[900px] px-6 py-5" data-ai-suggestions>
      <div className="flex items-center gap-2 mb-2">
        <p className="text-muted flex-1">Classification, keywords and summaries proposed by the model. Nothing is applied until you approve it. Ask for them on a document: Library, select a document, section “AI suggestions”.</p>
        <select className="input w-auto" aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}><option value="pending">Waiting</option><option value="approved">Approved</option><option value="rejected">Rejected</option></select>
      </div>
      {error && <ErrorNote text={error} />}
      {data && data.length === 0 && <Empty title={status === "pending" ? "Nothing is waiting" : "None"} />}
      {data?.map((s) => <SuggestionCard key={s.id} s={s} onDone={reload} />)}
    </div></div>
  );
}

/** Buttons on a document: ask the local model for a suggestion. Shown only while AI is switched on. */
export function DocAi({ docId, onChanged }: { docId: number; onChanged: () => void }) {
  const ai = useAi();
  const { fail } = useApp();
  const [busy, setBusy] = useState("");
  const { data, reload } = useLoad<AiSuggestion[]>(() => (ai ? api.get("/ai/suggestions", { status: "pending", doc_id: docId }) : Promise.resolve([])), [docId, !!ai]);
  if (!ai) return null;
  const run = (what: string) => { setBusy(what); api.post(`/ai/documents/${docId}/${what}`).then(reload).catch(fail).finally(() => setBusy("")); };
  return (
    <div className="px-4 py-3 border-t border-line" data-doc-ai>
      <div className="label mb-1.5">AI suggestions <span className="normal-case text-muted">({ai.provider === "ollama" ? "on this Mac" : ai.provider === "codex" ? "ChatGPT through Codex, external" : ai.provider})</span></div>
      {ai.provider === "browser" ? <p className="text-muted text-[12px]">These need the local model (Ollama). The browser's built-in model is used for conversations only.</p> : (
        <div className="flex flex-wrap gap-1.5">
          {([["classify", "Suggest type"], ["keywords", "Suggest keywords"], ["summarize", "Summarise"]] as const).map(([k, l]) => <button key={k} className="btn" disabled={!!busy} onClick={() => run(k)}>{busy === k ? "Working" : l}</button>)}
        </div>
      )}
      {data?.map((s) => <SuggestionCard key={s.id} s={s} onDone={() => { reload(); onChanged(); }} />)}
    </div>
  );
}
