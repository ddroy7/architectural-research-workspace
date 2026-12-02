"""Portfolio Studio, part 3: the Project Atlas as the graphical contents page.

The master is an approved Atlas build (a folder with ProjectAtlas_Final_RGB.pdf and ProjectAtlas_Final.svg): its Illustrator PDF (two A3 pages) is copied
into Data/Portfolio Studio/atlas/T<n>/ and never changed. A map is made once from the same build's SVG, by
permanent project ID: the name, the page field, the strand, the marker, and the node labels that sit above the
strands. Because the SVG and the PDF come from one build, the coordinates are exact; nothing is recognised
visually.

For a portfolio the Atlas pages are the master pages with one overlay page laid over each (pypdf merge).
The default is: a solid grey band without outline behind each selected row, a round outline
around its symbol, and its page range in the empty page column of the contents master; nothing else changes.
Optional, as before: for selected projects the name redrawn in bold on a paper-coloured box of its size, the strand redrawn thicker in
its colour (the node labels are redrawn above it, as in the master), optionally the featured ring, and the page
field "p. —" covered and replaced by the page range. Unselected projects are untouched unless dimming is chosen.
Links from names to project pages are returned for the export.
"""
import hashlib
import json
import os
import re
import shutil
import xml.etree.ElementTree as ET

from . import db, paths, pftool
from .api import need
from .web import HttpError, Response, route

NS = "{http://www.w3.org/2000/svg}"
PT_PER_MM = 72 / 25.4


def _font(family, weight, italic=False):
    fam = (family or "").strip().strip("'\"")
    if fam.startswith("Menlo"):
        return "Menlo-Bold" if int(weight or 400) >= 600 else "Menlo-Regular"
    w = int(weight or 400)
    if italic:
        return "HelveticaNeue-BoldItalic" if w >= 600 else "HelveticaNeue-Italic"
    return {500: "HelveticaNeue-Medium", 700: "HelveticaNeue-Bold", 300: "HelveticaNeue-Light"}.get(w, "HelveticaNeue")


def _text_op(e, parent=None):
    txt = "".join(e.itertext())
    size_mm = float(e.get("font-size"))
    weight = e.get("font-weight") or "400"
    tsp = e.find(NS + "tspan")
    if tsp is not None and tsp.get("font-weight"):
        weight = tsp.get("font-weight")
    return {"op": "text", "x": float(e.get("x")), "y": float(e.get("y")), "text": txt.replace("†", "").rstrip(),
            "font": _font(e.get("font-family"), weight, e.get("font-style") == "italic"),
            "size_pt": round(size_mm / 0.352778, 3), "size_mm": size_mm, "fill": e.get("fill") or "#000000",
            "anchor": e.get("text-anchor") or "start", "tracking_mm": float(e.get("letter-spacing") or 0)}


