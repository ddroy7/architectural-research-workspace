"""CV & Resume Builder: the master professional profile, CV documents (versions), targeted suggestions and audit.

Rules kept here:
- Nothing is invented. Entries come from the user's own files (the audit import names its sources) or from what they type.
- Only the user sets "verified". A change to what was verified removes the tick (integrity.unverified) and says so.
- Projects are linked to the Project Atlas by Atlas ID; name, years, organisation and role are read live from pf_projects.
- A document never changes the master profile by itself: its wording changes are overrides inside the document, and
  "Use in master profile" is a separate, explicit step that is recorded with origin "document".
- A final document renders from the data it was finalised with (frozen), so master changes never alter it silently;
  the versions page lists what changed since.
- Suggestions for a target are rule based and offline (tags and words), never an AI service; they only rank and select
  existing entries and never rewrite qualifications.
"""
import hashlib
import json
import os
import re

from . import db, integrity, paths
from .api import need
from .web import HttpError, Response, route

SECTIONS = [
    ("summary", "Summary"), ("education", "Education"), ("research", "Research Experience"), ("teaching", "Teaching Experience"),
    ("professional", "Professional Experience"), ("publications", "Publications"), ("presentations", "Conference Presentations and Talks"),
    ("projects", "Selected Projects"), ("competitions", "Competitions"), ("awards", "Awards, Scholarships and Fellowships"),
    ("exhibitions", "Exhibitions"), ("entrepreneurship", "Entrepreneurship"), ("leadership", "Leadership and Volunteering"),
    ("skills", "Technical Skills"), ("certifications", "Certifications and Courses"), ("languages", "Languages"), ("references", "References"),
]
SECTION_LABEL = dict(SECTIONS)
VERIFY = ("unverified", "consistent", "conflict", "verified")
TEXT_FIELDS = ("title", "org", "location", "start", "end_", "date_text", "description", "url", "atlas_id", "team", "verify_note")
CONTENT_FIELDS = ("title", "org", "location", "start", "end_", "ongoing", "date_text", "description", "bullets", "url", "atlas_id", "extra")
TAGS = ["academic", "professional", "research", "teaching", "phd", "firm", "designer", "ra", "ta", "internship", "fellowship",
        "design_research", "space", "resilience", "urban", "bim", "fabrication", "community", "leadership", "entrepreneurship", "media", "design"]

# What each target values. Weights only rank; the user picks.
TARGETS = {
    "phd": ("Doctoral research", {"academic": 3, "research": 3, "phd": 4, "design_research": 2, "teaching": 2, "fellowship": 2, "space": 1, "resilience": 1}, "academic"),
    "firm": ("Architecture firm", {"professional": 3, "firm": 4, "designer": 2, "bim": 2, "fabrication": 1, "leadership": 1}, "professional"),
    "designer": ("Architectural designer", {"designer": 4, "professional": 3, "firm": 2, "bim": 2, "fabrication": 1}, "resume_ats"),
    "ra": ("Research assistantship", {"research": 4, "ra": 4, "academic": 2, "design_research": 2, "media": 1}, "research"),
    "ta": ("Teaching assistantship", {"teaching": 4, "ta": 4, "academic": 2, "leadership": 1}, "teaching"),
    "internship": ("Internship", {"internship": 4, "professional": 3, "designer": 2, "bim": 2}, "resume_ats"),
    "design_research": ("Design research", {"design_research": 4, "research": 3, "urban": 2, "resilience": 2, "academic": 1}, "research"),
    "fellowship": ("Fellowship or scholarship", {"fellowship": 4, "research": 2, "academic": 2, "leadership": 2, "community": 2}, "academic"),
}

# Document kinds: sections in order, the tags that select entries by default, page limit, template.
KINDS = {
    "academic": ("Academic CV", ["education", "research", "teaching", "publications", "presentations", "awards", "competitions", "exhibitions",
                                 "professional", "projects", "leadership", "entrepreneurship", "skills", "certifications", "languages", "references"],
                 None, None, "academic"),
    "professional": ("Professional CV", ["summary", "education", "professional", "projects", "competitions", "awards", "teaching", "research",
                                         "publications", "leadership", "skills", "certifications", "languages"],
                     ["professional", "firm", "designer", "bim", "fabrication", "leadership", "community", "academic"], 2, "swiss"),
    "resume_ats": ("One-page resume (ATS)", ["education", "professional", "teaching", "research", "skills", "awards", "competitions", "leadership"],
                   ["professional", "firm", "designer", "bim", "internship", "teaching", "ta"], 1, "ats"),
    "resume_visual": ("One-page resume (visual)", ["education", "skills", "languages", "professional", "teaching", "projects", "awards", "competitions"],
                      ["professional", "firm", "designer", "bim", "internship", "teaching"], 1, "editorial"),
    "research": ("Research resume", ["summary", "education", "research", "publications", "presentations", "awards", "teaching", "projects", "skills"],
                 ["research", "ra", "academic", "phd", "design_research", "fellowship"], 2, "academic"),
    "teaching": ("Teaching resume", ["education", "teaching", "research", "presentations", "leadership", "awards", "skills"],
                 ["teaching", "ta", "academic", "leadership"], 2, "academic"),
}
TEMPLATES = {
    "academic": "Minimal Academic", "editorial": "Architectural Editorial", "swiss": "Professional Swiss Grid", "ats": "ATS-Compatible Single Column",
}
SIDE_SECTIONS = ["summary", "education", "skills", "languages", "certifications"]
FONTS = ["Helvetica Neue", "Charter", "Corbel", "Avenir Next", "Georgia", "Baskerville", "Times New Roman", "Arial", "Gill Sans", "Optima", "Menlo"]

AUDIT_FILE = "master-profile.json"


def _audit_path():
    return os.path.join(paths.ROOT, "CV Import", AUDIT_FILE)


def _j(v, default):
    try:
        return json.loads(v) if isinstance(v, str) else (v if v is not None else default)
    except ValueError:
        return default


