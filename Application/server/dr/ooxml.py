"""Reading and careful editing of Word (.docx) and PowerPoint (.pptx) files, standard library only.

Both formats are zip archives of XML parts. Reading uses the XML parser. Editing never re-writes a whole
part through a parser: it changes only the characters of the touched paragraph, slide entry or relationship
and copies every other byte of the archive unchanged. That is what keeps styles, masters, layouts, pictures
and everything this module does not understand exactly as Word or PowerPoint wrote them.
"""
import html
import io
import json
import posixpath
import re
import struct
import zipfile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"

REFS_RE = re.compile(r"^\s*(\d+[.\s]+)?(references|reference list|bibliography|works cited|literature cited|sources)\s*$", re.I)
CAPTION_RE = re.compile(r"^\s*(figure|fig\.|table|image|diagram|plate|source)\s*[\dIVX]*[.:]", re.I)
TITLE_PH = ("title", "ctrTitle")
SKIP_PH = ("sldNum", "dt", "ftr", "hdr", "sldImg")


class Unsupported(Exception):
    """An edit that cannot be made without risking the file. The message is shown to the user."""


def _rels(z, part):
    """Relationships of a part: id -> (type, target path inside the archive, external)."""
    d, f = posixpath.split(part)
    name = f"{d}/_rels/{f}.rels" if d else f"_rels/{f}.rels"
    out = {}
    try:
        root = ET.fromstring(z.read(name))
    except KeyError:
        return out
    for r in root:
        t, typ = r.get("Target") or "", (r.get("Type") or "").rsplit("/", 1)[-1]
        if r.get("TargetMode") == "External":
            out[r.get("Id")] = (typ, t, True)
        else:
            out[r.get("Id")] = (typ, t.lstrip("/") if t.startswith("/") else posixpath.normpath(posixpath.join(d, t)), False)
    return out


def _core(z):
    meta = {}
    try:
        for el in ET.fromstring(z.read("docProps/core.xml")):
            tag = el.tag.split("}")[-1]
            if tag in ("title", "creator", "lastModifiedBy", "modified") and (el.text or "").strip():
                meta[tag] = el.text.strip()
    except Exception:
        pass
    return meta


# ------------------------------------------------------------------ Word: reading

_SKIP_W = {W + "del", W + "moveFrom", W + "pPr", W + "rPr", W + "drawing", W + "pict", W + "instrText", W + "delText",
           W + "object"}


def _wtext(el):
    """The visible text of a paragraph or cell. Deleted (tracked) text, field codes and text boxes are left out."""
    out = []

    def walk(e):
        for c in e:
            t = c.tag
            if t == W + "t":
                out.append(c.text or "")
            elif t == W + "tab":
                out.append("\t")
            elif t in (W + "br", W + "cr"):
                out.append("\n")
            elif t == W + "noBreakHyphen":
                out.append("-")
            elif t in _SKIP_W or t.endswith("}AlternateContent"):
                continue
            else:
                walk(c)
    walk(el)
    return "".join(out)


def _styles(z):
    """style id -> (name, heading level or None)."""
    out = {}
    try:
        root = ET.fromstring(z.read("word/styles.xml"))
    except KeyError:
        return out
    raw = {}
    for s in root.iter(W + "style"):
        name = (s.find(W + "name").get(W + "val") if s.find(W + "name") is not None else "") or ""
        based = s.find(W + "basedOn")
        ol = s.find(f"{W}pPr/{W}outlineLvl")
        raw[s.get(W + "styleId")] = (name, based.get(W + "val") if based is not None else None,
                                     int(ol.get(W + "val")) if ol is not None and (ol.get(W + "val") or "").isdigit() else None)
    for sid in raw:
        name, level, cur, seen = raw[sid][0], None, sid, set()
        while cur in raw and cur not in seen and level is None:
            seen.add(cur)
            n, based, ol = raw[cur]
            m = re.match(r"heading\s*(\d)$", n.strip(), re.I)
            if m:
                level = int(m.group(1))
            elif ol is not None and ol < 9:
                level = ol + 1
            cur = based
        out[sid] = (name, level)
    return out


def _zotero(p):
    """Citations that Zotero's Word plugin stored inside the paragraph's field codes. These are exact: the plugin
    wrote them. Returns a list of {title, authors, year, doi}."""
    code = "".join(t.text or "" for t in p.iter(W + "instrText"))
    out = []
    for m in re.finditer(r"ZOTERO_ITEM CSL_CITATION\s*(\{.*?\})\s*(?=ADDIN|$)", code, re.S):
        try:
            data = json.loads(m.group(1))
        except ValueError:
            try:
                data = json.JSONDecoder().raw_decode(m.group(1))[0]
            except ValueError:
                continue
        for it in data.get("citationItems") or []:
            d = it.get("itemData") or {}
            year = ""
            try:
                year = str(d["issued"]["date-parts"][0][0])
            except Exception:
                pass
            out.append({"title": d.get("title") or "", "year": year, "doi": d.get("DOI") or "",
                        "authors": "; ".join(a.get("family") or a.get("literal") or "" for a in d.get("author") or []),
                        "uri": (it.get("uris") or [""])[0]})
    return out


