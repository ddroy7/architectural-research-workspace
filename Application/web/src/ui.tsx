// Shared interface pieces: icons, modal, dropdown menu, tag input, resizable side panel, small hooks.
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { net } from "./api";
import { registerFlusher } from "./autosave";
import { useUi } from "./store";

const ICONS: Record<string, string> = {
  search: "M7 12.5a5.5 5.5 0 1 0 0-11 5.5 5.5 0 0 0 0 11ZM11 11l3.5 3.5",
  plus: "M8 2.5v11M2.5 8h11",
  x: "M3.5 3.5l9 9M12.5 3.5l-9 9",
  check: "M3 8.5l3.2 3.2L13 4.8",
  chevR: "M6 3.5 10.5 8 6 12.5",
  chevD: "M3.5 6 8 10.5 12.5 6",
  chevL: "M10 3.5 5.5 8 10 12.5",
  star: "M8 1.8l1.9 4 4.3.6-3.1 3 .8 4.3L8 11.6l-3.9 2.1.8-4.3-3.1-3 4.3-.6Z",
  folder: "M1.5 4.5v8h13v-7h-6l-1.5-2h-5.5Z",
  doc: "M4 1.5h5.5l3 3v10H4ZM9.5 1.5v3h3",
  panelL: "M1.5 2.5h13v11h-13ZM5.5 2.5v11",
  panelR: "M1.5 2.5h13v11h-13ZM10.5 2.5v11",
  sun: "M8 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM8 1v1.5M8 13.5V15M1 8h1.5M13.5 8H15M3 3l1 1M12 12l1 1M3 13l1-1M12 4l1-1",
  moon: "M13.5 9.5A6 6 0 0 1 6.5 2.5a6 6 0 1 0 7 7Z",
  more: "M3.5 8h.01M8 8h.01M12.5 8h.01",
  trash: "M2.5 4.5h11M6 4.5v-2h4v2M4 4.5l.7 9h6.6l.7-9",
  edit: "M2.5 13.5l.6-3L10.6 3l2.4 2.4-7.5 7.5ZM9.5 4.1l2.4 2.4",
  ext: "M6.5 3.5h-3v9h9v-3M9 2.5h4.5V7M13.5 2.5 7.5 8.5",
  bookmark: "M4 1.5h8v13l-4-3-4 3Z",
  quote: "M3 9.5c0-3 1-5 3.5-6M3 9.5h3.5v3H3ZM9.5 9.5c0-3 1-5 3.5-6M9.5 9.5H13v3H9.5Z",
  note: "M2.5 2.5h11v8l-3 3h-8ZM10.5 13.5v-3h3",
  crop: "M4 1v11h11M1 4h11v11",
  zoomIn: "M7 12.5a5.5 5.5 0 1 0 0-11 5.5 5.5 0 0 0 0 11ZM11 11l3.5 3.5M4.5 7h5M7 4.5v5",
  zoomOut: "M7 12.5a5.5 5.5 0 1 0 0-11 5.5 5.5 0 0 0 0 11ZM11 11l3.5 3.5M4.5 7h5",
  full: "M2 6V2h4M10 2h4v4M14 10v4h-4M6 14H2v-4",
  refresh: "M13.5 8a5.5 5.5 0 1 1-1.6-3.9M13.5 2v3h-3",
  up: "M8 13V3M3.5 7.5 8 3l4.5 4.5",
  down: "M8 3v10M3.5 8.5 8 13l4.5-4.5",
  grid: "M2 2h5v5H2ZM9 2h5v5H9ZM2 9h5v5H2ZM9 9h5v5H9Z",
  list: "M2 4h12M2 8h12M2 12h12",
  table: "M1.5 2.5h13v11h-13ZM1.5 6h13M1.5 9.5h13M6 2.5v11",
  eye: "M1 8s2.5-4.5 7-4.5S15 8 15 8s-2.5 4.5-7 4.5S1 8 1 8ZM8 10a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z",
  copy: "M5 5V2h9v9h-3M2 5h9v9H2Z",
  download: "M8 2v8M4.5 6.5 8 10l3.5-3.5M2.5 13.5h11",
  upload: "M8 10V2M4.5 5.5 8 2l3.5 3.5M2.5 13.5h11",
  warn: "M8 2 1.5 13.5h13ZM8 6.5v3.5M8 11.8h.01",
  link: "M6.5 9.5a3 3 0 0 0 4.2 0l2.3-2.3a3 3 0 0 0-4.2-4.2L8 3.8M9.5 6.5a3 3 0 0 0-4.2 0L3 8.8A3 3 0 0 0 7.200 13l.8-.8",
  history: "M2.500 8a5.500 5.500 0 1 0 1.700-4M2.500 2v3h3M8 5v3.300l2 1.200",
  layers: "M8 1.5 1.5 5 8 8.5 14.5 5ZM1.5 8 8 11.5 14.5 8M1.5 11 8 14.5 14.5 11",
  image: "M1.5 2.5h13v11h-13ZM1.5 10.5l3.5-3.5 3 3 2-2 4.5 4.5M10.5 6a1 1 0 1 0 0-.01",
  compare: "M2 2.5h5v11H2ZM9 2.5h5v11H9Z",
  timeline: "M1.5 8h13M4 5.5v5M8 4v8M12 5.5v5",
  globe: "M8 14.5a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13ZM1.5 8h13M8 1.5c2 2 2.6 4.2 2.6 6.5S10 12.500 8 14.500M8 1.5c-2 2-2.600 4.200-2.600 6.500S6 12.500 8 14.500",
  calendar: "M2 3.5h12v10.500H2ZM2 6.5h12M5 2v3M11 2v3",
  play: "M4.5 2.5v11l9-5.500Z",
  pin: "M5.500 1.500h5l-.700 5 2.200 2.500H4L6.200 6.500ZM8 9v5.500",
};

