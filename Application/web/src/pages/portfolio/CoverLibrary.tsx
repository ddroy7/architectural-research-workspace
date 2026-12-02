// Portfolio Studio: Cover Library. Large thumbnails of every front and back cover with its source, version, page size
// and notes; zoomable preview; edit, duplicate, archive, remove; matching front and back cover sets.
// Designed covers are still edited in DesignLibrary (#/portfolio/covers/design).
import { useEffect, useState } from "react";
import { api } from "../../api";
import { href, useApp } from "../../store";
import { Icon, Inline, Modal, PageHeader } from "../../ui";
import { PageImg } from "./pf";

type Info = { source_file: string; source_page: number | null; source_artboard: string; source_modified: string; also_in: string[];
  version_label: string; w_mm: number | null; h_mm: number | null; notes: string[]; working_copy: string; archived_at: string | null };
export type LibCover = { id: number; name: string; side: "front" | "back" | "either"; kind: string; page: number; info: Info;
  used_in: { portfolio_id: number; portfolio: string; as: string }[] };
export type CoverSet = { id: number; name: string; front_id: number | null; back_id: number | null; source: string; archived_at: string | null };

const previewUrl = (c: LibCover) => `/api/pf/covers/${c.id}/preview.pdf`;
const size = (i: Info) => (i.w_mm && i.h_mm ? `${Math.round(i.w_mm)} × ${Math.round(i.h_mm)} mm` : "size not recorded");
const base = (p: string) => p.split("/").pop() || p;

/** Warnings when a cover does not fit a portfolio's page size (used here and in the Builder). */
export function fitWarning(c: LibCover | undefined, page?: { w_mm: number; h_mm: number }) {
  if (!c || !page || !c.info.w_mm || !c.info.h_mm) return "";
  const same = Math.abs(c.info.w_mm - page.w_mm) < 1 && Math.abs(c.info.h_mm - page.h_mm) < 1;
  if (same) return "";
  const ratio = Math.abs(c.info.w_mm / c.info.h_mm - page.w_mm / page.h_mm) < 0.01;
  return `The cover is ${Math.round(c.info.w_mm)} × ${Math.round(c.info.h_mm)} mm; the portfolio page is ${Math.round(page.w_mm)} × ${Math.round(page.h_mm)} mm. `
    + (ratio ? "Same proportions: it will be scaled." : "Different proportions: it will be fitted with margins; check the export.");
}

export function useCoverLibrary(archived = false) {
  const { fail } = useApp();
  const [data, setData] = useState<{ covers: LibCover[]; sets: CoverSet[] } | null>(null);
  const load = () => api.get<{ covers: LibCover[]; sets: CoverSet[] }>("/pf/cover-library" + (archived ? "?archived=1" : "")).then(setData).catch(fail);
  useEffect(() => { load(); }, [archived]);
  return { data, load };
}

