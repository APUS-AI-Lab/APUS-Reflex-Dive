"""Mac capture + OCR microbenchmark. Only captures a synthetic AppKit window it owns.

PYTHONPATH=. python scripts/verify_perception.py --seconds 8 --rounds 1 --output /tmp/smoke.json
Use --seconds 300 --rounds 3 --interval 1 for the long run. No AX, network or clicks.
"""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from reflexdive.mac.capture import CaptureError, capture_window, list_windows
from reflexdive.mac.ocr import extract_ocr_candidates


def fixture(pipe: Any) -> None:
    import AppKit as A
    import Foundation as F

    app = A.NSApplication.sharedApplication()
    app.setActivationPolicy_(A.NSApplicationActivationPolicyAccessory)
    win = A.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        F.NSMakeRect(120, 200, 760, 480), A.NSWindowStyleMaskTitled, A.NSBackingStoreBuffered, False
    )
    win.setTitle_("APUS perception fixture")
    labels = []
    for i in range(7):
        label = A.NSTextField.labelWithString_("")
        label.setFrame_(F.NSMakeRect(48, 400 - i * 60, 680, 48))
        label.setFont_(A.NSFont.boldSystemFontOfSize_(30))
        win.contentView().addSubview_(label)
        labels.append(label)

    def paint(index: int, scroll: bool) -> None:
        labels[0].setStringValue_(f"EVENT {5000 + index}")
        for i, label in enumerate(labels[1:]):
            row = i + (index if scroll else 0)
            label.setStringValue_(f"任务进度   Review stage {row}   {'•' * (1 + row % 7)}")
        win.displayIfNeeded()

    paint(0, False)
    win.orderFrontRegardless()
    count = index = 0
    start = period = 0.0
    scene = ""
    ready = False

    class FixtureTimer(F.NSObject):
        def tick_(self, timer):
            nonlocal scene, count, period, start, index, ready
            if not ready:
                win.display()
                pipe.send(win.windowNumber())
                ready = True
            if pipe.poll():
                scene, count, period = pipe.recv()
                paint(0, False)
                start = time.monotonic()
                index = 1
                pipe.send(start)
            if index < count and time.monotonic() >= start + index * period:
                paint(index, scene == "scroll")
                index += 1

    timer = FixtureTimer.alloc().init()
    F.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
        0.02, timer, "tick:", None, True
    )
    app.run()


def rss_mib() -> float:
    return round(int(subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())])) / 1024, 2)


def percentile95(values: list[float]) -> float | None:
    return round(sorted(values)[math.ceil(0.95 * len(values)) - 1], 2) if values else None


