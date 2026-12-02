"""JSON API. Each function is one route. Keep handlers small and explicit."""
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import urllib.parse
import urllib.request

from . import APP_VERSION, backup, db, exports, extract, indexer, integrity, paths
from .web import HttpError, Response, route

BIB_FIELDS = ["title", "authors", "year", "publisher", "journal", "doi", "isbn", "abstract", "keywords", "source_url"]
DOC_TYPES = ["book", "chapter", "journal", "conference", "dissertation", "report", "drawing", "image", "interview",
             "note", "website", "publication", "unclassified"]
READING = ["unread", "reading", "completed", "revisit"]
NOTE_KINDS = ["idea", "reading", "quotation", "observation", "ai", "finding"]
DEFAULT_SECTIONS = ["Overview", "Research objectives", "Research questions", "Theoretical framework", "Methodology",
                    "Data and findings", "Drafts"]


def need(row, what="Item"):
    if not row:
        raise HttpError(404, f"{what} not found")
    return row


def fts_query(text):
    """Turn free text into a safe FTS5 query: quoted terms ANDed, last term as a prefix."""
    parts = re.findall(r'"([^"]+)"|(\S+)', text or "")
    terms = []
    for phrase, word in parts:
        t = (phrase or word).replace('"', "").strip()
        if not t or not re.search(r"\w", t):
            continue
        terms.append((t, bool(phrase)))
    out = []
    for i, (t, is_phrase) in enumerate(terms):
        s = '"' + t + '"'
        if i == len(terms) - 1 and not is_phrase:
            s += "*"
        out.append(s)
    return " ".join(out)


def set_links(table, own_col, own_id, other_col, ids):
    db.run(f"DELETE FROM {table} WHERE {own_col}=?", (own_id,))
    for i in dict.fromkeys(ids or []):
        db.run(f"INSERT OR IGNORE INTO {table}({own_col},{other_col}) VALUES(?,?)", (own_id, i))


def tag_ids(names):
    out = []
    for n in names or []:
        n = n.strip().lstrip("#")
        if not n:
            continue
        db.run("INSERT OR IGNORE INTO tags(name) VALUES(?)", (n,))
        out.append(db.val("SELECT id FROM tags WHERE name=?", (n,)))
    return out


# ------------------------------------------------------------------ bootstrap / settings / system

SETTING_DEFAULTS = {"theme": "light", "ui": {}, "watch_interval": 60, "backup_interval_hours": 24, "backup_keep": 14,
                    "local_only": True, "ai_mode": "none", "font_scale": 100}


def all_settings():
    s = dict(SETTING_DEFAULTS)
    for r in db.q("SELECT key,value FROM settings"):
        s[r["key"]] = json.loads(r["value"])
    return s


@route("GET", "/api/bootstrap")
def bootstrap(req):
    return {
        "version": APP_VERSION, "settings": all_settings(),
        "projects": db.q("SELECT id,name,subtitle,status FROM projects ORDER BY sort,id"),
        "folders": folders_list(req),
        "tags": db.q("SELECT t.id,t.name,(SELECT COUNT(*) FROM document_tags d WHERE d.tag_id=t.id)+"
                     "(SELECT COUNT(*) FROM note_tags n WHERE n.tag_id=t.id) AS n FROM tags t ORDER BY t.name"),
        "collections": db.q("SELECT c.id,c.name,(SELECT COUNT(*) FROM collection_documents d "
                            "WHERE d.collection_id=c.id) AS n FROM collections c ORDER BY c.name"),
        "doc_types": DOC_TYPES, "note_kinds": NOTE_KINDS, "platform": sys.platform,
    }


@route("PATCH", "/api/settings")
def settings_patch(req):
    for k, v in req.body.items():
        if k in SETTING_DEFAULTS:
            db.set_setting(k, v)
    return all_settings()


@route("GET", "/api/system")
def system(req):
    def size(p):
        if os.path.isfile(p):
            return os.path.getsize(p)
        return sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(p) for f in fs) if os.path.isdir(p) else 0
    dbp = paths.db_path()
    counts = {t: db.val(f"SELECT COUNT(*) FROM {t}") for t in
              ["documents", "pages", "annotations", "notes", "projects", "tasks", "folders"]}
    return {
        "version": APP_VERSION, "schema_version": db.schema_version(), "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version, "fts5": db.has_fts5(), "platform": platform.platform(),
        "root": paths.ROOT, "data_dir": paths.data_dir(), "backup_dir": paths.sub("Backups"),
        "export_dir": paths.sub("Exports"), "log_dir": paths.sub("Logs"),
        "db_bytes": size(dbp) + size(dbp + "-wal"), "backup_bytes": size(paths.sub("Backups")),
        "counts": counts,
        "health": {
            "folders_unavailable": db.val("SELECT COUNT(*) FROM folders WHERE available=0"),
            "missing": db.val("SELECT COUNT(*) FROM documents WHERE status='missing'"),
            "errors": db.val("SELECT COUNT(*) FROM documents WHERE index_state='error'"),
            "pending": db.val("SELECT COUNT(*) FROM documents WHERE index_state='pending' AND status='present'"),
            "integrity": db.val("PRAGMA quick_check"),
            "last_backup": backup.latest(),
            "backup_status": backup.status(),          # last success, and the last failure with its reason
            "verifications_removed": db.val("SELECT COUNT(*) FROM verification_log"),
        },
        "server_log": paths.tail(os.path.join(paths.sub("Logs"), "server.log"), 80),
    }


@route("POST", "/api/storage/move")
def storage_move(req):
    target = os.path.abspath(os.path.expanduser(req.body.get("path") or ""))
    if not req.body.get("path"):
        raise HttpError(400, "Choose a destination folder")
    if os.path.exists(target) and os.listdir(target):
        raise HttpError(400, "Destination must be an empty or new folder")
    old = paths.data_dir()
    if os.path.abspath(target) == os.path.abspath(old) or os.path.abspath(target).startswith(os.path.abspath(old) + os.sep):
        raise HttpError(400, "Choose a folder outside the present Data folder")
    # Nothing may be written between the copy and the switch, or it would stay behind in the old folder.
    with indexer.pause, db.write_lock:
        os.makedirs(target, exist_ok=True)
        new_db = os.path.join(target, "research.db")
        backup.copy_db(new_db)
        ok, _, missing = backup._check_db(new_db)
        if ok != "ok" or missing:
            raise HttpError(500, "The copy of the database did not pass the integrity check. Nothing was switched; "
                                 "the application keeps using the present Data folder.")
        for name in os.listdir(old):
            if name.startswith("research.db") or name == "zotero-snapshot":
                continue
            src = os.path.join(old, name)
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(target, name))
            elif os.path.isdir(src):                  # for example working-versions: kept copies of Word and PowerPoint files
                shutil.copytree(src, os.path.join(target, name), dirs_exist_ok=True)
        paths.set_data_dir(target)
        db.configure(paths.db_path())                 # from here on every request reads and writes the new location
        indexer.data_dir = target
    return {"ok": True, "data_dir": target,
            "message": "Data moved. Research Workspace is already using the new location; no restart is needed. "
                       "The old Data folder was left in place as a safety copy and is no longer used."}


@route("POST", "/api/shutdown")
def shutdown(req):
    threading.Timer(0.3, lambda: os._exit(0)).start()
    return {"ok": True}


# ------------------------------------------------------------------ folders and indexing

def folders_list(req):
    return db.q("""SELECT f.*,
        (SELECT COUNT(*) FROM documents d WHERE d.folder_id=f.id) AS n_docs,
        (SELECT COUNT(*) FROM documents d WHERE d.folder_id=f.id AND d.status='missing') AS n_missing,
        (SELECT COUNT(*) FROM documents d WHERE d.folder_id=f.id AND d.index_state='error') AS n_errors,
        (SELECT COUNT(*) FROM documents d WHERE d.folder_id=f.id AND d.index_state='unsupported') AS n_unsupported
        FROM folders f ORDER BY f.label""")


route("GET", "/api/folders")(folders_list)


def _norm_folder(path):
    path = os.path.abspath(os.path.expanduser((path or "").strip()))
    if not os.path.isdir(path):
        raise HttpError(400, "That folder does not exist or is not reachable right now")
    return path.rstrip(os.sep) or os.sep


