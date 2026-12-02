"""Makes a FICTIONAL Project Atlas for tests and demonstrations: a project workbook and two Atlas builds (SVG and a
two-page A3 PDF drawn from the same coordinates). Every name, year and organisation is invented.

    python3 tests/make_demo_atlas.py <folder>

Writes into <folder>:
    DEMO_Project_Atlas.xlsx             the project list (sheet "Projects")
    DEMO_Atlas_Master/                  ProjectAtlas_Final.svg + ProjectAtlas_Final_RGB.pdf, with a page column ("p. —")
    DEMO_Atlas_Contents/                the same, with an empty page column (the contents version)

The SVG uses the layer names Portfolio Studio reads (dr/atlas.py, build_map): 02 Background, 03 Timeline,
04 Project Names, 05 Project Typology, 06 Project Context, 09 Page References, and the ids strand-P.. and m-P...
The PDF needs the macOS helper (tools/pftool.swift), as all of Portfolio Studio's drawing does.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.dirname(HERE)
sys.path.insert(0, SERVER)
sys.path.insert(0, os.path.join(SERVER, "vendor"))

from dr import pftool, xlsx  # noqa: E402
from dr.atlas import _shift_path  # noqa: E402

HEAD = ["ID", "Project name", "Start year", "End year", "Primary context", "Secondary context", "Work type", "Typology",
        "IND / TEAM", "Organization", "Featured", "Portfolio page", "Notes", "HEX", "Contribution detail"]

# ID, name, start, end, context, work type, typology, IND/TEAM, colour
PROJECTS = [
    ("P01", "DEMO Hillside Library", 2016, 2016, "Undergraduate Academic", "Design", "Cultural", "IND", "#1554E8"),
    ("P02", "DEMO Garden Terraces", 2017, 2018, "Undergraduate Academic", "Design", "Housing", "IND", "#944BDD"),
    ("P05", "DEMO Timber Playground", 2018, 2018, "Competition", "Design-Build", "Recreational", "TEAM", "#F54287"),
    ("P07", "DEMO Drawing Club", 2019, None, "Independent & Workshop", "Workshop", "Community", "TEAM", "#F2B705"),
    ("P09", "DEMO Ferry Terminal", 2019, 2020, "Professional", "Concept Design", "Transport", "TEAM", "#0E6B3A"),
    ("P11", "DEMO Courtyard School", 2020, 2020, "Undergraduate Academic", "Design", "Educational", "IND", "#2A9D8F"),
    ("P18", "DEMO Canal Promenade", 2021, 2021, "Graduate Academic", "Design Research", "Urban Design", "IND", "#E76F51"),
    ("P20", "DEMO Harbour Museum", 2021, 2022, "Professional", "Concept Design", "Museum", "TEAM", "#264653"),
    ("P27", "DEMO Studio Hall", 2022, 2022, "Undergraduate Academic", "Design", "Educational", "IND", "#8A5A44"),
    ("P34", "DEMO Market Hall", 2023, 2023, "Competition", "Design", "Commercial", "TEAM", "#6D597A"),
    ("P68", "DEMO Daylight Study", 2024, 2025, "Research & Publications", "Research", "Housing", "IND", "#457B9D"),
    ("P70", "DEMO Bus Shelter", 2025, None, "Competition", "Design", "Transport", "TEAM", "#B5838D"),
]
PAPER = "#FAF9F6"
INK = "#1A1A1A"
GREY = "#8A867E"
SPREAD = (840.0, 297.0)
Y0, STEP = 48.0, 15.0          # first row and row spacing on the right page (mm)
X_MARK, X_ID, X_NAME, X_TYPE, X_YEARS, X_PAGE = 432.0, 438.0, 450.0, 610.0, 735.0, 770.0
YEAR0, YEAR1, X_T0, X_T1, Y_T = 2015, 2026, 40.0, 380.0, 60.0


def years(start, end):
    if end is None:
        return f"{start}–now"
    return f"{start}–{end}" if end != start else str(start)


def workbook_rows():
    rows = [HEAD]
    for pid, name, s, e, ctx, work, typ, team, hexc in PROJECTS:
        rows.append([pid, name, str(s), "Present" if e is None else str(e), ctx, "", work, typ, team, "DEMO Organisation",
                     "Pending", "", "DEMO", hexc, "Team" if team == "TEAM" else "Individual"])
    return rows


def _x_year(y):
    return X_T0 + (X_T1 - X_T0) * (y - YEAR0) / (YEAR1 - YEAR0)


def _esc(t):
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build(pages_column):
    """Returns (svg text, [ops of page 1, ops of page 2]) drawn from one set of coordinates."""
    svg = {k: [] for k in ("02 Background", "03 Timeline", "06 Project Context", "07 Strands", "08 Markers",
                           "04 Project Names", "05 Project Typology", "09 Page References")}
    ops = []                                   # spread coordinates; split into two pages at the end

    def text(layer, x, y, t, size_mm, weight=400, fill=INK, anchor="start"):
        svg[layer].append(f'<text x="{x}" y="{y}" font-family="Helvetica Neue" font-size="{size_mm}" font-weight="{weight}" '
                          f'fill="{fill}" text-anchor="{anchor}">{_esc(t)}</text>')
        font = {500: "HelveticaNeue-Medium", 700: "HelveticaNeue-Bold"}.get(weight, "HelveticaNeue")
        ops.append({"op": "text", "x": x, "y": y, "text": t, "font": font, "size_pt": round(size_mm / 0.352778, 3), "fill": fill,
                    "anchor": anchor})

    svg["02 Background"].append(f'<rect x="0" y="0" width="{SPREAD[0]}" height="{SPREAD[1]}" fill="{PAPER}"/>')
    ops.append({"op": "rect", "x": 0, "y": 0, "w": SPREAD[0], "h": SPREAD[1], "fill": PAPER})
    text("03 Timeline", 40, 30, "DEMO PROJECT ATLAS", 6.0, 700)
    text("03 Timeline", 40, 38, "A fictional body of work, for demonstration only", 3.0, 400, GREY)
    svg["03 Timeline"].append(f'<line x1="{X_T0}" y1="{Y_T}" x2="{X_T1}" y2="{Y_T}" stroke="{INK}" stroke-width="0.3"/>')
    ops.append({"op": "path", "d": f"M {X_T0},{Y_T} L {X_T1},{Y_T}", "stroke": INK, "width": 0.3})
    for y in range(YEAR0, YEAR1 + 1):
        text("03 Timeline", round(_x_year(y), 3), Y_T - 3, str(y), 2.2, 400, GREY, "middle")
    # context bars (redrawn above the strands by the overlay)
    for i, (label, colour) in enumerate((("Academic", "#DCD8CF"), ("Professional", "#CFD8DC"), ("Competition", "#E5D3D9"))):
        x, y = 40.0 + i * 115, 250.0
        svg["06 Project Context"].append(f'<rect x="{x}" y="{y}" width="100" height="5" fill="{colour}"/>')
        svg["06 Project Context"].append(f'<line x1="{x}" y1="{y + 7}" x2="{x + 100}" y2="{y + 7}" stroke="{GREY}" stroke-width="0.2"/>')
        ops.append({"op": "rect", "x": x, "y": y, "w": 100, "h": 5, "fill": colour})
        ops.append({"op": "path", "d": f"M {x},{y + 7} L {x + 100},{y + 7}", "stroke": GREY, "width": 0.2})
        text("06 Project Context", x + 2, y + 3.8, label, 2.6)
    text("04 Project Names", X_ID, 34, "Projects", 4.0, 500)
    for i, (pid, name, s, e, ctx, work, typ, team, hexc) in enumerate(PROJECTS):
        row = Y0 + i * STEP
        # strand: from the start year on the timeline to the project's row
        x0 = round(_x_year(s), 3)
        d = f"M {x0},{Y_T} C {x0},{row} {X_MARK - 60},{row} {X_MARK - 2.2},{row}"
        svg["07 Strands"].append(f'<path id="strand-{pid}" d="{d}" fill="none" stroke="{hexc}" stroke-width="0.6"/>')
        ops.append({"op": "path", "d": d, "stroke": hexc, "width": 0.6})
        if team == "TEAM":
            svg["08 Markers"].append(f'<rect id="m-{pid}" x="{X_MARK - 1.5}" y="{row - 1.5}" width="3" height="3" fill="{hexc}"/>')
            ops.append({"op": "rect", "x": X_MARK - 1.5, "y": row - 1.5, "w": 3, "h": 3, "fill": hexc})
        else:
            svg["08 Markers"].append(f'<circle id="m-{pid}" cx="{X_MARK}" cy="{row}" r="1.5" fill="{hexc}"/>')
            ops.append({"op": "circle", "cx": X_MARK, "cy": row, "r": 1.5, "fill": hexc})
        base = row + 0.85
        text("04 Project Names", X_ID, base, pid, 2.2, 400, GREY)
        text("04 Project Names", X_NAME, base, name, 2.4)
        text("05 Project Typology", X_TYPE, base, typ, 2.2, 400, GREY)
        text("03 Timeline", X_YEARS, base, years(s, e), 2.2, 400, GREY)
        if pages_column:
            text("09 Page References", X_PAGE, base, "p. —", 2.2, 400, GREY)
    body = "".join(f'<g id="{k.replace(" ", "_")}">{"".join(v)}</g>' for k, v in svg.items())
    doc = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {SPREAD[0]:g} {SPREAD[1]:g}" '
           f'width="{SPREAD[0]:g}mm" height="{SPREAD[1]:g}mm">{body}</svg>')
    half = SPREAD[0] / 2
    pages = []
    for k in range(2):
        dx = -half * k
        page = []
        for o in ops:
            o = dict(o)
            if o["op"] == "path":
                o["d"] = _shift_path(o["d"], dx)
            elif o["op"] == "circle":
                o["cx"] += dx
            else:
                o["x"] += dx
            page.append(o)
        pages.append({"w_mm": half, "h_mm": SPREAD[1], "ops": page})
    return doc, pages


def make(folder):
    os.makedirs(folder, exist_ok=True)
    wb = os.path.join(folder, "DEMO_Project_Atlas.xlsx")
    with open(wb, "wb") as f:
        f.write(xlsx.write([("Projects", workbook_rows())]))
    out = {"workbook": wb}
    for key, sub, column in (("master", "DEMO_Atlas_Master", True), ("contents", "DEMO_Atlas_Contents", False)):
        d = os.path.join(folder, sub)
        os.makedirs(d, exist_ok=True)
        svg, pages = build(column)
        with open(os.path.join(d, "ProjectAtlas_Final.svg"), "w", encoding="utf-8") as f:
            f.write(svg)
        pftool.overlay(os.path.join(d, "ProjectAtlas_Final_RGB.pdf"), pages)
        out[key] = d
    return out


if __name__ == "__main__":
    print(make(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.getcwd(), "DEMO Atlas")))
