// Portfolio Studio: My Portfolios. Each portfolio as a card: its front cover (or first page), page and project counts,
// problems, the last export. Templates are listed under Pages & Templates.
import { useEffect, useState } from "react";
import { api } from "../../api";
import { href, nav, useApp, useUi } from "../../store";
import { Icon, Menu } from "../../ui";
import { fileUrl, PageImg } from "./pf";
import { day, Empty, PfHead, Switch } from "./pfui";

export default function Portfolios() {
  const { fail, prompt, confirm, toast } = useApp();
  const [rows, setRows] = useState<any[] | null>(null);
  const [tpls, setTpls] = useState<any[]>([]);
  const [show, setShow] = useUi<"active" | "archived" | "all">("pfPortShow", "active");
  const [view, setView] = useUi<"cards" | "list">("pfPortView", "cards");
  const load = () => {
    api.get<any[]>("/pf/portfolios", { details: 1 }).then(setRows).catch(fail);
    api.get<any[]>("/pf/templates").then(setTpls).catch(fail);
  };
  useEffect(() => { load(); }, []);
  const create = async () => {
    const name = await prompt({ title: "New portfolio", label: "Name, e.g. Architecture Professional Portfolio", confirm: "Create" });
    if (name?.trim()) api.post<any>("/pf/portfolios", { name }).then((p) => nav("portfolio/portfolios/" + p.id)).catch(fail);
  };
  const fromTemplate = async (t: any) => {
    const name = await prompt({ title: `New portfolio from "${t.name}"`, label: "Name", value: t.name.replace(" (template)", ""), confirm: "Create" });
    if (name?.trim()) api.post<any>(`/pf/templates/${t.id}/use`, { name }).then((p) => nav("portfolio/portfolios/" + p.id)).catch(fail);
  };
  const act = async (p: any, what: string) => {
    if (what === "duplicate") return api.post<any>(`/pf/portfolios/${p.id}/duplicate`, {}).then(() => { toast(`"${p.name}" duplicated`); load(); }).catch(fail);
    if (what === "template") return api.post(`/pf/portfolios/${p.id}/template`, {}).then(() => { toast("Saved as template (Pages & Templates)"); load(); }).catch(fail);
    if (what === "archive") return api.patch(`/pf/portfolios/${p.id}`, { status: p.status === "archived" ? "active" : "archived" }).then(load).catch(fail);
    if (what === "rename") { const n = await prompt({ title: "Rename", label: "Name", value: p.name }); if (n?.trim()) api.patch(`/pf/portfolios/${p.id}`, { name: n }).then(load).catch(fail); return; }
    if (what === "delete" && await confirm({ title: `Move "${p.name}" to the trash?`, body: "You can restore it from the Trash. No project, file or export is deleted.", danger: true, confirm: "Move to trash" }))
      api.del(`/pf/portfolios/${p.id}`).then(load).catch(fail);
  };
  const list = (rows || []).filter((p) => show === "all" || (show === "archived") === (p.status === "archived"));
  const nArch = (rows || []).filter((p) => p.status === "archived").length;
  const menu = (p: any) => <Menu button={<>···</>} align="right" title={`Actions for ${p.name}`} className="btn-ghost !px-1.5" items={[
    { label: "Open", onClick: () => nav("portfolio/portfolios/" + p.id) }, { label: "Rename…", onClick: () => act(p, "rename") },
    { label: "Duplicate", onClick: () => act(p, "duplicate") }, { label: "Save as template", onClick: () => act(p, "template") },
    { label: p.status === "archived" ? "Unarchive" : "Archive", onClick: () => act(p, "archive") }, { sep: true, label: "" },
    { label: "Move to trash…", danger: true, onClick: () => act(p, "delete") }]} />;
  const preview = (p: any, w: number) => p.cover ? <PageImg url={`/api/pf/covers/${p.cover.id}/preview.pdf?portfolio=${p.id}`} page={p.cover.page || 0} width={w} />
    : p.first_page?.file_id ? <PageImg url={fileUrl(p.first_page.file_id, p.first_page.version_id, p.first_page.sha)} page={p.first_page.page} width={w} />
    : <div className="w-full h-full flex items-center justify-center text-muted text-[11px]" style={{ aspectRatio: "1.414" }}>No page yet</div>;
  const facts = (p: any) => <>
    <span className="font-mono">{p.pages ?? "—"} p.</span><span>{p.n_projects} project{p.n_projects === 1 ? "" : "s"}</span>
    {p.errors ? <span className="text-accent2">{p.errors} to fix</span> : null}
    <span>{p.last_export ? `exported ${day(p.last_export.created_at).slice(0, 10)}` : "not exported"}</span></>;
  return (
    <div className="flex-1 flex flex-col min-h-0">
      <PfHead title="Portfolios" sub={rows ? `${rows.length - nArch} active${nArch ? `, ${nArch} archived` : ""}. Each portfolio is saved on its own: changing one never changes another.` : ""}
        more={tpls.length ? tpls.map((t) => ({ label: `New from template "${t.name}"…`, onClick: () => fromTemplate(t) })) : undefined}
        primary={<button className="btn-primary" onClick={create}><Icon name="plus" size={12} /> New portfolio</button>}>
        <Switch label="Show" value={show} onChange={setShow} options={[["active", "Active"], ["archived", `Archived ${nArch}`], ["all", "All"]]} />
        <Switch label="View" value={view} onChange={setView} options={[["cards", "Cards"], ["list", "List"]]} />
      </PfHead>
      <div className="flex-1 overflow-auto px-8 py-5">
        {rows && list.length === 0 && <Empty title={show === "archived" ? "No archived portfolio" : "No portfolio yet"}>Select projects in Projects or in the Atlas and choose "Create portfolio", or start an empty one with "New portfolio".</Empty>}
        {view === "cards" ? (
          <div className="grid gap-x-6 gap-y-8" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))" }}>
            {list.map((p) => (
              <div key={p.id} className="min-w-0">
                <a href={href("portfolio/portfolios/" + p.id)} className="pf-thumb hover:border-ink">{preview(p, 520)}</a>
                <div className="flex items-start gap-1 mt-2">
                  <a href={href("portfolio/portfolios/" + p.id)} className="flex-1 min-w-0 hover:underline"><div className="font-medium truncate">{p.name}{p.status === "archived" && <span className="chip ml-2">archived</span>}</div></a>
                  {menu(p)}
                </div>
                {(p.recipient || p.purpose) && <div className="text-[11.5px] truncate">{[p.recipient, p.purpose].filter(Boolean).join(" · ")}</div>}
                <div className="text-muted text-[11px] flex gap-3 flex-wrap mt-0.5">{facts(p)}<span>changed {String(p.updated_at).slice(0, 10)}</span></div>
              </div>
            ))}
          </div>
        ) : (
          <div>
            {list.map((p) => (
              <div key={p.id} className="pf-row grid grid-cols-[84px_1fr_auto_auto] gap-4 items-center py-2">
                <a href={href("portfolio/portfolios/" + p.id)} className="pf-thumb">{preview(p, 168)}</a>
                <a href={href("portfolio/portfolios/" + p.id)} className="min-w-0 hover:underline"><div className="font-medium truncate">{p.name}</div>
                  <div className="text-muted text-[11.5px] truncate">{[p.recipient, p.purpose].filter(Boolean).join(" · ") || "No recipient"}</div></a>
                <div className="text-muted text-[11px] flex gap-3">{facts(p)}<span>changed {String(p.updated_at).slice(0, 10)}</span></div>
                {menu(p)}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