def build_map(svg_path):
    root = ET.parse(svg_path).getroot()
    groups = {g.get("id"): g for g in root.findall(NS + "g")}
    def grp(name):
        return groups.get(name.replace(" ", "_")) or ET.Element("g")
    paper = "#FAF9F6"
    for r in grp("02 Background").iter(NS + "rect"):
        paper = r.get("fill") or paper
        break
    rows = {}
    for gname in ("04 Project Names", "09 Page References", "05 Project Typology", "03 Timeline"):
        for e in grp(gname).iter(NS + "text"):
            rows.setdefault(round(float(e.get("y")), 2), []).append((gname, e))
    projects = {}
    for y, els in rows.items():
        ids = [e for g, e in els if g == "04 Project Names" and re.fullmatch(r"P\d+", "".join(e.itertext()).strip())]
        if not ids:
            continue
        pid = "".join(ids[0].itertext()).strip()
        names = [e for g, e in els if g == "04 Project Names" and e is not ids[0]]
        pages = [e for g, e in els if g == "09 Page References"]
        typ = [e for g, e in els if g == "05 Project Typology"]
        yrs = [e for g, e in els if g == "03 Timeline" and float(e.get("x")) > 700]
        if not names or not (pages or yrs):
            continue
        if pages:
            page_field = _text_op(pages[0])
        else:   # contents version: the page column is empty; it ends 11 mm after the years (approved layout)
            page_field = {**_text_op(yrs[0]), "text": "", "x": float(yrs[0].get("x")) + 11}
        projects[pid] = {"id_text": _text_op(ids[0]), "name": _text_op(names[0]), "page_field": page_field,
                         "typology": "".join(typ[0].itertext()) if typ else "", "years": "".join(yrs[0].itertext()) if yrs else "",
                         "typology_op": _text_op(typ[0]) if typ else None, "years_op": _text_op(yrs[0]) if yrs else None,
                         "row_y": y}
    for e in root.iter():
        i = e.get("id") or ""
        m = re.fullmatch(r"strand-(P\d+)", i)
        if m and m.group(1) in projects:
            projects[m.group(1)]["strand"] = {"d": e.get("d"), "stroke": e.get("stroke"), "width": float(e.get("stroke-width") or 0.5)}
        m = re.fullmatch(r"m-(P\d+)", i)
        if m and m.group(1) in projects:
            tag = e.tag.replace(NS, "")
            if tag == "circle":
                mk = {"shape": "circle", "cx": float(e.get("cx")), "cy": float(e.get("cy")), "r": float(e.get("r"))}
            elif tag == "rect":
                x, y, w, h = (float(e.get(k)) for k in ("x", "y", "width", "height"))
                mk = {"shape": "rect", "cx": x + w / 2, "cy": y + h / 2, "r": w / 2}
            else:
                pts = [tuple(map(float, p.split(","))) for p in e.get("points").split()]
                mk = {"shape": "diamond", "cx": pts[0][0], "cy": pts[1][1], "r": abs(pts[1][0] - pts[0][0])}
            mk["fill"] = e.get("fill") if e.get("fill") not in (None, "none") else None
            mk["stroke"] = e.get("stroke")
            projects[m.group(1)]["marker"] = mk
    redraw = []   # node bars, label boxes and label texts drawn above the strands in the master
    for e in grp("06 Project Context"):
        tag = e.tag.replace(NS, "")
        if tag == "rect" and e.get("fill") not in (None, "none"):
            redraw.append({"op": "rect", "x": float(e.get("x")), "y": float(e.get("y")), "w": float(e.get("width")),
                           "h": float(e.get("height")), "fill": e.get("fill")})
        elif tag == "line":
            redraw.append({"op": "path", "d": f"M {e.get('x1')},{e.get('y1')} L {e.get('x2')},{e.get('y2')}",
                           "stroke": e.get("stroke"), "width": float(e.get("stroke-width") or 0.2)})
        elif tag == "text":
            redraw.append(_text_op(e))
    return {"paper": paper, "spread_mm": [float(root.get("viewBox").split()[2]), float(root.get("viewBox").split()[3])],
            "projects": projects, "redraw": redraw}


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def default_source():
    """An Atlas build folder suggested in the install form: DR_ATLAS_SOURCE, else the newest F<n>_ folder in
    <root>/Atlas builds, else nothing."""
    if os.environ.get("DR_ATLAS_SOURCE"):
        return os.environ["DR_ATLAS_SOURCE"]
    final = os.path.join(paths.ROOT, "Atlas builds")
    if not os.path.isdir(final):
        return ""
    builds = sorted(d for d in os.listdir(final) if re.match(r"F\d+_", d))
    return os.path.join(final, builds[-1]) if builds else ""


def active_template(tid=None):
    if tid:
        return db.one("SELECT * FROM pf_atlas_templates WHERE id=? AND deleted_at IS NULL", (tid,))
    return db.one("SELECT * FROM pf_atlas_templates WHERE active=1 AND deleted_at IS NULL ORDER BY id DESC LIMIT 1")


