// Precedent tools: answer inputs, the comparative matrix, collections (questionnaire applied to every member),
// side-by-side comparison, templates and reusable fields, and the pickers for images and evidence.
import { useEffect, useState } from "react";
import {
  api, cite, docTitle, FIELD_KIND_LABEL, IMAGE_EXT, IMAGE_KIND_LABEL, LOCATION_TYPE_LABEL, pagePlace, periodText, PRECEDENT_INFO, STATUS_LABEL,
  type Annotation, type AnswerStatus, type Doc, type FieldKind, type PAnswer, type PCollection, type PCollectionRow, type PEvidence, type PField,
  type PMatrix, type PrecedentRow, type PTemplate,
} from "../api";
import { href, nav, useApp, useUi } from "../store";
import { ListHint, AutoTextarea, download, Empty, ErrorNote, Field, Icon, IconBtn, Inline, Menu, Modal, UNSAVED_CLS, useDebounced, useFieldSave, useLoad } from "../ui";

// ---------------------------------------------------------------- answers

const STATUS_COLOR: Record<AnswerStatus, string> = { unverified: "var(--accent2)", analysis: "var(--muted)", verified: "var(--accent)", unknown: "var(--line-strong, #8a8a8a)" };

export function StatusSelect({ status, onChange, compact }: { status: AnswerStatus; onChange: (s: AnswerStatus) => void; compact?: boolean }) {
  return (
    <span className="inline-flex items-center gap-1" title="How far this answer can be trusted">
      <span className="w-2 h-2 rounded-full shrink-0" style={{ background: STATUS_COLOR[status] }} />
      <select aria-label="Answer status" value={status} onChange={(e) => onChange(e.target.value as AnswerStatus)}
        className={"bg-transparent font-mono text-[10px] uppercase tracking-wider focus:outline-none cursor-pointer " + (compact ? "max-w-[150px]" : "")} style={{ color: STATUS_COLOR[status] }}>
        {(Object.keys(STATUS_LABEL) as AnswerStatus[]).map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
      </select>
    </span>
  );
}

/** One answer, edited in the way that fits the field kind. Saves on blur or on choice. */
export function AnswerInput({ field, value, onSave, compact }: { field: PField; value: string; onSave: (v: string) => unknown; compact?: boolean }) {
  // Saved when the field is left, after a pause in typing, and when the page or window is left (ui.tsx, useFieldSave).
  const f = useFieldSave(value, onSave);
  const label = field.label;
  if (field.kind === "choice" || field.kind === "yesno" || field.kind === "rating") {
    const opts = field.kind === "yesno" ? ["yes", "no", "partly", "unknown"] : field.kind === "rating" ? ["1", "2", "3", "4", "5"] : field.options;
    const all = value && !opts.includes(value) ? [...opts, value] : opts;
    return (
      <select aria-label={label} className="input" value={value} onChange={(e) => onSave(e.target.value)}>
        <option value="">No answer</option>
        {all.map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    );
  }
  if (field.kind === "number" || field.kind === "text")
    return <input aria-label={label} className={"input " + (field.kind === "number" ? "mono" : "") + (f.bad ? UNSAVED_CLS : "")} inputMode={field.kind === "number" ? "decimal" : undefined} {...f.props}
      onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} />;
  return <AutoTextarea aria-label={label} className={"input " + (compact ? "text-[12.5px] leading-snug" : "font-serif text-[14.5px] leading-relaxed min-h-[52px]") + (f.bad ? UNSAVED_CLS : "")} {...f.props} />;
}

export function saveAnswer(pid: number, fid: number, body: Partial<PAnswer>): Promise<PAnswer> {
  return api.put<PAnswer>(`/precedents/${pid}/answers/${fid}`, body);
}

// ---------------------------------------------------------------- comparative matrix

const STATUS_SHORT: Record<AnswerStatus, string> = { verified: "verified", unverified: "unverified", analysis: "interpreted", unknown: "not known" };

/** The evidence of one answer, shown inside the comparison cell: wording, source and place, each opening the original. */
function EvidencePreview({ items, status }: { items: PEvidence[]; status: AnswerStatus }) {
  const [open, setOpen] = useState(false);
  if (!items.length) {
    return <span className={"mono text-[10px] " + (status === "verified" ? "text-accent2" : "text-muted")} title={status === "verified" ? "Marked as verified against sources, but no source is attached. Attach the evidence on the precedent sheet." : "Evidence is added on the precedent sheet"}>{status === "verified" ? "verified, but no evidence attached" : "no evidence"}</span>;
  }
  const shown = open ? items : items.slice(0, 1);
  return (
    <div className="mt-1.5" data-evidence>
      {shown.map((e) => (
        <a key={e.id} className="block pl-2 border-l-2 border-accent2 mb-1 hover:bg-wash" title="Open the source at this place"
          href={e.doc_id ? href("read/" + e.doc_id, e.annotation_id && e.page_index != null ? { page: e.page_index + 1, ann: e.annotation_id } : undefined) : undefined}>
          {e.quote && <span className="font-serif text-[12px] leading-snug line-clamp-3">“{e.quote}”</span>}
          <span className="mono text-[9.5px] text-muted block">{e.who} · {e.where}</span>
          {e.note && <span className="text-[11px] text-muted block">{e.note}</span>}
        </a>
      ))}
      {items.length > 1 && <button className="mono text-[9.5px] uppercase tracking-wider text-muted hover:text-ink" onClick={() => setOpen(!open)}>{open ? "show less" : `+ ${items.length - 1} more evidence`}</button>}
    </div>
  );
}

export function Matrix({ m, onChanged, info = false, transposeKey }: { m: PMatrix; onChanged: (key: string, a: PAnswer) => void; info?: boolean; transposeKey: string }) {
  const { fail } = useApp();
  const [flip, setFlip] = useUi<boolean>(transposeKey, false);
  const [showEv, setShowEv] = useUi<boolean>("matrixEvidence", true);
  const [focus, setFocus] = useState<Set<number> | null>(null);      // criteria to show; null = all
  const [picking, setPicking] = useState(false);
  const [only, setOnly] = useState<"" | "differ" | "gaps">("");
  const put = async (pid: number, fid: number, body: Partial<PAnswer>) => {
    try { onChanged(`${pid}:${fid}`, await saveAnswer(pid, fid, body)); } catch (e) { fail(e); }
  };
  const ans = (pid: number, fid: number) => m.answers[`${pid}:${fid}`] || { value: "", status: "unverified" as AnswerStatus };
  // Criteria in their groups, in the order of the questionnaire. Criteria without a group come first.
  const groups: { name: string; fields: PField[] }[] = [];
  for (const f of m.fields) {
    const g = groups.find((x) => x.name === (f.grp || ""));
    if (g) g.fields.push(f); else groups.push({ name: f.grp || "", fields: [f] });
  }
  const differs = (f: PField) => new Set(m.precedents.map((p) => ans(p.id, f.id).value.trim().toLowerCase())).size > 1;
  const hasGap = (f: PField) => m.precedents.some((p) => { const a = ans(p.id, f.id); return !a.value || a.status === "unverified" || a.status === "unknown"; });
  const visible = (f: PField) => (!focus || focus.has(f.id)) && (only === "differ" ? differs(f) : only === "gaps" ? hasGap(f) : true);
  const fields = m.fields.filter(visible);
  const counts: Record<string, number> = { verified: 0, unverified: 0, analysis: 0, unknown: 0, empty: 0 };
  for (const p of m.precedents) for (const f of m.fields) { const a = ans(p.id, f.id); counts[a.value ? a.status : "empty"] += 1; }
  const cell = (p: PMatrix["precedents"][number], f: PField) => {
    const a = ans(p.id, f.id);
    const ev = (m.evidence_items || {})[`${p.id}:${f.id}`] || [];
    return (
      <td key={p.id + ":" + f.id} data-cell={`${p.id}:${f.id}`} data-status={a.value ? a.status : "empty"} className="align-top p-2 border-l border-b border-line min-w-[220px]"
        style={{ boxShadow: a.value ? `inset 3px 0 0 ${STATUS_COLOR[a.status]}` : undefined }}>
        <AnswerInput compact field={f} value={a.value} onSave={(value) => put(p.id, f.id, { value })} />
        {a.value && <div className="mt-1"><StatusSelect compact status={a.status} onChange={(status) => put(p.id, f.id, { status })} /></div>}
        {a.value && (showEv ? <EvidencePreview items={ev} status={a.status} />
          : <a className={"mono text-[10px] hover:text-accent " + (a.status === "verified" && !ev.length ? "text-accent2" : "text-muted")} href={href("precedents/" + p.id)} title="Evidence is added on the precedent sheet">{ev.length ? `${ev.length} evidence` : a.status === "verified" ? "verified, but no evidence attached" : "no evidence"}</a>)}
      </td>
    );
  };
  const head = (p: PMatrix["precedents"][number]) => (
    <a href={href("precedents/" + p.id)} className="block hover:text-accent">
      {p.cover ? <img src={p.cover} alt="" className="w-full h-24 object-contain bg-paper border border-line mb-1.5" /> : <div className="w-full h-24 border border-line mb-1.5 flex items-center justify-center label">No image</div>}
      <div className="h-serif text-[14px] leading-snug normal-case tracking-normal text-ink">{p.name}</div>
      <div className="mono text-[10px] text-muted normal-case">{[p.architect, periodText(p) || p.year].filter(Boolean).join(" · ")}</div>
    </a>
  );
  if (!m.precedents.length) return <Empty title="No precedents here yet" />;
  const groupRow = (name: string, span: number) => name ? (
    <tr key={"g:" + name} data-group={name}><th colSpan={span} className="sticky left-0 text-left p-2 pt-4 border-b border-ink/70 label text-ink bg-bg">{name}</th></tr>
  ) : null;
  return (
    <div data-matrix>
      <div className="flex items-center gap-x-3 gap-y-1 mb-2 flex-wrap">
        <span className="flex items-center gap-2.5 mono text-[10px] uppercase tracking-wider" data-legend title="How many answers of this table are in each state">
          {(["verified", "analysis", "unverified", "unknown"] as AnswerStatus[]).map((s) => <span key={s} className="inline-flex items-center gap-1" style={{ color: STATUS_COLOR[s] }}><span className="w-2 h-2 rounded-full" style={{ background: STATUS_COLOR[s] }} />{STATUS_SHORT[s]} {counts[s]}</span>)}
          <span className="text-muted">empty {counts.empty}</span>
        </span>
        <div className="flex-1" />
        <select className="input w-auto h-6" aria-label="Which criteria to show" value={only} onChange={(e) => setOnly(e.target.value as any)}>
          <option value="">All criteria</option>
          <option value="differ">Only where the precedents differ</option>
          <option value="gaps">Only with open or unverified answers</option>
        </select>
        <button className={"btn h-6 " + (focus ? "border-accent text-accent" : "")} onClick={() => setPicking(!picking)} aria-expanded={picking}>{focus ? `Focus: ${focus.size} of ${m.fields.length} criteria` : "Focus on chosen criteria"}</button>
        <label className="flex items-center gap-1.5 text-[12px]"><input type="checkbox" checked={showEv} onChange={(e) => setShowEv(e.target.checked)} /> Show evidence in the cells</label>
        <button className="btn-ghost" onClick={() => setFlip(!flip)} title="Swap rows and columns">{flip ? "Precedents as rows" : "Questions as rows"} · swap</button>
      </div>
      {picking && (
        <div className="border border-line p-3 mb-3" data-focus-picker>
          <div className="flex items-center gap-2 mb-2">
            <span className="label text-ink">Criteria to compare</span><div className="flex-1" />
            <button className="btn h-6" onClick={() => setFocus(null)}>Show all</button>
            <button className="btn h-6" onClick={() => setFocus(new Set())}>Untick all</button>
            <button className="btn h-6" onClick={() => setPicking(false)}>Done</button>
          </div>
          {groups.map((g) => (
            <div key={g.name} className="mb-2">
              <label className="flex items-center gap-2 label text-ink">
                <input type="checkbox" checked={g.fields.every((f) => !focus || focus.has(f.id))}
                  onChange={(e) => { const next = new Set(focus || m.fields.map((f) => f.id)); g.fields.forEach((f) => (e.target.checked ? next.add(f.id) : next.delete(f.id))); setFocus(next); }} />
                {g.name || "Without a group"}
              </label>
              <div className="flex flex-wrap gap-x-4 gap-y-1 pl-5 mt-1">
                {g.fields.map((f) => (
                  <label key={f.id} className="flex items-center gap-1.5 text-[12.5px]">
                    <input type="checkbox" checked={!focus || focus.has(f.id)} onChange={(e) => { const next = new Set(focus || m.fields.map((x) => x.id)); if (e.target.checked) next.add(f.id); else next.delete(f.id); setFocus(next); }} />{f.label}
                  </label>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="overflow-auto border-t border-r border-line max-h-[72vh]">
        {!flip ? (
          <table className="border-collapse text-[12.5px] w-full">
            <thead className="sticky top-0 z-[2] bg-bg">
              <tr>
                <th className="sticky left-0 z-[3] bg-bg text-left align-bottom p-2 border-b border-line w-[200px] min-w-[200px] label">Question</th>
                {m.precedents.map((p) => <th key={p.id} className="text-left align-bottom p-2 border-l border-b border-line font-normal min-w-[220px]">{head(p)}</th>)}
              </tr>
            </thead>
            <tbody>
              {info && PRECEDENT_INFO.concat([["description", "Project description"]]).map(([k, l]) => (
                <tr key={k}>
                  <th className="sticky left-0 z-[1] bg-bg text-left align-top p-2 border-b border-line font-normal text-muted">{l}</th>
                  {m.precedents.map((p) => <td key={p.id} className="align-top p-2 border-l border-b border-line whitespace-pre-wrap">{(p as any)[k] || <span className="text-muted">not recorded</span>}</td>)}
                </tr>
              ))}
              {info && (
                <tr data-period-row>
                  <th className="sticky left-0 z-[1] bg-bg text-left align-top p-2 border-b border-line font-normal text-muted">Period and place</th>
                  {m.precedents.map((p) => <td key={p.id} className="align-top p-2 border-l border-b border-line">
                    {periodText(p) || <span className="text-muted">no period entered</span>}{p.date_note ? ` (${p.date_note})` : ""}
                    <div className="text-muted">{p.location_type ? LOCATION_TYPE_LABEL[p.location_type] : "kind of location not stated"}</div>
                  </td>)}
                </tr>
              )}
              {groups.map((g) => {
                const fs = g.fields.filter(visible);
                return fs.length ? [groupRow(g.name, m.precedents.length + 1), ...fs.map((f) => (
                  <tr key={f.id}>
                    <th className="sticky left-0 z-[1] bg-bg text-left align-top p-2 border-b border-line font-medium" title={f.help}>{f.label}{f.help && <div className="font-normal text-muted text-[11.5px]">{f.help}</div>}</th>
                    {m.precedents.map((p) => cell(p, f))}
                  </tr>
                ))] : null;
              })}
            </tbody>
          </table>
        ) : (
          <table className="border-collapse text-[12.5px] w-full">
            <thead className="sticky top-0 z-[2] bg-bg">
              <tr>
                <th className="sticky left-0 z-[3] bg-bg text-left align-bottom p-2 border-b border-line w-[200px] min-w-[200px] label">Precedent</th>
                {fields.map((f) => <th key={f.id} className="text-left align-bottom p-2 border-l border-b border-line font-medium min-w-[220px]" title={f.help}>{f.grp && <div className="label">{f.grp}</div>}{f.label}</th>)}
              </tr>
            </thead>
            <tbody>
              {m.precedents.map((p) => (
                <tr key={p.id}>
                  <th className="sticky left-0 z-[1] bg-bg text-left align-top p-2 border-b border-line font-normal w-[200px]">{head(p)}</th>
                  {fields.map((f) => cell(p, f))}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {m.fields.length === 0 && <p className="text-muted mt-3">No questions yet. Choose or build a questionnaire to compare these precedents.</p>}
      {m.fields.length > 0 && fields.length === 0 && <p className="text-muted mt-3">No criterion fits this choice. Change the focus or the filter above.</p>}
    </div>
  );
}

// ---------------------------------------------------------------- collections

export function Collections() {
  const { boot, fail } = useApp();
  const { data, error, reload } = useLoad<PCollectionRow[]>(() => api.get("/precedent-collections"), []);
  const [creating, setCreating] = useState(false);
  return (
    <div className="px-6 py-5 max-w-[980px]">
      <div className="flex items-center gap-2 mb-3">
        <p className="text-muted flex-1 max-w-[70ch]">A collection groups precedents and applies one questionnaire to all of them. The answers appear side by side in a comparative matrix.</p>
        <button className="btn-primary" onClick={() => setCreating(true)}><Icon name="plus" size={12} /> New collection</button>
      </div>
      {error && <ErrorNote text={error} />}
      {data && data.length === 0 && <Empty title="No collections yet">Create one, add precedents, and choose the questionnaire to apply.</Empty>}
      <div className="border-t border-line">
        {data?.map((c, i) => (
          <a key={c.id} href={href("precedents/collections/" + c.id)} data-collection={c.id} className="grid grid-cols-[44px_1fr_auto] gap-4 py-3.5 border-b border-line hover:bg-paper px-2 -mx-2">
            <span className="label pt-1">{String(i + 1).padStart(2, "0")}</span>
            <span><span className="block h-serif text-[18px]">{c.name}</span>{c.description && <span className="block text-muted">{c.description}</span>}</span>
            <span className="mono text-muted text-right whitespace-nowrap">{c.n_precedents} precedents · {c.n_questions} questions<br />{c.template_name || "no questionnaire"}{c.project_name ? ` · ${c.project_name}` : ""}</span>
          </a>
        ))}
      </div>
      {creating && <NewCollection onClose={() => setCreating(false)} onDone={(c) => { reload(); nav("precedents/collections/" + c.id); }} projects={boot.projects} fail={fail} />}
    </div>
  );
}

function NewCollection({ onClose, onDone, projects, fail, precedents }: { onClose: () => void; onDone: (c: PCollection) => void; projects: { id: number; name: string }[]; fail: (e: unknown) => void; precedents?: number[] }) {
  const { data: templates } = useLoad<PTemplate[]>(() => api.get("/precedent-templates"), []);
  const [f, setF] = useState<{ name: string; description: string; project_id: string; template_id: string }>({ name: "", description: "", project_id: "", template_id: "" });
  const save = () => api.post<PCollection>("/precedent-collections", { ...f, project_id: f.project_id || null, template_id: f.template_id || null, precedents }).then(onDone).catch(fail);
  return (
    <Modal title="New precedent collection" onClose={onClose} footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!f.name.trim()} onClick={save}>Create collection</button></>}>
      <Field label="Name"><input autoFocus className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
      <Field label="Description"><input className="input" value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Questionnaire to apply">
          <select className="input" value={f.template_id} onChange={(e) => setF({ ...f, template_id: e.target.value })}>
            <option value="">Choose later</option>{templates?.map((t) => <option key={t.id} value={t.id}>{t.name} ({t.fields.length})</option>)}
          </select>
        </Field>
        <Field label="Research project">
          <select className="input" value={f.project_id} onChange={(e) => setF({ ...f, project_id: e.target.value })}>
            <option value="">None</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </Field>
      </div>
      {precedents && <p className="text-muted">{precedents.length} selected precedents will be added.</p>}
    </Modal>
  );
}
export { NewCollection };

export function CollectionPage({ id }: { id: number }) {
  const { boot, fail, confirm, toast } = useApp();
  const { data: c, error, set, reload } = useLoad<PCollection>(() => api.get("/precedent-collections/" + id), [id]);
  const { data: templates, reload: reloadT } = useLoad<PTemplate[]>(() => api.get("/precedent-templates"), []);
  const [picking, setPicking] = useState(false);
  const [editingQ, setEditingQ] = useState(false);
  if (error) return <ErrorNote text={error} />;
  if (!c) return <div className="p-6 label">Loading</div>;
  const patch = (body: Record<string, unknown>) => api.patch<PCollection>("/precedent-collections/" + id, body).then(set).catch(fail);
  const ids = c.matrix.precedents.map((p) => p.id);
  const remove = async () => {
    if (!(await confirm({ title: `Delete the collection “${c.name}”?`, body: "Only the grouping is deleted. The precedents and all their answers stay.", confirm: "Delete collection", danger: true }))) return;
    api.del("/precedent-collections/" + id).then(() => { toast("Collection deleted.", "ok"); nav("precedents", { tab: "collections" }); }).catch(fail);
  };
  const newQuestionnaire = async () => {
    try {
      const t = await api.post<PTemplate>("/precedent-templates", { name: `${c.name} questionnaire` });
      await patch({ template_id: t.id }); reloadT(); setEditingQ(true);
    } catch (e) { fail(e); }
  };
  return (
    <>
      <header className="px-6 pt-5 pb-3 border-b border-line shrink-0">
        <div className="label mb-1"><a className="hover:text-ink" href={href("precedents")}>04 · Architectural Precedents</a> / <a className="hover:text-ink" href={href("precedents", { tab: "collections" })}>Collections</a></div>
        <div className="flex items-start gap-4">
          <div className="flex-1 min-w-0">
            <Inline className="h-serif text-[24px] leading-tight" label="Collection name" value={c.name} onSave={(v) => v.trim() && patch({ name: v.trim() })} />
            <Inline className="text-muted" label="Description" placeholder="Add a description" value={c.description} onSave={(v) => patch({ description: v })} />
          </div>
          <Menu align="right" title="Export" button={<><Icon name="download" size={12} /> Export <Icon name="chevD" size={10} /></>} items={[
            { label: "Matrix as CSV", onClick: () => download(`/api/export/precedents?format=csv&collection=${id}&download=1`) },
            { label: "Matrix and sheets as Markdown", onClick: () => download(`/api/export/precedents?format=md&matrix=1&collection=${id}&download=1`) },
            { label: "Matrix and sheets as Word document (.docx)", onClick: () => download(`/api/export/precedents?format=docx&matrix=1&collection=${id}&download=1`) },
          ]} />
          <button className="btn" disabled={ids.length < 2} onClick={() => nav("precedents/compare", { ids: ids.join(","), template: c.template_id || undefined })}><Icon name="compare" size={12} /> Compare side by side</button>
          <IconBtn icon="trash" title="Delete collection" onClick={remove} />
        </div>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 mt-3">
          <label className="flex items-center gap-2"><span className="label">Questionnaire</span>
            <select className="input w-auto" aria-label="Questionnaire" value={c.template_id || ""} onChange={(e) => patch({ template_id: e.target.value || null })}>
              <option value="">None</option>{templates?.map((t) => <option key={t.id} value={t.id}>{t.name} ({t.fields.length})</option>)}
            </select>
          </label>
          {c.template_id ? <button className="btn" onClick={() => setEditingQ(true)}><Icon name="edit" size={12} /> Edit questions</button> : <button className="btn" onClick={newQuestionnaire}><Icon name="plus" size={12} /> New questionnaire</button>}
          <label className="flex items-center gap-2"><span className="label">Project</span>
            <select className="input w-auto" aria-label="Research project" value={c.project_id || ""} onChange={(e) => patch({ project_id: e.target.value || null })}>
              <option value="">None</option>{boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>
          <button className="btn" onClick={() => setPicking(true)}><Icon name="plus" size={12} /> Add precedents</button>
          <span className="mono text-muted ml-auto" data-progress>{c.matrix.precedents.reduce((n, p) => n + c.matrix.fields.filter((f) => c.matrix.answers[`${p.id}:${f.id}`]?.value).length, 0)} of {c.matrix.precedents.length * c.matrix.fields.length} answers filled</span>
        </div>
      </header>
      <div className="flex-1 overflow-auto px-6 py-4">
        {ids.length === 0 ? <Empty title="This collection is empty">Add precedents, then answer the questionnaire for each of them here or on their own sheets.</Empty> : (
          <>
            <Matrix m={c.matrix} transposeKey="matrixFlip" onChanged={(key, a) => set((cur) => (cur ? { ...cur, matrix: { ...cur.matrix, answers: { ...cur.matrix.answers, [key]: a } } } : cur))} />
            <div className="mt-4 flex flex-wrap gap-1.5 items-center"><span className="label mr-1">Members</span>
              {c.matrix.precedents.map((p) => <span key={p.id} className="chip">{p.name}<button aria-label={`Remove ${p.name} from the collection`} className="hover:text-accent2" onClick={() => patch({ remove: [p.id] })}>×</button></span>)}
            </div>
          </>
        )}
      </div>
      {picking && <PrecedentPicker exclude={ids} onClose={() => setPicking(false)} onPick={(add) => { setPicking(false); patch({ add }); }} />}
      {editingQ && c.template_id && <Modal title="Edit questionnaire" width={760} onClose={() => { setEditingQ(false); reload(); reloadT(); }} footer={<button className="btn-primary" onClick={() => { setEditingQ(false); reload(); reloadT(); }}>Done</button>}>
        <TemplateEditor id={c.template_id} />
      </Modal>}
    </>
  );
}

export function PrecedentPicker({ exclude, onClose, onPick }: { exclude: number[]; onClose: () => void; onPick: (ids: number[]) => void }) {
  const [text, setText] = useState("");
  const dq = useDebounced(text, 200);
  const [sel, setSel] = useState<Set<number>>(new Set());
  const { data } = useLoad<{ items: PrecedentRow[] }>(() => api.get("/precedents", { q: dq }), [dq]);
  const rows = data?.items.filter((p) => !exclude.includes(p.id)) || [];
  return (
    <Modal title="Add precedents" onClose={onClose} footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!sel.size} onClick={() => onPick([...sel])}>Add {sel.size || ""}</button></>}>
      <input autoFocus className="input mb-3" placeholder="Search precedents" aria-label="Search precedents" value={text} onChange={(e) => setText(e.target.value)} />
      <div className="border-t border-line max-h-[46vh] overflow-auto" data-picker>
        {rows.map((p) => (
          <label key={p.id} className="flex items-baseline gap-2.5 py-1.5 border-b border-line hover:bg-wash cursor-pointer">
            <input type="checkbox" checked={sel.has(p.id)} onChange={(e) => { const n = new Set(sel); e.target.checked ? n.add(p.id) : n.delete(p.id); setSel(n); }} />
            <span className="flex-1 truncate font-serif">{p.name}</span><span className="mono text-muted">{[p.architect, p.year].filter(Boolean).join(" · ")}</span>
          </label>
        ))}
        {data && rows.length === 0 && <p className="p-4 text-muted">No other precedents. Create them in the archive first.</p>}
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------- side-by-side comparison

export function ComparePage() {
  const { route } = useApp();
  const ids = route.query.ids || "";
  const template = route.query.template || "";
  const { data: m, error, set } = useLoad<PMatrix>(() => api.get("/precedents/compare", { ids, template }), [ids, template]);
  const { data: templates } = useLoad<PTemplate[]>(() => api.get("/precedent-templates"), []);
  const [picking, setPicking] = useState(false);
  const list = ids.split(",").filter(Boolean).map(Number);
  return (
    <>
      <header className="px-6 pt-5 pb-3 border-b border-line shrink-0">
        <div className="label mb-1"><a className="hover:text-ink" href={href("precedents")}>04 · Architectural Precedents</a> / Comparison</div>
        <div className="flex items-end gap-3 flex-wrap">
          <h1 className="h-serif text-[24px] leading-tight flex-1">Side-by-side comparison</h1>
          <label className="flex items-center gap-2"><span className="label">Compare by</span>
            <select className="input w-auto" aria-label="Compare by" value={template} onChange={(e) => nav("precedents/compare", { ids, template: e.target.value || undefined })}>
              <option value="">Every answered field</option>{templates?.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
          </label>
          <button className="btn" onClick={() => setPicking(true)}><Icon name="plus" size={12} /> Add precedent</button>
          <Menu align="right" title="Export" button={<><Icon name="download" size={12} /> Export <Icon name="chevD" size={10} /></>} items={[
            { label: "Comparison as CSV", onClick: () => download(`/api/export/precedents?format=csv&ids=${ids}${template ? "&template=" + template : ""}&download=1`) },
            { label: "Comparison as Markdown", onClick: () => download(`/api/export/precedents?format=md&matrix=1&ids=${ids}${template ? "&template=" + template : ""}&download=1`) },
            { label: "Comparison as Word document (.docx)", onClick: () => download(`/api/export/precedents?format=docx&matrix=1&ids=${ids}${template ? "&template=" + template : ""}&download=1`) },
          ]} />
        </div>
        {list.length > 0 && m && (
          <div className="flex flex-wrap gap-1.5 mt-2">
            {m.precedents.map((p) => <span key={p.id} className="chip">{p.name}<button aria-label={`Remove ${p.name} from the comparison`} className="hover:text-accent2" onClick={() => nav("precedents/compare", { ids: list.filter((x) => x !== p.id).join(","), template: template || undefined })}>×</button></span>)}
          </div>
        )}
      </header>
      <div className="flex-1 overflow-auto px-6 py-4">
        {error ? <ErrorNote text={error} /> : !m ? <div className="label">Loading</div> : list.length === 0
          ? <Empty title="Choose precedents to compare">Tick two or more in the archive and press Compare, or add them here.</Empty>
          : <Matrix info m={m} transposeKey="compareFlip" onChanged={(key, a) => set((cur) => (cur ? { ...cur, answers: { ...cur.answers, [key]: a } } : cur))} />}
      </div>
      {picking && <PrecedentPicker exclude={list} onClose={() => setPicking(false)} onPick={(add) => { setPicking(false); nav("precedents/compare", { ids: [...list, ...add].join(","), template: template || undefined }); }} />}
    </>
  );
}

// ---------------------------------------------------------------- templates and reusable fields

export function Templates() {
  const { fail, prompt, confirm } = useApp();
  const { data, error, reload } = useLoad<PTemplate[]>(() => api.get("/precedent-templates"), []);
  const { data: fields, reload: reloadF } = useLoad<PField[]>(() => api.get("/precedent-fields"), []);
  const [open, setOpen] = useState<number | null>(null);
  const create = async (copyOf?: PTemplate) => {
    const name = await prompt({ title: copyOf ? `Copy of “${copyOf.name}”` : "New analysis template or questionnaire", label: "Name", value: copyOf ? copyOf.name + " (copy)" : "", confirm: "Create" });
    if (!name?.trim()) return;
    api.post<PTemplate>("/precedent-templates", { name: name.trim(), copy_of: copyOf?.id }).then((t) => { reload(); setOpen(t.id); }).catch(fail);
  };
  const removeField = async (f: PField) => {
    if (!(await confirm({ title: `Delete the field “${f.label}” everywhere?`, body: `It is removed from every template, and ${f.n_answers || 0} recorded answer(s) to it are deleted. This cannot be undone except by restoring a backup.`, confirm: "Delete field and answers", danger: true }))) return;
    api.del("/precedent-fields/" + f.id).then(() => { reload(); reloadF(); }).catch(fail);
  };
  if (error) return <ErrorNote text={error} />;
  return (
    <div className="px-6 py-5 grid grid-cols-1 xl:grid-cols-[1fr_340px] gap-8 max-w-[1280px]" data-templates>
      <div>
        <div className="flex items-center gap-2 mb-3">
          <p className="text-muted flex-1 max-w-[66ch]">A template is an ordered set of fields. Use it as the analysis framework of a precedent, or as the questionnaire of a collection. Different kinds of precedent can have different templates.</p>
          <button className="btn-primary" onClick={() => create()}><Icon name="plus" size={12} /> New template</button>
        </div>
        <div className="border-t border-line">
          {data?.map((t) => (
            <section key={t.id} className="border-b border-line" data-template={t.id}>
              <div className="flex items-center gap-3 py-3">
                <button className="flex-1 text-left" onClick={() => setOpen(open === t.id ? null : t.id)} aria-expanded={open === t.id}>
                  <span className="h-serif text-[17px]">{t.name}</span>
                  <span className="mono text-muted ml-3">{t.fields.length} fields · framework of {t.n_precedents} · questionnaire of {t.n_collections}</span>
                </button>
                <button className="btn-ghost" onClick={() => create(t)}>Copy</button>
                <IconBtn icon={open === t.id ? "chevD" : "chevR"} title={open === t.id ? "Close" : "Edit"} onClick={() => setOpen(open === t.id ? null : t.id)} />
              </div>
              {open === t.id && <div className="pb-4"><TemplateEditor id={t.id} onChanged={() => { reload(); reloadF(); }} onDeleted={() => { setOpen(null); reload(); }} /></div>}
            </section>
          ))}
        </div>
      </div>
      <aside>
        <div className="label text-ink h-8 border-b border-line flex items-center">Field library</div>
        <p className="text-muted text-[12px] my-2">Every field can be reused in several templates. A precedent has one answer per field, so it shows up wherever the field is used.</p>
        {fields?.map((f) => (
          <div key={f.id} className="group flex items-baseline gap-2 py-1 border-b border-line" data-field={f.id}>
            <span className="flex-1 min-w-0 truncate" title={f.label}>{f.label}</span>
            <span className="mono text-[10px] text-muted whitespace-nowrap">{FIELD_KIND_LABEL[f.kind]} · {f.n_templates} tpl · {f.n_answers} ans</span>
            <button className="opacity-0 group-hover:opacity-100 focus:opacity-100 text-muted hover:text-accent2" aria-label={`Delete field ${f.label}`} onClick={() => removeField(f)}>×</button>
          </div>
        ))}
      </aside>
    </div>
  );
}

export function TemplateEditor({ id, onChanged, onDeleted }: { id: number; onChanged?: () => void; onDeleted?: () => void }) {
  const { fail, confirm } = useApp();
  const { data: t, set } = useLoad<PTemplate>(() => api.get("/precedent-templates/" + id), [id]);
  const { data: library, reload: reloadLib } = useLoad<PField[]>(() => api.get("/precedent-fields"), []);
  const [nf, setNf] = useState<{ label: string; kind: FieldKind; options: string; help: string }>({ label: "", kind: "longtext", options: "", help: "" });
  const [reuse, setReuse] = useState("");
  if (!t) return <div className="label">Loading</div>;
  const patch = (body: Record<string, unknown>) => api.patch<PTemplate>("/precedent-templates/" + id, body).then((x) => { set(x); onChanged?.(); }).catch(fail);
  const order = t.fields.map((f) => f.id);
  const move = (i: number, d: number) => { const j = i + d; if (j < 0 || j >= order.length) return; const n = [...order]; [n[i], n[j]] = [n[j], n[i]]; patch({ fields: n }); };
  const addNew = async () => {
    if (!nf.label.trim()) return;
    try {
      await api.post("/precedent-fields", { label: nf.label.trim(), kind: nf.kind, help: nf.help, options: nf.options.split(",").map((s) => s.trim()).filter(Boolean), template_id: id });
      setNf({ label: "", kind: nf.kind, options: "", help: "" });
      set(await api.get<PTemplate>("/precedent-templates/" + id)); reloadLib(); onChanged?.();
    } catch (e) { fail(e); }
  };
  const editField = (f: PField, body: Record<string, unknown>) => api.patch("/precedent-fields/" + f.id, body).then(async () => { set(await api.get<PTemplate>("/precedent-templates/" + id)); onChanged?.(); }).catch(fail);
  const others = (library || []).filter((f) => !order.includes(f.id));
  return (
    <div data-template-editor={id}>
      <div className="grid grid-cols-[1fr_1.4fr] gap-3 mb-3">
        <label><div className="label mb-1">Template name</div><Inline className="input" label="Template name" value={t.name} onSave={(v) => v.trim() && patch({ name: v.trim() })} /></label>
        <label><div className="label mb-1">Description</div><Inline className="input" label="Template description" value={t.description} onSave={(v) => patch({ description: v })} /></label>
      </div>
      <div className="border-t border-line">
        {t.fields.length === 0 && <p className="py-3 text-muted">No fields yet. Add the first question below.</p>}
        {t.fields.map((f, i) => (
          <div key={f.id} className="grid grid-cols-[28px_1fr_150px_auto] gap-2 items-start py-1.5 border-b border-line" data-tfield={f.id}>
            <span className="label pt-2">{String(i + 1).padStart(2, "0")}</span>
            <div>
              <Inline label="Field name" className="font-medium" value={f.label} onSave={(v) => v.trim() && editField(f, { label: v.trim() })} />
              <Inline label="Help text" className="text-muted text-[12px]" placeholder="Help text or unit (optional)" value={f.help} onSave={(v) => editField(f, { help: v })} />
              <Inline label="Group" className="mono text-[11px] text-muted" placeholder="Group heading in comparisons (optional), for example Environment" value={f.grp || ""} onSave={(v) => editField(f, { grp: v.trim() })} />
              {f.kind === "choice" && <Inline label="Choices" className="mono text-[11.5px]" placeholder="Choices, separated by commas" value={f.options.join(", ")} onSave={(v) => editField(f, { options: v.split(",") })} />}
            </div>
            <select className="input" aria-label={`Kind of ${f.label}`} value={f.kind} onChange={(e) => editField(f, { kind: e.target.value })}>
              {(Object.keys(FIELD_KIND_LABEL) as FieldKind[]).map((k) => <option key={k} value={k}>{FIELD_KIND_LABEL[k]}</option>)}
            </select>
            <div className="flex">
              <IconBtn icon="up" title="Move up" disabled={i === 0} onClick={() => move(i, -1)} />
              <IconBtn icon="down" title="Move down" disabled={i === order.length - 1} onClick={() => move(i, 1)} />
              <IconBtn icon="x" title="Take out of this template (the field and its answers are kept)" onClick={() => patch({ fields: order.filter((x) => x !== f.id) })} />
            </div>
          </div>
        ))}
      </div>
      <form className="grid grid-cols-[1fr_150px_auto] gap-2 mt-3" onSubmit={(e) => { e.preventDefault(); addNew(); }} data-new-field>
        <input className="input" placeholder="New field or question" aria-label="New field or question" value={nf.label} onChange={(e) => setNf({ ...nf, label: e.target.value })} />
        <select className="input" aria-label="Kind of the new field" value={nf.kind} onChange={(e) => setNf({ ...nf, kind: e.target.value as FieldKind })}>
          {(Object.keys(FIELD_KIND_LABEL) as FieldKind[]).map((k) => <option key={k} value={k}>{FIELD_KIND_LABEL[k]}</option>)}
        </select>
        <button className="btn-primary" disabled={!nf.label.trim()}>Add field</button>
        {nf.kind === "choice" && <input className="input col-span-3 mono" placeholder="Choices, separated by commas" aria-label="Choices of the new field" value={nf.options} onChange={(e) => setNf({ ...nf, options: e.target.value })} />}
      </form>
      <div className="flex items-center gap-2 mt-2">
        <select className="input flex-1" aria-label="Reuse an existing field" value={reuse} onChange={(e) => setReuse(e.target.value)}>
          <option value="">Reuse a field from the library…</option>
          {others.map((f) => <option key={f.id} value={f.id}>{f.label} ({FIELD_KIND_LABEL[f.kind]})</option>)}
        </select>
        <button className="btn" disabled={!reuse} onClick={() => { patch({ fields: [...order, Number(reuse)] }); setReuse(""); }}>Add to template</button>
        {onDeleted && <button className="btn-danger ml-auto" onClick={async () => { if (await confirm({ title: `Delete the template “${t.name}”?`, body: "Only the template is deleted. Its fields stay in the library and every answer is kept.", confirm: "Delete template", danger: true })) api.del("/precedent-templates/" + id).then(onDeleted).catch(fail); }}>Delete template</button>}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- pickers: images and evidence

async function fileToDataUrl(file: File): Promise<string> {
  const read = () => new Promise<string>((res, rej) => { const r = new FileReader(); r.onload = () => res(String(r.result)); r.onerror = () => rej(new Error("The file could not be read")); r.readAsDataURL(file); });
  const small = file.size < 1.5 * 1024 * 1024 && /image\/(png|jpeg|webp|gif)/.test(file.type);
  if (small) return read();
  // Large pictures are scaled down to at most 2400 px so that the database stays small.
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise<HTMLImageElement>((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = () => rej(new Error("This file is not a picture the browser can read (use PNG, JPEG or WebP)")); i.src = url; });
    const k = Math.min(1, 2400 / Math.max(img.naturalWidth, img.naturalHeight));
    const c = document.createElement("canvas");
    c.width = Math.round(img.naturalWidth * k); c.height = Math.round(img.naturalHeight * k);
    c.getContext("2d")!.drawImage(img, 0, 0, c.width, c.height);
    return c.toDataURL("image/jpeg", 0.88);
  } finally { URL.revokeObjectURL(url); }
}

export function ImagePicker({ precedentId, onClose, onAdded }: { precedentId: number; onClose: () => void; onAdded: () => void }) {
  const { fail, toast } = useApp();
  const [tab, setTab] = useState<"upload" | "library" | "capture">("upload");
  const [kind, setKind] = useState("photo");
  const [caption, setCaption] = useState("");
  const [credit, setCredit] = useState("");
  const [text, setText] = useState("");
  const dq = useDebounced(text, 200);
  const [files, setFiles] = useState<File[]>([]);
  const [busy, setBusy] = useState(false);
  const { data: lib } = useLoad<Doc[]>(async () => {
    if (tab !== "library") return [];
    const a = await api.get<{ items: Doc[] }>("/documents", { q: dq, limit: 300, sort: "added", dir: "desc" });
    return a.items.filter((d) => IMAGE_EXT.includes(d.ext) && d.status === "present");
  }, [tab, dq]);
  const { data: caps } = useLoad<Annotation[]>(() => (tab === "capture" ? api.get("/annotations", { kind: "region", q: dq, limit: 200 }) : Promise.resolve([])), [tab, dq]);
  const add = async (body: Record<string, unknown>, close = true) => {
    await api.post(`/precedents/${precedentId}/images`, { kind, caption, credit, ...body });
    onAdded();
    if (close) onClose();
  };
  const upload = async () => {
    setBusy(true);
    try {
      for (const f of files) await add({ data: await fileToDataUrl(f), caption: caption || "" }, false);
      toast(`${files.length} picture(s) added.`, "ok"); onClose();
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  return (
    <Modal title="Add documentation" width={760} onClose={onClose}>
      <div className="grid grid-cols-[150px_1fr_1fr] gap-3 mb-3">
        <Field label="Kind"><select className="input" value={kind} onChange={(e) => setKind(e.target.value)}>{Object.entries(IMAGE_KIND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
        <Field label="Caption"><input className="input" value={caption} onChange={(e) => setCaption(e.target.value)} /></Field>
        <Field label="Image source or credit"><input className="input" value={credit} onChange={(e) => setCredit(e.target.value)} placeholder="Photographer, publication, URL" /></Field>
      </div>
      <div className="flex border-b border-line mb-3" role="tablist">
        {([["upload", "Picture file"], ["library", "Image in my research folders"], ["capture", "Region captured in the reader"]] as const).map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} className={"tab " + (tab === k ? "tab-on" : "")} onClick={() => setTab(k)}>{l}</button>)}
      </div>
      {tab === "upload" && (
        <div>
          <p className="text-muted mb-2">The picture is stored inside the Research Workspace database (large pictures are scaled to 2400 px), so it is part of every backup. Record where it comes from in the credit field.</p>
          <input type="file" multiple accept="image/png,image/jpeg,image/webp,image/gif" aria-label="Picture files" className="text-[12px]" onChange={(e) => setFiles(Array.from(e.target.files || []))} />
          <div className="mt-3"><button className="btn-primary" disabled={!files.length || busy} onClick={upload}>{busy ? "Adding…" : `Add ${files.length || ""} picture${files.length === 1 ? "" : "s"}`}</button></div>
        </div>
      )}
      {tab !== "upload" && <input className="input mb-3" placeholder={tab === "library" ? "Search image files by name" : "Search captured regions by comment"} aria-label="Search" value={text} onChange={(e) => setText(e.target.value)} />}
      {tab === "library" && (
        <div className="grid grid-cols-4 gap-3 max-h-[44vh] overflow-auto" data-image-library>
          {lib?.map((d) => (
            <button key={d.id} className="text-left group" onClick={() => add({ doc_id: d.id }).catch(fail)}>
              <img src={`/api/documents/${d.id}/file`} alt="" loading="lazy" className="w-full aspect-[4/3] object-cover border border-line group-hover:border-accent" />
              <div className="mono text-[10px] text-muted truncate mt-0.5">{d.rel_path}</div>
            </button>
          ))}
          {lib && lib.length === 0 && <p className="col-span-4 text-muted">No image files found in the connected folders. Images stay where they are; nothing is copied.</p>}
        </div>
      )}
      {tab === "capture" && (
        <div className="grid grid-cols-3 gap-3 max-h-[44vh] overflow-auto" data-image-captures>
          {caps?.filter((a) => a.image).map((a) => (
            <button key={a.id} className="text-left group" onClick={() => add({ annotation_id: a.id }).catch(fail)}>
              <img src={a.image!} alt="" className="w-full aspect-[4/3] object-contain bg-paper border border-line group-hover:border-accent" />
              <div className="mono text-[10px] text-muted mt-0.5 line-clamp-2">{cite({ authors: a.doc_authors, year: a.doc_year }) || docTitle({ title: a.doc_title })} · {pagePlace(a)}</div>
            </button>
          ))}
          {caps && caps.length === 0 && <p className="col-span-3 text-muted">No captured regions yet. Open a PDF or image in the reader and use the crop button to capture a plan, section or diagram with its source page.</p>}
        </div>
      )}
    </Modal>
  );
}

export function EvidencePicker({ precedentId, fieldId, fieldLabel, onClose, onAdded }: { precedentId: number; fieldId: number | null; fieldLabel?: string; onClose: () => void; onAdded: () => void }) {
  const { fail } = useApp();
  const [tab, setTab] = useState<"quote" | "doc">("quote");
  const [text, setText] = useState("");
  const dq = useDebounced(text, 200);
  const [doc, setDoc] = useState<Doc | null>(null);
  const [pages, setPages] = useState("");
  const [note, setNote] = useState("");
  const { data: quotes } = useLoad<Annotation[]>(() => (tab === "quote" ? api.get("/annotations", { kind: "quote,highlight", q: dq, limit: 100 }) : Promise.resolve([])), [tab, dq]);
  const { data: docs } = useLoad<{ items: Doc[]; total?: number }>(() => (tab === "doc" ? api.get("/documents", { q: dq, limit: 60, sort: dq ? "title" : "added", dir: dq ? "asc" : "desc" }) : Promise.resolve({ items: [] })), [tab, dq]);
  const add = (body: Record<string, unknown>) => api.post(`/precedents/${precedentId}/sources`, { field_id: fieldId, note, ...body }).then(() => { onAdded(); onClose(); }).catch(fail);
  return (
    <Modal title={fieldLabel ? `Evidence for “${fieldLabel}”` : "Add a source"} width={720} onClose={onClose}
      footer={tab === "doc" ? <><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!doc} onClick={() => add({ doc_id: doc!.id, pages })}>Link document</button></> : undefined}>
      <div className="flex border-b border-line mb-3" role="tablist">
        <button role="tab" aria-selected={tab === "quote"} className={"tab " + (tab === "quote" ? "tab-on" : "")} onClick={() => setTab("quote")}>Saved quotation (exact wording and page)</button>
        <button role="tab" aria-selected={tab === "doc"} className={"tab " + (tab === "doc" ? "tab-on" : "")} onClick={() => { setTab("doc"); setText(""); }}>Book or paper from the library</button>
      </div>
      <input autoFocus className="input mb-2" placeholder={tab === "quote" ? "Search in your saved quotations and highlights" : "Search the library by title or author"} aria-label="Search" value={text} onChange={(e) => setText(e.target.value)} />
      <input className="input mb-3" placeholder="Note on how this supports the point (optional)" aria-label="Note" value={note} onChange={(e) => setNote(e.target.value)} />
      {tab === "quote" && (
        <div className="max-h-[42vh] overflow-auto border-t border-line" data-evidence-quotes>
          {quotes?.map((a) => (
            <button key={a.id} className="block w-full text-left py-2 border-b border-line hover:bg-wash" onClick={() => add({ annotation_id: a.id })}>
              <div className="font-serif text-[13.5px] leading-snug line-clamp-3">“{a.text}”</div>
              <div className="mono text-muted mt-0.5">{cite({ authors: a.doc_authors, year: a.doc_year }) || docTitle({ title: a.doc_title })} · {pagePlace(a, true)}{a.printed_page ? ` · printed p. ${a.printed_page} (${a.printed_verified ? "verified" : "unverified"})` : ""}</div>
            </button>
          ))}
          {quotes && quotes.length === 0 && <p className="py-4 text-muted">No saved quotations match. Open the source in the reader, select the passage and choose Quote. It then appears here with its exact page.</p>}
        </div>
      )}
      {tab === "doc" && (
        <>
          <div className="max-h-[32vh] overflow-auto border-t border-line" data-evidence-docs>
            {docs?.items.map((d) => (
              <label key={d.id} className={"flex items-baseline gap-2.5 py-1.5 border-b border-line cursor-pointer " + (doc?.id === d.id ? "bg-wash" : "hover:bg-wash")}>
                <input type="radio" name="evdoc" checked={doc?.id === d.id} onChange={() => setDoc(d)} />
                <span className="flex-1 truncate"><span className="font-serif">{docTitle(d)}</span> <span className="text-muted">{cite(d)}</span></span>
              </label>
            ))}
            <ListHint data={docs} />
          </div>
          <Field label="Pages (as printed in the source, typed by you; leave empty if not checked)"><input className="input mono mt-3" placeholder="for example 112-118" aria-label="Pages" value={pages} onChange={(e) => setPages(e.target.value)} /></Field>
        </>
      )}
    </Modal>
  );
}

