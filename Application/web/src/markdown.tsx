// Markdown rendering for notes and project sections: marked + KaTeX maths, sanitised with DOMPurify.
// [[Note title]] becomes a link that the caller resolves (see onWiki).
import { useMemo } from "react";
import { Marked } from "marked";
import markedKatex from "marked-katex-extension";
import DOMPurify from "dompurify";
import "katex/dist/katex.min.css";

const md = new Marked({ gfm: true, breaks: false });
md.use(markedKatex({ throwOnError: false }));
md.use({
  extensions: [{
    name: "wikilink",
    level: "inline",
    start(src: string) { return src.indexOf("[["); },
    tokenizer(src: string) {
      const m = /^\[\[([^\]|#\n]+)(?:\|([^\]\n]+))?\]\]/.exec(src);
      if (m) return { type: "wikilink", raw: m[0], target: m[1].trim(), text: (m[2] || m[1]).trim() };
      return undefined;
    },
    renderer(token: any) {
      const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;");
      return `<a href="#" data-wiki="${esc(token.target)}">${esc(token.text)}</a>`;
    },
  }],
});

export function renderMarkdown(src: string): string {
  const html = md.parse(src || "", { async: false }) as string;
  return DOMPurify.sanitize(html, { ADD_ATTR: ["data-wiki", "target"] });
}

export function Markdown({ source, onWiki, className = "" }: { source: string; onWiki?: (title: string) => void; className?: string }) {
  const html = useMemo(() => renderMarkdown(source), [source]);
  return (
    <div className={"prose-dr " + className} dangerouslySetInnerHTML={{ __html: html }}
      onClick={(e) => {
        const a = (e.target as HTMLElement).closest("a");
        if (!a) return;
        const wiki = a.getAttribute("data-wiki");
        if (wiki) { e.preventDefault(); onWiki?.(wiki); return; }
        const h = a.getAttribute("href") || "";
        if (h.startsWith("#/")) return; // in-app link
        if (/^https?:/i.test(h)) { e.preventDefault(); window.open(h, "_blank", "noopener,noreferrer"); }
        else e.preventDefault();
      }} />
  );
}
