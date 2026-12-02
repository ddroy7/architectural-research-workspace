"""Literature review matrices. Rows are documents from the library, columns are chosen by the user.

Each cell records where its text comes from (my reading, wording from the source, or AI-generated) and can
carry saved quotations as evidence, which link back to the exact page. Nothing is filled in automatically.
"""
import csv
import html
import io
import re

from . import db, docx, exports, integrity
from .api import need
from .web import HttpError, Response, route

ORIGINS = ["mine", "source", "ai"]
ORIGIN_LABEL = {"mine": "my reading", "source": "wording from the source", "ai": "AI-generated"}
COLUMN_KINDS = ["text", "themes"]


def _touch(mid):
    db.update("lr_matrices", mid, {"updated_at": db.now()})


def themes_of(value):
    return [t.strip() for t in re.split(r"[;,\n]", value or "") if t.strip()]


def _matrix(mid):
    m = need(db.one("""SELECT m.*, p.name AS project_name FROM lr_matrices m LEFT JOIN projects p ON p.id=m.project_id
        WHERE m.id=?""", (mid,)), "Matrix")
    m["columns"] = db.q("SELECT * FROM lr_columns WHERE matrix_id=? ORDER BY sort, id", (mid,))
    m["rows"] = db.q("""SELECT r.id, r.doc_id, r.sort, d.title, d.authors, d.year, d.filename, d.doc_type, d.status, d.ext,
        (SELECT COUNT(*) FROM annotations a WHERE a.doc_id=d.id AND a.kind IN ('quote','highlight')) AS n_quotes
        FROM lr_rows r JOIN documents d ON d.id=r.doc_id WHERE r.matrix_id=?
        ORDER BY r.sort, d.authors COLLATE NOCASE, d.year, r.id""", (mid,))
    m["cells"] = {f"{c['row_id']}:{c['column_id']}": {"value": c["value"], "origin": c["origin"], "verified": c["verified"]}
                  for c in db.q("""SELECT c.* FROM lr_cells c JOIN lr_rows r ON r.id=c.row_id WHERE r.matrix_id=?""", (mid,))}
    m["quotes"] = {}
    for q in db.q("""SELECT cq.row_id, cq.column_id, a.id, a.text, a.kind, a.page_index, a.printed_page, a.printed_verified,
        a.doc_id, d.ext AS doc_ext FROM lr_cell_quotes cq JOIN annotations a ON a.id=cq.annotation_id JOIN lr_rows r ON r.id=cq.row_id
        JOIN documents d ON d.id=a.doc_id WHERE r.matrix_id=? ORDER BY a.page_index, a.id""", (mid,)):
        m["quotes"].setdefault(f"{q.pop('row_id')}:{q.pop('column_id')}", []).append(q)
    theme_cols = [c["id"] for c in m["columns"] if c["kind"] == "themes"]
    seen = {}
    for r in m["rows"]:
        for cid in theme_cols:
            for t in themes_of((m["cells"].get(f"{r['id']}:{cid}") or {}).get("value")):
                seen.setdefault(t.lower(), t)
    m["themes"] = sorted(seen.values(), key=str.lower)
    return m


@route("GET", "/api/matrices")
def matrices_list(req):
    w, a = "", []
    if req.query.get("project"):
        w, a = "WHERE m.project_id=?", [req.query["project"]]
    return db.q(f"""SELECT m.id, m.name, m.description, m.project_id, m.updated_at, p.name AS project_name,
        (SELECT COUNT(*) FROM lr_rows r WHERE r.matrix_id=m.id) AS n_rows,
        (SELECT COUNT(*) FROM lr_columns c WHERE c.matrix_id=m.id) AS n_columns,
        (SELECT COUNT(*) FROM lr_cells c JOIN lr_rows r ON r.id=c.row_id WHERE r.matrix_id=m.id AND c.value!='') AS n_cells
        FROM lr_matrices m LEFT JOIN projects p ON p.id=m.project_id {w} ORDER BY m.updated_at DESC""", a)


