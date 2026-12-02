"""Portfolio Library: one OneDrive folder that holds the publishing PDFs Portfolio Studio uses.

    <OneDrive Personal>/Portfolio Library/
        01 — Projects/<ID> <project name>/      verified project PDFs, one canonical copy each
        02 — Covers/Front Covers, Back Covers
        03 — Additional Pages/CV and Resume, Introduction, Research, Dividers
        04 — Content Templates
        05 — Portfolio Exports
        06 — Pending Review/<ID> <project name>/ PDFs not (yet) verified

Rules
- The library is the only permanent home of a PDF made by Portfolio Studio. No copy in the project's own folder, no
  approved copy in Data/Portfolio Studio/approved (snapshots only when the user asks, or when they turned them on).
- Copies are checked by SHA-256 before a record is pointed at them. A file is never overwritten: a taken name gets
  the next free version number. Identical content is stored once and shared.
- Nothing outside the library is ever deleted, moved or renamed here. What became redundant is listed in a cleanup
  manifest; only application files inside Data/Portfolio Studio/ can be removed, and only after the user approves.
- The user may overwrite a library PDF with the same name (Illustrator, Save As, Adobe PDF). The watcher sees the new
  content (path, date, SHA-256); the version shows "changed" until they approve it, unless the file matches a trusted
  name or folder they set for automatic approval.
- A library that is not reachable (OneDrive or the drive away, files online only) is a warning, never a deletion.
- Offline only: the locally synchronised OneDrive folder is read like any folder. No OneDrive API.
"""
import json
import os
import re
import shutil
import threading
import time

from . import db
from .api import _open, need
from .indexer import sha256
from .web import HttpError, route

DASH = " — "
PROJECTS = "01" + DASH + "Projects"
COVERS = "02" + DASH + "Covers"
PAGES = "03" + DASH + "Additional Pages"
TEMPLATES = "04" + DASH + "Content Templates"
EXPORTS = "05" + DASH + "Portfolio Exports"
PENDING = "06" + DASH + "Pending Review"
STRUCTURE = [PROJECTS, COVERS, COVERS + "/Front Covers", COVERS + "/Back Covers", PAGES, PAGES + "/CV and Resume",
             PAGES + "/Introduction", PAGES + "/Research", PAGES + "/Dividers", TEMPLATES, EXPORTS, PENDING]
PAGE_DIRS = {"cv": "CV and Resume", "resume": "CV and Resume", "introduction": "Introduction", "intro": "Introduction",
             "research": "Research", "divider": "Dividers", "dividers": "Dividers"}
SF_DATALESS = 0x40000000          # macOS: the file is online only (OneDrive Files On-Demand); reading it downloads it
APPROVED = {"verified", "approved"}


# ------------------------------------------------------------------ settings and places

def _onedrive_guess():
    """The user's OneDrive Personal folder, found from the files Portfolio Studio already links."""
    row = db.one("SELECT path FROM pf_files WHERE path LIKE ? LIMIT 1", ("%/OneDrive-Personal/%",))
    if row:
        return row["path"][:row["path"].index("/OneDrive-Personal/") + len("/OneDrive-Personal")]
    return None             # never guessed from the home folder: a test copy must not find the real OneDrive


def settings():
    s = db.get_setting("pf_library", {}) or {}
    if not s.get("root"):
        guess = _onedrive_guess()
        s["root"] = os.environ.get("DR_LIBRARY_ROOT") or (os.path.join(guess, "Portfolio Library") if guess else "")
    s.setdefault("trusted", [])          # names or folders (inside the library) approved automatically
    s.setdefault("snapshots", "off")     # off | used (keep a snapshot of presentations used in a portfolio)
    s.setdefault("exports", "")          # final portfolio exports: "" = 05 — Portfolio Exports in the library
    return s


def export_target():
    """Where a finished portfolio export goes: {folder, where, note}. folder None = keep it in the app's Exports folder.
    Default: 05 — Portfolio Exports in the library; the user can choose another folder. An unreachable folder is a note, never an error."""
    s = settings()
    custom = (s.get("exports") or "").strip()
    if custom:
        if os.path.isdir(custom):
            return {"folder": custom, "where": "chosen", "note": None}
        return {"folder": None, "where": "chosen", "note": f"The chosen export folder is not reachable ({custom}); this export stays in the app's Exports folder."}
    r = s["root"]
    if r and os.path.isdir(r):
        d = os.path.join(r, EXPORTS)
        try:
            os.makedirs(d, exist_ok=True)
            return {"folder": d, "where": "library", "note": None}
        except OSError as e:
            return {"folder": None, "where": "library", "note": f"{EXPORTS} could not be used ({e}); this export stays in the app's Exports folder."}
    return {"folder": None, "where": "library", "note": "The Portfolio Library is not reachable on this Mac; this export stays in the app's Exports folder."}


def root():
    return settings()["root"]


def meta():
    return db.get_setting("pf_library_meta", {}) or {}


def _save_meta(m):
    db.set_setting("pf_library_meta", m)


def safe(name):
    name = re.sub(r"[/:\\]+", "-", name or "").strip()
    name = re.sub(r"\s+", " ", name)
    return name[:90].rstrip(" .") or "Untitled"


def dataless(path):
    try:
        return bool(os.stat(path).st_flags & SF_DATALESS)
    except (OSError, AttributeError):
        return False


def in_library(path):
    r = root()
    return bool(r and path and os.path.realpath(path).startswith(os.path.realpath(r) + os.sep))


def available():
    """Is the library reachable on this Mac? (`volume`: the drive or OneDrive folder is there at all.)"""
    r = root()
    parent = os.path.dirname(r) if r else ""
    out = {"root": r, "exists": bool(r) and os.path.isdir(r), "volume": bool(parent) and os.path.isdir(parent)}
    out["writable"] = out["exists"] and os.access(r, os.W_OK)
    out["online_only"] = 0
    if out["exists"]:
        n = 0
        for d, _, fs in os.walk(r):
            for f in fs:
                if f.lower().endswith(".pdf") and dataless(os.path.join(d, f)):
                    n += 1
        out["online_only"] = n
    out["advice"] = ("In Finder, right-click “Portfolio Library” and choose “Always Keep on This Device”, so every PDF "
                     "stays on this Mac and works offline.")
    return out


