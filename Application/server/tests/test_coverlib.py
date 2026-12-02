"""Cover Library: import of existing covers with their details, archive, duplicate, matching sets, and front and back
covers chosen independently or as a set in temporary portfolios, checked in the exported PDF.

    python3 tests/test_coverlib.py

A temporary ResearchWorkspace folder and server; the covers are generated DEMO PDFs.
"""
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.dirname(HERE)
MAIN = os.path.join(SERVER, "main.py")
sys.path.insert(0, SERVER)
sys.path.insert(0, os.path.join(SERVER, "vendor"))
from dr import pftool  # noqa: E402
from pypdf import PdfReader  # noqa: E402

MM = 25.4 / 72


def cover(path, text, fill, w=420, h=297):
    pftool.overlay(path, [{"w_mm": w, "h_mm": h, "ops": [
        {"op": "rect", "x": 0, "y": 0, "w": w, "h": h, "fill": fill},
        {"op": "text", "x": 30, "y": 60, "text": text, "font": "HelveticaNeue-Bold", "size_pt": 36, "fill": "#FFFFFF"}]}])


class CoverLibrary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="dr-covers-")
        cls.root = os.path.join(cls.tmp, "ResearchWorkspace")
        inv_dir = os.path.join(cls.tmp, "DEMO Existing Covers")
        os.makedirs(os.path.join(inv_dir, "Front Covers"))
        os.makedirs(os.path.join(inv_dir, "Back Covers"))
        os.makedirs(cls.root)
        cover(os.path.join(inv_dir, "Front Covers", "F01.pdf"), "DEMO FRONT ONE", "#333333")
        cover(os.path.join(inv_dir, "Front Covers", "F02.pdf"), "DEMO FRONT TWO", "#1554E8")
        cover(os.path.join(inv_dir, "Front Covers", "F03 A4.pdf"), "DEMO FRONT A4", "#0E6B3A", 297, 210)
        cover(os.path.join(inv_dir, "Back Covers", "B01.pdf"), "DEMO BACK ONE", "#222222")
        cover(os.path.join(inv_dir, "Back Covers", "B02.pdf"), "DEMO BACK TWO", "#7A1F1F")
        cls.project_pdf = os.path.join(cls.tmp, "DEMO project.pdf")
        cover(cls.project_pdf, "DEMO PROJECT PAGE", "#888888")
        mk = lambda i, side, f, ver, notes=(): {"id": i, "side": side, "name": f"DEMO {side} {i}", "version": ver, "file": f,
                                                "source": f"/DEMO/source {i}.pdf", "source_page": 1, "source_modified": "2020-10-26",
                                                "w_mm": 420.0, "h_mm": 297.0, "also_in": ["/DEMO/other.pdf"], "notes": list(notes)}
        inv = {"covers": [mk("F01", "front", "Front Covers/F01.pdf", "2015-2020", ["dates 2015-2020"]),
                          mk("F02", "front", "Front Covers/F02.pdf", "2014-2025"),
                          {**mk("F03", "front", "Front Covers/F03 A4.pdf", "A4"), "w_mm": 297.0, "h_mm": 210.0},
                          mk("B01", "back", "Back Covers/B01.pdf", "2020"), mk("B02", "back", "Back Covers/B02.pdf", "2014-2025")],
               "sets": [{"name": "DEMO set one", "front": "F01", "back": "B01", "source": "/DEMO/source F01.pdf"},
                        {"name": "DEMO set two", "front": "F02", "back": "B02", "source": "/DEMO/source F02.pdf"}]}
        cls.inventory = os.path.join(inv_dir, "inventory.json")
        json.dump(inv, open(cls.inventory, "w"))
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        cls.port = s.getsockname()[1]
        s.close()
        env = dict(os.environ, DR_ROOT=cls.root, DR_OPEN_CMD="true", DR_WD_INTERVAL="60", DR_ZOTERO_INTERVAL="60")
        env.pop("DR_DATA", None)
        cls.proc = subprocess.Popen([sys.executable, MAIN, "--port", str(cls.port), "--no-browser"], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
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
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def api(self, method, path, body=None, expect=200):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=600)
        h = {"Host": "localhost:%d" % self.port, "Cookie": self.cookie}
        data = json.dumps(body).encode() if body is not None else None
        if data:
            h["Content-Type"] = "application/json"
        c.request(method, path, data, h)
        r = c.getresponse()
        payload = r.read()
        c.close()
        self.assertEqual(r.status, expect, payload[:600])
        return json.loads(payload) if payload else None

    def lib(self, archived=False):
        return self.api("GET", "/api/pf/cover-library" + ("?archived=1" if archived else ""))

    def by(self, code):
        return next(c for c in self.lib(True)["covers"] if c["name"].startswith(code + " "))

    def test_01_import_once_with_details(self):
        r = self.api("POST", "/api/pf/cover-library/import", {"inventory": self.inventory})
        self.assertEqual(sorted(r["added"]), ["B01", "B02", "F01", "F02", "F03"])
        self.assertEqual(r["sets_added"], ["DEMO set one", "DEMO set two"])
        again = self.api("POST", "/api/pf/cover-library/import", {"inventory": self.inventory})
        self.assertEqual((again["added"], again["sets_added"]), ([], []))
        self.assertEqual(len(again["already_there"]), 5)
        L = self.lib()
        self.assertEqual(len(L["covers"]), 5)
        f1 = self.by("F01")
        self.assertEqual((f1["side"], f1["kind"]), ("front", "pdf"))
        i = f1["info"]
        self.assertEqual((i["source_file"], i["source_page"], i["version_label"], i["w_mm"], i["h_mm"]),
                         ("/DEMO/source F01.pdf", 1, "2015-2020", 420.0, 297.0))
        self.assertEqual(i["notes"], ["dates 2015-2020"])
        self.assertEqual(i["also_in"], ["/DEMO/other.pdf"])
        self.assertEqual(self.by("B01")["side"], "back")
        # the stored copy is the same PDF and the preview serves it
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("GET", f"/api/pf/covers/{f1['id']}/preview.pdf", headers={"Host": "localhost:%d" % self.port, "Cookie": self.cookie})
        self.assertEqual(c.getresponse().read()[:5], b"%PDF-")

    def test_02_archive_duplicate_remove(self):
        f2 = self.by("F02")
        self.api("PATCH", f"/api/pf/cover-library/{f2['id']}", {"archived": True})
        self.assertNotIn(f2["id"], [c["id"] for c in self.lib()["covers"]], "archived covers are hidden")
        self.assertIn(f2["id"], [c["id"] for c in self.lib(True)["covers"]], "and shown with ?archived=1")
        self.api("PATCH", f"/api/pf/cover-library/{f2['id']}", {"archived": False})
        self.assertIn(f2["id"], [c["id"] for c in self.lib()["covers"]])
        d = self.api("POST", f"/api/pf/cover-library/{f2['id']}/duplicate")
        self.assertEqual((d["info"]["source_file"], d["info"]["version_label"]), ("/DEMO/source F02.pdf", "2014-2025 copy"))
        self.api("PATCH", f"/api/pf/cover-library/{d['id']}", {"version_label": "editable copy"})
        self.api("DELETE", f"/api/pf/covers/{d['id']}")
        self.assertNotIn(d["id"], [c["id"] for c in self.lib(True)["covers"]], "removed covers go to the trash")
        self.assertEqual(len(self.lib()["covers"]), 5)

    def test_03_sets_check_sides(self):
        f1, b1 = self.by("F01"), self.by("B01")
        self.api("POST", "/api/pf/cover-sets", {"name": "DEMO wrong", "front_id": b1["id"], "back_id": f1["id"]}, expect=400)
        s = self.api("POST", "/api/pf/cover-sets", {"name": "DEMO mixed", "front_id": f1["id"], "back_id": self.by("B02")["id"]})
        self.assertIn("DEMO mixed", [x["name"] for x in self.lib()["sets"]])
        self.api("PATCH", f"/api/pf/cover-sets/{s['id']}", {"archived": True})
        self.assertNotIn("DEMO mixed", [x["name"] for x in self.lib()["sets"]])
        self.api("DELETE", f"/api/pf/cover-sets/{s['id']}")
        self.assertEqual(len(self.lib(True)["covers"]), 5, "deleting a set keeps its covers")

    def export_covers(self, front_id, back_id, name):
        p = self.api("POST", "/api/pf/portfolios", {"name": name})
        for it in p["items"]:
            if it["kind"] not in ("cover_front", "cover_back"):
                self.api("DELETE", f"/api/pf/items/{it['id']}")
        if not getattr(CoverLibrary, "vid", None):
            pr = self.api("POST", "/api/pf/projects", {"title": "DEMO project", "name": "DEMO project"})
            pr = self.api("POST", f"/api/pf/projects/{pr['id']}/files", {"path": self.project_pdf, "mode": "linked",
                                                                        "make_version": True, "version_name": "DEMO"})
            CoverLibrary.vid = pr["versions"][0]["id"]
        self.api("POST", f"/api/pf/portfolios/{p['id']}/items", {"kind": "project", "version_id": CoverLibrary.vid})
        p = self.api("GET", f"/api/pf/portfolios/{p['id']}")
        for it in p["items"]:
            if it["kind"] == "cover_front":
                self.api("PATCH", f"/api/pf/items/{it['id']}", {"ref_id": front_id})
            if it["kind"] == "cover_back":
                self.api("PATCH", f"/api/pf/items/{it['id']}", {"ref_id": back_id})
        r = self.api("POST", f"/api/pf/portfolios/{p['id']}/export", {"wait": True, "kinds": ["single"]})
        self.assertEqual(r["state"], "done", r)
        out = next(o for o in r["result"]["outputs"] if o["kind"] == "single")["path"]
        rd = PdfReader(out)
        return p["id"], rd

    def test_04_combinations_in_temporary_portfolios(self):
        L = self.lib()
        sets = {s["name"]: s for s in L["sets"]}
        combos = [("set one", sets["DEMO set one"]["front_id"], sets["DEMO set one"]["back_id"], "DEMO FRONT ONE", "DEMO BACK ONE"),
                  ("set two", sets["DEMO set two"]["front_id"], sets["DEMO set two"]["back_id"], "DEMO FRONT TWO", "DEMO BACK TWO"),
                  ("mixed", self.by("F02")["id"], self.by("B01")["id"], "DEMO FRONT TWO", "DEMO BACK ONE"),
                  ("mixed 2", self.by("F01")["id"], self.by("B02")["id"], "DEMO FRONT ONE", "DEMO BACK TWO")]
        for label, fid, bid, ftxt, btxt in combos:
            pid, rd = self.export_covers(fid, bid, f"DEMO temporary {label}")
            first, last = rd.pages[0], rd.pages[-1]
            self.assertIn(ftxt, first.extract_text(), label)
            self.assertIn(btxt, last.extract_text(), label)
            for pg in (first, last):
                self.assertAlmostEqual(float(pg.mediabox.width) * MM, 420, delta=0.5)
                self.assertAlmostEqual(float(pg.mediabox.height) * MM, 297, delta=0.5)
            used = {c["id"]: c["used_in"] for c in self.lib()["covers"]}
            self.assertIn(pid, [u["portfolio_id"] for u in used[fid]])
            self.api("DELETE", f"/api/pf/portfolios/{pid}")

    def test_05_size_is_recorded_for_warnings(self):
        a4 = self.by("F03")
        self.assertEqual((a4["info"]["w_mm"], a4["info"]["h_mm"]), (297.0, 210.0))
        pid, rd = self.export_covers(a4["id"], self.by("B01")["id"], "DEMO temporary A4 cover")
        self.assertIn("DEMO FRONT A4", rd.pages[0].extract_text())
        self.api("DELETE", f"/api/pf/portfolios/{pid}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
