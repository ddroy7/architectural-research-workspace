"""Portfolio Studio, part 2: portfolios, their page sequence, covers, additional pages, templates and revisions.

A portfolio is an ordered list of items (front cover, Atlas, extra pages, project versions, blank pages, back
cover). Each project item points at a project *version* and may carry its own page selection, so changing one
portfolio never changes another one or the version itself. `resolve()` turns the items into page sources and
`layout()` adds the numbering from dr/pagination.py. Covers and additional pages are a shared library; a
portfolio only refers to them.
"""
import copy
import json
import re
import os
import shutil

from . import db, pagination
from .api import need
from .indexer import sha256
from .portfolio import approved_path, pdf_facts, store
from .web import HttpError, Response, route

KINDS = ("cover_front", "atlas", "toc", "extra", "project", "blank", "cover_back")
EXTRA_CATEGORIES = ["cv", "biography", "personal_statement", "research_statement", "publications", "introduction",
                    "divider", "contact", "blank", "custom_text", "custom_pdf", "image"]
ITEM_OPTIONS = ("numbering", "start_number", "style", "prefix", "zeros", "new_spread", "hide_pages", "section", "fit",
                "scale", "dx_mm", "dy_mm", "background", "count", "visible", "collapsed", "start_right", "spread_alone", "mask",
                "number_color", "page_number_colors", "project_id")
COLOR_RE = r"auto|#[0-9A-Fa-f]{6}"


# ------------------------------------------------------------------ helpers

def _portfolio(pid, deleted_ok=False):
    p = need(db.one("SELECT * FROM pf_portfolios WHERE id=?" + ("" if deleted_ok else " AND deleted_at IS NULL"), (pid,)), "Portfolio")
    p["settings"] = pagination.merged(json.loads(p["settings"] or "{}"))
    return p


def _items(pid):
    rows = db.q("SELECT * FROM pf_items WHERE portfolio_id=? ORDER BY sort, id", (pid,))
    for r in rows:
        r["pages"] = json.loads(r["pages"] or "null")
        r["options"] = json.loads(r["options"] or "{}")
    return rows


def touch(pid):
    db.update("pf_portfolios", pid, {"updated_at": db.now()})


def full(pid):
    p = _portfolio(pid)
    p["items"] = _items(pid)
    p["revisions"] = db.q("SELECT id, name, ts, auto, pages FROM pf_revisions WHERE portfolio_id=? AND auto IN (0, 1) ORDER BY id DESC", (pid,))
    p["undo"] = db.one("SELECT COUNT(*) AS n FROM pf_revisions WHERE portfolio_id=? AND auto=2", (pid,))["n"]
    p["redo"] = db.one("SELECT COUNT(*) AS n FROM pf_revisions WHERE portfolio_id=? AND auto=3", (pid,))["n"]
    return p


def store_copy(kind, src):
    """Copies an imported cover or page file into Portfolio Studio storage, named by content."""
    if not os.path.isfile(src):
        raise HttpError(400, "No file at this path")
    ext = os.path.splitext(src)[1].lower().lstrip(".")
    if ext not in ("pdf", "png", "jpg", "jpeg", "tif", "tiff"):
        raise HttpError(400, "Choose a PDF or an image (PNG, JPEG, TIFF)")
    digest = sha256(src)
    dst = os.path.join(store(kind), f"{digest[:16]}.{ext}")
    if not os.path.exists(dst):
        shutil.copyfile(src, dst + ".tmp")
        os.replace(dst + ".tmp", dst)
    return os.path.relpath(dst, store()), ext


def abs_store(rel):
    return os.path.join(store(), rel) if rel else ""


# ------------------------------------------------------------------ resolving items into page sources

def project_slots(item, version):
    """Every page entry of a project item in this portfolio, excluded ones included ({"excluded": true}).
    The item's own list wins, else the version's selection, else every page of the file."""
    f = db.one("SELECT * FROM pf_files WHERE id=?", (version["file_id"],)) if version and version["file_id"] else None
    vsel = json.loads(version["pages"] or "null") if version else None
    sel = item["pages"] if item["pages"] is not None else vsel
    if sel is None and f:
        sel = [{"page": i, "rotate": 0} for i in range(f["page_count"] or 0)]
    # masks saved with the version apply wherever it is used; a page of this portfolio may set its own ("masks": [] = none)
    vmasks = {e["page"]: e["masks"] for e in (vsel or []) if isinstance(e, dict) and e.get("masks")}
    out = []
    for e in sel or []:
        e = dict(e) if isinstance(e, dict) else {"page": int(e), "rotate": 0}
        if "masks" not in e and e["page"] in vmasks:
            e["masks"] = vmasks[e["page"]]
        out.append(e)
    return f, out


def project_pages(item, version):
    """The pages a project item contributes: its entries without the ones excluded in this portfolio. Each entry
    carries `slot`, its place in the full list, so the interface can address excluded and included pages alike."""
    f, slots = project_slots(item, version)
    return f, [{**e, "slot": i} for i, e in enumerate(slots) if not e.get("excluded")]


