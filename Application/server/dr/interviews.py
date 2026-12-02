"""Interviews and qualitative coding.

Privacy rules built in here:
- A participant is shown and exported under an anonymous code (P01 ...). Names and private notes are returned
  only when the request asks for identities, and are never part of an export unless that is asked for explicitly.
- Nothing is sent anywhere. Interview material enters a research context package only for participants whose
  consent is recorded as given, and always anonymised.
- Transcripts and passages are stored exactly as entered. Nothing is generated.
"""
import csv
import io

from . import db
from . import extract
from .api import need
from .web import HttpError, Response, route

CONSENT = ["none", "requested", "given", "withdrawn"]
CONSENT_LABEL = {"none": "no consent recorded", "requested": "consent requested", "given": "consent given",
                 "withdrawn": "consent withdrawn"}
COLORS = ["yellow", "green", "blue", "red"]


def _next_code():
    used = {r["code"].upper() for r in db.q("SELECT code FROM iv_participants")}
    n = 1
    while f"P{n:02d}" in used:
        n += 1
    return f"P{n:02d}"


def _participant(row, identities):
    if not identities:
        row = dict(row, name="", private_notes="")
    return row


def _show(req):
    return bool(req.query.get("identities"))


# ------------------------------------------------------------------ participants

@route("GET", "/api/participants")
def participants(req):
    rows = db.q("""SELECT p.*, (SELECT COUNT(*) FROM iv_interviews i WHERE i.participant_id=p.id) AS n_interviews
        FROM iv_participants p ORDER BY p.code COLLATE NOCASE""")
    return [_participant(r, _show(req)) for r in rows]


def _participant_data(b):
    d = {}
    for k in ("code", "name", "background", "private_notes", "consent_note"):
        if k in b:
            d[k] = (b[k] or "").strip() if k in ("code", "name") else (b[k] or "")
    if "code" in d and not d["code"]:
        raise HttpError(400, "A participant needs an anonymous code, for example P01")
    if "consent" in b:
        if b["consent"] not in CONSENT:
            raise HttpError(400, "Unknown consent status")
        d["consent"] = b["consent"]
    if "consent_date" in b:
        d["consent_date"] = b["consent_date"] or None
    return d


@route("POST", "/api/participants")
def participants_create(req):
    d = _participant_data(req.body)
    d.setdefault("code", _next_code())
    if db.one("SELECT id FROM iv_participants WHERE code=? COLLATE NOCASE", (d["code"],)):
        raise HttpError(400, "This code is already used by another participant")
    d["created_at"] = db.now()
    pid = db.insert("iv_participants", d)
    return _participant(db.one("SELECT * FROM iv_participants WHERE id=?", (pid,)), True)


@route("PATCH", "/api/participants/(?P<id>\\d+)")
def participants_patch(req):
    p = need(db.one("SELECT * FROM iv_participants WHERE id=?", (req.params["id"],)), "Participant")
    d = _participant_data(req.body)
    if "code" in d and db.one("SELECT id FROM iv_participants WHERE code=? COLLATE NOCASE AND id!=?", (d["code"], p["id"])):
        raise HttpError(400, "This code is already used by another participant")
    db.update("iv_participants", p["id"], d)
    return _participant(db.one("SELECT * FROM iv_participants WHERE id=?", (p["id"],)), True)


@route("DELETE", "/api/participants/(?P<id>\\d+)")
def participants_delete(req):
    """Deletes the participant record. Interviews stay, without a participant."""
    db.run("DELETE FROM iv_participants WHERE id=?", (req.params["id"],))


# ------------------------------------------------------------------ codes

@route("GET", "/api/interview-codes")
def codes(req):
    return db.q("""SELECT c.*, (SELECT COUNT(*) FROM iv_segments s WHERE s.code_id=c.id) AS n_segments,
        (SELECT COUNT(DISTINCT s.interview_id) FROM iv_segments s WHERE s.code_id=c.id) AS n_interviews
        FROM iv_codes c ORDER BY c.sort, c.name COLLATE NOCASE""")


