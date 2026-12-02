// Portfolio Studio: a large page viewer that renders the PDF page itself with PDF.js (never an enlarged thumbnail).
// Zoom (fit page, fit width, actual size, steps, Cmd/Ctrl + wheel or pinch), pan by dragging, full screen, previous
// and next with the keyboard. Sharp at every zoom: a whole-page picture is shown at once and the visible part is
// rendered again at the screen's resolution after each zoom or scroll.
import { type ReactNode, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { pdfjs, PDF_OPTS } from "../../pdf";
import { PageImg, serverPage } from "./pf";

export interface ViewerPage {
  key: string; url: string; page: number; rotate?: number; split?: "left" | "right";
  title: string;            // e.g. "P01 Riverside Library"
  source?: string;          // e.g. "Source page 4 of 12"
  assigned?: string;        // e.g. "Portfolio page 09" or "removed from this portfolio"
  excluded?: boolean;
}

const docs = new Map<string, Promise<any>>();
function openDoc(url: string) {
  if (!docs.has(url)) {
    docs.set(url, pdfjs.getDocument({ url, ...PDF_OPTS }).promise.catch(() => null));
    if (docs.size > 6) {
      const [first] = docs.keys();
      const old = docs.get(first);
      docs.delete(first);
      old?.then((d) => d?.destroy?.()).catch(() => {});
    }
  }
  return docs.get(url)!;
}

const SRV_MAX = 4000;                 // widest colour-managed page image asked from the server
const PX_PER_PT = 96 / 72;            // "actual size": one PDF point is 1/72 inch, one CSS pixel 1/96 inch
const STEPS = [0.1, 0.15, 0.25, 0.33, 0.5, 0.67, 0.75, 1, 1.25, 1.5, 2, 3, 4, 6, 8];
type Zoom = "page" | "width" | number;  // a number is a factor of the actual size

/** The page itself, zoomable and pannable. */
export function PdfPageView({ p, zoom, setZoom, onScale }: { p: ViewerPage; zoom: Zoom; setZoom: (z: Zoom) => void; onScale?: (actual: number) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const sizer = useRef<HTMLDivElement>(null);
  const detail = useRef<HTMLCanvasElement>(null);
  const [pg, setPg] = useState<any>(null);
  const [err, setErr] = useState("");
  const [base, setBase] = useState<string | null>(null);
  const [cs, setCs] = useState({ w: 800, h: 600 });
  const task = useRef<any>(null);
  const anchor = useRef<{ fx: number; fy: number; px: number; py: number } | null>(null);
  const rot = ((pg?.rotate || 0) + (p.rotate || 0)) % 360;

  useEffect(() => {
    let live = true;
    setPg(null); setBase(null); setErr("");
    openDoc(p.url).then(async (doc) => {
      if (!doc) { if (live) setErr("The PDF could not be opened."); return; }
      try { const g = await doc.getPage(p.page + 1); if (live) setPg(g); }
      catch { if (live) setErr("This page could not be read."); }
    });
    return () => { live = false; };
  }, [p.url, p.page]);

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setCs({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    setCs({ w: el.clientWidth, h: el.clientHeight });
    return () => ro.disconnect();
  }, []);

  const vp1 = pg ? pg.getViewport({ scale: 1, rotation: rot }) : null;
  const fullW = vp1?.width || 1190, fullH = vp1?.height || 842;
  const cw = p.split ? fullW / 2 : fullW;
  const ox = p.split === "right" ? fullW / 2 : 0;
  const pad = 24;
  const s = zoom === "page" ? Math.max(0.02, Math.min((cs.w - pad * 2) / cw, (cs.h - pad * 2) / fullH))
    : zoom === "width" ? Math.max(0.02, (cs.w - pad * 2 - 14) / cw) : zoom * PX_PER_PT;
  useEffect(() => { onScale?.(s / PX_PER_PT); }, [s]);

  // Portfolio Studio files: the whole page drawn by macOS (colour-managed, like Acrobat), as wide as the zoom needs
  // up to 4000 pixels; PDF.js only for other files, extra rotation, or closer zoom
  const srvW = !p.rotate && pg ? Math.min(SRV_MAX, Math.max(1800, Math.ceil((s * (window.devicePixelRatio || 1) * fullW) / 600) * 600)) : 0;
  const srvUrl = srvW ? serverPage(p.url, p.page, srvW, true) : null;
  useEffect(() => {
    if (!srvUrl) return;
    let live = true;
    const i = new Image();
    i.onload = () => { if (live) setBase(srvUrl); };
    i.src = srvUrl;
    return () => { live = false; };
  }, [srvUrl]);
  // the whole page once, about 1800 pixels wide: shown immediately at any zoom
  useEffect(() => {
    if (!pg || serverPage(p.url, p.page, 1) && !p.rotate) return;
    let live = true;
    const sc = Math.min(1800 / fullW, 3);
    const v = pg.getViewport({ scale: sc, rotation: rot });
    const c = document.createElement("canvas");
    c.width = Math.ceil(v.width); c.height = Math.ceil(v.height);
    const t = pg.render({ canvasContext: c.getContext("2d")!, viewport: v });
    t.promise.then(() => { if (live) setBase(c.toDataURL("image/png")); }).catch(() => {});
    return () => { live = false; t.cancel?.(); };
  }, [pg, rot]);

  // the visible part again at full resolution
  const renderDetail = useCallback(() => {
    const el = box.current, sz = sizer.current, cv = detail.current;
    if (!pg || !el || !sz || !cv) return;
    const dpr = window.devicePixelRatio || 1;
    const baseScale = srvUrl ? SRV_MAX / fullW : Math.min(1800 / fullW, 3);
    if (s * dpr <= baseScale * 1.05) { cv.style.display = "none"; return; }
    // layout units (offset and scroll), not screen rectangles: they stay right when the page is zoomed by the browser
    const left = el.scrollLeft - sz.offsetLeft, top = el.scrollTop - sz.offsetTop;
    const x0 = Math.max(0, left), y0 = Math.max(0, top);
    const x1 = Math.min(sz.offsetWidth, left + el.clientWidth), y1 = Math.min(sz.offsetHeight, top + el.clientHeight);
    const w = Math.floor(x1 - x0), h = Math.floor(y1 - y0);
    if (w <= 0 || h <= 0) return;
    task.current?.cancel?.();
    const off = document.createElement("canvas");
    off.width = Math.ceil(w * dpr); off.height = Math.ceil(h * dpr);
    const v = pg.getViewport({ scale: s * dpr, rotation: rot });
    const t = pg.render({ canvasContext: off.getContext("2d")!, viewport: v, transform: [1, 0, 0, 1, -(x0 + ox * s) * dpr, -y0 * dpr] });
    task.current = t;
    t.promise.then(() => {
      cv.width = off.width; cv.height = off.height;
      cv.getContext("2d")!.drawImage(off, 0, 0);
      Object.assign(cv.style, { display: "block", left: x0 + "px", top: y0 + "px", width: w + "px", height: h + "px" });
    }).catch(() => {});
  }, [pg, s, rot, ox, fullW, srvUrl]);

  const timer = useRef<number>(0);
  const later = useCallback(() => { window.clearTimeout(timer.current); timer.current = window.setTimeout(renderDetail, 120); }, [renderDetail]);
  useEffect(() => { if (detail.current) detail.current.style.display = "none"; later(); }, [s, pg, rot, cs.w, cs.h, later]);

  // keep the point under the pointer in place while zooming
  useLayoutEffect(() => {
    const a = anchor.current, el = box.current, sz = sizer.current;
    if (!a || !el || !sz) return;
    anchor.current = null;
    el.scrollLeft = sz.offsetLeft + a.fx * sz.offsetWidth - a.px;
    el.scrollTop = sz.offsetTop + a.fy * sz.offsetHeight - a.py;
  }, [s]);
  const zoomAt = (factor: number, px?: number, py?: number) => {
    const el = box.current, sz = sizer.current;
    if (el && sz) {
      const x = px ?? el.clientWidth / 2, y = py ?? el.clientHeight / 2;
      anchor.current = { fx: (el.scrollLeft + x - sz.offsetLeft) / sz.offsetWidth, fy: (el.scrollTop + y - sz.offsetTop) / sz.offsetHeight, px: x, py: y };
    }
    setZoom(Math.min(8, Math.max(0.05, (s / PX_PER_PT) * factor)));
  };
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const wheel = (e: WheelEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      e.preventDefault();
      const r = el.getBoundingClientRect();
      zoomAt(Math.exp(-e.deltaY * 0.01), e.clientX - r.left, e.clientY - r.top);
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  });

  const drag = useRef<{ x: number; y: number; l: number; t: number } | null>(null);
  const canPan = () => { const el = box.current; return !!el && (el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1); };
  return (
    <div ref={box} className={"absolute inset-0 overflow-auto bg-[#3a3a38] " + (canPan() ? "cursor-grab active:cursor-grabbing" : "")}
      onScroll={later}
      onDoubleClick={(e) => { const r = box.current!.getBoundingClientRect(); if (zoom === "page") zoomAt(2.5, e.clientX - r.left, e.clientY - r.top); else setZoom("page"); }}
      onMouseDown={(e) => { if (e.button !== 0 || !canPan()) return; e.preventDefault(); drag.current = { x: e.clientX, y: e.clientY, l: box.current!.scrollLeft, t: box.current!.scrollTop }; }}
      onMouseMove={(e) => { const d = drag.current; if (!d) return; box.current!.scrollLeft = d.l - (e.clientX - d.x); box.current!.scrollTop = d.t - (e.clientY - d.y); }}
      onMouseUp={() => { drag.current = null; }} onMouseLeave={() => { drag.current = null; }}
      data-testid="pdf-page-view">
      {/* auto margins centre the page while it is smaller than the view, and never cut off its left or top when it is larger */}
      <div className="min-w-full min-h-full w-max flex" style={{ padding: pad }}>
        <div ref={sizer} className="relative shrink-0 m-auto bg-white shadow-[0_2px_14px_rgba(0,0,0,0.45)] overflow-hidden" style={{ width: cw * s, height: fullH * s }}>
          {base && <img src={base} alt={p.title} draggable={false} className="absolute top-0 max-w-none select-none" style={{ width: fullW * s, height: fullH * s, left: -ox * s }} />}
          <canvas ref={detail} className="absolute pointer-events-none" style={{ display: "none" }} />
          {!base && !err && <div className="absolute inset-0 flex items-center justify-center text-muted text-[12px]">Rendering…</div>}
          {err && <div className="absolute inset-0 flex items-center justify-center text-accent2 text-[12px]">{err}</div>}
        </div>
      </div>
    </div>
  );
}

/** Zoom buttons shared by the viewer and the project page. */
export function ZoomBar({ zoom, setZoom, actual, onFull, full }: { zoom: Zoom; setZoom: (z: Zoom) => void; actual: number; onFull?: () => void; full?: boolean }) {
  const step = (d: number) => {
    const cur = actual;
    const next = d > 0 ? STEPS.find((x) => x > cur * 1.01) : [...STEPS].reverse().find((x) => x < cur * 0.99);
    setZoom(next ?? (d > 0 ? 8 : 0.1));
  };
  const b = "h-7 px-2 text-[12px] border border-white/25 rounded hover:bg-white/10 disabled:opacity-40";
  const on = (x: boolean) => x ? " bg-white/15" : "";
  return (
    <div className="flex items-center gap-1 text-white">
      <button className={b} onClick={() => step(-1)} title="Zoom out (−)" aria-label="Zoom out">−</button>
      <span className="w-12 text-center font-mono text-[11.5px]" aria-live="polite">{Math.round(actual * 100)}%</span>
      <button className={b} onClick={() => step(1)} title="Zoom in (+)" aria-label="Zoom in">+</button>
      <button className={b + on(zoom === "page")} onClick={() => setZoom("page")} title="Fit page (0)">Fit page</button>
      <button className={b + on(zoom === "width")} onClick={() => setZoom("width")} title="Fit width (W)">Fit width</button>
      <button className={b + on(zoom === 1)} onClick={() => setZoom(1)} title="Actual size: the printed size of the page (1)">Actual size</button>
      {onFull && <button className={b} onClick={onFull} title="Full screen (F)">{full ? "Exit full screen" : "Full screen"}</button>}
    </div>
  );
}

function useFullscreen(ref: React.RefObject<HTMLElement>) {
  const [real, setReal] = useState(false);
  const [fill, setFill] = useState(false);    // where the system refuses full screen: the viewer fills the window
  useEffect(() => {
    const f = () => setReal(document.fullscreenElement === ref.current);
    document.addEventListener("fullscreenchange", f);
    return () => document.removeEventListener("fullscreenchange", f);
  }, []);
  const toggle = () => {
    if (fill) return setFill(false);
    if (document.fullscreenElement) { document.exitFullscreen().catch(() => {}); return; }
    const el = ref.current;
    if (!el?.requestFullscreen || !document.fullscreenEnabled) return setFill(true);
    el.requestFullscreen().catch(() => setFill(true));
    // some embedded browsers neither enter full screen nor refuse: fall back after a moment
    window.setTimeout(() => { if (document.fullscreenElement !== el) setFill(true); }, 600);
  };
  return { full: real || fill, fill, toggle, exitFill: () => setFill(false) };
}

/** The viewer: one page large, its facts, previous and next, and actions (remove or restore in a portfolio). */
export function PageViewer({ pages, index, onIndex, onClose, inline, actions, strip = true, title }: {
  pages: ViewerPage[]; index: number; onIndex: (i: number) => void; onClose?: () => void; inline?: boolean;
  actions?: (p: ViewerPage, i: number) => ReactNode; strip?: boolean; title?: ReactNode;
}) {
  const root = useRef<HTMLDivElement>(null);
  const [zoom, setZoom] = useState<Zoom>("page");
  const [actual, setActual] = useState(1);
  const { full, fill, toggle, exitFill } = useFullscreen(root);
  const p = pages[Math.min(index, pages.length - 1)];
  const go = (d: number) => { const n = index + d; if (n >= 0 && n < pages.length) onIndex(n); };
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
      if (inline && !root.current?.contains(document.activeElement) && document.activeElement !== document.body) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const k = e.key;
      if (k === "ArrowRight" || k === "PageDown" || (k === "ArrowDown" && zoom === "page")) { e.preventDefault(); go(1); }
      else if (k === "ArrowLeft" || k === "PageUp" || (k === "ArrowUp" && zoom === "page")) { e.preventDefault(); go(-1); }
      else if (k === "Home") { e.preventDefault(); onIndex(0); }
      else if (k === "End") { e.preventDefault(); onIndex(pages.length - 1); }
      else if (k === "+" || k === "=") { e.preventDefault(); setZoom(Math.min(8, actual * 1.25)); }
      else if (k === "-" || k === "_") { e.preventDefault(); setZoom(Math.max(0.05, actual / 1.25)); }
      else if (k === "0") setZoom("page");
      else if (k === "w" || k === "W") setZoom("width");
      else if (k === "1") setZoom(1);
      else if (k === "f" || k === "F") toggle();
      else if (k === "Escape" && fill) { e.preventDefault(); exitFill(); }
      else if (k === "Escape" && !document.fullscreenElement && onClose) { e.preventDefault(); onClose(); }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });
  // the strip keeps the current page in view
  const stripRef = useRef<HTMLDivElement>(null);
  useEffect(() => { stripRef.current?.querySelector(`[data-i="${index}"]`)?.scrollIntoView({ block: "nearest", inline: "center" }); }, [index]);
  if (!p) return null;
  const body = (
    <div ref={root} tabIndex={-1} className={"flex flex-col bg-[#2b2b29] text-white outline-none " + (fill ? "fixed inset-0 z-[70]" : inline ? "h-full min-h-[420px]" : "w-full h-full")}
      role={inline ? "region" : "dialog"} aria-label="Page viewer">
      <div className="flex items-center gap-3 px-3 py-2 border-b border-white/10 flex-wrap">
        <div className="min-w-0 flex-1">
          <div className="text-[13px] font-medium truncate">{title || p.title}</div>
          <div className="text-[11.5px] text-white/70 flex gap-3 flex-wrap">
            {p.source && <span>{p.source}</span>}
            {p.assigned && <span className={p.excluded ? "text-[#ffb4a8]" : "text-white"}>{p.assigned}</span>}
            <span className="font-mono">{index + 1} / {pages.length}</span>
          </div>
        </div>
        {actions?.(p, index)}
        <ZoomBar zoom={zoom} setZoom={setZoom} actual={actual} onFull={toggle} full={full} />
        <div className="flex items-center gap-1">
          <button className="h-7 px-2 border border-white/25 rounded hover:bg-white/10 disabled:opacity-40 text-[12px]" disabled={index <= 0} onClick={() => go(-1)} title="Previous page (←)" aria-label="Previous page">‹ Previous</button>
          <button className="h-7 px-2 border border-white/25 rounded hover:bg-white/10 disabled:opacity-40 text-[12px]" disabled={index >= pages.length - 1} onClick={() => go(1)} title="Next page (→)" aria-label="Next page">Next ›</button>
        </div>
        {onClose && <button className="h-7 px-2 border border-white/25 rounded hover:bg-white/10 text-[12px]" onClick={onClose} title="Close (Esc)" aria-label="Close the viewer">Close</button>}
      </div>
      <div className="relative flex-1 min-h-0">
        <PdfPageView key={p.key + "|" + p.url} p={p} zoom={zoom} setZoom={setZoom} onScale={setActual} />
        {p.excluded && <div className="absolute top-3 left-1/2 -translate-x-1/2 bg-[#7a2a1d] text-white text-[12px] px-3 py-1 rounded pointer-events-none">Removed from this portfolio</div>}
      </div>
      {strip && pages.length > 1 && (
        <div ref={stripRef} className="flex gap-1.5 overflow-x-auto px-2 py-1.5 border-t border-white/10 bg-[#232321]">
          {pages.map((q, i) => (
            <button key={q.key} data-i={i} onClick={() => onIndex(i)} title={`${q.title} · ${q.source || ""}`}
              className={"shrink-0 w-[74px] border-2 " + (i === index ? "border-white" : "border-transparent hover:border-white/40") + (q.excluded ? " opacity-40" : "")}>
              <PageImg url={q.url} page={q.page} width={150} rotate={q.rotate} split={q.split} />
              <div className="text-[9.5px] font-mono text-white/70 truncate">{(q.assigned || "").replace(/^Portfolio page /, "").split(" · ")[0] || i + 1}</div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
  if (inline) return body;
  return <div className="fixed inset-0 z-50 bg-black/70 p-4 flex" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose?.(); }}>{body}</div>;
}
