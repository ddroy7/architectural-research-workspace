"""Zotero: live, one-way sync from the Zotero library on this Mac into Research Workspace.

Rules of this module:
- Zotero's files are only read. Zotero's database is never opened in place: it is copied into the Data folder, the
  copy is read and deleted again. Nothing is ever written to Zotero.
- Direction: Zotero -> Research Workspace. A field you typed here by hand is never overwritten.
- Nothing is deleted here when an item disappears in Zotero; the record is only marked "no longer in Zotero".
- Off by default. It uses no internet and no Zotero account: it reads the local database file.
"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import threading
import time

from . import db, paths
from .api import BIB_FIELDS, DOC_TYPES, _apply_doc_patch
from .web import HttpError, route

DEFAULTS = {"enabled": False, "dir": "~/Zotero"}
FIELDS = {"title": "title", "publisher": "publisher", "DOI": "doi", "ISBN": "isbn", "abstractNote": "abstract", "url": "source_url"}
JOURNAL = ("publicationTitle", "bookTitle", "proceedingsTitle", "university", "institution")
TYPES = {"book": "book", "bookSection": "chapter", "journalArticle": "journal", "conferencePaper": "conference", "thesis": "dissertation",
         "report": "report", "webpage": "website", "blogPost": "website", "interview": "interview", "presentation": "conference",
         "magazineArticle": "journal", "newspaperArticle": "journal", "preprint": "journal"}
NEEDED = ("items", "itemTypes", "itemData", "itemDataValues", "fields", "creators", "itemCreators", "creatorTypes", "itemAttachments",
          "tags", "itemTags", "collections", "collectionItems", "deletedItems")
_stop = threading.Event()
_lock = threading.Lock()
_seen = {"sig": None}


def conf():
    return {**DEFAULTS, **(db.get_setting("zotero", {}) or {})}


def zdir(c=None):
    return os.path.abspath(os.path.expanduser((c or conf())["dir"] or "~/Zotero"))


def _db_sig(d):
    """Changes whenever Zotero writes its database."""
    out = []
    for n in ("zotero.sqlite", "zotero.sqlite-journal", "zotero.sqlite-wal"):
        try:
            st = os.stat(os.path.join(d, n))
            out.append((n, st.st_size, st.st_mtime))
        except OSError:
            pass
    return tuple(out)


def _sig(d):
    """Also changes when files were indexed here, so that a reference can be matched to its file once that is known."""
    return _db_sig(d), db.val("SELECT COUNT(*) FROM documents WHERE status='present'")


def read_library(d):
    """Reads Zotero's library from a temporary copy of its database. Returns a list of items."""
    src = os.path.join(d, "zotero.sqlite")
    if not os.path.isfile(src):
        raise HttpError(400, f"No Zotero database was found in {d} (zotero.sqlite). Check the folder in Settings, Zotero.")
    tmp = os.path.join(paths.data_dir(), "zotero-snapshot")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    try:
        for n in ("zotero.sqlite", "zotero.sqlite-journal", "zotero.sqlite-wal"):   # with its journal, so that a half-written change is rolled back in the copy
            if os.path.exists(os.path.join(d, n)):
                shutil.copy2(os.path.join(d, n), os.path.join(tmp, n))
        z = sqlite3.connect(os.path.join(tmp, "zotero.sqlite"), timeout=10)
        z.row_factory = sqlite3.Row
        try:
            have = {r[0] for r in z.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            missing = [t for t in NEEDED if t not in have]
            if missing:
                raise HttpError(400, "This Zotero database has a layout that Research Workspace does not know (missing: %s). Nothing was changed." % ", ".join(missing))
            lib = z.execute("SELECT libraryID FROM libraries WHERE type='user'").fetchone() if "libraries" in have else None
            lib = lib[0] if lib else 1
            items = {}
            for r in z.execute("""SELECT i.itemID, i.key, i.version, t.typeName FROM items i JOIN itemTypes t ON t.itemTypeID=i.itemTypeID
                    WHERE t.typeName NOT IN ('attachment','note','annotation') AND i.libraryID=?
                    AND i.itemID NOT IN (SELECT itemID FROM deletedItems)""", (lib,)):
                items[r["itemID"]] = {"key": r["key"], "version": r["version"], "type": r["typeName"], "fields": {}, "creators": [],
                                      "files": [], "tags": [], "collections": []}
            for r in z.execute("SELECT d.itemID, f.fieldName, v.value FROM itemData d JOIN fields f ON f.fieldID=d.fieldID JOIN itemDataValues v ON v.valueID=d.valueID"):
                if r["itemID"] in items and r["value"] is not None:
                    items[r["itemID"]]["fields"][r["fieldName"]] = str(r["value"])
            for r in z.execute("""SELECT ic.itemID, c.firstName, c.lastName, ct.creatorType FROM itemCreators ic JOIN creators c ON c.creatorID=ic.creatorID
                    JOIN creatorTypes ct ON ct.creatorTypeID=ic.creatorTypeID ORDER BY ic.itemID, ic.orderIndex"""):
                if r["itemID"] in items:
                    name = ", ".join(x for x in ((r["lastName"] or "").strip(), (r["firstName"] or "").strip()) if x)
                    items[r["itemID"]]["creators"].append((r["creatorType"], name))
            for r in z.execute("""SELECT a.parentItemID, a.linkMode, a.contentType, a.path, i.key FROM itemAttachments a JOIN items i ON i.itemID=a.itemID
                    WHERE a.parentItemID IS NOT NULL AND a.itemID NOT IN (SELECT itemID FROM deletedItems)"""):
                p = r["path"] or ""
                if r["parentItemID"] not in items or not p:
                    continue
                if p.startswith("storage:"):
                    full = os.path.join(d, "storage", r["key"], p[len("storage:"):])
                elif os.path.isabs(p):
                    full = p                      # a linked file
                else:
                    continue                      # relative to Zotero's "linked attachment base directory", which is not in the database
                items[r["parentItemID"]]["files"].append((0 if (r["contentType"] or "") == "application/pdf" else 1, full))
            for r in z.execute("SELECT it.itemID, t.name FROM itemTags it JOIN tags t ON t.tagID=it.tagID"):
                if r["itemID"] in items:
                    items[r["itemID"]]["tags"].append(r["name"])
            for r in z.execute("SELECT ci.itemID, c.collectionName FROM collectionItems ci JOIN collections c ON c.collectionID=ci.collectionID"):
                if r["itemID"] in items:
                    items[r["itemID"]]["collections"].append(r["collectionName"])
        finally:
            z.close()
    except sqlite3.Error as e:
        raise HttpError(400, f"Zotero's database could not be read just now ({e}). It is tried again at the next change.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)    # the copy holds the whole library: it is not kept
    return list(items.values())


def to_record(it):
    """A Zotero item as Research Workspace fields. Only what Zotero holds; nothing is guessed."""
    f = it["fields"]
    rec = {dst: f[src].strip() for src, dst in FIELDS.items() if (f.get(src) or "").strip()}
    y = re.search(r"\b(1[5-9]\d\d|20\d\d)\b", f.get("date") or "")
    if y:
        rec["year"] = y.group(1)
    j = next((f[k].strip() for k in JOURNAL if (f.get(k) or "").strip()), "")
    if j:
        rec["journal"] = j
    who = [n for t, n in it["creators"] if t == "author"] or [n for t, n in it["creators"] if t in ("editor", "contributor", "presenter", "interviewee")]
    if who:
        rec["authors"] = "; ".join(who)
    return rec


def _find_document(files, folders):
    for _, full in sorted(files):
        full = os.path.normpath(full)
        for fo in folders:
            root = os.path.normpath(fo["path"])
            if full.startswith(root + os.sep):
                d = db.one("SELECT id FROM documents WHERE folder_id=? AND rel_path=?", (fo["id"], os.path.relpath(full, root)))
                if d:
                    return d["id"], full
    return None, (sorted(files)[0][1] if files else "")


def sync():
    """Reads Zotero and brings the library records here up to date. Returns counts."""
    c = conf()
    d = zdir(c)
    with _lock:
        sig = _sig(d)
        items = read_library(d)
        folders = db.q("SELECT id, path FROM folders")
        res = {"items": len(items), "with_file": 0, "references": 0, "created": 0, "updated": 0, "unchanged": 0, "gone": 0, "kept_manual": 0}
        seen = set()
        for it in items:
            seen.add(it["key"])
            rec = to_record(it)
            doc_id, path = _find_document(it["files"], folders)
            link = db.one("SELECT * FROM zotero_links WHERE item_key=?", (it["key"],))
            old_doc = link["doc_id"] if link and link["doc_id"] and db.val("SELECT 1 FROM documents WHERE id=?", (link["doc_id"],)) else None
            made = bool(link["made_reference"]) if link else False
            if doc_id is None:
                doc_id = old_doc
            elif old_doc and old_doc != doc_id and made:
                # the file has appeared in a connected folder: the file-less reference made earlier hands over to it
                for table, col in (("project_documents", "project_id"), ("collection_documents", "collection_id"), ("document_tags", "tag_id")):
                    db.run(f"INSERT OR IGNORE INTO {table} (doc_id, {col}) SELECT ?, {col} FROM {table} WHERE doc_id=?", (doc_id, old_doc))
                if not db.val("SELECT 1 FROM annotations WHERE doc_id=?", (old_doc,)) and not db.val("SELECT 1 FROM notes WHERE doc_id=?", (old_doc,)):
                    db.run("DELETE FROM documents WHERE id=? AND status='nofile'", (old_doc,))
                made = False
            body_sig = hashlib.sha1(json.dumps([rec, sorted(it["tags"]), sorted(it["collections"]), it["type"]], sort_keys=True).encode()).hexdigest()
            if link and link["sig"] == body_sig and doc_id and link["doc_id"] == doc_id and not link["gone"]:
                res["unchanged"] += 1
            else:
                if doc_id is None:
                    t = db.now()
                    doc_id = db.insert("documents", {"rel_path": "", "filename": "", "ext": "", "status": "nofile", "index_state": "reference",
                                                     "title": "Untitled reference", "doc_type": "unclassified", "added_at": t, "updated_at": t})
                    made = True
                    res["created"] += 1
                else:
                    res["updated"] += 1
                cur = db.one("SELECT meta_source, doc_type FROM documents WHERE id=?", (doc_id,))
                src = json.loads(cur["meta_source"] or "{}")
                body = {}
                for k in BIB_FIELDS:
                    if k in rec:
                        if src.get(k) == "manual":
                            res["kept_manual"] += 1    # your own entry wins over Zotero
                        else:
                            body[k] = rec[k]
                if cur["doc_type"] == "unclassified" and TYPES.get(it["type"]) in DOC_TYPES:
                    body["doc_type"] = TYPES[it["type"]]
                _apply_doc_patch(doc_id, body, "zotero")
                for name in it["tags"]:
                    name = name.strip().lstrip("#")
                    if name:
                        db.run("INSERT OR IGNORE INTO tags(name) VALUES(?)", (name,))
                        db.run("INSERT OR IGNORE INTO document_tags(doc_id, tag_id) SELECT ?, id FROM tags WHERE name=?", (doc_id, name))
                for name in it["collections"]:
                    if name.strip():
                        db.run("INSERT OR IGNORE INTO collections(name) VALUES(?)", (name.strip(),))
                        db.run("INSERT OR IGNORE INTO collection_documents(doc_id, collection_id) SELECT ?, id FROM collections WHERE name=?", (doc_id, name.strip()))
                db.run("""INSERT INTO zotero_links (item_key, doc_id, attachment_path, version, sig, title, made_reference, gone, synced_at)
                    VALUES (?,?,?,?,?,?,?,0,?) ON CONFLICT(item_key) DO UPDATE SET doc_id=excluded.doc_id, attachment_path=excluded.attachment_path,
                    version=excluded.version, sig=excluded.sig, title=excluded.title, made_reference=excluded.made_reference, gone=0, synced_at=excluded.synced_at""",
                       (it["key"], doc_id, path, it["version"], body_sig, rec.get("title") or "", 1 if made else 0, db.now()))
            has_file = db.val("SELECT status FROM documents WHERE id=?", (doc_id,)) != "nofile"
            res["with_file" if has_file else "references"] += 1
        for l in db.q("SELECT item_key FROM zotero_links WHERE gone=0"):
            if l["item_key"] not in seen:
                db.run("UPDATE zotero_links SET gone=1 WHERE item_key=?", (l["item_key"],))
        res["gone"] = db.val("SELECT COUNT(*) FROM zotero_links WHERE gone=1")
        res["at"] = db.now()
        db.set_setting("zotero_state", res)
        _seen["sig"] = sig
        return res


def _watch():
    while not _stop.wait(float(os.environ.get("DR_ZOTERO_INTERVAL", 10))):
        try:
            c = conf()
            if not c["enabled"]:
                continue
            sig = _sig(zdir(c))
            newest = max((s[2] for s in sig[0]), default=0)
            if sig[0] and sig != _seen["sig"] and time.time() - newest > 1.5:      # wait until Zotero has finished writing
                sync()
        except HttpError as e:
            db.set_setting("zotero_state", {**(db.get_setting("zotero_state", {}) or {}), "error": e.message, "error_at": db.now()})
        except Exception as e:
            db.set_setting("zotero_state", {**(db.get_setting("zotero_state", {}) or {}), "error": str(e), "error_at": db.now()})


def start():
    _stop.clear()
    threading.Thread(target=_watch, daemon=True, name="zotero").start()


def stop():
    _stop.set()


def status():
    c = conf()
    d = zdir(c)
    storage = os.path.join(d, "storage")
    folders = [os.path.normpath(f["path"]) for f in db.q("SELECT path FROM folders")]
    return {"enabled": bool(c["enabled"]), "dir": c["dir"], "resolved_dir": d, "found": os.path.isfile(os.path.join(d, "zotero.sqlite")),
            "storage_path": storage, "storage_exists": os.path.isdir(storage),
            "storage_connected": any(os.path.normpath(storage) == f or os.path.normpath(storage).startswith(f + os.sep) for f in folders),
            "state": db.get_setting("zotero_state", {}) or {},
            "links": db.one("""SELECT COUNT(*) AS total, COALESCE(SUM(gone),0) AS gone, COALESCE(SUM(made_reference),0) AS references_made FROM zotero_links""")}


@route("GET", "/api/zotero/status")
def zotero_status(req):
    return status()


@route("PATCH", "/api/zotero/settings")
def zotero_settings(req):
    c = conf()
    if "dir" in req.body:
        c["dir"] = str(req.body["dir"] or "").strip() or DEFAULTS["dir"]
    if "enabled" in req.body:
        c["enabled"] = bool(req.body["enabled"])
    if c["enabled"] and not os.path.isfile(os.path.join(zdir(c), "zotero.sqlite")):
        raise HttpError(400, f"No Zotero database was found in {zdir(c)} (zotero.sqlite). Type Zotero's data folder; Zotero shows it under Settings, Advanced, Files and Folders.")
    db.set_setting("zotero", c)
    if c["enabled"]:
        sync()
    return status()


@route("POST", "/api/zotero/sync")
def zotero_sync(req):
    if not conf()["enabled"]:
        raise HttpError(400, "The Zotero connection is switched off. Switch it on in Settings, Zotero.")
    sync()
    return status()


@route("GET", "/api/zotero/items")
def zotero_items(req):
    w = "l.gone=1" if req.query.get("state") == "gone" else "l.made_reference=1 AND l.gone=0" if req.query.get("state") == "references" else "1=1"
    return db.q(f"""SELECT l.item_key, l.title, l.doc_id, l.gone, l.made_reference, l.attachment_path, l.synced_at, d.status AS doc_status
        FROM zotero_links l LEFT JOIN documents d ON d.id=l.doc_id WHERE {w} ORDER BY l.title COLLATE NOCASE LIMIT 500""")


@route("POST", "/api/zotero/forget")
def zotero_forget(req):
    """Switches the connection off and forgets which record came from which Zotero item. Records, tags and collections stay."""
    db.set_setting("zotero", {**conf(), "enabled": False})
    db.run("DELETE FROM zotero_links")
    db.set_setting("zotero_state", {})
    _seen["sig"] = None
    return status()
