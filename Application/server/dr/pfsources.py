"""Portfolio Studio: choosing projects and preparing their sources.

- One selection of projects (setting `pf_selection`, Atlas IDs) shared by the Project Library and the Project Atlas.
- A portfolio made from the selection, or the selection added to a portfolio. A project without a PDF still takes
  its place (a placeholder item); the preflight names its missing source, so it cannot be exported by mistake.
- The master project folder: its project directories are scanned, matched to the 63 projects by ID or name, and
  linked only after the user confirms a match. Illustrator files and individual PDFs are linked; PDFs that look like
  complete portfolios are listed as legacy sources and never cut into projects automatically.
- Every file and version has a source kind: individual PDF, generated from Illustrator, Illustrator file, section
  of an old portfolio, whole old portfolio. Versions that use an old portfolio can be replaced by an individual
  version in chosen portfolios, keeping the old version.
"""
import difflib
import json
import os
import re
import subprocess
import sys

from . import db
from .api import need
from .web import HttpError, route

SOURCE_EXTS = {"ai", "pdf", "indd"}
PACKAGE_DIRS = {"links", "fonts", "document fonts"}
KIND_LABEL = {"individual": "Individual PDF", "generated": "Generated from Illustrator", "illustrator": "Illustrator file",
              "legacy_section": "Section of an old portfolio", "legacy_whole": "Whole old portfolio", "other": "Other file"}
STOP = {"the", "of", "a", "an", "and", "for", "with", "in", "on", "to", "at", "by", "project", "design", "final", "pdf",
        "ai", "copy", "new", "v", "rev"}


# ------------------------------------------------------------------ source kinds

def _legacy_paths():
    """PDF paths linked to two or more projects: one document shared by several projects is an old portfolio."""
    rows = db.q("""SELECT path, COUNT(DISTINCT project_id) AS n FROM pf_files WHERE deleted_at IS NULL AND ext='pdf'
                   GROUP BY path HAVING n >= 2""")
    return {r["path"] for r in rows}


def file_kind(f, legacy=None, generated=None):
    legacy = _legacy_paths() if legacy is None else legacy
    generated = (db.get_setting("pf_generated", {}) or {}) if generated is None else generated
    if f["ext"] == "ai":
        return "illustrator"
    if f["ext"] != "pdf":
        return "other"
    if str(f["id"]) in generated:
        return "generated"
    if f["path"] in legacy or ("portfolio" in f["filename"].lower() and (f["page_count"] or 0) >= 12):
        return "legacy"
    return "individual"


def version_kind(v, f, fk):
    if fk != "legacy":
        return fk
    pages = json.loads(v["pages"] or "null")
    return "legacy_section" if pages is not None and len(pages) < (f["page_count"] or 0) else "legacy_whole"


