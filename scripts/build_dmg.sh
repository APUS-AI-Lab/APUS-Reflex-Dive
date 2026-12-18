#!/usr/bin/env bash
# Build self-contained macOS `APUS Reflex Dive.app`, beautified `.dmg`, and double-click `.pkg`
#
# Usage:
#   ./scripts/build_dmg.sh              # Build self-contained .app + beautified .dmg + .pkg
#   ./scripts/build_dmg.sh --app-only   # Build only dist/APUS Reflex Dive.app
#   ./scripts/build_dmg.sh --dmg-only   # Build dist/APUS Reflex Dive.app + .dmg (skip .pkg)
set -euo pipefail

APP_ONLY=0
DMG_ONLY=0
if [[ $# -eq 1 && "$1" == "--app-only" ]]; then
  APP_ONLY=1
elif [[ $# -eq 1 && "$1" == "--dmg-only" ]]; then
  DMG_ONLY=1
elif [[ $# -ne 0 ]]; then
  echo "Usage: $0 [--app-only|--dmg-only]" >&2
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
if [[ "$APP_ONLY" -eq 0 && "$DMG_ONLY" -eq 0 && -n "${APPLE_NOTARY_PROFILE:-}" && -z "${APPLE_INSTALLER_SIGN_IDENTITY:-}" ]]; then
  echo "Notarizing the .pkg requires APPLE_INSTALLER_SIGN_IDENTITY (or pass --dmg-only)." >&2
  exit 1
fi

# Prepare everything privately. A failed compile must not erase an earlier build.
mkdir -p "$DIST_DIR"
BUILD_DIR="$(mktemp -d "$DIST_DIR/.rdive-build.XXXXXX")"
DMG_MOUNT=""
cleanup() {
  if [[ -n "$DMG_MOUNT" && -d "$DMG_MOUNT" ]]; then
    /usr/bin/hdiutil detach "$DMG_MOUNT" -force >/dev/null 2>&1 || true
  fi
  rm -rf "$BUILD_DIR"
}
trap cleanup EXIT
APP_BUNDLE="$BUILD_DIR/$APP_NAME.app"
DMG_PATH="$BUILD_DIR/$DMG_NAME"

echo "==> Building self-contained ${APP_NAME}.app (v${VERSION}, ${ARCH})..."
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources/app"

# 1. Generate native AppIcon.icns
"$PYTHON" -I "$ROOT/scripts/make_icon.py" "$APP_BUNDLE/Contents/Resources/AppIcon.icns"

# 2. Bundle Python source, community YAML recipes, & scripts into Contents/Resources/app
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

# 2b. Bundle standalone relocatable CPython 3.13 + core runtime dependencies into Contents/Resources/runtime
"$PYTHON" -I "$ROOT/scripts/bundle_python_runtime.py" \
  "$ROOT/pyproject.toml" \
  "$APP_BUNDLE/Contents/Resources/runtime"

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

# 5. Inside-out Mach-O code signing (compatible with Apple notarization & Hardened Runtime):
# - APPLE_SIGN_IDENTITY="-" (default): ad-hoc signature (CDHash changes each build)
# - Developer ID Application / notarization: Hardened Runtime + secure timestamp + python entitlements
# - Local / Apple Development certificate: stable TCC identity across local rebuilds without requiring timestamp server
SIGN_ID="${APPLE_SIGN_IDENTITY:--}"
USE_NOTARY_SIGNING=0
if [[ -n "${APPLE_NOTARY_PROFILE:-}" || "$SIGN_ID" == "Developer ID Application:"* ]]; then
  USE_NOTARY_SIGNING=1
fi
PY_ENTITLEMENTS="$ROOT/scripts/macos_python_entitlements.plist"

sign_macho() {
  local target="$1"
  local entitlements="${2:-}"
  set -- /usr/bin/codesign --force
  if [[ "$SIGN_ID" == "-" ]]; then
    set -- "$@" --sign -
  elif [[ "$USE_NOTARY_SIGNING" -eq 1 ]]; then
    set -- "$@" --options runtime --timestamp
    if [[ -n "$entitlements" ]]; then
      set -- "$@" --entitlements "$entitlements"
    fi
    if [[ -n "${APPLE_SIGN_KEYCHAIN:-}" ]]; then
      set -- "$@" --keychain "$APPLE_SIGN_KEYCHAIN"
    fi
    set -- "$@" --sign "$SIGN_ID"
  else
    if [[ -n "${APPLE_SIGN_KEYCHAIN:-}" ]]; then
      set -- "$@" --keychain "$APPLE_SIGN_KEYCHAIN"
    fi
    set -- "$@" --sign "$SIGN_ID"
  fi
  set -- "$@" "$target"
  "$@"
}

# Sign nested shared libraries (.dylib / .so) first, then bundled python3, then Swift launcher, then outer .app
while IFS= read -r -d '' nested_bin; do
  sign_macho "$nested_bin"
done < <(find "$APP_BUNDLE/Contents/Resources/runtime" -type f \( -name '*.dylib' -o -name '*.so' \) -print0)

sign_macho "$APP_BUNDLE/Contents/Resources/runtime/bin/python3" "$PY_ENTITLEMENTS"
sign_macho "$APP_BUNDLE/Contents/MacOS/APUSReflexDive"
sign_macho "$APP_BUNDLE"

if [[ "$SIGN_ID" == "-" ]]; then
  echo "==> Signed inside-out with an ad-hoc signature for local testing."
  echo "    Note: ad-hoc rebuilds change CDHash; if Screen Recording stays denied after replacing an app, run:"
  echo "          tccutil reset ScreenCapture ai.apus.reflexdive"
elif [[ "$USE_NOTARY_SIGNING" -eq 1 ]]; then
  echo "==> Signed inside-out with Developer ID + Hardened Runtime."
else
  echo "==> Signed inside-out with local certificate identity (stable TCC identity across rebuilds)."
fi

# Exercise the self-contained packaged entry point offline (NO REFLEXDIVE_PYTHON, empty HOME, no .venv),
# then verify the code signature seal remains intact (zero files written inside .app).
SMOKE_HOME="$BUILD_DIR/smoke-home"
mkdir -p "$SMOKE_HOME"
CLI_VERSION="$(
  cd "$BUILD_DIR" && \
  env -i HOME="$SMOKE_HOME" PATH="/usr/bin:/bin" REFLEXDIVE_SKIP_DEV_VENV=1 \
    "$APP_BUNDLE/Contents/MacOS/APUSReflexDive" --cli --version
)"
if [[ "$CLI_VERSION" != "rdive $VERSION" ]]; then
  echo "Unexpected bundled CLI version: $CLI_VERSION" >&2
  exit 1
fi
env -i HOME="$SMOKE_HOME" PATH="/usr/bin:/bin" \
  PYTHONDONTWRITEBYTECODE=1 PYTHONSAFEPATH=1 PYTHONNOUSERSITE=1 \
  PYTHONPATH="$APP_BUNDLE/Contents/Resources/app" \
  "$APP_BUNDLE/Contents/Resources/runtime/bin/python3" -B -P -c \
  'import json, sqlite3, ssl, PIL, Quartz, ScreenCaptureKit, Vision, reflexdive; assert reflexdive.__version__'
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
echo "==> Verified self-contained app ready: $APP_BUNDLE"

if [[ "$APP_ONLY" -eq 1 ]]; then
  exit 0
fi

# 6. Assemble beautified DMG staging folder (App + /Applications symlink + Retina background + bilingual guide)
STAGE_DIR="$BUILD_DIR/dmg"
mkdir -p "$STAGE_DIR/.background"

cp -R "$APP_BUNDLE" "$STAGE_DIR/${APP_NAME}.app"
ln -s /Applications "$STAGE_DIR/Applications"
"$PYTHON" -I "$ROOT/scripts/make_dmg_bg.py" "$STAGE_DIR/.background/dmg-bg.png"

cat > "$STAGE_DIR/README-Install.txt" <<EOF
APUS Reflex Dive v${VERSION} (${ARCH})
======================================

快速安装说明（简体中文）
------------------------
1. 将「APUS Reflex Dive.app」拖入右侧「Applications（应用程序）」文件夹即可完成安装
   （也可使用同版本 .pkg 双击安装器自动安装到应用程序）。
2. 直接从「应用程序」打开「APUS Reflex Dive」——应用已内置独立 Python 3.13 与核心视觉感知运行时，
   首次启动无需联网下载依赖、无需打开终端命令行，开箱即用。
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
1. Drag "APUS Reflex Dive.app" into the "Applications" folder
   (or run the companion double-click .pkg installer).
2. Open "APUS Reflex Dive" directly from Applications — it ships with a self-contained
   Python 3.13 + core vision runtime, requiring zero terminal commands and zero
   first-run dependency downloads.
3. Click the menu bar bolt icon to configure your model and grant permissions in
   System Settings -> Privacy & Security (Screen Recording, Accessibility, optional
   Microphone), then right-click the menu bar icon -> "Restart APUS Reflex Dive".

If Gatekeeper warns on an ad-hoc preview build ("Apple could not verify..."):
  - Verify the release origin and SHA-256 checksum first.
  - Click "Done" (not "Move to Trash"), open System Settings -> Privacy & Security ->
    Security, and click "Open Anyway" — or use a notarized release / build from source
    via ./scripts/install.sh.
EOF

echo "==> Packaging beautified compressed disk image: $DMG_NAME ..."
DMG_RW="$BUILD_DIR/rw.dmg"
DMG_MOUNT="$BUILD_DIR/mnt"
/usr/bin/hdiutil create \
  -volname "$APP_NAME" \
  -srcfolder "$STAGE_DIR" \
  -fs HFS+ \
  -format UDRW \
  -ov \
  "$DMG_RW" >/dev/null

mkdir -p "$DMG_MOUNT"
if /usr/bin/hdiutil attach "$DMG_RW" -readwrite -noverify -noautoopen -mountpoint "$DMG_MOUNT" >/dev/null 2>&1; then
  # Best-effort Finder icon layout + Retina background; bounded timeout prevents hangs in headless/CI sessions.
  /usr/bin/osascript - "$DMG_MOUNT" <<'OSA' >/dev/null 2>&1 &
on run argv
  set mountPath to item 1 of argv
  set mountAlias to POSIX file mountPath as alias
  set bgAlias to POSIX file (mountPath & "/.background/dmg-bg.png") as alias
  tell application "Finder"
    open mountAlias
    set win to container window of mountAlias
    set current view of win to icon view
    set toolbar visible of win to false
    set statusbar visible of win to false
    set the bounds of win to {160, 140, 760, 520}
    set opts to the icon view options of win
    set arrangement of opts to not arranged
    set icon size of opts to 96
    set background picture of opts to bgAlias
    set position of item "APUS Reflex Dive.app" of win to {175, 210}
    set position of item "Applications" of win to {425, 210}
    set position of item "README-Install.txt" of win to {300, 330}
    close win
    open mountAlias
    update mountAlias without registering applications
    delay 1
    close container window of mountAlias
  end tell
end run
OSA
  OSA_PID=$!
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    kill -0 "$OSA_PID" 2>/dev/null || break
    sleep 1
  done
  if kill -0 "$OSA_PID" 2>/dev/null; then
    kill "$OSA_PID" 2>/dev/null || true
  fi
  wait "$OSA_PID" 2>/dev/null || true
  /bin/sync
  /usr/bin/hdiutil detach "$DMG_MOUNT" >/dev/null 2>&1 || /usr/bin/hdiutil detach "$DMG_MOUNT" -force >/dev/null 2>&1 || true
fi

/usr/bin/hdiutil convert "$DMG_RW" -format UDZO -imagekey zlib-level=9 -ov -o "$DMG_PATH" >/dev/null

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

# 7. Build native macOS double-click .pkg installer unless --dmg-only
if [[ "$DMG_ONLY" -eq 0 ]]; then
  "$ROOT/scripts/build_pkg.sh" "$APP_BUNDLE"
fi
