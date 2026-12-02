// Thin client for the local Python server. Every call goes to /api on the same origin.

export class ApiError extends Error {
  status: number;
  /** The whole answer of the server, when it sent more than a message (for example what a deletion would remove). */
  data: any = null;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** What the interface knows about the connection to the local server and about saves that failed. */
export const net = {
  /** The last request got no answer at all. */
  down: false,
  /** The page is being hidden or closed: requests may outlive it (set by autosave.tsx). */
  unloading: false,
  /** The last change (not a read) that the server could not take: no answer, or an internal error. */
  lastFailure: null as null | { at: string; message: string },
  /** Counts every change the server did not take, for whatever reason. A field compares it before and after its save. */
  failures: 0,
  /** Saves that an editor with its own status label is waiting for. Their failures are shown there, not twice. */
  tracked: 0,
  subs: new Set<() => void>(),
  notices: new Set<(text: string) => void>(),
  on(fn: () => void): () => void { net.subs.add(fn); return () => { net.subs.delete(fn); }; },
  /** Called with a sentence whenever the server removed a verification because the checked content changed. */
  onNotice(fn: (text: string) => void): () => void { net.notices.add(fn); return () => { net.notices.delete(fn); }; },
  emit() { net.subs.forEach((f) => f()); },
};

/** POST requests that only make a preview or a suggestion: they change nothing, so their failure is shown where they
 * were asked for (the preview panel), not as a change that could not be saved. */
const READ_ONLY_POST = /^\/cv\/(docs\/\d+\/(render|fit)|preview)$/;
function failed(method: string, message: string, path = "") {
  if (READ_ONLY_POST.test(path)) return;
  if (method !== "GET" && net.tracked === 0) net.lastFailure = { at: new Date().toISOString().slice(0, 11) + new Date().toTimeString().slice(0, 8), message };
}

/** The session cookie is set whenever the page itself is served. If it got lost (cookies cleared, the page left
 * open over a restart), fetching the page once more brings it back, and the request can be repeated. */
let renewing: Promise<unknown> | null = null;
function renewSession(): Promise<unknown> {
  if (!renewing) renewing = fetch("/index.html", { credentials: "same-origin", cache: "no-store" }).catch(() => undefined).finally(() => { window.setTimeout(() => { renewing = null; }, 2000); });
  return renewing;
}

async function call<T>(method: string, path: string, body?: unknown, again = false): Promise<T> {
  let res: Response;
  const raw = body !== undefined ? JSON.stringify(body) : undefined;
  try {
    res = await fetch("/api" + path, {
      method,
      credentials: "same-origin",
      headers: raw !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: raw,
      // A save that starts while the page closes is allowed to finish. Browsers refuse this for large bodies,
      // so long texts go the normal way (their copy in the browser covers the gap, see autosave.tsx).
      keepalive: net.unloading && method !== "GET" && (raw ? raw.length : 0) < 60000 ? true : undefined,
    });
  } catch {
    const msg = "Research Workspace is not running. Start it again with the launcher.";
    if (method !== "GET" && !READ_ONLY_POST.test(path)) net.failures += 1;
    failed(method, msg, path);
    if (!net.down || method !== "GET") { net.down = true; net.emit(); }
    throw new ApiError(0, msg);
  }
  if (net.down) { net.down = false; net.emit(); }
  const text = await res.text();
  let data: any = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (res.status === 403 && !again && data && typeof data.error === "string" && data.error.startsWith("Missing session")) {
    await renewSession();
    return call<T>(method, path, body, true);
  }
  if (!res.ok) {
    const msg = (data && data.error) || `Request failed (${res.status})`;
    if (method !== "GET" && !READ_ONLY_POST.test(path)) net.failures += 1;
    if (res.status >= 500) { failed(method, msg, path); net.emit(); }
    const err = new ApiError(res.status, msg);
    err.data = data;
    throw err;
  }
  if (data && typeof data === "object" && typeof data.verification_reset === "string") net.notices.forEach((f) => f(data.verification_reset));
  return data as T;
}

export function qs(params: Record<string, unknown>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "" || v === false) continue;
    p.set(k, v === true ? "1" : String(v));
  }
  const s = p.toString();
  return s ? "?" + s : "";
}

