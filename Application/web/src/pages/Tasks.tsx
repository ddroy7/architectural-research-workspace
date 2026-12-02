// Research Tasks: a list grouped by due date and a month calendar. Tasks can wait for other tasks.
// Also exports TaskList and AddTask for project pages.
import { useState } from "react";
import { api, fmtDate, type CalendarData, type Task } from "../api";
import { href, useApp, useUi } from "../store";
import { Empty, ErrorNote, Icon, IconBtn, Inline, Modal, PageHeader, useLoad } from "../ui";

const KINDS: Record<string, string> = { task: "Task", reading: "Reading", milestone: "Milestone", deadline: "Deadline" };
const PRIORITY: Record<number, string> = { 1: "High", 2: "Normal", 3: "Low" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

export function groupTasks(tasks: Task[]): { title: string; warn?: boolean; items: Task[] }[] {
  const today = iso(new Date());
  const week = iso(new Date(Date.now() + 7 * 864e5));
  const open = tasks.filter((t) => !t.done);
  const g = [
    { title: "Overdue", warn: true, items: open.filter((t) => t.due && t.due < today) },
    { title: "Today", items: open.filter((t) => t.due === today) },
    { title: "Next 7 days", items: open.filter((t) => t.due && t.due > today && t.due <= week) },
    { title: "Later", items: open.filter((t) => t.due && t.due > week) },
    { title: "No date", items: open.filter((t) => !t.due) },
    { title: "Done", items: tasks.filter((t) => t.done).sort((a, b) => (b.done_at || "").localeCompare(a.done_at || "")) },
  ];
  return g.filter((x) => x.items.length);
}

export function AddTask({ projectId, onAdded, initialDue = "" }: { projectId?: number; onAdded: () => void; initialDue?: string }) {
  const { boot, fail } = useApp();
  const [title, setTitle] = useState("");
  const [due, setDue] = useState(initialDue);
  const [kind, setKind] = useState("task");
  const [priority, setPriority] = useState(2);
  const [project, setProject] = useState<string>(projectId ? String(projectId) : "");
  const add = async () => {
    if (!title.trim()) return;
    try {
      await api.post("/tasks", { title, due: due || null, kind, priority, project_id: project ? Number(project) : null });
      setTitle(""); setDue(initialDue);
      onAdded();
    } catch (e) { fail(e); }
  };
  return (
    <form className="flex flex-wrap items-center gap-1.5" onSubmit={(e) => { e.preventDefault(); add(); }} data-add-task>
      <input className="input flex-1 min-w-[220px]" placeholder="Add a task, reading, milestone or deadline" aria-label="New task" value={title} onChange={(e) => setTitle(e.target.value)} />
      <select className="input w-auto" aria-label="Kind" value={kind} onChange={(e) => setKind(e.target.value)}>{Object.entries(KINDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
      <select className="input w-auto" aria-label="Priority" value={priority} onChange={(e) => setPriority(Number(e.target.value))}>{[1, 2, 3].map((p) => <option key={p} value={p}>{PRIORITY[p]} priority</option>)}</select>
      {!projectId && (
        <select className="input w-auto max-w-[180px]" aria-label="Project" value={project} onChange={(e) => setProject(e.target.value)}>
          <option value="">No project</option>
          {boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      )}
      <input type="date" className="input w-auto mono" aria-label="Due date" value={due} onChange={(e) => setDue(e.target.value)} />
      <button className="btn-primary" disabled={!title.trim()}>Add</button>
    </form>
  );
}

export function TaskList({ tasks, reload, showProject = true }: { tasks: Task[]; reload: () => void; showProject?: boolean }) {
  const { fail, toast } = useApp();
  const [showDone, setShowDone] = useState(false);
  const [deps, setDeps] = useState<Task | null>(null);
  const patch = (id: number, b: Record<string, unknown>) => api.patch("/tasks/" + id, b).then(reload).catch(fail);
  const today = iso(new Date());
  return (
    <div>
      {groupTasks(tasks).map((g) => (
        <section key={g.title} className="mb-5" data-task-group={g.title}>
          <div className="flex items-center h-7 border-b border-line">
            <span className={"label " + (g.warn ? "text-accent2" : "text-ink")}>{g.title}</span>
            <span className="mono text-muted ml-2">{g.items.length}</span>
            {g.title === "Done" && <button className="label ml-auto hover:text-ink" onClick={() => setShowDone(!showDone)}>{showDone ? "Hide" : "Show"}</button>}
          </div>
          {(g.title !== "Done" || showDone) && g.items.map((t) => (
            <div key={t.id} data-task={t.id} className="group flex items-center gap-2.5 min-h-9 border-b border-line">
              <input type="checkbox" aria-label={t.done ? `Reopen: ${t.title}` : `Mark done: ${t.title}`} checked={!!t.done} onChange={(e) => patch(t.id, { done: e.target.checked })} />
              <span className={"w-1.5 h-1.5 rounded-full shrink-0 " + (t.priority === 1 ? "bg-accent2" : t.priority === 3 ? "bg-line" : "bg-transparent")} title={PRIORITY[t.priority] + " priority"} />
              <div className={"flex-1 min-w-0 " + (t.done ? "line-through text-muted" : "")}><Inline value={t.title} label="Task title" onSave={(v) => v.trim() && patch(t.id, { title: v.trim() })} /></div>
              {!t.done && (t.depends_on?.length || 0) > 0 && (
                <button className={"chip " + (t.blocked ? "border-accent2 text-accent2" : "")} data-blocked={t.blocked ? 1 : 0} onClick={() => setDeps(t)}
                  title={"Waits for: " + t.depends_on!.map((d) => (d.done ? "done: " : "open: ") + d.title).join("; ")}>
                  {t.blocked ? `Blocked · waits for ${t.depends_on!.filter((d) => !d.done).length}` : "Ready · earlier tasks done"}
                </button>
              )}
              {t.kind !== "task" && <span className="chip">{KINDS[t.kind] || t.kind}</span>}
              {showProject && t.project_name && <a className="text-muted text-[12px] hover:text-accent truncate max-w-[200px]" href={href("projects/" + t.project_id)}>{t.project_name}</a>}
              <input type="date" aria-label="Due date" className={"bg-transparent mono text-[11.5px] w-[112px] " + (!t.done && t.due && t.due < today ? "text-accent2" : "text-muted")} value={t.due || ""} title={t.due ? fmtDate(t.due) : "No due date"} onChange={(e) => patch(t.id, { due: e.target.value || null })} />
              <IconBtn icon="link" title="Choose the tasks this one waits for" className="opacity-0 group-hover:opacity-100 focus:opacity-100" onClick={() => setDeps(t)} />
              <IconBtn icon="trash" title="Delete task" className="opacity-0 group-hover:opacity-100 focus:opacity-100" onClick={() => api.del("/tasks/" + t.id).then(() => { reload(); toast("Task deleted.", "info", { label: "Undo", run: () => api.post("/tasks", { title: t.title, detail: t.detail, project_id: t.project_id, doc_id: t.doc_id, kind: t.kind, priority: t.priority, due: t.due }).then(reload).catch(fail) }); }).catch(fail)} />
            </div>
          ))}
        </section>
      ))}
      {deps && <DepsModal task={deps} onClose={() => setDeps(null)} onSaved={() => { setDeps(null); reload(); }} />}
    </div>
  );
}

/** Choose which other tasks must be finished first. The server refuses circles. */
function DepsModal({ task, onClose, onSaved }: { task: Task; onClose: () => void; onSaved: () => void }) {
  const { fail } = useApp();
  const { data } = useLoad<Task[]>(() => api.get("/tasks"), []);
  const [sel, setSel] = useState<Set<number>>(new Set((task.depends_on || []).map((d) => d.id)));
  const [text, setText] = useState("");
  const others = (data || []).filter((t) => t.id !== task.id && (!t.done || sel.has(t.id)) && t.title.toLowerCase().includes(text.toLowerCase()));
  const toggle = (id: number) => setSel((old) => { const n = new Set(old); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const save = () => api.patch("/tasks/" + task.id, { depends_on: [...sel] }).then(onSaved).catch(fail);
  return (
    <Modal title="This task waits for" onClose={onClose} footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" onClick={save}>Save</button></>}>
      <p className="text-muted mb-3">“{task.title}” is shown as blocked until every task ticked here is done. You can still mark it done yourself at any time.</p>
      <input className="input mb-2" placeholder="Filter tasks" aria-label="Filter tasks" value={text} onChange={(e) => setText(e.target.value)} />
      <div className="border-t border-line" data-dep-list>
        {data && others.length === 0 && <p className="text-muted py-3">No other open tasks.</p>}
        {others.map((t) => (
          <label key={t.id} className="flex items-center gap-2 min-h-8 border-b border-line">
            <input type="checkbox" checked={sel.has(t.id)} onChange={() => toggle(t.id)} />
            <span className={"flex-1 min-w-0 truncate " + (t.done ? "line-through text-muted" : "")}>{t.title}</span>
            {t.project_name && <span className="text-muted text-[12px] truncate max-w-[160px]">{t.project_name}</span>}
            {t.due && <span className="mono text-muted text-[11px]">{fmtDate(t.due)}</span>}
          </label>
        ))}
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------- calendar

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function Calendar({ stamp, reload }: { stamp: number; reload: () => void }) {
  const { fail } = useApp();
  const now = new Date();
  const [ym, setYm] = useState<[number, number]>([now.getFullYear(), now.getMonth()]);
  const [day, setDay] = useState<string>("");
  const first = new Date(ym[0], ym[1], 1);
  const start = new Date(ym[0], ym[1], 1 - ((first.getDay() + 6) % 7));           // the Monday on or before the 1st
  const lastDay = new Date(ym[0], ym[1] + 1, 0);
  const weeks = Math.ceil((((first.getDay() + 6) % 7) + lastDay.getDate()) / 7);
  const days = Array.from({ length: weeks * 7 }, (_, i) => new Date(start.getFullYear(), start.getMonth(), start.getDate() + i));
  const from = iso(days[0]), to = iso(days[days.length - 1]);
  const { data, error, reload: reloadCal } = useLoad<CalendarData>(() => api.get("/calendar", { from, to }), [from, to, stamp]);
  const today = iso(now);
  const move = (d: number) => setYm(([y, m]) => { const n = new Date(y, m + d, 1); return [n.getFullYear(), n.getMonth()]; });
  const done = (t: Task, v: boolean) => api.patch("/tasks/" + t.id, { done: v }).then(() => { reloadCal(); reload(); }).catch(fail);

  return (
    <div className="px-6 py-5" data-calendar={`${ym[0]}-${String(ym[1] + 1).padStart(2, "0")}`}>
      <div className="flex items-center gap-2 mb-3">
        <IconBtn icon="chevL" title="Previous month" onClick={() => move(-1)} />
        <h2 className="h-serif text-[20px] w-[190px] text-center" data-month>{MONTHS[ym[1]]} {ym[0]}</h2>
        <IconBtn icon="chevR" title="Next month" onClick={() => move(1)} />
        <button className="btn" onClick={() => setYm([now.getFullYear(), now.getMonth()])}>This month</button>
        <div className="flex-1" />
        {data && data.undated_open > 0 && <span className="mono text-muted" data-undated>{data.undated_open} open task{data.undated_open === 1 ? "" : "s"} without a date not shown</span>}
      </div>
      {error && <ErrorNote text={error} />}
      <div className="grid grid-cols-7 border-l border-t border-line">
        {WEEKDAYS.map((w) => <div key={w} className="label h-7 flex items-center px-2 border-r border-b border-line">{w}</div>)}
        {days.map((d) => {
          const k = iso(d);
          const tasks = (data?.tasks || []).filter((t) => (t.due || "").slice(0, 10) === k);
          const pubs = (data?.deadlines || []).filter((p) => p.deadline.slice(0, 10) === k);
          const other = d.getMonth() !== ym[1];
          return (
            <div key={k} data-day={k} className={"min-h-[104px] border-r border-b border-line p-1.5 " + (other ? "bg-wash/40 " : "") + (day === k ? "outline outline-1 -outline-offset-1 outline-accent" : "")}>
              <button className={"mono text-[11px] w-6 h-6 rounded-full hover:bg-wash " + (k === today ? "bg-accent text-paper hover:bg-accent " : other ? "text-muted/60 " : "text-muted ")}
                title={`Add a task due on ${fmtDate(k)}`} aria-label={`Choose ${fmtDate(k)}`} onClick={() => setDay(day === k ? "" : k)}>{d.getDate()}</button>
              {tasks.map((t) => (
                <label key={t.id} data-cal-task={t.id} title={t.title + (t.project_name ? " · " + t.project_name : "") + (t.blocked ? " · blocked, waits for another task" : "")}
                  className={"flex items-start gap-1.5 text-[12px] leading-snug mt-1 " + (t.done ? "line-through text-muted" : k < today ? "text-accent2" : "")}>
                  <input type="checkbox" className="mt-[3px]" checked={!!t.done} aria-label={t.done ? `Reopen: ${t.title}` : `Mark done: ${t.title}`} onChange={(e) => done(t, e.target.checked)} />
                  <span className="min-w-0 break-words">{t.kind !== "task" && <span className="label mr-1">{KINDS[t.kind] || t.kind}</span>}{t.title}{t.blocked ? <span className="label text-accent2 ml-1">blocked</span> : null}</span>
                </label>
              ))}
              {pubs.map((p) => (
                <a key={"p" + p.id} data-cal-pub={p.id} href={href("publications/" + p.id)} title={`Submission deadline: ${p.title}${p.venue ? " · " + p.venue : ""}`}
                  className={"block text-[12px] leading-snug mt-1 pl-1.5 border-l-2 border-accent2 hover:text-accent " + (k < today ? "text-accent2" : "")}>
                  <span className="label mr-1">Submission</span>{p.title}
                </a>
              ))}
            </div>
          );
        })}
      </div>
      <div className="mt-4 max-w-[920px]">
        <div className="label mb-1.5">{day ? `New task due on ${fmtDate(day)}` : "New task (click a day number to set its date)"}</div>
        <AddTask key={day} initialDue={day} onAdded={() => { reloadCal(); reload(); }} />
      </div>
      <p className="text-muted mt-3 text-[12px]">Shown: tasks, readings, milestones and deadlines by due date, and the submission deadlines of publications that are still a draft or in revision.</p>
    </div>
  );
}

export default function Tasks() {
  const { data, error, reload } = useLoad<Task[]>(() => api.get("/tasks"), []);
  const [view, setView] = useUi<"list" | "calendar">("taskView", "list");
  const [stamp, setStamp] = useState(0);
  return (
    <>
      <PageHeader kicker="11 · Research Tasks" title="Tasks" sub="Tasks, readings, milestones and deadlines across all projects."
        right={<div className="flex border border-line rounded overflow-hidden" role="tablist">
          {([["list", "List", "list"], ["calendar", "Calendar", "calendar"]] as const).map(([k, l, ic]) => (
            <button key={k} role="tab" aria-selected={view === k} onClick={() => setView(k)} className={"h-7 px-3 text-[12px] inline-flex items-center gap-1.5 " + (view === k ? "bg-accent text-paper" : "bg-paper hover:bg-wash")}><Icon name={ic} size={12} /> {l}</button>
          ))}
        </div>} />
      <div className="flex-1 overflow-auto">
        {view === "calendar" ? <Calendar stamp={stamp} reload={() => { reload(); setStamp((x) => x + 1); }} /> : (
          <div className="max-w-[920px] px-6 py-5">
            <div className="mb-6"><AddTask onAdded={reload} /></div>
            {error && <ErrorNote text={error} />}
            {data && data.length === 0 && <Empty title="No tasks yet">Add the next thing to read or write above.</Empty>}
            {data && <TaskList tasks={data} reload={reload} />}
          </div>
        )}
      </div>
    </>
  );
}
