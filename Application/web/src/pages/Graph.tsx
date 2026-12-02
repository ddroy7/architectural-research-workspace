// Knowledge Graph: a restrained network of sources, precedents, notes, projects, quotations and your own
// concepts. Every relationship is made by you. Drawn as plain SVG with a small built-in layout; no library.
import { useEffect, useMemo, useRef, useState } from "react";
import { api, cite, docTitle, EDGE_ORIGIN_LABEL, pagePlace, type Annotation, type CitationScan, type Doc, type EdgeOrigin, type KgEdge, type KgGraph, type KgNode, type NoteRow, type PrecedentRow } from "../api";
import { href, useApp, useUi } from "../store";
import { useAi } from "./Assistant";
import { download, ErrorNote, Field, Icon, IconBtn, Inline, Menu, Modal, PageHeader, SidePanel, Snippet, useDebounced, useLoad } from "../ui";

const KIND_COLOR: Record<string, string> = {
  document: "#344F47", quotation: "#7d9a8f", precedent: "#A65F46", note: "#8a8a80", project: "#202020",
  concept: "#b08a3c", theory: "#5b6f8f", method: "#7a5c86", author: "#73736E",
};
const FREE = ["concept", "theory", "method", "author"];
type Pos = Record<number, { x: number; y: number }>;

/** Small force layout (Fruchterman-Reingold). Nodes with a saved position stay where the user put them. */
function layout(nodes: KgNode[], edges: KgEdge[]): Pos {
  const W = 1100, H = 720, pos: Pos = {}, free: number[] = [];
  nodes.forEach((n, i) => {
    if (n.x != null && n.y != null) pos[n.id] = { x: n.x, y: n.y };
    else { const a = (i / Math.max(1, nodes.length)) * Math.PI * 2; pos[n.id] = { x: W / 2 + Math.cos(a) * 170 + (i % 7) * 3, y: H / 2 + Math.sin(a) * 130 + (i % 5) * 3 }; free.push(n.id); }
  });
  if (!free.length) return pos;
  const k = Math.max(95, Math.min(150, Math.sqrt((W * H) / Math.max(1, nodes.length)) * 0.45));
  for (let it = 0; it < 260; it++) {
    const t = 30 * (1 - it / 260) + 0.5, d: Pos = {};
    for (const id of free) d[id] = { x: 0, y: 0 };
    for (const a of free) for (const b of nodes) {
      if (a === b.id) continue;
      let dx = pos[a].x - pos[b.id].x, dy = pos[a].y - pos[b.id].y;
      const dist = Math.max(8, Math.hypot(dx, dy));
      if (dist < 1) { dx = 1; dy = 1; }
      if (dist > k * 2.2) continue; // far nodes do not push each other, so loose nodes stay near the rest
      const f = (k * k) / dist;
      d[a].x += (dx / dist) * f; d[a].y += (dy / dist) * f;
    }
    for (const e of edges) {
      const p = pos[e.source_id], q = pos[e.target_id];
      if (!p || !q) continue;
      const dx = p.x - q.x, dy = p.y - q.y, dist = Math.max(8, Math.hypot(dx, dy)), f = (dist * dist) / k;
      if (d[e.source_id]) { d[e.source_id].x -= (dx / dist) * f; d[e.source_id].y -= (dy / dist) * f; }
      if (d[e.target_id]) { d[e.target_id].x += (dx / dist) * f; d[e.target_id].y += (dy / dist) * f; }
    }
    for (const id of free) {
      d[id].x += (W / 2 - pos[id].x) * 0.12; d[id].y += (H / 2 - pos[id].y) * 0.12;
      const m = Math.max(0.01, Math.hypot(d[id].x, d[id].y));
      pos[id] = { x: pos[id].x + (d[id].x / m) * Math.min(m, t), y: pos[id].y + (d[id].y / m) * Math.min(m, t) };
    }
  }
  return pos;
}

