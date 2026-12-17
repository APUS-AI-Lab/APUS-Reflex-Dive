# APUS Reflex SkyDive (`apus-reflex-skydive`) Project Principles

> Core engineering, safety, privacy, open-source governance, and Apple-HIG UI/UX principles for **APUS Reflex SkyDive** (Apache-2.0).

---

## 1. Pure Apache-2.0 Open-Source Core

- **100% Self-Contained & BYOK**: Every core recipe (`watch`, `sweep`, `point`, `catch`, `voice`, `do`), Apple Silicon Local MLX & Ollama inference, 5-protocol cloud decision client, Multi-CLI Slow Planner, Community YAML Recipe Engine, and native macOS Menu Bar Popover works completely offline or with your own API keys—zero proprietary lock-in and zero telemetry.
- **On-Demand Heavy Dependencies**: Initial installation stays lean and fast; optional heavy local weights (Offline Whisper Voice, Apple Silicon MLX VLM) install explicitly on demand from the UI or CLI (`--voice`, `--mlx`).

---

## 2. Reflex-First Architecture

1. **Sub-Second Visual Intuition First**: Everyday desktop checks and clicks resolve in a single parallel Reflex forward pass (`target + risk + done`) over `ScreenCaptureKit` + `AXUIElement` + Apple Vision OCR, escalating to a Slow-Brain CLI (`Claude / Codex / Gemini / MLX / Ollama`) only when multi-step planning is needed.
2. **Zero Idle GPU Waste**: Background watchers filter static windows locally via localized 8×8 tile diff (`~2 ms`) and invoke vision inference only on meaningful visual changes.
3. **Zero Focus Steal**: Background automation captures windows via `ScreenCaptureKit` and dispatches `AXPress` directly to retained Accessibility nodes so your cursor never moves and your foreground app never loses focus.
4. **Universal Engine Freedom**: Native adapters for **APUS-Reflex**, **TypeSafe Jev**, **Google Gemini Decisions**, **OpenAI Decisions**, **OpenRouter**, **Apple Silicon MLX**, and **Local Ollama**.

---

## 3. Fail-Closed Safety & Privacy

- **Three-Zone Safety Brake**:
  - **Green (`risk < risk_threshold`)**: Safe, reversible controls execute silently in background.
  - **Yellow (`risk_threshold <= risk < block_threshold`)**: Potentially impactful actions prompt explicit confirmation.
  - **Red (`risk >= block_threshold` or deterministic keyword/role match)**: Payments, orders, deletions, subscriptions, deceptive auto-renew traps, and password fields hard-block fail-closed.
- **Privacy by Default**: Password managers and vaults are `EXCLUDE`d from capture; private chat apps default to `READ_ONLY`; voice transcription runs 100% locally via ONNX Whisper.

---

## 4. Calm Apple HIG Interface Principles

- **Checklist-First Simplicity**: Plain-language tap-to-check background scenes modeled after Apple Reminders, with individual pastel geometric SVG logos, 4-language live i18n (`ZH / EN / JA / KO`), and a 6-step Spotlight Coachmark onboarding tour.
- **WCAG 2.2 AA Accessibility**: Crisp Light-mode contrast (`≥ 4.5:1`), visible focus rings, comfortable hit targets, full keyboard navigation (`⌘K`, `⌘,`, `Esc`), and `prefers-reduced-motion` support.
- **Honest Real-Mac Verification**: Every release ships with an executable real-Mac verification harness ([scripts/verify_user_mac.py](../scripts/verify_user_mac.py)) and transparent evidence report ([REAL_MAC_VERIFICATION_REPORT.md](testing/REAL_MAC_VERIFICATION_REPORT.md))—including OS/browser limits such as Chromium 100%-occlusion repaint sleep.
