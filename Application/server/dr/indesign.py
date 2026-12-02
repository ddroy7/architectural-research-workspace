"""Portfolio Studio, part 5: InDesign documents from a portfolio.

Native INDD: needs Adobe InDesign on this Mac (checked with `detect()`), driven through AppleScript and an
ExtendScript file (tools/pf_indesign.jsx). The server prepares a package folder next to the PDF export:
    <export>/InDesign/<name>.indd
    <export>/InDesign/Links/   copies of the approved project PDFs, the portfolio's Atlas pages (master + highlights,
                               without page numbers), and the covers and text pages made in Portfolio Studio as PDF
and a JSON description of every page (what is placed, where, the page number text, font, colour, side).
InDesign creates the document (facing pages, the page size, named layers), places each source PDF page in a frame
on its layer, writes the page numbers as editable text frames, saves the INDD, then the script opens it again and
reports the page count, the state of every link, the layers and the page number texts.

Placed PDFs keep their look but are not editable InDesign objects; frames, numbers and layers are.

IDML: written by the server itself (no InDesign needed to write it) with the same layout; it is checked by opening
it in InDesign when InDesign is installed (see `verify_idml`).
"""
import json
import os
import re
import shutil
import subprocess
import zipfile
from xml.sax.saxutils import escape, quoteattr

from . import atlas as atlas_mod
from . import pftool, portfolios
from .portfolio import store
from .web import HttpError, route

APP_ID = "com.adobe.InDesign"
JSX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "pf_indesign.jsx")
PT = 72 / 25.4


def detect():
    apps = [d for d in os.listdir("/Applications") if d.startswith("Adobe InDesign")] if os.path.isdir("/Applications") else []
    if not apps:
        return {"installed": False, "message": "Adobe InDesign is not installed. PDF export works without it; INDD needs InDesign."}
    try:
        r = subprocess.run(["osascript", "-e", f'tell application id "{APP_ID}" to do script "app.version" language javascript'],
                           capture_output=True, text=True, timeout=180)
        if r.returncode == 0:
            return {"installed": True, "scripting": True, "version": r.stdout.strip(), "app": apps[0]}
        return {"installed": True, "scripting": False, "app": apps[0], "message": r.stderr.strip()[-300:]}
    except Exception as e:
        return {"installed": True, "scripting": False, "app": apps[0], "message": str(e)}


@route("GET", "/api/pf/indesign")
def detect_get(req):
    return detect()


def _font_names(ps):
    for f in pftool.fonts():
        if f["postscript"] == ps:
            return f["family"], f["style"] or "Regular"
    return "Helvetica Neue", "Regular"


