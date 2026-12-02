# Architectural Research Workspace

A local-first desktop workspace for architectural research and project documentation. It keeps a reference
library with a PDF reader, an archive of architectural precedents, research projects and notes, a portfolio
builder and a CV builder in one application that runs on your own computer. Everything is stored in a single
SQLite database on your disk. No account, no cloud service and no paid AI are needed.

The interface calls itself **Research Workspace**. All data shown in this repository, including the
screenshots, is fictional and marked DEMO.

![Overview with fictional demo data](docs/screenshots/01-overview.png)

## Why it exists

Architectural research spreads across many kinds of material: PDFs of books and papers, drawings and photographs of
built precedents, project files, presentation boards and the documents that describe them. The usual tools each
cover one part of this. A reference manager holds citations but not drawings. A folder of images holds precedents
but not the arguments made about them. Portfolio layouts get rebuilt by hand every time a project changes.

This workspace tries to keep that chain together and traceable:

- **Evidence stays attached to its source.** Every quotation knows its file and its page. Printed page numbers are
  only filled in from the PDF's own page labels and stay "unverified" until you confirm them.
- **Nothing is invented.** Fields record where their value came from (typed, read from the file, imported). A tick
  such as "verified" is removed when what it checked changes.
- **Original files are never changed.** Folders are read, indexed and linked. Edits go to copies, previews and
  approved versions.
- **It keeps working offline and for years.** The server uses only the Python standard library plus one vendored
  package. The interface is shipped already built.

## Features

Working with fictional data, tested by the automated tests in this repository:

| Area | What it does |
|---|---|
| Research library | Connect local folders; PDF, Word, Markdown, text and image files are indexed with SQLite FTS5 full-text search. Duplicates, missing and moved files are detected. |
| Reader and citations | PDF reader (PDF.js) with highlights, quotations, bookmarks and region captures. Quotations carry PDF page and printed page. BibTeX and RIS import and export, citations with page references. |
| Architectural precedents | Image-led archive with architect, year, place and typology, questionnaire templates, comparisons, timeline and an offline world map. |
| Research projects | Projects with sections, linked documents and notes, tasks, findings backed by saved evidence, a knowledge graph, literature matrices and reading lists. |
| Project database and classification | A project list imported from a spreadsheet with permanent IDs, contexts, typologies and years; changes are previewed and conflicts shown before anything is applied. |
| Portfolio Studio | Portfolios assembled from project PDFs with page selection, covers, a text contents page, automatic page numbering and spreads, a graphical Project Atlas contents page drawn over a master artwork, preflight checks, PDF export (single pages and spreads), revisions, undo and trash. |
| CV and resume builder | One master profile; documents as selections from it (academic CV, professional CV, one-page resumes) in four built-in designs, versions and checks. A fictional Word template is included. |
| Export | Word (.docx) written with the standard library, PDF, CSV, Markdown, BibTeX, RIS, and a full backup that can be restored. |
| Local and private | Binds to 127.0.0.1 only, session cookie, same-origin checks. Data lives in `Data/research.db`. |

Optional or experimental (not part of the tested core, and not presented as fully working):

- **Adobe Illustrator and InDesign** integration in Portfolio Studio (generating PDFs from .ai files, InDesign
  packages). Needs the Adobe applications and was only tried on one machine.
- **Microsoft Word** to make PDFs of CVs from your own Word templates (AppleScript). The built-in HTML designs do
  not need Word.
- **Working documents**: following and editing connected .docx and .pptx files with preview and undo. Tested on
  generated files, not on files saved by Word or PowerPoint.
