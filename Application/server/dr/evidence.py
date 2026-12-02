"""Evidence for literature review and writing: passages found in the texts of the library, citations ready to
paste into another program, and bibliographic records that describe the same work twice.

Nothing here writes text of its own. A passage is an exact piece of the text that was read from the file; a
citation is put together from the library record and says so when a part of it is not verified.
"""
import json
import re

from . import db, exports, integrity
from .api import LIST_COLS, fts_query, need
from .web import HttpError, route

MAX_PASSAGES_PER_PAGE = 3
SENTENCE_REACH = 420                       # how far a passage may run to either side of the hit, in characters


# ------------------------------------------------------------------ passages

def _term_regex(text):
    """A regular expression for the words of a search, matching the way the full-text index does: whole words,
    the last one also as a beginning, a quoted phrase as words in a row."""
    parts = re.findall(r'"([^"]+)"|(\S+)', text or "")
    terms = [(p or w, bool(p)) for p, w in parts if re.search(r"\w", p or w)]
    out = []
    for i, (t, phrase) in enumerate(terms):
        words = re.findall(r"[^\W_]+", t)
        if not words:
            continue
        rx = r"[\W_]+".join(re.escape(w) for w in words)
        out.append(r"(?<![^\W_])" + rx + (r"[^\W_]*" if i == len(terms) - 1 and not phrase else r"(?![^\W_])"))
    return re.compile("|".join(out), re.I) if out else None


def _sentence(text, start, end):
    """The sentence (or line group) around text[start:end], as positions in `text`. Exact text, nothing added."""
    lo = max(0, start - SENTENCE_REACH)
    back = text[lo:start]
    cut = max(back.rfind(". "), back.rfind(".\n"), back.rfind("? "), back.rfind("! "), back.rfind("\n\n"), back.rfind("?\n"), back.rfind("!\n"))
    a = lo + cut + 2 if cut >= 0 else lo
    # A short line of its own before the sentence is a heading, not its beginning (lines inside a paragraph are long).
    heads = [m for m in re.finditer(r"(?m)^(.{1,44})\n", text[a:start]) if not re.search(r"[,;:\-\u2010\u2013]\s*$", m.group(1))]
    if heads:
        a += heads[-1].end()
    hi = min(len(text), end + SENTENCE_REACH)
    m = re.search(r"[.!?](?=\s|$)|\n\n", text[end:hi])
    b = end + m.end() if m else hi
    while a < b and text[a].isspace():
        a += 1
    while b > a and text[b - 1].isspace():
        b -= 1
    return a, b


def passages_in(text, rx):
    """Up to a few exact passages of one page that contain the searched words."""
    out, last = [], -1
    for m in rx.finditer(text):
        if m.start() < last:
            continue
        a, b = _sentence(text, m.start(), m.end())
        last = b
        piece = text[a:b]
        out.append({"start": a, "end": b, "text": re.sub(r"\s+", " ", piece).strip(),
                    "hits": [[x.start(), x.end()] for x in rx.finditer(re.sub(r"\s+", " ", piece).strip())]})
        if len(out) >= MAX_PASSAGES_PER_PAGE:
            break
    return out


