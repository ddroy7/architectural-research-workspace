"""Minimal HTTP layer on the Python standard library: routing, JSON, static files, access checks."""
import json
import mimetypes
import os
import re
import secrets
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROUTES = []
config = {"static_dir": None, "token": None, "port": 8710, "dev": False, "log": None}


class HttpError(Exception):
    def __init__(self, status, message, extra=None):
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra or {}


class Response:
    def __init__(self, body=b"", status=200, ctype="application/octet-stream", headers=None, file=None):
        self.body, self.status, self.ctype, self.headers, self.file = body, status, ctype, headers or {}, file


def route(method, pattern):
    def deco(fn):
        ROUTES.append((method, re.compile("^" + pattern + "$"), fn))
        return fn
    return deco


class Request:
    def __init__(self, handler, params, query, body):
        self.handler, self.params, self.query, self.body = handler, params, query, body

    def int(self, name, default=None):
        v = self.query.get(name)
        try:
            return int(v) if v not in (None, "") else default
        except ValueError:
            raise HttpError(400, f"Invalid number for '{name}'")


def load_token(data_dir):
    p = os.path.join(data_dir, "session.key")
    if not os.path.exists(p):
        with open(p, "w") as f:
            f.write(secrets.token_urlsafe(32))
        os.chmod(p, 0o600)
    with open(p) as f:
        return f.read().strip()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ResearchWorkspace"

    def log_message(self, fmt, *args):
        pass

    # ---- access control: loopback host names only, same-origin writes, session cookie for the API
    def _allowed_hosts(self):
        p = config["port"]
        return {f"localhost:{p}", f"127.0.0.1:{p}", f"[::1]:{p}"}

    def _check_access(self, is_api):
        host = (self.headers.get("Host") or "").lower()
        if host not in self._allowed_hosts() and not config["dev"]:
            raise HttpError(403, "Forbidden host")
        if not is_api or config["dev"]:
            return
        origin = self.headers.get("Origin")
        if origin and origin.lower() not in {"http://" + h for h in self._allowed_hosts()}:
            raise HttpError(403, "Cross-origin request refused")
        cookies = dict(c.strip().split("=", 1) for c in (self.headers.get("Cookie") or "").split(";") if "=" in c)
        if not secrets.compare_digest(cookies.get("dr_session", ""), config["token"]):
            raise HttpError(403, "Missing session. Reload the page.")

    def _send(self, status, body, ctype, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status, obj):
        self._send(status, json.dumps(obj).encode(), "application/json; charset=utf-8", {"Cache-Control": "no-store"})

    def _file(self, path, ctype=None, headers=None):
        size = os.path.getsize(path)
        ctype = ctype or mimetypes.guess_type(path)[0] or "application/octet-stream"
        start, end, status = 0, size - 1, 200
        rng = self.headers.get("Range")
        m = re.match(r"bytes=(\d*)-(\d*)$", rng or "")
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            if start > end or start >= size:
                return self._send(416, b"", ctype, {"Content-Range": f"bytes */{size}"})
            status = 206
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("X-Content-Type-Options", "nosniff")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 16, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def _static(self, path):
        root = os.path.realpath(config["static_dir"])
        rel = urllib.parse.unquote(path).lstrip("/") or "index.html"
        full = os.path.realpath(os.path.join(root, rel))
        if not full.startswith(root + os.sep) or not os.path.isfile(full):
            full = os.path.join(root, "index.html")
        if not os.path.isfile(full):
            return self._send(503, b"The interface has not been built. See README (web/dist is missing).", "text/plain")
        if full.endswith("index.html"):
            cookie = f"dr_session={config['token']}; Path=/; HttpOnly; SameSite=Strict"
            return self._file(full, "text/html; charset=utf-8", {"Set-Cookie": cookie, "Cache-Control": "no-store"})
        cache = "public, max-age=31536000, immutable" if "/assets/" in full else "no-cache"
        self._file(full, headers={"Cache-Control": cache})

    def _handle(self):
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        is_api = path.startswith("/api/")
        try:
            # The body is read before anything can refuse the request. On a connection that stays open, an unread
            # body would be taken for the beginning of the next request, and that request (a save) would fail.
            try:
                length = max(0, int(self.headers.get("Content-Length") or 0))
            except ValueError:
                length = 0
                self.close_connection = True
            raw = self.rfile.read(length) if length else b""
            self._check_access(is_api)
            if not is_api:
                if self.command not in ("GET", "HEAD"):
                    raise HttpError(405, "Method not allowed")
                return self._static(path)
            method = "GET" if self.command == "HEAD" else self.command
            for m, rx, fn in ROUTES:
                mt = rx.match(path)
                if m == method and mt:
                    body = {}
                    if raw:
                        try:
                            body = json.loads(raw)
                        except ValueError:
                            raise HttpError(400, "Body must be JSON")
                    query = {k: v[-1] for k, v in urllib.parse.parse_qs(parsed.query).items()}
                    res = fn(Request(self, mt.groupdict(), query, body))
                    if isinstance(res, Response):
                        if res.file:
                            return self._file(res.file, res.ctype, res.headers)
                        return self._send(res.status, res.body, res.ctype, res.headers)
                    return self._json(200, res if res is not None else {"ok": True})
            raise HttpError(404, "Not found")
        except HttpError as e:
            self._json(e.status, {**getattr(e, "extra", {}), "error": e.message})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            if config["log"]:
                config["log"](traceback.format_exc())
            try:
                self._json(500, {"error": f"Internal error: {e}"})
            except Exception:
                pass

    do_GET = do_POST = do_PATCH = do_DELETE = do_PUT = do_HEAD = _handle


def make_server(host, port):
    ThreadingHTTPServer.daemon_threads = True
    return ThreadingHTTPServer((host, port), Handler)
