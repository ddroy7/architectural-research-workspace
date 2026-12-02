"""Portfolio Studio, part 4: preflight and direct PDF export (no Adobe software needed).

Composition (pypdf, so the vectors and text of every source page stay as they are):
  1. an "under" page per physical page from the macOS helper: background, covers and text pages made here, images
  2. the source PDF page placed on the sheet (fit, centre, fill and crop, custom), clipped to its own box, so a spread
     page split into halves shows only the chosen half; the Atlas pages are the master plus their overlay
  3. an "over" page: the page number, in the chosen installed font (embedded by macOS)
Optional compression (dr/pfcompress.py: image streams only, CMYK kept as CMYK) happens on the composed pages; page
labels, bookmarks, the links from Atlas names to project pages and the document information are added afterwards with
pypdf, so compression cannot lose them.
The spread PDF pairs the finished single pages into reader spreads; covers stay alone (or sit on a spread sheet).
Every export writes a manifest: versions, source pages and hashes, order, Atlas master, numbering, settings, outputs.
"""
import datetime
import hashlib
import json
import os
import re
import shutil
import struct
import threading
import uuid

from . import atlas as atlas_mod
from . import db, pagination, pfcompress, pftool, portfolios
from .api import need
from .portfolio import pdf_facts, store
from .web import HttpError, Response, route

PT = 72 / 25.4
PRESETS = pfcompress.PRESETS          # original, print, digital, application, compressed (maximum)


JOBS = {}
_start_lock = threading.Lock()


# ------------------------------------------------------------------ helpers

def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def image_size(path):
    """Pixel size of a PNG or JPEG (standard library)."""
    try:
        with open(path, "rb") as f:
            head = f.read(26)
            if head[:8] == b"\x89PNG\r\n\x1a\n":
                return struct.unpack(">II", head[16:24])
            if head[:2] == b"\xff\xd8":
                f.seek(2)
                while True:
                    m, typ = f.read(1), f.read(1)
                    if not m:
                        return None
                    if typ[0] in (0xC0, 0xC1, 0xC2):
                        f.read(3)
                        h, w = struct.unpack(">HH", f.read(4))
                        return w, h
                    ln = struct.unpack(">H", f.read(2))[0]
                    f.seek(ln - 2, 1)
    except Exception:
        return None
    return None


def number_ops(page, st, W, H, style=None):
    """The page number of one physical page as helper operations (left and right pages may differ). `style`
    ({fill, plate}) is the colour measured for this page (number_styles); without it the chosen colour is used."""
    if not page["label"]:
        return []
    nb = dict(st["numbering"])
    nb.update(nb.get(page["side"]) or {})
    pos = nb["position"]
    outer_left = page["side"] == "left"
    dx, dy = float(nb["dx_mm"]), float(nb["dy_mm"])
    if pos == "custom" and nb.get("x_mm") is not None:
        x, y, anchor = float(nb["x_mm"]), float(nb["y_mm"]), "middle"
    else:
        vert, horiz = pos.split("-")
        y = H - dy if vert == "bottom" else dy + float(nb["size_pt"]) / PT * 0.8
        if horiz == "center":
            x, anchor = W / 2, "middle"
        elif (horiz == "outside") == outer_left or horiz == "left":
            x, anchor = dx, "start"
        else:
            x, anchor = W - dx, "end"
        if horiz in ("left", "right"):
            x, anchor = (dx, "start") if horiz == "left" else (W - dx, "end")
    fill = (style or {}).get("fill") or requested_color(page, st)
    if fill == "auto":
        fill = nb["dark"]
    text = {"op": "text", "x": x, "y": y, "text": page["label"], "font": nb["font"], "size_pt": float(nb["size_pt"]),
            "fill": fill, "opacity": float(nb["opacity"]), "anchor": anchor}
    plate = (style or {}).get("plate")
    if plate:
        b = number_box(text)
        pad = float(nb.get("plate_pad_mm", 1.2))
        return [{"op": "rect", "x": b[0] - pad, "y": b[1] - pad, "w": b[2] + 2 * pad, "h": b[3] + 2 * pad,
                 "fill": plate, "opacity": float(nb.get("plate_opacity", 0.55))}, text]
    return [text]


def requested_color(page, st):
    """The colour asked for one page: a page's own choice, else its section's, else the portfolio's ("auto" or #hex)."""
    item = page.get("_item_options") or {}
    per_page = (item.get("page_number_colors") or {}).get(str(page.get("k")))
    return per_page or item.get("number_color") or st["numbering"].get("color") or "auto"


def number_box(op):
    """The box (mm, top left) a number occupies."""
    size_mm = op["size_pt"] / PT
    w = pftool.measure(op["font"], op["size_pt"], [op["text"]])[0]
    x0 = op["x"] - (w if op["anchor"] == "end" else w / 2 if op["anchor"] == "middle" else 0)
    return [x0, op["y"] - size_mm * 0.75, w, size_mm * 0.95]


