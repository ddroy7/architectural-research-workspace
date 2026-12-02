"""Portfolio Studio: visual audit of project PDFs against the user's existing portfolio pages.

Source hierarchy: the existing portfolio PDFs are the visual reference; the original project
folders (Illustrator files) are the production sources; clean PDFs must look like the portfolio pages, without the old
footer and page number.

1. Catalogue: a small grey fingerprint of every page of every portfolio PDF, every artboard of every Illustrator file
   (the copy saved inside the .ai) and every clean PDF; cached by file size and date.
2. Each portfolio page is given to a project by the Illustrator artboard it matches, else by its old footer text.
3. A project's portfolio pages are grouped into presentation versions (runs of consecutive pages in one portfolio);
   the same run seen in several portfolios is one version, listed with every portfolio and year it appears in.
4. Each version's pages are matched to artboards (fingerprints), then every clean PDF page is compared precisely with
   its portfolio page (footer strip excluded) and classified.
Nothing here writes to an original file.
"""
import datetime
import hashlib
import json
import os
import re

from . import db
from .web import HttpError, route

MM = 72 / 25.4
TW, TH = 64, 45
FOOT_ROWS = 3            # bottom rows of a fingerprint ignored (old footer, about 20 mm on A3)
SAME = 14.0              # mean grey difference below which two fingerprints show the same page
NEAR = 26.0              # below this: the same layout with visible differences

STATUS = {"verified": "Visually verified", "pending": "Visual verification pending", "mismatch": "Source mismatch",
          "render": "Export or rendering issue", "missing_assets": "Missing assets", "no_source": "Matching source not found",
          "review": "Manual review required", "generated": "PDF generated", "source": "Source found",
          "no_reference": "Not in any portfolio (checked against Illustrator only)"}


def _store(*sub):
    from .portfolio import store
    return store(*sub)


def _cache_file(path):
    st = os.stat(path)
    key = hashlib.sha1(f"{path}|{st.st_size}|{st.st_mtime}".encode()).hexdigest()
    return os.path.join(_store("cache", "audit"), key + ".json")


def fingerprints(path):
    """[{page, w_mm, h_mm, v, bottom}] for every page of a PDF (or the saved copy of an .ai), cached."""
    from . import pftool
    cf = _cache_file(path)
    if os.path.exists(cf):
        with open(cf, encoding="utf-8") as fh:
            return json.load(fh)
    try:
        pages = pftool.call("thumbs", {"pdf": path, "w": TW, "h": TH}, timeout=3600)["pages"]
    except Exception:
        pages = []
    try:
        corners = pftool.call("corners", {"pdf": path, "strip_mm": 14}, timeout=3600)["pages"]
    except Exception:
        corners = []
    for p in pages:
        c = corners[p["page"]] if p["page"] < len(corners) else {}
        p["bottom"] = " ".join((c.get("bottom") or "").split())[:200]
    with open(cf, "w", encoding="utf-8") as fh:
        json.dump(pages, fh)
    return pages


def _stats(f):
    n = TW * (TH - FOOT_ROWS)
    if "_m" not in f:
        x = f["v"][:n]
        m = sum(x) / n
        f["_m"], f["_s"] = m, (sum((v - m) ** 2 for v in x) / n) ** 0.5
    return f["_m"], f["_s"]


def similarity(a, b):
    """Correlation of two fingerprints (the old footer rows left out): about 0.92 to 0.98 for the same page even with
    a colour shift, near 0 for unrelated pages. None for blank pages or different proportions."""
    if abs(a["w_mm"] / a["h_mm"] - b["w_mm"] / b["h_mm"]) > 0.03:
        return None
    (ma, sa), (mb, sb) = _stats(a), _stats(b)
    if sa < 6 or sb < 6:
        return None
    n = TW * (TH - FOOT_ROWS)
    va, vb = a["v"], b["v"]
    return sum((va[i] - ma) * (vb[i] - mb) for i in range(n)) / (n * sa * sb)


