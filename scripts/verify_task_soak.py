"""Observe a single owned background AppKit window, without inference or input.

PYTHONPATH=. python scripts/verify_task_soak.py --seconds 30 --output /private/tmp/apus-soak.json
Omit --seconds for 3 hours. The .events.jsonl file records progress even if interrupted.
"""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing
import re
import time
from bisect import bisect_right
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from reflexdive.config import Config
from reflexdive.engine.perception import PerceptionSession
from reflexdive.mac.capture import CaptureError, find_window, screen_recording_granted
from reflexdive.mac.ocr import extract_ocr_candidates
from scripts.verify_perception import percentile95, rss_mib

TITLE = "APUS local soak"


@dataclass(frozen=True)
class Phase:
    at: float
    mode: str
    marker: int | None


def schedule(seconds: float, interval: float) -> list[Phase]:
    if not (0.5 <= interval <= 2 and max(20, 20 * interval) <= seconds <= 10800):
        raise ValueError("Require 0.5–2s intervals, at least 20s and 20 intervals, at most 10800s")
    cycles = max(1, int(seconds // 1800))
    span = seconds / cycles
    steps = []
    for cycle in range(cycles):
        base = span * cycle
        steps.append(Phase(base, "static", 50001 + len(steps)))
        count = max(1, int(0.4 * span / max(3, 3 * interval)))
        for n in range(count):
            at = base + span * (0.3 + 0.4 * n / count)
            steps.append(Phase(at, "animation", 50001 + len(steps)))
        hidden = base + 0.7 * span
        steps.append(Phase(hidden, "hidden", None))
        steps.append(Phase(hidden + max(2, 3 * interval), "restored", 50001 + len(steps)))
    return steps


def check_owner(window, pid, wid, title):
    if not window or (window.pid, window.window_id, window.title) != (pid, wid, title):
        raise RuntimeError("Unexpected window identity")


def extract_markers(candidates):
    return sorted({int(m) for c in candidates for m in re.findall(r"(?<!\d)5\d{4}(?!\d)", c.label)})


def render_scene(win, labels, scene: Phase) -> None:
    if scene.mode == "hidden":
        win.orderOut_(None)
        return
    labels[0].setStringValue_(f"EVENT {scene.marker}")
    labels[1].setStringValue_(scene.mode.title())
    if scene.mode == "restored":
        win.orderBack_(None)
    win.display()


def fixture(pipe, plan: list[Phase]) -> None:
    """Advance independently of the collector; a slow reader must actually miss events."""
    import AppKit as A
    import Foundation as F

    app = A.NSApplication.sharedApplication()
    app.setActivationPolicy_(A.NSApplicationActivationPolicyAccessory)
    win = A.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        F.NSMakeRect(24, 54, 360, 142), A.NSWindowStyleMaskTitled, A.NSBackingStoreBuffered, False
    )
    win.setTitle_(TITLE)
    win.setIgnoresMouseEvents_(True)
    labels = []
    for y in (80, 20):
        label = A.NSTextField.labelWithString_("APUS")
        label.setFrame_(F.NSMakeRect(22, y, 316, 42))
        label.setFont_(A.NSFont.boldSystemFontOfSize_(32))
        win.contentView().addSubview_(label)
        labels.append(label)
    win.orderBack_(None)
    start = None
    index = -1
    ready = False

    class SoakTimer(F.NSObject):
        def tick_(self, timer):
            nonlocal start, index, ready
            if not ready:
                win.display()
                pipe.send(win.windowNumber())
                ready = True
            if start is None:
                if not pipe.poll():
                    return
                start = pipe.recv()
            elapsed = time.monotonic() - start
            if index + 1 < len(plan) and elapsed >= plan[index + 1].at:
                index += 1
                render_scene(win, labels, plan[index])
                pipe.send((index, time.monotonic() - start))
            if index >= 0 and plan[index].mode == "animation":
                labels[1].setStringValue_("●" * (1 + int(elapsed * 4) % 8))
                win.displayIfNeeded()

    timer = SoakTimer.alloc().init()
    F.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
        0.1, timer, "tick:", None, True
    )
    app.run()


