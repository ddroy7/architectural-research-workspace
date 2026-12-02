"""Knowledge graph: typed relations between sources, precedents, notes, projects, quotations and free concepts.

Every relation is made or accepted by the user. Its origin says how firm it is: 'manual' (my own connection),
'citation' (a citation I checked in the source), 'detected' (the title or DOI of one library document was found
in the text of another; a suggestion that stays unverified), or 'ai' (a suggestion that needs approval; no AI
creates these yet).
"""
import csv
import io
import json
import re

from . import db, exports, integrity
from .api import need
from .web import HttpError, Response, route

FREE_KINDS = ["concept", "theory", "method", "author"]
LINKED = {"document": "documents", "precedent": "precedents", "note": "notes", "project": "projects", "quotation": "annotations"}
KIND_LABEL = {"concept": "Concept", "theory": "Theory", "method": "Research method", "author": "Author", "document": "Source",
              "precedent": "Precedent", "note": "Note", "project": "Project", "quotation": "Quotation"}
RELATIONS = {"supports": "supports", "contradicts": "contradicts", "cites": "cites", "extends": "extends",
             "applies": "applies", "influences": "influences", "related_to": "related to", "uses_method": "uses method",
             "provides_evidence": "provides evidence for", "comparative_precedent": "comparative precedent of"}
ORIGINS = ["manual", "citation", "detected", "ai"]
ORIGIN_LABEL = {"manual": "my connection", "citation": "verified citation",
                "detected": "detected in text, not verified", "ai": "AI suggestion"}
SUGGESTED = ("ai", "detected")                    # origins that start unapproved


def _resolve(n):
    """Fills label, sub-line and link target of a node from the record it points at."""
    k, rid = n["kind"], n["ref_id"]
    n["missing"] = False
    n["href"] = None
    n["sub"] = ""
    n["year"] = ""
    n["authors"] = ""
    n["projects"] = []
    if k in FREE_KINDS:
        return n
    r = None
    if k == "document":
        r = db.one("SELECT title, filename, authors, year FROM documents WHERE id=?", (rid,))
        if r:
            n["label"] = r["title"] or r["filename"] or "Untitled"
            n["sub"] = exports.cite(r) if (r["authors"] or r["year"]) else ""
            n["year"], n["authors"] = r["year"] or "", r["authors"] or ""
            n["href"] = f"read/{rid}"
            n["projects"] = [x["project_id"] for x in db.q("SELECT project_id FROM project_documents WHERE doc_id=?", (rid,))]
    elif k == "precedent":
        r = db.one("SELECT name, architect, year FROM precedents WHERE id=?", (rid,))
        if r:
            n["label"], n["sub"], n["year"] = r["name"], " · ".join(x for x in (r["architect"], r["year"]) if x), r["year"]
            n["href"] = f"precedents/{rid}"
            n["projects"] = [x["project_id"] for x in db.q("SELECT project_id FROM precedent_projects WHERE precedent_id=?", (rid,))]
    elif k == "note":
        r = db.one("SELECT title, kind FROM notes WHERE id=?", (rid,))
        if r:
            n["label"], n["sub"], n["href"] = r["title"] or "Untitled note", r["kind"], f"notes/{rid}"
            n["projects"] = [x["project_id"] for x in db.q("SELECT project_id FROM project_notes WHERE note_id=?", (rid,))]
    elif k == "project":
        r = db.one("SELECT name, subtitle FROM projects WHERE id=?", (rid,))
        if r:
            n["label"], n["sub"], n["href"], n["projects"] = r["name"], r["subtitle"], f"projects/{rid}", [rid]
    elif k == "quotation":
        r = db.one("""SELECT a.text, a.page_index, a.doc_id, d.title, d.authors, d.year, d.ext FROM annotations a
            JOIN documents d ON d.id=a.doc_id WHERE a.id=?""", (rid,))
        if r:
            t = r["text"] or "Captured region"
            n["label"] = "“" + (t[:70] + "…" if len(t) > 70 else t) + "”"
            n["description"] = r["text"]
            n["sub"] = f"{exports.cite(r)}, {integrity.place(r['ext'], r['page_index'])}"
            n["year"], n["authors"] = r["year"] or "", r["authors"] or ""
            n["href"] = f"read/{r['doc_id']}?page={r['page_index'] + 1}&ann={rid}"
            n["projects"] = [x["project_id"] for x in db.q("SELECT project_id FROM project_documents WHERE doc_id=?", (r["doc_id"],))]
    if not r:
        n["missing"] = True
        n["label"] = n["label"] or f"{KIND_LABEL[k]} no longer available"
    return n


