#!/usr/bin/env bash
# Launch VIP in showcase mode: the normal app plus an "Under the hood" panel that shows, live,
# the patient's sampled personality, mood, secrets, what they hold back and what they think.
# For demos and pitches only: it shows case facts in the browser.
#
#   launch/showcase.sh            # http://127.0.0.1:8000
#   PORT=8010 launch/showcase.sh
set -euo pipefail
cd "$(dirname "$0")/.."  # launch/ lives in the repo root
PORT="${PORT:-8000}"
PY=".venv/bin/python"
[ -x "$PY" ] || { echo "No .venv found. Run: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"; exit 1; }
[ -f .env ] || { echo "No .env found. Copy .env.example to .env and add OPENAI_API_KEY."; exit 1; }
if command -v lsof >/dev/null && lsof -ti "tcp:$PORT" -sTCP:LISTEN >/dev/null; then
  echo "Port $PORT is already in use. Stop that server first, or run: PORT=8010 launch/showcase.sh"; exit 1
fi
URL="http://127.0.0.1:$PORT"
echo "VIP showcase → $URL  (Ctrl+C to stop)"
# Open the browser once the server answers.
( for _ in $(seq 1 40); do
    if curl -fs "$URL/api/health" >/dev/null 2>&1; then
      (xdg-open "$URL" || open "$URL") >/dev/null 2>&1 || true; break
    fi
    sleep 0.25
  done ) &
exec env -u PYTHONPATH VIP_SHOWCASE=1 APP_ALLOWED_ORIGINS="http://127.0.0.1:$PORT,http://localhost:$PORT" "$PY" -m uvicorn vip.api.main:app --app-dir src \
  --host 127.0.0.1 --port "$PORT" --env-file .env