- **Zotero** one-way, read-only sync from a local Zotero library.
- **AI assistant**: off by default. It can use a free local model through [Ollama](https://ollama.com); answers
  are labelled as AI output and never applied without your approval.
- Some drawing tasks (portfolio pages, thumbnails, CV PDFs, protected PDFs) use small Swift helpers built with
  `swiftc` on first use, so they need **macOS** with Apple's Command Line Tools.

## Screenshots

All from the fictional demo workspace made by `Application/server/tools/make_demo_data.py`.

| | |
|---|---|
| ![Reader with a quotation](docs/screenshots/03-reader.png) | ![Precedent archive](docs/screenshots/04-precedents.png) |
| Reader with a saved quotation and its page | Precedent archive |
| ![Portfolio builder](docs/screenshots/06-portfolio-builder.png) | ![Project Atlas](docs/screenshots/07-atlas.png) |
| Portfolio builder with covers, Atlas, contents and projects | A fictional Project Atlas used as a graphical contents page |
| ![CV builder](docs/screenshots/08-cv.png) | |
| CV and resume builder | |

## Architecture

```mermaid
flowchart LR
  subgraph Browser["Browser (localhost only)"]
    UI["React + TypeScript interface<br/>built once into web/dist"]
  end
  subgraph Server["Python server (standard library)"]
    WEB["dr/web.py<br/>router, static files, access checks"]
    MODS["one module per section<br/>library, reader, precedents, projects,<br/>portfolio, CV, exports, backup"]
    IDX["indexer + text extraction<br/>vendored pypdf"]
  end
  DB[("SQLite + FTS5<br/>Data/research.db")]
  FILES[["Your folders<br/>(read only)"]]
  TOOLS["macOS helpers (Swift)<br/>drawing, PDF rendering"]
  UI -- "JSON over HTTP, session cookie" --> WEB
  WEB --> MODS
  MODS --> DB
  IDX --> FILES
  MODS --> IDX
  MODS --> TOOLS
```

How a portfolio is made:

```mermaid
flowchart TD
  A["Project list (.xlsx)"] -->|"import, preview, apply"| B["Project library<br/>permanent IDs"]
  C["Project PDFs<br/>(linked or copied)"] --> D["Versions<br/>page selection, approved hash"]
  B --> D
  D --> E["Portfolio<br/>covers, Atlas, contents, projects"]
  F["Atlas master<br/>SVG + PDF"] --> E
  E --> G["Numbering and spreads"]
  G --> H["Preflight checks"]
  H --> I["PDF export<br/>single pages and spreads"]
```

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Tech stack

- **Server:** Python 3.11 or newer, standard library only (`http.server`, `sqlite3`, `zipfile`, `xml`), plus
  [pypdf](https://github.com/py-pdf/pypdf) vendored in `Application/server/vendor`. No `pip install`.
- **Database:** SQLite with FTS5 full-text search and WAL mode; migrations through `PRAGMA user_version`.
- **Interface:** React 18, TypeScript, Vite, Tailwind CSS 3, PDF.js (`pdfjs-dist` 4.10.38), fonts bundled through
  Fontsource so it works offline. The built files are committed, so Node.js is only needed to change the interface.
- **macOS helpers:** small Swift programs (`Application/server/tools/*.swift`) for drawing and rendering PDFs.

## Install and run

Requirements: Python 3.11 or newer. Nothing else is installed: there is no `pip install` and no Node.js step,
because pypdf is vendored and the interface is committed already built. macOS is needed for the portfolio drawing and some PDF tasks; the library,
reader, precedents, projects and exports run wherever Python does.

```bash
git clone https://github.com/ddroy7/architectural-research-workspace.git
cd architectural-research-workspace
python3 Application/server/main.py
```

It opens `http://localhost:8710` in your browser. A new installation starts with an empty workspace: no projects,
no documents and no sample data until you add your own or load the fictional demo below. On macOS you can also double-click
`Start Research Workspace.command`. Your data is created next to the code in `Data/`, `Backups/`, `Exports/` and
`Logs/`; these folders are ignored by git.

### Try it with fictional demo data

```bash
python3 Application/server/tools/make_demo_data.py /tmp/rw-demo
DR_ROOT=/tmp/rw-demo/Workspace python3 Application/server/main.py --port 8711
```

`DR_ROOT` keeps the demo in its own folder, separate from any real data.

### Run the tests

Each test file starts its own server in a temporary folder with generated DEMO files:

```bash
cd Application/server
python3 tests/test_app.py
python3 tests/test_portfolio.py
python3 tests/test_portfolio2.py
python3 tests/test_cv.py
```

Also `test_coverlib.py`, `test_pfcompress.py`, `test_pflibrary.py`, `test_pfplace.py`, `test_pfhouse.py` and
`test_pfaudit.py`. The portfolio and CV tests need macOS (Swift helpers).

### Change the interface

```bash
cd Application/web
npm install
npm run build
```

## Limitations and future work

- macOS is required for portfolio drawing, exports with page numbers, thumbnails and CV PDFs.
- No OCR: scanned PDFs are indexed with a warning.
- The Illustrator, InDesign and Word integrations are experimental.
- The Project Atlas expects a master artwork with specific layer names (see `tests/make_demo_atlas.py` for a
  fictional example); there is no Atlas editor.
- Single user, single machine. There is no sync and no collaboration.
- Crossref lookup and the optional cloud AI connections were not tested against the live services.
- Future work: OCR, a cross-platform replacement for the Swift helpers, an Atlas editor, more export formats.

## Privacy

The repository contains source code, generated test files and fictional demo data only. The demo generator never
reads anything outside the folder you give it. See [docs/PRIVACY-AUDIT.md](docs/PRIVACY-AUDIT.md) for how the
public copy was checked.

## Development with AI assistance

This software was developed with substantial AI assistance: much of the code, tests and documentation were written
with AI coding assistants (Claude, by Anthropic) under the author's direction, review and testing. Design
decisions, requirements and acceptance were the author's.

## Licence

MIT, see [LICENSE](LICENSE). Third-party components keep their own licences, listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) with the full texts in [licenses/](licenses/).