def _code_data(b):
    d = {k: b[k] or "" for k in ("description", "memo") if k in b}
    if "name" in b:
        d["name"] = (b["name"] or "").strip()
        if not d["name"]:
            raise HttpError(400, "A code needs a name")
    if b.get("color") in COLORS:
        d["color"] = b["color"]
    return d


@route("POST", "/api/interview-codes")
def codes_create(req):
    d = _code_data(req.body)
    if "name" not in d:
        raise HttpError(400, "A code needs a name")
    old = db.one("SELECT * FROM iv_codes WHERE name=? COLLATE NOCASE", (d["name"],))
    if old:
        return old
    n = db.val("SELECT COUNT(*) FROM iv_codes")
    d.setdefault("color", COLORS[n % len(COLORS)])
    d.update(sort=n, created_at=db.now())
    return db.one("SELECT * FROM iv_codes WHERE id=?", (db.insert("iv_codes", d),))


@route("PATCH", "/api/interview-codes/(?P<id>\\d+)")
def codes_patch(req):
    c = need(db.one("SELECT id FROM iv_codes WHERE id=?", (req.params["id"],)), "Code")
    d = _code_data(req.body)
    if "name" in d and db.one("SELECT id FROM iv_codes WHERE name=? COLLATE NOCASE AND id!=?", (d["name"], c["id"])):
        raise HttpError(400, "Another code already has this name")
    db.update("iv_codes", c["id"], d)
    return db.one("SELECT * FROM iv_codes WHERE id=?", (c["id"],))


@route("DELETE", "/api/interview-codes/(?P<id>\\d+)")
def codes_delete(req):
    """Deletes the code. Passages coded with it stay as uncoded passages."""
    db.run("DELETE FROM iv_codes WHERE id=?", (req.params["id"],))


# ------------------------------------------------------------------ interviews

IV_COLS = """i.*, p.code AS participant_code, p.name AS participant_name, p.consent AS consent, p.background AS background,
    pj.name AS project_name, d.title AS doc_title, d.filename AS doc_filename"""


def _segments(iid):
    return db.q("""SELECT s.*, c.name AS code_name, c.color AS code_color FROM iv_segments s
        LEFT JOIN iv_codes c ON c.id=s.code_id WHERE s.interview_id=? ORDER BY s.start IS NULL, s.start, s.id""", (iid,))


def _media(iid, identities):
    """Recordings linked to an interview. A file name can give a participant away, so it is only returned when
    identities are asked for; otherwise the recording is called 'Audio recording 1' and so on."""
    rows = db.q("""SELECT m.id, m.interview_id, m.doc_id, m.note, d.filename, d.ext, d.status, d.size, d.excluded
        FROM iv_media m JOIN documents d ON d.id=m.doc_id WHERE m.interview_id=? ORDER BY m.sort, m.id""", (iid,))
    for n, r in enumerate(rows, 1):
        r["kind"] = "video" if r["ext"] in extract.VIDEO_EXT else "audio"
        r["label"] = f"{'Video' if r['kind'] == 'video' else 'Audio'} recording {n}"
        r["src"] = f"/api/documents/{r['doc_id']}/file"
        r["mime"] = extract.MEDIA_TYPES.get(r["ext"], "")
        if not identities:
            r["filename"] = ""
    return rows


@route("GET", "/api/interview-media/candidates")
def media_candidates(req):
    """Audio and video files in the connected research folders, for linking to an interview."""
    exts = sorted(extract.AUDIO_EXT | extract.VIDEO_EXT)
    w, a = [f"d.ext IN ({','.join('?' * len(exts))})", "d.excluded=0", "d.status='present'"], list(exts)
    if req.query.get("q"):
        w.append("(d.filename LIKE ? OR d.rel_path LIKE ?)")
        a += ["%" + req.query["q"] + "%"] * 2
    rows = db.q(f"""SELECT d.id, d.filename, d.rel_path, d.ext, d.size, f.label AS folder_label FROM documents d
        LEFT JOIN folders f ON f.id=d.folder_id WHERE {' AND '.join(w)} ORDER BY d.mtime DESC, d.id DESC LIMIT 200""", a)
    for r in rows:
        r["kind"] = "video" if r["ext"] in extract.VIDEO_EXT else "audio"
    return rows