@route("GET", "/api/passages")
def passages(req):
    """Searches the text of every indexed document and returns the passages themselves, each with its source,
    author, year and place in the file. Filters: project, doc (one document), type, year_from, year_to.
    sort=relevance (default) or document. Paged with limit and offset; `total` counts all matching pages."""
    qs = req.query
    text = (qs.get("q") or "").strip()
    fq, rx = fts_query(text), _term_regex(text)
    if not fq or rx is None:
        return {"total": 0, "documents": 0, "items": [], "q": text}
    if not db.has_fts5():
        raise HttpError(400, "This search needs the full-text index (SQLite FTS5), which this Python does not have.")
    w, a = ["pages_fts MATCH ?", "d.excluded=0"], [fq]
    if qs.get("project"):
        w.append("d.id IN (SELECT doc_id FROM project_documents WHERE project_id=?)")
        a.append(qs["project"])
    if qs.get("doc"):
        w.append("d.id=?")
        a.append(qs["doc"])
    if qs.get("type"):
        w.append("d.doc_type=?")
        a.append(qs["type"])
    if qs.get("year_from"):
        w.append("CAST(d.year AS INTEGER)>=?")
        a.append(qs["year_from"])
    if qs.get("year_to"):
        w.append("d.year!='' AND CAST(d.year AS INTEGER)<=?")
        a.append(qs["year_to"])
    where = " AND ".join(w)
    base = "FROM pages_fts JOIN pages p ON p.id=pages_fts.rowid JOIN documents d ON d.id=p.doc_id WHERE " + where
    total = db.val("SELECT COUNT(*) " + base, a)
    n_docs = db.val("SELECT COUNT(DISTINCT p.doc_id) " + base, a)
    order = "d.authors COLLATE NOCASE, d.year, d.title COLLATE NOCASE, p.doc_id, p.page_index" if qs.get("sort") == "document" else "bm25(pages_fts), p.doc_id, p.page_index"
    limit, offset = max(1, min(req.int("limit", 40), 200)), max(0, req.int("offset", 0))
    rows = db.q(f"""SELECT p.doc_id, p.page_index, p.label, p.text, d.title, d.filename, d.authors, d.year, d.ext, d.doc_type,
        d.status, d.meta_source, snippet(pages_fts, 0, '[[', ']]', ' … ', 24) AS snippet {base} ORDER BY {order} LIMIT ? OFFSET ?""",
                a + [limit, offset])
    saved = {}
    for r in rows:
        src = json.loads(r.pop("meta_source") or "{}")
        page_text = r.pop("text")
        r["place"] = integrity.place(r["ext"], r["page_index"])
        r["cite"] = exports.cite(r) if (r["authors"] or r["year"]) else ""
        r["unverified_metadata"] = sorted(k for k in ("authors", "year", "title") if src.get(k) in exports.UNVERIFIED_ORIGINS and r.get(k))
        r["passages"] = passages_in(page_text, rx)      # empty when the index matched in a way the plain search cannot show
        key = (r["doc_id"], r["page_index"])
        if key not in saved:
            saved[key] = [integrity.letters(x["text"]) for x in db.q(
                "SELECT text FROM annotations WHERE doc_id=? AND page_index=? AND kind IN ('quote','highlight')", key)]
        for p in r["passages"]:
            p["saved"] = integrity.letters(p["text"]) in saved[key]
    return {"total": total, "documents": n_docs, "items": rows, "q": text, "limit": limit, "offset": offset,
            "note": "Passages are exact pieces of the text that was read from the files. That text can contain reading "
                    "errors (hyphenation, columns, scanned pages). Check the wording on the page before you quote it."}


# ------------------------------------------------------------------ citations to paste elsewhere

def _in_text(d):
    """(Author, Year) the way the application writes it everywhere, without the brackets."""
    return exports.cite(d).replace(" (", ", ").rstrip(")")


def citation_of(a, d, check=None):
    """One saved quotation as text for another program, and what the user should know about it.
    A printed page number is used only when it was verified; otherwise the place in the file is given and named."""
    warnings = []
    src = json.loads(d["meta_source"] or "{}") if isinstance(d["meta_source"], str) else (d["meta_source"] or {})
    weak = sorted(k for k in ("authors", "year") if src.get(k) in exports.UNVERIFIED_ORIGINS and d.get(k))
    title = d["title"] or d["filename"] or "Untitled"
    if not d["authors"] or not d["year"]:
        warnings.append(f"“{title}”: {'author' if not d['authors'] else 'year'} is not recorded in the library record.")
    if weak:
        warnings.append(f"“{title}”: {' and '.join('author' if k == 'authors' else k for k in weak)} read automatically from the file, not verified.")
    ref = _in_text(d)
    if a["printed_page"] and a["printed_verified"]:
        ref += f", p. {a['printed_page']}"
    else:
        where = integrity.place(d["ext"], a["page_index"])
        if d["ext"] == "pdf":
            ref += f", {where}; printed page not verified"
            warnings.append(f"“{title}”: the printed page number is not verified, so the position in the PDF file is given instead.")
        elif where != "image":
            ref += f", {where}"
    state = (check or {}).get("state")
    if state in ("other_page", "not_found"):
        warnings.append(f"“{title}”: " + integrity.check_words(check, d["ext"]) + ".")
    wording = re.sub(r"\s+", " ", a["text"] or "").strip()
    return {"annotation_id": a["id"], "doc_id": d["id"], "quotation": f"“{wording}” ({ref})" if wording else f"({ref})",
            "citation": f"({ref})", "reference": exports._source_line(d), "kind": a["kind"], "warnings": warnings}