def parse_docx(path):
    """Returns {"blocks": [...], "meta": {...}}. A block is one heading, paragraph, table, caption, reference,
    footnote or picture, in reading order, with the section it stands in and its paragraph number there."""
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
        styles, rels, meta = _styles(z), _rels(z, "word/document.xml"), _core(z)
        notes = []
        for part, label in (("word/footnotes.xml", "footnote"), ("word/endnotes.xml", "endnote")):
            try:
                nroot = ET.fromstring(z.read(part))
            except KeyError:
                continue
            for fn in nroot:
                if fn.get(W + "type") in ("separator", "continuationSeparator", "continuationNotice"):
                    continue
                text = "\n".join(t for t in (_wtext(p).strip() for p in fn.iter(W + "p")) if t)
                if text:
                    notes.append((label, fn.get(W + "id"), text))
        meta["thumbnail"] = next((n for n in z.namelist() if n.lower().startswith("docprops/thumbnail.")), "")
    body = root.find(W + "body")
    order = {id(p): i for i, p in enumerate(body.iter(W + "p"))}

    def top(el):
        for c in el:
            if c.tag == W + "sdt":
                sc = c.find(W + "sdtContent")
                if sc is not None:
                    yield from top(sc)
            elif c.tag in (W + "p", W + "tbl"):
                yield c
    raw = []                                       # first pass: what each element is
    for el in top(body):
        if el.tag == W + "tbl":
            rows = []
            for tr in el.iter(W + "tr"):
                rows.append(" | ".join(re.sub(r"\s+", " ", " ".join(_wtext(p) for p in tc.iter(W + "p"))).strip() for tc in tr.findall(W + "tc")))
            if any(r.strip(" |") for r in rows):
                raw.append({"kind": "table", "text": "\n".join(rows), "ref": "", "level": None, "meta": {}})
            continue
        st = el.find(f"{W}pPr/{W}pStyle")
        name, level = styles.get(st.get(W + "val") if st is not None else None, ("", None))
        ol = el.find(f"{W}pPr/{W}outlineLvl")
        if ol is not None and (ol.get(W + "val") or "").isdigit() and int(ol.get(W + "val")) < 9:
            level = int(ol.get(W + "val")) + 1
        text = _wtext(el).strip()
        ref = "p%d" % order[id(el)]
        for dr in el.iter(W + "drawing"):
            pr = next(dr.iter(WP + "docPr"), None)
            blip = next(dr.iter(A + "blip"), None)
            target = rels.get(blip.get(R + "embed")) if blip is not None else None
            raw.append({"kind": "image", "text": ((pr.get("descr") or pr.get("title") or pr.get("name")) if pr is not None else "") or "Picture",
                        "ref": ref, "level": None, "meta": {"media": target[1] if target and not target[2] else ""}})
        if not text:
            continue
        m = {}
        cites = _zotero(el)
        if cites:
            m["cites"] = cites
        fns = [r.get(W + "id") for r in el.iter(W + "footnoteReference")]
        if fns:
            m["footnotes"] = fns
        lname = name.strip().lower()
        if lname == "title":
            kind, level = "heading", 0
        elif level:
            kind = "heading"
        elif lname == "caption" or CAPTION_RE.match(text):
            kind, level = "caption", None
        elif lname.startswith("bibliography"):
            kind, level = "reference", None
        else:
            kind, level = "paragraph", None
        raw.append({"kind": kind, "text": text, "ref": ref, "level": level, "meta": m})
    levels = [b["level"] for b in raw if b["kind"] == "heading" and b["level"]]
    chapter_level = min(levels) if levels else 1
    blocks, stack, chapter, para, in_refs = [], [], 0, 0, False
    for b in raw:
        if b["kind"] == "heading":
            if b["level"] == chapter_level:
                chapter += 1
            if b["level"]:
                stack = [h for h in stack if h[0] < b["level"]] + [(b["level"], b["text"])]
                para, in_refs = 0, bool(REFS_RE.match(b["text"]))
            b["para"] = None
        elif b["kind"] in ("paragraph", "caption", "reference"):
            if in_refs and b["kind"] == "paragraph":
                b["kind"] = "reference"
            para += 1
            b["para"] = para
        else:
            b["para"] = para or None               # a table or picture is placed by the paragraph before it
        b["unit"], b["section"] = chapter, " > ".join(h[1] for h in stack)
        blocks.append(b)
    for label, nid, text in notes:
        blocks.append({"kind": "footnote", "text": text, "ref": "", "level": None, "meta": {"note": label, "id": nid},
                       "unit": 0, "para": int(nid) if (nid or "").lstrip("-").isdigit() else None,
                       "section": "Footnotes" if label == "footnote" else "Endnotes"})
    meta.update(chapters=chapter, chapter_level=chapter_level,
                words=sum(len(b["text"].split()) for b in blocks if b["kind"] in ("paragraph", "heading", "caption")))
    return {"blocks": blocks, "meta": meta}


# ------------------------------------------------------------------ PowerPoint: reading

def _atext(p):
    """Text of one DrawingML paragraph (<a:p>)."""
    out = []
    for c in p:
        if c.tag in (A + "r", A + "fld"):
            out.append("".join(t.text or "" for t in c.iter(A + "t")))
        elif c.tag == A + "br":
            out.append("\n")
    return "".join(out)


def _shapes(tree):
    """Every shape of a slide in drawing order, groups opened."""
    for c in tree:
        if c.tag == P + "grpSp":
            yield from _shapes(c)
        elif c.tag in (P + "sp", P + "pic", P + "graphicFrame", P + "cxnSp"):
            yield c


def _nv(shape):
    cnv = next(shape.iter(P + "cNvPr"), None)
    ph = next(shape.iter(P + "ph"), None)
    return (cnv.get("id") if cnv is not None else "", (cnv.get("name") if cnv is not None else "") or "",
            (cnv.get("descr") if cnv is not None else "") or "", ph)


def _box(shape, size):
    off, ext = next(shape.iter(A + "off"), None), next(shape.iter(A + "ext"), None)
    if off is None or ext is None or not size[0] or not size[1]:
        return None
    try:
        return [round(int(off.get("x")) / size[0], 4), round(int(off.get("y")) / size[1], 4),
                round(int(ext.get("cx")) / size[0], 4), round(int(ext.get("cy")) / size[1], 4)]
    except (TypeError, ValueError):
        return None


def _slide_order(z):
    pres = ET.fromstring(z.read("ppt/presentation.xml"))
    rels = _rels(z, "ppt/presentation.xml")
    lst = pres.find(P + "sldIdLst")
    parts = [rels[s.get(R + "id")][1] for s in (lst if lst is not None else []) if s.get(R + "id") in rels]
    sz = pres.find(P + "sldSz")
    size = (int(sz.get("cx")), int(sz.get("cy"))) if sz is not None else (12192000, 6858000)
    return parts, size