export function Icon({ name, size = 14, fill = false, className = "" }: { name: string; size?: number; fill?: boolean; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill={fill ? "currentColor" : "none"} stroke="currentColor"
      strokeWidth="1.2" strokeLinecap="round" strokeLinejoin="round" className={"shrink-0 " + className} aria-hidden="true">
      <path d={ICONS[name] || ""} />
    </svg>
  );
}

export function IconBtn({ icon, title, onClick, active, disabled, className = "", fill }: {
  icon: string; title: string; onClick?: (e: React.MouseEvent) => void; active?: boolean; disabled?: boolean; className?: string; fill?: boolean;
}) {
  return (
    <button type="button" title={title} aria-label={title} disabled={disabled} onClick={onClick}
      className={"inline-flex items-center justify-center h-7 w-7 rounded hover:bg-wash disabled:opacity-30 " +
        (active ? "text-accent bg-wash " : "text-muted hover:text-ink ") + className}>
      <Icon name={icon} fill={fill} />
    </button>
  );
}

export function Modal({ title, onClose, children, width = 560, footer }: {
  title: string; onClose: () => void; children: ReactNode; width?: number; footer?: ReactNode;
}) {
  useEffect(() => {
    const on = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    window.addEventListener("keydown", on, true);
    return () => window.removeEventListener("keydown", on, true);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-[60] flex items-start justify-center pt-[10vh] bg-black/25" onMouseDown={onClose}>
      <div role="dialog" aria-modal="true" aria-label={title} style={{ width }} onMouseDown={(e) => e.stopPropagation()}
        className="max-w-[94vw] max-h-[80vh] flex flex-col bg-paper border border-line">
        <div className="flex items-center justify-between px-5 h-11 border-b border-line shrink-0">
          <h2 className="h-serif text-[16px]">{title}</h2>
          <IconBtn icon="x" title="Close" onClick={onClose} />
        </div>
        <div className="p-5 overflow-auto">{children}</div>
        {footer && <div className="flex justify-end gap-2 px-5 py-3 border-t border-line shrink-0">{footer}</div>}
      </div>
    </div>
  );
}

export interface MenuItem { label: string; onClick?: () => void; danger?: boolean; disabled?: boolean; sep?: boolean; checked?: boolean }

/** Small dropdown. `button` is the trigger content. */
export function Menu({ button, items, title, align = "left", className = "btn" }: {
  button: ReactNode; items: MenuItem[]; title?: string; align?: "left" | "right"; className?: string;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const on = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("mousedown", on);
    window.addEventListener("keydown", key);
    return () => { window.removeEventListener("mousedown", on); window.removeEventListener("keydown", key); };
  }, [open]);
  return (
    <div className="relative inline-block" ref={ref}>
      <button type="button" className={className} title={title} aria-label={title} aria-haspopup="menu" aria-expanded={open}
        onClick={(e) => { e.stopPropagation(); setOpen(!open); }}>{button}</button>
      {open && (
        <div role="menu" className={"absolute z-50 mt-1 min-w-[180px] max-h-[60vh] overflow-auto bg-paper border border-line py-1 " + (align === "right" ? "right-0" : "left-0")}>
          {items.map((it, i) => it.sep ? <div key={i} className="border-t border-line my-1" /> : (
            <button key={i} role="menuitem" disabled={it.disabled}
              className={"flex items-center gap-2 w-full text-left px-3 h-7 text-[12.5px] whitespace-nowrap hover:bg-wash disabled:opacity-40 " + (it.danger ? "text-accent2" : "")}
              onClick={(e) => { e.stopPropagation(); setOpen(false); it.onClick?.(); }}>
              {it.checked !== undefined && <span className="w-3">{it.checked && <Icon name="check" size={12} />}</span>}
              {it.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function TagInput({ value, onChange, suggestions = [], placeholder = "Add tag" }: {
  value: string[]; onChange: (v: string[]) => void; suggestions?: string[]; placeholder?: string;
}) {
  const [text, setText] = useState("");
  const add = (t: string) => {
    const n = t.trim().replace(/^#/, "");
    if (n && !value.some((v) => v.toLowerCase() === n.toLowerCase())) onChange([...value, n]);
    setText("");
  };
  const sug = text ? suggestions.filter((s) => s.toLowerCase().startsWith(text.toLowerCase()) && !value.includes(s)).slice(0, 6) : [];
  return (
    <div className="relative">
      <div className="flex flex-wrap items-center gap-1 min-h-7 px-1.5 py-1 border border-line bg-paper rounded focus-within:border-accent">
        {value.map((t) => (
          <span key={t} className="chip">
            {t}
            <button type="button" aria-label={`Remove tag ${t}`} className="hover:text-accent2" onClick={() => onChange(value.filter((x) => x !== t))}>×</button>
          </span>
        ))}
        <input className="flex-1 min-w-[70px] bg-transparent text-[12.5px] focus:outline-none" value={text} placeholder={placeholder}
          aria-label={placeholder}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if ((e.key === "Enter" || e.key === ",") && text.trim()) { e.preventDefault(); add(text); }
            if (e.key === "Backspace" && !text && value.length) onChange(value.slice(0, -1));
          }}
          onBlur={() => text.trim() && add(text)} />
      </div>
      {sug.length > 0 && (
        <div className="absolute z-40 left-0 right-0 mt-1 bg-paper border border-line py-1">
          {sug.map((s) => <button type="button" key={s} className="block w-full text-left px-2 h-6 text-[12px] hover:bg-wash" onMouseDown={(e) => { e.preventDefault(); add(s); }}>{s}</button>)}
        </div>
      )}
    </div>
  );
}

/** Drag handle between panels. `side` says which side of the handle the resized panel is on. */
export function Resizer({ width, setWidth, side, min = 180, max = 640 }: {
  width: number; setWidth: (w: number) => void; side: "left" | "right"; min?: number; max?: number;
}) {
  const start = (e: React.MouseEvent) => {
    e.preventDefault();
    const x0 = e.clientX, w0 = width;
    const move = (ev: MouseEvent) => {
      const d = ev.clientX - x0;
      setWidth(Math.max(min, Math.min(max, side === "left" ? w0 + d : w0 - d)));
    };
    const up = () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); document.body.style.cursor = ""; document.body.style.userSelect = ""; };
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };
  return <div role="separator" aria-orientation="vertical" onMouseDown={start}
    className="w-[5px] -mx-[2px] z-10 shrink-0 cursor-col-resize hover:bg-accent/30 active:bg-accent/40" />;
}

/** A remembered, resizable, collapsible side panel. */
export function SidePanel({ id, side, open, children, defaultWidth = 320, min = 220, max = 620 }: {
  id: string; side: "left" | "right"; open: boolean; children: ReactNode; defaultWidth?: number; min?: number; max?: number;
}) {
  const [w, setW] = useUi<number>(id + "W", defaultWidth);
  if (!open) return null;
  const panel = (
    <aside style={{ width: w }} className={"shrink-0 h-full overflow-hidden flex flex-col bg-paper " + (side === "left" ? "border-r" : "border-l") + " border-line"}>
      {children}
    </aside>
  );
  const handle = <Resizer width={w} setWidth={setW} side={side} min={min} max={max} />;
  return side === "left" ? <>{panel}{handle}</> : <>{handle}{panel}</>;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="py-10 px-6 text-center">
      <div className="h-serif text-[16px] mb-1">{title}</div>
      {children && <div className="text-muted max-w-md mx-auto">{children}</div>}
    </div>
  );
}

export function SectionHead({ n, title, right }: { n?: string; title: string; right?: ReactNode }) {
  return (
    <div className="flex items-center justify-between h-8 border-b border-line mb-2">
      <div className="flex items-baseline gap-2">
        {n && <span className="label">{n}</span>}
        <span className="label text-ink">{title}</span>
      </div>
      <div className="flex items-center gap-1">{right}</div>
    </div>
  );
}

export function PageHeader({ kicker, title, sub, right }: { kicker?: string; title: ReactNode; sub?: ReactNode; right?: ReactNode }) {
  return (
    <header className="flex items-end justify-between gap-x-4 gap-y-2 flex-wrap px-6 pt-5 pb-3 border-b border-line shrink-0">
      <div className="min-w-0">
        {kicker && <div className="label mb-1">{kicker}</div>}
        <h1 className="h-serif text-[24px] leading-tight truncate">{title}</h1>
        {sub && <div className="text-muted mt-0.5">{sub}</div>}
      </div>
      <div className="flex items-center gap-1.5 shrink-0">{right}</div>
    </header>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: ReactNode }) {
  return (
    <label className="block mb-3">
      <div className="label mb-1 flex items-center gap-1.5">{label}{hint}</div>
      {children}
    </label>
  );
}

/**
 * The saving behaviour of every field that is edited in place. `value` is what is stored, `onSave` stores a new
 * text. The text is saved when the field is left, after a pause in typing, when the field disappears from the
 * screen (another tab or page is opened) and when the window is hidden or closed. Two saves of the same field
 * never overlap. Text the server did not take stays in the field and is marked; what is being typed is never
 * replaced by an answer that arrives meanwhile.
 * `onSave` may return a promise (the field then knows when the save ended) or false or "" (the text was refused,
 * for example an empty name: the stored text is shown again).
 */
export function useFieldSave(value: string, onSave: (v: string) => unknown, idleMs = 1500) {
  const [v, setV] = useState(value);
  const [bad, setBad] = useState(false);
  const s = useRef({ v: value, value, seen: value, focused: false, busy: false, again: false, alive: true, timer: 0, onSave });
  s.current.onSave = onSave;
  s.current.value = value;
  const commit = useCallback(() => {
    const c = s.current;
    window.clearTimeout(c.timer);
    if (c.v === c.value) { if (c.alive) setBad(false); return; }
    if (c.busy) { c.again = true; return; }
    const sent = c.v, before = net.failures;
    let r: unknown;
    try { r = c.onSave(sent); } catch { r = undefined; }
    if (r === false || r === "") { c.v = c.value; if (c.alive) { setV(c.value); setBad(false); } return; }
    if (r && typeof (r as Promise<unknown>).then === "function") {
      c.busy = true;
      (r as Promise<unknown>).then(() => undefined, () => undefined).then(() => {
        c.busy = false;
        const failed = net.failures !== before;
        if (c.alive) {
          setBad(failed);
          if (!failed && !c.focused && c.v === sent) { c.v = c.value; setV(c.value); }   // show the text as the server stored it
        }
        if (c.again) { c.again = false; commit(); }
      });
    }
  }, []);
  // The stored value changed (a save came back, or the record was loaded again). It is taken over unless the
  // field is being typed in: an answer must not replace what the user is writing.
  useEffect(() => {
    const c = s.current;
    if (!c.focused || c.v === c.seen) { c.v = value; setV(value); }
    c.seen = value;
  }, [value]);
  useEffect(() => {
    const c = s.current;
    c.alive = true;
    const off = registerFlusher(commit);
    return () => { off(); c.alive = false; commit(); };
  }, [commit]);
  const change = (t: string) => {
    const c = s.current;
    c.v = t;
    setV(t);
    window.clearTimeout(c.timer);
    c.timer = window.setTimeout(commit, idleMs);
  };
  const revert = () => { const c = s.current; window.clearTimeout(c.timer); c.v = c.value; setV(c.value); setBad(false); };
  return {
    v, bad, change, commit, revert,
    props: {
      value: v,
      onChange: (e: { target: { value: string } }) => change(e.target.value),
      onFocus: () => { s.current.focused = true; },
      onBlur: () => { s.current.focused = false; commit(); },
      "data-unsaved": bad ? "" : undefined,
      title: bad ? "This text is not saved. Click into the field and out again to try once more." : undefined,
    },
  };
}
export const UNSAVED_CLS = " !border-accent2";

/** Text that turns into an input when clicked. Saving: see useFieldSave. */
export function Inline({ value, onSave, placeholder, className = "", multiline, label }: {
  value: string; onSave: (v: string) => unknown; placeholder?: string; className?: string; multiline?: boolean; label?: string;
}) {
  const f = useFieldSave(value, onSave);
  const cls = "w-full bg-transparent border border-transparent hover:border-line focus:border-accent focus:bg-paper focus:outline-none rounded px-1 -mx-1 " + className + (f.bad ? UNSAVED_CLS : "");
  return multiline
    ? <AutoTextarea aria-label={label || placeholder} className={cls} placeholder={placeholder} {...f.props} />
    : <input aria-label={label || placeholder} className={cls} placeholder={placeholder} {...f.props}
      onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); if (e.key === "Escape") f.revert(); }} />;
}

export function AutoTextarea(props: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = el.scrollHeight + 2 + "px";
  }, [props.value]);
  return <textarea ref={ref} rows={1} {...props} style={{ resize: "none", overflow: "hidden", ...(props.style || {}) }} />;
}

