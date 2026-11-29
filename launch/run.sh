#!/usr/bin/env bash
# One entry point for the launch scripts in this folder (Windows: run.cmd, e.g. "run showcase"):
#
#   launch/run.sh game                  the normal game
#   launch/run.sh showcase              the pitch version, with the "Under the hood" panel
#   launch/run.sh android [--wifi|--showcase]   the phone preview, a phone on USB, or a phone on Wi-Fi
#   PORT=8010 launch/run.sh game        another port
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
mode="${1:-}"
case "$mode" in
  game|showcase|android) shift; exec "$here/$mode.sh" "$@" ;;
  *) sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//'; [ -z "$mode" ] && exit 0 || { echo "Unknown mode: $mode"; exit 1; } ;;
esac