def project_dir(atlas_id, pending=False, create=True):
    """`01 — Projects/<ID> <name>` (or the same under Pending Review). An existing folder of the ID is reused."""
    p = need(db.one("SELECT atlas_id, name FROM pf_projects WHERE atlas_id=? AND deleted_at IS NULL", (atlas_id,)), "Project")
    base = os.path.join(root(), PENDING if pending else PROJECTS)
    if os.path.isdir(base):
        for d in sorted(os.listdir(base)):
            if d == atlas_id or d.startswith(atlas_id + " "):
                return os.path.join(base, d)
    d = os.path.join(base, f"{atlas_id} {safe(p['name'])}")
    if create:
        os.makedirs(d, exist_ok=True)
    return d


def setup():
    """Creates the library folders and one folder per current project (the Atlas as it is in the database now)."""
    r = root()
    if not r:
        raise HttpError(409, "No OneDrive folder was found. Set the library folder first.")
    if not os.path.isdir(os.path.dirname(r)):
        raise HttpError(409, f"The OneDrive folder is not available: {os.path.dirname(r)}")
    made = []
    for sub in [""] + STRUCTURE:
        d = os.path.join(r, sub)
        if not os.path.isdir(d):
            os.makedirs(d)
            made.append(d)
    projects = db.q("SELECT atlas_id FROM pf_projects WHERE deleted_at IS NULL AND status='active' ORDER BY CAST(SUBSTR(atlas_id,2) AS INTEGER)")
    for p in projects:
        d = project_dir(p["atlas_id"], create=False)
        if not os.path.isdir(d):
            os.makedirs(d)
            made.append(d)
    readme = os.path.join(r, "README.txt")
    if not os.path.exists(readme):
        with open(readme, "w", encoding="utf-8") as f:
            f.write(README)
        made.append(readme)
    s = settings()
    s.setdefault("created_at", db.now())
    db.set_setting("pf_library", s)
    return {"root": r, "created": made, "projects": len(projects)}


README = """Portfolio Library (Research Workspace, Portfolio Studio)

This folder holds the PDFs Portfolio Studio publishes from. Each PDF is stored here once; the app points at it.

01 — Projects            one folder per project (Atlas ID and name), verified presentations
02 — Covers              front and back covers
03 — Additional Pages    CV and resume, introduction, research, dividers
04 — Content Templates   approved Content (Project Atlas) pages
05 — Portfolio Exports   finished portfolios
06 — Pending Review      PDFs that are not verified yet

To update a presentation: in Illustrator, File > Save As > Adobe PDF, into the project's folder here. Keeping the
same file name is fine. Portfolio Studio sees the change and asks you to approve it.

Keep this folder on this Mac: in Finder, right-click it and choose "Always Keep on This Device".
"""


# ------------------------------------------------------------------ copying with checks

def _free_name(folder, name, digest):
    """(path, already_there): identical content under this name is reused; else the next free version number."""
    from .pfplace import _free_name as free
    return free(folder, name, digest)


def _copy(src, folder, name=None, digest=None):
    """Copies src into folder (never overwriting). Returns (path, reused)."""
    from .pfplace import _copy_new
    digest = digest or sha256(src)
    os.makedirs(folder, exist_ok=True)
    for f in os.listdir(folder):            # the same content already in this folder under another name
        p = os.path.join(folder, f)
        if f.lower().endswith(".pdf") and os.path.isfile(p) and os.path.getsize(p) == os.path.getsize(src) and sha256(p) == digest:
            return p, True
    dst, there = _free_name(folder, name or os.path.basename(src), digest)
    if not there:
        _copy_new(src, dst)
    if sha256(dst) != digest:
        raise HttpError(500, f"The copy of {os.path.basename(src)} differs from the original; nothing was changed")
    return dst, there


def _repoint(fid, dst, info):
    """Points a file record at its library copy (same content), remembering where it came from."""
    f = db.one("SELECT * FROM pf_files WHERE id=?", (fid,))
    st = os.stat(dst)
    db.update("pf_files", fid, {"path": dst, "mode": "linked", "size": st.st_size, "mtime": st.st_mtime,
                                "origin_path": f["origin_path"] or f["path"], "available": 1, "checked_at": db.now()})
    m = meta()
    m[str(fid)] = {**(m.get(str(fid)) or {}), **info, "from": f["path"], "path": dst, "sha256": f["sha256"], "at": db.now()}
    _save_meta(m)


def _left_behind():
    return db.get_setting("pf_library_left", {}) or {}


def left_behind_paths():
    """Copies made earlier by the app that the library replaced (kept until the user decides). Source scans skip them."""
    out = {e["path"] for e in _left_behind().values()}
    out |= {e["to"] for e in (db.get_setting("pf_placed", {}) or {}).values() if e.get("to")}
    return out


def _note_left(path, digest, why, fid=None):
    lb = _left_behind()
    lb[path] = {"path": path, "sha256": digest, "why": why, "file_id": fid, "at": db.now()}
    db.set_setting("pf_library_left", lb)


# ------------------------------------------------------------------ what each presentation is

def _audit_status():
    out = {}
    a = db.get_setting("pf_audit", {}) or {}
    for aid, P in (a.get("projects") or {}).items():
        for v in P.get("versions") or []:
            if v.get("version_id"):
                out[v["version_id"]] = v.get("status")
    return out


def _approved_jobs():
    return {j["version_id"]: j.get("approved_by") for j in (db.get_setting("pf_prep_jobs", {}) or {}).values()
            if j.get("version_id") and j.get("approved_by")}


