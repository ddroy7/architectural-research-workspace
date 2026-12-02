// Overview: resume work quickly. Widgets can be hidden and reordered. No charts.
import { useState } from "react";
import { api, cite, docTitle, fmtDate, KIND_LABEL, pagePlace, TYPE_LABEL, type Annotation, type ProjectRow, type Task } from "../api";
import { href, nav, useApp, useUi } from "../store";
import { Empty, ErrorNote, Icon, IconBtn, PageHeader, SectionHead, useLoad } from "../ui";

interface OverviewData {
  projects: ProjectRow[];
  continue: { id: number; title: string | null; authors: string | null; year: string | null; last_page: number; page_count: number | null; last_opened_at: string; status: string; ext: string; filename: string }[];
  recent_docs: { id: number; title: string | null; authors: string | null; year: string | null; doc_type: string; added_at: string; ext: string; filename: string }[];
  recent_notes: { id: number; title: string; kind: string; updated_at: string; excerpt: string }[];
  inbox: { id: number; title: string; excerpt: string; created_at: string }[];
  quotes: Annotation[];
  tasks: Task[];
  deadlines?: { id: number; title: string; kind: string; status: string; deadline: string; venue: string }[];
  unclassified: number;
  reading: { k: string; n: number }[];
  total_docs: number;
}

const WIDGETS: { key: string; title: string; wide?: boolean }[] = [
  { key: "capture", title: "Quick capture", wide: true },
  { key: "projects", title: "Active research projects", wide: true },
  { key: "continue", title: "Continue reading" },
  { key: "tasks", title: "Research tasks and deadlines" },
  { key: "deadlines", title: "Submission deadlines" },
  { key: "recent_docs", title: "Recently added documents" },
  { key: "recent_notes", title: "Recently modified notes" },
  { key: "quotes", title: "Saved quotations" },
  { key: "inbox", title: "Captured ideas to sort" },
  { key: "classify", title: "Documents awaiting classification" },
];

export default function Overview() {
  const { boot, fail, toast, setPalette } = useApp();
  const { data, error, reload } = useLoad<OverviewData>(() => api.get("/overview"), []);
  const [order, setOrder] = useUi<string[]>("overviewOrder", WIDGETS.map((w) => w.key));
  const [hidden, setHidden] = useUi<string[]>("overviewHidden", []);
  const [editing, setEditing] = useState(false);

  if (error) return <ErrorNote text={error} />;
  const keys = [...order.filter((k) => WIDGETS.some((w) => w.key === k)), ...WIDGETS.map((w) => w.key).filter((k) => !order.includes(k))];
  const move = (k: string, d: number) => {
    const i = keys.indexOf(k), j = i + d;
    if (j < 0 || j >= keys.length) return;
    const n = [...keys];
    [n[i], n[j]] = [n[j], n[i]];
    setOrder(n);
  };
  const today = new Date().toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric" });

  return (
    <>
      <PageHeader kicker={"01 · " + today} title="Overview"
        right={<>
          <button className="btn" onClick={() => setPalette(true)}><Icon name="search" size={12} /> Search <span className="mono text-[10px] text-muted">⌘K</span></button>
          <button className={editing ? "btn-primary" : "btn"} onClick={() => setEditing(!editing)}>{editing ? "Done" : "Customise"}</button>
        </>} />
      <div className="flex-1 overflow-auto">
        {boot.folders.length === 0 && (
          <div className="mx-6 mt-5 p-4 border border-accent flex items-center justify-between gap-4">
            <div>
              <div className="h-serif text-[16px]">Connect your research folders</div>
              <div className="text-muted">Research Workspace indexes the files where they already are. Nothing is copied, moved or changed.</div>
            </div>
            <a className="btn-primary" href={href("settings/folders")}>Connect Research Folder</a>
          </div>
        )}
        {!data ? <div className="p-6 label">Loading</div> : (
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-x-8 gap-y-6 px-6 py-5">
            {keys.map((k) => {
              const w = WIDGETS.find((x) => x.key === k)!;
              const isHidden = hidden.includes(k);
              if (isHidden && !editing) return null;
              return (
                <section key={k} data-widget={k} className={(w.wide ? "xl:col-span-2 " : "") + (isHidden ? "opacity-40" : "")}>
                  <SectionHead title={w.title} right={editing ? <>
                    <IconBtn icon="up" title="Move up" onClick={() => move(k, -1)} />
                    <IconBtn icon="down" title="Move down" onClick={() => move(k, 1)} />
                    <button className="btn-ghost" onClick={() => setHidden(isHidden ? hidden.filter((h) => h !== k) : [...hidden, k])}>{isHidden ? "Show" : "Hide"}</button>
                  </> : widgetLink(k)} />
                  {!isHidden && <Widget k={k} d={data} reload={reload} fail={fail} toast={toast} />}
                </section>
              );
            })}
          </div>
        )}
      </div>
    </>
  );
}

