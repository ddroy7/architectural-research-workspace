// Timeline and map views of the precedent archive. Both only arrange what the user has entered:
// the timeline reads the completion year, the map reads coordinates typed on the precedent sheet.
// Nothing is looked up, geocoded or guessed, and no map tiles are loaded from the internet.
import { useEffect, useRef, useState } from "react";
import { COORD_PRECISION_LABEL, LOCATION_TYPE_LABEL, NO_MAP_TYPES, periodText, type PrecedentRow } from "../api";
import { href, nav } from "../store";
import { Icon, IconBtn } from "../ui";
import { BORDERS_PATH, LAND_PATH, OUTLINE_SOURCE } from "../worldOutline";

/** The first four-digit number in the completion year field, or null when there is none. */
export function yearOf(text: string): number | null {
  const m = /(^|\D)(\d{4})(?!\d)/.exec(text || "");
  return m ? Number(m[2]) : null;
}

function Meta({ p }: { p: PrecedentRow }) {
  return <>{[p.architect, p.location].filter(Boolean).join(" · ") || "No details yet"}</>;
}

// ---------------------------------------------------------------- timeline

/** Where a precedent sits in time. A period entered on the sheet wins; otherwise the first four-digit year of
 * "Completion year" is used. `to` of an ongoing precedent is the current year. Nothing else is assumed. */
export function spanOf(p: PrecedentRow, now = new Date().getFullYear()): { from: number; to: number; entered: boolean; ongoing: boolean } | null {
  const y = yearOf(p.year);
  const from = p.year_start ?? (p.year_end == null ? y : null) ?? p.year_end;
  if (from == null) return null;
  const end = p.year_end ?? (p.year_start != null ? p.year_start : from);
  const to = p.ongoing ? Math.max(now, end) : end;
  return { from, to: Math.max(from, to), entered: p.year_start != null || p.year_end != null, ongoing: !!p.ongoing };
}

