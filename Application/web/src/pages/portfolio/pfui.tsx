// Portfolio Studio design system: page head, view switch, statuses, empty states, sections.
// Editorial and quiet: serif titles, mono labels, thin rules, square corners, one primary action per page.
import type { ReactNode } from "react";
import { Menu, type MenuItem } from "../../ui";
import type { PfProject } from "./pf";

/** Title, one line of facts, the page's own actions: at most one primary, the rest in "More". */
export function PfHead({ title, sub, actions, primary, more, children }: {
  title: ReactNode; sub?: ReactNode; actions?: ReactNode; primary?: ReactNode; more?: MenuItem[]; children?: ReactNode;
}) {
  return (
    <header className="pf-head">
      <div className="min-w-0">
        <h1 className="pf-title truncate">{title}</h1>
        {sub && <div className="pf-sub">{sub}</div>}
      </div>
      <div className="flex items-center gap-3 shrink-0 flex-wrap">
        {children}
        {actions}
        {more && more.length > 0 && <Menu button={<>More ▾</>} align="right" title="More actions" className="btn" items={more} />}
        {primary}
      </div>
    </header>
  );
}

/** A row of mono words: the current one in ink (views, tabs, filters). */
export function Switch<T extends string>({ value, onChange, options, label }: { value: T; onChange: (v: T) => void; options: [T, string][]; label: string }) {
  return (
    <div className="flex items-center gap-3" role="tablist" aria-label={label}>
      {options.map(([v, l]) => (
        <button key={v} role="tab" aria-selected={value === v} className={"pf-link " + (value === v ? "pf-link-on underline underline-offset-4" : "")} onClick={() => onChange(v)}>{l}</button>
      ))}
    </div>
  );
}

/** The seven states of a project's presentation (brief "Design Refinement", §5). A PDF is not "ready" because it exists:
 *  until the visual audit says "verified", a generated PDF shows "check pending". */
export type Visual = "verified" | "render" | "pending" | "mismatch" | "missing_assets" | "review" | "no_source";
export const STATUS: Record<string, { label: string; tone: "ok" | "wait" | "bad" | "quiet"; tip: string }> = {
  verified: { label: "Visually verified", tone: "ok", tip: "PDF compared with its source and approved" },
  pending: { label: "PDF made · check pending", tone: "wait", tip: "A PDF exists; it has not been checked against its source yet" },
  render: { label: "Export or rendering issue", tone: "bad", tip: "The layout matches the source but the colours or rendering differ" },
  mismatch: { label: "Source mismatch", tone: "bad", tip: "The PDF differs from its source, or the source changed after it was made" },
  missing_assets: { label: "Missing assets", tone: "bad", tip: "Images linked in the Illustrator file were not found" },
  review: { label: "Manual review", tone: "bad", tip: "The clean-PDF step held this back for review" },
  source: { label: "Source found", tone: "wait", tip: "Illustrator files are linked; no PDF yet" },
  legacy: { label: "Old portfolio section", tone: "quiet", tip: "Only pages of an old portfolio PDF; an individual PDF is better" },
  no_source: { label: "No source", tone: "quiet", tip: "No PDF and no Illustrator file linked yet" },
};
const TONE = { ok: "bg-[#2F7D4F]", wait: "bg-[#C89B2B]", bad: "bg-accent2", quiet: "bg-[#B9B5AC]" };

export function statusOf(p: PfProject): keyof typeof STATUS {
  const src: any = p.src || p.sources || {};
  const st = src.source_state || "none";
  if (st === "none") return "no_source";
  if (st === "illustrator") return "source";
  if (st === "legacy") return "legacy";
  if (st === "outdated") return "mismatch";
  const v: string | undefined = src.visual;
  if (v && v in STATUS && v !== "no_source") return v as keyof typeof STATUS;
  if (src.footer === "review") return "review";
  return "pending";
}

export function Status({ s, short }: { s: string; short?: boolean }) {
  const d = STATUS[s] || STATUS.pending;
  return <span className="inline-flex items-center gap-1.5 text-[11px] whitespace-nowrap" title={d.tip}><span className={"pf-dot " + TONE[d.tone]} />{short ? d.label.split(" · ")[0] : d.label}</span>;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="px-8 py-10 max-w-[560px]"><div className="h-serif text-[18px] mb-2">{title}</div><div className="text-muted">{children}</div></div>;
}

export function Sec({ title, right, children, className = "" }: { title: ReactNode; right?: ReactNode; children?: ReactNode; className?: string }) {
  return <section className={className}><div className="pf-sec flex items-center gap-2"><span className="flex-1">{title}</span>{right}</div>{children}</section>;
}

export const mb = (n?: number | null) => n == null ? "—" : n < 1048576 ? `${Math.max(1, Math.round(n / 1024))} KB`
  : n < 1073741824 ? `${(n / 1048576).toFixed(1)} MB` : `${(n / 1073741824).toFixed(2)} GB`;
export const day = (s?: string | null) => (s || "").replace("T", " ").slice(0, 16);
