"""Reading lists: what to read, which chapter and pages, why, with what priority, and how far it has got.

Page ranges are typed by the user and stay 'unverified' until ticked. Reading times are the user's own estimates.
"""
import csv
import html
import io

from . import db, docx, integrity
from .api import need
from .web import HttpError, Response, route

STATUS = ["to_read", "reading", "completed", "revisit"]
STATUS_LABEL = {"to_read": "To read", "reading": "Currently reading", "completed": "Completed", "revisit": "Revisit later"}
PRIORITY_LABEL = {1: "High", 2: "Normal", 3: "Low"}


def _items(lid):
    rows = db.q("""SELECT i.*, d.title AS doc_title, d.authors AS doc_authors, d.year AS doc_year, d.status AS doc_status,
        d.filename AS doc_filename, d.ext AS doc_ext, d.page_count AS doc_pages FROM reading_items i
        LEFT JOIN documents d ON d.id=i.doc_id WHERE i.list_id=? ORDER BY i.sort, i.id""", (lid,))
    for r in rows:
        r["shown_title"] = (r["doc_title"] or r["doc_filename"]) if r["doc_id"] else r["title"]
        r["shown_author"] = r["doc_authors"] if r["doc_id"] else r["author"]
    return rows


def _list(lid):
    l = need(db.one("""SELECT l.*, p.name AS project_name FROM reading_lists l LEFT JOIN projects p ON p.id=l.project_id
        WHERE l.id=?""", (lid,)), "Reading list")
    l["items"] = _items(lid)
    return l


@route("GET", "/api/reading-lists")
def lists(req):
    w, a = "", []
    if req.query.get("project"):
        w, a = "WHERE l.project_id=?", [req.query["project"]]
    return db.q(f"""SELECT l.*, p.name AS project_name,
        (SELECT COUNT(*) FROM reading_items i WHERE i.list_id=l.id) AS n_items,
        (SELECT COUNT(*) FROM reading_items i WHERE i.list_id=l.id AND i.status='completed') AS n_done,
        (SELECT COALESCE(SUM(est_minutes),0) FROM reading_items i WHERE i.list_id=l.id AND i.status!='completed') AS minutes_left
        FROM reading_lists l LEFT JOIN projects p ON p.id=l.project_id {w} ORDER BY l.updated_at DESC""", a)


@route("POST", "/api/reading-lists")
def lists_create(req):
    name = (req.body.get("name") or "").strip()
    if not name:
        raise HttpError(400, "A reading list needs a name")
    t = db.now()
    lid = db.insert("reading_lists", {"name": name, "description": req.body.get("description", ""),
                                      "project_id": req.body.get("project_id") or None, "created_at": t, "updated_at": t})
    return _list(lid)


@route("GET", "/api/reading-lists/(?P<id>\\d+)")
def lists_get(req):
    return _list(req.params["id"])


@route("PATCH", "/api/reading-lists/(?P<id>\\d+)")
def lists_patch(req):
    lid, b = req.params["id"], req.body
    need(db.one("SELECT id FROM reading_lists WHERE id=?", (lid,)), "Reading list")
    ch = {k: b[k] for k in ("name", "description") if k in b}
    if "name" in ch and not ch["name"].strip():
        raise HttpError(400, "A reading list needs a name")
    if "project_id" in b:
        ch["project_id"] = b["project_id"] or None
    ch["updated_at"] = db.now()
    db.update("reading_lists", lid, ch)
    if b.get("order"):
        first = [int(x) for x in b["order"]]
        rest = [r["id"] for r in db.q("SELECT id FROM reading_items WHERE list_id=? ORDER BY sort, id", (lid,)) if r["id"] not in first]
        for i, x in enumerate(first + rest):
            db.run("UPDATE reading_items SET sort=? WHERE id=? AND list_id=?", (i, x, lid))
    return _list(lid)


@route("DELETE", "/api/reading-lists/(?P<id>\\d+)")
def lists_delete(req):
    """Deletes the list and its items. Documents are not touched."""
    db.run("DELETE FROM reading_lists WHERE id=?", (req.params["id"],))


