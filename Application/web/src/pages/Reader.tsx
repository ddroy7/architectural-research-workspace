// Three-panel reader. Centre: the original document (PDF.js for PDFs, extracted text for DOCX/EPUB/TXT/MD,
// <img> for images). Left: outline, thumbnails, search, bookmarks. Right: annotations, notes, info.
// Highlight rectangles are stored as fractions of the page, so they stay correct at every zoom level.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { EventBus, PDFFindController, PDFLinkService, PDFViewer, ScrollMode } from "pdfjs-dist/web/pdf_viewer.mjs";
import "pdfjs-dist/web/pdf_viewer.css";
import { api, checkWords, cite, docTitle, fmtDate, IMAGE_EXT, KIND_LABEL, pagePlace, type Annotation, type AnnKind, type DocFull, type Note, type NoteRow } from "../api";
import { RecoveredBar, SaveLabel, useAutosave } from "../autosave";
import { href, nav, useApp, useUi } from "../store";
import { AutoTextarea, copyText, Empty, ErrorNote, Icon, IconBtn, Menu, SidePanel, Snippet, UNSAVED_CLS, useFieldSave, useLoad } from "../ui";
import { Markdown } from "../markdown";
import { fileUrl, PDF_OPTS, pdfjs } from "../pdf";
import DocDetail from "./DocDetail";
import { copyCitation } from "./Evidence";
import ReaderAssistant, { printedText, type AiRequest, type Evidence } from "./ReaderAssistant";
import { useAi } from "./Assistant";

const COLORS = ["yellow", "green", "blue", "red"] as const;
type Hit = { page_index: number; label: string | null; snippet: string };
interface SelBox { page: number; rects: number[][]; text: string; x: number; y: number }

