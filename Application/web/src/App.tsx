// Application shell: left navigation, the routed centre workspace and the command palette.
import Assistant from "./pages/Assistant";
import { useEffect, useMemo, useRef, useState } from "react";
import { pagePlace, api, cite, docTitle, type SearchResults } from "./api";
import { href, nav, useApp, useUi } from "./store";
import { Icon, IconBtn, Resizer, Snippet, useDebounced } from "./ui";
import Overview from "./pages/Overview";
import Library from "./pages/Library";
import Reader from "./pages/Reader";
import Notes from "./pages/Notes";
import Projects from "./pages/Projects";
import Tasks from "./pages/Tasks";
import SettingsPage from "./pages/Settings";
import NotBuilt from "./pages/NotBuilt";
import Precedents from "./pages/Precedents";
import Literature from "./pages/Literature";
import ContextBuilder from "./pages/Context";
import Reading from "./pages/Reading";
import Graph from "./pages/Graph";
import Interviews from "./pages/Interviews";
import Publications from "./pages/Publications";
import Studio from "./pages/portfolio/Studio";
import CvStudio from "./pages/cv/CvStudio"; // CV & Resume Builder

export interface NavSection { key: string; n: string; label: string; phase: 1 | 2 | 3 }
export const SECTIONS: NavSection[] = [
  { key: "overview", n: "01", label: "Overview", phase: 1 },
  { key: "library", n: "02", label: "Research Library", phase: 1 },
  { key: "projects", n: "03", label: "Research Projects", phase: 1 },
  { key: "precedents", n: "04", label: "Architectural Precedents", phase: 1 },
  { key: "graph", n: "05", label: "Knowledge Graph", phase: 1 },
  { key: "review", n: "06", label: "Literature Review", phase: 1 },
  { key: "reading-lists", n: "07", label: "Reading Lists", phase: 1 },
  { key: "interviews", n: "08", label: "Interviews", phase: 1 },
  { key: "notes", n: "09", label: "Research Notes", phase: 1 },
  { key: "publications", n: "10", label: "Publications", phase: 1 },
  { key: "tasks", n: "11", label: "Research Tasks", phase: 1 },
  { key: "assistant", n: "12", label: "AI Research Assistant", phase: 1 },
  { key: "portfolio", n: "13", label: "Portfolio Studio", phase: 1 },
  { key: "cv", n: "15", label: "CV & Resume", phase: 1 }, // CV & Resume Builder
  { key: "settings", n: "14", label: "Settings", phase: 1 },
];

/** Navigation sections in the user's chosen order, without the ones they hid. Settings can never be hidden. */
export function useNav(): { visible: NavSection[]; all: NavSection[]; hidden: string[]; setHidden: (h: string[]) => void; setOrder: (o: string[]) => void } {
  const [hidden, setHidden] = useUi<string[]>("navHidden", []);
  const [order, setOrder] = useUi<string[]>("navOrder", []);
  const all = useMemo(() => {
    const idx = (k: string) => { const i = order.indexOf(k); return i < 0 ? 100 + SECTIONS.findIndex((s) => s.key === k) : i; };
    return [...SECTIONS].sort((a, b) => idx(a.key) - idx(b.key));
  }, [order]);
  return { all, visible: all.filter((s) => s.key === "settings" || !hidden.includes(s.key)), hidden, setHidden, setOrder };
}

