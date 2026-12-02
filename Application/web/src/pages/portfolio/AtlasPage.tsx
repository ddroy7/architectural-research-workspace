// Portfolio Studio: the Project Atlas master, its checks against the library, and a portfolio's Atlas.
import { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import { href, useApp, useUi } from "../../store";
import { SectionHead } from "../../ui";
import { Marker, PageImg, type PfProject, SelectionActions, useSelection, years } from "./pf";
import { PfHead, Status, statusOf, Switch } from "./pfui";

interface AtlasMap { template_id: number; name: string; page_mm: [number, number]; spread_mm: [number, number];
  rows: Record<string, { cx: number; cy: number; r: number; shape: string; x0: number; x1: number; name: string }> }

export default function AtlasPage() {
  const [mode, setMode] = useUi<"select" | "preview">("pfAtlasMode", "select");
  const [name, setName] = useState("");
  return (
    <div className="flex-1 flex flex-col min-h-0">
      <PfHead title="Atlas" sub={mode === "select" ? `${name ? name + ". " : ""}Click a row to select or deselect a project; Projects shows the same selection. The approved master is never changed.`
        : "The approved Atlas is the graphical contents page. Each portfolio only adds highlights and page numbers on top."}>
        <Switch label="Mode" value={mode} onChange={setMode} options={[["select", "Select projects"], ["preview", "Master and portfolio preview"]]} />
      </PfHead>
      {mode === "select" ? <AtlasSelect onName={setName} /> : <AtlasPreview />}
    </div>
  );
}

/** The approved Atlas as it is, with the selection drawn on top: click a name or symbol to select or deselect. */
function AtlasSelect({ onName }: { onName: (n: string) => void }) {
  const { fail } = useApp();
  const [m, setM] = useState<AtlasMap | null>(null);
  const [lib, setLib] = useState<Record<string, PfProject>>({});
  const [hover, setHover] = useState<string | null>(null);
  useEffect(() => { api.get<any>("/pf/projects", { status: "" }).then((r) => setLib(Object.fromEntries(r.items.map((p: PfProject) => [p.atlas_id, p])))).catch(fail); }, []);
  useEffect(() => { if (m) onName(m.name); }, [m]);
  const selection = useSelection();
  const chosen = new Set(selection.ids);
  const [z, setZ] = useState({ s: 1, x: 0, y: 0 });
  const drag = useRef<{ x: number; y: number; ox: number; oy: number; moved: boolean } | null>(null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { api.get<AtlasMap>("/pf/atlas/map").then(setM).catch(fail); }, []);
  if (!m) return <div className="p-8 text-muted">Loading the Atlas…</div>;
  const [W, H] = m.spread_mm;
  const zoomAt = (f: number, cx?: number, cy?: number) => setZ((o) => {
    const s = Math.max(1, Math.min(6, o.s * f));
    const r = box.current!.getBoundingClientRect();
    const px = cx ?? r.width / 2, py = cy ?? r.height / 2;
    return s === 1 ? { s: 1, x: 0, y: 0 } : { s, x: px - (px - o.x) * (s / o.s), y: py - (py - o.y) * (s / o.s) };
  });
  return (
    <div className="flex-1 flex flex-col min-h-0">
      <div className="flex flex-wrap items-center gap-2 px-8 py-2 border-b border-line">
        <SelectionActions ids={selection.ids} clear={selection.clear} />
        <span className="flex-1" />
        <button className="btn" onClick={() => zoomAt(1 / 1.4)} aria-label="Zoom out">−</button>
        <button className="btn" onClick={() => zoomAt(1.4)} aria-label="Zoom in">+</button>
        <button className="btn" onClick={() => setZ({ s: 1, x: 0, y: 0 })}>Fit</button>
        <button className="btn" onClick={() => { const r = box.current!.getBoundingClientRect(); const s = 2.6; setZ({ s, x: -(r.width * 0.52) * s + r.width * 0.25, y: -r.height * 0.08 * s }); }}>Project list</button>
      </div>
      <div ref={box} className="shrink-0 overflow-hidden relative bg-wash select-none" style={{ aspectRatio: `${W} / ${H}`, maxHeight: "68vh" }}
        onWheel={(e) => { const r = box.current!.getBoundingClientRect(); zoomAt(e.deltaY < 0 ? 1.15 : 1 / 1.15, e.clientX - r.left, e.clientY - r.top); }}
        onMouseDown={(e) => { drag.current = { x: e.clientX, y: e.clientY, ox: z.x, oy: z.y, moved: false }; }}
        onMouseMove={(e) => { const d = drag.current; if (!d) return; if (Math.abs(e.clientX - d.x) + Math.abs(e.clientY - d.y) > 4) d.moved = true; if (d.moved && z.s > 1) setZ((o) => ({ ...o, x: d.ox + e.clientX - d.x, y: d.oy + e.clientY - d.y })); }}
        onMouseUp={() => { setTimeout(() => { drag.current = null; }, 0); }} onMouseLeave={() => { drag.current = null; }}>
        <div style={{ transform: `translate(${z.x}px, ${z.y}px) scale(${z.s})`, transformOrigin: "0 0", width: "100%" }} className="relative">
          <div className="grid grid-cols-2">
            <img src={`/api/pf/atlas/master.png?page=0&dpi=110&t=${m.template_id}`} className="w-full block" alt="Atlas, left page" draggable={false} />
            <img src={`/api/pf/atlas/master.png?page=1&dpi=110&t=${m.template_id}`} className="w-full block" alt="Atlas, right page" draggable={false} />
          </div>
          <svg viewBox={`0 0 ${W} ${H}`} className="absolute inset-0 w-full h-full" aria-label="Projects in the Atlas">
            {Object.entries(m.rows).map(([aid, r]) => {
              const on = chosen.has(aid);
              const rr = r.r * (r.shape === "rect" ? 1.42 : 1) + 0.45;
              return (
                <g key={aid} className="cursor-pointer" onClick={() => { if (!drag.current?.moved) selection.toggle(aid); }} role="checkbox" aria-checked={on} aria-label={`${aid} ${r.name}`}
                  onMouseEnter={() => setHover(aid)} onMouseLeave={() => setHover((h) => h === aid ? null : h)}>
                  <title>{`${aid} ${r.name}${on ? " (selected)" : ""}`}</title>
                  <rect x={r.x0} y={r.cy - 1.75} width={r.x1 - r.x0} height={3.5} fill={on ? "#8A867E" : "#000"} opacity={on ? 0.28 : hover === aid ? 0.08 : 0} />
                  {hover === aid && <rect x={r.x0} y={r.cy - 1.75} width={r.x1 - r.x0} height={3.5} fill="none" stroke="#1A1A1A" strokeWidth={0.25} />}
                  {on && <circle cx={r.cx} cy={r.cy} r={rr} fill="none" stroke="#1A1A1A" strokeWidth={0.3} />}
                </g>);
            })}
          </svg>
        </div>
      </div>
      <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)] gap-8 px-8 py-3 border-t border-line flex-1 min-h-[120px] overflow-auto" aria-live="polite">
        <div className="min-w-0">
          <div className="pf-sec">{hover ? "Under the pointer" : "Point at a row"}</div>
          {hover && lib[hover] ? (() => { const p = lib[hover]; return (
            <div className="py-1.5 text-[12.5px]"><div className="flex items-center gap-2"><Marker p={p} /><span className="font-mono text-[11px] text-muted">{p.atlas_id}</span><span className="font-medium truncate">{p.name}</span></div>
              <div className="text-muted text-[11.5px] mt-0.5">{p.typology || "—"} · {years(p)} · {p.context}{p.src?.pages ? ` · ${p.src.pages} pages` : ""}</div>
              <div className="mt-1 flex gap-3 items-center"><Status s={statusOf(p)} />{chosen.has(hover) && <span className="chip">selected</span>}</div></div>); })()
            : <p className="text-muted text-[12px] py-1.5">The project's facts and the state of its presentation appear here.</p>}
        </div>
        <div className="min-w-0">
          <div className="pf-sec">Selected · {selection.ids.length}</div>
          {selection.ids.length === 0 && <p className="text-muted text-[12px] py-1.5">None. Click rows in the Atlas, or tick projects in Projects.</p>}
          <div className="grid grid-cols-2 gap-x-6">
            {selection.ids.map((a) => { const p = lib[a]; return (
              <div key={a} className="pf-row flex items-center gap-2 py-1 text-[12px]">{p && <Marker p={p} />}<span className="font-mono text-[10.5px] text-muted w-7">{a}</span>
                <a className="truncate flex-1 hover:underline" href={p ? href("portfolio/library/" + p.id) : undefined}>{p?.name || m.rows[a]?.name}</a>
                {p && <Status s={statusOf(p)} short />}<button className="text-muted hover:text-ink px-1" title="Deselect" aria-label={`Deselect ${a}`} onClick={() => selection.toggle(a)}>×</button></div>); })}
          </div>
        </div>
      </div>
    </div>
  );
}