export default function Graph() {
  const { boot, fail, confirm, toast } = useApp();
  const { data: g, error, reload, set } = useLoad<KgGraph>(() => api.get("/graph"), []);
  const [pos, setPos] = useState<Pos>({});
  const [view, setView] = useState({ x: 0, y: 0, k: 1 });
  const [sel, setSel] = useState<number | null>(null);
  const [selEdge, setSelEdge] = useState<number | null>(null);
  const [text, setText] = useState("");
  const [project, setProject] = useState("");
  const [author, setAuthor] = useState("");
  const [yearFrom, setYearFrom] = useState("");
  const [yearTo, setYearTo] = useState("");
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [steps, setSteps] = useState<0 | 1 | 2>(0);
  const [adding, setAdding] = useState(false);
  const [detecting, setDetecting] = useState(false);
  const [panelOpen, setPanelOpen] = useUi<boolean>("graphPanel", true);
  const svgRef = useRef<SVGSVGElement>(null);
  const drag = useRef<null | { kind: "node" | "pan"; id?: number; x: number; y: number; ox: number; oy: number; moved: boolean }>(null);
  const sig = g ? g.nodes.map((n) => `${n.id}:${n.x},${n.y}`).join("|") + "#" + g.edges.length : "";
  const fitted = useRef(false);
  /** Moves and scales the view so that every node is inside the window. */
  const fit = (p: Pos) => {
    const el = svgRef.current, pts = Object.values(p);
    if (!el || !pts.length) return;
    const r = el.getBoundingClientRect();
    const x0 = Math.min(...pts.map((q) => q.x)) - 90, x1 = Math.max(...pts.map((q) => q.x)) + 90;
    const y0 = Math.min(...pts.map((q) => q.y)) - 50, y1 = Math.max(...pts.map((q) => q.y)) + 70;
    const k = Math.max(0.3, Math.min(1.4, r.width / (x1 - x0), r.height / (y1 - y0)));
    setView({ k, x: (r.width - (x0 + x1) * k) / 2, y: (r.height - (y0 + y1) * k) / 2 });
  };
  useEffect(() => {
    if (!g) return;
    const p = layout(g.nodes, g.edges);
    setPos(p);
    if (!fitted.current && g.nodes.length) { fitted.current = true; window.setTimeout(() => fit(p), 0); }
    // eslint-disable-next-line
  }, [sig]);

  const visible = useMemo(() => {
    if (!g) return new Set<number>();
    let ids = new Set(g.nodes.filter((n) => {
      if (hidden.has(n.kind)) return false;
      if (project && !n.projects.includes(Number(project)) && !FREE.includes(n.kind)) return false;
      if (author && (n.kind === "document" || n.kind === "quotation") && !n.authors.toLowerCase().includes(author.toLowerCase())) return false;
      if (author && n.kind === "author" && !n.label.toLowerCase().includes(author.toLowerCase())) return false;
      const y = parseInt(n.year, 10);
      if ((yearFrom || yearTo) && (n.kind === "document" || n.kind === "precedent" || n.kind === "quotation")) {
        if (isNaN(y)) return false;
        if (yearFrom && y < Number(yearFrom)) return false;
        if (yearTo && y > Number(yearTo)) return false;
      }
      return true;
    }).map((n) => n.id));
    if (project) { // free concepts stay only when they touch something of the project
      const touch = new Set<number>();
      for (const e of g.edges) { if (ids.has(e.source_id) && ids.has(e.target_id)) { touch.add(e.source_id); touch.add(e.target_id); } }
      ids = new Set([...ids].filter((id) => { const n = g.nodes.find((x) => x.id === id)!; return !FREE.includes(n.kind) || [...g.edges].some((e) => (e.source_id === id || e.target_id === id) && g.nodes.some((m) => (m.id === e.source_id || m.id === e.target_id) && m.id !== id && m.projects.includes(Number(project)))); }));
    }
    if (steps && sel && ids.has(sel)) {
      let frontier = new Set([sel]); const keep = new Set([sel]);
      for (let s = 0; s < steps; s++) {
        const next = new Set<number>();
        for (const e of g.edges) {
          if (frontier.has(e.source_id) && ids.has(e.target_id) && !keep.has(e.target_id)) next.add(e.target_id);
          if (frontier.has(e.target_id) && ids.has(e.source_id) && !keep.has(e.source_id)) next.add(e.source_id);
        }
        next.forEach((x) => keep.add(x)); frontier = next;
      }
      ids = keep;
    }
    return ids;
  }, [g, hidden, project, author, yearFrom, yearTo, steps, sel]);

  if (error) return <ErrorNote text={error} />;
  if (!g) return <div className="p-6 label">Loading</div>;
  const node = g.nodes.find((n) => n.id === sel) || null;
  const edge = g.edges.find((e) => e.id === selEdge) || null;
  const match = (n: KgNode) => !text.trim() || (n.label + " " + n.sub + " " + n.description).toLowerCase().includes(text.trim().toLowerCase());
  const byId = (id: number) => g.nodes.find((n) => n.id === id)!;

  // ---- pointer handling: drag a node, or drag the background to pan
  const toGraph = (e: { clientX: number; clientY: number }) => { const r = svgRef.current!.getBoundingClientRect(); return { x: (e.clientX - r.left - view.x) / view.k, y: (e.clientY - r.top - view.y) / view.k }; };
  const down = (e: React.MouseEvent, id?: number) => {
    e.stopPropagation();
    drag.current = id ? { kind: "node", id, x: e.clientX, y: e.clientY, ox: pos[id].x, oy: pos[id].y, moved: false } : { kind: "pan", x: e.clientX, y: e.clientY, ox: view.x, oy: view.y, moved: false };
    const move = (ev: MouseEvent) => {
      const d = drag.current; if (!d) return;
      const dx = ev.clientX - d.x, dy = ev.clientY - d.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) d.moved = true;
      if (d.kind === "node") setPos((p) => ({ ...p, [d.id!]: { x: d.ox + dx / view.k, y: d.oy + dy / view.k } }));
      else setView((v) => ({ ...v, x: d.ox + dx, y: d.oy + dy }));
    };
    const up = (ev: MouseEvent) => {
      window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up);
      const d = drag.current; drag.current = null; if (!d) return;
      if (d.kind === "node") {
        if (d.moved) { const p = { x: d.ox + (ev.clientX - d.x) / view.k, y: d.oy + (ev.clientY - d.y) / view.k }; api.post("/graph/layout", { positions: { [d.id!]: [p.x, p.y] } }).catch(fail); set({ ...g, nodes: g.nodes.map((n) => (n.id === d.id ? { ...n, x: p.x, y: p.y } : n)) }); }
        else { setSel(d.id!); setSelEdge(null); setPanelOpen(true); }
      } else if (!d.moved) { setSel(null); setSelEdge(null); }
    };
    window.addEventListener("mousemove", move); window.addEventListener("mouseup", up);
  };
  const wheel = (e: React.WheelEvent) => {
    const r = svgRef.current!.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
    const k = Math.max(0.3, Math.min(3, view.k * (e.deltaY < 0 ? 1.1 : 1 / 1.1)));
    setView({ k, x: mx - ((mx - view.x) / view.k) * k, y: my - ((my - view.y) / view.k) * k });
  };
  const removeNode = async (n: KgNode) => {
    const count = g.edges.filter((e) => e.source_id === n.id || e.target_id === n.id).length;
    if (!(await confirm({ title: `Remove “${n.label.slice(0, 60)}” from the graph?`, body: `The node and its ${count} relationship(s) are removed from the graph. ${FREE.includes(n.kind) ? "" : "The record it points at is not deleted."}`, confirm: "Remove node", danger: true }))) return;
    api.del("/graph/nodes/" + n.id).then(() => { setSel(null); reload(); }).catch(fail);
  };
  const shownEdges = g.edges.filter((e) => visible.has(e.source_id) && visible.has(e.target_id) && pos[e.source_id] && pos[e.target_id]);
  const exp = (fmt: string) => download(`/api/export/graph?format=${fmt}&download=1${project ? "&project=" + project : ""}`);

  return (
    <>
      <PageHeader kicker="05 · Knowledge Graph" title="Knowledge graph"
        right={<>
          <button className="btn-primary" onClick={() => setAdding(true)}><Icon name="plus" size={12} /> Add node</button>
          <button className="btn" onClick={() => setDetecting(true)} title="Search the text of your library documents for the title or DOI of other library documents"><Icon name="search" size={12} /> Detect citations in text</button>
          <Menu align="right" title="Export" button={<><Icon name="download" size={12} /> Export <Icon name="chevD" size={10} /></>} items={[
            { label: "Relationships as CSV", onClick: () => exp("csv") }, { label: "Graph as JSON", onClick: () => exp("json") }, { label: "Readable list (Markdown)", onClick: () => exp("md") },
          ]} />
          <Menu align="right" title="View" button={<>View <Icon name="chevD" size={10} /></>} items={[
            { label: "Fit to window", onClick: () => fit(pos) },
            { label: "Lay out again automatically…", onClick: async () => { if (await confirm({ title: "Lay the graph out again?", body: "Positions you arranged by hand are discarded.", confirm: "Lay out again" })) api.post("/graph/layout", {}).then(() => { fitted.current = false; reload(); }).catch(fail); } },
          ]} />
          <IconBtn icon="panelR" title="Details" active={panelOpen} onClick={() => setPanelOpen(!panelOpen)} />
        </>} />
      <div className="flex items-center gap-2 px-6 h-11 border-b border-line shrink-0 flex-wrap">
        <div className="relative w-[200px]"><Icon name="search" size={12} className="absolute left-2 top-2 text-muted" /><input className="input pl-7" placeholder="Find a node" aria-label="Find a node" value={text} onChange={(e) => setText(e.target.value)} /></div>
        <select className="input w-auto max-w-[190px]" aria-label="Project" value={project} onChange={(e) => setProject(e.target.value)}><option value="">All projects</option>{boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
        <input className="input w-[120px]" placeholder="Author" aria-label="Author" value={author} onChange={(e) => setAuthor(e.target.value)} />
        <input className="input w-[66px] mono" placeholder="Year ≥" aria-label="Year from" value={yearFrom} onChange={(e) => setYearFrom(e.target.value)} />
        <input className="input w-[66px] mono" placeholder="Year ≤" aria-label="Year to" value={yearTo} onChange={(e) => setYearTo(e.target.value)} />
        <label className="flex items-center gap-1.5" title="Needs a selected node"><span className="label">Show</span>
          <select className="input w-auto" aria-label="Neighbourhood" value={steps} disabled={!sel} onChange={(e) => setSteps(Number(e.target.value) as 0 | 1 | 2)}>
            <option value={0}>Whole graph</option><option value={1}>Immediate relationships</option><option value={2}>Extended (two steps)</option>
          </select></label>
        <span className="mono text-muted ml-auto" data-graph-count>{visible.size} of {g.nodes.length} nodes · {shownEdges.length} relationships</span>
      </div>
      <div className="flex-1 min-h-0 flex">
        <div className="flex-1 min-w-0 relative bg-paper" data-graph>
          {g.nodes.length === 0 ? (
            <div className="absolute inset-0 flex items-center justify-center p-10"><div className="max-w-[520px]">
              <div className="h-serif text-[20px] mb-2">The graph is empty</div>
              <p className="text-muted mb-4">It only ever contains what you put in: sources, precedents, notes, quotations and projects from your library, your own concepts, theories and methods, and the relationships you draw between them. Nothing is generated.</p>
              <button className="btn-primary" onClick={() => setAdding(true)}><Icon name="plus" size={12} /> Add the first node</button>
            </div></div>
          ) : (
            <svg ref={svgRef} className="absolute inset-0 w-full h-full select-none" style={{ cursor: "grab" }} onMouseDown={(e) => down(e)} onWheel={wheel}>
              <defs>
                <marker id="kg-arrow" viewBox="0 0 10 10" refX="19" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 1 9 5 0 9z" fill="var(--muted)" /></marker>
                <marker id="kg-arrow-on" viewBox="0 0 10 10" refX="19" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 1 9 5 0 9z" fill="var(--accent2)" /></marker>
              </defs>
              <g transform={`translate(${view.x},${view.y}) scale(${view.k})`}>
                {shownEdges.map((e) => {
                  const a = pos[e.source_id], b = pos[e.target_id], on = selEdge === e.id || sel === e.source_id || sel === e.target_id;
                  const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
                  return (
                    <g key={e.id} data-edge={e.id} onMouseDown={(ev) => { ev.stopPropagation(); setSelEdge(e.id); setSel(null); setPanelOpen(true); }} style={{ cursor: "pointer" }}>
                      <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke="transparent" strokeWidth={10} />
                      <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={on ? "var(--accent2)" : e.origin === "citation" ? "var(--accent)" : "var(--muted)"} strokeWidth={e.origin === "citation" ? 1.6 : 1} strokeDasharray={e.origin === "ai" || e.origin === "detected" ? (e.approved ? "5 3" : "2 3") : undefined} markerEnd={on ? "url(#kg-arrow-on)" : "url(#kg-arrow)"} opacity={on ? 1 : 0.75} />
                      <text x={mx} y={my - 3} textAnchor="middle" fontSize={9} fontFamily='"IBM Plex Mono", monospace' fill={on ? "var(--accent2)" : "var(--muted)"} style={{ paintOrder: "stroke" }} stroke="var(--paper)" strokeWidth={3}>{g.relations[e.relation]}</text>
                    </g>
                  );
                })}
                {g.nodes.filter((n) => visible.has(n.id) && pos[n.id]).map((n) => {
                  const p = pos[n.id], on = sel === n.id, dim = !match(n);
                  const lab = n.label.length > 34 ? n.label.slice(0, 33) + "…" : n.label;
                  return (
                    <g key={n.id} data-node={n.id} transform={`translate(${p.x},${p.y})`} opacity={dim ? 0.22 : 1} onMouseDown={(e) => down(e, n.id)} style={{ cursor: "pointer" }}>
                      {FREE.includes(n.kind) ? <circle r={8} fill="var(--paper)" stroke={KIND_COLOR[n.kind]} strokeWidth={2.2} /> : n.kind === "precedent" ? <rect x={-7.5} y={-7.5} width={15} height={15} fill={KIND_COLOR[n.kind]} /> : <circle r={n.kind === "project" ? 10 : n.kind === "quotation" ? 5 : 7.5} fill={KIND_COLOR[n.kind]} />}
                      {on && <circle r={14} fill="none" stroke="var(--accent2)" strokeWidth={1.5} />}
                      <text y={24} textAnchor="middle" fontSize={11} fontFamily='"Inter Variable", sans-serif' fill="var(--ink)" fontWeight={on ? 600 : 400} style={{ paintOrder: "stroke" }} stroke="var(--paper)" strokeWidth={3.5}>{lab}</text>
                    </g>
                  );
                })}
              </g>
            </svg>
          )}
          <div className="absolute left-3 bottom-3 bg-paper/95 border border-line p-2 text-[11px]" data-legend>
            {Object.entries(g.kinds).map(([k, l]) => (
              <button key={k} aria-pressed={!hidden.has(k)} title={hidden.has(k) ? "Show" : "Hide"} className={"flex items-center gap-1.5 w-full text-left h-[18px] " + (hidden.has(k) ? "opacity-35 line-through" : "")} onClick={() => { const n = new Set(hidden); n.has(k) ? n.delete(k) : n.add(k); setHidden(n); }}>
                <span className="w-2.5 h-2.5 shrink-0" style={FREE.includes(k) ? { border: `2px solid ${KIND_COLOR[k]}`, borderRadius: 99 } : { background: KIND_COLOR[k], borderRadius: k === "precedent" ? 0 : 99 }} />{l}
                <span className="mono text-muted ml-auto pl-3">{g.nodes.filter((n) => n.kind === k).length}</span>
              </button>
            ))}
            <div className="border-t border-line mt-1.5 pt-1.5 text-muted space-y-0.5">
              <div className="flex items-center gap-1.5"><span className="w-5 border-t border-muted" />my connection</div>
              <div className="flex items-center gap-1.5"><span className="w-5 border-t-2 border-accent" />verified citation</div>
              <div className="flex items-center gap-1.5"><span className="w-5 border-t border-dashed border-muted" />suggestion, not verified</div>
            </div>
          </div>
        </div>
        <SidePanel id="graphPanel" side="right" open={panelOpen} defaultWidth={330}>
          <div className="flex-1 overflow-auto" data-graph-panel>
            {node ? <NodePanel key={node.id} g={g} node={node} onChanged={reload} onRemove={() => removeNode(node)} onSelect={(id) => { setSel(id); setSelEdge(null); }} onEdge={(id) => { setSelEdge(id); setSel(null); }} />
              : edge ? <EdgePanel key={edge.id} g={g} edge={edge} byId={byId} onChanged={reload} onDeleted={() => { setSelEdge(null); reload(); }} onSelect={(id) => { setSel(id); setSelEdge(null); }} />
              : <div className="p-5 text-muted">
                  <p className="mb-3">Click a node to see and edit its relationships. Drag nodes to arrange them; positions are remembered. Drag the background to move, scroll to zoom.</p>
                  <p>Lines show how firm a relationship is: your own connection, a citation you checked in the source, or a suggestion waiting for approval (dashed). “Detect citations in text” proposes citations found by a plain text search; they stay marked as not verified.</p>
                </div>}
          </div>
        </SidePanel>
      </div>
      {detecting && <DetectCitations onClose={() => setDetecting(false)} onAdded={(edgeId) => { reload(); setSelEdge(edgeId); setSel(null); setPanelOpen(true); }} />}
      {adding && <AddNode onClose={() => setAdding(false)} onAdded={(n) => { setAdding(false); reload(); setSel(n.id); setSelEdge(null); setPanelOpen(true); toast("Node added.", "ok"); }} />}
    </>
  );
}

