"""Portfolio Library (dr/pflibrary.py). DEMO folders only.

    python3 tests/test_pflibrary.py

A temporary ResearchWorkspace folder, a DEMO "OneDrive-Personal" folder and a server. The clean PDFs are DEMO PDFs
registered the way dr/pfclean.py registers them (setting pf_generated), so Illustrator is not needed.
"""
import hashlib
import http.client
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from make_demo_portfolio import pdf as demo_pdf  # noqa: E402


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def tree(folder):
    out = {}
    for d, _, fs in os.walk(folder):
        for f in fs:
            p = os.path.join(d, f)
            out[p] = (os.path.getsize(p), os.path.getmtime(p), sha(p))
    return out


class Library(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="dr-library-")
        cls.root = os.path.join(cls.tmp, "ResearchWorkspace")
        cls.od = os.path.join(cls.tmp, "OneDrive-Personal")
        cls.folder = os.path.join(cls.od, "DEMO Project list", "1.DEMO spaceD")
        os.makedirs(cls.folder)
        os.makedirs(os.path.join(cls.root, "Data"))
        cls.ai = os.path.join(cls.folder, "DEMO spaceD.ai")
        open(cls.ai, "wb").write(b"%PDF-1.4 DEMO stand-in for an Illustrator file\n")
        cls.lib = os.path.join(cls.od, "Portfolio Library")
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        cls.port = s.getsockname()[1]
        s.close()
        env = dict(os.environ, DR_ROOT=cls.root, DR_OPEN_CMD="true", DR_PLACE_INTERVAL="0", DR_LIBRARY_INTERVAL="0",
                   DR_LIBRARY_ROOT=cls.lib, DR_WD_INTERVAL="60", DR_ZOTERO_INTERVAL="60")
        cls.proc = subprocess.Popen([sys.executable, os.path.join(SERVER, "main.py"), "--port", str(cls.port), "--no-browser"],
                                    env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", cls.port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        time.sleep(0.3)
        cls.cookie = "dr_session=" + open(os.path.join(cls.root, "Data", "session.key")).read().strip()

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(10)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def api(self, method, path, body=None, expect=200):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        h = {"Host": "localhost:%d" % self.port, "Cookie": self.cookie}
        data = json.dumps(body).encode() if body is not None else None
        if data:
            h["Content-Type"] = "application/json"
        c.request(method, path, data, h)
        r = c.getresponse()
        payload = r.read()
        self.assertEqual(r.status, expect, payload[:400])
        return json.loads(payload) if payload else None

    def setting(self, key, value=None):
        con = sqlite3.connect(os.path.join(self.root, "Data", "research.db"))
        if value is None:
            row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            con.close()
            return json.loads(row[0]) if row else None
        con.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, json.dumps(value)))
        con.commit()
        con.close()

    def placed_clean(self, pid, name, text, no, status):
        """A DEMO clean PDF that an earlier step put into the user's project folder (as pfplace did on 30 Nov)."""
        path = os.path.join(self.folder, name)
        demo_pdf(path, [text])
        p = self.api("POST", f"/api/pf/projects/{pid}/files", {"path": path, "mode": "linked", "make_version": True, "version_name": f"V{no:02d} Clean"})
        f = next(x for x in p["files"] if x["path"] == path)
        v = next(x for x in p["versions"] if x["file_id"] == f["id"])
        gen = self.setting("pf_generated") or {}
        gen[str(f["id"])] = {"atlas_id": "P90", "project_id": pid, "version_no": no, "version_id": v["id"], "clean": {"status": "cleaned", "removed": []},
                             "parts": [{"path": self.ai, "filename": os.path.basename(self.ai), "artboards": [no], "sha256": sha(self.ai),
                                       "size": os.path.getsize(self.ai), "mtime": os.path.getmtime(self.ai)}],
                             "generated_at": "2026-11-30T20:00:00", "kept_near_bottom": [], "recovered": [], "fonts": [], "fonts_missing": [], "check": {}, "pages": 1, "sizes_mm": [[420, 297]]}
        self.setting("pf_generated", gen)
        audit = self.setting("pf_audit") or {"projects": {"P90": {"versions": []}}}
        audit["projects"]["P90"]["versions"].append({"version_id": v["id"], "status": status, "source_file": self.ai, "artboards": [no]})
        self.setting("pf_audit", audit)
        return f["id"], v["id"], path

    def test_library(self):
        own = tree(self.od)                       # the user's own files before anything happens
        pid = self.api("POST", "/api/pf/projects", {"atlas_id": "P90", "name": "DEMO Lighthouse Studio: tower"})["id"]
        self.api("POST", "/api/pf/projects", {"atlas_id": "P91", "name": "DEMO second project"})
        fid1, vid1, p1 = self.placed_clean(pid, "P90_DEMO_spaceD_V01_Clean.pdf", "DEMO verified", 1, "verified")
        fid2, vid2, p2 = self.placed_clean(pid, "P90_DEMO_spaceD_V02_Clean.pdf", "DEMO not matching", 2, "mismatch")
        before = {p: sha(p) for p in (p1, p2)}
        approved = os.path.join(self.root, "Data", "Portfolio Studio", "approved")
        copies = lambda: sorted(f for f in os.listdir(approved) if f.endswith(".pdf")) if os.path.isdir(approved) else []
        old_copies = copies()                       # made before the library existed (as on the user's data)
        # 1. folders
        r = self.api("POST", "/api/pf/library/setup")
        self.assertEqual(r["projects"], 2)
        for sub in ("01 — Projects", "02 — Covers/Front Covers", "02 — Covers/Back Covers", "03 — Additional Pages/CV and Resume",
                    "03 — Additional Pages/Introduction", "03 — Additional Pages/Research", "03 — Additional Pages/Dividers",
                    "04 — Content Templates", "05 — Portfolio Exports", "06 — Pending Review"):
            self.assertTrue(os.path.isdir(os.path.join(self.lib, sub)), sub)
        pdir = os.path.join(self.lib, "01 — Projects", "P90 DEMO Lighthouse Studio- tower")
        self.assertTrue(os.path.isdir(pdir), os.listdir(os.path.join(self.lib, "01 — Projects")))
        # 2. dry run changes nothing
        r = self.api("POST", "/api/pf/library/migrate", {"dry": True})
        self.assertEqual(sorted(x["result"] for x in r["projects"]), ["would copy", "would copy"])
        self.assertEqual(os.listdir(pdir), [])
        # 3. migrate: verified to Projects, the other to Pending Review; records point at the copies
        r = self.api("POST", "/api/pf/library/migrate", {})
        res = {x["vid"]: x for x in r["projects"]}
        self.assertEqual(res[vid1]["to"], os.path.join(pdir, "P90_DEMO_spaceD_V01_Clean.pdf"))
        self.assertIn("06 — Pending Review", res[vid2]["to"])
        for p, h in before.items():
            self.assertEqual(sha(p), h, "the earlier copy in the user's folder is untouched")
        self.assertEqual(sha(res[vid1]["to"]), before[p1])
        pr = self.api("GET", f"/api/pf/projects/{pid}")
        self.assertEqual({f["id"]: f["abs_path"] for f in pr["files"] if f["id"] in (fid1, fid2)},
                         {fid1: res[vid1]["to"], fid2: res[vid2]["to"]})
        self.assertTrue(all(v["state"] == "ok" for v in pr["versions"]), "same content: still approved")
        # a second run copies nothing
        r = self.api("POST", "/api/pf/library/migrate", {})
        self.assertEqual(r["projects"], [])
        # 4. what the project shows
        lp = self.api("GET", "/api/pf/library/projects/P90")
        info = {x["version_id"]: x for x in lp["presentations"]}
        self.assertEqual((info[vid1]["approval"], info[vid2]["approval"]), ("approved", "pending"))
        self.assertEqual(info[vid1]["source_ai"], self.ai)
        self.assertEqual(info[vid1]["project_folder"], self.folder)
        self.assertEqual(info[vid1]["sha256"], before[p1])
        self.assertEqual(info[vid1]["pages"], 1)
        for what in ("pdf", "ai", "folder"):
            self.api("POST", "/api/pf/library/projects/P90/open", {"what": what, "version_id": vid1})
        self.api("POST", "/api/pf/library/projects/P90/open", {"what": "library"})
        # 5. approving a pending one moves it inside the library (one copy)
        pending = info[vid2]["pdf"]
        self.api("POST", f"/api/pf/library/versions/{vid2}/approve")
        self.assertFalse(os.path.exists(pending))
        lp = self.api("GET", "/api/pf/library/projects/P90")
        info = {x["version_id"]: x for x in lp["presentations"]}
        self.assertEqual((info[vid2]["approval"], os.path.dirname(info[vid2]["pdf"])), ("approved", pdir))
        # 6. The user saves over the PDF with the same name: seen as changed, waits for approval
        lib1 = info[vid1]["pdf"]
        time.sleep(1.1)
        demo_pdf(lib1, ["DEMO updated in Illustrator", "DEMO second page"])
        r = self.api("POST", "/api/pf/library/check")
        self.assertIn(fid1, r["changed"])
        v = next(x for x in self.api("GET", f"/api/pf/projects/{pid}")["versions"] if x["id"] == vid1)
        self.assertEqual(v["state"], "changed")
        self.api("POST", f"/api/pf/versions/{vid1}/accept")
        v = next(x for x in self.api("GET", f"/api/pf/projects/{pid}")["versions"] if x["id"] == vid1)
        self.assertEqual(v["state"], "ok")
        # trusted name: approved automatically
        self.api("PATCH", "/api/pf/library", {"trusted": ["P90_DEMO_spaceD_V01_Clean.pdf"]})
        time.sleep(1.1)
        demo_pdf(lib1, ["DEMO trusted update"])
        r = self.api("POST", "/api/pf/library/check")
        self.assertIn(vid1, r["auto_approved"])
        # 7. no approved copy was made of a library file (accepting a change included)
        self.assertEqual(copies(), old_copies)
        # 8. add another version from a PDF elsewhere: one copy in the library
        other = os.path.join(self.tmp, "DEMO elsewhere.pdf")
        demo_pdf(other, ["DEMO another layout"])
        self.api("POST", "/api/pf/library/projects/P90/add", {"path": other, "name": "V03 DEMO alternative"})
        self.assertTrue(os.path.exists(os.path.join(pdir, "DEMO elsewhere.pdf")))
        self.api("POST", "/api/pf/library/projects/P90/add", {"path": other, "name": "V04 same content"})
        self.assertEqual(sorted(f for f in os.listdir(pdir) if f.endswith(".pdf")),
                         ["DEMO elsewhere.pdf", "P90_DEMO_spaceD_V01_Clean.pdf", "P90_DEMO_spaceD_V02_Clean.pdf"], "identical content stored once")
        # 9. replace: warns when portfolios use it
        po = self.api("POST", "/api/pf/portfolios", {"name": "DEMO portfolio"})
        self.api("POST", f"/api/pf/portfolios/{po['id']}/items", {"kind": "project", "version_id": vid1})
        w = self.api("POST", f"/api/pf/library/versions/{vid1}/replace", {"path": other})
        self.assertTrue(w["needs_confirm"])
        self.assertEqual([x["name"] for x in w["portfolios"]], ["DEMO portfolio"])
        self.assertTrue(w["warning"])
        self.api("POST", f"/api/pf/library/versions/{vid1}/replace", {"path": other, "confirm": True, "snapshot": True})
        self.assertEqual(len(copies()), len(old_copies) + 1, "only the snapshot the user asked for")
        # 10. library away (drive or OneDrive not there): a warning, not "missing"
        away = self.lib + " (away)"
        os.rename(self.lib, away)
        try:
            self.assertEqual(self.api("POST", "/api/pf/library/check"), {"available": False})
            self.api("POST", "/api/pf/files/check")
            vs = self.api("GET", f"/api/pf/projects/{pid}")["versions"]
            self.assertNotIn("missing", {v["state"] for v in vs})
        finally:
            os.rename(away, self.lib)
        # 11. the manifest lists the old copies in the user's folder as "elsewhere", never as removable
        man = self.api("GET", "/api/pf/library/manifest")
        old = {i["path"]: i for i in man["items"] if i["path"] in (p1, p2)}
        self.assertEqual(list(old), [p2], "listed only while an identical copy is in the library (V01 was edited there since)")
        self.assertEqual((old[p2]["where"], old[p2]["safe"]), ("elsewhere", False))
        r = self.api("POST", "/api/pf/library/cleanup", {"paths": [p2], "approved_by": "DEMO"})
        self.assertEqual(r["removed"], [])
        self.assertTrue(os.path.exists(p2))
        # 11b. an approved copy of a version whose PDF is the user's own file outside the library is kept (change control)
        outside = os.path.join(self.folder, "DEMO own drawing.pdf")
        demo_pdf(outside, ["DEMO own drawing"])
        pr = self.api("POST", f"/api/pf/projects/{pid}/files", {"path": outside, "mode": "linked", "make_version": True, "version_name": "DEMO own"})
        vo = next(v for v in pr["versions"] if v["name"] == "DEMO own")
        own_copy = os.path.join(approved, sha(outside) + ".pdf")
        self.assertTrue(os.path.exists(own_copy))
        item = next(i for i in self.api("GET", "/api/pf/library/manifest")["items"] if i["path"] == own_copy)
        self.assertFalse(item["safe"], item)
        # 12. a new clean PDF goes to the library, never into the user's folder
        gdir = os.path.join(self.root, "Data", "Portfolio Studio", "generated", "P90")
        os.makedirs(gdir, exist_ok=True)
        g = os.path.join(gdir, "P90_DEMO_spaceD_V09_Clean.pdf")
        demo_pdf(g, ["DEMO new clean"])
        pr = self.api("POST", f"/api/pf/projects/{pid}/files", {"path": g, "mode": "linked", "make_version": True, "version_name": "V09 Clean"})
        f = next(x for x in pr["files"] if x["path"] == g)
        gen = self.setting("pf_generated")
        gen[str(f["id"])] = {"atlas_id": "P90", "project_id": pid, "version_no": 9, "clean": {"status": "cleaned", "removed": []},
                             "parts": [{"path": self.ai, "filename": os.path.basename(self.ai), "artboards": [9], "sha256": sha(self.ai),
                                       "size": os.path.getsize(self.ai), "mtime": os.path.getmtime(self.ai)}], "generated_at": "2026-12-01T10:00:00", "kept_near_bottom": [], "recovered": [], "fonts": [], "fonts_missing": [], "check": {}, "pages": 1, "sizes_mm": [[420, 297]]}
        self.setting("pf_generated", gen)
        r = self.api("POST", "/api/pf/place/run")
        self.assertEqual(os.path.dirname(r["placed"][0]["to"]), pdir)
        # 13. colour-managed page image (macOS) for previews, cached
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        c.request("GET", f"/api/pf/files/{fid2}/page.png?page=0&w=300", headers={"Host": "localhost:%d" % self.port, "Cookie": self.cookie})
        r = c.getresponse()
        data = r.read()
        self.assertEqual((r.status, data[:8]), (200, b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(int.from_bytes(data[16:20], "big"), 300, "as wide as asked")
        # 13b. final exports go to 05 — Portfolio Exports (built inside the app, copied when finished, checked by hash)
        exp_dir = os.path.join(self.lib, "05 — Portfolio Exports")
        st = self.api("GET", "/api/pf/library")["exports"]
        self.assertEqual((st["folder"], st["where"], st["note"]), (exp_dir, "library", None))
        for it in self.api("GET", f"/api/pf/portfolios/{po['id']}")["items"]:
            if it["kind"] == "atlas":                  # no Atlas master in this DEMO root
                self.api("DELETE", f"/api/pf/items/{it['id']}")
        r = self.api("POST", f"/api/pf/portfolios/{po['id']}/export", {"wait": True, "kinds": ["single"]})
        res = r.get("result", r)
        self.assertEqual(os.path.dirname(res["folder"]), exp_dir, res)
        self.assertIsNone(res["export_note"])
        out = res["outputs"][0]["path"]
        self.assertEqual((os.path.dirname(out), sha(out)), (res["folder"], res["outputs"][0]["sha256"]))
        self.assertTrue(os.path.isfile(os.path.join(res["folder"], "manifest.json")))
        built = os.path.join(self.root, "Data", "Portfolio Studio", "exports")
        self.assertEqual([d for d in os.listdir(built) if not d.startswith(".")] if os.path.isdir(built) else [], [], "no second copy inside the app")
        ex = self.api("GET", "/api/pf/exports")
        self.assertIn(out, [e["path"] for e in (ex if isinstance(ex, list) else ex.get("exports", ex.get("items", [])))])
        # another folder the user chooses
        mine = os.path.join(self.tmp, "DEMO chosen exports")
        os.makedirs(mine)
        self.api("PATCH", "/api/pf/library", {"exports": "/no/such/folder"}, expect=400)
        self.api("PATCH", "/api/pf/library", {"exports": mine})
        res = self.api("POST", f"/api/pf/portfolios/{po['id']}/export", {"wait": True, "kinds": ["single"]})
        res = res.get("result", res)
        self.assertEqual(os.path.dirname(res["folder"]), mine)
        # the chosen folder is gone (a drive not attached): the export stays in the app, with a note
        os.rename(mine, mine + " (away)")
        res = self.api("POST", f"/api/pf/portfolios/{po['id']}/export", {"wait": True, "kinds": ["single"]})
        res = res.get("result", res)
        self.assertEqual(os.path.dirname(res["folder"]), built)
        self.assertIn("not reachable", res["export_note"])
        self.assertTrue(os.path.isfile(res["outputs"][0]["path"]))
        self.api("PATCH", "/api/pf/library", {"exports": ""})
        self.assertEqual(self.api("GET", "/api/pf/library")["exports"]["folder"], exp_dir)
        # 14. the user's own files: nothing changed, nothing removed (the library and the DEMO stand-ins aside)
        after = tree(self.od)
        for p, facts in own.items():
            self.assertEqual(after.get(p), facts, p)

    def test_z_design_presentation(self):          # runs after test_library (same server)
        """A presentation made with the design workflow: .ai and PDF with the same name, PDF in the project's library
        folder, waiting for the user's approval; the .ai is found as its source; re-saving the PDF marks it changed."""
        pid = self.api("POST", "/api/pf/projects", {"atlas_id": "P92", "name": "DEMO design trial"})["id"]
        self.api("POST", "/api/pf/library/setup")
        lib_dir = os.path.join(self.lib, "01 — Projects", "P92 DEMO design trial")
        src_dir = os.path.join(self.od, "DEMO Presentation Sources", "P92 DEMO design trial")
        os.makedirs(src_dir, exist_ok=True)
        ai = os.path.join(src_dir, "P92_DEMO_V03_Narrative.ai")
        open(ai, "wb").write(b"%PDF-1.4 DEMO stand-in for an Illustrator working file\n")
        pdf = os.path.join(lib_dir, "P92_DEMO_V03_Narrative.pdf")
        demo_pdf(pdf, ["DEMO page 1", "DEMO page 2", "DEMO page 3", "DEMO page 4"])
        self.api("POST", f"/api/pf/projects/{pid}/files", {"path": ai, "mode": "linked", "label": "DEMO Illustrator working file"})
        # 1. the route of the running server: a project file with a version stays pending
        p = self.api("POST", f"/api/pf/projects/{pid}/files", {"path": pdf, "mode": "linked", "label": "Portfolio Library",
                                                               "make_version": True, "version_name": "V03 Narrative (DEMO)"})
        v = next(x for x in p["versions"] if x["name"] == "V03 Narrative (DEMO)")
        pres = self.api("GET", "/api/pf/library/projects/P92")["presentations"]
        x = next(r for r in pres if r["version_id"] == v["id"])
        self.assertEqual(x["approval"], "pending")
        self.assertEqual(x["source_ai"], ai)
        self.assertEqual(x["pages"], 4)
        self.assertTrue(os.path.isfile(pdf), "the PDF stays where it was saved")
        # 2. "Add another version" with approval pending (the design workflow) keeps it pending; without, approved
        pdf2 = os.path.join(lib_dir, "P92_DEMO_V04_Other.pdf")
        demo_pdf(pdf2, ["DEMO other"])
        self.api("POST", "/api/pf/library/projects/P92/add", {"path": pdf2, "name": "V04 (DEMO)", "approval": "pending",
                                                              "source_ai": ai, "notes": "DEMO note"})
        pres = self.api("GET", "/api/pf/library/projects/P92")["presentations"]
        y = next(r for r in pres if r["version"] == "V04 (DEMO)")
        self.assertEqual(y["approval"], "pending")
        self.assertEqual(y["source_ai"], ai)
        self.api("POST", f"/api/pf/library/versions/{y['version_id']}/approve")
        y = next(r for r in self.api("GET", "/api/pf/library/projects/P92")["presentations"] if r["version"] == "V04 (DEMO)")
        self.assertEqual(y["approval"], "approved")
        self.assertTrue(os.path.isfile(pdf2), "approving in 01 — Projects does not move the file")
        # 3. Illustrator saves the PDF again under the same name: the change is detected, the version waits
        time.sleep(1.1)
        demo_pdf(pdf, ["DEMO page 1 changed", "DEMO page 2", "DEMO page 3", "DEMO page 4"])
        self.api("POST", "/api/pf/library/check")
        x = next(r for r in self.api("GET", "/api/pf/library/projects/P92")["presentations"] if r["version_id"] == v["id"])
        self.assertEqual(x["state"], "changed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
