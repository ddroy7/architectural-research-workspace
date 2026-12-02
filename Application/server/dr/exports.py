"""Bibliography import/export, annotation export, research context packages, full human-readable export."""
import csv
import io
import json
import os
import re
import time
import zipfile

from . import db, integrity, paths

BIB_TYPE = {"book": "book", "chapter": "incollection", "journal": "article", "conference": "inproceedings",
            "dissertation": "phdthesis", "report": "techreport"}
RIS_TYPE = {"book": "BOOK", "chapter": "CHAP", "journal": "JOUR", "conference": "CONF", "dissertation": "THES",
            "report": "RPRT", "website": "ELEC"}
BIB_TO_TYPE = {v: k for k, v in BIB_TYPE.items()}
BIB_TO_TYPE.update({"inbook": "chapter", "mastersthesis": "dissertation", "proceedings": "conference",
                    "online": "website"})
RIS_TO_TYPE = {v: k for k, v in RIS_TYPE.items()}


def split_authors(s):
    return [a.strip() for a in re.split(r";|\band\b", s or "") if a.strip()]


def _key(d):
    a = split_authors(d.get("authors"))
    last = (a[0].split(",")[0] if "," in a[0] else a[0].split()[-1]) if a else "anon"
    word = next(iter(re.findall(r"[A-Za-z]{4,}", d.get("title") or "")), "untitled")
    return re.sub(r"[^A-Za-z0-9]", "", f"{last}{d.get('year') or ''}{word.lower()}") + f"_{d['id']}"


def bibtex(docs):
    out = []
    for d in docs:
        f = [("title", d["title"]), ("author", " and ".join(split_authors(d["authors"]))), ("year", d["year"]),
             ("journal", d["journal"]), ("publisher", d["publisher"]), ("doi", d["doi"]), ("isbn", d["isbn"]),
             ("url", d["source_url"]), ("abstract", d["abstract"]), ("keywords", d["keywords"])]
        body = ",\n".join(f"  {k} = {{{v}}}" for k, v in f if v)
        out.append(f"@{BIB_TYPE.get(d['doc_type'], 'misc')}{{{_key(d)},\n{body}\n}}")
    return "\n\n".join(out) + "\n"


def ris(docs):
    out = []
    for d in docs:
        lines = [("TY", RIS_TYPE.get(d["doc_type"], "GEN")), ("TI", d["title"])]
        lines += [("AU", a) for a in split_authors(d["authors"])]
        lines += [("PY", d["year"]), ("JO", d["journal"]), ("PB", d["publisher"]), ("DO", d["doi"]), ("SN", d["isbn"]),
                  ("UR", d["source_url"]), ("AB", d["abstract"])]
        lines += [("KW", k.strip()) for k in re.split(r"[;,]", d["keywords"] or "") if k.strip()]
        out.append("\n".join(f"{k}  - {v}" for k, v in lines if v) + "\nER  - ")
    return "\n\n".join(out) + "\n"


def crossref_fields(m):
    def first(x):
        return x[0] if isinstance(x, list) and x else (x if isinstance(x, str) else "")
    year = ""
    for k in ("published-print", "published", "issued", "published-online"):
        try:
            year = str(m[k]["date-parts"][0][0])
            break
        except (KeyError, IndexError, TypeError):
            continue
    authors = "; ".join(", ".join(filter(None, [a.get("family"), a.get("given")])) or a.get("name", "")
                        for a in m.get("author", []))
    kind = {"journal-article": "journal", "book": "book", "monograph": "book", "book-chapter": "chapter",
            "proceedings-article": "conference", "dissertation": "dissertation", "report": "report"}.get(m.get("type"))
    f = {"title": first(m.get("title")), "authors": authors, "year": year, "journal": first(m.get("container-title")),
         "publisher": m.get("publisher", ""), "doi": m.get("DOI", ""), "isbn": first(m.get("ISBN")),
         "abstract": re.sub(r"<[^>]+>", "", m.get("abstract", "")).strip()}
    if kind:
        f["doc_type"] = kind
    return {k: v for k, v in f.items() if v}


# ---- import

