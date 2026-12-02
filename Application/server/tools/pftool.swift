// Portfolio Studio helper: uses macOS's own PDF and text engines (PDFKit, Core Graphics, Core Text, ImageIO).
// Built once with Apple's Swift compiler, like pdftext.swift. Reads a JSON request on standard
// input and prints a JSON answer. Never changes an input file; writes only the output path it is given.
//
//   pftool fonts                    installed fonts: [{postscript, family, style}]
//   pftool measure                  {font, size_pt, texts:[...]}            -> {widths_mm:[...], font_used}
//   pftool overlay                  {out, pages:[{w_mm, h_mm, ops:[...]}]}  -> {ok, substituted:[...]}
//   pftool render                   {pdf, page, dpi, out}                   -> {ok, width, height}
//   pftool diff                     {a, b, page_a, page_b, dpi, masks:[[x,y,w,h] mm], tolerance}
//   pftool corners                  {pdf, strip_mm}                         -> {pages:[{top, bottom}]}
//   pftool blank                    {pdf}                                    -> {blank:[page indexes]}
//   pftool compress                 {in, out, mode: jpeg|screen}            -> {ok, size}
//   pftool jpeg                     {raw, width, height, components: 1|3, out, quality, max_px} -> {width, height, size}
//                                   encodes raw 8-bit samples as JPEG without colour conversion, optionally downsampled
//   pftool imageuse                 {pdf} -> {pages:[{page, uses:[{chain:[names], w_pt, h_pt}]}]}
//                                   the size at which every image XObject is drawn (forms followed, CTM tracked)
//   pftool images                   {jobs:[{src, kind: raw|jpeg, width, height, components, analyse,
//                                   outs:[{out, quality, w, h, format: jpeg|raw, ycck, chroma}]}]} -> {results:[{components, width, height, analysis, outs:[{size, width, height}]}]}
//                                   decodes once, resamples each channel separately (vImage, no colour management, so
//                                   CMYK stays CMYK with the same numbers) and writes JPEGs; analyse = flat-colour share
//
// Overlay operations (millimetres from the top left of the page):
//   {op:"rect", x, y, w, h, fill, opacity}
//   {op:"path", d:"M x,y L x,y C x1,y1 x2,y2 x,y", stroke, width, opacity}
//   {op:"circle", cx, cy, r, stroke, width, fill}
//   {op:"text", x, y (baseline), text, font, size_pt, fill, opacity, anchor: start|middle|end, tracking_mm}
//   {op:"image", path, x, y, w, h, fit: fill|fit}
//   {op:"pdfpage", path, page, x, y, w, h}     a page of another PDF, scaled into the box (vector)
//   {op:"link", ...} is ignored here (links are added by the Python side)
import Foundation
import AppKit
import PDFKit
import Quartz
import CoreGraphics
import CoreText
import ImageIO
import UniformTypeIdentifiers
import Accelerate

let MM = 72.0 / 25.4

func reply(_ o: Any) {
    let d = (try? JSONSerialization.data(withJSONObject: o, options: [])) ?? Data("{}".utf8)
    FileHandle.standardOutput.write(d)
    exit(0)
}
func fail(_ m: String) -> Never { reply(["error": m]); exit(0) }

let input = FileHandle.standardInput.readDataToEndOfFile()
let req = (try? JSONSerialization.jsonObject(with: input.isEmpty ? Data("{}".utf8) : input)) as? [String: Any] ?? [:]
let cmd = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : ""

func num(_ v: Any?, _ d: Double = 0) -> Double { (v as? NSNumber)?.doubleValue ?? d }
func str(_ v: Any?, _ d: String = "") -> String { v as? String ?? d }

func color(_ hex: String, _ alpha: Double = 1) -> CGColor {
    var h = hex.trimmingCharacters(in: .whitespaces)
    if h.hasPrefix("#") { h.removeFirst() }
    var v: UInt64 = 0
    Scanner(string: h).scanHexInt64(&v)
    return CGColor(srgbRed: CGFloat((v >> 16) & 255) / 255, green: CGFloat((v >> 8) & 255) / 255, blue: CGFloat(v & 255) / 255, alpha: CGFloat(alpha))
}

var substituted = Set<String>()
func font(_ name: String, _ size: Double) -> CTFont {
    let f = CTFontCreateWithName(name as CFString, CGFloat(size), nil)
    let used = CTFontCopyPostScriptName(f) as String
    if used != name { substituted.insert(name + " -> " + used) }
    return f
}

func line(_ text: String, _ f: CTFont, _ fill: CGColor, _ trackingPt: Double) -> CTLine {
    var attrs: [NSAttributedString.Key: Any] = [NSAttributedString.Key(kCTFontAttributeName as String): f,
                                                NSAttributedString.Key(kCTForegroundColorAttributeName as String): fill,
                                                // no "fi"/"ffi" ligatures: a PDF's text must search and copy as written
                                                NSAttributedString.Key(kCTLigatureAttributeName as String): 0]
    if trackingPt != 0 { attrs[NSAttributedString.Key(kCTKernAttributeName as String)] = trackingPt }
    return CTLineCreateWithAttributedString(NSAttributedString(string: text, attributes: attrs))
}

func width(_ l: CTLine) -> Double { Double(CTLineGetTypographicBounds(l, nil, nil, nil)) }

// ---------------------------------------------------------------- path data "M x,y L x,y C ..."
func parsePath(_ d: String, _ toPt: (Double, Double) -> CGPoint) -> CGPath {
    let p = CGMutablePath()
    let scanner = Scanner(string: d.replacingOccurrences(of: ",", with: " "))
    scanner.charactersToBeSkipped = .whitespaces
    var cmdChar = "M"
    func n() -> Double { var v: Double = 0; _ = scanner.scanDouble(&v); return v }
    while !scanner.isAtEnd {
        if let c = scanner.scanCharacters(from: CharacterSet(charactersIn: "MLCZmlcz")) { cmdChar = String(c.last!) }
        switch cmdChar {
        case "M": p.move(to: toPt(n(), n()))
        case "L": p.addLine(to: toPt(n(), n()))
        case "C":
            let a = toPt(n(), n()), b = toPt(n(), n()), e = toPt(n(), n())
            p.addCurve(to: e, control1: a, control2: b)
        case "Z", "z": p.closeSubpath(); cmdChar = "M"
        default: _ = scanner.scanCharacter()
        }
    }
    return p
}

