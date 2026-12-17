<div align="center">

# ⚡ APUS Reflex SkyDive (`apus-reflex-skydive`)

**Reflex-First, Zero-Focus-Steal macOS Real-Time Multimodal Copilot & Background Screen Watchdog**

*Native `ScreenCaptureKit` + `AXUIElement` + Apple Vision OCR · Local Apple Silicon MLX & Ollama · 5 Cloud Decision APIs · Hard Red-Light Safety Brake*

[![License](https://img.shields.io/badge/License-Apache--2.0-D9461A.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/macOS-14%2B%20Apple%20Silicon-1D1D1F.svg)](#quick-start)
[![Languages](https://img.shields.io/badge/UI%20i18n-ZH%20%7C%20EN%20%7C%20JA%20%7C%20KO-2563EB.svg)](#native-macos-menu-bar-app)
[![Python](https://img.shields.io/badge/Python-3.13-16A34A.svg)](pyproject.toml)

</div>

---

## Native macOS Menu Bar App

Zero Electron bloat (~950 KB signed native Swift + WebKit Popover). Check any background scene like Apple Reminders, switch between **简体中文 / English / 日本語 / 한국어**, follow the built-in 6-step Spotlight Coachmark Tour, and install Offline Whisper Voice on demand.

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

Most computer-use agents run **Planner-First**: every turn uploads screenshots to a slow frontier VLM (5–15 s/step), drains tokens when idle, and hijacks your mouse cursor.

**APUS Reflex SkyDive** unites the strongest ideas of **Open Skydive** (fast+slow dual-brain loop, `/v1/decisions` gateway, continuous goal verification) and **Freefall** (true zero-focus-steal macOS background control, on-device Whisper voice, safe escalation) in one clean Apache-2.0 engine:

- **Sub-Second Visual Intuition**: Native `ScreenCaptureKit` background capture + `AXUIElement` tree + **Apple Vision OCR** builds a compact `<= 220` candidate table + Set-of-Marks tags for a **single parallel multimodal decision forward pass** (`target + risk + done` in one shot).
- **Zero Focus Steal & Zero Cursor Move**: Captures unfocused windows via `initWithDesktopIndependentWindow_` and clicks via retained `AXPress` (`allow_mouse_fallback=False`)—your pointer stays put and your active app never loses focus.
- **Zero Idle GPU Waste**: Background watchdogs run localized 8×8 tile diff (`~2 ms`) locally and only invoke vision inference when meaningful visual change occurs.
- **Hard Three-Zone Safety Brake (Green / Yellow / Red)**: Fail-closed deterministic + Reflex risk gate blocks `Pay`, `Checkout`, `Send`, `Delete`, `Subscribe`, and `Password` fields before anything irreversible happens.
- **Universal Engine Freedom (BYOK + 100% Local Offline)**:
  - **Local Offline**: **Apple Silicon MLX** (`mlx-vlm` in-process or local HTTP) & **Local Ollama** (`qwen2.5vl` / `llama3.2-vision`).
  - **5 Cloud Decision Protocols**: **APUS-Reflex** (`/v1/systemone`), **TypeSafe AI Jev**, **Google Gemini Decisions**, **OpenAI Decisions**, and **OpenRouter**.
  - **Multi-CLI Slow-Brain Escalation (`rdive do`)**: Auto-detects **Claude Code CLI**, **OpenAI Codex CLI**, **Google Gemini CLI**, **Ollama**, or **MLX**—never locked to one vendor.

---

## 5 Built-In Scenarios (+ Dual-Brain `do` & Community YAML)

| Scene / CLI | What It Does |
| :--- | :--- |
| **`rdive watch`** | **Background Watchdog** — Silently monitors restocks, ticket drops, CI builds, downloads, or queues (0 GPU when static); alerts via macOS Notification / Speech and optionally triggers a safe follow-up `AXPress`. |
| **`rdive sweep`** | **Ad & Pop-up Sweeper** — Auto-dismisses cookie modals, promo banners, and "Skip Ad" overlays while hard-blocking `Subscribe / Pay / Install / Delete`. |
| **`rdive point`** | **Look & Point Visual Halo** — Read-only mode: locates any buried setting or button and draws a translucent pulsing halo directly over it with **zero clicks**. |
| **`rdive catch`** | **Live Slide & Highlight Catcher** — Watches lectures, webinars, or meetings in the background; archives crisp PNG slides + Apple Vision Chinese/English OCR into `notes.md`. |
| **`rdive voice`** | **Hands-Free Offline Voice Copilot** — Optional on-demand ONNX Whisper + Reflex `(addressed, complete, intent)` gate ignores nearby chatter, executes safe commands silently, and brakes on payments/deletions. |
| **`rdive do`** | **Dual-Brain Executor** — Fast Reflex single-step clicks; escalates multi-step/typing goals to your local CLI planner while Reflex guards every step. |

Shareable YAML packs live in [`recipes/community/`](recipes/community/) and can be imported directly from **Settings → Advanced & YAML**.

---

## Quick Start

### Option 1: macOS `.dmg` App (Zero Terminal Required)
Download `APUS-Reflex-Dive-0.1.0-arm64.dmg` from [GitHub Releases](https://github.com/APUS-AI-Lab/apus-reflex-skydive/releases):

1. Drag **`APUS Reflex Dive.app`** into **`Applications`**.
2. Open **APUS Reflex Dive** — on first launch, a native Apple setup window automatically initializes the lightweight local Python 3.13 runtime (`uv`) with zero terminal steps.
3. Follow the 6-step **Spotlight Coachmark Tour** to pick your model (Local MLX / Ollama / BYOK Cloud) and click **Grant** in *Permissions & Voice* to register Screen Recording & Accessibility automatically.

> **First-Launch Note (Ad-Hoc Signed Preview DMG)**: Public `v0.1.0` preview builds are ad-hoc signed while Apple Developer ID notarization is pending. If macOS Gatekeeper warns on first open, right-click the app → **Open**, or run once:
> ```bash
> xattr -cr "/Applications/APUS Reflex Dive.app"
> ```

### Option 2: One-Click CLI Installer (`scripts/install.sh`)
```bash
# Lean fast install (recommended; Offline Voice installs on-demand inside the app)
curl -LsSf https://raw.githubusercontent.com/APUS-AI-Lab/apus-reflex-skydive/main/scripts/install.sh | bash

# Include Apple Silicon Local MLX VLM + native Menu Bar App
./scripts/install.sh --mlx --with-app

# Pre-install optional Offline Whisper Voice CLI support
./scripts/install.sh --voice

# Build your own signed .app & .dmg locally
./scripts/build_dmg.sh
```

---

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

## Real-Mac Verification Evidence (Zero Mocks)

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

- [Architecture Overview](docs/ARCHITECTURE.md)
- [High-Frequency Scenarios](docs/SCENARIOS.md)
- [Project Principles](docs/PROJECT_PRINCIPLES.md)
- [Real-Mac L1–L4 Verification Report](docs/testing/REAL_MAC_VERIFICATION_REPORT.md)

## License

Licensed under the **Apache License 2.0** — see [LICENSE](LICENSE).
