"""Portfolio Studio, Cover Library details: imported existing covers with their source (file, page or artboard, date),
version, page size and notes (outdated dates or text, quality), an editable working copy, archiving, and matching
front and back cover sets. The covers themselves stay in pf_covers (dr/portfolios.py); this module adds pf_cover_info
and pf_cover_sets (migration 21). Importing copies each PDF into Portfolio Studio storage; source files are only read.
"""
import json
import os

from . import db
from .api import need
from .indexer import sha256
from .portfolios import store_copy
from .web import HttpError, route


def _info(cid):
    r = db.one("SELECT * FROM pf_cover_info WHERE cover_id=?", (cid,))
    if not r:
        return {"source_file": "", "source_page": None, "source_artboard": "", "source_modified": "", "also_in": [],
                "version_label": "", "w_mm": None, "h_mm": None, "notes": [], "working_copy": "", "archived_at": None}
    r = dict(r)
    r["also_in"] = json.loads(r["also_in"] or "[]")
    r["notes"] = json.loads(r["notes"] or "[]")
    r.pop("cover_id", None)
    r.pop("import_key", None)
    return r


def _used_in():
    rows = db.q("""SELECT i.ref_id, i.kind, p.id, p.name FROM pf_items i JOIN pf_portfolios p ON p.id=i.portfolio_id
                   WHERE i.kind IN ('cover_front','cover_back') AND i.ref_id IS NOT NULL AND p.deleted_at IS NULL""")
    out = {}
    for r in rows:
        out.setdefault(r["ref_id"], []).append({"portfolio_id": r["id"], "portfolio": r["name"], "as": r["kind"]})
    return out


def _cover_row(c, used):
    c = dict(c)
    c["design"] = json.loads(c["design"] or "{}")
    c["info"] = _info(c["id"])
    c["used_in"] = used.get(c["id"], [])
    return c


def _sets(include_archived):
    rows = db.q("SELECT * FROM pf_cover_sets WHERE deleted_at IS NULL" + ("" if include_archived else " AND archived_at IS NULL")
                + " ORDER BY name")
    return [dict(r) for r in rows]


@route("GET", "/api/pf/cover-library")
def library(req):
    """All covers with their details and the matching sets. Archived covers and sets only with ?archived=1."""
    arch = req.query.get("archived") == "1"
    used = _used_in()
    covers = [_cover_row(c, used) for c in db.q("SELECT * FROM pf_covers WHERE deleted_at IS NULL ORDER BY name")]
    if not arch:
        covers = [c for c in covers if not c["info"]["archived_at"]]
    return {"covers": covers, "sets": _sets(arch)}


def _ensure_info(cid):
    if not db.one("SELECT cover_id FROM pf_cover_info WHERE cover_id=?", (cid,)):
        db.insert("pf_cover_info", {"cover_id": cid})


@route("PATCH", r"/api/pf/cover-library/(?P<id>\d+)")
def info_patch(req):
    """Version label, notes, working copy, and archive (archived: true or false). Name and side stay with PATCH /pf/covers."""
    cid = int(req.params["id"])
    need(db.one("SELECT id FROM pf_covers WHERE id=? AND deleted_at IS NULL", (cid,)), "Cover")
    _ensure_info(cid)
    d = {}
    b = req.body
    if "version_label" in b:
        d["version_label"] = str(b["version_label"] or "")[:80]
    if "notes" in b:
        if not isinstance(b["notes"], list):
            raise HttpError(400, "Notes are a list of texts")
        d["notes"] = json.dumps([str(n) for n in b["notes"]])
    if "working_copy" in b:
        d["working_copy"] = str(b["working_copy"] or "")
    if "archived" in b:
        d["archived_at"] = db.now() if b["archived"] else None
    if d:
        with db.write_lock:
            sets = ", ".join(f"{k}=?" for k in d)
            db.conn().execute(f"UPDATE pf_cover_info SET {sets} WHERE cover_id=?", (*d.values(), cid))
    used = _used_in()
    return _cover_row(db.one("SELECT * FROM pf_covers WHERE id=?", (cid,)), used)


