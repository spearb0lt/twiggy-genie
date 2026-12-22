#!/usr/bin/env bash
# Restart the local API on port 8000 (Git Bash / macOS / Linux)
[ -f .server.pid ] && kill "$(cat .server.pid)" 2>/dev/null
PY=.venv/bin/python; [ -x "$PY" ] || PY=.venv/Scripts/python
$PY -m uvicorn twiggy.app:app --port 8000 >server.log 2>&1 &
echo $! >.server.pid
for _ in $(seq 40); do curl -sf -m 2 localhost:8000/api/health >/dev/null && exit 0; sleep 0.25; done
tail -20 server.log; exit 1
