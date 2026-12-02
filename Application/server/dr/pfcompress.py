"""Portfolio Studio: image compression of an exported portfolio PDF.

Only image streams change. Vectors, text, fonts, transparency groups, blend modes, gradients, clipping paths, soft
masks, links, bookmarks and page labels are never rewritten (navigation is added after this step anyway).

How it works
  1. Survey: every image XObject is listed with its colour space, filter, pixel size and the largest size at which it
     is drawn on any page (measured by the macOS helper, `pftool imageuse`, which follows forms and the CTM). From that
     comes its effective resolution (ppi). Each image is also sorted as "photo" or "drawing" (large flat background,
     few colours: line drawings, diagrams, images of text) by `pftool images` with analyse.
  2. A level (JPEG quality and ppi for photos, a gentler rule for drawings) gives a plan: for each image, keep it,
     re-encode it, or resample it. Samples are never colour managed: CMYK stays CMYK with its own numbers, the PDF keeps
     its colour space object (and so its ICC profile). Drawings stay lossless (Flate) until the lowest levels.
  3. For a size target, levels are tried from the best down (each level's image sizes are computed once, never
     written into a full PDF), the first level whose predicted size is under the target with a small margin is used,
     and the real file is checked afterwards.
  4. Identical image streams (same bytes, same dictionary) are stored once.
"""
import concurrent.futures
import hashlib
import os
import shutil
import tempfile
import zlib

from . import pftool

# Levels from best to strongest. photo: (JPEG quality, ppi); drawing: (None = lossless Flate | JPEG quality, ppi).
# Qualities are those of macOS's encoder (ImageIO), measured on the user's portfolio: 0.6 keeps a
# photograph at about 42 dB PSNR at full size, 0.5 at about 39 dB; a board with text needs 0.8 for 41 dB.
# A JPEG that is already in the file is only re-encoded when it is resampled, or at quality 0.65 and below.
LEVELS = [
    {"key": "L0", "photo": (0.80, 300), "drawing": (None, 400), "label": "about 300 ppi, JPEG 0.80"},
    {"key": "L1", "photo": (0.75, 300), "drawing": (None, 350), "label": "300 ppi, JPEG 0.75"},
    {"key": "L2", "photo": (0.70, 250), "drawing": (None, 300), "label": "250 ppi, JPEG 0.70"},
    {"key": "L3", "photo": (0.65, 225), "drawing": (None, 300), "label": "225 ppi, JPEG 0.65"},
    {"key": "L4", "photo": (0.60, 200), "drawing": (None, 300), "label": "200 ppi, JPEG 0.60"},
    {"key": "L5", "photo": (0.60, 175), "drawing": (0.85, 300), "label": "175 ppi, JPEG 0.60"},
    {"key": "L6", "photo": (0.50, 150), "drawing": (0.80, 250), "label": "150 ppi, JPEG 0.50"},
    {"key": "L7", "photo": (0.45, 120), "drawing": (0.75, 200), "label": "120 ppi, JPEG 0.45 (below the quality floor)"},
    {"key": "L8", "photo": (0.35, 100), "drawing": (0.70, 150), "label": "100 ppi, JPEG 0.35 (below the quality floor)"},
]
FLOOR = 6                     # L6: 150 ppi and about 39 dB for photos, 250 ppi for drawings; lower only when allowed
RESAMPLE_ABOVE = 1.25         # resample only images with more than 1.25 times the pixels the level needs
MARGIN = 0.975                # aim under the target: 60 MB -> 58.5 MB (decimal: 58,500,000 bytes)

PRESETS = {
    "original": {"level": None, "label": "Original quality: nothing recompressed"},
    "print": {"level": 0, "label": "Print quality: about 300 ppi; only oversized or uncompressed photographs change"},
    "digital": {"level": 2, "label": "High-quality digital: about 250 ppi"},
    "application": {"level": 4, "label": "Application quality: about 200 ppi"},
    "compressed": {"level": 7, "label": "Maximum compression: about 120 ppi (drawings 200 ppi)"},
}


class Cancelled(Exception):
    pass


