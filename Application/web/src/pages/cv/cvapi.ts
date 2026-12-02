// CV & Resume Builder: types and small helpers shared by the pages in this folder (server: dr/cv.py, dr/cvexport.py).
export type Verify = "unverified" | "consistent" | "conflict" | "verified";

export interface Atlas {
  id: number; atlas_id: string; name: string; start_year: number | null; end_year: number | null; ongoing: number;
  context: string; context2: string; contribution: string; leadership: string; work_type: string; typology: string; organization: string;
  description: string; featured: string; years?: string;
}

export interface Entry {
  id: number; key: string | null; section: string; title: string; org: string; location: string; start: string; end: string;
  ongoing: number; date_text: string; description: string; bullets: string[]; url: string; atlas_id: string;
  extra: Record<string, any>; team: string; verify: Verify; verify_note: string; verified_at: string | null;
  visibility: "show" | "hide"; relevance: string[]; sources: string[]; sort: number; created_at: string; updated_at: string;
  archived_at: string | null; atlas: Atlas | null; verification_reset?: boolean;
}

export interface Profile {
  name: string; preferred_name: string; headline: string; location: string; phone: string; email: string;
  links: { label: string; url: string; show: boolean }[]; sources: string[]; verify: Verify; updated_at: string | null; verification_reset?: boolean;
}

export interface CvStatus {
  entries: number; profile: boolean; audit_file: string | null; imported: boolean; open_questions: number; docs: number; atlas: boolean;
  sections: [string, string][]; tags: string[]; targets: Record<string, string>; kinds: Record<string, string>; templates: Record<string, string>;
  fonts: string[]; verify_counts: Record<string, number>;
}

export interface DocEntry { id: number; include: boolean; override: Record<string, any>; break_before: boolean }
export interface DocSection { key: string; heading: string; visible: boolean; break_before: boolean; entries: DocEntry[] }
export interface DocSettings {
  template: string; page: "letter" | "a4"; max_pages: number | null; font_body: string; font_head: string; font_mono: string;
  size_body: number; size_small: number; size_head: number; size_name: number; leading: number;
  margins: { top: number; right: number; bottom: number; left: number }; section_gap: number; entry_gap: number;
  date_style: "month" | "year"; date_position: "left" | "right"; order: "reverse" | "manual"; name_style: "name" | "name_preferred";
  headline: string; show_links: boolean; contact_line: boolean; header: { later_pages: boolean; text: string };
  footer: { page_numbers: boolean; text: string }; headings: Record<string, string>; side_sections: string[];
  bold_name_in_citations: boolean; accent: string; [k: string]: any;
}
export interface CvDoc {
  id: number; name: string; kind: string; target_kind: string; target: string; target_text: string; template: string;
  settings: DocSettings; content: { sections: DocSection[] }; status: "draft" | "final" | "archived"; finalized_at: string | null;
  created_at: string; updated_at: string; needs_update: { id: number; title: string; what: string }[];
  revisions: { id: number; ts: string; name: string; auto: number }[];
}
export interface DocRow {
  id: number; name: string; kind: string; target_kind: string; target: string; template: string; status: string; finalized_at: string | null;
  created_at: string; updated_at: string; n_entries: number; page: string; max_pages: number | null; needs_update: { id: number; title: string; what: string }[];
  last_export: { created_at: string; pages: number; kind: string } | null; n_revisions: number;
}
export interface Report {
  pages: number; max_pages: number | null; over_limit: boolean; overflow_mm: number; too_tall: number[];
  blocks: { id: number; page: number; h_mm: number; cont: boolean; sec: string }[]; fill: { page: number; flow: string; used_mm: number; height_mm: number }[];
  error?: string; estimated?: boolean;
}
export interface Check { check: string; ok: boolean; detail: string }
export interface ExportRow {
  id: number; doc_id: number; doc_name: string; kind: string; label: string; path: string; size: number; pages: number | null;
  checks: { ok?: boolean; checks?: Check[]; [k: string]: any }; created_at: string; exists: boolean;
}

export const VERIFY_LABEL: Record<Verify, string> = {
  unverified: "Not verified", consistent: "Sources agree", conflict: "Sources disagree", verified: "Verified by you",
};
export const VERIFY_TIP: Record<Verify, string> = {
  unverified: "Found in one source only, or wording offered by the audit. Check it.",
  consistent: "Every source that mentions it says the same. Still not checked by you.",
  conflict: "Your files disagree. See the question in Master Profile.",
  verified: "You checked it. The tick goes away when the text changes.",
};
export const TAG_LABEL: Record<string, string> = {
  academic: "Academic", professional: "Professional", research: "Research", teaching: "Teaching", phd: "PhD", firm: "Firm",
  designer: "Designer", ra: "RA", ta: "TA", internship: "Internship", fellowship: "Fellowship", design_research: "Design research",
  space: "Space", resilience: "Resilience", urban: "Urban", bim: "BIM", fabrication: "Fabrication", community: "Community",
  leadership: "Leadership", entrepreneurship: "Entrepreneurship", media: "Media", design: "Design",
};

export const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export function dateRange(e: { start: string; end: string; ongoing: number | boolean; date_text: string }): string {
  if (e.date_text) return e.date_text;
  const one = (v: string) => !v ? "" : v.length === 7 ? `${MONTHS[+v.slice(5, 7) - 1]} ${v.slice(0, 4)}` : v.slice(0, 4);
  const s = one(e.start), t = one(e.end);
  if (e.ongoing) return s ? `${s} – present` : "present";
  if (s && t && s !== t) return `${s} – ${t}`;
  return s || t;
}
export function entryTitle(e: Entry): string {
  return e.title || e.atlas?.name || (e.atlas_id ? `Atlas ${e.atlas_id}` : "(untitled)");
}

/** Which master sections each page of the CV section shows. */
export const PAGE_SECTIONS: Record<string, string[]> = {
  experience: ["professional", "teaching", "research", "entrepreneurship", "leadership"],
  education: ["education", "awards", "competitions", "certifications"],
  research: ["publications", "presentations", "exhibitions"],
  skills: ["skills", "languages"],
  profile: ["summary", "references"],
};