@route("POST", "/api/folders/choose")
def folders_choose(req):
    """Opens the native macOS folder picker and returns the chosen path (nothing is added yet)."""
    if sys.platform != "darwin":
        raise HttpError(400, "The folder picker is only available on macOS. Type the folder path instead.")
    text = re.sub(r'[^A-Za-z0-9 .,:()\u2014-]', '', str((req.body if isinstance(req.body, dict) else {}).get("prompt") or ""))[:120] or "Choose a research folder to connect to Research Workspace"
    prompt = 'with prompt "%s"' % text
    # First choice: let System Events own the dialog, so it opens in front of the browser.
    # Fallback: a plain dialog, in case macOS refused the first form (Automation permission).
    scripts = ['tell application "System Events"\nactivate\nset f to choose folder %s\nend tell\nPOSIX path of f' % prompt,
               'POSIX path of (choose folder %s)' % prompt]
    err = ""
    for script in scripts:
        try:
            r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            raise HttpError(408, "Folder picker timed out")
        if r.returncode == 0:
            return {"path": r.stdout.strip().rstrip("/") or "/"}
        err = (r.stderr or "").strip()
        if "-128" in err:  # the user pressed Cancel
            return {"path": None}
    raise HttpError(500, "The folder dialog could not be opened (%s). Type the folder path instead." % (err or "no details"))


@route("POST", "/api/folders")
def folders_add(req):
    path = _norm_folder(req.body.get("path"))
    for f in db.q("SELECT path FROM folders"):
        a, b = f["path"] + os.sep, path + os.sep
        if a.startswith(b) or b.startswith(a):
            raise HttpError(400, f"This folder overlaps with an already connected folder: {f['path']}")
    fid = db.insert("folders", {"path": path, "label": req.body.get("label") or os.path.basename(path) or path,
                                "added_at": db.now()})
    db.log("info", "Folder connected.", fid, path)
    indexer.enqueue(fid)
    return db.one("SELECT * FROM folders WHERE id=?", (fid,))


@route("PATCH", "/api/folders/(?P<id>\\d+)")
def folders_patch(req):
    f = need(db.one("SELECT * FROM folders WHERE id=?", (req.params["id"],)), "Folder")
    ch = {}
    if "label" in req.body:
        ch["label"] = req.body["label"]
    if "excludes" in req.body:
        ch["excludes"] = json.dumps([x for x in req.body["excludes"] if x.strip()])
    if "path" in req.body:  # reconnect a moved or renamed folder
        ch["path"] = _norm_folder(req.body["path"])
        ch["available"] = 1
        db.log("info", f"Folder reconnected (was: {f['path']}).", f["id"], ch["path"])
    db.update("folders", f["id"], ch)
    if "excludes" in req.body:
        # Records inside newly excluded paths are kept but flagged, so their notes survive.
        pats = json.loads(ch["excludes"])
        for d in db.q("SELECT id, rel_path, excluded FROM documents WHERE folder_id=?", (f["id"],)):
            ex = 1 if indexer._excluded(d["rel_path"], pats) else 0
            if ex and not d["excluded"]:
                db.update("documents", d["id"], {"excluded": 1})
    indexer.enqueue(f["id"])
    return db.one("SELECT * FROM folders WHERE id=?", (f["id"],))


@route("DELETE", "/api/folders/(?P<id>\\d+)")
def folders_delete(req):
    """Disconnect a folder. A record is dropped only when nothing in the application refers to it and nothing was
    typed into it. Every record that carries work (annotations, notes, projects, tags, collections, a literature
    review row, a reading list entry, a precedent source or picture, a publication, an interview, a graph node,
    a task, a Zotero link, typed bibliographic data, a reading status or a favourite mark) is kept as 'missing'.
    Original files are never touched."""
    fid = int(req.params["id"])
    typed = ("manual", "crossref", "import", "zotero", "ai")
    with db.tx():
        c = db.conn()
        keep = integrity.referenced_doc_ids()
        drop = []
        for d in c.execute("SELECT id, meta_source, favorite, reading_status FROM documents WHERE folder_id=?", (fid,)).fetchall():
            src = json.loads(d["meta_source"] or "{}")
            if d["id"] in keep or d["favorite"] or d["reading_status"] != "unread" or any(v in typed for v in src.values()):
                continue
            drop.append((d["id"],))
        c.executemany("DELETE FROM documents WHERE id=?", drop)
        c.execute("UPDATE documents SET status='missing' WHERE folder_id=?", (fid,))
        kept = c.execute("SELECT COUNT(*) FROM documents WHERE folder_id=?", (fid,)).fetchone()[0]
        c.execute("DELETE FROM folders WHERE id=?", (fid,))
    return {"ok": True, "kept": kept, "dropped": len(drop)}


@route("POST", "/api/folders/(?P<id>\\d+)/scan")
def folders_scan(req):
    indexer.enqueue(int(req.params["id"]))
    return {"ok": True}


@route("POST", "/api/scan")
def scan_all(req):
    indexer.enqueue_all()
    return {"ok": True}


@route("GET", "/api/index/status")
def index_status(req):
    s = dict(indexer.state)
    s["running"] = indexer.busy()
    return s


@route("GET", "/api/index/log")
def index_log(req):
    where, args = "", []
    if req.query.get("level"):
        where, args = "WHERE level=?", [req.query["level"]]
    rows = db.q(f"SELECT * FROM index_log {where} ORDER BY id DESC LIMIT ?", args + [max(1, min(req.int("limit", 200), 5000))])
    if req.query.get("paged"):
        return {"total": db.val(f"SELECT COUNT(*) FROM index_log {where}", args), "items": rows}
    return rows


@route("DELETE", "/api/index/log")
def index_log_clear(req):
    db.run("DELETE FROM index_log")


@route("GET", "/api/tree")
def tree(req):
    """Immediate sub-folders (with document counts) of one connected folder, mirroring the disk layout."""
    fid, prefix = req.int("folder_id"), (req.query.get("prefix") or "").strip("/")
    like = (prefix + "/" if prefix else "") + "%"
    rows = db.q("SELECT rel_path FROM documents WHERE folder_id=? AND rel_path LIKE ? AND index_state!='unsupported'",
                (fid, like))
    start = len(prefix) + 1 if prefix else 0
    dirs, files = {}, 0
    for r in rows:
        rest = r["rel_path"][start:]
        if "/" in rest:
            name = rest.split("/", 1)[0]
            dirs[name] = dirs.get(name, 0) + 1
        else:
            files += 1
    return {"dirs": [{"name": k, "path": (prefix + "/" if prefix else "") + k, "count": v}
                     for k, v in sorted(dirs.items(), key=lambda x: x[0].lower())], "files": files}


# ------------------------------------------------------------------ documents

DOC_SORT = {"title": "d.title COLLATE NOCASE", "authors": "d.authors COLLATE NOCASE", "year": "d.year",
            "added": "d.added_at", "modified": "d.mtime", "opened": "d.last_opened_at", "type": "d.doc_type",
            "size": "d.size", "filename": "d.filename COLLATE NOCASE", "path": "d.rel_path COLLATE NOCASE"}
DUP_SQL = ("d.sha256 IN (SELECT sha256 FROM documents WHERE sha256 IS NOT NULL AND status='present' AND excluded=0 "
           "GROUP BY sha256 HAVING COUNT(*)>1)")


def _doc_where(qs):
    w, a = [], []
    state = qs.get("state")
    if state == "excluded":
        w.append("d.excluded=1")
    else:
        w.append("d.excluded=0")
    if state == "unsupported":
        w.append("d.index_state='unsupported'")
    else:
        w.append("d.index_state!='unsupported'")
    if state == "missing":
        w.append("d.status='missing'")
    elif state == "errors":
        w.append("d.index_state='error'")
    elif state == "duplicates":
        w.append(DUP_SQL + " AND d.status='present'")
    elif state == "nofile":
        w.append("d.status='nofile'")
    for key, col in (("type", "d.doc_type"), ("reading", "d.reading_status"), ("ext", "d.ext"),
                     ("folder", "d.folder_id")):
        if qs.get(key):
            w.append(f"{col}=?")
            a.append(qs[key])
    if qs.get("prefix"):
        w.append("d.rel_path LIKE ?")
        a.append(qs["prefix"].strip("/") + "/%")
    if qs.get("fav"):
        w.append("d.favorite=1")
    if qs.get("project"):
        w.append("d.id IN (SELECT doc_id FROM project_documents WHERE project_id=?)")
        a.append(qs["project"])
    if qs.get("collection"):
        w.append("d.id IN (SELECT doc_id FROM collection_documents WHERE collection_id=?)")
        a.append(qs["collection"])
    if qs.get("tag"):
        w.append("d.id IN (SELECT doc_id FROM document_tags dt JOIN tags t ON t.id=dt.tag_id WHERE t.name=?)")
        a.append(qs["tag"])
    if qs.get("year_from"):
        w.append("CAST(d.year AS INTEGER)>=?")
        a.append(qs["year_from"])
    if qs.get("year_to"):
        w.append("d.year!='' AND CAST(d.year AS INTEGER)<=?")
        a.append(qs["year_to"])
    if qs.get("q"):
        fq = fts_query(qs["q"])
        if fq and db.has_fts5():
            w.append("d.id IN (SELECT rowid FROM documents_fts WHERE documents_fts MATCH ?)")
            a.append(fq)
        else:
            w.append("(d.title LIKE ? OR d.authors LIKE ? OR d.filename LIKE ?)")
            a += ["%" + qs["q"] + "%"] * 3
    return " AND ".join(w), a


