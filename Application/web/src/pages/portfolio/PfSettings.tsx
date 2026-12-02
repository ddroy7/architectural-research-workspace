// Portfolio Studio settings, in categories: sources, storage, PDF generation, export defaults, appearance, backups.
import { useEffect, useState } from "react";
import { api } from "../../api";
import { href, useApp } from "../../store";
import { useFieldSave, UNSAVED_CLS } from "../../ui";
import { mb, PfHead, Sec } from "./pfui";
import { LibrarySettings } from "./Library";

const CATS: [string, string][] = [["sources", "Source locations"], ["library", "Portfolio Library"], ["storage", "Storage"], ["pdf", "PDF generation"], ["export", "Export defaults"],
  ["appearance", "Appearance"], ["backups", "Backups"]];

export default function PfSettings() {
  const { fail, confirm, toast } = useApp();
  const [s, setS] = useState<any>(null);
  const [cat, setCat] = useState("sources");
  const [st, setSt] = useState<any>(null);
  const [place, setPlace] = useState<any>(null);
  const [backups, setBackups] = useState<any[]>([]);
  const [folders, setFolders] = useState<any>(null);
  const loadStorage = () => api.get("/pf/storage").then(setSt).catch(fail);
  useEffect(() => {
    api.get("/pf/settings").then(setS).catch(fail);
    api.get("/pf/place").then(setPlace).catch(() => setPlace(null));
    api.get<any[]>("/pf/backups").then(setBackups).catch(fail);
    api.get("/pf/sources/summary").then(setFolders).catch(() => null);
  }, []);
  useEffect(() => { if (cat === "storage" && !st) loadStorage(); }, [cat]);
  const save = (b: Record<string, unknown>) => api.patch("/pf/settings", b).then(setS).catch(fail);
  const wb = useFieldSave(s?.workbook || "", (v) => save({ workbook: v.trim() }));
  if (!s) return <div className="p-8 text-muted">Loading…</div>;
  const row = (label: string, body: React.ReactNode, note?: React.ReactNode) => (
    <div className="pf-row grid grid-cols-[200px_1fr] gap-6 py-3"><div className="label pt-0.5">{label}</div><div>{body}{note && <div className="text-muted text-[11.5px] mt-1">{note}</div>}</div></div>);
  return (
    <div className="flex-1 flex flex-col min-h-0">
      <PfHead title="Settings" sub="Portfolio Studio only. Settings of the research application are under Settings in the main navigation." />
      <div className="flex-1 grid grid-cols-[200px_1fr] min-h-0">
        <nav className="border-r border-line py-3" aria-label="Setting categories">
          {CATS.map(([k, l]) => <button key={k} aria-current={cat === k ? "page" : undefined} className={"block w-full text-left px-8 py-1.5 text-[12.5px] " + (cat === k ? "text-ink font-medium" : "text-muted hover:text-ink")} onClick={() => setCat(k)}>{l}</button>)}
        </nav>
        <div className="overflow-auto px-8 py-4 max-w-[900px]">
          {cat === "sources" && <Sec title="Source locations">
            {row("Project Atlas spreadsheet", <input className={"input" + (wb.bad ? UNSAVED_CLS : "")} {...wb.props} aria-label="Spreadsheet path" />, "The master workbook the project list is imported from (Projects, More, Import spreadsheet).")}
            {row("Master project folder", <div className="font-mono text-[12px] break-all">{folders?.master_folder || "not linked"}</div>, <a className="underline" href={href("portfolio/sources")}>Change it, link project folders and confirm matches in Sources</a>)}
          </Sec>}
          {cat === "storage" && <Sec title="Storage">
            {row("Location", <div className="font-mono text-[12px] break-all">{s.storage}</div>, "Inside your Data folder; it moves with it.")}
            {row("Use", st ? <div className="text-[12px]">{Object.entries(st.parts).map(([k, v]: any) => <div key={k} className="flex gap-4"><span className="w-28">{k}</span><span className="font-mono">{mb(v)}</span></div>)}
              <div className="flex gap-4 border-t border-line mt-1 pt-1"><span className="w-28">total</span><span className="font-mono">{mb(st.total)}</span></div></div> : "Measuring…")}
            {row("Approved copies", <label className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={!!s.keep_approved_copies} onChange={(e) => save({ keep_approved_copies: e.target.checked })} />
              <span>Keep a copy of every approved project PDF of yours, so a portfolio still has the approved content after you change the original. Clean PDFs made from Illustrator are not copied: they are never written again.</span></label>,
              st && st.clean_duplicates.n > 0 ? <span>{st.clean_duplicates.n} older copies of clean PDFs ({mb(st.clean_duplicates.size)}) are duplicates of files in your project folders. <button className="underline" onClick={async () => {
                if (await confirm({ title: `Remove ${st.clean_duplicates.n} duplicate copies (${mb(st.clean_duplicates.size)})?`, body: "Each original is checked first (present, same content). Portfolios then read the PDF in the project folder.", confirm: "Remove copies" }))
                  api.post<any>("/pf/storage/clean-duplicates").then((r) => { toast(`Removed ${r.removed} copies, ${mb(r.size)}${r.kept ? `; ${r.kept} kept (original changed or missing)` : ""}`); loadStorage(); }).catch(fail); }}>Remove them</button></span> : null)}
            {st && row("Exports in the trash", <span className="text-[12px]">{st.exports_in_trash.runs} export{st.exports_in_trash.runs === 1 ? "" : "s"}, <span className="font-mono">{mb(st.exports_in_trash.size)}</span></span>,
              st.exports_in_trash.runs ? <a className="underline" href={href("portfolio/trash")}>Delete them for good in the Trash (Exports)</a> : null)}
          </Sec>}
          {cat === "pdf" && <Sec title="PDF generation">
            {row("Clean PDFs in project folders", place ? <label className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={!!place.settings.enabled}
              onChange={(e) => api.patch<any>("/pf/place", { enabled: e.target.checked }).then(setPlace).catch(fail)} />
              <span>Move each clean PDF made from Illustrator next to its Illustrator file, and link it there. A name already taken gets the next number; nothing is overwritten.</span></label> : "—",
              place ? `${Object.keys(place.placed || {}).length} PDFs moved so far.` : null)}
            {row("Illustrator", <span className="text-[12px]">PDFs are made from copies of your .ai files; the files themselves are never opened for writing.</span>, <a className="underline" href={href("portfolio/sources")}>Generate and review in Sources</a>)}
          </Sec>}
          {cat === "export" && <Sec title="Export defaults">
            {row("Per portfolio", <span className="text-[12px]">Quality, size limit, page size, numbering and spreads are set in each portfolio (its sidebar: Page numbering, Export settings). A portfolio made from a template starts with the template's settings.</span>)}
            {row("Destination", <div className="font-mono text-[12px] break-all">{s.storage}/exports</div>, "One folder per export run; listed in Exports with Finder access.")}
          </Sec>}
          {cat === "appearance" && <Sec title="Appearance">
            {row("Context colours", <div className="grid grid-cols-2 gap-1 text-[12.5px]">{s.contexts.map((c: any) => <div key={c.name} className="flex items-center gap-2"><span className="w-3 h-3" style={{ background: c.hex }} />{c.name}<span className="font-mono text-[10.5px] text-muted">{c.hex}</span></div>)}</div>,
              "From the approved Project Atlas; used for markers in every view.")}
            {row("Light and dark", <span className="text-[12px]">Follows the application's theme (sun and moon at the bottom of the main navigation).</span>)}
          </Sec>}
          {cat === "library" && <Sec title="Portfolio Library"><LibrarySettings /></Sec>}
          {cat === "backups" && <Sec title="Backups" right={<button className="btn" onClick={() => api.post("/pf/backups", {}).then((b: any) => { toast(`Backup written: ${b.files} files`); api.get<any[]>("/pf/backups").then(setBackups); }).catch(fail)}>Back up now</button>}>
            <p className="text-muted text-[11.5px] my-2">Portfolio Studio data and its stored files, in Data/Portfolio Studio/backups. Linked original files are not inside; the backup lists them. Restoring replaces only Portfolio Studio data, after a safety backup.</p>
            {backups.length === 0 && <p className="text-muted text-[12px]">No backup yet.</p>}
            {backups.map((b) => (
              <div key={b.path} className="pf-row flex items-center gap-3 py-1.5 text-[12px]">
                <span className="flex-1 truncate">{b.name}</span><span className="text-muted font-mono">{mb(b.size)}</span>
                <button className="pf-link" onClick={async () => { if (await confirm({ title: "Restore this backup?", body: "Portfolio Studio data is replaced by the backup. A safety backup of the current state is written first.", confirm: "Restore", danger: true }))
                  api.post<any>("/pf/backups/restore", { path: b.path }).then((r) => toast(`Restored. ${r.linked_originals_missing.length} linked originals are missing.`)).catch(fail); }}>Restore</button>
              </div>
            ))}
          </Sec>}
        </div>
      </div>
    </div>
  );
}
