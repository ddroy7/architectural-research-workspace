// Application-wide state: bootstrap data, settings, routing, toasts, confirm and prompt dialogs.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, net, type Bootstrap, type IndexStatus, type Settings } from "./api";
import { SaveBanner } from "./autosave";

// ---------- hash routing:  #/library?mode=folders  ->  { parts: ["library"], query: { mode: "folders" } }

export interface Route { parts: string[]; query: Record<string, string>; raw: string }

function parseHash(): Route {
  const raw = window.location.hash.replace(/^#\/?/, "");
  const [p, q = ""] = raw.split("?");
  const query: Record<string, string> = {};
  new URLSearchParams(q).forEach((v, k) => (query[k] = v));
  return { parts: p.split("/").filter(Boolean).map(decodeURIComponent), query, raw };
}

export function href(path: string, query?: Record<string, unknown>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(query || {})) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return "#/" + path.replace(/^\//, "") + (s ? "?" + s : "");
}
export function nav(path: string, query?: Record<string, unknown>, replace = false) {
  const h = href(path, query);
  if (replace) window.history.replaceState(null, "", h), window.dispatchEvent(new HashChangeEvent("hashchange"));
  else window.location.hash = h;
}

// ---------- context

type ToastKind = "info" | "error" | "ok" | "warn";
interface Toast { id: number; text: string; kind: ToastKind; action?: { label: string; run: () => void } }
interface ConfirmOpts { title: string; body?: ReactNode; confirm?: string; danger?: boolean }
interface PromptOpts { title: string; label?: string; value?: string; placeholder?: string; confirm?: string; multiline?: boolean }

interface Ctx {
  boot: Bootstrap;
  reload: () => Promise<void>;
  settings: Settings;
  saveSettings: (patch: Partial<Settings>) => Promise<void>;
  uiGet: <T>(key: string, fallback: T) => T;
  uiSet: (key: string, value: unknown) => void;
  toast: (text: string, kind?: ToastKind, action?: Toast["action"]) => void;
  fail: (e: unknown) => void;
  confirm: (o: ConfirmOpts) => Promise<boolean>;
  prompt: (o: PromptOpts) => Promise<string | null>;
  route: Route;
  index: IndexStatus | null;
  pokeIndex: () => void;
  palette: boolean;
  setPalette: (v: boolean) => void;
}

const AppContext = createContext<Ctx | null>(null);
export function useApp(): Ctx {
  const c = useContext(AppContext);
  if (!c) throw new Error("AppContext missing");
  return c;
}

/** A remembered interface preference (panel width, chosen view, hidden widgets). Saved in settings.ui. */
export function useUi<T>(key: string, fallback: T): [T, (v: T) => void] {
  const { uiGet, uiSet } = useApp();
  const v = uiGet(key, fallback);
  return [v, useCallback((nv: T) => uiSet(key, nv), [key, uiSet])];
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [boot, setBoot] = useState<Bootstrap | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [route, setRoute] = useState<Route>(parseHash);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [dialog, setDialog] = useState<null | { kind: "confirm"; o: ConfirmOpts; done: (v: boolean) => void } | { kind: "prompt"; o: PromptOpts; done: (v: string | null) => void }>(null);
  const [index, setIndex] = useState<IndexStatus | null>(null);
  const [palette, setPalette] = useState(false);
  const [poke, setPoke] = useState(0);
  const uiRef = useRef<Record<string, any>>({});
  const uiTimer = useRef<number | undefined>(undefined);
  const [uiTick, setUiTick] = useState(0);

  const reload = useCallback(async () => {
    try {
      const b = await api.get<Bootstrap>("/bootstrap");
      uiRef.current = { ...(b.settings.ui || {}), ...uiRef.current };
      setBoot(b);
      setError(null);
    } catch (e: any) {
      setError(e.message || String(e));
    }
  }, []);
  useEffect(() => { reload(); }, [reload]);

  useEffect(() => {
    const on = () => setRoute(parseHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  const toast = useCallback((text: string, kind: ToastKind = "info", action?: Toast["action"]) => {
    const id = Date.now() + Math.random();
    // Errors and warnings are never pushed out by later messages; they stay until their time is over or they are closed.
    setToasts((t) => [...t.filter((x) => x.kind === "error" || x.kind === "warn").slice(-4), ...t.filter((x) => x.kind !== "error" && x.kind !== "warn").slice(-2), { id, text, kind, action }]);
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === "error" ? 12000 : kind === "warn" ? 14000 : action ? 7000 : 3500);
  }, []);
  // The server says so whenever it removed a verification because the checked text, evidence or page changed.
  useEffect(() => net.onNotice((text) => toast(text, "warn")), [toast]);
  const fail = useCallback((e: unknown) => toast((e as any)?.message || String(e), "error"), [toast]);

  const saveSettings = useCallback(async (patch: Partial<Settings>) => {
    try {
      const s = await api.patch<Settings>("/settings", patch);
      setBoot((b) => (b ? { ...b, settings: { ...s, ui: uiRef.current } } : b));
    } catch (e) { fail(e); }
  }, [fail]);

  const uiGet = useCallback(<T,>(key: string, fallback: T): T => {
    const v = uiRef.current[key];
    return v === undefined ? fallback : (v as T);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uiTick]);
  const uiSet = useCallback((key: string, value: unknown) => {
    uiRef.current = { ...uiRef.current, [key]: value };
    setUiTick((t) => t + 1);
    window.clearTimeout(uiTimer.current);
    uiTimer.current = window.setTimeout(() => { api.patch("/settings", { ui: uiRef.current }).catch(() => {}); }, 600);
  }, []);

  // Theme and reading size
  const theme = boot?.settings.theme;
  const scale = boot?.settings.font_scale;
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
  }, [theme]);
  useEffect(() => {
    document.documentElement.style.setProperty("--prose-scale", String((scale || 100) / 100));
  }, [scale]);

  // Indexing status: poll quickly while the indexer works, slowly otherwise.
  const lastFinished = useRef<string | null | undefined>(undefined);
  useEffect(() => {
    if (!boot) return;
    let stop = false;
    let timer: number | undefined;
    const tick = async () => {
      try {
        const s = await api.get<IndexStatus>("/index/status");
        if (stop) return;
        setIndex(s);
        // A finished indexing pass can change folders, counts and availability: refresh them.
        if (lastFinished.current !== undefined && s.last_finished !== lastFinished.current) reload();
        lastFinished.current = s.last_finished;
        timer = window.setTimeout(tick, s.running ? 1000 : 8000);
      } catch {
        if (!stop) timer = window.setTimeout(tick, 8000);
      }
    };
    tick();
    return () => { stop = true; window.clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [!!boot, poke]);

  const ctx = useMemo<Ctx | null>(() => boot && {
    boot, reload, settings: boot.settings, saveSettings, uiGet, uiSet, toast, fail, route, index,
    pokeIndex: () => setPoke((p) => p + 1), palette, setPalette,
    confirm: (o) => new Promise<boolean>((done) => setDialog({ kind: "confirm", o, done })),
    prompt: (o) => new Promise<string | null>((done) => setDialog({ kind: "prompt", o, done })),
  }, [boot, reload, saveSettings, uiGet, uiSet, toast, fail, route, index, palette]);

  if (error && !boot) {
    return (
      <div className="h-full flex items-center justify-center p-8">
        <div className="max-w-md">
          <div className="label mb-2">Research Workspace</div>
          <h1 className="h-serif text-[22px] mb-2">The application is not reachable</h1>
          <p className="text-muted mb-4">{error}</p>
          <button className="btn" onClick={() => window.location.reload()}>Try again</button>
        </div>
      </div>
    );
  }
  if (!ctx) return <div className="h-full flex items-center justify-center label">Loading</div>;

  return (
    <AppContext.Provider value={ctx}>
      <div className="h-full flex flex-col">
        <SaveBanner />
        <div className="flex-1 min-h-0">{children}</div>
      </div>
      {dialog && <Dialog d={dialog} close={() => setDialog(null)} />}
      <div className="fixed bottom-4 right-4 z-[70] flex flex-col gap-2 items-end" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} data-toast={t.kind}
            className={"flex items-center gap-3 max-w-[420px] px-3 py-2 border bg-paper text-[12.5px] " +
              (t.kind === "error" || t.kind === "warn" ? "border-accent2 text-accent2" : "border-line")}>
            <span>{t.text}</span>
            {(t.kind === "error" || t.kind === "warn") && <button aria-label="Close message" className="underline whitespace-nowrap" onClick={() => setToasts((x) => x.filter((y) => y.id !== t.id))}>Close</button>}
            {t.action && <button className="underline whitespace-nowrap" onClick={() => { t.action!.run(); setToasts((x) => x.filter((y) => y.id !== t.id)); }}>{t.action.label}</button>}
          </div>
        ))}
      </div>
    </AppContext.Provider>
  );
}