CANDIDATE = 0.85


# ------------------------------------------------------------------ sources

def portfolio_pdfs():
    """The user's existing portfolio PDFs (the visual references): every PDF named like a portfolio in the folders
    above the authorised master folders, with eight pages or more, newest first."""
    from .pfclean import roots
    tops = set()
    for r in roots():
        parts = r.split("/OneDrive-Personal/")
        if len(parts) == 2:
            tops.add(parts[0] + "/OneDrive-Personal/" + parts[1].split("/")[0])
    out = []
    for t in sorted(tops):
        for root, dirs, files in os.walk(t):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in ("links", "fonts") and "revit" not in d.lower()
                       and "backup" not in d.lower() and "project list" not in d.lower()]
            for f in files:
                if f.lower().endswith(".pdf") and "portfolio" in (root + "/" + f).lower() and not f.startswith(".") and "_clean" not in f.lower():
                    p = os.path.join(root, f)
                    st = os.stat(p)
                    if st.st_size > 2_000_000:
                        out.append({"path": p, "name": f, "folder": os.path.basename(root), "size": st.st_size,
                                    "date": datetime.date.fromtimestamp(st.st_mtime).isoformat()})
    return sorted(out, key=lambda x: x["date"], reverse=True)


def illustrator_files():
    from .pfclean import roots
    out = []
    for r in roots():
        for root, dirs, files in os.walk(r):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in ("links", "fonts")]
            for f in files:
                if f.lower().endswith(".ai") and not f.startswith("."):
                    out.append(os.path.join(root, f))
    return sorted(set(out))


def _project_of_ai(path):
    """Atlas ID of an Illustrator file: through the clean-PDF jobs and linked files, else None."""
    from .pfclean import jobs
    for j in jobs().values():
        if j["source"] == path:
            return j["atlas_id"]
    r = db.one("SELECT p.atlas_id FROM pf_files f JOIN pf_projects p ON p.id=f.project_id WHERE f.path=? AND f.deleted_at IS NULL", (path,))
    return r["atlas_id"] if r else None


def _aliases():
    """Words that name each project in old footers: its Atlas name and the footer lines removed from its files."""
    from .pfclean import jobs
    al = {}
    for p in db.q("SELECT atlas_id, name FROM pf_projects WHERE deleted_at IS NULL"):
        al.setdefault(p["atlas_id"], set()).add(_key(p["name"].split(" – ")[0].split(":")[0]))
    for j in jobs().values():
        for it in j.get("removed") or []:
            if it.get("why") in ("category and project", "repeated footer line"):
                k = _key(re.sub(r"^(competition( entries)?|academic( studio [ivx]+)?|professional|studio [ivx]+|design (challenge|charrette))\s*", "", it["what"], flags=re.I))
                if len(k) > 4:
                    al[j["atlas_id"]].add(k)
    return al


def _key(s):
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower().replace("’", "'"))


# ------------------------------------------------------------------ the audit

def catalogue(progress=None):
    """Fingerprints of all references and artboards (slow the first time, then cached)."""
    refs = portfolio_pdfs()
    for i, r in enumerate(refs):
        if progress:
            progress(f"portfolio {i + 1}/{len(refs)}: {r['name']}")
        r["pages"] = fingerprints(r["path"])
    ais = []
    for i, p in enumerate(illustrator_files()):
        if progress:
            progress(f"Illustrator {i + 1}: {os.path.basename(p)}")
        ais.append({"path": p, "atlas_id": _project_of_ai(p), "pages": fingerprints(p)})
    return refs, ais