def project_sources(pid, legacy=None, generated=None, outdated=None):
    from .illustrator import outdated as _outdated
    legacy = _legacy_paths() if legacy is None else legacy
    generated = (db.get_setting("pf_generated", {}) or {}) if generated is None else generated
    outdated = _outdated() if outdated is None else outdated
    files = db.q("SELECT * FROM pf_files WHERE project_id=? AND deleted_at IS NULL", (pid,))
    fk = {f["id"]: file_kind(f, legacy, generated) for f in files}
    vers = db.q("SELECT * FROM pf_versions WHERE project_id=? AND deleted_at IS NULL ORDER BY sort, id", (pid,))
    byf = {f["id"]: f for f in files}
    vk = {}
    for v in vers:
        f = byf.get(v["file_id"])
        vk[v["id"]] = version_kind(v, f, fk[f["id"]]) if f else "none"
    good = [v for v in vers if vk[v["id"]] in ("individual", "generated") and v["state"] != "missing"]
    usable = [v for v in vers if vk[v["id"]] != "none" and v["state"] != "missing"]
    pages = 0
    best = (good or usable or [None])[-1]
    rec_id = (db.get_setting("pf_recommended", {}) or {}).get(db.val("SELECT atlas_id FROM pf_projects WHERE id=?", (pid,)))
    recommended = next((v for v in usable if v["id"] == rec_id), None)
    if recommended:
        best = recommended
    if best:
        f = byf.get(best["file_id"])
        sel = json.loads(best["pages"] or "null")
        pages = len(sel) if sel is not None else ((f or {}).get("page_count") or 0)
    clean = [generated[str(f["id"])] for f in files if "clean" in (generated.get(str(f["id"])) or {})]
    ai_m = []
    for f in files:
        if f["ext"] == "ai":
            try:
                ai_m.append(os.stat(f["path"]).st_mtime)
            except OSError:
                pass
    import datetime as _dt
    return {"file_kinds": fk, "version_kinds": vk,
            "n_clean": len(clean),
            "footer": ("review" if any(c["clean"]["status"] == "review" for c in clean) else
                       "cleaned" if clean else None),
            "last_generated": max((c["generated_at"] for c in clean), default=None),
            "source_modified": _dt.datetime.fromtimestamp(max(ai_m)).strftime("%Y-%m-%d") if ai_m else None,
            "recommended": recommended["name"] if recommended else None,
            "visual": _visual(pid, clean),
            "n_ai": sum(1 for k in fk.values() if k == "illustrator"),
            "n_pdf": sum(1 for k in fk.values() if k in ("individual", "generated")),
            "n_legacy": sum(1 for k in fk.values() if k == "legacy"),
            "ready": bool(good), "legacy_only": bool(usable) and not good,
            "outdated": [fid for fid in fk if fid in outdated],
            "default_version_id": best["id"] if best else None, "default_version": best["name"] if best else None,
            "recommended_version_id": recommended["id"] if recommended else None,
            "pages": pages, "n_versions": len(vers),
            "source_state": ("outdated" if [fid for fid in fk if fid in outdated] else "ready" if good else
                             "illustrator" if any(k == "illustrator" for k in fk.values()) else
                             "legacy" if (usable and not good) else "none")}


def _visual(pid, clean):
    """Visual audit status for the interface (pfaudit): verified | render | mismatch | missing_assets | review |
    pending | no_source."""
    a = db.get_setting("pf_audit", None) or {}
    aid = db.val("SELECT atlas_id FROM pf_projects WHERE id=?", (pid,))
    p = (a.get("projects") or {}).get(aid)
    if p:
        return p.get("status") or "pending"
    return "pending" if clean else "no_source"


def _ai_folder(pid):
    """A project without a linked folder: the folder of its linked Illustrator files (newest first), if any."""
    r = db.one("SELECT path FROM pf_files WHERE project_id=? AND ext='ai' AND deleted_at IS NULL ORDER BY mtime DESC", (pid,))
    return os.path.dirname(r["path"]) if r else None


def all_flags():
    from .illustrator import outdated as _outdated
    legacy, generated, outdated = _legacy_paths(), db.get_setting("pf_generated", {}) or {}, _outdated()
    folders = (db.get_setting("pf_folders", {}) or {}).get("projects", {})
    out = {}
    for p in db.q("SELECT id, atlas_id FROM pf_projects WHERE deleted_at IS NULL"):
        s = project_sources(p["id"], legacy, generated, outdated)
        s.pop("file_kinds")
        s.pop("version_kinds")
        fo = folders.get(p["atlas_id"])
        s["folder"] = fo["folder"] if fo else _ai_folder(p["id"])
        out[p["id"]] = s
    return out


def filter_ids(kind):
    """Project ids for a source filter of the Project Library (Dashboard cards open these)."""
    fl = all_flags()
    unconfirmed = {s["atlas_id"] for s in ((db.get_setting("pf_folders", {}) or {}).get("suggestions") or [])}
    ids = {p["id"]: p["atlas_id"] for p in db.q("SELECT id, atlas_id FROM pf_projects WHERE deleted_at IS NULL")}
    test = {"ready": lambda f, a: f["ready"], "ai_no_pdf": lambda f, a: f["n_ai"] and not f["n_pdf"],
            "no_folder": lambda f, a: not f["folder"], "outdated": lambda f, a: bool(f["outdated"]),
            "legacy": lambda f, a: f["legacy_only"], "no_source": lambda f, a: not f["default_version_id"] and not f["n_ai"],
            "unconfirmed": lambda f, a: a in unconfirmed}.get(kind)
    if not test:
        raise HttpError(400, "Unknown source filter")
    return {pid for pid, f in fl.items() if test(f, ids[pid])}


