"""Working documents: Word and PowerPoint files that the user keeps editing in Word and PowerPoint, connected to a project.

Rules of this module:
- The original is only read, except in the two places that say otherwise: `apply edit` and `restore version`.
  Both need an explicit approval in the request, refuse when the file is open or changed, and keep a copy first.
- A copy of a file is made only with permission: the per-file switch "keep versions", a manual version, or the
  safety copy before an approved edit or restore.
- Every place given in an answer (section, paragraph, slide) comes from the index, never from a model.
- Page numbers of a Word file are not stored in the file. They are given only when the wording was found on
  exactly one page of a PDF export that the user connected.
"""
import difflib
import hashlib
import json
import math
import mimetypes
import operator
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import Counter

from . import ai, db, exports, indexer, ooxml, paths, integrity
from . import docx as docx_writer
from .api import _open, fts_query, need
from .web import HttpError, Response, route

KINDS = {"docx": "Word document", "pptx": "PowerPoint presentation"}
APPS = {"docx": "Microsoft Word", "pptx": "Microsoft PowerPoint"}
ROLES = ["manuscript", "presentation", "other"]
TEXT_KINDS = ("paragraph", "heading", "caption", "reference", "title", "body", "notes", "footnote")
EDITABLE = {"docx": ("paragraph", "heading", "caption", "reference"), "pptx": ("title", "body", "caption", "reference", "notes")}
_stop = threading.Event()
_sync_lock = threading.RLock()


def thash(text):
    return hashlib.sha1(re.sub(r"\s+", " ", text or "").strip().encode("utf-8", "replace")).hexdigest()[:16]


def _meta(b):
    m = b.get("meta")
    return m if isinstance(m, dict) else json.loads(m or "{}")


def where(kind, b):
    """The place of a block in words. Built from the index only."""
    k = b["kind"]
    if kind == "pptx":
        s = f"Slide {b['unit']}"
        if k == "title":
            return s + ", title"
        if k == "notes":
            return s + f", speaker notes, paragraph {b['para']}"
        if k in ("table", "image"):
            return s + (", table" if k == "table" else ", picture")
        shape = _meta(b).get("shape")
        return s + (f", “{shape}”" if shape else "") + f", paragraph {b['para']}"
    sec = f"section “{b['section']}”" if b["section"] else "before the first heading"
    if k == "heading":
        return f"Heading “{b['text'][:90]}”"
    if k == "footnote":
        return f"{'Endnote' if b['section'] == 'Endnotes' else 'Footnote'} {b['para']}"
    if k in ("table", "image"):
        return ("Table in " if k == "table" else "Picture in ") + sec + (f", after paragraph {b['para']}" if b["para"] else "")
    out = sec[0].upper() + sec[1:] + f", paragraph {b['para']}"
    if b.get("page"):
        out += f" (PDF export, page {b['page']})"
    return out


def versions_dir(fid):
    return os.path.join(paths.data_dir(), "working-versions", str(fid))


def lock_files(path):
    """Lock files that Word and PowerPoint write next to a file while it is open."""
    d, n = os.path.split(path)
    return [c for c in dict.fromkeys(["~$" + n, "~$" + n[2:], ".~lock." + n + "#"]) if os.path.exists(os.path.join(d, c))]


def _row(fid):
    return need(db.one("SELECT * FROM wd_files WHERE id=?", (fid,)), "Working document")


def _blocks(fid, extra=""):
    return db.q(f"SELECT * FROM wd_blocks WHERE file_id=? {extra} ORDER BY seq", (fid,))


def _pdf_pages(doc_id, blocks):
    """Page of each paragraph in the PDF export: only when its opening words stand on exactly one page."""
    if not doc_id:
        return
    pages = [(p["page_index"], ai._letters(p["text"])[0]) for p in db.q("SELECT page_index, text FROM pages WHERE doc_id=? ORDER BY page_index", (doc_id,))]
    for b in blocks:
        if b["kind"] not in ("paragraph", "heading", "caption", "reference"):
            continue
        key = ai._letters(b["text"][:140])[0]
        if len(key) < 24:
            continue
        hits = [pi for pi, t in pages if key in t]
        if len(hits) == 1:
            b["page"] = hits[0] + 1


def _take_version(f, reason, copy, note=""):
    """Keeps the state that is indexed right now. `copy` also stores the file itself (needed for restoring)."""
    if not f["sha256"]:
        return None
    old = db.one("SELECT id, stored FROM wd_versions WHERE file_id=? AND sha256=? ORDER BY id DESC", (f["id"], f["sha256"]))
    if old and (old["stored"] or not copy):
        return old["id"]
    stored = ""
    if copy:
        os.makedirs(versions_dir(f["id"]), exist_ok=True)
        stored = f"{time.strftime('%Y%m%d-%H%M%S')}-{f['sha256'][:8]}.{f['kind']}"
        dest = os.path.join(versions_dir(f["id"]), stored)
        shutil.copy2(f["path"], dest)
        if indexer.sha256(dest) != f["sha256"]:    # the file changed while it was being copied
            os.remove(dest)
            raise HttpError(409, "The file changed while a copy was being made. Try again in a moment.")
    blocks = [{k: b[k] for k in ("kind", "level", "unit", "para", "section", "text")} | {"meta": _meta(b)} for b in _blocks(f["id"])]
    words = sum(len(b["text"].split()) for b in blocks if b["kind"] in TEXT_KINDS)
    if old:
        db.update("wd_versions", old["id"], {"stored": stored})
        return old["id"]
    return db.insert("wd_versions", {"file_id": f["id"], "taken_at": db.now(), "reason": reason, "sha256": f["sha256"], "size": f["size"],
                                     "mtime": f["mtime"], "stored": stored, "blocks": json.dumps(blocks), "words": words, "note": note})


def sync(fid, force=False):
    """Looks at the original and re-reads it when it was saved since the last look. Never writes to it."""
    with _sync_lock:
        f = db.one("SELECT * FROM wd_files WHERE id=?", (fid,))
        if not f:
            return {"changed": False}
        try:
            st = os.stat(f["path"])
        except OSError:
            if f["status"] != "missing":
                db.update("wd_files", fid, {"status": "missing"})
            return {"changed": False, "missing": True}
        if not force and f["status"] == "present" and f["size"] == st.st_size and f["mtime"] == st.st_mtime and f["index_state"] == "ok":
            return {"changed": False}
        sha = indexer.sha256(f["path"])
        if not force and sha == f["sha256"] and f["index_state"] == "ok":
            db.update("wd_files", fid, {"status": "present", "size": st.st_size, "mtime": st.st_mtime})
            return {"changed": False}
        try:
            parsed = ooxml.parse(f["path"], f["kind"])
        except Exception as e:
            settled = time.time() - st.st_mtime > 120          # a file that is still being saved is tried again
            db.update("wd_files", fid, {"status": "present", "index_state": "error",
                                        "index_error": f"The file could not be read ({type(e).__name__}: {e}). It may be open and half saved, or damaged.",
                                        **({"size": st.st_size, "mtime": st.st_mtime} if settled else {})})
            return {"changed": False, "error": True}
        blocks = parsed["blocks"]
        _pdf_pages(f["pdf_doc_id"], blocks)
        changed = bool(f["sha256"]) and sha != f["sha256"]
        t = db.now()
        with db.tx():
            c = db.conn()
            c.execute("DELETE FROM wd_blocks WHERE file_id=?", (fid,))
            c.executemany("INSERT INTO wd_blocks (file_id,seq,kind,level,unit,para,section,text,thash,ref,page,meta) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                          [(fid, i, b["kind"], b.get("level"), b.get("unit") or 0, b.get("para"), b.get("section") or "", b["text"], thash(b["text"]),
                            b.get("ref") or "", b.get("page"), json.dumps(b.get("meta") or {})) for i, b in enumerate(blocks)])
        db.update("wd_files", fid, {"status": "present", "size": st.st_size, "mtime": st.st_mtime, "sha256": sha, "index_state": "ok",
                                    "index_error": "", "indexed_at": t, "meta": json.dumps(parsed["meta"]),
                                    **({"changed_at": t} if changed else {})})
        if f["keep_versions"]:
            try:
                _take_version(db.one("SELECT * FROM wd_files WHERE id=?", (fid,)), "change", True)
            except Exception as e:
                db.log("warn", f"Working document: a version could not be kept ({e})", path=f["path"])
        return {"changed": changed}


def _watch():
    while not _stop.wait(float(os.environ.get("DR_WD_INTERVAL", 15))):
        try:
            for r in db.q("SELECT id FROM wd_files"):
                sync(r["id"])
        except Exception:
            pass


def start():
    _stop.clear()
    threading.Thread(target=_watch, daemon=True, name="working-documents").start()


def stop():
    _stop.set()


def _candidates(f):
    """A missing file may only have been renamed: files of the same kind and content in the same folder."""
    d = os.path.dirname(f["path"])
    out = []
    try:
        for n in sorted(os.listdir(d)):
            p = os.path.join(d, n)
            if n.lower().endswith("." + f["kind"]) and not n.startswith(("~$", ".")) and os.path.isfile(p) and os.path.getsize(p) == f["size"]:
                if indexer.sha256(p) == f["sha256"]:
                    out.append(p)
    except OSError:
        pass
    return out[:5]


def _file(fid, full=False):
    f = _row(fid)
    f["meta"] = json.loads(f["meta"] or "{}")
    f["filename"] = os.path.basename(f["path"])
    f["name"] = f["label"] or f["filename"]
    f["kind_label"], f["app"] = KINDS[f["kind"]], APPS[f["kind"]]
    f["open_elsewhere"] = lock_files(f["path"]) if f["status"] == "present" else []
    c = db.one("""SELECT COUNT(*) AS blocks, COALESCE(MAX(unit),0) AS units,
        COALESCE(SUM(CASE WHEN kind IN ('paragraph','caption','reference','body','notes') THEN 1 ELSE 0 END),0) AS paragraphs
        FROM wd_blocks WHERE file_id=?""", (fid,))
    f.update(n_blocks=c["blocks"], n_units=c["units"], n_paragraphs=c["paragraphs"], words=f["meta"].get("words", 0),
             n_versions=db.val("SELECT COUNT(*) FROM wd_versions WHERE file_id=?", (fid,)),
             n_revisions=db.val("SELECT COUNT(*) FROM wd_revisions WHERE file_id=? AND status IN ('pending','approved')", (fid,)),
             n_links=db.val("SELECT COUNT(*) FROM wd_links WHERE file_id=?", (fid,)))
    f["candidates"] = _candidates(f) if f["status"] == "missing" and f["sha256"] else []
    f["pdf"] = None
    if f["pdf_doc_id"]:
        d = db.one("SELECT id, title, filename, mtime, status FROM documents WHERE id=?", (f["pdf_doc_id"],))
        if d:
            f["pdf"] = {"id": d["id"], "title": d["title"] or d["filename"], "older_than_file": bool(d["mtime"] and f["mtime"] and d["mtime"] < f["mtime"]),
                        "matched": db.val("SELECT COUNT(*) FROM wd_blocks WHERE file_id=? AND page IS NOT NULL", (fid,))}
    if full:
        if f["kind"] == "docx":
            f["outline"] = [{"id": b["id"], "seq": b["seq"], "level": b["level"], "text": b["text"], "unit": b["unit"]}
                            for b in _blocks(fid, "AND kind='heading'")]
        else:
            f["outline"] = db.q("""SELECT unit AS n, MAX(section) AS title, SUM(kind='notes') AS notes, SUM(kind='image') AS pictures,
                COUNT(*) AS blocks FROM wd_blocks WHERE file_id=? GROUP BY unit ORDER BY unit""", (fid,))
        f["edits"] = db.q("SELECT id, applied_at, summary, undone_at, sha_after FROM wd_edits WHERE file_id=? ORDER BY id DESC LIMIT 20", (fid,))
        for e in f["edits"]:
            e["can_undo"] = not e["undone_at"] and e["sha_after"] == f["sha256"]
    return f


