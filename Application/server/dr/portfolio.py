"""Portfolio Studio, part 1: the project library.

Projects with their permanent Project Atlas IDs, imported from the Project Atlas workbook (preview first, then
apply; edits made in the application are never overwritten without being shown), project files in two modes,
and presentation versions.

Files:
- linked: the original stays where it is. It is only read, never written, moved or deleted.
- managed: a copy in Data/Portfolio Studio/managed/<atlas id>/.
A version names one file, a page selection and the content (SHA-256) the user approved. When the file changes, the
version is marked "changed" and keeps pointing at the approved content until the user accepts the new one. Approved
PDFs are kept as content-addressed copies in Data/Portfolio Studio/approved/, so an approved presentation can
always be used exactly as approved, even after the original was changed.

Deleting moves a record to the trash (deleted_at). Linked originals are never deleted. A managed copy is removed
only on permanent deletion and only when no other record uses it.
"""
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys

from . import db, paths, xlsx
from .api import need
from .indexer import sha256
from .web import HttpError, Response, route

EXTS = {"pdf", "indd", "idml", "ai", "png", "jpg", "jpeg", "tif", "tiff", "svg", "docx", "pptx"}
CONTEXTS = [("Undergraduate Academic", "#1554E8"), ("Graduate Academic", "#1995F9"), ("Professional", "#078798"),
            ("Research & Publications", "#944BDD"), ("Competition", "#F54287"), ("Community & Fellowship", "#FF6600"),
            ("Independent & Workshop", "#F2B705")]
FIELDS = ["name", "start_year", "end_year", "ongoing", "context", "context2", "contribution", "leadership", "work_type",
          "typology", "organization", "featured", "description", "notes", "tags", "source_ref", "status"]
SYNC_FIELDS = ["name", "start_year", "end_year", "ongoing", "context", "context2", "contribution", "leadership",
               "work_type", "typology", "organization", "featured", "source_ref"]
# spreadsheet header -> field
HEADERS = {"ID": "atlas_id", "Project name": "name", "Start year": "start_year", "End year": "end_year",
           "Primary context": "context", "Secondary context": "context2", "Work type": "work_type", "Typology": "typology",
           "IND / TEAM": "contribution", "Organization": "organization", "Featured": "featured",
           "Portfolio page": "source_ref", "Contribution detail": "leadership", "Notes": "sheet_notes"}
PT_MM = 25.4 / 72


# ------------------------------------------------------------------ storage

def store(*sub):
    p = os.path.join(paths.data_dir(), "Portfolio Studio", *sub)
    os.makedirs(p if not os.path.splitext(p)[1] else os.path.dirname(p), exist_ok=True)
    return p


def settings():
    s = db.get_setting("pf", {}) or {}
    s.setdefault("workbook", os.path.join(paths.ROOT, "Project list", "Data", "Project_Atlas_Master.xlsx"))
    s.setdefault("sheet", "Projects")
    s.setdefault("keep_approved_copies", True)
    return s


@route("GET", "/api/pf/status")
def status(req):
    """Whether Portfolio Studio is switched on for this database (see db.GATED)."""
    on = bool(db.val("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='pf_projects'"))
    return {"enabled": on, "schema": db.schema_version(), "switch": os.path.join(os.path.dirname(paths.db_path()), "portfolio-studio.enable")}


@route("GET", "/api/pf/settings")
def settings_get(req):
    s = settings()
    s["storage"] = store()
    s["contexts"] = [{"name": n, "hex": h} for n, h in CONTEXTS]
    return s


@route("PATCH", "/api/pf/settings")
def settings_patch(req):
    s = db.get_setting("pf", {}) or {}
    for k in ("workbook", "sheet", "keep_approved_copies"):
        if k in req.body:
            s[k] = req.body[k]
    db.set_setting("pf", s)
    return settings_get(req)


# ------------------------------------------------------------------ PDF facts

def pdf_facts(path):
    """Page count and page sizes in mm (after the page's own rotation) of a PDF. Never raises."""
    try:
        from pypdf import PdfReader
        r = PdfReader(path)
        if r.is_encrypted:
            try:
                r.decrypt("")
            except Exception:
                return {"page_count": None, "page_sizes": [], "protected": 1}
        sizes = []
        for p in r.pages:
            w, h = float(p.mediabox.width) * PT_MM, float(p.mediabox.height) * PT_MM
            rot = int(p.get("/Rotate", 0) or 0) % 360
            if rot in (90, 270):
                w, h = h, w
            sizes.append([round(w, 1), round(h, 1), rot])
        return {"page_count": len(sizes), "page_sizes": sizes, "protected": 1 if r.is_encrypted else 0}
    except Exception:
        return {"page_count": None, "page_sizes": [], "protected": 0}


def abs_path(f):
    return f["path"] if f["mode"] == "linked" else os.path.join(store("managed"), f["path"])


def is_clean_pdf(path):
    """A clean project PDF made by the clean step (dr/pfclean.py): "Generate again" makes a new file, never rewrites it."""
    if not re.search(r"_V\d+_Clean\.pdf$", path or ""):
        return False
    if os.path.realpath(path).startswith(os.path.realpath(store("generated")) + os.sep):
        return True             # just made, being linked
    gen = db.get_setting("pf_generated", {}) or {}
    ids = [int(k) for k, v in gen.items() if v.get("version_no")]
    return bool(ids) and bool(db.val(f"SELECT 1 FROM pf_files WHERE path=? AND id IN ({','.join('?' * len(ids))}) LIMIT 1", (path, *ids)))


def keep_approved(path, digest, ext):
    """Content-addressed copy of approved content (only when the setting is on and the file is a PDF)."""
    if not settings().get("keep_approved_copies") or ext != "pdf" or not digest:
        return
    if is_clean_pdf(path):
        return      # made by Portfolio Studio and never written again: a second copy protects nothing
    from . import pflibrary
    if pflibrary.in_library(path) and pflibrary.settings()["snapshots"] != "used":
        return      # the Portfolio Library holds the one copy; snapshots only when the user asks
    dst = os.path.join(store("approved"), f"{digest}.{ext}")
    if not os.path.exists(dst) and os.path.exists(path):
        tmp = dst + ".tmp"
        shutil.copyfile(path, tmp)
        if sha256(tmp) == digest:
            os.replace(tmp, dst)
        else:
            os.remove(tmp)


def approved_path(version):
    """Where the approved content of a version can be read: the original if unchanged, else the kept copy."""
    f = db.one("SELECT * FROM pf_files WHERE id=?", (version["file_id"],)) if version["file_id"] else None
    if not f:
        return None
    p = abs_path(f)
    if f["sha256"] == version["approved_sha256"] and os.path.exists(p):
        return p
    kept = os.path.join(store("approved"), f"{version['approved_sha256']}.{f['ext']}")
    return kept if os.path.exists(kept) else None


def _reachable(path):
    """Is the place that should hold this file there at all? (the Portfolio Library, a mounted drive, OneDrive)"""
    from . import pflibrary
    if pflibrary.in_library(path):
        return os.path.isdir(pflibrary.root())
    parts = os.path.abspath(path).split(os.sep)
    if len(parts) > 2 and parts[1] == "Volumes" and not os.path.isdir(os.sep.join(parts[:3])):
        return False
    if "/OneDrive-Personal/" in path:
        return os.path.isdir(path[:path.index("/OneDrive-Personal/") + len("/OneDrive-Personal")])
    return True


def _online_only(path):
    try:
        return bool(os.stat(path).st_flags & 0x40000000)
    except (OSError, AttributeError):
        return False