def has_atlas():
    return bool(db.val("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='pf_projects'"))


def atlas_projects(ids=None):
    """Live Project Atlas records by Atlas ID ({} when Portfolio Studio is not switched on)."""
    if not has_atlas():
        return {}
    rows = db.q("SELECT id, atlas_id, name, start_year, end_year, ongoing, context, context2, contribution, leadership, work_type, typology, "
                "organization, description, featured, updated_at FROM pf_projects WHERE deleted_at IS NULL")
    out = {r["atlas_id"]: r for r in rows}
    return {k: v for k, v in out.items() if ids is None or k in ids}


def atlas_years(a):
    if not a:
        return ""
    s, e = a.get("start_year"), a.get("end_year")
    if a.get("ongoing"):
        return f"{s} – present" if s else "present"
    if s and e and s != e:
        return f"{s} – {e}"
    return str(s or e or "")


# ------------------------------------------------------------------ entries and profile

def entry(r):
    if r is None:
        return None
    e = dict(r)
    e["end"] = e.pop("end_")
    for k, d in (("bullets", []), ("extra", {}), ("relevance", []), ("sources", [])):
        e[k] = _j(e[k], d)
    return e


def entries(section=None, include_archived=False, ids=None):
    w, a = ["1=1"], []
    if section:
        w.append("section=?")
        a.append(section)
    if not include_archived:
        w.append("archived_at IS NULL")
    rows = [entry(r) for r in db.q(f"SELECT * FROM cv_entries WHERE {' AND '.join(w)} ORDER BY sort, id", a)]
    if ids is not None:
        rows = [r for r in rows if r["id"] in ids]
    atl = atlas_projects()
    for e in rows:
        e["atlas"] = atl.get(e["atlas_id"]) if e["atlas_id"] else None
    return rows


def profile():
    r = db.one("SELECT * FROM cv_profile WHERE id=1")
    if not r:
        return {"name": "", "preferred_name": "", "headline": "", "location": "", "phone": "", "email": "", "links": [], "sources": [],
                "verify": "unverified", "updated_at": None}
    p = dict(r)
    p["links"] = _j(p["links"], [])
    p["sources"] = _j(p["sources"], [])
    return p


def cite_name():
    """The profile name as it appears in author lists ("Surname, F."), used to bold the user's own name in citations."""
    name = (profile().get("name") or "").strip()
    parts = name.split()
    if len(parts) < 2:
        return ""
    return f"{parts[-1]}, {parts[0][0]}."


def _log(entity, eid, field, old, new, origin="manual"):
    def s(v):
        return v if isinstance(v, str) or v is None else json.dumps(v, ensure_ascii=False)
    db.insert("cv_changes", {"ts": db.now(), "entity": entity, "entity_id": eid, "field": field, "old": s(old), "new": s(new), "origin": origin})