def _limits(nbytes):
    import dataclasses
    from pypdf._configuration import Configuration, apply_configuration
    names = {f.name for f in dataclasses.fields(Configuration)}
    want = {k: max(nbytes, 75_000_000) for k in ("zlib_maximum_output_length", "flate_maximum_buffer_size",
                                                 "max_declared_stream_length", "image_maximum_buffer_size") if k in names}
    return apply_configuration(**want)


def _cs(o):
    """(components, name) of an image colour space that can be re-encoded, or (None, reason)."""
    cs = o.get("/ColorSpace")
    cs = cs.get_object() if hasattr(cs, "get_object") else cs
    simple = {"/DeviceRGB": 3, "/CalRGB": 3, "/DeviceGray": 1, "/CalGray": 1, "/DeviceCMYK": 4}
    if isinstance(cs, str) and cs in simple:
        return simple[cs], cs[1:]
    if isinstance(cs, list) and cs:
        if cs[0] in ("/CalRGB", "/CalGray"):
            return (3 if cs[0] == "/CalRGB" else 1), cs[0][1:]
        if cs[0] == "/ICCBased":
            n = int(cs[1].get_object().get("/N", 0))
            if n in (1, 3, 4):
                return n, f"ICC profile, {n} channels"
        return None, f"{str(cs[0])[1:]} colour space"
    return None, "unknown colour space"


def _indexed(o):
    """An 8-bit palette over a plain base space: {n, name, base (object), table (bytes)}, else None."""
    cs = o.get("/ColorSpace")
    cs = cs.get_object() if hasattr(cs, "get_object") else cs
    if not (isinstance(cs, list) and len(cs) == 4 and cs[0] == "/Indexed"):
        return None
    base = cs[1].get_object() if hasattr(cs[1], "get_object") else cs[1]
    n, name = _cs({"/ColorSpace": base})
    if n is None:
        return None
    tab = cs[3].get_object() if hasattr(cs[3], "get_object") else cs[3]
    if hasattr(tab, "get_data"):
        tab = tab.get_data()
    elif hasattr(tab, "original_bytes"):
        tab = tab.original_bytes
    tab = bytes(tab)
    entries_n = int(cs[2]) + 1
    if len(tab) < entries_n * n:
        return None
    return {"n": n, "name": name, "base": list.__getitem__(cs, 1), "table": tab[: entries_n * n] + b"\0" * (256 * n - entries_n * n)}


def _expand(idx, ix):
    n, tab = ix["n"], ix["table"]
    out = bytearray(len(idx) * n)
    for c in range(n):
        out[c::n] = idx.translate(bytes(tab[k * n + c] for k in range(256)))
    return bytes(out)