// ---------------------------------------------------------------- rendering a PDF page into a bitmap
func renderPage(_ path: String, _ index: Int, _ dpi: Double, clear: Bool = false) -> (CGContext, Int, Int)? {
    guard let doc = CGPDFDocument(URL(fileURLWithPath: path) as CFURL), let page = doc.page(at: index + 1) else { return nil }
    let box = page.getBoxRect(.mediaBox)
    let rot = page.rotationAngle
    var w = box.width, h = box.height
    if rot % 180 != 0 { swap(&w, &h) }
    let s = dpi / 72.0
    let W = Int((w * s).rounded()), H = Int((h * s).rounded())
    guard let ctx = CGContext(data: nil, width: W, height: H, bitsPerComponent: 8, bytesPerRow: W * 4,
                              space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
    if !clear {
        ctx.setFillColor(CGColor(srgbRed: 1, green: 1, blue: 1, alpha: 1))
        ctx.fill(CGRect(x: 0, y: 0, width: W, height: H))
    }
    ctx.interpolationQuality = .high
    // getDrawingTransform only ever scales down, so scale first and let it map the box at 1:1 (rotation, origin)
    ctx.scaleBy(x: CGFloat(W) / w, y: CGFloat(H) / h)
    let t = page.getDrawingTransform(.mediaBox, rect: CGRect(x: 0, y: 0, width: w, height: h), rotate: 0, preserveAspectRatio: true)
    ctx.concatenate(t)
    ctx.drawPDFPage(page)
    return (ctx, W, H)
}

switch cmd {
case "fonts":
    let names = (CTFontManagerCopyAvailablePostScriptNames() as? [String]) ?? []
    var out: [[String: String]] = []
    for n in names.sorted() {
        let f = CTFontCreateWithName(n as CFString, 12, nil)
        out.append(["postscript": n, "family": CTFontCopyFamilyName(f) as String,
                    "style": (CTFontCopyName(f, kCTFontStyleNameKey) as String?) ?? ""])
    }
    reply(["fonts": out])

case "measure":
    let f = font(str(req["font"], "HelveticaNeue"), num(req["size_pt"], 10))
    let texts = req["texts"] as? [String] ?? []
    let fill = color("#000000")
    reply(["widths_mm": texts.map { width(line($0, f, fill, num(req["tracking_pt"]))) / MM },
           "font_used": CTFontCopyPostScriptName(f) as String,
           "ascent_mm": Double(CTFontGetAscent(f)) / MM, "descent_mm": Double(CTFontGetDescent(f)) / MM])

case "overlay":
    guard let out = req["out"] as? String, let pages = req["pages"] as? [[String: Any]] else { fail("out and pages needed") }
    var box = CGRect(x: 0, y: 0, width: 595, height: 842)
    guard let ctx = CGContext(URL(fileURLWithPath: out) as CFURL, mediaBox: &box, [kCGPDFContextCreator as String: "Research Workspace Portfolio Studio"] as CFDictionary) else { fail("cannot write \(out)") }
    for pg in pages {
        let W = num(pg["w_mm"], 420) * MM, H = num(pg["h_mm"], 297) * MM
        var mb = CGRect(x: 0, y: 0, width: W, height: H)
        let boxData = Data(bytes: &mb, count: MemoryLayout<CGRect>.size)
        ctx.beginPDFPage([kCGPDFContextMediaBox as String: boxData] as CFDictionary)
        func P(_ x: Double, _ y: Double) -> CGPoint { CGPoint(x: x * MM, y: H - y * MM) }
        for op in pg["ops"] as? [[String: Any]] ?? [] {
            ctx.saveGState()
            ctx.setAlpha(CGFloat(num(op["opacity"], 1)))
            switch str(op["op"]) {
            case "rect":
                let x = num(op["x"]), y = num(op["y"]), w = num(op["w"]), h = num(op["h"])
                let r = CGRect(x: x * MM, y: H - (y + h) * MM, width: w * MM, height: h * MM)
                if let f = op["fill"] as? String { ctx.setFillColor(color(f)); ctx.fill(r) }
                if let s = op["stroke"] as? String { ctx.setStrokeColor(color(s)); ctx.setLineWidth(CGFloat(num(op["width"], 0.2) * MM)); ctx.stroke(r) }
            case "path":
                ctx.addPath(parsePath(str(op["d"]), P))
                ctx.setStrokeColor(color(str(op["stroke"], "#000000")))
                ctx.setLineWidth(CGFloat(num(op["width"], 0.3) * MM))
                ctx.setLineCap(str(op["cap"]) == "round" ? .round : .butt)
                ctx.setLineJoin(.round)
                ctx.strokePath()
            case "circle":
                let c = P(num(op["cx"]), num(op["cy"])), r = num(op["r"]) * MM
                let e = CGRect(x: c.x - r, y: c.y - r, width: 2 * r, height: 2 * r)
                if let f = op["fill"] as? String { ctx.setFillColor(color(f)); ctx.fillEllipse(in: e) }
                if let s = op["stroke"] as? String { ctx.setStrokeColor(color(s)); ctx.setLineWidth(CGFloat(num(op["width"], 0.3) * MM)); ctx.strokeEllipse(in: e) }
            case "text":
                let f = font(str(op["font"], "HelveticaNeue"), num(op["size_pt"], 10))
                let l = line(str(op["text"]), f, color(str(op["fill"], "#000000")), num(op["tracking_mm"]) * MM)
                var x = num(op["x"]) * MM
                let w = width(l)
                if str(op["anchor"]) == "end" { x -= w } else if str(op["anchor"]) == "middle" { x -= w / 2 }
                ctx.textMatrix = .identity
                ctx.textPosition = CGPoint(x: x, y: H - num(op["y"]) * MM)
                CTLineDraw(l, ctx)
            case "textbox":
                let x = num(op["x"]), y = num(op["y"]), w = num(op["w"]), h = num(op["h"])
                let f = font(str(op["font"], "HelveticaNeue"), num(op["size_pt"], 10))
                let para = NSMutableParagraphStyle()
                para.lineSpacing = CGFloat(num(op["leading_pt"], 0))
                para.alignment = str(op["align"]) == "center" ? .center : str(op["align"]) == "right" ? .right : .left
                let attrs: [NSAttributedString.Key: Any] = [NSAttributedString.Key(kCTFontAttributeName as String): f,
                    NSAttributedString.Key(kCTForegroundColorAttributeName as String): color(str(op["fill"], "#000000")),
                    .paragraphStyle: para, NSAttributedString.Key(kCTLigatureAttributeName as String): 0]
                let fs = CTFramesetterCreateWithAttributedString(NSAttributedString(string: str(op["text"]), attributes: attrs))
                let frame = CTFramesetterCreateFrame(fs, CFRange(location: 0, length: 0),
                    CGPath(rect: CGRect(x: x * MM, y: H - (y + h) * MM, width: w * MM, height: h * MM), transform: nil), nil)
                let vis = CTFrameGetVisibleStringRange(frame)
                if vis.length < (str(op["text"]) as NSString).length { substituted.insert("text did not fit its box: " + String(str(op["text"]).prefix(40))) }
                CTFrameDraw(frame, ctx)
            case "image":
                guard let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: str(op["path"])) as CFURL, nil),
                      let img = CGImageSourceCreateImageAtIndex(src, 0, nil) else { break }
                let x = num(op["x"]), y = num(op["y"]), w = num(op["w"]), h = num(op["h"])
                let target = CGRect(x: x * MM, y: H - (y + h) * MM, width: w * MM, height: h * MM)
                let iw = Double(img.width), ih = Double(img.height)
                let s = str(op["fit"], "fill") == "fill" ? max(target.width / iw, target.height / ih) : min(target.width / iw, target.height / ih)
                let dw = iw * s, dh = ih * s
                ctx.clip(to: target)
                ctx.draw(img, in: CGRect(x: target.midX - dw / 2, y: target.midY - dh / 2, width: dw, height: dh))
            case "pdfpage":
                guard let doc = CGPDFDocument(URL(fileURLWithPath: str(op["path"])) as CFURL), let page = doc.page(at: Int(num(op["page"])) + 1) else { break }
                let x = num(op["x"]), y = num(op["y"]), w = num(op["w"]), h = num(op["h"])
                let target = CGRect(x: x * MM, y: H - (y + h) * MM, width: w * MM, height: h * MM)
                ctx.clip(to: target)
                ctx.concatenate(page.getDrawingTransform(.mediaBox, rect: target, rotate: 0, preserveAspectRatio: true))
                ctx.drawPDFPage(page)
            default: break
            }
            ctx.restoreGState()
        }
        ctx.endPDFPage()
    }
    ctx.closePDF()
    reply(["ok": true, "substituted": Array(substituted)])

