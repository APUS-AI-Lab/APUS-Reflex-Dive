# APUS Reflex Dive — macOS 正式签名、Apple 公证与发版指南

本指南面向持有 **Apple Developer Program（组织/个人付费开发者账号）证书与密钥** 的发版同事。
按本文操作即可一键产出 **Apple 官方公证（Notarized & Stapled）** 的：

- **自包含离线 `.app`**（`APUS Reflex Dive.app`，内嵌独立 Python 3.13 + 核心视觉依赖，首次启动零联网、零终端）
- **美化 `.dmg`**（`APUS-Reflex-Dive-<ver>-arm64.dmg`，拖入「应用程序」即可直接打开）
- **原生双击 `.pkg` 安装器**（`APUS-Reflex-Dive-<ver>-arm64.pkg`，小白双击下一步自动安装到 `/Applications`）

公证完成后，所有 macOS 用户从浏览器/GitHub 下载都不会再遇到「Apple 无法验证 / 已损坏 / 移到废纸篓」拦截弹窗。

---

## 1. 事前准备（一次性检查）

### 1.1 构建机环境要求
- **机型与系统**：Apple Silicon Mac（`arm64`），macOS 14+
- **基础工具**：
  - Xcode 或 Command Line Tools（含 `swiftc`、`codesign`、`xcrun notarytool`、`stapler`、`pkgbuild`、`productbuild`）
  - [`uv`](https://docs.astral.sh/uv/getting-started/installation/)（用于拉取锁定的独立 Python 3.13 运行时和依赖）
  - 可选：`gh`（GitHub CLI，用于上传 Release 产物）

确认工具就绪：
```bash
uname -m                   # 应输出 arm64
xcrun swiftc --version
xcrun notarytool --version
uv --version
```

### 1.2 检查所需 Apple 证书（两张证书）

在终端运行：
```bash
security find-identity -v
```

完整发版（`.app` + `.dmg` + `.pkg`）需要钥匙串里同时有这两张有效证书：

| 证书类型 | 名称前缀 | 用途 | 环境变量 |
| :--- | :--- | :--- | :--- |
| **Developer ID Application** | `Developer ID Application: <名称> (<TEAMID>)` | 签名 `.app` 内所有 Mach-O 二进制、动态库、Python 运行时及 `.dmg` | `APPLE_SIGN_IDENTITY` |
| **Developer ID Installer** | `Developer ID Installer: <名称> (<TEAMID>)` | 签名 `.pkg` 双击安装器 | `APPLE_INSTALLER_SIGN_IDENTITY` |

> **提示**：如果暂时只有 `Developer ID Application` 证书、还没有 `Developer ID Installer` 证书，可以先只发公证版 `.dmg`（加 `--dmg-only` 参数，见第 4.2 节）；待申请并导入 `Developer ID Installer` 后即可同时签发公证版 `.pkg`。

如果证书是从另一台机器导出的 `.p12`，双击导入到「登录（login）」钥匙串即可（或导入到独立钥匙串并通过 `APPLE_SIGN_KEYCHAIN` 指定路径）。

---

## 2. 一次性配置 Apple 公证凭证（Notarytool Profile）

只需要在构建机执行一次，凭证会安全保存在 macOS 钥匙串中，**无需在脚本或命令里写明文密码**。

### 方式 A（推荐，团队 / CI 最佳实践）：App Store Connect API Key（`.p8`）
在 [App Store Connect → 用户和访问 → 集成 → App Store Connect API](https://appstoreconnect.apple.com/access/integrations/api) 生成密钥（权限选 Developer 即可），记录：
- `Key ID`（例如 `ABC123DEF4`）
- `Issuer ID`（UUID，例如 `11111111-2222-3333-4444-555555555555`）
- 下载的私钥文件 `AuthKey_ABC123DEF4.p8`（**切勿提交到 Git**）

存入钥匙串 Profile（这里起名为 `apus-notary`）：
```bash
xcrun notarytool store-credentials "apus-notary" \
  --key /path/to/AuthKey_ABC123DEF4.p8 \
  --key-id "ABC123DEF4" \
  --issuer "11111111-2222-3333-4444-555555555555"
```

### 方式 B：Apple ID + App 专用密码（App-Specific Password）
在 [account.apple.com](https://account.apple.com) 登录 →「登录和安全性」→「App 专用密码」生成一个专用密码，然后执行：
```bash
xcrun notarytool store-credentials "apus-notary" \
  --apple-id "your-apple-id@company.com" \
  --team-id "YOUR_TEAM_ID" \
  --password "xxxx-xxxx-xxxx-xxxx"
```

验证 Profile 已生效（列出历史公证记录，不报错即通过）：
```bash
xcrun notarytool history --keychain-profile "apus-notary"
```

---

## 3. 拉取待发布代码并同步构建环境

```bash
git clone https://github.com/APUS-AI-Lab/APUS-Reflex-Dive.git
cd APUS-Reflex-Dive

# 切换到要发布的分支或 tag（通常正式发版使用 main，测试发版使用 dev）
git fetch origin
git checkout main
git pull --ff-only origin main

# 核对当前提交号与版本号
git rev-parse --short HEAD
grep '^version =' pyproject.toml

# 按锁定文件准备本地构建环境（使用 uv 独立可重定位 Python 3.13）
uv sync --locked --extra dev --inexact --python 3.13
```

> **重要**：构建脚本会运行 `scripts/bundle_python_runtime.py` 把 `.venv` 对应的独立 CPython 3.13 运行时和核心依赖打包进 `.app`，并用 `otool -L` 自动审计零宿主机绝对路径依赖。请务必使用 `uv sync ... --python 3.13`（不要用 Homebrew 系统 Python，否则 `otool -L` 审计会主动拦截报错）。

可选：先跑一遍无公证本地自检，确认测试全绿：
```bash
./scripts/check_local_build.sh
```

---

## 4. 一键打包 + 签名 + Apple 公证 + 装订（Staple）

### 4.1 完整发版（同时生成并公证 `.app` + `.dmg` + `.pkg`，推荐）

将下面引号中的证书全名替换为第 1.2 节 `security find-identity -v` 的真实输出：

```bash
export APPLE_SIGN_IDENTITY="Developer ID Application: YOUR COMPANY NAME (TEAMID)"
export APPLE_INSTALLER_SIGN_IDENTITY="Developer ID Installer: YOUR COMPANY NAME (TEAMID)"
export APPLE_NOTARY_PROFILE="apus-notary"

# 若证书放在非默认钥匙串，可额外指定（放在默认 login 钥匙串则无需设置）：
# export APPLE_SIGN_KEYCHAIN="$HOME/Library/Keychains/login.keychain-db"

./scripts/build_dmg.sh
```

脚本会自动完成以下全流程：
1. 生成 Retina `AppIcon.icns` 与美化 DMG 背景图 `dmg-bg.png`
2. 打包自包含 `Python 3.13` + 10 个核心依赖（Pillow + PyObjC 全家桶）到 `Contents/Resources/runtime/`，并进行可重定位与动态库链接审计
3. 编译原生 Swift 菜单栏启动器（`arm64-apple-macosx14.0`）
4. **由内而外（Inside-Out）签名**：
   - 先签 `runtime/` 内全部 `.dylib` 与 `.so`
   - 再签 `runtime/bin/python3`（自动附加 `scripts/macos_python_entitlements.plist` 中的 Hardened Runtime 权限：`allow-unsigned-executable-memory`、`disable-library-validation`、`device.audio-input`）
   - 再签 `Contents/MacOS/APUSReflexDive` 与外层 `.app`
5. 在隔离空 `HOME` + 无 `REFLEXDIVE_PYTHON` 的离线环境执行冒烟测试，并再次 `codesign --verify --deep --strict` 确认签名密封完好
6. 打包美化压缩 `.dmg` → 签名 → 提交 `xcrun notarytool submit --wait` → `xcrun stapler staple` 装订公证票据
7. 调用 `scripts/build_pkg.sh` 生成 `.pkg`（已显式设置 `BundleIsRelocatable=false`，确保强制安装到 `/Applications`）→ 使用 `Developer ID Installer` 签名 → 提交 Apple 公证 → 装订公证票据

通常 Apple 公证需要 **1–4 分钟**，完成后产物位于 `dist/`：
- `dist/APUS Reflex Dive.app`
- `dist/APUS-Reflex-Dive-<ver>-arm64.dmg`
- `dist/APUS-Reflex-Dive-<ver>-arm64.pkg`

### 4.2 仅发 `.dmg`（如果暂时只有 Application 证书，还没有 Installer 证书）

```bash
export APPLE_SIGN_IDENTITY="Developer ID Application: YOUR COMPANY NAME (TEAMID)"
export APPLE_NOTARY_PROFILE="apus-notary"

./scripts/build_dmg.sh --dmg-only
```

---

## 5. 发版前必须执行的验收清单

在上传到 GitHub Releases 之前，请逐条运行以下核验（全部应返回 0 且显示 Accepted / validated）：

```bash
VERSION="$(.venv/bin/python -I -c 'import tomllib; print(tomllib.load(open("pyproject.toml","rb"))["project"]["version"])')"
ARCH="$(uname -m)"
APP="dist/APUS Reflex Dive.app"
DMG="dist/APUS-Reflex-Dive-${VERSION}-${ARCH}.dmg"
PKG="dist/APUS-Reflex-Dive-${VERSION}-${ARCH}.pkg"

# 1. 验证 .app 深度严格签名 + Gatekeeper 放行
codesign --verify --deep --strict --verbose=2 "$APP"
spctl -a -vv "$APP"
# 期望输出包含: accepted / source=Notarized Developer ID

# 2. 验证 .dmg 完整性、签名与公证票据装订
hdiutil verify "$DMG"
codesign --verify --verbose=2 "$DMG"
xcrun stapler validate "$DMG"
# 期望输出: The validate action worked!

# 3. 验证 .pkg 签名、公证票据与 Gatekeeper 安装放行（如有构建 .pkg）
pkgutil --check-signature "$PKG"
xcrun stapler validate "$PKG"
spctl --assess -vv --type install "$PKG"
# 期望输出包含: accepted / source=Notarized Developer ID

# 4. 生成 SHA-256 校验值（建议贴到 Release 说明中）
shasum -a 256 "$DMG" "$PKG" > dist/SHA256SUMS.txt
cat dist/SHA256SUMS.txt
```

### 强烈建议：模拟“小白用户从浏览器下载”真实双击验收
1. 给复制出来的 `.dmg` / `.pkg` 人为打上浏览器下载隔离标记（测试 Gatekeeper 真机放行）：
   ```bash
   cp "$DMG" /tmp/test-download.dmg
   xattr -w com.apple.quarantine "0081;65a00000;Safari;" /tmp/test-download.dmg
   open /tmp/test-download.dmg
   ```
2. 把里面的 `APUS Reflex Dive.app` 拖到桌面或 `/Applications` 双击打开：
   - 应仅显示标准的「“APUS Reflex Dive”是从互联网下载的 App，您确定要打开它吗？→ 打开」，**绝不出现**「Apple 无法验证 / 移到废纸篓」。
   - 打开后 1–2 秒右上角菜单栏即出现闪电图标并弹出控制中心，无需任何终端操作。
3. 验收完删除 `/tmp/test-download.dmg`。

---

## 6. 上传到 GitHub Release

如果已登录 `gh` CLI（`gh auth status`）：

### 更新现有 Release（例如替换 `v0.1.0` 的未公证预览包）
```bash
gh release upload "v${VERSION}" \
  "$DMG" "$PKG" "dist/SHA256SUMS.txt" \
  --clobber
```

### 或创建新版本 Release
```bash
gh release create "v${VERSION}" \
  "$DMG" "$PKG" "dist/SHA256SUMS.txt" \
  --title "APUS Reflex Dive v${VERSION} (macOS Apple Silicon — Notarized)" \
  --notes-file dist/SHA256SUMS.txt
```

---

## 7. 常见问题排查

| 现象 / 报错 | 原因与解决方法 |
| :--- | :--- |
| `Notarizing the .pkg requires APPLE_INSTALLER_SIGN_IDENTITY` | 设置了 `APPLE_NOTARY_PROFILE` 但未设置 `Developer ID Installer` 证书。补齐 `APPLE_INSTALLER_SIGN_IDENTITY`，或改用 `./scripts/build_dmg.sh --dmg-only`。 |
| `notarytool submit` 返回 `Invalid` | 用返回的 submission ID 拉取 Apple 详细审计报告：`xcrun notarytool log <SUBMISSION_ID> --keychain-profile "apus-notary"`，里面会精确指出哪个文件缺少签名、timestamp 或 hardened runtime。 |
| `errSecInternalComponent` / 钥匙串弹窗卡住 | 远程 SSH 构建机上钥匙串处于锁定状态，先解锁：`security unlock-keychain "$HOME/Library/Keychains/login.keychain-db"`。 |
| `Found Mach-O binaries linked against host-specific libraries` | `.venv` 使用了非独立的系统/Homebrew Python。删除 `.venv` 后重新执行 `uv sync --locked --extra dev --inexact --python 3.13`。 |
| 签名后 `PyObjC` 崩溃（`EXC_BAD_ACCESS` / `libffi`） | 确认没有手工覆盖 `scripts/macos_python_entitlements.plist` 中的 `com.apple.security.cs.allow-unsigned-executable-memory=true`。 |
| 打包时 `Finder` 窗口美化偶发跳过 | 脚本自带 10 秒超时兜底，在无头/SSH 或未授予防自动化权限时会自动跳过布局脚本，不影响 `.dmg` 有效性与公证；若希望保存图标拖拽排版，请在本地桌面终端首次允许「终端控制访达（Finder）」。 |

---

## 8. 密钥安全红线

- **严禁**把 `.p12`、`.p8`、App 专用密码、API Token 提交进 Git 仓库或贴到 Issue / PR 评论。
- 凭证统一通过 `xcrun notarytool store-credentials` 托管在构建机本机钥匙串中。
- 本地 PR 验证脚本 `./scripts/check_local_build.sh` 已硬编码 `APPLE_NOTARY_PROFILE=''`，绝不会误触发正式公证。
