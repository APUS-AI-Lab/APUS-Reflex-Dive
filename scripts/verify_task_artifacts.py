"""Real Watch/Catch acceptance. Only the synthetic child window is observed.

PYTHONPATH=. python scripts/verify_task_artifacts.py --output /private/tmp/apus-run --pages 3
Pass --allow-configured-endpoint to use the configured APUS service. No GUI input.
"""

from __future__ import annotations

import argparse
import io
import json
import multiprocessing
import re
import time
import uuid
from collections import Counter
from pathlib import Path

from PIL import Image

from reflexdive.config import Config, load_config
from reflexdive.engine.loop import make_client
from reflexdive.mac.capture import find_window
from reflexdive.recipes.slide_catcher import CatchResult, run_catch
from reflexdive.recipes.watchdog import run_watch

TOPICS = (
    "能源消耗 Energy usage",
    "季度营收 Revenue",
    "通勤时间 Travel time",
    "作物产量 Harvest",
    "课程出勤 Attendance",
    "库存周转 Inventory",
    "病床使用 Capacity",
    "人口增长 Population",
    "降雨趋势 Rainfall",
    "设备利用 Machinery",
    "客户留存 Retention",
    "水质监测 Water quality",
    "交通流量 Traffic",
    "能源供应 Supply",
    "招聘进展 Hiring",
    "森林覆盖 Forest cover",
    "网络延迟 Latency",
    "研发开支 Research",
    "发电效率 Efficiency",
    "碳排放 Emissions",
    "用户满意度 Satisfaction",
    "订单交付 Delivery",
    "产品质量 Quality",
    "住宅建设 Housing",
    "餐饮消费 Dining",
    "航班准时率 Punctuality",
    "港口吞吐 Shipping",
    "图书借阅 Library",
    "材料回收 Recycling",
    "预算执行 Budget",
)


def schedule(pages: int) -> list[int]:
    return list(range(1, pages + 1)) + ([1] if pages > 1 else [])


def fixture(pipe, title: str, pages: int, dwell: float) -> None:
    import AppKit as A
    import Foundation as F
    import Quartz  # noqa: F401 - register CGColorRef before accessing layer colors.

    app = A.NSApplication.sharedApplication()
    app.setActivationPolicy_(A.NSApplicationActivationPolicyAccessory)
    win = A.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        F.NSMakeRect(96, 120, 870, 510), A.NSWindowStyleMaskTitled, A.NSBackingStoreBuffered, False
    )
    win.setTitle_(title)
    win.setBackgroundColor_(A.NSColor.whiteColor())

    def label(y, size):
        text = A.NSTextField.labelWithString_("")
        text.setFrame_(F.NSMakeRect(46, y, 790, 58))
        text.setTextColor_(A.NSColor.blackColor())
        text.setFont_(A.NSFont.boldSystemFontOfSize_(size))
        win.contentView().addSubview_(text)
        return text

    def block():
        view = A.NSView.alloc().initWithFrame_(F.NSZeroRect)
        view.setWantsLayer_(True)
        win.contentView().addSubview_(view)
        return view

    marker, heading, summary = label(426, 36), label(352, 39), label(12, 24)
    rows = [label(258 - 82 * i, 24) for i in range(3)]
    bars = [block() for _ in rows]
    cover = block()
    cover.layer().setBackgroundColor_(A.NSColor.lightGrayColor().CGColor())

    def paint(scene, page, phase):
        deck = scene == "deck"
        marker.setStringValue_(str(7000 + page) if deck else "100%")
        heading.setStringValue_(TOPICS[page - 1] if deck else scene)
        summary.setStringValue_(f"年度对比   Annual comparison   {2000 + page}" if deck else "Project export")
        for i, (row, bar) in enumerate(zip(rows, bars, strict=True)):
            value = 21 + (page * (37 + 6 * i) + 19 * i) % 79
            name = ("基线 Baseline", "当前 Current", "目标 Target")[i]
            row.setStringValue_(f"{name}   {value}" if deck else "")
            bar.setHidden_(not deck)
            width = value * (2 if phase == "animation" else 4.9)
            bar.setFrame_(F.NSMakeRect(300, 276 - 82 * i, width, 34))
            color = A.NSColor.colorWithCalibratedHue_saturation_brightness_alpha_(
                ((page * 137 + i * 15) % 360) / 360, 0.8, 0.72, 1
            )
            bar.layer().setBackgroundColor_(color.CGColor())
        cover.setHidden_(phase not in {"transition", "occluded"})
        cover.setFrame_(F.NSMakeRect(0, 0, 870 if phase == "transition" else 630, 510))
        win.display()

    paint("EXPORT COMPLETE", 1, "ready")
    win.orderBack_(None)
    deck = schedule(pages)
    start = 0.0
    last = None
    timeline = []

    class ArtifactTimer(F.NSObject):
        def tick_(self, timer):
            nonlocal start, last
            if pipe.poll():
                cmd = pipe.recv()
                if cmd == "events":
                    pipe.send(timeline)
                    return
                start = time.monotonic() if cmd == "deck" else 0.0
                last = None
                if not start:
                    paint(cmd, 1, "ready")
                pipe.send(win.windowNumber())
            if start:
                elapsed = time.monotonic() - start
                index = min(len(deck) - 1, int(elapsed / dwell))
                age = elapsed - index * dwell
                phase = "ready"
                if index and age < 0.3:
                    phase = "transition"
                elif index % 5 == 1 and age < 0.75:
                    phase = "occluded"
                elif index % 5 == 2 and age < 0.75:
                    phase = "animation"
                if last != (index, phase):
                    last = (index, phase)
                    paint("deck", deck[index], phase)
                    timeline.append(dict(page=deck[index], phase=phase, at_s=round(elapsed, 3)))

    timer = ArtifactTimer.alloc().init()
    F.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
        0.03, timer, "tick:", None, True
    )
    app.run()


