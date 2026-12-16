#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"
VENV_PY="$BACKEND_DIR/.venv/bin/python"

if [ ! -x "$VENV_PY" ]; then
  echo "Backend virtualenv not found. Run setup from README.md first." >&2
  exit 1
fi

echo "Starting DemoCut Backend (http://127.0.0.1:8000) and Frontend (http://localhost:5173)..."
(cd "$BACKEND_DIR" && "$VENV_PY" -m uvicorn app.main:app --reload --port 8000) &
BACKEND_PID=$!
trap 'kill "$BACKEND_PID" 2>/dev/null || true' EXIT

cd "$FRONTEND_DIR"
npm run dev
