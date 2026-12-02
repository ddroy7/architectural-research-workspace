"""Housekeeping of Portfolio Studio (dr/pfhouse.py): grouped exports, bulk trash, export folders
removed with their records, storage report, approved copies of clean PDFs. DEMO data only.

    python3 tests/test_pfhouse.py

A temporary ResearchWorkspace folder and server. The "Illustrator file" is a DEMO stand-in (never opened); the clean PDFs
are DEMO PDFs registered the way dr/pfclean.py registers them (setting pf_generated), so Illustrator is not needed.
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


class House(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="dr-house-")
        cls.root = os.path.join(cls.tmp, "ResearchWorkspace")
        cls.folder = os.path.join(cls.tmp, "DEMO Project list", "1.DEMO spaceD")
        os.makedirs(cls.folder)
        os.makedirs(cls.root)
        cls.ai = os.path.join(cls.folder, "DEMO spaceD.ai")
        open(cls.ai, "wb").write(b"%PDF-1.4 DEMO stand-in for an Illustrator file\n")
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        cls.port = s.getsockname()[1]
        s.close()
        env = dict(os.environ, DR_ROOT=cls.root, DR_OPEN_CMD="true", DR_PLACE_INTERVAL="0", DR_WD_INTERVAL="60", DR_ZOTERO_INTERVAL="60")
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

    def generated(self, pid, name, text, no):
        """A DEMO clean PDF in generated/<ID>/, linked as a version and recorded as pfclean records it."""
        gdir = os.path.join(self.root, "Data", "Portfolio Studio", "generated", "P90")
        os.makedirs(gdir, exist_ok=True)
        path = os.path.join(gdir, name)
        demo_pdf(path, [text])
        p = self.api("POST", f"/api/pf/projects/{pid}/files", {"path": path, "mode": "linked", "make_version": True, "version_name": f"V{no:02d} Clean"})
        f = next(x for x in p["files"] if x["path"] == path)
        con = sqlite3.connect(os.path.join(self.root, "Data", "research.db"))
        row = con.execute("SELECT value FROM settings WHERE key='pf_generated'").fetchone()
        gen = json.loads(row[0]) if row else {}
        gen[str(f["id"])] = {"atlas_id": "P90", "project_id": pid, "version_no": no, "clean": {"status": "cleaned", "removed": []},
                             "parts": [{"path": self.ai, "filename": os.path.basename(self.ai), "artboards": [1], "sha256": sha(self.ai),
                                       "size": os.path.getsize(self.ai), "mtime": os.path.getmtime(self.ai), "modified": "2026-11-30"}],
                             "kept_near_bottom": [], "recovered": [], "fonts": [], "fonts_missing": [], "check": {}, "generated_at": "2026-11-30T20:00:00",
                             "pages": 1, "sizes_mm": [[420, 297]], "pdf_sha256": sha(path)}
        con.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('pf_generated', ?)", (json.dumps(gen),))
        con.commit()
        con.close()
        return f["id"], path

    def test_exports_trash_storage(self):
        pid = self.api("POST", "/api/pf/projects", {"atlas_id": "P90", "name": "DEMO Lighthouse Studio"})["id"]
        pdfp = os.path.join(self.folder, "DEMO own.pdf")
        demo_pdf(pdfp, ["DEMO page one", "DEMO page two"])
        self.api("PATCH", "/api/pf/settings", {"keep_approved_copies": True})
        p = self.api("POST", f"/api/pf/projects/{pid}/files", {"path": pdfp, "mode": "linked", "make_version": True, "version_name": "Full"})
        vid = p["versions"][0]["id"]
        port = self.api("POST", "/api/pf/portfolios", {"name": "DEMO housekeeping"})
        for it in port["items"]:
            if it["kind"] == "atlas":
                self.api("DELETE", f"/api/pf/items/{it['id']}")
        self.api("POST", f"/api/pf/portfolios/{port['id']}/items", {"kind": "project", "version_id": vid})
        lst = self.api("GET", "/api/pf/portfolios?details=1")
        row = next(r for r in lst if r["id"] == port["id"])
        self.assertEqual((row["n_projects"], row["pages"], row["last_export"]), (1, 4, None), "covers counted, two project pages")
        r = self.api("POST", f"/api/pf/portfolios/{port['id']}/export", {"wait": True, "preset": "original", "kinds": ["single", "spread"]})
        self.assertEqual(r["state"], "done", r)
        groups = self.api("GET", "/api/pf/exports/groups")["groups"]
        self.assertEqual(len(groups), 1, "single and spread of one run are one entry")
        g = groups[0]
        self.assertEqual(([f["kind"] for f in g["files"]], g["page_mm"], g["inside"]), (["single", "spread"], [420.0, 297.0], True))
        folder = g["folder"]
        self.assertTrue(os.path.isdir(folder))
        self.assertIsNotNone(next(x for x in self.api("GET", "/api/pf/portfolios?details=1") if x["id"] == port["id"])["last_export"])
        # into the trash as one run; the storage report counts it
        self.api("POST", "/api/pf/exports/trash", {"ids": [f["id"] for f in g["files"]]})
        self.assertEqual(self.api("GET", "/api/pf/exports/groups")["groups"], [])
        st = self.api("GET", "/api/pf/storage")
        self.assertEqual(st["exports_in_trash"]["runs"], 1)
        self.assertGreater(st["exports_in_trash"]["size"], 0)
        # restore both, trash again, then delete for good: the whole folder goes (manifest included)
        items = [{"kind": "export", "id": f["id"]} for f in g["files"]]
        self.assertEqual(len(self.api("POST", "/api/pf/trash/bulk", {"action": "restore", "items": items})["done"]), 2)
        self.assertEqual(len(self.api("GET", "/api/pf/exports/groups")["groups"]), 1)
        self.api("POST", "/api/pf/exports/trash", {"ids": [f["id"] for f in g["files"]]})
        res = self.api("POST", "/api/pf/trash/bulk", {"action": "purge", "items": items, "confirm": True})
        self.assertEqual((len(res["done"]), res["failed"]), (2, []))
        self.assertFalse(os.path.exists(folder), "the export folder (manifest too) is removed with its last record")
        self.assertTrue(os.path.isfile(pdfp), "the linked original is untouched")
        # an approved copy of the user's own PDF is kept; a clean PDF made by Portfolio Studio gets none
        appr = os.path.join(self.root, "Data", "Portfolio Studio", "approved")
        self.assertTrue(any(n.endswith(".pdf") for n in os.listdir(appr)), "own PDF: approved copy kept")
        gdir = os.path.join(self.root, "Data", "Portfolio Studio", "generated", "P90")
        os.makedirs(gdir, exist_ok=True)
        clean = os.path.join(gdir, "P90_DEMO_V01_Clean.pdf")
        demo_pdf(clean, ["DEMO clean"])
        n_before = len(os.listdir(appr))
        self.api("POST", f"/api/pf/projects/{pid}/files", {"path": clean, "mode": "linked", "make_version": True, "version_name": "V01 Clean"})
        self.assertEqual(len(os.listdir(appr)), n_before, "no approved copy of a clean PDF")
        self.assertEqual(self.api("GET", "/api/pf/storage")["clean_duplicates"]["n"], 0)
        bad = self.api("POST", "/api/pf/trash/bulk", {"action": "dance", "items": items}, expect=400)
        self.assertIn("error", bad)


if __name__ == "__main__":
    unittest.main(verbosity=2)
