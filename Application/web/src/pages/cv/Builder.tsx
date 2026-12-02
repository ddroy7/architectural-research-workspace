// CV & Resume Builder: the Document Builder. Left: sections and entries of this document (order, choice, own wording).
// Middle: the live preview. For a document on one of your own Word templates the preview is Word's own PDF of the
// generated .docx, drawn as pictures (updated after each saved change). Right: target, template and settings.
// Wording changed here stays in this document; "Use in master profile" is a separate, confirmed step.
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../api";
import { useAutosave, SaveLabel } from "../../autosave";
import { href, nav, useApp } from "../../store";
import { AutoTextarea, Icon, useLoad } from "../../ui";
import { PfHead } from "../portfolio/pfui";
import { VerifyChip } from "./Entries";
import { dateRange, entryTitle, type CvDoc, type CvStatus, type DocEntry, type DocRow, type DocSection, type DocSettings, type Entry, type Report } from "./cvapi";

interface Tpl { id: number; name: string; kind: string; family: string; status: string; source_mtime: string; source_path: string; note: string; info: any }
interface Body { settings: DocSettings; content: { sections: DocSection[] } }

export default function Builder({ id, st }: { id: number | null; st: CvStatus }) {
  const docs = useLoad(() => api.get<DocRow[]>("/cv/docs"), []);
  if (!id) {
    return (
      <div className="flex-1 overflow-auto">
        <PfHead title="Document Builder" sub="Choose a document, or start one in Overview." />
        <ul className="px-8 py-4 max-w-[800px]">
          {(docs.data || []).filter((d) => d.status !== "archived").map((d) => (
            <li key={d.id} className="flex justify-between py-2 border-b border-line"><a className="hover:underline" href={href(`cv/builder/${d.id}`)}>{d.name}</a>
              <span className="label">{st.kinds[d.kind]} · {d.status}</span></li>
          ))}
        </ul>
      </div>
    );
  }
  return <Doc id={id} st={st} />;
}

function Doc({ id, st }: { id: number; st: CvStatus }) {
  const { fail, toast, confirm } = useApp();
  const doc = useLoad(() => api.get<CvDoc>(`/cv/docs/${id}`), [id]);
  const ents = useLoad(() => api.get<Entry[]>("/cv/entries?archived=1"), []);
  const tpls = useLoad(() => api.get<{ items: Tpl[] }>("/cv/templates"), []);
  const [body, setBody] = useState<Body | null>(null);
  const [sel, setSel] = useState<number | null>(null);
  useEffect(() => { if (doc.data) setBody({ settings: doc.data.settings, content: doc.data.content }); }, [doc.data?.id]);
  const d = doc.data;
  const final = d?.status === "final";
  const a = useAutosave<Body | null>(`cv-doc:${id}`, body, d ? { settings: d.settings, content: d.content } : undefined, async (v) => {
    if (!v || final) return;
    await api.patch(`/cv/docs/${id}`, v);
    setSaved((n) => n + 1);
  }, { label: "CV document " + (d?.name || "") });
  const [saved, setSaved] = useState(0);
  const byId = useMemo(() => Object.fromEntries((ents.data || []).map((e) => [e.id, e])), [ents.data]);
  if (!d || !body) return <div className="p-8 text-muted">{doc.error || "Loading…"}</div>;
  const s = body.settings;
  const setS = (patch: Partial<DocSettings>) => setBody({ ...body, settings: { ...s, ...patch } });
  const setSecs = (secs: DocSection[]) => setBody({ ...body, content: { sections: secs } });
  const docx = s.engine === "docx";

  const act = async (what: string, extra: object = {}) => {
    try { await a.flush(); await api.post(`/cv/docs/${id}/${what}`, extra); doc.reload(); setBody(null); setTimeout(() => doc.reload(), 0); } catch (e) { fail(e); }
  };
  const finalize = async () => {
    if (!(await confirm({ title: "Make this version final?", body: "It keeps the data it has now. Later changes to the master profile will be listed for it but never applied to it. You can still make a new draft from it.", confirm: "Make final" }))) return;
    await act("finalize");
    toast("Final. Master changes will be listed, never applied to this version.", "ok");
  };

  return (
    <div className="flex-1 flex flex-col min-h-0">
      <header className="pf-head">
        <div className="min-w-0">
          <h1 className="pf-title truncate">{d.name}</h1>
          <div className="pf-sub">{st.kinds[d.kind]}{d.target ? ` · for ${d.target}` : ""} · {d.status}{docx ? " · your Word template" : " · app design"}</div>
        </div>
        <div className="flex items-center gap-3">
          <SaveLabel a={a} />
          {final ? <button className="btn" onClick={() => act("duplicate", { name: d.name + " (new draft)" }).then(() => toast("A new draft was made: see Saved Versions.", "ok"))}>New draft from this</button>
            : <button className="btn" onClick={finalize}>Make final</button>}
          <a className="btn" href={href("cv/export", { doc: id })}>Export</a>
        </div>
      </header>
      {d.needs_update.length > 0 && (
        <div className="px-8 py-2 border-b border-accent2 text-[12.5px] flex items-center gap-3 flex-wrap">
          <span className="text-accent2">{d.needs_update.length} entr{d.needs_update.length === 1 ? "y" : "ies"} changed in the master profile since this version {final ? "was made final (not applied)" : "last took the master data"}: {d.needs_update.slice(0, 4).map((x) => x.title).join("; ")}.</span>
          {!final && <button className="btn h-6" onClick={() => act("accept-master")}>Seen, keep using the master data</button>}
        </div>
      )}
      {final && <div className="px-8 py-1.5 border-b border-line text-muted text-[12px]">Final version: shown with the data it was finalised with. Editing is closed.</div>}
      <div className="flex-1 flex min-h-0">
        <Left secs={body.content.sections} setSecs={setSecs} byId={byId} sel={sel} setSel={setSel} st={st} disabled={final} docId={id} settings={s} />
        <Middle id={id} docx={docx} body={body} saved={saved} state={a.state} sel={sel} setSel={setSel} doc={d} applyCut={(c) => setSecs(applyCut(body.content.sections, c))} />
        <Right d={d} s={s} setS={setS} st={st} tpls={tpls.data?.items || []} disabled={final} reloadDoc={() => doc.reload()} sel={sel} byId={byId}
          secs={body.content.sections} setSecs={setSecs} />
      </div>
    </div>
  );
}

