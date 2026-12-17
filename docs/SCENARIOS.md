# APUS-Reflex-Dive — toC High-Frequency Scenarios

APUS-Reflex excels where slow frontier VLMs fail: **sub-second multimodal perception**, **always-on low-cost monitoring**, **background zero-focus-steal clicks**, and **deterministic + Reflex safety brakes**.

## Shipped in v0.1 (`rdive` CLI)

### 1. Universal Background Watchdog (`rdive watch`)
- **Pain point**: Waiting for ticket/restock pages, CI/build/training runs, file exports, live stream starts, or queue numbers forces constant tab switching.
- **Experience**: Target any background window without focusing it. Static frames cost **0 GPU / 0 network** via local 2ms diff gating. The moment the visual state matches your condition, Reflex triggers within ~0.5s, sends a native macOS notification (optional speech), and can safely click a follow-up button in the background.
- **Command**:
  ```bash
  rdive watch --window "Chrome" --until "In Stock or Add to Cart is visible" --then "Click Add to Cart" --speak
  ```

### 2. Hands-Free Background Voice Copilot (`rdive voice`)
- **Pain point**: Typing, writing, or eating while wanting to pause a background video, skip a track, archive a message, or click a link in another window.
- **Experience**: No wake word needed. On-device ONNX Whisper transcribes offline; Reflex gates `(addressed, complete, intent)` in one pass — nearby conversation is silently ignored, safe commands execute via background `AXPress` without moving your cursor, and high-risk commands (`Pay`, `Send`, `Delete`, `Password`) hit a hard Red/Yellow safety brake.
- **Command**:
  ```bash
  rdive voice --window "Safari" --loop
  ```

### 3. Look & Point Visual Guide (`rdive point`)
- **Pain point**: Hunting for a buried button in Figma, Excel, Final Cut, System Settings, or an unfamiliar web dashboard.
- **Experience**: Zero-risk mode — Reflex finds the exact control via AX + Apple Vision OCR and renders a glowing native click-through pulsing ring + label badge directly over it without clicking or stealing focus.
- **Command**:
  ```bash
  rdive point "Export PNG" --window "Figma"
  ```

### 4. Pop-up & Ad Sweeper (`rdive sweep`)
- **Pain point**: Closing cookie banners, newsletter/login nags, update prompts, and "Skip Ad" overlays dozens of times a day.
- **Experience**: Reflex distinguishes pure annoyance overlays from real content and safely clicks `Skip Ad / Close / Not Now / Reject`, while strict sweeper guards hard-block `Subscribe / Pay / Install / Delete / Allow Access`.
- **Command**:
  ```bash
  rdive sweep --window "Chrome"
  ```

### 5. Live Slide & Highlight Catcher (`rdive catch`)
- **Pain point**: Attending a 2-hour lecture, keynote, livestream, or online meeting without wanting to stare continuously or miss a slide, chart, or QR code.
- **Experience**: Watches the video/meeting window in the background; whenever a materially new high-value slide, diagram, chart, code screen, or QR code appears (skipping plain talking-head frames), it saves a clean PNG, extracts text via Apple Vision OCR, and appends a timestamped section to `notes.md`.
- **Command**:
  ```bash
  rdive catch --window "Zoom" --out ./meeting-notes
  ```

## Roadmap Scenarios (v0.2+)
- **Oops Guard (`rdive guard`)**: Last-second safety fuse before clicking `Send / Reply All / Delete` or switching to private chats while screen-sharing.
- **Safe Form Runner**: Fast multi-page form progression with mandatory human-in-the-loop Red Brake right before final checkout/submission.
- **Visual Quick Clip**: Instant screen-type routing (calendar invite / receipt / tracking number / inspiration card) into local macOS Notes or Calendar drafts.
- **Menu Bar Companion**: Lightweight SwiftUI menu-bar toggle wrapping all `rdive` recipes.