export function Timeline({ items, sel, toggle }: { items: PrecedentRow[]; sel: Set<number>; toggle: (id: number) => void }) {
  const dated = items.map((p) => ({ p, s: spanOf(p) })).filter((x): x is { p: PrecedentRow; s: NonNullable<ReturnType<typeof spanOf>> } => x.s !== null)
    .sort((a, b) => a.s.from - b.s.from || a.s.to - b.s.to || a.p.name.localeCompare(b.p.name));
  const undated = items.filter((p) => spanOf(p) === null);
  const min = dated.length ? dated[0].s.from : 0;
  const max = dated.length ? Math.max(...dated.map((d) => d.s.to)) : 0;
  const span = Math.max(1, max - min);
  const step = span > 400 ? 100 : span > 150 ? 50 : span > 40 ? 10 : span > 15 ? 5 : 1;
  const ticks: number[] = [];
  for (let t = Math.ceil(min / step) * step; t <= max; t += step) ticks.push(t);
  const pos = (y: number) => (max === min ? 50 : ((y - min) / span) * 100);
  const decades = new Map<number, { p: PrecedentRow; s: NonNullable<ReturnType<typeof spanOf>> }[]>();
  for (const d of dated) {
    const k = Math.floor(d.s.from / 10) * 10;
    decades.set(k, [...(decades.get(k) || []), d]);
  }
  const lead = (p: PrecedentRow) => periodText(p) || p.year;

  return (
    <div className="p-6 max-w-[1100px]" data-timeline>
      <p className="text-muted mb-5">Placed by the period entered on the precedent sheet (first year, last year, ongoing). Where no period is entered, the first four-digit year of “Completion year” is used. A line is a period; an arrow means ongoing. Precedents without any year are listed at the end.</p>
      {dated.length > 0 && (
        <div className="mb-8 mx-3" data-axis aria-label="Time axis">
          <div className="relative h-10">
            <div className="absolute left-0 right-0 top-6 border-t border-ink/70" />
            {ticks.map((t) => (
              <div key={t} className="absolute top-6" style={{ left: pos(t) + "%" }}>
                <div className="h-2 border-l border-line" /><div className="mono text-[10px] text-muted -translate-x-1/2 mt-0.5">{t}</div>
              </div>
            ))}
            <div className="absolute left-0 top-0 mono text-[10.5px]">{min}</div>
            {max !== min && <div className="absolute right-0 top-0 mono text-[10.5px]">{max}</div>}
          </div>
          <div className="mt-4">
            {dated.map(({ p, s }) => {
              const one = s.from === s.to;
              return (
                <div key={p.id} className="relative h-[18px]" data-lane={p.id}>
                  <a href={href("precedents/" + p.id)} title={`${lead(p)} · ${p.name}`} data-dot={p.id} data-span={`${s.from}-${s.to}`} data-ongoing={s.ongoing ? "1" : undefined} aria-label={`${lead(p)}, ${p.name}`}
                    className={"absolute top-[5px] h-[8px] hover:brightness-75 " + (sel.has(p.id) ? "bg-accent2" : "bg-accent") + (one ? " w-[9px] -translate-x-1/2 rounded-full" : " rounded-sm") + (s.entered ? "" : " opacity-60")}
                    style={one ? { left: pos(s.from) + "%" } : { left: pos(s.from) + "%", width: `max(9px, ${pos(s.to) - pos(s.from)}%)` }} />
                  {s.ongoing && <span className="absolute top-[1px] mono text-[11px] text-accent" style={{ left: `calc(${pos(s.to)}% + 3px)` }} aria-hidden>→</span>}
                  <span className="absolute top-0 mono text-[10px] text-muted whitespace-nowrap truncate max-w-[40%]" style={pos(s.to) > 60 ? { right: `calc(${100 - pos(s.from)}% + 8px)` } : { left: `calc(${pos(s.to)}% + ${s.ongoing ? 18 : 8}px)` }}>{p.name}</span>
                </div>
              );
            })}
          </div>
        </div>
      )}
      {[...decades.entries()].map(([dec, rows]) => (
        <section key={dec} className="grid grid-cols-[84px_minmax(0,1fr)] gap-x-4 border-t border-ink/70 pt-2 mb-6" data-decade={dec}>
          <div className="h-serif text-[18px]">{dec}s</div>
          <div>{rows.map(({ p }) => <Row key={p.id} p={p} lead={lead(p)} sel={sel} toggle={toggle} />)}</div>
        </section>
      ))}
      {undated.length > 0 && (
        <section className="grid grid-cols-[84px_minmax(0,1fr)] gap-x-4 border-t border-ink/70 pt-2" data-undated>
          <div className="label pt-1">No year entered</div>
          <div>{undated.map((p) => <Row key={p.id} p={p} lead={p.year || (p.ongoing ? "ongoing" : "none")} sel={sel} toggle={toggle} />)}</div>
        </section>
      )}
    </div>
  );
}

function Row({ p, lead, sel, toggle }: { p: PrecedentRow; lead: string; sel: Set<number>; toggle: (id: number) => void }) {
  return (
    <div className="flex items-center gap-3 py-1.5 border-b border-line hover:bg-wash cursor-pointer" data-precedent={p.id} onClick={() => nav("precedents/" + p.id)}>
      <input type="checkbox" aria-label={`Select ${p.name}`} checked={sel.has(p.id)} onClick={(e) => e.stopPropagation()} onChange={() => toggle(p.id)} />
      <span className="mono w-32 shrink-0 truncate" title={lead}>{lead}</span>
      {p.cover ? <img src={p.cover} alt="" loading="lazy" className="w-12 h-9 object-cover border border-line shrink-0" /> : <div className="w-12 h-9 border border-line shrink-0" />}
      <div className="min-w-0">
        <div className="font-serif text-[14.5px] leading-snug truncate">{p.name}</div>
        <div className="mono text-muted uppercase text-[10.5px] tracking-wide truncate"><Meta p={p} /></div>
      </div>
      <div className="flex-1" />
      {p.typology && <span className="chip">{p.typology}</span>}
    </div>
  );
}

// ---------------------------------------------------------------- map