def trial(window: Any, pipe: Any, mode: str, scene: str, seconds: float, interval: float) -> dict:
    from reflexdive.engine.incremental import IncrementalOCR
    from reflexdive.mac.stream import WindowStream

    calls = 0

    def recognize(frame):
        nonlocal calls
        calls += 1
        return extract_ocr_candidates(frame)

    period = max(2.0, interval * 3)
    expected = 1 if scene == "static" else max(1, int(seconds / period))
    seq = gaps = fallback = stale = 0
    generation = None
    seen: dict[int, float] = {}
    checks = []
    errors = []
    pipe.send((scene, 1, period))
    if not pipe.poll(5):
        raise TimeoutError("Fixture failed to reset")
    pipe.recv()
    time.sleep(0.5)  # Let the reset commit before opening the stream.
    waits, ages, ocr = [], [], []
    stream = WindowStream(window) if "A" in mode else None
    cache = IncrementalOCR(extractor=recognize) if "B" in mode else None
    rss_before = rss_mib()
    try:
        if stream:
            stream.start()
        pipe.send((scene, expected, period))
        if not pipe.poll(5):
            raise TimeoutError("Fixture failed to schedule events")
        start = pipe.recv()
        cpu = time.process_time()
        tick = start
        while tick < start + seconds:
            time.sleep(max(0, tick - time.monotonic()))
            before = time.monotonic()
            if before >= start + seconds:
                break
            try:
                if stream:
                    sample = stream.read(after_seq=seq, timeout=0.35)
                    frame, seq = sample.frame, sample.seq
                    if cache and (generation != sample.generation or sample.gap):
                        cache.reset()
                    generation = sample.generation
                    gaps += int(sample.gap)
                    fallback += int(sample.fallback)
                    age = time.monotonic() - sample.captured_at
                else:
                    frame = capture_window(window)
                    age = time.monotonic() - before
            except CaptureError as exc:
                failed = time.monotonic()
                errors.append(
                    dict(
                        at_ms=round((before - start) * 1000, 2),
                        wait_ms=round((failed - before) * 1000, 2),
                        error=str(exc),
                    )
                )
                if cache:
                    cache.reset()
                if stream:
                    stream.close()
                    stream = WindowStream(window)
                    seq, generation = 0, None
                tick += interval * max(1, math.ceil((time.monotonic() - tick) / interval))
                continue
            ready = time.monotonic()
            waits.append((ready - before) * 1000)
            ages.append(age * 1000)
            candidates = cache.extract(frame, force=len(waits) % 5 == 0) if cache else recognize(frame)
            done = time.monotonic()
            ocr.append((done - ready) * 1000)
            index = min(expected - 1, int((ready - start) / period))
            tokens = re.findall(r"\b5\d{3}\b", " ".join(c.label for c in candidates))
            matched = set(tokens) == {str(5000 + index)}
            checks.append(
                {
                    "ready_ms": round((ready - start) * 1000, 2),
                    "expected": 5000 + index,
                    "tokens": tokens,
                    "match": matched,
                }
            )
            if matched:
                seen.setdefault(index, (done - start - index * period) * 1000)
            elif tokens:
                stale += 1
            tick += interval * max(1, math.ceil((done - tick) / interval))
        time.sleep(max(0, start + seconds - time.monotonic()))
        elapsed = time.monotonic() - start
        cpu_pct = (time.process_time() - cpu) / elapsed * 100
        rss_end = rss_mib()
    finally:
        if stream:
            stream.close()
    return dict(
        mode=mode,
        scene=scene,
        samples=len(waits),
        capture_errors=errors,
        attempts=len(waits) + len(errors),
        wait_with_errors_p95_ms=percentile95(waits + [e["wait_ms"] for e in errors]),
        expected=expected,
        observed=len(seen),
        recall=len(seen) / expected,
        wrong_marker_samples=stale,
        missing_marker_samples=sum(not c["tokens"] for c in checks),
        marker_checks=checks,
        event_p95_ms=percentile95(list(seen.values())),
        cold_wait_ms=round(waits[0], 2) if waits else None,
        hot_wait_p95_ms=percentile95(waits[1:]),
        age_at_read_p95_ms=percentile95(ages),
        gap_samples=gaps,
        fallback_samples=fallback,
        fallback_rate=fallback / len(waits) if stream and waits else None,
        transition_recall=len(seen.keys() - {0}) / (expected - 1) if expected > 1 else None,
        ocr_calls=calls,
        ocr_total_ms=round(sum(ocr), 2),
        ocr_p95_ms=percentile95(ocr),
        cpu_pct=round(cpu_pct, 2),
        rss_before_mib=rss_before,
        rss_end_mib=rss_end,
        rss_closed_mib=rss_mib(),
        elapsed_s=round(elapsed, 2),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=8)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--interval", type=float, default=0.5)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not (args.rounds > 0 and 0.05 <= args.interval < args.seconds <= 3600):
        parser.error("Require rounds > 0 and 0.05 <= interval < seconds <= 3600")
    ctx = multiprocessing.get_context("spawn")
    pipe, child = ctx.Pipe()
    process = ctx.Process(target=fixture, args=(child,), daemon=True)
    process.start()
    child.close()
    try:
        if not pipe.poll(10):
            raise TimeoutError("AppKit fixture did not open")
        wid = pipe.recv()
        for _ in range(30):
            match = next(
                (
                    w
                    for w in list_windows(include_untitled=True)
                    if w.pid == process.pid and w.window_id == wid
                ),
                None,
            )
            if match:
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("Synthetic window unavailable")
        time.sleep(0.5)  # Wait for the first committed AppKit surface.
        # Exclude one-time Vision initialization from all four modes.
        for attempt in range(1, 4):
            if not process.is_alive():
                raise RuntimeError("Fixture closed during warmup")
            try:
                if extract_ocr_candidates(capture_window(match)):
                    break
            except CaptureError as exc:
                if attempt == 3:
                    raise
                print(f"Warmup attempt {attempt} failed: {exc}", file=sys.stderr, flush=True)
            time.sleep(0.5)
        else:
            raise RuntimeError("Synthetic window OCR failed. Verify Screen Recording permission.")
        rows = []
        report = dict(
            seconds=args.seconds,
            interval=args.interval,
            rounds=args.rounds,
            rows=rows,
            warmup_attempts=attempt,
            notes=(
                "OCR marker recall includes initial state; transition_recall excludes it and is null "
                "without transitions. Synthetic labels only, not real browser repaint or notification recall. "
                "Scroll simulates row changes. Latencies use scheduled transitions. Stream wait includes "
                "fallback; fallback_rate is null outside streams. Hot wait and fallback rate only include "
                "successful reads; capture_errors records every failed read and its latency. Age uses stream PTS or screenshot request "
                "start; CPU and RSS for collector process only. No energy, AX, inference or actions."
            ),
        )
        modes = ["baseline", "A", "B", "AB"]
        for run in range(args.rounds):
            for scene in ("static", "local", "scroll"):
                offset = run % len(modes)
                for mode in modes[offset:] + modes[:offset]:
                    if not process.is_alive():
                        raise RuntimeError("Fixture closed")
                    row = trial(match, pipe, mode, scene, args.seconds, args.interval)
                    rows.append({"round": run + 1, **row})
                    print(json.dumps({k: v for k, v in rows[-1].items() if k != "marker_checks"}), flush=True)
                    args.output.write_text(json.dumps(report, indent=2) + "\n")
    finally:
        process.terminate()
        process.join(3)
        pipe.close()


if __name__ == "__main__":
    main()