def _block_out(f, b, links=None, revs=None):
    b["meta"] = _meta(b)
    b["where"] = where(f["kind"], b)
    b["editable"] = b["kind"] in EDITABLE[f["kind"]] and bool(b["ref"])
    if links is not None:
        b["n_links"] = links.get(b["thash"], 0)
    if revs is not None:
        b["n_revisions"] = revs.get(b["thash"], 0)
    return b


# ------------------------------------------------------------------ connect, list, refresh, reconnect, open

def _norm_path(path):
    path = os.path.abspath(os.path.expanduser((path or "").strip()))
    ext = path.rsplit(".", 1)[-1].lower() if "." in os.path.basename(path) else ""
    if os.path.basename(path).startswith("~$"):
        raise HttpError(400, "That is a lock file that Word or PowerPoint writes while a document is open. Choose the document itself.")
    if ext in ("doc", "ppt"):
        raise HttpError(400, f"Old .{ext} files cannot be read. Save it as .{ext}x in {'Word' if ext == 'doc' else 'PowerPoint'} and connect that file.")
    if ext not in KINDS:
        raise HttpError(400, "Choose a Word document (.docx) or a PowerPoint presentation (.pptx).")
    if not os.path.isfile(path):
        raise HttpError(400, "That file does not exist or is not reachable right now.")
    return path, ext


@route("POST", "/api/wd/choose")
def wd_choose(req):
    """Opens the macOS file dialog for Word and PowerPoint files. Returns the chosen paths; nothing is connected yet."""
    if sys.platform != "darwin":
        raise HttpError(400, "The file dialog is only available on macOS. Type the file path instead.")
    pick = ('choose file with prompt "Choose Word or PowerPoint files to connect to this project" of type '
            '{"org.openxmlformats.wordprocessingml.document", "org.openxmlformats.presentationml.presentation"} with multiple selections allowed')
    tail = '\nset out to ""\nrepeat with f in fs\nset out to out & POSIX path of f & linefeed\nend repeat\nout'
    scripts = ['tell application "System Events"\nactivate\nset fs to %s\nend tell%s' % (pick, tail), "set fs to %s%s" % (pick, tail)]
    err = ""
    for script in scripts:
        try:
            r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            raise HttpError(408, "The file dialog timed out")
        if r.returncode == 0:
            return {"paths": [p for p in r.stdout.split("\n") if p.strip()]}
        err = (r.stderr or "").strip()
        if "-128" in err:
            return {"paths": []}
    raise HttpError(500, "The file dialog could not be opened (%s). Type the file path instead." % (err or "no details"))


@route("GET", "/api/projects/(?P<id>\\d+)/working-docs")
def wd_list(req):
    pid = int(req.params["id"])
    need(db.one("SELECT id FROM projects WHERE id=?", (pid,)), "Project")
    ids = [r["id"] for r in db.q("SELECT id FROM wd_files WHERE project_id=? ORDER BY CASE role WHEN 'manuscript' THEN 0 WHEN 'presentation' THEN 1 ELSE 2 END, id", (pid,))]
    for i in ids:
        sync(i)
    return [_file(i) for i in ids]


@route("POST", "/api/projects/(?P<id>\\d+)/working-docs")
def wd_connect(req):
    pid = int(req.params["id"])
    need(db.one("SELECT id FROM projects WHERE id=?", (pid,)), "Project")
    path, ext = _norm_path(req.body.get("path"))
    if db.val("SELECT 1 FROM wd_files WHERE project_id=? AND path=?", (pid, path)):
        raise HttpError(400, "That file is already connected to this project.")
    role = req.body.get("role")
    if role not in ROLES:
        want = "manuscript" if ext == "docx" else "presentation"
        role = want if not db.val("SELECT 1 FROM wd_files WHERE project_id=? AND role=?", (pid, want)) else "other"
    fid = db.insert("wd_files", {"project_id": pid, "path": path, "kind": ext, "role": role, "created_at": db.now()})
    sync(fid, force=True)
    return _file(fid, True)


@route("GET", "/api/wd/files/(?P<id>\\d+)")
def wd_get(req):
    sync(int(req.params["id"]))
    return _file(req.params["id"], True)


@route("PATCH", "/api/wd/files/(?P<id>\\d+)")
def wd_patch(req):
    fid, b = int(req.params["id"]), req.body
    f = _row(fid)
    d, extra = {}, {}
    if "label" in b:
        d["label"] = str(b["label"] or "").strip()[:200]
    if "role" in b:
        if b["role"] not in ROLES:
            raise HttpError(400, "Unknown role")
        d["role"] = b["role"]
    if "path" in b:                                # reconnect a moved or renamed file
        path, ext = _norm_path(b["path"])
        if ext != f["kind"]:
            raise HttpError(400, f"This record is a {KINDS[f['kind']]}. Connect the other file as a new working document.")
        if db.val("SELECT 1 FROM wd_files WHERE project_id=? AND path=? AND id!=?", (f["project_id"], path, fid)):
            raise HttpError(400, "That file is already connected to this project.")
        extra["same_content"] = bool(f["sha256"]) and indexer.sha256(path) == f["sha256"]
        d["path"] = path
    if "pdf_doc_id" in b:
        if b["pdf_doc_id"]:
            doc = need(db.one("SELECT id, ext FROM documents WHERE id=?", (b["pdf_doc_id"],)), "Document")
            if doc["ext"] != "pdf":
                raise HttpError(400, "Choose a PDF from the library: the PDF you exported from this Word file.")
        d["pdf_doc_id"] = b["pdf_doc_id"] or None
    if "keep_versions" in b:
        d["keep_versions"] = 1 if b["keep_versions"] else 0
    db.update("wd_files", fid, d)
    if "path" in d or "pdf_doc_id" in d:
        sync(fid, force=True)
    if d.get("keep_versions") and not f["keep_versions"]:
        sync(fid)
        cur = _row(fid)
        if cur["status"] == "present" and cur["sha256"]:
            _take_version(cur, "manual", True, "State when keeping versions was switched on")
    return {**_file(fid, True), **extra}


@route("DELETE", "/api/wd/files/(?P<id>\\d+)")
def wd_disconnect(req):
    """Removes the connection, the index and the copies this application made. The original file is not touched."""
    fid = int(req.params["id"])
    _row(fid)
    db.run("DELETE FROM wd_files WHERE id=?", (fid,))
    shutil.rmtree(versions_dir(fid), ignore_errors=True)


@route("POST", "/api/wd/files/(?P<id>\\d+)/refresh")
def wd_refresh(req):
    r = sync(int(req.params["id"]), force=bool(req.body.get("force")))
    return {**_file(req.params["id"], True), "changed": r.get("changed", False)}


def _present(fid):
    f = _row(fid)
    if not os.path.isfile(f["path"]):
        db.update("wd_files", fid, {"status": "missing"})
        raise HttpError(404, "The file is not where it was. Reconnect it to its new place.")
    return f


@route("POST", "/api/wd/files/(?P<id>\\d+)/open")
def wd_open(req):
    _open([_present(req.params["id"])["path"]])


@route("POST", "/api/wd/files/(?P<id>\\d+)/reveal")
def wd_reveal(req):
    _open(["-R", _present(req.params["id"])["path"]])


@route("GET", "/api/wd/files/(?P<id>\\d+)/blocks")
def wd_blocks(req):
    f = _row(req.params["id"])
    extra = ""
    if req.query.get("unit") not in (None, ""):
        extra = "AND unit=%d" % req.int("unit")
    links = {r["thash"]: r["n"] for r in db.q("SELECT thash, COUNT(*) AS n FROM wd_links WHERE file_id=? GROUP BY thash", (f["id"],))}
    revs = {r["thash"]: r["n"] for r in db.q("SELECT thash, COUNT(*) AS n FROM wd_revisions WHERE file_id=? AND status IN ('pending','approved') GROUP BY thash", (f["id"],))}
    return [_block_out(f, b, links, revs) for b in _blocks(f["id"], extra)]


@route("GET", "/api/wd/files/(?P<id>\\d+)/slides")
def wd_slides(req):
    """Shapes of every slide with their position, for the schematic preview. This is not PowerPoint's rendering."""
    f = _present(req.params["id"])
    if f["kind"] != "pptx":
        raise HttpError(400, "Only presentations have slides")
    try:
        p = ooxml.parse_pptx(f["path"], layout=True)
    except Exception as e:
        raise HttpError(400, f"The presentation could not be read ({e})")
    return {"aspect": p["meta"]["aspect"], "slides": p["slides"], "thumbnail": p["meta"].get("thumbnail") or ""}


@route("GET", "/api/wd/files/(?P<id>\\d+)/media")
def wd_media(req):
    f = _present(req.params["id"])
    name = req.query.get("name") or ""
    try:
        data = ooxml.media(f["path"], name)
    except Exception:
        raise HttpError(404, "Picture not found in the file")
    return Response(data, ctype=mimetypes.guess_type(name)[0] or "application/octet-stream", headers={"Cache-Control": "no-store"})