def _parse_bibtex(text):
    entries, i = [], 0
    while True:
        m = re.compile(r"@(\w+)\s*\{\s*([^,\s]*)\s*,").search(text, i)
        if not m:
            break
        depth, j = 1, m.end()
        while j < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[j], 0)
            j += 1
        body, i = text[m.end():j - 1], j
        if m.group(1).lower() in ("comment", "string", "preamble"):
            continue
        fields, k = {}, 0
        fm = re.compile(r"\s*([\w-]+)\s*=\s*")
        while True:
            f = fm.match(body, k)
            if not f:
                nxt = body.find(",", k)
                if nxt < 0:
                    break
                k = nxt + 1
                continue
            k = f.end()
            if k < len(body) and body[k] == "{":
                d, e = 1, k + 1
                while e < len(body) and d:
                    d += {"{": 1, "}": -1}.get(body[e], 0)
                    e += 1
                v = body[k + 1:e - 1]
            elif k < len(body) and body[k] == '"':
                e = body.find('"', k + 1)
                e = len(body) if e < 0 else e + 1
                v = body[k + 1:e - 1]
            else:
                e = body.find(",", k)
                e = len(body) if e < 0 else e
                v = body[k:e]
            fields[f.group(1).lower()] = re.sub(r"\s+", " ", v.replace("{", "").replace("}", "")).strip()
            k = e
        entries.append({
            "doc_type": BIB_TO_TYPE.get(m.group(1).lower(), "unclassified"), "title": fields.get("title", ""),
            "authors": "; ".join(split_authors(fields.get("author", ""))),
            "year": (re.search(r"\d{4}", fields.get("year") or fields.get("date") or "") or [""])[0],
            "journal": fields.get("journal") or fields.get("journaltitle") or fields.get("booktitle", ""),
            "publisher": fields.get("publisher", ""), "doi": fields.get("doi", ""), "isbn": fields.get("isbn", ""),
            "source_url": fields.get("url", ""), "abstract": fields.get("abstract", ""),
            "keywords": fields.get("keywords", "")})
    return entries


def _parse_ris(text):
    entries, cur = [], None
    for line in text.splitlines():
        m = re.match(r"^([A-Z][A-Z0-9])  - ?(.*)$", line)
        if not m:
            continue
        tag, v = m.group(1), m.group(2).strip()
        if tag == "TY":
            cur = {"doc_type": RIS_TO_TYPE.get(v, "unclassified"), "_au": [], "_kw": []}
        elif cur is None:
            continue
        elif tag == "ER":
            cur["authors"] = "; ".join(cur.pop("_au"))
            cur["keywords"] = "; ".join(cur.pop("_kw"))
            entries.append(cur)
            cur = None
        elif tag in ("AU", "A1"):
            cur["_au"].append(v)
        elif tag == "KW":
            cur["_kw"].append(v)
        else:
            key = {"TI": "title", "T1": "title", "PY": "year", "Y1": "year", "JO": "journal", "JF": "journal",
                   "T2": "journal", "PB": "publisher", "DO": "doi", "SN": "isbn", "UR": "source_url",
                   "AB": "abstract", "N2": "abstract"}.get(tag)
            if key and not cur.get(key):
                cur[key] = (re.search(r"\d{4}", v) or [""])[0] if key == "year" else v
    return entries


def _norm(t):
    return re.sub(r"[^a-z0-9]", "", (t or "").lower())