export const api = {
  get: <T = any>(path: string, params?: Record<string, unknown>) => call<T>("GET", path + (params ? qs(params) : "")),
  post: <T = any>(path: string, body: unknown = {}) => call<T>("POST", path, body),
  patch: <T = any>(path: string, body: unknown) => call<T>("PATCH", path, body),
  put: <T = any>(path: string, body: unknown) => call<T>("PUT", path, body),
  del: <T = any>(path: string) => call<T>("DELETE", path),
};

// ---------- types (mirror Application/server/dr/api.py)

export type Provenance = "filename" | "file" | "detected" | "manual" | "crossref" | "import" | "ai" | "zotero";

export interface Settings {
  theme: "light" | "dark";
  ui: Record<string, any>;
  watch_interval: number;
  backup_interval_hours: number;
  backup_keep: number;
  local_only: boolean;
  ai_mode: string;
  font_scale: number;
}

export interface Folder {
  id: number; path: string; label: string; excludes: string; available: number; added_at: string;
  last_scan_at: string | null; n_docs: number; n_missing: number; n_errors: number; n_unsupported: number;
}

export interface ProjectRef { id: number; name: string; subtitle: string; status: string }
export interface Tag { id: number; name: string; n: number }
export interface Collection { id: number; name: string; n: number }

export interface Bootstrap {
  version: string; settings: Settings; projects: ProjectRef[]; folders: Folder[]; tags: Tag[];
  collections: Collection[]; doc_types: string[]; note_kinds: string[]; platform: string;
}

export interface Doc {
  id: number; folder_id: number | null; rel_path: string; filename: string; ext: string; size: number | null;
  mtime: number | null; status: "present" | "missing" | "nofile"; excluded: number; index_state: string;
  index_error: string | null; page_count: number | null; doc_type: string; title: string | null;
  authors: string | null; year: string | null; journal: string | null; publisher: string | null; doi: string | null;
  reading_status: string; favorite: number; last_page: number; last_opened_at: string | null; added_at: string;
  meta_source: Record<string, Provenance>; sha256: string | null;
  tags: string[]; projects: number[]; n_annotations?: number; is_duplicate?: number;
}

export interface DocFull extends Doc {
  isbn: string | null; abstract: string | null; keywords: string | null; source_url: string | null;
  updated_at: string; abs_path: string | null; folder_label: string | null; folder_available: boolean;
  file_available: boolean; collections: number[];
  duplicates: { id: number; filename: string; rel_path: string; folder_label: string | null }[];
  page_labels: Record<string, string>;
}

export type AnnKind = "highlight" | "quote" | "note" | "bookmark" | "region";
export interface Annotation {
  id: number; doc_id: number; kind: AnnKind; page_index: number; printed_page: string | null;
  printed_verified: number; color: string | null; text: string; comment: string; rects: number[][];
  image: string | null; created_at: string; updated_at: string;
  doc_title: string | null; doc_authors: string | null; doc_year: string | null; doc_status: string; doc_ext: string;
  check?: QuoteCheck;
}

export interface NoteRow {
  id: number; title: string; excerpt: string; kind: string; verified: number; inbox: number; pinned: number;
  doc_id: number | null; page_index: number | null; created_at: string; updated_at: string; tags: string[];
}
export interface Note extends Omit<NoteRow, "excerpt"> {
  body: string; doc_title: string | null; doc_ext?: string | null; projects: number[];
  versions: { id: number; saved_at: string; chars: number }[]; n_versions?: number;
  backlinks: { id: number; title: string }[];
}

export interface Task {
  id: number; title: string; detail: string; project_id: number | null; doc_id: number | null; kind: string;
  priority: number; due: string | null; done: number; done_at: string | null; created_at: string;
  project_name?: string | null; doc_title?: string | null;
  depends_on?: { id: number; title: string; done: number }[]; blocked?: number;
}
export interface CalendarData {
  tasks: Task[]; undated_open: number;
  deadlines: { id: number; title: string; kind: string; status: string; deadline: string; venue: string }[];
}

