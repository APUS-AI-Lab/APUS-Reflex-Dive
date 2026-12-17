#!/usr/bin/env bash
# Build native macOS `APUS Reflex Dive.app` (Menu Bar App) and `APUS-Reflex-Dive-<ver>-<arch>.dmg`
#
# Usage:
#   ./scripts/build_dmg.sh              # Build .app + drag-to-Applications .dmg
#   ./scripts/build_dmg.sh --app-only   # Build only dist/APUS Reflex Dive.app
set -euo pipefail

APP_ONLY=0
if [[ "${1:-}" == "--app-only" ]]; then
  APP_ONLY=1
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="$(python3 -c 'import tomllib, pathlib; print(tomllib.loads(pathlib.Path("'"$ROOT"'/pyproject.toml").read_text())["project"]["version"])')"
ARCH="$(uname -m)"
APP_NAME="APUS Reflex Dive"
DIST_DIR="$ROOT/dist"
APP_BUNDLE="$DIST_DIR/${APP_NAME}.app"
DMG_NAME="APUS-Reflex-Dive-${VERSION}-${ARCH}.dmg"
DMG_PATH="$DIST_DIR/${DMG_NAME}"

mkdir -p "$DIST_DIR"
rm -rf "$APP_BUNDLE"

echo "==> Building ${APP_NAME}.app (v${VERSION}, ${ARCH})..."
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources/app"

# 1. Generate native AppIcon.icns
"$ROOT/.venv/bin/python" "$ROOT/scripts/make_icon.py" "$APP_BUNDLE/Contents/Resources/AppIcon.icns"

# 2. Bundle Python source, community YAML recipes, & installer into Contents/Resources/app
cp -R "$ROOT/reflexdive" "$APP_BUNDLE/Contents/Resources/app/reflexdive"
if [[ -d "$ROOT/recipes" ]]; then
  cp -R "$ROOT/recipes" "$APP_BUNDLE/Contents/Resources/app/recipes"
fi
cp "$ROOT/pyproject.toml" "$APP_BUNDLE/Contents/Resources/app/pyproject.toml"
cp "$ROOT/README.md" "$APP_BUNDLE/Contents/Resources/app/README.md" 2>/dev/null || true
mkdir -p "$APP_BUNDLE/Contents/Resources/app/scripts"
cp "$ROOT/scripts/install.sh" "$APP_BUNDLE/Contents/Resources/app/scripts/install.sh"
cp "$ROOT/scripts/tunnel.sh" "$APP_BUNDLE/Contents/Resources/app/scripts/tunnel.sh"
# Strip __pycache__ from bundle
find "$APP_BUNDLE/Contents/Resources/app" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true

# 3. Compile native Swift Mach-O Popover + WebKit Menu Bar shell (clean macOS TCC identity!)
/usr/bin/swiftc -O \
  -framework AppKit \
  -framework WebKit \
  -o "$APP_BUNDLE/Contents/MacOS/APUSReflexDive" \
  "$ROOT/scripts/macos_app_main.swift"

# 4. Write Info.plist
cat > "$APP_BUNDLE/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>en</string>
  <key>CFBundleDisplayName</key>
  <string>${APP_NAME}</string>
  <key>CFBundleExecutable</key>
  <string>APUSReflexDive</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundleIdentifier</key>
  <string>ai.apus.reflexdive</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>${APP_NAME}</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>${VERSION}</string>
  <key>CFBundleVersion</key>
  <string>${VERSION}</string>
  <key>LSMinimumSystemVersion</key>
  <string>14.0</string>
  <key>LSUIElement</key>
  <true/>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSMicrophoneUsageDescription</key>
  <string>APUS Reflex Dive uses on-device Whisper to listen for hands-free voice commands without uploading audio.</string>
  <key>NSScreenCaptureUsageDescription</key>
  <string>APUS Reflex Dive watches background windows to trigger alerts, locate UI buttons, dismiss pop-ups, and capture slides.</string>
</dict>
</plist>
PLIST

# 5. Sign the app bundle (uses Apple Developer ID + Hardened Runtime when APPLE_SIGN_IDENTITY is set, else ad-hoc)
SIGN_ID="${APPLE_SIGN_IDENTITY:--}"
if [[ "$SIGN_ID" == "-" ]]; then
  /usr/bin/codesign --force --deep --sign - "$APP_BUNDLE"
  echo "==> Built ad-hoc signed app bundle: $APP_BUNDLE"
else
  /usr/bin/codesign --force --deep --options runtime --timestamp --sign "$SIGN_ID" "$APP_BUNDLE"
  echo "==> Built Developer ID signed app bundle: $APP_BUNDLE"
fi

if [[ "$APP_ONLY" -eq 1 ]]; then
  exit 0
fi

