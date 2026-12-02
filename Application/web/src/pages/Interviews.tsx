// Interviews: private participant records, transcripts, thematic coding and cross-interview comparison.
// Participants appear under their code (P01 ...) everywhere unless "Show identities" is switched on for this visit.
import { useEffect, useMemo, useRef, useState } from "react";
import { api, cite, CONSENT_LABEL, docTitle, fmtDate, type Consent, type Doc, type Interview, type InterviewRow, type IvCode, type IvGroup, type IvMedia, type IvMediaCandidate, type IvSegment, type Participant } from "../api";
import { href, nav, useApp } from "../store";
import { ListHint, AutoTextarea, download, Empty, ErrorNote, Field, Icon, IconBtn, Inline, Menu, Modal, PageHeader, SidePanel, useDebounced, useLoad } from "../ui";
import { browserCopy, draftTime, RecoveredBar, SaveLabel, useAutosave } from "../autosave";
import { Markdown } from "../markdown";

const CONSENT_COLOR: Record<Consent, string> = { none: "var(--accent2)", requested: "var(--muted)", given: "var(--accent)", withdrawn: "var(--accent2)" };
const COLORS = ["yellow", "green", "blue", "red"];
let showIdentities = false; // remembered only while the page stays open

function useIdentities(): [boolean, (v: boolean) => void] {
  const [v, setV] = useState(showIdentities);
  return [v, (x) => { showIdentities = x; setV(x); }];
}
function IdentityToggle({ on, set }: { on: boolean; set: (v: boolean) => void }) {
  return <label className="flex items-center gap-1.5 mono text-[11px]" title="Names and private notes stay hidden unless this is ticked. The setting is not remembered."><input type="checkbox" checked={on} onChange={(e) => set(e.target.checked)} /> Show identities</label>;
}
function ConsentBadge({ c }: { c: Consent | null }) {
  const k = c || "none";
  return <span className="mono text-[10px] uppercase tracking-wider whitespace-nowrap" style={{ color: CONSENT_COLOR[k] }}>{CONSENT_LABEL[k]}</span>;
}

export default function Interviews() {
  const { route } = useApp();
  const a = route.parts[1];
  if (a && /^\d+$/.test(a)) return <InterviewPage key={a} id={Number(a)} />;
  return <Home />;
}

function Home() {
  const { route, boot, fail } = useApp();
  const tab = route.query.tab === "participants" || route.query.tab === "themes" ? route.query.tab : "interviews";
  const [ids, setIds] = useIdentities();
  const [creating, setCreating] = useState(false);
  return (
    <>
      <PageHeader kicker="08 · Interviews" title="Interviews"
        right={<>
          <IdentityToggle on={ids} set={setIds} />
          <div className="flex border border-line rounded overflow-hidden mx-2" role="tablist">
            {([["interviews", "Interviews"], ["participants", "Participants"], ["themes", "Themes and comparison"]] as const).map(([k, l]) => (
              <button key={k} role="tab" aria-selected={tab === k} onClick={() => nav("interviews", k === "interviews" ? {} : { tab: k })} className={"h-7 px-3 text-[12px] " + (tab === k ? "bg-accent text-paper" : "bg-paper hover:bg-wash")}>{l}</button>
            ))}
          </div>
          <button className="btn-primary" onClick={() => setCreating(true)}><Icon name="plus" size={12} /> New interview</button>
        </>} />
      <div className="px-6 py-2 border-b border-line text-[12px] text-muted shrink-0">Interview material stays on this computer. Participants are shown by code. Nothing here is generated: transcripts, passages and findings are exactly what you enter.</div>
      <div className="flex-1 overflow-auto">{tab === "participants" ? <Participants ids={ids} /> : tab === "themes" ? <Themes /> : <List ids={ids} />}</div>
      {creating && <NewInterview ids={ids} projects={boot.projects} onClose={() => setCreating(false)} onDone={(i) => nav("interviews/" + i.id)} fail={fail} />}
    </>
  );
}

function List({ ids }: { ids: boolean }) {
  const { data, error } = useLoad<InterviewRow[]>(() => api.get("/interviews", { identities: ids }), [ids]);
  if (error) return <ErrorNote text={error} />;
  return (
    <div className="px-6 py-5 max-w-[1040px]">
      {data && data.length === 0 && <Empty title="No interviews yet">Create an interview, paste or import its transcript, then mark passages with themes.</Empty>}
      <div className="border-t border-line">
        {data?.map((i) => (
          <a key={i.id} href={href("interviews/" + i.id)} data-interview={i.id} className="grid grid-cols-[70px_1fr_auto] gap-4 py-3.5 border-b border-line hover:bg-paper px-2 -mx-2">
            <span className="mono pt-1">{i.participant_code || "no code"}</span>
            <span><span className="block h-serif text-[17px]">{i.title}</span><span className="block text-muted">{[ids && i.participant_name, i.setting, i.project_name].filter(Boolean).join(" · ")}</span></span>
            <span className="mono text-muted text-right whitespace-nowrap">{i.date ? fmtDate(i.date) : "no date"} · {i.n_segments} coded passages<br /><ConsentBadge c={i.consent} /></span>
          </a>
        ))}
      </div>
    </div>
  );
}