def score_catch(result: CatchResult, pages: int) -> dict:
    """Score persisted Markdown and decodable PNGs, independent of model confidence."""
    notes = result.notes_path.read_text() if result.notes_path.exists() else ""
    sections = notes.split("## #")[1:]
    counts = Counter()
    invalid, rows = [], []
    for entry in result.saved:
        image = entry.image_path
        matches = [s for s in sections if f"]({image.name})" in s]
        text = matches[0].partition("### Extracted Text")[2].partition("\n")[2] if len(matches) == 1 else ""
        text = "\n".join(row for row in text.splitlines() if "APUS Artifact QA" not in row)
        markers = {int(v) - 7000 for v in re.findall(r"(?<!\w)7\d{3}(?!\w)", text)}
        page = next(iter(markers)) if len(markers) == 1 else 0
        try:
            with Image.open(image, formats=["PNG"]) as artifact:
                artifact.load()
        except (OSError, ValueError):
            page = 0
        bilingual = bool(re.search("[一-鿿]", text) and re.search("[A-Za-z]{4}", text))
        if 1 <= page <= pages and bilingual:
            counts[page] += 1
        else:
            invalid.append(entry.index)
        rows.append(dict(image=image.name, page=page, bilingual=bilingual, model_ms=round(entry.reflex_ms)))
    missing = sorted(set(range(1, pages + 1)) - counts.keys())
    duplicates = sorted(page for page, count in counts.items() if count > 1)
    return dict(
        passed=not (missing or duplicates or invalid or result.ocr_gaps) and len(sections) == pages,
        expected=pages,
        saved=len(rows),
        missing=missing,
        duplicates=duplicates,
        invalid=invalid,
        checks=result.checks,
        skipped_static=result.skipped_static,
        suppressed_duplicates=result.skipped_duplicate,
        ocr_gaps=result.ocr_gaps,
        rows=rows,
    )