@route("GET", "/api/pf/sources/summary")
def summary(req):
    fl = all_flags()
    sug = (db.get_setting("pf_folders", {}) or {}).get("suggestions") or []
    return {"total": len(fl), "ready": sum(f["ready"] for f in fl.values()),
            "ai_no_pdf": sum(1 for f in fl.values() if f["n_ai"] and not f["n_pdf"]),
            "no_folder": sum(1 for f in fl.values() if not f["folder"]),
            "outdated": sum(1 for f in fl.values() if f["outdated"]),
            "legacy": sum(1 for f in fl.values() if f["legacy_only"]),
            "no_source": sum(1 for f in fl.values() if not f["default_version_id"] and not f["n_ai"]),
            "unconfirmed": len({s["atlas_id"] for s in sug}),
            "master_folder": (db.get_setting("pf_folders", {}) or {}).get("master"),
            "selection": len(db.get_setting("pf_selection", []) or [])}


@route("GET", "/api/pf/sources/audit")
def audit(req):
    """Every linked file and version with its source kind (the review of existing sources)."""
    legacy, generated = _legacy_paths(), db.get_setting("pf_generated", {}) or {}
    out = []
    for p in db.q("""SELECT DISTINCT p.* FROM pf_projects p JOIN pf_files f ON f.project_id=p.id AND f.deleted_at IS NULL
                     WHERE p.deleted_at IS NULL ORDER BY CAST(SUBSTR(p.atlas_id,2) AS INTEGER)"""):
        s = project_sources(p["id"], legacy, generated)
        files = db.q("SELECT id, filename, path, page_count, ext FROM pf_files WHERE project_id=? AND deleted_at IS NULL", (p["id"],))
        vers = db.q("SELECT id, name, pages, file_id, state FROM pf_versions WHERE project_id=? AND deleted_at IS NULL", (p["id"],))
        out.append({"atlas_id": p["atlas_id"], "name": p["name"], "ready": s["ready"],
                    "files": [{**f, "kind": s["file_kinds"][f["id"]], "kind_label": KIND_LABEL.get(s["file_kinds"][f["id"]], s["file_kinds"][f["id"]])} for f in files],
                    "versions": [{"id": v["id"], "name": v["name"], "state": v["state"], "kind": s["version_kinds"][v["id"]],
                                  "kind_label": KIND_LABEL.get(s["version_kinds"][v["id"]], ""),
                                  "used_in": db.val("SELECT COUNT(DISTINCT portfolio_id) FROM pf_items WHERE version_id=?", (v["id"],))} for v in vers]})
    return {"projects": out, "kinds": KIND_LABEL}


@route("POST", r"/api/pf/versions/(?P<id>\d+)/replace")
def version_replace(req):
    """Controlled migration: portfolios that use this version use `to_version_id` instead (same project). The old
    version and its files stay; each portfolio keeps an undo step. Body: {to_version_id, portfolio_ids (optional)}."""
    from .portfolios import touch, undo_point
    old = need(db.one("SELECT * FROM pf_versions WHERE id=?", (int(req.params["id"]),)), "Version")
    new = need(db.one("SELECT * FROM pf_versions WHERE id=? AND deleted_at IS NULL", (req.body.get("to_version_id"),)), "Version")
    if new["project_id"] != old["project_id"] or new["id"] == old["id"]:
        raise HttpError(400, "Choose another version of the same project")
    want = req.body.get("portfolio_ids")
    rows = db.q("SELECT id, portfolio_id FROM pf_items WHERE version_id=?", (old["id"],))
    done = set()
    for r in rows:
        if want and r["portfolio_id"] not in want:
            continue
        if r["portfolio_id"] not in done:
            undo_point(r["portfolio_id"])
        db.update("pf_items", r["id"], {"version_id": new["id"], "pages": "null"})
        done.add(r["portfolio_id"])
    for pid in done:
        touch(pid)
    return {"portfolios": sorted(done), "items": sum(1 for r in rows if not want or r["portfolio_id"] in want)}


