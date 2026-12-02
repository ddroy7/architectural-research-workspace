// Document detail: editable metadata with provenance, classification, file facts and actions.
// Used in the library's right panel and in the reader's Info tab.
import { useState } from "react";
import { api, cite, docTitle, fmtBytes, fmtDateTime, PROVENANCE_LABEL, READING_LABEL, TYPE_LABEL, type DocFull } from "../api";
import { href, useApp } from "../store";
import { DocAi } from "./Assistant";
import { AutoTextarea, copyText, download, ErrorNote, Icon, IconBtn, Modal, TagInput, UNSAVED_CLS, useFieldSave, useLoad } from "../ui";

const FIELDS: { key: keyof DocFull & string; label: string; long?: boolean }[] = [
  { key: "title", label: "Title", long: true }, { key: "authors", label: "Authors (separate with ;)" }, { key: "year", label: "Year" },
  { key: "journal", label: "Journal or book title" }, { key: "publisher", label: "Publisher" }, { key: "doi", label: "DOI" },
  { key: "isbn", label: "ISBN" }, { key: "source_url", label: "Source URL" }, { key: "keywords", label: "Keywords" },
  { key: "abstract", label: "Abstract", long: true },
];

export function ProvBadge({ source }: { source?: string }) {
  if (!source) return null;
  const unverified = source === "filename" || source === "detected" || source === "ai";
  return (
    <span title={PROVENANCE_LABEL[source] || source}
      className={"font-mono text-[9px] uppercase tracking-wider px-1 border rounded-sm normal-case " + (unverified ? "border-accent2 text-accent2" : "border-line text-muted")}>
      {source}
    </span>
  );
}

