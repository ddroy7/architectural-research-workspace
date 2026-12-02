"""Writes DEMO material for trying Portfolio Studio: a DEMO Project Atlas workbook and DEMO project PDFs.

    python3 tests/make_demo_portfolio.py /some/temp/folder

Everything is clearly marked DEMO. Pages are A3 landscape (1190.55 x 841.89 pt); one file is a double-page spread
(2381.1 x 841.89 pt) and one is A4 portrait, to try page sizes and splitting.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from dr import xlsx  # noqa: E402

A3 = (1190.55, 841.89)


def pdf(path, pages, size=A3, color=(0.08, 0.33, 0.91)):
    """Each page: a coloured band, a frame, a large title line and a page line, with Helvetica."""
    w, h = size
    objs = []

    def add(b):
        objs.append(b)
        return len(objs)
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    pages_id = len(objs) + 2 * len(pages) + 1
    ids = []
    for i, title in enumerate(pages):
        r, g, b = color
        s = (f"{r} {g} {b} rg 0 {h - 60:.2f} {w:.2f} 60 re f 0 0 0 RG 1 w 40 40 {w - 80:.2f} {h - 140:.2f} re S "
             f"0 0 0 rg BT /F1 36 Tf 60 {h - 150:.2f} Td ({title}) Tj ET "
             f"BT /F1 14 Tf 60 70 Td (DEMO page {i + 1} of {len(pages)}) Tj ET").encode()
        c = add(b"<< /Length %d >>\nstream\n" % len(s) + s + b"\nendstream")
        ids.append(add((f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {w} {h}] /Contents {c} 0 R "
                        f"/Resources << /Font << /F1 {font} 0 R >> >> >>").encode()))
    add(("<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join(f"{i} 0 R" for i in ids), len(ids))).encode())
    cat = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root {cat} 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()
    with open(path, "wb") as f:
        f.write(out)


def main(folder):
    os.makedirs(folder, exist_ok=True)
    head = ["ID", "Project name", "Start year", "End year", "Primary context", "Secondary context", "Work type", "Typology",
            "IND / TEAM", "Organization", "Featured", "Portfolio page", "Notes", "HEX", "Contribution detail"]
    rows = [head,
            ["P01", "DEMO Hillside Library", "2020", "2020", "Undergraduate Academic", "", "Design", "Cultural", "IND", "DEMO University", "Pending", "", "DEMO", "", "Individual"],
            ["P03", "DEMO Paper Pavilion", "2016", "2016", "Undergraduate Academic", "", "Design", "Educational", "IND", "DEMO University", "Pending", "", "DEMO", "", "Individual"],
            ["P05", "DEMO Timber Playground", "2019", "2019", "Competition", "Community & Fellowship", "Design-Build", "Recreational", "TEAM", "DEMO NGO", "Pending", "", "DEMO", "", "Team"],
            ["P18", "DEMO Canal Promenade", "2025", "2025", "Graduate Academic", "", "Design Research", "Urban Design", "IND", "DEMO Tech", "Pending", "", "DEMO", "", "Individual"],
            ["P20", "DEMO Harbour Museum", "2025", "2025", "Professional", "", "Concept Design", "Museum", "TEAM", "DEMO Studio", "Pending", "", "DEMO", "", "Team"],
            ["P27", "DEMO Studio Hall", "2017", "2017", "Undergraduate Academic", "", "Design", "Educational", "IND", "DEMO University", "Yes", "", "DEMO", "", "Individual"],
            ["P34", "DEMO Drawing Club", "2024", "Present", "Independent & Workshop", "", "Workshop", "Community", "TEAM", "DEMO", "No", "", "DEMO", "", "Team"],
            ["P68", "DEMO Daylight Study", "2025", "2027", "Research & Publications", "", "Research", "Housing", "IND", "DEMO Tech", "Pending", "", "DEMO", "", "Individual"],
            ["P70", "DEMO Bus Shelter", "2026", "Present", "Competition", "", "Design", "Transport", "TEAM", "DEMO Jury", "Pending", "", "DEMO", "", "Team"]]
    with open(os.path.join(folder, "DEMO_Project_Atlas.xlsx"), "wb") as f:
        f.write(xlsx.write([("Projects", rows)]))
    files = os.path.join(folder, "DEMO Project PDFs")
    os.makedirs(files, exist_ok=True)
    pdf(os.path.join(files, "DEMO Hillside Library - full.pdf"), [f"DEMO Hillside Library {t}" for t in ("cover", "concept", "plans", "sections", "details", "renders")])
    pdf(os.path.join(files, "DEMO Timber Playground.pdf"), [f"DEMO Timber Playground {t}" for t in ("site", "structure", "build", "use")], color=(0.96, 0.26, 0.53))
    pdf(os.path.join(files, "DEMO Harbour Museum - spreads.pdf"), ["DEMO Harbour Museum spread A (left | right)", "DEMO Harbour Museum spread B (left | right)"],
        size=(A3[0] * 2, A3[1]), color=(0.03, 0.53, 0.6))
    pdf(os.path.join(files, "DEMO Studio Hall - A4.pdf"), ["DEMO Studio Hall A4 page"], size=(595.28, 841.89))
    print(folder)


if __name__ == "__main__":
    main(sys.argv[1])
