#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

if [ ! -x .venv/bin/esptool ]; then
  echo "esptool is missing. Running setup first."
  ./setup.sh
fi

exec ./flasher/start.sh