function Zoom({ c, onClose }: { c: LibCover; onClose: () => void }) {
  const [w, setW] = useState(1600);
  useEffect(() => {
    const on = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    window.addEventListener("keydown", on, true);
    return () => window.removeEventListener("keydown", on, true);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-[70] bg-black/80 flex flex-col" onMouseDown={onClose}>
      <div className="flex items-center gap-2 px-4 h-11 text-white shrink-0" onMouseDown={(e) => e.stopPropagation()}>
        <span className="flex-1 truncate">{c.name}{c.info.version_label ? ` (${c.info.version_label})` : ""}</span>
        {[1200, 1600, 2400, 3600].map((x) => <button key={x} className={"btn !h-7 " + (w === x ? "!bg-white !text-ink" : "")} onClick={() => setW(x)}>{x === 1200 ? "Fit" : `${Math.round(x / 12)}%`}</button>)}
        <button className="btn !h-7" onClick={onClose}>Close</button>
      </div>
      <div className="flex-1 overflow-auto p-4" onMouseDown={(e) => e.stopPropagation()}>
        <div style={{ width: w === 1200 ? "min(100%, 1400px)" : w }} className="mx-auto bg-white">
          <PageImg url={previewUrl(c)} page={c.kind === "pdf" ? c.page || 0 : 0} width={w} />
        </div>
      </div>
    </div>
  );
}

function Card({ c, sel, onClick }: { c: LibCover; sel: boolean; onClick: () => void }) {
  return (
    <button className={"text-left border bg-paper " + (sel ? "border-ink" : "border-line hover:border-muted")} onClick={onClick}>
      <div className="bg-wash"><PageImg url={previewUrl(c)} page={c.kind === "pdf" ? c.page || 0 : 0} width={560} /></div>
      <div className="p-2">
        <div className="truncate text-[13px]">{c.name}</div>
        <div className="text-muted text-[11px] flex gap-2 flex-wrap">
          <span>{c.side === "either" ? "front or back" : c.side}</span>
          {c.info.version_label && <span>{c.info.version_label}</span>}
          <span>{size(c.info)}</span>
          {c.info.notes.length > 0 && <span className="text-accent2" title={c.info.notes.join("\n")}>{c.info.notes.length} note{c.info.notes.length > 1 ? "s" : ""}</span>}
          {c.info.archived_at && <span>archived</span>}
        </div>
      </div>
    </button>
  );
}

function Details({ c, reload, onGone, zoom }: { c: LibCover; reload: () => void; onGone: () => void; zoom: () => void }) {
  const { fail, confirm } = useApp();
  const i = c.info;
  const patch = (b: any) => api.patch(`/pf/cover-library/${c.id}`, b).then(reload).catch(fail);
  const patchCover = (b: any) => api.patch(`/pf/covers/${c.id}`, b).then(reload).catch(fail);
  const reveal = (what: string) => api.post(`/pf/cover-library/${c.id}/reveal`, { what }).catch(fail);
  return (
    <div className="p-4">
      <button className="block w-full border border-line bg-white cursor-zoom-in" onClick={zoom} title="Zoom">
        <PageImg url={previewUrl(c)} page={c.kind === "pdf" ? c.page || 0 : 0} width={900} />
      </button>
      <div className="flex gap-1 my-2 flex-wrap">
        <button className="btn" onClick={zoom}><Icon name="search" size={12} /> Zoom</button>
        {c.kind === "design" && <a className="btn" href={href("portfolio/covers/design")}><Icon name="edit" size={12} /> Edit design</a>}
        <button className="btn" onClick={() => api.post(`/pf/cover-library/${c.id}/duplicate`).then(reload).catch(fail)}><Icon name="copy" size={12} /> Duplicate</button>
        <button className="btn" onClick={() => patch({ archived: !i.archived_at })}>{i.archived_at ? "Restore from archive" : "Archive"}</button>
        <button className="btn-danger" onClick={async () => {
          const used = c.used_in.length ? ` It is used in ${c.used_in.length} portfolio(s); they will show an empty page there.` : "";
          if (await confirm({ title: `Move "${c.name}" to the trash?`, body: `The trash keeps it; nothing on disk is deleted.${used}`, danger: true }))
            api.del(`/pf/covers/${c.id}`).then(() => { onGone(); reload(); }).catch(fail);
        }}><Icon name="trash" size={12} /> Remove</button>
      </div>
      <Inline className="h-serif text-[18px]" label="Name" value={c.name} onSave={(n) => n.trim() ? patchCover({ name: n }) : false} />
      <dl className="text-[12px] mt-2 border-t border-line">
        {([
          ["Side", <select className="input !h-7" value={c.side} onChange={(e) => patchCover({ side: e.target.value })}><option value="front">Front cover</option><option value="back">Back cover</option><option value="either">Front or back</option></select>],
          ["Version", <Inline label="Version" value={i.version_label} onSave={(v) => patch({ version_label: v })} placeholder="version label" />],
          ["Page size", size(i)],
          ["Source", i.source_file ? <span><span className="break-all">{i.source_file}</span>{i.source_page ? `, page ${i.source_page}` : ""}{i.source_artboard ? `, artboard ${i.source_artboard}` : ""} <button className="text-accent underline" onClick={() => reveal("source")}>Show</button></span> : "made or imported here"],
          ["Modified", i.source_modified || "—"],
          ["Also in", i.also_in.length ? <ul className="list-disc pl-4">{i.also_in.map((a) => <li key={a} className="break-all" title={a}>{base(a)}</li>)}</ul> : "—"],
          ["Notes", i.notes.length ? <ul className="list-disc pl-4 text-accent2">{i.notes.map((n) => <li key={n}>{n}</li>)}</ul> : "—"],
          ["Working copy", i.working_copy ? <span><span className="break-all">{i.working_copy}</span> <button className="text-accent underline" onClick={() => reveal("working")}>Show</button></span> : "—"],
          ["Used in", c.used_in.length ? c.used_in.map((u) => <a key={u.portfolio_id + u.as} className="block text-accent underline" href={href(`portfolio/portfolios/${u.portfolio_id}`)}>{u.portfolio} ({u.as === "cover_front" ? "front" : "back"})</a>) : "no portfolio"],
        ] as [string, any][]).map(([k, v]) => <div key={k} className="grid grid-cols-[92px_1fr] gap-2 py-1.5 border-b border-line"><dt className="label pt-0.5">{k}</dt><dd>{v}</dd></div>)}
      </dl>
      {i.notes.some((n) => /date|applicant|address/i.test(n)) && (
        <p className="text-muted text-[11px] mt-2">The cover is kept exactly as it was designed. To change outdated text, edit the working copy in Illustrator or InDesign, export a PDF and import it as a new version; this cover stays as it is.</p>
      )}
    </div>
  );
}

function Sets({ covers, sets, reload }: { covers: LibCover[]; sets: CoverSet[]; reload: () => void }) {
  const { fail, prompt, confirm } = useApp();
  const byId = (id: number | null) => covers.find((c) => c.id === id);
  const fronts = covers.filter((c) => c.side !== "back"), backs = covers.filter((c) => c.side !== "front");
  return (
    <div className="p-4">
      <div className="flex items-center gap-2 mb-3">
        <p className="text-muted text-[12px] flex-1">A set is a front and a back cover that belong together. In a portfolio you can choose a set, or any front and any back cover on their own.</p>
        <button className="btn" onClick={async () => { const n = await prompt({ title: "New cover set", label: "Name", confirm: "Make" }); if (n?.trim()) api.post("/pf/cover-sets", { name: n }).then(reload).catch(fail); }}><Icon name="plus" size={12} /> New set</button>
      </div>
      <div className="grid gap-4" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(520px, 1fr))" }}>
        {sets.map((s) => (
          <div key={s.id} className="border border-line bg-paper">
            <div className="grid grid-cols-2 gap-px bg-line">
              {[byId(s.front_id), byId(s.back_id)].map((c, k) => c
                ? <div key={k} className="bg-white"><PageImg url={previewUrl(c)} page={c.page || 0} width={420} /></div>
                : <div key={k} className="bg-wash flex items-center justify-center text-muted text-[11px]" style={{ aspectRatio: "1.414" }}>{k ? "No back cover" : "No front cover"}</div>)}
            </div>
            <div className="p-2 text-[12px]">
              <Inline className="text-[13px]" label="Set name" value={s.name} onSave={(n) => n.trim() ? api.patch(`/pf/cover-sets/${s.id}`, { name: n }).then(reload).catch(fail) : false} />
              <div className="grid grid-cols-2 gap-2 my-1">
                <select className="input !h-7" value={s.front_id || ""} onChange={(e) => api.patch(`/pf/cover-sets/${s.id}`, { front_id: Number(e.target.value) || null }).then(reload).catch(fail)}>
                  <option value="">No front cover</option>{fronts.map((c) => <option key={c.id} value={c.id}>{c.name}{c.info.version_label ? ` (${c.info.version_label})` : ""}</option>)}</select>
                <select className="input !h-7" value={s.back_id || ""} onChange={(e) => api.patch(`/pf/cover-sets/${s.id}`, { back_id: Number(e.target.value) || null }).then(reload).catch(fail)}>
                  <option value="">No back cover</option>{backs.map((c) => <option key={c.id} value={c.id}>{c.name}{c.info.version_label ? ` (${c.info.version_label})` : ""}</option>)}</select>
              </div>
              {s.source && <div className="text-muted text-[11px] break-all">From {s.source}</div>}
              <div className="flex gap-1 mt-1">
                <button className="btn !h-6" onClick={() => api.patch(`/pf/cover-sets/${s.id}`, { archived: !s.archived_at }).then(reload).catch(fail)}>{s.archived_at ? "Restore" : "Archive"}</button>
                <button className="btn-danger !h-6" onClick={async () => { if (await confirm({ title: `Remove the set "${s.name}"?`, body: "Its covers stay in the library.", danger: true })) api.del(`/pf/cover-sets/${s.id}`).then(reload).catch(fail); }}>Remove set</button>
              </div>
            </div>
          </div>
        ))}
      </div>
      {sets.length === 0 && <p className="text-muted">No sets yet.</p>}
    </div>
  );
}

