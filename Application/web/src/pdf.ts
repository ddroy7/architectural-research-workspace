// PDF.js setup shared by the reader and the library gallery. Everything is served locally (offline).
import * as pdfjs from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;

export { pdfjs };
export const PDF_OPTS = {
  cMapUrl: "/pdfjs/cmaps/",
  cMapPacked: true,
  standardFontDataUrl: "/pdfjs/standard_fonts/",
  withCredentials: true,
};
export const fileUrl = (docId: number) => `/api/documents/${docId}/file`;

// ---- first-page previews for the gallery: rendered one at a time, kept in memory for the session
const covers = new Map<number, string | null>();
let chain: Promise<unknown> = Promise.resolve();

export function cover(docId: number, width = 360): Promise<string | null> {
  if (covers.has(docId)) return Promise.resolve(covers.get(docId)!);
  const job = chain.then(async () => {
    if (covers.has(docId)) return covers.get(docId)!;
    let url: string | null = null;
    const task = pdfjs.getDocument({ url: fileUrl(docId), ...PDF_OPTS, disableAutoFetch: true, disableStream: true });
    try {
      const pdf = await task.promise;
      const page = await pdf.getPage(1);
      const base = page.getViewport({ scale: 1 });
      const vp = page.getViewport({ scale: width / base.width });
      const canvas = document.createElement("canvas");
      canvas.width = Math.ceil(vp.width);
      canvas.height = Math.ceil(vp.height);
      await page.render({ canvasContext: canvas.getContext("2d")!, viewport: vp }).promise;
      url = canvas.toDataURL("image/jpeg", 0.8);
    } catch {
      url = null;
    } finally {
      task.destroy().catch(() => {});
    }
    covers.set(docId, url);
    return url;
  });
  chain = job.catch(() => {});
  return job;
}
