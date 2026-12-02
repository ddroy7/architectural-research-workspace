// Portfolio Studio, one project: its presentations in the Portfolio Library. For each one the
// canonical PDF, its Illustrator source and project folder, version, hash, date, pages, approval and a thumbnail;
// buttons to open them, refresh, replace and add another version. The app never keeps a second permanent copy.
import { useEffect, useState } from "react";
import { api } from "../../api";
import { useApp } from "../../store";
import { bytes, fileUrl, PageImg, type PfProject } from "./pf";

type Pres = {
  version_id: number; version: string; file_id: number | null; pdf: string | null; in_library: boolean; pending_folder: boolean;
  source_ai: string | null; source_ai_exists: boolean; project_folder: string | null; sha256: string | null; modified: number | null;
  pages: number | null; size: number | null; state: string; available: number | null; online_only: boolean; approval: string;
  recommended: boolean; thumbnail: { file_id: number; page: number } | null; portfolios: { id: number; name: string }[]; snapshot: boolean;
};
type Lib = {
  atlas_id: string; name: string; library_folder: string | null; library_folder_exists: boolean; presentations: Pres[];
  new_files: { path: string; filename: string; online_only: boolean }[];
  library: { root: string; exists: boolean; volume: boolean; online_only: number; advice: string } | null;
};

