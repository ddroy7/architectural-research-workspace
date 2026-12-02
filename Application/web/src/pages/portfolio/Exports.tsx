// Portfolio Studio: Exports. One entry per export run: preview, portfolio, date, quality, page size, its files (single,
// spread, InDesign), size and destination folder, with Open, Finder and the manifest. Backups of Portfolio Studio below.
import { useEffect, useState } from "react";
import { api } from "../../api";
import { href, useApp } from "../../store";
import { Modal } from "../../ui";
import { PageImg } from "./pf";
import { day, Empty, mb, PfHead } from "./pfui";

const KIND: Record<string, string> = { single: "PDF pages", spread: "PDF spreads", indd: "InDesign", idml: "IDML" };

export default function Exports() {
  const { fail, confirm, toast } = useApp();
  const [groups, setGroups] = useState<any[] | null>(null);
  const [man, setMan] = useState<any>(null);
  const [q, setQ] = useState("");
  const load = () => api.get<any>("/pf/exports/groups").then((r) => setGroups(r.groups)).catch(fail);
  useEffect(() => { load(); }, []);
  const shown = (groups || []).filter((g) => !q || (g.portfolio + " " + g.folder_name).toLowerCase().includes(q.toLowerCase()));
  const trash = async (g: any) => {
    if (await confirm({ title: `Move this export of "${g.portfolio}" to the trash?`, body: "The files stay in their folder until you delete them for good in the Trash.", confirm: "Move to trash" }))
      api.post("/pf/exports/trash", { ids: g.files.map((f: any) => f.id) }).then(() => { toast("Moved to the Trash"); load(); }).catch(fail);
  };
  return (
    <div className="flex-1 flex flex-col min-h-0">
      <PfHead title="Exports" sub={groups ? `${groups.length} export${groups.length === 1 ? "" : "s"} · ${mb(groups.reduce((n, g) => n + (g.folder_size || 0), 0))} in Data/Portfolio Studio/exports` : ""}>
        <input className="input !w-56" placeholder="Search portfolio or folder" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search exports" />
      </PfHead>
      <div className="flex-1 overflow-auto px-8 py-4">
        {groups && groups.length === 0 && <Empty title="Nothing exported yet">Open a portfolio and use Export settings in its sidebar. Every export is listed here with its manifest.</Empty>}
        {shown.length > 0 && (
          <div className="grid grid-cols-[120px_1fr_150px_110px_minmax(180px,auto)] gap-x-5 label pb-1.5 border-b border-ink">
            <span>Preview</span><span>Portfolio · files</span><span>Date · quality</span><span>Page · size</span><span className="text-right">Destination</span>
          </div>
        )}
        {shown.map((g) => {
          const pdf = g.files.find((f: any) => f.kind === "single" && f.exists) || g.files.find((f: any) => f.kind === "spread" && f.exists);
          return (
            <div key={g.folder} className="pf-row grid grid-cols-[120px_1fr_150px_110px_minmax(180px,auto)] gap-x-5 py-3 items-start">
              <div className="pf-thumb">{pdf ? <PageImg url={`/api/pf/exports/${pdf.id}/file`} page={0} width={240} /> : <div className="h-full flex items-center justify-center text-muted text-[10.5px]">file gone</div>}</div>
              <div className="min-w-0">
                <a className="font-medium hover:underline" href={g.portfolio_id ? href("portfolio/portfolios/" + g.portfolio_id) : undefined}>{g.portfolio}</a>
                <div className="mt-1 space-y-0.5">
                  {g.files.map((f: any) => (
                    <div key={f.id} className="flex items-center gap-3 text-[12px]">
                      <span className="w-[86px] text-muted">{KIND[f.kind] || f.kind}</span>
                      <span className="font-mono text-[11px] w-[70px]">{f.pages != null ? `${f.pages} ${f.kind === "spread" ? "sheets" : "p."}` : ""}</span>
                      <span className="font-mono text-[11px] w-[64px]">{mb(f.size)}</span>
                      {!f.exists ? <span className="text-accent2 text-[11px]">file gone</span> : !f.unchanged ? <span className="text-accent2 text-[11px]">changed since</span> : null}
                      {f.exists && (f.kind === "single" || f.kind === "spread") && <a className="pf-link" href={`/api/pf/exports/${f.id}/file`} target="_blank" rel="noreferrer">Open</a>}
                    </div>
                  ))}
                </div>
              </div>
              <div className="text-[12px]"><div className="font-mono text-[11.5px]">{day(g.created_at)}</div><div className="text-muted">{g.preset}</div></div>
              <div className="text-[12px] font-mono"><div>{g.page_mm?.[0] ? `${Math.round(g.page_mm[0])} × ${Math.round(g.page_mm[1])} mm` : "—"}</div><div className="text-muted">{mb(g.folder_size)}</div></div>
              <div className="text-right min-w-0">
                <div className="text-[11.5px] truncate" title={g.folder}>{g.folder_name}</div>
                <div className="flex gap-3 justify-end mt-1">
                  <button className="pf-link" onClick={() => api.post(`/pf/exports/${g.files[0].id}/reveal`).catch(fail)}>Finder</button>
                  <button className="pf-link" onClick={() => api.get<any>(`/pf/exports/${g.files[0].id}`).then((e) => setMan({ ...e.manifest, _folder: g.folder })).catch(fail)}>Manifest</button>
                  <button className="pf-link" onClick={() => trash(g)}>Remove</button>
                </div>
              </div>
            </div>
          );
        })}
        <p className="text-muted text-[11.5px] mt-8">Backups of Portfolio Studio are in Settings, Backups.</p>
      </div>
      {man && (
        <Modal title={`Manifest · ${man.portfolio?.name || ""}`} onClose={() => setMan(null)} width={720}>
          <div className="text-[12px] space-y-1">
            <div>{man.preset_label || man.preset}{man.target_mb ? ` · under ${man.target_mb} MB: ${man.target_met ? "met" : "not met"}` : ""} · revision {man.portfolio?.revision_id}</div>
            {man.size_note && <div className="text-accent2">{man.size_note}</div>}
            <div className="label mt-3">Order</div>
            {man.order?.map((o: any) => <div key={o.item} className="pf-row py-0.5 flex gap-3"><span className="flex-1">{o.label}{o.project ? ` · ${o.project.version}` : ""}</span><span className="font-mono">{o.range?.range || ""}</span></div>)}
            {man.atlas && <div className="mt-2">Atlas master {String(man.atlas.master_sha256).slice(0, 16)}…</div>}
            <div className="label mt-3">Files</div>
            {man.outputs?.map((o: any) => <div key={o.path} className="font-mono text-[11px] break-all">{o.kind}: {o.path.split("/").pop()} · SHA-256 {o.sha256?.slice(0, 16)}…</div>)}
            {man.check && <div>Check by InDesign: {man.check.ok ? `${man.check.pages} pages, ${man.check.links} links, ${man.check.links_not_ok?.length || 0} not found` : man.check.error}</div>}
            <div className="text-muted text-[11px] mt-3 break-all">{man._folder}</div>
          </div>
        </Modal>
      )}
    </div>
  );
}