def survey(w, src_path, tmp, cancel=None):
    """Lists the images of the PdfWriter `w` (opened from src_path) with what is needed to plan their compression."""
    from pypdf.generic import IndirectObject
    use = pftool.call("imageuse", {"pdf": src_path})
    drawn = {}        # idnum -> (max w_pt, max h_pt)
    for pg in use["pages"]:
        page = w.pages[pg["page"]]
        for u in pg["uses"]:
            res = page.get("/Resources")
            ref = None
            try:
                for name in u["chain"]:
                    xo = res.get_object()["/XObject"].get_object()
                    ref = xo.raw_get("/" + name) if ("/" + name) in xo else None
                    if ref is None:
                        break
                    res = ref.get_object().get("/Resources")
            except Exception:
                ref = None
            if isinstance(ref, IndirectObject):
                a, b = drawn.get(ref.idnum, (0.0, 0.0))
                drawn[ref.idnum] = (max(a, u["w_pt"]), max(b, u["h_pt"]))
    images, seen, kept, smask_users = [], set(), {}, {}

    def keep(reason, size):
        k = kept.setdefault(reason, {"count": 0, "bytes": 0})
        k["count"] += 1
        k["bytes"] += size

    def visit(res):
        xo = (res or {}).get("/XObject") if res is not None else None
        xo = xo.get_object() if xo is not None else {}
        for name, ref in list(xo.items()):
            if not isinstance(ref, IndirectObject) or ref.idnum in seen:
                continue
            seen.add(ref.idnum)
            o = ref.get_object()
            if o.get("/Subtype") == "/Form":
                visit(o.get("/Resources"))
                continue
            if o.get("/Subtype") != "/Image":
                continue
            size = len(o._data)
            flt = o.get("/Filter")
            flt = flt[0] if isinstance(flt, list) and len(flt) == 1 else flt
            n, csname = _cs(o)
            indexed = _indexed(o) if n is None else None
            if indexed:
                n, csname = indexed["n"], "palette (" + indexed["name"] + ")"
            if o.get("/ImageMask") or int(o.get("/BitsPerComponent", 0)) != 8:
                keep("1-bit or 16-bit image or stencil mask", size)
                continue
            if n is None:
                keep(csname + " (left as it is)", size)
                continue
            if o.get("/Mask") is not None:
                keep("colour-key mask (needs exact colours)", size)
                continue
            dec = o.get("/Decode")
            if dec is not None and [float(x) for x in dec] != ([0.0, 255.0] if indexed else [0.0, 1.0] * n):
                keep("inverted or remapped samples (Decode)", size)
                continue
            if flt not in (None, "/FlateDecode", "/DCTDecode"):
                keep(f"{str(flt)[1:]} images (left as they are)", size)
                continue
            if size < 40_000:
                keep("small images (under 40 KB)", size)
                continue
            wpx, hpx = int(o["/Width"]), int(o["/Height"])
            dw = drawn.get(ref.idnum)
            ppi = None
            if dw and dw[0] > 0 and dw[1] > 0:
                ppi = min(wpx / (dw[0] / 72), hpx / (dw[1] / 72))
            im = {"ref": ref, "id": ref.idnum, "n": n, "cs": csname, "kind": "jpeg" if flt == "/DCTDecode" else "raw",
                  "w": wpx, "h": hpx, "size": size, "drawn_pt": dw, "ppi": ppi, "indexed": indexed}
            sm = o.raw_get("/SMask") if "/SMask" in o else None
            if isinstance(sm, IndirectObject):
                smo = sm.get_object()
                sflt = smo.get("/Filter")
                sflt = sflt[0] if isinstance(sflt, list) and len(sflt) == 1 else sflt
                if smo.get("/Matte") is not None:
                    im["fixed_size"] = True          # a pre-multiplied mask must keep the image's own pixel size
                elif (smo.get("/ColorSpace") == "/DeviceGray" and int(smo.get("/BitsPerComponent", 0)) == 8
                      and sflt in (None, "/FlateDecode") and smo.get("/Decode") is None and len(smo._data) >= 40_000):
                    im["smask"] = {"ref": sm, "id": sm.idnum, "n": 1, "kind": "raw", "w": int(smo["/Width"]),
                                   "h": int(smo["/Height"]), "size": len(smo._data), "drawing": False, "mask": True}
                    smask_users[sm.idnum] = smask_users.get(sm.idnum, 0) + 1
            images.append(im)
    for page in w.pages:
        visit(page.get("/Resources"))
    for im in images:                                # a soft mask shared by two images is left alone
        if im.get("smask") and smask_users.get(im["smask"]["id"], 0) != 1:
            del im["smask"]
    # decode once each for the photo/drawing analysis (raw samples are written for later passes)
    jobs = []
    for im in images:
        o = im["ref"].get_object()
        if im["kind"] == "jpeg":
            path = os.path.join(tmp, f"{im['id']}.jpg")
            with open(path, "wb") as fh:
                fh.write(o._data)
            im["src"] = {"src": path, "kind": "jpeg"}
        else:
            try:
                # pypdf stops at 75 MB of decompressed data (a guard against hostile files); a large image of a
                # known size may need more, so the limit is raised to exactly what this image declares
                need_b = im["w"] * im["h"] * im["n"] + (im["h"] + 1) * 8
                with _limits(need_b):
                    raw = o.get_data()
            except Exception as e:
                im["skip"] = "could not be decoded"
                im["error"] = repr(e)
                continue
            if im["indexed"]:                       # palette: each index becomes its colour in the base space
                raw = _expand(raw[: im["w"] * im["h"]], im["indexed"])
            if len(raw) < im["w"] * im["h"] * im["n"]:
                im["skip"] = "unexpected sample layout"
                continue
            path = os.path.join(tmp, f"{im['id']}.raw")
            with open(path, "wb") as fh:
                fh.write(raw[: im["w"] * im["h"] * im["n"]])
            im["src"] = {"src": path, "kind": "raw", "width": im["w"], "height": im["h"], "components": im["n"]}
        if im.get("smask"):
            sm = im["smask"]
            try:
                smo = sm["ref"].get_object()
                with _limits(sm["w"] * sm["h"] + (sm["h"] + 1) * 8):
                    sraw = smo.get_data()
                assert len(sraw) >= sm["w"] * sm["h"]
                spath = os.path.join(tmp, f"{sm['id']}.raw")
                with open(spath, "wb") as fh:
                    fh.write(sraw[: sm["w"] * sm["h"]])
                sm["src"] = {"src": spath, "kind": "raw", "width": sm["w"], "height": sm["h"], "components": 1}
            except Exception:
                del im["smask"]
        jobs.append(im)
    res = _batch([{**im["src"], "analyse": True, "outs": []} for im in jobs], cancel)
    for im, r in zip(jobs, res):
        if "error" in r:
            im["skip"] = "could not be decoded"
            continue
        a = r["analysis"]
        im["analysis"] = a
        im["drawing"] = is_drawing(a)
    for im in images:
        if im.get("skip"):
            keep(im["skip"], im["size"])
    return [im for im in images if not im.get("skip")], kept


