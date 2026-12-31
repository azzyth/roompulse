#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

if [ -x ".venv/bin/uvicorn" ]; then
  UVICORN=".venv/bin/uvicorn"
else
  UVICORN="uvicorn"
fi

echo "Starting RoomPulse FastAPI backend on http://127.0.0.1:8765 ..."
PYTHONPATH=backend "${UVICORN}" roompulse.api.app:app --host 0.0.0.0 --port 8765 --reload &
BACK_PID=$!

echo "Starting RoomPulse PWA frontend on http://127.0.0.1:5173 ..."
(cd frontend && npm run dev -- --host 0.0.0.0 --port 5173) &
FRONT_PID=$!

trap 'kill "${BACK_PID}" "${FRONT_PID}" 2>/dev/null || true' EXIT INT TERM
wait