def build_spec(pid, export_result, folder):
    """Page by page description for InDesign and IDML, with the files copied into Links/."""
    from pypdf import PdfReader, PdfWriter
    from . import pfexport
    lay = portfolios.layout(pid)
    p = lay["portfolio"]
    st = p["settings"]
    W, H = float(st["page"]["w_mm"]), float(st["page"]["h_mm"])
    links = os.path.join(folder, "Links")
    os.makedirs(links, exist_ok=True)
    copied = {}

    def link_copy(path):
        if path not in copied:
            base = re.sub(r"[^A-Za-z0-9._ -]+", "_", os.path.basename(path))
            dst = os.path.join(links, f"{pfexport.sha(path)[:10]}-{base}")
            if not os.path.exists(dst):
                shutil.copyfile(path, dst)
            copied[path] = dst
        return copied[path]
    # Atlas (master + highlights, no numbers: InDesign writes its own number frames)
    atlas_pdf = None
    if any(it["kind"] == "atlas" for it in lay["items"]):
        t = atlas_mod.active_template(st["atlas"].get("template_id"))
        atlas_pdf = os.path.join(links, "Project_Atlas.pdf")
        atlas_mod.build_atlas(t, atlas_mod.selected_ranges(lay), st["atlas"], atlas_pdf)
        if os.path.exists(atlas_pdf + ".overlay.pdf"):
            os.remove(atlas_pdf + ".overlay.pdf")
    # covers and text pages made here, one PDF page each
    made, made_index = [], {}
    fields = portfolios.cover_fields(p)
    for page in lay["pages"]:
        s = page["source"]
        if s["type"] in ("design", "toc"):
            ops = portfolios.design_ops(s["design"], fields, W, H) if s["type"] == "design" else pfexport.toc_ops(lay, W, H, st)
            made_index[page["index"]] = len(made)
            made.append({"w_mm": W, "h_mm": H, "ops": ops})
    made_pdf = None
    if made:
        made_pdf = os.path.join(links, "Pages_made_in_Portfolio_Studio.pdf")
        pftool.overlay(made_pdf, made)
    nb = st["numbering"]
    pages = []
    for page in lay["pages"]:
        s = page["source"]
        item = next((it for it in lay["items"] if it["id"] == page["item_id"]), None)
        o = item["options"] if item else {}
        entry = {"index": page["index"], "side": page["side"], "kind": page["kind"], "label": page["label"], "place": None}
        if s["type"] == "pdf" and s.get("path"):
            src = link_copy(s["path"])
            r = PdfReader(src)
            pg = r.pages[s["page"]]
            w_pt, h_pt = float(pg.mediabox.width), float(pg.mediabox.height)
            rot = ((pg.rotation or 0) + (s.get("rotate") or 0)) % 360
            full_w = w_pt
            box_w = w_pt / 2 if s.get("split") else w_pt
            sc, tx, ty, _ = pfexport.place(box_w, h_pt, rot, W * PT, H * PT, o)
            # the full page as placed (a split page shows only its half through the frame)
            left = tx - (box_w * sc if s.get("split") == "right" else 0)
            entry["place"] = {"file": src, "page": s["page"] + 1, "layer": "Project artwork", "rotate": rot,
                              "graphic": [round((H * PT - ty - (h_pt if rot in (0, 180) else full_w) * sc) / PT, 4), round(left / PT, 4),
                                          round((H * PT - ty) / PT, 4), round((left + (full_w if rot in (0, 180) else h_pt) * sc) / PT, 4)],
                              "frame": [max(0.0, round((H * PT - ty - (h_pt if rot in (0, 180) else box_w) * sc) / PT, 4)), max(0.0, round(tx / PT, 4)),
                                        min(H, round((H * PT - ty) / PT, 4)), min(W, round((tx + (box_w if rot in (0, 180) else h_pt) * sc) / PT, 4))]}
            if page["kind"] in ("cover_front", "cover_back"):
                entry["place"]["layer"] = "Covers"
            elif page["kind"] == "extra":
                entry["place"]["layer"] = "Additional pages"
        elif s["type"] == "atlas" and atlas_pdf:
            entry["place"] = {"file": atlas_pdf, "page": s["page"] + 1, "layer": "Project Atlas", "rotate": 0,
                              "graphic": [0, 0, H, W], "frame": [0, 0, H, W]}
        elif s["type"] in ("design", "toc") and made_pdf:
            entry["place"] = {"file": made_pdf, "page": made_index[page["index"]] + 1,
                              "layer": "Covers" if page["kind"].startswith("cover") else "Additional pages", "rotate": 0,
                              "graphic": [0, 0, H, W], "frame": [0, 0, H, W]}
        elif s["type"] == "image" and s.get("path"):
            src = link_copy(s["path"])
            entry["place"] = {"file": src, "page": 1, "layer": "Covers" if page["kind"].startswith("cover") else "Additional pages",
                              "rotate": 0, "graphic": None, "frame": [0, 0, H, W], "fit": "proportional"}
        masks = pfexport.mask_ops(page, item, W, H)
        if masks:
            entry["masks"] = [{"bounds": [m["y"], m["x"], m["y"] + m["h"], m["x"] + m["w"]], "color": m["fill"]} for m in masks]
        if page["label"]:
            nstyle = (export_result or {}).get("number_styles", {}).get(str(page["index"]))
            all_ops = pfexport.number_ops({**page, "_item_options": o}, st, W, H, nstyle)
            ops = all_ops[-1]
            fam, style = _font_names(ops["font"])
            entry["number"] = {"text": page["label"], "x": ops["x"], "y": ops["y"], "anchor": ops["anchor"], "family": fam,
                               "style": style, "size_pt": ops["size_pt"], "color": ops["fill"], "opacity": ops["opacity"]}
            if len(all_ops) > 1:        # the plate behind a number on a busy background
                pl = all_ops[0]
                entry.setdefault("masks", []).append({"bounds": [pl["y"], pl["x"], pl["y"] + pl["h"], pl["x"] + pl["w"]],
                                                      "color": pl["fill"], "opacity": pl["opacity"], "plate": True})
        pages.append(entry)
    # InDesign sections: each run of consecutive numbers with one style, prefix and padding becomes a section that starts
    # with our number, so the number frames can hold InDesign's own automatic page number
    styles = {"roman_lower": "LOWER_ROMAN", "roman_upper": "UPPER_ROMAN"}
    zeros_style = {0: "ARABIC", 1: "ARABIC", 2: "SINGLE_LEADING_ZEROS", 3: "DOUBLE_LEADING_ZEROS", 4: "TRIPLE_LEADING_ZEROS"}
    sections, run = [], None
    zeros_default = st["numbering"]["zeros"]
    for page, entry in zip(lay["pages"], pages):
        n = page["number"]
        if n is None:
            run = None
            continue
        item = next((it for it in lay["items"] if it["id"] == page["item_id"]), None)
        zeros = (item["options"].get("zeros") if item and item["options"].get("zeros") is not None else zeros_default)
        style = styles.get(page["style"]) or zeros_style.get(int(zeros or 0))
        key = (style, page["prefix"])
        if run and run["key"] == key and n == run["number"] + (page["index"] - run["start_index"]):
            pass
        elif style:
            run = {"key": key, "start_index": page["index"], "number": n, "style": style, "prefix": page["prefix"]}
            sections.append(run)
        else:
            run = None
        if run and entry.get("number"):
            entry["number"]["auto"] = True
    for sct in sections:
        sct.pop("key", None)
    return {"name": p["name"], "w_mm": W, "h_mm": H, "pages": pages, "sections": sections,
            "layers": ["Guides and layout", "Covers", "Additional pages", "Project artwork", "Project Atlas", "Page numbering"],
            "links": sorted(set(copied.values()) | ({atlas_pdf} if atlas_pdf else set()) | ({made_pdf} if made_pdf else set()))}