def approval(vid, fid=None, audit=None, jobs=None, m=None):
    """approved | pending: verified by the visual audit, approved by the user, or approved later in the library."""
    m = meta() if m is None else m
    e = (m.get(str(fid)) or {}) if fid else {}
    if e.get("approval"):
        return e["approval"]
    audit = _audit_status() if audit is None else audit
    jobs = _approved_jobs() if jobs is None else jobs
    if jobs.get(vid) or audit.get(vid) == "verified":
        return "approved"
    return "pending"


def generated_today():
    """File ids of PDFs made by Portfolio Studio since its library format was introduced: clean PDFs,
    Illustrator exports, and editions registered from an `English Edition` folder made the same day."""
    gen = db.get_setting("pf_generated", {}) or {}
    placed = db.get_setting("pf_placed", {}) or {}
    ids = {int(k) for k in gen} | {int(k) for k in placed}
    for f in db.q("SELECT id, path, created_at FROM pf_files WHERE deleted_at IS NULL AND ext='pdf' AND created_at>=?", ("2026-11-30",)):
        if "/English Edition/PDF/" in f["path"]:
            ids.add(f["id"])
    return ids


def _source_of(fid, gen):
    """(Illustrator file, original project folder) of a generated PDF."""
    g = gen.get(str(fid)) or {}
    ai = next((p.get("path") for p in g.get("parts") or [] if p.get("path")), None)
    if not ai:
        f = db.one("SELECT path FROM pf_files WHERE id=?", (fid,))
        p = (f or {}).get("path") or ""
        if "/English Edition/PDF/" in p:
            cand = os.path.join(p.split("/PDF/")[0], "Illustrator", os.path.splitext(os.path.basename(p))[0] + ".ai")
            ai = cand if os.path.exists(cand) else None
    folder = os.path.dirname(ai) if ai else None
    if folder and "/English Edition/" in folder + "/":
        folder = folder.split("/English Edition")[0]
    return ai, folder


def plan():
    """What the migration would do, without doing it."""
    gen = db.get_setting("pf_generated", {}) or {}
    audit, jobs, m = _audit_status(), _approved_jobs(), meta()
    ids = generated_today()
    rows = db.q("""SELECT v.id vid, v.name vname, v.file_id, p.atlas_id, p.status pstatus, f.path, f.sha256, f.size, f.ext
        FROM pf_versions v JOIN pf_projects p ON p.id=v.project_id JOIN pf_files f ON f.id=v.file_id
        WHERE v.deleted_at IS NULL AND f.deleted_at IS NULL AND p.deleted_at IS NULL AND f.ext='pdf' ORDER BY p.atlas_id, v.id""")
    out = []
    for r in rows:
        if r["file_id"] not in ids:
            continue
        ai, folder = _source_of(r["file_id"], gen)
        st = approval(r["vid"], r["file_id"], audit, jobs, m)
        out.append({**r, "approval": st, "audit": audit.get(r["vid"]), "source_ai": ai, "project_folder": folder,
                    "in_library": in_library(r["path"]), "exists": os.path.isfile(r["path"])})
    return out


def migrate(dry=False):
    """Copies every PDF Portfolio Studio made into the library (verified ones to Projects, the others to Pending
    Review), checks each copy by SHA-256 and points the app at it. The old copies stay where they are and are listed
    in the cleanup manifest."""
    if not available()["exists"]:
        raise HttpError(409, "The Portfolio Library folder is not available. Create it first (or connect OneDrive).")
    items = plan()
    done = []
    for it in items:
        if it["in_library"]:
            continue
        if not it["exists"]:
            done.append({**it, "result": "missing", "why": "the PDF is not on this Mac"})
            continue
        if dataless(it["path"]):
            done.append({**it, "result": "skipped", "why": "online only in OneDrive; download it first"})
            continue
        folder = project_dir(it["atlas_id"], pending=it["approval"] not in APPROVED, create=not dry)
        if dry:
            done.append({**it, "result": "would copy", "to": os.path.join(folder, os.path.basename(it["path"]))})
            continue
        digest = sha256(it["path"])
        if digest != it["sha256"]:
            done.append({**it, "result": "skipped", "why": "the file changed since it was recorded; review it first"})
            continue
        dst, reused = _copy(it["path"], folder, digest=digest)
        old = it["path"]
        _repoint(it["file_id"], dst, {"approval": it["approval"], "source_ai": it["source_ai"],
                                      "project_folder": it["project_folder"], "version_id": it["vid"]})
        _note_left(old, digest, "replaced by the Portfolio Library copy", it["file_id"])
        done.append({**it, "result": "reused" if reused else "copied", "to": dst})
    log = db.get_setting("pf_library_log", []) or []
    if not dry:
        log.append({"at": db.now(), "what": "migrate", "n": sum(1 for d in done if d["result"] in ("copied", "reused"))})
        db.set_setting("pf_library_log", log[-200:])
    return {"items": done, "dry": dry}


def pending_jobs(dry=False):
    """Held clean-PDF jobs (not linked) whose result is not replaced by a verified version: their review PDF goes to
    Pending Review, so the user finds every questionable PDF in one place. The job then points at the library copy."""
    js = db.get_setting("pf_prep_jobs", {}) or {}
    gen = db.get_setting("pf_generated", {}) or {}
    audit = _audit_status()
    verified = set()
    for fid, g in gen.items():
        if g.get("version_id") and audit.get(g["version_id"]) == "verified" and g.get("parts"):
            verified.add((g["parts"][0]["path"], tuple(g["parts"][0]["artboards"])))
    out = []
    for key, j in js.items():
        if j.get("state") != "review" or not j.get("review_pdf"):
            continue
        if (j.get("source"), tuple(j.get("boards") or [])) in verified:
            continue
        src = j["review_pdf"]
        if in_library(src):
            continue
        if not os.path.isfile(src):
            continue
        name = os.path.basename(src)
        if dry:
            out.append({"job": key, "atlas_id": j["atlas_id"], "from": src, "result": "would copy"})
            continue
        dst, reused = _copy(src, project_dir(j["atlas_id"], pending=True))
        j["review_pdf_local"] = src
        j["review_pdf"] = dst
        js[key] = j
        _note_left(src, sha256(dst), "review PDF of a held job, copied to Pending Review")
        out.append({"job": key, "atlas_id": j["atlas_id"], "from": src, "to": dst, "result": "reused" if reused else "copied", "name": name})
    if not dry:
        db.set_setting("pf_prep_jobs", js)
    return out


