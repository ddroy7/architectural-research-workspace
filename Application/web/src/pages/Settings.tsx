// Settings: general, research folders, storage, AI (optional, see AiSettings.tsx), privacy, backup, system.
import AiSettingsTab from "./AiSettings";
import ZoteroSettings from "./ZoteroSettings";
import { useEffect, useState } from "react";
import { api, fmtBytes, fmtDateTime, type Folder } from "../api";
import { href, useApp } from "../store";
import { ErrorNote, Icon, IconBtn, Inline, Modal, PageHeader, SectionHead, useLoad } from "../ui";
import { useNav } from "../App";

const TABS = [["general", "General"], ["folders", "Research folders"], ["storage", "Storage"], ["ai", "AI"], ["zotero", "Zotero"], ["privacy", "Privacy"], ["backup", "Backup and portability"], ["system", "System"]] as const;

export default function SettingsPage() {
  const { route } = useApp();
  const tab = route.parts[1] || "general";
  return (
    <>
      <PageHeader kicker="13 · Settings" title="Settings" />
      <div className="flex-1 min-h-0 flex">
        <nav className="w-[200px] shrink-0 border-r border-line py-3" aria-label="Settings sections">
          {TABS.map(([k, l]) => <a key={k} href={href("settings/" + k)} aria-current={tab === k ? "page" : undefined} className={"block h-7 leading-7 px-5 hover:bg-wash " + (tab === k ? "bg-wash font-medium" : "")}>{l}</a>)}
        </nav>
        <div className="flex-1 overflow-auto">
          <div className="max-w-[860px] px-8 py-6" data-settings={tab}>
            {tab === "general" && <General />}
            {tab === "folders" && <Folders />}
            {tab === "storage" && <Storage />}
            {tab === "ai" && <Ai />}
            {tab === "zotero" && <ZoteroSettings />}
            {tab === "privacy" && <Privacy />}
            {tab === "backup" && <Backup />}
            {tab === "system" && <System />}
          </div>
        </div>
      </div>
    </>
  );
}

function Row({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[220px_1fr] gap-6 py-3 border-b border-line items-start">
      <div><div className="font-medium">{label}</div>{hint && <div className="text-muted text-[12px] mt-0.5">{hint}</div>}</div>
      <div>{children}</div>
    </div>
  );
}

// ---------- general

function General() {
  const { settings, saveSettings } = useApp();
  const { all, hidden, setHidden, setOrder } = useNav();
  const move = (i: number, d: number) => {
    const j = i + d;
    if (j < 0 || j >= all.length) return;
    const keys = all.map((s) => s.key);
    [keys[i], keys[j]] = [keys[j], keys[i]];
    setOrder(keys);
  };
  return (
    <>
      <SectionHead title="Appearance" />
      <Row label="Theme">
        <div className="flex gap-1.5">{(["light", "dark"] as const).map((t) => <button key={t} aria-pressed={settings.theme === t} className={settings.theme === t ? "btn-primary capitalize" : "btn capitalize"} onClick={() => saveSettings({ theme: t })}>{t}</button>)}</div>
      </Row>
      <Row label="Reading text size" hint="Applies to notes, project texts and extracted document text.">
        <div className="flex items-center gap-3">
          <input type="range" min={85} max={140} step={5} aria-label="Reading text size" value={settings.font_scale} onChange={(e) => saveSettings({ font_scale: Number(e.target.value) })} />
          <span className="mono">{settings.font_scale}%</span>
          <span className="prose-dr">Sample text</span>
        </div>
      </Row>
      <div className="h-6" />
      <SectionHead title="Navigation" />
      <p className="text-muted mb-2">Choose which sections appear in the left navigation and in which order. Sections marked “not built yet” are placeholders.</p>
      <div data-nav-settings>
        {all.map((s, i) => (
          <div key={s.key} className="flex items-center gap-3 h-8 border-b border-line">
            <input type="checkbox" aria-label={`Show ${s.label}`} disabled={s.key === "settings"} checked={!hidden.includes(s.key)} onChange={(e) => setHidden(e.target.checked ? hidden.filter((h) => h !== s.key) : [...hidden, s.key])} />
            <span className="mono text-muted w-6">{s.n}</span>
            <span className="flex-1">{s.label}{s.phase > 1 && <span className="text-muted"> · not built yet</span>}</span>
            <IconBtn icon="up" title="Move up" disabled={i === 0} onClick={() => move(i, -1)} />
            <IconBtn icon="down" title="Move down" disabled={i === all.length - 1} onClick={() => move(i, 1)} />
          </div>
        ))}
      </div>
      <button className="btn mt-2" onClick={() => { setOrder([]); setHidden([]); }}>Reset navigation</button>
      <div className="h-6" />
      <SectionHead title="Keyboard shortcuts" />
      <dl className="grid grid-cols-[160px_1fr] gap-y-1.5">
        {[["⌘K", "Search everything and run commands"], ["⌘\\", "Show or hide the navigation"], ["⌘⇧L", "Switch light and dark mode"], ["⌘F (reader)", "Search inside the document"], ["← →  (reader)", "Previous and next page"], ["+  −  (reader)", "Zoom"], ["⌘Enter", "Save a quick capture or page comment"], ["Esc", "Close dialogs, cancel capture, leave distraction-free mode"]]
          .map(([k, v]) => <div key={k} className="contents"><dt className="mono">{k}</dt><dd>{v}</dd></div>)}
      </dl>
    </>
  );
}

