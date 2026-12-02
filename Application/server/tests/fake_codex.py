#!/usr/bin/env python3
"""A stand-in for the Codex command line tool, for the automated tests only. It never contacts anyone.
It answers `--version`, `login status`, `features list` and `exec`, and records how it was called."""
import json
import os
import sys

a = sys.argv[1:]
log = os.environ.get("FAKE_CODEX_LOG")
if a[:1] == ["--version"]:
    print("codex-cli 9.9.9-fake")
elif a[:2] == ["login", "status"]:
    print("Not logged in" if os.path.exists(os.environ.get("FAKE_CODEX_LOGGED_OUT", "/nonexistent")) else "Logged in using ChatGPT")
elif a[:2] == ["features", "list"]:
    for f in ("shell_tool", "unified_exec", "apps", "plugins", "browser_use", "memories", "something_else"):
        print(f"{f:36} stable             true")
elif a[:1] == ["exec"]:
    prompt = sys.stdin.read()
    out = a[a.index("-o") + 1]
    schema = json.load(open(a[a.index("--output-schema") + 1])) if "--output-schema" in a else None
    if log:
        with open(log, "a") as f:
            f.write(json.dumps({"args": a, "prompt": prompt, "schema": schema, "cwd": os.getcwd(), "cwd_files": sorted(os.listdir("."))}) + "\n")
    print(json.dumps({"type": "thread.started", "thread_id": "fake"}))
    if "FAIL PLEASE" in prompt:
        print(json.dumps({"type": "error", "message": "The fake model refuses this request."}))
        sys.exit(1)
    if "USE A TOOL" in prompt:
        print(json.dumps({"type": "item.completed", "item": {"type": "command_execution", "command": "ls"}}))
    if schema and "type" in schema.get("properties", {}):
        text = json.dumps({"type": "report", "reason": "DEMO reason from the fake Codex"})
    else:
        text = "DEMO answer from the fake Codex that rests on the first passage [S1]."
    with open(out, "w") as f:
        f.write(text)
    print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 1234, "output_tokens": 21}}))
else:
    sys.exit(2)
