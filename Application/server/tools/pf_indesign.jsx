// Portfolio Studio -> Adobe InDesign. Run by dr/indesign.py through AppleScript:
//   do script <this file> language javascript with arguments {specPath, outIndd, outPdf, idmlIn}
// Builds (or, with idmlIn, opens an IDML) a document without a window, saves the INDD, optionally exports a PDF
// from InDesign, then opens the saved INDD again and returns a JSON report. Only documents this script creates or
// opens are touched; other open documents are left alone.

function readText(p) { var f = File(p); f.encoding = "UTF-8"; f.open("r"); var t = f.read(); f.close(); return t; }
function q(s) {
    var t = String(s).replace(/\\/g, "\\\\").replace(/"/g, '\\"'), out = "";
    for (var i = 0; i < t.length; i++) { var c = t.charCodeAt(i); out += c < 32 ? "\\u" + ("000" + c.toString(16)).slice(-4) : t.charAt(i); }
    return '"' + out + '"';
}
function toJSON(v) {
    if (v === null || v === undefined) return "null";
    if (typeof v === "number" || typeof v === "boolean") return String(v);
    if (typeof v === "string") return q(v);
    if (v instanceof Array) { var a = []; for (var i = 0; i < v.length; i++) a.push(toJSON(v[i])); return "[" + a.join(",") + "]"; }
    var o = []; for (var k in v) if (v.hasOwnProperty(k)) o.push(q(k) + ":" + toJSON(v[k])); return "{" + o.join(",") + "}";
}

var ARGS = arguments;
(function () {
    var specPath = ARGS[0], outIndd = ARGS[1], outPdf = ARGS[2], idmlIn = ARGS[3];
    var report = { ok: false };
    var oldLevel = app.scriptPreferences.userInteractionLevel;
    app.scriptPreferences.userInteractionLevel = UserInteractionLevels.NEVER_INTERACT;
    var doc = null;
    try {
        var spec = eval("(" + readText(specPath) + ")");
        if (idmlIn) {
            doc = app.open(File(idmlIn), false);
            report.opened_idml = true;
        } else {
            doc = app.documents.add(false);
            doc.viewPreferences.horizontalMeasurementUnits = MeasurementUnits.MILLIMETERS;
            doc.viewPreferences.verticalMeasurementUnits = MeasurementUnits.MILLIMETERS;
            doc.viewPreferences.rulerOrigin = RulerOrigin.SPREAD_ORIGIN;   // page.bounds and geometricBounds both in spread coordinates
            doc.documentPreferences.facingPages = true;
            doc.documentPreferences.pageWidth = spec.w_mm;
            doc.documentPreferences.pageHeight = spec.h_mm;
            doc.documentPreferences.pagesPerDocument = spec.pages.length;
            doc.documentPreferences.documentBleedUniformSize = true;
            doc.documentPreferences.documentBleedTopOffset = 0;
            var mp = doc.masterSpreads.item(0).pages;
            for (var m = 0; m < mp.length; m++) { mp[m].marginPreferences.top = 0; mp[m].marginPreferences.bottom = 0; mp[m].marginPreferences.left = 0; mp[m].marginPreferences.right = 0; }
            // layers: the first one is renamed, the others are added on top, in the order of the list
            doc.layers.item(0).name = spec.layers[0];
            for (var l = 1; l < spec.layers.length; l++) doc.layers.add({ name: spec.layers[l] });
            doc.layers.itemByName(spec.layers[0]).printable = false;
            var colors = {};
            // sections with our start numbers, so number frames can use InDesign's automatic page number
            for (var si = 0; spec.sections && si < spec.sections.length; si++) {
                var sc = spec.sections[si], spg = doc.pages.item(sc.start_index), sec = null;
                for (var sk = 0; sk < doc.sections.length; sk++) if (doc.sections.item(sk).pageStart == spg) sec = doc.sections.item(sk);
                if (!sec) sec = doc.sections.add(spg);
                sec.continueNumbering = false;
                sec.pageNumberStart = sc.number;
                sec.pageNumberStyle = PageNumberStyle[sc.style];
                sec.sectionPrefix = sc.prefix || "";
                sec.includeSectionPrefix = !!sc.prefix;
            }
            for (var i = 0; i < spec.pages.length; i++) {
                var p = spec.pages[i], pg = doc.pages.item(p.index);
                // positions are given per page; InDesign may use spread coordinates, so shift by the page's own place
                var pb = pg.bounds, oy = pb[0], ox = pb[1];
                function sh(b) { return b ? [b[0] + oy, b[1] + ox, b[2] + oy, b[3] + ox] : b; }
                if (p.place) {
                    var lay = doc.layers.itemByName(p.place.layer);
                    var r = pg.rectangles.add(lay);
                    r.geometricBounds = sh(p.place.frame);
                    r.strokeWeight = 0;
                    r.name = "Page " + (p.index + 1) + " artwork";
                    var isPdf = /\.pdf$/i.test(p.place.file);
                    if (isPdf) {
                        app.pdfPlacePreferences.pageNumber = p.place.page;
                        app.pdfPlacePreferences.pdfCrop = PDFCrop.CROP_MEDIA;
                        app.pdfPlacePreferences.transparentBackground = true;
                    }
                    r.place(File(p.place.file));
                    var g = r.allGraphics[0];
                    if (p.place.rotate) {
                        g.rotationAngle = -p.place.rotate;
                        r.fit(FitOptions.PROPORTIONALLY); r.fit(FitOptions.CENTER_CONTENT);
                    } else if (p.place.graphic) {
                        g.geometricBounds = sh(p.place.graphic);
                    } else {
                        r.fit(FitOptions.PROPORTIONALLY); r.fit(FitOptions.CENTER_CONTENT);
                    }
                }
                for (var mi = 0; p.masks && mi < p.masks.length; mi++) {
                    var mk = p.masks[mi], mhex = mk.color.replace("#", "").toUpperCase();
                    if (!colors[mhex]) {
                        var mc = doc.colors.itemByName("PF " + mhex);
                        if (!mc.isValid) mc = doc.colors.add({ name: "PF " + mhex, model: ColorModel.PROCESS, space: ColorSpace.RGB,
                            colorValue: [parseInt(mhex.substr(0, 2), 16), parseInt(mhex.substr(2, 2), 16), parseInt(mhex.substr(4, 2), 16)] });
                        colors[mhex] = mc;
                    }
                    var mr = pg.rectangles.add(doc.layers.itemByName("Page numbering"));
                    mr.geometricBounds = sh(mk.bounds);
                    mr.strokeWeight = 0;
                    mr.fillColor = colors[mhex];
                    mr.name = mk.plate ? "Plate behind the page number" : "Mask over a printed page number";
                    if (mk.opacity !== undefined && mk.opacity < 1) mr.transparencySettings.blendingSettings.opacity = Math.round(mk.opacity * 100);
                }
                if (p.number) {
                    var n = p.number, w = 40;
                    var x1 = n.anchor == "end" ? n.x - w : (n.anchor == "middle" ? n.x - w / 2 : n.x);
                    var y2 = n.y + n.size_pt * 0.3528 * 0.3, y1 = y2 - n.size_pt * 0.3528 * 1.4;
                    var tf = pg.textFrames.add(doc.layers.itemByName("Page numbering"));
                    tf.geometricBounds = sh([y1, x1, y2, x1 + w]);
                    tf.name = "Page number " + n.text;
                    tf.textFramePreferences.insetSpacing = [0, 0, 0, 0];
                    tf.textFramePreferences.verticalJustification = VerticalJustification.BOTTOM_ALIGN;
                    if (n.auto) tf.contents = SpecialCharacters.AUTO_PAGE_NUMBER; else tf.contents = n.text;
                    var t = tf.texts.item(0);
                    var f = app.fonts.itemByName(n.family + "\t" + n.style);
                    t.appliedFont = f.isValid ? f : n.family;
                    if (f.isValid) t.fontStyle = n.style;
                    t.pointSize = n.size_pt;
                    t.justification = n.anchor == "end" ? Justification.RIGHT_ALIGN : (n.anchor == "middle" ? Justification.CENTER_ALIGN : Justification.LEFT_ALIGN);
                    var hex = n.color.replace("#", "").toUpperCase();
                    if (!colors[hex]) {
                        var cname = "PF " + hex, c = doc.colors.itemByName(cname);
                        if (!c.isValid) c = doc.colors.add({ name: cname, model: ColorModel.PROCESS, space: ColorSpace.RGB,
                            colorValue: [parseInt(hex.substr(0, 2), 16), parseInt(hex.substr(2, 2), 16), parseInt(hex.substr(4, 2), 16)] });
                        colors[hex] = c;
                    }
                    t.fillColor = colors[hex];
                    t.fillTint = Math.round(n.opacity * 100);
                }
            }
        }
        doc.save(File(outIndd));
        if (outPdf) {
            var preset = app.pdfExportPresets.itemByName("[High Quality Print]");
            doc.exportFile(ExportFormat.PDF_TYPE, File(outPdf), false, preset);
        }
        doc.close(SaveOptions.NO);
        doc = null;
        // check: open the saved file again
        var d2 = app.open(File(outIndd), false);
        report.pages = d2.pages.length;
        report.facing = d2.documentPreferences.facingPages;
        d2.viewPreferences.horizontalMeasurementUnits = MeasurementUnits.MILLIMETERS;
        d2.viewPreferences.verticalMeasurementUnits = MeasurementUnits.MILLIMETERS;
        report.page_mm = [d2.documentPreferences.pageWidth, d2.documentPreferences.pageHeight];
        report.spreads = d2.spreads.length;
        var bad = [], names = [];
        for (var k = 0; k < d2.links.length; k++) {
            var lk = d2.links.item(k);
            if (lk.status != LinkStatus.NORMAL) bad.push(lk.name + " (" + lk.status + ")");
        }
        report.links = d2.links.length;
        report.links_not_ok = bad;
        for (var j = 0; j < d2.layers.length; j++) names.push(d2.layers.item(j).name);
        report.layers = names;
        var nums = [], numLayer = d2.layers.itemByName("Page numbering");
        for (var pi = 0; pi < d2.pages.length; pi++) {
            var tfs = d2.pages.item(pi).textFrames;
            for (var ti = 0; ti < tfs.length; ti++) {
                if (tfs.item(ti).itemLayer == numLayer) {
                    var tc = tfs.item(ti).contents;
                    var isAuto = tc == SpecialCharacters.AUTO_PAGE_NUMBER || typeof tc != "string" || (tc.length == 1 && tc.charCodeAt(0) < 32);
                    if (isAuto)
                        nums.push([pi, d2.pages.item(pi).name, "auto"]);
                    else nums.push([pi, tc, "text"]);
                }
            }
        }
        report.numbers = nums;
        var missing = [];
        for (var fi = 0; fi < d2.fonts.length; fi++) if (d2.fonts.item(fi).status != FontStatus.INSTALLED) missing.push(d2.fonts.item(fi).name);
        report.fonts_missing = missing;
        report.graphics = d2.allGraphics.length;
        d2.close(SaveOptions.NO);
        report.ok = true;
    } catch (e) {
        report.error = String(e) + (e.line ? " (line " + e.line + ")" : "");
        if (doc) { try { doc.close(SaveOptions.NO); } catch (e2) {} }
    }
    app.scriptPreferences.userInteractionLevel = oldLevel;
    return toJSON(report);
})();
