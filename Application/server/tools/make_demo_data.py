#!/usr/bin/env python3
"""Fills a NEW, separate workspace with fictional demonstration data, so every section can be tried and shown.

    python3 server/tools/make_demo_data.py <empty folder>
    DR_ROOT=<empty folder>/Workspace python3 server/main.py

Everything it writes is invented and marked DEMO: documents, quotations, projects, precedents, a project list, a
Project Atlas, portfolio PDFs, a CV profile and a Word CV template. It never reads or changes any other folder.

It starts its own copy of the server on a free port with DR_ROOT=<folder>/Workspace, fills it through the same API
the interface uses, and stops it again. Portfolio drawing and exports need macOS (the helper tools/pftool.swift is
compiled with swiftc on first use); on other systems those steps are skipped with a note.
"""
import base64
import http.client
import json
import os
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.dirname(HERE)
TESTS = os.path.join(SERVER, "tests")
sys.path.insert(0, SERVER)
sys.path.insert(0, os.path.join(SERVER, "vendor"))
sys.path.insert(0, TESTS)

import make_demo_library  # noqa: E402
import make_demo_portfolio  # noqa: E402


class Server:
    def __init__(self, root):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.port = s.getsockname()[1]
        s.close()
        env = dict(os.environ, DR_ROOT=root, DR_OPEN_CMD="true", DR_WD_INTERVAL="3600", DR_ZOTERO_INTERVAL="3600")
        env.pop("DR_DATA", None)
        self.proc = subprocess.Popen([sys.executable, os.path.join(SERVER, "main.py"), "--port", str(self.port), "--no-browser"],
                                     env=env, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        for _ in range(150):
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        time.sleep(0.3)
        with open(os.path.join(root, "Data", "session.key")) as f:
            self.cookie = "dr_session=" + f.read().strip()

    def api(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=900)
        h = {"Host": "localhost:%d" % self.port, "Cookie": self.cookie}
        data = json.dumps(body).encode() if body is not None else None
        if data:
            h["Content-Type"] = "application/json"
        c.request(method, path, data, h)
        r = c.getresponse()
        payload = r.read()
        c.close()
        if r.status != 200:
            raise RuntimeError(f"{method} {path}: {r.status} {payload[:300]!r}")
        return json.loads(payload) if payload else None

    def stop(self):
        self.proc.terminate()
        self.proc.wait(10)


def step(name, fn):
    try:
        fn()
        print("  done:", name)
    except Exception as e:      # one failed section does not stop the others
        print("  SKIPPED:", name, "-", str(e)[:300])


def png_data_url(path):
    with open(path, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode()


def main(folder):
    folder = os.path.abspath(folder)
    if os.path.exists(folder) and os.listdir(folder):
        sys.exit(f"{folder} is not empty. Give a new or empty folder.")
    files = os.path.join(folder, "DEMO files")
    root = os.path.join(folder, "Workspace")
    lib = os.path.join(files, "Research library")
    os.makedirs(lib)
    os.makedirs(root)
    make_demo_library.build(lib)
    make_demo_portfolio.main(os.path.join(files, "Portfolio"))
    print("DEMO files written to", files)
    srv = Server(root)
    api = srv.api
    ctx = {}
    print("Filling", root)

    def library():
        api("POST", "/api/folders", {"path": lib})
        for _ in range(600):
            if not api("GET", "/api/index/status")["running"]:
                break
            time.sleep(0.1)
        docs = api("GET", "/api/documents?limit=100")["items"]
        ctx["docs"] = {d["filename"]: d for d in docs}
        d = ctx["docs"]["demo-ventilation.pdf"]
        api("POST", "/api/annotations", {"doc_id": d["id"], "kind": "quote", "page_index": 2,
                                         "text": "Maintenance is a resource dependence that is easy to overlook.",
                                         "comment": "DEMO quotation, placeholder wording from a generated file."})
        api("POST", "/api/annotations", {"doc_id": ctx["docs"]["demo-comfort.pdf"]["id"], "kind": "highlight", "page_index": 0,
                                         "text": "measures reduce the dependence on mechanical cooling systems."})

    def projects():
        a = api("POST", "/api/projects", {"name": "DEMO Courtyard Light Study", "subtitle": "Daylight in deep-plan courtyard houses"})
        b = api("POST", "/api/projects", {"name": "DEMO Timber Housing Study", "subtitle": "Repairable timber dwellings (fictional)"})
        ctx["project"] = a["id"]
        ids = [d["id"] for d in ctx.get("docs", {}).values()][:4]
        api("PATCH", "/api/projects/%d" % a["id"], {"add_documents": ids})
        n = api("POST", "/api/notes", {"title": "DEMO reading note", "kind": "idea",
                                       "body": "Placeholder note written for the demonstration. It links to [[DEMO open questions]]."})
        api("POST", "/api/notes", {"title": "DEMO open questions", "kind": "idea", "body": "- How deep can a courtyard plan be?\n- Which sources measure it?"})
        api("PATCH", "/api/projects/%d" % a["id"], {"add_notes": [n["id"]]})
        api("POST", "/api/tasks", {"title": "DEMO read the comfort notes", "project_id": a["id"], "due": "2030-01-15"})
        api("POST", "/api/tasks", {"title": "DEMO draft the precedent comparison", "project_id": b["id"], "due": "2030-02-01"})

    def precedents():
        png = os.path.join(lib, "Drawings", "demo-plan.png")
        for name, arch, year, typ, place in (
                ("DEMO Lantern House", "DEMO Atelier North", "1998", "Courtyard house", "DEMO City"),
                ("DEMO Terrace Rows", "DEMO Studio South", "2006", "Row housing", "DEMO Harbour"),
                ("DEMO Reading Court", "DEMO Collective", "2014", "Library", "DEMO Valley")):
            p = api("POST", "/api/precedents", {"name": name, "architect": arch, "year": year, "typology": typ,
                                                "location": place, "projects": [ctx["project"]] if "project" in ctx else []})
            api("POST", "/api/precedents/%d/images" % p["id"], {"kind": "plan", "caption": "DEMO plan (generated)",
                                                                  "credit": "DEMO generated image", "data": png_data_url(png)})

    def portfolio():
        pf = os.path.join(files, "Portfolio")
        sys.path.insert(0, TESTS)
        import make_demo_atlas
        at = make_demo_atlas.make(os.path.join(files, "Atlas"))
        pv = api("POST", "/api/pf/import/preview", {"path": at["workbook"]})
        api("POST", "/api/pf/import/apply", {"path": at["workbook"], "sha256": pv["sha256"]})
        api("POST", "/api/pf/atlas/install", {"folder": at["master"]})
        projects = {p["atlas_id"]: p for p in api("GET", "/api/pf/projects")["items"]}
        made = []
        for aid, pid, name in (("P01", "P01", "DEMO Hillside Library"), ("P05", "P05", "DEMO Timber Playground"),
                               ("P27", "P27", "DEMO Studio Hall"), ("P68", "P68", "DEMO Daylight Study")):
            path = os.path.join(pf, f"{aid} {name}.pdf")
            make_demo_portfolio.pdf(path, [f"{name} {t}" for t in ("concept", "plans", "sections", "details")])
            p = api("POST", f"/api/pf/projects/{projects[pid]['id']}/files", {"path": path, "mode": "managed",
                                                                            "make_version": True, "version_name": "Full presentation"})
            made.append(next(v["id"] for v in p["versions"] if v["name"] == "Full presentation"))
        port = api("POST", "/api/pf/portfolios", {"name": "DEMO Selected Works"})
        cover = api("POST", "/api/pf/covers", {"name": "DEMO designed cover"})
        items = api("GET", f"/api/pf/portfolios/{port['id']}")["items"]
        for it in items:
            if it["kind"] in ("cover_front", "cover_back"):
                api("PATCH", f"/api/pf/items/{it['id']}", {"ref_id": cover["id"]})
        api("POST", f"/api/pf/portfolios/{port['id']}/items", {"kind": "toc"})
        for vid in made:
            api("POST", f"/api/pf/portfolios/{port['id']}/items", {"kind": "project", "version_id": vid})
        ctx["portfolio"] = port["id"]

    def portfolio_export():
        r = api("POST", f"/api/pf/portfolios/{ctx['portfolio']}/export", {"wait": True, "kinds": ["single"]})
        print("    export:", r.get("state"))

    def cv():
        import test_cv   # the fictional Word builders of the CV tests
        tpl = os.path.join(files, "CV", "DEMO Curriculum Vitae.docx")
        os.makedirs(os.path.dirname(tpl))
        test_cv.demo_cv(tpl)
        profile = {
            "sources": {"S01": {"label": "DEMO profile typed for the demonstration", "path": "", "date": "2030-01-01", "kind": "cv", "note": ""}},
            "profile": {"name": "Alex Demo", "preferred_name": "", "headline": "Designer and researcher (fictional)",
                        "location": "Demo City", "phone": "(555) 010-0000", "email": "alex.demo@example.org",
                        "links": [{"label": "Website", "url": "https://example.org", "show": True}], "sources": ["S01"]},
            "entries": [
                {"key": "edu-1", "section": "education", "title": "Master of DEMO Architecture", "org": "DEMO Institute", "start": "2028", "end": "2030",
                 "verify": "consistent", "relevance": ["academic", "research"], "sources": ["S01"]},
                {"key": "edu-2", "section": "education", "title": "Bachelor of DEMO Architecture", "org": "DEMO University", "start": "2022", "end": "2027",
                 "verify": "consistent", "relevance": ["academic"], "sources": ["S01"]},
                {"key": "job-1", "section": "professional", "title": "DEMO Assistant Designer", "org": "DEMO Studio", "start": "2027-06", "end": "2028-07",
                 "bullets": ["Prepared DEMO drawings for a fictional library.", "Built DEMO physical models."], "verify": "consistent",
                 "relevance": ["professional", "firm", "bim"], "sources": ["S01"]},
                {"key": "ra-1", "section": "research", "title": "DEMO Research Assistant", "org": "DEMO Daylight Lab", "start": "2029-01", "ongoing": True,
                 "description": "Fictional study of daylight in deep-plan housing.", "verify": "unverified", "relevance": ["research", "ra"], "sources": ["S01"]},
                {"key": "aw-1", "section": "awards", "title": "DEMO Student Design Prize", "org": "DEMO Jury", "start": "2026",
                 "verify": "consistent", "relevance": ["academic", "professional"], "sources": ["S01"]},
                {"key": "pub-1", "section": "publications", "title": "A DEMO Paper on Courtyard Daylight", "start": "2030",
                 "extra": {"authors": "Demo, A., & Sample, B.", "venue": "DEMO Conference", "pub_status": "published"},
                 "verify": "consistent", "relevance": ["academic", "research"], "sources": ["S01"]},
                {"key": "sk-1", "section": "skills", "title": "Software", "description": "Rhino, Revit, QGIS", "verify": "consistent",
                 "relevance": ["professional"], "sources": ["S01"]},
            ],
            "audit": [],
        }
        pj = os.path.join(files, "CV", "DEMO profile.json")
        with open(pj, "w") as f:
            json.dump(profile, f, indent=1)
        api("POST", "/api/cv/import-audit", {"path": pj})
        api("POST", "/api/cv/templates", {"path": tpl})
        api("POST", "/api/cv/docs", {"kind": "academic", "name": "DEMO Academic CV", "template": "academic"})
        api("POST", "/api/cv/docs", {"kind": "resume_visual", "name": "DEMO Visual resume", "template": "editorial"})

    step("library, quotations", library)
    step("projects, notes, tasks", projects)
    step("precedents", precedents)
    step("portfolio (project list, Atlas, PDFs)", portfolio)
    if "portfolio" in ctx:
        step("portfolio PDF export", portfolio_export)
    step("CV profile, template, documents", cv)
    srv.stop()
    print("\nStart it with:\n  DR_ROOT=%s python3 %s" % (root, os.path.join(SERVER, "main.py")))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