LIST_COLS = ("d.id,d.folder_id,d.rel_path,d.filename,d.ext,d.size,d.mtime,d.status,d.excluded,d.index_state,"
             "d.index_error,d.page_count,d.doc_type,d.title,d.authors,d.year,d.journal,d.publisher,d.doi,"
             "d.reading_status,d.favorite,d.last_page,d.last_opened_at,d.added_at,d.meta_source,d.sha256")


@route("GET", "/api/documents")
def documents_list(req):
    where, args = _doc_where(req.query)
    sort = DOC_SORT.get(req.query.get("sort"), "d.added_at")
    direction = "ASC" if req.query.get("dir", "desc") == "asc" else "DESC"
    limit, offset = min(req.int("limit", 200), 1000), req.int("offset", 0)
    total = db.val(f"SELECT COUNT(*) FROM documents d WHERE {where}", args)
    items = db.q(f"""SELECT {LIST_COLS},
        (SELECT GROUP_CONCAT(t.name, '|') FROM document_tags dt JOIN tags t ON t.id=dt.tag_id WHERE dt.doc_id=d.id) AS tags,
        (SELECT GROUP_CONCAT(project_id) FROM project_documents p WHERE p.doc_id=d.id) AS projects,
        (SELECT COUNT(*) FROM annotations a WHERE a.doc_id=d.id) AS n_annotations,
        ({DUP_SQL}) AS is_duplicate
        FROM documents d WHERE {where} ORDER BY {sort} {direction}, d.id LIMIT ? OFFSET ?""", args + [limit, offset])
    for i in items:
        i["tags"] = i["tags"].split("|") if i["tags"] else []
        i["projects"] = [int(x) for x in i["projects"].split(",")] if i["projects"] else []
        i["meta_source"] = json.loads(i["meta_source"] or "{}")
    return {"total": total, "items": items}


@route("GET", "/api/documents/facets")
def documents_facets(req):
    base = "excluded=0 AND index_state!='unsupported'"
    return {
        "types": db.q(f"SELECT doc_type AS k, COUNT(*) AS n FROM documents WHERE {base} GROUP BY doc_type"),
        "reading": db.q(f"SELECT reading_status AS k, COUNT(*) AS n FROM documents WHERE {base} GROUP BY reading_status"),
        "exts": db.q(f"SELECT ext AS k, COUNT(*) AS n FROM documents WHERE {base} GROUP BY ext ORDER BY n DESC"),
        "total": db.val(f"SELECT COUNT(*) FROM documents WHERE {base}"),
        "missing": db.val(f"SELECT COUNT(*) FROM documents WHERE {base} AND status='missing'"),
        "errors": db.val(f"SELECT COUNT(*) FROM documents WHERE {base} AND index_state='error'"),
        "duplicates": db.val(f"SELECT COUNT(*) FROM documents d WHERE {base} AND status='present' AND {DUP_SQL}"),
        "unsupported": db.val("SELECT COUNT(*) FROM documents WHERE excluded=0 AND index_state='unsupported'"),
        "excluded": db.val("SELECT COUNT(*) FROM documents WHERE excluded=1"),
        "favorites": db.val(f"SELECT COUNT(*) FROM documents WHERE {base} AND favorite=1"),
    }


def doc_full(doc_id):
    d = need(db.one("SELECT * FROM documents WHERE id=?", (doc_id,)), "Document")
    folder = db.one("SELECT * FROM folders WHERE id=?", (d["folder_id"],)) if d["folder_id"] else None
    d["meta_source"] = json.loads(d["meta_source"] or "{}")
    d["abs_path"] = indexer.doc_path(d, folder)
    d["folder_label"] = folder["label"] if folder else None
    d["folder_available"] = bool(folder and folder["available"])
    d["file_available"] = bool(d["abs_path"] and d["status"] == "present" and os.path.isfile(d["abs_path"]))
    d["tags"] = [r["name"] for r in db.q(
        "SELECT t.name FROM document_tags dt JOIN tags t ON t.id=dt.tag_id WHERE dt.doc_id=? ORDER BY t.name", (doc_id,))]
    d["projects"] = [r["project_id"] for r in db.q("SELECT project_id FROM project_documents WHERE doc_id=?", (doc_id,))]
    d["collections"] = [r["collection_id"] for r in db.q(
        "SELECT collection_id FROM collection_documents WHERE doc_id=?", (doc_id,))]
    d["duplicates"] = db.q("""SELECT d.id, d.filename, d.rel_path, f.label AS folder_label FROM documents d
        LEFT JOIN folders f ON f.id=d.folder_id WHERE d.sha256=? AND d.id!=? AND d.sha256 IS NOT NULL""",
                           (d["sha256"], doc_id)) if d["sha256"] else []
    labels = db.q("SELECT page_index, label FROM pages WHERE doc_id=? AND label IS NOT NULL ORDER BY page_index", (doc_id,))
    d["page_labels"] = {r["page_index"]: r["label"] for r in labels}
    return d


@route("GET", "/api/documents/(?P<id>\\d+)")
def documents_get(req):
    return doc_full(req.params["id"])


def _apply_doc_patch(doc_id, body, source="manual"):
    d = need(db.one("SELECT * FROM documents WHERE id=?", (doc_id,)), "Document")
    ch, src = {}, json.loads(d["meta_source"] or "{}")
    for f in BIB_FIELDS:
        if f in body and (body[f] or "") != (d[f] or ""):
            ch[f] = (body[f] or "").strip() if isinstance(body[f], str) else body[f]
            src[f] = source
    if "doc_type" in body and body["doc_type"] in DOC_TYPES:
        ch["doc_type"] = body["doc_type"]
    if "reading_status" in body and body["reading_status"] in READING:
        ch["reading_status"] = body["reading_status"]
    for f in ("favorite", "excluded"):
        if f in body:
            ch[f] = 1 if body[f] else 0
    if "last_page" in body:
        ch["last_page"] = int(body["last_page"])
        ch["last_opened_at"] = db.now()
        if d["reading_status"] == "unread" and "reading_status" not in ch and body.get("mark_reading"):
            ch["reading_status"] = "reading"
    if ch:
        ch["meta_source"] = json.dumps(src)
        if any(k in ch for k in BIB_FIELDS + ["doc_type"]):
            ch["updated_at"] = db.now()
        db.update("documents", doc_id, ch)
    if "tags" in body:
        set_links("document_tags", "doc_id", doc_id, "tag_id", tag_ids(body["tags"]))
    if "projects" in body:
        set_links("project_documents", "doc_id", doc_id, "project_id", body["projects"])
    if "collections" in body:
        set_links("collection_documents", "doc_id", doc_id, "collection_id", body["collections"])


@route("PATCH", "/api/documents/(?P<id>\\d+)")
def documents_patch(req):
    source = req.body.get("_source") if req.body.get("_source") in ("crossref", "import") else "manual"
    _apply_doc_patch(req.params["id"], req.body, source)
    return doc_full(req.params["id"])


@route("POST", "/api/documents")
def documents_create(req):
    """A reference without a file (website, book not yet owned as a file, imported citation)."""
    t = db.now()
    did = db.insert("documents", {"rel_path": "", "filename": "", "ext": "", "status": "nofile",
                                  "index_state": "reference", "title": req.body.get("title") or "Untitled reference",
                                  "doc_type": req.body.get("doc_type") if req.body.get("doc_type") in DOC_TYPES
                                  else "unclassified", "added_at": t, "updated_at": t})
    _apply_doc_patch(did, req.body)
    return doc_full(did)


@route("DELETE", "/api/documents/(?P<id>\\d+)")
def documents_delete(req):
    """Removes the database record only. The original file is never deleted."""
    d = need(db.one("SELECT status FROM documents WHERE id=?", (req.params["id"],)), "Document")
    if d["status"] == "present":
        raise HttpError(400, "This file still exists in a connected folder. Exclude it instead of removing the record.")
    work = integrity.doc_work(req.params["id"])
    if work and not req.query.get("force"):
        # Removing the record would also remove what hangs on it. The interface shows this list and asks again.
        raise HttpError(409, "This record carries work that would be removed or unlinked with it: " +
                        ", ".join(f"{n} {k}" for k, n in work.items()) + ".", {"work": work})
    for a in db.q("SELECT id FROM annotations WHERE doc_id=?", (req.params["id"],)):
        integrity.annotation_changed(a["id"], "The quotation that served as evidence was removed with its library record.")
    db.run("DELETE FROM documents WHERE id=?", (req.params["id"],))