def _match_artboards(refs, ais, progress=None):
    """For every artboard of a project's Illustrator files: its portfolio pages (similar fingerprint, then a precise
    comparison of the saved artboard with the page). Returns {(portfolio path, page): (ai, artboard, layout %)}."""
    owner = {}
    for a in ais:
        if not a["atlas_id"]:
            continue
        for ap in a["pages"]:
            cands = []
            for r in refs:
                for pg in r["pages"]:
                    c = similarity(ap, pg)
                    if c is not None and c >= CANDIDATE:
                        cands.append((c, r, pg))
            cands.sort(key=lambda x: -x[0])
            checked = 0
            for c, r, pg in cands:
                key = (r["path"], pg["page"])
                if key in owner and owner[key][3] >= c:
                    continue
                if c >= 0.95:            # the same page; the clean PDF is compared precisely later anyway
                    owner[key] = (a["path"], ap["page"] + 1, None, c, a["atlas_id"])
                    continue
                if checked >= 15:
                    continue
                checked += 1
                cmp = compare_page(r["path"], pg["page"], a["path"], ap["page"])
                if "error" in cmp or cmp["layout"] > 6:
                    continue
                owner[key] = (a["path"], ap["page"] + 1, cmp["layout"], c, a["atlas_id"])
        if progress:
            progress(f"matched {os.path.basename(a['path'])}")
    return owner


def _versions(refs, owner):
    """Presentation versions: in each portfolio, runs of consecutive pages that come from one Illustrator file;
    the same file and artboards seen in several portfolios is one version."""
    vers = {}
    for r in refs:
        run = []
        for pg in r["pages"] + [{"page": -2}]:
            o = owner.get((r["path"], pg["page"]))
            if run and o and o[0] == run[-1][1][0] and pg["page"] == run[-1][0] + 1 and o[1] not in [x[1][1] for x in run]:
                run.append((pg["page"], o))
                continue
            if run:
                ai, aid = run[0][1][0], run[0][1][4]
                boards = tuple(x[1][1] for x in run)
                v = vers.setdefault((aid, ai, boards), {"atlas_id": aid, "ai": ai, "boards": list(boards), "seen_in": []})
                v["seen_in"].append({"portfolio": r["name"], "folder": r["folder"], "date": r["date"], "path": r["path"],
                                     "pages": [x[0] + 1 for x in run], "layout": [x[1][2] for x in run]})
            run = [(pg["page"], o)] if o else []
    # a run contained in a longer run of the same file (a portfolio that showed fewer pages) stays its own version
    out = {}
    for v in vers.values():
        v["seen_in"].sort(key=lambda s: s["date"], reverse=True)
        out.setdefault(v["atlas_id"], []).append(v)
    for L in out.values():
        L.sort(key=lambda v: v["seen_in"][0]["date"], reverse=True)
        for i, v in enumerate(L):
            v["index"] = i + 1
            v["pages_n"] = len(v["boards"])
    return out


def _unmatched(refs, owner):
    """Portfolio pages that name a project in their old footer but match none of its artboards."""
    al = _aliases()
    out = {}
    for r in refs:
        for pg in r["pages"]:
            if (r["path"], pg["page"]) in owner:
                continue
            words = set(re.findall(r"[a-z0-9']{4,}", (pg.get("bottom") or "").lower().replace("’", "'")))
            hits = [aid for aid, ks in al.items() if any(k and len(k) >= 6 and k in "".join(sorted(words)) and k in _key(pg.get("bottom")) for k in ks)]
            if len(hits) == 1:
                out.setdefault(hits[0], []).append({"portfolio": r["name"], "date": r["date"], "path": r["path"], "page": pg["page"] + 1,
                                                    "footer": (pg.get("bottom") or "")[:80]})
    return out


def _clean_pdfs():
    gen = db.get_setting("pf_generated", {}) or {}
    rec = db.get_setting("pf_recommended", {}) or {}
    out = []
    for fid, g in gen.items():
        if "clean" not in g:
            continue
        f = db.one("SELECT path FROM pf_files WHERE id=? AND deleted_at IS NULL", (int(fid),))
        if not f or not os.path.isfile(f["path"]):
            continue
        out.append({"file_id": int(fid), "path": f["path"], "atlas_id": g["atlas_id"], "version_id": g["version_id"],
                    "version_name": g["version_name"], "source": g["parts"][0]["path"], "artboards": g["parts"][0]["artboards"],
                    "recommended": rec.get(g["atlas_id"]) == g["version_id"], "job": g.get("job")})
    return out