def _node(nid):
    return _resolve(need(db.one("SELECT * FROM kg_nodes WHERE id=?", (nid,)), "Node"))


def _edges():
    rows = db.q("""SELECT e.*, a.text AS quote, a.page_index AS quote_page, a.doc_id AS quote_doc, d.ext AS quote_ext FROM kg_edges e
        LEFT JOIN annotations a ON a.id=e.annotation_id LEFT JOIN documents d ON d.id=a.doc_id ORDER BY e.id""")
    for r in rows:                                    # "PDF page 3" or "section 3", by the file type of the source
        r["quote_place"] = integrity.place(r["quote_ext"], r["quote_page"]) if r["quote_page"] is not None else ""
    return rows


@route("GET", "/api/graph")
def graph(req):
    return {"nodes": [_resolve(n) for n in db.q("SELECT * FROM kg_nodes ORDER BY id")], "edges": _edges(),
            "relations": RELATIONS, "kinds": KIND_LABEL}


@route("POST", "/api/graph/nodes")
def nodes_create(req):
    b = req.body
    k = b.get("kind")
    t = db.now()
    if k in FREE_KINDS:
        label = (b.get("label") or "").strip()
        if not label:
            raise HttpError(400, "Give the node a name")
        dup = db.one("SELECT id FROM kg_nodes WHERE kind=? AND label=? COLLATE NOCASE", (k, label))
        nid = dup["id"] if dup else db.insert("kg_nodes", {"kind": k, "label": label, "description": b.get("description", ""), "created_at": t})
    elif k in LINKED:
        rid = b.get("ref_id")
        need(db.one(f"SELECT id FROM {LINKED[k]} WHERE id=?", (rid,)), KIND_LABEL[k])
        dup = db.one("SELECT id FROM kg_nodes WHERE kind=? AND ref_id=?", (k, rid))
        nid = dup["id"] if dup else db.insert("kg_nodes", {"kind": k, "ref_id": rid, "created_at": t})
    else:
        raise HttpError(400, "Unknown node kind")
    return _node(nid)


@route("PATCH", "/api/graph/nodes/(?P<id>\\d+)")
def nodes_patch(req):
    n = need(db.one("SELECT * FROM kg_nodes WHERE id=?", (req.params["id"],)), "Node")
    b, ch = req.body, {}
    if n["kind"] in FREE_KINDS:
        if "label" in b:
            if not (b["label"] or "").strip():
                raise HttpError(400, "Give the node a name")
            ch["label"] = b["label"].strip()
        if b.get("kind") in FREE_KINDS:
            ch["kind"] = b["kind"]
    if "description" in b and n["kind"] != "quotation":
        ch["description"] = b["description"] or ""
    for k in ("x", "y"):
        if k in b:
            ch[k] = float(b[k]) if b[k] is not None else None
    db.update("kg_nodes", n["id"], ch)
    return _node(n["id"])


@route("POST", "/api/graph/layout")
def layout_save(req):
    """Stores positions after nodes were dragged: {positions: {node_id: [x, y]}}. Empty body resets the layout."""
    pos = req.body.get("positions")
    if pos is None:
        db.run("UPDATE kg_nodes SET x=NULL, y=NULL")
    else:
        for nid, (x, y) in pos.items():
            db.run("UPDATE kg_nodes SET x=?, y=? WHERE id=?", (float(x), float(y), int(nid)))
    return {"ok": True}


