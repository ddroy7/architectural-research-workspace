"""Portfolio Studio: clean individual project PDFs from Illustrator presentations.

Steps for one Illustrator file, all on a working copy:
1. Mirror: a working folder that repeats the source's folders up to its master folder, with a copy of the .ai and
   symbolic links to every other entry, so links stored relative to the document resolve. Originals are only read.
2. Inspect in Illustrator: artboards, layers, texts, fonts, small marks near the bottom, placed (linked) items.
3. Detect the old portfolio footer: signature (the name set in Settings as the footer signature, e.g. "A. Author | portfolio"), page numbers, the category and project
   line repeated at the bottom left, and the thin separators next to them. Other text near the bottom is kept and
   listed for review.
4. Clean and export: the footer items are removed from the working copy (each checked against its inspected
   position and text first), missing links found and verified are relinked in the copy, and the chosen artboards
   are exported as a PDF ("[High Quality Print]", Acrobat 7, vector, transparency kept).
5. Check: page count and sizes, blank pages, footer words left at the bottom, missing links and fonts, and a pixel
   comparison with the PDF stored inside the original .ai (the PDF-compatible part): outside the removed footer,
   the pages must look the same.
6. Register: the PDF is stored in Data/Portfolio Studio/generated/<ID>/ as <ID>_<Name>_V<nn>_Clean.pdf, linked to
   the project with a version, and its provenance (source path, modification date, SHA-256, artboards, removed
   items, relinked images, checks) is kept in the setting `pf_generated`.
"""
import datetime
import hashlib
import json
import os
import re
import shutil
import uuid

from . import db
from .api import need
from .indexer import sha256
from .web import HttpError, Response, route

MM = 72 / 25.4
class _Signature:
    """The author's footer signature, typed in Portfolio Studio settings (pf_footer_signature). Empty: none detected."""
    def search(self, s):
        name = (db.get_setting("pf_footer_signature", "") or "").strip()
        return bool(name) and re.search(r"\s*".join(map(re.escape, name.split())), s or "", re.I) is not None


SIGNATURE = _Signature()
CATEGORY = re.compile(r"^(competition|academic|professional|studio|thesis|research|internship|workshop|project|"
                      r"undergraduate|graduate|independent|personal|design charrette|competition entries)\b", re.I)


def _store(*sub):
    from .portfolio import store
    return store(*sub)


def roots():
    """Folders the user authorised as master project folders (searched for missing links, mirrored for copies)."""
    st = db.get_setting("pf_folders", {}) or {}
    out = list(st.get("prep_roots") or [])
    if st.get("master"):
        out.append(st["master"])
    return [r for r in dict.fromkeys(out) if os.path.isdir(r)]


def _root_of(path):
    best = None
    for r in roots():
        if path.startswith(r.rstrip("/") + "/") and (best is None or len(r) > len(best)):
            best = r
    return best or os.path.dirname(path)


def mirror(src, extra=None):
    """Working copy of `src` inside a mirrored folder tree (see module note). Returns (copy, folder to delete).
    `extra` {name: path}: files found elsewhere for missing links, linked beside the copy under the name the
    document stores, so Illustrator resolves each missing link itself, by its own stored name."""
    root = _root_of(src).rstrip("/")
    base = os.path.join(_store("cache", "work"), "m-" + uuid.uuid4().hex[:10])
    rel = os.path.relpath(os.path.dirname(src), os.path.dirname(root))
    parts = rel.split(os.sep)
    cur_src, cur_dst = os.path.dirname(root), base
    for i, part in enumerate(parts):
        cur_src, cur_dst = os.path.join(cur_src, part), os.path.join(cur_dst, part)
        os.makedirs(cur_dst, exist_ok=True)
        nxt = parts[i + 1] if i + 1 < len(parts) else None
        for e in os.listdir(cur_src):
            if e.startswith(".") or e == nxt or (nxt is None and e == os.path.basename(src)):
                continue
            os.symlink(os.path.join(cur_src, e), os.path.join(cur_dst, e))
    cp = os.path.join(cur_dst, os.path.basename(src))
    for name, path in (extra or {}).items():
        dst = os.path.join(cur_dst, name)
        if not os.path.lexists(dst):
            os.symlink(path, dst)
    shutil.copyfile(src, cp)
    if sha256(cp) != sha256(src):
        shutil.rmtree(base, ignore_errors=True)
        raise HttpError(500, "The working copy differs from the original; nothing was done")
    return cp, base


def _run(*args):
    from .illustrator import run
    return run(*args)


def _cache_path(digest):
    return os.path.join(_store("cache", "inspect"), digest + ".json")


def inspect(src):
    """Illustrator's view of a file (cached by content)."""
    digest = sha256(src)
    cp = _cache_path(digest)
    if os.path.exists(cp):
        with open(cp, encoding="utf-8") as fh:
            return json.load(fh)
    work, base = mirror(src)
    out = os.path.join(base, "inspect.json")
    try:
        _run("inspect", work, out)
        with open(out, encoding="utf-8") as fh:
            ins = json.load(fh)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    ins["sha256"] = digest
    ins["linked_paths"] = sorted(set(re.findall(r"<stRef:filePath>([^<]*)</stRef:filePath>", ins.pop("xmp", "") or "")))
    with open(cp, "w", encoding="utf-8") as fh:
        json.dump(ins, fh)
    return ins


def _norm(s):
    s = re.sub(r"[\x00-\x1f|  ]+", " ", s or "")
    return " ".join(s.split())


def _up_mm(b, r):
    return (b[3] - r[3]) / MM, (b[1] - r[3]) / MM


