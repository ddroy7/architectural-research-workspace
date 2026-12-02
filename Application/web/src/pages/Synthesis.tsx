// Research synthesis: findings of a project, each with the evidence linked to it from saved quotations, literature
// review cells and precedent answers. A finding is a note of the kind "finding", so it also appears in Research
// Notes. The application writes nothing here: the statement is the user's, the evidence is what was linked.
import { useMemo, useState } from "react";
import { api, type Doc } from "../api";
import { RecoveredBar, SaveLabel, useAutosave } from "../autosave";
import { href, nav, useApp } from "../store";
import { ListHint, AutoTextarea, copyLater, download, Empty, ErrorNote, Icon, IconBtn, Inline, Menu, Modal, useDebounced, useLoad } from "../ui";

type Stance = "supports" | "contradicts" | "context";
interface Evidence {
  id: number; note_id: number; kind: "quotation" | "cell" | "answer" | "document" | "precedent"; stance: Stance; comment: string; pages: string;
  annotation_id: number | null; doc_id: number | null; row_id: number | null; column_id: number | null; precedent_id: number | null; field_id: number | null;
  missing: boolean; changed: boolean; text: string; source: string; where: string; href: string; label: string; status: string; origin_words: string; check_words?: string;
}
interface Finding {
  id: number; title: string; body: string; verified: number; updated_at: string; projects: number[]; evidence: Evidence[];
  counts: Record<Stance, number>; sources: { literature: number; precedents: number }; attention: number;
}
interface Candidates {
  quotations: { annotation_id: number; text: string; source: string; where: string; title: string | null; doc_id: number }[];
  cells: { row_id: number; column_id: number; text: string; source: string; where: string; origin_words: string; matrix_id: number }[];
  answers: { precedent_id: number; field_id: number; text: string; source: string; where: string; status_words: string }[];
  totals: { quotations: number; cells: number; answers: number }; limit: number;
}
const STANCE: Record<Stance, string> = { supports: "Supports", contradicts: "Contradicts", context: "Context" };
const STANCE_HEAD: Record<Stance, string> = { supports: "Supporting evidence", contradicts: "Contradicting evidence", context: "Context" };
const STANCE_COLOR: Record<Stance, string> = { supports: "var(--accent)", contradicts: "var(--accent2)", context: "var(--muted)" };
const KIND_CHIP: Record<Evidence["kind"], string> = { quotation: "Quotation", cell: "Literature review", answer: "Precedent analysis", document: "Source", precedent: "Precedent" };

