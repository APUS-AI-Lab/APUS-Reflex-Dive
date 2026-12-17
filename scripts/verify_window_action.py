"""Live macOS verification. Only the dedicated AppKit child receives actions.
Sends synthetic frames to the configured model. Run with PYTHONPATH=. and --output.
"""

import argparse
import json
import multiprocessing
import time
from dataclasses import replace
from pathlib import Path

from reflexdive.config import load_config
from reflexdive.engine.loop import make_client
from reflexdive.engine.perception import PerceptionSession
from reflexdive.mac.capture import frontmost_app_name, list_windows
from reflexdive.mac.ocr import extract_ocr_candidates
from reflexdive.recipes.watchdog import run_watch


def fixture(pipe):
    import AppKit as A
    import Foundation as F

    app = A.NSApplication.sharedApplication()
    app.setActivationPolicy_(A.NSApplicationActivationPolicyAccessory)
    window = A.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        F.NSMakeRect(160, 260, 600, 320), A.NSWindowStyleMaskTitled, A.NSBackingStoreBuffered, False
    )
    window.setTitle_("APUS AX fixture")
    label = A.NSTextField.labelWithString_("Processing…")
    label.setFont_(A.NSFont.boldSystemFontOfSize_(32))
    label.setFrame_(F.NSMakeRect(40, 175, 510, 60))
    window.contentView().addSubview_(label)
    presses = 0
    started = False
    due = None

    class Controller(F.NSObject):
        def preview_(self, sender):
            nonlocal presses
            presses += 1
            label.setStringValue_("Preview opened")

        def tick_(self, timer):
            nonlocal started, due
            if due and time.monotonic() >= due:
                label.setStringValue_("Review ready")
                button.setEnabled_(True)
                window.displayIfNeeded()
                due = None
            if not started:
                window.display()
                pipe.send(window.windowNumber())
                started = True
            if pipe.poll():
                cmd = pipe.recv()
                if cmd == "arm":
                    due = time.monotonic() + 4
                elif cmd == "toggle":
                    button.setEnabled_(not button.isEnabled())
                    label.setStringValue_("Review ready" if button.isEnabled() else "Processing…")
                elif cmd == "resize":
                    window.setContentSize_(F.NSMakeSize(650, 350))
                elif cmd == "change":
                    button.setTitle_("Different action")
                elif cmd == "hide":
                    window.orderOut_(None)
                window.displayIfNeeded()
                pipe.send(presses)

    controller = Controller.alloc().init()
    button = A.NSButton.buttonWithTitle_target_action_("Open Preview", controller, "preview:")
    button.setEnabled_(False)
    button.setFrame_(F.NSMakeRect(40, 75, 280, 52))
    window.contentView().addSubview_(button)
    window.orderFrontRegardless()
    F.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
        0.03, controller, "tick:", None, True
    )
    app.run()


def run(output, transitions=False):
    from reflexdive.mac.capture import CaptureError

    ctx = multiprocessing.get_context("spawn")
    pipe, child = ctx.Pipe()
    process = ctx.Process(target=fixture, args=(child,), daemon=True)
    process.start()
    child.close()

    def receive():
        if not pipe.poll(10):
            raise TimeoutError("Fixture did not respond")
        return pipe.recv()

    def command(name):
        pipe.send(name)
        return receive()

    report = {}
    try:
        wid = receive()
        time.sleep(0.6)
        win = next(
            w
            for w in list_windows()
            if w.pid == process.pid and w.window_id == wid and w.title == "APUS AX fixture"
        )
        cfg = replace(
            load_config(), stream_capture=True, incremental_ocr=True, use_ocr=True, allow_mouse_fallback=False
        )
        if transitions:
            from PIL import ImageChops

            from reflexdive.mac.capture import capture_window

            report["transitions"] = []
            with PerceptionSession(win, cfg, once=False, candidates=True, log=print) as session:
                session.capture()
                for i in range(8):
                    command("toggle")
                    first = session.capture()
                    session.enrich(first)
                    time.sleep(0.3)
                    last = capture_window(win, max_edge=cfg.max_edge)
                    diff = ImageChops.difference(first.frame.image, last.image).getbbox()
                    report["transitions"].append(dict(enabled=i % 2 == 0, delta=diff))
            report["passed"] = all(not r["delta"] for r in report["transitions"])
            if not report["passed"]:
                raise SystemExit(1)
            return
        model = make_client(cfg)
        report["model"] = cfg.reflex_model
        front = frontmost_app_name()
        command("arm")
        result = run_watch(
            model,
            cfg,
            window_query=str(wid),
            condition="Review ready is visible",
            then_action="Click Open Preview",
            max_checks=4,
            interval=0.4,
            show_halo=False,
            notify=False,
            allow_mouse=False,
        )
        time.sleep(0.3)
        count = command("count")
        report.update(
            checks=result.checks,
            skipped_static=result.skipped_static,
            triggered=result.triggered,
            probability=result.trigger_prob,
            method=result.action_method,
            decision_ms=result.reflex_ms,
            presses=count,
            front_preserved=front == frontmost_app_name(),
        )
        with PerceptionSession(win, cfg, once=False, candidates=True, log=print) as session:
            snap = session.capture()
            session.enrich(snap)
            target = next(c for c in snap.candidates if c.label == "Open Preview" and c.ax_ref is not None)
            command("change")
            time.sleep(0.4)
            ok, _, verdict = session.click(
                snap.frame, target, risk_prob=0, action_text="Open Preview", dry_run=False, allow_mouse=False
            )
            report["stale_blocked"] = not ok and not verdict.allowed and command("count") == count
            changed = session.capture()
            session.enrich(changed)
            report["new_ax_label"] = any(
                c.ax_ref is not None and c.label == "Different action" for c in changed.candidates
            )
            full = sorted(c.label for c in extract_ocr_candidates(changed.frame))
            cached = sorted(c.label for c in session.ocr.extract(changed.frame))
            report["ocr_matches_full"] = bool(full) and cached == full
            report["stream_active"] = not session._fallback
            command("resize")
            time.sleep(0.5)
            new = session.capture()
            report["resize_invalidated"] = session.discontinuous and new.frame.bounds != snap.frame.bounds
            command("hide")
            time.sleep(0.3)
            try:
                session.capture()
            except CaptureError:
                report["hidden_stopped"] = True
        report["passed"] = bool(
            result.action_taken
            and result.action_method == "ax_press_background"
            and count == 1
            and result.checks >= 2
            and all(
                report.get(k)
                for k in (
                    "new_ax_label",
                    "ocr_matches_full",
                    "stream_active",
                    "front_preserved",
                    "stale_blocked",
                    "resize_invalidated",
                    "hidden_stopped",
                )
            )
        )
    finally:
        process.terminate()
        process.join(3)
        pipe.close()
        output.write_text(json.dumps(report, indent=2) + "\n")
        print(report)
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument(
        "--transitions",
        action="store_true",
        help="Local comparison of immediate vs settled button states without clicks or model calls",
    )
    args = parser.parse_args()
    run(args.output, args.transitions)