function AtlasPreview() {
  const { fail, toast } = useApp();
  const [st, setSt] = useState<any>(null);
  const [folder, setFolder] = useState("");
  const [ports, setPorts] = useState<any[]>([]);
  const [pid, setPid] = useState<number | null>(null);
  const [key, setKey] = useState(0);
  const load = () => api.get<any>("/pf/atlas").then((r) => { setSt(r); if (!folder) setFolder(r.default_source); }).catch(fail);
  useEffect(() => { load(); api.get<any[]>("/pf/portfolios").then((p) => { setPorts(p); if (p[0]) setPid(p[0].id); }).catch(fail); }, []);
  const install = () => api.post("/pf/atlas/install", { folder }).then((r) => { setSt(r); toast("Atlas master installed"); setKey(key + 1); }).catch(fail);
  if (!st) return <div className="p-8 text-muted">Loading…</div>;
  const active = st.templates.find((t: any) => t.id === st.active);
  return (
    <div className="flex-1 overflow-auto">
      <div className="px-8 py-4 grid grid-cols-[minmax(320px,420px)_1fr] gap-8">
        <section>
          <SectionHead title="Master" />
          {active ? (
            <div className="text-[12px] mb-3">
              <div><b>{active.name}</b>, installed {String(active.created_at).replace("T", " ").slice(0, 16)}</div>
              <div className="text-muted break-all">From {active.source}</div>
              <div className="text-muted font-mono">SHA-256 {active.master_sha256.slice(0, 16)}…</div>
            </div>
          ) : <p className="text-muted mb-3">No master installed yet.</p>}
          <label className="label">Folder of an approved Atlas build</label>
          <div className="flex gap-1 mt-1 mb-1"><input className="input" value={folder} onChange={(e) => setFolder(e.target.value)} /><button className="btn" onClick={install}>{active ? "Install again" : "Install"}</button></div>
          <p className="text-muted text-[11px] mb-4">The folder must hold ProjectAtlas_Final_RGB.pdf and ProjectAtlas_Final.svg from the same build. The files are copied; the originals are not changed.</p>
          {st.stale && (
            <>
              <SectionHead title={`Atlas and library: ${st.stale.count} difference(s)`} />
              <p className="text-muted text-[11.5px] mb-2">{st.stale.atlas_projects} projects in the Atlas, {st.stale.library_projects} in the library. Differences are shown, never fixed silently: rebuild the Atlas and install it again.</p>
              <div className="max-h-80 overflow-auto">
                {st.stale.issues.map((i: any, k: number) => (
                  <div key={k} className="text-[12px] py-1 border-b border-line"><span className="font-mono text-muted mr-2">{i.atlas_id}</span>{i.issue}{i.library || i.atlas ? `: library "${i.library}", Atlas "${i.atlas}"` : ""}</div>
                ))}
              </div>
            </>
          )}
        </section>
        <section>
          <SectionHead title="Atlas of a portfolio" right={<select className="input !w-auto !h-6" value={pid || ""} onChange={(e) => setPid(Number(e.target.value))}>{ports.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>} />
          {active && pid ? (
            <div className="grid grid-cols-2 gap-0 border border-line">
              {[0, 1].map((k) => <PageImg key={k + "-" + pid + "-" + key} url={`/api/pf/portfolios/${pid}/atlas.pdf?v=${key}`} page={k} width={900} />)}
            </div>
          ) : <p className="text-muted">Install a master and create a portfolio to see its Atlas.</p>}
          {active && pid && <a className="btn mt-2" href={`/api/pf/portfolios/${pid}/atlas.pdf`} target="_blank" rel="noreferrer">Open as PDF</a>}
        </section>
      </div>
    </div>
  );
}