def template_files(t):
    from .portfolio import store
    folder = os.path.join(store("atlas"), t["folder"])
    return {"master": os.path.join(folder, "master.pdf"), "svg": os.path.join(folder, "master.svg"), "folder": folder}


@route("POST", "/api/pf/atlas/install")
def install(req):
    """Installs an approved Atlas build as master: copies its RGB PDF and SVG (both from the same build)."""
    from .portfolio import store
    src = os.path.expanduser((req.body.get("folder") or default_source() or "").strip())
    pdf = os.path.join(src, "ProjectAtlas_Final_RGB.pdf")
    svg = os.path.join(src, "ProjectAtlas_Final.svg")
    if not (os.path.isfile(pdf) and os.path.isfile(svg)):
        raise HttpError(400, "The folder must contain ProjectAtlas_Final_RGB.pdf and ProjectAtlas_Final.svg of one Atlas build")
    from pypdf import PdfReader
    r = PdfReader(pdf)
    sizes = [(round(float(p.mediabox.width) / PT_PER_MM), round(float(p.mediabox.height) / PT_PER_MM)) for p in r.pages]
    if len(sizes) != 2 or sizes[0][0] * 2 != sizes[0][0] + sizes[1][0]:
        raise HttpError(400, f"The master PDF must have two pages of equal size (found {sizes})")
    t = db.now()
    tid = db.insert("pf_atlas_templates", {"name": os.path.basename(src.rstrip("/")), "folder": "", "source": src, "created_at": t})
    folder = f"T{tid}"
    dst = os.path.join(store("atlas"), folder)
    os.makedirs(dst, exist_ok=True)
    shutil.copyfile(pdf, os.path.join(dst, "master.pdf"))
    shutil.copyfile(svg, os.path.join(dst, "master.svg"))
    m = build_map(os.path.join(dst, "master.svg"))
    m["page_mm"] = [sizes[0][0], sizes[0][1]]
    master_sha = _sha(os.path.join(dst, "master.pdf"))
    if master_sha != _sha(pdf):
        raise HttpError(500, "The copy of the master differs from the original")
    db.run("UPDATE pf_atlas_templates SET active=0")
    db.update("pf_atlas_templates", tid, {"folder": folder, "map": json.dumps(m), "master_sha256": master_sha, "active": 1})
    return status_get(req)


@route("GET", "/api/pf/atlas")
def status_get(req):
    rows = db.q("SELECT id, name, source, master_sha256, active, created_at FROM pf_atlas_templates WHERE deleted_at IS NULL ORDER BY id DESC")
    t = active_template()
    return {"templates": rows, "active": t["id"] if t else None, "stale": stale(t) if t else None,
            "default_source": default_source()}


def years_label(p):
    if not p["start_year"]:
        return "n.d."
    if p["ongoing"]:
        return f"{p['start_year']}–now"
    if p["end_year"] and p["end_year"] != p["start_year"]:
        return f"{p['start_year']}–{p['end_year']}"
    return str(p["start_year"])


def stale(t):
    """Differences between the Atlas master and the project library. The master is only rebuilt by hand
    (outside this application), so the differences are reported, never fixed silently."""
    m = json.loads(t["map"] or "{}")
    a = m.get("projects", {})
    lib = {p["atlas_id"]: p for p in db.q("SELECT * FROM pf_projects WHERE deleted_at IS NULL")}
    issues = []
    for pid, p in sorted(lib.items()):
        if pid not in a:
            issues.append({"atlas_id": pid, "issue": "In the library but not in the Atlas", "library": p["name"], "atlas": ""})
            continue
        if a[pid]["name"]["text"] != p["name"]:
            issues.append({"atlas_id": pid, "issue": "Name differs", "library": p["name"], "atlas": a[pid]["name"]["text"]})
        if a[pid]["typology"] and p["typology"] and a[pid]["typology"] != p["typology"]:
            issues.append({"atlas_id": pid, "issue": "Typology differs", "library": p["typology"], "atlas": a[pid]["typology"]})
        if a[pid]["years"] and a[pid]["years"] != years_label(p):
            issues.append({"atlas_id": pid, "issue": "Years differ", "library": years_label(p), "atlas": a[pid]["years"]})
    for pid in sorted(set(a) - set(lib)):
        issues.append({"atlas_id": pid, "issue": "In the Atlas but not in the library", "library": "", "atlas": a[pid]["name"]["text"]})
    return {"count": len(issues), "issues": issues, "atlas_projects": len(a), "library_projects": len(lib)}


