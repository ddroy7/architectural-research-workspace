// One way of saving text, used by every editor that saves by itself.
//
// What it guarantees:
// - Typed text is written to the server after a short pause, when the editor is left, and when the page is
//   hidden, reloaded or closed.
// - Two saves of the same field never overlap, so an older text cannot land on top of a newer one.
// - A failed save is shown, the text stays, and the save is tried again by itself.
// - While text is not yet confirmed by the server, a copy sits in this browser (localStorage). If the page
//   closes or the server stops before the save, the copy is offered again when the same record is opened.
import { useCallback, useEffect, useRef, useState } from "react";
import { net } from "./api";

export type SaveState = "saved" | "dirty" | "saving" | "error";

interface Entry { label: string; state: SaveState; error: string | null; flush: () => void }
const entries = new Map<string, Entry>();
/** Saves that failed after their editor was already closed. The text is still in the browser copy. */
let lost: { key: string; label: string; error: string; at: string }[] = [];
const flushers = new Set<() => void>();
const subs = new Set<() => void>();
const emit = () => subs.forEach((f) => f());

const DRAFT = "dr-draft:";
const OLD = "dr-draft-found:";
interface Draft<T> { t: string; v: T }
function read<T>(k: string): Draft<T> | null {
  try { const s = window.localStorage.getItem(k); return s ? (JSON.parse(s) as Draft<T>) : null; } catch { return null; }
}
function write(k: string, v: unknown) {
  try { window.localStorage.setItem(k, JSON.stringify({ t: new Date().toISOString(), v })); } catch { /* storage full or switched off: the server save still runs */ }
}
function drop(k: string) { try { window.localStorage.removeItem(k); } catch { /* nothing to do */ } }

/** A copy of text in this browser, for editors that save only on a button (the interview transcript). */
export const browserCopy = {
  put: (key: string, v: string) => write(DRAFT + key, v),
  get: (key: string): { t: string; v: string } | null => read<string>(DRAFT + key),
  drop: (key: string) => drop(DRAFT + key),
};

/** Fields that save on blur register here, so that their text is also sent when the page is hidden or closed. */
export function registerFlusher(fn: () => void): () => void {
  flushers.add(fn);
  return () => { flushers.delete(fn); };
}

function flushAll() {
  net.unloading = true;                       // requests started now are allowed to outlive the page
  entries.forEach((e) => { if (e.state !== "saved") e.flush(); });
  flushers.forEach((f) => { try { f(); } catch { /* one field must not stop the others */ } });
  window.setTimeout(() => { net.unloading = false; }, 1500);
}
if (typeof window !== "undefined") {
  window.addEventListener("pagehide", flushAll);
  window.addEventListener("beforeunload", (e) => {
    flushAll();
    // Ask before leaving only when something could not be saved (the browser copy exists, but say so).
    if ([...entries.values()].some((x) => x.state === "error")) { e.preventDefault(); e.returnValue = ""; }
  });
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") flushAll(); });
}

export interface SaveSummary { saving: number; unsaved: { label: string; error: string | null }[]; lost: typeof lost; serverDown: boolean; lastFailure: typeof net.lastFailure }
export function saveSummary(): SaveSummary {
  const all = [...entries.values()];
  return { saving: all.filter((e) => e.state === "saving").length,
    unsaved: all.filter((e) => e.state === "error").map((e) => ({ label: e.label, error: e.error })),
    lost, serverDown: net.down, lastFailure: net.lastFailure };
}
export function dismissLost() { lost = []; net.lastFailure = null; emit(); }
export function useSaveSummary(): SaveSummary {
  const [, tick] = useState(0);
  useEffect(() => {
    const f = () => tick((x) => x + 1);
    subs.add(f);
    const off = net.on(f);
    return () => { subs.delete(f); off(); };
  }, []);
  return saveSummary();
}

/** Runs a save whose outcome this module reports itself (label, banner line), so the general failure line stays quiet. */
function tracked(fn: () => Promise<unknown>): Promise<unknown> {
  net.tracked += 1;
  let p: Promise<unknown>;
  try { p = fn(); } catch (e) { p = Promise.reject(e); }
  return p.finally(() => { net.tracked -= 1; });
}

