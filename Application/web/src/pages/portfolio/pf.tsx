// Portfolio Studio: shared types, page thumbnails and small parts. Mirrors Application/server/dr/portfolio.py.
import { useEffect, useState } from "react";
import { api } from "../../api";
import { pdfjs, PDF_OPTS } from "../../pdf";
import { href, nav, useApp } from "../../store";

export interface PfFile {
  id: number; project_id: number; mode: "linked" | "managed"; path: string; origin_path: string; abs_path: string;
  filename: string; ext: string; size: number | null; mtime: number | null; sha256: string | null;
  page_count: number | null; page_sizes: [number, number, number][]; protected: number; available: number;
  label: string; checked_at: string | null; created_at: string;
  source_kind?: string; source_label?: string; outdated?: string[] | null; generated_from?: { filename: string; artboards: number[] }[] | null;
}
export interface PageSel { page: number; rotate: 0 | 90 | 180 | 270; split?: "left" | "right" }
export interface PfVersion {
  id: number; project_id: number; name: string; file_id: number | null; pages: PageSel[] | null;
  approved_sha256: string | null; approved_at: string | null; state: "ok" | "changed" | "missing" | "kept";
  notes: string; sort: number; has_approved_copy: boolean; updated_at: string;
  source_kind?: string; source_label?: string; used_in?: number; recommended?: boolean;
  clean?: { status: "cleaned" | "review" | "no old footer found"; removed: number; kept_near_bottom: any[]; source: string;
    source_modified?: string; sha256: string; artboards: number[]; generated_at: string; pages?: number; sizes_mm?: number[][];
    recovered: number; warnings: string[]; fonts_missing: string[]; outdated: boolean };
}
export interface PfProject {
  id: number; atlas_id: string; name: string; start_year: number | null; end_year: number | null; ongoing: number;
  context: string; context2: string; contribution: "IND" | "TEAM" | ""; leadership: string; work_type: string;
  typology: string; organization: string; featured: "yes" | "no" | "pending"; description: string; notes: string;
  tags: string[]; source_ref: string; status: "active" | "archived"; meta_source: Record<string, string>; thumb_version_id: number | null;
  updated_at: string; created_at: string; deleted_at: string | null;
  n_files?: number; n_broken?: number; n_versions?: number; n_changed?: number;
  thumb?: { version_id: number; file_id: number; ext: string; page: number; sha: string } | null;
  files?: PfFile[]; versions?: PfVersion[]; used_in?: { id: number; name: string }[];
  src?: PfSrc; selected?: boolean; source_folder?: { folder: string; state: string; also?: string[]; exclude?: string[] } | null; sources?: PfSrc;
}

export interface PfSrc { n_ai: number; n_pdf: number; n_legacy: number; ready: boolean; legacy_only: boolean; outdated: number[];
  default_version_id: number | null; default_version: string | null; pages: number; n_versions: number; folder?: string | null;
  source_state?: "ready" | "outdated" | "illustrator" | "legacy" | "none";
  n_clean?: number; footer?: "cleaned" | "review" | null; last_generated?: string | null; source_modified?: string | null;
  recommended?: string | null; recommended_version_id?: number | null }

export const SOURCE_STATE: Record<string, [string, string]> = {
  ready: ["Ready", "Individual or generated PDF"], outdated: ["PDF outdated", "The Illustrator file changed after the PDF was made"],
  illustrator: ["Illustrator only", "Generate its PDF before the final export"],
  legacy: ["Old portfolio section", "Usable; an individual PDF is better"], none: ["No source", "Link a folder or a PDF before the final export"],
};

export function SourceBadge({ src }: { src?: PfSrc }) {
  if (!src) return null;
  const st = src.source_state || "none";
  const [label, tip] = SOURCE_STATE[st];
  return <span className={"chip " + (st === "ready" ? "" : st === "legacy" ? "text-muted" : "text-accent2")} title={tip}>{label}</span>;
}

