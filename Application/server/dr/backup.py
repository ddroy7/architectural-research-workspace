"""Backups of the application database (not of the original documents, which stay where they are)."""
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import zipfile

from . import APP_VERSION, db, indexer, paths
from .web import HttpError

PREFIX = "research-workspace-"


def copy_db(dest):
    """Consistent copy of the live database using SQLite's online backup."""
    src = sqlite3.connect(db.live_path() or paths.db_path(), timeout=60)   # the database this server really writes to
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


REQUIRED_TABLES = ("settings", "documents", "annotations", "notes", "projects")


def _check_db(dbfile):
    """(integrity result, schema version, missing tables) of a database file. Opens it read-only."""
    chk = sqlite3.connect("file:" + dbfile + "?mode=ro", uri=True)
    try:
        ok = chk.execute("PRAGMA quick_check").fetchone()[0]
        ver = chk.execute("PRAGMA user_version").fetchone()[0]
        have = {r[0] for r in chk.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        chk.close()
    return ok, ver, [t for t in REQUIRED_TABLES if t not in have]


def _note_status(ok, message=""):
    """Remembers the outcome of the last backup attempt, so that System health can show a failure."""
    try:
        st = db.get_setting("backup_status", {}) or {}
        st.update(last_ok=db.now(), last_error="", last_error_at="") if ok else st.update(last_error=message[:300], last_error_at=db.now())
        db.set_setting("backup_status", st)
    except Exception:
        pass


def status():
    return db.get_setting("backup_status", {}) or {}


def create(kind="manual"):
    """Writes a backup and proves it before giving it its name: the copy must pass SQLite's integrity check, and
    the finished zip file must read back without error. A file that fails is removed, never left to look like a
    good backup. An unfinished file carries the ending .partial."""
    folder = paths.sub("Backups")
    name = f"{PREFIX}{kind}-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    n = 1
    while os.path.exists(os.path.join(folder, name)):     # two backups within the same second must not overwrite each other
        n += 1
        name = f"{PREFIX}{kind}-{time.strftime('%Y%m%d-%H%M%S')}-{n}.zip"
    tmp = tempfile.mkdtemp()
    part = os.path.join(folder, name + ".partial")
    try:
        dbfile = os.path.join(tmp, "research.db")
        copy_db(dbfile)
        ok, _, missing = _check_db(dbfile)
        if ok != "ok" or missing:
            raise HttpError(500, "The backup copy did not pass the integrity check (%s). No backup was written. "
                                 "See Settings, System." % (ok if ok != "ok" else "tables missing"))
        manifest = {
            "app": "Research Workspace", "app_version": APP_VERSION, "schema_version": db.schema_version(),
            "created_at": db.now(), "kind": kind,
            "counts": {t: db.val(f"SELECT COUNT(*) FROM {t}") for t in ["documents", "annotations", "notes", "projects"]},
            "connected_folders": [f["path"] for f in db.q("SELECT path FROM folders")],
            "note": "Contains the application database only. Original research documents are not included; "
                    "they stay in their own folders. After restoring on another computer, reconnect each folder "
                    "in Settings > Research folders.",
        }
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(dbfile, "research.db")
            z.writestr("manifest.json", json.dumps(manifest, indent=2))
        with zipfile.ZipFile(part) as z:                  # read the whole file back before trusting it
            bad = z.testzip()
            if bad or z.getinfo("research.db").file_size != os.path.getsize(dbfile):
                raise HttpError(500, "The backup file could not be read back after writing. No backup was written.")
        with open(part, "rb") as f:
            os.fsync(f.fileno())
        os.replace(part, os.path.join(folder, name))
    except BaseException as e:
        try:
            os.remove(part)
        except OSError:
            pass
        _note_status(False, getattr(e, "message", None) or str(e) or e.__class__.__name__)
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    _note_status(True)
    if kind == "auto":
        keep = max(1, int(db.get_setting("backup_keep", 14) or 14))
        autos = sorted(f for f in os.listdir(folder) if f.startswith(PREFIX + "auto-") and f.endswith(".zip"))
        for old in autos[:-keep]:
            os.remove(os.path.join(folder, old))
    return {"name": name, "path": os.path.join(folder, name), "bytes": os.path.getsize(os.path.join(folder, name)),
            "verified": True}


def listing():
    folder = paths.sub("Backups")
    out = []
    for f in os.listdir(folder):
        if f.endswith(".zip"):
            p = os.path.join(folder, f)
            st = os.stat(p)
            out.append({"name": f, "path": p, "bytes": st.st_size, "_t": st.st_mtime_ns,
                        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(st.st_mtime))})
    out.sort(key=lambda b: (b.pop("_t"), b["name"]), reverse=True)          # newest first, whatever kind it is
    return out


def latest():
    l = listing()
    return max((b["created_at"] for b in l), default=None)


def restore(name=None, path=None):
    src = os.path.join(paths.sub("Backups"), os.path.basename(name)) if name else os.path.expanduser(path or "")
    if not os.path.isfile(src):
        raise HttpError(404, "Backup file not found")
    tmp = tempfile.mkdtemp()
    try:
        try:
            with zipfile.ZipFile(src) as z:
                z.extract("research.db", tmp)
        except (zipfile.BadZipFile, KeyError):
            raise HttpError(400, "This is not a Research Workspace backup (research.db not found inside)")
        dbfile = os.path.join(tmp, "research.db")
        try:
            ok, ver, missing = _check_db(dbfile)
        except sqlite3.Error:
            raise HttpError(400, "The file inside this backup is not a readable database. Nothing was restored.")
        if ok != "ok":
            raise HttpError(400, "The backup database is damaged and was not restored")
        if ver < 1 or missing:
            raise HttpError(400, "This file does not hold a Research Workspace database (tables are missing). Nothing was restored.")
        if ver > len(db.MIGRATIONS):
            raise HttpError(400, "This backup comes from a newer version of Research Workspace. Update the application first.")
        safety = create("pre-restore")                    # the present state, proven readable, before anything is replaced
        with indexer.pause, db.write_lock:
            s = sqlite3.connect(dbfile)
            try:
                s.backup(db.conn())
            finally:
                s.close()
            db.migrate()
            after = db.val("PRAGMA quick_check")
        if after != "ok":
            raise HttpError(500, "The restored database did not pass the integrity check. Your state before the restore "
                                 "is in the backup " + safety["name"] + ".")
        indexer.enqueue_all(quiet=True)
        return {"ok": True, "restored": os.path.basename(src), "safety_backup": safety["name"],
                "counts": {t: db.val(f"SELECT COUNT(*) FROM {t}") for t in ("documents", "annotations", "notes", "projects")}}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _scheduler(stop):
    while not stop.wait(300):
        try:
            hours = float(db.get_setting("backup_interval_hours", 24) or 0)
            if not hours:
                continue
            last = max((os.path.getmtime(b["path"]) for b in listing()), default=0)
            if time.time() - last >= hours * 3600 and db.val("SELECT COUNT(*) FROM documents") + \
                    db.val("SELECT COUNT(*) FROM notes") > 0:
                create("auto")
        except Exception as e:                            # create() has recorded the failure for System health
            try:
                with open(os.path.join(paths.sub("Logs"), "server.log"), "a") as f:
                    f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + f"Automatic backup failed: {e}\n")
            except OSError:
                pass


def start_scheduler():
    stop = threading.Event()
    threading.Thread(target=_scheduler, args=(stop,), daemon=True, name="backups").start()
    return stop
