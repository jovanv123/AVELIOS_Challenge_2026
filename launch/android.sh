#!/usr/bin/env bash
# See VIP the way it runs on Android.
#
#   launch/android.sh              phone preview on this computer: the app in an Android-sized frame
#                             (or, if adb sees a phone on USB, straight on that phone)
#   launch/android.sh --wifi       real phone on the same Wi-Fi, over HTTPS (Android only allows the
#                             microphone over HTTPS); accept the certificate warning on the phone
#   launch/android.sh --showcase   any of the above with the "Under the hood" panel
#   PORT=8010 launch/android.sh
set -euo pipefail
cd "$(dirname "$0")/.."  # launch/ lives in the repo root
PORT="${PORT:-8000}"
PY=".venv/bin/python"
WIFI=0; SHOWCASE=0
for arg in "$@"; do
  case "$arg" in
    --wifi) WIFI=1 ;;
    --showcase) SHOWCASE=1 ;;
    -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg (try --help)"; exit 1 ;;
  esac
done
[ -x "$PY" ] || { echo "No .venv found. Run: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"; exit 1; }
[ -f .env ] || { echo "No .env found. Copy .env.example to .env and add OPENAI_API_KEY."; exit 1; }
if command -v lsof >/dev/null && lsof -ti "tcp:$PORT" -sTCP:LISTEN >/dev/null; then
  echo "Port $PORT is already in use. Stop that server first, or run: PORT=8010 launch/android.sh"; exit 1
fi

HOST=127.0.0.1
ORIGINS="http://127.0.0.1:$PORT,http://localhost:$PORT"
SERVER_ARGS=()
SCHEME=http
open_url() { (xdg-open "$1" || open "$1") >/dev/null 2>&1 || true; }

if [ "$WIFI" = 1 ]; then
  LAN_IP="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i=1;i<NF;i++) if ($i=="src") print $(i+1)}')"
  LAN_IP="${LAN_IP:-$(hostname -I | awk '{print $1}')}"
  [ -n "$LAN_IP" ] || { echo "Couldn't find this computer's Wi-Fi address."; exit 1; }
  mkdir -p .certs
  if [ ! -f .certs/vip-dev.pem ] || ! openssl x509 -in .certs/vip-dev.pem -noout -text | grep -q "IP Address:$LAN_IP"; then
    openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj "/CN=VIP dev" \
      -addext "subjectAltName=IP:$LAN_IP,IP:127.0.0.1,DNS:localhost" \
      -keyout .certs/vip-dev-key.pem -out .certs/vip-dev.pem 2>/dev/null
  fi
  HOST=0.0.0.0; SCHEME=https
  ORIGINS="https://$LAN_IP:$PORT,https://127.0.0.1:$PORT,https://localhost:$PORT"
  SERVER_ARGS=(--ssl-keyfile .certs/vip-dev-key.pem --ssl-certfile .certs/vip-dev.pem)
  URL="https://$LAN_IP:$PORT"
  echo "On the phone (same Wi-Fi), open:  $URL"
  echo "  Chrome warns about the self-signed certificate: Advanced → Proceed."
  echo "  WARNING: anyone on this network can reach this server, which spends your API key."
  echo "  Use it on a trusted network only, and stop it (Ctrl+C) when you're done."
  ON_READY() { :; }
elif command -v adb >/dev/null && [ "$(adb devices | awk 'NR>1 && $2=="device"' | wc -l)" -gt 0 ]; then
  # Phone on USB: its "localhost:PORT" goes to this computer, and localhost counts as secure,
  # so the microphone works without HTTPS.
  adb reverse "tcp:$PORT" "tcp:$PORT" >/dev/null
  URL="http://localhost:$PORT"
  echo "Opening VIP on the phone connected over USB ($(adb devices | awk 'NR>1 && $2=="device" {print $1; exit}'))."
  ON_READY() { adb shell am start -a android.intent.action.VIEW -d "$URL" >/dev/null; }
else
  URL="http://127.0.0.1:$PORT/static/phone-preview.html"
  echo "No Android phone on USB (adb), so opening the phone preview in your browser: $URL"
  echo "  For a real phone: connect it with USB debugging on, or run launch/android.sh --wifi"
  ON_READY() { open_url "$URL"; }
fi

# env: options (-u) first, then assignments
if [ "$SHOWCASE" = 1 ]; then ENV=(env -u PYTHONPATH VIP_SHOWCASE=1); else ENV=(env -u PYTHONPATH -u VIP_SHOWCASE); fi
ENV+=(APP_ALLOWED_ORIGINS="$ORIGINS")
echo "(Ctrl+C to stop)"
( for _ in $(seq 1 40); do
    if curl -kfs "$SCHEME://127.0.0.1:$PORT/api/health" >/dev/null 2>&1; then ON_READY; break; fi
    sleep 0.25
  done ) &
exec "${ENV[@]}" "$PY" -m uvicorn vip.api.main:app --app-dir src --host "$HOST" --port "$PORT" \
  --env-file .env "${SERVER_ARGS[@]}"
