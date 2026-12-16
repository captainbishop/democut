#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"

if [ -x "$BACKEND_DIR/.venv/bin/python" ]; then
  VENV_PY="$BACKEND_DIR/.venv/bin/python"
elif [ -x "$BACKEND_DIR/.venv/Scripts/python.exe" ]; then
  VENV_PY="$BACKEND_DIR/.venv/Scripts/python.exe"
else
  echo "Backend virtualenv not found. Run setup from README.md first." >&2
  exit 1
fi

echo "==> Backend tests (pytest -v)"
(cd "$BACKEND_DIR" && "$VENV_PY" -m pytest -v)

echo "==> Frontend unit tests (vitest run)"
(cd "$FRONTEND_DIR" && npm test)

echo "==> Frontend build (tsc -b && vite build)"
(cd "$FRONTEND_DIR" && npm run build)

echo "All verification checks passed."