def run_jsx(spec_path, out_indd, out_pdf=None, idml_in=None):
    args = [spec_path, out_indd, out_pdf or "", idml_in or ""]
    script = f'tell application id "{APP_ID}" to do script (POSIX file {json.dumps(JSX)}) language javascript with arguments {{{", ".join(json.dumps(a) for a in args)}}}'
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=1800)
    out = (r.stdout or "").strip()
    if r.returncode != 0 or not out.startswith("{"):
        raise HttpError(500, "InDesign did not finish: " + (r.stderr or out)[-500:])
    return json.loads(out)


def export(pid, pdf_result, kinds=("indd", "idml")):
    """Writes the InDesign package next to a PDF export (pdf_result from pfexport.export)."""
    det = detect()
    folder = os.path.join(pdf_result["folder"], "InDesign")
    os.makedirs(folder, exist_ok=True)
    spec = build_spec(pid, pdf_result, folder)
    spec_path = os.path.join(folder, "layout.json")
    with open(spec_path, "w", encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False, indent=1)
    safe = re.sub(r"[^A-Za-z0-9 _-]+", "", spec["name"]).strip().replace(" ", "_")[:60] or "Portfolio"
    res = {"folder": folder, "installed": det.get("installed", False), "scripting": det.get("scripting", False)}
    if "idml" in kinds:
        idml = os.path.join(folder, f"{safe}.idml")
        write_idml(spec, idml)
        res["idml"] = idml
    if "indd" in kinds:
        if not det.get("scripting"):
            res["indd_error"] = det.get("message") or "InDesign scripting is not available"
        else:
            indd = os.path.join(folder, f"{safe}.indd")
            proof = os.path.join(folder, f"{safe}_from_InDesign.pdf")
            res["indd"] = indd
            res["indd_check"] = run_jsx(spec_path, indd, proof)
            res["indd_pdf"] = proof if os.path.exists(proof) else None
    if res.get("idml") and det.get("scripting"):
        idml_pdf = os.path.join(folder, f"{safe}_from_IDML.pdf")
        res["idml_check"] = run_jsx(spec_path, os.path.join(folder, f"{safe}_from_IDML.indd"), idml_pdf, res["idml"])
        res["idml_pdf"] = idml_pdf if os.path.exists(idml_pdf) else None
    from . import db
    for k in ("indd", "idml"):
        if res.get(k) and os.path.exists(res[k]):
            from .pfexport import sha
            db.insert("pf_exports", {"portfolio_id": pid, "kind": k, "path": res[k], "size": os.path.getsize(res[k]),
                                     "sha256": sha(res[k]), "pages": len(spec["pages"]),
                                     "manifest": json.dumps({"check": res.get(f"{k}_check"), "links": spec["links"]}),
                                     "created_at": db.now()})
    return res