@route("GET", "/api/wd/files/(?P<id>\\d+)/render")
def wd_render(req):
    """A real rendering of one slide (or of the first page of a Word file) by macOS Quick Look. Made only on request.
    Quick Look draws the first slide of a file, so for slide n a temporary copy with that slide moved to the front
    is written into the Data folder, drawn, and deleted again. The original is only read."""
    f = _present(req.params["id"])
    n = req.int("n", 1) or 1
    if sys.platform != "darwin" or not shutil.which("qlmanage"):
        raise HttpError(400, "Rendered previews need macOS Quick Look.")
    if f["kind"] == "docx" and n != 1:
        raise HttpError(400, "Quick Look draws only the first page of a Word file.")
    cache = os.path.join(paths.data_dir(), "working-previews", str(f["id"]))
    os.makedirs(cache, exist_ok=True)
    sha = f["sha256"] or indexer.sha256(f["path"])
    png = os.path.join(cache, f"{sha[:12]}-{n}.png")
    if not os.path.isfile(png):
        for old in os.listdir(cache):               # previews of earlier states of the file are of no use any more
            if not old.startswith(sha[:12]):
                os.remove(os.path.join(cache, old))
        src, tmp = f["path"], None
        try:
            if n > 1:
                pkg = ooxml.Package(f["path"])
                ooxml.pptx_move(pkg, n, 1)
                tmp = src = os.path.join(cache, f"render-{n}.pptx")
                with open(tmp, "wb") as fh:
                    fh.write(pkg.to_bytes())
            r = subprocess.run(["qlmanage", "-t", "-s", "1400", "-o", cache, src], capture_output=True, text=True, timeout=60)
            made = os.path.join(cache, os.path.basename(src) + ".png")
            if not os.path.isfile(made):
                raise HttpError(500, "Quick Look could not draw this file (%s)" % (r.stderr or r.stdout or "no details").strip()[:200])
            os.replace(made, png)
        except ooxml.Unsupported as e:
            raise HttpError(400, str(e))
        except subprocess.TimeoutExpired:
            raise HttpError(500, "Quick Look took too long")
        finally:
            if tmp and os.path.exists(tmp):
                os.remove(tmp)
    return Response(file=png, ctype="image/png", headers={"Cache-Control": "no-store"})


@route("GET", "/api/wd/search")
def wd_search(req):
    """Word search over the connected documents of a project. No AI involved."""
    fq = fts_query(req.query.get("q") or "")
    if not fq or not db.has_fts5():
        return []
    w, args = ["wd_blocks_fts MATCH ?"], [fq]
    if req.query.get("file"):
        w.append("b.file_id=?")
        args.append(req.int("file"))
    if req.query.get("project"):
        w.append("f.project_id=?")
        args.append(req.int("project"))
    rows = db.q(f"""SELECT b.*, f.kind AS fkind, f.label, f.path, snippet(wd_blocks_fts, 0, '[[', ']]', ' … ', 24) AS snippet
        FROM wd_blocks_fts JOIN wd_blocks b ON b.id=wd_blocks_fts.rowid JOIN wd_files f ON f.id=b.file_id
        WHERE {' AND '.join(w)} ORDER BY bm25(wd_blocks_fts) LIMIT 60""", args)
    for r in rows:
        r["where"] = where(r["fkind"], r)
        r["file_name"] = r.pop("label") or os.path.basename(r.pop("path"))
        r["meta"] = _meta(r)
    return rows


# ------------------------------------------------------------------ questions with exact places

STOP = set("""about above after again against also among because been before being between both could does doing down during each
from further have having here into itself just more most other over same should some such than that their theirs them then there these
they this those through under until very were what when where which while with would your yours within without will shall might must
upon thus hence however therefore whereas using used based figure table slide chapter section these those does into onto many much""".split())


def _terms(text, n=4):
    return [w for w in dict.fromkeys(re.findall(r"[^\W\d_]{%d,}" % n, (text or "").lower())) if w not in STOP]


def _rank(question, blocks, k):
    """The k blocks that fit a question best: by words, and by meaning when an embedding model is set up."""
    words = _terms(question, 3)
    n = len(blocks) or 1
    df = Counter(w for b in blocks for w in set(re.findall(r"[^\W\d_]{3,}", b["text"].lower())) if w in words)
    scored = []
    for i, b in enumerate(blocks):
        c = Counter(re.findall(r"[^\W\d_]{3,}", (b["text"] + " " + b["section"]).lower()))
        s = sum((1 + math.log(c[w])) * math.log(1 + n / (1 + df[w])) for w in words if c[w])
        scored.append((s, i))
    by_words = [i for s, i in sorted(scored, key=lambda x: -x[0]) if s > 0]
    rank = {i: 1 / (60 + r) for r, i in enumerate(by_words[:60])}
    warning = ""
    c = ai.conf()
    if c["enabled"] and c["embed_model"] and blocks:
        pool = (by_words[:300] + [i for i in range(len(blocks)) if i not in set(by_words[:300])])[:400]
        try:
            qv = ai.embed([question], "query")[0]
            vecs = []
            for at in range(0, len(pool), 64):
                vecs += ai.embed([blocks[i]["text"][:1500] for i in pool[at:at + 64]], "document")
            sims = sorted(((sum(map(operator.mul, qv, v)), i) for i, v in zip(pool, vecs) if len(v) == len(qv)), reverse=True)
            for r, (_, i) in enumerate(sims[:60]):
                rank[i] = rank.get(i, 0) + 1 / (60 + r)
        except HttpError as e:
            warning = "Passages were found by word search only (" + e.message + ")"
    top = sorted(rank, key=lambda i: -rank[i])[:k]
    return [blocks[i] for i in sorted(top)], warning


def _scope_blocks(body):
    """The blocks a question is about. Returns (files by id, blocks, label)."""
    scope = body.get("scope") or {}
    kind = scope.get("kind") or "file"
    if kind == "project":
        ids = [int(x) for x in scope.get("file_ids") or []] or [r["id"] for r in db.q("SELECT id FROM wd_files WHERE project_id=?", (body.get("project_id"),))]
        label = "all connected documents" if not scope.get("file_ids") else f"{len(ids)} connected documents"
    else:
        ids = [int(body.get("file_id") or scope.get("file_id") or 0)]
        label = ""
    files = {i: _file(i) for i in ids}
    if not files:
        raise HttpError(400, "No working document is connected yet.")
    blocks = []
    for i, f in files.items():
        extra = "AND kind IN ('paragraph','heading','caption','reference','title','body','notes','footnote','table')"
        unit_word = "slide" if f["kind"] == "pptx" else "chapter"
        if kind == "unit":
            extra += " AND unit=%d" % int(scope.get("unit", 0))
            label = f"{unit_word} {int(scope.get('unit', 0))} of “{f['name']}”"
        elif kind == "range":
            lo, hi = sorted((int(scope.get("from", 1)), int(scope.get("to", 1))))
            extra += " AND unit BETWEEN %d AND %d" % (lo, hi)
            label = f"{unit_word}s {lo} to {hi} of “{f['name']}”"
        elif kind == "blocks":
            sel = [int(x) for x in scope.get("block_ids") or []]
            if not sel:
                raise HttpError(400, "Select at least one paragraph first")
            extra += " AND id IN (%s)" % ",".join(map(str, sel))
            label = f"{len(sel)} selected paragraph{'s' if len(sel) != 1 else ''} of “{f['name']}”"
        elif kind == "file":
            label = f"the whole of “{f['name']}”"
        for b in _blocks(i, extra):
            b["fkind"], b["file_name"] = f["kind"], f["name"]
            blocks.append(b)
    if not blocks:
        raise HttpError(400, "There is no text in that part of the document.")
    return files, blocks, label


def _sources(blocks):
    """Blocks in the shape `ai.verify_evidence` expects. The place of each comes from the index."""
    out = []
    for n, b in enumerate(blocks, 1):
        place = where(b["fkind"], b)
        out.append({"n": n, "doc_id": None, "page_index": b["seq"], "page": b["seq"] + 1, "place": place, "title": b["file_name"], "cite": "",
                    "headings": [b["section"]] if b["section"] else [], "printed_label": "", "printed_status": "", "text": b["text"],
                    "found_by": "in scope", "similarity": None, "block": b})
    return out


def _ask_model(sources, task, extra_rules="", what="working document question"):
    """One grounded model call in the document assistant's format. Quotations are verified by `ai.verify_evidence`."""
    block = "\n\n".join("[S%d] (%s)\n%s" % (s["n"], (s.get("label") or s["place"]).replace("(", "[").replace(")", "]"), s["text"]) for s in sources)
    msgs = [{"role": "system", "content": ai.DOC_RULES + extra_rules}, {"role": "user", "content": f"Passages:\n\n{block}\n\nTask: {task}"}]
    t0 = time.time()
    reply, provider, model = ai.chat(msgs, what, ai.DOC_SCHEMA, max_tokens=1600)
    r = ai._json_reply(reply)
    plain = [{k: v for k, v in s.items() if k != "block"} for s in sources]
    if isinstance(r, dict) and isinstance(r.get("answer"), str):
        answer, interp, sufficient = r["answer"].strip(), str(r.get("interpretation") or "").strip(), bool(r.get("sufficient", True))
        kept, dropped = ai.verify_evidence(r.get("evidence"), plain)
    else:
        answer, interp, sufficient = reply, "", True
        kept, dropped = ai.verify_evidence([{"source": (x["tags"] or [0])[0], "quote": x["text"], "relation": ""} for x in ai.check_answer(reply, plain)["quotes"]], plain)
    return {"answer": answer, "interpretation": interp, "sufficient": sufficient, "kept": kept, "dropped": dropped, "provider": provider,
            "model": model, "seconds": round(time.time() - t0, 1)}


def _block_evidence(kept, sources):
    by = {s["n"]: s for s in sources}
    out = []
    for e in kept:
        b = by[e["n"]]["block"]
        out.append({"quote": e["quote"], "relation": e["relation"], "block_id": b["id"], "file_id": b["file_id"], "file_name": b["file_name"],
                    "file_kind": b["fkind"], "kind": b["kind"], "unit": b["unit"], "para": b["para"], "section": b["section"],
                    "where": where(b["fkind"], b), "page": b.get("page")})
    return out


def _answer(row):
    row["evidence"], row["meta"] = json.loads(row["evidence"]), json.loads(row["meta"])
    return row


@route("POST", "/api/wd/ask")
def wd_ask(req):
    """A question about a chapter, selected paragraphs, a slide, a slide range, a whole file or all connected files."""
    c = ai._on()
    q = (req.body.get("question") or "").strip()
    if not q:
        raise HttpError(400, "Type a question")
    files, blocks, label = _scope_blocks(req.body)
    warning = ""
    if len(blocks) > 40 or sum(len(b["text"]) for b in blocks) > 9000:
        blocks, warning = _rank(q, [b for b in blocks if b["kind"] != "heading"] or blocks, max(int(c["top_k"]), 12))
    sources = _sources(blocks)
    r = _ask_model(sources, q, " The passages come from the researcher's own manuscript or slides.")
    evidence = _block_evidence(r["kept"], sources)
    meta = {"scope": label, "sufficient": r["sufficient"], "dropped": r["dropped"], "interpretation": r["interpretation"], "warning": warning,
            "seconds": r["seconds"], "passages": len(sources), "unsupported": r["sufficient"] and not evidence}
    fid = int(req.body["file_id"]) if req.body.get("file_id") else None
    pid = next(iter(files.values()))["project_id"]
    aid = db.insert("wd_answers", {"project_id": pid, "file_id": fid, "kind": "ask", "question": q, "answer": r["answer"], "evidence": json.dumps(evidence),
                                   "meta": json.dumps(meta), "provider": r["provider"], "model": r["model"], "created_at": db.now()})
    return _answer(db.one("SELECT * FROM wd_answers WHERE id=?", (aid,)))