def parse_pptx(path, layout=False):
    """Returns {"blocks": [...], "meta": {...}}; one block per text paragraph, table, picture or notes paragraph,
    with its slide number. With layout=True it also returns "slides": the shapes with their position, for the
    schematic preview."""
    blocks, slides = [], []
    with zipfile.ZipFile(path) as z:
        parts, size = _slide_order(z)
        meta = _core(z)
        meta["thumbnail"] = next((n for n in z.namelist() if n.lower().startswith("docprops/thumbnail.")), "")
        cache = {}

        def inherited(part, ph):
            """Position of a placeholder that the slide leaves to its layout or master."""
            want = (ph.get("type") or "body", ph.get("idx") or "")
            cur = part
            for _ in range(2):
                nxt = next((t[1] for t in _rels(z, cur).values() if t[0] in ("slideLayout", "slideMaster")), None)
                if not nxt:
                    return None
                if nxt not in cache:
                    try:
                        cache[nxt] = ET.fromstring(z.read(nxt))
                    except KeyError:
                        return None
                tree = cache[nxt].find(f"{P}cSld/{P}spTree")
                best = None
                for s in _shapes(tree if tree is not None else []):
                    p2 = _nv(s)[3]
                    if p2 is None:
                        continue
                    have = (p2.get("type") or "body", p2.get("idx") or "")
                    same_type = have[0] == want[0] or {have[0], want[0]} <= set(TITLE_PH)
                    if (have == want or (same_type and best is None)) and _box(s, size):
                        best = _box(s, size)
                        if have == want:
                            break
                if best:
                    return best
                cur = nxt
            return None
        for n, part in enumerate(parts, 1):
            root = ET.fromstring(z.read(part))
            rels = _rels(z, part)
            tree = root.find(f"{P}cSld/{P}spTree")
            title, shapes, slide_blocks = "", [], []
            for s in _shapes(tree if tree is not None else []):
                sid, name, descr, ph = _nv(s)
                pht = ph.get("type") if ph is not None else None
                if pht in SKIP_PH:
                    continue
                box = _box(s, size) or (inherited(part, ph) if layout and ph is not None else None)
                if s.tag == P + "pic":
                    blip = next(s.iter(A + "blip"), None)
                    t = rels.get(blip.get(R + "embed")) if blip is not None else None
                    media = t[1] if t and not t[2] else ""
                    slide_blocks.append({"kind": "image", "text": descr or name or "Picture", "ref": f"{part}|{sid}|", "meta": {"media": media, "shape": name}})
                    shapes.append({"kind": "pic", "box": box, "media": media, "name": name})
                    continue
                tbl = next(s.iter(A + "tbl"), None) if s.tag == P + "graphicFrame" else None
                if tbl is not None:
                    rows = [" | ".join(re.sub(r"\s+", " ", " ".join(_atext(p) for p in tc.iter(A + "p"))).strip() for tc in tr.findall(A + "tc")) for tr in tbl.findall(A + "tr")]
                    slide_blocks.append({"kind": "table", "text": "\n".join(rows), "ref": f"{part}|{sid}|", "meta": {"shape": name}})
                    shapes.append({"kind": "table", "box": box, "rows": [r.split(" | ") for r in rows], "name": name})
                    continue
                body = s.find(P + "txBody")
                if body is None:
                    continue
                paras = [_atext(p) for p in body.findall(A + "p")]
                is_title = pht in TITLE_PH
                if is_title and not title:
                    title = " ".join(t.strip() for t in paras if t.strip())
                for pi, t in enumerate(paras):
                    if not t.strip():
                        continue
                    kind = "title" if is_title else "caption" if CAPTION_RE.match(t) else "body"
                    slide_blocks.append({"kind": kind, "text": t.strip(), "ref": f"{part}|{sid}|{pi}", "para": pi + 1,
                                         "meta": {"shape": name, "ph": pht or ("body" if ph is not None else "")}})
                if any(t.strip() for t in paras) or ph is not None:
                    shapes.append({"kind": "title" if is_title else "text", "box": box, "paras": paras, "name": name, "id": sid, "ph": pht or ""})
            notes_part = next((t[1] for t in rels.values() if t[0] == "notesSlide"), None)
            notes_text = []
            if notes_part:
                try:
                    nroot = ET.fromstring(z.read(notes_part))
                    ntree = nroot.find(f"{P}cSld/{P}spTree")
                    for s in _shapes(ntree if ntree is not None else []):
                        sid, name, _, ph = _nv(s)
                        if ph is None or ph.get("type") != "body" or s.find(P + "txBody") is None:
                            continue
                        for pi, p in enumerate(s.find(P + "txBody").findall(A + "p")):
                            t = _atext(p).strip()
                            if t:
                                notes_text.append(t)
                                slide_blocks.append({"kind": "notes", "text": t, "ref": f"{notes_part}|{sid}|{pi}", "para": pi + 1, "meta": {}})
                except KeyError:
                    pass
            refs_slide = bool(REFS_RE.match(title))
            for b in slide_blocks:
                if refs_slide and b["kind"] == "body":
                    b["kind"] = "reference"
                b.update(unit=n, section=title, level=None)
                b.setdefault("para", None)
                blocks.append(b)
            slides.append({"n": n, "title": title, "part": part, "hidden": root.get("show") == "0", "shapes": shapes,
                           "notes": notes_text, "has_notes_part": bool(notes_part)})
    meta.update(slides=len(parts), aspect=round(size[0] / size[1], 4) if size[1] else 1.7778,
                words=sum(len(b["text"].split()) for b in blocks if b["kind"] in ("title", "body", "notes")))
    out = {"blocks": blocks, "meta": meta}
    if layout:
        out["slides"] = slides
    return out


def parse(path, kind, layout=False):
    return parse_pptx(path, layout) if kind == "pptx" else parse_docx(path)


def media(path, name):
    """Bytes of a picture stored inside the file. Only media folders and the thumbnail can be read."""
    if not re.match(r"^(word|ppt)/media/[^/]+$|^docProps/thumbnail\.[a-z]+$", name, re.I):
        raise KeyError(name)
    with zipfile.ZipFile(path) as z:
        return z.read(name)


# ------------------------------------------------------------------ editing: the archive

