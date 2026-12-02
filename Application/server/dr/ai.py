"""Optional AI (Phase 3). Off by default. Standard library only.

Principles:
- On-device first. The default provider is Ollama on this computer (loopback address only). External providers
  (OpenAI, Anthropic) work only when the user chose one, typed a key, and switched local-only mode off.
- Source-grounded. The model gets numbered passages from the library. Document and page of every passage come
  from the database, never from the model. After each answer the citations and quotations are checked by code.
- Nothing is applied by itself. Classification, keywords and summaries become suggestions that the user approves
  or rejects; graph relations become unapproved "AI suggestion" edges.
- Every model call is logged with duration, tokens and cost (local calls cost nothing).
"""
import hashlib
import json
import operator
import os
import platform
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from array import array

from . import db, exports, paths
from .api import DOC_TYPES, fts_query, need
from .web import HttpError, route

# Default local models (Ollama). The assistant is off until the user turns it on.
DEFAULTS = {"enabled": False, "provider": "ollama", "chat_model": "gemma4:12b-it-qat", "embed_model": "embeddinggemma:300m",
            "openai_model": "", "anthropic_model": "claude-opus-5-5", "codex_model": "", "top_k": 8}
PROVIDERS = ["ollama", "browser", "codex", "openai", "anthropic"]
KEYED = ("openai", "anthropic")                   # external providers that need an API key typed by the user
EXTERNAL = KEYED + ("codex",)                     # everything that sends text to another company
EMBED_DIM = 256                                   # EmbeddingGemma vectors are cut to this length (it is trained for that)
CHUNK_CHARS, CHUNK_OVERLAP = 1100, 150

# Model facts as listed on ollama.com in late 2026 (download size in GB). Shown as candidates only;
# nothing is downloaded by the application without the user's click.
CANDIDATES = [
    {"model": "gemma4:e4b-it-qat", "gb": 6.1, "role": "chat", "min_ram": 12, "note": "Smallest sensible Gemma 4. Fast, lighter answers."},
    {"model": "gemma4:12b-it-qat", "gb": 7.2, "role": "chat", "min_ram": 16, "note": "Middle size. Likely the best balance on 16 to 32 GB."},
    {"model": "gemma4:26b-a4b-it-qat", "gb": 16, "role": "chat", "min_ram": 24, "note": "Large. Needs most of a 24 GB Mac while it runs; comfortable from 32 GB."},
    {"model": "gemma4:31b-it-qat", "gb": 19, "role": "chat", "min_ram": 36, "note": "Largest. For 36 GB and more."},
    {"model": "embeddinggemma:300m", "gb": 0.62, "role": "embed", "min_ram": 8, "note": "Semantic search. Small and fast on any Apple Silicon Mac."},
]


def conf():
    return {**DEFAULTS, **(db.get_setting("ai", {}) or {})}