@route("DELETE", "/api/graph/nodes/(?P<id>\\d+)")
def nodes_delete(req):
    """Removes the node and its relations from the graph. A linked document, note or precedent is not deleted."""
    db.run("DELETE FROM kg_nodes WHERE id=?", (req.params["id"],))


def _edge_data(b, creating):
    d = {}
    if creating or "relation" in b:
        if b.get("relation") not in RELATIONS:
            raise HttpError(400, "Unknown relationship type")
        d["relation"] = b["relation"]
    if "origin" in b:
        if b["origin"] not in ORIGINS:
            raise HttpError(400, "Unknown origin")
        d["origin"] = b["origin"]
        if creating:
            d["approved"] = 0 if b["origin"] in SUGGESTED else 1
    if "approved" in b:
        d["approved"] = 1 if b["approved"] else 0
    if "note" in b:
        d["note"] = b["note"] or ""
    if "annotation_id" in b:
        if b["annotation_id"]:
            need(db.one("SELECT id FROM annotations WHERE id=?", (b["annotation_id"],)), "Quotation")
        d["annotation_id"] = b["annotation_id"] or None
    return d


@route("POST", "/api/graph/edges")
def edges_create(req):
    b = req.body
    s = need(db.one("SELECT id FROM kg_nodes WHERE id=?", (b.get("source_id"),)), "Source node")
    t = need(db.one("SELECT id FROM kg_nodes WHERE id=?", (b.get("target_id"),)), "Target node")
    if s["id"] == t["id"]:
        raise HttpError(400, "A node cannot be connected to itself")
    d = _edge_data(b, True)
    if db.one("SELECT id FROM kg_edges WHERE source_id=? AND target_id=? AND relation=?", (s["id"], t["id"], d["relation"])):
        raise HttpError(400, "This relationship already exists")
    eid = db.insert("kg_edges", {**d, "source_id": s["id"], "target_id": t["id"], "created_at": db.now()})
    return next(e for e in _edges() if e["id"] == eid)


@route("PATCH", "/api/graph/edges/(?P<id>\\d+)")
def edges_patch(req):
    e = need(db.one("SELECT * FROM kg_edges WHERE id=?", (req.params["id"],)), "Relationship")
    ch = _edge_data(req.body, False)
    if req.body.get("reverse"):
        ch["source_id"], ch["target_id"] = e["target_id"], e["source_id"]
    # What was checked or approved was this relationship, in this direction, with this evidence. When one of
    # them changes, a "verified citation" becomes "my connection" and an approved suggestion needs approval again.
    changed = (("relation" in ch and ch["relation"] != e["relation"]) or "source_id" in ch or
               ("annotation_id" in ch and ch["annotation_id"] != e["annotation_id"]))
    reset = ""
    if changed and e["origin"] == "citation" and ch.get("origin", "citation") == "citation":
        ch["origin"] = "manual"
        reset = "The relationship changed, so it is no longer marked as a citation verified in the source. Check it and mark it again."
    elif changed and e["origin"] in SUGGESTED and e["approved"] and "origin" not in ch:
        ch["approved"] = 0
        reset = "The relationship changed, so the suggestion needs your approval again."
    if reset:
        integrity.unverified("edge", e["id"], f"Relationship \"{e['relation']}\" in the knowledge graph",
                             "The relation, its direction or its evidence quotation was changed.", "graph")
    db.update("kg_edges", e["id"], ch)
    out = next(x for x in _edges() if x["id"] == e["id"])
    if reset:
        out["verification_reset"] = reset
    return out


@route("DELETE", "/api/graph/edges/(?P<id>\\d+)")
def edges_delete(req):
    db.run("DELETE FROM kg_edges WHERE id=?", (req.params["id"],))


# ------------------------------------------------------------------ citations detected in text (no AI)

MIN_TITLE_WORDS, MIN_TITLE_CHARS = 4, 20          # shorter titles would match by accident far too often


def _words(text):
    return re.findall(r"[^\W_]+", (text or "").lower())


def _place(ext, page_index):
    return integrity.place(ext, page_index)


def _dismissed():
    return {tuple(x) for x in db.get_setting("kg_dismissed_citations", [])}