def _add_rows(mid, doc_ids):
    nxt = db.val("SELECT COALESCE(MAX(sort),-1)+1 FROM lr_rows WHERE matrix_id=?", (mid,))
    n = 0
    for i, d in enumerate(dict.fromkeys(int(x) for x in doc_ids)):
        if db.one("SELECT id FROM documents WHERE id=?", (d,)):
            cur = db.run("INSERT OR IGNORE INTO lr_rows(matrix_id, doc_id, sort, added_at) VALUES(?,?,?,?)", (mid, d, nxt + i, db.now()))
            n += cur.rowcount
    return n


@route("POST", "/api/matrices")
def matrices_create(req):
    b = req.body
    name = (b.get("name") or "").strip()
    if not name:
        raise HttpError(400, "A matrix needs a name")
    t = db.now()
    mid = db.insert("lr_matrices", {"name": name, "description": b.get("description", ""),
                                    "project_id": b.get("project_id") or None, "created_at": t, "updated_at": t})
    cols = b.get("columns")
    if cols is None:
        cols = [{"label": l, "kind": k} for l, k in db.LITERATURE_DEFAULT_COLUMNS]
    for i, c in enumerate(cols):
        db.insert("lr_columns", {"matrix_id": mid, "label": c["label"], "sort": i,
                                 "kind": c.get("kind") if c.get("kind") in COLUMN_KINDS else "text"})
    if b.get("add_project_documents") and b.get("project_id"):
        _add_rows(mid, [r["doc_id"] for r in db.q("SELECT doc_id FROM project_documents WHERE project_id=?", (b["project_id"],))])
    if b.get("doc_ids"):
        _add_rows(mid, b["doc_ids"])
    return _matrix(mid)


@route("GET", "/api/matrices/(?P<id>\\d+)")
def matrices_get(req):
    return _matrix(req.params["id"])


@route("PATCH", "/api/matrices/(?P<id>\\d+)")
def matrices_patch(req):
    mid, b = req.params["id"], req.body
    need(db.one("SELECT id FROM lr_matrices WHERE id=?", (mid,)), "Matrix")
    ch = {k: b[k] for k in ("name", "description", "synthesis") if k in b}
    if "name" in ch and not ch["name"].strip():
        raise HttpError(400, "A matrix needs a name")
    if "project_id" in b:
        ch["project_id"] = b["project_id"] or None
    ch["updated_at"] = db.now()
    db.update("lr_matrices", mid, ch)
    for key, table in (("column_order", "lr_columns"), ("row_order", "lr_rows")):
        if b.get(key):  # listed ids first, in the given order; the rest keep their relative order after them
            first = [int(x) for x in b[key]]
            rest = [r["id"] for r in db.q(f"SELECT id FROM {table} WHERE matrix_id=? ORDER BY sort, id", (mid,)) if r["id"] not in first]
            for i, x in enumerate(first + rest):
                db.run(f"UPDATE {table} SET sort=? WHERE id=? AND matrix_id=?", (i, x, mid))
    return _matrix(mid)


@route("DELETE", "/api/matrices/(?P<id>\\d+)")
def matrices_delete(req):
    """Deletes the matrix with its cells. Documents and saved quotations are not touched."""
    db.run("DELETE FROM lr_matrices WHERE id=?", (req.params["id"],))


@route("POST", "/api/matrices/(?P<id>\\d+)/columns")
def columns_create(req):
    mid = req.params["id"]
    need(db.one("SELECT id FROM lr_matrices WHERE id=?", (mid,)), "Matrix")
    label = (req.body.get("label") or "").strip()
    if not label:
        raise HttpError(400, "A column needs a name")
    db.insert("lr_columns", {"matrix_id": mid, "label": label, "help": req.body.get("help", ""),
                             "kind": req.body.get("kind") if req.body.get("kind") in COLUMN_KINDS else "text",
                             "sort": db.val("SELECT COALESCE(MAX(sort),-1)+1 FROM lr_columns WHERE matrix_id=?", (mid,))})
    _touch(mid)
    return _matrix(mid)