def resolve(pid, atlas_pages=None):
    """Items with their page sources. Problems found here are reported by the preflight."""
    from . import atlas as atlas_mod
    p = _portfolio(pid)
    out, problems = [], []
    for it in _items(pid):
        o = it["options"]
        if o.get("visible") is False:
            continue
        srcs, label = [], it["kind"]
        if it["kind"] == "project" and not it["version_id"] and o.get("project_id"):
            pr = db.one("SELECT * FROM pf_projects WHERE id=?", (o["project_id"],))
            if not pr:
                problems.append({"level": "error", "item": it["id"], "message": "A chosen project was deleted"})
                continue
            label = f"{pr['atlas_id']} {pr['name']}"
            problems.append({"level": "error", "item": it["id"], "message": f"{label}: no PDF yet. Link its source folder, generate its PDF "
                             "from Illustrator, or link a PDF (Project Library); then choose the version here"})
            it["project"] = {"id": pr["id"], "atlas_id": pr["atlas_id"], "name": pr["name"], "version": None, "version_id": None,
                             "approved_sha256": None, "missing_source": True}
            it["sources"], it["label"] = [], label
            out.append(it)
            continue
        if it["kind"] == "project":
            v = db.one("""SELECT v.*, pr.atlas_id, pr.name AS project_name, pr.id AS project_id FROM pf_versions v
                JOIN pf_projects pr ON pr.id=v.project_id WHERE v.id=?""", (it["version_id"],)) if it["version_id"] else None
            if not v or v["deleted_at"]:
                problems.append({"level": "error", "item": it["id"], "message": "A project item has no version (it was deleted)"})
                continue
            f, sel = project_pages(it, v)
            path = approved_path(v) if f else None
            label = f"{v['atlas_id']} {v['project_name']}"
            if not f:
                problems.append({"level": "error", "item": it["id"], "message": f"{label}: the version has no file"})
            elif not path:
                problems.append({"level": "error", "item": it["id"], "message": f"{label}: the approved file is missing; relink it"})
            if v["state"] == "changed":
                problems.append({"level": "warning", "item": it["id"], "message": f"{label}: the file changed after approval; the approved content is used"})
            sizes = json.loads(f["page_sizes"] or "[]") if f else []
            for s in sel:
                size = sizes[s["page"]] if s["page"] < len(sizes) else None
                srcs.append({"type": "pdf", "path": path, "page": s["page"], "rotate": s.get("rotate", 0),
                             "split": s.get("split"), "size_mm": size, "file_id": f["id"] if f else None,
                             "version_id": v["id"], "sha": (v["approved_sha256"] or "")[:12], "slot": s["slot"],
                             "masks": [m for m in (s.get("masks") or []) if m.get("enabled", True)]})
            _, slots = project_slots(it, v)
            it["slots"] = [{"slot": i, "page": e["page"], "rotate": e.get("rotate", 0), "split": e.get("split"),
                            "excluded": bool(e.get("excluded")), "dup": bool(e.get("dup"))} for i, e in enumerate(slots)]
            it["page_total"] = len(slots)
            it["file_id"] = f["id"] if f else None
            if slots and not sel:
                problems.append({"level": "warning", "item": it["id"], "message": f"{label}: every page is removed in this portfolio; "
                                 "restore pages or remove the project"})
            it["project"] = {"id": v["project_id"], "atlas_id": v["atlas_id"], "name": v["project_name"],
                             "version": v["name"], "version_id": v["id"], "approved_sha256": v["approved_sha256"]}
        elif it["kind"] in ("cover_front", "cover_back"):
            c = db.one("SELECT * FROM pf_covers WHERE id=? AND deleted_at IS NULL", (it["ref_id"],)) if it["ref_id"] else None
            if not c:   # the cover keeps its place as an empty page, so the numbering does not move
                problems.append({"level": "warning", "item": it["id"], "message": ("Front" if it["kind"] == "cover_front" else "Back") + " cover not chosen"})
                srcs.append({"type": "blank", "placeholder": True})
                label = ("Front" if it["kind"] == "cover_front" else "Back") + " cover (not chosen)"
            else:
                srcs.append(_cover_source(c))
                label = c["name"]
        elif it["kind"] == "extra":
            e = db.one("SELECT * FROM pf_extra_pages WHERE id=? AND deleted_at IS NULL", (it["ref_id"],)) if it["ref_id"] else None
            if not e:
                problems.append({"level": "error", "item": it["id"], "message": "An additional page was deleted from the library"})
                continue
            srcs.extend(_extra_sources(e))
            label = e["name"] + (f" ({e['version_label']})" if e["version_label"] else "")
        elif it["kind"] == "blank":
            srcs = [{"type": "blank"} for _ in range(int(o.get("count") or 1))]
            label = "Blank page"
        elif it["kind"] == "atlas":
            tpl = atlas_mod.active_template(p["settings"]["atlas"].get("template_id"))
            if not tpl:
                problems.append({"level": "error", "item": it["id"], "message": "No Atlas master is installed (Project Atlas, Install master)"})
                continue
            srcs = [{"type": "atlas", "page": k, "template_id": tpl["id"]} for k in range(2)]
            label = "Project Atlas"
        elif it["kind"] == "toc":
            srcs = [{"type": "toc"}]
            label = "Contents (text)"
        it["sources"], it["label"] = srcs, label
        out.append(it)
    return p, out, problems


def _cover_source(c):
    if c["kind"] == "pdf":
        return {"type": "pdf", "path": abs_store(c["file"]), "page": c["page"], "rotate": 0, "cover_id": c["id"]}
    if c["kind"] == "image":
        return {"type": "image", "path": abs_store(c["file"]), "cover_id": c["id"]}
    return {"type": "design", "design": json.loads(c["design"] or "{}"), "cover_id": c["id"]}


def _extra_sources(e):
    if e["kind"] == "pdf":
        path = abs_store(e["file"])
        sel = json.loads(e["pages"] or "null")
        n = pdf_facts(path)["page_count"] or 0
        sel = sel if sel is not None else list(range(n))
        return [{"type": "pdf", "path": path, "page": (s["page"] if isinstance(s, dict) else s), "rotate": 0, "extra_id": e["id"]} for s in sel]
    if e["kind"] == "image":
        return [{"type": "image", "path": abs_store(e["file"]), "extra_id": e["id"]}]
    if e["kind"] == "blank":
        return [{"type": "blank"}]
    return [{"type": "design", "design": json.loads(e["design"] or "{}"), "extra_id": e["id"]}]


def layout(pid):
    p, items, problems = resolve(pid)
    seq = [{"id": it["id"], "kind": it["kind"], "n_pages": len(it["sources"]), "options": it["options"]} for it in items]
    pg = pagination.paginate(p["settings"], seq)
    by_id = {it["id"]: it for it in items}
    for page in pg["pages"]:
        it = by_id.get(page["item_id"])
        page["source"] = it["sources"][page["k"]] if it and not page["auto_blank"] else {"type": "blank"}
        page["item_label"] = it["label"] if it else "Blank page (automatic, for the spread)"
    for it in items:
        it["range"] = pg["items"].get(it["id"])
    return {"portfolio": p, "items": items, "pages": pg["pages"], "spreads": pg["spreads"],
            "warnings": problems + pg["warnings"], "total": pg["total"]}


@route("GET", r"/api/pf/portfolios/(?P<id>\d+)/layout")
def layout_get(req):
    lay = layout(int(req.params["id"]))
    lay["est_size"] = _estimate_size(lay["pages"])
    return lay


def _estimate_size(pages):
    """A rough size before export: the share of each source file that the chosen pages make up."""
    total, seen = 0, {}
    for p in pages:
        s = p["source"]
        if s.get("type") == "pdf" and s.get("path") and os.path.exists(s["path"]):
            if s["path"] not in seen:
                n = pdf_facts(s["path"])["page_count"] or 1
                seen[s["path"]] = os.path.getsize(s["path"]) / n
            total += seen[s["path"]]
        elif s.get("type") == "image" and s.get("path") and os.path.exists(s["path"]):
            total += os.path.getsize(s["path"])
    return int(total)


# ------------------------------------------------------------------ portfolios