# ------------------------------------------------------------------ covers, additional pages, Content templates

def place_covers(dry=False):
    """Every cover PDF of the Cover Library (not archived, not a test) gets its canonical copy in 02 — Covers, named
    like `Cover Inventory/Existing Covers`; the cover record points at it."""
    from .portfolios import abs_store
    out = []
    named = {}
    ex = os.path.join(os.path.dirname(db.live_path()), "..", "Cover Inventory", "Existing Covers")
    ex = os.path.realpath(ex)
    for side in ("Front Covers", "Back Covers"):
        d = os.path.join(ex, side)
        if os.path.isdir(d):
            for fn in os.listdir(d):
                if fn.lower().endswith(".pdf"):
                    named[fn.split("_")[0]] = fn
    for c in db.q("""SELECT c.*, i.archived_at FROM pf_covers c LEFT JOIN pf_cover_info i ON i.cover_id=c.id
                     WHERE c.deleted_at IS NULL AND c.kind='pdf' AND c.file IS NOT NULL ORDER BY c.id"""):
        if c["name"].upper().startswith("TEST"):
            out.append({"cover": c["name"], "result": "skipped", "why": "test cover"})
            continue
        src = abs_store(c["file"])
        if in_library(src):
            continue
        if not os.path.isfile(src):
            out.append({"cover": c["name"], "result": "missing", "why": src})
            continue
        code = c["name"].split(" ")[0]
        name = named.get(code) or safe(c["name"]).replace(" ", "_") + ".pdf"
        folder = os.path.join(root(), COVERS, "Front Covers" if c["side"] == "front" else "Back Covers")
        if dry:
            out.append({"cover": c["name"], "result": "would copy", "to": os.path.join(folder, name)})
            continue
        dst, reused = _copy(src, folder, name)
        db.update("pf_covers", c["id"], {"file": dst, "updated_at": db.now()})
        _note_left(src, sha256(dst), "cover copy inside the app, replaced by the library copy")
        if named.get(code):
            p = os.path.join(ex, "Front Covers" if c["side"] == "front" else "Back Covers", named[code])
            if os.path.isfile(p) and sha256(p) == sha256(dst):
                _note_left(p, sha256(p), "extracted cover, identical to the library copy")
        out.append({"cover": c["name"], "result": "reused" if reused else "copied", "to": dst})
    return out


def place_templates(dry=False):
    """The approved Content (Project Atlas) PDFs the app holds go to 04 — Content Templates, one file per template,
    named after its build; the template record remembers the library copy."""
    from .portfolio import store
    out = []
    for t in db.q("SELECT * FROM pf_atlas_templates WHERE deleted_at IS NULL ORDER BY id"):
        src = os.path.join(store("atlas"), t["folder"], "master.pdf")
        if not os.path.isfile(src):
            continue
        name = f"{t['name']} Content.pdf"
        folder = os.path.join(root(), TEMPLATES)
        if dry:
            out.append({"template": t["name"], "result": "would copy", "to": os.path.join(folder, name)})
            continue
        dst, reused = _copy(src, folder, name)
        lib = db.get_setting("pf_library_templates", {}) or {}
        lib[str(t["id"])] = {"path": dst, "sha256": sha256(dst), "active": bool(t["active"]), "at": db.now()}
        db.set_setting("pf_library_templates", lib)
        out.append({"template": t["name"], "result": "reused" if reused else "copied", "to": dst, "active": bool(t["active"])})
    return out


def place_pages(dry=False):
    """Reusable additional pages (CV, introduction, research, dividers) go to 03 — Additional Pages. A page cut from
    a complete historical portfolio is left where it is (the user: no complete portfolios in the library)."""
    from .portfolios import abs_store
    from .portfolio import pdf_facts
    out = []
    for e in db.q("SELECT * FROM pf_extra_pages WHERE deleted_at IS NULL AND kind='pdf' AND file IS NOT NULL"):
        src = abs_store(e["file"])
        if in_library(src) or not os.path.isfile(src):
            continue
        n = pdf_facts(src)["page_count"] or 0
        if n >= 12:
            out.append({"page": e["name"], "result": "left", "why": f"its PDF is a complete portfolio ({n} pages)"})
            continue
        folder = os.path.join(root(), PAGES, PAGE_DIRS.get((e["category"] or "").lower(), "Research"))
        if dry:
            out.append({"page": e["name"], "result": "would copy", "to": folder})
            continue
        dst, reused = _copy(src, folder, safe(e["name"]) + ".pdf")
        db.update("pf_extra_pages", e["id"], {"file": dst, "updated_at": db.now()})
        _note_left(src, sha256(dst), "additional page copy inside the app, replaced by the library copy")
        out.append({"page": e["name"], "result": "reused" if reused else "copied", "to": dst})
    return out


# ------------------------------------------------------------------ watching the library