export default function Reader({ docId, focus, setFocus }: { docId: number; focus: boolean; setFocus: (v: boolean) => void }) {
  const { route, fail, toast, confirm } = useApp();
  const { data: doc, error, reload: reloadDoc } = useLoad<DocFull>(() => api.get("/documents/" + docId), [docId]);
  const [anns, setAnns] = useState<Annotation[]>([]);
  const [leftOpen, setLeftOpen] = useUi<boolean>("readerLeft", true);
  const [rightOpen, setRightOpen] = useUi<boolean>("readerRight", true);
  const [leftTab, setLeftTab] = useState<"outline" | "pages" | "search" | "bookmarks">("outline");
  const [rightTab, setRightTab] = useState<"annotations" | "notes" | "info" | "assistant">("annotations");
  const ai = useAi();
  const [lastSel, setLastSel] = useState<{ text: string; page: number } | null>(null);
  const [aiReq, setAiReq] = useState<AiRequest | null>(null);
  const evidenceRef = useRef<{ page: number; rects: number[][] } | null>(null);
  const [page, setPage] = useState(1);
  const [numPages, setNumPages] = useState(0);
  const [scale, setScale] = useState(1);
  const [scaleValue, setScaleValue] = useUi<string>("readerScale", "page-width");
  const [single, setSingle] = useUi<boolean>("readerSingle", false);
  const [capturing, setCapturing] = useState(false);
  const [selBox, setSelBox] = useState<SelBox | null>(null);
  const [active, setActive] = useState<number | null>(null);
  const [outline, setOutline] = useState<any[] | null>(null);
  const [pdfError, setPdfError] = useState<string | null>(null);
  const [pdfDoc, setPdfDoc] = useState<any>(null);
  const [findText, setFindText] = useState(route.query.find || "");

  const rootRef = useRef<HTMLDivElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const viewerElRef = useRef<HTMLDivElement>(null);
  const viewerRef = useRef<PDFViewer | null>(null);
  const busRef = useRef<EventBus | null>(null);
  const linkRef = useRef<PDFLinkService | null>(null);
  const annsRef = useRef<Annotation[]>([]);
  const pendingFlash = useRef<number | null>(null);
  const saveTimer = useRef<number | undefined>(undefined);
  const initial = useRef({ page: route.query.page ? Number(route.query.page) : 0, ann: route.query.ann ? Number(route.query.ann) : 0 });

  const kind: "pdf" | "image" | "text" | "none" | "missing" | null = !doc ? null
    : doc.status === "nofile" ? "none"
    : !doc.file_available ? (doc.ext === "pdf" || IMAGE_EXT.includes(doc.ext) ? "missing" : "text")
    : doc.ext === "pdf" ? "pdf" : IMAGE_EXT.includes(doc.ext) ? "image" : "text";

  useEffect(() => {
    api.get<Annotation[]>("/annotations", { doc_id: docId, limit: 20000 }).then(setAnns).catch(fail);
  }, [docId, fail]);

  // ---------- painting saved highlights, quotations and regions over a page
  const paintEl = useCallback((pageEl: HTMLElement | null, pageIndex: number) => {
    if (!pageEl) return;
    pageEl.querySelector(":scope > .dr-hl-layer")?.remove();
    const list = annsRef.current.filter((a) => a.page_index === pageIndex && a.rects.length);
    if (list.length) {
      const layer = document.createElement("div");
      layer.className = "dr-hl-layer";
      for (const a of list) {
        for (const r of a.rects) {
          const el = document.createElement("div");
          el.className = a.kind === "region" ? "dr-region" : a.kind === "quote" ? "dr-hl dr-quote" : "dr-hl";
          el.dataset.ann = String(a.id);
          el.style.cssText = `left:${r[0] * 100}%;top:${r[1] * 100}%;width:${r[2] * 100}%;height:${r[3] * 100}%;` +
            (a.kind === "region" ? "" : `background:var(--hl-${a.color || "yellow"});`);
          layer.appendChild(el);
        }
      }
      pageEl.appendChild(layer);
    }
    pageEl.querySelector(":scope > .dr-ev-layer")?.remove();
    const ev = evidenceRef.current;
    if (ev && ev.page === pageIndex + 1) {
      const layer = document.createElement("div");
      layer.className = "dr-hl-layer dr-ev-layer";
      for (const r of ev.rects) {
        const el = document.createElement("div");
        el.className = "dr-evidence";
        el.style.cssText = `position:absolute;left:${r[0] * 100}%;top:${r[1] * 100}%;width:${r[2] * 100}%;height:${r[3] * 100}%;background:color-mix(in srgb, var(--accent2) 28%, transparent);outline:1.5px solid var(--accent2);mix-blend-mode:multiply;pointer-events:none;`;
        layer.appendChild(el);
      }
      pageEl.appendChild(layer);
    }
    const want = pendingFlash.current;
    if (want) {
      const el = pageEl.querySelector<HTMLElement>(`[data-ann="${want}"]`);
      if (el) {
        pendingFlash.current = null;
        el.scrollIntoView({ block: "center" });
        el.classList.add("flash");
        window.setTimeout(() => el.classList.remove("flash"), 1800);
      }
    }
  }, []);
  const pageEls = useCallback((): HTMLElement[] => Array.from(containerRef.current?.querySelectorAll<HTMLElement>(".page[data-page-number]") || []), []);
  const repaint = useCallback(() => {
    for (const el of pageEls()) {
      const idx = Number(el.dataset.pageNumber) - 1;
      if (el.querySelector(":scope > .dr-hl-layer") || evidenceRef.current?.page === idx + 1 || annsRef.current.some((a) => a.page_index === idx && a.rects.length)) paintEl(el, idx);
    }
  }, [pageEls, paintEl]);
  useEffect(() => { annsRef.current = anns; repaint(); }, [anns, repaint]);

  // ---------- PDF viewer set-up
  useEffect(() => {
    if (kind !== "pdf" || !containerRef.current || !viewerElRef.current) return;
    const container = containerRef.current, viewerEl = viewerElRef.current;
    const eventBus = new EventBus();
    const linkService = new PDFLinkService({ eventBus });
    const findController = new PDFFindController({ eventBus, linkService });
    const viewer = new PDFViewer({ container, viewer: viewerEl, eventBus, linkService, findController, textLayerMode: 1, removePageBorders: true } as any);
    linkService.setViewer(viewer);
    viewerRef.current = viewer; busRef.current = eventBus; linkRef.current = linkService;
    let dead = false;

    eventBus.on("pagesinit", () => {
      viewer.scrollMode = single ? ScrollMode.PAGE : ScrollMode.VERTICAL;
      viewer.currentScaleValue = scaleValue || "page-width";
      const start = initial.current.page || (doc!.last_page || 0) + 1;
      const n = Math.max(1, Math.min(viewer.pagesCount, start));
      if (initial.current.ann) pendingFlash.current = initial.current.ann, setActive(initial.current.ann);
      viewer.currentPageNumber = n;
      setPage(n);
      if (route.query.find) window.setTimeout(() => runFind(route.query.find), 300);
    });
    eventBus.on("pagechanging", (e: any) => setPage(e.pageNumber));
    eventBus.on("scalechanging", (e: any) => setScale(e.scale));
    eventBus.on("pagerendered", (e: any) => paintEl(e.source?.div || null, e.pageNumber - 1));

    const task = pdfjs.getDocument({ url: fileUrl(docId), ...PDF_OPTS });
    task.promise.then((pdf) => {
      if (dead) return;
      viewer.setDocument(pdf);
      linkService.setDocument(pdf, null);
      setNumPages(pdf.numPages);
      setPdfDoc(pdf);
      pdf.getOutline().then((o) => !dead && setOutline(o || [])).catch(() => setOutline([]));
    }, (e) => !dead && setPdfError(e?.name === "PasswordException" ? "This PDF is protected with a password and cannot be shown here. Use Open original." : `This PDF could not be displayed (${e?.message || e}). Use Open original.`));

    const ro = new ResizeObserver(() => {
      const v = viewer.currentScaleValue;
      if (v && isNaN(Number(v)) && viewer.pagesCount) viewer.currentScaleValue = v;
    });
    ro.observe(container);
    return () => {
      dead = true;
      ro.disconnect();
      task.destroy().catch(() => {});
      viewerRef.current = null; busRef.current = null; linkRef.current = null;
      viewerEl.innerHTML = "";
      setPdfDoc(null);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, docId]);

  // ---------- navigation helpers
  const goTo = useCallback((n: number) => {
    if (viewerRef.current) {
      const v = viewerRef.current;
      v.currentPageNumber = Math.max(1, Math.min(v.pagesCount || 1, n));
    } else {
      const el = containerRef.current?.querySelector<HTMLElement>(`.page[data-page-number="${n}"]`);
      el?.scrollIntoView({ block: "start" });
      setPage(n);
    }
  }, []);
  const goToAnn = useCallback((a: { id: number; page_index: number }) => {
    setActive(a.id);
    pendingFlash.current = a.id;
    goTo(a.page_index + 1);
    window.setTimeout(() => {
      const el = containerRef.current?.querySelector<HTMLElement>(`.page[data-page-number="${a.page_index + 1}"]`);
      if (el) paintEl(el, a.page_index);
      pendingFlash.current = null;
    }, 250);
  }, [goTo, paintEl]);
  /** "Show in source": goes to the page, finds the exact wording in the page's own text and marks it. Returns the
   *  marked rectangles as fractions of the page, or null when the wording could not be found on the rendered page. */
  const showInSource = useCallback(async (targetDoc: number, pageNo: number, quote: string): Promise<number[][] | null> => {
    if (targetDoc !== docId) { nav("read/" + targetDoc, { page: pageNo, mark: quote.slice(0, 400) }); return null; }
    goTo(pageNo);
    let pageEl: HTMLElement | null = null;
    for (let i = 0; i < 40; i++) {                                    // wait until the page's text is there
      pageEl = containerRef.current?.querySelector<HTMLElement>(`.page[data-page-number="${pageNo}"]`) || null;
      const ready = pageEl && (kind !== "pdf" || pageEl.querySelector(".textLayer span"));
      if (ready) break;
      await new Promise((r) => window.setTimeout(r, 100));
    }
    if (!pageEl) return null;
    const range = findQuoteRange(kind === "pdf" ? pageEl.querySelector<HTMLElement>(".textLayer") || pageEl : pageEl, quote);
    if (!range) { evidenceRef.current = null; repaint(); return null; }
    const pr = pageEl.getBoundingClientRect();
    const rects = mergeRects(textRects(range, pageEl).map((r) => [(r.left - pr.left) / pr.width, (r.top - pr.top) / pr.height, r.width / pr.width, r.height / pr.height]));
    evidenceRef.current = { page: pageNo, rects };
    repaint(); paintEl(pageEl, pageNo - 1);
    pageEl.querySelector<HTMLElement>(".dr-evidence")?.scrollIntoView({ block: "center" });
    return rects.length ? rects : null;
  }, [docId, goTo, kind, repaint, paintEl]);
  // A link from another document's answer: ?mark=<wording> marks it once the page is shown.
  useEffect(() => {
    const m = route.query.mark;
    if (!m || !doc) return;
    const t = window.setTimeout(() => { showInSource(docId, Number(route.query.page || 1), m); }, 900);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [route.query.mark, route.query.page, !!doc, numPages]);
  const runFind = useCallback((query: string) => {
    busRef.current?.dispatch("find", { source: null, type: "", query, caseSensitive: false, entireWord: false, highlightAll: true, findPrevious: false, matchDiacritics: false });
  }, []);

  // React to links that point at this same document (palette, quotation lists).
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    const p = Number(route.query.page || 0), a = Number(route.query.ann || 0);
    if (a) goToAnn({ id: a, page_index: (p || 1) - 1 });
    else if (p) goTo(p);
    if (route.query.find) { setFindText(route.query.find); setLeftTab("search"); runFind(route.query.find); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [route.query.page, route.query.ann, route.query.find]);
  useEffect(() => { if (route.query.find) setLeftTab("search"); /* eslint-disable-next-line */ }, []);

  // Remember the reading position.
  useEffect(() => {
    if (!doc || kind === "none" || kind === null) return;
    window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => {
      api.patch("/documents/" + docId, { last_page: page - 1, mark_reading: true }).catch(() => {});
    }, 900);
    return () => window.clearTimeout(saveTimer.current);
  }, [page, docId, kind, doc]);

  // ---------- zoom and modes
  const zoom = (f: number) => { const v = viewerRef.current; if (v) { v.currentScale = Math.max(0.25, Math.min(5, v.currentScale * f)); setScaleValue(String(v.currentScale)); } };
  const setZoomValue = (val: string) => { const v = viewerRef.current; if (v) v.currentScaleValue = val; setScaleValue(val); };
  const toggleSingle = () => {
    const v = viewerRef.current;
    const next = !single;
    setSingle(next);
    if (v) { const p = v.currentPageNumber; v.scrollMode = next ? ScrollMode.PAGE : ScrollMode.VERTICAL; v.currentPageNumber = p; }
  };
  const fullscreen = () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else rootRef.current?.requestFullscreen?.().catch(() => {});
  };

  // ---------- keyboard
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      const typing = t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable;
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "f") { e.preventDefault(); setLeftOpen(true); setLeftTab("search"); window.setTimeout(() => document.getElementById("reader-find")?.focus(), 50); return; }
      if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "ArrowRight" || e.key === "PageDown") { if (single || e.key === "ArrowRight") { e.preventDefault(); goTo(page + 1); } }
      else if (e.key === "ArrowLeft" || e.key === "PageUp") { if (single || e.key === "ArrowLeft") { e.preventDefault(); goTo(page - 1); } }
      else if (e.key === "+" || e.key === "=") zoom(1.15);
      else if (e.key === "-") zoom(1 / 1.15);
      else if (e.key === "Escape") { setSelBox(null); setCapturing(false); if (focus) setFocus(false); }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page, single, focus]);

  // ---------- creating annotations
  const create = async (body: Partial<Annotation> & { kind: AnnKind; page_index: number }) => {
    try {
      const a = await api.post<Annotation>("/annotations", { doc_id: docId, ...body });
      setAnns((l) => [...l, a].sort((x, y) => x.page_index - y.page_index || x.id - y.id));
      setActive(a.id);
      if (a.kind !== "bookmark") { setRightOpen(true); setRightTab("annotations"); }
      return a;
    } catch (e) { fail(e); return null; }
  };
  const patchAnn = async (id: number, body: Record<string, unknown>) => {
    try { const a = await api.patch<Annotation>("/annotations/" + id, body); setAnns((l) => l.map((x) => (x.id === id ? a : x))); } catch (e) { fail(e); }
  };
  const here = (i: number, long = true) => pagePlace({ page_index: i, doc_ext: doc?.ext }, long);   // "PDF page 3", "section 3" or "image"
  const removeAnn = async (a: Annotation) => {
    if (a.kind !== "bookmark" && !(await confirm({ title: "Delete this annotation?", body: "Only the saved annotation is deleted. The document itself is never changed.", confirm: "Delete", danger: true }))) return;
    try { await api.del("/annotations/" + a.id); setAnns((l) => l.filter((x) => x.id !== a.id)); } catch (e) { fail(e); }
  };
  const bookmark = anns.find((a) => a.kind === "bookmark" && a.page_index === page - 1);
  const toggleBookmark = () => bookmark ? removeAnn(bookmark) : create({ kind: "bookmark", page_index: page - 1 }).then((a) => a && toast(`Bookmark added on ${here(page - 1)}.`, "ok"));

  // Text selection -> floating toolbar
  const onMouseUp = () => {
    if (capturing) return;
    window.setTimeout(() => {
      const sel = window.getSelection();
      const container = containerRef.current;
      if (!sel || sel.isCollapsed || !sel.rangeCount || !container) { setSelBox(null); return; }
      const range = sel.getRangeAt(0);
      const startEl = (range.startContainer.nodeType === 1 ? range.startContainer : range.startContainer.parentElement) as Element | null;
      const pageEl = startEl?.closest<HTMLElement>(".page[data-page-number]");
      if (!pageEl || !container.contains(pageEl)) { setSelBox(null); return; }
      const text = sel.toString().replace(/\s+/g, " ").trim();
      if (!text) { setSelBox(null); return; }
      const client = textRects(range, pageEl);
      const pr = pageEl.getBoundingClientRect();
      const rects = kind === "pdf" ? mergeRects(client.map((r) => [(r.left - pr.left) / pr.width, (r.top - pr.top) / pr.height, r.width / pr.width, r.height / pr.height])) : [];
      const last = client[client.length - 1] || range.getBoundingClientRect();
      setSelBox({ page: Number(pageEl.dataset.pageNumber), rects, text, x: Math.min(window.innerWidth - 640, Math.max(8, last.right - 120)), y: Math.min(window.innerHeight - 50, last.bottom + 8) });
      setLastSel({ page: Number(pageEl.dataset.pageNumber), text });
    }, 0);
  };
  const saveSelection = async (k: "highlight" | "quote", color?: string) => {
    if (!selBox) return;
    const a = await create({ kind: k, page_index: selBox.page - 1, text: selBox.text, rects: selBox.rects, color: color || (k === "quote" ? "yellow" : "yellow") });
    window.getSelection()?.removeAllRanges();
    setSelBox(null);
    if (a && k === "quote") toast("Quotation saved with its page.", "ok");
  };

  const saveEvidenceQuote = async (e: Evidence, rects: number[][] | null) => {
    if (e.doc_id !== docId) { await api.post("/annotations", { doc_id: e.doc_id, kind: "quote", page_index: e.page_index, text: e.quote, rects: [], color: "yellow", printed_page: e.printed_label || null, comment: "Saved from the document assistant." }); toast("Quotation saved with its page in the other document.", "ok"); return; }
    const a = await create({ kind: "quote", page_index: e.page_index, text: e.quote, rects: rects || [], color: "yellow", printed_page: e.printed_label || null, comment: "Saved from the document assistant. " + printedText(e) + "." });
    setRightTab("assistant");
    if (a) { evidenceRef.current = null; repaint(); toast(rects ? "Quotation saved with its page and its place on the page." : "Quotation saved with its page.", "ok"); }
  };
  const askAi = (mode: AiRequest["mode"]) => {
    if (!selBox) return;
    setAiReq({ mode, text: selBox.text, page: selBox.page, nonce: Date.now() });
    setRightOpen(true); setRightTab("assistant"); setFocus(false);
    window.getSelection()?.removeAllRanges(); setSelBox(null);
  };
  const noteFromSelection = async () => {
    if (!selBox) return;
    try {
      const n = await api.post<Note>("/notes", { title: "Note on " + docTitle(doc!).slice(0, 60), body: `> ${selBox.text}\n\n(${kind === "pdf" ? "PDF page" : "section"} ${selBox.page})\n\n`, kind: "reading", doc_id: docId, page_index: selBox.page - 1 });
      window.getSelection()?.removeAllRanges(); setSelBox(null); setRightOpen(true); setRightTab("notes");
      toast("Note created with the selected wording and its page.", "ok", { label: "Open", run: () => nav("notes/" + n.id) });
    } catch (e) { fail(e); }
  };

  // Click on a saved highlight selects it in the panel.
  const onStageClick = (e: React.MouseEvent) => {
    if (capturing || (window.getSelection() && !window.getSelection()!.isCollapsed)) return;
    const pageEl = (e.target as HTMLElement).closest<HTMLElement>(".page[data-page-number]");
    if (!pageEl) return;
    const pr = pageEl.getBoundingClientRect();
    const fx = (e.clientX - pr.left) / pr.width, fy = (e.clientY - pr.top) / pr.height;
    const idx = Number(pageEl.dataset.pageNumber) - 1;
    const hit = annsRef.current.find((a) => a.page_index === idx && a.rects.some((r) => fx >= r[0] && fx <= r[0] + r[2] && fy >= r[1] && fy <= r[1] + r[3]));
    if (hit) { setActive(hit.id); setRightOpen(true); setRightTab("annotations"); }
  };

  // Region capture: drag a rectangle on a page, the pixels are cropped from what is rendered.
  const onCaptureDown = (e: React.MouseEvent) => {
    if (!capturing) return;
    const pageEl = (e.target as HTMLElement).closest<HTMLElement>(".page[data-page-number]");
    if (!pageEl) return;
    e.preventDefault();
    const pr = pageEl.getBoundingClientRect();
    const x0 = e.clientX, y0 = e.clientY;
    const box = document.createElement("div");
    box.className = "dr-region";
    box.style.zIndex = "5";
    pageEl.appendChild(box);
    const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v));
    const geom = (ev: MouseEvent) => {
      const x1 = clamp(ev.clientX, pr.left, pr.right), y1 = clamp(ev.clientY, pr.top, pr.bottom);
      const xa = clamp(x0, pr.left, pr.right), ya = clamp(y0, pr.top, pr.bottom);
      return { l: Math.min(xa, x1) - pr.left, t: Math.min(ya, y1) - pr.top, w: Math.abs(x1 - xa), h: Math.abs(y1 - ya) };
    };
    const move = (ev: MouseEvent) => { const g = geom(ev); box.style.cssText += `left:${g.l}px;top:${g.t}px;width:${g.w}px;height:${g.h}px;`; };
    const up = async (ev: MouseEvent) => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
      box.remove();
      setCapturing(false);
      const g = geom(ev);
      if (g.w < 8 || g.h < 8) return;
      const src = pageEl.querySelector<HTMLCanvasElement | HTMLImageElement>("canvas, img");
      if (!src) return;
      const sw = src instanceof HTMLCanvasElement ? src.width : src.naturalWidth, sh = src instanceof HTMLCanvasElement ? src.height : src.naturalHeight;
      const sr = src.getBoundingClientRect();
      const kx = sw / sr.width, ky = sh / sr.height;
      const ox = pr.left - sr.left, oy = pr.top - sr.top;
      const cw = g.w * kx, ch = g.h * ky;
      const k = Math.min(1, 1800 / Math.max(cw, ch));
      const out = document.createElement("canvas");
      out.width = Math.round(cw * k); out.height = Math.round(ch * k);
      try {
        out.getContext("2d")!.drawImage(src, (g.l + ox) * kx, (g.t + oy) * ky, cw, ch, 0, 0, out.width, out.height);
        const image = out.toDataURL("image/png");
        const a = await create({ kind: "region", page_index: Number(pageEl.dataset.pageNumber) - 1, rects: [[g.l / pr.width, g.t / pr.height, g.w / pr.width, g.h / pr.height].map((n) => +n.toFixed(5))], image });
        if (a) toast("Region captured with its source page.", "ok");
      } catch (err) { fail(err); }
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };

  if (error) return <ErrorNote text={error} />;
  if (!doc || !kind) return <div className="p-6 label">Loading</div>;
  const label = doc.page_labels?.[String(page - 1)];
  const showLeft = leftOpen && !focus, showRight = rightOpen && !focus;

  return (
    <div ref={rootRef} className="flex-1 min-h-0 flex flex-col bg-bg" data-reader={docId}>
      {/* toolbar */}
      <div className="flex items-center gap-1 px-2 h-10 border-b border-line shrink-0 bg-paper">
        <IconBtn icon="chevL" title="Back to the library" onClick={() => nav("library", { sel: docId })} />
        <IconBtn icon="panelL" title="Outline, pages, search" active={showLeft} onClick={() => { setFocus(false); setLeftOpen(!leftOpen); }} />
        <div className="min-w-0 flex-1 px-1">
          <div className="truncate font-serif text-[13.5px] leading-tight" title={docTitle(doc)}>{docTitle(doc)}</div>
          <div className="truncate mono text-[10px] text-muted leading-tight">{cite(doc) || doc.filename}</div>
        </div>
        {(kind === "pdf" || kind === "text") && numPages > 0 && (
          <div className="flex items-center gap-1 mono" data-pagebox>
            <IconBtn icon="up" title="Previous page" disabled={page <= 1} onClick={() => goTo(page - 1)} />
            <span className="text-muted">{kind === "pdf" ? "PDF page" : "Section"}</span>
            <input aria-label="Page number" className="input w-12 text-center mono h-6" defaultValue={page} key={page} onFocus={(e) => e.target.select()}
              onKeyDown={(e) => { if (e.key === "Enter") { const n = Number((e.target as HTMLInputElement).value); if (n) goTo(n); (e.target as HTMLInputElement).blur(); } }} />
            <span className="text-muted">/ {numPages}</span>
            <IconBtn icon="down" title="Next page" disabled={page >= numPages} onClick={() => goTo(page + 1)} />
            {kind === "pdf" && (
              <span className="chip ml-1" title={label ? "Page label stored inside the PDF file. It usually matches the printed page number but is not verified." : "This PDF carries no page labels. Check the printed page number on the page itself."}>
                {label ? `printed p. ${label} · unverified` : "no printed page label"}
              </span>
            )}
          </div>
        )}
        {kind === "pdf" && (
          <div className="flex items-center ml-2">
            <IconBtn icon="zoomOut" title="Zoom out (-)" onClick={() => zoom(1 / 1.15)} />
            <Menu className="mono h-7 px-1.5 hover:bg-wash rounded text-[11px] w-[52px]" title="Zoom" button={`${Math.round(scale * 100)}%`} items={[
              { label: "Fit width", onClick: () => setZoomValue("page-width") }, { label: "Fit page", onClick: () => setZoomValue("page-fit") },
              { sep: true, label: "" },
              ...[50, 75, 100, 125, 150, 200, 300].map((z) => ({ label: z + "%", onClick: () => setZoomValue(String(z / 100)) })),
            ]} />
            <IconBtn icon="zoomIn" title="Zoom in (+)" onClick={() => zoom(1.15)} />
            <button className={"btn-ghost mono text-[10.5px] " + (single ? "text-accent" : "")} title="Switch between continuous scrolling and one page at a time" onClick={toggleSingle}>{single ? "Single page" : "Continuous"}</button>
          </div>
        )}
        {(kind === "pdf" || kind === "text" || kind === "image") && (
          <>
            {kind !== "image" && <IconBtn icon="bookmark" fill={!!bookmark} active={!!bookmark} title={bookmark ? "Remove bookmark from this page" : "Bookmark this page"} onClick={toggleBookmark} />}
            {kind !== "text" && <IconBtn icon="crop" active={capturing} title="Capture a region (drawing, diagram, image). Drag a rectangle on the page." onClick={() => { setCapturing(!capturing); setSelBox(null); }} />}
          </>
        )}
        <IconBtn icon="eye" active={focus} title={focus ? "Leave distraction-free reading (Esc)" : "Distraction-free reading"} onClick={() => setFocus(!focus)} />
        <IconBtn icon="full" title="Fullscreen" onClick={fullscreen} />
        {doc.file_available && <IconBtn icon="ext" title="Open the original file in its own application" onClick={() => api.post(`/documents/${docId}/open`).catch(fail)} />}
        <IconBtn icon="panelR" title="Annotations, notes, info" active={showRight} onClick={() => { setFocus(false); setRightOpen(!rightOpen); }} />
      </div>

      <div className="flex-1 min-h-0 flex">
        <SidePanel id="readerLeft" side="left" open={showLeft} defaultWidth={250} min={190} max={460}>
          <div className="flex border-b border-line shrink-0">
            {(["outline", "pages", "search", "bookmarks"] as const).map((t) => (
              <button key={t} className={"tab flex-1 px-0.5 text-[10px] tracking-[0.04em] " + (leftTab === t ? "tab-on" : "")} onClick={() => setLeftTab(t)}>{t}</button>
            ))}
          </div>
          <div className="flex-1 overflow-auto">
            {leftTab === "outline" && (kind !== "pdf" ? <p className="p-4 text-muted">Outlines are available for PDF files.</p>
              : outline === null ? <p className="p-4 label">Loading</p>
              : outline.length === 0 ? <p className="p-4 text-muted">This PDF has no built-in outline. Use Pages or Search to move around.</p>
              : <div className="py-2"><OutlineTree items={outline} depth={0} go={(dest) => linkRef.current?.goToDestination(dest)} /></div>)}
            {leftTab === "pages" && (kind === "pdf" && pdfDoc ? <Thumbs pdf={pdfDoc} n={numPages} current={page} go={goTo} labels={doc.page_labels} /> : <p className="p-4 text-muted">Page thumbnails are available for PDF files.</p>)}
            {leftTab === "search" && <SearchTab docId={docId} initial={findText} isPdf={kind === "pdf"} go={(n) => goTo(n)} find={runFind} />}
            {leftTab === "bookmarks" && (
              <div>
                {anns.filter((a) => a.kind === "bookmark").length === 0 && <p className="p-4 text-muted">No bookmarks. Use the bookmark button in the toolbar to mark the current page.</p>}
                {anns.filter((a) => a.kind === "bookmark").map((a) => (
                  <div key={a.id} className="flex items-center gap-2 px-3 py-1.5 border-b border-line">
                    <button className="flex-1 text-left hover:text-accent" onClick={() => goTo(a.page_index + 1)}>
                      <span className="mono">{here(a.page_index, false)}</span>
                      {a.printed_page && <span className="mono text-muted"> · printed {a.printed_page}</span>}
                    </button>
                    <BookmarkLabel a={a} patch={patchAnn} />
                    <IconBtn icon="x" title="Remove bookmark" onClick={() => removeAnn(a)} />
                  </div>
                ))}
              </div>
            )}
          </div>
        </SidePanel>

        {/* stage */}
        <div className={"flex-1 min-w-0 relative reader-stage " + (capturing ? "capturing" : "")} onMouseUp={onMouseUp} onClick={onStageClick} onMouseDown={onCaptureDown}>
          {kind === "pdf" && (pdfError
            ? <div className="absolute inset-0 overflow-auto"><ErrorNote text={pdfError} /></div>
            : <div ref={containerRef} className="absolute inset-0 overflow-auto" onScroll={() => selBox && setSelBox(null)} tabIndex={0}><div ref={viewerElRef} className="pdfViewer" /></div>)}
          {kind === "image" && (
            <div ref={containerRef} className="absolute inset-0 overflow-auto p-6 flex items-start justify-center">
              <div className="page relative inline-block bg-paper" data-page-number="1" style={{ boxShadow: "0 0 0 1px var(--line)" }}>
                <img src={fileUrl(docId)} alt={docTitle(doc)} className="block max-w-full" onLoad={() => { setNumPages(0); repaint(); }} />
              </div>
            </div>
          )}
          {kind === "text" && <TextView docId={docId} ext={doc.ext} containerRef={containerRef} setNumPages={setNumPages} setPage={setPage} startPage={initial.current.page || (doc.last_page || 0) + 1} missing={!doc.file_available} />}
          {kind === "missing" && <div className="absolute inset-0 overflow-auto"><Empty title="The original file is not available">It was moved, deleted, or its drive is disconnected. Your annotations and notes are kept and shown on the right. Reconnect the folder in Settings and rescan to bring the document back.</Empty></div>}
          {kind === "none" && <div className="absolute inset-0 overflow-auto"><Empty title="Reference without a file">This entry has no document attached. Its details are in the Info tab.</Empty></div>}
          {capturing && <div className="absolute top-2 left-1/2 -translate-x-1/2 z-10 px-3 py-1 bg-paper border border-accent2 text-[12px]">Drag a rectangle over the area to capture. Esc cancels.</div>}
        </div>

        <SidePanel id="readerRight" side="right" open={showRight} defaultWidth={340} min={260} max={560}>
          <div className="flex border-b border-line shrink-0">
            {(["annotations", "notes", "info", "assistant"] as const).map((t) => (
              <button key={t} className={"tab flex-1 whitespace-nowrap px-1 " + (rightTab === t ? "tab-on" : "")} onClick={() => setRightTab(t)}>{t}{t === "annotations" && anns.filter((a) => a.kind !== "bookmark").length ? ` ${anns.filter((a) => a.kind !== "bookmark").length}` : ""}</button>
            ))}
          </div>
          {rightTab === "annotations" && <AnnPanel anns={anns} active={active} doc={doc} page={page} isPdf={kind === "pdf"} isImage={kind === "image"} go={goToAnn} patch={patchAnn} remove={removeAnn} create={create} toast={toast} />}
          {rightTab === "notes" && <NotesPanel doc={doc} page={page} isPdf={kind === "pdf"} go={goTo} />}
          {rightTab === "info" && <DocDetail id={docId} inReader onChanged={reloadDoc} />}
          {/* kept mounted, so that a conversation survives a look at the other tabs */}
          {(ai || rightTab === "assistant") && <div className={rightTab === "assistant" ? "flex-1 min-h-0 flex flex-col" : "hidden"}><ReaderAssistant doc={doc} page={page} numPages={numPages} isPdf={kind === "pdf"} selection={lastSel} request={aiReq} show={showInSource} saveQuote={saveEvidenceQuote} /></div>}
        </SidePanel>
      </div>

      {selBox && (
        <div className="fixed z-50 flex items-center gap-1 px-1.5 h-9 bg-paper border border-line shadow-sm" style={{ left: selBox.x, top: selBox.y }} data-selbar onMouseUp={(e) => e.stopPropagation()} onMouseDown={(e) => e.preventDefault()}>
          {kind === "pdf" && COLORS.map((c) => (
            <button key={c} title={`Highlight ${c}`} aria-label={`Highlight ${c}`} className="w-5 h-5 rounded-full border border-line hover:scale-110" style={{ background: `var(--hl-${c})` }} onClick={() => saveSelection("highlight", c)} />
          ))}
          <button className="btn-ghost" onClick={() => saveSelection("quote")} title="Save the exact wording as a quotation with its source page"><Icon name="quote" size={12} /> Quote</button>
          <button className="btn-ghost" onClick={noteFromSelection} title="Create a note that starts with this wording and its page"><Icon name="note" size={12} /> Note</button>
          <button className="btn-ghost" onClick={async () => { (await copyText(selBox.text)) && toast("Copied.", "ok"); }}><Icon name="copy" size={12} /></button>
          {ai && <>
            <span className="w-px h-5 bg-line mx-0.5" />
            <button className="btn-ghost" data-ai-action="explain" onClick={() => askAi("explain")} title="The local model explains this passage, with the author's words kept apart">Explain</button>
            <button className="btn-ghost" data-ai-action="summarize" onClick={() => askAi("summarize")}>Summarize</button>
            <button className="btn-ghost" data-ai-action="ask" onClick={() => askAi("ask")} title="Ask your own question about this passage">Ask AI</button>
            <button className="btn-ghost" data-ai-action="related" onClick={() => askAi("related")} title="Find other passages of this document on the same topic. Nothing is generated.">Find related</button>
          </>}
        </div>
      )}
    </div>
  );
}

