// Portfolio Studio: import or sync the Project Atlas spreadsheet. Preview first; nothing changes before "Apply".
import { useEffect, useState } from "react";
import { api } from "../../api";
import { href, useApp } from "../../store";
import { PageHeader } from "../../ui";

interface Change { field: string; app: unknown; sheet: unknown; conflict: boolean; kept_edit: boolean }
interface Item { atlas_id: string; name: string; action: string; changes?: Change[]; message?: string; id?: number }
interface Preview { path: string; sha256: string; rows: number; items: Item[]; summary: Record<string, number> }

const ACTION: Record<string, string> = {
  add: "New", update: "Changed", same: "Same", kept_edits: "Edited here", deleted_in_app: "In the trash here",
  not_in_sheet: "Not in the spreadsheet", error: "Problem",
};
const show = (v: unknown) => (v === null || v === undefined || v === "" ? "—" : String(v));

export default function ImportSheet() {
  const { fail, toast } = useApp();
  const [path, setPath] = useState("");
  const [pv, setPv] = useState<Preview | null>(null);
  const [take, setTake] = useState<Record<string, boolean>>({});
  const [only, setOnly] = useState(true);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.get("/pf/settings").then((s: any) => setPath(s.workbook)).catch(fail); }, []);
  const preview = () => { setBusy(true); api.post<Preview>("/pf/import/preview", { path }).then((r) => { setPv(r); setTake({}); }).catch(fail).finally(() => setBusy(false)); };
  const apply = () => {
    const take_sheet = Object.entries(take).filter(([, v]) => v).map(([k]) => { const [atlas_id, field] = k.split("|"); return { atlas_id, field }; });
    setBusy(true);
    api.post("/pf/import/apply", { path, sha256: pv!.sha256, take_sheet })
      .then((r: any) => { toast(`${r.added} added, ${r.updated} updated, ${r.skipped} fields kept as edited here. ${r.total} projects.`); preview(); })
      .catch(fail).finally(() => setBusy(false));
  };
  const items = pv ? pv.items.filter((i) => !only || i.action !== "same") : [];
  const s = pv?.summary || {};
  return (
    <div className="flex-1 flex flex-col min-h-0">
      <PageHeader kicker="Portfolio Studio" title="Import the Project Atlas spreadsheet"
        sub="The database is the working copy after import. Nothing is deleted because the spreadsheet no longer lists it, and nothing you edited here is overwritten unless you tick it." />
      <div className="flex items-center gap-1.5 px-6 py-2 border-b border-line shrink-0">
        <input className="input flex-1" value={path} onChange={(e) => setPath(e.target.value)} aria-label="Spreadsheet path" placeholder="Full path of the .xlsx or .csv file" />
        <button className="btn" onClick={preview} disabled={busy || !path.trim()}>Preview</button>
        <button className="btn-primary" onClick={apply} disabled={busy || !pv}>Apply</button>
      </div>
      {pv && (
        <div className="px-6 py-2 border-b border-line text-[12px] flex flex-wrap gap-x-4 gap-y-1 shrink-0">
          <span>{pv.rows} rows in the spreadsheet</span>
          {Object.entries(ACTION).map(([k, l]) => s[k] ? <span key={k}>{l}: <b>{s[k]}</b></span> : null)}
          <span className={s.conflicts ? "text-accent2" : ""}>Conflicts: <b>{s.conflicts || 0}</b></span>
          <label className="flex items-center gap-1 ml-auto"><input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> hide unchanged rows</label>
        </div>
      )}
      <div className="flex-1 overflow-auto px-6 py-3">
        {!pv && <p className="text-muted">Press Preview to compare the spreadsheet with the library. <a className="underline" href={href("portfolio/settings")}>Default path in Portfolio Settings.</a></p>}
        {items.map((it) => (
          <div key={it.atlas_id + it.action} className="py-2 border-b border-line">
            <div className="flex items-baseline gap-2">
              <span className="font-mono text-[11px] text-muted w-10">{it.atlas_id}</span>
              <span className="flex-1">{it.name}</span>
              <span className={"chip " + (it.action === "error" ? "text-accent2" : "")}>{ACTION[it.action] || it.action}</span>
            </div>
            {it.message && <div className="text-muted text-[11px] pl-12">{it.message}</div>}
            {it.changes?.map((c) => {
              const key = `${it.atlas_id}|${c.field}`;
              const asks = c.conflict || c.kept_edit;
              return (
                <div key={c.field} className="grid grid-cols-[140px_1fr_1fr_200px] gap-2 pl-12 text-[12px] py-0.5">
                  <span className="label pt-0.5">{c.field.replace("_", " ")}</span>
                  <span>Here: {show(c.app)}</span>
                  <span>Sheet: {show(c.sheet)}</span>
                  {asks
                    ? <label className={"flex items-center gap-1 " + (c.conflict ? "text-accent2" : "text-muted")}>
                        <input type="checkbox" checked={!!take[key]} onChange={(e) => setTake((t) => ({ ...t, [key]: e.target.checked }))} />
                        {c.conflict ? "changed on both sides: take sheet" : "edited here: take sheet"}
                      </label>
                    : <span className="text-muted">will be updated</span>}
                </div>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}
