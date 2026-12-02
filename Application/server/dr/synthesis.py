"""Research synthesis: findings that stay linked to their evidence.

A finding is a note of the kind "finding", written by the user. Evidence is linked to it from four places:
saved quotations, cells of a literature review, answers of the precedent analysis, and library documents with a
page reference typed by the user. Each link says whether the evidence supports the finding, contradicts it, or
is context. Nothing is written or concluded by the application; it only keeps the links, shows what changed
since they were made, and writes the finding out with its citations.
"""
import re

from . import db, docx, evidence as ev, exports, integrity, literature, precedents
from .api import need, set_links
from .web import HttpError, Response, route

KINDS = ("quotation", "cell", "answer", "document", "precedent")
STANCES = {"supports": "Supporting evidence", "contradicts": "Contradicting evidence", "context": "Context"}


def _cell_text(row_id, column_id):
    return db.val("SELECT value FROM lr_cells WHERE row_id=? AND column_id=?", (row_id, column_id)) or ""


def _answer_text(precedent_id, field_id):
    return db.val("SELECT value FROM pr_answers WHERE precedent_id=? AND field_id=?", (precedent_id, field_id)) or ""


def _resolve(e, qc):
    """One evidence link with what it points at now. `missing` when the record is gone, `changed` when the text of
    a linked cell or answer is no longer what it was when the link was made."""
    out = {k: e[k] for k in ("id", "note_id", "kind", "stance", "comment", "pages", "annotation_id", "doc_id", "row_id", "column_id",
                             "precedent_id", "field_id", "created_at")}
    out.update(missing=False, changed=False, text="", source="", where="", href="", label="", status="", origin_words="")
    k = e["kind"]
    if k == "quotation":
        a = db.one("""SELECT a.*, d.title, d.filename, d.authors, d.year, d.ext, d.meta_source FROM annotations a
            JOIN documents d ON d.id=a.doc_id WHERE a.id=?""", (e["annotation_id"],)) if e["annotation_id"] else None
        if not a:
            out.update(missing=True, text=e["snapshot"], origin_words="Exact wording from the source (the saved quotation was deleted)")
            return out
        chk = qc.check(a["doc_id"], a["page_index"], a["text"], a["kind"])
        out.update(text=a["text"], source=exports.cite(a) if (a["authors"] or a["year"]) else (a["title"] or a["filename"] or "Untitled"),
                   label=a["title"] or a["filename"] or "Untitled", where=exports.page_ref({**a, "doc_ext": a["ext"]}),
                   href=f"read/{a['doc_id']}?page={a['page_index'] + 1}&ann={a['id']}", doc_id=a["doc_id"],
                   origin_words="Exact wording from the source", status="page verified" if a["printed_verified"] else "page not verified",
                   check=chk, check_words=integrity.check_words(chk, a["ext"]) if chk["state"] in ("other_page", "not_found") else "")
    elif k == "cell":
        r = db.one("""SELECT r.id, r.matrix_id, r.doc_id, m.name AS matrix, c.label AS col, d.title, d.filename, d.authors, d.year,
            x.value, x.origin, x.verified FROM lr_rows r JOIN lr_matrices m ON m.id=r.matrix_id JOIN documents d ON d.id=r.doc_id
            LEFT JOIN lr_columns c ON c.id=? LEFT JOIN lr_cells x ON x.row_id=r.id AND x.column_id=c.id WHERE r.id=?""",
                   (e["column_id"], e["row_id"])) if e["row_id"] and e["column_id"] else None
        if not r or r["col"] is None:
            out.update(missing=True, text=e["snapshot"], origin_words="Literature review cell (the row or column was removed)")
            return out
        origin = r["origin"] or "mine"
        out.update(text=r["value"] or "", source=exports.cite(r) if (r["authors"] or r["year"]) else (r["title"] or r["filename"] or "Untitled"),
                   label=r["title"] or r["filename"] or "Untitled", where=f"Literature review “{r['matrix']}”, {r['col']}",
                   href=f"review/{r['matrix_id']}", doc_id=r["doc_id"], changed=(r["value"] or "") != e["snapshot"],
                   origin_words={"mine": "My reading of the source", "source": "Wording from the source, as entered in the literature review",
                                 "ai": "AI-generated text"}[origin],
                   status=("verified by me" if r["verified"] else "not verified") if origin == "ai" else "")
    elif k == "answer":
        r = db.one("""SELECT p.id, p.name, f.label, a.value, a.status FROM precedents p LEFT JOIN pr_fields f ON f.id=?
            LEFT JOIN pr_answers a ON a.precedent_id=p.id AND a.field_id=f.id WHERE p.id=?""", (e["field_id"], e["precedent_id"])) \
            if e["precedent_id"] and e["field_id"] else None
        if not r or r["label"] is None:
            out.update(missing=True, text=e["snapshot"], origin_words="Precedent answer (the precedent or the criterion was removed)")
            return out
        out.update(text=r["value"] or "", source=r["name"], label=r["name"], where=f"Precedent analysis, {r['label']}",
                   href=f"precedents/{r['id']}", changed=(r["value"] or "") != e["snapshot"],
                   origin_words="My answer in the precedent analysis", status=precedents.STATUS_LABEL.get(r["status"] or "unverified", ""))
    elif k == "precedent":
        r = db.one("SELECT id, name, architect, year FROM precedents WHERE id=?", (e["precedent_id"],)) if e["precedent_id"] else None
        if not r:
            out.update(missing=True, origin_words="Precedent (removed)")
            return out
        out.update(source=r["name"], label=r["name"], where="Precedent as a whole", href=f"precedents/{r['id']}", origin_words="A precedent, as a whole")
    else:
        d = db.one("SELECT id, title, filename, authors, year FROM documents WHERE id=?", (e["doc_id"],)) if e["doc_id"] else None
        if not d:
            out.update(missing=True, origin_words="Source (no longer in the library)")
            return out
        out.update(source=exports.cite(d) if (d["authors"] or d["year"]) else (d["title"] or d["filename"] or "Untitled"),
                   label=d["title"] or d["filename"] or "Untitled", href=f"read/{d['id']}",
                   where=f"pages as entered by me: {e['pages']}" if e["pages"] else "no page given",
                   origin_words="A source, without a quotation")
    return out