export interface Section { title: string; body: string }
export interface ProjectRow extends ProjectRef { updated_at: string; n_docs: number; n_notes: number; n_tasks: number }
export interface Project {
  id: number; name: string; subtitle: string; status: string; sections: Section[]; documents: Doc[];
  notes: { id: number; title: string; kind: string; verified: number; updated_at: string; excerpt: string }[];
  tasks: Task[]; quotes: number; updated_at: string;
}

export interface IndexStatus {
  running: boolean; phase: string; folder: string | null; total: number; done: number; current: string;
  last_finished: string | null; last_summary: any;
}

export interface SearchResults {
  documents: { id: number; title: string | null; authors: string | null; year: string | null; doc_type: string }[];
  pages: { doc_id: number; page_index: number; label: string | null; title: string | null; authors: string | null; year: string | null; snippet: string; ext?: string | null }[];
  notes: { id: number; title: string; kind: string; snippet: string }[];
  annotations: { id: number; doc_id: number; page_index: number; kind: string; title: string | null; snippet: string }[];
  precedents?: { id: number; name: string; architect: string; location: string; year: string }[];
}

// ---------- small shared helpers

export const TYPE_LABEL: Record<string, string> = {
  book: "Book", chapter: "Book chapter", journal: "Journal paper", conference: "Conference paper",
  dissertation: "Dissertation", report: "Report", drawing: "Architectural drawing", image: "Image",
  interview: "Interview", note: "Personal note", website: "Website", publication: "Publication",
  unclassified: "Unclassified",
};
export const READING_LABEL: Record<string, string> = {
  unread: "To read", reading: "Reading", completed: "Completed", revisit: "Revisit later",
};
export const KIND_LABEL: Record<string, string> = {
  idea: "Personal idea", reading: "Reading note", quotation: "Direct quotation", observation: "Observation",
  ai: "AI-generated", finding: "Verified finding",
};
export const PROVENANCE_LABEL: Record<string, string> = {
  filename: "Guessed from the file name. Not verified.",
  file: "Read from the file's own metadata.",
  detected: "Detected in the document text. Not verified.",
  manual: "Entered by you.",
  crossref: "From Crossref.",
  import: "From an imported reference file.",
  zotero: "From your Zotero library.",
  ai: "Suggested by an AI model and approved by you. Not verified against the source.",
};

export function docTitle(d: { title?: string | null; filename?: string | null }): string {
  return (d.title && d.title.trim()) || d.filename || "Untitled";
}
export function cite(d: { authors?: string | null; year?: string | null }): string {
  const a = (d.authors || "").split(";").map((s) => s.trim()).filter(Boolean);
  const fam = a.map((x) => (x.includes(",") ? x.split(",")[0].trim() : x.split(" ").slice(-1)[0]));
  const who = fam.length === 0 ? "" : fam.length === 1 ? fam[0] : fam.length === 2 ? `${fam[0]} and ${fam[1]}` : `${fam[0]} et al.`;
  if (!who && !d.year) return "";
  return `${who || "Unknown author"} ${d.year ? `(${d.year})` : "(n.d.)"}`;
}
export function fmtDate(s?: string | null): string {
  if (!s) return "";
  const d = new Date(s.length <= 10 ? s + "T00:00:00" : s);
  if (isNaN(d.getTime())) return s;
  return d.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" });
}
export function fmtDateTime(s?: string | null): string {
  if (!s) return "";
  const d = new Date(s);
  if (isNaN(d.getTime())) return s;
  return d.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" }) + " " +
    d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}
export function fmtBytes(n?: number | null): string {
  if (n == null) return "";
  if (n < 1024) return n + " B";
  if (n < 1024 * 1024) return (n / 1024).toFixed(0) + " KB";
  if (n < 1024 ** 3) return (n / 1024 / 1024).toFixed(1) + " MB";
  return (n / 1024 ** 3).toFixed(2) + " GB";
}
export const IMAGE_EXT = ["png", "jpg", "jpeg", "gif", "webp", "bmp", "svg"];
export const TEXT_VIEW_EXT = ["docx", "epub", "txt", "md", "markdown"];

