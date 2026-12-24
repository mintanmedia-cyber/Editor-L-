#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

echo "============================================================"
echo "  Editor Lo FCP v2.9 (Final Cut Pro) — macOS RealCore (Apple Silicon & Intel)"
echo "============================================================"

# 1. Install bundled Vietnamese fonts (iCiel Panton & Oswald) into ~/Library/Fonts
mkdir -p "$HOME/Library/Fonts"
for f in Workspace/Shared_Assets/Fonts/*.ttf Workspace/Shared_Assets/Fonts/*.otf; do
  [ -f "$f" ] || continue
  base="$(basename "$f")"
  if [ ! -f "$HOME/Library/Fonts/$base" ]; then
    cp "$f" "$HOME/Library/Fonts/$base"
    echo "[Font] Installed $base -> ~/Library/Fonts/"
  fi
done

# 2. Check FFmpeg (install via Homebrew if missing)
if ! command -v ffmpeg >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    echo "[Setup] Dang cai FFmpeg qua Homebrew..."
    brew install ffmpeg
  else
    echo "[CANH BAO] Chua co ffmpeg. Cai nhanh bang lenh: brew install ffmpeg"
  fi
fi

# 3. Create isolated Python venv & install dependencies once
PY_BIN=""
for cand in python3.12 python3.11 python3; do
  if command -v "$cand" >/dev/null 2>&1; then
    PY_BIN="$(command -v "$cand")"
    break
  fi
done
if [ -z "$PY_BIN" ]; then
  echo "[LOI] Chua tim thay Python 3. Hay cai Python 3.11+ (https://www.python.org/downloads/macos/)"
  read -p "Bam Enter de dong..."
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "[Setup] Tao moi truong Python (.venv) lan dau..."
  "$PY_BIN" -m venv .venv
  ./.venv/bin/python -m pip install --upgrade pip
  ./.venv/bin/python -m pip install -r macOS/requirements_macos.txt
fi

echo "[Launch] Dang mo Editor Lo FCP v2.9 (Final Cut Pro) macOS..."
exec ./.venv/bin/python Windows/editorlo_launcher.py