case "render":
    guard let (ctx, W, H) = renderPage(str(req["pdf"]), Int(num(req["page"])), num(req["dpi"], 72)), let img = ctx.makeImage() else { fail("cannot render") }
    let url = URL(fileURLWithPath: str(req["out"])) as CFURL
    guard let dst = CGImageDestinationCreateWithURL(url, UTType.png.identifier as CFString, 1, nil) else { fail("cannot write png") }
    CGImageDestinationAddImage(dst, img, nil)
    CGImageDestinationFinalize(dst)
    reply(["ok": true, "width": W, "height": H])

case "diff":
    let dpi = num(req["dpi"], 72)
    guard let (ca, W, H) = renderPage(str(req["a"]), Int(num(req["page_a"])), dpi),
          let (cb, W2, H2) = renderPage(str(req["b"]), Int(num(req["page_b"])), dpi) else { fail("cannot render") }
    if W != W2 || H != H2 { reply(["error": "different page sizes", "a": [W, H], "b": [W2, H2]]) }
    let pa = ca.data!.assumingMemoryBound(to: UInt8.self), pb = cb.data!.assumingMemoryBound(to: UInt8.self)
    let s = dpi / 25.4
    var mask = [Bool](repeating: false, count: W * H)
    for m in req["masks"] as? [[Double]] ?? [] {
        let x0 = max(0, Int((m[0] * s).rounded(.down))), y0 = max(0, Int((m[1] * s).rounded(.down)))
        let x1 = min(W, Int(((m[0] + m[2]) * s).rounded(.up))), y1 = min(H, Int(((m[1] + m[3]) * s).rounded(.up)))
        if x0 >= x1 || y0 >= y1 { continue }
        for y in y0..<y1 { for x in x0..<x1 { mask[y * W + x] = true } }
    }
    // a mask from the pixels an overlay PDF paints (alpha > 0), grown by `grow` pixels
    if let mp = req["mask_pdf"] as? String, let (cm, MW, MH) = renderPage(mp, Int(num(req["mask_page"])), dpi, clear: true), MW == W, MH == H {
        let pm = cm.data!.assumingMemoryBound(to: UInt8.self)
        let g = Int(num(req["grow"], 2))
        var painted = [Int]()
        for i in 0..<(W * H) where pm[i * 4 + 3] > 0 { painted.append(i) }
        for i in painted {
            let px = i % W, py = i / W
            for yy in max(0, py - g)...min(H - 1, py + g) { for xx in max(0, px - g)...min(W - 1, px + g) { mask[yy * W + xx] = true } }
        }
    }
    let tol = Int(num(req["tolerance"], 6))
    var sumAbs = 0.0, sumSq = 0.0, signed = [0.0, 0.0, 0.0]
    for i in 0..<(W * H) { let o = i * 4
        for c in 0..<3 { let dv = Double(Int(pb[o + c]) - Int(pa[o + c])); sumAbs += abs(dv); sumSq += dv * dv; signed[c] += dv } }
    let np = Double(W * H)
    let mse = sumSq / (np * 3)
    var outside = 0, inside = 0, maskArea = 0
    var first: [Int] = []
    // bitmap rows start at the top for this context layout
    for i in 0..<(W * H) {
        if mask[i] { maskArea += 1 }
        let o = i * 4
        let d = max(abs(Int(pa[o]) - Int(pb[o])), abs(Int(pa[o + 1]) - Int(pb[o + 1])), abs(Int(pa[o + 2]) - Int(pb[o + 2])))
        if d > tol {
            if mask[i] { inside += 1 } else { outside += 1; if first.count < 10 { first.append(i) } }
        }
    }
    reply(["pixels": W * H, "mask_pixels": maskArea, "differ_outside": outside, "differ_inside": inside,
           "first_outside_mm": first.map { [Double($0 % W) / s, Double($0 / W) / s] }, "size": [W, H],
           "mean_abs": sumAbs / (np * 3), "mean_signed_rgb": signed.map { $0 / np }, "psnr": mse > 0 ? 10 * log10(255 * 255 / mse) : 99])

case "regions":
    // per region (mm from the top left): the share of its pixels that differ between page a and page b
    let dpi = num(req["dpi"], 60)
    guard let (ca, W, H) = renderPage(str(req["a"]), Int(num(req["page_a"])), dpi),
          let (cb, W2, H2) = renderPage(str(req["b"]), Int(num(req["page_b"])), dpi) else { fail("cannot render") }
    if W != W2 || H != H2 { reply(["error": "different page sizes", "a": [W, H], "b": [W2, H2]]) }
    let pa = ca.data!.assumingMemoryBound(to: UInt8.self), pb = cb.data!.assumingMemoryBound(to: UInt8.self)
    let s = dpi / 25.4, tol = Int(num(req["tolerance"], 40))
    var res: [[String: Any]] = []
    for m in req["regions"] as? [[Double]] ?? [] {
        let x0 = max(0, Int((m[0] * s).rounded(.down))), y0 = max(0, Int((m[1] * s).rounded(.down)))
        let x1 = min(W, Int(((m[0] + m[2]) * s).rounded(.up))), y1 = min(H, Int(((m[1] + m[3]) * s).rounded(.up)))
        var n = 0, d = 0, inkA = 0, inkB = 0
        if x0 < x1 && y0 < y1 {
            for y in y0..<y1 { for x in x0..<x1 {
                let o = (y * W + x) * 4
                n += 1
                let dd = max(abs(Int(pa[o]) - Int(pb[o])), abs(Int(pa[o + 1]) - Int(pb[o + 1])), abs(Int(pa[o + 2]) - Int(pb[o + 2])))
                if dd > tol { d += 1 }
                if Int(pa[o]) + Int(pa[o + 1]) + Int(pa[o + 2]) < 700 { inkA += 1 }
                if Int(pb[o]) + Int(pb[o + 1]) + Int(pb[o + 2]) < 700 { inkB += 1 }
            } }
        }
        res.append(["pixels": n, "differ": d, "ink_a": inkA, "ink_b": inkB])
    }
    reply(["regions": res])