@route("PATCH", "/api/matrix-columns/(?P<id>\\d+)")
def columns_patch(req):
    c = need(db.one("SELECT * FROM lr_columns WHERE id=?", (req.params["id"],)), "Column")
    ch = {k: req.body[k] for k in ("label", "help") if k in req.body}
    if "label" in ch and not ch["label"].strip():
        raise HttpError(400, "A column needs a name")
    if req.body.get("kind") in COLUMN_KINDS:
        ch["kind"] = req.body["kind"]
    db.update("lr_columns", c["id"], ch)
    return _matrix(c["matrix_id"])


@route("DELETE", "/api/matrix-columns/(?P<id>\\d+)")
def columns_delete(req):
    c = need(db.one("SELECT * FROM lr_columns WHERE id=?", (req.params["id"],)), "Column")
    db.run("DELETE FROM lr_columns WHERE id=?", (c["id"],))
    return _matrix(c["matrix_id"])


@route("POST", "/api/matrices/(?P<id>\\d+)/rows")
def rows_create(req):
    mid, b = req.params["id"], req.body
    need(db.one("SELECT id FROM lr_matrices WHERE id=?", (mid,)), "Matrix")
    ids = list(b.get("doc_ids") or [])
    if b.get("project"):
        ids += [r["doc_id"] for r in db.q("SELECT doc_id FROM project_documents WHERE project_id=?", (b["project"],))]
    added = _add_rows(mid, ids)
    _touch(mid)
    m = _matrix(mid)
    m["added"] = added
    return m


@route("DELETE", "/api/matrix-rows/(?P<id>\\d+)")
def rows_delete(req):
    r = need(db.one("SELECT * FROM lr_rows WHERE id=?", (req.params["id"],)), "Row")
    db.run("DELETE FROM lr_rows WHERE id=?", (r["id"],))
    return _matrix(r["matrix_id"])


def _row_col(req):
    r = need(db.one("SELECT * FROM lr_rows WHERE id=?", (req.params["rid"],)), "Row")
    c = need(db.one("SELECT * FROM lr_columns WHERE id=? AND matrix_id=?", (req.params["cid"], r["matrix_id"])), "Column")
    return r, c


@route("PUT", "/api/matrix-rows/(?P<rid>\\d+)/cells/(?P<cid>\\d+)")
def cells_put(req):
    r, c = _row_col(req)
    b = req.body
    old = db.one("SELECT * FROM lr_cells WHERE row_id=? AND column_id=?", (r["id"], c["id"])) or \
        {"value": "", "origin": "mine", "verified": 0}
    value = str(b["value"]) if b.get("value") is not None and "value" in b else old["value"]
    origin = b["origin"] if b.get("origin") in ORIGINS else old["origin"]
    verified = (1 if b["verified"] else 0) if "verified" in b else old["verified"]
    if origin == "ai" and old["origin"] != "ai" and "verified" not in b:
        verified = 0  # AI text always starts unverified
    reset = ""
    if old["verified"] and (value != old["value"] or origin != old["origin"]):
        verified = 0  # what was verified is not this text any more
        reset = "The cell changed, so it is no longer marked verified. Check it and tick it again."
        integrity.unverified("cell", f"{r['id']}:{c['id']}", _cell_label(r, c), "The cell text or its origin was changed.", f"literature/{r['matrix_id']}")
    if value != old["value"]:
        integrity.linked_text_changed("cell", r["id"], c["id"], "A literature review cell that serves as evidence was rewritten.")
    t = db.now()
    db.run("""INSERT INTO lr_cells(row_id, column_id, value, origin, verified, updated_at) VALUES(?,?,?,?,?,?)
        ON CONFLICT(row_id, column_id) DO UPDATE SET value=excluded.value, origin=excluded.origin,
        verified=excluded.verified, updated_at=excluded.updated_at""", (r["id"], c["id"], value, origin, verified, t))
    _touch(r["matrix_id"])
    out = {"value": value, "origin": origin, "verified": verified}
    if reset:
        out["verification_reset"] = reset
    return out


def _cell_label(r, c):
    return "%s: %s, %s" % (db.val("SELECT name FROM lr_matrices WHERE id=?", (r["matrix_id"],)) or "Matrix",
                           db.val("SELECT COALESCE(NULLIF(title,''), filename) FROM documents WHERE id=?", (r["doc_id"],)) or "Untitled", c["label"])