interface Box { x: number; y: number; w: number }   // the visible part of the 360 x 180 degree sheet
const WORLD: Box = { x: 0, y: 0, w: 360 };
const clampBox = (b: Box): Box => {
  const w = Math.max(4, Math.min(360, b.w));
  return { w, x: Math.max(0, Math.min(360 - w, b.x)), y: Math.max(0, Math.min(180 - w / 2, b.y)) };
};
const fmtDeg = (v: number, pos: string, neg: string) => `${Math.abs(v).toFixed(4).replace(/\.?0+$/, "")}° ${v < 0 ? neg : pos}`;
export const coordLabel = (lat: number, lng: number) => `${fmtDeg(lat, "N", "S")}, ${fmtDeg(lng, "E", "W")}`;

export function MapView({ items, sel, toggle }: { items: PrecedentRow[]; sel: Set<number>; toggle: (id: number) => void }) {
  const placed = items.filter((p): p is PrecedentRow & { lat: number; lng: number } => p.lat != null && p.lng != null);
  const unplaced = items.filter((p) => (p.lat == null || p.lng == null) && !NO_MAP_TYPES.includes(p.location_type));
  const offMap = items.filter((p) => (p.lat == null || p.lng == null) && NO_MAP_TYPES.includes(p.location_type));   // no point on Earth by their nature
  const wide = (p: PrecedentRow) => p.coord_precision === "city" || p.coord_precision === "region";
  const [box, setBox] = useState<Box>(WORLD);
  const [active, setActive] = useState<number | null>(null);
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{ x: number; y: number; box: Box; moved: boolean } | null>(null);
  const scale = box.w / 360;                      // 1 = whole world; smaller = zoomed in
  const zoomBox = (b: Box, factor: number, cx = b.x + b.w / 2, cy = b.y + b.w / 4): Box => {
    const w = Math.max(4, Math.min(360, b.w * factor));
    const k = w / b.w;
    return clampBox({ w, x: cx - (cx - b.x) * k, y: cy - (cy - b.y) * k });
  };
  const zoom = (factor: number) => setBox((b) => zoomBox(b, factor));
  // Wheel and trackpad zoom around the pointer. Registered directly so that the page does not scroll at the same time.
  useEffect(() => {
    const el = svg.current;
    if (!el) return;
    const on = (e: WheelEvent) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      setBox((b) => zoomBox(b, e.deltaY > 0 ? 1.15 : 1 / 1.15, b.x + ((e.clientX - r.left) / r.width) * b.w, b.y + ((e.clientY - r.top) / r.height) * (b.w / 2)));
    };
    el.addEventListener("wheel", on, { passive: false });
    return () => el.removeEventListener("wheel", on);
  }, []);
  const fit = () => {
    if (placed.length === 0) return setBox(WORLD);
    const xs = placed.map((p) => p.lng + 180), ys = placed.map((p) => 90 - p.lat);
    const w = Math.max(20, (Math.max(...xs) - Math.min(...xs)) * 1.4, (Math.max(...ys) - Math.min(...ys)) * 2.8);
    setBox(clampBox({ w, x: (Math.max(...xs) + Math.min(...xs)) / 2 - w / 2, y: (Math.max(...ys) + Math.min(...ys)) / 2 - w / 4 }));
  };
  const lines: number[] = [];
  for (let d = -180; d <= 180; d += 30) lines.push(d);
  const act = placed.find((p) => p.id === active);

  return (
    <div className="p-6" data-map>
      <div className="flex items-center gap-2 mb-2">
        <p className="text-muted flex-1">
          {LAND_PATH ? `Coastlines and country boundaries (${OUTLINE_SOURCE}, low resolution) are stored inside the application. ` : "A plain grid of latitude and longitude. "}
          Each point is placed at the coordinates you typed on the precedent sheet. No place is looked up and nothing is loaded from the internet. Scroll to zoom, drag to move, click a point for its precedent. The project, collection and other filters above also apply here.
        </p>
        <span className="mono text-muted whitespace-nowrap" data-placed>{placed.length} on the map · {unplaced.length} without coordinates{offMap.length ? ` · ${offMap.length} off the map` : ""}</span>
        <IconBtn icon="zoomIn" title="Zoom in" onClick={() => zoom(0.6)} />
        <IconBtn icon="zoomOut" title="Zoom out" onClick={() => zoom(1 / 0.6)} />
        <button className="btn" onClick={fit}>Fit to precedents</button>
        <button className="btn" onClick={() => setBox(WORLD)}>Whole world</button>
      </div>
      <div className="relative border border-line bg-paper">
        <svg ref={svg} viewBox={`${box.x} ${box.y} ${box.w} ${box.w / 2}`} className="block w-full select-none" style={{ cursor: drag.current ? "grabbing" : "grab", aspectRatio: "2 / 1" }}
          role="img" aria-label="Map of precedents"
          onMouseDown={(e) => { drag.current = { x: e.clientX, y: e.clientY, box, moved: false }; }}
          onMouseMove={(e) => {
            const d = drag.current;
            if (!d) return;
            const r = svg.current!.getBoundingClientRect();
            if (Math.abs(e.clientX - d.x) + Math.abs(e.clientY - d.y) > 3) d.moved = true;
            setBox(clampBox({ w: d.box.w, x: d.box.x - ((e.clientX - d.x) / r.width) * d.box.w, y: d.box.y - ((e.clientY - d.y) / r.height) * (d.box.w / 2) }));
          }}
          onMouseUp={() => { drag.current = null; }} onMouseLeave={() => { drag.current = null; }}>
          <rect x="0" y="0" width="360" height="180" fill="none" />
          {LAND_PATH && <path d={LAND_PATH} className="fill-wash stroke-muted" strokeWidth={0.7} vectorEffect="non-scaling-stroke" strokeLinejoin="round" data-land />}
          {BORDERS_PATH && <path d={BORDERS_PATH} fill="none" className="stroke-muted" strokeOpacity={0.45} strokeWidth={0.5} vectorEffect="non-scaling-stroke" strokeLinejoin="round" data-borders />}
          <g className="stroke-line" strokeOpacity={LAND_PATH ? 0.7 : 1} strokeWidth={0.3 * scale} fill="none" data-graticule>
            {lines.map((d) => <line key={"m" + d} x1={d + 180} y1={0} x2={d + 180} y2={180} />)}
            {lines.filter((d) => Math.abs(d) <= 90).map((d) => <line key={"p" + d} x1={0} y1={90 - d} x2={360} y2={90 - d} />)}
          </g>
          <line x1={0} y1={90} x2={360} y2={90} className="stroke-muted" strokeWidth={0.35 * scale} />
          <line x1={180} y1={0} x2={180} y2={180} className="stroke-muted" strokeWidth={0.35 * scale} />
          <g className="fill-muted" fontSize={3.2 * scale} fontFamily="IBM Plex Mono, monospace">
            {lines.filter((d) => d > -180 && d < 180 && d !== 0).map((d) => <text key={"lm" + d} x={d + 180 + 0.8 * scale} y={90 - 1 * scale}>{Math.abs(d)}°{d < 0 ? "W" : "E"}</text>)}
            {lines.filter((d) => Math.abs(d) < 90 && d !== 0).map((d) => <text key={"lp" + d} x={180 + 0.8 * scale} y={90 - d - 1 * scale}>{Math.abs(d)}°{d < 0 ? "S" : "N"}</text>)}
          </g>
          {placed.filter(wide).map((p) => (
            <circle key={"halo" + p.id} cx={p.lng + 180} cy={90 - p.lat} r={(p.coord_precision === "region" ? 7 : 4.2) * scale} data-halo={p.id}
              className="fill-accent/10 stroke-accent pointer-events-none" strokeWidth={0.3 * scale} strokeDasharray={`${1.2 * scale} ${1.2 * scale}`} />
          ))}
          {placed.map((p) => (
            <circle key={p.id} cx={p.lng + 180} cy={90 - p.lat} r={(active === p.id ? 2.6 : 1.9) * scale} data-point={p.id} data-checked={p.coord_verified ? "1" : "0"}
              className={(p.coord_verified ? (sel.has(p.id) || active === p.id ? "fill-accent2 stroke-paper" : "fill-accent stroke-paper") : (sel.has(p.id) || active === p.id ? "fill-paper stroke-accent2" : "fill-paper stroke-accent")) + " cursor-pointer"} strokeWidth={(p.coord_verified ? 0.5 : 0.9) * scale}
              onMouseEnter={() => setActive(p.id)}
              onClick={(e) => { e.stopPropagation(); setActive(p.id); }}
              onDoubleClick={() => nav("precedents/" + p.id)}>
              <title>{`${p.name} (${coordLabel(p.lat, p.lng)})`}</title>
            </circle>
          ))}
        </svg>
        {act && (
          <div className="absolute left-3 bottom-3 max-w-[320px] bg-paper border border-line p-3 flex gap-3" data-map-card={act.id}>
            {act.cover && <img src={act.cover} alt="" className="w-20 h-16 object-cover border border-line shrink-0" />}
            <div className="min-w-0">
              <a className="font-serif text-[15px] leading-snug hover:text-accent block" href={href("precedents/" + act.id)}>{act.name}</a>
              <div className="mono text-muted uppercase text-[10.5px] tracking-wide"><Meta p={act} />{act.year ? " · " + act.year : ""}</div>
              <div className="mono text-[10.5px] mt-1">{coordLabel(act.lat, act.lng)} <span className="text-muted">(entered by me)</span></div>
              <div className="text-[11.5px] mt-1" data-coord-facts>
                {act.coord_precision ? COORD_PRECISION_LABEL[act.coord_precision] : "Precision not stated"} · {act.coord_source ? "source: " + act.coord_source : "source not stated"} · <span className={act.coord_verified ? "text-accent" : "text-accent2"}>{act.coord_verified ? "checked" : "not checked"}</span>
              </div>
            </div>
            <button className="self-start text-muted hover:text-ink" aria-label="Close" onClick={() => setActive(null)}><Icon name="x" size={11} /></button>
          </div>
        )}
      </div>
      <p className="mono text-muted text-[10.5px] mt-2" data-map-legend>Filled point: coordinates checked by you. Hollow point: not checked yet. Dashed ring: the point is only the centre of a town or region.</p>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-x-10 mt-6">
        <section data-placed-list>
          <div className="label text-ink border-b border-ink/70 pb-1 mb-1">On the map</div>
          {placed.length === 0 && <p className="text-muted py-2">No precedent has coordinates yet. Open a precedent and type its latitude and longitude under “General information”.</p>}
          {placed.map((p) => (
            <div key={p.id} className={"flex items-center gap-2 py-1 border-b border-line " + (active === p.id ? "bg-wash" : "")} onMouseEnter={() => setActive(p.id)}>
              <input type="checkbox" aria-label={`Select ${p.name}`} checked={sel.has(p.id)} onChange={() => toggle(p.id)} />
              <a className="font-serif text-[14px] hover:text-accent truncate" href={href("precedents/" + p.id)}>{p.name}</a>
              <span className="flex-1" /><span className="mono text-muted text-[10.5px] whitespace-nowrap">{coordLabel(p.lat, p.lng)} · <span className={p.coord_verified ? "" : "text-accent2"}>{p.coord_verified ? "checked" : "not checked"}</span></span>
            </div>
          ))}
        </section>
        <section data-unplaced-list>
          <div className="label text-ink border-b border-ink/70 pb-1 mb-1">Without coordinates</div>
          {unplaced.length === 0 && <p className="text-muted py-2">Every precedent shown has coordinates.</p>}
          {unplaced.map((p) => (
            <div key={p.id} className="flex items-center gap-2 py-1 border-b border-line">
              <a className="font-serif text-[14px] hover:text-accent truncate" href={href("precedents/" + p.id)}>{p.name}</a>
              <span className="flex-1" /><span className="mono text-muted text-[10.5px] truncate">{p.location || "no location recorded"}</span>
            </div>
          ))}
          {offMap.length > 0 && <div className="label text-ink border-b border-ink/70 pb-1 mb-1 mt-5" data-offmap>Not on the map by their nature</div>}
          {offMap.map((p) => (
            <div key={p.id} className="flex items-center gap-2 py-1 border-b border-line">
              <a className="font-serif text-[14px] hover:text-accent truncate" href={href("precedents/" + p.id)}>{p.name}</a>
              <span className="flex-1" /><span className="mono text-muted text-[10.5px] truncate">{LOCATION_TYPE_LABEL[p.location_type]}</span>
            </div>
          ))}
        </section>
      </div>
    </div>
  );
}
