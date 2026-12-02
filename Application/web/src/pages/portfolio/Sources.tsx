// Portfolio Studio, Sources: the master project folder (scan, suggested matches, confirmation), projects without a
// folder, and the review of the sources already linked (individual PDF, Illustrator, sections of old portfolios).
import { useEffect, useState } from "react";
import { api } from "../../api";
import { href, useApp } from "../../store";
import { PageHeader, SectionHead } from "../../ui";

interface ScanFile { path: string; filename: string; ext: string; size: number; placeholder: boolean; pages?: number; legacy?: boolean; linked?: boolean }
interface ScanFolder { folder: string; label: string; files: ScanFile[]; candidates: { atlas_id: string; name: string; score: number }[]; linked_to: string | null }
interface Scan { master: string | null; folders: ScanFolder[]; unmatched_folders: string[]; unmatched_projects: { atlas_id: string; name: string }[] }

export default function Sources() {
  const { fail, toast, confirm: ask } = useApp();
  const [scan, setScan] = useState<Scan | null>(null);
  const [folder, setFolder] = useState("");
  const [busy, setBusy] = useState(false);
  const [audit, setAudit] = useState<any>(null);
  const [projects, setProjects] = useState<{ atlas_id: string; name: string; id: number }[]>([]);
  const [tab, setTab] = useState<"folders" | "audit" | "prepared" | "visual">("folders");
  const load = () => { api.get<Scan>("/pf/sources/scan").then((r) => { setScan(r); if (r.master && !folder) setFolder(r.master); }).catch(fail); };
  const loadAudit = () => api.get<any>("/pf/sources/audit").then(setAudit).catch(fail);
  useEffect(() => { load(); loadAudit(); api.get<any>("/pf/projects", { sort: "id" }).then((r) => setProjects(r.items)).catch(fail); }, []);
  const choose = () => api.post<{ path: string | null }>("/pf/folders/choose").then((r) => r.path && setFolder(r.path)).catch(fail);
  const link = () => { setBusy(true); api.post<Scan>("/pf/sources/master", { folder }).then((r) => { setScan(r); toast(`Scanned: ${r.folders.length} folders with source files`, "info"); }).catch(fail).finally(() => setBusy(false)); };
  const confirm = (f: string, aid: string) => api.post<any>("/pf/sources/confirm", { folder: f, atlas_id: aid }).then((r) => {
    toast(`${aid}: linked ${r.linked.length} file(s)${r.skipped.length ? `; not linked: ${r.skipped.map((s: any) => s.file + " (" + s.why + ")").join("; ")}` : ""}`, r.skipped.length ? "warn" : "info");
    load(); loadAudit();
  }).catch(fail);
  const reject = (f: string, aid: string) => api.post("/pf/sources/reject", { folder: f, atlas_id: aid }).then(load).catch(fail);
  const pending = (scan?.folders || []).filter((f) => !f.linked_to && f.candidates.length);
  const linked = (scan?.folders || []).filter((f) => f.linked_to);
  const unmatched = (scan?.folders || []).filter((f) => !f.linked_to && !f.candidates.length);
  const fileLine = (x: ScanFile) => (
    <div key={x.path} className="flex gap-2 text-[11.5px] text-muted">
      <span className="font-mono w-8 uppercase">{x.ext}</span><span className="flex-1 truncate" title={x.path}>{x.filename}</span>
      {x.pages != null && <span>{x.pages} p.</span>}
      {x.legacy && <span className="text-accent2">complete portfolio: legacy, not linked</span>}
      {x.placeholder && <span className="text-accent2">not downloaded</span>}
      {x.linked && <span>linked</span>}
    </div>
  );
  return (
    <div className="flex-1 overflow-auto">
      <PageHeader kicker="Portfolio Studio" title="Project sources" sub="Your project folders, matched to the 63 projects. Nothing is linked until you confirm it; original files are only read." />
      <div className="px-6 py-3 border-b border-line flex flex-wrap items-center gap-2">
        <span className="label">Master project folder</span>
        <input className="input !w-[520px]" value={folder} onChange={(e) => setFolder(e.target.value)} placeholder="/path/to/your project folders" aria-label="Master project folder" />
        <button className="btn" onClick={choose}>Choose…</button>
        <button className="btn-primary" disabled={!folder || busy} onClick={link}>{busy ? "Scanning…" : scan?.master ? "Scan again" : "Link Master Project Folder"}</button>
        <span className="flex-1" />
        <div className="flex border border-line rounded overflow-hidden">
          <button className={"px-2 h-7 text-[12px] " + (tab === "folders" ? "bg-wash" : "")} onClick={() => setTab("folders")}>Folders and matches</button>
          <button className={"px-2 h-7 text-[12px] " + (tab === "audit" ? "bg-wash" : "")} onClick={() => setTab("audit")}>Review linked sources</button>
          <button className={"px-2 h-7 text-[12px] " + (tab === "prepared" ? "bg-wash" : "")} onClick={() => setTab("prepared")}>Clean PDFs and review</button>
          <button className={"px-2 h-7 text-[12px] " + (tab === "visual" ? "bg-wash" : "")} onClick={() => setTab("visual")}>Visual audit</button>
        </div>
      </div>
      {tab === "folders" && scan && (
        <div className="px-6 py-4 grid grid-cols-[1fr_320px] gap-8">
          <div>
            {!scan.master && <p className="text-muted">Link the folder that holds one directory per project (Illustrator files, PDFs). It is scanned, and each directory is matched to a project by its ID (P01) or name. You confirm or reject every match.</p>}
            {scan.master && <>
              <SectionHead title={`Suggested matches to confirm (${pending.length})`} right={pending.length > 1 ? <button className="btn" onClick={async () => {
                const list = pending.map((f) => `${f.label} → ${f.candidates[0].atlas_id} ${f.candidates[0].name}`).join("\n");
                if (!(await ask({ title: `Confirm all ${pending.length} suggested matches?`, body: list, confirm: "Confirm all" }))) return;
                for (const f of pending) await api.post<any>("/pf/sources/confirm", { folder: f.folder, atlas_id: f.candidates[0].atlas_id }).catch(fail);
                toast(`${pending.length} folders linked`, "info"); load(); loadAudit(); }}>Confirm all {pending.length}</button> : undefined} />
              {pending.length === 0 && <p className="text-muted mb-4">None waiting.</p>}
              {pending.map((f) => (
                <div key={f.folder} className="border border-line mb-2 p-2">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-medium">{f.label}</span>
                    <span className="flex-1" />
                    {f.candidates.slice(0, 3).map((c, i) => (
                      <span key={c.atlas_id} className="flex items-center gap-1">
                        <button className={i === 0 ? "btn-primary" : "btn"} onClick={() => confirm(f.folder, c.atlas_id)} title={`Match score ${Math.round(c.score * 100)} %`}>
                          {c.atlas_id} {c.name.slice(0, 28)}</button>
                        {i === 0 && <button className="btn-ghost" title="Not this project" onClick={() => reject(f.folder, c.atlas_id)}>Reject</button>}
                      </span>))}
                    <ProjectPick projects={projects} onPick={(aid) => confirm(f.folder, aid)} />
                  </div>
                  <div className="mt-1">{f.files.slice(0, 6).map(fileLine)}{f.files.length > 6 && <div className="text-muted text-[11px]">{f.files.length - 6} more</div>}</div>
                </div>))}
              <SectionHead title={`Folders without a match (${unmatched.length})`} />
              {unmatched.length === 0 && <p className="text-muted mb-4">None.</p>}
              {unmatched.map((f) => (
                <div key={f.folder} className="border border-line mb-2 p-2">
                  <div className="flex items-center gap-2"><span className="font-medium flex-1">{f.label}</span><ProjectPick projects={projects} onPick={(aid) => confirm(f.folder, aid)} /></div>
                  <div className="mt-1">{f.files.slice(0, 4).map(fileLine)}</div>
                </div>))}
              <SectionHead title={`Linked folders (${linked.length})`} />
              {linked.map((f) => (
                <div key={f.folder} className="border-b border-line py-1.5">
                  <div className="flex items-center gap-2"><span className="font-mono text-muted w-10">{f.linked_to}</span><span className="flex-1">{f.label}</span>
                    {f.files.some((x) => !x.linked && !x.legacy && !x.placeholder && x.ext !== "indd") && <button className="btn" onClick={() => confirm(f.folder, f.linked_to!)}>Link new files</button>}
                    <button className="btn-ghost" onClick={() => api.post("/pf/sources/unlink", { atlas_id: f.linked_to }).then(load).catch(fail)}>Forget folder</button></div>
                  <div className="pl-12">{f.files.slice(0, 5).map(fileLine)}</div>
                </div>))}
            </>}
          </div>
          <div>
            <SectionHead title={`Projects without a folder (${scan.unmatched_projects.length})`} />
            <p className="text-muted text-[11.5px] mb-2">Choose a folder for one project on its page (Sources, Link project folder).</p>
            <div className="max-h-[70vh] overflow-auto">
              {scan.unmatched_projects.map((p) => {
                const pr = projects.find((x) => x.atlas_id === p.atlas_id);
                return <a key={p.atlas_id} href={pr ? href("portfolio/library/" + pr.id) : undefined} className="flex gap-2 py-1 border-b border-line hover:bg-wash text-[12px]">
                  <span className="font-mono text-muted w-9">{p.atlas_id}</span><span className="truncate">{p.name}</span></a>;
              })}
            </div>
          </div>
        </div>
      )}
      {tab === "prepared" && <Prepared />}
      {tab === "visual" && <VisualAudit />}
      {tab === "audit" && audit && (
        <div className="px-6 py-4">
          <p className="text-muted mb-3">Every linked file and version, by source. Sections of an old portfolio keep working; when a project has an individual PDF, its portfolios can switch to it here (the old version is kept and the switch can be undone in each portfolio).</p>
          <table className="w-full text-[12px]">
            <thead><tr className="text-left border-b border-line">{["ID", "Project", "Version", "Source", "Used in", ""].map((h) => <th key={h} className="label px-2 py-1 font-normal">{h}</th>)}</tr></thead>
            <tbody>
              {audit.projects.flatMap((p: any) => p.versions.map((v: any, i: number) => {
                const better = p.versions.find((x: any) => x.kind === "individual" || x.kind === "generated");
                return (
                  <tr key={v.id} className="border-b border-line">
                    <td className="px-2 py-1 font-mono text-muted">{i === 0 ? p.atlas_id : ""}</td>
                    <td className="px-2 py-1">{i === 0 ? p.name : ""}</td>
                    <td className="px-2 py-1">{v.name}</td>
                    <td className={"px-2 py-1 " + (v.kind.startsWith("legacy") ? "text-accent2" : "")}>{v.kind_label}</td>
                    <td className="px-2 py-1 font-mono">{v.used_in}</td>
                    <td className="px-2 py-1">{v.kind.startsWith("legacy") && better && v.used_in > 0 &&
                      <button className="btn" onClick={() => api.post<any>(`/pf/versions/${v.id}/replace`, { to_version_id: better.id }).then((r) => { toast(`${r.portfolios.length} portfolio(s) now use "${better.name}"`, "info"); loadAudit(); }).catch(fail)}>Use “{better.name}” instead</button>}</td>
                  </tr>);
              }))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function ProjectPick({ projects, onPick }: { projects: { atlas_id: string; name: string }[]; onPick: (aid: string) => void }) {
  return (
    <select className="input !w-48 !h-7" value="" onChange={(e) => e.target.value && onPick(e.target.value)} aria-label="Choose the project">
      <option value="">Another project…</option>{projects.map((p) => <option key={p.atlas_id} value={p.atlas_id}>{p.atlas_id} {p.name}</option>)}
    </select>
  );
}

/** Clean individual PDFs made from Illustrator: previews first, every job with its checkpoints, and the actions
 * for what waits for review (approve, reject, generate again, locate a missing image, use another Illustrator file). */
function Prepared() {
  const { fail, toast, confirm } = useApp();
  const [data, setData] = useState<{ items: any[]; steps: string[] } | null>(null);
  const [filter, setFilter] = useState<"review" | "linked" | "failed" | "rejected" | "all">("review");
  const [key, setKey] = useState<string | null>(null);
  const [page, setPage] = useState(0);
  const [mode, setMode] = useState<"pair" | "diff">("pair");
  const [zoom, setZoom] = useState(1);
  const [busy, setBusy] = useState(false);
  const [alts, setAlts] = useState<any[]>([]);
  const [alt, setAlt] = useState<{ source: string; artboards: string }>({ source: "", artboards: "" });
  const [bust, setBust] = useState(0);
  const load = () => api.get<any>("/pf/prepare/jobs").then(setData).catch(fail);
  useEffect(() => { load(); }, []);
  const items = (data?.items || []).filter((j) => filter === "all" || j.state === filter);
  const job = (data?.items || []).find((j) => j.key === key) || items[0];
  useEffect(() => { setPage(0); if (job) api.get<any>(`/pf/prepare/alternatives/${job.atlas_id}`).then((r) => setAlts(r.items)).catch(() => setAlts([])); }, [job?.key]);
  useEffect(() => {
    const on = (e: KeyboardEvent) => { if (!job || (e.target as HTMLElement)?.tagName === "INPUT") return;
      if (e.key === "ArrowRight") setPage((p) => Math.min(job.boards.length - 1, p + 1));
      if (e.key === "ArrowLeft") setPage((p) => Math.max(0, p - 1)); };
    window.addEventListener("keydown", on); return () => window.removeEventListener("keydown", on);
  }, [job?.key]);
  if (!data) return null;
  const dpi = Math.round(50 * zoom);
  const url = (side: string) => job ? `/api/pf/prepare/jobs/${encodeURIComponent(job.key)}/page?k=${page}&side=${side}&dpi=${dpi}&b=${bust}` : "";
  const act = async (what: string, body: any = {}) => {
    if (!job) return;
    if (what === "approve" && !(await confirm({ title: "Approve this PDF despite the problems listed?", body: job.problems.join("\n"), confirm: "Approve and link" }))) return;
    setBusy(true);
    api.post<any>(`/pf/prepare/jobs/${encodeURIComponent(job.key)}/${what}`, body)
      .then((r) => { const j = r.job || r; toast(what === "approve" ? `Linked as ${j.version_name}` : what === "reject" ? "Rejected" : r.linked ? `Passed and linked: ${j.version_name}` : "Generated again; still needs review", "info"); setBust((b) => b + 1); load(); })
      .catch(fail).finally(() => setBusy(false));
  };
  const locate = async (name: string) => {
    const r = await api.post<{ path: string | null }>("/pf/files/choose").catch(fail);
    if (!r || !r.path || !job) return;
    await api.post("/pf/prepare/assets", { source: job.source, name, path: r.path }).catch(fail);
    toast(`${name}: will use ${r.path.split("/").pop()}; generate again to check it`, "info");
  };
  const count = (st: string) => (data.items || []).filter((j) => st === "all" || j.state === st).length;
  return (
    <div className="flex h-[calc(100vh-170px)]">
      <aside className="w-[300px] shrink-0 border-r border-line overflow-auto">
        <div className="flex flex-wrap gap-1 p-2 border-b border-line">
          {(["review", "linked", "failed", "rejected", "all"] as const).map((f) => (
            <button key={f} className={"px-2 h-6 text-[11.5px] border border-line rounded " + (filter === f ? "bg-wash border-ink" : "")} onClick={() => { setFilter(f); setKey(null); }}>
              {f === "review" ? "To review" : f[0].toUpperCase() + f.slice(1)} {count(f)}</button>))}
        </div>
        {items.length === 0 && <p className="text-muted p-3 text-[12px]">Nothing here.</p>}
        {items.map((j) => (
          <button key={j.key} onClick={() => setKey(j.key)} className={"block w-full text-left px-3 py-2 border-b border-line hover:bg-wash " + (job?.key === j.key ? "bg-wash" : "")}>
            <div className="text-[12px]"><span className="font-mono text-muted mr-1">{j.atlas_id}</span>{j.project}</div>
            <div className="text-[11px] text-muted truncate" title={j.source}>{j.filename} · artboards {j.boards.join(",")}</div>
            <div className={"text-[11px] " + (j.state === "linked" ? "" : "text-accent2")}>{j.state === "linked" ? `✓ ${j.version_name || "linked"}` : `${j.state}: ${j.problems.length} problem${j.problems.length === 1 ? "" : "s"}`}{j.outdated ? " · source changed" : ""}</div>
          </button>))}
        {job && <div className="p-3 border-t border-line text-[12px] space-y-3">
          <div>
            <div className="label mb-1">Checkpoints</div>
            {data.steps.map((st) => <div key={st} className="flex gap-1.5"><span className="w-3">{job.steps[st] ? "✓" : "·"}</span><span className={job.steps[st] ? "" : "text-muted"}>{st.replace(/_/g, " ")}</span>{typeof job.steps[st] === "string" && <span className="text-muted">({job.steps[st]})</span>}</div>)}
          </div>
          {job.state === "review" && <div className="flex flex-col gap-1.5">
            <button className="btn-primary" disabled={busy} onClick={() => act("approve")}>Approve and link</button>
            <button className="btn" disabled={busy} onClick={() => act("reject")}>Reject</button>
          </div>}
          {job.state !== "linked" && <button className="btn w-full" disabled={busy} onClick={() => act("regenerate")}>{busy ? "Working in Illustrator…" : "Generate again"}</button>}
          {(job.missing || []).length > 0 && <div>
            <div className="label mb-1">Missing linked images</div>
            {job.missing.map((n: string) => <div key={n} className="flex items-center gap-1 py-0.5"><span className="flex-1 truncate" title={n}>{n}</span><button className="btn-ghost" onClick={() => locate(n)}>Locate…</button></div>)}
          </div>}
          <details>
            <summary className="label cursor-pointer">Use another Illustrator file</summary>
            <select className="input mt-1" value={alt.source} onChange={(e) => setAlt({ ...alt, source: e.target.value })} aria-label="Illustrator file">
              <option value="">Choose…</option>{alts.map((a) => <option key={a.path} value={a.path}>{a.folder} / {a.filename} ({a.modified.slice(0, 10)})</option>)}
            </select>
            <input className="input mt-1" placeholder="Artboards, e.g. 1,2,3 (empty: all)" value={alt.artboards} onChange={(e) => setAlt({ ...alt, artboards: e.target.value })} />
            <button className="btn mt-1 w-full" disabled={!alt.source || busy} onClick={() => act("regenerate", { source: alt.source, artboards: alt.artboards.split(/[ ,]+/).filter(Boolean).map(Number) })}>Generate from this file</button>
          </details>
        </div>}
      </aside>
      <main className="flex-1 overflow-hidden flex flex-col">
        {!job && <p className="text-muted p-6">Choose a job on the left.</p>}
        {job && <>
          <div className="flex items-center gap-2 px-4 py-2 border-b border-line text-[12px] whitespace-nowrap">
            <span className="font-medium truncate">{job.atlas_id} {job.project}</span>
            <span className="text-muted truncate min-w-0" title={job.source}>{job.filename} (changed {job.modified.slice(0, 10)})</span>
            <span className="flex-1" />
            <button className="btn-ghost" disabled={page === 0} onClick={() => setPage(page - 1)}>‹</button>
            <span>page {page + 1} of {job.boards.length} · artboard {job.boards[page]}</span>
            <button className="btn-ghost" disabled={page >= job.boards.length - 1} onClick={() => setPage(page + 1)}>›</button>
            <div className="flex border border-line rounded overflow-hidden ml-2">
              <button className={"px-2 h-6 " + (mode === "pair" ? "bg-wash" : "")} onClick={() => setMode("pair")}>Side by side</button>
              <button className={"px-2 h-6 " + (mode === "diff" ? "bg-wash" : "")} onClick={() => setMode("diff")}>Differences</button>
            </div>
            <button className="btn-ghost" onClick={() => setZoom(Math.max(0.5, zoom / 1.5))}>−</button>
            <span className="w-10 text-center">{Math.round(zoom * 100)}%</span>
            <button className="btn-ghost" onClick={() => setZoom(Math.min(4, zoom * 1.5))}>+</button>
          </div>
          {job.problems.length > 0 && <div className="px-4 py-1.5 border-b border-line text-[12px] text-accent2 max-h-28 overflow-auto">{job.problems.map((p: string, i: number) => <div key={i}>• {p}</div>)}</div>}
          <div className="flex-1 overflow-auto bg-wash p-3">
            {mode === "pair" ? (
              <div className="flex gap-3" style={{ width: zoom > 1 ? `${zoom * 100}%` : "100%" }}>
                <figure className="flex-1 min-w-0"><figcaption className="text-[11px] text-muted mb-1">Saved in the Illustrator file</figcaption><img src={url("saved")} alt="Saved copy" className="w-full bg-white shadow" /></figure>
                <figure className="flex-1 min-w-0"><figcaption className="text-[11px] text-muted mb-1">New clean PDF</figcaption><img src={url("new")} alt="Clean PDF" className="w-full bg-white shadow" /></figure>
              </div>) : (
              <figure style={{ width: `${Math.max(1, zoom) * 100}%` }}><figcaption className="text-[11px] text-muted mb-1">New clean PDF; red: pixels that differ from the saved copy (the removed footer is expected)</figcaption><img src={url("diff")} alt="Differences" className="w-full bg-white shadow" /></figure>)}
            {(job.assets || []).length > 0 && <table className="mt-3 text-[11.5px] bg-paper">
              <thead><tr className="text-left">{["Artboard", "Recovered image", "Differs in its frame", "Verified"].map((h) => <th key={h} className="label px-2 py-1 font-normal">{h}</th>)}</tr></thead>
              <tbody>{job.assets.map((a: any, i: number) => <tr key={i} className="border-t border-line"><td className="px-2">{a.artboard}</td><td className="px-2" title={a.path}>{a.name}{a.generic ? " (generic name)" : ""}</td><td className="px-2">{a.differ_pct} %</td><td className={"px-2 " + (a.verified ? "" : "text-accent2")}>{a.verified ? "yes" : "no"}</td></tr>)}</tbody>
            </table>}
            {(job.fonts || []).length > 0 && <div className="mt-2 text-[11.5px]">{job.fonts.map((f: string, i: number) => <div key={i} className={/^(artboard|fonts not installed)/.test(f) ? "text-accent2" : "text-muted"}>{f}</div>)}</div>}
          </div>
        </>}
      </main>
    </div>
  );
}

const VSTATUS: Record<string, string> = { verified: "Visually verified", render: "Export or rendering issue", mismatch: "Source mismatch",
  missing_assets: "Missing assets", no_source: "Matching source not found", review: "Manual review required", pending: "Verification pending",
  no_reference: "Not in any portfolio" };

/** Visual audit: each presentation version found in your portfolio PDFs, the portfolio page beside the clean PDF
 * made from the matching Illustrator artboards, with its status. Portfolio pages are the reference. */
function VisualAudit() {
  const { fail, toast } = useApp();
  const [sum, setSum] = useState<any>(null);
  const [aid, setAid] = useState<string | null>(null);
  const [proj, setProj] = useState<any>(null);
  const [vi, setVi] = useState(0);
  const [pg, setPg] = useState(0);
  const [zoom, setZoom] = useState(1);
  const [filter, setFilter] = useState("all");
  const [busy, setBusy] = useState(false);
  const load = () => api.get<any>("/pf/audit/summary").then(setSum).catch(fail);
  useEffect(() => { load(); }, []);
  useEffect(() => { if (aid) api.get<any>(`/pf/audit/projects/${aid}`).then((p) => { setProj(p); setVi(0); setPg(0); }).catch(fail); }, [aid]);
  if (!sum) return null;
  const ids = Object.keys(sum.projects).sort((a, b) => +a.slice(1) - +b.slice(1)).filter((k) => filter === "all" || sum.projects[k].status === filter);
  const v = proj?.versions?.[vi];
  const row = v?.compare?.[pg];
  const refUrl = row?.ref ? `/api/pf/audit/page?path=${encodeURIComponent(row.ref.path)}&page=${row.ref.page}&dpi=${Math.round(55 * zoom)}` : "";
  const cleanUrl = v?.job ? `/api/pf/prepare/jobs/${encodeURIComponent(v.job)}/page?k=${pg}&side=new&dpi=${Math.round(55 * zoom)}` : "";
  const again = () => { setBusy(true); api.post("/pf/audit/run", { process: true, only: [aid] }).then(() => { toast("Audited again", "info"); load(); api.get<any>(`/pf/audit/projects/${aid}`).then(setProj); }).catch(fail).finally(() => setBusy(false)); };
  return (
    <div className="flex h-[calc(100vh-170px)]">
      <aside className="w-[280px] shrink-0 border-r border-line overflow-auto">
        <div className="p-2 border-b border-line text-[11.5px]">
          <div className="text-muted mb-1">{sum.at ? `Audited ${sum.at.slice(0, 16).replace("T", " ")} against ${sum.portfolios.length} portfolio PDFs` : "Not audited yet"}</div>
          <select className="input !h-7" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Status">
            <option value="all">All projects ({Object.keys(sum.projects).length})</option>
            {Object.entries(sum.counts).map(([k, n]) => <option key={k} value={k}>{VSTATUS[k] || k} ({n as number})</option>)}
          </select>
        </div>
        {ids.map((k) => { const p = sum.projects[k]; return (
          <button key={k} onClick={() => setAid(k)} className={"block w-full text-left px-3 py-1.5 border-b border-line hover:bg-wash " + (aid === k ? "bg-wash" : "")}>
            <div className="text-[12px] truncate"><span className="font-mono text-muted mr-1">{k}</span>{p.name}</div>
            <div className={"text-[11px] " + (p.status === "verified" ? "" : "text-accent2")}>{VSTATUS[p.status] || p.status} · {p.versions.length} version{p.versions.length === 1 ? "" : "s"}</div>
          </button>); })}
      </aside>
      <main className="flex-1 overflow-hidden flex flex-col">
        {!proj && <p className="text-muted p-6">Choose a project. The left page is from your existing portfolio (the reference); the right page is the clean PDF made from the matching Illustrator artboards.</p>}
        {proj && <>
          <div className="flex items-center gap-2 px-4 py-2 border-b border-line text-[12px] whitespace-nowrap overflow-x-auto">
            <span className="font-medium">{aid} {proj.name}</span>
            {proj.versions.map((x: any, i: number) => <button key={i} className={"px-2 h-6 border border-line rounded " + (vi === i ? "bg-wash border-ink" : "")} onClick={() => { setVi(i); setPg(0); }}>
              Version {x.index} · {x.pages_n} p. · <span className={x.status === "verified" ? "" : "text-accent2"}>{VSTATUS[x.status] || x.status}</span></button>)}
            <span className="flex-1" />
            <button className="btn-ghost" disabled={!v || pg === 0} onClick={() => setPg(pg - 1)}>‹</button>
            <span>{v ? `page ${pg + 1} of ${v.pages_n}` : ""}</span>
            <button className="btn-ghost" disabled={!v || pg >= v.pages_n - 1} onClick={() => setPg(pg + 1)}>›</button>
            <button className="btn-ghost" onClick={() => setZoom(Math.max(0.5, zoom / 1.5))}>−</button><span>{Math.round(zoom * 100)}%</span>
            <button className="btn-ghost" onClick={() => setZoom(Math.min(4, zoom * 1.5))}>+</button>
            <button className="btn" disabled={busy} onClick={again}>{busy ? "Working…" : "Audit again"}</button>
          </div>
          {v && <div className="px-4 py-1.5 border-b border-line text-[11.5px] text-muted">
            {v.seen_in.length ? <>In portfolios: {v.seen_in.slice(0, 6).map((s: any) => `${s.portfolio} (${s.date.slice(0, 7)})`).join("; ")}{v.seen_in.length > 6 ? ` and ${v.seen_in.length - 6} more` : ""}</> : "Not in any portfolio"}
            {v.source_file && <> · Source: {v.source_file.split("/").slice(-2).join(" / ")}, artboards {v.artboards.join(", ")}</>}
            {v.note && <div className={v.status === "verified" ? "" : "text-accent2"}>{v.note}</div>}
            {row && (row.ref ? <div>This page (artboard {row.artboard}): layout {row.layout} % different, colour {row.colour} % from {row.ref.portfolio} p. {row.ref.page} (verified when layout ≤ 1 % and colour ≤ 12 %; the old footer strip is not compared)</div>
              : <div>Artboard {row.artboard} does not appear in any portfolio: checked against the copy saved in the Illustrator file only.</div>)}
          </div>}
          <div className="flex-1 overflow-auto bg-wash p-3">
            {v && <div className="flex gap-3" style={{ width: zoom > 1 ? `${zoom * 100}%` : "100%" }}>
              <figure className="flex-1 min-w-0"><figcaption className="text-[11px] text-muted mb-1">Existing portfolio{row?.ref ? `: ${row.ref.portfolio} (${row.ref.date}), page ${row.ref.page}` : ""}</figcaption>{refUrl ? <img src={refUrl} alt="Portfolio page" className="w-full bg-white shadow" /> : <div className="text-muted p-6 bg-paper">Not in any portfolio</div>}</figure>
              <figure className="flex-1 min-w-0"><figcaption className="text-[11px] text-muted mb-1">Clean PDF from Illustrator</figcaption>{cleanUrl ? <img src={cleanUrl} alt="Clean PDF" className="w-full bg-white shadow" /> : <div className="text-muted p-6 bg-paper">No clean PDF for this version{v.note ? `: ${v.note}` : ""}</div>}</figure>
            </div>}
          </div>
        </>}
      </main>
    </div>
  );
}
