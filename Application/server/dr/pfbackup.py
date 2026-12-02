"""Portfolio Studio backup and restore (portable).

A backup is a zip in Data/Portfolio Studio/backups/ (never in the application's Backups folder) with:
  portfolio.db      the Portfolio Studio tables only (pf_*), copied with SQLite's backup function, so it is consistent
  files/...         managed copies, approved copies, Atlas masters, covers, additional pages, images (not the cache;
                    exports only when asked)
  manifest.json     tables with row counts, files with SHA-256, the linked originals that are NOT inside the backup
Restore replaces only the Portfolio Studio tables and adds the stored files; a safety backup of the current state is
written first. Other research data is not touched.
"""
import datetime
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import zipfile

from . import db, paths
from .portfolio import store
from .web import HttpError, Response, route

SKIP = {"cache", "backups"}


def _tables(c):
    return [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'pf\\_%' ESCAPE '\\' ORDER BY name")]


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def create(label="manual", include_exports=False):
    root = store()
    out_dir = store("backups")
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = os.path.join(out_dir, f"portfolio-studio-{label}-{stamp}.zip")
    tmp = tempfile.mkdtemp(prefix="pf-backup-")
    try:
        full = os.path.join(tmp, "full.db")
        src = sqlite3.connect(paths.db_path())
        dst = sqlite3.connect(full)
        src.backup(dst)
        src.close()
        part = os.path.join(tmp, "portfolio.db")
        p = sqlite3.connect(part)
        tables = {}
        for t in _tables(dst):
            sql = dst.execute("SELECT sql FROM sqlite_master WHERE name=?", (t,)).fetchone()[0]
            p.execute(sql)
            rows = dst.execute(f"SELECT * FROM {t}").fetchall()
            if rows:
                p.executemany(f"INSERT INTO {t} VALUES ({','.join('?' * len(rows[0]))})", rows)
            tables[t] = len(rows)
        p.commit()
        p.close()
        floor = dst.execute("SELECT value FROM settings WHERE key='pf_id_floor'").fetchone()
        pf_settings = dst.execute("SELECT value FROM settings WHERE key='pf'").fetchone()
        linked = [{"path": r[0], "sha256": r[1]} for r in dst.execute("SELECT path, sha256 FROM pf_files WHERE mode='linked' AND deleted_at IS NULL")]
        dst.close()
        files = []
        with zipfile.ZipFile(out + ".tmp", "w", zipfile.ZIP_DEFLATED) as z:
            z.write(part, "portfolio.db")
            for d, dirs, fs in os.walk(root):
                rel_dir = os.path.relpath(d, root)
                top = rel_dir.split(os.sep)[0]
                if top in SKIP or (top == "exports" and not include_exports):
                    dirs[:] = []
                    continue
                for f in fs:
                    pth = os.path.join(d, f)
                    rel = os.path.relpath(pth, root)
                    z.write(pth, "files/" + rel)
                    files.append({"path": rel, "sha256": _sha(pth), "size": os.path.getsize(pth)})
            manifest = {"created_at": db.now(), "label": label, "tables": tables, "files": files,
                        "linked_originals_not_included": linked, "settings": {"pf_id_floor": floor[0] if floor else None,
                                                                              "pf": pf_settings[0] if pf_settings else None},
                        "schema": db.schema_version(), "include_exports": include_exports}
            z.writestr("manifest.json", json.dumps(manifest, indent=1))
        os.replace(out + ".tmp", out)
        return {"path": out, "size": os.path.getsize(out), "tables": tables, "files": len(files), "linked_not_included": len(linked)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def restore(path):
    if not os.path.isfile(path):
        raise HttpError(400, "No backup at this path")
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        if "manifest.json" not in names or "portfolio.db" not in names:
            raise HttpError(400, "This is not a Portfolio Studio backup")
        if z.testzip() is not None:
            raise HttpError(400, "The backup is damaged; nothing was changed")
        man = json.loads(z.read("manifest.json"))
        if man.get("schema", 0) > db.schema_version():
            raise HttpError(400, "The backup comes from a newer version of the application; nothing was changed")
        safety = create("pre-restore")
        tmp = tempfile.mkdtemp(prefix="pf-restore-")
        try:
            z.extract("portfolio.db", tmp)
            b = sqlite3.connect(os.path.join(tmp, "portfolio.db"))
            # restore in dependency order: delete children first, insert parents first
            order = ["pf_projects", "pf_files", "pf_versions", "pf_version_events", "pf_sync_log", "pf_portfolios", "pf_items",
                     "pf_revisions", "pf_covers", "pf_extra_pages", "pf_atlas_templates", "pf_exports"]
            present = set(_tables(b))
            order = [t for t in order if t in present] + sorted(present - set(order))
            with db.write_lock:
                c = db.conn()
                c.execute("BEGIN IMMEDIATE")
                try:
                    for t in reversed(order):
                        c.execute(f"DELETE FROM {t}")
                    for t in order:
                        cols = [r[1] for r in b.execute(f"PRAGMA table_info({t})")]
                        rows = b.execute(f"SELECT {','.join(cols)} FROM {t}").fetchall()
                        if rows:
                            c.executemany(f"INSERT INTO {t} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", rows)
                    for key in ("pf_id_floor", "pf"):
                        v = (man.get("settings") or {}).get(key)
                        if v is not None:
                            c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, v))
                    c.execute("COMMIT")
                except BaseException:
                    c.execute("ROLLBACK")
                    raise
            b.close()
            root = store()
            restored = 0
            for f in man["files"]:
                dst = os.path.join(root, f["path"])
                if os.path.exists(dst) and _sha(dst) == f["sha256"]:
                    continue
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with z.open("files/" + f["path"]) as src, open(dst + ".tmp", "wb") as out:
                    shutil.copyfileobj(src, out)
                if _sha(dst + ".tmp") != f["sha256"]:
                    os.remove(dst + ".tmp")
                    raise HttpError(500, f"{f['path']} in the backup is damaged")
                os.replace(dst + ".tmp", dst)
                restored += 1
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    missing = [l["path"] for l in man.get("linked_originals_not_included", []) if not os.path.isfile(l["path"])]
    return {"restored_tables": man["tables"], "restored_files": restored, "safety_backup": safety["path"],
            "linked_originals_missing": missing}


@route("GET", "/api/pf/backups")
def backups(req):
    folder = store("backups")
    out = []
    for f in sorted(os.listdir(folder), reverse=True):
        if f.endswith(".zip"):
            p = os.path.join(folder, f)
            out.append({"name": f, "path": p, "size": os.path.getsize(p)})
    return out


@route("POST", "/api/pf/backups")
def backup_create(req):
    return create("manual", bool(req.body.get("include_exports")))


@route("POST", "/api/pf/backups/restore")
def backup_restore(req):
    return restore(req.body.get("path") or "")