@route("GET", "/api/wd/answers")
def wd_answers(req):
    w, args = ["1=1"], []
    for col in ("project_id", "file_id", "kind"):
        if req.query.get(col):
            w.append(f"{col}=?")
            args.append(req.query[col])
    return [_answer(r) for r in db.q(f"SELECT * FROM wd_answers WHERE {' AND '.join(w)} ORDER BY id DESC LIMIT 40", args)]


@route("DELETE", "/api/wd/answers/(?P<id>\\d+)")
def wd_answer_delete(req):
    db.run("DELETE FROM wd_answers WHERE id=?", (req.params["id"],))


# ------------------------------------------------------------------ research evidence for a paragraph or slide

def _or_query(terms):
    return " OR ".join('"%s"' % t for t in terms[:18])


def find_evidence(text, with_ai=False):
    """Material in the research database that may support a statement: library passages, saved quotations, notes,
    precedents, coded interview passages (anonymous) and concepts of the knowledge graph. Search only; the optional
    AI step picks quotations out of the found passages, and each one is checked word for word."""
    terms = _terms(text, 5)[:24]
    low = text.lower()
    out = {"passages": [], "quotations": [], "notes": [], "precedents": [], "interviews": [], "concepts": [], "warning": "", "ai": None}
    if not terms:
        return out
    c = ai.conf()
    try:
        out["passages"], out["warning"] = ai.retrieve(text[:700], 8, semantic=bool(c["enabled"]))
    except HttpError as e:
        out["warning"] = e.message
    if db.has_fts5():
        fq = _or_query(terms)
        out["quotations"] = db.q("""SELECT a.id, a.doc_id, a.page_index, a.text, a.comment, a.kind, a.printed_page, a.printed_verified,
            d.title, d.filename, d.authors, d.year, d.ext FROM annotations_fts JOIN annotations a ON a.id=annotations_fts.rowid
            JOIN documents d ON d.id=a.doc_id WHERE annotations_fts MATCH ? AND a.kind IN ('quote','highlight') AND length(a.text) > 0
            ORDER BY bm25(annotations_fts) LIMIT 8""", (fq,))
        for a in out["quotations"]:
            a["cite"], a["page_ref"] = exports.cite(a), exports.page_ref(a)
        out["notes"] = db.q("""SELECT n.id, n.title, n.kind, n.verified, substr(n.body, 1, 320) AS excerpt FROM notes_fts
            JOIN notes n ON n.id=notes_fts.rowid WHERE notes_fts MATCH ? ORDER BY bm25(notes_fts) LIMIT 6""", (fq,))
    tset = set(terms)

    def overlap(s):
        return len(tset & set(_terms(s, 5)))
    for p in db.q("SELECT id, name, architect, location, year, typology, description FROM precedents"):
        named = len(p["name"]) >= 4 and p["name"].lower() in low
        n = overlap(" ".join(str(p[k] or "") for k in ("name", "typology", "description", "location")))
        if named or n >= 3:
            out["precedents"].append({**p, "named": named, "shared_terms": n})
    out["precedents"] = sorted(out["precedents"], key=lambda p: (-p["named"], -p["shared_terms"]))[:6]
    for s in db.q("""SELECT s.id, s.text, s.note, s.interview_id, i.date, p.code, p.consent, k.name AS theme FROM iv_segments s
            JOIN iv_interviews i ON i.id=s.interview_id LEFT JOIN iv_participants p ON p.id=i.participant_id
            LEFT JOIN iv_codes k ON k.id=s.code_id"""):
        n = overlap(s["text"])
        if n >= 3:
            out["interviews"].append({**s, "shared_terms": n})   # participant code only: names never leave the interviews module
    out["interviews"] = sorted(out["interviews"], key=lambda s: -s["shared_terms"])[:6]
    for k in db.q("SELECT id, kind, label, description FROM kg_nodes WHERE ref_id IS NULL AND length(label) >= 4"):
        if k["label"].lower() in low:
            out["concepts"].append(k)
    if with_ai:
        ai._on()
        src = [dict(s) for s in out["passages"]]
        for a in out["quotations"]:
            d = {"id": a["doc_id"], "title": a["title"], "filename": a["filename"], "authors": a["authors"], "year": a["year"], "ext": a["ext"]}
            s = ai._source(len(src) + 1, d, a["page_index"], a["text"], "saved quotation")
            s["annotation_id"] = a["id"]
            src.append(s)
        for i, s in enumerate(src, 1):
            s["n"] = i
        if not src:
            out["ai"] = {"answer": "Nothing was found in the library to check against.", "evidence": [], "dropped": [], "sufficient": False}
        else:
            for s in src:
                s["block"] = None
            r = _ask_model(src, "Which of these passages from the research library support, qualify or contradict this statement from my own "
                                "manuscript or slide? Statement: " + text[:1500],
                           " Say for each quote whether it supports, qualifies or contradicts the statement.", "evidence for working document")
            out["ai"] = {"answer": r["answer"], "evidence": r["kept"], "dropped": r["dropped"], "sufficient": r["sufficient"],
                         "interpretation": r["interpretation"], "provider": r["provider"], "model": r["model"]}
    return out


@route("POST", "/api/wd/evidence")
def wd_evidence(req):
    b = need(db.one("SELECT b.*, f.kind AS fkind FROM wd_blocks b JOIN wd_files f ON f.id=b.file_id WHERE b.id=?", (req.body.get("block_id"),)), "Paragraph")
    r = find_evidence(b["text"], bool(req.body.get("ai")))
    r["block"] = {"id": b["id"], "text": b["text"], "where": where(b["fkind"], b)}
    r["links"] = _links(b["file_id"], b["thash"])
    return r


def _links(fid, th=None):
    f = _row(fid)
    rows = db.q("SELECT l.*, d.title AS doc_title, d.filename AS doc_filename FROM wd_links l LEFT JOIN documents d ON d.id=l.doc_id "
                "WHERE l.file_id=?" + (" AND l.thash=?" if th else "") + " ORDER BY l.id", (fid, th) if th else (fid,))
    now = {b["thash"]: b for b in _blocks(fid)}
    for r in rows:
        b = now.get(r["thash"])
        r["current"] = bool(b)                     # false: the paragraph was reworded or removed since the link was made
        r["block_id"] = b["id"] if b else None
        r["place_now"] = where(f["kind"], b) if b else ""
    return rows


@route("GET", "/api/wd/files/(?P<id>\\d+)/links")
def wd_links(req):
    return _links(int(req.params["id"]))


@route("POST", "/api/wd/links")
def wd_link_create(req):
    b = req.body
    blk = need(db.one("SELECT b.*, f.kind AS fkind FROM wd_blocks b JOIN wd_files f ON f.id=b.file_id WHERE b.id=?", (b.get("block_id"),)), "Paragraph")
    kind = b.get("target_kind")
    if kind not in ("passage", "quotation", "note", "precedent", "interview", "concept"):
        raise HttpError(400, "Unknown kind of evidence")
    doc_id, page, quote, label = b.get("doc_id"), b.get("page_index"), str(b.get("quote") or ""), str(b.get("label") or "")[:300]
    if kind == "quotation":                        # wording and page come from the saved quotation, not from the request
        a = need(db.one("SELECT a.*, d.title, d.filename, d.authors, d.year FROM annotations a JOIN documents d ON d.id=a.doc_id WHERE a.id=?", (b.get("target_id"),)), "Quotation")
        doc_id, page, quote, label = a["doc_id"], a["page_index"], a["text"], exports.cite(a)
    elif kind == "passage":                        # a quotation from a library page must stand on that page
        text = db.val("SELECT text FROM pages WHERE doc_id=? AND page_index=?", (doc_id, page))
        span = ai.locate(quote, text or "") if quote else None
        if text is None or (quote and not span):
            raise HttpError(400, "That wording was not found on the named page, so the link was not saved.")
        quote = text[span[0]:span[1]] if span else ""
    lid = db.insert("wd_links", {"file_id": blk["file_id"], "thash": blk["thash"], "block_text": blk["text"], "place": where(blk["fkind"], blk),
                                 "target_kind": kind, "target_id": b.get("target_id"), "doc_id": doc_id, "page_index": page, "quote": quote,
                                 "label": label, "origin": "ai" if b.get("origin") == "ai" else "mine", "note": str(b.get("note") or ""), "created_at": db.now()})
    return next(x for x in _links(blk["file_id"], blk["thash"]) if x["id"] == lid)


@route("DELETE", "/api/wd/links/(?P<id>\\d+)")
def wd_link_delete(req):
    db.run("DELETE FROM wd_links WHERE id=?", (req.params["id"],))


# ------------------------------------------------------------------ manuscript against presentation

CITE_RE = re.compile(r"\b([A-Z][A-Za-z'’\-]{2,})(?:\s+(?:et al\.?|(?:and|&)\s+[A-Z][A-Za-z'’\-]+))?,?\s*\(?((?:19|20)\d{2})[a-z]?\b")
NOT_AUTHORS = set("""In Since By During From Until Before After Between The Figure Table Chapter Section Slide January February March
April May June July August September October November December And Spring Summer Autumn Winter Fall Around About Early Late Year""".split())
NUM_RE = re.compile(r"\b\d+(?:[.,]\d+)?\s?(?:%|percent|°C|kWh|MWh|m²|m2|kg|km|mm|cm|years?|days?|hours?|months?|weeks?)(?!\w)")
CLAIM_RE = re.compile(r"\d+(?:[.,]\d+)?\s?%|\b(studies show|research shows?|it is well known|proves?|proven|demonstrates?|"
                      r"significant(?:ly)?|evidence (?:shows|suggests)|according to|has been shown)\b", re.I)


def _cites(blocks):
    out = {}
    for b in blocks:
        for m in CITE_RE.finditer(b["text"]):
            if m.group(1) not in NOT_AUTHORS:
                out.setdefault((m.group(1), m.group(2)), b)
        for c in _meta(b).get("cites") or []:
            who = (c.get("authors") or "").split(";")[0].strip()
            if who and c.get("year"):
                out.setdefault((who, c["year"]), b)
    return out


def _us(w):
    w = re.sub(r"is(e|ed|es|ing|ation|ations)$", r"iz\1", w)
    w = re.sub(r"our(s|ed|ing)?$", lambda m: "or" + (m.group(1) or ""), w)
    return re.sub(r"tre(s)?$", lambda m: "ter" + (m.group(1) or ""), w)


