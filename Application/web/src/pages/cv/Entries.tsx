// CV & Resume Builder: the master profile's entries, grouped by section, with the editor of one entry.
// Every entry shows where it came from and whether it is verified. Only the user can tick "verified";
// a change to a verified entry removes the tick (the server does it and says so).
import { useEffect, useMemo, useState } from "react";
import { api } from "../../api";
import { useAutosave, SaveLabel, RecoveredBar } from "../../autosave";
import { href, nav, useApp } from "../../store";
import { AutoTextarea, Icon, useLoad } from "../../ui";
import { Sec } from "../portfolio/pfui";
import { dateRange, entryTitle, TAG_LABEL, VERIFY_LABEL, VERIFY_TIP, type CvStatus, type Entry, type Verify } from "./cvapi";

export function VerifyChip({ v, short }: { v: Verify; short?: boolean }) {
  const cls = v === "verified" ? "text-accent border-accent" : v === "conflict" ? "text-accent2 border-accent2" : v === "consistent" ? "text-ink" : "text-muted";
  return <span className={"chip " + cls} title={VERIFY_TIP[v]}>{short ? (v === "verified" ? "✓" : v === "conflict" ? "!" : v === "consistent" ? "=" : "?") : VERIFY_LABEL[v]}</span>;
}

export interface SourceRow { key: string; label: string; path: string; date: string; kind: string; note: string; exists: boolean }

