#!/usr/bin/env bash
# Start the kitchen bot (macOS / Linux). Usage: scripts/run.sh [--host 0.0.0.0] [--port 8000]
set -euo pipefail
cd "$(dirname "$0")/.."
VENV="${VENV:-.venv}"
if [ ! -x "$VENV/bin/python" ]; then
  echo "No virtual environment at $VENV. Run scripts/setup.sh first." >&2
  exit 1
fi
mkdir -p data/logs
exec "$VENV/bin/python" -m scripts.serve "$@"