def check_file(f):
    """Looks at one file: availability, and the content hash when size or date changed. Marks versions that
    point at it as changed when the content differs from what was approved. Returns the updated row."""
    p = abs_path(f)
    upd = {"checked_at": db.now()}
    if not os.path.isfile(p) and not _reachable(p):
        # the drive or the OneDrive folder is away: a warning, never "missing"
        upd["available"] = 0
        db.update("pf_files", f["id"], upd)
        return {**f, **upd, "unreachable": True}
    if os.path.isfile(p) and _online_only(p):
        upd["available"] = 1                      # OneDrive "online only": not read now, so not downloaded by a check
        db.update("pf_files", f["id"], upd)
        return {**f, **upd, "online_only": True}
    if not os.path.isfile(p):
        upd["available"] = 0
        db.update("pf_files", f["id"], upd)
        for v in db.q("SELECT id FROM pf_versions WHERE file_id=? AND deleted_at IS NULL AND state!='missing'", (f["id"],)):
            db.update("pf_versions", v["id"], {"state": "missing", "updated_at": db.now()})
            event(v["id"], "file_missing", {"path": p})
        return {**f, **upd}
    st = os.stat(p)
    upd["available"] = 1
    if st.st_size != f["size"] or abs(st.st_mtime - (f["mtime"] or 0)) > 0.001:
        digest = sha256(p)
        upd.update(size=st.st_size, mtime=st.st_mtime)
        if digest != f["sha256"]:
            upd["sha256"] = digest
            if f["ext"] == "pdf":
                facts = pdf_facts(p)
                upd.update(page_count=facts["page_count"], page_sizes=json.dumps(facts["page_sizes"]), protected=facts["protected"])
    db.update("pf_files", f["id"], upd)
    f = {**f, **upd}
    for v in db.q("SELECT * FROM pf_versions WHERE file_id=? AND deleted_at IS NULL", (f["id"],)):
        want = "ok" if f["sha256"] == v["approved_sha256"] else "changed"
        if v["state"] != want and not (v["state"] == "kept" and want == "changed"):
            db.update("pf_versions", v["id"], {"state": want, "updated_at": db.now()})
            if want == "changed":
                event(v["id"], "file_changed", {"from": v["approved_sha256"], "to": f["sha256"]})
    return f


def event(version_id, kind, detail=None):
    db.insert("pf_version_events", {"version_id": version_id, "ts": db.now(), "event": kind, "detail": json.dumps(detail or {})})


# ------------------------------------------------------------------ projects

def _row(p):
    for k in ("tags", "meta_source", "imported"):
        p[k] = json.loads(p[k] or ("[]" if k == "tags" else "{}"))
    return p


def project(pid):
    p = _row(need(db.one("SELECT * FROM pf_projects WHERE id=?", (pid,)), "Project"))
    p["files"] = [_file(f) for f in db.q("SELECT * FROM pf_files WHERE project_id=? AND deleted_at IS NULL ORDER BY created_at", (pid,))]
    p["versions"] = [_version(v) for v in db.q("SELECT * FROM pf_versions WHERE project_id=? AND deleted_at IS NULL ORDER BY sort, id", (pid,))]
    p["used_in"] = used_in(pid)
    from . import pfsources
    from .illustrator import outdated
    src = pfsources.project_sources(pid)
    out_of_date = outdated()
    gen = db.get_setting("pf_generated", {}) or {}
    for f in p["files"]:
        f["source_kind"] = src["file_kinds"].get(f["id"])
        f["source_label"] = pfsources.KIND_LABEL.get("legacy_section" if f["source_kind"] == "legacy" else f["source_kind"], "")
        f["outdated"] = out_of_date.get(f["id"])
        f["generated_from"] = gen.get(str(f["id"]), {}).get("parts")
    for v in p["versions"]:
        v["source_kind"] = src["version_kinds"].get(v["id"])
        v["source_label"] = pfsources.KIND_LABEL.get(v["source_kind"], "")
        v["used_in"] = db.val("SELECT COUNT(DISTINCT portfolio_id) FROM pf_items WHERE version_id=?", (v["id"],))
        v["recommended"] = v["id"] == src.get("recommended_version_id")
        g = gen.get(str(v["file_id"])) if v.get("file_id") else None
        if g and "clean" in g:
            part = g["parts"][0]
            v["clean"] = {"status": g["clean"]["status"], "removed": len(g["clean"]["removed"]),
                          "kept_near_bottom": g["clean"].get("kept_near_bottom", []), "source": part["path"],
                          "source_modified": part.get("modified"), "sha256": part["sha256"], "artboards": part["artboards"],
                          "generated_at": g["generated_at"], "pages": g.get("pages"), "sizes_mm": g.get("sizes_mm"),
                          "recovered": len(g.get("recovered") or []), "warnings": g["check"].get("warnings", []),
                          "fonts_missing": g.get("fonts_missing", []), "outdated": v["file_id"] in src.get("outdated", [])}
    p["sources"] = {k: v for k, v in src.items() if k not in ("file_kinds", "version_kinds")}
    p["source_folder"] = ((db.get_setting("pf_folders", {}) or {}).get("projects") or {}).get(p["atlas_id"])
    p["selected"] = p["atlas_id"] in (db.get_setting("pf_selection", []) or [])
    return p


def used_in(pid):
    """Portfolios that use the project (also as a placeholder that still needs its source)."""
    try:
        return db.q("""SELECT DISTINCT pp.id, pp.name FROM pf_items i JOIN pf_portfolios pp ON pp.id=i.portfolio_id
            LEFT JOIN pf_versions v ON v.id=i.version_id
            WHERE (v.project_id=? OR (i.version_id IS NULL AND json_extract(i.options, '$.project_id')=?)) AND pp.deleted_at IS NULL""", (pid, pid))
    except Exception:
        return []


def _file(f):
    f["page_sizes"] = json.loads(f["page_sizes"] or "[]")
    f["abs_path"] = abs_path(f)
    return f


def _version(v):
    v["pages"] = json.loads(v["pages"] or "null")
    v["has_approved_copy"] = bool(v["approved_sha256"] and approved_path(v))
    return v


def _clean(b, creating):
    d = {}
    for k in FIELDS:
        if k not in b:
            continue
        v = b[k]
        if k in ("start_year", "end_year"):
            v = int(v) if v not in (None, "") else None
            if v is not None and not 1900 <= v <= 2100:
                raise HttpError(400, "Years must be between 1900 and 2100")
        elif k == "ongoing":
            v = 1 if v else 0
        elif k == "tags":
            v = json.dumps([str(t).strip() for t in (v or []) if str(t).strip()])
        elif k == "contribution":
            v = (v or "").upper()
            if v not in ("IND", "TEAM", ""):
                raise HttpError(400, "Contribution is IND, TEAM or empty")
        elif k == "featured":
            if v not in ("yes", "no", "pending"):
                raise HttpError(400, "Featured is yes, no or pending")
        elif k == "status":
            if v not in ("active", "archived"):
                raise HttpError(400, "Status is active or archived")
        else:
            v = (v or "").strip() if k == "name" else (v or "")
        d[k] = v
    if (creating or "name" in d) and not d.get("name"):
        raise HttpError(400, "A project needs a name")
    if d.get("start_year") and d.get("end_year") and d["end_year"] < d["start_year"]:
        raise HttpError(400, "The end year is before the start year")
    return d


def _id_floor(atlas_id=None):
    """Highest project number ever used (kept in settings, so a permanently deleted ID is never handed out again)."""
    floor = int(db.get_setting("pf_id_floor", 0) or 0)
    if atlas_id and re.fullmatch(r"P\d+", atlas_id) and int(atlas_id[1:]) > floor:
        floor = int(atlas_id[1:])
        db.set_setting("pf_id_floor", floor)
    return floor


def next_atlas_id():
    nums = [int(r["atlas_id"][1:]) for r in db.q("SELECT atlas_id FROM pf_projects") if re.fullmatch(r"P\d+", r["atlas_id"])]
    return "P%02d" % (max(nums + [_id_floor()]) + 1)