@route("POST", "/api/citations")
def citations(req):
    """Text for pasting. Body: annotation_ids (saved quotations) and/or doc_ids (sources without a quotation);
    format: quotation (wording with citation), citation (the bracket only) or reference (bibliography line);
    with_references adds the list of sources below the quotations."""
    b = req.body
    fmt = b.get("format") or "quotation"
    if fmt not in ("quotation", "citation", "reference"):
        raise HttpError(400, "Unknown format")
    items, docs, qc = [], {}, integrity.QuoteChecker()
    for aid in b.get("annotation_ids") or []:
        a = db.one("SELECT * FROM annotations WHERE id=?", (aid,))
        if not a:
            continue
        d = docs.get(a["doc_id"]) or need(db.one("SELECT * FROM documents WHERE id=?", (a["doc_id"],)), "Document")
        docs[d["id"]] = d
        items.append(citation_of(a, d, qc.check(a["doc_id"], a["page_index"], a["text"], a["kind"])))
    for did in b.get("doc_ids") or []:
        d = docs.get(int(did)) or db.one("SELECT * FROM documents WHERE id=?", (did,))
        if d:
            docs[d["id"]] = d
            if not any(i["doc_id"] == d["id"] for i in items):
                c = citation_of({"id": None, "printed_page": None, "printed_verified": 0, "page_index": 0, "text": "", "kind": "source"},
                                {**d, "ext": ""}, None)
                c.update(quotation=f"({_in_text(d)})", citation=f"({_in_text(d)})")
                c["warnings"] = [w for w in c["warnings"] if "printed page" not in w]
                items.append(c)
    if not items:
        raise HttpError(400, "Nothing to cite")
    refs = [exports._source_line(d) for d in sorted(docs.values(), key=lambda d: ((d["authors"] or "~").lower(), d["year"] or ""))]
    if fmt == "reference":
        lines = refs
    else:
        lines = [i[fmt] for i in items]
        if b.get("with_references"):
            lines += ["", "Sources"] + refs
    warnings = list(dict.fromkeys(w for i in items for w in i["warnings"]))
    return {"text": "\n\n".join(lines) if fmt == "quotation" and not b.get("with_references") else "\n".join(lines),
            "items": items, "references": refs, "warnings": warnings}


# ------------------------------------------------------------------ the same work recorded twice

def _doi(v):
    return re.sub(r"^https?://(dx\.)?doi\.org/", "", (v or "").strip().lower()).rstrip(".")


def _isbn(v):
    s = re.sub(r"[^0-9xX]", "", v or "").upper()
    return s if len(s) in (10, 13) else ""


def _surname(authors):
    a = exports.split_authors(authors)
    return exports._norm(a[0].split(",")[0].split()[-1] if a and a[0].strip() else "") if a else ""


def _not_duplicates():
    return {tuple(x) for x in db.get_setting("bib_not_duplicates", [])}


def bib_duplicates():
    """Groups of library records that seem to describe the same work: the same DOI, the same ISBN, or the same
    title with a year and first author that do not contradict each other. A suggestion to look at, never acted on."""
    docs = db.q(f"""SELECT {LIST_COLS}, d.isbn, f.label AS folder_label,
        (SELECT COUNT(*) FROM annotations a WHERE a.doc_id=d.id) AS n_annotations
        FROM documents d LEFT JOIN folders f ON f.id=d.folder_id WHERE d.excluded=0 AND d.index_state!='unsupported'""")
    by = {}
    for d in docs:
        d["meta_source"] = json.loads(d["meta_source"] or "{}")
        if _doi(d["doi"]):
            by.setdefault(("doi", _doi(d["doi"])), []).append(d)
        if _isbn(d["isbn"]) and d["doc_type"] not in ("chapter",):     # chapters of one book share its ISBN
            by.setdefault(("isbn", _isbn(d["isbn"])), []).append(d)
        t = exports._norm(d["title"])
        if len(t) > 12:
            by.setdefault(("title", t), []).append(d)
    skip, seen, groups = _not_duplicates(), set(), []
    for (reason, key), members in sorted(by.items(), key=lambda kv: {"doi": 0, "isbn": 1, "title": 2}[kv[0][0]]):
        if len(members) < 2:
            continue
        if reason == "title":                                         # the same title alone is weak: years and authors must agree
            keep = []
            for d in members:
                others = [o for o in members if o is not d]
                if any((not d["year"] or not o["year"] or d["year"] == o["year"]) and
                       (not _surname(d["authors"]) or not _surname(o["authors"]) or _surname(d["authors"]) == _surname(o["authors"]))
                       for o in others):
                    keep.append(d)
            members = keep
        ids = tuple(sorted(d["id"] for d in members))
        pairs = [(x, y) for i, x in enumerate(ids) for y in ids[i + 1:]]
        if len(ids) < 2 or ids in seen or all(p in skip for p in pairs):
            continue
        seen.add(ids)
        same_file = len({d["sha256"] for d in members if d["sha256"]}) == 1 and all(d["sha256"] for d in members)
        groups.append({"reason": reason, "key": key if reason != "title" else members[0]["title"], "same_file": same_file,
                       "documents": sorted(members, key=lambda d: (d["status"] != "present", d["id"]))})
    for g in groups:                                  # what hangs on each record, so that the choice can be made knowingly
        for d in g["documents"]:
            if "projects" not in d:
                d["projects"] = [r["project_id"] for r in db.q("SELECT project_id FROM project_documents WHERE doc_id=?", (d["id"],))]
                d["tags"] = [r["name"] for r in db.q("SELECT t.name FROM document_tags dt JOIN tags t ON t.id=dt.tag_id WHERE dt.doc_id=?", (d["id"],))]
                d["work"] = integrity.doc_work(d["id"])
    return groups


