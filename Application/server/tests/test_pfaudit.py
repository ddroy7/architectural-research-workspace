"""Visual audit housekeeping (dr/pfaudit.py). DEMO records only, in a temporary database; no Illustrator, no files.

    python3 tests/test_pfaudit.py

When an older clean export goes to the trash because a verified one replaces it, a project thumbnail that showed
the old version must move to the verified one (a case found in use: thumbnails pointed at
trashed versions).
"""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from dr import db, pfaudit  # noqa: E402


class TrashSuperseded(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="dr-audit-")
        db.configure(os.path.join(self.tmp, "demo.db"))
        db.migrate()

    def tearDown(self):
        db.close()

    def _version(self, pid, name):
        fid = db.insert("pf_files", {"project_id": pid, "mode": "linked", "path": f"/DEMO/{name}.pdf", "filename": name + ".pdf",
                                     "ext": "pdf", "created_at": db.now()})
        vid = db.insert("pf_versions", {"project_id": pid, "name": name, "file_id": fid, "created_at": db.now(), "updated_at": db.now()})
        return fid, vid

    def test_thumbnail_follows_replacement(self):
        pid = db.insert("pf_projects", {"atlas_id": "P90", "name": "DEMO project", "created_at": db.now(), "updated_at": db.now()})
        f_old, v_old = self._version(pid, "DEMO old clean")
        f_new, v_new = self._version(pid, "DEMO verified clean")
        db.update("pf_projects", pid, {"thumb_version_id": v_old})
        part = [{"path": "/DEMO/source.ai", "artboards": [1, 2]}]
        db.set_setting("pf_generated", {
            str(f_old): {"atlas_id": "P90", "clean": {}, "parts": part, "version_id": v_old, "version_name": "DEMO old clean"},
            str(f_new): {"atlas_id": "P90", "clean": {}, "parts": part, "version_id": v_new, "version_name": "DEMO verified clean"}})
        P = {"versions": [{"source_file": "/DEMO/source.ai", "artboards": [1, 2], "status": "verified", "version_id": v_new}]}
        pfaudit._trash_superseded("P90", P)
        self.assertEqual(P.get("trashed"), ["DEMO old clean"])
        self.assertTrue(db.val("SELECT deleted_at FROM pf_versions WHERE id=?", (v_old,)))
        self.assertEqual(db.val("SELECT thumb_version_id FROM pf_projects WHERE id=?", (pid,)), v_new)


if __name__ == "__main__":
    unittest.main(verbosity=2)