def evidence_of(note_id, qc=None):
    qc = qc or integrity.QuoteChecker()
    return [_resolve(e, qc) for e in db.q("SELECT * FROM note_evidence WHERE note_id=? ORDER BY sort, id", (note_id,))]


def _finding(n, qc=None):
    """A finding with its evidence and a count of what it rests on."""
    items = evidence_of(n["id"], qc)
    lit = {i["doc_id"] for i in items if i["kind"] in ("quotation", "cell", "document") and i.get("doc_id") and not i["missing"]}
    prec = {i["precedent_id"] for i in items if i["kind"] in ("answer", "precedent") and not i["missing"]}
    return {"id": n["id"], "title": n["title"], "body": n["body"], "verified": n["verified"], "updated_at": n["updated_at"],
            "projects": [r["project_id"] for r in db.q("SELECT project_id FROM project_notes WHERE note_id=?", (n["id"],))],
            "evidence": items,
            "counts": {s: sum(1 for i in items if i["stance"] == s) for s in STANCES},
            "sources": {"literature": len(lit), "precedents": len(prec)},
            "attention": sum(1 for i in items if i["missing"] or i["changed"] or i.get("check_words"))}


def _unverify(note_id, reason):
    n = db.one("SELECT id, title, verified FROM notes WHERE id=?", (note_id,))
    if n and n["verified"]:
        db.run("UPDATE notes SET verified=0 WHERE id=?", (note_id,))
        integrity.unverified("note", note_id, n["title"] or "Untitled finding", reason, f"notes/{note_id}")
        return "The evidence of this finding changed, so it is no longer marked verified. Check it and tick it again."
    return ""


