#!/usr/bin/env bash
# One-time setup on Linux or macOS. Run from the repository root:  bash scripts/setup.sh
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}
"$PY" -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11 or newer is required"'
[ -x .venv/bin/python ] || "$PY" -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m playwright install chromium
[ -f .env ] || cp .env.example .env
python scripts/init_private.py
python -m alembic upgrade head
echo
echo "Done. Start the app with:"
echo "  . .venv/bin/activate && uvicorn backend.main:app --host 127.0.0.1 --port 8000"
echo "then open http://localhost:8000"
