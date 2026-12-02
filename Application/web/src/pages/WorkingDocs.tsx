// Working Documents: Word and PowerPoint files that are edited outside the application and connected to a project.
// The originals are only read, except when a change or a restore was previewed and approved here.
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, fmtBytes, type Annotation } from "../api";
import { href, useApp } from "../store";
import { copyText, download, Empty, ErrorNote, Icon, Menu, Modal, SectionHead, useLoad } from "../ui";
import { useAi } from "./Assistant";

interface WdFile {
  id: number; project_id: number; path: string; filename: string; name: string; label: string; kind: "docx" | "pptx"; kind_label: string; app: string;
  role: string; size: number | null; mtime: number | null; status: "present" | "missing"; index_state: string; index_error: string;
  indexed_at: string | null; changed_at: string | null; keep_versions: number; open_elsewhere: string[]; candidates: string[];
  n_blocks: number; n_units: number; n_paragraphs: number; words: number; n_versions: number; n_revisions: number; n_links: number; sha256: string;
  pdf: { id: number; title: string; older_than_file: boolean; matched: number } | null;
  outline?: any[]; edits?: { id: number; applied_at: string; summary: string; undone_at: string | null; can_undo: boolean }[];
}
interface Block { id: number; seq: number; kind: string; level: number | null; unit: number; para: number | null; section: string; text: string; where: string; editable: boolean; page: number | null; meta: any; n_links?: number; n_revisions?: number }
interface Evidence { quote: string; relation: string; block_id: number; file_id: number; file_name: string; where: string }
interface Answer { id: number; question: string; answer: string; evidence: Evidence[]; meta: any; model: string; created_at: string }
interface Shape { kind: string; box: number[] | null; paras?: string[]; media?: string; rows?: string[][]; name: string }
interface Slide { n: number; title: string; hidden: boolean; shapes: Shape[]; notes: string[] }
interface Change { op: string; where: string; before: string; after: string; note?: string; formatted_like?: string; picture?: string; table?: string[][]; header?: boolean }
interface Picture { id: number; precedent: string; kind: string; caption: string; src: string; insertable: boolean; in_project: boolean; caption_text: string; source_recorded: boolean }
interface Preview { sha: string; changes: Change[]; open_elsewhere: string[]; before: any; after: any; unsupported: string[]; will_do: string[] }
interface Revision { id: number; original: string; suggestion: string; reason: string; origin: "mine" | "ai"; status: string; model: string; place: string; place_now: string; current: boolean; block_id: number | null; warnings: string[]; diff: { op: string; a: string; b: string }[] }
interface Version { id: number; taken_at: string; reason: string; words: number; note: string; has_copy: boolean; is_current: boolean; size: number }
type Op = Record<string, unknown>;