def watch_export(client, cfg, wid, command, output):
    sample = io.BytesIO()
    Image.new("RGB", (100, 80), "green").save(sample, format="PNG")
    data = sample.getvalue()

    def trial(case):
        command("EXPORT COMPLETE")
        path = output / f"{case}.png"
        if case == "old":
            path.write_bytes(data)
        events, notices = [], []

        def observe(line):
            # The synthetic exporter starts after Watch takes its baseline.
            if not events and case != "old":
                path.write_bytes(data[: len(data) // 2] if case == "partial_then_failed" else data)
            events.append(line)
            if case == "partial_then_failed" and line.startswith("[watch #1]"):
                command("EXPORT FAILED")

        result = run_watch(
            client,
            cfg,
            window_query=str(wid),
            condition="The display reads EXPORT COMPLETE",
            verify_file=path,
            failure_text="EXPORT FAILED",
            max_checks=3,
            interval=0.25,
            once=case != "partial_then_failed",
            notify_fn=lambda title, msg, **kw: notices.append(msg),
            log=observe,
            dry_run=True,
            allow_mouse=False,
            show_halo=False,
        )
        if case == "partial_then_failed":
            ok = (
                result.failed
                and result.checks > 1
                and len(notices) == 1
                and "EXPORT FAILED" in notices[0]
                and any("incomplete" in event.lower() for event in events)
            )
        else:
            ok = not result.failed and result.trigger_prob >= 0.7 and len(notices) == int(case == "new")
        ok = ok and not result.action_taken and result.triggered == result.file_verified == (case == "new")
        return dict(
            case=case,
            passed=ok,
            reason=result.reason,
            notifications=len(notices),
            triggered=result.triggered,
            verified=result.file_verified,
            events=events,
        )

    rows = [trial(case) for case in ("old", "partial_then_failed", "new")]
    return dict(passed=all(row["passed"] for row in rows), rows=rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("watch", "catch", "all"), default="all")
    parser.add_argument("--pages", type=int, default=30)
    parser.add_argument("--dwell", type=float, default=6)
    parser.add_argument("--output", type=Path, required=True, help="A new directory")
    parser.add_argument("--allow-configured-endpoint", action="store_true")
    args = parser.parse_args()
    if not (1 <= args.pages <= 30 and 2 <= args.dwell <= 60):
        parser.error("Require 1–30 pages and 2–60 seconds per page")
    cfg = load_config() if args.allow_configured_endpoint else Config()
    if cfg.backend != "remote":
        parser.error("Requires the APUS decision backend")
    cfg.stream_capture = True
    client = make_client(cfg)
    args.output.mkdir(parents=True, exist_ok=False)
    title = "APUS Artifact QA " + uuid.uuid4().hex[:10]
    ctx = multiprocessing.get_context("spawn")
    pipe, child = ctx.Pipe()
    proc = ctx.Process(target=fixture, args=(child, title, args.pages, args.dwell), daemon=True)
    proc.start()
    child.close()
    report = dict(model=cfg.reflex_model, configured_endpoint=args.allow_configured_endpoint, passed=False)
    results = []

    def command(scene):
        pipe.send(scene)
        if not pipe.poll(10):
            raise TimeoutError("Synthetic fixture did not respond")
        reply = pipe.recv()
        if scene == "events":
            return reply
        time.sleep(0.3)
        target = find_window(str(reply))
        if not target or target.pid != proc.pid or target.title != title:
            raise RuntimeError("Fixture ownership check failed")
        return reply

    try:
        if args.mode != "catch":
            wid = command("EXPORT COMPLETE")
            report["watch"] = watch_export(client, cfg, wid, command, args.output)
            results.append(report["watch"]["passed"])
        if args.mode != "watch":
            wid = command("deck")
            start = time.monotonic()
            result = run_catch(
                client,
                cfg,
                window_query=str(wid),
                out_dir=args.output / "archive",
                interval=0.3,
                max_seconds=args.dwell * len(schedule(args.pages)),
                notify=False,
            )
            elapsed = time.monotonic() - start
            events = command("events")
            score = score_catch(result, args.pages)
            score["passed"] &= [e["page"] for e in events if e["phase"] == "ready"] == schedule(args.pages)
            report["catch"] = dict(**score, elapsed_s=round(elapsed, 2), dwell_s=args.dwell, events=events)
            results.append(score["passed"])
        report["passed"] = all(results)
    except Exception as exc:
        report["error"] = type(exc).__name__
    finally:
        proc.terminate()
        proc.join(3)
        if proc.is_alive():
            proc.kill()
            proc.join()
        pipe.close()
        path = args.output / "report.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        print(f"passed={report['passed']} report={path}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
