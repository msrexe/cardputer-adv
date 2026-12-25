#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

START_UI=0
FORCE=0
for arg in "$@"; do
  case "$arg" in
    --start) START_UI=1 ;;
    --force) FORCE=1 ;;
    -h|--help)
      cat <<'EOF'
Usage: ./setup.sh [--force] [--start]

  --force   Reinstall esptool even if it is already available
  --start   Launch Firmware Station after setup finishes
EOF
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      echo "Run ./setup.sh --help" >&2
      exit 1
      ;;
  esac
done

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 was not found. Install Python 3.10 or newer, then run ./setup.sh again." >&2
  exit 1
fi

python3 - <<'PY'
import sys
if sys.version_info < (3, 10):
    raise SystemExit(f"Python 3.10+ is required, found {sys.version.split()[0]}")
print(f"Python {sys.version.split()[0]}")
PY

if [ ! -x .venv/bin/python ]; then
  echo "Creating virtual environment in .venv"
  python3 -m venv .venv
fi

if [ "$FORCE" -eq 1 ] || [ ! -x .venv/bin/esptool ]; then
  echo "Installing esptool"
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt
else
  echo "esptool is already installed"
fi

echo "esptool $(.venv/bin/esptool version | awk 'NR==1 {print $NF}')"

echo
echo "USB serial ports:"
shopt -s nullglob
ports=(/dev/cu.usbmodem* /dev/cu.usbserial* /dev/cu.wchusbserial*)
if [ "${#ports[@]}" -eq 0 ]; then
  echo "  none found"
  echo "  Connect the Cardputer-Adv with a data cable. If needed: switch OFF, hold G0, plug USB, release G0."
else
  for port in "${ports[@]}"; do
    echo "  $port"
  done
fi

echo
echo "Setup complete."
echo "Start the UI with: ./start.sh"
echo "Or open http://127.0.0.1:8790 after the server starts."

if [ "$START_UI" -eq 1 ]; then
  echo
  exec ./start.sh
fi