// ---------- finding a quotation in the text a page shows

/** The range of `quote` inside `root`, comparing letters and digits only, so that spacing, line breaks, hyphens
 *  and ligatures of the page's text layer do not matter. Null when the wording is not there. */
function findQuoteRange(root: HTMLElement, quote: string): Range | null {
  const letters = (t: string) => t.normalize("NFKD").toLowerCase();
  const isAlnum = (c: string) => /[\p{L}\p{N}]/u.test(c);
  const chars: string[] = [], at: [Node, number][] = [];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if ((n.parentElement as HTMLElement | null)?.closest(".dr-hl-layer")) continue;
    const t = n.textContent || "";
    for (let i = 0; i < t.length; i++) for (const c of letters(t[i])) if (isAlnum(c)) { chars.push(c); at.push([n, i]); }
  }
  const want = [...letters(quote)].filter(isAlnum).join("");
  if (want.length < 8) return null;
  const hay = chars.join("");
  let pos = hay.indexOf(want), len = want.length;
  if (pos < 0) { len = Math.min(80, want.length); pos = hay.indexOf(want.slice(0, len)); }   // at least the beginning of a long passage
  if (pos < 0) return null;
  const range = document.createRange();
  range.setStart(at[pos][0], at[pos][1]);
  range.setEnd(at[pos + len - 1][0], at[pos + len - 1][1] + 1);
  return range;
}

