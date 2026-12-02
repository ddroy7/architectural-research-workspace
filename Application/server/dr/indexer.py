"""Folder scanning and document indexing. Runs on one background thread.

Rules: original files are only ever opened for reading. A file that disappears is
marked 'missing' and keeps all of its notes, annotations and metadata.
"""
import fnmatch
import hashlib
import json
import os
import queue
import threading
import time

from . import db, extract, integrity

state = {"running": False, "phase": "idle", "folder": None, "total": 0, "done": 0, "current": "",
         "last_finished": None, "last_summary": None}
_q = queue.Queue()
_queued = set()
_stop = threading.Event()
pause = threading.Lock()   # held during restore so no indexing runs
data_dir = None            # never index the application's own storage


def doc_path(doc, folder=None):
    if doc.get("folder_id") is None:
        return None
    folder = folder or db.one("SELECT * FROM folders WHERE id=?", (doc["folder_id"],))
    return os.path.join(folder["path"], doc["rel_path"]) if folder else None


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _excluded(rel, patterns):
    rel = rel.replace(os.sep, "/")
    for p in patterns:
        p = p.strip().strip("/")
        if not p:
            continue
        if rel == p or rel.startswith(p + "/") or fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(os.path.basename(rel), p):
            return True
    return False


def _walk(root, patterns):
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = os.path.relpath(dirpath, root)
        rel_dir = "" if rel_dir == "." else rel_dir
        keep = []
        for d in dirnames:
            full = os.path.join(dirpath, d)
            rel = os.path.join(rel_dir, d)
            if d.startswith(".") or d.endswith((".app", ".photoslibrary")) or d in ("node_modules", "__pycache__"):
                continue
            if data_dir and os.path.abspath(full) == os.path.abspath(data_dir):
                continue
            if _excluded(rel, patterns):
                continue
            keep.append(d)
        dirnames[:] = sorted(keep)
        for fn in sorted(filenames):
            if fn.startswith((".", "~$")) or fn in ("Icon\r", "Thumbs.db", "desktop.ini"):
                continue
            rel = os.path.join(rel_dir, fn)
            if _excluded(rel, patterns):
                continue
            yield rel, os.path.join(dirpath, fn)


def _ext(fn):
    return os.path.splitext(fn)[1].lower().lstrip(".")


def _guess_type(ext):
    return "image" if ext in extract.IMAGE_EXT else "unclassified"


def scan_folder(folder_id, quiet=False):
    folder = db.one("SELECT * FROM folders WHERE id=?", (folder_id,))
    if not folder:
        return
    root = folder["path"]
    if not os.path.isdir(root):
        if folder["available"]:
            db.update("folders", folder_id, {"available": 0})
            db.log("warn", "Folder is unavailable (drive disconnected or folder moved). Existing records are kept.",
                   folder_id, root)
        return
    if not folder["available"]:
        db.update("folders", folder_id, {"available": 1})
        db.log("info", "Folder is available again.", folder_id, root)
    patterns = json.loads(folder["excludes"] or "[]")
    state.update(phase="discovering", folder=folder["label"], total=0, done=0, current="")

    existing = {r["rel_path"]: r for r in db.q(
        "SELECT id, rel_path, size, mtime, status, sha256, excluded FROM documents WHERE folder_id=?", (folder_id,))}
    seen, new_files, n_modified = set(), [], 0
    for rel, full in _walk(root, patterns):
        if _stop.is_set():
            return
        try:
            st = os.stat(full)
        except OSError as e:
            db.log("error", f"Cannot read file: {e}", folder_id, full)
            continue
        seen.add(rel)
        row = existing.get(rel)
        if row is None:
            new_files.append((rel, full, st))
            continue
        ch = {}
        if row["status"] != "present":
            ch["status"] = "present"
            db.log("info", "File is available again.", folder_id, full)
        if row["size"] != st.st_size or abs((row["mtime"] or 0) - st.st_mtime) > 1:
            ch.update(size=st.st_size, mtime=st.st_mtime, index_state="pending", updated_at=db.now())
            n_modified += 1
        if ch:
            db.update("documents", row["id"], ch)

    gone = [r for rel, r in existing.items() if rel not in seen and r["status"] == "present"]
    # Candidates for "this new file is really an old record that moved": anything missing anywhere.
    missing = gone + db.q("SELECT id, rel_path, size, sha256, folder_id FROM documents "
                          "WHERE status='missing' AND sha256 IS NOT NULL")
    by_size = {}
    for m in missing:
        if m.get("sha256"):
            by_size.setdefault(m["size"], []).append(m)
    n_new = n_moved = 0
    moved_ids = set()
    for rel, full, st in new_files:
        if _stop.is_set():
            return
        fn = os.path.basename(rel)
        ext = _ext(fn)
        match = None
        cands = [m for m in by_size.get(st.st_size, []) if m["id"] not in moved_ids]
        if cands:
            try:
                h = sha256(full)
                match = next((m for m in cands if m["sha256"] == h), None)
            except OSError:
                match = None
        if match:
            moved_ids.add(match["id"])
            db.update("documents", match["id"], {"folder_id": folder_id, "rel_path": rel, "filename": fn,
                                                 "status": "present", "mtime": st.st_mtime, "updated_at": db.now()})
            db.log("info", f"Moved or renamed file re-linked (was: {match['rel_path']}). Notes and annotations kept.",
                   folder_id, full)
            n_moved += 1
            continue
        if ext in extract.INDEXABLE:
            st_idx = "pending"
        elif ext in extract.REFERENCE_EXT:
            st_idx = "reference"
        else:
            st_idx = "unsupported"
        t = db.now()
        db.insert("documents", {
            "folder_id": folder_id, "rel_path": rel, "filename": fn, "ext": ext, "size": st.st_size,
            "mtime": st.st_mtime, "index_state": st_idx, "doc_type": _guess_type(ext),
            "title": os.path.splitext(fn)[0], "meta_source": json.dumps({"title": "filename"}),
            "added_at": t, "updated_at": t})
        n_new += 1
    n_missing = 0
    for r in gone:
        if r["id"] in moved_ids:
            continue
        db.update("documents", r["id"], {"status": "missing"})
        db.log("warn", "File no longer found at its location. Record, notes and annotations are kept.",
               folder_id, os.path.join(root, r["rel_path"]))
        n_missing += 1

    # Phase B: hash + extract text for everything pending.
    pending = db.q("SELECT * FROM documents WHERE folder_id=? AND status='present' AND excluded=0 AND "
                   "(index_state='pending' OR (sha256 IS NULL AND index_state IN ('reference','unsupported'))) "
                   "ORDER BY size", (folder_id,))
    state.update(phase="indexing", total=len(pending), done=0)
    n_err = 0
    for d in pending:
        if _stop.is_set():
            return
        state["current"] = d["rel_path"]
        if not process_document(d, folder):
            n_err += 1
        state["done"] += 1
    db.update("folders", folder_id, {"last_scan_at": db.now()})
    summary = {"folder": folder["label"], "new": n_new, "modified": n_modified, "moved": n_moved,
               "missing": n_missing, "indexed": len(pending) - n_err, "errors": n_err, "at": db.now()}
    if not quiet or n_new or n_modified or n_moved or n_missing:
        state["last_summary"] = summary
        db.log("info", "Scan finished: {new} new, {modified} modified, {moved} moved, {missing} missing, "
                       "{errors} errors.".format(**summary), folder_id, root)


