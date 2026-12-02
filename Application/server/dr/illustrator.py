"""Portfolio Studio: individual project PDFs made from Illustrator files with the installed Adobe Illustrator. Offline: AppleScript drives the local application, nothing else.

- The source .ai is never opened for writing: Illustrator always opens a copy in Data/Portfolio Studio/cache.
- Generated PDFs are kept in Data/Portfolio Studio/generated/<Atlas ID>/, apart from portfolio exports, and are
  linked to the project as files with a version ("Generated from ...").
- What each generated PDF was made from (files, their SHA-256, artboards) is kept in the setting `pf_generated`,
  so a changed Illustrator file is reported as an outdated PDF and can be generated again.
"""
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import uuid

from . import db
from .api import need
from .indexer import sha256
from .web import HttpError, route

APP_ID = "com.adobe.illustrator"
JSX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "pf_illustrator.jsx")
_DET = {}


def detect():
    if "r" in _DET:
        return _DET["r"]
    apps = sorted(glob.glob("/Applications/Adobe Illustrator*/Adobe Illustrator*.app"))
    if os.environ.get("DR_NO_ILLUSTRATOR") or not apps:
        r = {"installed": False, "message": "Adobe Illustrator is not installed. Export the PDFs from Illustrator yourself and link them."}
    else:
        r = {"installed": True, "app": apps[-1], "version": os.path.basename(os.path.dirname(apps[-1]))}
    _DET["r"] = r
    return r


@route("GET", "/api/pf/illustrator")
def detect_get(req):
    return detect()


def run(*args, timeout=1800):
    if not detect()["installed"]:
        raise HttpError(400, detect()["message"])
    import tempfile
    argf = os.path.join(tempfile.gettempdir(), f"dr-ai-args-{uuid.uuid4().hex}.json")
    with open(argf, "w", encoding="utf-8") as fh:
        json.dump([str(a) for a in args], fh, ensure_ascii=False)
    script = (f'with timeout of {int(timeout)} seconds\n'      # Apple events otherwise give up after 2 minutes
              f'tell application id "{APP_ID}" to do javascript (POSIX file {json.dumps(JSX)}) with arguments {{{json.dumps(argf)}}}\n'
              'end timeout')
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout + 60)
    finally:
        _rm(argf)
    out = (r.stdout or "").strip()
    try:
        res = json.loads(out)
    except ValueError:
        raise HttpError(500, "Illustrator did not answer: " + (r.stderr or out)[-400:])
    if not res.get("ok"):
        raise HttpError(500, "Illustrator: " + str(res.get("error")))
    return res


def _copy(path):
    """A private copy of the source, so Illustrator never opens the original."""
    from .portfolio import store
    if not os.path.isfile(path):
        raise HttpError(404, f"The Illustrator file is not available: {path}")
    folder = os.path.join(store("cache"), "illustrator")
    os.makedirs(folder, exist_ok=True)
    dst = os.path.join(folder, uuid.uuid4().hex + ".ai")
    shutil.copyfile(path, dst)
    return dst


def artboards(path):
    """The artboards of an Illustrator file (cached by content)."""
    digest = sha256(path)
    cache = db.get_setting("pf_artboards", {}) or {}
    if digest in cache:
        return cache[digest]
    cp = _copy(path)
    try:
        res = run("artboards", cp)["artboards"]
    finally:
        _rm(cp)
    cache[digest] = res
    db.set_setting("pf_artboards", dict(list(cache.items())[-300:]))
    return res


def _rm(p):
    try:
        os.remove(p)
    except OSError:
        pass


def _ranges(nums):
    nums = sorted(set(int(n) for n in nums))
    out, start = [], None
    for i, n in enumerate(nums):
        if start is None:
            start = n
        if i + 1 == len(nums) or nums[i + 1] != n + 1:
            out.append(str(start) if start == n else f"{start}-{n}")
            start = None
    return ",".join(out)


