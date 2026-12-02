"""Text and metadata extraction. Never writes to source files."""
import html.parser
import os
import re
import sys
import zipfile
from xml.etree import ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor"))

TEXT_EXT = {"txt", "md", "markdown"}
IMAGE_EXT = {"png", "jpg", "jpeg", "gif", "webp", "tif", "tiff", "bmp", "svg", "heic"}
AUDIO_EXT = {"mp3", "m4a", "wav", "aac", "aif", "aiff", "flac", "ogg", "oga", "opus", "wma"}
VIDEO_EXT = {"mp4", "m4v", "mov", "webm", "mkv", "avi"}
# Content types for playing recordings in the browser. Whether a format plays depends on the browser.
MEDIA_TYPES = {"mp3": "audio/mpeg", "m4a": "audio/mp4", "wav": "audio/wav", "aac": "audio/aac", "aif": "audio/aiff",
               "aiff": "audio/aiff", "flac": "audio/flac", "ogg": "audio/ogg", "oga": "audio/ogg", "opus": "audio/ogg",
               "wma": "audio/x-ms-wma", "mp4": "video/mp4", "m4v": "video/mp4", "mov": "video/quicktime",
               "webm": "video/webm", "mkv": "video/x-matroska", "avi": "video/x-msvideo"}
INDEXABLE = {"pdf", "docx", "epub"} | TEXT_EXT
# Kept as references (openable in their own application) but not text-indexed.
REFERENCE_EXT = IMAGE_EXT | {"doc", "rtf", "pages", "odt", "ppt", "pptx", "key", "xls", "xlsx", "csv", "numbers",
                             "dwg", "dxf", "3dm", "rvt", "skp", "ai", "psd", "indd", "html", "htm", "mobi", "djvu",
                             "bib", "ris", "json"} | AUDIO_EXT | VIDEO_EXT
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+)", re.I)
MAX_PAGE_CHARS = 200_000


def supported(ext):
    return ext in INDEXABLE or ext in REFERENCE_EXT


