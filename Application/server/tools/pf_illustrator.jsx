// Portfolio Studio: Illustrator helper, run through AppleScript ("do javascript ... with arguments {...}").
// The server always passes a COPY of the source .ai, so the original file is never opened for writing.
//   artboards <copy.ai>                       -> {"ok":true,"artboards":[{"index":1,"name":"...","w_mm":..,"h_mm":..}]}
//   pdf <copy.ai> <out.pdf> <range>           -> {"ok":true,"pages":n}   range like "1,3-4" ("" = all artboards)
//   demo <out.ai> <title> <n> <hexcolour>     -> a DEMO document with n A3 landscape artboards (tests only)
// The document opened here is closed without saving; other open documents are not touched.

var A = (typeof arguments !== "undefined") ? arguments : [];
// The server passes one UTF-8 file with the arguments as a JSON array (AppleScript would change non-ASCII text).
if (A.length === 1 && /\.json$/.test(String(A[0]))) {
    var af = new File(String(A[0]));
    af.encoding = "UTF-8";
    af.open("r");
    A = eval("(" + af.read() + ")");
    af.close();
}

function q(s) {
    s = String(s);
    var o = "", c;
    for (var i = 0; i < s.length; i++) {
        c = s.charCodeAt(i);
        if (c === 34) o += "\\\"";
        else if (c === 92) o += "\\\\";
        else if (c < 32) o += "\\u" + ("0000" + c.toString(16)).slice(-4);
        else o += s.charAt(i);
    }
    return "\"" + o + "\"";
}

