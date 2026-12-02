// Research Library: catalogue (table, list, gallery), original folder structure, and saved quotations.
// All filters live in the URL so that a view can be bookmarked and the Back button works.
import { useEffect, useMemo, useRef, useState } from "react";
import { api, cite, docTitle, fmtDate, IMAGE_EXT, pagePlace, READING_LABEL, TYPE_LABEL, type Annotation, type Doc } from "../api";
import { href, nav, useApp, useUi } from "../store";
import { download, Empty, ErrorNote, Field, Icon, IconBtn, Menu, Modal, PageHeader, SidePanel, useDebounced, useLoad } from "../ui";
import { cover, fileUrl } from "../pdf";
import DocDetail, { ProvBadge } from "./DocDetail";
import { Duplicates, Passages, Quotes } from "./Evidence";

interface Facets {
  types: { k: string; n: number }[]; reading: { k: string; n: number }[]; exts: { k: string; n: number }[];
  total: number; missing: number; errors: number; duplicates: number; unsupported: number; excluded: number; favorites: number;
}
const FILTER_KEYS = ["q", "type", "reading", "ext", "folder", "prefix", "fav", "project", "collection", "tag", "year_from", "year_to", "state"];
const PAGE = 200;

export default function Library() {
  const { route, boot } = useApp();
  const q = route.query;
  const mode = q.mode === "folders" || q.mode === "quotes" || q.mode === "passages" || q.mode === "duplicates" ? q.mode : "docs";
  const setQ = (patch: Record<string, unknown>, replace = false) => nav("library", { ...q, ...patch }, replace);
  const [modal, setModal] = useState<null | "add" | "import">(null);
  const [bump, setBump] = useState(0);

  return (
    <>
      <PageHeader kicker="02 · Research Library" title={mode === "quotes" ? "Quotations and highlights" : mode === "passages" ? "Search inside the documents" : mode === "duplicates" ? "Records of the same work" : mode === "folders" ? "Original folder structure" : "Library"}
        right={<>
          <div className="flex border border-line rounded overflow-hidden mr-2" role="tablist">
            {([["docs", "Library"], ["folders", "Folders"], ["passages", "Search in texts"], ["quotes", "Quotations"], ["duplicates", "Doubled records"]] as const).map(([k, l]) => (
              <button key={k} role="tab" aria-selected={mode === k} onClick={() => nav("library", k === "docs" ? {} : { mode: k })}
                className={"h-7 px-3 text-[12px] " + (mode === k ? "bg-accent text-paper" : "bg-paper hover:bg-wash")}>{l}</button>
            ))}
          </div>
          <button className="btn" onClick={() => setModal("add")}><Icon name="plus" size={12} /> Add reference</button>
          <Menu title="Import and export" align="right" button={<>Import / Export <Icon name="chevD" size={10} /></>} items={[
            { label: "Import BibTeX or RIS (Zotero export)", onClick: () => setModal("import") },
            { sep: true, label: "" },
            { label: "Export whole library as BibTeX", onClick: () => download("/api/export/bibtex") },
            { label: "Export whole library as RIS", onClick: () => download("/api/export/ris") },
            { label: "Export all annotations (Markdown)", onClick: () => download("/api/export/annotations?format=md") },
          ]} />
        </>} />
      {boot.folders.length === 0 && (mode === "docs" || mode === "folders") && (
        <div className="mx-6 mt-4 p-3 border border-line flex items-center justify-between gap-4">
          <span className="text-muted">No research folder is connected yet. Connect one and its documents appear here.</span>
          <a className="btn-primary" href={href("settings/folders")}>Connect Research Folder</a>
        </div>
      )}
      {mode === "quotes" ? <Quotes /> : mode === "passages" ? <Passages /> : mode === "duplicates" ? <Duplicates key={bump} /> : <Catalogue key={mode} mode={mode} q={q} setQ={setQ} bump={bump} />}
      {modal === "add" && <AddReference onClose={() => setModal(null)} onDone={(id) => { setModal(null); setBump((b) => b + 1); nav("library", { state: "nofile", sel: id }); }} />}
      {modal === "import" && <ImportRefs onClose={() => setModal(null)} onDone={() => { setBump((b) => b + 1); }} />}
    </>
  );
}

// ---------------------------------------------------------------- catalogue