export default function App() {
  const { route, setPalette, palette, settings, saveSettings } = useApp();
  const [collapsed, setCollapsed] = useUi<boolean>("sidebarCollapsed", false);
  const [focus, setFocus] = useState(false); // distraction-free: hides the navigation while reading or writing
  const section = route.parts[0] || "overview";

  useEffect(() => {
    if (!route.parts.length) nav("overview", undefined, true);
  }, [route]);

  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette(true); }
      else if (mod && e.key === "\\") { e.preventDefault(); setCollapsed(!collapsed); }
      else if (mod && e.shiftKey && e.key.toLowerCase() === "l") { e.preventDefault(); saveSettings({ theme: settings.theme === "dark" ? "light" : "dark" }); }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [collapsed, setCollapsed, setPalette, settings.theme, saveSettings]);

  let page;
  switch (section) {
    case "overview": page = <Overview />; break;
    case "library": page = <Library />; break;
    case "read": page = <Reader key={route.parts[1]} docId={Number(route.parts[1])} focus={focus} setFocus={setFocus} />; break;
    case "notes": page = <Notes focus={focus} setFocus={setFocus} />; break;
    case "projects": page = <Projects />; break;
    case "precedents": page = <Precedents />; break;
    case "review": page = <Literature />; break;
    case "context": page = <ContextBuilder />; break;
    case "reading-lists": page = <Reading />; break;
    case "graph": page = <Graph />; break;
    case "interviews": page = <Interviews />; break;
    case "publications": page = <Publications />; break;
    case "tasks": page = <Tasks />; break;
    case "assistant": page = <Assistant />; break;
    case "portfolio": page = <Studio />; break;
    case "cv": page = <CvStudio />; break;
    case "settings": page = <SettingsPage />; break;
    default: page = <NotBuilt section={SECTIONS.find((s) => s.key === section)} />;
  }
  const hideNav = focus && (section === "read" || section === "notes");

  return (
    <div className="h-full flex overflow-hidden">
      {!hideNav && <Sidebar collapsed={collapsed} setCollapsed={setCollapsed} section={section} />}
      <main className="flex-1 min-w-0 h-full flex flex-col overflow-hidden">{page}</main>
      {palette && <Palette />}
    </div>
  );
}

function Sidebar({ collapsed, setCollapsed, section }: { collapsed: boolean; setCollapsed: (v: boolean) => void; section: string }) {
  const { boot, setPalette, settings, saveSettings, index, route } = useApp();
  const [w, setW] = useUi<number>("sidebarW", 236);
  const { visible } = useNav();
  const active = section === "read" ? "library" : section === "context" ? "projects" : section;

  if (collapsed) {
    return (
      <nav aria-label="Main navigation" className="w-10 shrink-0 h-full border-r border-line bg-bg flex flex-col items-center py-2 gap-0.5">
        <IconBtn icon="panelL" title="Show navigation (Cmd+\)" onClick={() => setCollapsed(false)} />
        <IconBtn icon="search" title="Search (Cmd+K)" onClick={() => setPalette(true)} />
        <div className="h-2" />
        {visible.map((s) => (
          <a key={s.key} href={href(s.key)} title={s.label}
            className={"mono w-8 h-6 flex items-center justify-center rounded hover:bg-wash " + (active === s.key ? "text-accent bg-wash" : s.phase > 1 ? "text-muted/60" : "text-muted")}>{s.n}</a>
        ))}
      </nav>
    );
  }
  const projects = boot.projects.filter((p) => p.status === "active");
  return (
    <>
      <nav aria-label="Main navigation" style={{ width: w }} className="shrink-0 h-full border-r border-line bg-bg flex flex-col overflow-hidden">
        <div className="flex items-center justify-between pl-4 pr-2 h-12 shrink-0 border-b border-line">
          <a href={href("overview")} className="h-serif text-[16px] tracking-tight">Research <span className="italic">Workspace</span></a>
          <IconBtn icon="panelL" title="Hide navigation (Cmd+\)" onClick={() => setCollapsed(true)} />
        </div>
        <div className="px-3 pt-3 pb-1 shrink-0">
          <button className="w-full flex items-center gap-2 h-7 px-2 border border-line bg-paper rounded text-muted hover:border-muted" onClick={() => setPalette(true)}>
            <Icon name="search" size={12} /><span className="flex-1 text-left text-[12px]">Search everything</span><span className="mono text-[10px]">⌘K</span>
          </button>
        </div>
        <div className="flex-1 overflow-y-auto pb-3">
          <ul className="px-2 pt-2">
            {visible.map((s) => (
              <li key={s.key}>
                <a href={href(s.key)} aria-current={active === s.key ? "page" : undefined}
                  className={"flex items-baseline gap-2.5 h-7 px-2 rounded leading-7 hover:bg-wash " + (active === s.key ? "bg-wash text-ink font-medium" : s.phase > 1 ? "text-muted" : "text-ink")}>
                  <span className={"mono text-[10px] " + (active === s.key ? "text-accent" : "text-muted")}>{s.n}</span>
                  <span className="truncate flex-1">{s.label}</span>
                  {s.phase > 1 && <span className="mono text-[9px] text-muted/70" title="Not built yet">—</span>}
                </a>
              </li>
            ))}
          </ul>

          <div className="mt-5 px-4 flex items-center justify-between">
            <span className="label">Research folders</span>
            <a href={href("settings/folders")} className="text-muted hover:text-ink" title="Connect or manage folders"><Icon name="plus" size={12} /></a>
          </div>
          <ul className="px-2 mt-1">
            {boot.folders.length === 0 && (
              <li><a href={href("settings/folders")} className="block px-2 py-1 text-muted hover:text-ink">Connect Research Folder</a></li>
            )}
            {boot.folders.map((f) => {
              const on = route.parts[0] === "library" && route.query.mode === "folders" && route.query.folder === String(f.id);
              return (
                <li key={f.id}>
                  <a href={href("library", { mode: "folders", folder: f.id })} title={f.path + (f.available ? "" : " (not reachable right now)")}
                    className={"flex items-center gap-2 h-7 px-2 rounded hover:bg-wash " + (on ? "bg-wash" : "")}>
                    <Icon name="folder" size={12} className={f.available ? "text-muted" : "text-accent2"} />
                    <span className={"truncate flex-1 " + (f.available ? "" : "text-muted line-through")}>{f.label}</span>
                    <span className="mono text-[10px] text-muted">{f.n_docs}</span>
                  </a>
                </li>
              );
            })}
          </ul>

          <div className="mt-5 px-4 flex items-center justify-between">
            <span className="label">Active projects</span>
            <a href={href("projects")} className="text-muted hover:text-ink" title="All projects"><Icon name="chevR" size={12} /></a>
          </div>
          <ul className="px-2 mt-1">
            {projects.map((p) => (
              <li key={p.id}>
                <a href={href("projects/" + p.id)} title={p.name}
                  className={"block truncate h-7 leading-7 px-2 rounded hover:bg-wash " + (route.parts[0] === "projects" && route.parts[1] === String(p.id) ? "bg-wash" : "")}>{p.name}</a>
              </li>
            ))}
          </ul>
        </div>
        <div className="shrink-0 border-t border-line px-3 py-2 flex items-center gap-2">
          <a href={href("settings/folders")} className="flex-1 min-w-0" title="Indexing status">
            {index?.running ? (
              <div>
                <div className="label truncate">Indexing {index.total ? `${index.done}/${index.total}` : ""}</div>
                <div className="h-[2px] bg-line mt-1"><div className="h-full bg-accent" style={{ width: index.total ? `${Math.round((index.done / index.total) * 100)}%` : "8%" }} /></div>
              </div>
            ) : <div className="label truncate">Local only · v{boot.version}</div>}
          </a>
          <IconBtn icon={settings.theme === "dark" ? "sun" : "moon"} title={settings.theme === "dark" ? "Light mode" : "Dark mode"}
            onClick={() => saveSettings({ theme: settings.theme === "dark" ? "light" : "dark" })} />
        </div>
      </nav>
      <Resizer width={w} setWidth={setW} side="left" min={190} max={380} />
    </>
  );
}

