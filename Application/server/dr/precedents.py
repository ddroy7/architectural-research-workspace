"""Architectural precedents: archive, images, reusable fields, templates (questionnaires), collections,
comparison matrix, evidence links and export.

Nothing here invents content. Every value is typed by the user or linked from a document or saved quotation.
"""
import base64
import csv
import io
import json
import re

from . import db, docx, exports, integrity
from .api import need, set_links
from .web import HttpError, Response, route

INFO = ["name", "architect", "location", "year", "typology", "climate", "context", "description"]
INFO_LABEL = {"name": "Project name", "architect": "Architect or designer", "location": "Location",
              "year": "Completion year", "typology": "Building typology", "climate": "Climate",
              "context": "Environmental context", "description": "Project description"}
IMAGE_KINDS = ["photo", "plan", "section", "elevation", "axonometric", "diagram", "sketch", "detail"]
FIELD_KINDS = ["text", "longtext", "number", "choice", "yesno", "rating"]
STATUS = ["unverified", "analysis", "verified", "unknown"]
STATUS_LABEL = {"unverified": "unverified", "analysis": "my analysis", "verified": "verified against sources",
                "unknown": "not known, no source found"}
MAX_UPLOAD = 12 * 1024 * 1024
LOCATION_TYPES = {"": "", "building": "one building, exact position", "site": "a site or campus", "city": "a town or city",
                  "region": "a region or country", "several": "several places", "mobile": "movable, no fixed place",
                  "off_earth": "not on Earth (orbit, Moon, Mars)", "unbuilt": "not built, proposed place"}
COORD_PRECISION = {"": "", "exact": "the building itself", "approximate": "approximate, near the site",
                   "city": "centre of the town or city", "region": "centre of the region"}
NO_MAP = ("mobile", "off_earth")                    # kinds of place that have no point on the map


