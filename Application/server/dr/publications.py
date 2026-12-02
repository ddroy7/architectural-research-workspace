"""The user's own publications and academic outputs: status, venue, deadlines, co-authors, linked files.

These are records for keeping track. Nothing here submits, publishes or contacts anyone.
"""
import csv
import io

from . import db, exports
from .api import LIST_COLS, need, set_links
from .web import HttpError, Response, route

KINDS = {"paper": "Paper", "conference": "Conference presentation", "proposal": "Research proposal", "poster": "Academic poster",
         "thesis_chapter": "Thesis chapter", "other": "Other output"}
STATUS = {"draft": "Draft", "submitted": "Submitted", "under_review": "Under review", "revision": "Revision requested",
          "accepted": "Accepted", "published": "Published", "rejected": "Rejected", "withdrawn": "Withdrawn"}
ROLES = {"source": "Source literature", "draft": "Draft files", "presentation": "Presentation files"}
TEXT = ("title", "coauthors", "venue", "doi", "url", "abstract", "notes")
DATES = ("deadline", "submitted_on", "published_on")


def _pub(pid):
    p = need(db.one("SELECT * FROM publications WHERE id=?", (pid,)), "Publication")
    p["projects"] = [r["project_id"] for r in db.q("SELECT project_id FROM publication_projects WHERE publication_id=?", (pid,))]
    p["documents"] = {role: db.q(f"""SELECT {LIST_COLS} FROM documents d JOIN publication_documents pd ON pd.doc_id=d.id
        WHERE pd.publication_id=? AND pd.role=? ORDER BY d.authors COLLATE NOCASE, d.title COLLATE NOCASE""", (pid, role))
        for role in ROLES}
    return p


def _data(b, creating):
    d = {}
    for k in TEXT:
        if k in b:
            d[k] = (b[k] or "").strip() if k in ("title", "doi", "url") else (b[k] or "")
    if (creating or "title" in b) and not d.get("title"):
        raise HttpError(400, "A publication needs a title")
    if "kind" in b:
        if b["kind"] not in KINDS:
            raise HttpError(400, "Unknown kind of output")
        d["kind"] = b["kind"]
    if "status" in b:
        if b["status"] not in STATUS:
            raise HttpError(400, "Unknown status")
        d["status"] = b["status"]
    for k in DATES:
        if k in b:
            d[k] = b[k] or None
    return d


@route("GET", "/api/publications")
def pubs(req):
    w, a = ["1=1"], []
    for key in ("status", "kind"):
        if req.query.get(key):
            w.append(f"p.{key}=?")
            a.append(req.query[key])
    if req.query.get("project"):
        w.append("p.id IN (SELECT publication_id FROM publication_projects WHERE project_id=?)")
        a.append(req.query["project"])
    rows = db.q(f"""SELECT p.id, p.title, p.kind, p.status, p.coauthors, p.venue, p.deadline, p.submitted_on, p.published_on, p.doi, p.updated_at,
        (SELECT GROUP_CONCAT(project_id) FROM publication_projects x WHERE x.publication_id=p.id) AS projects,
        (SELECT COUNT(*) FROM publication_documents x WHERE x.publication_id=p.id AND x.role='source') AS n_sources
        FROM publications p WHERE {' AND '.join(w)} ORDER BY COALESCE(p.deadline, '9999'), p.updated_at DESC""", a)
    for r in rows:
        r["projects"] = [int(x) for x in r["projects"].split(",")] if r["projects"] else []
    return rows


@route("POST", "/api/publications")
def pubs_create(req):
    d = _data(req.body, True)
    t = db.now()
    d.update(created_at=t, updated_at=t)
    pid = db.insert("publications", d)
    if req.body.get("projects"):
        set_links("publication_projects", "publication_id", pid, "project_id", req.body["projects"])
    return _pub(pid)


@route("GET", "/api/publications/(?P<id>\\d+)")
def pubs_get(req):
    return _pub(req.params["id"])


@route("PATCH", "/api/publications/(?P<id>\\d+)")
def pubs_patch(req):
    pid, b = req.params["id"], req.body
    need(db.one("SELECT id FROM publications WHERE id=?", (pid,)), "Publication")
    d = _data(b, False)
    d["updated_at"] = db.now()
    db.update("publications", pid, d)
    if "projects" in b:
        set_links("publication_projects", "publication_id", pid, "project_id", b["projects"])
    role = b.get("role")
    if b.get("add_documents") or b.get("remove_documents"):
        if role not in ROLES:
            raise HttpError(400, "Say whether the files are source literature, drafts or presentation files")
        for did in b.get("add_documents") or []:
            if db.one("SELECT id FROM documents WHERE id=?", (did,)):
                db.run("INSERT OR IGNORE INTO publication_documents(publication_id, doc_id, role) VALUES(?,?,?)", (pid, did, role))
        for did in b.get("remove_documents") or []:
            db.run("DELETE FROM publication_documents WHERE publication_id=? AND doc_id=? AND role=?", (pid, did, role))
    return _pub(pid)


@route("DELETE", "/api/publications/(?P<id>\\d+)")
def pubs_delete(req):
    """Deletes the record. Linked files and library documents are not touched."""
    db.run("DELETE FROM publications WHERE id=?", (req.params["id"],))


@route("GET", "/api/export/publications")
def export_pubs(req):
    fmt = req.query.get("format", "md")
    rows = [_pub(r["id"]) for r in db.q("SELECT id FROM publications ORDER BY COALESCE(published_on, submitted_on, deadline, '9999') DESC, id DESC")]
    if req.query.get("id"):
        rows = [r for r in rows if str(r["id"]) == req.query["id"]]
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["title", "kind", "status", "co-authors", "venue", "deadline", "submitted", "published", "doi", "url"])
        for p in rows:
            w.writerow([p["title"], KINDS[p["kind"]], STATUS[p["status"]], p["coauthors"], p["venue"], p["deadline"] or "",
                        p["submitted_on"] or "", p["published_on"] or "", p["doi"], p["url"]])
        body, name, ctype = "﻿" + buf.getvalue(), "publications.csv", "text/csv; charset=utf-8"
    elif fmt == "bibtex":  # the source literature of one output
        docs = [d for p in rows for d in db.q("""SELECT d.* FROM documents d JOIN publication_documents pd ON pd.doc_id=d.id
            WHERE pd.publication_id=? AND pd.role='source'""", (p["id"],))]
        body, name, ctype = exports.bibtex(docs), "source-literature.bib", "text/plain; charset=utf-8"
    elif fmt == "md":
        out = ["# Publications and academic outputs", ""]
        for key, label in STATUS.items():
            group = [p for p in rows if p["status"] == key]
            if not group:
                continue
            out += [f"## {label}", ""]
            for p in group:
                line = f"- **{p['title']}** ({KINDS[p['kind']]})"
                for lab, v in (("with", p["coauthors"]), ("venue", p["venue"]), ("deadline", p["deadline"]),
                               ("submitted", p["submitted_on"]), ("published", p["published_on"]),
                               ("DOI", p["doi"])):
                    if v:
                        line += f"; {lab}: {v}"
                out.append(line)
            out.append("")
        body, name, ctype = "\n".join(out), "publications.md", "text/markdown; charset=utf-8"
    else:
        raise HttpError(400, "Unknown format")
    if req.query.get("download"):
        return Response(body.encode("utf-8"), ctype=ctype, headers={"Content-Disposition": f'attachment; filename="{name}"'})
    return {"text": body}
