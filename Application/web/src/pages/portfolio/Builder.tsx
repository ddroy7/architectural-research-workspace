// Portfolio Studio builder: a collapsible sidebar with the settings in groups (left), the assembled sequence with its
// pages (centre), and the chosen section (right, only while one is chosen). Single pages can be opened large, removed,
// restored, reordered and duplicated for this portfolio only.
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../api";
import { href, nav, useApp, useUi } from "../../store";
import { Icon, IconBtn, Inline, Modal, PageHeader } from "../../ui";
import { CONTEXTS, fileUrl, Marker, PageImg, type PfProject, years } from "./pf";
import { PageViewer, type ViewerPage } from "./PageViewer";
import { fitWarning, useCoverLibrary } from "./CoverLibrary";
import { ExportPanel, useExportJob } from "./ExportPanel";

interface Slot { slot: number; page: number; rotate: number; split?: "left" | "right" | null; excluded: boolean; dup: boolean }
interface Item { id: number; kind: string; version_id: number | null; ref_id: number | null; pages: any[] | null; options: Record<string, any>; label?: string;
  project?: { atlas_id: string; name: string; version: string; version_id: number; approved_sha256: string };
  range?: { range: string; physical_start: number | null; physical_end: number | null; count: number }; sources?: any[];
  slots?: Slot[]; page_total?: number; file_id?: number | null }
interface Page { index: number; side: string; item_id: number | null; kind: string; k: number; label: string; shown: boolean; auto_blank: boolean; source: any; item_label: string }
interface Layout { portfolio: any; items: Item[]; pages: Page[]; spreads: number[][]; warnings: { level: string; message: string }[]; total: number; est_size: number }
/** One tile in a section: a page of the portfolio, or a page removed from it (kept in its place so it can be restored). */
interface Tile { key: string; item: number; slot: number | null; page: Page | null; removed: Slot | null }

const KIND_LABEL: Record<string, string> = { cover_front: "Front cover", atlas: "Project Atlas", toc: "Contents (text)", extra: "Additional page",
  project: "Project", blank: "Blank page", cover_back: "Back cover" };

export function pageThumbUrl(p: Page, portfolioId: number, atlasKey: string): { url: string; page: number } | null {
  const s = p.source || {};
  if (s.type === "pdf" && s.file_id) return { url: fileUrl(s.file_id, s.version_id, p.source.sha || undefined), page: s.page };
  if (s.type === "pdf" && s.cover_id) return { url: `/api/pf/covers/${s.cover_id}/preview.pdf`, page: s.page || 0 };
  if (s.type === "pdf" && s.extra_id) return { url: `/api/pf/extras/${s.extra_id}/preview.pdf`, page: s.page || 0 };
  if (s.type === "design" && s.cover_id) return { url: `/api/pf/covers/${s.cover_id}/preview.pdf?portfolio=${portfolioId}`, page: 0 };
  if ((s.type === "design" || s.type === "image") && s.extra_id) return { url: `/api/pf/extras/${s.extra_id}/preview.pdf?portfolio=${portfolioId}`, page: 0 };
  if (s.type === "image" && s.cover_id) return { url: `/api/pf/covers/${s.cover_id}/preview.pdf?portfolio=${portfolioId}`, page: 0 };
  if (s.type === "atlas") return { url: `/api/pf/portfolios/${portfolioId}/atlas.pdf?k=${encodeURIComponent(atlasKey)}`, page: s.page };
  return null;
}

function Thumb({ p, pid, atlasKey, width = 220 }: { p: Page; pid: number; atlasKey: string; width?: number }) {
  const t = pageThumbUrl(p, pid, atlasKey);
  const rot = p.source?.rotate || 0;
  if (!t) return <div className="bg-white border border-line flex items-center justify-center text-muted text-[10px]" style={{ aspectRatio: "1.414" }}>{p.auto_blank ? "blank (for the spread)" : p.source?.type === "toc" ? "contents" : "blank"}</div>;
  // the Atlas pages are composed by the server for this portfolio: its picture, rendered there (the viewer opens the PDF)
  if (p.source?.type === "atlas") return <div className="bg-white border border-line overflow-hidden" style={{ aspectRatio: "1.414" }}>
    <img src={`/api/pf/portfolios/${pid}/atlas.png?page=${p.source.page}&dpi=${width > 300 ? 60 : 36}&v=${encodeURIComponent(atlasKey)}`} alt={`Atlas page ${p.source.page + 1}`} className="block w-full" loading="lazy" /></div>;
  return <div className="bg-white border border-line overflow-hidden" style={{ aspectRatio: "1.414" }}><PageImg url={t.url} page={t.page} width={width} rotate={rot} split={p.source?.split} /></div>;
}

const GROUPS: [string, string][] = [["projects", "Project selection"], ["structure", "Portfolio structure"], ["covers", "Covers"], ["extras", "Additional pages"],
  ["numbers", "Page numbering"], ["content", "Content settings"], ["export", "Export settings"]];

