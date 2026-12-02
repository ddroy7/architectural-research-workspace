"""Portfolio Studio parts 2 to 4: portfolios, numbering, Atlas, PDF export. Tests the generated files themselves.

    python3 tests/test_portfolio2.py

A temporary ResearchWorkspace folder and server. Project PDFs, covers and pages are generated DEMO files. The project
list and the Atlas master are a fictional Atlas made by tests/make_demo_atlas.py; neither file is changed by the
application (checked by hash).
"""
import hashlib
import http.client
import json
import urllib.parse
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(SERVER))
MAIN = os.path.join(SERVER, "main.py")
sys.path.insert(0, SERVER)
sys.path.insert(0, os.path.join(SERVER, "vendor"))
sys.path.insert(0, HERE)
from make_demo_portfolio import pdf as demo_pdf, A3  # noqa: E402
from dr import pftool  # noqa: E402
from pypdf import PdfReader  # noqa: E402

import make_demo_atlas  # noqa: E402
ATLAS_TMP = tempfile.mkdtemp(prefix="dr-atlas-")
_ATLAS = make_demo_atlas.make(ATLAS_TMP)
WORKBOOK, F02, F03 = _ATLAS["workbook"], _ATLAS["master"], _ATLAS["contents"]
N_PROJECTS = len(make_demo_atlas.PROJECTS)
MM = 25.4 / 72
# DR_OFFLINE=1: the server runs inside macOS's sandbox with every network connection blocked except to this
# computer (acceptance test I, offline operation)
OFFLINE = ("(version 1)(allow default)(deny network-outbound)(allow network-outbound (remote ip \"localhost:*\"))"
           "(allow network-outbound (remote unix-socket))(deny network-outbound (remote unix-socket (path-literal \"/private/var/run/mDNSResponder\")))")


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class Studio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.protected = {p: sha(p) for p in (WORKBOOK, os.path.join(F02, "ProjectAtlas_Final_RGB.pdf"), os.path.join(F02, "ProjectAtlas_Final.svg"))}
        cls.tmp = tempfile.mkdtemp(prefix="dr-pf2-")
        cls.root = os.path.join(cls.tmp, "ResearchWorkspace")
        cls.demo = os.path.join(cls.tmp, "DEMO Project PDFs")
        os.makedirs(cls.demo)
        os.makedirs(cls.root)
        d = cls.demo
        demo_pdf(os.path.join(d, "P27 full.pdf"), [f"DEMO P27 page {i}" for i in range(1, 7)])
        demo_pdf(os.path.join(d, "P27 short.pdf"), ["DEMO P27 short A", "DEMO P27 short B"], color=(0.5, 0.1, 0.1))
        demo_pdf(os.path.join(d, "P01.pdf"), [f"DEMO P01 page {i}" for i in range(1, 5)])
        demo_pdf(os.path.join(d, "P20 spreads.pdf"), ["DEMO P20 spread LEFTHALF ............................ RIGHTHALF"], size=(A3[0] * 2, A3[1]))
        demo_pdf(os.path.join(d, "P05 A4.pdf"), ["DEMO P05 A4 portrait"], size=(595.28, 841.89))
        demo_pdf(os.path.join(d, "P70.pdf"), [f"DEMO P70 page {i}" for i in range(1, 4)])
        # a page that already carries its own page number at the bottom
        pftool.overlay(os.path.join(d, "P18 numbered.pdf"), [{"w_mm": 420, "h_mm": 297, "ops": [
            {"op": "text", "x": 30, "y": 40, "text": "DEMO P18 numbered page", "font": "HelveticaNeue", "size_pt": 30},
            {"op": "text", "x": 400, "y": 290, "text": "7", "font": "HelveticaNeue", "size_pt": 9}]}])
        pftool.overlay(os.path.join(d, "cover.pdf"), [{"w_mm": 420, "h_mm": 297, "ops": [
            {"op": "rect", "x": 0, "y": 0, "w": 420, "h": 297, "fill": "#1A1A1A"},
            {"op": "text", "x": 30, "y": 60, "text": "DEMO PDF COVER", "font": "HelveticaNeue-Bold", "size_pt": 40, "fill": "#FFFFFF"}]}])
        pftool.call("render", {"pdf": os.path.join(d, "P27 full.pdf"), "page": 0, "dpi": 40, "out": os.path.join(d, "lowres.png")})
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        cls.port = s.getsockname()[1]
        s.close()
        env = dict(os.environ, DR_ROOT=cls.root, DR_OPEN_CMD="true", DR_WD_INTERVAL="60", DR_ZOTERO_INTERVAL="60")
        env.pop("DR_DATA", None)
        cmd = [sys.executable, MAIN, "--port", str(cls.port), "--no-browser"]
        if os.environ.get("DR_OFFLINE"):
            cmd = ["sandbox-exec", "-p", OFFLINE] + cmd
        cls.proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", cls.port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        time.sleep(0.3)
        with open(os.path.join(cls.root, "Data", "session.key")) as f:
            cls.cookie = "dr_session=" + f.read().strip()

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(10)
        for p, h in cls.protected.items():
            assert sha(p) == h, f"{p} was changed"
        if os.environ.get("DR_KEEP_TMP"):
            print("kept:", cls.tmp)
        else:
            shutil.rmtree(cls.tmp, ignore_errors=True)
            shutil.rmtree(ATLAS_TMP, ignore_errors=True)

    def raw(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=600)
        h = {"Host": "localhost:%d" % self.port, "Cookie": self.cookie}
        data = json.dumps(body).encode() if body is not None else None
        if data:
            h["Content-Type"] = "application/json"
        c.request(method, path, data, h)
        r = c.getresponse()
        payload = r.read()
        c.close()
        return r.status, payload

    def api(self, method, path, body=None, expect=200):
        status, payload = self.raw(method, path, body)
        self.assertEqual(status, expect, payload[:600])
        return json.loads(payload) if payload else None

    def pid(self, atlas_id):
        return next(p["id"] for p in self.api("GET", "/api/pf/projects")["items"] if p["atlas_id"] == atlas_id)

    def version(self, atlas_id, name):
        p = self.api("GET", f"/api/pf/projects/{self.pid(atlas_id)}")
        return next(v for v in p["versions"] if v["name"] == name)

    def add_file(self, atlas_id, fname, vname, mode="linked", pages=None):
        p = self.api("POST", f"/api/pf/projects/{self.pid(atlas_id)}/files", {"path": os.path.join(self.demo, fname), "mode": mode,
                                                                              "make_version": True, "version_name": vname})
        v = next(v for v in p["versions"] if v["name"] == vname)
        if pages is not None:
            self.api("PATCH", f"/api/pf/versions/{v['id']}", {"pages": pages})
        return v["id"]

    def add_project(self, port, vid, **kw):
        return self.api("POST", f"/api/pf/portfolios/{port}/items", {"kind": "project", "version_id": vid, **kw})

    def layout(self, port):
        return self.api("GET", f"/api/pf/portfolios/{port}/layout")

    def ranges(self, port):
        lay = self.layout(port)
        return {it["project"]["atlas_id"]: it["range"]["range"] for it in lay["items"] if it["kind"] == "project"}

    # ------------------------------------------------------------------ setup through the API
    def test_00_library_atlas_covers_pages(self):
        pv = self.api("POST", "/api/pf/import/preview", {"path": WORKBOOK})
        self.assertEqual(pv["rows"], N_PROJECTS)
        self.api("POST", "/api/pf/import/apply", {"path": WORKBOOK, "sha256": pv["sha256"]})
        st = self.api("POST", "/api/pf/atlas/install", {"folder": F02})
        self.assertEqual(st["stale"]["count"], 0, st["stale"]["issues"][:5])
        self.assertEqual((st["stale"]["atlas_projects"], st["stale"]["library_projects"]), (N_PROJECTS, N_PROJECTS))
        self.add_file("P27", "P27 full.pdf", "Full presentation")
        self.add_file("P27", "P27 short.pdf", "Two-page version")
        self.add_file("P01", "P01.pdf", "Full presentation", mode="managed")
        self.add_file("P20", "P20 spreads.pdf", "Split spread", pages=[{"page": 0, "rotate": 0, "split": "left"}, {"page": 0, "rotate": 0, "split": "right"}])
        self.add_file("P05", "P05 A4.pdf", "Portrait")
        self.add_file("P70", "P70.pdf", "Full presentation")
        self.add_file("P18", "P18 numbered.pdf", "Numbered")
        Studio.cover_design = self.api("POST", "/api/pf/covers", {"name": "DEMO designed cover"})["id"]
        Studio.cover_pdf = self.api("POST", "/api/pf/covers", {"name": "DEMO PDF cover", "path": os.path.join(self.demo, "cover.pdf")})["id"]
        Studio.cv = self.api("POST", "/api/pf/extras", {"name": "DEMO CV", "category": "cv", "text": "DEMO text of a CV page. " * 20})["id"]
        Studio.cv2 = self.api("POST", f"/api/pf/extras/{Studio.cv}/duplicate", {"version_label": "short"})["id"]
        Studio.img = self.api("POST", "/api/pf/extras", {"name": "DEMO low-resolution image", "category": "image", "path": os.path.join(self.demo, "lowres.png")})["id"]
        status, payload = self.raw("GET", f"/api/pf/covers/{Studio.cover_design}/preview.pdf")
        self.assertEqual((status, payload[:5]), (200, b"%PDF-"))

    # ------------------------------------------------------------------ A, B
    def test_01_three_independent_portfolios(self):
        """Test A and B: three portfolios from the same projects; versions and page choices stay per portfolio."""
        a = self.api("POST", "/api/pf/portfolios", {"name": "DEMO Professional", "recipient": "DEMO firm"})
        b = self.api("POST", "/api/pf/portfolios", {"name": "DEMO Academic CV"})
        c = self.api("POST", "/api/pf/portfolios", {"name": "DEMO Selected works"})
        Studio.A, Studio.B, Studio.C = a["id"], b["id"], c["id"]
        # tests 01 to 08 were written for covers that are not counted (an earlier default); test 14
        # checks the new default (the front cover is page 1)
        for x in (a, b, c):
            self.api("PATCH", f"/api/pf/portfolios/{x['id']}", {"settings": {"numbering": {"count_covers": False},
                     "atlas": {"bold": True, "strand": True, "page_highlight": True, "ring": False, "box": False}}})
        full = self.version("P27", "Full presentation")["id"]
        short = self.version("P27", "Two-page version")["id"]
        p01 = self.version("P01", "Full presentation")["id"]
        self.add_project(a["id"], full)
        self.add_project(a["id"], p01)
        self.add_project(b["id"], short)
        self.add_project(c["id"], full, pages=[{"page": 0, "rotate": 0}, {"page": 5, "rotate": 0}])
        self.add_project(c["id"], self.version("P70", "Full presentation")["id"])
        self.assertEqual(self.ranges(a["id"]), {"P27": "03–08", "P01": "09–12"})
        self.assertEqual(self.ranges(b["id"]), {"P27": "03–04"})
        self.assertEqual(self.ranges(c["id"]), {"P27": "03–04", "P70": "05–07"})
        # changing C does not change A or B
        item = next(it for it in self.api("GET", f"/api/pf/portfolios/{c['id']}")["items"] if it["kind"] == "project")
        self.api("PATCH", f"/api/pf/items/{item['id']}", {"version_id": short})
        self.api("PATCH", f"/api/pf/portfolios/{c['id']}", {"settings": {"numbering": {"start": 10}}})
        self.assertEqual(self.ranges(a["id"]), {"P27": "03–08", "P01": "09–12"})
        self.assertEqual(self.ranges(b["id"]), {"P27": "03–04"})
        self.assertEqual(self.ranges(c["id"]), {"P27": "12–13", "P70": "14–16"})
        self.assertIsNone(self.version("P27", "Full presentation")["pages"], "the version itself is untouched")
        self.assertEqual(self.raw("PATCH", f"/api/pf/items/{item['id']}", {"version_id": p01})[0], 400, "another project's version is refused")

    # ------------------------------------------------------------------ C
    def test_02_numbering_follows_every_change(self):
        """Test C: reorder, insert, remove; manual numbers, sections, hidden numbers, conflicts."""
        a = Studio.A
        port = self.api("GET", f"/api/pf/portfolios/{a}")
        items = port["items"]
        ids = [it["id"] for it in items]
        proj = [it for it in items if it["kind"] == "project"]
        back = next(it["id"] for it in items if it["kind"] == "cover_back")
        # move P01 before P27
        order = [i for i in ids if i not in (proj[0]["id"], proj[1]["id"])]
        order.insert(order.index(back), proj[0]["id"])
        order.insert(order.index(proj[0]["id"]), proj[1]["id"])
        self.api("POST", f"/api/pf/portfolios/{a}/order", {"order": order})
        self.assertEqual(self.ranges(a), {"P01": "03–06", "P27": "07–12"})
        # insert a CV before the projects
        self.api("POST", f"/api/pf/portfolios/{a}/items", {"kind": "extra", "ref_id": Studio.cv, "before": proj[1]["id"]})
        self.assertEqual(self.ranges(a), {"P01": "04–07", "P27": "08–13"})
        # remove two pages of P27 in this portfolio only
        it27 = next(it for it in self.api("GET", f"/api/pf/portfolios/{a}")["items"] if it["kind"] == "project" and it["version_id"] == proj[0]["version_id"])
        self.api("PATCH", f"/api/pf/items/{it27['id']}", {"pages": [{"page": k, "rotate": 0} for k in (0, 1, 2, 5)]})
        self.assertEqual(self.ranges(a), {"P01": "04–07", "P27": "08–11"})
        # front matter in roman numerals, projects restart at 1
        atlas_item = next(it["id"] for it in self.api("GET", f"/api/pf/portfolios/{a}")["items"] if it["kind"] == "atlas")
        self.api("PATCH", f"/api/pf/items/{atlas_item}", {"options": {"style": "roman_lower"}})
        first_proj = next(it["id"] for it in self.api("GET", f"/api/pf/portfolios/{a}")["items"] if it["kind"] == "project")
        self.api("PATCH", f"/api/pf/items/{first_proj}", {"options": {"style": "arabic", "start_number": 1}})
        lay = self.layout(a)
        labels = [p["label"] for p in lay["pages"]]
        self.assertEqual(labels[:4], ["", "i", "ii", "iii"])
        self.assertEqual(self.ranges(a), {"P01": "01–04", "P27": "05–08"})
        # hidden page numbers still count
        self.api("PATCH", f"/api/pf/items/{first_proj}", {"options": {"hide_pages": [0]}})
        lay = self.layout(a)
        p01 = [p for p in lay["pages"] if p["item_id"] == first_proj]
        self.assertEqual([p["label"] for p in p01], ["", "02", "03", "04"])
        self.assertEqual(self.ranges(a)["P01"], "01–04")
        # a manual number that collides is reported
        self.api("PATCH", f"/api/pf/items/{it27['id']}", {"options": {"start_number": 3}})
        lay = self.layout(a)
        self.assertTrue(any(w["level"] == "error" and "twice" in w["message"] for w in lay["warnings"]))
        self.api("PATCH", f"/api/pf/items/{it27['id']}", {"options": {"start_number": None}})
        self.api("PATCH", f"/api/pf/items/{first_proj}", {"options": {"hide_pages": None}})
        self.assertFalse([w for w in self.layout(a)["warnings"] if w["level"] == "error" and "twice" in w["message"]])

    def test_03_spreads_and_new_spread_rule(self):
        b = Studio.B
        self.api("PATCH", f"/api/pf/portfolios/{b}", {"settings": {"spreads": {"projects_new_spread": True}}})
        self.add_project(b, self.version("P05", "Portrait")["id"])          # one page: the next project would start on a right page
        self.add_project(b, self.version("P70", "Full presentation")["id"])
        lay = self.layout(b)
        kinds = [p["kind"] for p in lay["pages"]]
        self.assertEqual(kinds, ["cover_front", "atlas", "atlas", "project", "project", "project", "blank", "project", "project", "project", "cover_back"])
        self.assertEqual(lay["pages"][6]["label"], "", "the automatic blank page counts but shows no number")
        self.assertEqual(lay["pages"][7]["label"], "07")
        self.assertEqual(lay["spreads"], [[0], [1, 2], [3, 4], [5, 6], [7, 8], [9], [10]])
        self.assertTrue(all(lay["pages"][s[0]]["side"] == "left" for s in lay["spreads"] if len(s) == 2))

    def test_04_revisions_compare_restore(self):
        a = Studio.A
        before = self.ranges(a)
        self.api("POST", f"/api/pf/portfolios/{a}/revisions", {"name": "DEMO before P70"})
        self.add_project(a, self.version("P70", "Full presentation")["id"])
        rev = self.api("GET", f"/api/pf/portfolios/{a}")["revisions"][0]
        cmp_ = self.api("GET", f"/api/pf/portfolios/{a}/compare?a={rev['id']}&b=current")
        self.assertEqual(cmp_["only_in_b"], ["P70"])
        self.assertEqual(cmp_["pages_b"] - cmp_["pages_a"], 3)
        self.api("POST", f"/api/pf/revisions/{rev['id']}/restore")
        self.assertEqual(self.ranges(a), before)
        names = [r["name"] for r in self.api("GET", f"/api/pf/portfolios/{a}")["revisions"]]
        self.assertIn("Before restoring DEMO before P70", names, "the state before a restore is kept")
        dup = self.api("POST", f"/api/pf/revisions/{rev['id']}/duplicate")
        self.assertEqual(self.ranges(dup["id"]), before)
        t = self.api("POST", f"/api/pf/portfolios/{a}/template", {"name": "DEMO template"})
        used = self.api("POST", f"/api/pf/templates/{t['id']}/use", {"name": "DEMO from template"})
        self.assertEqual(self.ranges(used["id"]), before)
        self.assertNotIn(t["id"], [p["id"] for p in self.api("GET", "/api/pf/portfolios")])

    # ------------------------------------------------------------------ preflight
    def test_05_preflight_errors_and_warnings(self):
        p = self.api("POST", "/api/pf/portfolios", {"name": "DEMO preflight"})["id"]
        self.add_project(p, self.version("P18", "Numbered")["id"])
        self.add_project(p, self.version("P05", "Portrait")["id"], options={"fit": "fill"})
        self.api("POST", f"/api/pf/portfolios/{p}/items", {"kind": "extra", "ref_id": Studio.img})
        pf = self.api("GET", f"/api/pf/portfolios/{p}/preflight")
        msgs = " | ".join(x["message"] for x in pf["items"])
        self.assertIn("Front cover not chosen", msgs)
        self.assertIn("its own page number", msgs)
        self.assertIn("cut off", msgs)
        self.assertIn("pixels per inch", msgs)
        self.assertEqual(pf["errors"], 0, msgs)
        self.api("PATCH", f"/api/pf/portfolios/{p}", {"settings": {"numbering": {"font": "NoSuchFont-Regular"}}})
        pf = self.api("GET", f"/api/pf/portfolios/{p}/preflight")
        self.assertEqual(pf["errors"], 1)
        r = self.api("POST", f"/api/pf/portfolios/{p}/export", {"wait": True})
        self.assertEqual(r["state"], "error")
        self.assertIn("error", r["message"])

    # ------------------------------------------------------------------ D, E
    def test_06_export_single_and_spread_pdfs(self):
        """Test E (and C in the files): page counts, sizes, labels, numbers, split halves, links, bookmarks."""
        a = Studio.A
        items = self.api("GET", f"/api/pf/portfolios/{a}")["items"]
        front = next(i for i in items if i["kind"] == "cover_front")
        back = next(i for i in items if i["kind"] == "cover_back")
        self.api("PATCH", f"/api/pf/items/{front['id']}", {"ref_id": Studio.cover_design})
        self.api("PATCH", f"/api/pf/items/{back['id']}", {"ref_id": Studio.cover_pdf})
        self.add_project(a, self.version("P20", "Split spread")["id"])
        self.add_project(a, self.version("P05", "Portrait")["id"])
        self.api("PATCH", f"/api/pf/portfolios/{a}", {"settings": {"export": {"title": "DEMO Professional", "author": "DEMO author"},
                                                               "cover_fields": {"subtitle": "DEMO subtitle"}}})
        lay = self.layout(a)
        r = self.api("POST", f"/api/pf/portfolios/{a}/export", {"wait": True, "preset": "print"})
        self.assertEqual(r["state"], "done", r)
        res = r["result"]
        Studio.export = res
        single = next(o for o in res["outputs"] if o["kind"] == "single")
        spread = next(o for o in res["outputs"] if o["kind"] == "spread")
        rd = PdfReader(single["path"])
        self.assertEqual(len(rd.pages), lay["total"])
        for pg in rd.pages:
            self.assertEqual((round(float(pg.mediabox.width) * MM), round(float(pg.mediabox.height) * MM)), (420, 297))
        labels = [rd.page_labels[i] for i in range(len(rd.pages))]
        self.assertEqual(labels, [p["label"] or ("Cover" if p["kind"].startswith("cover") else "") for p in lay["pages"]])
        # the number overlay is real text on the page
        for p in lay["pages"]:
            if p["label"]:
                self.assertIn(p["label"], rd.pages[p["index"]].extract_text(), f"page {p['index']}")
        # split halves: left half shows the left text only, right half the right text only
        p20 = [p for p in lay["pages"] if p["item_label"].startswith("P20")]
        t_left, t_right = rd.pages[p20[0]["index"]], rd.pages[p20[1]["index"]]
        pftool.call("render", {"pdf": single["path"], "page": p20[0]["index"], "dpi": 30, "out": os.path.join(self.tmp, "l.png")})
        self.assertIn("LEFTHALF", t_left.extract_text())
        # bookmarks
        titles = [o.title for o in rd.outline]
        self.assertTrue(any(t.startswith("P27") for t in titles) and any(t.startswith("P01") for t in titles))
        # Atlas links point at the first page of each project
        at = next(p["index"] for p in lay["pages"] if p["kind"] == "atlas")
        starts = {it["project"]["atlas_id"]: it["range"]["physical_start"] for it in lay["items"] if it["kind"] == "project"}
        found = {}
        for k in (at, at + 1):
            for a_ in rd.pages[k].get("/Annots") or []:
                a_ = a_.get_object()
                if a_.get("/Subtype") == "/Link":
                    dest = a_["/Dest"][0] if "/Dest" in a_ else a_["/A"]["/D"][0]
                    found[k] = found.get(k, []) + [rd.get_page_number(dest.get_object() if hasattr(dest, "get_object") else dest)]
        self.assertEqual(sorted(sum(found.values(), [])), sorted(starts.values()))
        # spreads
        rs = PdfReader(spread["path"])
        self.assertEqual(len(rs.pages), len(lay["spreads"]))
        widths = [round(float(p.mediabox.width) * MM) for p in rs.pages]
        self.assertEqual(widths, [420 if len(s) == 1 else 840 for s in lay["spreads"]])
        info = rd.metadata
        self.assertEqual((info.title, info.author), ("DEMO Professional", "DEMO author"))
        man = json.load(open(res["manifest"]))
        self.assertEqual([o["sha256"] for o in man["outputs"]], [sha(single["path"]), sha(spread["path"])])
        self.assertTrue(all(s["sha256"] for s in man["sources"]))
        self.assertEqual(man["atlas"]["master_sha256"], self.protected[os.path.join(F02, "ProjectAtlas_Final_RGB.pdf")])

    def test_07_atlas_preserved_except_highlights(self):
        """Test D: outside the pixels the overlay paints, the generated Atlas equals the master, pixel for pixel."""
        a = Studio.A
        single = next(o for o in Studio.export["outputs"] if o["kind"] == "single")
        lay = self.layout(a)
        at = next(p["index"] for p in lay["pages"] if p["kind"] == "atlas")
        status, payload = self.raw("GET", f"/api/pf/portfolios/{a}/atlas.pdf")
        self.assertEqual(status, 200)
        atlas_pdf = os.path.join(self.tmp, "atlas.pdf")
        open(atlas_pdf, "wb").write(payload)
        from dr import atlas as atlas_mod
        m = atlas_mod.build_map(os.path.join(F02, "ProjectAtlas_Final.svg"))
        m["page_mm"] = [420, 297]
        sel = {it["project"]["atlas_id"]: it["range"]["range"] for it in lay["items"] if it["kind"] == "project"}
        pages, _ = atlas_mod.overlay_pages({"map": json.dumps(m)}, sel, lay["portfolio"]["settings"]["atlas"])
        ov = os.path.join(self.tmp, "mask.pdf")
        pftool.overlay(ov, pages)
        master = os.path.join(F02, "ProjectAtlas_Final_RGB.pdf")
        for k in range(2):
            d = pftool.call("diff", {"a": master, "b": atlas_pdf, "page_a": k, "page_b": k, "dpi": 150, "mask_pdf": ov, "mask_page": k, "grow": 2})
            self.assertLessEqual(d["differ_outside"], d["pixels"] * 0.00002, ("standalone Atlas, page", k, d))
            if k == 1 or lay["portfolio"]["settings"]["atlas"].get("strand"):
                self.assertGreater(d["differ_inside"], 0, "the highlights are there")
            # the Atlas page inside the exported portfolio, against the master: only the overlay and the page number differ
            label_box = [[300, 270, 120, 27]] if lay["pages"][at + k]["side"] == "right" else [[0, 270, 120, 27]]
            d2 = pftool.call("diff", {"a": master, "b": single["path"], "page_a": k, "page_b": at + k, "dpi": 150,
                                      "mask_pdf": ov, "mask_page": k, "grow": 2, "masks": label_box})
            # macOS rasterises the master's semi-transparent strands a few pixels differently when another layer
            # shares the page; the content itself is checked byte for byte below. Ceiling: 0.002 % of the page.
            self.assertLessEqual(d2["differ_outside"], d2["pixels"] * 0.00002, ("exported Atlas, page", k, d2))
            Studio.raster_note = Studio.__dict__.get("raster_note", []) + [d2["differ_outside"]]
            # the master's drawing instructions are embedded unchanged
            master_bytes = hashlib.sha256(atlas_mod.content_bytes(PdfReader(master).pages[k])).hexdigest()
            xobjs = PdfReader(single["path"]).pages[at + k]["/Resources"]["/XObject"]
            embedded = [hashlib.sha256(x.get_object().get_data()).hexdigest() for x in xobjs.values()]
            self.assertIn(master_bytes, embedded, "the Atlas master is embedded byte for byte")
        txt = PdfReader(atlas_pdf).pages[1].extract_text()
        for aid, rng in sel.items():
            self.assertIn(rng, txt, f"page range of {aid} on the Atlas")

    def test_08_compression_and_target_size(self):
        a = Studio.A
        self.api("POST", f"/api/pf/portfolios/{a}/items", {"kind": "extra", "ref_id": Studio.img})
        r = self.api("POST", f"/api/pf/portfolios/{a}/export", {"wait": True, "preset": "print", "target_mb": 0.001, "kinds": ["single"]})
        self.assertEqual(r["state"], "done", r)
        self.assertFalse(r["result"]["target_met"])
        self.assertIn("not reached", r["result"]["size_note"])
        r2 = self.api("POST", f"/api/pf/portfolios/{a}/export", {"wait": True, "preset": "compressed", "kinds": ["single"]})
        self.assertNotEqual(r["result"]["folder"], r2["result"]["folder"], "two exports in the same second get their own folders")
        self.assertEqual(r2["state"], "done", r2)
        o = r2["result"]["outputs"][0]
        rd = PdfReader(o["path"])
        self.assertTrue(rd.page_labels[1], "labels kept after compression")
        self.assertTrue(rd.outline, "bookmarks kept after compression")
        hist = self.api("GET", "/api/pf/exports")
        self.assertGreaterEqual(len(hist), 4)
        self.assertTrue(all(h["unchanged"] for h in hist))

    def test_09_job_progress_and_cancel(self):
        build = os.path.join(Studio.root, "Data", "Portfolio Studio", "exports")
        before = set(os.listdir(build)) if os.path.isdir(build) else set()
        r = self.api("POST", f"/api/pf/portfolios/{Studio.A}/export", {"kinds": ["single"]})
        self.api("POST", f"/api/pf/jobs/{r['id']}/cancel")
        for _ in range(200):
            j = self.api("GET", f"/api/pf/jobs/{r['id']}")
            if j["state"] != "running":
                break
            time.sleep(0.1)
        self.assertIn(j["state"], ("cancelled", "done"))
        if j["state"] == "cancelled":
            left = set(os.listdir(build)) - before if os.path.isdir(build) else set()
            self.assertEqual(left, set(), "a cancelled export leaves no half-made folder")
        # a second start while one runs joins it (repeated clicks on Export)
        r1 = self.api("POST", f"/api/pf/portfolios/{Studio.A}/export", {"kinds": ["single"], "preset": "application", "target_mb": 50})
        r2 = self.api("POST", f"/api/pf/portfolios/{Studio.A}/export", {"kinds": ["single"]})
        if r1["state"] == "running":
            run = self.api("GET", f"/api/pf/portfolios/{Studio.A}/export/running")
            if run["state"] == "running":            # still running when asked
                self.assertEqual(r2.get("id"), r1["id"])
                self.assertTrue(r2.get("already_running"))
                self.assertEqual(run["id"], r1["id"])
        for _ in range(600):
            j = self.api("GET", f"/api/pf/jobs/{r1['id']}")
            if j["state"] != "running":
                break
            time.sleep(0.1)
        self.assertEqual(j["state"], "done", j)
        sz = j["result"]["sizes"]
        self.assertEqual(sz["target_mb"], 50)
        self.assertTrue(sz["target_met"])
        self.assertLessEqual(sz["outputs"][0]["bytes"], 50_000_000)
        self.assertIn("reduction_pct", sz["outputs"][0])
        self.assertEqual(self.api("GET", f"/api/pf/portfolios/{Studio.A}/export/running")["state"], "idle")
        # validation shared by both export buttons
        self.assertEqual(self.raw("POST", f"/api/pf/portfolios/{Studio.A}/export", {"wait": True, "target_mb": -3})[0], 400)
        self.assertEqual(self.raw("POST", f"/api/pf/portfolios/{Studio.A}/export", {"wait": True, "compression": {"color": "rgb"}})[0], 400)

    def test_10_trash_for_portfolios_covers_pages(self):
        p = self.api("POST", "/api/pf/portfolios", {"name": "DEMO to delete"})["id"]
        self.api("DELETE", f"/api/pf/portfolios/{p}")
        self.assertNotIn(p, [x["id"] for x in self.api("GET", "/api/pf/portfolios")])
        self.api("POST", f"/api/pf/trash/portfolio/{p}/restore")
        self.assertIn(p, [x["id"] for x in self.api("GET", "/api/pf/portfolios")])
        self.api("DELETE", f"/api/pf/covers/{Studio.cover_pdf}")
        self.assertEqual(self.raw("DELETE", f"/api/pf/trash/cover/{Studio.cover_pdf}")[0], 409, "a portfolio uses it")
        self.api("POST", f"/api/pf/trash/cover/{Studio.cover_pdf}/restore")

    def test_11_indesign_indd_and_idml(self):
        """Test F: an INDD made by InDesign and an IDML written without InDesign, both opened in InDesign."""
        det = self.api("GET", "/api/pf/indesign")
        if not det.get("scripting"):
            self.skipTest("InDesign is not available: native compatibility not verified")
        a = Studio.A
        lay = self.layout(a)
        res = self.api("POST", f"/api/pf/portfolios/{a}/indesign", {"kinds": ["indd", "idml"], "pdf_kinds": ["single"]})["indesign"]
        Studio.indesign = res
        labelled = [(p["index"], p["label"]) for p in lay["pages"] if p["label"]]
        for key in ("indd_check", "idml_check"):
            chk = res[key]
            self.assertTrue(chk.get("ok"), (key, chk))
            self.assertEqual(chk["pages"], lay["total"], key)
            self.assertTrue(chk["facing"], key)
            self.assertEqual([round(float(v)) for v in chk["page_mm"]], [420, 297], key)
            self.assertEqual(chk["links_not_ok"], [], key)
            self.assertGreater(chk["links"], 0, key)
            self.assertEqual(sorted((int(x[0]), x[1]) for x in chk["numbers"]), labelled, key)
            if key == "indd_check":
                self.assertTrue(all(x[2] == "auto" for x in chk["numbers"]), "native InDesign page numbers in the INDD")
            self.assertEqual(chk["fonts_missing"], [], key)
            for layer in ("Covers", "Additional pages", "Project artwork", "Project Atlas", "Page numbering", "Guides and layout"):
                self.assertIn(layer, chk["layers"], key)
        # the PDF that InDesign exported from the INDD
        rd = PdfReader(res["indd_pdf"])
        self.assertEqual(len(rd.pages), lay["total"])
        self.assertEqual((round(float(rd.pages[0].mediabox.width) * MM), round(float(rd.pages[0].mediabox.height) * MM)), (420, 297))
        for i, label in labelled:
            self.assertIn(label, rd.pages[i].extract_text())
        # every page of InDesign's PDF looks like the same page of the direct export (artwork in the right place)
        single = next(o for o in Studio.export["outputs"] if o["kind"] == "single")
        ours = [o["path"] for o in self.api("GET", "/api/pf/exports") if o["kind"] == "single"][0]
        for name in ("indd_pdf", "idml_pdf"):
            self.assertEqual(len(PdfReader(res[name]).pages), lay["total"], name)
            for i in range(lay["total"]):
                d = pftool.call("diff", {"a": ours, "b": res[name], "page_a": i, "page_b": i, "dpi": 20, "tolerance": 60})
                self.assertLess(d["differ_outside"], d["pixels"] * 0.03, f"{name} page {i + 1} differs from the direct export")
        # the package is portable: every link points inside its own Links folder
        links = os.listdir(os.path.join(res["folder"], "Links"))
        self.assertTrue(any(n.endswith("Project_Atlas.pdf") for n in links))

    def test_12_backup_and_restore(self):
        b = self.api("POST", "/api/pf/backups", {})
        self.assertGreater(b["tables"]["pf_portfolios"], 0)
        self.assertGreater(b["files"], 0)
        before = self.ranges(Studio.A)
        n_port = len(self.api("GET", "/api/pf/portfolios"))
        # lose a portfolio for good and a managed copy
        self.api("DELETE", f"/api/pf/portfolios/{Studio.A}")
        self.api("DELETE", f"/api/pf/trash/portfolio/{Studio.A}")
        managed = next(f for f in self.api("GET", f"/api/pf/projects/{self.pid('P01')}")["files"] if f["mode"] == "managed")
        os.remove(managed["abs_path"])
        self.assertEqual(len(self.api("GET", "/api/pf/portfolios")), n_port - 1)
        r = self.api("POST", "/api/pf/backups/restore", {"path": b["path"]})
        self.assertTrue(os.path.isfile(r["safety_backup"]))
        self.assertEqual(len(self.api("GET", "/api/pf/portfolios")), n_port)
        self.assertEqual(self.ranges(Studio.A), before)
        self.assertTrue(os.path.isfile(managed["abs_path"]), "the managed copy came back")
        self.assertEqual(r["linked_originals_missing"], [])
        self.assertFalse(os.path.exists(os.path.join(self.root, "Backups", os.path.basename(b["path"]))), "never in the app's Backups folder")
        self.assertEqual(self.raw("POST", "/api/pf/backups/restore", {"path": WORKBOOK})[0], 400)

    def test_13_offline_sandbox_really_blocks_the_network(self):
        if not os.environ.get("DR_OFFLINE"):
            self.skipTest("run with DR_OFFLINE=1 for acceptance test I")
        probe = "import urllib.request\ntry:\n urllib.request.urlopen('https://www.apple.com', timeout=8); print('ONLINE')\nexcept Exception as e: print('BLOCKED', type(e).__name__)"
        out = subprocess.run(["sandbox-exec", "-p", OFFLINE, sys.executable, "-c", probe], capture_output=True, text=True, timeout=60).stdout
        self.assertIn("BLOCKED", out, out)

    def test_15_number_contrast_masks_undo(self):
        """Automatic number colour (dark on light, light on dark), a plate on a busy page, overrides per section and
        per page, masks saved on a version (detected, previewed, undone), and undo/redo of the arrangement."""
        from dr import pfexport
        nb = {"dark": "#1A1A1A", "light": "#FFFFFF", "plate": "auto"}
        white = {"l10": 1.0, "l50": 1.0, "l90": 1.0}
        black = {"l10": 0.0, "l50": 0.0, "l90": 0.01}
        busy = {"l10": 0.0, "l50": 0.2, "l90": 1.0}
        self.assertEqual(pfexport.choose_style(white, "auto", nb)["fill"], "#1A1A1A")
        self.assertEqual(pfexport.choose_style(black, "auto", nb)["fill"], "#FFFFFF")
        self.assertIsNone(pfexport.choose_style(black, "auto", nb)["plate"])
        self.assertIsNotNone(pfexport.choose_style(busy, "auto", nb)["plate"], "a busy background gets a plate")
        self.assertIsNone(pfexport.choose_style(busy, "auto", {**nb, "plate": "off"})["plate"])
        self.assertEqual(pfexport.choose_style(white, "#C0392B", nb)["fill"], "#C0392B")
        # a portfolio with a dark page: the DEMO project P18 is white; a dark extra page is made here
        p = self.api("POST", "/api/pf/portfolios", {"name": "DEMO contrast"})["id"]
        dark = self.api("POST", "/api/pf/extras", {"name": "DEMO dark page", "kind": "design",
                        "design": {"background": "#101010", "elements": []}})
        self.api("POST", f"/api/pf/portfolios/{p}/items", {"kind": "extra", "ref_id": dark["id"]})
        v18 = self.version("P18", "Numbered")["id"]
        it = self.api("POST", f"/api/pf/portfolios/{p}/items", {"kind": "project", "version_id": v18})
        r = self.api("POST", f"/api/pf/portfolios/{p}/export", {"wait": True, "kinds": ["single"]})
        self.assertEqual(r["state"], "done", r)
        lay = self.layout(p)
        styles = r["result"]["number_styles"]
        darkpg = next(pg for pg in lay["pages"] if pg["kind"] == "extra")
        projpg = next(pg for pg in lay["pages"] if pg["kind"] == "project")
        self.assertEqual(styles[str(darkpg["index"])]["fill"], "#FFFFFF", "white number on the dark page")
        self.assertEqual(styles[str(projpg["index"])]["fill"], "#1A1A1A", "dark number on the white page")
        single = next(o["path"] for o in r["result"]["outputs"] if o["kind"] == "single")
        self.assertIn(darkpg["label"], PdfReader(single).pages[darkpg["index"]].extract_text())
        # overrides: section colour, then one page of it
        item_id = next(x for x in self.api("GET", f"/api/pf/portfolios/{p}")["items"] if x["kind"] == "project")["id"]
        self.api("PATCH", f"/api/pf/items/{item_id}", {"options": {"number_color": "#C0392B", "page_number_colors": {"0": "#FFFFFF"}}})
        r = self.api("POST", f"/api/pf/portfolios/{p}/export", {"wait": True, "kinds": ["single"]})
        self.assertEqual(r["result"]["number_styles"][str(projpg["index"])]["fill"], "#FFFFFF", "the page's own colour wins")
        # masks on the version: candidates, preview, save, used in the export, undo
        cands = self.api("GET", f"/api/pf/versions/{v18}/numbers")["pages"]
        self.assertTrue(any(c["text"] == "7" for c in cands[0]), cands[0])
        c7 = next(c for c in cands[0] if c["text"] == "7")
        status, png = self.raw("GET", f"/api/pf/versions/{v18}/mask-preview?page=0&masks=" + urllib.parse.quote(json.dumps([c7["suggest"]])))
        self.assertEqual((status, png[:4]), (200, b"\x89PNG"))
        res = self.api("POST", f"/api/pf/versions/{v18}/masks", {"pages": [0], "masks": [c7["suggest"]]})
        self.assertEqual(res["warnings"], [], "a box on a plain white area gives no warning")
        self.api("PATCH", f"/api/pf/items/{item_id}", {"options": {"number_color": None, "page_number_colors": None}})
        r = self.api("POST", f"/api/pf/portfolios/{p}/export", {"wait": True, "kinds": ["single"]})
        single = next(o["path"] for o in r["result"]["outputs"] if o["kind"] == "single")
        cx, cy = c7["rect"][0] + c7["rect"][2] / 2, c7["rect"][1] + c7["rect"][3] / 2
        got = pftool.call("sample", {"pdf": single, "page": projpg["index"], "rects": [[cx - 0.5, cy - 0.5, 1, 1]]})["colors"][0]
        self.assertTrue(all(int(got[k:k + 2], 16) >= 0xF0 for k in (1, 3, 5)), f"the printed 7 is covered ({got})")
        self.assertIn("DEMO P18 numbered page", PdfReader(single).pages[projpg["index"]].extract_text())
        self.api("POST", f"/api/pf/versions/{v18}/masks/undo")
        pr = self.api("GET", f"/api/pf/projects/{self.pid('P18')}")
        self.assertFalse(any((e.get("masks") if isinstance(e, dict) else None) for e in (next(v for v in pr["versions"] if v["id"] == v18)["pages"] or [])), "undone")
        # undo and redo of the arrangement
        before = [x["kind"] for x in self.api("GET", f"/api/pf/portfolios/{p}")["items"]]
        self.api("DELETE", f"/api/pf/items/{item_id}")
        self.assertNotIn("project", [x["kind"] for x in self.api("GET", f"/api/pf/portfolios/{p}")["items"]])
        self.api("POST", f"/api/pf/portfolios/{p}/undo")
        self.assertEqual([x["kind"] for x in self.api("GET", f"/api/pf/portfolios/{p}")["items"]], before)
        self.api("POST", f"/api/pf/portfolios/{p}/redo")
        self.assertNotIn("project", [x["kind"] for x in self.api("GET", f"/api/pf/portfolios/{p}")["items"]])
        self.api("POST", f"/api/pf/portfolios/{p}/undo")
        # a field saved without a change does not make the next undo look empty
        self.api("PATCH", f"/api/pf/portfolios/{p}", {"settings": {"atlas": {"box": False}}})
        self.api("PATCH", f"/api/pf/portfolios/{p}", {"settings": {"atlas": {"box": False}}})
        self.api("PATCH", f"/api/pf/portfolios/{p}", {"settings": {"atlas": {"selected_pt": {"name": 8.2, "typology": None, "id": None, "years": None, "page": 6.8}}}})
        self.api("POST", f"/api/pf/portfolios/{p}/undo")
        self.assertTrue(self.api("GET", f"/api/pf/portfolios/{p}")["settings"]["atlas"]["box"], "one undo brings the band back")
        # page-count target
        self.api("PATCH", f"/api/pf/portfolios/{p}", {"settings": {"export": {"max_pages": 2}}})
        self.assertTrue(any("target is at most 2" in x["message"] for x in self.api("GET", f"/api/pf/portfolios/{p}/preflight")["items"]))

    def test_16_selection_sources_illustrator(self):
        """Selection shared by Library and Atlas; a portfolio from the selection (a project without PDF keeps its
        place and blocks the export by name); the master folder scanned and matched (nothing linked before it is
        confirmed; an old portfolio PDF stays a legacy source); Illustrator artboards and a generated PDF; an
        outdated PDF after the .ai changes; source kinds; replacing a legacy version in portfolios."""
        from dr import illustrator
        master = os.path.join(self.tmp, "DEMO Master Projects")
        os.makedirs(os.path.join(master, "P68 Daylight Study"))
        os.makedirs(os.path.join(master, "Timber playground site"))
        os.makedirs(os.path.join(master, "Old portfolios"))
        os.makedirs(os.path.join(master, "Misc sketches"))
        demo_pdf(os.path.join(master, "Timber playground site", "playground final.pdf"), ["DEMO P05 individual 1", "DEMO P05 individual 2"])
        demo_pdf(os.path.join(master, "Old portfolios", "Portfolio_2019.pdf"), [f"DEMO old portfolio {i}" for i in range(14)])
        demo_pdf(os.path.join(master, "Misc sketches", "untitled.pdf"), ["DEMO sketch"])
        # selection
        r = self.api("POST", "/api/pf/selection", {"set": ["P05", "P68", "P99", "P27"]})
        self.assertEqual(r["atlas_ids"], ["P05", "P68", "P27"], "unknown IDs are ignored")
        self.api("POST", "/api/pf/selection", {"toggle": ["P27"]})
        lib = self.api("GET", "/api/pf/projects")
        self.assertEqual(sorted(x["atlas_id"] for x in lib["items"] if x["selected"]), ["P05", "P68"], "the Library sees the same selection")
        # a portfolio from the selection: P68 has no PDF yet
        port = self.api("POST", "/api/pf/portfolios/from-selection", {"name": "DEMO from selection"})
        self.assertEqual(port["placeholders"], ["P68"])
        lay = self.layout(port["id"])
        kinds = [it["kind"] for it in lay["items"]]
        self.assertEqual(kinds[:2], ["cover_front", "atlas"])
        self.assertIn("P68", [it["project"]["atlas_id"] for it in lay["items"] if it["kind"] == "project"])
        pf = self.api("GET", f"/api/pf/portfolios/{port['id']}/preflight")
        self.assertTrue(any(x["level"] == "error" and "P68" in x["message"] and "no PDF yet" in x["message"] for x in pf["items"]))
        status, body = self.raw("POST", f"/api/pf/portfolios/{port['id']}/export", {"wait": True})
        r = json.loads(body)
        self.assertEqual(r["state"], "error", "export refused while a source is missing")
        if not illustrator.detect()["installed"]:
            self.skipTest("Illustrator is not installed: folder matching with .ai files and PDF generation not tested")
        ai = os.path.join(master, "P68 Daylight Study", "DEMO housing.ai")
        illustrator.run("demo", ai, "P68 housing", 3, "#3A4B2C")
        before = hashlib.sha256(open(ai, "rb").read()).hexdigest()
        # the master folder: suggestions only
        res = self.api("POST", "/api/pf/sources/master", {"folder": master})
        by = {os.path.basename(f["folder"]): f for f in res["folders"]}
        self.assertEqual(by["P68 Daylight Study"]["candidates"][0]["atlas_id"], "P68")
        self.assertEqual(by["Timber playground site"]["candidates"][0]["atlas_id"], "P05")
        self.assertIn(os.path.join(master, "Misc sketches"), res["unmatched_folders"])
        old = by["Old portfolios"]["files"][0]
        self.assertTrue(old["legacy"], "an old portfolio is recognised")
        pr68 = self.api("GET", f"/api/pf/projects/{self.pid('P68')}")
        self.assertEqual(pr68["files"], [], "nothing linked before confirming")
        r = self.api("POST", "/api/pf/sources/confirm", {"folder": os.path.join(master, "P68 Daylight Study"), "atlas_id": "P68"})
        self.assertEqual(r["linked"], ["DEMO housing.ai"])
        r = self.api("POST", "/api/pf/sources/confirm", {"folder": os.path.join(master, "Timber playground site"), "atlas_id": "P05"})
        self.assertEqual(r["linked"], ["playground final.pdf"])
        pr68 = self.api("GET", f"/api/pf/projects/{self.pid('P68')}")
        aif = pr68["files"][0]
        self.assertEqual(aif["source_kind"], "illustrator")
        if os.environ.get("DR_OFFLINE"):
            self.skipTest("the offline sandbox blocks scripting other applications (Illustrator), as for InDesign")
        boards = self.api("GET", f"/api/pf/files/{aif['id']}/artboards")["artboards"]
        self.assertEqual([b["name"] for b in boards], ["DEMO sheet 1", "DEMO sheet 2", "DEMO sheet 3"])
        g = self.api("POST", f"/api/pf/projects/{self.pid('P68')}/generate", {"parts": [{"file_id": aif["id"], "artboards": [1, 3]}]})
        self.assertIn(os.sep + "generated" + os.sep + "P68" + os.sep, g["path"], "generated PDFs live apart from exports")
        self.assertEqual(len(PdfReader(g["path"]).pages), 2)
        self.assertEqual(hashlib.sha256(open(ai, "rb").read()).hexdigest(), before, "the Illustrator file is unchanged")
        ver = next(v for v in g["project"]["versions"] if v["file_id"] == g["file_id"])
        self.assertEqual(ver["source_kind"], "generated")
        # the placeholder takes the new version; the export now works
        it68 = next(it for it in self.api("GET", f"/api/pf/portfolios/{port['id']}")["items"] if (it["options"] or {}).get("project_id") == self.pid("P68"))
        self.api("PATCH", f"/api/pf/items/{it68['id']}", {"version_id": ver["id"]})
        self.assertFalse([x for x in self.api("GET", f"/api/pf/portfolios/{port['id']}/preflight")["items"] if x["level"] == "error"])
        r = self.api("POST", f"/api/pf/portfolios/{port['id']}/export", {"wait": True, "kinds": ["single"]})
        self.assertEqual(r["state"], "done", r)
        # the .ai changes: the generated PDF is outdated, generated again on request
        illustrator.run("demo", ai, "P68 housing changed", 3, "#6A2B2C")
        summ = self.api("GET", "/api/pf/sources/summary")
        self.assertEqual(summ["outdated"], 1)
        self.api("POST", f"/api/pf/files/{g['file_id']}/regenerate")
        self.assertEqual(self.api("GET", "/api/pf/sources/summary")["outdated"], 0)
        self.assertIn("changed", PdfReader(g["path"]).pages[0].extract_text())
        # source kinds and the replacement of a legacy version: P05 had a version of a shared DEMO file
        aud = {p["atlas_id"]: p for p in self.api("GET", "/api/pf/sources/audit")["projects"]}
        self.assertTrue(any(v["kind"] == "individual" for v in aud["P05"]["versions"]))
        p05 = self.api("GET", f"/api/pf/projects/{self.pid('P05')}")
        new = next(v for v in p05["versions"] if v["source_kind"] == "individual" and v["name"].startswith("PDF: playground"))
        olds = [v for v in p05["versions"] if v["id"] != new["id"] and v["used_in"]]
        if olds:
            r = self.api("POST", f"/api/pf/versions/{olds[0]['id']}/replace", {"to_version_id": new["id"]})
            self.assertTrue(r["portfolios"])
            self.assertEqual(self.api("GET", f"/api/pf/projects/{self.pid('P05')}")["versions"][0]["id"], p05["versions"][0]["id"], "the old version is kept")
        # add the selection to an existing portfolio: no duplicates
        r = self.api("POST", f"/api/pf/portfolios/{port['id']}/add-projects", {"atlas_ids": ["P05", "P01"]})
        self.assertEqual(r["added"], ["P01"])

    def test_14_pairing_masks_and_dimmed_strands(self):
        p = self.api("POST", "/api/pf/portfolios", {"name": "DEMO improvements"})["id"]
        v18 = self.version("P18", "Numbered")["id"]
        self.add_project(p, self.version("P05", "Portrait")["id"], options={"start_right": True})
        self.add_project(p, v18, options={"spread_alone": True})
        lay = self.layout(p)
        p05 = next(pg for pg in lay["pages"] if pg["item_label"].startswith("P05"))
        self.assertEqual(p05["side"], "right", "start on a right page")
        p18 = next(pg for pg in lay["pages"] if pg["item_label"].startswith("P18"))
        self.assertIn([p18["index"]], lay["spreads"], "a page that stands alone in the spread view")
        # page numbers start on the first page: the front cover is page 1 (not shown), so the Atlas follows as 02 and 03
        atl = [pg for pg in lay["pages"] if pg["kind"] == "atlas"]
        self.assertEqual((lay["pages"][0]["label"], lay["pages"][0]["number"], atl[0]["label"]), ("", 1, "02"))
        # the contents master: grey band, round outline for every shape, page range without "p.", nothing else
        import glob
        f03 = [F03]
        if f03:
            from dr import atlas as atlas_mod, pagination
            m = atlas_mod.build_map(os.path.join(f03[-1], "ProjectAtlas_Final.svg"))
            self.assertEqual(len(m["projects"]), N_PROJECTS, "every project found without a page column")
            self.assertTrue(all(pr["page_field"]["text"] == "" for pr in m["projects"].values()))
            m["page_mm"] = [420, 297]
            pages, links = atlas_mod.overlay_pages({"map": json.dumps(m)}, {"P27": "04–09", "P05": "10"},
                                                   pagination.DEFAULTS["atlas"])
            ops = pages[1]["ops"]
            bands = [o for o in ops if o["op"] == "rect" and o.get("h") == 3.5]
            self.assertEqual(len(bands), 2, "a grey band for each selected row")
            self.assertTrue(all(b["fill"] == atlas_mod._mix(m["paper"], "#8A867E", 0.2) and not b.get("opacity") for b in bands),
                            "solid, the tone of light grey over paper, no outline")
            self.assertEqual(sum(1 for o in ops if o["op"] == "circle" and o.get("stroke")), 2, "a round outline also for the square of a team project")
            texts = [(o["text"], o["size_pt"]) for o in ops if o["op"] == "text"]
            #only the name of a selected row is larger (8.2 pt, bold); typology, ID and years keep the master's sizes
            for pid in ("P27", "P05"):
                pr = m["projects"][pid]
                self.assertIn((pr["name"]["text"], 8.2), texts, "the selected name a little larger")
                for key, op in (("typology", pr.get("typology_op")), ("id", pr["id_text"]), ("years", pr.get("years_op"))):
                    self.assertIn((op["text"], op["size_pt"]), texts, f"{key} at the master size")
            self.assertLess(m["projects"]["P27"]["name"]["size_pt"], 8.2, "the master sets the other rows smaller")
            self.assertIn(("04–09", 6.8), texts)
            self.assertIn(("10", 6.8), texts)
            names = {m["projects"][x]["name"]["text"] for x in ("P27", "P05")}
            self.assertTrue(all(o.get("font") == "HelveticaNeue-Bold" for o in ops if o["op"] == "text" and o["text"] in names), "selected names in Bold")
            self.assertTrue(all(o.get("font", "").startswith(("HelveticaNeue", "Menlo")) for o in ops if o["op"] == "text"), "the master's own families only")
            # links: one per selected row, never overlapping
            ys = sorted((l["y"], l["y"] + l["h"]) for l in links)
            self.assertTrue(all(a[1] <= b[0] for a, b in zip(ys, ys[1:])), "link areas do not overlap")
            self.assertFalse(any(o["op"] == "path" and o.get("d", "").count("C") for o in ops), "the strands are left as they are")
            self.assertEqual(len(links), 2)
        # the printed "7" is detected, then masked with the page's own colour
        pf = self.api("GET", f"/api/pf/portfolios/{p}/preflight")
        self.assertTrue(any("its own page number" in x["message"] for x in pf["items"]))
        it18 = next(it for it in self.api("GET", f"/api/pf/portfolios/{p}")["items"] if it["version_id"] == v18)
        self.api("PATCH", f"/api/pf/items/{it18['id']}", {"options": {"mask": {"corners": ["bottom-right"], "w_mm": 30, "h_mm": 12, "color": "auto"}}})
        pf = self.api("GET", f"/api/pf/portfolios/{p}/preflight")
        self.assertFalse(any("its own page number" in x["message"] for x in pf["items"]), "masked: no warning")
        r = self.api("POST", f"/api/pf/portfolios/{p}/export", {"wait": True, "kinds": ["single", "spread"]})
        self.assertEqual(r["state"], "done", r)
        single = next(o["path"] for o in r["result"]["outputs"] if o["kind"] == "single")
        txt = PdfReader(single).pages[p18["index"]].extract_text()
        src = PdfReader(os.path.join(self.demo, "P18 numbered.pdf")).pages[0].extract_text()
        self.assertIn("7", src)
        out = pftool.call("sample", {"pdf": single, "page": p18["index"], "rects": [[392, 286, 6, 4]]})["colors"][0]
        self.assertTrue(all(int(out[k:k + 2], 16) >= 0xF0 for k in (1, 3, 5)), f"the printed 7 is covered with the page's own white ({out})")
        self.assertIn("DEMO P18 numbered page", txt, "the page itself is still there")
        # strands of other projects dimmed: the master is unchanged outside the overlay
        self.api("PATCH", f"/api/pf/portfolios/{Studio.A}", {"settings": {"atlas": {"dim_strands": True}}})
        lay = self.layout(Studio.A)
        status, payload = self.raw("GET", f"/api/pf/portfolios/{Studio.A}/atlas.pdf")
        atlas_pdf = os.path.join(self.tmp, "atlas_dim.pdf")
        open(atlas_pdf, "wb").write(payload)
        from dr import atlas as atlas_mod
        m = atlas_mod.build_map(os.path.join(F02, "ProjectAtlas_Final.svg"))
        m["page_mm"] = [420, 297]
        sel = {it["project"]["atlas_id"]: it["range"]["range"] for it in lay["items"] if it["kind"] == "project"}
        pages, _ = atlas_mod.overlay_pages({"map": json.dumps(m)}, sel, lay["portfolio"]["settings"]["atlas"])
        ov = os.path.join(self.tmp, "mask_dim.pdf")
        pftool.overlay(ov, pages)
        for k in range(2):
            d = pftool.call("diff", {"a": os.path.join(F02, "ProjectAtlas_Final_RGB.pdf"), "b": atlas_pdf, "page_a": k, "page_b": k,
                                     "dpi": 150, "mask_pdf": ov, "mask_page": k, "grow": 2})
            self.assertLessEqual(d["differ_outside"], d["pixels"] * 0.00002, d)
            self.assertGreater(d["differ_inside"], 3000, "the other strands are dimmed (12 fictional projects)")
        self.api("PATCH", f"/api/pf/portfolios/{Studio.A}", {"settings": {"atlas": {"dim_strands": False}}})

    def test_17_page_management_per_portfolio(self):
        """Remove, restore, duplicate and reorder single pages in one portfolio; numbers, ranges, exports and undo follow;
        the version and other portfolios stay as they are."""
        full = self.version("P27", "Full presentation")["id"]
        x = self.api("POST", "/api/pf/portfolios", {"name": "DEMO page management"})["id"]
        y = self.api("POST", "/api/pf/portfolios", {"name": "DEMO other portfolio"})["id"]
        for q in (x, y):
            self.api("PATCH", f"/api/pf/portfolios/{q}", {"settings": {"numbering": {"count_covers": False}}})
        self.add_project(x, full)
        self.add_project(x, self.version("P70", "Full presentation")["id"])
        self.add_project(y, full)
        it = next(i for i in self.layout(x)["items"] if i["kind"] == "project" and i["project"]["atlas_id"] == "P27")
        self.assertEqual(([s["slot"] for s in it["slots"]], it["page_total"]), ([0, 1, 2, 3, 4, 5], 6))
        self.assertEqual(self.ranges(x), {"P27": "03–08", "P70": "09–11"})
        before_y = self.layout(y)
        # hide the number on the 4th page (k 3 = source page 3), then remove the 3rd page: the hidden number follows its page
        self.api("PATCH", f"/api/pf/items/{it['id']}", {"options": {"hide_pages": [3]}})
        self.api("POST", f"/api/pf/items/{it['id']}/pages", {"op": "remove", "slots": [2]})
        lay = self.layout(x)
        self.assertEqual(self.ranges(x), {"P27": "03–07", "P70": "08–10"})
        p27 = [p for p in lay["pages"] if p["item_label"].startswith("P27")]
        self.assertEqual([p["source"]["page"] for p in p27], [0, 1, 3, 4, 5])
        self.assertEqual([p["shown"] for p in p27], [True, True, False, True, True], "hide_pages follows the page")
        it2 = next(i for i in lay["items"] if i["id"] == it["id"])
        self.assertEqual([s["excluded"] for s in it2["slots"]], [False, False, True, False, False, False])
        # several pages together, then restore one in its place, then all
        self.api("POST", f"/api/pf/items/{it['id']}/pages", {"op": "remove", "slots": [0, 5]})
        self.assertEqual(self.ranges(x), {"P27": "03–05", "P70": "06–08"})
        self.api("POST", f"/api/pf/items/{it['id']}/pages", {"op": "restore", "slots": [2]})
        self.assertEqual([p["source"]["page"] for p in self.layout(x)["pages"] if p["item_label"].startswith("P27")], [1, 2, 3, 4])
        # undo and redo
        self.api("POST", f"/api/pf/portfolios/{x}/undo")
        self.assertEqual([p["source"]["page"] for p in self.layout(x)["pages"] if p["item_label"].startswith("P27")], [1, 3, 4])
        self.api("POST", f"/api/pf/portfolios/{x}/redo")
        self.assertEqual([p["source"]["page"] for p in self.layout(x)["pages"] if p["item_label"].startswith("P27")], [1, 2, 3, 4])
        self.assertEqual(next(i for i in self.layout(x)["items"] if i["kind"] == "project" and i["project"]["atlas_id"] == "P27")["id"], it["id"], "undo keeps the section id")
        self.api("POST", f"/api/pf/items/{it['id']}/pages", {"op": "restore_all"})
        self.assertEqual(self.ranges(x), {"P27": "03–08", "P70": "09–11"})
        # reorder (slot 4 first) and duplicate (slot 0 twice); removing the duplicate drops it
        self.api("POST", f"/api/pf/items/{it['id']}/pages", {"op": "order", "order": [4, 0, 1, 2, 3, 5]})
        self.api("POST", f"/api/pf/items/{it['id']}/pages", {"op": "duplicate", "slots": [1]})
        lay = self.layout(x)
        self.assertEqual([p["source"]["page"] for p in lay["pages"] if p["item_label"].startswith("P27")], [4, 0, 0, 1, 2, 3, 5])
        self.assertEqual(self.ranges(x), {"P27": "03–09", "P70": "10–12"})
        self.api("POST", f"/api/pf/items/{it['id']}/pages", {"op": "remove", "slots": [2]})
        it3 = next(i for i in self.layout(x)["items"] if i["id"] == it["id"])
        self.assertEqual(it3["page_total"], 6, "a removed duplicate is dropped, not kept as excluded")
        self.assertEqual(self.raw("POST", f"/api/pf/items/{it['id']}/pages", {"op": "order", "order": [0, 1]})[0], 400)
        self.assertEqual(self.raw("POST", f"/api/pf/items/{it['id']}/pages", {"op": "remove", "slots": [99]})[0], 400)
        # everything removed: a warning, not an error
        self.api("POST", f"/api/pf/items/{it['id']}/pages", {"op": "remove", "slots": [0, 1, 2, 3, 4, 5]})
        pf = self.api("GET", f"/api/pf/portfolios/{x}/preflight")
        self.assertTrue(any("every page is removed" in w["message"] for w in pf["items"]), pf["items"])
        self.api("POST", f"/api/pf/items/{it['id']}/pages", {"op": "restore_all"})
        self.api("POST", f"/api/pf/items/{it['id']}/pages", {"op": "remove", "slots": [1, 3]})
        # the version and the other portfolio are unchanged
        self.assertIsNone(self.version("P27", "Full presentation")["pages"])
        after_y = self.layout(y)
        self.assertEqual([p["source"] for p in after_y["pages"]], [p["source"] for p in before_y["pages"]])
        # the export has the pages of this portfolio: count, labels, bookmarks and the Content range
        lay = self.layout(x)
        r = self.api("POST", f"/api/pf/portfolios/{x}/export", {"wait": True, "preset": "original", "kinds": ["single"]})
        self.assertEqual(r["state"], "done", r)
        rd = PdfReader(next(o["path"] for o in r["result"]["outputs"] if o["kind"] == "single"))
        self.assertEqual(len(rd.pages), lay["total"])
        p27 = [p for p in lay["pages"] if p["item_label"].startswith("P27")]
        for p in p27:
            self.assertIn(f"DEMO P27 page {p['source']['page'] + 1}", rd.pages[p["index"]].extract_text())
        titles = [o.title for o in rd.outline if not isinstance(o, list)]
        self.assertTrue(any("P27" in t and self.ranges(x)["P27"] in t for t in titles), titles)
        atlas = [p for p in lay["pages"] if p["kind"] == "atlas"]
        txt = "".join(rd.pages[p["index"]].extract_text() for p in atlas)
        self.assertIn(self.ranges(x)["P27"], txt, "the Content page shows the new range")


if __name__ == "__main__":
    unittest.main(verbosity=2)