@route("POST", "/api/interviews/(?P<id>\\d+)/media")
def media_create(req):
    """Links a recording. The file stays where it is: nothing is copied, moved or changed."""
    iid = req.params["id"]
    need(db.one("SELECT id FROM iv_interviews WHERE id=?", (iid,)), "Interview")
    d = need(db.one("SELECT id, ext FROM documents WHERE id=?", (req.body.get("doc_id"),)), "File")
    if d["ext"] not in extract.AUDIO_EXT | extract.VIDEO_EXT:
        raise HttpError(400, "Choose an audio or video file")
    if db.one("SELECT id FROM iv_media WHERE interview_id=? AND doc_id=?", (iid, d["id"])):
        raise HttpError(400, "This recording is already linked to the interview")
    db.insert("iv_media", {"interview_id": iid, "doc_id": d["id"], "note": req.body.get("note") or "", "created_at": db.now(),
                           "sort": db.val("SELECT COALESCE(MAX(sort),-1)+1 FROM iv_media WHERE interview_id=?", (iid,))})
    return _media(iid, _show(req))


@route("PATCH", "/api/interview-media/(?P<id>\\d+)")
def media_patch(req):
    m = need(db.one("SELECT * FROM iv_media WHERE id=?", (req.params["id"],)), "Recording link")
    if "note" in req.body:
        db.update("iv_media", m["id"], {"note": req.body["note"] or ""})
    return _media(m["interview_id"], _show(req))


@route("DELETE", "/api/interview-media/(?P<id>\\d+)")
def media_delete(req):
    """Removes the link only. The recording file is not touched."""
    db.run("DELETE FROM iv_media WHERE id=?", (req.params["id"],))


def _interview(iid, identities):
    i = need(db.one(f"""SELECT {IV_COLS} FROM iv_interviews i LEFT JOIN iv_participants p ON p.id=i.participant_id
        LEFT JOIN projects pj ON pj.id=i.project_id LEFT JOIN documents d ON d.id=i.doc_id WHERE i.id=?""", (iid,)), "Interview")
    if not identities:
        i["participant_name"] = ""
    i["segments"] = _segments(iid)
    i["media"] = _media(iid, identities)
    return i


@route("GET", "/api/interviews")
def interviews(req):
    w, a = ["1=1"], []
    for key, col in (("project", "i.project_id"), ("participant", "i.participant_id")):
        if req.query.get(key):
            w.append(f"{col}=?")
            a.append(req.query[key])
    rows = db.q(f"""SELECT i.id, i.title, i.date, i.setting, i.project_id, i.participant_id, i.updated_at, length(i.transcript) AS chars,
        p.code AS participant_code, p.name AS participant_name, p.consent AS consent, pj.name AS project_name,
        (SELECT COUNT(*) FROM iv_segments s WHERE s.interview_id=i.id) AS n_segments
        FROM iv_interviews i LEFT JOIN iv_participants p ON p.id=i.participant_id LEFT JOIN projects pj ON pj.id=i.project_id
        WHERE {' AND '.join(w)} ORDER BY COALESCE(i.date,'') DESC, i.id DESC""", a)
    if not _show(req):
        for r in rows:
            r["participant_name"] = ""
    return rows


@route("POST", "/api/interviews")
def interviews_create(req):
    b, t = req.body, db.now()
    iid = db.insert("iv_interviews", {"title": (b.get("title") or "").strip() or "Untitled interview", "date": b.get("date") or None,
                                      "setting": b.get("setting", ""), "participant_id": b.get("participant_id") or None,
                                      "project_id": b.get("project_id") or None, "transcript": b.get("transcript", ""),
                                      "created_at": t, "updated_at": t})
    return _interview(iid, True)


@route("GET", "/api/interviews/(?P<id>\\d+)")
def interviews_get(req):
    return _interview(req.params["id"], _show(req))