export default function Builder({ id }: { id: number }) {
  const { fail, toast } = useApp();
  const [lay, setLay] = useState<Layout | null>(null);
  const [port, setPort] = useState<any>(null);
  const [sel, setSel] = useState<number | null>(null);
  const [view, setView] = useUi<"pages" | "spreads">("pfBuilderView", "pages");
  const [side, setSide] = useUi<boolean>("pfBuilderSide", true);
  const [open, setOpen] = useUi<Record<string, boolean>>("pfBuilderGroups", { structure: true });
  const [thumbW, setThumbW] = useUi<number>("pfThumbW", 150);
  const [showRemoved, setShowRemoved] = useUi<boolean>("pfShowRemoved", true);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [viewer, setViewer] = useState<string | null>(null);
  const [manage, setManage] = useState<number | null>(null);
  const [atlasKey, setAtlasKey] = useState(String(Date.now()));
  const [exportJob, setExportJob] = useExportJob(id);
  const [exportOpen, setExportOpen] = useState(false);
  const centre = useRef<HTMLDivElement>(null);
  const load = async () => {
    try {
      const [p, l] = await Promise.all([api.get(`/pf/portfolios/${id}`), api.get<Layout>(`/pf/portfolios/${id}/layout`)]);
      setPort(p); setLay(l); setAtlasKey(l.items.filter((i) => i.kind === "project").map((i) => (i.project?.version_id || 0) + ":" + i.range?.range).join(",") + JSON.stringify((p as any).settings.atlas));
    } catch (e) { fail(e); }
  };
  useEffect(() => { load(); }, [id]);
  const call = (pr: Promise<unknown>) => pr.then(load).catch(fail);
  const drag = useRef<{ type: "item" | "page" | "version"; id: number; slot?: number } | null>(null);

  // tiles of every section, removed pages in their place
  const tiles = useMemo(() => {
    const out = new Map<number, Tile[]>();
    if (!lay || !port) return out;
    for (const it of port.items as Item[]) {
      const li = lay.items.find((x) => x.id === it.id);
      const pages = lay.pages.filter((p) => p.item_id === it.id);
      if (li?.slots) {
        out.set(it.id, li.slots.map((s) => ({ key: `${it.id}:${s.slot}`, item: it.id, slot: s.slot,
          page: s.excluded ? null : pages.find((p) => p.source?.slot === s.slot) || null, removed: s.excluded ? s : null })));
      } else out.set(it.id, pages.map((p) => ({ key: `${it.id}:p${p.k}`, item: it.id, slot: null, page: p, removed: null })));
    }
    return out;
  }, [lay, port]);
  const viewerPages = useMemo<ViewerPage[]>(() => {
    if (!lay || !port) return [];
    const out: ViewerPage[] = [];
    for (const it of port.items as Item[]) {
      const li = lay.items.find((x) => x.id === it.id);
      for (const t of tiles.get(it.id) || []) {
        if (t.removed && !showRemoved) continue;
        const total = li?.page_total;
        if (t.removed) {
          const s = t.removed;
          out.push({ key: t.key, url: fileUrl(li!.file_id ?? 0, li!.project?.version_id, li!.project?.approved_sha256), page: s.page, rotate: s.rotate, split: s.split || undefined,
            title: li?.label || "", source: `Source page ${s.page + 1}${s.split ? ` (${s.split} half)` : ""}`, assigned: "Removed from this portfolio", excluded: true });
          continue;
        }
        const p = t.page!;
        const u = pageThumbUrl(p, id, atlasKey);
        if (!u) continue;
        const src = p.source || {};
        out.push({ key: t.key, url: u.url, page: u.page, rotate: src.rotate || 0, split: src.split || undefined, title: p.item_label,
          source: src.type === "pdf" && src.file_id ? `Source page ${src.page + 1}${src.split ? ` (${src.split} half)` : ""}${total ? ` · ${li!.range?.count} of ${total} pages in this portfolio` : ""}`
            : src.type === "atlas" ? `Atlas page ${src.page + 1} of 2` : KIND_LABEL[p.kind] || "",
          assigned: `Portfolio page ${p.label || "—"}${p.label ? "" : p.shown ? "" : " (number not shown)"} · sheet ${p.index + 1} of ${lay.total}, ${p.side}` });
      }
    }
    return out;
  }, [tiles, showRemoved, atlasKey]);

  if (!lay || !port) return <div className="p-8 text-muted">Loading…</div>;
  const items = lay.items;
  const allItems: Item[] = port.items;
  const selItem = allItems.find((i: Item) => i.id === sel) || null;
  const autoBlanksBefore = (iid: number) => {
    const first = lay.pages.findIndex((p) => p.item_id === iid);
    return first > 0 && lay.pages[first - 1].auto_blank ? lay.pages[first - 1] : null;
  };
  const pageOp = (iid: number, op: string, slots?: number[], order?: number[]) => call(api.post(`/pf/items/${iid}/pages`, { op, slots, order }));
  const pickedBy = () => {
    const by = new Map<number, { rm: number[]; rs: number[] }>();
    for (const k of picked) {
      const [iid, s] = k.split(":");
      if (s.startsWith("p")) continue;
      const t = (tiles.get(Number(iid)) || []).find((x) => x.key === k);
      if (!t) continue;
      const e = by.get(Number(iid)) || { rm: [], rs: [] };
      (t.removed ? e.rs : e.rm).push(Number(s));
      by.set(Number(iid), e);
    }
    return by;
  };
  const bulk = (what: "remove" | "restore") => {
    const changes = [...pickedBy()].map(([item, e]) => ({ item, op: what, slots: what === "remove" ? e.rm : e.rs })).filter((c) => c.slots.length);
    if (!changes.length) return;
    api.post(`/pf/portfolios/${id}/pages`, { changes }).then(() => { setPicked(new Set()); load(); toast(`${changes.reduce((n, c) => n + c.slots.length, 0)} page(s) ${what === "remove" ? "removed from" : "restored in"} this portfolio. Undo is available.`, "info"); }).catch(fail);
  };
  const nPick = [...pickedBy().values()].reduce((a, e) => ({ rm: a.rm + e.rm.length, rs: a.rs + e.rs.length }), { rm: 0, rs: 0 });
  const togglePick = (k: string) => setPicked((s) => { const n = new Set(s); n.has(k) ? n.delete(k) : n.add(k); return n; });

  const dropOnItem = (targetId: number) => {
    const d = drag.current;
    drag.current = null;
    if (!d) return;
    if (d.type === "item" && d.id !== targetId) {
      const order = allItems.map((i) => i.id).filter((x) => x !== d.id);
      order.splice(order.indexOf(targetId), 0, d.id);
      call(api.post(`/pf/portfolios/${id}/order`, { order }));
    } else if (d.type === "version") {
      call(api.post(`/pf/portfolios/${id}/items`, { kind: "project", version_id: d.id, before: targetId }));
    }
  };
  const moveSlot = (iid: number, from: number, to: number) => {
    const li = items.find((x) => x.id === iid);
    if (!li?.slots || from === to) return;
    const order = li.slots.map((s) => s.slot).filter((s) => s !== from);
    order.splice(order.indexOf(to) + (from < to ? 1 : 0), 0, from);
    pageOp(iid, "order", undefined, order);
  };
  const stepSlot = (iid: number, slot: number, d: number) => {
    const li = items.find((x) => x.id === iid);
    if (!li?.slots) return;
    const order = li.slots.map((s) => s.slot);
    const i = order.indexOf(slot), j = i + d;
    if (j < 0 || j >= order.length) return;
    [order[i], order[j]] = [order[j], order[i]];
    pageOp(iid, "order", undefined, order);
  };
  const openGroup = (g: string) => { setSide(true); setOpen({ ...open, [g]: true }); };
  const errors = lay.warnings.filter((w) => w.level === "error").length;
  const vIndex = viewer ? Math.max(0, viewerPages.findIndex((v) => v.key === viewer)) : -1;

  const tileView = (t: Tile, it: Item, big = false) => {
    const w = big ? Math.max(thumbW, 180) : thumbW;
    const isProject = it.kind === "project" && t.slot !== null;
    const removed = !!t.removed;
    const p = t.page;
    const slots = items.find((x) => x.id === it.id)?.slots || [];
    const pos = t.slot === null ? -1 : slots.findIndex((s) => s.slot === t.slot);
    const viewable = removed || (p && pageThumbUrl(p, id, atlasKey));
    return (
      <div key={t.key} className={"shrink-0 group relative " + (removed ? "opacity-45" : "")} style={{ width: w }}
        draggable={isProject && !removed}
        onDragStart={(e) => { e.stopPropagation(); drag.current = { type: "page", id: it.id, slot: t.slot! }; }}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => { e.stopPropagation(); const d = drag.current; drag.current = null; if (d?.type === "page" && d.id === it.id && t.slot !== null) moveSlot(it.id, d.slot!, t.slot); }}>
        <button type="button" className={"block w-full text-left outline-offset-2 " + (picked.has(t.key) ? "outline outline-2 outline-accent" : "")}
          disabled={!viewable} title={viewable ? "Open this page large" : undefined} aria-label={removed ? `Open removed page ${pos + 1} of ${items.find((x) => x.id === it.id)?.label || ""}` : `Open ${p?.item_label || ""} page ${p ? p.index + 1 : ""}`}
          onClick={(e) => { if ((e.metaKey || e.shiftKey) && isProject) { togglePick(t.key); return; } setViewer(t.key); }}>
          {removed
            ? <div className="bg-white border border-dashed border-line overflow-hidden" style={{ aspectRatio: "1.414" }}>
                <PageImg url={fileUrl(items.find((x) => x.id === it.id)?.file_id ?? 0, items.find((x) => x.id === it.id)?.project?.version_id, items.find((x) => x.id === it.id)?.project?.approved_sha256)} page={t.removed!.page} width={w} rotate={t.removed!.rotate} split={t.removed!.split || undefined} /></div>
            : <Thumb p={p!} pid={id} atlasKey={atlasKey} width={Math.min(600, Math.round(w * 1.6))} />}
        </button>
        {isProject && <>
          <label className={"absolute top-1 left-1 bg-paper/90 rounded px-0.5 " + (picked.has(t.key) ? "" : "opacity-0 group-hover:opacity-100 focus-within:opacity-100")} title="Select (or Cmd-click the page)">
            <input type="checkbox" checked={picked.has(t.key)} onChange={() => togglePick(t.key)} aria-label={`Select page ${pos + 1} of ${items.find((x) => x.id === it.id)?.label || "this section"}`} /></label>
          <div className="absolute top-1 right-1 flex gap-0.5 opacity-0 group-hover:opacity-100 focus-within:opacity-100">
            {!removed && <button className="w-6 h-6 rounded bg-paper/95 border border-line text-[13px] leading-none hover:bg-ink hover:text-paper" title="Duplicate this page (this portfolio only)" aria-label="Duplicate page" onClick={() => pageOp(it.id, "duplicate", [t.slot!])}>⧉</button>}
            {removed
              ? <button className="h-6 px-1.5 rounded bg-paper border border-line text-[11px] hover:bg-ink hover:text-paper" title="Restore this page in this portfolio" onClick={() => pageOp(it.id, "restore", [t.slot!])}>Restore</button>
              : <button className="w-6 h-6 rounded bg-paper/95 border border-line text-[14px] leading-none hover:bg-accent2 hover:text-paper" title="Remove from this portfolio (the project PDF and other portfolios are not changed)" aria-label={`Remove page ${pos + 1} of ${items.find((x) => x.id === it.id)?.label || "this section"} from this portfolio`} onClick={() => pageOp(it.id, "remove", [t.slot!])}>×</button>}
          </div>
          {big && <div className="flex gap-0.5 mt-0.5">
            <button className="btn-ghost !h-6 !px-1.5" disabled={pos <= 0} title="Earlier" onClick={() => stepSlot(it.id, t.slot!, -1)}>◀</button>
            <button className="btn-ghost !h-6 !px-1.5" disabled={pos >= slots.length - 1} title="Later" onClick={() => stepSlot(it.id, t.slot!, 1)}>▶</button>
          </div>}
        </>}
        <div className="flex justify-between text-[10.5px] font-mono text-muted mt-0.5 gap-1">
          {removed ? <span>source p. {t.removed!.page + 1} · removed</span> : <>
            <span className="truncate">{p!.side === "left" ? "L" : "R"} {p!.index + 1}{isProject ? ` · src ${p!.source.page + 1}` : ""}{slots[pos]?.dup ? " · copy" : ""}</span>
            <span className="text-ink">{p!.label || (p!.shown ? "" : "—")}</span></>}
        </div>
      </div>
    );
  };

  return (
    <div className="flex-1 flex flex-col min-h-0 min-w-0">
      <PageHeader kicker={<a href={href("portfolio/portfolios")} className="hover:underline">My Portfolios</a> as any}
        title={<Inline className="h-serif text-[24px]" label="Portfolio name" value={port.name} onSave={(v) => v.trim() ? api.patch(`/pf/portfolios/${id}`, { name: v }).then(load).catch(fail) : false} />}
        sub={`${lay.total} pages · ${lay.spreads.length} reader spreads · about ${lay.est_size < 1048576 ? Math.max(1, Math.round(lay.est_size / 1024)) + " KB" : (lay.est_size / 1048576).toFixed(1) + " MB"} of source material${errors ? ` · ${errors} error(s)` : ""}`}
        right={<>
          <div className="flex border border-line rounded overflow-hidden">
            <button className={"px-2 h-7 text-[12px] " + (view === "pages" ? "bg-wash" : "")} onClick={() => setView("pages")}>Pages</button>
            <button className={"px-2 h-7 text-[12px] " + (view === "spreads" ? "bg-wash" : "")} onClick={() => setView("spreads")}>Spreads</button>
          </div>
          <label className="flex items-center gap-1 text-[11.5px] text-muted" title="Size of the page thumbnails">
            <Icon name="grid" size={12} /><input type="range" min={90} max={380} step={10} value={thumbW} onChange={(e) => setThumbW(Number(e.target.value))} aria-label="Thumbnail size" className="w-24" /></label>
          <button className="btn" title="Undo the last change to this portfolio" disabled={!port.undo} onClick={() => call(api.post(`/pf/portfolios/${id}/undo`))}>Undo</button>
          <button className="btn" title="Redo" disabled={!port.redo} onClick={() => call(api.post(`/pf/portfolios/${id}/redo`))}>Redo</button>
          {/* opens the export dialog itself: the sidebar group sits below the long structure list, out of view
              (otherwise "Export" seems to do nothing) */}
          <button className="btn-primary" aria-haspopup="dialog" onClick={() => setExportOpen(true)}>
            {exportJob?.state === "running" ? `Exporting ${Math.round((exportJob.progress || 0) * 100)}%` : "Export"}</button>
        </>} />
      <div className="flex-1 flex min-h-0">
        {side ? (
          <aside className="w-[340px] shrink-0 overflow-auto border-r border-line bg-paper" aria-label="Portfolio settings">
            <div className="flex items-center justify-between px-3 h-9 border-b border-line">
              <span className="label text-ink">Portfolio</span>
              <IconBtn icon="x" title="Hide the sidebar" onClick={() => setSide(false)} />
            </div>
            {GROUPS.map(([g, label]) => (
              <section key={g} className="border-b border-line">
                <button className="w-full flex items-center gap-2 px-3 h-9 text-left hover:bg-wash" aria-expanded={!!open[g]} onClick={() => setOpen({ ...open, [g]: !open[g] })}>
                  <span className="text-muted text-[10px] w-3">{open[g] ? "▼" : "▶"}</span><span className="text-[12.5px] font-medium flex-1">{label}</span>
                </button>
                {open[g] && <div className="px-3 pb-3">
                  {g === "projects" && <LibraryPanel onAdd={(vid) => call(api.post(`/pf/portfolios/${id}/items`, { kind: "project", version_id: vid, before: undefined }))} drag={drag} />}
                  {g === "structure" && <StructurePanel port={port} lay={lay} sel={sel} setSel={(s) => { setSel(s); if (s) document.getElementById(`pf-item-${s}`)?.scrollIntoView({ block: "start", behavior: "smooth" }); }} call={call} />}
                  {g === "covers" && <CoversPanel port={port} call={call} reload={load} />}
                  {g === "extras" && <ExtrasPanel port={port} sel={sel} call={call} />}
                  {g === "numbers" && <NumberPanel port={port} reload={load} lay={lay} />}
                  {g === "content" && <AtlasPanel port={port} reload={load} />}
                  {g === "export" && <ExportPanel id={id} port={port} reload={load} job={exportJob} setJob={setExportJob} />}
                </div>}
              </section>
            ))}
          </aside>
        ) : (
          <aside className="w-10 shrink-0 border-r border-line bg-paper flex flex-col items-center py-2 gap-1" aria-label="Portfolio settings (hidden)">
            <IconBtn icon="list" title="Show the sidebar" onClick={() => setSide(true)} />
            {GROUPS.map(([g, label]) => <button key={g} className="w-7 h-7 text-[10px] font-mono text-muted hover:bg-wash rounded" title={label} onClick={() => openGroup(g)}>{label.split(" ").map((w) => w[0]).join("")}</button>)}
          </aside>
        )}
        <div ref={centre} className="flex-1 min-w-0 overflow-auto bg-wash/40 p-4" data-testid="builder-centre">
          {lay.warnings.length > 0 && (
            <div className="mb-3 border border-line bg-paper p-2 text-[12px]">
              {lay.warnings.slice(0, 6).map((w, i) => <div key={i} className={w.level === "error" ? "text-accent2" : "text-muted"}>{w.level === "error" ? "Error" : "Note"}: {w.message}</div>)}
              {lay.warnings.length > 6 && <div className="text-muted">{lay.warnings.length - 6} more in Export settings, Preflight</div>}
            </div>
          )}
          <div className="flex items-center gap-2 mb-2 text-[12px] text-muted flex-wrap">
            <span>Click a page to open it large. Hover a project page to remove (×) or duplicate (⧉) it; Cmd-click or tick several to remove them together. Drag pages to reorder them.</span>
            <label className="flex items-center gap-1 ml-auto"><input type="checkbox" checked={showRemoved} onChange={(e) => setShowRemoved(e.target.checked)} /> show removed pages</label>
          </div>
          {picked.size > 0 && (
            <div className="sticky top-0 z-10 mb-3 flex items-center gap-2 bg-ink text-paper px-3 py-1.5 text-[12px] rounded" role="toolbar" aria-label="Chosen pages">
              <span className="flex-1">{picked.size} page{picked.size > 1 ? "s" : ""} chosen</span>
              {nPick.rm > 0 && <button className="h-7 px-2 rounded bg-accent2 text-white" onClick={() => bulk("remove")}>Remove {nPick.rm} from this portfolio</button>}
              {nPick.rs > 0 && <button className="h-7 px-2 rounded border border-paper/50" onClick={() => bulk("restore")}>Restore {nPick.rs}</button>}
              <button className="h-7 px-2 rounded border border-paper/50" onClick={() => setPicked(new Set())}>Clear</button>
            </div>
          )}
          {view === "pages" ? allItems.map((it: Item) => {
            const li = items.find((x) => x.id === it.id);
            const ts = (tiles.get(it.id) || []).filter((t) => showRemoved || !t.removed);
            const blank = autoBlanksBefore(it.id);
            const hidden = it.options?.visible === false;
            const nRemoved = (li?.slots || []).filter((s) => s.excluded).length;
            return (
              <div key={it.id} id={`pf-item-${it.id}`} className={"mb-3 bg-paper border scroll-mt-2 " + (sel === it.id ? "border-ink" : "border-line")}
                onDragOver={(e) => e.preventDefault()} onDrop={() => dropOnItem(it.id)}>
                {blank && <div className="text-[10.5px] text-muted px-2 pt-1">An empty page is added before this section so that it starts on a left page.</div>}
                <div className="flex items-center gap-2 px-2 py-1.5 cursor-grab border-b border-line" draggable
                  onDragStart={() => { drag.current = { type: "item", id: it.id }; }} onClick={() => setSel(it.id)}>
                  <Icon name="list" size={12} />
                  <span className="label text-ink">{KIND_LABEL[it.kind]}</span>
                  <span className="truncate flex-1">{li?.label || ""}{it.kind === "project" && li?.project?.version ? ` · ${li.project.version}` : it.kind === "project" ? " · source needed" : ""}</span>
                  {hidden && <span className="chip">hidden</span>}
                  {li?.page_total ? <span className={"chip " + (nRemoved ? "!border-ink" : "")} title="Pages of this project in this portfolio">{li.range?.count ?? 0} of {li.page_total} pages</span> : null}
                  <span className="font-mono text-[11px]">{li?.range?.range ? `p. ${li.range.range}` : ""}</span>
                  {li?.slots && <button className="btn-ghost !h-6" title="All pages of this project in this portfolio: remove, restore, reorder, duplicate" onClick={(e) => { e.stopPropagation(); setManage(it.id); }}>Manage pages</button>}
                  {nRemoved > 0 && <button className="btn-ghost !h-6" title="Restore every removed page of this project in this portfolio" onClick={(e) => { e.stopPropagation(); pageOp(it.id, "restore_all"); }}>Restore all</button>}
                  {(() => { const ids = allItems.map((x: Item) => x.id); const k = ids.indexOf(it.id);
                    const move = (d: number) => { const o = [...ids]; o.splice(k, 1); o.splice(k + d, 0, it.id); call(api.post(`/pf/portfolios/${id}/order`, { order: o })); };
                    return <>
                      <button className="btn-ghost !h-6 !px-1.5" title="Move up" aria-label={`Move ${li?.label || KIND_LABEL[it.kind]} up`} disabled={k === 0} onClick={(e) => { e.stopPropagation(); move(-1); }}>▲</button>
                      <button className="btn-ghost !h-6 !px-1.5" title="Move down" aria-label={`Move ${li?.label || KIND_LABEL[it.kind]} down`} disabled={k === ids.length - 1} onClick={(e) => { e.stopPropagation(); move(1); }}>▼</button>
                    </>; })()}
                  <IconBtn icon={it.options?.collapsed ? "down" : "up"} title={it.options?.collapsed ? "Expand" : "Collapse"} onClick={(e) => { e.stopPropagation(); call(api.patch(`/pf/items/${it.id}`, { options: { collapsed: !it.options?.collapsed } })); }} />
                  <IconBtn icon="trash" title="Remove this section from this portfolio" onClick={(e) => { e.stopPropagation(); call(api.del(`/pf/items/${it.id}`)); }} />
                </div>
                {(li?.project as any)?.missing_source && (
                  <div className="px-2 py-2 text-[12px] flex items-center gap-2 bg-wash">
                    <span className="text-accent2 flex-1">No PDF yet. Choose a version once it exists, or prepare the source on the project page.</span>
                    <a className="btn" href={href("portfolio/library/" + (li!.project as any).id)}>Open project</a>
                  </div>)}
                {!it.options?.collapsed && ts.length > 0 && <div className="flex flex-wrap gap-2 p-2">{ts.map((t) => tileView(t, it))}</div>}
              </div>
            );
          }) : (
            <div className="grid gap-4" style={{ gridTemplateColumns: `repeat(auto-fill, minmax(${Math.max(240, thumbW * 2.2)}px, 1fr))` }}>
              {lay.spreads.map((sp, i) => (
                <div key={i}>
                  <div className={"flex " + (sp.length === 1 && lay.pages[sp[0]].side === "right" ? "justify-end" : "")}>
                    {sp.map((k) => { const pg = lay.pages[k]; const key = viewerPages.find((v) => v.assigned?.includes(`sheet ${k + 1} of`))?.key;
                      return <button key={k} className="w-1/2 text-left" disabled={!key} onClick={() => key && setViewer(key)} title="Open this page large"><Thumb p={pg} pid={id} atlasKey={atlasKey} width={Math.round(thumbW * 2)} /></button>; })}
                  </div>
                  <div className="text-[10.5px] font-mono text-muted mt-0.5">{sp.map((k) => lay.pages[k].label || "—").join(" | ")} · {lay.pages[sp[0]].item_label}</div>
                </div>
              ))}
            </div>
          )}
        </div>
        {selItem && (
          <aside className="w-[340px] shrink-0 overflow-auto border-l border-line bg-paper" aria-label="Chosen section">
            <div className="flex items-center justify-between px-3 h-9 border-b border-line">
              <span className="label text-ink">Section</span>
              <IconBtn icon="x" title="Close" onClick={() => setSel(null)} />
            </div>
            <div className="p-3"><ItemPanel it={selItem} li={items.find((x) => x.id === selItem.id)} reload={load} /></div>
          </aside>
        )}
      </div>
      {exportOpen && (
        <Modal title={`Export ${port.name}`} onClose={() => setExportOpen(false)} width={620}>
          <ExportPanel id={id} port={port} reload={load} job={exportJob} setJob={setExportJob} inDialog />
        </Modal>
      )}
      {manage !== null && (() => {
        const it = allItems.find((x) => x.id === manage);
        const li = items.find((x) => x.id === manage);
        if (!it || !li) return null;
        const ts = tiles.get(it.id) || [];
        return (
          <Modal title={`Pages of ${li.label} in this portfolio`} onClose={() => setManage(null)} width={1200}
            footer={<><span className="text-muted mr-auto">{li.range?.count ?? 0} of {li.page_total} pages in this portfolio{li.range?.range ? `, numbered ${li.range.range}` : ""}. Only this portfolio changes; the project PDF, its versions and other portfolios stay as they are.</span>
              <button className="btn" disabled={!port.undo} onClick={() => call(api.post(`/pf/portfolios/${id}/undo`))}>Undo</button>
              <button className="btn" disabled={!port.redo} onClick={() => call(api.post(`/pf/portfolios/${id}/redo`))}>Redo</button>
              <button className="btn" disabled={!ts.some((t) => t.removed)} onClick={() => pageOp(it.id, "restore_all")}>Restore all</button>
              <button className="btn-primary" onClick={() => setManage(null)}>Done</button></>}>
            <div className="flex flex-wrap gap-3 max-h-[68vh] overflow-auto p-1">{ts.map((t) => tileView(t, it, true))}</div>
          </Modal>
        );
      })()}
      {viewer && vIndex >= 0 && viewerPages[vIndex] && (
        <PageViewer pages={viewerPages} index={vIndex} onIndex={(i) => setViewer(viewerPages[i].key)} onClose={() => setViewer(null)}
          actions={(vp) => {
            const [iid, s] = vp.key.split(":");
            if (s.startsWith("p")) return null;
            return vp.excluded
              ? <button className="h-7 px-2 rounded bg-white text-ink text-[12px]" onClick={() => pageOp(Number(iid), "restore", [Number(s)])}>Restore in this portfolio</button>
              : <button className="h-7 px-2 rounded bg-[#a8432f] text-white text-[12px]" aria-label="Remove from this portfolio" title="The project PDF and other portfolios are not changed" onClick={() => pageOp(Number(iid), "remove", [Number(s)])}>Remove from this portfolio</button>;
          }} />
      )}
    </div>
  );
}