(function () {
    var prev = app.userInteractionLevel;
    app.userInteractionLevel = UserInteractionLevel.DONTDISPLAYALERTS;
    var prevCS = app.coordinateSystem;          // item bounds and artboard rectangles in one (document) system
    app.coordinateSystem = CoordinateSystem.DOCUMENTCOORDINATESYSTEM;
    var doc = null, out;
    try {
        var cmd = String(A[0]);
        var MM = 72 / 25.4;
        if (cmd === "demo") {
            var n = parseInt(A[3], 10) || 1;
            doc = app.documents.add(DocumentColorSpace.RGB, 420 * MM, 297 * MM, n);
            var hex = String(A[4] || "#2A3B4C").replace("#", "");
            var col = new RGBColor();
            col.red = parseInt(hex.substr(0, 2), 16); col.green = parseInt(hex.substr(2, 2), 16); col.blue = parseInt(hex.substr(4, 2), 16);
            var white = new RGBColor(); white.red = 255; white.green = 255; white.blue = 255;
            for (var i = 0; i < doc.artboards.length; i++) {
                var r = doc.artboards[i].artboardRect;      // [left, top, right, bottom]
                doc.artboards[i].name = "DEMO sheet " + (i + 1);
                var rect = doc.pathItems.rectangle(r[1], r[0], r[2] - r[0], r[1] - r[3]);
                rect.filled = true; rect.fillColor = col; rect.stroked = false;
                var t = doc.textFrames.add();
                t.contents = "DEMO " + A[2] + " - sheet " + (i + 1);
                t.textRange.characterAttributes.size = 36;
                t.textRange.characterAttributes.fillColor = white;
                t.left = r[0] + 30 * MM; t.top = r[1] - 30 * MM;
            }
            var so = new IllustratorSaveOptions();
            so.pdfCompatible = true;
            doc.saveAs(new File(A[1]), so);
            out = "{\"ok\":true,\"artboards\":" + doc.artboards.length + "}";
        } else {
            doc = app.open(new File(A[1]));
            if (cmd === "artboards") {
                var items = [];
                for (var j = 0; j < doc.artboards.length; j++) {
                    var b = doc.artboards[j].artboardRect;
                    items.push("{\"index\":" + (j + 1) + ",\"name\":" + q(doc.artboards[j].name) +
                               ",\"w_mm\":" + Math.round((b[2] - b[0]) / MM * 10) / 10 + ",\"h_mm\":" + Math.round((b[1] - b[3]) / MM * 10) / 10 + "}");
                }
                out = "{\"ok\":true,\"artboards\":[" + items.join(",") + "]}";
            } else if (cmd === "pdf") {
                var o = new PDFSaveOptions();
                try { o.pDFPreset = "[High Quality Print]"; } catch (e1) {}
                o.preserveEditability = false;
                o.generateThumbnails = false;
                o.viewAfterSaving = false;
                o.saveMultipleArtboards = true;
                o.artboardRange = String(A[3] || "");
                doc.saveAs(new File(A[2]), o);
                out = "{\"ok\":true,\"artboards\":" + doc.artboards.length + "}";
            } else if (cmd === "inspect") {
                writeText(A[2], inspectDoc(doc));
                out = "{\"ok\":true}";
            } else if (cmd === "clean") {
                var af2 = new File(String(A[2])); af2.encoding = "UTF-8"; af2.open("r");
                var spec = eval("(" + af2.read() + ")"); af2.close();
                var res = cleanDoc(doc, spec);
                if (res.ok && spec.pdf) {
                    var o2 = new PDFSaveOptions();
                    try { o2.pDFPreset = String(spec.preset || "[High Quality Print]"); } catch (e3) {}
                    if (!spec.preset) { try { o2.compatibility = PDFCompatibility.ACROBAT7; } catch (e4) {} }
                    // colour: "keep" (no conversion), "doc_cmyk" / "doc_rgb" (convert to the document's profile,
                    // keeping colour numbers where they already match), profile "none" | "include" | "leave"
                    if (spec.color === "doc_cmyk" || spec.color === "doc_rgb") {
                        try {
                            o2.colorConversionID = ColorConversion.COLORCONVERSIONTODEST;
                            o2.colorDestinationID = spec.color === "doc_cmyk" ? ColorDestination.COLORDESTINATIONDOCCMYK : ColorDestination.COLORDESTINATIONDOCRGB;
                            o2.colorProfileID = spec.profile === "include" ? ColorProfile.INCLUDEDESTPROFILE : spec.profile === "leave" ? ColorProfile.LEAVEPROFILE : ColorProfile.None;
                        } catch (e8) { res.color_error = String(e8); }
                    } else if (spec.color === "keep") {
                        try { o2.colorConversionID = ColorConversion.None; } catch (e9) {}
                    }
                    try { res.doc_color = String(doc.documentColorSpace); } catch (e10) {}
                    o2.preserveEditability = false; o2.generateThumbnails = false; o2.viewAfterSaving = false;
                    o2.saveMultipleArtboards = true; o2.artboardRange = String(spec.artboards || "");
                    doc.saveAs(new File(spec.pdf), o2);
                    res.exported = true;
                }
                writeText(A[3], toJson(res));
                out = "{\"ok\":true}";
            } else {
                out = "{\"ok\":false,\"error\":" + q("unknown command " + cmd) + "}";
            }
        }
    } catch (e) {
        out = "{\"ok\":false,\"error\":" + q(e.message || String(e)) + "}";
    }
    try { if (doc) doc.close(SaveOptions.DONOTSAVECHANGES); } catch (e2) {}
    app.userInteractionLevel = prev;
    try { app.coordinateSystem = prevCS; } catch (e9) {}
    return out;
})();

// ------------------------------------------------------------------ inspect and clean (Individual Project Source Preparation)

function writeText(path, text) {
    var f = new File(String(path)); f.encoding = "UTF-8"; f.open("w"); f.write(text); f.close();
}

function toJson(v) {
    if (v === null || v === undefined) return "null";
    var t = typeof v;
    if (t === "number") return isFinite(v) ? String(Math.round(v * 100) / 100) : "null";
    if (t === "boolean") return v ? "true" : "false";
    if (t === "string") return q(v);
    if (v instanceof Array) { var a = []; for (var i = 0; i < v.length; i++) a.push(toJson(v[i])); return "[" + a.join(",") + "]"; }
    var o = [];
    for (var k in v) if (v.hasOwnProperty(k)) o.push(q(k) + ":" + toJson(v[k]));
    return "{" + o.join(",") + "}";
}

function colorHex(c) {
    try {
        if (c.typename === "RGBColor") return hx(c.red) + hx(c.green) + hx(c.blue);
        if (c.typename === "CMYKColor") return "cmyk(" + [c.cyan, c.magenta, c.yellow, c.black].join(",") + ")";
        if (c.typename === "GrayColor") return "gray(" + c.gray + ")";
        if (c.typename === "SpotColor") return "spot(" + c.spot.name + ")";
        return c.typename;
    } catch (e) { return ""; }
}
function hx(n) { var s = Math.round(n).toString(16); return s.length < 2 ? "0" + s : s; }

