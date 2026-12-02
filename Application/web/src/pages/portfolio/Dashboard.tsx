// Portfolio Studio dashboard: how ready the presentations are (in the seven states of the brief), what to do next,
// and recent portfolios and exports. Every figure opens the list it counts.
import { useEffect, useMemo, useState } from "react";
import { api } from "../../api";
import { href, nav, useApp } from "../../store";
import { Icon } from "../../ui";
import { fileUrl, PageImg, type PfProject } from "./pf";
import { day, mb, PfHead, Sec, Status, STATUS, statusOf } from "./pfui";

const ORDER = ["verified", "pending", "render", "mismatch", "review", "missing_assets", "source", "legacy", "no_source"];

export default function Dashboard() {
  const { fail, prompt } = useApp();
  const [d, setD] = useState<any>(null);
  const [src, setSrc] = useState<any>(null);
  const [projects, setProjects] = useState<PfProject[] | null>(null);
  const [ports, setPorts] = useState<any[]>([]);
  const [nPorts, setNPorts] = useState(0);
  const [exp, setExp] = useState<any[]>([]);
  const [store, setStore] = useState<any>(null);
  useEffect(() => {
    api.get("/pf/dashboard").then(setD).catch(fail);
    api.get("/pf/sources/summary").then(setSrc).catch(fail);
    api.get<any>("/pf/projects", { status: "active" }).then((r) => setProjects(r.items)).catch(fail);
    api.get<any[]>("/pf/portfolios", { details: 1 }).then((r) => { const act = r.filter((p) => p.status !== "archived"); setNPorts(act.length); setPorts(act.slice(0, 6)); }).catch(fail);
    api.get<any>("/pf/exports/groups").then((r) => setExp(r.groups.slice(0, 5))).catch(fail);
    api.get("/pf/storage").then(setStore).catch(() => null);
  }, []);
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const p of projects || []) { const s = statusOf(p); c[s] = (c[s] || 0) + 1; }
    return c;
  }, [projects]);
  const create = async () => { const n = await prompt({ title: "New portfolio", label: "Name", confirm: "Create" }); if (n?.trim()) api.post<any>(src?.selection ? "/pf/portfolios/from-selection" : "/pf/portfolios", { name: n }).then((p) => nav("portfolio/portfolios/" + p.id)).catch(fail); };
  const addProject = async () => { const name = await prompt({ title: "New project", label: "Project name", confirm: "Create" }); if (name?.trim()) api.post<any>("/pf/projects", { name }).then((p) => nav("portfolio/library/" + p.id)).catch(fail); };
  if (!d || !projects) return <div className="p-8 text-muted">Loading…</div>;
  const total = projects.length;
  const todo: [number, string, string][] = ([
    [counts.source || 0, "projects have Illustrator files but no PDF: generate them", "portfolio/library?status=source"],
    [counts.pending || 0, "PDFs wait for a visual check against their source", "portfolio/library?status=pending"],
    [(counts.mismatch || 0) + (counts.review || 0) + (counts.missing_assets || 0) + (counts.render || 0), "PDFs need a second look (mismatch, rendering, missing assets or review)", "portfolio/sources"],
    [src?.unconfirmed || 0, "suggested folder matches to confirm", "portfolio/sources"],
    [d.changed_versions.length, "versions whose file changed after approval", "portfolio/library?files=broken"],
    [d.broken_files.length, "linked files not found at their place", "portfolio/library?files=broken"],
    [counts.legacy || 0, "projects use only pages of an old portfolio", "portfolio/library?status=legacy"],
    [d.missing_metadata, "projects miss information (year, context, typology…)", "portfolio/library?missing=1"],
  ] as [number, string, string][]).filter(([n]) => n > 0);
  if (store?.exports_in_trash?.size > 50 * 1048576) todo.push([store.exports_in_trash.runs, `exports in the Trash take ${mb(store.exports_in_trash.size)}`, "portfolio/trash"]);
  if (store?.clean_duplicates?.n) todo.push([store.clean_duplicates.n, `duplicate copies of clean PDFs take ${mb(store.clean_duplicates.size)}`, "portfolio/settings"]);
  return (
    <div className="flex-1 flex flex-col min-h-0">
      <PfHead title="Dashboard" sub={`${total} projects · ${nPorts} portfolios${src?.selection ? ` · ${src.selection} projects selected` : ""}`}
        more={[{ label: "Add a project…", onClick: addProject }, { label: "Import the spreadsheet…", onClick: () => nav("portfolio/import") }, { label: "Link the master project folder", onClick: () => nav("portfolio/sources") }]}
        primary={<button className="btn-primary" onClick={create}><Icon name="plus" size={12} /> {src?.selection ? `New portfolio from ${src.selection} selected` : "New portfolio"}</button>} />
      <div className="flex-1 overflow-auto px-8 py-5">
        <Sec title="Presentation readiness" right={<span className="normal-case tracking-normal font-sans text-muted text-[11px]">A PDF counts as ready only when it is visually verified against its source.</span>}>
          <div className="flex h-2 mt-3 mb-3" aria-hidden>
            {ORDER.filter((k) => counts[k]).map((k) => <a key={k} href={href(`portfolio/library?status=${k}`)} style={{ width: `${(counts[k] / total) * 100}%` }}
              className={"h-full border-r border-paper " + ({ verified: "bg-[#2F7D4F]", pending: "bg-[#C89B2B]", mismatch: "bg-accent2", render: "bg-accent2", review: "bg-accent2", missing_assets: "bg-accent2", source: "bg-[#C89B2B]/60", legacy: "bg-[#B9B5AC]", no_source: "bg-line" } as any)[k]} />)}
          </div>
          <div className="grid grid-cols-5 xl:grid-cols-9 gap-x-6">
            {ORDER.map((k) => (
              <a key={k} href={href(`portfolio/library?status=${k}`)} className={"py-2 border-b border-line hover:bg-wash " + (counts[k] ? "" : "opacity-45")} title={STATUS[k].tip}>
                <div className="pf-num">{counts[k] || 0}</div><div className="mt-1.5"><Status s={k} /></div>
              </a>
            ))}
          </div>
        </Sec>
        <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)] gap-10 mt-8">
          <Sec title={`To do · ${todo.length}`}>
            {todo.length === 0 && <p className="text-muted py-2">Nothing waits. Every source is linked and checked.</p>}
            {todo.map(([n, t, to]) => (
              <a key={t} href={href(to)} className="pf-row flex items-baseline gap-3 py-2 hover:bg-wash">
                <span className="font-mono text-[15px] w-10 text-right">{n}</span><span className="flex-1">{t}</span><span className="text-muted">→</span>
              </a>
            ))}
            <Sec className="mt-8" title="Recent exports" right={<a className="pf-link" href={href("portfolio/exports")}>All</a>}>
              {exp.length === 0 && <p className="text-muted py-2">None yet.</p>}
              {exp.map((g) => <a key={g.folder} href={href("portfolio/exports")} className="pf-row flex gap-3 py-1.5 text-[12px] hover:bg-wash">
                <span className="flex-1 truncate">{g.portfolio}</span><span className="text-muted">{g.files.map((f: any) => f.kind).join(", ")}</span><span className="font-mono text-[11px] text-muted">{day(g.created_at).slice(0, 10)}</span></a>)}
            </Sec>
          </Sec>
          <Sec title="Recent portfolios" right={<a className="pf-link" href={href("portfolio/portfolios")}>All {nPorts}</a>}>
            <div className="grid grid-cols-3 gap-x-5 gap-y-5 mt-3">
              {ports.map((p) => (
                <a key={p.id} href={href("portfolio/portfolios/" + p.id)} className="block min-w-0 group">
                  <div className="pf-thumb group-hover:border-ink">{p.cover ? <PageImg url={`/api/pf/covers/${p.cover.id}/preview.pdf?portfolio=${p.id}`} page={p.cover.page || 0} width={360} />
                    : p.first_page?.file_id ? <PageImg url={fileUrl(p.first_page.file_id, p.first_page.version_id, p.first_page.sha)} page={p.first_page.page} width={360} /> : null}</div>
                  <div className="font-medium truncate mt-1.5">{p.name}</div>
                  <div className="text-muted text-[11px]">{p.pages ?? "—"} p. · {p.n_projects} projects{p.errors ? <span className="text-accent2"> · {p.errors} to fix</span> : ""} · {String(p.updated_at).slice(0, 10)}</div>
                </a>
              ))}
            </div>
          </Sec>
        </div>
      </div>
    </div>
  );
}