def entry_hash(e):
    """What a document shows of an entry (and of its linked Atlas record): used to notice master changes."""
    keep = {k: e.get(k) for k in ("title", "org", "location", "start", "end", "ongoing", "date_text", "description", "bullets", "url", "extra", "atlas_id", "visibility")}
    a = e.get("atlas") or {}
    keep["atlas"] = {k: a.get(k) for k in ("name", "start_year", "end_year", "ongoing", "organization", "contribution", "leadership", "typology", "context")} if a else None
    return hashlib.sha1(json.dumps(keep, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def _norm_date(v):
    v = (v or "").strip()
    if v and not re.fullmatch(r"\d{4}(-\d{2})?", v):
        raise HttpError(400, "Dates are written as YYYY or YYYY-MM (or use 'Shown date' for anything else)")
    return v


def _entry_data(b, creating):
    d = {}
    for k in TEXT_FIELDS:
        src = "end" if k == "end_" else k
        if src in b:
            d[k] = (b[src] or "")
            if k in ("start", "end_"):
                d[k] = _norm_date(d[k])
    if "ongoing" in b:
        d["ongoing"] = 1 if b["ongoing"] else 0
    for k in ("bullets", "extra", "relevance", "sources"):
        if k in b:
            v = b[k]
            if k == "bullets":
                v = [str(x) for x in (v or []) if str(x).strip()]
            if k == "relevance":
                v = [t for t in (v or []) if t in TAGS]
            d[k] = json.dumps(v if v is not None else ([] if k != "extra" else {}), ensure_ascii=False)
    if "section" in b:
        if b["section"] not in SECTION_LABEL:
            raise HttpError(400, "Unknown section")
        d["section"] = b["section"]
    if "visibility" in b:
        if b["visibility"] not in ("show", "hide"):
            raise HttpError(400, "Visibility is show or hide")
        d["visibility"] = b["visibility"]
    if "verify" in b:
        if b["verify"] not in VERIFY:
            raise HttpError(400, "Unknown verification state")
        d["verify"] = b["verify"]
    if creating and "section" not in d:
        raise HttpError(400, "An entry needs a section")
    return d


@route("GET", "/api/cv/status")
def status(req):
    n = db.val("SELECT COUNT(*) FROM cv_entries WHERE archived_at IS NULL")
    p = profile()
    audit = _audit_path()
    return {"entries": n, "profile": bool(p["name"]), "audit_file": audit if os.path.exists(audit) else None,
            "imported": bool(db.val("SELECT COUNT(*) FROM cv_entries WHERE key IS NOT NULL")),
            "open_questions": db.val("SELECT COUNT(*) FROM cv_audit WHERE status='open'"),
            "docs": db.val("SELECT COUNT(*) FROM cv_docs WHERE deleted_at IS NULL AND status!='archived'"),
            "atlas": has_atlas(), "sections": SECTIONS, "tags": TAGS,
            "targets": {k: v[0] for k, v in TARGETS.items()}, "kinds": {k: v[0] for k, v in KINDS.items()},
            "templates": TEMPLATES, "fonts": FONTS,
            "verify_counts": {r["verify"]: r["n"] for r in db.q("SELECT verify, COUNT(*) n FROM cv_entries WHERE archived_at IS NULL GROUP BY verify")}}


@route("GET", "/api/cv/profile")
def profile_get(req):
    return profile()


@route("PATCH", "/api/cv/profile")
def profile_patch(req):
    cur = profile()
    d = {}
    for k in ("name", "preferred_name", "headline", "location", "phone", "email"):
        if k in req.body:
            d[k] = (req.body[k] or "").strip()
    if "links" in req.body:
        links = []
        for l in req.body["links"] or []:
            url = (l.get("url") or "").strip()
            if url and not re.match(r"^(https?://|mailto:)", url):
                raise HttpError(400, f"Links start with https:// or mailto: ({url})")
            links.append({"label": (l.get("label") or "").strip(), "url": url, "show": bool(l.get("show", True))})
        d["links"] = json.dumps(links, ensure_ascii=False)
    if "verify" in req.body:
        d["verify"] = req.body["verify"] if req.body["verify"] in VERIFY else "unverified"
    reset = False
    if cur["verify"] == "verified" and any(k in d and d[k] != (json.dumps(cur[k], ensure_ascii=False) if k == "links" else cur[k])
                                            for k in ("name", "location", "phone", "email", "links")):
        d["verify"] = "unverified"
        reset = True
        integrity.unverified("cv_profile", 1, "CV contact details", "The contact details changed after they were verified.", "#/cv/profile")
    for k, v in d.items():
        old = cur.get(k)
        if k == "links":
            old = json.dumps(old, ensure_ascii=False)
        if old != v:
            _log("profile", 1, k, old, v)
    d["updated_at"] = db.now()
    if db.one("SELECT id FROM cv_profile WHERE id=1"):
        db.update("cv_profile", 1, d)
    else:
        d["id"] = 1
        db.insert("cv_profile", d)
    out = profile()
    if reset:
        out["verification_reset"] = True
    return out


@route("GET", "/api/cv/entries")
def entries_get(req):
    return entries(req.query.get("section") or None, include_archived=req.query.get("archived") == "1")


@route("POST", "/api/cv/entries")
def entry_create(req):
    d = _entry_data(req.body, True)
    t = db.now()
    d.setdefault("verify", "unverified")
    if d["verify"] == "verified":
        d["verified_at"] = t
    d["sort"] = (db.val("SELECT MAX(sort) FROM cv_entries WHERE section=?", (d["section"],)) or 0) + 1
    d.update(created_at=t, updated_at=t)
    eid = db.insert("cv_entries", d)
    _log("entry", eid, "created", None, d.get("title", ""))
    return entries(ids={eid})[0]


def _apply_entry_patch(eid, b, origin="manual"):
    cur = entry(need(db.one("SELECT * FROM cv_entries WHERE id=?", (eid,)), "Entry"))
    d = _entry_data(b, False)
    reset = False
    content_changed = False
    for k, v in d.items():
        old = cur.get("end" if k == "end_" else k)
        if k in ("bullets", "extra", "relevance", "sources"):
            old = json.dumps(old, ensure_ascii=False)
        if old != v:
            _log("entry", eid, "end" if k == "end_" else k, old, v, origin)
            if ("end" if k == "end_" else k) in CONTENT_FIELDS or k == "end_":
                content_changed = True
    if cur["verify"] == "verified" and content_changed:
        # the rule of integrity.keeps: a tick never outlives a change of what was checked, whatever the request says
        d["verify"] = "unverified"
        d["verified_at"] = None
        d["verify_note"] = (cur["verify_note"] + " " if cur["verify_note"] else "") + f"Tick removed {db.now()[:10]}: the text changed."
        reset = True
        integrity.unverified("cv_entry", eid, cur["title"] or cur["atlas_id"], "The CV entry changed after it was verified.", f"#/cv/profile?entry={eid}")
    if d.get("verify") == "verified" and cur["verify"] != "verified":
        d["verified_at"] = db.now()
    if d:
        d["updated_at"] = db.now()
        db.update("cv_entries", eid, d)
    return reset


@route("PATCH", r"/api/cv/entries/(?P<id>\d+)")
def entry_patch(req):
    eid = int(req.params["id"])
    reset = _apply_entry_patch(eid, req.body)
    out = entries(ids={eid}, include_archived=True)[0]
    if reset:
        out["verification_reset"] = True
    return out


@route("POST", r"/api/cv/entries/(?P<id>\d+)/(?P<what>archive|restore)")
def entry_archive(req):
    eid = int(req.params["id"])
    need(db.one("SELECT id FROM cv_entries WHERE id=?", (eid,)), "Entry")
    db.update("cv_entries", eid, {"archived_at": db.now() if req.params["what"] == "archive" else None, "updated_at": db.now()})
    _log("entry", eid, req.params["what"], None, None)
    return {"ok": True}


@route("POST", "/api/cv/entries/order")
def entries_order(req):
    for i, eid in enumerate(req.body.get("ids") or []):
        db.run("UPDATE cv_entries SET sort=? WHERE id=?", (i, int(eid)))
    return {"ok": True}


@route("GET", "/api/cv/changes")
def changes(req):
    w, a = ["1=1"], []
    if req.query.get("entity"):
        w.append("entity=?")
        a.append(req.query["entity"])
    if req.query.get("id"):
        w.append("entity_id=?")
        a.append(int(req.query["id"]))
    lim = min(int(req.query.get("limit") or 200), 1000)
    total = db.val(f"SELECT COUNT(*) FROM cv_changes WHERE {' AND '.join(w)}", a)
    return {"items": db.q(f"SELECT * FROM cv_changes WHERE {' AND '.join(w)} ORDER BY id DESC LIMIT {lim}", a), "total": total}


@route("GET", "/api/cv/sources")
def sources(req):
    rows = db.q("SELECT * FROM cv_sources ORDER BY key")
    for r in rows:
        r["exists"] = bool(r["path"]) and os.path.exists(r["path"])
    return rows


@route("POST", r"/api/cv/sources/(?P<key>[A-Z0-9]+)/reveal")
def source_reveal(req):
    s = need(db.one("SELECT * FROM cv_sources WHERE key=?", (req.params["key"],)), "Source")
    if not s["path"] or not os.path.exists(s["path"]):
        raise HttpError(404, "The file is not there now (drive not connected?)")
    if os.environ.get("DR_OPEN_CMD") != "true":
        import subprocess
        subprocess.run(["open", "-R", s["path"]], check=False)
    return {"ok": True}


# ------------------------------------------------------------------ audit import and questions

@route("POST", "/api/cv/import-audit")
def import_audit(req):
    """Reads CV Import/master-profile.json (made by the audit) and adds what is not there yet. Never overwrites an entry
    that exists (same key), so the user's edits stay. Origin of every value: 'audit'."""
    path = req.body.get("path") or _audit_path()
    if not os.path.exists(path):
        raise HttpError(404, "No audit file found at " + path)
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    t = db.now()
    added = skipped = 0
    for k, s in (data.get("sources") or {}).items():
        if not db.one("SELECT id FROM cv_sources WHERE key=?", (k,)):
            db.insert("cv_sources", {"key": k, "label": s.get("label", ""), "path": s.get("path", ""), "date": s.get("date", ""),
                                     "kind": s.get("kind", ""), "note": s.get("note", "")})
    p = data.get("profile") or {}
    if p and not profile()["name"]:
        db.insert("cv_profile", {"id": 1, "name": p.get("name", ""), "preferred_name": p.get("preferred_name", ""), "headline": p.get("headline", ""),
                                 "location": p.get("location", ""), "phone": p.get("phone", ""), "email": p.get("email", ""),
                                 "links": json.dumps(p.get("links") or [], ensure_ascii=False), "sources": json.dumps(p.get("sources") or []),
                                 "verify": "unverified", "updated_at": t})
        _log("profile", 1, "imported", None, p.get("name", ""), "audit")
    sort = {}
    for e in data.get("entries") or []:
        if db.one("SELECT id FROM cv_entries WHERE key=?", (e["key"],)):
            skipped += 1
            continue
        sort[e["section"]] = sort.get(e["section"], 0) + 1
        verify = e.get("verify") if e.get("verify") in VERIFY and e.get("verify") != "verified" else "unverified"
        eid = db.insert("cv_entries", {
            "key": e["key"], "section": e["section"], "title": e.get("title", ""), "org": e.get("org", ""), "location": e.get("location", ""),
            "start": e.get("start", ""), "end_": e.get("end", ""), "ongoing": 1 if e.get("ongoing") else 0, "date_text": e.get("date_text", ""),
            "description": e.get("description", ""), "bullets": json.dumps(e.get("bullets") or [], ensure_ascii=False), "url": e.get("url", ""),
            "atlas_id": e.get("atlas_id", ""), "extra": json.dumps(e.get("extra") or {}, ensure_ascii=False), "team": e.get("team", ""),
            "verify": verify, "verify_note": e.get("verify_note", ""), "visibility": e.get("visibility", "show"),
            "relevance": json.dumps(e.get("relevance") or []), "sources": json.dumps(e.get("sources") or []),
            "sort": sort[e["section"]], "created_at": t, "updated_at": t})
        _log("entry", eid, "imported", None, e.get("title") or e.get("atlas_id", ""), "audit")
        added += 1
    q_added = 0
    for a in data.get("audit") or []:
        if db.one("SELECT id FROM cv_audit WHERE detail=?", (a["detail"],)):
            continue
        db.insert("cv_audit", {"kind": a["kind"], "entry_key": a.get("entry", ""), "field": a.get("field", ""), "detail": a["detail"],
                               "options": json.dumps(a.get("options") or [], ensure_ascii=False), "recommended": a.get("recommended", ""),
                               "sources": json.dumps(a.get("sources") or []), "status": "open", "created_at": t})
        q_added += 1
    return {"added": added, "skipped": skipped, "questions": q_added, "file": path}


@route("GET", "/api/cv/audit")
def audit_get(req):
    rows = db.q("SELECT * FROM cv_audit ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END, id")
    keys = {r["key"]: r["id"] for r in db.q("SELECT id, key FROM cv_entries WHERE key IS NOT NULL")}
    for r in rows:
        r["options"] = _j(r["options"], [])
        r["sources"] = _j(r["sources"], [])
        r["entry_id"] = keys.get(r["entry_key"])
    return rows


@route("PATCH", r"/api/cv/audit/(?P<id>\d+)")
def audit_patch(req):
    a = need(db.one("SELECT * FROM cv_audit WHERE id=?", (int(req.params["id"]),)), "Question")
    st = req.body.get("status", a["status"])
    if st not in ("open", "resolved", "dismissed"):
        raise HttpError(400, "Unknown state")
    db.update("cv_audit", a["id"], {"status": st, "resolution": req.body.get("resolution", a["resolution"]),
                                     "resolved_at": db.now() if st != "open" else None})
    _log("audit", a["id"], "status", a["status"], st)
    return {"ok": True}


# ------------------------------------------------------------------ Project Atlas link

@route("GET", "/api/cv/atlas")
def atlas_get(req):
    """Atlas projects with their CV use, and differences between what the CV says and what the Atlas says."""
    atl = atlas_projects()
    linked = {}
    for e in entries(include_archived=False):
        if e["atlas_id"]:
            linked.setdefault(e["atlas_id"], []).append({"id": e["id"], "section": e["section"], "title": e["title"], "start": e["start"],
                                                         "end": e["end"], "ongoing": e["ongoing"], "visibility": e["visibility"]})
    diffs = []
    for aid, uses in linked.items():
        a = atl.get(aid)
        if not a:
            diffs.append({"atlas_id": aid, "issue": "This Atlas ID is not in Portfolio Studio (deleted or never imported).", "entries": [u["id"] for u in uses]})
            continue
        for u in uses:
            if u["section"] == "projects":
                continue
            ys = int(u["start"][:4]) if u["start"][:4].isdigit() else None
            ye = int(u["end"][:4]) if u["end"][:4].isdigit() else None
            if ys and a["start_year"] and ys != a["start_year"]:
                diffs.append({"atlas_id": aid, "issue": f"CV entry starts {ys}, Atlas says {a['start_year']}.", "entries": [u["id"]]})
            if ye and a["end_year"] and ye != a["end_year"] and not a["ongoing"]:
                diffs.append({"atlas_id": aid, "issue": f"CV entry ends {ye}, Atlas says {a['end_year']}.", "entries": [u["id"]]})
            if u["ongoing"] and not a["ongoing"] and a["end_year"]:
                diffs.append({"atlas_id": aid, "issue": f"CV entry is ongoing, Atlas ends {a['end_year']}.", "entries": [u["id"]]})
    items = []
    for aid, a in sorted(atl.items(), key=lambda kv: (-(kv[1]["start_year"] or 0), kv[0])):
        items.append({**a, "years": atlas_years(a), "uses": linked.get(aid, [])})
    return {"available": has_atlas(), "items": items, "differences": diffs}


@route("POST", "/api/cv/atlas/link")
def atlas_link(req):
    atl = atlas_projects()
    made = []
    for aid in req.body.get("atlas_ids") or []:
        if aid not in atl:
            raise HttpError(400, f"{aid} is not in the Atlas")
        if db.one("SELECT id FROM cv_entries WHERE section='projects' AND atlas_id=? AND archived_at IS NULL", (aid,)):
            continue
        t = db.now()
        eid = db.insert("cv_entries", {"section": "projects", "atlas_id": aid, "verify": "consistent", "visibility": "show",
                                       "verify_note": "Linked to the Atlas: name, years, organisation and role are read from the Atlas.",
                                       "relevance": json.dumps(req.body.get("relevance") or []), "sources": json.dumps(["ATLAS"]),
                                       "sort": (db.val("SELECT MAX(sort) FROM cv_entries WHERE section='projects'") or 0) + 1,
                                       "created_at": t, "updated_at": t})
        _log("entry", eid, "linked", None, aid, "atlas")
        made.append(eid)
    return {"created": made}


# ------------------------------------------------------------------ relevance suggestions (offline, rule based)

STOP = set("""a an the and or of to in for on with by at from as is are be this that these those you your we our will can may
must should able ability work working team teams including include using use strong experience years year plus about into
their they them it its such other all any more most within across through per who what when where which while also have has
""".split())


def words(text):
    return [w for w in re.findall(r"[a-z][a-z0-9+#.\-]{1,}", (text or "").lower()) if w not in STOP and len(w) > 2]


def entry_text(e):
    a = e.get("atlas") or {}
    ex = e.get("extra") or {}
    parts = [e["title"], e["org"], e["location"], e["description"], " ".join(e["bullets"]), " ".join(str(v) for v in ex.values() if isinstance(v, str)),
             a.get("name", ""), a.get("typology", ""), a.get("work_type", ""), a.get("context", ""), a.get("organization", "")]
    return " ".join(p for p in parts if p)


def entry_year(e):
    for v in (e.get("end") or "", e.get("start") or ""):
        if v[:4].isdigit():
            return int(v[:4])
    a = e.get("atlas") or {}
    return a.get("end_year") or a.get("start_year") or (2100 if e.get("ongoing") else 0)


def suggest(target_kind, text, include_hidden=False, kind=None):
    weights = dict(TARGETS.get(target_kind, ("", {}, ""))[1])
    if kind and not weights:
        for t in (KINDS.get(kind, ("", [], None))[2] or []):
            weights[t] = 2
    posting = words(text)
    vocab = {}
    for w in posting:
        vocab[w] = vocab.get(w, 0) + 1
    found_any = set()
    out = []
    for e in entries():
        if e["visibility"] == "hide" and not include_hidden:
            continue
        score, why = 0.0, []
        tag_hits = [t for t in e["relevance"] if t in weights]
        if tag_hits:
            score += sum(weights[t] for t in tag_hits)
            why.append("fits " + ", ".join(sorted(tag_hits)))
        if vocab:
            et = set(words(entry_text(e)))
            hits = sorted(w for w in vocab if w in et)
            if hits:
                score += 2 * len(hits)
                found_any.update(hits)
                why.append("words from the description: " + ", ".join(hits[:8]))
        y = entry_year(e)
        if y >= 2024:
            score += 1
            why.append("recent")
        if e["verify"] == "conflict":
            why.append("sources disagree: check before sending")
        out.append({"id": e["id"], "section": e["section"], "title": e["title"] or (e["atlas"] or {}).get("name", ""), "score": round(score, 1),
                    "why": why, "verify": e["verify"]})
    out.sort(key=lambda r: -r["score"])
    frequent = sorted(vocab, key=lambda w: -vocab[w])
    missing = [w for w in frequent if w not in found_any][:20]
    return {"items": out, "posting_words": frequent[:40], "not_in_profile": missing,
            "note": "Ranked by rules (tags and shared words). Nothing is added or reworded: you choose what goes in."}


@route("POST", "/api/cv/suggest")
def suggest_route(req):
    b = req.body
    return suggest(b.get("target_kind") or "", b.get("text") or "", bool(b.get("include_hidden")), b.get("kind"))


# ------------------------------------------------------------------ documents (versions)

def default_settings(kind, page="letter"):
    tpl = KINDS[kind][4]
    s = {"template": tpl, "page": page, "max_pages": KINDS[kind][3], "font_body": "Charter" if tpl == "academic" else "Helvetica Neue",
         "font_head": "Helvetica Neue", "font_mono": "Menlo", "size_body": 9.5 if KINDS[kind][3] == 1 else 10, "size_small": 8.5,
         "size_head": 9 if tpl in ("editorial", "swiss") else 10.5, "size_name": 22 if tpl != "ats" else 18, "leading": 1.32,
         "margins": {"top": 16, "right": 18, "bottom": 16, "left": 18} if KINDS[kind][3] == 1 else {"top": 20, "right": 20, "bottom": 18, "left": 20},
         "section_gap": 4.5 if KINDS[kind][3] == 1 else 6, "entry_gap": 1.8 if KINDS[kind][3] == 1 else 2.6,
         "date_style": "month", "date_position": "left" if tpl == "academic" else "right", "order": "reverse",
         "name_style": "name", "headline": "", "show_links": True, "contact_line": True,
         "header": {"later_pages": True, "text": ""}, "footer": {"page_numbers": KINDS[kind][3] != 1, "text": ""},
         "headings": {}, "side_sections": SIDE_SECTIONS if tpl == "editorial" else [], "bold_name_in_citations": tpl == "academic",
         "accent": "#202020"}
    if tpl == "ats":
        s.update(font_body="Helvetica Neue", font_head="Helvetica Neue", date_position="right")
    if kind == "resume_visual":
        s["size_body"] = 8.6
        s["size_small"] = 7.6
        s["margins"] = {"top": 14, "right": 14, "bottom": 13, "left": 14}
    return s


def _sort_entries(es, order="reverse"):
    if order == "manual":
        return es
    return sorted(es, key=lambda e: (-(entry_year(e) or 0), -(int((e.get("start") or "0000")[:4]) if (e.get("start") or "")[:4].isdigit() else 0), e["sort"]))


def default_content(kind, target_kind="", selected=None):
    """Sections of the kind, with visible entries whose tags fit (all visible entries for the academic CV)."""
    tags = set(KINDS[kind][2] or [])
    if target_kind in TARGETS:
        tags |= set(TARGETS[target_kind][1])
    secs = []
    allents = entries()
    for key in KINDS[kind][1]:
        es = [e for e in allents if e["section"] == key and e["visibility"] == "show"]
        if selected is not None:
            es = [e for e in es if e["id"] in selected]
        elif KINDS[kind][2] is not None:
            es = [e for e in es if (set(e["relevance"]) & tags) or key in ("education", "skills", "languages", "summary")]
        if key == "summary" and es:
            pref = "sum-research" if kind in ("research", "academic") else "sum-professional"
            es = [e for e in es if e["key"] == pref] or es[:1]
        es = _sort_entries(es)
        secs.append({"key": key, "heading": "", "visible": bool(es), "break_before": False,
                     "entries": [{"id": e["id"], "include": True, "override": {}, "break_before": False} for e in es]})
    return {"sections": secs}


def doc_row(r, full=True):
    d = dict(r)
    d["settings"] = _j(d["settings"], {})
    d["content"] = _j(d["content"], {"sections": []})
    d["frozen"] = _j(d["frozen"], None) if full else bool(d["frozen"])
    return d


def get_doc(did):
    return doc_row(need(db.one("SELECT * FROM cv_docs WHERE id=? AND deleted_at IS NULL", (did,)), "CV document"))


def live_data():
    es = entries(include_archived=True)
    return {"profile": profile(), "entries": {str(e["id"]): e for e in es}}


def doc_data(d):
    """The data a document renders from: frozen when final, else live."""
    return d["frozen"] if d.get("status") == "final" and d.get("frozen") else live_data()


def _snapshot(did, name, auto):
    d = get_doc(did)
    snap = {k: d[k] for k in ("name", "kind", "target_kind", "target", "target_text", "template", "settings", "content", "status")}
    snap["hashes"] = master_hashes(d)
    db.insert("cv_doc_revisions", {"doc_id": did, "ts": db.now(), "name": name, "auto": 1 if auto else 0, "snapshot": json.dumps(snap, ensure_ascii=False)})


def master_hashes(d):
    data = live_data()
    out = {}
    for s in d["content"].get("sections", []):
        for it in s.get("entries", []):
            e = data["entries"].get(str(it["id"]))
            if e:
                out[str(it["id"])] = entry_hash(e)
    return out


def master_changes(d):
    """Entries of this document whose master data (or Atlas record) differ from what the document last saw."""
    base = d["settings"].get("_hashes") or {}
    if d["status"] == "final" and d.get("frozen"):
        base = {k: entry_hash(v) for k, v in d["frozen"]["entries"].items()}
    data = live_data()
    out = []
    for s in d["content"].get("sections", []):
        for it in s.get("entries", []):
            if not it.get("include", True):
                continue
            e = data["entries"].get(str(it["id"]))
            old = base.get(str(it["id"]))
            if e is None:
                out.append({"id": it["id"], "title": "(entry removed)", "what": "removed from the master profile"})
            elif old and old != entry_hash(e):
                out.append({"id": it["id"], "title": e["title"] or (e["atlas"] or {}).get("name", ""), "what": "changed in the master profile" if not e["archived_at"] else "archived"})
    return out


@route("GET", "/api/cv/docs")
def docs_list(req):
    rows = db.q("SELECT * FROM cv_docs WHERE deleted_at IS NULL ORDER BY CASE status WHEN 'archived' THEN 1 ELSE 0 END, updated_at DESC")
    out = []
    for r in rows:
        d = doc_row(r)
        n = sum(1 for s in d["content"].get("sections", []) for it in s.get("entries", []) if it.get("include", True))
        last = db.one("SELECT created_at, pages, kind FROM cv_exports WHERE doc_id=? ORDER BY id DESC LIMIT 1", (d["id"],))
        out.append({k: d[k] for k in ("id", "name", "kind", "target_kind", "target", "template", "status", "finalized_at", "created_at", "updated_at")}
                   | {"n_entries": n, "page": d["settings"].get("page"), "max_pages": d["settings"].get("max_pages"),
                      "needs_update": master_changes(d), "last_export": last,
                      "n_revisions": db.val("SELECT COUNT(*) FROM cv_doc_revisions WHERE doc_id=?", (d["id"],))})
    return out


@route("POST", "/api/cv/docs")
def doc_create(req):
    b = req.body
    kind = b.get("kind") or "academic"
    if kind not in KINDS:
        raise HttpError(400, "Unknown kind of document")
    tk = b.get("target_kind") or ""
    if tk and tk not in TARGETS:
        raise HttpError(400, "Unknown target")
    s = default_settings(kind, b.get("page") or "letter")
    from . import cvdocx
    # the user's own Word templates come first; the app's own designs only when asked for by name
    tid = b.get("template_id") or (None if b.get("template") else cvdocx.default_template(kind))
    if tid:
        tp = cvdocx.template(int(tid))
        if tp["status"] != "ready":
            raise HttpError(409, "This Word template cannot be filled automatically: " + tp["note"])
        s.update(engine="docx", template_id=tp["id"], template="docx", max_pages=KINDS[kind][3])
    elif b.get("template"):
        if b["template"] not in TEMPLATES:
            raise HttpError(400, "Unknown template")
        s["template"] = b["template"]
        s["engine"] = "html"
    else:
        raise HttpError(409, "No Word template is registered for this kind of document. Register your templates first (CV & Resume, Templates).")
    sel = set(int(x) for x in b["selected"]) if b.get("selected") is not None else None
    content = default_content(kind, tk, sel)
    if s.get("engine") == "docx":
        content = cvdocx.template_order(tp, content, kind)
        s["bold_name_in_citations"] = True
    t = db.now()
    did = db.insert("cv_docs", {"name": (b.get("name") or KINDS[kind][0]).strip(), "kind": kind, "target_kind": tk, "target": b.get("target") or "",
                                "target_text": b.get("target_text") or "", "template": s["template"], "settings": json.dumps(s),
                                "content": json.dumps(content), "status": "draft", "created_at": t, "updated_at": t})
    d = get_doc(did)
    d["settings"]["_hashes"] = master_hashes(d)
    db.update("cv_docs", did, {"settings": json.dumps(d["settings"])})
    _snapshot(did, "Created", True)
    return get_doc(did)


@route("GET", r"/api/cv/docs/(?P<id>\d+)")
def doc_get(req):
    d = get_doc(int(req.params["id"]))
    d["needs_update"] = master_changes(d)
    d["revisions"] = db.q("SELECT id, ts, name, auto FROM cv_doc_revisions WHERE doc_id=? ORDER BY id DESC", (d["id"],))
    return d


def _check_content(c):
    if not isinstance(c, dict) or not isinstance(c.get("sections"), list):
        raise HttpError(400, "Content needs a list of sections")
    for s in c["sections"]:
        if s.get("key") not in SECTION_LABEL:
            raise HttpError(400, "Unknown section " + str(s.get("key")))
        for it in s.get("entries", []):
            if not isinstance(it.get("id"), int):
                raise HttpError(400, "Entry ids must be numbers")
    return c


@route("PATCH", r"/api/cv/docs/(?P<id>\d+)")
def doc_patch(req):
    d = get_doc(int(req.params["id"]))
    b = req.body
    if d["status"] == "final" and any(k in b for k in ("settings", "content", "template")):
        raise HttpError(409, "This version is final. Make a new draft from it (Versions, 'New draft from this') or reopen it first.")
    upd = {}
    for k in ("name", "target", "target_text"):
        if k in b:
            upd[k] = b[k] or ""
    if "target_kind" in b:
        if b["target_kind"] and b["target_kind"] not in TARGETS:
            raise HttpError(400, "Unknown target")
        upd["target_kind"] = b["target_kind"] or ""
    if "settings" in b:
        s = dict(b["settings"])
        if s.get("engine") == "docx":
            from . import cvdocx
            cvdocx.template(int(s.get("template_id") or 0))
            s["template"] = "docx"
        elif s.get("template") not in TEMPLATES:
            raise HttpError(400, "Unknown template")
        if s.get("page") not in ("letter", "a4"):
            raise HttpError(400, "Page size is letter or a4")
        s["_hashes"] = d["settings"].get("_hashes") or {}
        upd["settings"] = json.dumps(s)
        upd["template"] = s["template"] if s.get("engine") != "docx" else f"docx:{s['template_id']}"
    if "content" in b:
        upd["content"] = json.dumps(_check_content(b["content"]), ensure_ascii=False)
    if upd:
        upd["updated_at"] = db.now()
        db.update("cv_docs", d["id"], upd)
        last = db.one("SELECT ts FROM cv_doc_revisions WHERE doc_id=? AND auto=1 ORDER BY id DESC LIMIT 1", (d["id"],))
        # an automatic revision at most every ten minutes of editing
        if not last or db.now()[:15] != last["ts"][:15]:
            _snapshot(d["id"], "Autosave", True)
    return doc_get(type("R", (), {"params": {"id": d["id"]}})())


@route("POST", r"/api/cv/docs/(?P<id>\d+)/(?P<what>duplicate|finalize|reopen|archive|unarchive|delete|accept-master|revision)")
def doc_action(req):
    did = int(req.params["id"])
    d = get_doc(did)
    what = req.params["what"]
    t = db.now()
    if what == "duplicate":
        s = dict(d["settings"])
        nid = db.insert("cv_docs", {"name": (req.body.get("name") or d["name"] + " copy"), "kind": d["kind"], "target_kind": d["target_kind"],
                                    "target": d["target"], "target_text": d["target_text"], "template": d["template"], "settings": json.dumps(s),
                                    "content": json.dumps(d["content"], ensure_ascii=False), "status": "draft", "created_at": t, "updated_at": t})
        nd = get_doc(nid)
        nd["settings"]["_hashes"] = master_hashes(nd)
        db.update("cv_docs", nid, {"settings": json.dumps(nd["settings"])})
        _snapshot(nid, f"Duplicated from '{d['name']}'", True)
        return get_doc(nid)
    if what == "finalize":
        if d["status"] == "final":
            raise HttpError(409, "Already final")
        _snapshot(did, req.body.get("name") or "Finalised", False)
        frozen = live_data()
        used = {str(it["id"]) for s in d["content"]["sections"] for it in s["entries"]}
        frozen["entries"] = {k: v for k, v in frozen["entries"].items() if k in used}
        db.update("cv_docs", did, {"status": "final", "frozen": json.dumps(frozen, ensure_ascii=False), "finalized_at": t, "updated_at": t})
    elif what == "reopen":
        if d["status"] != "final":
            raise HttpError(409, "Only a final version can be reopened")
        _snapshot(did, "Before reopening", True)
        s = d["settings"]
        s["_hashes"] = master_hashes(d)
        db.update("cv_docs", did, {"status": "draft", "frozen": None, "finalized_at": None, "updated_at": t, "settings": json.dumps(s)})
    elif what in ("archive", "unarchive"):
        db.update("cv_docs", did, {"status": "archived" if what == "archive" else ("final" if d["frozen"] else "draft"), "updated_at": t})
    elif what == "delete":
        db.update("cv_docs", did, {"deleted_at": t})
        return {"ok": True}
    elif what == "accept-master":
        if d["status"] == "final":
            raise HttpError(409, "A final version keeps its data. Make a new draft from it to take the master changes.")
        s = d["settings"]
        s["_hashes"] = master_hashes(d)
        db.update("cv_docs", did, {"settings": json.dumps(s), "updated_at": t})
    elif what == "revision":
        _snapshot(did, (req.body.get("name") or "Saved revision").strip(), False)
    return doc_get(type("R", (), {"params": {"id": did}})())


@route("POST", r"/api/cv/revisions/(?P<id>\d+)/restore")
def revision_restore(req):
    r = need(db.one("SELECT * FROM cv_doc_revisions WHERE id=?", (int(req.params["id"]),)), "Revision")
    d = get_doc(r["doc_id"])
    if d["status"] == "final":
        raise HttpError(409, "This version is final. Reopen it or make a new draft first.")
    snap = json.loads(r["snapshot"])
    _snapshot(d["id"], "Before restoring " + r["ts"][:16].replace("T", " "), True)
    s = snap["settings"]
    db.update("cv_docs", d["id"], {"settings": json.dumps(s), "content": json.dumps(snap["content"], ensure_ascii=False), "template": s.get("template", d["template"]),
                                   "updated_at": db.now()})
    return doc_get(type("R", (), {"params": {"id": d["id"]}})())


@route("GET", "/api/cv/compare")
def compare(req):
    """Two documents (or a document and one of its revisions): entries only in one, wording overrides, settings that differ."""
    def load(spec):
        if spec.startswith("r"):
            r = need(db.one("SELECT * FROM cv_doc_revisions WHERE id=?", (int(spec[1:]),)), "Revision")
            s = json.loads(r["snapshot"])
            return {"label": f"Revision {r['ts'][:16].replace('T', ' ')} ({r['name']})", "settings": s["settings"], "content": s["content"]}
        d = get_doc(int(spec))
        return {"label": d["name"], "settings": d["settings"], "content": d["content"]}
    a, b = load(req.query["a"]), load(req.query["b"])
    data = live_data()

    def inc(x):
        return {it["id"]: (s["key"], it) for s in x["content"]["sections"] for it in s["entries"] if it.get("include", True) and s.get("visible", True)}
    ia, ib = inc(a), inc(b)

    def name(i):
        e = data["entries"].get(str(i))
        return (e["title"] or (e["atlas"] or {}).get("name", "")) if e else f"entry {i}"
    only_a = [{"id": i, "section": ia[i][0], "title": name(i)} for i in ia if i not in ib]
    only_b = [{"id": i, "section": ib[i][0], "title": name(i)} for i in ib if i not in ia]
    worded = [{"id": i, "title": name(i), "a": ia[i][1].get("override") or {}, "b": ib[i][1].get("override") or {}}
              for i in ia if i in ib and (ia[i][1].get("override") or {}) != (ib[i][1].get("override") or {})]
    keys = sorted(set(a["settings"]) | set(b["settings"]))
    sets = [{"key": k, "a": a["settings"].get(k), "b": b["settings"].get(k)} for k in keys if not k.startswith("_") and a["settings"].get(k) != b["settings"].get(k)]
    order_a = [s["key"] for s in a["content"]["sections"] if s.get("visible", True)]
    order_b = [s["key"] for s in b["content"]["sections"] if s.get("visible", True)]
    return {"a": a["label"], "b": b["label"], "only_a": only_a, "only_b": only_b, "worded": worded, "settings": sets,
            "sections_a": order_a, "sections_b": order_b}


@route("POST", r"/api/cv/docs/(?P<id>\d+)/to-master")
def to_master(req):
    """The user approves that a wording they wrote in a document becomes the master wording of the entry."""
    d = get_doc(int(req.params["id"]))
    eid = int(req.body["entry_id"])
    fields = req.body.get("fields") or []
    ov = None
    for s in d["content"]["sections"]:
        for it in s["entries"]:
            if it["id"] == eid:
                ov = it.get("override") or {}
    if ov is None:
        raise HttpError(404, "That entry is not in this document")
    patch = {k: ov[k] for k in fields if k in ov}
    if not patch:
        raise HttpError(400, "Nothing to take over")
    reset = _apply_entry_patch(eid, patch, origin="document")
    # the document now matches the master: drop the override for those fields
    for s in d["content"]["sections"]:
        for it in s["entries"]:
            if it["id"] == eid:
                for k in patch:
                    it.get("override", {}).pop(k, None)
    if d["status"] != "final":
        db.update("cv_docs", d["id"], {"content": json.dumps(d["content"], ensure_ascii=False), "updated_at": db.now()})
    return {"ok": True, "verification_reset": reset}


def date_range(e, style="month"):
    if e.get("date_text"):
        return e["date_text"]
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

    def one(v):
        if not v:
            return ""
        if len(v) == 7 and style == "month":
            return f"{months[int(v[5:7]) - 1]} {v[:4]}"
        return v[:4]
    s, t = one(e.get("start") or ""), one(e.get("end") or "")
    if e.get("ongoing"):
        return f"{s} – present" if s else "present"
    if s and t and s != t:
        if style != "month" and s[-4:] == t[-4:]:
            return t
        return f"{s} – {t}"
    return s or t