# ------------------------------------------------------------------ selection

def _sel():
    return list(db.get_setting("pf_selection", []) or [])


@route("GET", "/api/pf/selection")
def selection_get(req):
    return {"atlas_ids": _sel()}


@route("POST", "/api/pf/selection")
def selection_set(req):
    """{set: [...]} | {add: [...]} | {remove: [...]} | {toggle: [...]} | {clear: true}"""
    known = {r["atlas_id"] for r in db.q("SELECT atlas_id FROM pf_projects WHERE deleted_at IS NULL")}
    cur = _sel()
    b = req.body
    if b.get("clear"):
        cur = []
    if "set" in b:
        cur = [a for a in b["set"] if a in known]
    for a in b.get("add") or []:
        if a in known and a not in cur:
            cur.append(a)
    for a in b.get("remove") or []:
        if a in cur:
            cur.remove(a)
    for a in b.get("toggle") or []:
        if a in cur:
            cur.remove(a)
        elif a in known:
            cur.append(a)
    db.set_setting("pf_selection", cur)
    return {"atlas_ids": cur}


def _atlas_order(ids):
    """Projects in the order of the Atlas rows (newest at the top), the order a reader meets them in the contents."""
    from . import atlas as atlas_mod
    t = atlas_mod.active_template()
    rows = json.loads(t["map"])["projects"] if t else {}
    return sorted(ids, key=lambda a: (rows[a]["row_y"] if a in rows else 1e9, a))


def _add_projects(pid, atlas_ids):
    from .portfolios import _items, _item_options, _reorder, undo_point
    undo_point(pid)
    have = set()
    for it in _items(pid):
        if it["kind"] == "project":
            v = db.one("SELECT project_id FROM pf_versions WHERE id=?", (it["version_id"],)) if it["version_id"] else None
            have.add(v["project_id"] if v else (it["options"] or {}).get("project_id"))
    added, placeholders = [], []
    items = _items(pid)
    back = next((i for i, it in enumerate(items) if it["kind"] == "cover_back"), len(items))
    order = [it["id"] for it in items]
    for aid in atlas_ids:
        p = db.one("SELECT id FROM pf_projects WHERE atlas_id=? AND deleted_at IS NULL", (aid,))
        if not p or p["id"] in have:
            continue
        s = project_sources(p["id"])
        opts = {} if s["default_version_id"] else {"project_id": p["id"]}
        iid = db.insert("pf_items", {"portfolio_id": pid, "sort": 0, "kind": "project", "version_id": s["default_version_id"],
                                     "ref_id": None, "pages": "null", "options": json.dumps(_item_options(opts)), "created_at": db.now()})
        order.insert(back, iid)
        back += 1
        (added if s["default_version_id"] else placeholders).append(aid)
    _reorder(pid, order)
    return added, placeholders


@route("POST", "/api/pf/portfolios/from-selection")
def portfolio_from_selection(req):
    """{name, atlas_ids (default: the selection)}: a new portfolio with front cover, Atlas, the projects in Atlas order
    (each with its best version: individual or generated PDF first, else an old portfolio section, else a placeholder)
    and back cover."""
    from .portfolios import _create, full
    name = (req.body.get("name") or "").strip()
    if not name:
        raise HttpError(400, "A portfolio needs a name")
    ids = req.body.get("atlas_ids") or _sel()
    if not ids:
        raise HttpError(400, "Select projects first")
    pid = _create(name, req.body)
    added, placeholders = _add_projects(pid, _atlas_order(ids))
    return {**full(pid), "added": added, "placeholders": placeholders}


@route("POST", r"/api/pf/portfolios/(?P<id>\d+)/add-projects")
def portfolio_add_projects(req):
    from .portfolios import _portfolio, full
    pid = _portfolio(int(req.params["id"]))["id"]
    ids = req.body.get("atlas_ids") or _sel()
    if not ids:
        raise HttpError(400, "Select projects first")
    added, placeholders = _add_projects(pid, _atlas_order(ids))
    return {**full(pid), "added": added, "placeholders": placeholders}


# ------------------------------------------------------------------ master project folder

def _norm(s):
    s = re.sub(r"[_\-.]+", " ", s.lower())
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(s.split())