@route("GET", "/api/pf/projects")
def projects(req):
    qy = req.query
    w, a = [], []
    w.append("p.deleted_at IS NOT NULL" if qy.get("trash") else "p.deleted_at IS NULL")
    if qy.get("status"):
        w.append("p.status=?")
        a.append(qy["status"])
    for key, col in (("context", "context"), ("typology", "typology"), ("work_type", "work_type"), ("contribution", "contribution")):
        if qy.get(key):
            w.append(f"p.{col}=?")
            a.append(qy[key])
    if qy.get("year"):
        w.append("? BETWEEN p.start_year AND COALESCE(p.end_year, p.start_year)")
        a.append(int(qy["year"]))
    if qy.get("q"):
        w.append("(p.name LIKE ? OR p.atlas_id LIKE ? OR p.typology LIKE ? OR p.organization LIKE ? OR p.tags LIKE ? OR p.notes LIKE ?)")
        a += ["%" + qy["q"] + "%"] * 6
    if qy.get("files") == "with":
        w.append("EXISTS (SELECT 1 FROM pf_files f WHERE f.project_id=p.id AND f.deleted_at IS NULL)")
    elif qy.get("files") == "without":
        w.append("NOT EXISTS (SELECT 1 FROM pf_files f WHERE f.project_id=p.id AND f.deleted_at IS NULL)")
    elif qy.get("files") == "broken":
        w.append("EXISTS (SELECT 1 FROM pf_files f WHERE f.project_id=p.id AND f.deleted_at IS NULL AND f.available=0)")
    if qy.get("missing"):
        w.append(f"({missing_sql()})")
    sort = {"id": "CAST(SUBSTR(p.atlas_id,2) AS INTEGER)", "name": "p.name COLLATE NOCASE", "year": "p.start_year",
            "updated": "p.updated_at", "context": "p.context"}.get(qy.get("sort") or "year", "p.start_year")
    order = "DESC" if (qy.get("dir") or ("desc" if qy.get("sort") == "updated" else "asc")) == "desc" else "ASC"
    rows = db.q(f"""SELECT p.*,
        (SELECT COUNT(*) FROM pf_files f WHERE f.project_id=p.id AND f.deleted_at IS NULL) AS n_files,
        (SELECT COUNT(*) FROM pf_files f WHERE f.project_id=p.id AND f.deleted_at IS NULL AND f.available=0) AS n_broken,
        (SELECT COUNT(*) FROM pf_versions v WHERE v.project_id=p.id AND v.deleted_at IS NULL) AS n_versions,
        (SELECT COUNT(*) FROM pf_versions v WHERE v.project_id=p.id AND v.deleted_at IS NULL AND v.state='changed') AS n_changed
        FROM pf_projects p WHERE {' AND '.join(w)}
        ORDER BY {sort} IS NULL, {sort} {order}, CAST(SUBSTR(p.atlas_id,2) AS INTEGER)""", a)
    vers = {}
    for v in db.q("""SELECT v.id, v.project_id, v.file_id, v.pages, v.approved_sha256, f.ext FROM pf_versions v LEFT JOIN pf_files f ON f.id=v.file_id
            WHERE v.deleted_at IS NULL ORDER BY v.sort, v.id"""):
        vers.setdefault(v["project_id"], []).append(v)
    for r in rows:   # thumbnail: the chosen version, else the first one; its first selected page
        vs = vers.get(r["id"], [])
        v = next((x for x in vs if x["id"] == r["thumb_version_id"]), vs[0] if vs else None)
        pages = json.loads(v["pages"] or "null") if v else None
        r["thumb"] = {"version_id": v["id"], "file_id": v["file_id"], "ext": v["ext"], "page": pages[0]["page"] if pages else 0,
                      "sha": (v["approved_sha256"] or "")[:12]} if v and v["file_id"] else None
    total = db.val("SELECT COUNT(*) FROM pf_projects WHERE deleted_at IS NULL")
    from . import pfsources
    if qy.get("source"):        # the Dashboard's cards: ready, ai_no_pdf, no_folder, outdated, legacy, no_source, unconfirmed
        keep = pfsources.filter_ids(qy["source"])
        rows = [r for r in rows if r["id"] in keep]
    flags = pfsources.all_flags()
    sel = set(db.get_setting("pf_selection", []) or [])
    items = []
    for r in rows:
        x = _row(r)
        x["src"] = flags.get(r["id"])
        x["selected"] = r["atlas_id"] in sel
        items.append(x)
    return {"items": items, "total": total, "shown": len(rows)}


def missing_sql(alias="p"):
    return " OR ".join([f"{alias}.start_year IS NULL", f"{alias}.contribution=''", f"{alias}.work_type=''",
                        f"{alias}.typology=''", f"{alias}.context=''"])


@route("GET", "/api/pf/facets")
def facets(req):
    out = {}
    for col in ("context", "typology", "work_type", "contribution", "status"):
        out[col] = db.q(f"SELECT {col} AS value, COUNT(*) AS n FROM pf_projects WHERE deleted_at IS NULL AND {col}!='' GROUP BY {col} ORDER BY n DESC")
    out["years"] = [r["y"] for r in db.q("SELECT DISTINCT start_year AS y FROM pf_projects WHERE deleted_at IS NULL AND start_year IS NOT NULL ORDER BY y")]
    return out


@route("POST", "/api/pf/projects")
def project_create(req):
    d = _clean(req.body, True)
    atlas_id = (req.body.get("atlas_id") or "").strip() or next_atlas_id()
    if db.one("SELECT id FROM pf_projects WHERE atlas_id=?", (atlas_id,)) or (
            re.fullmatch(r"P\d+", atlas_id) and int(atlas_id[1:]) <= _id_floor() and req.body.get("atlas_id")):
        raise HttpError(409, f"The ID {atlas_id} is or was already used (IDs are never reused, also not after deletion)")
    t = db.now()
    d.update(atlas_id=atlas_id, created_at=t, updated_at=t, meta_source=json.dumps({k: "manual" for k in d}))
    pid = db.insert("pf_projects", d)
    _id_floor(atlas_id)
    return project(pid)


@route("GET", r"/api/pf/projects/(?P<id>\d+)")
def project_get(req):
    pid = int(req.params["id"])
    for f in db.q("SELECT * FROM pf_files WHERE project_id=? AND deleted_at IS NULL", (pid,)):
        check_file(f)
    return project(pid)


@route("PATCH", r"/api/pf/projects/(?P<id>\d+)")
def project_patch(req):
    pid = int(req.params["id"])
    p = _row(need(db.one("SELECT * FROM pf_projects WHERE id=?", (pid,)), "Project"))
    d = _clean(req.body, False)
    if "thumb_version_id" in req.body:
        d["thumb_version_id"] = req.body["thumb_version_id"] or None
    src = p["meta_source"]
    for k in d:
        if k in SYNC_FIELDS:
            src[k] = "manual"
    d.update(meta_source=json.dumps(src), updated_at=db.now())
    db.update("pf_projects", pid, d)
    return project(pid)


@route("POST", r"/api/pf/projects/(?P<id>\d+)/duplicate")
def project_duplicate(req):
    p = _row(need(db.one("SELECT * FROM pf_projects WHERE id=? AND deleted_at IS NULL", (int(req.params["id"]),)), "Project"))
    t = db.now()
    d = {k: p[k] for k in FIELDS}
    d["tags"] = json.dumps(p["tags"])
    d.update(name=p["name"] + " (copy)", atlas_id=next_atlas_id(), created_at=t, updated_at=t,
             meta_source=json.dumps({k: "manual" for k in FIELDS}))
    new = db.insert("pf_projects", d)
    _id_floor(d["atlas_id"])
    fmap = {}
    for f in db.q("SELECT * FROM pf_files WHERE project_id=? AND deleted_at IS NULL", (p["id"],)):
        old = f.pop("id")
        f.update(project_id=new, created_at=t)
        fmap[old] = db.insert("pf_files", f)        # managed copies are shared: removed only when unused
    for v in db.q("SELECT * FROM pf_versions WHERE project_id=? AND deleted_at IS NULL", (p["id"],)):
        v.pop("id")
        v.update(project_id=new, file_id=fmap.get(v["file_id"]), created_at=t, updated_at=t)
        event(db.insert("pf_versions", v), "created", {"duplicated_from": p["atlas_id"]})
    return project(new)


@route("DELETE", r"/api/pf/projects/(?P<id>\d+)")
def project_delete(req):
    pid = int(req.params["id"])
    p = need(db.one("SELECT * FROM pf_projects WHERE id=?", (pid,)), "Project")
    uses = used_in(pid)
    if uses and req.query.get("confirm") != "1":
        raise HttpError(409, "This project is used in " + ", ".join(u["name"] for u in uses) + ". Delete anyway?", {"used_in": uses})
    if not p["deleted_at"]:
        db.update("pf_projects", pid, {"deleted_at": db.now()})
    return {"ok": True, "trash": True, "used_in": uses}


# ------------------------------------------------------------------ files

