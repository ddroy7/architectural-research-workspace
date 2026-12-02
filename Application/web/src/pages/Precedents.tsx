// Architectural Precedents: image-led archive (gallery and table) and the precedent sheet with documentation,
// analysis, evidence and sources. Nothing is pre-filled: every fact is typed by the user or linked to a source.
import { useState } from "react";
import {
  api, cite, COORD_PRECISION_LABEL, docTitle, fmtDate, IMAGE_KIND_LABEL, LOCATION_TYPE_LABEL, NO_MAP_TYPES, pagePlace, periodText, PRECEDENT_INFO,
  type AnswerStatus, type PCollectionRow, type PImage, type Precedent, type PrecedentRow, type PSource, type PTemplate,
} from "../api";
import { href, nav, useApp, useUi } from "../store";
import { download, Empty, ErrorNote, Field, Icon, IconBtn, Inline, Menu, Modal, PageHeader, useDebounced, useLoad } from "../ui";
import { MapView, Timeline } from "./PrecedentViews";
import { AnswerInput, CollectionPage, Collections, ComparePage, EvidencePicker, ImagePicker, NewCollection, saveAnswer, StatusSelect, Templates } from "./PrecedentTools";

export default function Precedents() {
  const { route } = useApp();
  const [a, b] = [route.parts[1], route.parts[2]];
  if (a === "compare") return <ComparePage />;
  if (a === "collections" && b) return <CollectionPage key={b} id={Number(b)} />;
  if (a && /^\d+$/.test(a)) return <Sheet key={a} id={Number(a)} />;
  return <Archive />;
}

// ---------------------------------------------------------------- archive