/** The one selection of projects, shared by the Project Library and the Project Atlas (kept by the server). */
export function useSelection() {
  const [ids, setIds] = useState<string[]>([]);
  useEffect(() => {
    const load = () => api.get<{ atlas_ids: string[] }>("/pf/selection").then((r) => setIds(r.atlas_ids)).catch(() => {});
    load();
    window.addEventListener("pf-selection", load);
    window.addEventListener("focus", load);
    return () => { window.removeEventListener("pf-selection", load); window.removeEventListener("focus", load); };
  }, []);
  const send = (b: Record<string, unknown>) => api.post<{ atlas_ids: string[] }>("/pf/selection", b).then((r) => { setIds(r.atlas_ids); window.dispatchEvent(new Event("pf-selection")); });
  return { ids, set: (a: string[]) => send({ set: a }), toggle: (a: string) => send({ toggle: [a] }), add: (a: string[]) => send({ add: a }),
    remove: (a: string[]) => send({ remove: a }), clear: () => send({ clear: true }) };
}

/** Count of selected projects and what can be done with them. */
export function SelectionActions({ ids, clear, extra }: { ids: string[]; clear: () => void; extra?: React.ReactNode }) {
  const { fail, prompt, toast, confirm } = useApp();
  const [ports, setPorts] = useState<{ id: number; name: string }[]>([]);
  useEffect(() => { api.get<any[]>("/pf/portfolios").then(setPorts).catch(() => {}); }, []);
  const create = async () => {
    const name = await prompt({ title: `New portfolio from ${ids.length} project${ids.length === 1 ? "" : "s"}`, label: "Portfolio name", confirm: "Create" });
    if (!name?.trim()) return;
    api.post<any>("/pf/portfolios/from-selection", { name, atlas_ids: ids }).then((r) => {
      toast(r.placeholders.length ? `Created. ${r.placeholders.length} project(s) still need a PDF: ${r.placeholders.join(", ")}` : "Portfolio created", r.placeholders.length ? "warn" : "info");
      nav("portfolio/portfolios/" + r.id);
    }).catch(fail);
  };
  const addTo = (pid: number) => api.post<any>(`/pf/portfolios/${pid}/add-projects`, { atlas_ids: ids }).then((r) => {
    toast(`${r.added.length + r.placeholders.length} added${r.placeholders.length ? `, ${r.placeholders.length} still need a PDF` : ""}`, "info");
    nav("portfolio/portfolios/" + pid);
  }).catch(fail);
  const generate = async () => {
    if (!(await confirm({ title: `Generate PDFs for ${ids.length} project(s)?`, body: "Adobe Illustrator opens a copy of each linked Illustrator file and saves all its artboards as one PDF per project. The Illustrator files are not changed. Projects without an Illustrator file are skipped.", confirm: "Generate" }))) return;
    toast("Generating… Illustrator is working", "info");
    api.post<any>("/pf/generate/batch", { atlas_ids: ids }).then((r) => toast(`Generated ${r.done.length}; skipped ${r.skipped.length} without Illustrator file${r.failed.length ? `; failed ${r.failed.map((f: any) => f.atlas_id).join(", ")}` : ""}`, r.failed.length ? "warn" : "info")).catch(fail);
  };
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="font-medium">{ids.length} selected</span>
      <button className="btn-primary" disabled={!ids.length} onClick={create}>Create portfolio</button>
      <select className="input !w-auto !h-7" value="" disabled={!ids.length} onChange={(e) => e.target.value && addTo(Number(e.target.value))} aria-label="Add to portfolio">
        <option value="">Add to portfolio…</option>{ports.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select>
      <button className="btn" disabled={!ids.length} onClick={generate}>Generate PDFs</button>
      <a className="btn" href={href("portfolio/sources")}>Link folders</a>
      {extra}
      <button className="btn-ghost" disabled={!ids.length} onClick={clear}>Clear</button>
    </div>
  );
}