def summarize(plan, rows, seconds, elapsed, error=None, *, interval=1):
    """Compute after sampling so retaining the trace cannot inflate measured RSS."""
    renders = {r["slot"]: r["at_s"] for r in rows if r["kind"] == "render"}
    slots = sorted(renders)
    times = [renders[i] for i in slots]
    rss = [r["rss_mib"] for r in rows if r["kind"] == "resource"]
    gaps = [r["slot"] for r in rows if r["kind"] == "gap"]
    restarts = [r["slot"] for r in rows if r["kind"] == "restart"]
    hidden = [i for i, p in enumerate(plan) if p.mode == "hidden"]
    expected = {p.marker for p in plan if p.marker}
    missing_renders = sorted(set(range(len(plan))) - renders.keys())
    spans = [(renders[i], renders[i + 1]) for i in hidden if i in renders and i + 1 in renders]
    gaps_s = sum(end - begin for begin, end in spans)
    visible_polls = sum(
        not any(begin <= i * interval < end for begin, end in spans)
        for i in range(math.ceil(seconds / interval))
    )
    frames = [r for r in rows if r["kind"] == "sample"]
    ages = [r["age_ms"] for r in frames if r["age_ms"] is not None]
    # Count only time outside confirmed hidden spans as a visible sampling stall.
    checkpoints = [0, *(f["at_s"] for f in frames), elapsed]
    max_stall = max(
        b - a - sum(max(0, min(b, end) - max(a, begin)) for begin, end in spans)
        for a, b in zip(checkpoints, checkpoints[1:], strict=False)
    )
    seen, last = {}, {}
    empty = stale = coalesced = violations = hidden_samples = 0
    for row in frames:
        session, seq = row["session"], row["seq"]
        delta = seq - last.get(session, 0)
        last[session] = seq
        violations += int(delta <= 0)
        coalesced += max(0, delta - 1)
        at = row["at_s"] - (row["age_ms"] or 0) / 1000
        index = bisect_right(times, at) - 1
        hidden_samples += int(index >= 0 and slots[index] in hidden)
        if not row["markers"]:
            empty += 1
        elif index < 0 or row["markers"] != [plan[slots[index]].marker]:
            stale += 1
        else:
            seen.setdefault(row["markers"][0], (row["done_s"] - times[index]) * 1000)
    missing = sorted(expected - seen.keys())
    finished = not error and elapsed >= seconds
    return dict(
        observed_scope_passed=bool(
            finished
            and ages
            and not missing
            and not missing_renders
            and not violations
            and not hidden_samples
            and gaps == hidden
            and restarts == [i + 1 for i in hidden]
        ),
        three_hours_observed=bool(finished and seconds >= 10800),
        acceptance_18_complete=False,
        not_exercised=[
            "system_energy",
            "desktop_switch",
            "permission_revocation",
            "automatic_session_recovery",
        ],
        error=error,
        requested_s=seconds,
        elapsed_s=round(elapsed, 3),
        samples=len(frames),
        expected_events=len(expected),
        observed_events=len(seen),
        missing_events=missing,
        not_rendered=missing_renders,
        wrong_marker_samples=stale,
        empty_marker_samples=empty,
        event_p95_ms=percentile95(list(seen.values())),
        wait_p95_ms=percentile95([f["wait_ms"] for f in frames]),
        stream_age_p95_ms=percentile95(ages),
        stream_age_max_ms=max(ages, default=None),
        coalesced_frames=coalesced,
        seq_violations=violations,
        fallback_samples=len(frames) - len(ages),
        hidden_errors=len(gaps),
        hidden_samples=hidden_samples,
        missed_visible_polls=max(0, visible_polls - len(frames) + hidden_samples),
        visible_stall_max_s=round(max_stall, 3),
        gap_seconds=round(gaps_s, 3),
        harness_restarts=len(restarts),
        collector_rss_max_mib=max(rss, default=None),
        collector_rss_delta_mib=round(rss[-1] - rss[0], 2) if rss else None,
    )