export default function Findings({ projectId }: { projectId: number }) {
  const { route, fail, prompt, toast } = useApp();
  const { data, error, set, reload } = useLoad<Finding[]>(() => api.get("/findings", { project: projectId }), [projectId]);
  const open = route.query.finding ? Number(route.query.finding) : null;
  const view = route.query.view === "table" ? "table" : "list";
  const go = (q: Record<string, unknown>) => nav(`projects/${projectId}/findings`, q);
  const put = (f: Finding) => set((cur) => (cur ? (cur.some((x) => x.id === f.id) ? cur.map((x) => (x.id === f.id ? f : x)) : [f, ...cur]) : [f]));
  const create = async () => {
    const title = await prompt({ title: "New finding", label: "State the finding in one line (you can change it later)", confirm: "Create finding" });
    if (!title?.trim()) return;
    try { const f = await api.post<Finding>("/findings", { title: title.trim(), project: projectId }); put(f); go({ finding: f.id }); } catch (e) { fail(e); }
  };
  const copy = async (ids?: number[]) => {
    const req = api.get<{ text: string }>("/export/findings", ids ? { ids: ids.join(",") } : { project: projectId });
    const ok = await copyLater(req.then((r) => r.text));
    try { await req; toast(ok ? "Copied with evidence, citations and sources." : "The text could not be put on the clipboard.", ok ? "ok" : "error"); } catch (e) { fail(e); }
  };
  if (error) return <ErrorNote text={error} />;
  if (!data) return <div className="p-6 label">Loading</div>;
  const cur = data.find((f) => f.id === open) || null;
  return (
    <div className="h-full flex min-h-0" data-findings>
      <div className="w-[320px] shrink-0 border-r border-line flex flex-col min-h-0">
        <div className="p-3 border-b border-line flex items-center gap-2 flex-wrap">
          <button className="btn-primary" onClick={create}><Icon name="plus" size={12} /> New finding</button>
          <div className="flex-1" />
          <Menu align="right" title="Copy or export all findings of this project" button={<><Icon name="download" size={12} /> All <Icon name="chevD" size={10} /></>} items={[
            { label: "Copy all findings with evidence and citations", onClick: () => copy() },
            { sep: true, label: "" },
            { label: "Export as Word document (.docx)", onClick: () => download(`/api/export/findings?project=${projectId}&format=docx&download=1`) },
            { label: "Export as Markdown", onClick: () => download(`/api/export/findings?project=${projectId}&format=md&download=1`) },
            { label: "Export as plain text", onClick: () => download(`/api/export/findings?project=${projectId}&format=txt&download=1`) },
          ]} />
          <div className="flex border border-line rounded overflow-hidden w-full">
            {([["list", "Findings"], ["table", "Findings against sources"]] as const).map(([k, l]) => <button key={k} aria-pressed={view === k} className={"flex-1 h-6 text-[11px] " + (view === k ? "bg-accent text-paper" : "hover:bg-wash")} onClick={() => go({ view: k === "table" ? "table" : undefined, finding: k === "table" ? undefined : open || undefined })}>{l}</button>)}
          </div>
        </div>
        <div className="flex-1 overflow-auto">
          {data.length === 0 && <p className="p-4 text-muted text-[12.5px]">No findings yet. A finding is a statement of your own, with the evidence that supports or contradicts it linked from your quotations, your literature review and your precedent analysis.</p>}
          {data.map((f) => (
            <button key={f.id} data-finding={f.id} className={"block w-full text-left px-3 py-2.5 border-b border-line hover:bg-wash " + (f.id === open && view === "list" ? "bg-wash" : "")} onClick={() => go({ finding: f.id })}>
              <div className="font-serif text-[14.5px] leading-snug">{f.title || "Untitled finding"}</div>
              <div className="mono text-[10px] uppercase tracking-wider mt-1 flex flex-wrap gap-x-2">
                <span className={f.verified ? "text-accent" : "text-accent2"}>{f.verified ? "verified" : "not verified"}</span>
                <span className="text-muted">{f.counts.supports} for · {f.counts.contradicts} against · {f.sources.literature} sources · {f.sources.precedents} precedents</span>
                {f.attention > 0 && <span className="text-accent2">{f.attention} to check</span>}
              </div>
            </button>
          ))}
        </div>
      </div>
      <div className="flex-1 min-w-0 overflow-auto">
        {view === "table" ? <SourceTable findings={data} open={(id) => go({ finding: id })} />
          : cur ? <FindingEditor key={cur.id} f={cur} projectId={projectId} put={put} onDeleted={() => { reload(); go({}); }} copy={() => copy([cur.id])} />
            : <Empty title="Choose a finding">Open a finding on the left, or create one. “Findings against sources” shows which source or precedent supports or contradicts which finding.</Empty>}
      </div>
    </div>
  );
}

