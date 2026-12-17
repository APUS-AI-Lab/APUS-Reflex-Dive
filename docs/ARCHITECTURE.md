# APUS-Reflex-Dive Architecture

## Why Reflex-First?

Most desktop computer-use agents are **Planner-First**: every single step uploads a screenshot to a slow frontier VLM (3–15s per turn), burns dollars per hour, and steals your mouse/keyboard focus.

**APUS-Reflex-Dive** flips the control loop to **Reflex-First**:

```
┌────────────────────────────────────────────────────────────────────────────┐
│ 1. SENSE (macOS Native, Zero Focus Steal, ~30–120 ms)                      │
│   • ScreenCaptureKit (`initWithDesktopIndependentWindow_`) background shot │
│   • Fast local 64×64 pixel diff (<2 ms) skips static frames (0 GPU waste!) │
│   • AXUIElement tree walk (interactive controls + retained AXPress refs)   │
│   • Apple Vision OCR (zh-Hans / en-US on Neural Engine) -> <=220 options   │
│   • Optional Set-of-Marks `[0]..[N]` badge rendering for icon-only buttons │
└───────────────────────────────────┬────────────────────────────────────────┘
                                    ▼
┌────────────────────────────────────────────────────────────────────────────┐
│ 2. REFLEX CORE (Single Parallel `/v1/systemone` Pass, ~130–600 ms)         │
│   One forward pass answers multiple orthogonal questions simultaneously:   │
│   • `target`       (choice over <=255 candidates + NONE)                   │
│   • `risk`         (noul calibrated risk score 0..1)                       │
│   • `already_done` (noul completion check)                                 │
│   • or `triggered` / `addressed + complete + intent` / `changed + value`   │
└───────────────────────────────────┬────────────────────────────────────────┘
                                    ▼
┌────────────────────────────────────────────────────────────────────────────┐
│ 3. HYBRID THREE-ZONE SAFETY GATE (Fail-Closed)                             │
│   • GREEN  (risk < 0.45 & no hard guard)  -> Execute silently              │
│   • YELLOW (0.45 <= risk < 0.78 or send)  -> Brake + Ask user              │
│   • RED    (risk >= 0.78 / password / pay)-> Hard block + Alert            │
└───────────────────────────────────┬────────────────────────────────────────┘
                                    ▼
┌────────────────────────────────────────────────────────────────────────────┐
│ 4. ACT (Non-Intrusive macOS Execution)                                     │
│   • Background `AXPress` directly on `AXUIElementRef` (cursor never moves) │
│   • Native AppKit Accessory Halo Overlay (pulsing ring, never takes focus) │
│   • Native macOS Notification Center / Speech / Markdown OCR Archive       │
└────────────────────────────────────────────────────────────────────────────┘
```

## Comparison with Existing Open-Source Skydive Implementations

| Dimension | Freefall | Open Skydive | **APUS-Reflex-Dive** |
|---|---|---|---|
| Control Loop | Planner-First (slow LLM drives; decider guards) | Dual-brain (Valen-Decision + frontier VLM) | **Reflex-First (APUS-Reflex drives directly)** |
| Candidate Grounding | Planner coordinates / AX | OCR + Valen-Decision | **AX tree + Apple Vision OCR + SoM (`<=255 choice`)** |
| Focus / Cursor | Background AX on macOS | Foreground `CGEventPost` (steals cursor) | **Background ScreenCaptureKit + `AXPress` (zero steal)** |
| Runtime Footprint | Swift app + Python MCP brain | Electron + Node.js | **Pure Python + PyObjC (29 tiny wheels, zero Electron)** |
| Always-On Cost | Slow planner too costly for 1 FPS | Requires VLM API key | **Local diff skip + low-cost Reflex (0 idle GPU)** |
| Offline Voice | Local ONNX Whisper / Parakeet | Cloud / Web speech | **Local ONNX Whisper + VAD + Reflex speech gate** |
| Visual Feedback | Floating bar | Electron HUD | **Native borderless click-through pulsing Halo** |
