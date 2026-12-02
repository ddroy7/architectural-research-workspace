"""CV & Resume Builder: one HTML document per CV, used by the live preview (iframe) and by the PDF export (WebKit through
tools/cvtool.swift), so what the user sees is what is printed.

The HTML carries its own paginator: blocks (the head, section headings, entries) are placed into fixed paper-size pages.
A heading never ends a page (it travels with its first entry), an entry moves whole to the next page, and an entry with
bullets is split between bullets when it does not fit. Manual page breaks come from the document. The paginator reports
the number of pages, the overflow beyond the page limit and the height of every entry (used to suggest cuts). It never
shrinks type to make things fit.

Four templates: Minimal Academic, Architectural Editorial, Professional Swiss Grid,
ATS-Compatible Single Column. System fonts of macOS only (Helvetica Neue and Menlo are the Portfolio Studio faces).
Ligatures are switched off so extracted text reads 'fi', 'ti' as letters (Word CVs often lose them).
"""
import html
import json
import re

from . import cv

PAGE_MM = {"letter": (215.9, 279.4), "a4": (210.0, 297.0)}
H = html.escape


def _safe_url(u):
    u = (u or "").strip()
    if re.match(r"^(https?://|mailto:)[^\s\"<>]+$", u):
        return u
    return ""


def _link(url, text, as_text=False):
    u = _safe_url(url)
    if not u:
        return H(text)
    shown = text
    if as_text:  # ATS: the address itself is printed, so a reader that drops links still sees it
        shown = re.sub(r"^(https?://(www\.)?|mailto:)", "", u).rstrip("/")
    return f'<a href="{H(u)}">{H(shown)}</a>'


def resolve(it, e):
    """An entry as the document shows it: master data, the linked Atlas record, then this document's own wording."""
    r = dict(e)
    a = e.get("atlas") or None
    if e["section"] == "projects" and a:
        role = {"IND": "Individual", "TEAM": "Team"}.get(a.get("contribution") or "", "")
        if a.get("leadership") and a.get("leadership") not in ("Individual", "Team"):
            role = a["leadership"]
        r["title"] = r["title"] or a.get("name", "")
        r["org"] = r["org"] or a.get("organization", "")
        r["date_text"] = r["date_text"] or cv.atlas_years(a)
        r["meta"] = " · ".join(x for x in [a.get("typology") or a.get("work_type") or "", role, a.get("context") or ""] if x)
    for k, v in (it.get("override") or {}).items():
        if k in ("title", "org", "location", "date_text", "description", "bullets", "url"):
            r[k] = v
    if (it.get("override") or {}).get("hide_description"):
        r["description"] = ""
    if (it.get("override") or {}).get("hide_bullets"):
        r["bullets"] = []
    return r


def _cite(e, s):
    ex = e.get("extra") or {}
    au = H(ex.get("authors") or "")
    me = cv.cite_name() if s.get("bold_name_in_citations") else ""
    if me:
        au = au.replace(H(me), f"<b>{H(me)}</b>")
    year = (e.get("start") or "")[:4]
    parts = []
    if au:
        parts.append(f"{au} ({H(year)})." if year else au)
    parts.append(f"<span class=\"pt\">{H(e['title'])}</span>.")
    if ex.get("venue"):
        parts.append(f"<i>{H(ex['venue'])}</i>.")
    st = ex.get("status_text") or ""
    if st:
        parts.append(H(st) + ".")
    if e.get("url"):
        parts.append(_link(e["url"], re.sub(r"^https?://", "", e["url"]), as_text=True))
    return " ".join(parts)