// ---------- Cmd+K palette: navigation commands plus full-text search across documents, pages, notes and annotations

interface Item { group: string; title: React.ReactNode; sub?: React.ReactNode; meta?: string; run: () => void }

function Palette() {
  const { setPalette, boot, saveSettings, settings, fail } = useApp();
  const { visible } = useNav();
  const [q, setQ] = useState("");
  const dq = useDebounced(q.trim(), 160);
  const [res, setRes] = useState<SearchResults | null>(null);
  const [sel, setSel] = useState(0);
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!dq) { setRes(null); return; }
    let live = true;
    api.get<SearchResults>("/search", { q: dq, limit: 8 }).then((r) => live && setRes(r)).catch(() => live && setRes(null));
    return () => { live = false; };
  }, [dq]);

  const items = useMemo<Item[]>(() => {
    const out: Item[] = [];
    const ql = q.trim().toLowerCase();
    const cmds: Item[] = [
      ...visible.map((s) => ({ group: "Go to", title: s.label, meta: s.n, run: () => nav(s.key) })),
      ...boot.projects.map((p) => ({ group: "Projects", title: p.name, run: () => nav("projects/" + p.id) })),
      { group: "Actions", title: "New note", run: async () => { try { const n = await api.post("/notes", { title: "" }); nav("notes/" + n.id); } catch (e) { fail(e); } } },
      { group: "Actions", title: "Connect Research Folder", run: () => nav("settings/folders") },
      { group: "Actions", title: "Export Research Context", run: () => nav("context") },
      { group: "Actions", title: settings.theme === "dark" ? "Switch to light mode" : "Switch to dark mode", run: () => saveSettings({ theme: settings.theme === "dark" ? "light" : "dark" }) },
      { group: "Actions", title: "Create backup", run: () => nav("settings/backup") },
    ];
    for (const c of cmds) if (!ql || String(c.title).toLowerCase().includes(ql)) out.push(c);
    if (res && ql) {
      for (const d of res.documents) out.push({ group: "Documents", title: docTitle(d), sub: cite(d), meta: d.doc_type, run: () => nav("read/" + d.id) });
      for (const p of res.pages) out.push({
        group: "Inside documents", title: <Snippet text={p.snippet} />, sub: `${docTitle(p)} · ${pagePlace({ page_index: p.page_index, doc_ext: p.ext }, true)}${p.label ? ` · printed ${p.label} (unverified)` : ""}`,
        run: () => nav("read/" + p.doc_id, { page: p.page_index + 1, find: q.trim() }),
      });
      // The palette shows the first few hits only. One step leads to all of them, with source, author, year and place.
      if (res.pages.length) out.push({ group: "Inside documents", title: `Show every place in the texts for “${q.trim()}”`, sub: "Search in texts, with passages, sources and pages", run: () => nav("library", { mode: "passages", q: q.trim() }) });
      for (const p of res.precedents || []) out.push({ group: "Precedents", title: p.name, sub: [p.architect, p.location, p.year].filter(Boolean).join(" · "), run: () => nav("precedents/" + p.id) });
      for (const n of res.notes) out.push({ group: "Notes", title: n.title || "Untitled note", sub: <Snippet text={n.snippet} />, meta: n.kind, run: () => nav("notes/" + n.id) });
      for (const a of res.annotations) out.push({
        group: "Quotations and annotations", title: <Snippet text={a.snippet} />, sub: docTitle(a), meta: a.kind,
        run: () => nav("read/" + a.doc_id, { page: a.page_index + 1, ann: a.id }),
      });
    }
    return out;
  }, [q, res, visible, boot.projects, settings.theme, saveSettings, fail]);

  useEffect(() => setSel(0), [q, res]);
  useEffect(() => { listRef.current?.querySelector(`[data-i="${sel}"]`)?.scrollIntoView({ block: "nearest" }); }, [sel]);

  const run = (it?: Item) => { if (!it) return; setPalette(false); it.run(); };
  let lastGroup = "";
  return (
    <div className="fixed inset-0 z-[65] flex items-start justify-center pt-[12vh] bg-black/25" onMouseDown={() => setPalette(false)}>
      <div role="dialog" aria-label="Search and commands" className="w-[640px] max-w-[94vw] bg-paper border border-line" onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-2 px-4 h-11 border-b border-line">
          <Icon name="search" className="text-muted" />
          <input autoFocus className="flex-1 bg-transparent focus:outline-none text-[14px]" placeholder="Search documents, pages, notes and quotations, or type a command"
            aria-label="Search" value={q} onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setPalette(false);
              else if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(items.length - 1, s + 1)); }
              else if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(0, s - 1)); }
              else if (e.key === "Enter") { e.preventDefault(); run(items[sel]); }
            }} />
          <span className="mono text-[10px] text-muted">esc</span>
        </div>
        <div ref={listRef} className="max-h-[56vh] overflow-auto py-1">
          {items.length === 0 && <div className="px-4 py-6 text-muted text-center">Nothing found for “{q}”. Search uses the text extracted from your files; scanned PDFs without text are not searchable.</div>}
          {items.map((it, i) => {
            const head = it.group !== lastGroup;
            lastGroup = it.group;
            return (
              <div key={i}>
                {head && <div className="label px-4 pt-2 pb-1">{it.group}</div>}
                <button data-i={i} onMouseEnter={() => setSel(i)} onClick={() => run(it)}
                  className={"flex items-baseline gap-3 w-full text-left px-4 py-1.5 " + (i === sel ? "bg-wash" : "")}>
                  <span className="flex-1 min-w-0">
                    <span className="block truncate">{it.title}</span>
                    {it.sub && <span className="block truncate text-muted text-[12px]">{it.sub}</span>}
                  </span>
                  {it.meta && <span className="mono text-[10px] text-muted uppercase">{it.meta}</span>}
                </button>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