@route("POST", "/api/documents/bulk")
def documents_bulk(req):
    ids = [int(i) for i in req.body.get("ids", [])]
    s = req.body.get("set", {})
    for i in ids:
        _apply_doc_patch(i, {k: v for k, v in s.items() if k in ("doc_type", "reading_status", "favorite", "excluded")})
        for name, table, col in (("tags", "document_tags", "tag_id"), ("projects", "project_documents", "project_id"),
                                 ("collections", "collection_documents", "collection_id")):
            add = req.body.get("add_" + name) or []
            rem = req.body.get("remove_" + name) or []
            if name == "tags":
                add = tag_ids(add)
                rem = [db.val("SELECT id FROM tags WHERE name=?", (n,)) for n in rem]
            for x in add:
                db.run(f"INSERT OR IGNORE INTO {table}(doc_id,{col}) VALUES(?,?)", (i, x))
            for x in rem:
                db.run(f"DELETE FROM {table} WHERE doc_id=? AND {col}=?", (i, x))
    return {"ok": True, "count": len(ids)}


def _doc_file(doc_id):
    d = doc_full(doc_id)
    if not d["file_available"]:
        raise HttpError(404, "The original file is not available right now (moved, deleted or drive disconnected).")
    return d


@route("GET", "/api/documents/(?P<id>\\d+)/file")
def documents_file(req):
    d = _doc_file(req.params["id"])
    name = urllib.parse.quote(d["filename"])
    return Response(file=d["abs_path"], ctype=extract.MEDIA_TYPES.get(d["ext"]),
                    headers={"Content-Disposition": f"inline; filename*=UTF-8''{name}", "Cache-Control": "no-store",
                             "Content-Security-Policy": "sandbox"})


@route("GET", "/api/documents/(?P<id>\\d+)/text")
def documents_text(req):
    return db.q("SELECT page_index, label, text FROM pages WHERE doc_id=? AND page_index>=? ORDER BY page_index LIMIT ?",
                (req.params["id"], req.int("from", 0), min(req.int("limit", 50), 500)))


@route("GET", "/api/documents/(?P<id>\\d+)/search")
def documents_search(req):
    fq = fts_query(req.query.get("q"))
    if not fq:
        return []
    if db.has_fts5():
        return db.q("""SELECT p.page_index, p.label, snippet(pages_fts, 0, '[[', ']]', ' … ', 16) AS snippet
            FROM pages_fts JOIN pages p ON p.id=pages_fts.rowid
            WHERE pages_fts MATCH ? AND p.doc_id=? ORDER BY p.page_index LIMIT 5000""", (fq, req.params["id"]))
    return db.q("SELECT page_index, label, substr(text,1,160) AS snippet FROM pages WHERE doc_id=? AND text LIKE ?",
                (req.params["id"], "%" + req.query["q"] + "%"))


def _open(args):
    if os.environ.get("DR_OPEN_CMD"):  # used by tests, so they never open Finder or Preview for real
        subprocess.Popen([os.environ["DR_OPEN_CMD"]] + args)
    elif sys.platform == "darwin":
        subprocess.Popen(["open"] + args)
    else:
        raise HttpError(400, "Opening files in other applications is only set up for macOS.")


@route("POST", "/api/documents/(?P<id>\\d+)/open")
def documents_open(req):
    _open([_doc_file(req.params["id"])["abs_path"]])


@route("POST", "/api/documents/(?P<id>\\d+)/reveal")
def documents_reveal(req):
    _open(["-R", _doc_file(req.params["id"])["abs_path"]])


@route("POST", "/api/documents/(?P<id>\\d+)/reindex")
def documents_reindex(req):
    d = _doc_file(req.params["id"])
    db.update("documents", d["id"], {"index_state": "pending"})
    indexer.enqueue(d["folder_id"])


@route("POST", "/api/documents/(?P<id>\\d+)/lookup")
def documents_lookup(req):
    """Looks a DOI up at Crossref (internet). Returns a suggestion; nothing is saved until the user applies it."""
    if db.get_setting("local_only", True):
        raise HttpError(400, "Local-only mode is on. Turn it off in Settings > Privacy to query Crossref.")
    doi = (req.body.get("doi") or "").strip()
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi)
    if not doi:
        raise HttpError(400, "A DOI is needed for the lookup")
    url = os.environ.get("DR_CROSSREF_URL", "https://api.crossref.org/works/") + urllib.parse.quote(doi)
    try:
        r = urllib.request.Request(url, headers={"User-Agent": f"ResearchWorkspace/{APP_VERSION} (local research library)"})
        with urllib.request.urlopen(r, timeout=15) as resp:
            m = json.loads(resp.read())["message"]
    except Exception as e:
        raise HttpError(502, f"Crossref could not be reached or does not know this DOI ({e})")
    return {"source": "crossref", "url": url, "fields": exports.crossref_fields(m)}


# ------------------------------------------------------------------ annotations

ANN_COLS = ("a.*, d.title AS doc_title, d.authors AS doc_authors, d.year AS doc_year, d.status AS doc_status, "
            "d.ext AS doc_ext")


@route("GET", "/api/annotations")
def annotations_list(req):
    w, a = ["1=1"], []
    if req.query.get("doc_id"):
        w.append("a.doc_id=?")
        a.append(req.query["doc_id"])
    if req.query.get("kind"):
        w.append("a.kind IN (%s)" % ",".join("?" * len(req.query["kind"].split(","))))
        a += req.query["kind"].split(",")
    if req.query.get("project"):
        w.append("a.doc_id IN (SELECT doc_id FROM project_documents WHERE project_id=?)")
        a.append(req.query["project"])
    if req.query.get("q"):
        w.append("(a.text LIKE ? OR a.comment LIKE ?)")
        a += ["%" + req.query["q"] + "%"] * 2
    order = "a.page_index, a.id" if req.query.get("doc_id") else "a.created_at DESC"
    where = " AND ".join(w)
    limit, offset = max(1, min(req.int("limit", 2000), 20000)), max(0, req.int("offset", 0))
    rows = db.q(f"SELECT {ANN_COLS} FROM annotations a JOIN documents d ON d.id=a.doc_id WHERE {where} "
                f"ORDER BY {order} LIMIT ? OFFSET ?", a + [limit, offset])
    qc = integrity.QuoteChecker()
    for r in rows:
        r["rects"] = json.loads(r["rects"])
        r["check"] = qc.check(r["doc_id"], r["page_index"], r["text"], r["kind"])
    if req.query.get("paged"):                        # with the total, so that the interface can say what is not shown
        total = db.val(f"SELECT COUNT(*) FROM annotations a JOIN documents d ON d.id=a.doc_id WHERE {where}", a)
        return {"total": total, "items": rows}
    return rows


def _ann(aid):
    r = need(db.one(f"SELECT {ANN_COLS} FROM annotations a JOIN documents d ON d.id=a.doc_id WHERE a.id=?", (aid,)),
             "Annotation")
    r["rects"] = json.loads(r["rects"])
    r["check"] = integrity.QuoteChecker().check(r["doc_id"], r["page_index"], r["text"], r["kind"])
    return r


@route("POST", "/api/annotations")
def annotations_create(req):
    b = req.body
    need(db.one("SELECT id FROM documents WHERE id=?", (b.get("doc_id"),)), "Document")
    if b.get("kind") not in ("highlight", "quote", "note", "bookmark", "region"):
        raise HttpError(400, "Unknown annotation kind")
    page = int(b.get("page_index", 0))
    # A printed page number is only pre-filled when the PDF itself carries page labels; it stays
    # 'unverified' until the user confirms it against the page.
    label = db.val("SELECT label FROM pages WHERE doc_id=? AND page_index=?", (b["doc_id"], page))
    t = db.now()
    aid = db.insert("annotations", {
        "doc_id": b["doc_id"], "kind": b["kind"], "page_index": page,
        "printed_page": b.get("printed_page") or label,
        "printed_verified": 1 if b.get("printed_verified") and (b.get("printed_page") or label) else 0,
        "color": b.get("color"), "text": b.get("text", ""), "comment": b.get("comment", ""),
        "rects": json.dumps(b.get("rects", [])), "image": b.get("image"), "created_at": t, "updated_at": t})
    return _ann(aid)


