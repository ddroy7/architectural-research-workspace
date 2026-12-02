#!/usr/bin/env python3
"""Research Workspace: local server entry point.

    python3 main.py [--port 8710] [--no-browser] [--dev]

Binds to 127.0.0.1 only. Uses the Python standard library plus the bundled pypdf (vendor/).
"""
import argparse
import json
import os
import sys
import threading
import time
import webbrowser

if sys.version_info < (3, 11):
    sys.exit("Research Workspace needs Python 3.11 or newer. Found %s." % sys.version.split()[0])

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from dr import APP_VERSION, ai, api, backup, db, evidence, graph, indexer, interviews, literature, paths, portfolio, portfolios, coverlib, atlas, pfexport, indesign, illustrator, pfsources, pfclean, pfaudit, pfplace, pfhouse, pflibrary, pfbackup, precedents, publications, reading, synthesis, web, workdocs, zotero  # noqa: E402,F401
from dr import cv, cvdocx, cvexport  # noqa: E402,F401  CV & Resume Builder (routes)

SEED_PROJECTS = []   # a new installation starts empty; demo data comes only from tools/make_demo_data.py


def seed():
    if db.get_setting("seeded"):
        return
    t = db.now()
    for i, (name, sub, desc) in enumerate(SEED_PROJECTS):
        secs = [{"title": s, "body": desc if s == "Overview" else ""} for s in api.DEFAULT_SECTIONS]
        db.insert("projects", {"name": name, "subtitle": sub, "sections": json.dumps(secs), "sort": i,
                               "created_at": t, "updated_at": t})
    db.set_setting("seeded", True)


def setup(port=8710, dev=False):
    data = paths.data_dir()
    moved_to = paths.pointer()
    if moved_to and not os.path.isfile(os.path.join(moved_to, "research.db")):
        # The Data folder was moved earlier and is not there now (drive not connected, folder renamed). Starting
        # anyway would create a new, empty database and look as if all research were gone.
        sys.exit("Research Workspace did not start.\nstorage.json says the Data folder is here:\n  %s\nbut no research.db was "
                 "found there. Connect the drive or put the folder back, then start again. If the data was moved "
                 "somewhere else, correct the path in %s. Nothing was changed." % (moved_to, os.path.join(paths.ROOT, "storage.json")))
    os.makedirs(data, exist_ok=True)
    for name in ("Backups", "Exports", "Logs"):
        paths.sub(name)
    logfile = os.path.join(paths.sub("Logs"), "server.log")

    def log(msg):
        with open(logfile, "a") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(msg).rstrip() + "\n")

    db.configure(paths.db_path())
    if db.pending_migrations():
        # Structural change ahead: keep a copy of the database as it was.
        try:
            b = backup.create("pre-upgrade")
        except Exception as e:
            # No proven backup, no upgrade: the database is left exactly as it is.
            msg = (f"Research Workspace did not start. The database needs an upgrade (schema {db.schema_version()} to "
                   f"{len(db.MIGRATIONS)}), but the safety backup before it could not be written: "
                   f"{getattr(e, 'message', None) or e}. Nothing was changed. Check free disk space and the Backups folder.")
            log(msg)
            sys.exit(msg)
        log(f"Database upgrade from schema {db.schema_version()} to {len(db.MIGRATIONS)}. Backup first: {b['name']}")
    db.migrate()
    # Protected PDFs that an earlier version could not read are tried again (they are now read with the PDF engine of macOS).
    db.run("UPDATE documents SET index_state='pending' WHERE index_state='error' AND index_error LIKE '%AES%' AND status='present'")
    seed()
    indexer.data_dir = data
    # DR_WEB_DIST: a test build of the interface elsewhere, so a running app keeps its own until the build is ready
    web.config.update(static_dir=os.environ.get("DR_WEB_DIST") or os.path.join(os.path.dirname(HERE), "web", "dist"),
                      token=web.load_token(data), port=port, dev=dev, log=log)
    return log


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("DR_PORT", 8710)))
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--dev", action="store_true", help="Relax origin/session checks for the Vite dev server")
    ap.add_argument("--host", default="127.0.0.1", help="Leave as 127.0.0.1 unless you understand the exposure")
    a = ap.parse_args()
    log = setup(a.port, a.dev)
    try:
        server = web.make_server(a.host, a.port)
    except OSError:
        # Most likely already running: just open the browser.
        print(f"Port {a.port} is in use. Research Workspace is probably already running.")
        if not a.no_browser:
            webbrowser.open(f"http://localhost:{a.port}/")
        return
    indexer.start()
    indexer.enqueue_all(quiet=True)
    backup.start_scheduler()
    zotero.start()                                  # follows the local Zotero library when that is switched on
    workdocs.start()                                # looks at connected Word and PowerPoint files for saved changes
    pfplace.watcher(int(os.environ.get("DR_PLACE_INTERVAL", "20")))  # new clean PDFs moved into the Portfolio Library
    pflibrary.watcher(int(os.environ.get("DR_LIBRARY_INTERVAL", "60")))  # Portfolio Library: changed PDFs
    url = f"http://localhost:{a.port}/"
    log(f"Research Workspace {APP_VERSION} started on {url} (data: {paths.data_dir()})")
    print(f"Research Workspace {APP_VERSION} is running at {url}\nKeep this window open. Press Ctrl+C to stop.")
    if not a.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        indexer.stop()
        log("Stopped.")


if __name__ == "__main__":
    main()
