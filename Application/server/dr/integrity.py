"""Research integrity helpers shared by every module.

- place(): how a position in a file is called. Only a PDF has "PDF pages".
- Verification: a tick that says "I checked this" must not outlive a change to what was checked. Every automatic
  removal of such a tick is written to `verification_log`, so that nothing is unverified silently.
- Quotation check: is the saved wording still on its page in the text read from the file?

Nothing here guesses or repairs content. It only removes a claim of verification or reports a mismatch.
"""
import re
import unicodedata

from . import db, extract

LOG_KEEP = 3000


def place(ext, page_index, short=False):
    """Words for a position in a file. `page_index` is 0-based. Only PDFs have PDF pages; an EPUB, Word, text or
    Markdown file has sections; an image is one picture."""
    ext = (ext or "").lower().lstrip(".")
    n = (page_index or 0) + 1
    if ext == "pdf":
        return f"PDF p. {n}" if short else f"PDF page {n}"
    if ext in extract.IMAGE_EXT:
        return "image"
    if not ext:
        return f"position {n} in the file"
    return f"section {n}"


def place_kind(ext):
    ext = (ext or "").lower().lstrip(".")
    if ext == "pdf":
        return "PDF page"
    if ext in extract.IMAGE_EXT:
        return "image"
    return "section" if ext else "position in the file"


# ------------------------------------------------------------------ verification log

def unverified(kind, ref, label, reason, href=""):
    """Records that the application removed a verification by itself, and why."""
    db.insert("verification_log", {"ts": db.now(), "kind": kind, "ref": str(ref), "label": (label or "")[:300],
                                   "href": href or "", "reason": reason})
    db.run("DELETE FROM verification_log WHERE id < (SELECT MAX(id) FROM verification_log) - ?", (LOG_KEEP,))