def _tokens(s):
    return {t for t in _norm(s).split() if t not in STOP and not re.fullmatch(r"(19|20)\d\d|\d", t)}


def match_score(label, project):
    m = re.search(r"(?<![a-z0-9])p\s?(\d{2})(?![0-9])", label.lower())
    if m and f"P{m.group(1)}" == project["atlas_id"]:
        return 1.0
    a, b = _tokens(label), _tokens(project["name"])
    if not a or not b:
        return 0.0
    overlap = len(a & b) / len(b)
    ratio = difflib.SequenceMatcher(None, " ".join(sorted(a)), " ".join(sorted(b))).ratio()
    return round(max(overlap * 0.95, ratio * 0.9), 3)


def _scan_dir(folder, max_files=400):
    out = []
    for root, dirs, files in os.walk(folder):
        # Links and Fonts are Illustrator/InDesign package folders: placed images and drawings, not project sources.
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.lower() not in PACKAGE_DIRS)
        if root[len(folder):].count(os.sep) > 6:
            dirs[:] = []
        for fn in sorted(files):
            ext = os.path.splitext(fn)[1].lower().lstrip(".")
            if fn.startswith(".") or ext not in SOURCE_EXTS:
                continue
            p = os.path.join(root, fn)
            try:
                st = os.stat(p)
            except OSError:
                continue
            item = {"path": p, "filename": fn, "ext": ext, "size": st.st_size, "placeholder": st.st_size == 0}
            if ext == "pdf" and st.st_size:
                from .portfolio import pdf_facts
                n = pdf_facts(p)["page_count"] or 0
                item["pages"] = n
                item["legacy"] = "portfolio" in fn.lower() and n >= 12
            out.append(item)
            if len(out) >= max_files:
                return out
    return out


def scan(master):
    """The project directories of the master folder with their source files and the best matching projects."""
    if not os.path.isdir(master):
        raise HttpError(400, f"No folder at {master}")
    projects = db.q("SELECT id, atlas_id, name FROM pf_projects WHERE deleted_at IS NULL")
    st = db.get_setting("pf_folders", {}) or {}
    rejected = {tuple(x) for x in st.get("rejected") or []}
    mapped = {f: a for a, v in (st.get("projects") or {}).items() for f in [v["folder"]] + (v.get("also") or [])}
    entries = []
    for name in sorted(os.listdir(master)):
        p = os.path.join(master, name)
        if name.startswith("."):
            continue
        if os.path.isdir(p):
            files = _scan_dir(p)
        elif os.path.splitext(name)[1].lower().lstrip(".") in SOURCE_EXTS:
            files = [x for x in _scan_dir(master, 10000) if x["path"] == p]
        else:
            continue
        if not files:
            continue
        cands = []
        for pr in projects:
            sc = max([match_score(name, pr)] + [match_score(f["filename"], pr) * 0.9 for f in files[:30]])
            if sc >= 0.5 and (p, pr["atlas_id"]) not in rejected:
                cands.append({"atlas_id": pr["atlas_id"], "name": pr["name"], "score": sc})
        cands.sort(key=lambda c: -c["score"])
        entries.append({"folder": p, "label": name, "files": files, "candidates": cands[:4], "linked_to": mapped.get(p)})
    return entries


@route("POST", "/api/pf/sources/master")
def master_set(req):
    """Links the master project folder and scans it. Nothing is linked to a project before the user confirms."""
    folder = os.path.expanduser((req.body.get("folder") or "").strip())
    entries = scan(folder)
    st = db.get_setting("pf_folders", {}) or {}
    st["master"] = folder
    st["suggestions"] = [{"folder": e["folder"], "atlas_id": e["candidates"][0]["atlas_id"], "score": e["candidates"][0]["score"]}
                         for e in entries if e["candidates"] and not e["linked_to"]]
    db.set_setting("pf_folders", st)
    return scan_result(entries)