def _entry_html(e, s, tpl, sec):
    date = cv.date_range(e, s.get("date_style", "month"))
    as_text = tpl == "ats"
    desc = H(e.get("description") or "")
    bullets = "".join(f"<li>{H(b)}</li>" for b in (e.get("bullets") or []))
    bul = f'<ul class="bul">{bullets}</ul>' if bullets else ""
    if sec == "summary":
        return f'<div class="e-sum">{desc}</div>'
    if sec == "publications":
        return f'<div class="e-cite">{_cite(e, s)}</div>'
    if sec == "skills":
        return f'<div class="e-line"><span class="e-k">{H(e["title"])}:</span> {desc}</div>'
    if sec == "languages":
        return f'<div class="e-line"><span class="e-k">{H(e["title"])}</span>{" – " + desc if desc else ""}</div>'
    if sec == "references":
        em = (e.get("extra") or {}).get("email") or ""
        mail = (" · " + _link("mailto:" + em, em, as_text)) if em else ""
        return f'<div class="e-ref"><span class="e-t">{H(e["title"])}</span><div class="e-d">{desc}{mail}</div></div>'
    title = H(e.get("title") or "")
    if e.get("url") and sec not in ("publications",):
        title = _link(e["url"], e.get("title") or "", False)
    org = ", ".join(H(x) for x in [e.get("org") or "", e.get("location") or ""] if x)
    meta = f'<div class="e-meta">{H(e["meta"])}</div>' if e.get("meta") else ""
    head_main = f'<span class="e-t">{title}</span>' + (f'<span class="e-o">{org}</span>' if org else "")
    body = meta + (f'<div class="e-d">{desc}</div>' if desc else "") + bul
    if s.get("date_position") == "left":
        return (f'<div class="e-grid"><div class="e-date">{H(date)}</div><div class="e-main"><div class="e-head">{head_main}</div>{body}</div></div>')
    return (f'<div class="e-head"><div class="e-hm">{head_main}</div><div class="e-date">{H(date)}</div></div>{body}')


def _contact(p, s, tpl):
    as_text = tpl == "ats"
    bits = []
    if p.get("location"):
        bits.append(H(p["location"]))
    if p.get("phone"):
        bits.append(_link("tel:" + re.sub(r"[^\d+]", "", p["phone"]), p["phone"]) if False else H(p["phone"]))
    if p.get("email"):
        bits.append(_link("mailto:" + p["email"], p["email"]))
    if s.get("show_links", True):
        for l in p.get("links") or []:
            if l.get("show") and _safe_url(l.get("url")):
                bits.append(_link(l["url"], l.get("label") or l["url"], as_text))
    return bits


def _name(p, s):
    n = p.get("name") or ""
    if s.get("name_style") == "name_preferred" and p.get("preferred_name"):
        n += f" ({p['preferred_name']})"
    return n