export function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = window.setTimeout(() => setV(value), ms);
    return () => window.clearTimeout(t);
  }, [value, ms]);
  return v;
}

/** Loads data and reloads when `deps` change. Keeps the previous data visible while reloading. */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[]): { data: T | null; error: string | null; loading: boolean; reload: () => void; set: (v: T | ((cur: T | null) => T | null)) => void } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [n, setN] = useState(0);
  const seq = useRef(0);
  useEffect(() => {
    const my = ++seq.current;
    setLoading(true);
    fn().then((d) => { if (my === seq.current) { setData(d); setError(null); setLoading(false); } })
      .catch((e) => { if (my === seq.current) { setError(e.message || String(e)); setLoading(false); } });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, n]);
  // `set` puts data in by hand (the answer of a save). A load that started earlier is older than that answer and
  // is dropped. Pass a function to change the present data without leaning on a copy that may be out of date.
  const set = useCallback((v: T | ((cur: T | null) => T | null)) => { seq.current += 1; setLoading(false); setData(v as any); }, []);
  return { data, error, loading, reload: useCallback(() => setN((x) => x + 1), []), set };
}

/** Says so when a list shows only the first part of what matches. Nothing when everything is shown. */
export function ListHint({ data, className = "p-3" }: { data: { items: unknown[]; total?: number } | null | undefined; className?: string }) {
  if (!data || data.total === undefined || data.total <= data.items.length) return null;
  return <p data-list-hint className={"text-muted text-[12px] " + className}>Showing the first {data.items.length} of {data.total}. Type words above to narrow the list.</p>;
}