def project_presentations(atlas_id):
    """Every presentation of a project, with what the user asked to see for each."""
    from .portfolio import abs_path
    p = need(db.one("SELECT * FROM pf_projects WHERE atlas_id=? AND deleted_at IS NULL", (atlas_id,)), "Project")
    gen, m = db.get_setting("pf_generated", {}) or {}, meta()
    audit, jobs = _audit_status(), _approved_jobs()
    rec = (db.get_setting("pf_recommended", {}) or {}).get(atlas_id)
    out = []
    for v in db.q("""SELECT v.*, f.path, f.mode, f.sha256, f.size, f.mtime, f.page_count, f.available, f.ext, f.filename
                     FROM pf_versions v LEFT JOIN pf_files f ON f.id=v.file_id WHERE v.project_id=? AND v.deleted_at IS NULL
                     ORDER BY v.sort, v.id""", (p["id"],)):
        e = m.get(str(v["file_id"])) or {}
        ai, folder = e.get("source_ai"), e.get("project_folder")
        if not ai and v["file_id"]:
            ai, folder = _source_of(v["file_id"], gen)
        if not ai and v["file_id"] and v["filename"]:
            # a presentation made with the design workflow (docs/PORTFOLIO-DESIGN-GUIDE.md): its editable .ai has the
            # same name as the PDF and is linked to the same project
            stem = os.path.splitext(v["filename"])[0]
            row = db.one("SELECT path FROM pf_files WHERE project_id=? AND ext='ai' AND deleted_at IS NULL AND filename=?",
                         (p["id"], stem + ".ai"))
            if row:
                ai, folder = row["path"], folder or os.path.dirname(row["path"])
        path = abs_path(v) if v["file_id"] and v["mode"] else None
        used = db.q("""SELECT DISTINCT p.id, p.name FROM pf_items i JOIN pf_portfolios p ON p.id=i.portfolio_id
                       WHERE i.version_id=? AND p.deleted_at IS NULL""", (v["id"],))
        out.append({"version_id": v["id"], "version": v["name"], "file_id": v["file_id"], "pdf": path,
                    "in_library": in_library(path), "pending_folder": bool(path and (os.sep + PENDING + os.sep) in path),
                    "source_ai": ai, "source_ai_exists": bool(ai and os.path.exists(ai)), "project_folder": folder,
                    "sha256": v["sha256"], "modified": v["mtime"], "pages": v["page_count"], "size": v["size"],
                    "state": v["state"], "available": v["available"], "online_only": bool(path and dataless(path)),
                    "approval": approval(v["id"], v["file_id"], audit, jobs, m) if v["file_id"] in generated_today() or in_library(path) else "original",
                    "recommended": rec == v["id"], "thumbnail": {"file_id": v["file_id"], "page": (json.loads(v["pages"] or "null") or [{"page": 0}])[0]["page"]} if v["file_id"] else None, "portfolios": used,
                    "snapshot": _has_snapshot(v)})
    lib = project_dir(atlas_id, create=False) if root() else None
    known = {o["pdf"] for o in out}
    new = []
    for d in (lib, project_dir(atlas_id, pending=True, create=False) if root() else None):
        if d and os.path.isdir(d):
            for fn in sorted(os.listdir(d)):
                fp = os.path.join(d, fn)
                if fn.lower().endswith(".pdf") and not fn.startswith(".") and fp not in known:
                    new.append({"path": fp, "filename": fn, "online_only": dataless(fp)})
    return {"atlas_id": atlas_id, "name": p["name"], "library_folder": lib, "library_folder_exists": bool(lib and os.path.isdir(lib)),
            "presentations": out, "new_files": new, "library": available() if root() else None}


def _has_snapshot(v):
    from .portfolio import store
    if not v["approved_sha256"]:
        return False
    return any(os.path.exists(os.path.join(store("approved"), f"{v['approved_sha256']}.{e}")) for e in ("pdf",))


def trusted(path):
    """Does the user trust this file for automatic approval (a name or a folder inside the library)?"""
    for t in settings()["trusted"]:
        t = (t or "").strip()
        if not t:
            continue
        if t.endswith("/") or os.path.isdir(t):
            d = t if os.path.isabs(t) else os.path.join(root(), t)
            if os.path.realpath(path).startswith(os.path.realpath(d).rstrip(os.sep) + os.sep):
                return True
        elif os.path.basename(path) == t or os.path.realpath(path) == os.path.realpath(t):
            return True
    return False


def check_all():
    """One round of the watcher: every library file is looked at (path, size, date, SHA-256). Changed content marks
    its versions "changed" for the user's approval, or approves it at once when the file is trusted."""
    from .portfolio import check_file, event, keep_approved
    st = available()
    if not st["exists"]:
        return {"available": False}
    changed, auto = [], []
    for f in db.q("SELECT * FROM pf_files WHERE deleted_at IS NULL AND mode='linked'"):
        if not in_library(f["path"]):
            continue
        if dataless(f["path"]):
            continue                                    # online only: nothing to read now, nothing changed
        before = f["sha256"]
        nf = check_file(f)
        if nf["sha256"] != before:
            changed.append(f["id"])
        if trusted(f["path"]):
            for v in db.q("SELECT * FROM pf_versions WHERE file_id=? AND deleted_at IS NULL AND state='changed'", (f["id"],)):
                db.update("pf_versions", v["id"], {"approved_sha256": nf["sha256"], "approved_at": db.now(), "state": "ok", "updated_at": db.now()})
                event(v["id"], "accepted", {"from": v["approved_sha256"], "to": nf["sha256"], "by": "trusted file"})
                auto.append(v["id"])
    return {"available": True, "changed": changed, "auto_approved": auto}


def watcher(interval):
    def run():
        while True:
            time.sleep(interval)
            try:
                if root():
                    check_all()
            except Exception:       # never stop the watcher; the next round tries again
                pass
    if interval > 0:
        threading.Thread(target=run, name="pf-library", daemon=True).start()


# ------------------------------------------------------------------ cleanup manifest

def _size(p):
    try:
        return os.path.getsize(p)
    except OSError:
        return 0