def _item_data(b):
    d = {}
    for k in ("title", "author", "chapter", "pages", "reason", "notes"):
        if k in b:
            d[k] = (b[k] or "").strip() if k != "notes" else (b[k] or "")
    if "priority" in b:
        d["priority"] = int(b["priority"]) if int(b["priority"]) in (1, 2, 3) else 2
    if "status" in b:
        if b["status"] not in STATUS:
            raise HttpError(400, "Unknown reading status")
        d["status"] = b["status"]
    if "est_minutes" in b:
        try:
            d["est_minutes"] = max(0, int(b["est_minutes"])) if b["est_minutes"] not in (None, "") else None
        except (TypeError, ValueError):
            raise HttpError(400, "Reading time must be a number of minutes")
    if "pages_verified" in b:
        d["pages_verified"] = 1 if b["pages_verified"] else 0
    return d


@route("POST", "/api/reading-lists/(?P<id>\\d+)/items")
def items_create(req):
    """Adds library documents (doc_ids) or one item typed by hand (title)."""
    lid, b = req.params["id"], req.body
    need(db.one("SELECT id FROM reading_lists WHERE id=?", (lid,)), "Reading list")
    t = db.now()
    nxt = db.val("SELECT COALESCE(MAX(sort),-1)+1 FROM reading_items WHERE list_id=?", (lid,))
    base = _item_data(b)
    if b.get("doc_ids"):
        for i, did in enumerate(dict.fromkeys(int(x) for x in b["doc_ids"])):
            if db.one("SELECT id FROM documents WHERE id=?", (did,)):
                db.insert("reading_items", {**base, "list_id": lid, "doc_id": did, "sort": nxt + i, "added_at": t, "updated_at": t})
    else:
        if not base.get("title"):
            raise HttpError(400, "Give the item a title, or choose documents from the library")
        db.insert("reading_items", {**base, "list_id": lid, "sort": nxt, "added_at": t, "updated_at": t})
    db.update("reading_lists", lid, {"updated_at": t})
    return _list(lid)


@route("PATCH", "/api/reading-items/(?P<id>\\d+)")
def items_patch(req):
    it = need(db.one("SELECT * FROM reading_items WHERE id=?", (req.params["id"],)), "Item")
    ch = _item_data(req.body)
    if "doc_id" in req.body:
        ch["doc_id"] = req.body["doc_id"] or None
    # The range was checked against one source and one chapter. When the range, the chapter or the source
    # changes, an existing tick is dropped, whatever the request says; it can be ticked again afterwards.
    changed = [k for k in ("pages", "chapter", "doc_id", "title", "author") if k in ch and (ch[k] or "") != (it[k] or "")]
    reset = bool(changed and it["pages_verified"])
    if changed and "pages" in changed and "pages_verified" not in ch:
        ch["pages_verified"] = 0
    if reset:
        ch["pages_verified"] = 0
        integrity.unverified("reading_item", it["id"], it["title"] or it["chapter"] or "Reading list entry",
                             "The page range, chapter or source of the entry was changed.", f"reading/{it['list_id']}")
    if not (ch["pages"] if "pages" in ch else it["pages"]):
        ch["pages_verified"] = 0                      # nothing to verify without a range
    t = db.now()
    ch["updated_at"] = t
    db.update("reading_items", it["id"], ch)
    db.update("reading_lists", it["list_id"], {"updated_at": t})
    out = next(i for i in _items(it["list_id"]) if i["id"] == it["id"])
    if reset:
        out["verification_reset"] = "The entry changed, so its page range is unverified again. Check it against the source and tick it."
    return out


@route("DELETE", "/api/reading-items/(?P<id>\\d+)")
def items_delete(req):
    db.run("DELETE FROM reading_items WHERE id=?", (req.params["id"],))


def _minutes(n):
    if not n:
        return ""
    return f"{n // 60} h {n % 60:02d} min" if n >= 60 else f"{n} min"