function widgetLink(k: string) {
  const to: Record<string, [string, string]> = {
    projects: ["projects", "All projects"], continue: ["library?reading=reading", "Reading"], tasks: ["tasks", "All tasks"],
    deadlines: ["publications", "Publications"], recent_docs: ["library", "Library"], recent_notes: ["notes", "All notes"], quotes: ["library?mode=quotes", "All quotations"],
    inbox: ["notes?inbox=1", "Inbox"], classify: ["library?type=unclassified", "Show"],
  };
  const t = to[k];
  return t ? <a className="label hover:text-ink" href={"#/" + t[0]}>{t[1]} →</a> : null;
}

function Widget({ k, d, reload, fail, toast }: { k: string; d: OverviewData; reload: () => void; fail: (e: unknown) => void; toast: (t: string, k?: any) => void }) {
  switch (k) {
    case "capture": return <Capture onSaved={() => { toast("Idea captured. It waits in the notes inbox.", "ok"); reload(); }} fail={fail} />;
    case "projects":
      return d.projects.length === 0 ? <p className="text-muted">No active projects.</p> : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 border-l border-t border-line">
          {d.projects.map((p, i) => (
            <a key={p.id} href={href("projects/" + p.id)} className="block p-3 border-r border-b border-line hover:bg-paper">
              <div className="label mb-1">{String(i + 1).padStart(2, "0")}</div>
              <div className="h-serif text-[16px] leading-snug">{p.name}</div>
              {p.subtitle && <div className="text-muted text-[12px] mt-0.5 line-clamp-2">{p.subtitle}</div>}
              <div className="mono text-muted mt-2">{p.n_docs} sources · {p.n_notes} notes · {p.n_tasks} open tasks</div>
            </a>
          ))}
        </div>
      );
    case "continue":
      return d.continue.length === 0 ? <p className="text-muted">Documents you open in the reader appear here with the page you stopped on.</p> : (
        <ul>
          {d.continue.map((c) => (
            <li key={c.id}>
              <a href={href("read/" + c.id)} className="flex items-baseline gap-3 py-1.5 border-b border-line row-hover">
                <span className="flex-1 min-w-0">
                  <span className="block truncate font-serif text-[14px]">{docTitle(c)}</span>
                  <span className="block truncate text-muted text-[12px]">{cite(c)}</span>
                </span>
                <span className="mono text-muted whitespace-nowrap">{c.ext === "pdf" ? `PDF p. ${c.last_page + 1}${c.page_count ? ` / ${c.page_count}` : ""}` : "." + c.ext}</span>
              </a>
            </li>
          ))}
        </ul>
      );
    case "tasks":
      return d.tasks.length === 0 ? <p className="text-muted">No open tasks. <a className="underline" href={href("tasks")}>Add one</a>.</p> : (
        <ul>
          {d.tasks.map((t) => {
            const overdue = t.due && t.due < new Date().toISOString().slice(0, 10);
            return (
              <li key={t.id} className="flex items-center gap-2.5 py-1.5 border-b border-line">
                <input type="checkbox" aria-label={`Mark done: ${t.title}`} checked={false} onChange={() => api.patch("/tasks/" + t.id, { done: true }).then(reload).catch(fail)} />
                <span className="flex-1 min-w-0 truncate">{t.title}{t.project_name && <span className="text-muted"> · {t.project_name}</span>}</span>
                {t.due && <span className={"mono whitespace-nowrap " + (overdue ? "text-accent2" : "text-muted")}>{fmtDate(t.due)}</span>}
              </li>
            );
          })}
        </ul>
      );
    case "deadlines":
      return !d.deadlines || d.deadlines.length === 0 ? <p className="text-muted">No open submission deadlines. Deadlines of drafts recorded under Publications appear here.</p> : (
        <ul>
          {d.deadlines.map((p) => {
            const late = p.deadline < new Date().toISOString().slice(0, 10);
            return (
              <li key={p.id}><a href={href("publications/" + p.id)} className="flex items-baseline gap-3 py-1.5 border-b border-line row-hover">
                <span className="flex-1 min-w-0 truncate">{p.title}{p.venue && <span className="text-muted"> · {p.venue}</span>}</span>
                <span className={"mono whitespace-nowrap " + (late ? "text-accent2" : "text-muted")}>{fmtDate(p.deadline)}{late ? " (passed)" : ""}</span>
              </a></li>
            );
          })}
        </ul>
      );
    case "recent_docs":
      return d.recent_docs.length === 0 ? <p className="text-muted">No documents yet.</p> : (
        <ul>
          {d.recent_docs.map((r) => (
            <li key={r.id}>
              <a href={href("read/" + r.id)} className="flex items-baseline gap-3 py-1.5 border-b border-line row-hover">
                <span className="flex-1 min-w-0 truncate">{docTitle(r)} <span className="text-muted">{cite(r)}</span></span>
                <span className="mono text-muted whitespace-nowrap">{TYPE_LABEL[r.doc_type] || r.doc_type} · {fmtDate(r.added_at)}</span>
              </a>
            </li>
          ))}
        </ul>
      );
    case "recent_notes":
      return d.recent_notes.length === 0 ? <p className="text-muted">No notes yet. <a className="underline" href={href("notes")}>Write one</a>.</p> : (
        <ul>
          {d.recent_notes.map((n) => (
            <li key={n.id}>
              <a href={href("notes/" + n.id)} className="block py-1.5 border-b border-line row-hover">
                <div className="flex items-baseline gap-3">
                  <span className="flex-1 truncate font-serif text-[14px]">{n.title || "Untitled note"}</span>
                  <span className="mono text-muted whitespace-nowrap">{KIND_LABEL[n.kind]} · {fmtDate(n.updated_at)}</span>
                </div>
                {n.excerpt && <div className="text-muted text-[12px] truncate">{n.excerpt}</div>}
              </a>
            </li>
          ))}
        </ul>
      );
    case "quotes":
      return d.quotes.length === 0 ? <p className="text-muted">Select text in the reader and choose Quote to save an exact quotation with its page.</p> : (
        <ul>
          {d.quotes.map((q) => (
            <li key={q.id} className="py-2 border-b border-line">
              <a href={href("read/" + q.doc_id, { page: q.page_index + 1, ann: q.id })} className="block hover:text-accent">
                <blockquote className="font-serif text-[14px] leading-snug border-l-2 border-accent2 pl-3 line-clamp-3">“{q.text}”</blockquote>
              </a>
              <div className="mono text-muted mt-1 pl-3.5">
                {cite({ authors: q.doc_authors, year: q.doc_year }) || docTitle({ title: q.doc_title })} · {pagePlace(q)}
                {q.printed_page && <> · printed p. {q.printed_page} {q.printed_verified ? "(verified)" : "(unverified)"}</>}
              </div>
            </li>
          ))}
        </ul>
      );
    case "inbox":
      return d.inbox.length === 0 ? <p className="text-muted">Nothing waiting. Captured ideas land here until you sort them.</p> : (
        <ul>
          {d.inbox.map((n) => (
            <li key={n.id}>
              <a href={href("notes/" + n.id)} className="flex items-baseline gap-3 py-1.5 border-b border-line row-hover">
                <span className="flex-1 truncate">{n.title || n.excerpt || "Untitled"}</span>
                <span className="mono text-muted whitespace-nowrap">{fmtDate(n.created_at)}</span>
              </a>
            </li>
          ))}
        </ul>
      );
    case "classify":
      return d.total_docs === 0 ? <Empty title="No documents indexed yet" /> : (
        <div className="flex items-baseline gap-4">
          <div className="h-serif text-[30px] leading-none">{d.unclassified}</div>
          <div className="flex-1 text-muted">of {d.total_docs} documents have no document type yet.</div>
          {d.unclassified > 0 && <button className="btn" onClick={() => nav("library", { type: "unclassified" })}>Classify</button>}
        </div>
      );
  }
  return null;
}

function Capture({ onSaved, fail }: { onSaved: () => void; fail: (e: unknown) => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const save = async () => {
    const t = text.trim();
    if (!t) return;
    setBusy(true);
    try {
      const first = t.split("\n")[0].slice(0, 80);
      await api.post("/notes", { title: first, body: t.includes("\n") || t.length > 80 ? t : "", inbox: true, kind: "idea" });
      setText("");
      onSaved();
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  return (
    <div className="flex gap-2 items-start">
      <textarea className="input flex-1 font-serif text-[14px]" rows={2} aria-label="Quick capture" placeholder="Write down an idea. Sort it later. (Cmd+Enter to save)"
        value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) save(); }} />
      <button className="btn-primary" disabled={busy || !text.trim()} onClick={save}>Capture</button>
    </div>
  );
}