class Package:
    """The parts of a file in memory. Only parts that are set() change; everything else is written back as it was."""

    def __init__(self, path):
        self.path = path
        with zipfile.ZipFile(path) as z:
            self.infos = z.infolist()
            self.data = {i.filename: z.read(i.filename) for i in self.infos}
        self.changed, self.removed, self.added = set(), set(), []

    def text(self, name):
        if name not in self.data or name in self.removed:
            raise Unsupported(f"The file has no part “{name}”.")
        return self.data[name].decode("utf-8")

    def has(self, name):
        return name in self.data and name not in self.removed

    def set(self, name, text):
        if name not in self.data:
            self.added.append(name)
        self.data[name] = text.encode("utf-8") if isinstance(text, str) else text
        self.changed.add(name)
        self.removed.discard(name)

    def remove(self, name):
        if name in self.data:
            self.removed.add(name)

    def to_bytes(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for i in self.infos:
                if i.filename in self.removed:
                    continue
                ni = zipfile.ZipInfo(i.filename, i.date_time)
                ni.compress_type, ni.external_attr, ni.create_system = i.compress_type, i.external_attr, i.create_system
                z.writestr(ni, self.data[i.filename])
            for name in self.added:
                if name not in self.removed:
                    z.writestr(zipfile.ZipInfo(name, self.infos[0].date_time if self.infos else (2026, 1, 1, 0, 0, 0)), self.data[name], zipfile.ZIP_DEFLATED)
        return buf.getvalue()


def _spans(xml, tag):
    """(start, end) of every <tag> element in document order, found by reading the tags only."""
    rx = re.compile(r"<(/?)%s(?=[\s>/])([^>]*)>" % re.escape(tag))
    stack, spans = [], []
    for m in rx.finditer(xml):
        if m.group(1):
            if stack:
                i = stack.pop()
                spans[i] = (spans[i][0], m.end())
        elif m.group(2).endswith("/"):
            spans.append((m.start(), m.end()))
        else:
            stack.append(len(spans))
            spans.append((m.start(), None))
    if any(e is None for _, e in spans):
        raise Unsupported("The file's structure could not be read safely.")
    return spans


_RISKY_W = [("<w:drawing", "a picture or text box"), ("<w:pict", "a picture"), ("<mc:AlternateContent", "a drawing"),
            ("<m:oMath", "an equation"), ("<w:ins ", "a tracked insertion"), ("<w:del ", "a tracked deletion"),
            ("<w:moveFrom", "a tracked move"), ("<w:moveTo", "a tracked move"), ("<w:object", "an embedded object")]


def _atoms(praw, ns):
    """The pieces of a paragraph that carry text, in order: (start, end, text, editable)."""
    if ns == "w":
        masked = re.sub(r"<w:pPr>.*?</w:pPr>", lambda m: " " * len(m.group(0)), praw, count=1, flags=re.S)
        rx = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>|(<w:t(?:\s[^>]*)?/>)|(<w:tab(?:\s[^>]*)?/>)|(<w:(?:br|cr)(?:\s[^>]*)?/>)|(<w:noBreakHyphen/>)")
        fixed = {3: "\t", 4: "\n", 5: "-"}
        # text shown by a field (a Zotero citation, a cross-reference, a page number) belongs to that field: not editable here
        locked = [(m.start(), m.end()) for m in re.finditer(r'<w:fldChar\b[^>]*"separate"[^>]*/?>.*?<w:fldChar\b[^>]*"end"', masked, re.S)]
        locked += [(m.start(), m.end()) for m in re.finditer(r"<w:fldSimple\b.*?</w:fldSimple>", masked, re.S)]
    else:
        masked, locked = praw, [(m.start(), m.end()) for m in re.finditer(r"<a:fld\b.*?</a:fld>", praw, re.S)]
        rx = re.compile(r"<a:t>([^<]*)</a:t>|(<a:t/>)|(<a:tab/>)|(<a:br(?:\s[^>]*)?/>|<a:br(?:\s[^>]*)?>.*?</a:br>)", re.S)
        fixed = {3: "\t", 4: "\n"}
    out = []
    for m in rx.finditer(masked):
        free = not any(a <= m.start() < b for a, b in locked)
        if m.group(1) is not None:
            out.append((m.start(), m.end(), html.unescape(m.group(1)), free))
        elif m.group(2):
            out.append((m.start(), m.end(), "", free))
        else:
            g = next(i for i in fixed if m.group(i))
            out.append((m.start(), m.end(), fixed[g], False))
    return out


def replace_text(praw, ns, old, new):
    """Changes the wording of one paragraph and touches nothing else. Only the stretch that differs between the
    old and the new wording is rewritten, inside the text runs it stands in, so that formatting, footnote marks
    and links outside that stretch stay exactly as they are. Returns the new paragraph XML."""
    if "\n" in new or "\t" in new:
        raise Unsupported("A replacement must stay one paragraph without line breaks or tabs.")
    if ns == "w":
        for mark, what in _RISKY_W:
            if mark in praw:
                raise Unsupported(f"This paragraph contains {what}. Changing it here could damage it; edit it in Word.")
    atoms = _atoms(praw, ns)
    cur = "".join(a[2] for a in atoms)
    if cur.strip() != old.strip():
        raise Unsupported("The paragraph in the file no longer has the wording that was shown. Refresh and try again.")
    lead, trail = len(cur) - len(cur.lstrip()), len(cur) - len(cur.rstrip())
    target = cur[:lead] + new.strip() + (cur[len(cur) - trail:] if trail else "")
    if target == cur:
        return praw
    a = 0
    while a < min(len(cur), len(target)) and cur[a] == target[a]:
        a += 1
    b = 0
    while b < min(len(cur), len(target)) - a and cur[len(cur) - 1 - b] == target[len(target) - 1 - b]:
        b += 1
    end, mid = len(cur) - b, target[a:len(target) - b]
    tag = "w:t" if ns == "w" else "a:t"
    attr = ' xml:space="preserve"' if ns == "w" else ""
    if not any(x[3] for x in atoms):
        if ns == "w":
            raise Unsupported("This paragraph has no plain text run to change.")
        run = f'<a:r><a:rPr lang="en-US" dirty="0"/><a:t>{escape(new.strip())}</a:t></a:r>'
        at = praw.find("<a:endParaRPr")
        if at < 0:
            at = praw.rfind("</a:p>")
        if at < 0:                                 # <a:p/>
            return "<a:p>" + run + "</a:p>"
        return praw[:at] + run + praw[at:]
    pos, touched, first = 0, [], None
    for i, (s, e, text, editable) in enumerate(atoms):
        st, en = pos, pos + len(text)
        pos = en
        inside = (st < end and en > a) if end > a else False
        if inside:
            if not editable:
                raise Unsupported("The change touches a field (for example a citation or a cross-reference), a tab or a line break. Edit that part in the original application.")
            touched.append((i, st, en))
    if not touched:                                # pure insertion: put it into the text run that ends or starts there
        pos = 0
        cand = None
        for i, (s, e, text, editable) in enumerate(atoms):
            st, en = pos, pos + len(text)
            pos = en
            if editable and st <= a <= en:
                cand = (i, st, en)
                if en == a and text:
                    break
        if cand is None:
            raise Unsupported("The place of the change is not inside a plain text run.")
        touched = [cand]
    out = praw
    for k, (i, st, en) in reversed(list(enumerate(touched))):
        s, e, text, _ = atoms[i]
        keep_before = text[:max(0, a - st)] if k == 0 else ""
        keep_after = text[max(0, end - st):] if en > end or (end == a and k == 0) else ""
        if end == a and k == 0:
            keep_before, keep_after = text[:a - st], text[a - st:]
        new_text = keep_before + (mid if k == 0 else "") + keep_after
        out = out[:s] + f"<{tag}{attr}>{escape(new_text)}</{tag}>" + out[e:]
    return out


def _first(rx, text, default=""):
    m = re.search(rx, text, re.S)
    return m.group(0) if m else default


# ------------------------------------------------------------------ editing: Word operations

def docx_replace(pkg, ref, old, new):
    xml = pkg.text("word/document.xml")
    spans = _spans(xml, "w:p")
    n = int(ref[1:])
    if n >= len(spans):
        raise Unsupported("That paragraph is no longer in the file. Refresh and try again.")
    s, e = spans[n]
    pkg.set("word/document.xml", xml[:s] + replace_text(xml[s:e], "w", old, new) + xml[e:])


def docx_insert_after(pkg, ref, text, like=None):
    """A new paragraph after paragraph `ref`, formatted like paragraph `like` (default: like `ref`)."""
    xml = pkg.text("word/document.xml")
    spans = _spans(xml, "w:p")
    n, m = int(ref[1:]), int((like or ref)[1:])
    if max(n, m) >= len(spans):
        raise Unsupported("That paragraph is no longer in the file. Refresh and try again.")
    src = xml[spans[m][0]:spans[m][1]]
    ppr = re.sub(r"<w:sectPr.*?</w:sectPr>|<w:sectPr[^>]*/>", "", _first(r"<w:pPr>.*?</w:pPr>", src), flags=re.S)
    rpr = _first(r"<w:rPr>.*?</w:rPr>", re.sub(r"<w:pPr>.*?</w:pPr>", "", src, count=1, flags=re.S))
    parts = []
    for line in [t.strip() for t in text.split("\n") if t.strip()]:
        parts.append(f'<w:p>{ppr}<w:r>{rpr}<w:t xml:space="preserve">{escape(line)}</w:t></w:r></w:p>')
    if not parts:
        raise Unsupported("There is no text to insert.")
    at = spans[n][1]
    pkg.set("word/document.xml", xml[:at] + "".join(parts) + xml[at:])


# ------------------------------------------------------------------ editing: PowerPoint operations

def _shape_span(xml, shape_id):
    for s, e in _spans(xml, "p:sp"):
        if re.search(r'<p:cNvPr\b[^>]*\bid="%s"' % re.escape(shape_id), xml[s:e]):
            return s, e
    raise Unsupported("That text box is no longer on the slide. Refresh and try again.")


def pptx_replace(pkg, ref, old, new):
    part, sid, pi = ref.split("|")
    xml = pkg.text(part)
    s, e = _shape_span(xml, sid)
    ps = _spans(xml[s:e], "a:p")
    if int(pi) >= len(ps):
        raise Unsupported("That paragraph is no longer on the slide. Refresh and try again.")
    ps_, pe = s + ps[int(pi)][0], s + ps[int(pi)][1]
    pkg.set(part, xml[:ps_] + replace_text(xml[ps_:pe], "a", old, new) + xml[pe:])


def pptx_set_paragraphs(pkg, part, shape_id, texts):
    """Sets the paragraphs of one text box: existing paragraphs get the new wording one by one, surplus ones are
    removed, missing ones are made as copies of the last paragraph. Formatting comes from what is already there."""
    texts = [t.strip() for t in texts if t.strip()] or [""]
    xml = pkg.text(part)
    s, e = _shape_span(xml, shape_id)
    shape = xml[s:e]
    ps = _spans(shape, "a:p")
    if not ps:
        raise Unsupported("That text box has no paragraph to fill.")
    raws = [shape[a:b] for a, b in ps]
    new = []
    for i, t in enumerate(texts):
        src = raws[i] if i < len(raws) else raws[-1]
        cur = "".join(x[2] for x in _atoms(src, "a"))
        if "\n" in cur or "\t" in cur:
            src = re.sub(r"<a:br(?:\s[^>]*)?/>|<a:tab/>", "", src)
            cur = "".join(x[2] for x in _atoms(src, "a"))
        new.append(replace_text(src, "a", cur, t) if t != cur.strip() else src)
    shape = shape[:ps[0][0]] + "".join(new) + shape[ps[-1][1]:]
    pkg.set(part, xml[:s] + shape + xml[e:])


def _pres(pkg):
    xml = pkg.text("ppt/presentation.xml")
    lst = re.search(r"<p:sldIdLst>(.*?)</p:sldIdLst>", xml, re.S)
    if not lst:
        raise Unsupported("The presentation has no slide list.")
    ids = re.findall(r'<p:sldId\b[^>]*/>', lst.group(1))
    rels = pkg.text("ppt/_rels/presentation.xml.rels")
    entries = []
    for tag in ids:
        rid = re.search(r'r:id="([^"]+)"', tag).group(1)
        rel = re.search(r'<Relationship\b[^>]*\bId="%s"[^>]*/>' % re.escape(rid), rels)
        target = re.search(r'Target="([^"]+)"', rel.group(0)).group(1)
        part = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("ppt", target))
        entries.append({"tag": tag, "id": re.search(r'\bid="(\d+)"', tag).group(1), "rid": rid, "part": part, "rel": rel.group(0)})
    return xml, lst, entries, rels