function localTime(iso: string): string {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso.slice(0, 16).replace("T", " ");
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} at ${p(d.getHours())}:${p(d.getMinutes())}`;
}
export { localTime as draftTime };

export interface Autosave<T> {
  state: SaveState;
  error: string | null;
  /** Saves now and resolves when the server has the text (or rejects with the reason). */
  flush: () => Promise<void>;
  /** Text that was typed earlier and never reached the server, found in this browser. */
  recovered: { value: T; at: string } | null;
  /** Returns the found text and forgets the notice; the caller puts it into the editor. */
  takeRecovered: () => T | null;
  discardRecovered: () => void;
  /** Tell the hook that the server now holds this value (after a save made by other means). */
  markSaved: (v: T) => void;
}

/**
 * key       unique per record and field, for example "note:12". The component must be keyed by the same record.
 * value     the text in the editor now.
 * baseline  what the server holds, as loaded. `undefined` while loading: nothing is saved before it is known.
 * save      sends a value to the server and rejects when that failed.
 */
export function useAutosave<T>(key: string, value: T, baseline: T | undefined, save: (v: T) => Promise<unknown>,
  opts: { label: string; ms?: number }): Autosave<T> {
  const ms = opts.ms ?? 800;
  const st = useRef({ saved: undefined as string | undefined, cur: value, timer: 0, retry: 0, tries: 0, alive: true,
    inflight: null as Promise<void> | null, state: "saved" as SaveState });
  const saveRef = useRef(save);
  saveRef.current = save;
  const labelRef = useRef(opts.label);
  labelRef.current = opts.label;
  const [state, setState] = useState<SaveState>("saved");
  const [error, setError] = useState<string | null>(null);
  const [recovered, setRecovered] = useState<{ value: T; at: string } | null>(null);
  st.current.cur = value;

  const mark = useCallback((s: SaveState, err: string | null = null) => {
    st.current.state = s;
    const e = entries.get(key);
    if (e) { e.state = s; e.error = err; e.label = labelRef.current; }
    if (st.current.alive) { setState(s); setError(err); }
    emit();
  }, [key]);

  const run = useCallback((): Promise<void> => {
    const s = st.current;
    if (s.saved === undefined) return Promise.resolve();
    if (s.inflight) return s.inflight.then(() => run(), () => run());
    window.clearTimeout(s.timer);
    window.clearTimeout(s.retry);
    const sending = s.cur, sent = JSON.stringify(sending);
    if (sent === s.saved) { if (s.state !== "saved") mark("saved"); return Promise.resolve(); }
    mark("saving");
    const p = tracked(() => saveRef.current(sending)).then(() => {
      if (s.tries > 0) { net.lastFailure = null; }
      s.saved = sent; s.tries = 0; s.inflight = null;
      if (JSON.stringify(s.cur) === sent) { drop(DRAFT + key); mark("saved"); }
      else { mark("dirty"); s.timer = window.setTimeout(() => { run().catch(() => {}); }, 300); }
    }, (e: any) => {
      s.inflight = null; s.tries += 1;
      mark("error", e?.message || String(e));
      if (s.alive) s.retry = window.setTimeout(() => { run().catch(() => {}); }, Math.min(30000, 3000 * 2 ** (s.tries - 1)));
      throw e;
    });
    s.inflight = p;
    return p;
  }, [key, mark]);

  // The baseline arrives once (the record was loaded). Look for text that never reached the server.
  const baseSer = baseline === undefined ? undefined : JSON.stringify(baseline);
  useEffect(() => {
    const s = st.current;
    if (baseSer === undefined || s.saved !== undefined) return;
    s.saved = baseSer;
    entries.set(key, { label: labelRef.current, state: "saved", error: null, flush: () => { run().catch(() => {}); } });
    const found = read<T>(OLD + key) || read<T>(DRAFT + key);
    drop(DRAFT + key);
    if (found && JSON.stringify(found.v) !== baseSer) {
      try { window.localStorage.setItem(OLD + key, JSON.stringify(found)); } catch { /* shown for this visit only */ }
      setRecovered({ value: found.v, at: found.t });
    } else drop(OLD + key);
    lost = lost.filter((l) => l.key !== key);
    emit();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [baseSer, key]);

  // Typing: keep a copy in the browser at once, save after a pause.
  const ser = JSON.stringify(value);
  useEffect(() => {
    const s = st.current;
    if (s.saved === undefined || ser === s.saved) return;
    write(DRAFT + key, s.cur);
    if (s.state === "saved") mark("dirty");
    window.clearTimeout(s.timer);
    if (!s.inflight) s.timer = window.setTimeout(() => { run().catch(() => {}); }, ms);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ser, key, ms]);

  // Leaving the editor: send what is not saved yet. If that fails, the browser copy stays and a notice is shown.
  useEffect(() => {
    const s = st.current;
    s.alive = true;
    return () => {
      s.alive = false;
      window.clearTimeout(s.timer);
      window.clearTimeout(s.retry);
      const finish = () => {
        if (s.saved === undefined || JSON.stringify(s.cur) === s.saved) { entries.delete(key); emit(); return; }
        const sending = s.cur, sent = JSON.stringify(sending);
        tracked(() => saveRef.current(sending)).then(() => { s.saved = sent; drop(DRAFT + key); entries.delete(key); emit(); },
          (e: any) => {
            entries.delete(key);
            lost = [...lost.filter((l) => l.key !== key), { key, label: labelRef.current, error: e?.message || String(e), at: new Date().toISOString() }];
            emit();
          });
      };
      if (s.inflight) s.inflight.then(finish, finish); else finish();
    };
  }, [key]);

  const takeRecovered = useCallback(() => {
    const r = recovered;
    drop(OLD + key);
    setRecovered(null);
    return r ? r.value : null;
  }, [recovered, key]);
  const discardRecovered = useCallback(() => { drop(OLD + key); setRecovered(null); }, [key]);
  const markSaved = useCallback((v: T) => {
    const s = st.current;
    s.saved = JSON.stringify(v);
    if (JSON.stringify(s.cur) === s.saved) { window.clearTimeout(s.timer); drop(DRAFT + key); mark("saved"); }
  }, [key, mark]);

  return { state, error, flush: run, recovered, takeRecovered, discardRecovered, markSaved };
}

const WORDS: Record<SaveState, string> = { saved: "Saved", dirty: "Not saved yet", saving: "Saving", error: "Not saved" };

/** The small label next to an editor. Says the truth: "Saved" only after the server answered. */
export function SaveLabel({ a, className = "" }: { a: { state: SaveState; error: string | null; flush: () => Promise<void> }; className?: string }) {
  if (a.state === "error") {
    return (
      <span data-save-status="error" className={"label text-accent2 " + className} title={a.error || ""}>
        Not saved, trying again <button className="underline ml-1" onClick={() => { a.flush().catch(() => {}); }}>Save now</button>
      </span>
    );
  }
  return <span data-save-status={a.state} className={"label " + className}>{WORDS[a.state]}</span>;
}

/** Shown when text typed earlier never reached the server and is still in this browser. */
export function RecoveredBar<T>({ a, onRestore, describe }: { a: Autosave<T>; onRestore: (v: T) => void; describe?: (v: T) => string }) {
  if (!a.recovered) return null;
  const when = localTime(a.recovered.at);
  return (
    <div data-recovered className="px-3 py-1.5 border-b border-accent2 text-[12px] flex items-center gap-3 flex-wrap">
      <span className="text-accent2">Text typed on {when} was not saved to the database. A copy was kept in this browser.{describe ? " " + describe(a.recovered.value) : ""}</span>
      <button className="btn h-6" onClick={() => { const v = a.takeRecovered(); if (v !== null) onRestore(v); }}>Restore that text</button>
      <button className="btn h-6" onClick={a.discardRecovered}>Discard it</button>
    </div>
  );
}

/** A band at the top of the window while something is not saved or the server does not answer. Nothing when all is well. */
export function SaveBanner() {
  const s = useSaveSummary();
  const lines: string[] = [];
  if (s.serverDown) lines.push("Research Workspace is not answering (it was stopped, or the Mac slept). What you type stays on screen and is saved as soon as it answers again. Start it with the launcher if it was closed.");
  for (const u of s.unsaved) lines.push(`Not saved yet: ${u.label}. Trying again${u.error && !s.serverDown ? " (" + u.error + ")" : ""}.`);
  for (const l of s.lost) lines.push(`${l.label} could not be saved when you left it (${l.error}). The text is kept in this browser: open it again and choose "Restore that text".`);
  if (s.lastFailure && !s.serverDown && !s.unsaved.length) lines.push(`A change could not be saved at ${s.lastFailure.at.slice(11, 16)}: ${s.lastFailure.message} Check the field you just edited; its text is still on screen.`);
  if (!lines.length) return null;
  return (
    <div role="alert" data-save-banner className="shrink-0 bg-paper border-b-2 border-accent2 text-accent2 text-[12.5px] px-4 py-2 flex items-start gap-3">
      <div className="flex-1">{lines.map((l, i) => <div key={i}>{l}</div>)}</div>
      {(s.lost.length > 0 || s.lastFailure) && <button className="underline whitespace-nowrap" onClick={dismissLost}>Dismiss</button>}
    </div>
  );
}
