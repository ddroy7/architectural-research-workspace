// Research Notes: Markdown notes with live preview, kinds, tags, projects, [[links]], backlinks,
// autosave and version history.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, fmtDate, fmtDateTime, KIND_LABEL, pagePlace, type Note, type NoteRow } from "../api";
import { RecoveredBar, SaveLabel, useAutosave } from "../autosave";
import { href, nav, useApp, useUi } from "../store";
import { Empty, ErrorNote, Icon, IconBtn, Menu, Modal, PageHeader, SidePanel, TagInput, useDebounced, useLoad } from "../ui";
import { Markdown } from "../markdown";

export default function Notes({ focus, setFocus }: { focus: boolean; setFocus: (v: boolean) => void }) {
  const { route, boot, fail, prompt } = useApp();
  const id = route.parts[1] ? Number(route.parts[1]) : null;
  const q = route.query;
  const [search, setSearch] = useState(q.q || "");
  const dq = useDebounced(search, 250);
  const [bump, setBump] = useState(0);
  const [lim, setLim] = useState(300);              // how many notes the list shows; "Show more" raises it
  const { data: page, error } = useLoad<{ total: number; items: NoteRow[] }>(() => api.get("/notes", { q: dq, kind: q.kind, inbox: q.inbox, tag: q.tag, project: q.project, paged: 1, limit: lim }), [dq, q.kind, q.inbox, q.tag, q.project, bump, lim]);
  const list = page?.items;
  const refresh = useCallback(() => setBump((b) => b + 1), []);
  const setFilter = (patch: Record<string, unknown>) => nav("notes" + (id ? "/" + id : ""), { ...q, ...patch });

  const create = async (kind: string, body = "", title = "") => {
    try {
      const n = await api.post<Note>("/notes", { kind, body, title, projects: q.project ? [Number(q.project)] : [] });
      refresh();
      nav("notes/" + n.id, q);
    } catch (e) { fail(e); }
  };
  const importAi = async () => {
    const text = await prompt({ title: "Import an AI response", label: "Paste the response from ChatGPT, Claude or another assistant", multiline: true, confirm: "Save as AI-generated note" });
    if (text && text.trim()) create("ai", text.trim(), "AI response, " + new Date().toLocaleDateString("en-GB"));
  };

  return (
    <>
      {!focus && (
        <PageHeader kicker="09 · Research Notes" title="Notes"
          right={<Menu align="right" className="btn-primary" title="New note" button={<><Icon name="plus" size={12} /> New note <Icon name="chevD" size={10} /></>}
            items={[...boot.note_kinds.filter((k) => k !== "ai").map((k) => ({ label: KIND_LABEL[k] || k, onClick: () => create(k) })), { sep: true, label: "" }, { label: "Import AI response…", onClick: importAi }]} />} />
      )}
      <div className="flex-1 min-h-0 flex">
        {!focus && (
          <div className="w-[280px] shrink-0 border-r border-line flex flex-col" data-note-list>
            <div className="p-3 border-b border-line space-y-2">
              <div className="relative">
                <Icon name="search" size={12} className="absolute left-2 top-2 text-muted" />
                <input className="input pl-7" placeholder="Search notes" aria-label="Search notes" value={search} onChange={(e) => setSearch(e.target.value)} />
              </div>
              <div className="flex gap-1.5">
                <select className="input" aria-label="Kind" value={q.kind || ""} onChange={(e) => setFilter({ kind: e.target.value || undefined })}>
                  <option value="">All kinds</option>
                  {boot.note_kinds.map((k) => <option key={k} value={k}>{KIND_LABEL[k] || k}</option>)}
                </select>
                <button className={"btn " + (q.inbox ? "border-accent text-accent" : "")} aria-pressed={!!q.inbox} title="Captured ideas not yet sorted" onClick={() => setFilter({ inbox: q.inbox ? undefined : 1 })}>Inbox</button>
              </div>
              {(q.tag || q.project) && (
                <div className="flex flex-wrap gap-1">
                  {q.tag && <button className="chip" onClick={() => setFilter({ tag: undefined })}>#{q.tag} ×</button>}
                  {q.project && <button className="chip" onClick={() => setFilter({ project: undefined })}>{boot.projects.find((p) => String(p.id) === q.project)?.name} ×</button>}
                </div>
              )}
            </div>
            <div className="flex-1 overflow-auto">
              {error && <ErrorNote text={error} />}
              {list && list.length === 0 && <p className="p-4 text-muted">No notes here yet.</p>}
              {page && <div className="px-3 py-1 mono text-muted text-[10.5px] border-b border-line" data-note-count>{page.items.length === page.total ? `${page.total} note${page.total === 1 ? "" : "s"}` : `${page.items.length} of ${page.total} notes`}</div>}
              {list?.map((n) => (
                <a key={n.id} href={href("notes/" + n.id, q)} data-note={n.id} className={"block px-3 py-2.5 border-b border-line " + (id === n.id ? "bg-paper" : "hover:bg-wash")}>
                  <div className="flex items-baseline gap-1.5">
                    {n.pinned ? <Icon name="pin" size={10} className="text-accent2 self-center" /> : null}
                    <span className="flex-1 truncate font-serif text-[14px]">{n.title || "Untitled note"}</span>
                  </div>
                  {n.excerpt && <div className="text-muted text-[12px] line-clamp-2">{n.excerpt}</div>}
                  <div className="mono text-[10px] text-muted mt-1 flex gap-2">
                    <span className={n.kind === "ai" && !n.verified ? "text-accent2" : ""}>{KIND_LABEL[n.kind]}{n.kind === "ai" && !n.verified ? " · unverified" : ""}</span>
                    {n.inbox ? <span>· inbox</span> : null}
                    <span className="flex-1 text-right">{fmtDate(n.updated_at)}</span>
                  </div>
                </a>
              ))}
              {page && page.total > page.items.length && <div className="p-3 text-center"><button className="btn" data-more onClick={() => setLim(lim + 300)}>Show more ({page.total - page.items.length} remaining)</button></div>}
            </div>
          </div>
        )}
        {id ? <Editor key={id} id={id} onChanged={refresh} focus={focus} setFocus={setFocus} /> : (
          <div className="flex-1"><Empty title="Select a note or start a new one">Notes are written in Markdown and saved automatically. Link notes with [[Note title]].</Empty></div>
        )}
      </div>
    </>
  );
}

const TOOLS: { label: string; title: string; wrap?: [string, string]; line?: string; block?: string }[] = [
  { label: "H", title: "Heading", line: "## " }, { label: "B", title: "Bold", wrap: ["**", "**"] }, { label: "I", title: "Italic", wrap: ["*", "*"] },
  { label: "•", title: "List", line: "- " }, { label: "☐", title: "Checklist", line: "- [ ] " }, { label: "❝", title: "Quotation block", line: "> " },
  { label: "[[ ]]", title: "Link to another note", wrap: ["[[", "]]"] }, { label: "∑", title: "Mathematical expression", wrap: ["$", "$"] },
  { label: "▦", title: "Table", block: "\n| Column | Column |\n| --- | --- |\n|  |  |\n" },
];

function Editor({ id, onChanged, focus, setFocus }: { id: number; onChanged: () => void; focus: boolean; setFocus: (v: boolean) => void }) {
  const { boot, reload: reloadBoot, fail, toast, confirm } = useApp();
  const { data: note, error, set } = useLoad<Note>(() => api.get("/notes/" + id), [id]);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [mode, setMode] = useUi<"split" | "edit" | "preview">("noteMode", "split");
  const [metaOpen, setMetaOpen] = useUi<boolean>("noteMeta", true);
  const [version, setVersion] = useState<null | { id: number; title: string; body: string; saved_at: string }>(null);
  const [base, setBase] = useState<{ title: string; body: string } | undefined>(undefined);
  const loaded = useRef(false);
  const ta = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (note && !loaded.current) { loaded.current = true; setTitle(note.title); setBody(note.body); setBase({ title: note.title, body: note.body }); }
  }, [note]);

  // Saving: after a pause in typing, when the note is left, and when the window is hidden or closed. A copy of
  // unsaved text is kept in the browser until the server has it (see autosave.tsx).
  const value = useMemo(() => ({ title, body }), [title, body]);
  const auto = useAutosave(`note:${id}`, value, base, async (v) => {
    const n = await api.patch<Note>("/notes/" + id, { title: v.title, body: v.body });
    set(n);
    onChanged();
  }, { label: "Note \u201c" + (title || "Untitled note") + "\u201d" });
  const save = auto.flush;
  const edit = (t: string, b: string) => { setTitle(t); setBody(b); };

  const patch = async (b: Record<string, unknown>, boot = false) => {
    try { await save(); set(await api.patch<Note>("/notes/" + id, b)); onChanged(); if (boot) reloadBoot(); } catch (e) { fail(e); }
  };
  const tool = (t: (typeof TOOLS)[number]) => {
    const el = ta.current;
    if (!el) return;
    const s = el.selectionStart, e = el.selectionEnd, sel = body.slice(s, e);
    let next = body, cs = s, ce = e;
    if (t.wrap) { next = body.slice(0, s) + t.wrap[0] + sel + t.wrap[1] + body.slice(e); cs = s + t.wrap[0].length; ce = cs + sel.length; }
    else if (t.line) { const ls = body.lastIndexOf("\n", s - 1) + 1; next = body.slice(0, ls) + t.line + body.slice(ls); cs = ce = e + t.line.length; }
    else if (t.block) { next = body.slice(0, e) + t.block + body.slice(e); cs = ce = e + t.block.length; }
    edit(title, next);
    requestAnimationFrame(() => { el.focus(); el.setSelectionRange(cs, ce); });
  };
  const openWiki = async (target: string) => {
    try {
      const rows = await api.get<NoteRow[]>("/notes", { title: target.trim(), limit: 5 });   // the note with exactly this title
      const hit = rows.find((r) => r.title.trim().toLowerCase() === target.trim().toLowerCase());
      if (hit) { nav("notes/" + hit.id); return; }
      if (await confirm({ title: `Create the note “${target}”?`, body: "No note with this title exists yet.", confirm: "Create note" })) {
        const n = await api.post<Note>("/notes", { title: target, kind: "idea" });
        onChanged();
        nav("notes/" + n.id);
      }
    } catch (e) { fail(e); }
  };
  const remove = async () => {
    if (!(await confirm({ title: "Delete this note?", body: "The note and its version history are deleted. This cannot be undone, except by restoring a backup.", confirm: "Delete note", danger: true }))) return;
    try { auto.markSaved({ title, body }); auto.discardRecovered(); await api.del("/notes/" + id); setBase(undefined); onChanged(); nav("notes"); toast("Note deleted.", "ok"); } catch (e) { fail(e); }
  };

  if (error) return <div className="flex-1"><ErrorNote text={error} /></div>;
  if (!note) return <div className="flex-1 p-6 label">Loading</div>;
  const unverifiedAi = note.kind === "ai" && !note.verified;

  return (
    <>
      <div className="flex-1 min-w-0 flex flex-col bg-paper" data-note-editor={id}>
        <div className="flex items-center gap-1 px-3 h-10 border-b border-line shrink-0">
          {TOOLS.map((t) => <button key={t.title} title={t.title} aria-label={t.title} disabled={mode === "preview"} className="h-7 min-w-7 px-1.5 rounded text-muted hover:text-ink hover:bg-wash disabled:opacity-30 text-[12px] font-medium" onClick={() => tool(t)}>{t.label}</button>)}
          <div className="flex-1" />
          <SaveLabel a={auto} className="mr-2" />
          <div className="flex border border-line rounded overflow-hidden">
            {(["edit", "split", "preview"] as const).map((m) => <button key={m} aria-pressed={mode === m} className={"h-6 px-2 text-[11px] capitalize " + (mode === m ? "bg-accent text-paper" : "hover:bg-wash")} onClick={() => setMode(m)}>{m}</button>)}
          </div>
          <IconBtn icon="eye" active={focus} title={focus ? "Leave distraction-free writing" : "Distraction-free writing"} onClick={() => setFocus(!focus)} />
          <IconBtn icon="panelR" active={metaOpen && !focus} title="Note details" onClick={() => { setFocus(false); setMetaOpen(!metaOpen); }} />
        </div>
        <RecoveredBar a={auto} onRestore={(v) => { setTitle(v.title); setBody(v.body); }} describe={(v) => `(${v.body.length} characters)`} />
        {unverifiedAi && <div className="px-6 py-1.5 border-b border-accent2 text-accent2 text-[12px]">AI-generated text. Not verified. Check every claim against your sources before using it, then tick Verified.</div>}
        <input className="px-6 pt-5 pb-2 bg-transparent h-serif text-[24px] focus:outline-none shrink-0" aria-label="Note title" placeholder="Untitled note" value={title} onChange={(e) => edit(e.target.value, body)} />
        <div className="flex-1 min-h-0 flex">
          {mode !== "preview" && (
            <textarea ref={ta} aria-label="Note text (Markdown)" spellCheck className={"h-full px-6 pb-6 bg-transparent font-mono text-[13px] leading-[1.7] resize-none focus:outline-none " + (mode === "split" ? "w-1/2 border-r border-line" : "w-full max-w-[86ch]")}
              placeholder={"Write in Markdown.\n\n# Heading\n- [ ] checklist\n[[Another note]]\n$E = mc^2$"} value={body} onChange={(e) => edit(title, e.target.value)} />
          )}
          {mode !== "edit" && (
            <div className={"h-full overflow-auto px-6 pb-6 " + (mode === "split" ? "w-1/2" : "w-full")} data-note-preview>
              {body.trim() ? <Markdown source={body} onWiki={openWiki} /> : <p className="text-muted">Preview</p>}
            </div>
          )}
        </div>
      </div>

      <SidePanel id="noteMeta" side="right" open={metaOpen && !focus} defaultWidth={280} min={230} max={420}>
        <div className="flex-1 overflow-auto p-4 space-y-4">
          <label className="block">
            <div className="label mb-1">Kind</div>
            <select className="input" value={note.kind} onChange={(e) => patch({ kind: e.target.value })}>{boot.note_kinds.map((k) => <option key={k} value={k}>{KIND_LABEL[k] || k}</option>)}</select>
          </label>
          <div className="space-y-1">
            <label className="flex items-center gap-2"><input type="checkbox" checked={!!note.verified} onChange={(e) => patch({ verified: e.target.checked })} /> Verified against sources</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={!!note.pinned} onChange={(e) => patch({ pinned: e.target.checked })} /> Pinned</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={!!note.inbox} onChange={(e) => patch({ inbox: e.target.checked })} /> In the inbox (not yet sorted)</label>
          </div>
          <div>
            <div className="label mb-1">Tags</div>
            <TagInput value={note.tags} suggestions={boot.tags.map((t) => t.name)} onChange={(tags) => patch({ tags }, true)} />
          </div>
          <div>
            <div className="label mb-1">Projects</div>
            {boot.projects.map((p) => (
              <label key={p.id} className="flex items-center gap-2 text-[12.5px]">
                <input type="checkbox" checked={note.projects.includes(p.id)} onChange={(e) => patch({ projects: e.target.checked ? [...note.projects, p.id] : note.projects.filter((x) => x !== p.id) })} />
                <span className="truncate">{p.name}</span>
              </label>
            ))}
          </div>
          <div>
            <div className="label mb-1">Linked document</div>
            {note.doc_id ? (
              <div className="flex items-start gap-2">
                <a className="flex-1 hover:text-accent" href={href("read/" + note.doc_id, note.page_index != null ? { page: note.page_index + 1 } : undefined)}>
                  <span className="font-serif">{note.doc_title || "Document"}</span>
                  {note.page_index != null && <span className="mono text-muted block">{pagePlace({ page_index: note.page_index, doc_ext: note.doc_ext }, true)}</span>}
                </a>
                <IconBtn icon="x" title="Unlink document" onClick={() => patch({ doc_id: null, page_index: null })} />
              </div>
            ) : <p className="text-muted text-[12px]">None. Notes created in the reader are linked to their page automatically.</p>}
          </div>
          <div>
            <div className="label mb-1">Backlinks</div>
            {note.backlinks.length === 0 ? <p className="text-muted text-[12px]">No other note links here. Write [[{note.title || "Note title"}]] in another note to link it.</p>
              : note.backlinks.map((b) => <a key={b.id} className="block hover:text-accent font-serif" href={href("notes/" + b.id)}>{b.title || "Untitled note"}</a>)}
          </div>
          <div>
            <div className="label mb-1 flex items-center gap-1.5"><Icon name="history" size={11} /> Version history</div>
            {(note.n_versions || 0) > note.versions.length && <p className="text-muted text-[12px] mb-1">The newest {note.versions.length} of {note.n_versions} kept versions are listed.</p>}
            {note.versions.length === 0 ? <p className="text-muted text-[12px]">Earlier versions are kept automatically as you edit (at most one every 10 minutes).</p>
              : note.versions.map((v) => (
                <button key={v.id} className="flex w-full items-baseline gap-2 h-6 hover:text-accent mono" onClick={() => api.get(`/notes/${id}/versions/${v.id}`).then(setVersion).catch(fail)}>
                  <span className="flex-1 text-left">{fmtDateTime(v.saved_at)}</span><span className="text-muted">{v.chars} chars</span>
                </button>
              ))}
          </div>
          <div className="mono text-muted text-[10.5px]">Created {fmtDateTime(note.created_at)}<br />Changed {fmtDateTime(note.updated_at)}</div>
          <button className="btn-danger" onClick={remove}><Icon name="trash" size={12} /> Delete note</button>
        </div>
      </SidePanel>

      {version && (
        <Modal title={`Version of ${fmtDateTime(version.saved_at)}`} onClose={() => setVersion(null)} width={720}
          footer={<>
            <button className="btn" onClick={() => setVersion(null)}>Close</button>
            <button className="btn-primary" onClick={async () => {
              try {
                await save();
                const n = await api.post<Note>(`/notes/${id}/versions/${version.id}/restore`);
                set(n); setTitle(n.title); setBody(n.body); auto.markSaved({ title: n.title, body: n.body });
                setVersion(null); onChanged(); toast("Version restored. The text it replaced was kept as a new version.", "ok");
              } catch (e) { fail(e); }
            }}>Restore this version</button>
          </>}>
          <div className="h-serif text-[18px] mb-3">{version.title || "Untitled note"}</div>
          <Markdown source={version.body} />
        </Modal>
      )}
    </>
  );
}
