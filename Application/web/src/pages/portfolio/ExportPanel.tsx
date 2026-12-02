// Portfolio Studio export: one form for the Builder's sidebar group and the dialog of the top-right Export button
// Both use the same settings (saved in the portfolio), the same preflight and the same export job,
// which the Builder holds, so a second click joins the running export instead of starting another.
import { useEffect, useMemo, useState } from "react";
import { api } from "../../api";
import { href, useApp } from "../../store";

export const PRESET_OPTIONS: [string, string, string][] = [
  ["original", "Original quality", "Nothing recompressed."],
  ["print", "Print quality", "About 300 ppi. Only oversized or uncompressed photographs change."],
  ["digital", "High-quality digital", "About 250 ppi."],
  ["application", "Application quality", "About 200 ppi."],
  ["compressed", "Maximum compression", "About 120 ppi (drawings 200 ppi). Check small text."],
];
const QUICK_MB = [5, 10, 15, 20, 25, 30, 50, 60, 100];
const mb = (b: number) => (b / 1e6 >= 100 ? (b / 1e6).toFixed(0) : (b / 1e6).toFixed(1)) + " MB";

export type ExportJob = { id: string; state: string; progress?: number; message?: string; result?: any; extra?: any; already_running?: boolean } | null;

/** The export job of one portfolio: started here, followed until it ends, joined if one is already running. */
export function useExportJob(id: number) {
  const { fail } = useApp();
  const [job, setJob] = useState<ExportJob>(null);
  useEffect(() => { api.get<any>(`/pf/portfolios/${id}/export/running`).then((j) => j?.state === "running" && setJob(j)).catch(() => null); }, [id]);
  useEffect(() => {
    if (!job || job.state !== "running") return;
    const t = window.setTimeout(() => api.get(`/pf/jobs/${job.id}`).then(setJob).catch(fail), 700);
    return () => window.clearTimeout(t);
  }, [job]);
  return [job, setJob] as const;
}