def build(doc, data, mode="print", title=None):
    """Returns the HTML text of a CV document. `data` = {"profile": ..., "entries": {id: entry}} (live or frozen)."""
    s = doc["settings"]
    tpl = s.get("template", "academic")
    p = data["profile"]
    W, Hh = PAGE_MM[s.get("page", "letter")]
    m = s.get("margins") or {}
    side_secs = set(s.get("side_sections") or []) if tpl == "editorial" else set()
    sidebar = bool(side_secs)
    heads = s.get("headings") or {}
    blocks = []

    # ---- head
    name = _name(p, s)
    sub = s.get("headline") or ""
    contact = _contact(p, s, tpl)
    if sidebar:
        blocks.append(("top", "", f'<div class="blk hd" data-flow="top"><div class="nm">{H(name)}</div>{f"<div class=sb>{H(sub)}</div>" if sub else ""}</div>'))
        blocks.append(("side", "", '<div class="blk ct" data-flow="side">' + "".join(f"<div>{c}</div>" for c in contact) + "</div>"))
    else:
        sep = '<span class="sep"> | </span>'
        blocks.append(("main", "", f'<div class="blk hd" data-flow="main"><div class="nm">{H(name)}</div>'
                       + (f'<div class="sb">{H(sub)}</div>' if sub else "")
                       + (f'<div class="ct">{sep.join(contact)}</div>' if contact and s.get("contact_line", True) else "") + "</div>"))

    # ---- sections
    shown = 0
    for sec in doc["content"].get("sections", []):
        if not sec.get("visible", True):
            continue
        items = [(it, data["entries"].get(str(it["id"]))) for it in sec.get("entries", []) if it.get("include", True)]
        items = [(it, e) for it, e in items if e]
        if not items:
            continue
        key = sec["key"]
        flow = "side" if key in side_secs else "main"
        label = sec.get("heading") or heads.get(key) or cv.SECTION_LABEL[key]
        brk = ' data-brk="1"' if sec.get("break_before") else ""
        blocks.append((flow, key, f'<div class="blk sh" data-flow="{flow}" data-keep="next" data-sec="{key}"{brk}><span>{H(label)}</span></div>'))
        for it, e in items:
            r = resolve(it, e)
            ebrk = ' data-brk="1"' if it.get("break_before") else ""
            cls = "ent" + (" split" if r.get("bullets") else "")
            blocks.append((flow, key, f'<div class="blk {cls} s-{key}" data-flow="{flow}" data-entry="{e["id"]}" data-sec="{key}"{ebrk}>'
                                      f'{_entry_html(r, s, tpl, key)}</div>'))
            shown += 1

    css = _css(s, tpl, W, Hh, m, sidebar)
    report_seed = {"max_pages": s.get("max_pages"), "page": s.get("page"), "template": tpl, "entries": shown}
    later = s.get("header", {}).get("later_pages", True)
    head_text = s.get("header", {}).get("text") or (name + (" · Curriculum Vitae" if doc.get("kind") in ("academic",) else ""))
    foot_text = s.get("footer", {}).get("text") or ""
    pn = bool(s.get("footer", {}).get("page_numbers"))
    src = "\n".join(b[2] for b in blocks)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{H(title or doc.get('name') or 'CV')}</title>
<style>{css}</style></head>
<body class="t-{tpl} m-{mode}">
<div id="flow-src">{src}</div>
<div id="pages"></div>
<template id="pg"><div class="cv-page"><div class="pg-head"></div><div class="pg-body"><div class="pg-top"></div><div class="pg-cols">{'<div class="col side"></div>' if sidebar else ''}<div class="col main"></div></div></div><div class="pg-foot"><span class="ft"></span><span class="pn"></span></div></div></template>
<script>window.__cvSeed = {json.dumps(report_seed)}; window.__cvOpt = {json.dumps({"later_head": later, "head_text": head_text, "foot_text": foot_text, "page_numbers": pn, "mode": mode})};</script>
<script>{PAGINATOR}</script>
</body></html>"""


def _css(s, tpl, W, Hh, m, sidebar):
    fb, fh, fm = s.get("font_body", "Helvetica Neue"), s.get("font_head", "Helvetica Neue"), s.get("font_mono", "Menlo")
    sb, ss, sh, sn = s.get("size_body", 10), s.get("size_small", 8.5), s.get("size_head", 10), s.get("size_name", 22)
    lead = s.get("leading", 1.32)
    sg, eg = s.get("section_gap", 6), s.get("entry_gap", 2.6)
    accent = s.get("accent") or "#202020"
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
        accent = "#202020"
    top, right, bottom, left = (m.get(k, 18) for k in ("top", "right", "bottom", "left"))

    def fam(f):
        f = re.sub(r"[^A-Za-z0-9 \-]", "", f or "")
        return f'"{f}"'
    base = f"""
@page {{ size: {W}mm {Hh}mm; margin: 0; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; }}
body {{ font-family: {fam(fb)}, "Helvetica Neue", Helvetica, Arial, sans-serif; font-size: {sb}pt; line-height: {lead}; color: #1a1a1a;
  font-variant-ligatures: none; font-feature-settings: "liga" 0, "clig" 0; -webkit-font-smoothing: antialiased; text-rendering: geometricPrecision; }}