def compare_page(ref_pdf, ref_page, pdf, page):
    """Precise comparison of a clean PDF page with its portfolio page, the old footer strip left out.
    Returns {layout, colour} as shares of the page: layout = clearly different pixels (missing or moved content),
    colour = pixels that differ only slightly (brightness, colour, gradients, transparency)."""
    from . import pftool
    mask = [[0, 297 - 16, 420, 16]]
    try:
        return _compare_page(ref_pdf, ref_page, pdf, page, mask)
    except Exception as e:          # different page sizes, unreadable page
        return {"error": str(e)[:200]}


def _compare_page(ref_pdf, ref_page, pdf, page, mask):
    from . import pftool
    strong = pftool.call("diff", {"a": ref_pdf, "page_a": ref_page, "b": pdf, "page_b": page, "dpi": 30, "tolerance": 70, "masks": mask}, timeout=1800)
    if "error" in strong:
        return {"error": strong["error"]}
    weak = pftool.call("diff", {"a": ref_pdf, "page_a": ref_page, "b": pdf, "page_b": page, "dpi": 30, "tolerance": 18, "masks": mask}, timeout=1800)
    n = max(1, strong["pixels"] - strong["mask_pixels"])
    return {"layout": round(strong["differ_outside"] / n * 100, 2), "colour": round(weak["differ_outside"] / n * 100, 2)}


def run_audit(progress=None):
    """Finds every presentation version in the portfolios and its Illustrator source (no exporting)."""
    refs, ais = catalogue(progress)
    owner = _match_artboards(refs, ais, progress)
    versions = _versions(refs, owner)
    unmatched = _unmatched(refs, owner)
    cleans = _clean_pdfs()
    old = db.get_setting("pf_audit", None) or {"projects": {}}
    names = {p["atlas_id"]: p["name"] for p in db.q("SELECT atlas_id, name FROM pf_projects WHERE deleted_at IS NULL")}
    result = {"at": db.now(), "portfolios": [{k: r[k] for k in ("path", "name", "folder", "date")} | {"pages": len(r["pages"])} for r in refs],
              "projects": {}}
    for aid in sorted(set(versions) | set(unmatched) | {c["atlas_id"] for c in cleans}, key=lambda a: int(a[1:])):
        prev = {(v.get("ai"), tuple(v.get("boards") or [])): v for v in (old["projects"].get(aid) or {}).get("versions", [])}
        vs = versions.get(aid, [])
        for v in vs:      # keep what an earlier processing found for the same version
            p = prev.get((v["ai"], tuple(v["boards"])))
            if p:
                for k in ("status", "note", "job", "compare", "reference", "version_id"):
                    if k in p:
                        v[k] = p[k]
            v.setdefault("status", "pending")
        result["projects"][aid] = {"name": names.get(aid, aid), "versions": vs, "unmatched_pages": unmatched.get(aid, []),
                                   "clean": [{k: c[k] for k in ("file_id", "version_id", "version_name", "source", "artboards", "recommended")}
                                             for c in cleans if c["atlas_id"] == aid]}
        result["projects"][aid]["status"] = _project_status(result["projects"][aid])
    db.set_setting("pf_audit", result)
    return result


def _project_status(p):
    st = [v.get("status", "pending") for v in p["versions"]]
    if "verified" in st:
        return "verified"
    for s in ("render", "mismatch", "missing_assets", "review", "no_reference", "pending"):
        if s in st:
            return s
    return "no_source" if p.get("unmatched_pages") or not p["clean"] else "review"