def detect_citations(only_target=None):
    """Finds library documents whose extracted text contains the DOI or the exact title of another library document.

    This is a plain text search. A hit says only that the words are there; it does not prove a citation, and
    citations written differently are not found. Returns one candidate per (citing document, cited document)."""
    targets = db.q("""SELECT id, title, filename, authors, year, doi, sha256, ext, meta_source FROM documents
        WHERE excluded=0 AND ((title IS NOT NULL AND title!='') OR (doi IS NOT NULL AND doi!=''))"""
                   + (" AND id=?" if only_target else ""), (only_target,) if only_target else ())
    info = {d["id"]: d for d in db.q("SELECT id, title, filename, authors, year, sha256, ext FROM documents WHERE excluded=0")}
    fts = db.has_fts5()
    found = {}
    # A DOI carried by several records cannot say which one is cited, unless exactly one of them has it from a
    # firm origin (typed, imported, Crossref, file metadata) and the others only picked it up from their own text.
    doi_all, doi_firm = {}, {}
    for r in db.q("SELECT id, lower(doi) AS doi, meta_source FROM documents WHERE excluded=0 AND doi IS NOT NULL AND doi!=''"):
        doi_all.setdefault(r["doi"], []).append(r["id"])
        if json.loads(r["meta_source"] or "{}").get("doi") != "detected":
            doi_firm.setdefault(r["doi"], []).append(r["id"])

    def hits(words):
        if fts:
            return db.q("""SELECT p.doc_id, p.page_index, snippet(pages_fts, 0, '[[', ']]', ' … ', 24) AS snippet
                FROM pages_fts JOIN pages p ON p.id=pages_fts.rowid WHERE pages_fts MATCH ? ORDER BY p.doc_id, p.page_index
                LIMIT 2000""", ('"' + " ".join(words) + '"',))
        out, needle = [], " ".join(words)             # slow path for a SQLite without FTS5
        for p in db.q("SELECT doc_id, page_index, text FROM pages WHERE text LIKE ?", ("%" + words[0] + "%",)):
            flat = " ".join(_words(p["text"]))
            at = flat.find(needle)
            if at >= 0:
                out.append({"doc_id": p["doc_id"], "page_index": p["page_index"],
                            "snippet": " … " + flat[max(0, at - 80):at] + "[[" + needle + "]]" + flat[at + len(needle):at + len(needle) + 80] + " … "})
        return out

    for t in targets:
        probes = []
        tw = _words(t["title"])
        if len(tw) >= MIN_TITLE_WORDS and len(" ".join(tw)) >= MIN_TITLE_CHARS:
            probes.append(("title", tw))
        dw = _words(t["doi"])
        key = (t["doi"] or "").lower()
        if len(dw) >= 2 and dw[0] == "10" and (doi_all.get(key) == [t["id"]] or doi_firm.get(key) == [t["id"]]):
            probes.append(("doi", dw))
        doi_source = json.loads(t["meta_source"] or "{}").get("doi", "")
        for by, words in probes:
            for h in hits(words):
                src = info.get(h["doc_id"])
                if not src or src["id"] == t["id"]:
                    continue
                if src["sha256"] and src["sha256"] == t["sha256"]:
                    continue                          # a second copy of the same file
                if _words(src["title"]) == tw and tw:
                    continue                          # same work under another record: its own title, not a citation
                c = found.setdefault((src["id"], t["id"]), {"source": src, "target": t, "matches": []})
                if not any(m["by"] == by for m in c["matches"]):
                    c["matches"].append({"by": by, "page_index": h["page_index"], "place": _place(src["ext"], h["page_index"]),
                                         "snippet": h["snippet"], "pages": 1,
                                         # 'detected' = the DOI of the cited record was itself read from its text, unverified
                                         "doi_source": doi_source if by == "doi" else ""})
                else:
                    next(m for m in c["matches"] if m["by"] == by)["pages"] += 1
    return found


