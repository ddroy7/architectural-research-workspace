// Settings, Zotero: one-way live sync from the Zotero library on this Mac. Zotero is only read.
import { useEffect, useState } from "react";
import { api } from "../api";
import { href, useApp } from "../store";
import { ErrorNote, SectionHead, useLoad } from "../ui";

interface ZState { items?: number; with_file?: number; references?: number; created?: number; updated?: number; unchanged?: number; gone?: number; kept_manual?: number; at?: string; error?: string; error_at?: string }
interface ZStatus { enabled: boolean; dir: string; resolved_dir: string; found: boolean; storage_path: string; storage_exists: boolean; storage_connected: boolean; state: ZState; links: { total: number; gone: number; references_made: number } }
interface ZItem { item_key: string; title: string; doc_id: number | null; gone: number }

export default function ZoteroSettings() {
  const { fail, toast, confirm, reload: reloadBoot } = useApp();
  const { data: s, error, set, reload } = useLoad<ZStatus>(() => api.get("/zotero/status"), []);
  const [dir, setDir] = useState("");
  const [busy, setBusy] = useState(false);
  const [gone, setGone] = useState<ZItem[] | null>(null);
  useEffect(() => { if (s) setDir(s.dir); }, [s?.dir]);
  useEffect(() => { const t = setInterval(reload, 10000); return () => clearInterval(t); }, [reload]);
  if (error) return <ErrorNote text={error} />;
  if (!s) return <div className="label">Loading</div>;
  const run = async (fn: () => Promise<ZStatus>, done?: string) => { setBusy(true); try { set(await fn()); reloadBoot(); if (done) toast(done, "ok"); } catch (e) { fail(e); } setBusy(false); };
  const enable = async (on: boolean) => {
    if (on && !(await confirm({ title: "Follow your Zotero library?", body: `Research Workspace reads Zotero's database in ${s.resolved_dir} and takes over titles, authors, years, DOIs, tags and collections. It reads a temporary copy of the database and never writes to Zotero. Fields you typed here by hand are kept.`, confirm: "Switch on" }))) return;
    run(() => api.patch("/zotero/settings", { enabled: on, dir }), on ? "Zotero was read." : "The Zotero connection is switched off. All records stay.");
  };
  const st = s.state;
  return (
    <div data-zotero>
      <SectionHead n="01" title="Zotero library on this Mac" />
      <p className="text-muted max-w-[70ch] mb-3">One direction only: from Zotero into Research Workspace. Whenever Zotero saves a change, the records here are brought up to date within a few seconds. Nothing is ever written to Zotero, no Zotero account and no internet are used, and nothing is deleted here when an item disappears in Zotero.</p>
      <label className="flex items-center gap-2 mb-3"><input type="checkbox" checked={s.enabled} disabled={busy} onChange={(e) => enable(e.target.checked)} data-zotero-enabled /> Follow my Zotero library</label>
      <div className="flex items-center gap-2 mb-1 max-w-[560px]">
        <input className="input" aria-label="Zotero data folder" value={dir} onChange={(e) => setDir(e.target.value)} />
        <button className="btn shrink-0" disabled={busy || dir === s.dir} onClick={() => run(() => api.patch("/zotero/settings", { dir }))}>Save folder</button>
      </div>
      <div className="mono text-[11px] mb-4">{s.found ? <span>Zotero database found in {s.resolved_dir}</span> : <span className="text-accent2">No zotero.sqlite in {s.resolved_dir}. Zotero shows its data folder under Settings, Advanced, Files and Folders.</span>}</div>

      <SectionHead n="02" title="State" right={<button className="btn" disabled={!s.enabled || busy} onClick={() => run(() => api.post("/zotero/sync"), "Zotero was read again.")}>{busy ? "Reading…" : "Read Zotero now"}</button>} />
      {!st.at && <p className="text-muted mb-4">Not read yet.</p>}
      {st.at && (
        <dl className="grid grid-cols-[220px_1fr] gap-y-0.5 mono text-[11.5px] mb-2" data-zotero-state>
          <dt className="text-muted">Last read</dt><dd>{st.at.replace("T", " ")}</dd>
          <dt className="text-muted">Items in Zotero</dt><dd>{st.items}</dd>
          <dt className="text-muted">Matched to a file here</dt><dd>{st.with_file}</dd>
          <dt className="text-muted">References without a file here</dt><dd>{st.references}</dd>
          <dt className="text-muted">At the last read</dt><dd>{st.created} new, {st.updated} updated, {st.unchanged} unchanged</dd>
          <dt className="text-muted">Your own entries kept</dt><dd>{st.kept_manual} field{st.kept_manual === 1 ? "" : "s"} where your typed value differs from Zotero</dd>
          <dt className="text-muted">No longer in Zotero</dt><dd>{st.gone} {(st.gone || 0) > 0 && <button className="label text-accent hover:text-ink ml-2" onClick={() => api.get("/zotero/items", { state: "gone" }).then(setGone).catch(fail)}>Show</button>}</dd>
        </dl>
      )}
      {st.error && <div className="text-accent2 text-[12.5px] mb-3">Last problem ({st.error_at?.replace("T", " ")}): {st.error}</div>}
      {gone && <div className="mb-4 border-t border-line">{gone.map((g) => <div key={g.item_key} className="py-1 border-b border-line text-[12.5px]">{g.doc_id ? <a className="hover:text-accent" href={href("library", { sel: g.doc_id })}>{g.title || "Untitled"}</a> : g.title} <span className="text-muted">removed in Zotero; the record here was kept</span></div>)}</div>}

      <SectionHead n="03" title="Zotero's files" />
      {s.storage_connected
        ? <p className="mb-4">Zotero's storage folder is connected as a research folder. PDFs that Zotero keeps there are indexed and readable here, and their Zotero details are attached to them.</p>
        : <div className="mb-4"><p className="text-muted max-w-[70ch] mb-2">Zotero keeps attached PDFs in its storage folder. Until that folder is connected as a research folder, Zotero items appear here as references without a file. Connecting it lets Research Workspace index and open the PDFs; it never changes them.</p>
          <button className="btn" disabled={!s.storage_exists || busy} onClick={async () => { try { await api.post("/folders", { path: s.storage_path, label: "Zotero storage" }); toast("Connected. The files are being indexed; their Zotero details follow at the next read.", "ok"); reloadBoot(); reload(); } catch (e) { fail(e); } }}>Connect Zotero's storage folder</button>
          <span className="mono text-[10.5px] text-muted ml-2">{s.storage_path}</span></div>}

      <SectionHead n="04" title="What is and is not taken over" />
      <ul className="list-disc pl-5 text-[12.5px] max-w-[70ch] mb-4">
        <li>Taken over: title, authors (or editors), year, publisher, journal or book title, DOI, ISBN, abstract, web address, item type, tags, collections. Each field is marked with the origin “Zotero”.</li>
        <li>Not taken over: Zotero notes, highlights and comments made in Zotero's reader, group libraries, linked files with a relative path, standalone attachments without a parent item.</li>
        <li>Never done: writing to Zotero, changing or moving its files, deleting a record here.</li>
      </ul>
      <button className="btn-danger" disabled={busy} onClick={async () => { if (await confirm({ title: "Forget the Zotero connection?", body: "The connection is switched off and Research Workspace forgets which record came from which Zotero item. All records, tags and collections stay as they are. Zotero is not touched.", confirm: "Forget", danger: true })) run(() => api.post("/zotero/forget"), "Forgotten. All records were kept."); }}>Forget the Zotero connection</button>
    </div>
  );
}
