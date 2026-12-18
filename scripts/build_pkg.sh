#!/usr/bin/env bash
# Build a native macOS double-click `.pkg` installer for `APUS Reflex Dive.app`.
#
# Usage:
#   ./scripts/build_pkg.sh [path/to/APUS Reflex Dive.app]
#
# Environment variables (optional, for distribution):
#   APPLE_INSTALLER_SIGN_IDENTITY  e.g. "Developer ID Installer: Company (TEAMID)"
#   APPLE_SIGN_KEYCHAIN            Optional keychain path for signing
#   APPLE_NOTARY_PROFILE           Keychain profile for xcrun notarytool + stapler
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
PYTHON="$ROOT/.venv/bin/python"
if [[ ! -x "$PYTHON" ]]; then
  echo "Missing .venv. Run uv sync --locked --extra dev --inexact --python 3.13 first." >&2
  exit 1
fi

VERSION="$("$PYTHON" -I -c 'import sys, tomllib; print(tomllib.load(open(sys.argv[1], "rb"))["project"]["version"])' "$ROOT/pyproject.toml")"
ARCH="$(uname -m)"
APP_NAME="APUS Reflex Dive"
APP_BUNDLE="${1:-$ROOT/dist/${APP_NAME}.app}"
DIST_DIR="$ROOT/dist"
PKG_NAME="APUS-Reflex-Dive-${VERSION}-${ARCH}.pkg"

if [[ ! -d "$APP_BUNDLE" ]]; then
  echo "Missing app bundle at $APP_BUNDLE. Build it first with ./scripts/build_dmg.sh --app-only." >&2
  exit 1
fi
if [[ -L "$DIST_DIR" || -L "$DIST_DIR/$PKG_NAME" ]]; then
  echo "Refusing to replace a symlink in build outputs." >&2
  exit 1
fi
if [[ -n "${APPLE_NOTARY_PROFILE:-}" && -z "${APPLE_INSTALLER_SIGN_IDENTITY:-}" ]]; then
  echo "Notarizing a .pkg requires APPLE_INSTALLER_SIGN_IDENTITY (Developer ID Installer)." >&2
  exit 1
fi

BUILD_DIR="$(mktemp -d "$DIST_DIR/.rdive-pkg.XXXXXX")"
trap 'rm -rf "$BUILD_DIR"' EXIT

PAYLOAD_ROOT="$BUILD_DIR/root"
RESOURCES_DIR="$BUILD_DIR/resources"
mkdir -p "$PAYLOAD_ROOT/Applications" "$RESOURCES_DIR"
cp -R "$APP_BUNDLE" "$PAYLOAD_ROOT/Applications/${APP_NAME}.app"

# Generate component plist and explicitly disable relocation so macOS Installer
# ALWAYS installs to /Applications/APUS Reflex Dive.app instead of updating a dev build folder.
COMP_PLIST="$BUILD_DIR/component.plist"
/usr/bin/pkgbuild --analyze --root "$PAYLOAD_ROOT" "$COMP_PLIST" >/dev/null
"$PYTHON" -I - "$COMP_PLIST" <<'PY'
import plistlib, sys
from pathlib import Path

path = Path(sys.argv[1])
items = plistlib.loads(path.read_bytes())
for item in items:
    item["BundleIsRelocatable"] = False
    item["BundleHasStrictIdentifier"] = True
    item["BundleOverwriteAction"] = "upgrade"
path.write_bytes(plistlib.dumps(items))
PY

COMP_PKG="$BUILD_DIR/component.pkg"
/usr/bin/pkgbuild \
  --root "$PAYLOAD_ROOT" \
  --component-plist "$COMP_PLIST" \
  --identifier "ai.apus.reflexdive.pkg" \
  --version "$VERSION" \
  --install-location "/" \
  "$COMP_PKG" >/dev/null

