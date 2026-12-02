"""Portfolio Studio: clean project PDFs are kept in the project's own folder.

Each clean PDF made from Illustrator (`<ID>_<Name>_V<nn>_Clean.pdf`, made by dr/pfclean.py in
Data/Portfolio Studio/generated/<ID>/) is moved into the folder that holds the Illustrator file it was made from
(else the project's linked source folder), and its file record is linked to that copy. So the version, its
portfolios and the Finder all point at the PDF in the user's own folder.

Rules
- Nothing in the user's folders is ever overwritten: a name that is taken gets the next free number (_V02, _V03…);
  the copy is written under a temporary name and given its final name only if that name is still free.
- Moved, not kept twice ("so that it doesn't take space"): the copy is checked byte for byte (SHA-256), the
  record is linked to it, and only then is the file in `generated/` deleted. Illustrator files are never opened or changed.
- Only PDFs made by the clean step (records with a version number); older "generated from Illustrator" PDFs can be
  written again in place by "Generate again" and stay where they are.
- Runs after every change (a short watcher, `DR_PLACE_INTERVAL` seconds, 0 = off) and on demand. Log: setting `pf_placed`.
"""
import os
import re
import threading
import time

from . import db
from .indexer import sha256
from .web import HttpError, route


def _settings():
    return {"enabled": True, **(db.get_setting("pf_place", {}) or {})}


def _target_folder(rec):
    """The project's folder in the Portfolio Library. Without a reachable library the PDF waits in
    generated/: it is never put into the user's own project folder again."""
    from . import pflibrary
    if pflibrary.root():
        if not pflibrary.available()["exists"] or not rec.get("atlas_id"):
            return None
        try:
            return pflibrary.project_dir(rec["atlas_id"])
        except HttpError:
            return None
    return _old_target_folder(rec)


def _old_target_folder(rec):
    """(Before the library) the folder of the Illustrator file the PDF was made from, else the project's source folder."""
    for part in rec.get("parts") or []:
        d = os.path.dirname(part.get("path") or "")
        if d and os.path.isdir(d):
            return d
    st = db.get_setting("pf_folders", {}) or {}
    pf = (st.get("projects") or {}).get(rec.get("atlas_id") or "") or {}
    d = pf.get("folder")
    return d if d and os.path.isdir(d) else None


def _free_name(folder, name, digest):
    """(path, already_there): the same content under this name is reused; else the next free version number."""
    p = os.path.join(folder, name)
    if not os.path.exists(p):
        return p, False
    if os.path.isfile(p) and sha256(p) == digest:
        return p, True
    stem, ext = os.path.splitext(name)
    m = re.search(r"_V(\d+)(?=(_Clean)?$)", stem)
    for n in range(int(m.group(1)) + 1 if m else 2, 1000):
        cand = (stem[:m.start()] + f"_V{n:02d}" + stem[m.end():] if m else f"{stem}_V{n:02d}") + ext
        p = os.path.join(folder, cand)
        if not os.path.exists(p):
            return p, False
        if os.path.isfile(p) and sha256(p) == digest:
            return p, True
    raise HttpError(409, f"No free name for {name} in {folder}")


def _copy_new(src, dst):
    """Copies src to dst without ever replacing a file at dst (the final name is taken with a hard link)."""
    tmp = os.path.join(os.path.dirname(dst), "." + os.path.basename(dst) + ".part")
    with open(src, "rb") as a, open(tmp, "xb") as b:
        while True:
            chunk = a.read(1 << 20)
            if not chunk:
                break
            b.write(chunk)
    try:
        os.link(tmp, dst)          # fails if dst exists: nothing is overwritten
    except OSError:
        # some cloud folders do not allow hard links: rename only after checking the name is still free
        if os.path.exists(dst):
            os.remove(tmp)
            raise
        os.rename(tmp, dst)
        return
    os.remove(tmp)


_lock = threading.Lock()


def place_all():
    """Moves every clean PDF not yet in its project's folder. Returns {placed: [...], skipped: [...]}."""
    from .portfolio import store
    gen_root = os.path.realpath(store("generated"))
    out = {"placed": [], "skipped": []}
    with _lock:
        log = db.get_setting("pf_placed", {}) or {}
        for fid, rec in (db.get_setting("pf_generated", {}) or {}).items():
            if not rec.get("version_no"):
                continue
            f = db.one("SELECT * FROM pf_files WHERE id=? AND deleted_at IS NULL", (int(fid),))
            if not f or f["mode"] != "linked":
                continue
            if not os.path.realpath(f["path"]).startswith(gen_root + os.sep):
                continue                    # already in the user's folder
            if not os.path.isfile(f["path"]):
                out["skipped"].append({"file_id": int(fid), "reason": "the PDF in generated/ is missing"})
                continue
            folder = _target_folder(rec)
            if not folder:
                out["skipped"].append({"file_id": int(fid), "file": os.path.basename(f["path"]), "reason": "no project folder found"})
                continue
            digest = sha256(f["path"])
            try:
                dst, there = _free_name(folder, os.path.basename(f["path"]), digest)
                if not there:
                    _copy_new(f["path"], dst)
                if sha256(dst) != digest:
                    raise OSError("the copy differs from the PDF")
            except (OSError, HttpError) as e:
                out["skipped"].append({"file_id": int(fid), "file": os.path.basename(f["path"]), "reason": str(e)})
                continue
            st = os.stat(dst)
            db.update("pf_files", int(fid), {"path": dst, "size": st.st_size, "mtime": st.st_mtime})
            try:
                os.remove(f["path"])        # moved: the PDF now lives only in the project folder
            except OSError:
                pass
            entry = {"from": f["path"], "to": dst, "sha256": digest, "at": db.now(), "reused": there, "moved": True}
            log[str(fid)] = entry
            out["placed"].append({"file_id": int(fid), **entry})
        if out["placed"]:
            db.set_setting("pf_placed", log)
    return out


def watcher(interval):
    def run():
        while True:
            time.sleep(interval)
            try:
                if _settings()["enabled"]:
                    place_all()
            except Exception:       # never stop the watcher; the next round tries again
                pass
    if interval > 0:
        threading.Thread(target=run, name="pf-place", daemon=True).start()


@route("GET", "/api/pf/place")
def place_status(req):
    return {"settings": _settings(), "placed": db.get_setting("pf_placed", {}) or {}}


@route("POST", "/api/pf/place/run")
def place_run(req):
    return place_all()


@route("PATCH", "/api/pf/place")
def place_settings(req):
    st = _settings()
    if "enabled" in req.body:
        st["enabled"] = bool(req.body["enabled"])
    db.set_setting("pf_place", st)
    return {"settings": st}