@route("GET", "/api/pf/portfolios")
def portfolios(req):
    templ = 1 if req.query.get("templates") else 0
    rows = db.q("""SELECT p.id, p.name, p.description, p.recipient, p.purpose, p.status, p.updated_at, p.created_at,
        (SELECT COUNT(*) FROM pf_items i WHERE i.portfolio_id=p.id AND i.kind='project') AS n_projects,
        (SELECT COUNT(*) FROM pf_revisions r WHERE r.portfolio_id=p.id) AS n_revisions
        FROM pf_portfolios p WHERE p.deleted_at IS NULL AND p.is_template=? ORDER BY p.updated_at DESC""", (templ,))
    if req.query.get("details"):
        # for the list of portfolios: the front cover, the page count, problems, the last export
        for r in rows:
            c = db.one("""SELECT c.id, c.kind, c.page FROM pf_items i JOIN pf_covers c ON c.id=i.ref_id AND c.deleted_at IS NULL
                          WHERE i.portfolio_id=? AND i.kind='cover_front' ORDER BY i.sort LIMIT 1""", (r["id"],))
            r["cover"] = {"id": c["id"], "page": c["page"] if c["kind"] == "pdf" else 0} if c else None
            r["last_export"] = db.one("SELECT created_at, kind, pages FROM pf_exports WHERE portfolio_id=? AND deleted_at IS NULL ORDER BY created_at DESC LIMIT 1", (r["id"],))
            try:
                lay = layout(r["id"])
                r["pages"] = lay["total"]
                r["errors"] = sum(1 for w in lay["warnings"] if w.get("level") == "error")
                r["first_page"] = next(({"file_id": pg["source"].get("file_id"), "version_id": pg["source"].get("version_id"), "sha": pg["source"].get("sha"),
                                         "page": pg["source"].get("page"), "item": pg["item_label"]} for pg in lay["pages"] if pg["source"].get("file_id")), None)
            except HttpError:
                r["pages"], r["errors"], r["first_page"] = None, None, None
    return rows


def _create(name, b, settings=None, items=None, is_template=0):
    t = db.now()
    pid = db.insert("pf_portfolios", {"name": name, "description": b.get("description") or "", "recipient": b.get("recipient") or "",
                                      "purpose": b.get("purpose") or "", "settings": json.dumps(settings or {}),
                                      "is_template": is_template, "created_at": t, "updated_at": t})
    for k, it in enumerate(items if items is not None else
                           [{"kind": "cover_front"}, {"kind": "atlas"}, {"kind": "cover_back"}]):
        db.insert("pf_items", {"portfolio_id": pid, "sort": (k + 1) * 10, "kind": it["kind"], "version_id": it.get("version_id"),
                               "ref_id": it.get("ref_id"), "pages": json.dumps(it.get("pages")),
                               "options": json.dumps(it.get("options") or {}), "created_at": t})
    return pid


@route("POST", "/api/pf/portfolios")
def portfolio_create(req):
    name = (req.body.get("name") or "").strip()
    if not name:
        raise HttpError(400, "A portfolio needs a name")
    return full(_create(name, req.body))


@route("GET", r"/api/pf/portfolios/(?P<id>\d+)")
def portfolio_get(req):
    return full(int(req.params["id"]))


@route("PATCH", r"/api/pf/portfolios/(?P<id>\d+)")
def portfolio_patch(req):
    pid = int(req.params["id"])
    p = _portfolio(pid)
    undo_point(pid)
    d = {}
    for k in ("name", "description", "recipient", "purpose", "status"):
        if k in req.body:
            d[k] = (req.body[k] or "").strip() if k == "name" else (req.body[k] or "")
    if "name" in d and not d["name"]:
        raise HttpError(400, "A portfolio needs a name")
    if "status" in d and d["status"] not in ("active", "archived"):
        raise HttpError(400, "Status is active or archived")
    if "settings" in req.body:   # a partial patch, merged one level deep per section
        cur = json.loads(db.val("SELECT settings FROM pf_portfolios WHERE id=?", (pid,)) or "{}")
        for sect, vals in (req.body["settings"] or {}).items():
            if sect not in pagination.DEFAULTS:
                raise HttpError(400, f"Unknown settings section {sect}")
            if isinstance(vals, dict):
                cur.setdefault(sect, {}).update(vals)
            else:
                cur[sect] = vals
        st = pagination.merged(cur)
        if st["numbering"]["style"] not in pagination.STYLES:
            raise HttpError(400, "Numbering style is arabic, roman_lower or roman_upper")
        if not re.fullmatch(COLOR_RE, str(st["numbering"]["color"])):
            raise HttpError(400, "The number colour is 'auto' or #RRGGBB")
        if st["numbering"].get("plate") not in ("off", "auto", "always"):
            raise HttpError(400, "The plate behind numbers is off, auto or always")
        if st["atlas"].get("selected_weight") not in ("regular", "medium", "bold"):
            raise HttpError(400, "The weight of selected names is regular, medium or bold")
        if not (50 <= float(st["page"]["w_mm"]) <= 2000 and 50 <= float(st["page"]["h_mm"]) <= 2000):
            raise HttpError(400, "Page size must be between 50 and 2000 mm")
        d["settings"] = json.dumps(cur)
    if d:
        d["updated_at"] = db.now()
        db.update("pf_portfolios", p["id"], d)
    return full(pid)


@route("POST", r"/api/pf/portfolios/(?P<id>\d+)/duplicate")
def portfolio_duplicate(req):
    p = _portfolio(int(req.params["id"]))
    raw = json.loads(db.val("SELECT settings FROM pf_portfolios WHERE id=?", (p["id"],)) or "{}")
    name = (req.body.get("name") or "").strip() or p["name"] + " (copy)"
    return full(_create(name, p, raw, _items(p["id"])))


@route("POST", r"/api/pf/portfolios/(?P<id>\d+)/template")
def portfolio_to_template(req):
    p = _portfolio(int(req.params["id"]))
    raw = json.loads(db.val("SELECT settings FROM pf_portfolios WHERE id=?", (p["id"],)) or "{}")
    name = (req.body.get("name") or "").strip() or p["name"] + " (template)"
    return full(_create(name, p, raw, _items(p["id"]), is_template=1))


@route("GET", "/api/pf/templates")
def templates(req):
    return db.q("""SELECT p.id, p.name, p.description, p.updated_at, (SELECT COUNT(*) FROM pf_items i WHERE i.portfolio_id=p.id AND i.kind='project') AS n_projects
        FROM pf_portfolios p WHERE is_template=1 AND deleted_at IS NULL ORDER BY name""")


@route("POST", r"/api/pf/templates/(?P<id>\d+)/use")
def template_use(req):
    t = need(db.one("SELECT * FROM pf_portfolios WHERE id=? AND is_template=1 AND deleted_at IS NULL", (int(req.params["id"]),)), "Template")
    name = (req.body.get("name") or "").strip() or t["name"].replace(" (template)", "")
    return full(_create(name, t, json.loads(t["settings"] or "{}"), _items(t["id"])))


@route("DELETE", r"/api/pf/portfolios/(?P<id>\d+)")
def portfolio_delete(req):
    p = _portfolio(int(req.params["id"]))
    db.update("pf_portfolios", p["id"], {"deleted_at": db.now()})
    return {"ok": True}


# ------------------------------------------------------------------ items

