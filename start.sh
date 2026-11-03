#!/bin/bash
# Starts Project 25: backend on 127.0.0.1:8025, frontend on 127.0.0.1:3000. Ctrl+C stops both.
cd "$(dirname "$0")" || exit 1

uv run python -m backend.main &
BACKEND_PID=$!
trap 'kill $BACKEND_PID 2>/dev/null' EXIT

echo "Project 25: open http://127.0.0.1:3000  (Ctrl+C stops both servers)"
cd frontend && npm run dev