case "diffimg":
    // page b as a PNG with the pixels that differ from page a painted red (half opacity)
    let dpi = num(req["dpi"], 60)
    guard let (ca, W, H) = renderPage(str(req["a"]), Int(num(req["page_a"])), dpi),
          let (cb, W2, H2) = renderPage(str(req["b"]), Int(num(req["page_b"])), dpi) else { fail("cannot render") }
    if W != W2 || H != H2 { reply(["error": "different page sizes"]) }
    let pa = ca.data!.assumingMemoryBound(to: UInt8.self), pb = cb.data!.assumingMemoryBound(to: UInt8.self)
    let tol = Int(num(req["tolerance"], 40))
    var count = 0
    for i in 0..<(W * H) {
        let o = i * 4
        let dd = max(abs(Int(pa[o]) - Int(pb[o])), abs(Int(pa[o + 1]) - Int(pb[o + 1])), abs(Int(pa[o + 2]) - Int(pb[o + 2])))
        if dd > tol {
            count += 1
            pb[o] = UInt8((Int(pb[o]) + 255) / 2); pb[o + 1] = UInt8(Int(pb[o + 1]) / 2); pb[o + 2] = UInt8(Int(pb[o + 2]) / 2)
        } else {
            pb[o] = UInt8((Int(pb[o]) * 2 + 255) / 3); pb[o + 1] = UInt8((Int(pb[o + 1]) * 2 + 255) / 3); pb[o + 2] = UInt8((Int(pb[o + 2]) * 2 + 255) / 3)
        }
    }
    guard let img = cb.makeImage(), let dst = CGImageDestinationCreateWithURL(URL(fileURLWithPath: str(req["out"])) as CFURL, UTType.png.identifier as CFString, 1, nil) else { fail("cannot write png") }
    CGImageDestinationAddImage(dst, img, nil)
    CGImageDestinationFinalize(dst)
    reply(["ok": true, "differ": count, "pixels": W * H])

case "thumbs":
    // a small grey fingerprint (w x h values 0-255) of each page, for finding similar pages quickly
    guard let doc = CGPDFDocument(URL(fileURLWithPath: str(req["pdf"])) as CFURL) else { fail("cannot open") }
    let tw = Int(num(req["w"], 64)), th = Int(num(req["h"], 45))
    let only = (req["pages"] as? [Int]) ?? Array(0..<doc.numberOfPages)
    var out: [[String: Any]] = []
    for i in only where i < doc.numberOfPages {
        guard let page = doc.page(at: i + 1) else { continue }
        let cs = CGColorSpaceCreateDeviceGray()
        guard let ctx = CGContext(data: nil, width: tw, height: th, bitsPerComponent: 8, bytesPerRow: tw, space: cs, bitmapInfo: CGImageAlphaInfo.none.rawValue) else { continue }
        ctx.setFillColor(gray: 1, alpha: 1)
        ctx.fill(CGRect(x: 0, y: 0, width: tw, height: th))
        let box = page.getBoxRect(.cropBox)
        let r = page.rotationAngle % 180 != 0
        let pw = r ? box.height : box.width, ph = r ? box.width : box.height
        ctx.interpolationQuality = .low
        ctx.saveGState()
        ctx.scaleBy(x: CGFloat(tw) / pw, y: CGFloat(th) / ph)
        if page.rotationAngle != 0 {
            ctx.concatenate(page.getDrawingTransform(.cropBox, rect: CGRect(x: 0, y: 0, width: pw, height: ph), rotate: 0, preserveAspectRatio: true))
        } else {
            ctx.translateBy(x: -box.minX, y: -box.minY)
        }
        ctx.drawPDFPage(page)
        ctx.restoreGState()
        let p = ctx.data!.assumingMemoryBound(to: UInt8.self)
        var v: [Int] = []
        v.reserveCapacity(tw * th)
        for y in 0..<th { for x in 0..<tw { v.append(Int(p[y * tw + x])) } }   // row 0 is the top
        out.append(["page": i, "w_mm": Double(pw) / MM, "h_mm": Double(ph) / MM, "v": v])
    }
    reply(["pages": out])

case "corners":
    guard let doc = PDFDocument(url: URL(fileURLWithPath: str(req["pdf"]))) else { fail("cannot open") }
    let strip = num(req["strip_mm"], 15) * MM
    var out: [[String: String]] = []
    for i in 0..<doc.pageCount {
        guard let p = doc.page(at: i) else { continue }
        let b = p.bounds(for: .mediaBox)
        let bottom = p.selection(for: CGRect(x: b.minX, y: b.minY, width: b.width, height: strip))?.string ?? ""
        let top = p.selection(for: CGRect(x: b.minX, y: b.maxY - strip, width: b.width, height: strip))?.string ?? ""
        out.append(["top": top, "bottom": bottom])
    }
    reply(["pages": out])

case "blank":
    guard let doc = CGPDFDocument(URL(fileURLWithPath: str(req["pdf"])) as CFURL) else { fail("cannot open") }
    var blank: [Int] = []
    for i in 0..<doc.numberOfPages {
        guard let (ctx, W, H) = renderPage(str(req["pdf"]), i, 18) else { continue }
        let p = ctx.data!.assumingMemoryBound(to: UInt8.self)
        var lo = 255, hi = 0
        for k in stride(from: 0, to: W * H * 4, by: 4) { let v = Int(p[k]) + Int(p[k + 1]) + Int(p[k + 2]); lo = min(lo, v / 3); hi = max(hi, v / 3) }
        if hi - lo < 4 { blank.append(i) }
    }
    reply(["blank": blank])