def detect(ins):
    """The old portfolio footer items of an inspected file: {remove: [...], review: [...], by_board: {n: [...]}}."""
    boards = ins["artboards"]
    strip = []
    for t in ins["texts"]:
        if t["board"] < 0 or t["hidden"]:
            continue
        up, top = _up_mm(t["b"], boards[t["board"]]["rect"])
        if up < 14 and top < 24:
            strip.append(dict(t, s=_norm(t["text"])))
    shape = {}
    for t in strip:                                  # the same line at the same place on several artboards
        k = (re.sub(r"\d+", "#", t["s"].lower()), round((t["b"][0] - boards[t["board"]]["rect"][0]) / MM / 4))
        shape.setdefault(k, set()).add(t["board"])
    remove, review = [], []
    for t in strip:
        s, why = t["s"], None
        if not s:
            continue
        k = (re.sub(r"\d+", "#", s.lower()), round((t["b"][0] - boards[t["board"]]["rect"][0]) / MM / 4))
        if len(s) <= 70 and (t["size"] or 0) <= 16:
            if SIGNATURE.search(s) and (re.search(r"portfolio", s, re.I) or len(s) <= 24):
                why = "signature"
            elif s.lower() == "portfolio" or (SIGNATURE.search(s) and s.lower().endswith("| portfolio")):
                why = "signature"
            elif re.fullmatch(r"\d{1,3}", s):
                why = "page number"
            elif CATEGORY.match(s) and len(s) <= 60:
                why = "category and project"
            elif len(shape.get(k, ())) >= 2 and len(s) <= 50:
                why = "repeated footer line"
        item = {"kind": "text", "i": t["i"], "text": t["text"], "b": t["b"], "board": t["board"] + 1, "s": s}
        if why:
            item["why"] = why
            if t["clip"]:
                review.append(dict(item, why="footer text is a clipping path: " + why))
            else:
                remove.append(item)
        else:
            review.append(dict(item, why="text near the bottom, kept"))
    near = {}
    for it in remove:
        near.setdefault(it["board"] - 1, []).append(it["b"])
    for m in ins["marks"]:
        if m["board"] < 0 or m["hidden"] or m["clipping"] or not m["stroked"] or m["filled"]:
            continue
        up, top = _up_mm(m["b"], boards[m["board"]]["rect"])
        if not (up < 14 and m["w"] <= 2 and 3 * MM <= m["h"] <= 12 * MM):
            continue
        for b in near.get(m["board"], []):
            if b[0] - 8 * MM <= m["b"][0] <= b[2] + 8 * MM and abs(((m["b"][1] + m["b"][3]) - (b[1] + b[3])) / 2) < 8 * MM:
                remove.append({"kind": "path", "i": m["i"], "b": m["b"], "board": m["board"] + 1, "why": "separator"})
                break
    by_board = {}
    for it in remove:
        by_board.setdefault(it["board"], []).append(it.get("s") or it["why"])
    return {"remove": remove, "review": review, "by_board": by_board}


def missing_links(ins):
    return [p for p in ins["placed"] if p["missing"]]


def _fonts_missing(ins):
    return [f["name"] for f in ins.get("fonts", []) if not f["installed"]]


def _ranges(nums):
    from .illustrator import _ranges as r
    return r(nums)


def _mask(b, r, grow=1.2):
    return [(b[0] - r[0]) / MM - grow, (r[1] - b[1]) / MM - grow, (b[2] - b[0]) / MM + 2 * grow, (b[1] - b[3]) / MM + 2 * grow]


def check(src, ins, pdf, ref, boards, removed):
    """Deterministic checks of an exported clean PDF against its source (see module note, step 5)."""
    from pypdf import PdfReader
    from . import pftool
    rep = {"problems": [], "warnings": []}
    rd = PdfReader(pdf)
    n = len(rd.pages)
    rep["pages"] = n
    rep["sizes_mm"] = [[round(float(p.mediabox.width) / MM, 1), round(float(p.mediabox.height) / MM, 1)] for p in rd.pages]
    if n != len(boards):
        rep["problems"].append(f"{n} pages for {len(boards)} artboards")
    for k, bi in enumerate(boards[:n]):
        a = ins["artboards"][bi - 1]
        if abs(rep["sizes_mm"][k][0] - a["w_mm"]) > 1 or abs(rep["sizes_mm"][k][1] - a["h_mm"]) > 1:
            rep["problems"].append(f"page {k + 1}: {rep['sizes_mm'][k]} mm, artboard {bi} is {round(a['w_mm'], 1)} x {round(a['h_mm'], 1)} mm")
    blank = pftool.call("blank", {"pdf": pdf}, timeout=1800).get("blank") or []
    if blank:
        rep["problems"].append("blank pages: " + ", ".join(str(b + 1) for b in blank))
    corners = pftool.call("corners", {"pdf": pdf, "strip_mm": 14}, timeout=1800)["pages"]
    left = []
    for k, c in enumerate(corners):
        s = _norm(c["bottom"])
        if SIGNATURE.search(s) or re.search(r"\bportfolio\b", s, re.I) or re.fullmatch(r".*\b\d{1,3}\s*$", s or "x"):
            left.append(f"page {k + 1}: '{s[:60]}'")
    if left:
        rep["warnings"].append("text left at the bottom (check it is not an old footer): " + "; ".join(left))
    # 1) the cleanup alone: against Illustrator's export of the same artboards from the untouched working copy
    rep["compare"] = []
    for k, bi in enumerate(boards[:n]):
        r = ins["artboards"][bi - 1]["rect"]
        masks = [_mask(it["b"], r) for it in removed if it["board"] == bi]
        d = pftool.call("diff", {"a": ref, "page_a": k, "b": pdf, "page_b": k, "dpi": 50, "tolerance": 24, "masks": masks}, timeout=1800)
        if "error" in d:
            rep["problems"].append(f"page {k + 1}: not compared ({d['error']})")
            continue
        share = d["differ_outside"] / max(1, d["pixels"])
        c = {"page": k + 1, "artboard": bi, "cleanup_outside_pct": round(share * 100, 3), "footer_pixels_changed": d["differ_inside"]}
        rep["compare"].append(c)
        if share > 0.0005:
            rep["problems"].append(f"page {k + 1}: the cleanup changed artwork outside the footer ({round(share * 100, 3)} %, first at {[[round(v) for v in x] for x in d['first_outside_mm'][:2]]} mm)")
        if masks and d["differ_inside"] == 0:
            rep["warnings"].append(f"page {k + 1}: nothing visible changed where the footer was removed")
    # 2) against the copy Illustrator saved inside the .ai (what the file showed when it was last saved)
    try:
        orig_n = len(PdfReader(src).pages)
    except Exception:
        orig_n = 0
    rep["saved_copy"] = []
    if orig_n == len(ins["artboards"]):
        for k, bi in enumerate(boards[:n]):
            d = pftool.call("diff", {"a": src, "page_a": bi - 1, "b": ref, "page_b": k, "dpi": 40, "tolerance": 40}, timeout=1800)
            if "error" in d:
                continue
            share = d["differ_outside"] / max(1, d["pixels"])
            rep["saved_copy"].append({"page": k + 1, "artboard": bi, "differ_pct": round(share * 100, 2)})
            if share > 0.015:
                rep["warnings"].append(f"page {k + 1} (artboard {bi}) looks different from the copy saved in the .ai ({round(share * 100, 1)} %): compare them")
    else:
        rep["warnings"].append("the .ai stores no saved copy of every artboard: compared with Illustrator's own export only")
    return rep


