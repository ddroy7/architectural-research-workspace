"""CV & Resume Builder: the user's own Word files as the templates, so an existing CV and
resume design is preserved. The Word file is the primary output; its PDF is made from it by Microsoft Word itself.

How a document is made:
- A template is a COPY of one of the user's .docx files (Data/CV/templates/<sha>.docx). The original is only read.
- The copy's body is cut into top-level blocks (paragraphs, tables). The blocks before the first section heading (name,
  contact) are kept byte for byte. Every section heading and entry is made by cloning a paragraph of the template itself:
  its paragraph properties (spacing, indents, tabs, borders, list numbering, style) are copied unchanged and its run
  properties (font, size, bold, colour) are reused for the plain and the bold parts. Footers, headers, styles, numbering,
  theme, page size and margins are the template's own parts, untouched.
- Two layouts are known: "line" (the CV: one paragraph per entry, "date – Title, details") and "block" (the one-page
  resume: organisation and dates, line break, title, then bullets). A template whose layout is not recognised is kept
  in the library but not filled ("not usable automatically"), never redrawn.
- Only XML text is generated; no parser round trip (the namespace prefixes Word needs stay as they are).
- The PDF comes from Microsoft Word (AppleScript "save as PDF") in a folder Word was given access to. 
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import zipfile
from xml.sax.saxutils import escape

from . import cv, db, paths
from .api import need
from .web import HttpError, Response, route

APP_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
# Folders searched for Word CVs by "Find my Word CVs": DR_CV_SEARCH (paths separated by os.pathsep), else Documents and Downloads.
SEARCH = [p for p in os.environ.get("DR_CV_SEARCH", "").split(os.pathsep) if p] or \
    [os.path.expanduser("~/Documents"), os.path.expanduser("~/Downloads")]
NAME_RX = re.compile(r"(resume|résumé|vitae|\bcv\b|curriculum)", re.I)

HEADING_KEYS = [
    (r"^education", "education"), (r"academic appointments|teaching", "teaching"), (r"research (experience|appointments)", "research"),
    (r"leadership|volunteer", "leadership"), (r"professional experience|work experience|experience", "professional"),
    (r"conference|presentation|workshop speaker|talks", "presentations"), (r"publication", "publications"),
    (r"award|honou?r|scholarship|fellowship", "awards"), (r"competition", "competitions"), (r"exhibition", "exhibitions"),
    (r"skill", "skills"), (r"licen[cs]e|certif|course", "certifications"), (r"research and projects|projects", "projects"),
    (r"language", "languages"), (r"reference", "references"), (r"summary|profile", "summary"), (r"entrepreneur|business", "entrepreneurship"),
]
DATE_START = re.compile(r"^\s*(\d{4}|(spring|summer|fall|autumn|winter)\s+\d{4}|(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{4})", re.I)
TW_MM = 1440 / 25.4
ANALYSIS = 6          # raise when analyse() changes: stored templates are analysed again


# ------------------------------------------------------------------ WordprocessingML text helpers

P_OPEN = re.compile(r"<w:p(?=[\s>/])")


def _end_of(xml, start, tag):
    """End index of the element starting at `start` (handles nesting and self-closing)."""
    gt = xml.index(">", start)
    if xml[gt - 1] == "/":
        return gt + 1
    depth, pos = 1, gt + 1
    op = re.compile(r"<%s(?=[\s>/])" % re.escape(tag))
    cl = "</%s>" % tag
    while depth:
        m = op.search(xml, pos)
        c = xml.index(cl, pos)
        if m and m.start() < c:
            g = xml.index(">", m.start())
            if xml[g - 1] != "/":
                depth += 1
            pos = g + 1
        else:
            depth -= 1
            pos = c + len(cl)
    return pos


def body_blocks(xml):
    """(prefix, [blocks], sectPr, suffix): the top-level children of <w:body>."""
    b0 = xml.index("<w:body>") + len("<w:body>")
    b1 = xml.rindex("</w:body>")
    pos, blocks, sect = b0, [], ""
    while pos < b1:
        m = re.compile(r"<(w:[A-Za-z]+)").search(xml, pos, b1)
        if not m:
            break
        tag = m.group(1)
        end = _end_of(xml, m.start(), tag)
        frag = xml[m.start():end]
        if tag == "w:sectPr":
            sect = frag
        else:
            blocks.append(frag)
        pos = end
    return xml[:b0], blocks, sect, xml[b1:]


def ppr(p):
    m = re.search(r"<w:pPr>.*?</w:pPr>|<w:pPr/>", p, re.S)
    return m.group(0) if m else ""


RUN = re.compile(r"<w:r(?=[\s>])(?:(?!<w:r[\s>]).)*?</w:r>", re.S)


def runs(p):
    """[(rPr, text, bold, kind)] for the runs of a paragraph (kind: t | tab | br), hyperlink runs marked 'link'."""
    out = []
    body = re.sub(r"<w:pPr>.*?</w:pPr>", "", p, flags=re.S)
    for hm in re.finditer(r"<w:hyperlink\b.*?</w:hyperlink>|" + RUN.pattern, body, re.S):
        frag = hm.group(0)
        link = frag.startswith("<w:hyperlink")
        for rm in RUN.finditer(frag) if link else [hm]:
            r = rm.group(0)
            rp = re.search(r"<w:rPr>.*?</w:rPr>", r, re.S)
            rp = rp.group(0) if rp else ""
            bold = bool(re.search(r"<w:b(/>| w:val=\"(1|true|on)\"/>)", rp))
            for c in re.finditer(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>|<w:t/>|<w:tab/>|<w:br/>|<w:br [^>]*/>", r, re.S):
                tok = c.group(0)
                if tok.startswith("<w:tab"):
                    out.append((rp, "\t", bold, "link" if link else "tab"))
                elif tok.startswith("<w:br"):
                    out.append((rp, "\n", bold, "br"))
                else:
                    out.append((rp, _unxml(c.group(1) or ""), bold, "link" if link else "t"))
    return out


def _unxml(s):
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")


def ptext(p):
    return "".join(t for _, t, _, k in runs(p) if k in ("t", "link", "tab", "br"))


def style_of(p):
    m = re.search(r'<w:pStyle w:val="([^"]+)"', ppr(p))
    return m.group(1) if m else ""


def has_num(p):
    return "<w:numPr>" in ppr(p) or style_of(p) in ("ListBullet",)


def is_heading(p):
    t = ptext(p).strip()
    if not t or len(t) > 60 or DATE_START.match(t):
        return False
    if style_of(p) in ("SectionTitle", "Heading1", "Heading2"):
        return True
    rs = [r for r in runs(p) if r[3] == "t" and r[1].strip()]
    if not rs or has_num(p) or "\t" in t.strip() or not rs[0][2]:
        return False
    # bold words, possibly followed by a plain qualifier such as "(Selected)"
    bold = sum(len(r[1].strip()) for r in rs if r[2])
    return bold >= 0.6 * sum(len(r[1].strip()) for r in rs) and "<w:ind " not in ppr(p)


def keep_next(p):
    """Adds Word's 'keep with next' to a paragraph, so a heading never ends a page. Changes the page flow only."""
    pp = ppr(p)
    if "<w:keepNext/>" in pp:
        return p
    if not pp:
        return re.sub(r"^(<w:p(?:\s[^>]*)?>)", r"\1<w:pPr><w:keepNext/></w:pPr>", p, count=1)
    m = re.search(r"<w:pStyle [^>]*/>", pp)
    new = pp[:m.end()] + "<w:keepNext/>" + pp[m.end():] if m else pp.replace("<w:pPr>", "<w:pPr><w:keepNext/>", 1)
    return p.replace(pp, new, 1)