case "compress":
    // Images are re-encoded as JPEG through a Quartz filter (the mechanism of macOS's "Reduce File Size"), with a
    // floor on resolution: jpeg = quality 0.85, not below 300 ppi; screen = quality 0.7, not below 150 ppi.
    // Vector drawings and text stay vector.
    guard let doc = PDFDocument(url: URL(fileURLWithPath: str(req["in"]))) else { fail("cannot open") }
    let screen = str(req["mode"]) == "screen"
    let filterDict: [String: Any] = [
        "Domains": ["Applications": true, "Printing": true],
        "FilterType": 1, "Name": "Portfolio Studio " + (screen ? "screen" : "jpeg"),
        "FilterData": ["ColorSettings": ["ImageSettings": [
            "Compression Quality": num(req["quality"], screen ? 0.7 : 0.85),
            "ImageCompression": "ImageJPEGCompress",
            "ImageScaleSettings": ["ImageResolution": Int(num(req["ppi"], screen ? 150 : 300)), "ImageScaleInterpolate": true,
                                   "ImageSizeMax": 0, "ImageSizeMin": 0]]]]]
    let fpath = NSTemporaryDirectory() + "pf-filter-\(ProcessInfo.processInfo.processIdentifier).qfilter"
    (filterDict as NSDictionary).write(toFile: fpath, atomically: true)
    guard let filter = QuartzFilter(url: URL(fileURLWithPath: fpath)) else { fail("cannot make the Quartz filter") }
    let ok = doc.write(to: URL(fileURLWithPath: str(req["out"])), withOptions: [PDFDocumentWriteOption(rawValue: "QuartzFilter"): filter])
    try? FileManager.default.removeItem(atPath: fpath)
    let size = (try? FileManager.default.attributesOfItem(atPath: str(req["out"]))[.size] as? Int) ?? 0
    reply(["ok": ok, "size": size ?? 0])

case "tones":
    // the tones behind small areas of several pages of one PDF, for the colour of page numbers:
    // {pdf, dpi, items:[{page, rects:[[x,y,w,h]]}]} -> {items:[[{median, l10, l50, l90}]]} (relative luminance 0..1)
    let dpi = num(req["dpi"], 72)
    var outItems: [[[String: Any]]] = []
    func lum(_ r: Int, _ g: Int, _ b: Int) -> Double {
        func c(_ v: Int) -> Double { let x = Double(v) / 255; return x <= 0.03928 ? x / 12.92 : pow((x + 0.055) / 1.055, 2.4) }
        return 0.2126 * c(r) + 0.7152 * c(g) + 0.0722 * c(b)
    }
    for it in req["items"] as? [[String: Any]] ?? [] {
        var res: [[String: Any]] = []
        guard let (ctx, W, H) = renderPage(str(req["pdf"]), Int(num(it["page"])), dpi) else { outItems.append([]); continue }
        let px = ctx.data!.assumingMemoryBound(to: UInt8.self)
        let sc = dpi / 25.4
        for r in it["rects"] as? [[Double]] ?? [] {
            let x0 = max(0, Int(r[0] * sc)), y0 = max(0, Int(r[1] * sc)), x1 = min(W, Int((r[0] + r[2]) * sc) + 1), y1 = min(H, Int((r[1] + r[3]) * sc) + 1)
            var ls: [Double] = [], rs: [Int] = [], gs: [Int] = [], bs: [Int] = []
            if x1 > x0 && y1 > y0 {
                for y in y0..<y1 { for x in x0..<x1 { let o = (y * W + x) * 4
                    rs.append(Int(px[o])); gs.append(Int(px[o + 1])); bs.append(Int(px[o + 2])); ls.append(lum(Int(px[o]), Int(px[o + 1]), Int(px[o + 2]))) } }
            }
            if ls.isEmpty { res.append(["median": "#FFFFFF", "l10": 1.0, "l50": 1.0, "l90": 1.0]); continue }
            let sl = ls.sorted()
            func q(_ f: Double) -> Double { sl[min(sl.count - 1, Int(Double(sl.count - 1) * f))] }
            func med(_ a: [Int]) -> Int { let b = a.sorted(); return b[b.count / 2] }
            res.append(["median": String(format: "#%02X%02X%02X", med(rs), med(gs), med(bs)), "l10": q(0.1), "l50": q(0.5), "l90": q(0.9)])
        }
        outItems.append(res)
    }
    reply(["items": outItems])

case "numbers":
    // short runs of digits near the top and bottom edges, with their boxes (mm from the top left), as candidates for
    // page numbers printed in the source: {pdf, strip_mm} -> {pages:[[{text, line, rect:[x,y,w,h]}]]}
    guard let doc = PDFDocument(url: URL(fileURLWithPath: str(req["pdf"]))) else { fail("cannot open") }
    let strip = num(req["strip_mm"], 25) * MM
    var pagesOut: [[[String: Any]]] = []
    for i in 0..<doc.pageCount {
        guard let p = doc.page(at: i), let text = p.string else { pagesOut.append([]); continue }
        let b = p.bounds(for: .mediaBox)
        let chars = Array(text.utf16)
        var found: [[String: Any]] = []
        var k = 0
        while k < chars.count {
            let isDigit = chars[k] >= 48 && chars[k] <= 57
            if !isDigit { k += 1; continue }
            var e = k
            while e < chars.count && chars[e] >= 48 && chars[e] <= 57 { e += 1 }
            let before = k > 0 ? chars[k - 1] : 32, after = e < chars.count ? chars[e] : 32
            let isolated = !(Character(UnicodeScalar(before)!).isLetter || Character(UnicodeScalar(after)!).isLetter) && before != 46 && after != 46
            if e - k <= 3 && isolated {
                var r = CGRect.null
                if let sel = p.selection(for: NSRange(location: k, length: e - k)) { r = sel.bounds(for: p) }   // characterBounds is empty on some pages
                if r.isEmpty { for j in k..<e { let cb = p.characterBounds(at: j); if !cb.isEmpty { r = r.union(cb) } } }
                if !r.isNull && (r.minY - b.minY < strip || b.maxY - r.maxY < strip) {
                    // the words on the same line, so the person sees what the number belongs to
                    var line = ""
                    if let sel = p.selection(for: CGRect(x: b.minX, y: r.minY - 1, width: b.width, height: r.height + 2)) { line = sel.string ?? "" }
                    found.append(["text": String(utf16CodeUnits: Array(chars[k..<e]), count: e - k), "line": line.trimmingCharacters(in: .whitespacesAndNewlines),
                                  "rect": [(r.minX - b.minX) / MM, (b.maxY - r.maxY) / MM, r.width / MM, r.height / MM]])
                }
            }
            k = e
        }
        pagesOut.append(found)
    }
    reply(["pages": pagesOut])