const ROLE: Record<string, string> = { manuscript: "Manuscript", presentation: "Presentation", other: "Other" };
const REASON: Record<string, string> = { change: "Saved change", manual: "Kept by hand", "before-edit": "Before an edit made here", "before-restore": "Before a restore" };
const when = (t?: number | null) => (t ? new Date(t * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "unknown");
const AiTag = ({ children }: { children: ReactNode }) => <span className="label text-accent2">{children}</span>;

export default function WorkingDocs({ projectId }: { projectId: number }) {
  const { route } = useApp();
  const sub = route.parts[3];
  if (sub === "compare") return <div className="h-full overflow-auto"><Compare projectId={projectId} /></div>;
  if (sub) return <FileView key={sub} projectId={projectId} id={Number(sub)} />;
  return <div className="h-full overflow-auto"><FileList projectId={projectId} /></div>;
}

// ---------------------------------------------------------------- connected files

function FileList({ projectId }: { projectId: number }) {
  const { fail, toast, confirm, prompt } = useApp();
  const { data, error, reload } = useLoad<WdFile[]>(() => api.get(`/projects/${projectId}/working-docs`), [projectId]);
  useEffect(() => { const t = setInterval(reload, 15000); return () => clearInterval(t); }, [reload]);
  const connect = async (paths: string[]) => {
    for (const path of paths) {
      try { const f = await api.post<WdFile>(`/projects/${projectId}/working-docs`, { path }); toast(`Connected “${f.name}”. The file itself was not changed or copied.`, "ok"); } catch (e) { fail(e); }
    }
    reload();
  };
  const choose = () => api.post<{ paths: string[] }>("/wd/choose").then((r) => connect(r.paths)).catch(fail);
  const typed = async () => { const p = await prompt({ title: "Connect a file by its path", label: "Full path of a .docx or .pptx file", placeholder: "~/Documents/Manuscript.docx", confirm: "Connect" }); if (p?.trim()) connect([p.trim()]); };
  const reconnect = async (f: WdFile, path?: string) => {
    let p = path;
    if (!p) { const r = await api.post<{ paths: string[] }>("/wd/choose").catch((e) => { fail(e); return null; }); p = r?.paths[0]; }
    if (!p) return;
    try { const r = await api.patch<WdFile & { same_content: boolean }>(`/wd/files/${f.id}`, { path: p }); toast(r.same_content ? "Reconnected. It is the same file at a new place." : "Reconnected. The content differs from what was indexed, so it was read again.", "ok"); reload(); } catch (e) { fail(e); }
  };
  const disconnect = async (f: WdFile) => {
    if (!(await confirm({ title: `Disconnect “${f.name}”?`, body: "The connection, its index, suggested revisions, evidence links and the copies Research Workspace made of it are removed. The original file stays exactly where and as it is.", confirm: "Disconnect", danger: true }))) return;
    api.del(`/wd/files/${f.id}`).then(reload).catch(fail);
  };
  const m = data?.find((f) => f.role === "manuscript"), p = data?.find((f) => f.role === "presentation");
  return (
    <div className="max-w-[980px] px-6 py-5" data-wd-list>
      <div className="flex items-center justify-between min-h-9 border-b border-ink/70 mb-3 gap-3">
        <h2 className="h-serif text-[18px]">Working documents</h2>
        <div className="flex items-center gap-1.5">
          {m && p && <a className="btn" href={href(`projects/${projectId}/working/compare`)}><Icon name="compare" size={12} /> Manuscript against presentation</a>}
          <button className="btn" onClick={typed}>Type a path</button>
          <button className="btn-primary" onClick={choose}><Icon name="plus" size={12} /> Connect Word or PowerPoint file</button>
        </div>
      </div>
      {error && <ErrorNote text={error} />}
      {data && data.length === 0 && <Empty title="No working documents connected">Connect the Word manuscript and the PowerPoint presentation you are writing. You keep editing them in Word and PowerPoint; Research Workspace reads them where they are, follows saved changes, and never copies or changes them without asking.</Empty>}
      <div className="grid gap-3" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(420px, 1fr))" }}>
        {data?.map((f) => (
          <article key={f.id} className={"border rounded p-3 " + (f.status === "missing" ? "border-accent2" : "border-line")} data-wd-card={f.id}>
            <div className="flex items-start gap-3">
              <Thumb f={f} />
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-1.5 label"><span className="chip">{f.kind === "docx" ? "Word" : "PowerPoint"}</span>
                  <select className="bg-transparent label" aria-label="Role" value={f.role} onChange={(e) => api.patch(`/wd/files/${f.id}`, { role: e.target.value }).then(reload).catch(fail)}>
                    {Object.entries(ROLE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </div>
                <a className="h-serif text-[17px] leading-tight block hover:text-accent" href={href(`projects/${projectId}/working/${f.id}`)}>{f.name}</a>
                <div className="mono text-[10.5px] text-muted break-all">{f.path}</div>
              </div>
              <Menu align="right" title="File actions" className="btn-ghost" button={<Icon name="more" />} items={[
                { label: "Show in Finder", onClick: () => api.post(`/wd/files/${f.id}/reveal`).catch(fail) },
                { label: "Reconnect to a moved or renamed file…", onClick: () => reconnect(f) },
                { label: "Rename here…", onClick: async () => { const n = await prompt({ title: "Name shown in Research Workspace", label: "Name (the file itself keeps its name)", value: f.name }); if (n != null) api.patch(`/wd/files/${f.id}`, { label: n }).then(reload).catch(fail); } },
                { sep: true, label: "" }, { label: "Disconnect…", danger: true, onClick: () => disconnect(f) },
              ]} />
            </div>
            {f.status === "missing" ? (
              <div className="mt-2 text-accent2 text-[12.5px]" data-missing>
                The file is not at this place any more. It was probably moved or renamed.
                {f.candidates.map((c) => <div key={c} className="mt-1"><button className="btn" onClick={() => reconnect(f, c)}>Reconnect to “{c.split("/").pop()}”</button> <span className="text-muted">same content, same folder</span></div>)}
                {f.candidates.length === 0 && <div className="mt-1"><button className="btn" onClick={() => reconnect(f)}>Choose its new place…</button></div>}
              </div>
            ) : (
              <>
                <dl className="grid grid-cols-2 gap-x-4 gap-y-0.5 mt-2 mono text-[11px]">
                  <dt className="text-muted">Last saved</dt><dd>{when(f.mtime)}</dd>
                  <dt className="text-muted">Index</dt><dd data-index-state>{f.index_state === "ok" ? `read ${f.indexed_at?.replace("T", " ")}` : f.index_state === "error" ? <span className="text-accent2">could not be read</span> : "waiting"}</dd>
                  <dt className="text-muted">Content</dt><dd>{f.kind === "pptx" ? `${f.n_units} slides` : `${f.n_units} chapters, ${f.n_paragraphs} paragraphs`} · {f.words.toLocaleString()} words</dd>
                  <dt className="text-muted">Versions kept</dt><dd>{f.n_versions}{f.keep_versions ? " · a copy at every saved change" : " · no automatic copies"}</dd>
                </dl>
                {f.index_error && <div className="text-accent2 text-[12px] mt-1">{f.index_error}</div>}
                {f.open_elsewhere.length > 0 && <div className="text-[12px] mt-1" data-open-elsewhere><Icon name="warn" size={11} /> Open in {f.app} right now. Reading works; changes from here wait until it is closed.</div>}
                <div className="flex flex-wrap gap-1.5 mt-2.5">
                  <a className="btn-primary" href={href(`projects/${projectId}/working/${f.id}`)}>Open here</a>
                  <button className="btn" onClick={() => api.post(`/wd/files/${f.id}/open`).catch(fail)}><Icon name="ext" size={12} /> Open in {f.kind === "docx" ? "Word" : "PowerPoint"}</button>
                  <button className="btn" onClick={() => api.post<WdFile & { changed: boolean }>(`/wd/files/${f.id}/refresh`, { force: true }).then((r) => { toast(r.changed ? "The file had changed and was read again." : "Read again. No change since the last look.", "ok"); reload(); }).catch(fail)}><Icon name="refresh" size={12} /> Refresh</button>
                  {f.n_revisions > 0 && <span className="chip">{f.n_revisions} open revisions</span>}
                  {f.n_links > 0 && <span className="chip">{f.n_links} evidence links</span>}
                </div>
              </>
            )}
          </article>
        ))}
      </div>
      {data && data.length > 0 && <p className="text-muted text-[12px] mt-4 max-w-[70ch]">Saved changes are noticed automatically within about 15 seconds. Unsaved changes in Word or PowerPoint cannot be seen from here: save there first.</p>}
    </div>
  );
}

function Thumb({ f }: { f: WdFile }) {
  const [on, setOn] = useState(false);
  if (f.status !== "present") return <div className="w-[92px] h-[64px] bg-wash shrink-0" />;
  return on
    ? <img className="w-[92px] border border-line shrink-0 bg-paper" alt={"First " + (f.kind === "pptx" ? "slide" : "page")} src={`/api/wd/files/${f.id}/render?n=1&v=${f.sha256?.slice(0, 8)}`} onError={() => setOn(false)} />
    : <button className="w-[92px] h-[64px] bg-wash shrink-0 label hover:text-ink" title="Draws the first page or slide with macOS Quick Look" onClick={() => setOn(true)}>Preview</button>;
}

// ---------------------------------------------------------------- one file

type Panel = "ask" | "evidence" | "revisions" | "versions" | "edit";
const PANELS: [Panel, string][] = [["ask", "Assistant"], ["evidence", "Evidence"], ["revisions", "Revisions"], ["edit", "Edit"], ["versions", "Versions"]];

function FileView({ projectId, id }: { projectId: number; id: number }) {
  const { route, fail, toast } = useApp();
  const { data: f, error, reload: reloadFile, set: setFile } = useLoad<WdFile>(() => api.get(`/wd/files/${id}`), [id]);
  const { data: blocks, reload: reloadBlocks } = useLoad<Block[]>(() => api.get(`/wd/files/${id}/blocks`), [id, f?.sha256]);
  const { data: deck } = useLoad<{ aspect: number; slides: Slide[] } | null>(() => (f?.kind === "pptx" && f.status === "present" ? api.get(`/wd/files/${id}/slides`) : Promise.resolve(null)), [id, f?.kind, f?.sha256, f?.status]);
  const [sel, setSel] = useState<number[]>([]);
  const [unit, setUnit] = useState(1);
  const [panel, setPanelState] = useState<Panel>((route.query.panel as Panel) || "ask");
  const [preview, setPreview] = useState<Op[] | null>(null);
  const [flash, setFlash] = useState<number | null>(null);
  const reload = () => { reloadFile(); reloadBlocks(); };
  useEffect(() => { const t = setInterval(reloadFile, 15000); return () => clearInterval(t); }, [reloadFile]);
  const goto = (blockId: number) => { setFlash(blockId); setTimeout(() => document.querySelector(`[data-block="${blockId}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" }), 30); setTimeout(() => setFlash(null), 2500); };
  useEffect(() => { if (blocks && route.query.block) goto(Number(route.query.block)); /* eslint-disable-next-line */ }, [!!blocks, route.query.block]);
  if (error) return <ErrorNote text={error} />;
  if (!f) return <div className="p-6 label">Loading</div>;
  const one = sel.length === 1 ? blocks?.find((b) => b.id === sel[0]) || null : null;
  const toggle = (b: Block, add: boolean) => { setUnit(b.unit); setSel((s) => (s.includes(b.id) ? s.filter((x) => x !== b.id) : add ? [...s, b.id] : [b.id])); };
  const setPanel = (p: Panel) => setPanelState(p);
  const units = f.kind === "pptx" ? (f.outline || []).map((s: any) => s.n as number) : Array.from(new Set((blocks || []).map((b) => b.unit)));
  return (
    <div className="flex h-full min-h-0" data-wd-file={f.id}>
      <aside className="w-[220px] shrink-0 border-r border-line overflow-auto py-3 px-3" data-wd-outline>
        <a className="label hover:text-ink" href={href(`projects/${projectId}/working`)}><Icon name="chevL" size={10} /> All working documents</a>
        <div className="h-serif text-[15px] leading-tight mt-2">{f.name}</div>
        <div className="mono text-[10.5px] text-muted">{f.kind_label} · saved {when(f.mtime)}</div>
        <div className="flex gap-1 mt-2">
          <button className="btn" title={`Open the original in ${f.app}`} onClick={() => api.post(`/wd/files/${f.id}/open`).catch(fail)}><Icon name="ext" size={12} /> Open</button>
          <button className="btn" title="Read the file again now" onClick={() => api.post<WdFile & { changed: boolean }>(`/wd/files/${f.id}/refresh`, { force: true }).then((r) => { setFile(r); reloadBlocks(); toast(r.changed ? "The file had changed and was read again." : "No change since the last look.", "ok"); }).catch(fail)}><Icon name="refresh" size={12} /></button>
        </div>
        {f.status === "missing" && <div className="text-accent2 text-[12px] mt-2">The file was moved or renamed. Reconnect it from the list of working documents. What you see here is the last state that was read.</div>}
        {f.open_elsewhere.length > 0 && <div className="text-[11.5px] mt-2"><Icon name="warn" size={11} /> Open in {f.app}. Save there to see changes here.</div>}
        {f.index_error && <div className="text-accent2 text-[11.5px] mt-2">{f.index_error}</div>}
        <div className="label mt-4 mb-1">{f.kind === "pptx" ? "Slides" : "Outline"}</div>
        {f.kind === "docx" && (f.outline || []).map((h: any) => (
          <button key={h.id} className="block w-full text-left py-0.5 hover:text-accent text-[12.5px] leading-snug" style={{ paddingLeft: Math.max(0, (h.level || 1) - 1) * 10 }} onClick={() => { setUnit(h.unit); goto(h.id); }}>{h.text}</button>
        ))}
        {f.kind === "docx" && (f.outline || []).length === 0 && <div className="text-muted text-[12px]">No headings found. Headings are recognised by Word's heading styles.</div>}
        {f.kind === "pptx" && (f.outline || []).map((s: any) => (
          <button key={s.n} className={"block w-full text-left py-1 border-b border-line hover:bg-wash text-[12.5px] " + (unit === s.n ? "bg-wash" : "")} onClick={() => { setUnit(s.n); document.querySelector(`[data-slide="${s.n}"]`)?.scrollIntoView({ block: "start", behavior: "smooth" }); }}>
            <span className="mono text-muted mr-1.5">{s.n}</span>{s.title || <span className="text-muted">No title</span>}
          </button>
        ))}
        {f.kind === "docx" && <PdfLink f={f} onChange={reload} />}
      </aside>
      <main className="flex-1 min-w-0 overflow-auto px-6 py-4" data-wd-content>
        {sel.length > 0 && (
          <div className="sticky top-0 z-10 bg-paper border border-line rounded px-2 py-1.5 mb-3 flex items-center gap-1.5 flex-wrap" data-wd-selection>
            <span className="label">{sel.length === 1 ? one?.where : `${sel.length} paragraphs selected`}</span>
            <span className="flex-1" />
            <button className="btn" onClick={() => setPanel("ask")}>Ask about {sel.length === 1 ? "it" : "them"}</button>
            {one && <button className="btn" onClick={() => setPanel("evidence")}>Find evidence</button>}
            {one && <button className="btn" onClick={() => setPanel("revisions")}>Suggest revision</button>}
            {one && <button className="btn" onClick={() => setPanel("edit")}>Edit</button>}
            <button className="btn-ghost" onClick={() => setSel([])}><Icon name="x" size={12} /></button>
          </div>
        )}
        {!blocks && <div className="label">Loading</div>}
        {blocks && blocks.length === 0 && <Empty title="Nothing was read from this file yet">{f.index_error || "Press Refresh to read it again."}</Empty>}
        {blocks && f.kind === "docx" && <div className="max-w-[74ch]">{blocks.map((b) => <DocBlock key={b.id} f={f} b={b} on={sel.includes(b.id)} flash={flash === b.id} toggle={toggle} />)}</div>}
        {blocks && f.kind === "pptx" && units.map((n) => (
          <SlideCard key={n} f={f} n={n} slide={deck?.slides.find((s) => s.n === n)} aspect={deck?.aspect || 16 / 9} blocks={blocks.filter((b) => b.unit === n)} sel={sel} flash={flash} toggle={toggle} active={unit === n} setActive={() => setUnit(n)} />
        ))}
        <p className="text-muted text-[11.5px] mt-6 max-w-[70ch]">{f.kind === "docx"
          ? "This is the text of the file in reading order, not Word's page layout. Page numbers are shown only where a connected PDF export contains the paragraph on exactly one page."
          : "The drawn slides are schematic: text and pictures at their places, without theme colours, fonts or effects. “Quick Look rendering” shows how macOS draws the slide."}</p>
      </main>
      <aside className="w-[400px] shrink-0 border-l border-line flex flex-col min-h-0" data-wd-panel={panel}>
        <nav className="flex border-b border-line shrink-0 px-1">{PANELS.map(([k, l]) => <button key={k} className={"tab " + (panel === k ? "tab-on" : "")} onClick={() => setPanel(k)}>{l}</button>)}</nav>
        <div className="flex-1 overflow-auto px-3 py-3">
          {panel === "ask" && <AskPanel f={f} sel={sel} unit={unit} units={units} goto={goto} projectId={projectId} />}
          {panel === "evidence" && <EvidencePanel f={f} block={one} reloadBlocks={reloadBlocks} goto={goto} />}
          {panel === "revisions" && <RevisionsPanel f={f} block={one} goto={goto} apply={(ops) => setPreview(ops)} reloadFile={reloadFile} />}
          {panel === "edit" && <EditPanel f={f} block={one} blocks={blocks || []} unit={unit} projectId={projectId} propose={(ops) => setPreview(ops)} reload={reload} />}
          {panel === "versions" && <VersionsPanel f={f} reload={reload} />}
        </div>
      </aside>
      {preview && <EditPreview f={f} ops={preview} onClose={() => setPreview(null)} onDone={() => { setPreview(null); setSel([]); reload(); }} />}
    </div>
  );
}

function PdfLink({ f, onChange }: { f: WdFile; onChange: () => void }) {
  const { fail, prompt } = useApp();
  const set = async () => {
    const q = await prompt({ title: "Connect a PDF export for page numbers", label: "Type part of the PDF's title or file name (it must be in the library)", confirm: "Search" });
    if (!q?.trim()) return;
    const r = await api.get<{ items: { id: number; title: string | null; filename: string }[] }>("/documents", { q: q.trim(), ext: "pdf", limit: 1 }).catch((e) => { fail(e); return null; });
    if (!r?.items.length) return fail(new Error("No PDF with that name was found in the library."));
    api.patch(`/wd/files/${f.id}`, { pdf_doc_id: r.items[0].id }).then(onChange).catch(fail);
  };
  return (
    <div className="mt-5 text-[11.5px]" data-wd-pdf>
      <div className="label mb-1">Page numbers</div>
      {f.pdf ? (
        <>
          <div>From the PDF “{f.pdf.title}”: {f.pdf.matched} paragraphs found on exactly one page.</div>
          {f.pdf.older_than_file && <div className="text-accent2">The PDF is older than the Word file. Pages may have shifted; export it again.</div>}
          <button className="label hover:text-ink mt-1" onClick={() => api.patch(`/wd/files/${f.id}`, { pdf_doc_id: null }).then(onChange).catch(fail)}>Remove</button>
        </>
      ) : (
        <>
          <div className="text-muted">A Word file does not store page numbers. Export it as PDF from Word, put the PDF in a research folder, and connect it here.</div>
          <button className="label text-accent hover:text-ink mt-1" onClick={set}>Connect a PDF export</button>
        </>
      )}
    </div>
  );
}

function Marks({ b }: { b: Block }) {
  return <>{(b.n_links || 0) > 0 && <span className="chip ml-1" title="Evidence links">{b.n_links} ev.</span>}{(b.n_revisions || 0) > 0 && <span className="chip ml-1" title="Open revisions">{b.n_revisions} rev.</span>}</>;
}

function DocBlock({ f, b, on, flash, toggle }: { f: WdFile; b: Block; on: boolean; flash: boolean; toggle: (b: Block, add: boolean) => void }) {
  const cls = "relative group pl-9 pr-1 py-0.5 cursor-pointer rounded-sm " + (on ? "bg-wash ring-1 ring-accent " : "hover:bg-wash ") + (flash ? "outline outline-2 outline-accent2 " : "");
  const num = <span className="absolute left-0 top-1 w-7 text-right mono text-[10px] text-muted select-none">{b.kind === "heading" ? "" : b.kind === "footnote" ? "fn " + (b.para ?? "") : b.para ?? ""}</span>;
  const click = (e: React.MouseEvent) => toggle(b, e.metaKey || e.shiftKey || e.ctrlKey);
  if (b.kind === "image") return <div className={cls} data-block={b.id} onClick={click}>{num}{b.meta.media && <img className="max-h-[220px] border border-line bg-paper" alt={b.text} src={`/api/wd/files/${f.id}/media?name=${encodeURIComponent(b.meta.media)}`} onError={(e) => ((e.target as HTMLImageElement).style.display = "none")} />}<div className="label">Picture · {b.text}</div></div>;
  if (b.kind === "table") return <div className={cls} data-block={b.id} onClick={click}>{num}<table className="text-[12.5px] my-1 border-t border-b border-line"><tbody>{b.text.split("\n").map((r, i) => <tr key={i} className="border-b border-line">{r.split(" | ").map((c, j) => <td key={j} className="px-2 py-0.5 align-top">{c}</td>)}</tr>)}</tbody></table></div>;
  if (b.kind === "heading") return <div className={cls + " mt-4"} data-block={b.id} onClick={click}>{num}<div className="h-serif" style={{ fontSize: [26, 21, 17.5, 15.5][Math.min(3, b.level ?? 1)] }}>{b.text}<Marks b={b} /></div></div>;
  return (
    <div className={cls} data-block={b.id} data-kind={b.kind} onClick={click} title={b.where}>{num}
      <div className={"font-serif leading-relaxed " + (b.kind === "caption" ? "text-[12.5px] italic text-muted" : b.kind === "footnote" || b.kind === "reference" ? "text-[12.5px]" : "text-[14.5px]")}>{b.text}<Marks b={b} />
        {b.page && <span className="mono text-[10px] text-muted ml-1.5">PDF export p. {b.page}</span>}
        {(b.meta.cites || []).map((c: any, i: number) => <span key={i} className="chip ml-1" title={`Citation stored by Zotero in the file: ${c.title}`}>{c.authors.split(";")[0]} {c.year}</span>)}
      </div>
    </div>
  );
}

function SlideCard({ f, n, slide, aspect, blocks, sel, flash, toggle, active, setActive }: { f: WdFile; n: number; slide?: Slide; aspect: number; blocks: Block[]; sel: number[]; flash: number | null; toggle: (b: Block, add: boolean) => void; active: boolean; setActive: () => void }) {
  const [real, setReal] = useState(false);
  const W = 380;
  return (
    <section className={"flex gap-4 py-4 border-b border-line " + (active ? "" : "")} data-slide={n} onMouseDown={setActive}>
      <div className="shrink-0" style={{ width: W }}>
        {real ? <img className="w-full border border-line" alt={`Slide ${n}, drawn by Quick Look`} src={`/api/wd/files/${f.id}/render?n=${n}&v=${f.sha256?.slice(0, 8)}`} onError={() => setReal(false)} data-slide-render />
          : (
            <div className="relative border border-line bg-paper overflow-hidden" style={{ width: W, height: W / aspect }} data-slide-schematic>
              {slide?.shapes.map((s, i) => {
                const box = s.box || [0.06, 0.1 + i * 0.2, 0.88, 0.18];
                const st = { left: box[0] * 100 + "%", top: box[1] * 100 + "%", width: box[2] * 100 + "%", height: box[3] * 100 + "%" };
                if (s.kind === "pic") return <img key={i} className="absolute object-cover bg-wash" style={st} alt={s.name} src={`/api/wd/files/${f.id}/media?name=${encodeURIComponent(s.media || "")}`} onError={(e) => ((e.target as HTMLImageElement).style.opacity = "0.15")} />;
                if (s.kind === "table") return <div key={i} className="absolute overflow-hidden text-[6.5px] leading-tight border border-line" style={st}>{s.rows?.map((r, j) => <div key={j} className="flex border-b border-line">{r.map((c, k) => <span key={k} className="flex-1 px-0.5 truncate">{c}</span>)}</div>)}</div>;
                return <div key={i} className={"absolute overflow-hidden leading-tight " + (s.kind === "title" ? "h-serif text-[15px] flex items-center" : "text-[8.5px]")} style={st}><div>{s.paras?.filter((t) => t.trim()).map((t, j) => <div key={j} className={s.kind === "title" ? "" : "mb-0.5"}>{s.kind === "title" ? t : "• " + t}</div>)}</div></div>;
              })}
              {slide?.hidden && <span className="absolute right-1 top-1 chip bg-paper">hidden slide</span>}
            </div>
          )}
        <div className="flex items-center justify-between mt-1"><span className="label">Slide {n}{real ? " · Quick Look rendering" : " · schematic"}</span>
          <button className="label hover:text-ink" onClick={() => setReal(!real)}>{real ? "Show schematic" : "Quick Look rendering"}</button></div>
      </div>
      <div className="flex-1 min-w-0">
        {blocks.filter((b) => b.kind !== "image").map((b) => {
          const on = sel.includes(b.id);
          return (
            <div key={b.id} data-block={b.id} data-kind={b.kind} title={b.where} onClick={(e) => toggle(b, e.metaKey || e.shiftKey || e.ctrlKey)}
              className={"px-1.5 py-0.5 cursor-pointer rounded-sm " + (on ? "bg-wash ring-1 ring-accent " : "hover:bg-wash ") + (flash === b.id ? "outline outline-2 outline-accent2 " : "") + (b.kind === "title" ? "h-serif text-[17px]" : b.kind === "notes" ? "text-[12.5px] text-muted" : "text-[13.5px]")}>
              {b.kind === "notes" && <span className="label mr-1.5">Notes</span>}{b.kind === "table" ? <span className="mono text-[11px] whitespace-pre-wrap">{b.text}</span> : b.text}<Marks b={b} />
            </div>
          );
        })}
        {blocks.filter((b) => b.kind === "image").map((b) => <div key={b.id} className="label px-1.5">Picture · {b.text}</div>)}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- assistant: questions with exact places

function EvidenceList({ items, goto, fileId, projectId }: { items: Evidence[]; goto?: (id: number) => void; fileId?: number; projectId?: number }) {
  return <>{items.map((e, i) => (
    <div key={i} className="mb-3 pl-2.5 border-l-2 border-accent" data-wd-evidence={i}>
      <blockquote className="font-serif text-[13.5px] leading-snug">“{e.quote}”</blockquote>
      <div className="mono text-[10.5px] mt-1"><span className="text-ink">{e.where}</span>{e.file_id !== fileId && <span className="text-muted"> · {e.file_name}</span>}</div>
      {e.relation && <div className="text-[12px] mt-1"><AiTag>AI on the link</AiTag> {e.relation}</div>}
      {e.file_id === fileId && goto ? <button className="label text-accent hover:text-ink mt-1" onClick={() => goto(e.block_id)}><Icon name="eye" size={11} /> Show in the document</button>
        : projectId ? <a className="label text-accent hover:text-ink mt-1 inline-flex items-center gap-1 whitespace-nowrap" href={href(`projects/${projectId}/working/${e.file_id}`, { block: e.block_id })}><Icon name="eye" size={11} /> Open at this place</a> : null}
    </div>
  ))}</>;
}

function AnswerView({ a, goto, fileId, projectId }: { a: Answer; goto?: (id: number) => void; fileId?: number; projectId?: number }) {
  const dropped = a.meta.dropped || [];
  return (
    <div className="mb-5 pb-4 border-b border-line" data-wd-answer={a.id}>
      <div className="font-serif italic text-[13px] text-muted mb-1">{a.question}</div>
      <div className="label mb-1"><AiTag>AI answer, not verified</AiTag> · {a.model} · about {a.meta.scope}</div>
      {a.meta.sufficient === false && <div className="border border-accent2 text-accent2 px-2 py-1.5 mb-2 text-[12.5px]" data-insufficient>The chosen text does not contain enough to answer this.</div>}
      <div className="font-serif text-[14.5px] leading-relaxed whitespace-pre-wrap">{a.answer}</div>
      {a.evidence.length > 0 && <div className="label mt-3 mb-1">Your own words · checked word for word against the file</div>}
      <EvidenceList items={a.evidence} goto={goto} fileId={fileId} projectId={projectId} />
      {a.meta.sufficient !== false && a.evidence.length === 0 && <div className="text-accent2 text-[12px] mt-2">No quotation could be verified in the file, so this answer has no confirmed place. Treat it with caution.</div>}
      {dropped.length > 0 && <div className="text-accent2 text-[12px] mt-1" data-dropped>{dropped.length} quotation{dropped.length === 1 ? "" : "s"} offered by the model {dropped.length === 1 ? "was" : "were"} removed: not found word for word in the file.</div>}
      {a.meta.interpretation && <div className="mt-2 p-2 bg-wash text-[12.5px]"><div className="label text-accent2 mb-0.5">AI interpretation · not your words</div>{a.meta.interpretation}</div>}
      {a.meta.warning && <div className="text-muted text-[11.5px] mt-1">{a.meta.warning}</div>}
    </div>
  );
}

function AskPanel({ f, sel, unit, units, goto, projectId }: { f: WdFile; sel: number[]; unit: number; units: number[]; goto: (id: number) => void; projectId: number }) {
  const ai = useAi();
  const { fail } = useApp();
  const word = f.kind === "pptx" ? "slide" : "chapter";
  const [kind, setKind] = useState("file");
  const [range, setRange] = useState<[string, string]>(["1", String(units[units.length - 1] || 1)]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const { data: answers, set } = useLoad<Answer[]>(() => api.get("/wd/answers", { file_id: f.id, kind: "ask" }), [f.id]);
  const [hits, setHits] = useState<(Block & { snippet: string; file_name: string })[] | null>(null);
  useEffect(() => { if (sel.length) setKind("blocks"); else if (kind === "blocks") setKind("file"); /* eslint-disable-next-line */ }, [sel.length]);
  const ask = async () => {
    const scope: Op = kind === "unit" ? { kind, unit } : kind === "range" ? { kind, from: Number(range[0]) || 1, to: Number(range[1]) || 1 } : kind === "blocks" ? { kind, block_ids: sel } : { kind };
    setBusy(true); setHits(null);
    try { const a = await api.post<Answer>("/wd/ask", { file_id: kind === "project" ? undefined : f.id, project_id: projectId, scope, question: text.trim() }); set([a, ...(answers || [])]); setText(""); } catch (e) { fail(e); }
    setBusy(false);
  };
  const find = () => api.get("/wd/search", { file: f.id, q: text.trim() }).then(setHits).catch(fail);
  return (
    <div data-wd-ask>
      <SectionHead title="Ask about this file" />
      <select className="input mb-1.5" aria-label="What the question is about" value={kind} onChange={(e) => setKind(e.target.value)}>
        <option value="file">The whole {f.kind === "pptx" ? "deck" : "manuscript"}</option>
        <option value="unit">Current {word} ({unit || "before the first heading"})</option>
        <option value="range">A range of {word}s</option>
        <option value="blocks" disabled={!sel.length}>Selected paragraphs ({sel.length})</option>
        <option value="project">All connected documents of this project</option>
      </select>
      {kind === "range" && <div className="flex items-center gap-1.5 mb-1.5 text-[12px]">from <input className="input w-14" aria-label="From" value={range[0]} onChange={(e) => setRange([e.target.value, range[1]])} /> to <input className="input w-14" aria-label="To" value={range[1]} onChange={(e) => setRange([range[0], e.target.value])} /></div>}
      <textarea className="input min-h-[60px] text-[13px]" aria-label="Question" placeholder={ai ? "Ask a question, or type words to find" : "Type words to find in the text"} value={text} onChange={(e) => setText(e.target.value)} />
      <div className="flex gap-1.5 mt-1.5 mb-3">
        <button className="btn-primary" disabled={!ai || !text.trim() || busy} onClick={ask}>{busy ? "Reading…" : "Ask"}</button>
        <button className="btn" disabled={!text.trim()} title="Word search in this file. Nothing is generated." onClick={find}>Find in the text</button>
      </div>
      {!ai && <p className="text-muted text-[12px] mb-3">Questions need the optional AI (Settings, AI). It is switched off, so only the word search works. Structure, versions, comparison counts and evidence search work without it.</p>}
      {hits && <div className="mb-4" data-wd-hits><div className="label mb-1">{hits.length} place{hits.length === 1 ? "" : "s"} found by word search</div>{hits.map((h) => <button key={h.id} className="block w-full text-left py-1.5 border-t border-line hover:bg-wash" onClick={() => goto(h.id)}><div className="mono text-[10.5px]">{h.where}</div><div className="text-[12.5px]">{h.snippet.replace(/\[\[|\]\]/g, "")}</div></button>)}</div>}
      {answers?.map((a) => <AnswerView key={a.id} a={a} goto={goto} fileId={f.id} projectId={projectId} />)}
    </div>
  );
}

// ---------------------------------------------------------------- research evidence for one paragraph

function EvidencePanel({ f, block, reloadBlocks, goto }: { f: WdFile; block: Block | null; reloadBlocks: () => void; goto: (id: number) => void }) {
  const ai = useAi();
  const { fail, toast } = useApp();
  const [r, setR] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const { data: all, reload } = useLoad<any[]>(() => api.get(`/wd/files/${f.id}/links`), [f.id]);
  useEffect(() => { setR(null); }, [block?.id]);
  const run = async (withAi: boolean) => { if (!block) return; setBusy(true); try { setR(await api.post("/wd/evidence", { block_id: block.id, ai: withAi })); } catch (e) { fail(e); } setBusy(false); };
  const attach = (body: Op) => api.post("/wd/links", { block_id: block!.id, ...body }).then(() => { toast("Attached to this paragraph.", "ok"); reload(); reloadBlocks(); run(false); }).catch(fail);
  const read = (doc: number, page: number, quote?: string) => href("read/" + doc, { page: page + 1, mark: quote ? quote.slice(0, 200) : undefined });
  const Link = ({ l }: { l: any }) => (
    <div className="py-1.5 border-t border-line text-[12.5px]" data-wd-link={l.id}>
      <div className="label">{l.target_kind}{l.origin === "ai" ? " · suggested by AI, accepted by you" : ""}{!l.current && <span className="text-accent2"> · the paragraph was reworded or removed since</span>}</div>
      {l.quote && <div className="font-serif">“{l.quote}”</div>}
      <div className="mono text-[10.5px] text-muted">{l.label} {l.doc_title || l.doc_filename || ""}{l.page_index != null ? ` · page ${l.page_index + 1} of the file` : ""}</div>
      <div className="flex gap-3">{l.doc_id && <a className="label text-accent hover:text-ink" href={read(l.doc_id, l.page_index || 0, l.quote)}>Open source</a>}
        {l.block_id && <button className="label hover:text-ink" onClick={() => goto(l.block_id)}>Show paragraph</button>}
        <button className="label hover:text-ink" onClick={() => api.del("/wd/links/" + l.id).then(() => { reload(); reloadBlocks(); if (r) run(false); }).catch(fail)}>Remove</button></div>
    </div>
  );
  if (!block) return (
    <div data-wd-evidence-panel>
      <SectionHead title="Research evidence" />
      <p className="text-muted text-[12.5px] mb-3">Click one paragraph or slide text. Research Workspace then searches your library, saved quotations, notes, precedents, coded interview passages and graph concepts for material that fits it.</p>
      {all && all.length > 0 && <><div className="label">All evidence attached in this file ({all.length})</div>{all.map((l) => <div key={l.id}><div className="mono text-[10.5px] mt-2">{l.place_now || l.place}</div><Link l={l} /></div>)}</>}
    </div>
  );
  const sect = (title: string, n: number, body: ReactNode) => n > 0 && <div className="mb-3"><div className="label border-b border-line pb-0.5 mb-1">{title} · {n}</div>{body}</div>;
  return (
    <div data-wd-evidence-panel>
      <SectionHead title="Research evidence" />
      <div className="mono text-[10.5px]">{block.where}</div>
      <div className="font-serif text-[13px] line-clamp-3 mb-2">{block.text}</div>
      <div className="flex gap-1.5 mb-3">
        <button className="btn-primary" disabled={busy} onClick={() => run(false)}>{busy ? "Searching…" : "Search my research"}</button>
        {ai && <button className="btn" disabled={busy} title="The model picks supporting sentences out of the found passages. Each one is checked word for word against the source page." onClick={() => run(true)}>Search and let AI pick passages</button>}
      </div>
      {r && r.links.length > 0 && <div className="mb-3"><div className="label">Attached to this paragraph</div>{r.links.map((l: any) => <Link key={l.id} l={l} />)}</div>}
      {r?.ai && (
        <div className="mb-4 p-2 bg-wash" data-wd-ai-evidence>
          <div className="label"><AiTag>AI reading, not verified</AiTag> · {r.ai.model}</div>
          <div className="text-[12.5px] mb-2">{r.ai.answer}</div>
          {r.ai.evidence.map((e: any, i: number) => (
            <div key={i} className="mb-2 pl-2 border-l-2 border-accent">
              <div className="font-serif text-[13px]">“{e.quote}”</div>
              <div className="mono text-[10.5px]">{e.cite ? e.cite + ". " : ""}{e.title} · {e.place} · wording checked against that page</div>
              {e.relation && <div className="text-[12px]"><AiTag>AI on the link</AiTag> {e.relation}</div>}
              <div className="flex gap-3"><a className="label text-accent hover:text-ink" href={read(e.doc_id, e.page_index, e.quote)}>Open at the passage</a>
                <button className="label hover:text-ink" onClick={() => attach({ target_kind: "passage", doc_id: e.doc_id, page_index: e.page_index, quote: e.quote, label: e.cite || e.title, origin: "ai" })}>Attach</button></div>
            </div>
          ))}
          {r.ai.dropped.length > 0 && <div className="text-accent2 text-[12px]">{r.ai.dropped.length} quotation(s) offered by the model were removed: not found word for word in the source.</div>}
        </div>
      )}
      {r && <>
        {sect("Saved quotations", r.quotations.length, r.quotations.map((a: any) => <div key={a.id} className="py-1 text-[12.5px]"><div className="font-serif">“{a.text}”</div><div className="mono text-[10.5px] text-muted">{a.cite} · {a.page_ref}</div><div className="flex gap-3"><a className="label text-accent hover:text-ink" href={href("read/" + a.doc_id, { page: a.page_index + 1, ann: a.id })}>Open</a><button className="label hover:text-ink" onClick={() => attach({ target_kind: "quotation", target_id: a.id })}>Attach</button></div></div>))}
        {sect("Passages in the library", r.passages.length, r.passages.map((s: any) => <div key={s.n} className="py-1 text-[12.5px]"><div className="mono text-[10.5px]">{s.cite ? s.cite + ". " : ""}{s.title} · {s.place} · found by {s.found_by}</div><div className="line-clamp-3">{s.text}</div><div className="flex gap-3"><a className="label text-accent hover:text-ink" href={read(s.doc_id, s.page_index, s.text.slice(0, 160))}>Open at the passage</a><button className="label hover:text-ink" onClick={() => attach({ target_kind: "passage", doc_id: s.doc_id, page_index: s.page_index, label: s.cite || s.title })}>Attach the page</button></div></div>))}
        {sect("Notes", r.notes.length, r.notes.map((n: any) => <div key={n.id} className="py-1 text-[12.5px]"><a className="hover:text-accent" href={href("notes/" + n.id)}>{n.title || "Untitled note"}</a>{n.kind === "ai" && <AiTag> AI-generated</AiTag>}<div className="text-muted line-clamp-2">{n.excerpt}</div><button className="label hover:text-ink" onClick={() => attach({ target_kind: "note", target_id: n.id, label: n.title })}>Attach</button></div>))}
        {sect("Precedents", r.precedents.length, r.precedents.map((p: any) => <div key={p.id} className="py-1 text-[12.5px]"><a className="hover:text-accent" href={href("precedents/" + p.id)}>{p.name}</a> <span className="text-muted">{[p.architect, p.year].filter(Boolean).join(", ")} · {p.named ? "named in the paragraph" : `${p.shared_terms} shared terms`}</span> <button className="label hover:text-ink" onClick={() => attach({ target_kind: "precedent", target_id: p.id, label: p.name })}>Attach</button></div>))}
        {sect("Coded interview passages (anonymous)", r.interviews.length, r.interviews.map((s: any) => <div key={s.id} className="py-1 text-[12.5px]"><div className="font-serif">“{s.text}”</div><div className="mono text-[10.5px] text-muted">{s.code || "participant"}{s.theme ? " · " + s.theme : ""} · consent: {s.consent || "not recorded"}</div><div className="flex gap-3"><a className="label text-accent hover:text-ink" href={href("interviews/" + s.interview_id)}>Open interview</a><button className="label hover:text-ink" onClick={() => attach({ target_kind: "interview", target_id: s.id, quote: s.text, label: s.code || "participant" })}>Attach</button></div></div>))}
        {sect("Concepts in the knowledge graph", r.concepts.length, r.concepts.map((k: any) => <div key={k.id} className="py-1 text-[12.5px]"><a className="hover:text-accent" href={href("graph")}>{k.label}</a> <span className="text-muted">{k.kind}</span> <button className="label hover:text-ink" onClick={() => attach({ target_kind: "concept", target_id: k.id, label: k.label })}>Attach</button></div>))}
        {r.passages.length + r.quotations.length + r.notes.length + r.precedents.length + r.interviews.length + r.concepts.length === 0 && <p className="text-muted text-[12.5px]">Nothing in your research database shares enough words with this paragraph. That is a search result, not a judgement about the paragraph.</p>}
        {r.warning && <div className="text-muted text-[11.5px]">{r.warning}</div>}
        <p className="text-muted text-[11.5px] mt-2">Found by shared words{ai ? " and, where the semantic index exists, by meaning" : ""}. A hit shows related material; whether it supports the statement is your reading.</p>
      </>}
    </div>
  );
}

// ---------------------------------------------------------------- suggested revisions, kept apart from the file

function RevisionsPanel({ f, block, goto, apply, reloadFile }: { f: WdFile; block: Block | null; goto: (id: number) => void; apply: (ops: Op[]) => void; reloadFile: () => void }) {
  const ai = useAi();
  const { fail, toast } = useApp();
  const { data, reload } = useLoad<Revision[]>(() => api.get(`/wd/files/${f.id}/revisions`), [f.id, f.sha256]);
  const [text, setText] = useState("");
  const [inst, setInst] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { setText(block?.text || ""); }, [block?.id]);
  const done = () => { reload(); reloadFile(); };
  const save = () => api.post("/wd/revisions", { block_id: block!.id, suggestion: text }).then(done).catch(fail);
  const suggest = async () => { setBusy(true); try { await api.post("/wd/revisions/suggest", { block_id: block!.id, instruction: inst || undefined }); done(); } catch (e) { fail(e); } setBusy(false); };
  const patch = (r: Revision, body: Op) => api.patch(`/wd/revisions/${r.id}`, body).then(done).catch(fail);
  return (
    <div data-wd-revisions>
      <SectionHead title="Suggested revisions" right={<Menu align="right" title="Export approved revisions" button={<Icon name="download" size={12} />} items={[
        { label: "Approved revisions as Word file", onClick: () => download(`/api/wd/files/${f.id}/revisions/export?format=docx&status=approved`) },
        { label: "Approved revisions as Markdown", onClick: () => download(`/api/wd/files/${f.id}/revisions/export?status=approved`) },
      ]} />} />
      <p className="text-muted text-[12px] mb-2">Revisions are kept here, apart from the file. Nothing is written into the original unless you press “Apply to the file”, check the preview and approve it.</p>
      {block && block.kind !== "table" && block.kind !== "image" ? (
        <div className="mb-4 pb-3 border-b border-line">
          <div className="mono text-[10.5px] mb-1">{block.where}</div>
          <textarea className="input min-h-[90px] text-[13px] font-serif" aria-label="Your revision" value={text} onChange={(e) => setText(e.target.value)} />
          <div className="flex gap-1.5 mt-1.5"><button className="btn" disabled={!text.trim() || text.trim() === block.text} onClick={save}>Keep my wording as a revision</button></div>
          {ai && <div className="mt-2"><input className="input" aria-label="Instruction for the AI" placeholder="What should the AI do? For example: make it tighter" value={inst} onChange={(e) => setInst(e.target.value)} />
            <button className="btn mt-1.5" disabled={busy} onClick={suggest}>{busy ? "Writing…" : "Ask AI for a revision"}</button></div>}
        </div>
      ) : <p className="text-muted text-[12.5px] mb-3">Click one paragraph to write a revision for it{ai ? " or to ask the AI for one" : ""}.</p>}
      {data?.length === 0 && <div className="text-muted text-[12.5px]">No revisions yet.</div>}
      {data?.map((r) => (
        <div key={r.id} className="mb-3 pb-3 border-b border-line" data-wd-revision={r.id} data-status={r.status}>
          <div className="label flex gap-1.5 flex-wrap">{r.origin === "ai" ? <AiTag>AI-generated, not verified · {r.model}</AiTag> : <span>Written by me</span>}<span className="chip">{r.status}</span></div>
          <div className="mono text-[10.5px]">{r.place_now || r.place}{!r.current && r.status !== "applied" && <span className="text-accent2"> · this paragraph was reworded or removed since</span>}</div>
          <div className="font-serif text-[13px] leading-relaxed mt-1">{r.diff.map((d, i) => d.op === "equal" ? <span key={i}>{d.a}</span> : <span key={i}>{d.a && <del className="text-accent2">{d.a}</del>}{d.b && <ins className="no-underline bg-wash font-semibold">{d.b}</ins>}</span>)}</div>
          {r.reason && <div className="text-[12px] text-muted mt-1">{r.reason}</div>}
          {r.warnings.map((w) => <div key={w} className="text-accent2 text-[12px]" data-wd-warning><Icon name="warn" size={11} /> {w}</div>)}
          <div className="flex gap-3 mt-1 flex-wrap">
            {r.status === "pending" && <button className="label text-accent hover:text-ink" onClick={() => patch(r, { status: "approved" })}>Approve</button>}
            {r.status !== "rejected" && r.status !== "applied" && <button className="label hover:text-ink" onClick={() => patch(r, { status: "rejected" })}>Reject</button>}
            {r.status === "approved" && r.block_id && <button className="label text-accent hover:text-ink" onClick={() => apply([{ op: "replace", block_id: r.block_id, text: r.suggestion, revision_id: r.id }])}>Apply to the file…</button>}
            <button className="label hover:text-ink" onClick={() => copyText(r.suggestion).then(() => toast("Copied.", "ok"))}>Copy</button>
            {r.block_id && <button className="label hover:text-ink" onClick={() => goto(r.block_id!)}>Show paragraph</button>}
            <button className="label hover:text-ink" onClick={() => api.del(`/wd/revisions/${r.id}`).then(done).catch(fail)}>Delete</button>
          </div>
        </div>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------- direct editing: always through a preview

function EditPanel({ f, block, blocks, unit, projectId, propose, reload }: { f: WdFile; block: Block | null; blocks: Block[]; unit: number; projectId: number; propose: (ops: Op[]) => void; reload: () => void }) {
  const [text, setText] = useState("");
  const [ins, setIns] = useState("");
  const [like, setLike] = useState("");
  const [to, setTo] = useState("");
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [quote, setQuote] = useState("");
  const { data: quotes } = useLoad<Annotation[]>(() => api.get("/annotations", { kind: "quote,highlight", project: projectId, limit: 200 }), [projectId]);
  useEffect(() => { setText(block?.text || ""); }, [block?.id]);
  const headings = blocks.filter((b) => b.kind === "heading" && b.editable);
  const q = quote ? Number(quote) : null;
  const qPick = <select className="input" aria-label="Saved quotation" value={quote} onChange={(e) => setQuote(e.target.value)}><option value="">Choose a saved quotation of this project</option>{quotes?.filter((a) => a.text).map((a) => <option key={a.id} value={a.id}>{a.text.slice(0, 70)}</option>)}</select>;
  return (
    <div data-wd-edit>
      <SectionHead title={`Change the ${f.kind === "docx" ? "Word" : "PowerPoint"} file`} />
      <p className="text-muted text-[12px] mb-3">Every change is shown first. It is saved only after you approve it, a copy of the file as it is now is kept first, and it can be undone. Close the file in {f.app} before saving from here.</p>
      {block?.editable ? (
        <div className="mb-4 pb-3 border-b border-line">
          <div className="label mb-1">Change the wording</div>
          <div className="mono text-[10.5px] mb-1">{block.where}</div>
          <textarea className="input min-h-[90px] text-[13px] font-serif" aria-label="New wording" value={text} onChange={(e) => setText(e.target.value)} />
          <button className="btn-primary mt-1.5" disabled={!text.trim() || text.trim() === block.text} onClick={() => propose([{ op: "replace", block_id: block.id, text }])}>Preview this change</button>
        </div>
      ) : <p className="text-muted text-[12.5px] mb-3">{block ? "This kind of content (table, picture or footnote) cannot be changed here. Edit it in " + f.app + "." : "Click one paragraph to change its wording" + (f.kind === "docx" ? " or to insert text after it." : ".")}</p>}
      {f.kind === "docx" && block?.editable && (
        <>
          <div className="mb-4 pb-3 border-b border-line">
            <div className="label mb-1">Insert after this paragraph</div>
            <textarea className="input min-h-[60px] text-[13px] font-serif" aria-label="Text to insert" placeholder="A new paragraph or a section heading. One paragraph per line." value={ins} onChange={(e) => setIns(e.target.value)} />
            <select className="input mt-1.5" aria-label="Format like" value={like} onChange={(e) => setLike(e.target.value)}>
              <option value="">Formatted like the paragraph before it</option>
              {headings.map((h) => <option key={h.id} value={h.id}>As a heading like “{h.text.slice(0, 40)}” (level {h.level})</option>)}
            </select>
            <button className="btn-primary mt-1.5" disabled={!ins.trim()} onClick={() => propose([{ op: "insert_after", block_id: block.id, text: ins, like_block_id: like ? Number(like) : undefined }])}>Preview the insertion</button>
          </div>
          <div className="mb-4 pb-3 border-b border-line">
            <div className="label mb-1">Insert a saved quotation with its reference</div>
            {qPick}
            <div className="text-muted text-[11.5px] mt-1">The wording is the saved quotation, the reference comes from the library record. A printed page number is used only if you verified it.</div>
            <button className="btn-primary mt-1.5" disabled={!q} onClick={() => propose([{ op: "insert_quote", block_id: block.id, annotation_id: q }])}>Preview the insertion</button>
          </div>
          <Inserts f={f} projectId={projectId} place={"after this paragraph"} propose={propose} target={{ block_id: block.id }} />
        </>
      )}
      {f.kind === "pptx" && (
        <>
          <div className="mb-4 pb-3 border-b border-line" data-wd-slide-ops>
            <div className="label mb-1">Slide {unit}</div>
            <div className="flex gap-1.5 flex-wrap items-center">
              <button className="btn" onClick={() => propose([{ op: "slide_duplicate", n: unit }])}>Duplicate</button>
              <button className="btn-danger" onClick={() => propose([{ op: "slide_delete", n: unit }])}>Delete…</button>
              <input className="input w-16" aria-label="New position" placeholder="to no." value={to} onChange={(e) => setTo(e.target.value)} />
              <button className="btn" disabled={!Number(to) || Number(to) === unit} onClick={() => propose([{ op: "slide_move", n: unit, to: Number(to) }])}>Move</button>
            </div>
          </div>
          <div className="mb-4 pb-3 border-b border-line">
            <div className="label mb-1">New slide after slide {unit}, with the layout of slide {unit}</div>
            <input className="input" aria-label="Slide title" placeholder="Title" value={title} onChange={(e) => setTitle(e.target.value)} />
            <textarea className="input min-h-[70px] text-[13px] mt-1.5" aria-label="Slide text" placeholder="One point per line" value={body} onChange={(e) => setBody(e.target.value)} />
            <div className="mt-1.5">{qPick}</div>
            <button className="btn-primary mt-1.5" disabled={!title.trim() && !body.trim() && !q} onClick={() => propose([{ op: "new_slide", like: unit, after: unit, title, body: body.split("\n").filter((x) => x.trim()), annotation_id: q || undefined }])}>Preview the new slide</button>
          </div>
          <Inserts f={f} projectId={projectId} place={`on slide ${unit}`} propose={propose} target={{ n: unit }} />
        </>
      )}
      {(f.edits || []).length > 0 && <Undo f={f} reload={reload} />}
    </div>
  );
}

// A picture from the precedent archive, or a typed table. Both go through the same preview and approval.
function Inserts({ f, projectId, place, target, propose }: { f: WdFile; projectId: number; place: string; target: Op; propose: (ops: Op[]) => void }) {
  const { data: pics } = useLoad<Picture[]>(() => api.get("/wd/pictures", { project: projectId }), [projectId]);
  const [pic, setPic] = useState("");
  const [cap, setCap] = useState("");
  const [side, setSide] = useState("right");
  const [table, setTable] = useState("");
  const [head, setHead] = useState(true);
  const [tcap, setTcap] = useState("");
  const word = f.kind === "docx";
  const chosen = pics?.find((x) => String(x.id) === pic);
  const rows = table.split("\n").map((l) => l.split(/\t|\|/).map((c) => c.trim())).filter((r) => r.some((c) => c));
  const choose = (v: string) => { setPic(v); setCap(pics?.find((x) => String(x.id) === v)?.caption_text || ""); };
  return (
    <>
      <div className="mb-4 pb-3 border-b border-line" data-wd-insert-picture>
        <div className="label mb-1">Insert a picture {place}</div>
        {pics && pics.length === 0 && <div className="text-muted text-[12px]">There are no pictures in the precedent archive yet. Add them under Architectural Precedents.</div>}
        {pics && pics.length > 0 && <>
          <select className="input" aria-label="Picture from the precedent archive" value={pic} onChange={(e) => choose(e.target.value)}>
            <option value="">Choose a picture from the precedent archive</option>
            {pics.map((x) => <option key={x.id} value={x.id} disabled={!x.insertable}>{x.precedent}: {x.kind}{x.caption ? ", " + x.caption.slice(0, 40) : ""}{x.in_project ? "" : " (other project)"}{x.insertable ? "" : " (format cannot be inserted)"}</option>)}
          </select>
          {chosen && <div className="flex gap-2 mt-1.5">
            <img src={chosen.src} alt="" className="w-24 h-20 object-contain border border-line bg-paper shrink-0" />
            <div className="flex-1 min-w-0">
              <textarea className="input min-h-[62px] text-[12.5px]" aria-label="Caption" placeholder="Caption (leave empty for none)" value={cap} onChange={(e) => setCap(e.target.value)} />
              {!chosen.source_recorded && <div className="text-accent2 text-[11.5px]">No source is recorded for this picture. Add it to the precedent, or type it into the caption.</div>}
            </div>
          </div>}
          {!word && <select className="input mt-1.5" aria-label="Place on the slide" value={side} onChange={(e) => setSide(e.target.value)}><option value="right">Right half of the slide</option><option value="left">Left half of the slide</option><option value="centre">Centre, large</option></select>}
          <div className="text-muted text-[11.5px] mt-1">The caption is made from what the archive records and you can change it. PNG, JPEG and GIF only. {word ? "The picture is at most as wide as the text." : "The picture is fitted without distortion; it does not move what is already on the slide."}</div>
          <button className="btn-primary mt-1.5" disabled={!chosen} onClick={() => propose([{ op: word ? "insert_picture" : "slide_picture", ...target, image_id: chosen!.id, caption: cap, place: word ? undefined : side }])}>Preview the picture</button>
        </>}
      </div>
      <div className="mb-4 pb-3 border-b border-line" data-wd-insert-table>
        <div className="label mb-1">Insert a table {place}</div>
        <textarea className="input min-h-[80px] text-[12.5px] mono" aria-label="Table content" placeholder={"One row per line, cells divided by | or a tab\nMeasure | Effect\nShading | 2 K"} value={table} onChange={(e) => setTable(e.target.value)} />
        <label className="flex items-center gap-2 mt-1.5 text-[12.5px]"><input type="checkbox" checked={head} onChange={(e) => setHead(e.target.checked)} /> The first row is the header</label>
        {word && <input className="input mt-1.5" aria-label="Table caption" placeholder="Caption (optional, typed by you)" value={tcap} onChange={(e) => setTcap(e.target.value)} />}
        {rows.length > 0 && <div className="mono text-[10.5px] text-muted mt-1">{rows.length} row{rows.length === 1 ? "" : "s"}, {Math.max(...rows.map((r) => r.length))} column{Math.max(...rows.map((r) => r.length)) === 1 ? "" : "s"}. Cells copied from Excel or Numbers arrive divided by tabs.</div>}
        <button className="btn-primary mt-1.5" disabled={!rows.length} onClick={() => propose([{ op: word ? "insert_table" : "slide_table", ...target, rows, header: head, caption: word ? tcap : undefined }])}>Preview the table</button>
      </div>
    </>
  );
}

function Undo({ f, reload }: { f: WdFile; reload: () => void }) {
  const { fail, confirm, toast } = useApp();
  const undo = async (e: NonNullable<WdFile["edits"]>[number]) => {
    if (!(await confirm({ title: "Undo this change in the original file?", body: `The file is put back exactly as it was before “${e.summary}”. The state it has now is kept as a version first.`, confirm: "Undo in the file", danger: true }))) return;
    api.post(`/wd/edits/${e.id}/undo`, { confirm: true }).then(() => { toast("Undone. The file is as it was before that change.", "ok"); reload(); }).catch(fail);
  };
  return (
    <div data-wd-edits>
      <div className="label mb-1">Changes made from here</div>
      {f.edits!.map((e) => (
        <div key={e.id} className="py-1 border-t border-line text-[12px]">
          <div className="mono text-[10.5px] text-muted">{e.applied_at.replace("T", " ")}{e.undone_at ? " · undone " + e.undone_at.replace("T", " ") : ""}</div>
          <div>{e.summary}</div>
          {e.can_undo ? <button className="label text-accent hover:text-ink" onClick={() => undo(e)}>Undo</button> : !e.undone_at && <span className="label">Later changes exist. Use Versions to go back.</span>}
        </div>
      ))}
    </div>
  );
}

function EditPreview({ f, ops, onClose, onDone }: { f: WdFile; ops: Op[]; onClose: () => void; onDone: () => void }) {
  const { fail, toast } = useApp();
  const { data: p, error } = useLoad<Preview>(() => api.post(`/wd/files/${f.id}/edit/preview`, { ops }), [f.id]);
  const [busy, setBusy] = useState(false);
  const [more, setMore] = useState(false);
  const save = async () => {
    setBusy(true);
    try { await api.post(`/wd/files/${f.id}/edit/apply`, { ops, sha: p!.sha, approved: true }); toast("Saved to the original file. A copy of the earlier state is under Versions; the change can be undone under Edit.", "ok"); onDone(); } catch (e) { fail(e); setBusy(false); }
  };
  return (
    <Modal title={`Proposed change to “${f.filename}”`} onClose={onClose} width={720} footer={<>
      <button className="btn" onClick={onClose}>Cancel, change nothing</button>
      <button className="btn-primary" disabled={!p || busy || (p?.open_elsewhere.length || 0) > 0} onClick={save} data-wd-approve>{busy ? "Saving…" : "Approve and save to the original"}</button>
    </>}>
      <div data-wd-preview>
        {error && <ErrorNote text={error} />}
        {!p && !error && <div className="label">Preparing the preview. Nothing is written.</div>}
        {p && <>
          {p.open_elsewhere.length > 0 && <div className="border border-accent2 text-accent2 px-2 py-1.5 mb-3 text-[12.5px]" data-wd-locked>The file is open in {f.app}. Close it there first, so that nothing you have not saved yet is overwritten. Then open this preview again.</div>}
          {p.changes.map((c, i) => (
            <div key={i} className="mb-3 pb-3 border-b border-line">
              <div className="label">{c.op.replace(/_/g, " ")} · <span className="text-ink">{c.where}</span></div>
              {c.before && <div className="font-serif text-[13.5px] mt-1"><span className="label mr-1.5">Now</span><del className="text-accent2">{c.before}</del></div>}
              {c.after && <div className="font-serif text-[13.5px] mt-1"><span className="label mr-1.5">After</span>{c.after}</div>}
              {c.picture && <img src={c.picture} alt="" className="max-h-40 max-w-full border border-line mt-1.5" />}
              {c.table && <table className="mt-1.5 text-[12px] border-collapse"><tbody>{c.table.map((r, ri) => <tr key={ri}>{r.map((cell, ci) => <td key={ci} className={"border border-line px-1.5 py-0.5 " + (ri === 0 && c.header ? "font-semibold" : "")}>{cell}</td>)}</tr>)}</tbody></table>}
              {c.formatted_like && <div className="text-muted text-[12px]">Formatted like: {c.formatted_like}</div>}
              {c.note && <div className="text-muted text-[12px]">{c.note}</div>}
            </div>
          ))}
          <div className="label mb-1">When you approve</div>
          <ol className="list-decimal pl-5 text-[12.5px] mb-2">{p.will_do.map((w) => <li key={w}>{w}</li>)}</ol>
          <div className="mono text-[10.5px] text-muted">File size {fmtBytes(p.before.bytes)} → {fmtBytes(p.after.bytes)} · {f.kind === "pptx" ? "slides" : "chapters"} {p.before.units} → {p.after.units}. Only the touched part is rewritten; styles, masters, layouts and existing pictures are copied unchanged.</div>
          <button className="label hover:text-ink mt-2" onClick={() => setMore(!more)}>{more ? "Hide" : "Show"} what cannot be changed from here</button>
          {more && <ul className="list-disc pl-5 text-[12px] text-muted mt-1">{p.unsupported.map((u) => <li key={u}>{u}</li>)}</ul>}
        </>}
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------- versions

function VersionsPanel({ f, reload }: { f: WdFile; reload: () => void }) {
  const { fail, confirm, toast } = useApp();
  const { data, reload: reloadV } = useLoad<Version[]>(() => api.get(`/wd/files/${f.id}/versions`), [f.id, f.sha256, f.n_versions]);
  const [diff, setDiff] = useState<any>(null);
  const done = () => { reloadV(); reload(); };
  const keep = async (on: boolean) => {
    if (on && !(await confirm({ title: "Keep a copy at every saved change?", body: `Each time you save “${f.filename}” in ${f.app}, Research Workspace copies the file into its own Data folder (${fmtBytes(f.size)} per copy at the moment). The original is not touched. You can switch this off and delete copies at any time.`, confirm: "Keep versions" }))) return;
    api.patch(`/wd/files/${f.id}`, { keep_versions: on }).then(done).catch(fail);
  };
  const take = (copy: boolean) => api.post(`/wd/files/${f.id}/versions`, { copy }).then(done).catch(fail);
  const restore = async (v: Version) => {
    if (!(await confirm({ title: "Replace the original with this version?", body: `The content of “${f.filename}” is replaced by its state of ${v.taken_at.replace("T", " ")}. The state it has now is kept as a version first, so this can be reversed. Close the file in ${f.app} before you continue.`, confirm: "Restore this version", danger: true }))) return;
    api.post(`/wd/versions/${v.id}/restore`, { confirm: true }).then(() => { toast("Restored. The earlier state is back in the original file.", "ok"); done(); }).catch(fail);
  };
  const max = Math.max(1, ...(data || []).map((v) => v.words));
  return (
    <div data-wd-versions>
      <SectionHead title="Version history" />
      <label className="flex items-start gap-2 text-[12.5px] mb-2"><input type="checkbox" className="mt-0.5" checked={!!f.keep_versions} onChange={(e) => keep(e.target.checked)} data-wd-keep />
        <span>Keep a copy whenever a saved change is detected<span className="block text-muted text-[11.5px]">Off by default. Copies live in the Data folder of Research Workspace and are not part of its database backup.</span></span></label>
      <div className="flex gap-1.5 mb-3"><button className="btn" onClick={() => take(true)}>Keep a version now (with a copy)</button><button className="btn" title="Keeps the text for comparison, without a copy of the file. It cannot be restored." onClick={() => take(false)}>Text only</button></div>
      {data?.length === 0 && <div className="text-muted text-[12.5px]">No versions kept yet.</div>}
      {data?.map((v) => (
        <div key={v.id} className="py-2 border-t border-line" data-wd-version={v.id}>
          <div className="flex items-center gap-2"><span className="mono text-[11px]">{v.taken_at.replace("T", " ")}</span>{v.is_current && <span className="chip">same as the file now</span>}</div>
          <div className="label">{REASON[v.reason] || v.reason} · {v.words.toLocaleString()} words · {v.has_copy ? "copy kept" : "text only"}</div>
          <div className="h-1 bg-wash mt-1"><div className="h-1 bg-accent" style={{ width: (v.words / max) * 100 + "%" }} /></div>
          {v.note && <div className="text-[12px] text-muted">{v.note}</div>}
          <div className="flex gap-3 mt-1 flex-wrap">
            {!v.is_current && <button className="label text-accent hover:text-ink" onClick={() => api.get(`/wd/versions/${v.id}/diff`).then(setDiff).catch(fail)}>Compare with now</button>}
            {v.has_copy && <button className="label hover:text-ink" onClick={() => download(`/api/wd/versions/${v.id}/file`)}>Download the copy</button>}
            {v.has_copy && !v.is_current && <button className="label hover:text-ink" onClick={() => restore(v)}>Restore…</button>}
            <button className="label hover:text-ink" onClick={async () => { if (await confirm({ title: "Delete this version?", body: "The kept text and, if there is one, the copy made by Research Workspace are deleted. The original file is not touched.", confirm: "Delete version", danger: true })) api.del(`/wd/versions/${v.id}?force=1`).then(done).catch(fail); }}>Delete</button>
          </div>
        </div>
      ))}
      {diff && (
        <Modal title={`Changes from ${String(diff.from).replace("T", " ")} to ${diff.to}`} onClose={() => setDiff(null)} width={760}>
          <div data-wd-diff>
            <div className="label mb-2">{diff.added} added · {diff.removed} removed · {diff.modified} reworded · {diff.words_before.toLocaleString()} → {diff.words_after.toLocaleString()} words</div>
            {diff.changes.length === 0 && <div className="text-muted">The text is the same.</div>}
            {diff.changes.map((c: any, i: number) => (
              <div key={i} className="mb-2 pb-2 border-b border-line">
                <div className="label"><span className={c.change === "removed" ? "text-accent2" : "text-ink"}>{c.change === "modified" ? "reworded" : c.change}</span> · {c.where}</div>
                {c.before && <div className="font-serif text-[13px]"><del className="text-accent2">{c.before}</del></div>}
                {c.after && <div className="font-serif text-[13px]">{c.after}</div>}
              </div>
            ))}
          </div>
        </Modal>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- manuscript against presentation

function Compare({ projectId }: { projectId: number }) {
  const ai = useAi();
  const { fail } = useApp();
  const { data: files } = useLoad<WdFile[]>(() => api.get(`/projects/${projectId}/working-docs`), [projectId]);
  const [a, setA] = useState(""); const [b, setB] = useState("");
  const [r, setR] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (files) { setA(String(files.find((f) => f.role === "manuscript")?.id || files.find((f) => f.kind === "docx")?.id || "")); setB(String(files.find((f) => f.role === "presentation")?.id || files.find((f) => f.kind === "pptx")?.id || "")); } }, [files]);
  const run = async (withAi: boolean) => { setBusy(true); try { setR(await api.post("/wd/compare", { manuscript_id: Number(a), presentation_id: Number(b), ai: withAi })); } catch (e) { fail(e); } setBusy(false); };
  const open = (x: any) => href(`projects/${projectId}/working/${x.file_id}`, { block: x.block_id });
  const list = (title: string, hint: string, items: any[], extra?: (x: any) => ReactNode) => (
    <section className="mb-6" data-wd-compare-section={title}>
      <div className="flex items-baseline justify-between border-b border-ink/70 mb-1"><h3 className="h-serif text-[16px]">{title}</h3><span className="label">{items.length}</span></div>
      <p className="text-muted text-[12px] mb-1">{hint}</p>
      {items.length === 0 && <div className="text-[12.5px] text-muted">Nothing found.</div>}
      {items.map((x, i) => <a key={i} className="block py-1 border-t border-line hover:bg-wash" href={open(x)}><span className="mono text-[10.5px]">{x.where}</span>{extra && <span className="chip ml-1.5">{extra(x)}</span>}<div className="text-[12.5px] line-clamp-2">{x.text}</div></a>)}
    </section>
  );
  const terms = (title: string, hint: string, items: { term: string; count: number }[]) => (
    <section className="mb-6"><div className="flex items-baseline justify-between border-b border-ink/70 mb-1"><h3 className="h-serif text-[16px]">{title}</h3><span className="label">{items.length}</span></div><p className="text-muted text-[12px] mb-1">{hint}</p>
      <div className="flex flex-wrap gap-1">{items.map((t) => <span key={t.term} className="chip">{t.term} · {t.count}</span>)}{items.length === 0 && <span className="text-[12.5px] text-muted">Nothing found.</span>}</div></section>
  );
  const docs = useMemo(() => files || [], [files]);
  return (
    <div className="max-w-[980px] px-6 py-5" data-wd-compare>
      <a className="label hover:text-ink" href={href(`projects/${projectId}/working`)}><Icon name="chevL" size={10} /> All working documents</a>
      <div className="flex items-end gap-2 border-b border-ink/70 pb-2 mb-3 mt-2 flex-wrap">
        <h2 className="h-serif text-[18px] mr-auto">Manuscript against presentation</h2>
        <select className="input w-auto max-w-[240px]" aria-label="Manuscript" value={a} onChange={(e) => setA(e.target.value)}><option value="">Manuscript</option>{docs.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select>
        <select className="input w-auto max-w-[240px]" aria-label="Presentation" value={b} onChange={(e) => setB(e.target.value)}><option value="">Presentation</option>{docs.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select>
        <button className="btn-primary" disabled={!a || !b || a === b || busy} onClick={() => run(false)}>{busy ? "Comparing…" : "Compare"}</button>
        {ai && <button className="btn" disabled={!a || !b || a === b || busy} onClick={() => run(true)}>Compare and ask AI</button>}
      </div>
      {!r && <p className="text-muted max-w-[70ch]">The comparison counts what can be counted: sections without a slide, slide topics without a section, figures and citations that appear in one file only, different spellings of the same term, and statements that look like claims without a source. With the optional AI it adds a short reading of both, with quotations that are checked against the files.</p>}
      {r && <>
        <p className="text-muted text-[12px] mb-4 max-w-[80ch]">{r.method}</p>
        {r.ai && (
          <section className="mb-6 p-3 bg-wash" data-wd-compare-ai>
            <div className="label mb-1"><AiTag>AI reading, not verified</AiTag> · {r.ai.model}</div>
            <div className="font-serif text-[14px] leading-relaxed whitespace-pre-wrap mb-2">{r.ai.answer}</div>
            {r.ai.interpretation && <div className="text-[12.5px] mb-2"><span className="label text-accent2">AI interpretation</span> {r.ai.interpretation}</div>}
            <EvidenceList items={r.ai.evidence} projectId={projectId} />
            {r.ai.dropped.length > 0 && <div className="text-accent2 text-[12px]">{r.ai.dropped.length} quotation(s) offered by the model were removed: not found word for word in the files.</div>}
            <div className="text-muted text-[11.5px]">{r.ai.limits}</div>
          </section>
        )}
        {list("Figures on slides that the manuscript does not contain", "A number with a unit that stands on a slide and nowhere in the manuscript. Possible inconsistency.", r.figures_only_on_slides, (x) => x.figure)}
        {list("Statements that look like claims, without a source", "Paragraphs or slide texts with a percentage or wording such as “studies show”, and no citation, footnote or attached evidence.", r.claims_without_source, (x) => x.trigger)}
        {list("Citations in the manuscript without an entry in the reference list", r.reference_list_found ? "Found by the pattern “Name Year” and by Zotero's citation fields." : "No reference list was recognised in the manuscript (a heading such as References or Bibliography), so this check was skipped.", r.citations_without_reference, (x) => x.citation)}
        {list("Citations on slides that the manuscript does not use", "Found by the pattern “Name Year”.", r.citations_only_on_slides, (x) => x.citation)}
        {list("Manuscript sections without a slide", "Headings whose main words appear on no slide.", r.sections_without_slide)}
        {list("Slide titles without a place in the manuscript", "Slide titles whose main words appear nowhere in the manuscript.", r.slides_without_section)}
        <section className="mb-6" data-wd-terminology><div className="flex items-baseline justify-between border-b border-ink/70 mb-1"><h3 className="h-serif text-[16px]">Terminology written in different ways</h3><span className="label">{r.terminology.length}</span></div>
          {r.terminology.length === 0 && <div className="text-[12.5px] text-muted">Nothing found.</div>}
          {r.terminology.map((t: any, i: number) => <div key={i} className="py-1 border-t border-line text-[12.5px]"><span className="label mr-2">{t.why}</span>{t.forms.map((x: any) => <span key={x.form} className="mr-3">“{x.form}” <span className="mono text-[10.5px] text-muted">manuscript {x.manuscript}, slides {x.presentation}</span></span>)}</div>)}</section>
        {terms("Frequent terms of the manuscript that no slide uses", "Words of six letters or more, at least four times in the manuscript.", r.terms_only_in_manuscript)}
        {terms("Terms on slides that the manuscript does not use", "Words of six letters or more, at least twice on the slides.", r.terms_only_in_presentation)}
      </>}
    </div>
  );
}