def process_document(d, folder=None):
    """Hash and index one document. Returns False when indexing failed (the record is kept)."""
    path = doc_path(d, folder)
    try:
        h = sha256(path)
        st = os.stat(path)
    except OSError as e:
        db.update("documents", d["id"], {"index_state": "error", "index_error": f"Cannot read file: {e}"})
        db.log("error", f"Cannot read file: {e}", d["folder_id"], path)
        return False
    ch = {"sha256": h, "size": st.st_size, "mtime": st.st_mtime}
    if d["index_state"] != "pending":
        db.update("documents", d["id"], ch)
        return True
    try:
        res = extract.extract(path, d["ext"])
    except Exception as e:
        msg = str(e) or e.__class__.__name__
        ch.update(index_state="error", index_error=msg[:500])
        db.update("documents", d["id"], ch)
        db.log("error", f"Text could not be extracted: {msg[:300]}", d["folder_id"], path)
        return False
    src = json.loads(d["meta_source"] or "{}")
    for field, value in list(res["meta"].items()) + list(res["detected"].items()):
        origin = "detected" if field in res["detected"] else "file"
        current = d.get(field)
        if not current or (field == "title" and src.get("title") == "filename"):
            ch[field] = value
            src[field] = origin
    ch.update(meta_source=json.dumps(src), page_count=len(res["pages"]), index_state="ok",
              index_error=res["warning"], updated_at=db.now())
    with db.tx():
        c = db.conn()
        c.execute("DELETE FROM pages WHERE doc_id=?", (d["id"],))
        c.executemany("INSERT INTO pages(doc_id,page_index,label,text) VALUES(?,?,?,?)",
                      [(d["id"], i, p["label"], p["text"]) for i, p in enumerate(res["pages"])])
        sets = ",".join(f"{k}=?" for k in ch)
        c.execute(f"UPDATE documents SET {sets} WHERE id=?", list(ch.values()) + [d["id"]])
    if res["warning"]:
        db.log("warn", res["warning"], d["folder_id"], path)
    if d.get("sha256") and d["sha256"] != h:
        # The content of an already indexed file changed (a new edition under the same name, or a re-saved file).
        # Saved quotations stay as they are; verified page numbers stay only where the wording is still on its page.
        try:
            integrity.file_changed({**d, **{k: ch[k] for k in ("title",) if k in ch}})
        except Exception as e:                        # never let a check stop the indexing
            db.log("error", f"Quotations could not be checked after the file changed: {e}", d["folder_id"], path)
    return True


def enqueue(folder_id, quiet=False):
    if folder_id not in _queued:
        _queued.add(folder_id)
        _q.put((folder_id, quiet))


def enqueue_all(quiet=False):
    for f in db.q("SELECT id FROM folders"):
        enqueue(f["id"], quiet)


def busy():
    return state["running"] or bool(_queued)


def _worker():
    while not _stop.is_set():
        try:
            folder_id, quiet = _q.get(timeout=0.5)
        except queue.Empty:
            continue
        state["running"] = True
        _queued.discard(folder_id)
        with pause:
            try:
                scan_folder(folder_id, quiet)
            except Exception as e:  # never let the worker die
                try:
                    db.log("error", f"Scan failed: {e}", folder_id)
                except Exception:
                    pass
            finally:
                state.update(running=bool(_queued), phase="idle", current="", last_finished=db.now())


def _watcher():
    last = time.time()
    while not _stop.wait(2):
        try:
            interval = int(db.get_setting("watch_interval", 60) or 0)
        except Exception:
            interval = 60
        if interval and time.time() - last >= interval and not busy():
            last = time.time()
            enqueue_all(quiet=True)


def start():
    _stop.clear()
    threading.Thread(target=_worker, daemon=True, name="indexer").start()
    threading.Thread(target=_watcher, daemon=True, name="watcher").start()


def stop():
    _stop.set()