# ------------------------------------------------------------------ overlays

def overlay_pages(t, selected, opts):
    """selected: {atlas_id: page range text}. Returns (pages for pftool.overlay, links, masks per page)."""
    m = json.loads(t["map"])
    W, H = m["page_mm"]
    paper = m["paper"]
    ink = "#1A1A1A"
    ops = []       # in spread coordinates
    links = []
    sel = {k: v for k, v in selected.items() if k in m["projects"]}
    too_long = []
    if opts.get("dim"):
        for pid, pr in m["projects"].items():
            if pid in sel:
                continue
            x0 = pr["id_text"]["x"] - 4
            ops.append({"op": "rect", "x": x0, "y": pr["row_y"] - 2.6, "w": m["spread_mm"][0] - 22 - x0 + 0.5, "h": 3.4,
                        "fill": paper, "opacity": 0.6})
    if opts.get("dim_strands"):
        # strands of projects not in this portfolio: a paper-coloured line over each, so they recede (optional, off by default)
        for pid, pr in m["projects"].items():
            st_ = pr.get("strand")
            if pid not in sel and st_:
                ops.append({"op": "path", "d": st_["d"], "stroke": paper, "width": st_["width"] + 0.3, "opacity": float(opts.get("dim_amount", 0.65))})
    sel_pt = opts.get("selected_pt") or None
    oth_pt = opts.get("others_pt") or None
    weight = opts.get("selected_weight") or "regular"
    redrawn = bool(sel_pt and opts.get("box", True))
    full_size = {}          # atlas_id -> the name size actually used (a long name is fitted to its column)
    if oth_pt:
        # optional: every row that is not selected drawn again at the size chosen for this portfolio, on paper
        for pid, pr in m["projects"].items():
            if pid in sel or not pr.get("marker"):
                continue
            mk = pr["marker"]
            x0 = mk["cx"] - mk["r"] - 0.9
            ops.append({"op": "rect", "x": x0, "y": mk["cy"] - 1.75, "w": pr["page_field"]["x"] + 1.4 - x0, "h": 3.5, "fill": paper})
            ops.extend(_row_ops(pr, mk, oth_pt, "regular", _name_room(pr))[0])
    if opts.get("box", True):
        # a solid grey band behind the row of each selected project, no outline. With `selected_pt`
        # the band is opaque (the same tone as the light grey over paper) and the row is drawn again on it at the
        # selected sizes; it starts just right of where the strand ends, so no strand is covered.
        band = opts.get("box_color") or "#8A867E"
        alpha = float(opts.get("box_opacity", 0.2))
        solid = _mix(paper, band, alpha)
        for pid in sel:
            pr = m["projects"][pid]
            mk = pr.get("marker") or {"cx": pr["id_text"]["x"] - 2.6, "cy": pr["row_y"] - 1.0, "r": 1.1, "shape": "circle"}
            x0 = mk["cx"] - mk["r"] - 0.9
            ops.append({"op": "rect", "x": x0, "y": mk["cy"] - 1.75, "w": pr["page_field"]["x"] + 1.4 - x0, "h": 3.5,
                        **({"fill": solid} if redrawn else {"fill": band, "opacity": alpha})})
            if redrawn:
                row, full_size[pid] = _row_ops(pr, mk, sel_pt, weight, _name_room(pr))
                ops.extend(row)
    if opts.get("strand", True):
        for pid in sel:
            s = m["projects"][pid].get("strand")
            if s:
                ops.append({"op": "path", "d": s["d"], "stroke": s["stroke"], "width": max(s["width"] * 2.4, 0.9)})
    if opts.get("strand", True) or opts.get("dim_strands"):
        ops.extend(m["redraw"])
    def _full(pid):
        n, mk = m["projects"][pid]["name"], m["projects"][pid].get("marker")
        size = full_size.get(pid) or float(sel_pt["name"])
        return {**n, "size_pt": size, "size_mm": size * 0.352778, "font": _weight_font(n["font"], weight),
                "y": mk["cy"] + float(sel_pt["name"]) * 0.352778 * 0.35 if mk else n["y"]}
    names = {pid: (_full(pid) if redrawn else m["projects"][pid]["name"]) for pid in sel}
    widths = {}
    if names:
        for pid, n in names.items():
            widths[pid] = (pftool.measure(n["font"], n["size_pt"], [n["text"]])[0],
                           pftool.measure("HelveticaNeue-Bold", n["size_pt"], [n["text"]])[0])
    for pid, rng in sel.items():
        pr = m["projects"][pid]
        n = names[pid]
        asc = n["size_mm"] * 0.78
        if opts.get("bold", True):
            w = max(widths[pid]) + 1.6
            ops.append({"op": "rect", "x": n["x"] - 0.3, "y": n["y"] - asc - 0.35, "w": w + 0.3, "h": asc + n["size_mm"] * 0.3 + 0.55, "fill": paper})
            ops.append({**n, "font": "HelveticaNeue-Bold"})
        # the clickable area: the project's own row band (3.5 mm in rows 3.57 mm apart), so neighbours never overlap
        mk_ = pr.get("marker")
        if mk_ and opts.get("box", True):
            lx0 = mk_["cx"] - mk_["r"] - 0.9
            links.append({"atlas_id": pid, "x": lx0, "y": mk_["cy"] - 1.75, "w": pr["page_field"]["x"] + 1.4 - lx0, "h": 3.5})
        else:
            cy = mk_["cy"] if mk_ else n["y"] - n["size_mm"] * 0.35
            links.append({"atlas_id": pid, "x": n["x"] - 0.5, "y": cy - 1.75, "w": max(widths[pid]) + 1.0, "h": 3.5})
        if opts.get("ring") and pr.get("marker"):
            mk = pr["marker"]          # a round outline for every shape (a square's corners stay inside)
            r = mk["r"] * (1.42 if mk["shape"] == "rect" else 1.0) + 0.45
            ops.append({"op": "circle", "cx": mk["cx"], "cy": mk["cy"], "r": r, "stroke": ink, "width": 0.3})
        pf = pr["page_field"]
        if rng:
            old_w = pftool.measure(pf["font"], pf["size_pt"], [pf["text"]])[0] if pf["text"] else 0.0
            font = "Menlo-Bold" if opts.get("page_highlight", True) else pf["font"]
            size = (float(sel_pt.get("page") or sel_pt.get("years") or pf["size_pt"]) if redrawn else pf["size_pt"]) * float(opts.get("page_scale", 1.0))
            if redrawn:
                pf = {**pf, "y": pr["marker"]["cy"] + float(sel_pt["name"]) * 0.352778 * 0.35 if pr.get("marker") else pf["y"]}
            label = rng if pf["text"] == "" else f"p. {rng}"
            new_w = pftool.measure(font, size, [label])[0]
            years_end = pf["x"] - 11      # the years column ends 11 mm before the page column (approved layout)
            if pf["x"] - new_w < years_end + 0.8:
                label = rng
                new_w = pftool.measure(font, size, [label])[0]
            room = pf["x"] - years_end - 0.8
            if new_w > room:            # a long range ("A-10–A-12") is set smaller to stay out of the years column
                size = max(5.0, round(size * room / new_w, 2))
                new_w = pftool.measure(font, size, [label])[0]
                if new_w > room:
                    too_long.append(pid)
            hgt = pf["size_mm"]
            if old_w:           # cover "p. —" of a master that prints it
                ops.append({"op": "rect", "x": pf["x"] - max(old_w, new_w) - 0.4, "y": pf["y"] - hgt * 0.8 - 0.3,
                            "w": max(old_w, new_w) + 0.8, "h": hgt * 1.1 + 0.5, "fill": paper})
            ops.append({**pf, "text": label, "font": font, "fill": ink, "size_pt": size})
    pages = []
    for k in range(2):
        dx = -W * k
        page_ops = []
        for op in ops:
            o = dict(op)
            if "x" in o:
                o["x"] = o["x"] + dx
            if "cx" in o:
                o["cx"] = o["cx"] + dx
            if o.get("op") == "path":
                o["d"] = _shift_path(o["d"], dx)
            page_ops.append(o)
        pages.append({"w_mm": W, "h_mm": H, "ops": page_ops})
    for ln in links:
        ln["page"] = 1 if ln["x"] >= W else 0
        ln["x"] -= W * ln["page"]
    return pages, links


