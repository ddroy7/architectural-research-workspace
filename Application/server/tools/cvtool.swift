// cvtool: the CV & Resume Builder's macOS helper. Built once with swiftc, like pftool.
//
//   cvtool pdf   < {"html": "/path/doc.html", "out": "/path/doc.pdf", "timeout": 30}
//       Loads the HTML in WebKit (the engine of Safari), waits until the page's own paginator sets
//       window.__cvReady, then makes one PDF page per element ".cv-page" (exact paper size, text kept as text,
//       fonts embedded by WebKit), adds a link annotation for every <a href> inside a page and writes `out`.
//       Answer: {"ok": true, "pages": n, "report": <window.__cvReport>, "links": n}
//   cvtool text  < {"pdf": "/path/doc.pdf"}
//       Text of every page as PDFKit reads it (used for the ATS check), and the fonts of the file.
//   cvtool png   < {"pdf": "...", "page": 0, "dpi": 110, "out": "/path/p.png"}
//
// Reads only the HTML it is given and writes only `out`. Never opens the user's original files.
import Foundation
import AppKit
import WebKit
import PDFKit

func reply(_ o: Any) {
    let d = try! JSONSerialization.data(withJSONObject: o, options: [])
    FileHandle.standardOutput.write(d)
    exit(0)
}
func fail(_ m: String) -> Never { reply(["error": m]); exit(0) }

let args = CommandLine.arguments
guard args.count >= 2 else { fail("usage: cvtool pdf|text|png < json") }
let input = FileHandle.standardInput.readDataToEndOfFile()
let req = (try? JSONSerialization.jsonObject(with: input)) as? [String: Any] ?? [:]
func str(_ k: String) -> String { req[k] as? String ?? "" }
func num(_ k: String, _ d: Double) -> Double { (req[k] as? NSNumber)?.doubleValue ?? d }