def compare(fa, fb, with_ai=False):
    """Checks a manuscript (a) against a presentation (b). Everything except the optional AI part is counted by code
    and is a list of things to look at, not a verdict."""
    A = [b for b in _blocks(fa["id"]) if b["kind"] in TEXT_KINDS]
    B = [b for b in _blocks(fb["id"]) if b["kind"] in TEXT_KINDS]
    for b in A:
        b["fkind"], b["file_name"] = fa["kind"], fa["name"]
    for b in B:
        b["fkind"], b["file_name"] = fb["kind"], fb["name"]

    def item(b, **extra):
        return {"block_id": b["id"], "file_id": b["file_id"], "where": where(b["fkind"], b), "text": b["text"][:400], **extra}
    ta, tb = " \n".join(b["text"] for b in A), " \n".join(b["text"] for b in B)
    la, lb = ta.lower(), tb.lower()
    wa = Counter(w for w in re.findall(r"[^\W\d_]{6,}", la) if w not in STOP)
    wb = Counter(w for w in re.findall(r"[^\W\d_]{6,}", lb) if w not in STOP)
    stem_a, stem_b = {w.rstrip("s") for w in wa}, {w.rstrip("s") for w in wb}
    only_a = [{"term": w, "count": n} for w, n in wa.most_common() if n >= 4 and w.rstrip("s") not in stem_b][:20]
    only_b = [{"term": w, "count": n} for w, n in wb.most_common() if n >= 2 and w.rstrip("s") not in stem_a][:20]
    # terminology: the same letters written differently (hyphen, space, one word), and British against American spelling
    forms = {}
    for side, text in ((0, ta), (1, tb)):
        toks = re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", text)
        cand = [t for t in toks if "-" in t or len(t) >= 9]
        cand += [x + " " + y for x, y in zip(toks, toks[1:]) if len(x) >= 3 and len(y) >= 4 and x.lower() not in STOP and y.lower() not in STOP and "-" not in x + y]
        for t in cand:
            forms.setdefault(re.sub(r"[^a-z]", "", t.lower()), {}).setdefault(t.lower(), [0, 0])[side] += 1
    terminology = []
    for key, fs in forms.items():
        if len(fs) > 1 and any("-" in f or " " in f for f in fs):
            terminology.append({"forms": [{"form": f, "manuscript": c[0], "presentation": c[1]} for f, c in sorted(fs.items())], "why": "same words, written differently"})
    spell = {}
    for side, cnt in ((0, wa), (1, wb)):
        for w, n in cnt.items():
            spell.setdefault(_us(w), {}).setdefault(w, [0, 0])[side] += n
    for key, fs in spell.items():
        if len(fs) > 1:
            terminology.append({"forms": [{"form": f, "manuscript": c[0], "presentation": c[1]} for f, c in sorted(fs.items())], "why": "British and American spelling"})
    terminology = sorted(terminology, key=lambda t: -sum(f["manuscript"] + f["presentation"] for f in t["forms"]))[:30]
    # coverage: manuscript headings without a slide, slide titles without a place in the manuscript
    slides = {}
    for b in B:
        slides.setdefault(b["unit"], []).append(b["text"].lower())
    slide_text = {n: " ".join(t) for n, t in slides.items()}
    not_on_slides, not_in_manuscript = [], []
    top = fa["meta"].get("chapter_level", 1)
    for b in A:
        if b["kind"] == "heading" and b["level"] and b["level"] <= top + 1 and not ooxml.REFS_RE.match(b["text"]):
            hs = _terms(b["text"], 5)
            if hs and not any(sum(h in t for h in hs) >= max(1, math.ceil(len(hs) / 2)) for t in slide_text.values()):
                not_on_slides.append(item(b))
    for b in B:
        if b["kind"] == "title" and not ooxml.REFS_RE.match(b["text"]):
            hs = _terms(b["text"], 5)
            if hs and not any(h in la for h in hs):
                not_in_manuscript.append(item(b))
    # citations
    ca, cb = _cites(A), _cites(B)
    refs = [b["text"] for b in A if b["kind"] == "reference"]
    missing_refs = [item(b, citation=f"{who} {year}") for (who, year), b in ca.items()
                    if b["kind"] != "reference" and not any(who in r and year in r for r in refs)] if refs else []
    cites_only_slides = [item(b, citation=f"{who} {year}") for (who, year), b in cb.items() if (who, year) not in ca and not (who in ta and year in ta)]
    # figures on slides that the manuscript does not contain
    na = {re.sub(r"\s", "", m.group(0)).lower() for m in NUM_RE.finditer(ta)}
    numbers = []
    for b in B:
        for m in NUM_RE.finditer(b["text"]):
            if re.sub(r"\s", "", m.group(0)).lower() not in na:
                numbers.append(item(b, figure=m.group(0)))
    # statements that look like claims and carry no source
    linked = {r["thash"] for r in db.q("SELECT thash FROM wd_links WHERE file_id IN (?,?)", (fa["id"], fb["id"]))}
    unsupported = []
    for b in A:
        m = _meta(b)
        if (b["kind"] == "paragraph" and len(b["text"].split()) >= 12 and CLAIM_RE.search(b["text"]) and not m.get("cites") and not m.get("footnotes")
                and b["thash"] not in linked and not any(x.group(1) not in NOT_AUTHORS for x in CITE_RE.finditer(b["text"]))):
            unsupported.append(item(b, trigger=CLAIM_RE.search(b["text"]).group(0)))
    slide_has_source = {n: bool(re.search(r"\bsource\b|https?://", t) or any(x.group(1) not in NOT_AUTHORS for x in CITE_RE.finditer(" ".join(
        bb["text"] for bb in B if bb["unit"] == n)))) for n, t in slide_text.items()}
    for b in B:
        if b["kind"] == "body" and CLAIM_RE.search(b["text"]) and not slide_has_source.get(b["unit"]) and b["thash"] not in linked:
            unsupported.append(item(b, trigger=CLAIM_RE.search(b["text"]).group(0)))
    out = {"manuscript": {"id": fa["id"], "name": fa["name"], "words": fa["words"]}, "presentation": {"id": fb["id"], "name": fb["name"], "slides": fb["n_units"]},
           "sections_without_slide": not_on_slides[:60], "slides_without_section": not_in_manuscript[:60],
           "terms_only_in_manuscript": only_a, "terms_only_in_presentation": only_b, "terminology": terminology,
           "citations_without_reference": missing_refs[:60], "reference_list_found": bool(refs), "citations_only_on_slides": cites_only_slides[:40],
           "figures_only_on_slides": numbers[:40], "claims_without_source": unsupported[:60], "ai": None,
           "method": "Counted by the application from the indexed text. These are places to look at, not judgements: a missing word or "
                     "source may be deliberate, and patterns can miss or misread a citation."}
    if with_ai:
        ai._on()
        digest = []
        sec, buf = None, []

        def flush():
            if sec is not None and buf:
                first = dict(buf[0])
                first["text"] = " ".join(x["text"] for x in buf)[:420]
                digest.append(first)
        for b in A:
            if b["kind"] == "heading":
                flush()
                sec, buf = b, []
            elif b["kind"] == "paragraph" and sum(len(x["text"]) for x in buf) < 420:
                sec = sec or b
                buf.append(b)
        flush()
        per = {}
        for b in B:
            if b["kind"] in ("title", "body"):
                per.setdefault(b["unit"], []).append(b)
        for n, bs in sorted(per.items()):
            first = dict(bs[0])
            first["text"] = " / ".join(x["text"] for x in bs)[:420]
            digest.append(first)
        digest = digest[:60]
        src = _sources(digest)
        for s, b in zip(src, digest):
            s["label"] = ("Presentation, " if b["fkind"] == "pptx" else "Manuscript, ") + (f"slide {b['unit']}" if b["fkind"] == "pptx" else (f"section “{b['section']}”" if b["section"] else "opening"))
        r = _ask_model(src, "These passages are short extracts of my thesis manuscript and of my presentation about it. Compare the two: "
                            "name arguments that are stated differently, claims on slides that the manuscript extracts do not support, concepts "
                            "that appear in one and not in the other, and one or two ways to improve the narrative of the presentation.",
                       " For this task the answer may have up to ten short sentences, one observation per sentence.", "manuscript against presentation")
        out["ai"] = {"answer": r["answer"], "interpretation": r["interpretation"], "evidence": _block_evidence(r["kept"], src), "dropped": r["dropped"],
                     "provider": r["provider"], "model": r["model"],
                     "limits": "The model saw short extracts (the opening of each section and the text of each slide), not the whole files."}
    return out


@route("POST", "/api/wd/compare")
def wd_compare(req):
    fa, fb = _file(req.body.get("manuscript_id")), _file(req.body.get("presentation_id"))
    if fa["id"] == fb["id"]:
        raise HttpError(400, "Choose two different files")
    return compare(fa, fb, bool(req.body.get("ai")))


# ------------------------------------------------------------------ versions: keep, compare, restore

def _version_row(v, f):
    v.pop("blocks", None)
    v["has_copy"] = bool(v["stored"]) and os.path.isfile(os.path.join(versions_dir(f["id"]), v["stored"]))
    v["is_current"] = v["sha256"] == f["sha256"]
    return v


@route("GET", "/api/wd/files/(?P<id>\\d+)/versions")
def wd_versions(req):
    f = _row(req.params["id"])
    return [_version_row(v, f) for v in db.q("SELECT * FROM wd_versions WHERE file_id=? ORDER BY id DESC", (f["id"],))]


@route("POST", "/api/wd/files/(?P<id>\\d+)/versions")
def wd_version_take(req):
    """A version by hand. With `copy` a copy of the file is kept too, which is what restoring needs."""
    fid = int(req.params["id"])
    sync(fid)
    f = _present(fid)
    vid = _take_version(f, "manual", bool(req.body.get("copy")), str(req.body.get("note") or "")[:300])
    return _version_row(db.one("SELECT * FROM wd_versions WHERE id=?", (vid,)), f)


def diff_blocks(old, new, kind):
    """What was added, removed and reworded between two states of a file."""
    a, b = [x["text"] for x in old], [x["text"] for x in new]
    out = []

    def add(change, before=None, after=None):
        ref = after or before
        out.append({"change": change, "kind": ref["kind"], "where": where(kind, ref), "before": before["text"] if before else "", "after": after["text"] if after else ""})
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        olds, news = list(old[i1:i2]), list(new[j1:j2])
        while olds and news:
            best = max(((difflib.SequenceMatcher(None, olds[0]["text"], n["text"]).ratio(), k) for k, n in enumerate(news[:6])), default=(0, 0))
            if best[0] >= 0.5:
                for n in news[:best[1]]:
                    add("added", after=n)
                add("modified", olds[0], news[best[1]])
                news = news[best[1] + 1:]
            else:
                add("removed", olds[0])
            olds = olds[1:]
        for o in olds:
            add("removed", o)
        for n in news:
            add("added", after=n)
    words = lambda bs: sum(len(x["text"].split()) for x in bs if x["kind"] in TEXT_KINDS)
    return {"changes": out, "added": sum(c["change"] == "added" for c in out), "removed": sum(c["change"] == "removed" for c in out),
            "modified": sum(c["change"] == "modified" for c in out), "words_before": words(old), "words_after": words(new)}