def manifest():
    """Files the app made that are not needed any more (nothing is removed here). `removable`: inside the app's own
    storage and safe once the user approves; `elsewhere`: in their OneDrive folders, listed only (the app never deletes
    them)."""
    from .portfolio import store
    app = os.path.realpath(store())
    refs = {}
    for f in db.q("SELECT id, path, mode, deleted_at FROM pf_files"):
        p = f["path"] if f["mode"] == "linked" else os.path.join(store("managed"), f["path"])
        refs.setdefault(os.path.realpath(p), []).append((f["id"], f["deleted_at"]))
    needed_cover = {os.path.realpath(os.path.join(store(), c["file"])) for c in db.q("SELECT file FROM pf_covers WHERE deleted_at IS NULL AND file IS NOT NULL")}
    needed_page = {os.path.realpath(os.path.join(store(), e["file"])) for e in db.q("SELECT file FROM pf_extra_pages WHERE deleted_at IS NULL AND file IS NOT NULL")}
    lib_hashes = {}
    r = root()
    if r and os.path.isdir(r):
        for d, _, fs in os.walk(r):
            for fn in fs:
                if fn.lower().endswith(".pdf"):
                    p = os.path.join(d, fn)
                    if not dataless(p):
                        lib_hashes.setdefault(sha256(p), p)
    items = []

    def add(path, why, group, needed_by=None):
        rp = os.path.realpath(path)
        inside = rp.startswith(app + os.sep)
        items.append({"path": path, "size": _size(path), "reason": why, "group": group,
                      "where": "app" if inside else "elsewhere", "safe": inside and not needed_by, "needed_by": needed_by})

    # copies that the library replaced
    for e in _left_behind().values():
        p = e["path"]
        if not os.path.isfile(p):
            continue
        live = [x for x in refs.get(os.path.realpath(p), []) if not x[1]]
        twin = lib_hashes.get(e["sha256"])
        if not twin:
            continue                                 # no identical file in the library: keep it
        needed = None
        if live:
            needed = "still linked by a file record"
        if os.path.realpath(p) in needed_cover or os.path.realpath(p) in needed_page:
            needed = "still used by a cover or page"
        add(p, e["why"] + f"; identical to {os.path.relpath(twin, r)}", "replaced by the library", needed)
    # approved copies
    for p in sorted(_glob(store("approved"), ".pdf")):
        digest = os.path.splitext(os.path.basename(p))[0]
        users = db.q("SELECT v.id, f.path FROM pf_versions v LEFT JOIN pf_files f ON f.id=v.file_id "
                     "WHERE v.approved_sha256=? AND v.deleted_at IS NULL", (digest,))
        outside = [u for u in users if not (u["path"] and in_library(u["path"]))]
        src_ok = any(_still(f, digest) for f in
                     db.q("SELECT f.sha256, f.path, f.size, f.mtime FROM pf_files f WHERE f.sha256=? AND f.deleted_at IS NULL AND f.mode='linked'", (digest,)))
        in_lib = digest in lib_hashes
        if users and not (src_ok or in_lib):
            add(p, "approved copy; the only remaining copy of approved content", "approved copies", "the approved content exists nowhere else")
        elif not users:
            add(p, "approved copy of a version that is in the Trash or gone", "approved copies",
                None if in_lib else ("the content is only in an original outside the library, which can change"
                                     if _orig_exists(digest) else "the content exists nowhere else (restoring that version from the Trash needs it)"))
        elif outside:
            # change control: the PDF is the user's own file outside the library; if it changes, this copy is the approved content
            add(p, "approved copy of a version whose PDF is outside the library", "approved copies",
                "it keeps the approved content if the original changes")
        else:
            add(p, "approved copy; the same content is in " + ("the library" if in_lib else "the linked original"), "approved copies")
    # intermediate review / reference PDFs of the clean step
    js = db.get_setting("pf_prep_jobs", {}) or {}
    used_review = {os.path.realpath(j["review_pdf"]) for j in js.values() if j.get("review_pdf") and not in_library(j["review_pdf"])}
    for p in sorted(_glob(store("generated"), ".pdf")):
        rp = os.path.realpath(p)
        if any(not x[1] for x in refs.get(rp, [])):
            continue                                 # a live version uses it
        if rp in used_review:
            add(p, "review PDF of a held job (shown in Clean PDFs and review)", "intermediate", "a held job shows it")
        elif p.endswith("_REFERENCE.pdf"):
            add(p, "Illustrator export of the untouched copy, used once to compare", "intermediate")
        elif p.endswith("_REVIEW.pdf"):
            add(p, "review PDF of a job that is linked or copied to Pending Review", "intermediate")
        else:
            add(p, "older Illustrator export, its version is in the Trash", "intermediate",
                "a version in the Trash points at it" if refs.get(rp) else None)
    for p in sorted(_glob(store("cache"), "")):
        add(p, "cache (made again when needed)", "cache")
    # exports
    for e in db.q("SELECT id, path, deleted_at, portfolio_id FROM pf_exports"):
        if e["deleted_at"] and os.path.isfile(e["path"]):
            add(e["path"], "export in the Trash", "exports")
    total = sum(i["size"] for i in items if i["safe"])
    groups = {}
    for i in items:
        g = groups.setdefault(i["group"], {"n": 0, "size": 0, "safe_size": 0})
        g["n"] += 1
        g["size"] += i["size"]
        g["safe_size"] += i["size"] if i["safe"] else 0
    return {"items": items, "groups": groups, "safe_total": total, "at": db.now()}


def _still(f, digest):
    """Does the file on disk still hold this content? (the recorded hash is trusted only while size and date match)"""
    p = f["path"]
    try:
        st = os.stat(p)
    except OSError:
        return False
    if dataless(p):
        return False                       # cannot be checked without downloading: treat as not proven
    if st.st_size == f["size"] and abs(st.st_mtime - (f["mtime"] or 0)) < 0.001:
        return f["sha256"] == digest
    return sha256(p) == digest


def _orig_exists(digest):
    return any(_still(f, digest) for f in db.q("SELECT path, sha256, size, mtime FROM pf_files WHERE sha256=? AND mode='linked'", (digest,)))


def _glob(folder, ext):
    out = []
    if os.path.isdir(folder):
        for d, _, fs in os.walk(folder):
            for fn in fs:
                if (not ext or fn.lower().endswith(ext)) and not fn.startswith("."):
                    out.append(os.path.join(d, fn))
    return out