/** Entries of several sections, each with its own list; the chosen entry opens in the panel on the right. */
export function EntryPages({ sections, st, title, sub }: { sections: string[]; st: CvStatus; title: string; sub: string }) {
  const { route, fail, prompt } = useApp();
  const [showArchived, setShowArchived] = useState(false);
  const list = useLoad(() => api.get<Entry[]>("/cv/entries" + (showArchived ? "?archived=1" : "")), [showArchived]);
  const sources = useLoad(() => api.get<SourceRow[]>("/cv/sources"), []);
  const sel = Number(route.query.entry) || null;
  const label = Object.fromEntries(st.sections);
  const [drag, setDrag] = useState<number | null>(null);
  const bySec = useMemo(() => {
    const m: Record<string, Entry[]> = {};
    for (const s of sections) m[s] = [];
    for (const e of list.data || []) if (m[e.section]) m[e.section].push(e);
    return m;
  }, [list.data, sections]);
  const current = (list.data || []).find((e) => e.id === sel) || null;
  const setSel = (id: number | null) => nav(route.parts.join("/"), id ? { entry: id } : {}, true);

  const add = async (section: string) => {
    const t = await prompt({ title: `New entry in ${label[section]}`, label: "Title (role, degree, award, skill group…)", confirm: "Add" });
    if (t === null) return;
    try {
      const e = await api.post<Entry>("/cv/entries", { section, title: t, verify: "unverified", sources: [] });
      list.reload();
      setSel(e.id);
    } catch (e) { fail(e); }
  };
  const drop = async (section: string, targetId: number) => {
    if (drag == null || drag === targetId) return;
    const ids = bySec[section].map((e) => e.id).filter((i) => i !== drag);
    const at = ids.indexOf(targetId);
    ids.splice(at < 0 ? ids.length : at, 0, drag);
    setDrag(null);
    try { await api.post("/cv/entries/order", { ids }); list.reload(); } catch (e) { fail(e); }
  };

  return (
    <div className="flex-1 flex min-h-0">
      <div className="flex-1 min-w-0 overflow-auto">
        <header className="pf-head">
          <div className="min-w-0"><h1 className="pf-title">{title}</h1><div className="pf-sub">{sub}</div></div>
          <label className="flex items-center gap-1.5 text-[12px] text-muted"><input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />Show archived</label>
        </header>
        <div className="px-8 py-4 max-w-[980px]">
          {list.error && <div className="text-accent2">{list.error}</div>}
          {sections.map((s) => (
            <section key={s} className="mb-7" aria-label={label[s]}>
              <Sec title={<span className="flex items-baseline gap-3">{label[s]}<span className="label">{bySec[s].length}</span></span>}
                right={<button className="pf-link" onClick={() => add(s)}>+ Add</button>} />
              {!bySec[s].length && <div className="text-muted text-[12.5px] py-2">Nothing here yet.</div>}
              <ul>
                {bySec[s].map((e) => (
                  <li key={e.id} draggable onDragStart={() => setDrag(e.id)} onDragOver={(ev) => ev.preventDefault()} onDrop={() => drop(s, e.id)}
                    className={"grid grid-cols-[14px_1fr_150px_110px] gap-3 items-baseline py-1.5 border-b border-line cursor-pointer " +
                      (sel === e.id ? "bg-wash" : "hover:bg-wash") + (e.visibility === "hide" || e.archived_at ? " text-muted" : "")}
                    onClick={() => setSel(e.id)}>
                    <span className="text-muted cursor-grab select-none" title="Drag to reorder">⋮⋮</span>
                    <span className="min-w-0">
                      <span className="font-medium">{entryTitle(e)}</span>
                      {(e.org || e.atlas?.organization) && <span className="text-muted">, {e.org || e.atlas?.organization}</span>}
                      {e.atlas_id && <span className="chip ml-2" title="Linked to the Project Atlas">{e.atlas_id}</span>}
                      {e.visibility === "hide" && <span className="chip ml-2">hidden</span>}
                      {e.archived_at && <span className="chip ml-2">archived</span>}
                    </span>
                    <span className="mono text-muted truncate">{dateRange(e) || (e.atlas ? e.atlas.years || "" : "")}</span>
                    <span className="text-right"><VerifyChip v={e.verify} /></span>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      </div>
      {current && (
        <aside className="w-[440px] shrink-0 border-l border-line overflow-auto bg-paper" aria-label="Entry">
          <EntryForm key={current.id} e={current} st={st} sources={sources.data || []} onChanged={list.reload} onClose={() => setSel(null)} />
        </aside>
      )}
    </div>
  );
}

type Form = Pick<Entry, "title" | "org" | "location" | "start" | "end" | "ongoing" | "date_text" | "description" | "bullets" | "url" | "extra" | "relevance" | "visibility" | "verify_note" | "atlas_id">;
const pick = (e: Entry): Form => ({ title: e.title, org: e.org, location: e.location, start: e.start, end: e.end, ongoing: e.ongoing, date_text: e.date_text,
  description: e.description, bullets: e.bullets, url: e.url, extra: e.extra, relevance: e.relevance, visibility: e.visibility, verify_note: e.verify_note, atlas_id: e.atlas_id });

const EXTRA: Record<string, [string, string][]> = {
  publications: [["authors", "Authors (as printed)"], ["venue", "Venue"], ["status_text", "Status line"], ["pub_status", "Status (published, accepted…)"]],
  education: [["gpa", "GPA"], ["thesis", "Thesis"]],
  references: [["email", "Email"]],
};

export function EntryForm({ e, st, sources, onChanged, onClose }: { e: Entry; st: CvStatus; sources: SourceRow[]; onChanged: () => void; onClose: () => void }) {
  const { toast, fail, confirm } = useApp();
  const [f, setF] = useState<Form>(pick(e));
  const [verify, setVerify] = useState<Verify>(e.verify);
  const a = useAutosave<Form>(`cv-entry:${e.id}`, f, pick(e), async (v) => {
    const r = await api.patch<Entry>(`/cv/entries/${e.id}`, v);
    if (r.verification_reset) { setVerify(r.verify); toast("The text changed, so the 'verified' tick was removed. Check it and tick again.", "warn"); }
    onChanged();
  }, { label: "CV entry " + entryTitle(e) });
  const hist = useLoad(() => api.get<{ items: { ts: string; field: string; old: string | null; new: string | null; origin: string }[]; total: number }>(`/cv/changes?entity=entry&id=${e.id}&limit=30`), [e.id, a.state === "saved"]);
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setF((x) => ({ ...x, [k]: v }));
  const src = Object.fromEntries(sources.map((s) => [s.key, s]));
  const isProject = e.section === "projects";

  const setVerified = async (v: Verify) => {
    try {
      await a.flush();
      const r = await api.patch<Entry>(`/cv/entries/${e.id}`, { verify: v });
      setVerify(r.verify);
      onChanged();
    } catch (err) { fail(err); }
  };
  const archive = async () => {
    if (!(await confirm({ title: "Archive this entry?", body: "It leaves every list and new document. Documents that already use it keep it until you change them. You can restore it (Show archived).", confirm: "Archive" }))) return;
    try { await api.post(`/cv/entries/${e.id}/${e.archived_at ? "restore" : "archive"}`, {}); onChanged(); onClose(); } catch (err) { fail(err); }
  };

  return (
    <div className="text-[12.5px]">
      <div className="flex items-center justify-between px-4 h-11 border-b border-line sticky top-0 bg-paper z-10">
        <span className="label">{Object.fromEntries(st.sections)[e.section]}</span>
        <span className="flex items-center gap-3"><SaveLabel a={a} /><button className="btn-ghost" onClick={onClose} aria-label="Close"><Icon name="x" /></button></span>
      </div>
      <RecoveredBar a={a} onRestore={(v) => setF(v)} />
      <div className="p-4 space-y-3">
        <div className="flex items-center gap-2 flex-wrap">
          <VerifyChip v={verify} />
          {verify !== "verified"
            ? <button className="btn" onClick={() => setVerified("verified")} title="You checked this entry against your own records">Mark verified</button>
            : <button className="btn" onClick={() => setVerified("unverified")}>Remove tick</button>}
          <select className="input w-auto" value={f.visibility} onChange={(ev) => set("visibility", ev.target.value as "show" | "hide")} aria-label="Visibility">
            <option value="show">Offered to documents</option><option value="hide">Hidden (kept, not offered)</option>
          </select>
        </div>
        {e.verify_note && <p className="text-muted leading-snug">{e.verify_note}</p>}

        {isProject && e.atlas && (
          <div className="border border-line p-2.5 bg-wash/40">
            <div className="label mb-1">From the Project Atlas · {e.atlas_id} (the Atlas stays the authority)</div>
            <div className="font-medium">{e.atlas.name}</div>
            <div className="text-muted">{[e.atlas.years, e.atlas.organization, e.atlas.typology, e.atlas.contribution === "TEAM" ? "Team" : e.atlas.contribution === "IND" ? "Individual" : "", e.atlas.leadership].filter(Boolean).join(" · ")}</div>
            <a className="pf-link mt-1 inline-block" href={href(`portfolio/library/${e.atlas.id}`)}>Open in Portfolio Studio</a>
          </div>
        )}
        {isProject && !e.atlas && e.atlas_id && <div className="text-accent2">Atlas {e.atlas_id} is not in Portfolio Studio.</div>}

        <L label={isProject ? "Title in the CV (empty: the Atlas name)" : "Title"}><input className="input" value={f.title} onChange={(ev) => set("title", ev.target.value)} /></L>
        {e.section !== "skills" && e.section !== "languages" && e.section !== "summary" && <>
          <L label={isProject ? "Organisation (empty: the Atlas organisation)" : "Organisation"}><input className="input" value={f.org} onChange={(ev) => set("org", ev.target.value)} /></L>
          <L label="Place"><input className="input" value={f.location} onChange={(ev) => set("location", ev.target.value)} /></L>
          <div className="grid grid-cols-[1fr_1fr_auto] gap-2 items-end">
            <L label="Start (YYYY or YYYY-MM)"><input className="input mono" value={f.start} onChange={(ev) => set("start", ev.target.value)} placeholder="2025-08" /></L>
            <L label="End"><input className="input mono" value={f.end} disabled={!!f.ongoing} onChange={(ev) => set("end", ev.target.value)} placeholder="2027-05" /></L>
            <label className="flex items-center gap-1 h-7"><input type="checkbox" checked={!!f.ongoing} onChange={(ev) => set("ongoing", ev.target.checked ? 1 : 0)} />ongoing</label>
          </div>
          <L label="Shown date (optional, replaces the dates above: 'Fall 2026', '2014 – 2021')"><input className="input" value={f.date_text} onChange={(ev) => set("date_text", ev.target.value)} /></L>
        </>}
        <L label={e.section === "skills" ? "Items" : e.section === "references" ? "Position" : "Description"}>
          <AutoTextarea className="input" rows={3} value={f.description} onChange={(ev) => set("description", ev.target.value)} />
        </L>
        {!["skills", "languages", "summary", "references"].includes(e.section) && (
          <L label="Bullets (one per line)">
            <AutoTextarea className="input" rows={3} value={f.bullets.join("\n")} onChange={(ev) => set("bullets", ev.target.value.split("\n"))} />
          </L>
        )}
        {(EXTRA[e.section] || []).map(([k, l]) => (
          <L key={k} label={l}><input className="input" value={f.extra[k] || ""} onChange={(ev) => set("extra", { ...f.extra, [k]: ev.target.value })} /></L>
        ))}
        <L label="Link (https://… or a DOI address)"><input className="input mono" value={f.url} onChange={(ev) => set("url", ev.target.value)} /></L>
        {!isProject && <L label="Linked Atlas project (ID, optional)"><input className="input mono w-28" value={f.atlas_id} onChange={(ev) => set("atlas_id", ev.target.value.toUpperCase())} placeholder="P21" /></L>}

        <div>
          <div className="label mb-1">Relevant for</div>
          <div className="flex flex-wrap gap-1">
            {st.tags.map((t) => {
              const on = f.relevance.includes(t);
              return <button key={t} className={"chip " + (on ? "text-ink border-ink" : "")} aria-pressed={on}
                onClick={() => set("relevance", on ? f.relevance.filter((x) => x !== t) : [...f.relevance, t])}>{TAG_LABEL[t] || t}</button>;
            })}
          </div>
        </div>

        <L label="Your note (not printed)"><AutoTextarea className="input" rows={2} value={f.verify_note} onChange={(ev) => set("verify_note", ev.target.value)} /></L>

        <div>
          <div className="label mb-1">Sources ({e.sources.length})</div>
          {!e.sources.length && <div className="text-muted">Typed in the app.</div>}
          <ul className="space-y-1">
            {e.sources.map((k) => (
              <li key={k} className="flex items-baseline gap-2">
                <span className="mono text-muted w-10 shrink-0">{k}</span>
                <span className="min-w-0 flex-1">{src[k]?.label || k}{src[k]?.date && <span className="text-muted"> · {src[k].date}</span>}</span>
                {src[k]?.path && <button className="pf-link shrink-0" disabled={!src[k].exists} title={src[k].exists ? src[k].path : "Not reachable now: " + src[k].path}
                  onClick={() => api.post(`/cv/sources/${k}/reveal`, {}).catch(fail)}>Show</button>}
              </li>
            ))}
          </ul>
        </div>

        <details>
          <summary className="label cursor-pointer">Changes ({hist.data?.total ?? 0})</summary>
          <ul className="mt-1 space-y-1">
            {(hist.data?.items || []).map((h, i) => (
              <li key={i} className="text-[11.5px]"><span className="mono text-muted">{h.ts.slice(0, 16).replace("T", " ")}</span> {h.field} <span className="text-muted">({h.origin})</span>
                {h.old != null && h.new != null && <div className="text-muted truncate" title={`${h.old} → ${h.new}`}>{String(h.old).slice(0, 60)} → {String(h.new).slice(0, 60)}</div>}</li>
            ))}
          </ul>
        </details>
        <div className="pt-2 border-t border-line flex justify-between">
          <span className="text-muted">{e.key ? `Audit key ${e.key}` : "Typed in the app"}</span>
          <button className="btn-danger" onClick={archive}>{e.archived_at ? "Restore" : "Archive"}</button>
        </div>
      </div>
    </div>
  );
}

function L({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="block"><span className="label block mb-0.5 normal-case tracking-normal text-[11px]">{label}</span>{children}</label>;
}

export function useSources() {
  const [s, setS] = useState<SourceRow[]>([]);
  useEffect(() => { api.get<SourceRow[]>("/cv/sources").then(setS).catch(() => {}); }, []);
  return s;
}