function Dialog({ d, close }: { d: any; close: () => void }) {
  const [val, setVal] = useState<string>(d.kind === "prompt" ? d.o.value || "" : "");
  const finish = (v: any) => { d.done(v); close(); };
  const cancel = () => finish(d.kind === "confirm" ? false : null);
  const ok = () => finish(d.kind === "confirm" ? true : val);
  return (
    <div className="fixed inset-0 z-[80] flex items-start justify-center pt-[18vh] bg-black/25" onMouseDown={() => { if (d.kind === "confirm" || !val.trim() || val === (d.o.value || "")) cancel(); }}>
      <div role="dialog" aria-modal="true" className="w-[440px] max-w-[92vw] bg-paper border border-line p-5"
        onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={(e) => { if (e.key === "Escape") cancel(); if (e.key === "Enter" && !(d.o.multiline && !e.metaKey) && !(d.kind === "confirm" && d.o.danger)) ok(); }}>
        <h2 className="h-serif text-[18px] mb-2">{d.o.title}</h2>
        {d.kind === "confirm" && d.o.body && <div className="text-muted mb-4 text-[13px]">{d.o.body}</div>}
        {d.kind === "prompt" && (
          <label className="block mb-4">
            {d.o.label && <div className="label mb-1">{d.o.label}</div>}
            {d.o.multiline
              ? <textarea autoFocus rows={6} className="input" value={val} placeholder={d.o.placeholder} onChange={(e) => setVal(e.target.value)} />
              : <input autoFocus className="input" value={val} placeholder={d.o.placeholder} onChange={(e) => setVal(e.target.value)} />}
          </label>
        )}
        <div className="flex justify-end gap-2">
          <button autoFocus={d.kind === "confirm" && !!d.o.danger} className="btn" onClick={cancel}>Cancel</button>
          <button autoFocus={d.kind === "confirm" && !d.o.danger} className={d.o.danger ? "btn-danger" : "btn-primary"} onClick={ok}>
            {d.o.confirm || "OK"}
          </button>
        </div>
      </div>
    </div>
  );
}