def _item_options(o):
    out = {}
    for k, v in (o or {}).items():
        if k not in ITEM_OPTIONS:
            raise HttpError(400, f"Unknown item option {k}")
        if k == "numbering" and v not in (None, "auto", "hidden", "none"):
            raise HttpError(400, "Numbering is auto, hidden or none")
        if k == "fit" and v not in (None, "fit", "center", "fill", "custom"):
            raise HttpError(400, "Placement is fit, center, fill or custom")
        if k == "style" and v not in (None, *pagination.STYLES):
            raise HttpError(400, "Unknown numbering style")
        if k == "number_color" and v is not None and not re.fullmatch(COLOR_RE, str(v)):
            raise HttpError(400, "A number colour is 'auto' or #RRGGBB")
        if k == "page_number_colors" and v is not None:
            if not isinstance(v, dict) or not all(str(kk).isdigit() and re.fullmatch(COLOR_RE, str(vv)) for kk, vv in v.items()):
                raise HttpError(400, "Page number colours are {page of the section (0-based): 'auto' | #RRGGBB}")
            v = {str(kk): vv for kk, vv in v.items()}
        if k == "mask" and v is not None:
            # covers numbers printed in the source pages: {corners: [...], w_mm, h_mm, inset_mm, color: "auto" | "#RRGGBB"}
            if not isinstance(v, dict) or not set(v.get("corners") or []) <= {"bottom-left", "bottom-right", "top-left", "top-right"}:
                raise HttpError(400, "A mask lists corners (bottom-left, bottom-right, top-left, top-right) with a size")
            if not (0 < float(v.get("w_mm", 0)) <= 200 and 0 < float(v.get("h_mm", 0)) <= 100):
                raise HttpError(400, "A mask is between 1 and 200 mm wide and 1 and 100 mm high")
        out[k] = v
    return out


@route("POST", r"/api/pf/portfolios/(?P<id>\d+)/items")
def item_add(req):
    """Adds an item. `before` (an item id) places it; else projects go before the back cover, others at the end."""
    pid = _portfolio(int(req.params["id"]))["id"]
    undo_point(pid)
    b = req.body
    kind = b.get("kind")
    if kind not in KINDS:
        raise HttpError(400, "Unknown item kind")
    if kind == "project" and not b.get("version_id"):
        # a project chosen before it has a PDF: it keeps its place, is highlighted in the Atlas, and the preflight
        # names the missing source (an error, so it cannot be exported by mistake)
        pr = need(db.one("SELECT id FROM pf_projects WHERE id=? AND deleted_at IS NULL", (b.get("project_id"),)), "Project")
        b = {**b, "options": {**(b.get("options") or {}), "project_id": pr["id"]}}
    elif kind == "project":
        v = need(db.one("SELECT * FROM pf_versions WHERE id=? AND deleted_at IS NULL", (b.get("version_id"),)), "Version")
        if b.get("pages") is not None:
            f = db.one("SELECT page_count FROM pf_files WHERE id=?", (v["file_id"],))
            for s in b["pages"]:
                if f and f["page_count"] is not None and not 0 <= int(s["page"]) < f["page_count"]:
                    raise HttpError(400, "A chosen page does not exist in the file")
    if kind in ("cover_front", "cover_back") and b.get("ref_id"):
        need(db.one("SELECT id FROM pf_covers WHERE id=? AND deleted_at IS NULL", (b["ref_id"],)), "Cover")
    if kind == "extra":
        need(db.one("SELECT id FROM pf_extra_pages WHERE id=? AND deleted_at IS NULL", (b.get("ref_id"),)), "Additional page")
    items = _items(pid)
    if b.get("before"):
        pos = next((i for i, it in enumerate(items) if it["id"] == b["before"]), len(items))
    else:
        back = next((i for i, it in enumerate(items) if it["kind"] == "cover_back"), len(items))
        pos = back if kind != "cover_back" else len(items)
    iid = db.insert("pf_items", {"portfolio_id": pid, "sort": 0, "kind": kind, "version_id": b.get("version_id"),
                                 "ref_id": b.get("ref_id"), "pages": json.dumps(b.get("pages")),
                                 "options": json.dumps(_item_options(b.get("options"))), "created_at": db.now()})
    order = [it["id"] for it in items]
    order.insert(pos, iid)
    _reorder(pid, order)
    return full(pid)


def _reorder(pid, order):
    for k, iid in enumerate(order):
        db.run("UPDATE pf_items SET sort=? WHERE id=? AND portfolio_id=?", ((k + 1) * 10, iid, pid))
    touch(pid)


@route("POST", r"/api/pf/portfolios/(?P<id>\d+)/order")
def items_order(req):
    pid = _portfolio(int(req.params["id"]))["id"]
    undo_point(pid)
    order = [int(x) for x in req.body.get("order") or []]
    have = {it["id"] for it in _items(pid)}
    if set(order) != have or len(order) != len(have):
        raise HttpError(400, "The order must list every item of the portfolio exactly once")
    _reorder(pid, order)
    return full(pid)


@route("PATCH", r"/api/pf/items/(?P<id>\d+)")
def item_patch(req):
    it = need(db.one("SELECT * FROM pf_items WHERE id=?", (int(req.params["id"]),)), "Item")
    undo_point(it["portfolio_id"])
    d = {}
    b = req.body
    if "version_id" in b:
        if it["kind"] != "project":
            raise HttpError(400, "Only project items have a version")
        v = need(db.one("SELECT * FROM pf_versions WHERE id=? AND deleted_at IS NULL", (b["version_id"],)), "Version")
        old = db.one("SELECT project_id FROM pf_versions WHERE id=?", (it["version_id"],))
        placeholder = json.loads(it["options"] or "{}").get("project_id")
        if (old and old["project_id"] != v["project_id"]) or (not old and placeholder and placeholder != v["project_id"]):
            raise HttpError(400, "Choose a version of the same project")
        d["version_id"] = v["id"]
        d["pages"] = "null"           # the new version brings its own page selection
    if "pages" in b:
        from .portfolio import check_masks
        pages = b["pages"]
        if isinstance(pages, list):
            pages = [({**e, "masks": check_masks(e["masks"])} if isinstance(e, dict) and e.get("masks") is not None else e) for e in pages]
        d["pages"] = json.dumps(pages)
    if "ref_id" in b:
        d["ref_id"] = b["ref_id"]
    if "options" in b:
        cur = json.loads(it["options"] or "{}")
        cur.update(_item_options(b["options"]))
        d["options"] = json.dumps({k: v for k, v in cur.items() if v is not None})
    if d:
        db.update("pf_items", it["id"], d)
        touch(it["portfolio_id"])
    return full(it["portfolio_id"])


PAGE_OPS = ("remove", "restore", "restore_all", "order", "duplicate")


