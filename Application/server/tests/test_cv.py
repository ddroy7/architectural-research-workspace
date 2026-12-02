"""CV & Resume Builder tests against a real server process and a temporary ResearchWorkspace folder.

    python3 tests/test_cv.py              (Word is not used)
    DR_TEST_WORD=1 python3 tests/test_cv.py   (also makes a PDF with Microsoft Word; Word must be allowed to use
                                               DR_WORD_DIR, by default ResearchWorkspace/Exports/CV/Word conversion)

All data is DEMO data made here: a DEMO audit file and two DEMO Word templates. The user's real Data is never touched.
"""
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.dirname(HERE)
MAIN = os.path.join(SERVER, "main.py")
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def run(t, b=False, br=False, tab=False):
    rp = "<w:rPr><w:b/></w:rPr>" if b else "<w:rPr><w:sz w:val=\"20\"/></w:rPr>"
    inner = ("<w:tab/>" if tab else "") + (f'<w:t xml:space="preserve">{t}</w:t>' if t else "") + ("<w:br/>" if br else "")
    return f"<w:r>{rp}{inner}</w:r>"


def para(*runs, ppr=""):
    return f"<w:p><w:pPr>{ppr}</w:pPr>{''.join(runs)}</w:p>"


def make_docx(path, body, link=None):
    rels = '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + \
           (f'<Relationship Id="rIdL" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="{link}" TargetMode="External"/>' if link else "") + \
           '</Relationships>'
    doc = f'<?xml version="1.0" encoding="UTF-8"?><w:document {W}><w:body>{body}<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr></w:body></w:document>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/_rels/document.xml.rels", rels)
        z.writestr("word/document.xml", doc)


def demo_cv(path):
    ind = '<w:ind w:firstLine="360"/>'
    body = para(run("DEMO Person", b=True, br=True), run("Curriculum Vitae", br=True), run("Demo City | (555) 010-0000 | demo@example.org | "),
                f'<w:hyperlink r:id="rIdL">{run("LinkedIn")}</w:hyperlink>')
    body += para(run("Education", b=True))
    body += para(run("2020 – "), run("Bachelor of DEMO", b=True), run(", DEMO University"), ppr=ind)
    body += para(run("Professional Experience", b=True))
    body += para(run("2021 – "), run("DEMO Designer", b=True), run(", DEMO Studio, did demo work"), ppr=ind)
    body += para(run("2022 – "), run("DEMO Architect", b=True), run(", DEMO Office, more demo work"), ppr=ind)
    body += para(run("2023 – "), run("DEMO Lead", b=True), run(", DEMO Firm, led demo work"), ppr=ind)
    body += para(run("Awards and Honors", b=True), run(" (Selected)"))
    body += para(run("2019 – "), run("DEMO Prize", b=True), run(", DEMO Jury"), ppr=ind)
    body += para(run(""))
    make_docx(path, body, link="https://www.linkedin.com/in/demo/")


def demo_resume(path):
    st = '<w:pStyle w:val="SectionTitle"/>'
    body = para(run("DEMO PERSON", b=True), ppr='<w:jc w:val="center"/>') + para(run("Demo City | demo@example.org"), ppr='<w:jc w:val="center"/>')
    body += para(run("EDUCATION", b=True), ppr=st)
    body += para(run("DEMO University, Demo City"), run("", tab=True), run("2020", br=True), run("Bachelor of DEMO", b=True), ppr='<w:ind w:left="360"/>')
    body += para(run("WORK EXPERIENCE", b=True), ppr=st)
    body += para(run("DEMO Studio, Demo City"), run("", tab=True), run("2021 – 2022", br=True), run("DEMO Designer", b=True), ppr='<w:ind w:left="360"/>')
    body += para(run("Did demo work."), ppr='<w:pStyle w:val="ListBullet"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="3"/></w:numPr><w:ind w:left="720" w:hanging="360"/>')
    body += para(run("DEMO Office, Demo City"), run("", tab=True), run("2022 – 2023", br=True), run("DEMO Architect", b=True), ppr='<w:ind w:left="360"/>')
    body += para(run("More demo work."), ppr='<w:pStyle w:val="ListBullet"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="3"/></w:numPr><w:ind w:left="720" w:hanging="360"/>')
    make_docx(path, body)


