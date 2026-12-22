#!/usr/bin/env bash
# One-command setup for macOS and Linux.
#
#   scripts/setup.sh            # interactive-safe defaults, never asks questions
#   scripts/setup.sh --no-seed  # do not load demo orders into a new database
#   scripts/setup.sh --prod     # runtime packages only (no test tools)
#
# Steps: find Python 3.11+, create .venv, install packages, create .env (random secrets),
# load demo data into a NEW database, validate the menu, install the WhatsApp web bridge's
# Node packages when WHATSAPP_PROVIDER=web_bridge, run the doctor.
# Safe to run again: it never overwrites .env values or an existing database.
set -euo pipefail
cd "$(dirname "$0")/.."

VENV="${VENV:-.venv}"
SEED=1
EXTRAS=".[dev]"
for arg in "$@"; do
  case "$arg" in
    --no-seed) SEED=0 ;;
    --prod) EXTRAS="." ;;
    -y|--yes) ;;  # accepted for scripts; setup never prompts
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

step() { printf '\n==> %s\n' "$*"; }

step "Finding Python 3.11 or newer"
PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  for cand in python3.13 python3.12 python3.11 python3; do
    if command -v "$cand" >/dev/null 2>&1 && \
       "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      PY="$cand"; break
    fi
  done
fi
if [ -z "$PY" ]; then
  echo "Python 3.11+ not found." >&2
  echo "  macOS:  brew install python@3.13   (or https://www.python.org/downloads/)" >&2
  echo "  Ubuntu: sudo apt install python3 python3-venv" >&2
  exit 1
fi
echo "Using $("$PY" --version) ($(command -v "$PY"))"

step "Creating virtual environment in $VENV"
if [ ! -x "$VENV/bin/python" ]; then
  "$PY" -m venv "$VENV"
else
  echo "$VENV already exists"
fi
VPY="$VENV/bin/python"

step "Installing packages"
"$VPY" -m pip install --disable-pip-version-check -q -U pip
"$VPY" -m pip install --disable-pip-version-check -q -e "$EXTRAS"

step "Preparing .env"
"$VPY" -m scripts.setup_env

step "Checking the menu"
"$VPY" -m scripts.seed --check-menu >/dev/null && echo "data/menu.yaml is valid"

step "Database"
DB_FILE="$("$VPY" -c 'from app.config import get_settings; from scripts.backup import sqlite_path; p = sqlite_path(get_settings().database_url); print(p or "")')"
if [ -n "$DB_FILE" ] && [ -f "$DB_FILE" ]; then
  echo "$DB_FILE already exists: left unchanged"
elif [ "$SEED" = "1" ]; then
  "$VPY" -m scripts.seed --orders 12
  echo "Demo orders loaded. Before going live run: make reset-db"
else
  "$VPY" -c 'from app.config import get_settings; from app.db.base import init_db, make_engine; e = make_engine(get_settings().database_url); init_db(e); e.dispose()'
  echo "Empty database created"
fi

PROVIDER="$("$VPY" -c 'from app.config import get_settings; print(get_settings().whatsapp_provider)')"
if [ "$PROVIDER" = "web_bridge" ]; then
  step "WhatsApp web bridge (Node.js 20+)"
  if command -v node >/dev/null 2>&1 && \
     node -e 'process.exit(+process.versions.node.split(".")[0] >= 20 ? 0 : 1)'; then
    echo "Using Node.js $(node --version)"
    (cd bridge/whatsapp-web && npm ci --omit=dev --no-audit --no-fund)
    echo "Start it with: make bridge   (then scan the QR: make bridge-qr)"
  else
    echo "Node.js 20 or newer is needed for WHATSAPP_PROVIDER=web_bridge." >&2
    echo "  Download the macOS installer (.pkg) from https://nodejs.org/en/download" >&2
    echo "  (no Homebrew needed), then run scripts/setup.sh again." >&2
    echo "  Steps: docs/WHATSAPP_WEB_BRIDGE.md" >&2
  fi
fi

step "Doctor"
"$VPY" -m scripts.doctor || echo "(fix the FAIL lines above, then run: make doctor)"

cat <<'MSG'

Setup finished. Next:
  make chat     # talk to the bot in this terminal (no Meta needed)
  make dev      # start the web app, kitchen board at http://127.0.0.1:8000/kitchen
Going live: docs/OWNER_CHECKLIST.md
MSG