export const CONTEXTS: [string, string][] = [
  ["Undergraduate Academic", "#1554E8"], ["Graduate Academic", "#1995F9"], ["Professional", "#078798"],
  ["Research & Publications", "#944BDD"], ["Competition", "#F54287"], ["Community & Fellowship", "#FF6600"],
  ["Independent & Workshop", "#F2B705"],
];
export const ctxColor = (c: string) => CONTEXTS.find(([n]) => n === c)?.[1] || "#999";

export function years(p: PfProject) {
  if (!p.start_year) return "n.d.";
  if (p.ongoing) return `${p.start_year}–now`;
  return p.end_year && p.end_year !== p.start_year ? `${p.start_year}–${p.end_year}` : String(p.start_year);
}

export function missingFields(p: PfProject) {
  const m: string[] = [];
  if (!p.start_year) m.push("year");
  if (!p.context) m.push("context");
  if (!p.contribution) m.push("contribution");
  if (!p.work_type) m.push("work type");
  if (!p.typology) m.push("typology");
  return m;
}

/** The file, or the approved content of a version. `sha` (the content hash) makes the address change when the
 * content changes, so a preview made from earlier content is never shown again. */
export const fileUrl = (fileId: number, approvedVersion?: number, sha?: string | null) =>
  `/api/pf/files/${fileId}/file` + (approvedVersion ? `?approved=${approvedVersion}` : "?") + (sha ? `&c=${sha.slice(0, 12)}` : "");

export function bytes(n: number | null | undefined) {
  if (n == null) return "";
  if (n < 1024) return n + " B";
  if (n < 1024 * 1024) return (n / 1024).toFixed(0) + " KB";
  return (n / 1024 / 1024).toFixed(1) + " MB";
}

// ---- page thumbnails: one PDF open at a time per file, pages rendered on demand, kept for the session
const docs = new Map<string, Promise<any>>();
const thumbs = new Map<string, Promise<string | null>>();
let chain: Promise<unknown> = Promise.resolve();

function openDoc(url: string) {
  if (!docs.has(url)) {
    const task = pdfjs.getDocument({ url, ...PDF_OPTS });
    const p = task.promise.catch(() => null);
    docs.set(url, p);
    if (docs.size > 12) {   // keep memory small: forget the oldest open document
      const [first] = docs.keys();
      const old = docs.get(first);
      docs.delete(first);
      old?.then((d) => d?.destroy?.()).catch(() => {});
    }
  }
  return docs.get(url)!;
}

// Portfolio Studio files are drawn by the server with macOS (colour-managed, like Acrobat): PDF.js showed
// CMYK pages more saturated. PDF.js stays as the fallback and for other files.
export function serverPage(url: string, page: number, width: number, exact = false) {
  const m = /^\/api\/pf\/files\/(\d+)\/file(?:\?(.*))?$/.exec(url);
  if (!m) return null;
  const q = new URLSearchParams(m[2] || "");
  const out = new URLSearchParams({ page: String(page), w: String(Math.round(exact ? width : width * (window.devicePixelRatio > 1 ? 2 : 1))) });
  if (q.get("approved")) out.set("approved", q.get("approved")!);
  if (q.get("c")) out.set("c", q.get("c")!);
  return `/api/pf/files/${m[1]}/page.png?${out}`;
}

function loadImage(src: string) {
  return new Promise<HTMLImageElement>((ok, bad) => { const i = new Image(); i.onload = () => ok(i); i.onerror = bad; i.src = src; });
}