a {{ color: inherit; text-decoration: none; }}
#flow-src {{ position: absolute; left: -10000px; top: 0; width: {W - left - right}mm; }}
.cv-page {{ width: {W}mm; height: {Hh}mm; position: relative; overflow: hidden; background: #fff; page-break-after: always; break-after: page; }}
.pg-body {{ position: absolute; left: {left}mm; right: {right}mm; top: {top}mm; bottom: {bottom}mm; display: flex; flex-direction: column; }}
.pg-cols {{ flex: 1; min-height: 0; display: flex; gap: 7mm; }}
.col {{ min-height: 0; height: 100%; overflow: hidden; }}
.col.main {{ flex: 1; min-width: 0; }}
.col.side {{ width: 31%; flex: none; }}
.pg-head {{ position: absolute; left: {left}mm; right: {right}mm; top: {max(top / 2 - 2, 5)}mm; font-size: {ss - 0.5}pt; color: #777; display: none; }}
.pg-foot {{ position: absolute; left: {left}mm; right: {right}mm; bottom: {max(bottom / 2 - 3, 4)}mm; font-size: {ss - 0.5}pt; color: #777; display: flex; justify-content: space-between; }}
.blk {{ break-inside: avoid; }}
.col > .blk:last-child {{ margin-bottom: 0; }}
.hd .nm {{ font-family: {fam(fh)}; font-size: {sn}pt; line-height: 1.05; }}
.hd .sb {{ margin-top: 1.2mm; }}
.hd .ct {{ margin-top: 1.6mm; font-size: {ss + 0.3}pt; }}
.hd {{ padding-bottom: 3mm; }}
.sh {{ font-family: {fam(fh)}; margin-top: {sg}mm; margin-bottom: 1.6mm; }}
.ent {{ margin-bottom: {eg}mm; }}
.e-head {{ display: flex; justify-content: space-between; gap: 4mm; align-items: baseline; }}
.e-hm {{ min-width: 0; }}
.e-t {{ font-weight: 600; }}
.e-o::before {{ content: ", "; }}
.e-date {{ white-space: nowrap; font-size: {ss}pt; color: #444; }}
.e-grid {{ display: grid; grid-template-columns: 27mm 1fr; column-gap: 3mm; }}
.e-grid .e-date {{ white-space: normal; padding-top: 0.25mm; }}
.e-meta {{ font-size: {ss}pt; color: #555; }}
.e-d {{ margin-top: 0.3mm; }}
.bul {{ margin: 0.6mm 0 0 0; padding-left: 3.6mm; list-style: none; }}
.bul li {{ margin: 0.25mm 0 0 0; position: relative; }}
.bul li::before {{ content: "\2022"; position: absolute; left: -3.2mm; font-family: "Helvetica Neue", Helvetica, Arial, sans-serif; }}
.e-grid .e-head {{ display: block; }}
.e-cite {{ padding-left: 6mm; text-indent: -6mm; }}
.e-cite .pt {{ }}
.e-k {{ font-weight: 600; }}
.e-line {{ }}
.s-skills.ent, .s-languages.ent {{ margin-bottom: {eg * 0.45}mm; }}
.cont {{ margin-top: -{eg * 0.6}mm; }}
.m-screen {{ background: #e7e6e1; padding: 14px 0; }}
.m-screen #pages {{ display: flex; flex-direction: column; align-items: center; gap: 14px; }}
.m-screen .cv-page {{ box-shadow: 0 0 0 0.5px #c9c8c2, 0 2px 8px rgba(0,0,0,.08); }}
.m-screen .blk[data-entry]:hover {{ outline: 1px dashed #a65f46; outline-offset: 1mm; cursor: pointer; }}
.m-screen .blk.sel {{ outline: 1.2px solid #a65f46; outline-offset: 1mm; }}
.m-screen .over {{ background: repeating-linear-gradient(135deg, rgba(166,95,70,.07) 0 6px, transparent 6px 12px); }}
.limit-line {{ position: absolute; left: 0; right: 0; bottom: 0; border-bottom: 2px solid #a65f46; }}
@media print {{ .m-screen {{ background: none; padding: 0; }} .m-screen .cv-page {{ box-shadow: none; }} }}
"""
    if tpl == "academic":
        t = f"""
.t-academic .hd {{ text-align: left; border-bottom: 0.4pt solid #1a1a1a; padding-bottom: 2.6mm; }}
.t-academic .hd .nm {{ font-family: {fam(fb)}; font-weight: 400; letter-spacing: 0.01em; }}
.t-academic .hd .sb {{ font-style: italic; }}
.t-academic .sh {{ font-size: {sh * 0.82}pt; text-transform: uppercase; letter-spacing: 0.14em; font-weight: 500; color: {accent};
  border-bottom: 0.4pt solid #bdbdb7; padding-bottom: 0.9mm; }}
.t-academic .e-t {{ font-weight: 600; }}
.t-academic .e-date {{ font-family: {fam(fh)}; color: #555; }}
.t-academic .pg-head {{ display: block; }}
"""
    elif tpl == "editorial":
        t = f"""
.t-editorial {{ color: #1d1d1b; }}
.t-editorial .hd {{ border-bottom: 0.5pt solid #1d1d1b; padding-bottom: 3mm; margin-bottom: 3mm; }}
.t-editorial .hd .nm {{ font-weight: 300; letter-spacing: -0.01em; }}
.t-editorial .hd .sb {{ font-family: {fam(fm)}; font-size: {ss - 0.4}pt; text-transform: uppercase; letter-spacing: 0.12em; color: #666; }}
.t-editorial .ct {{ font-size: {ss}pt; line-height: 1.5; padding-bottom: 1mm; }}
.t-editorial .ct div {{ overflow-wrap: anywhere; }}
.t-editorial .sh {{ font-family: {fam(fm)}; font-size: {max(sh * 0.74, 6.2)}pt; text-transform: uppercase; letter-spacing: 0.16em; color: #1d1d1b;
  border-top: 0.5pt solid #1d1d1b; padding-top: 1.1mm; margin-top: {sg * 0.9}mm; }}
.t-editorial .col.side .sh:first-of-type {{ margin-top: 0; }}
.t-editorial .e-date {{ font-family: {fam(fm)}; font-size: {ss - 0.6}pt; color: #6b6b66; }}
.t-editorial .e-t {{ font-weight: 500; }}
.t-editorial .col.side {{ font-size: {ss + 0.2}pt; }}
.t-editorial .col.side .e-head {{ display: block; }}
.t-editorial .col.side .e-o {{ display: block; }}
.t-editorial .col.side .e-o::before {{ content: ""; }}
.t-editorial .col.side .e-date {{ display: block; }}
.t-editorial .pg-head {{ display: block; font-family: {fam(fm)}; }}
.t-editorial .pg-foot {{ font-family: {fam(fm)}; }}
"""
    elif tpl == "swiss":
        t = f"""
.t-swiss .hd {{ display: grid; grid-template-columns: 24% 1fr; column-gap: 0; padding-bottom: 4mm; }}
.t-swiss .hd .nm {{ grid-column: 1 / 3; font-weight: 700; letter-spacing: -0.015em; }}
.t-swiss .hd .sb {{ grid-column: 2; margin-top: 2mm; }}
.t-swiss .hd .ct {{ grid-column: 2; }}
.t-swiss .sh {{ height: 0; position: relative; border-top: 0.5pt solid #1a1a1a; margin-bottom: 0; }}
.t-swiss .sh span {{ position: absolute; left: 0; top: 1.4mm; width: 22%; font-size: {sh * 0.86}pt; font-weight: 700; line-height: 1.2; }}
.t-swiss .ent {{ margin-left: 24%; }}
.t-swiss .sh + .ent {{ padding-top: 1.4mm; }}
.t-swiss .e-date {{ font-family: {fam(fm)}; font-size: {ss - 0.6}pt; color: #555; }}
.t-swiss .e-t {{ font-weight: 700; }}
.t-swiss .pg-head {{ display: block; }}
"""
    else:  # ats
        t = f"""
.t-ats .hd .nm {{ font-weight: 700; }}
.t-ats .hd .ct .sep {{ color: #777; }}
.t-ats .sh {{ font-size: {sh}pt; font-weight: 700; text-transform: uppercase; border-bottom: 0.6pt solid #1a1a1a; padding-bottom: 0.6mm; }}
.t-ats .e-t {{ font-weight: 700; }}
.t-ats .e-date {{ color: #1a1a1a; font-size: {sb}pt; }}
.t-ats a {{ text-decoration: none; }}
"""
    return base + t


# The paginator runs in the browser preview and inside WebKit for the PDF. Lengths are measured in CSS pixels.
PAGINATOR = r"""
(function () {
  var PX_MM = 96 / 25.4;
  var opt = window.__cvOpt || {};
  var seed = window.__cvSeed || {};
  var pagesEl = document.getElementById('pages');
  var tpl = document.getElementById('pg');
  var pages = [];
  var tooTall = [];
  function newPage() {
    var node = tpl.content.firstElementChild.cloneNode(true);
    pagesEl.appendChild(node);
    var pg = { el: node, top: node.querySelector('.pg-top'), main: node.querySelector('.col.main'), side: node.querySelector('.col.side') };
    pages.push(pg);
    if (pages.length > 1 && opt.later_head) {
      var h = node.querySelector('.pg-head');
      h.textContent = opt.head_text || '';
      h.style.display = 'block';
      var body = node.querySelector('.pg-body');
      body.style.top = (parseFloat(getComputedStyle(body).top) + 3 * PX_MM) + 'px';
    } else {
      node.querySelector('.pg-head').style.display = 'none';
    }
    return pg;
  }
  function col(i, flow) { while (pages.length <= i) newPage(); return flow === 'side' ? pages[i].side : pages[i].main; }
  function over(c) { return c.scrollHeight - c.clientHeight > 0.5; }
  function splitInto(b, c) {
    // move trailing bullets of b into a continuation block until c fits; at least one bullet stays and one moves
    var ul = b.querySelector('ul.bul');
    if (!ul || ul.children.length < 2) return null;
    var cont = b.cloneNode(false);
    cont.classList.add('cont');
    cont.removeAttribute('data-brk');
    var cul = document.createElement('ul');
    cul.className = 'bul';
    cont.appendChild(cul);
    while (over(c) && ul.children.length > 1) cul.insertBefore(ul.lastElementChild, cul.firstChild);
    if (over(c) || !cul.children.length) {          // could not make it fit: undo
      while (cul.children.length) ul.appendChild(cul.firstElementChild);
      return null;
    }
    return cont;
  }
  function place(blocks, flow) {
    var pi = 0;
    for (var i = 0; i < blocks.length; i++) {
      var b = blocks[i];
      var c = col(pi, flow);
      if (b.getAttribute('data-brk') === '1' && c.children.length) { pi++; c = col(pi, flow); }
      c.appendChild(b);
      if (!over(c)) continue;
      var cont = b.classList.contains('split') ? splitInto(b, c) : null;
      if (cont) { blocks.splice(i + 1, 0, cont); continue; }
      var moving = [b], prev = b.previousElementSibling;
      while (prev && prev.getAttribute('data-keep') === 'next') { moving.unshift(prev); prev = prev.previousElementSibling; }
      if (moving.length === c.children.length) { tooTall.push(b); b.classList.add('over'); continue; }
      pi++;
      var nc = col(pi, flow);
      moving.forEach(function (m) { nc.appendChild(m); });
      if (over(nc)) {
        var cont2 = b.classList.contains('split') ? splitInto(b, nc) : null;
        if (cont2) blocks.splice(i + 1, 0, cont2); else { tooTall.push(b); b.classList.add('over'); }
      }
    }
  }
  function run() {
    var src = Array.prototype.slice.call(document.querySelectorAll('#flow-src > .blk'));
    var flows = { top: [], side: [], main: [] };
    src.forEach(function (b) { (flows[b.getAttribute('data-flow')] || flows.main).push(b); });
    newPage();
    flows.top.forEach(function (b) { pages[0].top.appendChild(b); });
    place(flows.side, 'side');
    place(flows.main, 'main');
    var n = pages.length;
    pages.forEach(function (p, i) {
      var pn = p.el.querySelector('.pn'), ft = p.el.querySelector('.ft');
      if (opt.page_numbers) pn.textContent = 'Page ' + (i + 1) + ' of ' + n;
      if (opt.foot_text) ft.textContent = opt.foot_text;
    });
    // report
    var maxp = seed.max_pages || null;
    var blocks = [];
    pages.forEach(function (p, i) {
      Array.prototype.slice.call(p.el.querySelectorAll('.blk[data-entry]')).forEach(function (b) {
        blocks.push({ id: +b.getAttribute('data-entry'), page: i + 1, h_mm: +(b.offsetHeight / PX_MM).toFixed(1), cont: b.classList.contains('cont'), sec: b.getAttribute('data-sec') });
      });
    });
    var overflow_mm = 0, fill = [];
    pages.forEach(function (p, i) {
      ['main', 'side'].forEach(function (f) {
        var c = p[f]; if (!c) return;
        var last = c.lastElementChild, used = 0;
        if (last) used = (last.offsetTop + last.offsetHeight - c.offsetTop) / PX_MM;
        fill.push({ page: i + 1, flow: f, used_mm: +used.toFixed(1), height_mm: +(c.clientHeight / PX_MM).toFixed(1) });
        if (maxp && i + 1 > maxp) overflow_mm = Math.max(overflow_mm, 0) + (f === 'main' ? used : 0);
      });
    });
    if (maxp && pages.length > maxp && opt.mode === 'screen') {
      var lim = document.createElement('div'); lim.className = 'limit-line'; pages[maxp - 1].el.appendChild(lim);
      for (var k = maxp; k < pages.length; k++) pages[k].el.classList.add('over');
    }
    var report = { pages: n, max_pages: maxp, over_limit: !!(maxp && n > maxp), overflow_mm: +overflow_mm.toFixed(1),
      too_tall: tooTall.map(function (b) { return +b.getAttribute('data-entry') || 0; }), blocks: blocks, fill: fill,
      page_mm: [pagesEl.firstElementChild.offsetWidth / PX_MM, pagesEl.firstElementChild.offsetHeight / PX_MM].map(function (x) { return +x.toFixed(1); }),
      entries: seed.entries };
    window.__cvReport = report;
    window.__cvReady = true;
    try { parent.postMessage({ type: 'cv-report', report: report }, '*'); } catch (e) {}
  }
  if (opt.mode === 'screen') {
    document.addEventListener('click', function (ev) {
      var b = ev.target.closest && ev.target.closest('.blk[data-entry]');
      if (ev.target.closest && ev.target.closest('a')) ev.preventDefault();
      if (b) { try { parent.postMessage({ type: 'cv-select', id: +b.getAttribute('data-entry') }, '*'); } catch (e) {} }
    });
    window.addEventListener('message', function (ev) {
      var d = ev.data || {};
      if (d.type === 'cv-zoom') document.body.style.zoom = d.zoom;
      if (d.type === 'cv-sel') {
        Array.prototype.slice.call(document.querySelectorAll('.blk.sel')).forEach(function (b) { b.classList.remove('sel'); });
        Array.prototype.slice.call(document.querySelectorAll('.blk[data-entry="' + d.id + '"]')).forEach(function (b, i) { b.classList.add('sel'); if (!i && d.scroll) b.scrollIntoView({ block: 'center' }); });
      }
    });
  }
  var go = function () { try { run(); } catch (e) { window.__cvReport = { error: String(e) }; window.__cvReady = true; } };
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(go); else go();
})();
"""