@route("GET", "/api/wd/versions/(?P<id>\\d+)/diff")
def wd_version_diff(req):
    v = need(db.one("SELECT * FROM wd_versions WHERE id=?", (req.params["id"],)), "Version")
    f = _row(v["file_id"])
    against = req.query.get("against") or "current"
    old = json.loads(v["blocks"])
    if against == "current":
        new, label = _blocks(f["id"]), "the file as it is now"
    else:
        w = need(db.one("SELECT * FROM wd_versions WHERE id=? AND file_id=?", (against, f["id"])), "Version")
        new, label = json.loads(w["blocks"]), "the version of " + w["taken_at"]
        if w["id"] < v["id"]:
            old, new, label = new, old, "the version of " + v["taken_at"]
    return {**diff_blocks(old, new, f["kind"]), "from": v["taken_at"], "to": label}


@route("GET", "/api/wd/versions/(?P<id>\\d+)/file")
def wd_version_file(req):
    v = need(db.one("SELECT * FROM wd_versions WHERE id=?", (req.params["id"],)), "Version")
    p = os.path.join(versions_dir(v["file_id"]), v["stored"]) if v["stored"] else ""
    if not p or not os.path.isfile(p):
        raise HttpError(404, "No copy of the file was kept for this version")
    f = _row(v["file_id"])
    name = "%s (version %s).%s" % (os.path.basename(f["path"]).rsplit(".", 1)[0], v["taken_at"].replace(":", "-"), f["kind"])
    return Response(file=p, ctype="application/octet-stream", headers={"Content-Disposition": 'attachment; filename="%s"' % name.replace('"', "")})


@route("DELETE", "/api/wd/versions/(?P<id>\\d+)")
def wd_version_delete(req):
    v = need(db.one("SELECT * FROM wd_versions WHERE id=?", (req.params["id"],)), "Version")
    if db.val("SELECT 1 FROM wd_edits WHERE before_version=? AND undone_at IS NULL", (v["id"],)) and not req.query.get("force"):
        raise HttpError(400, "This version is the safety copy of an edit that can still be undone. Delete it only if you are sure.")
    if v["stored"]:
        try:
            os.remove(os.path.join(versions_dir(v["file_id"]), v["stored"]))
        except OSError:
            pass
    db.run("DELETE FROM wd_versions WHERE id=?", (v["id"],))


def _write_original(f, data, expect_sha):
    """Replaces the content of an original. Only called after an explicit approval. The new content is first written
    to a temporary file in the Data folder and checked; then the original is overwritten in place, so that its name,
    place, Finder tags and sharing stay as they are."""
    locks = lock_files(f["path"])
    if locks:
        raise HttpError(409, f"The file is open in {APPS[f['kind']]} (lock file {locks[0]}). Close it there first, so that nothing you have "
                             "not saved yet is overwritten.")
    if indexer.sha256(f["path"]) != expect_sha:
        raise HttpError(409, "The file was changed outside Research Workspace since this was prepared. Refresh, look at the preview again and approve again.")
    tmp_dir = os.path.join(paths.data_dir(), "working-versions")
    os.makedirs(tmp_dir, exist_ok=True)
    tmp = os.path.join(tmp_dir, f".saving-{f['id']}-{int(time.time() * 1000)}.{f['kind']}")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        ooxml.parse(tmp, f["kind"])
        if indexer.sha256(f["path"]) != expect_sha or lock_files(f["path"]):
            raise HttpError(409, "The file changed or was opened at the last moment. Nothing was saved.")
        with open(f["path"], "r+b") as fh:
            fh.write(data)
            fh.truncate()
            fh.flush()
            os.fsync(fh.fileno())
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return hashlib.sha256(data).hexdigest()


@route("POST", "/api/wd/versions/(?P<id>\\d+)/restore")
def wd_version_restore(req):
    """Puts a kept copy back in place of the original. Needs `confirm`. The current state is kept as a version first."""
    v = need(db.one("SELECT * FROM wd_versions WHERE id=?", (req.params["id"],)), "Version")
    if req.body.get("confirm") is not True:
        raise HttpError(400, "Restoring replaces the content of the original file. It needs your explicit confirmation.")
    p = os.path.join(versions_dir(v["file_id"]), v["stored"]) if v["stored"] else ""
    if not p or not os.path.isfile(p):
        raise HttpError(400, "This version holds the text only; no copy of the file was kept, so it cannot be restored.")
    sync(v["file_id"])
    f = _present(v["file_id"])
    with open(p, "rb") as fh:
        data = fh.read()
    if hashlib.sha256(data).hexdigest() != v["sha256"]:
        raise HttpError(500, "The kept copy does not match its record. Nothing was restored.")
    if f["sha256"] == v["sha256"]:
        return {**_file(f["id"], True), "restored": False}
    safety = _take_version(f, "before-restore", True, "State before restoring the version of " + v["taken_at"])
    _write_original(f, data, f["sha256"])
    sync(f["id"], force=True)
    return {**_file(f["id"], True), "restored": True, "safety_version": safety}


# ------------------------------------------------------------------ suggested revisions, kept apart from the file

REVISE_RULES = ("You revise one paragraph of a researcher's own manuscript or slide. Reply with JSON: "
                "{\"revision\": \"the revised paragraph\", \"reason\": \"one or two sentences on what you changed and why\"}. "
                "Keep the author's meaning and voice. Do not add facts, numbers, names, quotations or references that are not in the paragraph "
                "or in the notes given with it. Do not write a citation unless it is already there. Return one paragraph, without line breaks.")
REVISE_SCHEMA = {"type": "object", "properties": {"revision": {"type": "string"}, "reason": {"type": "string"}}, "required": ["revision", "reason"]}


def _new_facts(original, suggestion):
    """Numbers and citations in a suggestion that the original does not have. Shown as a warning."""
    nums = sorted(set(re.findall(r"\d+(?:[.,]\d+)?", suggestion)) - set(re.findall(r"\d+(?:[.,]\d+)?", original)))
    cites = sorted({f"{m.group(1)} {m.group(2)}" for m in CITE_RE.finditer(suggestion) if m.group(1) not in NOT_AUTHORS}
                   - {f"{m.group(1)} {m.group(2)}" for m in CITE_RE.finditer(original)})
    w = []
    if nums:
        w.append("The suggestion contains numbers that are not in your text: " + ", ".join(nums[:8]))
    if cites:
        w.append("The suggestion contains citations that are not in your text: " + ", ".join(cites[:8]))
    return w


def _revision(r, now=None):
    f = _row(r["file_id"])
    now = now if now is not None else {b["thash"]: b for b in _blocks(f["id"])}
    b = now.get(r["thash"])
    r["current"] = bool(b)
    r["block_id"] = b["id"] if b else None
    r["place_now"] = where(f["kind"], b) if b else ""
    r["warnings"] = _new_facts(r["original"], r["suggestion"])
    a, b = re.findall(r"\s+|\S+", r["original"]), re.findall(r"\s+|\S+", r["suggestion"])      # word by word, so that it stays readable
    sm = difflib.SequenceMatcher(lambda x: x.isspace(), a, b, autojunk=False)
    if sm.ratio() < 0.5:                           # mostly new wording: show the two texts whole instead of a patchwork
        r["diff"] = [{"op": "replace", "a": r["original"], "b": " " + r["suggestion"]}]
    else:
        r["diff"] = [{"op": t, "a": "".join(a[i1:i2]), "b": "".join(b[j1:j2])} for t, i1, i2, j1, j2 in sm.get_opcodes()]
    return r


@route("GET", "/api/wd/files/(?P<id>\\d+)/revisions")
def wd_revisions(req):
    fid = int(req.params["id"])
    now = {b["thash"]: b for b in _blocks(fid)}
    return [_revision(r, now) for r in db.q("SELECT * FROM wd_revisions WHERE file_id=? ORDER BY id DESC", (fid,))]


def _edit_block(block_id):
    b = need(db.one("SELECT b.*, f.kind AS fkind FROM wd_blocks b JOIN wd_files f ON f.id=b.file_id WHERE b.id=?", (block_id,)), "Paragraph")
    if b["kind"] not in TEXT_KINDS:
        raise HttpError(400, "A revision can only be suggested for text")
    return b


@route("POST", "/api/wd/revisions")
def wd_revision_create(req):
    """A revision typed by the user. The file is not changed."""
    b = _edit_block(req.body.get("block_id"))
    s = re.sub(r"\s*\n\s*", " ", str(req.body.get("suggestion") or "")).strip()
    if not s or s == b["text"]:
        raise HttpError(400, "Type the new wording")
    rid = db.insert("wd_revisions", {"file_id": b["file_id"], "thash": b["thash"], "original": b["text"], "place": where(b["fkind"], b),
                                     "suggestion": s, "reason": str(req.body.get("reason") or "")[:600], "origin": "mine", "created_at": db.now()})
    return _revision(db.one("SELECT * FROM wd_revisions WHERE id=?", (rid,)))


@route("POST", "/api/wd/revisions/suggest")
def wd_revision_suggest(req):
    """Asks the model for a revision of one paragraph. The result is stored as a suggestion; the file is not changed."""
    ai._on()
    b = _edit_block(req.body.get("block_id"))
    inst = str(req.body.get("instruction") or "Make this clearer and tighter.").strip()[:600]
    notes = ""
    ids = [int(x) for x in req.body.get("note_ids") or []][:5]
    if ids:
        rows = db.q("SELECT title, body FROM notes WHERE id IN (%s)" % ",".join(map(str, ids)))
        notes = "\n\nMy research notes that you may draw on:\n" + "\n\n".join(f"{n['title']}\n{n['body'][:1500]}" for n in rows)
    reply, provider, model = ai.chat([{"role": "system", "content": REVISE_RULES},
                                      {"role": "user", "content": f"Paragraph ({where(b['fkind'], b)}):\n{b['text']}{notes}\n\nWhat I want: {inst}"}],
                                     "revision suggestion", REVISE_SCHEMA, max_tokens=1200)
    r = ai._json_reply(reply)
    s = re.sub(r"\s*\n\s*", " ", str(r.get("revision") if isinstance(r, dict) and r.get("revision") else reply)).strip()
    if not s:
        raise HttpError(502, "The model returned no text")
    rid = db.insert("wd_revisions", {"file_id": b["file_id"], "thash": b["thash"], "original": b["text"], "place": where(b["fkind"], b),
                                     "suggestion": s, "reason": str(r.get("reason") or "")[:600] if isinstance(r, dict) else "", "instruction": inst,
                                     "origin": "ai", "provider": provider, "model": model, "created_at": db.now()})
    return _revision(db.one("SELECT * FROM wd_revisions WHERE id=?", (rid,)))


