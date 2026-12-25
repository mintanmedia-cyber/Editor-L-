#!/usr/bin/env bash
set -euo pipefail

VERSION="${1:-3.1.1}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

ARCH="$(uname -m)"
ARCH_TAG="AppleSilicon"
if [ "$ARCH" = "x86_64" ]; then
  ARCH_TAG="Intel"
fi

echo "=== [1/5] Installing Python GUI & AI dependencies (macOS $ARCH_TAG) ==="
python3 -m pip install --upgrade pip pyinstaller pywebview psutil pillow
python3 -m pip install -r macOS/requirements_macos.txt

echo "=== [2/5] Preparing clean isolated python_env venv for Engine subprocesses ==="
rm -rf dist build
mkdir -p dist
python3 -m venv dist/_py_env
dist/_py_env/bin/python -m pip install --upgrade pip
dist/_py_env/bin/python -m pip install --no-cache-dir   faster-whisper huggingface-hub opencv-python-headless Pillow numpy psutil soundfile scipy

echo "=== [3/5] Building EditorLo FCP.app via PyInstaller (Cocoa WKWebView) ==="
pyinstaller   --noconfirm   --clean   --windowed   --name "EditorLo FCP"   --icon "macOS/EditorLo.icns"   --osx-bundle-identifier "com.editorlo.fcp.macos"   --paths "Engine"   --collect-all "webview"   --hidden-import "platform_compat"   --hidden-import "theme_packs"   --hidden-import "ref_video_analyzer" \
  --hidden-import "pro_tools" \
  --hidden-import "ota_updater" \
  --hidden-import "smart_workflow" \
  --hidden-import "editorial_judge" \
  --hidden-import "gemini_director_v3" \
  --hidden-import "fcpxml_engine" \
  --hidden-import "sfx_engine" \
  --hidden-import "vad_and_scenes" \
  --hidden-import "mcp_server" \
  --hidden-import "caedit_win"   --hidden-import "psutil"   --hidden-import "webview"   --add-data "Windows/ui:Windows/ui"   Windows/editorlo_launcher.py

APP_BUNDLE="dist/EditorLo FCP.app"
RES_DIR="$APP_BUNDLE/Contents/Resources"
mkdir -p "$RES_DIR/bin" "$RES_DIR/Skills/caedit-director" "$RES_DIR/Windows"

echo "=== [4/5] Bundling Engine, Workspace, Skills, FFmpeg & Python AI into EditorLo FCP.app ==="
cp -R Engine "$RES_DIR/Engine"
cp -R Workspace "$RES_DIR/Workspace"
cp -R Windows/ui "$RES_DIR/Windows/ui"
cp Windows/caedit_win.py Windows/editorlo_launcher.py "$RES_DIR/Windows/"
cp version.json "$RES_DIR/version.json"
cp Skydive_FCP_Playbook.txt "$RES_DIR/Skydive_FCP_Playbook.txt"
if [ -d ".agents/skills/caedit-director" ]; then
  cp -R .agents/skills/caedit-director/* "$RES_DIR/Skills/caedit-director/"
fi
mv dist/_py_env "$RES_DIR/python_env"

if command -v ffmpeg >/dev/null 2>&1; then
  cp "$(command -v ffmpeg)" "$RES_DIR/bin/ffmpeg"
  chmod +x "$RES_DIR/bin/ffmpeg"
fi
if command -v ffprobe >/dev/null 2>&1; then
  cp "$(command -v ffprobe)" "$RES_DIR/bin/ffprobe"
  chmod +x "$RES_DIR/bin/ffprobe"
fi

find "$APP_BUNDLE" -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
find "$APP_BUNDLE" -name "*.pyc" -delete 2>/dev/null || true
codesign --force --deep --sign - "$APP_BUNDLE" || true

echo "=== [5/5] Creating DMG Installer -> dist/EditorLo-FCP-v${VERSION}-macOS-${ARCH_TAG}.dmg ==="
DMG_STAGING="dist/_dmg_stage"
rm -rf "$DMG_STAGING"
mkdir -p "$DMG_STAGING"
cp -R "$APP_BUNDLE" "$DMG_STAGING/EditorLo FCP.app"
ln -s /Applications "$DMG_STAGING/Applications"
cp -R Workspace/Shared_Assets/Fonts "$DMG_STAGING/Cai_Font_Tieng_Viet"

DMG_OUT="dist/EditorLo-FCP-v${VERSION}-macOS-${ARCH_TAG}.dmg"
hdiutil create -volname "Editor Lo v${VERSION}" -srcfolder "$DMG_STAGING" -ov -format UDZO "$DMG_OUT"
rm -rf "$DMG_STAGING"

echo "[OK] Built macOS DMG -> $DMG_OUT ($(du -h "$DMG_OUT" | awk '{print $1}'))"