def export_text(l, fmt):
    items = l["items"]
    pages = lambda i: (i["pages"] + (" (verified)" if i["pages_verified"] else " (not verified)")) if i["pages"] else ""
    head = ["Priority", "Status", "Title", "Author", "Chapter", "Pages", "Reason for reading", "Estimated time", "Notes"]
    row = lambda i: [PRIORITY_LABEL[i["priority"]], STATUS_LABEL[i["status"]], i["shown_title"] or "", i["shown_author"] or "",
                     i["chapter"], pages(i), i["reason"], _minutes(i["est_minutes"]), i["notes"]]
    left = sum(i["est_minutes"] or 0 for i in items if i["status"] != "completed")
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(head)
        for i in items:
            w.writerow(row(i))
        return "﻿" + buf.getvalue()
    if fmt == "html":
        e = html.escape
        out = ["<!doctype html><html><head><meta charset='utf-8'><title>%s</title><style>body{font-family:Georgia,serif;margin:2em}"
               "table{border-collapse:collapse;font-size:10.5pt;width:100%%}th,td{border-bottom:1px solid #999;padding:5px 7px;"
               "vertical-align:top;text-align:left}th{font-family:Helvetica,Arial,sans-serif;font-size:9pt}"
               ".box{display:inline-block;width:11px;height:11px;border:1px solid #333}</style></head><body><h1>%s</h1>" % (e(l["name"]), e(l["name"]))]
        if l["description"]:
            out.append("<p>%s</p>" % e(l["description"]))
        out.append("<table><tr><th></th>%s</tr>" % "".join("<th>%s</th>" % h for h in head))
        for i in items:
            out.append("<tr><td><span class='box'></span></td>%s</tr>" % "".join("<td>%s</td>" % e(str(c)).replace("\n", "<br>") for c in row(i)))
        out.append("</table>")
        if left:
            out.append("<p>Estimated reading time still to do: %s</p>" % _minutes(left))
        out.append("</body></html>")
        return "\n".join(out)
    out = [f"# {l['name']}", ""]
    if l["description"]:
        out += [l["description"], ""]
    for n, i in enumerate(items, 1):
        mark = "x" if i["status"] == "completed" else " "
        line = f"{n}. [{mark}] **{i['shown_title'] or 'Untitled'}**"
        if i["shown_author"]:
            line += f", {i['shown_author']}"
        out.append(line)
        for label, v in (("Chapter", i["chapter"]), ("Pages", pages(i)), ("Reason", i["reason"]),
                         ("Priority", PRIORITY_LABEL[i["priority"]]), ("Status", STATUS_LABEL[i["status"]]),
                         ("Estimated time", _minutes(i["est_minutes"])), ("Notes", i["notes"])):
            if v:
                out.append(f"   - {label}: {v}")
    if left:
        out += ["", f"Estimated reading time still to do: {_minutes(left)}"]
    return "\n".join(out) + "\n"


def export_docx(l):
    items = l["items"]
    pages = lambda i: (i["pages"] + (" (verified)" if i["pages_verified"] else " (not verified)")) if i["pages"] else ""
    d = docx.Document(l["name"], landscape=True)
    d.heading(l["name"], 1)
    if l["description"]:
        d.para(l["description"])
    d.table(["Done", "Priority", "Status", "Title", "Author", "Chapter", "Pages", "Reason for reading", "Estimated time", "Notes"],
            [["\u2611" if i["status"] == "completed" else "\u2610", PRIORITY_LABEL[i["priority"]], STATUS_LABEL[i["status"]],
              i["shown_title"] or "", i["shown_author"] or "", i["chapter"], pages(i), i["reason"], _minutes(i["est_minutes"]),
              i["notes"]] for i in items], widths=[1, 1.5, 1.8, 4, 2.6, 2.2, 2, 3.5, 1.6, 3.5], size=17)
    left = sum(i["est_minutes"] or 0 for i in items if i["status"] != "completed")
    if left:
        d.para(f"Estimated reading time still to do: {_minutes(left)}")
    d.note("Page ranges were typed by me and are reliable only when marked verified.")
    return d


@route("GET", "/api/export/reading-list")
def export_list(req):
    l = _list(req.query.get("id"))
    fmt = req.query.get("format", "md")
    if fmt == "docx":
        return docx.response(export_docx(l), "reading-list.docx")
    if fmt not in ("md", "csv", "html"):
        raise HttpError(400, "Unknown format")
    body = export_text(l, fmt)
    if req.query.get("download"):
        ctype = {"md": "text/markdown; charset=utf-8", "csv": "text/csv; charset=utf-8", "html": "text/html; charset=utf-8"}[fmt]
        return Response(body.encode("utf-8"), ctype=ctype, headers={"Content-Disposition": f'attachment; filename="reading-list.{fmt}"'})
    return {"text": body}