@route("PATCH", "/api/wd/revisions/(?P<id>\\d+)")
def wd_revision_patch(req):
    r = need(db.one("SELECT * FROM wd_revisions WHERE id=?", (req.params["id"],)), "Revision")
    d = {}
    if "status" in req.body:
        if req.body["status"] not in ("pending", "approved", "rejected"):
            raise HttpError(400, "A revision can be pending, approved or rejected. It is marked applied only when it was written to the file.")
        d.update(status=req.body["status"], decided_at=db.now())
    if "suggestion" in req.body:
        s = re.sub(r"\s*\n\s*", " ", str(req.body["suggestion"] or "")).strip()
        if not s:
            raise HttpError(400, "The wording cannot be empty")
        d["suggestion"] = s
        if s != r["suggestion"] and r["status"] == "approved" and req.body.get("status") != "approved":
            # What was approved was the earlier wording. The changed wording has to be approved again before it
            # can be written into the original file.
            d.update(status="pending", decided_at=None)
            integrity.unverified("revision", r["id"], (r["place"] or "Suggested revision")[:120],
                                 "The wording of an approved revision was changed.", "")
    db.update("wd_revisions", r["id"], d)
    return _revision(db.one("SELECT * FROM wd_revisions WHERE id=?", (r["id"],)))


@route("DELETE", "/api/wd/revisions/(?P<id>\\d+)")
def wd_revision_delete(req):
    db.run("DELETE FROM wd_revisions WHERE id=?", (req.params["id"],))