case "sample":
    // colour (median of the outline) of rectangles (mm from the top left) of a PDF page: {pdf, page, rects:[[x,y,w,h]]} -> {colors:[hex]}
    guard let (ctx, W, H) = renderPage(str(req["pdf"]), Int(num(req["page"])), 36) else { fail("cannot render") }
    let px = ctx.data!.assumingMemoryBound(to: UInt8.self)
    let s = 36.0 / 25.4
    var colors: [String] = []
    for r in req["rects"] as? [[Double]] ?? [] {
        let x0 = max(0, Int(r[0] * s)), y0 = max(0, Int(r[1] * s)), x1 = min(W, Int((r[0] + r[2]) * s)), y1 = min(H, Int((r[1] + r[3]) * s))
        // the colour of the box's edge (median of its outline): the page around a printed number, not the number itself
        var rs: [Int] = [], gs: [Int] = [], bs: [Int] = []
        if x1 > x0 && y1 > y0 {
            for y in y0..<y1 { for x in x0..<x1 where y == y0 || y == y1 - 1 || x == x0 || x == x1 - 1 {
                let o = (y * W + x) * 4; rs.append(Int(px[o])); gs.append(Int(px[o + 1])); bs.append(Int(px[o + 2])) } }
        }
        func med(_ a: [Int]) -> Int { let b = a.sorted(); return b[b.count / 2] }
        colors.append(rs.isEmpty ? "#FFFFFF" : String(format: "#%02X%02X%02X", med(rs), med(gs), med(bs)))
    }
    // the text under each rectangle, so a mask is drawn only where a printed number really is
    var texts: [String] = []
    if let doc = PDFDocument(url: URL(fileURLWithPath: str(req["pdf"]))), let p = doc.page(at: Int(num(req["page"]))) {
        let b = p.bounds(for: .mediaBox)
        for r in req["rects"] as? [[Double]] ?? [] {
            let rect = CGRect(x: b.minX + r[0] * MM, y: b.maxY - (r[1] + r[3]) * MM, width: r[2] * MM, height: r[3] * MM)
            texts.append(p.selection(for: rect)?.string ?? "")
        }
    }
    reply(["colors": colors, "texts": texts])

case "jpeg":
    let w = Int(num(req["width"])), h = Int(num(req["height"])), n = Int(num(req["components"], 3))
    guard let raw = FileManager.default.contents(atPath: str(req["raw"])), raw.count >= w * h * n, n == 1 || n == 3 else { fail("raw samples do not match the size") }
    let space = n == 3 ? CGColorSpace(name: CGColorSpace.sRGB)! : CGColorSpaceCreateDeviceGray()
    guard let prov = CGDataProvider(data: raw as CFData),
          let img = CGImage(width: w, height: h, bitsPerComponent: 8, bitsPerPixel: 8 * n, bytesPerRow: w * n, space: space,
                            bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.none.rawValue), provider: prov, decode: nil,
                            shouldInterpolate: true, intent: .defaultIntent) else { fail("cannot read the samples") }
    var outImg = img
    let maxPx = Int(num(req["max_px"], 0))
    if maxPx > 0 && max(w, h) > maxPx {
        let k = Double(maxPx) / Double(max(w, h))
        let nw = max(1, Int((Double(w) * k).rounded())), nh = max(1, Int((Double(h) * k).rounded()))
        let info = n == 3 ? CGImageAlphaInfo.noneSkipLast.rawValue : CGImageAlphaInfo.none.rawValue
        guard let ctx = CGContext(data: nil, width: nw, height: nh, bitsPerComponent: 8, bytesPerRow: 0, space: space, bitmapInfo: info) else { fail("cannot scale") }
        ctx.interpolationQuality = .high
        ctx.draw(img, in: CGRect(x: 0, y: 0, width: nw, height: nh))
        guard let scaled = ctx.makeImage() else { fail("cannot scale") }
        outImg = scaled
    }
    guard let dst = CGImageDestinationCreateWithURL(URL(fileURLWithPath: str(req["out"])) as CFURL, UTType.jpeg.identifier as CFString, 1, nil) else { fail("cannot write jpeg") }
    CGImageDestinationAddImage(dst, outImg, [kCGImageDestinationLossyCompressionQuality: num(req["quality"], 0.85),
                                             kCGImagePropertyOrientation: 1] as CFDictionary)
    guard CGImageDestinationFinalize(dst) else { fail("jpeg encoding failed") }
    let size = (try? FileManager.default.attributesOfItem(atPath: str(req["out"]))[.size] as? Int) ?? 0
    reply(["width": outImg.width, "height": outImg.height, "size": size ?? 0])