LAYOUT_OK, COLOUR_OK = 1.0, 12.0     # % of the page; historical portfolios differ from each other by 20 % or more


def _pdf_of_job(j):
    if j["state"] == "linked" and j.get("file_id"):
        f = db.one("SELECT path FROM pf_files WHERE id=?", (j["file_id"],))
        if f and os.path.isfile(f["path"]):
            return f["path"]
    return j.get("review_pdf")


def _compare_version(v, pdf):
    """Every page of a clean PDF against the same page in each portfolio that shows this version; the closest
    portfolio counts. Returns (rows, reference)."""
    best = None
    for seen in v["seen_in"]:
        rows = []
        for k, rp in enumerate(seen["pages"]):
            rows.append(dict(compare_page(seen["path"], rp - 1, pdf, k), page=k + 1, ref_page=rp))
        score = sum(r.get("layout", 99) * 3 + r.get("colour", 99) for r in rows)
        if best is None or score < best[0]:
            best = (score, rows, seen)
    return best[1], best[2]


def _layout_groups(aid, ai, seen_boards):
    """Artboard groups of one Illustrator file: the groups already used for clean PDFs, plus the seen artboards that
    none of them covers (consecutive numbers kept together)."""
    from .pfclean import jobs
    groups = []
    for j in jobs().values():
        if j["atlas_id"] == aid and j["source"] == ai and j["state"] != "rejected" and j["boards"] not in groups:
            groups.append(j["boards"])
    covered = {b for g in groups for b in g}
    rest = sorted(b for b in seen_boards if b not in covered)
    run = []
    for b in rest + [None]:
        if run and (b is None or b != run[-1] + 1):
            groups.append(run)
            run = []
        if b is not None:
            run.append(b)
    # a group the portfolios never showed and that is covered by a larger group of the same file adds nothing
    groups = [g for g in groups if not any(set(g) < set(h) for h in groups)]
    return groups