def clean(paths, approved_by):
    """Removes files the user approved from the manifest, only those marked safe (inside the app's storage)."""
    if not approved_by:
        raise HttpError(400, "Say who approved the cleanup")
    man = {i["path"]: i for i in manifest()["items"]}
    removed, refused = [], []
    for p in paths:
        i = man.get(p)
        if not i or not i["safe"]:
            refused.append({"path": p, "why": "not in the manifest as safe to remove"})
            continue
        try:
            os.remove(p)
            removed.append({"path": p, "size": i["size"]})
        except OSError as e:
            refused.append({"path": p, "why": str(e)})
    log = db.get_setting("pf_library_log", []) or []
    log.append({"at": db.now(), "what": "cleanup", "by": approved_by, "removed": len(removed), "bytes": sum(r["size"] for r in removed)})
    db.set_setting("pf_library_log", log[-200:])
    return {"removed": removed, "refused": refused}


# ------------------------------------------------------------------ routes

@route("GET", "/api/pf/library")
def library_status(req):
    s = settings()
    out = {"settings": s, "available": available() if s["root"] else None, "exports": export_target(),
           "log": (db.get_setting("pf_library_log", []) or [])[-20:]}
    if req.query.get("plan"):
        out["plan"] = plan()
    return out


@route("PATCH", "/api/pf/library")
def library_settings(req):
    s = settings()
    b = req.body
    if "root" in b:
        r = (b["root"] or "").strip()
        if r and not os.path.isdir(os.path.dirname(r)):
            raise HttpError(400, "That folder's parent does not exist")
        s["root"] = r
    if "trusted" in b:
        s["trusted"] = [t.strip() for t in (b["trusted"] or []) if t and t.strip()]
    if "exports" in b:
        e = (b["exports"] or "").strip().rstrip("/")
        if e and not os.path.isdir(e):
            raise HttpError(400, "That export folder does not exist")
        s["exports"] = e
    if "snapshots" in b:
        if b["snapshots"] not in ("off", "used"):
            raise HttpError(400, "snapshots is off or used")
        s["snapshots"] = b["snapshots"]
    db.set_setting("pf_library", s)
    return {"settings": s}


@route("POST", "/api/pf/library/setup")
def library_setup(req):
    return setup()


@route("POST", "/api/pf/library/migrate")
def library_migrate(req):
    dry = bool(req.body.get("dry"))
    out = {"projects": migrate(dry)["items"], "pending_jobs": pending_jobs(dry)}
    if req.body.get("covers", True):
        out["covers"] = place_covers(dry)
    if req.body.get("templates", True):
        out["templates"] = place_templates(dry)
    if req.body.get("pages", True):
        out["pages"] = place_pages(dry)
    return out


@route("POST", "/api/pf/library/check")
def library_check(req):
    return check_all()


@route("GET", "/api/pf/library/manifest")
def library_manifest(req):
    return manifest()


@route("POST", "/api/pf/library/cleanup")
def library_cleanup(req):
    return clean(req.body.get("paths") or [], req.body.get("approved_by"))


@route("GET", r"/api/pf/library/projects/(?P<aid>P\d+)")
def library_project(req):
    return project_presentations(req.params["aid"])


@route("POST", r"/api/pf/library/projects/(?P<aid>P\d+)/refresh")
def library_refresh(req):
    """Looks at the project's files now (changes, missing, new PDFs in its library folder)."""
    from .portfolio import check_file
    p = need(db.one("SELECT id FROM pf_projects WHERE atlas_id=? AND deleted_at IS NULL", (req.params["aid"],)), "Project")
    for f in db.q("SELECT * FROM pf_files WHERE project_id=? AND deleted_at IS NULL", (p["id"],)):
        if not dataless(f["path"]) and (not in_library(f["path"]) or available()["exists"]):
            check_file(f)
    return project_presentations(req.params["aid"])


@route("POST", r"/api/pf/library/projects/(?P<aid>P\d+)/open")
def library_open(req):
    """what: pdf | ai | folder (original project folder) | library (the project's library folder)."""
    data = project_presentations(req.params["aid"])
    what = req.body.get("what")
    pres = next((x for x in data["presentations"] if x["version_id"] == req.body.get("version_id")), None)
    if what == "library":
        d = data["library_folder"]
        if not d or not os.path.isdir(d):
            d = project_dir(req.params["aid"])
        _open([d])
        return {"ok": True, "path": d}
    if not pres:
        raise HttpError(400, "Which presentation?")
    path = {"pdf": pres["pdf"], "ai": pres["source_ai"], "folder": pres["project_folder"]}.get(what)
    if not path:
        raise HttpError(404, "Not known for this presentation")
    if not os.path.exists(path):
        raise HttpError(409, f"Not available on this Mac now: {path}")
    _open([path] if what != "ai" else ["-a", "Adobe Illustrator 2027", path] if os.path.isdir("/Applications/Adobe Illustrator 2027") else [path])
    return {"ok": True, "path": path}


def _bring_in(atlas_id, src, pending=False):
    """A PDF chosen by the user: if it is outside the library, its one copy goes into the project's library folder."""
    if in_library(src):
        return src
    if not os.path.isfile(src):
        raise HttpError(404, "File not found")
    if not src.lower().endswith(".pdf"):
        raise HttpError(400, "Choose a PDF")
    dst, _ = _copy(src, project_dir(atlas_id, pending=pending))
    return dst