switch args[1] {
case "text":
    guard let doc = PDFDocument(url: URL(fileURLWithPath: str("pdf"))) else { fail("cannot open pdf") }
    var pages: [String] = []
    var sizes: [[Double]] = []
    var links: [[String: Any]] = []
    for i in 0..<doc.pageCount {
        let p = doc.page(at: i)!
        pages.append(p.string ?? "")
        let b = p.bounds(for: .mediaBox)
        sizes.append([Double(b.width), Double(b.height)])
        for a in p.annotations where a.type == "Link" {
            links.append(["page": i, "url": a.url?.absoluteString ?? "", "rect": [a.bounds.origin.x, a.bounds.origin.y, a.bounds.width, a.bounds.height]])
        }
    }
    reply(["pages": pages, "sizes": sizes, "links": links])

case "png":
    guard let doc = PDFDocument(url: URL(fileURLWithPath: str("pdf"))), let page = doc.page(at: Int(num("page", 0))) else { fail("cannot open pdf") }
    let dpi = num("dpi", 110)
    let b = page.bounds(for: .mediaBox)
    let W = Int(Double(b.width) * dpi / 72), H = Int(Double(b.height) * dpi / 72)
    let cs = CGColorSpaceCreateDeviceRGB()
    guard let ctx = CGContext(data: nil, width: W, height: H, bitsPerComponent: 8, bytesPerRow: 0, space: cs,
                              bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { fail("no context") }
    ctx.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
    ctx.fill(CGRect(x: 0, y: 0, width: W, height: H))
    ctx.scaleBy(x: CGFloat(dpi / 72), y: CGFloat(dpi / 72))
    page.draw(with: .mediaBox, to: ctx)
    guard let img = ctx.makeImage() else { fail("no image") }
    let rep = NSBitmapImageRep(cgImage: img)
    guard let data = rep.representation(using: .png, properties: [:]) else { fail("no png") }
    try? data.write(to: URL(fileURLWithPath: str("out")))
    reply(["ok": true, "width": W, "height": H])

case "ink":
    // Where something is printed on each page (mm from the top left): margins and how full a page is.
    guard let doc = PDFDocument(url: URL(fileURLWithPath: str("pdf"))) else { fail("cannot open pdf") }
    let dpi = num("dpi", 72)
    var pages: [[String: Any]] = []
    for i in 0..<doc.pageCount {
        let pg = doc.page(at: i)!
        let b = pg.bounds(for: .mediaBox)
        let W = Int(Double(b.width) * dpi / 72), H = Int(Double(b.height) * dpi / 72)
        guard let ctx = CGContext(data: nil, width: W, height: H, bitsPerComponent: 8, bytesPerRow: W * 4, space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { fail("no context") }
        ctx.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1)); ctx.fill(CGRect(x: 0, y: 0, width: W, height: H))
        ctx.scaleBy(x: CGFloat(dpi / 72), y: CGFloat(dpi / 72)); pg.draw(with: .mediaBox, to: ctx)
        let px = ctx.data!.assumingMemoryBound(to: UInt8.self)
        var x0 = W, y0 = H, x1 = -1, y1 = -1
        for y in 0..<H { for x in 0..<W {
            let o = (y * W + x) * 4
            if (Int(px[o]) + Int(px[o + 1]) + Int(px[o + 2])) / 3 < 200 { if x < x0 { x0 = x }; if x > x1 { x1 = x }; if y < y0 { y0 = y }; if y > y1 { y1 = y } }
        } }
        let k = 25.4 / dpi
        pages.append(x1 < 0 ? ["empty": true, "w_mm": Double(W) * k, "h_mm": Double(H) * k] :
                     ["left": Double(x0) * k, "top": Double(y0) * k, "right": Double(W - 1 - x1) * k, "bottom": Double(H - 1 - y1) * k,
                      "w_mm": Double(W) * k, "h_mm": Double(H) * k])
    }
    reply(["pages": pages])

case "diff":
    // Two PDF pages rendered at the same resolution; counts pixels that differ and writes a picture: page A in grey,
    // differences in red (only in A) and blue (only in B). Used to compare generated CVs with the user's own PDFs.
    func render(_ path: String, _ page: Int, _ dpi: Double) -> (CGContext, Int, Int)? {
        guard let doc = PDFDocument(url: URL(fileURLWithPath: path)), let pg = doc.page(at: page) else { return nil }
        let b = pg.bounds(for: .mediaBox)
        let W = Int((Double(b.width) * dpi / 72).rounded()), H = Int((Double(b.height) * dpi / 72).rounded())
        guard let ctx = CGContext(data: nil, width: W, height: H, bitsPerComponent: 8, bytesPerRow: W * 4, space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        ctx.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1)); ctx.fill(CGRect(x: 0, y: 0, width: W, height: H))
        ctx.scaleBy(x: CGFloat(dpi / 72), y: CGFloat(dpi / 72)); pg.draw(with: .mediaBox, to: ctx)
        return (ctx, W, H)
    }
    let dpi = num("dpi", 100)
    guard let (ca, W, H) = render(str("a"), Int(num("page_a", 0)), dpi), let (cb, W2, H2) = render(str("b"), Int(num("page_b", 0)), dpi) else { fail("cannot render") }
    if W != W2 || H != H2 { reply(["error": "different page sizes", "a": [W, H], "b": [W2, H2]]) }
    let pa = ca.data!.assumingMemoryBound(to: UInt8.self), pb = cb.data!.assumingMemoryBound(to: UInt8.self)
    let tol = Int(num("tolerance", 40))
    var n = 0, ink = 0
    var rows = [Int](repeating: 0, count: H)
    guard let out = CGContext(data: nil, width: W, height: H, bitsPerComponent: 8, bytesPerRow: W * 4, space: CGColorSpaceCreateDeviceRGB(),
                              bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { fail("no context") }
    let po = out.data!.assumingMemoryBound(to: UInt8.self)
    for i in 0..<(W * H) {
        let o = i * 4
        let la = (Int(pa[o]) + Int(pa[o + 1]) + Int(pa[o + 2])) / 3, lb = (Int(pb[o]) + Int(pb[o + 1]) + Int(pb[o + 2])) / 3
        if la < 200 || lb < 200 { ink += 1 }
        let g = UInt8(255 - (255 - la) / 3)
        po[o] = g; po[o + 1] = g; po[o + 2] = g; po[o + 3] = 255
        if abs(la - lb) > tol {
            n += 1; rows[i / W] += 1
            if la < lb { po[o] = 220; po[o + 1] = 30; po[o + 2] = 30 } else { po[o] = 30; po[o + 1] = 80; po[o + 2] = 220 }
        }
    }
    if !str("out").isEmpty, let img = out.makeImage(), let data = NSBitmapImageRep(cgImage: img).representation(using: .png, properties: [:]) {
        try? data.write(to: URL(fileURLWithPath: str("out")))
    }
    var bands: [[Double]] = []
    var y = 0
    while y < H { if rows[y] > 0 { let y0 = y; while y < H && rows[y] > 0 { y += 1 }; bands.append([Double(y0) * 25.4 / dpi, Double(y) * 25.4 / dpi]) } else { y += 1 } }
    reply(["pixels": W * H, "ink": ink, "differ": n, "differ_of_ink": ink > 0 ? Double(n) / Double(ink) : 0, "bands_mm": Array(bands.prefix(40))])

case "pdf":
    break

default:
    fail("unknown command")
}