def _compare_images(src, ins, ref, boards, rep, folder, stem):
    """Side-by-side pictures (saved copy | new PDF) of pages that look different from the copy saved in the .ai."""
    from . import pftool
    out = []
    rv = _store("generated", os.path.basename(folder), "review")
    for c in rep.get("saved_copy", []):
        if c["differ_pct"] <= 1.5:
            continue
        bi, k = c["artboard"], c["page"] - 1
        a = ins["artboards"][bi - 1]
        w, h = 200, 200 * a["h_mm"] / a["w_mm"]
        ops = [{"op": "rect", "x": 0, "y": 0, "w": 2 * w + 6, "h": h + 12, "fill": "#DDDDDD"},
               {"op": "text", "x": 2, "y": 6, "text": f"Left: copy saved in {os.path.basename(src)}, artboard {bi}.  Right: new clean PDF, page {k + 1}.", "size_pt": 9},
               {"op": "rect", "x": 2, "y": 9, "w": w, "h": h, "fill": "#FFFFFF"},
               {"op": "pdfpage", "path": src, "page": bi - 1, "x": 2, "y": 9, "w": w, "h": h},
               {"op": "rect", "x": w + 4, "y": 9, "w": w, "h": h, "fill": "#FFFFFF"},
               {"op": "pdfpage", "path": ref, "page": k, "x": w + 4, "y": 9, "w": w, "h": h}]
        pdf = os.path.join(rv, f"{stem}_page{k + 1}_compare.pdf")
        try:
            pftool.call("overlay", {"out": pdf, "pages": [{"w_mm": 2 * w + 6, "h_mm": h + 12, "ops": ops}]}, timeout=1800)
            png = pdf[:-4] + ".png"
            pftool.call("render", {"pdf": pdf, "page": 0, "dpi": 90, "out": png}, timeout=1800)
            os.remove(pdf)
            out.append(png)
        except Exception:
            pass
    return out


def _short(name):
    s = re.split(r"\s+[–—:-]\s+|:", name)[0]
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")[:30] or "Project"


def next_version_no(atlas_id):
    gen = db.get_setting("pf_generated", {}) or {}
    nos = [g.get("version_no") or 0 for g in gen.values() if g.get("atlas_id") == atlas_id]
    return max(nos + [0]) + 1


def _ensure_source_file(pid, src):
    from .portfolio import _add_file
    row = db.one("SELECT id FROM pf_files WHERE project_id=? AND path=? AND deleted_at IS NULL", (pid, src))
    if row:
        return row["id"]
    folder = os.path.basename(os.path.dirname(src))
    return _add_file(pid, src, "linked", f"Illustrator source, {folder}")


RULES = "2026-11-30.7"          # processing rules; a job made under other rules is redone when asked again
EXPORT = "[Press Quality]"   # closest to the InDesign portfolios: photos converted to the document CMYK, transparency kept
STEPS = ["source_inspected", "assets_verified", "missing_recovered", "footer_removed", "pdf_generated",
         "visual_checked", "approved", "linked", "manual_review"]


def job_key(atlas_id, digest, boards, export=None):
    k = f"{atlas_id}|{digest[:16]}|{_ranges(boards)}"
    return k if (export or EXPORT) == "[High Quality Print]" else k + "|" + re.sub(r"[^A-Za-z0-9]+", "", export or EXPORT)


def jobs():
    return db.get_setting("pf_prep_jobs", {}) or {}


def _save_job(job):
    js = jobs()
    js[job["key"]] = job
    db.set_setting("pf_prep_jobs", js)


def _pdf_fonts(pdf):
    """PostScript names of the fonts in a PDF (subset prefixes removed)."""
    from pypdf import PdfReader
    out = set()
    for pg in PdfReader(pdf).pages:
        res = pg.get("/Resources") or {}
        stack = [res]
        seen = 0
        while stack and seen < 400:
            r = stack.pop()
            seen += 1
            try:
                r = r.get_object()
                for f in (r.get("/Font") or {}).values():
                    n = str(f.get_object().get("/BaseFont") or "")
                    out.add(re.sub(r"^[A-Z]{6}\+", "", n.lstrip("/")))
                for x in (r.get("/XObject") or {}).values():
                    x = x.get_object()
                    if x.get("/Resources"):
                        stack.append(x["/Resources"])
            except Exception:
                continue
    return {f for f in out if f}


