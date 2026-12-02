"""A small writer for Word documents (.docx), standard library only.

A .docx file is a zip archive of XML parts (WordprocessingML). This writer covers what the exports need:
headings, paragraphs, bullet lists and tables. It only arranges text that is handed to it.

    d = Document("Title", landscape=True)
    d.heading("Title", 1)
    d.para("Some text")
    d.table(["A", "B"], [["1", "2"]])
    data = d.to_bytes()
"""
import io
import re
import time
import zipfile
from xml.sax.saxutils import escape

MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")   # characters that XML 1.0 does not allow
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>"""

RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
</Relationships>"""

DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>
</Relationships>"""


def _heading_style(n, size, before):
    return (f'<w:style w:type="paragraph" w:styleId="Heading{n}"><w:name w:val="heading {n}"/><w:basedOn w:val="Normal"/>'
            f'<w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="{before}" w:after="100"/>'
            f'<w:outlineLvl w:val="{n - 1}"/></w:pPr><w:rPr><w:b/><w:sz w:val="{size}"/><w:szCs w:val="{size}"/></w:rPr></w:style>')


STYLES = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {W}>'
          '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Georgia" w:hAnsi="Georgia" w:cs="Georgia"/>'
          '<w:sz w:val="21"/><w:szCs w:val="21"/><w:lang w:val="en-GB"/></w:rPr></w:rPrDefault>'
          '<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="264" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
          + _heading_style(1, 36, 0) + _heading_style(2, 28, 320) + _heading_style(3, 23, 240) +
          '<w:style w:type="paragraph" w:styleId="ListBullet"><w:name w:val="List Bullet"/><w:basedOn w:val="Normal"/>'
          '<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr><w:spacing w:after="60"/></w:pPr></w:style>'
          '</w:styles>')

NUMBERING = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering {W}>'
             '<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="singleLevel"/><w:lvl w:ilvl="0"><w:start w:val="1"/>'
             '<w:numFmt w:val="bullet"/><w:lvlText w:val="•"/><w:lvlJc w:val="left"/>'
             '<w:pPr><w:ind w:left="360" w:hanging="240"/></w:pPr></w:lvl></w:abstractNum>'
             '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>')


def _run(text, bold=False, italic=False, size=None, color=None):
    """One run of text. Line breaks in the text become line breaks in the document."""
    props = ("<w:b/>" if bold else "") + ("<w:i/>" if italic else "")
    if color:
        props += f'<w:color w:val="{color}"/>'
    if size:
        props += f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>'
    rpr = f"<w:rPr>{props}</w:rPr>" if props else ""
    lines = _BAD.sub("", str(text if text is not None else "")).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    body = "<w:br/>".join(f'<w:t xml:space="preserve">{escape(l)}</w:t>' for l in lines)
    return f"<w:r>{rpr}{body}</w:r>"


def _runs(content, **fmt):
    """content is a string, or a list of strings and (text, {format}) pairs for mixed formatting."""
    if isinstance(content, (list, tuple)):
        return "".join(_run(c[0], **{**fmt, **c[1]}) if isinstance(c, (list, tuple)) else _run(c, **fmt) for c in content)
    return _run(content, **fmt)


class Document:
    def __init__(self, title="", landscape=False):
        self.title, self.landscape, self.body = title, landscape, []
        self.width = 14570 if landscape else 9638        # text width in twentieths of a point (A4, 20 mm margins)

    def heading(self, text, level=1):
        self.body.append(f'<w:p><w:pPr><w:pStyle w:val="Heading{max(1, min(3, level))}"/></w:pPr>{_run(text)}</w:p>')

    def para(self, content, **fmt):
        self.body.append(f"<w:p>{_runs(content, **fmt)}</w:p>")

    def note(self, text):
        self.para(text, italic=True, size=18, color="555555")

    def bullet(self, content, **fmt):
        self.body.append(f'<w:p><w:pPr><w:pStyle w:val="ListBullet"/></w:pPr>{_runs(content, **fmt)}</w:p>')

    def table(self, head, rows, widths=None, size=18):
        """head: list of column titles (or None). rows: lists of cell contents. widths: relative column widths."""
        n = len(head) if head else (len(rows[0]) if rows else 0)
        if n == 0:
            return
        rel = list(widths) if widths and len(widths) == n else [1] * n
        cols = [int(self.width * r / sum(rel)) for r in rel]
        border = "".join(f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="999999"/>'
                         for s in ("top", "left", "bottom", "right", "insideH", "insideV"))
        out = [f'<w:tbl><w:tblPr><w:tblW w:w="{sum(cols)}" w:type="dxa"/><w:tblBorders>{border}</w:tblBorders>'
               '<w:tblLayout w:type="fixed"/><w:tblCellMar><w:top w:w="60" w:type="dxa"/><w:left w:w="90" w:type="dxa"/>'
               '<w:bottom w:w="60" w:type="dxa"/><w:right w:w="90" w:type="dxa"/></w:tblCellMar></w:tblPr>'
               "<w:tblGrid>" + "".join(f'<w:gridCol w:w="{c}"/>' for c in cols) + "</w:tblGrid>"]

        def row(cells, header):
            tr = ["<w:tr>" + ('<w:trPr><w:tblHeader/></w:trPr>' if header else "")]
            for i in range(n):
                c = cells[i] if i < len(cells) else ""
                shade = '<w:shd w:val="clear" w:color="auto" w:fill="EEEEEE"/>' if header else ""
                tr.append(f'<w:tc><w:tcPr><w:tcW w:w="{cols[i]}" w:type="dxa"/>{shade}</w:tcPr>'
                          f'<w:p><w:pPr><w:spacing w:after="0"/></w:pPr>{_runs(c, size=size, bold=header)}</w:p></w:tc>')
            return "".join(tr) + "</w:tr>"
        if head:
            out.append(row(head, True))
        out += [row(r, False) for r in rows]
        self.body.append("".join(out) + "</w:tbl>")
        self.body.append('<w:p><w:pPr><w:spacing w:after="0"/></w:pPr></w:p>')    # Word needs a paragraph after a table

    def to_bytes(self):
        w, h = (16838, 11906) if self.landscape else (11906, 16838)
        orient = ' w:orient="landscape"' if self.landscape else ""
        sect = (f'<w:sectPr><w:pgSz w:w="{w}" w:h="{h}"{orient}/>'
                '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="567" w:footer="567" w:gutter="0"/></w:sectPr>')
        doc = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {W}><w:body>'
               + "".join(self.body) + sect + "</w:body></w:document>")
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties '
                'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
                'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                f"<dc:title>{escape(_BAD.sub('', self.title))}</dc:title><dc:creator>Research Workspace</dc:creator>"
                f'<dcterms:created xsi:type="dcterms:W3CDTF">{stamp}</dcterms:created></cp:coreProperties>')
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", CONTENT_TYPES)
            z.writestr("_rels/.rels", RELS)
            z.writestr("word/document.xml", doc)
            z.writestr("word/_rels/document.xml.rels", DOC_RELS)
            z.writestr("word/styles.xml", STYLES)
            z.writestr("word/numbering.xml", NUMBERING)
            z.writestr("docProps/core.xml", core)
        return buf.getvalue()


def response(doc, filename):
    from .web import Response
    return Response(doc.to_bytes(), ctype=MIME, headers={"Content-Disposition": f'attachment; filename="{filename}"'})