def _mix(a, b, t):
    """Colour b laid over colour a with opacity t, as one solid colour."""
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(ca, cb))


def _weight_font(font, weight):
    base = "HelveticaNeue"
    if not font.startswith(base):
        return font
    return {"medium": "HelveticaNeue-Medium", "bold": "HelveticaNeue-Bold"}.get(weight, base)


def _name_room(pr):
    """Room for the name: up to 2 mm before the typology column."""
    t = pr.get("typology_op")
    return (t["x"] - pr["name"]["x"] - 2.0) if t else None


def _row_ops(pr, mk, pt, weight="regular", room=None):
    """The row of a project drawn again: symbol, ID, name, typology, years, at the sizes in `pt`. The baseline
    sits where the master puts a full-size row (0.35 of the name size below the symbol's centre). A name that would
    run into the typology column is set smaller until it fits (never below 6.5 pt). Returns (ops, name size)."""
    out = []
    if mk.get("shape") == "rect":
        out.append({"op": "rect", "x": mk["cx"] - mk["r"], "y": mk["cy"] - mk["r"], "w": mk["r"] * 2, "h": mk["r"] * 2,
                    "fill": mk.get("fill") or "#999999"})
    elif mk.get("shape") == "circle":
        out.append({"op": "circle", "cx": mk["cx"], "cy": mk["cy"], "r": mk["r"], "fill": mk.get("fill") or "#999999"})
    else:
        r = mk["r"]
        out.append({"op": "path", "d": f"M {mk['cx']},{mk['cy'] - r} L {mk['cx'] + r},{mk['cy']} L {mk['cx']},{mk['cy'] + r} "
                    f"L {mk['cx'] - r},{mk['cy']} Z", "stroke": mk.get("stroke") or "#999999", "width": 0.3})
    base = mk["cy"] + float(pt.get("name", 8.8)) * 0.352778 * 0.35
    name_size = float(pt.get("name", 8.8))
    for key, op in (("id", pr["id_text"]), ("name", pr["name"]), ("typology", pr.get("typology_op")), ("years", pr.get("years_op"))):
        if op and op.get("text"):
            size = float(pt.get(key) or op["size_pt"])      # not set: the size of the master row
            font = op["font"]
            if key == "name":
                font = _weight_font(font, weight)
                if room:
                    w = pftool.measure(font, size, [op["text"]])[0]
                    if w > room:
                        size = max(6.5, round(size * room / w, 2))
                name_size = size
            out.append({**op, "y": base, "size_pt": size, "size_mm": size * 0.352778, "font": font})
    return out, name_size