/** Where an annotation sits, in words that fit the file type. Only PDFs have "PDF pages". */
export function pagePlace(a: { page_index: number; doc_ext?: string | null }, long = false): string {
  const ext = (a.doc_ext || "").toLowerCase();
  if (ext === "pdf") return `${long ? "PDF page" : "PDF p."} ${a.page_index + 1}`;
  if ([...IMAGE_EXT, "tif", "tiff", "heic"].includes(ext)) return "image";
  if (!ext) return `position ${a.page_index + 1} in the file`;      // the file type is not known: do not call it a PDF page
  return `section ${a.page_index + 1}`;
}

/** What the server found when it compared saved wording with the text read from the file. */
export interface QuoteCheck { state: "none" | "no_text" | "found" | "other_page" | "not_found"; page_index?: number }
export function checkWords(c: QuoteCheck | undefined, ext?: string | null): string {
  if (!c) return "";
  if (c.state === "other_page") return `This wording is not on this ${ext === "pdf" ? "page" : "section"} in the text read from the file. It stands at ${pagePlace({ page_index: c.page_index || 0, doc_ext: ext }, true)}.`;
  if (c.state === "not_found") return "This wording was not found in the text read from the file. Check it against the original.";
  return "";
}

// ---------- architectural precedents (mirror Application/server/dr/precedents.py)

export type FieldKind = "text" | "longtext" | "number" | "choice" | "yesno" | "rating";
export type AnswerStatus = "unverified" | "analysis" | "verified" | "unknown";
export interface PField { id: number; label: string; kind: FieldKind; options: string[]; help: string; grp?: string; n_answers?: number; n_templates?: number }
/** Period, kind of place and what is known about the coordinates. All typed by the user; nothing is looked up. */
export interface PPlace {
  year_start: number | null; year_end: number | null; ongoing: number; date_note: string;
  location_type: string; coord_precision: string; coord_source: string; coord_verified: number;
}
export const LOCATION_TYPE_LABEL: Record<string, string> = {
  "": "Not stated", building: "One building, exact position", site: "A site or campus", city: "A town or city", region: "A region or country",
  several: "Several places", mobile: "Movable, no fixed place", off_earth: "Not on Earth (orbit, Moon, Mars)", unbuilt: "Not built, proposed place",
};
export const COORD_PRECISION_LABEL: Record<string, string> = {
  "": "Not stated", exact: "The building itself", approximate: "Approximate, near the site", city: "Centre of the town or city", region: "Centre of the region",
};
export const NO_MAP_TYPES = ["mobile", "off_earth"];
/** "1998 to 2003", "1991, ongoing", or "" when no period was entered. */
export function periodText(p: { year_start: number | null; year_end: number | null; ongoing: number }): string {
  const a = p.year_start, z = p.year_end;
  if (a == null && z == null) return p.ongoing ? "ongoing" : "";
  if (a != null && z != null) return (a === z ? String(a) : `${a} to ${z}`) + (p.ongoing ? ", ongoing" : "");
  if (a != null) return p.ongoing ? `${a}, ongoing` : `from ${a}`;
  return `until ${z}` + (p.ongoing ? ", ongoing" : "");
}
export interface PEvidence { id: number; doc_id: number | null; annotation_id: number | null; page_index: number | null; who: string; title: string; where: string; quote: string; note: string; printed_verified: boolean | null }
export interface PTemplate { id: number; name: string; description: string; fields: PField[]; n_precedents: number; n_collections: number }
export interface PAnswer { value: string; status: AnswerStatus }
export interface PImage {
  id: number; precedent_id: number; kind: string; caption: string; credit: string; doc_id: number | null; annotation_id: number | null;
  src: string; origin: "upload" | "library" | "capture"; doc_title: string | null; doc_authors: string | null; doc_year: string | null;
  doc_status: string | null; doc_filename: string | null; doc_ext?: string | null; page_index: number | null; printed_page: string | null; printed_verified: number | null;
  ann_doc_id: number | null;
}
export interface PSource {
  id: number; precedent_id: number; field_id: number | null; doc_id: number | null; annotation_id: number | null; pages: string; note: string;
  doc_title: string | null; doc_authors: string | null; doc_year: string | null; doc_status: string | null; doc_ext: string | null;
  ann_kind: string | null; quote: string | null; page_index: number | null; printed_page: string | null; printed_verified: number | null;
  field_label: string | null;
}
export interface PrecedentRow extends PPlace {
  id: number; name: string; architect: string; location: string; year: string; typology: string; climate: string; updated_at: string;
  cover: string | null; n_images: number; n_answers: number; n_sources: number; projects: number[];
  lat: number | null; lng: number | null;
}
export interface Precedent extends PPlace {
  id: number; name: string; architect: string; location: string; year: string; typology: string; climate: string; context: string;
  description: string; lat: number | null; lng: number | null; template_id: number | null; cover_image_id: number | null; cover: string | null; images: PImage[]; sources: PSource[];
  projects: number[]; collections: { id: number; name: string; template_id: number | null }[]; answers: Record<string, PAnswer>;
  field_groups: { template_id: number | null; name: string; fields: PField[]; via: "own" | "collection" | "other" }[]; updated_at: string;
}
export interface PMatrix {
  fields: PField[];
  precedents: ({ id: number; name: string; architect: string; location: string; year: string; typology: string; climate: string; context: string; description: string; cover: string | null; lat: number | null; lng: number | null } & PPlace)[];
  answers: Record<string, PAnswer>; evidence: Record<string, number>; evidence_items?: Record<string, PEvidence[]>;
}
export interface PCollectionRow { id: number; name: string; description: string; project_id: number | null; template_id: number | null; template_name: string | null; project_name: string | null; n_precedents: number; n_questions: number; updated_at: string }
export interface PCollection extends Omit<PCollectionRow, "n_precedents" | "n_questions"> { matrix: PMatrix; progress: { answered: number; total: number } }