def import_references(text, apply_patch):
    """BibTeX or RIS (for example a Zotero export). Fills empty fields of matching documents, otherwise
    creates file-less references. Everything imported is labelled with provenance 'import'."""
    entries = _parse_ris(text) if re.search(r"^TY  - ", text, re.M) else _parse_bibtex(text)
    docs = db.q("SELECT id, title, doi FROM documents")
    by_doi = {d["doi"].lower(): d["id"] for d in docs if d["doi"]}
    by_title = {_norm(d["title"]): d["id"] for d in docs if len(_norm(d["title"])) > 12}
    matched = created = 0
    for e in entries:
        if not e.get("title"):
            continue
        did = by_doi.get((e.get("doi") or "").lower()) or by_title.get(_norm(e["title"]))
        if did:
            cur = db.one("SELECT * FROM documents WHERE id=?", (did,))
            src = json.loads(cur["meta_source"] or "{}")
            fill = {k: v for k, v in e.items() if v and k != "doc_type" and
                    (not cur.get(k) or (k == "title" and src.get("title") == "filename"))}
            if cur["doc_type"] == "unclassified" and e.get("doc_type"):
                fill["doc_type"] = e["doc_type"]
            apply_patch(did, fill, "import")
            matched += 1
        else:
            t = db.now()
            did = db.insert("documents", {"rel_path": "", "filename": "", "ext": "", "status": "nofile",
                                          "index_state": "reference", "title": e["title"], "added_at": t,
                                          "updated_at": t})
            apply_patch(did, {k: v for k, v in e.items() if k != "title"}, "import")
            db.run("UPDATE documents SET meta_source=json_set(meta_source,'$.title','import') WHERE id=?", (did,))
            created += 1
    return {"entries": len(entries), "matched_existing": matched, "created": created}


# ---- annotations and context

def cite(d):
    a = split_authors(d.get("authors"))
    who = (a[0].split(",")[0] if a else "") + (" et al." if len(a) > 2 else (" and " + a[1].split(",")[0] if len(a) == 2 else ""))
    return f"{who or 'Unknown author'} ({d.get('year') or 'n.d.'})"


def _ext(a):
    """File type of the source of an annotation or evidence row, under whatever name the query gave it."""
    for k in ("doc_ext", "ext"):
        if a.get(k) is not None:
            return a[k]
    if a.get("doc_id") or a.get("ann_doc_id"):
        return db.val("SELECT ext FROM documents WHERE id=?", (a.get("doc_id") or a.get("ann_doc_id"),))
    return None


def page_ref(a):
    """Where a quotation stands. "PDF page" is used for PDF files only; other files have sections, and an image
    is one picture. A printed page number is called verified only when the user ticked it."""
    where = integrity.place(_ext(a), a["page_index"])
    if a.get("printed_page"):
        state = "verified" if a["printed_verified"] else "unverified"
        return f"printed p. {a['printed_page']} ({state}); {where}"
    return f"{where} (printed page number not recorded)"


def _annotation_rows(doc_id=None, project=None, doc_ids=None):
    w, args = ["a.kind IN ('quote','highlight','note','region')"], []
    if doc_id:
        w.append("a.doc_id=?")
        args.append(doc_id)
    if project:
        w.append("a.doc_id IN (SELECT doc_id FROM project_documents WHERE project_id=?)")
        args.append(project)
    if doc_ids:
        w.append("a.doc_id IN (%s)" % ",".join("?" * len(doc_ids)))
        args += doc_ids
    rows = db.q(f"""SELECT a.*, d.title, d.authors, d.year, d.ext AS doc_ext FROM annotations a JOIN documents d ON d.id=a.doc_id
        WHERE {' AND '.join(w)} ORDER BY d.authors COLLATE NOCASE, d.title, a.page_index, a.id""", args)
    qc = integrity.QuoteChecker()
    for r in rows:                                    # is the saved wording on its page in the text read from the file?
        r["check"] = qc.check(r["doc_id"], r["page_index"], r["text"], r["kind"])
    return rows


def _ann_md(rows):
    out, last = [], None
    for a in rows:
        if a["doc_id"] != last:
            out.append(f"\n### {a['title']}\n{cite(a)}\n")
            last = a["doc_id"]
        label = {"quote": "QUOTE", "highlight": "HIGHLIGHT", "note": "PAGE NOTE", "region": "REGION"}[a["kind"]]
        if a["text"]:
            out.append(f"> \"{a['text']}\"")
        out.append(f"[{label}] {cite(a)}, {page_ref(a)}")
        if (a.get("check") or {}).get("state") in ("other_page", "not_found"):
            out.append(f"[CHECK NEEDED] {integrity.check_words(a['check'], a.get('doc_ext'))}")
        if a["comment"]:
            out.append(f"My comment: {a['comment']}")
        out.append("")
    return "\n".join(out)