def process(only=None, progress=None):
    """Acts on the audit: every layout of every Illustrator file seen in the portfolios is
    exported (Press Quality), each page is compared with the closest portfolio page of that artboard, verified PDFs
    are linked, one verified version per project is recommended and older exports it replaces go to the trash."""
    from . import pfclean
    a = db.get_setting("pf_audit", None)
    if not a:
        raise HttpError(400, "Run the audit first")
    pid = {r["atlas_id"]: r["id"] for r in db.q("SELECT id, atlas_id FROM pf_projects WHERE deleted_at IS NULL")}
    for aid, P in a["projects"].items():
        if only and aid not in only:
            continue
        refs = {}          # (ai, artboard) -> [{portfolio, date, path, page}]
        for v in P["versions"]:
            for s_ in v["seen_in"]:
                for k, b in enumerate(v["boards"]):
                    refs.setdefault((v["ai"], b), []).append({"portfolio": s_["portfolio"], "date": s_["date"], "path": s_["path"], "page": s_["pages"][k]})
        files = sorted({v["ai"] for v in P["versions"]} | {c["source"] for c in P["clean"]})
        layouts = []
        for ai in files:
            seen = [b for (x, b) in refs if x == ai]
            for g in _layout_groups(aid, ai, seen):
                layouts.append({"ai": ai, "boards": g})
        out = []
        for n, L in enumerate(layouts):
            ai, boards = L["ai"], L["boards"]
            seen_in = sorted({(r["date"], r["portfolio"]) for b in boards for r in refs.get((ai, b), [])}, reverse=True)
            V = {"index": n + 1, "ai": ai, "source_file": ai, "boards": boards, "artboards": boards, "pages_n": len(boards),
                 "seen_in": [{"portfolio": p, "date": d} for d, p in seen_in], "status": "pending"}
            out.append(V)
            if progress:
                progress(f"{aid}: {os.path.basename(ai)} artboards {boards}")
            label = f"{len(boards)}-page layout from {os.path.basename(ai)}, artboards {pfclean._ranges(boards)}" + (
                f" (as in {seen_in[0][1]}, {seen_in[0][0][:7]})" if seen_in else "")
            try:
                r = pfclean.build(pid[aid], ai, boards, label)
            except HttpError as e:
                V["status"], V["note"] = ("missing_assets" if "missing" in e.message.lower() else "review"), e.message
                continue
            j = r["job"]
            V["job"] = j["key"]
            pdf = _pdf_of_job(j)
            if not pdf or not os.path.isfile(pdf):
                V["status"], V["note"] = "review", "no PDF to compare"
                continue
            rows = []
            for k, b in enumerate(boards):
                best = None
                for ref in refs.get((ai, b), []):
                    c = compare_page(ref["path"], ref["page"] - 1, pdf, k)
                    if "error" in c:
                        continue
                    if best is None or c["layout"] * 3 + c["colour"] < best["layout"] * 3 + best["colour"]:
                        best = dict(c, ref=ref)
                rows.append(dict(best or {}, page=k + 1, artboard=b))
            V["compare"] = rows
            withref = [x for x in rows if x.get("ref")]
            missing = [p for p in j.get("problems", []) if "not found" in p]
            if missing:
                V["status"] = "missing_assets"
            elif not withref:
                V["status"] = "no_reference"
            else:
                lay = max(x["layout"] for x in withref)
                col = max(x["colour"] for x in withref)
                V["status"] = ("verified" if lay <= LAYOUT_OK and col <= COLOUR_OK else "render" if lay <= LAYOUT_OK
                               else "mismatch" if lay > 4 else "review")
                V["note"] = (f"{len(withref)} of {len(rows)} pages appear in a portfolio; worst: layout {lay} %, colour {col} %"
                             + ("" if len(withref) == len(rows) else "; the other pages were checked against Illustrator's saved copy only"))
            if V["status"] == "verified" and j["state"] == "review":
                best_ref = withref[0]["ref"]
                j = pfclean.link_job(j, approved_by=f"visual audit: matches {best_ref['portfolio']} ({best_ref['date']})")
            V["version_id"] = j.get("version_id") if j["state"] == "linked" else None
        P["versions"] = out
        ok = [v for v in out if v.get("status") == "verified" and v.get("version_id")]
        rec = db.get_setting("pf_recommended", {}) or {}
        if ok:
            best = max(ok, key=lambda v: (v["seen_in"][0]["date"] if v["seen_in"] else "", v["pages_n"]))
            pfclean.set_recommended(aid, best["version_id"])
            P["recommended_version_id"] = best["version_id"]
        elif aid in rec and _is_clean_version(rec[aid]):
            rec.pop(aid)          # a clean PDF stays unrecommended until verified
            db.set_setting("pf_recommended", rec)
        _trash_superseded(aid, P)
        P["status"] = _project_status(P)
        a["projects"][aid] = P
        db.set_setting("pf_audit", a)        # saved after every project: a long run can be continued
    a["processed_at"] = db.now()
    db.set_setting("pf_audit", a)
    return a


def _is_clean_version(vid):
    gen = db.get_setting("pf_generated", {}) or {}
    return any(g.get("version_id") == vid and "clean" in g for g in gen.values())