// ---------- geometry helpers

function textRects(range: Range, pageEl: HTMLElement): DOMRect[] {
  const out: DOMRect[] = [];
  const root = range.commonAncestorContainer.nodeType === 3 ? range.commonAncestorContainer.parentNode! : range.commonAncestorContainer;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  let n: Node | null = range.commonAncestorContainer.nodeType === 3 ? range.commonAncestorContainer : walker.nextNode();
  while (n) {
    if (range.intersectsNode(n) && pageEl.contains(n) && (n.textContent || "").length) {
      const r = document.createRange();
      r.selectNodeContents(n);
      if (n === range.startContainer) r.setStart(n, range.startOffset);
      if (n === range.endContainer) r.setEnd(n, range.endOffset);
      for (const c of Array.from(r.getClientRects())) if (c.width > 0.5 && c.height > 0.5) out.push(c);
    }
    if (range.commonAncestorContainer.nodeType === 3) break;
    n = walker.nextNode();
  }
  return out;
}

/** Joins the many small rectangles of a text selection into one rectangle per line. */
function mergeRects(rects: number[][]): number[][] {
  const rs = rects.filter((r) => r[2] > 0 && r[3] > 0 && r[0] < 1 && r[1] < 1).sort((a, b) => a[1] - b[1] || a[0] - b[0]);
  const lines: number[][] = [];
  for (const r of rs) {
    const cur = lines.find((l) => Math.abs(l[1] + l[3] / 2 - (r[1] + r[3] / 2)) < Math.min(l[3], r[3]) * 0.6 && r[0] <= l[0] + l[2] + 0.02 && r[0] + r[2] >= l[0] - 0.02);
    if (cur) {
      const x0 = Math.min(cur[0], r[0]), y0 = Math.min(cur[1], r[1]);
      const x1 = Math.max(cur[0] + cur[2], r[0] + r[2]), y1 = Math.max(cur[1] + cur[3], r[1] + r[3]);
      cur[0] = x0; cur[1] = y0; cur[2] = x1 - x0; cur[3] = y1 - y0;
    } else lines.push([...r]);
  }
  return lines.map((l) => l.map((n) => +Math.max(0, Math.min(1, n)).toFixed(5)));
}