function FindingEditor({ f, projectId, put, onDeleted, copy }: { f: Finding; projectId: number; put: (f: Finding) => void; onDeleted: () => void; copy: () => void }) {
  const { fail, confirm, toast } = useApp();
  const [title, setTitle] = useState(f.title);
  const [body, setBody] = useState(f.body);
  const [base] = useState({ title: f.title, body: f.body });
  const [picking, setPicking] = useState(false);
  const value = useMemo(() => ({ title, body }), [title, body]);
  // The statement saves like every note (autosave.tsx): after a pause, on leaving, and when the window is closed.
  const auto = useAutosave(`note:${f.id}`, value, base, async (v) => {
    const n = await api.patch<{ verified: number; updated_at: string }>("/notes/" + f.id, { title: v.title, body: v.body });
    put({ ...f, title: v.title, body: v.body, verified: n.verified, updated_at: n.updated_at });
  }, { label: "Finding “" + (title || "Untitled finding") + "”" });
  const reloadOne = () => api.get<Finding>("/findings/" + f.id).then(put).catch(fail);
  const verify = async (v: boolean) => {
    try { await auto.flush(); await api.patch("/notes/" + f.id, { verified: v }); await reloadOne(); } catch (e) { fail(e); }
  };
  const patchEv = (e: Evidence, body: Record<string, unknown>) => api.patch<Finding>("/note-evidence/" + e.id, body).then(put).catch(fail);
  const removeEv = async (e: Evidence) => {
    if (e.comment && !(await confirm({ title: "Remove this evidence from the finding?", body: "Your comment on it is deleted with the link. The quotation, cell or answer itself is not touched.", confirm: "Remove link", danger: true }))) return;
    api.del<Finding>("/note-evidence/" + e.id).then(put).catch(fail);
  };
  const remove = async () => {
    if (!(await confirm({ title: "Delete this finding?", body: "The statement and its links to the evidence are deleted. The evidence itself (quotations, literature review, precedents) is not touched.", confirm: "Delete finding", danger: true }))) return;
    try { auto.markSaved({ title, body }); await api.del("/notes/" + f.id); toast("Finding deleted.", "ok"); onDeleted(); } catch (e) { fail(e); }
  };
  const noEvidence = f.evidence.length === 0;
  return (
    <div className="max-w-[860px] px-6 py-5" data-finding-editor={f.id}>
      <RecoveredBar a={auto} onRestore={(v) => { setTitle(v.title); setBody(v.body); }} />
      <div className="flex items-center gap-2 mb-2 flex-wrap">
        <span className="label flex-1">Finding, in my own words</span>
        <SaveLabel a={auto} />
        <button className="btn" onClick={copy} title="Copy this finding with its evidence, citations and sources, ready to paste"><Icon name="copy" size={12} /> Copy with citations</button>
        <a className="btn" href={href("notes/" + f.id)} title="Open in Research Notes (tags, projects, version history)">Open as note</a>
        <IconBtn icon="trash" title="Delete finding" onClick={remove} />
      </div>
      <AutoTextarea aria-label="Finding" className="w-full bg-transparent h-serif text-[22px] leading-snug focus:outline-none border-b border-transparent focus:border-accent" placeholder="State the finding" value={title} onChange={(e) => setTitle(e.target.value.replace(/\n/g, " "))} />
      <AutoTextarea aria-label="Explanation" className="input mt-3 font-serif text-[15px] leading-relaxed min-h-[70px]" placeholder="Explain the finding: what the evidence shows together, where it is thin, what follows (Markdown)" value={body} onChange={(e) => setBody(e.target.value)} />
      <label className={"flex items-center gap-2 mt-3 text-[12.5px] " + (f.verified ? "text-accent" : "text-accent2")} title="Tick after reading the linked evidence again. The tick is removed when the statement or its evidence changes.">
        <input type="checkbox" aria-label="Verified against the linked evidence" checked={!!f.verified} onChange={(e) => verify(e.target.checked)} />
        {f.verified ? "Verified by me against the linked evidence" : noEvidence ? "Not verified. No evidence is linked yet." : "Not verified. Tick after checking the statement against the evidence below; a later change unticks this again."}
      </label>

      <div className="flex items-center gap-3 mt-7 border-b border-ink/70 pb-1">
        <h2 className="h-serif text-[18px]">Evidence</h2>
        <span className="mono text-muted">{f.evidence.length} linked · {f.sources.literature} source{f.sources.literature === 1 ? "" : "s"} · {f.sources.precedents} precedent{f.sources.precedents === 1 ? "" : "s"}</span>
        <div className="flex-1" />
        <button className="btn" onClick={() => setPicking(true)}><Icon name="plus" size={12} /> Link evidence</button>
      </div>
      {noEvidence && <p className="text-muted py-3">Nothing linked yet. Link saved quotations, cells of your literature review and answers of your precedent analysis, and say for each whether it supports or contradicts the finding.</p>}
      {(Object.keys(STANCE_HEAD) as Stance[]).map((s) => {
        const items = f.evidence.filter((e) => e.stance === s);
        if (!items.length) return null;
        return (
          <section key={s} className="mt-4" data-stance={s}>
            <div className="label mb-1" style={{ color: STANCE_COLOR[s] }}>{STANCE_HEAD[s]} · {items.length}</div>
            {items.map((e) => (
              <div key={e.id} data-evidence={e.id} className="group grid grid-cols-[1fr_auto] gap-x-3 py-2.5 border-b border-line pl-3" style={{ boxShadow: `inset 3px 0 0 ${STANCE_COLOR[e.stance]}` }}>
                <div className="min-w-0">
                  <div className="mono text-[10px] uppercase tracking-wider text-muted mb-1 flex flex-wrap gap-x-2">
                    <span className="chip">{KIND_CHIP[e.kind]}</span><span>{e.origin_words}</span>{e.status && <span>· {e.status}</span>}
                  </div>
                  {e.text && <div className={"font-serif text-[14.5px] leading-relaxed " + (e.kind === "quotation" ? "" : "text-ink")}>{e.kind === "quotation" ? `“${e.text}”` : e.text}</div>}
                  <div className="mono text-muted mt-1">
                    {e.missing ? <span className="text-accent2">This evidence is no longer available. The link is kept with the wording it had.</span>
                      : <a className="hover:text-accent underline-offset-2 hover:underline" href={"#/" + e.href} title="Open where this evidence stands">{e.source}{e.kind !== "answer" && e.kind !== "precedent" && e.label && e.label !== e.source ? ", " + e.label : ""} · {e.where}</a>}
                  </div>
                  {e.changed && <div className="text-[12px] text-accent2 mt-1 flex items-center gap-2 flex-wrap" data-changed><Icon name="warn" size={12} /> The linked text was rewritten after you linked it. Read it again.
                    <button className="btn h-6" onClick={() => patchEv(e, { accept_change: true })}>I have read it, the link still holds</button></div>}
                  {e.check_words && <div className="text-[12px] text-accent2 mt-1 flex items-start gap-1.5"><Icon name="warn" size={12} className="mt-0.5 shrink-0" />{e.check_words}</div>}
                  <Inline label="My comment on this evidence" className="text-[12.5px] mt-1" placeholder="Why this is evidence, in your words (optional)" value={e.comment} onSave={(v) => patchEv(e, { comment: v })} />
                </div>
                <div className="flex items-start gap-1">
                  <select className="input w-auto h-6" aria-label="How this evidence relates to the finding" value={e.stance} onChange={(ev) => patchEv(e, { stance: ev.target.value })}>
                    {(Object.keys(STANCE) as Stance[]).map((k) => <option key={k} value={k}>{STANCE[k]}</option>)}
                  </select>
                  <IconBtn icon="x" title="Remove this evidence from the finding" onClick={() => removeEv(e)} />
                </div>
              </div>
            ))}
          </section>
        );
      })}
      {picking && <EvidencePicker f={f} projectId={projectId} onClose={() => setPicking(false)} put={put} />}
    </div>
  );
}