def is_drawing(a):
    """Drawings, diagrams, boards with text: a flat background (any colour: these portfolios have black ones) with
    many sharp, high-contrast edges in what is not background, or very few colours. Renders and photographs on a
    plain background have soft content (few edges per pixel of content). Tuned on the user's portfolio:
    plans, boards and line drawings measured 0.21 to 0.9 edges per content pixel, renders 0.02 to 0.18."""
    content = max(1e-6, 1 - a["dominant"])
    density = a["edges"] / content
    return (a["dominant"] >= 0.45 and density >= 0.2) or (a["dominant"] >= 0.3 and a["colours"] <= 64)


def _batch(jobs, cancel=None, chunk=6):
    """Runs `pftool images` on chunks in parallel; keeps the order of `jobs`."""
    if not jobs:
        return []
    parts = [jobs[i:i + chunk] for i in range(0, len(jobs), chunk)]
    out = [None] * len(parts)
    workers = max(2, min(6, (os.cpu_count() or 4) // 2))
    with concurrent.futures.ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(pftool.call, "images", {"jobs": p}, 1800): i for i, p in enumerate(parts)}
        for f in concurrent.futures.as_completed(futs):
            if cancel and cancel():
                for g in futs:
                    g.cancel()
                raise Cancelled()
            out[futs[f]] = f.result()["results"]
    return [r for part in out for r in part]


def plan_level(im, level, opts):
    """What happens to one image at a level: None (kept) or {format, quality, w, h}."""
    if im["n"] == 4 and opts.get("color") == "strict":
        return None
    drawing = im["drawing"] and opts.get("protect_drawings", True)
    q, ppi = LEVELS[level]["drawing" if drawing else "photo"]
    scale = 1.0
    if im["ppi"] and im["ppi"] > ppi * RESAMPLE_ABOVE and not im.get("fixed_size"):
        scale = ppi / im["ppi"]
    nw, nh = max(1, round(im["w"] * scale)), max(1, round(im["h"] * scale))
    resampled = scale < 1.0
    if q is None:                                     # a drawing that stays lossless
        if im["kind"] == "raw" and resampled and not im.get("indexed"):
            return {"format": "raw", "w": nw, "h": nh}
        return None
    if im["kind"] == "jpeg" and not resampled and q > 0.65:
        return None                                   # no second JPEG generation without a real gain in pixels
    return {"format": "jpeg", "quality": q, "w": nw, "h": nh, "chroma": not drawing}


def encode_level(images, level, opts, tmp, cache, cancel=None):
    """Encodes every image for a level (results cached by their parameters); returns {id: (path, size, plan)}."""
    todo, out = [], {}
    for im in images:
        p = plan_level(im, level, opts)
        if p is None:
            continue
        pairs = [(im, p)]
        sm = im.get("smask")
        if sm and (p["w"], p["h"]) != (im["w"], im["h"]):
            # the soft mask is reduced by the same factor, losslessly (its edges stay where they were)
            k = p["w"] / im["w"]
            sw, sh = max(1, round(sm["w"] * k)), max(1, round(sm["h"] * k))
            if sw < sm["w"]:
                pairs.append((sm, {"format": "raw", "w": sw, "h": sh}))
        for e, pe in pairs:
            key = (e["id"], pe["format"], pe.get("quality"), pe["w"], pe["h"])
            if key in cache:
                out[e["id"]] = cache[key]
                continue
            path = os.path.join(tmp, f"{e['id']}-{pe['format']}-{pe.get('quality')}-{pe['w']}x{pe['h']}.{'jpg' if pe['format'] == 'jpeg' else 'bin'}")
            todo.append((e, pe, key, path))
    res = _batch([{**im["src"], "outs": [{"out": path, "format": p["format"], "quality": p.get("quality", 0.85), "w": p["w"], "h": p["h"],
                                       "ycck": True, "chroma": bool(p.get("chroma"))}]}
                  for im, p, key, path in todo], cancel)
    for (im, p, key, path), r in zip(todo, res):
        if "error" in r or not r["outs"] or "error" in r["outs"][0]:
            continue
        if p["format"] == "raw":                      # lossless: Flate here, in Python's zlib
            with open(path, "rb") as fh:
                data = zlib.compress(fh.read(), 9)
            path = path[:-4] + ".flate"
            with open(path, "wb") as fh:
                fh.write(data)
            os.remove(path[:-6] + ".bin")
        size = os.path.getsize(path)
        cache[key] = (path, size, p) if size < im["size"] * 0.95 else (None, im["size"], None)
        out[im["id"]] = cache[key]
    return {k: v for k, v in out.items() if v[0]}


def duplicates(w):
    """Image XObjects with identical bytes and dictionary: {duplicate idnum: first idnum}."""
    from pypdf.generic import IndirectObject
    first, dup = {}, {}
    for i, o in enumerate(w._objects):
        if o is None or not hasattr(o, "_data") or o.get("/Subtype") != "/Image":
            continue
        d = {k: repr(v) for k, v in o.items() if k != "/Length"}
        key = hashlib.sha256(o._data + repr(sorted(d.items())).encode()).hexdigest()
        if key in first:
            dup[i + 1] = first[key]
        else:
            first[key] = i + 1
    return dup


def _repoint(w, dup):
    """Points every reference to a duplicate at its first copy, then empties the duplicate."""
    from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, NullObject

    def fix(v):
        if isinstance(v, IndirectObject):
            return IndirectObject(dup[v.idnum], 0, w) if v.idnum in dup else v
        if isinstance(v, DictionaryObject):
            for k in list(v.keys()):
                dict.__setitem__(v, k, fix(dict.__getitem__(v, k)))
            return v
        if isinstance(v, ArrayObject):
            for i in range(len(v)):
                v[i] = fix(list.__getitem__(v, i))
            return v
        return v
    for o in w._objects:
        if isinstance(o, (DictionaryObject, ArrayObject)):
            fix(o)
    for d in dup:
        w._objects[d - 1] = NullObject()


def mix(images, better, stronger, goal):
    """Starts from the better level and moves single images (with their soft masks) to the stronger level, largest
    saving first, until the predicted size is under the goal. Returns (chosen, number of images moved)."""
    (size, ch1), (_, ch2) = better, stronger
    chosen = dict(ch1)

    def ids(im):
        return [im["id"]] + ([im["smask"]["id"]] if im.get("smask") else [])

    def cost(ch, im):
        return sum(ch[i][1] if i in ch else e["size"] for i, e in zip(ids(im), [im] + ([im["smask"]] if im.get("smask") else [])))
    gains = sorted(((cost(ch1, im) - cost(ch2, im), im) for im in images), key=lambda x: -x[0])
    moved = 0
    for gain, im in gains:
        if size <= goal or gain <= 0:
            break
        for i in ids(im):
            if i in ch2:
                chosen[i] = ch2[i]
            else:
                chosen.pop(i, None)
        size -= gain
        moved += 1
    return chosen, moved


def entries(images):
    """The images and the soft masks that may change with them."""
    return images + [im["smask"] for im in images if im.get("smask")]


def apply(w, images, chosen):
    from pypdf.generic import IndirectObject, NameObject, NumberObject, StreamObject
    for im in entries(images):
        c = chosen.get(im["id"])
        if not c:
            continue
        path, size, p = c
        ref = IndirectObject(im["id"], 0, w)          # the object of this writer (a fresh clone of the source)
        o = ref.get_object()
        new = StreamObject()
        for k, v in o.items():
            if k not in ("/Filter", "/DecodeParms", "/Length", "/Width", "/Height"):
                new[NameObject(k)] = v
        if im.get("indexed"):                         # the samples are now colours of the palette's base space
            new[NameObject("/ColorSpace")] = im["indexed"]["base"]
            if "/Decode" in new:
                del new["/Decode"]
        new[NameObject("/Filter")] = NameObject("/DCTDecode" if p["format"] == "jpeg" else "/FlateDecode")
        new[NameObject("/Width")] = NumberObject(p["w"])
        new[NameObject("/Height")] = NumberObject(p["h"])
        with open(path, "rb") as fh:
            new._data = fh.read()
        w._replace_object(ref, new)


def compress(src, out, preset=None, target_mb=None, opts=None, progress=None, cancel=None, measure=None):
    """Writes `out` from `src`. preset: a PRESETS key; target_mb: a size limit (then the best level that fits is
    searched, starting from the preset's level or the best one). `measure(path)` may give the size of what is really
    delivered from a written candidate (the export's spread PDF differs a little); the target is judged on it. Returns a report (never raises for a missed target)."""
    from pypdf import PdfReader, PdfWriter
    opts = dict(opts or {})
    progress = progress or (lambda m, f: None)
    allow_low = bool(opts.get("allow_below_floor"))
    tmp = tempfile.mkdtemp(prefix="pf-compress-")
    rep = {"source_bytes": os.path.getsize(src), "target_mb": target_mb, "preset": preset, "levels_tried": [],
           "warnings": [], "kept": {}, "options": opts}
    try:
        w = PdfWriter(clone_from=src)
        progress("Compression: measuring images", 0.0)
        images, kept = survey(w, src, tmp, cancel)
        rep["kept"] = kept
        rep["images"] = {"candidates": len(images), "drawings": sum(1 for im in images if im["drawing"]),
                         "cmyk": sum(1 for im in images if im["n"] == 4)}
        dup = duplicates(w)
        dup_bytes = sum(len(w._objects[d - 1]._data) for d in dup)
        rep["duplicates"] = {"count": len(dup), "bytes": dup_bytes}
        dup_ids = set(dup)
        images = [im for im in images if im["id"] not in dup_ids]
        cache = {}
        base = rep["source_bytes"] - dup_bytes

        def predicted(level):
            ch = encode_level(images, level, opts, tmp, cache, cancel)
            return base - sum(e["size"] for e in entries(images) if e["id"] in ch) + sum(c[1] for c in ch.values()), ch
        level = PRESETS.get(preset or "", {}).get("level")
        last = len(LEVELS) - 1 if allow_low else FLOOR
        def select(goal):
            """The best level (and mix) predicted under the goal: (level, chosen, unreachable, mixed)."""
            lo, hi = start, max(start, last)
            found = None
            while lo <= hi:
                mid = (lo + hi) // 2
                if mid not in tried:
                    progress(f"Compression: trying {LEVELS[mid]['label']}", 0.1 + 0.6 * min(len(tried), 5) / 5)
                    tried[mid] = predicted(mid)
                    rep["levels_tried"].append({"level": LEVELS[mid]["key"], "label": LEVELS[mid]["label"], "predicted_bytes": tried[mid][0]})
                if tried[mid][0] <= goal:
                    found, hi = mid, mid - 1
                else:
                    lo = mid + 1
            if found is None:
                lv = last
                if lv not in tried:
                    tried[lv] = predicted(lv)
                return lv, tried[lv][1], True, None
            if found > start:
                # between two levels: only the images that save most go to the stronger one, until the goal is met,
                # so the rest keep the better level's quality
                if found - 1 not in tried:
                    tried[found - 1] = predicted(found - 1)
                ch, moved = mix(images, tried[found - 1], tried[found], goal)
                return found, ch, False, {"from": LEVELS[found - 1]["key"], "to": LEVELS[found]["key"], "images_moved": moved, "images": len(images)}
            return found, tried[found][1], False, None

        def pred_of(ch):
            return base - sum(e["size"] for e in entries(images) if e["id"] in ch) + sum(c[1] for c in ch.values())

        def write(ch):
            wr = PdfWriter(clone_from=src)
            apply(wr, images, ch)
            if dup:
                _repoint(wr, dup)
            with open(out, "wb") as fh:
                wr.write(fh)
            return os.path.getsize(out)
        tried, mixed, unreachable = {}, None, False
        if target_mb:
            limit = float(target_mb) * 1_000_000      # decimal megabytes, as Finder and upload forms count them
            goal = limit * MARGIN
            start = level if level is not None else 0
            if rep["source_bytes"] - dup_bytes <= goal and level is None:
                chosen, level = {}, None
            else:
                level, chosen, unreachable, mixed = select(goal)
        elif level is not None:
            progress(f"Compression: {LEVELS[level]['label']}", 0.2)
            chosen = encode_level(images, level, opts, tmp, cache, cancel)
        else:
            chosen = {}
        progress("Compression: writing the PDF", 0.8)
        size = write(chosen)
        size_m = measure(out) if (measure and target_mb) else size
        if target_mb and level is not None:
            # the prediction leaves out what writing changes (object tables, emptied doubles): measure once, correct
            # the goal by the error and choose again from the images already encoded, so no quality is given away
            # and the limit is still kept
            p0 = pred_of(chosen)
            if p0 > 0 and (size_m > limit or size_m < goal * 0.985):
                level2, chosen2, unreach2, mixed2 = select(goal * p0 / size_m)
                if chosen2 != chosen:
                    progress("Compression: writing the PDF again (calibrated)", 0.9)
                    size2 = write(chosen2)
                    size2_m = measure(out) if measure else size2
                    if size2_m <= limit or size2_m <= size_m:
                        level, chosen, unreachable, mixed, size, size_m = level2, chosen2, unreach2, mixed2, size2, size2_m
                    else:
                        size = write(chosen)
                        size_m = measure(out) if measure else size
                rep["calibrated"] = True
        rep["measured_bytes"] = size_m
        if unreachable and size_m > float(target_mb) * 1_000_000:
            rep["target_unreachable"] = True
        if mixed:
            rep["mixed"] = mixed
        if size >= rep["source_bytes"] and not chosen and not dup:
            shutil.copyfile(src, out)
            size = rep["source_bytes"]
        rep["at_strongest"] = level is not None and level >= last
        label = LEVELS[level]["label"] if level is not None else "nothing recompressed"
        if mixed:
            fl = LEVELS[int(mixed["from"][1:])]["label"]
            label = f"{fl}; {mixed['images_moved']} of {mixed['images']} images at {label}"
        rep.update(level=LEVELS[level]["key"] if level is not None else None, level_label=label,
                   bytes=size, recoded=len(chosen),
                   recoded_cmyk=sum(1 for im in images if im["id"] in chosen and im["n"] == 4),
                   recoded_drawings=sum(1 for im in images if im["id"] in chosen and im["drawing"]),
                   resampled=sum(1 for im in images if im["id"] in chosen and (chosen[im["id"]][2]["w"], chosen[im["id"]][2]["h"]) != (im["w"], im["h"])))
        if level is not None and level > FLOOR:
            rep["warnings"].append("Photographs are below 150 ppi and drawings below 250 ppi: check small text and fine lines.")
        low = [im for im in images if im["id"] in chosen and im["drawing"] and chosen[im["id"]][2]["format"] == "jpeg"]
        if low:
            rep["warnings"].append(f"{len(low)} drawing image(s) were saved as JPEG: check fine lines and small text at high zoom.")
        return rep
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
