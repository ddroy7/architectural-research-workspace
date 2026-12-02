# Architecture

## Layout on disk

```
architectural-research-workspace/      <- ROOT (or the folder named by DR_ROOT)
  Application/
    server/          Python server: main.py, dr/ (modules), tools/ (Swift and Adobe scripts), tests/, vendor/pypdf
    web/             React interface: src/, scripts/, built files in dist/
  Data/              research.db and stored copies (created on first start, ignored by git)
  Backups/  Exports/  Logs/
  storage.json       optional pointer when the Data folder is moved elsewhere
```

## Server

- `main.py` parses `--port` (default 8710), `--no-browser` and `--dev`, opens the database, runs migrations (with
  a backup first when an existing database is upgraded), starts background watchers and serves on 127.0.0.1.
- `dr/web.py` is a small router on `http.server`. Each module registers its routes with `@route(method, pattern)`.
  Every `/api` request needs the HttpOnly, SameSite=Strict session cookie set when `index.html` is served, a
  loopback `Host` header and a same-origin `Origin`.
- `dr/db.py` holds the schema as a list of migrations (`_m1` to `_m22`), applied in order through
  `PRAGMA user_version`. Old migrations are never edited; a change is a new migration.
- `dr/integrity.py` holds the rules every module follows: positions in files are named through one function, a
  "verified" tick is removed when what it checked changes, quotations can be compared with the page text.

| Module | Purpose |
|---|---|
| `api.py`, `indexer.py`, `extract.py` | folders, documents, annotations, notes, projects, tasks, search, text extraction |
| `evidence.py`, `synthesis.py` | passages, citations, duplicate records, findings linked to evidence |
| `precedents.py`, `literature.py`, `reading.py`, `graph.py`, `interviews.py`, `publications.py` | research sections |
| `exports.py`, `docx.py`, `backup.py` | Markdown, CSV, BibTeX, RIS, Word, research context, backups |
| `portfolio.py`, `xlsx.py` | project library, spreadsheet import, files, versions, change control |
| `portfolios.py`, `pagination.py`, `atlas.py`, `pfexport.py`, `pfcompress.py` | portfolios, numbering, Atlas overlay, PDF export, image compression |
| `coverlib.py`, `pflibrary.py`, `pfsources.py`, `pfclean.py`, `pfplace.py`, `pfhouse.py`, `pfaudit.py`, `pfbackup.py` | covers, library folder, sources, footer cleanup, housekeeping, portfolio backups |
| `illustrator.py`, `indesign.py` | optional Adobe integration (experimental) |
| `cv.py`, `cvrender.py`, `cvdocx.py`, `cvexport.py` | CV profile, HTML designs, Word templates, exports and checks |
| `workdocs.py`, `ooxml.py` | connected Word and PowerPoint files (experimental) |
| `zotero.py`, `ai.py` | optional Zotero sync and local AI assistant, both off by default |

`pftool.py` and `tools/pftool.swift` draw overlay pages, render and compare PDF pages and recompress images through
macOS frameworks. `tools/cvtool.swift` prints HTML CVs to PDF. `tools/pdftext.swift` reads protected PDFs. They
are compiled once with `swiftc` into the temporary folder.

## Interface

`Application/web/src`: `api.ts` (client and types), `store.tsx` (state, hash routing), `autosave.tsx` (one
autosave for every editor), `ui.tsx` (shared components), `App.tsx` (shell and navigation) and one page per
section in `pages/`, with Portfolio Studio in `pages/portfolio/` and the CV builder in `pages/cv/`.

## Rules the code keeps

- Original files are never written, moved or deleted. Documents are stored as folder plus relative path, so a
  moved folder is reconnected by changing one field.
- Every value records its origin. Printed page numbers come only from the PDF's own page labels and stay
  unverified until the user confirms them. Nothing is invented.
- Lists that are cut say "N of M". Deleting a record never deletes a file.
- Private interview data is anonymous by default and leaves the application only when asked for explicitly.

## Environment variables

| Variable | Use |
|---|---|
| `DR_ROOT` | the folder that holds Data, Backups, Exports and Logs (use a separate one for tests and demos) |
| `DR_DATA` | a Data folder somewhere else |
| `DR_OPEN_CMD` | command used to open files; `true` turns opening off in tests |
| `DR_ATLAS_SOURCE` | folder suggested when installing an Atlas master |
| `DR_CV_SEARCH` | folders searched for Word CVs (separated by `:`), default Documents and Downloads |
| `DR_WD_INTERVAL`, `DR_ZOTERO_INTERVAL` | watcher intervals in seconds |