def annotations(doc_id, project, fmt):
    rows = _annotation_rows(doc_id, project)
    if fmt == "json":
        return json.dumps(rows, indent=2)
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["kind", "text", "comment", "title", "authors", "year", "position_in_file", "position_kind", "printed_page",
                    "printed_page_verified", "wording_check", "created_at"])
        for a in rows:
            w.writerow([a["kind"], a["text"], a["comment"], a["title"], a["authors"], a["year"], a["page_index"] + 1,
                        integrity.place_kind(a["doc_ext"]), a["printed_page"] or "", "yes" if a["printed_verified"] else "no",
                        integrity.check_words(a["check"], a["doc_ext"]), a["created_at"]])
        return buf.getvalue()
    return "# Annotations and quotations\n" + _ann_md(rows)


NOTE_LABEL = {"idea": "PERSONAL IDEA", "reading": "READING NOTE", "quotation": "DIRECT QUOTATION",
              "observation": "RESEARCH OBSERVATION", "ai": "AI-GENERATED", "finding": "FINDING"}


UNVERIFIED_ORIGINS = ("file", "detected", "filename", "ai")     # read or suggested automatically, not checked by the user


def _source_line(d):
    src = json.loads(d["meta_source"] or "{}") if isinstance(d["meta_source"], str) else d["meta_source"]
    parts = [f"{d['authors'] or 'Unknown author'} ({d['year'] or 'n.d.'}). {d['title']}."]
    for k in ("journal", "publisher"):
        if d[k]:
            parts.append(d[k] + ".")
    if d["doi"]:
        parts.append(f"https://doi.org/{d['doi']}")
    unverified = sorted(k for k, v in src.items() if v in UNVERIFIED_ORIGINS and d.get(k))
    if unverified:
        parts.append(f"[unverified metadata, read automatically from the file: {', '.join(unverified)}]")
    return " ".join(parts)


ALL_PARTS = ("background", "sources", "abstracts", "quotes", "notes", "precedents", "matrices", "pages", "bibliography")
MAX_CONTEXT_PAGES = 40


def _bump(md, by=1):
    """Lowers every Markdown heading in a block by `by` levels, so it can sit inside a larger document."""
    return re.sub(r"(?m)^(#{1,5}) ", lambda m: "#" * (len(m.group(1)) + by) + " ", md)


def _plain(md):
    """Markdown to plain text: headings become underlined lines, emphasis and code marks are dropped."""
    out = []
    for line in md.split("\n"):
        h = re.match(r"^(#{1,6}) (.*)$", line)
        if h:
            t = h.group(2).upper() if len(h.group(1)) <= 2 else h.group(2)
            out += [t, ("=" if len(h.group(1)) == 1 else "-") * min(len(t), 70)] if len(h.group(1)) <= 2 else [t]
        elif line.strip().startswith("```"):
            continue
        else:
            out.append(re.sub(r"\*\*(.+?)\*\*", r"\1", line).replace("<br>", " / "))
    return "\n".join(out)


