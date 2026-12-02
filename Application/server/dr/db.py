"""SQLite storage: connection handling, schema and migrations.

Schema changes: append a new function to MIGRATIONS. Never edit an old one.
The database version is stored in PRAGMA user_version.
"""
import json
import os
import sqlite3
import threading
import time

_local = threading.local()
_db_path = None
write_lock = threading.RLock()  # serialises writers across threads


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def configure(path):
    global _db_path
    _db_path = str(path)
    close()


def live_path():
    return _db_path


def conn():
    c = getattr(_local, "conn", None)
    if c is None or getattr(_local, "path", None) != _db_path:
        c = sqlite3.connect(_db_path, timeout=60, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA synchronous=NORMAL")
        _local.conn, _local.path = c, _db_path
    return c


def close():
    c = getattr(_local, "conn", None)
    if c is not None:
        c.close()
        _local.conn = None


def q(sql, args=()):
    return [dict(r) for r in conn().execute(sql, args).fetchall()]


def one(sql, args=()):
    r = conn().execute(sql, args).fetchone()
    return dict(r) if r else None


def val(sql, args=()):
    r = conn().execute(sql, args).fetchone()
    return r[0] if r else None


def run(sql, args=()):
    with write_lock:
        return conn().execute(sql, args)


def insert(table, data):
    cols = ",".join(data)
    marks = ",".join("?" * len(data))
    return run(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(data.values())).lastrowid


def update(table, row_id, data):
    if not data:
        return
    sets = ",".join(f"{k}=?" for k in data)
    run(f"UPDATE {table} SET {sets} WHERE id=?", list(data.values()) + [row_id])


class tx:
    """with db.tx(): ...  groups writes into one transaction."""

    def __enter__(self):
        write_lock.acquire()
        conn().execute("BEGIN IMMEDIATE")

    def __exit__(self, et, ev, tb):
        try:
            conn().execute("ROLLBACK" if et else "COMMIT")
        finally:
            write_lock.release()


def get_setting(key, default=None):
    v = val("SELECT value FROM settings WHERE key=?", (key,))
    return json.loads(v) if v is not None else default


def set_setting(key, value):
    run("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value)))


def has_fts5():
    try:
        sqlite3.connect(":memory:").execute("CREATE VIRTUAL TABLE t USING fts5(a)")
        return True
    except sqlite3.Error:
        return False


# ---------------------------------------------------------------- migrations

def _fts(c, name, table, cols):
    """External-content FTS5 index over `table`, kept in sync by triggers."""
    cl = ",".join(cols)
    new = ",".join("new." + x for x in cols)
    old = ",".join("old." + x for x in cols)
    c.executescript(f"""
    CREATE VIRTUAL TABLE {name} USING fts5({cl}, content='{table}', content_rowid='id',
        tokenize='unicode61 remove_diacritics 2');
    CREATE TRIGGER {name}_ai AFTER INSERT ON {table} BEGIN
        INSERT INTO {name}(rowid,{cl}) VALUES (new.id,{new}); END;
    CREATE TRIGGER {name}_ad AFTER DELETE ON {table} BEGIN
        INSERT INTO {name}({name},rowid,{cl}) VALUES ('delete',old.id,{old}); END;
    CREATE TRIGGER {name}_au AFTER UPDATE ON {table} BEGIN
        INSERT INTO {name}({name},rowid,{cl}) VALUES ('delete',old.id,{old});
        INSERT INTO {name}(rowid,{cl}) VALUES (new.id,{new}); END;
    """)


def _m1(c):
    c.executescript("""
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);

    CREATE TABLE folders (
        id INTEGER PRIMARY KEY, path TEXT NOT NULL UNIQUE, label TEXT NOT NULL,
        excludes TEXT NOT NULL DEFAULT '[]',      -- JSON list of sub-paths or glob patterns
        available INTEGER NOT NULL DEFAULT 1, added_at TEXT NOT NULL, last_scan_at TEXT);

    CREATE TABLE documents (
        id INTEGER PRIMARY KEY,
        folder_id INTEGER REFERENCES folders(id) ON DELETE SET NULL,
        rel_path TEXT NOT NULL,                   -- path inside the folder; absolute = folder.path/rel_path
        filename TEXT NOT NULL, ext TEXT NOT NULL,
        size INTEGER, mtime REAL, sha256 TEXT,
        status TEXT NOT NULL DEFAULT 'present',   -- present | missing
        excluded INTEGER NOT NULL DEFAULT 0,
        index_state TEXT NOT NULL DEFAULT 'pending', -- pending | ok | error | unsupported
        index_error TEXT,
        page_count INTEGER,
        doc_type TEXT NOT NULL DEFAULT 'unclassified',
        title TEXT, authors TEXT, year TEXT, publisher TEXT, journal TEXT, doi TEXT, isbn TEXT,
        abstract TEXT, keywords TEXT, source_url TEXT,
        meta_source TEXT NOT NULL DEFAULT '{}',   -- JSON field -> provenance (file|detected|manual|crossref|import)
        reading_status TEXT NOT NULL DEFAULT 'unread', -- unread | reading | completed | revisit
        favorite INTEGER NOT NULL DEFAULT 0,
        last_page INTEGER NOT NULL DEFAULT 0, last_opened_at TEXT,
        added_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE INDEX documents_folder ON documents(folder_id, rel_path);
    CREATE INDEX documents_sha ON documents(sha256);

    CREATE TABLE pages (
        id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
        page_index INTEGER NOT NULL,              -- 0-based position in the file
        label TEXT,                               -- printed page label stored inside the PDF, if any
        text TEXT NOT NULL DEFAULT '');
    CREATE UNIQUE INDEX pages_doc ON pages(doc_id, page_index);

    CREATE TABLE annotations (
        id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
        kind TEXT NOT NULL,                       -- highlight | quote | note | bookmark | region
        page_index INTEGER NOT NULL,
        printed_page TEXT, printed_verified INTEGER NOT NULL DEFAULT 0,
        color TEXT, text TEXT NOT NULL DEFAULT '', comment TEXT NOT NULL DEFAULT '',
        rects TEXT NOT NULL DEFAULT '[]',         -- JSON [[x,y,w,h]] as fractions of the page
        image TEXT,                               -- data URL of a captured region (drawings, diagrams)
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE INDEX annotations_doc ON annotations(doc_id, page_index);

    CREATE TABLE notes (
        id INTEGER PRIMARY KEY, title TEXT NOT NULL DEFAULT '', body TEXT NOT NULL DEFAULT '',
        kind TEXT NOT NULL DEFAULT 'idea',        -- idea | reading | quotation | observation | ai | finding
        verified INTEGER NOT NULL DEFAULT 0, inbox INTEGER NOT NULL DEFAULT 0, pinned INTEGER NOT NULL DEFAULT 0,
        doc_id INTEGER REFERENCES documents(id) ON DELETE SET NULL, page_index INTEGER,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE note_versions (
        id INTEGER PRIMARY KEY, note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
        title TEXT, body TEXT, saved_at TEXT NOT NULL);
    CREATE TABLE note_links (                     -- [[wiki links]] resolved when a note is saved
        note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
        target_title TEXT NOT NULL);
    CREATE INDEX note_links_t ON note_links(target_title);

    CREATE TABLE projects (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, subtitle TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'active',    -- active | paused | archived
        sections TEXT NOT NULL DEFAULT '[]',      -- JSON [{title, body}] : the editable workspace structure
        sort INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE project_documents (
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE, PRIMARY KEY (project_id, doc_id));
    CREATE TABLE project_notes (
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE, PRIMARY KEY (project_id, note_id));

    CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE);
    CREATE TABLE document_tags (
        doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
        tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE, PRIMARY KEY (doc_id, tag_id));
    CREATE TABLE note_tags (
        note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
        tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE, PRIMARY KEY (note_id, tag_id));

    CREATE TABLE collections (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE);
    CREATE TABLE collection_documents (
        collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
        doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE, PRIMARY KEY (collection_id, doc_id));

    CREATE TABLE tasks (
        id INTEGER PRIMARY KEY, title TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
        project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
        doc_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,
        kind TEXT NOT NULL DEFAULT 'task',        -- task | reading | milestone | deadline
        priority INTEGER NOT NULL DEFAULT 2,      -- 1 high, 2 normal, 3 low
        due TEXT, done INTEGER NOT NULL DEFAULT 0, done_at TEXT, created_at TEXT NOT NULL);

    CREATE TABLE index_log (
        id INTEGER PRIMARY KEY, ts TEXT NOT NULL, level TEXT NOT NULL,   -- info | warn | error
        folder_id INTEGER, path TEXT, message TEXT NOT NULL);
    """)
    if has_fts5():
        _fts(c, "pages_fts", "pages", ["text"])
        _fts(c, "documents_fts", "documents", ["title", "authors", "filename", "abstract", "keywords", "journal"])
        _fts(c, "notes_fts", "notes", ["title", "body"])
        _fts(c, "annotations_fts", "annotations", ["text", "comment"])


PRECEDENT_DEFAULT_FIELDS = [
    # The research analysis headings from the specification (section 09). Structure only, no content.
    "Spatial organization", "Construction systems", "Materials", "Environmental strategies", "Energy systems",
    "Water systems", "Resource dependencies", "Human experience", "Thermal comfort", "Maintenance requirements",
    "Failure modes", "Adaptation strategies", "Resilience", "Environmental impact", "Research relevance",
    "Personal critical analysis"]


def _m2(c):
    """Architectural precedents: archive, images, reusable fields, templates (questionnaires), collections."""
    c.executescript("""
    CREATE TABLE precedents (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, architect TEXT NOT NULL DEFAULT '',
        location TEXT NOT NULL DEFAULT '', year TEXT NOT NULL DEFAULT '', typology TEXT NOT NULL DEFAULT '',
        climate TEXT NOT NULL DEFAULT '', context TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '',
        template_id INTEGER REFERENCES pr_templates(id) ON DELETE SET NULL,   -- its own analysis framework
        cover_image_id INTEGER, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE precedent_projects (
        precedent_id INTEGER NOT NULL REFERENCES precedents(id) ON DELETE CASCADE,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE, PRIMARY KEY (precedent_id, project_id));

    CREATE TABLE pr_images (                       -- photographs, plans, sections, diagrams ...
        id INTEGER PRIMARY KEY, precedent_id INTEGER NOT NULL REFERENCES precedents(id) ON DELETE CASCADE,
        kind TEXT NOT NULL DEFAULT 'photo',        -- photo|plan|section|elevation|axonometric|diagram|sketch|detail
        caption TEXT NOT NULL DEFAULT '', credit TEXT NOT NULL DEFAULT '',   -- credit = image source, typed by the user
        doc_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,          -- an image file in a connected folder
        annotation_id INTEGER REFERENCES annotations(id) ON DELETE SET NULL, -- a region captured in the reader
        mime TEXT, data BLOB,                      -- an uploaded picture, stored inside the database
        sort INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
    CREATE INDEX pr_images_p ON pr_images(precedent_id, sort);

    CREATE TABLE pr_fields (                       -- reusable custom fields / questions
        id INTEGER PRIMARY KEY, label TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'longtext',
        -- text | longtext | number | choice | yesno | rating
        options TEXT NOT NULL DEFAULT '[]', help TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
    CREATE TABLE pr_templates (                    -- analysis framework or questionnaire: an ordered set of fields
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
    CREATE TABLE pr_template_fields (
        template_id INTEGER NOT NULL REFERENCES pr_templates(id) ON DELETE CASCADE,
        field_id INTEGER NOT NULL REFERENCES pr_fields(id) ON DELETE CASCADE,
        sort INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (template_id, field_id));

    CREATE TABLE pr_answers (                      -- one answer per precedent and field, shared by all templates
        precedent_id INTEGER NOT NULL REFERENCES precedents(id) ON DELETE CASCADE,
        field_id INTEGER NOT NULL REFERENCES pr_fields(id) ON DELETE CASCADE,
        value TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'unverified', -- unverified | analysis (my own) | verified (checked against sources)
        updated_at TEXT NOT NULL, PRIMARY KEY (precedent_id, field_id));

    CREATE TABLE pr_sources (                      -- evidence: a library document and/or an exact saved quotation
        id INTEGER PRIMARY KEY, precedent_id INTEGER NOT NULL REFERENCES precedents(id) ON DELETE CASCADE,
        field_id INTEGER REFERENCES pr_fields(id) ON DELETE SET NULL,        -- NULL = source for the precedent as a whole
        doc_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,
        annotation_id INTEGER REFERENCES annotations(id) ON DELETE SET NULL,
        pages TEXT NOT NULL DEFAULT '',            -- page reference typed by the user (when no quotation is linked)
        note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
    CREATE INDEX pr_sources_p ON pr_sources(precedent_id);

    CREATE TABLE pr_collections (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
        project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
        template_id INTEGER REFERENCES pr_templates(id) ON DELETE SET NULL,  -- the questionnaire applied to every member
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE pr_collection_items (
        collection_id INTEGER NOT NULL REFERENCES pr_collections(id) ON DELETE CASCADE,
        precedent_id INTEGER NOT NULL REFERENCES precedents(id) ON DELETE CASCADE,
        sort INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (collection_id, precedent_id));
    """)
    t = now()
    cur = c.execute("INSERT INTO pr_templates(name, description, created_at) VALUES(?,?,?)",
                    ("General analysis framework", "The analysis headings from the project specification. "
                     "Edit it freely, or create other frameworks for other kinds of precedent.", t))
    tid = cur.lastrowid
    for i, label in enumerate(PRECEDENT_DEFAULT_FIELDS):
        fid = c.execute("INSERT INTO pr_fields(label, kind, created_at) VALUES(?,?,?)", (label, "longtext", t)).lastrowid
        c.execute("INSERT INTO pr_template_fields(template_id, field_id, sort) VALUES(?,?,?)", (tid, fid, i))


LITERATURE_DEFAULT_COLUMNS = [
    # Default columns from the specification (section 12). Author, year and title come from the document itself.
    ("Research objective", "text"), ("Theoretical framework", "text"), ("Methodology", "text"),
    ("Case study or sample", "text"), ("Main findings", "text"), ("Limitations", "text"),
    ("Important quotations and page references", "text"), ("Research relevance", "text"),
    ("Research themes", "themes"), ("Personal critical analysis", "text")]


def _m3(c):
    """Literature review matrices: rows are library documents, columns are free, cells carry origin and evidence."""
    c.executescript("""
    CREATE TABLE lr_matrices (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
        project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
        synthesis TEXT NOT NULL DEFAULT '',        -- the user's own evidence-based synthesis (Markdown)
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE lr_columns (
        id INTEGER PRIMARY KEY, matrix_id INTEGER NOT NULL REFERENCES lr_matrices(id) ON DELETE CASCADE,
        label TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'text',   -- text | themes
        help TEXT NOT NULL DEFAULT '', sort INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE lr_rows (
        id INTEGER PRIMARY KEY, matrix_id INTEGER NOT NULL REFERENCES lr_matrices(id) ON DELETE CASCADE,
        doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
        sort INTEGER NOT NULL DEFAULT 0, added_at TEXT NOT NULL, UNIQUE (matrix_id, doc_id));
    CREATE TABLE lr_cells (
        row_id INTEGER NOT NULL REFERENCES lr_rows(id) ON DELETE CASCADE,
        column_id INTEGER NOT NULL REFERENCES lr_columns(id) ON DELETE CASCADE,
        value TEXT NOT NULL DEFAULT '',
        origin TEXT NOT NULL DEFAULT 'mine',       -- mine (my reading) | source (wording from the source) | ai
        verified INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL, PRIMARY KEY (row_id, column_id));
    CREATE TABLE lr_cell_quotes (                  -- saved quotations attached to a cell as evidence
        row_id INTEGER NOT NULL REFERENCES lr_rows(id) ON DELETE CASCADE,
        column_id INTEGER NOT NULL REFERENCES lr_columns(id) ON DELETE CASCADE,
        annotation_id INTEGER NOT NULL REFERENCES annotations(id) ON DELETE CASCADE,
        PRIMARY KEY (row_id, column_id, annotation_id));
    """)


def _m4(c):
    """Reading lists: ordered items that point at a library document or are typed by hand."""
    c.executescript("""
    CREATE TABLE reading_lists (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
        project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE reading_items (
        id INTEGER PRIMARY KEY, list_id INTEGER NOT NULL REFERENCES reading_lists(id) ON DELETE CASCADE,
        doc_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,   -- NULL: an item not (yet) in the library
        title TEXT NOT NULL DEFAULT '', author TEXT NOT NULL DEFAULT '',  -- used when there is no library document
        chapter TEXT NOT NULL DEFAULT '',
        pages TEXT NOT NULL DEFAULT '',            -- page range as typed by the user
        pages_verified INTEGER NOT NULL DEFAULT 0, -- ticked after checking the range against the source
        reason TEXT NOT NULL DEFAULT '', priority INTEGER NOT NULL DEFAULT 2,   -- 1 high, 2 normal, 3 low
        status TEXT NOT NULL DEFAULT 'to_read',    -- to_read | reading | completed | revisit
        est_minutes INTEGER, notes TEXT NOT NULL DEFAULT '',
        sort INTEGER NOT NULL DEFAULT 0, added_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE INDEX reading_items_l ON reading_items(list_id, sort);
    """)


def _m5(c):
    """Knowledge graph: nodes are free concepts or pointers to existing records; edges are typed relations."""
    c.executescript("""
    CREATE TABLE kg_nodes (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL,                        -- concept | theory | method | author | document | precedent | note | project | quotation
        label TEXT NOT NULL DEFAULT '',            -- for free nodes; linked nodes take their label from the record
        description TEXT NOT NULL DEFAULT '',
        ref_id INTEGER,                            -- id of the linked record for document/precedent/note/project/quotation
        x REAL, y REAL,                            -- position chosen by the user (NULL = laid out automatically)
        created_at TEXT NOT NULL);
    CREATE UNIQUE INDEX kg_nodes_ref ON kg_nodes(kind, ref_id) WHERE ref_id IS NOT NULL;
    CREATE TABLE kg_edges (
        id INTEGER PRIMARY KEY,
        source_id INTEGER NOT NULL REFERENCES kg_nodes(id) ON DELETE CASCADE,
        target_id INTEGER NOT NULL REFERENCES kg_nodes(id) ON DELETE CASCADE,
        relation TEXT NOT NULL,
        origin TEXT NOT NULL DEFAULT 'manual',     -- manual | citation (checked in the source) | ai (suggestion)
        approved INTEGER NOT NULL DEFAULT 1,       -- AI suggestions start at 0 and need approval
        note TEXT NOT NULL DEFAULT '',
        annotation_id INTEGER REFERENCES annotations(id) ON DELETE SET NULL,   -- a saved quotation as evidence
        created_at TEXT NOT NULL);
    CREATE INDEX kg_edges_s ON kg_edges(source_id);
    CREATE INDEX kg_edges_t ON kg_edges(target_id);
    """)


def _m6(c):
    """Interviews: private participant records, transcripts kept in the database, thematic coding."""
    c.executescript("""
    CREATE TABLE iv_participants (
        id INTEGER PRIMARY KEY,
        code TEXT NOT NULL,                        -- the anonymous label used everywhere by default, for example P01
        name TEXT NOT NULL DEFAULT '',             -- private: shown only when identities are switched on
        background TEXT NOT NULL DEFAULT '',       -- professional background, as far as it may be reported
        private_notes TEXT NOT NULL DEFAULT '',    -- contact details and anything identifying; never exported
        consent TEXT NOT NULL DEFAULT 'none',      -- none | requested | given | withdrawn
        consent_date TEXT, consent_note TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL);
    CREATE TABLE iv_interviews (
        id INTEGER PRIMARY KEY,
        participant_id INTEGER REFERENCES iv_participants(id) ON DELETE SET NULL,
        project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
        title TEXT NOT NULL DEFAULT '', date TEXT, setting TEXT NOT NULL DEFAULT '',
        doc_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,   -- the transcript file in a research folder, if any
        transcript TEXT NOT NULL DEFAULT '',
        findings TEXT NOT NULL DEFAULT '',         -- my own findings from this interview (Markdown)
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE iv_codes (                        -- coding categories (themes)
        id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, description TEXT NOT NULL DEFAULT '',
        color TEXT NOT NULL DEFAULT 'yellow',      -- yellow | green | blue | red
        memo TEXT NOT NULL DEFAULT '',             -- my cross-interview finding for this theme
        sort INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
    CREATE TABLE iv_segments (                     -- a coded passage or highlighted quotation of a transcript
        id INTEGER PRIMARY KEY, interview_id INTEGER NOT NULL REFERENCES iv_interviews(id) ON DELETE CASCADE,
        code_id INTEGER REFERENCES iv_codes(id) ON DELETE SET NULL,
        start INTEGER, end INTEGER,                -- character offsets in the transcript; NULL when the passage was edited away
        text TEXT NOT NULL,                        -- the exact wording at the time of coding
        note TEXT NOT NULL DEFAULT '', is_quote INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
    CREATE INDEX iv_segments_i ON iv_segments(interview_id, start);
    """)


def _m7(c):
    """Publications and other academic outputs of the user. Records only: nothing is ever submitted from here."""
    c.executescript("""
    CREATE TABLE publications (
        id INTEGER PRIMARY KEY, title TEXT NOT NULL,
        kind TEXT NOT NULL DEFAULT 'paper',        -- paper | conference | proposal | poster | thesis_chapter | other
        status TEXT NOT NULL DEFAULT 'draft',      -- draft | submitted | under_review | revision | accepted | published | rejected | withdrawn
        coauthors TEXT NOT NULL DEFAULT '', venue TEXT NOT NULL DEFAULT '',
        deadline TEXT, submitted_on TEXT, published_on TEXT,
        doi TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', abstract TEXT NOT NULL DEFAULT '',
        notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE publication_projects (
        publication_id INTEGER NOT NULL REFERENCES publications(id) ON DELETE CASCADE,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE, PRIMARY KEY (publication_id, project_id));
    CREATE TABLE publication_documents (           -- library documents linked to an output
        publication_id INTEGER NOT NULL REFERENCES publications(id) ON DELETE CASCADE,
        doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
        role TEXT NOT NULL,                        -- source (literature used) | draft | presentation
        PRIMARY KEY (publication_id, doc_id, role));
    """)


def _m8(c):
    """Precedent map view: coordinates typed by the user. Never looked up or guessed."""
    c.executescript("""
    ALTER TABLE precedents ADD COLUMN lat REAL;    -- degrees north (south is negative); NULL = not recorded
    ALTER TABLE precedents ADD COLUMN lng REAL;    -- degrees east (west is negative)
    """)


def _m9(c):
    """Task dependencies: a task can wait for other tasks. It counts as blocked while one of them is not done."""
    c.executescript("""
    CREATE TABLE task_deps (
        task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
        depends_on INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
        PRIMARY KEY (task_id, depends_on), CHECK (task_id != depends_on));
    CREATE INDEX task_deps_d ON task_deps(depends_on);
    """)


def _m10(c):
    """Connections between research projects: an undirected link with a note written by the user."""
    c.executescript("""
    CREATE TABLE project_links (
        id INTEGER PRIMARY KEY,
        a_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,   -- always the smaller project id
        b_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        note TEXT NOT NULL DEFAULT '',             -- how the two projects relate, in the user's words
        created_at TEXT NOT NULL, UNIQUE (a_id, b_id), CHECK (a_id < b_id));
    """)


def _m11(c):
    """Interview recordings: audio or video files that sit in a connected research folder. Linked, never copied."""
    c.executescript("""
    CREATE TABLE iv_media (
        id INTEGER PRIMARY KEY,
        interview_id INTEGER NOT NULL REFERENCES iv_interviews(id) ON DELETE CASCADE,
        doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,   -- the recording's library record
        note TEXT NOT NULL DEFAULT '', sort INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
        UNIQUE (interview_id, doc_id));
    """)


def _m12(c):
    """Optional AI (Phase 3). Everything here stays empty while AI is switched off."""
    c.executescript("""
    CREATE TABLE ai_chunks (                       -- passages of page text with their embedding, for semantic search
        id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
        page_index INTEGER NOT NULL,               -- every passage lies inside one page, so its page is exact
        chunk_index INTEGER NOT NULL, text TEXT NOT NULL,
        model TEXT NOT NULL, dim INTEGER NOT NULL, vec BLOB NOT NULL);   -- unit vector, 32-bit floats
    CREATE INDEX ai_chunks_d ON ai_chunks(doc_id, page_index);
    CREATE TABLE ai_index (                        -- which documents are embedded, with which model and text version
        doc_id INTEGER PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
        model TEXT NOT NULL, sig TEXT NOT NULL, n_chunks INTEGER NOT NULL, indexed_at TEXT NOT NULL);
    CREATE TABLE ai_suggestions (                  -- AI output waiting for the user's decision; never applied by itself
        id INTEGER PRIMARY KEY, kind TEXT NOT NULL,   -- doc_type | keywords | summary
        doc_id INTEGER REFERENCES documents(id) ON DELETE CASCADE,
        payload TEXT NOT NULL,                     -- JSON
        provider TEXT NOT NULL, model TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',    -- pending | approved | rejected
        created_at TEXT NOT NULL, decided_at TEXT);
    CREATE TABLE ai_chats (
        id INTEGER PRIMARY KEY, title TEXT NOT NULL DEFAULT '',
        project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE ai_messages (
        id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL REFERENCES ai_chats(id) ON DELETE CASCADE,
        role TEXT NOT NULL,                        -- user | assistant
        content TEXT NOT NULL,
        sources TEXT NOT NULL DEFAULT '[]',        -- JSON: the passages given to the model, with document and page
        checks TEXT NOT NULL DEFAULT '{}',         -- JSON: result of the citation check
        provider TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
    CREATE TABLE ai_runs (                         -- one row per model call: what it was for, how long, how many tokens, cost
        id INTEGER PRIMARY KEY, ts TEXT NOT NULL, task TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL,
        input_tokens INTEGER, output_tokens INTEGER, ms INTEGER, cost_usd REAL NOT NULL DEFAULT 0, ok INTEGER NOT NULL DEFAULT 1);
    """)


def _m13(c):
    """Document assistant in the reader: conversations tied to a document, verified evidence, cached headings."""
    c.executescript("""
    ALTER TABLE ai_chats ADD COLUMN doc_id INTEGER REFERENCES documents(id) ON DELETE CASCADE;   -- the open document, if any
    ALTER TABLE ai_messages ADD COLUMN evidence TEXT NOT NULL DEFAULT '[]';   -- JSON: quotations that were verified in the text
    ALTER TABLE ai_messages ADD COLUMN meta TEXT NOT NULL DEFAULT '{}';       -- JSON: scope, mode, what was removed, warnings
    CREATE TABLE doc_outline (                     -- chapter and section headings read from the PDF's own outline
        doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
        seq INTEGER NOT NULL, level INTEGER NOT NULL,   -- level -1: the file was read and has no outline
        title TEXT NOT NULL, page_index INTEGER NOT NULL, PRIMARY KEY (doc_id, seq));
    """)


def _m14(c):
    """Working documents: Word and PowerPoint files that are edited outside the application and connected to a project."""
    c.executescript("""
    CREATE TABLE wd_files (
        id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        path TEXT NOT NULL,                        -- absolute path of the original; it may lie outside the research folders
        kind TEXT NOT NULL,                        -- docx | pptx
        role TEXT NOT NULL DEFAULT 'other',        -- manuscript | presentation | other
        label TEXT NOT NULL DEFAULT '',
        size INTEGER, mtime REAL, sha256 TEXT,
        status TEXT NOT NULL DEFAULT 'present',    -- present | missing
        index_state TEXT NOT NULL DEFAULT 'pending',   -- pending | ok | error
        index_error TEXT NOT NULL DEFAULT '', indexed_at TEXT, changed_at TEXT,
        keep_versions INTEGER NOT NULL DEFAULT 0,  -- the user's permission to keep a copy of the file whenever it changes
        pdf_doc_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,   -- a PDF export in the library, for page numbers
        meta TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, UNIQUE (project_id, path));
    CREATE TABLE wd_blocks (                       -- one heading, paragraph, table, caption, footnote, slide text or notes paragraph
        id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL REFERENCES wd_files(id) ON DELETE CASCADE,
        seq INTEGER NOT NULL, kind TEXT NOT NULL, level INTEGER,
        unit INTEGER NOT NULL DEFAULT 0,           -- Word: chapter number (0 before the first); PowerPoint: slide number
        para INTEGER,                              -- paragraph number inside its section or text box
        section TEXT NOT NULL DEFAULT '',          -- Word: heading path; PowerPoint: slide title
        text TEXT NOT NULL, thash TEXT NOT NULL,   -- thash: hash of the wording, to find a paragraph again after a change
        ref TEXT NOT NULL DEFAULT '',              -- where the paragraph stands in the file's XML (used for editing)
        page INTEGER,                              -- page in the connected PDF export, when the wording was found there
        meta TEXT NOT NULL DEFAULT '{}');
    CREATE INDEX wd_blocks_f ON wd_blocks(file_id, seq);
    CREATE INDEX wd_blocks_h ON wd_blocks(file_id, thash);
    CREATE TABLE wd_versions (                     -- a kept state of a file: its text always, a copy of the file when allowed
        id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL REFERENCES wd_files(id) ON DELETE CASCADE,
        taken_at TEXT NOT NULL, reason TEXT NOT NULL,   -- change | manual | before-edit | before-restore
        sha256 TEXT NOT NULL, size INTEGER, mtime REAL,
        stored TEXT NOT NULL DEFAULT '',           -- file name of the copy in Data/working-versions/<file id>/, empty = text only
        blocks TEXT NOT NULL DEFAULT '[]',         -- JSON: the blocks at that time, for comparison
        words INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '');
    CREATE TABLE wd_answers (                      -- questions asked about working documents, with verified quotations
        id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        file_id INTEGER REFERENCES wd_files(id) ON DELETE CASCADE, kind TEXT NOT NULL DEFAULT 'ask',   -- ask | compare | evidence
        question TEXT NOT NULL, answer TEXT NOT NULL, evidence TEXT NOT NULL DEFAULT '[]', meta TEXT NOT NULL DEFAULT '{}',
        provider TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
    CREATE TABLE wd_links (                        -- research evidence attached to a paragraph or slide text
        id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL REFERENCES wd_files(id) ON DELETE CASCADE,
        thash TEXT NOT NULL, block_text TEXT NOT NULL, place TEXT NOT NULL DEFAULT '',
        target_kind TEXT NOT NULL,                 -- passage | quotation | note | precedent | interview | concept
        target_id INTEGER, doc_id INTEGER REFERENCES documents(id) ON DELETE SET NULL, page_index INTEGER,
        quote TEXT NOT NULL DEFAULT '', label TEXT NOT NULL DEFAULT '',
        origin TEXT NOT NULL DEFAULT 'mine',       -- mine (chosen from a search) | ai (suggested, then accepted)
        note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
    CREATE INDEX wd_links_f ON wd_links(file_id, thash);
    CREATE TABLE wd_revisions (                    -- suggested wording, kept apart from the file until applied by hand
        id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL REFERENCES wd_files(id) ON DELETE CASCADE,
        thash TEXT NOT NULL, original TEXT NOT NULL, place TEXT NOT NULL DEFAULT '',
        suggestion TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', instruction TEXT NOT NULL DEFAULT '',
        origin TEXT NOT NULL DEFAULT 'mine',       -- mine | ai
        status TEXT NOT NULL DEFAULT 'pending',    -- pending | approved | rejected | applied
        provider TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL, decided_at TEXT, applied_at TEXT);
    CREATE TABLE wd_edits (                        -- every change written to an original, with the version kept before it
        id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL REFERENCES wd_files(id) ON DELETE CASCADE,
        applied_at TEXT NOT NULL, ops TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '',
        before_version INTEGER REFERENCES wd_versions(id) ON DELETE SET NULL,
        sha_before TEXT NOT NULL, sha_after TEXT NOT NULL, undone_at TEXT);
    """)
    if has_fts5():
        _fts(c, "wd_blocks_fts", "wd_blocks", ["text", "section"])


def _m15(c):
    """Zotero: which library record belongs to which Zotero item. Zotero itself is only ever read."""
    c.executescript("""
    CREATE TABLE zotero_links (
        item_key TEXT PRIMARY KEY,                 -- Zotero's own key of the item
        doc_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,
        attachment_path TEXT NOT NULL DEFAULT '',  -- where Zotero keeps the item's file, if it has one
        version INTEGER, sig TEXT NOT NULL DEFAULT '',   -- sig: hash of what was taken over, to skip unchanged items
        title TEXT NOT NULL DEFAULT '',
        made_reference INTEGER NOT NULL DEFAULT 0, -- 1: the record was created by the sync as a reference without a file
        gone INTEGER NOT NULL DEFAULT 0,           -- 1: the item is no longer in Zotero (the record here is kept)
        synced_at TEXT NOT NULL);
    """)


def _add_column(c, table, column, decl):
    """ALTER TABLE ... ADD COLUMN that can be run twice (a migration that stopped half way can be repeated)."""
    if column not in [r[1] for r in c.execute(f"PRAGMA table_info({table})").fetchall()]:
        c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def _m16(c):
    """Research integrity: a record of every verification that the application removed by itself, with the reason.
    Adds one table and changes no existing row. Written with single statements so that it runs inside one
    transaction (see migrate)."""
    c.execute("""CREATE TABLE IF NOT EXISTS verification_log (
        id INTEGER PRIMARY KEY, ts TEXT NOT NULL,
        kind TEXT NOT NULL,                        -- note | annotation | answer | cell | reading_item | edge | precedent | revision
        ref TEXT NOT NULL,                         -- id of the record, or 'precedent:field', 'row:column'
        label TEXT NOT NULL DEFAULT '',            -- words that let the user find the record
        href TEXT NOT NULL DEFAULT '',             -- where it opens in the interface
        reason TEXT NOT NULL)""")


def _m17(c):
    """Precedents: a period instead of one year, what kind of place the location is, how exact and how well founded
    the coordinates are, and groups of comparison criteria. New columns only; every existing value stays as it is
    and nothing is filled in from the old text fields."""
    _add_column(c, "precedents", "year_start", "INTEGER")                     # first year of the period, typed by the user
    _add_column(c, "precedents", "year_end", "INTEGER")                       # last year; empty with ongoing=1 means "until now"
    _add_column(c, "precedents", "ongoing", "INTEGER NOT NULL DEFAULT 0")     # still in use, still under construction, still in orbit
    _add_column(c, "precedents", "date_note", "TEXT NOT NULL DEFAULT ''")     # what the years mean: design, construction, occupation
    _add_column(c, "precedents", "location_type", "TEXT NOT NULL DEFAULT ''")  # building | site | city | region | several | mobile | off_earth | unbuilt
    _add_column(c, "precedents", "coord_precision", "TEXT NOT NULL DEFAULT ''")  # exact | approximate | city | region
    _add_column(c, "precedents", "coord_source", "TEXT NOT NULL DEFAULT ''")  # where the coordinates come from, in the user's words
    _add_column(c, "precedents", "coord_verified", "INTEGER NOT NULL DEFAULT 0")  # ticked after checking them against that source
    _add_column(c, "pr_fields", "grp", "TEXT NOT NULL DEFAULT ''")            # heading under which the criterion is shown in comparisons


def _m18(c):
    """Research synthesis: evidence linked to a finding (a note of the kind "finding"). One new table; notes and
    every other table stay as they are."""
    c.execute("""CREATE TABLE IF NOT EXISTS note_evidence (
        id INTEGER PRIMARY KEY, note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
        kind TEXT NOT NULL,                        -- quotation | cell | answer | document | precedent
        annotation_id INTEGER REFERENCES annotations(id) ON DELETE SET NULL,     -- a saved quotation
        doc_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,              -- the source (also set for quotations and cells)
        row_id INTEGER REFERENCES lr_rows(id) ON DELETE SET NULL,                -- a literature review cell: row ...
        column_id INTEGER REFERENCES lr_columns(id) ON DELETE SET NULL,          -- ... and column
        precedent_id INTEGER REFERENCES precedents(id) ON DELETE SET NULL,       -- a precedent, or with field_id one of its answers
        field_id INTEGER REFERENCES pr_fields(id) ON DELETE SET NULL,
        pages TEXT NOT NULL DEFAULT '',            -- page reference typed by the user (kind document)
        stance TEXT NOT NULL DEFAULT 'supports',   -- supports | contradicts | context
        comment TEXT NOT NULL DEFAULT '',          -- the user's words on why this is evidence
        snapshot TEXT NOT NULL DEFAULT '',         -- the linked wording when the link was made, to notice later changes
        sort INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)""")
    c.execute("CREATE INDEX IF NOT EXISTS note_evidence_n ON note_evidence(note_id)")


def _m19(c):
    """Portfolio Studio, part 1: the project library. Projects keep their permanent Project Atlas ID. Files are either
    linked (the original stays where it is and is never written) or managed (a copy in Data/Portfolio Studio/managed).
    A version is a named presentation of a project: one file, a page selection, and the content hash the user approved.
    New tables only; nothing existing changes."""
    c.execute("""CREATE TABLE IF NOT EXISTS pf_projects (
        id INTEGER PRIMARY KEY,
        atlas_id TEXT NOT NULL UNIQUE,             -- permanent ID, e.g. P27; never reused
        name TEXT NOT NULL,
        start_year INTEGER, end_year INTEGER,
        ongoing INTEGER NOT NULL DEFAULT 0,        -- "Present" in the spreadsheet
        context TEXT NOT NULL DEFAULT '', context2 TEXT NOT NULL DEFAULT '',
        contribution TEXT NOT NULL DEFAULT '',     -- IND | TEAM | '' (not known)
        leadership TEXT NOT NULL DEFAULT '',       -- detail, e.g. "Team lead"
        work_type TEXT NOT NULL DEFAULT '', typology TEXT NOT NULL DEFAULT '', organization TEXT NOT NULL DEFAULT '',
        featured TEXT NOT NULL DEFAULT 'pending',  -- yes | no | pending
        description TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]',
        source_ref TEXT NOT NULL DEFAULT '',       -- older file reference from the spreadsheet's "Portfolio page" column
        status TEXT NOT NULL DEFAULT 'active',     -- active | archived
        thumb_version_id INTEGER,                  -- the version whose first page is the thumbnail
        meta_source TEXT NOT NULL DEFAULT '{}',    -- per field: import | manual
        imported TEXT NOT NULL DEFAULT '{}',       -- values of the last import, to see later edits on both sides
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS pf_files (
        id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES pf_projects(id) ON DELETE CASCADE,
        mode TEXT NOT NULL,                        -- linked | managed
        path TEXT NOT NULL,                        -- linked: absolute path; managed: path inside Data/Portfolio Studio/managed
        origin_path TEXT NOT NULL DEFAULT '',      -- managed: where the copy came from
        filename TEXT NOT NULL, ext TEXT NOT NULL, size INTEGER, mtime REAL, sha256 TEXT,
        page_count INTEGER, page_sizes TEXT NOT NULL DEFAULT '[]',  -- [[width_mm, height_mm, rotation], ...]
        protected INTEGER NOT NULL DEFAULT 0, available INTEGER NOT NULL DEFAULT 1,
        label TEXT NOT NULL DEFAULT '', checked_at TEXT,
        created_at TEXT NOT NULL, deleted_at TEXT)""")
    c.execute("CREATE INDEX IF NOT EXISTS pf_files_p ON pf_files(project_id)")
    c.execute("""CREATE TABLE IF NOT EXISTS pf_versions (
        id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES pf_projects(id) ON DELETE CASCADE,
        name TEXT NOT NULL, file_id INTEGER REFERENCES pf_files(id) ON DELETE SET NULL,
        pages TEXT NOT NULL DEFAULT 'null',        -- null = every page; else [{"page": 0-based, "rotate": 0|90|180|270}, ...]
        approved_sha256 TEXT, approved_at TEXT,
        state TEXT NOT NULL DEFAULT 'ok',          -- ok | changed (file differs from what was approved) | missing
        notes TEXT NOT NULL DEFAULT '', sort INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT)""")
    c.execute("CREATE INDEX IF NOT EXISTS pf_versions_p ON pf_versions(project_id)")
    c.execute("""CREATE TABLE IF NOT EXISTS pf_version_events (
        id INTEGER PRIMARY KEY, version_id INTEGER NOT NULL REFERENCES pf_versions(id) ON DELETE CASCADE,
        ts TEXT NOT NULL, event TEXT NOT NULL,     -- created | approved | file_changed | accepted | kept_previous | relinked | pages | renamed | file
        detail TEXT NOT NULL DEFAULT '{}')""")
    c.execute("""CREATE TABLE IF NOT EXISTS pf_sync_log (
        id INTEGER PRIMARY KEY, ts TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL,
        added INTEGER NOT NULL DEFAULT 0, updated INTEGER NOT NULL DEFAULT 0, skipped INTEGER NOT NULL DEFAULT 0,
        detail TEXT NOT NULL DEFAULT '[]')""")


def _m20(c):
    """Portfolio Studio, part 2: portfolios and their sequence of pages, named revisions, covers, additional pages,
    the Atlas master templates and the export history. Templates are portfolios marked as template. New tables only."""
    c.execute("""CREATE TABLE IF NOT EXISTS pf_portfolios (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
        recipient TEXT NOT NULL DEFAULT '', purpose TEXT NOT NULL DEFAULT '',
        settings TEXT NOT NULL DEFAULT '{}',       -- page size, numbering, spreads, atlas, export, cover fields (JSON)
        status TEXT NOT NULL DEFAULT 'active',     -- active | archived
        is_template INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS pf_items (
        id INTEGER PRIMARY KEY, portfolio_id INTEGER NOT NULL REFERENCES pf_portfolios(id) ON DELETE CASCADE,
        sort INTEGER NOT NULL DEFAULT 0,
        kind TEXT NOT NULL,                        -- cover_front | atlas | toc | extra | project | blank | cover_back
        version_id INTEGER REFERENCES pf_versions(id) ON DELETE SET NULL,   -- kind project
        ref_id INTEGER,                            -- cover id or additional page id
        pages TEXT NOT NULL DEFAULT 'null',        -- project: page selection for this portfolio (null = the version's)
        options TEXT NOT NULL DEFAULT '{}',        -- numbering, new spread, placement, visibility (JSON)
        created_at TEXT NOT NULL)""")
    c.execute("CREATE INDEX IF NOT EXISTS pf_items_p ON pf_items(portfolio_id, sort)")
    c.execute("""CREATE TABLE IF NOT EXISTS pf_revisions (
        id INTEGER PRIMARY KEY, portfolio_id INTEGER NOT NULL REFERENCES pf_portfolios(id) ON DELETE CASCADE,
        name TEXT NOT NULL, ts TEXT NOT NULL, auto INTEGER NOT NULL DEFAULT 0,
        snapshot TEXT NOT NULL,                    -- the portfolio and its items as JSON
        pages INTEGER, ranges TEXT NOT NULL DEFAULT '{}')""")
    c.execute("""CREATE TABLE IF NOT EXISTS pf_covers (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, side TEXT NOT NULL DEFAULT 'front',   -- front | back | either
        kind TEXT NOT NULL,                        -- pdf | image | design
        file TEXT NOT NULL DEFAULT '',             -- managed copy inside Data/Portfolio Studio/covers
        page INTEGER NOT NULL DEFAULT 0, design TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS pf_extra_pages (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL DEFAULT 'custom',
        version_label TEXT NOT NULL DEFAULT '',    -- several versions of one item share its name
        kind TEXT NOT NULL,                        -- pdf | image | text | blank
        file TEXT NOT NULL DEFAULT '', pages TEXT NOT NULL DEFAULT 'null', design TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS pf_atlas_templates (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, folder TEXT NOT NULL,       -- inside Data/Portfolio Studio/atlas
        source TEXT NOT NULL DEFAULT '', map TEXT NOT NULL DEFAULT '{}',
        master_sha256 TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL, deleted_at TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS pf_exports (
        id INTEGER PRIMARY KEY, portfolio_id INTEGER REFERENCES pf_portfolios(id) ON DELETE SET NULL,
        kind TEXT NOT NULL,                        -- single | spread | indd | idml
        path TEXT NOT NULL, size INTEGER, sha256 TEXT, pages INTEGER,
        manifest TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, deleted_at TEXT)""")


def _m21(c):
    """Cover Library details (dr/coverlib.py): where an imported cover came from (file, page or artboard, date), its
    version, page size, notes such as outdated dates, an editable working copy, archiving; and matching front and
    back cover sets. New tables only; pf_covers is unchanged."""
    c.execute("""CREATE TABLE IF NOT EXISTS pf_cover_info (
        cover_id INTEGER PRIMARY KEY REFERENCES pf_covers(id) ON DELETE CASCADE,
        source_file TEXT NOT NULL DEFAULT '', source_page INTEGER, source_artboard TEXT NOT NULL DEFAULT '',
        source_modified TEXT NOT NULL DEFAULT '', also_in TEXT NOT NULL DEFAULT '[]',
        version_label TEXT NOT NULL DEFAULT '', w_mm REAL, h_mm REAL,
        notes TEXT NOT NULL DEFAULT '[]',          -- outdated dates or text, quality warnings (JSON list)
        working_copy TEXT NOT NULL DEFAULT '',     -- an editable copy (never the original)
        import_key TEXT,                           -- SHA-256 of the imported PDF, so an import runs only once
        archived_at TEXT)""")
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS pf_cover_info_key ON pf_cover_info(import_key)")
    c.execute("""CREATE TABLE IF NOT EXISTS pf_cover_sets (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL,
        front_id INTEGER REFERENCES pf_covers(id) ON DELETE SET NULL,
        back_id INTEGER REFERENCES pf_covers(id) ON DELETE SET NULL,
        source TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, archived_at TEXT, deleted_at TEXT)""")


def _m22(c):
    """CV & Resume Builder (dr/cv.py): the master professional profile (one row),
    its entries with sources, verification, visibility and relevance, the history of changes, the audit of the user's own CV
    files with its open questions, CV documents (versions) with their selections and layout, revisions and exports.
    New tables only; nothing existing changes. Projects are not copied: an entry points at pf_projects by Atlas ID."""
    c.execute("""CREATE TABLE IF NOT EXISTS cv_profile (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        name TEXT NOT NULL DEFAULT '', preferred_name TEXT NOT NULL DEFAULT '', headline TEXT NOT NULL DEFAULT '',
        location TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '',
        links TEXT NOT NULL DEFAULT '[]',          -- [{label, url, show}]
        sources TEXT NOT NULL DEFAULT '[]', verify TEXT NOT NULL DEFAULT 'unverified',
        updated_at TEXT NOT NULL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS cv_entries (
        id INTEGER PRIMARY KEY, key TEXT UNIQUE,   -- stable key from the audit import, NULL for entries typed later
        section TEXT NOT NULL,                     -- education | professional | teaching | research | publications | ...
        title TEXT NOT NULL DEFAULT '', org TEXT NOT NULL DEFAULT '', location TEXT NOT NULL DEFAULT '',
        start TEXT NOT NULL DEFAULT '', end_ TEXT NOT NULL DEFAULT '',   -- 'YYYY' or 'YYYY-MM'
        ongoing INTEGER NOT NULL DEFAULT 0, date_text TEXT NOT NULL DEFAULT '',   -- shown instead of the dates when set
        description TEXT NOT NULL DEFAULT '', bullets TEXT NOT NULL DEFAULT '[]', url TEXT NOT NULL DEFAULT '',
        atlas_id TEXT NOT NULL DEFAULT '',         -- linked Project Atlas record (the Atlas stays the authority)
        extra TEXT NOT NULL DEFAULT '{}',          -- section fields: authors, venue, pub_status, degree, gpa, email ...
        team TEXT NOT NULL DEFAULT '',
        verify TEXT NOT NULL DEFAULT 'unverified', -- unverified | consistent | conflict | verified (only the user sets verified)
        verify_note TEXT NOT NULL DEFAULT '', verified_at TEXT,
        visibility TEXT NOT NULL DEFAULT 'show',   -- show | hide (hidden entries are never offered to a document by default)
        relevance TEXT NOT NULL DEFAULT '[]',      -- tags: academic, professional, research, teaching, phd, firm ...
        sources TEXT NOT NULL DEFAULT '[]',        -- keys of cv_sources
        sort INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, archived_at TEXT)""")
    c.execute("CREATE INDEX IF NOT EXISTS cv_entries_s ON cv_entries(section, sort)")
    c.execute("""CREATE TABLE IF NOT EXISTS cv_sources (
        id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, label TEXT NOT NULL, path TEXT NOT NULL DEFAULT '',
        date TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '')""")
    c.execute("""CREATE TABLE IF NOT EXISTS cv_changes (
        id INTEGER PRIMARY KEY, ts TEXT NOT NULL, entity TEXT NOT NULL, entity_id INTEGER,
        field TEXT NOT NULL, old TEXT, new TEXT,
        origin TEXT NOT NULL DEFAULT 'manual')     -- manual | audit | document (approved from a document) | atlas
        """)
    c.execute("CREATE INDEX IF NOT EXISTS cv_changes_e ON cv_changes(entity, entity_id)")
    c.execute("""CREATE TABLE IF NOT EXISTS cv_audit (
        id INTEGER PRIMARY KEY, kind TEXT NOT NULL,   -- conflict | missing | outdated | check | error
        entry_key TEXT NOT NULL DEFAULT '', field TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL,
        options TEXT NOT NULL DEFAULT '[]', recommended TEXT NOT NULL DEFAULT '', sources TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'open',       -- open | resolved | dismissed
        resolution TEXT NOT NULL DEFAULT '', resolved_at TEXT, created_at TEXT NOT NULL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS cv_docs (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL,
        kind TEXT NOT NULL,                        -- academic | professional | resume_ats | resume_visual | research | teaching
        target_kind TEXT NOT NULL DEFAULT '', target TEXT NOT NULL DEFAULT '', target_text TEXT NOT NULL DEFAULT '',
        template TEXT NOT NULL DEFAULT 'academic', settings TEXT NOT NULL DEFAULT '{}', content TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL DEFAULT 'draft',      -- draft | final | archived
        frozen TEXT,                               -- final: the data it was finalised with (profile, entries, Atlas)
        finalized_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS cv_doc_revisions (
        id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES cv_docs(id) ON DELETE CASCADE,
        ts TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', auto INTEGER NOT NULL DEFAULT 0, snapshot TEXT NOT NULL)""")
    c.execute("CREATE INDEX IF NOT EXISTS cv_doc_revisions_d ON cv_doc_revisions(doc_id, ts)")
    c.execute("""CREATE TABLE IF NOT EXISTS cv_templates (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL,
        kind TEXT NOT NULL DEFAULT 'resume',       -- academic | professional | resume (what the file was made for)
        family TEXT NOT NULL DEFAULT 'unsupported', -- line | block | unsupported (how entries are laid out)
        source_path TEXT NOT NULL, source_mtime TEXT NOT NULL DEFAULT '', also_at TEXT NOT NULL DEFAULT '[]',
        sha256 TEXT NOT NULL UNIQUE,               -- the original's content; the copy must match it
        copy_rel TEXT NOT NULL,                    -- the copy inside Data/CV/templates (the original is never written)
        reference_pdf TEXT NOT NULL DEFAULT '',    -- the user's own PDF of the same file, for visual comparison
        info TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL DEFAULT 'ready', note TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL, archived_at TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS cv_template_defaults (
        kind TEXT PRIMARY KEY,                     -- a document kind (academic, professional, resume_ats ...)
        template_id INTEGER NOT NULL REFERENCES cv_templates(id) ON DELETE CASCADE)""")
    c.execute("""CREATE TABLE IF NOT EXISTS cv_exports (
        id INTEGER PRIMARY KEY, doc_id INTEGER REFERENCES cv_docs(id) ON DELETE SET NULL,
        kind TEXT NOT NULL,                        -- pdf | pdf_small | pdf_ai | docx | txt | package | portfolio_page
        path TEXT NOT NULL, size INTEGER, sha256 TEXT, pages INTEGER,
        checks TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL)""")


MIGRATIONS = [_m1, _m2, _m3, _m4, _m5, _m6, _m7, _m8, _m9, _m10, _m11, _m12, _m13, _m14, _m15, _m16, _m17, _m18, _m19, _m20, _m21, _m22]


# Migrations that need an explicit opt-in for an existing database (none in this edition). A new database gets every
# migration. Kept so that a module can be introduced to existing data only after a backup and the user's consent.
GATED = {}


def gate_open(number):
    flag = GATED.get(number)
    if not flag:
        return True
    return os.environ.get("DR_PORTFOLIO_ENABLE") == "1" or os.path.exists(os.path.join(os.path.dirname(_db_path), flag))


def target_version(current):
    """The highest version this database may reach now."""
    if current == 0:
        return len(MIGRATIONS)
    for n in range(current + 1, len(MIGRATIONS) + 1):
        if not gate_open(n):
            return n - 1
    return len(MIGRATIONS)


def pending_migrations():
    """True when an existing database is about to be upgraded (used to make a safety backup first)."""
    v = conn().execute("PRAGMA user_version").fetchone()[0]
    return 0 < v < target_version(v)


def migrate():
    """Runs the migrations this database has not seen yet. Each one runs inside a transaction together with its
    version number: when it fails, nothing of it stays and the next start tries again. (Migrations 1 to 15 use
    executescript, which ends that transaction early; they only create tables and columns on a fresh or older
    database. From 16 on, migrations use single statements and are all-or-nothing.)"""
    c = conn()
    v = c.execute("PRAGMA user_version").fetchone()[0]
    for i, m in enumerate(MIGRATIONS[v:target_version(v)], start=v + 1):
        with write_lock:
            c.execute("BEGIN IMMEDIATE")
            try:
                m(c)
                c.execute(f"PRAGMA user_version={i}")
                if c.in_transaction:
                    c.execute("COMMIT")
            except BaseException:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise
    return len(MIGRATIONS)


def schema_version():
    return val("PRAGMA user_version")


def log(level, message, folder_id=None, path=None):
    insert("index_log", {"ts": now(), "level": level, "folder_id": folder_id, "path": path, "message": message})
    run("DELETE FROM index_log WHERE id < (SELECT MAX(id) FROM index_log) - 5000")