def _add_file(pid, path, mode, label=""):
    path = os.path.expanduser((path or "").strip())
    if not os.path.isfile(path):
        raise HttpError(400, "No file at this path")
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    if ext not in EXTS:
        raise HttpError(400, "Supported files: " + ", ".join(sorted(EXTS)))
    if mode not in ("linked", "managed"):
        raise HttpError(400, "Mode is linked or managed")
    p = need(db.one("SELECT * FROM pf_projects WHERE id=? AND deleted_at IS NULL", (pid,)), "Project")
    digest = sha256(path)
    stored, origin = path, ""
    if mode == "managed":
        folder = store("managed", p["atlas_id"])
        base, e = os.path.splitext(os.path.basename(path))
        name, n = base + e, 2
        while os.path.exists(os.path.join(folder, name)):
            if sha256(os.path.join(folder, name)) == digest:
                break
            name, n = f"{base} ({n}){e}", n + 1
        dst = os.path.join(folder, name)
        if not os.path.exists(dst):
            tmp = dst + ".tmp"
            shutil.copyfile(path, tmp)
            if sha256(tmp) != digest:
                os.remove(tmp)
                raise HttpError(500, "The copy differs from the original; nothing was added")
            os.replace(tmp, dst)
        stored, origin = os.path.join(p["atlas_id"], name), path
    st = os.stat(path)
    facts = pdf_facts(path) if ext == "pdf" else {"page_count": None, "page_sizes": [], "protected": 0}
    fid = db.insert("pf_files", {"project_id": pid, "mode": mode, "path": stored, "origin_path": origin,
                                 "filename": os.path.basename(path), "ext": ext, "size": st.st_size, "mtime": st.st_mtime,
                                 "sha256": digest, "page_count": facts["page_count"], "page_sizes": json.dumps(facts["page_sizes"]),
                                 "protected": facts["protected"], "available": 1, "label": label or "", "checked_at": db.now(),
                                 "created_at": db.now()})
    db.update("pf_projects", pid, {"updated_at": db.now()})
    return fid


@route("POST", r"/api/pf/projects/(?P<id>\d+)/files")
def file_add(req):
    pid = int(req.params["id"])
    fid = _add_file(pid, req.body.get("path"), req.body.get("mode") or "linked", req.body.get("label"))
    if req.body.get("make_version") and db.val("SELECT ext FROM pf_files WHERE id=?", (fid,)) == "pdf":
        _version_create(pid, {"name": req.body.get("version_name") or "Full presentation", "file_id": fid})
    return project(pid)


@route("POST", "/api/pf/files/choose")
def file_choose(req):
    """Native macOS file picker; returns the chosen path (nothing is added yet)."""
    if os.environ.get("DR_PICK_FILE"):
        return {"path": os.environ["DR_PICK_FILE"]}
    if sys.platform != "darwin":
        raise HttpError(400, "The file picker is only available on macOS. Type the path instead.")
    prompt = 'with prompt "Choose a project file for Portfolio Studio"'
    for script in ['tell application "System Events"\nactivate\nset f to choose file %s\nend tell\nPOSIX path of f' % prompt,
                   'POSIX path of (choose file %s)' % prompt]:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return {"path": r.stdout.strip()}
        if "-128" in r.stderr:
            return {"path": None}
    raise HttpError(400, "The file picker could not open. Type the path instead.")


@route("GET", r"/api/pf/files/(?P<id>\d+)/file")
def file_bytes(req):
    f = need(db.one("SELECT * FROM pf_files WHERE id=?", (int(req.params["id"]),)), "File")
    version = req.query.get("approved")
    p = abs_path(f)
    if version:   # the approved content of a version (the kept copy if the original changed)
        v = need(db.one("SELECT * FROM pf_versions WHERE id=? AND file_id=?", (int(version), f["id"])), "Version")
        p = approved_path(v)
    if not p or not os.path.isfile(p):
        raise HttpError(404, "The file is not available")
    types = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "svg": "image/svg+xml",
             "tif": "image/tiff", "tiff": "image/tiff"}
    return Response(file=p, ctype=types.get(f["ext"], "application/octet-stream"), headers={"Cache-Control": "no-store"})


@route("GET", r"/api/pf/files/(?P<id>\d+)/page\.png")
def file_page_png(req):
    """One page drawn by macOS (colour-managed, like Acrobat and Preview), `w` pixels wide, cached by content. PDF.js
    converts CMYK without the document's profile and showed the user's CMYK pages more saturated."""
    from . import pftool
    f = need(db.one("SELECT * FROM pf_files WHERE id=?", (int(req.params["id"]),)), "File")
    p = abs_path(f)
    if req.query.get("approved"):
        v = need(db.one("SELECT * FROM pf_versions WHERE id=? AND file_id=?", (int(req.query["approved"]), f["id"])), "Version")
        p = approved_path(v)
    if not p or not os.path.isfile(p) or f["ext"] != "pdf":
        raise HttpError(404, "The file is not available")
    page = int(req.query.get("page") or 0)
    sizes = json.loads(f["page_sizes"] or "[]")
    if page >= len(sizes) and sizes:
        raise HttpError(400, "No such page")
    width = max(40, min(4000, int(req.query.get("w") or 600)))
    w_mm = sizes[page][0] if sizes else 420.0      # as seen (rotation applied), like the rendered image
    st = os.stat(p)
    key = f"{f['sha256'] or ''}-{int(st.st_size)}-{int(st.st_mtime)}-{page}-{width}"
    out = os.path.join(store("cache", "render"), re.sub(r"[^A-Za-z0-9_-]", "", key) + ".png")
    if not os.path.exists(out):
        pftool.call("render", {"pdf": p, "page": page, "dpi": width / (w_mm / 25.4), "out": out + ".tmp"})
        os.replace(out + ".tmp", out)
    return Response(file=out, ctype="image/png", headers={"Cache-Control": "private, max-age=86400"})


@route("PATCH", r"/api/pf/files/(?P<id>\d+)")
def file_patch(req):
    f = need(db.one("SELECT * FROM pf_files WHERE id=?", (int(req.params["id"]),)), "File")
    if "label" in req.body:
        db.update("pf_files", f["id"], {"label": req.body["label"] or ""})
    return project(f["project_id"])


@route("POST", r"/api/pf/files/(?P<id>\d+)/relink")
def file_relink(req):
    """Points a linked file at its new place. The content is compared with what the versions approved."""
    f = need(db.one("SELECT * FROM pf_files WHERE id=?", (int(req.params["id"]),)), "File")
    if f["mode"] != "linked":
        raise HttpError(400, "Only linked files can be relinked")
    path = os.path.expanduser((req.body.get("path") or "").strip())
    if not os.path.isfile(path):
        raise HttpError(400, "No file at this path")
    if os.path.splitext(path)[1].lower().lstrip(".") != f["ext"]:
        raise HttpError(400, f"The new file must also be a .{f['ext']} file")
    db.update("pf_files", f["id"], {"path": path, "filename": os.path.basename(path), "size": -1})   # forces a hash
    for v in db.q("SELECT id FROM pf_versions WHERE file_id=? AND deleted_at IS NULL", (f["id"],)):
        event(v["id"], "relinked", {"from": f["path"], "to": path})
    nf = check_file(db.one("SELECT * FROM pf_files WHERE id=?", (f["id"],)))
    return {"project": project(f["project_id"]), "same_content": nf["sha256"] == f["sha256"]}


@route("POST", "/api/pf/files/check")
def files_check(req):
    """Checks every file (availability, changes). Cheap unless size or date changed."""
    n = changed = missing = 0
    for f in db.q("SELECT * FROM pf_files WHERE deleted_at IS NULL"):
        before = f["sha256"]
        nf = check_file(f)
        n += 1
        changed += nf["sha256"] != before
        missing += not nf["available"]
    return {"checked": n, "changed": changed, "missing": missing}


@route("DELETE", r"/api/pf/files/(?P<id>\d+)")
def file_delete(req):
    f = need(db.one("SELECT * FROM pf_files WHERE id=?", (int(req.params["id"]),)), "File")
    uses = db.q("SELECT id, name FROM pf_versions WHERE file_id=? AND deleted_at IS NULL", (f["id"],))
    if uses and req.query.get("confirm") != "1":
        raise HttpError(409, "Versions use this file: " + ", ".join(u["name"] for u in uses) + ". Remove anyway?", {"versions": uses})
    db.update("pf_files", f["id"], {"deleted_at": db.now()})
    return project(f["project_id"])


