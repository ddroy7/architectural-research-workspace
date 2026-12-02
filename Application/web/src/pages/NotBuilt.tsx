// Honest placeholders for the Phase 2 and Phase 3 sections. Nothing here pretends to work.
import type { NavSection } from "../App";
import { href } from "../store";

const PLANNED: Record<string, { what: string; meanwhile: string }> = {
  assistant: {
    what: "An optional, source-grounded assistant (Ollama, OpenAI or Anthropic) with page-level citations. It will stay off by default.",
    meanwhile: "Until then, use Export Research Context (in a project, or through Cmd+K) to copy a package of sources, quotations, literature review entries, precedents and notes into ChatGPT or Claude yourself.",
  },
};

export default function NotBuilt({ section }: { section?: NavSection }) {
  if (!section) {
    return <div className="p-10"><div className="label mb-2">Not found</div><a className="underline" href={href("overview")}>Back to Overview</a></div>;
  }
  const p = PLANNED[section.key];
  return (
    <div className="flex-1 overflow-auto">
      <div className="max-w-[620px] px-10 pt-16">
        <div className="label mb-3">{section.n} · Phase {section.phase} · Not built yet</div>
        <h1 className="h-serif text-[28px] leading-tight mb-4">{section.label}</h1>
        <p className="font-serif text-[15.5px] leading-relaxed mb-4">This section is planned but has not been built. It contains no data and no functions.</p>
        {p && (
          <dl className="border-t border-line">
            <div className="grid grid-cols-[110px_1fr] gap-4 py-3 border-b border-line"><dt className="label pt-0.5">Planned</dt><dd>{p.what}</dd></div>
            <div className="grid grid-cols-[110px_1fr] gap-4 py-3 border-b border-line"><dt className="label pt-0.5">For now</dt><dd>{p.meanwhile}</dd></div>
          </dl>
        )}
        <p className="text-muted mt-4">You can hide this entry in Settings, General, Navigation.</p>
      </div>
    </div>
  );
}