@route("GET", "/api/findings")
def findings_list(req):
    w, a = ["n.kind='finding'"], []
    if req.query.get("project"):
        w.append("n.id IN (SELECT note_id FROM project_notes WHERE project_id=?)")
        a.append(req.query["project"])
    qc = integrity.QuoteChecker()
    return [_finding(n, qc) for n in db.q(f"SELECT n.* FROM notes n WHERE {' AND '.join(w)} ORDER BY n.pinned DESC, n.updated_at DESC", a)]


@route("POST", "/api/findings")
def findings_create(req):
    b, t = req.body, db.now()
    title = (b.get("title") or "").strip()
    if not title:
        raise HttpError(400, "Give the finding a short title")
    nid = db.insert("notes", {"title": title, "body": b.get("body") or "", "kind": "finding", "created_at": t, "updated_at": t})
    if b.get("project"):
        set_links("project_notes", "note_id", nid, "project_id", [int(b["project"])])
    return _finding(db.one("SELECT * FROM notes WHERE id=?", (nid,)))


@route("GET", "/api/findings/(?P<id>\\d+)")
def findings_get(req):
    return _finding(need(db.one("SELECT * FROM notes WHERE id=?", (req.params["id"],)), "Finding"))


@route("POST", "/api/findings/(?P<id>\\d+)/evidence")
def evidence_add(req):
    """Links one piece of evidence. Body: kind and the matching ids (annotation_id; row_id and column_id;
    precedent_id and field_id; doc_id with pages; precedent_id), stance, comment."""
    n = need(db.one("SELECT * FROM notes WHERE id=?", (req.params["id"],)), "Finding")
    b = req.body
    k = b.get("kind")
    if k not in KINDS:
        raise HttpError(400, "Unknown kind of evidence")
    d = {"note_id": n["id"], "kind": k, "stance": b.get("stance") if b.get("stance") in STANCES else "supports",
         "comment": b.get("comment") or "", "pages": (b.get("pages") or "").strip(), "snapshot": "", "created_at": db.now(),
         "sort": db.val("SELECT COALESCE(MAX(sort),-1)+1 FROM note_evidence WHERE note_id=?", (n["id"],))}
    if k == "quotation":
        a = need(db.one("SELECT id, doc_id, text FROM annotations WHERE id=?", (b.get("annotation_id"),)), "Quotation")
        d.update(annotation_id=a["id"], doc_id=a["doc_id"], snapshot=a["text"] or "")
        dup = ("annotation_id=?", (a["id"],))
    elif k == "cell":
        r = need(db.one("SELECT id, matrix_id, doc_id FROM lr_rows WHERE id=?", (b.get("row_id"),)), "Row")
        c = need(db.one("SELECT id FROM lr_columns WHERE id=? AND matrix_id=?", (b.get("column_id"), r["matrix_id"])), "Column")
        text = _cell_text(r["id"], c["id"])
        if not text.strip():
            raise HttpError(400, "This cell is empty. Write the cell first, then link it.")
        d.update(row_id=r["id"], column_id=c["id"], doc_id=r["doc_id"], snapshot=text)
        dup = ("row_id=? AND column_id=?", (r["id"], c["id"]))
    elif k == "answer":
        p = need(db.one("SELECT id FROM precedents WHERE id=?", (b.get("precedent_id"),)), "Precedent")
        f = need(db.one("SELECT id FROM pr_fields WHERE id=?", (b.get("field_id"),)), "Criterion")
        text = _answer_text(p["id"], f["id"])
        if not text.strip():
            raise HttpError(400, "This criterion has no answer for the precedent yet. Answer it first, then link it.")
        d.update(precedent_id=p["id"], field_id=f["id"], snapshot=text)
        dup = ("precedent_id=? AND field_id=?", (p["id"], f["id"]))
    elif k == "precedent":
        p = need(db.one("SELECT id FROM precedents WHERE id=?", (b.get("precedent_id"),)), "Precedent")
        d.update(precedent_id=p["id"])
        dup = ("precedent_id=? AND field_id IS NULL", (p["id"],))
    else:
        doc = need(db.one("SELECT id FROM documents WHERE id=?", (b.get("doc_id"),)), "Document")
        d.update(doc_id=doc["id"])
        dup = ("doc_id=? AND pages=?", (doc["id"], d["pages"]))
    if db.one(f"SELECT id FROM note_evidence WHERE note_id=? AND kind=? AND {dup[0]}", (n["id"], k) + dup[1]):
        raise HttpError(400, "This evidence is already linked to the finding")
    db.insert("note_evidence", d)
    db.update("notes", n["id"], {"updated_at": db.now()})
    reset = _unverify(n["id"], "Evidence was added to the finding.")
    out = _finding(db.one("SELECT * FROM notes WHERE id=?", (n["id"],)))
    if reset:
        out["verification_reset"] = reset
    return out