def _trash_superseded(aid, P):
    """Older clean exports of the same file and artboards, replaced by a verified one, go to the trash (version and
    file record; the PDF file itself stays) unless a portfolio uses them."""
    gen = db.get_setting("pf_generated", {}) or {}
    verified = {(v["source_file"], tuple(v["artboards"])): v["version_id"] for v in P["versions"]
                if v.get("status") == "verified" and v.get("version_id")}
    moved = []
    for fid, g in gen.items():
        if g.get("atlas_id") != aid or "clean" not in g:
            continue
        key = (g["parts"][0]["path"], tuple(g["parts"][0]["artboards"]))
        keep = verified.get(key)
        if not keep or keep == g["version_id"]:
            continue
        v = db.one("SELECT id FROM pf_versions WHERE id=? AND deleted_at IS NULL", (g["version_id"],))
        if not v:
            continue
        used = db.val("SELECT COUNT(*) FROM pf_items i JOIN pf_portfolios p ON p.id=i.portfolio_id WHERE i.version_id=? AND p.deleted_at IS NULL", (v["id"],))
        if used:
            continue
        t = db.now()
        db.update("pf_versions", v["id"], {"deleted_at": t})
        db.update("pf_files", int(fid), {"deleted_at": t})
        # a thumbnail that showed the trashed version now shows the verified one that replaces it
        db.run("UPDATE pf_projects SET thumb_version_id=? WHERE thumb_version_id=?", (keep, v["id"]))
        moved.append(g["version_name"])
    if moved:
        P["trashed"] = (P.get("trashed") or []) + moved


@route("GET", "/api/pf/audit/summary")
def summary(req):
    a = db.get_setting("pf_audit", None) or {"projects": {}, "portfolios": []}
    counts = {}
    for p in a["projects"].values():
        counts[p["status"]] = counts.get(p["status"], 0) + 1
    return {"at": a.get("at"), "counts": counts, "labels": STATUS, "portfolios": a.get("portfolios", []),
            "projects": {k: {"status": v["status"], "name": v["name"], "versions": [
                {"index": x["index"], "status": x["status"], "pages_n": x["pages_n"],
                 "seen_in": [f"{s['portfolio']} ({s['date'][:4]})" for s in x["seen_in"]]} for x in v["versions"]]}
                for k, v in a["projects"].items()}}


@route("GET", r"/api/pf/audit/projects/(?P<aid>P\d+)")
def project_audit(req):
    a = db.get_setting("pf_audit", None) or {"projects": {}}
    p = a["projects"].get(req.params["aid"])
    if not p:
        raise HttpError(404, "Not audited yet")
    return p


@route("POST", "/api/pf/audit/run")
def run_post(req):
    """{process: true} also exports, compares, links and recommends (long: Illustrator runs for every version)."""
    r = run_audit()
    if req.body.get("process"):
        r = process(req.body.get("only"))
    return {"at": r["at"], "projects": len(r["projects"])}


@route("POST", "/api/pf/audit/process")
def process_post(req):
    """{only: [Atlas IDs]}: export, compare, link and recommend for these projects (the audit must have run)."""
    a = process(req.body.get("only"))
    return {"at": a.get("processed_at"), "projects": {k: a["projects"][k]["status"] for k in (req.body.get("only") or a["projects"])}}


@route("GET", r"/api/pf/audit/page")
def audit_page(req):
    """A page of a portfolio PDF or a clean PDF as PNG (for the side-by-side audit view): path must be a known
    portfolio or a linked file."""
    from . import pftool
    path = req.query.get("path", "")
    a = db.get_setting("pf_audit", None) or {}
    known = {p["path"] for p in a.get("portfolios", [])}
    if path not in known and not db.one("SELECT id FROM pf_files WHERE path=? AND deleted_at IS NULL", (path,)) and \
            not any(j.get("review_pdf") == path for j in __import__("dr.pfclean", fromlist=["jobs"]).jobs().values()):
        raise HttpError(404, "Unknown file")
    k = int(req.query.get("page", "1")) - 1
    dpi = max(20, min(200, int(float(req.query.get("dpi", "60")))))
    out = os.path.join(_store("cache", "audit-pages"), hashlib.sha1(f"{path}|{k}|{dpi}|{os.stat(path).st_mtime}".encode()).hexdigest() + ".png")
    if not os.path.exists(out):
        pftool.call("render", {"pdf": path, "page": k, "dpi": dpi, "out": out}, timeout=1800)
    with open(out, "rb") as fh:
        from .web import Response
        return Response(fh.read(), ctype="image/png", headers={"Cache-Control": "max-age=600"})
