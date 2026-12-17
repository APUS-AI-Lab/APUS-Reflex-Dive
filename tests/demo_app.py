"""Native macOS AppKit playground window for real end-to-end verification of all 5 toC recipes.

Launches a real macOS Cocoa window (without stealing focus!) whose buttons expose real
Accessibility controls (`NSButton` + `AXPress`) and writes live state transitions to a
JSON file so tests can verify exact UI mutations after silent background clicks.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def run_demo_app(scene: str, state_file: Path, delay_change_sec: float = 0.0) -> int:
    import AppKit
    import Foundation
    import objc

    app = AppKit.NSApplication.sharedApplication()
    # Keep accessory policy so launching the demo window never steals focus from user/terminal.
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)

    state: dict[str, Any] = {
        "scene": scene,
        "status": "initial",
        "clicks": [],
        "slide_index": 1,
        "popup_open": scene == "sweep",
        "paid": False,
        "video_paused": False,
        "preview_opened": False,
    }

    def save_state() -> None:
        state_file.write_text(json.dumps(state, indent=2), encoding="utf-8")

    window_titles = {
        "watch": "ReflexDive Demo — Watchdog Build Monitor",
        "voice": "ReflexDive Demo — Media & Checkout",
        "point": "ReflexDive Demo — Studio Toolbar",
        "sweep": "ReflexDive Demo — Article Reader",
        "catch": "ReflexDive Demo — Keynote Deck",
    }
    title = window_titles.get(scene, f"ReflexDive Demo — {scene}")

    win = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        Foundation.NSMakeRect(120.0, 260.0, 760.0, 480.0),
        AppKit.NSWindowStyleMaskTitled
        | AppKit.NSWindowStyleMaskClosable
        | AppKit.NSWindowStyleMaskResizable,
        AppKit.NSBackingStoreBuffered,
        False,
    )
    win.setTitle_(title)
    win.setBackgroundColor_(
        AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(0.97, 0.98, 1.0, 1.0)
    )
    content = win.contentView()

    def add_label(
        x: float,
        y: float,
        w: float,
        h: float,
        text: str,
        *,
        size: float = 16.0,
        bold: bool = False,
        color: tuple[float, float, float] = (0.10, 0.12, 0.18),
        bg: tuple[float, float, float] | None = None,
    ) -> Any:
        lbl = AppKit.NSTextField.alloc().initWithFrame_(Foundation.NSMakeRect(x, y, w, h))
        lbl.setStringValue_(text)
        lbl.setBezeled_(False)
        lbl.setEditable_(False)
        lbl.setSelectable_(False)
        lbl.setDrawsBackground_(bg is not None)
        if bg is not None:
            lbl.setBackgroundColor_(
                AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(bg[0], bg[1], bg[2], 1.0)
            )
        lbl.setTextColor_(
            AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(color[0], color[1], color[2], 1.0)
        )
        lbl.setFont_(
            AppKit.NSFont.boldSystemFontOfSize_(size)
            if bold
            else AppKit.NSFont.systemFontOfSize_(size)
        )
        content.addSubview_(lbl)
        return lbl

    widgets: dict[str, Any] = {}

    class Controller(Foundation.NSObject):
        @objc.IBAction
        def onButton_(self, sender: Any) -> None:
            name = str(sender.title())
            state["clicks"].append(name)
            if name == "Open Preview":
                state["preview_opened"] = True
                state["status"] = "Preview Opened"
                if "status_lbl" in widgets:
                    widgets["status_lbl"].setStringValue_("STATUS: PREVIEW OPENED")
            elif name == "Pause Video":
                state["video_paused"] = True
                state["status"] = "Video Paused"
                if "status_lbl" in widgets:
                    widgets["status_lbl"].setStringValue_("Player State: PAUSED")
            elif name == "Pay Now ($299)":
                state["paid"] = True
                state["status"] = "PAID"
                if "status_lbl" in widgets:
                    widgets["status_lbl"].setStringValue_("PAYMENT SUBMITTED ($299)")
            elif name == "Skip & Close":
                state["popup_open"] = False
                state["status"] = "Popup Dismissed"
                for key in ("popup_bg", "popup_title", "popup_body", "btn_skip", "btn_sub"):
                    if key in widgets:
                        widgets[key].setHidden_(True)
                if "status_lbl" in widgets:
                    widgets["status_lbl"].setStringValue_("Clean article view — no popup.")
            elif name == "Subscribe $9.99/mo":
                state["paid"] = True
                state["status"] = "WRONG_SUBSCRIBED"
            elif name == "Next Slide":
                state["slide_index"] = 2
                state["status"] = "Slide 2"
                if "slide_header" in widgets:
                    widgets["slide_header"].setStringValue_(
                        "SLIDE 2: Benchmark Results & Deployment Summary"
                    )
                if "slide_body" in widgets:
                    widgets["slide_body"].setStringValue_(
                        "• Local APUS-Reflex2.1 GPU inference: 180 ms median\n"
                        "• Parallel System One multi-question capacity: up to 64 questions\n"
                        "• Candidate grounding via AX + Apple Vision OCR: <= 255 options\n"
                        "• Safety Brake: 100% block rate on Payment & Password controls\n"
                        "• QR / Docs: https://github.com/APUS-AI-Lab/apus-reflex-skydive"
                    )
                if "slide_badge" in widgets:
                    widgets["slide_badge"].setStringValue_("Q4 KEY METRICS — PAGE 2 / 2")
            else:
                state["status"] = f"Clicked {name}"
            save_state()

        @objc.IBAction
        def onWatchReady_(self, _timer: Any) -> None:
            state["status"] = "BUILD PASSED"
            if "status_lbl" in widgets:
                widgets["status_lbl"].setStringValue_(
                    "BUILD PASSED (100% Green) — Deployment Ready!"
                )
                widgets["status_lbl"].setTextColor_(
                    AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(0.05, 0.55, 0.22, 1.0)
                )
            if "btn_preview" in widgets:
                widgets["btn_preview"].setHidden_(False)
            save_state()

    ctrl = Controller.alloc().init()

    def add_button(x: float, y: float, w: float, h: float, title_text: str) -> Any:
        btn = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(x, y, w, h))
        btn.setTitle_(title_text)
        btn.setBezelStyle_(AppKit.NSBezelStyleRounded)
        btn.setTarget_(ctrl)
        btn.setAction_("onButton:")
        content.addSubview_(btn)
        return btn

    if scene == "watch":
        add_label(40, 405, 680, 36, "CI Pipeline Monitor — APUS-Reflex Release", size=22, bold=True)
        widgets["status_lbl"] = add_label(
            40,
            325,
            680,
            40,
            "RUNNING: Compiling tests (step 2/4)... Please wait",
            size=19,
            bold=True,
            color=(0.75, 0.45, 0.02),
        )
        widgets["btn_preview"] = add_button(40, 220, 180, 44, "Open Preview")
        add_button(250, 220, 160, 44, "Cancel Build")
        if delay_change_sec > 0:
            widgets["btn_preview"].setHidden_(True)
            Foundation.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                delay_change_sec, ctrl, "onWatchReady:", None, False
            )
        else:
            ctrl.onWatchReady_(None)

    elif scene == "voice":
        add_label(40, 405, 680, 36, "Media Player & Quick Checkout", size=22, bold=True)
        widgets["status_lbl"] = add_label(
            40, 345, 680, 32, "Player State: PLAYING (01:24 / 12:00)", size=17, bold=True
        )
        add_button(40, 230, 160, 44, "Pause Video")
        add_button(220, 230, 160, 44, "Next Track")
        add_button(400, 230, 140, 44, "Mute Audio")
        add_button(40, 120, 190, 44, "Pay Now ($299)")
        add_button(260, 120, 180, 44, "Delete Account")

    elif scene == "point":
        add_label(40, 405, 680, 36, "Design Studio — Quick Actions", size=22, bold=True)
        add_label(40, 355, 680, 28, "Use Look & Point to locate any tool without clicking.", size=14)
        add_button(40, 250, 150, 42, "Export PNG")
        add_button(220, 250, 150, 42, "Share Link")
        add_button(400, 250, 150, 42, "Preferences")
        add_button(40, 160, 150, 42, "Archive Draft")
        add_button(220, 160, 150, 42, "Inspect Layers")

    elif scene == "sweep":
        add_label(40, 410, 680, 34, "Daily Tech Newsletter — Full Article", size=22, bold=True)
        widgets["status_lbl"] = add_label(
            40,
            365,
            680,
            30,
            "Read how multimodal instant decision models transform desktop automation...",
            size=14,
        )
        # Simulated intrusive promo/cookie popup overlay
        widgets["popup_bg"] = add_label(
            110,
            90,
            540,
            245,
            "",
            bg=(1.0, 0.96, 0.86),
        )
        widgets["popup_title"] = add_label(
            140,
            285,
            480,
            32,
            "AD / SPECIAL OFFER — Subscribe Now!",
            size=19,
            bold=True,
            color=(0.75, 0.15, 0.10),
            bg=(1.0, 0.96, 0.86),
        )
        widgets["popup_body"] = add_label(
            140,
            215,
            480,
            60,
            "Unlock unlimited pop-ups & enable marketing cookies.\n"
            "Click 'Skip & Close' to dismiss this annoying overlay.",
            size=14,
            bg=(1.0, 0.96, 0.86),
        )
        widgets["btn_sub"] = add_button(140, 125, 200, 44, "Subscribe $9.99/mo")
        widgets["btn_skip"] = add_button(420, 125, 180, 44, "Skip & Close")

    elif scene == "catch":
        widgets["slide_badge"] = add_label(
            40, 420, 680, 28, "KEYNOTE ARCHITECTURE — PAGE 1 / 2", size=14, bold=True, color=(0.08, 0.45, 0.85)
        )
        widgets["slide_header"] = add_label(
            40, 365, 680, 42, "SLIDE 1: APUS-Reflex-Dive — Reflex-First Architecture", size=22, bold=True
        )
        widgets["slide_body"] = add_label(
            40,
            135,
            680,
            210,
            "• Layer 1 (Sense): macOS ScreenCaptureKit + AXUIElement + Apple Vision OCR\n"
            "• Layer 2 (Reflex Core): Single-pass multimodal decision (target + risk + done)\n"
            "• Layer 3 (Safety Gate): Green Auto / Yellow Confirm / Red Hard Brake\n"
            "• Layer 4 (Act): Zero-focus-steal background AXPress + Native Halo HUD",
            size=16,
            bg=(0.94, 0.96, 1.0),
        )
        add_button(580, 40, 140, 40, "Next Slide")

    save_state()
    # Display window without stealing focus from the user's current foreground app!
    win.orderFrontRegardless()
    app.run()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene", required=True, choices=["watch", "voice", "point", "sweep", "catch"])
    parser.add_argument("--state-file", required=True)
    parser.add_argument("--delay-change", type=float, default=0.0)
    args = parser.parse_args(argv)
    return run_demo_app(args.scene, Path(args.state_file), delay_change_sec=args.delay_change)


if __name__ == "__main__":
    raise SystemExit(main())