# ------------------------------------------------------------------ versions

def _pages(pages, f):
    if pages in (None, "all"):
        return None
    out = []
    for item in pages:
        pg = int(item["page"] if isinstance(item, dict) else item)
        rot = int(item.get("rotate", 0)) if isinstance(item, dict) else 0
        if f and f["page_count"] is not None and not 0 <= pg < f["page_count"]:
            raise HttpError(400, f"Page {pg + 1} does not exist (the file has {f['page_count']} pages)")
        if rot not in (0, 90, 180, 270):
            raise HttpError(400, "Rotation is 0, 90, 180 or 270")
        entry = {"page": pg, "rotate": rot}
        if isinstance(item, dict) and item.get("split") in ("left", "right"):
            entry["split"] = item["split"]          # one half of a spread page, chosen explicitly
        if isinstance(item, dict) and item.get("masks") is not None:
            entry["masks"] = check_masks(item["masks"])
        out.append(entry)
    return out


def check_masks(masks):
    """Boxes that cover something printed in a source page (a page number): mm from the page's top left.
    [{x, y, w, h, color: "auto" | "#RRGGBB", enabled}]. The source file is never changed."""
    out = []
    for m in masks or []:
        try:
            x, y, w, h = (float(m[k]) for k in ("x", "y", "w", "h"))
        except (KeyError, TypeError, ValueError):
            raise HttpError(400, "A mask needs x, y, w and h in mm")
        if not (0 < w <= 200 and 0 < h <= 100 and -5 <= x <= 2000 and -5 <= y <= 2000):
            raise HttpError(400, "A mask is at most 200 x 100 mm and lies on the page")
        color = m.get("color") or "auto"
        if color != "auto" and not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
            raise HttpError(400, "A mask colour is 'auto' or #RRGGBB")
        out.append({"x": round(x, 2), "y": round(y, 2), "w": round(w, 2), "h": round(h, 2), "color": color,
                    "enabled": m.get("enabled", True) is not False})
    return out


def number_candidates(path):
    """Digits near the top and bottom edges of every page. A number at the same place on three or more pages is
    'likely' a printed page number; the rest (years, labels in drawings) are only 'possible'. Nothing is covered
    without the person choosing it."""
    from . import pftool
    pages = pftool.call("numbers", {"pdf": path, "strip_mm": 25})["pages"]
    spots = {}
    for i, cands in enumerate(pages):
        for c in cands:
            key = (round(c["rect"][0] / 3), round(c["rect"][1] / 3))
            spots.setdefault(key, set()).add(i)
    out = []
    for i, cands in enumerate(pages):
        row = []
        for c in cands:
            key = (round(c["rect"][0] / 3), round(c["rect"][1] / 3))
            x, y, w, h = c["rect"]
            row.append({"text": c["text"], "line": c["line"][-80:], "likely": len(spots[key]) >= 3,
                        "rect": [round(x, 2), round(y, 2), round(w, 2), round(h, 2)],
                        # the suggested box: the digits only, with a small margin (never the footer text beside them)
                        "suggest": {"x": round(x - 1.0, 2), "y": round(y - 1.0, 2), "w": round(w + 2.0, 2), "h": round(h + 2.0, 2), "color": "auto"}})
        out.append(row)
    return out


def mask_warnings(path, page, masks):
    """A box over a plain area disappears; over an image or drawing it shows as a box. Measured, never guessed."""
    from . import pftool
    live = [m for m in masks if m.get("enabled", True)]
    if not live:
        return []
    rings = []
    for m in live:      # the outline just outside the box: what the box must blend into
        x, y, w, h = m["x"], m["y"], m["w"], m["h"]
        rings += [[x - 1, y - 1, w + 2, 1], [x - 1, y + h, w + 2, 1], [x - 1, y, 1, h], [x + w, y, 1, h]]
    tones = pftool.call("tones", {"pdf": path, "dpi": 72, "items": [{"page": page, "rects": rings}]})["items"][0]
    out = []
    for k, m in enumerate(live):
        t = tones[k * 4:(k + 1) * 4]
        lo, hi = min(x["l10"] for x in t), max(x["l90"] for x in t)
        if hi - lo > 0.12:
            out.append({"page": page, "mask": k, "message": f"Page {page + 1}: the area around this box is not plain (image or drawing); "
                        "the box will show. Make it smaller, move it, or leave this page without a mask."})
    return out


@route("GET", r"/api/pf/versions/(?P<id>\d+)/numbers")
def version_numbers(req):
    v = need(db.one("SELECT * FROM pf_versions WHERE id=?", (int(req.params["id"]),)), "Version")
    path = approved_path(v)
    if not path or not path.lower().endswith(".pdf"):
        raise HttpError(400, "Printed numbers can only be found in a PDF version")
    return {"pages": number_candidates(path)}


def _version_page_list(v, f):
    cur = json.loads(v["pages"] or "null")
    if cur is None:
        cur = [{"page": i, "rotate": 0} for i in range((f["page_count"] if f else 0) or 0)]
    return cur


@route("POST", r"/api/pf/versions/(?P<id>\d+)/masks")
def version_masks(req):
    """Sets the masks of some or all pages of a version (reusable in every portfolio that uses it). Body:
    {pages: [0-based] | "all", masks: [...], mode: "replace" | "add"}. The previous state is kept for undo."""
    v = need(db.one("SELECT * FROM pf_versions WHERE id=? AND deleted_at IS NULL", (int(req.params["id"]),)), "Version")
    f = db.one("SELECT * FROM pf_files WHERE id=?", (v["file_id"],)) if v["file_id"] else None
    b = req.body
    masks = check_masks(b.get("masks") or [])
    cur = _version_page_list(v, f)
    want = None if b.get("pages") in (None, "all") else {int(x) for x in b["pages"]}
    warnings = []
    path = approved_path(v)
    for e in cur:
        if want is not None and e["page"] not in want:
            continue
        e["masks"] = (e.get("masks") or []) + masks if b.get("mode") == "add" else masks
        if not e["masks"]:
            e.pop("masks")
        if path and masks:
            warnings += mask_warnings(path, e["page"], masks)
    event(v["id"], "masks", {"before": json.loads(v["pages"] or "null"), "pages": b.get("pages"), "count": len(masks)})
    db.update("pf_versions", v["id"], {"pages": json.dumps(cur), "updated_at": db.now()})
    return {"project": project(v["project_id"]), "warnings": warnings}


@route("POST", r"/api/pf/versions/(?P<id>\d+)/masks/undo")
def version_masks_undo(req):
    v = need(db.one("SELECT * FROM pf_versions WHERE id=?", (int(req.params["id"]),)), "Version")
    ev = db.one("SELECT * FROM pf_version_events WHERE version_id=? AND event='masks' ORDER BY id DESC LIMIT 1", (v["id"],))
    if not ev:
        raise HttpError(400, "Nothing to undo")
    before = json.loads(ev["detail"] or "{}").get("before")
    db.update("pf_versions", v["id"], {"pages": json.dumps(before), "updated_at": db.now()})
    db.run("DELETE FROM pf_version_events WHERE id=?", (ev["id"],))
    return {"project": project(v["project_id"])}


@route("GET", r"/api/pf/versions/(?P<id>\d+)/mask-preview")
def version_mask_preview(req):
    """One page of the version with its masks (or the masks given in ?masks=, before they are saved), as PNG."""
    import tempfile
    from . import pftool
    v = need(db.one("SELECT * FROM pf_versions WHERE id=?", (int(req.params["id"]),)), "Version")
    f = db.one("SELECT * FROM pf_files WHERE id=?", (v["file_id"],)) if v["file_id"] else None
    path = need(approved_path(v), "Approved file")
    page = int(req.query.get("page") or 0)
    if req.query.get("masks"):
        masks = check_masks(json.loads(req.query["masks"]))
    else:
        masks = next((e.get("masks") or [] for e in _version_page_list(v, f) if e["page"] == page), [])
    sizes = json.loads(f["page_sizes"] or "[]") if f else []
    if page >= len(sizes):
        raise HttpError(400, "No such page")
    w, h = sizes[page][0], sizes[page][1]
    ops = [{"op": "pdfpage", "path": path, "page": page, "x": 0, "y": 0, "w": w, "h": h}]
    live = [m for m in masks if m.get("enabled", True)]
    colors = mask_colors(path, page, live)
    ops += [{"op": "rect", "x": m["x"], "y": m["y"], "w": m["w"], "h": m["h"], "fill": c} for m, c in zip(live, colors)]
    with tempfile.TemporaryDirectory() as tmp:
        pdf, png = os.path.join(tmp, "p.pdf"), os.path.join(tmp, "p.png")
        pftool.overlay(pdf, [{"w_mm": w, "h_mm": h, "ops": ops}])
        pftool.call("render", {"pdf": pdf, "page": 0, "dpi": float(req.query.get("dpi") or 60), "out": png})
        data = open(png, "rb").read()
    return Response(data, ctype="image/png", headers={"Cache-Control": "no-store"})


