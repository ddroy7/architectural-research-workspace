"""Writes two clearly marked DEMO working documents: a Word manuscript and a PowerPoint presentation.

    python3 tests/make_demo_workdocs.py <folder>

Everything in them is invented demonstration text. They exist so that the Working Documents module can be tried
and tested without touching real thesis files. Standard library only.
"""
import base64
import os
import sys
import zipfile
from xml.sax.saxutils import escape

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAIAAABLbSncAAAAFklEQVR4nGP8z8Dwn4EIwESMolGF2AEAnTsCDmZ6ZBcAAAAASUVORK5CYII=")
W_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"')
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


def _r(text, fmt=""):
    return f'<w:r>{"<w:rPr>" + fmt + "</w:rPr>" if fmt else ""}<w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def _p(*runs, style=None):
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{ppr}{''.join(r if r.startswith('<') else _r(r) for r in runs)}</w:p>"


ZOTERO = ('ADDIN ZOTERO_ITEM CSL_CITATION {"citationID":"demo1","properties":{"formattedCitation":"(Demoauthor 2021)"},'
          '"citationItems":[{"id":1,"uris":["http://zotero.org/users/local/demo/items/DEMO0001"],"itemData":{"id":1,"type":"book",'
          '"title":"DEMO Book on Passive Survivability","author":[{"family":"Demoauthor","given":"Dana"}],"issued":{"date-parts":[[2021]]},'
          '"DOI":"10.9999/demo.zotero"}}],"schema":"https://github.com/citation-style-language/schema/raw/master/csl-citation.json"}')


def _field(code, shown):
    return ('<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            f'<w:r><w:instrText xml:space="preserve"> {escape(code)} </w:instrText></w:r>'
            f'<w:r><w:fldChar w:fldCharType="separate"/></w:r>{_r(shown)}<w:r><w:fldChar w:fldCharType="end"/></w:r>')