def _shift_path(d, dx):
    out, toks, i = [], re.findall(r"[MLCZmlcz]|-?\d+(?:\.\d+)?", d.replace(",", " ")), 0
    expect_x = True
    for tok in toks:
        if tok.isalpha():
            out.append(tok)
            expect_x = True
            continue
        v = float(tok)
        if expect_x:
            v += dx
        out.append(f"{v:.3f}")
        expect_x = not expect_x
    return " ".join(out)


def build_atlas(t, selected, opts, out_pdf, extra_ops=None):
    """Writes the two Atlas pages (master + one overlay page each) to out_pdf. `extra_ops` ({0: [...], 1: [...]})
    adds the page numbers to the same overlay, so an exported Atlas page is exactly master + one overlay.
    Returns (links, overlay pdf path, substituted fonts)."""
    from pypdf import PdfReader, PdfWriter
    files = template_files(t)
    if _sha(files["master"]) != t["master_sha256"]:
        raise HttpError(409, "The installed Atlas master was changed on disk; install it again")
    pages, links = overlay_pages(t, selected, opts)
    for k, extra in (extra_ops or {}).items():
        pages[k]["ops"].extend(extra)
    ov = out_pdf + ".overlay.pdf"
    subs = pftool.overlay(ov, pages)
    master, over = PdfReader(files["master"]), PdfReader(ov)
    w = PdfWriter()
    for k in range(2):
        layered_page(w, [master.pages[k], over.pages[k]])
    with open(out_pdf, "wb") as f:
        w.write(f)
    return links, ov, subs