case "imageuse":
    // Walks every page's content stream with Core Graphics' own scanner, following Form XObjects, and records the
    // drawn size of each image: the unit square through the current transformation matrix.
    guard let doc = CGPDFDocument(URL(fileURLWithPath: str(req["pdf"])) as CFURL) else { fail("cannot open") }
    final class UseState { var ctm: [CGAffineTransform] = [.identity]; var chain: [String] = []; var uses: [[String: Any]] = []; var depth = 0; var table: CGPDFOperatorTableRef? = nil }
    let state = UseState()
    let table = CGPDFOperatorTableCreate()!
    state.table = table
    func scan(_ cs: CGPDFContentStreamRef) {
        let sc = CGPDFScannerCreate(cs, table, Unmanaged.passUnretained(state).toOpaque())
        CGPDFScannerScan(sc)
        CGPDFScannerRelease(sc)
    }
    CGPDFOperatorTableSetCallback(table, "q") { _, info in
        let st = Unmanaged<UseState>.fromOpaque(info!).takeUnretainedValue(); st.ctm.append(st.ctm.last!) }
    CGPDFOperatorTableSetCallback(table, "Q") { _, info in
        let st = Unmanaged<UseState>.fromOpaque(info!).takeUnretainedValue(); if st.ctm.count > 1 { st.ctm.removeLast() } }
    CGPDFOperatorTableSetCallback(table, "cm") { sc, info in
        let st = Unmanaged<UseState>.fromOpaque(info!).takeUnretainedValue()
        var v = [CGPDFReal](repeating: 0, count: 6)
        for k in (0..<6).reversed() { var r: CGPDFReal = 0; if !CGPDFScannerPopNumber(sc, &r) { return }; v[k] = r }
        let m = CGAffineTransform(a: v[0], b: v[1], c: v[2], d: v[3], tx: v[4], ty: v[5])
        st.ctm[st.ctm.count - 1] = m.concatenating(st.ctm.last!) }
    CGPDFOperatorTableSetCallback(table, "Do") { sc, info in
        let st = Unmanaged<UseState>.fromOpaque(info!).takeUnretainedValue()
        var namePtr: UnsafePointer<CChar>? = nil
        guard CGPDFScannerPopName(sc, &namePtr), let np = namePtr else { return }
        let name = String(cString: np)
        let cs = CGPDFScannerGetContentStream(sc)
        guard let obj = CGPDFContentStreamGetResource(cs, "XObject", np) else { return }
        var stream: CGPDFStreamRef? = nil
        guard CGPDFObjectGetValue(obj, .stream, &stream), let s = stream, let dict = CGPDFStreamGetDictionary(s) else { return }
        var sub: UnsafePointer<CChar>? = nil
        CGPDFDictionaryGetName(dict, "Subtype", &sub)
        let subtype = sub.map { String(cString: $0) } ?? ""
        let m = st.ctm.last!
        if subtype == "Image" {
            st.uses.append(["chain": st.chain + [name], "w_pt": Double(hypot(m.a, m.b)), "h_pt": Double(hypot(m.c, m.d))])
        } else if subtype == "Form" && st.depth < 12 {
            var fm = CGAffineTransform.identity
            var arr: CGPDFArrayRef? = nil
            if CGPDFDictionaryGetArray(dict, "Matrix", &arr), let a = arr, CGPDFArrayGetCount(a) == 6 {
                var v = [CGPDFReal](repeating: 0, count: 6)
                for k in 0..<6 { var r: CGPDFReal = 0; CGPDFArrayGetNumber(a, k, &r); v[k] = r }
                fm = CGAffineTransform(a: v[0], b: v[1], c: v[2], d: v[3], tx: v[4], ty: v[5])
            }
            var res: CGPDFDictionaryRef? = nil
            CGPDFDictionaryGetDictionary(dict, "Resources", &res)
            let sub = CGPDFContentStreamCreateWithStream(s, res ?? dict, cs)
            let saved = st.ctm
            st.ctm = [fm.concatenating(m)]
            st.chain.append(name); st.depth += 1
            let sc2 = CGPDFScannerCreate(sub, st.table!, info)
            CGPDFScannerScan(sc2)
            CGPDFScannerRelease(sc2)
            CGPDFContentStreamRelease(sub)
            st.depth -= 1; st.chain.removeLast()
            st.ctm = saved
        }
    }
    var pages: [[String: Any]] = []
    for i in 0..<doc.numberOfPages {
        guard let page = doc.page(at: i + 1) else { continue }
        state.ctm = [.identity]; state.chain = []; state.uses = []; state.depth = 0
        let cs = CGPDFContentStreamCreateWithPage(page)
        scan(cs)
        CGPDFContentStreamRelease(cs)
        pages.append(["page": i, "uses": state.uses])
    }
    reply(["pages": pages])