cat > "$RESOURCES_DIR/welcome.html" <<HTML
<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"><style>
body { font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; color: #1f2937; line-height: 1.6; padding: 8px 4px; }
h1 { font-size: 20px; margin: 0 0 10px; }
p { font-size: 13px; margin: 8px 0; }
ul { font-size: 13px; padding-left: 18px; }
</style></head>
<body>
<h1>欢迎安装 APUS Reflex Dive v${VERSION}</h1>
<p>本安装程序会将 <strong>APUS Reflex Dive.app</strong> 自动安装到「应用程序（/Applications）」。</p>
<ul>
  <li>已内置独立 Python 3.13 与核心视觉感知运行时，<strong>首次启动无需联网下载依赖、无需打开终端</strong>。</li>
  <li>安装完成后，从「应用程序」打开 APUS Reflex Dive，点击右上角菜单栏闪电图标即可开始使用。</li>
</ul>
<p>This installer places the self-contained <strong>APUS Reflex Dive.app</strong> into <code>/Applications</code> with zero terminal setup.</p>
</body>
</html>
HTML

cat > "$RESOURCES_DIR/conclusion.html" <<HTML
<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"><style>
body { font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; color: #1f2937; line-height: 1.6; padding: 8px 4px; }
h1 { font-size: 20px; margin: 0 0 10px; color: #15803d; }
p, li { font-size: 13px; }
ol { padding-left: 18px; }
</style></head>
<body>
<h1>安装完成</h1>
<ol>
  <li>前往「应用程序（Applications）」打开 <strong>APUS Reflex Dive</strong>。</li>
  <li>点击右上角菜单栏闪电图标，配置模型并在「系统设置 → 隐私与安全性」开启<strong>录屏与系统录音</strong>与<strong>辅助功能</strong>。</li>
  <li>开启权限后，右键菜单栏图标选择 <strong>Restart APUS Reflex Dive</strong> 即可生效。</li>
</ol>
</body>
</html>
HTML

DIST_XML="$BUILD_DIR/distribution.xml"
cat > "$DIST_XML" <<XML
<?xml version="1.0" encoding="utf-8"?>
<installer-gui-script minSpecVersion="2">
  <title>APUS Reflex Dive v${VERSION}</title>
  <options customize="never" require-scripts="false" hostArchitectures="${ARCH}"/>
  <domains enable_localSystem="true" enable_currentUserHome="false"/>
  <welcome file="welcome.html" mime-type="text/html"/>
  <conclusion file="conclusion.html" mime-type="text/html"/>
  <choices-outline>
    <line choice="default"/>
  </choices-outline>
  <choice id="default" visible="false">
    <pkg-ref id="ai.apus.reflexdive.pkg"/>
  </choice>
  <pkg-ref id="ai.apus.reflexdive.pkg" version="${VERSION}" onConclusion="none">component.pkg</pkg-ref>
</installer-gui-script>
XML

PKG_OUT="$BUILD_DIR/$PKG_NAME"
set -- /usr/bin/productbuild \
  --distribution "$DIST_XML" \
  --resources "$RESOURCES_DIR" \
  --package-path "$BUILD_DIR"
if [[ -n "${APPLE_INSTALLER_SIGN_IDENTITY:-}" ]]; then
  set -- "$@" --sign "$APPLE_INSTALLER_SIGN_IDENTITY"
  if [[ -n "${APPLE_SIGN_KEYCHAIN:-}" ]]; then
    set -- "$@" --keychain "$APPLE_SIGN_KEYCHAIN"
  fi
  if [[ -n "${APPLE_NOTARY_PROFILE:-}" || "$APPLE_INSTALLER_SIGN_IDENTITY" == "Developer ID Installer:"* ]]; then
    set -- "$@" --timestamp
  fi
fi
set -- "$@" "$PKG_OUT"
"$@" >/dev/null

if [[ -n "${APPLE_NOTARY_PROFILE:-}" ]]; then
  echo "==> Submitting PKG for Apple notarization (profile: $APPLE_NOTARY_PROFILE)..."
  /usr/bin/xcrun notarytool submit "$PKG_OUT" --keychain-profile "$APPLE_NOTARY_PROFILE" --wait
  /usr/bin/xcrun stapler staple "$PKG_OUT"
  echo "==> Notarized and stapled PKG: $PKG_OUT"
fi

# Verify package payload contains the target app bundle and bundled runtime under Applications
PAYLOAD_FILES="$(/usr/sbin/pkgutil --payload-files "$PKG_OUT")"
if [[ "$PAYLOAD_FILES" != *"./Applications/${APP_NAME}.app/Contents/MacOS/APUSReflexDive"* ]] || \
   [[ "$PAYLOAD_FILES" != *"./Applications/${APP_NAME}.app/Contents/Resources/runtime/bin/python3"* ]]; then
  echo "PKG verification failed: missing Applications/${APP_NAME}.app payload." >&2
  exit 1
fi
if [[ -n "${APPLE_INSTALLER_SIGN_IDENTITY:-}" ]]; then
  /usr/sbin/pkgutil --check-signature "$PKG_OUT"
fi

mv "$PKG_OUT" "$DIST_DIR/$PKG_NAME"
echo "==> Verified PKG ready: $DIST_DIR/$PKG_NAME"