const APPROVAL: Record<string, string> = { approved: "Approved", pending: "Pending review", original: "Your own file" };
const when = (t: number | null) => (t ? new Date(t * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "");

export function LibraryPanel({ p, setP }: { p: PfProject; setP: (p: PfProject) => void }) {
  const { fail, confirm, toast } = useApp();
  const [d, setD] = useState<Lib | null>(null);
  const [busy, setBusy] = useState(false);
  const load = () => api.get<Lib>(`/pf/library/projects/${p.atlas_id}`).then(setD).catch(fail);
  useEffect(() => { load(); }, [p.id]);
  if (!d) return <div className="text-muted">Loading…</div>;
  const reloadProject = async () => { setP(await api.get<PfProject>(`/pf/projects/${p.id}`)); await load(); };
  const open = (what: string, version_id?: number) => api.post(`/pf/library/projects/${p.atlas_id}/open`, { what, version_id }).catch(fail);
  const choose = () => api.post<{ path: string | null }>("/pf/files/choose").then((r) => r.path).catch((e) => { fail(e); return null; });
  const refresh = async () => { setBusy(true); try { setD(await api.post<Lib>(`/pf/library/projects/${p.atlas_id}/refresh`)); setP(await api.get<PfProject>(`/pf/projects/${p.id}`)); toast("Project looked at again"); } catch (e) { fail(e as Error); } finally { setBusy(false); } };
  const add = async (path?: string | null) => {
    path = path ?? (await choose());
    if (!path) return;
    await api.post<PfProject>(`/pf/library/projects/${p.atlas_id}/add`, { path }).then(setP).catch(fail);
    await load();
  };
  const replace = async (x: Pres) => {
    const path = await choose();
    if (!path) return;
    const w = await api.post<{ needs_confirm: boolean; portfolios: { name: string }[]; snapshot: boolean; warning: string | null }>(`/pf/library/versions/${x.version_id}/replace`, { path }).catch(fail);
    if (!w) return;
    let snapshot = false;
    if (w.warning) snapshot = await confirm({ title: "Keep the old PDF as a snapshot?", body: `${w.warning} Used in: ${w.portfolios.map((q) => q.name).join(", ")}. Cancel to replace without a snapshot.`, confirm: "Keep a snapshot" });
    if (!(await confirm({ title: `Replace “${x.version}”?`, body: "The presentation will use the PDF you chose. If it is outside the Portfolio Library, one copy goes into the project's library folder." + (snapshot ? " The old PDF is kept as a snapshot." : ""), confirm: "Replace" }))) return;
    await api.post<PfProject>(`/pf/library/versions/${x.version_id}/replace`, { path, confirm: true, snapshot }).then(setP).catch(fail);
    await load();
  };
  const approve = (x: Pres) => api.post<PfProject>(`/pf/library/versions/${x.version_id}/approve`).then(async (r) => { setP(r); await load(); toast("Approved"); }).catch(fail);
  const accept = (x: Pres) => api.post<PfProject>(`/pf/versions/${x.version_id}/accept`).then(async (r) => { setP(r); await load(); toast("The new content is approved"); }).catch(fail);
  const lib = d.library;

  return (
    <section>
      <div className="flex items-center gap-2 flex-wrap mb-2">
        <div className="label text-ink">Portfolio Library</div>
        <span className="text-[12px] text-muted truncate" title={d.library_folder || ""}>{d.library_folder || "Not set up"}</span>
        <span className="flex-1" />
        <button className="btn-ghost" onClick={() => open("library")} disabled={!lib?.exists}>Open library folder</button>
        <button className="btn-ghost" onClick={refresh} disabled={busy}>{busy ? "Looking…" : "Refresh project"}</button>
        <button className="btn" onClick={() => add()}>Add another version…</button>
      </div>
      {lib && !lib.exists && <div className="mb-3 border border-accent2 text-accent2 px-3 py-2 text-[13px]">The Portfolio Library is not available on this Mac now ({lib.volume ? "the folder is missing" : "the cloud folder or the drive is not connected"}). Nothing is treated as deleted; the presentations come back when it is available.</div>}
      {lib && lib.exists && lib.online_only > 0 && <div className="mb-3 border border-line px-3 py-2 text-[13px]">{lib.online_only} PDF(s) in the library are online only. {lib.advice}</div>}
      <div className="flex flex-col gap-3">
        {d.presentations.map((x) => (
          <div key={x.version_id} className="border border-line p-3 grid grid-cols-[120px_1fr] gap-3">
            <div>{x.thumbnail && x.available ? <PageImg url={fileUrl(x.thumbnail.file_id, undefined, x.sha256)} page={x.thumbnail.page} width={120} /> : <div className="w-[120px] h-[85px] bg-wash" />}</div>
            <div className="min-w-0 text-[12.5px]">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="font-medium text-ink">{x.version}</span>
                <span className={"chip" + (x.approval === "pending" ? " !border-accent2 text-accent2" : "")}>{APPROVAL[x.approval] || x.approval}</span>
                {x.recommended && <span className="chip">★ Recommended</span>}
                {x.state === "changed" && <span className="chip !border-accent2 text-accent2">Changed, waiting for approval</span>}
                {x.online_only && <span className="chip">Online only</span>}
                {x.available === 0 && <span className="chip !border-accent2 text-accent2">Not available now</span>}
              </div>
              <div className="grid grid-cols-[150px_1fr] gap-x-3 mt-1.5 text-muted">
                <span>Project ID</span><span className="text-ink">{d.atlas_id}</span>
                <span>Portfolio PDF</span><span className="truncate text-ink" title={x.pdf || ""}>{x.pdf ? (x.in_library ? "Library: " : "") + x.pdf.split("/").slice(-2).join("/") : "—"}</span>
                <span>Illustrator source</span><span className="truncate" title={x.source_ai || ""}>{x.source_ai ? x.source_ai.split("/").pop() : "—"}</span>
                <span>Original project folder</span><span className="truncate" title={x.project_folder || ""}>{x.project_folder ? x.project_folder.split("/").slice(-2).join("/") : "—"}</span>
                <span>File hash (SHA-256)</span><span className="font-mono truncate" title={x.sha256 || ""}>{x.sha256 ? x.sha256.slice(0, 16) + "…" : "—"}</span>
                <span>Modified</span><span>{when(x.modified)}</span>
                <span>Pages, size</span><span>{x.pages ?? "?"} page{x.pages === 1 ? "" : "s"}{x.size ? ", " + bytes(x.size) : ""}</span>
                {x.portfolios.length > 0 && <><span>Used in</span><span>{x.portfolios.map((q) => q.name).join(", ")}</span></>}
              </div>
              <div className="flex flex-wrap gap-1.5 mt-2">
                <button className="btn-ghost" disabled={!x.pdf} onClick={() => open("pdf", x.version_id)}>Open portfolio PDF</button>
                <button className="btn-ghost" disabled={!x.source_ai_exists} title={x.source_ai || "No Illustrator source recorded"} onClick={() => open("ai", x.version_id)}>Open Illustrator file</button>
                <button className="btn-ghost" disabled={!x.project_folder} onClick={() => open("folder", x.version_id)}>Open project folder</button>
                <button className="btn-ghost" onClick={() => replace(x)}>Replace presentation…</button>
                {x.state === "changed" && <button className="btn" onClick={() => accept(x)}>Approve the new content</button>}
                {x.approval === "pending" && x.state !== "changed" && <button className="btn" onClick={() => approve(x)}>Approve</button>}
                {!x.snapshot && x.file_id && x.state === "ok" && <button className="btn-ghost" title="Keep this exact content, so older portfolio versions can still be made after the PDF changes" onClick={() => api.post(`/pf/library/versions/${x.version_id}/snapshot`).then(() => { toast("Snapshot kept"); load(); }).catch(fail)}>Keep a snapshot</button>}
              </div>
            </div>
          </div>
        ))}
      </div>
      {d.new_files.length > 0 && (
        <div className="mt-4">
          <div className="label text-ink mb-1">New PDFs in the project's library folder</div>
          {d.new_files.map((f) => (
            <div key={f.path} className="flex items-center gap-2 py-1 border-b border-line text-[12.5px]">
              <span className="flex-1 truncate" title={f.path}>{f.filename}</span>
              {f.online_only && <span className="chip">Online only</span>}
              <button className="btn-ghost" onClick={() => add(f.path)}>Add as a version</button>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

// Settings, Portfolio Library: where it is, whether it is on this Mac, setting it up, trusted files, snapshots and
// the cleanup manifest (nothing is removed without your approval; files outside the app are only listed).
export function LibrarySettings() {
  const { fail, confirm, toast } = useApp();
  const [s, setS] = useState<any>(null);
  const [man, setMan] = useState<any>(null);
  const [plan, setPlan] = useState<any>(null);
  const [trusted, setTrusted] = useState("");
  const load = () => api.get<any>("/pf/library").then((r) => { setS(r); setTrusted((r.settings.trusted || []).join("\n")); }).catch(fail);
  useEffect(() => { load(); }, []);
  if (!s) return <div className="text-muted">Loading…</div>;
  const a = s.available;
  const mb = (n: number) => (n / 1024 / 1024).toFixed(n > 1e8 ? 0 : 1) + " MB";
  return (
    <div className="text-[12.5px]">
      <div className="pf-row grid grid-cols-[200px_1fr] gap-6 py-3"><div className="label pt-0.5">Library folder</div>
        <div><div className="break-all">{s.settings.root || "No library folder found"}</div>
          {a && <div className={"mt-1 " + (a.exists ? "text-muted" : "text-accent2")}>{a.exists ? `On this Mac${a.online_only ? `, ${a.online_only} PDF(s) online only` : ", every PDF downloaded"}.` : a.volume ? "Not created yet." : "The cloud folder or the drive is not available now. Nothing is treated as deleted."}</div>}
          <div className="text-muted mt-1">{a?.advice}</div>
          <div className="flex gap-2 mt-2">
            <button className="btn-ghost" onClick={() => api.post<any>("/pf/library/setup").then((r) => { toast(`${r.created.length} folders created`); load(); }).catch(fail)}>Create missing folders</button>
            <button className="btn-ghost" onClick={() => api.post<any>("/pf/library/migrate", { dry: true }).then(setPlan).catch(fail)}>Show what would move in</button>
            <button className="btn-ghost" onClick={() => api.post("/pf/library/check").then(() => toast("Library checked")).catch(fail)}>Check for changed PDFs</button>
          </div>
          {plan && <div className="mt-2 text-muted">{["projects", "pending_jobs", "covers", "templates", "pages"].map((k) => `${k.replace("_", " ")}: ${(plan[k] || []).filter((x: any) => x.result === "would copy").length}`).join(" · ")}</div>}
        </div></div>
      <div className="pf-row grid grid-cols-[200px_1fr] gap-6 py-3"><div className="label pt-0.5">Final portfolio exports</div>
        <div><div className="break-all">{s.exports?.folder || "The app's Exports folder"}</div>
          <div className={"mt-1 " + (s.exports?.note ? "text-accent2" : "text-muted")}>{s.exports?.note || (s.settings.exports ? "A folder you chose." : "Default: 05 — Portfolio Exports in the library. Each export is built inside the app and copied there when it is finished, checked by its fingerprint.")}</div>
          <div className="flex gap-2 mt-2">
            <button className="btn-ghost" onClick={() => api.post<any>("/folders/choose", { prompt: "Choose the folder for final portfolio exports" }).then((r) => r.path && api.patch("/pf/library", { exports: r.path }).then(() => { toast("Export folder saved"); load(); })).catch(fail)}>Choose another folder…</button>
            {s.settings.exports && <button className="btn-ghost" onClick={() => api.patch("/pf/library", { exports: "" }).then(load).catch(fail)}>Use 05 — Portfolio Exports</button>}
          </div></div></div>
      <div className="pf-row grid grid-cols-[200px_1fr] gap-6 py-3"><div className="label pt-0.5">Approve automatically</div>
        <div><textarea className="input w-full h-20 font-mono text-[11.5px]" value={trusted} onChange={(e) => setTrusted(e.target.value)} placeholder="One file name or folder per line, e.g. P01_Riverside_Library_V02_Clean.pdf or 01 — Projects/P01 Riverside Library/" />
          <div className="text-muted mt-1">A changed PDF with one of these names, or inside one of these folders, is approved without asking. Everything else waits for your approval.</div>
          <button className="btn-ghost mt-1" onClick={() => api.patch("/pf/library", { trusted: trusted.split("\n") }).then(() => { toast("Saved"); load(); }).catch(fail)}>Save</button></div></div>
      <div className="pf-row grid grid-cols-[200px_1fr] gap-6 py-3"><div className="label pt-0.5">Snapshots</div>
        <label className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={s.settings.snapshots === "used"} onChange={(e) => api.patch("/pf/library", { snapshots: e.target.checked ? "used" : "off" }).then(load).catch(fail)} />
          <span>Keep a snapshot of a library PDF when it is approved, so an older portfolio version can still be made after you save over the PDF. Off: one copy only (the library); you can keep a snapshot of a single presentation on its project page.</span></label></div>
      <div className="pf-row grid grid-cols-[200px_1fr] gap-6 py-3"><div className="label pt-0.5">Cleanup manifest</div>
        <div><button className="btn-ghost" onClick={() => api.get<any>("/pf/library/manifest").then(setMan).catch(fail)}>List files that are no longer needed</button>
          {man && <div className="mt-2">
            <div className="text-muted">Safe to remove after your approval: {mb(man.safe_total)}. Files outside the app (in your own folders) are only listed; the app never deletes them.</div>
            {Object.entries(man.groups).map(([g, v]: any) => <div key={g}>{g}: {v.n} files, {mb(v.size)} ({mb(v.safe_size)} removable)</div>)}
            <button className="btn mt-2" disabled={!man.safe_total} onClick={async () => {
              const paths = man.items.filter((i: any) => i.safe).map((i: any) => i.path);
              if (await confirm({ title: `Remove ${paths.length} files (${mb(man.safe_total)}) from the app's storage?`, body: "Only files inside Data/Portfolio Studio that the manifest marks as safe. Nothing in your own folders, nothing original.", confirm: "Remove", danger: true }))
                api.post<any>("/pf/library/cleanup", { paths, approved_by: "user" }).then((r) => { toast(`Removed ${r.removed.length} files`); api.get<any>("/pf/library/manifest").then(setMan); }).catch(fail);
            }}>Remove the safe files…</button>
          </div>}</div></div>
    </div>
  );
}