// ---------------------------------------------------------------- HTML to PDF with WebKit

let app = NSApplication.shared
app.setActivationPolicy(.prohibited)

final class Job: NSObject, WKNavigationDelegate {
    let web: WKWebView
    let out: String
    var started = Date()
    let timeout: Double

    init(html: String, out: String, timeout: Double) {
        let cfg = WKWebViewConfiguration()
        cfg.suppressesIncrementalRendering = true
        web = WKWebView(frame: NSRect(x: 0, y: 0, width: 1200, height: 1600), configuration: cfg)
        self.out = out
        self.timeout = timeout
        super.init()
        web.navigationDelegate = self
        // CSS has 96 px per inch, PDF 72 points: draw the view at 0.75 so one CSS inch is one PDF inch.
        web.pageZoom = 0.75
        let url = URL(fileURLWithPath: html)
        web.loadFileURL(url, allowingReadAccessTo: url.deletingLastPathComponent())
    }

    func webView(_ w: WKWebView, didFinish n: WKNavigation!) { poll() }
    func webView(_ w: WKWebView, didFail n: WKNavigation!, withError e: Error) { fail("load: \(e.localizedDescription)") }
    func webView(_ w: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) { fail("load: \(e.localizedDescription)") }

    func poll() {
        web.evaluateJavaScript("window.__cvReady === true") { r, _ in
            if (r as? Bool) == true { self.measure() }
            else if Date().timeIntervalSince(self.started) > self.timeout { fail("the page did not finish its layout in time") }
            else { DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) { self.poll() } }
        }
    }

    // Page rectangles and link rectangles in CSS pixels (1 px = 0.75 pt).
    func measure() {
        let js = """
        (function(){
          var pages = Array.prototype.slice.call(document.querySelectorAll('.cv-page'));
          var sx = window.scrollX, sy = window.scrollY;
          var out = pages.map(function(p){
            var r = p.getBoundingClientRect();
            var links = Array.prototype.slice.call(p.querySelectorAll('a[href]')).map(function(a){
              var rs = Array.prototype.slice.call(a.getClientRects()).map(function(q){ return [q.left - r.left, q.top - r.top, q.width, q.height]; });
              return {href: a.href, rects: rs};
            });
            return {x: r.left + sx, y: r.top + sy, w: r.width, h: r.height, links: links};
          });
          return JSON.stringify({pages: out, report: window.__cvReport || null, docH: document.documentElement.scrollHeight, docW: document.documentElement.scrollWidth});
        })()
        """
        web.evaluateJavaScript(js) { r, e in
            guard let s = r as? String, let d = s.data(using: .utf8),
                  let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
                  let pages = o["pages"] as? [[String: Any]], !pages.isEmpty else { fail("no pages in the document: \(String(describing: e))") }
            let W = (o["docW"] as? NSNumber)?.doubleValue ?? 1200
            let H = (o["docH"] as? NSNumber)?.doubleValue ?? 1600
            self.web.frame = NSRect(x: 0, y: 0, width: max(W * 0.75, 100), height: max(H * 0.75, 100))
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { self.render(pages, o["report"] ?? NSNull(), 0, PDFDocument()) }
        }
    }

    func render(_ pages: [[String: Any]], _ report: Any, _ i: Int, _ doc: PDFDocument) {
        if i >= pages.count { finish(doc, report, pages); return }
        let p = pages[i]
        func n(_ k: String) -> CGFloat { CGFloat((p[k] as? NSNumber)?.doubleValue ?? 0) * 0.75 }
        let cfg = WKPDFConfiguration()
        cfg.rect = CGRect(x: n("x"), y: n("y"), width: n("w"), height: n("h"))
        web.createPDF(configuration: cfg) { res in
            switch res {
            case .failure(let e): fail("pdf: \(e.localizedDescription)")
            case .success(let data):
                guard let one = PDFDocument(data: data), let page = one.page(at: 0) else { fail("pdf page \(i) empty") }
                // Links: rectangles measured in the page, converted to PDF points (origin bottom left).
                let b = page.bounds(for: .mediaBox)
                let sx = b.width / n("w"), sy = b.height / n("h")
                for l in (p["links"] as? [[String: Any]] ?? []) {
                    guard let href = l["href"] as? String, let url = URL(string: href) else { continue }
                    for r in (l["rects"] as? [[NSNumber]] ?? []) where r.count == 4 {
                        let x = CGFloat(r[0].doubleValue) * 0.75 * sx, y = CGFloat(r[1].doubleValue) * 0.75 * sy
                        let w = CGFloat(r[2].doubleValue) * 0.75 * sx, h = CGFloat(r[3].doubleValue) * 0.75 * sy
                        let rect = CGRect(x: b.minX + x, y: b.maxY - y - h, width: w, height: h)
                        // createPDF may already carry this link; add ours only when none covers the place.
                        if page.annotations.contains(where: { $0.type == "Link" && $0.bounds.intersects(rect) }) { continue }
                        let a = PDFAnnotation(bounds: rect, forType: .link, withProperties: nil)
                        a.url = url
                        a.border = PDFBorder()
                        a.border?.lineWidth = 0
                        page.addAnnotation(a)
                    }
                }
                doc.insert(page, at: doc.pageCount)
                self.render(pages, report, i + 1, doc)
            }
        }
    }

    func finish(_ doc: PDFDocument, _ report: Any, _ pages: [[String: Any]]) {
        var links = 0
        for i in 0..<doc.pageCount { links += doc.page(at: i)!.annotations.filter { $0.type == "Link" }.count }
        let title = (req["title"] as? String) ?? ""
        var attrs: [PDFDocumentAttribute: Any] = [.creatorAttribute: "Research Workspace, CV & Resume Builder"]
        if !title.isEmpty { attrs[.titleAttribute] = title }
        if let a = req["author"] as? String, !a.isEmpty { attrs[.authorAttribute] = a }
        doc.documentAttributes = attrs
        guard doc.write(to: URL(fileURLWithPath: out)) else { fail("cannot write \(out)") }
        reply(["ok": true, "pages": doc.pageCount, "links": links, "report": report])
    }
}

let job = Job(html: str("html"), out: str("out"), timeout: num("timeout", 30))
DispatchQueue.main.asyncAfter(deadline: .now() + num("timeout", 30) + 5) { fail("timeout") }
app.run()