class _Strip(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        if tag in ("p", "br", "div", "h1", "h2", "h3", "h4", "li", "tr"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def _html_text(raw):
    p = _Strip()
    p.feed(raw)
    return re.sub(r"\n\s*\n+", "\n\n", "".join(p.out)).strip()


_HELPER = {"path": None, "failed": False}


def _pdfkit_helper():
    """A small program built once from tools/pdftext.swift with the Swift compiler of Apple's Command Line Tools.
    It reads PDF text with macOS's own PDF engine. Returns its path, or None when it cannot be built here."""
    import hashlib
    import subprocess
    import tempfile
    if _HELPER["path"] or _HELPER["failed"]:
        return _HELPER["path"]
    src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "pdftext.swift")
    try:
        with open(src, "rb") as f:
            tag = hashlib.sha1(f.read()).hexdigest()[:10]
        folder = os.path.join(tempfile.gettempdir(), "research-workspace-tools")
        os.makedirs(folder, exist_ok=True)
        out = os.path.join(folder, "pdftext-" + tag)
        if not os.path.exists(out):
            subprocess.run(["swiftc", "-O", "-o", out, src], check=True, capture_output=True, timeout=300)
        _HELPER["path"] = out
    except Exception:
        _HELPER["failed"] = True
    return _HELPER["path"]


def _pdf_macos(path):
    """Protected PDFs that open without a password (very common for reports of public bodies) are AES-encrypted.
    The bundled reader cannot decrypt them without an extra package, so macOS's PDF engine reads them instead."""
    import json
    import subprocess
    helper = _pdfkit_helper()
    if not helper:
        return None
    try:
        d = json.loads(subprocess.run([helper, path], capture_output=True, timeout=600).stdout or b"{}")
    except Exception:
        return None
    if "pages" not in d:
        if d.get("error"):
            raise RuntimeError(d["error"] + ": text not indexed. It can still be opened in the reader if you know the password.")
        return None
    labels = [p.get("label") or "" for p in d["pages"]]
    if labels == [str(i + 1) for i in range(len(labels))]:
        labels = [None] * len(labels)             # the plain count 1..n is not a printed page label
    pages = [{"label": labels[i] or None, "text": (p.get("text") or "").replace("\x00", "").replace("\ufffc", "")[:MAX_PAGE_CHARS]} for i, p in enumerate(d["pages"])]
    meta = {}
    t = (d.get("title") or "").strip()
    if t and not re.search(r"\.(pdf|docx?|indd|qxd|dvi|tex)$|^untitled|^microsoft word", t, re.I):
        meta["title"] = t
    if (d.get("author") or "").strip():
        meta["authors"] = d["author"].strip()
    detected = {}
    m = DOI_RE.search(" ".join(p["text"] for p in pages[:2]))
    if m:
        detected["doi"] = m.group(1).rstrip(".,;)]")
    warn = None
    if pages and not any(p["text"].strip() for p in pages):
        warn = "No text layer found (probably a scanned document). OCR is not yet available."
    return {"pages": pages, "meta": meta, "detected": detected, "warning": warn, "outline": d.get("outline") or []}


def _pdf(path):
    from pypdf import PdfReader
    try:
        r = PdfReader(path, strict=False)
    except Exception as e:
        if "AES" not in str(e) and "cryptography" not in str(e):
            raise
        res = _pdf_macos(path)                    # protected PDF: the reader itself already needs the decryption
        if res:
            return res
        raise RuntimeError(f"Protected (encrypted) PDF could not be read for indexing ({e}). It can still be opened in the reader. "
                           "On a Mac with Apple's Command Line Tools it is read automatically.")
    if r.is_encrypted:
        try:
            ok = r.decrypt("")
        except Exception as e:  # AES needs the optional 'cryptography' package: use the PDF engine of macOS instead
            res = _pdf_macos(path)
            if res:
                return res
            raise RuntimeError(f"Protected (encrypted) PDF could not be read for indexing ({e}). It can still be opened in the reader. "
                               "On a Mac with Apple's Command Line Tools it is read automatically.")
        if not ok:
            raise RuntimeError("Password-protected PDF: text not indexed.")
    labels = None
    try:
        labels = list(r.page_labels)
    except Exception:
        labels = None
    n = len(r.pages)
    # Only keep labels when the PDF really defines them (not just 1..n defaults).
    if labels and labels == [str(i + 1) for i in range(n)]:
        try:
            if "/PageLabels" not in r.trailer["/Root"]:
                labels = None
        except Exception:
            labels = None
    pages, failed = [], 0
    for i, pg in enumerate(r.pages):
        try:
            t = (pg.extract_text() or "")[:MAX_PAGE_CHARS]
        except Exception:
            t, failed = "", failed + 1
        pages.append({"label": labels[i] if labels and i < len(labels) else None, "text": t.replace("\x00", "")})
    meta = {}
    try:
        m = r.metadata or {}
        t = (m.get("/Title") or "").strip()
        a = (m.get("/Author") or "").strip()
        if t and not re.search(r"\.(pdf|docx?|indd|qxd|dvi|tex)$|^untitled|^microsoft word", t, re.I):
            meta["title"] = t
        if a:
            meta["authors"] = a
        k = (m.get("/Keywords") or "").strip()
        if k:
            meta["keywords"] = k
    except Exception:
        pass
    detected = {}
    head = " ".join(p["text"] for p in pages[:2])
    d = DOI_RE.search(head)
    if d:
        detected["doi"] = d.group(1).rstrip(".,;)]")
    warn = f"{failed} page(s) could not be read" if failed else None
    if n and not any(p["text"].strip() for p in pages):
        warn = "No text layer found (probably a scanned document). OCR is not yet available."
    return {"pages": pages, "meta": meta, "detected": detected, "warning": warn}


def _docx(path):
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
        meta = {}
        try:
            core = ET.fromstring(z.read("docProps/core.xml"))
            for el in core:
                tag = el.tag.split("}")[-1]
                if tag == "title" and (el.text or "").strip():
                    meta["title"] = el.text.strip()
                if tag == "creator" and (el.text or "").strip():
                    meta["authors"] = el.text.strip()
        except Exception:
            pass
    paras = []
    for p in root.iter(ns + "p"):
        paras.append("".join(t.text or "" for t in p.iter(ns + "t")))
    return {"pages": [{"label": None, "text": "\n".join(paras)}], "meta": meta, "detected": {}, "warning": None}


def _epub(path):
    pages, meta = [], {}
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        opf = next((n for n in names if n.endswith(".opf")), None)
        order = []
        if opf:
            root = ET.fromstring(z.read(opf))
            base = os.path.dirname(opf)
            items = {}
            for el in root.iter():
                tag = el.tag.split("}")[-1]
                if tag == "item":
                    items[el.get("id")] = el.get("href")
                elif tag == "itemref" and el.get("idref") in items:
                    order.append((base + "/" if base else "") + items[el.get("idref")])
                elif tag == "title" and el.text and "title" not in meta:
                    meta["title"] = el.text.strip()
                elif tag == "creator" and el.text:
                    meta["authors"] = "; ".join(filter(None, [meta.get("authors"), el.text.strip()]))
        if not order:
            order = sorted(n for n in names if n.lower().endswith((".xhtml", ".html", ".htm")))
        for n in order:
            try:
                txt = _html_text(z.read(n.split("#")[0]).decode("utf-8", "replace"))
            except KeyError:
                continue
            if txt:
                pages.append({"label": None, "text": txt[:MAX_PAGE_CHARS]})
    return {"pages": pages, "meta": meta, "detected": {}, "warning": None}


def _text(path):
    with open(path, "rb") as f:
        raw = f.read(5_000_000)
    return {"pages": [{"label": None, "text": raw.decode("utf-8", "replace")}], "meta": {}, "detected": {}, "warning": None}


def extract(path, ext):
    """Returns {pages:[{label,text}], meta:{}, detected:{}, warning} or None when the type is reference-only."""
    if ext == "pdf":
        return _pdf(path)
    if ext == "docx":
        return _docx(path)
    if ext == "epub":
        return _epub(path)
    if ext in TEXT_EXT:
        return _text(path)
    return None
