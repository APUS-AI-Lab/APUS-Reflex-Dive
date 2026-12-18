<div align="center">

# ⚡ APUS Reflex SkyDive (`APUS-Reflex-Dive`)

**A macOS copilot for background window monitoring, voice commands and verified desktop tasks**

*Native `ScreenCaptureKit` + `AXUIElement` + Apple Vision OCR · Local Apple Silicon MLX & Ollama · 5 Cloud Decision APIs · Hard Red-Light Safety Brake*

[![License](https://img.shields.io/badge/License-Apache--2.0-D9461A.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/macOS-14%2B%20Apple%20Silicon-1D1D1F.svg)](#quick-start)
[![Languages](https://img.shields.io/badge/UI%20i18n-ZH%20%7C%20EN%20%7C%20JA%20%7C%20KO-2563EB.svg)](#native-macos-menu-bar-app)
[![Python](https://img.shields.io/badge/Python-3.13-16A34A.svg)](pyproject.toml)

</div>

---

[Quick start](#quick-start) · [从源码编译 / Local PR builds](#local-builds-for-every-pr) · [Model setup](#model-setup) · [单窗口任务与复验](docs/feat-task-loop/使用与复验.md)

## Native macOS Menu Bar App

菜单弹出前会识别当前窗口，显示“自动”及窗口名称。手动改选后保留选择。若窗口关闭或身份不符，请重新选择。打开设置可直接粘贴决策端点 URL、模型和 API 密钥。点击可用的本地 CLI 后选择“保存并连接”，勾选图标表示已选中。见[设置和验证记录](docs/fix-endpoint-settings/verification.md)。

The native menu preselects the visible document that was in front when you opened it. You can override it. Settings show separate decision and planner URLs, model IDs and API keys. Use the local CLI buttons to choose a planner, then save. An installed binary may still need sign-in. Run `rdive doctor` to inspect the current choice.

Zero Electron bloat (native Swift + WebKit Popover with a self-contained offline Python 3.13 + PyObjC vision runtime bundled inside `.app`). Check any background scene like Apple Reminders, switch between **简体中文 / English / 日本語 / 한국어**, follow the built-in 6-step Spotlight Coachmark Tour, and install Offline Whisper Voice on demand.

<table>
  <tr>
    <td align="center" width="33%">
      <img src="docs/assets/popover-home-en.png" alt="APUS Reflex Dive Home Checklist" width="260" /><br/>
      <sub><b>Checklist-First Home</b> — Tap any circle to guard</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-settings-en.png" alt="APUS Reflex Dive Settings & Model Picker" width="260" /><br/>
      <sub><b>Universal Model Picker</b> — Local MLX, Ollama, & 5 Cloud APIs</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-tour-zh.png" alt="APUS Reflex Dive Spotlight Coachmark Tour" width="260" /><br/>
      <sub><b>Spotlight Coachmark Tour</b> — 6-step guide in 4 languages</sub>
    </td>
  </tr>
</table>

---

## Why Reflex-First?

For a simple control, Reflex scores the visible target, risk and completion together. For multi-step tasks, a planner such as Codex proposes the next action. APUS checks the target again before input and inspects the result in the selected window. The time a task takes depends on the configured model and number of steps.

- **Single-window perception** combines ScreenCaptureKit, the macOS accessibility tree and Apple Vision OCR. Continuous capture and incremental OCR are separate opt-ins.
- **Background input** uses retained accessibility controls where supported. Foreground mouse input requires permission and can move the pointer. Some apps activate themselves when a control is pressed.
- **Watch and archive** compare frames locally to skip repeated model calls when the scene is still. Capture and comparison still use resources.
- **Safety checks** block known sensitive actions and stop on uncertain results. Always review the selected app and the data allowed to reach your model. Keep sensitive windows excluded.
- **Universal Engine Freedom (BYOK + 100% Local Offline)**:
  - **Local Offline**: **Apple Silicon MLX** (`mlx-vlm` in-process or local HTTP) & **Local Ollama** (`qwen2.5vl` / `llama3.2-vision`).
  - **5 Cloud Decision Protocols**: **APUS-Reflex** (`/v1/systemone`), **TypeSafe AI Jev**, **Google Gemini Decisions**, **OpenAI Decisions**, and **OpenRouter**.
  - **Multi-CLI Slow-Brain Escalation (`rdive do`)**: Auto-detects **Claude Code CLI**, **OpenAI Codex CLI**, **Google Gemini CLI**, **Ollama**, or **MLX**—never locked to one vendor.

---

## 5 Built-In Scenarios (+ Dual-Brain `do` & Community YAML)

| Scene / CLI | What It Does |
| :--- | :--- |
| **`rdive watch`** | **Background Watchdog** — Silently monitors restocks, ticket drops, CI builds, downloads, or queues; alerts via macOS Notification / Speech and optionally triggers a safe follow-up `AXPress`. |
| **`rdive sweep`** | **Ad & Pop-up Sweeper** — Auto-dismisses cookie modals, promo banners, and "Skip Ad" overlays while hard-blocking `Subscribe / Pay / Install / Delete`. |
| **`rdive point`** | **Look & Point Visual Halo** — Read-only mode: locates any buried setting or button and draws a translucent pulsing halo directly over it with **zero clicks**. |
| **`rdive catch`** | **Live Slide & Highlight Catcher** — Watches lectures, webinars, or meetings in the background; archives crisp PNG slides + Apple Vision Chinese/English OCR into `notes.md`. |
| **`rdive voice`** | **Voice Copilot** — Local Whisper transcribes speech. The configured decision service checks intent and completeness before handing off a command. |
| **`rdive do`** | **Single-window tasks** — Locate a control, scroll, click or type, then check the outcome. Choose 4 turns by default or up to 16 for longer tasks. |

Shareable YAML packs live in [`recipes/community/`](recipes/community/) and can be imported directly from **Settings → Advanced & YAML**.

### Preview a single-window task

From a local build, check the available windows and replace `12345` with the ID of an approved test window. This example requires a signed-in Codex CLI and a configured Reflex decision engine.

```bash
.venv/bin/rdive windows
REFLEXDIVE_PLANNER=codex .venv/bin/rdive do \
  'Find the December 2026 report. Scroll down if needed. Open its preview once. Stop when its preview title is visible.' \
  -w 12345 --force-planner --max-turns 16 --dry-run --json
```

A dry run proposes the first action and exits without input. It may transmit the goal, screenshot and visible control labels to the selected services. A preview returns a nonzero exit code because the goal is still pending. Remove `--dry-run` only after checking the target. Use the menu to pause or cancel. See [操作限制、语音、滚轮和真机复验](docs/feat-task-loop/使用与复验.md) for scope and recovery.

---

## Quick Start

### Option 1 — macOS `.dmg` or double-click `.pkg` installer (Self-Contained, Zero Terminal)
Download `APUS-Reflex-Dive-0.1.0-arm64.dmg` (drag-to-Applications disk image) or `APUS-Reflex-Dive-0.1.0-arm64.pkg` (native double-click macOS Installer) from [GitHub Releases](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/releases):

1. **Install**:
   - **`.pkg` (recommended for beginners)**: Double-click `APUS-Reflex-Dive-0.1.0-arm64.pkg` and follow the native macOS Installer wizard to install directly into **`/Applications`**.
   - **`.dmg`**: Open `APUS-Reflex-Dive-0.1.0-arm64.dmg` and drag **`APUS Reflex Dive.app`** into **`Applications`**.
2. **Launch immediately (offline-ready)**: Open **APUS Reflex Dive** from **`Applications`**. The app ships with an embedded relocatable Python 3.13 + core vision runtime — no terminal commands, no `uv` setup, and no first-run PyPI download required.
3. **Configure & grant permissions**: Click the menu bar bolt icon to choose a model and grant the permissions your workflow needs in **System Settings → Privacy & Security** (Screen Recording for capture, Accessibility for actions, Microphone optional), then right-click the menu bar icon → **Restart APUS Reflex Dive**.

Preview builds can be ad-hoc signed (not yet Apple-notarized). Always verify the release origin and SHA-256 checksum first. If macOS Gatekeeper shows *"Apple could not verify..."*, click **Done** (not **Move to Trash**), then approve that single app via **System Settings → Privacy & Security → Security → Open Anyway** — or use a notarized release (see [macOS Signing & Apple Notarization Release Guide](docs/MACOS_SIGNING_AND_RELEASE_GUIDE.md)) or build locally from reviewed source (`./scripts/install.sh`). Keep macOS security protections enabled.

### Option 2 — Install the CLI from a checkout

Clone the repository, then run the installer. To test a PR without replacing your installed CLI or app, follow [Local builds for every PR](#local-builds-for-every-pr).

```bash
git clone https://github.com/APUS-AI-Lab/APUS-Reflex-Dive.git
cd APUS-Reflex-Dive
./scripts/install.sh
~/.local/bin/rdive --version
~/.local/bin/rdive ui
```

Use `./scripts/install.sh --voice` for offline speech dependencies or `./scripts/install.sh --mlx --with-app` for Apple Silicon MLX and a native app in `~/Applications`.

Run the installer again from the updated checkout to switch the CLI to that source. It preserves existing settings unless you supply configuration options. A previous app under `~/Applications` is retained in a hidden `.rdive-previous.*` folder. The DMG runtime installer stores each bundled source snapshot under `~/.local/share/apus-reflex-dive/`.

## Local builds for every PR

每个修复 PR 都应提供可复现的本地编译和验证记录。请在对应 PR 的独立工作目录执行，先核对提交号，再验证本地 CLI、wheel 和原生应用。下面的构建步骤无需覆盖已安装的应用或个人配置。

Use macOS 14+, Xcode or Command Line Tools with `swiftc`, and [uv](https://docs.astral.sh/uv/getting-started/installation/). Use a fresh checkout of the PR commit. The example uses Python 3.13. The checked-in `uv.lock` includes optional voice and MLX dependencies. The default check installs the development dependencies only. Node.js is needed for the menu interaction tests. If Node is missing, pytest reports those as skipped. Optional tests also report missing NumPy or the chess rules package. See the [live scenario guide](docs/feat-task-loop/使用与复验.md) to run them separately.

### One command from a reviewed checkout

```bash
./scripts/check_local_build.sh
```

脚本在当前目录建立 `.venv`，按锁文件安装开发依赖，核对代码来源，运行 Ruff 和 pytest，构建 wheel、自包含 App、美化 DMG 和双击 `.pkg` 安装器，并验证签名、打包内容和 SHA-256。结果位于 `dist/`。该命令使用本地临时签名，不上传公证、不替换系统里已安装的应用。

To check a GitHub pull request, review its code first. Replace `123` with the PR number. A checkout runs code from that PR, so use a trusted revision.

```bash
git clone https://github.com/APUS-AI-Lab/APUS-Reflex-Dive.git
cd APUS-Reflex-Dive
PR=123
git fetch origin "pull/$PR/head"
git switch --detach FETCH_HEAD
git rev-parse HEAD
./scripts/check_local_build.sh
```

The following sections show how to run individual checks.

### 1. Prepare and test the exact checkout

```bash
git rev-parse HEAD
git status --short
uv --version
xcrun swiftc --version
uv sync --locked --extra dev --inexact --python 3.13
# Add --extra voice or --extra mlx for optional workflows.
.venv/bin/python -I -c 'from pathlib import Path; import reflexdive; p = Path(reflexdive.__file__).resolve(); print(p); assert p.parent == Path.cwd().resolve() / "reflexdive"'
.venv/bin/rdive --version
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python -m pytest -q
```

To run the local web control center from the checkout, use `.venv/bin/rdive ui`. Press Ctrl+C in the terminal when finished. The desktop equivalent is the app built below.

### 2. Build the Python wheel and macOS app

```bash
uv build --wheel --python .venv/bin/python
VERSION="$(.venv/bin/python -I -c 'from importlib.metadata import version; print(version("apus-reflex-dive"))')"
WHEEL="dist/apus_reflex_dive-${VERSION}-py3-none-any.whl"
.venv/bin/python -m zipfile -t "$WHEEL"

# For an app-only iteration, use ./scripts/build_dmg.sh --app-only.
./scripts/build_dmg.sh
APP="dist/APUS Reflex Dive.app"
DMG="dist/APUS-Reflex-Dive-${VERSION}-$(uname -m).dmg"
codesign --verify --deep --strict --verbose=2 "$APP"
REFLEXDIVE_PYTHON="$PWD/.venv/bin/python" "$APP/Contents/MacOS/APUSReflexDive" --cli --version
codesign --verify --deep --strict --verbose=2 "$APP"
hdiutil verify "$DMG"
shasum -a 256 "$WHEEL" "$DMG"
```

The native build compiles the Swift launcher with a macOS 14.0 deployment target, verifies the Mach-O minimum, packages the Python source and web UI, and signs the app ad hoc by default. A deployment target check alone cannot prove compatibility with an older OS. The first launch needs a Python runtime. The installer can download dependencies. The smoke test above pins the checkout interpreter, invokes the bundled CLI without opening a window, then checks that startup preserved the signature.

For distribution, use a configured Developer ID via `APPLE_SIGN_IDENTITY`. Supplying `APPLE_NOTARY_PROFILE` also submits the DMG to Apple for notarization. Only set these variables for authorized releases. Local signature and disk-image checks do not establish notarization.

**macOS Screen Recording permission after rebuilding or upgrading an ad-hoc build**: macOS binds Screen Recording TCC grants for ad-hoc signed apps (`APPLE_SIGN_IDENTITY=-`) to each build's `cdhash`. After replacing an ad-hoc `.app`—or if multiple copies exist in `/Applications`, `~/Applications`, and `dist/`—System Settings may still show the switch ON while macOS prompts again and hides window titles. Remove the stale entry with `-` in **System Settings → Privacy & Security → Screen & System Audio Recording** (or run `tccutil reset ScreenCapture ai.apus.reflexdive`), re-add the single installed app, and fully quit and reopen it. To preserve macOS permissions across local rebuilds without a Developer ID, create a trusted local Code Signing certificate via **Keychain Access → Certificate Assistant → Create a Certificate** (`Certificate Type: Code Signing`) and pass `APPLE_SIGN_IDENTITY="<Certificate Name>"` when building.

### 3. Verify the upgrade and record evidence

Quit any older menu-bar instance before testing the new bundle. To test an installed copy, compare the source file changed by your PR with the copy under `Contents/Resources/app/`, then launch that exact app. The following commands compare the CLI source and open the newly built app.

```bash
cmp reflexdive/cli.py "dist/APUS Reflex Dive.app/Contents/Resources/app/reflexdive/cli.py"
command -v rdive || true
REFLEXDIVE_PYTHON="$PWD/.venv/bin/python" "dist/APUS Reflex Dive.app/Contents/MacOS/APUSReflexDive"
```

An existing `rdive` on your PATH may still refer to another checkout. Use `.venv/bin/rdive` for local tests. For each PR, report the commit, host and interpreter versions, regression results, artifact checksums, signing mode and a real check of the changed workflow. Flag any checks you could not run. Keep credentials and private screen contents out of reports.

---

<a id="model-setup"></a>

## Model & Engine Configuration (`~/.reflexdive/config.toml`)

```bash
# Inspect hardware, permissions, active brain, and local CLIs
rdive doctor

# Switch inference backend anytime
rdive config use mlx      # 100% offline Apple Silicon MLX
rdive config use ollama   # 100% offline local Ollama
rdive config use remote   # Fast remote APUS-Reflex / TypeSafe / Google / OpenAI / OpenRouter
rdive config use auto     # Remote when reachable, automatic local failover

# Configure any BYOK cloud decision endpoint
rdive config set \
  --remote-protocol auto \
  --remote-url https://api.typesafe.ai/v1 \
  --remote-model jev-latest \
  --remote-key "$DECISION_API_KEY"

# Start OpenAI/Freefall-compatible local decision gateway on :8787
rdive bridge --port 8787
```

---

## Earlier real-Mac verification

Verified end-to-end on **Apple M5 (24 GB, macOS 26.5)** against live `APUS-Reflex2.1` + real Google Chrome with foreground focus locked on `Finder` (`allow_mouse=False` strict background `AXPress`). Full data & reproducible harness live in [docs/testing/REAL_MAC_VERIFICATION_REPORT.md](docs/testing/REAL_MAC_VERIFICATION_REPORT.md) and [scripts/verify_user_mac.py](scripts/verify_user_mac.py):

| Real-Mac Verification Gate | Verified Evidence |
| :--- | :--- |
| **Native Perception (L2)** | 26 live windows enumerated; `ScreenCaptureKit` `1280×735` in `260.6 ms`, macOS AX in `84.5 ms`, Apple Vision bilingual OCR `120` candidates |
| **Live Decision Latency (L3)** | `APUS-Reflex2.1` real Chrome frames: **P50 = `1,673 ms`**, Mean = `1,941 ms` |
| **Zero-Focus-Steal Pop-up Sweeper** | Dismissed `Skip & Close` (`annoyance=0.996`), ignored `Subscribe Pro ¥99/月` trap, **`cursor_displacement = 0.0 px`**, `Finder` focus preserved |
| **Background Restock Watchdog** | Static `SOLD OUT` check `p=0.001` (0 false triggers) → `IN STOCK` trigger `p=0.998` → silent `AXPress` Add to Cart, **`cursor_displacement = 0.0 px`** |
| **Look & Point Read-Only Halo** | Grounded `Stop Video` (`conf=0.9991`), **zero clicks**, **`cursor_displacement = 0.0 px`** |
| **Offline Voice + ¥1,299 Red Safety Brake** | Voice `"Stop Video"` executed silently in background; Voice `"Pay 1299 Now"` **100% hard-blocked (`reflex_risk=1.00`, `paid=false`)** |
| **Bilingual Slide Catcher** | Archived 2 slides (`1,589 B` Markdown, 13 accurate Chinese/English OCR lines/slide) |

> **Practical macOS Tip**: When watching background Chromium/Edge tabs, keep a small edge of the browser window visible (split-screen or corner peek). If a Chromium window is 100% occluded behind an opaque window, Chromium's macOS Window Occlusion Tracker pauses GPU repaints and JS timers.

---

## Documentation

- [Task controls and real-device test instructions / 操作与复验](docs/feat-task-loop/使用与复验.md)
- [Architecture Overview](docs/ARCHITECTURE.md)
- [High-Frequency Scenarios](docs/SCENARIOS.md)
- [Project Principles](docs/PROJECT_PRINCIPLES.md)
- [Real-Mac L1–L4 Verification Report](docs/testing/REAL_MAC_VERIFICATION_REPORT.md)

## License

Licensed under the **Apache License 2.0** — see [LICENSE](LICENSE).
