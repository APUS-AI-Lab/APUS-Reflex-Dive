<div align="center">

# APUS Reflex Dive

**An open-source macOS desktop copilot for background window monitoring, voice commands, and verified desktop tasks**

[![License](https://img.shields.io/badge/License-Apache--2.0-D9461A.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/macOS-14%2B%20Apple%20Silicon-1D1D1F.svg)](#quick-start)
[![Languages](https://img.shields.io/badge/UI%20i18n-ZH%20%7C%20EN%20%7C%20JA%20%7C%20KO-2563EB.svg)](#key-features)
[![Python](https://img.shields.io/badge/Python-3.13-16A34A.svg)](pyproject.toml)
[![Model](https://img.shields.io/badge/Model-Hugging%20Face-FFD21E.svg)](https://huggingface.co/apus-ailab)

**English** | [简体中文](README.zh-CN.md)

</div>

---

APUS Reflex Dive is a local-first macOS agent. It watches a chosen window, reads
what is on screen through ScreenCaptureKit, the macOS accessibility tree and Apple
Vision OCR, decides in a single fast pass, and acts through the accessibility API
without stealing focus.

It ships vendor-neutral: run fully offline with local Apple Silicon MLX or Ollama,
or connect any cloud decision endpoint with your own API key. It also works out of
the box with the open-source **APUS Reflex** decision models — see
[Built with APUS Reflex](#apus-reflex-models).

<div align="center">

**Demo (19 s)** — Reflex Dive vs. the official Skydive Mac client on the same
Mac, the same iPad Pro page in Chrome, each racing to pick five configuration
options. Reflex Dive finishes in 8.7 s versus 11.2 s for Skydive — 2.485 s
(22.2%) faster.

<a href="docs/assets/reflex-dive-demo.mp4">
  <img src="docs/assets/reflex-dive-demo-poster.png" alt="Reflex Dive vs. Skydive demo — 5-option iPad Pro configuration race in Chrome" width="720" />
</a>

<a href="docs/assets/reflex-dive-demo.mp4">▶ Watch the 19-second Reflex Dive vs. Skydive demo (MP4, 1.8 MB)</a> · recorded at 1280×720 on macOS with Chrome

</div>

## Key features

- **Native macOS menu bar app** — a Swift + WebKit popover with a self-contained Python 3.13 runtime inside the `.app`; no Electron, no browser dependency
- **Single-window perception** — ScreenCaptureKit capture, accessibility tree, and Apple Vision OCR; continuous capture and incremental OCR are opt-ins
- **Zero focus steal** — background input uses retained accessibility controls (`AXPress`) instead of moving the cursor
- **Fail-closed safety brake** — payments, subscriptions, deletions, and password fields are hard-blocked unless confidence is high
- **Five built-in scenarios** — restock watchdog (`watch`), pop-up sweeper (`sweep`), read-only halo (`point`), slide catcher (`catch`), and voice copilot (`voice`)
- **Verified single-window tasks** — `rdive do` locates, scrolls, clicks, or types, then checks the result in the selected window
- **Universal engine freedom** — local Apple Silicon MLX, local Ollama, or cloud decision APIs (APUS-Reflex, TypeSafe, Google Gemini, OpenAI, OpenRouter)
- **Multi-CLI planner escalation** — auto-detects Claude Code CLI, OpenAI Codex CLI, Google Gemini CLI, Ollama, or MLX
- **Watch and archive locally** — static frames are skipped by a local diff so the model is not called repeatedly
- **Four UI languages** — 简体中文 / English / 日本語 / 한국어, with a 6-step Spotlight Coachmark tour

## Quick start

### Option 1 — Install the macOS app (`.pkg` or `.dmg`)

Download `APUS-Reflex-Dive-0.1.0-arm64.pkg` (native double-click installer) or
`APUS-Reflex-Dive-0.1.0-arm64.dmg` (drag to Applications) from
[GitHub Releases](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/releases):

```bash
open APUS-Reflex-Dive-0.1.0-arm64.pkg
# or: open APUS-Reflex-Dive-0.1.0-arm64.dmg && drag "APUS Reflex Dive.app" to Applications
```

Launch **APUS Reflex Dive** from `Applications`. The app embeds a relocatable
Python 3.13 + core vision runtime, so no terminal setup or first-run PyPI
download is needed. Use the menu bar icon to pick a model, and grant **Screen
Recording** (capture), **Accessibility** (actions), and optionally **Microphone**
under **System Settings → Privacy & Security**, then restart the app.

Local builds are ad-hoc signed and not notarized. Always verify the release origin
and SHA-256 checksum. If Gatekeeper reports *"Apple could not verify..."*, click
**Done**, then approve the app in **System Settings → Privacy & Security →
Security → Open Anyway** — or build from source below.

### Option 2 — Install the CLI from a checkout

Requires macOS 14+, Python 3.13, [uv](https://docs.astral.sh/uv/getting-started/installation/),
and Xcode or Command Line Tools with `swiftc`.

```bash
git clone https://github.com/APUS-AI-Lab/APUS-Reflex-Dive.git
cd APUS-Reflex-Dive
./scripts/install.sh
~/.local/bin/rdive --version
~/.local/bin/rdive ui
```

Add `--voice` for offline speech dependencies or `--mlx --with-app` for Apple
Silicon MLX and a native app in `~/Applications`. Running the installer again
from an updated checkout switches the CLI to that source and preserves existing
settings; a previous app is retained in a hidden `.rdive-previous.*` folder.

Open a browser to **http://127.0.0.1:8765** (the printed token URL) to access the
local control center. Press Ctrl+C to stop it; the menu bar app is the desktop
equivalent.

### Option 3 — Check your setup

```bash
rdive doctor
```

Prints hardware, permissions, the active backend, and detected local planners.
Then choose an engine under [Model & engine configuration](#model-setup).

<a id="apus-reflex-models"></a>

## Built with APUS Reflex

Dive is engine-neutral, and pairs naturally with **APUS Reflex** — an open-source
(Apache-2.0) decision-model family from APUS AI Lab. Both published checkpoints
plug into Dive over the `apus` protocol (`/v1/systemone`):

- **Non-loop** — [apus-ailab/APUS-Reflex2.1](https://huggingface.co/apus-ailab/APUS-Reflex2.1) · single-pass readout, served model ID `APUS-Reflex2.1`
- **Loop** — [apus-ailab/APUS-Reflex4-Loop](https://huggingface.co/apus-ailab/APUS-Reflex4-Loop) · adaptive-depth Loop Transformer, served model ID `APUS-Reflex-2.1-Loop`

APUS Reflex 4 is a local-deployable **35B-A3B sparse MoE** with a **Loop
Transformer** and the **APUS-FlashKV** SSD KV-cache engine. It runs locally at
zero API cost — from a **16 GB Mac** — with native **1M-token context** extendable
to **10.48M**, and handles both chat/coding and millisecond-level decision
scoring in one model.

On AutomationBench 1.5 (public 30/30, same-machine QSA), APUS Reflex scores
**90.00% pass (27/30)** with **98.50% avg_score**, versus **80.0% (24/30)** and
**95.25%** for [Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B).
Qwen4's official model-card poster (`score.png`) lists AutomationBench-AA
**57.9%** from Artificial Analysis, which includes an unreleased private
evaluation set and is not directly comparable to the public 30-question figures.

Full benchmarks and weights (Apache-2.0) are on the
[APUS AI Lab Hugging Face organization](https://huggingface.co/apus-ailab).

```bash
# Download and serve a Reflex snapshot on :8000
hf download apus-ailab/APUS-Reflex4-Loop --local-dir APUS-Reflex4-Loop
# or: hf download apus-ailab/APUS-Reflex2.1 --local-dir APUS-Reflex2.1
# or: ollama run hf.co/apus-ailab/APUS-Reflex-35B-A3B-GGUF:Q8_0 --think=false

# Then point Dive at it
rdive config use remote
rdive config set --remote-protocol apus --remote-url http://127.0.0.1:8000 \
  --remote-model APUS-Reflex-2.1-Loop --remote-key "$APUS_TOKEN"
```

Endpoint details and `passes` / `tau_loop` options are in the
[APUS-Reflex4-Loop](https://huggingface.co/apus-ailab/APUS-Reflex4-Loop) and
[APUS-Reflex2.1](https://huggingface.co/apus-ailab/APUS-Reflex2.1) model cards.
See [Model & engine configuration](#model-setup) for other engines.

## Scenarios

| Scene / CLI | What it does |
| :--- | :--- |
| `rdive watch` | Silently monitors restocks, ticket drops, CI builds, downloads, or queues; alerts via notification/speech and optionally triggers a safe `AXPress` |
| `rdive sweep` | Dismisses cookie modals, promo banners, and "Skip Ad" overlays while hard-blocking `Subscribe / Pay / Install / Delete` |
| `rdive point` | Read-only mode: locates any buried setting or button and draws a pulsing halo over it with **zero clicks** |
| `rdive catch` | Watches lectures, webinars, or meetings and archives PNG slides plus bilingual OCR into `notes.md` |
| `rdive voice` | Local Whisper transcribes speech; the decision service checks intent and completeness before handing off a command |
| `rdive do` | Locates a control, scrolls, clicks, or types, then checks the outcome (4 turns by default, up to 16) |

### Preview a single-window task

From a local build, check the available windows and replace `12345` with the ID
of an approved test window. This example requires a signed-in Codex CLI and a
configured Reflex decision engine.

```bash
.venv/bin/rdive windows
REFLEXDIVE_PLANNER=codex .venv/bin/rdive do \
  'Find the December 2026 report. Scroll down if needed. Open its preview once. Stop when its preview title is visible.' \
  -w 12345 --force-planner --max-turns 16 --dry-run --json
```

A dry run proposes the first action and exits without input. It may transmit the
goal, screenshot, and visible control labels to the selected services. A preview
returns a nonzero exit code because the goal is still pending. Remove
`--dry-run` only after checking the target. Use the menu to pause or cancel. See
[Task controls and verification](docs/feat-task-loop/使用与复验.md) for scope and
recovery.

## Native macOS menu bar app

The menu preselects the visible document that was in front when you opened it.
You can override it. Settings show separate decision and planner URLs, model IDs,
and API keys. Use the local CLI buttons to choose a planner, then save. An
installed binary may still need sign-in. Run `rdive doctor` to inspect the
current choice.

The menu bar popover is a Swift + WebKit shell backed by a self-contained Python
3.13 + PyObjC runtime inside the `.app`. Check any background scene like Apple
Reminders, switch between **简体中文 / English / 日本語 / 한국어**, follow the
built-in 6-step Spotlight Coachmark tour, and install Offline Whisper Voice on
demand.

<div align="center">

<table>
  <tr>
    <td align="center" width="33%">
      <img src="docs/assets/popover-home-en.png" alt="APUS Reflex Dive Home Checklist" width="240" /><br/>
      <sub><b>Checklist-First Home</b><br/>Tap any circle to guard</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-settings-en.png" alt="APUS Reflex Dive Settings & Model Picker" width="240" /><br/>
      <sub><b>Universal Model Picker</b><br/>Local MLX, Ollama, &amp; cloud APIs</sub>
    </td>
    <td align="center" width="33%">
      <img src="docs/assets/popover-tour-zh.png" alt="APUS Reflex Dive Spotlight Coachmark Tour" width="240" /><br/>
      <sub><b>Spotlight Coachmark Tour</b><br/>6-step guide in 4 languages</sub>
    </td>
  </tr>
</table>

</div>

## Requirements

- macOS 14 Sonoma or later on Apple Silicon
- For source installs: Python 3.13, [uv](https://docs.astral.sh/uv/getting-started/installation/), and Xcode or Command Line Tools with `swiftc`
- Node.js is optional; it enables the menu interaction UI tests
- Permissions: **Screen Recording** for capture, **Accessibility** for actions, **Microphone** for voice (optional)

<a id="model-setup"></a>

## Model & engine configuration

Configuration lives in `~/.reflexdive/config.toml`.

```bash
# Inspect hardware, permissions, active backend, and local CLIs
rdive doctor

# Switch inference backend anytime
rdive config use mlx      # 100% offline Apple Silicon MLX
rdive config use ollama   # 100% offline local Ollama
rdive config use remote   # Remote APUS-Reflex / TypeSafe / Google / OpenAI / OpenRouter
rdive config use auto     # Remote when reachable, automatic local failover

# Configure any BYOK cloud decision endpoint
rdive config set \
  --remote-protocol auto \
  --remote-url https://api.typesafe.ai/v1 \
  --remote-model jev-latest \
  --remote-key "$DECISION_API_KEY"

# Start an OpenAI Decisions–compatible local gateway on :8787
rdive bridge --port 8787
```

Supported `--remote-protocol` values are `auto`, `apus`, `typesafe`, `google`,
`openai`, and `openrouter`. With `auto`, the protocol is inferred from the
endpoint URL and model ID.

The `apus` protocol targets an **APUS Reflex** endpoint (default
`http://127.0.0.1:8100`, model `APUS-Reflex2.1` in this release). Point
`--remote-url` / `--remote-model` at a Reflex 2.1 or Reflex 4 Loop server, or any
local MLX deployment, to use it as the decision engine. Model links and serving
examples are in [Built with APUS Reflex](#apus-reflex-models).

## CLI reference

| Command | Purpose |
| :--- | :--- |
| `rdive doctor` | Show hardware, permissions, active backend, and detected local planners |
| `rdive init` | Create a fresh config file at `~/.reflexdive/config.toml` |
| `rdive config` | Show or switch backends and update remote / MLX / Ollama / planner settings |
| `rdive ui` | Run the local web control center |
| `rdive menubar` | Launch the native macOS menu bar popover |
| `rdive mlx` | Check Apple Silicon MLX support or serve local MLX on `:8100` |
| `rdive watch` | Background watcher for restocks, builds, downloads, and queues |
| `rdive sweep` | Dismiss safe overlays while blocking payment and install actions |
| `rdive point` | Read-only visual halo over a located target |
| `rdive catch` | Archive slides and highlights while watching a window |
| `rdive voice` | Local Whisper voice command loop |
| `rdive do` | Run a single-window task with a planner and Reflex verification |
| `rdive bridge` | Serve a local OpenAI Decisions–compatible `/v1/decisions` and `/v1/systemone` bridge |
| `rdive recipe` | List, show, import, or run community YAML recipes |
| `rdive windows` | List capturable windows and their IDs |

Run `rdive <command> --help` for the full flag list.

## Documentation

- [Task controls and verification](docs/feat-task-loop/使用与复验.md)
- [Architecture Overview](docs/ARCHITECTURE.md)
- [Scenarios](docs/SCENARIOS.md)
- [Project Principles](docs/PROJECT_PRINCIPLES.md)
- [macOS Signing & Notarization Guide](docs/MACOS_SIGNING_AND_RELEASE_GUIDE.md)
- [Real-Mac L1–L4 Verification Report](docs/testing/REAL_MAC_VERIFICATION_REPORT.md)
- [Continuous capture & incremental OCR](docs/perception-stream/usage.md)

## Tutorials

- [Community recipes](recipes/community/) — ready-to-run YAML packs for restock watching, pop-up sweeping, CI build watchers, and meeting slide notes
- [Scenarios](docs/SCENARIOS.md) — when to use `watch`, `sweep`, `point`, `catch`, `voice`, and `do`
- [Task controls and verification](docs/feat-task-loop/使用与复验.md) — scope, limits, and recovery for `rdive do`

## Verification

`scripts/verify_user_mac.py` runs an end-to-end check against a built app or DMG
and reports latency, focus preservation, and safety-brake behavior:

```bash
.venv/bin/python scripts/verify_user_mac.py --dmg dist/APUS-Reflex-Dive-0.1.0-arm64.dmg
```

The harness checks, among other things:

- Native perception: window enumeration, ScreenCaptureKit capture, AX tree, and Vision OCR
- Decision latency: P50 / P95 / mean latency for the configured decision backend
- Zero-focus-steal pop-up sweeper with cursor displacement recorded
- Background restock watchdog with silent `AXPress`
- Read-only Look & Point halo with zero clicks
- Offline voice and a fail-closed red safety brake on a payment control

Record the commit, macOS version, architecture, model configuration, and resulting
JSON report with each release.

> **Practical macOS tip**: When watching background Chromium/Edge tabs, keep a
> small edge of the browser window visible (split-screen or corner peek). If a
> Chromium window is 100% occluded behind an opaque window, Chromium's macOS
> Window Occlusion Tracker pauses GPU repaints and JS timers.

<a id="local-builds-for-every-pr"></a>

## Development

Builds and verifies the wheel, self-contained app, DMG, and `.pkg` installer in
`dist/` without touching your installed app or configuration:

```bash
./scripts/check_local_build.sh
```

Development setup, per-step build commands, and the PR checklist are in
[CONTRIBUTING.md](CONTRIBUTING.md).

## Troubleshooting

| Symptom | Fix |
| :--- | :--- |
| Window titles are missing or capture returns blank frames | Remove the stale app entry in **System Settings → Privacy & Security → Screen & System Audio Recording**, re-add the single installed app, then restart it |
| Background actions do nothing | Confirm **Accessibility** is enabled for the app; some apps self-activate when a control is pressed |
| `rdive doctor` reports no planner | Install and sign in to a supported CLI (Claude Code, Codex, Gemini) or choose Ollama / MLX as the planner |
| A background Chromium tab stops updating | Keep part of the browser window visible; fully occluded Chromium windows pause repaints |
| Gatekeeper blocks a local build | Click **Done**, then approve the app under **System Settings → Privacy & Security → Security → Open Anyway** |

## Get involved

- **Community recipes** — shareable YAML packs live in [`recipes/community/`](recipes/community/) and can be imported from **Settings → Advanced & YAML** or with `rdive recipe import <file>`
- **Issues** — report bugs or request features on [GitHub Issues](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/issues)
- **Discussions** — ask questions and share workflows on [GitHub Discussions](https://github.com/APUS-AI-Lab/APUS-Reflex-Dive/discussions)

## Contributing

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for development
setup, the PR checklist, and coding conventions, and
[CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md) for 简体中文. Before opening a pull
request, run `./scripts/check_local_build.sh` and include the results.

- Use conventional, focused commits
- Keep popover UI strings in all four locales (`zh`, `en`, `ja`, `ko`)
- Add or update tests for behavior changes
- Do not commit credentials, personal endpoints, or private screen captures

## License

Licensed under the **Apache License 2.0** — see [LICENSE](LICENSE).

This software is licensed under the Apache License, Version 2.0 (the "License");
you may not use this software except in compliance with the License. You may
obtain a copy of the License at http://www.apache.org/licenses/LICENSE-2.0.

Unless required by applicable law or agreed to in writing, software distributed
under the License is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR
CONDITIONS OF ANY KIND, either express or implied. See the License for the
specific language governing permissions and limitations under the License.