def ollama_url():
    """Always a loopback address: the on-device provider cannot be pointed at another computer."""
    url = os.environ.get("DR_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    host = urllib.parse.urlsplit(url).hostname or ""
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise HttpError(400, "The local AI address must be on this computer (127.0.0.1)")
    return url


def _on():
    c = conf()
    if not c["enabled"]:
        raise HttpError(400, "AI is switched off. Turn it on in Settings, AI.")
    return c


def _http(url, body=None, headers=None, timeout=600):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


# ------------------------------------------------------------------ keys of optional external providers

def _keys_path():
    return os.path.join(paths.data_dir(), "ai_keys.json")   # outside the database, so not inside backups or exports


def _keys():
    try:
        with open(_keys_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_keys(k):
    p = _keys_path()
    with open(p, "w") as f:
        json.dump(k, f)
    os.chmod(p, 0o600)


# ------------------------------------------------------------------ providers

def _log(task, provider, model, t0, tin=None, tout=None, ok=1, cost=0.0):
    db.insert("ai_runs", {"ts": db.now(), "task": task, "provider": provider, "model": model, "input_tokens": tin,
                          "output_tokens": tout, "ms": int((time.time() - t0) * 1000), "cost_usd": cost, "ok": ok})


def ollama_state():
    try:
        v = _http(ollama_url() + "/api/version", timeout=2).get("version", "")
        models = [{"name": m["name"], "gb": round(m.get("size", 0) / 1e9, 2)} for m in _http(ollama_url() + "/api/tags", timeout=4).get("models", [])]
        try:
            loaded = [{"name": m["name"], "gb": round(m.get("size", 0) / 1e9, 2)} for m in _http(ollama_url() + "/api/ps", timeout=4).get("models", [])]
        except Exception:
            loaded = []
        return {"reachable": True, "version": v, "models": models, "loaded": loaded}
    except HttpError:
        raise
    except Exception:
        return {"reachable": False, "version": "", "models": [], "loaded": [],
                "installed": bool(shutil.which("ollama") or os.path.exists("/Applications/Ollama.app"))}


def chat(messages, task, schema=None, provider=None, model=None, max_tokens=2000):
    """One model call. Returns the text. `schema` (a JSON schema) asks for JSON output where the provider supports it."""
    c = _on()
    provider = provider or c["provider"]
    t0 = time.time()
    if provider == "browser":
        raise HttpError(400, "The browser's built-in model runs inside the browser. This task needs the local model (Ollama).")
    if provider in EXTERNAL and db.get_setting("local_only", True):
        raise HttpError(400, "Local-only mode is on. An external AI provider would send your text to another company. "
                             "Turn local-only mode off in Settings, Privacy, if you want that.")
    try:
        if provider == "ollama":
            model = model or c["chat_model"]
            if not model:
                raise HttpError(400, "No local model is chosen. Choose one in Settings, AI.")
            body = {"model": model, "messages": messages, "stream": False, "think": False,
                    "options": {**CHAT_OPTIONS, "num_predict": max_tokens}}
            if schema:
                body["format"] = schema
            r = _http(ollama_url() + "/api/chat", body)
            text = (r.get("message") or {}).get("content", "")
            _log(task, provider, model, t0, r.get("prompt_eval_count"), r.get("eval_count"))
        elif provider == "codex":
            text, model, tin, tout = codex_chat(messages, schema, model or c.get("codex_model") or "")
            _log(task, provider, model, t0, tin, tout)
        elif provider == "openai":
            key = _keys().get("openai")
            model = model or c["openai_model"]
            if not key or not model:
                raise HttpError(400, "OpenAI needs an API key and a model name in Settings, AI.")
            r = _http(os.environ.get("DR_OPENAI_URL", "https://api.openai.com/v1") + "/chat/completions",
                      {"model": model, "messages": messages}, {"Authorization": "Bearer " + key}, timeout=300)
            text = r["choices"][0]["message"]["content"] or ""
            u = r.get("usage") or {}
            _log(task, provider, model, t0, u.get("prompt_tokens"), u.get("completion_tokens"))
        elif provider == "anthropic":
            key = _keys().get("anthropic")
            model = model or c["anthropic_model"]
            if not key or not model:
                raise HttpError(400, "Anthropic needs an API key and a model name in Settings, AI.")
            system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
            body = {"model": model, "max_tokens": 16000, "messages": [m for m in messages if m["role"] != "system"]}
            if system:
                body["system"] = system
            r = _http(os.environ.get("DR_ANTHROPIC_URL", "https://api.anthropic.com") + "/v1/messages", body,
                      {"x-api-key": key, "anthropic-version": "2023-06-01"}, timeout=600)
            if r.get("stop_reason") == "refusal":
                raise HttpError(502, "The model declined this request.")
            text = "".join(b.get("text", "") for b in r.get("content", []) if b.get("type") == "text")
            u = r.get("usage") or {}
            _log(task, provider, model, t0, u.get("input_tokens"), u.get("output_tokens"))
        else:
            raise HttpError(400, "Unknown AI provider")
    except HttpError:
        raise
    except urllib.error.HTTPError as e:
        _log(task, provider, model or "", t0, ok=0)
        detail = e.read()[:300].decode("utf-8", "replace")
        raise HttpError(502, f"The AI provider answered with an error ({e.code}): {detail}")
    except Exception as e:
        _log(task, provider, model or "", t0, ok=0)
        where = "Ollama is not running on this computer. Start Ollama and try again." if provider == "ollama" else f"{provider} could not be reached"
        raise HttpError(502, f"{where} ({e})")
    return text.strip(), provider, model


# ------------------------------------------------------------------ ChatGPT through the Codex tool (no API key)

CODEX_PLACES = ["/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex", "/Applications/Codex.app/Contents/Resources/codex"]
# Everything that would let the model act on the computer is switched off: it gets text and returns text.
CODEX_OFF = ["shell_tool", "unified_exec", "unified_exec_tty", "apps", "plugins", "remote_plugin", "browser_use", "browser_use_external",
             "browser_use_full_cdp_access", "computer_use", "image_generation", "memories", "multi_agent", "hooks", "goals", "in_app_browser",
             "in_app_local_automation", "tool_suggest", "skill_search", "sleep_tool", "view_image", "code_mode_host", "worktrees"]
_codex = {"at": 0.0, "state": None}


def codex_bin():
    """The Codex command line tool that comes with the ChatGPT or Codex application, or one on the PATH."""
    forced = os.environ.get("DR_CODEX_BIN")
    if forced:
        return forced if os.path.exists(forced) else None
    return next((p for p in CODEX_PLACES + [shutil.which("codex") or ""] if p and os.path.exists(p)), None)


def codex_state(fresh=False):
    """Is the tool there, which version, is it signed in, and which model the Codex application is set to.
    The sign-in itself stays with the tool: Research Workspace never reads or stores its credentials."""
    if _codex["state"] and not fresh and time.time() - _codex["at"] < 60:
        return _codex["state"]
    st = {"found": False, "path": "", "version": "", "signed_in": False, "default_model": "", "features": []}
    exe = codex_bin()
    if exe:
        st.update(found=True, path=exe)
        try:
            run = lambda *a: subprocess.run([exe, *a], capture_output=True, text=True, timeout=20)
            st["version"] = (run("--version").stdout or "").strip().replace("codex-cli ", "")
            login = run("login", "status")
            st["signed_in"] = "logged in" in ((login.stdout or "") + (login.stderr or "")).lower()
            st["features"] = [l.split()[0] for l in (run("features", "list").stdout or "").splitlines() if l.split()]
        except Exception as e:
            st["error"] = str(e)[:200]
        try:
            with open(os.path.join(os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex"), "config.toml")) as f:
                m = re.search(r'^\s*model\s*=\s*"([^"]+)"', f.read(), re.M)      # only this one line is read
                st["default_model"] = m.group(1) if m else ""
        except OSError:
            pass
    _codex.update(at=time.time(), state=st)
    return st


def _strict_schema(s):
    """OpenAI's structured output wants every object closed and every property required."""
    if isinstance(s, dict):
        s = {k: _strict_schema(v) for k, v in s.items()}
        if s.get("type") == "object" and isinstance(s.get("properties"), dict):
            s["additionalProperties"] = False
            s["required"] = list(s["properties"])
        return s
    return [_strict_schema(x) for x in s] if isinstance(s, list) else s


def codex_chat(messages, schema=None, model=""):
    """One answer from ChatGPT through `codex exec`, using the user's ChatGPT sign-in instead of an API key.
    Runs in an empty temporary folder, read-only, without the user's Codex configuration, connectors or tools."""
    import tempfile
    st = codex_state()
    if not st["found"]:
        raise HttpError(400, "The Codex tool was not found. It comes with the ChatGPT application for Mac (or the Codex application).")
    if not st["signed_in"]:
        raise HttpError(400, "Codex is not signed in. Open the ChatGPT or Codex application and sign in, then try again.")
    model = model or st["default_model"]
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    turns = [m for m in messages if m["role"] != "system"]
    prompt = ("You are used as a plain text model inside a research application. Do not use any tools, do not run commands, "
              "do not read or write files, do not browse. Answer only from the text given here.\n\n"
              + (f"INSTRUCTIONS\n{system}\n\n" if system else "")
              + "\n\n".join(("EARLIER QUESTION\n" if m["role"] == "user" else "EARLIER ANSWER\n") + m["content"] for m in turns[:-1])
              + ("\n\n" if len(turns) > 1 else "") + "REQUEST\n" + turns[-1]["content"])
    work = tempfile.mkdtemp(prefix="dr-codex-")
    try:
        out = os.path.join(work, "answer.txt")
        cmd = [st["path"], "exec", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check", "-s", "read-only",
               "-C", work, "--color", "never", "--json", "-o", out, "-c", 'model_reasoning_effort="low"']
        if model:
            cmd += ["-m", model]
        for f in CODEX_OFF:
            if f in st["features"]:
                cmd += ["--disable", f]
        if schema:
            with open(os.path.join(work, "schema.json"), "w") as f:
                json.dump(_strict_schema(schema), f)
            cmd += ["--output-schema", os.path.join(work, "schema.json")]
        try:
            r = subprocess.run(cmd + ["-"], input=prompt, capture_output=True, text=True, timeout=600, cwd=work)
        except subprocess.TimeoutExpired:
            raise HttpError(502, "Codex did not answer within ten minutes")
        tin = tout = None
        err, used_tool = "", False
        for line in (r.stdout or "").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("type") == "turn.completed":
                u = e.get("usage") or {}
                tin, tout = u.get("input_tokens"), u.get("output_tokens")
            elif e.get("type") in ("error", "turn.failed"):
                err = str(e.get("message") or (e.get("error") or {}).get("message") or "")[:400]
            elif (e.get("item") or {}).get("type") in ("command_execution", "mcp_tool_call", "file_change", "web_search"):
                used_tool = True
        if used_tool:                                # should be impossible with the tools switched off; never accept such an answer
            raise HttpError(502, "Codex tried to use a tool although tools are switched off. The answer was discarded.")
        if r.returncode != 0 or not os.path.exists(out):
            raise HttpError(502, "Codex could not answer: " + (err or (r.stderr or "").strip()[-300:] or "unknown error"))
        with open(out) as f:
            return f.read().strip(), model or "Codex default model", tin, tout
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _json_reply(text):
    """Parses a JSON object from a model reply, also when it is wrapped in a code fence."""
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        return json.loads(m.group(0)) if m else None
    except ValueError:
        return None


# ------------------------------------------------------------------ embeddings and the semantic index

def _unit(v, dim=None):
    v = list(v[:dim] if dim else v)
    n = sum(x * x for x in v) ** 0.5 or 1.0
    return array("f", (x / n for x in v))


def embed(texts, kind, model=None, title=""):
    """Unit vectors for texts. kind: 'query' or 'document'. EmbeddingGemma expects a short task prefix; for a
    document passage the prefix carries the document's title, which measurably improves the ranking."""
    model = model or conf()["embed_model"]
    if not model:
        raise HttpError(400, "No embedding model is chosen. Choose one in Settings, AI.")
    gemma = "embeddinggemma" in model
    if gemma:
        name = re.sub(r"[|\n]+", " ", title or "").strip()[:200] or "none"
        texts = [("task: search result | query: " + t) if kind == "query" else (f"title: {name} | text: " + t) for t in texts]
    t0 = time.time()
    try:
        r = _http(ollama_url() + "/api/embed", {"model": model, "input": texts, "truncate": True})
    except Exception as e:
        _log("embed", "ollama", model, t0, ok=0)
        raise HttpError(502, f"The embedding model could not be reached. Is Ollama running? ({e})")
    _log("embed", "ollama", model, t0, r.get("prompt_eval_count"), 0)
    return [_unit(v, EMBED_DIM if gemma else None) for v in r["embeddings"]]


def chunks_of(text):
    """Cuts one page into overlapping passages at paragraph or sentence ends."""
    text = re.sub(r"[ \t]+", " ", text or "").strip()
    out, at = [], 0
    while at < len(text):
        end = min(len(text), at + CHUNK_CHARS)
        if end < len(text):
            cut = max(text.rfind("\n", at + 400, end), text.rfind(". ", at + 400, end))
            if cut > 0:
                end = cut + 1
        piece = text[at:end].strip()
        if len(piece) >= 40 or not out:
            out.append(piece)
        if end >= len(text):
            break
        at = max(end - CHUNK_OVERLAP, at + 1)
    return [c for c in out if c]


job = {"running": False, "stop": False, "done": 0, "total": 0, "current": "", "error": "", "chunks": 0, "seconds": 0.0}
_cache = {"key": None, "rows": []}


def _doc_sig(doc_id):
    h = hashlib.sha1(b"v2 title in prefix:" + (db.val("SELECT COALESCE(title,'') FROM documents WHERE id=?", (doc_id,)) or "").encode())
    for p in db.q("SELECT text FROM pages WHERE doc_id=? ORDER BY page_index", (doc_id,)):
        h.update(p["text"].encode("utf-8", "replace"))
    return h.hexdigest()


def _index_run(model):
    t0 = time.time()
    try:
        docs = db.q("""SELECT d.id, d.title, d.filename FROM documents d WHERE d.excluded=0
            AND EXISTS (SELECT 1 FROM pages p WHERE p.doc_id=d.id AND length(p.text) > 0) ORDER BY d.id""")
        job.update(total=len(docs), done=0, chunks=0, error="")
        for d in docs:
            if job["stop"]:
                break
            job["current"] = d["title"] or d["filename"] or ""
            sig = _doc_sig(d["id"])
            old = db.one("SELECT model, sig FROM ai_index WHERE doc_id=?", (d["id"],))
            if not (old and old["model"] == model and old["sig"] == sig):
                rows = [(p["page_index"], i, c) for p in db.q("SELECT page_index, text FROM pages WHERE doc_id=? ORDER BY page_index", (d["id"],))
                        for i, c in enumerate(chunks_of(p["text"]))]
                vecs = []
                for i in range(0, len(rows), 16):
                    if job["stop"]:
                        break
                    vecs += embed([r[2] for r in rows[i:i + 16]], "document", model, d["title"] or "")
                if job["stop"]:
                    break
                with db.tx():
                    c = db.conn()
                    c.execute("DELETE FROM ai_chunks WHERE doc_id=?", (d["id"],))
                    for (pi, ci, text), v in zip(rows, vecs):
                        c.execute("INSERT INTO ai_chunks(doc_id, page_index, chunk_index, text, model, dim, vec) VALUES(?,?,?,?,?,?,?)",
                                  (d["id"], pi, ci, text, model, len(v), v.tobytes()))
                    c.execute("""INSERT INTO ai_index(doc_id, model, sig, n_chunks, indexed_at) VALUES(?,?,?,?,?)
                        ON CONFLICT(doc_id) DO UPDATE SET model=excluded.model, sig=excluded.sig, n_chunks=excluded.n_chunks,
                        indexed_at=excluded.indexed_at""", (d["id"], model, sig, len(rows), db.now()))
                job["chunks"] += len(rows)
            job["done"] += 1
    except HttpError as e:
        job["error"] = e.message
    except Exception as e:
        job["error"] = str(e)
    finally:
        job.update(running=False, stop=False, current="", seconds=round(time.time() - t0, 1))
        _cache["key"] = None
        db.close()


def index_stats():
    model = conf()["embed_model"]
    return {"documents_with_text": db.val("SELECT COUNT(DISTINCT doc_id) FROM pages p JOIN documents d ON d.id=p.doc_id WHERE d.excluded=0 AND length(p.text)>0"),
            "documents_indexed": db.val("SELECT COUNT(*) FROM ai_index WHERE model=?", (model,)),
            "chunks": db.val("SELECT COUNT(*) FROM ai_chunks WHERE model=?", (model,)),
            "other_models": db.val("SELECT COUNT(*) FROM ai_index WHERE model!=?", (model,)), "job": dict(job)}


def _vectors(model):
    key = (model, db.val("SELECT COUNT(*) || ':' || COALESCE(MAX(id),0) FROM ai_chunks WHERE model=?", (model,)))
    if _cache["key"] != key:
        rows = []
        for r in db.conn().execute("SELECT id, doc_id, page_index, vec FROM ai_chunks WHERE model=?", (model,)):
            v = array("f")
            v.frombytes(r["vec"])
            rows.append((r["id"], r["doc_id"], r["page_index"], v))
        _cache.update(key=key, rows=rows)
    return _cache["rows"]


# ------------------------------------------------------------------ retrieval (semantic and keyword, fused)

def _scope(project, doc_ids):
    if doc_ids:
        return {int(x) for x in doc_ids}
    if project:
        return {r["doc_id"] for r in db.q("SELECT doc_id FROM project_documents WHERE project_id=?", (project,))}
    return None


STOP = set("the and for are was were has have had not but with from this that these those what which when where who whom how why did does "
           "its their there they them than then into about over under after before during between also can could would should may might "
           "been being much many more most some any all each per such very out off get got one two".split())


def retrieve(query, k=8, project=None, doc_ids=None, semantic=True, pages=None):
    """The k passages that fit the question best. Each carries its document and page from the database.
    `pages` = (first, last) page index limits the search inside the given documents."""
    scope = _scope(project, doc_ids)
    in_pages = (lambda pi: True) if not pages else (lambda pi: pages[0] <= pi <= pages[1])
    ranked = {}                                    # (doc_id, page_index, text) -> [score, how]
    model = conf()["embed_model"]
    sem_error = ""
    if semantic and model and db.val("SELECT COUNT(*) FROM ai_chunks WHERE model=?", (model,)):
        try:
            qv = embed([query], "query", model)[0]
            scored = [(sum(map(operator.mul, qv, v)), cid) for cid, did, pi, v in _vectors(model)
                      if (scope is None or did in scope) and in_pages(pi) and len(v) == len(qv)]
            scored.sort(reverse=True)
            for rank, (score, cid) in enumerate(scored[:30]):
                c = db.one("SELECT doc_id, page_index, text FROM ai_chunks WHERE id=?", (cid,))
                ranked[(c["doc_id"], c["page_index"], c["text"])] = [1 / (20 + rank), "meaning", round(score, 3)]
        except HttpError as e:
            sem_error = e.message
    words = [w for w in re.findall(r"[^\W_]{3,}", query.lower()) if w not in STOP]
    word_weight = 0.4 if ranked else 1.0          # measured: meaning ranks better than words; words break ties and catch exact terms
    if words and db.has_fts5():
        fq = " OR ".join('"' + w + '"' for w in dict.fromkeys(words))
        try:
            limit = ""
            if scope is not None and len(scope) <= 500:
                limit = " AND p.doc_id IN (%s)" % (",".join(str(int(x)) for x in scope) or "NULL")
            hits = db.q(f"""SELECT p.doc_id, p.page_index, p.text FROM pages_fts JOIN pages p ON p.id=pages_fts.rowid
                WHERE pages_fts MATCH ?{limit} ORDER BY bm25(pages_fts) LIMIT 200""", (fq,))
        except Exception:
            hits = []
        rank = 0
        for p in hits:
            if (scope is not None and p["doc_id"] not in scope) or not in_pages(p["page_index"]):
                continue
            if rank >= 30:
                break
            best = max(chunks_of(p["text"]) or [""], key=lambda c: sum(c.lower().count(w) for w in words))
            key = next((kk for kk in ranked if kk[0] == p["doc_id"] and kk[1] == p["page_index"] and kk[2][:200] == best[:200]), None)
            if key:
                ranked[key][0] += word_weight / (20 + rank)
                ranked[key][1] = "meaning and words"
            else:
                ranked[(p["doc_id"], p["page_index"], best)] = [word_weight / (20 + rank), "words", None]
            rank += 1
    top = sorted(ranked.items(), key=lambda kv: -kv[1][0])[:k]
    out = []
    for n, ((did, pi, text), (score, how, sim)) in enumerate(top, 1):
        d = db.one("SELECT id, title, filename, authors, year, ext FROM documents WHERE id=?", (did,))
        if not d:
            continue
        out.append(_source(len(out) + 1, d, pi, text, how, sim))
    return out, sem_error


def _source(n, d, pi, text, how, sim=None):
    """One passage as it is handed to the model and shown to the user. Everything here comes from the database."""
    printed, status = printed_page(d["id"], pi)
    return {"n": n, "doc_id": d["id"], "page_index": pi, "page": pi + 1, "printed_label": printed, "printed_status": status,
            "place": f"PDF page {pi + 1}" if d["ext"] == "pdf" else f"section {pi + 1}",
            "title": d["title"] or d["filename"] or "Untitled", "cite": exports.cite(d) if (d["authors"] or d["year"]) else "",
            "headings": headings_for(d["id"], pi), "text": text, "found_by": how, "similarity": sim}


def printed_page(doc_id, pi):
    """The printed page number and how far it can be trusted: 'verified' only when the user ticked it on a saved
    annotation of that page; 'label' when it is the page label stored in the file; otherwise unknown."""
    v = db.val("SELECT printed_page FROM annotations WHERE doc_id=? AND page_index=? AND printed_verified=1 AND printed_page!='' LIMIT 1", (doc_id, pi))
    if v:
        return v, "verified"
    label = db.val("SELECT label FROM pages WHERE doc_id=? AND page_index=?", (doc_id, pi))
    return (label, "label") if label else ("", "unknown")


# ------------------------------------------------------------------ chapter and section headings (from the file, never from a model)

def outline(doc_id):
    """Headings from the PDF's own outline with their page, read once and kept. Empty when the file has none."""
    rows = db.q("SELECT level, title, page_index FROM doc_outline WHERE doc_id=? ORDER BY seq", (doc_id,))
    if rows:
        return [r for r in rows if r["level"] >= 0]
    d = db.one("""SELECT d.ext, d.rel_path, f.path AS folder FROM documents d LEFT JOIN folders f ON f.id=d.folder_id WHERE d.id=?""", (doc_id,))
    found = []
    if d and d["ext"] == "pdf" and d["folder"]:
        path = os.path.join(d["folder"], d["rel_path"])
        try:
            from pypdf import PdfReader
            r = PdfReader(path, strict=False)

            def walk(items, level):
                for it in items:
                    if isinstance(it, list):
                        walk(it, level + 1)
                    else:
                        try:
                            pi = r.get_destination_page_number(it)
                        except Exception:
                            pi = None
                        title = re.sub(r"\s+", " ", str(getattr(it, "title", "") or "")).strip()
                        if title and pi is not None and pi >= 0:
                            found.append((level, title[:300], pi))
            walk(r.outline, 0)
        except Exception:
            if not os.path.exists(path):
                return []                          # file not reachable now: try again another time
            try:                                   # a protected PDF: ask the PDF engine of macOS instead
                from . import extract
                res = extract._pdf_macos(path) or {}
                found = [(int(e["level"]), re.sub(r"\s+", " ", str(e["title"])).strip()[:300], int(e["page_index"])) for e in res.get("outline", []) if str(e.get("title", "")).strip()]
            except Exception:
                found = []
    with db.tx():
        c = db.conn()
        c.execute("DELETE FROM doc_outline WHERE doc_id=?", (doc_id,))
        for i, (level, title, pi) in enumerate(found or [(-1, "", 0)]):
            c.execute("INSERT INTO doc_outline(doc_id, seq, level, title, page_index) VALUES(?,?,?,?,?)", (doc_id, i, level, title, pi))
    return [{"level": l, "title": t, "page_index": p} for l, t, p in found]


def headings_for(doc_id, pi):
    """The chapter and section headings a page falls under, outermost first."""
    stack = []
    for e in outline(doc_id):
        if e["page_index"] > pi:
            break
        stack = [x for x in stack if x["level"] < e["level"]] + [e]
    return [x["title"] for x in stack]


def chapter_range(doc_id, pi):
    """(title, first page, last page) of the top-level chapter that holds the page, or None without an outline."""
    entries = outline(doc_id)
    if not entries:
        return None
    top = min(e["level"] for e in entries)
    chapters = [e for e in entries if e["level"] == top]
    cur = None
    for i, e in enumerate(chapters):
        if e["page_index"] <= pi:
            cur = (e, chapters[i + 1]["page_index"] - 1 if i + 1 < len(chapters) else None)
    if not cur:
        return None
    last = cur[1] if cur[1] is not None else (db.val("SELECT MAX(page_index) FROM pages WHERE doc_id=?", (doc_id,)) or pi)
    return cur[0]["title"], cur[0]["page_index"], max(last, cur[0]["page_index"])


@route("GET", "/api/documents/(?P<id>\\d+)/outline")
def doc_outline(req):
    did = int(req.params["id"])
    need(db.one("SELECT id FROM documents WHERE id=?", (did,)), "Document")
    pages = db.one("SELECT COUNT(*) AS n, SUM(length(text)>0) AS with_text FROM pages WHERE doc_id=?", (did,))
    d = db.one("SELECT index_state, index_error FROM documents WHERE id=?", (did,))
    return {"entries": outline(did), "pages": pages["n"], "pages_with_text": pages["with_text"] or 0,
            "read_error": d["index_error"] if d["index_state"] == "error" else "",
            "indexed": bool(db.val("SELECT 1 FROM ai_index WHERE doc_id=? AND model=?", (did, conf()["embed_model"])))}


# ------------------------------------------------------------------ grounded answers and the citation check

RULES = ("You are a careful research assistant working only from the numbered sources below. "
         "Rules: 1. Use only what the sources say. If they do not answer the question, say so plainly. "
         "2. After every statement put the source tag it rests on, for example [S2]. Use only tags that exist. "
         "3. Quote wording only if it appears exactly in the source, in double quotation marks, followed by its tag. "
         "4. Never give page numbers, authors, years or titles yourself; the tags carry them. "
         "5. Be concise and do not add knowledge from outside the sources.")


def build_messages(question, sources, history=()):
    block = "\n\n".join(f"[S{s['n']}] {s['title']} ({s['place']})\n{s['text']}" for s in sources)
    msgs = [{"role": "system", "content": RULES}]
    msgs += [{"role": m["role"], "content": m["content"]} for m in history][-6:]
    msgs.append({"role": "user", "content": f"Sources:\n\n{block or '(no passage was found in the library)'}\n\nQuestion: {question}"})
    return msgs


def _flat(t):
    return re.sub(r"\s+", " ", (t or "").replace("“", '"').replace("”", '"').replace("’", "'")).strip().lower()


def tidy_tags(answer):
    """Models often write [S1, S2]. That is the same as [S1][S2]; write it that way so every tag can be linked and checked."""
    return re.sub(r"\[((?:S\d+\s*[,;&]\s*|S\d+\s+and\s+)+S\d+)\]", lambda m: "".join(f"[{t}]" for t in re.findall(r"S\d+", m.group(1))), answer or "")


def check_answer(answer, sources):
    """What can be verified by code: do the tags exist, and does quoted wording really stand in the cited passage."""
    known = {s["n"] for s in sources}
    used = [int(x) for x in re.findall(r"\[S(\d+)\]", answer)]
    invalid = sorted({n for n in used if n not in known})
    quotes = []
    for m in re.finditer(r"[\"“]([^\"”]{15,})[\"”]((?:\s*\[S\d+\])*)", answer):
        tags = [int(x) for x in re.findall(r"\d+", m.group(2))]
        q = _flat(m.group(1)).rstrip(".,;")
        pool = [s for s in sources if s["n"] in tags] or sources
        hit = next((s["n"] for s in pool if q in _flat(s["text"])), None)
        quotes.append({"text": m.group(1), "tags": tags, "found_in": hit,
                       "ok": hit is not None and (not tags or hit in tags)})
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", re.sub(r"\[S\d+\]", lambda x: x.group(0), answer)) if len(s.strip()) > 30]
    uncited = sum(1 for s in sentences if not re.search(r"\[S\d+\]", s))
    return {"cited": sorted(set(used) & known), "invalid_tags": invalid, "quotes": quotes,
            "unverified_quotes": sum(1 for q in quotes if not q["ok"]),
            "sentences": len(sentences), "sentences_without_source": uncited,
            "no_sources": not sources}


def _chat_row(cid):
    c = need(db.one("SELECT c.*, p.name AS project_name FROM ai_chats c LEFT JOIN projects p ON p.id=c.project_id WHERE c.id=?", (cid,)), "Conversation")
    c["messages"] = db.q("SELECT * FROM ai_messages WHERE chat_id=? ORDER BY id", (cid,))
    for m in c["messages"]:
        m["sources"], m["checks"] = json.loads(m["sources"]), json.loads(m["checks"])
    return c


def _chat_for(body):
    t = db.now()
    if body.get("chat_id"):
        need(db.one("SELECT id FROM ai_chats WHERE id=?", (body["chat_id"],)), "Conversation")
        return int(body["chat_id"])
    return db.insert("ai_chats", {"title": (body.get("question") or "")[:80], "project_id": body.get("project") or None,
                                  "created_at": t, "updated_at": t})


def _save_turn(cid, question, answer, sources, provider, model):
    t = db.now()
    answer = tidy_tags(answer)
    checks = check_answer(answer, sources)
    db.insert("ai_messages", {"chat_id": cid, "role": "user", "content": question, "created_at": t})
    db.insert("ai_messages", {"chat_id": cid, "role": "assistant", "content": answer, "sources": json.dumps(sources),
                              "checks": json.dumps(checks), "provider": provider, "model": model, "created_at": t})
    db.update("ai_chats", cid, {"updated_at": t})
    return _chat_row(cid)


def _question(body):
    q = (body.get("question") or "").strip()
    if not q:
        raise HttpError(400, "Type a question")
    return q


@route("POST", "/api/ai/prepare")
def ai_prepare(req):
    """Retrieval only: the passages and the finished prompt. Used when the model runs inside the browser."""
    c = _on()
    q = _question(req.body)
    sources, warn = retrieve(q, int(c["top_k"]), req.body.get("project"), req.body.get("doc_ids"))
    hist = db.q("SELECT role, content FROM ai_messages WHERE chat_id=? ORDER BY id", (req.body["chat_id"],)) if req.body.get("chat_id") else []
    return {"sources": sources, "messages": build_messages(q, sources, hist), "warning": warn}


@route("POST", "/api/ai/ask")
def ai_ask(req):
    c = _on()
    q = _question(req.body)
    sources, warn = retrieve(q, int(c["top_k"]), req.body.get("project"), req.body.get("doc_ids"))
    hist = db.q("SELECT role, content FROM ai_messages WHERE chat_id=? ORDER BY id", (req.body["chat_id"],)) if req.body.get("chat_id") else []
    answer, provider, model = chat(build_messages(q, sources, hist), "conversation")
    out = _save_turn(_chat_for(req.body), q, answer, sources, provider, model)
    out["warning"] = warn
    return out


@route("POST", "/api/ai/chats/save")
def ai_save_browser_turn(req):
    """Stores an answer that the browser's built-in model produced from a prepared prompt. The same checks apply."""
    _on()
    b = req.body
    q = _question(b)
    sources = []
    for src in b.get("sources") or []:             # keep a passage only if it really is the text of that page
        page = db.val("SELECT text FROM pages WHERE doc_id=? AND page_index=?", (src.get("doc_id"), src.get("page_index"))) if isinstance(src, dict) else None
        if page is not None and _flat(str(src.get("text") or "")) in _flat(re.sub(r"[ \t]+", " ", page)):
            sources.append(src)
    t0 = time.time()
    _log("conversation", "browser", str(b.get("model") or "built-in model")[:80], t0 - float(b.get("ms") or 0) / 1000)
    return _save_turn(_chat_for(b), q, str(b.get("answer") or ""), sources, "browser", str(b.get("model") or "built-in model")[:80])


@route("GET", "/api/ai/chats")
def ai_chats(req):
    return db.q("""SELECT c.*, p.name AS project_name, (SELECT COUNT(*) FROM ai_messages m WHERE m.chat_id=c.id) AS n_messages
        FROM ai_chats c LEFT JOIN projects p ON p.id=c.project_id WHERE c.doc_id IS NULL ORDER BY c.updated_at DESC, c.id DESC LIMIT 200""")


@route("GET", "/api/ai/chats/(?P<id>\\d+)")
def ai_chat_get(req):
    return _chat_row(req.params["id"])


@route("DELETE", "/api/ai/chats/(?P<id>\\d+)")
def ai_chat_delete(req):
    db.run("DELETE FROM ai_chats WHERE id=?", (req.params["id"],))


@route("POST", "/api/ai/messages/(?P<id>\\d+)/note")
def ai_message_to_note(req):
    """Keeps an answer as a note. It is labelled AI-generated and unverified, with its sources listed."""
    m = need(db.one("SELECT * FROM ai_messages WHERE id=? AND role='assistant'", (req.params["id"],)), "Answer")
    srcs = json.loads(m["sources"])
    body = (f"> AI-generated ({m['provider']}, {m['model']}), not verified. Check every statement against the page it cites.\n\n"
            f"{m['content']}\n\n## Passages given to the model\n\n" +
            "\n".join(f"- [S{s['n']}] {s['cite'] + '. ' if s['cite'] else ''}{s['title']}, {s['place']}" for s in srcs))
    t = db.now()
    q = db.val("SELECT content FROM ai_messages WHERE chat_id=? AND role='user' AND id<? ORDER BY id DESC LIMIT 1", (m["chat_id"], m["id"]))
    nid = db.insert("notes", {"title": "AI answer: " + (q or "")[:70], "body": body, "kind": "ai", "verified": 0, "created_at": t, "updated_at": t})
    return {"note_id": nid}


@route("GET", "/api/ai/search")
def ai_search(req):
    c = _on()
    q = (req.query.get("q") or "").strip()
    if not q:
        return {"results": [], "warning": ""}
    results, warn = retrieve(q, req.int("k", 12), req.query.get("project"))
    has_index = bool(c["embed_model"] and db.val("SELECT COUNT(*) FROM ai_chunks WHERE model=?", (c["embed_model"],)))
    return {"results": results, "warning": warn or ("" if has_index else "No semantic index yet: results come from word search only.")}


# ------------------------------------------------------------------ document tasks: suggestions the user decides on

def _doc_text(doc_id, limit):
    d = need(db.one("SELECT * FROM documents WHERE id=?", (doc_id,)), "Document")
    pages = db.q("SELECT page_index, text FROM pages WHERE doc_id=? AND length(text)>0 ORDER BY page_index", (doc_id,))
    if not pages:
        raise HttpError(400, "This document has no extracted text, so there is nothing for the model to read")
    out, used = [], 0
    for p in pages:
        if used >= limit:
            break
        t = p["text"][:limit - used]
        out.append((p["page_index"], t))
        used += len(t)
    return d, out, len(pages)


def _suggest(kind, doc_id, payload, provider, model):
    db.run("UPDATE ai_suggestions SET status='rejected', decided_at=? WHERE kind=? AND doc_id=? AND status='pending'", (db.now(), kind, doc_id))
    sid = db.insert("ai_suggestions", {"kind": kind, "doc_id": doc_id, "payload": json.dumps(payload), "provider": provider,
                                       "model": model, "created_at": db.now()})
    return _suggestion(sid)


def _suggestion(sid):
    s = need(db.one("""SELECT s.*, d.title AS doc_title, d.filename AS doc_filename, d.doc_type AS doc_type, d.keywords AS doc_keywords
        FROM ai_suggestions s LEFT JOIN documents d ON d.id=s.doc_id WHERE s.id=?""", (sid,)), "Suggestion")
    s["payload"] = json.loads(s["payload"])
    return s


@route("POST", "/api/ai/documents/(?P<id>\\d+)/classify")
def ai_classify(req):
    d, pages, _ = _doc_text(req.params["id"], 6000)
    text = "\n".join(t for _, t in pages)
    schema = {"type": "object", "properties": {"type": {"type": "string", "enum": DOC_TYPES}, "reason": {"type": "string"}}, "required": ["type", "reason"]}
    reply, provider, model = chat([
        {"role": "system", "content": "You classify research documents. Answer with JSON: {\"type\": one of the allowed types, \"reason\": one short sentence naming what in the text shows it}. Allowed types: " + ", ".join(DOC_TYPES) + ". Use \"unclassified\" when the text does not show the type."},
        {"role": "user", "content": f"File name: {d['filename']}\n\nBeginning of the text:\n{text}"}], "classification", schema, max_tokens=200)
    r = _json_reply(reply) or {}
    if r.get("type") not in DOC_TYPES:
        raise HttpError(502, "The model did not return one of the document types. Nothing was changed.")
    return _suggest("doc_type", d["id"], {"type": r["type"], "reason": str(r.get("reason", ""))[:400], "current": d["doc_type"]}, provider, model)


@route("POST", "/api/ai/documents/(?P<id>\\d+)/keywords")
def ai_keywords(req):
    d, pages, _ = _doc_text(req.params["id"], 12000)
    text = "\n".join(t for _, t in pages)
    schema = {"type": "object", "properties": {"keywords": {"type": "array", "items": {"type": "string"}}}, "required": ["keywords"]}
    reply, provider, model = chat([
        {"role": "system", "content": "You extract keywords from a research text. Answer with JSON: {\"keywords\": [5 to 10 short terms]}. Use only terms that occur in the text, in the wording of the text."},
        {"role": "user", "content": text}], "keywords", schema, max_tokens=300)
    r = _json_reply(reply) or {}
    flat = _flat(text)
    kws = [{"term": str(k).strip()[:80], "in_text": _flat(str(k)) in flat} for k in (r.get("keywords") or []) if str(k).strip()][:12]
    if not kws:
        raise HttpError(502, "The model returned no keywords. Nothing was changed.")
    return _suggest("keywords", d["id"], {"keywords": kws, "current": d["keywords"] or ""}, provider, model)


@route("POST", "/api/ai/documents/(?P<id>\\d+)/summarize")
def ai_summarize(req):
    d, pages, n_pages = _doc_text(req.params["id"], 60000)
    groups, cur, size = [], [], 0
    for pi, t in pages:
        if size + len(t) > 12000 and cur:
            groups.append(cur)
            cur, size = [], 0
        cur.append((pi, t))
        size += len(t)
    if cur:
        groups.append(cur)
    rule = ("Summarise only what the text says. After each statement give the page it comes from in the form [p. N], "
            "using only the page numbers shown in the markers. No outside knowledge, no evaluation.")
    parts, provider, model = [], "", ""
    for g in groups:
        body = "\n\n".join(f"[p. {pi + 1}]\n{t}" for pi, t in g)
        reply, provider, model = chat([{"role": "system", "content": "You summarise part of a research document in 3 to 6 sentences. " + rule},
                                       {"role": "user", "content": body}], "summary", max_tokens=700)
        parts.append(reply)
    summary = parts[0]
    if len(parts) > 1:
        summary, provider, model = chat([{"role": "system", "content": "Combine these partial summaries of one document into one summary of at most 10 sentences. Keep every [p. N] reference exactly as given. " + rule},
                                         {"role": "user", "content": "\n\n".join(parts)}], "summary", max_tokens=900)
    read = {pi + 1 for pi, _ in pages}
    cited = [int(x) for x in re.findall(r"\[p\. ?(\d+)\]", summary)]
    return _suggest("summary", d["id"], {"summary": summary, "pages_read": len(pages), "pages_total": n_pages,
                                         "cited_pages": sorted(set(cited) & read), "invalid_pages": sorted(set(cited) - read),
                                         "place": "PDF page" if d["ext"] == "pdf" else "section"}, provider, model)


@route("GET", "/api/ai/suggestions")
def ai_suggestions(req):
    w, a = ["1=1"], []
    for k in ("status", "kind", "doc_id"):
        if req.query.get(k):
            w.append(f"s.{k}=?")
            a.append(req.query[k])
    return [_suggestion(r["id"]) for r in db.q(f"SELECT s.id FROM ai_suggestions s WHERE {' AND '.join(w)} ORDER BY s.id DESC LIMIT 200", a)]


@route("POST", "/api/ai/suggestions/(?P<id>\\d+)")
def ai_suggestion_decide(req):
    """approve: applies the suggestion and marks where the value came from. reject: keeps the record, changes nothing."""
    s = _suggestion(req.params["id"])
    if s["status"] != "pending":
        raise HttpError(400, "This suggestion was already decided")
    action = req.body.get("action")
    if action not in ("approve", "reject"):
        raise HttpError(400, "Choose approve or reject")
    out = {}
    if action == "approve":
        p, did, t = s["payload"], s["doc_id"], db.now()
        d = need(db.one("SELECT * FROM documents WHERE id=?", (did,)), "Document")
        src = json.loads(d["meta_source"] or "{}")
        if s["kind"] == "doc_type":
            db.update("documents", did, {"doc_type": p["type"], "updated_at": t})
        elif s["kind"] == "keywords":
            chosen = req.body.get("keywords") or [k["term"] for k in p["keywords"]]
            src["keywords"] = "ai"
            db.update("documents", did, {"keywords": "; ".join(str(k) for k in chosen), "meta_source": json.dumps(src), "updated_at": t})
        elif s["kind"] == "summary":
            body = (f"> AI-generated summary ({s['provider']}, {s['model']}), approved for keeping but not verified. "
                    f"It read {p['pages_read']} of {p['pages_total']} pages. Check statements against the pages they cite.\n\n{p['summary']}")
            out["note_id"] = db.insert("notes", {"title": "AI summary: " + (d["title"] or d["filename"] or "")[:70], "body": body, "kind": "ai",
                                                 "verified": 0, "doc_id": did, "created_at": t, "updated_at": t})
    db.update("ai_suggestions", s["id"], {"status": "approved" if action == "approve" else "rejected", "decided_at": db.now()})
    return {**_suggestion(s["id"]), **out}


# ------------------------------------------------------------------ knowledge graph suggestions

@route("POST", "/api/ai/graph-suggest")
def ai_graph_suggest(req):
    """Proposes relations between one source in the graph and the other nodes. A proposal is kept only when the
    model backs it with wording that really stands in the document; it becomes an unapproved AI suggestion."""
    from . import graph
    node = need(db.one("SELECT * FROM kg_nodes WHERE id=?", (req.body.get("node_id"),)), "Node")
    if node["kind"] != "document":
        raise HttpError(400, "Choose a source node. The model reads the text of that document.")
    others = [graph._resolve(n) for n in db.q("SELECT * FROM kg_nodes WHERE id!=?", (node["id"],))]
    others = [n for n in others if not n["missing"]]
    if not others:
        raise HttpError(400, "The graph has no other node to relate this source to")
    d, pages, _ = _doc_text(node["ref_id"], 14000)
    text = "\n\n".join(f"[p. {pi + 1}]\n{t}" for pi, t in pages)
    listing = "\n".join(f"{n['id']}: {n['label']} ({graph.KIND_LABEL[n['kind']]})" for n in others[:60])
    schema = {"type": "object", "properties": {"relations": {"type": "array", "items": {"type": "object", "properties": {
        "target": {"type": "integer"}, "relation": {"type": "string", "enum": list(graph.RELATIONS)}, "quote": {"type": "string"}},
        "required": ["target", "relation", "quote"]}}}, "required": ["relations"]}
    reply, provider, model = chat([
        {"role": "system", "content": "You propose relations between a research document and items of a knowledge graph. Propose a relation only when a sentence of the document shows it, and copy that sentence exactly as the quote. "
                                      "Answer with JSON: {\"relations\": [{\"target\": item number, \"relation\": one of " + ", ".join(graph.RELATIONS) + ", \"quote\": exact sentence from the document}]}. At most 5. An empty list is a good answer when nothing is shown."},
        {"role": "user", "content": f"Items:\n{listing}\n\nDocument: {d['title'] or d['filename']}\n\n{text}"}], "graph suggestions", schema, max_tokens=900)
    r = _json_reply(reply) or {}
    ids = {n["id"] for n in others}
    made, dropped = [], []
    for x in (r.get("relations") or [])[:8]:
        try:
            tid, rel, quote = int(x.get("target")), x.get("relation"), str(x.get("quote") or "").strip()
        except (TypeError, ValueError, AttributeError):
            continue
        why = ("unknown item" if tid not in ids else "unknown relation" if rel not in graph.RELATIONS else
               "no quotation" if len(quote) < 15 else "")
        page = next((pi for pi, t in pages if _flat(quote).rstrip(".") in _flat(t)), None) if not why else None
        if not why and page is None:
            why = "the quoted wording is not in the document"
        if not why and db.one("SELECT id FROM kg_edges WHERE source_id=? AND target_id=? AND relation=?", (node["id"], tid, rel)):
            why = "this relationship already exists"
        if why:
            dropped.append({"target": x.get("target"), "relation": rel, "quote": quote[:200], "why": why})
            continue
        place = f"PDF page {page + 1}" if d["ext"] == "pdf" else f"section {page + 1}"
        eid = db.insert("kg_edges", {"source_id": node["id"], "target_id": tid, "relation": rel, "origin": "ai", "approved": 0,
                                     "note": f"AI suggestion ({model}), not verified. Wording found on {place}: “{quote[:300]}”",
                                     "created_at": db.now()})
        made.append(eid)
    return {"created": made, "dropped": dropped, "model": model}


# ------------------------------------------------------------------ status, settings, hardware, index control

def _sysctl(name):
    try:
        return subprocess.run(["sysctl", "-n", name], capture_output=True, text=True, timeout=3).stdout.strip()
    except Exception:
        return ""


def hardware():
    mem = int(_sysctl("hw.memsize") or 0)
    du = shutil.disk_usage(paths.data_dir())
    return {"chip": _sysctl("machdep.cpu.brand_string") or platform.processor(), "apple_silicon": platform.machine() == "arm64",
            "cores": os.cpu_count(), "memory_gb": round(mem / 2 ** 30) if mem else None, "disk_free_gb": round(du.free / 1e9),
            "macos": platform.mac_ver()[0]}


def recommend(hw, installed):
    """Candidates that fit the memory of this computer. The largest that fits comfortably is marked as first choice
    to test; the final default should follow a real test on this machine."""
    ram = hw["memory_gb"] or 0
    names = {m["name"] for m in installed}
    out = []
    for c in CANDIDATES:
        fits = ram >= c["min_ram"]
        comfortable = c["role"] == "embed" or c["gb"] <= ram * 0.45
        out.append({**c, "fits": fits, "comfortable": fits and comfortable, "installed": c["model"] in names or c["model"] + ":latest" in names})
    chat_ok = [c for c in out if c["role"] == "chat" and c["comfortable"]]
    if chat_ok:
        max(chat_ok, key=lambda c: c["gb"])["first_choice"] = True
    for c in out:
        if c["role"] == "embed" and c["fits"]:
            c["first_choice"] = True
    return out


@route("GET", "/api/ai/status")
def ai_status(req):
    c, o, hw = conf(), ollama_state(), hardware()
    keys = _keys()
    return {"settings": c, "local_only": bool(db.get_setting("local_only", True)), "hardware": hw, "ollama": o,
            "candidates": recommend(hw, o["models"]), "facts_date": "2026-11-27", "index": index_stats(),
            "keys": {p: bool(keys.get(p)) for p in KEYED}, "pull": dict(pull), "codex": codex_state(),
            "pending_suggestions": db.val("SELECT COUNT(*) FROM ai_suggestions WHERE status='pending'"),
            "usage": db.one("""SELECT COUNT(*) AS calls, COALESCE(SUM(input_tokens),0) AS input_tokens, COALESCE(SUM(output_tokens),0) AS output_tokens,
                COALESCE(SUM(cost_usd),0) AS cost_usd, COALESCE(SUM(ms),0) AS ms FROM ai_runs""")}


@route("PATCH", "/api/ai/settings")
def ai_settings(req):
    c = conf()
    for k, v in req.body.items():
        if k not in DEFAULTS:
            continue
        if k == "provider" and v not in PROVIDERS:
            raise HttpError(400, "Unknown AI provider")
        c[k] = bool(v) if k == "enabled" else int(v) if k == "top_k" else str(v).strip()
    if c["provider"] in EXTERNAL and db.get_setting("local_only", True):
        raise HttpError(400, "Local-only mode is on. Turn it off in Settings, Privacy, before choosing an external provider.")
    c["top_k"] = max(3, min(20, c["top_k"]))
    db.set_setting("ai", c)
    return c


@route("POST", "/api/ai/keys")
def ai_keys(req):
    """Stores or removes (empty key) the API key of an optional external provider. The key is never sent back."""
    p = req.body.get("provider")
    if p not in KEYED:
        raise HttpError(400, "Unknown provider")
    k = _keys()
    key = (req.body.get("key") or "").strip()
    if key:
        k[p] = key
    else:
        k.pop(p, None)
    _save_keys(k)
    return {x: bool(k.get(x)) for x in KEYED}


@route("POST", "/api/ai/index")
def ai_index(req):
    c = _on()
    action = req.body.get("action", "start")
    if action == "stop":
        job["stop"] = True
    elif action == "clear":
        if job["running"]:
            raise HttpError(400, "Stop the indexing first")
        db.run("DELETE FROM ai_chunks")
        db.run("DELETE FROM ai_index")
        _cache["key"] = None
    elif not job["running"]:
        if not c["embed_model"]:
            raise HttpError(400, "No embedding model is chosen. Choose one in Settings, AI.")
        embed(["test"], "query", c["embed_model"])          # fail early, with a clear message, when the model is missing
        job.update(running=True, stop=False, error="")
        threading.Thread(target=_index_run, args=(c["embed_model"],), daemon=True).start()
    return index_stats()


pull = {"running": False, "model": "", "error": "", "done": ""}


def _pull_run(model):
    try:
        _http(ollama_url() + "/api/pull", {"model": model, "stream": False}, timeout=6 * 3600)
        pull["done"] = model
    except Exception as e:
        pull["error"] = f"The download of {model} did not finish ({e})"
    finally:
        pull["running"] = False


@route("POST", "/api/ai/pull")
def ai_pull(req):
    """Asks Ollama to download a model. Only after the user confirmed the size in the interface, and never in
    local-only mode, because the download comes from the internet."""
    model = (req.body.get("model") or "").strip()
    if not re.fullmatch(r"[\w.\-]+(:[\w.\-]+)?", model):
        raise HttpError(400, "Give a model name such as gemma4:12b-it-qat")
    if not req.body.get("confirmed"):
        raise HttpError(400, "Confirm the download first")
    if db.get_setting("local_only", True):
        raise HttpError(400, "Local-only mode is on, so Research Workspace does not start downloads. Either turn it off for the "
                             f"download, or type in Terminal: ollama pull {model}")
    if pull["running"]:
        raise HttpError(400, "A download is already running")
    if not ollama_state()["reachable"]:
        raise HttpError(400, "Ollama is not running on this computer")
    pull.update(running=True, model=model, error="", done="")
    threading.Thread(target=_pull_run, args=(model,), daemon=True).start()
    return dict(pull)


CHAT_OPTIONS = {"temperature": 0.2, "num_ctx": 16384}   # one context size for every call, so the model is not reloaded between tasks


def runner_memory_gb():
    """Memory really held by Ollama's model processes right now, read from the system (resident size)."""
    try:
        out = subprocess.run(["ps", "-axo", "rss=,command="], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return None
    kb = [int(l.split(None, 1)[0]) for l in out.splitlines() if re.search(r"llama-server|ollama runner|ollama_llama_server|mlx", l.split(None, 1)[1] if len(l.split(None, 1)) > 1 else "", re.I) and "ollama" in l.lower()]
    return round(sum(kb) / 1048576, 2) if kb else None


@route("POST", "/api/ai/benchmark")
def ai_benchmark(req):
    """A small fixed test of one local model: load time, speed and the memory Ollama reports for it."""
    _on()
    model = (req.body.get("model") or conf()["chat_model"]).strip()
    if not model:
        raise HttpError(400, "Choose a model to test")
    t0 = time.time()
    try:
        r = _http(ollama_url() + "/api/chat", {"model": model, "stream": False, "think": False, "options": {**CHAT_OPTIONS, "num_predict": 200},
                                              "messages": [{"role": "user", "content": "Explain in about 120 words why page references matter in research writing."}]})
    except Exception as e:
        raise HttpError(502, f"The model could not be run ({e})")
    _log("benchmark", "ollama", model, t0, r.get("prompt_eval_count"), r.get("eval_count"))
    ev, ed = r.get("eval_count") or 0, (r.get("eval_duration") or 0) / 1e9
    loaded = next((m for m in ollama_state()["loaded"] if m["name"].split(":")[0] == model.split(":")[0]), None)
    return {"model": model, "seconds": round(time.time() - t0, 1), "load_seconds": round((r.get("load_duration") or 0) / 1e9, 1),
            "output_tokens": ev, "tokens_per_second": round(ev / ed, 1) if ed else None,
            "memory_gb": runner_memory_gb() or (loaded["gb"] if loaded else None), "text": (r.get("message") or {}).get("content", "")[:600]}


@route("GET", "/api/ai/usage")
def ai_usage(req):
    return {"by_task": db.q("""SELECT task, provider, model, COUNT(*) AS calls, SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens,
                ROUND(AVG(ms)) AS avg_ms, SUM(cost_usd) AS cost_usd, SUM(1-ok) AS failed FROM ai_runs GROUP BY task, provider, model ORDER BY MAX(id) DESC"""),
            "recent": db.q("SELECT * FROM ai_runs ORDER BY id DESC LIMIT 50"),
            "note": "Local models cost nothing per call. For external providers the token counts are recorded; prices are not "
                    "stored in the application, so the cost column stays at 0 and the provider's own bill is the reference."}


# ------------------------------------------------------------------ document assistant (the reader's chat panel)

DOC_RULES = ("You help a researcher read a document. You are given numbered passages of it, each with its page. "
             "Answer only from these passages. Reply with JSON: "
             "{\"sufficient\": true or false, \"answer\": \"a direct answer in 1 to 5 sentences\", "
             "\"evidence\": [{\"source\": passage number, \"quote\": \"wording copied exactly from that passage\", "
             "\"relation\": \"one sentence on how this wording supports the answer\"}], "
             "\"interpretation\": \"optional: your own reading that goes beyond the wording, or an empty string\"}. "
             "Rules: copy every quote character for character from the passage with that number, never from memory and never shortened with dots. "
             "Give 1 to 4 quotes. Do not state page numbers, headings, authors or titles; they are added from the library. "
             "If the passages do not contain enough to answer, set sufficient to false, say so in the answer, and give no evidence. "
             "Keep what the author says (answer and quotes) apart from what you conclude yourself (interpretation).")
DOC_SCHEMA = {"type": "object", "properties": {
    "sufficient": {"type": "boolean"}, "answer": {"type": "string"},
    "evidence": {"type": "array", "items": {"type": "object", "properties": {
        "source": {"type": "integer"}, "quote": {"type": "string"}, "relation": {"type": "string"}}, "required": ["source", "quote", "relation"]}},
    "interpretation": {"type": "string"}}, "required": ["sufficient", "answer", "evidence", "interpretation"]}
MODES = {"ask": "{q}",
         "explain": "Explain this passage in plain language, staying close to what it says: {q}",
         "summarize": "Summarise what these passages say. {q}",
         "means": "What does the author mean here? {q}",
         "compare": "Compare the arguments the author makes about this within the document: {q}"}
SCOPES = ["selection", "page", "range", "chapter", "document", "documents", "library"]


def _letters(text):
    """Letters and digits only, lower case, with the position of each in the original text. Used to compare a quotation
    with the source without being misled by spacing, line breaks, hyphens or typographic quotation marks."""
    import unicodedata
    out, pos = [], []
    for i, ch in enumerate(text or ""):
        for c in unicodedata.normalize("NFKD", ch):
            if c.isalnum():
                out.append(c.lower())
                pos.append(i)
    return "".join(out), pos


def locate(quote, text):
    """Where a quotation stands in a text: (start, end) of the original wording, or None if it is not there."""
    q, _ = _letters(quote)
    t, pos = _letters(text)
    if len(q) < 10:
        return None
    at = t.find(q)
    if at < 0:
        return None
    return pos[at], pos[at + len(q) - 1] + 1


def _doc(doc_id):
    return need(db.one("SELECT id, title, filename, authors, year, ext, index_state, index_error FROM documents WHERE id=?", (doc_id,)), "Document")


def scope_sources(question, scope, k):
    """The passages for a question, by the scope the reader chose. Returns (sources, facts about the scope)."""
    kind = scope.get("kind") or "document"
    if kind not in SCOPES:
        raise HttpError(400, "Unknown scope")
    info = {"kind": kind, "label": "", "no_text_pages": 0, "pages_in_scope": 0, "warning": ""}
    if kind == "library":
        src, warn = retrieve(question, k, scope.get("project"))
        info.update(label="Entire research library", warning=warn)
        return src, info
    if kind == "documents":
        ids = [int(x) for x in scope.get("doc_ids") or []]
        if not ids:
            raise HttpError(400, "Choose at least one document")
        src, warn = retrieve(question, k, doc_ids=ids)
        info.update(label=f"{len(ids)} selected documents", warning=warn)
        return src, info
    d = _doc(scope.get("doc_id"))
    total = db.one("SELECT COUNT(*) AS n, COALESCE(SUM(length(text)>0),0) AS t FROM pages WHERE doc_id=?", (d["id"],))
    if not total["t"]:
        if d["index_state"] == "error":
            raise HttpError(400, f"The text of this document could not be read: {d['index_error']} Nothing was sent to the model. "
                                 "Use Re-index in the Info tab to try again.")
        raise HttpError(400, "This document has no extractable text. If it is a scanned book or paper, it needs OCR (text recognition) "
                             "before the assistant can read it. Research Workspace has no OCR built in. Nothing was sent to the model.")
    lo, hi, title = 0, 10 ** 9, ""
    if kind == "page":
        lo = hi = int(scope.get("page", 0))
        info["label"] = f"PDF page {lo + 1}" if d["ext"] == "pdf" else f"section {lo + 1}"
    elif kind == "range":
        lo, hi = int(scope.get("from", 0)), int(scope.get("to", 0))
        if lo > hi:
            lo, hi = hi, lo
        info["label"] = f"pages {lo + 1} to {hi + 1}"
    elif kind == "chapter":
        ch = chapter_range(d["id"], int(scope.get("page", 0)))
        if not ch:
            raise HttpError(400, "This file has no chapter outline, so the current chapter is not known. Use a page range instead.")
        title, lo, hi = ch
        info["label"] = f"chapter “{title}” (pages {lo + 1} to {hi + 1})"
    elif kind == "selection":
        lo = hi = int(scope.get("page", 0))
        info["label"] = f"selected passage on page {lo + 1}"
    else:
        info["label"] = "this document"
    rows = db.q("SELECT page_index, text FROM pages WHERE doc_id=? AND page_index BETWEEN ? AND ? ORDER BY page_index", (d["id"], lo, hi))
    info["pages_in_scope"] = len(rows)
    info["no_text_pages"] = sum(1 for r in rows if not r["text"].strip())
    if rows and info["no_text_pages"] == len(rows):
        raise HttpError(400, f"The {info['label']} has no extractable text (it looks scanned). It needs OCR before the assistant can read it. "
                             "Nothing was sent to the model.")
    sources = []
    if kind == "selection":
        sel = re.sub(r"\s+", " ", str(scope.get("text") or "")).strip()
        if len(sel) < 3:
            raise HttpError(400, "Select some text in the document first")
        s = _source(1, d, lo, sel[:6000], "your selection")
        s["selection"] = True
        sources.append(s)
    size = sum(len(r["text"]) for r in rows)
    if kind in ("page", "selection") or size <= 9000:
        for r in rows:
            for c in chunks_of(r["text"]):
                if len(sources) < 14:
                    sources.append(_source(len(sources) + 1, d, r["page_index"], c, "in scope"))
    else:
        found, warn = retrieve(question, k, doc_ids=[d["id"]], pages=(lo, hi) if kind != "document" else None)
        info["warning"] = warn
        sources += found
        for i, s in enumerate(sources, 1):
            s["n"] = i
    if kind not in ("page", "selection") and conf()["embed_model"] and not db.val("SELECT 1 FROM ai_index WHERE doc_id=? AND model=?", (d["id"], conf()["embed_model"])):
        info["warning"] = info["warning"] or "This document is not in the index for search by meaning yet, so passages were found by word search only."
    return sources, info


def verify_evidence(items, sources):
    """Keeps only quotations that really stand in the passage they name. The stored wording is taken from the
    source text itself, not from the model, together with its position on the page for highlighting."""
    by = {s["n"]: s for s in sources}
    kept, dropped = [], []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        quote = str(it.get("quote") or "").strip()
        try:
            n = int(it.get("source"))
        except (TypeError, ValueError):
            n = None
        src = by.get(n)
        span = locate(quote, src["text"]) if src else None
        if not span:                               # right wording, wrong passage number: accept it where it really stands
            for s in sources:
                span = locate(quote, s["text"])
                if span:
                    src = s
                    break
        if not span:
            dropped.append({"quote": quote[:300], "why": "not found word for word in the passages" if len(quote) >= 10 else "too short to check"})
            continue
        exact = src["text"][span[0]:span[1]]
        if any(e["quote"] == exact and e["doc_id"] == src["doc_id"] and e["page_index"] == src["page_index"] for e in kept):
            continue
        page_text = db.val("SELECT text FROM pages WHERE doc_id=? AND page_index=?", (src["doc_id"], src["page_index"])) or ""
        at = locate(exact, page_text)
        kept.append({"n": src["n"], "doc_id": src["doc_id"], "page_index": src["page_index"], "page": src["page"], "place": src["place"],
                     "title": src["title"], "cite": src["cite"], "headings": src["headings"],
                     "printed_label": src["printed_label"], "printed_status": src["printed_status"],
                     "quote": exact, "start": at[0] if at else None, "end": at[1] if at else None,
                     "relation": str(it.get("relation") or "").strip()[:600]})
    return kept, dropped


def _doc_message(row):
    row["sources"], row["checks"] = json.loads(row["sources"]), json.loads(row["checks"])
    row["evidence"], row["meta"] = json.loads(row.get("evidence") or "[]"), json.loads(row.get("meta") or "{}")
    return row


def _doc_chat(cid):
    c = need(db.one("SELECT * FROM ai_chats WHERE id=?", (cid,)), "Conversation")
    c["messages"] = [_doc_message(m) for m in db.q("SELECT * FROM ai_messages WHERE chat_id=? ORDER BY id", (cid,))]
    return c


@route("POST", "/api/ai/doc-ask")
def ai_doc_ask(req):
    """A question about the open document (or a wider scope). The answer is shown with quotations that were found
    word for word in the extracted text; anything else the model offered as a quotation is removed."""
    c = _on()
    b = req.body
    scope = b.get("scope") or {}
    mode = b.get("mode") if b.get("mode") in MODES else "ask"
    q = (b.get("question") or "").strip()
    if not q and mode == "ask":
        raise HttpError(400, "Type a question")
    if scope.get("kind") == "selection" and not q:
        q = "the selected passage [S1]"
    sources, info = scope_sources(q or "main argument", scope, max(int(c["top_k"]), 10))
    task = MODES[mode].format(q=q)
    hist = []
    if b.get("chat_id"):
        need(db.one("SELECT id FROM ai_chats WHERE id=?", (b["chat_id"],)), "Conversation")
        hist = [{"role": m["role"], "content": m["content"]} for m in db.q("SELECT role, content FROM ai_messages WHERE chat_id=? ORDER BY id", (b["chat_id"],))][-4:]
    block = "\n\n".join(f"[S{s['n']}] ({s['place']}{', the passage the reader selected' if s.get('selection') else ''})\n{s['text']}" for s in sources)
    msgs = [{"role": "system", "content": DOC_RULES}] + hist + [{"role": "user", "content": f"Passages:\n\n{block}\n\nTask: {task}"}]
    t0 = time.time()
    reply, provider, model = chat(msgs, "document question", DOC_SCHEMA, max_tokens=1400)
    r = _json_reply(reply)
    parsed = isinstance(r, dict) and isinstance(r.get("answer"), str)
    if parsed:
        answer, interp = r["answer"].strip(), str(r.get("interpretation") or "").strip()
        evidence, dropped = verify_evidence(r.get("evidence"), sources)
        sufficient = bool(r.get("sufficient", True))
    else:                                          # a model that did not keep to the format: keep its text, verify what it quoted
        answer, interp, sufficient = reply, "", True
        evidence, dropped = verify_evidence([{"source": (x["tags"] or [0])[0], "quote": x["text"], "relation": ""} for x in check_answer(reply, sources)["quotes"]], sources)
    meta = {"scope": info, "mode": mode, "sufficient": sufficient, "dropped": dropped, "interpretation": interp, "format_kept": parsed,
            "seconds": round(time.time() - t0, 1), "unsupported": sufficient and not evidence}
    t = db.now()
    cid = b.get("chat_id") or db.insert("ai_chats", {"title": (q or mode)[:80], "doc_id": scope.get("doc_id") or None, "created_at": t, "updated_at": t})
    db.insert("ai_messages", {"chat_id": cid, "role": "user", "content": task, "meta": json.dumps({"scope": info, "mode": mode}), "created_at": t})
    db.insert("ai_messages", {"chat_id": cid, "role": "assistant", "content": answer, "sources": json.dumps(sources), "checks": "{}",
                              "evidence": json.dumps(evidence), "meta": json.dumps(meta), "provider": provider, "model": model, "created_at": t})
    db.update("ai_chats", cid, {"updated_at": t})
    return _doc_chat(cid)


@route("POST", "/api/ai/doc-passages")
def ai_doc_passages(req):
    """Where is a topic discussed? Real passages with page and headings, grouped by chapter. No text is generated."""
    _on()
    q = (req.body.get("query") or "").strip()
    if not q:
        raise HttpError(400, "Type a topic or select a passage")
    scope = dict(req.body.get("scope") or {})
    if scope.get("kind") in ("selection", "page"):
        scope["kind"] = "document"                # "find related passages" looks through the whole document
    sources, info = scope_sources(q, scope, 16)
    groups = {}
    for s in sources:
        key = (s["doc_id"], s["headings"][0] if s["headings"] else "")
        g = groups.setdefault(key, {"doc_id": s["doc_id"], "title": s["title"], "chapter": key[1], "pages": [], "passages": []})
        g["passages"].append(s)
        if s["page"] not in g["pages"]:
            g["pages"].append(s["page"])
    for g in groups.values():
        g["pages"].sort()
    return {"passages": sources, "reading_list": list(groups.values()), "scope": info}


@route("GET", "/api/ai/doc-chats")
def ai_doc_chats(req):
    return db.q("""SELECT c.id, c.title, c.updated_at, (SELECT COUNT(*) FROM ai_messages m WHERE m.chat_id=c.id) AS n_messages
        FROM ai_chats c WHERE c.doc_id=? ORDER BY c.updated_at DESC, c.id DESC LIMIT 50""", (req.query.get("doc_id"),))


@route("GET", "/api/ai/doc-chats/(?P<id>\\d+)")
def ai_doc_chat_get(req):
    return _doc_chat(req.params["id"])


@route("POST", "/api/ai/messages/(?P<id>\\d+)/evidence-note")
def ai_evidence_note(req):
    """Saves an answer of the document assistant as a research note, keeping the author's words and the AI's apart."""
    m = _doc_message(need(db.one("SELECT * FROM ai_messages WHERE id=? AND role='assistant'", (req.params["id"],)), "Answer"))
    chat_row = db.one("SELECT * FROM ai_chats WHERE id=?", (m["chat_id"],))
    q = db.val("SELECT content FROM ai_messages WHERE chat_id=? AND role='user' AND id<? ORDER BY id DESC LIMIT 1", (m["chat_id"], m["id"])) or ""
    out = [f"> Saved from the document assistant ({m['provider']}, {m['model']}). The quotations were checked word for word against the "
           "extracted text. The answer and the explanations are AI-generated and not verified.", "", f"**Question:** {q}", "",
           "## Answer (AI-generated, not verified)", "", m["content"], "", "## Supporting quotations (the author's words)", ""]
    for e in m["evidence"]:
        where = [e["cite"] + "." if e["cite"] else "", e["title"] + ","] + ([" > ".join(e["headings"]) + ","] if e["headings"] else []) + [e["place"]]
        if e["printed_label"]:
            where.append(f", printed p. {e['printed_label']} ({'verified by me' if e['printed_status'] == 'verified' else 'page label in the file, not verified'})")
        out += [f"> “{e['quote']}”", "", " ".join(x for x in where if x).replace(" ,", ","), ""]
        if e["relation"]:
            out += [f"AI explanation of the link: {e['relation']}", ""]
    if not m["evidence"]:
        out += ["No quotation could be verified in the text.", ""]
    if m["meta"].get("interpretation"):
        out += ["## AI interpretation (not the author's words)", "", m["meta"]["interpretation"], ""]
    t = db.now()
    first = m["evidence"][0] if m["evidence"] else None
    nid = db.insert("notes", {"title": "Reading question: " + q[:70], "body": "\n".join(out), "kind": "ai", "verified": 0,
                              "doc_id": (first or {}).get("doc_id") or chat_row["doc_id"], "page_index": (first or {}).get("page_index"),
                              "created_at": t, "updated_at": t})
    return {"note_id": nid}