def _set_order(pkg, xml, lst, tags):
    pkg.set("ppt/presentation.xml", xml[:lst.start(1)] + "".join(tags) + xml[lst.end(1):])


def pptx_move(pkg, n, to):
    xml, lst, entries, _ = _pres(pkg)
    if not (1 <= n <= len(entries) and 1 <= to <= len(entries)):
        raise Unsupported("There is no slide with that number.")
    tags = [x["tag"] for x in entries]
    tags.insert(to - 1, tags.pop(n - 1))
    _set_order(pkg, xml, lst, tags)


def _rels_name(part):
    d, f = posixpath.split(part)
    return f"{d}/_rels/{f}.rels"


def pptx_delete(pkg, n):
    xml, lst, entries, rels = _pres(pkg)
    if not 1 <= n <= len(entries):
        raise Unsupported("There is no slide with that number.")
    if len(entries) == 1:
        raise Unsupported("The last slide of a presentation cannot be deleted here.")
    x = entries[n - 1]
    name = posixpath.basename(x["part"])
    for other in entries:
        rn = _rels_name(other["part"])
        if other is not x and pkg.has(rn) and re.search(r'Target="[^"]*\b%s"' % re.escape(name), pkg.text(rn)):
            raise Unsupported(f"Another slide links to slide {n}. Remove that link in PowerPoint first.")
    _set_order(pkg, xml, lst, [e["tag"] for e in entries if e is not x])
    xml = pkg.text("ppt/presentation.xml")
    xml = re.sub(r'<p14:sldId\b[^>]*\bid="%s"[^>]*/>' % x["id"], "", xml)   # the slide's entry in a section list
    if re.search(r'r:id="%s"' % re.escape(x["rid"]), xml):
        raise Unsupported(f"Slide {n} is used by a custom show. Delete it in PowerPoint.")
    pkg.set("ppt/presentation.xml", xml)
    pkg.set("ppt/_rels/presentation.xml.rels", rels.replace(x["rel"], ""))
    drop = [x["part"]]
    rn = _rels_name(x["part"])
    if pkg.has(rn):
        m = re.search(r'<Relationship\b[^>]*notesSlide"[^>]*/>', pkg.text(rn))
        if m:
            t = re.search(r'Target="([^"]+)"', m.group(0)).group(1)
            npart = posixpath.normpath(posixpath.join(posixpath.dirname(x["part"]), t))
            drop += [npart, _rels_name(npart)]
        drop.append(rn)
    ct = pkg.text("[Content_Types].xml")
    for d in drop:
        pkg.remove(d)
        ct = re.sub(r'<Override\b[^>]*PartName="/%s"[^>]*/>' % re.escape(d), "", ct)
    pkg.set("[Content_Types].xml", ct)