export const IMAGE_KIND_LABEL: Record<string, string> = {
  photo: "Photograph", plan: "Plan", section: "Section", elevation: "Elevation", axonometric: "Axonometric", diagram: "Diagram", sketch: "Sketch", detail: "Technical detail",
};
export const FIELD_KIND_LABEL: Record<FieldKind, string> = {
  longtext: "Long text", text: "Short text", number: "Number", choice: "Choice from a list", yesno: "Yes or no", rating: "Rating 1 to 5",
};
export const STATUS_LABEL: Record<AnswerStatus, string> = { unverified: "Unverified", analysis: "Interpreted (my analysis)", verified: "Verified against sources", unknown: "Not known, no source found" };
export const PRECEDENT_INFO: [string, string][] = [
  ["architect", "Architect or designer"], ["location", "Location"], ["year", "Completion year"], ["typology", "Building typology"],
  ["climate", "Climate"], ["context", "Environmental context"],
];

// ---------- literature review matrices (mirror Application/server/dr/literature.py)

export type CellOrigin = "mine" | "source" | "ai";
export interface LrColumn { id: number; matrix_id: number; label: string; kind: "text" | "themes"; help: string; sort: number }
export interface LrRow { id: number; doc_id: number; title: string | null; authors: string | null; year: string | null; filename: string; doc_type: string; status: string; ext: string; n_quotes: number }
export interface LrCell { value: string; origin: CellOrigin; verified: number }
export interface LrQuote { id: number; text: string; kind: string; page_index: number; printed_page: string | null; printed_verified: number; doc_id: number; doc_ext?: string | null }
export interface LrMatrixRow { id: number; name: string; description: string; project_id: number | null; project_name: string | null; updated_at: string; n_rows: number; n_columns: number; n_cells: number }
export interface LrMatrix {
  id: number; name: string; description: string; project_id: number | null; project_name: string | null; synthesis: string; updated_at: string;
  columns: LrColumn[]; rows: LrRow[]; cells: Record<string, LrCell>; quotes: Record<string, LrQuote[]>; themes: string[]; added?: number;
}
export const ORIGIN_LABEL: Record<CellOrigin, string> = { mine: "My reading", source: "Wording from the source", ai: "AI-generated" };