// ---------- left panel pieces

function OutlineTree({ items, depth, go }: { items: any[]; depth: number; go: (dest: any) => void }) {
  return (
    <ul>
      {items.map((it, i) => <OutlineItem key={i} it={it} depth={depth} go={go} />)}
    </ul>
  );
}
function OutlineItem({ it, depth, go }: { it: any; depth: number; go: (dest: any) => void }) {
  const [open, setOpen] = useState(depth < 1);
  const kids = it.items && it.items.length > 0;
  return (
    <li>
      <div className="flex items-start hover:bg-wash" style={{ paddingLeft: 6 + depth * 12 }}>
        <button className="w-4 h-6 flex items-center justify-center text-muted shrink-0" aria-label={open ? "Collapse" : "Expand"} onClick={() => setOpen(!open)} style={{ visibility: kids ? "visible" : "hidden" }}>
          <Icon name={open ? "chevD" : "chevR"} size={9} />
        </button>
        <button className="flex-1 text-left py-1 pr-2 leading-snug" onClick={() => it.dest && go(it.dest)}>{it.title}</button>
      </div>
      {kids && open && <OutlineTree items={it.items} depth={depth + 1} go={go} />}
    </li>
  );
}

let thumbChain: Promise<unknown> = Promise.resolve();
function Thumbs({ pdf, n, current, go, labels }: { pdf: any; n: number; current: number; go: (n: number) => void; labels: Record<string, string> }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { ref.current?.querySelector(`[data-thumb="${current}"]`)?.scrollIntoView({ block: "nearest" }); }, [current]);
  return (
    <div ref={ref} className="grid grid-cols-2 gap-3 p-3">
      {Array.from({ length: n }, (_, i) => <Thumb key={i} pdf={pdf} n={i + 1} on={current === i + 1} go={go} label={labels?.[String(i)]} />)}
    </div>
  );
}
function Thumb({ pdf, n, on, go, label }: { pdf: any; n: number; on: boolean; go: (n: number) => void; label?: string }) {
  const ref = useRef<HTMLButtonElement>(null);
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    if (!ref.current) return;
    let live = true;
    const io = new IntersectionObserver((en) => {
      if (!en[0].isIntersecting) return;
      io.disconnect();
      thumbChain = thumbChain.then(async () => {
        if (!live) return;
        try {
          const page = await pdf.getPage(n);
          const base = page.getViewport({ scale: 1 });
          const vp = page.getViewport({ scale: 200 / base.width });
          const c = document.createElement("canvas");
          c.width = Math.ceil(vp.width); c.height = Math.ceil(vp.height);
          await page.render({ canvasContext: c.getContext("2d")!, viewport: vp }).promise;
          if (live) setSrc(c.toDataURL("image/jpeg", 0.7));
        } catch { /* page could not be drawn; leave the placeholder */ }
      });
    }, { rootMargin: "300px" });
    io.observe(ref.current);
    return () => { live = false; io.disconnect(); };
  }, [pdf, n]);
  return (
    <button ref={ref} data-thumb={n} onClick={() => go(n)} className="block text-center">
      <div className={"aspect-[3/4] bg-paper border overflow-hidden " + (on ? "border-accent outline outline-1 outline-accent" : "border-line hover:border-muted")}>
        {src && <img src={src} alt="" className="w-full h-full object-contain" />}
      </div>
      <div className="mono text-[10px] text-muted mt-0.5">{n}{label && label !== String(n) ? ` · ${label}` : ""}</div>
    </button>
  );
}