def page_op(it, op, slots_arg=None, order=None):
    """One change to the pages of a project item in its portfolio only. The version, the file and other portfolios
    are never touched: the item gets (or keeps) its own list, where a removed page stays as {"excluded": true} so it
    can be restored in its place. A removed duplicate is dropped. Options that name pages of the section by
    position (hide_pages, page_number_colors) follow their pages. Returns the new (pages, options)."""
    if it["kind"] != "project" or not it["version_id"]:
        raise HttpError(400, "Pages can be managed for a project with a version")
    v = need(db.one("SELECT * FROM pf_versions WHERE id=?", (it["version_id"],)), "Version")
    item = {**it, "pages": json.loads(it["pages"] or "null") if isinstance(it["pages"], str) else it["pages"]}
    _, entries = project_slots(item, v)
    for i, e in enumerate(entries):
        e["_t"] = i
    before = [e["_t"] for e in entries if not e.get("excluded")]        # k -> tag
    n = len(entries)
    want = []
    for s in slots_arg or []:
        if not isinstance(s, int) or not 0 <= s < n:
            raise HttpError(400, "A page of this section does not exist")
        want.append(s)
    if op == "remove":
        if not want:
            raise HttpError(400, "Choose the pages to remove")
        drop = {s for s in want if entries[s].get("dup")}
        for s in want:
            entries[s]["excluded"] = True
        entries = [e for i, e in enumerate(entries) if i not in drop]
    elif op == "restore":
        for s in want:
            entries[s].pop("excluded", None)
    elif op == "restore_all":
        for e in entries:
            e.pop("excluded", None)
    elif op == "duplicate":
        for s in sorted(want, reverse=True):
            c = {k: val for k, val in entries[s].items() if k not in ("excluded", "_t")}
            entries.insert(s + 1, {**c, "dup": True, "_t": None})
    elif op == "order":
        if sorted(order or []) != list(range(n)):
            raise HttpError(400, "The order must list every page of the section exactly once")
        entries = [entries[i] for i in order]
    else:
        raise HttpError(400, "Unknown page operation")
    after = {e["_t"]: k for k, e in enumerate(x for x in entries if not x.get("excluded")) if e["_t"] is not None}
    o = json.loads(it["options"] or "{}") if isinstance(it["options"], str) else dict(it["options"] or {})
    if o.get("hide_pages"):
        hp = sorted(after[before[k]] for k in o["hide_pages"] if k < len(before) and before[k] in after)
        o["hide_pages"] = hp or None
    if o.get("page_number_colors"):
        pc = {str(after[before[int(k)]]): c for k, c in o["page_number_colors"].items()
              if int(k) < len(before) and before[int(k)] in after}
        o["page_number_colors"] = pc or None
    for e in entries:
        e.pop("_t", None)
    return entries, {k: val for k, val in o.items() if val is not None}


@route("POST", r"/api/pf/items/(?P<id>\d+)/pages")
def item_pages(req):
    """{op: remove | restore | restore_all | duplicate (slots: [...]) | order (order: [slots in the new order])}"""
    it = need(db.one("SELECT * FROM pf_items WHERE id=?", (int(req.params["id"]),)), "Item")
    op = req.body.get("op")
    if op not in PAGE_OPS:
        raise HttpError(400, "Unknown page operation")
    entries, opts = page_op(it, op, req.body.get("slots"), req.body.get("order"))
    undo_point(it["portfolio_id"])
    db.update("pf_items", it["id"], {"pages": json.dumps(entries), "options": json.dumps(opts)})
    touch(it["portfolio_id"])
    return full(it["portfolio_id"])


@route("POST", r"/api/pf/portfolios/(?P<id>\d+)/pages")
def portfolio_pages(req):
    """Several page changes at once, one undo step: {changes: [{item, op, slots}]} (pages chosen in several sections)."""
    pid = _portfolio(int(req.params["id"]))["id"]
    changes = req.body.get("changes") or []
    if not changes:
        raise HttpError(400, "Nothing to change")
    done = []
    for ch in changes:          # everything is checked before anything is written
        it = need(db.one("SELECT * FROM pf_items WHERE id=? AND portfolio_id=?", (int(ch.get("item") or 0), pid)), "Item")
        if ch.get("op") not in ("remove", "restore", "duplicate"):
            raise HttpError(400, "Unknown page operation")
        done.append((it["id"], *page_op(it, ch["op"], ch.get("slots"))))
    if len({d[0] for d in done}) != len(done):
        raise HttpError(400, "One change per section")
    undo_point(pid)
    for iid, entries, opts in done:
        db.update("pf_items", iid, {"pages": json.dumps(entries), "options": json.dumps(opts)})
    touch(pid)
    return full(pid)


@route("POST", r"/api/pf/files/(?P<id>\d+)/(?P<how>reveal|open)")
def pf_file_reveal(req):
    """Shows a project file in the Finder, or opens it in its own application. Nothing is changed."""
    from .api import _open
    from .portfolio import abs_path
    f = need(db.one("SELECT * FROM pf_files WHERE id=?", (int(req.params["id"]),)), "File")
    p = abs_path(f)
    if not p or not os.path.exists(p):
        raise HttpError(404, "The file is not at its place; relink it")
    _open((["-R"] if req.params["how"] == "reveal" else []) + [p])
    return {"ok": True}


@route("POST", "/api/pf/reveal-path")
def pf_path_reveal(req):
    """Shows a folder or file of a project's sources in the Finder (only paths Portfolio Studio knows)."""
    from .api import _open
    p = req.body.get("path") or ""
    st = db.get_setting("pf_folders", {}) or {}
    projs = (st.get("projects") or {}).values()
    roots = [v.get("folder") for v in projs] + [a for v in projs for a in v.get("also") or []]
    known = db.val("SELECT 1 FROM pf_files WHERE path=? LIMIT 1", (p,))
    if not known and not any(r and (p == r or p.startswith(r.rstrip("/") + "/")) for r in roots):
        raise HttpError(400, "Only project files and linked project folders can be shown")
    if not os.path.exists(p):
        raise HttpError(404, "Nothing is at this path")
    _open(["-R", p])
    return {"ok": True}


@route("DELETE", r"/api/pf/items/(?P<id>\d+)")
def item_delete(req):
    it = need(db.one("SELECT * FROM pf_items WHERE id=?", (int(req.params["id"]),)), "Item")
    undo_point(it["portfolio_id"])
    db.run("DELETE FROM pf_items WHERE id=?", (it["id"],))
    touch(it["portfolio_id"])
    return full(it["portfolio_id"])


# ------------------------------------------------------------------ revisions (portfolio history)

def snapshot(pid):
    p = db.one("SELECT name, description, recipient, purpose, settings FROM pf_portfolios WHERE id=?", (pid,))
    items = db.q("SELECT id, kind, version_id, ref_id, pages, options, sort FROM pf_items WHERE portfolio_id=? ORDER BY sort, id", (pid,))
    return {"portfolio": p, "items": items}


def _summary(pid):
    try:
        lay = layout(pid)
    except HttpError:
        return None, {}
    ranges = {}
    for it in lay["items"]:
        if it["kind"] == "project":
            ranges[it["project"]["atlas_id"]] = {"range": it["range"]["range"], "count": it["range"]["count"],
                                                 "version": it["project"]["version"]}
    return lay["total"], ranges


