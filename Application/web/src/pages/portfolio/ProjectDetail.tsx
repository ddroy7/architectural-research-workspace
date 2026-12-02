// Portfolio Studio, one project. A collapsible sidebar of sections; "Pages & Preview" opens first with the pages of a
// presentation version large. Information, sources, Illustrator files, versions, page choices, footer cleanup,
// linked files and history each have their own section; rarely used options sit under "Advanced".
import { useEffect, useState } from "react";
import { api, type ApiError } from "../../api";
import { href, nav, useApp, useUi } from "../../store";
import { copyText, Icon, IconBtn, Inline, Menu, Modal, useFieldSave, UNSAVED_CLS } from "../../ui";
import { bytes, CONTEXTS, fileUrl, Marker, PageImg, type PageSel, type PfFile, type PfProject, type PfVersion, SourceBadge, STATE_LABEL, useSelection, years } from "./pf";
import { PageViewer, type ViewerPage } from "./PageViewer";
import { LibraryPanel } from "./Library";

function Row({ label, src, children }: { label: string; src?: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[120px_1fr] gap-3 py-1.5 border-b border-line items-center">
      <div className="label">{label}{src === "import" && <span className="ml-1 normal-case tracking-normal text-[9.5px]" title="Value from the spreadsheet">· sheet</span>}{src === "manual" && <span className="ml-1 normal-case tracking-normal text-[9.5px]" title="Edited in the application">· edited</span>}</div>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

function YearInput({ value, onSave, label }: { value: number | null; onSave: (v: string) => unknown; label: string }) {
  const f = useFieldSave(value == null ? "" : String(value), onSave);
  return <input aria-label={label} className={"input !w-20 font-mono" + (f.bad ? UNSAVED_CLS : "")} inputMode="numeric" {...f.props} />;
}

const SECTIONS: [string, string][] = [["pages", "Pages & Preview"], ["versions", "Presentation Versions"], ["library", "Portfolio Library"], ["folders", "Source Folders"],
  ["illustrator", "Illustrator Files"], ["info", "Project Information"], ["manage", "Page Management"], ["footer", "Footer Cleanup"],
  ["assets", "Linked Assets"], ["history", "Version History"]];

export default function ProjectDetail({ id }: { id: number }) {
  const { fail, confirm, toast } = useApp();
  const [p, setP] = useState<PfProject | null>(null);
  const [err, setErr] = useState("");
  const [picker, setPicker] = useState<PfVersion | null>(null);
  const [section, setSection] = useState("pages");
  const [side, setSide] = useUi<boolean>("pfProjectSide", true);
  const load = () => api.get<PfProject>(`/pf/projects/${id}`).then(setP).catch((e) => setErr(e.message));
  useEffect(() => { load(); setSection("pages"); }, [id]);
  if (err) return <div className="p-8 text-accent2">{err} · <a className="underline" href={href("portfolio/library")}>Back to the library</a></div>;
  if (!p) return <div className="p-8 text-muted">Loading…</div>;
  const patch = (b: Record<string, unknown>) => api.patch<PfProject>(`/pf/projects/${id}`, b).then(setP).catch(fail);
  const src = (k: string) => p.meta_source[k];

  const del = async () => {
    const used = p.used_in?.length ? `It is used in: ${p.used_in.map((u) => u.name).join(", ")}.` : "";
    if (!(await confirm({ title: `Move ${p.atlas_id} ${p.name} to the trash?`, body: `${used} Linked original files are never deleted. You can restore the project from the trash.`, confirm: "Move to trash", danger: true }))) return;
    api.del(`/pf/projects/${id}?confirm=1`).then(() => nav("portfolio/library")).catch(fail);
  };
  const choose = () => api.post<{ path: string | null }>("/pf/files/choose").then((r) => r.path).catch((e) => { fail(e); return null; });
  const files = p.files || [], versions = p.versions || [];
  const counts: Record<string, string> = {
    pages: String(versions.filter((v) => v.file_id).length ? (versions.find((v) => v.recommended) || versions[0])?.pages?.length ?? files.find((f) => f.id === (versions.find((v) => v.recommended) || versions[0])?.file_id)?.page_count ?? "" : ""),
    versions: String(versions.length), folders: String([p.source_folder?.folder, ...(p.source_folder?.also || [])].filter(Boolean).length),
    illustrator: String(files.filter((f) => f.ext === "ai").length), footer: String(versions.filter((v) => v.clean).length),
    assets: String(files.length), manage: String(p.used_in?.length || 0),
  };

  return (
    <div className="flex-1 flex flex-col min-h-0 min-w-0">
      <header className="px-6 pt-4 pb-3 border-b border-line flex items-end gap-3">
        <div className="min-w-0 flex-1">
          <div className="label mb-1"><a href={href("portfolio/library")} className="hover:underline">Project Library</a> · <span className="font-mono">{p.atlas_id}</span> · {years(p)} · {p.typology || "—"}</div>
          <div className="flex items-center gap-2"><Marker p={p} /><Inline className="h-serif text-[24px] leading-tight" label="Project name" value={p.name} onSave={(v) => v.trim() ? patch({ name: v.trim() }) : false} />
            <SourceBadge src={p.sources} />{p.status === "archived" && <span className="chip">archived</span>}</div>
        </div>
        <SelectToggle aid={p.atlas_id} />
        <Menu button={<>More ▾</>} align="right" title="More actions" items={[
          { label: "Duplicate project", onClick: () => api.post<PfProject>(`/pf/projects/${id}/duplicate`).then((d) => { toast(`Duplicated as ${d.atlas_id}`); nav("portfolio/library/" + d.id); }).catch(fail) },
          { label: p.status === "archived" ? "Restore from archive" : "Archive", onClick: () => patch({ status: p.status === "archived" ? "active" : "archived" }) },
          { sep: true, label: "" },
          { label: "Move to trash…", danger: true, onClick: del },
        ]} />
      </header>
      <div className="flex-1 flex min-h-0">
        {side ? (
          <nav className="w-[220px] shrink-0 border-r border-line bg-paper overflow-auto" aria-label="Project sections">
            <div className="flex items-center justify-between px-3 h-9 border-b border-line"><span className="label">Sections</span><IconBtn icon="x" title="Hide the sidebar" onClick={() => setSide(false)} /></div>
            {SECTIONS.map(([k, label]) => (
              <button key={k} className={"w-full flex items-center gap-2 px-3 h-9 text-left text-[12.5px] border-b border-line/60 " + (section === k ? "bg-wash font-medium text-ink" : "hover:bg-wash/60")}
                aria-current={section === k ? "page" : undefined} onClick={() => setSection(k)}>
                <span className="flex-1">{label}</span>{counts[k] && counts[k] !== "0" && <span className="font-mono text-[10.5px] text-muted">{counts[k]}</span>}
              </button>
            ))}
          </nav>
        ) : (
          <nav className="w-10 shrink-0 border-r border-line bg-paper flex flex-col items-center py-2 gap-1" aria-label="Project sections (hidden)">
            <IconBtn icon="list" title="Show the sidebar" onClick={() => setSide(true)} />
            {SECTIONS.map(([k, label]) => <button key={k} title={label} className={"w-7 h-7 text-[10px] font-mono rounded " + (section === k ? "bg-wash text-ink" : "text-muted hover:bg-wash")} onClick={() => setSection(k)}>{label.split(/[ &]+/).filter(Boolean).map((w) => w[0]).join("").slice(0, 2)}</button>)}
          </nav>
        )}
        <main className={"flex-1 min-w-0 " + (section === "pages" ? "flex flex-col min-h-0" : "overflow-auto px-6 py-5")}>
          {section === "pages" && <PagesPreview p={p} setP={setP} go={setSection} />}
          {section === "versions" && <div className="max-w-[1100px]"><Versions p={p} setP={setP} openPicker={setPicker} patch={patch} /></div>}
          {section === "library" && <div className="max-w-[1100px]"><LibraryPanel p={p} setP={setP} /></div>}
          {section === "folders" && <div className="max-w-[900px]"><SourcePanel p={p} setP={setP} part="folders" /></div>}
          {section === "illustrator" && <div className="max-w-[900px]"><SourcePanel p={p} setP={setP} part="illustrator" /></div>}
          {section === "info" && (
            <section className="max-w-[640px]">
              <div className="label text-ink mb-1">Project information</div>
              <Row label="Years" src={src("start_year")}>
                <div className="flex items-center gap-1.5">
                  <YearInput label="Start year" value={p.start_year} onSave={(v) => patch({ start_year: v.trim() || null })} />
                  <span className="text-muted">to</span>
                  {p.ongoing ? <span className="text-muted">now</span> : <YearInput label="End year" value={p.end_year} onSave={(v) => patch({ end_year: v.trim() || null })} />}
                  <label className="flex items-center gap-1 text-[12px] ml-2"><input type="checkbox" checked={!!p.ongoing} onChange={(e) => patch({ ongoing: e.target.checked })} /> ongoing</label>
                </div>
              </Row>
              <Row label="Context" src={src("context")}>
                <select className="input" value={p.context} onChange={(e) => patch({ context: e.target.value })} aria-label="Context">
                  <option value="">—</option>
                  {CONTEXTS.map(([n]) => <option key={n}>{n}</option>)}
                  {p.context && !CONTEXTS.some(([n]) => n === p.context) && <option>{p.context}</option>}
                </select>
              </Row>
              <Row label="Contribution" src={src("contribution")}>
                <select className="input" value={p.contribution} onChange={(e) => patch({ contribution: e.target.value })} aria-label="Contribution">
                  <option value="">Not recorded</option><option value="IND">Individual</option><option value="TEAM">Team</option>
                </select>
              </Row>
              <Row label="Work type" src={src("work_type")}><Inline label="Work type" value={p.work_type} onSave={(v) => patch({ work_type: v })} placeholder="—" /></Row>
              <Row label="Typology" src={src("typology")}><Inline label="Typology" value={p.typology} onSave={(v) => patch({ typology: v })} placeholder="—" /></Row>
              <Row label="Description"><Inline multiline label="Description" value={p.description} onSave={(v) => patch({ description: v })} placeholder="A few lines about the project" /></Row>
              <details className="mt-3"><summary className="cursor-pointer label">Advanced</summary>
                <Row label="Second context" src={src("context2")}><Inline label="Second context" value={p.context2} onSave={(v) => patch({ context2: v })} placeholder="—" /></Row>
                <Row label="Leadership" src={src("leadership")}><Inline label="Leadership" value={p.leadership} onSave={(v) => patch({ leadership: v })} placeholder="e.g. Team lead" /></Row>
                <Row label="Organization" src={src("organization")}><Inline label="Organization" value={p.organization} onSave={(v) => patch({ organization: v })} placeholder="—" /></Row>
                <Row label="Featured" src={src("featured")}>
                  <select className="input" value={p.featured} onChange={(e) => patch({ featured: e.target.value })} aria-label="Featured">
                    <option value="pending">Not decided</option><option value="yes">Yes</option><option value="no">No</option>
                  </select>
                </Row>
                <Row label="Tags"><Inline label="Tags" value={p.tags.join(", ")} onSave={(v) => patch({ tags: v.split(",") })} placeholder="comma separated" /></Row>
                <Row label="Notes"><Inline multiline label="Notes" value={p.notes} onSave={(v) => patch({ notes: v })} placeholder="—" /></Row>
                {p.source_ref && <Row label="Older reference"><span className="text-muted text-[12px]">{p.source_ref}</span></Row>}
              </details>
              <p className="text-muted text-[11px] mt-2">"sheet" = value from the Project Atlas spreadsheet, "edited" = changed here. A later import never overwrites an edited value without showing it first.</p>
            </section>
          )}
          {section === "manage" && <PageManagement p={p} setP={setP} openPicker={setPicker} />}
          {section === "footer" && <FooterCleanup p={p} />}
          {section === "assets" && <div className="max-w-[1000px]"><Files p={p} setP={setP} choose={choose} /></div>}
          {section === "history" && <VersionHistory p={p} />}
        </main>
      </div>
      {picker && <PagePicker p={p} v={picker} onClose={() => setPicker(null)} onSaved={(np) => { setP(np); setPicker(null); }} />}
    </div>
  );
}

/** The pages of one presentation version, large, with every version one click away. */
function PagesPreview({ p, setP, go }: { p: PfProject; setP: (p: PfProject) => void; go: (s: string) => void }) {
  const files = p.files || [];
  const pdfVersions = (p.versions || []).filter((v) => { const f = files.find((x) => x.id === v.file_id); return f && f.ext === "pdf"; });
  const first = pdfVersions.find((v) => v.recommended) || pdfVersions[0];
  const [vid, setVid] = useState<number | null>(first?.id ?? null);
  const [idx, setIdx] = useState(0);
  const v = pdfVersions.find((x) => x.id === vid) || first;
  useEffect(() => { setIdx(0); }, [v?.id]);
  if (!v) {
    const ais = files.filter((f) => f.ext === "ai");
    return (
      <div className="overflow-auto px-6 py-5 max-w-[900px]">
        <div className="label text-ink mb-1">Pages & Preview</div>
        {ais.length > 0
          ? <><p className="mb-3">This project has Illustrator files but no PDF yet. Show the artboards, choose them and generate the PDF; it becomes a version and its pages appear here.</p><SourcePanel p={p} setP={setP} part="illustrator" /></>
          : <p className="text-muted">No PDF yet. Link the project folder (<button className="underline" onClick={() => go("folders")}>Source Folders</button>) or add a PDF (<button className="underline" onClick={() => go("assets")}>Linked Assets</button>).</p>}
      </div>
    );
  }
  const f = files.find((x) => x.id === v.file_id)!;
  const sel: PageSel[] = v.pages || Array.from({ length: f.page_count || 0 }, (_, i) => ({ page: i, rotate: 0 as const }));
  const url = fileUrl(f.id, v.id, v.approved_sha256);
  const pages: ViewerPage[] = sel.map((s, i) => ({ key: `${v.id}:${i}`, url, page: s.page, rotate: s.rotate, split: s.split,
    title: `${p.atlas_id} ${p.name} · ${v.name}`, source: `Page ${i + 1} of ${sel.length} in this version · page ${s.page + 1} of ${f.filename}${s.split ? ` (${s.split} half)` : ""}${f.page_sizes[s.page] ? ` · ${f.page_sizes[s.page][0]} × ${f.page_sizes[s.page][1]} mm` : ""}`,
    assigned: `p. ${s.page + 1}` }));
  return (
    <>
      <div className="flex items-center gap-2 px-4 py-2 border-b border-line flex-wrap">
        <span className="label">Version</span>
        <div className="flex gap-1 flex-wrap" role="tablist" aria-label="Presentation versions">
          {pdfVersions.map((x) => {
            const xf = files.find((y) => y.id === x.file_id);
            return <button key={x.id} role="tab" aria-selected={x.id === v.id} title={`${x.source_label || ""} · ${xf?.filename || ""}`}
              className={"h-7 px-2 border rounded text-[12px] max-w-[280px] truncate " + (x.id === v.id ? "border-ink bg-ink text-paper" : "border-line hover:bg-wash")} onClick={() => setVid(x.id)}>
              {x.recommended ? "★ " : ""}{x.name}<span className="opacity-70"> · {x.pages ? x.pages.length : xf?.page_count} p.</span></button>;
          })}
        </div>
        <span className="flex-1" />
        <span className="text-[12px] text-muted">{sel.length} page{sel.length === 1 ? "" : "s"} · {f.filename}{v.state !== "ok" ? ` · ${STATE_LABEL[v.state]}` : ""}</span>
      </div>
      <div className="flex-1 min-h-0">
        {pages.length ? <PageViewer inline pages={pages} index={Math.min(idx, pages.length - 1)} onIndex={setIdx} />
          : <p className="p-6 text-muted">This version has no pages.</p>}
      </div>
    </>
  );
}

/** Which pages each version uses (for every portfolio that uses the version) and where portfolios change them for themselves. */
function PageManagement({ p, setP, openPicker }: { p: PfProject; setP: (p: PfProject) => void; openPicker: (v: PfVersion) => void }) {
  const [maskFor, setMaskFor] = useState<PfVersion | null>(null);
  const files = p.files || [];
  return (
    <div className="max-w-[900px]">
      <div className="label text-ink mb-1">Page management</div>
      <p className="text-[12.5px] mb-3">The pages chosen here belong to the version, so every portfolio that uses it gets them. To leave out or reorder pages in one portfolio only, open that portfolio and remove pages there; the version stays as it is.</p>
      {(p.versions || []).map((v) => {
        const f = files.find((x) => x.id === v.file_id);
        const masked = (v.pages || []).filter((x: any) => x.masks?.length).length;
        return (
          <div key={v.id} className="flex items-center gap-2 py-2 border-b border-line text-[12.5px] flex-wrap">
            <span className="flex-1 min-w-[200px]"><span className="font-medium">{v.name}</span><span className="text-muted"> · {f ? f.filename : "no file"}</span></span>
            <span className="text-muted">{v.pages ? `${v.pages.length} of ${f?.page_count ?? "?"} pages` : `all ${f?.page_count ?? 0} pages`}</span>
            <button className="btn" disabled={!f || f.ext !== "pdf"} onClick={() => openPicker(v)}>Choose pages…</button>
            <button className="btn" disabled={!f || f.ext !== "pdf"} title="Hide page numbers printed in this PDF (the file is not changed)" onClick={() => setMaskFor(v)}>Printed numbers{masked ? ` · ${masked} masked` : ""}</button>
          </div>
        );
      })}
      {maskFor && <MaskTool v={(p.versions || []).find((x) => x.id === maskFor.id) || maskFor} f={files.find((x) => x.id === maskFor.file_id)!} onClose={() => setMaskFor(null)} onSaved={setP} />}
      <div className="label text-ink mt-5 mb-1">Used in portfolios</div>
      {(p.used_in || []).length === 0 && <p className="text-muted">Not used in a portfolio yet.</p>}
      {(p.used_in || []).map((u) => <div key={u.id} className="flex items-center gap-2 py-1 border-b border-line text-[12.5px]"><span className="flex-1">{u.name}</span><a className="btn" href={href("portfolio/portfolios/" + u.id)}>Open builder</a></div>)}
    </div>
  );
}

/** Versions made from Illustrator files with the old portfolio footer removed: what was removed, what was kept, checks. */
function FooterCleanup({ p }: { p: PfProject }) {
  const cleaned = (p.versions || []).filter((v) => v.clean);
  return (
    <div className="max-w-[900px]">
      <div className="label text-ink mb-1">Footer cleanup</div>
      <p className="text-[12.5px] mb-3">Old portfolio footers (signature, page numbers, category lines) are removed in a working copy before the PDF is made. The Illustrator files themselves are never changed.</p>
      {cleaned.length === 0 && <p className="text-muted">No cleaned PDF for this project. Clean PDFs are made in <a className="underline" href={href("portfolio/sources")}>Project Sources</a>.</p>}
      {cleaned.map((v) => {
        const c = v.clean!;
        return (
          <div key={v.id} className="border border-line p-3 mb-3 text-[12.5px]">
            <div className="flex items-center gap-2 mb-1 flex-wrap">
              <span className="font-medium flex-1">{v.name}</span>
              {v.recommended && <span className="chip">★ Recommended</span>}
              <span className={"chip " + (c.status === "review" ? "text-accent2" : "")}>{c.status === "cleaned" ? `footer removed (${c.removed} items)` : c.status === "review" ? "to review" : "no old footer"}</span>
              {c.outdated && <span className="chip text-accent2">source changed</span>}
            </div>
            <div className="text-muted">From <span className="text-ink">{c.source.split("/").pop()}</span>, artboards {c.artboards.join(", ")} · {c.pages} pages · made {c.generated_at.slice(0, 10)}</div>
            {(() => { const f = (p.files || []).find((x) => x.id === v.file_id); if (!f) return null;
              const inGenerated = (f.abs_path || "").includes("/Portfolio Studio/generated/");
              return <div className="flex items-center gap-2 mt-1"><span className="flex-1 min-w-0 truncate" title={f.abs_path}>PDF: <span className="text-ink">{f.filename}</span>
                <span className="text-muted"> · {inGenerated ? "in Portfolio Studio, moved to the project folder shortly" : `in ${folderOf(f.abs_path)}`}</span></span>
                {f.available ? <PathActions path={f.abs_path} fileId={f.id} /> : null}</div>; })()}
            {c.kept_near_bottom?.length > 0 && <div className="mt-1">Kept near the bottom: {c.kept_near_bottom.length} item(s)</div>}
            {c.warnings.length > 0 && <ul className="mt-1 text-accent2 list-disc pl-5">{c.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>}
            {c.fonts_missing.length > 0 && <div className="mt-1 text-accent2">Fonts missing: {c.fonts_missing.join(", ")}</div>}
            <details className="mt-1"><summary className="cursor-pointer text-muted">Advanced</summary>
              <div className="font-mono text-[11px] text-muted break-all mt-1">{c.source}<br />SHA-256 {c.sha256}{c.source_modified ? <><br />source changed {c.source_modified}</> : null}</div></details>
          </div>
        );
      })}
      {cleaned.length > 0 && <a className="btn" href={href("portfolio/sources")}>Review in Project Sources</a>}
    </div>
  );
}

/** The history of every version in one list. */
function VersionHistory({ p }: { p: PfProject }) {
  const { fail } = useApp();
  const [rows, setRows] = useState<{ v: string; ts: string; event: string }[] | null>(null);
  useEffect(() => {
    Promise.all((p.versions || []).map((v) => api.get<any[]>(`/pf/versions/${v.id}/history`).then((h) => h.map((x) => ({ v: v.name, ts: x.ts, event: x.event })))))
      .then((all) => setRows(all.flat().sort((a, b) => b.ts.localeCompare(a.ts)))).catch(fail);
  }, [p.id, p.updated_at, (p.versions || []).length]);
  return (
    <div className="max-w-[900px]">
      <div className="label text-ink mb-1">Version history</div>
      {rows === null && <p className="text-muted">Loading…</p>}
      {rows?.length === 0 && <p className="text-muted">No history yet.</p>}
      {rows?.map((r, i) => <div key={i} className="grid grid-cols-[150px_220px_1fr] gap-2 py-1 border-b border-line text-[12px]"><span className="font-mono text-muted">{r.ts.replace("T", " ").slice(0, 16)}</span><span className="truncate">{r.v}</span><span>{r.event}</span></div>)}
    </div>
  );
}

/** Show in Finder, open, copy the path: for files and folders, so long paths need not be read. */
function PathActions({ path, fileId }: { path: string; fileId?: number }) {
  const { fail, toast } = useApp();
  return (
    <span className="flex items-center gap-0.5 shrink-0">
      <button className="btn-ghost !h-6 !px-1.5 text-[11px]" title="Show in Finder" onClick={() => (fileId ? api.post(`/pf/files/${fileId}/reveal`) : api.post("/pf/reveal-path", { path })).catch(fail)}>Finder</button>
      {fileId && <button className="btn-ghost !h-6 !px-1.5 text-[11px]" title="Open in its application" onClick={() => api.post(`/pf/files/${fileId}/open`).catch(fail)}>Open</button>}
      <button className="btn-ghost !h-6 !px-1.5 text-[11px]" title={path} onClick={() => copyText(path).then((ok) => toast(ok ? "Path copied" : "Could not copy", ok ? "info" : "warn"))}>Copy path</button>
    </span>
  );
}

function Files({ p, setP, choose }: { p: PfProject; setP: (p: PfProject) => void; choose: () => Promise<string | null> }) {
  const { fail, confirm, prompt, toast } = useApp();
  const [path, setPath] = useState("");
  const [mode, setMode] = useState<"linked" | "managed">("linked");
  const [mkv, setMkv] = useState(true);
  const recovered = (p.versions || []).reduce((n, v) => n + (v.clean?.recovered || 0), 0);
  const add = () => api.post<PfProject>(`/pf/projects/${p.id}/files`, { path, mode, make_version: mkv, version_name: "Full presentation" })
    .then((np) => { setP(np); setPath(""); }).catch(fail);
  const relink = async (f: PfFile) => {
    const np = await prompt({ title: `Relink ${f.filename}`, label: "New full path of the file (or leave empty to choose)", value: "" });
    if (np === null) return;
    const to = np.trim() || (await choose());
    if (!to) return;
    api.post<{ project: PfProject; same_content: boolean }>(`/pf/files/${f.id}/relink`, { path: to }).then((r) => {
      setP(r.project);
      toast(r.same_content ? "Relinked. The content is the same as approved." : "Relinked. The content differs: review the versions below.", r.same_content ? "info" : "warn");
    }).catch(fail);
  };
  const remove = async (f: PfFile) => {
    try { setP(await api.del<PfProject>(`/pf/files/${f.id}`)); }
    catch (e) {
      if ((e as ApiError).status !== 409) return fail(e);
      if (await confirm({ title: "Remove this file?", body: (e as ApiError).message + " The record goes to the trash; the file on disk is not deleted.", confirm: "Remove", danger: true }))
        api.del<PfProject>(`/pf/files/${f.id}?confirm=1`).then(setP).catch(fail);
    }
  };
  return (
    <div className="mb-6">
      <div className="label text-ink mb-1">Linked assets: files of this project ({p.files!.length})</div>
      {p.files!.length === 0 && <p className="text-muted py-2">No file yet. Link the project folder (Source Folders) or add a PDF under Advanced.</p>}
      {p.files!.map((f) => (
        <div key={f.id} className={"py-2 border-b border-line " + (f.available ? "" : "bg-[rgba(200,60,40,0.05)]")}>
          <div className="flex items-center gap-2">
            <span className="font-medium truncate" title={f.abs_path}>{f.filename}</span>
            {f.source_label && <span className="chip shrink-0" title="Source kind">{f.source_label}</span>}
            {!f.available && <span className="chip text-accent2">missing</span>}
            {!!f.protected && <span className="chip">protected</span>}
            <span className="flex-1" />
            {f.available ? <PathActions path={f.abs_path} fileId={f.id} /> : null}
            {f.mode === "linked" && <button className="btn-ghost !h-6" onClick={() => relink(f)}><Icon name="link" size={12} /> Relink</button>}
            <IconBtn icon="trash" title="Remove file (the file on disk is not deleted)" onClick={() => remove(f)} />
          </div>
          <div className="text-muted text-[11px] font-mono">
            {f.mode === "managed" ? "copy in Portfolio Studio · " : ""}{folderOf(f.abs_path || f.path)}{" · "}{bytes(f.size)}{f.page_count != null && ` · ${f.page_count} pages`}{f.page_sizes[0] && ` · ${f.page_sizes[0][0]} × ${f.page_sizes[0][1]} mm`}
            {f.page_sizes.length > 1 && new Set(f.page_sizes.map((s) => s[0] + "x" + s[1])).size > 1 && " · mixed page sizes"}
            {f.mtime && ` · changed ${new Date(f.mtime * 1000).toISOString().slice(0, 10)}`}
          </div>
        </div>
      ))}
      {recovered > 0 && <p className="text-[12px] mt-2">{recovered} linked image(s) were found again for the clean PDFs (see Footer Cleanup).</p>}
      <details className="mt-3"><summary className="cursor-pointer label">Advanced: full paths and adding a file</summary>
      <div className="text-[11px] font-mono text-muted mt-1 break-all">{p.files!.map((f) => <div key={f.id}>{f.filename}: {f.mode === "managed" ? `copy in Portfolio Studio storage, from ${f.origin_path}` : f.abs_path}</div>)}</div>
      <div className="flex flex-wrap items-center gap-1.5 mt-2">
        <input className="input !w-80" placeholder="Full path of a PDF, InDesign, Illustrator, image, Word or PowerPoint file" value={path} onChange={(e) => setPath(e.target.value)} aria-label="File path" />
        <button className="btn" onClick={async () => { const c = await choose(); if (c) setPath(c); }}>Choose…</button>
        <select className="input !w-auto" value={mode} onChange={(e) => setMode(e.target.value as "linked" | "managed")} aria-label="Storage mode">
          <option value="linked">Linked: leave the file where it is</option>
          <option value="managed">Managed: copy into Portfolio Studio</option>
        </select>
        <label className="flex items-center gap-1 text-[12px]"><input type="checkbox" checked={mkv} onChange={(e) => setMkv(e.target.checked)} /> make it a version</label>
        <button className="btn-primary" disabled={!path.trim()} onClick={add}>Add file</button>
      </div>
      </details>
    </div>
  );
}

function Versions({ p, setP, openPicker, patch }: { p: PfProject; setP: (p: PfProject) => void; openPicker: (v: PfVersion) => void; patch: (b: Record<string, unknown>) => unknown }) {
  const [maskFor, setMaskFor] = useState<PfVersion | null>(null);
  const { fail, confirm, prompt } = useApp();
  const [hist, setHist] = useState<Record<number, any[]>>({});
  const pdfs = p.files!.filter((f) => f.ext === "pdf");
  const create = async () => {
    const name = await prompt({ title: "New version", label: "Name, e.g. Two-page version, Academic version", confirm: "Create" });
    if (name?.trim()) api.post<PfProject>(`/pf/projects/${p.id}/versions`, { name, file_id: pdfs[0]?.id }).then(setP).catch(fail);
  };
  const del = async (v: PfVersion) => {
    if (!(await confirm({ title: `Move the version "${v.name}" to the trash?`, confirm: "Move to trash", danger: true }))) return;
    api.del<PfProject>(`/pf/versions/${v.id}?confirm=1`).then(setP).catch(fail);
  };
  return (
    <div>
      <div className="flex items-center justify-between mb-1">
        <div className="label text-ink">Presentation versions ({p.versions!.length})</div>
        <button className="btn" onClick={create} disabled={!pdfs.length} title={pdfs.length ? "" : "Add a PDF first"}><Icon name="plus" size={12} /> New version</button>
      </div>
      {p.versions!.length === 0 && <p className="text-muted py-2">A version is a named presentation of this project (full, two pages, academic…): one PDF and the pages you choose. Portfolios use a version, never simply the newest file.</p>}
      {maskFor && <MaskTool v={p.versions!.find((x) => x.id === maskFor.id) || maskFor} f={p.files!.find((x) => x.id === maskFor.file_id)!} onClose={() => setMaskFor(null)} onSaved={setP} />}
      {p.versions!.map((v) => {
        const f = p.files!.find((x) => x.id === v.file_id);
        const pages: PageSel[] = v.pages || Array.from({ length: f?.page_count || 0 }, (_, i) => ({ page: i, rotate: 0 as const }));
        return (
          <div key={v.id} className="border border-line mb-3">
            <div className="px-2 pt-1.5"><Inline label="Version name" className="font-medium" value={v.name} onSave={(n) => n.trim() ? api.patch<PfProject>(`/pf/versions/${v.id}`, { name: n }).then(setP).catch(fail) : false} /></div>
            {v.clean && <div className="px-2 pb-1 text-[11px] text-muted" title={`SHA-256 ${v.clean.sha256}`}>
              From {v.clean.source.split("/").slice(-2).join(" / ")} (changed {v.clean.source_modified?.slice(0, 10)}), artboards {v.clean.artboards.join(", ")} · {v.clean.pages} pages, {v.clean.sizes_mm?.[0]?.join(" × ")} mm · made {v.clean.generated_at.slice(0, 10)}
              {v.clean.recovered ? ` · ${v.clean.recovered} linked images recovered` : ""}{v.clean.fonts_missing.length ? ` · fonts missing: ${v.clean.fonts_missing.join(", ")}` : ""}</div>}
            <div className="flex items-center gap-2 px-2 pb-1.5 border-b border-line flex-wrap">
              <span className={"chip " + (v.state === "ok" ? "" : "text-accent2")}>{STATE_LABEL[v.state]}</span>
              {v.source_label && <span className={"chip " + ((v.source_kind || "").startsWith("legacy") ? "text-muted" : "")} title="Where this version comes from">{v.source_label}</span>}
              {v.recommended && <span className="chip" title="Recommended version of this project">★ Recommended</span>}
              {v.clean && <span className={"chip " + (v.clean.status === "review" ? "text-accent2" : "")} title={v.clean.status === "review" ? v.clean.warnings.join("\n") : "Old portfolio footer removed in a working copy; the Illustrator file is unchanged"}>
                {v.clean.status === "cleaned" ? `footer removed (${v.clean.removed} items)` : v.clean.status === "review" ? "to review" : "no old footer"}</span>}
              {v.clean?.outdated && <span className="chip text-accent2" title="The Illustrator file changed after this PDF was made. Generate again makes a new version; this one stays.">source changed</span>}
              <span className="flex-1" />
              {!v.recommended && v.file_id && <button className="btn-ghost" title="Mark as the recommended version (portfolios keep the version they use)" onClick={() => api.post(`/pf/versions/${v.id}/recommend`).then(async () => setP(await api.get<PfProject>(`/pf/projects/${p.id}`))).catch(fail)}>Recommend</button>}
              <select className="input !w-auto !h-6 text-[11px]" value={v.file_id || ""} aria-label="File of this version"
                onChange={(e) => api.patch<PfProject>(`/pf/versions/${v.id}`, { file_id: Number(e.target.value) }).then(setP).catch(fail)}>
                {pdfs.map((x) => <option key={x.id} value={x.id}>{x.filename}</option>)}
              </select>
              <button className="btn-ghost" onClick={() => openPicker(v)} disabled={!f}>Pages: {v.pages ? `${v.pages.length} chosen` : "all"}</button>
              <button className="btn-ghost" disabled={!f || f.ext !== "pdf"} title="Hide page numbers printed in this PDF (the file is not changed)"
                onClick={() => setMaskFor(v)}>Printed numbers{(v.pages || []).some((x: any) => x.masks?.length) ? ` · ${(v.pages || []).filter((x: any) => x.masks?.length).length} masked` : ""}</button>
              {p.thumb_version_id !== v.id && <button className="btn-ghost" title="Use its first page as the project thumbnail" onClick={() => patch({ thumb_version_id: v.id })}>Thumbnail</button>}
              <IconBtn icon="history" title="History" onClick={() => api.get<any[]>(`/pf/versions/${v.id}/history`).then((h) => setHist((x) => ({ ...x, [v.id]: x[v.id] ? undefined as any : h })))} />
              <IconBtn icon="trash" title="Move version to trash" onClick={() => del(v)} />
            </div>
            {v.state === "changed" && (
              <div className="px-2 py-2 border-b border-line bg-wash flex items-center gap-2 flex-wrap">
                <Icon name="warn" />
                <span className="flex-1 min-w-[200px]">The file changed after you approved this version. Portfolios keep using the approved content until you decide.</span>
                <a className="btn" href={fileUrl(f!.id, v.id, v.approved_sha256)} target="_blank" rel="noreferrer">Open approved</a>
                <a className="btn" href={fileUrl(f!.id, undefined, f!.sha256)} target="_blank" rel="noreferrer">Open new</a>
                <button className="btn" disabled={!v.has_approved_copy} onClick={() => api.post<PfProject>(`/pf/versions/${v.id}/keep`).then(setP).catch(fail)}>Keep approved</button>
                <button className="btn-primary" onClick={() => api.post<PfProject>(`/pf/versions/${v.id}/accept`).then(setP).catch(fail)}>Accept new content</button>
              </div>
            )}
            {v.state === "missing" && <div className="px-2 py-2 border-b border-line text-accent2">The file is missing. Relink it above{v.has_approved_copy ? "; the approved content is kept and still usable" : ""}.</div>}
            {f && (
              <div className="flex gap-2 p-2 overflow-x-auto">
                {pages.slice(0, 12).map((s, i) => (
                  <div key={i} className="w-[150px] shrink-0">
                    <div className="border border-line"><PageImg url={fileUrl(f.id, v.id, v.approved_sha256)} page={s.page} width={300} rotate={s.rotate} split={s.split} /></div>
                    <div className="text-[10.5px] text-muted font-mono mt-0.5">p. {s.page + 1}{s.split ? ` ${s.split} half` : ""}{s.rotate ? ` · ${s.rotate}°` : ""}</div>
                  </div>
                ))}
                {pages.length > 12 && <div className="text-muted self-center px-2 shrink-0">12 of {pages.length} pages shown</div>}
              </div>
            )}
            {hist[v.id] && (
              <div className="px-2 pb-2 text-[11px] font-mono text-muted">
                {hist[v.id].map((h) => <div key={h.id}>{h.ts.replace("T", " ")} · {h.event}</div>)}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

/** Choose, order, rotate and split pages of the version's PDF. The original file is never changed. */
function PagePicker({ p, v, onClose, onSaved }: { p: PfProject; v: PfVersion; onClose: () => void; onSaved: (p: PfProject) => void }) {
  const { fail } = useApp();
  const f = p.files!.find((x) => x.id === v.file_id)!;
  const n = f.page_count || 0;
  const [sel, setSel] = useState<PageSel[]>(v.pages || Array.from({ length: n }, (_, i) => ({ page: i, rotate: 0 as const })));
  const [range, setRange] = useState("");
  const toggle = (i: number) => setSel((s) => s.some((x) => x.page === i && !x.split) ? s.filter((x) => !(x.page === i && !x.split)) : [...s, { page: i, rotate: 0 }]);
  const applyRange = () => {
    const out: PageSel[] = [];
    for (const part of range.split(",")) {
      const m = part.trim().match(/^(\d+)(?:\s*[-–]\s*(\d+))?$/);
      if (!m) continue;
      const a = Number(m[1]), b = Number(m[2] || m[1]);
      for (let i = Math.min(a, b); i <= Math.max(a, b); i++) if (i >= 1 && i <= n) out.push({ page: i - 1, rotate: 0 });
    }
    setSel(out);
  };
  const move = (i: number, d: number) => setSel((s) => { const c = [...s]; const j = i + d; if (j < 0 || j >= c.length) return s; [c[i], c[j]] = [c[j], c[i]]; return c; });
  const upd = (i: number, ch: Partial<PageSel>) => setSel((s) => s.map((x, k) => k === i ? { ...x, ...ch } : x));
  const splitPage = (i: number) => setSel((s) => { const x = s[i]; return [...s.slice(0, i), { ...x, split: "left" as const }, { ...x, split: "right" as const }, ...s.slice(i + 1)]; });
  const save = (all: boolean) => api.patch<PfProject>(`/pf/versions/${v.id}`, { pages: all ? null : sel }).then(onSaved).catch(fail);
  const url = fileUrl(f.id, v.id, v.approved_sha256);
  return (
    <Modal title={`Pages of "${v.name}" · ${f.filename} (${n} pages)`} onClose={onClose} width={1100}
      footer={<><span className="text-muted mr-auto">The original PDF is not changed. {sel.length} pages chosen.</span>
        <button className="btn" onClick={() => save(true)}>Use all pages</button>
        <button className="btn" onClick={onClose}>Cancel</button>
        <button className="btn-primary" disabled={!sel.length} onClick={() => save(false)}>Save selection</button></>}>
      <div className="flex items-center gap-1.5 mb-3">
        <input className="input !w-56" placeholder="Pages, e.g. 1-4, 7, 9-10" value={range} onChange={(e) => setRange(e.target.value)} onKeyDown={(e) => e.key === "Enter" && applyRange()} aria-label="Page range" />
        <button className="btn" onClick={applyRange}>Select range</button>
        <button className="btn" onClick={() => setSel([])}>Clear</button>
        <span className="text-muted ml-2">Click pages to add or remove them. A page is split into a left and a right half only when you choose "Split"; a landscape page is never assumed to be a spread.</span>
      </div>
      <div className="grid grid-cols-[1fr_300px] gap-4" style={{ maxHeight: "65vh" }}>
        <div className="grid gap-3 overflow-auto pr-1" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(140px, 1fr))" }}>
          {Array.from({ length: n }, (_, i) => {
            const on = sel.some((x) => x.page === i);
            const size = f.page_sizes[i];
            return (
              <button key={i} type="button" onClick={() => toggle(i)} className={"text-left border-2 " + (on ? "border-accent" : "border-transparent hover:border-line")}>
                <PageImg url={url} page={i} width={280} />
                <div className="text-[10.5px] font-mono text-muted px-0.5">{i + 1}{size ? ` · ${size[0]}×${size[1]}` : ""}{on ? " · chosen" : ""}</div>
              </button>
            );
          })}
        </div>
        <div className="overflow-auto border-l border-line pl-3">
          <div className="label mb-1">Order in this version</div>
          {sel.map((s, i) => {
            return (
              <div key={i} className="flex items-center gap-1 py-1 border-b border-line text-[12px]">
                <span className="font-mono w-6 text-muted">{i + 1}</span>
                <span className="flex-1">Page {s.page + 1}{s.split ? ` (${s.split} half)` : ""}</span>
                <select className="input !w-auto !h-6 text-[11px]" value={s.rotate} onChange={(e) => upd(i, { rotate: Number(e.target.value) as PageSel["rotate"] })} aria-label="Rotation">
                  {[0, 90, 180, 270].map((r) => <option key={r} value={r}>{r}°</option>)}
                </select>
                {!s.split && <button className="btn-ghost !h-6 text-muted" title="Only if this page is a two-page spread: use its left and right halves as two pages" onClick={() => splitPage(i)}>Split</button>}
                <IconBtn icon="up" title="Earlier" onClick={() => move(i, -1)} />
                <IconBtn icon="down" title="Later" onClick={() => move(i, 1)} />
                <IconBtn icon="x" title="Remove" onClick={() => setSel((x) => x.filter((_, k) => k !== i))} />
              </div>
            );
          })}
        </div>
      </div>
    </Modal>
  );
}


/** Hide page numbers printed in a version's PDF: found candidates, boxes drawn by hand, a preview before saving,
 *  and undo. The masks belong to the version, so every portfolio that uses it gets them. The PDF is never changed. */
function MaskTool({ v, f, onClose, onSaved }: { v: PfVersion; f: PfFile; onClose: () => void; onSaved: (p: PfProject) => void }) {
  const { fail, toast } = useApp();
  const pages: any[] = (v.pages as any[]) || Array.from({ length: f.page_count || 0 }, (_, i) => ({ page: i, rotate: 0 }));
  const [k, setK] = useState(pages[0]?.page ?? 0);
  const [cands, setCands] = useState<any[][] | null>(null);
  const saved = (pages.find((x) => x.page === k)?.masks || []) as any[];
  const [draft, setDraft] = useState<any[]>(saved);
  const [box, setBox] = useState({ x: "", y: "", w: "", h: "" });
  const [warn, setWarn] = useState<string[]>([]);
  useEffect(() => { api.get<any>(`/pf/versions/${v.id}/numbers`).then((r) => setCands(r.pages)).catch(fail); }, [v.id]);
  useEffect(() => { setDraft((pages.find((x) => x.page === k)?.masks || []) as any[]); setWarn([]); }, [k, v]);
  const save = (body: any) => api.post<any>(`/pf/versions/${v.id}/masks`, body).then((r) => {
    onSaved(r.project); setWarn(r.warnings.map((w: any) => w.message)); toast(r.warnings.length ? "Saved, with warnings" : "Saved", r.warnings.length ? "warn" : "info");
  }).catch(fail);
  const inVersion = new Set(pages.map((x) => x.page));
  const likelyPages = (cands || []).map((c, i) => ({ i, c: c.filter((x) => x.likely) })).filter((x) => x.c.length && inVersion.has(x.i));
  const here = (cands || [])[k] || [];
  const preview = `/api/pf/versions/${v.id}/mask-preview?page=${k}&dpi=70&masks=${encodeURIComponent(JSON.stringify(draft))}`;
  return (
    <Modal title={`Printed numbers · ${v.name}`} onClose={onClose} width={1150}>
      <div className="grid grid-cols-[150px_1fr_300px] gap-3 text-[12px]">
        <div className="max-h-[70vh] overflow-auto">
          {pages.map((x) => {
            const n = (x.masks || []).length, c = ((cands || [])[x.page] || []).filter((y: any) => y.likely).length;
            return <button key={x.page} className={"block w-full text-left px-2 py-1 border-b border-line " + (x.page === k ? "bg-wash" : "")} onClick={() => setK(x.page)}>
              Page {x.page + 1}{n ? ` · ${n} mask${n > 1 ? "s" : ""}` : ""}{c ? " · number found" : ""}</button>;
          })}
        </div>
        <div><img src={preview} className="w-full border border-line bg-white" alt={`Page ${k + 1} with the masks`} />
          <p className="text-muted mt-1">Preview of page {k + 1} with the boxes below{JSON.stringify(draft) !== JSON.stringify(saved) ? " (not saved yet)" : ""}. The PDF itself is never changed.</p></div>
        <div>
          <div className="label mb-1">Found on this page</div>
          {cands === null && <p className="text-muted">Looking…</p>}
          {cands && here.length === 0 && <p className="text-muted">No digits near the top or bottom edge.</p>}
          {here.map((c: any, i: number) => (
            <div key={i} className="flex items-start gap-2 py-1 border-b border-line">
              <span className="font-mono w-8">{c.text}</span>
              <span className="flex-1 text-muted">{c.likely ? "Likely a page number (same place on several pages)" : "Possibly not a page number"} · “{c.line.slice(-40)}”</span>
              <button className="btn" onClick={() => setDraft((d) => [...d, { ...c.suggest, enabled: true }])}>Cover</button>
            </div>))}
          <div className="label mt-3 mb-1">Box by hand (mm from the top left)</div>
          <div className="grid grid-cols-4 gap-1">{(["x", "y", "w", "h"] as const).map((q) => <input key={q} className="input" placeholder={q} value={box[q]} onChange={(e) => setBox((b) => ({ ...b, [q]: e.target.value }))} />)}</div>
          <button className="btn mt-1" disabled={!box.x || !box.y || !box.w || !box.h} onClick={() => setDraft((d) => [...d, { x: +box.x, y: +box.y, w: +box.w, h: +box.h, color: "auto", enabled: true }])}>Add box</button>
          <div className="label mt-3 mb-1">Boxes on page {k + 1}</div>
          {draft.length === 0 && <p className="text-muted">None.</p>}
          {draft.map((m, i) => (
            <div key={i} className="flex items-center gap-1 py-0.5 font-mono text-[11px]">
              <input type="checkbox" checked={m.enabled !== false} title="On" onChange={(e) => setDraft((d) => d.map((x, j) => j === i ? { ...x, enabled: e.target.checked } : x))} />
              <span className="flex-1">{m.x}, {m.y} · {m.w} × {m.h}</span>
              <select className="input !w-20 !h-6" value={m.color === "auto" ? "auto" : "custom"} onChange={(e) => setDraft((d) => d.map((x, j) => j === i ? { ...x, color: e.target.value === "auto" ? "auto" : "#FFFFFF" } : x))}>
                <option value="auto">page's</option><option value="custom">colour</option></select>
              {m.color !== "auto" && <input type="color" value={m.color} onChange={(e) => setDraft((d) => d.map((x, j) => j === i ? { ...x, color: e.target.value } : x))} />}
              <button className="text-muted" onClick={() => setDraft((d) => d.filter((_, j) => j !== i))}>×</button>
            </div>))}
          {warn.map((w, i) => <p key={i} className="text-accent2 mt-1">{w}</p>)}
          <div className="flex flex-wrap gap-1 mt-2">
            <button className="btn-primary" onClick={() => save({ pages: [k], masks: draft })}>Save for this page</button>
            <button className="btn" disabled={!likelyPages.length} title="Each page gets a box around its own detected number"
              onClick={async () => { for (const lp of likelyPages) await api.post<any>(`/pf/versions/${v.id}/masks`, { pages: [lp.i], masks: lp.c.map((c: any) => ({ ...c.suggest, enabled: true })) }).then((r) => onSaved(r.project)).catch(fail); toast(`Boxes saved on ${likelyPages.length} pages; check the preview of each`, "info"); }}>
              Cover likely numbers on all {likelyPages.length} pages</button>
            <button className="btn" onClick={() => save({ pages: [k], masks: [] })}>Remove on this page</button>
            <button className="btn" onClick={() => api.post<any>(`/pf/versions/${v.id}/masks/undo`).then((r) => { onSaved(r.project); toast("Undone", "info"); }).catch(fail)}>Undo last change</button>
          </div>
        </div>
      </div>
    </Modal>
  );
}


function SelectToggle({ aid }: { aid: string }) {
  const sel = useSelection();
  const on = sel.ids.includes(aid);
  return <label className={"btn " + (on ? "!border-ink" : "")}><input type="checkbox" checked={on} onChange={() => sel.toggle(aid)} /> {on ? "Selected for a portfolio" : "Select for a portfolio"}</label>;
}

/** Where the project's sources come from: its folder, Illustrator files (artboards, PDF generation), generated PDFs
 *  that are out of date, and a switch from old portfolio sections to an individual PDF. */
function SourcePanel({ p, setP, part }: { p: PfProject; setP: (p: PfProject) => void; part: "folders" | "illustrator" }) {
  const { fail, toast, confirm } = useApp();
  const [boards, setBoards] = useState<Record<number, { index: number; name: string; w_mm: number; h_mm: number }[]>>({});
  const [pick, setPick] = useState<Record<number, number[]>>({});
  const [busy, setBusy] = useState("");
  const ais = (p.files || []).filter((f) => f.ext === "ai");
  const gens = (p.files || []).filter((f) => f.source_kind === "generated");
  const legacyVers = (p.versions || []).filter((v) => (v.source_kind || "").startsWith("legacy") && (v.used_in || 0) > 0);
  const better = (p.versions || []).find((v) => v.source_kind === "individual" || v.source_kind === "generated");
  const inspect = (f: PfFile) => { setBusy("Reading artboards of " + f.filename + " in Illustrator…");
    api.get<any>(`/pf/files/${f.id}/artboards`).then((r) => { setBoards((b) => ({ ...b, [f.id]: r.artboards })); setPick((x) => ({ ...x, [f.id]: r.artboards.map((a: any) => a.index) })); })
      .catch(fail).finally(() => setBusy("")); };
  const parts = ais.filter((f) => (pick[f.id] || []).length).map((f) => ({ file_id: f.id, artboards: pick[f.id] }));
  const generate = () => { setBusy("Illustrator is making the PDF…");
    api.post<any>(`/pf/projects/${p.id}/generate`, { parts }).then((r) => { setP(r.project); toast("PDF generated and added as a version", "info"); }).catch(fail).finally(() => setBusy("")); };
  const chooseFolder = async () => {
    const r = await api.post<{ path: string | null }>("/pf/folders/choose").catch((e) => { fail(e); return null; });
    if (!r?.path) return;
    api.post<any>(`/pf/projects/${p.id}/source-folder`, { folder: r.path }).then(async (res) => {
      toast(`Linked ${res.linked.length} file(s)${res.skipped.length ? `; not linked: ${res.skipped.map((x: any) => x.file).join(", ")}` : ""}`, "info");
      setP(await api.get<PfProject>(`/pf/projects/${p.id}`));
    }).catch(fail);
  };
  return (
    <div className="mb-5">
      <div className="flex items-center gap-2 mb-1"><div className="label text-ink flex-1">{part === "folders" ? "Source folders" : "Illustrator files"}</div><SourceBadge src={p.sources} /></div>
      {part === "folders" && <>
      <div className="mb-2">
        {[p.source_folder?.folder, ...(p.source_folder?.also || [])].filter(Boolean).map((f) => <div key={f} className="flex items-center gap-2 py-1 border-b border-line text-[12.5px]">
          <Icon name="folder" size={13} /><span className="flex-1 truncate" title={f!}>{f!.split("/").filter(Boolean).pop()}<span className="text-muted"> · {folderOf(f!)}</span></span><PathActions path={f!} /></div>)}
        {!p.source_folder && <p className="text-muted text-[12px]">No folder linked.</p>}
      </div>
      <div className="flex items-center gap-2 text-[12px] mb-2 flex-wrap">
        <button className="btn" onClick={chooseFolder} title={p.source_folder ? "The first folder stays linked; files with the same name are kept as variations" : undefined}>{p.source_folder ? "Add another folder…" : "Link project folder…"}</button>
        {p.source_folder && <button className="btn" onClick={() => api.post<any>(`/pf/projects/${p.id}/source-folder`, { folder: p.source_folder!.folder }).then(async (r) => { toast(`Linked ${r.linked.length} new file(s)`, "info"); setP(await api.get<PfProject>(`/pf/projects/${p.id}`)); }).catch(fail)}>Look for new files</button>}
      </div>
      </>}
      {part === "illustrator" && ais.length === 0 && <p className="text-muted text-[12px]">No Illustrator file is linked to this project. Link its folder in Source Folders.</p>}
      {part === "illustrator" && ais.length > 0 && (
        <div className="border border-line p-2 mb-2">
          <div className="label mb-1">Illustrator files ({ais.length})</div>
          {ais.map((f) => (
            <div key={f.id} className="py-1 border-b border-line last:border-b-0">
              <div className="flex items-center gap-2 text-[12px]">
                <span className="flex-1 min-w-0 flex flex-col" title={f.abs_path}>
                  <span className="truncate">{f.filename}</span>
                  <span className="truncate text-muted text-[11px]">{folderOf(f.abs_path || f.path)}{/variation/.test(f.label || "") ? " · variation" : ""}</span>
                </span>
                {!f.available && <span className="text-accent2">missing</span>}
                <button className="btn" disabled={!!busy || !f.available} onClick={() => inspect(f)}>{boards[f.id] ? "Read again" : "Show artboards"}</button>
              </div>
              {boards[f.id] && <div className="flex flex-wrap gap-2 mt-1 text-[11.5px]">
                {boards[f.id].map((a) => <label key={a.index} className="flex items-center gap-1 border border-line px-1.5 py-0.5">
                  <input type="checkbox" checked={(pick[f.id] || []).includes(a.index)} onChange={(e) => setPick((x) => ({ ...x, [f.id]: e.target.checked ? [...(x[f.id] || []), a.index].sort((m, n) => m - n) : (x[f.id] || []).filter((k) => k !== a.index) }))} />
                  {a.index}. {a.name} <span className="text-muted">{Math.round(a.w_mm)}×{Math.round(a.h_mm)} mm</span></label>)}
              </div>}
            </div>))}
          <div className="flex items-center gap-2 mt-2">
            <button className="btn-primary" disabled={!!busy || !parts.length} onClick={generate}>Generate PDF from {parts.reduce((n, x) => n + x.artboards.length, 0) || "chosen"} artboard(s)</button>
            {busy && <span className="text-muted text-[12px]">{busy}</span>}
          </div>
          <p className="text-muted text-[11px] mt-1">Illustrator opens a copy of each file; your files are not changed. Artboards of several files are joined in the order shown. The PDF is kept in Portfolio Studio's own "generated" folder and becomes a new version.</p>
        </div>
      )}
      {part === "illustrator" && gens.map((f) => f.outdated && (
        <div key={f.id} className="border border-line bg-wash p-2 mb-2 flex items-center gap-2 text-[12px]">
          <span className="flex-1">{f.filename}: {f.outdated.join(", ")} since this PDF was made.</span>
          <button className="btn-primary" disabled={!!busy} onClick={() => { setBusy("Illustrator is making the PDF again…"); api.post<any>(`/pf/files/${f.id}/regenerate`).then((r) => { setP(r.project); toast("Generated again. Its versions show 'changed' until you accept the new content", "info"); }).catch(fail).finally(() => setBusy("")); }}>Generate again</button>
        </div>))}
      {part === "folders" && legacyVers.length > 0 && better && (
        <div className="border border-line p-2 mb-2 text-[12px]">
          {legacyVers.map((v) => (
            <div key={v.id} className="flex items-center gap-2">
              <span className="flex-1">“{v.name}” ({v.source_label}) is used in {v.used_in} portfolio(s).</span>
              <button className="btn" onClick={async () => { if (await confirm({ title: `Use “${better.name}” instead?`, body: "Those portfolios switch to the individual version; the old version stays, and each portfolio can undo the switch.", confirm: "Switch" }))
                api.post<any>(`/pf/versions/${v.id}/replace`, { to_version_id: better.id }).then(async (r) => { toast(`${r.portfolios.length} portfolio(s) switched`, "info"); setP(await api.get<PfProject>(`/pf/projects/${p.id}`)); }).catch(fail); }}>Use “{better.name}” instead</button>
            </div>))}
        </div>
      )}
    </div>
  );
}

/** The folder a file is in, as the last two folder names ("Projects / Site Analysis"). */
function folderOf(path?: string | null) {
  const parts = (path || "").split("/").filter(Boolean);
  return parts.slice(-3, -1).join(" / ");
}