function SearchTab({ docId, initial, isPdf, go, find }: { docId: number; initial: string; isPdf: boolean; go: (n: number) => void; find: (q: string) => void }) {
  const [text, setText] = useState(initial);
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (q: string) => {
    if (!q.trim()) { setHits(null); find(""); return; }
    setBusy(true);
    try { setHits(await api.get<Hit[]>(`/documents/${docId}/search`, { q })); } catch { setHits([]); } finally { setBusy(false); }
    if (isPdf) find(q.trim());
  };
  useEffect(() => { if (initial) { setText(initial); run(initial); } /* eslint-disable-next-line */ }, [initial]);
  return (
    <div>
      <form className="p-3 border-b border-line" onSubmit={(e) => { e.preventDefault(); run(text); }}>
        <input id="reader-find" className="input" placeholder="Search in this document" aria-label="Search in this document" value={text} onChange={(e) => setText(e.target.value)} />
        <div className="text-[11px] text-muted mt-1.5">Press Enter. Results come from the extracted text of each page.</div>
      </form>
      {busy && <p className="p-3 label">Searching</p>}
      {hits && hits.length === 0 && !busy && <p className="p-3 text-muted">No pages contain these words. Scanned pages without a text layer cannot be searched.</p>}
      {hits && hits.length > 0 && <div className="label px-3 pt-2">{hits.length} {hits.length === 1 ? "page" : "pages"}</div>}
      {hits?.map((h) => (
        <button key={h.page_index} data-hit={h.page_index} className="block w-full text-left px-3 py-2 border-b border-line hover:bg-wash" onClick={() => go(h.page_index + 1)}>
          <div className="mono text-muted">{isPdf ? "PDF p." : "Section"} {h.page_index + 1}{h.label ? ` · printed ${h.label}` : ""}</div>
          <div className="text-[12.5px] leading-snug"><Snippet text={h.snippet} /></div>
        </button>
      ))}
    </div>
  );
}