def _picture(rid):
    return ('<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="1800000" cy="1200000"/>'
            '<wp:docPr id="1" name="Picture 1" descr="DEMO diagram of a shaded courtyard"/>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
            '<pic:nvPicPr><pic:cNvPr id="0" name="demo.png"/><pic:cNvPicPr/></pic:nvPicPr>'
            f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="1800000" cy="1200000"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>')


def _table(rows):
    def cell(t):
        return f'<w:tc><w:tcPr><w:tcW w:w="3000" w:type="dxa"/></w:tcPr>{_p(t)}</w:tc>'
    return ('<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/><w:tblBorders><w:top w:val="single" w:sz="4" w:space="0" w:color="auto"/>'
            '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="auto"/><w:insideH w:val="single" w:sz="4" w:space="0" w:color="auto"/></w:tblBorders></w:tblPr>'
            '<w:tblGrid><w:gridCol w:w="3000"/><w:gridCol w:w="3000"/></w:tblGrid>'
            + "".join("<w:tr>" + "".join(cell(c) for c in r) + "</w:tr>" for r in rows) + "</w:tbl>")


STYLES = (HEAD + f'<w:styles {W_NS}>'
          '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Georgia" w:hAnsi="Georgia"/><w:sz w:val="22"/></w:rPr></w:rPrDefault>'
          '<w:pPrDefault><w:pPr><w:spacing w:after="160" w:line="300" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
          '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:rPr><w:sz w:val="48"/></w:rPr></w:style>'
          '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="360"/><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:color w:val="1F3864"/><w:sz w:val="32"/></w:rPr></w:style>'
          '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="240"/><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:sz w:val="26"/></w:rPr></w:style>'
          '<w:style w:type="paragraph" w:styleId="Caption"><w:name w:val="caption"/><w:basedOn w:val="Normal"/><w:rPr><w:i/><w:sz w:val="18"/></w:rPr></w:style>'
          '<w:style w:type="paragraph" w:styleId="FootnoteText"><w:name w:val="footnote text"/><w:basedOn w:val="Normal"/><w:rPr><w:sz w:val="18"/></w:rPr></w:style>'
          '</w:styles>')


def make_docx(path, extra_paragraph=None):
    """The DEMO manuscript. `extra_paragraph` adds one more paragraph to chapter 2 (used to simulate an edit in Word)."""
    body = [
        _p("DEMO Thesis: Courtyard Light Study", style="Title"),
        _p("DEMO manuscript for testing. All statements and sources are invented."),
        _p("1 Introduction", style="Heading1"),
        _p("This DEMO chapter introduces passive survivability in housing. ", _r("Self-sufficiency", "<w:i/>"), " is treated as a spectrum, not an absolute state."),
        _p("Resource dependence shapes how long a household can stay at home during an outage."),
        _p("1.1 Research questions", style="Heading2"),
        _p("How long do occupants stay within thermal limits when the grid fails? ", _field(ZOTERO, "(Demoauthor 2021)"),
           '<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:footnoteReference w:id="1"/></w:r>'),
        _p("2 Daylight access", style="Heading1"),
        _p("DEMO finding: occupants stayed within thermal limits during the outage period of four days."),
        _p("Studies show that 62 % of households rely on a single energy carrier."),
        _p("Night ventilation lowered indoor temperature by 3 °C in the DEMO case (Sampleson 2019)."),
    ]
    if extra_paragraph:
        body.append(_p(extra_paragraph))
    body += [
        _p("2.1 Courtyard case", style="Heading2"),
        "<w:p>" + _picture("rId5") + "</w:p>",
        _p("Figure 1: DEMO diagram of a shaded courtyard.", style="Caption"),
        _table([["Measure", "DEMO effect"], ["Night ventilation", "3 °C lower"], ["Shading", "2 °C lower"]]),
        _p("Table 1: DEMO measures and their effect.", style="Caption"),
        _p("3 Cross ventilation", style="Heading1"),
        _p("Raised services kept the DEMO households connected. The maintenance burden remained, and the organisation of repair was collective."),
        _p("References", style="Heading1"),
        _p("Demoauthor, D. (2021). DEMO Book on Passive Survivability. Demo Press."),
    ]
    doc = (HEAD + f"<w:document {W_NS}><w:body>" + "".join(body)
           + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr>'
           "</w:body></w:document>")
    foot = (HEAD + f"<w:footnotes {W_NS}>"
            '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
            '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>'
            '<w:footnote w:id="1"><w:p><w:pPr><w:pStyle w:val="FootnoteText"/></w:pPr><w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:footnoteRef/></w:r>'
            + _r(" DEMO footnote: thermal limits follow the adaptive comfort model.") + "</w:p></w:footnote></w:footnotes>")
    ct = (HEAD + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
          '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
          '<Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"/>'
          '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>')
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    rels = (HEAD + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{rel}/officeDocument" Target="word/document.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>')
    drels = (HEAD + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             f'<Relationship Id="rId1" Type="{rel}/styles" Target="styles.xml"/><Relationship Id="rId2" Type="{rel}/footnotes" Target="footnotes.xml"/>'
             f'<Relationship Id="rId5" Type="{rel}/image" Target="media/image1.png"/></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", doc)
        z.writestr("word/_rels/document.xml.rels", drels)
        z.writestr("word/styles.xml", STYLES)
        z.writestr("word/footnotes.xml", foot)
        z.writestr("word/media/image1.png", PNG)
        z.writestr("docProps/core.xml", _core("DEMO Thesis Manuscript"))
    return path


def _core(title):
    return (HEAD + '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f"<dc:title>{title}</dc:title><dc:creator>DEMO Author</dc:creator></cp:coreProperties>")


# ---------------------------------------------------------------- PowerPoint

P_NS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"')
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
GRP = ('<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
       '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>')
CLR = '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>'


def _ap(text, bold_word=None):
    if bold_word and bold_word in text:
        a, b = text.split(bold_word, 1)
        return (f'<a:p><a:r><a:rPr lang="en-US" dirty="0"/><a:t>{escape(a)}</a:t></a:r><a:r><a:rPr lang="en-US" b="1" dirty="0"/><a:t>{escape(bold_word)}</a:t></a:r>'
                f'<a:r><a:rPr lang="en-US" dirty="0"/><a:t>{escape(b)}</a:t></a:r></a:p>')
    return f'<a:p><a:r><a:rPr lang="en-US" dirty="0"/><a:t>{escape(text)}</a:t></a:r></a:p>'


def _sp(sid, name, ph, paras, xfrm=None, bold_word=None):
    sp_pr = f'<p:spPr><a:xfrm><a:off x="{xfrm[0]}" y="{xfrm[1]}"/><a:ext cx="{xfrm[2]}" cy="{xfrm[3]}"/></a:xfrm></p:spPr>' if xfrm else "<p:spPr/>"
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="{name}"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr>{ph}</p:nvPr></p:nvSpPr>{sp_pr}'
            f'<p:txBody><a:bodyPr/><a:lstStyle/>{"".join(_ap(t, bold_word) for t in paras) or "<a:p><a:endParaRPr lang=\"en-US\"/></a:p>"}</p:txBody></p:sp>')


def _pic(sid, rid):
    return (f'<p:pic><p:nvPicPr><p:cNvPr id="{sid}" name="Picture {sid}" descr="DEMO courtyard picture"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
            f'<p:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
            '<p:spPr><a:xfrm><a:off x="7620000" y="1825625"/><a:ext cx="3600000" cy="2400000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>')


def _slide(shapes):
    return HEAD + f'<p:sld {P_NS}><p:cSld><p:spTree>{GRP}{"".join(shapes)}</p:spTree></p:cSld>{CLR}</p:sld>'


def _rels(items):
    return (HEAD + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(f'<Relationship Id="{i}" Type="{REL}/{t}" Target="{target}"/>' for i, t, target in items) + "</Relationships>")


THEME = (HEAD + '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="DEMO Theme"><a:themeElements>'
         '<a:clrScheme name="Demo"><a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1><a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1>'
         '<a:dk2><a:srgbClr val="1F3864"/></a:dk2><a:lt2><a:srgbClr val="F2EFE9"/></a:lt2><a:accent1><a:srgbClr val="8A3B2A"/></a:accent1>'
         '<a:accent2><a:srgbClr val="3B6E8A"/></a:accent2><a:accent3><a:srgbClr val="A5A5A5"/></a:accent3><a:accent4><a:srgbClr val="FFC000"/></a:accent4>'
         '<a:accent5><a:srgbClr val="5B9BD5"/></a:accent5><a:accent6><a:srgbClr val="70AD47"/></a:accent6><a:hlink><a:srgbClr val="0563C1"/></a:hlink>'
         '<a:folHlink><a:srgbClr val="954F72"/></a:folHlink></a:clrScheme>'
         '<a:fontScheme name="Demo"><a:majorFont><a:latin typeface="Georgia"/><a:ea typeface=""/><a:cs typeface=""/></a:majorFont>'
         '<a:minorFont><a:latin typeface="Helvetica Neue"/><a:ea typeface=""/><a:cs typeface=""/></a:minorFont></a:fontScheme>'
         '<a:fmtScheme name="Demo"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
         '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst><a:lnStyleLst><a:ln w="6350"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
         '<a:ln w="12700"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="19050"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>'
         '<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
         '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
         '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>')
TITLE_BOX, BODY_BOX = (838200, 365125, 10515600, 1325563), (838200, 1825625, 6500000, 4351338)
TX = ('<p:txStyles><p:titleStyle><a:lvl1pPr><a:defRPr sz="4000"><a:solidFill><a:schemeClr val="tx2"/></a:solidFill><a:latin typeface="+mj-lt"/></a:defRPr></a:lvl1pPr></p:titleStyle>'
      '<p:bodyStyle><a:lvl1pPr marL="228600" indent="-228600"><a:buFont typeface="Arial"/><a:buChar char="&#8226;"/><a:defRPr sz="2400"/></a:lvl1pPr></p:bodyStyle>'
      '<p:otherStyle><a:lvl1pPr><a:defRPr sz="1800"/></a:lvl1pPr></p:otherStyle></p:txStyles>')
MASTER = (HEAD + f'<p:sldMaster {P_NS}><p:cSld><p:bg><p:bgPr><a:solidFill><a:schemeClr val="bg2"/></a:solidFill><a:effectLst/></p:bgPr></p:bg><p:spTree>{GRP}'
          + _sp(2, "Title Placeholder 1", '<p:ph type="title"/>', ["Master title"], TITLE_BOX)
          + _sp(3, "Text Placeholder 2", '<p:ph type="body" idx="1"/>', ["Master text"], BODY_BOX)
          + '</p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" '
            'accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/><p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>'
          + TX + "</p:sldMaster>")
LAYOUT = (HEAD + f'<p:sldLayout {P_NS} type="obj" preserve="1"><p:cSld name="DEMO Title and Content"><p:spTree>{GRP}'
          + _sp(2, "Title 1", '<p:ph type="title"/>', ["Layout title"])
          + _sp(3, "Content Placeholder 2", '<p:ph idx="1"/>', ["Layout text"])
          + f"</p:spTree></p:cSld>{CLR}</p:sldLayout>")
NOTES_MASTER = (HEAD + f'<p:notesMaster {P_NS}><p:cSld><p:spTree>{GRP}'
                + _sp(2, "Notes Placeholder 1", '<p:ph type="body" sz="quarter" idx="1"/>', ["Notes"], (685800, 4400550, 5486400, 3600450))
                + '</p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" '
                  'accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/></p:notesMaster>')

SLIDES = [
    ("DEMO Thesis: Courtyard Light Study", ["DEMO presentation for testing", "All statements and sources are invented"], "DEMO notes: welcome the committee and state the question."),
    ("Daylight access", ["Occupants stayed within thermal limits during the outage period of four days", "Night ventilation lowered indoor temperature by 5 °C",
                              "Self sufficiency is a spectrum"], "DEMO notes: explain the courtyard case. Source: Sampleson 2019."),
    ("Embodied carbon", ["Material choice drives 40 % of lifetime emissions", "Repair extends service life (Otherperson 2018)"], None),
    ("Cross ventilation", ["Raised services kept households connected", "The organization of repair was collective"], "DEMO notes: end with maintenance."),
]


def make_pptx(path, slides=None, changed_title=None):
    """The DEMO presentation. `changed_title` replaces the title of slide 2 (used to simulate an edit in PowerPoint)."""
    slides = [list(s) for s in (slides or SLIDES)]
    if changed_title:
        slides[1][0] = changed_title
    ct = [HEAD + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
          '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
          '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>'
          '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
          '<Override PartName="/ppt/notesMasters/notesMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"/>'
          '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'
          '<Override PartName="/ppt/theme/theme2.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'
          '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>']
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        prels, ids = [("rId1", "slideMaster", "slideMasters/slideMaster1.xml"), ("rId2", "notesMaster", "notesMasters/notesMaster1.xml"),
                      ("rId3", "theme", "theme/theme1.xml")], []
        for i, (title, bullets, notes) in enumerate(slides, 1):
            shapes = [_sp(2, "Title 1", '<p:ph type="title"/>', [title]),
                      _sp(3, "Content Placeholder 2", '<p:ph idx="1"/>', bullets, bold_word="thermal limits" if i == 2 else None)]
            rels = [("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml")]
            if i == 2:
                shapes.append(_pic(4, "rId3"))
                rels.append(("rId3", "image", "../media/image1.png"))
            if notes:
                rels.append(("rId2", "notesSlide", f"../notesSlides/notesSlide{i}.xml"))
                z.writestr(f"ppt/notesSlides/notesSlide{i}.xml", HEAD + f'<p:notes {P_NS}><p:cSld><p:spTree>{GRP}'
                           + _sp(2, "Notes Placeholder 1", '<p:ph type="body" idx="1"/>', [notes]) + f"</p:spTree></p:cSld>{CLR}</p:notes>")
                z.writestr(f"ppt/notesSlides/_rels/notesSlide{i}.xml.rels", _rels([("rId1", "notesMaster", "../notesMasters/notesMaster1.xml"), ("rId2", "slide", f"../slides/slide{i}.xml")]))
                ct.append(f'<Override PartName="/ppt/notesSlides/notesSlide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>')
            z.writestr(f"ppt/slides/slide{i}.xml", _slide(shapes))
            z.writestr(f"ppt/slides/_rels/slide{i}.xml.rels", _rels(rels))
            ct.append(f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>')
            prels.append((f"rId{i + 3}", "slide", f"slides/slide{i}.xml"))
            ids.append(f'<p:sldId id="{255 + i}" r:id="rId{i + 3}"/>')
        z.writestr("[Content_Types].xml", "".join(ct) + "</Types>")
        z.writestr("_rels/.rels", HEAD + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   f'<Relationship Id="rId1" Type="{REL}/officeDocument" Target="ppt/presentation.xml"/>'
                   '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>')
        z.writestr("ppt/presentation.xml", HEAD + f'<p:presentation {P_NS} saveSubsetFonts="1"><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
                   '<p:notesMasterIdLst><p:notesMasterId r:id="rId2"/></p:notesMasterIdLst>'
                   f'<p:sldIdLst>{"".join(ids)}</p:sldIdLst><p:sldSz cx="12192000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>')
        z.writestr("ppt/_rels/presentation.xml.rels", _rels(prels))
        z.writestr("ppt/slideMasters/slideMaster1.xml", MASTER)
        z.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", _rels([("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml"), ("rId2", "theme", "../theme/theme1.xml")]))
        z.writestr("ppt/slideLayouts/slideLayout1.xml", LAYOUT)
        z.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", _rels([("rId1", "slideMaster", "../slideMasters/slideMaster1.xml")]))
        z.writestr("ppt/notesMasters/notesMaster1.xml", NOTES_MASTER)
        z.writestr("ppt/notesMasters/_rels/notesMaster1.xml.rels", _rels([("rId1", "theme", "../theme/theme2.xml")]))
        z.writestr("ppt/theme/theme1.xml", THEME)
        z.writestr("ppt/theme/theme2.xml", THEME)
        z.writestr("ppt/media/image1.png", PNG)
        z.writestr("docProps/core.xml", _core("DEMO Thesis Presentation"))
    return path


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "."
    os.makedirs(out, exist_ok=True)
    print(make_docx(os.path.join(out, "DEMO thesis manuscript.docx")))
    print(make_pptx(os.path.join(out, "DEMO thesis presentation.pptx")))