@route("POST", r"/api/pf/cover-library/(?P<id>\d+)/duplicate")
def duplicate(req):
    """A copy of the cover that keeps its details (source, size, notes); the copy's version label says it is a copy."""
    cid = int(req.params["id"])
    c = need(db.one("SELECT * FROM pf_covers WHERE id=? AND deleted_at IS NULL", (cid,)), "Cover")
    t = db.now()
    nid = db.insert("pf_covers", {"name": c["name"], "side": c["side"], "kind": c["kind"], "file": c["file"], "page": c["page"],
                                  "design": c["design"], "created_at": t, "updated_at": t})
    i = db.one("SELECT * FROM pf_cover_info WHERE cover_id=?", (cid,))
    info = {"cover_id": nid}
    if i:
        info.update({k: i[k] for k in ("source_file", "source_page", "source_artboard", "source_modified", "also_in", "w_mm", "h_mm",
                                       "notes", "working_copy")})
        info["version_label"] = ((i["version_label"] or "") + " copy").strip()
    else:
        info["version_label"] = "copy"
    db.insert("pf_cover_info", info)
    return _cover_row(db.one("SELECT * FROM pf_covers WHERE id=?", (nid,)), _used_in())


# ------------------------------------------------------------------ matching sets

def _cover_ok(cid, side):
    if cid is None:
        return None
    c = need(db.one("SELECT id, side FROM pf_covers WHERE id=? AND deleted_at IS NULL", (int(cid),)), "Cover")
    if c["side"] not in (side, "either"):
        raise HttpError(400, f"That cover is classified as {c['side']}, not {side}")
    return c["id"]


@route("POST", "/api/pf/cover-sets")
def set_create(req):
    b = req.body
    name = (b.get("name") or "").strip()
    if not name:
        raise HttpError(400, "A set needs a name")
    sid = db.insert("pf_cover_sets", {"name": name, "front_id": _cover_ok(b.get("front_id"), "front"),
                                      "back_id": _cover_ok(b.get("back_id"), "back"), "source": b.get("source") or "",
                                      "created_at": db.now()})
    return dict(db.one("SELECT * FROM pf_cover_sets WHERE id=?", (sid,)))


@route("PATCH", r"/api/pf/cover-sets/(?P<id>\d+)")
def set_patch(req):
    sid = int(req.params["id"])
    need(db.one("SELECT id FROM pf_cover_sets WHERE id=? AND deleted_at IS NULL", (sid,)), "Cover set")
    b, d = req.body, {}
    if "name" in b:
        if not (b["name"] or "").strip():
            raise HttpError(400, "A set needs a name")
        d["name"] = b["name"].strip()
    if "front_id" in b:
        d["front_id"] = _cover_ok(b["front_id"], "front")
    if "back_id" in b:
        d["back_id"] = _cover_ok(b["back_id"], "back")
    if "archived" in b:
        d["archived_at"] = db.now() if b["archived"] else None
    if d:
        db.update("pf_cover_sets", sid, d)
    return dict(db.one("SELECT * FROM pf_cover_sets WHERE id=?", (sid,)))


@route("DELETE", r"/api/pf/cover-sets/(?P<id>\d+)")
def set_delete(req):
    """Removes the set only; its covers stay in the library."""
    sid = int(req.params["id"])
    need(db.one("SELECT id FROM pf_cover_sets WHERE id=? AND deleted_at IS NULL", (sid,)), "Cover set")
    db.update("pf_cover_sets", sid, {"deleted_at": db.now()})
    return {"ok": True}


# ------------------------------------------------------------------ import of existing covers