def _relocate(iid, text):
    """After the transcript was edited: find each coded passage again by its exact wording, nearest to where it was.
    Passages that no longer occur keep their wording but lose their position."""
    for s in db.q("SELECT * FROM iv_segments WHERE interview_id=?", (iid,)):
        hits, at = [], text.find(s["text"])
        while at >= 0:
            hits.append(at)
            at = text.find(s["text"], at + 1)
        if hits:
            start = min(hits, key=lambda h: abs(h - (s["start"] if s["start"] is not None else 0)))
            db.update("iv_segments", s["id"], {"start": start, "end": start + len(s["text"])})
        else:
            db.update("iv_segments", s["id"], {"start": None, "end": None})


@route("PATCH", "/api/interviews/(?P<id>\\d+)")
def interviews_patch(req):
    iid, b = req.params["id"], req.body
    old = need(db.one("SELECT * FROM iv_interviews WHERE id=?", (iid,)), "Interview")
    ch = {k: b[k] or "" for k in ("title", "setting", "transcript", "findings") if k in b}
    for k in ("participant_id", "project_id", "doc_id", "date"):
        if k in b:
            ch[k] = b[k] or None
    if b.get("import_document_text"):  # copy the text that was indexed from the linked transcript file
        did = ch.get("doc_id", old["doc_id"])
        pages = db.q("SELECT text FROM pages WHERE doc_id=? ORDER BY page_index", (did,)) if did else []
        if not pages:
            raise HttpError(400, "The linked document has no extracted text to import")
        ch["transcript"] = "\n\n".join(p["text"].strip() for p in pages)
    ch["updated_at"] = db.now()
    db.update("iv_interviews", iid, ch)
    if "transcript" in ch and ch["transcript"] != old["transcript"]:
        _relocate(iid, ch["transcript"])
    return _interview(iid, _show(req))


@route("DELETE", "/api/interviews/(?P<id>\\d+)")
def interviews_delete(req):
    db.run("DELETE FROM iv_interviews WHERE id=?", (req.params["id"],))


@route("POST", "/api/interviews/(?P<id>\\d+)/segments")
def segments_create(req):
    iid, b = req.params["id"], req.body
    iv = need(db.one("SELECT transcript FROM iv_interviews WHERE id=?", (iid,)), "Interview")
    try:
        start, end = int(b["start"]), int(b["end"])
    except (KeyError, TypeError, ValueError):
        raise HttpError(400, "Select a passage of the transcript first")
    if not (0 <= start < end <= len(iv["transcript"])):
        raise HttpError(400, "The selected passage is outside the transcript")
    code_id = b.get("code_id") or None
    if code_id:
        need(db.one("SELECT id FROM iv_codes WHERE id=?", (code_id,)), "Code")
    sid = db.insert("iv_segments", {"interview_id": iid, "code_id": code_id, "start": start, "end": end,
                                    "text": iv["transcript"][start:end],   # always the wording as stored, never retyped
                                    "note": b.get("note", ""), "is_quote": 1 if b.get("is_quote") else 0, "created_at": db.now()})
    db.update("iv_interviews", iid, {"updated_at": db.now()})
    return next(s for s in _segments(iid) if s["id"] == sid)


@route("PATCH", "/api/interview-segments/(?P<id>\\d+)")
def segments_patch(req):
    s = need(db.one("SELECT * FROM iv_segments WHERE id=?", (req.params["id"],)), "Passage")
    ch = {}
    if "code_id" in req.body:
        ch["code_id"] = req.body["code_id"] or None
    if "note" in req.body:
        ch["note"] = req.body["note"] or ""
    if "is_quote" in req.body:
        ch["is_quote"] = 1 if req.body["is_quote"] else 0
    db.update("iv_segments", s["id"], ch)
    return next(x for x in _segments(s["interview_id"]) if x["id"] == s["id"])


@route("DELETE", "/api/interview-segments/(?P<id>\\d+)")
def segments_delete(req):
    db.run("DELETE FROM iv_segments WHERE id=?", (req.params["id"],))


# ------------------------------------------------------------------ cross-interview comparison and export

