// Portfolio Studio, Projects: a gallery of the projects that have a presentation (with the others in a compact index
// beside it), a compact list, or the full table. Status words follow the seven states of the design brief.
import { useEffect, useState } from "react";
import { api } from "../../api";
import { href, nav, useApp, useUi } from "../../store";
import { download, Icon, IconBtn, useDebounced } from "../../ui";
import { CONTEXTS, Marker, missingFields, type PfProject, SelectionActions, Swatch, Thumb, useSelection, years } from "./pf";
import { Empty, PfHead, Status, STATUS, statusOf, Switch } from "./pfui";

interface Facets { context: { value: string; n: number }[]; typology: { value: string; n: number }[]; work_type: { value: string; n: number }[]; years: number[] }

export default function ProjectLibrary() {
  const { route, fail, prompt } = useApp();
  const [view, setView] = useUi<"grid" | "compact" | "table">("pfLibView", "grid");
  const [moreF, setMoreF] = useState(false);
  const [selMode, setSelMode] = useUi<boolean>("pfLibSelect", false);
  const selection = useSelection();
  const chosen = new Set(selection.ids);
  const selectAll = () => api.get<any>("/pf/projects", { status: "" }).then((r) => selection.add(r.items.map((x: PfProject) => x.atlas_id))).catch(fail);
  const [q, setQ] = useState("");
  const dq = useDebounced(q, 200);
  const [f, setF] = useState<Record<string, string>>(() => {
    const { status, ...rest } = route.query;     // ?status=<visual status> from the Dashboard; the record status stays "active"
    return { sort: "year", dir: "asc", status: "active", ...rest, ...(status ? (status in STATUS ? { status_v: status } : { status }) : {}) };
  });
  const [data, setData] = useState<{ items: PfProject[]; total: number; shown: number } | null>(null);
  const [facets, setFacets] = useState<Facets | null>(null);
  useEffect(() => { api.get<Facets>("/pf/facets").then(setFacets).catch(fail); }, []);
  useEffect(() => { const { status_v, ...g } = f; api.get("/pf/projects", { ...g, q: dq }).then(setData).catch(fail); }, [JSON.stringify({ ...f, status_v: undefined }), dq]);
  const set = (k: string, v: string) => setF((x) => ({ ...x, [k]: v }));
  // the status filter is applied here (it combines the source state with the visual check), so its counts match the Dashboard
  const counts: Record<string, number> = {};
  for (const p of data?.items || []) { const st = statusOf(p); counts[st] = (counts[st] || 0) + 1; }
  const items = (data?.items || []).filter((p) => !f.status_v || statusOf(p) === f.status_v);
  const nMore = ["typology", "work_type", "contribution", "files", "source", "missing"].filter((k) => f[k]).length + (f.status && f.status !== "active" ? 1 : 0);
  const add = async () => {
    const name = await prompt({ title: "New project", label: "Project name", confirm: "Create" });
    if (name?.trim()) api.post<PfProject>("/pf/projects", { name }).then((p) => nav("portfolio/library/" + p.id)).catch(fail);
  };
  const sel = (k: string, label: string, opts: [string, string][]) => (
    <select className="input !w-auto !h-7" value={f[k] || ""} onChange={(e) => set(k, e.target.value)} aria-label={label}>
      <option value="">{label}</option>
      {opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
    </select>
  );
  return (
    <div className="flex-1 flex flex-col min-h-0">
      <PfHead title="Projects"
        sub={data ? `${items.length === data.total ? data.total : `${items.length} of ${data.total}`} projects · ${items.filter((p) => p.thumb).length} with a presentation` : ""}
        more={[{ label: "Import the spreadsheet…", onClick: () => nav("portfolio/import") }, { label: "Export Excel", onClick: () => download("/api/pf/projects/export.xlsx") },
          { label: "Export CSV", onClick: () => download("/api/pf/projects/export.csv") }, { label: "Link the master project folder", onClick: () => nav("portfolio/sources") }, { sep: true, label: "" },
          { label: "Add a project…", onClick: add }]}
        primary={<button className={selMode ? "btn-primary" : "btn"} onClick={() => setSelMode(!selMode)}>{selMode ? "Done selecting" : "Select for a portfolio"}</button>}>
        <input className="input !w-56" placeholder="Search name, ID, typology, tags…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search projects" />
        <Switch label="View" value={view} onChange={setView} options={[["grid", "Gallery"], ["compact", "Compact"], ["table", "Table"]]} />
      </PfHead>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 px-8 py-2 border-b border-line shrink-0">
        <Switch label="Status" value={f.status_v || ""} onChange={(v) => set("status_v", v)} options={[["", `All ${data?.items.length ?? ""}`],
          ...(["verified", "pending", "render", "mismatch", "review", "missing_assets", "source", "legacy", "no_source"].map((k) => [k, `${STATUS[k].label.split(" · ")[0]} ${counts[k] || 0}`]) as [string, string][]).filter(([k]) => counts[k])]} />
        <span className="flex-1" />
        {sel("context", "Context", CONTEXTS.map(([n]) => [n, n]))}
        {sel("year", "Year", (facets?.years || []).map((y) => [String(y), String(y)]))}
        <select className="input !w-auto !h-7" value={f.sort} onChange={(e) => set("sort", e.target.value)} aria-label="Sort">
          {[["year", "Sort: year"], ["id", "Sort: ID"], ["name", "Sort: name"], ["context", "Sort: context"], ["updated", "Sort: last changed"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <IconBtn icon={f.dir === "desc" ? "down" : "up"} title="Sort direction" onClick={() => set("dir", f.dir === "desc" ? "asc" : "desc")} />
        <button className={"pf-link " + (moreF ? "pf-link-on" : "")} onClick={() => setMoreF(!moreF)}>{moreF ? "Fewer filters" : "More filters"}{nMore ? ` · ${nMore}` : ""}</button>
      </div>
      {moreF && <div className="flex flex-wrap items-center gap-1.5 px-8 py-2 border-b border-line shrink-0">
        {sel("typology", "Typology", (facets?.typology || []).map((x) => [x.value, `${x.value} (${x.n})`]))}
        {sel("work_type", "Work type", (facets?.work_type || []).map((x) => [x.value, `${x.value} (${x.n})`]))}
        {sel("contribution", "Contribution", [["IND", "Individual"], ["TEAM", "Team"]])}
        {sel("status", "Any status", [["active", "Active"], ["archived", "Archived"]])}
        {sel("files", "Files", [["with", "With files"], ["without", "Without files"], ["broken", "Broken links"]])}
        {sel("source", "Source", [["ready", "Ready (individual PDF)"], ["ai_no_pdf", "Illustrator, no PDF"], ["outdated", "PDF outdated"],
          ["legacy", "Only an old portfolio section"], ["no_source", "No source"], ["no_folder", "No source folder"], ["unconfirmed", "Folder to confirm"]])}
        <label className="flex items-center gap-1 text-[12px] ml-1"><input type="checkbox" checked={!!f.missing} onChange={(e) => set("missing", e.target.checked ? "1" : "")} /> Missing information</label>
        <button className="pf-link ml-2" onClick={() => setF({ sort: f.sort, dir: f.dir, status: "active" })}>Clear filters</button>
      </div>}
      {(selMode || chosen.size > 0) && (
        <div className="flex flex-wrap items-center gap-2 px-6 py-2 border-b border-line bg-wash shrink-0">
          <SelectionActions ids={selection.ids} clear={selection.clear} extra={<>
            <button className="btn-ghost" onClick={selectAll}>Select all</button>
            <button className="btn-ghost" disabled={!items.length} onClick={() => selection.add(items.map((x) => x.atlas_id))}>Select all shown ({items.length})</button>
          </>} />
          <span className="text-muted text-[11.5px]">Tick to select; click a name or picture to open the project. Projects without a PDF can be selected; they are marked until their source is ready.</span>
        </div>
      )}
      <div className="flex-1 overflow-auto">
        {data && items.length === 0 && <Empty title="No project matches">{data.total === 0 ? <a className="underline" href={href("portfolio/import")}>Import the Project Atlas spreadsheet</a> : "Change the search or the filters."}</Empty>}
        {data && view === "grid" && items.length > 0 && (() => {
          const pics = items.filter((p) => p.thumb), rest = items.filter((p) => !p.thumb);
          const tick = (p: PfProject) => { const on = chosen.has(p.atlas_id); return (selMode || on) ? <input type="checkbox" checked={on} onChange={() => selection.toggle(p.atlas_id)} aria-label={`Select ${p.atlas_id} ${p.name}`} onClick={(e) => e.stopPropagation()} /> : null; };
          return (
          <div className={"grid gap-8 px-8 py-5 " + (pics.length && rest.length ? "grid-cols-[minmax(0,1fr)_300px]" : "grid-cols-1")}>
            {pics.length > 0 && <div className="grid gap-x-5 gap-y-7 content-start" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(230px, 1fr))" }}>
              {pics.map((p) => {
                const on = chosen.has(p.atlas_id);
                return (
                  <div key={p.id} className="group relative min-w-0">
                    {(selMode || on) && <label className="absolute top-1.5 left-1.5 z-10 bg-paper/95 border border-line px-1.5 py-0.5 flex items-center gap-1 text-[11px] cursor-pointer">{tick(p)}{on ? "Selected" : "Select"}</label>}
                    <a href={href("portfolio/library/" + p.id)} className={"pf-thumb " + (on ? "!border-ink outline outline-2 outline-ink" : "group-hover:border-ink")}><Thumb p={p} width={480} /></a>
                    <div className="flex items-baseline gap-1.5 mt-1.5 min-w-0">
                      <Marker p={p} /><span className="font-mono text-[10.5px] text-muted">{p.atlas_id}</span>
                      <a href={href("portfolio/library/" + p.id)} className="truncate font-medium hover:underline">{p.name}</a>
                    </div>
                    <div className="flex items-center gap-3 text-muted text-[11px] mt-0.5 min-w-0"
                      title={[p.src?.recommended && `Recommended: ${p.src.recommended}`, `${p.src?.n_versions || 0} versions`, p.src?.n_clean && `${p.src.n_clean} clean PDFs`, p.src?.source_modified && `Illustrator changed ${p.src.source_modified}`].filter(Boolean).join(" · ")}>
                      <span className="truncate">{p.typology || "—"}</span><span className="font-mono shrink-0">{years(p)}</span>{!!p.src?.pages && <span className="font-mono shrink-0">{p.src.pages} p.</span>}
                      <span className="flex-1" /><Status s={statusOf(p)} short />
                    </div>
                    {(!!p.n_changed || !!p.n_broken) && <div className="text-accent2 text-[11px]">{p.n_changed ? "file changed: review" : ""}{p.n_broken ? " link broken" : ""}</div>}
                  </div>
                );
              })}
            </div>}
            {rest.length > 0 && <div className="min-w-0">
              <div className="pf-sec">{pics.length ? "Without a presentation yet" : "Projects"} · {rest.length}</div>
              {rest.map((p) => (
                <a key={p.id} href={href("portfolio/library/" + p.id)} className={"pf-row flex items-center gap-2 py-1 hover:bg-wash " + (chosen.has(p.atlas_id) ? "bg-wash" : "")} title={`${STATUS[statusOf(p)].label} · ${p.typology || ""} · ${years(p)}`}>
                  {tick(p)}<Marker p={p} /><span className="font-mono text-[10px] text-muted w-7">{p.atlas_id}</span><span className="truncate flex-1">{p.name}</span>
                  {statusOf(p) !== "no_source" && <Status s={statusOf(p)} short />}
                </a>
              ))}
            </div>}
          </div>);
        })()}
        {data && view === "compact" && items.length > 0 && (
          <div className="px-8 py-3">
            {items.map((p) => (
              <div key={p.id} className={"pf-row grid grid-cols-[20px_64px_40px_minmax(0,1fr)_minmax(0,220px)_90px_190px_44px] gap-3 items-center py-1 hover:bg-wash cursor-pointer " + (chosen.has(p.atlas_id) ? "bg-wash" : "")} onClick={() => nav("portfolio/library/" + p.id)}>
                <span onClick={(e) => e.stopPropagation()}>{(selMode || chosen.has(p.atlas_id)) && <input type="checkbox" checked={chosen.has(p.atlas_id)} onChange={() => selection.toggle(p.atlas_id)} aria-label={`Select ${p.atlas_id}`} />}</span>
                <span className="block w-16 border border-line bg-paper overflow-hidden" style={{ aspectRatio: "1.414" }}>{p.thumb ? <Thumb p={p} width={128} /> : <span className="block h-full" style={{ borderLeft: "3px solid var(--line)" }} />}</span>
                <span className="font-mono text-[10.5px] text-muted">{p.atlas_id}</span>
                <span className="flex items-center gap-1.5 min-w-0"><Marker p={p} /><span className="truncate font-medium">{p.name}</span>{p.status === "archived" && <span className="chip">archived</span>}</span>
                <span className="truncate text-muted">{p.typology || "—"}</span>
                <span className="font-mono text-[11px]">{years(p)}</span>
                <Status s={statusOf(p)} />
                <span className="font-mono text-[11px] text-muted text-right">{p.src?.pages || ""}</span>
              </div>
            ))}
          </div>
        )}
        {data && view === "table" && items.length > 0 && (
          <table className="w-full text-[12px]">
            <thead className="sticky top-0 bg-paper border-b border-line">
              <tr className="text-left">{(selMode ? [""] : []).concat(["ID", "Project", "Source", "PDF", "AI", "Clean", "Footer", "Recommended", "AI changed", "Pages", "Years", "Context", "Contribution", "Work type", "Typology", "Files", "Versions", "Missing", "Changed"]).map((h) => <th key={h} className="label px-2 py-1.5 font-normal">{h}</th>)}</tr>
            </thead>
            <tbody>
              {items.map((p) => (
                <tr key={p.id} className={"border-b border-line hover:bg-wash cursor-pointer " + (chosen.has(p.atlas_id) ? "bg-wash" : "")} onClick={() => nav("portfolio/library/" + p.id)}>
                  {selMode && <td className="px-2 py-1" onClick={(e) => e.stopPropagation()}><input type="checkbox" checked={chosen.has(p.atlas_id)} onChange={() => selection.toggle(p.atlas_id)} aria-label={`Select ${p.atlas_id}`} /></td>}
                  <td className="px-2 py-1 font-mono text-muted">{p.atlas_id}</td>
                  <td className="px-2 py-1"><div className="flex items-center gap-1.5"><Marker p={p} /><span>{p.name}</span>{p.status === "archived" && <span className="chip">archived</span>}</div></td>
                  <td className="px-2 py-1"><Status s={statusOf(p)} /></td>
                  <td className="px-2 py-1">{p.src?.n_pdf ? "✓" : p.src?.n_legacy ? "old" : "—"}</td>
                  <td className="px-2 py-1">{p.src?.n_ai ? "✓" : "—"}</td>
                  <td className="px-2 py-1 font-mono">{p.src?.n_clean || "—"}</td>
                  <td className={"px-2 py-1 " + (p.src?.footer === "review" ? "text-accent2" : "")}>{p.src?.footer === "review" ? "to review" : p.src?.footer ? "removed" : "—"}</td>
                  <td className="px-2 py-1 max-w-[220px] truncate" title={p.src?.recommended || ""}>{p.src?.recommended || "—"}</td>
                  <td className="px-2 py-1 font-mono">{p.src?.source_modified || "—"}</td>
                  <td className="px-2 py-1 font-mono">{p.src?.pages || "—"}</td>
                  <td className="px-2 py-1 font-mono">{years(p)}</td>
                  <td className="px-2 py-1"><div className="flex items-center gap-1.5"><Swatch context={p.context} />{p.context}</div></td>
                  <td className="px-2 py-1">{p.contribution === "IND" ? "Individual" : p.contribution === "TEAM" ? (p.leadership || "Team") : "—"}</td>
                  <td className="px-2 py-1">{p.work_type || "—"}</td>
                  <td className="px-2 py-1">{p.typology || "—"}</td>
                  <td className="px-2 py-1 font-mono">{p.n_files}{p.n_broken ? <span className="text-accent2"> ({p.n_broken} broken)</span> : ""}</td>
                  <td className="px-2 py-1 font-mono">{p.n_versions}</td>
                  <td className="px-2 py-1 text-muted">{missingFields(p).join(", ")}</td>
                  <td className="px-2 py-1 text-muted">{p.updated_at.slice(0, 10)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