# ------------------------------------------------------------------ IDML (written without InDesign)

def _hex_rgb(h):
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


def write_idml(spec, out):
    """A minimal IDML package: one spread per pair of facing pages, a frame with a placed PDF page per page, and a
    text frame with its page number. Coordinates in points; IDML spreads have their origin in the spread centre."""
    W, H = spec["w_mm"] * PT, spec["h_mm"] * PT
    pages = spec["pages"]
    layers = spec["layers"]
    layer_id = {name: f"ua{i + 1}" for i, name in enumerate(layers)}
    spreads, sp = [], []
    for p in pages:          # facing pages: page 1 alone on the right, then left+right pairs
        if p["index"] == 0 or (p["side"] == "left" and sp):
            if sp:
                spreads.append(sp)
            sp = []
        sp.append(p)
    if sp:
        spreads.append(sp)
    stories, spread_files, colors = [], [], {}
    uid = [1000]

    def nid():
        uid[0] += 1
        return f"u{uid[0]:x}"
    for si, sp in enumerate(spreads):
        sid = f"sp{si + 1}"
        items = []
        page_xml = []
        for k, p in enumerate(sp):
            # page position inside the spread (spread origin = centre of the spine)
            left = 0.0 if p["side"] == "right" else -W
            pid_ = nid()
            page_xml.append(f'<Page Self="{pid_}" Name="{p["index"] + 1}" AppliedMaster="n" ItemTransform="1 0 0 1 {left:.4f} {-H / 2:.4f}" '
                            f'GeometricBounds="0 0 {H:.4f} {W:.4f}" OverrideList="" TabOrder="" GridStartingPoint="TopOutside" UseMasterGrid="true">'
                            '<Properties><Descriptor type="list"><ListItem type="string"></ListItem><ListItem type="enumeration">Arabic</ListItem>'
                            '<ListItem type="boolean">true</ListItem><ListItem type="boolean">false</ListItem><ListItem type="long">1</ListItem>'
                            '<ListItem type="string"></ListItem></Descriptor><PageColor type="enumeration">UseMasterColor</PageColor></Properties>'
                            '<MarginPreference ColumnCount="1" ColumnGutter="12" Top="0" Bottom="0" Left="0" Right="0" ColumnDirection="Horizontal" ColumnsPositions="0 0"/></Page>')
            ox, oy = left, -H / 2
            pl = p.get("place")
            if pl and pl.get("file") and pl.get("frame"):
                fy1, fx1, fy2, fx2 = [v * PT for v in pl["frame"]]
                rid, gid, lid = nid(), nid(), nid()
                uri = "file:" + pl["file"].replace(" ", "%20")
                if pl.get("graphic"):
                    gy1, gx1, gy2, gx2 = [v * PT for v in pl["graphic"]]
                else:
                    gy1, gx1, gy2, gx2 = fy1, fx1, fy2, fx2
                is_pdf = pl["file"].lower().endswith(".pdf")
                gtag = "PDF" if is_pdf else "Image"
                extra = (f'<PDFAttribute PageNumber="{pl["page"]}" PDFCrop="CropMedia" TransparentBackground="true"/>' if is_pdf else "")
                items.append(
                    f'<Rectangle Self="{rid}" ItemLayer="{layer_id[pl["layer"]]}" StrokeWeight="0" ContentType="GraphicType" '
                    f'ItemTransform="1 0 0 1 {ox:.4f} {oy:.4f}">'
                    f'<Properties><PathGeometry><GeometryPathType PathOpen="false"><PathPointArray>'
                    f'<PathPointType Anchor="{fx1:.4f} {fy1:.4f}" LeftDirection="{fx1:.4f} {fy1:.4f}" RightDirection="{fx1:.4f} {fy1:.4f}"/>'
                    f'<PathPointType Anchor="{fx1:.4f} {fy2:.4f}" LeftDirection="{fx1:.4f} {fy2:.4f}" RightDirection="{fx1:.4f} {fy2:.4f}"/>'
                    f'<PathPointType Anchor="{fx2:.4f} {fy2:.4f}" LeftDirection="{fx2:.4f} {fy2:.4f}" RightDirection="{fx2:.4f} {fy2:.4f}"/>'
                    f'<PathPointType Anchor="{fx2:.4f} {fy1:.4f}" LeftDirection="{fx2:.4f} {fy1:.4f}" RightDirection="{fx2:.4f} {fy1:.4f}"/>'
                    f'</PathPointArray></GeometryPathType></PathGeometry></Properties>'
                    f'<{gtag} Self="{gid}" ItemTransform="1 0 0 1 {gx1:.4f} {gy1:.4f}">'
                    f'<Properties><GraphicBounds Left="0" Top="0" Right="{gx2 - gx1:.4f}" Bottom="{gy2 - gy1:.4f}"/></Properties>'
                    f'{extra}<Link Self="{lid}" LinkResourceURI={quoteattr(uri)} StoredState="Normal" LinkResourceFormat="$ID/{"Adobe Portable Document Format (PDF)" if is_pdf else "PNG"}"/>'
                    f'</{gtag}></Rectangle>')
            for mk in p.get("masks") or []:
                y1, x1, y2, x2 = [v * PT for v in mk["bounds"]]
                cname = "Color/PF " + mk["color"].lstrip("#").upper()
                colors[cname] = mk["color"]
                items.append(
                    f'<Rectangle Self="{nid()}" ItemLayer="{layer_id["Page numbering"]}" StrokeWeight="0" FillColor={quoteattr(cname)} '
                    f'ContentType="Unassigned" ItemTransform="1 0 0 1 {ox:.4f} {oy:.4f}"><Properties><PathGeometry><GeometryPathType PathOpen="false"><PathPointArray>'
                    f'<PathPointType Anchor="{x1:.4f} {y1:.4f}" LeftDirection="{x1:.4f} {y1:.4f}" RightDirection="{x1:.4f} {y1:.4f}"/>'
                    f'<PathPointType Anchor="{x1:.4f} {y2:.4f}" LeftDirection="{x1:.4f} {y2:.4f}" RightDirection="{x1:.4f} {y2:.4f}"/>'
                    f'<PathPointType Anchor="{x2:.4f} {y2:.4f}" LeftDirection="{x2:.4f} {y2:.4f}" RightDirection="{x2:.4f} {y2:.4f}"/>'
                    f'<PathPointType Anchor="{x2:.4f} {y1:.4f}" LeftDirection="{x2:.4f} {y1:.4f}" RightDirection="{x2:.4f} {y1:.4f}"/>'
                    f'</PathPointArray></GeometryPathType></PathGeometry></Properties>'
                    + (f'<TransparencySetting><BlendingSetting Opacity="{round(mk["opacity"] * 100)}"/></TransparencySetting>' if mk.get("opacity", 1) < 1 else "")
                    + '</Rectangle>')
            nb = p.get("number")
            if nb:
                tid, stid = nid(), nid()
                wbox = 40 * PT
                x = nb["x"] * PT
                x1 = x - wbox if nb["anchor"] == "end" else (x - wbox / 2 if nb["anchor"] == "middle" else x)
                y2 = nb["y"] * PT + nb["size_pt"] * 0.3
                y1 = y2 - nb["size_pt"] * 1.4
                cname = "Color/PF " + nb["color"].lstrip("#").upper()
                colors[cname] = nb["color"]
                just = {"end": "RightAlign", "middle": "CenterAlign"}.get(nb["anchor"], "LeftAlign")
                items.append(
                    f'<TextFrame Self="{tid}" ParentStory="{stid}" ContentType="TextType" ItemLayer="{layer_id["Page numbering"]}" '
                    f'ItemTransform="1 0 0 1 {ox:.4f} {oy:.4f}"><Properties><PathGeometry><GeometryPathType PathOpen="false"><PathPointArray>'
                    f'<PathPointType Anchor="{x1:.4f} {y1:.4f}" LeftDirection="{x1:.4f} {y1:.4f}" RightDirection="{x1:.4f} {y1:.4f}"/>'
                    f'<PathPointType Anchor="{x1:.4f} {y2:.4f}" LeftDirection="{x1:.4f} {y2:.4f}" RightDirection="{x1:.4f} {y2:.4f}"/>'
                    f'<PathPointType Anchor="{x1 + wbox:.4f} {y2:.4f}" LeftDirection="{x1 + wbox:.4f} {y2:.4f}" RightDirection="{x1 + wbox:.4f} {y2:.4f}"/>'
                    f'<PathPointType Anchor="{x1 + wbox:.4f} {y1:.4f}" LeftDirection="{x1 + wbox:.4f} {y1:.4f}" RightDirection="{x1 + wbox:.4f} {y1:.4f}"/>'
                    f'</PathPointArray></GeometryPathType></PathGeometry></Properties>'
                    f'<TextFramePreference VerticalJustification="BottomAlign" InsetSpacing="0 0 0 0"/></TextFrame>')
                stories.append((stid, nb, just, cname))
        spread_files.append((sid, f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                             f'<idPkg:Spread xmlns:idPkg="http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging" DOMVersion="18.0">'
                             f'<Spread Self="{sid}" PageCount="{len(sp)}" BindingLocation="{0 if sp[0]["side"] == "right" else 1}" '
                             f'AllowPageShuffle="true" ItemTransform="1 0 0 1 0 0" ShowMasterItems="true">'
                             f'<FlattenerPreference/>{"".join(page_xml)}{"".join(items)}</Spread></idPkg:Spread>'))
    ns = 'xmlns:idPkg="http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging" DOMVersion="18.0"'
    fonts = sorted({(nb["family"], nb["style"]) for _, nb, _, _ in stories})
    color_xml = "".join(f'<Color Self={quoteattr(c)} Model="Process" Space="RGB" ColorValue="{" ".join(str(v) for v in _hex_rgb(h))}" '
                        f'ColorOverride="Normal" AlternateSpace="NoAlternateColor" AlternateColorValue="" Name={quoteattr(c[6:])} '
                        f'ColorEditable="true" ColorRemovable="true" Visible="true" SwatchCreatorID="7937"/>' for c, h in colors.items())
    graphic = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><idPkg:Graphic {ns}>'
               '<Color Self="Color/Black" Model="Process" Space="CMYK" ColorValue="0 0 0 100" ColorOverride="Specialblack" '
               'AlternateSpace="NoAlternateColor" AlternateColorValue="" Name="Black" ColorEditable="false" ColorRemovable="false" Visible="true" SwatchCreatorID="7937"/>'
               '<Color Self="Color/Paper" Model="Process" Space="CMYK" ColorValue="0 0 0 0" ColorOverride="Specialpaper" '
               'AlternateSpace="NoAlternateColor" AlternateColorValue="" Name="Paper" ColorEditable="true" ColorRemovable="false" Visible="true" SwatchCreatorID="7937"/>'
               f'{color_xml}<Swatch Self="Swatch/None" Name="None" ColorEditable="false" ColorRemovable="false" Visible="true" SwatchCreatorID="7937"/>'
               '<StrokeStyle Self="StrokeStyle/$ID/Solid" Name="$ID/Solid"/></idPkg:Graphic>')
    fonts_xml = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><idPkg:Fonts {ns}>' +
                 "".join(f'<FontFamily Self="di{i}" Name={quoteattr(fam)}><Font Self="di{i}f" FontFamily={quoteattr(fam)} Name={quoteattr(fam + " " + sty)} '
                         f'FontStyleName={quoteattr(sty)} FontType="OpenTypeCFF" Status="Installed"/></FontFamily>' for i, (fam, sty) in enumerate(fonts)) +
                 "</idPkg:Fonts>")
    styles = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><idPkg:Styles {ns}>'
              '<RootCharacterStyleGroup Self="rcs"><CharacterStyle Self="CharacterStyle/$ID/[No character style]" Name="$ID/[No character style]"/></RootCharacterStyleGroup>'
              '<RootParagraphStyleGroup Self="rps"><ParagraphStyle Self="ParagraphStyle/$ID/[No paragraph style]" Name="$ID/[No paragraph style]"/>'
              '<ParagraphStyle Self="ParagraphStyle/Page number" Name="Page number"/></RootParagraphStyleGroup>'
              '<RootObjectStyleGroup Self="ros"><ObjectStyle Self="ObjectStyle/$ID/[None]" Name="$ID/[None]"/></RootObjectStyleGroup>'
              '</idPkg:Styles>')
    prefs = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><idPkg:Preferences {ns}>'
             f'<DocumentPreference PageHeight="{H:.4f}" PageWidth="{W:.4f}" PagesPerDocument="1" FacingPages="true" '
             'DocumentBleedTopOffset="0" DocumentBleedBottomOffset="0" DocumentBleedInsideOrLeftOffset="0" DocumentBleedOutsideOrRightOffset="0" '
             'PageBinding="LeftToRight" AllowPageShuffle="true"/>'
             '<ViewPreference HorizontalMeasurementUnits="Millimeters" VerticalMeasurementUnits="Millimeters" RulerOrigin="PageOrigin"/>'
             '</idPkg:Preferences>')
    story_files = []
    for stid, nb, just, cname in stories:
        story_files.append((stid, f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><idPkg:Story {ns}>'
                            f'<Story Self="{stid}" AppliedTOCStyle="n" TrackChanges="false" StoryTitle="Page number" AppliedNamedGrid="n">'
                            f'<ParagraphStyleRange AppliedParagraphStyle="ParagraphStyle/Page number" Justification="{just}">'
                            f'<CharacterStyleRange AppliedCharacterStyle="CharacterStyle/$ID/[No character style]" AppliedFont={quoteattr(nb["family"])} '
                            f'FontStyle={quoteattr(nb["style"])} PointSize="{nb["size_pt"]}" FillColor={quoteattr(cname)} FillTint="{round(nb["opacity"] * 100)}">'
                            f'<Content>{escape(nb["text"])}</Content></CharacterStyleRange></ParagraphStyleRange></Story></idPkg:Story>'))
    layer_xml = "".join(f'<Layer Self="{layer_id[n]}" Name={quoteattr(n)} Visible="true" Locked="false" IgnoreWrap="false" ShowGuides="true" '
                        f'LockGuides="false" UI="true" Expendable="true" Printable="{"false" if n.startswith("Guides") else "true"}">'
                        '<Properties><LayerColor type="enumeration">LightBlue</LayerColor></Properties></Layer>' for n in layers)
    design = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><?aid style="50" type="document" readerVersion="6.0" featureSet="257" product="18.0(0)"?>'
              f'<Document xmlns:idPkg="http://ns.adobe.com/AdobeInDesign/idml/1.0/packaging" DOMVersion="18.0" Self="d" StoryList="{" ".join(s for s, _ in story_files)}" '
              'ZeroPoint="0 0" ActiveLayer="ua1" CMYKProfile="Coated FOGRA39 (ISO 12647-2:2004)" RGBProfile="sRGB IEC61966-2.1" SolidColorIntent="UseColorSettings" '
              'AfterBlendingIntent="UseColorSettings" DefaultImageIntent="UseColorSettings" RGBPolicy="PreserveEmbeddedProfiles" CMYKPolicy="CombinationOfPreserveAndSafeCmyk" AccurateLABSpots="false">'
              f'{layer_xml}'
              '<idPkg:Graphic src="Resources/Graphic.xml"/><idPkg:Fonts src="Resources/Fonts.xml"/><idPkg:Styles src="Resources/Styles.xml"/>'
              '<idPkg:Preferences src="Resources/Preferences.xml"/>'
              + "".join(f'<idPkg:Spread src="Spreads/Spread_{s}.xml"/>' for s, _ in spread_files)
              + "".join(f'<idPkg:Story src="Stories/Story_{s}.xml"/>' for s, _ in story_files)
              + '<Section Self="sec1" Length="%d" Name="" PageNumberStyle="Arabic" ContinueNumbering="false" IncludeSectionPrefix="false" PageStart="%s" Marker="" SectionPrefix=""/>'
              % (len(pages), "u1001")
              + "</Document>")
    first_page = re.search(r'<Page Self="([^"]+)"', spread_files[0][1]).group(1) if spread_files else "u1001"
    design = design.replace('PageStart="u1001"', f'PageStart="{first_page}"')
    tmp = out + ".tmp"
    with zipfile.ZipFile(tmp, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/vnd.adobe.indesign-idml-package", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                   '<rootfile full-path="designmap.xml" media-type="text/xml"/></rootfiles></container>', compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("designmap.xml", design, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("Resources/Graphic.xml", graphic, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("Resources/Fonts.xml", fonts_xml, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("Resources/Styles.xml", styles, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("Resources/Preferences.xml", prefs, compress_type=zipfile.ZIP_DEFLATED)
        for sid, xml in spread_files:
            z.writestr(f"Spreads/Spread_{sid}.xml", xml, compress_type=zipfile.ZIP_DEFLATED)
        for stid, xml in story_files:
            z.writestr(f"Stories/Story_{stid}.xml", xml, compress_type=zipfile.ZIP_DEFLATED)
    os.replace(tmp, out)
    return out


@route("POST", r"/api/pf/portfolios/(?P<id>\d+)/indesign")
def indesign_export(req):
    """Exports the PDFs first (the InDesign package sits in the same folder), then the INDD and/or IDML."""
    from . import pfexport
    pid = portfolios._portfolio(int(req.params["id"]))["id"]
    res = pfexport.export(pid, None, tuple(req.body.get("pdf_kinds") or ("single",)), req.body.get("preset"))
    res["indesign"] = export(pid, res, req.body.get("kinds") or ["indd", "idml"])
    return res
