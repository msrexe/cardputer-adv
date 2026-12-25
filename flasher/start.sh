#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
PORT="${FLASH_UI_PORT:-8790}"
PYTHON="python3"
if [ -x "../.venv/bin/python" ]; then
  PYTHON="../.venv/bin/python"
fi
if [ ! -x "../.venv/bin/esptool" ] && ! command -v esptool >/dev/null 2>&1; then
  echo "esptool was not found. From the repo root run: ./setup.sh" >&2
  exit 1
fi
"$PYTHON" ./flash.py --ui &
pid=$!
sleep 0.4
URL="http://127.0.0.1:${PORT}"
if command -v open >/dev/null 2>&1; then
  open "$URL"
else
  echo "Open $URL"
fi
wait "$pid"