function NewInterview({ ids, projects, onClose, onDone, fail }: { ids: boolean; projects: { id: number; name: string }[]; onClose: () => void; onDone: (i: Interview) => void; fail: (e: unknown) => void }) {
  const { data: people, reload } = useLoad<Participant[]>(() => api.get("/participants", { identities: ids }), [ids]);
  const [f, setF] = useState({ title: "", date: "", participant_id: "", project_id: "" });
  const newPerson = () => api.post<Participant>("/participants", {}).then((p) => { reload(); setF((x) => ({ ...x, participant_id: String(p.id) })); }).catch(fail);
  return (
    <Modal title="New interview" onClose={onClose} footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!f.title.trim()} onClick={() => api.post<Interview>("/interviews", { ...f, participant_id: f.participant_id || null, project_id: f.project_id || null }).then(onDone).catch(fail)}>Create interview</button></>}>
      <Field label="Title"><input autoFocus className="input" placeholder="For example: Interview on water outages" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Date"><input type="date" className="input mono" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} /></Field>
        <Field label="Research project"><select className="input" value={f.project_id} onChange={(e) => setF({ ...f, project_id: e.target.value })}><option value="">None</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
      </div>
      <Field label="Participant">
        <div className="flex gap-2"><select className="input flex-1" aria-label="Participant" value={f.participant_id} onChange={(e) => setF({ ...f, participant_id: e.target.value })}><option value="">Not recorded yet</option>{people?.map((p) => <option key={p.id} value={p.id}>{p.code}{ids && p.name ? ` · ${p.name}` : ""}{p.background ? ` · ${p.background}` : ""}</option>)}</select>
          <button className="btn" type="button" onClick={newPerson}>New participant code</button></div>
      </Field>
    </Modal>
  );
}

// ---------------------------------------------------------------- participants