def _doc_brief(d):
    return {"id": d["id"], "title": d["title"] or d["filename"] or "Untitled", "cite": exports.cite(d) if (d["authors"] or d["year"]) else ""}


def _cites_pairs():
    """(citing document id, cited document id) of every 'cites' relationship between two source nodes in the graph."""
    return {(r["a"], r["b"]) for r in db.q("""SELECT s.ref_id AS a, t.ref_id AS b FROM kg_edges e
        JOIN kg_nodes s ON s.id=e.source_id JOIN kg_nodes t ON t.id=e.target_id
        WHERE e.relation='cites' AND s.kind='document' AND t.kind='document'""")}


@route("GET", "/api/graph/detect-citations")
def detect_list(req):
    """Candidates for 'cites' relationships. Nothing is written: each candidate must be added by the user."""
    found, have, gone = detect_citations(), _cites_pairs(), _dismissed()
    out = []
    for (a, b), c in found.items():
        if (a, b) in have or (a, b) in gone:
            continue
        out.append({"source": _doc_brief(c["source"]), "target": _doc_brief(c["target"]), "matches": c["matches"]})
    out.sort(key=lambda c: (c["source"]["title"].lower(), c["target"]["title"].lower()))
    return {"candidates": out, "already_in_graph": sum(1 for k in found if k in have),
            "dismissed": sum(1 for k in found if k in gone and k not in have),
            "method": "Plain text search for the DOI or the exact title (at least four words) of each library document "
                      "in the extracted text of the others. No AI. A hit is a suggestion, not a verified citation."}


def _doc_node(doc_id):
    need(db.one("SELECT id FROM documents WHERE id=?", (doc_id,)), "Document")
    n = db.one("SELECT id FROM kg_nodes WHERE kind='document' AND ref_id=?", (doc_id,))
    return n["id"] if n else db.insert("kg_nodes", {"kind": "document", "ref_id": doc_id, "created_at": db.now()})


@route("POST", "/api/graph/detect-citations/accept")
def detect_accept(req):
    """Adds one candidate to the graph as an unapproved relationship of origin 'detected'. The server looks the
    hit up again, so the note always describes what is really in the text."""
    try:
        a, b = int(req.body.get("source_doc")), int(req.body.get("target_doc"))
    except (TypeError, ValueError):
        raise HttpError(400, "Give the citing and the cited document")
    c = detect_citations(only_target=b).get((a, b))
    if not c:
        raise HttpError(400, "The title or DOI is no longer found in the text of that document")
    s, t = _doc_node(a), _doc_node(b)
    if db.one("SELECT id FROM kg_edges WHERE source_id=? AND target_id=? AND relation='cites'", (s, t)):
        raise HttpError(400, "This relationship already exists")
    what = " and ".join("the DOI" if m["by"] == "doi" else "the exact title" for m in c["matches"])
    where = "; ".join(f"{'DOI' if m['by'] == 'doi' else 'title'} first on {m['place']}" for m in c["matches"])
    note = (f"Detected in text, not verified: {what} of the cited source appear{'s' if len(c['matches']) == 1 else ''} "
            f"in the text of the citing document ({where}). Check the passage before relying on it.")
    eid = db.insert("kg_edges", {"source_id": s, "target_id": t, "relation": "cites", "origin": "detected", "approved": 0,
                                 "note": note, "created_at": db.now()})
    return {"edge": next(e for e in _edges() if e["id"] == eid), "source_node": s, "target_node": t}


@route("POST", "/api/graph/detect-citations/dismiss")
def detect_dismiss(req):
    """Remembers that a candidate is not wanted, so it is not offered again. `restore` forgets all dismissals."""
    if req.body.get("restore"):
        db.set_setting("kg_dismissed_citations", [])
        return {"dismissed": 0}
    try:
        pair = (int(req.body.get("source_doc")), int(req.body.get("target_doc")))
    except (TypeError, ValueError):
        raise HttpError(400, "Give the citing and the cited document")
    gone = _dismissed() | {pair}
    db.set_setting("kg_dismissed_citations", sorted(list(x) for x in gone))
    return {"dismissed": len(gone)}