/** The sections in order, the portfolio's own fields and its saved versions. */
function StructurePanel({ port, lay, sel, setSel, call }: { port: any; lay: Layout; sel: number | null; setSel: (s: number | null) => void; call: (p: Promise<unknown>) => void }) {
  const id = port.id;
  return (
    <div>
      <div className="flex flex-wrap gap-1 mb-2">
        {["atlas", "blank", "toc"].map((k) => <button key={k} className="btn !h-7" onClick={() => call(api.post(`/pf/portfolios/${id}/items`, { kind: k, before: sel || undefined }))}><Icon name="plus" size={11} /> {KIND_LABEL[k]}</button>)}
      </div>
      <p className="text-muted text-[11px] mb-2">New sections go before the chosen one. Projects come from Project selection, covers and additional pages from their groups.</p>
      <ol className="text-[12px] mb-3">
        {(port.items as Item[]).map((it, k) => {
          const li = lay.items.find((x) => x.id === it.id);
          return <li key={it.id}><button className={"w-full flex gap-2 py-1 px-1 text-left border-b border-line hover:bg-wash " + (sel === it.id ? "bg-wash" : "")} onClick={() => setSel(it.id)}>
            <span className="font-mono text-muted w-5">{k + 1}</span><span className="flex-1 truncate">{li?.label || KIND_LABEL[it.kind]}</span>
            <span className="font-mono text-[10.5px] text-muted">{li?.range?.range || ""}</span></button></li>;
        })}
      </ol>
      <PortfolioPanel port={port} reload={() => call(Promise.resolve())} />
      <details className="mt-3"><summary className="cursor-pointer label">Saved versions of this portfolio</summary><div className="mt-2"><HistoryPanel port={port} reload={() => call(Promise.resolve())} /></div></details>
    </div>
  );
}