def mask_colors(path, page, masks):
    """'auto': the colour of the page along the box's edge (median), else the colour chosen."""
    from . import pftool
    auto = [m for m in masks if (m.get("color") or "auto") == "auto"]
    got = iter(pftool.call("sample", {"pdf": path, "page": page, "rects": [[m["x"], m["y"], m["w"], m["h"]] for m in auto]})["colors"]) if auto else iter(())
    return [next(got) if (m.get("color") or "auto") == "auto" else m["color"] for m in masks]


def _version_create(pid, b):
    f = None
    if b.get("file_id"):
        f = need(db.one("SELECT * FROM pf_files WHERE id=? AND project_id=? AND deleted_at IS NULL", (b["file_id"], pid)), "File")
        f = check_file(f)
    name = (b.get("name") or "").strip()
    if not name:
        raise HttpError(400, "A version needs a name")
    t = db.now()
    vid = db.insert("pf_versions", {"project_id": pid, "name": name, "file_id": f["id"] if f else None,
                                    "pages": json.dumps(_pages(b.get("pages"), f)), "approved_sha256": f["sha256"] if f else None,
                                    "approved_at": t if f else None, "state": "ok", "notes": b.get("notes") or "",
                                    "sort": db.val("SELECT COALESCE(MAX(sort),0)+1 FROM pf_versions WHERE project_id=?", (pid,)),
                                    "created_at": t, "updated_at": t})
    event(vid, "created", {"file": f["filename"] if f else None, "sha256": f["sha256"] if f else None})
    if f:
        keep_approved(abs_path(f), f["sha256"], f["ext"])
    db.update("pf_projects", pid, {"updated_at": t})
    return vid


@route("POST", r"/api/pf/projects/(?P<id>\d+)/versions")
def version_create(req):
    pid = int(req.params["id"])
    _version_create(pid, req.body)
    return project(pid)


@route("PATCH", r"/api/pf/versions/(?P<id>\d+)")
def version_patch(req):
    v = need(db.one("SELECT * FROM pf_versions WHERE id=?", (int(req.params["id"]),)), "Version")
    b, d = req.body, {}
    f = db.one("SELECT * FROM pf_files WHERE id=?", (v["file_id"],)) if v["file_id"] else None
    if "name" in b:
        if not (b["name"] or "").strip():
            raise HttpError(400, "A version needs a name")
        d["name"] = b["name"].strip()
        event(v["id"], "renamed", {"from": v["name"], "to": d["name"]})
    if "notes" in b:
        d["notes"] = b["notes"] or ""
    if "file_id" in b and b["file_id"] != v["file_id"]:
        f = need(db.one("SELECT * FROM pf_files WHERE id=? AND project_id=? AND deleted_at IS NULL", (b["file_id"], v["project_id"])), "File")
        f = check_file(f)
        d.update(file_id=f["id"], approved_sha256=f["sha256"], approved_at=db.now(), state="ok", pages="null")
        keep_approved(abs_path(f), f["sha256"], f["ext"])
        event(v["id"], "file", {"file": f["filename"], "sha256": f["sha256"]})
    if "pages" in b:
        d["pages"] = json.dumps(_pages(b["pages"], f))
        event(v["id"], "pages", {"pages": json.loads(d["pages"])})
    if d:
        d["updated_at"] = db.now()
        db.update("pf_versions", v["id"], d)
    return project(v["project_id"])


@route("POST", r"/api/pf/versions/(?P<id>\d+)/accept")
def version_accept(req):
    """The user reviewed the changed file and adopts its current content for this version."""
    v = need(db.one("SELECT * FROM pf_versions WHERE id=?", (int(req.params["id"]),)), "Version")
    f = check_file(need(db.one("SELECT * FROM pf_files WHERE id=?", (v["file_id"],)), "File"))
    if not f["available"]:
        raise HttpError(409, "The file is missing; relink it first")
    pages = json.loads(v["pages"] or "null")
    if pages and f["page_count"] is not None and any(p["page"] >= f["page_count"] for p in pages):
        raise HttpError(409, f"The new file has only {f['page_count']} pages; the page selection of this version no longer fits. Change the selection first.")
    db.update("pf_versions", v["id"], {"approved_sha256": f["sha256"], "approved_at": db.now(), "state": "ok", "updated_at": db.now()})
    keep_approved(abs_path(f), f["sha256"], f["ext"])
    event(v["id"], "accepted", {"from": v["approved_sha256"], "to": f["sha256"]})
    return project(v["project_id"])


@route("POST", r"/api/pf/versions/(?P<id>\d+)/keep")
def version_keep(req):
    """The user keeps the previously approved content (used from the kept copy)."""
    v = need(db.one("SELECT * FROM pf_versions WHERE id=?", (int(req.params["id"]),)), "Version")
    if not approved_path(v):
        raise HttpError(409, "No copy of the approved content exists, so it cannot be kept. Accept the new file or choose another.")
    db.update("pf_versions", v["id"], {"state": "kept", "updated_at": db.now()})
    event(v["id"], "kept_previous", {"sha256": v["approved_sha256"]})
    return project(v["project_id"])


@route("GET", r"/api/pf/versions/(?P<id>\d+)/history")
def version_history(req):
    rows = db.q("SELECT * FROM pf_version_events WHERE version_id=? ORDER BY id DESC", (int(req.params["id"]),))
    for r in rows:
        r["detail"] = json.loads(r["detail"])
    return rows


@route("DELETE", r"/api/pf/versions/(?P<id>\d+)")
def version_delete(req):
    v = need(db.one("SELECT * FROM pf_versions WHERE id=?", (int(req.params["id"]),)), "Version")
    try:
        uses = db.q("SELECT DISTINCT pp.name FROM pf_items i JOIN pf_portfolios pp ON pp.id=i.portfolio_id WHERE i.version_id=? AND pp.deleted_at IS NULL", (v["id"],))
    except Exception:
        uses = []
    if uses and req.query.get("confirm") != "1":
        raise HttpError(409, "Portfolios use this version: " + ", ".join(u["name"] for u in uses) + ". Delete anyway?")
    db.update("pf_versions", v["id"], {"deleted_at": db.now()})
    return project(v["project_id"])


# ------------------------------------------------------------------ spreadsheet import, preview first

def _norm_sheet_row(rec):
    """Spreadsheet row (dict by header) -> project fields. Blank and Pending become empty."""
    def val(k):
        v = (rec.get(k) or "").strip()
        return "" if v.lower() == "pending" else v
    out = {"atlas_id": (rec.get("ID") or "").strip(), "name": (rec.get("Project name") or "").strip()}
    sy, ey = val("Start year"), val("End year")
    out["start_year"] = int(sy) if sy.isdigit() else None
    out["ongoing"] = 1 if ey.lower() == "present" else 0
    out["end_year"] = int(ey) if ey.isdigit() else (out["start_year"] if not out["ongoing"] else None)
    out["context"], out["context2"] = val("Primary context"), val("Secondary context")
    c = val("IND / TEAM").upper()
    out["contribution"] = c if c in ("IND", "TEAM") else ""
    out["leadership"] = val("Contribution detail")
    out["work_type"], out["typology"], out["organization"] = val("Work type"), val("Typology"), val("Organization")
    fe = (rec.get("Featured") or "").strip().lower()
    out["featured"] = fe if fe in ("yes", "no") else "pending"
    out["source_ref"] = (rec.get("Portfolio page") or "").strip()
    return out