_NO_COPY = ("chart", "oleObject", "diagramData", "diagramLayout", "diagramColors", "diagramQuickStyle", "package", "comments")


def pptx_duplicate(pkg, n, after=None):
    """A copy of slide n, placed after slide `after` (default: right after n). Pictures and the layout are shared
    with the original, which is how PowerPoint itself stores a duplicated slide. Speaker notes are not copied."""
    xml, lst, entries, rels = _pres(pkg)
    if not 1 <= n <= len(entries):
        raise Unsupported("There is no slide with that number.")
    after = n if after is None else after
    if not 0 <= after <= len(entries):
        raise Unsupported("There is no slide with that number.")
    x = entries[n - 1]
    rn = _rels_name(x["part"])
    srels = pkg.text(rn) if pkg.has(rn) else ""
    for typ in _NO_COPY:
        if re.search(r'Type="[^"]*/%s"' % typ, srels):
            raise Unsupported(f"Slide {n} contains a chart, diagram, comment or embedded object. Duplicate it in PowerPoint.")
    nums = [int(m) for m in re.findall(r"ppt/slides/slide(\d+)\.xml$", "\n".join(pkg.data), re.M)]
    new_part = "ppt/slides/slide%d.xml" % (max(nums or [0]) + 1)
    new_id = str(max(int(e["id"]) for e in entries) + 1)
    rid_nums = [int(m) for m in re.findall(r'Id="rId(\d+)"', rels)]
    new_rid = "rId%d" % (max(rid_nums or [0]) + 1)
    pkg.set(new_part, pkg.data[x["part"]])
    if srels:
        pkg.set(_rels_name(new_part), re.sub(r'<Relationship\b[^>]*notesSlide"[^>]*/>', "", srels))
    ct = pkg.text("[Content_Types].xml")
    ov = re.search(r'<Override\b[^>]*PartName="/%s"[^>]*/>' % re.escape(x["part"]), ct)
    ctype = re.search(r'ContentType="([^"]+)"', ov.group(0)).group(1) if ov else "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
    pkg.set("[Content_Types].xml", ct.replace("</Types>", f'<Override PartName="/{new_part}" ContentType="{ctype}"/></Types>'))
    rel = f'<Relationship Id="{new_rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/{posixpath.basename(new_part)}"/>'
    pkg.set("ppt/_rels/presentation.xml.rels", rels.replace("</Relationships>", rel + "</Relationships>"))
    tags = [e["tag"] for e in entries]
    tags.insert(after, f'<p:sldId id="{new_id}" r:id="{new_rid}"/>')
    _set_order(pkg, xml, lst, tags)
    xml = pkg.text("ppt/presentation.xml")
    sec = re.search(r'<p14:sldId\b[^>]*\bid="%s"[^>]*/>' % x["id"], xml)
    if sec:
        pkg.set("ppt/presentation.xml", xml[:sec.end()] + f'<p14:sldId id="{new_id}"/>' + xml[sec.end():])
    return new_part, after + 1


def pptx_fill(pkg, part, title=None, body=None):
    """Sets the title and the first body text box of a slide (used for a new slide made from an existing one)."""
    root = ET.fromstring(pkg.data[part])
    tree = root.find(f"{P}cSld/{P}spTree")
    t_id = b_id = None
    for s in _shapes(tree if tree is not None else []):
        sid, _, _, ph = _nv(s)
        if s.tag != P + "sp" or s.find(P + "txBody") is None:
            continue
        pht = ph.get("type") if ph is not None else None
        if pht in TITLE_PH and t_id is None:
            t_id = sid
        elif pht not in SKIP_PH and pht not in TITLE_PH and b_id is None and (ph is not None or True):
            b_id = sid
    if title is not None:
        if t_id is None:
            raise Unsupported("The slide used as a model has no title placeholder.")
        pptx_set_paragraphs(pkg, part, t_id, [title])
    if body is not None:
        if b_id is None:
            raise Unsupported("The slide used as a model has no text box for the content.")
        pptx_set_paragraphs(pkg, part, b_id, body)