@route("POST", r"/api/pf/library/projects/(?P<aid>P\d+)/add")
def library_add(req):
    """Add another version from a PDF (in the library folder, or chosen elsewhere and copied there once)."""
    from .portfolio import _add_file, _version_create, project
    aid = req.params["aid"]
    p = need(db.one("SELECT id FROM pf_projects WHERE atlas_id=? AND deleted_at IS NULL", (aid,)), "Project")
    path = _bring_in(aid, (req.body.get("path") or "").strip())
    row = db.one("SELECT id FROM pf_files WHERE path=? AND project_id=? AND deleted_at IS NULL", (path, p["id"]))
    fid = row["id"] if row else _add_file(p["id"], path, "linked", "Portfolio Library")
    name = (req.body.get("name") or "").strip() or os.path.splitext(os.path.basename(path))[0]
    vid = _version_create(p["id"], {"file_id": fid, "name": name, "notes": (req.body.get("notes") or "").strip()})
    # "pending": a presentation made for the user (for example by the design workflow, docs/PORTFOLIO-DESIGN-GUIDE.md)
    # waits for their Approve; a PDF they add themselves is approved.
    status = "pending" if req.body.get("approval") == "pending" else "approved"
    m = meta()
    m[str(fid)] = {**(m.get(str(fid)) or {}), "approval": status, "path": path, "at": db.now(), "version_id": vid,
                   "source_ai": req.body.get("source_ai") or None}
    _save_meta(m)
    return project(p["id"])


@route("POST", r"/api/pf/library/versions/(?P<vid>\d+)/replace")
def library_replace(req):
    """Replace a presentation's PDF. Without `confirm`, says what it affects (portfolios that use it, whether the
    current content would be lost); `snapshot: true` keeps the current content first."""
    from .portfolio import _add_file, check_file, event, project, store
    v = need(db.one("SELECT * FROM pf_versions WHERE id=? AND deleted_at IS NULL", (int(req.params["vid"]),)), "Version")
    p = db.one("SELECT * FROM pf_projects WHERE id=?", (v["project_id"],))
    used = db.q("""SELECT DISTINCT po.id, po.name FROM pf_items i JOIN pf_portfolios po ON po.id=i.portfolio_id
                   WHERE i.version_id=? AND po.deleted_at IS NULL""", (v["id"],))
    snap = _has_snapshot(v)
    if not req.body.get("confirm"):
        return {"needs_confirm": True, "portfolios": used, "snapshot": snap,
                "warning": (f"{len(used)} portfolio(s) use this presentation. After the change they use the new PDF; "
                            "earlier exports keep the old pages, but the old PDF is not kept unless you save a snapshot.") if used and not snap else None}
    if req.body.get("snapshot") and v["approved_sha256"]:
        f = db.one("SELECT * FROM pf_files WHERE id=?", (v["file_id"],))
        src = f and f["path"]
        if src and os.path.isfile(src) and sha256(src) == v["approved_sha256"]:
            dst = os.path.join(store("approved"), f"{v['approved_sha256']}.pdf")
            if not os.path.exists(dst):
                shutil.copyfile(src, dst)
            event(v["id"], "snapshot", {"sha256": v["approved_sha256"]})
    path = _bring_in(p["atlas_id"], (req.body.get("path") or "").strip())
    row = db.one("SELECT * FROM pf_files WHERE path=? AND project_id=? AND deleted_at IS NULL", (path, p["id"]))
    fid = row["id"] if row else _add_file(p["id"], path, "linked", "Portfolio Library")
    f = check_file(db.one("SELECT * FROM pf_files WHERE id=?", (fid,)))
    pages = json.loads(v["pages"] or "null")
    if pages and f["page_count"] is not None and any(x["page"] >= f["page_count"] for x in pages):
        pages = None
    db.update("pf_versions", v["id"], {"file_id": fid, "approved_sha256": f["sha256"], "approved_at": db.now(), "state": "ok",
                                       "pages": json.dumps(pages), "updated_at": db.now()})
    event(v["id"], "replaced", {"file": os.path.basename(path), "sha256": f["sha256"]})
    m = meta()
    m[str(fid)] = {**(m.get(str(fid)) or {}), "approval": "approved", "path": path, "at": db.now(), "version_id": v["id"]}
    _save_meta(m)
    return project(p["id"])


@route("POST", r"/api/pf/library/versions/(?P<vid>\d+)/approve")
def library_approve(req):
    """The user approves a presentation in Pending Review (or a changed file): it moves to the project's folder."""
    from .portfolio import event, project
    v = need(db.one("SELECT * FROM pf_versions WHERE id=? AND deleted_at IS NULL", (int(req.params["vid"]),)), "Version")
    f = need(db.one("SELECT * FROM pf_files WHERE id=?", (v["file_id"],)), "File")
    p = db.one("SELECT * FROM pf_projects WHERE id=?", (v["project_id"],))
    path = f["path"]
    if in_library(path) and (os.sep + PENDING + os.sep) in path:
        digest = sha256(path)
        dst, _ = _copy(path, project_dir(p["atlas_id"]), digest=digest)
        others = db.val("SELECT COUNT(*) FROM pf_files WHERE path=? AND id!=? AND deleted_at IS NULL", (path, f["id"]))
        db.update("pf_files", f["id"], {"path": dst, "checked_at": db.now()})
        if not others:
            os.remove(path)                       # moved inside the library: one copy only
        path = dst
    m = meta()
    m[str(f["id"])] = {**(m.get(str(f["id"])) or {}), "approval": "approved", "path": path, "approved_at": db.now()}
    _save_meta(m)
    event(v["id"], "approved", {"by": "the user", "path": path})
    return project(p["id"])


@route("POST", r"/api/pf/library/versions/(?P<vid>\d+)/snapshot")
def library_snapshot(req):
    """Keeps the version's approved content as a historical snapshot (in the app's storage)."""
    from .portfolio import event, store
    v = need(db.one("SELECT * FROM pf_versions WHERE id=? AND deleted_at IS NULL", (int(req.params["vid"]),)), "Version")
    f = need(db.one("SELECT * FROM pf_files WHERE id=?", (v["file_id"],)), "File")
    if not os.path.isfile(f["path"]) or sha256(f["path"]) != v["approved_sha256"]:
        raise HttpError(409, "The file no longer has the approved content, so no snapshot can be made of it")
    dst = os.path.join(store("approved"), f"{v['approved_sha256']}.pdf")
    if not os.path.exists(dst):
        shutil.copyfile(f["path"], dst)
    event(v["id"], "snapshot", {"sha256": v["approved_sha256"]})
    return {"ok": True, "path": dst}