@route("PATCH", "/api/annotations/(?P<id>\\d+)")
def annotations_patch(req):
    """The saved wording and its place in the file cannot be changed here: a quotation stays what was selected.
    A changed printed page number is unverified again, and so is everything verified with it as evidence."""
    old = need(db.one("SELECT * FROM annotations WHERE id=?", (req.params["id"],)), "Annotation")
    ch = {k: req.body[k] for k in ("color", "comment", "printed_page", "kind") if k in req.body}
    if "kind" in ch and ch["kind"] not in ("highlight", "quote", "note", "bookmark", "region"):
        raise HttpError(400, "Unknown annotation kind")
    if "printed_page" in ch:
        ch["printed_page"] = (ch["printed_page"] or "").strip() or None
    if "printed_verified" in req.body:
        ch["printed_verified"] = 1 if req.body["printed_verified"] else 0
    page_changed = "printed_page" in ch and (ch["printed_page"] or "") != (old["printed_page"] or "")
    reset = ""
    if page_changed and old["printed_verified"]:
        ch["printed_verified"] = 0
        reset = "The printed page number changed, so it is unverified again. Check it against the page and tick it."
        integrity.unverified("annotation", old["id"], (old["text"] or "Annotation")[:80], "The printed page number was changed.",
                             f"read/{old['doc_id']}?page={old['page_index'] + 1}&ann={old['id']}")
    if not (ch["printed_page"] if "printed_page" in ch else old["printed_page"]):
        ch["printed_verified"] = 0                    # a tick without a page number says nothing
    ch["updated_at"] = db.now()
    db.update("annotations", old["id"], ch)
    if page_changed:
        n = integrity.annotation_changed(old["id"], "The page number of a quotation used as evidence was changed.")
        if n:
            reset = (reset + " " if reset else "") + f"{n} item(s) verified with this quotation as evidence are unverified again."
    out = _ann(old["id"])
    if reset:
        out["verification_reset"] = reset
    return out


@route("DELETE", "/api/annotations/(?P<id>\\d+)")
def annotations_delete(req):
    n = integrity.annotation_changed(req.params["id"], "The quotation that served as evidence was deleted.")
    db.run("DELETE FROM annotations WHERE id=?", (req.params["id"],))
    return {"ok": True, **({"verification_reset": f"{n} item(s) verified with this quotation as evidence are unverified again."} if n else {})}


# ------------------------------------------------------------------ notes

def _note(nid):
    n = need(db.one("""SELECT n.*, d.title AS doc_title, d.ext AS doc_ext FROM notes n LEFT JOIN documents d ON d.id=n.doc_id
        WHERE n.id=?""", (nid,)), "Note")
    n["tags"] = [r["name"] for r in db.q(
        "SELECT t.name FROM note_tags nt JOIN tags t ON t.id=nt.tag_id WHERE nt.note_id=? ORDER BY t.name", (nid,))]
    n["projects"] = [r["project_id"] for r in db.q("SELECT project_id FROM project_notes WHERE note_id=?", (nid,))]
    n["versions"] = db.q("SELECT id, saved_at, length(body) AS chars FROM note_versions WHERE note_id=? "
                         "ORDER BY id DESC LIMIT 50", (nid,))
    n["n_versions"] = db.val("SELECT COUNT(*) FROM note_versions WHERE note_id=?", (nid,))   # all are kept; the newest 50 are listed
    n["backlinks"] = db.q("""SELECT DISTINCT n.id, n.title FROM note_links l JOIN notes n ON n.id=l.note_id
        WHERE l.target_title=? COLLATE NOCASE AND n.id!=?""", (n["title"], nid)) if n["title"] else []
    return n


@route("GET", "/api/notes")
def notes_list(req):
    w, a = ["1=1"], []
    qs = req.query
    if qs.get("kind"):
        w.append("n.kind=?")
        a.append(qs["kind"])
    if qs.get("inbox"):
        w.append("n.inbox=1")
    if qs.get("doc_id"):
        w.append("n.doc_id=?")
        a.append(qs["doc_id"])
    if qs.get("project"):
        w.append("n.id IN (SELECT note_id FROM project_notes WHERE project_id=?)")
        a.append(qs["project"])
    if qs.get("tag"):
        w.append("n.id IN (SELECT note_id FROM note_tags nt JOIN tags t ON t.id=nt.tag_id WHERE t.name=?)")
        a.append(qs["tag"])
    if qs.get("q"):
        fq = fts_query(qs["q"])
        if fq and db.has_fts5():
            w.append("n.id IN (SELECT rowid FROM notes_fts WHERE notes_fts MATCH ?)")
            a.append(fq)
        else:
            w.append("(n.title LIKE ? OR n.body LIKE ?)")
            a += ["%" + qs["q"] + "%"] * 2
    if qs.get("title"):                               # the note with exactly this title, for [[links]]
        w.append("n.title=? COLLATE NOCASE")
        a.append(qs["title"].strip())
    where = " AND ".join(w)
    limit, offset = max(1, min(req.int("limit", 500), 100000)), max(0, req.int("offset", 0))
    rows = db.q(f"""SELECT n.id, n.title, substr(n.body,1,240) AS excerpt, n.kind, n.verified, n.inbox, n.pinned,
        n.doc_id, n.page_index, n.created_at, n.updated_at,
        (SELECT GROUP_CONCAT(t.name,'|') FROM note_tags nt JOIN tags t ON t.id=nt.tag_id WHERE nt.note_id=n.id) AS tags
        FROM notes n WHERE {where} ORDER BY n.pinned DESC, n.updated_at DESC, n.id DESC LIMIT ? OFFSET ?""",
                a + [limit, offset])
    for r in rows:
        r["tags"] = r["tags"].split("|") if r["tags"] else []
    if qs.get("paged"):                               # with the total, so that the interface can say what is not shown
        return {"total": db.val(f"SELECT COUNT(*) FROM notes n WHERE {where}", a), "items": rows}
    return rows


def _note_links(nid, body):
    db.run("DELETE FROM note_links WHERE note_id=?", (nid,))
    for t in dict.fromkeys(m.strip() for m in re.findall(r"\[\[([^\]|#]+)", body or "")):
        if t:
            db.insert("note_links", {"note_id": nid, "target_title": t})


@route("POST", "/api/notes")
def notes_create(req):
    b, t = req.body, db.now()
    nid = db.insert("notes", {
        "title": b.get("title", ""), "body": b.get("body", ""),
        "kind": b.get("kind") if b.get("kind") in NOTE_KINDS else "idea",
        "inbox": 1 if b.get("inbox") else 0, "doc_id": b.get("doc_id"), "page_index": b.get("page_index"),
        "created_at": t, "updated_at": t})
    _note_links(nid, b.get("body"))
    if b.get("tags"):
        set_links("note_tags", "note_id", nid, "tag_id", tag_ids(b["tags"]))
    if b.get("projects"):
        set_links("project_notes", "note_id", nid, "project_id", b["projects"])
    return _note(nid)


@route("GET", "/api/notes/(?P<id>\\d+)")
def notes_get(req):
    return _note(req.params["id"])


@route("PATCH", "/api/notes/(?P<id>\\d+)")
def notes_patch(req):
    nid, b = req.params["id"], req.body
    old = need(db.one("SELECT * FROM notes WHERE id=?", (nid,)), "Note")
    ch = {}
    for k in ("title", "body"):
        if k in b and b[k] != old[k]:
            ch[k] = b[k]
    if ch:
        # Version history: keep the previous text when the last snapshot is older than 10 minutes.
        last = db.val("SELECT saved_at FROM note_versions WHERE note_id=? ORDER BY id DESC LIMIT 1", (nid,))
        if (old["body"] or old["title"]) and (not last or _minutes_between(last, db.now()) >= 10):
            db.insert("note_versions", {"note_id": nid, "title": old["title"], "body": old["body"],
                                        "saved_at": db.now()})
        ch["updated_at"] = db.now()
    if "kind" in b and b["kind"] in NOTE_KINDS:
        ch["kind"] = b["kind"]
    for k in ("verified", "inbox", "pinned"):
        if k in b:
            ch[k] = 1 if b[k] else 0
    for k in ("doc_id", "page_index"):
        if k in b:
            ch[k] = b[k]
    # A note that was ticked as verified is unverified again when its text or its source changes.
    changed = [k for k in ("title", "body", "doc_id", "page_index") if k in ch and ch[k] != old[k]]
    reset = ""
    if changed and old["verified"]:
        ch["verified"] = 0
        what = "text" if ("body" in changed or "title" in changed) else "source"
        reset = f"The {what} of this note changed, so it is no longer marked verified. Check it and tick it again."
        integrity.unverified("note", nid, old["title"] or "Untitled note", f"The {what} of the note was changed.", f"notes/{nid}")
    db.update("notes", nid, ch)
    if "body" in ch:
        _note_links(nid, ch["body"])
    if "tags" in b:
        set_links("note_tags", "note_id", nid, "tag_id", tag_ids(b["tags"]))
    if "projects" in b:
        set_links("project_notes", "note_id", nid, "project_id", b["projects"])
    out = _note(nid)
    if reset:
        out["verification_reset"] = reset
    return out