def context(project, doc_ids, note_ids, fmt="md", precedent_ids=None, matrix_ids=None, explicit=False, parts=None,
            quote_ids=None, pages=None, interview_ids=None):
    """The research context package for pasting into ChatGPT, Claude or NotebookLM.

    project: its background, and (unless `explicit`) all its documents, notes, precedents and matrices.
    explicit: include only what is listed in doc_ids, note_ids, precedent_ids and matrix_ids.
    parts: which sections to write (default all). quote_ids: restrict quotations to these annotations.
    pages: [(doc_id, page_index)] whose extracted text is added, clearly labelled as extracted text.
    """
    from . import literature, precedents as pr
    parts = set(parts or ALL_PARTS)
    proj = db.one("SELECT * FROM projects WHERE id=?", (project,)) if project else None
    doc_ids, note_ids = list(doc_ids or []), list(note_ids or [])
    precedent_ids, matrix_ids = list(precedent_ids or []), list(matrix_ids or [])
    if proj and not explicit:
        pid = proj["id"]
        doc_ids = [r["doc_id"] for r in db.q("SELECT doc_id FROM project_documents WHERE project_id=?", (pid,))] + doc_ids
        note_ids = [r["note_id"] for r in db.q("SELECT note_id FROM project_notes WHERE project_id=?", (pid,))] + note_ids
        precedent_ids = [r["precedent_id"] for r in db.q("SELECT precedent_id FROM precedent_projects WHERE project_id=?", (pid,))] + precedent_ids
        matrix_ids = [r["id"] for r in db.q("SELECT id FROM lr_matrices WHERE project_id=?", (pid,))] + matrix_ids

    def rows(table, ids, order):
        ids = list(dict.fromkeys(int(i) for i in ids))
        return db.q(f"SELECT * FROM {table} WHERE id IN (%s) ORDER BY {order}" % ",".join("?" * len(ids)), ids) if ids else []
    docs = rows("documents", doc_ids, "authors COLLATE NOCASE, year, id")
    notes = rows("notes", note_ids, "updated_at DESC")
    anns = _annotation_rows(doc_ids=[d["id"] for d in docs]) if docs and "quotes" in parts else []
    if quote_ids is not None:
        keep = set(int(i) for i in quote_ids)
        anns = [a for a in anns if a["id"] in keep]
    precs = [pr._precedent(r["id"]) for r in rows("precedents", precedent_ids, "name COLLATE NOCASE")] if "precedents" in parts else []
    mats = [literature._matrix(r["id"]) for r in rows("lr_matrices", matrix_ids, "name COLLATE NOCASE")] if "matrices" in parts else []
    page_rows = []
    if pages and "pages" in parts:
        have = {d["id"]: d for d in docs}
        for did, pi in list(dict.fromkeys((int(a), int(b)) for a, b in pages))[:MAX_CONTEXT_PAGES]:
            r = db.one("SELECT page_index, label, text FROM pages WHERE doc_id=? AND page_index=?", (did, pi))
            d = have.get(did) or db.one("SELECT * FROM documents WHERE id=?", (did,))
            if r and d and r["text"].strip():
                page_rows.append({"doc": d, **r})
    # Interviews are never included by default. When asked for, only those with recorded consent, anonymised.
    interview_md, interviews_left_out = "", 0
    if interview_ids:
        from . import interviews as iv
        ids = [int(x) for x in interview_ids]
        ok = [r["id"] for r in db.q("""SELECT i.id FROM iv_interviews i JOIN iv_participants p ON p.id=i.participant_id
            WHERE p.consent='given' AND i.id IN (%s)""" % ",".join("?" * len(ids)), ids)]
        interviews_left_out = len(set(ids)) - len(ok)
        if ok:
            interview_md = iv.findings_md(interview_ids=ok, heading="##")
    if "sources" not in parts and "bibliography" not in parts and "abstracts" not in parts:
        shown_docs = []
    else:
        shown_docs = docs
    if "notes" not in parts:
        notes = []

    if fmt == "csv":  # the selected sources as a table
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["authors", "year", "title", "type", "journal", "publisher", "doi", "isbn", "quotations_in_package"])
        for d in docs:
            w.writerow([d["authors"], d["year"], d["title"], d["doc_type"], d["journal"], d["publisher"], d["doi"], d["isbn"],
                        sum(1 for a in anns if a["doc_id"] == d["id"])])
        return "﻿" + buf.getvalue()
    if fmt == "json":
        return json.dumps({
            "generated_by": "Research Workspace", "generated_at": db.now(),
            "how_to_read": "Quotations are exact wording with page references; printed pages are reliable only when "
                           "verified. Notes and cells are labelled by origin; AI-generated text is unverified unless stated. "
                           "Do not add sources, quotations or page numbers that are not in this package.",
            "project": {"name": proj["name"], "subtitle": proj["subtitle"],
                        "sections": json.loads(proj["sections"])} if proj and "background" in parts else None,
            "sources": [{k: d[k] for k in ("id", "title", "authors", "year", "journal", "publisher", "doi", "isbn",
                                           "doc_type", "abstract")} | {"metadata_provenance": json.loads(d["meta_source"])}
                        for d in shown_docs],
            "quotations": [{"kind": a["kind"], "exact_text": a["text"], "my_comment": a["comment"],
                            "source_id": a["doc_id"], "position_in_file": integrity.place(a["doc_ext"], a["page_index"]),
                            "pdf_page": a["page_index"] + 1 if a["doc_ext"] == "pdf" else None,
                            "printed_page": a["printed_page"], "printed_page_verified": bool(a["printed_verified"]),
                            "wording_check": integrity.check_words(a["check"], a["doc_ext"])}
                           for a in anns],
            "notes": [{"title": n["title"], "kind": n["kind"], "label": NOTE_LABEL[n["kind"]],
                       "verified": bool(n["verified"]), "body": n["body"]} for n in notes],
            "precedents": [{
                **{k: p[k] for k in pr.INFO},
                "answers": [{"field": f["label"], "value": p["answers"][str(f["id"])]["value"],
                             "status": pr.STATUS_LABEL[p["answers"][str(f["id"])]["status"]],
                             "evidence": [pr._source_text(s) for s in p["sources"] if s["field_id"] == f["id"]]}
                            for f in {f["id"]: f for g in p["field_groups"] for f in g["fields"]}.values()
                            if (p["answers"].get(str(f["id"])) or {}).get("value")],
                "sources": [pr._source_text(s) for s in p["sources"] if s["field_id"] is None],
                "images": [{"kind": i["kind"], "caption": i["caption"], "credit": i["credit"]} for i in p["images"]],
            } for p in precs],
            "literature_matrices": [{
                "name": m["name"], "description": m["description"], "synthesis_written_by_me": m["synthesis"],
                "columns": [c["label"] for c in m["columns"]],
                "rows": [{"source_id": r["doc_id"], "authors": r["authors"], "year": r["year"], "title": r["title"],
                          "cells": {c["label"]: literature._cell_text(m, r, c) for c in m["columns"]
                                    if literature._cell_text(m, r, c)}} for r in m["rows"]],
            } for m in mats],
            "interview_findings_anonymised_markdown": interview_md,
            "interviews_left_out_without_recorded_consent": interviews_left_out,
            "source_pages_extracted_text": [{"source_id": p["doc"]["id"], "position_in_file": integrity.place(p["doc"]["ext"], p["page_index"]),
                                             "pdf_page": p["page_index"] + 1 if p["doc"]["ext"] == "pdf" else None,
                                             "printed_page_label_unverified": p["label"], "text": p["text"]} for p in page_rows],
            "bibtex": bibtex(shown_docs) if "bibliography" in parts else ""}, indent=2)

    out = ["# Research context package", "",
           f"Prepared with Research Workspace on {time.strftime('%Y-%m-%d')} from my own local research library.", "",
           "How to read this package:",
           "- Text marked [QUOTE] or [HIGHLIGHT] is exact wording copied from the source at the page given.",
           "- 'printed p.' is the page number printed in the publication. It is only reliable when marked verified. "
           "'PDF page' is the position in a PDF file. Other files have no pages: a Word, text, Markdown or EPUB file "
           "is counted in sections, and an image is one picture.",
           "- [CHECK NEEDED] marks a quotation whose wording was not found on its page in the text read from the file.",
           "- Notes are labelled by kind. Anything labelled AI-GENERATED has not been verified by me unless stated.",
           "- Precedent answers are labelled unverified, my analysis, or verified against sources.",
           "- Do not add sources, quotations or page numbers that are not in this package.", ""]
    if proj and "background" in parts:
        out += ["## Project background", "", f"### {proj['name']}", proj["subtitle"], ""]
        for s in json.loads(proj["sections"]):
            if (s.get("body") or "").strip():
                out += [f"#### {s['title']}", s["body"].strip(), ""]
    if docs and "sources" in parts:
        out += ["## Sources", ""] + [f"{i}. {_source_line(d)}" for i, d in enumerate(docs, 1)] + [""]
    if "abstracts" in parts:
        withabs = [d for d in docs if d["abstract"]]
        if withabs:
            out += ["## Abstracts", ""]
            for d in withabs:
                out += [f"**{cite(d)}. {d['title']}**", d["abstract"], ""]
    if anns:
        out += ["## Quotations and highlights", _ann_md(anns), ""]
    if page_rows:
        out += ["## Selected source pages", "",
                "Text extracted automatically from the files. It can contain extraction errors; check wording against the original before quoting.", ""]
        for p in page_rows:
            lab = f", page label in the file: {p['label']} (unverified)" if p["label"] else ""
            out += [f"### {cite(p['doc'])}. {p['doc']['title'] or p['doc']['filename']}, {integrity.place(p['doc']['ext'], p['page_index'])}{lab}", "",
                    p["text"].strip(), ""]
    if mats:
        out += ["## Literature review", ""]
        for m in mats:
            body = literature.export_text(m, "md").split("\n## Sources")[0]
            out += [_bump(body, 2).strip(), ""]
    if precs:
        out += ["## Architectural precedents", ""] + [_bump(pr._md_precedent(p)) for p in precs]
    if interview_ids:
        out += ["## Interview findings (anonymised)", "",
                "Participants are identified by code only. Passages are exact wording from interview transcripts.", ""]
        if interviews_left_out:
            out += [f"{interviews_left_out} interview{'s' if interviews_left_out != 1 else ''} left out because no consent is recorded for the participant.", ""]
        if interview_md:
            out += [interview_md, ""]
    if notes:
        out += ["## My notes", ""]
        for n in notes:
            tag = NOTE_LABEL[n["kind"]] + ("" if n["kind"] != "ai" else (", verified by me" if n["verified"] else ", unverified"))
            out += [f"### {n['title'] or 'Untitled note'} [{tag}]", n["body"], ""]
    if docs and "bibliography" in parts:
        out += ["## Bibliography (BibTeX)", "", "```bibtex", bibtex(docs).strip(), "```", ""]
    text = "\n".join(out)
    return _plain(text) if fmt == "txt" else text


