// CV & Resume Builder: section shell (#/cv/<page>), Overview, Master Profile (contact, audit questions, sources, history)
// and Projects (the Project Atlas link). Pages for entries, builder, versions and export live in the other files here.
import { useEffect, useState } from "react";
import { api } from "../../api";
import { useAutosave, SaveLabel, RecoveredBar } from "../../autosave";
import { href, nav, useApp } from "../../store";
import { useLoad } from "../../ui";
import { PfHead, Sec } from "../portfolio/pfui";
import { EntryPages, VerifyChip, type SourceRow } from "./Entries";
import { PAGE_SECTIONS, VERIFY_LABEL, type CvStatus, type DocRow, type Profile, type Verify } from "./cvapi";
import Builder from "./Builder";
import { ExportPage, Templates, Versions } from "./Docs";

const SUBS: { key: string; label: string; group: string }[] = [
  { key: "overview", label: "Overview", group: "Profile" },
  { key: "profile", label: "Master Profile", group: "Profile" },
  { key: "experience", label: "Experiences", group: "Profile" },
  { key: "education", label: "Education", group: "Profile" },
  { key: "research", label: "Research & Publications", group: "Profile" },
  { key: "skills", label: "Skills", group: "Profile" },
  { key: "projects", label: "Projects", group: "Profile" },
  { key: "templates", label: "Templates", group: "Documents" },
  { key: "builder", label: "Document Builder", group: "Documents" },
  { key: "versions", label: "Saved Versions", group: "Documents" },
  { key: "export", label: "Export", group: "Documents" },
];

export default function CvStudio() {
  const { route, fail } = useApp();
  const [st, setSt] = useState<CvStatus | null>(null);
  const reloadSt = () => api.get<CvStatus>("/cv/status").then(setSt).catch(fail);
  useEffect(() => { reloadSt(); }, [route.parts[1]]);
  const sub = route.parts[1] || "overview";
  let page;
  if (!st) page = <div className="p-8 text-muted">Loading…</div>;
  else if (sub === "overview") page = <Overview st={st} reloadSt={reloadSt} />;
  else if (sub === "profile") page = <MasterProfile st={st} />;
  else if (sub === "experience") page = <EntryPages key="exp" st={st} sections={PAGE_SECTIONS.experience} title="Experiences" sub="Professional, teaching and research experience, entrepreneurship, leadership and volunteering." />;
  else if (sub === "education") page = <EntryPages key="edu" st={st} sections={PAGE_SECTIONS.education} title="Education" sub="Degrees, awards and scholarships, competitions, certifications and courses." />;
  else if (sub === "research") page = <EntryPages key="res" st={st} sections={PAGE_SECTIONS.research} title="Research & Publications" sub="Publications, conference presentations and talks, exhibitions." />;
  else if (sub === "skills") page = <EntryPages key="sk" st={st} sections={PAGE_SECTIONS.skills} title="Skills" sub="Technical skills and languages." />;
  else if (sub === "projects") page = <Projects st={st} />;
  else if (sub === "templates") page = <Templates st={st} />;
  else if (sub === "builder") page = <Builder key={route.parts[2] || "none"} id={Number(route.parts[2]) || null} st={st} />;
  else if (sub === "versions") page = <Versions st={st} />;
  else if (sub === "export") page = <ExportPage st={st} />;
  else page = <Overview st={st} reloadSt={reloadSt} />;
  const groups = [...new Set(SUBS.map((s) => s.group))];
  return (
    <div className="pfs flex-1 flex flex-col min-w-0 min-h-0">
      <nav className="flex items-stretch px-6 h-10 border-b border-ink shrink-0 overflow-x-auto" aria-label="CV & Resume">
        <a href={href("cv/overview")} className="label text-ink mr-5 shrink-0 self-center">CV & Resume</a>
        {groups.map((g) => (
          <div key={g} className="flex items-stretch gap-4 pl-4 pr-4 border-l border-line first-of-type:border-l-0 shrink-0" role="group" aria-label={g}>
            {SUBS.filter((s) => s.group === g).map((s) => (
              <a key={s.key} href={href("cv/" + s.key)} aria-current={sub === s.key ? "page" : undefined}
                className={"shrink-0 inline-flex items-center text-[12.5px] border-b-2 -mb-px " + (sub === s.key ? "border-ink text-ink" : "border-transparent text-muted hover:text-ink")}>{s.label}</a>
            ))}
          </div>
        ))}
      </nav>
      <div className="flex-1 flex min-h-0">{page}</div>
    </div>
  );
}