def heading_key(text):
    t = text.strip().lower()
    for rx, k in HEADING_KEYS:
        if re.search(rx, t):
            return k
    return None


# ------------------------------------------------------------------ template analysis

def analyse(path):
    """Reads a .docx (a copy) and describes what can be filled: header blocks, sections with their heading and
    prototype paragraphs, the layout family. Nothing is written."""
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    _, blocks, sect, _ = body_blocks(xml)
    heads = [i for i, b in enumerate(blocks) if b.startswith("<w:p") and is_heading(b)]
    # bold lines before the first known section (the name) belong to the header
    while heads and heading_key(ptext(blocks[heads[0]])) is None:
        heads.pop(0)
    info = {"version": ANALYSIS, "blocks": len(blocks), "headings": [], "family": "unsupported", "reason": "", "tables": sum(1 for b in blocks if b.startswith("<w:tbl"))}
    if not heads:
        info["reason"] = "No section headings found (bold short lines or a heading style)."
        return info
    info["header_end"] = heads[0]
    pg = re.search(r'<w:pgSz w:w="(\d+)" w:h="(\d+)"', sect)
    mar = re.search(r'<w:pgMar ([^>]*)/>', sect)
    margins = dict(re.findall(r'w:(\w+)="(\d+)"', mar.group(1))) if mar else {}
    info["page_twips"] = [int(pg.group(1)), int(pg.group(2))] if pg else None
    info["margins_twips"] = {k: int(v) for k, v in margins.items()}
    line_votes = block_votes = 0
    for n, hi in enumerate(heads):
        end = heads[n + 1] if n + 1 < len(heads) else len(blocks)
        body = [j for j in range(hi + 1, end) if blocks[j].startswith("<w:p") and ptext(blocks[j]).strip()]
        entry = next((j for j in body if not has_num(blocks[j])), None)
        bullet = next((j for j in body if has_num(blocks[j])), None)
        text = ptext(blocks[hi]).strip()
        joined = entry is not None and "\n" in ptext(blocks[entry]).strip()
        info["headings"].append({"index": hi, "text": text, "key": heading_key(text), "entry": entry, "bullet": bullet,
                                 "joined": joined, "end": end})
        for j in body:
            t = ptext(blocks[j])
            if re.search(r"\t\s*\S*\s*(\w{3,9}\.? )?\d{4}.*\n", t):
                block_votes += 1
            elif DATE_START.match(t.strip()):
                line_votes += 1
    if block_votes >= 2 and block_votes >= line_votes / 2:
        info["family"] = "block"
    elif line_votes >= 3:
        info["family"] = "line"
    else:
        info["reason"] = "Entries follow no layout the app knows (neither 'date – title' lines nor 'organisation, dates, title' blocks)."
    if info["tables"]:
        info["family"] = "unsupported"
        info["reason"] = "The layout uses tables; filling tables is not built."
    return info


# ------------------------------------------------------------------ template library

def tpl_dir():
    p = os.path.join(paths.data_dir(), "CV", "templates")
    os.makedirs(p, exist_ok=True)
    return p


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def guess_kind(name, info):
    n = name.lower()
    if "vitae" in n or re.search(r"\bcv\b", n):
        return "academic"
    return "resume"


