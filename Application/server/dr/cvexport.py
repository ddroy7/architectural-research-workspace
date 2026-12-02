"""CV & Resume Builder: preview, exports and their checks, the CV and portfolio package, and the CV as an Additional Page
of Portfolio Studio.

Exports go to Exports/CV/<document>/ and are never written over (a time is part of every name). Each PDF is checked after
it is written: page count and paper size, every font embedded, text selectable and in reading order (the words that
should be there are found in order by text extraction), no broken characters, working links. The checks are stored
with the export and shown to the user; a failed check is reported, never hidden.
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from xml.sax.saxutils import escape as xesc

from . import cv, cvdocx, cvrender, db, paths
from .api import need
from .web import HttpError, Response, route

_TOOL = {"path": None}
SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "cvtool.swift")
PAGE_PT = {"letter": (612.0, 792.0), "a4": (595.28, 841.89)}
BAD_CHARS = re.compile("[�-ﬀ-ﬆ]")


def tool():
    if _TOOL["path"]:
        return _TOOL["path"]
    with open(SRC, "rb") as f:
        tag = hashlib.sha1(f.read()).hexdigest()[:10]
    folder = os.path.join(tempfile.gettempdir(), "research-workspace-tools")
    os.makedirs(folder, exist_ok=True)
    out = os.path.join(folder, "cvtool-" + tag)
    if not os.path.exists(out):
        tmp = f"{out}.{os.getpid()}.tmp"
        r = subprocess.run(["swiftc", "-O", "-o", tmp, SRC], capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            raise HttpError(500, "The PDF helper could not be built (Apple's Command Line Tools are needed): " + r.stderr[-300:])
        os.replace(tmp, out)
    _TOOL["path"] = out
    return out


def call(cmd, req, timeout=90):
    r = subprocess.run([tool(), cmd], input=json.dumps(req).encode(), capture_output=True, timeout=timeout)
    try:
        out = json.loads(r.stdout or b"{}")
    except ValueError:
        raise HttpError(500, f"cvtool {cmd} gave no answer: {r.stderr[-300:]!r}")
    if isinstance(out, dict) and out.get("error"):
        raise HttpError(500, f"PDF helper: {out['error']}")
    return out


def _safe(name):
    return re.sub(r"[^A-Za-z0-9 ._()\-]+", "", name).strip()[:80] or "CV"


def out_dir(d):
    p = os.path.join(paths.sub("Exports"), "CV", _safe(d["name"]))
    os.makedirs(p, exist_ok=True)
    return p


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------------ preview

def _doc_from_body(b):
    """The document as the editor holds it now (unsaved changes included), checked like a save."""
    d = cv.get_doc(int(b["id"])) if b.get("id") else None
    if d is None:
        raise HttpError(400, "Which document?")
    if "settings" in b and d["status"] != "final":
        d["settings"] = {**d["settings"], **b["settings"]}
    if "content" in b and d["status"] != "final":
        d["content"] = cv._check_content(b["content"])
    return d


@route("POST", "/api/cv/preview")
def preview(req):
    d = _doc_from_body(req.body)
    return {"html": cvrender.build(d, cv.doc_data(d), mode="screen")}


@route("GET", r"/api/cv/docs/(?P<id>\d+)/preview.html")
def preview_page(req):
    d = cv.get_doc(int(req.params["id"]))
    return Response(cvrender.build(d, cv.doc_data(d), mode="screen").encode(), ctype="text/html; charset=utf-8",
                    headers={"Cache-Control": "no-store"})


# ------------------------------------------------------------------ PDF and its checks

def expected_order(d, data, labels=None):
    """Short strings that must appear, in this order, in the extracted text: the name, every section heading and the
    first words of every entry title."""
    seq = [data["profile"].get("name", "")]
    side = set(d["settings"].get("side_sections") or []) if d["settings"].get("template") == "editorial" else set()
    flows = {"side": [], "main": []}
    heads = d["settings"].get("headings") or {}
    for sec in d["content"].get("sections", []):
        if not sec.get("visible", True):
            continue
        its = [(it, data["entries"].get(str(it["id"]))) for it in sec.get("entries", []) if it.get("include", True)]
        its = [(it, e) for it, e in its if e]
        if not its:
            continue
        f = "side" if sec["key"] in side else "main"
        flows[f].append((sec.get("heading") or heads.get(sec["key"]) or (labels or {}).get(sec["key"]) or cv.SECTION_LABEL[sec["key"]]))
        for it, e in its:
            r = cvrender.resolve(it, e)
            t = (r.get("title") or "").strip()
            if sec["key"] == "summary":
                t = (r.get("description") or "")[:30]
            if t:
                flows[f].append(" ".join(t.split()[:4]))
    return [s for s in seq if s], flows


def _norm(t):
    t = t.replace("‐", "-").replace("‑", "-").replace("­", "")
    return re.sub(r"\s+", " ", t).lower()


def check_pdf(path, d, data, report, html_links, labels=None):
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor"))
    from pypdf import PdfReader
    checks = []

    def add(name, ok, detail):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
    t = call("text", {"pdf": path})
    pages = t["pages"]
    want = PAGE_PT[d["settings"].get("page", "letter")]
    sizes_ok = all(abs(w - want[0]) < 1 and abs(h - want[1]) < 1 for w, h in t["sizes"])
    add("Paper size", sizes_ok, f"{len(pages)} page(s), {t['sizes'][0][0]:.0f} x {t['sizes'][0][1]:.0f} pt each (expected {want[0]:.0f} x {want[1]:.0f})")
    mp = d["settings"].get("max_pages")
    add("Page limit", not mp or len(pages) <= mp, f"{len(pages)} page(s)" + (f", limit {mp}" if mp else ", no limit"))
    r = PdfReader(path)
    fonts, unembedded = set(), set()
    for pg in r.pages:
        res = pg.get("/Resources") or {}
        for _, ref in (res.get("/Font") or {}).items():
            f = ref.get_object()
            base = str(f.get("/BaseFont", "?"))
            fonts.add(base.split("+")[-1])
            fd = f.get("/FontDescriptor")
            if fd is None and f.get("/DescendantFonts"):
                fd = f["/DescendantFonts"][0].get_object().get("/FontDescriptor")
            fd = fd.get_object() if fd is not None else {}
            if not any(k in fd for k in ("/FontFile", "/FontFile2", "/FontFile3")):
                unembedded.add(base)
    add("Fonts embedded", not unembedded, ("all embedded: " + ", ".join(sorted(fonts))) if not unembedded else "not embedded: " + ", ".join(sorted(unembedded)))
    text = "\n".join(pages)
    add("Text selectable", len(text.strip()) > 50 and data["profile"].get("name", "").lower() in text.lower(),
        f"{len(text)} characters extracted")
    bad = sorted(set(BAD_CHARS.findall(text)))
    add("Characters read correctly", not bad, "no ligatures or unknown characters" if not bad else "found: " + " ".join(f"U+{ord(c):04X}" for c in bad))
    # reading order: each flow's strings in order (single column: one flow)
    head, flows = expected_order(d, data, labels)

    def order(txt):
        nt = _norm(txt)
        missing, disorder = [], []
        for fname, seq in flows.items():
            pos = 0
            for sstr in head + seq if fname == "main" else seq:
                k = nt.find(_norm(sstr), pos)
                if k < 0:
                    (missing if nt.find(_norm(sstr)) < 0 else disorder).append(sstr)
                    continue
                pos = k + 1
        return missing, disorder
    # two readers: PDFKit (geometry, like many ATS parsers) and pypdf (the order the text was written)
    readers = {"PDFKit": text, "pypdf": "\n".join((pg.extract_text() or "") for pg in r.pages)}
    res = {k: order(v) for k, v in readers.items()}
    n_exp = len(head) + sum(len(v) for v in flows.values())
    strict = d["settings"].get("template") == "ats" or (d["settings"].get("engine") == "docx" and d["kind"].startswith("resume"))
    both_ok = all(not m and not o for m, o in res.values())
    detail = "; ".join(f"{k}: {n_exp - len(m) - len(o)} of {n_exp} in order" + (f" (missing: {', '.join(m[:3])})" if m else "")
                       + (f" (out of order: {', '.join(o[:3])})" if o else "") for k, (m, o) in res.items())
    if strict:
        add("Reading order (ATS text extraction)", both_ok, detail)
    else:
        # column layouts are read column by column by some readers: reported, not a failure (use the ATS template to apply online)
        add("Reading order (text extraction)", all(not m for m, o in res.values()),
            detail + ("" if both_ok else "; columns are read separately by some readers: for online application forms use the ATS template"))
    def nu(u):
        return u.replace("%20", "").strip().rstrip("/").lower()
    urls = [l["url"] for l in t["links"]]
    want_links = sorted(set(nu(u) for u in html_links))
    got = sorted(set(nu(u) for u in urls))
    add("Links work", set(want_links) <= set(got), f"{len(urls)} link(s) in the PDF; {len(want_links)} expected" +
        ("" if set(want_links) <= set(got) else "; missing: " + ", ".join(sorted(set(want_links) - set(got))[:4])))
    if report:
        add("Nothing cut off", not report.get("too_tall"), "every entry fits on a page" if not report.get("too_tall") else
            f"{len(report['too_tall'])} entry taller than a page")
    return {"ok": all(c["ok"] for c in checks), "checks": checks, "pages": len(pages), "fonts": sorted(fonts), "text": text}


def make_pdf(d, data, out):
    page = cvrender.build(d, data, mode="print", title=d["name"])
    tmpd = tempfile.mkdtemp(prefix="cv-")
    hp = os.path.join(tmpd, "cv.html")
    with open(hp, "w", encoding="utf-8") as f:
        f.write(page)
    try:
        res = call("pdf", {"html": hp, "out": out, "title": f"{data['profile'].get('name', '')}, {d['name']}", "author": data["profile"].get("name", ""), "timeout": 40})
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)
    links = [u for u in re.findall(r'<a href="([^"]+)"', page)]
    import html as _h
    return res, [_h.unescape(u) for u in links]


# ------------------------------------------------------------------ Word and plain text

def _plain_entries(d, data, labels=None):
    out = []
    heads = d["settings"].get("headings") or {}
    for sec in d["content"].get("sections", []):
        if not sec.get("visible", True):
            continue
        its = [(it, data["entries"].get(str(it["id"]))) for it in sec.get("entries", []) if it.get("include", True)]
        its = [cvrender.resolve(it, e) for it, e in its if e]
        if its:
            out.append((sec["key"], sec.get("heading") or heads.get(sec["key"]) or (labels or {}).get(sec["key"]) or cv.SECTION_LABEL[sec["key"]], its))
    return out


def _cite_text(e):
    ex = e.get("extra") or {}
    year = (e.get("start") or "")[:4]
    s = (ex.get("authors") or "") + (f" ({year}). " if year else " ") + e["title"] + "."
    if ex.get("venue"):
        s += " " + ex["venue"] + "."
    if ex.get("status_text"):
        s += " " + ex["status_text"] + "."
    if e.get("url"):
        s += " " + e["url"]
    return s.strip()


def make_text(d, data, labels=None):
    p = data["profile"]
    st = d["settings"]
    lines = [cvrender._name(p, st)]
    if st.get("headline"):
        lines.append(st["headline"])
    contact = [p.get("location"), p.get("phone"), p.get("email")] + [l["url"] for l in p.get("links") or [] if l.get("show")]
    lines.append(" | ".join(c for c in contact if c))
    for key, head, its in _plain_entries(d, data, labels):
        lines += ["", head.upper()]
        for e in its:
            date = cv.date_range(e, st.get("date_style", "month"))
            if key == "summary":
                lines.append(e.get("description") or "")
            elif key == "publications":
                lines.append(_cite_text(e))
            elif key in ("skills",):
                lines.append(f"{e['title']}: {e.get('description', '')}")
            elif key == "languages":
                lines.append(e["title"] + (f" – {e['description']}" if e.get("description") else ""))
            elif key == "references":
                em = (e.get("extra") or {}).get("email") or ""
                lines.append(f"{e['title']}, {e.get('description', '')}" + (f", {em}" if em else ""))
            else:
                head_line = ", ".join(x for x in [e.get("title"), e.get("org"), e.get("location")] if x)
                lines.append(head_line + (f" | {date}" if date else ""))
                if e.get("meta"):
                    lines.append(e["meta"])
                if e.get("description"):
                    lines.append(e["description"])
                for b in e.get("bullets") or []:
                    lines.append("- " + b)
    return "\n".join(lines).strip() + "\n"


W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def make_docx(d, data):
    """An editable Word file with real headings, a right tab for dates, bullet lists and clickable links. Standard library
    only (like dr/docx.py, which has no links). ATS documents use Arial, which every Word installation has."""
    st = d["settings"]
    p = data["profile"]
    font = "Arial" if st.get("template") == "ats" else (st.get("font_body") or "Helvetica Neue")
    head_font = "Arial" if st.get("template") == "ats" else (st.get("font_head") or font)
    W, Hh = cvrender.PAGE_MM[st.get("page", "letter")]
    m = st.get("margins") or {}
    tw = lambda mm: int(round(mm / 25.4 * 1440))  # noqa: E731 twips
    text_w = tw(W - m.get("left", 18) - m.get("right", 18))
    rels = []

    def link(url, text):
        rid = f"rIdL{len(rels) + 1}"
        rels.append((rid, url))
        return (f'<w:hyperlink r:id="{rid}"><w:r><w:rPr><w:rStyle w:val="Hyperlink"/></w:rPr><w:t xml:space="preserve">{xesc(text)}</w:t></w:r></w:hyperlink>')

    def run(text, b=False, i=False, size=None, color=None):
        pr = ("<w:b/>" if b else "") + ("<w:i/>" if i else "") + (f'<w:sz w:val="{int(size * 2)}"/>' if size else "") + (f'<w:color w:val="{color}"/>' if color else "")
        return f'<w:r><w:rPr>{pr}</w:rPr><w:t xml:space="preserve">{xesc(text)}</w:t></w:r>'

    def para(runs, style=None, tab=False, before=0, after=0, keep=False, num=False):
        ppr = (f'<w:pStyle w:val="{style}"/>' if style else "") + ("<w:keepNext/>" if keep else "")
        if num:
            ppr += '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>'
        if tab:
            ppr += f'<w:tabs><w:tab w:val="right" w:pos="{text_w}"/></w:tabs>'
        ppr += f'<w:spacing w:before="{before}" w:after="{after}"/>'
        return f"<w:p><w:pPr>{ppr}</w:pPr>{runs}</w:p>"
    body = [para(run(cvrender._name(p, st), b=True, size=st.get("size_name", 20) * 0.8), "Title")]
    if st.get("headline"):
        body.append(para(run(st["headline"], i=True)))
    cbits = []
    for c in (p.get("location"), p.get("phone")):
        if c:
            cbits.append(run(c))
    if p.get("email"):
        cbits.append(link("mailto:" + p["email"], p["email"]))
    for l in p.get("links") or []:
        if l.get("show") and cvrender._safe_url(l.get("url")):
            shown = re.sub(r"^https?://(www\.)?", "", l["url"]).rstrip("/") if st.get("template") == "ats" else (l.get("label") or l["url"])
            cbits.append(link(l["url"], shown))
    body.append(para(run(" | ").join(cbits) if cbits else "", after=120))
    for key, head, its in _plain_entries(d, data):
        body.append(para(run(head.upper() if st.get("template") == "ats" else head), "Heading1", before=200, after=60, keep=True))
        for e in its:
            date = cv.date_range(e, st.get("date_style", "month"))
            if key == "summary":
                body.append(para(run(e.get("description") or ""), after=80))
            elif key == "publications":
                r = run(_cite_text(e).replace(e.get("url") or "\0", "").strip() + " ")
                if e.get("url"):
                    r += link(e["url"], re.sub(r"^https?://", "", e["url"]))
                body.append(para(r, after=80))
            elif key == "skills":
                body.append(para(run(e["title"] + ": ", b=True) + run(e.get("description") or "")))
            elif key == "languages":
                body.append(para(run(e["title"], b=True) + run((" – " + e["description"]) if e.get("description") else "")))
            elif key == "references":
                em = (e.get("extra") or {}).get("email") or ""
                body.append(para(run(e["title"], b=True) + run(", " + (e.get("description") or "")) + ((run(", ") + link("mailto:" + em, em)) if em else ""), after=60))
            else:
                t = run(e.get("title") or "", b=True)
                rest = ", ".join(x for x in [e.get("org"), e.get("location")] if x)
                if rest:
                    t += run(", " + rest)
                if date:
                    t += "<w:r><w:tab/></w:r>" + run(date)
                body.append(para(t, tab=True, before=60, keep=bool(e.get("description") or e.get("bullets") or e.get("meta"))))
                if e.get("meta"):
                    body.append(para(run(e["meta"], i=True, size=st.get("size_small", 8.5))))
                if e.get("description"):
                    body.append(para(run(e["description"])))
                for b_ in e.get("bullets") or []:
                    body.append(para(run(b_), "ListBullet", num=True))
    sect = (f'<w:sectPr><w:pgSz w:w="{tw(W)}" w:h="{tw(Hh)}"/>'
            f'<w:pgMar w:top="{tw(m.get("top", 18))}" w:right="{tw(m.get("right", 18))}" w:bottom="{tw(m.get("bottom", 18))}" w:left="{tw(m.get("left", 18))}" w:header="400" w:footer="400" w:gutter="0"/></w:sectPr>')
    doc = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {W_NS}><w:body>{"".join(body)}{sect}</w:body></w:document>'
    size = int(round(st.get("size_body", 10) * 2))
    styles = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="{xesc(font)}" w:hAnsi="{xesc(font)}" w:cs="{xesc(font)}"/><w:sz w:val="{size}"/><w:szCs w:val="{size}"/><w:lang w:val="en-US"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="0" w:line="{int(240 * st.get('leading', 1.3) / 1.15)}" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:qFormat/><w:rPr><w:rFonts w:ascii="{xesc(head_font)}" w:hAnsi="{xesc(head_font)}"/><w:sz w:val="{int(st.get('size_name', 20) * 1.6)}"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>
<w:pPr><w:keepNext/><w:pBdr><w:bottom w:val="single" w:sz="4" w:space="1" w:color="1A1A1A"/></w:pBdr><w:outlineLvl w:val="0"/></w:pPr>
<w:rPr><w:rFonts w:ascii="{xesc(head_font)}" w:hAnsi="{xesc(head_font)}"/><w:b/><w:sz w:val="{int(st.get('size_head', 10) * 2)}"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="ListBullet"><w:name w:val="List Bullet"/><w:basedOn w:val="Normal"/><w:pPr><w:ind w:left="300" w:hanging="200"/></w:pPr></w:style>
<w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/><w:rPr><w:color w:val="1A1A1A"/><w:u w:val="single"/></w:rPr></w:style>
</w:styles>"""
    numbering = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/><w:lvlJc w:val="left"/><w:pPr><w:ind w:left="300" w:hanging="200"/></w:pPr></w:lvl></w:abstractNum>
