// CV & Resume Builder: Templates (your own Word files), Saved Versions and Export.
import { useState } from "react";
import { api } from "../../api";
import { href, nav, useApp } from "../../store";
import { useLoad } from "../../ui";
import { PfHead, Sec } from "../portfolio/pfui";
import type { CvStatus, DocRow, ExportRow } from "./cvapi";

interface Tpl {
  id: number; name: string; kind: string; family: string; status: string; source_path: string; source_mtime: string; also_at: string[];
  reference_pdf: string; note: string; info: { headings?: { text: string; key: string | null }[]; page_twips?: number[] }; copy_ok: boolean; source_exists: boolean;
}

const FAMILY: Record<string, string> = { line: "CV layout: one line per entry ('date – title, details')", block: "Resume layout: organisation and dates, title, bullets", unsupported: "Kept, not filled automatically" };

export function Templates({ st }: { st: CvStatus }) {
  const { fail, toast, prompt } = useApp();
  const t = useLoad(() => api.get<{ items: Tpl[]; defaults: Record<string, { template_id: number | null; how: string }>; word: { installed: boolean; folder: string; note: string } }>("/cv/templates"), []);
  const [busy, setBusy] = useState(false);
  const [wc, setWc] = useState<{ ok: boolean; detail: string } | "running" | null>(null);
  const checkWord = async () => {
    setWc("running");
    try { setWc(await api.post<{ ok: boolean; detail: string }>("/cv/word-check", {})); }
    catch (e: any) { setWc({ ok: false, detail: e?.message || String(e) }); }
  };
  const discover = async () => {
    setBusy(true);
    try { const r = await api.post<{ added: number[]; known: number }>("/cv/templates/discover", {}); toast(`${r.added.length} new Word file(s) registered, ${r.known} already known. Originals were only read.`, "ok"); t.reload(); }
    catch (e) { fail(e); } finally { setBusy(false); }
  };
  const addFile = async () => {
    const p = await prompt({ title: "Register a Word file as a template", label: "Full path of the .docx (a copy is kept; the file itself is never changed)", confirm: "Register" });
    if (!p) return;
    try { await api.post("/cv/templates", { path: p.trim() }); t.reload(); } catch (e) { fail(e); }
  };
  const setDefault = async (tid: number, kind: string) => {
    try { await api.patch(`/cv/templates/${tid}`, { default_for: [kind] }); t.reload(); } catch (e) { fail(e); }
  };
  const archive = async (tid: number) => { try { await api.patch(`/cv/templates/${tid}`, { archive: true }); t.reload(); } catch (e) { fail(e); } };
  const items = t.data?.items || [];
  const name = (id: number | null) => items.find((x) => x.id === id)?.name || "none";
  return (
    <div className="flex-1 overflow-auto">
      <PfHead title="Templates" sub="Your own Word CVs and resumes. A copy of each is filled; the design is never changed and the originals are never written."
        primary={<button className="btn-primary" disabled={busy} onClick={discover}>Find my Word CVs and resumes</button>}
        more={[{ label: "Register another .docx…", onClick: addFile }]} />
      <div className="px-8 py-5 max-w-[1150px]">
        <Sec title="Default template for each kind of document" />
        <dl className="mb-6">
          {Object.entries(st.kinds).map(([k, label]) => (
            <div key={k} className="grid grid-cols-[220px_1fr] gap-4 py-1.5 border-b border-line">
              <dt className="text-muted">{label}</dt>
              <dd>{name(t.data?.defaults[k]?.template_id ?? null)} <span className="label">{t.data?.defaults[k]?.how === "chosen" ? "chosen" : "automatic: newest of its kind"}</span></dd>
            </div>
          ))}
        </dl>
        {t.data && !t.data.word.installed && <p className="text-accent2 mb-4">Microsoft Word is not installed: Word files can be made, PDFs cannot.</p>}
        {t.data?.word.installed && <p className="text-muted mb-4">PDFs are made by Microsoft Word itself from the Word file. Word works in {t.data.word.folder}; if it asks for 'Grant File Access', choose the ResearchWorkspace folder once.{" "}
          <button className="underline" disabled={wc === "running"} onClick={checkWord}>{wc === "running" ? "Asking Word…" : "Check Word now"}</button></p>}
        {wc && wc !== "running" && <p className={"mb-4 " + (wc.ok ? "text-ink" : "text-accent2")}>{wc.ok ? "Word works: " : ""}{wc.detail}</p>}
        <Sec title={`Registered Word files (${items.length})`} />
        <ul>
          {items.map((x) => (
            <li key={x.id} className="py-3 border-b border-line">
              <div className="flex items-baseline gap-3 flex-wrap">
                <span className="font-medium">{x.name}</span>
                <span className="label">{x.kind} · {x.source_mtime.slice(0, 10)}</span>
                <span className={"chip " + (x.status === "ready" ? "text-ink" : "")}>{x.status === "ready" ? "usable" : "not usable automatically"}</span>
                {!x.copy_ok && <span className="chip text-accent2 border-accent2">copy missing</span>}
                <span className="flex-1" />
                <a className="pf-link" href={`/api/cv/templates/${x.id}/original`} target="_blank" rel="noreferrer">Copy (.docx)</a>
                {x.reference_pdf && <a className="pf-link" href={`/api/cv/templates/${x.id}/reference`} target="_blank" rel="noreferrer">Your PDF</a>}
                {x.status === "ready" && (
                  <select className="input w-auto h-6" value="" aria-label="Make default for" onChange={(e) => e.target.value && setDefault(x.id, e.target.value)}>
                    <option value="">Make default for…</option>{Object.entries(st.kinds).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                )}
                <button className="pf-link" onClick={() => archive(x.id)}>Hide</button>
              </div>
              <div className="text-muted text-[12px] mt-0.5 break-all">{x.source_path}{x.also_at.length ? ` (also ${x.also_at.length} identical cop${x.also_at.length === 1 ? "y" : "ies"})` : ""}</div>
              <div className="text-[12px] mt-0.5">{FAMILY[x.family]}{x.note ? `: ${x.note}` : ""}</div>
              {x.info.headings && x.status === "ready" && <div className="text-[12px] text-muted mt-0.5">Sections: {x.info.headings.map((h) => h.text).join(" · ")}</div>}
            </li>
          ))}
        </ul>
        <div className="mt-8">
          <Sec title="App designs" />
          <p className="text-muted mt-2 max-w-[760px]">Four designs made by the app before you asked to keep your own ({Object.values(st.templates).join(", ")}). They are not used unless you pick one in the Builder (Layout, Design).</p>
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ Saved Versions

interface Cmp { a: string; b: string; only_a: { id: number; section: string; title: string }[]; only_b: { id: number; section: string; title: string }[];
  worded: { id: number; title: string; a: Record<string, any>; b: Record<string, any> }[]; settings: { key: string; a: any; b: any }[]; sections_a: string[]; sections_b: string[] }

export function Versions({ st }: { st: CvStatus }) {
  const { fail, confirm, prompt, toast } = useApp();
  const docs = useLoad(() => api.get<DocRow[]>("/cv/docs"), []);
  const [pick, setPick] = useState<string[]>([]);
  const [cmp, setCmp] = useState<Cmp | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const revs = useLoad(() => open ? api.get<{ revisions: { id: number; ts: string; name: string; auto: number }[] }>(`/cv/docs/${open}`) : Promise.resolve(null), [open]);
  const act = async (id: number, what: string, body: object = {}) => {
    try { await api.post(`/cv/docs/${id}/${what}`, body); docs.reload(); revs.reload(); } catch (e) { fail(e); }
  };
  const del = async (d: DocRow) => {
    if (!(await confirm({ title: `Delete '${d.name}'?`, body: "The version and its revisions leave the list. Exported files stay in the Exports folder.", confirm: "Delete", danger: true }))) return;
    act(d.id, "delete");
  };
  const dup = async (d: DocRow) => {
    const n = await prompt({ title: "Duplicate", label: "Name of the new version (e.g. Academic CV 2027, Practice resume)", value: d.name + " copy", confirm: "Duplicate" });
    if (n) act(d.id, "duplicate", { name: n });
  };
  const compare = async () => {
    try { setCmp(await api.get<Cmp>(`/cv/compare?a=${pick[0]}&b=${pick[1]}`)); } catch (e) { fail(e); }
  };
  const restore = async (rid: number) => {
    if (!(await confirm({ title: "Restore this revision?", body: "The current state is kept as a revision first.", confirm: "Restore" }))) return;
    try { await api.post(`/cv/revisions/${rid}/restore`, {}); toast("Restored.", "ok"); revs.reload(); docs.reload(); } catch (e) { fail(e); }
  };
  const rows = docs.data || [];
  return (
    <div className="flex-1 flex min-h-0">
      <div className="flex-1 overflow-auto">
        <PfHead title="Saved Versions" sub="Each version keeps its own selection, wording, layout, target, date and revisions."
          primary={<button className="btn-primary" disabled={pick.length !== 2} onClick={compare}>Compare the two chosen</button>} />
        <table className="mx-8 my-4 w-[calc(100%-4rem)] max-w-[1150px] text-[12.5px]">
          <thead><tr className="text-left border-b border-ink"><th className="w-6" /><th className="label py-1">Version</th><th className="label">Kind</th><th className="label">Target</th><th className="label">State</th><th className="label">Changed</th><th className="label">Master changes</th><th /></tr></thead>
          <tbody>
            {rows.map((d) => (
              <tr key={d.id} className={"border-b border-line align-top " + (d.status === "archived" ? "text-muted" : "")}>
                <td className="py-1.5"><input type="checkbox" aria-label={"Choose " + d.name} checked={pick.includes(String(d.id))}
                  onChange={(e) => setPick(e.target.checked ? [...pick, String(d.id)].slice(-2) : pick.filter((x) => x !== String(d.id)))} /></td>
                <td className="py-1.5"><a className="hover:underline font-medium" href={href(`cv/builder/${d.id}`)}>{d.name}</a><div className="text-muted">{d.n_entries} entries · {d.template.startsWith("docx") ? "Word template" : "app design"}</div></td>
                <td className="py-1.5">{st.kinds[d.kind]}</td>
                <td className="py-1.5">{d.target || (d.target_kind ? st.targets[d.target_kind] : "")}</td>
                <td className="py-1.5">{d.status}{d.finalized_at ? ` ${d.finalized_at.slice(0, 10)}` : ""}</td>
                <td className="py-1.5 mono text-muted">{d.updated_at.slice(0, 10)}</td>
                <td className="py-1.5">{d.needs_update.length ? <span className="text-accent2">{d.needs_update.length} {d.status === "final" ? "(not applied)" : "to review"}</span> : <span className="text-muted">none</span>}</td>
                <td className="py-1.5 text-right whitespace-nowrap space-x-2">
                  <button className="pf-link" onClick={() => setOpen(open === d.id ? null : d.id)}>Revisions ({d.n_revisions})</button>
                  <button className="pf-link" onClick={() => dup(d)}>Duplicate</button>
                  {d.status === "final" && <button className="pf-link" onClick={() => act(d.id, "reopen")}>Reopen</button>}
                  <button className="pf-link" onClick={() => act(d.id, d.status === "archived" ? "unarchive" : "archive")}>{d.status === "archived" ? "Unarchive" : "Archive"}</button>
                  <button className="pf-link text-accent2" onClick={() => del(d)}>Delete</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {cmp && (
          <div className="mx-8 mb-10 max-w-[1150px] border border-line p-4">
            <div className="flex justify-between mb-2"><Sec title={`${cmp.a}  ↔  ${cmp.b}`} className="flex-1" /><button className="pf-link ml-3" onClick={() => setCmp(null)}>Close</button></div>
            <div className="grid grid-cols-2 gap-6">
              <div><div className="label mb-1">Only in {cmp.a} ({cmp.only_a.length})</div><ul>{cmp.only_a.map((x) => <li key={x.id}>{x.title} <span className="text-muted">({x.section})</span></li>)}</ul></div>
              <div><div className="label mb-1">Only in {cmp.b} ({cmp.only_b.length})</div><ul>{cmp.only_b.map((x) => <li key={x.id}>{x.title} <span className="text-muted">({x.section})</span></li>)}</ul></div>
            </div>
            <div className="label mt-3 mb-1">Own wording that differs ({cmp.worded.length})</div>
            <ul>{cmp.worded.map((w) => <li key={w.id}>{w.title}: <span className="text-muted">{Object.keys({ ...w.a, ...w.b }).join(", ")}</span></li>)}</ul>
            <div className="label mt-3 mb-1">Section order</div>
            <div className="text-muted">{cmp.sections_a.join(" · ")}<br />{cmp.sections_b.join(" · ")}</div>
            <div className="label mt-3 mb-1">Settings that differ ({cmp.settings.length})</div>
            <ul className="mono text-[11px]">{cmp.settings.map((x) => <li key={x.key}>{x.key}: {JSON.stringify(x.a)} → {JSON.stringify(x.b)}</li>)}</ul>
          </div>
        )}
      </div>
      {open && (
        <aside className="w-[340px] shrink-0 border-l border-line overflow-auto p-4 text-[12.5px]">
          <div className="flex justify-between mb-2"><span className="label">Revisions</span><button className="pf-link" onClick={() => setOpen(null)}>Close</button></div>
          <button className="btn mb-3" onClick={async () => { const n = await prompt({ title: "Save a revision", label: "Name", confirm: "Save" }); if (n) act(open, "revision", { name: n }); }}>Save a revision now</button>
          <ul>{(revs.data?.revisions || []).map((r) => (
            <li key={r.id} className="py-1 border-b border-line flex justify-between gap-2"><span><span className="mono text-muted">{r.ts.slice(0, 16).replace("T", " ")}</span> {r.name}</span>
              <span className="whitespace-nowrap"><button className="pf-link" onClick={() => { setPick([String(open), "r" + r.id]); api.get<Cmp>(`/cv/compare?a=${open}&b=r${r.id}`).then(setCmp).catch(fail); }}>Compare</button> <button className="pf-link" onClick={() => restore(r.id)}>Restore</button></span></li>
          ))}</ul>
        </aside>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ Export

const KINDS: [string, string][] = [["pdf", "PDF (high quality)"], ["pdf_small", "PDF (compressed)"], ["docx", "Word (.docx)"], ["txt", "Plain text"], ["pdf_ai", "PDF for Illustrator (one file per page)"]];

export function ExportPage({ st }: { st: CvStatus }) {
  const { route, fail, toast } = useApp();
  const docs = useLoad(() => api.get<DocRow[]>("/cv/docs"), []);
  const docId = Number(route.query.doc) || docs.data?.[0]?.id || 0;
  const ex = useLoad(() => api.get<{ items: ExportRow[]; total: number }>(`/cv/exports${docId ? "?doc=" + docId : ""}`), [docId]);
  const pfs = useLoad(() => api.get<{ id: number; name: string; last_export: { id: number; created_at: string; exists: boolean } | null }[]>("/cv/portfolios"), []);
  const [kinds, setKinds] = useState<string[]>(["pdf", "docx", "txt"]);
  const [busy, setBusy] = useState(false);
  const [pf, setPf] = useState<number | "">("");
  const doc = (docs.data || []).find((d) => d.id === docId);
  const run = async () => {
    setBusy(true);
    try {
      const r = await api.post<{ results: { kind: string; checks: { ok: boolean } }[] }>(`/cv/docs/${docId}/export`, { kinds });
      const bad = r.results.filter((x) => !x.checks.ok).length;
      toast(bad ? `${r.results.length} file(s) written; ${bad} with a failed check (see below).` : `${r.results.length} file(s) written and checked.`, bad ? "warn" : "ok");
      ex.reload();
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const toPf = async () => {
    setBusy(true);
    try {
      const r = await api.post<{ extra: { id: number }; placed_in: number | null }>(`/cv/docs/${docId}/to-portfolio`, { portfolio_id: pf || null, name: "CV" });
      toast(r.placed_in ? "Added to Additional Pages and placed in the portfolio (before the back cover)." : "Added to Portfolio Studio, Pages & Templates (category CV).", "ok");
      ex.reload();
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const pack = async () => {
    setBusy(true);
    try { const r = await api.post<{ folder: string }>(`/cv/docs/${docId}/package`, { portfolio_id: pf || null }); toast("Package written: " + r.folder, "ok"); ex.reload(); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  return (
    <div className="flex-1 overflow-auto">
      <PfHead title="Export" sub="Every file is checked after it is written: pages and paper size, fonts embedded, text and reading order, links." />
      <div className="px-8 py-5 max-w-[1150px] grid grid-cols-[360px_1fr] gap-10">
        <div>
          <label className="block mb-3"><span className="label">Document</span>
            <select className="input" value={docId} onChange={(e) => nav("cv/export", { doc: e.target.value }, true)}>
              {(docs.data || []).filter((d) => d.status !== "archived").map((d) => <option key={d.id} value={d.id}>{d.name} ({d.status})</option>)}
            </select></label>
          {doc && <p className="text-muted mb-3">{st.kinds[doc.kind]} · {doc.template.startsWith("docx") ? "your Word template: the .docx is made first, the PDF by Word from it" : "app design"}</p>}
          <div className="label mb-1">Formats</div>
          {KINDS.map(([k, l]) => <label key={k} className="flex items-center gap-2 py-0.5"><input type="checkbox" checked={kinds.includes(k)} onChange={(e) => setKinds(e.target.checked ? [...kinds, k] : kinds.filter((x) => x !== k))} />{l}</label>)}
          <button className="btn-primary mt-3" disabled={busy || !docId || !kinds.length} onClick={run}>{busy ? "Working…" : "Export and check"}</button>
          <div className="mt-8">
            <Sec title="Portfolio" />
            <label className="block mt-2 mb-2"><span className="label">Portfolio</span>
              <select className="input" value={pf} onChange={(e) => setPf(e.target.value ? +e.target.value : "")}>
                <option value="">(only add to the page library)</option>
                {(pfs.data || []).map((p) => <option key={p.id} value={p.id}>{p.name}{p.last_export ? "" : " (no PDF export yet)"}</option>)}
              </select></label>
            <div className="flex gap-2 flex-wrap">
              <button className="btn" disabled={busy || !docId || !st.atlas} onClick={toPf}>Insert CV into portfolio</button>
              <button className="btn" disabled={busy || !docId} onClick={pack}>CV and portfolio package</button>
            </div>
            <p className="text-muted mt-2">The CV PDF becomes an Additional Page (category CV) in Portfolio Studio. The package is a folder with the CV (PDF, Word, text), the portfolio's latest PDF export and a manifest.</p>
          </div>
        </div>
        <div>
          <Sec title={`Exports${doc ? " of " + doc.name : ""}`} right={<span className="label">{ex.data ? `${ex.data.items.length} of ${ex.data.total}` : ""}</span>} />
          <ul>
            {(ex.data?.items || []).map((x) => (
              <li key={x.id} className="py-2 border-b border-line">
                <div className="flex items-baseline gap-3">
                  <span className={"chip " + (x.checks.ok === false ? "text-accent2 border-accent2" : "text-ink")}>{x.checks.ok === false ? "check failed" : "checked"}</span>
                  <span className="font-medium">{x.label}</span><span className="mono text-muted">{x.created_at.slice(0, 16).replace("T", " ")}</span>
                  {x.pages != null && <span className="text-muted">{x.pages} p.</span>}
                  <span className="flex-1" />
                  {x.exists && x.kind !== "package" && <a className="pf-link" href={`/api/cv/exports/${x.id}/file`} target="_blank" rel="noreferrer">Open</a>}
                  <button className="pf-link" onClick={() => api.post(`/cv/exports/${x.id}/reveal`, {}).catch(fail)}>Show in Finder</button>
                </div>
                <ul className="mt-1">{(x.checks.checks || []).map((c, i) => <li key={i} className={"text-[12px] " + (c.ok ? "text-muted" : "text-accent2")}>{c.ok ? "✓" : "✗"} {c.check}: {c.detail}</li>)}</ul>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
