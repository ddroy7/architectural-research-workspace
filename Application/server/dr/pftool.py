"""Calls the macOS helper tools/pftool.swift (built once with swiftc, cached like pdftext)."""
import hashlib
import json
import os
import subprocess
import tempfile

_TOOL = {"path": None, "error": None}
SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "pftool.swift")


def path():
    if _TOOL["path"]:
        return _TOOL["path"]
    with open(SRC, "rb") as f:
        tag = hashlib.sha1(f.read()).hexdigest()[:10]
    folder = os.path.join(tempfile.gettempdir(), "research-workspace-tools")
    os.makedirs(folder, exist_ok=True)
    out = os.path.join(folder, "pftool-" + tag)
    if not os.path.exists(out):
        tmp = f"{out}.{os.getpid()}.tmp"      # own name per process: two processes may build at the same time
        r = subprocess.run(["swiftc", "-O", "-o", tmp, SRC], capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            _TOOL["error"] = "The macOS helper could not be built (Apple's Command Line Tools are needed): " + r.stderr[-300:]
            raise RuntimeError(_TOOL["error"])
        os.replace(tmp, out)                    # atomic: a reader sees the old file or the whole new one
    _TOOL["path"] = out
    return out


def available():
    try:
        path()
        return True
    except Exception:
        return False


def call(cmd, req=None, timeout=600):
    r = subprocess.run([path(), cmd], input=json.dumps(req or {}).encode(), capture_output=True, timeout=timeout)
    try:
        out = json.loads(r.stdout or b"{}")
    except ValueError:
        raise RuntimeError(f"pftool {cmd} gave no answer: {r.stderr[-300:]!r}")
    if isinstance(out, dict) and out.get("error"):
        raise RuntimeError(f"pftool {cmd}: {out['error']}")
    return out


_fonts = {}


def fonts():
    if "list" not in _fonts:
        _fonts["list"] = call("fonts")["fonts"]
    return _fonts["list"]


def measure(font, size_pt, texts):
    return call("measure", {"font": font, "size_pt": size_pt, "texts": list(texts)})["widths_mm"]


def overlay(out, pages):
    """pages: [{w_mm, h_mm, ops}] -> writes `out`, returns the list of substituted fonts."""
    return call("overlay", {"out": out, "pages": pages}).get("substituted", [])