@route("PATCH", "/api/note-evidence/(?P<id>\\d+)")
def evidence_patch(req):
    e = need(db.one("SELECT * FROM note_evidence WHERE id=?", (req.params["id"],)), "Evidence link")
    b, ch = req.body, {}
    if "stance" in b:
        if b["stance"] not in STANCES:
            raise HttpError(400, "Evidence supports, contradicts, or is context")
        ch["stance"] = b["stance"]
    if "comment" in b:
        ch["comment"] = b["comment"] or ""
    if "pages" in b and e["kind"] == "document":
        ch["pages"] = (b["pages"] or "").strip()
    if b.get("accept_change"):                      # "I have read the changed text; the link still holds"
        ch["snapshot"] = _cell_text(e["row_id"], e["column_id"]) if e["kind"] == "cell" else \
            _answer_text(e["precedent_id"], e["field_id"]) if e["kind"] == "answer" else e["snapshot"]
    db.update("note_evidence", e["id"], ch)
    reset = ""
    if ("stance" in ch and ch["stance"] != e["stance"]) or ("pages" in ch and ch["pages"] != e["pages"]):
        reset = _unverify(e["note_id"], "The stance or page reference of a piece of evidence was changed.")
    out = _finding(db.one("SELECT * FROM notes WHERE id=?", (e["note_id"],)))
    if reset:
        out["verification_reset"] = reset
    return out


@route("DELETE", "/api/note-evidence/(?P<id>\\d+)")
def evidence_delete(req):
    e = need(db.one("SELECT * FROM note_evidence WHERE id=?", (req.params["id"],)), "Evidence link")
    db.run("DELETE FROM note_evidence WHERE id=?", (e["id"],))
    reset = _unverify(e["note_id"], "Evidence was removed from the finding.")
    out = _finding(db.one("SELECT * FROM notes WHERE id=?", (e["note_id"],)))
    if reset:
        out["verification_reset"] = reset
    return out


# ------------------------------------------------------------------ what can be linked