export function ExportPanel({ id, port, reload, job, setJob, inDialog }: {
  id: number; port: any; reload: () => void; job: ExportJob; setJob: (j: ExportJob) => void; inDialog?: boolean;
}) {
  const { fail, toast } = useApp();
  const saved = port.settings.export || {};
  const [ex, setEx] = useState<any>(saved);
  useEffect(() => setEx(port.settings.export || {}), [JSON.stringify(port.settings.export)]);
  const [kinds, setKinds] = useState<Record<string, boolean>>({ single: saved.single !== false, spread: saved.spread !== false, indd: false, idml: false });
  const [custom, setCustom] = useState<string>(saved.target_mb && !QUICK_MB.includes(saved.target_mb) ? String(saved.target_mb) : "");
  const [pf, setPf] = useState<any>(null);
  const [pfError, setPfError] = useState("");
  const [ind, setInd] = useState<any>(null);
  const [starting, setStarting] = useState(false);
  useEffect(() => { api.get("/pf/indesign").then(setInd).catch(() => null); }, [id]);
  // the preflight follows every change of the portfolio except its export settings (sections, versions, pages,
  // numbering, covers); it takes a few seconds on a large portfolio
  const pfKey = useMemo(() => JSON.stringify([port.items?.map((i: any) => [i.id, i.version_id, i.sort, i.pages, i.options]),
    { ...port.settings, export: undefined }]), [port]);
  useEffect(() => {
    let live = true;
    setPf(null); setPfError("");
    api.get(`/pf/portfolios/${id}/preflight`).then((r) => live && setPf(r)).catch((e) => live && setPfError(e.message || String(e)));
    return () => { live = false; };
  }, [id, pfKey]);

  const save = (patch: Record<string, unknown>) => {
    setEx((x: any) => ({ ...x, ...patch }));
    api.patch(`/pf/portfolios/${id}`, { settings: { export: patch } }).then(reload).catch(fail);
  };
  const running = job?.state === "running";
  const pdfKinds = ["single", "spread"].filter((k) => kinds[k]);
  const anyKind = pdfKinds.length > 0 || kinds.indd || kinds.idml;
  const start = () => {
    if (running || starting) return;              // one export at a time; the server also refuses a second one
    const body: any = { kinds: pdfKinds.length ? pdfKinds : ["single"], preset: ex.preset || "print", target_mb: ex.target_mb || null, ack_warnings: true,
      compression: { color: ex.color || "keep", protect_drawings: ex.protect_drawings !== false, allow_below_floor: !!ex.allow_below_floor } };
    if (kinds.indd || kinds.idml) { body.indesign = true; body.indesign_kinds = ["indd", "idml"].filter((k) => kinds[k]); }
    setStarting(true);
    api.post(`/pf/portfolios/${id}/export`, body)
      .then((j: any) => { setJob(j); if (j.already_running) toast("This portfolio is already being exported: showing that export"); })
      .catch((e) => setJob({ id: "", state: "error", message: e.message || String(e), extra: e.data }))
      .finally(() => setStarting(false));
  };
  const target = ex.target_mb ? Number(ex.target_mb) : null;
  const setTarget = (v: number | null) => save({ target_mb: v });
  const preset = ex.preset || "print";
  const r = job?.state === "done" ? job.result : null;
  const sizes = r?.sizes;

  return (
    <div className="text-[12px]" data-testid={inDialog ? "export-dialog" : "export-panel"}>
      <div className="label text-ink mb-1">Preflight</div>
      {!pf && !pfError && <p className="text-muted mb-3">Checking the portfolio (a few seconds)…</p>}
      {pfError && <p className="text-accent2 mb-3">The preflight could not run: {pfError}</p>}
      {pf && (
        <div className="mb-3">
          <p className={pf.errors ? "text-accent2" : ""}>{pf.errors} error(s), {pf.warnings} warning(s), {pf.pages} pages.</p>
          {pf.items.length > 0 && <div className="max-h-36 overflow-auto border border-line p-1 mt-1 text-[11.5px]">
            {pf.items.map((x: any, i: number) => <div key={i} className={x.level === "error" ? "text-accent2" : x.level === "warning" ? "" : "text-muted"}>
              {x.level === "error" ? "Error" : x.level === "warning" ? "Warning" : "Note"}: {x.message}</div>)}
          </div>}
        </div>
      )}

      <div className="label text-ink mb-1">Format</div>
      <div className="grid grid-cols-2 gap-x-3 mb-3">
        {(["single", "spread", "indd", "idml"] as const).map((k) => (
          <label key={k} className="flex items-center gap-2 py-0.5">
            <input type="checkbox" checked={kinds[k]} disabled={running || (k === "indd" && !ind?.scripting)}
              onChange={(e) => { setKinds((x) => ({ ...x, [k]: e.target.checked })); if (k === "single" || k === "spread") save({ [k]: e.target.checked }); }} />
            {{ single: "PDF, single pages", spread: "PDF, reader spreads", indd: "InDesign (INDD)", idml: "InDesign Markup (IDML)" }[k]}
          </label>
        ))}
        {ind && !ind.scripting && <span className="col-span-2 text-muted text-[11px]">INDD: {ind.message || "InDesign not available"}</span>}
      </div>

      <div className="label text-ink mb-1">Quality</div>
      <select className="input w-full" aria-label="Quality preset" value={preset} disabled={running} onChange={(e) => save({ preset: e.target.value })}>
        {PRESET_OPTIONS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
      </select>
      <p className="text-muted text-[11px] mt-0.5 mb-3">{PRESET_OPTIONS.find((p) => p[0] === preset)?.[2]}{target ? " With a size limit, this is where the search starts." : ""}</p>

      <div className="label text-ink mb-1">Maximum file size</div>
      <div className="flex flex-wrap gap-1 mb-1" role="group" aria-label="Maximum file size">
        <button className={"btn !h-6 !px-2 " + (!target ? "!bg-ink !text-paper" : "")} disabled={running} onClick={() => { setCustom(""); setTarget(null); }}>No limit</button>
        {QUICK_MB.map((n) => <button key={n} className={"btn !h-6 !px-2 " + (target === n ? "!bg-ink !text-paper" : "")} disabled={running}
          onClick={() => { setCustom(""); setTarget(n); }}>{n} MB</button>)}
      </div>
      <label className="flex items-center gap-2 mb-1">
        <span className="text-muted">Other:</span>
        <input className="input w-24" type="number" min={0.1} step={0.1} placeholder="MB" aria-label="Custom maximum size in MB" value={custom} disabled={running}
          onChange={(e) => setCustom(e.target.value)}
          onBlur={() => { const v = Number(custom); if (custom && v > 0) setTarget(v); }}
          onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} /> MB
      </label>
      <p className="text-muted text-[11px] mb-3">{target ? `The export aims a little under ${target} MB (about ${(target * 0.975).toFixed(1)} MB) and uses the best quality that fits. Megabytes as Finder counts them (1 MB = 1,000,000 bytes).` : "The file keeps the size the chosen quality gives."}</p>

      <div className="label text-ink mb-1">Colour</div>
      <label className="flex items-start gap-2 py-0.5"><input type="radio" name={`col-${inDialog ? "d" : "s"}`} checked={(ex.color || "keep") === "keep"} disabled={running} onChange={() => save({ color: "keep" })} />
        <span>Compress CMYK images as CMYK. Colours and colour profiles stay as they are; nothing is converted to RGB.</span></label>
      <label className="flex items-start gap-2 py-0.5 mb-3"><input type="radio" name={`col-${inDialog ? "d" : "s"}`} checked={ex.color === "strict"} disabled={running} onChange={() => save({ color: "strict" })} />
        <span>Leave CMYK images untouched (only RGB and grey images are compressed; larger files).</span></label>

      <details className="mb-3 border border-line px-2 py-1">
        <summary className="cursor-pointer select-none">Advanced compression</summary>
        <label className="flex items-start gap-2 py-1"><input type="checkbox" checked={ex.protect_drawings !== false} disabled={running} onChange={(e) => save({ protect_drawings: e.target.checked })} />
          <span>Protect drawings and images with small text: kept lossless down to 200 ppi, and at 250 to 300 ppi when compressed.</span></label>
        <label className="flex items-start gap-2 py-1"><input type="checkbox" checked={!!ex.allow_below_floor} disabled={running} onChange={(e) => save({ allow_below_floor: e.target.checked })} />
          <span>Allow quality below 150 ppi to reach a size limit (down to 100 ppi; small text and fine lines suffer).</span></label>
        <p className="text-muted text-[11px] py-1">Only images change. Vector drawings, text, fonts, transparency, blend modes, gradients, clipping, links, bookmarks, the Content page and page numbers are kept as they are. Identical images are stored once.</p>
        <label className="flex items-center gap-2 py-1"><span className="text-muted">At most pages</span>
          <input className="input w-20" type="number" min={1} placeholder="no limit" defaultValue={ex.max_pages ?? ""} disabled={running}
            onBlur={(e) => save({ max_pages: e.target.value ? Number(e.target.value) : null })} /></label>
      </details>

      <div className="flex items-center gap-2">
        <button className="btn-primary" disabled={!pf || pf.errors > 0 || running || starting || !anyKind} onClick={start}>
          {running ? "Exporting…" : starting ? "Starting…" : "Export"}</button>
        {!pf && !pfError && <span className="text-muted">waiting for the preflight</span>}
        {pf?.errors > 0 && <span className="text-accent2">Fix the preflight errors first.</span>}
        {!anyKind && <span className="text-accent2">Choose at least one format.</span>}
      </div>

      {job && (
        <div className="mt-3 border border-line p-2" aria-live="polite">
          <div className="flex items-center gap-2"><span className="flex-1">{running ? job.message : job.state === "done" ? "Export finished" : job.state === "cancelled" ? "Export cancelled; nothing was kept" : "Export failed"}</span>
            {running && <button className="btn-ghost" onClick={() => api.post(`/pf/jobs/${job.id}/cancel`).catch(fail)}>Cancel</button>}</div>
          {running && <div className="h-1 bg-wash mt-1"><div className="h-1 bg-ink transition-all" style={{ width: `${Math.round((job.progress || 0) * 100)}%` }} /></div>}
          {job.state === "error" && <div className="text-accent2 mt-1">{job.message}
            {job.extra?.preflight && <span> ({job.extra.preflight.errors} preflight error(s), listed above)</span>}</div>}
          {r && (
            <div className="mt-1 space-y-0.5">
              {sizes ? sizes.outputs.map((o: any) => (
                <div key={o.kind}>{o.kind === "single" ? "Single pages" : "Spreads"}: {mb(sizes.before_bytes)} before compression → <b>{mb(o.bytes)}</b> ({o.reduction_pct > 0 ? `${o.reduction_pct}% smaller` : "no reduction"})</div>
              )) : r.outputs.map((o: any) => <div key={o.path}>{o.kind}: {o.pages} pages, {mb(o.size)}</div>)}
              {sizes?.target_mb && <div className={sizes.target_met ? "" : "text-accent2"}>Limit of {sizes.target_mb} MB: {sizes.target_met ? "reached" : "not reached"}.</div>}
              {sizes && <div className="text-muted">Images: {sizes.level_label}.</div>}
              {(sizes?.warnings || []).filter((w: string) => w !== r.size_note).map((w: string, i: number) => <div key={i} className="text-accent2">{w}</div>)}
              {r.size_note && <div className="text-accent2">{r.size_note}</div>}
              <div className="text-muted break-all">Saved in {r.folder}</div>
              {r.export_note && <div className="text-accent2">{r.export_note}</div>}
              {r.indesign && <div>InDesign: {r.indesign.indd ? "INDD made" : r.indesign.indd_error || ""}{r.indesign.idml ? ", IDML written" : ""}{r.indesign.indd_check?.links_not_ok?.length ? " (links to check)" : ""}</div>}
              <div className="flex gap-2 pt-1">
                {r.export_ids?.[0] && <button className="btn" onClick={() => api.post(`/pf/exports/${r.export_ids[0]}/reveal`).catch(fail)}>Show in Finder</button>}
                <a className="btn" href={href("portfolio/exports")}>Export History</a>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