function NodePanel({ g, node, onChanged, onRemove, onSelect, onEdge }: { g: KgGraph; node: KgNode; onChanged: () => void; onRemove: () => void; onSelect: (id: number) => void; onEdge: (id: number) => void }) {
  const { fail, toast } = useApp();
  const ai = useAi();
  const [suggesting, setSuggesting] = useState(false);
  const suggest = () => { setSuggesting(true); api.post<{ created: number[]; dropped: { why: string }[] }>("/ai/graph-suggest", { node_id: node.id }).then((r) => { toast(`${r.created.length} suggestion${r.created.length === 1 ? "" : "s"} added as dashed, unapproved lines.${r.dropped.length ? ` ${r.dropped.length} proposal${r.dropped.length === 1 ? " was" : "s were"} dropped: ${[...new Set(r.dropped.map((d) => d.why))].join("; ")}.` : ""}`, "info"); onChanged(); }).catch(fail).finally(() => setSuggesting(false)); };
  const [rel, setRel] = useState("supports");
  const [dir, setDir] = useState<"out" | "in">("out");
  const [origin, setOrigin] = useState<EdgeOrigin>("manual");
  const [target, setTarget] = useState("");
  const [q, setQ] = useState("");
  const [note, setNote] = useState("");
  const edges = g.edges.filter((e) => e.source_id === node.id || e.target_id === node.id);
  const others = g.nodes.filter((n) => n.id !== node.id && (!q.trim() || n.label.toLowerCase().includes(q.trim().toLowerCase())));
  const free = FREE.includes(node.kind);
  const patch = (body: Record<string, unknown>) => api.patch("/graph/nodes/" + node.id, body).then(onChanged).catch(fail);
  const connect = () => api.post("/graph/edges", { source_id: dir === "out" ? node.id : Number(target), target_id: dir === "out" ? Number(target) : node.id, relation: rel, origin, note })
    .then(() => { setTarget(""); setNote(""); setOrigin("manual"); onChanged(); }).catch(fail);  // "verified" must be chosen again each time
  return (
    <div className="p-4" data-node-panel={node.id}>
      <div className="label mb-1 flex items-center gap-2"><span className="w-2.5 h-2.5" style={{ background: KIND_COLOR[node.kind], borderRadius: node.kind === "precedent" ? 0 : 99 }} />{g.kinds[node.kind]}{node.missing && <span className="text-accent2">· record no longer available</span>}</div>
      {free ? <Inline className="h-serif text-[18px] leading-snug" label="Node name" value={node.label} onSave={(v) => v.trim() && patch({ label: v.trim() })} /> : <h2 className="h-serif text-[18px] leading-snug">{node.label}</h2>}
      {node.sub && <div className="mono text-muted mt-0.5">{node.sub}</div>}
      {node.kind !== "quotation" && <Inline multiline className="text-[13px] mt-2" label="Description" placeholder={free ? "What you mean by this (your own words)" : "Why it matters in the graph (optional)"} value={node.description} onSave={(v) => patch({ description: v })} />}
      <div className="flex flex-wrap gap-1.5 mt-3">
        {node.href && <a className="btn" href={"#/" + node.href}><Icon name="ext" size={12} /> Open {node.kind === "document" || node.kind === "quotation" ? "source" : g.kinds[node.kind].toLowerCase()}</a>}
        {free && <select className="input w-auto" aria-label="Kind" value={node.kind} onChange={(e) => patch({ kind: e.target.value })}>{FREE.map((k) => <option key={k} value={k}>{g.kinds[k]}</option>)}</select>}
        {ai && node.kind === "document" && <button className="btn" disabled={suggesting} title="The local model reads this document and proposes relations to the other nodes. Each proposal needs wording that is really in the document, and stays an unapproved suggestion." onClick={suggest}>{suggesting ? "Reading" : "Suggest relationships (AI)"}</button>}
        <button className="btn-danger" onClick={onRemove}><Icon name="trash" size={12} /> Remove</button>
      </div>

      <div className="label text-ink mt-6 mb-1 h-7 border-b border-line flex items-center">Relationships <span className="mono text-muted ml-2">{edges.length}</span></div>
      {edges.length === 0 && <p className="text-muted py-2">None yet.</p>}
      {edges.map((e) => {
        const out = e.source_id === node.id, other = g.nodes.find((n) => n.id === (out ? e.target_id : e.source_id))!;
        return (
          <div key={e.id} className="py-1.5 border-b border-line" data-rel={e.id}>
            <button className="mono text-[10.5px] hover:text-accent2" style={{ color: e.origin === "citation" ? "var(--accent)" : e.origin === "ai" || e.origin === "detected" ? "var(--accent2)" : "var(--muted)" }} onClick={() => onEdge(e.id)} title="Edit this relationship">{out ? "" : "← "}{g.relations[e.relation]}{out ? " →" : ""} · {EDGE_ORIGIN_LABEL[e.origin].toLowerCase()}{e.origin === "ai" && !e.approved ? " (not approved)" : ""}{e.origin === "detected" ? (e.approved ? " (approved by me)" : " (not approved)") : ""}</button>
            <button className="block text-left font-serif text-[13.5px] hover:text-accent" onClick={() => onSelect(other.id)}>{other.label}</button>
            {e.note && <div className="text-muted text-[12px]">{e.note}</div>}
          </div>
        );
      })}

      <div className="label text-ink mt-6 mb-2 h-7 border-b border-line flex items-center">Add relationship</div>
      <div className="grid grid-cols-2 gap-2">
        <select className="input" aria-label="Direction" value={dir} onChange={(e) => setDir(e.target.value as "out" | "in")}><option value="out">This node →</option><option value="in">→ this node</option></select>
        <select className="input" aria-label="Relationship type" value={rel} onChange={(e) => setRel(e.target.value)}>{Object.entries(g.relations).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
      </div>
      <input className="input mt-2" placeholder="Filter the other nodes" aria-label="Filter the other nodes" value={q} onChange={(e) => setQ(e.target.value)} />
      <select className="input mt-2" size={Math.min(6, Math.max(2, others.length))} aria-label="Other node" value={target} onChange={(e) => setTarget(e.target.value)} style={{ height: "auto" }}>
        {others.map((n) => <option key={n.id} value={n.id}>{g.kinds[n.kind]}: {n.label.slice(0, 60)}</option>)}
      </select>
      {others.length === 0 && <p className="text-muted text-[12px] mt-1">No other node matches. Use “Add node” first.</p>}
      <select className="input mt-2" aria-label="How firm is it" value={origin} onChange={(e) => setOrigin(e.target.value as EdgeOrigin)}>
        <option value="manual">My own connection</option><option value="citation">Citation I verified in the source</option>
      </select>
      <input className="input mt-2" placeholder="Note (optional)" aria-label="Note" value={note} onChange={(e) => setNote(e.target.value)} />
      <button className="btn-primary mt-2" disabled={!target} onClick={connect}>Add relationship</button>
    </div>
  );
}

function EdgePanel({ g, edge, byId, onChanged, onDeleted, onSelect }: { g: KgGraph; edge: KgEdge; byId: (id: number) => KgNode; onChanged: () => void; onDeleted: () => void; onSelect: (id: number) => void }) {
  const { fail, confirm } = useApp();
  const a = byId(edge.source_id), b = byId(edge.target_id);
  const patch = (body: Record<string, unknown>) => api.patch("/graph/edges/" + edge.id, body).then(onChanged).catch(fail);
  const docId = [a, b].map((n) => (n.kind === "document" ? n.ref_id : null)).filter(Boolean)[0] as number | undefined;
  const { data: quotes } = useLoad<Annotation[]>(() => (docId ? api.get("/annotations", { doc_id: docId, kind: "quote,highlight" }) : Promise.resolve([])), [docId]);
  return (
    <div className="p-4" data-edge-panel={edge.id}>
      <div className="label mb-2">Relationship</div>
      <button className="block text-left font-serif text-[15px] hover:text-accent" onClick={() => onSelect(a.id)}>{a.label}</button>
      <select className="input my-2" aria-label="Relationship type" value={edge.relation} onChange={(e) => patch({ relation: e.target.value })}>{Object.entries(g.relations).map(([k, l]) => <option key={k} value={k}>{l} →</option>)}</select>
      <button className="block text-left font-serif text-[15px] hover:text-accent" onClick={() => onSelect(b.id)}>{b.label}</button>
      <button className="btn mt-3" onClick={() => patch({ reverse: true })}>Reverse direction</button>
      <Field label="How firm is it">
        <select className="input mt-4" value={edge.origin} onChange={(e) => patch({ origin: e.target.value })}>
          <option value="manual">My own connection</option><option value="citation">Citation I verified in the source</option>{edge.origin === "ai" && <option value="ai">AI suggestion</option>}{edge.origin === "detected" && <option value="detected">Detected in text, not verified</option>}
        </select>
      </Field>
      {edge.origin === "ai" && <label className="flex items-center gap-2 mb-3"><input type="checkbox" checked={!!edge.approved} onChange={(e) => patch({ approved: e.target.checked })} /> Approved by me</label>}
      {edge.origin === "detected" && (
        <div className="mb-3" data-detected>
          <label className="flex items-center gap-2"><input type="checkbox" checked={!!edge.approved} onChange={(e) => patch({ approved: e.target.checked })} /> Approved by me</label>
          <p className="text-muted text-[12px] mt-1">Found by a text search for the title or DOI, not by reading. Approving keeps it marked as detected. Choose “Citation I verified in the source” above only after you checked the passage yourself.</p>
        </div>
      )}
      <div className="label mb-1">Note</div>
      <Inline multiline label="Note" placeholder="Why these are connected" value={edge.note} onSave={(v) => patch({ note: v })} />
      <div className="label mt-4 mb-1">Evidence</div>
      {edge.quote ? (
        <div className="pl-3 border-l-2 border-accent2">
          <a className="font-serif text-[13.5px] hover:text-accent" href={href("read/" + edge.quote_doc, { page: (edge.quote_page || 0) + 1, ann: edge.annotation_id })}>“{edge.quote}”</a>
          <div className="mono text-muted text-[10.5px]">{edge.quote_place || pagePlace({ page_index: edge.quote_page || 0, doc_ext: edge.quote_ext }, true)} <button className="underline ml-2" onClick={() => patch({ annotation_id: null })}>detach</button></div>
        </div>
      ) : docId ? (
        <select className="input" aria-label="Evidence quotation" value="" onChange={(e) => e.target.value && patch({ annotation_id: Number(e.target.value) })}>
          <option value="">{quotes && quotes.length ? "Attach a saved quotation from the source…" : "The source has no saved quotations yet"}</option>
          {quotes?.filter((x) => x.text).map((x) => <option key={x.id} value={x.id}>{pagePlace(x)}: {x.text.slice(0, 70)}</option>)}
        </select>
      ) : <p className="text-muted text-[12px]">Evidence can be attached when one end is a source with saved quotations.</p>}
      <div className="mt-5"><button className="btn-danger" onClick={async () => { if ((edge.note || edge.annotation_id) && !(await confirm({ title: "Delete this relationship?", body: "Its note and its link to the evidence quotation are deleted. The two nodes and the quotation itself stay.", confirm: "Delete relationship", danger: true }))) return; api.del("/graph/edges/" + edge.id).then(onDeleted).catch(fail); }}><Icon name="trash" size={12} /> Delete relationship</button></div>
    </div>
  );
}

/** Candidates for "cites" relationships found by a plain text search. Nothing enters the graph until the user adds it. */
function DetectCitations({ onClose, onAdded }: { onClose: () => void; onAdded: (edgeId: number) => void }) {
  const { fail, toast } = useApp();
  const { data, error, loading, reload } = useLoad<CitationScan>(() => api.get("/graph/detect-citations"), []);
  const pair = (c: CitationScan["candidates"][number]) => ({ source_doc: c.source.id, target_doc: c.target.id });
  const accept = (c: CitationScan["candidates"][number]) => api.post<{ edge: KgEdge }>("/graph/detect-citations/accept", pair(c))
    .then((r) => { toast("Added as a suggestion: detected in text, not verified.", "ok"); onAdded(r.edge.id); reload(); }).catch(fail);
  const dismiss = (c: CitationScan["candidates"][number]) => api.post("/graph/detect-citations/dismiss", pair(c)).then(reload).catch(fail);
  return (
    <Modal title="Citations detected in text" onClose={onClose} width={760} footer={<>
      {data && data.dismissed > 0 && <button className="btn mr-auto" onClick={() => api.post("/graph/detect-citations/dismiss", { restore: true }).then(reload).catch(fail)}>Show the {data.dismissed} dismissed again</button>}
      <button className="btn" onClick={onClose}>Close</button></>}>
      <p className="text-muted mb-3">{data?.method || "Searching the extracted text of your library."} Scanned PDFs without text and citations written in another form are not found.</p>
      {error && <ErrorNote text={error} />}
      {loading && !data && <p className="label">Searching</p>}
      {data && data.candidates.length === 0 && <p className="py-3" data-no-candidates>No new candidates.{data.already_in_graph ? ` ${data.already_in_graph} detected pair${data.already_in_graph === 1 ? " is" : "s are"} already in the graph.` : ""}</p>}
      <div data-candidates>
        {data?.candidates.map((c) => (
          <div key={c.source.id + ":" + c.target.id} className="py-3 border-t border-line" data-candidate={`${c.source.id}:${c.target.id}`}>
            <div className="flex items-start gap-3">
              <div className="flex-1 min-w-0">
                <div className="font-serif text-[14.5px] leading-snug">{c.source.title} <span className="mono text-muted text-[11px]">{c.source.cite}</span></div>
                <div className="label my-0.5">may cite →</div>
                <div className="font-serif text-[14.5px] leading-snug">{c.target.title} <span className="mono text-muted text-[11px]">{c.target.cite}</span></div>
              </div>
              <button className="btn-primary whitespace-nowrap" onClick={() => accept(c)}>Add as suggestion</button>
              <button className="btn" onClick={() => dismiss(c)}>Dismiss</button>
            </div>
            {c.matches.map((m) => (
              <div key={m.by} className="mt-2 pl-3 border-l-2 border-accent2 text-[12.5px]">
                <a className="label hover:text-accent" href={href("read/" + c.source.id, { page: m.page_index + 1 })}>{m.by === "doi" ? "DOI" : "Exact title"} found on {m.place} of the first document{m.pages > 1 ? ` and ${m.pages - 1} more` : ""} · open the passage</a>
                <div className="text-muted"><Snippet text={m.snippet} /></div>
                {m.doi_source === "detected" && <div className="text-accent2 text-[12px]">The DOI of the second document was itself read automatically from its text and is not verified.</div>}
              </div>
            ))}
          </div>
        ))}
      </div>
    </Modal>
  );
}

function AddNode({ onClose, onAdded }: { onClose: () => void; onAdded: (n: KgNode) => void }) {
  const { boot, fail } = useApp();
  const [tab, setTab] = useState<string>("concept");
  const [label, setLabel] = useState("");
  const [text, setText] = useState("");
  const dq = useDebounced(text, 200);
  const add = (body: Record<string, unknown>) => api.post<KgNode>("/graph/nodes", body).then(onAdded).catch(fail);
  const { data } = useLoad<{ id: number; title: string; sub: string }[]>(async () => {
    if (tab === "document") return (await api.get<{ items: Doc[] }>("/documents", { q: dq, limit: 60, sort: dq ? "title" : "added", dir: dq ? "asc" : "desc" })).items.map((d) => ({ id: d.id, title: docTitle(d), sub: cite(d) }));
    if (tab === "precedent") return (await api.get<{ items: PrecedentRow[] }>("/precedents", { q: dq })).items.map((p) => ({ id: p.id, title: p.name, sub: [p.architect, p.year].filter(Boolean).join(" · ") }));
    if (tab === "note") return (await api.get<NoteRow[]>("/notes", { q: dq, limit: 60 })).map((n) => ({ id: n.id, title: n.title || n.excerpt || "Untitled note", sub: n.kind }));
    if (tab === "quotation") return (await api.get<Annotation[]>("/annotations", { kind: "quote,highlight", q: dq, limit: 80 })).filter((a) => a.text).map((a) => ({ id: a.id, title: `“${a.text}”`, sub: `${cite({ authors: a.doc_authors, year: a.doc_year }) || docTitle({ title: a.doc_title })} · ${pagePlace(a)}` }));
    if (tab === "project") return boot.projects.map((p) => ({ id: p.id, title: p.name, sub: p.subtitle }));
    return [];
  }, [tab, dq]);
  const TABS: [string, string][] = [["concept", "Concept"], ["theory", "Theory"], ["method", "Method"], ["author", "Author"], ["document", "Source"], ["quotation", "Quotation"], ["precedent", "Precedent"], ["note", "Note"], ["project", "Project"]];
  return (
    <Modal title="Add a node" width={680} onClose={onClose}>
      <div className="flex flex-wrap border-b border-line mb-3" role="tablist">{TABS.map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} className={"tab px-2.5 " + (tab === k ? "tab-on" : "")} onClick={() => { setTab(k); setText(""); }}>{l}</button>)}</div>
      {FREE.includes(tab) ? (
        <form onSubmit={(e) => { e.preventDefault(); label.trim() && add({ kind: tab, label }); }}>
          <p className="text-muted mb-3">{tab === "author" ? "An author as a node of its own, to connect several works or ideas to." : "Your own term. Name it the way you use it in your writing."}</p>
          <div className="flex gap-2"><input autoFocus className="input flex-1" aria-label="Name" placeholder="Name" value={label} onChange={(e) => setLabel(e.target.value)} /><button className="btn-primary" disabled={!label.trim()}>Add</button></div>
        </form>
      ) : (
        <>
          {tab !== "project" && <input autoFocus className="input mb-2" placeholder="Search" aria-label="Search" value={text} onChange={(e) => setText(e.target.value)} />}
          <div className="max-h-[44vh] overflow-auto border-t border-line" data-node-choices>
            {data?.map((r) => (
              <button key={r.id} className="block w-full text-left py-1.5 border-b border-line hover:bg-wash" onClick={() => add({ kind: tab, ref_id: r.id })}>
                <span className="font-serif text-[13.5px] line-clamp-2">{r.title}</span><span className="mono text-muted text-[10.5px]">{r.sub}</span>
              </button>
            ))}
            {data && data.length === 0 && <p className="py-4 text-muted">Nothing found. The graph only links to records that already exist in Research Workspace.</p>}
          </div>
        </>
      )}
    </Modal>
  );
}
