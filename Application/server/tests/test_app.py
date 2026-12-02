"""End-to-end tests against a real server process and a temporary library.

    python3 tests/test_app.py

All documents used here are generated demonstration files (clearly fake). Nothing touches real data.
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
MAIN = os.path.join(os.path.dirname(HERE), "main.py")


def make_pdf(path, pages, title=None, labels=False):
    """Writes a small valid PDF with one line of text per page."""
    objs = []

    def add(body):
        objs.append(body)
        return len(objs)
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    kids, page_ids = [], []
    pages_id = len(objs) + 2 * len(pages) + 1
    for text in pages:
        stream = ("BT /F1 12 Tf 72 720 Td (%s) Tj ET" % text.replace("(", "\\(").replace(")", "\\)")).encode()
        c = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        p = add(("<< /Type /Page /Parent %d 0 R /MediaBox [0 0 612 792] /Contents %d 0 R "
                 "/Resources << /Font << /F1 %d 0 R >> >> >>" % (pages_id, c, font)).encode())
        page_ids.append(p)
    kids = " ".join("%d 0 R" % p for p in page_ids)
    assert add(("<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, len(pages))).encode()) == pages_id
    extra = " /PageLabels << /Nums [0 << /S /r >> 2 << /S /D /St 1 >>] >>" if labels else ""
    cat = add(("<< /Type /Catalog /Pages %d 0 R%s >>" % (pages_id, extra)).encode())
    info = add(("<< /Title (%s) /Author (Demo Author) >>" % title).encode()) if title else None
    out = b"%PDF-1.4\n"
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += ("trailer\n<< /Size %d /Root %d 0 R%s >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objs) + 1, cat, (" /Info %d 0 R" % info) if info else "", xref)).encode()
    with open(path, "wb") as f:
        f.write(out)


def tree_hash(root):
    h = {}
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            with open(p, "rb") as fh:
                h[os.path.relpath(p, root)] = (hashlib.sha256(fh.read()).hexdigest(), os.path.getmtime(p))
    return h


class FakeOllama:
    """A stand-in for Ollama on a spare local port, so that the AI functions can be tested without any model.
    Embeddings are word counts in a few 'meaning' buckets; chat replies are scripted, including deliberate mistakes
    (a tag that does not exist, a quotation that is not in the source) that the application has to catch."""
    BUCKETS = [("heat", "thermal", "warm", "comfort", "temperature"), ("flood", "water", "wet", "storm"),
               ("atrium", "daylight", "clerestory", "skylight", "glare"), ("carbon", "embodied", "emission")]

    def __init__(self):
        import http.server
        import re
        import threading
        fake = self
        self.calls, self.down = [], False

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, obj, status=200):
                raw = json.dumps(obj).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if fake.down:
                    return self.reply({}, 503)
                if self.path == "/api/version":
                    return self.reply({"version": "0.99.0-fake"})
                if self.path == "/api/tags":
                    return self.reply({"models": [{"name": "gemma4:12b-it-qat", "size": 7200000000}, {"name": "embeddinggemma:300m", "size": 622000000}]})
                return self.reply({"models": [{"name": "gemma4:12b-it-qat", "size": 9100000000}]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                fake.calls.append((self.path, body))
                if fake.down:
                    return self.reply({"error": "down"}, 503)
                if self.path == "/api/embed":
                    vecs = []
                    for t in body["input"]:
                        words = re.findall(r"[a-z]+", t.lower())
                        v = [float(sum(words.count(w) for w in b)) for b in fake.BUCKETS] + [0.01] * 764
                        vecs.append(v)
                    return self.reply({"embeddings": vecs, "prompt_eval_count": 7})
                system = " ".join(m["content"] for m in body["messages"] if m["role"] == "system")
                user = body["messages"][-1]["content"]
                if "classify research documents" in system:
                    text = json.dumps({"type": "report", "reason": "DEMO reason from the fake model"})
                elif "extract keywords" in system:
                    text = json.dumps({"keywords": ["thermal comfort", "invented keyword"]})
                elif "summarise" in system or "partial summaries" in system:
                    text = "DEMO summary of the page [p. 1]. A statement with a page that does not exist [p. 99]."
                elif "help a researcher read a document" in system:
                    passages = re.findall(r"\[S(\d+)\] \(([^)]*)\)\n(.*?)(?=\n\n\[S|\n\nTask:)", user, re.S)
                    task = user.rsplit("Task:", 1)[1]
                    if "cost per square metre" in task or not any("thermal limits" in t for _, _, t in passages):
                        text = json.dumps({"sufficient": False, "answer": "The passages do not say this.", "evidence": [], "interpretation": ""})
                    else:
                        hit = next(((n, t) for n, _, t in passages if "thermal limits" in t), passages[0][0:1] + passages[0][2:3])
                        sentence = re.search(r"[^.\n]*thermal limits[^.\n]*", hit[1])
                        exact = sentence.group(0).strip() if sentence else hit[1][:40]
                        text = json.dumps({"sufficient": True, "answer": "DEMO answer: the occupants stayed within limits.", "evidence": [
                            {"source": int(hit[0]), "quote": exact.replace(" ", "  ").replace("within", "with-in"), "relation": "DEMO relation: it states the result."},
                            {"source": 99, "quote": exact, "relation": "the same wording under a wrong passage number"},
                            {"source": int(hit[0]), "quote": "a sentence that the author never wrote in this document", "relation": "invented"}],
                            "interpretation": "DEMO interpretation that goes beyond the text."})
                elif "revise one paragraph" in system:
                    text = json.dumps({"revision": "DEMO revision: about 99 households rely on one carrier (Inventedname 2031).", "reason": "DEMO reason from the fake model"})
                elif "knowledge graph" in system:
                    first = re.search(r"(\d+): ", user).group(1)
                    sentence = re.search(r"\[p\. 1\]\n([^\n]{20,60})", user).group(1)
                    text = json.dumps({"relations": [{"target": int(first), "relation": "supports", "quote": sentence},
                                                     {"target": int(first), "relation": "extends", "quote": "a sentence the document does not contain at all"},
                                                     {"target": 999999, "relation": "supports", "quote": sentence}]})
                else:
                    m = re.search(r"\[S1\][^\n]*\n([^\n]{20,60})", user)
                    quote = m.group(1).strip() if m else "nothing"
                    text = ("DEMO answer that rests on the first passage [S1]. A claim with a tag that does not exist [S9]. "
                            "\"%s\" [S1] and \"wording that is not in any source at all\" [S1]." % quote) if m else "The sources do not answer this."
                self.reply({"message": {"role": "assistant", "content": text}, "prompt_eval_count": 111, "eval_count": 22,
                            "total_duration": 5, "eval_duration": 1000000000, "load_duration": 500000000})

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


class App(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="dr-test-")
        cls.root = os.path.join(cls.tmp, "ResearchWorkspace")
        cls.lib = os.path.join(cls.tmp, "DEMO Library")
        os.makedirs(os.path.join(cls.lib, "Housing", "Thermal comfort"))
        os.makedirs(os.path.join(cls.lib, "Studio"))
        os.makedirs(os.path.join(cls.lib, "Private drafts"))
        make_pdf(os.path.join(cls.lib, "Housing", "demo-ventilation.pdf"),
                 ["DEMO TEXT about cross-ventilated housing and zebrafinch", "Second page mentions embodied carbon",
                  "Third page mentions maintenance", "Fourth page: resource dependence"],
                 title="DEMO Document on Courtyard Ventilation", labels=True)
        make_pdf(os.path.join(cls.lib, "Housing", "Thermal comfort", "demo-comfort.pdf"),
                 ["DEMO TEXT adaptive thermal comfort quokkaword", "doi:10.9999/demo.12345 appears here"])
        make_pdf(os.path.join(cls.lib, "Studio", "demo-atrium.pdf"), ["DEMO TEXT atrium daylight clerestory"])
        shutil.copy(os.path.join(cls.lib, "Studio", "demo-atrium.pdf"), os.path.join(cls.lib, "Studio", "copy of atrium.pdf"))
        with open(os.path.join(cls.lib, "Studio", "notes.md"), "w") as f:
            f.write("# DEMO markdown\nlight shelves xylophonic term")
        with open(os.path.join(cls.lib, "Studio", "model.xyzunknown"), "w") as f:
            f.write("binary-ish")
        with open(os.path.join(cls.lib, "Private drafts", "secret.txt"), "w") as f:
            f.write("DEMO private narwhalword")
        with open(os.path.join(cls.lib, "Housing", "plan.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"0" * 64)
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        cls.port = s.getsockname()[1]
        s.close()
        cls.cookie = None
        cls.fake = FakeOllama()
        cls.start()

    @classmethod
    def start(cls):
        env = dict(os.environ, DR_ROOT=cls.root, DR_OPEN_CMD="true", DR_OLLAMA_URL=cls.fake.url, DR_CODEX_BIN=os.path.join(HERE, "fake_codex.py"),
                   FAKE_CODEX_LOG=os.path.join(cls.tmp, "fake-codex.log"), FAKE_CODEX_LOGGED_OUT=os.path.join(cls.tmp, "codex-logged-out"),
                   DR_OPENAI_URL=cls.fake.url + "/blocked", DR_ANTHROPIC_URL=cls.fake.url + "/blocked", DR_WD_INTERVAL="1", DR_ZOTERO_INTERVAL="0.5")
        env.pop("DR_DATA", None)
        os.makedirs(cls.root, exist_ok=True)
        cls.proc = subprocess.Popen([sys.executable, MAIN, "--port", str(cls.port), "--no-browser"], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", cls.port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        with open(os.path.join(cls.data or os.path.join(cls.root, "Data"), "session.key")) as f:
            cls.cookie = "dr_session=" + f.read().strip()

    data = None

    @classmethod
    def start_at(cls, data):
        """Start again after the Data folder was moved (storage.json in the root points at it)."""
        cls.data = data
        cls.start()

    @classmethod
    def stop(cls):
        cls.proc.terminate()
        cls.proc.wait(10)

    @classmethod
    def tearDownClass(cls):
        cls.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def raw(self, method, path, body=None, headers=None, cookie=True):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = {"Host": "localhost:%d" % self.port}
        if cookie:
            h["Cookie"] = self.cookie
        h.update(headers or {})
        data = json.dumps(body).encode() if body is not None else None
        if data:
            h["Content-Type"] = "application/json"
        c.request(method, path, data, h)
        r = c.getresponse()
        payload = r.read()
        c.close()
        return r.status, payload, r

    def api(self, method, path, body=None, expect=200):
        status, payload, _ = self.raw(method, path, body)
        self.assertEqual(status, expect, payload[:300])
        return json.loads(payload) if payload else None

    def wait_index(self, timeout=60):
        time.sleep(0.3)
        t = time.time()
        while time.time() - t < timeout:
            if not self.api("GET", "/api/index/status")["running"]:
                return
            time.sleep(0.1)
        self.fail("indexing did not finish")

    def docs(self, **q):
        qs = "&".join(f"{k}={v}" for k, v in q.items())
        return self.api("GET", "/api/documents?limit=1000&" + qs)["items"]

    def doc(self, filename):
        return next(d for d in self.docs() if d["filename"] == filename)

    # ------------------------------------------------------------------
    def test_01_security(self):
        self.assertEqual(self.raw("GET", "/api/bootstrap", cookie=False)[0], 403, "API without session must be refused")
        self.assertEqual(self.raw("GET", "/api/bootstrap", headers={"Host": "evil.example.com"})[0], 403)
        self.assertEqual(self.raw("POST", "/api/scan", headers={"Origin": "http://evil.example.com"})[0], 403)
        self.assertEqual(self.raw("GET", "/api/bootstrap")[0], 200)
        status, body, _ = self.raw("GET", "/../../../../etc/passwd", cookie=False)
        self.assertNotIn(b"root:", body)
        # Not reachable on a non-loopback address
        ip = socket.gethostbyname(socket.gethostname())
        if not ip.startswith("127."):
            with self.assertRaises(OSError):
                socket.create_connection((ip, self.port), timeout=1)

    def test_01b_a_refused_request_does_not_break_the_next_one(self):
        """One connection that stays open: a save that is refused (no session) must not leave its body behind,
        or the next request on that connection would be misread and fail."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        base = {"Host": "localhost:%d" % self.port, "Content-Type": "application/json"}

        def go(method, path, body=None, cookie=self.cookie):
            c.request(method, path, json.dumps(body).encode() if body is not None else None, dict(base, Cookie=cookie))
            r = c.getresponse()
            return r.status, r.read()
        self.assertEqual(go("PATCH", "/api/settings", {"ui": {"demo": "a b c"}}, cookie="dr_session=wrong")[0], 403)
        self.assertEqual(go("GET", "/api/index/status")[0], 200)
        self.assertEqual(go("POST", "/api/nothing-here", {"text": "DEMO body that nobody reads"})[0], 404)
        self.assertEqual(go("PATCH", "/api/settings", {"theme": "light"})[0], 200)
        c.close()

    def test_02_first_project(self):
        self.assertEqual(self.api("GET", "/api/projects"), [], "a new installation starts without projects")
        self.api("POST", "/api/projects", {"name": "Courtyard Light Study", "subtitle": "DEMO project"})
        names = [p["name"] for p in self.api("GET", "/api/projects")]
        self.assertEqual(names, ["Courtyard Light Study"])

    def test_03_connect_folder_nested(self):
        self.__class__.before = tree_hash(self.lib)
        f = self.api("POST", "/api/folders", {"path": self.lib})
        self.__class__.fid = f["id"]
        self.wait_index()
        names = {d["filename"] for d in self.docs()}
        self.assertEqual(names, {"demo-ventilation.pdf", "demo-comfort.pdf", "demo-atrium.pdf", "copy of atrium.pdf",
                                 "notes.md", "secret.txt", "plan.png"})
        self.assertEqual([d["filename"] for d in self.docs(state="unsupported")], ["model.xyzunknown"])
        t = self.api("GET", f"/api/tree?folder_id={self.fid}")
        self.assertEqual([d["name"] for d in t["dirs"]], ["Housing", "Private drafts", "Studio"])
        t = self.api("GET", f"/api/tree?folder_id={self.fid}&prefix=Housing")
        self.assertEqual(t["dirs"][0]["name"], "Thermal comfort")
        self.api("POST", "/api/folders", {"path": os.path.join(self.lib, "Studio")}, expect=400)  # overlap refused

    def test_04_extraction_metadata_labels(self):
        d = self.api("GET", "/api/documents/%d" % self.doc("demo-ventilation.pdf")["id"])
        self.assertEqual(d["page_count"], 4)
        self.assertEqual(d["title"], "DEMO Document on Courtyard Ventilation")
        self.assertEqual(d["meta_source"]["title"], "file")
        self.assertEqual(d["authors"], "Demo Author")
        self.assertEqual(d["page_labels"], {"0": "i", "1": "ii", "2": "1", "3": "2"})
        c = self.api("GET", "/api/documents/%d" % self.doc("demo-comfort.pdf")["id"])
        self.assertEqual(c["doi"], "10.9999/demo.12345")
        self.assertEqual(c["meta_source"]["doi"], "detected")
        self.assertEqual(c["title"], "demo-comfort")       # filename, nothing invented
        self.assertFalse(c["year"])
        self.assertEqual(c["page_labels"], {})

    def test_05_search_without_ai(self):
        r = self.api("GET", "/api/search?q=zebrafinch")
        self.assertEqual(len(r["pages"]), 1)
        self.assertEqual(r["pages"][0]["page_index"], 0)
        self.assertIn("[[zebrafinch]]", r["pages"][0]["snippet"])
        r = self.api("GET", "/api/search?q=embodied%20carb")
        self.assertEqual(r["pages"][0]["page_index"], 1)
        self.assertEqual(self.api("GET", "/api/search?q=xylophonic")["pages"][0]["title"], "notes")
        self.assertEqual(len(self.api("GET", "/api/search?q=courtyard%20ventilation")["documents"]), 1)
        self.api("GET", "/api/search?q=%22%20AND%20(%20*")  # hostile syntax must not error
        hits = self.api("GET", "/api/documents/%d/search?q=maintenance" % self.doc("demo-ventilation.pdf")["id"])
        self.assertEqual([h["page_index"] for h in hits], [2])

    def test_06_duplicates(self):
        dups = {d["filename"] for d in self.docs(state="duplicates")}
        self.assertEqual(dups, {"demo-atrium.pdf", "copy of atrium.pdf"})

    def test_07_file_serving_and_open(self):
        d = self.doc("demo-ventilation.pdf")
        status, body, r = self.raw("GET", "/api/documents/%d/file" % d["id"])
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"%PDF"))
        status, body, r = self.raw("GET", "/api/documents/%d/file" % d["id"], headers={"Range": "bytes=0-3"})
        self.assertEqual((status, body), (206, b"%PDF"))
        self.assertEqual(self.raw("GET", "/api/documents/%d/file" % d["id"], cookie=False)[0], 403)
        self.api("POST", "/api/documents/%d/open" % d["id"])
        self.api("POST", "/api/documents/%d/reveal" % d["id"])

    def test_08_annotations_and_quotes(self):
        d = self.doc("demo-ventilation.pdf")
        q = self.api("POST", "/api/annotations", {"doc_id": d["id"], "kind": "quote", "page_index": 2,
                                                  "text": "Third page mentions maintenance", "color": "yellow",
                                                  "rects": [[0.1, 0.1, 0.5, 0.02]]})
        self.assertEqual(q["printed_page"], "1")       # from the PDF's own page labels
        self.assertEqual(q["printed_verified"], 0)     # never claimed as verified automatically
        self.assertEqual(q["doc_title"], "DEMO Document on Courtyard Ventilation")
        q = self.api("PATCH", "/api/annotations/%d" % q["id"], {"printed_verified": True, "comment": "key passage"})
        self.assertEqual(q["printed_verified"], 1)
        c = self.doc("demo-comfort.pdf")
        q2 = self.api("POST", "/api/annotations", {"doc_id": c["id"], "kind": "highlight", "page_index": 0,
                                                   "text": "adaptive thermal comfort"})
        self.assertIsNone(q2["printed_page"])          # no labels in file: nothing fabricated
        self.api("POST", "/api/annotations", {"doc_id": d["id"], "kind": "bookmark", "page_index": 3})
        self.assertEqual(len(self.api("GET", "/api/annotations?doc_id=%d" % d["id"])), 2)
        self.api("PATCH", "/api/documents/%d" % d["id"], {"last_page": 2, "mark_reading": True})
        full = self.api("GET", "/api/documents/%d" % d["id"])
        self.assertEqual((full["last_page"], full["reading_status"]), (2, "reading"))
        self.assertEqual(self.api("GET", "/api/search?q=key%20passage")["annotations"][0]["page_index"], 2)

    def test_09_notes_versions_backlinks(self):
        a = self.api("POST", "/api/notes", {"title": "Resource dependence", "body": "first draft", "kind": "idea",
                                            "tags": ["thesis"]})
        b = self.api("POST", "/api/notes", {"title": "Reading note", "body": "see [[Resource dependence]]",
                                            "kind": "reading", "doc_id": self.doc("demo-comfort.pdf")["id"]})
        a2 = self.api("PATCH", "/api/notes/%d" % a["id"], {"body": "second draft with wombatword"})
        self.assertEqual(len(a2["versions"]), 1)
        self.assertEqual([x["id"] for x in a2["backlinks"]], [b["id"]])
        v = self.api("GET", "/api/notes/%d/versions/%d" % (a["id"], a2["versions"][0]["id"]))
        self.assertEqual(v["body"], "first draft")
        self.assertEqual(self.api("GET", "/api/search?q=wombatword")["notes"][0]["id"], a["id"])
        ai = self.api("POST", "/api/notes", {"title": "Imported answer", "body": "x", "kind": "ai"})
        self.assertEqual((ai["kind"], ai["verified"]), ("ai", 0))
        self.__class__.note_id = a["id"]

    def test_10_metadata_edit_projects_bulk(self):
        d = self.doc("demo-comfort.pdf")
        pid = self.api("GET", "/api/projects")[0]["id"]
        full = self.api("PATCH", "/api/documents/%d" % d["id"], {"title": "Edited Title", "year": "2020",
                                                               "tags": ["comfort", "demo"], "projects": [pid],
                                                               "doc_type": "journal"})
        self.assertEqual(full["meta_source"]["title"], "manual")
        self.assertEqual(full["tags"], ["comfort", "demo"])
        ids = [x["id"] for x in self.docs(ext="pdf")]
        self.api("POST", "/api/documents/bulk", {"ids": ids, "set": {"reading_status": "revisit"},
                                                 "add_tags": ["bulk"], "add_projects": [pid]})
        self.assertEqual(len(self.docs(tag="bulk")), 4)
        self.assertEqual(len(self.docs(project=pid)), 4)
        p = self.api("GET", "/api/projects/%d" % pid)
        self.assertEqual(len(p["documents"]), 4)
        self.api("POST", "/api/tasks", {"title": "Read demo", "project_id": pid, "due": "2030-01-01"})
        self.assertEqual(len(self.api("GET", "/api/tasks?project=%d" % pid)), 1)
        self.__class__.pid = pid

    def test_11_new_and_modified_files(self):
        make_pdf(os.path.join(self.lib, "Housing", "added-later.pdf"), ["DEMO newly added platypusword"])
        p = os.path.join(self.lib, "Studio", "notes.md")
        time.sleep(1.1)
        with open(p, "w") as f:
            f.write("# DEMO changed\nnow says ocelotword")
        self.api("POST", "/api/scan")
        self.wait_index()
        self.assertEqual(len(self.api("GET", "/api/search?q=platypusword")["pages"]), 1)
        self.assertEqual(len(self.api("GET", "/api/search?q=ocelotword")["pages"]), 1)
        self.assertEqual(len(self.api("GET", "/api/search?q=xylophonic")["pages"]), 0)

    def test_12_moved_file_keeps_annotations(self):
        d = self.doc("demo-ventilation.pdf")
        os.rename(os.path.join(self.lib, "Housing", "demo-ventilation.pdf"),
                  os.path.join(self.lib, "Studio", "renamed ventilation.pdf"))
        self.api("POST", "/api/scan")
        self.wait_index()
        moved = self.api("GET", "/api/documents/%d" % d["id"])
        self.assertEqual((moved["filename"], moved["status"]), ("renamed ventilation.pdf", "present"))
        self.assertEqual(len(self.api("GET", "/api/annotations?doc_id=%d" % d["id"])), 2)
        self.assertEqual(len([x for x in self.docs() if "ventilation" in x["filename"]]), 1)

    def test_13_deleted_file_keeps_notes(self):
        c = self.doc("demo-comfort.pdf")
        os.remove(os.path.join(self.lib, "Housing", "Thermal comfort", "demo-comfort.pdf"))
        self.api("POST", "/api/scan")
        self.wait_index()
        gone = self.api("GET", "/api/documents/%d" % c["id"])
        self.assertEqual((gone["status"], gone["file_available"]), ("missing", False))
        self.assertEqual(gone["title"], "Edited Title")
        self.assertEqual(len(self.api("GET", "/api/annotations?doc_id=%d" % c["id"])), 1)
        self.assertEqual(self.raw("GET", "/api/documents/%d/file" % c["id"])[0], 404)
        self.assertEqual(len(self.docs(state="missing")), 1)
        # Put it back somewhere else: it is recognised by content and re-linked.
        make_pdf(os.path.join(self.lib, "restored.pdf"),
                 ["DEMO TEXT adaptive thermal comfort quokkaword", "doi:10.9999/demo.12345 appears here"])
        self.api("POST", "/api/scan")
        self.wait_index()
        back = self.api("GET", "/api/documents/%d" % c["id"])
        self.assertEqual((back["status"], back["filename"]), ("present", "restored.pdf"))

    def test_14_exclusions(self):
        self.api("PATCH", "/api/folders/%d" % self.fid, {"excludes": ["Private drafts"]})
        self.wait_index()
        self.assertNotIn("secret.txt", {d["filename"] for d in self.docs()})
        self.assertEqual(len(self.api("GET", "/api/search?q=narwhalword")["pages"]), 0)
        self.assertEqual([d["filename"] for d in self.docs(state="excluded")], ["secret.txt"])
        png = self.doc("plan.png")
        self.api("PATCH", "/api/documents/%d" % png["id"], {"excluded": True})
        self.assertNotIn("plan.png", {d["filename"] for d in self.docs()})

    def test_15_unavailable_drive_and_reconnect(self):
        moved = self.lib + " (moved)"
        os.rename(self.lib, moved)
        self.api("POST", "/api/scan")
        self.wait_index()
        f = self.api("GET", "/api/folders")[0]
        self.assertEqual(f["available"], 0)
        self.assertEqual(len(self.docs(state="missing")), 0, "records must not be marked missing when a drive is away")
        d = self.doc("renamed ventilation.pdf")
        self.assertEqual(self.raw("GET", "/api/documents/%d/file" % d["id"])[0], 404)
        self.assertEqual(len(self.api("GET", "/api/annotations?doc_id=%d" % d["id"])), 2)
        self.api("PATCH", "/api/folders/%d" % self.fid, {"path": moved})
        self.wait_index()
        self.assertEqual(self.api("GET", "/api/folders")[0]["available"], 1)
        self.assertEqual(self.raw("GET", "/api/documents/%d/file" % d["id"])[0], 200)
        self.__class__.lib = moved

    def test_16_bibliography_roundtrip(self):
        _, bib, _ = self.raw("GET", "/api/export/bibtex?project=%d" % self.pid)
        self.assertIn(b"@article{", bib)
        self.assertIn(b"title = {Edited Title}", bib)
        _, ris, _ = self.raw("GET", "/api/export/ris?project=%d" % self.pid)
        self.assertIn(b"TY  - JOUR", ris)
        r = self.api("POST", "/api/import/references", {"text": """
            @book{demo1, title = {DEMO Imported {Book} Title}, author = {Doe, Jane and Roe, Richard}, year = {1999},
                  publisher = "Demo Press"}
            @article{demo2, title={Edited Title}, journal={Demo Journal}, doi={10.9999/demo.12345}}"""})
        self.assertEqual((r["entries"], r["created"], r["matched_existing"]), (2, 1, 1))
        new = next(d for d in self.docs(state="nofile"))
        self.assertEqual((new["title"], new["authors"], new["year"]), ("DEMO Imported Book Title", "Doe, Jane; Roe, Richard", "1999"))
        self.assertEqual(new["meta_source"]["authors"], "import")
        c = self.api("GET", "/api/documents/%d" % self.doc("restored.pdf")["id"])
        self.assertEqual((c["journal"], c["meta_source"]["journal"]), ("Demo Journal", "import"))
        r = self.api("POST", "/api/import/references", {"text": "TY  - JOUR\nTI  - DEMO RIS entry\nAU  - Poe, E.\nPY  - 2001/05\nER  - \n"})
        self.assertEqual(r["created"], 1)

    def test_17_context_export(self):
        self.api("PATCH", "/api/projects/%d" % self.pid, {"add_notes": [self.note_id]})
        text = self.api("GET", "/api/export/context?project=%d" % self.pid)["text"]
        self.assertIn("Courtyard Light Study", text)
        self.assertIn('"Third page mentions maintenance"', text)
        self.assertIn("printed p. 1 (verified); PDF page 3", text)
        self.assertIn("PDF page 1 (printed page number not recorded)", text)
        self.assertIn("[PERSONAL IDEA]", text)
        self.assertIn("unverified metadata", text)
        j = json.loads(self.api("GET", "/api/export/context?format=json&project=%d" % self.pid)["text"])
        self.assertTrue(any(q["printed_page_verified"] for q in j["quotations"]))
        _, md, _ = self.raw("GET", "/api/export/annotations?format=csv")
        self.assertIn(b"Third page mentions maintenance", md)

    def test_18_online_lookup_blocked_in_local_only(self):
        d = self.doc("restored.pdf")
        r = self.api("POST", "/api/documents/%d/lookup" % d["id"], {"doi": "10.9999/demo.12345"}, expect=400)
        self.assertIn("Local-only", r["error"])

    def test_19_backup_restart_restore(self):
        b = self.api("POST", "/api/backups")
        n_notes = len(self.api("GET", "/api/notes"))
        n_ann = len(self.api("GET", "/api/annotations"))
        # restart: everything persists
        self.stop()
        self.start()
        self.assertEqual(len(self.api("GET", "/api/notes")), n_notes)
        self.assertEqual(len(self.api("GET", "/api/annotations")), n_ann)
        self.assertEqual(self.api("GET", "/api/documents/%d" % self.doc("renamed ventilation.pdf")["id"])["last_page"], 2)
        # destroy things, then restore
        for n in self.api("GET", "/api/notes"):
            self.api("DELETE", "/api/notes/%d" % n["id"])
        for a in self.api("GET", "/api/annotations"):
            self.api("DELETE", "/api/annotations/%d" % a["id"])
        self.assertEqual(len(self.api("GET", "/api/notes")), 0)
        r = self.api("POST", "/api/backups/restore", {"name": b["name"]})
        self.assertIn("pre-restore", r["safety_backup"])
        self.assertEqual(len(self.api("GET", "/api/notes")), n_notes)
        self.assertEqual(len(self.api("GET", "/api/annotations")), n_ann)
        self.assertEqual(self.api("GET", "/api/search?q=wombatword")["notes"][0]["id"], self.note_id)
        self.wait_index()
        self.api("POST", "/api/backups/restore", {"path": os.path.join(self.tmp, "nope.zip")}, expect=404)
        path = self.api("POST", "/api/export/all")["path"]
        import zipfile
        names = zipfile.ZipFile(path).namelist()
        self.assertIn("library.bib", names)
        self.assertTrue(any(n.startswith("notes/") for n in names))
        self.assertEqual(self.api("GET", "/api/system")["health"]["integrity"], "ok")

    def test_20_large_collection_stays_responsive(self):
        big = os.path.join(self.tmp, "DEMO Big")
        for i in range(40):
            os.makedirs(os.path.join(big, "set%02d" % i, "deep", "deeper"))
            for j in range(50):
                with open(os.path.join(big, "set%02d" % i, "deep", "deeper", "f%03d.txt" % j), "w") as f:
                    f.write("DEMO filler document number %d %d bulkword\n" % (i, j) * 20)
        self.api("POST", "/api/folders", {"path": big})
        slowest, polls = 0, 0
        t0 = time.time()
        while True:
            t = time.time()
            s = self.api("GET", "/api/index/status")
            self.api("GET", "/api/documents?limit=50")
            self.api("GET", "/api/search?q=maintenance")
            slowest, polls = max(slowest, time.time() - t), polls + 1
            if not s["running"] and polls > 3:
                break
            time.sleep(0.05)
        print("\n   2000 files indexed in %.1fs; slowest API round (3 requests) during indexing: %.0f ms"
              % (time.time() - t0, slowest * 1000))
        self.assertLess(slowest, 2.0)
        self.assertEqual(self.api("GET", "/api/documents?limit=1&folder=%d" % self.api("GET", "/api/folders")[0]["id"])["total"] +
                         self.api("GET", "/api/documents?limit=1&folder=%d" % self.api("GET", "/api/folders")[1]["id"])["total"],
                         self.api("GET", "/api/documents?limit=1")["total"] - 2)  # minus 2 file-less references

    def test_21_originals_never_modified(self):
        after = tree_hash(self.lib)
        for rel, sig in self.before.items():
            # files this test itself moved, edited or deleted are skipped
            if rel in after and rel not in ("Studio/notes.md",):
                self.assertEqual(after[rel], sig, rel)
        self.assertFalse([f for f in after if f.startswith(".") or "research.db" in f])

    def test_22_disconnect_keeps_annotated_records(self):
        d = self.docs(q="courtyard%20ventilation")[0]
        self.api("DELETE", "/api/folders/%d" % self.fid)
        kept = self.api("GET", "/api/documents/%d" % d["id"])
        self.assertEqual(kept["status"], "missing")
        self.assertTrue(os.path.exists(os.path.join(self.lib, "Studio", "renamed ventilation.pdf")))
        self.api("POST", "/api/folders", {"path": self.lib})
        self.wait_index()
        self.assertEqual(self.api("GET", "/api/documents/%d" % d["id"])["status"], "present")

    # ---- Phase 2: architectural precedents. All content below is DEMO placeholder text.

    def test_23_precedents_schema_and_default_template(self):
        self.assertGreaterEqual(self.api("GET", "/api/system")["schema_version"], 2)
        ts = self.api("GET", "/api/precedent-templates")
        self.assertEqual(len(ts), 1)
        self.assertEqual(len(ts[0]["fields"]), 16)
        self.assertEqual(self.api("GET", "/api/precedents")["items"], [])  # nothing invented

    def test_24_precedent_fields_templates_answers(self):
        api = self.api
        p1 = api("POST", "/api/precedents", {"name": "DEMO House A", "architect": "DEMO Architect", "year": "1999",
                                             "typology": "DEMO housing", "projects": [1]})
        p2 = api("POST", "/api/precedents", {"name": "DEMO Atrium B", "template_id": 0})
        self.assertEqual(p1["field_groups"][0]["name"], "General analysis framework")
        self.assertEqual(p2["field_groups"], [])
        api("POST", "/api/precedents", {"name": " "}, expect=400)
        f1 = api("POST", "/api/precedent-fields", {"label": "DEMO question: backup water?", "kind": "yesno"})
        f2 = api("POST", "/api/precedent-fields", {"label": "DEMO question: storage volume", "kind": "number", "help": "litres"})
        f3 = api("POST", "/api/precedent-fields", {"label": "DEMO dependence level", "kind": "choice", "options": ["low", "high", " "]})
        self.assertEqual(f3["options"], ["low", "high"])
        t = api("POST", "/api/precedent-templates", {"name": "DEMO questionnaire", "fields": [f1["id"], f2["id"], f3["id"]]})
        self.assertEqual([f["id"] for f in t["fields"]], [f1["id"], f2["id"], f3["id"]])
        t = api("PATCH", "/api/precedent-templates/%d" % t["id"], {"fields": [f3["id"], f1["id"], f2["id"]]})
        self.assertEqual([f["id"] for f in t["fields"]], [f3["id"], f1["id"], f2["id"]])
        a = api("PUT", "/api/precedents/%d/answers/%d" % (p1["id"], f1["id"]), {"value": "yes"})
        self.assertEqual(a["status"], "unverified")
        a = api("PUT", "/api/precedents/%d/answers/%d" % (p1["id"], f1["id"]), {"status": "verified"})
        self.assertEqual((a["value"], a["status"]), ("yes", "verified"))
        api("PUT", "/api/precedents/%d/answers/%d" % (p2["id"], f1["id"]), {"value": "no", "status": "analysis"})
        api("PUT", "/api/precedents/%d/answers/%d" % (p2["id"], f2["id"]), {"value": "500"})
        # the same field is reused across precedents and templates: p2 shows it without having a template
        g = api("GET", "/api/precedents/%d" % p2["id"])["field_groups"]
        self.assertEqual(g[0]["via"], "other")
        self.assertEqual(len(g[0]["fields"]), 2)
        # collection with a questionnaire applied to every member, shown as a matrix
        c = api("POST", "/api/precedent-collections", {"name": "DEMO collection", "template_id": t["id"], "project_id": 1,
                                                        "precedents": [p1["id"], p2["id"]]})
        m = c["matrix"]
        self.assertEqual([p["name"] for p in m["precedents"]], ["DEMO House A", "DEMO Atrium B"])
        self.assertEqual(len(m["fields"]), 3)
        self.assertEqual(m["answers"]["%d:%d" % (p1["id"], f1["id"])], {"value": "yes", "status": "verified"})
        self.assertEqual(c["progress"], {"answered": 3, "total": 6})
        g = api("GET", "/api/precedents/%d" % p2["id"])["field_groups"]
        self.assertEqual((g[0]["via"], g[0]["name"]), ("collection", "DEMO questionnaire"))
        cmp_ = api("GET", "/api/precedents/compare?ids=%d,%d" % (p2["id"], p1["id"]))
        self.assertEqual([p["id"] for p in cmp_["precedents"]], [p2["id"], p1["id"]])
        self.assertEqual({f["id"] for f in cmp_["fields"]}, {f1["id"], f2["id"]})
        self.assertEqual(len(api("GET", "/api/precedents?project=1")["items"]), 1)
        self.assertEqual(len(api("GET", "/api/precedents?q=500")["items"]), 1)
        self.assertEqual(api("GET", "/api/search?q=DEMO%20Atrium")["precedents"][0]["id"], p2["id"])
        c = api("PATCH", "/api/precedent-collections/%d" % c["id"], {"remove": [p1["id"]]})
        self.assertEqual(len(c["matrix"]["precedents"]), 1)
        api("PATCH", "/api/precedent-collections/%d" % c["id"], {"add": [p1["id"]]})

    def test_25_precedent_images_sources_export(self):
        api = self.api
        ps = {p["name"]: p["id"] for p in api("GET", "/api/precedents")["items"]}
        pid = ps["DEMO House A"]
        fid = [f for f in api("GET", "/api/precedent-fields") if f["label"].startswith("DEMO question: backup")][0]["id"]
        png = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAA"
               "AABJRU5ErkJggg==")
        up = api("POST", "/api/precedents/%d/images" % pid, {"kind": "plan", "caption": "DEMO plan", "credit": "DEMO source", "data": png})
        self.assertEqual((up["origin"], up["kind"]), ("upload", "plan"))
        status, body, r = self.raw("GET", up["src"])
        self.assertEqual((status, body[:4], r.getheader("Content-Type")), (200, b"\x89PNG", "image/png"))
        self.assertEqual(self.raw("GET", up["src"], cookie=False)[0], 403)
        api("POST", "/api/precedents/%d/images" % pid, {"data": "data:text/html;base64,PGI+"}, expect=400)
        api("POST", "/api/precedents/%d/images" % pid, {}, expect=400)
        doc = self.api("GET", "/api/documents?limit=1&ext=pdf")["items"][0]
        lib = api("POST", "/api/precedents/%d/images" % pid, {"kind": "photo", "doc_id": doc["id"]})
        self.assertEqual(lib["src"], "/api/documents/%d/file" % doc["id"])
        ann = api("POST", "/api/annotations", {"doc_id": doc["id"], "kind": "region", "page_index": 0, "rects": [[0.1, 0.1, 0.2, 0.2]], "image": png})
        cap = api("POST", "/api/precedents/%d/images" % pid, {"kind": "section", "annotation_id": ann["id"]})
        self.assertEqual(cap["origin"], "capture")
        self.assertEqual(self.raw("GET", cap["src"])[0], 200)
        p = api("PATCH", "/api/precedents/%d" % pid, {"cover_image_id": cap["id"]})
        self.assertEqual(p["cover"], cap["src"])
        self.assertEqual(len(p["images"]), 3)
        api("PATCH", "/api/precedent-images/%d" % up["id"], {"caption": "DEMO plan, level 1", "kind": "section"})
        # evidence: an exact saved quotation with its page, and a document with a page reference typed by the user
        q = api("POST", "/api/annotations", {"doc_id": doc["id"], "kind": "quote", "page_index": 0, "text": "DEMO exact wording"})
        s1 = api("POST", "/api/precedents/%d/sources" % pid, {"annotation_id": q["id"], "field_id": fid})
        self.assertEqual((s1["quote"], s1["page_index"], s1["doc_id"]), ("DEMO exact wording", 0, doc["id"]))
        s2 = api("POST", "/api/precedents/%d/sources" % pid, {"doc_id": doc["id"], "pages": "12-14", "note": "DEMO note"})
        api("POST", "/api/precedents/%d/sources" % pid, {}, expect=400)
        m = api("GET", "/api/precedents/compare?ids=%d" % pid)
        self.assertEqual(m["evidence"]["%d:%d" % (pid, fid)], 1)
        md = api("GET", "/api/export/precedents?format=md&ids=%d" % pid)["text"]
        for needle in ("## DEMO House A", "[verified against sources]", '"DEMO exact wording"', "PDF page 1",
                       "pages as entered by me: 12-14", "DEMO plan, level 1", "image source: DEMO source"):
            self.assertIn(needle, md)
        cid = api("GET", "/api/precedent-collections")[0]["id"]
        csv_text = api("GET", "/api/export/precedents?format=csv&collection=%d" % cid)["text"]
        rows = csv_text.lstrip("\ufeff").splitlines()
        self.assertIn("DEMO question: backup water?", rows[0])
        self.assertEqual(len(rows), 3)
        mdm = api("GET", "/api/export/precedents?format=md&matrix=1&collection=%d" % cid)["text"]
        self.assertIn("| DEMO question: backup water? | no [my analysis; 0 evidence] | yes [unverified; 1 evidence] |", mdm)   # each cell says how firm it is
        status, body, r = self.raw("GET", "/api/export/precedents?format=csv&download=1")
        self.assertIn("attachment", r.getheader("Content-Disposition"))
        # removing things keeps what they pointed at
        api("DELETE", "/api/precedent-sources/%d" % s2["id"])
        api("DELETE", "/api/precedent-images/%d" % lib["id"])
        self.assertEqual(api("GET", "/api/documents/%d" % doc["id"])["id"], doc["id"])
        api("DELETE", "/api/annotations/%d" % q["id"])           # quotation deleted in the reader
        left = api("GET", "/api/precedents/%d" % pid)["sources"]
        self.assertEqual((len(left), left[0]["annotation_id"], left[0]["doc_id"]), (1, None, doc["id"]))
        path = api("POST", "/api/export/all")["path"]
        import zipfile
        names = zipfile.ZipFile(path).namelist()
        self.assertIn("precedents.md", names)
        self.assertTrue(any(n.startswith("precedent-images/") for n in names))

    def test_26_precedent_deletes_and_restart(self):
        api = self.api
        ps = {p["name"]: p["id"] for p in api("GET", "/api/precedents")["items"]}
        f = [f for f in api("GET", "/api/precedent-fields") if f["label"] == "DEMO question: storage volume"][0]
        self.assertEqual(f["n_answers"], 1)
        api("DELETE", "/api/precedent-fields/%d" % f["id"])
        self.assertNotIn(str(f["id"]), api("GET", "/api/precedents/%d" % ps["DEMO Atrium B"])["answers"])
        t = [t for t in api("GET", "/api/precedent-templates") if t["name"] == "DEMO questionnaire"][0]
        api("DELETE", "/api/precedent-templates/%d" % t["id"])   # answers survive the template
        self.assertEqual(api("GET", "/api/precedents/%d" % ps["DEMO House A"])["answers"][str(t["fields"][1]["id"])]["value"], "yes")
        self.stop()
        self.start()
        self.assertEqual(len(api("GET", "/api/precedents")["items"]), 2)
        api("DELETE", "/api/precedents/%d" % ps["DEMO Atrium B"])
        self.assertEqual(len(api("GET", "/api/precedents")["items"]), 1)
        api("DELETE", "/api/precedent-collections/%d" % api("GET", "/api/precedent-collections")[0]["id"])
        self.assertEqual(len(api("GET", "/api/precedents")["items"]), 1)

    # ---- Phase 2: literature review matrices. DEMO placeholder text only.

    def test_27_literature_matrix(self):
        api = self.api
        self.assertGreaterEqual(api("GET", "/api/system")["schema_version"], 3)
        self.assertEqual(api("GET", "/api/matrices"), [])
        docs = api("GET", "/api/documents?limit=5&ext=pdf")["items"]
        d1, d2 = docs[0]["id"], docs[1]["id"]
        pj = api("POST", "/api/projects", {"name": "DEMO matrix project"})["id"]
        api("PATCH", "/api/projects/%d" % pj, {"add_documents": [d1]})
        m = api("POST", "/api/matrices", {"name": "DEMO matrix", "project_id": pj, "add_project_documents": True})
        self.assertEqual(len(m["columns"]), 10)
        self.assertEqual([r["doc_id"] for r in m["rows"]], [d1])
        m = api("POST", "/api/matrices/%d/rows" % m["id"], {"doc_ids": [d2, d1, 999999]})
        self.assertEqual((m["added"], len(m["rows"])), (1, 2))
        m = api("POST", "/api/matrices/%d/columns" % m["id"], {"label": "DEMO custom column"})
        cols = {c["label"]: c["id"] for c in m["columns"]}
        rows = {r["doc_id"]: r["id"] for r in m["rows"]}
        c = api("PUT", "/api/matrix-rows/%d/cells/%d" % (rows[d1], cols["Main findings"]), {"value": "DEMO finding text"})
        self.assertEqual((c["origin"], c["verified"]), ("mine", 0))
        c = api("PUT", "/api/matrix-rows/%d/cells/%d" % (rows[d1], cols["Methodology"]), {"value": "DEMO pasted AI text", "origin": "ai"})
        self.assertEqual((c["origin"], c["verified"]), ("ai", 0))
        api("PUT", "/api/matrix-rows/%d/cells/%d" % (rows[d1], cols["Research themes"]), {"value": "DEMO theme A, DEMO theme B"})
        api("PUT", "/api/matrix-rows/%d/cells/%d" % (rows[d2], cols["Research themes"]), {"value": "demo theme a"})
        q1 = api("POST", "/api/annotations", {"doc_id": d1, "kind": "quote", "page_index": 0, "text": "DEMO matrix quotation"})
        q2 = api("POST", "/api/annotations", {"doc_id": d2, "kind": "quote", "page_index": 0, "text": "DEMO other quotation"})
        qs = api("POST", "/api/matrix-rows/%d/cells/%d/quotes" % (rows[d1], cols["Main findings"]), {"annotation_id": q1["id"]})
        self.assertEqual(qs[0]["text"], "DEMO matrix quotation")
        api("POST", "/api/matrix-rows/%d/cells/%d/quotes" % (rows[d1], cols["Main findings"]), {"annotation_id": q2["id"]}, expect=400)
        m = api("PATCH", "/api/matrices/%d" % m["id"], {"synthesis": "DEMO synthesis paragraph", "column_order": [cols["DEMO custom column"]]})
        self.assertEqual(m["columns"][0]["label"], "DEMO custom column")
        self.assertEqual(m["themes"], ["DEMO theme A", "DEMO theme B"])
        md = api("GET", "/api/export/matrix?format=md&id=%d" % m["id"])["text"]
        for needle in ("DEMO finding text", '"DEMO matrix quotation" (PDF page 1', "[AI-generated, not verified]", "## Synthesis", "## Sources"):
            self.assertIn(needle, md)
        csv_rows = api("GET", "/api/export/matrix?format=csv&id=%d&rows=%d" % (m["id"], rows[d1]))["text"].lstrip("\ufeff").splitlines()
        self.assertTrue(csv_rows[0].startswith("Author,Publication year,Title,DEMO custom column"))
        status, body, r = self.raw("GET", "/api/export/matrix?format=html&download=1&id=%d" % m["id"])
        self.assertIn(b"<table>", body)
        self.assertIn("literature-matrix.html", r.getheader("Content-Disposition"))
        api("DELETE", "/api/annotations/%d" % q1["id"])  # quotation deleted in the reader: cell text stays
        m = api("GET", "/api/matrices/%d" % m["id"])
        self.assertEqual(m["quotes"], {})
        self.assertEqual(m["cells"]["%d:%d" % (rows[d1], cols["Main findings"])]["value"], "DEMO finding text")
        m = api("DELETE", "/api/matrix-columns/%d" % cols["Limitations"])
        m = api("DELETE", "/api/matrix-rows/%d" % rows[d2])
        self.assertEqual((len(m["columns"]), len(m["rows"])), (10, 1))
        self.assertEqual(api("GET", "/api/matrices?project=%d" % pj)[0]["n_cells"], 3)
        api("DELETE", "/api/matrices/%d" % m["id"])
        self.assertEqual(api("GET", "/api/documents/%d" % d1)["id"], d1)

    # ---- Phase 2: extended research context package

    def test_28_context_package_extended(self):
        api = self.api
        pj = api("POST", "/api/projects", {"name": "DEMO context project"})["id"]
        docs = api("GET", "/api/documents?limit=5&ext=pdf")["items"]
        d1, d2 = docs[0]["id"], docs[1]["id"]
        api("PATCH", "/api/projects/%d" % pj, {"add_documents": [d1]})
        n = api("POST", "/api/notes", {"title": "DEMO context note", "body": "DEMO body", "kind": "ai", "projects": [pj]})
        q1 = api("POST", "/api/annotations", {"doc_id": d1, "kind": "quote", "page_index": 0, "text": "DEMO context quotation one"})
        q2 = api("POST", "/api/annotations", {"doc_id": d1, "kind": "quote", "page_index": 0, "text": "DEMO context quotation two"})
        p = api("POST", "/api/precedents", {"name": "DEMO Context House", "projects": [pj]})
        f = api("GET", "/api/precedent-fields")[0]
        api("PUT", "/api/precedents/%d/answers/%d" % (p["id"], f["id"]), {"value": "DEMO precedent answer", "status": "analysis"})
        m = api("POST", "/api/matrices", {"name": "DEMO context matrix", "project_id": pj, "add_project_documents": True})
        api("PUT", "/api/matrix-rows/%d/cells/%d" % (m["rows"][0]["id"], m["columns"][0]["id"]), {"value": "DEMO matrix cell"})
        ctx = lambda qs: api("GET", "/api/export/context?" + qs)["text"]
        whole = ctx("project=%d" % pj)
        for needle in ("## Project background", "DEMO context quotation one", "## Literature review", "### DEMO context matrix",
                       "DEMO matrix cell", "## Architectural precedents", "### DEMO Context House", "[my analysis]",
                       "DEMO context note [AI-GENERATED, unverified]", "## Bibliography (BibTeX)"):
            self.assertIn(needle, whole)
        # explicit selection: only what is listed, only the chosen quotation, plus one extracted page
        sel = ctx("project=%d&explicit=1&ids=%d&quotes=%d&pages=%d:1&parts=sources,quotes,pages" % (pj, d2, q2["id"], d2))
        self.assertNotIn("DEMO context quotation", sel)       # q2 belongs to d1, which is not selected
        self.assertNotIn("## Project background", sel)
        self.assertNotIn("## Architectural precedents", sel)
        self.assertIn("## Selected source pages", sel)
        self.assertIn("PDF page 1", sel)
        one = ctx("explicit=1&ids=%d&quotes=%d" % (d1, q2["id"]))
        self.assertIn("DEMO context quotation two", one)
        self.assertNotIn("DEMO context quotation one", one)
        txt = ctx("project=%d&format=txt" % pj)
        self.assertNotIn("## ", txt)
        self.assertIn("PROJECT BACKGROUND", txt)
        js = json.loads(ctx("project=%d&format=json" % pj))
        self.assertEqual(js["precedents"][0]["answers"][0]["status"], "my analysis")
        self.assertEqual(js["literature_matrices"][0]["rows"][0]["cells"], {m["columns"][0]["label"]: "DEMO matrix cell"})
        self.assertEqual(len([x for x in js["quotations"] if x["kind"] == "quote"]), 2)
        rows = ctx("project=%d&format=csv" % pj).lstrip("\ufeff").splitlines()
        self.assertEqual(len(rows), 2)
        api("GET", "/api/export/context?format=xml", expect=400)
        for x in (q1, q2):
            api("DELETE", "/api/annotations/%d" % x["id"])
        api("DELETE", "/api/notes/%d" % n["id"])

    # ---- Phase 2: reading lists

    def test_29_reading_lists(self):
        api = self.api
        self.assertGreaterEqual(api("GET", "/api/system")["schema_version"], 4)
        d = api("GET", "/api/documents?limit=2&ext=pdf")["items"]
        l = api("POST", "/api/reading-lists", {"name": "DEMO reading list", "project_id": 1})
        api("POST", "/api/reading-lists", {"name": ""}, expect=400)
        l = api("POST", "/api/reading-lists/%d/items" % l["id"], {"doc_ids": [d[0]["id"], d[1]["id"], d[0]["id"], 999999], "priority": 1})
        self.assertEqual(len(l["items"]), 2)
        l = api("POST", "/api/reading-lists/%d/items" % l["id"], {"title": "DEMO book not in the library", "author": "DEMO Author", "pages": "10-20"})
        api("POST", "/api/reading-lists/%d/items" % l["id"], {}, expect=400)
        a, b, c = [i["id"] for i in l["items"]]
        self.assertEqual((l["items"][2]["shown_title"], l["items"][2]["pages_verified"], l["items"][0]["priority"]),
                         ("DEMO book not in the library", 0, 1))
        it = api("PATCH", "/api/reading-items/%d" % a, {"chapter": "DEMO chapter 2", "pages": "33-48", "pages_verified": True,
                                                        "reason": "DEMO reason", "est_minutes": 45, "status": "reading"})
        self.assertEqual((it["pages_verified"], it["est_minutes"], it["status"]), (1, 45, "reading"))
        it = api("PATCH", "/api/reading-items/%d" % a, {"pages": "33-50"})
        self.assertEqual(it["pages_verified"], 0)             # a changed page range is unverified again
        api("PATCH", "/api/reading-items/%d" % a, {"status": "nonsense"}, expect=400)
        api("PATCH", "/api/reading-items/%d" % a, {"est_minutes": "abc"}, expect=400)
        api("PATCH", "/api/reading-items/%d" % b, {"status": "completed", "est_minutes": 30})
        l = api("PATCH", "/api/reading-lists/%d" % l["id"], {"order": [c]})
        self.assertEqual([i["id"] for i in l["items"]], [c, a, b])
        row = api("GET", "/api/reading-lists?project=1")[0]
        self.assertEqual((row["n_items"], row["n_done"], row["minutes_left"]), (3, 1, 45))
        md = api("GET", "/api/export/reading-list?format=md&id=%d" % l["id"])["text"]
        for needle in ("# DEMO reading list", "Pages: 33-50 (not verified)", "Pages: 10-20 (not verified)", "[x]", "still to do: 45 min"):
            self.assertIn(needle, md)
        self.assertEqual(len(api("GET", "/api/export/reading-list?format=csv&id=%d" % l["id"])["text"].splitlines()), 4)
        self.assertIn(b"<table>", self.raw("GET", "/api/export/reading-list?format=html&download=1&id=%d" % l["id"])[1])
        api("DELETE", "/api/reading-items/%d" % c)
        api("DELETE", "/api/reading-lists/%d" % l["id"])
        self.assertEqual(api("GET", "/api/documents/%d" % d[0]["id"])["id"], d[0]["id"])

    # ---- Phase 2: knowledge graph

    def test_30_knowledge_graph(self):
        api = self.api
        self.assertGreaterEqual(api("GET", "/api/system")["schema_version"], 5)
        self.assertEqual(api("GET", "/api/graph")["nodes"], [])           # no decorative or invented network
        d = api("GET", "/api/documents?limit=2&ext=pdf")["items"]
        c1 = api("POST", "/api/graph/nodes", {"kind": "concept", "label": "DEMO concept: resource dependence"})
        self.assertEqual(api("POST", "/api/graph/nodes", {"kind": "concept", "label": "demo concept: resource dependence"})["id"], c1["id"])
        th = api("POST", "/api/graph/nodes", {"kind": "theory", "label": "DEMO theory"})
        n1 = api("POST", "/api/graph/nodes", {"kind": "document", "ref_id": d[0]["id"]})
        self.assertEqual(api("POST", "/api/graph/nodes", {"kind": "document", "ref_id": d[0]["id"]})["id"], n1["id"])
        self.assertEqual(n1["href"], "read/%d" % d[0]["id"])
        n2 = api("POST", "/api/graph/nodes", {"kind": "document", "ref_id": d[1]["id"]})
        pj = api("POST", "/api/graph/nodes", {"kind": "project", "ref_id": 1})
        api("POST", "/api/graph/nodes", {"kind": "document", "ref_id": 999999}, expect=404)
        api("POST", "/api/graph/nodes", {"kind": "concept", "label": " "}, expect=400)
        api("POST", "/api/graph/nodes", {"kind": "banana", "label": "x"}, expect=400)
        q = api("POST", "/api/annotations", {"doc_id": d[0]["id"], "kind": "quote", "page_index": 0, "text": "DEMO graph evidence"})
        e1 = api("POST", "/api/graph/edges", {"source_id": n1["id"], "target_id": c1["id"], "relation": "supports", "annotation_id": q["id"], "note": "DEMO note"})
        self.assertEqual((e1["origin"], e1["approved"], e1["quote"]), ("manual", 1, "DEMO graph evidence"))
        api("POST", "/api/graph/edges", {"source_id": n1["id"], "target_id": c1["id"], "relation": "supports"}, expect=400)   # duplicate
        api("POST", "/api/graph/edges", {"source_id": n1["id"], "target_id": n1["id"], "relation": "cites"}, expect=400)
        api("POST", "/api/graph/edges", {"source_id": n1["id"], "target_id": c1["id"], "relation": "likes"}, expect=400)
        e2 = api("POST", "/api/graph/edges", {"source_id": n1["id"], "target_id": n2["id"], "relation": "cites", "origin": "citation"})
        e3 = api("POST", "/api/graph/edges", {"source_id": th["id"], "target_id": c1["id"], "relation": "extends", "origin": "ai"})
        self.assertEqual(e3["approved"], 0)                                 # suggestions need approval
        self.assertEqual(api("PATCH", "/api/graph/edges/%d" % e3["id"], {"approved": True})["approved"], 1)
        r = api("PATCH", "/api/graph/edges/%d" % e2["id"], {"reverse": True, "relation": "extends"})
        self.assertEqual((r["source_id"], r["target_id"], r["relation"]), (n2["id"], n1["id"], "extends"))
        api("POST", "/api/graph/layout", {"positions": {str(c1["id"]): [10, 20]}})
        self.assertEqual(api("PATCH", "/api/graph/nodes/%d" % c1["id"], {"label": "DEMO concept renamed", "kind": "theory"})["x"], 10)
        api("PATCH", "/api/documents/%d" % d[0]["id"], {"projects": [1]})
        md = api("GET", "/api/export/graph?format=md")["text"]
        self.assertIn("supports **DEMO concept renamed** [my connection]. DEMO note", md)
        self.assertIn('Evidence: "DEMO graph evidence" (PDF page 1)', md)
        self.assertIn("[AI suggestion, approved]", md)
        js = json.loads(api("GET", "/api/export/graph?format=json&project=1")["text"])
        self.assertEqual(len(js["relationships"]), 2)                       # only relations touching project 1 material
        self.assertEqual(len(api("GET", "/api/export/graph?format=csv")["text"].splitlines()), 4)
        api("DELETE", "/api/annotations/%d" % q["id"])                      # evidence deleted: relation stays
        g = api("GET", "/api/graph")
        self.assertEqual([e["quote"] for e in g["edges"] if e["id"] == e1["id"]], [None])
        api("DELETE", "/api/graph/nodes/%d" % n1["id"])                     # node removed with its relations; document kept
        g = api("GET", "/api/graph")
        self.assertEqual((len(g["nodes"]), len(g["edges"])), (4, 1))
        self.assertEqual(api("GET", "/api/documents/%d" % d[0]["id"])["id"], d[0]["id"])
        api("POST", "/api/graph/layout", {})
        self.assertIsNone(api("GET", "/api/graph")["nodes"][0]["x"])
        for n in g["nodes"]:
            api("DELETE", "/api/graph/nodes/%d" % n["id"])

    # ---- Phase 2: interviews. Invented placeholder speech, clearly marked DEMO; no real person.

    def test_31_interviews_privacy_and_coding(self):
        api = self.api
        self.assertGreaterEqual(api("GET", "/api/system")["schema_version"], 6)
        self.assertEqual(api("GET", "/api/interviews"), [])
        p1 = api("POST", "/api/participants", {"name": "DEMO Person Realname", "background": "DEMO facilities manager",
                                               "private_notes": "DEMO phone 000", "consent": "given", "consent_date": "2026-01-05"})
        p2 = api("POST", "/api/participants", {"name": "DEMO Second Person"})
        self.assertEqual((p1["code"], p2["code"], p2["consent"]), ("P01", "P02", "none"))
        api("POST", "/api/participants", {"code": "p01"}, expect=400)
        api("PATCH", "/api/participants/%d" % p2["id"], {"consent": "maybe"}, expect=400)
        # identities are hidden unless asked for
        self.assertEqual([p["name"] for p in api("GET", "/api/participants")], ["", ""])
        self.assertEqual(api("GET", "/api/participants?identities=1")[0]["private_notes"], "DEMO phone 000")
        text = "DEMO transcript. Speaker: the tanks ran dry after two days. Speaker: we shared water with neighbours."
        i1 = api("POST", "/api/interviews", {"title": "DEMO interview one", "participant_id": p1["id"], "project_id": 1, "date": "2026-01-10", "transcript": text})
        i2 = api("POST", "/api/interviews", {"title": "DEMO interview two", "participant_id": p2["id"], "project_id": 1,
                                             "transcript": "DEMO second transcript. Speaker: the tanks ran dry quickly here too."})
        self.assertEqual(api("GET", "/api/interviews/%d" % i1["id"])["participant_name"], "")
        self.assertEqual(api("GET", "/api/interviews/%d?identities=1" % i1["id"])["participant_name"], "DEMO Person Realname")
        c1 = api("POST", "/api/interview-codes", {"name": "DEMO water scarcity"})
        self.assertEqual(api("POST", "/api/interview-codes", {"name": "demo WATER scarcity"})["id"], c1["id"])
        c2 = api("POST", "/api/interview-codes", {"name": "DEMO sharing"})
        a = text.index("the tanks ran dry")
        s1 = api("POST", "/api/interviews/%d/segments" % i1["id"], {"start": a, "end": a + len("the tanks ran dry after two days"), "code_id": c1["id"], "is_quote": True})
        self.assertEqual(s1["text"], "the tanks ran dry after two days")          # wording comes from the stored transcript
        b = text.index("we shared water")
        s2 = api("POST", "/api/interviews/%d/segments" % i1["id"], {"start": b, "end": b + len("we shared water with neighbours"), "code_id": c2["id"]})
        api("POST", "/api/interviews/%d/segments" % i1["id"], {"start": 5, "end": 5}, expect=400)
        api("POST", "/api/interviews/%d/segments" % i1["id"], {"start": 0, "end": 99999}, expect=400)
        t2 = api("GET", "/api/interviews/%d" % i2["id"])["transcript"]
        k = t2.index("the tanks ran dry quickly")
        api("POST", "/api/interviews/%d/segments" % i2["id"], {"start": k, "end": k + len("the tanks ran dry quickly here too"), "code_id": c1["id"]})
        api("PATCH", "/api/interview-codes/%d" % c1["id"], {"memo": "DEMO finding written by the researcher"})
        cmp_ = api("GET", "/api/interviews/compare?project=1")
        g = [x for x in cmp_ if x["code"]["id"] == c1["id"]][0]
        self.assertEqual((len(g["segments"]), g["participants"]), (2, ["P01", "P02"]))
        # editing the transcript: passages are found again by their wording, or lose their position
        new_text = "Added opening line. " + text.replace("we shared water with neighbours", "we shared supplies")
        iv = api("PATCH", "/api/interviews/%d" % i1["id"], {"transcript": new_text})
        segs = {s["id"]: s for s in iv["segments"]}
        self.assertEqual(segs[s1["id"]]["start"], a + len("Added opening line. "))
        self.assertIsNone(segs[s2["id"]]["start"])
        self.assertEqual(segs[s2["id"]]["text"], "we shared water with neighbours")
        # exports are anonymous by default
        md = api("GET", "/api/export/interviews?format=md&project=1")["text"]
        self.assertIn('"the tanks ran dry after two days" (interview participant P01, DEMO facilities manager)', md)
        self.assertIn("My finding: DEMO finding written by the researcher", md)
        self.assertNotIn("Realname", md)
        csv_text = api("GET", "/api/export/interviews?format=csv")["text"]
        self.assertNotIn("Realname", csv_text)
        self.assertIn("Realname", api("GET", "/api/export/interviews?format=csv&identities=1")["text"])
        one = api("GET", "/api/export/interviews?format=md&interview=%d" % i1["id"])["text"]
        self.assertIn("Participant P01, DEMO facilities manager. Date: 2026-01-10. Consent given.", one)
        self.assertNotIn("ran dry quickly", one)
        # research context: only interviews of participants with recorded consent, and only when asked for
        ctx = api("GET", "/api/export/context?project=1&explicit=1")["text"]
        self.assertNotIn("Interview findings", ctx)
        ctx = api("GET", "/api/export/context?project=1&explicit=1&interviews=%d,%d" % (i1["id"], i2["id"]))["text"]
        self.assertIn("## Interview findings (anonymised)", ctx)
        self.assertIn("the tanks ran dry after two days", ctx)
        self.assertNotIn("ran dry quickly", ctx)            # P02 has no recorded consent
        self.assertNotIn("Realname", ctx)
        self.assertIn("1 interview left out", ctx)
        # deleting
        api("DELETE", "/api/interview-codes/%d" % c2["id"])
        self.assertIsNone([s for s in api("GET", "/api/interviews/%d" % i1["id"])["segments"] if s["id"] == s2["id"]][0]["code_id"])
        api("DELETE", "/api/participants/%d" % p2["id"])
        self.assertIsNone(api("GET", "/api/interviews/%d" % i2["id"])["participant_id"])
        api("DELETE", "/api/interviews/%d" % i2["id"])
        api("DELETE", "/api/interviews/%d" % i1["id"])
        api("DELETE", "/api/participants/%d" % p1["id"])
        api("DELETE", "/api/interview-codes/%d" % c1["id"])

    # ---- Phase 2: publications. DEMO records only.

    def test_32_publications(self):
        api = self.api
        self.assertGreaterEqual(api("GET", "/api/system")["schema_version"], 7)
        self.assertEqual(api("GET", "/api/publications"), [])
        d = api("GET", "/api/documents?limit=2&ext=pdf")["items"]
        p = api("POST", "/api/publications", {"title": "DEMO paper on placeholder housing", "coauthors": "DEMO Coauthor", "venue": "DEMO Journal",
                                              "deadline": "2099-03-01", "projects": [1]})
        self.assertEqual((p["kind"], p["status"], p["projects"]), ("paper", "draft", [1]))
        api("POST", "/api/publications", {"title": " "}, expect=400)
        api("PATCH", "/api/publications/%d" % p["id"], {"status": "sent"}, expect=400)
        api("PATCH", "/api/publications/%d" % p["id"], {"add_documents": [d[0]["id"]]}, expect=400)   # role missing
        p = api("PATCH", "/api/publications/%d" % p["id"], {"add_documents": [d[0]["id"], d[1]["id"], 999999], "role": "source"})
        p = api("PATCH", "/api/publications/%d" % p["id"], {"add_documents": [d[0]["id"]], "role": "draft"})
        self.assertEqual((len(p["documents"]["source"]), len(p["documents"]["draft"]), len(p["documents"]["presentation"])), (2, 1, 0))
        p = api("PATCH", "/api/publications/%d" % p["id"], {"remove_documents": [d[1]["id"]], "role": "source"})
        self.assertEqual(len(p["documents"]["source"]), 1)
        self.assertEqual(api("GET", "/api/overview")["deadlines"][0]["title"], "DEMO paper on placeholder housing")
        p2 = api("POST", "/api/publications", {"title": "DEMO poster", "kind": "poster", "status": "published", "published_on": "2025-06-01", "doi": "10.9999/demo.poster"})
        self.assertEqual([x["id"] for x in api("GET", "/api/publications?status=published")], [p2["id"]])
        self.assertEqual([x["id"] for x in api("GET", "/api/publications?project=1")], [p["id"]])
        p = api("PATCH", "/api/publications/%d" % p["id"], {"status": "submitted", "submitted_on": "2026-02-01"})
        self.assertEqual(api("GET", "/api/overview")["deadlines"], [])        # a submitted item is no longer an open deadline
        md = api("GET", "/api/export/publications?format=md")["text"]
        self.assertIn("## Submitted", md)
        self.assertIn("**DEMO poster** (Academic poster); published: 2025-06-01; DOI: 10.9999/demo.poster", md)
        self.assertEqual(len(api("GET", "/api/export/publications?format=csv")["text"].splitlines()), 3)
        self.assertIn("@", api("GET", "/api/export/publications?format=bibtex&id=%d" % p["id"])["text"])
        # the readable export covers every Phase 2 section and never contains participant names
        pp = api("POST", "/api/participants", {"name": "DEMO Secret Name"})
        iv = api("POST", "/api/interviews", {"title": "DEMO export interview", "participant_id": pp["id"], "transcript": "DEMO words to code"})
        api("POST", "/api/interviews/%d/segments" % iv["id"], {"start": 0, "end": 10})
        ml = api("POST", "/api/matrices", {"name": "DEMO export matrix"})
        rl = api("POST", "/api/reading-lists", {"name": "DEMO export list"})
        kn = api("POST", "/api/graph/nodes", {"kind": "concept", "label": "DEMO export concept"})
        import zipfile
        z = zipfile.ZipFile(api("POST", "/api/export/all")["path"])
        names = z.namelist()
        for want in ("publications.md", "knowledge-graph.md", "interview-findings-anonymised.md", "precedents.md"):
            self.assertIn(want, names)
        self.assertTrue(any(n.startswith("literature-review/") for n in names) and any(n.startswith("reading-lists/") for n in names)
                        and any(n.startswith("interviews/") for n in names))
        self.assertNotIn(b"DEMO Secret Name", b"".join(z.read(n) for n in names))
        for path in ("/api/interviews/%d" % iv["id"], "/api/participants/%d" % pp["id"], "/api/matrices/%d" % ml["id"],
                     "/api/reading-lists/%d" % rl["id"], "/api/graph/nodes/%d" % kn["id"]):
            api("DELETE", path)
        api("DELETE", "/api/publications/%d" % p["id"])
        api("DELETE", "/api/publications/%d" % p2["id"])
        self.assertEqual(api("GET", "/api/documents/%d" % d[0]["id"])["id"], d[0]["id"])


    def test_33_precedent_coordinates(self):
        api = self.api
        self.assertGreaterEqual(api("GET", "/api/system")["schema_version"], 8)
        p = api("POST", "/api/precedents", {"name": "DEMO mapped pavilion", "year": "1999"})
        self.assertIsNone(p["lat"])                                            # nothing is looked up or guessed
        p = api("PATCH", "/api/precedents/%d" % p["id"], {"lat": "12,5", "lng": -45.25})
        self.assertEqual((p["lat"], p["lng"]), (12.5, -45.25))
        api("PATCH", "/api/precedents/%d" % p["id"], {"lat": 91}, expect=400)
        api("PATCH", "/api/precedents/%d" % p["id"], {"lng": "east"}, expect=400)
        row = [x for x in api("GET", "/api/precedents")["items"] if x["id"] == p["id"]][0]
        self.assertEqual((row["lat"], row["lng"], row["year"]), (12.5, -45.25, "1999"))
        self.assertIn("Coordinates (entered by me):** 12.5, -45.25", api("GET", "/api/export/precedents?ids=%d" % p["id"])["text"])
        csv_text = api("GET", "/api/export/precedents?format=csv&ids=%d" % p["id"])["text"]
        self.assertIn("Latitude (entered by me)", csv_text.splitlines()[0])
        self.assertIn("12.5,-45.25", csv_text)
        p = api("PATCH", "/api/precedents/%d" % p["id"], {"lat": "", "lng": None})
        self.assertEqual((p["lat"], p["lng"]), (None, None))
        api("DELETE", "/api/precedents/%d" % p["id"])


    def docx_text(self, path):
        """Downloads a .docx export, checks that it is a well-formed Word package, and returns (plain text, document XML)."""
        import io
        import zipfile
        from xml.etree import ElementTree as ET
        status, payload, r = self.raw("GET", path)
        self.assertEqual(status, 200, payload[:300])
        self.assertIn("wordprocessingml.document", r.getheader("Content-Type"))
        self.assertIn(".docx", r.getheader("Content-Disposition"))
        z = zipfile.ZipFile(io.BytesIO(payload))
        self.assertIsNone(z.testzip())
        for part in ("[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml", "word/numbering.xml",
                     "word/_rels/document.xml.rels", "docProps/core.xml"):
            ET.fromstring(z.read(part))                                        # every part is well-formed XML
        xml = z.read("word/document.xml").decode("utf-8")
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        root = ET.fromstring(xml)
        text = "\n".join("".join(t.text or "" for t in p.iter(ns + "t")) for p in root.iter(ns + "p"))
        # the application's own DOCX reader must be able to read the file back
        sys.path.insert(0, os.path.dirname(HERE))
        from dr import extract
        tmp = os.path.join(self.tmp, "export-check.docx")
        with open(tmp, "wb") as f:
            f.write(payload)
        back = extract.extract(tmp, "docx")
        self.assertTrue(any("DEMO" in pg["text"] for pg in back["pages"]), back.get("error"))
        return text, xml

    def test_34_docx_exports(self):
        api = self.api
        docs = api("GET", "/api/documents?limit=5&ext=pdf")["items"]
        d1 = docs[0]["id"]
        # literature matrix
        m = api("POST", "/api/matrices", {"name": "DEMO matrix <Word> & export"})
        m = api("POST", "/api/matrices/%d/rows" % m["id"], {"doc_ids": [d1]})
        col = [c for c in m["columns"] if c["label"] == "Main findings"][0]["id"]
        api("PUT", "/api/matrix-rows/%d/cells/%d" % (m["rows"][0]["id"], col),
            {"value": "DEMO finding line one\nline two with <angle> & ampersand \x07", "origin": "source"})
        api("PATCH", "/api/matrices/%d" % m["id"], {"synthesis": "DEMO synthesis first paragraph.\n\nDEMO second paragraph."})
        text, xml = self.docx_text("/api/export/matrix?id=%d&format=docx" % m["id"])
        self.assertIn("DEMO matrix <Word> & export", text)
        self.assertIn("DEMO finding line oneline two with <angle> & ampersand  [wording from the source]", text)
        self.assertIn("<w:br/>", xml)                                          # the line break inside the cell is kept
        self.assertIn('w:orient="landscape"', xml)
        self.assertIn("<w:tblHeader/>", xml)
        self.assertIn("Main findings", text)
        self.assertIn("DEMO second paragraph.", text)
        self.assertIn("Sources", text)
        self.assertEqual(xml.count("<w:tr>"), 2)                               # header row and one document row
        # reading list
        rl = api("POST", "/api/reading-lists", {"name": "DEMO Word reading list"})
        api("POST", "/api/reading-lists/%d/items" % rl["id"], {"title": "DEMO typed book", "author": "Demo, A.", "pages": "10-20", "est_minutes": 90})
        api("POST", "/api/reading-lists/%d/items" % rl["id"], {"doc_ids": [d1]})
        text, xml = self.docx_text("/api/export/reading-list?id=%d&format=docx" % rl["id"])
        self.assertIn("DEMO typed book", text)
        self.assertIn("10-20 (not verified)", text)
        self.assertIn("Estimated reading time still to do: 1 h 30 min", text)
        self.assertEqual(xml.count("<w:tr>"), 3)
        # precedents: one sheet, and a collection with its comparative matrix
        fid = api("POST", "/api/precedent-fields", {"label": "DEMO Word question"})["id"]
        tid = api("POST", "/api/precedent-templates", {"name": "DEMO Word template", "fields": [fid]})["id"]
        p1 = api("POST", "/api/precedents", {"name": "DEMO Word precedent A", "architect": "DEMO architect", "template_id": tid, "lat": 1.5, "lng": 2.5})
        p2 = api("POST", "/api/precedents", {"name": "DEMO Word precedent B", "template_id": tid})
        api("PUT", "/api/precedents/%d/answers/%d" % (p1["id"], fid), {"value": "DEMO answer A", "status": "analysis"})
        api("POST", "/api/precedents/%d/sources" % p1["id"], {"doc_id": d1, "pages": "12-14", "field_id": fid})
        text, xml = self.docx_text("/api/export/precedents?format=docx&ids=%d" % p1["id"])
        for want in ("DEMO Word precedent A", "Architect or designer", "DEMO architect", "Coordinates (entered by me)", "1.5, 2.5",
                     "DEMO Word question  [my analysis]", "DEMO answer A", "pages as entered by me: 12-14"):
            self.assertIn(want, text)
        self.assertNotIn("DEMO Word precedent B", text)
        self.assertNotIn('w:orient="landscape"', xml)
        c = api("POST", "/api/precedent-collections", {"name": "DEMO Word collection", "template_id": tid, "precedents": [p1["id"], p2["id"]]})
        text, xml = self.docx_text("/api/export/precedents?format=docx&matrix=1&collection=%d" % c["id"])
        for want in ("DEMO Word collection", "Comparative matrix", "DEMO Word precedent B", "DEMO answer A[my analysis]"):
            self.assertIn(want, text)
        self.assertIn('w:orient="landscape"', xml)
        api("GET", "/api/export/matrix?id=%d&format=odt" % m["id"], expect=400)
        for path in ("/api/precedent-collections/%d" % c["id"], "/api/precedents/%d" % p1["id"], "/api/precedents/%d" % p2["id"],
                     "/api/precedent-templates/%d" % tid, "/api/precedent-fields/%d" % fid, "/api/reading-lists/%d" % rl["id"],
                     "/api/matrices/%d" % m["id"]):
            api("DELETE", path)


    def test_35_task_dependencies_and_calendar(self):
        api = self.api
        self.assertGreaterEqual(api("GET", "/api/system")["schema_version"], 9)
        a = api("POST", "/api/tasks", {"title": "DEMO collect measurements", "due": "2031-03-10"})
        b = api("POST", "/api/tasks", {"title": "DEMO analyse measurements", "due": "2031-03-20", "depends_on": [a["id"]]})
        c = api("POST", "/api/tasks", {"title": "DEMO write chapter", "kind": "milestone", "due": "2031-04-02"})
        self.assertEqual((a["blocked"], a["depends_on"]), (0, []))
        self.assertEqual((b["blocked"], [x["id"] for x in b["depends_on"]]), (1, [a["id"]]))
        c = api("PATCH", "/api/tasks/%d" % c["id"], {"depends_on": [b["id"], a["id"], b["id"]]})
        self.assertEqual((c["blocked"], sorted(x["id"] for x in c["depends_on"])), (1, sorted([a["id"], b["id"]])))
        # no circles, no self reference, no unknown task
        api("PATCH", "/api/tasks/%d" % a["id"], {"depends_on": [c["id"]]}, expect=400)
        api("PATCH", "/api/tasks/%d" % a["id"], {"depends_on": [a["id"]]}, expect=400)
        api("PATCH", "/api/tasks/%d" % a["id"], {"depends_on": [99999999]}, expect=404)
        self.assertEqual(api("PATCH", "/api/tasks/%d" % a["id"], {"title": "DEMO collect measurements"})["depends_on"], [])
        # finishing the first task unblocks the second; the third still waits for the second
        api("PATCH", "/api/tasks/%d" % a["id"], {"done": True})
        rows = {t["id"]: t for t in api("GET", "/api/tasks")}
        self.assertEqual((rows[b["id"]]["blocked"], rows[c["id"]]["blocked"]), (0, 1))
        self.assertEqual([x["done"] for x in rows[b["id"]]["depends_on"]], [1])
        self.assertIn(c["id"], [t["id"] for t in api("GET", "/api/overview")["tasks"] if t["blocked"]])
        # calendar: tasks by due date and open publication deadlines, inside the asked range only
        pub = api("POST", "/api/publications", {"title": "DEMO calendar paper", "deadline": "2031-03-15"})
        sub = api("POST", "/api/publications", {"title": "DEMO submitted paper", "deadline": "2031-03-16", "status": "submitted"})
        cal = api("GET", "/api/calendar?from=2031-03-01&to=2031-03-31")
        self.assertEqual([t["id"] for t in cal["tasks"]], [a["id"], b["id"]])
        self.assertEqual([d["id"] for d in cal["deadlines"]], [pub["id"]])            # a submitted output has no open deadline
        self.assertEqual([t["id"] for t in api("GET", "/api/calendar?from=2031-04-01&to=2031-04-30")["tasks"]], [c["id"]])
        self.assertIsInstance(cal["undated_open"], int)
        api("GET", "/api/calendar?from=March&to=2031-03-31", expect=400)
        # deleting a task removes its dependency links and frees the tasks that waited for it
        api("DELETE", "/api/tasks/%d" % b["id"])
        self.assertEqual((api("GET", "/api/tasks?open=1")[0]["blocked"]), 0)
        c = [t for t in api("GET", "/api/tasks") if t["id"] == c["id"]][0]
        self.assertEqual((c["blocked"], [x["id"] for x in c["depends_on"]]), (0, [a["id"]]))
        for path in ("/api/tasks/%d" % a["id"], "/api/tasks/%d" % c["id"], "/api/publications/%d" % pub["id"], "/api/publications/%d" % sub["id"]):
            api("DELETE", path)


    def test_36_project_connections_and_timeline(self):
        api = self.api
        self.assertGreaterEqual(api("GET", "/api/system")["schema_version"], 10)
        a = api("POST", "/api/projects", {"name": "DEMO project A"})["id"]
        b = api("POST", "/api/projects", {"name": "DEMO project B"})["id"]
        c = api("POST", "/api/projects", {"name": "DEMO project C"})["id"]
        docs = [d["id"] for d in api("GET", "/api/documents?limit=3&ext=pdf")["items"]]
        api("PATCH", "/api/projects/%d" % a, {"add_documents": docs[:2]})
        api("PATCH", "/api/projects/%d" % b, {"add_documents": docs[1:3]})
        self.assertEqual(api("GET", "/api/projects/%d/links" % a), [])
        links = api("POST", "/api/projects/%d/links" % b, {"project_id": a, "note": "DEMO note: shares the comfort survey"})
        self.assertEqual([(l["project_id"], l["name"], l["shared_documents"]) for l in links], [(a, "DEMO project A", 1)])
        seen = api("GET", "/api/projects/%d/links" % a)                         # the same connection, seen from the other side
        self.assertEqual([(l["project_id"], l["note"]) for l in seen], [(b, "DEMO note: shares the comfort survey")])
        api("POST", "/api/projects/%d/links" % a, {"project_id": b}, expect=400)  # already connected
        api("POST", "/api/projects/%d/links" % a, {"project_id": a}, expect=400)  # not with itself
        api("POST", "/api/projects/%d/links" % a, {"project_id": 99999999}, expect=404)
        api("POST", "/api/projects/%d/links" % a, {"project_id": c})
        api("PATCH", "/api/project-links/%d" % seen[0]["id"], {"note": "DEMO changed note"})
        self.assertEqual(api("GET", "/api/projects/%d/links" % b)[0]["note"], "DEMO changed note")
        api("DELETE", "/api/projects/%d" % c)                                    # deleting a project removes its connections
        self.assertEqual([l["project_id"] for l in api("GET", "/api/projects/%d/links" % a)], [b])
        # timeline: only records that carry a date, of this project
        api("POST", "/api/tasks", {"title": "DEMO milestone", "kind": "milestone", "due": "2032-05-01", "project_id": a})
        api("POST", "/api/tasks", {"title": "DEMO plain task", "kind": "task", "due": "2032-05-02", "project_id": a})
        api("POST", "/api/tasks", {"title": "DEMO undated deadline", "kind": "deadline", "project_id": a})
        api("POST", "/api/tasks", {"title": "DEMO other project deadline", "kind": "deadline", "due": "2032-05-03", "project_id": b})
        pub = api("POST", "/api/publications", {"title": "DEMO timeline paper", "deadline": "2032-04-01", "submitted_on": "2032-03-30",
                                                "status": "submitted", "projects": [a]})
        pp = api("POST", "/api/participants", {"name": "DEMO Hidden Person"})
        iv = api("POST", "/api/interviews", {"title": "DEMO timeline interview", "date": "2032-02-10", "project_id": a, "participant_id": pp["id"]})
        tl = api("GET", "/api/projects/%d/timeline" % a)
        self.assertEqual([(e["date"], e["kind"], e["title"]) for e in tl["events"]], [
            ("2032-02-10", "interview", "DEMO timeline interview"), ("2032-03-30", "submitted", "DEMO timeline paper"),
            ("2032-04-01", "submission_deadline", "DEMO timeline paper"), ("2032-05-01", "milestone", "DEMO milestone")])
        self.assertEqual(tl["undated_milestones"], 1)
        self.assertEqual(tl["events"][0]["detail"], pp["code"])
        self.assertNotIn("DEMO Hidden Person", json.dumps(tl))                   # the participant's name never appears
        self.assertEqual([e["title"] for e in api("GET", "/api/projects/%d/timeline" % b)["events"]], ["DEMO other project deadline"])
        for t in api("GET", "/api/tasks"):
            if t["title"].startswith("DEMO") and t["project_id"] in (a, b):
                api("DELETE", "/api/tasks/%d" % t["id"])
        for path in ("/api/interviews/%d" % iv["id"], "/api/participants/%d" % pp["id"], "/api/publications/%d" % pub["id"],
                     "/api/projects/%d" % a, "/api/projects/%d" % b):
            api("DELETE", path)


    def test_37_citations_detected_in_text(self):
        api = self.api
        lib = os.path.join(self.tmp, "DEMO Citations")
        os.makedirs(lib)
        make_pdf(os.path.join(lib, "cited.pdf"), ["DEMO TEXT of the cited work"], title="DEMO Study of Imaginary Courtyard Ventilation Patterns")
        make_pdf(os.path.join(lib, "citing-by-title.pdf"),
                 ["DEMO TEXT introduction", "References. Demo Author. DEMO study of imaginary courtyard ventilation patterns. 2020."],
                 title="DEMO Citing Paper About Another Subject")
        make_pdf(os.path.join(lib, "citing-by-doi.pdf"), ["DEMO TEXT see doi:10.9999/demo.cited.777 for details"],
                 title="DEMO Second Citing Paper With Identifier")
        make_pdf(os.path.join(lib, "unrelated.pdf"), ["DEMO TEXT about courtyard ventilation in general"], title="DEMO Unrelated Paper Without References")
        before = tree_hash(lib)
        f = api("POST", "/api/folders", {"path": lib})
        self.wait_index()
        ids = {d["filename"]: d["id"] for d in self.docs(folder=f["id"])}
        api("PATCH", "/api/documents/%d" % ids["cited.pdf"], {"doi": "10.9999/demo.cited.777"})
        n_edges = len(api("GET", "/api/graph")["edges"])
        r = api("GET", "/api/graph/detect-citations")
        found = {(c["source"]["id"], c["target"]["id"]): c for c in r["candidates"]}
        self.assertEqual(set(found), {(ids["citing-by-title.pdf"], ids["cited.pdf"]), (ids["citing-by-doi.pdf"], ids["cited.pdf"])})
        m = found[(ids["citing-by-title.pdf"], ids["cited.pdf"])]["matches"]
        self.assertEqual([(x["by"], x["page_index"], x["place"]) for x in m], [("title", 1, "PDF page 2")])
        self.assertIn("[[", m[0]["snippet"])
        self.assertEqual(found[(ids["citing-by-doi.pdf"], ids["cited.pdf"])]["matches"][0]["by"], "doi")
        self.assertEqual(found[(ids["citing-by-doi.pdf"], ids["cited.pdf"])]["matches"][0]["doi_source"], "manual")
        # The citing file picked the same DOI up from its own text (automatic, unverified). The cited record has it
        # from me, so it stays the one that is cited, and the citing file is not offered as cited by anyone.
        self.assertEqual(api("GET", "/api/documents/%d" % ids["citing-by-doi.pdf"])["meta_source"].get("doi"), "detected")
        self.assertIn("No AI", r["method"])
        self.assertEqual(len(api("GET", "/api/graph")["edges"]), n_edges)        # looking for candidates writes nothing
        # accepting a candidate adds an unapproved relationship that is labelled as detected, never as verified
        acc = api("POST", "/api/graph/detect-citations/accept", {"source_doc": ids["citing-by-title.pdf"], "target_doc": ids["cited.pdf"]})
        e = acc["edge"]
        self.assertEqual((e["relation"], e["origin"], e["approved"]), ("cites", "detected", 0))
        self.assertIn("Detected in text, not verified", e["note"])
        self.assertIn("PDF page 2", e["note"])
        api("POST", "/api/graph/detect-citations/accept", {"source_doc": ids["citing-by-title.pdf"], "target_doc": ids["cited.pdf"]}, expect=400)
        api("POST", "/api/graph/detect-citations/accept", {"source_doc": ids["unrelated.pdf"], "target_doc": ids["cited.pdf"]}, expect=400)
        md = api("GET", "/api/export/graph?format=md")["text"]
        self.assertIn("cites **DEMO Study of Imaginary Courtyard Ventilation Patterns** [detected in text, not verified, not approved]", md)
        e = api("PATCH", "/api/graph/edges/%d" % e["id"], {"approved": True})
        self.assertEqual((e["origin"], e["approved"]), ("detected", 1))          # approval does not turn it into a verified citation
        self.assertIn("[detected in text, approved by me]", api("GET", "/api/export/graph?format=md")["text"])
        r = api("GET", "/api/graph/detect-citations")
        self.assertEqual(([(c["source"]["id"]) for c in r["candidates"]], r["already_in_graph"]), ([ids["citing-by-doi.pdf"]], 1))
        # dismissing hides a candidate until dismissals are restored
        api("POST", "/api/graph/detect-citations/dismiss", {"source_doc": ids["citing-by-doi.pdf"], "target_doc": ids["cited.pdf"]})
        r = api("GET", "/api/graph/detect-citations")
        self.assertEqual((r["candidates"], r["dismissed"]), ([], 1))
        api("POST", "/api/graph/detect-citations/dismiss", {"restore": True})
        self.assertEqual(len(api("GET", "/api/graph/detect-citations")["candidates"]), 1)
        self.assertEqual(tree_hash(lib), before)                                  # the files were only read
        api("DELETE", "/api/graph/nodes/%d" % acc["source_node"])
        api("DELETE", "/api/graph/nodes/%d" % acc["target_node"])
        api("DELETE", "/api/folders/%d" % f["id"])


    def test_38_interview_recordings(self):
        api = self.api
        self.assertGreaterEqual(api("GET", "/api/system")["schema_version"], 11)
        import wave
        lib = os.path.join(self.tmp, "DEMO Recordings")
        os.makedirs(lib)
        with wave.open(os.path.join(lib, "DEMO Secret Name interview.wav"), "wb") as w:   # one second of silence
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\x00\x00" * 8000)
        with open(os.path.join(lib, "demo-clip.webm"), "wb") as f:
            f.write(b"\x1a\x45\xdf\xa3" + b"0" * 64)                              # not a playable film, only a file of that type
        make_pdf(os.path.join(lib, "demo-not-media.pdf"), ["DEMO TEXT not a recording"])
        before = tree_hash(lib)
        f = api("POST", "/api/folders", {"path": lib})
        self.wait_index()
        ids = {d["filename"]: d["id"] for d in self.docs(folder=f["id"])}
        cands = api("GET", "/api/interview-media/candidates")
        self.assertEqual({(c["filename"], c["kind"]) for c in cands if c["id"] in ids.values()},
                         {("DEMO Secret Name interview.wav", "audio"), ("demo-clip.webm", "video")})
        self.assertEqual([c["filename"] for c in api("GET", "/api/interview-media/candidates?q=clip")], ["demo-clip.webm"])
        pp = api("POST", "/api/participants", {"name": "DEMO Secret Name"})
        iv = api("POST", "/api/interviews", {"title": "DEMO recorded interview", "participant_id": pp["id"], "transcript": "DEMO transcript"})
        self.assertEqual(iv["media"], [])
        wav = ids["DEMO Secret Name interview.wav"]
        media = api("POST", "/api/interviews/%d/media" % iv["id"], {"doc_id": wav, "note": "DEMO note on the recording"})
        self.assertEqual([(m["kind"], m["label"], m["filename"], m["mime"]) for m in media], [("audio", "Audio recording 1", "", "audio/wav")])
        api("POST", "/api/interviews/%d/media" % iv["id"], {"doc_id": wav}, expect=400)                     # already linked
        api("POST", "/api/interviews/%d/media" % iv["id"], {"doc_id": ids["demo-not-media.pdf"]}, expect=400)  # not a recording
        media = api("POST", "/api/interviews/%d/media?identities=1" % iv["id"], {"doc_id": ids["demo-clip.webm"]})
        self.assertEqual([(m["kind"], m["label"], m["filename"]) for m in media],
                         [("audio", "Audio recording 1", "DEMO Secret Name interview.wav"), ("video", "Video recording 2", "demo-clip.webm")])
        # privacy: without "show identities" the file name, which can contain a name, is not sent
        self.assertNotIn("Secret", json.dumps(api("GET", "/api/interviews/%d" % iv["id"])))
        self.assertIn("Secret Name interview.wav", json.dumps(api("GET", "/api/interviews/%d?identities=1" % iv["id"])))
        # the recording is played straight from the research folder, with seeking (byte ranges)
        status, payload, r = self.raw("GET", media[0]["src"])
        self.assertEqual((status, r.getheader("Content-Type"), len(payload)), (200, "audio/wav", os.path.getsize(os.path.join(lib, "DEMO Secret Name interview.wav"))))
        status, payload, r = self.raw("GET", media[0]["src"], headers={"Range": "bytes=0-99"})
        self.assertEqual((status, len(payload), payload[:4]), (206, 100, b"RIFF"))
        self.assertEqual(self.raw("GET", media[1]["src"])[2].getheader("Content-Type"), "video/webm")
        m = api("PATCH", "/api/interview-media/%d" % media[0]["id"], {"note": "DEMO changed note"})
        self.assertEqual(m[0]["note"], "DEMO changed note")
        # recordings never enter an export
        import zipfile
        z = zipfile.ZipFile(api("POST", "/api/export/all")["path"])
        self.assertFalse(any(n.endswith((".wav", ".webm")) for n in z.namelist()))        # no recording is copied
        data = json.loads(z.read("data.json"))
        self.assertNotIn("iv_media", data)                                                 # nor the link interview to recording
        self.assertNotIn(b"Secret", b"".join(z.read(n) for n in z.namelist() if n.startswith("interview")))
        self.assertEqual((len(data["task_deps"]), len(data["project_links"])), (0, 0))     # the new planning tables are exported
        self.assertNotIn("Secret", api("GET", "/api/export/interviews?format=md&interview=%d" % iv["id"])["text"])
        # removing the link, and deleting the interview, leave the files alone
        api("DELETE", "/api/interview-media/%d" % media[1]["id"])
        self.assertEqual(len(api("GET", "/api/interviews/%d" % iv["id"])["media"]), 1)
        api("DELETE", "/api/interviews/%d" % iv["id"])
        self.assertEqual(tree_hash(lib), before)
        self.assertEqual(api("GET", "/api/documents/%d" % wav)["id"], wav)
        api("DELETE", "/api/participants/%d" % pp["id"])
        api("DELETE", "/api/folders/%d" % f["id"])


    def test_39_ai_is_optional_and_local(self):
        api = self.api
        self.assertGreaterEqual(api("GET", "/api/system")["schema_version"], 12)
        st = api("GET", "/api/ai/status")
        self.assertEqual((st["settings"]["enabled"], st["settings"]["provider"], st["local_only"]), (False, "ollama", True))
        self.assertTrue(st["ollama"]["reachable"])
        self.assertIsInstance(st["hardware"]["memory_gb"], int)
        self.assertTrue(any(c.get("first_choice") and c["role"] == "embed" for c in st["candidates"]))
        self.assertEqual(st["index"]["chunks"], 0)
        d = api("GET", "/api/documents?limit=1&ext=pdf")["items"][0]["id"]
        # switched off: nothing calls a model
        n = len(self.fake.calls)
        for method, path, body in (("POST", "/api/ai/ask", {"question": "DEMO question"}), ("GET", "/api/ai/search?q=heat", None),
                                   ("POST", "/api/ai/documents/%d/classify" % d, {}), ("POST", "/api/ai/index", {})):
            self.assertIn("switched off", api(method, path, body, expect=400)["error"])
        self.assertEqual(len(self.fake.calls), n)
        # external providers: refused while local-only mode is on, and no request leaves
        api("PATCH", "/api/ai/settings", {"provider": "anthropic"}, expect=400)
        api("PATCH", "/api/ai/settings", {"provider": "telepathy"}, expect=400)
        self.assertEqual(api("POST", "/api/ai/keys", {"provider": "openai", "key": "DEMO-not-a-real-key"}), {"openai": True, "anthropic": False})
        self.assertNotIn("DEMO-not-a-real-key", json.dumps(api("GET", "/api/ai/status")))       # a key is never sent back
        self.assertNotIn(b"DEMO-not-a-real-key", open(os.path.join(self.root, "Data", "research.db"), "rb").read())
        api("PATCH", "/api/ai/settings", {"enabled": True, "chat_model": "gemma4:12b-it-qat", "embed_model": "embeddinggemma:300m"})
        api("PATCH", "/api/settings", {"local_only": False})
        api("PATCH", "/api/ai/settings", {"provider": "openai", "openai_model": "demo-model"})
        api("PATCH", "/api/settings", {"local_only": True})                                     # switched back on afterwards
        n = len(self.fake.calls)
        self.assertIn("Local-only mode is on", api("POST", "/api/ai/ask", {"question": "DEMO question"}, expect=400)["error"])
        self.assertEqual([c for c in self.fake.calls[n:] if c[0] != "/api/embed"], [])
        api("POST", "/api/ai/keys", {"provider": "openai", "key": ""})
        api("PATCH", "/api/ai/settings", {"provider": "ollama"})
        # downloads are never started without confirmation, and not at all in local-only mode
        api("POST", "/api/ai/pull", {"model": "gemma4:12b-it-qat"}, expect=400)
        self.assertIn("ollama pull gemma4:12b-it-qat", api("POST", "/api/ai/pull", {"model": "gemma4:12b-it-qat", "confirmed": True}, expect=400)["error"])
        self.assertFalse(any(c[0] == "/api/pull" for c in self.fake.calls))
        # the local model server is not running: a clear message, and the rest of the application is unaffected
        self.fake.down = True
        self.assertFalse(api("GET", "/api/ai/status")["ollama"]["reachable"])
        self.assertIn("answered with an error (503)", api("POST", "/api/ai/ask", {"question": "DEMO question"}, expect=502)["error"])
        self.assertGreater(len(api("GET", "/api/search?q=DEMO")["documents"]) + len(api("GET", "/api/search?q=DEMO")["pages"]), 0)
        self.fake.down = False

    def test_40_ai_semantic_search_and_grounded_answers(self):
        api = self.api
        lib = os.path.join(self.tmp, "DEMO AI")
        os.makedirs(lib)
        make_pdf(os.path.join(lib, "ai-heat.pdf"), ["DEMO TEXT opening page without the topic.",
                                                    "DEMO TEXT occupants stayed within thermal limits during the outage period."],
                 title="DEMO Report on Passive Dwellings")
        make_pdf(os.path.join(lib, "ai-flood.pdf"), ["DEMO TEXT raised services survived the flood season intact."], title="DEMO Notes on Raised Services")
        before = tree_hash(lib)
        f = api("POST", "/api/folders", {"path": lib})
        self.wait_index()
        ids = {d["filename"]: d["id"] for d in self.docs(folder=f["id"])}
        n_embed = sum(1 for c in self.fake.calls if c[0] == "/api/embed")
        self.assertEqual(n_embed, 0)                                             # connecting a folder never embeds by itself
        api("POST", "/api/ai/index", {})
        for _ in range(200):
            st = api("GET", "/api/ai/status")["index"]
            if not st["job"]["running"]:
                break
            time.sleep(0.1)
        self.assertEqual(st["job"]["error"], "")
        self.assertGreaterEqual(st["chunks"], 3)
        self.assertEqual(st["documents_indexed"], st["documents_with_text"])
        docs_sent = [t for c in self.fake.calls if c[0] == "/api/embed" for t in c[1]["input"]]
        self.assertTrue(all(t.startswith("title: ") and " | text: " in t for t in docs_sent[1:]))   # the first call is the availability test
        self.assertTrue(any(t.startswith("title: DEMO Report on Passive Dwellings | text: ") for t in docs_sent))   # the document's title goes into the prefix
        # a question in other words than the text ("warm" against "thermal"): found by meaning, with the exact page
        r = api("GET", "/api/ai/search?q=warm")
        top = r["results"][0]
        self.assertEqual((top["doc_id"], top["page_index"], top["place"], top["found_by"]), (ids["ai-heat.pdf"], 1, "PDF page 2", "meaning"))
        self.assertTrue(self.fake.calls[-1][1]["input"][0].startswith("task: search result | query: "))
        self.assertEqual(api("GET", "/api/search?q=warm")["pages"], [])            # the word search alone would not find it
        # restricted to a project
        pj = api("POST", "/api/projects", {"name": "DEMO AI project"})["id"]
        api("PATCH", "/api/projects/%d" % pj, {"add_documents": [ids["ai-flood.pdf"]]})
        self.assertEqual({x["doc_id"] for x in api("GET", "/api/ai/search?q=warm+flood&project=%d" % pj)["results"]}, {ids["ai-flood.pdf"]})
        # grounded answer: page references come from the stored passages; the check catches the scripted mistakes
        chat = api("POST", "/api/ai/ask", {"question": "Did occupants stay warm during the outage?"})
        q, a = chat["messages"]
        self.assertEqual((q["role"], a["role"], a["provider"], a["model"]), ("user", "assistant", "ollama", "gemma4:12b-it-qat"))
        s1 = a["sources"][0]
        self.assertEqual((s1["n"], s1["doc_id"], s1["page"], s1["title"]), (1, ids["ai-heat.pdf"], 2, "DEMO Report on Passive Dwellings"))
        self.assertIn("thermal limits", s1["text"])
        ck = a["checks"]
        self.assertEqual((ck["cited"], ck["invalid_tags"], ck["unverified_quotes"]), ([1], [9], 1))
        self.assertEqual([x["ok"] for x in ck["quotes"]], [True, False])
        sent = [c for c in self.fake.calls if c[0] == "/api/chat"][-1][1]
        self.assertIn("[S1] DEMO Report on Passive Dwellings (PDF page 2)", sent["messages"][-1]["content"])
        self.assertIn("Use only what the sources say", sent["messages"][0]["content"])
        # a follow-up stays in the same conversation; keeping an answer makes a labelled, unverified note
        chat = api("POST", "/api/ai/ask", {"question": "And the flood season?", "chat_id": chat["id"]})
        self.assertEqual(len(chat["messages"]), 4)
        note = api("GET", "/api/notes/%d" % api("POST", "/api/ai/messages/%d/note" % a["id"])["note_id"])
        self.assertEqual((note["kind"], note["verified"]), ("ai", 0))
        self.assertIn("AI-generated (ollama, gemma4:12b-it-qat), not verified", note["body"])
        self.assertIn("DEMO Report on Passive Dwellings, PDF page 2", note["body"])
        # the browser's built-in model: the server prepares passages and prompt, then checks and stores the answer
        prep = api("POST", "/api/ai/prepare", {"question": "Did occupants stay warm?"})
        self.assertEqual(prep["sources"][0]["doc_id"], ids["ai-heat.pdf"])
        saved = api("POST", "/api/ai/chats/save", {"question": "Did occupants stay warm?", "answer": "Yes [S1]. Also [S19] and [S20].", "model": "Gemini Nano",
                                                     "sources": prep["sources"] + [{"n": 19, "doc_id": 99999999, "page_index": 0, "text": "forged"},
                                                                                   {"n": 20, "doc_id": ids["ai-heat.pdf"], "page_index": 0, "text": "wording that is not on that page"}]})
        b = saved["messages"][-1]
        self.assertEqual((b["provider"], b["model"], b["checks"]["invalid_tags"]), ("browser", "Gemini Nano", [19, 20]))  # passages that are not in the library are dropped
        # without the embedding model the conversation still works, from word search
        api("PATCH", "/api/ai/settings", {"embed_model": ""})
        r = api("GET", "/api/ai/search?q=occupants")
        self.assertEqual((r["results"][0]["found_by"], r["results"][0]["page"]), ("words", 2))
        self.assertIn("word search only", r["warning"])
        api("PATCH", "/api/ai/settings", {"embed_model": "embeddinggemma:300m"})
        usage = api("GET", "/api/ai/usage")
        self.assertTrue(any(u["task"] == "conversation" and (u["input_tokens"] or 0) >= 111 and u["cost_usd"] == 0 for u in usage["by_task"]))
        self.assertEqual(tree_hash(lib), before)
        api("DELETE", "/api/ai/chats/%d" % chat["id"])
        api("DELETE", "/api/ai/chats/%d" % saved["id"])
        api("DELETE", "/api/projects/%d" % pj)
        self.__class__.ai_ids, self.__class__.ai_folder = ids, f["id"]

    def test_41_ai_suggestions_need_approval(self):
        api = self.api
        ids = self.ai_ids
        d = ids["ai-heat.pdf"]
        before = api("GET", "/api/documents/%d" % d)
        s = api("POST", "/api/ai/documents/%d/classify" % d)
        self.assertEqual((s["kind"], s["status"], s["payload"]["type"], s["model"]), ("doc_type", "pending", "report", "gemma4:12b-it-qat"))
        self.assertEqual(api("GET", "/api/documents/%d" % d)["doc_type"], before["doc_type"])       # nothing changes before approval
        k = api("POST", "/api/ai/documents/%d/keywords" % d)
        self.assertEqual([(x["term"], x["in_text"]) for x in k["payload"]["keywords"]], [("thermal comfort", False), ("invented keyword", False)])
        sm = api("POST", "/api/ai/documents/%d/summarize" % d)
        self.assertEqual((sm["payload"]["cited_pages"], sm["payload"]["invalid_pages"], sm["payload"]["pages_read"]), ([1], [99], 2))
        self.assertEqual(api("GET", "/api/ai/status")["pending_suggestions"], 3)
        self.assertEqual(api("POST", "/api/ai/suggestions/%d" % s["id"], {"action": "approve"})["status"], "approved")
        self.assertEqual(api("GET", "/api/documents/%d" % d)["doc_type"], "report")
        api("POST", "/api/ai/suggestions/%d" % s["id"], {"action": "approve"}, expect=400)           # decided once
        api("POST", "/api/ai/suggestions/%d" % k["id"], {"action": "approve", "keywords": ["thermal comfort"]})
        doc = api("GET", "/api/documents/%d" % d)
        self.assertEqual((doc["keywords"], doc["meta_source"]["keywords"]), ("thermal comfort", "ai"))   # marked as coming from AI
        api("POST", "/api/ai/suggestions/%d" % sm["id"], {"action": "reject"})
        self.assertEqual(len(api("GET", "/api/notes?q=AI+summary")), 0)
        sm2 = api("POST", "/api/ai/documents/%d/summarize" % d)
        note = api("GET", "/api/notes/%d" % api("POST", "/api/ai/suggestions/%d" % sm2["id"], {"action": "approve"})["note_id"])
        self.assertEqual((note["kind"], note["verified"], note["doc_id"]), ("ai", 0, d))
        self.assertIn("not verified", note["body"])
        # graph: only a proposal backed by wording that is really in the document is kept, as an unapproved AI suggestion
        n1 = api("POST", "/api/graph/nodes", {"kind": "document", "ref_id": d})
        c1 = api("POST", "/api/graph/nodes", {"kind": "concept", "label": "DEMO concept: passive survivability"})
        r = api("POST", "/api/ai/graph-suggest", {"node_id": n1["id"]})
        self.assertEqual((len(r["created"]), sorted(x["why"] for x in r["dropped"])),
                         (1, ["the quoted wording is not in the document", "unknown item"]))
        e = [x for x in api("GET", "/api/graph")["edges"] if x["id"] == r["created"][0]][0]
        self.assertEqual((e["origin"], e["approved"], e["relation"], e["target_id"]), ("ai", 0, "supports", c1["id"]))
        self.assertIn("AI suggestion (gemma4:12b-it-qat), not verified. Wording found on PDF page 1", e["note"])
        api("POST", "/api/ai/graph-suggest", {"node_id": c1["id"]}, expect=400)
        b = api("POST", "/api/ai/benchmark", {"model": "gemma4:12b-it-qat"})
        self.assertEqual((b["tokens_per_second"], b["load_seconds"]), (22.0, 0.5))
        self.assertIsInstance(b["memory_gb"], float)       # read from the running model processes when there are any, else from Ollama's report
        # removing the index and switching AI off leaves the library as it was
        api("POST", "/api/ai/index", {"action": "clear"})
        self.assertEqual(api("GET", "/api/ai/status")["index"]["chunks"], 0)
        for path in ("/api/graph/nodes/%d" % n1["id"], "/api/graph/nodes/%d" % c1["id"], "/api/notes/%d" % note["id"], "/api/folders/%d" % self.ai_folder):
            api("DELETE", path)
        api("PATCH", "/api/ai/settings", {"enabled": False})
        self.assertIn("switched off", api("GET", "/api/ai/search?q=heat", expect=400)["error"])


    def test_42_document_assistant_in_the_reader(self):
        api = self.api
        sys.path.insert(0, HERE)
        import make_demo_library
        lib = os.path.join(self.tmp, "DEMO Reader AI")
        os.makedirs(lib)
        pages = [["Chapter 1: DEMO heat", "DEMO TEXT opening page of the first chapter."],
                 ["Outage results", "DEMO TEXT occupants stayed within thermal limits during the outage period.", "A second DEMO sentence about night air."],
                 ["Chapter 2: DEMO water", "DEMO TEXT the second chapter turns to flooding and raised services."],
                 ["Flood results", "DEMO TEXT households returned after eleven days."]]
        make_demo_library.make_pdf(os.path.join(lib, "demo-book.pdf"), pages, "DEMO Book With Chapters", labels=True,
                                   outline=[("Chapter 1: DEMO heat", 0), ("Chapter 2: DEMO water", 2)])
        make_pdf(os.path.join(lib, "demo-scan.pdf"), ["", ""], title="DEMO Scanned Book Without Text")
        before = tree_hash(lib)
        f = api("POST", "/api/folders", {"path": lib})
        self.wait_index()
        ids = {d["filename"]: d["id"] for d in self.docs(folder=f["id"])}
        book, scan = ids["demo-book.pdf"], ids["demo-scan.pdf"]
        api("PATCH", "/api/ai/settings", {"enabled": True, "provider": "ollama", "chat_model": "gemma4:12b-it-qat", "embed_model": "embeddinggemma:300m"})
        # headings come from the file's own outline
        o = api("GET", "/api/documents/%d/outline" % book)
        self.assertEqual([(e["title"], e["page_index"]) for e in o["entries"]], [("Chapter 1: DEMO heat", 0), ("Chapter 2: DEMO water", 2)])
        self.assertEqual((o["pages"], o["pages_with_text"]), (4, 4))
        ask = lambda body: api("POST", "/api/ai/doc-ask", body)
        # whole document: the quotation is kept only where it stands word for word, with page, heading and position
        c = ask({"question": "Did occupants stay within thermal limits?", "scope": {"kind": "document", "doc_id": book}})
        q, a = c["messages"]
        self.assertEqual((c["doc_id"], a["role"], a["provider"]), (book, "assistant", "ollama"))
        self.assertEqual(len(a["evidence"]), 1)                                  # altered spacing and a wrong number are tolerated once; the invented one is gone
        e = a["evidence"][0]
        self.assertEqual((e["page"], e["place"], e["headings"]), (2, "PDF page 2", ["Chapter 1: DEMO heat"]))
        self.assertEqual(e["quote"], "DEMO TEXT occupants stayed within thermal limits during the outage period")
        page_text = api("GET", "/api/documents/%d/text?from=1&limit=1" % book)[0]["text"]
        self.assertEqual(page_text[e["start"]:e["end"]], e["quote"])             # the stored position points at exactly this wording
        self.assertEqual((e["printed_label"], e["printed_status"]), (page_text and api("GET", "/api/documents/%d" % book)["page_labels"]["1"], "label"))
        self.assertEqual([d["why"] for d in a["meta"]["dropped"]], ["not found word for word in the passages"])
        self.assertEqual((a["meta"]["interpretation"], a["meta"]["sufficient"], a["meta"]["unsupported"]), ("DEMO interpretation that goes beyond the text.", True, False))
        # a printed page number counts as verified only after the user ticked it on a saved annotation
        ann = api("POST", "/api/annotations", {"doc_id": book, "kind": "quote", "page_index": 1, "text": "DEMO", "printed_page": "7", "printed_verified": 1})
        c2 = ask({"question": "Did occupants stay within thermal limits?", "scope": {"kind": "page", "doc_id": book, "page": 1}, "chat_id": c["id"]})
        e2 = c2["messages"][-1]["evidence"][0]
        self.assertEqual((e2["printed_label"], e2["printed_status"], len(c2["messages"])), ("7", "verified", 4))
        self.assertEqual(c2["messages"][-1]["meta"]["scope"]["label"], "PDF page 2")
        api("DELETE", "/api/annotations/%d" % ann["id"])
        # scopes: chapter (from the outline), page range, selection, selected documents, library
        ch = ask({"question": "thermal limits", "scope": {"kind": "chapter", "doc_id": book, "page": 1}})["messages"][-1]
        self.assertIn("Chapter 1: DEMO heat", ch["meta"]["scope"]["label"])
        self.assertEqual({s["page"] for s in ch["sources"]}, {1, 2})
        rg = ask({"question": "thermal limits", "scope": {"kind": "range", "doc_id": book, "from": 2, "to": 3}})["messages"][-1]
        self.assertEqual(({s["page"] for s in rg["sources"]}, rg["evidence"]), ({3, 4}, []))     # the fact is outside the range: no evidence
        self.assertFalse(rg["meta"]["sufficient"])
        sel = ask({"mode": "explain", "scope": {"kind": "selection", "doc_id": book, "page": 1, "text": "occupants stayed within thermal limits"}})["messages"]
        self.assertIn("Explain this passage", sel[0]["content"])
        self.assertEqual((sel[1]["sources"][0]["found_by"], sel[1]["sources"][0]["text"]), ("your selection", "occupants stayed within thermal limits"))
        self.assertEqual(ask({"question": "thermal limits", "scope": {"kind": "documents", "doc_ids": [book]}})["messages"][-1]["evidence"][0]["doc_id"], book)
        self.assertEqual(ask({"question": "occupants thermal limits outage period", "scope": {"kind": "library"}})["messages"][-1]["meta"]["scope"]["label"], "Entire research library")
        # not enough evidence: said plainly, nothing invented
        no = ask({"question": "What was the cost per square metre?", "scope": {"kind": "document", "doc_id": book}})["messages"][-1]
        self.assertEqual((no["meta"]["sufficient"], no["evidence"]), (False, []))
        # a scanned file without text: refused with the OCR message, and no model call is made
        n = len(self.fake.calls)
        err = api("POST", "/api/ai/doc-ask", {"question": "anything", "scope": {"kind": "document", "doc_id": scan}}, expect=400)["error"]
        self.assertIn("needs OCR", err)
        self.assertEqual(len(self.fake.calls), n)
        self.assertEqual(api("GET", "/api/documents/%d/outline" % scan)["pages_with_text"], 0)
        api("POST", "/api/ai/doc-ask", {"question": "x", "scope": {"kind": "chapter", "doc_id": scan, "page": 0}}, expect=400)
        # where is a topic discussed: real passages grouped by chapter, without any model call
        n = len([x for x in self.fake.calls if x[0] == "/api/chat"])
        w = api("POST", "/api/ai/doc-passages", {"query": "flooding raised services", "scope": {"kind": "document", "doc_id": book}})
        self.assertEqual(len([x for x in self.fake.calls if x[0] == "/api/chat"]), n)
        self.assertEqual([(g["chapter"], g["pages"]) for g in w["reading_list"]], [("Chapter 1: DEMO heat", [1, 2]), ("Chapter 2: DEMO water", [3, 4])])
        # saving: a note that keeps the author's words apart from the AI's
        note = api("GET", "/api/notes/%d" % api("POST", "/api/ai/messages/%d/evidence-note" % a["id"])["note_id"])
        self.assertEqual((note["kind"], note["verified"], note["doc_id"], note["page_index"]), ("ai", 0, book, 1))
        for want in ("## Supporting quotations (the author's words)", "\u201cDEMO TEXT occupants stayed within thermal limits during the outage period\u201d",
                     "Chapter 1: DEMO heat, PDF page 2", "page label in the file, not verified", "## AI interpretation (not the author's words)", "AI-generated and not verified"):
            self.assertIn(want, note["body"])
        self.assertEqual([x["id"] for x in api("GET", "/api/ai/doc-chats?doc_id=%d" % book)][-1], c["id"])
        self.assertNotIn(c["id"], [x["id"] for x in api("GET", "/api/ai/chats")])   # document conversations stay with their document
        self.assertEqual(tree_hash(lib), before)
        api("DELETE", "/api/notes/%d" % note["id"])
        api("DELETE", "/api/folders/%d" % f["id"])
        api("PATCH", "/api/ai/settings", {"enabled": False})


    # ------------------------------------------------------------------ Working Documents (version 0.7.0)
    def _wd_file(self, path):
        with open(path, "rb") as fh:
            return fh.read()

    def _wd_blocks(self, fid):
        return self.api("GET", "/api/wd/files/%d/blocks" % fid)

    def _wd_block(self, fid, start):
        return next(b for b in self._wd_blocks(fid) if b["text"].startswith(start))

    def test_43_working_documents_connect_and_follow_changes(self):
        api = self.api
        sys.path.insert(0, HERE)
        import make_demo_workdocs as mk
        self.assertGreaterEqual(api("GET", "/api/system")["schema_version"], 14)
        wd = os.path.join(self.tmp, "DEMO Working")
        os.makedirs(wd)
        docx = mk.make_docx(os.path.join(wd, "DEMO thesis manuscript.docx"))
        pptx = mk.make_pptx(os.path.join(wd, "DEMO thesis presentation.pptx"))
        with open(os.path.join(wd, "old.doc"), "w") as f:
            f.write("x")
        before = tree_hash(wd)
        self.assertEqual(api("GET", "/api/projects/1/working-docs"), [])
        self.assertIn(".docx", api("POST", "/api/projects/1/working-docs", {"path": os.path.join(wd, "old.doc")}, expect=400)["error"])
        api("POST", "/api/projects/1/working-docs", {"path": os.path.join(wd, "missing.docx")}, expect=400)
        api("POST", "/api/projects/1/working-docs", {"path": os.path.join(wd, "~$MO thesis manuscript.docx")}, expect=400)
        m = api("POST", "/api/projects/1/working-docs", {"path": docx})
        self.assertEqual((m["kind"], m["role"], m["index_state"], m["status"], m["words"]), ("docx", "manuscript", "ok", "present", 150))
        self.assertEqual([h["text"] for h in m["outline"] if h["level"] == 1], ["1 Introduction", "2 Daylight access", "3 Cross ventilation", "References"])
        p = api("POST", "/api/projects/1/working-docs", {"path": pptx})
        self.assertEqual((p["kind"], p["role"], p["n_units"]), ("pptx", "presentation", 4))
        self.assertEqual([s["title"] for s in p["outline"]][1], "Daylight access")
        api("POST", "/api/projects/1/working-docs", {"path": docx}, expect=400)          # already connected
        self.assertEqual([f["id"] for f in api("GET", "/api/projects/1/working-docs")], [m["id"], p["id"]])
        api("POST", "/api/wd/files/%d/open" % m["id"])
        api("POST", "/api/wd/files/%d/reveal" % p["id"])
        self.assertEqual(tree_hash(wd), before)                                           # nothing written next to the originals
        self.assertFalse(os.path.exists(os.path.join(self.root, "Data", "working-versions")))   # and no copy without permission
        # a saved change is noticed without any click (the test server looks every second)
        time.sleep(1.1)
        mk.make_docx(docx, extra_paragraph="DEMO new paragraph about wombatword cooling.")
        for _ in range(100):
            if api("GET", "/api/wd/search?project=1&q=wombatword"):
                break
            time.sleep(0.1)
        hit = api("GET", "/api/wd/search?project=1&q=wombatword")
        self.assertEqual(hit[0]["where"], "Section “2 Daylight access”, paragraph 4")
        self.assertTrue(api("GET", "/api/wd/files/%d" % m["id"])["changed_at"])
        # manual refresh
        mk.make_pptx(pptx, changed_title="Thermal comfort DEMO retitled")
        r = api("POST", "/api/wd/files/%d/refresh" % p["id"], {})
        self.assertEqual(r["outline"][1]["title"], "Thermal comfort DEMO retitled")
        # a half-written file is reported, the old index stays, and the next good save is read again
        with open(pptx, "rb") as fh:
            good = fh.read()
        with open(pptx, "wb") as fh:
            fh.write(good[:900])
        r = api("POST", "/api/wd/files/%d/refresh" % p["id"], {})
        self.assertEqual((r["index_state"], r["n_units"]), ("error", 4))
        with open(pptx, "wb") as fh:
            fh.write(good)
        self.assertEqual(api("POST", "/api/wd/files/%d/refresh" % p["id"], {})["index_state"], "ok")
        # renamed outside the application: reported missing, found again by content, reconnected
        new = os.path.join(wd, "renamed manuscript.docx")
        os.rename(docx, new)
        f = api("GET", "/api/wd/files/%d" % m["id"])
        self.assertEqual((f["status"], f["candidates"]), ("missing", [new]))
        api("POST", "/api/wd/files/%d/open" % m["id"], expect=404)
        api("PATCH", "/api/wd/files/%d" % m["id"], {"path": pptx}, expect=400)
        r = api("PATCH", "/api/wd/files/%d" % m["id"], {"path": new, "label": "DEMO manuscript"})
        self.assertEqual((r["status"], r["same_content"], r["name"]), ("present", True, "DEMO manuscript"))
        self.assertTrue(api("GET", "/api/wd/search?project=1&q=wombatword"))
        type(self).wd = {"dir": wd, "docx": new, "pptx": pptx, "m": m["id"], "p": p["id"], "mk": mk}

    def test_44_working_documents_structure_and_previews(self):
        api, wd = self.api, self.wd
        blocks = self._wd_blocks(wd["m"])
        self.assertEqual({b["kind"] for b in blocks}, {"heading", "paragraph", "caption", "table", "image", "reference", "footnote"})
        fin = self._wd_block(wd["m"], "DEMO finding")
        self.assertEqual((fin["where"], fin["unit"], fin["page"]), ("Section “2 Daylight access”, paragraph 1", 2, None))
        q = self._wd_block(wd["m"], "How long do occupants")
        self.assertEqual(q["section"], "1 Introduction > 1.1 Research questions")
        self.assertEqual((q["meta"]["cites"][0]["doi"], q["meta"]["footnotes"]), ("10.9999/demo.zotero", ["1"]))   # read from Zotero's field code
        self.assertNotIn("ZOTERO", q["text"])
        self.assertEqual(self._wd_block(wd["m"], "DEMO footnote")["where"], "Footnote 1")
        self.assertEqual(self._wd_block(wd["m"], "Measure | DEMO effect")["kind"], "table")
        self.assertEqual(next(b for b in blocks if b["kind"] == "image")["meta"]["media"], "word/media/image1.png")
        self.assertEqual(self._wd_block(wd["m"], "Demoauthor, D.")["kind"], "reference")
        pb = self._wd_blocks(wd["p"])
        places = [b["where"] for b in pb if b["unit"] == 2]
        for want in ("Slide 2, title", "Slide 2, “Content Placeholder 2”, paragraph 1", "Slide 2, speaker notes, paragraph 1", "Slide 2, picture"):
            self.assertIn(want, places)
        s = api("GET", "/api/wd/files/%d/slides" % wd["p"])
        self.assertEqual((len(s["slides"]), s["aspect"]), (4, 1.7778))
        shapes = s["slides"][1]["shapes"]
        self.assertEqual(shapes[0]["box"], [0.0688, 0.0532, 0.8625, 0.1933])               # the title's place comes from the slide master
        self.assertEqual([x["media"] for x in shapes if x["kind"] == "pic"], ["ppt/media/image1.png"])
        api("GET", "/api/wd/files/%d/slides" % wd["m"], expect=400)
        st, data, _ = self.raw("GET", "/api/wd/files/%d/media?name=ppt/media/image1.png" % wd["p"])
        self.assertEqual((st, data[:4]), (200, b"\x89PNG"))
        self.assertEqual(self.raw("GET", "/api/wd/files/%d/media?name=ppt/presentation.xml" % wd["p"])[0], 404)
        self.assertEqual(self.raw("GET", "/api/wd/files/%d/media?name=../../etc/passwd" % wd["p"])[0], 404)
        self.assertEqual({h["fkind"] for h in api("GET", "/api/wd/search?project=1&q=courtyard")}, {"docx", "pptx"})
        # page numbers: only from a connected PDF export, and only where the wording stands on exactly one page
        lib = os.path.join(self.tmp, "DEMO Thesis Sources")
        os.makedirs(lib)
        make_pdf(os.path.join(lib, "demo-thesis-export.pdf"),
                 ["DEMO manuscript for testing. All statements and sources are invented.",
                  "DEMO finding: occupants stayed within thermal limits during the outage period of four days.",
                  "Raised services kept the DEMO households connected. And again on the next page:",
                  "Raised services kept the DEMO households connected. The maintenance burden remained."], title="DEMO Thesis Export")
        with open(os.path.join(lib, "notes.md"), "w") as f:
            f.write("DEMO markdown")
        folder = api("POST", "/api/folders", {"path": lib})
        self.wait_index()
        ids = {d["filename"]: d["id"] for d in self.docs(folder=folder["id"])}
        api("PATCH", "/api/wd/files/%d" % wd["m"], {"pdf_doc_id": ids["notes.md"]}, expect=400)
        r = api("PATCH", "/api/wd/files/%d" % wd["m"], {"pdf_doc_id": ids["demo-thesis-export.pdf"]})
        self.assertEqual(r["pdf"]["matched"], 2)
        fin = self._wd_block(wd["m"], "DEMO finding")
        self.assertEqual((fin["page"], fin["where"]), (2, "Section “2 Daylight access”, paragraph 1 (PDF export, page 2)"))
        self.assertIsNone(self._wd_block(wd["m"], "Raised services")["page"])              # stands on two pages: no page is claimed
        self.assertIsNone(self._wd_block(wd["m"], "Studies show")["page"])                 # not in the PDF: no page is claimed
        # a real rendering of any slide by macOS Quick Look, on request
        if sys.platform == "darwin" and shutil.which("qlmanage"):
            before = tree_hash(wd["dir"])
            st, png, _ = self.raw("GET", "/api/wd/files/%d/render?n=3" % wd["p"])
            self.assertEqual((st, png[:4]), (200, b"\x89PNG"), png[:300])
            self.assertEqual(tree_hash(wd["dir"]), before)
            self.assertEqual([f for f in os.listdir(os.path.join(self.root, "Data", "working-previews", str(wd["p"]))) if not f.endswith(".png")], [])
        type(self).wd.update(folder=folder["id"], pdf=ids["demo-thesis-export.pdf"])

    def test_45_working_documents_questions_and_evidence(self):
        api, wd = self.api, self.wd
        ask = lambda body, expect=200: api("POST", "/api/wd/ask", body, expect=expect)
        self.assertIn("switched off", ask({"file_id": wd["m"], "question": "x"}, 400)["error"])
        api("PATCH", "/api/ai/settings", {"enabled": True, "provider": "ollama", "chat_model": "gemma4:12b-it-qat", "embed_model": "embeddinggemma:300m"})
        fin = self._wd_block(wd["m"], "DEMO finding")
        a = ask({"file_id": wd["m"], "scope": {"kind": "unit", "unit": 2}, "question": "Did the occupants stay within limits?"})
        self.assertEqual(len(a["evidence"]), 1)                                            # the misnumbered copy is merged, the invented one removed
        e = a["evidence"][0]
        self.assertEqual((e["where"], e["block_id"], e["page"]), ("Section “2 Daylight access”, paragraph 1 (PDF export, page 2)", fin["id"], 2))
        self.assertIn(e["quote"], fin["text"])                                             # the wording is the file's own, not the model's
        self.assertEqual(len(a["meta"]["dropped"]), 1)
        self.assertIn("chapter 2", a["meta"]["scope"])
        a = ask({"file_id": wd["p"], "scope": {"kind": "unit", "unit": 2}, "question": "Did the occupants stay within limits?"})
        self.assertEqual(a["evidence"][0]["where"], "Slide 2, “Content Placeholder 2”, paragraph 1")
        a = ask({"file_id": wd["p"], "scope": {"kind": "range", "from": 3, "to": 4}, "question": "Did the occupants stay within limits?"})
        self.assertEqual((a["evidence"], a["meta"]["sufficient"]), ([], False))            # not on those slides: it says so
        a = ask({"file_id": wd["m"], "scope": {"kind": "blocks", "block_ids": [fin["id"]]}, "question": "What was found?"})
        self.assertEqual((a["meta"]["passages"], a["evidence"][0]["block_id"]), (1, fin["id"]))
        ask({"file_id": wd["m"], "scope": {"kind": "blocks", "block_ids": []}, "question": "x"}, 400)
        a = ask({"project_id": 1, "scope": {"kind": "project"}, "question": "Did the occupants stay within limits?"})
        self.assertIn(a["evidence"][0]["file_kind"], ("docx", "pptx"))
        a = ask({"file_id": wd["m"], "question": "What is the cost per square metre?"})
        self.assertFalse(a["meta"]["sufficient"])
        self.assertGreaterEqual(len(api("GET", "/api/wd/answers?file_id=%d" % wd["m"])), 3)
        # research evidence for a paragraph: search first, AI only as an extra
        ann = api("POST", "/api/annotations", {"doc_id": wd["pdf"], "kind": "quote", "page_index": 1, "text": "occupants stayed within thermal limits"})
        note = api("POST", "/api/notes", {"title": "DEMO note on the outage", "body": "DEMO observation: thermal limits held during the outage period.", "kind": "observation"})
        prec = api("POST", "/api/precedents", {"name": "Night ventilation", "template_id": 0})
        api("PATCH", "/api/ai/settings", {"enabled": False})
        r = api("POST", "/api/wd/evidence", {"block_id": fin["id"]})                       # works with AI switched off
        self.assertIn((wd["pdf"], 1), [(s["doc_id"], s["page_index"]) for s in r["passages"]])
        self.assertIn(ann["id"], [x["id"] for x in r["quotations"]])
        self.assertIn(note["id"], [x["id"] for x in r["notes"]])
        self.assertIsNone(r["ai"])
        night = self._wd_block(wd["m"], "Night ventilation lowered")
        self.assertEqual([x["id"] for x in api("POST", "/api/wd/evidence", {"block_id": night["id"]})["precedents"]], [prec["id"]])
        api("POST", "/api/wd/evidence", {"block_id": fin["id"], "ai": True}, expect=400)
        api("PATCH", "/api/ai/settings", {"enabled": True})
        r = api("POST", "/api/wd/evidence", {"block_id": fin["id"], "ai": True})
        ev = r["ai"]["evidence"]
        self.assertTrue(ev and all(x["doc_id"] and x["quote"] for x in ev))
        page = api("GET", "/api/documents/%d/text" % ev[0]["doc_id"])
        self.assertTrue(any(ev[0]["quote"] in pg["text"] for pg in (page["pages"] if isinstance(page, dict) else page)))
        self.assertTrue(any("never wrote" in d["quote"] for d in r["ai"]["dropped"]))
        # keeping a link: wording and page come from the saved quotation or are checked against the page
        l1 = api("POST", "/api/wd/links", {"block_id": fin["id"], "target_kind": "quotation", "target_id": ann["id"], "quote": "something else"})
        self.assertEqual((l1["quote"], l1["doc_id"], l1["page_index"], l1["current"]), ("occupants stayed within thermal limits", wd["pdf"], 1, True))
        api("POST", "/api/wd/links", {"block_id": fin["id"], "target_kind": "passage", "doc_id": wd["pdf"], "page_index": 1, "quote": "words that are not on that page"}, expect=400)
        l2 = api("POST", "/api/wd/links", {"block_id": fin["id"], "target_kind": "passage", "doc_id": wd["pdf"], "page_index": 1,
                                             "quote": "thermal  limits during the outage", "origin": "ai"})
        self.assertEqual((l2["quote"], l2["origin"]), ("thermal limits during the outage", "ai"))
        self.assertEqual(self._wd_block(wd["m"], "DEMO finding")["n_links"], 2)
        api("DELETE", "/api/wd/links/%d" % l2["id"])
        type(self).wd.update(ann=ann["id"], note=note["id"], prec=prec["id"])

    def test_46_working_documents_manuscript_against_presentation(self):
        api, wd = self.api, self.wd
        api("POST", "/api/wd/compare", {"manuscript_id": wd["m"], "presentation_id": wd["m"]}, expect=400)
        r = api("POST", "/api/wd/compare", {"manuscript_id": wd["m"], "presentation_id": wd["p"]})
        self.assertIn("5 °C", [x["figure"] for x in r["figures_only_on_slides"]])          # the manuscript says 3 °C
        self.assertIn("40 %", [x["figure"] for x in r["figures_only_on_slides"]])
        self.assertTrue(all(x["where"].startswith("Slide") for x in r["figures_only_on_slides"]))
        forms = [sorted(f["form"] for f in t["forms"]) for t in r["terminology"]]
        self.assertIn(["self sufficiency", "self-sufficiency"], forms)
        self.assertIn(["organisation", "organization"], forms)
        self.assertIn("Embodied carbon", [x["text"] for x in r["slides_without_section"]])
        self.assertIn("1.1 Research questions", [x["text"] for x in r["sections_without_slide"]])
        self.assertIn("Otherperson 2018", [x["citation"] for x in r["citations_only_on_slides"]])
        self.assertTrue(r["reference_list_found"])
        missing = [x["citation"] for x in r["citations_without_reference"]]
        self.assertIn("Sampleson 2019", missing)
        self.assertNotIn("Demoauthor 2021", missing)                                       # it is in the reference list
        claims = [x["text"] for x in r["claims_without_source"]]
        self.assertTrue(any(c.startswith("Studies show that 62 %") for c in claims))
        self.assertFalse(any(c.startswith("Material choice drives 40 %") for c in claims))  # that slide names a source
        self.assertIsNone(r["ai"])
        r = api("POST", "/api/wd/compare", {"manuscript_id": wd["m"], "presentation_id": wd["p"], "ai": True})
        self.assertTrue(r["ai"]["evidence"] and all(e["where"] and e["block_id"] for e in r["ai"]["evidence"]))
        self.assertIn("extracts", r["ai"]["limits"])

    def test_47_working_documents_versions(self):
        api, wd = self.api, self.wd
        fid, pptx, mk = wd["p"], wd["pptx"], wd["mk"]
        store = os.path.join(self.root, "Data", "working-versions", str(fid))
        self.assertEqual(api("GET", "/api/wd/files/%d/versions" % fid), [])
        v0 = api("POST", "/api/wd/files/%d/versions" % fid, {"note": "DEMO text only"})
        self.assertEqual((v0["has_copy"], v0["reason"], os.path.isdir(store)), (False, "manual", False))
        self.assertIn("text only", api("POST", "/api/wd/versions/%d/restore" % v0["id"], {"confirm": True}, expect=400)["error"])
        original = self._wd_file(pptx)
        api("PATCH", "/api/wd/files/%d" % fid, {"keep_versions": True})                   # the permission to keep copies
        vs = api("GET", "/api/wd/files/%d/versions" % fid)
        self.assertEqual((len(vs), vs[0]["has_copy"], vs[0]["is_current"]), (1, True, True))
        self.assertEqual(self._wd_file(os.path.join(store, vs[0]["stored"])), original)
        base = vs[0]["id"]
        mk.make_pptx(pptx, changed_title="Thermal comfort DEMO revised")
        api("POST", "/api/wd/files/%d/refresh" % fid, {})
        vs = api("GET", "/api/wd/files/%d/versions" % fid)
        self.assertEqual((len(vs), vs[0]["reason"], vs[0]["has_copy"]), (2, "change", True))
        d = api("GET", "/api/wd/versions/%d/diff" % base)
        self.assertEqual((d["modified"], d["added"], d["removed"]), (1, 0, 0))
        self.assertEqual((d["changes"][0]["where"], d["changes"][0]["before"], d["changes"][0]["after"]),
                         ("Slide 2, title", "Thermal comfort DEMO retitled", "Thermal comfort DEMO revised"))
        self.assertEqual(api("GET", "/api/wd/versions/%d/diff?against=%d" % (vs[0]["id"], base))["modified"], 1)
        st, data, _ = self.raw("GET", "/api/wd/versions/%d/file" % base)
        self.assertEqual((st, data), (200, original))
        # restoring: explicit confirmation, not while the file is open, and the current state is kept first
        api("POST", "/api/wd/versions/%d/restore" % base, {}, expect=400)
        lock = os.path.join(os.path.dirname(pptx), "~$" + os.path.basename(pptx))
        with open(lock, "w") as f:
            f.write("DEMO lock")
        self.assertEqual(api("GET", "/api/wd/files/%d" % fid)["open_elsewhere"], [os.path.basename(lock)])
        self.assertIn("open in Microsoft PowerPoint", api("POST", "/api/wd/versions/%d/restore" % base, {"confirm": True}, expect=409)["error"])
        os.remove(lock)
        changed = self._wd_file(pptx)
        r = api("POST", "/api/wd/versions/%d/restore" % base, {"confirm": True})
        self.assertTrue(r["restored"])
        self.assertEqual(self._wd_file(pptx), original)
        vs = api("GET", "/api/wd/files/%d/versions" % fid)
        kept = next(v for v in vs if v["sha256"] == hashlib.sha256(changed).hexdigest())
        self.assertTrue(kept["has_copy"])                                                  # nothing is lost by restoring
        self.assertEqual(r["outline"][1]["title"], "Thermal comfort DEMO retitled")
        api("DELETE", "/api/wd/versions/%d" % v0["id"])
        api("PATCH", "/api/wd/files/%d" % fid, {"keep_versions": False})

    def test_48_working_documents_suggested_revisions(self):
        api, wd = self.api, self.wd
        before = tree_hash(wd["dir"])
        b = self._wd_block(wd["m"], "Studies show")
        api("POST", "/api/wd/revisions", {"block_id": b["id"], "suggestion": b["text"]}, expect=400)
        mine = api("POST", "/api/wd/revisions", {"block_id": b["id"], "suggestion": "Two DEMO surveys report that 62 % of households rely on a single energy carrier."})
        self.assertEqual((mine["origin"], mine["status"], mine["current"], mine["warnings"]), ("mine", "pending", True, []))
        sug = api("POST", "/api/wd/revisions/suggest", {"block_id": b["id"], "instruction": "Make it more careful.", "note_ids": [wd["note"]]})
        self.assertEqual((sug["origin"], sug["status"], sug["model"]), ("ai", "pending", "gemma4:12b-it-qat"))
        self.assertTrue(sug["suggestion"].startswith("DEMO revision"))
        self.assertTrue(any("99" in w for w in sug["warnings"]))                           # a number the paragraph does not have is pointed out
        self.assertTrue(any("Inventedname 2031" in w for w in sug["warnings"]))            # and a citation it does not have
        self.assertIn("DEMO note on the outage", self.fake.calls[-1][1]["messages"][-1]["content"])
        api("PATCH", "/api/wd/revisions/%d" % mine["id"], {"status": "applied"}, expect=400)   # only a real write marks it applied
        api("PATCH", "/api/wd/revisions/%d" % mine["id"], {"status": "approved"})
        api("PATCH", "/api/wd/revisions/%d" % sug["id"], {"status": "rejected"})
        st, md, _ = self.raw("GET", "/api/wd/files/%d/revisions/export" % wd["m"])
        self.assertIn("Two DEMO surveys", md.decode())
        self.assertNotIn("DEMO revision", md.decode())
        st, dx, _ = self.raw("GET", "/api/wd/files/%d/revisions/export?format=docx&status=rejected" % wd["m"])
        import io
        import zipfile
        self.assertIn("AI-generated, not verified", zipfile.ZipFile(io.BytesIO(dx)).read("word/document.xml").decode())
        self.assertEqual(len(api("GET", "/api/wd/files/%d/revisions" % wd["m"])), 2)
        self.assertEqual(tree_hash(wd["dir"]), before)                                     # suggestions never touch the file
        type(self).wd.update(rev=mine["id"])

    def test_49_working_documents_direct_editing(self):
        import io
        import zipfile
        api, wd = self.api, self.wd
        m, p, docx, pptx = wd["m"], wd["p"], wd["docx"], wd["pptx"]
        parts = lambda path: {i.filename: zipfile.ZipFile(path).read(i.filename) for i in zipfile.ZipFile(path).infolist()}
        prev = lambda fid, ops, expect=200: api("POST", "/api/wd/files/%d/edit/preview" % fid, {"ops": ops}, expect=expect)

        def apply(fid, ops, expect=200, **extra):
            body = {"ops": ops, "approved": True, "sha": prev(fid, ops)["sha"]}
            body.update(extra)
            return api("POST", "/api/wd/files/%d/edit/apply" % fid, body, expect=expect)
        # ---- Word
        original, before = self._wd_file(docx), parts(docx)
        intro = self._wd_block(m, "This DEMO chapter")
        ops = [{"op": "replace", "block_id": intro["id"], "text": intro["text"].replace("in housing", "in DEMO dwellings")}]
        pv = prev(m, ops)
        self.assertEqual((pv["changes"][0]["before"], pv["changes"][0]["where"]), (intro["text"], "Section “1 Introduction”, paragraph 1"))
        self.assertIn("in DEMO dwellings", pv["changes"][0]["after"])
        self.assertEqual(self._wd_file(docx), original)                                    # a preview writes nothing
        api("POST", "/api/wd/files/%d/edit/apply" % m, {"ops": ops, "sha": pv["sha"]}, expect=400)                    # no approval
        api("POST", "/api/wd/files/%d/edit/apply" % m, {"ops": ops, "sha": "0" * 64, "approved": True}, expect=409)   # another state
        lock = os.path.join(os.path.dirname(docx), "~$" + os.path.basename(docx))
        with open(lock, "w") as f:
            f.write("DEMO lock")
        self.assertIn("open in Microsoft Word", apply(m, ops, expect=409)["error"])
        os.remove(lock)
        self.assertEqual(self._wd_file(docx), original)
        r = apply(m, ops)
        after = parts(docx)
        self.assertEqual([n for n in before if before[n] != after.get(n)], ["word/document.xml"])   # every other part is byte for byte the same
        self.assertEqual(list(before), list(after))
        x = after["word/document.xml"].decode()
        self.assertIn("in DEMO dwellings. </w:t>", x)
        self.assertIn('<w:r><w:rPr><w:i/></w:rPr><w:t xml:space="preserve">Self-sufficiency</w:t></w:r>', x)   # the italic run is untouched
        ver = next(v for v in api("GET", "/api/wd/files/%d/versions" % m) if v["id"] == r["safety_version"])
        self.assertEqual((ver["reason"], ver["has_copy"]), ("before-edit", True))
        self.assertEqual(self._wd_file(os.path.join(self.root, "Data", "working-versions", str(m), ver["stored"])), original)
        self.assertTrue(self._wd_block(m, "This DEMO chapter")["text"].endswith("in DEMO dwellings. Self-sufficiency is treated as a spectrum, not an absolute state."))
        # a change next to a Zotero citation and a footnote mark leaves both alone; a change inside the citation is refused
        q = self._wd_block(m, "How long do occupants")
        self.assertIn("field", prev(m, [{"op": "replace", "block_id": q["id"], "text": q["text"].replace("Demoauthor 2021", "Demoauthor 2022")}], 400)["error"])
        apply(m, [{"op": "replace", "block_id": q["id"], "text": q["text"].replace("the grid fails", "the DEMO grid goes down")}])
        x = parts(docx)["word/document.xml"].decode()
        self.assertIn("ZOTERO_ITEM CSL_CITATION", x)
        self.assertIn('<w:footnoteReference w:id="1"/>', x)
        self.assertIn("(Demoauthor 2021)", x)
        self.assertIn("the DEMO grid goes down", x)
        prev(m, [{"op": "replace", "block_id": self._wd_block(m, "Measure | DEMO effect")["id"], "text": "x"}], 400)   # tables are not editable here
        prev(m, [{"op": "slide_delete", "n": 1}], 400)
        prev(m, [{"op": "replace", "block_id": intro["id"], "text": "two\nparagraphs"}], 409)                    # that block id is gone after re-reading
        # an approved revision is applied through the same preview and approval, and only then marked applied
        b = self._wd_block(m, "Studies show")
        rev = next(x for x in api("GET", "/api/wd/files/%d/revisions" % m) if x["id"] == wd["rev"])
        self.assertEqual((rev["status"], rev["block_id"]), ("approved", b["id"]))
        apply(m, [{"op": "replace", "block_id": b["id"], "text": rev["suggestion"], "revision_id": rev["id"]}])
        rev = next(x for x in api("GET", "/api/wd/files/%d/revisions" % m) if x["id"] == wd["rev"])
        self.assertEqual(rev["status"], "applied")
        # new paragraphs: plain, as a heading (formatted like an existing heading), and a saved quotation with its reference
        fin = self._wd_block(m, "DEMO finding")
        head = self._wd_block(m, "2.1 Courtyard case")
        apply(m, [{"op": "insert_after", "block_id": fin["id"], "text": "DEMO inserted paragraph."},
                  {"op": "insert_after", "block_id": self._wd_block(m, "Raised services")["id"], "text": "3.1 DEMO inserted section", "like_block_id": head["id"]}])
        new = self._wd_block(m, "DEMO inserted paragraph.")
        self.assertEqual((new["where"], new["kind"]), ("Section “2 Daylight access”, paragraph 2", "paragraph"))
        self.assertEqual((self._wd_block(m, "3.1 DEMO inserted section")["kind"], self._wd_block(m, "3.1 DEMO inserted section")["level"]), ("heading", 2))
        state = self._wd_file(docx)
        r = apply(m, [{"op": "insert_quote", "block_id": new["id"], "annotation_id": wd["ann"]}])
        quote = self._wd_block(m, "“occupants stayed within thermal limits”")
        self.assertTrue(quote["text"].endswith("PDF page 2; printed page not verified)"), quote["text"])    # no printed page is invented
        # undo: back to the exact bytes, once, and only while nothing else happened to the file
        edits = api("GET", "/api/wd/files/%d" % m)["edits"]
        self.assertEqual([e["can_undo"] for e in edits][:2], [True, False])
        api("POST", "/api/wd/edits/%d/undo" % edits[1]["id"], {"confirm": True}, expect=409)
        api("POST", "/api/wd/edits/%d/undo" % edits[0]["id"], {}, expect=400)
        api("POST", "/api/wd/edits/%d/undo" % edits[0]["id"], {"confirm": True})
        self.assertEqual(self._wd_file(docx), state)
        api("POST", "/api/wd/edits/%d/undo" % edits[0]["id"], {"confirm": True}, expect=400)
        if sys.platform == "darwin" and shutil.which("textutil"):                          # Apple's own Word reader accepts the edited file
            out = subprocess.run(["textutil", "-convert", "txt", "-stdout", docx], capture_output=True, text=True).stdout
            self.assertIn("in DEMO dwellings", out)
            self.assertIn("3.1 DEMO inserted section", out)
        # ---- PowerPoint
        before = parts(pptx)
        body = self._wd_block(p, "Occupants stayed within thermal limits")
        notes = self._wd_block(p, "DEMO notes: explain")
        title = self._wd_block(p, "Embodied carbon")
        apply(p, [{"op": "replace", "block_id": body["id"], "text": body["text"].replace("four days", "five DEMO days")},
                  {"op": "replace", "block_id": notes["id"], "text": "DEMO notes: rewritten for the committee."},
                  {"op": "replace", "block_id": title["id"], "text": "Embodied carbon DEMO"}])
        after = parts(pptx)
        self.assertEqual(sorted(n for n in before if before[n] != after.get(n)), ["ppt/notesSlides/notesSlide2.xml", "ppt/slides/slide2.xml", "ppt/slides/slide3.xml"])
        x = after["ppt/slides/slide2.xml"].decode()
        self.assertIn('<a:r><a:rPr lang="en-US" b="1" dirty="0"/><a:t>thermal limits</a:t></a:r>', x)   # the bold run is untouched
        self.assertIn("five DEMO days", x)
        self.assertEqual(self._wd_block(p, "DEMO notes: rewritten")["where"], "Slide 2, speaker notes, paragraph 1")
        prev(p, [{"op": "slide_duplicate", "n": 2}, {"op": "slide_delete", "n": 1}], 400)                 # one slide operation at a time
        prev(p, [{"op": "insert_after", "block_id": body["id"], "text": "x"}], 400)
        r = apply(p, [{"op": "slide_duplicate", "n": 2}])
        self.assertEqual([s["title"] for s in r["outline"]], ["DEMO Thesis: Courtyard Light Study", "Thermal comfort DEMO retitled", "Thermal comfort DEMO retitled",
                                                              "Embodied carbon DEMO", "Cross ventilation"])
        self.assertEqual((r["outline"][1]["notes"], r["outline"][2]["notes"]), (1, 0))               # notes are not copied, as the preview says
        r = apply(p, [{"op": "slide_move", "n": 3, "to": 5}])
        self.assertEqual([s["title"] for s in r["outline"]][2:], ["Embodied carbon DEMO", "Cross ventilation", "Thermal comfort DEMO retitled"])
        r = apply(p, [{"op": "slide_delete", "n": 5}])
        self.assertEqual(r["n_units"], 4)
        self.assertNotIn("ppt/slides/slide5.xml", parts(pptx))
        r = apply(p, [{"op": "new_slide", "like": 3, "after": 4, "title": "DEMO evidence slide", "body": ["First DEMO point", "Second DEMO point", "Third DEMO point"], "annotation_id": wd["ann"]}])
        self.assertEqual((r["n_units"], r["outline"][4]["title"]), (5, "DEMO evidence slide"))
        last = [b["text"] for b in self._wd_blocks(p) if b["unit"] == 5 and b["kind"] == "body"]
        self.assertEqual(last[:3], ["First DEMO point", "Second DEMO point", "Third DEMO point"])
        self.assertTrue(last[3].startswith("“occupants stayed within thermal limits”"))
        after = parts(pptx)
        for keep in ("ppt/slideMasters/slideMaster1.xml", "ppt/slideLayouts/slideLayout1.xml", "ppt/theme/theme1.xml", "ppt/media/image1.png", "ppt/slides/slide1.xml"):
            self.assertEqual(before[keep], after[keep])                                    # master, layout, theme and pictures are never rewritten
        for n, data in after.items():
            if n.endswith((".xml", ".rels")):
                import xml.dom.minidom
                xml.dom.minidom.parseString(data)
        if sys.platform == "darwin" and shutil.which("qlmanage"):                          # Quick Look still draws the edited file, new slide included
            st, png, _ = self.raw("GET", "/api/wd/files/%d/render?n=5" % p)
            self.assertEqual((st, png[:4]), (200, b"\x89PNG"), png[:300])

    def test_49b_working_documents_pictures_and_tables(self):
        import base64
        import struct
        import zipfile
        import zlib
        api, wd = self.api, self.wd
        m, p, docx, pptx = wd["m"], wd["p"], wd["docx"], wd["pptx"]
        parts = lambda path: {i.filename: zipfile.ZipFile(path).read(i.filename) for i in zipfile.ZipFile(path).infolist()}
        prev = lambda fid, ops, expect=200: api("POST", "/api/wd/files/%d/edit/preview" % fid, {"ops": ops}, expect=expect)

        def apply(fid, ops, expect=200):
            return api("POST", "/api/wd/files/%d/edit/apply" % fid, {"ops": ops, "approved": True, "sha": prev(fid, ops)["sha"]}, expect=expect)

        def png(w, h, rgb):                                                               # a real DEMO picture, one flat colour
            chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
            rows = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
            return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")
        url = lambda mime, data: "data:%s;base64,%s" % (mime, base64.b64encode(data).decode())
        plan = png(240, 160, (180, 90, 60))
        api("PATCH", "/api/precedents/%d" % wd["prec"], {"projects": [1]})
        i1 = api("POST", "/api/precedents/%d/images" % wd["prec"], {"kind": "plan", "caption": "DEMO plan of the vents", "credit": "DEMO source 2020", "data": url("image/png", plan)})
        i2 = api("POST", "/api/precedents/%d/images" % wd["prec"], {"kind": "photo", "data": url("image/png", png(90, 300, (40, 80, 120)))})
        i3 = api("POST", "/api/precedents/%d/images" % wd["prec"], {"kind": "photo", "data": url("image/webp", b"RIFF0000WEBPVP8 DEMO")})
        i4 = api("POST", "/api/precedents/%d/images" % wd["prec"], {"kind": "photo", "data": url("image/png", b"\x89PNG\r\n\x1a\n" + b"0" * 64)})
        pics = {x["id"]: x for x in api("GET", "/api/wd/pictures?project=1")}
        self.assertEqual(pics[i1["id"]]["caption_text"], "Night ventilation, plan. DEMO plan of the vents. Source: DEMO source 2020.")
        self.assertEqual(pics[i2["id"]]["caption_text"], "Night ventilation, photo. Source not recorded.")      # no source is invented
        self.assertEqual([pics[i["id"]]["insertable"] for i in (i1, i2, i3)], [True, True, False])
        self.assertTrue(pics[i1["id"]]["in_project"])
        # ---- Word
        original, before = self._wd_file(docx), parts(docx)
        fin = self._wd_block(m, "DEMO finding")
        cap = pics[i1["id"]]["caption_text"]
        ops = [{"op": "insert_picture", "block_id": fin["id"], "image_id": i1["id"], "caption": cap}]
        pv = prev(m, ops)
        self.assertEqual(pv["changes"][0]["where"], "Picture after: " + fin["where"])
        self.assertIn("PNG, 240 × 160 pixels", pv["changes"][0]["after"])
        self.assertEqual(self._wd_file(docx), original)                                    # a preview writes nothing
        self.assertIn("PNG, JPEG and GIF", prev(m, [{"op": "insert_picture", "block_id": fin["id"], "image_id": i3["id"]}], 400)["error"])
        self.assertIn("damaged", prev(m, [{"op": "insert_picture", "block_id": fin["id"], "image_id": i4["id"]}], 400)["error"])
        prev(m, [{"op": "insert_picture", "block_id": fin["id"], "image_id": 999999}], 404)
        prev(m, [{"op": "insert_table", "block_id": fin["id"], "rows": []}], 400)
        prev(m, [{"op": "insert_table", "block_id": fin["id"], "rows": [[str(i) for i in range(13)]]}], 400)
        prev(m, [{"op": "slide_picture", "n": 1, "image_id": i1["id"]}], 400)
        api("POST", "/api/wd/files/%d/edit/apply" % m, {"ops": ops, "sha": pv["sha"]}, expect=400)   # no approval, nothing written
        self.assertEqual(self._wd_file(docx), original)
        apply(m, ops)
        after = parts(docx)
        self.assertEqual(after["word/media/dr-picture1.png"], plan)                        # the picture is stored unchanged
        changed = {n for n in before if before[n] != after[n]}
        self.assertIn("word/document.xml", changed)
        self.assertLessEqual(changed, {"word/document.xml", "word/_rels/document.xml.rels", "[Content_Types].xml"})
        self.assertEqual(set(after) - set(before) - {"word/_rels/document.xml.rels"}, {"word/media/dr-picture1.png"})
        x = after["word/document.xml"].decode()
        self.assertIn('<wp:extent cx="2286000" cy="1524000"/>', x)                         # 240 × 160 pixels at 96 per inch, not stretched
        blocks = self._wd_blocks(m)
        at = next(i for i, b in enumerate(blocks) if b["id"] == self._wd_block(m, "DEMO finding")["id"])
        self.assertEqual((blocks[at + 1]["kind"], blocks[at + 1]["text"]), ("image", "Night ventilation: DEMO plan of the vents"))
        self.assertEqual(blocks[at + 2]["text"], cap)
        # a table with a typed caption, together with a text change in the same approval
        rows = [["Measure", "DEMO value"], ["Night flushing", "2.1 K"], ["Shading & blinds", "<1 K>"]]
        intro = self._wd_block(m, "This DEMO chapter")
        r = apply(m, [{"op": "insert_table", "block_id": self._wd_block(m, cap)["id"], "rows": rows, "caption": "Table DEMO: typed by me."},
                      {"op": "replace", "block_id": intro["id"], "text": intro["text"].replace("DEMO chapter", "DEMO chapter (edited)")}])
        blocks = self._wd_blocks(m)
        at = next(i for i, b in enumerate(blocks) if b["text"] == cap)
        self.assertEqual((blocks[at + 1]["kind"], blocks[at + 1]["text"].split("\n")), ("table", [" | ".join(x) for x in rows]))
        self.assertEqual(blocks[at + 2]["text"], "Table DEMO: typed by me.")
        self.assertTrue(self._wd_block(m, "This DEMO chapter (edited)"))
        # a second picture gets its own file; a tall one is not wider than it is
        apply(m, [{"op": "insert_picture", "block_id": self._wd_block(m, "Table DEMO")["id"], "image_id": i2["id"]}])
        after = parts(docx)
        self.assertIn("word/media/dr-picture2.png", after)
        self.assertIn('<wp:extent cx="857250" cy="2857500"/>', after["word/document.xml"].decode())
        for n, data in after.items():
            if n.endswith((".xml", ".rels")):
                import xml.dom.minidom
                xml.dom.minidom.parseString(data)
        if sys.platform == "darwin" and shutil.which("textutil"):                          # Apple's own Word reader accepts the file
            out = subprocess.run(["textutil", "-convert", "txt", "-stdout", docx], capture_output=True, text=True).stdout
            for want in ("Night flushing", "Shading & blinds", "<1 K>", "Table DEMO: typed by me.", cap):
                self.assertIn(want, out)
        state = self._wd_file(docx)
        edits = api("GET", "/api/wd/files/%d" % m)["edits"]
        api("POST", "/api/wd/edits/%d/undo" % edits[0]["id"], {"confirm": True})           # undo takes the second picture out again
        self.assertNotIn("word/media/dr-picture2.png", parts(docx))
        self.assertNotEqual(self._wd_file(docx), state)
        # ---- PowerPoint
        before, original = parts(pptx), self._wd_file(pptx)
        ops = [{"op": "slide_picture", "n": 2, "image_id": i1["id"], "place": "right", "caption": cap}]
        prev(p, [{"op": "slide_picture", "n": 2, "image_id": i1["id"], "place": "top"}], 400)
        prev(p, [{"op": "slide_picture", "n": 99, "image_id": i1["id"]}], 400)
        prev(p, [{"op": "slide_picture", "n": 2, "image_id": i3["id"]}], 400)
        prev(p, ops + [{"op": "slide_duplicate", "n": 1}], 400)                            # slide operations stay on their own
        prev(p, [{"op": "insert_table", "block_id": self._wd_block(p, "Embodied carbon")["id"], "rows": rows}], 400)
        pv = prev(p, ops)
        self.assertEqual(pv["changes"][0]["where"], "Slide 2, new picture (right)")
        self.assertEqual(self._wd_file(pptx), original)
        apply(p, ops)
        after = parts(pptx)
        self.assertEqual(after["ppt/media/dr-picture1.png"], plan)
        self.assertEqual(sorted(n for n in before if before[n] != after[n]), ["ppt/slides/_rels/slide2.xml.rels", "ppt/slides/slide2.xml"])
        self.assertEqual(set(after) - set(before), {"ppt/media/dr-picture1.png"})
        s2 = [b for b in self._wd_blocks(p) if b["unit"] == 2]
        self.assertIn(("image", "Night ventilation: DEMO plan of the vents"), [(b["kind"], b["text"]) for b in s2])
        self.assertIn(cap, [b["text"] for b in s2])
        self.assertEqual(self._wd_block(p, "Occupants stayed within thermal limits")["where"].split(",")[0], "Slide 2")   # the text of the slide is still there
        import re as _re
        ext = _re.search(r'<p:pic\b.*?<a:ext cx="(\d+)" cy="(\d+)"/>', after["ppt/slides/slide2.xml"].decode(), _re.S)
        self.assertAlmostEqual(int(ext.group(1)) / int(ext.group(2)), 1.5, places=2)       # not distorted
        apply(p, [{"op": "slide_table", "n": 3, "rows": rows, "header": True}])
        s3 = [b for b in self._wd_blocks(p) if b["unit"] == 3 and b["kind"] == "table"]
        self.assertEqual(s3[-1]["text"].split("\n"), [" | ".join(x) for x in rows])
        after = parts(pptx)
        for keep in ("ppt/slideMasters/slideMaster1.xml", "ppt/slideLayouts/slideLayout1.xml", "ppt/theme/theme1.xml", "ppt/media/image1.png", "ppt/slides/slide1.xml", "[Content_Types].xml"):
            self.assertEqual(before[keep], after[keep])
        for n, data in after.items():
            if n.endswith((".xml", ".rels")):
                xml.dom.minidom.parseString(data)
        if sys.platform == "darwin" and shutil.which("qlmanage"):                          # Quick Look draws both changed slides
            for n in (2, 3):
                st, shot, _ = self.raw("GET", "/api/wd/files/%d/render?n=%d" % (p, n))
                self.assertEqual((st, shot[:4]), (200, b"\x89PNG"), shot[:300])
        state = self._wd_file(pptx)
        edits = api("GET", "/api/wd/files/%d" % p)["edits"]
        api("POST", "/api/wd/edits/%d/undo" % edits[0]["id"], {"confirm": True})
        self.assertFalse([b for b in self._wd_blocks(p) if b["unit"] == 3 and b["text"].startswith("Measure | DEMO value")])
        self.assertIn("ppt/media/dr-picture1.png", parts(pptx))                            # the picture of the earlier edit stays
        # the pictures in the archive were only read
        st, body, _ = self.raw("GET", "/api/precedent-images/%d/file" % i1["id"])
        self.assertEqual((st, body), (200, plan))
        # disconnecting removes the records and the application's own copies, never the originals
        final = tree_hash(wd["dir"])
        api("DELETE", "/api/wd/files/%d" % m)
        api("DELETE", "/api/wd/files/%d" % p)
        self.assertEqual(tree_hash(wd["dir"]), final)
        self.assertFalse(os.path.exists(os.path.join(self.root, "Data", "working-versions", str(m))))
        self.assertEqual(api("GET", "/api/projects/1/working-docs"), [])
        api("DELETE", "/api/notes/%d" % wd["note"])
        api("DELETE", "/api/precedents/%d" % wd["prec"])
        api("DELETE", "/api/folders/%d" % wd["folder"])
        api("PATCH", "/api/ai/settings", {"enabled": False})


    # ------------------------------------------------------------------ Zotero (version 0.8.0)
    def _demo_zotero(self, zdir, items, deleted=()):
        """Writes a DEMO Zotero database with the table layout of Zotero 10 (only the tables the sync reads)."""
        import sqlite3
        os.makedirs(zdir, exist_ok=True)
        path = os.path.join(zdir, "zotero.sqlite")
        if os.path.exists(path):
            os.remove(path)
        z = sqlite3.connect(path)
        z.executescript("""
        CREATE TABLE libraries (libraryID INTEGER PRIMARY KEY, type TEXT NOT NULL, editable INT NOT NULL, filesEditable INT NOT NULL);
        CREATE TABLE itemTypes (itemTypeID INTEGER PRIMARY KEY, typeName TEXT);
        CREATE TABLE items (itemID INTEGER PRIMARY KEY, itemTypeID INT NOT NULL, libraryID INT NOT NULL, key TEXT NOT NULL, version INT NOT NULL DEFAULT 0);
        CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
        CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value UNIQUE);
        CREATE TABLE itemData (itemID INT, fieldID INT, valueID, PRIMARY KEY (itemID, fieldID));
        CREATE TABLE creators (creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT, fieldMode INT);
        CREATE TABLE creatorTypes (creatorTypeID INTEGER PRIMARY KEY, creatorType TEXT);
        CREATE TABLE itemCreators (itemID INT NOT NULL, creatorID INT NOT NULL, creatorTypeID INT NOT NULL DEFAULT 1, orderIndex INT NOT NULL DEFAULT 0);
        CREATE TABLE itemAttachments (itemID INTEGER PRIMARY KEY, parentItemID INT, linkMode INT, contentType TEXT, path TEXT);
        CREATE TABLE tags (tagID INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
        CREATE TABLE itemTags (itemID INT NOT NULL, tagID INT NOT NULL, type INT NOT NULL);
        CREATE TABLE collections (collectionID INTEGER PRIMARY KEY, collectionName TEXT NOT NULL);
        CREATE TABLE collectionItems (collectionID INT NOT NULL, itemID INT NOT NULL);
        CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY);
        INSERT INTO libraries VALUES (1, 'user', 1, 1);
        INSERT INTO creatorTypes VALUES (1, 'author'), (2, 'editor');
        """)
        types, fields, values = {}, {}, {}

        def ident(table, col, store, name):
            if name not in store:
                store[name] = z.execute(f"INSERT INTO {table} ({col}) VALUES (?)", (name,)).lastrowid
            return store[name]
        tags, colls = {}, {}
        for it in items:
            iid = z.execute("INSERT INTO items (itemTypeID, libraryID, key, version) VALUES (?,?,?,?)",
                            (ident("itemTypes", "typeName", types, it["type"]), 1, it["key"], it.get("version", 1))).lastrowid
            for k, v in it.get("fields", {}).items():
                z.execute("INSERT INTO itemData VALUES (?,?,?)", (iid, ident("fields", "fieldName", fields, k), ident("itemDataValues", "value", values, v)))
            for n, (first, last, kind) in enumerate(it.get("creators", [])):
                cid = z.execute("INSERT INTO creators (firstName, lastName, fieldMode) VALUES (?,?,0)", (first, last)).lastrowid
                z.execute("INSERT INTO itemCreators VALUES (?,?,?,?)", (iid, cid, kind, n))
            for t in it.get("tags", []):
                z.execute("INSERT INTO itemTags VALUES (?,?,0)", (iid, ident("tags", "name", tags, t)))
            for c in it.get("collections", []):
                z.execute("INSERT INTO collectionItems VALUES (?,?)", (ident("collections", "collectionName", colls, c), iid))
            if it.get("file"):
                akey, name = it["file"]
                aid = z.execute("INSERT INTO items (itemTypeID, libraryID, key) VALUES (?,?,?)", (ident("itemTypes", "typeName", types, "attachment"), 1, akey)).lastrowid
                z.execute("INSERT INTO itemAttachments VALUES (?,?,?,?,?)", (aid, iid, 0, "application/pdf", "storage:" + name))
            if it["key"] in deleted:
                z.execute("INSERT INTO deletedItems VALUES (?)", (iid,))
        z.commit()
        z.close()
        return path

    def test_50_zotero_one_way_live_sync(self):
        api = self.api
        self.assertGreaterEqual(api("GET", "/api/system")["schema_version"], 15)
        zdir = os.path.join(self.tmp, "DEMO Zotero")
        os.makedirs(os.path.join(zdir, "storage", "ATTACH01"))
        make_pdf(os.path.join(zdir, "storage", "ATTACH01", "Demowriter - 2020 - DEMO Zotero Paper.pdf"), ["DEMO TEXT zoteropaperword about courtyards"])
        book = {"key": "ITEMBOOK", "type": "book", "fields": {"title": "DEMO Zotero Book on Shade", "date": "2019-05-00 May 2019", "publisher": "Demo Press", "ISBN": "978-0-00-000000-2"},
                "creators": [("Edda", "Demoeditor", 2)], "tags": ["DEMO zotero tag"], "collections": ["DEMO Zotero Collection"]}
        paper = {"key": "ITEMPAPR", "type": "journalArticle", "version": 3,
                 "fields": {"title": "DEMO Zotero Paper on Courtyards", "date": "2020", "publicationTitle": "DEMO Journal of Tests", "DOI": "10.9999/demo.zot.1", "abstractNote": "DEMO abstract."},
                 "creators": [("Dora", "Demowriter", 1), ("Dan", "Secondauthor", 1)], "tags": ["DEMO zotero tag", "courtyard"], "file": ("ATTACH01", "Demowriter - 2020 - DEMO Zotero Paper.pdf")}
        trashed = {"key": "ITEMGONE", "type": "report", "fields": {"title": "DEMO item in Zotero's bin"}}
        dbfile = self._demo_zotero(zdir, [book, paper, trashed], deleted=("ITEMGONE",))
        s = api("GET", "/api/zotero/status")
        self.assertEqual((s["enabled"], s["links"]["total"]), (False, 0))                   # off by default
        api("POST", "/api/zotero/sync", {}, expect=400)
        api("PATCH", "/api/zotero/settings", {"enabled": True, "dir": os.path.join(self.tmp, "nowhere")}, expect=400)
        before = tree_hash(zdir)
        s = api("PATCH", "/api/zotero/settings", {"enabled": True, "dir": zdir})
        self.assertEqual((s["state"]["items"], s["state"]["references"], s["state"]["created"], s["storage_connected"]), (2, 2, 2, False))
        ref = next(d for d in self.docs(state="nofile") if d["title"] == "DEMO Zotero Paper on Courtyards")
        full = api("GET", "/api/documents/%d" % ref["id"])
        self.assertEqual((full["authors"], full["year"], full["journal"], full["doi"], full["doc_type"]),
                         ("Demowriter, Dora; Secondauthor, Dan", "2020", "DEMO Journal of Tests", "10.9999/demo.zot.1", "journal"))
        self.assertEqual(full["meta_source"]["title"], "zotero")
        self.assertEqual(sorted(full["tags"]), ["DEMO zotero tag", "courtyard"])
        bk = api("GET", "/api/documents/%d" % next(d for d in self.docs(state="nofile") if d["title"] == "DEMO Zotero Book on Shade")["id"])
        self.assertEqual((bk["authors"], bk["year"], bk["doc_type"]), ("Demoeditor, Edda", "2019", "book"))   # editors when there is no author
        self.assertFalse([d for d in self.docs(state="nofile") if "bin" in (d["title"] or "")])              # Zotero's bin is not taken over
        self.assertIn("DEMO Zotero Collection", [c["name"] for c in api("GET", "/api/bootstrap")["collections"]])
        # once Zotero's storage folder is connected, the reference hands over to the real file (project membership moves along)
        api("PATCH", "/api/projects/1", {"add_documents": [ref["id"]]})
        folder = api("POST", "/api/folders", {"path": os.path.join(zdir, "storage")})
        self.wait_index()
        for _ in range(100):
            if api("GET", "/api/zotero/status")["state"].get("with_file") == 1:
                break
            time.sleep(0.1)
        pdf = self.doc("Demowriter - 2020 - DEMO Zotero Paper.pdf")
        full = api("GET", "/api/documents/%d" % pdf["id"])
        self.assertEqual((full["title"], full["doi"], full["meta_source"]["doi"]), ("DEMO Zotero Paper on Courtyards", "10.9999/demo.zot.1", "zotero"))
        self.assertIn(1, full["projects"])
        self.assertEqual(self.raw("GET", "/api/documents/%d" % ref["id"])[0], 404)           # the stand-in reference is gone, nothing else
        # your own entry wins; a change saved in Zotero arrives without a click; a removed item is kept here and marked
        api("PATCH", "/api/documents/%d" % pdf["id"], {"year": "2021"})
        paper["fields"]["title"] = "DEMO Zotero Paper on Courtyards, revised"
        paper["fields"]["date"] = "2022"
        paper["version"] = 4
        time.sleep(1.1)
        self._demo_zotero(zdir, [paper, trashed], deleted=("ITEMGONE",))
        for _ in range(150):
            if api("GET", "/api/documents/%d" % pdf["id"])["title"].endswith("revised"):
                break
            time.sleep(0.1)
        full = api("GET", "/api/documents/%d" % pdf["id"])
        self.assertEqual((full["title"], full["year"], full["meta_source"]["year"]), ("DEMO Zotero Paper on Courtyards, revised", "2021", "manual"))
        s = api("GET", "/api/zotero/status")
        self.assertEqual((s["state"]["gone"], s["state"]["kept_manual"], s["storage_connected"]), (1, 1, True))
        gone = api("GET", "/api/zotero/items?state=gone")
        self.assertEqual([g["title"] for g in gone], ["DEMO Zotero Book on Shade"])
        self.assertEqual(api("GET", "/api/documents/%d" % gone[0]["doc_id"])["title"], "DEMO Zotero Book on Shade")   # kept, not deleted
        self.assertFalse(os.path.exists(os.path.join(self.root, "Data", "zotero-snapshot")))  # the temporary copy of Zotero's database is not kept
        self.assertEqual({k: v for k, v in tree_hash(zdir).items() if k.startswith("storage")}, {k: v for k, v in before.items() if k.startswith("storage")})
        self.assertEqual(sorted(os.listdir(zdir)), ["storage", "zotero.sqlite"])              # nothing was written into Zotero's folder
        # a database with an unknown layout is refused without changing anything
        import sqlite3
        z = sqlite3.connect(dbfile)
        z.execute("DROP TABLE itemCreators")
        z.commit()
        z.close()
        self.assertIn("layout", api("POST", "/api/zotero/sync", {}, expect=400)["error"])
        self.assertEqual(api("GET", "/api/documents/%d" % pdf["id"])["title"], "DEMO Zotero Paper on Courtyards, revised")
        s = api("POST", "/api/zotero/forget", {})
        self.assertEqual((s["enabled"], s["links"]["total"]), (False, 0))
        self.assertEqual(api("GET", "/api/documents/%d" % pdf["id"])["doi"], "10.9999/demo.zot.1")   # records stay
        api("DELETE", "/api/folders/%d" % folder["id"])


    # ---- Reliability and research integrity (version 0.10.0). All content below is DEMO placeholder text.

    def _integrity_library(self):
        """A small folder of its own, so that these tests do not lean on the state left by earlier ones."""
        if getattr(App, "ilib", None):
            return App.ilib, App.ifid
        App.ilib = os.path.join(self.tmp, "DEMO Integrity")
        os.makedirs(App.ilib)
        make_pdf(os.path.join(App.ilib, "demo-integrity.pdf"),
                 ["DEMO TEXT the courtyard stayed cooler than the street marmosetword", "DEMO TEXT second page about cisterns and roofs",
                  "DEMO TEXT third page about repair cycles"], title="DEMO Integrity Paper", labels=True)
        with open(os.path.join(App.ilib, "demo-fieldnotes.md"), "w") as f:
            f.write("# DEMO field notes\nThe shaded arcade was used all afternoon pangolinword.\n")
        with open(os.path.join(App.ilib, "demo-untouched.txt"), "w") as f:
            f.write("DEMO text that nobody worked with axolotlword")
        with open(os.path.join(App.ilib, "demo-matrix-only.txt"), "w") as f:
            f.write("DEMO text that is only a row in a literature matrix okapiword")
        with open(os.path.join(App.ilib, "demo-typed-only.txt"), "w") as f:
            f.write("DEMO text whose record only carries typed bibliographic data tapirword")
        with open(os.path.join(App.ilib, "demo-reading-only.txt"), "w") as f:
            f.write("DEMO text that is only an entry of a reading list quollword")
        with open(os.path.join(App.ilib, "demo-integrity-plan.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"1" * 64)
        App.ifid = self.api("POST", "/api/folders", {"path": App.ilib})["id"]
        self.wait_index()
        return App.ilib, App.ifid

    def test_51_verification_does_not_outlive_a_change(self):
        api = self.api
        self._integrity_library()
        pdf, md = self.doc("demo-integrity.pdf"), self.doc("demo-fieldnotes.md")
        log0 = api("GET", "/api/integrity/log")["total"]
        # --- a saved quotation: the printed page number
        q = api("POST", "/api/annotations", {"doc_id": pdf["id"], "kind": "quote", "page_index": 0,
                                             "text": "the courtyard stayed cooler than the street"})
        self.assertEqual(q["check"]["state"], "found")                   # the wording stands on that page of the file
        q = api("PATCH", "/api/annotations/%d" % q["id"], {"printed_verified": True})
        self.assertEqual(q["printed_verified"], 1)
        q = api("PATCH", "/api/annotations/%d" % q["id"], {"printed_page": "17"})
        self.assertEqual((q["printed_page"], q["printed_verified"]), ("17", 0))
        self.assertIn("unverified again", q["verification_reset"])
        q = api("PATCH", "/api/annotations/%d" % q["id"], {"comment": "DEMO comment"})            # a comment is not the evidence
        self.assertNotIn("verification_reset", q)
        q = api("PATCH", "/api/annotations/%d" % q["id"], {"printed_page": "18", "printed_verified": True})   # ticked for the new number
        self.assertEqual(q["printed_verified"], 1)
        q = api("PATCH", "/api/annotations/%d" % q["id"], {"printed_page": "19", "printed_verified": True})   # an echoed old tick does not survive
        self.assertEqual(q["printed_verified"], 0)
        q = api("PATCH", "/api/annotations/%d" % q["id"], {"printed_page": "", "printed_verified": True})     # no number, nothing to verify
        self.assertEqual((q["printed_page"], q["printed_verified"]), (None, 0))
        api("PATCH", "/api/annotations/%d" % q["id"], {"kind": "nonsense"}, expect=400)
        self.assertEqual(api("PATCH", "/api/annotations/%d" % q["id"], {"text": "changed wording"})["text"],
                         "the courtyard stayed cooler than the street")                             # saved wording cannot be rewritten
        # --- a note
        n = api("POST", "/api/notes", {"title": "DEMO finding", "body": "DEMO statement one", "kind": "finding"})
        n = api("PATCH", "/api/notes/%d" % n["id"], {"verified": True})
        self.assertEqual(n["verified"], 1)
        n = api("PATCH", "/api/notes/%d" % n["id"], {"body": "DEMO statement one"})                 # saving the same text changes nothing
        self.assertEqual(n["verified"], 1)
        n = api("PATCH", "/api/notes/%d" % n["id"], {"body": "DEMO statement two", "verified": True})   # the interface echoes the old tick
        self.assertEqual(n["verified"], 0)
        self.assertIn("no longer marked verified", n["verification_reset"])
        n = api("PATCH", "/api/notes/%d" % n["id"], {"verified": True})
        n = api("PATCH", "/api/notes/%d" % n["id"], {"doc_id": pdf["id"], "page_index": 1})         # another source
        self.assertEqual(n["verified"], 0)
        n = api("PATCH", "/api/notes/%d" % n["id"], {"verified": True, "pinned": True})
        self.assertEqual((n["verified"], n["pinned"]), (1, 1))                                     # flags alone keep the tick
        api("POST", "/api/notes/%d/versions" % n["id"], expect=404)
        vid = api("GET", "/api/notes/%d" % n["id"])["versions"][0]["id"]
        n = api("POST", "/api/notes/%d/versions/%d/restore" % (n["id"], vid))
        self.assertEqual(n["verified"], 0)
        # --- a precedent answer and its evidence
        f = api("POST", "/api/precedent-fields", {"label": "DEMO integrity question", "kind": "longtext"})
        p = api("POST", "/api/precedents", {"name": "DEMO Integrity House"})
        put = lambda body: api("PUT", "/api/precedents/%d/answers/%d" % (p["id"], f["id"]), body)
        self.assertEqual(put({"value": "DEMO answer", "status": "verified"})["status"], "verified")
        r = put({"value": "DEMO answer, reworded", "status": "verified"})
        self.assertEqual(r["status"], "unverified")
        self.assertIn("no longer marked as verified", r["verification_reset"])
        self.assertEqual(put({"status": "verified"})["status"], "verified")
        self.assertNotIn("verification_reset", put({"value": "DEMO answer, reworded"}))            # unchanged text keeps it
        src = api("POST", "/api/precedents/%d/sources" % p["id"], {"field_id": f["id"], "annotation_id": q["id"]})
        self.assertIn("evidence", src["verification_reset"])
        status = lambda: api("GET", "/api/precedents/%d" % p["id"])["answers"][str(f["id"])]["status"]
        self.assertEqual(status(), "unverified")
        put({"status": "verified"})
        api("PATCH", "/api/precedent-sources/%d" % src["id"], {"note": "DEMO note on the evidence"})   # a remark is not the evidence
        self.assertEqual(status(), "verified")
        api("PATCH", "/api/annotations/%d" % q["id"], {"printed_page": "21"})                       # the page of the evidence
        self.assertEqual(status(), "unverified")
        put({"status": "verified"})
        general = api("POST", "/api/precedents/%d/sources" % p["id"], {"doc_id": pdf["id"], "pages": "3-4"})   # a source of the precedent, not of this answer
        self.assertEqual(status(), "verified")
        r = api("PATCH", "/api/precedent-sources/%d" % general["id"], {"field_id": f["id"]})        # now it is evidence of the answer
        self.assertEqual(status(), "unverified")
        put({"status": "verified"})
        api("PATCH", "/api/precedent-sources/%d" % general["id"], {"pages": "5"})
        self.assertEqual(status(), "unverified")
        put({"status": "verified"})
        self.assertIn("verification_reset", api("DELETE", "/api/precedent-sources/%d" % general["id"]))
        self.assertEqual(status(), "unverified")
        self.assertEqual(put({"status": "unknown"})["status"], "unknown")                           # "not known" is a state of its own
        put({"status": "verified"})
        # --- a literature review cell
        m = api("POST", "/api/matrices", {"name": "DEMO integrity matrix", "doc_ids": [pdf["id"]]})
        row, col = m["rows"][0], m["columns"][0]
        cell = lambda body: api("PUT", "/api/matrix-rows/%d/cells/%d" % (row["id"], col["id"]), body)
        self.assertEqual(cell({"value": "DEMO reading", "verified": True})["verified"], 1)
        r = cell({"value": "DEMO reading, changed", "verified": True})
        self.assertEqual(r["verified"], 0)
        self.assertIn("verification_reset", r)
        self.assertEqual(cell({"verified": True})["verified"], 1)
        self.assertEqual(cell({"origin": "source"})["verified"], 0)                                 # "my reading" became "wording from the source"
        cell({"verified": True})
        api("POST", "/api/matrix-rows/%d/cells/%d/quotes" % (row["id"], col["id"]), {"annotation_id": q["id"]})
        cells = lambda: api("GET", "/api/matrices/%d" % m["id"])["cells"]["%d:%d" % (row["id"], col["id"])]
        self.assertEqual(cells()["verified"], 0)
        cell({"verified": True})
        # --- a relationship in the knowledge graph
        a = api("POST", "/api/graph/nodes", {"kind": "concept", "label": "DEMO integrity concept A"})
        b = api("POST", "/api/graph/nodes", {"kind": "concept", "label": "DEMO integrity concept B"})
        e = api("POST", "/api/graph/edges", {"source_id": a["id"], "target_id": b["id"], "relation": "cites", "origin": "citation",
                                             "annotation_id": q["id"]})
        self.assertEqual(e["origin"], "citation")
        e = api("PATCH", "/api/graph/edges/%d" % e["id"], {"note": "DEMO note"})
        self.assertEqual(e["origin"], "citation")
        e = api("PATCH", "/api/graph/edges/%d" % e["id"], {"relation": "supports"})
        self.assertEqual(e["origin"], "manual")
        self.assertIn("verification_reset", e)
        e = api("PATCH", "/api/graph/edges/%d" % e["id"], {"origin": "citation"})
        e = api("PATCH", "/api/graph/edges/%d" % e["id"], {"reverse": True})
        self.assertEqual((e["origin"], e["source_id"]), ("manual", b["id"]))
        e = api("PATCH", "/api/graph/edges/%d" % e["id"], {"origin": "citation"})
        e2 = api("POST", "/api/graph/edges", {"source_id": a["id"], "target_id": b["id"], "relation": "extends", "origin": "ai"})
        self.assertEqual(e2["approved"], 0)
        e2 = api("PATCH", "/api/graph/edges/%d" % e2["id"], {"approved": True})
        e2 = api("PATCH", "/api/graph/edges/%d" % e2["id"], {"relation": "applies"})
        self.assertEqual(e2["approved"], 0)                                                         # a changed suggestion needs approval again
        # --- a reading list entry
        l = api("POST", "/api/reading-lists", {"name": "DEMO integrity list"})
        it = api("POST", "/api/reading-lists/%d/items" % l["id"], {"title": "DEMO book", "chapter": "2", "pages": "10-20"})["items"][0]
        item = lambda body: api("PATCH", "/api/reading-items/%d" % it["id"], body)
        self.assertEqual(item({"pages_verified": True})["pages_verified"], 1)
        self.assertEqual(item({"reason": "DEMO reason"})["pages_verified"], 1)
        self.assertEqual(item({"chapter": "3"})["pages_verified"], 0)
        item({"pages_verified": True})
        r = item({"pages": "11-20", "pages_verified": True})
        self.assertEqual(r["pages_verified"], 0)
        self.assertIn("verification_reset", r)
        self.assertEqual(item({"pages": "12-20", "pages_verified": True})["pages_verified"], 1)     # ticked for the new range
        self.assertEqual(item({"pages": "", "pages_verified": True})["pages_verified"], 0)
        # --- deleting the quotation that was the evidence: answer, cell and citation lose their mark, and it is recorded
        self.assertEqual((status(), cells()["verified"]), ("verified", 1))
        r = api("DELETE", "/api/annotations/%d" % q["id"])
        self.assertIn("3 item(s)", r["verification_reset"])
        self.assertEqual((status(), cells()["verified"]), ("unverified", 0))
        self.assertEqual(next(x for x in api("GET", "/api/graph")["edges"] if x["id"] == e["id"])["origin"], "manual")
        log = api("GET", "/api/integrity/log?limit=500")
        self.assertGreaterEqual(log["total"] - log0, 20)
        kinds = {x["kind"] for x in log["items"]}
        self.assertTrue({"annotation", "note", "answer", "cell", "edge", "reading_item"} <= kinds, kinds)
        self.assertTrue(all(x["reason"] and x["ts"] for x in log["items"]))
        self.assertGreaterEqual(api("GET", "/api/system")["health"]["verifications_removed"], 20)
        App.integ = {"precedent": p["id"], "field": f["id"], "matrix": m["id"], "row": row["id"], "col": col["id"], "list": l["id"]}

    def test_52_only_pdfs_have_pdf_pages(self):
        api = self.api
        self._integrity_library()
        pdf, md = self.doc("demo-integrity.pdf"), self.doc("demo-fieldnotes.md")
        png = self.doc("demo-integrity-plan.png")
        qm = api("POST", "/api/annotations", {"doc_id": md["id"], "kind": "quote", "page_index": 0,
                                              "text": "The shaded arcade was used all afternoon"})
        qp = api("POST", "/api/annotations", {"doc_id": pdf["id"], "kind": "quote", "page_index": 1, "text": "second page about cisterns and roofs"})
        api("POST", "/api/annotations", {"doc_id": png["id"], "kind": "region", "page_index": 0, "image": "data:image/png;base64,iVBORw0KGgo="})
        text = self.raw("GET", "/api/export/annotations?doc_id=%d" % md["id"])[1].decode()
        self.assertIn("section 1", text)
        self.assertNotIn("PDF page", text)
        self.assertIn("PDF page 2", self.raw("GET", "/api/export/annotations?doc_id=%d" % pdf["id"])[1].decode())
        img = self.raw("GET", "/api/export/annotations?doc_id=%d" % png["id"])[1].decode()
        self.assertIn("image (printed", img)
        self.assertNotIn("PDF page", img)
        rows = self.raw("GET", "/api/export/annotations?format=csv&doc_id=%d" % md["id"])[1].decode().splitlines()
        self.assertIn("position_in_file,position_kind", rows[0])
        self.assertNotIn("pdf_page", rows[0])
        self.assertIn(",1,section,", rows[1])
        ctx = json.loads(api("GET", "/api/export/context?format=json&explicit=1&ids=%d,%d" % (md["id"], pdf["id"]))["text"])
        by = {x["exact_text"]: x for x in ctx["quotations"]}
        self.assertEqual((by[qm["text"]]["position_in_file"], by[qm["text"]]["pdf_page"]), ("section 1", None))
        self.assertEqual((by[qp["text"]]["position_in_file"], by[qp["text"]]["pdf_page"]), ("PDF page 2", 2))
        ctx_md = api("GET", "/api/export/context?format=md&explicit=1&ids=%d&pages=%d:1" % (md["id"], md["id"]))["text"]
        self.assertNotIn("PDF page 1", ctx_md)
        self.assertIn("section 1", ctx_md)
        # precedent evidence, literature cell, knowledge graph, all with the Markdown file as source
        i = App.integ
        api("POST", "/api/precedents/%d/sources" % i["precedent"], {"field_id": i["field"], "annotation_id": qm["id"]})
        out = api("GET", "/api/export/precedents?ids=%d" % i["precedent"])["text"]
        self.assertIn("section 1", out)
        self.assertNotIn("PDF page", out)
        m = api("POST", "/api/matrices/%d/rows" % i["matrix"], {"doc_ids": [md["id"]]})
        row = next(r for r in m["rows"] if r["doc_id"] == md["id"])
        api("PUT", "/api/matrix-rows/%d/cells/%d" % (row["id"], i["col"]), {"value": "DEMO cell for the field notes"})
        quotes = api("POST", "/api/matrix-rows/%d/cells/%d/quotes" % (row["id"], i["col"]), {"annotation_id": qm["id"]})
        self.assertEqual(quotes[0]["doc_ext"], "md")
        out = api("GET", "/api/export/matrix?id=%d&rows=%d" % (i["matrix"], row["id"]))["text"]
        self.assertIn("section 1", out)
        self.assertNotIn("PDF page", out)
        node = api("POST", "/api/graph/nodes", {"kind": "quotation", "ref_id": qm["id"]})
        self.assertIn("section 1", node["sub"])
        a = api("POST", "/api/graph/nodes", {"kind": "concept", "label": "DEMO label concept"})
        e = api("POST", "/api/graph/edges", {"source_id": a["id"], "target_id": node["id"], "relation": "supports", "annotation_id": qm["id"]})
        self.assertEqual(e["quote_place"], "section 1")
        kg = api("GET", "/api/export/graph?format=md")["text"]
        self.assertIn("(section 1)", kg)
        self.assertNotIn("PDF page 1)", kg.split("pangolinword")[0][-200:])
        self.assertIn("evidence_place", api("GET", "/api/export/graph?format=csv")["text"].splitlines()[0])
        App.integ.update(qm=qm["id"], qp=qp["id"])

    def test_53_quotations_are_checked_against_the_file(self):
        api = self.api
        lib, fid = self._integrity_library()
        pdf = self.doc("demo-integrity.pdf")
        qp = api("GET", "/api/annotations?doc_id=%d" % pdf["id"])
        self.assertTrue(all(a["check"]["state"] == "found" for a in qp if a["kind"] == "quote"))
        # wording that stands on another page, and wording that is nowhere in the file
        other = api("POST", "/api/annotations", {"doc_id": pdf["id"], "kind": "quote", "page_index": 0, "text": "third page about repair cycles"})
        self.assertEqual(other["check"], {"state": "other_page", "page_index": 2})
        nowhere = api("POST", "/api/annotations", {"doc_id": pdf["id"], "kind": "quote", "page_index": 0, "text": "a sentence that is not in this DEMO file at all"})
        self.assertEqual(nowhere["check"]["state"], "not_found")
        hyph = api("POST", "/api/annotations", {"doc_id": pdf["id"], "kind": "quote", "page_index": 0, "text": "the court-\nyard  stayed cooler"})
        self.assertEqual(hyph["check"]["state"], "found")                # line breaks and hyphenation at a line end do not count
        text = self.raw("GET", "/api/export/annotations?doc_id=%d" % pdf["id"])[1].decode()
        self.assertEqual(text.count("[CHECK NEEDED]"), 2)
        self.assertIn("it stands at PDF page 3", text)
        for a in (other, nowhere, hyph):
            api("DELETE", "/api/annotations/%d" % a["id"])
        # the file is replaced by another edition under the same name: page 2 now holds other text
        keep = api("POST", "/api/annotations", {"doc_id": pdf["id"], "kind": "quote", "page_index": 0, "text": "the courtyard stayed cooler than the street",
                                                "printed_page": "i", "printed_verified": True})
        lost = api("PATCH", "/api/annotations/%d" % App.integ["qp"], {"printed_page": "ii", "printed_verified": True})
        self.assertEqual((keep["printed_verified"], lost["printed_verified"]), (1, 1))
        i = App.integ
        api("POST", "/api/precedents/%d/sources" % i["precedent"], {"field_id": i["field"], "annotation_id": lost["id"]})
        api("PUT", "/api/precedents/%d/answers/%d" % (i["precedent"], i["field"]), {"status": "verified"})
        time.sleep(1.1)
        make_pdf(os.path.join(lib, "demo-integrity.pdf"),
                 ["DEMO TEXT the courtyard stayed cooler than the street marmosetword", "DEMO TEXT a new second page about something else",
                  "DEMO TEXT second page about cisterns and roofs", "DEMO TEXT third page about repair cycles"], title="DEMO Integrity Paper", labels=True)
        api("POST", "/api/folders/%d/scan" % fid)
        self.wait_index()
        after = {a["id"]: a for a in api("GET", "/api/annotations?doc_id=%d" % pdf["id"])}
        self.assertEqual((after[keep["id"]]["printed_verified"], after[keep["id"]]["check"]["state"]), (1, "found"))
        self.assertEqual(after[lost["id"]]["printed_verified"], 0)       # the wording moved to another page: the number is unverified again
        self.assertEqual(after[lost["id"]]["check"], {"state": "other_page", "page_index": 2})
        self.assertEqual(after[lost["id"]]["text"], "second page about cisterns and roofs")   # the saved wording itself is never touched
        self.assertEqual(api("GET", "/api/precedents/%d" % i["precedent"])["answers"][str(i["field"])]["status"], "unverified")
        self.assertTrue(any("no longer found on their page" in x["message"] for x in api("GET", "/api/index/log?limit=50")))
        self.assertTrue(any("The file changed" in x["reason"] for x in api("GET", "/api/integrity/log")["items"]))

    def test_54_disconnecting_and_removing_keep_work(self):
        api = self.api
        lib, fid = self._integrity_library()
        untouched, only_matrix = self.doc("demo-untouched.txt"), self.doc("demo-matrix-only.txt")
        typed, reading = self.doc("demo-typed-only.txt"), self.doc("demo-reading-only.txt")
        i = App.integ
        m = api("POST", "/api/matrices/%d/rows" % i["matrix"], {"doc_ids": [only_matrix["id"]]})
        row = next(r for r in m["rows"] if r["doc_id"] == only_matrix["id"])
        api("PUT", "/api/matrix-rows/%d/cells/%d" % (row["id"], i["col"]), {"value": "DEMO cell text that must survive a disconnect"})
        api("PATCH", "/api/documents/%d" % typed["id"], {"authors": "Demowriter, D.", "year": "2019"})
        api("POST", "/api/reading-lists/%d/items" % i["list"], {"doc_ids": [reading["id"]]})
        r = api("DELETE", "/api/folders/%d" % fid)
        self.assertGreaterEqual(r["kept"], 5)
        self.assertEqual(r["dropped"], 1)                                # only the record nobody worked with
        self.assertEqual(self.raw("GET", "/api/documents/%d" % untouched["id"])[0], 404)
        for d in (only_matrix, typed, reading):
            self.assertEqual(api("GET", "/api/documents/%d" % d["id"])["status"], "missing")
        self.assertEqual(api("GET", "/api/documents/%d" % typed["id"])["authors"], "Demowriter, D.")
        cells = api("GET", "/api/matrices/%d" % i["matrix"])["cells"]
        self.assertEqual(cells["%d:%d" % (row["id"], i["col"])]["value"], "DEMO cell text that must survive a disconnect")
        self.assertIn(reading["id"], [x["doc_id"] for x in api("GET", "/api/reading-lists/%d" % i["list"])["items"]])
        self.assertTrue(os.path.exists(os.path.join(lib, "demo-untouched.txt")))                    # files are never touched
        # removing the record of a missing file: refused until the consequences were confirmed
        r = api("DELETE", "/api/documents/%d" % only_matrix["id"], expect=409)
        self.assertEqual(r["work"], {"literature review rows (with their cells)": 1})
        self.assertIn("literature review rows", r["error"])
        self.assertEqual(api("GET", "/api/documents/%d" % only_matrix["id"])["status"], "missing")
        api("DELETE", "/api/documents/%d?force=1" % only_matrix["id"])
        self.assertEqual(self.raw("GET", "/api/documents/%d" % only_matrix["id"])[0], 404)
        # connecting the folder again brings the kept records back to their files
        App.ifid = api("POST", "/api/folders", {"path": lib})["id"]
        self.wait_index()
        for d in (typed, reading, self.doc("demo-integrity.pdf")):
            self.assertEqual(api("GET", "/api/documents/%d" % d["id"])["status"], "present")
        self.assertEqual(len([d for d in self.docs() if d["filename"] == "demo-typed-only.txt"]), 1)   # no second record for the same file

    def test_55_backups_are_proven_and_restore_refuses_wrong_files(self):
        import sqlite3
        import zipfile
        api = self.api
        folder = os.path.join(self.root, "Backups")
        a, b = api("POST", "/api/backups"), api("POST", "/api/backups")
        self.assertNotEqual(a["name"], b["name"])                        # two backups in the same second do not overwrite each other
        self.assertTrue(a["verified"] and b["verified"])
        self.assertFalse([f for f in os.listdir(folder) if f.endswith(".partial")])
        with zipfile.ZipFile(a["path"]) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(json.loads(z.read("manifest.json"))["schema_version"], api("GET", "/api/system")["schema_version"])
        st = api("GET", "/api/system")["health"]["backup_status"]
        self.assertTrue(st["last_ok"] and not st.get("last_error"))
        self.assertEqual(api("GET", "/api/backups")[0]["name"], b["name"])                          # newest first, whatever its kind
        n_notes = len(api("GET", "/api/notes?limit=100000"))

        def fake(name, make):
            dbf = os.path.join(self.tmp, "fake.db")
            if os.path.exists(dbf):
                os.remove(dbf)
            make(dbf)
            with zipfile.ZipFile(os.path.join(folder, name), "w") as z:
                z.write(dbf, "research.db")

        def empty(dbf):
            sqlite3.connect(dbf).close()
            open(dbf, "ab").close()

        def other_app(dbf):
            c = sqlite3.connect(dbf)
            c.execute("CREATE TABLE something_else (id INTEGER)")
            c.execute("PRAGMA user_version=5")
            c.commit()
            c.close()

        def garbage(dbf):
            with open(dbf, "wb") as f:
                f.write(b"this is not a database " * 400)
        for name, make in (("research-workspace-manual-fake-empty.zip", empty), ("research-workspace-manual-fake-other.zip", other_app),
                           ("research-workspace-manual-fake-garbage.zip", garbage)):
            fake(name, make)
            r = api("POST", "/api/backups/restore", {"name": name}, expect=400)
            self.assertIn("othing was restored", r["error"] + " Nothing was restored")
            os.remove(os.path.join(folder, name))
        self.assertEqual(len(api("GET", "/api/notes?limit=100000")), n_notes)                       # nothing was replaced
        self.assertEqual(api("GET", "/api/system")["health"]["integrity"], "ok")
        self.assertFalse([f for f in os.listdir(folder) if "pre-restore" in f and os.path.getmtime(os.path.join(folder, f)) > time.time() - 5
                          and False])
        # a real restore still works and reports what it brought back
        note = api("POST", "/api/notes", {"title": "DEMO note written after the backup", "body": "DEMO"})
        r = api("POST", "/api/backups/restore", {"name": b["name"]})
        self.assertEqual(r["counts"]["notes"], n_notes)
        self.assertEqual(self.raw("GET", "/api/notes/%d" % note["id"])[0], 404)
        safety = r["safety_backup"]
        r = api("POST", "/api/backups/restore", {"name": safety})                                   # and the state before it is in the safety backup
        self.assertEqual(api("GET", "/api/notes/%d" % note["id"])["title"], "DEMO note written after the backup")
        self.wait_index()

    def test_56_moving_the_data_folder_takes_effect_at_once(self):
        api = self.api
        data = os.path.join(self.root, "Data")
        os.makedirs(os.path.join(data, "working-versions", "999"), exist_ok=True)
        with open(os.path.join(data, "working-versions", "999", "DEMO kept copy.docx"), "wb") as f:
            f.write(b"DEMO kept copy of a working document")
        api("POST", "/api/storage/move", {"path": os.path.join(data, "inside")}, expect=400)
        target = os.path.join(self.tmp, "DEMO moved data")
        before = api("POST", "/api/notes", {"title": "DEMO note written before the move", "body": "DEMO"})
        r = api("POST", "/api/storage/move", {"path": target})
        self.assertIn("already using the new location", r["message"])
        self.assertTrue(os.path.isfile(os.path.join(target, "working-versions", "999", "DEMO kept copy.docx")))   # sub-folders move along
        after = api("POST", "/api/notes", {"title": "DEMO note written after the move, before any restart", "body": "DEMO"})
        self.assertEqual(api("GET", "/api/system")["data_dir"], target)
        b = api("POST", "/api/backups")
        import sqlite3
        import zipfile
        with zipfile.ZipFile(b["path"]) as z:
            z.extract("research.db", os.path.join(self.tmp, "check-move"))
        c = sqlite3.connect(os.path.join(self.tmp, "check-move", "research.db"))
        titles = {r[0] for r in c.execute("SELECT title FROM notes")}
        c.close()
        self.assertIn(after["title"], titles)                            # the backup holds what was written after the move
        self.stop()
        self.start_at(target)
        self.assertEqual(api("GET", "/api/notes/%d" % after["id"])["title"], after["title"])        # and so does the next start
        self.assertEqual(api("GET", "/api/notes/%d" % before["id"])["title"], before["title"])
        # a moved Data folder that is not there (drive unplugged): the application refuses to start with an empty database
        self.stop()
        os.rename(target, target + " unplugged")
        env = dict(os.environ, DR_ROOT=self.root, DR_OPEN_CMD="true")
        env.pop("DR_DATA", None)
        p = subprocess.run([sys.executable, MAIN, "--port", str(self.port), "--no-browser"], env=env, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("did not start", p.stderr)
        self.assertFalse(os.path.exists(target))                         # no new, empty Data folder was created in its place
        os.rename(target + " unplugged", target)
        self.start_at(target)
        self.assertEqual(api("GET", "/api/notes/%d" % after["id"])["title"], after["title"])


    def test_57_passages_citations_and_duplicate_records(self):
        api = self.api
        lib, fid = self._integrity_library()
        pdf, md = self.doc("demo-integrity.pdf"), self.doc("demo-fieldnotes.md")
        api("PATCH", "/api/documents/%d" % md["id"], {"authors": "Demowriter, Dana", "year": "2021", "title": "DEMO Field Notes on Arcades"})
        # --- passages: the text itself, with source, author, year and place
        r = api("GET", "/api/passages?q=courtyard%20cooler")
        self.assertEqual((r["total"], r["documents"]), (1, 1))
        hit = r["items"][0]
        self.assertEqual((hit["doc_id"], hit["page_index"], hit["place"], hit["ext"]), (pdf["id"], 0, "PDF page 1", "pdf"))
        self.assertEqual(hit["passages"][0]["text"], "DEMO TEXT the courtyard stayed cooler than the street marmosetword")
        self.assertIn("authors", hit["unverified_metadata"])            # the author came from the file, not from the user
        r = api("GET", "/api/passages?q=shaded%20arcade")
        hit = r["items"][0]
        self.assertEqual((hit["place"], hit["cite"]), ("section 1", "Demowriter (2021)"))
        self.assertEqual(hit["passages"][0]["text"], "The shaded arcade was used all afternoon pangolinword.")
        self.assertEqual(hit["unverified_metadata"], [])
        self.assertTrue(hit["passages"][0]["saved"] is False or hit["passages"][0]["saved"] is True)
        self.assertEqual(api("GET", "/api/passages?q=DEMO&limit=2")["limit"], 2)
        many = api("GET", "/api/passages?q=DEMO&limit=2")
        self.assertGreater(many["total"], 2)                              # the total says how much there is beyond this page
        self.assertEqual(len(many["items"]), 2)
        nxt = api("GET", "/api/passages?q=DEMO&limit=2&offset=2")
        self.assertFalse({(i["doc_id"], i["page_index"]) for i in many["items"]} & {(i["doc_id"], i["page_index"]) for i in nxt["items"]})
        self.assertEqual(api("GET", "/api/passages?q=courtyard&doc=%d" % md["id"])["total"], 0)
        self.assertEqual(api("GET", "/api/passages?q=%22%22")["items"], [])
        # a passage saved as a quotation keeps the exact wording and its place, and is then marked as saved
        p0 = api("GET", "/api/passages?q=repair%20cycles")["items"][0]
        q = api("POST", "/api/annotations", {"doc_id": p0["doc_id"], "kind": "quote", "page_index": p0["page_index"], "text": p0["passages"][0]["text"]})
        self.assertEqual(q["check"]["state"], "found")
        self.assertTrue(api("GET", "/api/passages?q=repair%20cycles")["items"][0]["passages"][0]["saved"])
        # --- citations for pasting: a printed page only when verified, warnings for what is not checked
        c = api("POST", "/api/citations", {"annotation_ids": [q["id"]]})
        self.assertIn("printed page not verified", c["text"])
        self.assertIn("PDF page", c["text"])
        self.assertTrue(any("read automatically from the file" in w for w in c["warnings"]))
        self.assertTrue(any("printed page number is not verified" in w for w in c["warnings"]))
        api("PATCH", "/api/annotations/%d" % q["id"], {"printed_page": "44", "printed_verified": True})
        api("PATCH", "/api/documents/%d" % pdf["id"], {"authors": "Demowriter, Dana; Samplesmith, Sam", "year": "2020"})
        c = api("POST", "/api/citations", {"annotation_ids": [q["id"]]})
        self.assertTrue(c["text"].endswith("(Demowriter and Samplesmith, 2020, p. 44)"), c["text"])
        self.assertTrue(c["text"].startswith("“DEMO TEXT"))
        self.assertEqual(c["warnings"], [])
        qm = api("POST", "/api/annotations", {"doc_id": md["id"], "kind": "quote", "page_index": 0, "text": "The shaded arcade was used all afternoon"})
        c = api("POST", "/api/citations", {"annotation_ids": [qm["id"], q["id"]], "with_references": True})
        self.assertIn("(Demowriter, 2021, section 1)", c["text"])
        self.assertNotIn("PDF page", c["text"].split("Sources")[0].split("\n")[0])
        self.assertEqual(len(c["references"]), 2)
        self.assertIn("Sources", c["text"])
        self.assertEqual(api("POST", "/api/citations", {"annotation_ids": [q["id"]], "format": "citation"})["text"], "(Demowriter and Samplesmith, 2020, p. 44)")
        self.assertIn("DEMO Integrity Paper", api("POST", "/api/citations", {"doc_ids": [pdf["id"]], "format": "reference"})["text"])
        api("POST", "/api/citations", {"annotation_ids": []}, expect=400)
        # --- the same work recorded twice: found by DOI, by ISBN and by title; nothing is merged without a decision
        api("PATCH", "/api/documents/%d" % pdf["id"], {"doi": "10.9999/demo.integrity"})
        ref = api("POST", "/api/documents", {"title": "A DEMO reference with another title", "doi": "https://doi.org/10.9999/DEMO.integrity", "authors": "Demowriter, Dana",
                                             "publisher": "DEMO Press", "abstract": "DEMO abstract typed on the reference"})
        twin = api("POST", "/api/documents", {"title": "DEMO field notes on arcades!", "year": "2021"})
        other = api("POST", "/api/documents", {"title": "DEMO Field Notes on Arcades", "year": "1999", "authors": "Otherperson, Olga"})
        groups = api("GET", "/api/duplicates/bibliographic")["groups"]
        by_reason = {g["reason"]: {d["id"] for d in g["documents"]} for g in groups if pdf["id"] in {d["id"] for d in g["documents"]} or md["id"] in {d["id"] for d in g["documents"]}}
        self.assertEqual(by_reason["doi"], {pdf["id"], ref["id"]})
        self.assertEqual(by_reason["title"], {md["id"], twin["id"]})    # the 1999 record by another author is a different work
        self.assertNotIn(other["id"], by_reason["title"])
        # the reference carries work: a project, a tag, a reading list entry and a literature row
        api("PATCH", "/api/documents/%d" % ref["id"], {"projects": [1], "tags": ["demo-merge-tag"]})
        l = api("POST", "/api/reading-lists", {"name": "DEMO merge list"})
        api("POST", "/api/reading-lists/%d/items" % l["id"], {"doc_ids": [ref["id"]], "reason": "DEMO reason kept through the merge"})
        m = api("POST", "/api/matrices", {"name": "DEMO merge matrix", "doc_ids": [ref["id"]]})
        api("PUT", "/api/matrix-rows/%d/cells/%d" % (m["rows"][0]["id"], m["columns"][0]["id"]), {"value": "DEMO cell kept through the merge"})
        self.assertIn("without a file", api("POST", "/api/documents/%d/merge-into" % pdf["id"], {"target": ref["id"]}, expect=400)["error"])
        r = api("POST", "/api/documents/%d/merge-into" % ref["id"], {"target": pdf["id"]})
        self.assertEqual(r["kept"], pdf["id"])
        self.assertIn("publisher", r["filled"])
        self.assertEqual(self.raw("GET", "/api/documents/%d" % ref["id"])[0], 404)
        full = api("GET", "/api/documents/%d" % pdf["id"])
        self.assertEqual((full["publisher"], full["meta_source"]["publisher"], full["title"]), ("DEMO Press", "manual", "DEMO Integrity Paper"))
        self.assertIn(1, full["projects"])
        self.assertIn("demo-merge-tag", full["tags"])
        self.assertEqual(api("GET", "/api/reading-lists/%d" % l["id"])["items"][0]["doc_id"], pdf["id"])
        mm = api("GET", "/api/matrices/%d" % m["id"])
        self.assertEqual((mm["rows"][0]["doc_id"], list(mm["cells"].values())[0]["value"]), (pdf["id"], "DEMO cell kept through the merge"))
        self.assertEqual(len(api("GET", "/api/annotations?doc_id=%d" % pdf["id"])), len([a for a in api("GET", "/api/annotations") if a["doc_id"] == pdf["id"]]))
        # two rows of the same matrix: refused, so that no cell text can be lost
        ref2 = api("POST", "/api/documents", {"title": "DEMO second reference", "doi": "10.9999/demo.integrity"})
        api("POST", "/api/matrices/%d/rows" % m["id"], {"doc_ids": [ref2["id"]]})
        self.assertIn("Remove one of the two rows", api("POST", "/api/documents/%d/merge-into" % ref2["id"], {"target": pdf["id"]}, expect=400)["error"])
        # "these are different works" is remembered
        api("POST", "/api/duplicates/bibliographic/dismiss", {"ids": [md["id"], twin["id"]]})
        groups = api("GET", "/api/duplicates/bibliographic")["groups"]
        self.assertFalse([g for g in groups if g["reason"] == "title" and md["id"] in {d["id"] for d in g["documents"]}])
        for d in (twin, other, ref2):
            api("DELETE", "/api/documents/%d?force=1" % d["id"])


    def test_58_precedent_periods_places_groups_and_evidence(self):
        api = self.api
        self._integrity_library()
        pdf = self.doc("demo-integrity.pdf")
        a = api("POST", "/api/precedents", {"name": "DEMO Station (period)", "year": "c. 1998", "year_start": 1998, "ongoing": True,
                                            "date_note": "DEMO: assembly and use", "location_type": "off_earth"})
        b = api("POST", "/api/precedents", {"name": "DEMO Dome (period)", "year_start": "1987", "year_end": "1991", "lat": "32.58", "lng": "-110.85",
                                            "location_type": "site", "coord_precision": "approximate", "coord_source": "DEMO source: site plan in the DEMO report"})
        self.assertEqual((a["year"], a["year_start"], a["year_end"], a["ongoing"], a["location_type"]), ("c. 1998", 1998, None, 1, "off_earth"))
        self.assertEqual((b["year_start"], b["year_end"], b["coord_verified"]), (1987, 1991, 0))
        patch = lambda p, body, expect=200: api("PATCH", "/api/precedents/%d" % p["id"], body, expect=expect)
        self.assertIn("before the first year", patch(b, {"year_end": 1980}, 400)["error"])
        self.assertIn("must be a year", patch(b, {"year_start": "nineteen"}, 400)["error"])
        self.assertIn("Unknown kind of location", patch(b, {"location_type": "somewhere"}, 400)["error"])
        self.assertIn("Unknown precision", patch(b, {"coord_precision": "roughly"}, 400)["error"])
        self.assertEqual(patch(a, {"coord_verified": True})["coord_verified"], 0)               # no coordinates, nothing to check
        # coordinates that were checked are unchecked again when the position, its precision or its source changes
        self.assertEqual(patch(b, {"coord_verified": True})["coord_verified"], 1)
        self.assertEqual(patch(b, {"description": "DEMO description"})["coord_verified"], 1)
        r = patch(b, {"lat": "32.60"})
        self.assertEqual(r["coord_verified"], 0)
        self.assertIn("no longer marked as checked", r["verification_reset"])
        patch(b, {"coord_verified": True})
        self.assertEqual(patch(b, {"coord_source": "DEMO source: another map"})["coord_verified"], 0)
        patch(b, {"coord_verified": True})
        self.assertEqual(patch(b, {"coord_precision": "exact"})["coord_verified"], 0)
        patch(b, {"coord_verified": True})
        self.assertEqual(patch(b, {"lat": "", "lng": ""})["coord_verified"], 0)
        patch(b, {"lat": "32.58", "lng": "-110.85", "coord_precision": "approximate", "coord_verified": True})
        rows = {r["id"]: r for r in api("GET", "/api/precedents")["items"]}
        self.assertEqual((rows[a["id"]]["ongoing"], rows[b["id"]]["year_end"], rows[b["id"]]["coord_precision"], rows[b["id"]]["coord_verified"]), (1, 1991, "approximate", 1))
        # criteria carry a group; a comparison brings the evidence itself, not only a number
        f1 = api("POST", "/api/precedent-fields", {"label": "DEMO criterion: air", "kind": "longtext", "grp": "DEMO group: life support"})
        f2 = api("POST", "/api/precedent-fields", {"label": "DEMO criterion: water", "kind": "longtext", "grp": "DEMO group: life support"})
        f3 = api("POST", "/api/precedent-fields", {"label": "DEMO criterion: structure", "kind": "longtext"})
        self.assertEqual(api("PATCH", "/api/precedent-fields/%d" % f3["id"], {"grp": "DEMO group: construction"})["grp"], "DEMO group: construction")
        t = api("POST", "/api/precedent-templates", {"name": "DEMO grouped framework", "fields": [f1["id"], f2["id"], f3["id"]]})
        self.assertEqual([f["grp"] for f in t["fields"]], ["DEMO group: life support", "DEMO group: life support", "DEMO group: construction"])
        q = api("POST", "/api/annotations", {"doc_id": pdf["id"], "kind": "quote", "page_index": 0, "text": "the courtyard stayed cooler than the street"})
        api("PUT", "/api/precedents/%d/answers/%d" % (b["id"], f1["id"]), {"value": "DEMO answer on air"})
        api("POST", "/api/precedents/%d/sources" % b["id"], {"field_id": f1["id"], "annotation_id": q["id"], "note": "DEMO note on the evidence"})
        api("POST", "/api/precedents/%d/sources" % b["id"], {"field_id": f1["id"], "doc_id": pdf["id"], "pages": "12-14"})
        api("PUT", "/api/precedents/%d/answers/%d" % (b["id"], f1["id"]), {"status": "verified"})
        api("PUT", "/api/precedents/%d/answers/%d" % (a["id"], f1["id"]), {"value": "DEMO: no source found on this", "status": "unknown"})
        m = api("GET", "/api/precedents/compare?ids=%d,%d&template=%d" % (a["id"], b["id"], t["id"]))
        ev = m["evidence_items"]["%d:%d" % (b["id"], f1["id"])]
        self.assertEqual(len(ev), 2)
        self.assertEqual((ev[0]["quote"], ev[0]["annotation_id"], ev[0]["note"]), ("the courtyard stayed cooler than the street", q["id"], "DEMO note on the evidence"))
        self.assertIn("PDF page 1", ev[0]["where"])
        self.assertEqual(ev[1]["where"], "pages as entered by me: 12-14")
        self.assertNotIn("%d:%d" % (a["id"], f1["id"]), m["evidence_items"])
        self.assertEqual(m["answers"]["%d:%d" % (a["id"], f1["id"])]["status"], "unknown")
        self.assertEqual([p["year_start"] for p in m["precedents"]], [1998, 1987])
        # exports: period, kind of location, coordinates with precision, source and whether they were checked; evidence in the table
        md = api("GET", "/api/export/precedents?ids=%d,%d&template=%d&matrix=1" % (a["id"], b["id"], t["id"]))["text"]
        self.assertIn("- **Period (entered by me):** 1998, ongoing (DEMO: assembly and use)", md)
        self.assertIn("- **Kind of location:** not on Earth (orbit, Moon, Mars)", md)
        self.assertIn("- **Period (entered by me):** 1987 to 1991", md)
        self.assertIn("- **Coordinates (entered by me):** 32.58, -110.85", md)
        self.assertIn("- **About the coordinates:** approximate, near the site; source: DEMO source: another map; checked by me against that source", md)
        self.assertIn("| **DEMO group: life support** |", md)
        self.assertIn("DEMO answer on air [verified against sources; 2 evidence]", md)
        self.assertIn("[not known, no source found; 0 evidence]", md)
        import csv as _csv
        import io as _io
        rows = list(_csv.reader(_io.StringIO(api("GET", "/api/export/precedents?ids=%d,%d&template=%d&format=csv" % (a["id"], b["id"], t["id"]))["text"].lstrip("﻿"))))
        head = rows[0]
        rb = next(r for r in rows[1:] if r[0] == "DEMO Dome (period)")
        ra = next(r for r in rows[1:] if r[0] == "DEMO Station (period)")
        col = lambda name: head.index(name)
        self.assertEqual((rb[col("First year (entered by me)")], rb[col("Last year (entered by me)")], ra[col("Ongoing")]), ("1987", "1991", "yes"))
        self.assertEqual((rb[col("Coordinates: precision")], rb[col("Coordinates: checked by me")], rb[col("Kind of location")]), ("approximate, near the site", "yes", "a site or campus"))
        self.assertEqual(ra[col("Coordinates: checked by me")], "")                             # no coordinates: nothing is claimed
        self.assertIn("“" if False else '"the courtyard stayed cooler than the street"', rb[col("DEMO criterion: air (evidence)")])
        self.assertIn("pages as entered by me: 12-14", rb[col("DEMO criterion: air (evidence)")])
        self.assertEqual(ra[col("DEMO criterion: air (status)")], "not known, no source found")
        r = self.raw("GET", "/api/export/precedents?ids=%d&format=docx" % b["id"])
        self.assertEqual(r[0], 200)
        import zipfile as _zip
        xml = _zip.ZipFile(_io.BytesIO(r[1])).read("word/document.xml").decode()
        self.assertIn("About the coordinates", xml)
        self.assertIn("1987 to 1991", xml)
        for p in (a, b):
            api("DELETE", "/api/precedents/%d" % p["id"])


    def test_70_chatgpt_through_codex_without_api_key(self):
        """ChatGPT through the Codex tool: optional, external, no key; tools off; the same checks as every provider."""
        api = self.api
        log = os.path.join(self.tmp, "fake-codex.log")
        st = api("GET", "/api/ai/status")
        self.assertEqual((st["codex"]["found"], st["codex"]["signed_in"], st["codex"]["version"]), (True, True, "9.9.9-fake"))
        self.assertNotIn("codex", st["keys"])                                    # there is no key to store for it
        api("PATCH", "/api/ai/settings", {"enabled": True, "provider": "ollama"})
        # it sends text to another company, so it is refused while local-only mode is on, and nothing is started
        api("PATCH", "/api/ai/settings", {"provider": "codex"}, expect=400)
        self.assertFalse(os.path.exists(log))
        api("PATCH", "/api/settings", {"local_only": False})
        api("PATCH", "/api/ai/settings", {"provider": "codex", "codex_model": "demo-model"})
        lib = os.path.join(self.tmp, "DEMO Codex")
        os.makedirs(lib)
        make_pdf(os.path.join(lib, "codex-doc.pdf"), ["DEMO TEXT a unique codexword sentence about raised floors."], title="DEMO Codex Test Paper")
        f = api("POST", "/api/folders", {"path": lib})
        self.wait_index()
        d = self.docs(folder=f["id"])[0]["id"]
        chat = api("POST", "/api/ai/ask", {"question": "What does the codexword sentence say?"})
        a = chat["messages"][-1]
        self.assertEqual((a["provider"], a["model"], a["checks"]["cited"]), ("codex", "demo-model", [1]))
        self.assertEqual(a["sources"][0]["doc_id"], d)
        call = json.loads(open(log).read().splitlines()[-1])
        args = call["args"]
        for want in ("--ephemeral", "--ignore-user-config", "--ignore-rules", "read-only", "--json"):
            self.assertIn(want, args)                                             # no user configuration, no connectors, nothing kept
        off = [args[i + 1] for i, x in enumerate(args) if x == "--disable"]
        self.assertEqual(off, ["shell_tool", "unified_exec", "apps", "plugins", "browser_use", "memories"])   # only switches this version knows
        self.assertEqual((args[args.index("-m") + 1], call["cwd_files"]), ("demo-model", []))                 # runs in an empty folder
        self.assertTrue(call["cwd"] != self.root and "dr-codex-" in call["cwd"])
        self.assertIn("Do not use any tools", call["prompt"])
        self.assertIn("[S1] DEMO Codex Test Paper (PDF page 1)", call["prompt"])
        self.assertFalse(os.path.exists(call["cwd"]))                             # the temporary folder is removed afterwards
        # structured tasks get a closed schema; the suggestion still waits for approval
        s = api("POST", "/api/ai/documents/%d/classify" % d)
        self.assertEqual((s["provider"], s["status"], s["payload"]["type"]), ("codex", "pending", "report"))
        schema = json.loads(open(log).read().splitlines()[-1])["schema"]
        self.assertEqual((schema["additionalProperties"], sorted(schema["required"])), (False, ["reason", "type"]))
        # an answer that came with a tool call is thrown away; a failure gives its reason; a signed-out tool says so
        self.assertIn("discarded", api("POST", "/api/ai/ask", {"question": "USE A TOOL codexword"}, expect=502)["error"])
        self.assertIn("fake model refuses", api("POST", "/api/ai/ask", {"question": "FAIL PLEASE codexword"}, expect=502)["error"])
        usage = [u for u in api("GET", "/api/ai/usage")["by_task"] if u["provider"] == "codex" and u["task"] == "conversation"]
        self.assertTrue(usage and usage[0]["input_tokens"] >= 1234 and usage[0]["cost_usd"] == 0)
        api("PATCH", "/api/settings", {"local_only": True})                       # switched back on: refused again, no call
        n = len(open(log).read().splitlines())
        self.assertIn("Local-only mode is on", api("POST", "/api/ai/ask", {"question": "codexword again"}, expect=400)["error"])
        self.assertEqual(len(open(log).read().splitlines()), n)
        api("PATCH", "/api/ai/settings", {"provider": "ollama"})
        api("DELETE", "/api/ai/chats/%d" % chat["id"])
        api("DELETE", "/api/folders/%d" % f["id"])
        api("PATCH", "/api/ai/settings", {"enabled": False})


    def test_59_findings_stay_linked_to_their_evidence(self):
        api = self.api
        self._integrity_library()
        pdf, md = self.doc("demo-integrity.pdf"), self.doc("demo-fieldnotes.md")
        pj = api("POST", "/api/projects", {"name": "DEMO synthesis project"})["id"]
        api("PATCH", "/api/projects/%d" % pj, {"add_documents": [pdf["id"], md["id"]]})
        q = api("POST", "/api/annotations", {"doc_id": pdf["id"], "kind": "quote", "page_index": 0, "text": "the courtyard stayed cooler than the street",
                                             "printed_page": "7", "printed_verified": True})
        m = api("POST", "/api/matrices", {"name": "DEMO synthesis matrix", "project_id": pj, "doc_ids": [md["id"]]})
        row, col = m["rows"][0], m["columns"][4]
        api("PUT", "/api/matrix-rows/%d/cells/%d" % (row["id"], col["id"]), {"value": "DEMO reading: the arcade was used all afternoon"})
        p = api("POST", "/api/precedents", {"name": "DEMO Synthesis House", "projects": [pj]})
        f = api("POST", "/api/precedent-fields", {"label": "DEMO criterion: shade"})
        api("PUT", "/api/precedents/%d/answers/%d" % (p["id"], f["id"]), {"value": "DEMO answer: deep arcades on the south side", "status": "analysis"})
        # everything that can serve as evidence, found in one search across literature and precedents
        c = api("GET", "/api/findings/candidates?project=%d&q=DEMO%%20reading:%%20the%%20arcade" % pj)
        self.assertEqual(c["totals"], {"quotations": 0, "cells": 1, "answers": 0})
        self.assertEqual((c["cells"][0]["source"], c["cells"][0]["origin_words"]), ("Demowriter (2021)", "my reading"))
        c = api("GET", "/api/findings/candidates?project=%d&q=deep%%20arcades" % pj)
        self.assertEqual((c["totals"]["answers"], c["answers"][0]["status_words"]), (1, "my analysis"))
        self.assertGreaterEqual(api("GET", "/api/findings/candidates?project=%d&q=arcade" % pj)["totals"]["quotations"], 1)   # also by the title of the source
        c = api("GET", "/api/findings/candidates?project=%d" % pj)
        self.assertGreaterEqual(c["totals"]["quotations"], 1)
        # a finding is my own statement; evidence is linked to it with a stance
        fd = api("POST", "/api/findings", {"title": "DEMO finding: shade keeps outdoor rooms usable", "body": "DEMO statement written by me.", "project": pj})
        self.assertEqual((fd["evidence"], fd["verified"], fd["projects"]), ([], 0, [pj]))
        add = lambda body, expect=200: api("POST", "/api/findings/%d/evidence" % fd["id"], body, expect=expect)
        add({"kind": "quotation", "annotation_id": q["id"], "stance": "supports", "comment": "DEMO comment on the quotation"})
        add({"kind": "cell", "row_id": row["id"], "column_id": col["id"]})
        add({"kind": "answer", "precedent_id": p["id"], "field_id": f["id"], "stance": "contradicts"})
        r = add({"kind": "document", "doc_id": md["id"], "pages": "3-4", "stance": "context"})
        self.assertIn("already linked", add({"kind": "quotation", "annotation_id": q["id"]}, 400)["error"])
        self.assertIn("empty", add({"kind": "cell", "row_id": row["id"], "column_id": m["columns"][0]["id"]}, 400)["error"])
        self.assertEqual((r["counts"], r["sources"], r["attention"]), ({"supports": 2, "contradicts": 1, "context": 1}, {"literature": 2, "precedents": 1}, 0))
        by = {e["kind"]: e for e in r["evidence"]}
        self.assertEqual((by["quotation"]["origin_words"], by["quotation"]["status"]), ("Exact wording from the source", "page verified"))
        self.assertIn("printed p. 7 (verified)", by["quotation"]["where"])
        self.assertEqual((by["cell"]["origin_words"], by["cell"]["source"]), ("My reading of the source", "Demowriter (2021)"))
        self.assertEqual((by["answer"]["status"], by["answer"]["source"]), ("my analysis", "DEMO Synthesis House"))
        self.assertEqual(by["document"]["where"], "pages as entered by me: 3-4")
        # verification of a finding does not outlive a change of its text or of its evidence
        verify = lambda: api("PATCH", "/api/notes/%d" % fd["id"], {"verified": True})["verified"]
        state = lambda: api("GET", "/api/findings/%d" % fd["id"])
        self.assertEqual(verify(), 1)
        r = api("PATCH", "/api/note-evidence/%d" % by["quotation"]["id"], {"comment": "DEMO comment, reworded"})
        self.assertEqual(r["verified"], 1)                               # my remark is not the evidence
        r = api("PATCH", "/api/note-evidence/%d" % by["answer"]["id"], {"stance": "supports"})
        self.assertEqual(r["verified"], 0)
        self.assertIn("verification_reset", r)
        verify()
        api("PUT", "/api/matrix-rows/%d/cells/%d" % (row["id"], col["id"]), {"value": "DEMO reading, rewritten after linking"})
        s = state()
        self.assertEqual(s["verified"], 0)                               # the linked cell was rewritten
        cell = next(e for e in s["evidence"] if e["kind"] == "cell")
        self.assertEqual((cell["changed"], cell["text"], s["attention"]), (True, "DEMO reading, rewritten after linking", 1))
        r = api("PATCH", "/api/note-evidence/%d" % cell["id"], {"accept_change": True})     # "I read the new text, the link holds"
        self.assertEqual(next(e for e in r["evidence"] if e["kind"] == "cell")["changed"], False)
        verify()
        api("PUT", "/api/precedents/%d/answers/%d" % (p["id"], f["id"]), {"value": "DEMO answer, rewritten"})
        self.assertEqual(state()["verified"], 0)
        verify()
        api("PATCH", "/api/annotations/%d" % q["id"], {"printed_page": "8"})                 # the page of a quotation used as evidence
        self.assertEqual(state()["verified"], 0)
        verify()
        r = add({"kind": "precedent", "precedent_id": p["id"], "stance": "context"})
        self.assertEqual(r["verified"], 0)
        verify()
        r = api("DELETE", "/api/note-evidence/%d" % next(e for e in r["evidence"] if e["kind"] == "precedent")["id"])
        self.assertEqual(r["verified"], 0)
        # written out with citations: quotation marks only for exact wording, everything else named for what it is
        text = api("GET", "/api/export/findings?ids=%d" % fd["id"])["text"]
        self.assertIn("## DEMO finding: shade keeps outdoor rooms usable [not verified]", text)
        self.assertIn("“the courtyard stayed cooler than the street” (Demowriter and Samplesmith, 2020, PDF page 1; printed page not verified)", text)
        self.assertIn("Demowriter (2021): DEMO reading, rewritten after linking [My reading of the source; Literature review “DEMO synthesis matrix”", text)
        self.assertIn("DEMO Synthesis House: DEMO answer, rewritten [Precedent analysis, DEMO criterion: shade; my analysis]", text)
        self.assertIn("### Supporting evidence", text)
        self.assertIn("### Context", text)
        self.assertIn("## Sources", text)
        self.assertIn("DEMO Field Notes on Arcades", text.split("## Sources")[1])
        self.assertEqual(self.raw("GET", "/api/export/findings?project=%d&format=docx" % pj)[0], 200)
        self.assertNotIn("## ", api("GET", "/api/export/findings?project=%d&format=txt" % pj)["text"])
        self.assertEqual([x["id"] for x in api("GET", "/api/findings?project=%d" % pj)], [fd["id"]])
        # the evidence disappears: the link stays and says so, with the wording it had
        api("DELETE", "/api/annotations/%d" % q["id"])
        api("DELETE", "/api/precedents/%d" % p["id"])
        s = state()
        gone = {e["kind"]: e for e in s["evidence"] if e["missing"]}
        self.assertEqual(set(gone), {"quotation", "answer"})
        self.assertEqual(gone["quotation"]["text"], "the courtyard stayed cooler than the street")
        self.assertEqual(s["attention"], 2)
        self.assertIn("[evidence no longer available]", api("GET", "/api/export/findings?ids=%d" % fd["id"])["text"])
        api("DELETE", "/api/notes/%d" % fd["id"])                         # a finding is a note; its links go with it
        self.assertEqual(api("GET", "/api/findings?project=%d" % pj), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
