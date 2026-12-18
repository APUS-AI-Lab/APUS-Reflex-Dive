#!/usr/bin/env bash
# Build native macOS `APUS Reflex Dive.app` (Menu Bar App) and `APUS-Reflex-Dive-<ver>-<arch>.dmg`
#
# Usage:
#   ./scripts/build_dmg.sh              # Build .app + drag-to-Applications .dmg
#   ./scripts/build_dmg.sh --app-only   # Build only dist/APUS Reflex Dive.app
set -euo pipefail

APP_ONLY=0
if [[ $# -eq 1 && "$1" == "--app-only" ]]; then
  APP_ONLY=1
elif [[ $# -ne 0 ]]; then
  echo "Usage: $0 [--app-only]" >&2
  exit 2
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
PYTHON="$ROOT/.venv/bin/python"
if [[ ! -x "$PYTHON" ]]; then
  echo "Missing .venv. From the checkout, run uv venv --python 3.13 .venv and uv pip install --python .venv/bin/python -e '.[dev]'." >&2
  exit 1
fi
VERSION="$("$PYTHON" -I -c 'import sys, tomllib; print(tomllib.load(open(sys.argv[1], "rb"))["project"]["version"])' "$ROOT/pyproject.toml")"
ARCH="$(uname -m)"
MACOS_MIN="14.0"
APP_NAME="APUS Reflex Dive"
DIST_DIR="$ROOT/dist"
DMG_NAME="APUS-Reflex-Dive-${VERSION}-${ARCH}.dmg"
if [[ -L "$DIST_DIR" || -L "$DIST_DIR/$APP_NAME.app" || -L "$DIST_DIR/$DMG_NAME" ]]; then
  echo "Refusing to replace a symlink in build outputs." >&2
  exit 1
fi
if [[ "$APP_ONLY" -eq 0 && -n "${APPLE_NOTARY_PROFILE:-}" && "${APPLE_SIGN_IDENTITY:--}" == "-" ]]; then
  echo "Notarization requires APPLE_SIGN_IDENTITY." >&2
  exit 1
fi

# Prepare everything privately. A failed compile must not erase an earlier build.
mkdir -p "$DIST_DIR"
BUILD_DIR="$(mktemp -d "$DIST_DIR/.rdive-build.XXXXXX")"
trap 'rm -rf "$BUILD_DIR"' EXIT
APP_BUNDLE="$BUILD_DIR/$APP_NAME.app"
DMG_PATH="$BUILD_DIR/$DMG_NAME"

echo "==> Building ${APP_NAME}.app (v${VERSION}, ${ARCH})..."
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources/app"

# 1. Generate native AppIcon.icns
"$PYTHON" -I "$ROOT/scripts/make_icon.py" "$APP_BUNDLE/Contents/Resources/AppIcon.icns"

# 2. Bundle Python source, community YAML recipes, & installer into Contents/Resources/app
cp -R "$ROOT/reflexdive" "$APP_BUNDLE/Contents/Resources/app/reflexdive"
if [[ -d "$ROOT/recipes" ]]; then
  cp -R "$ROOT/recipes" "$APP_BUNDLE/Contents/Resources/app/recipes"
fi
cp "$ROOT/pyproject.toml" "$APP_BUNDLE/Contents/Resources/app/pyproject.toml"
cp "$ROOT/README.md" "$APP_BUNDLE/Contents/Resources/app/README.md"
mkdir -p "$APP_BUNDLE/Contents/Resources/app/scripts"
cp "$ROOT/scripts/install.sh" "$APP_BUNDLE/Contents/Resources/app/scripts/install.sh"
cp "$ROOT/scripts/tunnel.sh" "$APP_BUNDLE/Contents/Resources/app/scripts/tunnel.sh"
# Strip __pycache__ from bundle
find "$APP_BUNDLE/Contents/Resources/app" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true

# 3. Compile native Swift Mach-O Popover + WebKit Menu Bar shell (clean macOS TCC identity!)
/usr/bin/swiftc -O \
  -target "${ARCH}-apple-macosx${MACOS_MIN}" \
  -framework AppKit \
  -framework WebKit \
  -o "$APP_BUNDLE/Contents/MacOS/APUSReflexDive" \
  "$ROOT/scripts/macos_app_main.swift"

# The deployment target stored in Mach-O must agree with the bundle metadata.
COMPILED_MIN="$(/usr/bin/otool -l "$APP_BUNDLE/Contents/MacOS/APUSReflexDive" | awk '$1 == "minos" {print $2}')"
if [[ "$COMPILED_MIN" != "$MACOS_MIN" ]]; then
  echo "Unexpected Mach-O minimum macOS version: $COMPILED_MIN (expected $MACOS_MIN)" >&2
  exit 1
fi
echo "==> Verified launcher deployment target: macOS $MACOS_MIN"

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
  <string>${MACOS_MIN}</string>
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

# 5. Sign the app bundle:
# - APPLE_SIGN_IDENTITY="-" (default): ad-hoc signature (CDHash changes each build)
# - Developer ID Application / notarization: Hardened Runtime + secure timestamp
# - Local / Apple Development certificate: stable TCC identity across local rebuilds without requiring timestamp server
SIGN_ID="${APPLE_SIGN_IDENTITY:--}"
USE_NOTARY_SIGNING=0
if [[ -n "${APPLE_NOTARY_PROFILE:-}" || "$SIGN_ID" == "Developer ID Application:"* ]]; then
  USE_NOTARY_SIGNING=1
fi
if [[ "$SIGN_ID" == "-" ]]; then
  /usr/bin/codesign --force --deep --sign - "$APP_BUNDLE"
  echo "==> Using an ad-hoc signature for local testing."
  echo "    Note: ad-hoc rebuilds change CDHash; if Screen Recording stays denied after replacing an app, run:"
  echo "          tccutil reset ScreenCapture ai.apus.reflexdive"
elif [[ "$USE_NOTARY_SIGNING" -eq 1 ]]; then
  if [[ -n "${APPLE_SIGN_KEYCHAIN:-}" ]]; then
    /usr/bin/codesign --force --deep --options runtime --timestamp --keychain "$APPLE_SIGN_KEYCHAIN" --sign "$SIGN_ID" "$APP_BUNDLE"
  else
    /usr/bin/codesign --force --deep --options runtime --timestamp --sign "$SIGN_ID" "$APP_BUNDLE"
  fi
  echo "==> Signed with Developer ID."
else
  if [[ -n "${APPLE_SIGN_KEYCHAIN:-}" ]]; then
    /usr/bin/codesign --force --deep --keychain "$APPLE_SIGN_KEYCHAIN" --sign "$SIGN_ID" "$APP_BUNDLE"
  else
    /usr/bin/codesign --force --deep --sign "$SIGN_ID" "$APP_BUNDLE"
  fi
  echo "==> Signed with local certificate identity (stable TCC identity across rebuilds)."
fi
# Exercise the packaged entry point without opening a window, then verify the seal.
CLI_VERSION="$(cd "$BUILD_DIR" && REFLEXDIVE_PYTHON="$PYTHON" "$APP_BUNDLE/Contents/MacOS/APUSReflexDive" --cli --version)"
if [[ "$CLI_VERSION" != "rdive $VERSION" ]]; then
  echo "Unexpected bundled CLI version: $CLI_VERSION" >&2
  exit 1
fi
/usr/bin/codesign --verify --deep --strict --verbose=2 "$APP_BUNDLE"

DEST="$DIST_DIR/$APP_NAME.app"
if [[ -e "$DEST" ]]; then
  if [[ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$DEST/Contents/Info.plist" 2>/dev/null)" != ai.apus.reflexdive ]]; then
    echo "Refusing to replace an unrelated path at $DEST." >&2
    exit 1
  fi
  PREVIOUS="$BUILD_DIR/previous.app"
  if ! /usr/bin/codesign --verify --deep --strict "$DEST" 2>/dev/null; then
    PREVIOUS="$(mktemp -d "$DIST_DIR/.rdive-previous.XXXXXX")/$APP_NAME.app.previous"
    echo "==> Retaining modified previous bundle at $PREVIOUS"
  fi
  mv "$DEST" "$PREVIOUS"
fi
if ! mv "$APP_BUNDLE" "$DEST"; then
  if [[ -n "${PREVIOUS:-}" ]]; then mv "$PREVIOUS" "$DEST"; fi
  exit 1
fi
APP_BUNDLE="$DEST"
echo "==> Verified app ready: $APP_BUNDLE"

if [[ "$APP_ONLY" -eq 1 ]]; then
  exit 0
fi

# 6. Assemble DMG staging folder (App + /Applications symlink + One-Click CLI Installer)
STAGE_DIR="$BUILD_DIR/dmg"
mkdir "$STAGE_DIR"

cp -R "$APP_BUNDLE" "$STAGE_DIR/${APP_NAME}.app"
ln -s /Applications "$STAGE_DIR/Applications"

cat > "$STAGE_DIR/Install-CLI-and-Runtime.command" <<'CMD'
#!/usr/bin/env bash
set -euo pipefail
DMG_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_RES="$DMG_DIR/APUS Reflex Dive.app/Contents/Resources/app"
INSTALLER="$APP_RES/scripts/install.sh"

echo "============================================================"
echo "  APUS Reflex Dive — 一键安装向导 (One-Click Mac Setup)"
echo "============================================================"
echo ""
echo "请选择安装模式："
echo "  [1] 普通推荐（快速安装 · 自动接入本机 Claude/Codex/Gemini CLI 或远程端点）"
echo "  [2] Apple Silicon 全离线模式（额外安装本地 MLX 视觉模型引擎，断网可用）"
echo "  [3] 立即配置远程 APUS-Reflex 高速端点（输入 URL / API Key）"
echo ""
read -r -p "请输入选项 [默认 1]: " choice

case "${choice:-1}" in
  2)
    bash "$INSTALLER" --from-bundle --mlx
    ;;
  3)
    read -r -p "远程 APUS-Reflex URL (例如 http://127.0.0.1:8100): " rurl
    read -rs -p "API Key (如无直接回车): " rkey
    echo
    bash "$INSTALLER" --from-bundle --backend remote --remote-url "${rurl:-http://127.0.0.1:8100}" --api-key "${rkey:-}"
    ;;
  *)
    bash "$INSTALLER" --from-bundle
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

快速安装说明（简体中文）
------------------------
1. 将「APUS Reflex Dive.app」拖入「Applications（应用程序）」文件夹（macOS .dmg 标准安装方式）。
2. 直接从「应用程序」打开「APUS Reflex Dive」——首次启动会自动初始化轻量本地 Python 3.13 运行时，
   无需再手动双击 Install-CLI-and-Runtime.command（仅在需要交互式配置离线 MLX / 终端 CLI 时按需使用）。
3. 点击右上角菜单栏闪电图标，在设置中配置模型并开启以下系统权限：
   - 录屏与系统录音（用于后台读取窗口画面）
   - 辅助功能（用于零抢焦点后台点击）
   - 麦克风（可选，用于本地离线语音指令）
   开启权限后，请右键菜单栏图标选择「Restart APUS Reflex Dive」完全重启生效。

如遇「Apple 无法验证……」（预览版未公证构建提示）：
  - 请先核对下载来源与发布页 SHA-256 校验值；
  - 弹窗中点击「完成」（切勿点「移到废纸篓」），然后打开
    「系统设置 -> 隐私与安全性」，滚到底部「安全性」区域点击「仍要打开」确认；
  - 或等待正式 Apple 公证版本，亦可从源码运行 ./scripts/install.sh 本地构建。

Quick Start (English)
---------------------
1. Drag "APUS Reflex Dive.app" into the "Applications" folder.
2. Open "APUS Reflex Dive" directly from Applications — first launch automatically
   initializes the lightweight Python 3.13 runtime. You do NOT need to run
   "Install-CLI-and-Runtime.command" unless you want optional interactive MLX/CLI setup.
3. Click the menu bar bolt icon to configure your model and grant permissions in
   System Settings -> Privacy & Security (Screen Recording, Accessibility, optional
   Microphone), then right-click the menu bar icon -> "Restart APUS Reflex Dive".

If Gatekeeper warns on an ad-hoc preview build ("Apple could not verify..."):
  - Verify the release origin and SHA-256 checksum first.
  - Click "Done" (not "Move to Trash"), open System Settings -> Privacy & Security ->
    Security, and click "Open Anyway" — or use a notarized release / build from source
    via ./scripts/install.sh.
EOF

echo "==> Packaging compressed disk image: $DMG_NAME ..."
/usr/bin/hdiutil create \
  -volname "$APP_NAME" \
  -srcfolder "$STAGE_DIR" \
  -ov \
  -format UDZO \
  "$DMG_PATH"

if [[ "$SIGN_ID" != "-" ]]; then
  if [[ "$USE_NOTARY_SIGNING" -eq 1 ]]; then
    if [[ -n "${APPLE_SIGN_KEYCHAIN:-}" ]]; then
      /usr/bin/codesign --force --timestamp --keychain "$APPLE_SIGN_KEYCHAIN" --sign "$SIGN_ID" "$DMG_PATH"
    else
      /usr/bin/codesign --force --timestamp --sign "$SIGN_ID" "$DMG_PATH"
    fi
  else
    if [[ -n "${APPLE_SIGN_KEYCHAIN:-}" ]]; then
      /usr/bin/codesign --force --keychain "$APPLE_SIGN_KEYCHAIN" --sign "$SIGN_ID" "$DMG_PATH"
    else
      /usr/bin/codesign --force --sign "$SIGN_ID" "$DMG_PATH"
    fi
  fi
fi

if [[ -n "${APPLE_NOTARY_PROFILE:-}" ]]; then
  echo "==> Submitting DMG for Apple notarization (profile: $APPLE_NOTARY_PROFILE)..."
  /usr/bin/xcrun notarytool submit "$DMG_PATH" --keychain-profile "$APPLE_NOTARY_PROFILE" --wait
  /usr/bin/xcrun stapler staple "$DMG_PATH"
  echo "==> Notarized and stapled DMG: $DMG_PATH"
fi

/usr/bin/hdiutil verify "$DMG_PATH"
if [[ "$SIGN_ID" != "-" ]]; then /usr/bin/codesign --verify --verbose=2 "$DMG_PATH"; fi
if [[ -e "$DIST_DIR/$DMG_NAME" ]] && ! /usr/bin/hdiutil imageinfo "$DIST_DIR/$DMG_NAME" >/dev/null 2>&1; then
  echo "Refusing to replace a non-disk-image at $DIST_DIR/$DMG_NAME." >&2
  exit 1
fi
mv "$DMG_PATH" "$DIST_DIR/$DMG_NAME"
echo "==> Verified DMG ready: $DIST_DIR/$DMG_NAME"