/** One search across saved quotations, literature review cells and precedent answers. */
function EvidencePicker({ f, projectId, onClose, put }: { f: Finding; projectId: number; onClose: () => void; put: (f: Finding) => void }) {
  const { fail } = useApp();
  const [text, setText] = useState("");
  const dq = useDebounced(text, 250);
  const [all, setAll] = useState(false);
  const [stance, setStance] = useState<Stance>("supports");
  const [tab, setTab] = useState<"quotations" | "cells" | "answers" | "source">("quotations");
  const { data } = useLoad<Candidates>(() => api.get("/findings/candidates", { q: dq, project: all ? undefined : projectId, limit: 60 }), [dq, all, projectId]);
  const { data: docs } = useLoad<{ items: Doc[]; total?: number }>(() => (tab === "source" ? api.get("/documents", { q: dq, project: all ? undefined : projectId, limit: 60 }) : Promise.resolve({ items: [] })), [dq, all, tab, projectId]);
  const [pages, setPages] = useState("");
  const has = (pred: (e: Evidence) => boolean) => f.evidence.some(pred);
  const add = (body: Record<string, unknown>) => api.post<Finding>(`/findings/${f.id}/evidence`, { ...body, stance }).then(put).catch(fail);
  const more = (shown: number, total: number) => total > shown ? <p className="text-muted text-[12px] py-2">Showing {shown} of {total}. Type words above to narrow the list.</p> : null;
  const row = (key: string, linked: boolean, onAdd: () => void, head: string, body: string, sub: string, quote = false) => (
    <div key={key} className="grid grid-cols-[1fr_auto] gap-x-3 py-2 border-b border-line">
      <div className="min-w-0">
        <div className="mono text-[10px] uppercase tracking-wider text-muted">{head}</div>
        <div className="font-serif text-[13.5px] leading-snug line-clamp-4">{quote ? `“${body}”` : body}</div>
        <div className="mono text-muted text-[10.5px]">{sub}</div>
      </div>
      {linked ? <span className="chip self-start">linked</span> : <button className="btn h-6 self-start" onClick={onAdd}>Link as {STANCE[stance].toLowerCase()}</button>}
    </div>
  );
  return (
    <Modal title="Link evidence to the finding" width={760} onClose={onClose} footer={<button className="btn-primary" onClick={onClose}>Done</button>}>
      <div className="flex items-center gap-2 mb-2 flex-wrap">
        <input autoFocus className="input flex-1 min-w-[200px]" placeholder="Words in the evidence, the source or the criterion" aria-label="Search evidence" value={text} onChange={(e) => setText(e.target.value)} />
        <select className="input w-auto" aria-label="Link as" value={stance} onChange={(e) => setStance(e.target.value as Stance)}>
          {(Object.keys(STANCE) as Stance[]).map((k) => <option key={k} value={k}>Link as: {STANCE[k].toLowerCase()}</option>)}
        </select>
        <label className="flex items-center gap-1.5 text-[12px]"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> Also outside this project</label>
      </div>
      <div className="flex border border-line rounded overflow-hidden mb-2" role="tablist">
        {([["quotations", "Saved quotations"], ["cells", "Literature review"], ["answers", "Precedent analysis"], ["source", "A source with pages"]] as const).map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={"flex-1 h-7 text-[12px] " + (tab === k ? "bg-accent text-paper" : "hover:bg-wash")} onClick={() => setTab(k)}>
            {l}{data && k !== "source" ? ` (${data.totals[k]})` : ""}
          </button>
        ))}
      </div>
      <div className="max-h-[50vh] overflow-auto" data-evidence-picker>
        {tab === "quotations" && <>{data?.quotations.map((q) => row("q" + q.annotation_id, has((e) => e.annotation_id === q.annotation_id), () => add({ kind: "quotation", annotation_id: q.annotation_id }), "Exact wording from the source", q.text, `${q.source} · ${q.where}`, true))}
          {data && data.quotations.length === 0 && <p className="text-muted py-3">No saved quotation fits. Quotations are saved in the reader, or from “Search in texts” in the library.</p>}{data && more(data.quotations.length, data.totals.quotations)}</>}
        {tab === "cells" && <>{data?.cells.map((c) => row("c" + c.row_id + ":" + c.column_id, has((e) => e.row_id === c.row_id && e.column_id === c.column_id), () => add({ kind: "cell", row_id: c.row_id, column_id: c.column_id }), c.origin_words, c.text, `${c.source} · ${c.where}`))}
          {data && data.cells.length === 0 && <p className="text-muted py-3">No written cell of a literature review fits.</p>}{data && more(data.cells.length, data.totals.cells)}</>}
        {tab === "answers" && <>{data?.answers.map((a) => row("a" + a.precedent_id + ":" + a.field_id, has((e) => e.kind === "answer" && e.precedent_id === a.precedent_id && e.field_id === a.field_id), () => add({ kind: "answer", precedent_id: a.precedent_id, field_id: a.field_id }), "My precedent analysis · " + a.status_words, a.text, `${a.source} · ${a.where}`))}
          {data && data.answers.length === 0 && <p className="text-muted py-3">No answer of the precedent analysis fits.</p>}{data && more(data.answers.length, data.totals.answers)}</>}
        {tab === "source" && <>
          <label className="flex items-center gap-2 mb-2"><span className="label whitespace-nowrap">Pages, as you read them</span><input className="input mono w-40" placeholder="for example 12-14" aria-label="Pages" value={pages} onChange={(e) => setPages(e.target.value)} /><span className="text-muted text-[12px]">Shown as “entered by me”. For exact wording, save a quotation instead.</span></label>
          {docs?.items.map((d) => row("d" + d.id, has((e) => e.kind === "document" && e.doc_id === d.id && e.pages === pages.trim()), () => add({ kind: "document", doc_id: d.id, pages }), "A source, without a quotation", d.title || d.filename || "Untitled", [d.authors, d.year].filter(Boolean).join(" · ")))}
          <ListHint data={docs} />
        </>}
      </div>
    </Modal>
  );
}