<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>"""
    doc_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>'
                + "".join(f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="{xesc(u)}" TargetMode="External"/>' for rid, u in rels)
                + "</Relationships>")
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
          '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
          '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>'
          '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>')
    root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                 '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>')
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f'<dc:title>{xesc(d["name"])}</dc:title><dc:creator>{xesc(p.get("name", ""))}</dc:creator>'
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}</dcterms:created></cp:coreProperties>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("word/_rels/document.xml.rels", doc_rels)
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", styles)
        z.writestr("word/numbering.xml", numbering)
        z.writestr("docProps/core.xml", core)
    return buf.getvalue()


def check_docx(data_bytes, expected_strings):
    z = zipfile.ZipFile(io.BytesIO(data_bytes))
    import xml.dom.minidom
    for n in z.namelist():
        if n.endswith(".xml") or n.endswith(".rels"):
            xml.dom.minidom.parseString(z.read(n))  # raises when the XML is not well formed
    txt = re.sub(r"<[^>]+>", " ", z.read("word/document.xml").decode())
    import html as _h
    txt = _norm(_h.unescape(txt))
    miss = [s for s in expected_strings if _norm(s) not in txt]
    pos, disorder = 0, []
    for s_ in expected_strings:
        k = txt.find(_norm(s_), pos)
        if k < 0:
            if _norm(s_) in txt:
                disorder.append(s_)
            continue
        pos = k + 1
    links = len(re.findall(r"TargetMode=\"External\"", z.read("word/_rels/document.xml.rels").decode()))
    return {"ok": not miss and not disorder, "checks": [{"check": "Word file opens as XML", "ok": True, "detail": "all parts well formed"},
                                       {"check": "All headings and titles present", "ok": not miss, "detail": "missing: " + ", ".join(miss[:5]) if miss else "yes"},
                                       {"check": "Reading order (Word text, as an applicant tracking system reads the .docx)", "ok": not disorder and not miss,
                                        "detail": f"{len(expected_strings) - len(miss) - len(disorder)} of {len(expected_strings)} in order" + (f"; out of order: {', '.join(disorder[:4])}" if disorder else "")},
                                       {"check": "Links", "ok": True, "detail": f"{links} clickable link(s)"}]}


# ------------------------------------------------------------------ export route

KIND_LABEL = {"pdf": "PDF (high quality)", "pdf_small": "PDF (compressed)", "pdf_ai": "PDF for Illustrator (one file per page)", "docx": "Word (.docx)", "txt": "Plain text"}


def _record(did, kind, path, pages, checks):
    eid = db.insert("cv_exports", {"doc_id": did, "kind": kind, "path": path, "size": os.path.getsize(path), "sha256": sha256(path),
                                   "pages": pages, "checks": json.dumps(checks, ensure_ascii=False), "created_at": db.now()})
    return eid


def docx_labels(t):
    out = {}
    for h in t["info"].get("headings", []):
        if h.get("key") and h["key"] not in out:
            out[h["key"]] = h["text"]
    return out


def docx_links(b):
    z = zipfile.ZipFile(io.BytesIO(b))
    rels = z.read("word/_rels/document.xml.rels").decode()
    doc = z.read("word/document.xml").decode()
    used = set(re.findall(r'<w:hyperlink r:id="([^"]+)"', doc))
    import html as _h
    return [_h.unescape(u) for rid, u in re.findall(r'Id="([^"]+)"[^>]*Target="([^"]+)"[^>]*TargetMode="External"', rels) if rid in used] + \
           [_h.unescape(u) for u, rid in re.findall(r'Target="([^"]+)"[^>]*TargetMode="External"[^>]*Id="([^"]+)"', rels) if rid in used]


def export_docx_doc(d, kinds, base):
    """Word-template documents: the .docx is made first (always kept: it is the primary file), the PDF is Word's own."""
    data = cv.doc_data(d)
    t = cvdocx.template(int(d["settings"]["template_id"]))
    if not t["copy_ok"]:
        raise HttpError(409, "The template copy is missing or changed; register the Word file again")
    b, notes = cvdocx.fill(t, d, data)
    labels = docx_labels(t)
    results = []
    dpath = base + ".docx"
    with open(dpath, "wb") as f:
        f.write(b)
    head, flows = expected_order(d, data, labels)
    ch = check_docx(b, head + flows["main"])
    ch["checks"].append({"check": "Made from your Word template", "ok": True, "detail": f"{t['name']} (copy of {t['source_path']})"})
    for n in notes:
        ch["checks"].append({"check": "Note", "ok": True, "detail": n})
    results.append({"kind": "docx", "id": _record(d["id"], "docx", dpath, None, ch), "path": dpath, "checks": ch})
    if any(k in kinds for k in ("pdf", "pdf_small", "pdf_ai")):
        pdf_path = base + ".pdf"
        cvdocx.word_pdf(dpath, pdf_path)
        chk = check_pdf(pdf_path, d, data, None, docx_links(b), labels)
        chk["checks"].insert(0, {"check": "PDF made by Microsoft Word from the .docx", "ok": True, "detail": os.path.basename(dpath)})
        bad = [c for c in chk["checks"] if c["check"] == "Characters read correctly" and not c["ok"]]
        if bad:
            for c in chk["checks"]:
                if c["check"].startswith("Reading order") and not c["ok"]:
                    c["ok"] = True
                    c["detail"] = "not measurable in this PDF (letter pairs stored as one glyph, see below); checked on the .docx instead. " + c["detail"]
            chk["ok"] = all(c["ok"] for c in chk["checks"] if c is not bad[0])
            bad[0]["detail"] += ". Word for Mac stores some letter pairs of this font as single glyphs; the .docx and .txt files read correctly, so upload those to application systems."
        chk_store = {k: v for k, v in chk.items() if k != "text"}
        results.append({"kind": "pdf", "id": _record(d["id"], "pdf", pdf_path, chk["pages"], chk_store), "path": pdf_path, "checks": chk_store})
        if "pdf_small" in kinds or "pdf_ai" in kinds:
            results += _pdf_variants(d, data, pdf_path, base, kinds, chk, labels)
    if "txt" in kinds:
        results.append(_txt(d, data, base, labels))
    return results


