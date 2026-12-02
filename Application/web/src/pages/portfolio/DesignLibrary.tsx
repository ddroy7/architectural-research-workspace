// Portfolio Studio: Cover Library and Additional Pages. Import a PDF or image, or make a simple page here.
// The editor is deliberately small (text, text boxes, rectangles, lines, images, background, layer order).
import { useEffect, useState } from "react";
import { api } from "../../api";
import { nav, useApp } from "../../store";
import { Icon, IconBtn, Inline, Modal } from "../../ui";
import { PageImg } from "./pf";
import { Empty, PfHead, Switch } from "./pfui";

const CATS: Record<string, string> = { cv: "CV and résumé", biography: "Biography", personal_statement: "Personal statement", research_statement: "Research statement",
  publications: "Publication list", introduction: "Introduction", divider: "Project divider", contact: "Contact page", blank: "Blank page",
  custom_text: "Custom text page", custom_pdf: "Custom PDF pages", image: "Full-page image" };
const FIELDS = ["{name}", "{title}", "{subtitle}", "{years}", "{contact}", "{category}", "{destination}"];

export default function DesignLibrary({ kind, tab: tab0 }: { kind: "covers" | "extras"; tab?: "pages" | "templates" }) {
  const { fail, prompt, confirm } = useApp();
  const [tab, setTab] = useState<"pages" | "templates">(tab0 || "pages");
  const [cat, setCat] = useState("");
  const [making, setMaking] = useState<null | "design" | "file">(null);
  const [rows, setRows] = useState<any[]>([]);
  const [sel, setSel] = useState<any>(null);
  const [v, setV] = useState(0);
  const [fonts, setFonts] = useState<any[]>([]);
  const load = () => api.get<any[]>(`/pf/${kind}`).then((r) => { setRows(r); if (sel) setSel(r.find((x) => x.id === sel.id) || null); }).catch(fail);
  useEffect(() => { load(); api.get<any>("/pf/fonts").then((r) => setFonts(r.fonts)).catch(() => null); }, [kind]);
  const choose = () => api.post<{ path: string | null }>("/pf/files/choose").then((r) => r.path).catch((e) => { fail(e); return null; });
  const create = async (mode: "design" | "file", name: string, category: string) => {
    if (!name.trim()) return;
    const body: any = { name };
    if (kind === "extras") body.category = category;
    if (mode === "file") {
      body.path = await choose();
      if (!body.path) return;
    }
    api.post<any>(`/pf/${kind}`, body).then((r) => { setMaking(null); load(); setSel(r); }).catch(fail);
  };
  const save = (patch: any) => api.patch<any>(`/pf/${kind}/${sel.id}`, patch).then((r) => { setSel(r); setV(v + 1); load(); }).catch(fail);
  const design = sel?.design || { background: "#FFFFFF", elements: [] };
  const setEl = (i: number, ch: any) => save({ design: { ...design, elements: design.elements.map((e: any, k: number) => k === i ? { ...e, ...ch } : e) } });
  const move = (i: number, d: number) => { const els = [...design.elements]; const j = i + d; if (j < 0 || j >= els.length) return; [els[i], els[j]] = [els[j], els[i]]; save({ design: { ...design, elements: els } }); };
  const add = (type: string) => {
    const base: any = { type, x: 30, y: 60 };
    if (type === "text") Object.assign(base, { text: "{title}", font: "HelveticaNeue", size_pt: 24, fill: "#1A1A1A", align: "left" });
    if (type === "textbox") Object.assign(base, { w: 170, h: 120, text: "", font: "HelveticaNeue", size_pt: 11, leading_pt: 4, fill: "#1A1A1A" });
    if (type === "rect") Object.assign(base, { w: 100, h: 40, fill: "#1554E8" });
    if (type === "line") Object.assign(base, { x1: 30, y1: 100, x2: 390, y2: 100, stroke: "#1A1A1A", width: 0.3 });
    if (type === "image") Object.assign(base, { w: 200, h: 150, path: "", fit: "fill" });
    save({ design: { ...design, elements: [...design.elements, base] } });
  };
  const num = (e: any, k: string, i: number) => <input className="input !w-16" type="number" defaultValue={e[k]} onBlur={(ev) => setEl(i, { [k]: Number(ev.target.value) })} aria-label={k} />;
  const shown = rows.filter((r) => !cat || (kind === "extras" ? r.category : r.side) === cat);
  const cats = kind === "extras" ? [...new Set(rows.map((r) => r.category))] : [...new Set(rows.map((r) => r.side))];
  const card = (r: any) => (
    <button key={r.id} className={"text-left group " + (sel?.id === r.id ? "" : "")} onClick={() => setSel(sel?.id === r.id ? null : r)} aria-pressed={sel?.id === r.id}>
      <div className={"pf-thumb " + (sel?.id === r.id ? "!border-ink outline outline-1 outline-ink" : "group-hover:border-ink")}>
        <PageImg url={`/api/pf/${kind}/${r.id}/preview.pdf?v=${r.updated_at || ""}`} page={r.kind === "pdf" ? (r.page || 0) : 0} width={sel ? 240 : 420} /></div>
      <div className="mt-1.5 truncate font-medium">{r.name}{r.version_label ? <span className="text-muted font-normal"> · {r.version_label}</span> : ""}</div>
      <div className="text-muted text-[11px]">{kind === "extras" ? CATS[r.category] || r.category : r.side} · {r.kind === "pdf" ? "PDF" : r.kind === "image" ? "image" : "made here"}</div>
    </button>
  );
  return (
    <div className="flex-1 flex flex-col min-h-0">
      <PfHead title={kind === "covers" ? "Cover designs" : "Pages & Templates"}
        sub={kind === "covers" ? "Covers made here or imported as files. Portfolios refer to them." : tab === "pages"
          ? `${rows.length} page${rows.length === 1 ? "" : "s"} for any portfolio: CV, biography, statements, publication lists, introductions, dividers. Duplicate a page to keep versions.`
          : "Templates are whole portfolios kept as starting points; using one makes a new, independent portfolio."}
        more={tab === "pages" ? [{ label: "Import a PDF or image…", onClick: () => setMaking("file") }] : undefined}
        primary={tab === "pages" ? <button className="btn-primary" onClick={() => setMaking("design")}><Icon name="plus" size={12} /> New page</button> : undefined}>
        {kind === "extras" && <Switch label="Library" value={tab} onChange={(t) => { setTab(t); setSel(null); }} options={[["pages", "Pages"], ["templates", "Templates"]]} />}
      </PfHead>
      {making && <NewPage kind={kind} mode={making} onClose={() => setMaking(null)} onCreate={(n, c) => create(making, n, c)} />}
      {tab === "templates" ? <Templates /> : (
      <div className={"flex-1 grid min-h-0 " + (sel ? "grid-cols-[minmax(260px,32%)_1fr]" : "grid-cols-1")}>
        <div className="overflow-auto px-8 py-4">
          {cats.length > 1 && <div className="flex gap-4 mb-3 flex-wrap"><Switch label="Kind" value={cat} onChange={setCat} options={[["", `All ${rows.length}`], ...cats.map((c) => [c, `${kind === "extras" ? CATS[c] || c : c} ${rows.filter((r) => (kind === "extras" ? r.category : r.side) === c).length}`] as [string, string])]} /></div>}
          {rows.length === 0 && <Empty title="No pages yet">Make a page here (text, boxes, lines, images and the portfolio's own fields), or import a PDF or an image.</Empty>}
          <div className="grid gap-x-5 gap-y-6" style={{ gridTemplateColumns: `repeat(auto-fill, minmax(${sel ? 150 : 230}px, 1fr))` }}>{shown.map(card)}</div>
        </div>
        {sel ? (
          <div className="overflow-auto p-4 grid grid-cols-[1fr_340px] gap-5 border-l border-line">
            <div>
              <div className="border border-line bg-white"><PageImg key={v + "-" + sel.id} url={`/api/pf/${kind}/${sel.id}/preview.pdf?v=${v}`} page={sel.kind === "pdf" ? (sel.page || 0) : 0} width={900} /></div>
              <p className="text-muted text-[11px] mt-1">Preview with placeholder fields; in a portfolio the fields come from that portfolio (Section, Text fields).</p>
            </div>
            <div>
              <Inline className="h-serif text-[18px]" label="Name" value={sel.name} onSave={(n) => n.trim() ? save({ name: n }) : false} />
              {kind === "extras" && <div className="flex gap-1 my-1"><Inline label="Version label" value={sel.version_label} onSave={(n) => save({ version_label: n })} placeholder="version label" /></div>}
              {kind === "covers" && <select className="input my-1" value={sel.side} onChange={(e) => save({ side: e.target.value })}><option value="front">Front</option><option value="back">Back</option><option value="either">Front or back</option></select>}
              <div className="flex gap-1 my-2">
                <button className="btn" onClick={() => api.post(`/pf/${kind}/${sel.id}/duplicate`, kind === "extras" ? { version_label: "" } : {}).then(load).catch(fail)}><Icon name="copy" size={12} /> Duplicate</button>
                <button className="btn-danger" onClick={async () => { if (await confirm({ title: `Move "${sel.name}" to the trash?`, danger: true })) api.del(`/pf/${kind}/${sel.id}`).then(() => { setSel(null); load(); }).catch(fail); }}><Icon name="trash" size={12} /></button>
              </div>
              {(sel.kind === "design" || sel.kind === "text") && (
                <>
                  <label className="flex items-center gap-2 text-[12px] my-2">Background <input type="color" value={design.background} onChange={(e) => save({ design: { ...design, background: e.target.value } })} /></label>
                  <div className="flex flex-wrap gap-1 mb-2">{["text", "textbox", "rect", "line", "image"].map((t) => <button key={t} className="btn !h-6" onClick={() => add(t)}>+ {t}</button>)}</div>
                  <p className="text-muted text-[11px] mb-2">Fields: {FIELDS.join(" ")}. Positions in mm from the top left; the last element is on top.</p>
                  {design.elements.map((e: any, i: number) => (
                    <div key={i} className="border border-line p-1.5 mb-1.5 text-[11.5px]">
                      <div className="flex items-center gap-1 mb-1"><span className="label flex-1">{i + 1} · {e.type}</span>
                        <IconBtn icon="up" title="Lower in the stack" onClick={() => move(i, -1)} /><IconBtn icon="down" title="Higher in the stack" onClick={() => move(i, 1)} />
                        <IconBtn icon="x" title="Remove" onClick={() => save({ design: { ...design, elements: design.elements.filter((_: any, k: number) => k !== i) } })} /></div>
                      {e.type === "line" ? <div className="flex gap-1">{num(e, "x1", i)}{num(e, "y1", i)}{num(e, "x2", i)}{num(e, "y2", i)}{num(e, "width", i)}</div>
                        : <div className="flex gap-1">{num(e, "x", i)}{num(e, "y", i)}{e.w !== undefined && num(e, "w", i)}{e.h !== undefined && num(e, "h", i)}</div>}
                      {(e.type === "text" || e.type === "textbox") && <>
                        <textarea className="input mt-1" rows={e.type === "textbox" ? 4 : 1} defaultValue={e.text} onBlur={(ev) => setEl(i, { text: ev.target.value })} aria-label="Text" />
                        <div className="flex gap-1 mt-1">
                          <select className="input" value={e.font} onChange={(ev) => setEl(i, { font: ev.target.value })}>{(fonts.length ? fonts : [{ postscript: e.font, family: e.font, style: "" }]).map((f: any) => <option key={f.postscript} value={f.postscript}>{f.family} {f.style}</option>)}</select>
                          {num(e, "size_pt", i)}
                          <select className="input !w-20" value={e.align || "left"} onChange={(ev) => setEl(i, { align: ev.target.value })}><option value="left">left</option><option value="center">centre</option><option value="right">right</option></select>
                        </div></>}
                      {(e.type === "text" || e.type === "textbox" || e.type === "rect") && <input type="color" className="mt-1" value={e.fill || "#000000"} onChange={(ev) => setEl(i, { fill: ev.target.value })} />}
                      {e.type === "line" && <input type="color" className="mt-1" value={e.stroke || "#000000"} onChange={(ev) => setEl(i, { stroke: ev.target.value })} />}
                      {e.type === "image" && <button className="btn !h-6 mt-1" onClick={async () => { const p = await choose(); if (p) api.post<any>("/pf/images", { path: p }).then((r) => setEl(i, { path: r.path })).catch(fail); }}>{e.path ? "Change image" : "Choose image"}</button>}
                    </div>
                  ))}
                </>
              )}
            </div>
          </div>
        ) : null}
      </div>)}
    </div>
  );
}

function NewPage({ kind, mode, onClose, onCreate }: { kind: string; mode: "design" | "file"; onClose: () => void; onCreate: (name: string, cat: string) => void }) {
  const [name, setName] = useState("");
  const [cat, setCat] = useState(mode === "file" ? "custom_pdf" : "custom_text");
  return (
    <Modal title={mode === "file" ? "Import a PDF or image" : kind === "covers" ? "New cover" : "New page"} onClose={onClose} width={460}
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!name.trim()} onClick={() => onCreate(name, cat)}>{mode === "file" ? "Choose the file…" : "Create"}</button></>}>
      <label className="block mb-3"><span className="label">Name</span><input className="input mt-1" autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. CV, short" /></label>
      {kind === "extras" && <label className="block"><span className="label">Kind of page</span>
        <select className="input mt-1" value={cat} onChange={(e) => setCat(e.target.value)}>{Object.entries(CATS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>}
      {mode === "file" && <p className="text-muted text-[11.5px] mt-3">The file is copied into Portfolio Studio; the original is not changed.</p>}
    </Modal>
  );
}

/** Portfolios kept as starting points. */
function Templates() {
  const { fail, prompt, confirm } = useApp();
  const [rows, setRows] = useState<any[] | null>(null);
  const load = () => api.get<any[]>("/pf/templates").then(setRows).catch(fail);
  useEffect(() => { load(); }, []);
  const use = async (t: any) => {
    const name = await prompt({ title: `New portfolio from "${t.name}"`, label: "Name", value: t.name.replace(" (template)", ""), confirm: "Create" });
    if (name?.trim()) api.post<any>(`/pf/templates/${t.id}/use`, { name }).then((p) => nav("portfolio/portfolios/" + p.id)).catch(fail);
  };
  if (!rows) return <div className="p-8 text-muted">Loading…</div>;
  if (!rows.length) return <Empty title="No templates yet">Open a portfolio in Portfolios and choose "Save as template" from its menu. A template keeps the sections, covers, numbering and Content settings, and starts a new portfolio that changes on its own.</Empty>;
  return (
    <div className="overflow-auto px-8 py-4">
      {rows.map((t) => (
        <div key={t.id} className="pf-row flex items-center gap-4 py-2.5">
          <span className="flex-1 min-w-0"><span className="font-medium">{t.name}</span><span className="text-muted"> · {t.n_projects ?? 0} projects · saved {String(t.updated_at || t.created_at || "").slice(0, 10)}</span></span>
          <button className="btn-primary" onClick={() => use(t)}>Use</button>
          <button className="btn-ghost text-muted" onClick={async () => { if (await confirm({ title: `Move the template "${t.name}" to the trash?`, danger: true })) api.del(`/pf/portfolios/${t.id}`).then(load).catch(fail); }}>Remove</button>
        </div>
      ))}
    </div>
  );
}