def export_all():
    """Everything in formats that can be read without this application."""
    name = f"research-workspace-export-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    path = os.path.join(paths.sub("Exports"), name)
    docs = db.q("SELECT * FROM documents")
    safe = lambda s: re.sub(r"[^\w\- ]", "", s or "")[:60].strip() or "untitled"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", "Research Workspace export.\nnotes/ and projects/ are Markdown. library.csv and library.bib "
                   "list every document record. annotations.md holds quotations, highlights and page notes.\n"
                   "data.json contains every table except extracted page text. Original documents are not included.\n"
                   "precedents.md, literature-review/, reading-lists/, knowledge-graph.md, publications.md and interviews/ hold "
                   "the Phase 2 sections. Interview participants appear by code only; names and private notes are not exported.\n")
        tables = ["folders", "documents", "annotations", "notes", "note_versions", "projects", "project_documents",
                  "project_notes", "project_links", "tags", "document_tags", "note_tags", "collections", "collection_documents", "tasks",
                  "task_deps", "precedents", "precedent_projects", "pr_fields",
                  "pr_templates", "pr_template_fields", "pr_answers", "pr_sources", "pr_collections", "pr_collection_items"]
        tables += ["note_evidence", "verification_log"]
        tables += ["lr_matrices", "lr_columns", "lr_rows", "lr_cells", "lr_cell_quotes", "reading_lists", "reading_items",
                   "kg_nodes", "kg_edges", "iv_interviews", "iv_codes", "iv_segments", "publications",
                   "publication_projects", "publication_documents"]
        data = {t: db.q(f"SELECT * FROM {t}") for t in tables}
        # Interview participants are exported under their code only. Names and private notes stay in the database
        # (and in backups), so that this readable export can be passed on more safely.
        data["iv_participants"] = db.q("SELECT id, code, background, consent, consent_date, consent_note FROM iv_participants")
        # Interview recordings are neither copied nor listed with their interview (iv_media is left out): a voice or
        # a face identifies a participant. The library list below still names every file in the research folders.
        # Uploaded precedent pictures are written as files; data.json keeps their description only.
        data["pr_images"] = db.q("SELECT id, precedent_id, kind, caption, credit, doc_id, annotation_id, mime, sort, created_at FROM pr_images")
        for im in db.q("SELECT id, precedent_id, mime, data FROM pr_images WHERE data IS NOT NULL"):
            z.writestr(f"precedent-images/{im['precedent_id']:04d}-{im['id']:05d}.{(im['mime'] or 'image/png').split('/')[-1]}", bytes(im["data"]))
        z.writestr("data.json", json.dumps(data, indent=1))
        from . import precedents as _pr
        from . import graph as _kg, interviews as _iv, literature as _lr, publications as _pub, reading as _rd
        for m in db.q("SELECT id, name FROM lr_matrices"):
            z.writestr(f"literature-review/{m['id']:03d} {safe(m['name'])}.md", _lr.export_text(_lr._matrix(m["id"]), "md"))
        for l in db.q("SELECT id, name FROM reading_lists"):
            z.writestr(f"reading-lists/{l['id']:03d} {safe(l['name'])}.md", _rd.export_text(_rd._list(l["id"]), "md"))
        if db.val("SELECT COUNT(*) FROM kg_nodes"):
            z.writestr("knowledge-graph.md", _kg.export_text("md"))
        if db.val("SELECT COUNT(*) FROM notes WHERE kind='finding'"):
            from . import synthesis as _syn
            z.writestr("findings.md", _syn.findings_text([_syn._finding(n) for n in db.q("SELECT * FROM notes WHERE kind='finding' ORDER BY title COLLATE NOCASE")]))
        if db.val("SELECT COUNT(*) FROM iv_segments"):
            z.writestr("interview-findings-anonymised.md", "# Interview findings\n\n" + _iv.findings_md())
        for i in db.q("SELECT i.id, i.title, i.transcript, p.code FROM iv_interviews i LEFT JOIN iv_participants p ON p.id=i.participant_id"):
            z.writestr(f"interviews/{i['id']:03d} {safe(i['code'] or 'no code')} {safe(i['title'])}.txt", i["transcript"])
        if db.val("SELECT COUNT(*) FROM publications"):
            z.writestr("publications.md", _pub.export_pubs(type("Q", (), {"query": {"format": "md"}})())["text"])
        z.writestr("precedents.md", "# Architectural precedents\n\n" + "\n".join(
            _pr._md_precedent(_pr._precedent(r["id"])) for r in db.q("SELECT id FROM precedents ORDER BY name COLLATE NOCASE")))
        z.writestr("library.bib", bibtex([d for d in docs if not d["excluded"] and d["index_state"] != "unsupported"]))
        buf = io.StringIO()
        cols = ["id", "title", "authors", "year", "doc_type", "journal", "publisher", "doi", "isbn", "reading_status",
                "status", "rel_path", "sha256", "added_at"]
        w = csv.writer(buf)
        w.writerow(cols)
        for d in docs:
            w.writerow([d[c] for c in cols])
        z.writestr("library.csv", buf.getvalue())
        z.writestr("annotations.md", "# Annotations and quotations\n" + _ann_md(_annotation_rows()))
        for n in db.q("SELECT * FROM notes"):
            head = f"---\ntitle: {n['title']}\nkind: {n['kind']}\nverified: {bool(n['verified'])}\n" \
                   f"created: {n['created_at']}\nupdated: {n['updated_at']}\n---\n\n"
            z.writestr(f"notes/{n['id']:05d} {safe(n['title'])}.md", head + n["body"])
        for p in db.q("SELECT * FROM projects"):
            body = [f"# {p['name']}", p["subtitle"], ""]
            for s in json.loads(p["sections"]):
                body += [f"## {s['title']}", s.get("body", ""), ""]
            body += ["## Tasks"] + [f"- [{'x' if t['done'] else ' '}] {t['title']}" + (f" (due {t['due']})" if t["due"] else "")
                                    for t in db.q("SELECT * FROM tasks WHERE project_id=?", (p["id"],))]
            z.writestr(f"projects/{p['id']:03d} {safe(p['name'])}.md", "\n".join(body))
    return path