@route("GET", "/api/findings/candidates")
def candidates(req):
    """Material that can serve as evidence, searched in one go across the literature and the precedents:
    saved quotations, written cells of literature reviews, and answers of the precedent analysis.
    ?q= words, ?project= limits all three to one project, ?limit= per group (the totals are always given)."""
    qs = req.query
    text, project = (qs.get("q") or "").strip(), qs.get("project")
    like = "%" + text + "%"
    limit = max(1, min(req.int("limit", 40), 200))
    w, a = ["a.kind IN ('quote','highlight')", "a.text!=''"], []
    if text:
        w.append("(a.text LIKE ? OR a.comment LIKE ? OR d.title LIKE ? OR d.authors LIKE ?)")
        a += [like] * 4
    if project:
        w.append("a.doc_id IN (SELECT doc_id FROM project_documents WHERE project_id=?)")
        a.append(project)
    base = f"FROM annotations a JOIN documents d ON d.id=a.doc_id WHERE {' AND '.join(w)}"
    quotes = db.q(f"""SELECT a.id AS annotation_id, a.text, a.page_index, a.printed_page, a.printed_verified, a.doc_id, d.title, d.filename,
        d.authors, d.year, d.ext AS doc_ext {base} ORDER BY d.authors COLLATE NOCASE, d.title, a.page_index LIMIT ?""", a + [limit])
    for q in quotes:
        q["source"] = exports.cite(q) if (q["authors"] or q["year"]) else (q["title"] or q["filename"] or "Untitled")
        q["where"] = exports.page_ref(q)
    n_quotes = db.val(f"SELECT COUNT(*) {base}", a)

    w, a = ["x.value!=''", "c.kind!='themes'"], []
    if text:
        w.append("(x.value LIKE ? OR c.label LIKE ? OR d.title LIKE ? OR d.authors LIKE ?)")
        a += [like] * 4
    if project:
        w.append("(m.project_id=? OR r.doc_id IN (SELECT doc_id FROM project_documents WHERE project_id=?))")
        a += [project, project]
    base = f"""FROM lr_cells x JOIN lr_rows r ON r.id=x.row_id JOIN lr_columns c ON c.id=x.column_id JOIN lr_matrices m ON m.id=r.matrix_id
        JOIN documents d ON d.id=r.doc_id WHERE {' AND '.join(w)}"""
    cells = db.q(f"""SELECT x.row_id, x.column_id, x.value AS text, x.origin, x.verified, m.id AS matrix_id, m.name AS matrix, c.label AS col,
        r.doc_id, d.title, d.filename, d.authors, d.year {base} ORDER BY m.name COLLATE NOCASE, c.sort, d.authors COLLATE NOCASE LIMIT ?""", a + [limit])
    for c in cells:
        c["source"] = exports.cite(c) if (c["authors"] or c["year"]) else (c["title"] or c["filename"] or "Untitled")
        c["where"] = f"Literature review “{c['matrix']}”, {c['col']}"
        c["origin_words"] = literature.ORIGIN_LABEL.get(c["origin"], c["origin"])
    n_cells = db.val(f"SELECT COUNT(*) {base}", a)

    w, a = ["x.value!=''"], []
    if text:
        w.append("(x.value LIKE ? OR f.label LIKE ? OR p.name LIKE ?)")
        a += [like] * 3
    if project:
        w.append("p.id IN (SELECT precedent_id FROM precedent_projects WHERE project_id=?)")
        a.append(project)
    base = f"FROM pr_answers x JOIN precedents p ON p.id=x.precedent_id JOIN pr_fields f ON f.id=x.field_id WHERE {' AND '.join(w)}"
    answers = db.q(f"""SELECT x.precedent_id, x.field_id, x.value AS text, x.status, p.name AS source, f.label AS field, f.grp
        {base} ORDER BY f.grp, f.label COLLATE NOCASE, p.name COLLATE NOCASE LIMIT ?""", a + [limit])
    for x in answers:
        x["where"] = f"Precedent analysis, {x['field']}"
        x["status_words"] = precedents.STATUS_LABEL.get(x["status"], x["status"])
    n_answers = db.val(f"SELECT COUNT(*) {base}", a)
    return {"quotations": quotes, "cells": cells, "answers": answers,
            "totals": {"quotations": n_quotes, "cells": n_cells, "answers": n_answers}, "limit": limit}


# ------------------------------------------------------------------ writing a finding out, with its citations