def save_revision(pid, name, auto=False):
    total, ranges = _summary(pid)
    return db.insert("pf_revisions", {"portfolio_id": pid, "name": name, "ts": db.now(), "auto": 1 if auto else 0,
                                      "snapshot": json.dumps(snapshot(pid)), "pages": total, "ranges": json.dumps(ranges)})


@route("POST", r"/api/pf/portfolios/(?P<id>\d+)/revisions")
def revision_save(req):
    pid = _portfolio(int(req.params["id"]))["id"]
    name = (req.body.get("name") or "").strip() or "Saved " + db.now().replace("T", " ")[:16]
    save_revision(pid, name)
    return full(pid)


@route("GET", r"/api/pf/portfolios/(?P<id>\d+)/compare")
def revision_compare(req):
    """Compares two states: revision ids, or 'current'."""
    pid = _portfolio(int(req.params["id"]))["id"]

    def state(ref):
        if ref in (None, "", "current"):
            total, ranges = _summary(pid)
            return {"name": "Current", "pages": total, "ranges": ranges}
        r = need(db.one("SELECT * FROM pf_revisions WHERE id=? AND portfolio_id=?", (int(ref), pid)), "Revision")
        return {"name": r["name"], "pages": r["pages"], "ranges": json.loads(r["ranges"] or "{}")}
    a, b = state(req.query.get("a")), state(req.query.get("b"))
    ka, kb = set(a["ranges"]), set(b["ranges"])
    changed = [{"atlas_id": k, "a": a["ranges"][k], "b": b["ranges"][k]} for k in sorted(ka & kb)
               if a["ranges"][k] != b["ranges"][k]]
    return {"a": a["name"], "b": b["name"], "pages_a": a["pages"], "pages_b": b["pages"],
            "only_in_a": sorted(ka - kb), "only_in_b": sorted(kb - ka), "changed": changed}


@route("POST", r"/api/pf/revisions/(?P<id>\d+)/restore")
def revision_restore(req):
    r = need(db.one("SELECT * FROM pf_revisions WHERE id=?", (int(req.params["id"]),)), "Revision")
    pid = r["portfolio_id"]
    undo_point(pid)
    save_revision(pid, "Before restoring " + r["name"], auto=True)
    _apply_snapshot(pid, json.loads(r["snapshot"]))
    return full(pid)


def _apply_snapshot(pid, snap):
    t = db.now()
    with db.write_lock:
        c = db.conn()
        c.execute("BEGIN IMMEDIATE")
        try:
            db.update("pf_portfolios", pid, {**snap["portfolio"], "updated_at": t})
            db.run("DELETE FROM pf_items WHERE portfolio_id=?", (pid,))
            for it in snap["items"]:
                # a section keeps its id through undo, redo and restore (the interface follows it), unless another
                # portfolio has taken that id meanwhile; older snapshots carry no id
                it = dict(it)
                if it.get("id") is not None and db.one("SELECT 1 FROM pf_items WHERE id=?", (it["id"],)):
                    it.pop("id")
                db.insert("pf_items", {**it, "portfolio_id": pid, "created_at": t})
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise


# ------------------------------------------------------------------ saved styles (typography and highlighting)
STYLE_KEYS = {"numbering": ("font", "size_pt", "color", "opacity", "position", "dx_mm", "dy_mm", "x_mm", "y_mm", "left", "right",
                            "dark", "light", "plate", "plate_opacity", "plate_pad_mm"),
              "atlas": ("box", "box_color", "box_opacity", "ring", "bold", "strand", "page_highlight", "dim", "dim_strands",
                        "dim_amount", "selected_pt", "selected_weight", "others_pt", "page_scale")}


@route("GET", "/api/pf/styles")
def styles_get(req):
    return {"styles": db.get_setting("pf_styles", []) or []}


@route("POST", "/api/pf/styles")
def style_save(req):
    """Saves the page-number and Atlas settings of a portfolio under a name (replaces one of the same name)."""
    name = (req.body.get("name") or "").strip()
    if not name:
        raise HttpError(400, "A style needs a name")
    st = _portfolio(int(req.body["portfolio_id"]))["settings"]
    style = {"name": name, **{sec: {k: st[sec][k] for k in keys if k in st[sec]} for sec, keys in STYLE_KEYS.items()}}
    lst = [x for x in (db.get_setting("pf_styles", []) or []) if x["name"] != name] + [style]
    db.set_setting("pf_styles", lst)
    return {"styles": lst}


@route("DELETE", r"/api/pf/styles/(?P<name>[^/]+)")
def style_delete(req):
    from urllib.parse import unquote
    name = unquote(req.params["name"])
    lst = [x for x in (db.get_setting("pf_styles", []) or []) if x["name"] != name]
    db.set_setting("pf_styles", lst)
    return {"styles": lst}


@route("POST", r"/api/pf/portfolios/(?P<id>\d+)/style")
def style_apply(req):
    pid = _portfolio(int(req.params["id"]))["id"]
    style = next((x for x in (db.get_setting("pf_styles", []) or []) if x["name"] == req.body.get("name")), None)
    if not style:
        raise HttpError(404, "Style not found")
    undo_point(pid)
    row = db.one("SELECT settings FROM pf_portfolios WHERE id=?", (pid,))
    cur = json.loads(row["settings"] or "{}")
    for sec in STYLE_KEYS:
        cur.setdefault(sec, {}).update(style.get(sec) or {})
    db.update("pf_portfolios", pid, {"settings": json.dumps(cur), "updated_at": db.now()})
    return full(pid)


# ------------------------------------------------------------------ undo and redo of the arrangement
# Every change to a portfolio (items, order, pages, options, settings) first stores the state before it as an
# undo point (pf_revisions.auto = 2, not shown in the history); undoing stores the current state as a redo point
# (auto = 3). A new change after an undo clears the redo points. Kept: the last 50.

def _state_key(snap):
    """What a portfolio looks like: settings with every default filled in, so that writing a value that equals the
    default (a field saved without a change) is not a change."""
    snap = json.loads(snap) if isinstance(snap, str) else snap
    p = dict(snap["portfolio"])
    p["settings"] = pagination.merged(json.loads(p.get("settings") or "{}"))
    items = [{**{k: v for k, v in it.items() if k != "id"}, "options": json.loads(it["options"] or "{}") if isinstance(it["options"], str) else it["options"]}
             for it in snap["items"]]
    return {"p": p, "items": items}      # compared as values: 9 and 9.0 are the same size


def undo_point(pid):
    snap = json.dumps(snapshot(pid))
    last = db.one("SELECT snapshot FROM pf_revisions WHERE portfolio_id=? AND auto=2 ORDER BY id DESC LIMIT 1", (pid,))
    if last and _state_key(last["snapshot"]) == _state_key(snap):
        return          # the same state is already the last undo point (a field saved without a change)
    db.insert("pf_revisions", {"portfolio_id": pid, "name": "undo", "ts": db.now(), "auto": 2,
                               "snapshot": snap, "pages": None, "ranges": "{}"})
    db.run("DELETE FROM pf_revisions WHERE portfolio_id=? AND auto=3", (pid,))
    db.run("""DELETE FROM pf_revisions WHERE portfolio_id=? AND auto=2 AND id NOT IN
              (SELECT id FROM pf_revisions WHERE portfolio_id=? AND auto=2 ORDER BY id DESC LIMIT 50)""", (pid, pid))