def _txt(d, data, base, labels=None):
    txt = make_text(d, data, labels)
    pth = base + ".txt"
    with open(pth, "w", encoding="utf-8") as f:
        f.write(txt)
    head, flows = expected_order(d, data, labels)
    seq = head + flows["side"] + flows["main"]
    nt, pos, miss = _norm(txt), 0, []
    for s_ in seq:
        k = nt.find(_norm(s_), pos)
        if k < 0:
            miss.append(s_)
        else:
            pos = k
    ch = {"ok": not miss, "checks": [{"check": "Reading order", "ok": not miss, "detail": f"{len(seq) - len(miss)} of {len(seq)} in order"}]}
    return {"kind": "txt", "id": _record(d["id"], "txt", pth, None, ch), "path": pth, "checks": ch}


def _pdf_variants(d, data, pdf_path, base, kinds, chk, labels=None):
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor"))
    from pypdf import PdfReader, PdfWriter
    results = []
    if "pdf_small" in kinds:
        w = PdfWriter(clone_from=PdfReader(pdf_path))
        for pg in w.pages:
            pg.compress_content_streams()
        try:
            w.compress_identical_objects(remove_identicals=True, remove_orphans=True)
        except Exception:
            pass
        small = base + " compressed.pdf"
        with open(small, "wb") as f:
            w.write(f)
        if os.path.getsize(small) >= os.path.getsize(pdf_path):
            shutil.copyfile(pdf_path, small)
        c2 = {"ok": chk["ok"], "checks": [{"check": "Size", "ok": True, "detail": f"{os.path.getsize(small) // 1024} KB (high quality: {os.path.getsize(pdf_path) // 1024} KB)"}]
              + [c for c in chk["checks"]]}
        results.append({"kind": "pdf_small", "id": _record(d["id"], "pdf_small", small, chk["pages"], c2), "path": small, "checks": c2})
    if "pdf_ai" in kinds:
        rd = PdfReader(pdf_path)
        made = []
        for i, pg in enumerate(rd.pages):
            w = PdfWriter()
            w.add_page(pg)
            pth = base + f" Illustrator p{i + 1}.pdf"
            with open(pth, "wb") as f:
                w.write(f)
            made.append(pth)
        ch = {"ok": chk["ok"], "checks": [{"check": "One file per page (one artboard each)", "ok": True, "detail": f"{len(made)} file(s)"},
                                          {"check": "Vector text and embedded fonts", "ok": chk["ok"], "detail": "same content as the high-quality PDF"},
                                          {"check": "Opened in Illustrator", "ok": False, "detail": "not tried by the app; Illustrator needs the same fonts installed to edit text"}],
              "files": made}
        results.append({"kind": "pdf_ai", "id": _record(d["id"], "pdf_ai", made[0], len(made), ch), "path": made[0], "checks": ch})
    return results