# ------------------------------------------------------------------ editing: pictures and tables

REL_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MIME = {"png": "image/png", "jpeg": "image/jpeg", "gif": "image/gif"}


def image_size(data):
    """(type, width, height) in pixels of a PNG, JPEG or GIF, read from the picture's own header."""
    kind, w, h = _image_size(data)
    if not (0 < w <= 30000 and 0 < h <= 30000):
        raise Unsupported("The picture file seems to be damaged (its size could not be read).")
    return kind, w, h


def _image_size(data):
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", data[16:24]) if data[12:16] == b"IHDR" else (0, 0)
        return "png", w, h
    if data[:6] in (b"GIF87a", b"GIF89a"):
        w, h = struct.unpack("<HH", data[6:10])
        return "gif", w, h
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            m = data[i + 1]
            if m in (0xD8, 0x01, 0xFF) or 0xD0 <= m <= 0xD7:
                i += 2 if m != 0xFF else 1
                continue
            if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return "jpeg", w, h
            i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    raise Unsupported("Only PNG, JPEG and GIF pictures can be inserted. Convert this picture first (Preview can export PNG).")


def _add_media(pkg, base, data, ext):
    n = 1
    while f"{base}/media/dr-picture{n}.{ext}" in pkg.data:
        n += 1
    name = f"{base}/media/dr-picture{n}.{ext}"
    pkg.set(name, data)
    ct = pkg.text("[Content_Types].xml")
    if not re.search(r'<Default\b[^>]*Extension="%s"' % ext, ct, re.I):
        m = re.search(r"<Types\b[^>]*>", ct)
        pkg.set("[Content_Types].xml", ct[:m.end()] + f'<Default Extension="{ext}" ContentType="{MIME[ext]}"/>' + ct[m.end():])
    return name


def _add_rel(pkg, part, target):
    rn = _rels_name(part) if "/" in part else f"_rels/{part}.rels"
    rels = pkg.text(rn) if pkg.has(rn) else ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                                              '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"></Relationships>')
    rid = "rId%d" % (max([int(x) for x in re.findall(r'Id="rId(\d+)"', rels)] or [0]) + 1)
    rel = f'<Relationship Id="{rid}" Type="{REL_IMAGE}" Target="{posixpath.relpath(target, posixpath.dirname(part))}"/>'
    if "</Relationships>" not in rels:
        raise Unsupported("The file's relationship list could not be extended safely.")
    pkg.set(rn, rels.replace("</Relationships>", rel + "</Relationships>"))
    return rid


def _attr(xml, tag, name, default):
    m = re.search(r"<%s\b[^>]*\b%s=\"(\d+)\"" % (re.escape(tag), re.escape(name)), xml)
    return int(m.group(1)) if m else default


def _text_width(xml):
    """Width of the text column of the last section, in twentieths of a point."""
    sect = xml[xml.rfind("<w:sectPr"):] if "<w:sectPr" in xml else ""
    w = _attr(sect, "w:pgSz", "w:w", 11906) - _attr(sect, "w:pgMar", "w:left", 1440) - _attr(sect, "w:pgMar", "w:right", 1440)
    return w if w > 2000 else 9026


def _caption_p(pkg, text):
    if not text:
        return ""
    style = ""
    if pkg.has("word/styles.xml"):
        m = re.search(r'<w:style\b[^>]*w:styleId="([^"]+)"[^>]*>\s*<w:name w:val="caption"/>', pkg.text("word/styles.xml"), re.I)
        style = f'<w:pPr><w:pStyle w:val="{m.group(1)}"/></w:pPr>' if m else ""
    return f'<w:p>{style}<w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'


def _docx_after(pkg, ref, new_xml):
    xml = pkg.text("word/document.xml")
    spans = _spans(xml, "w:p")
    n = int(ref[1:])
    if n >= len(spans):
        raise Unsupported("That paragraph is no longer in the file. Refresh and try again.")
    at = spans[n][1]
    pkg.set("word/document.xml", xml[:at] + new_xml + xml[at:])


def docx_insert_picture(pkg, ref, data, descr, caption=""):
    """A picture in its own paragraph after paragraph `ref`, as wide as the picture is, at most the text width."""
    ext, w, h = image_size(data)
    xml = pkg.text("word/document.xml")
    max_w = _text_width(xml) * 635
    cx = min(max_w, w * 9525)
    cy = int(cx * h / max(1, w))
    if cy > 6400000:
        cx, cy = int(cx * 6400000 / cy), 6400000
    rid = _add_rel(pkg, "word/document.xml", _add_media(pkg, "word", data, ext))
    did = max([int(x) for x in re.findall(r'<wp:docPr\b[^>]*\bid="(\d+)"', xml)] or [0]) + 1
    d = escape(descr, {'"': "&quot;"})
    p = ('<w:p><w:r><w:drawing><wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" distT="0" distB="0" distL="0" distR="0">'
         f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{did}" name="Picture {did}" descr="{d}"/>'
         f'<wp:cNvGraphicFramePr><a:graphicFrameLocks xmlns:a="{NS_A}" noChangeAspect="1"/></wp:cNvGraphicFramePr>'
         f'<a:graphic xmlns:a="{NS_A}"><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
         '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:nvPicPr>'
         f'<pic:cNvPr id="{did}" name="Picture {did}"/><pic:cNvPicPr/></pic:nvPicPr>'
         f'<pic:blipFill><a:blip xmlns:r="{NS_R}" r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
         f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
         '</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>')
    _docx_after(pkg, ref, p + _caption_p(pkg, caption))
    return ext, w, h


def clean_rows(rows):
    rows = [[re.sub(r"\s+", " ", str(c)).strip() for c in r] for r in rows or [] if isinstance(r, (list, tuple))]
    rows = [r for r in rows if any(r)]
    if not rows:
        raise Unsupported("The table has no content.")
    n = max(len(r) for r in rows)
    if n > 12 or len(rows) > 60:
        raise Unsupported("A table inserted from here can have at most 12 columns and 60 rows.")
    return [r + [""] * (n - len(r)) for r in rows]