interface Cut { action: string; id: number; title: string; saves_mm: number; why: string; section: string }
function applyCut(secs: DocSection[], c: Cut): DocSection[] {
  return secs.map((s) => ({ ...s, entries: s.entries.map((it) => {
    if (it.id !== c.id) return it;
    if (c.action === "leave_out") return { ...it, include: false };
    if (c.action === "hide_description") return { ...it, override: { ...it.override, hide_description: true } };
    return it;
  }) }));
}

// ------------------------------------------------------------------ left: sections and entries

function Left({ secs, setSecs, byId, sel, setSel, st, disabled, docId, settings }: {
  secs: DocSection[]; setSecs: (s: DocSection[]) => void; byId: Record<number, Entry>; sel: number | null; setSel: (n: number | null) => void;
  st: CvStatus; disabled: boolean; docId: number; settings: DocSettings;
}) {
  const label = Object.fromEntries(st.sections);
  const [drag, setDrag] = useState<{ sec?: number; ent?: [number, number] } | null>(null);
  const [adding, setAdding] = useState<string | null>(null);
  const upd = (i: number, patch: Partial<DocSection>) => setSecs(secs.map((s, j) => j === i ? { ...s, ...patch } : s));
  const moveSec = (from: number, to: number) => { const n = [...secs]; const [x] = n.splice(from, 1); n.splice(to, 0, x); setSecs(n); };
  const moveEnt = (si: number, from: number, to: number) => {
    const es = [...secs[si].entries]; const [x] = es.splice(from, 1); es.splice(to, 0, x); upd(si, { entries: es });
  };
  const missing = (key: string) => {
    const inDoc = new Set(secs.flatMap((s) => s.entries.map((e) => e.id)));
    return Object.values(byId).filter((e) => e.section === key && !inDoc.has(e.id) && !e.archived_at);
  };
  const sortChrono = (si: number) => {
    const y = (e?: Entry) => { if (!e) return 0; const v = (e.end || e.start || "").slice(0, 4); return e.ongoing ? 9999 : +v || (e.atlas?.end_year || e.atlas?.start_year || 0); };
    upd(si, { entries: [...secs[si].entries].sort((p, q) => y(byId[q.id]) - y(byId[p.id])) });
  };
  return (
    <aside className="w-[330px] shrink-0 border-r border-line overflow-auto text-[12.5px]" aria-label="Sections and entries">
      <div className="px-4 py-2 label border-b border-line">Sections · drag to reorder</div>
      {secs.map((s, si) => (
        <section key={s.key} className={"border-b border-line " + (s.visible ? "" : "opacity-60")}
          draggable={!disabled} onDragStart={(e) => { e.stopPropagation(); setDrag({ sec: si }); }} onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => { e.stopPropagation(); if (drag?.sec != null && drag.sec !== si) moveSec(drag.sec, si); setDrag(null); }}>
          <div className="flex items-center gap-2 px-3 pt-2">
            <span className="cursor-grab text-muted select-none" title="Drag the section">⋮⋮</span>
            <input type="checkbox" disabled={disabled} checked={s.visible} onChange={(e) => upd(si, { visible: e.target.checked })} aria-label={"Show " + label[s.key]} />
            <input className="input h-6 flex-1 font-medium" disabled={disabled} value={s.heading} placeholder={label[s.key]} title="Heading (empty: the template's own)"
              onChange={(e) => upd(si, { heading: e.target.value })} />
          </div>
          <div className="flex items-center gap-3 px-3 py-1 text-[11px] text-muted">
            <label className="flex items-center gap-1"><input type="checkbox" disabled={disabled} checked={s.break_before} onChange={(e) => upd(si, { break_before: e.target.checked })} />page break before</label>
            <button className="pf-link" disabled={disabled} onClick={() => sortChrono(si)}>newest first</button>
            <button className="pf-link" disabled={disabled} onClick={() => setAdding(adding === s.key ? null : s.key)}>+ entries</button>
          </div>
          {adding === s.key && (
            <ul className="mx-3 mb-2 border border-line">
              {!missing(s.key).length && <li className="p-2 text-muted">Every entry of this section is already in the document.</li>}
              {missing(s.key).map((e) => (
                <li key={e.id} className="flex items-center justify-between gap-2 px-2 py-1 border-b border-line last:border-0">
                  <span className="truncate">{entryTitle(e)}{e.visibility === "hide" && <span className="chip ml-1">hidden</span>}</span>
                  <button className="pf-link" onClick={() => upd(si, { visible: true, entries: [...s.entries, { id: e.id, include: true, override: {}, break_before: false }] })}>Add</button>
                </li>
              ))}
            </ul>
          )}
          <ul className="pb-2">
            {s.entries.map((it, ei) => {
              const e = byId[it.id];
              return (
                <li key={it.id} draggable={!disabled}
                  onDragStart={(ev) => { ev.stopPropagation(); setDrag({ ent: [si, ei] }); }} onDragOver={(ev) => ev.preventDefault()}
                  onDrop={(ev) => { ev.stopPropagation(); if (drag?.ent && drag.ent[0] === si) moveEnt(si, drag.ent[1], ei); setDrag(null); }}
                  className={"flex items-start gap-2 px-3 py-1 cursor-pointer " + (sel === it.id ? "bg-wash" : "hover:bg-wash")} onClick={() => setSel(it.id)}>
                  <input type="checkbox" className="mt-0.5" disabled={disabled} checked={it.include} aria-label="Include"
                    onClick={(ev) => ev.stopPropagation()}
                    onChange={(ev) => upd(si, { entries: s.entries.map((x, j) => j === ei ? { ...x, include: ev.target.checked } : x) })} />
                  <span className={"min-w-0 flex-1 " + (it.include ? "" : "text-muted line-through")}>
                    <span className="block truncate">{it.override.title || (e ? entryTitle(e) : `(entry ${it.id} removed)`)}</span>
                    <span className="block text-[11px] text-muted truncate">{e ? (it.override.date_text || dateRange(e) || e.atlas?.years || "") : ""}{Object.keys(it.override).length ? " · own wording" : ""}</span>
                  </span>
                  {e && <VerifyChip v={e.verify} short />}
                </li>
              );
            })}
          </ul>
        </section>
      ))}
      <p className="p-3 text-muted text-[11.5px]">{settings.engine === "docx" ? "Sections not in your Word template use its heading style." : ""} Unticked entries stay in the list for this document only.</p>
      <span className="hidden">{docId}</span>
    </aside>
  );
}