export default function CoverLibrary() {
  const { fail, prompt } = useApp();
  const [tab, setTab] = useState<"front" | "back" | "sets">("front");
  const [archived, setArchived] = useState(false);
  const { data, load } = useCoverLibrary(archived);
  const [selId, setSelId] = useState<number | null>(null);
  const [zoom, setZoom] = useState<LibCover | null>(null);
  const covers = data?.covers || [];
  const shown = covers.filter((c) => (tab === "front" ? c.side !== "back" : c.side !== "front"));
  const sel = covers.find((c) => c.id === selId) || null;
  const importPdf = async () => {
    const name = await prompt({ title: "Import a cover PDF or image", label: "Name", confirm: "Next" });
    if (!name?.trim()) return;
    const path = await prompt({ title: "File", label: "Full path of a PDF or image (empty: choose)", value: "" });
    if (path === null) return;
    const p = path.trim() || await api.post<{ path: string | null }>("/pf/files/choose").then((r) => r.path).catch(() => null);
    if (!p) return;
    api.post<any>("/pf/covers", { name, path: p, side: tab === "back" ? "back" : "front" }).then((r) => { load(); setSelId(r.id); }).catch(fail);
  };
  const tabs: [typeof tab, string][] = [["front", `Front covers (${covers.filter((c) => c.side !== "back").length})`], ["back", `Back covers (${covers.filter((c) => c.side !== "front").length})`], ["sets", `Matching sets (${data?.sets.length || 0})`]];
  return (
    <div className="flex-1 flex flex-col min-h-0">
      <PageHeader kicker="Portfolio Studio" title="Cover Library"
        sub="Your front and back covers, each with its source file, version and page size. Portfolios refer to them; the original files are never changed."
        right={<><button className="btn" onClick={importPdf}>Import PDF or image</button><a className="btn" href={href("portfolio/covers/design")}><Icon name="plus" size={12} /> Design one here</a></>} />
      <div className="flex items-center gap-1 px-4 h-9 border-b border-line shrink-0">
        {tabs.map(([k, l]) => <button key={k} className={"px-2 h-7 rounded text-[12px] " + (tab === k ? "bg-wash text-ink" : "text-muted hover:text-ink")} onClick={() => setTab(k)}>{l}</button>)}
        <span className="flex-1" />
        <label className="flex items-center gap-1 text-[12px] text-muted"><input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} /> show archived</label>
      </div>
      {!data ? <div className="p-8 text-muted">Loading…</div> : tab === "sets" ? <div className="flex-1 overflow-auto"><Sets covers={covers} sets={data.sets} reload={load} /></div> : (
        <div className="flex-1 grid grid-cols-[1fr_420px] min-h-0">
          <div className="overflow-auto p-4">
            {shown.length === 0 && <p className="text-muted">No {tab} covers{archived ? "" : " (archived ones are hidden)"}.</p>}
            <div className="grid gap-4" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(300px, 1fr))" }}>
              {shown.map((c) => <Card key={c.id} c={c} sel={c.id === selId} onClick={() => setSelId(c.id)} />)}
            </div>
          </div>
          <div className="overflow-auto border-l border-line">
            {sel ? <Details key={sel.id} c={sel} reload={load} onGone={() => setSelId(null)} zoom={() => setZoom(sel)} /> : <div className="p-8 text-muted">Choose a cover to see its details.</div>}
          </div>
        </div>
      )}
      {zoom && <Zoom c={zoom} onClose={() => setZoom(null)} />}
    </div>
  );
}