def _font_check(ins, boards, src, ref, saved):
    """Fonts: every font in the export must be one the document uses; every text block must render like the
    saved copy (same font, line breaks and place). Returns (problems, notes)."""
    from . import pftool
    probs, notes = [], []
    used = {f["name"] for f in ins.get("fonts", [])}
    out_fonts = _pdf_fonts(ref)
    extra = sorted(f for f in out_fonts if f not in used and not any(f.startswith(u) or u.startswith(f) for u in used))
    missing = [f["name"] for f in ins.get("fonts", []) if not f["installed"]]
    if missing:
        probs.append("fonts not installed: " + ", ".join(missing))
    if extra:      # fonts inside placed PDF or AI drawings come with them; live text is compared block by block below
        notes.append("fonts inside placed drawings (not live text): " + ", ".join(extra[:8]))
    notes.append("fonts: " + ", ".join(sorted(used)))
    if not saved:
        return probs, notes
    for k, b in enumerate(boards):
        r = ins["artboards"][b - 1]["rect"]
        tx = [t for t in ins["texts"] if t["board"] == b - 1 and not t["hidden"] and _norm(t["text"]) and
              (t["b"][2] - t["b"][0]) > 3 * MM and (t["b"][1] - t["b"][3]) > 2 * MM]
        if not tx:
            continue
        regions = [_mask(t["b"], r, grow=0.5) for t in tx]
        d = pftool.call("regions", {"a": src, "page_a": b - 1, "b": ref, "page_b": k, "dpi": 72, "tolerance": 60, "regions": regions}, timeout=1800)
        for t, g in zip(tx, d.get("regions", [])):
            share = g["differ"] / max(1, g["pixels"])
            if g["differ"] > 40 and share > 0.05:
                probs.append(f"artboard {b}: text '{_norm(t['text'])[:40]}' ({t['font']}) renders differently from the saved copy "
                             f"({round(share * 100)} % of its area): substituted font, line breaks or placement")
    return probs, notes


def _asset_check(src, ins, boards, ref, placed, saved):
    """Each recovered image against its own place in the saved copy. Generic names need a closer match."""
    from . import pftool
    probs, rows = [], []
    if not saved:
        return ["recovered images cannot be compared: the .ai stores no saved copy"], rows
    for k, b in enumerate(boards):
        r = ins["artboards"][b - 1]["rect"]
        mine = [p for p in placed if p.get("b") and _board_of(ins, p["b"]) == b - 1]
        if not mine:
            continue
        regions = [_mask(p["b"], r, grow=-0.8) for p in mine]
        d = pftool.call("regions", {"a": src, "page_a": b - 1, "b": ref, "page_b": k, "dpi": 60, "tolerance": 48, "regions": regions}, timeout=1800)
        for p, g in zip(mine, d.get("regions", [])):
            name = os.path.basename(p.get("path") or "?")
            generic = bool(GENERIC.match(os.path.splitext(name)[0].strip()))
            share = g["differ"] / max(1, g["pixels"])
            limit = 0.05 if generic else 0.10
            ok = g["pixels"] > 50 and share <= limit and g["ink_a"] > 0.02 * g["pixels"]
            rows.append({"artboard": b, "name": name, "path": p.get("path"), "differ_pct": round(share * 100, 1),
                         "generic": generic, "verified": ok})
            if not ok:
                why = ("the saved copy shows nothing there to compare with" if g["ink_a"] <= 0.02 * g["pixels"] else
                       f"{round(share * 100)} % of its frame differs from the saved copy (limit {int(limit * 100)} %{', generic name' if generic else ''})")
                probs.append(f"artboard {b}: recovered {name}: {why}")
    return probs, rows


def _board_of(ins, b):
    cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    for i, a in enumerate(ins["artboards"]):
        r = a["rect"]
        if r[0] <= cx <= r[2] and r[3] <= cy <= r[1]:
            return i
    return -1


