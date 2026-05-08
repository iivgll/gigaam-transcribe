#!/usr/bin/env bash
# Один скрипт чтобы поставить и собрать всё с нуля.
#   git clone <repo> gigaam && cd gigaam && ./install.sh
set -euo pipefail
cd "$(dirname "$0")"

echo "════════════════════════════════════════════════"
echo "  GigaAM Transcribe — установка"
echo "════════════════════════════════════════════════"

# 1) Homebrew
if ! command -v brew >/dev/null 2>&1; then
  echo "→ ставлю Homebrew…"
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
fi

# 2) ffmpeg
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "→ ставлю ffmpeg…"
  brew install ffmpeg
fi

# 3) Python 3.12 (3.11 тоже подойдёт, но без явной установки берём 3.12)
PYBIN="$(command -v python3.12 || command -v python3.11 || true)"
if [ -z "$PYBIN" ]; then
  echo "→ ставлю python@3.12…"
  brew install python@3.12
  PYBIN="$(command -v python3.12)"
fi
echo "→ python: $($PYBIN -V)"

# 4) venv + зависимости
if [ ! -d .venv ]; then
  echo "→ создаю venv…"
  "$PYBIN" -m venv .venv
fi
source .venv/bin/activate

echo "→ устанавливаю Python-зависимости (тяжёлый шаг, тянет ~2 GB)…"
pip install --upgrade pip wheel >/dev/null
pip install \
  "gigaam[longform] @ git+https://github.com/salute-developers/GigaAM.git" \
  "pyannote.audio>=4.0" \
  "PyQt6>=6.7" \
  "Pillow>=10"

# 5) генерим иконку и собираем .app
echo "→ собираю /Applications/GigaAM.app…"
python icon.py
bash build-app.sh

# 6) проверяем HF_TOKEN
if [ -z "${HF_TOKEN:-}" ] && ! grep -q "^export HF_TOKEN=" "$HOME/.zshrc" 2>/dev/null; then
  cat <<'EOF'

────────────────────────────────────────────────────
✓ Установка завершена.

Один последний шаг — токен Hugging Face (нужен только если хочешь
разделение по спикерам; режим «Без разделения» работает без токена):

  1. Создай токен (read): https://huggingface.co/settings/tokens
  2. Прими условия (Accept) на двух страницах:
       https://huggingface.co/pyannote/segmentation-3.0
       https://huggingface.co/pyannote/speaker-diarization-community-1
  3. Добавь в ~/.zshrc:
       export HF_TOKEN=hf_xxxxxxxxxxxx
     и перезапусти терминал.

Запуск: открой /Applications/GigaAM.app или перетащи на иконку видео.
────────────────────────────────────────────────────
EOF
else
  echo
  echo "✓ Установка завершена. Открывай /Applications/GigaAM.app"
fi