def docx_insert_table(pkg, ref, rows, header=True, caption=""):
    """A plain table with thin borders after paragraph `ref`, as wide as the text."""
    from . import docx as writer
    rows = clean_rows(rows)
    d = writer.Document()
    d.width = _text_width(pkg.text("word/document.xml"))
    d.table(rows[0] if header else None, rows[1:] if header else rows, size=20)
    _docx_after(pkg, ref, d.body[0] + (_caption_p(pkg, caption) or d.body[1]))
    return rows


def _slide(pkg, n):
    _, _, entries, _ = _pres(pkg)
    if not 1 <= n <= len(entries):
        raise Unsupported("There is no slide with that number.")
    pres = pkg.text("ppt/presentation.xml")
    return entries[n - 1]["part"], (_attr(pres, "p:sldSz", "cx", 12192000), _attr(pres, "p:sldSz", "cy", 6858000))


def _slide_add(pkg, part, shapes):
    xml = pkg.text(part)
    at = xml.rfind("</p:spTree>")
    if at < 0:
        raise Unsupported("The slide's content could not be extended safely.")
    pkg.set(part, xml[:at] + shapes + xml[at:])


def _next_id(pkg, part):
    return max([int(x) for x in re.findall(r'<p:cNvPr\b[^>]*\bid="(\d+)"', pkg.text(part))] or [1]) + 1


PLACES = {"right": (0.55, 0.24, 0.40, 0.58), "left": (0.05, 0.24, 0.40, 0.58), "centre": (0.10, 0.22, 0.80, 0.62)}
P_NS = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="%s" xmlns:r="%s"' % (NS_A, NS_R)


def pptx_insert_picture(pkg, n, data, descr, place="right", caption=""):
    """A picture on slide n, fitted into the chosen area without distortion, with an optional small caption under it."""
    ext, w, h = image_size(data)
    part, (sw, sh) = _slide(pkg, n)
    bx, by, bw, bh = PLACES.get(place, PLACES["right"])
    cap_h = int(sh * 0.07) if caption else 0
    aw, ah = bw * sw, bh * sh - cap_h
    scale = min(aw / max(1, w), ah / max(1, h))
    cx, cy = int(w * scale), int(h * scale)
    x, y = int(bx * sw + (aw - cx) / 2), int(by * sh + (ah - cy) / 2)
    rid = _add_rel(pkg, part, _add_media(pkg, "ppt", data, ext))
    sid = _next_id(pkg, part)
    d = escape(descr, {'"': "&quot;"})
    out = (f'<p:pic {P_NS}><p:nvPicPr><p:cNvPr id="{sid}" name="Picture {sid}" descr="{d}"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
           f'<p:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
           f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>')
    if caption:
        out += (f'<p:sp {P_NS}><p:nvSpPr><p:cNvPr id="{sid + 1}" name="Caption {sid + 1}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
                f'<p:spPr><a:xfrm><a:off x="{int(bx * sw)}" y="{y + cy}"/><a:ext cx="{int(bw * sw)}" cy="{cap_h}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
                f'<p:txBody><a:bodyPr wrap="square" rtlCol="0"><a:normAutofit/></a:bodyPr><a:lstStyle/><a:p><a:r><a:rPr lang="en-US" sz="1000" dirty="0"/><a:t>{escape(caption)}</a:t></a:r></a:p></p:txBody></p:sp>')
    _slide_add(pkg, part, out)
    return ext, w, h


def pptx_insert_table(pkg, n, rows, header=True):
    """A plain table with thin borders in the lower part of slide n. The formatting is written into the table
    itself (no named table style), so that it looks the same in PowerPoint, Keynote and Quick Look."""
    rows = clean_rows(rows)
    part, (sw, sh) = _slide(pkg, n)
    cols = len(rows[0])
    small = len(rows) > 6
    row_h, size = (280000, 1200) if small else (370840, 1600)
    x, width = int(sw * 0.07), int(sw * 0.86)
    y = max(int(sh * 0.20), min(int(sh * 0.52), int(sh * 0.95) - row_h * len(rows)))
    sid = _next_id(pkg, part)
    lines = "".join(f'<a:{t} w="9525"><a:solidFill><a:srgbClr val="808080"/></a:solidFill></a:{t}>' for t in ("lnL", "lnR", "lnT", "lnB"))

    def cell(t, head):
        fill = '<a:solidFill><a:srgbClr val="E7E6E6"/></a:solidFill>' if head else "<a:noFill/>"
        return (f'<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="en-US" sz="{size}"{" b=\"1\"" if head else ""} dirty="0">'
                f'<a:solidFill><a:srgbClr val="000000"/></a:solidFill></a:rPr><a:t>{escape(t)}</a:t></a:r></a:p></a:txBody><a:tcPr>{lines}{fill}</a:tcPr></a:tc>')
    body = "".join(f'<a:tr h="{row_h}">' + "".join(cell(c, header and i == 0) for c in r) + "</a:tr>" for i, r in enumerate(rows))
    out = (f'<p:graphicFrame {P_NS}><p:nvGraphicFramePr><p:cNvPr id="{sid}" name="Table {sid}"/><p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>'
           f'<p:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{width}" cy="{row_h * len(rows)}"/></p:xfrm>'
           '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table"><a:tbl>'
           f'<a:tblPr{" firstRow=\"1\"" if header else ""}/>'
           "<a:tblGrid>" + f'<a:gridCol w="{width // cols}"/>' * cols + "</a:tblGrid>" + body + "</a:tbl></a:graphicData></a:graphic></p:graphicFrame>")
    _slide_add(pkg, part, out)
    return rows


def check(data, kind):
    """Reads a finished file once more before it is saved: every changed XML part must parse and the whole file
    must be readable by the same reader that indexes it. Raises when not."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        bad = z.testzip()
        if bad:
            raise Unsupported("The new file failed its own check (%s). Nothing was saved." % bad)
        for name in z.namelist():
            if name.endswith((".xml", ".rels")):
                ET.fromstring(z.read(name))
    return parse(io.BytesIO(data), kind)