AUDIT = {
    "sources": {"S01": {"label": "DEMO CV 2026", "path": "", "date": "2026-01-01", "kind": "cv", "note": ""}},
    "profile": {"name": "DEMO Person", "preferred_name": "", "headline": "", "location": "Demo City", "phone": "(555) 010-0000",
                "email": "demo@example.org", "links": [{"label": "LinkedIn", "url": "https://www.linkedin.com/in/demo/", "show": True}], "sources": ["S01"]},
    "entries": [
        {"key": "edu-1", "section": "education", "title": "Bachelor of DEMO", "org": "DEMO University", "start": "2016", "end": "2020", "verify": "consistent", "relevance": ["academic"], "sources": ["S01"]},
        {"key": "job-1", "section": "professional", "title": "DEMO Designer", "org": "DEMO Studio", "start": "2021-01", "end": "2022-06",
         "bullets": ["Produced DEMO Revit drawings."], "verify": "conflict", "relevance": ["professional", "firm", "bim"], "sources": ["S01"]},
        {"key": "job-2", "section": "professional", "title": "DEMO Architect", "org": "DEMO Office", "start": "2022-07", "end": "2023-12",
         "description": "Led DEMO design reviews.", "verify": "unverified", "relevance": ["professional", "firm"], "sources": ["S01"]},
        {"key": "ta-1", "section": "teaching", "title": "DEMO Teaching Assistant", "org": "DEMO Tech", "start": "2024-01", "end": "2024-05", "verify": "consistent", "relevance": ["teaching", "ta"], "sources": ["S01"]},
        {"key": "aw-1", "section": "awards", "title": "DEMO Prize", "org": "DEMO Jury", "start": "2019", "verify": "consistent", "relevance": ["academic", "professional"], "sources": ["S01"]},
        {"key": "sk-1", "section": "skills", "title": "Software", "description": "Revit, Rhino", "verify": "consistent", "relevance": ["professional"], "sources": ["S01"]},
        {"key": "pub-1", "section": "publications", "title": "A DEMO Paper", "start": "2026", "url": "https://doi.org/10.0000/demo",
         "extra": {"authors": "Person, D., & Other, A.", "venue": "DEMO Conference", "pub_status": "published"}, "verify": "consistent", "relevance": ["academic", "research"], "sources": ["S01"]},
    ],
    "audit": [{"kind": "conflict", "entry": "job-1", "field": "title", "detail": "DEMO: two titles in two files.", "options": ["A", "B"], "recommended": "A", "sources": ["S01"]}],
}


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