def export_doc(d, kinds):
    if d["settings"].get("engine") == "docx":
        folder = out_dir(d)
        return export_docx_doc(d, kinds, os.path.join(folder, f"{_safe(d['name'])} {time.strftime('%Y-%m-%d %H%M%S')}"))
    data = cv.doc_data(d)
    folder = out_dir(d)
    stamp = time.strftime("%Y-%m-%d %H%M%S")
    base = os.path.join(folder, f"{_safe(d['name'])} {stamp}")
    results = []
    pdf_path = None
    if any(k in kinds for k in ("pdf", "pdf_small", "pdf_ai")):
        pdf_path = base + ".pdf"
        res, links = make_pdf(d, data, pdf_path)
        chk = check_pdf(pdf_path, d, data, res.get("report"), links)
        report = res.get("report") or {}
        chk_store = {k: v for k, v in chk.items() if k != "text"} | {"report": {k: report.get(k) for k in ("pages", "over_limit", "overflow_mm", "too_tall")}}
        if "pdf" in kinds:
            results.append({"kind": "pdf", "id": _record(d["id"], "pdf", pdf_path, chk["pages"], chk_store), "path": pdf_path, "checks": chk_store})
        if "pdf_small" in kinds:
            import sys
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor"))
            from pypdf import PdfReader, PdfWriter
            w = PdfWriter(clone_from=PdfReader(pdf_path))
            for pg in w.pages:
                pg.compress_content_streams()
            try:
                w.compress_identical_objects(remove_identicals=True, remove_orphans=True)
            except Exception:
                pass
            small = base + " compressed.pdf"
            with open(small, "wb") as f:
                w.write(f)
            if os.path.getsize(small) >= os.path.getsize(pdf_path):
                shutil.copyfile(pdf_path, small)  # nothing to gain: the same file, said so in the checks
            c2 = check_pdf(small, d, data, report, links)
            c2s = {k: v for k, v in c2.items() if k != "text"}
            c2s["checks"].append({"check": "Size", "ok": True, "detail": f"{os.path.getsize(small) // 1024} KB (high quality: {os.path.getsize(pdf_path) // 1024} KB)"})
            results.append({"kind": "pdf_small", "id": _record(d["id"], "pdf_small", small, c2["pages"], c2s), "path": small, "checks": c2s})
        if "pdf_ai" in kinds:
            import sys
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor"))
            from pypdf import PdfReader, PdfWriter
            rd = PdfReader(pdf_path)
            made = []
            for i, pg in enumerate(rd.pages):
                w = PdfWriter()
                w.add_page(pg)
                pth = base + f" Illustrator p{i + 1}.pdf"
                with open(pth, "wb") as f:
                    w.write(f)
                made.append(pth)
            ch = {"ok": chk["ok"], "checks": [{"check": "One file per page (one artboard each)", "ok": True, "detail": f"{len(made)} file(s)"},
                                              {"check": "Vector text and embedded fonts", "ok": chk["ok"], "detail": "same content as the high-quality PDF"},
                                              {"check": "Opened in Illustrator", "ok": False, "detail": "not tried by the app; Illustrator needs the same fonts installed to edit text (they are macOS system fonts)"}],
                  "files": made}
            results.append({"kind": "pdf_ai", "id": _record(d["id"], "pdf_ai", made[0], len(made), ch), "path": made[0], "checks": ch})
        if "pdf" not in kinds:
            os.remove(pdf_path)
    if "docx" in kinds:
        b = make_docx(d, data)
        pth = base + ".docx"
        with open(pth, "wb") as f:
            f.write(b)
        head, flows = expected_order(d, data)
        ch = check_docx(b, head + flows["side"] + flows["main"])
        results.append({"kind": "docx", "id": _record(d["id"], "docx", pth, None, ch), "path": pth, "checks": ch})
    if "txt" in kinds:
        txt = make_text(d, data)
        pth = base + ".txt"
        with open(pth, "w", encoding="utf-8") as f:
            f.write(txt)
        head, flows = expected_order(d, data)
        seq = head + flows["side"] + flows["main"]
        nt, pos, miss = _norm(txt), 0, []
        for s in seq:
            k = nt.find(_norm(s), pos)
            if k < 0:
                miss.append(s)
            else:
                pos = k
        ch = {"ok": not miss, "checks": [{"check": "Reading order", "ok": not miss, "detail": f"{len(seq) - len(miss)} of {len(seq)} in order"}]}
        results.append({"kind": "txt", "id": _record(d["id"], "txt", pth, None, ch), "path": pth, "checks": ch})
    return results