def by_code(project=None, consent_only=False):
    """Coded passages grouped by code, across interviews, anonymised. The basis of comparison and of exports."""
    w, a = ["1=1"], []
    if project:
        w.append("i.project_id=?")
        a.append(project)
    if consent_only:
        w.append("p.consent='given'")
    rows = db.q(f"""SELECT s.id, s.text, s.note, s.is_quote, s.code_id, s.interview_id, s.start, i.title AS interview_title,
        i.date AS interview_date, p.code AS participant_code, p.background AS background, p.consent AS consent
        FROM iv_segments s JOIN iv_interviews i ON i.id=s.interview_id LEFT JOIN iv_participants p ON p.id=i.participant_id
        WHERE {' AND '.join(w)} ORDER BY p.code COLLATE NOCASE, i.id, s.start""", a)
    out = []
    for c in codes(None) + [{"id": None, "name": "Not coded", "color": "", "description": "", "memo": ""}]:
        segs = [r for r in rows if r["code_id"] == c["id"]]
        if segs or (c["id"] is not None and c["memo"]):
            out.append({"code": c, "segments": segs,
                        "participants": sorted({s["participant_code"] or "no participant" for s in segs})})
    return out


@route("GET", "/api/interviews/compare")
def compare(req):
    return by_code(req.query.get("project"))


def findings_md(project=None, consent_only=False, interview_ids=None, heading="#"):
    """Anonymised findings: per theme the researcher's memo and the coded passages, labelled by participant code."""
    groups = by_code(project, consent_only)
    if interview_ids is not None:
        keep = set(int(x) for x in interview_ids)
        for g in groups:
            g["segments"] = [s for s in g["segments"] if s["interview_id"] in keep]
        groups = [g for g in groups if g["segments"]]
    out = []
    for g in groups:
        out += [f"{heading}# {g['code']['name']}", ""]
        if g["code"]["description"]:
            out += [g["code"]["description"], ""]
        if g["code"]["memo"]:
            out += [f"My finding: {g['code']['memo']}", ""]
        for s in g["segments"]:
            who = s["participant_code"] or "participant not recorded"
            bg = f", {s['background']}" if s["background"] else ""
            out.append(f"- \"{s['text']}\" (interview participant {who}{bg})" + (f". My note: {s['note']}" if s["note"] else ""))
        out.append("")
    return "\n".join(out)


@route("GET", "/api/export/interviews")
def export_interviews(req):
    """format=md (findings by theme) or csv (all coded passages). Anonymised unless identities=1 is asked for."""
    fmt, q = req.query.get("format", "md"), req.query
    ident = bool(q.get("identities"))
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["code", "participant", "background", "consent", "interview", "date", "passage", "is_quotation", "my_note"]
                   + (["participant_name"] if ident else []))
        names = {r["code"]: r["name"] for r in db.q("SELECT code, name FROM iv_participants")} if ident else {}
        for g in by_code(q.get("project")):
            for s in g["segments"]:
                w.writerow([g["code"]["name"], s["participant_code"] or "", s["background"] or "", CONSENT_LABEL.get(s["consent"] or "none"),
                            s["interview_title"], s["interview_date"] or "", s["text"], "yes" if s["is_quote"] else "no", s["note"]]
                           + ([names.get(s["participant_code"], "")] if ident else []))
        body, name, ctype = "﻿" + buf.getvalue(), "interview-coding.csv", "text/csv; charset=utf-8"
    elif fmt == "md":
        one = q.get("interview")
        head = ["# Interview findings", "",
                "Participants are identified by code only. Passages are exact wording from the transcripts.", ""]
        if one:
            iv = _interview(one, False)
            head = [f"# {iv['title']}", "",
                    f"Participant {iv['participant_code'] or 'not recorded'}" + (f", {iv['background']}" if iv["background"] else "") +
                    (f". Date: {iv['date']}" if iv["date"] else "") + f". {CONSENT_LABEL.get(iv['consent'] or 'none').capitalize()}.", ""]
            if iv["findings"].strip():
                head += ["## My findings", "", iv["findings"].strip(), ""]
            head += ["## Coded passages", ""]
        body = "\n".join(head) + "\n" + findings_md(q.get("project"), interview_ids=[one] if one else None, heading="##" if one else "#")
        name, ctype = "interview-findings.md", "text/markdown; charset=utf-8"
    else:
        raise HttpError(400, "Unknown format")
    if q.get("download"):
        return Response(body.encode("utf-8"), ctype=ctype, headers={"Content-Disposition": f'attachment; filename="{name}"'})
    return {"text": body}