def generate(project_id, parts, name=None, replace_file_id=None):
    """parts: [{file_id, artboards: [1-based] or [] for all}], in order. Writes one PDF, links it to the project and
    makes a version of it (or, with replace_file_id, writes the PDF again for the same file: its versions then show
    'changed' and keep their approved content until accepted, as for any changed file)."""
    from pypdf import PdfReader, PdfWriter
    from .portfolio import _add_file, _version_create, abs_path, check_file, project, store
    pr = need(db.one("SELECT * FROM pf_projects WHERE id=? AND deleted_at IS NULL", (project_id,)), "Project")
    if not parts:
        raise HttpError(400, "Choose at least one Illustrator file")
    made, record = [], []
    try:
        for part in parts:
            f = need(db.one("SELECT * FROM pf_files WHERE id=? AND deleted_at IS NULL", (int(part["file_id"]),)), "File")
            if f["ext"] != "ai":
                raise HttpError(400, f"{f['filename']} is not an Illustrator file")
            abs_src = abs_path(f)
            boards = [int(x) for x in (part.get("artboards") or [])]
            cp = _copy(abs_src)
            out = cp[:-3] + ".pdf"
            try:
                run("pdf", cp, out, _ranges(boards) if boards else "")
            finally:
                _rm(cp)
            if not os.path.isfile(out):
                raise HttpError(500, f"Illustrator wrote no PDF for {f['filename']}")
            made.append(out)
            record.append({"file_id": f["id"], "path": abs_src, "filename": f["filename"], "sha256": sha256(abs_src), "artboards": boards})
        folder = os.path.join(store("generated"), pr["atlas_id"])
        os.makedirs(folder, exist_ok=True)
        if replace_file_id:
            target = need(db.one("SELECT * FROM pf_files WHERE id=?", (replace_file_id,)), "File")["path"]
        else:
            slug = re.sub(r"[^A-Za-z0-9]+", "_", name or pr["name"]).strip("_")[:50] or "project"
            target = os.path.join(folder, f"{pr['atlas_id']}_{slug}_{datetime.datetime.now():%Y%m%d-%H%M%S}.pdf")
        w = PdfWriter()
        for m in made:
            for pg in PdfReader(m).pages:
                w.add_page(pg)
        tmp = target + ".part"
        with open(tmp, "wb") as fh:
            w.write(fh)
        os.replace(tmp, target)
    finally:
        for m in made:
            _rm(m)
    gen = db.get_setting("pf_generated", {}) or {}
    if replace_file_id:
        fid = replace_file_id
        check_file(db.one("SELECT * FROM pf_files WHERE id=?", (fid,)))
    else:
        label = "Generated from Illustrator: " + ", ".join(
            f"{r['filename']}" + (f" (artboards {_ranges(r['artboards'])})" if r["artboards"] else "") for r in record)
        fid = _add_file(project_id, target, "linked", label[:200])
        vname = (name or "Generated from " + record[0]["filename"]) + (f", artboards {_ranges(record[0]['artboards'])}" if len(record) == 1 and record[0]["artboards"] else "")
        _version_create(project_id, {"name": vname[:120], "file_id": fid})
    gen[str(fid)] = {"parts": record, "generated_at": db.now(), "project_id": project_id}
    db.set_setting("pf_generated", gen)
    return {"file_id": fid, "path": target, "project": project(project_id)}


def outdated():
    """Generated PDFs whose Illustrator files changed since (or are missing): {file_id: [reasons]}."""
    gen = db.get_setting("pf_generated", {}) or {}
    out = {}
    for fid, g in gen.items():
        if not db.one("SELECT id FROM pf_files WHERE id=? AND deleted_at IS NULL", (int(fid),)):
            continue
        why = []
        for part in g["parts"]:
            if not os.path.isfile(part["path"]):
                why.append(f"{part['filename']} is missing")
                continue
            st = os.stat(part["path"])
            if part.get("size") == st.st_size and part.get("mtime") == st.st_mtime:
                continue                     # same size and date: not hashed again (sources are hundreds of MB)
            if sha256(part["path"]) != part["sha256"]:
                why.append(f"{part['filename']} changed")
        if why:
            out[int(fid)] = why
    return out


@route("GET", r"/api/pf/files/(?P<id>\d+)/artboards")
def artboards_get(req):
    from .portfolio import abs_path
    f = need(db.one("SELECT * FROM pf_files WHERE id=? AND deleted_at IS NULL", (int(req.params["id"]),)), "File")
    if f["ext"] != "ai":
        raise HttpError(400, "Only Illustrator files have artboards")
    return {"artboards": artboards(abs_path(f))}


@route("POST", r"/api/pf/projects/(?P<id>\d+)/generate")
def generate_post(req):
    """{parts: [{file_id, artboards}], name}. Without parts: every Illustrator file of the project, all artboards."""
    pid = int(req.params["id"])
    parts = req.body.get("parts")
    if not parts:
        parts = [{"file_id": f["id"], "artboards": []} for f in
                 db.q("SELECT id FROM pf_files WHERE project_id=? AND ext='ai' AND deleted_at IS NULL AND available=1 ORDER BY filename", (pid,))]
    return generate(pid, parts, req.body.get("name"))


@route("POST", r"/api/pf/files/(?P<id>\d+)/regenerate")
def regenerate_post(req):
    fid = int(req.params["id"])
    g = (db.get_setting("pf_generated", {}) or {}).get(str(fid))
    if not g:
        raise HttpError(400, "This PDF was not generated here")
    if "clean" in g:
        # A clean PDF is never written over: the changed source gives a new version; the approved one stays.
        from .pfclean import build
        part = g["parts"][0]
        return build(g["project_id"], part["path"], part["artboards"], g["version_name"].split(": ", 1)[-1] + " (generated again)")
    return generate(g["project_id"], [{"file_id": p["file_id"], "artboards": p["artboards"]} for p in g["parts"]], replace_file_id=fid)


@route("POST", "/api/pf/generate/batch")
def generate_batch(req):
    """{atlas_ids: [...]}: one PDF per project from all its Illustrator files (all artboards). Projects without an
    Illustrator file are listed, not failed."""
    done, skipped, failed = [], [], []
    for aid in req.body.get("atlas_ids") or []:
        p = db.one("SELECT id FROM pf_projects WHERE atlas_id=? AND deleted_at IS NULL", (aid,))
        if not p:
            continue
        ais = db.q("SELECT id FROM pf_files WHERE project_id=? AND ext='ai' AND deleted_at IS NULL AND available=1 ORDER BY filename", (p["id"],))
        if not ais:
            skipped.append(aid)
            continue
        try:
            generate(p["id"], [{"file_id": f["id"], "artboards": []} for f in ais])
            done.append(aid)
        except HttpError as e:
            failed.append({"atlas_id": aid, "message": e.message})
    return {"done": done, "skipped": skipped, "failed": failed}