// ------------------------------------------------------------------ Overview

function Overview({ st, reloadSt }: { st: CvStatus; reloadSt: () => void }) {
  const { fail, toast } = useApp();
  const docs = useLoad(() => api.get<DocRow[]>("/cv/docs"), []);
  const [busy, setBusy] = useState(false);
  const imp = async () => {
    setBusy(true);
    try {
      const r = await api.post<{ added: number; skipped: number; questions: number }>("/cv/import-audit", {});
      toast(`Imported ${r.added} entries and ${r.questions} questions from the audit (${r.skipped} already there).`, "ok");
      reloadSt();
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const create = async (kind: string, name: string, target_kind: string) => {
    try { const d = await api.post<{ id: number }>("/cv/docs", { kind, name, target_kind }); nav(`cv/builder/${d.id}`); } catch (e) { fail(e); }
  };
  const vc = st.verify_counts;
  const needs = (docs.data || []).filter((d) => d.needs_update.length && d.status !== "archived");
  return (
    <div className="flex-1 overflow-auto">
      <PfHead title="CV & Resume" sub="One master profile from your own files; every document is a selection from it." />
      <div className="px-8 py-5 grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-10 max-w-[1100px]">
        <div>
          <Sec title="Master profile" />
          {!st.imported && st.audit_file && (
            <div className="border border-accent2 p-3 my-3">
              <p className="mb-2">The audit of your CVs and resumes is ready to import (entries with their sources, and the questions for you). Nothing is marked verified.</p>
              <div className="mono text-[11px] text-muted break-all mb-2">{st.audit_file}</div>
              <button className="btn-primary" disabled={busy} onClick={imp}>Import the audited profile</button>
            </div>
          )}
          {!st.audit_file && !st.entries && <p className="text-muted my-3">No entries yet. Add them in Master Profile, Experiences or Education.</p>}
          <TemplatesHint />
          <dl className="mt-2">
            <Row k="Entries" v={<a className="pf-link" href={href("cv/profile")}>{st.entries}</a>} />
            {(["verified", "consistent", "unverified", "conflict"] as Verify[]).map((v) => <Row key={v} k={VERIFY_LABEL[v]} v={<span className="flex items-center gap-2"><VerifyChip v={v} short />{vc[v] || 0}</span>} />)}
            <Row k="Open questions" v={<a className="pf-link" href={href("cv/profile", { tab: "questions" })}>{st.open_questions}</a>} />
            <Row k="Project Atlas" v={st.atlas ? <a className="pf-link" href={href("cv/projects")}>linked (read live)</a> : "Portfolio Studio is not switched on"} />
          </dl>
        </div>
        <div>
          <Sec title="Documents" right={<a className="pf-link" href={href("cv/versions")}>All versions</a>} />
          <ul className="mt-1">
            {(docs.data || []).filter((d) => d.status !== "archived").slice(0, 8).map((d) => (
              <li key={d.id} className="flex items-baseline justify-between gap-3 py-1.5 border-b border-line">
                <a className="min-w-0 truncate hover:underline" href={href(`cv/builder/${d.id}`)}>{d.name}</a>
                <span className="label shrink-0">{st.kinds[d.kind]} · {d.status}{d.needs_update.length ? " · master changed" : ""}</span>
              </li>
            ))}
          </ul>
          {!docs.data?.length && <p className="text-muted mt-2">No documents yet.</p>}
          <div className="label mt-5 mb-2">Start a document</div>
          <div className="flex flex-wrap gap-2">
            <button className="btn" onClick={() => create("academic", "Master Academic CV", "phd")}>Academic CV</button>
            <button className="btn" onClick={() => create("professional", "Professional CV", "firm")}>Professional CV</button>
            <button className="btn" onClick={() => create("resume_ats", "Resume, one page (ATS)", "designer")}>One-page resume (ATS)</button>
            <button className="btn" onClick={() => create("resume_visual", "Resume, one page (visual)", "designer")}>One-page resume (visual)</button>
            <button className="btn" onClick={() => create("research", "Research resume", "ra")}>Research resume</button>
            <button className="btn" onClick={() => create("teaching", "Teaching resume", "ta")}>Teaching resume</button>
          </div>
          {needs.length > 0 && (
            <div className="mt-6">
              <Sec title="Versions that may need an update" />
              <ul>{needs.map((d) => <li key={d.id} className="py-1 border-b border-line"><a className="hover:underline" href={href(`cv/builder/${d.id}`)}>{d.name}</a> <span className="text-muted">({d.needs_update.length} changed entr{d.needs_update.length === 1 ? "y" : "ies"}{d.status === "final" ? ", final: not changed" : ""})</span></li>)}</ul>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function TemplatesHint() {
  const { fail, toast } = useApp();
  const t = useLoad(() => api.get<{ items: { status: string }[] }>("/cv/templates"), []);
  const [busy, setBusy] = useState(false);
  if (!t.data || t.data.items.some((x) => x.status === "ready")) return null;
  const run = async () => {
    setBusy(true);
    try { const r = await api.post<{ added: number[] }>("/cv/templates/discover", {}); toast(`${r.added.length} Word file(s) registered as templates (copies; originals untouched).`, "ok"); t.reload(); }
    catch (e) { fail(e); } finally { setBusy(false); }
  };
  return (
    <div className="border border-line p-3 my-3">
      <p className="mb-2">Documents are made from your own Word CVs and resumes. None is registered yet.</p>
      <button className="btn" disabled={busy} onClick={run}>Find my Word CVs and resumes</button>
    </div>
  );
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return <div className="grid grid-cols-[160px_1fr] gap-4 py-1.5 border-b border-line"><dt className="text-muted">{k}</dt><dd>{v}</dd></div>;
}

// ------------------------------------------------------------------ Master Profile

interface Question { id: number; kind: string; entry_key: string; entry_id: number | null; field: string; detail: string; options: string[]; recommended: string; sources: string[]; status: string; resolution: string }

function MasterProfile({ st }: { st: CvStatus }) {
  const { route } = useApp();
  const tab = route.query.tab || "contact";
  const tabs: [string, string][] = [["contact", "Contact and summary"], ["questions", "Questions from the audit"], ["sources", "Sources"], ["history", "Changes"]];
  return (
    <div className="flex-1 flex flex-col min-h-0">
      <PfHead title="Master Profile" sub="Contact details, summary and references; what the audit could not settle; where every entry came from.">
        <div className="flex items-center gap-3" role="tablist">
          {tabs.map(([k, l]) => <a key={k} role="tab" aria-selected={tab === k} href={href("cv/profile", { tab: k })} className={"pf-link " + (tab === k ? "pf-link-on underline underline-offset-4" : "")}>{l}</a>)}
        </div>
      </PfHead>
      <div className="flex-1 flex min-h-0">
        {tab === "contact" && <ContactAndSummary st={st} />}
        {tab === "questions" && <Questions st={st} />}
        {tab === "sources" && <Sources />}
        {tab === "history" && <History />}
      </div>
    </div>
  );
}

function ContactAndSummary({ st }: { st: CvStatus }) {
  const p = useLoad(() => api.get<Profile>("/cv/profile"), []);
  return (
    <div className="flex-1 flex min-h-0">
      <div className="w-[460px] shrink-0 overflow-auto border-r border-line p-6">
        {p.data && <ContactForm key={p.data.updated_at || "new"} p={p.data} />}
      </div>
      <EntryPages st={st} sections={PAGE_SECTIONS.profile} title="Summary and references" sub="References stay hidden until you have asked the person." />
    </div>
  );
}

type CForm = Pick<Profile, "name" | "preferred_name" | "headline" | "location" | "phone" | "email" | "links">;
function ContactForm({ p }: { p: Profile }) {
  const { toast, fail } = useApp();
  const base: CForm = { name: p.name, preferred_name: p.preferred_name, headline: p.headline, location: p.location, phone: p.phone, email: p.email, links: p.links };
  const [f, setF] = useState<CForm>(base);
  const [verify, setVerify] = useState<Verify>(p.verify);
  const a = useAutosave<CForm>("cv-profile", f, base, async (v) => {
    const r = await api.patch<Profile>("/cv/profile", v);
    if (r.verification_reset) { setVerify("unverified"); toast("Contact details changed, so the 'verified' tick was removed.", "warn"); }
  }, { label: "CV contact details" });
  const set = <K extends keyof CForm>(k: K, v: CForm[K]) => setF((x) => ({ ...x, [k]: v }));
  const tick = async () => {
    try { await a.flush(); const r = await api.patch<Profile>("/cv/profile", { verify: verify === "verified" ? "unverified" : "verified" }); setVerify(r.verify); } catch (e) { fail(e); }
  };
  return (
    <div className="space-y-2.5 text-[12.5px]">
      <div className="flex items-center justify-between"><Sec title="Contact" className="flex-1" /><SaveLabel a={a} className="ml-3" /></div>
      <RecoveredBar a={a} onRestore={setF} />
      <div className="flex items-center gap-2"><VerifyChip v={verify} /><button className="btn" onClick={tick}>{verify === "verified" ? "Remove tick" : "Mark verified"}</button></div>
      {(["name", "preferred_name", "headline", "location", "phone", "email"] as const).map((k) => (
        <label key={k} className="block"><span className="label block mb-0.5">{k.replace("_", " ")}</span>
          <input className="input" value={f[k]} onChange={(e) => set(k, e.target.value)} /></label>
      ))}
      <div className="label pt-2">Links</div>
      {f.links.map((l, i) => (
        <div key={i} className="grid grid-cols-[90px_1fr_auto_auto] gap-1.5 items-center">
          <input className="input" value={l.label} aria-label="Link label" onChange={(e) => set("links", f.links.map((x, j) => j === i ? { ...x, label: e.target.value } : x))} />
          <input className="input mono" value={l.url} aria-label="Address" onChange={(e) => set("links", f.links.map((x, j) => j === i ? { ...x, url: e.target.value } : x))} />
          <label className="flex items-center gap-1 text-muted"><input type="checkbox" checked={l.show} onChange={(e) => set("links", f.links.map((x, j) => j === i ? { ...x, show: e.target.checked } : x))} />shown</label>
          <button className="btn-ghost" aria-label="Remove link" onClick={() => set("links", f.links.filter((_, j) => j !== i))}>×</button>
        </div>
      ))}
      <button className="pf-link" onClick={() => set("links", [...f.links, { label: "", url: "https://", show: true }])}>+ Add link</button>
      <p className="text-muted pt-2">Sources: {p.sources.join(", ") || "typed here"}.</p>
    </div>
  );
}

function Questions({ st }: { st: CvStatus }) {
  const { fail } = useApp();
  const q = useLoad(() => api.get<Question[]>("/cv/audit"), []);
  const [show, setShow] = useState<"open" | "all">("open");
  const sectionOf: Record<string, string> = {};
  for (const [k, v] of Object.entries(PAGE_SECTIONS)) for (const s of v) sectionOf[s] = k;
  const items = (q.data || []).filter((x) => show === "all" || x.status === "open");
  const resolve = async (x: Question, status: string) => {
    const resolution = status === "open" ? "" : (window.prompt("Your answer (kept with the question):", x.recommended || x.options[0] || "") ?? null);
    if (resolution === null) return;
    try { await api.patch(`/cv/audit/${x.id}`, { status, resolution }); q.reload(); } catch (e) { fail(e); }
  };
  return (
    <div className="flex-1 overflow-auto px-8 py-5">
      <div className="flex items-center gap-4 mb-3">
        <span className="text-muted">{(q.data || []).filter((x) => x.status === "open").length} open of {q.data?.length ?? 0}. Answering a question does not change any entry: edit the entry itself (link on each question), then mark the question answered.</span>
        <select className="input w-auto" value={show} onChange={(e) => setShow(e.target.value as "open" | "all")}><option value="open">Open</option><option value="all">All</option></select>
      </div>
      <ul className="max-w-[1000px]">
        {items.map((x) => (
          <li key={x.id} className={"py-3 border-b border-line " + (x.status !== "open" ? "text-muted" : "")}>
            <div className="flex items-baseline gap-3">
              <span className={"chip " + (x.kind === "conflict" || x.kind === "error" ? "text-accent2 border-accent2" : "")}>{x.kind}</span>
              <span className="label">{x.field}</span>
              <span className="flex-1" />
              {x.entry_id && <a className="pf-link" href={href(`cv/${sectionOfEntry(x, sectionOf)}`, { entry: x.entry_id })}>Open entry</a>}
              {x.status === "open"
                ? <><button className="pf-link" onClick={() => resolve(x, "resolved")}>Answered</button><button className="pf-link" onClick={() => resolve(x, "dismissed")}>Not needed</button></>
                : <button className="pf-link" onClick={() => resolve(x, "open")}>Reopen</button>}
            </div>
            <p className="mt-1 leading-snug">{x.detail}</p>
            {x.options.length > 0 && <div className="mt-1 text-muted">Options: {x.options.join(" / ")}</div>}
            {x.recommended && <div className="mt-0.5">Recommended: <span className="font-medium">{x.recommended}</span></div>}
            <div className="mt-0.5 mono text-[11px] text-muted">Sources: {x.sources.join(", ")}</div>
            {x.resolution && <div className="mt-1">Your answer: {x.resolution}</div>}
          </li>
        ))}
      </ul>
    </div>
  );
  function sectionOfEntry(x: Question, m: Record<string, string>) {
    void st;
    const sec = x.entry_key.split("-")[0];
    const guess: Record<string, string> = { edu: "education", ta: "experience", ga: "experience", ra: "experience", res: "experience", job: "experience", biz: "experience", lead: "experience", vol: "experience",
      pub: "research", pres: "research", aw: "education", comp: "education", ex: "research", sk: "skills", cert: "education", course: "education", lang: "skills", ref: "profile", sum: "profile", prj: "projects" };
    return guess[sec] || m[sec] || "profile";
  }
}

function Sources() {
  const s = useLoad(() => api.get<SourceRow[]>("/cv/sources"), []);
  const { fail } = useApp();
  return (
    <div className="flex-1 overflow-auto px-8 py-5">
      <p className="text-muted mb-3 max-w-[760px]">The files the audit read. They were only read: nothing was changed, moved or copied. Letters (L) and the Atlas back up dates and amounts.</p>
      <table className="w-full max-w-[1100px] text-[12.5px]">
        <thead><tr className="text-left border-b border-ink"><th className="label py-1 w-14">Key</th><th className="label">Source</th><th className="label w-24">Date</th><th className="label w-16" /></tr></thead>
        <tbody>
          {(s.data || []).map((r) => (
            <tr key={r.key} className="border-b border-line align-top">
              <td className="mono py-1.5">{r.key}</td>
              <td className="py-1.5">{r.label}{r.note && <div className="text-muted">{r.note}</div>}</td>
              <td className="mono text-muted py-1.5">{r.date}</td>
              <td className="py-1.5 text-right">{r.path && <button className="pf-link" disabled={!r.exists} title={r.exists ? r.path : "Not reachable now"} onClick={() => api.post(`/cv/sources/${r.key}/reveal`, {}).catch(fail)}>Show</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function History() {
  const h = useLoad(() => api.get<{ items: { id: number; ts: string; entity: string; entity_id: number; field: string; old: string | null; new: string | null; origin: string }[]; total: number }>("/cv/changes?limit=300"), []);
  return (
    <div className="flex-1 overflow-auto px-8 py-5">
      <p className="text-muted mb-3">{h.data ? `${Math.min(300, h.data.total)} of ${h.data.total} changes, newest first.` : ""} Origin: audit (imported), manual (typed here), document (approved from a document), atlas (linked).</p>
      <table className="w-full max-w-[1100px] text-[12px]">
        <tbody>
          {(h.data?.items || []).map((c) => (
            <tr key={c.id} className="border-b border-line align-top">
              <td className="mono text-muted py-1 w-36">{c.ts.slice(0, 16).replace("T", " ")}</td>
              <td className="py-1 w-36">{c.entity} {c.entity_id}</td>
              <td className="py-1 w-28">{c.field}</td>
              <td className="py-1 text-muted">{c.old != null ? String(c.old).slice(0, 80) : ""}{c.old != null && c.new != null ? " → " : ""}{c.new != null ? String(c.new).slice(0, 80) : ""}</td>
              <td className="py-1 label w-20">{c.origin}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ------------------------------------------------------------------ Projects (Project Atlas)

interface AtlasItem { id: number; atlas_id: string; name: string; years: string; organization: string; context: string; typology: string; contribution: string; leadership: string; featured: string;
  uses: { id: number; section: string; title: string; visibility: string }[] }

function Projects({ st }: { st: CvStatus }) {
  const { fail, toast } = useApp();
  const a = useLoad(() => api.get<{ available: boolean; items: AtlasItem[]; differences: { atlas_id: string; issue: string; entries: number[] }[] }>("/cv/atlas"), []);
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  if (!st.atlas) return <div className="p-8 text-muted">Portfolio Studio is not switched on for this database, so the Project Atlas cannot be read.</div>;
  const items = (a.data?.items || []).filter((p) => !q || (p.atlas_id + " " + p.name + " " + p.organization + " " + p.context).toLowerCase().includes(q.toLowerCase()));
  const link = async () => {
    try { const r = await api.post<{ created: number[] }>("/cv/atlas/link", { atlas_ids: picked }); toast(`${r.created.length} project(s) added to Selected Projects.`, "ok"); setPicked([]); a.reload(); } catch (e) { fail(e); }
  };
  return (
    <div className="flex-1 flex min-h-0">
      <div className="flex-1 overflow-auto">
        <PfHead title="Projects" sub="From the Project Atlas (Portfolio Studio). Names, years, organisation and role are read live; edit them in Portfolio Studio."
          primary={<button className="btn-primary" disabled={!picked.length} onClick={link}>Add {picked.length || ""} to Selected Projects</button>}>
          <input className="input w-56" placeholder="Filter" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Filter projects" />
        </PfHead>
        {!!a.data?.differences.length && (
          <div className="mx-8 mt-4 border border-accent2 p-3 max-w-[1000px]">
            <div className="label text-accent2 mb-1">CV and Atlas disagree ({a.data.differences.length})</div>
            <ul>{a.data.differences.map((d, i) => <li key={i}><span className="mono">{d.atlas_id}</span> {d.issue} <a className="pf-link" href={href("cv/experience", { entry: d.entries[0] })}>Open entry</a></li>)}</ul>
            <p className="text-muted mt-1">Nothing is changed automatically: correct the CV entry or the Atlas.</p>
          </div>
        )}
        <table className="w-full text-[12.5px] mx-8 mt-4 max-w-[1100px]">
          <thead><tr className="text-left border-b border-ink"><th className="w-6" /><th className="label py-1 w-14">ID</th><th className="label">Project</th><th className="label w-24">Years</th><th className="label">Organisation</th><th className="label w-40">Context</th><th className="label">In the CV</th></tr></thead>
          <tbody>
            {items.map((p) => (
              <tr key={p.atlas_id} className="border-b border-line align-top">
                <td className="py-1.5"><input type="checkbox" aria-label={"Choose " + p.name} disabled={p.uses.some((u) => u.section === "projects")} checked={picked.includes(p.atlas_id)}
                  onChange={(e) => setPicked(e.target.checked ? [...picked, p.atlas_id] : picked.filter((x) => x !== p.atlas_id))} /></td>
                <td className="mono py-1.5">{p.atlas_id}</td>
                <td className="py-1.5">{p.name}</td>
                <td className="mono text-muted py-1.5">{p.years}</td>
                <td className="py-1.5 text-muted">{p.organization}</td>
                <td className="py-1.5 text-muted">{p.context}</td>
                <td className="py-1.5">{p.uses.map((u) => <a key={u.id} className="chip mr-1 hover:text-ink" href={href(u.section === "projects" ? "cv/projects" : "cv/experience", { entry: u.id })}>{u.section}</a>)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="mx-8 mt-6 mb-10 max-w-[1100px]"><EntryPages st={st} sections={["projects"]} title="Selected Projects" sub="The CV entries that point at Atlas projects. A title or organisation typed here replaces the Atlas wording in documents only." /></div>
      </div>
    </div>
  );
}