case "images":
    // One decode per image, any number of JPEG outputs. Samples are never colour managed: a CMYK image keeps its
    // CMYK numbers, and the PDF keeps its own colour space object (profile) for the new stream.
    func samples(_ job: [String: Any]) -> (Data, Int, Int, Int)? {
        if str(job["kind"]) == "raw" {
            let w = Int(num(job["width"])), h = Int(num(job["height"])), n = Int(num(job["components"]))
            guard let d = FileManager.default.contents(atPath: str(job["src"])), d.count >= w * h * n else { return nil }
            return (d.prefix(w * h * n), w, h, n)
        }
        guard let d = FileManager.default.contents(atPath: str(job["src"])), let src = CGImageSourceCreateWithData(d as CFData, nil),
              let img = CGImageSourceCreateImageAtIndex(src, 0, [kCGImageSourceShouldCache: false] as CFDictionary),
              let space = img.colorSpace, let pd = img.dataProvider?.data as Data? else { return nil }
        let n = Int(space.numberOfComponents)
        let w = img.width, h = img.height, bpr = img.bytesPerRow, bpp = img.bitsPerPixel / 8
        guard img.bitsPerComponent == 8, bpp >= n, [1, 3, 4].contains(n) else { return nil }
        let alphaFirst = [CGImageAlphaInfo.first, .premultipliedFirst, .noneSkipFirst].contains(img.alphaInfo)
        let off = (alphaFirst && bpp > n) ? bpp - n : 0
        var out = Data(count: w * h * n)
        out.withUnsafeMutableBytes { (o: UnsafeMutableRawBufferPointer) in
            pd.withUnsafeBytes { (s: UnsafeRawBufferPointer) in
                let ob = o.bindMemory(to: UInt8.self), sb = s.bindMemory(to: UInt8.self)
                for y in 0..<h { for x in 0..<w { for c in 0..<n { ob[(y * w + x) * n + c] = sb[y * bpr + x * bpp + off + c] } } }
            }
        }
        return (out, w, h, n)
    }
    func resample(_ d: Data, _ w: Int, _ h: Int, _ n: Int, _ nw: Int, _ nh: Int) -> Data {
        if nw == w && nh == h { return d }
        var out = Data(count: nw * nh * n)
        var plane = [UInt8](repeating: 0, count: w * h), dplane = [UInt8](repeating: 0, count: nw * nh)
        d.withUnsafeBytes { (s: UnsafeRawBufferPointer) in
            let sb = s.bindMemory(to: UInt8.self)
            for c in 0..<n {
                for i in 0..<(w * h) { plane[i] = sb[i * n + c] }
                plane.withUnsafeMutableBytes { pb in dplane.withUnsafeMutableBytes { db in
                    var src = vImage_Buffer(data: pb.baseAddress, height: vImagePixelCount(h), width: vImagePixelCount(w), rowBytes: w)
                    var dst = vImage_Buffer(data: db.baseAddress, height: vImagePixelCount(nh), width: vImagePixelCount(nw), rowBytes: nw)
                    vImageScale_Planar8(&src, &dst, nil, vImage_Flags(kvImageHighQualityResampling))
                } }
                out.withUnsafeMutableBytes { (o: UnsafeMutableRawBufferPointer) in
                    let ob = o.bindMemory(to: UInt8.self)
                    for i in 0..<(nw * nh) { ob[i * n + c] = dplane[i] }
                }
            }
        }
        return out
    }
    func analyse(_ d: Data, _ w: Int, _ h: Int, _ n: Int) -> [String: Any] {
        // share of the most common colour (4 bits per channel) and number of distinct colours on a sample grid:
        // drawings, diagrams and text have a large flat background and few colours, photos and renderings do not
        var counts: [UInt32: Int] = [:]
        let step = max(1, Int((Double(w * h) / 60000).squareRoot()))
        var total = 0, edges = 0
        d.withUnsafeBytes { (s: UnsafeRawBufferPointer) in
            let sb = s.bindMemory(to: UInt8.self)
            var y = 0
            while y < h { var x = 0
                while x < w { var key: UInt32 = 0; let i = (y * w + x) * n
                    for c in 0..<n { key = (key << 4) | UInt32(sb[i + c] >> 4) }
                    counts[key, default: 0] += 1; total += 1
                    if x + 1 < w { var dsum = 0; for c in 0..<n { dsum += abs(Int(sb[i + c]) - Int(sb[i + n + c])) }; if dsum > 96 { edges += 1 } }
                    x += step }
                y += step }
        }
        let top = counts.values.max() ?? 0
        return ["dominant": total > 0 ? Double(top) / Double(total) : 0, "colours": counts.count, "edges": total > 0 ? Double(edges) / Double(total) : 0]
    }
    func ycck(_ d: Data, _ count: Int) -> Data {
        // CMYK -> Adobe YCCK (APP14 transform 2), the form Adobe's own CMYK JPEGs use. Adobe CMYK JPEGs hold the
        // inks inverted (255 = no ink), which PDF readers expect from a JPEG with an Adobe marker: the decoder gives
        // 255 - R for C, so R = C (and so on) goes through the JPEG YCbCr transform and K is stored as 255 - K.
        // The smooth colour-difference channels compress far better than four separate inks.
        var o = Data(count: count * 4)
        o.withUnsafeMutableBytes { (ob: UnsafeMutableRawBufferPointer) in d.withUnsafeBytes { (sb: UnsafeRawBufferPointer) in
            let a = sb.bindMemory(to: UInt8.self), b = ob.bindMemory(to: UInt8.self)
            for i in 0..<count {
                let r = Double(a[i * 4]), g = Double(a[i * 4 + 1]), bl = Double(a[i * 4 + 2])
                let y = 0.299 * r + 0.587 * g + 0.114 * bl
                let cb = 128.0 - 0.168736 * r - 0.331264 * g + 0.5 * bl
                let cr = 128.0 + 0.5 * r - 0.418688 * g - 0.081312 * bl
                b[i * 4] = UInt8(max(0, min(255, y.rounded())))
                b[i * 4 + 1] = UInt8(max(0, min(255, cb.rounded())))
                b[i * 4 + 2] = UInt8(max(0, min(255, cr.rounded())))
                b[i * 4 + 3] = 255 - a[i * 4 + 3]
            }
        } }
        return o
    }
    func smoothChroma(_ d: inout Data, _ w: Int, _ h: Int, _ n: Int, _ first: Int) {
        // the two colour-difference channels averaged over 2 x 2 pixels: what 4:2:0 subsampling does in ordinary
        // JPEG photographs (ImageIO cannot subsample a four-channel JPEG itself), so they cost far fewer bytes
        d.withUnsafeMutableBytes { (ob: UnsafeMutableRawBufferPointer) in
            let b = ob.bindMemory(to: UInt8.self)
            var y = 0
            while y < h { var x = 0
                let y2 = min(y + 1, h - 1)
                while x < w { let x2 = min(x + 1, w - 1)
                    for c in first..<(first + 2) {
                        let i1 = (y * w + x) * n + c, i2 = (y * w + x2) * n + c, i3 = (y2 * w + x) * n + c, i4 = (y2 * w + x2) * n + c
                        let a1: Int = Int(b[i1]) + Int(b[i2]), a2: Int = Int(b[i3]) + Int(b[i4])
                        let v = UInt8((a1 + a2 + 2) / 4)
                        b[i1] = v; b[i2] = v; b[i3] = v; b[i4] = v
                    }
                    x += 2 }
                y += 2 }
        }
    }
    func encode(_ d0: Data, _ w: Int, _ h: Int, _ n: Int, _ out: String, _ q: Double, _ useYcck: Bool = false, _ chroma: Bool = false) -> Int? {
        // plain CMYK: stored inverted as well (Adobe convention, see ycck)
        var d = n != 4 ? d0 : useYcck ? ycck(d0, w * h) : Data(d0.map { 255 - $0 })
        if chroma && n == 4 && useYcck { smoothChroma(&d, w, h, 4, 1) }
        let space: CGColorSpace = n == 4 ? CGColorSpaceCreateDeviceCMYK() : n == 3 ? CGColorSpaceCreateDeviceRGB() : CGColorSpaceCreateDeviceGray()
        guard let prov = CGDataProvider(data: d as CFData),
              let img = CGImage(width: w, height: h, bitsPerComponent: 8, bitsPerPixel: 8 * n, bytesPerRow: w * n, space: space,
                                bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.none.rawValue), provider: prov, decode: nil,
                                shouldInterpolate: true, intent: .defaultIntent),
              let dst = CGImageDestinationCreateWithURL(URL(fileURLWithPath: out) as CFURL, UTType.jpeg.identifier as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(dst, img, [kCGImageDestinationLossyCompressionQuality: q, kCGImagePropertyOrientation: 1] as CFDictionary)
        guard CGImageDestinationFinalize(dst) else { return nil }
        if n == 4 {
            // mark the file as YCCK: the transform byte of the Adobe APP14 segment ImageIO writes for CMYK
            guard var jd = FileManager.default.contents(atPath: out), let r = jd.range(of: Data("Adobe".utf8)), r.lowerBound + 11 < jd.count,
                  jd[r.lowerBound - 4] == 0xFF, jd[r.lowerBound - 3] == 0xEE else { try? FileManager.default.removeItem(atPath: out); return nil }
            jd[r.lowerBound + 11] = useYcck ? 2 : 0
            guard (try? jd.write(to: URL(fileURLWithPath: out))) != nil else { return nil }
        }
        return (try? FileManager.default.attributesOfItem(atPath: out)[.size] as? Int) ?? nil
    }
    var results: [[String: Any]] = []
    for job in (req["jobs"] as? [[String: Any]]) ?? [] {
        autoreleasepool {
            guard let (d, w, h, n) = samples(job) else { results.append(["error": "cannot decode"]); return }
            var r: [String: Any] = ["components": n, "width": w, "height": h]
            if (job["analyse"] as? Bool) == true { r["analysis"] = analyse(d, w, h, n) }
            var outs: [[String: Any]] = []
            for o in (job["outs"] as? [[String: Any]]) ?? [] {
                let nw = min(w, max(1, Int(num(o["w"], Double(w))))), nh = min(h, max(1, Int(num(o["h"], Double(h)))))
                let rd = resample(d, w, h, n, nw, nh)
                if str(o["format"]) == "raw" {
                    let ok = FileManager.default.createFile(atPath: str(o["out"]), contents: rd)
                    outs.append(ok ? ["size": rd.count, "width": nw, "height": nh] : ["error": "cannot write"])
                } else if let size = encode(rd, nw, nh, n, str(o["out"]), num(o["quality"], 0.85), (o["ycck"] as? Bool) ?? true, (o["chroma"] as? Bool) ?? false) {
                    outs.append(["size": size, "width": nw, "height": nh])
                } else { outs.append(["error": "cannot encode"]) }
            }
            r["outs"] = outs
            results.append(r)
        }
    }
    reply(["results": results])

default:
    fail("unknown command: \(cmd)")
}