function boardOf(abs, b) {      // index of the artboard holding the centre of bounds b
    var cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2;
    for (var i = 0; i < abs.length; i++) {
        var r = abs[i];
        if (cx >= r[0] && cx <= r[2] && cy <= r[1] && cy >= r[3]) return i;
    }
    return -1;
}

function layerState(it) {        // hidden or locked through any parent layer or group
    var hidden = false, locked = false, names = [];
    try { if (it.hidden) hidden = true; if (it.locked) locked = true; } catch (e) {}
    var p = it.parent;
    while (p && p.typename !== "Document") {
        try {
            if (p.typename === "Layer") { names.unshift(p.name); if (!p.visible) hidden = true; if (p.locked) locked = true; }
            else { if (p.hidden) hidden = true; if (p.locked) locked = true; }
        } catch (e2) {}
        p = p.parent;
    }
    return { hidden: hidden, locked: locked, layer: names.join(" / ") };
}

function inspectDoc(doc) {
    var MM = 72 / 25.4, i, b;
    var abs = [], boards = [];
    for (i = 0; i < doc.artboards.length; i++) {
        var r = doc.artboards[i].artboardRect;
        abs.push(r);
        boards.push({ index: i + 1, name: doc.artboards[i].name, rect: r, w_mm: (r[2] - r[0]) / MM, h_mm: (r[1] - r[3]) / MM });
    }
    var layers = [];
    function walk(ls, depth) {
        for (var j = 0; j < ls.length; j++) {
            layers.push({ name: ls[j].name, visible: ls[j].visible, locked: ls[j].locked, printable: ls[j].printable, depth: depth, items: ls[j].pageItems.length });
            walk(ls[j].layers, depth + 1);
        }
    }
    walk(doc.layers, 0);
    var texts = [], fonts = {};
    for (i = 0; i < doc.textFrames.length; i++) {
        var t = doc.textFrames[i];
        try { b = t.visibleBounds; } catch (e) { continue; }
        var st = layerState(t), size = 0, font = "", fill = "";
        try {
            var ca = t.textRange.characterAttributes;
            size = ca.size; font = ca.textFont.name; fill = colorHex(ca.fillColor);
        } catch (e5) {}
        try {
            var ps = t.paragraphs;
            for (var k = 0; k < ps.length && k < 40; k++) {
                try { var fn = ps[k].characterAttributes.textFont.name; fonts[fn] = (fonts[fn] || 0) + 1; } catch (e6) {}
            }
        } catch (e7) {}
        if (font) fonts[font] = (fonts[font] || 0) + 1;
        texts.push({ i: i, text: String(t.contents).substr(0, 160), b: b, size: size, font: font, fill: fill,
                     board: boardOf(abs, b), hidden: st.hidden, locked: st.locked, layer: st.layer,
                     group: t.parent.typename === "GroupItem", clip: (function () { try { return t.parent.clipped; } catch (e) { return false; } })() });
    }
    var fontList = [];
    for (var fn2 in fonts) if (fonts.hasOwnProperty(fn2)) {
        var installed = true;
        try { app.textFonts.getByName(fn2); } catch (e8) { installed = false; }
        fontList.push({ name: fn2, uses: fonts[fn2], installed: installed });
    }
    // thin lines and small marks in the lowest 30 mm of each artboard: candidates for footer separators
    var marks = [];
    for (i = 0; i < doc.pathItems.length; i++) {
        var pth = doc.pathItems[i];
        try { b = pth.visibleBounds; } catch (e9) { continue; }
        var w = b[2] - b[0], h = b[1] - b[3];
        if (w > 30 * MM && h > 30 * MM) continue;
        var bi = boardOf(abs, b);
        if (bi < 0) continue;
        if (b[3] - abs[bi][3] > 30 * MM) continue;
        var ps2 = layerState(pth);
        marks.push({ i: i, b: b, board: bi, w: w, h: h, stroked: pth.stroked, filled: pth.filled, clipping: pth.clipping,
                     stroke: pth.stroked ? colorHex(pth.strokeColor) : "", group: pth.parent.typename === "GroupItem",
                     hidden: ps2.hidden, locked: ps2.locked, layer: ps2.layer });
    }
    var placed = [];
    for (i = 0; i < doc.placedItems.length; i++) {
        var pi = doc.placedItems[i], path = "", missing = false;
        try { b = pi.visibleBounds; } catch (e10) { b = null; }
        try { path = pi.file.fsName; if (!pi.file.exists) missing = true; } catch (e11) { missing = true; }
        var ps3 = layerState(pi);
        placed.push({ i: i, path: path, missing: missing, name: pi.name, b: b, board: b ? boardOf(abs, b) : -1, hidden: ps3.hidden, layer: ps3.layer });
    }
    var xmp = "";
    try { xmp = doc.XMPString; } catch (e12) {}
    return toJson({ ok: true, artboards: boards, layers: layers, texts: texts, fonts: fontList, marks: marks, placed: placed,
                    rasters: doc.rasterItems.length, paths: doc.pathItems.length, xmp: xmp });
}

