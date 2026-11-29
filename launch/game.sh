#!/usr/bin/env bash
# Launch VIP as the normal game (no "Under the hood" panel; see launch/showcase.sh for the demo version).
#
#   launch/game.sh            # http://127.0.0.1:8000
#   PORT=8010 launch/game.sh
set -euo pipefail
cd "$(dirname "$0")/.."  # launch/ lives in the repo root
PORT="${PORT:-8000}"
PY=".venv/bin/python"
[ -x "$PY" ] || { echo "No .venv found. Run: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"; exit 1; }
[ -f .env ] || { echo "No .env found. Copy .env.example to .env and add OPENAI_API_KEY."; exit 1; }
if command -v lsof >/dev/null && lsof -ti "tcp:$PORT" -sTCP:LISTEN >/dev/null; then
  echo "Port $PORT is already in use. Stop that server first, or run: PORT=8010 launch/game.sh"; exit 1
fi
URL="http://127.0.0.1:$PORT"
echo "VIP → $URL  (Ctrl+C to stop)"
# Open the browser once the server answers.
( for _ in $(seq 1 40); do
    if curl -fs "$URL/api/health" >/dev/null 2>&1; then
      (xdg-open "$URL" || open "$URL") >/dev/null 2>&1 || true; break
    fi
    sleep 0.25
  done ) &
# VIP_SHOWCASE is removed so a leftover export can't turn the demo panel on.
exec env -u PYTHONPATH -u VIP_SHOWCASE APP_ALLOWED_ORIGINS="http://127.0.0.1:$PORT,http://localhost:$PORT" \
  "$PY" -m uvicorn vip.api.main:app --app-dir src --host 127.0.0.1 --port "$PORT" --env-file .env
