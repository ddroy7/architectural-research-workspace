#!/usr/bin/env python3
"""Creates a small DEMO research folder for trying the application by hand or in browser tests.

    python3 tests/make_demo_library.py /path/to/new/folder

Every file is generated and clearly marked DEMO. None of it is real research.
"""
import os
import struct
import sys
import zipfile
import zlib

LOREM = [
    "DEMO TEXT. This generated page exists only to test the reader.",
    "Courtyard houses can stay cool on hot afternoons when passive",
    "measures reduce the dependence on mechanical cooling systems.",
    "Cross-ventilated construction raises services above the expected",
    "water line and uses materials that tolerate repeated wetting.",
    "Maintenance is a resource dependence that is easy to overlook.",
    "Embodied carbon grows each time damaged components are replaced.",
    "None of these sentences is a finding. They are placeholder text.",
]


def make_pdf(path, pages, title, author="Demo Author", labels=False, outline=None):
    """pages: list of lists of lines. outline: list of (title, page_index)."""
    objs = []

    def add(body):
        objs.append(body if isinstance(body, bytes) else body.encode("latin-1"))
        return len(objs)

    def reserve():
        objs.append(None)
        return len(objs)

    def esc(s):
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    font = add("<< /Type /Font /Subtype /Type1 /BaseFont /Times-Roman /Encoding /WinAnsiEncoding >>")
    bold = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    pages_id = reserve()
    page_ids = []
    for i, lines in enumerate(pages):
        s = "BT /F2 15 Tf 72 720 Td (%s) Tj ET\n" % esc(lines[0])
        s += "BT /F1 12 Tf 72 690 Td 18 TL\n" + "".join("(%s) Tj T*\n" % esc(l) for l in lines[1:]) + "ET\n"
        s += "0.6 w 72 80 m 540 80 l S\nBT /F1 9 Tf 72 66 Td (DEMO file, generated for testing. Page %d of %d.) Tj ET" % (i + 1, len(pages))
        data = s.encode("latin-1")
        c = add(b"<< /Length %d >>\nstream\n" % len(data) + data + b"\nendstream")
        page_ids.append(add("<< /Type /Page /Parent %d 0 R /MediaBox [0 0 612 792] /Contents %d 0 R "
                            "/Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >> >>" % (pages_id, c, font, bold)))
    objs[pages_id - 1] = ("<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join("%d 0 R" % p for p in page_ids), len(pages))).encode()
    extra = ""
    if outline:
        root = reserve()
        ids = [reserve() for _ in outline]
        for k, (t, pi) in enumerate(outline):
            o = "<< /Title (%s) /Parent %d 0 R /Dest [%d 0 R /Fit]" % (esc(t), root, page_ids[pi])
            if k > 0:
                o += " /Prev %d 0 R" % ids[k - 1]
            if k < len(ids) - 1:
                o += " /Next %d 0 R" % ids[k + 1]
            objs[ids[k] - 1] = (o + " >>").encode("latin-1")
        objs[root - 1] = ("<< /Type /Outlines /First %d 0 R /Last %d 0 R /Count %d >>" % (ids[0], ids[-1], len(ids))).encode()
        extra += " /Outlines %d 0 R" % root
    if labels:  # two roman-numbered front pages, then 1, 2, 3 ...
        extra += " /PageLabels << /Nums [0 << /S /r >> 2 << /S /D /St 1 >>] >>"
    cat = add("<< /Type /Catalog /Pages %d 0 R%s >>" % (pages_id, extra))
    info = add("<< /Title (%s) /Author (%s) >>" % (esc(title), esc(author)))
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += ("trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, cat, info, xref)).encode()
    with open(path, "wb") as f:
        f.write(out)


def make_png(path, w=480, h=320):
    """A plain 'drawing': grid lines and a rectangle, as a real PNG."""
    rows = []
    for y in range(h):
        row = bytearray([0])
        for x in range(w):
            on_grid = x % 40 == 0 or y % 40 == 0
            box = (120 <= x <= 360 and y in (80, 240)) or (80 <= y <= 240 and x in (120, 360)) or (x == 240 and 80 <= y <= 240)
            v = (52, 79, 71) if box else (221, 221, 213) if on_grid else (255, 255, 255)
            row += bytes(v)
        rows.append(bytes(row))

    def chunk(kind, data):
        c = kind + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


def make_docx(path, paragraphs):
    body = "".join("<w:p><w:r><w:t>%s</w:t></w:r></w:p>" % p for p in paragraphs)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" '
                   'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                   'Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   "<w:body>%s</w:body></w:document>" % body)


def build(root):
    for d in ("Housing/Thermal comfort", "Studio", "Drawings"):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    j = lambda *p: os.path.join(root, *p)
    make_pdf(j("Housing", "demo-ventilation.pdf"),
             [["DEMO Chapter %d" % (i + 1)] + LOREM[i % 3:] + LOREM[:i % 3] + ["Unique marker for page %d: zebrafinch%d." % (i + 1, i + 1)] for i in range(8)],
             "DEMO Document on Courtyard Ventilation", "Demo, Alice; Sample, Bob", labels=True,
             outline=[("DEMO Front matter", 0), ("DEMO Chapter one", 2), ("DEMO Chapter two", 4), ("DEMO Chapter three", 6)])
    make_pdf(j("Housing", "Thermal comfort", "demo-comfort.pdf"),
             [["DEMO Adaptive comfort"] + LOREM + ["The made-up identifier doi:10.9999/demo.12345 appears here."], ["DEMO Second page"] + LOREM[2:]],
             "DEMO Notes on Adaptive Thermal Comfort")
    make_pdf(j("Studio", "demo-atrium.pdf"), [["DEMO Atrium daylight"] + ["Placeholder sentence about clerestory glare and sky view."] + LOREM[:3]],
             "DEMO Atrium Daylight Study")
    with open(j("Studio", "demo-atrium.pdf"), "rb") as a, open(j("Studio", "copy of atrium.pdf"), "wb") as b:
        b.write(a.read())
    with open(j("Studio", "demo-notes.md"), "w") as f:
        f.write("# DEMO markdown file\n\nPlaceholder text about **light shelves**.\n\n- first point\n- second point\n\n| A | B |\n| - | - |\n| 1 | 2 |\n")
    with open(j("Studio", "demo-transcript.txt"), "w") as f:
        f.write("DEMO transcript. Not a real interview.\n\nSpeaker A: placeholder question about reading rooms.\nSpeaker B: placeholder answer about privacy and noise.\n")
    make_docx(j("Housing", "demo-report.docx"), ["DEMO report created for testing.", "Placeholder paragraph about water storage and outages.", "Placeholder paragraph about repair after storms."])
    make_png(j("Drawings", "demo-plan.png"))
    with open(j("Studio", "demo-model.xyzunknown"), "w") as f:
        f.write("not a supported format")
    return root


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print("DEMO library written to", build(os.path.abspath(sys.argv[1])))