class CV(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="dr-cv-test-")
        cls.root = os.path.join(cls.tmp, "ResearchWorkspace")
        os.makedirs(cls.root)
        cls.files = os.path.join(cls.tmp, "DEMO originals")
        os.makedirs(cls.files)
        cls.cv_docx = os.path.join(cls.files, "DEMO Curriculum Vitae.docx")
        cls.res_docx = os.path.join(cls.files, "DEMO Resume.docx")
        demo_cv(cls.cv_docx)
        demo_resume(cls.res_docx)
        with open(os.path.join(cls.files, "DEMO notes resume.docx"), "wb") as f:
            f.write(open(cls.cv_docx, "rb").read().replace(b"x", b"x"))  # same bytes: registered once
        cls.sha_before = {p: sha(p) for p in (cls.cv_docx, cls.res_docx)}
        cls.audit = os.path.join(cls.tmp, "master-profile.json")
        json.dump(AUDIT, open(cls.audit, "w"))
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        cls.port = s.getsockname()[1]
        s.close()
        env = dict(os.environ, DR_ROOT=cls.root, DR_OPEN_CMD="true", DR_WD_INTERVAL="60", DR_ZOTERO_INTERVAL="60", DR_PLACE_INTERVAL="0")
        cls.proc = subprocess.Popen([sys.executable, MAIN, "--port", str(cls.port), "--no-browser"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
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
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=180)
        h = {"Host": "localhost:%d" % self.port, "Cookie": self.cookie}
        data = json.dumps(body).encode() if body is not None else None
        if data:
            h["Content-Type"] = "application/json"
        c.request(method, path, data, h)
        r = c.getresponse()
        payload = r.read()
        c.close()
        self.assertEqual(r.status, expect, payload[:500])
        return json.loads(payload) if payload else None

    def ids(self):
        return {e["key"]: e["id"] for e in self.api("GET", "/api/cv/entries") if e["key"]}

    def tpl(self, name):
        return next(t for t in self.api("GET", "/api/cv/templates")["items"] if t["name"] == name)

    # ------------------------------------------------------------------
    def test_01_import_audit_once(self):
        r = self.api("POST", "/api/cv/import-audit", {"path": self.audit})
        self.assertEqual((r["added"], r["questions"]), (7, 1))
        r = self.api("POST", "/api/cv/import-audit", {"path": self.audit})
        self.assertEqual((r["added"], r["skipped"], r["questions"]), (0, 7, 0), "a second import adds nothing and overwrites nothing")
        st = self.api("GET", "/api/cv/status")
        self.assertNotIn("verified", st["verify_counts"], "the audit never marks anything verified")
        self.assertEqual(self.api("GET", "/api/cv/profile")["name"], "DEMO Person")

    def test_02_verification_does_not_outlive_a_change(self):
        eid = self.ids()["edu-1"]
        self.assertEqual(self.api("PATCH", f"/api/cv/entries/{eid}", {"verify": "verified"})["verify"], "verified")
        r = self.api("PATCH", f"/api/cv/entries/{eid}", {"title": "Bachelor of DEMO Studies", "verify": "verified"})
        self.assertTrue(r.get("verification_reset"))
        self.assertEqual(r["verify"], "unverified", "a request cannot keep the tick while changing the text")
        hist = self.api("GET", f"/api/cv/changes?entity=entry&id={eid}")
        self.assertTrue(any(h["field"] == "title" for h in hist["items"]))
        self.api("PATCH", f"/api/cv/entries/{eid}", {"title": "Bachelor of DEMO"})
        self.api("PATCH", f"/api/cv/entries/{eid}", {"start": "May 2016"}, expect=400)

    def test_03_templates_are_copies_and_analysed(self):
        for p in (self.cv_docx, self.res_docx):
            self.api("POST", "/api/cv/templates", {"path": p})
        again = self.api("POST", "/api/cv/templates", {"path": os.path.join(self.files, "DEMO notes resume.docx")})
        self.assertFalse(again["new"], "the same content is registered once")
        cv, res = self.tpl("DEMO Curriculum Vitae.docx"), self.tpl("DEMO Resume.docx")
        self.assertEqual((cv["family"], cv["status"], cv["kind"]), ("line", "ready", "academic"))
        self.assertEqual((res["family"], res["status"]), ("block", "ready"))
        self.assertEqual([h["key"] for h in cv["info"]["headings"]], ["education", "professional", "awards"], "'Awards and Honors (Selected)' is a heading")
        self.assertTrue(cv["copy_ok"])
        for p, h in self.sha_before.items():
            self.assertEqual(sha(p), h, "the original Word file is never written")

    def _doc(self, kind, tname, **kw):
        return self.api("POST", "/api/cv/docs", {"kind": kind, "name": "DEMO " + kind, "template_id": self.tpl(tname)["id"], **kw})

    def _docx_text(self, b):
        x = zipfile.ZipFile(io.BytesIO(b)).read("word/document.xml").decode()
        return x

    def test_04_fill_keeps_the_template(self):
        d = self._doc("academic", "DEMO Curriculum Vitae.docx")
        self.assertEqual(d["settings"]["engine"], "docx")
        self.assertEqual([s["key"] for s in d["content"]["sections"]][:3], ["education", "professional", "awards"], "template order first")
        r = self.api("POST", f"/api/cv/docs/{d['id']}/export", {"kinds": ["docx", "txt"]})
        dx = next(x for x in r["results"] if x["kind"] == "docx")
        self.assertTrue(dx["checks"]["ok"], dx["checks"])
        with open(dx["path"], "rb") as f:
            out = f.read()
        xml = self._docx_text(out)
        orig = zipfile.ZipFile(self.cv_docx).read("word/document.xml").decode()
        head = orig[orig.index("<w:body>") + 8: orig.index("Education") - 60]
        self.assertIn(head[:200], xml, "header paragraph kept byte for byte")
        self.assertIn("<w:t xml:space=\"preserve\"> (Selected)</w:t>", xml, "the template's own heading reused")
        self.assertIn("<w:sectPr><w:pgSz w:w=\"12240\" w:h=\"15840\"/>", xml, "page set-up unchanged")
        self.assertIn("Teaching", xml, "a section the template lacks gets a heading in its style")
        self.assertLess(xml.index("DEMO Architect"), xml.index("DEMO Designer"), "newest first")
        self.assertIn('w:firstLine="360"', xml.split("DEMO Architect")[0][-600:], "entry paragraph settings copied")
        # every part except document.xml and its links is the template's own
        zo, zt = zipfile.ZipFile(io.BytesIO(out)), zipfile.ZipFile(self.cv_docx)
        for n in zt.namelist():
            if n not in ("word/document.xml", "word/_rels/document.xml.rels"):
                self.assertEqual(zo.read(n), zt.read(n), n)
        with open(next(x for x in r["results"] if x["kind"] == "txt")["path"]) as f:
            txt = f.read()
        self.assertIn("DEMO Prize", txt)

    def test_05_resume_blocks_and_hidden_sections(self):
        d = self._doc("resume_ats", "DEMO Resume.docx")
        vis = {s["key"]: s["visible"] for s in d["content"]["sections"]}
        self.assertFalse(vis.get("teaching", False), "sections the resume template lacks start hidden")
        r = self.api("POST", f"/api/cv/docs/{d['id']}/export", {"kinds": ["docx"]})
        with open(r["results"][0]["path"], "rb") as f:
            xml = self._docx_text(f.read())
        self.assertIn('<w:tab w:val="right"', xml, "dates on one right tab")
        self.assertIn('w:numId w:val="3"', xml.split("Produced DEMO Revit drawings")[0][-500:], "bullets use the template's list")
        self.assertIn("Led DEMO design reviews.", xml, "a description becomes the bullet in resume blocks")

    def test_06_document_wording_stays_in_the_document(self):
        ids = self.ids()
        d = self._doc("academic", "DEMO Curriculum Vitae.docx")
        c = d["content"]
        for s in c["sections"]:
            for it in s["entries"]:
                if it["id"] == ids["job-2"]:
                    it["override"] = {"title": "DEMO Senior Architect"}
        self.api("PATCH", f"/api/cv/docs/{d['id']}", {"content": c})
        e = next(x for x in self.api("GET", "/api/cv/entries") if x["id"] == ids["job-2"])
        self.assertEqual(e["title"], "DEMO Architect", "the master profile does not change")
        r = self.api("POST", f"/api/cv/docs/{d['id']}/to-master", {"entry_id": ids["job-2"], "fields": ["title"]})
        self.assertTrue(r["ok"])
        e = next(x for x in self.api("GET", "/api/cv/entries") if x["id"] == ids["job-2"])
        self.assertEqual(e["title"], "DEMO Senior Architect")
        ch = self.api("GET", f"/api/cv/changes?entity=entry&id={ids['job-2']}")
        self.assertEqual(ch["items"][0]["origin"], "document")
        self.api("PATCH", f"/api/cv/entries/{ids['job-2']}", {"title": "DEMO Architect"})

    def test_07_final_versions_are_not_changed(self):
        ids = self.ids()
        d = self._doc("academic", "DEMO Curriculum Vitae.docx", name="DEMO final")
        self.api("POST", f"/api/cv/docs/{d['id']}/finalize", {})
        self.api("PATCH", f"/api/cv/docs/{d['id']}", {"content": d["content"]}, expect=409)
        self.api("PATCH", f"/api/cv/entries/{ids['aw-1']}", {"org": "DEMO Jury 2"})
        g = self.api("GET", f"/api/cv/docs/{d['id']}")
        self.assertTrue(any(x["id"] == ids["aw-1"] for x in g["needs_update"]), "listed as needing an update")
        r = self.api("POST", f"/api/cv/docs/{d['id']}/export", {"kinds": ["txt"]})
        with open(next(x for x in r["results"] if x["kind"] == "txt")["path"]) as f:
            txt = f.read()
        self.assertIn("DEMO Jury", txt)
        self.assertNotIn("DEMO Jury 2", txt, "a final version keeps its data")
        dup = self.api("POST", f"/api/cv/docs/{d['id']}/duplicate", {"name": "DEMO new draft"})
        self.assertEqual(dup["status"], "draft")
        self.api("PATCH", f"/api/cv/entries/{ids['aw-1']}", {"org": "DEMO Jury"})

    def test_08_revisions_compare_restore(self):
        d = self._doc("academic", "DEMO Curriculum Vitae.docx", name="DEMO revisions")
        self.api("POST", f"/api/cv/docs/{d['id']}/revision", {"name": "before"})
        c = d["content"]
        c["sections"][0]["visible"] = False
        self.api("PATCH", f"/api/cv/docs/{d['id']}", {"content": c})
        g = self.api("GET", f"/api/cv/docs/{d['id']}")
        rid = next(r["id"] for r in g["revisions"] if r["name"] == "before")
        cmp = self.api("GET", f"/api/cv/compare?a={d['id']}&b=r{rid}")
        self.assertTrue(cmp["only_b"], "the revision still shows the hidden section's entries")
        self.api("POST", f"/api/cv/revisions/{rid}/restore", {})
        self.assertTrue(self.api("GET", f"/api/cv/docs/{d['id']}")["content"]["sections"][0]["visible"])

    def test_09_suggestions_are_rules_not_rewrites(self):
        r = self.api("POST", "/api/cv/suggest", {"target_kind": "firm", "text": "We need Revit documentation and LEED experience."})
        top = r["items"][0]
        self.assertEqual(top["title"], "DEMO Designer")
        self.assertIn("revit", " ".join(top["why"]).lower())
        self.assertIn("leed", r["not_in_profile"], "words the profile cannot back are reported, not added")

    def test_10_app_design_pdf_checks(self):
        d = self.api("POST", "/api/cv/docs", {"kind": "resume_ats", "name": "DEMO html", "template": "ats"})
        r = self.api("POST", f"/api/cv/docs/{d['id']}/export", {"kinds": ["pdf"]})
        chk = {c["check"]: c for c in r["results"][0]["checks"]["checks"]}
        for k in ("Paper size", "Fonts embedded", "Text selectable", "Characters read correctly", "Links work", "Page limit"):
            self.assertTrue(chk[k]["ok"], chk[k])
        self.assertTrue(chk["Reading order (ATS text extraction)"]["ok"], chk["Reading order (ATS text extraction)"])

    @unittest.skipUnless(os.environ.get("DR_TEST_WORD") == "1", "Word not used (set DR_TEST_WORD=1)")
    def test_11_pdf_from_word(self):
        d = self._doc("resume_ats", "DEMO Resume.docx", name="DEMO word pdf")
        r = self.api("POST", f"/api/cv/docs/{d['id']}/export", {"kinds": ["pdf"]})
        pdf = next(x for x in r["results"] if x["kind"] == "pdf")
        self.assertTrue(pdf["checks"]["ok"], pdf["checks"])
        self.assertEqual(pdf["checks"]["pages"], 1)

    @unittest.skipUnless(os.environ.get("DR_TEST_WORD") == "1", "Word not used (set DR_TEST_WORD=1)")
    def test_12_preview_from_word(self):
        """The Builder's preview route, called twice at once as a page might: Word's PDF, one picture per page."""
        import threading
        d = self._doc("academic", "DEMO Curriculum Vitae.docx", name="DEMO word preview")
        out = []
        ts = [threading.Thread(target=lambda: out.append(self.api("POST", f"/api/cv/docs/{d['id']}/render", {}))) for _ in range(2)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(out), 2)
        for r in out:
            self.assertGreaterEqual(r["report"]["pages"], 1)
            self.assertEqual(len(r["pages"]), r["report"]["pages"])
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.request("GET", out[-1]["pages"][0], None, {"Host": "localhost:%d" % self.port, "Cookie": self.cookie})
        r = c.getresponse(); body = r.read(); c.close()
        self.assertEqual((r.status, body[:4]), (200, b"\x89PNG"), "the newest preview's pictures survive the other request")
        w = self.api("POST", "/api/cv/word-check", {})
        self.assertTrue(w["ok"], w)


if __name__ == "__main__":
    unittest.main(verbosity=2)