def register(src, name=None, kind=None):
    """Copies one of the user's .docx files into the template library (once per content) and analyses the copy."""
    if not os.path.isfile(src) or not src.lower().endswith(".docx") or os.path.basename(src).startswith("~$"):
        raise HttpError(400, "Choose a Word file (.docx)")
    digest = sha256(src)
    old = db.one("SELECT * FROM cv_templates WHERE sha256=?", (digest,))
    if old:
        also = json.loads(old["also_at"] or "[]")
        if src != old["source_path"] and src not in also:
            db.update("cv_templates", old["id"], {"also_at": json.dumps(also + [src])})
        return old["id"], False
    dst = os.path.join(tpl_dir(), digest[:16] + ".docx")
    if not os.path.exists(dst):
        shutil.copyfile(src, dst + ".tmp")
        os.replace(dst + ".tmp", dst)
    if sha256(dst) != digest:
        raise HttpError(500, "The copy differs from the original")
    info = analyse(dst)
    stem = os.path.splitext(src)[0]
    ref = next((stem + e for e in (".pdf", " .pdf") if os.path.exists(stem + e)), "")
    t = db.now()
    tid = db.insert("cv_templates", {
        "name": name or os.path.basename(src), "kind": kind or guess_kind(os.path.basename(src), info), "family": info["family"],
        "source_path": src, "source_mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(src))), "sha256": digest,
        "copy_rel": os.path.relpath(dst, paths.data_dir()), "reference_pdf": ref, "info": json.dumps(info), "also_at": "[]",
        "status": "ready" if info["family"] != "unsupported" else "unsupported", "note": info.get("reason", ""), "created_at": t})
    return tid, True


def discover():
    found = []
    for root in SEARCH:
        if not os.path.isdir(root):
            continue
        for dp, dn, fn in os.walk(root):
            dn[:] = [d for d in dn if not d.startswith(".")]
            if dp.count(os.sep) - root.count(os.sep) > 3:
                continue
            for f in fn:
                if f.lower().endswith(".docx") and not f.startswith("~$") and NAME_RX.search(f):
                    found.append(os.path.join(dp, f))
    return sorted(set(found))


def template(tid):
    t = dict(need(db.one("SELECT * FROM cv_templates WHERE id=?", (tid,)), "Template"))
    t["info"] = json.loads(t["info"] or "{}")
    t["also_at"] = json.loads(t["also_at"] or "[]")
    t["defaults"] = [r["kind"] for r in db.q("SELECT kind FROM cv_template_defaults WHERE template_id=?", (tid,))]
    t["path"] = os.path.join(paths.data_dir(), t["copy_rel"])
    if t["info"].get("version") != ANALYSIS and os.path.exists(t["path"]):
        t["info"] = analyse(t["path"])
        t["family"] = t["info"]["family"]
        t["status"] = "ready" if t["family"] != "unsupported" else "unsupported"
        t["note"] = t["info"].get("reason", "")
        db.update("cv_templates", t["id"], {"info": json.dumps(t["info"]), "family": t["family"], "status": t["status"], "note": t["note"]})
    t["copy_ok"] = os.path.exists(t["path"]) and sha256(t["path"]) == t["sha256"]
    t["source_exists"] = os.path.exists(t["source_path"])
    return t


TEMPLATE_KIND = {"academic": "academic", "professional": "academic", "research": "academic", "teaching": "academic",
                 "resume_ats": "resume", "resume_visual": "resume"}


def default_template(kind, explain=False):
    """The template the user chose for this kind of document; without a choice, the newest usable file of the right kind."""
    r = db.one("SELECT d.template_id FROM cv_template_defaults d JOIN cv_templates t ON t.id=d.template_id "
               "WHERE d.kind=? AND t.archived_at IS NULL AND t.status='ready'", (kind,))
    if r:
        return (r["template_id"], "chosen") if explain else r["template_id"]
    r = db.one("SELECT id FROM cv_templates WHERE kind=? AND status='ready' AND archived_at IS NULL ORDER BY source_mtime DESC LIMIT 1",
               (TEMPLATE_KIND.get(kind, "resume"),))
    tid = r["id"] if r else None
    return (tid, "newest") if explain else tid


@route("GET", "/api/cv/templates")
def templates_list(req):
    rows = db.q("SELECT id FROM cv_templates WHERE archived_at IS NULL ORDER BY kind, source_mtime DESC")
    return {"items": [template(r["id"]) for r in rows],
            "defaults": {k: dict(zip(("template_id", "how"), default_template(k, True))) for k in cv.KINDS}, "word": word_state()}


@route("POST", "/api/cv/templates/discover")
def templates_discover(req):
    added, known = [], 0
    for p in discover():
        try:
            tid, new = register(p)
        except HttpError:
            continue
        if new:
            added.append(tid)
        else:
            known += 1
    return {"added": added, "known": known}


@route("POST", "/api/cv/templates")
def templates_add(req):
    tid, new = register((req.body.get("path") or "").strip(), req.body.get("name"), req.body.get("kind"))
    return {"id": tid, "new": new, "template": template(tid)}


@route("PATCH", r"/api/cv/templates/(?P<id>\d+)")
def templates_patch(req):
    t = template(int(req.params["id"]))
    d = {}
    for k in ("name", "kind", "note"):
        if k in req.body:
            d[k] = req.body[k]
    if req.body.get("archive") is not None:
        d["archived_at"] = db.now() if req.body["archive"] else None
    if d:
        db.update("cv_templates", t["id"], d)
    if "default_for" in req.body:
        for kind in req.body["default_for"]:
            if kind not in cv.KINDS:
                raise HttpError(400, "Unknown kind")
            if t["status"] != "ready":
                raise HttpError(409, "This template cannot be filled automatically: " + (t["note"] or ""))
            db.run("DELETE FROM cv_template_defaults WHERE kind=?", (kind,))
            db.insert("cv_template_defaults", {"kind": kind, "template_id": t["id"]})
    return template(t["id"])