def read_sheet(path, sheet=None):
    path = os.path.expanduser(path or "")
    if not os.path.isfile(path):
        raise HttpError(400, "No spreadsheet at this path")
    ext = os.path.splitext(path)[1].lower()
    if ext == ".xlsx":
        book = xlsx.read(path)
        rows = book.get(sheet or "Projects") or next(iter(book.values()))
    elif ext == ".csv":
        with open(path, newline="", encoding="utf-8-sig") as fh:
            rows = [r for r in csv.reader(fh)]
    else:
        raise HttpError(400, "Choose an .xlsx or .csv file")
    if not rows or "ID" not in rows[0] or "Project name" not in rows[0]:
        raise HttpError(400, "The first row must contain the columns 'ID' and 'Project name' (Project Atlas layout)")
    head = rows[0]
    recs = []
    for r in rows[1:]:
        if not any((x or "").strip() for x in r):
            continue
        rec = dict(zip(head, r + [""] * (len(head) - len(r))))
        if not (rec.get("ID") or "").strip():
            continue
        recs.append(_norm_sheet_row(rec))
    return recs, sha256(path)


def preview(path, sheet=None):
    recs, digest = read_sheet(path, sheet)
    seen, items = set(), []
    for r in recs:
        if r["atlas_id"] in seen:
            items.append({"atlas_id": r["atlas_id"], "name": r["name"], "action": "error", "message": "ID appears twice in the spreadsheet"})
            continue
        seen.add(r["atlas_id"])
        if not re.fullmatch(r"P\d+", r["atlas_id"]) or not r["name"]:
            items.append({"atlas_id": r["atlas_id"], "name": r["name"], "action": "error", "message": "Needs an ID like P12 and a project name"})
            continue
        p = db.one("SELECT * FROM pf_projects WHERE atlas_id=?", (r["atlas_id"],))
        if not p:
            items.append({"atlas_id": r["atlas_id"], "name": r["name"], "action": "add", "values": r})
            continue
        p = _row(p)
        changes = []
        for k in SYNC_FIELDS:
            new, old = r[k], p[k]
            if (new or None) == (old or None) or (new in ("", None) and old in ("", None)):
                continue
            edited_here = p["meta_source"].get(k) == "manual"
            sheet_changed = (p["imported"].get(k) or None) != (new or None)
            changes.append({"field": k, "app": old, "sheet": new,
                            "conflict": edited_here and sheet_changed,     # both sides changed since the last import
                            "kept_edit": edited_here and not sheet_changed})  # only the app was edited: keep it
        action = ("deleted_in_app" if p["deleted_at"] else "update" if any(not c["kept_edit"] for c in changes)
                  else "kept_edits" if changes else "same")
        items.append({"atlas_id": r["atlas_id"], "name": r["name"], "action": action, "changes": changes, "id": p["id"]})
    in_sheet = {r["atlas_id"] for r in recs}
    for p in db.q("SELECT id, atlas_id, name FROM pf_projects WHERE deleted_at IS NULL ORDER BY atlas_id"):
        if p["atlas_id"] not in in_sheet:
            items.append({"atlas_id": p["atlas_id"], "name": p["name"], "action": "not_in_sheet", "id": p["id"],
                          "message": "Kept: the application never deletes a project because the spreadsheet no longer lists it"})
    summary = {}
    for it in items:
        summary[it["action"]] = summary.get(it["action"], 0) + 1
    summary["conflicts"] = sum(1 for it in items for c in it.get("changes", []) if c["conflict"])
    return {"path": path, "sha256": digest, "rows": len(recs), "items": items, "summary": summary}


@route("POST", "/api/pf/import/preview")
def import_preview(req):
    s = settings()
    return preview(req.body.get("path") or s["workbook"], req.body.get("sheet") or s["sheet"])


@route("POST", "/api/pf/import/apply")
def import_apply(req):
    """Applies a preview. Adds new projects; updates changed fields that were not edited in the application.
    A field edited in the application (a conflict, or an edit the spreadsheet does not know) takes the spreadsheet
    value only when it is named in `take_sheet`.
    Refuses if the spreadsheet changed since the preview."""
    s = settings()
    path = req.body.get("path") or s["workbook"]
    pv = preview(path, req.body.get("sheet") or s["sheet"])
    if pv["sha256"] != req.body.get("sha256"):
        raise HttpError(409, "The spreadsheet changed since the preview. Look at the new preview first.")
    take = {(t["atlas_id"], t["field"]) for t in req.body.get("take_sheet", [])}
    recs = {r["atlas_id"]: r for r in read_sheet(path, req.body.get("sheet") or s["sheet"])[0]}
    added = updated = skipped = 0
    log = []
    t = db.now()
    with db.write_lock:
        c = db.conn()
        c.execute("BEGIN IMMEDIATE")
        try:
            for it in pv["items"]:
                r = recs.get(it["atlas_id"])
                if it["action"] == "add":
                    d = {k: r[k] for k in SYNC_FIELDS}
                    d.update(atlas_id=r["atlas_id"], created_at=t, updated_at=t,
                             meta_source=json.dumps({k: "import" for k in SYNC_FIELDS}), imported=json.dumps({k: r[k] for k in SYNC_FIELDS}))
                    db.insert("pf_projects", d)
                    _id_floor(r["atlas_id"])
                    added += 1
                    log.append({"atlas_id": r["atlas_id"], "action": "added"})
                elif it["action"] in ("update", "kept_edits"):
                    p = _row(db.one("SELECT * FROM pf_projects WHERE atlas_id=?", (r["atlas_id"],)))
                    d, src, done = {}, p["meta_source"], []
                    for ch in it["changes"]:
                        k = ch["field"]
                        if (ch["kept_edit"] or ch["conflict"]) and (r["atlas_id"], k) not in take:
                            skipped += 1
                            continue
                        d[k] = r[k]
                        src[k] = "import"
                        done.append(k)
                    imported = {k: r[k] for k in SYNC_FIELDS}
                    d.update(meta_source=json.dumps(src), imported=json.dumps(imported), updated_at=t)
                    db.update("pf_projects", p["id"], d)
                    updated += 1 if done else 0
                    log.append({"atlas_id": r["atlas_id"], "action": "updated", "fields": done})
                elif it["action"] == "same":
                    p = db.one("SELECT id FROM pf_projects WHERE atlas_id=?", (r["atlas_id"],))
                    db.update("pf_projects", p["id"], {"imported": json.dumps({k: r[k] for k in SYNC_FIELDS})})
            db.insert("pf_sync_log", {"ts": t, "path": path, "sha256": pv["sha256"], "added": added, "updated": updated,
                                      "skipped": skipped, "detail": json.dumps(log)})
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise
    return {"added": added, "updated": updated, "skipped": skipped, "total": db.val("SELECT COUNT(*) FROM pf_projects WHERE deleted_at IS NULL")}


@route("GET", "/api/pf/import/log")
def import_log(req):
    return db.q("SELECT id, ts, path, added, updated, skipped FROM pf_sync_log ORDER BY id DESC LIMIT 50")


EXPORT_COLS = [("ID", "atlas_id"), ("Project name", "name"), ("Start year", "start_year"), ("End year", "end_year"),
               ("Primary context", "context"), ("Secondary context", "context2"), ("Work type", "work_type"),
               ("Typology", "typology"), ("IND / TEAM", "contribution"), ("Contribution detail", "leadership"),
               ("Organization", "organization"), ("Featured", "featured"), ("Status", "status"), ("Tags", "tags"),
               ("Description", "description"), ("Notes", "notes"), ("Files", "n_files"), ("Versions", "n_versions")]


def _export_rows():
    rows = projects(type("R", (), {"query": {"sort": "year"}})())["items"]
    out = [[h for h, _ in EXPORT_COLS]]
    for p in rows:
        line = []
        for _, k in EXPORT_COLS:
            v = p.get(k)
            if k == "end_year" and p["ongoing"]:
                v = "Present"
            elif k == "featured":
                v = {"yes": "Yes", "no": "No"}.get(v, "Pending")
            elif k == "tags":
                v = ", ".join(v)
            line.append("" if v is None else v)
        out.append(line)
    return out