export function pageThumb(url: string, page: number, width: number, rotate = 0, split?: "left" | "right"): Promise<string | null> {
  const key = `${url}#${page}@${width}r${rotate}${split || ""}`;
  if (!thumbs.has(key)) {
    const job = chain.then(async () => {
      const srv = rotate ? null : serverPage(url, page, split ? width * 2 : width);
      if (srv) {
        try {
          if (!split) { await loadImage(srv); return srv; }
          const img = await loadImage(srv);
          const half = document.createElement("canvas");
          half.width = Math.ceil(img.naturalWidth / 2);
          half.height = img.naturalHeight;
          half.getContext("2d")!.drawImage(img, split === "left" ? 0 : -half.width, 0);
          return half.toDataURL("image/jpeg", 0.85);
        } catch { /* fall back to PDF.js */ }
      }
      try {
        const pdf = await openDoc(url);
        if (!pdf) return null;
        const pg = await pdf.getPage(page + 1);
        const base = pg.getViewport({ scale: 1, rotation: (pg.rotate + rotate) % 360 });
        const full = split ? width * 2 : width;
        const vp = pg.getViewport({ scale: full / base.width, rotation: (pg.rotate + rotate) % 360 });
        const canvas = document.createElement("canvas");
        canvas.width = Math.ceil(vp.width);
        canvas.height = Math.ceil(vp.height);
        await pg.render({ canvasContext: canvas.getContext("2d")!, viewport: vp }).promise;
        if (split) {
          const half = document.createElement("canvas");
          half.width = Math.ceil(vp.width / 2);
          half.height = canvas.height;
          half.getContext("2d")!.drawImage(canvas, split === "left" ? 0 : -half.width, 0);
          return half.toDataURL("image/jpeg", 0.8);
        }
        return canvas.toDataURL("image/jpeg", 0.8);
      } catch {
        return null;
      }
    });
    chain = job.catch(() => {});
    thumbs.set(key, job);
  }
  return thumbs.get(key)!;
}

export function PageImg({ url, page, width, rotate = 0, split, className = "" }: {
  url: string; page: number; width: number; rotate?: number; split?: "left" | "right"; className?: string;
}) {
  const [src, setSrc] = useState<string | null | undefined>(undefined);
  useEffect(() => {
    let live = true;
    setSrc(undefined);
    pageThumb(url, page, width, rotate, split).then((s) => { if (live) setSrc(s); });
    return () => { live = false; };
  }, [url, page, width, rotate, split]);
  if (src === undefined) return <div className={"bg-wash animate-pulse " + className} style={{ aspectRatio: "1.414" }} />;
  if (src === null) return <div className={"bg-wash flex items-center justify-center text-muted text-[11px] " + className} style={{ aspectRatio: "1.414" }}>No preview</div>;
  return <img src={src} alt={`Page ${page + 1}`} className={"block w-full " + className} />;
}

export function Thumb({ p, width = 320 }: { p: PfProject; width?: number }) {
  const t = p.thumb;
  if (!t) return <div className="bg-wash flex items-center justify-center text-muted text-[11px]" style={{ aspectRatio: "1.414" }}>No file</div>;
  if (t.ext === "pdf") return <PageImg url={fileUrl(t.file_id, t.version_id, t.sha)} page={t.page} width={width} />;
  if (["png", "jpg", "jpeg", "svg"].includes(t.ext)) return <img src={fileUrl(t.file_id)} alt="" className="block w-full object-cover" style={{ aspectRatio: "1.414" }} />;
  return <div className="bg-wash flex items-center justify-center text-muted text-[11px]" style={{ aspectRatio: "1.414" }}>.{t.ext}</div>;
}

export function Swatch({ context }: { context: string }) {
  return <span className="inline-block w-2.5 h-2.5 shrink-0" style={{ background: ctxColor(context) }} title={context} />;
}

export function Marker({ p }: { p: PfProject }) {
  const c = ctxColor(p.context);
  if (p.contribution === "IND") return <span className="inline-block w-2.5 h-2.5 rounded-full shrink-0" style={{ background: c }} title="Individual" />;
  if (p.contribution === "TEAM") return <span className="inline-block w-2.5 h-2.5 shrink-0" style={{ background: c }} title={p.leadership || "Team"} />;
  return <span className="inline-block w-2.5 h-2.5 rotate-45 border shrink-0" style={{ borderColor: c }} title="Contribution not recorded" />;
}

export const STATE_LABEL: Record<string, string> = {
  ok: "Approved", changed: "File changed: review", missing: "File missing", kept: "Previous content kept",
};
