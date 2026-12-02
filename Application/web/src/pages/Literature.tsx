// Literature Review: matrices whose rows are library documents and whose columns are yours to define.
// Every cell says where its text comes from and can carry saved quotations that link back to the exact page.
import { useEffect, useMemo, useRef, useState } from "react";
import { api, cite, docTitle, fmtDate, ORIGIN_LABEL, pagePlace, TYPE_LABEL, type Annotation, type CellOrigin, type Doc, type LrCell, type LrColumn, type LrMatrix, type LrMatrixRow, type LrQuote, type LrRow } from "../api";
import { href, nav, useApp, useUi } from "../store";
import { ListHint, AutoTextarea, download, Empty, ErrorNote, Field, Icon, IconBtn, Inline, Menu, Modal, PageHeader, UNSAVED_CLS, useDebounced, useFieldSave, useLoad } from "../ui";
import { RecoveredBar, SaveLabel, useAutosave } from "../autosave";
import { Markdown } from "../markdown";
import { copyCitation } from "./Evidence";

export default function Literature() {
  const { route } = useApp();
  return route.parts[1] ? <MatrixPage key={route.parts[1]} id={Number(route.parts[1])} /> : <MatrixList />;
}

function MatrixList() {
  const { boot, fail } = useApp();
  const { data, error } = useLoad<LrMatrixRow[]>(() => api.get("/matrices"), []);
  const [creating, setCreating] = useState(false);
  const [f, setF] = useState({ name: "", project_id: "", defaults: true, addDocs: true });
  const create = () => api.post<LrMatrix>("/matrices", {
    name: f.name, project_id: f.project_id || null, columns: f.defaults ? undefined : [], add_project_documents: f.addDocs && !!f.project_id,
  }).then((m) => nav("review/" + m.id)).catch(fail);
  return (
    <>
      <PageHeader kicker="06 · Literature Review" title="Literature review matrices" right={<button className="btn-primary" onClick={() => setCreating(true)}><Icon name="plus" size={12} /> New matrix</button>} />
      <div className="flex-1 overflow-auto px-6 py-5">
        <p className="text-muted max-w-[72ch] mb-4">A matrix compares the documents of your library column by column: objective, method, findings, limitations and whatever else you define. Cells are written by you. Nothing is extracted or summarised automatically.</p>
        {error && <ErrorNote text={error} />}
        {data && data.length === 0 && <Empty title="No matrices yet">Create one for a project or a research question, then add documents from the library.</Empty>}
        <div className="max-w-[980px] border-t border-line">
          {data?.map((m, i) => (
            <a key={m.id} href={href("review/" + m.id)} data-matrix-row={m.id} className="grid grid-cols-[44px_1fr_auto] gap-4 py-3.5 border-b border-line hover:bg-paper px-2 -mx-2">
              <span className="label pt-1">{String(i + 1).padStart(2, "0")}</span>
              <span><span className="block h-serif text-[18px]">{m.name}</span>{m.description && <span className="block text-muted">{m.description}</span>}</span>
              <span className="mono text-muted text-right whitespace-nowrap">{m.n_rows} documents · {m.n_columns} columns · {m.n_cells} cells filled<br />{m.project_name || "no project"} · changed {fmtDate(m.updated_at)}</span>
            </a>
          ))}
        </div>
      </div>
      {creating && (
        <Modal title="New literature review matrix" onClose={() => setCreating(false)} footer={<><button className="btn" onClick={() => setCreating(false)}>Cancel</button><button className="btn-primary" disabled={!f.name.trim()} onClick={create}>Create matrix</button></>}>
          <Field label="Name"><input autoFocus className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
          <Field label="Research project"><select className="input" value={f.project_id} onChange={(e) => setF({ ...f, project_id: e.target.value })}><option value="">None</option>{boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
          <label className="flex items-center gap-2 mb-2"><input type="checkbox" checked={f.defaults} onChange={(e) => setF({ ...f, defaults: e.target.checked })} /> Start with the ten default columns (objective, framework, methodology, sample, findings, limitations, quotations, relevance, themes, critical analysis)</label>
          <label className={"flex items-center gap-2 " + (f.project_id ? "" : "opacity-50")}><input type="checkbox" disabled={!f.project_id} checked={f.addDocs} onChange={(e) => setF({ ...f, addDocs: e.target.checked })} /> Add all documents of the project as rows</label>
        </Modal>
      )}
    </>
  );
}

const ORIGIN_COLOR: Record<CellOrigin, string> = { mine: "var(--muted)", source: "var(--accent)", ai: "var(--accent2)" };

function MatrixPage({ id }: { id: number }) {
  const { boot, fail, confirm, prompt, toast } = useApp();
  const { data: m, error, set } = useLoad<LrMatrix>(() => api.get("/matrices/" + id), [id]);
  const [filter, setFilter] = useState("");
  const [group, setGroup] = useUi<boolean>("matrixGroup", false);
  const [sel, setSel] = useState<Set<number>>(new Set());
  const [compare, setCompare] = useState(false);
  const [picking, setPicking] = useState(false);
  const [quoteFor, setQuoteFor] = useState<null | { row: LrRow; col: LrColumn }>(null);
  const [synMode, setSynMode] = useState<"edit" | "preview">("edit");
  const [syn, setSyn] = useState<string | null>(null);
  const [synBase, setSynBase] = useState<string | undefined>(undefined);
  useEffect(() => { if (m && syn === null) { setSyn(m.synthesis); setSynBase(m.synthesis); } }, [m, syn]);
  // The synthesis is saved after a pause, when the page is left and when the window is hidden or closed (autosave.tsx).
  const synSave = useAutosave(`matrix-synthesis:${id}`, syn ?? "", synBase, async (v) => {
    const x = await api.patch<LrMatrix>("/matrices/" + id, { synthesis: v });
    set((cur) => (cur ? { ...cur, synthesis: x.synthesis } : cur));
  }, { label: "Synthesis of the literature review" });

  const themeCol = m?.columns.find((c) => c.kind === "themes");
  const rows = useMemo(() => {
    if (!m) return [];
    const ql = filter.trim().toLowerCase();
    return m.rows.filter((r) => !ql || [r.title, r.authors, r.year, ...m.columns.map((c) => m.cells[`${r.id}:${c.id}`]?.value)].some((v) => (v || "").toLowerCase().includes(ql)));
  }, [m, filter]);
  if (error) return <ErrorNote text={error} />;
  if (!m) return <div className="p-6 label">Loading</div>;

  const patch = (body: Record<string, unknown>) => api.patch<LrMatrix>("/matrices/" + id, body).then(set).catch(fail);
  const putCell = async (r: LrRow, c: LrColumn, body: Partial<LrCell>) => {
    try { const cell = await api.put<LrCell>(`/matrix-rows/${r.id}/cells/${c.id}`, body); set((cur) => (cur ? { ...cur, cells: { ...cur.cells, [`${r.id}:${c.id}`]: cell } } : cur)); } catch (e) { fail(e); }
  };
  const addColumn = async () => {
    const label = await prompt({ title: "New column", label: "Column name", confirm: "Add column" });
    if (label?.trim()) api.post<LrMatrix>(`/matrices/${id}/columns`, { label: label.trim() }).then(set).catch(fail);
  };
  const colMenu = (c: LrColumn, i: number) => [
    { label: "Rename", onClick: async () => { const l = await prompt({ title: "Rename column", value: c.label, confirm: "Rename" }); if (l?.trim()) api.patch<LrMatrix>("/matrix-columns/" + c.id, { label: l.trim() }).then(set).catch(fail); } },
    { label: c.kind === "themes" ? "Treat as ordinary text" : "Use as themes column (for grouping)", onClick: () => api.patch<LrMatrix>("/matrix-columns/" + c.id, { kind: c.kind === "themes" ? "text" : "themes" }).then(set).catch(fail) },
    { label: "Move left", disabled: i === 0, onClick: () => { const o = m.columns.map((x) => x.id); [o[i - 1], o[i]] = [o[i], o[i - 1]]; patch({ column_order: o }); } },
    { label: "Move right", disabled: i === m.columns.length - 1, onClick: () => { const o = m.columns.map((x) => x.id); [o[i + 1], o[i]] = [o[i], o[i + 1]]; patch({ column_order: o }); } },
    { sep: true, label: "" },
    { label: "Delete column…", danger: true, onClick: async () => { if (await confirm({ title: `Delete the column “${c.label}”?`, body: "Every cell in this column is deleted.", confirm: "Delete column", danger: true })) api.del<LrMatrix>("/matrix-columns/" + c.id).then(set).catch(fail); } },
  ];
  const removeRow = async (r: LrRow) => {
    const filled = m.columns.some((c) => m.cells[`${r.id}:${c.id}`]?.value || (m.quotes[`${r.id}:${c.id}`] || []).length);
    if (filled && !(await confirm({ title: "Remove this document from the matrix?", body: "Its cells in this matrix are deleted, and the quotations attached to them are detached. The document and its saved quotations stay in the library.", confirm: "Remove", danger: true }))) return;
    api.del<LrMatrix>("/matrix-rows/" + r.id).then(set).catch(fail);
  };
  const remove = async () => {
    if (!(await confirm({ title: `Delete the matrix “${m.name}”?`, body: "All its cells and the synthesis are deleted. Documents and saved quotations are not touched.", confirm: "Delete matrix", danger: true }))) return;
    api.del("/matrices/" + id).then(() => { toast("Matrix deleted.", "ok"); nav("review"); }).catch(fail);
  };
  const exp = (fmt: string, onlySel = false) => download(`/api/export/matrix?id=${id}&format=${fmt}&download=1${onlySel && sel.size ? "&rows=" + [...sel].join(",") : ""}`);

  const groups: { theme: string | null; rows: LrRow[] }[] = group && themeCol
    ? [...m.themes.map((t) => ({ theme: t, rows: rows.filter((r) => (m.cells[`${r.id}:${themeCol.id}`]?.value || "").split(/[;,\n]/).some((x) => x.trim().toLowerCase() === t.toLowerCase())) })),
      { theme: "No theme yet", rows: rows.filter((r) => !(m.cells[`${r.id}:${themeCol.id}`]?.value || "").trim()) }].filter((g) => g.rows.length)
    : [{ theme: null, rows }];
  const shown = compare ? m.rows.filter((r) => sel.has(r.id)) : rows;

  const cellView = (r: LrRow, c: LrColumn) => {
    const key = `${r.id}:${c.id}`;
    const cell = m.cells[key] || { value: "", origin: "mine" as CellOrigin, verified: 0 };
    const qs = m.quotes[key] || [];
    return (
      <td key={key} data-cell={key} className="align-top p-2 border-l border-b border-line min-w-[240px] max-w-[360px]">
        <CellInput value={cell.value} label={`${c.label}: ${docTitle(r)}`} themes={c.kind === "themes"} onSave={(value) => putCell(r, c, { value })} />
        {qs.map((q) => <QuoteChip key={q.id} q={q} onRemove={() => api.del<LrQuote[]>(`/matrix-rows/${r.id}/cells/${c.id}/quotes/${q.id}`).then((list) => set((cur) => (cur ? { ...cur, quotes: { ...cur.quotes, [key]: list }, cells: unverify(cur.cells, key) } : cur))).catch(fail)} />)}
        <div className="flex items-center gap-2 mt-1 min-h-4">
          {cell.value && c.kind !== "themes" && (
            <span className="inline-flex items-center gap-1">
              <span className="w-1.5 h-1.5 rounded-full" style={{ background: ORIGIN_COLOR[cell.origin] }} />
              <select aria-label="Where this text comes from" className="bg-transparent font-mono text-[9.5px] uppercase tracking-wider focus:outline-none max-w-[150px]" style={{ color: ORIGIN_COLOR[cell.origin] }} value={cell.origin} onChange={(e) => putCell(r, c, { origin: e.target.value as CellOrigin })}>
                {(Object.keys(ORIGIN_LABEL) as CellOrigin[]).map((o) => <option key={o} value={o}>{ORIGIN_LABEL[o]}</option>)}
              </select>
              {cell.origin === "ai" && <label className={"mono text-[9.5px] uppercase flex items-center gap-1 " + (cell.verified ? "text-accent" : "text-accent2")}><input type="checkbox" checked={!!cell.verified} onChange={(e) => putCell(r, c, { verified: e.target.checked ? 1 : 0 })} />{cell.verified ? "verified" : "unverified"}</label>}
            </span>
          )}
          {c.kind !== "themes" && <button className="mono text-[9.5px] uppercase tracking-wider text-muted hover:text-ink ml-auto" title="Attach a saved quotation from this document as evidence" onClick={() => setQuoteFor({ row: r, col: c })}>+ quotation</button>}
        </div>
      </td>
    );
  };
  const rowHead = (r: LrRow) => (
    <>
      <a className="block font-serif text-[13.5px] leading-snug hover:text-accent" href={href("read/" + r.doc_id)} title="Open the document">{docTitle(r)}</a>
      <div className="mono text-[10.5px] text-muted">{cite(r) || "Author and year not recorded"}{r.status === "missing" && <span className="text-accent2"> · file missing</span>}</div>
    </>
  );

  return (
    <>
      <header className="px-6 pt-5 pb-3 border-b border-line shrink-0">
        <div className="label mb-1"><a className="hover:text-ink" href={href("review")}>06 · Literature Review</a> / Matrix</div>
        <div className="flex items-start gap-3">
          <div className="flex-1 min-w-0">
            <Inline className="h-serif text-[24px] leading-tight" label="Matrix name" value={m.name} onSave={(v) => v.trim() && patch({ name: v.trim() })} />
            <Inline className="text-muted" label="Description" placeholder="Add a description or the research question" value={m.description} onSave={(v) => patch({ description: v })} />
          </div>
          <Menu align="right" title="Export" button={<><Icon name="download" size={12} /> Export <Icon name="chevD" size={10} /></>} items={[
            { label: "CSV (spreadsheet)", onClick: () => exp("csv") }, { label: "Markdown", onClick: () => exp("md") }, { label: "Word document (.docx)", onClick: () => exp("docx") }, { label: "Document (HTML, opens in Word and Pages)", onClick: () => exp("html") },
            ...(sel.size ? [{ sep: true, label: "" }, { label: `Only the ${sel.size} selected, CSV`, onClick: () => exp("csv", true) }, { label: `Only the ${sel.size} selected, Markdown`, onClick: () => exp("md", true) }, { label: `Only the ${sel.size} selected, Word document`, onClick: () => exp("docx", true) }] : []),
          ]} />
          <IconBtn icon="trash" title="Delete matrix" onClick={remove} />
        </div>
        <div className="flex flex-wrap items-center gap-2 mt-3">
          <button className="btn-primary" onClick={() => setPicking(true)}><Icon name="plus" size={12} /> Add documents</button>
          <button className="btn" onClick={addColumn}><Icon name="plus" size={12} /> Add column</button>
          <label className="flex items-center gap-2"><span className="label">Project</span>
            <select className="input w-auto max-w-[200px]" aria-label="Research project" value={m.project_id || ""} onChange={(e) => patch({ project_id: e.target.value || null })}><option value="">None</option>{boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
          <div className="relative w-[200px]"><Icon name="search" size={12} className="absolute left-2 top-2 text-muted" /><input className="input pl-7" placeholder="Filter rows" aria-label="Filter rows" value={filter} onChange={(e) => setFilter(e.target.value)} /></div>
          <button className={"btn " + (group ? "border-accent text-accent" : "")} aria-pressed={group} disabled={!themeCol} title={themeCol ? "Group the documents by the themes column" : "Needs a themes column"} onClick={() => setGroup(!group)}>Group by theme</button>
          <button className={"btn " + (compare ? "border-accent text-accent" : "")} aria-pressed={compare} disabled={sel.size < 2 && !compare} title="Tick two or more documents, then compare them side by side" onClick={() => setCompare(!compare)}><Icon name="compare" size={12} /> {compare ? "Back to the matrix" : `Compare selected${sel.size ? ` (${sel.size})` : ""}`}</button>
          <span className="mono text-muted ml-auto">{m.rows.length} documents · {m.columns.length} columns</span>
        </div>
      </header>
      <div className="flex-1 overflow-auto px-6 py-4">
        {m.rows.length === 0 ? <Empty title="No documents in this matrix yet">Add documents from your library. Each becomes a row.</Empty> : compare ? (
          <div className="overflow-auto border-t border-r border-line" data-compare>
            <table className="border-collapse text-[12.5px] w-full">
              <thead><tr><th className="sticky left-0 bg-bg z-[1] text-left align-bottom p-2 border-b border-line w-[180px] min-w-[180px] label">Column</th>{shown.map((r) => <th key={r.id} className="text-left font-normal align-bottom p-2 border-l border-b border-line min-w-[260px]">{rowHead(r)}</th>)}</tr></thead>
              <tbody>{m.columns.map((c) => <tr key={c.id}><th className="sticky left-0 bg-bg z-[1] text-left align-top p-2 border-b border-line font-medium">{c.label}</th>{shown.map((r) => cellView(r, c))}</tr>)}</tbody>
            </table>
          </div>
        ) : (
          <div className="overflow-auto border-t border-r border-line max-h-[70vh]" data-lr-matrix>
            <table className="border-collapse text-[12.5px]">
              <thead className="sticky top-0 z-[2] bg-bg">
                <tr>
                  <th className="sticky left-0 z-[3] bg-bg text-left align-bottom p-2 border-b border-line w-[250px] min-w-[250px] label">Author, year, title</th>
                  {m.columns.map((c, i) => (
                    <th key={c.id} data-col={c.id} className="text-left align-bottom p-2 border-l border-b border-line font-medium min-w-[240px]">
                      <div className="flex items-end gap-1"><span className="flex-1">{c.label}{c.kind === "themes" && <span className="label ml-1.5">themes</span>}</span>
                        <Menu className="text-muted hover:text-ink px-0.5" align="right" title={`Column ${c.label}`} button={<Icon name="more" size={12} />} items={colMenu(c, i)} /></div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {groups.map((g) => (
                  <GroupRows key={g.theme || "all"} theme={g.theme} span={m.columns.length + 1}>
                    {g.rows.map((r) => (
                      <tr key={(g.theme || "") + r.id} data-row={r.id} className="group">
                        <th className="sticky left-0 z-[1] bg-bg text-left font-normal align-top p-2 border-b border-line w-[250px]">
                          <div className="flex gap-2">
                            <input type="checkbox" className="mt-1" aria-label={`Select ${docTitle(r)}`} checked={sel.has(r.id)} onChange={() => setSel((old) => { const n = new Set(old); n.has(r.id) ? n.delete(r.id) : n.add(r.id); return n; })} />
                            <div className="flex-1 min-w-0">{rowHead(r)}<div className="mono text-[10px] text-muted mt-0.5">{TYPE_LABEL[r.doc_type] || r.doc_type} · {r.n_quotes} saved quotations</div></div>
                            <button className="opacity-0 group-hover:opacity-100 focus:opacity-100 text-muted hover:text-accent2 self-start" aria-label={`Remove ${docTitle(r)} from the matrix`} onClick={() => removeRow(r)}>×</button>
                          </div>
                        </th>
                        {m.columns.map((c) => cellView(r, c))}
                      </tr>
                    ))}
                  </GroupRows>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <section className="mt-8 max-w-[860px]" data-synthesis>
          <div className="flex items-center justify-between h-9 border-b border-ink/70 mb-3">
            <h2 className="h-serif text-[18px]">Synthesis</h2>
            <div className="flex-1" /><SaveLabel a={synSave} className="mr-3" />
            <div className="flex border border-line rounded overflow-hidden">{(["edit", "preview"] as const).map((x) => <button key={x} aria-pressed={synMode === x} className={"h-6 px-2 text-[11px] capitalize " + (synMode === x ? "bg-accent text-paper" : "hover:bg-wash")} onClick={() => setSynMode(x)}>{x}</button>)}</div>
          </div>
          <RecoveredBar a={synSave} onRestore={(v) => setSyn(v)} describe={(v) => `(${v.length} characters)`} />
          <p className="text-muted text-[12px] mb-2">Your own synthesis across these documents, in Markdown. Written by you; it is exported together with the matrix.</p>
          {synMode === "edit"
            ? <AutoTextarea aria-label="Synthesis" className="input font-mono text-[13px] leading-[1.7] min-h-[140px]" placeholder="What do these sources agree on, where do they contradict each other, what is missing?" value={syn ?? ""} onChange={(e) => setSyn(e.target.value)} />
            : (syn || "").trim() ? <Markdown source={syn || ""} /> : <p className="text-muted">Nothing written yet.</p>}
        </section>
      </div>
      {picking && <DocPicker exclude={m.rows.map((r) => r.doc_id)} projectId={m.project_id} onClose={() => setPicking(false)} onPick={(body) => { setPicking(false); api.post<LrMatrix>(`/matrices/${id}/rows`, body).then((x) => { set(x); toast(`${x.added} document(s) added.`, "ok"); }).catch(fail); }} />}
      {quoteFor && <QuotePicker row={quoteFor.row} onClose={() => setQuoteFor(null)} onPick={(aid) => { const { row, col } = quoteFor; setQuoteFor(null); api.post<LrQuote[]>(`/matrix-rows/${row.id}/cells/${col.id}/quotes`, { annotation_id: aid }).then((list) => set((cur) => (cur ? { ...cur, quotes: { ...cur.quotes, [`${row.id}:${col.id}`]: list }, cells: unverify(cur.cells, `${row.id}:${col.id}`) } : cur))).catch(fail); }} />}
    </>
  );
}

function GroupRows({ theme, span, children }: { theme: string | null; span: number; children: React.ReactNode }) {
  return <>{theme && <tr data-theme={theme}><th colSpan={span} className="sticky left-0 text-left bg-wash border-b border-line px-2 h-7 label text-ink">{theme}</th></tr>}{children}</>;
}

/** The server drops the "verified" tick of a cell when a quotation is attached to it or detached from it. Mirror that here. */
function unverify(cells: Record<string, LrCell>, key: string): Record<string, LrCell> {
  return cells[key]?.verified ? { ...cells, [key]: { ...cells[key], verified: 0 } } : cells;
}

function CellInput({ value, onSave, label, themes }: { value: string; onSave: (v: string) => unknown; label: string; themes?: boolean }) {
  // Saved when the cell is left, after a pause in typing, and when the page or window is left (ui.tsx, useFieldSave).
  const f = useFieldSave(value, onSave);
  return <AutoTextarea aria-label={label} className={"input leading-snug " + (themes ? "mono text-[11.5px]" : "text-[12.5px]") + (f.bad ? UNSAVED_CLS : "")} placeholder={themes ? "Themes, separated by commas" : ""} {...f.props} />;
}

function QuoteChip({ q, onRemove }: { q: LrQuote; onRemove: () => void }) {
  const { toast, fail } = useApp();
  return (
    <div className="group/q flex gap-1.5 mt-1.5 pl-2 border-l-2 border-accent2" data-cell-quote={q.id}>
      <a className="flex-1 min-w-0 hover:text-accent" href={href("read/" + q.doc_id, { page: q.page_index + 1, ann: q.id })} title="Open the source page">
        <span className="font-serif text-[12.5px] leading-snug line-clamp-3">“{q.text}”</span>
        <span className="mono text-[10px] text-muted block">{pagePlace(q)}{q.printed_page ? ` · printed p. ${q.printed_page} (${q.printed_verified ? "verified" : "unverified"})` : ""}</span>
      </a>
      <button className="opacity-0 group-hover/q:opacity-100 focus:opacity-100 text-muted hover:text-accent self-start mono text-[10px]" aria-label="Copy this quotation with its citation" title="Copy with citation" onClick={() => copyCitation({ annotation_ids: [q.id] }, toast, fail)}>copy</button>
      <button className="opacity-0 group-hover/q:opacity-100 focus:opacity-100 text-muted hover:text-accent2 self-start" aria-label="Detach this quotation" onClick={onRemove}>×</button>
    </div>
  );
}

function QuotePicker({ row, onClose, onPick }: { row: LrRow; onClose: () => void; onPick: (annotationId: number) => void }) {
  const { data } = useLoad<Annotation[]>(() => api.get("/annotations", { doc_id: row.doc_id, kind: "quote,highlight", limit: 20000 }), [row.doc_id]);
  return (
    <Modal title={`Saved quotations from ${cite(row) || docTitle(row)}`} width={680} onClose={onClose}>
      <div className="max-h-[52vh] overflow-auto border-t border-line" data-quote-picker>
        {data?.filter((a) => a.text).map((a) => (
          <button key={a.id} className="block w-full text-left py-2 border-b border-line hover:bg-wash" onClick={() => onPick(a.id)}>
            <div className="font-serif text-[13.5px] leading-snug">“{a.text}”</div>
            <div className="mono text-muted mt-0.5">{pagePlace(a, true)}{a.printed_page ? ` · printed p. ${a.printed_page} (${a.printed_verified ? "verified" : "unverified"})` : ""}{a.comment ? ` · ${a.comment}` : ""}</div>
          </button>
        ))}
        {data && data.filter((a) => a.text).length === 0 && <p className="py-4 text-muted">No saved quotations in this document yet. <a className="underline" href={href("read/" + row.doc_id)}>Open it in the reader</a>, select a passage and choose Quote. It then appears here with its exact page.</p>}
      </div>
    </Modal>
  );
}

function DocPicker({ exclude, projectId, onClose, onPick }: { exclude: number[]; projectId: number | null; onClose: () => void; onPick: (body: Record<string, unknown>) => void }) {
  const { boot } = useApp();
  const [text, setText] = useState("");
  const dq = useDebounced(text, 200);
  const [project, setProject] = useState<string>(projectId ? String(projectId) : "");
  const [sel, setSel] = useState<Set<number>>(new Set());
  const { data } = useLoad<{ items: Doc[]; total?: number }>(() => api.get("/documents", { q: dq, project, limit: 100, sort: dq ? "title" : "added", dir: dq ? "asc" : "desc" }), [dq, project]);
  const rows = data?.items.filter((d) => !exclude.includes(d.id)) || [];
  return (
    <Modal title="Add documents to the matrix" width={680} onClose={onClose}
      footer={<><button className="btn mr-auto" disabled={!rows.length} onClick={() => onPick({ doc_ids: rows.map((r) => r.id) })}>Add all {rows.length} shown</button><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!sel.size} onClick={() => onPick({ doc_ids: [...sel] })}>Add {sel.size || ""}</button></>}>
      <div className="flex gap-2 mb-3">
        <input autoFocus className="input flex-1" placeholder="Search the library by title, author or file name" aria-label="Search the library" value={text} onChange={(e) => setText(e.target.value)} />
        <select className="input w-auto max-w-[220px]" aria-label="Project" value={project} onChange={(e) => setProject(e.target.value)}><option value="">All projects</option>{boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
      </div>
      <div className="border-t border-line max-h-[46vh] overflow-auto" data-picker>
        {rows.map((d) => (
          <label key={d.id} className="flex items-baseline gap-2.5 py-1.5 border-b border-line hover:bg-wash cursor-pointer">
            <input type="checkbox" checked={sel.has(d.id)} onChange={(e) => { const n = new Set(sel); e.target.checked ? n.add(d.id) : n.delete(d.id); setSel(n); }} />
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