def _contrast(l1, l2):
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _lum_hex(h):
    def c(v):
        x = v / 255
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
    r, g, b = (int(h[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * c(r) + 0.7152 * c(g) + 0.0722 * c(b)


def choose_style(tone, want, nb):
    """Measured tones behind a number -> {fill, plate, contrast}. 'auto' takes the dark or the light colour, whichever
    stays more readable against the lightest and darkest tenth of the pixels behind it. A plate (the opposite tone,
    partly transparent) is added only when even that colour stays below a contrast of 3 (busy or mid-tone background),
    or always / never as chosen."""
    dark, light = nb.get("dark", "#1A1A1A"), nb.get("light", "#FFFFFF")
    ld, ll = _lum_hex(dark), _lum_hex(light)
    # a dark number is hurt by the darkest pixels behind it, a light one by the lightest
    worst = {dark: min(_contrast(ld, tone["l10"]), _contrast(ld, tone["l50"])),
             light: min(_contrast(ll, tone["l90"]), _contrast(ll, tone["l50"]))}
    if want == "auto":
        fill = max(worst, key=worst.get)
        c = worst[fill]
    else:
        fill = want
        lf = _lum_hex(want)
        c = min(_contrast(lf, tone["l10"]), _contrast(lf, tone["l90"]))
    mode = nb.get("plate", "auto")
    need = mode == "always" or (mode == "auto" and c < 3.0)
    plate = None
    if need:
        plate = light if _lum_hex(fill) < 0.4 else dark
    return {"fill": fill, "plate": plate, "contrast": round(c, 2)}


def number_styles(lay, st, composed_pdf, W, H, skip=()):
    """For every numbered page: the colour of its number, from the composed page itself (deterministic: the tones
    of the pixels under the number, rendered at 72 dpi). Pages in `skip` (the Atlas, drawn with its own overlay)
    are judged by the paper colour of the master."""
    jobs, out = [], {}
    nb = st["numbering"]
    for pg in lay["pages"]:
        if not pg["label"] or pg["index"] in skip:
            continue
        item = next((it for it in lay["items"] if it["id"] == pg["item_id"]), None)
        pg = {**pg, "_item_options": (item or {}).get("options") or {}}
        want = requested_color(pg, st)
        op = number_ops(pg, st, W, H, {"fill": nb["dark"]})[-1]
        b = number_box(op)
        jobs.append((pg, want, [b[0] - 1.5, b[1] - 1.5, b[2] + 3, b[3] + 3]))
    if jobs:
        tones = pftool.call("tones", {"pdf": composed_pdf, "dpi": 72,
                                      "items": [{"page": pg["index"], "rects": [r]} for pg, _, r in jobs]})["items"]
        for (pg, want, r), t in zip(jobs, tones):
            out[pg["index"]] = {**choose_style(t[0], want, nb), "tone": t[0]["median"], "requested": want}
    return out


def mask_rects(mask, W, H):
    """Rectangles (mm, top left origin) of a section's corner mask on a sheet of W x H mm."""
    w, h, inset = float(mask["w_mm"]), float(mask["h_mm"]), float(mask.get("inset_mm", 0))
    out = []
    for c in mask.get("corners") or []:
        v, hz = c.split("-")
        x = inset if hz == "left" else W - inset - w
        y = H - inset - h if v == "bottom" else inset
        out.append([round(x, 3), round(y, 3), w, h])
    return out


def page_masks_on_sheet(s, item, W, H):
    """The masks saved for one source page (mm on that page, top left) moved to where the page lands on the sheet:
    the same placement, rotation and half as the page itself. Clipped to the sheet."""
    if not s.get("masks") or not s.get("size_mm"):
        return []
    dw, dh = float(s["size_mm"][0]), float(s["size_mm"][1])
    if s.get("split"):
        dw = dw / 2
    ur = (s.get("rotate") or 0) % 360
    o = (item or {}).get("options") or {}
    sc, tx, ty, _ = place(dw * PT, dh * PT, ur, W * PT, H * PT, o)
    out = []
    for m in s["masks"]:
        x, y, w, h = m["x"], m["y"], m["w"], m["h"]
        if s.get("split") == "right":
            x -= dw
        if ur == 90:
            x, y, w, h = dh - y - h, x, h, w
        elif ur == 180:
            x, y = dw - x - w, dh - y - h
        elif ur == 270:
            x, y, w, h = y, dw - x - w, h, w
        pw, ph = (dh, dw) if ur in (90, 270) else (dw, dh)
        sx = tx / PT + x * sc
        sy = H - ty / PT - ph * sc + y * sc
        x0, y0, x1, y1 = max(0.0, sx), max(0.0, sy), min(W, sx + w * sc), min(H, sy + h * sc)
        if x1 > x0 and y1 > y0:
            out.append({"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0, "src": m})
    return out


def mask_ops(page, item, W, H):
    """Boxes that cover page numbers printed in the source page: the masks saved per page (version or portfolio) and the
    optional corner mask of a section. 'auto' takes the colour of the source page along the edge of each box."""
    s = page["source"]
    ops = []
    pm = page_masks_on_sheet(s, item, W, H) if s.get("type") == "pdf" and s.get("path") else []
    if pm:
        from .portfolio import mask_colors
        try:
            cols = mask_colors(s["path"], s["page"], [x["src"] for x in pm])
        except Exception:
            cols = ["#FFFFFF"] * len(pm)
        ops += [{"op": "rect", "x": r["x"], "y": r["y"], "w": r["w"], "h": r["h"], "fill": c} for r, c in zip(pm, cols)]
    return ops + _corner_mask_ops(page, item, W, H)


def _corner_mask_ops(page, item, W, H):
    m = (item or {}).get("options", {}).get("mask") if item else None
    s = page["source"]
    if not m or s.get("type") != "pdf" or not s.get("path"):
        return []
    rects = mask_rects(m, W, H)
    colors = [m.get("color")] * len(rects)
    only_numbered = m.get("only_numbered", True)
    if (m.get("color") or "auto") == "auto" or only_numbered:
        sw, sh = (s.get("size_mm") or [W, H, 0])[:2]
        if s.get("split"):
            sw = sw  # size_mm is already the full page; halves are scaled below
        sx, sy = sw / W, sh / H
        src_rects = [[r[0] * sx, r[1] * sy, r[2] * sx, r[3] * sy] for r in rects]
        if s.get("split") == "right":
            src_rects = [[x + sw / 2, y, w, h] for x, y, w, h in [[r[0] / 2, r[1], r[2] / 2, r[3]] for r in src_rects]]
        elif s.get("split") == "left":
            src_rects = [[r[0] / 2, r[1], r[2] / 2, r[3]] for r in src_rects]
        try:
            got = pftool.call("sample", {"pdf": s["path"], "page": s["page"], "rects": src_rects})
        except Exception:
            got = {"colors": ["#FFFFFF"] * len(rects), "texts": [None] * len(rects)}
        if (m.get("color") or "auto") == "auto":
            colors = got["colors"]
        if only_numbered:           # cover a corner only where the source page prints a number there
            texts = got.get("texts") or [None] * len(rects)
            keep = [t is None or bool(re.search(r"\d", t)) for t in texts]
            rects = [r for r, k in zip(rects, keep) if k]
            colors = [c for c, k in zip(colors, keep) if k]
    return [{"op": "rect", "x": r[0], "y": r[1], "w": r[2], "h": r[3], "fill": c} for r, c in zip(rects, colors)]


def toc_ops(lay, W, H, st):
    ops = [{"op": "rect", "x": 0, "y": 0, "w": W, "h": H, "fill": "#FFFFFF"},
           {"op": "text", "x": 30, "y": 40, "text": "Contents", "font": "HelveticaNeue-Bold", "size_pt": 24, "fill": "#1A1A1A"}]
    y = 60
    for it in lay["items"]:
        if it["kind"] != "project" or not it.get("range"):
            continue
        ops.append({"op": "text", "x": 30, "y": y, "text": f"{it['project']['atlas_id']}  {it['project']['name']}", "font": "HelveticaNeue",
                    "size_pt": 10, "fill": "#1A1A1A"})
        ops.append({"op": "text", "x": W - 30, "y": y, "text": it["range"]["range"], "font": "Menlo-Regular", "size_pt": 10,
                    "fill": "#1A1A1A", "anchor": "end"})
        y += 6
        if y > H - 20:
            break
    return ops


def place(src_w, src_h, rot, W, H, o):
    """Scale and offset of a source box on the sheet. Returns (scale, tx, ty, crop_fraction)."""
    w, h = (src_h, src_w) if rot in (90, 270) else (src_w, src_h)
    fit = o.get("fit") or "fit"
    if fit in ("fit", "fill") and abs(w - W) < 0.5 and abs(h - H) < 0.5 and not (o.get("dx_mm") or o.get("dy_mm")):
        return 1.0, 0.0, 0.0, 0.0      # already the sheet size: placed exactly, not rescaled by a rounding difference
    if fit == "center":
        s = 1.0
    elif fit == "fill":
        s = max(W / w, H / h)
    elif fit == "custom":
        s = float(o.get("scale") or 1.0)
    else:
        s = min(W / w, H / h)
    tx = (W - w * s) / 2 + float(o.get("dx_mm") or 0) * PT
    ty = (H - h * s) / 2 - float(o.get("dy_mm") or 0) * PT
    shown_w = max(0.0, min(W, tx + w * s) - max(0.0, tx))
    shown_h = max(0.0, min(H, ty + h * s) - max(0.0, ty))
    crop = 1 - (shown_w * shown_h) / (w * s * h * s) if w and h else 0
    return s, tx, ty, crop


def ctm_for(box, rot, s, tx, ty):
    from pypdf import Transformation
    x0, y0, w, h = box
    t = Transformation().translate(-x0, -y0)
    if rot == 90:
        t = t.rotate(-90).translate(0, w)
    elif rot == 180:
        t = t.rotate(180).translate(w, h)
    elif rot == 270:
        t = t.rotate(90).translate(h, 0)
    return t.scale(s, s).translate(tx, ty)


# ------------------------------------------------------------------ preflight

def preflight(pid, lay=None):
    lay = lay or portfolios.layout(pid)
    st = lay["portfolio"]["settings"]
    W, H = float(st["page"]["w_mm"]) * PT, float(st["page"]["h_mm"]) * PT
    out = []

    def add(level, msg, **k):
        out.append({"level": level, "message": msg, **k})
    for w in lay["warnings"]:
        out.append(w)
    kinds = [it["kind"] for it in lay["items"]]
    if "cover_front" not in kinds:
        add("warning", "There is no front cover")
    if "cover_back" not in kinds:
        add("warning", "There is no back cover")
    projects = [it for it in lay["items"] if it["kind"] == "project"]
    if not projects:
        add("error", "The portfolio has no project")
    for it in projects:
        if not it["sources"] and not (it.get("project") or {}).get("missing_source"):   # a placeholder has its own message
            add("error", f"{it['label']}: no pages selected", item=it["id"])
    seen, checked = {}, {}
    for p in lay["pages"]:
        s = p["source"]
        if s.get("type") != "pdf":
            if s.get("type") == "image" and s.get("path"):
                px = image_size(s["path"])
                if px:
                    dpi = min(px[0] / (W / 72), px[1] / (H / 72))
                    if dpi < 150:
                        add("warning", f"Page {p['index'] + 1}: the image has about {int(dpi)} pixels per inch at full page size (150 or more is advisable for print)", page=p["index"])
            continue
        path = s.get("path")
        if not path or not os.path.isfile(path):
            continue      # reported by resolve()
        key = (path, s["page"], s.get("split"))
        if key in seen:
            add("warning", f"Page {p['index'] + 1} repeats page {seen[key] + 1} (same source page)", page=p["index"])
        seen[key] = p["index"]
        if path not in checked:
            info = {"facts": pdf_facts(path)}
            if info["facts"]["protected"]:
                add("error", f"{os.path.basename(path)} is password protected and cannot be placed", page=p["index"])
            elif info["facts"]["page_count"] is None:
                add("error", f"{os.path.basename(path)} could not be read as a PDF", page=p["index"])
            else:
                try:
                    info["blank"] = set(pftool.call("blank", {"pdf": path})["blank"])
                    info["corners"] = pftool.call("corners", {"pdf": path, "strip_mm": 14})["pages"]
                except Exception:
                    info["blank"], info["corners"] = set(), []
            checked[path] = info
        info = checked[path]
        if info["facts"]["page_count"] is None or info["facts"]["protected"]:
            continue
        if s["page"] >= info["facts"]["page_count"]:
            add("error", f"Page {p['index'] + 1}: page {s['page'] + 1} does not exist in {os.path.basename(path)}", page=p["index"])
            continue
        if s["page"] in info.get("blank", ()):
            add("warning", f"Page {p['index'] + 1}: the source page looks blank", page=p["index"])
        cor = info.get("corners") or []
        printed = None
        if s["page"] < len(cor):
            for strip in (cor[s["page"]]["bottom"] or "", cor[s["page"]]["top"] or ""):
                m_ = re.search(r"(?:^|\s)(\d{1,3})\s*$", strip.strip())
                if m_:
                    printed = strip.strip()[-40:]
        mask_on = bool(item and item["options"].get("mask")) if (item := next((it for it in lay["items"] if it["id"] == p["item_id"]), None)) else False
        mask_on = mask_on or bool(s.get("masks"))
        if printed and p["shown"] and not mask_on:
            add("warning", f"Page {p['index'] + 1}: the source page seems to carry its own page number (\"{printed}\"); both would show. "
                "A mask can cover it (Section, Mask printed numbers).", page=p["index"])
        w_mm, h_mm, rot0 = info["facts"]["page_sizes"][s["page"]]
        if s.get("split"):
            w_mm /= 2
        rot = (s.get("rotate") or 0) % 360
        item = next((it for it in lay["items"] if it["id"] == p["item_id"]), None)
        o = item["options"] if item else {}
        _, _, _, crop = place(w_mm * PT, h_mm * PT, rot, W, H, o)
        if crop > 0.01:
            add("warning", f"Page {p['index'] + 1}: about {int(crop * 100)} % of the source page is cut off by the placement ({o.get('fit') or 'fit'})", page=p["index"])
        ratio_src, ratio_page = (h_mm / w_mm if rot in (90, 270) else w_mm / h_mm), W / H
        if (o.get("fit") or "fit") == "fit" and abs(ratio_src - ratio_page) / ratio_page > 0.05:
            add("info", f"Page {p['index'] + 1}: {round(w_mm)} × {round(h_mm)} mm is fitted proportionally on {round(W / PT)} × {round(H / PT)} mm (margins, nothing stretched)", page=p["index"])
    mp = st["export"].get("max_pages")
    if mp and lay["total"] > int(mp):
        add("warning", f"The portfolio has {lay['total']} pages; the target is at most {int(mp)}")
    # Atlas
    if any(it["kind"] == "atlas" for it in lay["items"]):
        t = atlas_mod.active_template(st["atlas"].get("template_id"))
        if t:
            m = json.loads(t["map"])
            for it in projects:
                if it["project"]["atlas_id"] not in m["projects"]:
                    add("warning", f"{it['label']} is not in the Atlas master, so it cannot be highlighted there", item=it["id"])
                rng = (it.get("range") or {}).get("range") or ""
                if len(rng) > 11:
                    add("warning", f"{it['label']}: the page range '{rng}' is long for the Atlas page column; it is set smaller and may touch the years",
                        item=it["id"])
            sr = atlas_mod.stale(t)
            if sr["count"]:
                add("warning", f"The Atlas master and the project library differ in {sr['count']} points (Project Atlas page)")
            at = next(p for p in lay["pages"] if p["kind"] == "atlas")
            if at["side"] != "left":
                add("warning", "The Atlas does not start on a left page, so it will not form one spread")
    # fonts
    names = {f["postscript"] for f in pftool.fonts()}
    for font in {st["numbering"]["font"], *(st["numbering"].get(s, {}).get("font") for s in ("left", "right"))} - {None}:
        if font not in names:
            add("error", f"The page number font {font} is not installed on this Mac")
    errors = sum(1 for x in out if x["level"] == "error")
    return {"items": out, "errors": errors, "warnings": sum(1 for x in out if x["level"] == "warning"), "pages": lay["total"]}


@route("GET", r"/api/pf/portfolios/(?P<id>\d+)/preflight")
def preflight_get(req):
    return preflight(int(req.params["id"]))


# ------------------------------------------------------------------ export

class Cancelled(Exception):
    pass


def export(pid, job=None, kinds=("single", "spread"), preset=None, target_mb=None, ack_warnings=True, options=None):
    from pypdf import PageObject, PdfReader, PdfWriter, Transformation
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, RectangleObject

    def progress(msg, frac):
        if job:
            if job.get("cancel"):
                raise Cancelled()
            job.update(message=msg, progress=round(frac, 3))
    lay = portfolios.layout(pid)
    p = lay["portfolio"]
    st = p["settings"]
    pf = preflight(pid, lay)
    if pf["errors"]:
        raise HttpError(409, f"The preflight found {pf['errors']} error(s); fix them first", {"preflight": pf})
    if pf["warnings"] and not ack_warnings:
        raise HttpError(409, "Review the warnings of the preflight first", {"preflight": pf})
    preset = preset or st["export"]["preset"]
    if preset not in PRESETS:
        raise HttpError(400, "Unknown preset")
    target_mb = target_mb if target_mb is not None else st["export"].get("target_mb")
    if target_mb in ("", 0):
        target_mb = None
    if target_mb is not None:
        try:
            target_mb = float(target_mb)
        except (TypeError, ValueError):
            raise HttpError(400, "The size limit must be a number of megabytes")
        if not 0 < target_mb <= 5000:
            raise HttpError(400, "The size limit must be between 0 and 5000 MB")
    copts = {k: st["export"].get(k) for k in ("color", "protect_drawings", "allow_below_floor")}
    copts.update({k: v for k, v in (options or {}).items() if k in copts and v is not None})
    if copts["color"] not in ("keep", "strict"):
        raise HttpError(400, "Unknown colour setting")
    W_mm, H_mm = float(st["page"]["w_mm"]), float(st["page"]["h_mm"])
    W, H = W_mm * PT, H_mm * PT
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    safe = re.sub(r"[^A-Za-z0-9 _-]+", "", p["name"]).strip().replace(" ", "_")[:60] or "Portfolio"
    base = store("exports")
    folder, n = os.path.join(base, f"{safe}-{stamp}"), 2
    while os.path.exists(folder):            # never write into the folder of an earlier export
        folder, n = os.path.join(base, f"{safe}-{stamp}-{n}"), n + 1
    os.makedirs(folder)
    if job is not None:
        job["build_folder"] = folder          # removed if the export is cancelled or fails (nothing half-made is kept)
    rev_id = portfolios.save_revision(pid, f"Export {stamp}", auto=True)
    progress("Atlas", 0.02)
    # 1. Atlas pages
    atlas_info = None
    atlas_items = [it for it in lay["items"] if it["kind"] == "atlas"]
    if atlas_items:
        t = atlas_mod.active_template(st["atlas"].get("template_id"))
        atlas_pdf = os.path.join(folder, "_atlas.pdf")
        apages = [pg for pg in lay["pages"] if pg["kind"] == "atlas"]
        m = json.loads(t["map"])
        same_size = abs(m["page_mm"][0] - W_mm) < 0.5 and abs(m["page_mm"][1] - H_mm) < 0.5
        # the Atlas pages: the number's colour judged against the master's paper
        lp = _lum_hex(m.get("paper") or "#FFFFFF")
        paper_tone = {"l10": lp, "l50": lp, "l90": lp, "median": m.get("paper")}
        atlas_styles = {}
        for pg in apages:
            if pg["label"]:
                pg2 = {**pg, "_item_options": atlas_items[0]["options"]}
                atlas_styles[pg["index"]] = {**choose_style(paper_tone, requested_color(pg2, st), st["numbering"]),
                                             "tone": m.get("paper"), "requested": requested_color(pg2, st)}
        numbers = {k: number_ops(pg, st, W_mm, H_mm, atlas_styles.get(pg["index"])) for k, pg in enumerate(apages)} if same_size else {}
        links, ov, subs = atlas_mod.build_atlas(t, atlas_mod.selected_ranges(lay), st["atlas"], atlas_pdf, numbers)
        atlas_info = {"pdf": atlas_pdf, "links": links, "template_id": t["id"], "master_sha256": t["master_sha256"],
                      "overlay": ov, "item": atlas_items[0]["id"], "substituted": subs, "direct": same_size}
    # 2. under and over pages from the helper
    progress("Covers, text pages and page numbers", 0.08)
    fields = portfolios.cover_fields(p)
    under, over = [], []
    for page in lay["pages"]:
        s = page["source"]
        item = next((it for it in lay["items"] if it["id"] == page["item_id"]), None)
        bg = (item["options"].get("background") if item else None) or "#FFFFFF"
        ops = [{"op": "rect", "x": 0, "y": 0, "w": W_mm, "h": H_mm, "fill": bg}]
        if s["type"] == "design":
            ops = portfolios.design_ops(s["design"], fields, W_mm, H_mm)
        elif s["type"] == "image":
            ops.append({"op": "image", "path": s["path"], "x": 0, "y": 0, "w": W_mm, "h": H_mm,
                        "fit": "fill" if (item and item["options"].get("fit") == "fill") else "fit"})
        elif s["type"] == "toc":
            ops = toc_ops(lay, W_mm, H_mm, st)
        under.append({"w_mm": W_mm, "h_mm": H_mm, "ops": ops})
        over.append({"w_mm": W_mm, "h_mm": H_mm, "ops": mask_ops(page, item, W_mm, H_mm)})   # numbers come after composition
    under_pdf, over_pdf = os.path.join(folder, "_under.pdf"), os.path.join(folder, "_over.pdf")
    subs = pftool.overlay(under_pdf, under) + pftool.overlay(over_pdf, over)
    ur, orr = PdfReader(under_pdf), PdfReader(over_pdf)
    readers = {}

    def reader(path):
        if path not in readers:
            r = PdfReader(path)
            if r.is_encrypted:
                r.decrypt("")
            readers[path] = r
        return readers[path]
    atlas_reader = PdfReader(atlas_info["pdf"]) if atlas_info else None
    # 3. compose single pages
    raw = PdfWriter()
    n = len(lay["pages"])
    sources = []
    for i, page in enumerate(lay["pages"]):
        progress(f"Page {i + 1} of {n}", 0.1 + 0.6 * i / max(n, 1))
        s = page["source"]
        item = next((it for it in lay["items"] if it["id"] == page["item_id"]), None)
        o = item["options"] if item else {}
        if s["type"] == "atlas" and atlas_info["direct"]:
            raw.add_page(atlas_reader.pages[s["page"]])    # master + its one overlay (with the page number), nothing else
            continue
        base = PageObject.create_blank_page(width=W, height=H)
        base.merge_page(ur.pages[i])
        src_page, rot = None, 0
        if s["type"] == "pdf":
            src_page = reader(s["path"]).pages[s["page"]]
            rot = ((src_page.rotation or 0) + (s.get("rotate") or 0)) % 360
            sources.append({"physical": i, "path": s["path"], "sha256": None, "page": s["page"], "rotate": s.get("rotate") or 0,
                            "split": s.get("split"), "version_id": s.get("version_id")})
        elif s["type"] == "atlas":
            src_page = atlas_reader.pages[s["page"]]
        if src_page is not None:
            mb = src_page.mediabox
            x0, y0, w, h = float(mb.left), float(mb.bottom), float(mb.width), float(mb.height)
            if s.get("split") == "left":
                w = w / 2
            elif s.get("split") == "right":
                x0, w = x0 + w / 2, w / 2
            old_trim, old_crop = src_page.get("/TrimBox"), src_page.get("/CropBox")
            src_page.trimbox = RectangleObject((x0, y0, x0 + w, y0 + h))
            src_page.cropbox = RectangleObject((x0, y0, x0 + w, y0 + h))
            body_rot = src_page.get("/Rotate", 0)
            sc, tx, ty, _ = place(w, h, rot, W, H, o if s["type"] == "pdf" else {})
            base.merge_transformed_page(src_page, ctm_for((x0, y0, w, h), rot, sc, tx, ty))
            for key, old in (("/TrimBox", old_trim), ("/CropBox", old_crop)):
                if old is None:
                    del src_page[NameObject(key)]
                else:
                    src_page[NameObject(key)] = old
            _ = body_rot
        base.merge_page(orr.pages[i])
        # The source page's own transparency group (its blending colour space, often /DeviceCMYK in pages from
        # Illustrator or InDesign) must stay with it; without it macOS and printers blend its transparent parts in
        # another colour space and colours shift (found with a real CMYK portfolio).
        if src_page is not None and src_page.get("/Group") is not None:
            base[NameObject("/Group")] = src_page["/Group"].get_object()
        raw.add_page(base)
    raw_path = os.path.join(folder, "_composed.pdf")
    # No object de-duplication here: tests showed it changes how macOS renders the Atlas strands.
    with open(raw_path, "wb") as f:
        raw.write(f)
    # page numbers: their colour is measured on the composed page (what is really behind them), then they are added
    progress("Page numbers", 0.72)
    direct_atlas = {pg["index"] for pg in lay["pages"] if pg["kind"] == "atlas" and atlas_info and atlas_info["direct"]}
    styles = number_styles(lay, st, raw_path, W_mm, H_mm, skip=direct_atlas)
    if atlas_info:
        styles.update({k: v for k, v in atlas_styles.items()})
    num_pages = []
    for page in lay["pages"]:
        item = next((it for it in lay["items"] if it["id"] == page["item_id"]), None)
        ops = [] if page["index"] in direct_atlas else number_ops({**page, "_item_options": (item or {}).get("options") or {}},
                                                                    st, W_mm, H_mm, styles.get(page["index"]))
        num_pages.append({"w_mm": W_mm, "h_mm": H_mm, "ops": ops})
    num_pdf = os.path.join(folder, "_numbers.pdf")
    subs += pftool.overlay(num_pdf, num_pages)
    nr = PdfReader(num_pdf)
    for i, page in enumerate(lay["pages"]):
        if num_pages[i]["ops"]:
            raw.pages[i].merge_page(nr.pages[i])
    with open(raw_path, "wb") as f:
        raw.write(f)
    # 4. compression: images only (dr/pfcompress.py), then the outputs; a missed size limit after the navigation is
    # added (spreads add a little) gets one more pass with a limit lowered by the overshoot
    raw_size = os.path.getsize(raw_path)
    title = st["export"].get("title") or p["name"]
    author = st["export"].get("author") or ""
    ranges = {it["id"]: it.get("range") or {} for it in lay["items"]}

    def build_outputs(content_path):
        outs = []
        if "single" in kinds:
            progress("Single-page PDF", 0.86)
            w = PdfWriter(clone_from=content_path)
            _navigate(w, lay, ranges, atlas_info, None, W, H)
            w.add_metadata({"/Title": title, "/Author": author, "/Creator": "Research Workspace Portfolio Studio"})
            path = os.path.join(folder, f"{safe}_pages.pdf")
            with open(path, "wb") as f:
                w.write(f)
            outs.append(("single", path, n))
        if "spread" in kinds:
            progress("Spread PDF", 0.92)
            single = PdfReader(content_path)
            w = PdfWriter()
            mode = st["spreads"]["cover_mode"]
            for sp in lay["spreads"]:
                if len(sp) == 1 and mode == "single":
                    w.add_page(single.pages[sp[0]])
                    continue
                # each page goes onto the sheet as its own untouched Form XObject with its own transparency group, so
                # two pages that blend in different colour spaces both keep their colours
                sheet = w.add_blank_page(width=2 * W, height=H)
                if len(sp) == 1:
                    placed = [(sp[0], 0.0 if lay["pages"][sp[0]]["side"] == "left" else W)]
                else:
                    placed = [(sp[0], 0.0), (sp[1], W)]
                names, ops = {}, []
                for k, (phys, dx) in enumerate(placed):
                    names[NameObject(f"/P{k}")] = atlas_mod.as_form(w, single.pages[phys], dx)
                    ops.append(f"q /P{k} Do Q")
                sheet[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): DictionaryObject(names)})
                cs = DecodedStreamObject()
                cs.set_data(" ".join(ops).encode())
                sheet[NameObject("/Contents")] = w._add_object(cs)
            _navigate(w, lay, ranges, atlas_info, lay["spreads"], W, H)
            w.add_metadata({"/Title": title, "/Author": author, "/Creator": "Research Workspace Portfolio Studio"})
            path = os.path.join(folder, f"{safe}_spreads.pdf")
            with open(path, "wb") as f:
                w.write(f)
            outs.append(("spread", path, len(lay["spreads"])))
        return outs

    def compress(tgt):
        cp = os.path.join(folder, "_compressed.pdf")
        try:
            # the size limit is judged on the files really delivered (the spread PDF is a little smaller or larger)
            rep = pfcompress.compress(raw_path, cp, preset, tgt, copts, progress=lambda m, f: progress(m, 0.74 + 0.1 * f),
                                      cancel=lambda: bool(job and job.get("cancel")),
                                      measure=lambda path: max((os.path.getsize(x) for _, x, _ in build_outputs(path)), default=0))
        except pfcompress.Cancelled:
            raise Cancelled()
        return (cp if os.path.getsize(cp) < raw_size else raw_path), rep
    content_path, comp = raw_path, None
    if PRESETS[preset]["level"] is not None or target_mb:
        progress("Compression", 0.74)
        content_path, comp = compress(target_mb)
    outputs = build_outputs(content_path)
    limit = target_mb * 1_000_000 if target_mb else None
    biggest = max((os.path.getsize(pth) for _, pth, _ in outputs), default=0)
    if limit and biggest > limit and comp and not comp.get("at_strongest"):
        content_path, comp = compress(target_mb * (limit / biggest) * 0.99)
        outputs = build_outputs(content_path)
        biggest = max((os.path.getsize(pth) for _, pth, _ in outputs), default=0)
    target_met = (biggest <= limit) if limit else None
    warnings = list((comp or {}).get("warnings") or [])
    size_note = ""
    if limit and not target_met:
        size_note = f"The size limit of {target_mb:g} MB was not reached: {biggest / 1e6:.1f} MB"
        if comp and comp.get("level"):
            size_note += f" with images at {comp['level_label'].split(' (')[0]}."
            size_note += (" Images are at the strongest level; the rest is vector drawings, text, fonts and images that "
                          "cannot be compressed without changing them. Remove pages to go further."
                          if copts.get("allow_below_floor") else
                          " Going further needs quality below 150 ppi (Advanced: 'Allow quality below 150 ppi'), or fewer pages.")
        else:
            size_note += "."
        warnings.insert(0, size_note)
    sizes = {"before_bytes": raw_size, "limit_bytes": limit, "target_mb": target_mb, "target_met": target_met,
             "outputs": [{"kind": k, "bytes": os.path.getsize(pth),
                          "reduction_pct": round(100 * (1 - os.path.getsize(pth) / raw_size), 1) if raw_size else 0}
                         for k, pth, _ in outputs],
             "level": (comp or {}).get("level"), "level_label": (comp or {}).get("level_label") or "nothing recompressed",
             "warnings": warnings}
    comp_stats = comp
    for tmp in ("_under.pdf", "_over.pdf", "_numbers.pdf", "_composed.pdf", "_compressed.pdf"):
        if os.path.exists(os.path.join(folder, tmp)):
            os.remove(os.path.join(folder, tmp))
    # 6. manifest
    progress("Manifest", 0.97)
    file_sha = {}
    for src in sources:
        if src["path"] not in file_sha:
            file_sha[src["path"]] = sha(src["path"])
        src["sha256"] = file_sha[src["path"]]
    manifest = {
        "portfolio": {"id": pid, "name": p["name"], "revision_id": rev_id, "recipient": p["recipient"], "purpose": p["purpose"]},
        "exported_at": db.now(), "preset": preset, "preset_label": PRESETS[preset]["label"], "compression": comp_stats,
        "target_mb": target_mb, "target_met": target_met, "size_note": size_note, "sizes": sizes, "compression_options": copts,
        "settings": st, "order": [{"item": it["id"], "kind": it["kind"], "label": it["label"],
                                   "project": it.get("project"), "range": it.get("range"), "pages": len(it["sources"])} for it in lay["items"]],
        "pages": [{"index": pg["index"], "label": pg["label"], "side": pg["side"], "kind": pg["kind"]} for pg in lay["pages"]],
        "spreads": lay["spreads"], "sources": sources,
        "atlas": {k: atlas_info[k] for k in ("template_id", "master_sha256", "links")} if atlas_info else None,
        "numbers": {str(k): v for k, v in sorted(styles.items())},
        "preflight": pf, "font_substitutions": sorted(set(subs + (atlas_info["substituted"] if atlas_info else []))),
        "outputs": [{"kind": k, "path": pth, "pages": cnt, "size": os.path.getsize(pth), "sha256": sha(pth)} for k, pth, cnt in outputs],
    }
    folder, export_note = _deliver(folder, manifest)
    with open(os.path.join(folder, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    ids = []
    for o in manifest["outputs"]:
        ids.append(db.insert("pf_exports", {"portfolio_id": pid, "kind": o["kind"], "path": o["path"], "size": o["size"],
                                            "sha256": o["sha256"], "pages": o["pages"], "manifest": json.dumps(manifest),
                                            "created_at": db.now()}))
    if atlas_info:
        for k in ("pdf", "overlay"):
            if os.path.exists(atlas_info[k]):
                os.remove(atlas_info[k])
    if job is not None:
        job.pop("build_folder", None)         # finished: what is there now is the delivered export
    progress("Done", 1.0)
    return {"folder": folder, "number_styles": {str(k): v for k, v in styles.items()}, "outputs": manifest["outputs"], "export_ids": ids, "target_met": target_met, "compression": comp_stats,
            "size_note": size_note, "sizes": sizes, "preflight": pf, "manifest": os.path.join(folder, "manifest.json"), "export_note": export_note}


def _deliver(folder, manifest):
    """The export is built in the app's Exports folder (no half-written files in OneDrive); the finished PDFs then go to
    the export folder (default 05 — Portfolio Exports in the library), each copy checked by its hash. If that folder is
    not reachable or a copy fails, the export stays where it was built and a note says so. Returns (folder, note)."""
    from . import pflibrary
    t = pflibrary.export_target()
    dest = t["folder"]
    if not dest or os.path.realpath(dest) == os.path.realpath(os.path.dirname(folder)):
        return folder, t["note"]
    name = os.path.basename(folder)
    final, n = os.path.join(dest, name), 2
    while os.path.exists(final):
        final, n = os.path.join(dest, f"{name}-{n}"), n + 1
    made = []
    try:
        os.makedirs(final)
        for o in manifest["outputs"]:
            dst = os.path.join(final, os.path.basename(o["path"]))
            part = dst + ".part"
            made.append(part)
            shutil.copyfile(o["path"], part)
            if sha(part) != o["sha256"]:
                raise OSError("the copy of " + os.path.basename(o["path"]) + " differs from the export")
            os.replace(part, dst)
            made[-1] = dst
    except OSError as e:
        for m in made:                       # only what this export wrote
            try:
                os.remove(m)
            except OSError:
                pass
        try:
            os.rmdir(final)
        except OSError:
            pass
        return folder, f"The export could not be copied to {dest} ({e}); it stays in the app's Exports folder."
    for o in manifest["outputs"]:
        o["path"] = os.path.join(final, os.path.basename(o["path"]))
    manifest["exported_to"] = t["where"]
    shutil.rmtree(folder, ignore_errors=True)   # the build folder this export made; its PDFs are now in `final`
    return final, None


def _navigate(w, lay, ranges, atlas_info, spreads, W, H):
    """Page labels, bookmarks and Atlas links, for single pages (spreads None) or for spread sheets."""
    from pypdf.annotations import Link
    from pypdf.generic import NameObject, NumberObject, DictionaryObject, ArrayObject, TextStringObject
    phys_to_sheet = {}
    if spreads:
        for si, sp in enumerate(spreads):
            for k in sp:
                phys_to_sheet[k] = si
    else:
        phys_to_sheet = {i: i for i in range(len(lay["pages"]))}
    # page labels: explicit text per sheet (works for every style, also "04–05" on spreads)
    nums = ArrayObject()
    if spreads:
        for si, sp in enumerate(spreads):
            lab = "–".join(x for x in (lay["pages"][k]["label"] for k in sp) if x) or ("Cover" if lay["pages"][sp[0]]["kind"].startswith("cover") else "")
            nums.extend([NumberObject(si), DictionaryObject({NameObject("/P"): TextStringObject(lab)})])
    else:
        for i, pg in enumerate(lay["pages"]):
            lab = pg["label"] or ("Cover" if pg["kind"] in ("cover_front", "cover_back") else "")
            nums.extend([NumberObject(i), DictionaryObject({NameObject("/P"): TextStringObject(lab)})])
    w._root_object[NameObject("/PageLabels")] = DictionaryObject({NameObject("/Nums"): nums})
    # bookmarks
    for it in lay["items"]:
        r = ranges.get(it["id"]) or {}
        if r.get("physical_start") is None:
            continue
        shows = any(pg["label"] for pg in lay["pages"] if pg["item_id"] == it["id"])     # a cover's hidden number is not named
        title = it["label"] + (f"  ({r['range']})" if r.get("range") and shows else "")
        w.add_outline_item(title, phys_to_sheet[r["physical_start"]])
    # Atlas links: from each highlighted name to the first page of its project
    if atlas_info:
        ar = ranges.get(atlas_info["item"]) or {}
        start = ar.get("physical_start")
        targets = {}
        for it in lay["items"]:
            if it["kind"] == "project" and it["project"]["atlas_id"] not in targets and (ranges.get(it["id"]) or {}).get("physical_start") is not None:
                targets[it["project"]["atlas_id"]] = ranges[it["id"]]["physical_start"]
        if start is not None:
            for ln in atlas_info["links"]:
                if ln["atlas_id"] not in targets:
                    continue
                phys = start + ln["page"]
                sheet = phys_to_sheet[phys]
                xoff = 0.0
                if spreads and len(spreads[sheet]) == 2 and spreads[sheet][1] == phys:
                    xoff = W
                x0 = ln["x"] * PT + xoff
                y1 = H - ln["y"] * PT
                rect = (x0, y1 - ln["h"] * PT, x0 + ln["w"] * PT, y1)
                w.add_annotation(sheet, Link(rect=rect, target_page_index=phys_to_sheet[targets[ln["atlas_id"]]]))


# ------------------------------------------------------------------ routes: jobs and history

def _run(job, pid, body):
    try:
        res = export(pid, job, tuple(body.get("kinds") or ("single", "spread")), body.get("preset"), body.get("target_mb"),
                     bool(body.get("ack_warnings", True)), body.get("compression"))
        if "indd" in (body.get("kinds") or []) or body.get("indesign"):
            from . import indesign
            job.update(message="InDesign")
            res["indesign"] = indesign.export(pid, res, body.get("indesign_kinds") or ["indd", "idml"])
        job.update(state="done", result=res, progress=1.0)
    except Cancelled:
        _discard(job)
        job.update(state="cancelled", message="Cancelled")
    except HttpError as e:
        _discard(job)
        job.update(state="error", message=e.message, extra=e.extra)
    except Exception as e:      # reported to the interface, never hidden
        _discard(job)
        job.update(state="error", message=f"{type(e).__name__}: {e}")


def _discard(job):
    """Removes the build folder of an export that did not finish; only ever a folder inside the app's own Exports."""
    f = job.pop("build_folder", None)
    base = os.path.realpath(store("exports"))
    if f and os.path.isdir(f) and os.path.realpath(f).startswith(base + os.sep):
        shutil.rmtree(f, ignore_errors=True)


def _validate(body):
    """The checks of an export request, answered at once (before a job exists) for both Export buttons."""
    if body.get("preset") not in (None, "") and body["preset"] not in PRESETS:
        raise HttpError(400, "Unknown quality preset")
    t = body.get("target_mb")
    if t not in (None, "", 0):
        try:
            t = float(t)
        except (TypeError, ValueError):
            raise HttpError(400, "The size limit must be a number of megabytes")
        if not 0 < t <= 5000:
            raise HttpError(400, "The size limit must be between 0 and 5000 MB")
    c = body.get("compression") or {}
    if c.get("color") not in (None, "keep", "strict"):
        raise HttpError(400, "Unknown colour setting")
    k = [x for x in (body.get("kinds") or []) if x not in ("single", "spread", "indd", "idml")]
    if k:
        raise HttpError(400, f"Unknown export format: {k[0]}")


@route("POST", r"/api/pf/portfolios/(?P<id>\d+)/export")
def export_start(req):
    pid = portfolios._portfolio(int(req.params["id"]))["id"]
    _validate(req.body)
    with _start_lock:
        # a second click while an export of this portfolio runs joins that export instead of starting another
        for j in JOBS.values():
            if j.get("portfolio_id") == pid and j["state"] == "running":
                return {"id": j["id"], "state": "running", "already_running": True}
        jid = uuid.uuid4().hex[:12]
        job = {"id": jid, "state": "running", "progress": 0.0, "message": "Starting", "cancel": False, "portfolio_id": pid}
        JOBS[jid] = job
    if req.body.get("wait"):
        _run(job, pid, req.body)
        return {k: v for k, v in job.items() if k not in ("cancel", "build_folder")}
    threading.Thread(target=_run, args=(job, pid, req.body), daemon=True).start()
    return {"id": jid, "state": "running"}


@route("GET", r"/api/pf/jobs/(?P<id>[0-9a-f]+)")
def job_get(req):
    job = need(JOBS.get(req.params["id"]), "Export job")
    return {k: v for k, v in job.items() if k not in ("cancel", "build_folder")}


@route("GET", r"/api/pf/portfolios/(?P<id>\d+)/export/running")
def export_running(req):
    """The export of this portfolio that is still running, if any (an interface opened later joins it)."""
    pid = int(req.params["id"])
    for j in JOBS.values():
        if j.get("portfolio_id") == pid and j["state"] == "running":
            return {k: v for k, v in j.items() if k not in ("cancel", "build_folder")}
    return {"id": None, "state": "idle"}


@route("POST", r"/api/pf/jobs/(?P<id>[0-9a-f]+)/cancel")
def job_cancel(req):
    job = need(JOBS.get(req.params["id"]), "Export job")
    job["cancel"] = True
    return {"ok": True}


@route("GET", "/api/pf/exports")
def exports(req):
    rows = db.q("""SELECT e.id, e.portfolio_id, e.kind, e.path, e.size, e.sha256, e.pages, e.created_at, p.name AS portfolio
        FROM pf_exports e LEFT JOIN pf_portfolios p ON p.id=e.portfolio_id WHERE e.deleted_at IS NULL ORDER BY e.id DESC""")
    for r in rows:
        r["exists"] = os.path.isfile(r["path"])
        r["unchanged"] = r["exists"] and os.path.getsize(r["path"]) == r["size"]
    return rows


@route("GET", r"/api/pf/exports/(?P<id>\d+)")
def export_get(req):
    e = need(db.one("SELECT * FROM pf_exports WHERE id=?", (int(req.params["id"]),)), "Export")
    e["manifest"] = json.loads(e["manifest"] or "{}")
    return e


@route("GET", r"/api/pf/exports/(?P<id>\d+)/file")
def export_file(req):
    e = need(db.one("SELECT * FROM pf_exports WHERE id=?", (int(req.params["id"]),)), "Export")
    if not os.path.isfile(e["path"]):
        raise HttpError(404, "The exported file is no longer there")
    ctype = {"single": "application/pdf", "spread": "application/pdf"}.get(e["kind"], "application/octet-stream")
    return Response(file=e["path"], ctype=ctype, headers={"Content-Disposition": 'inline; filename="%s"' % os.path.basename(e["path"]).replace('"', "")})


@route("DELETE", r"/api/pf/exports/(?P<id>\d+)")
def export_delete(req):
    e = need(db.one("SELECT * FROM pf_exports WHERE id=?", (int(req.params["id"]),)), "Export")
    db.update("pf_exports", e["id"], {"deleted_at": db.now()})
    return {"ok": True}


@route("POST", r"/api/pf/exports/(?P<id>\d+)/reveal")
def export_reveal(req):
    from .api import _open
    e = need(db.one("SELECT * FROM pf_exports WHERE id=?", (int(req.params["id"]),)), "Export")
    _open(["-R", e["path"]])
    return {"ok": True}