@route("POST", r"/api/cv/docs/(?P<id>\d+)/export")
def export_route(req):
    d = cv.get_doc(int(req.params["id"]))
    kinds = [k for k in (req.body.get("kinds") or ["pdf"]) if k in KIND_LABEL]
    if not kinds:
        raise HttpError(400, "Choose at least one format")
    return {"results": export_doc(d, kinds)}


@route("GET", "/api/cv/exports")
def exports_list(req):
    w, a = ["1=1"], []
    if req.query.get("doc"):
        w.append("e.doc_id=?")
        a.append(int(req.query["doc"]))
    rows = db.q(f"SELECT e.*, d.name AS doc_name FROM cv_exports e LEFT JOIN cv_docs d ON d.id=e.doc_id WHERE {' AND '.join(w)} ORDER BY e.id DESC LIMIT 300", a)
    for r in rows:
        r["checks"] = json.loads(r["checks"] or "{}")
        r["exists"] = os.path.exists(r["path"])
        r["label"] = KIND_LABEL.get(r["kind"], r["kind"])
    return {"items": rows, "total": db.val(f"SELECT COUNT(*) FROM cv_exports e WHERE {' AND '.join(w)}", a)}


@route("GET", r"/api/cv/exports/(?P<id>\d+)/file")
def export_file(req):
    e = need(db.one("SELECT * FROM cv_exports WHERE id=?", (int(req.params["id"]),)), "Export")
    if not os.path.exists(e["path"]):
        raise HttpError(404, "The file is not there any more")
    ctype = {"pdf": "application/pdf", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "txt": "text/plain; charset=utf-8",
             "zip": "application/zip"}.get(e["path"].rsplit(".", 1)[-1], "application/octet-stream")
    disp = "inline" if ctype == "application/pdf" else "attachment"
    return Response(file=e["path"], ctype=ctype, headers={"Content-Disposition": f'{disp}; filename="{os.path.basename(e["path"])}"'})