function Catalogue({ mode, q, setQ, bump }: { mode: "docs" | "folders"; q: Record<string, string>; setQ: (p: Record<string, unknown>, replace?: boolean) => void; bump: number }) {
  const { boot, fail, toast, reload: reloadBoot, index, confirm, prompt } = useApp();
  const [view, setView] = useUi<"table" | "list" | "gallery">("libraryView", "table");
  const [detailOpen, setDetailOpen] = useUi<boolean>("libraryDetail", true);
  const [facetsOpen, setFacetsOpen] = useUi<boolean>("libraryFacets", true);
  const [search, setSearch] = useState(q.q || "");
  const dsearch = useDebounced(search, 250);
  const [items, setItems] = useState<Doc[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [checked, setChecked] = useState<Set<number>>(new Set());
  const [local, setLocal] = useState(0);
  const lastClick = useRef<number | null>(null);
  const sort = q.sort || "added", dir = q.dir || (sort === "added" ? "desc" : "asc");
  const sel = q.sel ? Number(q.sel) : null;

  useEffect(() => { if ((q.q || "") !== dsearch) setQ({ q: dsearch || undefined }, true); /* eslint-disable-next-line */ }, [dsearch]);
  useEffect(() => { setSearch(q.q || ""); }, [q.q]);

  const filterKey = FILTER_KEYS.map((k) => q[k] || "").join("|") + sort + dir + mode;
  const params = useMemo(() => {
    const p: Record<string, unknown> = { sort, dir, limit: PAGE };
    for (const k of FILTER_KEYS) if (q[k]) p[k] = q[k];
    return p;
    // eslint-disable-next-line
  }, [filterKey]);

  // Reload when filters change, when something was edited, and when the indexer finishes a pass.
  const finished = index?.last_finished || "";
  useEffect(() => {
    let live = true;
    setLoading(true);
    api.get<{ total: number; items: Doc[] }>("/documents", params)
      .then((r) => { if (live) { setItems(r.items); setTotal(r.total); setError(null); setLoading(false); } })
      .catch((e) => { if (live) { setError(e.message); setLoading(false); } });
    return () => { live = false; };
  }, [params, bump, local, finished]);
  useEffect(() => { setChecked(new Set()); }, [filterKey]);

  const { data: facets, reload: reloadFacets } = useLoad<Facets>(() => api.get("/documents/facets"), [bump, local, finished]);
  const refresh = () => { setLocal((x) => x + 1); reloadFacets(); };
  const more = async () => {
    try {
      const r = await api.get<{ total: number; items: Doc[] }>("/documents", { ...params, offset: items.length });
      setItems((it) => [...it, ...r.items]);
    } catch (e) { fail(e); }
  };

  const toggle = (id: number, e?: React.MouseEvent) => {
    setChecked((old) => {
      const n = new Set(old);
      if (e?.shiftKey && lastClick.current != null) {
        const a = items.findIndex((x) => x.id === lastClick.current), b = items.findIndex((x) => x.id === id);
        if (a >= 0 && b >= 0) for (let i = Math.min(a, b); i <= Math.max(a, b); i++) n.add(items[i].id);
      } else if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
    lastClick.current = id;
  };
  const bulk = async (body: Record<string, unknown>, msg: string) => {
    try {
      const ids = [...checked];
      await api.post("/documents/bulk", { ids, ...body });
      toast(`${msg} (${ids.length} documents)`, "ok");
      refresh();
      reloadBoot();
    } catch (e) { fail(e); }
  };
  const setSort = (k: string) => setQ({ sort: k, dir: sort === k ? (dir === "asc" ? "desc" : "asc") : k === "added" ? "desc" : "asc" });
  const active = FILTER_KEYS.filter((k) => q[k] && k !== "q" && !(mode === "folders" && (k === "folder" || k === "prefix")));
  const chipLabel = (k: string) => {
    const v = q[k];
    if (k === "type") return TYPE_LABEL[v] || v;
    if (k === "reading") return READING_LABEL[v] || v;
    if (k === "project") return "Project: " + (boot.projects.find((p) => String(p.id) === v)?.name || v);
    if (k === "collection") return "Collection: " + (boot.collections.find((c) => String(c.id) === v)?.name || v);
    if (k === "folder") return "Folder: " + (boot.folders.find((f) => String(f.id) === v)?.label || v);
    if (k === "tag") return "#" + v;
    if (k === "fav") return "Favourites";
    if (k === "state") return ({ missing: "Missing files", errors: "Indexing errors", duplicates: "Duplicates", unsupported: "Unsupported files", excluded: "Excluded", nofile: "References without file" } as any)[v] || v;
    if (k === "year_from") return "From " + v;
    if (k === "year_to") return "Until " + v;
    if (k === "ext") return "." + v;
    return v;
  };

  return (
    <div className="flex-1 min-h-0 flex">
      {facetsOpen && (
        <div className="w-[196px] shrink-0 border-r border-line overflow-y-auto py-3" data-facets>
          {mode === "folders"
            ? <FolderTree q={q} setQ={setQ} />
            : <FacetRail q={q} setQ={setQ} facets={facets} onManaged={() => { reloadBoot(); refresh(); }} confirm={confirm} prompt={prompt} fail={fail} />}
        </div>
      )}
      <div className="flex-1 min-w-0 flex flex-col">
        <div className="flex items-center gap-2 px-4 h-11 border-b border-line shrink-0">
          <IconBtn icon="panelL" title={facetsOpen ? "Hide filters" : "Show filters"} active={facetsOpen} onClick={() => setFacetsOpen(!facetsOpen)} />
          <div className="relative flex-1 min-w-[120px] max-w-[340px]">
            <Icon name="search" size={12} className="absolute left-2 top-2 text-muted" />
            <input className="input pl-7" placeholder="Filter by title, author, file name" aria-label="Filter documents" value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
          <div className="flex-1" />
          <span className="mono text-muted whitespace-nowrap hidden lg:inline" data-total>{loading ? "…" : `${total} ${total === 1 ? "document" : "documents"}`}</span>
          <select className="input w-auto" aria-label="Sort by" value={sort} onChange={(e) => setSort(e.target.value)}>
            {[["added", "Date added"], ["title", "Title"], ["authors", "Author"], ["year", "Year"], ["type", "Type"], ["modified", "File modified"], ["opened", "Last opened"], ["size", "Size"], ["filename", "File name"], ["path", "Path"]].map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
          <IconBtn icon={dir === "asc" ? "up" : "down"} title={dir === "asc" ? "Ascending" : "Descending"} onClick={() => setQ({ dir: dir === "asc" ? "desc" : "asc" })} />
          <div className="flex">
            <IconBtn icon="table" title="Table view" active={view === "table"} onClick={() => setView("table")} />
            <IconBtn icon="list" title="List view" active={view === "list"} onClick={() => setView("list")} />
            <IconBtn icon="grid" title="Gallery view" active={view === "gallery"} onClick={() => setView("gallery")} />
          </div>
          <IconBtn icon="panelR" title={detailOpen ? "Hide details" : "Show details"} active={detailOpen} onClick={() => setDetailOpen(!detailOpen)} />
        </div>

        {(active.length > 0 || checked.size > 0) && (
          <div className="flex items-center gap-1.5 px-4 min-h-9 py-1 border-b border-line shrink-0 flex-wrap">
            {checked.size > 0 ? (
              <BulkBar n={checked.size} ids={[...checked]} bulk={bulk} clear={() => setChecked(new Set())} all={() => setChecked(new Set(items.map((i) => i.id)))} prompt={prompt} />
            ) : (
              <>
                {active.map((k) => (
                  <button key={k} className="chip hover:border-muted" onClick={() => setQ({ [k]: undefined, ...(k === "folder" ? { prefix: undefined } : {}) })}>{chipLabel(k)} ×</button>
                ))}
                <button className="label hover:text-ink ml-1" onClick={() => nav("library", mode === "folders" ? { mode, folder: q.folder, prefix: q.prefix } : {})}>Clear filters</button>
              </>
            )}
          </div>
        )}

        <div className="flex-1 overflow-auto" data-doc-list>
          {error ? <ErrorNote text={error} /> : items.length === 0 && !loading ? (
            <Empty title="No documents match">{q.state === "unsupported" ? "No unsupported files were found." : "Change or clear the filters, or connect a research folder in Settings."}</Empty>
          ) : view === "table" ? (
            <table className="w-full border-collapse text-[12.5px]">
              <thead className="sticky top-0 bg-bg z-[1]">
                <tr className="text-left border-b border-line">
                  <th className="w-8 pl-4"><input type="checkbox" aria-label="Select all shown" checked={items.length > 0 && checked.size === items.length} onChange={(e) => setChecked(e.target.checked ? new Set(items.map((i) => i.id)) : new Set())} /></th>
                  <th className="w-6" />
                  {[["title", "Title"], ["authors", "Author"], ["year", "Year"], ["type", "Type"]].map(([k, l]) => (
                    <th key={k} className="label font-normal h-7 pr-3 cursor-pointer hover:text-ink select-none" onClick={() => setSort(k)}>{l}{sort === k ? (dir === "asc" ? " ↑" : " ↓") : ""}</th>
                  ))}
                  <th className="label font-normal pr-3">Status</th>
                  <th className="label font-normal pr-3 hidden 2xl:table-cell">Tags</th>
                  <th className="label font-normal pr-4 cursor-pointer hover:text-ink text-right" onClick={() => setSort("added")}>Added{sort === "added" ? (dir === "asc" ? " ↑" : " ↓") : ""}</th>
                </tr>
              </thead>
              <tbody>
                {items.map((d) => (
                  <tr key={d.id} data-doc={d.id} onClick={() => setQ({ sel: d.id }, true)} onDoubleClick={() => d.status !== "nofile" && nav("read/" + d.id)}
                    className={"border-b border-line cursor-pointer align-baseline " + (sel === d.id ? "bg-paper" : "hover:bg-wash")}>
                    <td className="pl-4" onClick={(e) => e.stopPropagation()}><input type="checkbox" aria-label={`Select ${docTitle(d)}`} checked={checked.has(d.id)} onClick={(e) => toggle(d.id, e)} onChange={() => {}} /></td>
                    <td>{d.favorite ? <Icon name="star" size={11} fill className="text-accent2" /> : null}</td>
                    <td className="py-1.5 pr-3 max-w-0 w-[46%]">
                      <div className="truncate font-serif text-[13.5px]" title={docTitle(d)}>{docTitle(d)}</div>
                      {(mode === "folders" || !d.title) && d.rel_path && <div className="truncate mono text-muted text-[10.5px]">{d.rel_path}</div>}
                    </td>
                    <td className="pr-3 max-w-0 w-[18%]"><div className="truncate">{d.authors}</div></td>
                    <td className="pr-3 mono whitespace-nowrap">{d.year}</td>
                    <td className="pr-3 whitespace-nowrap text-muted">{TYPE_LABEL[d.doc_type] || d.doc_type}</td>
                    <td className="pr-3 whitespace-nowrap"><StatusCell d={d} /></td>
                    <td className="pr-3 max-w-0 w-[12%] hidden 2xl:table-cell"><div className="truncate text-muted">{d.tags.map((t) => "#" + t).join(" ")}</div></td>
                    <td className="pr-4 mono text-muted whitespace-nowrap text-right">{fmtDate(d.added_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : view === "list" ? (
            <ul>
              {items.map((d) => (
                <li key={d.id} data-doc={d.id} onClick={() => setQ({ sel: d.id }, true)} onDoubleClick={() => d.status !== "nofile" && nav("read/" + d.id)}
                  className={"flex gap-3 px-4 py-2.5 border-b border-line cursor-pointer " + (sel === d.id ? "bg-paper" : "hover:bg-wash")}>
                  <input type="checkbox" className="mt-1" aria-label={`Select ${docTitle(d)}`} checked={checked.has(d.id)} onClick={(e) => { e.stopPropagation(); toggle(d.id, e); }} onChange={() => {}} />
                  <div className="flex-1 min-w-0">
                    <div className="font-serif text-[15px] leading-snug">{d.favorite ? <Icon name="star" size={11} fill className="inline text-accent2 mr-1 -mt-0.5" /> : null}{docTitle(d)}</div>
                    <div className="text-muted">{[d.authors, d.year, d.journal || d.publisher].filter(Boolean).join(" · ")}</div>
                    <div className="flex flex-wrap items-center gap-1.5 mt-1">
                      <span className="chip">{TYPE_LABEL[d.doc_type] || d.doc_type}</span>
                      <StatusCell d={d} />
                      {d.tags.map((t) => <span key={t} className="chip">#{t}</span>)}
                      {d.n_annotations ? <span className="mono text-muted">{d.n_annotations} annotations</span> : null}
                    </div>
                  </div>
                  <div className="mono text-muted whitespace-nowrap text-right">{d.ext && "." + d.ext}<br />{d.page_count ? d.page_count + " pp." : ""}</div>
                </li>
              ))}
            </ul>
          ) : (
            <div className="grid gap-x-5 gap-y-6 p-5" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(168px, 1fr))" }}>
              {items.map((d) => (
                <figure key={d.id} data-doc={d.id} onClick={() => setQ({ sel: d.id }, true)} onDoubleClick={() => d.status !== "nofile" && nav("read/" + d.id)} className="cursor-pointer group">
                  <div className={"relative aspect-[3/4] bg-paper border overflow-hidden flex items-center justify-center " + (sel === d.id ? "border-accent" : "border-line group-hover:border-muted")}>
                    <Cover d={d} />
                    <input type="checkbox" aria-label={`Select ${docTitle(d)}`} className={"absolute top-1.5 left-1.5 " + (checked.has(d.id) ? "" : "opacity-0 group-hover:opacity-100")} checked={checked.has(d.id)} onClick={(e) => { e.stopPropagation(); toggle(d.id, e); }} onChange={() => {}} />
                  </div>
                  <figcaption className="mt-1.5">
                    <div className="font-serif text-[13px] leading-snug line-clamp-2">{docTitle(d)}</div>
                    <div className="mono text-muted truncate">{cite(d) || (TYPE_LABEL[d.doc_type] || d.doc_type)}</div>
                  </figcaption>
                </figure>
              ))}
            </div>
          )}
          {items.length < total && !error && (
            <div className="p-4 text-center"><button className="btn" onClick={more}>Show more ({total - items.length} remaining)</button></div>
          )}
        </div>
      </div>
      <SidePanel id="libraryDetail" side="right" open={detailOpen} defaultWidth={340}>
        {sel ? <DocDetail key={sel} id={sel} onChanged={refresh} /> : <div className="p-6 text-muted">Select a document to see and edit its details. Double-click opens the reader.</div>}
      </SidePanel>
    </div>
  );
}

function StatusCell({ d }: { d: Doc }) {
  if (d.status === "missing") return <span className="text-accent2">File missing</span>;
  if (d.status === "nofile") return <span className="text-muted">Reference only</span>;
  if (d.index_state === "error") return <span className="text-accent2" title={d.index_error || ""}>Index error</span>;
  if (d.index_state === "unsupported") return <span className="text-muted">Unsupported</span>;
  if (d.index_state === "pending") return <span className="text-muted">Indexing…</span>;
  return (
    <span className={d.reading_status === "reading" ? "text-accent" : "text-muted"}>
      {READING_LABEL[d.reading_status] || d.reading_status}{d.is_duplicate ? <span className="text-accent2" title="An identical file exists elsewhere"> · dup</span> : null}
    </span>
  );
}

function Cover({ d }: { d: Doc }) {
  const ref = useRef<HTMLDivElement>(null);
  const [src, setSrc] = useState<string | null>(null);
  const usable = d.status === "present" && (d.ext === "pdf" || IMAGE_EXT.includes(d.ext));
  useEffect(() => {
    if (!usable || !ref.current) return;
    let live = true;
    const io = new IntersectionObserver((en) => {
      if (!en[0].isIntersecting) return;
      io.disconnect();
      if (d.ext === "pdf") cover(d.id).then((u) => live && setSrc(u));
      else setSrc(fileUrl(d.id));
    }, { rootMargin: "200px" });
    io.observe(ref.current);
    return () => { live = false; io.disconnect(); };
  }, [d.id, d.ext, usable]);
  return (
    <div ref={ref} className="w-full h-full flex items-center justify-center">
      {src ? <img src={src} alt="" className="w-full h-full object-cover object-top" loading="lazy" />
        : <span className="label">{d.status === "nofile" ? "Reference" : d.status === "missing" ? "Missing" : "." + d.ext}</span>}
    </div>
  );
}

function BulkBar({ n, ids, bulk, clear, all, prompt }: { n: number; ids: number[]; bulk: (b: Record<string, unknown>, msg: string) => void; clear: () => void; all: () => void; prompt: (o: any) => Promise<string | null> }) {
  const { boot } = useApp();
  return (
    <div className="flex items-center gap-1.5 flex-wrap" data-bulk>
      <span className="label text-ink mr-1">{n} selected</span>
      <Menu button={<>Type <Icon name="chevD" size={10} /></>} items={boot.doc_types.map((t) => ({ label: TYPE_LABEL[t] || t, onClick: () => bulk({ set: { doc_type: t } }, "Type set") }))} />
      <Menu button={<>Reading status <Icon name="chevD" size={10} /></>} items={Object.entries(READING_LABEL).map(([k, v]) => ({ label: v, onClick: () => bulk({ set: { reading_status: k } }, "Reading status set") }))} />
      <button className="btn" onClick={async () => { const t = await prompt({ title: "Add tags", label: "Tags, separated by commas", confirm: "Add" }); if (t) bulk({ add_tags: t.split(",").map((s) => s.trim()).filter(Boolean) }, "Tags added"); }}>Add tag</button>
      <Menu button={<>Add to project <Icon name="chevD" size={10} /></>} items={boot.projects.map((p) => ({ label: p.name, onClick: () => bulk({ add_projects: [p.id] }, "Added to project") }))} />
      {boot.collections.length > 0 && <Menu button={<>Add to collection <Icon name="chevD" size={10} /></>} items={boot.collections.map((c) => ({ label: c.name, onClick: () => bulk({ add_collections: [c.id] }, "Added to collection") }))} />}
      <Menu button={<>More <Icon name="chevD" size={10} /></>} items={[
        { label: "Mark as favourite", onClick: () => bulk({ set: { favorite: true } }, "Marked as favourite") },
        { label: "Remove favourite", onClick: () => bulk({ set: { favorite: false } }, "Favourite removed") },
        { label: "Exclude from library", onClick: () => bulk({ set: { excluded: true } }, "Excluded") },
        { label: "Include again", onClick: () => bulk({ set: { excluded: false } }, "Included") },
        { sep: true, label: "" },
        { label: "Export selection as BibTeX", onClick: () => download("/api/export/bibtex?ids=" + ids.join(",")) },
        { label: "Export selection as RIS", onClick: () => download("/api/export/ris?ids=" + ids.join(",")) },
      ]} />
      <button className="btn-ghost" onClick={all}>Select all shown</button>
      <button className="btn-ghost" onClick={clear}>Clear selection</button>
    </div>
  );
}

function FacetRow({ label, n, on, onClick, warn }: { label: string; n?: number; on: boolean; onClick: () => void; warn?: boolean }) {
  return (
    <button onClick={onClick} aria-pressed={on} className={"flex items-baseline w-full text-left h-6 px-3 hover:bg-wash " + (on ? "bg-wash font-medium" : "")}>
      <span className={"flex-1 truncate " + (warn && n ? "text-accent2" : "")}>{label}</span>
      {n !== undefined && <span className="mono text-[10px] text-muted">{n}</span>}
    </button>
  );
}

function FacetRail({ q, setQ, facets, onManaged, confirm, prompt, fail }: {
  q: Record<string, string>; setQ: (p: Record<string, unknown>) => void; facets: Facets | null; onManaged: () => void;
  confirm: (o: any) => Promise<boolean>; prompt: (o: any) => Promise<string | null>; fail: (e: unknown) => void;
}) {
  const { boot } = useApp();
  const tog = (k: string, v: string) => setQ({ [k]: q[k] === v ? undefined : v });
  const count = (list: { k: string; n: number }[] | undefined, k: string) => list?.find((x) => x.k === k)?.n ?? 0;
  const manage = async (kind: "tags" | "collections", item: { id: number; name: string }, action: "rename" | "delete") => {
    try {
      if (action === "rename") {
        const name = await prompt({ title: `Rename ${kind === "tags" ? "tag" : "collection"}`, value: item.name, confirm: "Rename" });
        if (!name || name === item.name) return;
        await api.patch(`/${kind}/${item.id}`, { name });
      } else {
        if (!(await confirm({ title: `Delete ${kind === "tags" ? "tag" : "collection"} “${item.name}”?`, body: "Documents and notes are kept. Only the label is removed.", confirm: "Delete", danger: true }))) return;
        await api.del(`/${kind}/${item.id}`);
      }
      onManaged();
    } catch (e) { fail(e); }
  };
  return (
    <div className="text-[12.5px]">
      <FacetRow label="All documents" n={facets?.total} on={!FILTER_KEYS.some((k) => q[k])} onClick={() => nav("library")} />
      <FacetRow label="Favourites" n={facets?.favorites} on={!!q.fav} onClick={() => setQ({ fav: q.fav ? undefined : 1 })} />
      <div className="label px-3 mt-4 mb-1">Project</div>
      {boot.projects.map((p) => <FacetRow key={p.id} label={p.name} on={q.project === String(p.id)} onClick={() => tog("project", String(p.id))} />)}
      <div className="label px-3 mt-4 mb-1">Year</div>
      <div className="flex items-center gap-1 px-3">
        <input className="input mono h-6" placeholder="from" aria-label="Year from" defaultValue={q.year_from || ""} key={"yf" + (q.year_from || "")}
          onBlur={(e) => e.target.value !== (q.year_from || "") && setQ({ year_from: e.target.value || undefined })} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} />
        <span className="text-muted">–</span>
        <input className="input mono h-6" placeholder="to" aria-label="Year to" defaultValue={q.year_to || ""} key={"yt" + (q.year_to || "")}
          onBlur={(e) => e.target.value !== (q.year_to || "") && setQ({ year_to: e.target.value || undefined })} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} />
      </div>
      <div className="label px-3 mt-4 mb-1">Type</div>
      {boot.doc_types.filter((t) => count(facets?.types, t) > 0 || q.type === t).map((t) => (
        <FacetRow key={t} label={TYPE_LABEL[t] || t} n={count(facets?.types, t)} on={q.type === t} onClick={() => tog("type", t)} />
      ))}
      <div className="label px-3 mt-4 mb-1">Reading</div>
      {Object.entries(READING_LABEL).map(([k, v]) => <FacetRow key={k} label={v} n={count(facets?.reading, k)} on={q.reading === k} onClick={() => tog("reading", k)} />)}
      <div className="label px-3 mt-4 mb-1">File type</div>
      {(facets?.exts || []).filter((e) => e.k).slice(0, 8).map((e) => <FacetRow key={e.k} label={"." + e.k} n={e.n} on={q.ext === e.k} onClick={() => tog("ext", e.k)} />)}
      <div className="label px-3 mt-4 mb-1">Needs attention</div>
      <FacetRow label="Missing files" n={facets?.missing} warn on={q.state === "missing"} onClick={() => tog("state", "missing")} />
      <FacetRow label="Indexing errors" n={facets?.errors} warn on={q.state === "errors"} onClick={() => tog("state", "errors")} />
      <FacetRow label="Duplicates" n={facets?.duplicates} on={q.state === "duplicates"} onClick={() => tog("state", "duplicates")} />
      <FacetRow label="Unsupported files" n={facets?.unsupported} on={q.state === "unsupported"} onClick={() => tog("state", "unsupported")} />
      <FacetRow label="Excluded" n={facets?.excluded} on={q.state === "excluded"} onClick={() => tog("state", "excluded")} />
      <FacetRow label="References without file" on={q.state === "nofile"} onClick={() => tog("state", "nofile")} />

      <div className="flex items-center justify-between px-3 mt-4 mb-1">
        <span className="label">Collections</span>
        <button title="New collection" aria-label="New collection" className="text-muted hover:text-ink" onClick={async () => {
          const name = await prompt({ title: "New collection", label: "Name", confirm: "Create" });
          if (name) api.post("/collections", { name }).then(onManaged).catch(fail);
        }}><Icon name="plus" size={12} /></button>
      </div>
      {boot.collections.length === 0 && <div className="px-3 text-muted text-[12px]">None yet.</div>}
      {boot.collections.map((c) => (
        <div key={c.id} className="group flex items-center">
          <div className="flex-1 min-w-0"><FacetRow label={c.name} n={c.n} on={q.collection === String(c.id)} onClick={() => tog("collection", String(c.id))} /></div>
          <Menu className="opacity-0 group-hover:opacity-100 focus:opacity-100 px-1 text-muted" align="right" title={`Manage collection ${c.name}`} button={<Icon name="more" size={12} />}
            items={[{ label: "Rename", onClick: () => manage("collections", c, "rename") }, { label: "Delete", danger: true, onClick: () => manage("collections", c, "delete") }]} />
        </div>
      ))}
      <div className="label px-3 mt-4 mb-1">Tags</div>
      {boot.tags.length === 0 && <div className="px-3 text-muted text-[12px]">None yet.</div>}
      {boot.tags.map((t) => (
        <div key={t.id} className="group flex items-center">
          <div className="flex-1 min-w-0"><FacetRow label={"#" + t.name} n={t.n} on={q.tag === t.name} onClick={() => tog("tag", t.name)} /></div>
          <Menu className="opacity-0 group-hover:opacity-100 focus:opacity-100 px-1 text-muted" align="right" title={`Manage tag ${t.name}`} button={<Icon name="more" size={12} />}
            items={[{ label: "Rename", onClick: () => manage("tags", t, "rename") }, { label: "Delete", danger: true, onClick: () => manage("tags", t, "delete") }]} />
        </div>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------- original folder structure

function FolderTree({ q, setQ }: { q: Record<string, string>; setQ: (p: Record<string, unknown>) => void }) {
  const { boot } = useApp();
  if (boot.folders.length === 0) return <div className="px-3 text-muted">No folders connected.</div>;
  return (
    <div className="text-[12.5px]">
      <div className="label px-3 mb-1">As on your computer</div>
      {boot.folders.map((f) => (
        <TreeNode key={f.id} folderId={f.id} prefix="" name={f.label} count={f.n_docs} depth={0} q={q} setQ={setQ} unavailable={!f.available} />
      ))}
    </div>
  );
}

function TreeNode({ folderId, prefix, name, count, depth, q, setQ, unavailable }: {
  folderId: number; prefix: string; name: string; count: number; depth: number; q: Record<string, string>; setQ: (p: Record<string, unknown>) => void; unavailable?: boolean;
}) {
  const selected = q.folder === String(folderId) && (q.prefix || "") === prefix;
  const onPath = q.folder === String(folderId) && (prefix === "" || (q.prefix || "").startsWith(prefix + "/") || q.prefix === prefix);
  const [open, setOpen] = useState(onPath && (depth === 0 || (q.prefix || "") !== prefix));
  const [kids, setKids] = useState<{ name: string; path: string; count: number }[] | null>(null);
  const { index } = useApp();
  useEffect(() => {
    if (!open) return;
    let live = true;
    api.get("/tree", { folder_id: folderId, prefix }).then((r) => live && setKids(r.dirs)).catch(() => live && setKids([]));
    return () => { live = false; };
  }, [open, folderId, prefix, index?.last_finished]);
  return (
    <div>
      <div className={"flex items-center h-6 pr-2 hover:bg-wash " + (selected ? "bg-wash font-medium" : "")} style={{ paddingLeft: 6 + depth * 12 }}>
        <button aria-label={open ? "Collapse" : "Expand"} className="w-4 h-6 flex items-center justify-center text-muted" onClick={() => setOpen(!open)}>
          <Icon name={open ? "chevD" : "chevR"} size={9} />
        </button>
        <button className="flex-1 min-w-0 flex items-baseline text-left" title={name} onClick={() => { setQ({ folder: folderId, prefix: prefix || undefined, sel: undefined }); setOpen(true); }}>
          <span className={"flex-1 truncate " + (unavailable ? "text-muted line-through" : "")}>{name}</span>
          <span className="mono text-[10px] text-muted">{count}</span>
        </button>
      </div>
      {open && kids?.map((k) => <TreeNode key={k.path} folderId={folderId} prefix={k.path} name={k.name} count={k.count} depth={depth + 1} q={q} setQ={setQ} />)}
    </div>
  );
}

// ---------------------------------------------------------------- add reference, import

function AddReference({ onClose, onDone }: { onClose: () => void; onDone: (id: number) => void }) {
  const { boot, fail } = useApp();
  const [f, setF] = useState<Record<string, string>>({ doc_type: "website" });
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });
  const save = async () => {
    try { const d = await api.post("/documents", f); onDone(d.id); } catch (e) { fail(e); }
  };
  return (
    <Modal title="Add a reference without a file" onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!f.title?.trim()} onClick={save}>Add reference</button></>}>
      <p className="text-muted mb-4">For websites, books you do not have as a file, or citations to follow up. Enter only what you have checked yourself; fields are marked as entered by you.</p>
      <Field label="Title"><input autoFocus className="input" value={f.title || ""} onChange={set("title")} /></Field>
      <div className="grid grid-cols-[1fr_90px] gap-3">
        <Field label="Authors (separate with ;)"><input className="input" value={f.authors || ""} onChange={set("authors")} placeholder="Family, Given; Family, Given" /></Field>
        <Field label="Year"><input className="input" value={f.year || ""} onChange={set("year")} /></Field>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Type"><select className="input" value={f.doc_type} onChange={set("doc_type")}>{boot.doc_types.map((t) => <option key={t} value={t}>{TYPE_LABEL[t] || t}</option>)}</select></Field>
        <Field label="Journal, book or publisher"><input className="input" value={f.journal || ""} onChange={set("journal")} /></Field>
        <Field label="DOI"><input className="input" value={f.doi || ""} onChange={set("doi")} /></Field>
        <Field label="Source URL"><input className="input" value={f.source_url || ""} onChange={set("source_url")} /></Field>
      </div>
    </Modal>
  );
}

function ImportRefs({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const { fail } = useApp();
  const [text, setText] = useState("");
  const [result, setResult] = useState<null | { entries: number; matched_existing: number; created: number }>(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try { setResult(await api.post("/import/references", { text })); onDone(); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  return (
    <Modal title="Import BibTeX or RIS" onClose={onClose} width={640}
      footer={result ? <button className="btn-primary" onClick={onClose}>Done</button> : <><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy || !text.trim()} onClick={run}>Import</button></>}>
      {result ? (
        <div data-import-result>
          <p className="h-serif text-[16px] mb-2">{result.entries} entries read</p>
          <p>Matched to documents already in the library (their empty fields were filled in): {result.matched_existing}</p>
          <p>Added as references without a file: {result.created}</p>
          <p className="text-muted mt-3">Imported values are marked with the provenance badge “import”.</p>
        </div>
      ) : (
        <>
          <p className="text-muted mb-3">Choose a .bib or .ris file (for example a Zotero export), or paste its contents. Entries that match a document already in the library (by DOI or title) update that document. The rest become references without a file.</p>
          <input type="file" accept=".bib,.ris,.txt,.bibtex" aria-label="Reference file" className="mb-3 text-[12px]"
            onChange={async (e) => { const file = e.target.files?.[0]; if (file) setText(await file.text()); }} />
          <textarea className="input mono" rows={12} aria-label="Reference data" placeholder="@article{...}  or  TY  - JOUR ..." value={text} onChange={(e) => setText(e.target.value)} />
        </>
      )}
    </Modal>
  );
}

export { ProvBadge };
