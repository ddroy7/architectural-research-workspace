"""Clean project PDFs moved into the project's own folder (dr/pfplace.py). DEMO folders only.

    python3 tests/test_pfplace.py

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


class Place(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="dr-place-")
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

    def test_place_in_project_folder(self):
        ai_before = sha(self.ai)
        pid = self.api("POST", "/api/pf/projects", {"atlas_id": "P90", "name": "DEMO Lighthouse Studio"})["id"]
        fid1, g1 = self.generated(pid, "P90_DEMO_spaceD_V01_Clean.pdf", "DEMO clean one", 1)
        # a file of the user's with the same name but other content is already in the folder
        mine = os.path.join(self.folder, "P90_DEMO_spaceD_V01_Clean.pdf")
        demo_pdf(mine, ["DEMO the user's own file"])
        mine_sha = sha(mine)
        g1_sha = sha(g1)
        r = self.api("POST", "/api/pf/place/run")
        self.assertEqual(len(r["placed"]), 1, r)
        dst = r["placed"][0]["to"]
        self.assertEqual(os.path.basename(dst), "P90_DEMO_spaceD_V02_Clean.pdf", "a taken name gets the next number")
        self.assertEqual(os.path.dirname(dst), self.folder, "next to the Illustrator file")
        self.assertEqual(sha(mine), mine_sha, "the user's own file is not overwritten")
        self.assertEqual(sha(dst), g1_sha, "the moved PDF is the same PDF")
        self.assertFalse(os.path.exists(g1), "moved: the PDF is no longer kept in generated/")
        self.assertFalse(any(n.endswith(".part") for n in os.listdir(self.folder)), "no temporary file left")
        p = self.api("GET", f"/api/pf/projects/{pid}")
        f = next(x for x in p["files"] if x["id"] == fid1)
        self.assertEqual((f["abs_path"], f["available"]), (dst, 1), "the record is linked to the copy in the project folder")
        v = next(x for x in p["versions"] if x["file_id"] == fid1)
        self.assertEqual(v["state"], "ok", "the version stays approved (same content)")
        # a second round changes nothing
        self.assertEqual(self.api("POST", "/api/pf/place/run")["placed"], [])
        # a second clean PDF, and one whose name is free
        fid2, _ = self.generated(pid, "P90_DEMO_spaceD_V03_Clean.pdf", "DEMO clean two", 3)
        r = self.api("POST", "/api/pf/place/run")
        self.assertEqual([os.path.basename(x["to"]) for x in r["placed"]], ["P90_DEMO_spaceD_V03_Clean.pdf"])
        # switched off: nothing is copied
        self.api("PATCH", "/api/pf/place", {"enabled": False})
        self.assertFalse(self.api("GET", "/api/pf/place")["settings"]["enabled"])
        self.api("PATCH", "/api/pf/place", {"enabled": True})
        self.assertEqual(sha(self.ai), ai_before, "the Illustrator file is unchanged")
        self.assertEqual(sorted(os.listdir(self.folder)), sorted(["DEMO spaceD.ai", "P90_DEMO_spaceD_V01_Clean.pdf",
                                                                 "P90_DEMO_spaceD_V02_Clean.pdf", "P90_DEMO_spaceD_V03_Clean.pdf"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