@route("GET", "/api/pf/sources/scan")
def scan_get(req):
    st = db.get_setting("pf_folders", {}) or {}
    if not st.get("master"):
        return scan_result([])
    entries = scan(st["master"])
    st["suggestions"] = [{"folder": e["folder"], "atlas_id": e["candidates"][0]["atlas_id"], "score": e["candidates"][0]["score"]}
                         for e in entries if e["candidates"] and not e["linked_to"]]
    db.set_setting("pf_folders", st)
    return scan_result(entries)


def scan_result(entries):
    st = db.get_setting("pf_folders", {}) or {}
    linked = set((st.get("projects") or {}).keys())
    projects = db.q("SELECT atlas_id, name FROM pf_projects WHERE deleted_at IS NULL ORDER BY CAST(SUBSTR(atlas_id,2) AS INTEGER)")
    linked_paths = {r["path"] for r in db.q("SELECT path FROM pf_files WHERE deleted_at IS NULL")}
    for e in entries:
        for f in e["files"]:
            f["linked"] = f["path"] in linked_paths
    return {"master": st.get("master"), "folders": entries,
            "unmatched_folders": [e["folder"] for e in entries if not e["linked_to"] and not e["candidates"]],
            "unmatched_projects": [p for p in projects if p["atlas_id"] not in linked]}


def link_folder(atlas_id, folder, how="confirmed", exclude=None):
    """Links a project directory: Illustrator files and individual PDFs become the project's files (a PDF also a
    version). PDFs that look like complete portfolios and OneDrive placeholders (0 bytes) are not linked. `exclude`
    lists paths left out (a file in the folder that belongs to another project).
    A project can have several folders: a second folder is added to it, never put in place of the first. A file
    with the same name as one the project already has is kept as a variation, labelled with its folder."""
    from .portfolio import _add_file, _version_create
    p = need(db.one("SELECT * FROM pf_projects WHERE atlas_id=? AND deleted_at IS NULL", (atlas_id,)), "Project")
    files = _scan_dir(folder) if os.path.isdir(folder) else []
    exclude = set(exclude or [])
    rows = db.q("SELECT path, filename FROM pf_files WHERE project_id=? AND deleted_at IS NULL", (p["id"],))
    have = {r["path"] for r in rows}
    # clean PDFs made here and placed in the project folders (pfplace) are already linked to their own project:
    # never link them again, to this or to another project that shares the folder
    gen_ids = [int(k) for k in (db.get_setting("pf_generated", {}) or {})]
    if gen_ids:
        have |= {r["path"] for r in db.q("SELECT path FROM pf_files WHERE id IN (%s)" % ",".join("?" * len(gen_ids)), gen_ids)}
    from . import pflibrary
    have |= pflibrary.left_behind_paths()   # earlier copies of PDFs the Portfolio Library now holds
    names = {}
    for r in rows:
        names.setdefault(_variant_key(r["filename"]), r["path"])
    where = os.path.basename(folder.rstrip(os.sep))
    linked, skipped = [], []
    for f in files:
        if f["path"] in have:
            continue
        if f["path"] in exclude:
            skipped.append({"file": f["filename"], "why": "left out (belongs to another project)"})
            continue
        if f["placeholder"]:
            skipped.append({"file": f["filename"], "why": "not downloaded (0 bytes, a cloud placeholder)"})
            continue
        if f.get("legacy"):
            skipped.append({"file": f["filename"], "why": "looks like a complete portfolio (kept as a legacy source, not cut into projects)"})
            continue
        if f["ext"] == "indd":
            skipped.append({"file": f["filename"], "why": "InDesign documents are not placed directly; export a PDF"})
            continue
        twin = names.get(_variant_key(f["filename"]))
        kind = "Illustrator source" if f["ext"] == "ai" else "Individual PDF"
        label = f"{kind}, variation from {where}" if twin else f"{kind}, {where}"
        fid = _add_file(p["id"], f["path"], "linked", label[:200])
        names.setdefault(_variant_key(f["filename"]), f["path"])
        if f["ext"] == "pdf":
            vname = "PDF: " + os.path.splitext(f["filename"])[0][:100] + (f" (variation, {where})" if twin else "")
            _version_create(p["id"], {"name": vname[:120], "file_id": fid})
        linked.append(f["filename"] + (" (variation)" if twin else ""))
    st = db.get_setting("pf_folders", {}) or {}
    prj = st.setdefault("projects", {})
    cur = prj.get(atlas_id)
    if cur and cur["folder"] != folder:
        if folder not in (cur.get("also") or []):
            cur.setdefault("also", []).append(folder)
    else:
        prj[atlas_id] = {"folder": folder, "state": how, "at": db.now(), **({"also": cur["also"]} if cur and cur.get("also") else {})}
    if exclude:
        ex = prj[atlas_id].setdefault("exclude", [])
        ex.extend(x for x in exclude if x not in ex)
    st["suggestions"] = [s for s in st.get("suggestions") or [] if s["folder"] != folder]
    db.set_setting("pf_folders", st)
    return {"linked": linked, "skipped": skipped}


