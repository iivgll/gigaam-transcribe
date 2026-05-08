#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "→ устанавливаю ffmpeg…"
  brew install ffmpeg
fi

PYBIN="$(command -v python3.12 || command -v python3.11 || true)"
if [ -z "$PYBIN" ]; then
  echo "error: нужен python3.12 или 3.11 (brew install python@3.12)" >&2
  exit 1
fi
if [ ! -d .venv ]; then
  echo "→ создаю venv на $($PYBIN -V)…"
  "$PYBIN" -m venv .venv
fi
source .venv/bin/activate

echo "→ устанавливаю зависимости…"
pip install --upgrade pip wheel >/dev/null
pip install "gigaam[longform] @ git+https://github.com/salute-developers/GigaAM.git"
pip install "pyannote.audio>=4.0"
pip install "PyQt6>=6.7"
pip install "Pillow>=10"

echo
echo "✓ установка готова"
echo
echo "Дальше: ./build-app.sh — соберёт GigaAM.app в /Applications"