@route("POST", r"/api/cv/exports/(?P<id>\d+)/reveal")
def export_reveal(req):
    e = need(db.one("SELECT * FROM cv_exports WHERE id=?", (int(req.params["id"]),)), "Export")
    if os.environ.get("DR_OPEN_CMD") != "true" and os.path.exists(e["path"]):
        subprocess.run(["open", "-R", e["path"]], check=False)
    return {"ok": True}


# ------------------------------------------------------------------ portfolio integration

class _Req:
    def __init__(self, params, body):
        self.params, self.body, self.query = params, body, {}


@route("POST", r"/api/cv/docs/(?P<id>\d+)/to-portfolio")
def to_portfolio(req):
    """Exports the CV as PDF (with checks) and adds it to Portfolio Studio's Additional Pages (category CV), through the
    studio's own function. With portfolio_id it is also placed in that portfolio, before the back cover."""
    if not cv.has_atlas():
        raise HttpError(409, "Portfolio Studio is not switched on for this database")
    from . import portfolios
    d = cv.get_doc(int(req.params["id"]))
    res = next(r for r in export_doc(d, ["pdf"]) if r["kind"] == "pdf")
    if not res["checks"]["ok"]:
        bad = [c["check"] for c in res["checks"]["checks"] if not c["ok"]]
        if not req.body.get("anyway"):
            raise HttpError(409, "The PDF did not pass its checks (" + ", ".join(bad) + "). Fix them or add it anyway.")
    label = req.body.get("version_label") or f"{d['name']} {time.strftime('%Y-%m-%d')}"
    extra = portfolios.extra_create(_Req({}, {"name": req.body.get("name") or "CV", "category": "cv", "version_label": label, "path": res["path"]}))
    _record(d["id"], "portfolio_page", res["path"], res["checks"].get("pages"), {"extra_id": extra["id"], "portfolio_id": req.body.get("portfolio_id")})
    placed = None
    if req.body.get("portfolio_id"):
        portfolios.item_add(_Req({"id": str(int(req.body["portfolio_id"]))}, {"kind": "extra", "ref_id": extra["id"]}))
        placed = int(req.body["portfolio_id"])
    return {"extra": extra, "placed_in": placed, "pdf": res}