@route("GET", "/api/pf/projects/export.csv")
def export_csv(req):
    buf = io.StringIO()
    csv.writer(buf).writerows(_export_rows())
    return Response(buf.getvalue().encode("utf-8-sig"), ctype="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="portfolio-projects.csv"'})


@route("GET", "/api/pf/projects/export.xlsx")
def export_xlsx(req):
    data = xlsx.write([("Projects", _export_rows())])
    return Response(data, ctype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="portfolio-projects.xlsx"'})


# ------------------------------------------------------------------ dashboard and trash

@route("GET", "/api/pf/dashboard")
def dashboard(req):
    for f in db.q("SELECT * FROM pf_files WHERE deleted_at IS NULL"):
        check_file(f)
    live = "deleted_at IS NULL"
    with_files = db.val(f"SELECT COUNT(*) FROM pf_projects p WHERE p.{live} AND EXISTS (SELECT 1 FROM pf_files f WHERE f.project_id=p.id AND f.deleted_at IS NULL)")
    total = db.val(f"SELECT COUNT(*) FROM pf_projects WHERE {live}")
    try:
        portfolios = db.val("SELECT COUNT(*) FROM pf_portfolios WHERE deleted_at IS NULL")
        recent_portfolios = db.q("SELECT id, name, updated_at FROM pf_portfolios WHERE deleted_at IS NULL ORDER BY updated_at DESC LIMIT 6")
        exports = db.q("SELECT id, created_at, kind, size, path FROM pf_exports ORDER BY id DESC LIMIT 6")
    except Exception:
        portfolios, recent_portfolios, exports = 0, [], []
    return {
        "total": total, "with_files": with_files, "without_files": total - with_files,
        "missing_metadata": db.val(f"SELECT COUNT(*) FROM pf_projects p WHERE p.{live} AND ({missing_sql()})"),
        "portfolios": portfolios, "recent_portfolios": recent_portfolios, "recent_exports": exports,
        "changed_versions": db.q("""SELECT v.id, v.name, v.state, p.id AS project_id, p.atlas_id, p.name AS project FROM pf_versions v
            JOIN pf_projects p ON p.id=v.project_id WHERE v.deleted_at IS NULL AND p.deleted_at IS NULL AND v.state IN ('changed','missing')"""),
        "broken_files": db.q("""SELECT f.id, f.filename, f.path, p.id AS project_id, p.atlas_id, p.name AS project FROM pf_files f
            JOIN pf_projects p ON p.id=f.project_id WHERE f.deleted_at IS NULL AND p.deleted_at IS NULL AND f.available=0"""),
        "recent_projects": db.q(f"SELECT id, atlas_id, name, updated_at FROM pf_projects WHERE {live} ORDER BY updated_at DESC LIMIT 8"),
        "last_import": db.one("SELECT ts, path, added, updated, skipped FROM pf_sync_log ORDER BY id DESC LIMIT 1"),
    }


TRASH = {"project": "pf_projects", "file": "pf_files", "version": "pf_versions", "portfolio": "pf_portfolios",
         "cover": "pf_covers", "extra": "pf_extra_pages", "export": "pf_exports"}


@route("GET", "/api/pf/trash")
def trash(req):
    return {
        "project": db.q("SELECT id, atlas_id, name, deleted_at FROM pf_projects WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC"),
        "file": db.q("""SELECT f.id, f.filename, f.mode, f.path, f.deleted_at, p.atlas_id, p.name AS project FROM pf_files f
            JOIN pf_projects p ON p.id=f.project_id WHERE f.deleted_at IS NOT NULL ORDER BY f.deleted_at DESC"""),
        "version": db.q("""SELECT v.id, v.name, v.deleted_at, p.atlas_id, p.name AS project FROM pf_versions v
            JOIN pf_projects p ON p.id=v.project_id WHERE v.deleted_at IS NOT NULL ORDER BY v.deleted_at DESC"""),
        "portfolio": db.q("SELECT id, name, is_template, deleted_at FROM pf_portfolios WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC"),
        "cover": db.q("SELECT id, name, kind, deleted_at FROM pf_covers WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC"),
        "extra": db.q("SELECT id, name, version_label, kind, deleted_at FROM pf_extra_pages WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC"),
        "export": db.q("SELECT id, kind, path, created_at, deleted_at FROM pf_exports WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC"),
    }


@route("POST", r"/api/pf/trash/(?P<kind>project|file|version|portfolio|cover|extra|export)/(?P<id>\d+)/restore")
def trash_restore(req):
    kind, rid = req.params["kind"], int(req.params["id"])
    need(db.one(f"SELECT id FROM {TRASH[kind]} WHERE id=? AND deleted_at IS NOT NULL", (rid,)), "Item in the trash")
    db.update(TRASH[kind], rid, {"deleted_at": None})
    return {"ok": True}


def _managed_unused(f):
    return f["mode"] == "managed" and not db.val("SELECT COUNT(*) FROM pf_files WHERE mode='managed' AND path=? AND id!=?", (f["path"], f["id"]))


@route("DELETE", r"/api/pf/trash/(?P<kind>project|file|version|portfolio|cover|extra|export)/(?P<id>\d+)")
def trash_purge(req):
    """Permanent deletion. Linked originals are never touched. A managed copy is removed only when no other
    record uses it, and only with confirm=1 (the interface asks first)."""
    kind, rid = req.params["kind"], int(req.params["id"])
    row = need(db.one(f"SELECT * FROM {TRASH[kind]} WHERE id=? AND deleted_at IS NOT NULL", (rid,)), "Item in the trash")
    files = []
    if kind == "project":
        files = db.q("SELECT * FROM pf_files WHERE project_id=?", (rid,))
    elif kind == "file":
        files = [row]
    to_remove = [f for f in files if _managed_unused(f)]
    if to_remove and req.query.get("confirm") != "1":
        raise HttpError(409, f"{len(to_remove)} copied file(s) in Portfolio Studio storage will be deleted for good. Confirm?",
                        {"files": [f["filename"] for f in to_remove]})
    if kind in ("portfolio", "cover", "extra", "export"):
        if kind == "cover" and db.val("SELECT COUNT(*) FROM pf_items i JOIN pf_portfolios p ON p.id=i.portfolio_id WHERE i.kind IN ('cover_front','cover_back') AND i.ref_id=? AND p.deleted_at IS NULL", (rid,)):
            raise HttpError(409, "A portfolio still uses this cover")
        if kind == "extra" and db.val("SELECT COUNT(*) FROM pf_items i JOIN pf_portfolios p ON p.id=i.portfolio_id WHERE i.kind='extra' AND i.ref_id=? AND p.deleted_at IS NULL", (rid,)):
            raise HttpError(409, "A portfolio still uses this page")
        if kind == "export" and req.query.get("confirm") != "1":
            raise HttpError(409, "The exported file will be deleted from Portfolio Studio storage. Confirm?", {"files": [row["path"]]})
        if kind == "export" and row["path"].startswith(store()) and os.path.isfile(row["path"]):
            os.remove(row["path"])
        db.run(f"DELETE FROM {TRASH[kind]} WHERE id=?", (rid,))
        if kind == "export":
            # the export's own folder (manifest, InDesign package with its Links copies) goes with its last record
            folder = os.path.dirname(row["path"])
            exp = os.path.realpath(store("exports"))
            if (os.path.realpath(folder).startswith(exp + os.sep) and os.path.isdir(folder)
                    and not db.val("SELECT COUNT(*) FROM pf_exports WHERE path LIKE ?", (folder.rstrip("/") + "/%",))):
                shutil.rmtree(folder, ignore_errors=True)
        return {"ok": True, "removed_copies": [row["path"]] if kind == "export" else []}
    if kind == "project":
        _id_floor(row["atlas_id"])
        db.run("DELETE FROM pf_projects WHERE id=?", (rid,))
    elif kind == "file":
        db.run("UPDATE pf_versions SET file_id=NULL WHERE file_id=?", (rid,))
        db.run("DELETE FROM pf_files WHERE id=?", (rid,))
    else:
        db.run("DELETE FROM pf_versions WHERE id=?", (rid,))
    removed = []
    for f in to_remove:
        p = os.path.join(store("managed"), f["path"])
        if os.path.isfile(p):
            os.remove(p)
            removed.append(f["filename"])
    return {"ok": True, "removed_copies": removed}
