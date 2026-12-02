"""Where things live on disk.

ResearchWorkspace/            <- ROOT
    Application/          source code and the built interface
    Data/                 research.db (everything you create) ; location can be changed
    Backups/  Exports/  Logs/
    storage.json          optional pointer written when the Data folder is moved
"""
import json
import os

ROOT = os.environ.get("DR_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
_POINTER = os.path.join(ROOT, "storage.json")


def data_dir():
    if os.environ.get("DR_DATA"):
        return os.environ["DR_DATA"]
    try:
        with open(_POINTER) as f:
            return json.load(f)["data_dir"]
    except (OSError, ValueError, KeyError):
        return os.path.join(ROOT, "Data")


def pointer():
    """The Data folder named in storage.json, or None when there is no such file (then Data sits in ROOT)."""
    if os.environ.get("DR_DATA"):
        return None
    try:
        with open(_POINTER) as f:
            return json.load(f)["data_dir"]
    except (OSError, ValueError, KeyError):
        return None


def set_data_dir(path):
    tmp = _POINTER + ".tmp"                           # written whole or not at all
    with open(tmp, "w") as f:
        json.dump({"data_dir": path}, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, _POINTER)


def db_path():
    return os.path.join(data_dir(), "research.db")


def sub(name):
    p = os.path.join(ROOT, name)
    os.makedirs(p, exist_ok=True)
    return p


def tail(path, lines):
    try:
        with open(path, "r", errors="replace") as f:
            return "".join(f.readlines()[-lines:])
    except OSError:
        return ""