def _evidence_line(i, docs):
    """One line of evidence for text that leaves the application. Says what kind of text it is."""
    if i["missing"]:
        return f"[evidence no longer available] {i['origin_words']}" + (f": “{i['text']}”" if i["text"] else "")
    if i["kind"] == "quotation":
        a = db.one("SELECT * FROM annotations WHERE id=?", (i["annotation_id"],))
        d = db.one("SELECT * FROM documents WHERE id=?", (a["doc_id"],))
        docs[d["id"]] = d
        line = ev.citation_of(a, d, i.get("check"))["quotation"]
        if i.get("check_words"):
            line += f" [CHECK NEEDED: {i['check_words']}]"
    elif i["kind"] == "cell":
        d = db.one("SELECT * FROM documents WHERE id=?", (i["doc_id"],))
        if d:
            docs[d["id"]] = d
        line = f"{i['source']}: {i['text']} [{i['origin_words']}{', ' + i['status'] if i['status'] else ''}; {i['where']}]"
    elif i["kind"] == "answer":
        line = f"{i['source']}: {i['text']} [{i['where']}; {i['status']}]"
    elif i["kind"] == "precedent":
        line = f"{i['source']} [precedent as a whole]"
    else:
        d = db.one("SELECT * FROM documents WHERE id=?", (i["doc_id"],))
        if d:
            docs[d["id"]] = d
        line = f"{i['source']}, {i['label']} [{i['where']}]"
    if i["changed"]:
        line += " [the linked text was changed after it was linked]"
    if i["comment"]:
        line += f". My comment: {i['comment']}"
    return line


def findings_text(findings, title="Findings", with_sources=True):
    out, docs = [f"# {title}", "",
                 "Each finding is my own statement. Below it stands the evidence I linked to it, marked by kind: exact "
                 "wording from a source is in quotation marks with its citation; other lines are my reading, my precedent "
                 "analysis or AI-generated text, and say so. A printed page number is given only when I verified it.", ""], {}
    for f in findings:
        out += [f"## {f['title'] or 'Untitled finding'} [{'verified by me' if f['verified'] else 'not verified'}]", ""]
        if (f["body"] or "").strip():
            out += [f["body"].strip(), ""]
        if not f["evidence"]:
            out += ["No evidence is linked to this finding yet.", ""]
        for s, head in STANCES.items():
            items = [i for i in f["evidence"] if i["stance"] == s]
            if items:
                out += [f"### {head}", ""] + [f"- {_evidence_line(i, docs)}" for i in items] + [""]
    if with_sources and docs:
        out += ["## Sources", ""] + [f"- {exports._source_line(d)}" for d in
                                    sorted(docs.values(), key=lambda d: ((d["authors"] or "~").lower(), d["year"] or ""))] + [""]
    return "\n".join(out)


@route("GET", "/api/export/findings")
def export_findings(req):
    """?project= or ?ids=1,2 ; format md, txt or docx ; download=1 for a file, otherwise {text} for copying."""
    qs = req.query
    ids = [int(x) for x in (qs.get("ids") or "").split(",") if x.strip().isdigit()]
    qc = integrity.QuoteChecker()
    if ids:
        rows = [db.one("SELECT * FROM notes WHERE id=?", (i,)) for i in ids]
        rows = [r for r in rows if r]
    else:
        w, a = ["n.kind='finding'"], []
        if qs.get("project"):
            w.append("n.id IN (SELECT note_id FROM project_notes WHERE project_id=?)")
            a.append(qs["project"])
        rows = db.q(f"SELECT n.* FROM notes n WHERE {' AND '.join(w)} ORDER BY n.title COLLATE NOCASE", a)
    findings = [_finding(n, qc) for n in rows]
    title = "Findings"
    if qs.get("project"):
        title = "Findings: " + (db.val("SELECT name FROM projects WHERE id=?", (qs["project"],)) or "project")
    fmt = qs.get("format", "md")
    text = findings_text(findings, title)
    if fmt == "docx":
        d = docx.Document(title)
        for line in text.split("\n"):
            h = re.match(r"^(#{1,3}) (.*)$", line)
            if h:
                d.heading(h.group(2), len(h.group(1)))
            elif line.startswith("- "):
                d.bullet(line[2:])
            elif line.strip():
                d.para(line)
        return docx.response(d, "findings.docx")
    if fmt == "txt":
        text = exports._plain(text)
    elif fmt != "md":
        raise HttpError(400, "Unknown format")
    if qs.get("download"):
        return Response(text.encode("utf-8"), ctype="text/markdown; charset=utf-8" if fmt == "md" else "text/plain; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="findings.{fmt}"'})
    return {"text": text}