def _cell_evidence_changed(r, c, reason):
    """A quotation was attached to or detached from a cell that was ticked as verified."""
    if not db.val("SELECT verified FROM lr_cells WHERE row_id=? AND column_id=?", (r["id"], c["id"])):
        return False
    db.run("UPDATE lr_cells SET verified=0 WHERE row_id=? AND column_id=?", (r["id"], c["id"]))
    integrity.unverified("cell", f"{r['id']}:{c['id']}", _cell_label(r, c), reason, f"literature/{r['matrix_id']}")
    return True


@route("POST", "/api/matrix-rows/(?P<rid>\\d+)/cells/(?P<cid>\\d+)/quotes")
def cell_quotes_add(req):
    r, c = _row_col(req)
    a = need(db.one("SELECT id, doc_id FROM annotations WHERE id=?", (req.body.get("annotation_id"),)), "Quotation")
    if a["doc_id"] != r["doc_id"]:
        raise HttpError(400, "This quotation belongs to another document")
    cur = db.run("INSERT OR IGNORE INTO lr_cell_quotes(row_id, column_id, annotation_id) VALUES(?,?,?)", (r["id"], c["id"], a["id"]))
    if cur.rowcount:
        _cell_evidence_changed(r, c, "A quotation was attached to the cell.")
    _touch(r["matrix_id"])
    return _matrix(r["matrix_id"])["quotes"].get(f"{r['id']}:{c['id']}", [])


@route("DELETE", "/api/matrix-rows/(?P<rid>\\d+)/cells/(?P<cid>\\d+)/quotes/(?P<aid>\\d+)")
def cell_quotes_remove(req):
    r, c = _row_col(req)
    cur = db.run("DELETE FROM lr_cell_quotes WHERE row_id=? AND column_id=? AND annotation_id=?", (r["id"], c["id"], req.params["aid"]))
    if cur.rowcount:
        _cell_evidence_changed(r, c, "A quotation was detached from the cell.")
    return _matrix(r["matrix_id"])["quotes"].get(f"{r['id']}:{c['id']}", [])


# ------------------------------------------------------------------ export

def _cell_text(m, r, c, marks=True):
    """Cell text for export: the value, its origin label, and attached quotations with exact page references."""
    key = f"{r['id']}:{c['id']}"
    cell = m["cells"].get(key) or {"value": "", "origin": "mine", "verified": 0}
    parts = []
    if cell["value"]:
        v = cell["value"]
        if marks and cell["origin"] == "source":
            v += " [wording from the source]"
        elif marks and cell["origin"] == "ai":
            v += " [AI-generated, %s]" % ("verified by me" if cell["verified"] else "not verified")
        parts.append(v)
    for q in m["quotes"].get(key, []):
        parts.append('"%s" (%s)' % (q["text"], exports.page_ref(q)))
    return "\n".join(parts)