def _variant_key(filename):
    """'spaceD 2.ai', 'spaceD.ai' and 'Lecture Hall .ai' compare by name without copy numbers, spaces and case."""
    base = os.path.splitext(filename)[0].lower()
    base = re.sub(r"\b(copy|final)\b", " ", base)
    base = re.sub(r"[\s_\-.]*\d+$", "", base.strip())
    return re.sub(r"[^a-z0-9]+", "", base) + os.path.splitext(filename)[1].lower()


@route("POST", "/api/pf/sources/confirm")
def confirm(req):
    """{folder, atlas_id}: The user confirms that a directory belongs to a project (a suggestion or their own choice)."""
    return link_folder(req.body["atlas_id"], req.body["folder"], req.body.get("how") or "confirmed", req.body.get("exclude"))


@route("POST", "/api/pf/sources/reject")
def reject(req):
    st = db.get_setting("pf_folders", {}) or {}
    st.setdefault("rejected", []).append([req.body["folder"], req.body["atlas_id"]])
    st["suggestions"] = [s for s in st.get("suggestions") or [] if not (s["folder"] == req.body["folder"] and s["atlas_id"] == req.body["atlas_id"])]
    db.set_setting("pf_folders", st)
    return {"ok": True}


@route("POST", "/api/pf/sources/unlink")
def unlink(req):
    """Forgets a project's folder (files already linked stay; remove them on the project page if wanted)."""
    st = db.get_setting("pf_folders", {}) or {}
    (st.get("projects") or {}).pop(req.body["atlas_id"], None)
    db.set_setting("pf_folders", st)
    return {"ok": True}


@route("POST", r"/api/pf/projects/(?P<id>\d+)/source-folder")
def project_folder(req):
    p = need(db.one("SELECT * FROM pf_projects WHERE id=?", (int(req.params["id"]),)), "Project")
    folder = os.path.expanduser((req.body.get("folder") or "").strip())
    if not os.path.isdir(folder):
        raise HttpError(400, f"No folder at {folder}")
    cur = ((db.get_setting("pf_folders", {}) or {}).get("projects") or {}).get(p["atlas_id"])
    if cur and folder == cur["folder"]:
        # "Look for new files": every folder of the project, with the files left out before still left out.
        out = {"linked": [], "skipped": []}
        for f in [cur["folder"]] + (cur.get("also") or []):
            r = link_folder(p["atlas_id"], f, cur.get("state") or "manual", cur.get("exclude"))
            out["linked"] += r["linked"]
            out["skipped"] += [s for s in r["skipped"] if not s["why"].startswith("left out")]
        return out
    return link_folder(p["atlas_id"], folder, "manual")


@route("POST", "/api/pf/folders/choose")
def folder_choose(req):
    """Native macOS folder picker; returns the chosen path."""
    if os.environ.get("DR_PICK_FOLDER"):
        return {"path": os.environ["DR_PICK_FOLDER"]}
    if sys.platform != "darwin":
        raise HttpError(400, "The folder picker is only available on macOS. Type the path instead.")
    prompt = 'with prompt "Choose the folder for Portfolio Studio"'
    for script in ['tell application "System Events"\nactivate\nset f to choose folder %s\nend tell\nPOSIX path of f' % prompt,
                   'POSIX path of (choose folder %s)' % prompt]:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return {"path": r.stdout.strip().rstrip("/")}
        if "-128" in r.stderr:
            return {"path": None}
    raise HttpError(400, "The folder picker could not open. Type the path instead.")
