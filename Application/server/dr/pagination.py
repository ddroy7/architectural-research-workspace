"""The one pagination engine of Portfolio Studio. Pure functions, no database.

Input: the portfolio settings and its items in order, each with the number of pages it contributes. Output: every
physical page (index, side, spread, displayed label) and, for every item, its physical and displayed first and last
page and its displayed range ("04–07"). The Atlas, the PDF number overlays, page labels, bookmarks, links and the
InDesign export all read this one result.

Rules
- Physical page 0 is a right-hand page (a book opens on the right). Odd indexes are left pages, even ones right.
- An item with `new_spread` starts on a left page: if the next page would be a right page, an automatic blank page
  is inserted first. The Atlas starts on a new spread by default, so it fills one complete spread.
- Numbering modes per item: "auto" (counted and shown), "hidden" (counted, not shown), "none" (not counted).
  Covers are "none" unless `count_covers` is on (then "hidden"). Automatic blank pages are "hidden" unless
  `number_blank_pages`. Single pages of an item can be hidden with `hide_pages` (indexes inside the item).
- A manual start number on an item restarts the count there; a style or prefix on an item starts a section that
  keeps that style until another item changes it.
- Warnings: a displayed number that appears twice, numbers that go down, a manual number that collides.
- Manual pairing: `start_right` makes a section begin on a right page (an automatic blank page is added if needed);
  `spread_alone` shows every page of a section on its own in the reader spread view and the spread PDF.
"""
import copy

DEFAULTS = {
    "page": {"w_mm": 420.0, "h_mm": 297.0},
    "numbering": {"start": 1, "style": "arabic", "prefix": "", "zeros": 2, "count_covers": True,
                  "number_blank_pages": False,
                  "font": "HelveticaNeue", "size_pt": 8.0, "color": "auto", "opacity": 1.0,
                  "dark": "#1A1A1A", "light": "#FFFFFF", "plate": "auto", "plate_opacity": 0.55, "plate_pad_mm": 1.2,
                  "position": "bottom-outside", "dx_mm": 14.0, "dy_mm": 10.0, "x_mm": None, "y_mm": None,
                  "left": {}, "right": {}},
    "spreads": {"front_alone": True, "back_alone": True, "projects_new_spread": False, "cover_mode": "single",
                "gutter_mm": 0.0, "bleed_mm": 0.0},
    "atlas": {"enabled": True, "template_id": None, "bold": False, "ring": True, "strand": False, "box": True,
              "box_color": "#8A867E", "box_opacity": 0.2, "page_scale": 1.0,
              # selected rows: only the name larger and bold; typology, ID and years at the master's own
              # sizes (None = as the master row), page reference Menlo 6.8 pt
              "selected_pt": {"name": 8.2, "typology": None, "id": None, "years": None, "page": 6.8},
              "selected_weight": "bold", "others_pt": None,
              "page_highlight": False, "dim": False, "dim_strands": False, "dim_amount": 0.65, "toc_text": False},
    "export": {"preset": "print", "target_mb": None, "max_pages": None, "title": "", "author": "", "single": True, "spread": True,
               # compression: CMYK compressed in CMYK ("keep") or left alone ("strict"),
               # drawings kept lossless longer, levels below 150 ppi only when allowed
               "color": "keep", "protect_drawings": True, "allow_below_floor": False},
    "cover_fields": {"name": "", "title": "", "subtitle": "", "years": "", "contact": "", "category": "", "destination": ""},
}
STYLES = ("arabic", "roman_lower", "roman_upper")