def build(project_id, src, boards, label, recommend=False, remove=None, relink=None, note="", force=False):
    """One clean PDF from artboards `boards` (1-based, in order) of `src`, as a checkpointed job (setting
    `pf_prep_jobs`). Only a PDF that passes every check is linked; anything else waits for the user's review."""
    from pypdf import PdfReader
    pr = need(db.one("SELECT * FROM pf_projects WHERE id=? AND deleted_at IS NULL", (project_id,)), "Project")
    if not os.path.isfile(src) or not src.lower().endswith(".ai"):
        raise HttpError(400, f"Not an Illustrator file: {src}")
    st0 = os.stat(src)
    digest = sha256(src)
    ins = inspect(src)
    boards = [int(b) for b in boards] or list(range(1, len(ins["artboards"]) + 1))
    key = job_key(pr["atlas_id"], digest, boards, EXPORT)
    old = jobs().get(key)
    if old and not force and (old["state"] in ("linked", "rejected") or (old.get("rules") == RULES and old["state"] == "review")):
        return {"job": old, "reused": True}     # a linked PDF is never made again by itself (no doubled versions)
    job = {"key": key, "atlas_id": pr["atlas_id"], "project_id": project_id, "source": src, "sha256": digest,
           "modified": datetime.datetime.fromtimestamp(st0.st_mtime).isoformat(timespec="seconds"), "size": st0.st_size,
           "mtime": st0.st_mtime, "boards": boards, "label": label, "recommend": bool(recommend), "note": note,
           "rules": RULES, "export": EXPORT, "steps": {s: False for s in STEPS}, "state": "running", "problems": [], "warnings": [],
           "at": db.now(), "file_id": (old or {}).get("file_id"), "version_id": (old or {}).get("version_id")}
    job["steps"]["source_inspected"] = True
    det = detect(ins)
    rem = [it for it in (det["remove"] if remove is None else remove) if it["board"] in boards]
    miss = [p for p in missing_links(ins) if p["board"] + 1 in boards and not p["hidden"]]
    extra, recovered = recover(src, ins, boards, pr["atlas_id"]) if miss else ({}, [])
    relink = list(relink or [])
    work, base = mirror(src, extra)
    out, ref = os.path.join(base, "clean.pdf"), os.path.join(base, "reference.pdf")
    resf, specf = os.path.join(base, "clean-result.json"), os.path.join(base, "clean-spec.json")
    try:
        common = {"relink": relink, "artboards": _ranges(boards), "report": [m["i"] for m in miss], "preset": EXPORT}
        with open(specf + ".ref", "w", encoding="utf-8") as fh:
            json.dump(dict(common, remove=[], pdf=ref), fh, ensure_ascii=False)
        with open(specf, "w", encoding="utf-8") as fh:
            json.dump(dict(common, pdf=out, remove=[{"kind": it["kind"], "i": it["i"], "text": it.get("text", ""), "b": it["b"]} for it in rem]), fh, ensure_ascii=False)
        _run("clean", work, specf + ".ref", resf + ".ref")
        with open(resf + ".ref", encoding="utf-8") as fh:
            rres = json.load(fh)
        _run("clean", work, specf, resf)
        with open(resf, encoding="utf-8") as fh:
            res = json.load(fh)
        if not res.get("ok") or not res.get("exported"):
            raise HttpError(500, "Illustrator could not clean the copy: " + json.dumps(res.get("mismatched"))[:400])
        job["steps"]["footer_removed"] = bool(rem) or "none found"
        job["steps"]["pdf_generated"] = True
        if sha256(src) != digest:
            raise HttpError(500, "The original changed while it was being read; nothing was linked")
        still = sorted({b for b in res.get("missing_boards") or [] if b in boards})
        if still:
            job["problems"].append("linked images not found on artboard(s) " + ", ".join(map(str, still)))
            job["missing"] = [e for e in _unresolved_names(ins) if e not in extra]
        saved = len(PdfReader(src).pages) == len(ins["artboards"])
        rep = check(src, ins, out, ref, boards, rem)
        job["check"] = rep
        job["problems"] += rep["problems"]
        job["warnings"] += rep["warnings"]
        fprob, fnotes = _font_check(ins, boards, src, ref, saved)
        job["problems"] += fprob
        job["fonts"] = fnotes + fprob
        if miss:
            aprob, rows = _asset_check(src, ins, boards, ref, rres.get("placed") or [], saved)
            job["problems"] += aprob
            job["assets"] = rows
            for e in recovered:
                e["verified"] = "; ".join(f"{x['name']}: {x['differ_pct']} %{' ok' if x['verified'] else ' NOT confirmed'}"
                                          for x in rows if x["name"] == e["name"]) or "not placed on these artboards"
            job["recovered"] = recovered
            job["steps"]["missing_recovered"] = not still and not aprob
        job["steps"]["assets_verified"] = not still and not [p for p in job["problems"] if "recovered" in p]
        far = [c for c in rep.get("saved_copy", []) if c["differ_pct"] > 3]
        if far:
            job["problems"].append("looks different from the copy saved in the .ai: " + ", ".join(
                f"page {c['page']} (artboard {c['artboard']}) {c['differ_pct']} %" for c in far))
        job["steps"]["visual_checked"] = True
        rv = _store("generated", pr["atlas_id"], "review")
        stem = f"{pr['atlas_id']}_{_short(pr['name'])}_{os.path.splitext(os.path.basename(src))[0][:30]}_{_ranges(boards)}".replace(" ", "_")
        job["review_pdf"] = os.path.join(rv, stem + "_REVIEW.pdf")
        job["ref_pdf"] = os.path.join(rv, stem + "_REFERENCE.pdf")
        shutil.copyfile(out, job["review_pdf"])
        shutil.copyfile(ref, job["ref_pdf"])
        job["removed"] = [{"board": it["board"], "what": it.get("s") or it["why"], "why": it["why"], "b": it["b"]} for it in rem]
        job["kept_near_bottom"] = [{"board": r["board"], "text": r["s"][:80], "why": r["why"]} for r in det["review"] if r["board"] in boards]
        job["pages"], job["sizes_mm"] = rep["pages"], rep["sizes_mm"]
    except HttpError as e:
        job["state"], job["problems"] = "failed", job["problems"] + [e.message]
        _save_job(job)
        raise
    finally:
        shutil.rmtree(base, ignore_errors=True)
    if job["problems"]:
        job["state"] = "review"
        job["steps"]["manual_review"] = True
        _save_job(job)
        _pending(pr, src, boards, [{"board": 0, "why": p} for p in job["problems"]])
        return {"job": job, "linked": False}
    job["steps"]["approved"] = "automatic"
    return {"job": link_job(job, recommend), "linked": True}


def link_job(job, recommend=False, approved_by=None):
    """Links a job's PDF as a new project version (the PDF becomes <ID>_<Name>_V<nn>_Clean.pdf)."""
    from .portfolio import _add_file, _version_create
    pr = need(db.one("SELECT * FROM pf_projects WHERE atlas_id=? AND deleted_at IS NULL", (job["atlas_id"],)), "Project")
    if not os.path.isfile(job["review_pdf"]):
        raise HttpError(404, "The PDF of this job is gone; generate it again")
    if sha256(job["source"]) != job["sha256"]:
        raise HttpError(409, "The Illustrator file changed since this PDF was made; generate it again")
    no = next_version_no(pr["atlas_id"])
    folder = _store("generated", pr["atlas_id"])
    target = os.path.join(folder, f"{pr['atlas_id']}_{_short(pr['name'])}_V{no:02d}_Clean.pdf")
    if os.path.exists(target):
        raise HttpError(409, f"{os.path.basename(target)} exists already")
    shutil.copyfile(job["review_pdf"], target + ".part")
    os.replace(target + ".part", target)
    src_fid = _ensure_source_file(pr["id"], job["source"])
    fid = _add_file(pr["id"], target, "linked", f"Clean PDF from Illustrator: {os.path.basename(job['source'])} (artboards {_ranges(job['boards'])})"[:200])
    vname = f"V{no:02d} Clean: {job['label']}"[:120]
    vid = _version_create(pr["id"], {"name": vname, "file_id": fid,
                                     "notes": (job.get("note") + "\n" if job.get("note") else "") + f"From {job['source']}, artboards {_ranges(job['boards'])}." +
                                              (f"\nApproved by the user despite: {'; '.join(job['problems'])}" if approved_by else "")})
    status = ("approved by the user" if approved_by else "cleaned" if job.get("removed") else "no old footer found")
    rec = {"atlas_id": pr["atlas_id"], "project_id": pr["id"], "version_no": no, "version_id": vid, "version_name": vname, "job": job["key"],
           "clean": {"status": status, "removed": job.get("removed", []), "kept_near_bottom": job.get("kept_near_bottom", [])},
           "parts": [{"file_id": src_fid, "path": job["source"], "filename": os.path.basename(job["source"]), "sha256": job["sha256"],
                      "size": job["size"], "mtime": job["mtime"], "modified": job["modified"], "artboards": job["boards"]}],
           "recovered": job.get("recovered", []), "fonts": job.get("fonts", []), "check": job.get("check", {}),
           "fonts_missing": [], "generated_at": job["at"], "pages": job.get("pages"), "sizes_mm": job.get("sizes_mm"),
           "pdf_sha256": sha256(target), "approved_by": approved_by}
    gen = db.get_setting("pf_generated", {}) or {}
    gen[str(fid)] = rec
    db.set_setting("pf_generated", gen)
    if job.get("recovered"):
        log = db.get_setting("pf_recovery", []) or []
        log += [dict(x, atlas_id=pr["atlas_id"], project=pr["name"], source=job["source"], version=vname, status="relinked in the working copy")
                for x in job["recovered"]]
        db.set_setting("pf_recovery", log)
    pend = [x for x in (db.get_setting("pf_recovery_pending", []) or []) if not (x.get("source") == job["source"] and x.get("boards") == job["boards"])]
    db.set_setting("pf_recovery_pending", pend)
    # a clean PDF is recommended only after the visual audit verified it against the portfolio (pfaudit)
    job.update(state="linked", file_id=fid, version_id=vid, version_name=vname, linked_at=db.now(), approved_by=approved_by)
    job["steps"]["approved"] = approved_by or "automatic"
    job["steps"]["linked"] = True
    _save_job(job)
    return job