def collect(pipe, pid, wid, plan, start, seconds, interval, write):
    cfg = Config(stream_capture=True)
    slot = -1
    session = None
    cycle = 0

    def drain():
        nonlocal slot
        while pipe.poll():
            slot, at = pipe.recv()
            write("render", at, slot=slot, mode=plan[slot].mode, marker=plan[slot].marker)

    def connect():
        window = find_window(str(wid))
        check_owner(window, pid, wid, TITLE)
        return stack.enter_context(
            PerceptionSession(window, cfg, once=False, candidates=False, ordered=False, log=lambda line: None)
        )

    tick = start
    next_resource = start
    with ExitStack() as stack:
        while tick < start + seconds:
            time.sleep(max(0, tick - time.monotonic()))
            before = time.monotonic()
            if before >= start + seconds:
                break
            if before >= next_resource:
                write("resource", before - start, rss_mib=rss_mib())
                next_resource += 60
            drain()
            hidden = slot >= 0 and plan[slot].mode == "hidden"
            if session is None and not hidden:
                session = connect()
                cycle += 1
                if cycle > 1:
                    write("restart", time.monotonic() - start, slot=slot)
            if session is not None:
                try:
                    snap = session.capture()
                except CaptureError as exc:
                    pipe.poll(0.15)
                    drain()
                    if (
                        slot < 0
                        or plan[slot].mode != "hidden"
                        or str(exc) not in {"Window not observable", "Window closed or changed owner"}
                        or not screen_recording_granted()
                    ):
                        raise
                    write("gap", time.monotonic() - start, slot=slot, error=type(exc).__name__)
                    stack.close()
                    session = None
                else:
                    ready = time.monotonic()
                    if hidden:
                        raise RuntimeError("Hidden window unexpectedly produced pixels")
                    check_owner(snap.frame.window, pid, wid, TITLE)
                    # Fallback snapshots timestamp completion. Never report them as zero-age frames.
                    age = (
                        None if session._fallback else round((time.time() - snap.frame.captured_at) * 1000, 3)
                    )
                    markers = extract_markers(extract_ocr_candidates(snap.frame, accurate=True, max_items=8))
                    write(
                        "sample",
                        ready - start,
                        session=cycle,
                        seq=session.seq,
                        generation=session.generation,
                        age_ms=age,
                        wait_ms=round(snap.capture_ms, 3),
                        markers=markers,
                        done_s=round(time.monotonic() - start, 5),
                    )
            tick += interval * max(1, math.ceil((time.monotonic() - tick) / interval))
        time.sleep(max(0, start + seconds - time.monotonic()))
        drain()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=10800)
    parser.add_argument("--interval", type=float, default=1)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        plan = schedule(args.seconds, args.interval)
    except ValueError as exc:
        parser.error(str(exc))
    trace = args.output.with_suffix(".events.jsonl")
    if args.output.exists() or trace.exists():
        parser.error("Use a new path for every trial")
    if not screen_recording_granted():
        parser.error("Screen Recording permission unavailable; stopped before opening a window")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    ctx = multiprocessing.get_context("spawn")
    pipe, child = ctx.Pipe()
    proc = ctx.Process(target=fixture, args=(child, plan), daemon=True)
    proc.start()
    child.close()
    error = None
    start = time.monotonic()
    cpu = time.process_time()
    try:
        with trace.open("x", buffering=1) as stream:

            def write(kind, at, **data):
                print(json.dumps(dict(kind=kind, at_s=round(at, 5), **data)), file=stream)

            if not pipe.poll(10):
                raise TimeoutError("AppKit fixture unavailable")
            wid = pipe.recv()
            start = time.monotonic() + 0.5
            pipe.send(start)
            cpu = time.process_time()
            collect(pipe, proc.pid, wid, plan, start, args.seconds, args.interval, write)
            write("resource", time.monotonic() - start, rss_mib=rss_mib())
    except (KeyboardInterrupt, Exception) as exc:
        error = type(exc).__name__
    finally:
        elapsed = max(0, time.monotonic() - start)
        cpu_s = time.process_time() - cpu
        proc.terminate()
        proc.join(3)
        if proc.is_alive():
            proc.kill()
            proc.join()
        pipe.close()
    report = summarize(
        plan,
        [json.loads(line) for line in trace.read_text().splitlines()],
        args.seconds,
        elapsed,
        error,
        interval=args.interval,
    )
    report.update(
        interval_s=args.interval,
        trace=trace.name,
        collector_cpu_pct=round(cpu_s / elapsed * 100, 2) if elapsed else None,
    )
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))
    return 0 if report["observed_scope_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