def merged(settings):
    """Settings with every default filled in (deep)."""
    out = copy.deepcopy(DEFAULTS)
    for k, v in (settings or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            for kk, vv in v.items():
                if isinstance(vv, dict) and isinstance(out[k].get(kk), dict):
                    out[k][kk].update(vv)
                else:
                    out[k][kk] = vv
        else:
            out[k] = v
    return out


def roman(n):
    vals = [(1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"),
            (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")]
    out = ""
    for v, s in vals:
        while n >= v:
            out += s
            n -= v
    return out


def fmt(number, style="arabic", prefix="", zeros=0):
    if number is None:
        return ""
    if style == "roman_lower":
        core = roman(number)
    elif style == "roman_upper":
        core = roman(number).upper()
    else:
        core = str(number).zfill(int(zeros or 0)) if number >= 0 else str(number)
    return f"{prefix}{core}"


def side(index):
    return "right" if index % 2 == 0 else "left"


def paginate(settings, items):
    """items: [{id, kind, n_pages, options}] in order. Returns {pages, items, spreads, warnings, total}."""
    s = merged(settings)
    nb = s["numbering"]
    pages, ranges, warnings = [], {}, []
    counter = None
    style, prefix, zeros = nb["style"], nb["prefix"], nb["zeros"]
    seen = {}
    last_shown = None

    def add_page(item, k, mode, auto_blank=False):
        nonlocal counter, last_shown
        number = None
        if mode != "none":
            if counter is None:
                counter = int(nb["start"])
            number = counter
            counter += 1
        label = fmt(number, style, prefix, zeros) if mode == "auto" else ""
        p = {"index": len(pages), "side": side(len(pages)), "item_id": item.get("id") if item else None,
             "kind": "blank" if auto_blank else item["kind"], "k": k, "number": number, "label": label,
             "shown": mode == "auto", "counted": mode != "none", "auto_blank": auto_blank,
             "alone": bool(item and (item.get("options") or {}).get("spread_alone")),
             "style": style, "prefix": prefix}
        if number is not None:
            key = (style, prefix, number)
            if key in seen:
                before, before_shown = seen[key]
                if before_shown and p["shown"]:
                    warnings.append({"level": "error", "message": f"Page number {fmt(number, style, prefix, zeros)} is used twice (pages {before + 1} and {p['index'] + 1})", "page": p["index"]})
                else:       # one of the two is counted but not shown (a cover, a hidden page): nothing prints twice
                    warnings.append({"level": "warning", "message": f"Page {p['index'] + 1} and page {before + 1} both count as {fmt(number, style, prefix, zeros)}; "
                                     "only one of them shows it", "page": p["index"]})
            seen[key] = (p["index"], p["shown"])
            if label and last_shown and last_shown[0] == (style, prefix) and number < last_shown[1]:
                warnings.append({"level": "warning", "message": f"Page numbers go down at page {p['index'] + 1} ({label})", "page": p["index"]})
            if label:
                last_shown = ((style, prefix), number)
        pages.append(p)
        return p

    for item in items:
        o = item.get("options") or {}
        kind = item["kind"]
        new_spread = o.get("new_spread")
        if new_spread is None:
            new_spread = kind == "atlas" or (kind == "project" and s["spreads"]["projects_new_spread"])
        if new_spread and pages and side(len(pages)) == "right":
            add_page(None, 0, "auto" if nb["number_blank_pages"] else "hidden", auto_blank=True)
        elif o.get("start_right") and pages and side(len(pages)) == "left":     # manual pairing: begin on a right page
            add_page(None, 0, "auto" if nb["number_blank_pages"] else "hidden", auto_blank=True)
        if o.get("start_number") not in (None, ""):
            n = int(o["start_number"])
            if counter is not None and n < counter:
                warnings.append({"level": "warning", "message": f"Manual start number {n} of item {item.get('id')} is lower than the running count ({counter})", "item": item.get("id")})
            counter = n
        if o.get("style") in STYLES:
            style = o["style"]
        if o.get("prefix") is not None:
            prefix = o["prefix"]
        if o.get("zeros") is not None:
            zeros = o["zeros"]
        default_mode = "none" if kind in ("cover_front", "cover_back") else "auto"
        if kind in ("cover_front", "cover_back") and nb["count_covers"]:
            default_mode = "hidden"
        if kind == "blank":
            default_mode = "auto" if nb["number_blank_pages"] else "hidden"
        mode = o.get("numbering") or default_mode
        hide = set(o.get("hide_pages") or [])
        first = None
        for k in range(int(item.get("n_pages") or 0)):
            p = add_page(item, k, "hidden" if (mode == "auto" and k in hide) else mode)
            first = first if first is not None else p
        if first is None:
            ranges[item.get("id")] = {"physical_start": None, "physical_end": None, "count": 0, "range": "",
                                      "display_start": "", "display_end": ""}
            continue
        own = [p for p in pages[first["index"]:] if p["item_id"] == item.get("id") and not p["auto_blank"]]
        nums = [p for p in own if p["number"] is not None]
        ds = fmt(nums[0]["number"], nums[0]["style"], nums[0]["prefix"], zeros) if nums else ""
        de = fmt(nums[-1]["number"], nums[-1]["style"], nums[-1]["prefix"], zeros) if nums else ""
        ranges[item.get("id")] = {"physical_start": own[0]["index"], "physical_end": own[-1]["index"], "count": len(own),
                                  "display_start": ds, "display_end": de,
                                  "range": "" if not ds else (ds if ds == de else f"{ds}–{de}")}
    spreads = pair(pages, s)
    return {"pages": pages, "items": ranges, "spreads": spreads, "warnings": warnings, "total": len(pages)}


def pair(pages, s):
    """Reader spreads: lists of physical indexes. The front cover and the back cover stand alone when set so."""
    out, i, n = [], 0, len(pages)
    alone_front = s["spreads"]["front_alone"]
    alone_back = s["spreads"]["back_alone"]
    while i < n:
        p = pages[i]
        if (i == 0 and (alone_front or p["side"] == "right")) or (p["kind"] == "cover_back" and alone_back) or p.get("alone"):
            out.append([i])
            i += 1
            continue
        if p["side"] == "right":            # a right page with nothing on its left
            out.append([i])
            i += 1
            continue
        if i + 1 < n and not (pages[i + 1]["kind"] == "cover_back" and alone_back) and not pages[i + 1].get("alone"):
            out.append([i, i + 1])
            i += 2
        else:
            out.append([i])
            i += 1
    return out