def log_rows(limit=200, offset=0):
    return {"total": db.val("SELECT COUNT(*) FROM verification_log"),
            "items": db.q("SELECT * FROM verification_log ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset))}


def keeps(old_flag, new_flag_given, changed):
    """The rule used everywhere: when the checked content changed, an existing verification is dropped, whatever
    the request says about the flag. A request may set the flag together with a change only when the item was
    not verified before (the user ticks it for the new content)."""
    return not (changed and old_flag)


# ------------------------------------------------------------------ what depends on a saved quotation

def annotation_changed(aid, reason):
    """A saved quotation was deleted, or its page reference changed. Everything that was marked verified with
    this quotation as its evidence loses that mark. Returns how many marks were removed."""
    n = 0
    for r in db.q("""SELECT s.precedent_id, s.field_id, p.name, f.label FROM pr_sources s
            JOIN pr_answers a ON a.precedent_id=s.precedent_id AND a.field_id=s.field_id
            JOIN precedents p ON p.id=s.precedent_id JOIN pr_fields f ON f.id=s.field_id
            WHERE s.annotation_id=? AND a.status='verified'""", (aid,)):
        db.run("UPDATE pr_answers SET status='unverified' WHERE precedent_id=? AND field_id=?", (r["precedent_id"], r["field_id"]))
        unverified("answer", f"{r['precedent_id']}:{r['field_id']}", f"{r['name']}: {r['label']}", reason, f"precedents/{r['precedent_id']}")
        n += 1
    for r in db.q("""SELECT q.row_id, q.column_id, m.id AS matrix_id, m.name, col.label, d.title FROM lr_cell_quotes q
            JOIN lr_cells c ON c.row_id=q.row_id AND c.column_id=q.column_id JOIN lr_rows r ON r.id=q.row_id
            JOIN lr_matrices m ON m.id=r.matrix_id JOIN lr_columns col ON col.id=q.column_id JOIN documents d ON d.id=r.doc_id
            WHERE q.annotation_id=? AND c.verified=1""", (aid,)):
        db.run("UPDATE lr_cells SET verified=0 WHERE row_id=? AND column_id=?", (r["row_id"], r["column_id"]))
        unverified("cell", f"{r['row_id']}:{r['column_id']}", f"{r['name']}: {r['title'] or 'Untitled'}, {r['label']}", reason, f"literature/{r['matrix_id']}")
        n += 1
    for r in db.q("SELECT id, relation FROM kg_edges WHERE annotation_id=? AND origin='citation'", (aid,)):
        db.run("UPDATE kg_edges SET origin='manual' WHERE id=?", (r["id"],))
        unverified("edge", r["id"], f"Relationship \"{r['relation']}\" in the knowledge graph", reason, "graph")
        n += 1
    if _has_table("note_evidence"):
        for r in db.q("""SELECT DISTINCT n.id, n.title FROM note_evidence e JOIN notes n ON n.id=e.note_id
                WHERE e.annotation_id=? AND n.verified=1""", (aid,)):
            db.run("UPDATE notes SET verified=0 WHERE id=?", (r["id"],))
            unverified("note", r["id"], r["title"] or "Untitled note", reason, f"notes/{r['id']}")
            n += 1
    return n


def linked_text_changed(kind, a, b, reason):
    """A literature review cell (row a, column b) or a precedent answer (precedent a, criterion b) was rewritten.
    Findings that were ticked as verified with it as evidence are unverified again."""
    if not _has_table("note_evidence"):
        return 0
    cols = ("row_id", "column_id") if kind == "cell" else ("precedent_id", "field_id")
    n = 0
    for r in db.q(f"""SELECT DISTINCT n.id, n.title FROM note_evidence e JOIN notes n ON n.id=e.note_id
            WHERE e.kind=? AND e.{cols[0]}=? AND e.{cols[1]}=? AND n.verified=1""", (kind, a, b)):
        db.run("UPDATE notes SET verified=0 WHERE id=?", (r["id"],))
        unverified("note", r["id"], r["title"] or "Untitled finding", reason, f"notes/{r['id']}")
        n += 1
    return n


def _has_table(name):
    return bool(db.val("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)))


# ------------------------------------------------------------------ is the saved wording on its page?

def letters(text):
    """Letters and digits only, lower case, ligatures resolved. Line breaks, hyphenation at a line end, spacing
    and punctuation differ between the page as shown and the text read from the file; the letters do not."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text or "").lower())


class QuoteChecker:
    """Checks saved wording against the extracted page text. One instance per request keeps what it has read."""

    def __init__(self):
        self._page, self._doc = {}, {}

    def _page_letters(self, doc_id, page_index):
        key = (doc_id, page_index)
        if key not in self._page:
            t = db.val("SELECT text FROM pages WHERE doc_id=? AND page_index=?", key)
            self._page[key] = None if t is None else letters(t)
        return self._page[key]

    def _doc_pages(self, doc_id):
        if doc_id not in self._doc:
            self._doc[doc_id] = [(r["page_index"], letters(r["text"])) for r in
                                 db.q("SELECT page_index, text FROM pages WHERE doc_id=? ORDER BY page_index", (doc_id,))]
        return self._doc[doc_id]

    def check(self, doc_id, page_index, text, kind="quote"):
        """{"state": ...} where state is
        none        nothing to compare (a bookmark, a page comment, a captured picture, or very short wording)
        no_text     the page has no extracted text (scanned page, or the file was not indexed)
        found       the wording stands on this page in the extracted text
        other_page  not on this page, but on the page given in "page_index"
        not_found   not in the extracted text of this file"""
        if kind not in ("quote", "highlight"):
            return {"state": "none"}
        want = letters(text)
        if len(want) < 8:
            return {"state": "none"}
        have = self._page_letters(doc_id, page_index)
        if have is None or not have:
            return {"state": "no_text"}
        if want in have:
            return {"state": "found"}
        for pi, t in self._doc_pages(doc_id):
            if pi != page_index and want in t:
                return {"state": "other_page", "page_index": pi}
        return {"state": "not_found"}


CHECK_TEXT = {
    "found": "wording found on this page in the text read from the file",
    "other_page": "wording NOT on this page in the text read from the file; it stands at {where}",
    "not_found": "wording NOT found in the text read from the file; check it against the original",
    "no_text": "this page has no readable text in the file (scanned); wording could not be checked",
}


def check_words(chk, ext):
    """One sentence for exports, or '' when there is nothing to say."""
    s = CHECK_TEXT.get((chk or {}).get("state"))
    if not s:
        return ""
    return s.format(where=place(ext, chk.get("page_index", 0)))


def file_changed(doc):
    """Called by the indexer after it read a file again whose content had changed. A printed page number that was
    ticked as verified stays ticked only when the quoted wording still stands on the same page."""
    rows = db.q("SELECT id, kind, page_index, text, printed_page, printed_verified FROM annotations WHERE doc_id=?", (doc["id"],))
    if not rows:
        return 0
    qc, n_pages, lost, moved = QuoteChecker(), db.val("SELECT COUNT(*) FROM pages WHERE doc_id=?", (doc["id"],)), 0, 0
    title = doc.get("title") or doc.get("filename") or "Untitled"
    for a in rows:
        chk = qc.check(doc["id"], a["page_index"], a["text"], a["kind"])
        gone = chk["state"] in ("other_page", "not_found") or a["page_index"] >= (n_pages or 0)
        if gone:
            moved += 1
        if gone and a["printed_verified"]:
            why = "The file changed and the wording is no longer on " + place(doc.get("ext"), a["page_index"]) + "."
            db.run("UPDATE annotations SET printed_verified=0 WHERE id=?", (a["id"],))
            unverified("annotation", a["id"], f"{title}: \"{(a['text'] or '')[:80]}\"", why,
                       f"read/{doc['id']}?page={a['page_index'] + 1}&ann={a['id']}")
            annotation_changed(a["id"], why)
            lost += 1
    if moved:
        db.log("warn", f"The file changed: {moved} saved quotation(s) or highlight(s) are no longer found on their page. "
                       f"{lost} verified page number(s) were set back to unverified. Nothing was deleted.",
               doc.get("folder_id"), doc.get("rel_path"))
    return moved


# ------------------------------------------------------------------ what a library record carries

DERIVED = {"pages", "ai_chunks", "ai_index", "doc_outline"}     # rebuilt from the file; not the user's work


def doc_reference_tables():
    """(table, column) of every column that points at documents.id, read from the database itself, so that a
    table added later is covered without touching this list."""
    out = []
    for t in db.q("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE '%_fts%'"):
        if t["name"] in DERIVED:
            continue
        for fk in db.conn().execute(f"PRAGMA foreign_key_list({t['name']})").fetchall():
            if fk[2] == "documents":
                out.append((t["name"], fk[3]))
    return out


def referenced_doc_ids():
    """Library records that carry work of the user anywhere in the application."""
    ids = set()
    for table, col in doc_reference_tables():
        ids.update(r[0] for r in db.conn().execute(f"SELECT DISTINCT {col} FROM {table} WHERE {col} IS NOT NULL"))
    ids.update(r[0] for r in db.conn().execute("SELECT ref_id FROM kg_nodes WHERE kind='document' AND ref_id IS NOT NULL"))
    return ids


WORK_LABEL = {"annotations": "annotations and quotations", "lr_rows": "literature review rows (with their cells)",
              "reading_items": "reading list entries", "pr_sources": "precedent sources", "pr_images": "precedent pictures",
              "publication_documents": "publication links", "iv_media": "interview recordings", "iv_interviews": "interview transcripts",
              "notes": "notes (kept, but unlinked)", "tasks": "tasks (kept, but unlinked)", "project_documents": "project memberships",
              "ai_chats": "assistant conversations", "wd_links": "working document evidence links",
              "note_evidence": "evidence links of findings"}


def doc_work(doc_id):
    """What would be lost or unlinked if this record were removed: {words: count}."""
    out = {}
    for table, col in doc_reference_tables():
        if table in ("document_tags", "collection_documents", "zotero_links", "ai_suggestions", "wd_files"):
            continue
        n = db.val(f"SELECT COUNT(*) FROM {table} WHERE {col}=?", (doc_id,))
        if n:
            key = WORK_LABEL.get(table, table)
            out[key] = out.get(key, 0) + n
    return out
