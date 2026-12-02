"""Portfolio Studio tests against a real server process and a temporary ResearchWorkspace folder.

    python3 tests/test_portfolio.py

Everything used here is generated DEMO data (a DEMO Project Atlas workbook and DEMO PDFs) in a temporary folder.
The user's real Data folder is never touched.
"""
import hashlib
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
sys.path.insert(0, HERE)
from dr import xlsx  # noqa: E402
from test_app import make_pdf  # noqa: E402

HEAD = ["ID", "Project name", "Start year", "End year", "Primary context", "Secondary context", "Work type", "Typology",
        "IND / TEAM", "Organization", "Featured", "Portfolio page", "Notes", "HEX", "Contribution detail"]


def demo_rows():
    return [HEAD,
            ["P01", "DEMO Hillside Library", "2020", "2020", "Undergraduate Academic", "", "Design", "Cultural", "IND", "DEMO University", "Pending", "", "", "#1554E8", "Individual"],
            ["P02", "DEMO Garden Terraces", "2025", "2027", "Research & Publications", "Graduate Academic", "Research", "Housing", "IND", "DEMO Tech", "No", "", "", "#944BDD", "Individual"],
            ["P05", "DEMO Timber Playground", "2019", "2019", "Competition", "", "Design-Build", "Recreational", "TEAM", "DEMO NGO", "Yes", "old.pdf pp.3-5", "", "#F54287", "Team lead"],
            ["P07", "DEMO Drawing Club", "2024", "Present", "Independent & Workshop", "", "Pending", "Pending", "TEAM", "", "Pending", "", "", "#F2B705", ""]]


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class Portfolio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="dr-pf-test-")
        cls.root = os.path.join(cls.tmp, "ResearchWorkspace")
        cls.files = os.path.join(cls.tmp, "DEMO Projects")
        os.makedirs(cls.files)
        os.makedirs(cls.root)
        cls.book = os.path.join(cls.tmp, "DEMO_Project_Atlas.xlsx")
        with open(cls.book, "wb") as f:
            f.write(xlsx.write([("Projects", demo_rows())]))
        make_pdf(os.path.join(cls.files, "demo-habitat-full.pdf"), ["DEMO habitat page %d" % i for i in range(1, 9)])
        make_pdf(os.path.join(cls.files, "demo-habitat-short.pdf"), ["DEMO short 1", "DEMO short 2"])
        make_pdf(os.path.join(cls.files, "demo-brick.pdf"), ["DEMO brick %d" % i for i in range(1, 5)])
        with open(os.path.join(cls.files, "demo-notes.xyz"), "w") as f:
            f.write("not supported")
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

    def raw(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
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
        self.assertEqual(status, expect, payload[:400])
        return json.loads(payload) if payload else None

    def proj(self, atlas_id):
        return next(p for p in self.api("GET", "/api/pf/projects")["items"] if p["atlas_id"] == atlas_id)

    # ------------------------------------------------------------------
    def test_01_import_preview_then_apply(self):
        self.api("PATCH", "/api/pf/settings", {"workbook": self.book})
        pv = self.api("POST", "/api/pf/import/preview", {})
        self.assertEqual(pv["rows"], 4)
        self.assertEqual(pv["summary"].get("add"), 4)
        self.assertEqual(self.api("GET", "/api/pf/projects")["total"], 0, "preview must not write anything")
        r = self.api("POST", "/api/pf/import/apply", {"sha256": pv["sha256"]})
        self.assertEqual((r["added"], r["total"]), (4, 4))
        p7 = self.proj("P07")
        self.assertEqual((p7["ongoing"], p7["end_year"], p7["work_type"], p7["typology"]), (1, None, "", ""), "Pending stays empty, Present is ongoing")
        p5 = self.proj("P05")
        self.assertEqual((p5["contribution"], p5["leadership"], p5["featured"], p5["source_ref"]), ("TEAM", "Team lead", "yes", "old.pdf pp.3-5"))
        self.assertEqual([p["atlas_id"] for p in self.api("GET", "/api/pf/projects?sort=id")["items"]], ["P01", "P02", "P05", "P07"])

    def test_02_sync_shows_conflicts_and_never_overwrites_silently(self):
        p1 = self.proj("P01")
        self.api("PATCH", f"/api/pf/projects/{p1['id']}", {"typology": "Habitat (edited in app)", "organization": "Edited org"})
        rows = demo_rows()
        rows[1][7] = "Space Station"           # typology changed in sheet too -> conflict
        rows[2][1] = "DEMO Garden Terraces Strategy"   # name changed only in sheet -> update
        rows.append(["P09", "DEMO New Project", "2026", "2026", "Graduate Academic", "", "Design", "Cultural", "TEAM", "", "", "", "", "", ""])
        with open(self.book, "wb") as f:
            f.write(xlsx.write([("Projects", rows)]))
        p2 = self.proj("P02")
        self.api("DELETE", f"/api/pf/projects/{self.proj('P07')['id']}")      # in trash: sheet must not revive or delete it
        pv = self.api("POST", "/api/pf/import/preview", {})
        by = {i["atlas_id"]: i for i in pv["items"]}
        self.assertEqual(by["P09"]["action"], "add")
        self.assertEqual(by["P02"]["action"], "update")
        ch = {c["field"]: c for c in by["P01"]["changes"]}
        self.assertTrue(ch["typology"]["conflict"])
        self.assertTrue(ch["organization"]["kept_edit"], "edited only in the app: kept")
        self.assertEqual(by["P07"]["action"], "deleted_in_app")
        self.assertEqual(pv["summary"]["conflicts"], 1)
        # stale preview refused
        status, _ = self.raw("POST", "/api/pf/import/apply", {"sha256": "0" * 64})
        self.assertEqual(status, 409)
        r = self.api("POST", "/api/pf/import/apply", {"sha256": pv["sha256"]})
        self.assertEqual(r["added"], 1)
        self.assertEqual(self.proj("P01")["typology"], "Habitat (edited in app)", "conflict not taken: app value stays")
        self.assertEqual(self.proj("P01")["organization"], "Edited org")
        self.assertEqual(self.api("GET", f"/api/pf/projects/{p2['id']}")["name"], "DEMO Garden Terraces Strategy")
        # taking the sheet value for the conflict, explicitly
        pv = self.api("POST", "/api/pf/import/preview", {})
        self.api("POST", "/api/pf/import/apply", {"sha256": pv["sha256"], "take_sheet": [{"atlas_id": "P01", "field": "typology"}]})
        self.assertEqual(self.proj("P01")["typology"], "Space Station")
        self.api("POST", f"/api/pf/trash/project/{self.api('GET', '/api/pf/trash')['project'][0]['id']}/restore")

    def test_03_create_duplicate_archive_ids_never_reused(self):
        p = self.api("POST", "/api/pf/projects", {"name": "DEMO Manual Project", "start_year": 2023, "context": "Professional"})
        self.assertEqual(p["atlas_id"], "P10", "next free number after the highest ID")
        d = self.api("POST", f"/api/pf/projects/{p['id']}/duplicate")
        self.assertEqual((d["atlas_id"], d["name"]), ("P11", "DEMO Manual Project (copy)"))
        self.api("PATCH", f"/api/pf/projects/{d['id']}", {"status": "archived"})
        self.assertEqual([x["atlas_id"] for x in self.api("GET", "/api/pf/projects?status=archived")["items"]], ["P11"])
        self.api("DELETE", f"/api/pf/projects/{d['id']}")
        self.api("DELETE", f"/api/pf/trash/project/{d['id']}")
        n = self.api("POST", "/api/pf/projects", {"name": "DEMO After purge"})
        self.assertEqual(n["atlas_id"], "P12", "P11 was deleted for good but is not handed out again")
        self.assertEqual(self.raw("POST", "/api/pf/projects", {"name": "X", "atlas_id": "P11"})[0], 409)
        self.assertEqual(self.raw("POST", "/api/pf/projects", {"name": ""})[0], 400)
        self.assertEqual(self.raw("PATCH", f"/api/pf/projects/{n['id']}", {"start_year": 2025, "end_year": 2020})[0], 400)

    def test_04_linked_and_managed_files(self):
        p1 = self.proj("P01")
        full = os.path.join(self.files, "demo-habitat-full.pdf")
        before = sha(full)
        r = self.api("POST", f"/api/pf/projects/{p1['id']}/files", {"path": full, "mode": "linked", "make_version": True, "version_name": "Full presentation"})
        f = r["files"][0]
        self.assertEqual((f["mode"], f["page_count"], f["available"]), ("linked", 8, 1))
        self.assertEqual(f["page_sizes"][0][:2], [215.9, 279.4], "US Letter in mm")
        self.assertEqual(r["versions"][0]["name"], "Full presentation")
        r = self.api("POST", f"/api/pf/projects/{p1['id']}/files", {"path": os.path.join(self.files, "demo-habitat-short.pdf"), "mode": "managed"})
        m = next(x for x in r["files"] if x["mode"] == "managed")
        self.assertTrue(os.path.isfile(m["abs_path"]))
        self.assertTrue(m["abs_path"].startswith(os.path.join(self.root, "Data", "Portfolio Studio", "managed", "P01")))
        self.assertEqual(sha(full), before, "the linked original is only read")
        self.assertEqual(self.raw("POST", f"/api/pf/projects/{p1['id']}/files", {"path": os.path.join(self.files, "demo-notes.xyz")})[0], 400)
        status, payload = self.raw("GET", f"/api/pf/files/{f['id']}/file")
        self.assertEqual((status, payload[:5]), (200, b"%PDF-"))

    def test_05_versions_per_project_and_page_selection(self):
        p1 = self.api("GET", f"/api/pf/projects/{self.proj('P01')['id']}")
        full = next(f for f in p1["files"] if f["filename"] == "demo-habitat-full.pdf")
        short = next(f for f in p1["files"] if f["mode"] == "managed")
        r = self.api("POST", f"/api/pf/projects/{p1['id']}/versions", {"name": "Four-page version", "file_id": full["id"], "pages": [0, 2, {"page": 5, "rotate": 90}, 7]})
        v4 = next(v for v in r["versions"] if v["name"] == "Four-page version")
        self.assertEqual([x["page"] for x in v4["pages"]], [0, 2, 5, 7])
        self.assertEqual(v4["pages"][2]["rotate"], 90)
        r = self.api("POST", f"/api/pf/projects/{p1['id']}/versions", {"name": "Two-page version", "file_id": short["id"]})
        self.assertEqual(len(r["versions"]), 3)
        self.assertEqual(self.raw("POST", f"/api/pf/projects/{p1['id']}/versions", {"name": "Bad", "file_id": full["id"], "pages": [8]})[0], 400)
        self.assertEqual(self.raw("POST", f"/api/pf/projects/{p1['id']}/versions", {"name": "Spread half", "file_id": full["id"], "pages": [{"page": 1, "split": "left"}]})[0], 200)
        # changing one version's pages does not change the other
        self.api("PATCH", f"/api/pf/versions/{v4['id']}", {"pages": [1, 2]})
        r = self.api("GET", f"/api/pf/projects/{p1['id']}")
        by = {v["name"]: v for v in r["versions"]}
        self.assertEqual([x["page"] for x in by["Four-page version"]["pages"]], [1, 2])
        self.assertIsNone(by["Full presentation"]["pages"])
        hist = self.api("GET", f"/api/pf/versions/{v4['id']}/history")
        self.assertEqual([h["event"] for h in hist], ["pages", "created"])

    def test_06_changed_linked_pdf_needs_approval(self):
        """Test G: a changed linked PDF is detected, the approved content stays usable, and the new content is
        used only after the user accepts it."""
        p1 = self.api("GET", f"/api/pf/projects/{self.proj('P01')['id']}")
        full = next(f for f in p1["files"] if f["filename"] == "demo-habitat-full.pdf")
        v = next(x for x in p1["versions"] if x["name"] == "Full presentation")
        old_sha = full["sha256"]
        time.sleep(1.1)
        make_pdf(full["abs_path"], ["DEMO habitat CHANGED page %d" % i for i in range(1, 10)])
        dash = self.api("GET", "/api/pf/dashboard")
        self.assertIn(v["id"], [c["id"] for c in dash["changed_versions"]])
        r = self.api("GET", f"/api/pf/projects/{p1['id']}")
        v2 = next(x for x in r["versions"] if x["id"] == v["id"])
        self.assertEqual((v2["state"], v2["approved_sha256"], v2["has_approved_copy"]), ("changed", old_sha, True))
        status, payload = self.raw("GET", f"/api/pf/files/{full['id']}/file?approved={v['id']}")
        self.assertEqual(hashlib.sha256(payload).hexdigest(), old_sha, "the approved content is still served")
        # keep the previous content
        r = self.api("POST", f"/api/pf/versions/{v['id']}/keep")
        self.assertEqual(next(x for x in r["versions"] if x["id"] == v["id"])["state"], "kept")
        # a version whose page selection no longer fits cannot accept a shorter file
        four = next(x for x in r["versions"] if x["name"] == "Four-page version")
        make_pdf(full["abs_path"], ["DEMO only one page"])
        self.api("POST", "/api/pf/files/check")
        self.assertEqual(self.raw("POST", f"/api/pf/versions/{four['id']}/accept")[0], 409)
        make_pdf(full["abs_path"], ["DEMO habitat CHANGED page %d" % i for i in range(1, 10)])
        self.api("POST", "/api/pf/files/check")
        r = self.api("POST", f"/api/pf/versions/{v['id']}/accept")
        v3 = next(x for x in r["versions"] if x["id"] == v["id"])
        self.assertEqual(v3["state"], "ok")
        self.assertNotEqual(v3["approved_sha256"], old_sha)
        self.assertIn("accepted", [h["event"] for h in self.api("GET", f"/api/pf/versions/{v['id']}/history")])

    def test_07_moved_file_is_shown_broken_then_relinked(self):
        p5 = self.proj("P05")
        src = os.path.join(self.files, "demo-brick.pdf")
        r = self.api("POST", f"/api/pf/projects/{p5['id']}/files", {"path": src, "mode": "linked", "make_version": True})
        fid = r["files"][0]["id"]
        moved = os.path.join(self.files, "moved", "demo-brick.pdf")
        os.makedirs(os.path.dirname(moved))
        shutil.move(src, moved)
        dash = self.api("GET", "/api/pf/dashboard")
        self.assertIn(fid, [b["id"] for b in dash["broken_files"]])
        self.assertEqual(r["versions"][0]["id"], next(c["id"] for c in dash["changed_versions"] if c["project_id"] == p5["id"]))
        self.assertEqual([x["atlas_id"] for x in self.api("GET", "/api/pf/projects?files=broken")["items"]], ["P05"])
        r = self.api("POST", f"/api/pf/files/{fid}/relink", {"path": moved})
        self.assertTrue(r["same_content"])
        self.assertEqual(r["project"]["versions"][0]["state"], "ok")
        self.assertEqual(self.api("GET", "/api/pf/dashboard")["broken_files"], [])

    def test_08_trash_never_deletes_linked_originals(self):
        """Test H: deleting and restoring; linked originals untouched; managed copies only after confirmation."""
        p1 = self.api("GET", f"/api/pf/projects/{self.proj('P01')['id']}")
        linked = next(f for f in p1["files"] if f["mode"] == "linked")
        managed = next(f for f in p1["files"] if f["mode"] == "managed")
        before = sha(linked["abs_path"])
        self.assertEqual(self.raw("DELETE", f"/api/pf/files/{managed['id']}")[0], 409, "a version uses it: asks first")
        self.api("DELETE", f"/api/pf/files/{managed['id']}?confirm=1")
        self.api("DELETE", f"/api/pf/projects/{p1['id']}")
        self.assertNotIn("P01", [p["atlas_id"] for p in self.api("GET", "/api/pf/projects")["items"]])
        self.api("POST", f"/api/pf/trash/project/{p1['id']}/restore")
        self.assertIn("P01", [p["atlas_id"] for p in self.api("GET", "/api/pf/projects")["items"]])
        status, payload = self.raw("DELETE", f"/api/pf/trash/file/{managed['id']}")
        self.assertEqual(status, 409, payload)
        self.assertTrue(os.path.isfile(managed["abs_path"]))
        r = self.api("DELETE", f"/api/pf/trash/file/{managed['id']}?confirm=1")
        self.assertEqual(r["removed_copies"], ["demo-habitat-short.pdf"])
        self.assertFalse(os.path.exists(managed["abs_path"]))
        self.api("DELETE", f"/api/pf/projects/{p1['id']}")
        self.api("DELETE", f"/api/pf/trash/project/{p1['id']}?confirm=1")
        self.assertEqual(sha(linked["abs_path"]), before)
        self.assertTrue(os.path.isfile(linked["abs_path"]), "a linked original is never deleted")

    def test_09_export_csv_and_xlsx_and_dashboard(self):
        status, payload = self.raw("GET", "/api/pf/projects/export.xlsx")
        self.assertEqual(status, 200)
        path = os.path.join(self.tmp, "export.xlsx")
        with open(path, "wb") as f:
            f.write(payload)
        rows = xlsx.read(path)["Projects"]
        self.assertEqual(rows[0][:2], ["ID", "Project name"])
        ids = [r[0] for r in rows[1:]]
        self.assertIn("P07", ids)
        self.assertEqual(next(r for r in rows if r[0] == "P07")[3], "Present")
        status, payload = self.raw("GET", "/api/pf/projects/export.csv")
        self.assertEqual(status, 200)
        self.assertIn("DEMO Timber Playground", payload.decode("utf-8-sig"))
        # the exported workbook can be imported again: nothing changes
        pv = self.api("POST", "/api/pf/import/preview", {"path": path})
        self.assertEqual(pv["summary"].get("add", 0), 0)
        d = self.api("GET", "/api/pf/dashboard")
        live = self.api("GET", "/api/pf/projects")
        self.assertEqual(d["total"], live["total"])
        self.assertEqual(d["with_files"] + d["without_files"], d["total"])
        self.assertEqual(d["with_files"], sum(1 for p in live["items"] if p["n_files"]))
        self.assertEqual(d["missing_metadata"], len(self.api("GET", "/api/pf/projects?missing=1")["items"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