def _minutes_between(a, b):
    import datetime
    f = "%Y-%m-%dT%H:%M:%S"
    return (datetime.datetime.strptime(b, f) - datetime.datetime.strptime(a, f)).total_seconds() / 60


@route("DELETE", "/api/notes/(?P<id>\\d+)")
def notes_delete(req):
    db.run("DELETE FROM notes WHERE id=?", (req.params["id"],))


@route("GET", "/api/notes/(?P<id>\\d+)/versions/(?P<vid>\\d+)")
def notes_version(req):
    return need(db.one("SELECT * FROM note_versions WHERE id=? AND note_id=?", (req.params["vid"], req.params["id"])),
                "Version")


@route("POST", "/api/notes/(?P<id>\\d+)/versions/(?P<vid>\\d+)/restore")
def notes_restore(req):
    v = notes_version(req)
    old = db.one("SELECT * FROM notes WHERE id=?", (req.params["id"],))
    db.insert("note_versions", {"note_id": old["id"], "title": old["title"], "body": old["body"], "saved_at": db.now()})
    db.update("notes", old["id"], {"title": v["title"], "body": v["body"], "verified": 0, "updated_at": db.now()})
    _note_links(old["id"], v["body"])
    out = _note(old["id"])
    if old["verified"]:
        integrity.unverified("note", old["id"], old["title"] or "Untitled note", "An earlier version of the note was restored.", f"notes/{old['id']}")
        out["verification_reset"] = "An earlier version was restored, so the note is no longer marked verified."
    return out


# ------------------------------------------------------------------ projects, tasks, tags, collections

def _project(pid):
    p = need(db.one("SELECT * FROM projects WHERE id=?", (pid,)), "Project")
    p["sections"] = json.loads(p["sections"])
    p["documents"] = db.q(f"""SELECT {LIST_COLS} FROM documents d JOIN project_documents pd ON pd.doc_id=d.id
        WHERE pd.project_id=? ORDER BY d.authors COLLATE NOCASE, d.title COLLATE NOCASE""", (pid,))
    p["notes"] = db.q("""SELECT n.id, n.title, n.kind, n.verified, n.updated_at, substr(n.body,1,200) AS excerpt
        FROM notes n JOIN project_notes pn ON pn.note_id=n.id WHERE pn.project_id=? ORDER BY n.updated_at DESC""", (pid,))
    p["tasks"] = task_rows("t.project_id=?", (pid,))
    p["quotes"] = db.val("""SELECT COUNT(*) FROM annotations a JOIN project_documents pd ON pd.doc_id=a.doc_id
        WHERE pd.project_id=? AND a.kind IN ('quote','highlight')""", (pid,))
    return p


@route("GET", "/api/projects")
def projects_list(req):
    return db.q("""SELECT p.id, p.name, p.subtitle, p.status, p.updated_at,
        (SELECT COUNT(*) FROM project_documents d WHERE d.project_id=p.id) AS n_docs,
        (SELECT COUNT(*) FROM project_notes n WHERE n.project_id=p.id) AS n_notes,
        (SELECT COUNT(*) FROM tasks t WHERE t.project_id=p.id AND t.done=0) AS n_tasks
        FROM projects p ORDER BY p.sort, p.id""")


@route("POST", "/api/projects")
def projects_create(req):
    t = db.now()
    secs = req.body.get("sections") or [{"title": s, "body": ""} for s in DEFAULT_SECTIONS]
    pid = db.insert("projects", {"name": req.body.get("name") or "Untitled project",
                                 "subtitle": req.body.get("subtitle", ""), "sections": json.dumps(secs),
                                 "sort": db.val("SELECT COALESCE(MAX(sort),0)+1 FROM projects"),
                                 "created_at": t, "updated_at": t})
    return _project(pid)


@route("GET", "/api/projects/(?P<id>\\d+)")
def projects_get(req):
    return _project(req.params["id"])


@route("PATCH", "/api/projects/(?P<id>\\d+)")
def projects_patch(req):
    ch = {k: req.body[k] for k in ("name", "subtitle", "status", "sort") if k in req.body}
    if "sections" in req.body:
        ch["sections"] = json.dumps(req.body["sections"])
    ch["updated_at"] = db.now()
    db.update("projects", req.params["id"], ch)
    for name, table, col in (("documents", "project_documents", "doc_id"), ("notes", "project_notes", "note_id")):
        for x in req.body.get("add_" + name) or []:
            db.run(f"INSERT OR IGNORE INTO {table}(project_id,{col}) VALUES(?,?)", (req.params["id"], x))
        for x in req.body.get("remove_" + name) or []:
            db.run(f"DELETE FROM {table} WHERE project_id=? AND {col}=?", (req.params["id"], x))
    return _project(req.params["id"])


@route("DELETE", "/api/projects/(?P<id>\\d+)")
def projects_delete(req):
    db.run("DELETE FROM projects WHERE id=?", (req.params["id"],))


def task_rows(where="1=1", args=(), order="t.done, COALESCE(t.due,'9999'), t.priority, t.id DESC", limit=None):
    """Tasks with their dependencies. `blocked` is 1 while the task is open and waits for an unfinished task."""
    rows = db.q(f"""SELECT t.*, p.name AS project_name, d.title AS doc_title FROM tasks t
        LEFT JOIN projects p ON p.id=t.project_id LEFT JOIN documents d ON d.id=t.doc_id
        WHERE {where} ORDER BY {order}""" + (f" LIMIT {int(limit)}" if limit else ""), args)
    deps = {}
    for r in db.q("""SELECT td.task_id, td.depends_on, x.title, x.done FROM task_deps td JOIN tasks x ON x.id=td.depends_on
                     ORDER BY x.done, x.title COLLATE NOCASE"""):
        deps.setdefault(r["task_id"], []).append({"id": r["depends_on"], "title": r["title"], "done": r["done"]})
    for r in rows:
        r["depends_on"] = deps.get(r["id"], [])
        r["blocked"] = 1 if not r["done"] and any(not x["done"] for x in r["depends_on"]) else 0
    return rows


def _task(tid):
    return need((task_rows("t.id=?", (tid,)) or [None])[0], "Task")


def _set_task_deps(tid, ids):
    """Replaces the tasks that `tid` waits for. Refuses unknown tasks, itself, and circles."""
    tid = int(tid)
    want = list(dict.fromkeys(int(x) for x in ids or []))
    if tid in want:
        raise HttpError(400, "A task cannot wait for itself")
    for x in want:
        need(db.one("SELECT id FROM tasks WHERE id=?", (x,)), "Task to wait for")
    edges = {}
    for r in db.q("SELECT task_id, depends_on FROM task_deps WHERE task_id!=?", (tid,)):
        edges.setdefault(r["task_id"], []).append(r["depends_on"])
    seen, stack = set(), list(want)
    while stack:                                  # would any of the wanted tasks, directly or not, wait for this one?
        x = stack.pop()
        if x == tid:
            raise HttpError(400, "This would make a circle: one of these tasks already waits for this task")
        if x not in seen:
            seen.add(x)
            stack += edges.get(x, [])
    with db.tx():
        db.conn().execute("DELETE FROM task_deps WHERE task_id=?", (tid,))
        for x in want:
            db.conn().execute("INSERT INTO task_deps(task_id, depends_on) VALUES(?,?)", (tid, x))


def _project_links(pid):
    """The projects connected to `pid`, with the note and the number of library documents both projects share."""
    pid = int(pid)
    return db.q("""SELECT l.id, l.note, l.created_at, o.id AS project_id, o.name, o.subtitle, o.status,
        (SELECT COUNT(*) FROM project_documents x JOIN project_documents y ON y.doc_id=x.doc_id
          WHERE x.project_id=l.a_id AND y.project_id=l.b_id) AS shared_documents,
        (SELECT COUNT(*) FROM precedent_projects x JOIN precedent_projects y ON y.precedent_id=x.precedent_id
          WHERE x.project_id=l.a_id AND y.project_id=l.b_id) AS shared_precedents
        FROM project_links l JOIN projects o ON o.id = CASE WHEN l.a_id=? THEN l.b_id ELSE l.a_id END
        WHERE l.a_id=? OR l.b_id=? ORDER BY o.sort, o.id""", (pid, pid, pid))