export default function DocDetail({ id, onChanged, inReader }: { id: number; onChanged?: () => void; inReader?: boolean }) {
  const { boot, reload: reloadBoot, toast, fail, confirm, settings } = useApp();
  const { data: d, error, set, reload } = useLoad<DocFull>(() => api.get("/documents/" + id), [id]);
  const [lookup, setLookup] = useState<null | { fields: Record<string, string>; url: string }>(null);
  const [busy, setBusy] = useState(false);

  if (error) return <ErrorNote text={error} />;
  if (!d) return <div className="p-4 label">Loading</div>;

  const patch = async (body: Record<string, unknown>, refreshBoot = false) => {
    try {
      set(await api.patch<DocFull>("/documents/" + id, body));
      onChanged?.();
      if (refreshBoot) reloadBoot();
    } catch (e) { fail(e); }
  };
  const act = async (path: string, okMsg?: string) => {
    try { await api.post(`/documents/${id}/${path}`); if (okMsg) toast(okMsg, "ok"); } catch (e) { fail(e); }
  };
  const doLookup = async () => {
    setBusy(true);
    try {
      const r = await api.post(`/documents/${id}/lookup`, { doi: d.doi });
      setLookup(r);
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const remove = async () => {
    if (!(await confirm({ title: "Remove this record?", body: "The record is removed from Research Workspace. No file on your computer is deleted.", confirm: "Remove record", danger: true }))) return;
    try { await api.del("/documents/" + id); toast("Record removed.", "ok"); onChanged?.(); } catch (e: any) {
      // The server refuses while work hangs on the record, and says what. Ask again with that list.
      const work = e?.status === 409 ? (e.data?.work as Record<string, number> | undefined) : undefined;
      if (!work) { fail(e); return; }
      const list = Object.entries(work).map(([k, n]) => `${n} ${k}`).join(", ");
      if (!(await confirm({ title: "This record carries your work. Remove it anyway?", body: `Removed or unlinked together with the record: ${list}. This cannot be undone, except by restoring a backup. If the file was only moved or the drive is unplugged, reconnect the folder instead.`, confirm: "Remove record and this work", danger: true }))) return;
      try { await api.del("/documents/" + id + "?force=1"); toast("Record removed.", "ok"); onChanged?.(); } catch (e2) { fail(e2); }
    }
  };
  const citation = [cite(d), d.title, d.journal, d.publisher, d.doi && "https://doi.org/" + d.doi].filter(Boolean).join(". ");

  return (
    <div className="flex-1 overflow-auto" data-doc-detail={id}>
      <div className="px-4 pt-4 pb-3 border-b border-line">
        <div className="label mb-1 flex items-center gap-2">
          {TYPE_LABEL[d.doc_type] || d.doc_type}
          {d.status === "missing" && <span className="text-accent2">· File missing</span>}
          {d.status === "nofile" && <span>· Reference without file</span>}
          {d.excluded ? <span className="text-accent2">· Excluded</span> : null}
        </div>
        <h2 className="h-serif text-[18px] leading-snug">{docTitle(d)}</h2>
        {cite(d) && <div className="text-muted mt-0.5">{cite(d)}</div>}
        <div className="flex flex-wrap gap-1.5 mt-3">
          {!inReader && d.status !== "nofile" && <a className="btn-primary" href={href("read/" + d.id)}>Read</a>}
          <IconBtn icon="star" fill={!!d.favorite} active={!!d.favorite} title={d.favorite ? "Remove from favourites" : "Add to favourites"} onClick={() => patch({ favorite: !d.favorite })} />
          {d.file_available && <button className="btn" onClick={() => act("open")} title="Open the original file in its own application"><Icon name="ext" size={12} /> Open original</button>}
          {d.file_available && <button className="btn" onClick={() => act("reveal")}>Reveal in Finder</button>}
        </div>
        {d.status === "missing" && (
          <p className="mt-3 text-[12px] text-accent2">The original file is not reachable (moved, deleted, or its drive is disconnected). Your notes and annotations are kept. Reconnect the folder in Settings, or rescan after putting the file back.</p>
        )}
        {d.index_state === "error" && <p className="mt-3 text-[12px] text-accent2">Indexing error: {d.index_error}</p>}
        {d.index_state === "ok" && d.index_error && <p className="mt-3 text-[12px] text-muted">Note: {d.index_error}</p>}
      </div>

      <div className="px-4 py-3 border-b border-line grid grid-cols-2 gap-x-3 gap-y-2">
        <label>
          <div className="label mb-1">Document type</div>
          <select className="input" value={d.doc_type} onChange={(e) => patch({ doc_type: e.target.value })}>
            {boot.doc_types.map((t) => <option key={t} value={t}>{TYPE_LABEL[t] || t}</option>)}
          </select>
        </label>
        <label>
          <div className="label mb-1">Reading status</div>
          <select className="input" value={d.reading_status} onChange={(e) => patch({ reading_status: e.target.value })}>
            {Object.entries(READING_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <div className="col-span-2">
          <div className="label mb-1">Tags</div>
          <TagInput value={d.tags} suggestions={boot.tags.map((t) => t.name)} onChange={(tags) => patch({ tags }, true)} />
        </div>
        <div className="col-span-2">
          <div className="label mb-1">Projects</div>
          <div className="flex flex-wrap gap-x-3 gap-y-1">
            {boot.projects.map((p) => (
              <label key={p.id} className="flex items-center gap-1.5 text-[12px]">
                <input type="checkbox" checked={d.projects.includes(p.id)}
                  onChange={(e) => patch({ projects: e.target.checked ? [...d.projects, p.id] : d.projects.filter((x) => x !== p.id) })} />
                {p.name}
              </label>
            ))}
          </div>
        </div>
        {boot.collections.length > 0 && (
          <div className="col-span-2">
            <div className="label mb-1">Collections</div>
            <div className="flex flex-wrap gap-x-3 gap-y-1">
              {boot.collections.map((c) => (
                <label key={c.id} className="flex items-center gap-1.5 text-[12px]">
                  <input type="checkbox" checked={d.collections.includes(c.id)}
                    onChange={(e) => patch({ collections: e.target.checked ? [...d.collections, c.id] : d.collections.filter((x) => x !== c.id) }, true)} />
                  {c.name}
                </label>
              ))}
            </div>
          </div>
        )}
      </div>

      <div className="px-4 py-3 border-b border-line">
        <div className="flex items-center justify-between mb-2">
          <span className="label text-ink">Bibliographic data</span>
          <button className="btn-ghost" disabled={busy || !d.doi} onClick={doLookup}
            title={!d.doi ? "Enter a DOI first" : settings.local_only ? "Local-only mode is on (Settings, Privacy). The lookup needs the internet." : "Look this DOI up at Crossref (uses the internet)"}>
            Crossref lookup
          </button>
        </div>
        {FIELDS.map((f) => (
          <MetaField key={f.key} label={f.label} long={f.long} value={(d as any)[f.key] || ""} source={d.meta_source[f.key]} onSave={(v) => patch({ [f.key]: v })} />
        ))}
        <p className="text-[11px] text-muted mt-1">Badges show where each value came from. Values marked <span className="text-accent2">filename</span> or <span className="text-accent2">detected</span> are guesses until you check them.</p>
      </div>

      <div className="px-4 py-3 border-b border-line">
        <div className="label text-ink mb-2">Citation</div>
        {citation ? <p className="font-serif text-[13.5px] leading-snug">{citation}</p> : <p className="text-muted">Add author, year and title to build a citation.</p>}
        <div className="flex gap-1.5 mt-2">
          <button className="btn" disabled={!citation} onClick={async () => (await copyText(citation)) && toast("Citation copied.", "ok")}><Icon name="copy" size={12} /> Copy</button>
          <button className="btn" onClick={() => download(`/api/export/bibtex?ids=${d.id}`)}>BibTeX</button>
          <button className="btn" onClick={() => download(`/api/export/ris?ids=${d.id}`)}>RIS</button>
        </div>
      </div>

      {d.status !== "nofile" && (
        <div className="px-4 py-3 border-b border-line">
          <div className="label text-ink mb-2">Original file</div>
          <dl className="grid grid-cols-[84px_1fr] gap-x-2 gap-y-1 mono">
            <dt className="text-muted">Folder</dt><dd className="break-all">{d.folder_label || "Disconnected"}{d.folder_label && !d.folder_available ? " (not reachable)" : ""}</dd>
            <dt className="text-muted">Path</dt><dd className="break-all">{d.rel_path}</dd>
            <dt className="text-muted">Size</dt><dd>{fmtBytes(d.size)}{d.page_count ? ` · ${d.page_count} pages` : ""}</dd>
            <dt className="text-muted">Modified</dt><dd>{d.mtime ? fmtDateTime(new Date(d.mtime * 1000).toISOString()) : ""}</dd>
            <dt className="text-muted">Added</dt><dd>{fmtDateTime(d.added_at)}</dd>
            <dt className="text-muted">Index</dt><dd>{d.index_state}</dd>
            {d.sha256 && <><dt className="text-muted">SHA-256</dt><dd className="break-all" title={d.sha256}>{d.sha256.slice(0, 16)}…</dd></>}
          </dl>
          {d.duplicates.length > 0 && (
            <div className="mt-3">
              <div className="label text-accent2 mb-1">Identical file also at</div>
              {d.duplicates.map((x) => (
                <a key={x.id} href={href("library", { sel: x.id, state: "duplicates" })} className="block mono break-all hover:text-accent">{x.folder_label}/{x.rel_path}</a>
              ))}
            </div>
          )}
          <div className="flex flex-wrap gap-1.5 mt-3">
            {d.file_available && <button className="btn" onClick={() => act("reindex", "Re-indexing queued.")}>Re-index</button>}
            <button className="btn" onClick={() => patch({ excluded: !d.excluded })} title="Excluded files stay on disk but are hidden from the library and search">{d.excluded ? "Include again" : "Exclude from library"}</button>
          </div>
        </div>
      )}
      <DocAi docId={id} onChanged={() => { reload(); onChanged?.(); }} />
      {d.status !== "present" && (
        <div className="px-4 py-3">
          <button className="btn-danger" onClick={remove}><Icon name="trash" size={12} /> Remove record</button>
        </div>
      )}

      {lookup && (
        <Modal title="Crossref suggestion" onClose={() => setLookup(null)} width={620}
          footer={<>
            <button className="btn" onClick={() => setLookup(null)}>Cancel</button>
            <button className="btn-primary" onClick={async () => { await patch({ ...lookup.fields, _source: "crossref" }); setLookup(null); toast("Crossref data applied.", "ok"); }}>Apply all</button>
          </>}>
          <p className="text-muted mb-3">Fetched from <span className="mono">{lookup.url}</span>. Nothing is saved until you apply it. Check it against the document.</p>
          <table className="w-full text-[12.5px]">
            <thead><tr className="label text-left"><th className="py-1 pr-3">Field</th><th className="pr-3">Current</th><th>Crossref</th></tr></thead>
            <tbody>
              {Object.entries(lookup.fields).map(([k, v]) => (
                <tr key={k} className="border-t border-line align-top">
                  <td className="py-1.5 pr-3 label">{k}</td>
                  <td className="pr-3 text-muted">{String((d as any)[k] || "—").slice(0, 200)}</td>
                  <td>{String(v).slice(0, 300)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Modal>
      )}
    </div>
  );
}

function MetaField({ label, value, source, onSave, long }: { label: string; value: string; source?: string; onSave: (v: string) => unknown; long?: boolean }) {
  // Saved when the field is left, after a pause in typing, and when the page or window is left (ui.tsx, useFieldSave).
  const f = useFieldSave(value || "", (t) => (t.trim() === (value || "") ? false : onSave(t.trim())), 2500);
  return (
    <label className="block mb-2">
      <div className="label mb-0.5 flex items-center gap-1.5">{label} <ProvBadge source={value ? source : undefined} /></div>
      {long
        ? <AutoTextarea aria-label={label} className={"input" + (f.bad ? UNSAVED_CLS : "")} {...f.props} />
        : <input aria-label={label} className={"input" + (f.bad ? UNSAVED_CLS : "")} {...f.props} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} />}
    </label>
  );
}