@route("GET", r"/api/cv/templates/(?P<id>\d+)/(?P<what>original|reference)")
def template_file(req):
    t = template(int(req.params["id"]))
    p = t["path"] if req.params["what"] == "original" else t["reference_pdf"]
    if not p or not os.path.exists(p):
        raise HttpError(404, "Not available")
    ct = "application/pdf" if p.endswith(".pdf") else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    return Response(file=p, ctype=ct, headers={"Content-Disposition": f'inline; filename="{os.path.basename(p)}"'})


# ------------------------------------------------------------------ filling a template

def _rpr_of(p, bold):
    for rp, t, b, k in runs(p):
        if k == "t" and t.strip() and b == bold:
            return rp
    for rp, t, b, k in runs(p):
        if k == "t" and t.strip():
            if bold and "<w:b/>" not in rp:
                return rp.replace("<w:rPr>", "<w:rPr><w:b/><w:bCs/>", 1) if rp else "<w:rPr><w:b/><w:bCs/></w:rPr>"
            if not bold:
                return re.sub(r"<w:b(Cs)?(/>| w:val=\"[^\"]*\"/>)", "", rp)
            return rp
    return "<w:rPr><w:b/></w:rPr>" if bold else ""


def _link_rpr(blocks):
    for b in blocks:
        m = re.search(r"<w:hyperlink\b.*?</w:hyperlink>", b, re.S)
        if m:
            rp = re.search(r"<w:rPr>.*?</w:rPr>", m.group(0), re.S)
            if rp:
                return rp.group(0)
    return None


class Filler:
    def __init__(self, path, info):
        self.path, self.info = path, info
        with zipfile.ZipFile(path) as z:
            self.xml = z.read("word/document.xml").decode("utf-8")
            self.rels = z.read("word/_rels/document.xml.rels").decode("utf-8")
        self.prefix, self.blocks, self.sect, self.suffix = body_blocks(self.xml)
        self.link_rpr = _link_rpr(self.blocks)
        self.new_rels = []
        self.notes = []
        heads = info["headings"]
        self.by_key = {}
        for h in heads:
            if h["key"] and h["key"] not in self.by_key:
                self.by_key[h["key"]] = h
        # generic prototypes: the first section with entries and the first with bullets
        self.generic = next((h for h in heads if h["entry"] is not None and h["key"] in ("professional", "teaching", "leadership", "education")), None) \
            or next((h for h in heads if h["entry"] is not None), heads[0])
        self.generic_bullet = self._common_bullet()
        # for sections the template does not have: its most ordinary heading (one without an extra blank line)
        plain_heads = [h for h in heads if not ptext(self.blocks[h["index"]]).startswith("\n")]
        self.heading_proto = self.blocks[(plain_heads or heads)[0]["index"]]
        W = info.get("page_twips") or [12240, 15840]
        m = info.get("margins_twips") or {}
        self.text_w = W[0] - m.get("left", 1440) - m.get("right", 1440)

    # -- runs
    def r(self, rpr, text):
        out = []
        parts = re.split(r"(\t|\n)", text)
        for part in parts:
            if part == "\t":
                out.append(f"<w:r>{rpr}<w:tab/></w:r>")
            elif part == "\n":
                out.append(f"<w:r>{rpr}<w:br/></w:r>")
            elif part:
                out.append(f'<w:r>{rpr}<w:t xml:space="preserve">{escape(part)}</w:t></w:r>')
        return "".join(out)

    def link(self, url, text, plain_rpr):
        rid = f"rIdCv{len(self.new_rels) + 1}"
        self.new_rels.append((rid, url))
        rp = self.link_rpr or plain_rpr.replace("<w:rPr>", '<w:rPr><w:u w:val="single"/>', 1) if plain_rpr else '<w:rPr><w:u w:val="single"/></w:rPr>'
        return f'<w:hyperlink r:id="{rid}" w:history="1">{self.r(rp, text)}</w:hyperlink>'

    def para(self, proto, inner, ppr_override=None):
        pp = ppr_override if ppr_override is not None else ppr(proto)
        open_tag = re.match(r"<w:p(?:\s[^>]*)?>", proto)
        ot = re.sub(r'\s+w14:(paraId|textId)="[^"]*"', "", open_tag.group(0)) if open_tag else "<w:p>"
        return f"{ot}{pp}{inner}</w:p>"

    # -- sections
    def heading(self, key, text):
        h = self.by_key.get(key)
        if h and text == h["text"]:
            return keep_next(self.blocks[h["index"]])   # the template's own heading, plus 'keep with next' (page flow only)
        proto = self.blocks[h["index"]] if h else self.heading_proto
        rp = _rpr_of(proto, True)
        # keep a leading line break if the template's heading starts with one (it is part of its spacing)
        lead = "\n" if ptext(proto).startswith("\n") else ""
        if not h:
            self.notes.append(f"Section '{text}' is not in the template; its heading copies the template's '{ptext(self.heading_proto).strip()}' format.")
        return keep_next(self.para(proto, self.r(rp, lead + text)))

    def _bullets_in(self, h):
        out = []
        for j in range(h["index"] + 1, h["end"]):
            b = self.blocks[j]
            if b.startswith("<w:p") and has_num(b) and ptext(b).strip() and ('w:numId w:val="0"' not in ppr(b) or ptext(b).lstrip().startswith("•")):
                out.append(j)
        return out

    def _common_bullet(self):
        """The bullet paragraph the template uses most in its experience sections (the template may mix several)."""
        heads = self.info["headings"]
        pref = [h for h in heads if h["key"] in ("professional", "teaching", "research", "leadership")] or heads
        cands = [j for h in pref for j in self._bullets_in(h)] or [j for h in heads for j in self._bullets_in(h)]
        if not cands:
            return None
        sig = lambda j: (style_of(self.blocks[j]), re.sub(r"\s+", "", re.search(r'w:numId w:val="(\d+)"', ppr(self.blocks[j])).group(1)) if re.search(r'w:numId w:val="(\d+)"', ppr(self.blocks[j])) else "")  # noqa: E731
        count = {}
        for j in cands:
            count[sig(j)] = count.get(sig(j), 0) + 1
        def wraps_well(j):
            ind = re.search(r"<w:ind [^>]*/>", ppr(self.blocks[j]))
            ind = ind.group(0) if ind else ""
            return "w:hanging" in ind or ("w:firstLine" not in ind)
        # a bullet whose wrapped lines align under the text; then the most used form
        return max(cands, key=lambda j: (wraps_well(j), count[sig(j)], -j))

    def chars_per_line(self):
        """About how many characters of 10 to 11 pt text fit on one line of this template (Calibri-like widths)."""
        m = re.search(r'<w:sz w:val="(\d+)"', self.xml)
        pt = int(m.group(1)) / 2 if m else 11
        return int(self.text_w / 20 / (pt * 0.47))

    def pub_subheading(self):
        """An underlined line inside the template's Publications (e.g. 'Conference Papers (Accepted, Forthcoming)'),
        reused byte for byte before accepted papers."""
        h = self.by_key.get("publications")
        if not h:
            return None
        for j in range(h["index"] + 1, h["end"]):
            b = self.blocks[j]
            rs = [r for r in runs(b) if r[3] == "t" and r[1].strip()]
            if rs and all("<w:u " in r[0] for r in rs):
                return b
        return None

    def proto_entry(self, key):
        h = self.by_key.get(key)
        if h and h["entry"] is not None:
            return self.blocks[h["entry"]], h["joined"]
        g = self.generic
        return self.blocks[g["entry"] if g["entry"] is not None else g["index"]], False

    def proto_bullet(self, key):
        h = self.by_key.get(key)
        if h and h["bullet"] is not None and key in ("awards", "competitions", "certifications", "languages", "exhibitions", "presentations", "publications"):
            return self.blocks[h["bullet"]]          # list sections keep their own line style
        if h:
            own = self._bullets_in(h)
            if own and self.generic_bullet is not None and key not in ("professional", "teaching", "research", "leadership", "entrepreneurship"):
                return self.blocks[own[0]]
        return self.blocks[self.generic_bullet] if self.generic_bullet is not None else None