# 6. Assemble DMG staging folder (App + /Applications symlink + One-Click CLI Installer)
STAGE_DIR="$(mktemp -d /tmp/rdive-dmg-stage-XXXXXX)"
trap 'rm -rf "$STAGE_DIR"' EXIT

cp -R "$APP_BUNDLE" "$STAGE_DIR/${APP_NAME}.app"
ln -s /Applications "$STAGE_DIR/Applications"

cat > "$STAGE_DIR/Install-CLI-and-Runtime.command" <<'CMD'
#!/usr/bin/env bash
set -euo pipefail
DMG_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_RES="$DMG_DIR/APUS Reflex Dive.app/Contents/Resources/app"
INSTALL_ROOT="$HOME/.local/share/apus-reflex-dive"

echo "============================================================"
echo "  APUS Reflex Dive — 一键安装向导 (One-Click Mac Setup)"
echo "============================================================"
mkdir -p "$INSTALL_ROOT"
cp -R "$APP_RES/reflexdive" "$INSTALL_ROOT/"
if [[ -d "$APP_RES/recipes" ]]; then
  cp -R "$APP_RES/recipes" "$INSTALL_ROOT/"
fi
cp "$APP_RES/pyproject.toml" "$INSTALL_ROOT/"
cp -R "$APP_RES/scripts" "$INSTALL_ROOT/"

echo ""
echo "请选择安装模式："
echo "  [1] 普通推荐（快速安装 · 自动接入本机 Claude/Codex/Gemini CLI 或远程端点）"
echo "  [2] Apple Silicon 全离线模式（额外安装本地 MLX 视觉模型引擎，断网可用）"
echo "  [3] 立即配置远程 APUS-Reflex 高速端点（输入 URL / API Key）"
echo ""
read -r -p "请输入选项 [默认 1]: " choice

case "${choice:-1}" in
  2)
    bash "$INSTALL_ROOT/scripts/install.sh" --dir "$INSTALL_ROOT" --mlx --backend auto
    ;;
  3)
    read -r -p "远程 APUS-Reflex URL (例如 http://127.0.0.1:8100): " rurl
    read -r -p "API Key (如无直接回车): " rkey
    bash "$INSTALL_ROOT/scripts/install.sh" --dir "$INSTALL_ROOT" --backend remote --remote-url "${rurl:-http://127.0.0.1:8100}" --api-key "${rkey:-}"
    ;;
  *)
    bash "$INSTALL_ROOT/scripts/install.sh" --dir "$INSTALL_ROOT" --backend auto
    ;;
esac

echo ""
echo "安装完成！请双击 Applications 中的 APUS Reflex Dive 打开右上角菜单栏，或运行 rdive ui。"
read -r -p "按回车键关闭窗口..."
CMD
chmod +x "$STAGE_DIR/Install-CLI-and-Runtime.command"

cat > "$STAGE_DIR/README-Install.txt" <<EOF
APUS Reflex Dive v${VERSION} (${ARCH})
======================================

1. Drag "APUS Reflex Dive.app" into the "Applications" folder.
2. Double-click "Install-CLI-and-Runtime.command" once to install the local
   Python runtime, Voice STT, optional Apple Silicon MLX backend, and the
   \`rdive\` terminal command.
3. Open "APUS Reflex Dive" from Applications -> click "⚡Dive" in your menu bar
   to configure your Remote APUS-Reflex endpoint or Local Apple Silicon MLX model!

Permissions required (System Settings -> Privacy & Security):
  - Screen Recording (for background window capture)
  - Accessibility (for zero-focus-steal background clicks)
  - Microphone (optional, for hands-free offline Voice Copilot)
EOF

rm -f "$DMG_PATH"
echo "==> Packaging compressed disk image: $DMG_PATH ..."
/usr/bin/hdiutil create \
  -volname "$APP_NAME" \
  -srcfolder "$STAGE_DIR" \
  -ov \
  -format UDZO \
  "$DMG_PATH"

if [[ "${APPLE_SIGN_IDENTITY:--}" != "-" ]]; then
  /usr/bin/codesign --force --timestamp --sign "$APPLE_SIGN_IDENTITY" "$DMG_PATH"
fi

if [[ -n "${APPLE_NOTARY_PROFILE:-}" ]]; then
  echo "==> Submitting DMG for Apple notarization (profile: $APPLE_NOTARY_PROFILE)..."
  /usr/bin/xcrun notarytool submit "$DMG_PATH" --keychain-profile "$APPLE_NOTARY_PROFILE" --wait
  /usr/bin/xcrun stapler staple "$DMG_PATH"
  echo "==> Notarized and stapled DMG: $DMG_PATH"
fi

echo "==> DMG ready: $DMG_PATH ($(du -h "$DMG_PATH" | cut -f1))"