// ---------- text view for DOCX, EPUB, TXT, Markdown

function TextView({ docId, ext, containerRef, setNumPages, setPage, startPage, missing }: {
  docId: number; ext: string; containerRef: React.RefObject<HTMLDivElement>; setNumPages: (n: number) => void; setPage: (n: number) => void; startPage: number; missing: boolean;
}) {
  const [pages, setPages] = useState<{ page_index: number; label: string | null; text: string }[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    (async () => {
      const all: any[] = [];
      for (;;) {
        const part = await api.get<any[]>(`/documents/${docId}/text`, { from: all.length ? all[all.length - 1].page_index + 1 : 0, limit: 500 });
        all.push(...part);
        if (part.length < 500) break;
      }
      if (!live) return;
      setPages(all);
      setNumPages(all.length);
    })().catch((e) => live && setErr(e.message));
    return () => { live = false; };
  }, [docId, setNumPages]);
  useEffect(() => {
    if (pages && startPage > 1) containerRef.current?.querySelector(`.page[data-page-number="${startPage}"]`)?.scrollIntoView();
    // eslint-disable-next-line
  }, [pages]);
  const onScroll = () => {
    const c = containerRef.current;
    if (!c) return;
    const top = c.getBoundingClientRect().top + 60;
    for (const el of Array.from(c.querySelectorAll<HTMLElement>(".page[data-page-number]"))) {
      if (el.getBoundingClientRect().bottom > top) { setPage(Number(el.dataset.pageNumber)); break; }
    }
  };
  return (
    <div ref={containerRef} className="absolute inset-0 overflow-auto bg-paper" onScroll={onScroll}>
      <div className="mx-auto px-10 py-8" style={{ maxWidth: "76ch" }}>
        <div className="text-muted text-[12px] mb-6 font-sans">{missing ? "Original file not available. Showing the text that was indexed earlier." : `Text extracted from the .${ext} file. Layout and images are in the original; use Open original to see them.`}</div>
        {err && <ErrorNote text={err} />}
        {pages && pages.length === 0 && <Empty title="No text was extracted from this file">Use Open original to view it in its own application.</Empty>}
        {pages?.map((p) => (
          <section key={p.page_index} className="page relative mb-8" data-page-number={p.page_index + 1}>
            {pages.length > 1 && <div className="label border-b border-line pb-1 mb-3">Section {p.page_index + 1}{p.label ? ` · ${p.label}` : ""}</div>}
            {ext === "md" || ext === "markdown" ? <Markdown source={p.text} /> : <div className="prose-dr whitespace-pre-wrap">{p.text}</div>}
          </section>
        ))}
      </div>
    </div>
  );
}

// ---------- right panel: annotations

/** A page comment that is being written, per document, so that a look at another tab does not throw it away. */
const commentDrafts = new Map<number, string>();

// The three small fields of an annotation save by themselves (ui.tsx, useFieldSave): when left, after a pause in
// typing, and when the window is hidden or closed. An answer from the server never replaces what is being typed.
function AnnComment({ a, patch }: { a: Annotation; patch: (id: number, b: Record<string, unknown>) => Promise<void> }) {
  const f = useFieldSave(a.comment, (v) => patch(a.id, { comment: v }));
  return <AutoTextarea className={"input mt-2 text-[12.5px]" + (f.bad ? UNSAVED_CLS : "")} placeholder="My comment" aria-label="My comment" {...f.props} />;
}
function AnnPrinted({ a, patch }: { a: Annotation; patch: (id: number, b: Record<string, unknown>) => Promise<void> }) {
  const f = useFieldSave(a.printed_page || "", (v) => patch(a.id, { printed_page: v.trim() || null, printed_verified: false }));
  return <input className={"input h-6 w-16 mono" + (f.bad ? UNSAVED_CLS : "")} aria-label="Printed page number" placeholder="—" {...f.props}
    onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); e.stopPropagation(); }} />;
}
function BookmarkLabel({ a, patch }: { a: Annotation; patch: (id: number, b: Record<string, unknown>) => Promise<void> }) {
  const f = useFieldSave(a.comment, (v) => patch(a.id, { comment: v }));
  return <input className={"input h-6 w-[45%]" + (f.bad ? UNSAVED_CLS : "")} placeholder="Label" aria-label="Bookmark label" {...f.props} />;
}