def _pending(pr, src, boards, items):
    pend = db.get_setting("pf_recovery_pending", []) or []
    pend = [x for x in pend if not (x.get("source") == src and x.get("boards") == boards)]
    pend.append({"atlas_id": pr["atlas_id"], "source": src, "boards": boards, "items": items, "at": db.now()})
    db.set_setting("pf_recovery_pending", pend)


def set_recommended(atlas_id, version_id):
    rec = db.get_setting("pf_recommended", {}) or {}
    rec[atlas_id] = version_id
    db.set_setting("pf_recommended", rec)
    p = db.one("SELECT id, thumb_version_id FROM pf_projects WHERE atlas_id=?", (atlas_id,))
    if p and not p["thumb_version_id"]:          # the thumbnail follows the recommendation unless the user chose one
        db.update("pf_projects", p["id"], {"thumb_version_id": version_id})


GENERIC = re.compile(r"^(\d+([-_ ]\d+)?|page ?\d+|p_?\d+|picture ?\d+|image ?\d+|img[_ ]?\d+|dsc[_ ]?\d+|untitled.*|layer ?\d+|"
                     r"cover|sheet ?\d*|\d+ \(\d+\)|copy.*)$", re.I)


def _walk_find(top, name, stem):
    out = []
    for root, dirs, files in os.walk(top):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            if f.lower() == name.lower():
                out.append(os.path.join(root, f))
    return out


def project_folders(src, atlas_id=None):
    """Folders that belong to the project of `src`: its own project folder (the first level under its master
    folder) and every folder linked to the same Atlas project."""
    root = _root_of(src).rstrip("/")
    rel = os.path.relpath(src, root).split(os.sep)
    own = os.path.join(root, rel[0]) if len(rel) > 1 else os.path.dirname(src)
    out = [os.path.dirname(src), own]
    if atlas_id:
        v = ((db.get_setting("pf_folders", {}) or {}).get("projects") or {}).get(atlas_id) or {}
        out += [v["folder"]] + list(v.get("also") or []) if v.get("folder") else []
        # folders of the project's own linked Illustrator files (projects linked through a file, not a folder)
        out += [os.path.dirname(r["path"]) for r in db.q(
            "SELECT f.path FROM pf_files f JOIN pf_projects p ON p.id=f.project_id WHERE p.atlas_id=? AND f.ext='ai' AND f.deleted_at IS NULL", (atlas_id,))]
    return [f for f in dict.fromkeys(out) if os.path.isdir(f)]


def find_candidates(name, src, atlas_id=None):
    """Files named like a missing link. The project's own folders first; elsewhere in the authorised master
    folders only when the name is distinctive (not "1.jpg", "page 2.jpg", "Picture1.png") and found once."""
    stem = os.path.splitext(name)[0]
    for top in project_folders(src, atlas_id):
        hit = _walk_find(top, name, stem)
        if hit:
            return hit, "the project's own folder"
    if GENERIC.match(stem.strip()):
        return [], "generic name; not searched outside the project"
    hits = []
    for top in roots():
        hits += _walk_find(top, name, stem)
    hits = list(dict.fromkeys(hits))
    if len({sha256(h) for h in hits}) == 1:
        return hits[:1], "a distinctive name found once outside the project folder"
    return [], f"{len(hits)} different files with this name outside the project folder" if hits else "not found"



# ------------------------------------------------------------------ missing linked images

def _native_aspect(path):
    """Width / height of a linked file as Illustrator places it (PDF crop box, image pixels and resolution)."""
    import subprocess
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext in (".pdf", ".ai"):
            from pypdf import PdfReader
            pg = PdfReader(path).pages[0]
            box = pg.cropbox
            w, h = float(box.width), float(box.height)
            if (pg.get("/Rotate") or 0) % 180:
                w, h = h, w
            return w / h
        out = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", "-g", "dpiWidth", "-g", "dpiHeight", path],
                             capture_output=True, text=True, timeout=120).stdout
        v = dict(re.findall(r"(pixelWidth|pixelHeight|dpiWidth|dpiHeight): ([0-9.]+)", out))
        return (float(v["pixelWidth"]) / float(v.get("dpiWidth") or 72)) / (float(v["pixelHeight"]) / float(v.get("dpiHeight") or 72))
    except Exception:
        return None


def _unresolved_names(ins):
    found = {os.path.basename(p["path"]).lower() for p in ins["placed"] if not p["missing"] and p["path"]}
    out = {}
    for lp in ins["linked_paths"]:
        name = re.split(r"[\\/]", lp)[-1]
        if name and name.lower() not in found:
            out.setdefault(name, lp)
    return out