PHONE = re.compile(r"(\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
LINKEDIN = re.compile(r"(https?://)?(www\.)?linkedin\.com/[^\s|<]+")


def update_header(F, block, prof):
    """The header keeps its formatting; its contact text follows the profile. A value is replaced only inside one text
    run; the same number written another way ('+1 773-822-5700') is left as the template has it."""
    def digits(x):
        d = re.sub(r"\D", "", x)
        return d[1:] if len(d) == 11 and d.startswith("1") else d
    links = {l["label"].lower(): l["url"] for l in prof.get("links") or [] if l.get("url")}
    li = links.get("linkedin", "")
    li_text = re.sub(r"^https?://(www\.)?", "", li).rstrip("/")

    def fix(m):
        open_, txt, close = m.group(1), _unxml(m.group(2)), m.group(3)
        new = txt
        if prof.get("email"):
            new = EMAIL.sub(lambda x: x.group(0) if x.group(0).lower() == prof["email"].lower() else prof["email"], new)
        if prof.get("phone"):
            new = PHONE.sub(lambda x: x.group(0) if digits(x.group(0)) == digits(prof["phone"]) else prof["phone"], new)
        if li_text:
            new = LINKEDIN.sub(lambda x: x.group(0) if x.group(0).rstrip("/").lower().endswith(li_text.lower().split("linkedin.com")[-1]) else li_text, new)
        if new != txt:
            F.notes.append(f"Header: '{txt.strip()}' now reads '{new.strip()}' (from your profile).")
        return open_ + escape(new) + close
    block = re.sub(r"(<w:t(?:\s[^>]*)?>)(.*?)(</w:t>)", fix, block, flags=re.S)
    # links in the header: mailto and LinkedIn addresses follow the profile too
    for rid in re.findall(r'<w:hyperlink r:id="([^"]+)"', block):
        m = re.search(r'(<Relationship [^>]*Id="%s"[^>]*Target=")([^"]+)(")' % re.escape(rid), F.rels) or \
            re.search(r'(<Relationship [^>]*Target=")([^"]+)("[^>]*Id="%s")' % re.escape(rid), F.rels)
        if not m:
            continue
        target = m.group(2)
        new = target
        if target.startswith("mailto:") and prof.get("email") and target[7:].strip().lower().replace("%20", "") != prof["email"].lower():
            new = "mailto:" + prof["email"]
        elif "linkedin.com" in target and li and li_text.split("linkedin.com")[-1].lower() not in target.lower():
            new = li
        if new != target:
            F.rels = F.rels.replace(m.group(0), m.group(1) + escape(new) + m.group(3))
            F.notes.append(f"Header link {target} now points to {new}.")
    return block


def _rest(e):
    """Organisation and place without repeating the place when the organisation already names it."""
    org, loc = (e.get("org") or "").strip(), (e.get("location") or "").strip()
    if loc and loc.lower() in org.lower():
        loc = ""
    return ", ".join(x for x in (org, loc) if x)


def _sentence(s):
    s = (s or "").strip()
    return s if not s or s[-1] in ".!?)" else s + "."


def fill(t, doc, data):
    """Returns (docx bytes, notes) for document `doc` filled into template `t`."""
    from . import cvrender
    info = t["info"]
    if info.get("family") not in ("line", "block"):
        raise HttpError(409, "This template cannot be filled automatically: " + (t.get("note") or ""))
    F = Filler(t["path"], info)
    fam = info["family"]
    st = doc["settings"]
    out = [update_header(F, b, data["profile"]) for b in F.blocks[:info["header_end"]]]
    heads = st.get("headings") or {}
    for sec in doc["content"].get("sections", []):
        if not sec.get("visible", True):
            continue
        items = [(it, data["entries"].get(str(it["id"]))) for it in sec.get("entries", []) if it.get("include", True)]
        items = [cvrender.resolve(it, e) | {"_brk": it.get("break_before")} for it, e in items if e]
        if not items:
            continue
        key = sec["key"]
        h = F.by_key.get(key)
        label = sec.get("heading") or heads.get(key) or (h["text"] if h else cv.SECTION_LABEL[key])
        if fam == "block" and not (sec.get("heading") or heads.get(key)) and not h:
            label = label.upper() if F.heading_proto and ptext(F.heading_proto).strip().isupper() else label
        if sec.get("break_before"):
            out.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        out.append(F.heading(key, label))
        proto, joined = F.proto_entry(key)
        plain, bold = _rpr_of(proto, False), _rpr_of(proto, True)
        if fam == "line":
            out += _line_entries(F, key, items, proto, joined, plain, bold, st)
        else:
            out += _block_entries(F, key, items, proto, plain, bold, st)
    # what followed the last section in the template (empty paragraphs) stays
    last = info["headings"][-1]["end"]
    out += [b for b in F.blocks[last:]]
    xml = F.prefix + "".join(out) + F.sect + F.suffix
    rels = F.rels
    if F.new_rels:
        add = "".join(f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="{escape(u)}" TargetMode="External"/>'
                      for rid, u in F.new_rels)
        rels = rels.replace("</Relationships>", add + "</Relationships>")
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(t["path"]) as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data_ = zin.read(item.filename)
            if item.filename == "word/document.xml":
                data_ = xml.encode("utf-8")
            elif item.filename == "word/_rels/document.xml.rels":
                data_ = rels.encode("utf-8")
            zout.writestr(item, data_)
    return buf.getvalue(), F.notes


def _date(e, st):
    return cv.date_range(e, st.get("date_style", "month"))


def _line_entries(F, key, items, proto, joined, plain, bold, st):
    """CV layout: 'date – Title, organisation, details' in one paragraph per entry (or joined by line breaks when the
    template joins them, as in its Education and Skills)."""
    paras = []
    if key == "skills":
        inner = []
        for i, e in enumerate(items):
            if i:
                inner.append(F.r(plain, "\n"))
            inner.append(F.r(_rpr_of(proto, True), e["title"] + ": ") + F.r(plain, e.get("description") or ""))
        return [F.para(proto, "".join(inner))]
    sub = F.pub_subheading() if key == "publications" else None
    done_sub = False
    for e in items:
        inner = []
        if key == "publications" and sub and not done_sub and (e.get("extra") or {}).get("pub_status") in ("accepted", "forthcoming", "submitted"):
            paras.append(("raw", sub))
            done_sub = True
        if key == "publications":
            ex = e.get("extra") or {}
            au = ex.get("authors") or ""
            year = (e.get("start") or "")[:4]
            me = cv.cite_name() if st.get("bold_name_in_citations") else ""
            parts = re.split("(" + re.escape(me) + ")", au) if me else [au]
            for p_ in parts:
                if p_:
                    inner.append(F.r(bold if p_ == me else plain, p_))
            tail = (f" ({year}). " if year else " ") + _sentence(e["title"]) + (" " + _sentence(ex["venue"]) if ex.get("venue") else "") + \
                   (" (" + ex["status_text"] + ")" if ex.get("status_text") else "") + " "
            inner.append(F.r(plain, tail))
            if e.get("url"):
                inner.append(F.link(e["url"], e["url"], plain))
        elif key in ("languages",):
            inner.append(F.r(bold, e["title"]) + F.r(plain, (", " + e["description"]) if e.get("description") else ""))
        elif key == "references":
            em = (e.get("extra") or {}).get("email") or ""
            inner.append(F.r(bold, e["title"]) + F.r(plain, "\n" + (e.get("description") or "")))
            if em:
                inner.append(F.r(plain, "\nemail: ") + F.link("mailto:" + em, em, plain))
        elif key == "summary":
            inner.append(F.r(plain, e.get("description") or ""))
        else:
            d = _date(e, st)
            rest = _rest(e)
            desc = " ".join(_sentence(x) for x in [e.get("description") or ""] + list(e.get("bullets") or []) if x.strip())
            if e.get("meta") and not desc:
                desc = e["meta"]
            inner.append(F.r(plain, (d + " – ") if d else ""))
            inner.append(F.r(bold, e.get("title") or ""))
            # the CV's own punctuation: details follow the title after commas
            desc = desc[:-1] if desc.endswith(".") and not (e.get("bullets")) else desc
            sep = ". " if desc[:1].isupper() else ", "
            tail = (", " + rest if rest else "") + ((sep if rest else ", ") + desc if desc else "")
            inner.append(F.r(plain, tail))
        paras.append("".join(inner))
    if joined and key not in ("publications", "references"):
        return [F.para(proto, F.r(plain, "\n").join(paras))]
    return [x[1] if isinstance(x, tuple) else F.para(proto, x) for x in paras]


def _right_tab_ppr(F, proto):
    """The prototype's paragraph properties with one right-aligned tab stop at the right edge of the text, instead of
    the hand-placed tabs and spaces of the template (they only line up for the template's own words)."""
    pp = ppr(proto)
    ind_r = re.search(r'<w:ind [^>]*w:right="(\d+)"', pp)
    pos = F.text_w - (int(ind_r.group(1)) if ind_r else 0)
    tab = f'<w:tabs><w:tab w:val="right" w:pos="{pos}"/></w:tabs>'
    if "<w:tabs>" in pp:
        return re.sub(r"<w:tabs>.*?</w:tabs>", tab, pp, flags=re.S)
    if not pp:
        return f"<w:pPr>{tab}</w:pPr>"
    # w:tabs comes after pStyle/keepNext/numPr/pBdr/shd in the schema order
    m = re.search(r"<w:spacing|<w:ind|<w:jc|<w:rPr|</w:pPr>", pp)
    return pp[:m.start()] + tab + pp[m.start():]


UPPER_DATE = re.compile(r"\b(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC|FALL|SPRING|SUMMER|PRESENT)\b")


def block_pattern(proto):
    """How the template writes an entry: which line comes first (bold title or organisation), capitals, date case."""
    t = ptext(proto)
    first = t.split("\n")[0]
    head = first.split("\t")[0].strip()
    rs = [r for r in runs(proto) if r[3] == "t" and r[1].strip()]
    title_first = bool(rs) and rs[0][2]
    return {"title_first": title_first, "upper_title": title_first and head.isupper() and len(head) > 2,
            "upper_dates": bool(UPPER_DATE.search(first))}


def typed_bullet(bproto):
    """'• ' typed as text (list numbering switched off), as in some of the user's files."""
    if bproto is None:
        return ""
    t = ptext(bproto).lstrip()
    return "• " if t.startswith("•") and ('w:numId w:val="0"' in ppr(bproto) or "<w:numPr>" not in ppr(bproto)) else ""


def _block_entries(F, key, items, proto, plain, bold, st):
    """Resume layout, learned from the template's own first entry of the section: either 'organisation <tab> dates /
    bold title' or 'BOLD TITLE <tab> DATES / organisation', then bullets (list bullets or typed '• ')."""
    paras = []
    bproto = F.proto_bullet(key)
    if key == "summary":
        return [F.para(proto, F.r(plain, e.get("description") or "")) for e in items]
    if key == "skills":
        h = F.by_key.get("skills")
        sp = F.blocks[next((j for j in range(h["index"] + 1, h["end"]) if ptext(F.blocks[j]).strip()), h["index"] + 1)] if h else proto
        sb, spl = _rpr_of(sp, True), _rpr_of(sp, False)
        for e in items:
            items_ = " | ".join(x.strip() for x in (e.get("description") or "").split(","))
            paras.append(F.para(sp, F.r(sb, e["title"] + ": ") + F.r(spl, items_)))
        return paras
    pat = block_pattern(proto)

    def dt(e):
        d = _date(e, st)
        return d.upper() if pat["upper_dates"] else d
    if key in ("awards", "competitions", "certifications", "languages", "exhibitions", "presentations", "publications") and bproto is not None:
        bplain = _rpr_of(bproto, False)
        bt = ptext(bproto)
        prefix = typed_bullet(bproto)
        with_tab = "\t" in bt.strip()
        trail = "\n" if bt.endswith("\n") else ""
        lppr = _right_tab_ppr(F, bproto) if with_tab else None
        for e in items:
            d = dt(e)
            if key == "publications":
                ex = e.get("extra") or {}
                txt = f"{ex.get('authors', '')} ({(e.get('start') or '')[:4]}). {_sentence(e['title'])} {ex.get('venue', '')}".strip()
            else:
                txt = e.get("title") or ""
                if e.get("org") and e["org"].lower() not in txt.lower():
                    txt += ", " + e["org"]
            if with_tab and d and len(prefix + txt) + len(d) + 6 <= F.chars_per_line():
                txt = prefix + txt + "\t" + d + trail
            else:
                txt = prefix + txt + (f" ({d})" if d else "") + trail
            paras.append(F.para(bproto, F.r(bplain, txt), lppr))
        return paras
    tab_ppr = _right_tab_ppr(F, proto)
    for e in items:
        d = dt(e)
        rest = _rest(e) or ""
        title = e.get("title") or ""
        ex = e.get("extra") or {}
        extra_t = ""
        if key == "education" and ex.get("gpa") and ex.get("show_gpa"):
            extra_t = f"   (GPA {ex['gpa']})"
        if e.get("meta"):
            extra_t += " (" + e["meta"] + ")"
        if pat["title_first"]:
            inner = F.r(bold, title.upper() if pat["upper_title"] else title) + (F.r(plain, "\t" + d) if d else "") + F.r(plain, "\n") + \
                F.r(plain, rest + extra_t)
        else:
            inner = F.r(plain, rest) + (F.r(plain, "\t" + d) if d else "") + F.r(plain, "\n") + F.r(bold, title) + F.r(plain, extra_t)
        paras.append(F.para(proto, inner, tab_ppr))
        if key == "education":      # the resume shows the degree line only; a typed bullet still appears
            bullets = [b for b in (e.get("bullets") or []) if b.strip()]
        else:
            bullets = [b for b in (e.get("bullets") or []) if b.strip()] or ([e["description"]] if e.get("description") else [])
        if bproto is not None:
            bplain = _rpr_of(bproto, False)
            prefix = typed_bullet(bproto)
            for b in bullets:
                paras.append(F.para(bproto, F.r(bplain, prefix + _sentence(b))))
        elif bullets:
            paras.append(F.para(proto, F.r(plain, " ".join(_sentence(b) for b in bullets))))
    return paras


# ------------------------------------------------------------------ PDF from Word

_word_lock = threading.Lock()


def word_dir():
    p = os.environ.get("DR_WORD_DIR") or os.path.join(APP_ROOT, "Exports", "CV", "Word conversion")
    os.makedirs(p, exist_ok=True)
    return p


def word_state():
    return {"installed": os.path.isdir("/Applications/Microsoft Word.app"), "folder": word_dir(),
            "note": "Word makes the PDF. It needs access to this folder once ('Grant File Access': choose the ResearchWorkspace folder)."}


@route("POST", "/api/cv/word-check")
def word_check(req):
    """Asks Word, from this server process, to make a PDF of a registered template copy: the same path the preview
    and the export take (Automation permission, Word's file access, the template's fonts)."""
    st = word_state()
    st["started_by"] = starter_app()
    if not st["installed"]:
        return {**st, "ok": False, "detail": "Microsoft Word is not installed in /Applications."}
    row = db.conn().execute("SELECT id FROM cv_templates WHERE archived_at IS NULL AND status = 'ready' ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        return {**st, "ok": False, "detail": "No usable Word template is registered yet."}
    t = template(row["id"])
    import tempfile
    t0 = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        pdf = os.path.join(tmp, "check.pdf")
        try:
            word_pdf(t["path"], pdf)
        except HttpError as e:
            return {**st, "ok": False, "detail": str(e.message if hasattr(e, "message") else e), "template": t["name"]}
        size = os.path.getsize(pdf)
    return {**st, "ok": True, "seconds": round(time.time() - t0, 1), "template": t["name"], "pdf_bytes": size,
            "detail": f"Word made a PDF of {t['name']} in {round(time.time() - t0, 1)} s from this server (started by {st['started_by']})."}


def starter_app():
    """The application that started this server (Terminal for the launcher). macOS asks permission per application
    before it may control Word, so the message must name this one."""
    pid = os.getpid()
    for _ in range(12):
        try:
            out = subprocess.run(["ps", "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            break
        if not out:
            break
        ppid, comm = out.split(None, 1)
        m = re.search(r"/([^/]+)\.app/Contents/MacOS/", comm)
        if m and m.group(1) != "Python":
            return m.group(1)
        pid = int(ppid)
        if pid <= 1:
            break
    return "Terminal"


def word_error(stderr):
    """Plain advice for the ways Word automation fails on macOS."""
    err = (stderr or "").strip()
    if "-1743" in err or "Not authorized to send Apple events" in err:
        app = starter_app()
        return (f"macOS has not allowed {app} to control Microsoft Word. Open System Settings, Privacy & Security, Automation, "
                f"find {app} and switch on Microsoft Word. Then choose Update.")
    if "-1712" in err or "timed out" in err.lower():
        return ("Word did not answer in time. It is probably showing a dialog (for example 'Grant File Access': choose the "
                "ResearchWorkspace folder once, or a sign-in or update message). Close it in Word, then choose Update.")
    return ("Word did not make the PDF: " + (err[-300:] or "no answer") +
            ". If Word shows 'Grant File Access', choose the ResearchWorkspace folder once.")


def word_pdf(docx_path, pdf_path, timeout=150):
    """Microsoft Word opens a copy of the .docx in its access folder, saves it as PDF and closes it without saving."""
    if not os.path.isdir("/Applications/Microsoft Word.app"):
        raise HttpError(409, "Microsoft Word is not installed; the PDF is made by Word so it looks exactly like the Word file.")
    with _word_lock:
        wd = word_dir()
        tag = hashlib.sha1(f"{docx_path}{time.time()}".encode()).hexdigest()[:10]
        src = os.path.join(wd, f"cv-{tag}.docx")
        out = os.path.join(wd, f"cv-{tag}.pdf")
        shutil.copyfile(docx_path, src)
        name = os.path.basename(src)
        script = f'''with timeout of {timeout} seconds
tell application "Microsoft Word"
  open POSIX file "{src}"
  set d to document "{name}"
  save as d file name "{out}" file format format PDF
  close d saving no
end tell
end timeout'''
        try:
            r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout + 20)
            if r.returncode != 0 or not os.path.exists(out):
                raise HttpError(500, word_error(r.stderr))
            shutil.move(out, pdf_path)
        finally:
            for p in (src, out, os.path.join(wd, "~$" + name[2:])):
                try:
                    os.remove(p)
                except OSError:
                    pass
    return pdf_path


def template_order(t, content, kind):
    """Sections in the order of the template; sections the template does not have follow, hidden for resumes."""
    keys = []
    for h in t["info"].get("headings", []):
        if h.get("key") and h["key"] not in keys:
            keys.append(h["key"])
    secs = content["sections"]
    first = [s for k in keys for s in secs if s["key"] == k]
    rest = [s for s in secs if s["key"] not in keys]
    if kind.startswith("resume"):
        for s in rest:
            s["visible"] = False
    content["sections"] = first + rest
    return content