// ------------------------------------------------------------------ middle: preview

function Middle({ id, docx, body, saved, state, sel, setSel, doc, applyCut }: {
  id: number; docx: boolean; body: Body; saved: number; state: string; sel: number | null; setSel: (n: number) => void; doc: CvDoc; applyCut: (c: Cut) => void;
}) {
  const { fail } = useApp();
  const [pages, setPages] = useState<string[]>([]);
  const [report, setReport] = useState<Report | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [zoom, setZoom] = useState(0.8);
  const [html, setHtml] = useState("");
  const [cuts, setCuts] = useState<{ suggestions: Cut[]; plan: Cut[]; needed_mm: number; plan_saves_mm: number; note: string } | null>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  const run = useRef(0);

  // Word templates: render after each save (Word takes a few seconds), one at a time
  const renderDocx = async () => {
    const n = ++run.current;
    setBusy(true); setErr(null);
    try {
      const r = await api.post<{ pages: string[]; report: Report; notes: string[] }>(`/cv/docs/${id}/render`, {});
      if (n === run.current) { setPages(r.pages); setReport(r.report); setCuts(null); }
    } catch (e: any) { if (n === run.current) setErr(e?.message || String(e)); } finally { if (n === run.current) setBusy(false); }
  };
  // once on opening, then after each save (a single request at a time; the server also serialises per document)
  useEffect(() => { if (docx && state === "saved") renderDocx(); }, [docx, saved, id]);

  // app designs: HTML preview of the unsaved state
  useEffect(() => {
    if (docx) return;
    const t = window.setTimeout(() => {
      api.post<{ html: string }>("/cv/preview", { id, settings: body.settings, content: body.content }).then((r) => setHtml(r.html)).catch(fail);
    }, 350);
    return () => window.clearTimeout(t);
  }, [docx, JSON.stringify(body)]);
  useEffect(() => {
    const on = (ev: MessageEvent) => {
      if (ev.data?.type === "cv-report") { setReport(ev.data.report); setCuts(null); }
      if (ev.data?.type === "cv-select") setSel(ev.data.id);
    };
    window.addEventListener("message", on);
    return () => window.removeEventListener("message", on);
  }, []);
  useEffect(() => { frame.current?.contentWindow?.postMessage({ type: "cv-zoom", zoom }, "*"); }, [zoom, html]);
  useEffect(() => { if (sel) frame.current?.contentWindow?.postMessage({ type: "cv-sel", id: sel, scroll: true }, "*"); }, [sel, html]);

  const suggest = async () => {
    try { setCuts(await api.post(`/cv/docs/${id}/fit`, { report })); } catch (e) { fail(e); }
  };
  const over = report?.over_limit;
  return (
    <main className="flex-1 min-w-0 flex flex-col bg-wash" aria-label="Preview">
      <div className="flex items-center gap-3 px-4 h-9 border-b border-line bg-paper text-[12px] shrink-0">
        <span className="label">Preview</span>
        {report && <span className={over ? "text-accent2" : "text-muted"}>{report.pages} page{report.pages === 1 ? "" : "s"}{report.max_pages ? ` of ${report.max_pages} allowed` : ""}{over ? ` · about ${Math.round(report.overflow_mm)} mm too long` : ""}</span>}
        {busy && <span className="text-muted">Word is making the PDF…</span>}
        <span className="flex-1" />
        {docx && <button className="btn h-6" onClick={renderDocx} disabled={busy}>Update</button>}
        <button className="btn-ghost h-6" onClick={() => setZoom(Math.max(0.4, zoom - 0.1))} aria-label="Smaller"><Icon name="zoomOut" /></button>
        <span className="mono w-10 text-center">{Math.round(zoom * 100)}%</span>
        <button className="btn-ghost h-6" onClick={() => setZoom(Math.min(1.6, zoom + 0.1))} aria-label="Larger"><Icon name="zoomIn" /></button>
      </div>
      {over && (
        <div className="px-4 py-2 bg-paper border-b border-accent2 text-[12.5px]">
          <div className="flex items-center gap-3"><span className="text-accent2">Over the page limit. Type size and margins stay as they are: choose what to leave out.</span>
            <button className="btn h-6" onClick={suggest}>Suggest cuts</button></div>
          {cuts && (
            <div className="mt-2">
              <div className="text-muted mb-1">{cuts.note} Needed about {cuts.needed_mm} mm; the first {cuts.plan.length} would save about {cuts.plan_saves_mm} mm{report?.estimated ? " (estimated from text length)" : ""}.</div>
              <ul className="max-h-[160px] overflow-auto">
                {cuts.suggestions.map((c, i) => (
                  <li key={i} className="flex items-center gap-2 py-0.5">
                    <span className="label w-28 shrink-0">{c.action === "leave_out" ? "leave out" : c.action === "fewer_bullets" ? "fewer bullets" : "hide description"}</span>
                    <span className="flex-1 truncate">{c.title} <span className="text-muted">· {c.why} · ~{c.saves_mm} mm</span></span>
                    {c.action !== "fewer_bullets" ? <button className="pf-link" onClick={() => applyCut(c)}>Apply</button> : <button className="pf-link" onClick={() => setSel(c.id)}>Edit</button>}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
      {err && <div className="px-4 py-2 text-accent2 bg-paper border-b border-line text-[12.5px]">{err}</div>}
      <div className="flex-1 overflow-auto">
        {docx ? (
          <div className="flex flex-col items-center gap-4 py-4">
            {pages.map((p, i) => (
              <figure key={p} className="relative">
                <img src={"/api" + p.replace(/^\/api/, "")} alt={`Page ${i + 1}`} style={{ width: 850 * zoom }} className={"bg-paper shadow-sm " + (report?.max_pages && i >= report.max_pages ? "outline outline-2 outline-accent2" : "")} />
                <figcaption className="label text-center mt-1">Page {i + 1}{report?.max_pages && i >= report.max_pages ? " · beyond the limit" : ""}</figcaption>
              </figure>
            ))}
            {!pages.length && !busy && !err && <div className="text-muted p-8">No preview yet.</div>}
          </div>
        ) : (
          <iframe ref={frame} title="CV preview" srcDoc={html} className="w-full h-full border-0" sandbox="allow-scripts" />
        )}
      </div>
      <span className="hidden">{doc.id}</span>
    </main>
  );
}

// ------------------------------------------------------------------ right: settings, target, selected entry

function Right({ d, s, setS, st, tpls, disabled, reloadDoc, sel, byId, secs, setSecs }: {
  d: CvDoc; s: DocSettings; setS: (p: Partial<DocSettings>) => void; st: CvStatus; tpls: Tpl[]; disabled: boolean; reloadDoc: () => void;
  sel: number | null; byId: Record<number, Entry>; secs: DocSection[]; setSecs: (s: DocSection[]) => void;
}) {
  const [tab, setTab] = useState<"entry" | "layout" | "target">(sel ? "entry" : "layout");
  useEffect(() => { if (sel) setTab("entry"); }, [sel]);
  return (
    <aside className="w-[340px] shrink-0 border-l border-line overflow-auto bg-paper text-[12.5px]" aria-label="Settings">
      <div className="flex gap-4 px-4 h-9 items-center border-b border-line">
        {(["entry", "layout", "target"] as const).map((k) => <button key={k} className={"pf-link " + (tab === k ? "pf-link-on underline underline-offset-4" : "")} onClick={() => setTab(k)}>{{ entry: "Entry", layout: "Layout", target: "Target" }[k]}</button>)}
      </div>
      {tab === "entry" && <EntryPanel d={d} sel={sel} byId={byId} secs={secs} setSecs={setSecs} disabled={disabled} />}
      {tab === "layout" && <Layout d={d} s={s} setS={setS} st={st} tpls={tpls} disabled={disabled} />}
      {tab === "target" && <Target d={d} st={st} byId={byId} secs={secs} setSecs={setSecs} disabled={disabled} reloadDoc={reloadDoc} />}
    </aside>
  );
}

function EntryPanel({ d, sel, byId, secs, setSecs, disabled }: { d: CvDoc; sel: number | null; byId: Record<number, Entry>; secs: DocSection[]; setSecs: (s: DocSection[]) => void; disabled: boolean }) {
  const { confirm, fail, toast } = useApp();
  const e = sel ? byId[sel] : null;
  const loc = secs.flatMap((s, si) => s.entries.map((it, ei) => ({ si, ei, it }))).find((x) => x.it.id === sel);
  if (!e || !loc) return <p className="p-4 text-muted">Click an entry on the left or in the preview.</p>;
  const ov = loc.it.override;
  const setOv = (patch: Record<string, any>) => {
    const o = { ...ov, ...patch };
    for (const k of Object.keys(o)) if (o[k] === undefined) delete o[k];
    setSecs(secs.map((s, si) => si !== loc.si ? s : { ...s, entries: s.entries.map((x, ei) => ei !== loc.ei ? x : { ...x, override: o }) }));
  };
  const field = (k: string, labelText: string, master: string, multi = false) => (
    <label className="block mb-2.5">
      <span className="flex justify-between label mb-0.5"><span>{labelText}</span>{ov[k] !== undefined && <button className="pf-link" onClick={() => setOv({ [k]: undefined })}>use master</button>}</span>
      {multi ? <AutoTextarea className={"input " + (ov[k] !== undefined ? "border-accent2" : "")} disabled={disabled} rows={2} value={ov[k] ?? master} onChange={(ev) => setOv({ [k]: ev.target.value })} />
        : <input className={"input " + (ov[k] !== undefined ? "border-accent2" : "")} disabled={disabled} value={ov[k] ?? master} onChange={(ev) => setOv({ [k]: ev.target.value })} />}
    </label>
  );
  const toMaster = async () => {
    const fields = Object.keys(ov).filter((k) => ["title", "org", "location", "date_text", "description", "bullets"].includes(k));
    if (!fields.length) return;
    if (!(await confirm({ title: "Use this wording in the master profile?", body: `The master entry '${entryTitle(e)}' takes this document's ${fields.join(", ")}. Other documents that use the master wording will change too (final versions do not). A verified tick is removed.`, confirm: "Use in master profile" }))) return;
    try {
      const r = await api.post<{ verification_reset: boolean }>(`/cv/docs/${d.id}/to-master`, { entry_id: e.id, fields });
      toast(r.verification_reset ? "Master profile changed; its 'verified' tick was removed." : "Master profile changed.", "ok");
    } catch (err) { fail(err); }
  };
  return (
    <div className="p-4">
      <div className="flex items-center gap-2 mb-1"><VerifyChip v={e.verify} /><a className="pf-link" href={href("cv/experience", { entry: e.id })}>Open in master profile</a></div>
      {e.verify_note && <p className="text-muted mb-3 leading-snug">{e.verify_note}</p>}
      <p className="text-muted mb-3">Text typed here is this document's own (outlined). The master profile does not change.</p>
      {field("title", "Title", e.title || e.atlas?.name || "")}
      {field("org", "Organisation", e.org || e.atlas?.organization || "")}
      {field("location", "Place", e.location)}
      {field("date_text", "Date as shown", dateRange(e) || e.atlas?.years || "")}
      {field("description", "Description", e.description, true)}
      <label className="block mb-2.5">
        <span className="flex justify-between label mb-0.5"><span>Bullets (one per line)</span>{ov.bullets !== undefined && <button className="pf-link" onClick={() => setOv({ bullets: undefined })}>use master</button>}</span>
        <AutoTextarea className={"input " + (ov.bullets !== undefined ? "border-accent2" : "")} disabled={disabled} rows={3} value={(ov.bullets ?? e.bullets).join("\n")}
          onChange={(ev) => setOv({ bullets: ev.target.value.split("\n").filter((x, i, arr) => x.trim() || i === arr.length - 1) })} />
      </label>
      <label className="flex items-center gap-2 mb-1"><input type="checkbox" disabled={disabled} checked={!!ov.hide_description} onChange={(ev) => setOv({ hide_description: ev.target.checked || undefined })} />Leave the description out here</label>
      <label className="flex items-center gap-2 mb-3"><input type="checkbox" disabled={disabled} checked={!!ov.hide_bullets} onChange={(ev) => setOv({ hide_bullets: ev.target.checked || undefined })} />Leave the bullets out here</label>
      <button className="btn" disabled={disabled || !Object.keys(ov).some((k) => ["title", "org", "location", "date_text", "description", "bullets"].includes(k))} onClick={toMaster}>Use in master profile…</button>
    </div>
  );
}

function Layout({ d, s, setS, st, tpls, disabled }: { d: CvDoc; s: DocSettings; setS: (p: Partial<DocSettings>) => void; st: CvStatus; tpls: Tpl[]; disabled: boolean }) {
  const ready = tpls.filter((t) => t.status === "ready");
  const num = (k: keyof DocSettings, l: string, step = 0.5) => (
    <label className="flex items-center justify-between gap-2 mb-1.5"><span>{l}</span>
      <input type="number" step={step} className="input w-20 mono" disabled={disabled} value={s[k] as number} onChange={(e) => setS({ [k]: +e.target.value } as any)} /></label>
  );
  return (
    <div className="p-4 space-y-4">
      <div>
        <div className="label mb-1">Design</div>
        <select className="input" disabled={disabled} value={s.engine === "docx" ? `docx:${s.template_id}` : `html:${s.template}`}
          onChange={(e) => { const [k, v] = e.target.value.split(":"); setS(k === "docx" ? { engine: "docx", template_id: +v, template: "docx" } : { engine: "html", template: v }); }}>
          <optgroup label="Your Word templates">
            {ready.map((t) => <option key={t.id} value={`docx:${t.id}`}>{t.name} · {t.source_mtime.slice(0, 10)}</option>)}
          </optgroup>
          <optgroup label="App designs (new, only if you choose them)">
            {Object.entries(st.templates).map(([k, v]) => <option key={k} value={`html:${k}`}>{v}</option>)}
          </optgroup>
        </select>
        {s.engine === "docx" && <p className="text-muted mt-1 leading-snug">Fonts, sizes, margins, spacing, headings, rules and footer come from your Word file and are not changed here.</p>}
      </div>
      <div>
        <div className="label mb-1">Pages</div>
        <label className="flex items-center justify-between gap-2 mb-1.5"><span>Page limit</span>
          <select className="input w-28" disabled={disabled} value={s.max_pages ?? ""} onChange={(e) => setS({ max_pages: e.target.value ? +e.target.value : null })}>
            <option value="">none</option>{[1, 2, 3, 4].map((n) => <option key={n} value={n}>{n}</option>)}</select></label>
        <label className="flex items-center justify-between gap-2 mb-1.5"><span>Dates</span>
          <select className="input w-28" disabled={disabled} value={s.date_style} onChange={(e) => setS({ date_style: e.target.value as "month" | "year" })}><option value="month">Aug 2025</option><option value="year">2025</option></select></label>
        <label className="flex items-center gap-2"><input type="checkbox" disabled={disabled} checked={s.bold_name_in_citations} onChange={(e) => setS({ bold_name_in_citations: e.target.checked })} />My name in bold in citations</label>
      </div>
      {s.engine !== "docx" && (
        <div>
          <div className="label mb-1">Paper and type (app designs only)</div>
          <label className="flex items-center justify-between gap-2 mb-1.5"><span>Paper</span>
            <select className="input w-28" disabled={disabled} value={s.page} onChange={(e) => setS({ page: e.target.value as "letter" | "a4" })}><option value="letter">US Letter</option><option value="a4">A4</option></select></label>
          {(["font_body", "font_head"] as const).map((k) => (
            <label key={k} className="flex items-center justify-between gap-2 mb-1.5"><span>{k === "font_body" ? "Text font" : "Heading font"}</span>
              <select className="input w-40" disabled={disabled} value={s[k]} onChange={(e) => setS({ [k]: e.target.value })}>{st.fonts.map((f) => <option key={f}>{f}</option>)}</select></label>
          ))}
          {num("size_body", "Text size (pt)")}{num("size_small", "Small text (pt)")}{num("size_head", "Headings (pt)")}{num("size_name", "Name (pt)", 1)}{num("leading", "Line spacing", 0.02)}
          {(["top", "right", "bottom", "left"] as const).map((k) => (
            <label key={k} className="flex items-center justify-between gap-2 mb-1.5"><span>Margin {k} (mm)</span>
              <input type="number" className="input w-20 mono" disabled={disabled} value={s.margins[k]} onChange={(e) => setS({ margins: { ...s.margins, [k]: +e.target.value } })} /></label>
          ))}
          {num("section_gap", "Space before sections (mm)")}{num("entry_gap", "Space between entries (mm)")}
          <label className="flex items-center gap-2 mb-1"><input type="checkbox" disabled={disabled} checked={s.footer.page_numbers} onChange={(e) => setS({ footer: { ...s.footer, page_numbers: e.target.checked } })} />Page numbers</label>
          <label className="block mb-1"><span className="label">Footer text</span><input className="input" disabled={disabled} value={s.footer.text} onChange={(e) => setS({ footer: { ...s.footer, text: e.target.value } })} /></label>
          <label className="block"><span className="label">Header on later pages</span><input className="input" disabled={disabled} value={s.header.text} placeholder="Name · Curriculum Vitae" onChange={(e) => setS({ header: { ...s.header, text: e.target.value } })} /></label>
        </div>
      )}
      <p className="text-muted">{d.revisions.length} revisions kept (Saved Versions).</p>
    </div>
  );
}

function Target({ d, st, byId, secs, setSecs, disabled, reloadDoc }: { d: CvDoc; st: CvStatus; byId: Record<number, Entry>; secs: DocSection[]; setSecs: (s: DocSection[]) => void; disabled: boolean; reloadDoc: () => void }) {
  const { fail } = useApp();
  const [tk, setTk] = useState(d.target_kind);
  const [target, setTarget] = useState(d.target);
  const [text, setText] = useState(d.target_text);
  const [res, setRes] = useState<{ items: { id: number; section: string; title: string; score: number; why: string[]; verify: string }[]; not_in_profile: string[]; note: string } | null>(null);
  const save = async () => { try { await api.patch(`/cv/docs/${d.id}`, { target_kind: tk, target, target_text: text }); reloadDoc(); } catch (e) { fail(e); } };
  const run = async () => { try { await save(); setRes(await api.post("/cv/suggest", { target_kind: tk, text, kind: d.kind })); } catch (e) { fail(e); } };
  const inDoc = new Set(secs.flatMap((s) => s.entries.filter((e) => e.include).map((e) => e.id)));
  const add = (id: number) => {
    const e = byId[id];
    const si = secs.findIndex((s) => s.key === e.section);
    if (si < 0) return;
    const has = secs[si].entries.some((x) => x.id === id);
    setSecs(secs.map((s, i) => i !== si ? s : { ...s, visible: true, entries: has ? s.entries.map((x) => x.id === id ? { ...x, include: true } : x) : [...s.entries, { id, include: true, override: {}, break_before: false }] }));
  };
  return (
    <div className="p-4 space-y-3">
      <label className="block"><span className="label">Target</span>
        <select className="input" value={tk} onChange={(e) => setTk(e.target.value)}><option value="">(none)</option>{Object.entries(st.targets).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
      <label className="block"><span className="label">University, firm or programme</span><input className="input" value={target} onChange={(e) => setTarget(e.target.value)} onBlur={save} /></label>
      <label className="block"><span className="label">Job or programme description (pasted)</span><AutoTextarea className="input" rows={5} value={text} onChange={(e) => setText(e.target.value)} onBlur={save} /></label>
      <button className="btn" onClick={run}>Suggest entries</button>
      {res && (
        <div>
          <p className="text-muted my-2">{res.note}</p>
          {res.not_in_profile.length > 0 && <p className="mb-2"><span className="label">Words of the description not found in your profile:</span> {res.not_in_profile.join(", ")}. <span className="text-muted">Shown so you can check; nothing is added.</span></p>}
          <ul>
            {res.items.slice(0, 30).map((r) => (
              <li key={r.id} className="py-1 border-b border-line">
                <div className="flex items-center gap-2"><span className="mono w-8 text-muted">{r.score}</span><span className="flex-1 truncate">{r.title}</span>
                  {inDoc.has(r.id) ? <span className="label">in</span> : <button className="pf-link" disabled={disabled} onClick={() => add(r.id)}>Add</button>}</div>
                <div className="text-[11px] text-muted pl-10">{r.why.join(" · ")}</div>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export function useDocsList() { return useLoad(() => api.get<DocRow[]>("/cv/docs"), []); }
export { nav };
export type { DocEntry };