function Participants({ ids }: { ids: boolean }) {
  const { fail, confirm } = useApp();
  const { data, error, reload } = useLoad<Participant[]>(() => api.get("/participants", { identities: ids }), [ids]);
  const patch = (p: Participant, body: Record<string, unknown>) => api.patch("/participants/" + p.id, body).then(reload).catch(fail);
  if (error) return <ErrorNote text={error} />;
  return (
    <div className="px-6 py-5" data-participants>
      <div className="flex items-center gap-3 mb-3">
        <p className="text-muted flex-1 max-w-[76ch]">Each participant has a code that is used in transcripts lists, comparisons and exports. The name and private notes are stored only here, are shown only with “Show identities”, and are left out of every export unless you ask for them.</p>
        <button className="btn-primary" onClick={() => api.post("/participants", {}).then(reload).catch(fail)}><Icon name="plus" size={12} /> New participant</button>
      </div>
      {data && data.length === 0 && <Empty title="No participants yet" />}
      {data && data.length > 0 && (
        <table className="w-full border-collapse text-[12.5px]">
          <thead><tr className="label text-left border-b border-line"><th className="font-normal h-7 w-20">Code</th><th className="font-normal w-[18%]">Name (private)</th><th className="font-normal">Professional background</th><th className="font-normal w-[190px]">Consent</th><th className="font-normal w-[130px]">Consent date</th><th className="font-normal w-[22%]">Private notes</th><th className="font-normal w-16 text-right">Interviews</th><th className="w-8" /></tr></thead>
          <tbody>
            {data.map((p) => (
              <tr key={p.id} data-participant={p.id} className="border-b border-line align-top">
                <td className="py-1.5"><Inline className="mono" label="Code" value={p.code} onSave={(v) => v.trim() && patch(p, { code: v.trim() })} /></td>
                <td>{ids ? <Inline label="Name" placeholder="Name" value={p.name} onSave={(v) => patch(p, { name: v })} /> : <span className="text-muted">hidden</span>}</td>
                <td><Inline multiline label="Professional background" placeholder="As far as it may be reported" value={p.background} onSave={(v) => patch(p, { background: v })} /></td>
                <td><select className="input" aria-label="Consent" style={{ color: CONSENT_COLOR[p.consent] }} value={p.consent} onChange={(e) => patch(p, { consent: e.target.value })}>{(Object.keys(CONSENT_LABEL) as Consent[]).map((c) => <option key={c} value={c}>{CONSENT_LABEL[c]}</option>)}</select>
                  <Inline label="Consent note" className="text-[12px] text-muted" placeholder="Form, scope, conditions" value={p.consent_note} onSave={(v) => patch(p, { consent_note: v })} /></td>
                <td><input type="date" aria-label="Consent date" className="input mono" value={p.consent_date || ""} onChange={(e) => patch(p, { consent_date: e.target.value || null })} /></td>
                <td>{ids ? <Inline multiline label="Private notes" placeholder="Contact, anything identifying" value={p.private_notes} onSave={(v) => patch(p, { private_notes: v })} /> : <span className="text-muted">hidden</span>}</td>
                <td className="mono text-right pt-2">{p.n_interviews}</td>
                <td><IconBtn icon="trash" title="Delete participant record" onClick={async () => { if (await confirm({ title: `Delete participant ${p.code}?`, body: "The participant record with name, consent and private notes is deleted. Their interviews stay, without a participant.", confirm: "Delete", danger: true })) api.del("/participants/" + p.id).then(reload).catch(fail); }} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- themes (codes) and cross-interview comparison

function Themes() {
  const { boot, fail, confirm, prompt } = useApp();
  const [project, setProject] = useState("");
  const { data: codes, reload: reloadCodes } = useLoad<IvCode[]>(() => api.get("/interview-codes"), []);
  const { data: groups, error, reload } = useLoad<IvGroup[]>(() => api.get("/interviews/compare", { project }), [project]);
  const refresh = () => { reloadCodes(); reload(); };
  const patch = (c: IvCode, body: Record<string, unknown>) => api.patch("/interview-codes/" + c.id, body).then(refresh).catch(fail);
  const add = async () => { const name = await prompt({ title: "New theme (coding category)", label: "Name", confirm: "Create" }); if (name?.trim()) api.post("/interview-codes", { name: name.trim() }).then(refresh).catch(fail); };
  const withNames = async () => { if (await confirm({ title: "Export with participant names?", body: "The CSV file will contain real names next to the codes. Keep it on this computer and do not share it.", confirm: "Export with names", danger: true })) download("/api/export/interviews?format=csv&identities=1&download=1" + (project ? "&project=" + project : "")); };
  if (error) return <ErrorNote text={error} />;
  const byId = new Map<number | null, IvGroup>((groups || []).map((g) => [g.code.id, g]));
  const loose = byId.get(null);
  return (
    <div className="px-6 py-5 max-w-[1040px]" data-themes>
      <div className="flex items-center gap-2 mb-4 flex-wrap">
        <button className="btn-primary" onClick={add}><Icon name="plus" size={12} /> New theme</button>
        <select className="input w-auto max-w-[220px]" aria-label="Project" value={project} onChange={(e) => setProject(e.target.value)}><option value="">All projects</option>{boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
        <div className="flex-1" />
        <Menu align="right" title="Export" button={<><Icon name="download" size={12} /> Export (anonymised) <Icon name="chevD" size={10} /></>} items={[
          { label: "Findings by theme (Markdown)", onClick: () => download("/api/export/interviews?format=md&download=1" + (project ? "&project=" + project : "")) },
          { label: "All coded passages (CSV)", onClick: () => download("/api/export/interviews?format=csv&download=1" + (project ? "&project=" + project : "")) },
          { sep: true, label: "" }, { label: "CSV with participant names…", danger: true, onClick: withNames },
        ]} />
      </div>
      {codes && codes.length === 0 && <Empty title="No themes yet">Themes are the categories you code passages with. Create them here or while reading a transcript.</Empty>}
      {codes?.map((c) => {
        const g = byId.get(c.id);
        return (
          <section key={c.id} className="mb-7" data-theme={c.id}>
            <div className="flex items-center gap-2 border-b border-ink/70 min-h-9">
              <span className="w-3 h-3 shrink-0" style={{ background: `var(--hl-${c.color})` }} />
              <div className="flex-1 min-w-0"><Inline className="h-serif text-[18px]" label="Theme name" value={c.name} onSave={(v) => v.trim() && patch(c, { name: v.trim() })} /></div>
              <span className="mono text-muted whitespace-nowrap">{g?.segments.length || 0} passages · {g?.participants.length || 0} participants</span>
              <Menu className="px-1 text-muted hover:text-ink" align="right" title={`Theme ${c.name}`} button={<Icon name="more" />} items={[...COLORS.map((col) => ({ label: `Colour: ${col}`, checked: c.color === col, onClick: () => patch(c, { color: col }) })), { sep: true, label: "" },
                { label: "Delete theme…", danger: true, onClick: async () => { if (await confirm({ title: `Delete the theme “${c.name}”?`, body: "Passages coded with it are kept as uncoded passages. Your finding text for this theme is deleted.", confirm: "Delete theme", danger: true })) api.del("/interview-codes/" + c.id).then(refresh).catch(fail); } }]} />
            </div>
            <Inline className="text-muted mt-1" label="Description" placeholder="What belongs under this theme" value={c.description} onSave={(v) => patch(c, { description: v })} />
            <label className="block mt-2"><span className="label">My finding across interviews</span>
              <Inline multiline className="font-serif text-[14.5px] leading-relaxed" label="My finding" placeholder="What the interviews show on this theme, in your own words" value={c.memo} onSave={(v) => patch(c, { memo: v })} /></label>
            {g?.segments.map((s) => (
              <div key={s.id} className="grid grid-cols-[60px_1fr] gap-3 py-2 border-t border-line" data-passage={s.id}>
                <a className="mono hover:text-accent" href={href("interviews/" + s.interview_id)} title={s.interview_title}>{s.participant_code || "?"}</a>
                <div><div className="font-serif text-[14px] leading-snug">“{s.text}”{s.is_quote ? <span className="chip ml-2">quotation</span> : null}</div>
                  <div className="mono text-muted text-[10.5px]">{[s.background, s.interview_title, s.interview_date && fmtDate(s.interview_date)].filter(Boolean).join(" · ")}{s.consent !== "given" && <span className="text-accent2"> · {CONSENT_LABEL[s.consent || "none"].toLowerCase()}</span>}</div>
                  {s.note && <div className="text-[12.5px] mt-0.5"><span className="label mr-1.5">My note</span>{s.note}</div>}</div>
              </div>
            ))}
          </section>
        );
      })}
      {loose && <p className="text-muted">{loose.segments.length} passage(s) are marked but not yet coded with a theme.</p>}
    </div>
  );
}

// ---------------------------------------------------------------- one interview: transcript and coding

function InterviewPage({ id }: { id: number }) {
  const { boot, fail, confirm, prompt, toast } = useApp();
  const [ids, setIds] = useIdentities();
  const { data: iv, error, set, reload } = useLoad<Interview>(() => api.get("/interviews/" + id, { identities: ids }), [id, ids]);
  const { data: people } = useLoad<Participant[]>(() => api.get("/participants", { identities: ids }), [ids]);
  const { data: codes, reload: reloadCodes } = useLoad<IvCode[]>(() => api.get("/interview-codes"), []);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [selBox, setSelBox] = useState<null | { start: number; end: number; x: number; y: number }>(null);
  const [active, setActive] = useState<number | null>(null);
  const [linking, setLinking] = useState(false);
  const [findings, setFindings] = useState<string | null>(null);
  const [fMode, setFMode] = useState<"edit" | "preview">("edit");
  const [findBase, setFindBase] = useState<string | undefined>(undefined);
  const [found, setFound] = useState<null | { t: string; v: string }>(null);   // transcript text that was typed earlier and not saved
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { if (iv && findings === null) { setFindings(iv.findings); setFindBase(iv.findings); } }, [iv, findings]);
  // Findings are saved after a pause, when the page is left and when the window is hidden or closed (autosave.tsx).
  const findSave = useAutosave(`interview-findings:${id}`, findings ?? "", findBase, async (v) => {
    const x = await api.patch<Interview>("/interviews/" + id, { findings: v });
    set((cur) => (cur ? { ...cur, findings: x.findings } : cur));
  }, { label: "Findings of an interview" });
  const tKey = `interview-transcript:${id}`;

  const pieces = useMemo(() => {
    if (!iv) return [];
    const t = iv.transcript, segs = iv.segments.filter((s) => s.start != null && s.end != null);
    const cuts = [...new Set([0, t.length, ...segs.flatMap((s) => [s.start!, s.end!])])].filter((n) => n >= 0 && n <= t.length).sort((a, b) => a - b);
    return cuts.slice(0, -1).map((a, i) => { const b = cuts[i + 1]; const cover = segs.filter((s) => s.start! <= a && s.end! >= b); return { a, text: t.slice(a, b), cover }; });
  }, [iv]);
  if (error) return <ErrorNote text={error} />;
  if (!iv) return <div className="p-6 label">Loading</div>;

  const patch = (body: Record<string, unknown>) => api.patch<Interview>("/interviews/" + id + (ids ? "?identities=1" : ""), body).then(set).catch(fail);
  const onMouseUp = () => window.setTimeout(() => {
    const sel = window.getSelection(), el = box.current;
    if (!sel || sel.isCollapsed || !sel.rangeCount || !el) { setSelBox(null); return; }
    const r = sel.getRangeAt(0);
    if (!el.contains(r.startContainer) || !el.contains(r.endContainer)) { setSelBox(null); return; }
    const pre = document.createRange(); pre.selectNodeContents(el); pre.setEnd(r.startContainer, r.startOffset);
    const start = pre.toString().length, end = start + r.toString().length;
    if (end <= start) { setSelBox(null); return; }
    const rect = r.getBoundingClientRect();
    setSelBox({ start, end, x: Math.min(window.innerWidth - 380, Math.max(8, rect.left)), y: Math.min(window.innerHeight - 60, rect.bottom + 8) });
  }, 0);
  const mark = async (code_id: number | null, is_quote = false) => {
    if (!selBox) return;
    try { const s = await api.post<IvSegment>(`/interviews/${id}/segments`, { start: selBox.start, end: selBox.end, code_id, is_quote }); set({ ...iv, segments: [...iv.segments, s].sort((a, b) => (a.start ?? 1e12) - (b.start ?? 1e12)) }); setActive(s.id); reloadCodes(); } catch (e) { fail(e); }
    window.getSelection()?.removeAllRanges(); setSelBox(null);
  };
  const newCode = async () => {
    const box0 = selBox;
    const name = await prompt({ title: "New theme", label: "Name of the theme", confirm: "Create and code" });
    if (!name?.trim() || !box0) return;
    try { const c = await api.post<IvCode>("/interview-codes", { name: name.trim() }); const s = await api.post<IvSegment>(`/interviews/${id}/segments`, { start: box0.start, end: box0.end, code_id: c.id }); reloadCodes(); set({ ...iv, segments: [...iv.segments, s].sort((a, b) => (a.start ?? 1e12) - (b.start ?? 1e12)) }); setSelBox(null); } catch (e) { fail(e); }
  };
  const patchSeg = (s: IvSegment, body: Record<string, unknown>) => api.patch<IvSegment>("/interview-segments/" + s.id, body).then((x) => { set((cur) => (cur ? { ...cur, segments: cur.segments.map((y) => (y.id === x.id ? x : y)) } : cur)); reloadCodes(); }).catch(fail);
  const delSeg = async (s: IvSegment) => {
    if (s.note && !(await confirm({ title: "Remove this coded passage?", body: "Your note on the passage is deleted with it. The transcript is not changed.", confirm: "Remove passage", danger: true }))) return;
    api.del("/interview-segments/" + s.id).then(() => set((cur) => (cur ? { ...cur, segments: cur.segments.filter((y) => y.id !== s.id) } : cur))).catch(fail);
  };
  const saveTranscript = async () => {
    if (iv.segments.length && draft !== iv.transcript && !(await confirm({ title: "Save the changed transcript?", body: "Coded passages are looked up again by their exact wording. A passage whose wording you changed keeps its text and theme but loses its place in the transcript.", confirm: "Save transcript" }))) return;
    // The editor closes only after the server has the text. If the save fails, the text stays in the editor
    // and a copy stays in this browser.
    try {
      set(await api.patch<Interview>("/interviews/" + id + (ids ? "?identities=1" : ""), { transcript: draft }));
      browserCopy.drop(tKey); setFound(null); setEditing(false);
    } catch (e) { fail(e); toast("The transcript was not saved. Your text is still in the editor.", "error"); }
  };
  const cancelTranscript = async () => {
    if (draft !== iv.transcript && !(await confirm({ title: "Discard the changes to the transcript?", body: "What you typed or pasted since opening the editor is thrown away.", confirm: "Discard changes", danger: true }))) return;
    browserCopy.drop(tKey); setFound(null); setEditing(false);
  };
  const openTranscript = () => {
    const d = browserCopy.get(tKey);
    setFound(d && d.v !== iv.transcript ? d : null);
    setDraft(iv.transcript); setEditing(true); setSelBox(null);
  };
  const remove = async () => {
    if (!(await confirm({ title: `Delete the interview “${iv.title}”?`, body: "The transcript, its coded passages and your findings for this interview are deleted. A linked file in your folders is not touched.", confirm: "Delete interview", danger: true }))) return;
    api.del("/interviews/" + id).then(() => { toast("Interview deleted.", "ok"); nav("interviews"); }).catch(fail);
  };
  const who = people?.find((p) => p.id === iv.participant_id);

  return (
    <>
      <header className="px-6 pt-5 pb-3 border-b border-line shrink-0">
        <div className="label mb-1"><a className="hover:text-ink" href={href("interviews")}>08 · Interviews</a> / Interview</div>
        <div className="flex items-start gap-3">
          <div className="flex-1 min-w-0"><Inline className="h-serif text-[24px] leading-tight" label="Interview title" value={iv.title} onSave={(v) => v.trim() && patch({ title: v.trim() })} />
            <Inline className="text-muted" label="Setting" placeholder="Setting: place, online, duration" value={iv.setting} onSave={(v) => patch({ setting: v })} /></div>
          <IdentityToggle on={ids} set={setIds} />
          <button className="btn" onClick={() => download(`/api/export/interviews?format=md&interview=${id}&download=1`)}><Icon name="download" size={12} /> Export (anonymised)</button>
          <IconBtn icon="trash" title="Delete interview" onClick={remove} />
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 mt-3">
          <label className="flex items-center gap-2"><span className="label">Participant</span>
            <select className="input w-auto max-w-[260px]" aria-label="Participant" value={iv.participant_id || ""} onChange={(e) => patch({ participant_id: e.target.value || null })}><option value="">Not recorded</option>{people?.map((p) => <option key={p.id} value={p.id}>{p.code}{ids && p.name ? ` · ${p.name}` : ""}</option>)}</select></label>
          <ConsentBadge c={who ? who.consent : null} />
          <label className="flex items-center gap-2"><span className="label">Date</span><input type="date" className="input mono w-auto" aria-label="Interview date" value={iv.date || ""} onChange={(e) => patch({ date: e.target.value || null })} /></label>
          <label className="flex items-center gap-2"><span className="label">Project</span><select className="input w-auto max-w-[200px]" aria-label="Research project" value={iv.project_id || ""} onChange={(e) => patch({ project_id: e.target.value || null })}><option value="">None</option>{boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
          <a className="label hover:text-ink ml-auto" href={href("interviews", { tab: "themes" })}>Themes and comparison →</a>
        </div>
      </header>
      <div className="flex-1 min-h-0 flex">
        <div className="flex-1 min-w-0 overflow-auto bg-paper" onScroll={() => selBox && setSelBox(null)}>
          <div className="mx-auto px-8 py-6" style={{ maxWidth: "80ch" }}>
            <Recordings iv={iv} ids={ids} onChange={(media) => set({ ...iv, media })} />
            <div className="flex items-center gap-2 mb-4 flex-wrap">
              <span className="label text-ink">Transcript</span><span className="mono text-muted">{iv.transcript.length} characters</span><div className="flex-1" />
              {iv.doc_id ? <><a className="mono hover:text-accent" href={href("read/" + iv.doc_id)} title="Open the transcript file">{iv.doc_title || iv.doc_filename}</a>
                <button className="btn" onClick={async () => { if (!iv.transcript.trim() || await confirm({ title: "Replace the transcript with the text of the file?", body: "The current transcript text is replaced. Coded passages are looked up again by their wording.", confirm: "Replace" })) patch({ import_document_text: true }); }}>Import text from file</button>
                <button className="btn-ghost" onClick={() => patch({ doc_id: null })}>Unlink</button></> : <button className="btn" onClick={() => setLinking(true)}>Link transcript file from library</button>}
              {editing ? <><button className="btn" onClick={cancelTranscript}>Cancel</button><button className="btn-primary" onClick={saveTranscript}>Save transcript</button></>
                : <button className="btn" onClick={openTranscript}><Icon name="edit" size={12} /> {iv.transcript ? "Edit transcript" : "Paste or type transcript"}</button>}
            </div>
            {editing && found && <div data-recovered className="mb-2 px-3 py-1.5 border border-accent2 text-[12px] flex items-center gap-3 flex-wrap">
              <span className="text-accent2">Transcript text typed on {draftTime(found.t)} was not saved. A copy was kept in this browser ({found.v.length} characters).</span>
              <button className="btn h-6" onClick={() => { setDraft(found.v); setFound(null); }}>Restore that text</button>
              <button className="btn h-6" onClick={() => { browserCopy.drop(tKey); setFound(null); }}>Discard it</button></div>}
            {editing && <p className="text-muted text-[12px] mb-2">The transcript is saved when you press Save transcript. Until then a copy of what you type is kept in this browser.</p>}
            {editing ? <textarea autoFocus aria-label="Transcript" className="input font-serif text-[15px] leading-[1.75] min-h-[60vh]" placeholder="Paste or type the transcript here." value={draft} onChange={(e) => { setDraft(e.target.value); if (!found) browserCopy.put(tKey, e.target.value); }} />
              : iv.transcript ? (
                <div ref={box} data-transcript onMouseUp={onMouseUp} className="font-serif leading-[1.85] whitespace-pre-wrap" style={{ fontSize: "calc(15.5px * var(--prose-scale, 1))" }}>
                  {pieces.map((p) => p.cover.length ? (
                    <span key={p.a} data-seg={p.cover[0].id} onClick={() => setActive(p.cover[0].id)} title={p.cover.map((s) => s.code_name || "not coded").join(", ")}
                      style={{ background: `color-mix(in srgb, var(--hl-${p.cover[0].code_color || "yellow"}) ${p.cover[0].code_id ? 55 : 22}%, transparent)`, outline: p.cover.some((s) => s.id === active) ? "1.5px solid var(--accent2)" : undefined, textDecoration: p.cover.some((s) => s.is_quote) ? "underline" : undefined, textDecorationColor: "var(--accent2)", textUnderlineOffset: 4, cursor: "pointer" }}>{p.text}</span>
                  ) : <span key={p.a}>{p.text}</span>)}
                </div>
              ) : <Empty title="No transcript yet">Paste or type the transcript, or link a transcript file from your library and import its text. Then select passages to code them.</Empty>}
          </div>
        </div>
        <SidePanel id="interviewPanel" side="right" open defaultWidth={380} min={300} max={560}>
          <div className="flex-1 overflow-auto" data-interview-panel>
            <div className="px-4 pt-3 pb-4 border-b border-line">
              <RecoveredBar a={findSave} onRestore={(v) => setFindings(v)} describe={(v) => `(${v.length} characters)`} />
              <div className="flex items-center justify-between mb-1"><span className="label text-ink">My findings from this interview</span><SaveLabel a={findSave} />
                <div className="flex border border-line rounded overflow-hidden">{(["edit", "preview"] as const).map((x) => <button key={x} aria-pressed={fMode === x} className={"h-5 px-1.5 text-[10.5px] capitalize " + (fMode === x ? "bg-accent text-paper" : "hover:bg-wash")} onClick={() => setFMode(x)}>{x}</button>)}</div></div>
              {fMode === "edit" ? <AutoTextarea aria-label="My findings" className="input text-[13px] leading-relaxed min-h-[70px]" placeholder="Your own summary and findings (Markdown)" value={findings ?? ""} onChange={(e) => setFindings(e.target.value)} /> : (findings || "").trim() ? <Markdown source={findings || ""} className="!text-[13.5px]" /> : <p className="text-muted">Nothing written yet.</p>}
            </div>
            <div className="label text-ink px-4 h-8 flex items-center border-b border-line">Coded passages <span className="mono text-muted ml-2">{iv.segments.length}</span></div>
            {iv.segments.length === 0 && <p className="p-4 text-muted">Select a passage in the transcript and choose a theme. The exact wording is stored with it.</p>}
            {iv.segments.map((s) => (
              <div key={s.id} data-segment={s.id} className={"px-4 py-3 border-b border-line " + (active === s.id ? "bg-wash" : "")} onClick={() => { setActive(s.id); box.current?.querySelector(`[data-seg="${s.id}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" }); }}>
                <div className="flex items-center gap-2 mb-1">
                  <span className="w-2.5 h-2.5 shrink-0" style={{ background: s.code_id ? `var(--hl-${s.code_color})` : "transparent", border: s.code_id ? "none" : "1px solid var(--muted)" }} />
                  <select className="input h-6 flex-1" aria-label="Theme" value={s.code_id || ""} onClick={(e) => e.stopPropagation()} onChange={(e) => patchSeg(s, { code_id: e.target.value || null })}><option value="">Not coded</option>{codes?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
                  <label className="mono text-[10px] uppercase flex items-center gap-1" onClick={(e) => e.stopPropagation()}><input type="checkbox" checked={!!s.is_quote} onChange={(e) => patchSeg(s, { is_quote: e.target.checked })} />quote</label>
                  <button className="text-muted hover:text-accent2" aria-label="Remove this coding" title="Remove this coding (the transcript is not changed)" onClick={(e) => { e.stopPropagation(); delSeg(s); }}>×</button>
                </div>
                <blockquote className="font-serif text-[13.5px] leading-snug">“{s.text}”</blockquote>
                {s.start == null && <div className="mono text-[10px] text-accent2 mt-0.5">This wording is no longer in the transcript (it was edited).</div>}
                <div onClick={(e) => e.stopPropagation()}><Inline label="My note" className="text-[12.5px] mt-1" placeholder="My note" value={s.note} onSave={(v) => patchSeg(s, { note: v })} /></div>
              </div>
            ))}
          </div>
        </SidePanel>
      </div>
      {selBox && (
        <div className="fixed z-50 flex flex-wrap items-center gap-1 max-w-[360px] p-1.5 bg-paper border border-line shadow-sm" style={{ left: selBox.x, top: selBox.y }} data-codebar onMouseDown={(e) => e.preventDefault()}>
          <span className="label px-1">Code as</span>
          {codes?.map((c) => <button key={c.id} className="chip hover:border-muted text-ink" style={{ background: `color-mix(in srgb, var(--hl-${c.color}) 55%, transparent)` }} onClick={() => mark(c.id)}>{c.name}</button>)}
          <button className="btn-ghost h-6" onClick={newCode}><Icon name="plus" size={11} /> New theme</button>
          <button className="btn-ghost h-6" onClick={() => mark(null, true)} title="Mark as a quotation without a theme"><Icon name="quote" size={11} /> Quotation</button>
        </div>
      )}
      {linking && <LinkDoc onClose={() => setLinking(false)} onPick={(doc_id) => { setLinking(false); patch({ doc_id }); }} />}
    </>
  );
}

/** Audio and video recordings of an interview. The files stay in the research folder and are only played from there. */
function Recordings({ iv, ids, onChange }: { iv: Interview; ids: boolean; onChange: (m: IvMedia[]) => void }) {
  const { fail, confirm } = useApp();
  const [picking, setPicking] = useState(false);
  const [failed, setFailed] = useState<Set<number>>(new Set());
  const q = ids ? "?identities=1" : "";
  if (!iv.media) return null;   // an older server that is still running does not send recordings yet
  const unlink = async (m: IvMedia) => {
    if (!(await confirm({ title: "Remove this recording from the interview?", body: "Only the link is removed. The file in your research folder is not touched.", confirm: "Remove link", danger: true }))) return;
    api.del("/interview-media/" + m.id).then(() => onChange(iv.media.filter((x) => x.id !== m.id))).catch(fail);
  };
  return (
    <section className="mb-6 pb-4 border-b border-line" data-recordings>
      <div className="flex items-center gap-2 mb-2">
        <span className="label text-ink">Recordings</span><span className="mono text-muted">{iv.media.length}</span><div className="flex-1" />
        <button className="btn" onClick={() => setPicking(true)}><Icon name="play" size={11} /> Link audio or video from research folders</button>
      </div>
      {iv.media.length === 0 && <p className="text-muted text-[12.5px]">No recording linked. A recording stays in your research folder; it is played from there and never copied, exported or transcribed automatically.</p>}
      {iv.media.map((m) => (
        <div key={m.id} className="group py-2 border-t border-line" data-media={m.id}>
          <div className="flex items-center gap-2 mb-1">
            <span className="mono text-[11.5px]" title={ids ? undefined : "The file name is hidden. Tick “Show identities” to see it."}>{ids && m.filename ? m.filename : m.label}</span>
            <span className="label">{m.kind} · .{m.ext}</span>
            {m.status === "missing" && <span className="text-accent2 text-[12px]">file missing</span>}
            <div className="flex-1" />
            <button className="opacity-0 group-hover:opacity-100 focus:opacity-100 text-muted hover:text-accent2" aria-label="Remove this recording link" title="Remove the link (the file is kept)" onClick={() => unlink(m)}>×</button>
          </div>
          {m.status === "missing" ? <p className="text-muted text-[12.5px]">The file is not available right now (moved, deleted or drive disconnected).</p>
            : m.kind === "video"
              ? <video controls preload="metadata" src={m.src} className="w-full max-h-[420px] bg-black" onError={() => setFailed((o) => new Set(o).add(m.id))} />
              : <audio controls preload="metadata" src={m.src} className="w-full" onError={() => setFailed((o) => new Set(o).add(m.id))} />}
          {failed.has(m.id) && <p className="text-accent2 text-[12px] mt-1" data-media-error>This browser cannot play this file. Formats such as MP3, M4A, WAV and MP4 usually work; others may not.</p>}
          <Inline label="Note on the recording" className="text-[12.5px] mt-1" placeholder="Note, for example times of important passages" value={m.note} onSave={(v) => api.patch<IvMedia[]>("/interview-media/" + m.id + q, { note: v }).then(onChange).catch(fail)} />
        </div>
      ))}
      {picking && <LinkMedia linked={iv.media.map((m) => m.doc_id)} onClose={() => setPicking(false)} onPick={(doc_id) => { setPicking(false); api.post<IvMedia[]>(`/interviews/${iv.id}/media${q}`, { doc_id }).then(onChange).catch(fail); }} />}
    </section>
  );
}

function LinkMedia({ linked, onClose, onPick }: { linked: number[]; onClose: () => void; onPick: (id: number) => void }) {
  const [text, setText] = useState("");
  const dq = useDebounced(text, 200);
  const { data } = useLoad<IvMediaCandidate[]>(() => api.get("/interview-media/candidates", { q: dq }), [dq]);
  const rows = (data || []).filter((d) => !linked.includes(d.id));
  return (
    <Modal title="Link a recording from your research folders" width={640} onClose={onClose}>
      <p className="text-muted mb-3">Audio and video files found in your connected folders. The file stays where it is and is never copied. The list of all library files in “Export all research data” names every file, so it is safer to name recordings by participant code.</p>
      <input autoFocus className="input mb-2" placeholder="Search by file name" aria-label="Search recordings" value={text} onChange={(e) => setText(e.target.value)} />
      <div className="max-h-[44vh] overflow-auto border-t border-line" data-picker>
        {data && rows.length === 0 && <p className="text-muted py-3">No audio or video file found. Put the recording into a connected research folder and rescan the folder.</p>}
        {rows.map((d) => <button key={d.id} className="flex w-full items-baseline gap-3 text-left py-1.5 border-b border-line hover:bg-wash" onClick={() => onPick(d.id)}><span className="flex-1 truncate mono text-[12px]">{d.filename}</span><span className="text-muted text-[12px] truncate max-w-[220px]">{d.folder_label}</span><span className="label">{d.kind}</span></button>)}
      </div>
    </Modal>
  );
}

function LinkDoc({ onClose, onPick }: { onClose: () => void; onPick: (id: number) => void }) {
  const [text, setText] = useState("");
  const dq = useDebounced(text, 200);
  const { data } = useLoad<{ items: Doc[]; total?: number }>(() => api.get("/documents", { q: dq, limit: 80, sort: dq ? "title" : "added", dir: dq ? "asc" : "desc" }), [dq]);
  return (
    <Modal title="Link a transcript file from the library" width={640} onClose={onClose}>
      <p className="text-muted mb-3">The file stays where it is. After linking you can import its extracted text as the transcript.</p>
      <input autoFocus className="input mb-2" placeholder="Search by title or file name" aria-label="Search" value={text} onChange={(e) => setText(e.target.value)} />
      <div className="max-h-[44vh] overflow-auto border-t border-line" data-picker>
        {data?.items.map((d) => <button key={d.id} className="flex w-full items-baseline gap-3 text-left py-1.5 border-b border-line hover:bg-wash" onClick={() => onPick(d.id)}><span className="flex-1 truncate font-serif">{docTitle(d)}</span><span className="mono text-muted">{cite(d) || "." + d.ext}</span></button>)}
        <ListHint data={data} />
      </div>
    </Modal>
  );
}