def _export_one(src, board, relink, base, tag):
    work = os.path.join(base, os.path.basename(src))
    spec, res, out = (os.path.join(base, f"{tag}.{x}") for x in ("json", "result.json", "pdf"))
    with open(spec, "w", encoding="utf-8") as fh:
        json.dump({"remove": [], "relink": relink, "pdf": out, "artboards": str(board)}, fh, ensure_ascii=False)
    _run("clean", work, spec, res)
    with open(res, encoding="utf-8") as fh:
        r = json.load(fh)
    return out if r.get("exported") else None, r


def recover(src, ins, boards, atlas_id=None):
    """Files for missing linked images (see find_candidates). Returns ({name: path}, log entries). Which frame each
    file fills is decided by Illustrator from the name it stored; build() verifies every affected artboard."""
    extra, log = {}, []
    manual = (db.get_setting("pf_manual_assets", {}) or {}).get(src, {})
    for name, old in _unresolved_names(ins).items():
        if manual.get(name) and os.path.isfile(manual[name]):
            extra[name] = manual[name]
            log.append({"name": name, "old": old, "path": manual[name], "method": "chosen by the user"})
            continue
        found, how = find_candidates(name, src, atlas_id)
        if found:
            extra[name] = found[0]
            log.append({"name": name, "old": old, "path": found[0], "method": "same file name in " + how})
        else:
            log.append({"name": name, "old": old, "path": None, "method": how, "unresolved": True})
    return extra, [e for e in log if not e.get("unresolved")]

# ------------------------------------------------------------------ routes

@route("POST", "/api/pf/prepare/inspect")
def inspect_post(req):
    src = req.body.get("path") or ""
    if not os.path.isfile(src):
        raise HttpError(400, f"No file at {src}")
    ins = inspect(src)
    det = detect(ins)
    return {"artboards": ins["artboards"], "layers": ins["layers"], "fonts": ins["fonts"],
            "missing_links": missing_links(ins), "linked_paths": ins["linked_paths"], "placed": len(ins["placed"]),
            "footer": det, "texts": len(ins["texts"])}


@route("POST", r"/api/pf/projects/(?P<id>\d+)/clean-pdf")
def clean_post(req):
    b = req.body
    return build(int(req.params["id"]), b.get("path") or "", b.get("artboards") or [], b.get("label") or "clean presentation",
                 bool(b.get("recommend")), b.get("remove"), b.get("relink"), b.get("note") or "", bool(b.get("force")))


@route("GET", "/api/pf/prepare/jobs")
def jobs_get(req):
    rows = sorted(jobs().values(), key=lambda j: (j["atlas_id"], j["source"], j["boards"]))
    names = {p["atlas_id"]: p["name"] for p in db.q("SELECT atlas_id, name FROM pf_projects")}
    for r in rows:
        r["project"] = names.get(r["atlas_id"])
        r["filename"] = os.path.basename(r["source"])
        r["outdated"] = os.path.isfile(r["source"]) and os.stat(r["source"]).st_mtime != r.get("mtime")
    return {"items": rows, "rules": RULES, "steps": STEPS}


def _job(req):
    import urllib.parse
    k = urllib.parse.unquote(req.params["key"])
    return need(jobs().get(k), "Job")


@route("POST", r"/api/pf/prepare/jobs/(?P<key>[^/]+)/approve")
def job_approve(req):
    j = _job(req)
    if j["state"] != "review":
        raise HttpError(400, "Only a PDF waiting for review can be approved")
    return link_job(j, bool(req.body.get("recommend")), approved_by="the user")


@route("POST", r"/api/pf/prepare/jobs/(?P<key>[^/]+)/reject")
def job_reject(req):
    j = _job(req)
    if j["state"] == "linked":
        raise HttpError(400, "This PDF is linked; move its version to the trash on the project page instead")
    j["state"] = "rejected"
    j["rejected_at"] = db.now()
    _save_job(j)
    return j


@route("POST", r"/api/pf/prepare/jobs/(?P<key>[^/]+)/regenerate")
def job_regenerate(req):
    j = _job(req)
    src = req.body.get("source") or j["source"]
    boards = req.body.get("artboards") or j["boards"]
    return build(j["project_id"], src, boards, req.body.get("label") or j["label"], j.get("recommend"), note=j.get("note") or "", force=True)


@route("POST", "/api/pf/prepare/assets")
def asset_set(req):
    """The user points to the file for a missing linked image: {source, name, path}. Used first by the next run."""
    src, name, path = req.body.get("source"), req.body.get("name"), req.body.get("path")
    if not (src and name and path and os.path.isfile(path)):
        raise HttpError(400, "source, name and an existing path are needed")
    m = db.get_setting("pf_manual_assets", {}) or {}
    m.setdefault(src, {})[name] = path
    db.set_setting("pf_manual_assets", m)
    return {"ok": True, "assets": m[src]}


@route("GET", r"/api/pf/prepare/jobs/(?P<key>[^/]+)/page")
def job_page(req):
    """A page of a job as PNG: side=saved (the copy saved in the .ai), new (the clean PDF), diff (new with the pixels
    that differ from the saved copy in red). dpi up to 200 for zooming."""
    from . import pftool
    j = _job(req)
    k = int(req.query.get("k", "0"))
    side = req.query.get("side", "new")
    dpi = max(20, min(200, int(float(req.query.get("dpi", "60")))))
    b = j["boards"][k]
    pdf = j["review_pdf"] if j["state"] != "linked" or not j.get("file_id") else (
        (db.one("SELECT path FROM pf_files WHERE id=?", (j["file_id"],)) or {}).get("path") or j["review_pdf"])
    out = os.path.join(_store("cache", "prep-pages"), f"{hashlib.sha1((j['key'] + side + str(k) + str(dpi)).encode()).hexdigest()}.png")
    if not os.path.exists(out):
        if side == "saved":
            pftool.call("render", {"pdf": j["source"], "page": b - 1, "dpi": dpi, "out": out}, timeout=1800)
        elif side == "diff":
            pftool.call("diffimg", {"a": j["source"], "page_a": b - 1, "b": pdf, "page_b": k, "dpi": dpi, "tolerance": 40, "out": out}, timeout=1800)
        else:
            pftool.call("render", {"pdf": pdf, "page": k, "dpi": dpi, "out": out}, timeout=1800)
    with open(out, "rb") as fh:
        return Response(fh.read(), ctype="image/png", headers={"Cache-Control": "no-store"})