/** Which source or precedent supports or contradicts which finding: the comparison across sources. */
function SourceTable({ findings, open }: { findings: Finding[]; open: (id: number) => void }) {
  const cols = new Map<string, { label: string; kind: string; href: string }>();
  for (const f of findings) for (const e of f.evidence) {
    if (e.missing) continue;
    const key = e.kind === "answer" || e.kind === "precedent" ? "p" + e.precedent_id : "d" + e.doc_id;
    if (!cols.has(key)) cols.set(key, { label: e.source, kind: key[0] === "p" ? "Precedent" : "Source", href: key[0] === "p" ? href("precedents/" + e.precedent_id) : href("read/" + e.doc_id) });
  }
  const keys = [...cols.keys()].sort((a, b) => a[0].localeCompare(b[0]) || cols.get(a)!.label.localeCompare(cols.get(b)!.label));
  if (!findings.length) return <Empty title="No findings yet" />;
  if (!keys.length) return <Empty title="No evidence linked yet">Link evidence to your findings; this table then shows which source and which precedent supports or contradicts each of them.</Empty>;
  return (
    <div className="p-6" data-source-table>
      <p className="text-muted mb-3 max-w-[760px]">Each column is a source from the library or a precedent. A mark says that evidence from it is linked to the finding: + supports, − contradicts, · context. The number is how many pieces. An empty cell means only that nothing is linked, not that the source is silent.</p>
      <div className="overflow-auto border-t border-r border-line">
        <table className="border-collapse text-[12.5px]">
          <thead><tr>
            <th className="sticky left-0 bg-bg text-left align-bottom p-2 border-b border-line min-w-[260px] label">Finding</th>
            {keys.map((k) => <th key={k} className="text-left align-bottom p-2 border-l border-b border-line font-normal min-w-[120px] max-w-[170px]"><div className="label">{cols.get(k)!.kind}</div><a className="hover:text-accent font-medium" href={cols.get(k)!.href}>{cols.get(k)!.label}</a></th>)}
          </tr></thead>
          <tbody>
            {findings.map((f) => (
              <tr key={f.id}>
                <th className="sticky left-0 bg-bg text-left align-top p-2 border-b border-line font-normal"><button className="font-serif text-[14px] text-left hover:text-accent" onClick={() => open(f.id)}>{f.title || "Untitled finding"}</button>
                  <div className={"mono text-[10px] uppercase " + (f.verified ? "text-accent" : "text-accent2")}>{f.verified ? "verified" : "not verified"}</div></th>
                {keys.map((k) => {
                  const mine = f.evidence.filter((e) => !e.missing && (k[0] === "p" ? (e.kind === "answer" || e.kind === "precedent") && "p" + e.precedent_id === k : e.kind !== "answer" && e.kind !== "precedent" && "d" + e.doc_id === k));
                  const n = (s: Stance) => mine.filter((e) => e.stance === s).length;
                  return (
                    <td key={k} data-mark={`${f.id}:${k}`} className="align-top p-2 border-l border-b border-line mono">
                      {n("supports") > 0 && <span style={{ color: STANCE_COLOR.supports }} title="supports">+{n("supports")} </span>}
                      {n("contradicts") > 0 && <span style={{ color: STANCE_COLOR.contradicts }} title="contradicts">−{n("contradicts")} </span>}
                      {n("context") > 0 && <span style={{ color: STANCE_COLOR.context }} title="context">·{n("context")}</span>}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