/** Front and back cover of this portfolio, chosen from the cover library, and the text fields covers use. */
function CoversPanel({ port, call, reload }: { port: any; call: (p: Promise<unknown>) => void; reload: () => void }) {
  const { fail } = useApp();
  const { data } = useCoverLibrary(true);   // archived covers stay listed only when this portfolio already uses one
  const all = data?.covers || [];
  const set = (b: any) => api.patch(`/pf/portfolios/${port.id}`, b).then(reload).catch(fail);
  const cf = port.settings.cover_fields;
  const itemOf = (k: string) => (port.items as Item[]).find((x) => x.kind === k);
  const applySet = async (sid: number) => {
    const s = data?.sets.find((x) => x.id === sid);
    if (!s) return;
    for (const [k, ref] of [["cover_front", s.front_id], ["cover_back", s.back_id]] as const) {
      let it = itemOf(k);
      if (!it) it = (await api.post<any>(`/pf/portfolios/${port.id}/items`, { kind: k }).catch(fail))?.items?.find((x: Item) => x.kind === k);
      if (it) await api.patch(`/pf/items/${it.id}`, { ref_id: ref }).catch(fail);
    }
    reload();
  };
  const fi = itemOf("cover_front"), bi = itemOf("cover_back");
  const curSet = data?.sets.find((s) => s.front_id === (fi?.ref_id ?? null) && s.back_id === (bi?.ref_id ?? null));
  return (
    <div>
      <Row label="Matching set"><select className="input" value={curSet?.id || ""} onChange={(e) => Number(e.target.value) && applySet(Number(e.target.value))}>
        <option value="">{curSet ? "" : "Choose a front and back cover set…"}</option>{(data?.sets || []).filter((s) => !s.archived_at || s.id === curSet?.id).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></Row>
      {(["cover_front", "cover_back"] as const).map((k) => {
        const it = itemOf(k);
        const fits = all.filter((c) => (k === "cover_front" ? c.side !== "back" : c.side !== "front") && (!c.info.archived_at || c.id === it?.ref_id));
        const chosen = all.find((c) => c.id === it?.ref_id);
        const warn = fitWarning(chosen, port.settings.page);
        return <Row key={k} label={KIND_LABEL[k]}>{it
          ? <div>
              <select className="input" value={it.ref_id || ""} onChange={(e) => call(api.patch(`/pf/items/${it.id}`, { ref_id: Number(e.target.value) || null }))}>
                <option value="">Not chosen (empty page)</option>{fits.map((c) => <option key={c.id} value={c.id}>{c.name}{c.info.version_label ? ` (${c.info.version_label})` : ""}</option>)}</select>
              {chosen && <div className="mt-1 border border-line bg-white w-40"><PageImg url={`/api/pf/covers/${chosen.id}/preview.pdf?portfolio=${port.id}`} page={chosen.kind === "pdf" ? chosen.page || 0 : 0} width={320} /></div>}
              {warn && <p className="text-accent2 text-[11px] mt-1">{warn}</p>}
              {chosen?.info.notes.map((n) => <p key={n} className="text-muted text-[11px]">{n}</p>)}
            </div>
          : <button className="btn" onClick={() => call(api.post(`/pf/portfolios/${port.id}/items`, { kind: k }))}><Icon name="plus" size={11} /> Add</button>}</Row>;
      })}
      <a className="btn mt-1" href={href("portfolio/covers")}>Cover library</a>
      <details className="mt-3"><summary className="cursor-pointer label">Text fields for designed covers</summary>
        {(["name", "title", "subtitle", "years", "contact", "category", "destination"] as const).map((k) => (
          <Row key={k} label={k}><Inline label={k} value={cf[k] || ""} onSave={(v) => set({ settings: { cover_fields: { [k]: v } } })} placeholder={k === "title" ? port.name : "—"} /></Row>
        ))}
      </details>
    </div>
  );
}

/** The library of additional pages (CV, statements, dividers…), each inserted with one click. */
function ExtrasPanel({ port, sel, call }: { port: any; sel: number | null; call: (p: Promise<unknown>) => void }) {
  const { fail } = useApp();
  const [ex, setEx] = useState<any[] | null>(null);
  useEffect(() => { api.get<any[]>("/pf/extras").then(setEx).catch(fail); }, []);
  const used = new Set((port.items as Item[]).filter((i) => i.kind === "extra").map((i) => i.ref_id));
  return (
    <div>
      {ex === null && <p className="text-muted">Loading…</p>}
      {ex?.length === 0 && <p className="text-muted text-[12px]">The library is empty. Add pages in the Design Library.</p>}
      {ex?.map((e) => (
        <div key={e.id} className="flex items-center gap-2 py-1 border-b border-line text-[12px]">
          <span className="flex-1 truncate">{e.name}{e.version_label ? ` (${e.version_label})` : ""}</span>
          {used.has(e.id) && <span className="chip">in portfolio</span>}
          <button className="btn-ghost !h-6" onClick={() => call(api.post(`/pf/portfolios/${port.id}/items`, { kind: "extra", ref_id: e.id, before: sel || undefined }))}>Insert</button>
        </div>
      ))}
      <p className="text-muted text-[11px] mt-1">Inserted before the chosen section, else before the back cover.</p>
      <a className="btn mt-1" href={href("portfolio/pages")}>Additional pages library</a>
    </div>
  );
}

function LibraryPanel({ onAdd, drag }: { onAdd: (vid: number) => void; drag: React.MutableRefObject<any> }) {
  const { fail } = useApp();
  const [q, setQ] = useState("");
  const [ctx, setCtx] = useState("");
  const [list, setList] = useState<PfProject[]>([]);
  const [open, setOpen] = useState<number | null>(null);
  const [detail, setDetail] = useState<PfProject | null>(null);
  useEffect(() => { api.get("/pf/projects", { q, context: ctx, sort: "id" }).then((r: any) => setList(r.items)).catch(fail); }, [q, ctx]);
  useEffect(() => { if (open) api.get<PfProject>(`/pf/projects/${open}`).then(setDetail).catch(fail); }, [open]);
  return (
    <div className="overflow-auto p-3">
      <div className="label mb-1">Project Library</div>
      <input className="input mb-1" placeholder="Search" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search projects" />
      <select className="input mb-2" value={ctx} onChange={(e) => setCtx(e.target.value)} aria-label="Context"><option value="">Every context</option>{CONTEXTS.map(([n]) => <option key={n}>{n}</option>)}</select>
      {list.map((p) => (
        <div key={p.id} className="border-b border-line">
          <button className="w-full flex items-center gap-1.5 py-1 text-left" onClick={() => setOpen(open === p.id ? null : p.id)}>
            <Marker p={p} /><span className="font-mono text-[10.5px] text-muted w-8">{p.atlas_id}</span><span className="truncate flex-1">{p.name}</span>
            <span className="text-muted text-[10.5px]">{p.n_versions}</span>
          </button>
          {open === p.id && detail?.id === p.id && (
            <div className="pb-2 pl-4">
              <div className="text-muted text-[11px] mb-1">{years(p)} · {p.typology || "—"}</div>
              {detail.versions!.length === 0 && <div className="text-muted text-[11px]">No version yet. <a className="underline" href={href("portfolio/library/" + p.id)}>Add a file</a></div>}
              {detail.versions!.map((v) => (
                <div key={v.id} className="flex items-center gap-1 py-0.5 text-[12px] cursor-grab" draggable onDragStart={() => { drag.current = { type: "version", id: v.id }; }}>
                  <span className="flex-1 truncate">{v.name}{v.state !== "ok" ? " (changed)" : ""}</span>
                  <button className="btn-ghost !h-6" onClick={() => onAdd(v.id)}>Add</button>
                </div>
              ))}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="grid grid-cols-[110px_1fr] gap-2 items-center py-1 text-[12px]"><span className="label">{label}</span><span className="min-w-0">{children}</span></label>;
}

function ColorChoice({ value, onChange, inherit }: { value: string; onChange: (v: string) => void; inherit?: boolean }) {
  const mode = !value ? "" : value === "auto" ? "auto" : value.toUpperCase() === "#1A1A1A" ? "black" : value.toUpperCase() === "#FFFFFF" ? "white" : "custom";
  return (
    <div className="flex items-center gap-1">
      <select className="input" value={mode} onChange={(e) => {
        const m = e.target.value;
        onChange(m === "" ? "" : m === "auto" ? "auto" : m === "black" ? "#1A1A1A" : m === "white" ? "#FFFFFF" : (value && value.startsWith("#") ? value : "#C0392B"));
      }}>
        {inherit && <option value="">As the portfolio</option>}
        <option value="auto">Automatic (contrast)</option><option value="black">Black</option><option value="white">White</option><option value="custom">Custom</option>
      </select>
      {mode === "custom" && <input type="color" value={value} onChange={(e) => onChange(e.target.value)} />}
    </div>
  );
}

function ItemPanel({ it, li, reload }: { it: Item; li?: Item; reload: () => void }) {
  const { fail } = useApp();
  const [versions, setVersions] = useState<any[]>([]);
  const [covers, setCovers] = useState<any[]>([]);
  const [range, setRange] = useState("");
  useEffect(() => { if (it.kind.startsWith("cover")) api.get<any[]>("/pf/covers").then(setCovers).catch(fail); }, [it.id]);
  useEffect(() => {
    const projectId = (li?.project as any)?.id;
    if (it.kind === "project" && projectId) api.get<PfProject>(`/pf/projects/${projectId}`).then((d) => setVersions(d.versions!)).catch(fail);
  }, [it.id, it.version_id]);
  const opt = (o: Record<string, any>) => api.patch(`/pf/items/${it.id}`, { options: o }).then(reload).catch(fail);
  const o = it.options || {};
  const applyRange = () => {
    const out: any[] = [];
    for (const part of range.split(",")) {
      const m = part.trim().match(/^(\d+)(?:\s*[-–]\s*(\d+))?$/);
      if (!m) continue;
      for (let i = Number(m[1]); i <= Number(m[2] || m[1]); i++) out.push({ page: i - 1, rotate: 0 });
    }
    api.patch(`/pf/items/${it.id}`, { pages: out.length ? out : null }).then(reload).catch(fail);
  };
  return (
    <div>
      <div className="label text-ink mb-2">{KIND_LABEL[it.kind]} · {li?.label}</div>
      {it.kind === "project" && (
        <>
          <Row label="Version"><select className="input" value={it.version_id || ""} onChange={(e) => e.target.value && api.patch(`/pf/items/${it.id}`, { version_id: Number(e.target.value) }).then(reload).catch(fail)}>
            {!it.version_id && <option value="">{versions.length ? "Choose a version…" : "No version yet"}</option>}
            {versions.map((v: any) => <option key={v.id} value={v.id}>{v.name}{v.source_label ? ` · ${v.source_label}` : ""}</option>)}</select></Row>
          {li?.page_total ? <p className="text-[12px] mb-2">{li.range?.count ?? 0} of {li.page_total} pages in this portfolio. Remove, restore or reorder them on the pages in the centre, or with "Manage pages".</p> : null}
          <details className="mb-2"><summary className="cursor-pointer label">Advanced: placement, page list, printed numbers</summary>
          <Row label="Pages here"><div className="flex gap-1"><input className="input" placeholder={it.pages ? `${it.pages.length} chosen` : "the version's pages"} value={range} onChange={(e) => setRange(e.target.value)} /><button className="btn" onClick={applyRange}>Set</button></div></Row>
          <p className="text-muted text-[11px] mb-2">Pages of the source PDF, e.g. 1-4, 7. Empty uses the version's own selection. Only this portfolio changes. Replaces this portfolio's page list, removed pages included.</p>
          <Row label="Placement"><select className="input" value={o.fit || "fit"} onChange={(e) => opt({ fit: e.target.value })}>
            <option value="fit">Fit proportionally</option><option value="center">Centre without scaling</option><option value="fill">Fill and crop</option><option value="custom">Custom scale and position</option></select></Row>
          {o.fit === "custom" && <>
            <Row label="Scale"><input className="input" type="number" step="0.05" defaultValue={o.scale || 1} onBlur={(e) => opt({ scale: Number(e.target.value) })} /></Row>
            <Row label="Offset mm"><div className="flex gap-1"><input className="input" type="number" defaultValue={o.dx_mm || 0} onBlur={(e) => opt({ dx_mm: Number(e.target.value) })} /><input className="input" type="number" defaultValue={o.dy_mm || 0} onBlur={(e) => opt({ dy_mm: Number(e.target.value) })} /></div></Row>
          </>}
          <Row label="Background"><input type="color" value={o.background || "#ffffff"} onChange={(e) => opt({ background: e.target.value })} /></Row>
          <Row label="New spread"><input type="checkbox" checked={!!o.new_spread} onChange={(e) => opt({ new_spread: e.target.checked || null })} /></Row>
          <Row label="Start on right"><input type="checkbox" checked={!!o.start_right} onChange={(e) => opt({ start_right: e.target.checked || null })} /></Row>
          <Row label="Pages alone"><label className="flex items-center gap-1"><input type="checkbox" checked={!!o.spread_alone} onChange={(e) => opt({ spread_alone: e.target.checked || null })} /> not paired in spreads</label></Row>
          <div className="label mt-3 mb-1">Mask printed numbers</div>
          <p className="text-muted text-[11px] mb-1">Covers page numbers that are already printed in the source pages. The source files are not changed.</p>
          <div className="flex flex-wrap gap-2 text-[12px] mb-1">
            {(["bottom-left", "bottom-right", "top-left", "top-right"] as const).map((c) => {
              const m = o.mask || { corners: [], w_mm: 70, h_mm: 10, inset_mm: 0, color: "auto" };
              const on = (m.corners || []).includes(c);
              return <label key={c} className="flex items-center gap-1"><input type="checkbox" checked={on}
                onChange={(e) => { const corners = e.target.checked ? [...(m.corners || []), c] : (m.corners || []).filter((x: string) => x !== c);
                  opt({ mask: corners.length ? { ...m, corners } : null }); }} />{c.replace("-", " ")}</label>;
            })}
          </div>
          {o.mask && <>
            <Row label="Size mm"><div className="flex gap-1"><input className="input" type="number" defaultValue={o.mask.w_mm} onBlur={(e) => opt({ mask: { ...o.mask, w_mm: Number(e.target.value) } })} />
              <input className="input" type="number" defaultValue={o.mask.h_mm} onBlur={(e) => opt({ mask: { ...o.mask, h_mm: Number(e.target.value) } })} /></div></Row>
            <Row label="Colour"><div className="flex items-center gap-2"><label className="flex items-center gap-1"><input type="checkbox" checked={o.mask.color === "auto"} onChange={(e) => opt({ mask: { ...o.mask, color: e.target.checked ? "auto" : "#FFFFFF" } })} /> page's own</label>
              {o.mask.color !== "auto" && <input type="color" value={o.mask.color} onChange={(e) => opt({ mask: { ...o.mask, color: e.target.value } })} />}</div></Row>
            <Row label="Where"><label className="flex items-center gap-1"><input type="checkbox" checked={o.mask.only_numbered !== false} onChange={(e) => opt({ mask: { ...o.mask, only_numbered: e.target.checked } })} /> only pages with a printed number in the box</label></Row>
          </>}
          </details>
        </>
      )}
      {it.kind.startsWith("cover") && (
        <Row label="Cover"><select className="input" value={it.ref_id || ""} onChange={(e) => api.patch(`/pf/items/${it.id}`, { ref_id: Number(e.target.value) || null }).then(reload).catch(fail)}>
          <option value="">Not chosen</option>{covers.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></Row>
      )}
      {it.kind === "blank" && <Row label="Pages"><input className="input" type="number" min={1} defaultValue={o.count || 1} onBlur={(e) => opt({ count: Number(e.target.value) })} /></Row>}
      <div className="label mt-3 mb-1">Numbering of this section</div>
      <Row label="Numbers"><select className="input" value={o.numbering || ""} onChange={(e) => opt({ numbering: e.target.value || null })}>
        <option value="">Automatic</option><option value="auto">Shown</option><option value="hidden">Counted, not shown</option><option value="none">Not counted</option></select></Row>
      <Row label="Start at"><input className="input" type="number" placeholder="continue" defaultValue={o.start_number ?? ""} onBlur={(e) => opt({ start_number: e.target.value === "" ? null : Number(e.target.value) })} /></Row>
      <Row label="Style"><select className="input" value={o.style || ""} onChange={(e) => opt({ style: e.target.value || null })}>
        <option value="">Continue</option><option value="arabic">1, 2, 3</option><option value="roman_lower">i, ii, iii</option><option value="roman_upper">I, II, III</option></select></Row>
      <Row label="Prefix"><input className="input" defaultValue={o.prefix ?? ""} placeholder="continue" onBlur={(e) => opt({ prefix: e.target.value === "" ? null : e.target.value })} /></Row>
      <Row label="Hide on pages"><input className="input" placeholder="e.g. 1, 3 (pages of this section)" defaultValue={(o.hide_pages || []).map((k: number) => k + 1).join(", ")}
        onBlur={(e) => opt({ hide_pages: e.target.value.split(",").map((x) => Number(x.trim()) - 1).filter((x) => x >= 0) })} /></Row>
      <Row label="Number colour"><ColorChoice value={o.number_color || ""} inherit onChange={(v) => opt({ number_color: v || null })} /></Row>
      {li && (li.range?.count || 0) > 0 && (li.range?.count || 0) <= 40 && (
        <details className="mb-2 text-[12px]"><summary className="cursor-pointer text-muted">Colour of single pages</summary>
          {Array.from({ length: li.range!.count }, (_, k) => (
            <div key={k} className="flex items-center gap-2 py-0.5"><span className="w-16 text-muted">Page {k + 1}</span>
              <ColorChoice value={(o.page_number_colors || {})[String(k)] || ""} inherit onChange={(v) => {
                const cur = { ...(o.page_number_colors || {}) }; if (v) cur[String(k)] = v; else delete cur[String(k)];
                opt({ page_number_colors: Object.keys(cur).length ? cur : null }); }} /></div>))}
        </details>)}
      <Row label="In portfolio"><input type="checkbox" checked={o.visible !== false} onChange={(e) => opt({ visible: e.target.checked ? null : false })} /></Row>
      {li?.range?.range && <p className="text-muted text-[11px] mt-2">Physical pages {(li.range.physical_start ?? 0) + 1}–{(li.range.physical_end ?? 0) + 1}, shown as {li.range.range}.</p>}
    </div>
  );
}

function PortfolioPanel({ port, reload }: { port: any; reload: () => void }) {
  const { fail } = useApp();
  const set = (b: any) => api.patch(`/pf/portfolios/${port.id}`, b).then(reload).catch(fail);
  return (
    <div>
      <div className="label text-ink mb-2">Portfolio</div>
      <Row label="Recipient"><Inline label="Recipient" value={port.recipient} onSave={(v) => set({ recipient: v })} placeholder="—" /></Row>
      <Row label="Purpose"><Inline label="Purpose" value={port.purpose} onSave={(v) => set({ purpose: v })} placeholder="—" /></Row>
      <Row label="Description"><Inline multiline label="Description" value={port.description} onSave={(v) => set({ description: v })} placeholder="—" /></Row>
      <Row label="Page mm"><div className="flex gap-1">
        <input className="input" type="number" defaultValue={port.settings.page.w_mm} onBlur={(e) => set({ settings: { page: { w_mm: Number(e.target.value) } } })} />
        <input className="input" type="number" defaultValue={port.settings.page.h_mm} onBlur={(e) => set({ settings: { page: { h_mm: Number(e.target.value) } } })} /></div></Row>
      <Row label="Spreads"><label className="flex items-center gap-1"><input type="checkbox" checked={port.settings.spreads.projects_new_spread} onChange={(e) => set({ settings: { spreads: { projects_new_spread: e.target.checked } } })} /> projects start on a new spread</label></Row>
      <Row label="Covers in spread PDF"><select className="input" value={port.settings.spreads.cover_mode} onChange={(e) => set({ settings: { spreads: { cover_mode: e.target.value } } })}>
        <option value="single">On their own page</option><option value="sheet">On a spread-size sheet</option></select></Row>
      <p className="text-muted text-[11px]">Select a section in the centre to edit it.</p>
    </div>
  );
}

function NumberPanel({ port, reload, lay }: { port: any; reload: () => void; lay: Layout }) {
  const { fail } = useApp();
  const [fonts, setFonts] = useState<{ postscript: string; family: string; style: string }[]>([]);
  useEffect(() => { api.get<any>("/pf/fonts").then((r) => setFonts(r.fonts)).catch(fail); }, []);
  const nb = port.settings.numbering;
  const set = (b: any) => api.patch(`/pf/portfolios/${port.id}`, { settings: { numbering: b } }).then(reload).catch(fail);
  const sample = lay.pages.find((p) => p.label) || null;
  const W = port.settings.page.w_mm, H = port.settings.page.h_mm;
  const pos = (side: "left" | "right") => {
    const s = { ...nb, ...(nb[side] || {}) };
    if (s.position === "custom" && s.x_mm != null) return { x: s.x_mm, y: s.y_mm, a: "middle" };
    const [v, h] = s.position.split("-");
    const y = v === "bottom" ? H - s.dy_mm : s.dy_mm + s.size_pt / 2.83;
    let x = h === "center" ? W / 2 : ((h === "outside") === (side === "left") ? s.dx_mm : W - s.dx_mm);
    const a = h === "center" ? "middle" : ((h === "outside") === (side === "left") ? "start" : "end");
    return { x, y, a };
  };
  return (
    <div>
      <div className="label text-ink mb-2">Page numbers</div>
      <svg viewBox={`0 0 ${W * 2} ${H}`} className="w-full border border-line bg-white mb-2" data-note="colour shown dark when automatic">
        <line x1={W} y1={0} x2={W} y2={H} stroke="#ccc" strokeWidth={0.6} />
        {(["left", "right"] as const).map((side, i) => {
          const p = pos(side);
          const s = { ...nb, ...(nb[side] || {}) };
          return <text key={side} x={p.x + i * W} y={p.y} fontSize={s.size_pt * 0.3528 * 3} textAnchor={p.a as any} fill={s.color === "auto" ? s.dark : s.color} opacity={s.opacity} fontFamily={s.font}>{sample?.label || "04"}</text>;
        })}
      </svg>
      <p className="text-muted text-[11px] mb-2">Preview of a left and a right page (numbers drawn three times larger). The export uses the installed font itself.</p>
      <Row label="Start"><input className="input" type="number" defaultValue={nb.start} onBlur={(e) => set({ start: Number(e.target.value) })} /></Row>
      <Row label="Style"><select className="input" value={nb.style} onChange={(e) => set({ style: e.target.value })}><option value="arabic">1, 2, 3</option><option value="roman_lower">i, ii, iii</option><option value="roman_upper">I, II, III</option></select></Row>
      <Row label="Leading zeros"><input className="input" type="number" min={0} max={4} defaultValue={nb.zeros} onBlur={(e) => set({ zeros: Number(e.target.value) })} /></Row>
      <Row label="Prefix"><input className="input" defaultValue={nb.prefix} onBlur={(e) => set({ prefix: e.target.value })} /></Row>
      <Row label="Covers"><label className="flex items-center gap-1"><input type="checkbox" checked={nb.count_covers} onChange={(e) => set({ count_covers: e.target.checked })} /> count the covers (the front cover is page 1, its number not shown)</label></Row>
      <Row label="Blank pages"><label className="flex items-center gap-1"><input type="checkbox" checked={nb.number_blank_pages} onChange={(e) => set({ number_blank_pages: e.target.checked })} /> show numbers on them</label></Row>
      <Row label="Font"><select className="input" value={nb.font} onChange={(e) => set({ font: e.target.value })}>{fonts.map((f) => <option key={f.postscript} value={f.postscript}>{f.family} {f.style}</option>)}</select></Row>
      <Row label="Size pt"><input className="input" type="number" step="0.5" defaultValue={nb.size_pt} onBlur={(e) => set({ size_pt: Number(e.target.value) })} /></Row>
      <Row label="Colour"><ColorChoice value={nb.color} onChange={(v) => set({ color: v })} /></Row>
      <p className="text-muted text-[11px] mb-1">Automatic measures the page behind each number and takes the dark or the light colour, whichever reads better.</p>
      <Row label="Dark, light"><div className="flex gap-2"><input type="color" value={nb.dark} onChange={(e) => set({ dark: e.target.value })} /><input type="color" value={nb.light} onChange={(e) => set({ light: e.target.value })} /></div></Row>
      <Row label="Plate behind"><select className="input" value={nb.plate} onChange={(e) => set({ plate: e.target.value })}>
        <option value="auto">Only where the background is busy</option><option value="always">Always</option><option value="off">Never</option></select></Row>
      <Row label="Opacity"><input type="range" min={0.1} max={1} step={0.05} value={nb.opacity} onChange={(e) => set({ opacity: Number(e.target.value) })} /></Row>
      <Row label="Position"><select className="input" value={nb.position} onChange={(e) => set({ position: e.target.value })}>
        {["bottom-outside", "bottom-inside", "bottom-center", "bottom-left", "bottom-right", "top-outside", "top-inside", "top-center", "top-left", "top-right", "custom"].map((p) => <option key={p} value={p}>{p.replace("-", " ")}</option>)}</select></Row>
      {nb.position === "custom"
        ? <Row label="x, y mm"><div className="flex gap-1"><input className="input" type="number" defaultValue={nb.x_mm ?? 400} onBlur={(e) => set({ x_mm: Number(e.target.value) })} /><input className="input" type="number" defaultValue={nb.y_mm ?? 287} onBlur={(e) => set({ y_mm: Number(e.target.value) })} /></div></Row>
        : <Row label="Offsets mm"><div className="flex gap-1"><input className="input" type="number" defaultValue={nb.dx_mm} onBlur={(e) => set({ dx_mm: Number(e.target.value) })} /><input className="input" type="number" defaultValue={nb.dy_mm} onBlur={(e) => set({ dy_mm: Number(e.target.value) })} /></div></Row>}
      <Row label="Right pages"><select className="input" value={nb.right?.position || ""} onChange={(e) => set({ right: e.target.value ? { position: e.target.value } : {} })}>
        <option value="">Same as above</option>{["bottom-outside", "bottom-inside", "bottom-center", "top-outside", "top-inside", "top-center"].map((p) => <option key={p} value={p}>{p.replace("-", " ")}</option>)}</select></Row>
    </div>
  );
}

function AtlasPanel({ port, reload }: { port: any; reload: () => void }) {
  const { fail } = useApp();
  const a = port.settings.atlas;
  const set = (b: any) => api.patch(`/pf/portfolios/${port.id}`, { settings: { atlas: b } }).then(reload).catch(fail);
  const opt = (k: string, label: string) => <label className="flex items-center gap-2 py-1 text-[12px]"><input type="checkbox" checked={!!a[k]} onChange={(e) => set({ [k]: e.target.checked })} />{label}</label>;
  return (
    <div>
      <div className="label text-ink mb-2">Project Atlas in this portfolio</div>
      <p className="text-muted text-[11.5px] mb-2">The approved Atlas stays as it is. For the projects in this portfolio:</p>
      {opt("box", "Grey band behind the row")}
      {opt("ring", "Round outline around the symbol")}
      <div className="label mt-3 mb-1">Type of the selected projects</div>
      <p className="text-muted text-[11px] mb-1">Same family as the approved Content (Helvetica Neue, Menlo for ID, years and pages). Recommended: only the name a little larger and bold.</p>
      <Row label="Name pt"><input key={"n" + a.selected_pt?.name} className="input" type="number" step="0.1" defaultValue={a.selected_pt?.name ?? 8.2} onBlur={(e) => set({ selected_pt: { ...a.selected_pt, name: Number(e.target.value) } })} /></Row>
      <Row label="Name weight"><select className="input" value={a.selected_weight || "bold"} onChange={(e) => set({ selected_weight: e.target.value })}><option value="regular">Regular</option><option value="medium">Medium</option><option value="bold">Bold</option></select></Row>
      <Row label="Page pt"><input key={"p" + a.selected_pt?.page} className="input" type="number" step="0.1" defaultValue={a.selected_pt?.page ?? 6.8} onBlur={(e) => set({ selected_pt: { ...a.selected_pt, page: Number(e.target.value) } })} /></Row>
      <button className="btn mb-2" title="Name 8.2 pt bold; typology, ID and years as in the master; page 6.8 pt"
        onClick={() => set({ selected_pt: { name: 8.2, typology: null, id: null, years: null, page: 6.8 }, selected_weight: "bold", others_pt: null })}>Use the recommended type</button>
      <details className="mb-2"><summary className="cursor-pointer label">Advanced type</summary>
        {(["typology", "id", "years"] as const).map((k) => (
          <Row key={k} label={`${k === "id" ? "ID" : k[0].toUpperCase() + k.slice(1)} pt`}><input key={k + a.selected_pt?.[k]} className="input" type="number" step="0.1" placeholder="as the master row" defaultValue={a.selected_pt?.[k] ?? ""}
            onBlur={(e) => set({ selected_pt: { ...a.selected_pt, [k]: e.target.value === "" ? null : Number(e.target.value) } })} /></Row>))}
        <Row label="Others"><label className="flex items-center gap-1"><input type="checkbox" checked={!!a.others_pt} onChange={(e) => set({ others_pt: e.target.checked ? { name: 7.4 } : null })} /> own name size for projects not selected</label></Row>
        {a.others_pt && <Row label="Others pt"><input className="input" type="number" step="0.1" defaultValue={a.others_pt.name} onBlur={(e) => set({ others_pt: { ...a.others_pt, name: Number(e.target.value) } })} /></Row>}
        {opt("bold", "Name in bold over the master (older style)")}
        {opt("strand", "Stronger strand")}
        {opt("page_highlight", "Page range in bold")}
        {opt("dim", "Dim the names of projects not in this portfolio")}
        {opt("dim_strands", "Dim the strands of projects not in this portfolio")}
      </details>
      <Row label="Band"><div className="flex items-center gap-2"><input type="color" value={a.box_color || "#8A867E"} onChange={(e) => set({ box_color: e.target.value })} />
        <input type="range" min={0.05} max={0.5} step={0.01} value={a.box_opacity ?? 0.2} onChange={(e) => set({ box_opacity: Number(e.target.value) })} /></div></Row>
      <div className="label mt-3 mb-1">Preview</div>
      <img key={JSON.stringify(a) + (port.updated_at || "")} src={`/api/pf/portfolios/${port.id}/atlas.png?page=1&dpi=45&v=${encodeURIComponent((port.updated_at || "") + JSON.stringify(a))}`} className="w-full border border-line bg-white" alt="Right page of the Atlas" />
      <StylePresets port={port} reload={reload} />
      <a className="btn mt-2" href={`/api/pf/portfolios/${port.id}/atlas.pdf`} target="_blank" rel="noreferrer">Open this Atlas (PDF)</a>
      <a className="btn mt-2 ml-1" href={href("portfolio/atlas")}>Master and checks</a>
    </div>
  );
}

function StylePresets({ port, reload }: { port: any; reload: () => void }) {
  const { fail, prompt } = useApp();
  const [styles, setStyles] = useState<any[]>([]);
  useEffect(() => { api.get<any>("/pf/styles").then((r) => setStyles(r.styles)).catch(fail); }, []);
  return (
    <div className="mt-3">
      <div className="label mb-1">Saved styles (page numbers and Atlas)</div>
      <div className="flex flex-wrap gap-1">
        {styles.map((st) => <span key={st.name} className="chip flex items-center gap-1">
          <button className="hover:underline" onClick={() => api.post(`/pf/portfolios/${port.id}/style`, { name: st.name }).then(reload).catch(fail)}>{st.name}</button>
          <button className="text-muted" title="Delete this style" onClick={() => api.del<any>(`/pf/styles/${encodeURIComponent(st.name)}`).then((r) => setStyles(r.styles)).catch(fail)}>×</button></span>)}
        <button className="btn" onClick={async () => { const n = await prompt({ title: "Save style", label: "Name", confirm: "Save" });
          if (n?.trim()) api.post<any>("/pf/styles", { name: n, portfolio_id: port.id }).then((r) => setStyles(r.styles)).catch(fail); }}>Save current</button>
      </div>
    </div>
  );
}

function HistoryPanel({ port, reload }: { port: any; reload: () => void }) {
  const { fail, prompt, confirm } = useApp();
  const [cmp, setCmp] = useState<any>(null);
  const save = async () => { const n = await prompt({ title: "Save a named version of this portfolio", label: "Name" }); if (n !== null) api.post(`/pf/portfolios/${port.id}/revisions`, { name: n }).then(reload).catch(fail); };
  return (
    <div>
      <div className="flex items-center justify-between mb-2"><div className="label text-ink">Saved versions</div><button className="btn" onClick={save}>Save version</button></div>
      {port.revisions.length === 0 && <p className="text-muted text-[12px]">None yet. Every export also saves one.</p>}
      {port.revisions.map((r: any) => (
        <div key={r.id} className="py-1.5 border-b border-line text-[12px]">
          <div className="flex items-center gap-1"><span className="flex-1 truncate">{r.name}</span><span className="text-muted font-mono">{r.pages} p.</span></div>
          <div className="flex gap-1 mt-0.5">
            <button className="btn-ghost !h-6" onClick={() => api.get(`/pf/portfolios/${port.id}/compare`, { a: r.id, b: "current" }).then(setCmp).catch(fail)}>Compare</button>
            <button className="btn-ghost !h-6" onClick={async () => { if (await confirm({ title: `Restore "${r.name}"?`, body: "The current arrangement is saved first, so this can be undone." })) api.post(`/pf/revisions/${r.id}/restore`).then(reload).catch(fail); }}>Restore</button>
            <button className="btn-ghost !h-6" onClick={() => api.post<any>(`/pf/revisions/${r.id}/duplicate`).then((p) => nav("portfolio/portfolios/" + p.id)).catch(fail)}>Duplicate</button>
          </div>
        </div>
      ))}
      {cmp && (
        <div className="mt-3 border border-line p-2 text-[12px]">
          <div className="label mb-1">{cmp.a} → {cmp.b}</div>
          <div>Pages: {cmp.pages_a} → {cmp.pages_b}</div>
          {cmp.only_in_a.length > 0 && <div>Removed since: {cmp.only_in_a.join(", ")}</div>}
          {cmp.only_in_b.length > 0 && <div>Added since: {cmp.only_in_b.join(", ")}</div>}
          {cmp.changed.map((c: any) => <div key={c.atlas_id}>{c.atlas_id}: {c.a.range} → {c.b.range}{c.a.version !== c.b.version ? ` (version ${c.a.version} → ${c.b.version})` : ""}</div>)}
        </div>
      )}
    </div>
  );
}