def edge_tag(e):
    """How firm a relationship is, in words. A detected citation is never called verified, approved or not."""
    if e["origin"] == "ai":
        return "AI suggestion, approved" if e["approved"] else "AI suggestion, not approved"
    if e["origin"] == "detected":
        return "detected in text, approved by me" if e["approved"] else "detected in text, not verified, not approved"
    return ORIGIN_LABEL[e["origin"]]


def export_text(fmt, project=None):
    nodes = {n["id"]: _resolve(n) for n in db.q("SELECT * FROM kg_nodes ORDER BY id")}
    edges = _edges()
    if project:
        pid = int(project)
        keep = {i for i, n in nodes.items() if pid in n["projects"]}
        edges = [e for e in edges if e["source_id"] in keep or e["target_id"] in keep]
        used = {e["source_id"] for e in edges} | {e["target_id"] for e in edges} | keep
        nodes = {i: n for i, n in nodes.items() if i in used}
    name = lambda i: nodes[i]["label"]
    if fmt == "json":
        return json.dumps({
            "generated_by": "Research Workspace", "generated_at": db.now(),
            "nodes": [{"id": n["id"], "kind": n["kind"], "label": n["label"], "detail": n["sub"], "description": n["description"]}
                      for n in nodes.values()],
            "relationships": [{"from": e["source_id"], "to": e["target_id"], "relation": RELATIONS[e["relation"]],
                               "origin": ORIGIN_LABEL[e["origin"]], "approved": bool(e["approved"]), "note": e["note"],
                               "evidence_quotation": e["quote"], "evidence_place": e["quote_place"] or None,
                               "evidence_pdf_page": e["quote_page"] + 1 if e["quote_page"] is not None and e["quote_ext"] == "pdf" else None}
                              for e in edges]}, indent=2)
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["from", "from_kind", "relation", "to", "to_kind", "origin", "approved", "note", "evidence_quotation", "evidence_place"])
        for e in edges:
            a, b = nodes[e["source_id"]], nodes[e["target_id"]]
            w.writerow([a["label"], KIND_LABEL[a["kind"]], RELATIONS[e["relation"]], b["label"], KIND_LABEL[b["kind"]],
                        ORIGIN_LABEL[e["origin"]], "yes" if e["approved"] else "no", e["note"], e["quote"] or "",
                        e["quote_place"]])
        return "﻿" + buf.getvalue()
    out = ["# Knowledge graph", "",
           "Relationships are labelled: [my connection], [verified citation], [detected in text, not verified] or "
           "[AI suggestion]. The last two also say whether I approved them. A detected relationship means only that the "
           "title or DOI was found in the text; it was not checked as a citation unless I changed it to verified.", "",
           "## Relationships", ""]
    for e in edges:
        tag = edge_tag(e)
        line = f"- **{name(e['source_id'])}** {RELATIONS[e['relation']]} **{name(e['target_id'])}** [{tag}]"
        if e["note"]:
            line += f". {e['note']}"
        if e["quote"]:
            line += f"\n  - Evidence: \"{e['quote']}\" ({e['quote_place']})"
        out.append(line)
    out += ["", "## Nodes", ""]
    for n in nodes.values():
        out.append(f"- {KIND_LABEL[n['kind']]}: {n['label']}" + (f" ({n['sub']})" if n["sub"] else "") +
                   (f". {n['description']}" if n["description"] and n["kind"] != "quotation" else ""))
    return "\n".join(out) + "\n"


@route("GET", "/api/export/graph")
def export_graph(req):
    fmt = req.query.get("format", "md")
    if fmt not in ("md", "csv", "json"):
        raise HttpError(400, "Unknown format")
    body = export_text(fmt, req.query.get("project"))
    if req.query.get("download"):
        ctype = {"md": "text/markdown; charset=utf-8", "csv": "text/csv; charset=utf-8", "json": "application/json"}[fmt]
        return Response(body.encode("utf-8"), ctype=ctype, headers={"Content-Disposition": f'attachment; filename="knowledge-graph.{fmt}"'})
    return {"text": body}