@route("GET", "/api/projects/(?P<id>\\d+)/links")
def project_links(req):
    need(db.one("SELECT id FROM projects WHERE id=?", (req.params["id"],)), "Project")
    return _project_links(req.params["id"])


@route("POST", "/api/projects/(?P<id>\\d+)/links")
def project_links_create(req):
    pid = int(req.params["id"])
    try:
        other = int(req.body.get("project_id") or 0)
    except (TypeError, ValueError):
        raise HttpError(400, "Choose a project to connect")
    need(db.one("SELECT id FROM projects WHERE id=?", (pid,)), "Project")
    need(db.one("SELECT id FROM projects WHERE id=?", (other,)), "Project to connect")
    if other == pid:
        raise HttpError(400, "A project cannot be connected to itself")
    a, b = min(pid, other), max(pid, other)
    if db.one("SELECT id FROM project_links WHERE a_id=? AND b_id=?", (a, b)):
        raise HttpError(400, "These two projects are already connected")
    db.insert("project_links", {"a_id": a, "b_id": b, "note": req.body.get("note") or "", "created_at": db.now()})
    return _project_links(pid)


@route("PATCH", "/api/project-links/(?P<id>\\d+)")
def project_links_patch(req):
    need(db.one("SELECT id FROM project_links WHERE id=?", (req.params["id"],)), "Connection")
    if "note" in req.body:
        db.update("project_links", req.params["id"], {"note": req.body["note"] or ""})
    return db.one("SELECT * FROM project_links WHERE id=?", (req.params["id"],))


@route("DELETE", "/api/project-links/(?P<id>\\d+)")
def project_links_delete(req):
    """Removes the connection only. Both projects stay as they are."""
    db.run("DELETE FROM project_links WHERE id=?", (req.params["id"],))


@route("GET", "/api/projects/(?P<id>\\d+)/timeline")
def project_timeline(req):
    """Dated records that already exist for this project, in date order. Nothing is added or estimated:
    tasks of kind milestone or deadline (due date), publications of the project (submission deadline, submitted,
    published) and interviews (interview date). Interviews carry the participant code only, never a name."""
    pid = req.params["id"]
    need(db.one("SELECT id FROM projects WHERE id=?", (pid,)), "Project")
    ev = []
    for t in db.q("""SELECT id, title, kind, due, done FROM tasks WHERE project_id=? AND kind IN ('milestone','deadline')
                     AND due IS NOT NULL AND due!=''""", (pid,)):
        ev.append({"date": t["due"][:10], "kind": t["kind"], "title": t["title"], "ref": "task", "ref_id": t["id"],
                   "done": t["done"], "detail": ""})
    for p in db.q("""SELECT p.id, p.title, p.status, p.venue, p.deadline, p.submitted_on, p.published_on FROM publications p
                     JOIN publication_projects pp ON pp.publication_id=p.id WHERE pp.project_id=?""", (pid,)):
        for col, kind in (("deadline", "submission_deadline"), ("submitted_on", "submitted"), ("published_on", "published")):
            if p[col]:
                ev.append({"date": p[col][:10], "kind": kind, "title": p["title"], "ref": "publication", "ref_id": p["id"],
                           "done": 0 if kind == "submission_deadline" and p["status"] in ("draft", "revision") else 1,
                           "detail": p["venue"] or ""})
    for i in db.q("""SELECT i.id, i.title, i.date, pt.code FROM iv_interviews i LEFT JOIN iv_participants pt ON pt.id=i.participant_id
                     WHERE i.project_id=? AND i.date IS NOT NULL AND i.date!=''""", (pid,)):
        ev.append({"date": i["date"][:10], "kind": "interview", "title": i["title"] or "Interview", "ref": "interview",
                   "ref_id": i["id"], "done": 1, "detail": i["code"] or ""})
    ev.sort(key=lambda e: (e["date"], e["kind"], e["ref_id"]))
    undated = db.val("""SELECT COUNT(*) FROM tasks WHERE project_id=? AND kind IN ('milestone','deadline')
                        AND (due IS NULL OR due='')""", (pid,))
    return {"events": ev, "undated_milestones": undated}


@route("GET", "/api/tasks")
def tasks_list(req):
    w, a = ["1=1"], []
    if req.query.get("project"):
        w.append("t.project_id=?")
        a.append(req.query["project"])
    if req.query.get("open"):
        w.append("t.done=0")
    return task_rows(" AND ".join(w), a)


@route("GET", "/api/calendar")
def calendar(req):
    """Everything with a date between ?from and ?to (YYYY-MM-DD, inclusive): tasks by due date and the
    submission deadlines of publications that are still open (draft or revision requested)."""
    lo, hi = req.query.get("from") or "", req.query.get("to") or ""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", lo) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", hi) or lo > hi:
        raise HttpError(400, "Give 'from' and 'to' as dates, for example 2026-11-01")
    return {
        "tasks": task_rows("t.due IS NOT NULL AND substr(t.due,1,10) BETWEEN ? AND ?", (lo, hi), "t.due, t.done, t.priority, t.id"),
        "deadlines": db.q("""SELECT id, title, kind, status, deadline, venue FROM publications
            WHERE deadline IS NOT NULL AND substr(deadline,1,10) BETWEEN ? AND ? AND status IN ('draft','revision')
            ORDER BY deadline, id""", (lo, hi)),
        "undated_open": db.val("SELECT COUNT(*) FROM tasks WHERE done=0 AND (due IS NULL OR due='')"),
    }


@route("POST", "/api/tasks")
def tasks_create(req):
    b = req.body
    if not (b.get("title") or "").strip():
        raise HttpError(400, "A task needs a title")
    tid = db.insert("tasks", {"title": b["title"].strip(), "detail": b.get("detail", ""),
                              "project_id": b.get("project_id"), "doc_id": b.get("doc_id"),
                              "kind": b.get("kind", "task"), "priority": int(b.get("priority", 2)),
                              "due": b.get("due") or None, "created_at": db.now()})
    if b.get("depends_on"):
        _set_task_deps(tid, b["depends_on"])
    return _task(tid)


@route("PATCH", "/api/tasks/(?P<id>\\d+)")
def tasks_patch(req):
    tid = req.params["id"]
    need(db.one("SELECT id FROM tasks WHERE id=?", (tid,)), "Task")
    ch = {k: req.body[k] for k in ("title", "detail", "project_id", "doc_id", "kind", "priority", "due")
          if k in req.body}
    if "due" in ch:
        ch["due"] = ch["due"] or None
    if "done" in req.body:
        ch["done"] = 1 if req.body["done"] else 0
        ch["done_at"] = db.now() if req.body["done"] else None
    if "depends_on" in req.body:
        _set_task_deps(tid, req.body["depends_on"])
    db.update("tasks", tid, ch)
    return _task(tid)


@route("DELETE", "/api/tasks/(?P<id>\\d+)")
def tasks_delete(req):
    db.run("DELETE FROM tasks WHERE id=?", (req.params["id"],))


@route("PATCH", "/api/tags/(?P<id>\\d+)")
def tags_patch(req):
    db.update("tags", req.params["id"], {"name": req.body["name"].strip()})


@route("DELETE", "/api/tags/(?P<id>\\d+)")
def tags_delete(req):
    db.run("DELETE FROM tags WHERE id=?", (req.params["id"],))


@route("POST", "/api/collections")
def collections_create(req):
    name = (req.body.get("name") or "").strip()
    if not name:
        raise HttpError(400, "A collection needs a name")
    db.run("INSERT OR IGNORE INTO collections(name) VALUES(?)", (name,))
    return db.one("SELECT * FROM collections WHERE name=?", (name,))


@route("PATCH", "/api/collections/(?P<id>\\d+)")
def collections_patch(req):
    db.update("collections", req.params["id"], {"name": req.body["name"].strip()})


@route("DELETE", "/api/collections/(?P<id>\\d+)")
def collections_delete(req):
    db.run("DELETE FROM collections WHERE id=?", (req.params["id"],))


@route("GET", "/api/integrity/log")
def integrity_log(req):
    """Every verification the application removed by itself, newest first, with the reason."""
    return integrity.log_rows(max(1, min(req.int("limit", 100), 500)), max(0, req.int("offset", 0)))


# ------------------------------------------------------------------ search and overview