def _step(pid, take, keep):
    now = _state_key(snapshot(pid))
    while True:     # a stored state equal to the present one would make the step look as if nothing happened
        r = db.one("SELECT * FROM pf_revisions WHERE portfolio_id=? AND auto=? ORDER BY id DESC LIMIT 1", (pid, take))
        if not r or _state_key(r["snapshot"]) != now:
            break
        db.run("DELETE FROM pf_revisions WHERE id=?", (r["id"],))
    if not r:
        raise HttpError(400, "Nothing to undo" if take == 2 else "Nothing to redo")
    db.insert("pf_revisions", {"portfolio_id": pid, "name": "undo" if keep == 2 else "redo", "ts": db.now(), "auto": keep,
                               "snapshot": json.dumps(snapshot(pid)), "pages": None, "ranges": "{}"})
    _apply_snapshot(pid, json.loads(r["snapshot"]))
    db.run("DELETE FROM pf_revisions WHERE id=?", (r["id"],))
    return full(pid)


@route("POST", r"/api/pf/portfolios/(?P<id>\d+)/undo")
def portfolio_undo(req):
    return _step(_portfolio(int(req.params["id"]))["id"], 2, 3)


@route("POST", r"/api/pf/portfolios/(?P<id>\d+)/redo")
def portfolio_redo(req):
    return _step(_portfolio(int(req.params["id"]))["id"], 3, 2)


@route("POST", r"/api/pf/revisions/(?P<id>\d+)/duplicate")
def revision_duplicate(req):
    r = need(db.one("SELECT * FROM pf_revisions WHERE id=?", (int(req.params["id"]),)), "Revision")
    snap = json.loads(r["snapshot"])
    p = snap["portfolio"]
    items = [{**it, "pages": json.loads(it["pages"] or "null"), "options": json.loads(it["options"] or "{}")} for it in snap["items"]]
    return full(_create(f"{p['name']} ({r['name']})", p, json.loads(p["settings"] or "{}"), items))


# ------------------------------------------------------------------ covers

def _cover(cid):
    c = need(db.one("SELECT * FROM pf_covers WHERE id=?", (cid,)), "Cover")
    c["design"] = json.loads(c["design"] or "{}")
    return c


@route("GET", "/api/pf/covers")
def covers(req):
    rows = db.q("SELECT * FROM pf_covers WHERE deleted_at IS NULL ORDER BY name")
    for r in rows:
        r["design"] = json.loads(r["design"] or "{}")
    return rows


def _design_check(d):
    if not isinstance(d, dict):
        raise HttpError(400, "A design is an object with a background and elements")
    for el in d.get("elements") or []:
        if el.get("type") not in ("text", "textbox", "rect", "line", "image"):
            raise HttpError(400, "Elements are text, textbox, rect, line or image")
    return d


@route("POST", "/api/pf/covers")
def cover_create(req):
    b = req.body
    name = (b.get("name") or "").strip()
    if not name:
        raise HttpError(400, "A cover needs a name")
    d = {"name": name, "side": b.get("side") or "front", "created_at": db.now(), "updated_at": db.now()}
    if b.get("path"):
        d["file"], ext = store_copy("covers", b["path"])
        d["kind"] = "pdf" if ext == "pdf" else "image"
        d["page"] = int(b.get("page") or 0)
    else:
        d["kind"] = "design"
        d["design"] = json.dumps(_design_check(b.get("design") or {"background": "#FFFFFF", "elements": [
            {"type": "text", "x": 30, "y": 60, "text": "{title}", "font": "HelveticaNeue-Bold", "size_pt": 40, "fill": "#1A1A1A"},
            {"type": "text", "x": 30, "y": 75, "text": "{subtitle}", "font": "HelveticaNeue", "size_pt": 14, "fill": "#77736C"},
            {"type": "text", "x": 30, "y": 270, "text": "{name}", "font": "HelveticaNeue-Medium", "size_pt": 11, "fill": "#1A1A1A"}]}))
    return _cover(db.insert("pf_covers", d))


@route("PATCH", r"/api/pf/covers/(?P<id>\d+)")
def cover_patch(req):
    c = _cover(int(req.params["id"]))
    d = {}
    for k in ("name", "side"):
        if k in req.body:
            d[k] = req.body[k]
    if "design" in req.body:
        if c["kind"] != "design":
            raise HttpError(400, "Only covers made here have a design")
        d["design"] = json.dumps(_design_check(req.body["design"]))
    if "page" in req.body:
        d["page"] = int(req.body["page"])
    if d:
        d["updated_at"] = db.now()
        db.update("pf_covers", c["id"], d)
    return _cover(c["id"])


@route("POST", r"/api/pf/covers/(?P<id>\d+)/duplicate")
def cover_duplicate(req):
    c = _cover(int(req.params["id"]))
    t = db.now()
    return _cover(db.insert("pf_covers", {"name": c["name"] + " (copy)", "side": c["side"], "kind": c["kind"], "file": c["file"],
                                          "page": c["page"], "design": json.dumps(c["design"]), "created_at": t, "updated_at": t}))


@route("DELETE", r"/api/pf/covers/(?P<id>\d+)")
def cover_delete(req):
    c = _cover(int(req.params["id"]))
    db.update("pf_covers", c["id"], {"deleted_at": db.now()})
    return {"ok": True}


@route("POST", "/api/pf/images")
def image_add(req):
    """Copies an image for use in a cover or page design; returns its storage path."""
    rel, ext = store_copy("images", req.body.get("path") or "")
    if ext == "pdf":
        raise HttpError(400, "Choose an image")
    return {"path": rel}


# ------------------------------------------------------------------ additional pages

def _extra(eid):
    e = need(db.one("SELECT * FROM pf_extra_pages WHERE id=?", (eid,)), "Additional page")
    e["design"] = json.loads(e["design"] or "{}")
    e["pages"] = json.loads(e["pages"] or "null")
    if e["kind"] == "pdf":
        e["page_count"] = pdf_facts(abs_store(e["file"]))["page_count"]
    return e


@route("GET", "/api/pf/extras")
def extras(req):
    return [_extra(r["id"]) for r in db.q("SELECT id FROM pf_extra_pages WHERE deleted_at IS NULL ORDER BY category, name, version_label")]