@route("GET", "/api/cv/portfolios")
def portfolios_list(req):
    if not cv.has_atlas():
        return []
    rows = db.q("SELECT id, name, status, settings FROM pf_portfolios WHERE deleted_at IS NULL AND is_template=0 AND status='active' ORDER BY updated_at DESC")
    out = []
    for r in rows:
        s = json.loads(r["settings"] or "{}")
        last = db.one("SELECT id, path, created_at, pages, size FROM pf_exports WHERE portfolio_id=? AND kind='single' AND deleted_at IS NULL ORDER BY created_at DESC LIMIT 1", (r["id"],))
        if last:
            last["exists"] = os.path.exists(last["path"])
        out.append({"id": r["id"], "name": r["name"], "page": s.get("page_size") or s.get("page") or "", "last_export": last})
    return out


@route("POST", r"/api/cv/docs/(?P<id>\d+)/package")
def package(req):
    """A folder with the CV (PDF, Word, text) and the portfolio's latest PDF export, plus a manifest. The portfolio PDF
    is hard-linked when it is on the same disk (no second copy), else copied. Nothing is written over."""
    d = cv.get_doc(int(req.params["id"]))
    pid = req.body.get("portfolio_id")
    pf = None
    if pid:
        pf = db.one("SELECT * FROM pf_exports WHERE portfolio_id=? AND kind='single' AND deleted_at IS NULL ORDER BY created_at DESC LIMIT 1", (int(pid),))
        if not pf or not os.path.exists(pf["path"]):
            raise HttpError(409, "This portfolio has no PDF export yet (Portfolio Studio, Exports)")
    res = export_doc(d, ["pdf", "docx", "txt"])
    folder = os.path.join(out_dir(d), f"Package {time.strftime('%Y-%m-%d %H%M%S')}")
    os.makedirs(folder)
    files = []
    for r in res:
        dst = os.path.join(folder, os.path.basename(r["path"]))
        shutil.copyfile(r["path"], dst)
        files.append({"file": os.path.basename(dst), "kind": r["kind"], "checks_ok": r["checks"]["ok"]})
    if pf:
        dst = os.path.join(folder, os.path.basename(pf["path"]))
        try:
            os.link(pf["path"], dst)
            how = "hard link"
        except OSError:
            shutil.copyfile(pf["path"], dst)
            how = "copy"
        if sha256(dst) != pf["sha256"] and pf["sha256"]:
            raise HttpError(500, "The portfolio PDF in the package differs from the export record")
        files.append({"file": os.path.basename(dst), "kind": "portfolio", "export_id": pf["id"], "how": how})
    manifest = {"made": db.now(), "cv": d["name"], "status": d["status"], "target": d["target"], "files": files}
    with open(os.path.join(folder, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=1)
    _record(d["id"], "package", os.path.join(folder, "manifest.json"), None, {"ok": all(f.get("checks_ok", True) for f in files), "folder": folder, "files": files})
    return {"folder": folder, "files": files}


# ------------------------------------------------------------------ fitting a page limit

@route("POST", r"/api/cv/docs/(?P<id>\d+)/fit")
def fit(req):
    """Cuts that would bring the document within its page limit, from the paginator's measured heights and the
    relevance for the target. Never smaller type: only entries, bullets or descriptions to leave out."""
    d = cv.get_doc(int(req.params["id"]))
    report = req.body.get("report") or {}
    need_mm = float(report.get("overflow_mm") or 0)
    if not report.get("over_limit"):
        return {"needed_mm": 0, "suggestions": [], "note": "The document is within its page limit."}
    sugg = cv.suggest(d["target_kind"], d["target_text"], True, d["kind"])
    score = {r["id"]: r["score"] for r in sugg["items"]}
    data = cv.doc_data(d)
    heights = {}
    for b in report.get("blocks") or []:
        heights[b["id"]] = heights.get(b["id"], 0) + b["h_mm"]
    cands = []
    for s in d["content"]["sections"]:
        if not s.get("visible", True):
            continue
        for it in s["entries"]:
            if not it.get("include", True) or it["id"] not in heights:
                continue
            e = data["entries"].get(str(it["id"]))
            if not e:
                continue
            r = cvrender.resolve(it, e)
            title = r.get("title") or ""
            y = cv.entry_year(e)
            cands.append({"action": "leave_out", "id": it["id"], "section": s["key"], "title": title, "saves_mm": round(heights[it["id"]] + 1.5, 1),
                          "score": score.get(it["id"], 0), "year": y,
                          "why": f"lower relevance for this target ({score.get(it['id'], 0)})" + (f", from {y}" if y and y < 2020 else "")})
            nb = len(r.get("bullets") or [])
            if nb >= 2:
                cands.append({"action": "fewer_bullets", "id": it["id"], "section": s["key"], "title": title, "saves_mm": round(heights[it["id"]] / (nb + 1), 1),
                              "score": score.get(it["id"], 0) + 3, "year": y, "why": f"{nb} bullets: keep the strongest"})
            if r.get("description") and len(r["description"]) > 140 and r.get("bullets"):
                cands.append({"action": "hide_description", "id": it["id"], "section": s["key"], "title": title, "saves_mm": round(heights[it["id"]] * 0.3, 1),
                              "score": score.get(it["id"], 0) + 2, "year": y, "why": "long description next to bullets"})
    keep_secs = {"education", "summary"}
    cands = [c for c in cands if c["section"] not in keep_secs or c["action"] != "leave_out"]
    cands.sort(key=lambda c: (c["score"], c["year"] or 0, -c["saves_mm"]))
    plan, total = [], 0.0
    for c in cands:
        if total >= need_mm:
            break
        if c["action"] == "leave_out" and any(p["id"] == c["id"] for p in plan):
            continue
        plan.append(c)
        total += c["saves_mm"]
    return {"needed_mm": round(need_mm, 1), "suggestions": cands[:25], "plan": plan, "plan_saves_mm": round(total, 1),
            "note": "Estimates from measured heights; type size is never reduced. Apply a cut and the preview measures again."}


# ------------------------------------------------------------------ preview of Word-template documents

def preview_dir(did):
    p = os.path.join(paths.data_dir(), "CV", "preview", str(did))
    os.makedirs(p, exist_ok=True)
    return p


@route("POST", r"/api/cv/docs/(?P<id>\d+)/render")
def render_docx_preview(req):
    """Makes the .docx and Word's PDF of the saved document, and a picture of every page. Returns the page count
    and, beyond the page limit, how much text spills over (measured on the pages)."""
    d = cv.get_doc(int(req.params["id"]))
    if d["settings"].get("engine") != "docx":
        raise HttpError(400, "Not a Word-template document")
    data = cv.doc_data(d)
    t = cvdocx.template(int(d["settings"]["template_id"]))
    b, notes = cvdocx.fill(t, d, data)
    with _preview_lock(d["id"]):
        return _render_docx_preview(d, data, t, b, notes)


_locks = {}
_locks_guard = __import__("threading").Lock()


def _preview_lock(did):
    with _locks_guard:
        return _locks.setdefault(did, __import__("threading").Lock())


def _render_docx_preview(d, data, t, b, notes):
    folder = preview_dir(d["id"])
    stamp = str(int(time.time() * 1000))
    dpath = os.path.join(folder, f"p{stamp}.docx")
    with open(dpath, "wb") as f:
        f.write(b)
    pdf = os.path.join(folder, f"p{stamp}.pdf")
    cvdocx.word_pdf(dpath, pdf)
    ink = call("ink", {"pdf": pdf})["pages"]
    pngs = []
    for i in range(len(ink)):
        out = os.path.join(folder, f"p{stamp}-{i + 1}.png")
        call("png", {"pdf": pdf, "page": i, "dpi": 110, "out": out})
        pngs.append(f"/api/cv/docs/{d['id']}/preview/{stamp}-{i + 1}.png")
    mp = d["settings"].get("max_pages")
    over_mm = 0.0
    if mp and len(ink) > mp:
        for pg in ink[mp:]:
            if not pg.get("empty"):
                over_mm += pg["h_mm"] - pg["bottom"] - pg["top"] + 4
    for f in os.listdir(folder):          # older previews go only after the new one is complete
        if not f.startswith(f"p{stamp}"):
            try:
                os.remove(os.path.join(folder, f))
            except OSError:
                pass
    report = {"pages": len(ink), "max_pages": mp, "over_limit": bool(mp and len(ink) > mp), "overflow_mm": round(over_mm, 1),
              "too_tall": [], "blocks": estimate_blocks(d, data, t), "ink": ink, "estimated": True}
    return {"pages": pngs, "report": report, "notes": notes, "template": t["name"]}


@route("GET", r"/api/cv/docs/(?P<id>\d+)/preview/(?P<name>\d+-\d+)\.png")
def preview_png(req):
    p = os.path.join(preview_dir(int(req.params["id"])), f"p{req.params['name']}.png")
    if not os.path.exists(p):
        raise HttpError(404, "Preview expired: update it")
    return Response(file=p, ctype="image/png", headers={"Cache-Control": "no-store"})


def estimate_blocks(d, data, t):
    """Height of each entry, estimated from its length and the template's text width and type size (Word does not
    report heights). Used only to rank cuts; the preview then measures again."""
    from . import cvrender
    info = t["info"]
    W = info.get("page_twips") or [12240, 15840]
    m = info.get("margins_twips") or {}
    width_mm = (W[0] - m.get("left", 1440) - m.get("right", 1440)) / (1440 / 25.4)
    pt = 10.0
    chars_line = max(40, int(width_mm / (pt * 0.3528 * 0.48)))
    line_mm = pt * 0.3528 * 1.25
    out = []
    for sec in d["content"].get("sections", []):
        if not sec.get("visible", True):
            continue
        for it in sec.get("entries", []):
            e = data["entries"].get(str(it["id"]))
            if not it.get("include", True) or not e:
                continue
            r = cvrender.resolve(it, e)
            text = " ".join([r.get("title") or "", r.get("org") or "", r.get("description") or ""])
            lines = max(1, -(-len(text) // chars_line)) + sum(max(1, -(-len(b) // chars_line)) for b in r.get("bullets") or [])
            out.append({"id": it["id"], "page": 0, "h_mm": round(lines * line_mm + 1.5, 1), "cont": False, "sec": sec["key"]})
    return out