@route("GET", "/api/wd/files/(?P<id>\\d+)/revisions/export")
def wd_revisions_export(req):
    f = _file(req.params["id"])
    status = req.query.get("status") or "approved"
    rows = db.q("SELECT * FROM wd_revisions WHERE file_id=? AND status=? ORDER BY id", (f["id"], status))
    origin = {"ai": "AI-generated, not verified", "mine": "written by me"}
    title = f"Suggested revisions for {f['name']}"
    if req.query.get("format") == "docx":
        d = docx_writer.Document(title)
        d.heading(title, 1)
        d.note(f"{len(rows)} revision(s) with the status “{status}”. Exported {db.now()}. The original file was not changed by this export.")
        for r in rows:
            d.heading(r["place"], 2)
            d.note(f"Origin: {origin[r['origin']]}" + (f" ({r['model']})" if r["model"] else ""))
            d.para([("Original: ", {"bold": True}), r["original"]])
            d.para([("Suggested: ", {"bold": True}), r["suggestion"]])
            if r["reason"]:
                d.para([("Reason: ", {"bold": True}), r["reason"]])
        return docx_writer.response(d, "revisions.docx")
    out = [f"# {title}", "", f"{len(rows)} revision(s) with the status “{status}”. The original file was not changed by this export.", ""]
    for r in rows:
        out += [f"## {r['place']}", "", f"Origin: {origin[r['origin']]}" + (f" ({r['model']})" if r["model"] else ""), "",
                "**Original:** " + r["original"], "", "**Suggested:** " + r["suggestion"], ""] + (["**Reason:** " + r["reason"], ""] if r["reason"] else [])
    return Response("\n".join(out).encode(), ctype="text/markdown; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="revisions.md"'})


# ------------------------------------------------------------------ direct editing: preview, approval, safety copy, save, undo

OPS = {"docx": ("replace", "insert_after", "insert_quote", "insert_picture", "insert_table"),
       "pptx": ("replace", "slide_duplicate", "slide_delete", "slide_move", "new_slide", "slide_picture", "slide_table")}
SLIDE_STRUCTURE = ("slide_duplicate", "slide_delete", "slide_move", "new_slide")
UNSUPPORTED = {
    "docx": ["Pictures in WebP, TIFF, HEIC, SVG or PDF format (PNG, JPEG and GIF can be inserted)", "Pictures that float beside the text, cropping, and changing or removing a picture or table that is already in the file",
             "Tables with merged cells or their own formatting (an inserted table is plain, with thin borders)", "Numbering captions automatically (“Figure 3”): type the number, or add it in Word",
             "Changing text that crosses a tab or line break", "Paragraphs with tracked changes, equations, pictures or text boxes",
             "Text inside tables, headers, footers, footnotes and text boxes", "Deleting or moving paragraphs", "Changing styles, numbering or page layout",
             "Updating the table of contents or page numbers (Word does that when the file is opened: Update Field)"],
    "pptx": ["Pictures in WebP, TIFF, HEIC, SVG or PDF format (PNG, JPEG and GIF can be inserted)", "Placing a picture or table freely (three fixed places for a picture, one for a table; move it in PowerPoint afterwards)",
             "Putting a picture into a layout's picture placeholder, and changing or removing a picture or table that is already on a slide", "Text inside tables, charts, diagrams and grouped pictures",
             "Creating speaker notes on a slide that has none (existing notes can be edited)", "Duplicating a slide that holds a chart, diagram, comment or embedded object",
             "Copying speaker notes when a slide is duplicated", "Changing layouts, masters, themes, animations or transitions"],
}


def quote_text(a):
    """A saved quotation as it is inserted: the exact stored wording and a reference built from the library record."""
    d = db.one("SELECT title, filename, authors, year, ext FROM documents WHERE id=?", (a["doc_id"],)) or {}
    ref = exports.cite(d).replace(" (", ", ").rstrip(")") if (d.get("authors") or d.get("year")) else (d.get("title") or d.get("filename") or "source")
    if a["printed_page"] and a["printed_verified"]:
        ref += f", p. {a['printed_page']}"
    else:
        ref += f", {integrity.place(d.get('ext'), a['page_index'])}; printed page not verified"
    return f"“{re.sub(chr(10), ' ', a['text']).strip()}” ({ref})"


PICTURE_EXT = {"png", "jpg", "jpeg", "gif"}
PICTURE_MIME = {"image/png", "image/jpeg", "image/gif"}


def _picture_rows(extra="", args=()):
    from . import precedents
    return db.q(f"""SELECT {precedents.IMG_COLS}, p.name AS precedent FROM pr_images i JOIN precedents p ON p.id=i.precedent_id
        LEFT JOIN annotations a ON a.id=i.annotation_id LEFT JOIN documents d ON d.id=COALESCE(i.doc_id, a.doc_id)
        {extra} ORDER BY p.name COLLATE NOCASE, i.sort, i.id""", args)


def picture_caption(r):
    """A caption made only from what is recorded for the picture: precedent, kind, its caption and its source."""
    from . import precedents
    parts = [r["precedent"] + (f", {r['kind']}" if r["kind"] else "")]
    if r["caption"]:
        parts.append(r["caption"].strip().rstrip("."))
    src = precedents._image_source(r)
    parts.append("Source not recorded" if src == "source not recorded" else "Source: " + src.rstrip("."))
    return ". ".join(parts) + "."


def _picture(image_id):
    """Bytes and description of one picture of the precedent archive. The picture itself is only read."""
    from . import precedents
    rows = _picture_rows("WHERE i.id=?", (image_id,))
    if not rows:
        raise HttpError(404, "That picture is no longer in the precedent archive.")
    r = rows[0]
    if r["annotation_id"]:
        url = db.val("SELECT image FROM annotations WHERE id=?", (r["annotation_id"],))
        if not url:
            raise HttpError(404, "The captured region of this picture no longer exists.")
        raw = precedents._decode_data_url(url)[1]
    elif r["doc_id"]:
        from .api import _doc_file
        path = _doc_file(r["doc_id"])["abs_path"]
        if os.path.getsize(path) > precedents.MAX_UPLOAD:
            raise HttpError(400, "The picture file is larger than 12 MB. Export a smaller copy first.")
        with open(path, "rb") as fh:
            raw = fh.read()
    else:
        raw = db.val("SELECT data FROM pr_images WHERE id=?", (image_id,))
        if raw is None:
            raise HttpError(404, "This picture has no data.")
    return bytes(raw), r


@route("GET", "/api/wd/pictures")
def wd_pictures(req):
    """Pictures of the precedent archive that can be inserted. Precedents of the given project come first."""
    from . import precedents
    mine = set()
    if req.query.get("project"):
        mine = {x["precedent_id"] for x in db.q("SELECT precedent_id FROM precedent_projects WHERE project_id=?", (req.query["project"],))}
    out = []
    for r in _picture_rows():
        precedents._image_row(r)
        if r["annotation_id"]:
            kind = (db.val("SELECT substr(image, 1, 30) FROM annotations WHERE id=?", (r["annotation_id"],)) or "")
            ok = any(kind.startswith(f"data:{m};") for m in PICTURE_MIME)
        elif r["doc_id"]:
            ok = (r["doc_ext"] or "").lower().lstrip(".") in PICTURE_EXT and r["doc_status"] == "present"
        else:
            ok = r["mime"] in PICTURE_MIME
        out.append({"id": r["id"], "precedent_id": r["precedent_id"], "precedent": r["precedent"], "kind": r["kind"], "caption": r["caption"],
                    "src": r["src"], "origin": r["origin"], "insertable": ok, "in_project": r["precedent_id"] in mine,
                    "caption_text": picture_caption(r), "source_recorded": precedents._image_source(r) != "source not recorded"})
    out.sort(key=lambda x: not x["in_project"])
    return out


def build_edit(f, ops):
    """Applies operations to a copy in memory. Returns (new file bytes, list of changes for the preview, state after)."""
    if not isinstance(ops, list) or not ops:
        raise HttpError(400, "No change was given")
    if len(ops) > 60:
        raise HttpError(400, "Too many changes at once. Apply them in smaller groups.")
    structure = sum(o.get("op") in SLIDE_STRUCTURE for o in ops)
    if structure > 1 or (structure and len(ops) > 1 and any(o.get("op") in ("slide_picture", "slide_table") for o in ops)):
        raise HttpError(400, "Add, duplicate, delete or move one slide at a time, and on its own, so that the slide numbers in the preview stay true.")
    try:
        pkg = ooxml.Package(f["path"])
    except Exception as e:
        raise HttpError(400, f"The file could not be opened ({e})")
    blocks = {b["id"]: b for b in _blocks(f["id"])}
    changes, plan = [], []
    for o in ops:
        op = o.get("op")
        if op not in OPS[f["kind"]]:
            raise HttpError(400, f"“{op}” is not available for a {KINDS[f['kind']]}.")
        if op in ("replace", "insert_after", "insert_quote", "insert_picture", "insert_table"):
            b = blocks.get(int(o.get("block_id") or 0))
            if not b:
                raise HttpError(409, "A paragraph of this change is no longer in the file. Refresh and prepare the change again.")
            if b["kind"] not in EDITABLE[f["kind"]] or not b["ref"]:
                raise HttpError(400, f"{where(f['kind'], b)}: this kind of content cannot be changed here.")
            if op in ("insert_picture", "insert_table"):
                plan.append((op, b, "", o))
                continue
            text = str(o.get("text") or "")
            if op == "insert_quote":
                a = need(db.one("SELECT * FROM annotations WHERE id=? AND kind IN ('quote','highlight')", (o.get("annotation_id"),)), "Saved quotation")
                text = quote_text(a)
            text = re.sub(r"[ \t]+", " ", text).strip()
            if not text:
                raise HttpError(400, "The new wording is empty")
            plan.append((op, b, text, o))
        else:
            plan.append((op, None, "", o))
    # Word paragraphs from the end of the file to the start, so that earlier positions stay valid
    plan.sort(key=lambda p: -int(p[1]["ref"][1:]) if p[1] and f["kind"] == "docx" else 0)
    try:
        for op, b, text, o in plan:
            if op == "replace":
                (ooxml.docx_replace if f["kind"] == "docx" else ooxml.pptx_replace)(pkg, b["ref"], b["text"], text)
                changes.append({"op": op, "where": where(f["kind"], b), "before": b["text"], "after": text, "revision_id": o.get("revision_id")})
            elif op in ("insert_after", "insert_quote"):
                like = blocks.get(int(o.get("like_block_id") or 0))
                ooxml.docx_insert_after(pkg, b["ref"], text, like["ref"] if like and like["ref"] else None)
                changes.append({"op": op, "where": "New paragraph after: " + where(f["kind"], b), "before": "", "after": text,
                                "formatted_like": where(f["kind"], like) if like else where(f["kind"], b)})
            elif op in ("insert_picture", "slide_picture"):
                raw, r = _picture(int(o.get("image_id") or 0))
                caption = re.sub(r"\s+", " ", str(o.get("caption") or "")).strip()[:600]
                descr = (r["precedent"] + (": " + r["caption"] if r["caption"] else ""))[:250]
                if op == "insert_picture":
                    ext, w, h = ooxml.docx_insert_picture(pkg, b["ref"], raw, descr, caption)
                    place = "Picture after: " + where(f["kind"], b)
                else:
                    n, side = int(o.get("n") or 0), str(o.get("place") or "right")
                    if side not in ooxml.PLACES:
                        raise HttpError(400, "A picture can be placed right, left or centre.")
                    ext, w, h = ooxml.pptx_insert_picture(pkg, n, raw, descr, side, caption)
                    place = f"Slide {n}, new picture ({side})"
                changes.append({"op": op, "where": place, "before": "", "after": f"Picture “{descr}” ({ext.upper()}, {w} × {h} pixels)" + (f" with the caption: {caption}" if caption else ", no caption"),
                                "picture": f"/api/precedent-images/{r['id']}/file" if not r["doc_id"] or r["annotation_id"] else f"/api/documents/{r['doc_id']}/file",
                                "note": "A copy of the picture is stored inside the file. The picture in your archive is not changed."
                                        + ("" if op == "insert_picture" else " It may cover content that is already at that place; move it in PowerPoint if needed.")})
            elif op in ("insert_table", "slide_table"):
                header, caption = o.get("header") is not False, re.sub(r"\s+", " ", str(o.get("caption") or "")).strip()[:600]
                if op == "insert_table":
                    rows = ooxml.docx_insert_table(pkg, b["ref"], o.get("rows"), header, caption)
                    place = "Table after: " + where(f["kind"], b)
                else:
                    n = int(o.get("n") or 0)
                    rows = ooxml.pptx_insert_table(pkg, n, o.get("rows"), header)
                    place = f"Slide {n}, new table"
                changes.append({"op": op, "where": place, "before": "", "after": f"Table, {len(rows)} rows × {len(rows[0])} columns" + (f", with the caption: {caption}" if caption else ""),
                                "table": rows, "header": header,
                                "note": "A plain table with thin borders." if op == "insert_table" else "A plain table with thin borders in the lower part of the slide. It may cover content that is already there; move it in PowerPoint if needed."})
            elif op == "slide_move":
                ooxml.pptx_move(pkg, int(o.get("n", 0)), int(o.get("to", 0)))
                changes.append({"op": op, "where": f"Slide {o['n']}", "before": f"position {o['n']}", "after": f"position {o['to']}"})
            elif op == "slide_delete":
                n = int(o.get("n", 0))
                title = next((x["section"] for x in blocks.values() if x["unit"] == n), "")
                ooxml.pptx_delete(pkg, n)
                changes.append({"op": op, "where": f"Slide {n}", "before": title or "(no title)", "after": "", "note": "The slide and its speaker notes are removed from the file."})
            elif op == "slide_duplicate":
                n = int(o.get("n", 0))
                _, at = ooxml.pptx_duplicate(pkg, n)
                changes.append({"op": op, "where": f"New slide {at}", "before": "", "after": f"Copy of slide {n}", "note": "Speaker notes are not copied."})
            elif op == "new_slide":
                like, after = int(o.get("like", 0)), int(o.get("after", o.get("like", 0)))
                body = [str(x) for x in (o.get("body") or [])]
                if o.get("annotation_id"):
                    a = need(db.one("SELECT * FROM annotations WHERE id=? AND kind IN ('quote','highlight')", (o["annotation_id"],)), "Saved quotation")
                    body.append(quote_text(a))
                part, at = ooxml.pptx_duplicate(pkg, like, after)
                ooxml.pptx_fill(pkg, part, str(o.get("title") or "").strip() or None, body or None)
                changes.append({"op": op, "where": f"New slide {at}", "before": "", "after": " / ".join([str(o.get("title") or "")] + body),
                                "note": f"Made from the layout and formatting of slide {like}. Other content of that slide is copied too; speaker notes are not."})
        data = pkg.to_bytes()
        after = ooxml.check(data, f["kind"])
    except ooxml.Unsupported as e:
        raise HttpError(400, str(e))
    except HttpError:
        raise
    except Exception as e:
        raise HttpError(400, f"The change could not be prepared safely ({type(e).__name__}: {e}). Nothing was written.")
    return data, changes, after


@route("POST", "/api/wd/files/(?P<id>\\d+)/edit/preview")
def wd_edit_preview(req):
    """Shows what an edit would change. Writes nothing."""
    fid = int(req.params["id"])
    sync(fid)
    f = _file(fid)
    if f["status"] != "present":
        raise HttpError(404, "The file is not where it was. Reconnect it first.")
    data, changes, after = build_edit(f, req.body.get("ops"))
    return {"sha": f["sha256"], "changes": changes, "open_elsewhere": f["open_elsewhere"],
            "before": {"blocks": f["n_blocks"], "units": f["n_units"], "bytes": f["size"]},
            "after": {"blocks": len(after["blocks"]), "units": after["meta"].get("slides") or after["meta"].get("chapters") or 0, "bytes": len(data)},
            "unsupported": UNSUPPORTED[f["kind"]],
            "will_do": ["Keep a copy of the file as it is now (a version with the time in its name)", "Check the new file before saving it",
                        "Save into the original file, at its place and under its name", "Read the file again for the index"]}


@route("POST", "/api/wd/files/(?P<id>\\d+)/edit/apply")
def wd_edit_apply(req):
    """Writes an approved edit into the original. Needs `approved: true` and the file state the preview was made for."""
    fid = int(req.params["id"])
    if req.body.get("approved") is not True:
        raise HttpError(400, "A change to an original file needs your explicit approval.")
    sync(fid)
    f = _file(fid)
    if f["status"] != "present":
        raise HttpError(404, "The file is not where it was. Reconnect it first.")
    if not req.body.get("sha") or req.body["sha"] != f["sha256"]:
        raise HttpError(409, "The file was saved again since the preview was made. Look at the preview again and approve again.")
    if f["open_elsewhere"]:
        raise HttpError(409, f"The file is open in {f['app']}. Close it there first, so that nothing you have not saved yet is overwritten.")
    data, changes, _ = build_edit(f, req.body.get("ops"))
    version = _take_version(f, "before-edit", True, "Safety copy before: " + "; ".join(c["where"] for c in changes)[:200])
    sha_after = _write_original(f, data, f["sha256"])
    sync(fid, force=True)
    t = db.now()
    eid = db.insert("wd_edits", {"file_id": fid, "applied_at": t, "ops": json.dumps(req.body["ops"]), "before_version": version,
                                 "summary": "; ".join(f"{c['op'].replace('_', ' ')}: {c['where']}" for c in changes)[:500],
                                 "sha_before": f["sha256"], "sha_after": sha_after})
    for c in changes:
        if c.get("revision_id"):
            db.run("UPDATE wd_revisions SET status='applied', applied_at=? WHERE id=? AND file_id=?", (t, c["revision_id"], fid))
    return {**_file(fid, True), "edit_id": eid, "changes": changes, "safety_version": version}


@route("POST", "/api/wd/edits/(?P<id>\\d+)/undo")
def wd_edit_undo(req):
    """Puts back the copy that was kept before an edit. Only while the file is still exactly as that edit left it."""
    e = need(db.one("SELECT * FROM wd_edits WHERE id=?", (req.params["id"],)), "Edit")
    if req.body.get("confirm") is not True:
        raise HttpError(400, "Undoing replaces the content of the original file. It needs your explicit confirmation.")
    if e["undone_at"]:
        raise HttpError(400, "This edit was already undone")
    sync(e["file_id"])
    f = _present(e["file_id"])
    if f["sha256"] != e["sha_after"]:
        raise HttpError(409, "The file was changed after this edit, so undoing it would also undo those later changes. "
                             "Use the version history instead: compare, then restore the version you want.")
    v = db.one("SELECT * FROM wd_versions WHERE id=?", (e["before_version"],))
    p = os.path.join(versions_dir(f["id"]), v["stored"]) if v and v["stored"] else ""
    if not p or not os.path.isfile(p):
        raise HttpError(400, "The safety copy of this edit no longer exists")
    with open(p, "rb") as fh:
        data = fh.read()
    if hashlib.sha256(data).hexdigest() != e["sha_before"]:
        raise HttpError(500, "The safety copy does not match its record. Nothing was changed.")
    _take_version(f, "before-restore", True, "State before undoing an edit")
    _write_original(f, data, f["sha256"])
    sync(f["id"], force=True)
    db.update("wd_edits", e["id"], {"undone_at": db.now()})
    db.run("UPDATE wd_revisions SET status='approved', applied_at=NULL WHERE file_id=? AND status='applied' AND applied_at=?", (f["id"], e["applied_at"]))
    return _file(f["id"], True)