def export_text(m, fmt, row_ids=None):
    rows = [r for r in m["rows"] if not row_ids or r["id"] in row_ids]
    cols = m["columns"]
    who = lambda r: r["authors"] or "Unknown author"
    title = lambda r: r["title"] or r["filename"] or "Untitled"
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Author", "Publication year", "Title"] + [c["label"] for c in cols])
        for r in rows:
            w.writerow([who(r), r["year"] or "", title(r)] + [_cell_text(m, r, c) for c in cols])
        return "\ufeff" + buf.getvalue()
    note = ("Cells are my own reading unless marked [wording from the source] or [AI-generated]. Quotations are "
            "exact and carry their page; 'printed p.' is reliable only when marked verified.")
    if fmt == "html":
        e = html.escape
        out = ["<!doctype html><html><head><meta charset='utf-8'><title>%s</title><style>body{font-family:Georgia,serif;margin:2em}"
               "table{border-collapse:collapse;font-size:10.5pt}th,td{border:1px solid #999;padding:5px 7px;vertical-align:top;"
               "text-align:left}th{background:#eee;font-family:Helvetica,Arial,sans-serif;font-size:9pt}"
               "p.note{color:#555;font-size:10pt}</style></head><body>" % e(m["name"]),
               "<h1>%s</h1>" % e(m["name"])]
        if m["description"]:
            out.append("<p>%s</p>" % e(m["description"]))
        out.append("<p class='note'>%s</p>" % e(note))
        out.append("<table><tr><th>Author</th><th>Year</th><th>Title</th>%s</tr>" % "".join("<th>%s</th>" % e(c["label"]) for c in cols))
        for r in rows:
            out.append("<tr><td>%s</td><td>%s</td><td>%s</td>%s</tr>" % (
                e(who(r)), e(r["year"] or ""), e(title(r)),
                "".join("<td>%s</td>" % e(_cell_text(m, r, c)).replace("\n", "<br>") for c in cols)))
        out.append("</table>")
        if m["synthesis"].strip():
            out.append("<h2>Synthesis</h2>" + "".join("<p>%s</p>" % e(p) for p in m["synthesis"].split("\n\n")))
        out.append("</body></html>")
        return "\n".join(out)
    cell = lambda s: (s or "").replace("|", "\\|").replace("\n", "<br>")
    out = [f"# {m['name']}", ""]
    if m["description"]:
        out += [m["description"], ""]
    out += [note, "", "| Author | Year | Title | " + " | ".join(cell(c["label"]) for c in cols) + " |",
            "|" + " --- |" * (len(cols) + 3)]
    for r in rows:
        out.append(f"| {cell(who(r))} | {r['year'] or ''} | {cell(title(r))} | " +
                   " | ".join(cell(_cell_text(m, r, c)) for c in cols) + " |")
    if m["synthesis"].strip():
        out += ["", "## Synthesis", "", m["synthesis"].strip()]
    out += ["", "## Sources", ""] + [f"- {exports._source_line(d)}" for d in db.q(
        "SELECT * FROM documents WHERE id IN (%s) ORDER BY authors COLLATE NOCASE" % (",".join(str(r["doc_id"]) for r in rows) or "NULL"))]
    return "\n".join(out) + "\n"


def export_docx(m, row_ids=None):
    """The matrix as a Word document: the same content and labels as the other formats."""
    rows = [r for r in m["rows"] if not row_ids or r["id"] in row_ids]
    cols = m["columns"]
    d = docx.Document(m["name"], landscape=True)
    d.heading(m["name"], 1)
    if m["description"]:
        d.para(m["description"])
    d.note("Cells are my own reading unless marked [wording from the source] or [AI-generated]. Quotations are "
           "exact and carry their page; 'printed p.' is reliable only when marked verified.")
    d.table(["Author", "Year", "Title"] + [c["label"] for c in cols],
            [[r["authors"] or "Unknown author", r["year"] or "", r["title"] or r["filename"] or "Untitled"] +
             [_cell_text(m, r, c) for c in cols] for r in rows],
            widths=[3, 1.4, 4] + [4] * len(cols), size=16 if len(cols) > 5 else 18)
    if m["synthesis"].strip():
        d.heading("Synthesis", 2)
        for para in re.split(r"\n\s*\n", m["synthesis"].strip()):
            d.para(para)
    d.heading("Sources", 2)
    for doc in db.q("SELECT * FROM documents WHERE id IN (%s) ORDER BY authors COLLATE NOCASE" %
                    (",".join(str(r["doc_id"]) for r in rows) or "NULL")):
        d.bullet(exports._source_line(doc))
    return d


@route("GET", "/api/export/matrix")
def export_matrix(req):
    m = _matrix(req.query.get("id"))
    fmt = req.query.get("format", "md")
    rows = {int(x) for x in (req.query.get("rows") or "").split(",") if x.strip().isdigit()}
    if fmt == "docx":
        return docx.response(export_docx(m, rows), "literature-matrix.docx")
    if fmt not in ("md", "csv", "html"):
        raise HttpError(400, "Unknown format")
    body = export_text(m, fmt, rows)
    if req.query.get("download"):
        ctype = {"md": "text/markdown; charset=utf-8", "csv": "text/csv; charset=utf-8", "html": "text/html; charset=utf-8"}[fmt]
        return Response(body.encode("utf-8"), ctype=ctype,
                        headers={"Content-Disposition": f'attachment; filename="literature-matrix.{fmt}"'})
    return {"text": body}