function near(a, b) {
    for (var i = 0; i < 4; i++) if (Math.abs(a[i] - b[i]) > 0.6) return false;
    return true;
}

function cleanDoc(doc, spec) {
    // spec.remove: [{kind:"text"|"path", i, text, b}]  spec.relink: [{i, path, b}]
    var res = { ok: true, removed: [], mismatched: [], relinked: [], relink_failed: [] }, i, it, j;
    var targets = [];
    for (j = 0; j < (spec.remove || []).length; j++) {
        var r = spec.remove[j];
        try {
            it = r.kind === "text" ? doc.textFrames[r.i] : doc.pathItems[r.i];
            var ok = near(it.visibleBounds, r.b) && (r.kind !== "text" || String(it.contents).substr(0, 160) === r.text);
            if (!ok) { res.mismatched.push(r); continue; }
            targets.push({ it: it, r: r });
        } catch (e) { res.mismatched.push(r); }
    }
    if (res.mismatched.length) { res.ok = false; return res; }
    for (j = 0; j < (spec.relink || []).length; j++) {
        var L = spec.relink[j];
        try {
            it = doc.placedItems[L.i];
            var before = it.visibleBounds;
            it.relink(new File(L.path));
            var after = it.visibleBounds;
            if (!near(before, after)) {          // keep the original placement exactly
                it.position = [before[0], before[1]];
                it.width = before[2] - before[0]; it.height = before[1] - before[3];
            }
            res.relinked.push({ i: L.i, path: L.path, b: it.visibleBounds });
        } catch (e2) { res.relink_failed.push({ i: L.i, path: L.path, error: String(e2) }); }
    }
    for (j = 0; j < targets.length; j++) {
        it = targets[j].it;
        try {
            var p = it.parent, lockedLayers = [];
            while (p && p.typename !== "Document") {     // unlock in this working copy only
                if (p.typename === "Layer" && p.locked) { p.locked = false; lockedLayers.push(p); }
                if (p.typename === "Layer" && !p.visible) { }
                p = p.parent;
            }
            if (it.locked) it.locked = false;
            it.remove();
            for (var k = 0; k < lockedLayers.length; k++) lockedLayers[k].locked = true;
            res.removed.push(targets[j].r);
        } catch (e3) { res.ok = false; res.mismatched.push(targets[j].r); }
    }
    var miss = 0, abs = [], mb = [];
    for (i = 0; i < doc.artboards.length; i++) abs.push(doc.artboards[i].artboardRect);
    for (i = 0; i < doc.placedItems.length; i++) {
        var gone = false;
        try { if (!doc.placedItems[i].file.exists) gone = true; } catch (e4) { gone = true; }
        if (gone) { miss++; try { mb.push(boardOf(abs, doc.placedItems[i].visibleBounds) + 1); } catch (e5) { mb.push(0); } }
    }
    res.missing_after = miss;
    res.missing_boards = mb;
    res.placed = [];                       // where each recovered image now is, and from which file
    for (j = 0; j < (spec.report || []).length; j++) {
        try {
            var pi = doc.placedItems[spec.report[j]], fp = "";
            try { fp = pi.file.fsName; } catch (e6) {}
            res.placed.push({ i: spec.report[j], path: fp, b: pi.visibleBounds });
        } catch (e7) {}
    }
    return res;
}