function AnnPanel({ anns, active, doc, page, isPdf, isImage, go, patch, remove, create, toast }: {
  anns: Annotation[]; active: number | null; doc: DocFull; page: number; isPdf: boolean; isImage: boolean; go: (a: Annotation) => void;
  patch: (id: number, b: Record<string, unknown>) => Promise<void>; remove: (a: Annotation) => void; create: (b: any) => Promise<Annotation | null>; toast: (t: string, k?: any) => void;
}) {
  const { fail } = useApp();
  const [filter, setFilter] = useState<"all" | AnnKind>("all");
  const [comment, setCommentState] = useState(() => commentDrafts.get(doc.id) || "");
  const setComment = (t: string) => { setCommentState(t); if (t) commentDrafts.set(doc.id, t); else commentDrafts.delete(doc.id); };
  const [adding, setAdding] = useState(false);
  const addComment = async () => {
    if (!comment.trim() || adding) return;
    setAdding(true);
    const a = await create({ kind: "note", page_index: page - 1, text: comment.trim() });
    setAdding(false);
    if (a) setComment("");                      // on failure the text stays in the box
  };
  const ref = useRef<HTMLDivElement>(null);
  const list = useMemo(() => anns.filter((a) => a.kind !== "bookmark" && (filter === "all" || a.kind === filter)), [anns, filter]);
  useEffect(() => { if (active) ref.current?.querySelector(`[data-card="${active}"]`)?.scrollIntoView({ block: "nearest" }); }, [active, list.length]);
  const pageWord = isPdf ? "PDF page" : "section";
  const where = (i: number) => (isImage ? "Image" : `${isPdf ? "PDF p." : "Section"} ${i + 1}`);
  return (
    <>
      <div className="p-3 border-b border-line shrink-0">
        <div className="flex gap-1.5">
          <AutoTextarea className="input flex-1" placeholder={isImage ? "Comment on this image" : `Comment on ${pageWord} ${page}`} aria-label="Page comment" value={comment} onChange={(e) => setComment(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) addComment(); }} />
          <button className="btn" disabled={!comment.trim() || adding} onClick={addComment}>Add</button>
        </div>
        {comment.trim() && <div className="mono text-muted text-[10.5px] mt-1">Will be attached to {isImage ? "this image" : `${pageWord} ${page}`}, the place shown now.</div>}
        <div className="flex items-center gap-2 mt-2">
          <select className="input w-auto h-6" aria-label="Filter annotations" value={filter} onChange={(e) => setFilter(e.target.value as any)}>
            <option value="all">All kinds</option><option value="highlight">Highlights</option><option value="quote">Quotations</option><option value="note">Comments</option><option value="region">Captured regions</option>
          </select>
          <div className="flex-1" />
          <a className="label hover:text-ink" href={`/api/export/annotations?format=md&doc_id=${doc.id}`} download>Export</a>
        </div>
      </div>
      <div ref={ref} className="flex-1 overflow-auto">
        {list.length === 0 && <p className="p-4 text-muted">{isPdf ? "Select text on the page to highlight it or save it as a quotation. Use the crop button to capture a drawing or diagram." : isImage ? "Use the crop button in the toolbar to capture a part of this image, or add a comment above." : "Select text to save a quotation, or add a comment above."}</p>}
        {list.map((a) => (
          <div key={a.id} data-card={a.id} className={"px-3 py-3 border-b border-line " + (active === a.id ? "bg-wash" : "")}>
            <div className="flex items-center gap-2 mb-1.5">
              <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: a.kind === "highlight" ? `var(--hl-${a.color || "yellow"})` : a.kind === "quote" ? "var(--accent2)" : a.kind === "region" ? "transparent" : "var(--muted)", border: a.kind === "region" ? "1.5px solid var(--accent2)" : "none" }} />
              <button className="mono hover:text-accent" onClick={() => go(a)} title="Go to this place in the document">{where(a.page_index)}</button>
              <span className="label">{a.kind === "note" ? "comment" : a.kind}</span>
              <div className="flex-1" />
              <Menu className="text-muted hover:text-ink px-1" align="right" title="Annotation actions" button={<Icon name="more" />} items={[
                ...(a.text && a.kind !== "note" ? [{ label: "Copy with citation", onClick: () => copyCitation({ annotation_ids: [a.id] }, toast, fail) },
                  { label: "Copy citation only", onClick: () => copyCitation({ annotation_ids: [a.id], format: "citation" as const }, toast, fail) }] : []),
                ...(a.kind === "highlight" ? [{ label: "Turn into saved quotation", onClick: () => patch(a.id, { kind: "quote" }) }, ...COLORS.map((c) => ({ label: `Colour: ${c}`, checked: (a.color || "yellow") === c, onClick: () => patch(a.id, { color: c }) }))] : []),
                ...(a.kind === "quote" && a.rects.length ? [{ label: "Turn into plain highlight", onClick: () => patch(a.id, { kind: "highlight" }) }] : []),
                { sep: true, label: "" },
                { label: "Delete", danger: true, onClick: () => remove(a) },
              ]} />
            </div>
            {a.image && <button onClick={() => go(a)} className="block mb-1.5"><img src={a.image} alt="Captured region" className="max-w-full max-h-56 border border-line" /></button>}
            {a.text && (a.kind === "note"
              ? <p className="text-[13px] whitespace-pre-wrap">{a.text}</p>
              : <blockquote className="font-serif text-[13.5px] leading-snug cursor-pointer" onClick={() => go(a)}>{a.kind === "quote" ? `“${a.text}”` : a.text}</blockquote>)}
            {(a.check?.state === "other_page" || a.check?.state === "not_found") && (
              <div data-quote-check={a.check.state} className="mt-1.5 text-[12px] text-accent2 flex items-start gap-1.5"><Icon name="warn" size={12} className="mt-0.5 shrink-0" /><span>{checkWords(a.check, doc.ext)}</span></div>
            )}
            {a.kind !== "note" && <AnnComment a={a} patch={patch} />}
            {isPdf && (
              <div className="flex items-center gap-2 mt-2 mono text-muted">
                <span>printed p.</span>
                <AnnPrinted a={a} patch={patch} />
                <label className={"flex items-center gap-1 " + (a.printed_verified ? "text-accent" : a.printed_page ? "text-accent2" : "")} title="Tick after checking the number printed on the page itself">
                  <input type="checkbox" disabled={!a.printed_page} checked={!!a.printed_verified} onChange={(e) => patch(a.id, { printed_verified: e.target.checked })} />
                  {a.printed_verified ? "verified" : "unverified"}
                </label>
              </div>
            )}
          </div>
        ))}
      </div>
    </>
  );
}

// ---------- right panel: research notes linked to this document

function NotesPanel({ doc, page, isPdf, go }: { doc: DocFull; page: number; isPdf: boolean; go: (n: number) => void }) {
  const { fail } = useApp();
  const { data, reload } = useLoad<NoteRow[]>(() => api.get("/notes", { doc_id: doc.id, limit: 100000 }), [doc.id]);
  const [open, setOpen] = useState<Note | null>(null);
  const place = (i: number, long = true) => pagePlace({ page_index: i, doc_ext: doc.ext }, long);
  const add = async () => {
    try {
      const n = await api.post<Note>("/notes", { title: `${cite(doc) || docTitle(doc)}, ${place(page - 1, false)}`, kind: "reading", doc_id: doc.id, page_index: page - 1, projects: doc.projects });
      setOpen(n); reload();
    } catch (e) { fail(e); }
  };
  if (open) return <InlineNote key={open.id} note={open} place={place} go={go} close={() => { setOpen(null); reload(); }} onSaved={reload} />;
  return (
    <div className="flex-1 overflow-auto">
      <div className="p-3 border-b border-line"><button className="btn w-full justify-center" onClick={add}><Icon name="plus" size={12} /> New note on {place(page - 1)}</button></div>
      {data && data.length === 0 && <p className="p-4 text-muted">Notes written here stay linked to this document and page, and also appear in Research Notes.</p>}
      {data?.map((n) => (
        <button key={n.id} className="block w-full text-left px-3 py-2.5 border-b border-line hover:bg-wash" onClick={() => api.get<Note>("/notes/" + n.id).then(setOpen).catch(fail)}>
          <div className="font-serif text-[14px] truncate">{n.title || "Untitled note"}</div>
          <div className="text-muted text-[12px] line-clamp-2">{n.excerpt}</div>
          <div className="mono text-muted mt-1">{n.page_index != null ? `${place(n.page_index, false)} · ` : ""}{fmtDate(n.updated_at)}</div>
        </button>
      ))}
    </div>
  );
}

/** One note, edited next to the document. Saving works as in Research Notes (autosave.tsx, same browser copy). */
function InlineNote({ note, place, go, close, onSaved }: { note: Note; place: (i: number, long?: boolean) => string; go: (n: number) => void; close: () => void; onSaved: () => void }) {
  const [title, setTitle] = useState(note.title);
  const [body, setBody] = useState(note.body);
  const [base] = useState({ title: note.title, body: note.body });
  const value = useMemo(() => ({ title, body }), [title, body]);
  const auto = useAutosave(`note:${note.id}`, value, base, async (v) => { await api.patch("/notes/" + note.id, { title: v.title, body: v.body }); onSaved(); },
    { label: "Note \u201c" + (title || "Untitled note") + "\u201d", ms: 700 });
  return (
    <div className="flex-1 flex flex-col min-h-0" data-note-inline={note.id}>
      <div className="flex items-center gap-2 px-3 h-9 border-b border-line shrink-0">
        <button className="btn-ghost" onClick={close}><Icon name="chevL" size={10} /> Notes</button>
        <div className="flex-1" />
        <SaveLabel a={auto} />
        <a className="label hover:text-ink" href={href("notes/" + note.id)}>Open in Notes →</a>
      </div>
      <RecoveredBar a={auto} onRestore={(v) => { setTitle(v.title); setBody(v.body); }} describe={(v) => `(${v.body.length} characters)`} />
      <input className="px-3 pt-3 pb-1 bg-transparent font-serif text-[16px] focus:outline-none" aria-label="Note title" value={title} onChange={(e) => setTitle(e.target.value)} />
      {note.page_index != null && <button className="mx-3 mb-2 mono text-muted text-left hover:text-accent" onClick={() => go(note.page_index! + 1)}>{KIND_LABEL[note.kind]} · linked to {place(note.page_index)}</button>}
      <textarea className="flex-1 mx-3 mb-3 p-2 border border-line bg-paper font-serif text-[14px] leading-relaxed resize-none focus:outline-none focus:border-accent" aria-label="Note text" placeholder="Write in Markdown" value={body} onChange={(e) => setBody(e.target.value)} />
    </div>
  );
}
