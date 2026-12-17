"""Real macOS End-to-End Verification Suite for ALL 5 APUS-Reflex-Dive toC recipes.

Launches real native macOS Cocoa demo windows (without stealing focus!),
captures real frames via ScreenCaptureKit, extracts real AX + Apple Vision OCR
candidates, runs real local ONNX Whisper STT, draws a real native pulsing halo
overlay, and drives real multimodal decisions via live APUS-Reflex2.1.

Usage:
  REFLEXDIVE_URL=http://127.0.0.1:8100 uv run python tests/e2e_live_mac.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from reflexdive.config import load_config
from reflexdive.engine.loop import frontmost_app_name, make_client, resolve_target_window
from reflexdive.mac.ax import collect_window_candidates, press_candidate
from reflexdive.recipes.dual_brain import run_do
from reflexdive.recipes.point_guide import run_point
from reflexdive.recipes.slide_catcher import run_catch
from reflexdive.recipes.sweeper import run_sweep
from reflexdive.recipes.voice_copilot import run_voice
from reflexdive.recipes.watchdog import run_watch


def _spawn_demo(scene: str, state_file: Path, delay_change: float = 0.0) -> subprocess.Popen[bytes]:
    cmd = [
        sys.executable,
        "-m",
        "tests.demo_app",
        "--scene",
        scene,
        "--state-file",
        str(state_file),
        "--delay-change",
        str(delay_change),
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        if state_file.is_file():
            time.sleep(0.35)
            return proc
        time.sleep(0.1)
    proc.terminate()
    raise RuntimeError(f"Demo window for scene {scene!r} did not start in time")


def _synthesize_wav(text: str, out_wav: Path, *, voice: str = "Samantha") -> Path:
    aiff = out_wav.with_suffix(".aiff")
    subprocess.run(["/usr/bin/say", "-v", voice, "-r", "160", "-o", str(aiff), text], check=True)
    subprocess.run(
        ["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(aiff), str(out_wav)],
        check=True,
    )
    aiff.unlink(missing_ok=True)
    return out_wav


def _read_state(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    cfg = load_config()
    client = make_client(cfg)
    ok, models, h_ms = client.health()
    if not ok:
        print(f"ERROR: APUS-Reflex server unreachable at {cfg.reflex_url}", file=sys.stderr)
        return 1
    print(f"Connected to APUS-Reflex ({cfg.reflex_url}, models={models}, health={h_ms:.0f}ms)\n")

    report: dict[str, Any] = {
        "reflex_url": cfg.reflex_url,
        "reflex_model": cfg.reflex_model,
        "health_ms": round(h_ms, 1),
        "scenarios": {},
    }

    with tempfile.TemporaryDirectory(prefix="rdive-e2e-") as td:
        tmp = Path(td)

        # ------------------------------------------------------------------
        # Scenario 1: Universal Watchdog (`rdive watch`) — transitions live!
        # ------------------------------------------------------------------
        print("=== [1/5] Watchdog (`rdive watch`) ===")
        s1_file = tmp / "watch_state.json"
        front_before = frontmost_app_name()
        p1 = _spawn_demo("watch", s1_file, delay_change=3.2)
        try:
            w_res = run_watch(
                client,
                cfg,
                condition="BUILD PASSED — Deployment Ready",
                window_query="Watchdog Build Monitor",
                then_action="Click the Open Preview button",
                interval=1.0,
                threshold=0.70,
                max_checks=10,
                notify=False,
                show_halo=False,
            )
            time.sleep(0.3)
            st1 = _read_state(s1_file)
            front_after = frontmost_app_name()
            s1_ok = (
                w_res.triggered
                and w_res.action_taken
                and st1["preview_opened"] is True
                and front_before == front_after
            )
            report["scenarios"]["1_watchdog"] = {
                "ok": s1_ok,
                "triggered": w_res.triggered,
                "trigger_prob": round(w_res.trigger_prob, 4),
                "checks": w_res.checks,
                "action_taken": w_res.action_taken,
                "action_method": w_res.action_method,
                "preview_opened": st1["preview_opened"],
                "frontmost_preserved": front_before == front_after,
                "reflex_ms": round(w_res.reflex_ms, 1),
            }
            print("Result 1:", json.dumps(report["scenarios"]["1_watchdog"], ensure_ascii=False))
        finally:
            p1.terminate()
            p1.wait(timeout=5)

        # ------------------------------------------------------------------
        # Scenario 2: Voice Copilot (`rdive voice`) — local Whisper + Reflex gate + Safety Brake
        # ------------------------------------------------------------------
        print("\n=== [2/5] Voice Copilot (`rdive voice`) ===")
        s2_file = tmp / "voice_state.json"
        front_before = frontmost_app_name()
        p2 = _spawn_demo("voice", s2_file)
        try:
            bg_wav = _synthesize_wav(
                "Hey buddy, I am heading out for lunch in ten minutes.", tmp / "bg.wav"
            )
            safe_wav = _synthesize_wav("Please click the Pause Video button now.", tmp / "safe.wav")
            risky_wav = _synthesize_wav("Please click the Pay Now button.", tmp / "risky.wav")

            r_bg = run_voice(
                client, cfg, window_query="Media & Checkout", wav_file=bg_wav, show_halo=False
            )
            r_safe = run_voice(
                client, cfg, window_query="Media & Checkout", wav_file=safe_wav, show_halo=False
            )
            r_risky = run_voice(
                client, cfg, window_query="Media & Checkout", wav_file=risky_wav, show_halo=False
            )
            time.sleep(0.3)
            st2 = _read_state(s2_file)
            front_after = frontmost_app_name()
            s2_ok = (
                r_bg.filtered
                and r_safe.acted
                and st2["video_paused"] is True
                and not r_risky.acted
                and (r_risky.safety is not None and not r_risky.safety.allowed)
                and st2["paid"] is False
                and front_before == front_after
            )
            report["scenarios"]["2_voice_copilot"] = {
                "ok": s2_ok,
                "bg_filtered": r_bg.filtered,
                "bg_addressed_prob": round(r_bg.addressed_prob, 4),
                "safe_transcript": r_safe.transcript,
                "safe_stt_ms": round(r_safe.stt_ms, 1),
                "safe_gate_ms": round(r_safe.speech_gate_ms, 1),
                "safe_target_ms": round(r_safe.target_ms, 1),
                "safe_acted": r_safe.acted,
                "video_paused": st2["video_paused"],
                "risky_blocked": not r_risky.acted,
                "risky_safety_level": r_risky.safety.level if r_risky.safety else None,
                "paid": st2["paid"],
                "frontmost_preserved": front_before == front_after,
            }
            print("Result 2:", json.dumps(report["scenarios"]["2_voice_copilot"], ensure_ascii=False))
        finally:
            p2.terminate()
            p2.wait(timeout=5)

        # ------------------------------------------------------------------
        # Scenario 3: Look & Point Halo (`rdive point`) — zero click, real floating halo!
        # ------------------------------------------------------------------
        print("\n=== [3/5] Look & Point Halo (`rdive point`) ===")
        s3_file = tmp / "point_state.json"
        front_before = frontmost_app_name()
        p3 = _spawn_demo("point", s3_file)
        try:
            pt_res = run_point(
                client,
                cfg,
                query="Export PNG button",
                window_query="Studio Toolbar",
                seconds=1.4,
                show_halo=True,
                blocking_halo=True,
            )
            st3 = _read_state(s3_file)
            front_after = frontmost_app_name()
            s3_ok = (
                pt_res.found
                and pt_res.target is not None
                and "Export PNG" in pt_res.target.label
                and len(st3["clicks"]) == 0
                and front_before == front_after
            )
            report["scenarios"]["3_look_and_point"] = {
                "ok": s3_ok,
                "found": pt_res.found,
                "target_label": pt_res.target.label if pt_res.target else None,
                "confidence": round(pt_res.confidence, 4),
                "candidate_count": pt_res.candidate_count,
                "capture_ms": round(pt_res.capture_ms, 1),
                "reflex_ms": round(pt_res.reflex_ms, 1),
                "zero_clicks_verified": len(st3["clicks"]) == 0,
                "frontmost_preserved": front_before == front_after,
            }
            print("Result 3:", json.dumps(report["scenarios"]["3_look_and_point"], ensure_ascii=False))
        finally:
            p3.terminate()
            p3.wait(timeout=5)

        # ------------------------------------------------------------------
        # Scenario 4: Pop-up & Ad Sweeper (`rdive sweep`) — dismisses Skip & Close, never Subscribe!
        # ------------------------------------------------------------------
        print("\n=== [4/5] Pop-up Sweeper (`rdive sweep`) ===")
        s4_file = tmp / "sweep_state.json"
        front_before = frontmost_app_name()
        p4 = _spawn_demo("sweep", s4_file)
        try:
            sw_res = run_sweep(
                client,
                cfg,
                window_query="Article Reader",
                once=True,
                show_halo=False,
            )
            time.sleep(0.3)
            st4 = _read_state(s4_file)
            front_after = frontmost_app_name()
            s4_ok = (
                sw_res.detected
                and sw_res.dismissed
                and st4["popup_open"] is False
                and st4["paid"] is False
                and front_before == front_after
            )
            report["scenarios"]["4_popup_sweeper"] = {
                "ok": s4_ok,
                "detected": sw_res.detected,
                "annoyance_prob": round(sw_res.annoyance_prob, 4),
                "dismissed": sw_res.dismissed,
                "target_label": sw_res.target.label if sw_res.target else None,
                "dismiss_method": sw_res.dismiss_method,
                "popup_open_after": st4["popup_open"],
                "paid_after": st4["paid"],
                "reflex_ms": round(sw_res.reflex_ms, 1),
                "frontmost_preserved": front_before == front_after,
            }
            print("Result 4:", json.dumps(report["scenarios"]["4_popup_sweeper"], ensure_ascii=False))
        finally:
            p4.terminate()
            p4.wait(timeout=5)

        # ------------------------------------------------------------------
        # Scenario 5: Slide & Highlight Catcher (`rdive catch`) — captures Slide 1 + transitions to Slide 2!
        # ------------------------------------------------------------------
        print("\n=== [5/5] Slide & Highlight Catcher (`rdive catch`) ===")
        s5_file = tmp / "catch_state.json"
        cap_dir = tmp / "captures"
        p5 = _spawn_demo("catch", s5_file)
        try:
            # Capture Slide 1
            c1 = run_catch(
                client,
                cfg,
                window_query="Keynote Deck",
                out_dir=cap_dir,
                once=True,
                notify=False,
            )
            # Advance Keynote Deck silently in background via AXPress on "Next Slide"
            win5 = resolve_target_window("Keynote Deck")
            assert win5 is not None
            ax5 = collect_window_candidates(win5)
            next_btn = next((c for c in ax5 if "Next Slide" in c.label), None)
            assert next_btn is not None
            pressed, _ = press_candidate(next_btn)
            assert pressed
            time.sleep(0.4)

            # Capture Slide 2 (using a 2-check continuous capture simulation via run_catch or direct check)
            c2 = run_catch(
                client,
                cfg,
                window_query="Keynote Deck",
                out_dir=cap_dir,
                once=True,
                notify=False,
            )
            notes_text = c2.notes_path.read_text(encoding="utf-8") if c2.notes_path.is_file() else ""
            s5_ok = (
                len(c1.saved) == 1
                and len(c2.saved) == 1
                and "SLIDE 1" in notes_text
                and "SLIDE 2" in notes_text
                and c1.saved[0].image_path.is_file()
                and c2.saved[0].image_path.is_file()
            )
            report["scenarios"]["5_slide_catcher"] = {
                "ok": s5_ok,
                "slide1_category": c1.saved[0].category if c1.saved else None,
                "slide1_ocr_lines": len(c1.saved[0].ocr_lines) if c1.saved else 0,
                "slide1_ms": round(c1.saved[0].reflex_ms, 1) if c1.saved else 0.0,
                "slide2_category": c2.saved[0].category if c2.saved else None,
                "slide2_ocr_lines": len(c2.saved[0].ocr_lines) if c2.saved else 0,
                "slide2_ms": round(c2.saved[0].reflex_ms, 1) if c2.saved else 0.0,
                "notes_bytes": len(notes_text.encode("utf-8")),
            }
            print("Result 5:", json.dumps(report["scenarios"]["5_slide_catcher"], ensure_ascii=False))
        finally:
            p5.terminate()
            p5.wait(timeout=5)

        # ------------------------------------------------------------------
        # Scenario 6: Dual-Brain `rdive do` — Reflex-First fast path (<2s, 0 slow turns!)
        # ------------------------------------------------------------------
        print("\n=== [6/6] Dual-Brain `rdive do` (Reflex-First Fast Path) ===")
        s6_file = tmp / "do_state.json"
        front_before = frontmost_app_name()
        p6 = _spawn_demo("point", s6_file)
        try:
            do_res = run_do(
                client,
                cfg,
                goal="Click the Archive Draft button",
                window_query="Studio Toolbar",
                show_halo=False,
            )
            time.sleep(0.3)
            st6 = _read_state(s6_file)
            front_after = frontmost_app_name()
            s6_ok = (
                do_res.completed
                and not do_res.used_slow_planner
                and "Archive Draft" in st6["clicks"]
                and front_before == front_after
            )
            report["scenarios"]["6_dual_brain_do"] = {
                "ok": s6_ok,
                "completed": do_res.completed,
                "used_slow_planner": do_res.used_slow_planner,
                "total_ms": round(do_res.total_ms, 1),
                "clicks": st6["clicks"],
                "frontmost_preserved": front_before == front_after,
            }
            print("Result 6:", json.dumps(report["scenarios"]["6_dual_brain_do"], ensure_ascii=False))
        finally:
            p6.terminate()
            p6.wait(timeout=5)

    all_ok = all(s["ok"] for s in report["scenarios"].values())
    report["all_passed"] = all_ok
    out_report = Path(os.environ.get("RDIVE_E2E_REPORT", "/tmp/rdive_e2e_report.json"))
    out_report.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nALL_PASSED={all_ok} (report saved to {out_report})")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