@route("POST", "/api/pf/cover-library/import")
def import_existing(req):
    """Imports covers listed in an inventory.json (a list of cover files with their sizes, written by any tool):
    {covers: [{id, side, name, version, file, source, source_page, source_modified, w_mm, h_mm, also_in, notes,
    working_copy?, artboard?}], sets: [{name, front, back, source}]}. Each PDF is copied into Portfolio Studio storage.
    A cover already imported (same file content) is not imported again. Nothing is deleted or archived."""
    path = (req.body.get("inventory") or "").strip()
    if not os.path.isfile(path):
        raise HttpError(400, "No inventory file at this path")
    try:
        inv = json.load(open(path, encoding="utf-8"))
    except ValueError:
        raise HttpError(400, "The inventory is not valid JSON")
    base = os.path.dirname(path)
    added, existing, ids = [], [], {}
    for c in inv.get("covers") or []:
        f = os.path.join(base, c["file"])
        if not os.path.isfile(f) or not f.lower().endswith(".pdf"):
            raise HttpError(400, f"Missing cover PDF: {c['file']}")
        key = sha256(f)
        have = db.one("""SELECT i.cover_id FROM pf_cover_info i JOIN pf_covers c ON c.id=i.cover_id
                         WHERE i.import_key=? AND c.deleted_at IS NULL""", (key,))
        if have:
            ids[c["id"]] = have["cover_id"]
            existing.append(c["id"])
            continue
        stale = db.one("SELECT cover_id FROM pf_cover_info WHERE import_key=?", (key,))
        if stale:   # imported before, then moved to the trash: import again as a new cover, the trashed one keeps its row
            with db.write_lock:
                db.conn().execute("UPDATE pf_cover_info SET import_key=NULL WHERE cover_id=?", (stale["cover_id"],))
        rel, _ = store_copy("covers", f)
        t = db.now()
        side = c["side"] if c["side"] in ("front", "back", "either") else "front"
        cid = db.insert("pf_covers", {"name": f"{c['id']} {c['name']}", "side": side, "kind": "pdf", "file": rel, "page": 0,
                                      "created_at": t, "updated_at": t})
        db.insert("pf_cover_info", {"cover_id": cid, "source_file": c.get("source") or "", "source_page": c.get("source_page"),
                                    "source_artboard": c.get("artboard") or "", "source_modified": c.get("source_modified") or "",
                                    "also_in": json.dumps(c.get("also_in") or []), "version_label": c.get("version") or "",
                                    "w_mm": c.get("w_mm"), "h_mm": c.get("h_mm"), "notes": json.dumps(c.get("notes") or []),
                                    "working_copy": c.get("working_copy") or "", "import_key": key})
        ids[c["id"]] = cid
        added.append(c["id"])
    sets_added = []
    for s in inv.get("sets") or []:
        fid, bid = ids.get(s.get("front")), ids.get(s.get("back"))
        if db.one("SELECT id FROM pf_cover_sets WHERE name=? AND deleted_at IS NULL", (s["name"],)):
            continue
        db.insert("pf_cover_sets", {"name": s["name"], "front_id": fid, "back_id": bid, "source": s.get("source") or "",
                                    "created_at": db.now()})
        sets_added.append(s["name"])
    return {"added": added, "already_there": existing, "sets_added": sets_added}


@route("POST", r"/api/pf/cover-library/(?P<id>\d+)/reveal")
def reveal(req):
    """Shows the cover's recorded source file or its editable working copy in the Finder (only these recorded paths).
    Opens nothing for editing; the original stays untouched."""
    from .api import _open
    i = _info(int(req.params["id"]))
    what = req.body.get("what") or "source"
    p = i["working_copy"] if what == "working" else i["source_file"]
    if not p:
        raise HttpError(400, "No path is recorded for this cover")
    if not os.path.exists(p):
        raise HttpError(404, "Nothing is at the recorded path (is the drive connected?)")
    _open(["-R", p])
    return {"ok": True}
