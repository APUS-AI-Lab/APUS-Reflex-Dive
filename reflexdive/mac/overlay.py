"""Native macOS Precision Reticle Look & Point overlay + non-intrusive notifications.

Renders a click-through, focus-safe AppKit accessory HUD featuring:
- Cubic ease-out reticle lock-in entrance (scale 1.16 -> 1.0 over 200ms)
- Four crisp targeting corner L-brackets + gentle radar wave ring
- Frosted obsidian callout pill with color-coded status indicator
"""

from __future__ import annotations

import argparse
import math
import subprocess
import sys
import time
from typing import Any

from ..types import Rect


def notify_macos(title: str, message: str, *, subtitle: str = "", sound: str = "Glass") -> None:
    """Display a native macOS Notification Center banner without stealing focus."""
    if sys.platform != "darwin":
        return

    def _esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")[:240]

    parts = [f'display notification "{_esc(message)}" with title "{_esc(title)}"']
    if subtitle:
        parts.append(f'subtitle "{_esc(subtitle)}"')
    if sound:
        parts.append(f'sound name "{_esc(sound)}"')
    script = " ".join(parts)
    try:
        subprocess.run(
            ["/usr/bin/osascript", "-e", script],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
    except Exception:
        pass


def speak_macos(text: str) -> None:
    """Speak a short alert non-blockingly via macOS `say`."""
    if sys.platform != "darwin" or not text.strip():
        return
    try:
        subprocess.Popen(
            ["/usr/bin/say", text.strip()[:200]],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def show_point_overlay(
    rect: Rect,
    *,
    label: str = "APUS Reflex",
    seconds: float = 4.0,
    color: str = "cyan",
    blocking: bool = False,
) -> subprocess.Popen[bytes] | None:
    """Launch a click-through targeting reticle halo around `rect` (global macOS points)."""
    if sys.platform != "darwin":
        return None
    cmd = [
        sys.executable,
        "-m",
        "reflexdive.mac.overlay",
        "--x",
        f"{rect.x:.1f}",
        "--y",
        f"{rect.y:.1f}",
        "--w",
        f"{max(28.0, rect.w):.1f}",
        "--h",
        f"{max(24.0, rect.h):.1f}",
        "--label",
        label[:80],
        "--seconds",
        f"{max(0.6, seconds):.2f}",
        "--color",
        color,
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if blocking:
        try:
            proc.wait(timeout=seconds + 3.0)
        except subprocess.TimeoutExpired:
            proc.terminate()
    return proc


def _run_overlay_app(
    x: float, y: float, w: float, h: float, label: str, seconds: float, color_name: str
) -> int:
    import AppKit
    import Foundation
    import objc
    import Quartz as Q

    palette = {
        "cyan": (0.22, 0.74, 0.97),
        "amber": (0.96, 0.62, 0.04),
        "red": (0.96, 0.25, 0.37),
        "green": (0.06, 0.73, 0.51),
    }
    rgb = palette.get(color_name, palette["cyan"])

    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)

    main_bounds = Q.CGDisplayBounds(Q.CGMainDisplayID())
    primary_h = float(main_bounds.size.height)

    pad = 24.0
    label_h = 32.0
    win_w = max(w + pad * 2, min(380.0, len(label) * 8.4 + 64.0))
    win_h = h + pad * 2 + label_h + 8.0

    # Quartz top-left origin -> Cocoa bottom-left origin on primary display.
    quartz_top = y - pad - label_h - 8.0
    cocoa_x = x - pad
    cocoa_y = primary_h - (quartz_top + win_h)

    class ReticleView(AppKit.NSView):
        elapsed = 0.0
        total_seconds = seconds
        target_rect = (pad, pad, w, h)
        badge_text = label
        color_rgb = rgb

        def isOpaque(self) -> bool:
            return False

        def drawRect_(self, _dirty: Any) -> None:
            AppKit.NSColor.clearColor().set()
            AppKit.NSRectFill(self.bounds())

            t = self.elapsed
            # Ease-out lock-in entrance (0..0.22s) and smooth exit fade (last 0.28s)
            enter = min(1.0, t / 0.22)
            enter_ease = 1.0 - (1.0 - enter) ** 3
            exit_alpha = 1.0
            rem = self.total_seconds - t
            if rem < 0.28:
                exit_alpha = max(0.0, rem / 0.28)
            alpha = enter_ease * exit_alpha

            rx, ry, rw, rh = self.target_rect
            inset = (1.0 - enter_ease) * 14.0
            bx, by, bw, bh = rx - inset, ry - inset, rw + inset * 2, rh + inset * 2
            r, g, b = self.color_rgb

            # Expanding radar pulse ring
            wave = (t * 0.85) % 1.0
            w_pad = 3.0 + 13.0 * wave
            w_alpha = (1.0 - wave) * 0.42 * alpha
            wave_rect = Foundation.NSMakeRect(
                bx - w_pad, by - w_pad, bw + w_pad * 2, bh + w_pad * 2
            )
            wave_path = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                wave_rect, 11.0, 11.0
            )
            wave_path.setLineWidth_(1.8)
            AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(r, g, b, w_alpha).setStroke()
            wave_path.stroke()

            # Subtle translucent fill tint + crisp inner frame
            inner = Foundation.NSMakeRect(bx - 2.0, by - 2.0, bw + 4.0, bh + 4.0)
            frame_path = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                inner, 8.0, 8.0
            )
            AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(r, g, b, 0.09 * alpha).setFill()
            frame_path.fill()
            frame_path.setLineWidth_(1.2)
            AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(r, g, b, 0.55 * alpha).setStroke()
            frame_path.stroke()

            # Four precision targeting corner L-brackets
            arm = min(14.0, max(7.0, min(bw, bh) * 0.32))
            x1, y1 = bx - 3.0, by - 3.0
            x2, y2 = bx + bw + 3.0, by + bh + 3.0
            brackets = AppKit.NSBezierPath.bezierPath()
            brackets.setLineWidth_(3.0)
            brackets.setLineCapStyle_(AppKit.NSLineCapStyleRound)
            brackets.setLineJoinStyle_(AppKit.NSLineJoinStyleRound)

            # Bottom-left, bottom-right, top-left, top-right corners
            for cx, cy, dx, dy in (
                (x1, y1, arm, arm),
                (x2, y1, -arm, arm),
                (x1, y2, arm, -arm),
                (x2, y2, -arm, -arm),
            ):
                brackets.moveToPoint_(Foundation.NSMakePoint(cx + dx, cy))
                brackets.lineToPoint_(Foundation.NSMakePoint(cx, cy))
                brackets.lineToPoint_(Foundation.NSMakePoint(cx, cy + dy))

            AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(r, g, b, 0.98 * alpha).setStroke()
            brackets.stroke()

            # Frosted Obsidian callout pill above target
            if self.badge_text:
                pill_y = y2 + 9.0 + (1.0 - enter_ease) * 4.0
                pill_w = min(
                    self.bounds().size.width - 8.0,
                    max(124.0, len(self.badge_text) * 7.6 + 38.0),
                )
                pill_rect = Foundation.NSMakeRect(x1, pill_y, pill_w, 26.0)
                pill = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                    pill_rect, 13.0, 13.0
                )
                AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(
                    0.043, 0.055, 0.078, 0.94 * alpha
                ).setFill()
                pill.fill()
                pill.setLineWidth_(1.1)
                AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(
                    r, g, b, 0.65 * alpha
                ).setStroke()
                pill.stroke()

                # Glowing status dot inside pill
                dot_pulse = 0.72 + 0.28 * math.sin(t * 7.0)
                dot = AppKit.NSBezierPath.bezierPathWithOvalInRect_(
                    Foundation.NSMakeRect(x1 + 10.0, pill_y + 9.5, 7.0, 7.0)
                )
                AppKit.NSColor.colorWithCalibratedRed_green_blue_alpha_(
                    r, g, b, dot_pulse * alpha
                ).setFill()
                dot.fill()

                attrs = {
                    AppKit.NSFontAttributeName: AppKit.NSFont.systemFontOfSize_weight_(12.0, 0.23),
                    AppKit.NSForegroundColorAttributeName: AppKit.NSColor.colorWithCalibratedWhite_alpha_(
                        0.98, alpha
                    ),
                }
                ns_str = Foundation.NSString.stringWithString_(self.badge_text)
                ns_str.drawAtPoint_withAttributes_(
                    Foundation.NSMakePoint(x1 + 22.0, pill_y + 5.5), attrs
                )

    frame = Foundation.NSMakeRect(cocoa_x, cocoa_y, win_w, win_h)
    window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        frame,
        AppKit.NSWindowStyleMaskBorderless,
        AppKit.NSBackingStoreBuffered,
        False,
    )
    window.setOpaque_(False)
    window.setBackgroundColor_(AppKit.NSColor.clearColor())
    window.setHasShadow_(False)
    window.setIgnoresMouseEvents_(True)
    window.setLevel_(AppKit.NSScreenSaverWindowLevel)
    window.setCollectionBehavior_(
        AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
        | AppKit.NSWindowCollectionBehaviorStationary
    )

    view = ReticleView.alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, win_w, win_h))
    window.setContentView_(view)
    window.orderFrontRegardless()

    started = time.monotonic()

    class Ticker(Foundation.NSObject):
        @objc.IBAction
        def tick_(self, _timer: Any) -> None:
            el = time.monotonic() - started
            if el >= seconds:
                app.terminate_(None)
                return
            view.elapsed = el
            view.setNeedsDisplay_(True)

    ticker = Ticker.alloc().init()
    Foundation.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
        1.0 / 60.0, ticker, "tick:", None, True
    )
    app.run()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="APUS-Reflex-Dive native macOS reticle overlay")
    parser.add_argument("--x", type=float, required=True)
    parser.add_argument("--y", type=float, required=True)
    parser.add_argument("--w", type=float, default=48.0)
    parser.add_argument("--h", type=float, default=32.0)
    parser.add_argument("--label", default="APUS Reflex")
    parser.add_argument("--seconds", type=float, default=4.0)
    parser.add_argument("--color", default="cyan")
    args = parser.parse_args(argv)
    return _run_overlay_app(args.x, args.y, args.w, args.h, args.label, args.seconds, args.color)


if __name__ == "__main__":
    raise SystemExit(main())
