#!/bin/bash
# Stops Research Workspace if it is running. Your data is saved continuously, so stopping is always safe.

PORT="${DR_PORT:-8710}"
FOUND=0
for PID in $(lsof -nP -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null); do
  if ps -o command= -p "$PID" | grep -q "Application/server/main.py"; then
    kill "$PID" && FOUND=1
  fi
done
if [ $FOUND -eq 1 ]; then
  echo "Research Workspace has been stopped."
else
  echo "Research Workspace is not running (nothing of it is listening on port $PORT)."
fi
[ -t 0 ] && [ -z "$DR_NO_PAUSE" ] && read -n 1 -s -r -p "Press any key to close."
echo