/** Renders search snippets where the server marked hits with [[ ]]. */
export function Snippet({ text }: { text: string }) {
  const parts = (text || "").split(/(\[\[.*?\]\])/g);
  return <>{parts.map((p, i) => p.startsWith("[[") && p.endsWith("]]") ? <mark key={i} className="hit">{p.slice(2, -2)}</mark> : <span key={i}>{p}</span>)}</>;
}

export function ErrorNote({ text }: { text: string }) {
  return <div className="m-6 p-3 border border-accent2 text-accent2 flex items-start gap-2"><Icon name="warn" className="mt-0.5" /><span>{text}</span></div>;
}

export function download(url: string) {
  const a = document.createElement("a");
  a.href = url;
  a.download = "";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

/** Copies text that is still being fetched. Safari only allows a copy inside the click itself, so the clipboard
 * is handed the promise at once instead of the finished text later. */
export async function copyLater(text: Promise<string>): Promise<boolean> {
  try {
    if (typeof ClipboardItem !== "undefined" && navigator.clipboard?.write) {
      await navigator.clipboard.write([new ClipboardItem({ "text/plain": text.then((t) => new Blob([t], { type: "text/plain" })) })]);
      return true;
    }
  } catch { /* try the plain way below */ }
  try { return await copyText(await text); } catch { return false; }
}

export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  }
}