@route("POST", "/api/pf/extras")
def extra_create(req):
    b = req.body
    name = (b.get("name") or "").strip()
    if not name:
        raise HttpError(400, "A page needs a name")
    cat = b.get("category") or "custom_text"
    if cat not in EXTRA_CATEGORIES:
        raise HttpError(400, "Unknown category")
    d = {"name": name, "category": cat, "version_label": b.get("version_label") or "", "created_at": db.now(), "updated_at": db.now()}
    if b.get("path"):
        d["file"], ext = store_copy("pages", b["path"])
        d["kind"] = "pdf" if ext == "pdf" else "image"
        d["pages"] = json.dumps(b.get("pages"))
    elif b.get("kind") == "blank" or cat == "blank":
        d["kind"] = "blank"
    else:
        d["kind"] = "text"
        d["design"] = json.dumps(_design_check(b.get("design") or {"background": "#FFFFFF", "elements": [
            {"type": "text", "x": 30, "y": 50, "text": name, "font": "HelveticaNeue-Bold", "size_pt": 24, "fill": "#1A1A1A"},
            {"type": "textbox", "x": 30, "y": 65, "w": 170, "h": 200, "text": b.get("text") or "", "font": "HelveticaNeue",
             "size_pt": 11, "leading_pt": 4, "fill": "#1A1A1A"}]}))
    return _extra(db.insert("pf_extra_pages", d))


@route("PATCH", r"/api/pf/extras/(?P<id>\d+)")
def extra_patch(req):
    e = _extra(int(req.params["id"]))
    d = {}
    for k in ("name", "version_label", "category"):
        if k in req.body:
            d[k] = req.body[k]
    if "design" in req.body:
        d["design"] = json.dumps(_design_check(req.body["design"]))
    if "pages" in req.body:
        d["pages"] = json.dumps(req.body["pages"])
    if d:
        d["updated_at"] = db.now()
        db.update("pf_extra_pages", e["id"], d)
    return _extra(e["id"])


@route("POST", r"/api/pf/extras/(?P<id>\d+)/duplicate")
def extra_duplicate(req):
    e = _extra(int(req.params["id"]))
    t = db.now()
    label = (req.body.get("version_label") or "").strip() or (e["version_label"] + " copy").strip()
    return _extra(db.insert("pf_extra_pages", {"name": e["name"], "category": e["category"], "version_label": label, "kind": e["kind"],
                                               "file": e["file"], "pages": json.dumps(e["pages"]), "design": json.dumps(e["design"]),
                                               "created_at": t, "updated_at": t}))


@route("DELETE", r"/api/pf/extras/(?P<id>\d+)")
def extra_delete(req):
    e = _extra(int(req.params["id"]))
    db.update("pf_extra_pages", e["id"], {"deleted_at": db.now()})
    return {"ok": True}


# ------------------------------------------------------------------ design rendering (covers, text pages)

def design_ops(design, fields, w_mm, h_mm):
    """Turns a cover or page design into helper operations. {placeholders} are filled from the portfolio's cover
    fields; an empty field leaves an empty text (nothing is invented)."""
    def fill(t):
        out = t or ""
        for k, v in fields.items():
            out = out.replace("{" + k + "}", v or "")
        return out
    ops = [{"op": "rect", "x": 0, "y": 0, "w": w_mm, "h": h_mm, "fill": design.get("background") or "#FFFFFF"}]
    for el in design.get("elements") or []:
        t = el.get("type")
        if t == "rect":
            ops.append({"op": "rect", "x": el["x"], "y": el["y"], "w": el["w"], "h": el["h"], "fill": el.get("fill"),
                        "stroke": el.get("stroke"), "width": el.get("width", 0.3), "opacity": el.get("opacity", 1)})
        elif t == "line":
            ops.append({"op": "path", "d": f"M {el['x1']},{el['y1']} L {el['x2']},{el['y2']}", "stroke": el.get("stroke", "#1A1A1A"),
                        "width": el.get("width", 0.3)})
        elif t == "text":
            anchor = {"center": "middle", "right": "end"}.get(el.get("align"), "start")
            ops.append({"op": "text", "x": el["x"], "y": el["y"], "text": fill(el.get("text")), "font": el.get("font", "HelveticaNeue"),
                        "size_pt": el.get("size_pt", 12), "fill": el.get("fill", "#1A1A1A"), "anchor": anchor,
                        "opacity": el.get("opacity", 1)})
        elif t == "textbox":
            ops.append({"op": "textbox", "x": el["x"], "y": el["y"], "w": el["w"], "h": el["h"], "text": fill(el.get("text")),
                        "font": el.get("font", "HelveticaNeue"), "size_pt": el.get("size_pt", 11), "leading_pt": el.get("leading_pt", 3),
                        "fill": el.get("fill", "#1A1A1A"), "align": el.get("align", "left")})
        elif t == "image" and el.get("path"):
            ops.append({"op": "image", "path": abs_store(el["path"]), "x": el["x"], "y": el["y"], "w": el["w"], "h": el["h"],
                        "fit": el.get("fit", "fill")})
    return ops


def cover_fields(p):
    f = dict(p["settings"]["cover_fields"])
    f.setdefault("title", "")
    if not f.get("title"):
        f["title"] = p["name"]
    if not f.get("category"):
        f["category"] = p["purpose"]
    if not f.get("destination"):
        f["destination"] = p["recipient"]
    return f


@route("GET", r"/api/pf/(?P<kind>covers|extras)/(?P<id>\d+)/preview.pdf")
def design_preview(req):
    """A one-page PDF of a cover or additional page, for previews in the interface."""
    from . import pftool
    kind, rid = req.params["kind"], int(req.params["id"])
    row = _cover(rid) if kind == "covers" else _extra(rid)
    if row["kind"] in ("pdf",):
        return Response(file=abs_store(row["file"]), ctype="application/pdf", headers={"Cache-Control": "no-store"})
    pid = req.query.get("portfolio")
    fields = cover_fields(_portfolio(int(pid))) if pid else {"title": "Portfolio title", "subtitle": "", "name": "", "years": "",
                                                              "contact": "", "category": "", "destination": ""}
    w, h = 420.0, 297.0
    if pid:
        st = _portfolio(int(pid))["settings"]["page"]
        w, h = float(st["w_mm"]), float(st["h_mm"])
    if row["kind"] == "image":
        ops = [{"op": "rect", "x": 0, "y": 0, "w": w, "h": h, "fill": "#FFFFFF"},
               {"op": "image", "path": abs_store(row["file"]), "x": 0, "y": 0, "w": w, "h": h, "fit": "fit"}]
    elif row["kind"] == "blank":
        ops = [{"op": "rect", "x": 0, "y": 0, "w": w, "h": h, "fill": "#FFFFFF"}]
    else:
        ops = design_ops(row["design"], fields, w, h)
    out = os.path.join(store("cache"), f"preview-{kind}-{rid}-{os.getpid()}.pdf")
    pftool.overlay(out, [{"w_mm": w, "h_mm": h, "ops": ops}])
    with open(out, "rb") as fh:
        data = fh.read()
    os.remove(out)
    return Response(data, ctype="application/pdf", headers={"Cache-Control": "no-store"})


@route("GET", "/api/pf/fonts")
def fonts_list(req):
    from . import pftool
    try:
        return {"fonts": pftool.fonts()}
    except Exception as e:
        return {"fonts": [], "error": str(e)}
