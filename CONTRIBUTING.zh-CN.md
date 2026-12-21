# 参与贡献 APUS-Reflex-Dive

[English](CONTRIBUTING.md) | **简体中文**

感谢你对本项目的关注。

## 开发环境

环境要求：macOS 14+（Apple Silicon）、Python 3.13、[uv](https://docs.astral.sh/uv/getting-started/installation/)，以及带 `swiftc` 的 Xcode 或 Command Line Tools。Node.js 为可选，用于运行菜单交互测试。

```bash
git clone https://github.com/APUS-AI-Lab/APUS-Reflex-Dive.git
cd APUS-Reflex-Dive
uv sync --locked --extra dev --inexact --python 3.13
.venv/bin/python -I -c 'from pathlib import Path; import reflexdive; p = Path(reflexdive.__file__).resolve(); print(p); assert p.parent == Path.cwd().resolve() / "reflexdive"'
.venv/bin/rdive --version
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python -m pytest -q
```

可选工作流可追加 `--extra voice` 或 `--extra mlx`。缺少 Node.js 时菜单交互测试会被标记为 skipped；缺少 NumPy 或国际象棋规则包时对应可选测试也会跳过。单独运行说明见 [任务控制与复验](docs/feat-task-loop/使用与复验.md)。

要在检出中运行本地 Web 控制中心，使用 `.venv/bin/rdive ui`，结束后在终端按 Ctrl+C。

## 在已审查的检出上本地构建

```bash
./scripts/check_local_build.sh
```

脚本会在当前目录创建 `.venv`，按锁文件安装开发依赖，核对源码来源，运行 Ruff 与 pytest，构建 wheel、自包含 App、DMG 与 `.pkg` 安装器，并验证签名、包内容与 SHA-256。产物位于 `dist/`。脚本使用本地临时签名，不上传公证，也不会替换系统里已安装的应用。

如要检查 GitHub PR，请先审查其代码，再将 `123` 替换为 PR 编号：

```bash
git clone https://github.com/APUS-AI-Lab/APUS-Reflex-Dive.git
cd APUS-Reflex-Dive
PR=123
git fetch origin "pull/$PR/head"
git switch --detach FETCH_HEAD
git rev-parse HEAD
./scripts/check_local_build.sh
```

### 分步构建 wheel 与 macOS 应用

```bash
uv build --wheel --python .venv/bin/python
VERSION="$(.venv/bin/python -I -c 'from importlib.metadata import version; print(version("apus-reflex-dive"))')"
WHEEL="dist/apus_reflex_dive-${VERSION}-py3-none-any.whl"
.venv/bin/python -m zipfile -t "$WHEEL"

# 仅迭代应用时可用 ./scripts/build_dmg.sh --app-only。
./scripts/build_dmg.sh
APP="dist/APUS Reflex Dive.app"
DMG="dist/APUS-Reflex-Dive-${VERSION}-$(uname -m).dmg"
codesign --verify --deep --strict --verbose=2 "$APP"
REFLEXDIVE_PYTHON="$PWD/.venv/bin/python" "$APP/Contents/MacOS/APUSReflexDive" --cli --version
codesign --verify --deep --strict --verbose=2 "$APP"
hdiutil verify "$DMG"
shasum -a 256 "$WHEEL" "$DMG"
```

原生构建以 macOS 14.0 为部署目标编译 Swift 启动器，校验 Mach-O 最低版本，打包 Python 源码与 Web UI，并默认使用临时签名。仅检查部署目标并不能证明兼容更旧的系统。首次启动需要 Python 运行时，安装器可下载依赖。上面的冒烟测试固定使用检出环境解释器，在不打开窗口的情况下调用内置 CLI，然后检查启动后签名是否保持。

用于分发时，通过 `APPLE_SIGN_IDENTITY` 配置 Developer ID。同时提供 `APPLE_NOTARY_PROFILE` 会将 DMG 提交 Apple 公证。仅在进行已授权的发布时设置这些变量。本地签名与镜像校验不能证明已公证。

**重新构建或升级 ad-hoc 应用后的屏幕录制权限**：macOS 会将 ad-hoc 签名应用（`APPLE_SIGN_IDENTITY=-`）的屏幕录制 TCC 授权绑定到每次构建的 `cdhash`。替换 ad-hoc `.app` 后 —— 或 `/Applications`、`~/Applications`、`dist/` 存在多个副本时 —— 系统设置中的开关可能仍显示开启，但 macOS 会再次弹窗并隐藏窗口标题。请在 **系统设置 → 隐私与安全性 → 屏幕与系统音频录制** 中用 `-` 删除旧记录（或运行 `tccutil reset ScreenCapture ai.apus.reflexdive`），重新添加唯一的已安装应用，并完全退出后重新打开。若想在本地重建时保留权限且不使用 Developer ID，可在 **钥匙串访问 → 证书助理 → 创建证书** 中创建受信任的本地代码签名证书（`Certificate Type: Code Signing`），构建时传入 `APPLE_SIGN_IDENTITY="<证书名称>"`。

### 验证升级并记录证据

测试新包前先退出所有旧的菜单栏实例。测试已安装副本时，将 PR 修改的源文件与 `Contents/Resources/app/` 中的副本对比，再启动该确切的应用：

```bash
cmp reflexdive/cli.py "dist/APUS Reflex Dive.app/Contents/Resources/app/reflexdive/cli.py"
command -v rdive || true
REFLEXDIVE_PYTHON="$PWD/.venv/bin/python" "dist/APUS Reflex Dive.app/Contents/MacOS/APUSReflexDive"
```

PATH 中已有的 `rdive` 可能指向其他检出；本地测试请使用 `.venv/bin/rdive`。每个 PR 请报告提交号、主机与解释器版本、回归结果、产物校验值、签名模式以及对变更工作流的真实检查结果。无法执行的检查请注明。报告中不要包含凭据或私密屏幕内容。

## Pull Request

- 常规功能与修复 PR 请指向 `dev`；发布时将 `dev` 合并到 `main`，并等待维护者批准。
- 描述用户可见的问题、原因与修复方式。
- 附上提交号、macOS 版本、架构、工具版本以及测试和构建结果。
- 对变更的工作流做一次真实检查，并总结证据（不含凭据与私密屏幕内容）。
- 注明未能执行的检查及原因。

## 代码与 UI 约定

- 遵循现有 Python 风格，提交前运行 Ruff。
- 修改弹窗文案时同步维护全部四种语言（`zh`、`en`、`ja`、`ko`）。
- 行为变更请补充或更新测试。
- 不要提交 API Key、个人端点、私有 URL 或包含隐私数据的截图。
- 保持改动聚焦，避免在同一 PR 中混入无关重构。

## 安全

安全漏洞请勿公开提 issue，请私下联系维护者。
