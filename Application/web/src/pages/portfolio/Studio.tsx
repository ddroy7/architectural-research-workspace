// Portfolio Studio shell: its own sub-navigation, routed as #/portfolio/<sub>/...
import { useEffect, useState } from "react";
import { api } from "../../api";
import { href, useApp } from "../../store";
import Dashboard from "./Dashboard";
import ProjectLibrary from "./ProjectLibrary";
import ProjectDetail from "./ProjectDetail";
import ImportSheet from "./ImportSheet";
import Trash from "./Trash";
import PfSettings from "./PfSettings";
import Builder from "./Builder";
import Portfolios from "./Portfolios";
import AtlasPage from "./AtlasPage";
import DesignLibrary from "./DesignLibrary";
import CoverLibrary from "./CoverLibrary";
import Exports from "./Exports";
import Sources from "./Sources";

export const SUBS: { key: string; label: string; phase: number; what?: string; group: string }[] = [
  { key: "dashboard", label: "Dashboard", phase: 1, group: "Work" },
  { key: "library", label: "Projects", phase: 1, group: "Work" },
  { key: "sources", label: "Sources", phase: 1, group: "Work" },
  { key: "atlas", label: "Atlas", phase: 1, group: "Work" },
  { key: "portfolios", label: "Portfolios", phase: 1, group: "Make" },
  { key: "covers", label: "Covers", phase: 1, group: "Make" },
  { key: "pages", label: "Pages & Templates", phase: 1, group: "Make" },
  { key: "exports", label: "Exports", phase: 1, group: "Output" },
  { key: "trash", label: "Trash", phase: 1, group: "Studio" },
  { key: "settings", label: "Settings", phase: 1, group: "Studio" },
];
// Templates live with the additional pages ("Pages & Templates"); the old address still opens them.
const ALIAS: Record<string, string> = { import: "library", templates: "pages" };

function Planned({ sub }: { sub: (typeof SUBS)[number] }) {
  return (
    <div className="flex-1 overflow-auto">
      <div className="max-w-[620px] px-10 pt-16">
        <div className="label mb-3">Portfolio Studio · Phase {sub.phase} · Not built yet</div>
        <h1 className="h-serif text-[28px] leading-tight mb-4">{sub.label}</h1>
        <p className="font-serif text-[15.5px] leading-relaxed mb-4">This part is planned and has not been built. It contains no data and no functions.</p>
        <dl className="border-t border-line">
          <div className="grid grid-cols-[110px_1fr] gap-4 py-3 border-b border-line"><dt className="label pt-0.5">Planned</dt><dd>{sub.what}</dd></div>
          <div className="grid grid-cols-[110px_1fr] gap-4 py-3 border-b border-line"><dt className="label pt-0.5">Plan</dt><dd>docs/PORTFOLIO-STUDIO-PLAN.md</dd></div>
        </dl>
      </div>
    </div>
  );
}

function NotEnabled({ st }: { st: { schema: number; switch: string } }) {
  return (
    <div className="flex-1 overflow-auto">
      <div className="max-w-[640px] px-10 pt-16">
        <div className="label mb-3">Portfolio Studio · Not switched on for this database</div>
        <h1 className="h-serif text-[28px] leading-tight mb-4">Portfolio Studio</h1>
        <p className="font-serif text-[15.5px] leading-relaxed mb-4">Portfolio Studio needs one addition to your database (version 19). It has not been made, so your research data is exactly as before (version {st.schema}).</p>
        <p className="mb-2">To switch it on: quit Research Workspace, create an empty file named</p>
        <div className="font-mono text-[12px] break-all border border-line p-2 mb-2">{st.switch}</div>
        <p className="text-muted">and start Research Workspace again. A pre-upgrade backup is written first, as with every update.</p>
      </div>
    </div>
  );
}

export default function Studio() {
  const { route, fail } = useApp();
  const [st, setSt] = useState<{ enabled: boolean; schema: number; switch: string } | null>(null);
  useEffect(() => { api.get("/pf/status").then(setSt).catch(fail); }, []);
  const sub = route.parts[1] || "dashboard";
  const id = route.parts[2];
  let page;
  if (!st) page = <div className="p-8 text-muted">Loading…</div>;
  else if (!st.enabled) page = <NotEnabled st={st} />;
  else if (sub === "dashboard") page = <Dashboard />;
  else if (sub === "library" && id) page = <ProjectDetail key={id} id={Number(id)} />;
  else if (sub === "library") page = <ProjectLibrary />;
  else if (sub === "import") page = <ImportSheet />;
  else if (sub === "trash") page = <Trash />;
  else if (sub === "settings") page = <PfSettings />;
  else if (sub === "portfolios" && id) page = <Builder key={id} id={Number(id)} />;
  else if (sub === "portfolios") page = <Portfolios />;
  else if (sub === "templates") page = <DesignLibrary key="extras" kind="extras" tab="templates" />;
  else if (sub === "atlas") page = <AtlasPage />;
  else if (sub === "covers" && id === "design") page = <DesignLibrary key="covers" kind="covers" />;
  else if (sub === "covers") page = <CoverLibrary />;
  else if (sub === "pages") page = <DesignLibrary key="extras" kind="extras" />;
  else if (sub === "exports") page = <Exports />;
  else if (sub === "sources") page = <Sources />;
  else page = <Planned sub={SUBS.find((s) => s.key === sub) || SUBS[0]} />;
  const active = ALIAS[sub] || sub;
  const groups = [...new Set(SUBS.map((s) => s.group))];
  return (
    <div className="pfs flex-1 flex flex-col min-w-0 min-h-0">
      <nav className="flex items-stretch px-6 h-10 border-b border-ink shrink-0 overflow-x-auto" aria-label="Portfolio Studio">
        <a href={href("portfolio/dashboard")} className="label text-ink mr-5 shrink-0 self-center">Portfolio Studio</a>
        {groups.map((g) => (
          <div key={g} className="flex items-stretch gap-4 pl-4 pr-4 border-l border-line first-of-type:border-l-0 shrink-0" role="group" aria-label={g}>
            {SUBS.filter((s) => s.group === g).map((s) => (
              <a key={s.key} href={href("portfolio/" + s.key)} aria-current={active === s.key ? "page" : undefined}
                className={"shrink-0 inline-flex items-center text-[12.5px] border-b-2 -mb-px " + (active === s.key ? "border-ink text-ink" : "border-transparent text-muted hover:text-ink")}>{s.label}</a>
            ))}
          </div>
        ))}
      </nav>
      <div className="flex-1 flex min-h-0">{page}</div>
    </div>
  );
}