def content_bytes(page):
    """The decoded drawing instructions of a page, exactly as stored."""
    from pypdf.generic import ArrayObject
    c = page.get("/Contents")
    if c is None:
        return b""
    c = c.get_object()
    if isinstance(c, ArrayObject):
        return b"\n".join(x.get_object().get_data() for x in c)
    return c.get_data()


def as_form(w, page, dx=0.0):
    """A page as a Form XObject whose drawing instructions are the page's own bytes, unchanged, keeping its own
    transparency group (blending colour space); `dx` moves it to the right (the right half of a spread sheet)."""
    from pypdf.generic import ArrayObject, DecodedStreamObject, FloatObject, NameObject
    mb = page.mediabox
    xo = DecodedStreamObject()
    xo.set_data(content_bytes(page))
    xo.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
               NameObject("/BBox"): ArrayObject([FloatObject(float(v)) for v in (mb.left, mb.bottom, mb.right, mb.top)]),
               NameObject("/Resources"): page["/Resources"].get_object().clone(w)})
    if page.get("/Group") is not None:
        xo[NameObject("/Group")] = page["/Group"].get_object().clone(w)
    if dx:
        xo[NameObject("/Matrix")] = ArrayObject([FloatObject(v) for v in (1, 0, 0, 1, dx, 0)])
    return w._add_object(xo.flate_encode())


def layered_page(w, layers):
    """A new page that draws each layer page as an untouched Form XObject, in order. The first layer gives the
    page size and its transparency group (the Atlas master)."""
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    first = layers[0]
    page = w.add_blank_page(width=float(first.mediabox.width), height=float(first.mediabox.height))
    names = {}
    ops = []
    for i, layer in enumerate(layers):
        names[NameObject(f"/L{i}")] = as_form(w, layer)
        ops.append(f"q /L{i} Do Q")
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): DictionaryObject(names)})
    cs = DecodedStreamObject()
    cs.set_data(" ".join(ops).encode())
    page[NameObject("/Contents")] = w._add_object(cs)
    if first.get("/Group") is not None:
        page[NameObject("/Group")] = first["/Group"].get_object().clone(w)
    return page