@route("GET", "/api/search")
def search(req):
    text = (req.query.get("q") or "").strip()
    fq = fts_query(text)
    limit = min(req.int("limit", 30), 200)
    if not fq:
        return {"documents": [], "pages": [], "notes": [], "annotations": [], "precedents": []}
    plike = "%" + text + "%"
    precedents = db.q("""SELECT p.id, p.name, p.architect, p.location, p.year FROM precedents p
        WHERE p.name LIKE ? OR p.architect LIKE ? OR p.location LIKE ? OR p.typology LIKE ? OR p.description LIKE ?
        OR p.id IN (SELECT precedent_id FROM pr_answers WHERE value LIKE ?) ORDER BY p.name COLLATE NOCASE LIMIT ?""",
                       [plike] * 6 + [limit])
    scope, sargs = "", []
    if req.query.get("project"):
        scope = " AND d.id IN (SELECT doc_id FROM project_documents WHERE project_id=?)"
        sargs = [req.query["project"]]
    if not db.has_fts5():
        like = "%" + text + "%"
        return {
            "documents": db.q("SELECT id,title,authors,year,doc_type FROM documents d WHERE (title LIKE ? OR authors "
                              "LIKE ?) AND excluded=0" + scope + " LIMIT ?", [like, like] + sargs + [limit]),
            "pages": db.q("SELECT p.doc_id, p.page_index, p.label, substr(p.text,1,200) AS snippet, d.title, d.authors,"
                          " d.year, d.ext FROM pages p JOIN documents d ON d.id=p.doc_id WHERE p.text LIKE ? AND d.excluded=0"
                          + scope + " LIMIT ?", [like] + sargs + [limit]),
            "notes": db.q("SELECT id,title,kind,substr(body,1,200) AS snippet FROM notes WHERE title LIKE ? OR body "
                          "LIKE ? LIMIT ?", (like, like, limit)),
            "annotations": db.q("SELECT a.id,a.doc_id,a.page_index,a.kind,a.text AS snippet,d.title FROM annotations a "
                                "JOIN documents d ON d.id=a.doc_id WHERE a.text LIKE ? OR a.comment LIKE ? LIMIT ?",
                                (like, like, limit)),
            "precedents": precedents,
        }
    return {
        "documents": db.q("""SELECT d.id, d.title, d.authors, d.year, d.doc_type, d.status FROM documents_fts
            JOIN documents d ON d.id=documents_fts.rowid WHERE documents_fts MATCH ? AND d.excluded=0""" + scope +
                          " ORDER BY bm25(documents_fts, 10, 5, 2, 1, 2, 1) LIMIT ?", [fq] + sargs + [limit]),
        "pages": db.q("""SELECT p.doc_id, p.page_index, p.label, d.title, d.authors, d.year, d.status, d.ext,
            snippet(pages_fts, 0, '[[', ']]', ' … ', 24) AS snippet FROM pages_fts
            JOIN pages p ON p.id=pages_fts.rowid JOIN documents d ON d.id=p.doc_id
            WHERE pages_fts MATCH ? AND d.excluded=0""" + scope + " ORDER BY bm25(pages_fts) LIMIT ?",
                      [fq] + sargs + [limit]),
        "notes": db.q("""SELECT n.id, n.title, n.kind, snippet(notes_fts, 1, '[[', ']]', ' … ', 20) AS snippet
            FROM notes_fts JOIN notes n ON n.id=notes_fts.rowid WHERE notes_fts MATCH ?
            ORDER BY bm25(notes_fts, 5, 1) LIMIT ?""", (fq, limit)),
        "annotations": db.q("""SELECT a.id, a.doc_id, a.page_index, a.kind, d.title,
            snippet(annotations_fts, 0, '[[', ']]', ' … ', 24) AS snippet FROM annotations_fts
            JOIN annotations a ON a.id=annotations_fts.rowid JOIN documents d ON d.id=a.doc_id
            WHERE annotations_fts MATCH ? ORDER BY bm25(annotations_fts) LIMIT ?""", (fq, limit)),
        "precedents": precedents,
    }


@route("GET", "/api/overview")
def overview(req):
    base = "excluded=0 AND index_state!='unsupported'"
    return {
        "projects": [p for p in projects_list(req) if p["status"] == "active"],
        "continue": db.q(f"""SELECT id,title,authors,year,last_page,page_count,last_opened_at,status,ext,filename FROM documents
            WHERE {base} AND last_opened_at IS NOT NULL AND reading_status!='completed'
            ORDER BY last_opened_at DESC LIMIT 6"""),
        "recent_docs": db.q(f"SELECT id,title,authors,year,doc_type,added_at,ext,filename FROM documents WHERE {base} "
                            "ORDER BY added_at DESC, id DESC LIMIT 8"),
        "recent_notes": db.q("SELECT id,title,kind,updated_at,substr(body,1,140) AS excerpt FROM notes WHERE inbox=0 "
                             "ORDER BY updated_at DESC LIMIT 6"),
        "inbox": db.q("SELECT id,title,substr(body,1,200) AS excerpt,created_at FROM notes WHERE inbox=1 "
                      "ORDER BY created_at DESC LIMIT 8"),
        "quotes": db.q(f"""SELECT {ANN_COLS} FROM annotations a JOIN documents d ON d.id=a.doc_id
            WHERE a.kind='quote' ORDER BY a.created_at DESC LIMIT 5"""),
        "tasks": task_rows("t.done=0", (), "COALESCE(t.due,'9999'), t.priority", 10),
        "deadlines": db.q("""SELECT id, title, kind, status, deadline, venue FROM publications
            WHERE deadline IS NOT NULL AND deadline!='' AND status IN ('draft','revision') ORDER BY deadline LIMIT 8"""),
        "unclassified": db.val(f"SELECT COUNT(*) FROM documents WHERE {base} AND doc_type='unclassified'"),
        "reading": db.q(f"SELECT reading_status AS k, COUNT(*) AS n FROM documents WHERE {base} GROUP BY reading_status"),
        "total_docs": db.val(f"SELECT COUNT(*) FROM documents WHERE {base}"),
    }


# ------------------------------------------------------------------ exports, imports, backups

def _ids(req):
    return [int(x) for x in (req.query.get("ids") or "").split(",") if x.strip().isdigit()]


def _export_docs(req):
    if req.query.get("project"):
        return db.q("SELECT d.* FROM documents d JOIN project_documents p ON p.doc_id=d.id WHERE p.project_id=?",
                    (req.query["project"],))
    ids = _ids(req)
    if ids:
        return db.q("SELECT * FROM documents WHERE id IN (%s)" % ",".join("?" * len(ids)), ids)
    return db.q("SELECT * FROM documents WHERE excluded=0 AND index_state!='unsupported'")


def _download(text, name, ctype="text/plain; charset=utf-8"):
    return Response(text.encode("utf-8"), ctype=ctype, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@route("GET", "/api/export/bibtex")
def export_bibtex(req):
    return _download(exports.bibtex(_export_docs(req)), "research-workspace.bib")


@route("GET", "/api/export/ris")
def export_ris(req):
    return _download(exports.ris(_export_docs(req)), "research-workspace.ris")


@route("GET", "/api/export/annotations")
def export_annotations(req):
    fmt = req.query.get("format", "md")
    return _download(exports.annotations(req.query.get("doc_id"), req.query.get("project"), fmt), f"annotations.{fmt}",
                     "application/json" if fmt == "json" else "text/plain; charset=utf-8")


@route("GET", "/api/export/context")
def export_context(req):
    """Research context package. See exports.context for the meaning of the parameters."""
    q = req.query
    fmt = q.get("format", "md")
    if fmt not in ("md", "txt", "json", "csv"):
        raise HttpError(400, "Unknown format")
    nums = lambda key: [int(x) for x in (q.get(key) or "").split(",") if x.strip().isdigit()]
    pages = []
    for item in (q.get("pages") or "").split(","):  # doc_id:pdf_page (1-based), for example 12:5
        m = re.match(r"^(\d+):(\d+)$", item.strip())
        if m and int(m.group(2)) >= 1:
            pages.append((int(m.group(1)), int(m.group(2)) - 1))
    pkg = exports.context(q.get("project"), nums("ids"), nums("notes"), fmt,
                          precedent_ids=nums("precedents"), matrix_ids=nums("matrices"), explicit=bool(q.get("explicit")),
                          parts=[p for p in (q.get("parts") or "").split(",") if p] or None,
                          quote_ids=nums("quotes") if "quotes" in q else None, pages=pages,
                          interview_ids=nums("interviews"))
    if q.get("download"):
        return _download(pkg, f"research-context.{fmt}")
    return {"text": pkg}


@route("POST", "/api/import/references")
def import_references(req):
    return exports.import_references(req.body.get("text", ""), _apply_doc_patch)


@route("POST", "/api/export/all")
def export_all(req):
    return {"path": exports.export_all()}


@route("GET", "/api/backups")
def backups_list(req):
    return backup.listing()


@route("POST", "/api/backups")
def backups_create(req):
    return backup.create("manual")


@route("POST", "/api/backups/restore")
def backups_restore(req):
    return backup.restore(req.body.get("name"), req.body.get("path"))