@route("GET", "/api/duplicates/bibliographic")
def bib_duplicates_list(req):
    g = bib_duplicates()
    return {"groups": g, "method": "Records with the same DOI, the same ISBN, or the same title where year and first author do "
                                   "not contradict each other. Records are never merged or removed without your decision."}


@route("POST", "/api/duplicates/bibliographic/dismiss")
def bib_duplicates_dismiss(req):
    """Remembers that these records are different works, so the group is not shown again."""
    ids = sorted(int(x) for x in req.body.get("ids") or [])
    cur = _not_duplicates()
    cur.update((x, y) for i, x in enumerate(ids) for y in ids[i + 1:])
    db.set_setting("bib_not_duplicates", sorted(list(p) for p in cur))
    return {"ok": True}


@route("POST", "/api/documents/(?P<id>\\d+)/merge-into")
def merge_reference(req):
    """Merges a reference WITHOUT a file into another record of the same work. Everything that points at the
    reference (projects, tags, collections, literature rows, reading list entries, precedent sources, publications,
    graph node, notes, tasks) then points at the other record; empty bibliographic fields of that record are
    filled from the reference, keeping their origin. Records that have a file are never merged: their
    annotations belong to the pages of that file."""
    src = need(db.one("SELECT * FROM documents WHERE id=?", (req.params["id"],)), "Document")
    try:
        dst_id = int(req.body.get("target"))
    except (TypeError, ValueError):
        raise HttpError(400, "Choose the record to keep")
    dst = need(db.one("SELECT * FROM documents WHERE id=?", (dst_id,)), "Record to keep")
    if src["id"] == dst["id"]:
        raise HttpError(400, "Choose two different records")
    if src["status"] != "nofile":
        raise HttpError(400, "Only a reference without a file can be merged into another record. A record with a file keeps "
                             "its own annotations and pages; exclude or remove the other copy of the file instead.")
    clash = db.q("""SELECT m.name FROM lr_rows a JOIN lr_rows b ON b.matrix_id=a.matrix_id JOIN lr_matrices m ON m.id=a.matrix_id
        WHERE a.doc_id=? AND b.doc_id=?""", (src["id"], dst["id"]))
    if clash:
        raise HttpError(400, "Both records are rows of the literature review “%s”. Remove one of the two rows there first, "
                             "so that no cell text is lost." % clash[0]["name"])
    moved = {}
    with db.tx():
        c = db.conn()
        for table, col in integrity.doc_reference_tables():
            n = c.execute(f"UPDATE OR IGNORE {table} SET {col}=? WHERE {col}=?", (dst["id"], src["id"])).rowcount
            if n:
                moved[table] = moved.get(table, 0) + n
        s_node = c.execute("SELECT id FROM kg_nodes WHERE kind='document' AND ref_id=?", (src["id"],)).fetchone()
        d_node = c.execute("SELECT id FROM kg_nodes WHERE kind='document' AND ref_id=?", (dst["id"],)).fetchone()
        if s_node and d_node:
            c.execute("UPDATE OR IGNORE kg_edges SET source_id=? WHERE source_id=?", (d_node[0], s_node[0]))
            c.execute("UPDATE OR IGNORE kg_edges SET target_id=? WHERE target_id=?", (d_node[0], s_node[0]))
            c.execute("DELETE FROM kg_edges WHERE source_id=target_id")
            c.execute("DELETE FROM kg_nodes WHERE id=?", (s_node[0],))
        elif s_node:
            c.execute("UPDATE kg_nodes SET ref_id=? WHERE id=?", (dst["id"], s_node[0]))
        s_src, d_src, fill = json.loads(src["meta_source"] or "{}"), json.loads(dst["meta_source"] or "{}"), {}
        weak = ("filename", "file", "detected")
        for k in ("title", "authors", "year", "publisher", "journal", "doi", "isbn", "abstract", "keywords", "source_url"):
            if src[k] and (not dst[k] or (d_src.get(k) in weak and s_src.get(k) not in weak and s_src.get(k))):
                fill[k] = src[k]
                d_src[k] = s_src.get(k, "manual")
        if dst["doc_type"] == "unclassified" and src["doc_type"] != "unclassified":
            fill["doc_type"] = src["doc_type"]
        if fill:
            fill["meta_source"], fill["updated_at"] = json.dumps(d_src), db.now()
            c.execute("UPDATE documents SET %s WHERE id=?" % ",".join(f"{k}=?" for k in fill), list(fill.values()) + [dst["id"]])
        c.execute("DELETE FROM documents WHERE id=?", (src["id"],))
    return {"ok": True, "kept": dst["id"], "moved": moved, "filled": sorted(k for k in fill if k not in ("meta_source", "updated_at"))}