// ---------- reading lists (mirror Application/server/dr/reading.py)

export type ReadStatus = "to_read" | "reading" | "completed" | "revisit";
export interface ReadingItem {
  id: number; list_id: number; doc_id: number | null; title: string; author: string; chapter: string; pages: string; pages_verified: number;
  reason: string; priority: number; status: ReadStatus; est_minutes: number | null; notes: string; shown_title: string | null; shown_author: string | null;
  doc_status: string | null; doc_ext: string | null; doc_year: string | null;
}
export interface ReadingListRow { id: number; name: string; description: string; project_id: number | null; project_name: string | null; updated_at: string; n_items: number; n_done: number; minutes_left: number }
export interface ReadingList extends Omit<ReadingListRow, "n_items" | "n_done" | "minutes_left"> { items: ReadingItem[] }
export const READ_STATUS_LABEL: Record<ReadStatus, string> = { to_read: "To read", reading: "Currently reading", completed: "Completed", revisit: "Revisit later" };
export function fmtMinutes(n?: number | null): string {
  if (!n) return "";
  return n >= 60 ? `${Math.floor(n / 60)} h ${String(n % 60).padStart(2, "0")} min` : `${n} min`;
}

// ---------- knowledge graph (mirror Application/server/dr/graph.py)

export type EdgeOrigin = "manual" | "citation" | "detected" | "ai";
export interface CitationCandidate {
  source: { id: number; title: string; cite: string }; target: { id: number; title: string; cite: string };
  matches: { by: "title" | "doi"; page_index: number; place: string; snippet: string; pages: number; doi_source: string }[];
}
export interface CitationScan { candidates: CitationCandidate[]; already_in_graph: number; dismissed: number; method: string }
export interface KgNode { id: number; kind: string; label: string; description: string; ref_id: number | null; x: number | null; y: number | null; sub: string; href: string | null; missing: boolean; year: string; authors: string; projects: number[] }
export interface KgEdge { id: number; source_id: number; target_id: number; relation: string; origin: EdgeOrigin; approved: number; note: string; annotation_id: number | null; quote: string | null; quote_page: number | null; quote_doc: number | null; quote_ext?: string | null; quote_place?: string }
export interface KgGraph { nodes: KgNode[]; edges: KgEdge[]; relations: Record<string, string>; kinds: Record<string, string> }
export const EDGE_ORIGIN_LABEL: Record<EdgeOrigin, string> = { manual: "My connection", citation: "Verified citation", detected: "Detected in text, not verified", ai: "AI suggestion" };

// ---------- interviews (mirror Application/server/dr/interviews.py)

export type Consent = "none" | "requested" | "given" | "withdrawn";
export interface Participant { id: number; code: string; name: string; background: string; private_notes: string; consent: Consent; consent_date: string | null; consent_note: string; n_interviews?: number }
export interface IvCode { id: number; name: string; description: string; color: string; memo: string; n_segments?: number; n_interviews?: number }
export interface IvSegment { id: number; interview_id: number; code_id: number | null; start: number | null; end: number | null; text: string; note: string; is_quote: number; code_name: string | null; code_color: string | null }
export interface InterviewRow { id: number; title: string; date: string | null; setting: string; project_id: number | null; participant_id: number | null; participant_code: string | null; participant_name: string; consent: Consent | null; project_name: string | null; n_segments: number; chars: number; updated_at: string }
export interface Interview extends Omit<InterviewRow, "n_segments" | "chars"> { transcript: string; findings: string; doc_id: number | null; doc_title: string | null; doc_filename: string | null; background: string | null; segments: IvSegment[]; media: IvMedia[] }
export interface IvMedia { id: number; interview_id: number; doc_id: number; note: string; filename: string; ext: string; status: string; size: number | null; kind: "audio" | "video"; label: string; src: string; mime: string }
export interface IvMediaCandidate { id: number; filename: string; rel_path: string; ext: string; size: number | null; folder_label: string | null; kind: "audio" | "video" }
export interface IvGroup { code: IvCode & { id: number | null }; segments: { id: number; text: string; note: string; is_quote: number; interview_id: number; interview_title: string; interview_date: string | null; participant_code: string | null; background: string | null; consent: Consent | null }[]; participants: string[] }
export const CONSENT_LABEL: Record<Consent, string> = { none: "No consent recorded", requested: "Consent requested", given: "Consent given", withdrawn: "Consent withdrawn" };