def _coord(value, limit, what):
    """A latitude or longitude as typed by the user. Empty means not recorded. Nothing is looked up."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        v = float(str(value).strip().replace(",", "."))
    except ValueError:
        raise HttpError(400, f"{what} must be a number in decimal degrees, for example 41.88")
    if not -limit <= v <= limit:
        raise HttpError(400, f"{what} must lie between -{limit} and {limit}")
    return v


def _coords(b):
    d = {}
    if "lat" in b:
        d["lat"] = _coord(b["lat"], 90, "Latitude")
    if "lng" in b:
        d["lng"] = _coord(b["lng"], 180, "Longitude")
    if "location_type" in b:
        if (b["location_type"] or "") not in LOCATION_TYPES:
            raise HttpError(400, "Unknown kind of location")
        d["location_type"] = b["location_type"] or ""
    if "coord_precision" in b:
        if (b["coord_precision"] or "") not in COORD_PRECISION:
            raise HttpError(400, "Unknown precision of the coordinates")
        d["coord_precision"] = b["coord_precision"] or ""
    if "coord_source" in b:
        d["coord_source"] = (b["coord_source"] or "").strip()
    if "coord_verified" in b:
        d["coord_verified"] = 1 if b["coord_verified"] else 0
    return d


def _year(value, what):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        v = int(str(value).strip())
    except ValueError:
        raise HttpError(400, f"{what} must be a year, for example 1975")
    if not -3000 <= v <= 3000:
        raise HttpError(400, f"{what} must be a year, for example 1975")
    return v


def _dates(b, old=None):
    """The period of a precedent as typed by the user: first year, last year, still going on. Nothing is derived
    from the free text in "Completion year"."""
    d = {}
    if "year_start" in b:
        d["year_start"] = _year(b["year_start"], "The first year")
    if "year_end" in b:
        d["year_end"] = _year(b["year_end"], "The last year")
    if "ongoing" in b:
        d["ongoing"] = 1 if b["ongoing"] else 0
    if "date_note" in b:
        d["date_note"] = (b["date_note"] or "").strip()
    a = d.get("year_start", (old or {}).get("year_start"))
    z = d.get("year_end", (old or {}).get("year_end"))
    if a is not None and z is not None and z < a:
        raise HttpError(400, "The last year lies before the first year")
    return d


def period_text(p):
    """"1998 to 2003", "1991, ongoing", "until 2011" or "" when no period was entered."""
    a, z, on = p.get("year_start"), p.get("year_end"), p.get("ongoing")
    if a is None and z is None:
        return "ongoing" if on else ""
    if a is not None and z is not None:
        s = str(a) if a == z else f"{a} to {z}"
    elif a is not None:
        s = f"{a}, ongoing" if on else f"from {a}"
        return s + (f" ({p['date_note']})" if p.get("date_note") else "")
    else:
        s = f"until {z}"
    if on:
        s += ", ongoing"
    return s + (f" ({p['date_note']})" if p.get("date_note") else "")


def _ids(text):
    return [int(x) for x in (text or "").split(",") if x.strip().isdigit()]


# ------------------------------------------------------------------ fields and templates

def _field(row):
    row["options"] = json.loads(row["options"] or "[]")
    return row


def fields_of_template(tid):
    return [_field(r) for r in db.q("""SELECT f.* FROM pr_template_fields tf JOIN pr_fields f ON f.id=tf.field_id
        WHERE tf.template_id=? ORDER BY tf.sort, f.id""", (tid,))]


@route("GET", "/api/precedent-fields")
def fields_list(req):
    return [_field(r) for r in db.q("""SELECT f.*,
        (SELECT COUNT(*) FROM pr_answers a WHERE a.field_id=f.id AND a.value!='') AS n_answers,
        (SELECT COUNT(*) FROM pr_template_fields t WHERE t.field_id=f.id) AS n_templates
        FROM pr_fields f ORDER BY f.label COLLATE NOCASE""")]


def _field_data(b, creating):
    d = {}
    if "label" in b or creating:
        d["label"] = (b.get("label") or "").strip()
        if not d["label"]:
            raise HttpError(400, "A field needs a name")
    if "kind" in b:
        if b["kind"] not in FIELD_KINDS:
            raise HttpError(400, "Unknown field kind")
        d["kind"] = b["kind"]
    if "options" in b:
        d["options"] = json.dumps([str(o).strip() for o in b["options"] if str(o).strip()])
    if "help" in b:
        d["help"] = b["help"] or ""
    if "grp" in b:
        d["grp"] = (b["grp"] or "").strip()
    return d


@route("POST", "/api/precedent-fields")
def fields_create(req):
    d = _field_data(req.body, True)
    d["created_at"] = db.now()
    fid = db.insert("pr_fields", d)
    if req.body.get("template_id"):
        _append_field(req.body["template_id"], fid)
    return _field(db.one("SELECT * FROM pr_fields WHERE id=?", (fid,)))


@route("PATCH", "/api/precedent-fields/(?P<id>\\d+)")
def fields_patch(req):
    need(db.one("SELECT id FROM pr_fields WHERE id=?", (req.params["id"],)), "Field")
    db.update("pr_fields", req.params["id"], _field_data(req.body, False))
    return _field(db.one("SELECT * FROM pr_fields WHERE id=?", (req.params["id"],)))


@route("DELETE", "/api/precedent-fields/(?P<id>\\d+)")
def fields_delete(req):
    """Deletes the field everywhere, with all answers given to it."""
    db.run("DELETE FROM pr_fields WHERE id=?", (req.params["id"],))


def _append_field(tid, fid):
    nxt = db.val("SELECT COALESCE(MAX(sort),-1)+1 FROM pr_template_fields WHERE template_id=?", (tid,))
    db.run("INSERT OR IGNORE INTO pr_template_fields(template_id, field_id, sort) VALUES(?,?,?)", (tid, fid, nxt))


def _template(tid):
    t = need(db.one("SELECT * FROM pr_templates WHERE id=?", (tid,)), "Template")
    t["fields"] = fields_of_template(tid)
    t["n_precedents"] = db.val("SELECT COUNT(*) FROM precedents WHERE template_id=?", (tid,))
    t["n_collections"] = db.val("SELECT COUNT(*) FROM pr_collections WHERE template_id=?", (tid,))
    return t


@route("GET", "/api/precedent-templates")
def templates_list(req):
    return [_template(r["id"]) for r in db.q("SELECT id FROM pr_templates ORDER BY name COLLATE NOCASE")]


def _set_template_fields(tid, field_ids):
    db.run("DELETE FROM pr_template_fields WHERE template_id=?", (tid,))
    for i, fid in enumerate(dict.fromkeys(int(x) for x in field_ids)):
        db.run("INSERT OR IGNORE INTO pr_template_fields(template_id, field_id, sort) VALUES(?,?,?)", (tid, fid, i))


@route("POST", "/api/precedent-templates")
def templates_create(req):
    name = (req.body.get("name") or "").strip()
    if not name:
        raise HttpError(400, "A template needs a name")
    tid = db.insert("pr_templates", {"name": name, "description": req.body.get("description", ""),
                                     "created_at": db.now()})
    if req.body.get("copy_of"):  # start from another template: same fields, so answers stay shared
        _set_template_fields(tid, [f["id"] for f in fields_of_template(req.body["copy_of"])])
    elif req.body.get("fields"):
        _set_template_fields(tid, req.body["fields"])
    return _template(tid)


@route("GET", "/api/precedent-templates/(?P<id>\\d+)")
def templates_get(req):
    return _template(req.params["id"])


@route("PATCH", "/api/precedent-templates/(?P<id>\\d+)")
def templates_patch(req):
    tid = req.params["id"]
    need(db.one("SELECT id FROM pr_templates WHERE id=?", (tid,)), "Template")
    ch = {k: req.body[k] for k in ("name", "description") if k in req.body}
    if "name" in ch and not ch["name"].strip():
        raise HttpError(400, "A template needs a name")
    db.update("pr_templates", tid, ch)
    if "fields" in req.body:
        _set_template_fields(tid, req.body["fields"])
    return _template(tid)


@route("DELETE", "/api/precedent-templates/(?P<id>\\d+)")
def templates_delete(req):
    """Removes the template only. Its fields and every answer stay."""
    db.run("DELETE FROM pr_templates WHERE id=?", (req.params["id"],))


# ------------------------------------------------------------------ precedents

def _image_row(r):
    """Where the picture comes from, as a URL the interface can show. Bytes are never sent in listings."""
    if r["annotation_id"]:
        r["src"] = f"/api/precedent-images/{r['id']}/file"
        r["origin"] = "capture"
    elif r["doc_id"]:
        r["src"] = f"/api/documents/{r['doc_id']}/file"
        r["origin"] = "library"
    else:
        r["src"] = f"/api/precedent-images/{r['id']}/file"
        r["origin"] = "upload"
    return r


IMG_COLS = ("i.id, i.precedent_id, i.kind, i.caption, i.credit, i.doc_id, i.annotation_id, i.mime, i.sort, i.created_at, "
            "d.title AS doc_title, d.authors AS doc_authors, d.year AS doc_year, d.status AS doc_status, d.filename AS doc_filename, d.ext AS doc_ext, "
            "a.page_index AS page_index, a.printed_page AS printed_page, a.printed_verified AS printed_verified, "
            "a.doc_id AS ann_doc_id")


def _images(pid):
    rows = db.q(f"""SELECT {IMG_COLS} FROM pr_images i LEFT JOIN annotations a ON a.id=i.annotation_id
        LEFT JOIN documents d ON d.id=COALESCE(i.doc_id, a.doc_id) WHERE i.precedent_id=? ORDER BY i.sort, i.id""", (pid,))
    return [_image_row(r) for r in rows]


SRC_COLS = ("s.*, d.title AS doc_title, d.authors AS doc_authors, d.year AS doc_year, d.status AS doc_status, d.ext AS doc_ext, "
            "a.kind AS ann_kind, a.text AS quote, a.comment AS ann_comment, a.page_index AS page_index, "
            "a.printed_page AS printed_page, a.printed_verified AS printed_verified, f.label AS field_label")


def _sources(pid):
    return db.q(f"""SELECT {SRC_COLS} FROM pr_sources s LEFT JOIN annotations a ON a.id=s.annotation_id
        LEFT JOIN documents d ON d.id=COALESCE(s.doc_id, a.doc_id) LEFT JOIN pr_fields f ON f.id=s.field_id
        WHERE s.precedent_id=? ORDER BY s.field_id IS NOT NULL, s.field_id, s.id""", (pid,))


def _cover_sql():
    return """COALESCE((SELECT c.id FROM pr_images c WHERE c.id=p.cover_image_id AND c.precedent_id=p.id),
        (SELECT i.id FROM pr_images i WHERE i.precedent_id=p.id ORDER BY i.sort, i.id LIMIT 1))"""


def _cover(image_id):
    if not image_id:
        return None
    r = db.one("SELECT id, doc_id, annotation_id FROM pr_images WHERE id=?", (image_id,))
    return _image_row(r)["src"] if r else None


def _precedent(pid):
    p = need(db.one("SELECT * FROM precedents WHERE id=?", (pid,)), "Precedent")
    p["images"] = _images(pid)
    p["sources"] = _sources(pid)
    p["projects"] = [r["project_id"] for r in db.q("SELECT project_id FROM precedent_projects WHERE precedent_id=?", (pid,))]
    p["collections"] = db.q("""SELECT c.id, c.name, c.template_id FROM pr_collection_items ci
        JOIN pr_collections c ON c.id=ci.collection_id WHERE ci.precedent_id=? ORDER BY c.name""", (pid,))
    p["answers"] = {str(a["field_id"]): {"value": a["value"], "status": a["status"], "updated_at": a["updated_at"]}
                    for a in db.q("SELECT * FROM pr_answers WHERE precedent_id=?", (pid,))}
    # Field groups to show: its own framework, the questionnaires of its collections, and any other answered field.
    groups, seen = [], set()
    tids = ([p["template_id"]] if p["template_id"] else []) + [c["template_id"] for c in p["collections"] if c["template_id"]]
    for tid in dict.fromkeys(tids):
        t = db.one("SELECT id, name FROM pr_templates WHERE id=?", (tid,))
        if not t:
            continue
        fs = fields_of_template(tid)
        groups.append({"template_id": tid, "name": t["name"], "fields": fs,
                       "via": "own" if tid == p["template_id"] else "collection"})
        seen.update(f["id"] for f in fs)
    extra = [_field(r) for r in db.q("""SELECT f.* FROM pr_fields f JOIN pr_answers a ON a.field_id=f.id
        WHERE a.precedent_id=? AND a.value!='' ORDER BY f.label COLLATE NOCASE""", (pid,)) if r["id"] not in seen]
    if extra:
        groups.append({"template_id": None, "name": "Other answered fields", "fields": extra, "via": "other"})
    p["field_groups"] = groups
    p["cover"] = _cover(db.val(f"SELECT {_cover_sql()} FROM precedents p WHERE p.id=?", (pid,)))
    return p


@route("GET", "/api/precedents")
def precedents_list(req):
    w, a, qs = ["1=1"], [], req.query
    if qs.get("q"):
        like = "%" + qs["q"] + "%"
        w.append("(p.name LIKE ? OR p.architect LIKE ? OR p.location LIKE ? OR p.typology LIKE ? OR p.description LIKE ? "
                 "OR p.id IN (SELECT precedent_id FROM pr_answers WHERE value LIKE ?))")
        a += [like] * 6
    if qs.get("project"):
        w.append("p.id IN (SELECT precedent_id FROM precedent_projects WHERE project_id=?)")
        a.append(qs["project"])
    if qs.get("collection"):
        w.append("p.id IN (SELECT precedent_id FROM pr_collection_items WHERE collection_id=?)")
        a.append(qs["collection"])
    for k in ("typology", "climate"):
        if qs.get(k):
            w.append(f"p.{k}=?")
            a.append(qs[k])
    sort = {"name": "p.name COLLATE NOCASE", "year": "p.year", "architect": "p.architect COLLATE NOCASE",
            "location": "p.location COLLATE NOCASE", "updated": "p.updated_at DESC"}.get(qs.get("sort"), "p.name COLLATE NOCASE")
    rows = db.q(f"""SELECT p.id, p.name, p.architect, p.location, p.year, p.typology, p.climate, p.updated_at,
        p.lat, p.lng, p.year_start, p.year_end, p.ongoing, p.date_note, p.location_type, p.coord_precision, p.coord_source, p.coord_verified,
        {_cover_sql()} AS cover_id,
        (SELECT COUNT(*) FROM pr_images i WHERE i.precedent_id=p.id) AS n_images,
        (SELECT COUNT(*) FROM pr_answers x WHERE x.precedent_id=p.id AND x.value!='') AS n_answers,
        (SELECT COUNT(*) FROM pr_sources s WHERE s.precedent_id=p.id) AS n_sources,
        (SELECT GROUP_CONCAT(project_id) FROM precedent_projects pp WHERE pp.precedent_id=p.id) AS projects
        FROM precedents p WHERE {' AND '.join(w)} ORDER BY {sort}, p.id""", a)
    for r in rows:
        r["cover"] = _cover(r.pop("cover_id"))
        r["projects"] = [int(x) for x in r["projects"].split(",")] if r["projects"] else []
    return {"items": rows,
            "typologies": [r["v"] for r in db.q("SELECT DISTINCT typology AS v FROM precedents WHERE typology!='' ORDER BY 1")],
            "climates": [r["v"] for r in db.q("SELECT DISTINCT climate AS v FROM precedents WHERE climate!='' ORDER BY 1")]}


@route("POST", "/api/precedents")
def precedents_create(req):
    name = (req.body.get("name") or "").strip()
    if not name:
        raise HttpError(400, "A precedent needs a project name")
    t = db.now()
    d = {k: (req.body.get(k) or "").strip() for k in INFO}
    d.update(name=name, created_at=t, updated_at=t)
    d.update(_coords(req.body))
    d.update(_dates(req.body))
    if not (d.get("lat") is not None and d.get("lng") is not None):
        d["coord_verified"] = 0
    tid = req.body.get("template_id")
    if tid is None:  # default: the first template, so that a new sheet is not empty
        tid = db.val("SELECT id FROM pr_templates ORDER BY id LIMIT 1")
    d["template_id"] = tid or None
    pid = db.insert("precedents", d)
    if req.body.get("projects"):
        set_links("precedent_projects", "precedent_id", pid, "project_id", req.body["projects"])
    if req.body.get("collection_id"):
        _collection_add(req.body["collection_id"], [pid])
    return _precedent(pid)


@route("GET", "/api/precedents/(?P<id>\\d+)")
def precedents_get(req):
    return _precedent(req.params["id"])


@route("PATCH", "/api/precedents/(?P<id>\\d+)")
def precedents_patch(req):
    pid, b = req.params["id"], req.body
    old = need(db.one("SELECT * FROM precedents WHERE id=?", (pid,)), "Precedent")
    ch = {k: (b[k] or "") for k in INFO if k in b}
    if "name" in ch and not ch["name"].strip():
        raise HttpError(400, "A precedent needs a project name")
    for k in ("template_id", "cover_image_id"):
        if k in b:
            ch[k] = b[k] or None
    ch.update(_coords(b))
    ch.update(_dates(b, old))
    # Coordinates that were ticked as checked are unchecked again when the position, its precision or its source changes.
    moved = [k for k in ("lat", "lng", "coord_precision", "coord_source") if k in ch and ch[k] != old[k]]
    reset = ""
    if moved and old["coord_verified"]:
        ch["coord_verified"] = 0
        reset = "The coordinates or their source changed, so they are no longer marked as checked. Check them and tick them again."
        integrity.unverified("precedent", pid, old["name"] + ": coordinates", "The coordinates, their precision or their source were changed.", f"precedents/{pid}")
    lat, lng = ch.get("lat", old["lat"]), ch.get("lng", old["lng"])
    if lat is None or lng is None:
        ch["coord_verified"] = 0                      # nothing to check without a position
    ch["updated_at"] = db.now()
    db.update("precedents", pid, ch)
    if "projects" in b:
        set_links("precedent_projects", "precedent_id", pid, "project_id", b["projects"])
    return _with_reset(_precedent(pid), reset)


@route("DELETE", "/api/precedents/(?P<id>\\d+)")
def precedents_delete(req):
    """Deletes the precedent record with its answers, source links and uploaded pictures.
    Library documents, saved quotations and files on disk are not touched."""
    db.run("DELETE FROM precedents WHERE id=?", (req.params["id"],))


@route("PUT", "/api/precedents/(?P<id>\\d+)/answers/(?P<fid>\\d+)")
def answers_put(req):
    pid, fid, b = req.params["id"], req.params["fid"], req.body
    need(db.one("SELECT id FROM precedents WHERE id=?", (pid,)), "Precedent")
    need(db.one("SELECT id FROM pr_fields WHERE id=?", (fid,)), "Field")
    old = db.one("SELECT * FROM pr_answers WHERE precedent_id=? AND field_id=?", (pid, fid)) or {"value": "", "status": "unverified"}
    value = b["value"] if "value" in b else old["value"]
    status = b["status"] if b.get("status") in STATUS else old["status"]
    value = "" if value is None else str(value)
    reset = ""
    if value != old["value"] and old["status"] == "verified":
        # The answer that was checked against sources is not this answer any more.
        status = "unverified"
        reset = "The answer changed, so it is no longer marked as verified against sources. Check it and mark it again."
        integrity.unverified("answer", f"{pid}:{fid}", _answer_label(pid, fid), "The answer text was changed.", f"precedents/{pid}")
    if value != old["value"]:
        integrity.linked_text_changed("answer", pid, fid, "A precedent answer that serves as evidence was rewritten.")
    t = db.now()
    db.run("""INSERT INTO pr_answers(precedent_id, field_id, value, status, updated_at) VALUES(?,?,?,?,?)
        ON CONFLICT(precedent_id, field_id) DO UPDATE SET value=excluded.value, status=excluded.status,
        updated_at=excluded.updated_at""", (pid, fid, value, status, t))
    db.update("precedents", pid, {"updated_at": t})
    out = {"value": value, "status": status, "updated_at": t}
    if reset:
        out["verification_reset"] = reset
    return out


def _answer_label(pid, fid):
    return "%s: %s" % (db.val("SELECT name FROM precedents WHERE id=?", (pid,)) or "Precedent",
                       db.val("SELECT label FROM pr_fields WHERE id=?", (fid,)) or "field")


def _evidence_changed(pid, fid, reason):
    """Evidence of an answer was added, changed or removed: an answer marked 'verified against sources' was
    verified against other evidence than it has now. Returns a sentence for the interface, or ''."""
    if not fid:
        return ""
    a = db.one("SELECT status FROM pr_answers WHERE precedent_id=? AND field_id=?", (pid, fid))
    if not a or a["status"] != "verified":
        return ""
    db.run("UPDATE pr_answers SET status='unverified' WHERE precedent_id=? AND field_id=?", (pid, fid))
    integrity.unverified("answer", f"{pid}:{fid}", _answer_label(pid, fid), reason, f"precedents/{pid}")
    return "The evidence of this answer changed, so the answer is no longer marked as verified against sources. Check it and mark it again."


def _with_reset(obj, *msgs):
    msg = " ".join(dict.fromkeys(m for m in msgs if m))
    if msg:
        obj["verification_reset"] = msg
    return obj


# ------------------------------------------------------------------ images

def _decode_data_url(url):
    m = re.match(r"^data:(image/(?:png|jpeg|webp|gif));base64,(.+)$", url or "", re.S)
    if not m:
        raise HttpError(400, "The picture must be a PNG, JPEG, WebP or GIF image")
    try:
        raw = base64.b64decode(m.group(2), validate=False)
    except Exception:
        raise HttpError(400, "The picture data could not be read")
    if len(raw) > MAX_UPLOAD:
        raise HttpError(400, "The picture is larger than 12 MB")
    return m.group(1), raw


@route("POST", "/api/precedents/(?P<id>\\d+)/images")
def images_create(req):
    pid, b = req.params["id"], req.body
    need(db.one("SELECT id FROM precedents WHERE id=?", (pid,)), "Precedent")
    d = {"precedent_id": pid, "kind": b.get("kind") if b.get("kind") in IMAGE_KINDS else "photo",
         "caption": b.get("caption", ""), "credit": b.get("credit", ""), "created_at": db.now(),
         "sort": db.val("SELECT COALESCE(MAX(sort),-1)+1 FROM pr_images WHERE precedent_id=?", (pid,))}
    if b.get("annotation_id"):
        a = need(db.one("SELECT id, image FROM annotations WHERE id=?", (b["annotation_id"],)), "Captured region")
        if not a["image"]:
            raise HttpError(400, "This annotation has no captured picture")
        d["annotation_id"] = a["id"]
    elif b.get("doc_id"):
        need(db.one("SELECT id FROM documents WHERE id=?", (b["doc_id"],)), "Document")
        d["doc_id"] = b["doc_id"]
    elif b.get("data"):
        d["mime"], d["data"] = _decode_data_url(b["data"])
    else:
        raise HttpError(400, "Choose a library image, a captured region, or a picture file")
    iid = db.insert("pr_images", d)
    db.update("precedents", pid, {"updated_at": db.now()})
    return next(i for i in _images(pid) if i["id"] == iid)


@route("PATCH", "/api/precedent-images/(?P<id>\\d+)")
def images_patch(req):
    r = need(db.one("SELECT id, precedent_id FROM pr_images WHERE id=?", (req.params["id"],)), "Image")
    ch = {k: req.body[k] for k in ("caption", "credit", "sort") if k in req.body}
    if req.body.get("kind") in IMAGE_KINDS:
        ch["kind"] = req.body["kind"]
    db.update("pr_images", r["id"], ch)
    return next(i for i in _images(r["precedent_id"]) if i["id"] == r["id"])


@route("DELETE", "/api/precedent-images/(?P<id>\\d+)")
def images_delete(req):
    """Removes the picture from the precedent. A linked library file or captured region itself is kept."""
    db.run("DELETE FROM pr_images WHERE id=?", (req.params["id"],))


@route("GET", "/api/precedent-images/(?P<id>\\d+)/file")
def images_file(req):
    r = need(db.one("SELECT * FROM pr_images WHERE id=?", (req.params["id"],)), "Image")
    mime, raw = r["mime"], r["data"]
    if r["annotation_id"]:
        url = db.val("SELECT image FROM annotations WHERE id=?", (r["annotation_id"],))
        if not url:
            raise HttpError(404, "The captured region no longer exists")
        mime, raw = _decode_data_url(url)
    if raw is None:
        raise HttpError(404, "No picture data")
    return Response(bytes(raw), ctype=mime or "application/octet-stream",
                    headers={"Cache-Control": "private, max-age=86400", "Content-Security-Policy": "sandbox"})


# ------------------------------------------------------------------ sources (evidence)

@route("POST", "/api/precedents/(?P<id>\\d+)/sources")
def sources_create(req):
    pid, b = req.params["id"], req.body
    need(db.one("SELECT id FROM precedents WHERE id=?", (pid,)), "Precedent")
    d = {"precedent_id": pid, "field_id": b.get("field_id") or None, "pages": (b.get("pages") or "").strip(),
         "note": b.get("note", ""), "created_at": db.now()}
    if b.get("annotation_id"):
        a = need(db.one("SELECT id, doc_id FROM annotations WHERE id=?", (b["annotation_id"],)), "Quotation")
        d["annotation_id"], d["doc_id"] = a["id"], a["doc_id"]
    elif b.get("doc_id"):
        need(db.one("SELECT id FROM documents WHERE id=?", (b["doc_id"],)), "Document")
        d["doc_id"] = b["doc_id"]
    else:
        raise HttpError(400, "Choose a document from the library or a saved quotation")
    sid = db.insert("pr_sources", d)
    db.update("precedents", pid, {"updated_at": db.now()})
    reset = _evidence_changed(pid, d["field_id"], "Evidence was added to the answer.")
    return _with_reset(next(s for s in _sources(pid) if s["id"] == sid), reset)


@route("PATCH", "/api/precedent-sources/(?P<id>\\d+)")
def sources_patch(req):
    r = need(db.one("SELECT * FROM pr_sources WHERE id=?", (req.params["id"],)), "Source link")
    ch = {k: req.body[k] for k in ("pages", "note") if k in req.body}
    if "pages" in ch:
        ch["pages"] = (ch["pages"] or "").strip()
    if "field_id" in req.body:
        ch["field_id"] = req.body["field_id"] or None
    db.update("pr_sources", r["id"], ch)
    resets = []
    if "pages" in ch and ch["pages"] != r["pages"]:
        resets.append(_evidence_changed(r["precedent_id"], r["field_id"], "The page reference of the evidence was changed."))
    if "field_id" in ch and ch["field_id"] != r["field_id"]:
        resets.append(_evidence_changed(r["precedent_id"], r["field_id"], "Evidence was moved away from the answer."))
        resets.append(_evidence_changed(r["precedent_id"], ch["field_id"], "Evidence was added to the answer."))
    return _with_reset(next(s for s in _sources(r["precedent_id"]) if s["id"] == r["id"]), *resets)


@route("DELETE", "/api/precedent-sources/(?P<id>\\d+)")
def sources_delete(req):
    r = db.one("SELECT * FROM pr_sources WHERE id=?", (req.params["id"],))
    db.run("DELETE FROM pr_sources WHERE id=?", (req.params["id"],))
    return _with_reset({"ok": True}, _evidence_changed(r["precedent_id"], r["field_id"], "Evidence was removed from the answer.") if r else "")


# ------------------------------------------------------------------ collections, questionnaire matrix, comparison

def _collection_add(cid, pids):
    nxt = db.val("SELECT COALESCE(MAX(sort),-1)+1 FROM pr_collection_items WHERE collection_id=?", (cid,))
    for i, pid in enumerate(pids):
        db.run("INSERT OR IGNORE INTO pr_collection_items(collection_id, precedent_id, sort) VALUES(?,?,?)", (cid, pid, nxt + i))


def matrix(precedent_ids, fields):
    """Answers of several precedents to the same fields: the data behind comparison and questionnaire views."""
    if not precedent_ids:
        return {"fields": fields, "precedents": [], "answers": {}, "evidence": {}}
    marks = ",".join("?" * len(precedent_ids))
    rows = {r["id"]: r for r in db.q(f"""SELECT p.id, p.name, p.architect, p.location, p.year, p.typology, p.climate,
        p.context, p.description, p.lat, p.lng, p.year_start, p.year_end, p.ongoing, p.date_note, p.location_type,
        p.coord_precision, p.coord_source, p.coord_verified, {_cover_sql()} AS cover_id FROM precedents p WHERE p.id IN ({marks})""", precedent_ids)}
    precedents = []
    for pid in precedent_ids:
        if pid in rows:
            r = rows[pid]
            r["cover"] = _cover(r.pop("cover_id"))
            precedents.append(r)
    answers = {f"{a['precedent_id']}:{a['field_id']}": {"value": a["value"], "status": a["status"]}
               for a in db.q(f"SELECT * FROM pr_answers WHERE precedent_id IN ({marks})", precedent_ids)}
    evidence = {f"{e['precedent_id']}:{e['field_id']}": e["n"] for e in db.q(
        f"""SELECT precedent_id, field_id, COUNT(*) AS n FROM pr_sources WHERE field_id IS NOT NULL
        AND precedent_id IN ({marks}) GROUP BY precedent_id, field_id""", precedent_ids)}
    # The evidence itself, so that a comparison can show what an answer rests on without leaving the table.
    items = {}
    for s in db.q(f"""SELECT {SRC_COLS} FROM pr_sources s LEFT JOIN annotations a ON a.id=s.annotation_id
            LEFT JOIN documents d ON d.id=COALESCE(s.doc_id, a.doc_id) LEFT JOIN pr_fields f ON f.id=s.field_id
            WHERE s.field_id IS NOT NULL AND s.precedent_id IN ({marks}) ORDER BY s.id""", precedent_ids):
        items.setdefault(f"{s['precedent_id']}:{s['field_id']}", []).append(_evidence_brief(s))
    return {"fields": fields, "precedents": precedents, "answers": answers, "evidence": evidence, "evidence_items": items}


def _evidence_brief(s):
    """One piece of evidence in short: who, where, and the wording when a saved quotation is linked."""
    who = exports.cite({"authors": s["doc_authors"], "year": s["doc_year"]}) if (s["doc_authors"] or s["doc_year"]) else (s["doc_title"] or "Source no longer in the library")
    if s["annotation_id"] and s["page_index"] is not None:
        where = exports.page_ref(s)
    elif s["pages"]:
        where = f"pages as entered by me: {s['pages']}"
    else:
        where = "no page given"
    return {"id": s["id"], "doc_id": s["doc_id"], "annotation_id": s["annotation_id"], "page_index": s["page_index"],
            "who": who, "title": s["doc_title"] or "", "where": where, "quote": s["quote"] or "", "note": s["note"] or "",
            "printed_verified": bool(s["printed_verified"]) if s["annotation_id"] else None}


def _collection(cid):
    c = need(db.one("""SELECT c.*, t.name AS template_name, pj.name AS project_name FROM pr_collections c
        LEFT JOIN pr_templates t ON t.id=c.template_id LEFT JOIN projects pj ON pj.id=c.project_id WHERE c.id=?""", (cid,)),
             "Collection")
    ids = [r["precedent_id"] for r in db.q(
        """SELECT ci.precedent_id FROM pr_collection_items ci JOIN precedents p ON p.id=ci.precedent_id
        WHERE ci.collection_id=? ORDER BY ci.sort, p.name COLLATE NOCASE""", (cid,))]
    c["matrix"] = matrix(ids, fields_of_template(c["template_id"]) if c["template_id"] else [])
    total = len(ids) * len(c["matrix"]["fields"])
    done = sum(1 for p in ids for f in c["matrix"]["fields"]
               if (c["matrix"]["answers"].get(f"{p}:{f['id']}") or {}).get("value"))
    c["progress"] = {"answered": done, "total": total}
    return c


@route("GET", "/api/precedent-collections")
def collections_list(req):
    return db.q("""SELECT c.*, t.name AS template_name, pj.name AS project_name,
        (SELECT COUNT(*) FROM pr_collection_items i WHERE i.collection_id=c.id) AS n_precedents,
        (SELECT COUNT(*) FROM pr_template_fields f WHERE f.template_id=c.template_id) AS n_questions
        FROM pr_collections c LEFT JOIN pr_templates t ON t.id=c.template_id LEFT JOIN projects pj ON pj.id=c.project_id
        ORDER BY c.name COLLATE NOCASE""")


@route("POST", "/api/precedent-collections")
def collections_create(req):
    name = (req.body.get("name") or "").strip()
    if not name:
        raise HttpError(400, "A collection needs a name")
    t = db.now()
    cid = db.insert("pr_collections", {"name": name, "description": req.body.get("description", ""),
                                       "project_id": req.body.get("project_id") or None,
                                       "template_id": req.body.get("template_id") or None,
                                       "created_at": t, "updated_at": t})
    if req.body.get("precedents"):
        _collection_add(cid, [int(x) for x in req.body["precedents"]])
    return _collection(cid)


@route("GET", "/api/precedent-collections/(?P<id>\\d+)")
def collections_get(req):
    return _collection(req.params["id"])


@route("PATCH", "/api/precedent-collections/(?P<id>\\d+)")
def collections_patch(req):
    cid, b = req.params["id"], req.body
    need(db.one("SELECT id FROM pr_collections WHERE id=?", (cid,)), "Collection")
    ch = {k: b[k] for k in ("name", "description") if k in b}
    if "name" in ch and not ch["name"].strip():
        raise HttpError(400, "A collection needs a name")
    for k in ("project_id", "template_id"):
        if k in b:
            ch[k] = b[k] or None
    ch["updated_at"] = db.now()
    db.update("pr_collections", cid, ch)
    if b.get("add"):
        _collection_add(cid, [int(x) for x in b["add"]])
    for pid in b.get("remove") or []:
        db.run("DELETE FROM pr_collection_items WHERE collection_id=? AND precedent_id=?", (cid, pid))
    if "order" in b:
        for i, pid in enumerate(b["order"]):
            db.run("UPDATE pr_collection_items SET sort=? WHERE collection_id=? AND precedent_id=?", (i, cid, pid))
    return _collection(cid)


@route("DELETE", "/api/precedent-collections/(?P<id>\\d+)")
def collections_delete(req):
    """Removes the grouping only. Precedents and their answers stay."""
    db.run("DELETE FROM pr_collections WHERE id=?", (req.params["id"],))


@route("GET", "/api/precedents/compare")
def compare(req):
    ids = _ids(req.query.get("ids"))
    if req.query.get("template"):
        fields = fields_of_template(req.query["template"])
    elif ids:  # every field that at least one of the chosen precedents has answered
        marks = ",".join("?" * len(ids))
        fields = [_field(r) for r in db.q(f"""SELECT DISTINCT f.* FROM pr_fields f JOIN pr_answers a ON a.field_id=f.id
            WHERE a.value!='' AND a.precedent_id IN ({marks}) ORDER BY f.id""", ids)]
    else:
        fields = []
    return matrix(ids, fields)


# ------------------------------------------------------------------ export (CSV and Markdown)

def _source_text(s):
    """One evidence line. Page numbers come from the saved quotation or from what the user typed; never guessed."""
    who = exports.cite({"authors": s["doc_authors"], "year": s["doc_year"]}) if s["doc_title"] else "Source no longer in the library"
    parts = [f"{who}. {s['doc_title'] or ''}".strip()]
    if s["annotation_id"] and s["page_index"] is not None:
        parts.append(exports.page_ref(s))
    elif s["pages"]:
        parts.append(f"pages as entered by me: {s['pages']}")
    line = ", ".join(parts)
    if s["quote"]:
        line = f"\"{s['quote']}\" ({line})"
    if s["note"]:
        line += f". Note: {s['note']}"
    return line


def coord_text(p):
    if p.get("lat") is None or p.get("lng") is None:
        return ""
    num = lambda v: f"{v:.6f}".rstrip("0").rstrip(".")
    return f"{num(p['lat'])}, {num(p['lng'])}"


def coord_facts(p):
    """What is known about the coordinates besides the numbers: how exact, from where, checked or not."""
    if not coord_text(p):
        return ""
    parts = [COORD_PRECISION[p["coord_precision"]] if p.get("coord_precision") else "precision not stated",
             f"source: {p['coord_source']}" if p.get("coord_source") else "source not stated",
             "checked by me against that source" if p.get("coord_verified") else "not checked"]
    return "; ".join(parts)


def place_lines(p):
    """[label, value] rows on period and place that go into every export of a precedent."""
    out = []
    if period_text(p):
        out.append(["Period (entered by me)", period_text(p)])
    if p.get("location_type"):
        out.append(["Kind of location", LOCATION_TYPES[p["location_type"]]])
    if coord_text(p):
        out.append(["Coordinates (entered by me)", coord_text(p)])
        out.append(["About the coordinates", coord_facts(p)])
    return out


def _md_precedent(p, fields=None):
    out = [f"## {p['name']}", ""]
    for k in INFO[1:]:
        if p[k]:
            out.append(f"- **{INFO_LABEL[k]}:** {p[k]}" if k != "description" else f"\n{p[k]}")
    if p.get("lat") is not None and p.get("lng") is not None:
        out.insert(2, f"- **Coordinates (entered by me):** {coord_text(p)}")
        out.insert(3, f"- **About the coordinates:** {coord_facts(p)}")
    if p.get("location_type"):
        out.insert(2, f"- **Kind of location:** {LOCATION_TYPES[p['location_type']]}")
    if period_text(p):
        out.insert(2, f"- **Period (entered by me):** {period_text(p)}")
    out.append("")
    groups = p["field_groups"] if fields is None else [{"name": "Analysis", "fields": fields}]
    by_field = {}
    for s in p["sources"]:
        by_field.setdefault(s["field_id"], []).append(s)
    shown = set()
    for g in groups:
        answered = [f for f in g["fields"] if f["id"] not in shown and
                    ((p["answers"].get(str(f["id"])) or {}).get("value") or by_field.get(f["id"]))]
        shown.update(f["id"] for f in answered)
        if not answered:
            continue
        out += [f"### {g['name']}", ""]
        for f in answered:
            a = p["answers"].get(str(f["id"])) or {"value": "", "status": "unverified"}
            out += [f"**{f['label']}** [{STATUS_LABEL[a['status']]}]", a["value"] or "(no answer)", ""]
            for s in by_field.get(f["id"], []):
                out.append(f"- Evidence: {_source_text(s)}")
            if by_field.get(f["id"]):
                out.append("")
    general = by_field.get(None, [])
    if general:
        out += ["### Sources", ""] + [f"- {_source_text(s)}" for s in general] + [""]
    if p["images"]:
        out += ["### Documentation", ""]
        for i in p["images"]:
            src = i["credit"] or (exports.cite({"authors": i["doc_authors"], "year": i["doc_year"]}) + ", " + (i["doc_title"] or "")
                                  if i["doc_title"] else "source not recorded")
            if i["annotation_id"] and i["page_index"] is not None:
                src += ", " + exports.page_ref(i)
            out.append(f"- {i['kind'].capitalize()}: {i['caption'] or '(no caption)'} [image source: {src}]")
        out.append("")
    return "\n".join(out)


def _image_source(i):
    src = i["credit"] or (exports.cite({"authors": i["doc_authors"], "year": i["doc_year"]}) + ", " + (i["doc_title"] or "")
                          if i["doc_title"] else "source not recorded")
    if i["annotation_id"] and i["page_index"] is not None:
        src += ", " + exports.page_ref(i)
    return src


def _docx_precedent(d, p, fields=None):
    """One precedent sheet in a Word document. Same content and labels as the Markdown export."""
    d.heading(p["name"], 2)
    info = [[INFO_LABEL[k], p[k]] for k in INFO[1:] if p[k] and k != "description"]
    if coord_text(p):
        info.append(["Coordinates (entered by me)", coord_text(p)])
        info.append(["About the coordinates", coord_facts(p)])
    if p.get("location_type"):
        info.append(["Kind of location", LOCATION_TYPES[p["location_type"]]])
    if period_text(p):
        info.append(["Period (entered by me)", period_text(p)])
    if info:
        d.table(None, [[[(a, {"bold": True})], b] for a, b in info], widths=[2, 5])
    if p["description"]:
        d.para(p["description"])
    groups = p["field_groups"] if fields is None else [{"name": "Analysis", "fields": fields}]
    by_field = {}
    for s in p["sources"]:
        by_field.setdefault(s["field_id"], []).append(s)
    shown = set()
    for g in groups:
        answered = [f for f in g["fields"] if f["id"] not in shown and
                    ((p["answers"].get(str(f["id"])) or {}).get("value") or by_field.get(f["id"]))]
        shown.update(f["id"] for f in answered)
        if not answered:
            continue
        d.heading(g["name"], 3)
        for f in answered:
            a = p["answers"].get(str(f["id"])) or {"value": "", "status": "unverified"}
            d.para([(f["label"], {"bold": True}), (f"  [{STATUS_LABEL[a['status']]}]", {"size": 17, "color": "555555"})])
            d.para(a["value"] or "(no answer)")
            for s in by_field.get(f["id"], []):
                d.bullet("Evidence: " + _source_text(s))
    if by_field.get(None):
        d.heading("Sources", 3)
        for s in by_field[None]:
            d.bullet(_source_text(s))
    if p["images"]:
        d.heading("Documentation", 3)
        d.note("Pictures are listed here with caption and source. The pictures themselves are not part of this file.")
        for i in p["images"]:
            d.bullet(f"{i['kind'].capitalize()}: {i['caption'] or '(no caption)'} [image source: {_image_source(i)}]")


def _export_set(req):
    """(title, precedent ids, fields or None) for the export, from ?collection=, ?ids= (+ ?template=) or everything."""
    qs = req.query
    if qs.get("collection"):
        c = _collection(qs["collection"])
        return c["name"], [p["id"] for p in c["matrix"]["precedents"]], c["matrix"]["fields"]
    ids = _ids(qs.get("ids")) or [r["id"] for r in db.q("SELECT id FROM precedents ORDER BY name COLLATE NOCASE")]
    fields = fields_of_template(qs["template"]) if qs.get("template") else None
    return "Architectural precedents", ids, fields


@route("GET", "/api/export/precedents")
def export_precedents(req):
    title, ids, fields = _export_set(req)
    fmt = req.query.get("format", "md")
    if fields is None:  # all fields that carry an answer in this set, in creation order
        marks = ",".join("?" * len(ids)) or "NULL"
        mfields = [_field(r) for r in db.q(f"""SELECT DISTINCT f.* FROM pr_fields f JOIN pr_answers a ON a.field_id=f.id
            WHERE a.value!='' AND a.precedent_id IN ({marks}) ORDER BY f.id""", ids)]
    else:
        mfields = fields
    m = matrix(ids, mfields)
    if fmt == "docx":
        wide = bool(req.query.get("matrix") and mfields and m["precedents"])
        d = docx.Document(title, landscape=wide)
        d.heading(title, 1)
        d.note("Exported from Research Workspace. Answers are labelled: [unverified], [my analysis] or "
               "[verified against sources]. Page numbers come from saved quotations or were entered by me; "
               "'printed p.' is reliable only when marked verified.")
        if wide:
            d.heading("Comparative matrix", 2)
            rows = []
            for f in mfields:
                row = [[(f["label"], {"bold": True})]]
                for p in m["precedents"]:
                    a = m["answers"].get(f"{p['id']}:{f['id']}") or {}
                    row.append([a["value"], (f"\n[{STATUS_LABEL[a['status']]}]", {"size": 14, "color": "555555"})] if a.get("value") else "")
                rows.append(row)
            d.table(["Question"] + [p["name"] for p in m["precedents"]], rows, widths=[2.2] + [3] * len(m["precedents"]),
                    size=16 if len(m["precedents"]) > 4 else 18)
        for pid in ids:
            _docx_precedent(d, _precedent(pid), fields)
        return docx.response(d, "precedents.docx")
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        head = [INFO_LABEL[k] for k in INFO] + ["Latitude (entered by me)", "Longitude (entered by me)",
                                                 "Coordinates: precision", "Coordinates: source", "Coordinates: checked by me",
                                                 "Kind of location", "First year (entered by me)", "Last year (entered by me)", "Ongoing", "What the years mean"]
        for f in mfields:
            head += [f["label"], f["label"] + " (status)", f["label"] + " (evidence)"]
        w.writerow(head)
        for p in m["precedents"]:
            has = p["lat"] is not None and p["lng"] is not None
            row = [p[k] for k in INFO] + ["" if p["lat"] is None else p["lat"], "" if p["lng"] is None else p["lng"],
                                          COORD_PRECISION.get(p["coord_precision"], "") if has else "", p["coord_source"] if has else "",
                                          ("yes" if p["coord_verified"] else "no") if has else "", LOCATION_TYPES.get(p["location_type"], ""),
                                          "" if p["year_start"] is None else p["year_start"], "" if p["year_end"] is None else p["year_end"],
                                          "yes" if p["ongoing"] else "", p["date_note"]]
            for f in mfields:
                key = f"{p['id']}:{f['id']}"
                a = m["answers"].get(key) or {"value": "", "status": ""}
                ev = m["evidence_items"].get(key, [])
                row += [a["value"], STATUS_LABEL.get(a["status"], "") if a["value"] else "",
                        "\n".join(('"%s" ' % e["quote"] if e["quote"] else "") + f"({e['who']}, {e['where']})" for e in ev)]
            w.writerow(row)
        body, name, ctype = "\ufeff" + buf.getvalue(), "precedents.csv", "text/csv; charset=utf-8"
    else:
        out = [f"# {title}", "",
               "Exported from Research Workspace. Answers are labelled: [unverified], [my analysis] or "
               "[verified against sources]. Page numbers come from saved quotations or were entered by me; "
               "'printed p.' is reliable only when marked verified.", ""]
        if req.query.get("matrix") and mfields and m["precedents"]:
            cell = lambda s: (s or "").replace("|", "\\|").replace("\n", " ")
            out += ["## Comparative matrix", "", "| Question | " + " | ".join(cell(p["name"]) for p in m["precedents"]) + " |",
                    "|" + " --- |" * (len(m["precedents"]) + 1)]
            def mcell(p, f):
                a = m["answers"].get(f"{p['id']}:{f['id']}") or {}
                if not a.get("value"):
                    return ""
                n = m["evidence"].get(f"{p['id']}:{f['id']}", 0)
                return cell(a["value"]) + f" [{STATUS_LABEL[a['status']]}; {n} evidence]"
            last = None
            for f in mfields:
                if (f.get("grp") or "") != (last or "") and f.get("grp"):
                    out.append(f"| **{cell(f['grp'])}** |" + " |" * len(m["precedents"]))
                last = f.get("grp") or ""
                out.append(f"| {cell(f['label'])} | " + " | ".join(mcell(p, f) for p in m["precedents"]) + " |")
            out.append("")
        for pid in ids:
            out.append(_md_precedent(_precedent(pid), fields))
        body, name, ctype = "\n".join(out), "precedents.md", "text/markdown; charset=utf-8"
    if req.query.get("download"):
        return Response(body.encode("utf-8"), ctype=ctype, headers={"Content-Disposition": f'attachment; filename="{name}"'})
    return {"text": body}