@route("GET", r"/api/pf/prepare/alternatives/(?P<aid>P\d+)")
def alternatives(req):
    """Illustrator files of a project (linked files and files in its folders), with their artboards when inspected."""
    pr = need(db.one("SELECT id FROM pf_projects WHERE atlas_id=?", (req.params["aid"],)), "Project")
    paths = [r["path"] for r in db.q("SELECT path FROM pf_files WHERE project_id=? AND ext='ai' AND deleted_at IS NULL", (pr["id"],))]
    for j in jobs().values():
        if j["atlas_id"] == req.params["aid"]:
            paths.append(j["source"])
    out = []
    for p in dict.fromkeys(paths):
        if not os.path.isfile(p):
            continue
        st = os.stat(p)
        out.append({"path": p, "filename": os.path.basename(p), "folder": os.path.basename(os.path.dirname(p)),
                    "modified": datetime.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")})
    return {"items": out}


@route("POST", "/api/pf/prepare/roots")
def roots_post(req):
    """Adds an authorised master folder for source preparation (searched for missing links)."""
    folder = (req.body.get("folder") or "").strip()
    if not os.path.isdir(folder):
        raise HttpError(400, f"No folder at {folder}")
    st = db.get_setting("pf_folders", {}) or {}
    st.setdefault("prep_roots", [])
    if folder not in st["prep_roots"]:
        st["prep_roots"].append(folder)
    db.set_setting("pf_folders", st)
    return {"roots": roots()}


@route("POST", r"/api/pf/versions/(?P<id>\d+)/recommend")
def recommend_post(req):
    v = need(db.one("SELECT v.id, p.atlas_id FROM pf_versions v JOIN pf_projects p ON p.id=v.project_id WHERE v.id=? AND v.deleted_at IS NULL",
                    (int(req.params["id"]),)), "Version")
    set_recommended(v["atlas_id"], v["id"])
    return {"ok": True}


@route("GET", "/api/pf/prepare/log")
def log_get(req):
    """The processing log: every clean PDF with its source, checks and footer status."""
    gen = db.get_setting("pf_generated", {}) or {}
    rec = db.get_setting("pf_recommended", {}) or {}
    rows = []
    for fid, g in gen.items():
        if "clean" not in g:
            continue
        rows.append(dict(g, file_id=int(fid), recommended=rec.get(g.get("atlas_id")) == g.get("version_id")))
    rows.sort(key=lambda r: (r.get("atlas_id") or "", r.get("version_no") or 0))
    return {"items": rows, "recovery": db.get_setting("pf_recovery", []) or [],
            "pending": db.get_setting("pf_recovery_pending", []) or []}


def write_log():
    """Writes the consolidated processing log (all master folders) as Markdown beside the generated PDFs."""
    data = log_get(None)
    rec = db.get_setting("pf_recommended", {}) or {}
    lines = ["# Portfolio Studio: individual project source preparation", "",
             f"Written {db.now()}. Master folders: " + "; ".join(roots()), "",
             "| Project | Version | Source (Illustrator) | Source changed | Artboards | Pages | Footer | Checks | Recommended |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in data["items"]:
        part = r["parts"][0]
        lines.append("| {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            r["atlas_id"], r["version_name"], part["path"].split("/Final/")[-1].split("/OneDrive-Personal/")[-1], (part.get("modified") or "")[:10],
            ",".join(map(str, part["artboards"])), r.get("pages"), r["clean"]["status"] + f" ({len(r['clean']['removed'])} removed)",
            "; ".join(r["check"].get("warnings") or []) or "ok", "yes" if r["recommended"] else ""))
    lines += ["", "## Recovered linked images (relinked in working copies only)", "", "| Project | Source | Missing file | Old path | Recovered from | Method | Verified |", "|---|---|---|---|---|---|---|"]
    for x in data["recovery"]:
        lines.append(f"| {x['atlas_id']} | {os.path.basename(x['source'])} | {x['name']} | {x['old']} | {x['path'].split('/OneDrive-Personal/')[-1]} | {x['method']} | {x.get('verified', '')} |")
    lines += ["", "## Pending (not recovered)", ""]
    for x in data["pending"]:
        for it in x["items"]:
            lines.append(f"- {x['atlas_id']} {os.path.basename(x['source'])} (artboards {', '.join(map(str, x['boards']))}), artboard {it['board']}: {it['why']}")
    path = os.path.join(_store("generated"), "PROCESSING-LOG.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


@route("POST", "/api/pf/prepare/log/write")
def log_write(req):
    return {"path": write_log()}


@route("GET", "/api/pf/prepare/review")
def review_get(req):
    """Review pictures and held-back PDFs (generated/<ID>/review/), newest first."""
    base = _store("generated")
    out = []
    for aid in sorted(os.listdir(base)):
        rv = os.path.join(base, aid, "review")
        if os.path.isdir(rv):
            for f in sorted(os.listdir(rv)):
                p = os.path.join(rv, f)
                out.append({"atlas_id": aid, "name": f, "kind": "picture" if f.endswith(".png") else "pdf",
                            "at": datetime.datetime.fromtimestamp(os.stat(p).st_mtime).isoformat(timespec="seconds")})
    return {"items": out}


@route("GET", r"/api/pf/prepare/review/(?P<aid>P\d+)/(?P<name>[^/]+)")
def review_file(req):
    import urllib.parse
    name = urllib.parse.unquote(req.params["name"])
    p = os.path.join(_store("generated"), req.params["aid"], "review", name)
    if "/" in name or not os.path.isfile(p):
        raise HttpError(404, "No such review file")
    with open(p, "rb") as fh:
        return Response(fh.read(), ctype="image/png" if name.endswith(".png") else "application/pdf")
