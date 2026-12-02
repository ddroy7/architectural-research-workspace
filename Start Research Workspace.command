#!/bin/bash
# Research Workspace launcher. Double-click this file to start the application.
# It finds Python 3.11 or newer, starts the local server and opens your browser at http://localhost:8710
# Keep the Terminal window open while you work. Close it (or press Ctrl+C) to stop.

DIR="$(cd "$(dirname "$0")" && pwd)"
MAIN="$DIR/Application/server/main.py"

ok() { [ -x "$1" ] && "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; }

PY=""
for c in \
  "$(command -v python3.14 2>/dev/null)" "$(command -v python3.13 2>/dev/null)" \
  "$(command -v python3.12 2>/dev/null)" "$(command -v python3.11 2>/dev/null)" \
  "/opt/homebrew/bin/python3" "/usr/local/bin/python3" \
  "/Library/Frameworks/Python.framework/Versions/Current/bin/python3" \
  "$(command -v python3 2>/dev/null)" "/usr/bin/python3"
do
  if [ -n "$c" ] && ok "$c"; then PY="$c"; break; fi
done

echo "Research Workspace"
echo "------------------"
if [ -z "$PY" ]; then
  echo "Python 3.11 or newer was not found on this Mac."
  echo
  echo "Install it once from https://www.python.org/downloads/ (the macOS installer),"
  echo "then double-click this file again. Nothing else needs to be installed."
  echo
  read -n 1 -s -r -p "Press any key to close."
  exit 1
fi
if [ ! -f "$MAIN" ]; then
  echo "Cannot find $MAIN"
  echo "Keep this file inside the repository folder, next to the Application folder."
  read -n 1 -s -r -p "Press any key to close."
  exit 1
fi
echo "Using $("$PY" --version 2>&1) at $PY"
echo
"$PY" "$MAIN" "$@"
STATUS=$?
if [ $STATUS -ne 0 ]; then
  echo
  echo "Research Workspace stopped with an error (code $STATUS). See Logs/server.log in this folder."
  read -n 1 -s -r -p "Press any key to close."
fi