// ---------- publications (mirror Application/server/dr/publications.py)

export interface PublicationRow { id: number; title: string; kind: string; status: string; coauthors: string; venue: string; deadline: string | null; submitted_on: string | null; published_on: string | null; doi: string; updated_at: string; projects: number[]; n_sources: number }
export interface Publication extends Omit<PublicationRow, "n_sources"> { url: string; abstract: string; notes: string; documents: Record<"source" | "draft" | "presentation", Doc[]> }
export const PUB_KIND: Record<string, string> = { paper: "Paper", conference: "Conference presentation", proposal: "Research proposal", poster: "Academic poster", thesis_chapter: "Thesis chapter", other: "Other output" };
export const PUB_STATUS: Record<string, string> = { draft: "Draft", submitted: "Submitted", under_review: "Under review", revision: "Revision requested", accepted: "Accepted", published: "Published", rejected: "Rejected", withdrawn: "Withdrawn" };

// ---------- optional AI (mirror Application/server/dr/ai.py)

export interface AiSettings { enabled: boolean; provider: "ollama" | "browser" | "codex" | "openai" | "anthropic"; chat_model: string; embed_model: string; openai_model: string; anthropic_model: string; codex_model?: string; top_k: number }
export interface AiCandidate { model: string; gb: number; role: "chat" | "embed"; min_ram: number; note: string; fits: boolean; comfortable: boolean; installed: boolean; first_choice?: boolean }
export interface AiStatus {
  settings: AiSettings; local_only: boolean; facts_date: string; pending_suggestions: number;
  hardware: { chip: string; apple_silicon: boolean; cores: number; memory_gb: number | null; disk_free_gb: number; macos: string };
  ollama: { reachable: boolean; version: string; installed?: boolean; models: { name: string; gb: number }[]; loaded: { name: string; gb: number }[] };
  candidates: AiCandidate[]; keys: { openai: boolean; anthropic: boolean };
  codex?: { found: boolean; path: string; version: string; signed_in: boolean; default_model: string; error?: string };
  index: { documents_with_text: number; documents_indexed: number; chunks: number; other_models: number; job: { running: boolean; done: number; total: number; current: string; error: string; chunks: number; seconds: number } };
  pull: { running: boolean; model: string; error: string; done: string };
  usage: { calls: number; input_tokens: number; output_tokens: number; cost_usd: number; ms: number };
}
export interface AiSource { n: number; doc_id: number; page_index: number; page: number; printed_label: string; place: string; title: string; cite: string; text: string; found_by: string; similarity: number | null }
export interface AiChecks { cited: number[]; invalid_tags: number[]; quotes: { text: string; tags: number[]; found_in: number | null; ok: boolean }[]; unverified_quotes: number; sentences: number; sentences_without_source: number; no_sources: boolean }
export interface AiMessage { id: number; chat_id: number; role: "user" | "assistant"; content: string; sources: AiSource[]; checks: AiChecks; provider: string; model: string; created_at: string }
export interface AiChatRow { id: number; title: string; project_id: number | null; project_name: string | null; updated_at: string; n_messages: number }
export interface AiChat extends Omit<AiChatRow, "n_messages"> { messages: AiMessage[]; warning?: string }
export interface AiSuggestion { id: number; kind: "doc_type" | "keywords" | "summary"; doc_id: number; payload: any; provider: string; model: string; status: string; created_at: string; doc_title: string | null; doc_filename: string | null; doc_type: string | null; doc_keywords: string | null; note_id?: number }
