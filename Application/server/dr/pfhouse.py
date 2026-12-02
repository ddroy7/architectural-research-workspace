"""Portfolio Studio housekeeping : exports grouped by export run,
several trash items at once, and where the storage goes, with the one clean-up that is safe.

Nothing here touches a file outside `Data/Portfolio Studio/`. Linked originals are never deleted.
"""
import json
import os
from types import SimpleNamespace

from . import db
from .api import need
from .indexer import sha256
from .web import HttpError, route


def _size(path):
    if os.path.isfile(path):
        return os.path.getsize(path)
    return sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(path) for f in fs if not os.path.islink(os.path.join(r, f)))


# ------------------------------------------------------------------ exports, one entry per export run

@route("GET", "/api/pf/exports/groups")
def export_groups(req):
    """Every export run (one folder): portfolio, date, quality, page size, its files (single, spread, INDD, IDML) and
    the folder. `trash=1` lists the runs in the trash."""
    from .portfolio import store
    trashed = bool(req.query.get("trash"))
    rows = db.q(f"""SELECT e.*, p.name AS portfolio FROM pf_exports e LEFT JOIN pf_portfolios p ON p.id=e.portfolio_id
        WHERE e.deleted_at IS {'NOT ' if trashed else ''}NULL ORDER BY e.created_at DESC, e.id""")
    groups = {}
    for r in rows:
        folder = os.path.dirname(r["path"])
        g = groups.get(folder)
        if not g:
            man = json.loads(r["manifest"] or "{}")
            page = (man.get("settings") or {}).get("page") or {}
            g = groups[folder] = {"folder": folder, "folder_name": os.path.basename(folder), "portfolio_id": r["portfolio_id"],
                                  "portfolio": r["portfolio"] or (man.get("portfolio") or {}).get("name") or "—",
                                  "created_at": r["created_at"], "preset": man.get("preset_label") or man.get("preset") or "",
                                  "page_mm": [page.get("w_mm"), page.get("h_mm")] if page else None, "files": [],
                                  "exists": os.path.isdir(folder), "deleted_at": r["deleted_at"]}
        exists = os.path.isfile(r["path"])
        g["files"].append({"id": r["id"], "kind": r["kind"], "pages": r["pages"], "size": r["size"], "filename": os.path.basename(r["path"]),
                           "exists": exists, "unchanged": exists and os.path.getsize(r["path"]) == r["size"]})
    out = list(groups.values())
    for g in out:
        g["size"] = sum(f["size"] or 0 for f in g["files"])
        g["folder_size"] = _size(g["folder"]) if g["exists"] else 0
        g["inside"] = os.path.realpath(g["folder"]).startswith(os.path.realpath(store("exports")) + os.sep)
        order = {"single": 0, "spread": 1, "indd": 2, "idml": 3}
        g["files"].sort(key=lambda f: order.get(f["kind"], 9))
    return {"groups": out}


@route("POST", "/api/pf/exports/trash")
def export_group_trash(req):
    """Moves several export records (one run) to the trash. Files stay until they are deleted for good there."""
    ids = [int(x) for x in req.body.get("ids") or []]
    if not ids:
        raise HttpError(400, "Nothing chosen")
    t = db.now()
    for i in ids:
        need(db.one("SELECT id FROM pf_exports WHERE id=?", (i,)), "Export")
        db.run("UPDATE pf_exports SET deleted_at=? WHERE id=? AND deleted_at IS NULL", (t, i))
    return {"ok": True, "n": len(ids)}


# ------------------------------------------------------------------ trash, several at once

@route("POST", "/api/pf/trash/bulk")
def trash_bulk(req):
    """{action: restore | purge, items: [{kind, id}], confirm}. Each item as the single action would do it; a purge that
    would delete stored copies needs confirm (the interface says which files first)."""
    from .portfolio import trash_purge, trash_restore
    action, items = req.body.get("action"), req.body.get("items") or []
    if action not in ("restore", "purge") or not items:
        raise HttpError(400, "Choose restore or purge and at least one item")
    done, failed = [], []
    for it in items:
        r = SimpleNamespace(params={"kind": str(it.get("kind")), "id": str(int(it.get("id")))}, query={"confirm": "1"} if req.body.get("confirm") else {}, body={})
        try:
            (trash_restore if action == "restore" else trash_purge)(r)
            done.append(it)
        except HttpError as e:
            failed.append({**it, "message": e.message if hasattr(e, "message") else str(e)})
    return {"done": done, "failed": failed}


# ------------------------------------------------------------------ storage

def _clean_duplicates():
    """Approved copies of clean project PDFs whose original is present with the same content (safe to remove)."""
    from .portfolio import is_clean_pdf, store
    out = []
    for f in db.q("SELECT id, path, sha256, size FROM pf_files WHERE deleted_at IS NULL AND mode='linked' AND ext='pdf'"):
        cp = os.path.join(store("approved"), f"{f['sha256']}.pdf") if f["sha256"] else ""
        if cp and os.path.isfile(cp) and is_clean_pdf(f["path"]) and os.path.isfile(f["path"]):
            out.append({"file_id": f["id"], "copy": cp, "original": f["path"], "size": os.path.getsize(cp), "sha256": f["sha256"]})
    return out


@route("GET", "/api/pf/storage")
def storage(req):
    from .portfolio import store
    root = store()
    parts = {}
    for name in sorted(os.listdir(root)):
        p = os.path.join(root, name)
        if os.path.isdir(p):
            parts[name] = _size(p)
    exp = os.path.realpath(store("exports")) + os.sep
    trashed = db.q("SELECT path FROM pf_exports WHERE deleted_at IS NOT NULL")
    # only folders inside this Data folder's exports (a moved or copied database may name others)
    folders = {os.path.dirname(r["path"]) for r in trashed if os.path.realpath(r["path"]).startswith(exp)}
    live = {os.path.dirname(r["path"]) for r in db.q("SELECT path FROM pf_exports WHERE deleted_at IS NULL")}
    dups = _clean_duplicates()
    return {"root": root, "parts": parts, "total": sum(parts.values()),
            "exports_in_trash": {"runs": len(folders - live), "size": sum(_size(f) for f in folders - live if os.path.isdir(f))},
            "clean_duplicates": {"n": len(dups), "size": sum(d["size"] for d in dups)}}


@route("POST", "/api/pf/storage/clean-duplicates")
def storage_clean_duplicates(req):
    """Removes approved copies of clean project PDFs. Each original is checked (present, same SHA-256) right before;
    portfolios read the original, which has the approved content."""
    removed, kept = [], []
    for d in _clean_duplicates():
        if os.path.isfile(d["original"]) and sha256(d["original"]) == d["sha256"]:
            os.remove(d["copy"])
            removed.append(d)
        else:
            kept.append(d)
    return {"removed": len(removed), "size": sum(d["size"] for d in removed), "kept": len(kept)}