// ---------- research folders

function Folders() {
  const { boot, reload, fail, toast, confirm, index, pokeIndex, settings, saveSettings } = useApp();
  const [path, setPath] = useState("");
  const [busy, setBusy] = useState(false);
  const [excl, setExcl] = useState<Folder | null>(null);
  const [recon, setRecon] = useState<Folder | null>(null);
  const [level, setLevel] = useState("");
  const [logLim, setLogLim] = useState(200);
  const { data: logPage, reload: reloadLog } = useLoad<{ total: number; items: any[] }>(() => api.get("/index/log", { level, limit: logLim, paged: 1 }), [level, logLim, index?.last_finished, index?.running]);
  const log = logPage?.items;

  const connect = async (p: string) => {
    if (!p.trim()) return;
    try { await api.post("/folders", { path: p.trim() }); setPath(""); toast("Folder connected. Indexing has started.", "ok"); await reload(); pokeIndex(); } catch (e) { fail(e); }
  };
  const choose = async (then: (p: string) => void) => {
    setBusy(true);
    try { const r = await api.post<{ path: string | null }>("/folders/choose"); if (r.path) then(r.path); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const after = async () => { await reload(); pokeIndex(); };
  const disconnect = async (f: Folder) => {
    if (!(await confirm({ title: `Disconnect “${f.label}”?`, body: <>No file on your computer is touched. Documents you annotated, tagged, added to projects or marked are kept as “missing” so that your work on them survives; untouched records are removed from the library.</>, confirm: "Disconnect", danger: true }))) return;
    try { await api.del("/folders/" + f.id); toast("Folder disconnected.", "ok"); after(); } catch (e) { fail(e); }
  };

  return (
    <>
      <SectionHead title="Connect Research Folder" />
      <p className="text-muted mb-3 max-w-[70ch]">Choose a folder that already holds your books, papers, drawings and images: on this Mac, an external drive, or a locally synchronised Google Drive or iCloud folder. Files are indexed where they are. They are never copied, renamed, moved or deleted.</p>
      <div className="flex gap-1.5 mb-1">
        <button className="btn-primary" disabled={busy} onClick={() => choose(connect)}><Icon name="folder" size={12} /> {busy ? "Waiting for the folder dialog…" : "Choose folder…"}</button>
        <input className="input flex-1 mono" placeholder="or type a folder path, for example ~/Documents/Research" aria-label="Folder path" value={path} onChange={(e) => setPath(e.target.value)} onKeyDown={(e) => e.key === "Enter" && connect(path)} />
        <button className="btn" disabled={!path.trim()} onClick={() => connect(path)}>Connect</button>
      </div>
      {busy && <p className="text-muted text-[12px]">The macOS folder dialog may open behind the browser window. Check the Dock.</p>}

      <div className="h-6" />
      <SectionHead title="Connected folders" right={<button className="btn" disabled={!boot.folders.length} onClick={() => api.post("/scan").then(() => { toast("Rescan started."); pokeIndex(); }).catch(fail)}><Icon name="refresh" size={12} /> Rescan all</button>} />
      {boot.folders.length === 0 && <p className="text-muted">No folder is connected yet.</p>}
      {boot.folders.map((f) => (
        <div key={f.id} className="py-3 border-b border-line" data-folder={f.id}>
          <div className="flex items-start gap-3">
            <Icon name="folder" className={"mt-1 " + (f.available ? "text-muted" : "text-accent2")} />
            <div className="flex-1 min-w-0">
              <Inline className="font-medium" label="Folder label" value={f.label} onSave={(v) => v.trim() && api.patch("/folders/" + f.id, { label: v.trim() }).then(after).catch(fail)} />
              <div className="mono text-muted break-all">{f.path}</div>
              <div className="mono mt-1">
                {f.available ? <span className="text-accent">reachable</span> : <span className="text-accent2">not reachable (drive disconnected, or folder moved or renamed)</span>}
                {" · "}{f.n_docs} files{f.n_missing ? <span className="text-accent2"> · {f.n_missing} missing</span> : null}{f.n_errors ? <span className="text-accent2"> · {f.n_errors} errors</span> : null}{f.n_unsupported ? ` · ${f.n_unsupported} unsupported` : ""}
                {f.last_scan_at ? ` · scanned ${fmtDateTime(f.last_scan_at)}` : " · not scanned yet"}
              </div>
              {JSON.parse(f.excludes || "[]").length > 0 && <div className="mono text-muted mt-0.5">Excluded: {JSON.parse(f.excludes).join(", ")}</div>}
            </div>
            <div className="flex flex-wrap gap-1.5 justify-end">
              <button className="btn" onClick={() => api.post(`/folders/${f.id}/scan`).then(() => { toast("Rescan started."); pokeIndex(); }).catch(fail)}>Rescan</button>
              <button className="btn" onClick={() => setExcl(f)}>Exclusions</button>
              <button className="btn" onClick={() => setRecon(f)}>Reconnect</button>
              <button className="btn-danger" onClick={() => disconnect(f)}>Disconnect</button>
            </div>
          </div>
        </div>
      ))}

      <div className="h-6" />
      <SectionHead title="Indexing" />
      <Row label="Status">
        {index?.running ? (
          <div data-index-running>
            <div>{index.phase === "scan" ? "Looking for new, changed, moved and deleted files" : "Reading files"}{index.total ? ` · ${index.done} of ${index.total}` : ""}</div>
            <div className="h-[3px] bg-line mt-2"><div className="h-full bg-accent" style={{ width: index.total ? `${(index.done / index.total) * 100}%` : "5%" }} /></div>
            <div className="mono text-muted mt-1 truncate">{index.current}</div>
          </div>
        ) : <div data-index-idle>Idle{index?.last_finished ? ` · last pass finished ${fmtDateTime(index.last_finished)}` : ""}{index?.last_summary ? <div className="mono text-muted mt-1">{typeof index.last_summary === "string" ? index.last_summary : Object.entries(index.last_summary).filter(([k]) => k !== "at").map(([k, v]) => `${k}: ${v}`).join(" · ")}</div> : null}</div>}
      </Row>
      <Row label="Folder monitoring" hint="While the application runs, connected folders are checked again at this interval.">
        <select className="input w-auto" aria-label="Monitoring interval" value={settings.watch_interval} onChange={(e) => saveSettings({ watch_interval: Number(e.target.value) })}>
          {[[30, "Every 30 seconds"], [60, "Every minute"], [300, "Every 5 minutes"], [900, "Every 15 minutes"], [3600, "Every hour"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </Row>
      <Row label="Broken references"><a className="underline" href={href("library", { state: "missing" })}>Missing files</a> · <a className="underline" href={href("library", { state: "errors" })}>Indexing errors</a> · <a className="underline" href={href("library", { state: "unsupported" })}>Unsupported files</a> · <a className="underline" href={href("library", { state: "excluded" })}>Excluded files</a></Row>

      <div className="h-6" />
      <SectionHead title="Indexing log" right={<>
        <select className="input w-auto h-6" aria-label="Log level" value={level} onChange={(e) => setLevel(e.target.value)}><option value="">All</option><option value="warn">Warnings</option><option value="error">Errors</option><option value="info">Information</option></select>
        <button className="btn-ghost" onClick={() => api.del("/index/log").then(reloadLog).catch(fail)}>Clear</button>
      </>} />
      <div className="max-h-[320px] overflow-auto border border-line bg-paper" data-index-log>
        {log && log.length === 0 && <p className="p-3 text-muted">The log is empty.</p>}
        {logPage && logPage.total > logPage.items.length && <p className="p-2 text-muted text-[12px] border-b border-line">The newest {logPage.items.length} of {logPage.total} messages. <button className="underline" onClick={() => setLogLim(logLim + 1000)}>Show more</button></p>}
        {log?.map((l) => (
          <div key={l.id} className="grid grid-cols-[124px_44px_1fr] gap-2 px-3 py-1 border-b border-line mono">
            <span className="text-muted">{fmtDateTime(l.ts)}</span>
            <span className={l.level === "error" ? "text-accent2" : l.level === "warn" ? "text-accent2/80" : "text-muted"}>{l.level}</span>
            <span className="break-all">{l.message}{l.path && <span className="text-muted"> · {l.path}</span>}</span>
          </div>
        ))}
      </div>

      {excl && <Exclusions f={excl} onClose={() => setExcl(null)} onSaved={() => { setExcl(null); after(); }} />}
      {recon && <Reconnect f={recon} choose={choose} busy={busy} onClose={() => setRecon(null)} onSaved={() => { setRecon(null); after(); }} />}
    </>
  );
}

function Exclusions({ f, onClose, onSaved }: { f: Folder; onClose: () => void; onSaved: () => void }) {
  const { fail, toast } = useApp();
  const [text, setText] = useState(JSON.parse(f.excludes || "[]").join("\n"));
  return (
    <Modal title={`Exclusions for “${f.label}”`} onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" onClick={() => api.patch("/folders/" + f.id, { excludes: text.split("\n").map((s: string) => s.trim()).filter(Boolean) }).then(() => { toast("Exclusions saved. Rescanning.", "ok"); onSaved(); }).catch(fail)}>Save</button></>}>
      <p className="text-muted mb-3">One entry per line. Use a sub-folder path inside this folder (for example <span className="mono">Archive/Old drafts</span>) or a pattern (for example <span className="mono">*.tmp</span> or <span className="mono">*/node_modules/*</span>). Excluded files stay on disk and are hidden from the library. To exclude a single document, use “Exclude from library” in its details.</p>
      <textarea autoFocus className="input mono" rows={8} aria-label="Exclusions" value={text} onChange={(e) => setText(e.target.value)} />
    </Modal>
  );
}

function Reconnect({ f, onClose, onSaved, choose, busy }: { f: Folder; onClose: () => void; onSaved: () => void; choose: (then: (p: string) => void) => void; busy: boolean }) {
  const { fail, toast } = useApp();
  const [path, setPath] = useState(f.path);
  return (
    <Modal title={`Reconnect “${f.label}”`} onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!path.trim() || path === f.path} onClick={() => api.patch("/folders/" + f.id, { path }).then(() => { toast("Folder reconnected. Rescanning.", "ok"); onSaved(); }).catch(fail)}>Reconnect</button></>}>
      <p className="text-muted mb-3">If you moved or renamed this folder, point Research Workspace at its new location. Documents keep their notes, annotations and project links because they are stored relative to the folder.</p>
      <div className="label mb-1">Was</div><div className="mono mb-3 break-all">{f.path}</div>
      <div className="label mb-1">New location</div>
      <div className="flex gap-1.5">
        <input className="input mono flex-1" aria-label="New folder path" value={path} onChange={(e) => setPath(e.target.value)} />
        <button className="btn" disabled={busy} onClick={() => choose(setPath)}>Choose…</button>
      </div>
    </Modal>
  );
}

// ---------- storage, AI, privacy

interface Sys {
  version: string; schema_version: number; python: string; sqlite: string; fts5: boolean; platform: string; root: string; data_dir: string;
  backup_dir: string; export_dir: string; log_dir: string; db_bytes: number; backup_bytes: number; counts: Record<string, number>;
  health: { folders_unavailable: number; missing: number; errors: number; pending: number; integrity: string; last_backup: string | null;
    backup_status?: { last_ok?: string; last_error?: string; last_error_at?: string }; verifications_removed?: number }; server_log: string;
}

function Storage() {
  const { fail, prompt, confirm } = useApp();
  const { data: s, error } = useLoad<Sys>(() => api.get("/system"), []);
  const [msg, setMsg] = useState<string | null>(null);
  if (error) return <ErrorNote text={error} />;
  if (!s) return <div className="label">Loading</div>;
  const move = async () => {
    const target = await prompt({ title: "Move the Data folder", label: "New location (an empty or new folder)", placeholder: "~/Documents/ResearchWorkspaceData", confirm: "Continue" });
    if (!target?.trim()) return;
    if (!(await confirm({ title: "Copy the database to the new location?", body: <>The database is copied to <span className="mono">{target}</span>. The old Data folder is left in place as a safety copy. You then need to quit and start Research Workspace again.</>, confirm: "Move storage" }))) return;
    try { const r = await api.post("/storage/move", { path: target.trim() }); setMsg(r.message); } catch (e) { fail(e); }
  };
  return (
    <>
      <SectionHead title="Where your research data lives" />
      <Row label="Research Workspace folder"><span className="mono break-all">{s.root}</span></Row>
      <Row label="Data folder" hint="The database with everything you create: metadata, annotations, notes, projects, tasks, extracted text.">
        <div className="mono break-all">{s.data_dir}</div>
        <button className="btn mt-2" onClick={move}>Move storage location…</button>
        {msg && <p className="mt-2 text-accent" data-move-msg>{msg}</p>}
      </Row>
      <Row label="Database size"><span className="mono">{fmtBytes(s.db_bytes)}</span></Row>
      <Row label="Backups"><span className="mono break-all">{s.backup_dir} · {fmtBytes(s.backup_bytes)}</span></Row>
      <Row label="Exports"><span className="mono break-all">{s.export_dir}</span></Row>
      <Row label="Contents"><span className="mono">{Object.entries(s.counts).map(([k, v]) => `${v} ${k}`).join(" · ")}</span></Row>
      <Row label="Original documents" hint="Not stored by Research Workspace.">They stay in your own folders and are not part of the database or its backups. Back them up separately, for example with Time Machine.</Row>
      <Row label="Caches and thumbnails">Page previews are drawn on demand and kept only in memory while the window is open. There is no cache on disk to manage.</Row>
    </>
  );
}

function Ai() {
  return <AiSettingsTab />;
}

function Privacy() {
  const { settings, saveSettings } = useApp();
  return (
    <>
      <SectionHead title="Privacy" />
      <Row label="Local-only mode" hint="On by default.">
        <label className="flex items-start gap-2">
          <input type="checkbox" className="mt-1" checked={settings.local_only} onChange={(e) => saveSettings({ local_only: e.target.checked })} />
          <span>Never contact the internet. While this is on, the Crossref metadata lookup is blocked.</span>
        </label>
      </Row>
      <Row label="What can leave this computer">
        {settings.local_only ? <span data-privacy-state="local">Nothing. The application makes no network requests other than to itself on this computer.</span>
          : <span data-privacy-state="crossref">Only this: when you click “Crossref lookup” on a document, its DOI is sent to api.crossref.org. No document text, notes or annotations are ever sent.</span>}
      </Row>
      <Row label="Access">The server listens only on this computer (127.0.0.1). Other devices on your network cannot reach it. Requests need a session cookie that is set when this page loads.</Row>
      <Row label="Interview data">The Interviews section is not built yet. Transcripts kept in connected folders are indexed locally like any other document and are never sent anywhere.</Row>
    </>
  );
}

// ---------- backup

function Backup() {
  const { fail, toast, confirm, settings, saveSettings, prompt } = useApp();
  const { data: list, reload } = useLoad<{ name: string; path: string; bytes: number; created_at: string }[]>(() => api.get("/backups"), []);
  const [busy, setBusy] = useState(false);
  const [exported, setExported] = useState<string | null>(null);
  const create = async () => {
    setBusy(true);
    try { const b = await api.post("/backups"); toast(`Backup created: ${b.name}`, "ok"); reload(); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const restore = async (body: { name?: string; path?: string }, label: string) => {
    if (!(await confirm({ title: `Restore ${label}?`, body: "The current database is replaced by the one in this backup. A safety backup of the current state is made first, so this can be undone by restoring that one.", confirm: "Restore", danger: true }))) return;
    try {
      const r = await api.post("/backups/restore", body);
      toast(`Restored ${r.restored}. Safety backup: ${r.safety_backup}. Reloading.`, "ok");
      window.setTimeout(() => window.location.reload(), 1500);
    } catch (e) { fail(e); }
  };
  return (
    <>
      <SectionHead title="Backups of application data" right={<button className="btn-primary" disabled={busy} onClick={create}>{busy ? "Creating…" : "Create backup now"}</button>} />
      <p className="text-muted mb-3 max-w-[70ch]">A backup is a zip file with the complete database: metadata, annotations, notes, projects, tasks and extracted text. It does not contain your original documents; those stay in your folders and need their own backup. To move to another computer, copy the ResearchWorkspace folder or one backup file.</p>
      <div className="border-t border-line" data-backups>
        {list && list.length === 0 && <p className="py-3 text-muted">No backups yet.</p>}
        {list?.map((b) => (
          <div key={b.name} className="flex items-center gap-3 h-9 border-b border-line">
            <span className="mono flex-1 truncate" title={b.path}>{b.name}</span>
            <span className="mono text-muted">{fmtDateTime(b.created_at)} · {fmtBytes(b.bytes)}</span>
            <button className="btn" onClick={() => restore({ name: b.name }, b.name)}>Restore</button>
          </div>
        ))}
      </div>
      <button className="btn mt-3" onClick={async () => { const p = await prompt({ title: "Restore from a backup file elsewhere", label: "Full path of the backup .zip file", confirm: "Continue" }); if (p?.trim()) restore({ path: p.trim() }, p.trim()); }}>Restore from another file…</button>

      <div className="h-6" />
      <SectionHead title="Automatic backups" />
      <Row label="While the application runs">
        <select className="input w-auto" aria-label="Backup interval" value={settings.backup_interval_hours} onChange={(e) => saveSettings({ backup_interval_hours: Number(e.target.value) })}>
          {[[0, "Off"], [6, "Every 6 hours"], [24, "Once a day"], [168, "Once a week"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </Row>
      <Row label="Keep" hint="Older automatic backups are deleted.">
        <select className="input w-auto" aria-label="Backups to keep" value={settings.backup_keep} onChange={(e) => saveSettings({ backup_keep: Number(e.target.value) })}>
          {[7, 14, 30, 60].map((v) => <option key={v} value={v}>{v} backups</option>)}
        </select>
      </Row>

      <div className="h-6" />
      <SectionHead title="Human-readable export" />
      <p className="text-muted mb-3 max-w-[70ch]">Writes all notes as Markdown files, plus the library as BibTeX, annotations, projects and tasks in open formats, into the Exports folder. Readable without Research Workspace.</p>
      <button className="btn" onClick={() => api.post("/export/all").then((r) => { setExported(r.path); toast("Export written.", "ok"); }).catch(fail)}><Icon name="download" size={12} /> Export all research data</button>
      {exported && <p className="mono mt-2 break-all" data-exported>Written to {exported}</p>}
      <div className="h-6" />
      <SectionHead title="Import" />
      <p className="text-muted">References (BibTeX, RIS, Zotero exports) are imported in the <a className="underline" href={href("library")}>Research Library</a> under Import / Export. A whole database is brought in by restoring a backup above.</p>
    </>
  );
}

// ---------- system

function System() {
  const { fail, confirm } = useApp();
  const { data: s, error, reload } = useLoad<Sys>(() => api.get("/system"), []);
  const [stopped, setStopped] = useState(false);
  useEffect(() => { const t = window.setInterval(reload, 15000); return () => window.clearInterval(t); }, [reload]);
  if (stopped) return <p className="h-serif text-[18px]">Research Workspace has stopped. You can close this window. Start it again with the launcher.</p>;
  if (error) return <ErrorNote text={error} />;
  if (!s) return <div className="label">Loading</div>;
  const ok = (good: boolean, text: string) => <span className={good ? "text-accent" : "text-accent2"}>{good ? "✓" : "!"} {text}</span>;
  return (
    <>
      <SectionHead title="Version" />
      <Row label="Research Workspace"><span className="mono">{s.version}</span></Row>
      <Row label="Database schema"><span className="mono">version {s.schema_version}</span></Row>
      <Row label="Runs on"><span className="mono">Python {s.python} · SQLite {s.sqlite} · {s.platform}</span></Row>
      <Row label="Updates">There is no automatic update and no update server. The application changes only when you (or a coding assistant you ask) change the files in the Application folder. See README.</Row>
      <div className="h-6" />
      <SectionHead title="System health" right={<button className="btn-ghost" onClick={reload}><Icon name="refresh" size={12} /> Check again</button>} />
      <div className="space-y-1.5" data-health>
        <div>{ok(s.health.integrity === "ok", `Database integrity check: ${s.health.integrity}`)}</div>
        <div>{ok(s.fts5, s.fts5 ? "Full-text search (FTS5) available" : "FTS5 is missing in this Python's SQLite. Search falls back to slower matching.")}</div>
        <div>{ok(s.health.folders_unavailable === 0, s.health.folders_unavailable ? `${s.health.folders_unavailable} connected folder(s) not reachable` : "All connected folders reachable")}</div>
        <div>{ok(s.health.missing === 0, `${s.health.missing} missing file(s)`)}</div>
        <div>{ok(s.health.errors === 0, `${s.health.errors} indexing error(s)`)}</div>
        <div>{ok(true, `${s.health.pending} file(s) waiting to be indexed`)}</div>
        <div>{ok(!!s.health.last_backup, s.health.last_backup ? `Last backup ${fmtDateTime(s.health.last_backup)} (each backup is checked and read back before it is kept)` : "No backup yet")}</div>
        {s.health.backup_status?.last_error && <div data-backup-error>{ok(false, `A backup failed on ${fmtDateTime(s.health.backup_status.last_error_at || "")}: ${s.health.backup_status.last_error}`)}</div>}
      </div>
      <div className="h-6" />
      <SectionHead title="Verifications removed automatically" />
      <VerificationLog total={s.health.verifications_removed || 0} />
      <div className="h-6" />
      <SectionHead title="Server log" />
      <pre className="border border-line bg-paper p-3 mono whitespace-pre-wrap max-h-[260px] overflow-auto">{s.server_log || "Empty"}</pre>
      <p className="mono text-muted mt-1 break-all">{s.log_dir}</p>
      <div className="h-6" />
      <SectionHead title="Stop" />
      <button className="btn-danger" onClick={async () => { if (await confirm({ title: "Quit Research Workspace?", body: "The local server stops. Your data is saved. Start it again with the launcher.", confirm: "Quit", danger: true })) api.post("/shutdown").then(() => setStopped(true)).catch(fail); }}>Quit Research Workspace</button>
    </>
  );
}

/** Every tick ("verified", "checked") that the application removed by itself because the checked text, evidence,
 * source or page changed. Nothing is unverified silently: it is listed here with the reason. */
function VerificationLog({ total }: { total: number }) {
  const [lim, setLim] = useState(20);
  const { data } = useLoad<{ total: number; items: { id: number; ts: string; kind: string; label: string; href: string; reason: string }[] }>(() => api.get("/integrity/log", { limit: lim }), [lim, total]);
  const KIND: Record<string, string> = { note: "Note or finding", annotation: "Quotation, page number", answer: "Precedent answer", cell: "Literature review cell", reading_item: "Reading list entry", edge: "Knowledge graph", precedent: "Precedent coordinates", revision: "Suggested revision" };
  return (
    <div data-verification-log>
      <p className="text-muted text-[12.5px] mb-2">A tick that says “I checked this” is removed when the checked text, its evidence, its source or its page number changes afterwards. Each removal is listed here with its reason, newest first. Check the item again and tick it.</p>
      {data && data.total === 0 && <p className="text-muted">Nothing was unverified so far.</p>}
      {data?.items.map((x) => (
        <div key={x.id} className="grid grid-cols-[130px_150px_1fr] gap-x-3 py-1 border-b border-line text-[12.5px]">
          <span className="mono text-muted">{fmtDateTime(x.ts)}</span>
          <span className="label pt-0.5">{KIND[x.kind] || x.kind}</span>
          <span>{x.href ? <a className="hover:text-accent underline-offset-2 hover:underline" href={"#/" + x.href}>{x.label || "Open"}</a> : x.label}<span className="text-muted"> · {x.reason}</span></span>
        </div>
      ))}
      {data && data.total > data.items.length && <p className="text-muted text-[12px] mt-1">The newest {data.items.length} of {data.total}. <button className="underline" onClick={() => setLim(lim + 100)}>Show more</button></p>}
    </div>
  );
}