@route("GET", r"/api/pf/portfolios/(?P<id>\d+)/atlas.pdf")
def portfolio_atlas(req):
    """The Atlas of one portfolio (two A3 pages), for the preview."""
    from . import portfolios
    from .portfolio import store
    pid = int(req.params["id"])
    lay = portfolios.layout(pid)
    st = lay["portfolio"]["settings"]["atlas"]
    t = active_template(st.get("template_id"))
    if not t:
        raise HttpError(404, "No Atlas master is installed")
    out = os.path.join(store("cache"), f"atlas-{pid}.pdf")
    build_atlas(t, selected_ranges(lay), st, out)
    with open(out, "rb") as f:
        data = f.read()
    return Response(data, ctype="application/pdf", headers={"Cache-Control": "no-store"})


@route("GET", "/api/pf/atlas/map")
def map_get(req):
    """Where every project sits on the active master (mm on the spread): its row band, symbol and name, for the
    clickable Atlas. The master itself is never changed."""
    t = active_template()
    if not t:
        raise HttpError(404, "No Atlas master is installed")
    m = json.loads(t["map"])
    rows = {}
    for pid, pr in m["projects"].items():
        mk = pr.get("marker") or {}
        rows[pid] = {"cx": mk.get("cx"), "cy": mk.get("cy"), "r": mk.get("r"), "shape": mk.get("shape"),
                     "x0": (mk.get("cx") or pr["id_text"]["x"]) - (mk.get("r") or 1.1) - 0.9, "x1": pr["page_field"]["x"] + 1.4,
                     "name": pr["name"]["text"]}
    return {"template_id": t["id"], "name": t["name"], "page_mm": m["page_mm"], "spread_mm": m["spread_mm"], "rows": rows}


@route("GET", "/api/pf/atlas/master.png")
def master_png(req):
    """One page of the active master as a picture (the clickable Atlas draws its selection on top)."""
    t = active_template()
    if not t:
        raise HttpError(404, "No Atlas master is installed")
    from .portfolio import store
    dpi = max(20.0, min(200.0, float(req.query.get("dpi") or 100)))
    page = int(req.query.get("page") or 0)
    out = os.path.join(store("cache"), f"master-{t['id']}-{page}-{int(dpi)}.png")
    if not os.path.exists(out):
        pftool.call("render", {"pdf": template_files(t)["master"], "page": page, "dpi": dpi, "out": out})
    with open(out, "rb") as f:
        data = f.read()
    return Response(data, ctype="image/png", headers={"Cache-Control": "max-age=3600"})


@route("GET", r"/api/pf/portfolios/(?P<id>\d+)/atlas.png")
def portfolio_atlas_png(req):
    """The Atlas of one portfolio as a picture (both pages side by side), for the live preview in the builder."""
    import tempfile
    from . import portfolios
    pid = int(req.params["id"])
    lay = portfolios.layout(pid)
    st = lay["portfolio"]["settings"]["atlas"]
    t = active_template(st.get("template_id"))
    if not t:
        raise HttpError(404, "No Atlas master is installed")
    dpi = max(20.0, min(150.0, float(req.query.get("dpi") or 40)))
    page = int(req.query.get("page") or 1)
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "a.pdf")
        build_atlas(t, selected_ranges(lay), st, out)
        png = os.path.join(tmp, "a.png")
        pftool.call("render", {"pdf": out, "page": page, "dpi": dpi, "out": png})
        data = open(png, "rb").read()
    return Response(data, ctype="image/png", headers={"Cache-Control": "no-store"})


def selected_ranges(lay):
    """{atlas_id: page range}. A project used twice in one portfolio (two versions, e.g. after P03 was merged into P27)
    shows both ranges, "04–07, 12–13", not only the first."""
    out = {}
    for it in lay["items"]:
        if it["kind"] != "project":
            continue
        aid, rng = it["project"]["atlas_id"], (it["range"]["range"] if it.get("range") else "")
        if aid not in out:
            out[aid] = rng
        elif rng and rng not in out[aid].split(", "):
            out[aid] = f"{out[aid]}, {rng}" if out[aid] else rng
    return out