function Archive() {
  const { route, boot, fail } = useApp();
  const q = route.query;
  const tab = q.tab === "collections" || q.tab === "templates" ? q.tab : "archive";
  const [view, setView] = useUi<"gallery" | "table" | "timeline" | "map">("precedentView", "gallery");
  const [text, setText] = useState(q.q || "");
  const dq = useDebounced(text, 250);
  const { data, error, reload } = useLoad<{ items: PrecedentRow[]; typologies: string[]; climates: string[] }>(
    () => api.get("/precedents", { q: dq, project: q.project, collection: q.collection, typology: q.typology, climate: q.climate, sort: q.sort }),
    [dq, q.project, q.collection, q.typology, q.climate, q.sort]);
  const { data: collections } = useLoad<PCollectionRow[]>(() => api.get("/precedent-collections"), []);
  const [sel, setSel] = useState<Set<number>>(new Set());
  const [creating, setCreating] = useState(false);
  const [newColl, setNewColl] = useState(false);
  const setQ = (patch: Record<string, unknown>) => nav("precedents", { ...q, ...patch });
  const toggle = (id: number) => setSel((old) => { const n = new Set(old); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const items = data?.items || [];

  return (
    <>
      <PageHeader kicker="04 · Architectural Precedents" title="Precedents"
        right={<>
          <div className="flex border border-line rounded overflow-hidden mr-2" role="tablist">
            {([["archive", "Archive"], ["collections", "Collections"], ["templates", "Templates and fields"]] as const).map(([k, l]) => (
              <button key={k} role="tab" aria-selected={tab === k} onClick={() => nav("precedents", k === "archive" ? {} : { tab: k })} className={"h-7 px-3 text-[12px] " + (tab === k ? "bg-accent text-paper" : "bg-paper hover:bg-wash")}>{l}</button>
            ))}
          </div>
          <button className="btn-primary" onClick={() => setCreating(true)}><Icon name="plus" size={12} /> New precedent</button>
        </>} />
      {tab === "collections" ? <div className="flex-1 overflow-auto"><Collections /></div> : tab === "templates" ? <div className="flex-1 overflow-auto"><Templates /></div> : (
        <>
          <div className="flex items-center gap-2 px-6 h-11 border-b border-line shrink-0">
            <div className="relative w-[240px]">
              <Icon name="search" size={12} className="absolute left-2 top-2 text-muted" />
              <input className="input pl-7" placeholder="Search name, architect, place, answers" aria-label="Search precedents" value={text} onChange={(e) => setText(e.target.value)} />
            </div>
            <select className="input w-auto max-w-[180px]" aria-label="Project" value={q.project || ""} onChange={(e) => setQ({ project: e.target.value || undefined })}>
              <option value="">All projects</option>{boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
            <select className="input w-auto max-w-[180px]" aria-label="Collection" value={q.collection || ""} onChange={(e) => setQ({ collection: e.target.value || undefined })}>
              <option value="">All collections</option>{collections?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
            {data && data.typologies.length > 0 && (
              <select className="input w-auto max-w-[160px]" aria-label="Typology" value={q.typology || ""} onChange={(e) => setQ({ typology: e.target.value || undefined })}>
                <option value="">All typologies</option>{data.typologies.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            )}
            {data && data.climates.length > 0 && (
              <select className="input w-auto max-w-[160px]" aria-label="Climate" value={q.climate || ""} onChange={(e) => setQ({ climate: e.target.value || undefined })}>
                <option value="">All climates</option>{data.climates.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            )}
            <div className="flex-1" />
            <span className="mono text-muted whitespace-nowrap" data-total>{data ? `${items.length} precedent${items.length === 1 ? "" : "s"}` : "…"}</span>
            <select className="input w-auto" aria-label="Sort by" value={q.sort || "name"} onChange={(e) => setQ({ sort: e.target.value })}>
              <option value="name">Name</option><option value="year">Year</option><option value="architect">Architect</option><option value="location">Location</option><option value="updated">Last changed</option>
            </select>
            <IconBtn icon="grid" title="Gallery view" active={view === "gallery"} onClick={() => setView("gallery")} />
            <IconBtn icon="table" title="Table view" active={view === "table"} onClick={() => setView("table")} />
            <IconBtn icon="timeline" title="Timeline view" active={view === "timeline"} onClick={() => setView("timeline")} />
            <IconBtn icon="globe" title="Map view" active={view === "map"} onClick={() => setView("map")} />
            <Menu align="right" title="Export" button={<><Icon name="download" size={12} /> Export <Icon name="chevD" size={10} /></>} items={[
              { label: `${sel.size ? "Selected" : "All"} precedents as CSV`, onClick: () => download(`/api/export/precedents?format=csv&download=1${sel.size ? "&ids=" + [...sel].join(",") : ""}`) },
              { label: `${sel.size ? "Selected" : "All"} precedents as Markdown`, onClick: () => download(`/api/export/precedents?format=md&download=1${sel.size ? "&ids=" + [...sel].join(",") : ""}`) },
              { label: `${sel.size ? "Selected" : "All"} precedents as Word document (.docx)`, onClick: () => download(`/api/export/precedents?format=docx&download=1${sel.size ? "&ids=" + [...sel].join(",") : ""}`) },
            ]} />
          </div>
          {sel.size > 0 && (
            <div className="flex items-center gap-1.5 px-6 h-9 border-b border-line shrink-0" data-bulk>
              <span className="label text-ink mr-1">{sel.size} selected</span>
              <button className="btn-primary" disabled={sel.size < 2} onClick={() => nav("precedents/compare", { ids: [...sel].join(",") })}><Icon name="compare" size={12} /> Compare side by side</button>
              {collections && collections.length > 0 && <Menu button={<>Add to collection <Icon name="chevD" size={10} /></>} items={collections.map((c) => ({ label: c.name, onClick: () => api.patch("/precedent-collections/" + c.id, { add: [...sel] }).then(() => nav("precedents/collections/" + c.id)).catch(fail) }))} />}
              <button className="btn" onClick={() => setNewColl(true)}>New collection from selection</button>
              <button className="btn-ghost" onClick={() => setSel(new Set())}>Clear selection</button>
            </div>
          )}
          <div className="flex-1 overflow-auto" data-precedent-list>
            {error ? <ErrorNote text={error} /> : data && items.length === 0 ? (
              <Empty title={dq || q.project || q.collection || q.typology || q.climate ? "No precedents match" : "The precedent archive is empty"}>
                {dq || q.project || q.collection ? "Change or clear the filters." : "Add a building or project you are studying. Nothing is filled in for you: every fact is entered by you or linked to a source in your library."}
              </Empty>
            ) : view === "timeline" ? <Timeline items={items} sel={sel} toggle={toggle} /> : view === "map" ? <MapView items={items} sel={sel} toggle={toggle} /> : view === "gallery" ? (
              <div className="grid gap-x-6 gap-y-8 p-6" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))" }}>
                {items.map((p) => (
                  <figure key={p.id} data-precedent={p.id} className="group relative">
                    <a href={href("precedents/" + p.id)} className="block">
                      <div className={"aspect-[4/3] bg-paper border overflow-hidden flex items-center justify-center " + (sel.has(p.id) ? "border-accent" : "border-line group-hover:border-muted")}>
                        {p.cover ? <img src={p.cover} alt="" loading="lazy" className="w-full h-full object-cover" /> : <span className="label">No image yet</span>}
                      </div>
                      <figcaption className="mt-2">
                        <div className="h-serif text-[16px] leading-snug">{p.name}</div>
                        <div className="mono text-muted uppercase text-[10.5px] tracking-wide mt-0.5">{[p.architect, p.location, p.year].filter(Boolean).join(" · ") || "No details yet"}</div>
                        <div className="flex flex-wrap gap-1 mt-1.5">{p.typology && <span className="chip">{p.typology}</span>}{p.climate && <span className="chip">{p.climate}</span>}</div>
                      </figcaption>
                    </a>
                    <input type="checkbox" aria-label={`Select ${p.name}`} className={"absolute top-2 left-2 " + (sel.has(p.id) ? "" : "opacity-0 group-hover:opacity-100 focus:opacity-100")} checked={sel.has(p.id)} onChange={() => toggle(p.id)} />
                  </figure>
                ))}
              </div>
            ) : (
              <table className="w-full border-collapse text-[12.5px]">
                <thead className="sticky top-0 bg-bg z-[1]">
                  <tr className="text-left border-b border-line label">
                    <th className="w-8 pl-6" /><th className="font-normal h-7 w-12" /><th className="font-normal">Project</th><th className="font-normal">Architect</th><th className="font-normal">Location</th><th className="font-normal">Year</th><th className="font-normal">Typology</th><th className="font-normal">Climate</th>
                    <th className="font-normal text-right">Images</th><th className="font-normal text-right">Answers</th><th className="font-normal text-right pr-6">Sources</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((p) => (
                    <tr key={p.id} data-precedent={p.id} className="border-b border-line hover:bg-wash cursor-pointer" onClick={() => nav("precedents/" + p.id)}>
                      <td className="pl-6" onClick={(e) => e.stopPropagation()}><input type="checkbox" aria-label={`Select ${p.name}`} checked={sel.has(p.id)} onChange={() => toggle(p.id)} /></td>
                      <td className="py-1">{p.cover ? <img src={p.cover} alt="" loading="lazy" className="w-10 h-8 object-cover border border-line" /> : <div className="w-10 h-8 border border-line" />}</td>
                      <td className="font-serif text-[14px] pr-3">{p.name}</td><td className="pr-3">{p.architect}</td><td className="pr-3">{p.location}</td><td className="mono pr-3">{p.year}</td><td className="pr-3 text-muted">{p.typology}</td><td className="pr-3 text-muted">{p.climate}</td>
                      <td className="mono text-right">{p.n_images}</td><td className="mono text-right">{p.n_answers}</td><td className="mono text-right pr-6">{p.n_sources}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </>
      )}
      {creating && <NewPrecedent onClose={() => setCreating(false)} onDone={(p) => { reload(); nav("precedents/" + p.id); }} defaults={{ project: q.project, collection: q.collection }} />}
      {newColl && <NewCollection precedents={[...sel]} projects={boot.projects} fail={fail} onClose={() => setNewColl(false)} onDone={(c) => nav("precedents/collections/" + c.id)} />}
    </>
  );
}

function NewPrecedent({ onClose, onDone, defaults }: { onClose: () => void; onDone: (p: Precedent) => void; defaults: { project?: string; collection?: string } }) {
  const { boot, fail } = useApp();
  const { data: templates } = useLoad<PTemplate[]>(() => api.get("/precedent-templates"), []);
  const [f, setF] = useState<Record<string, string>>({ name: "", project: defaults.project || "", template_id: "" });
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const save = () => api.post<Precedent>("/precedents", {
    ...f, projects: f.project ? [Number(f.project)] : [], collection_id: defaults.collection ? Number(defaults.collection) : undefined,
    template_id: f.template_id === "" ? undefined : Number(f.template_id),
  }).then(onDone).catch(fail);
  return (
    <Modal title="New precedent" onClose={onClose} footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!f.name.trim()} onClick={save}>Create precedent</button></>}>
      <p className="text-muted mb-4">Enter only what you know. Everything can be completed later, and nothing is looked up or filled in automatically.</p>
      <Field label="Project name"><input autoFocus className="input" value={f.name} onChange={set("name")} onKeyDown={(e) => e.key === "Enter" && f.name.trim() && save()} /></Field>
      <div className="grid grid-cols-2 gap-3">
        {PRECEDENT_INFO.slice(0, 4).map(([k, l]) => <Field key={k} label={l}><input className="input" value={f[k] || ""} onChange={set(k)} /></Field>)}
        <Field label="Analysis framework"><select className="input" value={f.template_id} onChange={set("template_id")}><option value="">Default</option>{templates?.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}<option value="0">None</option></select></Field>
        <Field label="Research project"><select className="input" value={f.project} onChange={set("project")}><option value="">None</option>{boot.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------- precedent sheet

function Sheet({ id }: { id: number }) {
  const { boot, fail, confirm, toast } = useApp();
  const { data: p, error, set, reload } = useLoad<Precedent>(() => api.get("/precedents/" + id), [id]);
  const { data: templates } = useLoad<PTemplate[]>(() => api.get("/precedent-templates"), []);
  const [imgPicker, setImgPicker] = useState(false);
  const [evidence, setEvidence] = useState<null | { fieldId: number | null; label?: string }>(null);
  const [zoom, setZoom] = useState<PImage | null>(null);
  if (error) return <ErrorNote text={error} />;
  if (!p) return <div className="p-6 label">Loading</div>;
  const patch = (body: Record<string, unknown>) => api.patch<Precedent>("/precedents/" + id, body).then(set).catch(fail);
  const answer = async (fid: number, body: { value?: string; status?: AnswerStatus }) => {
    try { const a = await saveAnswer(id, fid, body); set((cur) => (cur ? { ...cur, answers: { ...cur.answers, [String(fid)]: a } } : cur)); } catch (e) { fail(e); }
  };
  const remove = async () => {
    if (!(await confirm({ title: `Delete the precedent “${p.name}”?`, body: "Its analysis, answers, source links and uploaded pictures are deleted. Library documents, saved quotations and files in your folders are not touched.", confirm: "Delete precedent", danger: true }))) return;
    api.del("/precedents/" + id).then(() => { toast("Precedent deleted.", "ok"); nav("precedents"); }).catch(fail);
  };
  const delImage = async (i: PImage) => {
    if (!(await confirm({ title: "Remove this picture from the precedent?", body: i.origin === "upload" ? "The uploaded picture is deleted from the database." : "Only the link is removed. The file or captured region itself is kept.", confirm: "Remove", danger: true }))) return;
    api.del("/precedent-images/" + i.id).then(reload).catch(fail);
  };
  const kinds = Object.keys(IMAGE_KIND_LABEL).filter((k) => p.images.some((i) => i.kind === k));
  const hasCoords = p.lat != null && p.lng != null;
  const bySource = (fid: number | null) => p.sources.filter((s) => s.field_id === fid);

  return (
    <>
      <header className="px-6 pt-5 pb-3 border-b border-line shrink-0">
        <div className="label mb-1"><a className="hover:text-ink" href={href("precedents")}>04 · Architectural Precedents</a> / Precedent</div>
        <div className="flex items-start gap-3">
          <div className="flex-1 min-w-0">
            <Inline className="h-serif text-[26px] leading-tight" label="Project name" value={p.name} onSave={(v) => v.trim() && patch({ name: v.trim() })} />
            <div className="mono text-muted uppercase text-[11px] tracking-wide">{[p.architect, p.location, periodText(p) || p.year].filter(Boolean).join(" · ") || "No details recorded yet"}</div>
          </div>
          <Menu align="right" title="Export" button={<><Icon name="download" size={12} /> Export <Icon name="chevD" size={10} /></>} items={[
            { label: "This precedent as Markdown", onClick: () => download(`/api/export/precedents?format=md&ids=${id}&download=1`) },
            { label: "This precedent as Word document (.docx)", onClick: () => download(`/api/export/precedents?format=docx&ids=${id}&download=1`) },
            { label: "This precedent as CSV", onClick: () => download(`/api/export/precedents?format=csv&ids=${id}&download=1`) },
          ]} />
          <IconBtn icon="trash" title="Delete precedent" onClick={remove} />
        </div>
      </header>
      <div className="flex-1 overflow-auto" data-sheet={id}>
        <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_280px] gap-x-10 px-6 py-5 max-w-[1320px]">
          <div className="min-w-0">
            {/* 01 general information */}
            <SheetSection n="01" title="General information">
              <div className="grid grid-cols-2 lg:grid-cols-3 gap-x-5 gap-y-3" data-info>
                {PRECEDENT_INFO.map(([k, l]) => (
                  <label key={k} className="block"><div className="label mb-0.5">{l}</div>
                    <Inline label={l} className="text-[13.5px]" placeholder="Not recorded" value={(p as any)[k]} onSave={(v) => patch({ [k]: v.trim() })} /></label>
                ))}
              </div>
              <div className="grid grid-cols-2 lg:grid-cols-3 gap-x-5 gap-y-3 mt-3" data-coords>
                {([["lat", "Latitude, decimal degrees", "for example 41.88, south is negative"], ["lng", "Longitude, decimal degrees", "for example -87.63, west is negative"]] as const).map(([k, l, ph]) => (
                  <label key={k} className="block"><div className="label mb-0.5">{l}</div>
                    <Inline label={l} className="mono text-[12.5px]" placeholder={"Not recorded, " + ph} value={p[k] == null ? "" : String(p[k])} onSave={(v) => patch({ [k]: v.trim() })} /></label>
                ))}
                <div className="text-muted text-[12px] self-end pb-1">Used only by the map view. Typed by you; no place is looked up.</div>
              </div>
              {/* how exact the place is, and where the numbers come from */}
              <div className="grid grid-cols-2 lg:grid-cols-3 gap-x-5 gap-y-3 mt-3" data-place>
                <label className="block"><div className="label mb-0.5">Kind of location</div>
                  <select className="input" aria-label="Kind of location" value={p.location_type || ""} onChange={(e) => patch({ location_type: e.target.value })}>
                    {Object.entries(LOCATION_TYPE_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                  </select></label>
                <label className="block"><div className="label mb-0.5">The coordinates mark</div>
                  <select className="input" aria-label="Precision of the coordinates" disabled={!hasCoords} value={p.coord_precision || ""} onChange={(e) => patch({ coord_precision: e.target.value })}>
                    {Object.entries(COORD_PRECISION_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                  </select></label>
                <label className="block"><div className="label mb-0.5">Source of the coordinates</div>
                  <Inline label="Source of the coordinates" className="text-[13px]" placeholder="Where the numbers come from, in your words" value={p.coord_source || ""} onSave={(v) => patch({ coord_source: v.trim() })} /></label>
                <label className={"flex items-center gap-2 col-span-2 lg:col-span-3 text-[12.5px] " + (hasCoords ? (p.coord_verified ? "text-accent" : "text-accent2") : "text-muted")} title="Tick after checking the numbers against the source you named">
                  <input type="checkbox" aria-label="Coordinates checked" disabled={!hasCoords} checked={!!p.coord_verified} onChange={(e) => patch({ coord_verified: e.target.checked })} />
                  {!hasCoords ? (NO_MAP_TYPES.includes(p.location_type) ? "This kind of location has no point on the map." : "No coordinates entered.")
                    : p.coord_verified ? "Coordinates checked by me against the source" : "Coordinates not checked yet. Tick after checking them against the source; a later change unticks this again."}
                </label>
              </div>
              {/* the period: one year, a range, or still going on */}
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-x-5 gap-y-3 mt-3" data-period>
                <label className="block"><div className="label mb-0.5">First year</div>
                  <Inline label="First year" className="mono text-[12.5px]" placeholder="for example 1987" value={p.year_start == null ? "" : String(p.year_start)} onSave={(v) => patch({ year_start: v.trim() })} /></label>
                <label className="block"><div className="label mb-0.5">Last year</div>
                  <Inline label="Last year" className="mono text-[12.5px]" placeholder={p.ongoing ? "ongoing" : "same year, or for example 1991"} value={p.year_end == null ? "" : String(p.year_end)} onSave={(v) => patch({ year_end: v.trim() })} /></label>
                <label className="flex items-center gap-2 self-end pb-1.5 text-[12.5px]"><input type="checkbox" aria-label="Ongoing" checked={!!p.ongoing} onChange={(e) => patch({ ongoing: e.target.checked })} /> Ongoing (still in use or still being built)</label>
                <label className="block"><div className="label mb-0.5">What the years mean</div>
                  <Inline label="What the years mean" className="text-[13px]" placeholder="for example construction, occupation" value={p.date_note || ""} onSave={(v) => patch({ date_note: v.trim() })} /></label>
                <div className="text-muted text-[12px] col-span-2 lg:col-span-4">Used by the timeline. Entered by you; “Completion year” above stays free text and is used when no first year is entered.</div>
              </div>
              <label className="block mt-4"><div className="label mb-0.5">Project description</div>
                <Inline multiline label="Project description" className="font-serif text-[15px] leading-relaxed" placeholder="Describe the project in your own words, or leave empty" value={p.description} onSave={(v) => patch({ description: v })} /></label>
            </SheetSection>

            {/* 02 documentation */}
            <SheetSection n="02" title="Architectural documentation" right={<button className="btn" onClick={() => setImgPicker(true)}><Icon name="plus" size={12} /> Add photograph, plan, section or diagram</button>}>
              {p.images.length === 0 ? <p className="text-muted">No pictures yet. Add picture files, link images from your research folders, or use regions you captured from books and papers in the reader. Each keeps its caption and source.</p> : kinds.map((k) => (
                <div key={k} className="mb-5" data-kind={k}>
                  <div className="label mb-2">{IMAGE_KIND_LABEL[k]}s</div>
                  <div className="grid gap-x-5 gap-y-6" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))" }}>
                    {p.images.filter((i) => i.kind === k).map((i) => (
                      <figure key={i.id} data-image={i.id} className="group">
                        <div className="relative">
                          <button className="block w-full" onClick={() => setZoom(i)} title="Enlarge"><img src={i.src} alt={i.caption} loading="lazy" className={"w-full bg-paper border border-line " + (k === "photo" ? "aspect-[4/3] object-cover" : "aspect-[4/3] object-contain")} /></button>
                          <div className="absolute top-1 right-1 flex bg-paper border border-line opacity-0 group-hover:opacity-100 focus-within:opacity-100">
                            <IconBtn icon="star" fill={p.cover_image_id === i.id} active={p.cover_image_id === i.id} title="Use as cover image" onClick={() => patch({ cover_image_id: i.id })} />
                            <Menu className="h-7 w-7 inline-flex items-center justify-center text-muted hover:text-ink" align="right" title="Change kind" button={<Icon name="layers" />} items={Object.entries(IMAGE_KIND_LABEL).map(([kk, v]) => ({ label: v, checked: i.kind === kk, onClick: () => api.patch("/precedent-images/" + i.id, { kind: kk }).then(reload).catch(fail) }))} />
                            <IconBtn icon="trash" title="Remove picture" onClick={() => delImage(i)} />
                          </div>
                        </div>
                        <figcaption className="mt-1.5">
                          <Inline label="Caption" className="text-[13px]" placeholder="Caption" value={i.caption} onSave={(v) => api.patch("/precedent-images/" + i.id, { caption: v }).then(reload).catch(fail)} />
                          <Inline label="Image source" className="mono text-[10.5px] text-muted" placeholder="Image source or credit" value={i.credit} onSave={(v) => api.patch("/precedent-images/" + i.id, { credit: v }).then(reload).catch(fail)} />
                          <ImageOrigin i={i} />
                        </figcaption>
                      </figure>
                    ))}
                  </div>
                </div>
              ))}
            </SheetSection>

            {/* 03 analysis */}
            <SheetSection n="03" title="Research analysis" right={
              <label className="flex items-center gap-2"><span className="label">Framework</span>
                <select className="input w-auto" aria-label="Analysis framework" value={p.template_id || ""} onChange={(e) => patch({ template_id: e.target.value || null })}>
                  <option value="">None</option>{templates?.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                </select>
                <a className="label hover:text-ink" href={href("precedents", { tab: "templates" })}>Edit templates →</a>
              </label>}>
              {p.field_groups.length === 0 && <p className="text-muted">Choose an analysis framework above, or add this precedent to a collection with a questionnaire.</p>}
              {p.field_groups.map((g) => (
                <div key={g.name} className="mb-6" data-group={g.name}>
                  <div className="flex items-baseline gap-2 mb-1"><span className="label text-ink">{g.name}</span><span className="label">{g.via === "collection" ? "questionnaire of a collection" : g.via === "other" ? "answered, not in a current template" : "own framework"}</span></div>
                  {g.fields.map((f) => {
                    const a = p.answers[String(f.id)] || { value: "", status: "unverified" as AnswerStatus };
                    const ev = bySource(f.id);
                    return (
                      <div key={f.id} className="grid grid-cols-[220px_minmax(0,1fr)] gap-4 py-3 border-t border-line" data-field={f.id}>
                        <div><div className="font-medium">{f.label}</div>{f.help && <div className="text-muted text-[12px]">{f.help}</div>}
                          {a.value && <div className="mt-1.5"><StatusSelect status={a.status} onChange={(status) => answer(f.id, { status })} /></div>}</div>
                        <div className="min-w-0">
                          <AnswerInput field={f} value={a.value} onSave={(value) => answer(f.id, { value })} />
                          {ev.map((s) => <SourceLine key={s.id} s={s} onChanged={reload} />)}
                          <button className="label hover:text-ink mt-1.5" onClick={() => setEvidence({ fieldId: f.id, label: f.label })}>+ Evidence: quotation or source page</button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              ))}
            </SheetSection>

            {/* 04 sources */}
            <SheetSection n="04" title="Sources" right={<button className="btn" onClick={() => setEvidence({ fieldId: null })}><Icon name="plus" size={12} /> Add source</button>}>
              {p.sources.length === 0 ? <p className="text-muted">Link the books and papers this precedent is documented in. Use saved quotations for exact wording with page references.</p> : (
                <div data-sources>
                  {bySource(null).map((s) => <SourceLine key={s.id} s={s} onChanged={reload} />)}
                  {p.sources.some((s) => s.field_id) && <div className="label mt-4 mb-1">Evidence attached to analysis fields</div>}
                  {p.sources.filter((s) => s.field_id).map((s) => <SourceLine key={s.id} s={s} onChanged={reload} showField />)}
                </div>
              )}
            </SheetSection>
          </div>

          <aside className="xl:border-l xl:border-line xl:pl-6 space-y-5 text-[12.5px]">
            {p.cover && <img src={p.cover} alt="" className="w-full border border-line" />}
            <div>
              <div className="label mb-1">Research projects</div>
              {boot.projects.map((pr) => (
                <label key={pr.id} className="flex items-center gap-2"><input type="checkbox" checked={p.projects.includes(pr.id)} onChange={(e) => patch({ projects: e.target.checked ? [...p.projects, pr.id] : p.projects.filter((x) => x !== pr.id) })} /><span className="truncate">{pr.name}</span></label>
              ))}
            </div>
            <div>
              <div className="label mb-1">Collections</div>
              {p.collections.length === 0 && <p className="text-muted">Not in a collection.</p>}
              {p.collections.map((c) => <a key={c.id} className="block hover:text-accent font-serif text-[14px]" href={href("precedents/collections/" + c.id)}>{c.name}</a>)}
            </div>
            <div>
              <div className="label mb-1">Status of the analysis</div>
              {(["verified", "analysis", "unverified"] as AnswerStatus[]).map((s) => {
                const n = Object.values(p.answers).filter((a) => a.value && a.status === s).length;
                return <div key={s} className="flex justify-between mono"><span>{s === "verified" ? "Verified against sources" : s === "analysis" ? "My analysis" : "Unverified"}</span><span>{n}</span></div>;
              })}
            </div>
            <div className="mono text-muted text-[10.5px]">Changed {fmtDate(p.updated_at)}</div>
          </aside>
        </div>
      </div>
      {imgPicker && <ImagePicker precedentId={id} onClose={() => setImgPicker(false)} onAdded={reload} />}
      {evidence && <EvidencePicker precedentId={id} fieldId={evidence.fieldId} fieldLabel={evidence.label} onClose={() => setEvidence(null)} onAdded={reload} />}
      {zoom && (
        <div className="fixed inset-0 z-[60] bg-black/80 flex flex-col items-center justify-center p-8" onClick={() => setZoom(null)} role="dialog" aria-label="Enlarged picture">
          <img src={zoom.src} alt={zoom.caption} className="max-w-full max-h-[86vh] object-contain bg-white" />
          <div className="text-white mt-3 text-center"><span className="label text-white/70 mr-2">{IMAGE_KIND_LABEL[zoom.kind]}</span>{zoom.caption}{zoom.credit && <span className="mono text-white/70 ml-2">{zoom.credit}</span>}</div>
        </div>
      )}
    </>
  );
}

function SheetSection({ n, title, right, children }: { n: string; title: string; right?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="mb-9">
      <div className="flex items-center justify-between min-h-9 border-b border-ink/70 mb-4 gap-3 flex-wrap">
        <div className="flex items-baseline gap-3"><span className="label">{n}</span><h2 className="h-serif text-[18px]">{title}</h2></div>
        {right}
      </div>
      {children}
    </section>
  );
}

function ImageOrigin({ i }: { i: PImage }) {
  if (i.origin === "upload") return <div className="mono text-[10px] text-muted/80">Picture stored in Research Workspace</div>;
  const docId = i.doc_id || i.ann_doc_id;
  if (!docId) return <div className="mono text-[10px] text-accent2">The linked source is no longer in the library</div>;
  const who = cite({ authors: i.doc_authors, year: i.doc_year }) || docTitle({ title: i.doc_title, filename: i.doc_filename });
  return (
    <a className="block mono text-[10px] text-muted hover:text-accent" href={href("read/" + docId, i.annotation_id ? { page: (i.page_index || 0) + 1, ann: i.annotation_id } : undefined)}>
      {i.origin === "capture" ? `Captured from ${who}, ${pagePlace({ page_index: i.page_index || 0, doc_ext: i.doc_ext })}${i.printed_page ? `, printed p. ${i.printed_page} (${i.printed_verified ? "verified" : "unverified"})` : ""}` : `File in research folder: ${who}`}
      {i.doc_status === "missing" && <span className="text-accent2"> · file missing</span>}
    </a>
  );
}

function SourceLine({ s, onChanged, showField }: { s: PSource; onChanged: () => void; showField?: boolean }) {
  const { fail, confirm } = useApp();
  const removeLink = async () => {
    if ((s.note || s.pages) && !(await confirm({ title: "Remove this source link?", body: "Its note and its page reference are deleted with it. The document and the saved quotation stay in the library.", confirm: "Remove link", danger: true }))) return;
    api.del("/precedent-sources/" + s.id).then(onChanged).catch(fail);
  };
  const who = s.doc_title ? `${cite({ authors: s.doc_authors, year: s.doc_year }) || "Unknown author"}, ${s.doc_title}` : "Source no longer in the library";
  const to = s.doc_id ? href("read/" + s.doc_id, s.annotation_id && s.page_index != null ? { page: s.page_index + 1, ann: s.annotation_id } : undefined) : undefined;
  return (
    <div className="group flex gap-2 mt-2 pl-3 border-l-2 border-accent2" data-source={s.id}>
      <div className="flex-1 min-w-0">
        {showField && s.field_label && <div className="label">{s.field_label}</div>}
        {s.quote && <blockquote className="font-serif text-[13.5px] leading-snug">“{s.quote}”</blockquote>}
        <div className="mono text-muted text-[11px]">
          {to ? <a className="hover:text-accent" href={to}>{who}</a> : who}
          {s.annotation_id && s.page_index != null
            ? <> · {pagePlace({ page_index: s.page_index, doc_ext: s.doc_ext }, true)}{s.printed_page ? <> · printed p. {s.printed_page} <span className={s.printed_verified ? "" : "text-accent2"}>({s.printed_verified ? "verified" : "unverified"})</span></> : null}</>
            : <> · pp. <input className="bg-transparent border-b border-line w-20 mono focus:outline-none focus:border-accent" aria-label="Pages" placeholder="not given" defaultValue={s.pages} onBlur={(e) => e.target.value !== s.pages && api.patch("/precedent-sources/" + s.id, { pages: e.target.value }).then(onChanged).catch(fail)} /> <span title="Typed by you, not taken from a saved quotation">(entered by me)</span></>}
          {s.doc_status === "missing" && <span className="text-accent2"> · file missing</span>}
        </div>
        <Inline label="Note" className="text-[12px]" placeholder="Note" value={s.note} onSave={(v) => api.patch("/precedent-sources/" + s.id, { note: v }).then(onChanged).catch(fail)} />
      </div>
      <button className="opacity-0 group-hover:opacity-100 focus:opacity-100 text-muted hover:text-accent2 self-start" aria-label="Remove this source link" title="Remove this link (the document and quotation are kept)" onClick={removeLink}>×</button>
    </div>
  );
}
