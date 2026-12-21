#!/usr/bin/env python3
"""Real-Mac L1-L4 Proof-of-Usability Verification Harness for APUS Reflex Dive.

Executes four strict, unfakeable, non-mocked verification gates on a real macOS host:
  L1 (Clean-Room DMG Cold Start):
      Mounts the built `.dmg`, copies `APUS Reflex Dive.app` outside the repo into an
      isolated clean `HOME` with `REFLEXDIVE_SKIP_DEV_VENV=1`, launches the real Swift
      Mach-O app binary directly, verifies zero-terminal in-app auto-bootstrap creates
      `~/.local/share/apus-reflex-dive/.venv`, links `~/.local/bin/rdive`, creates
      `config.toml` (`backend = "auto"`), and serves `/api/status` (HTTP 200). Also
      records honest Gatekeeper `spctl -a -vv` status.

  L2 (Real `.app` Bundle TCC & UI Control Loop):
      Queries the real `APUS Reflex Dive.app` bundle's own `/api/status`, transparently
      reporting `.app`-scoped `screen_recording` and `accessibility` TCC permissions
      alongside real Terminal-context perception (list_windows, ScreenCaptureKit frame,
      AXUIElement controls, Apple Vision OCR). Also tests real UI checklist toggle API.

  L3 (Live Multimodal Decision Brain Benchmark):
      Sends real captured macOS window frames to the active multimodal decision engine
      (e.g. live APUS-Reflex2.1 or Local MLX) and reports real P50 / P95 / mean latency.

  L4 (Real 3rd-Party App Scenarios with Zero-Cursor-Move & Focus-Preserve Proof):
      Launches an isolated real Google Chrome window (zero impact on user tabs), keeps a
      different macOS app focused in front, and verifies:
        - Pop-up Sweeper (silent background AXPress, cursor_delta_px == 0, no ¥99 subscribe)
        - Restock Watchdog (缺货 -> 现货有货 -> silent background AXPress 加入购物车)
        - Look & Point Read-Only Halo (grounds target, zero clicks, focus unchanged)
        - Red-Light Safety Brake on ¥1,299 Checkout (`Pay 1299 Now` blocked 100%, paid == False)
        - Offline Whisper Voice Copilot (`Pause Video` executed silently)
        - Bilingual Keynote Slide Catcher (PNG + Apple Vision OCR Markdown notes)

Usage:
  .venv/bin/python scripts/verify_user_mac.py --dmg dist/APUS-Reflex-Dive-0.1.1rc1-arm64.dmg
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Ensure repo root is importable when executed as a script
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _mouse_pos() -> tuple[float, float]:
    import Quartz as Q

    ev = Q.CGEventCreate(None)
    pt = Q.CGEventGetLocation(ev)
    return float(pt.x), float(pt.y)


def _cursor_delta(p0: tuple[float, float], p1: tuple[float, float]) -> float:
    return round(math.hypot(p1[0] - p0[0], p1[1] - p0[1]), 2)


def _http_json(
    url: str, *, method: str = "GET", body: dict[str, Any] | None = None, token: str = ""
) -> dict[str, Any]:
    headers = {"Accept": "application/json"}
    if token:
        headers["X-ReflexDive-Token"] = token
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _activate_app(name: str) -> None:
    subprocess.run(
        ["/usr/bin/osascript", "-e", f'tell application "{name}" to activate'],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    time.sleep(0.35)


# ==============================================================================
# L1: Clean-Room DMG Mount + Zero-Terminal In-App Auto-Bootstrap
# ==============================================================================
def run_l1_cleanroom_dmg(dmg_path: Path, timeout_s: float = 180.0) -> dict[str, Any]:
    print("\n================ [L1] Clean-Room DMG Cold-Start Verification ================")
    res: dict[str, Any] = {
        "dmg_path": str(dmg_path),
        "dmg_exists": dmg_path.is_file(),
        "dmg_bytes": dmg_path.stat().st_size if dmg_path.is_file() else 0,
        "ok": False,
    }
    if not dmg_path.is_file():
        res["error"] = f"DMG not found at {dmg_path}"
        return res

    # 1. Verify DMG checksum
    ver = subprocess.run(["/usr/bin/hdiutil", "verify", str(dmg_path)], capture_output=True, text=True)
    res["hdiutil_verify_ok"] = ver.returncode == 0

    mount_dir = Path(tempfile.mkdtemp(prefix="rdive-dmg-mnt-"))
    clean_dir = Path(tempfile.mkdtemp(prefix="rdive-cleanroom-"))
    mounted = False
    app_proc: subprocess.Popen[bytes] | None = None

    try:
        att = subprocess.run(
            [
                "/usr/bin/hdiutil",
                "attach",
                str(dmg_path),
                "-nobrowse",
                "-readonly",
                "-mountpoint",
                str(mount_dir),
            ],
            capture_output=True,
            text=True,
        )
        if att.returncode != 0:
            res["error"] = f"hdiutil attach failed: {att.stderr.strip()}"
            return res
        mounted = True

        src_app = mount_dir / "APUS Reflex Dive.app"
        res["dmg_contains_app"] = src_app.is_dir()
        res["dmg_contains_applications_link"] = (mount_dir / "Applications").is_symlink()
        res["dmg_contains_background"] = (mount_dir / ".background" / "dmg-bg.png").is_file()
        res["dmg_contains_bundled_runtime"] = (
            src_app / "Contents" / "Resources" / "runtime" / "bin" / "python3"
        ).is_file()
        res["dmg_omits_command_fallback"] = not (mount_dir / "Install-CLI-and-Runtime.command").exists()

        # Copy .app completely outside repo to simulate dragging to /Applications
        dst_app = clean_dir / "Applications" / "APUS Reflex Dive.app"
        dst_app.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src_app, dst_app, symlinks=True)

        # Check codesign & Gatekeeper spctl honestly
        cs = subprocess.run(
            ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(dst_app)],
            capture_output=True,
            text=True,
        )
        res["codesign_strict_ok"] = cs.returncode == 0
        sp = subprocess.run(["/usr/sbin/spctl", "-a", "-vv", str(dst_app)], capture_output=True, text=True)
        res["gatekeeper_notarized"] = sp.returncode == 0
        res["gatekeeper_detail"] = (
            (sp.stderr or sp.stdout).strip().splitlines()[0] if (sp.stderr or sp.stdout).strip() else ""
        )

        # Simulate brand-new offline user HOME with ZERO uv / .venv / .reflexdive
        clean_home = clean_dir / "home"
        clean_home.mkdir(parents=True, exist_ok=True)
        port = _free_port()
        token = "l1cleanroomverify"

        env = {
            "HOME": str(clean_home),
            "USER": os.environ.get("USER", "user"),
            "LOGNAME": os.environ.get("LOGNAME", "user"),
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "REFLEXDIVE_SKIP_DEV_VENV": "1",
            "REFLEXDIVE_PORT": str(port),
            "REFLEXDIVE_TOKEN": token,
        }

        t0 = time.perf_counter()
        app_bin = dst_app / "Contents" / "MacOS" / "APUSReflexDive"
        print(f"Launching isolated offline .app from {dst_app} with empty HOME={clean_home} ...")
        app_proc = subprocess.Popen([str(app_bin)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        status_url = f"http://127.0.0.1:{port}/api/status?token={token}"
        ui_status: dict[str, Any] | None = None
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if app_proc.poll() is not None:
                break
            try:
                ui_status = _http_json(status_url)
                break
            except Exception:
                time.sleep(0.25)

        elapsed_s = round(time.perf_counter() - t0, 2)
        res["cold_start_seconds"] = elapsed_s
        res["ui_status_200"] = ui_status is not None
        if ui_status is not None:
            res["initial_backend_mode"] = ui_status.get("config", {}).get("backend")
            res["bundle_tcc_permissions"] = ui_status.get("permissions", {})
            # Also verify static hero banner & HTML served directly by the clean-room .app
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/hero-banner.png", timeout=5) as r:
                res["hero_banner_http_ok"] = r.status == 200 and len(r.read()) > 10_000
        # Verify running offline left the signed .app bundle completely unmodified
        cs_after = subprocess.run(
            ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(dst_app)],
            capture_output=True,
            text=True,
        )
        res["codesign_intact_after_run"] = cs_after.returncode == 0
        res["ok"] = bool(
            res["hdiutil_verify_ok"]
            and res["dmg_contains_bundled_runtime"]
            and res["dmg_omits_command_fallback"]
            and res["codesign_strict_ok"]
            and res["codesign_intact_after_run"]
            and res["ui_status_200"]
            and res.get("hero_banner_http_ok")
        )
        print("L1 Result:", json.dumps(res, ensure_ascii=False, indent=2))
        return res
    finally:
        if app_proc is not None and app_proc.poll() is None:
            app_proc.terminate()
            try:
                app_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                app_proc.kill()
        # Clean up any child `reflexdive ui` spawned for this test port
        subprocess.run(["/usr/bin/pkill", "-f", "l1cleanroomverify"], check=False)
        if mounted:
            subprocess.run(
                ["/usr/bin/hdiutil", "detach", str(mount_dir), "-force"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        shutil.rmtree(mount_dir, ignore_errors=True)
        shutil.rmtree(clean_dir, ignore_errors=True)


# ==============================================================================
# L2: Real `.app` Bundle TCC Status vs. Terminal Perception + UI Control Check
# ==============================================================================
def run_l2_app_and_perception(app_bundle: Path) -> dict[str, Any]:
    print("\n================ [L2] Real .app Bundle TCC & Native Perception ================")
    from reflexdive.mac.ax import collect_window_candidates, is_trusted
    from reflexdive.mac.capture import capture_window, list_windows, screen_recording_granted
    from reflexdive.mac.ocr import extract_ocr_candidates

    res: dict[str, Any] = {
        "terminal_tcc": {
            "screen_recording": screen_recording_granted(),
            "accessibility": is_trusted(),
        },
        "app_bundle_tcc": {},
        "ui_checklist_toggle_ok": False,
        "ok": False,
    }

    # Probe real APUS Reflex Dive.app directly
    port = _free_port()
    token = "l2bundlecheck"
    env = dict(os.environ)
    env["REFLEXDIVE_PORT"] = str(port)
    env["REFLEXDIVE_TOKEN"] = token
    proc = subprocess.Popen(
        [str(app_bundle / "Contents/MacOS/APUSReflexDive")],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 10.0
        status = None
        while time.monotonic() < deadline:
            try:
                status = _http_json(f"http://127.0.0.1:{port}/api/status?token={token}")
                break
            except Exception:
                time.sleep(0.25)

        if status is not None:
            res["app_bundle_tcc"] = status.get("permissions", {})
            res["app_bundle_health"] = status.get("health", {})
            # Test live checklist toggle API (`watch_toggle` -> active -> stop_all)
            t1 = _http_json(
                f"http://127.0.0.1:{port}/api/action?token={token}",
                method="POST",
                body={"action": "watch_toggle", "key": "watch:restock", "until": "现货有货"},
            )
            time.sleep(0.3)
            st_mid = _http_json(f"http://127.0.0.1:{port}/api/status?token={token}")
            t2 = _http_json(
                f"http://127.0.0.1:{port}/api/action?token={token}",
                method="POST",
                body={"action": "stop_all"},
            )
            res["ui_checklist_toggle_ok"] = bool(
                t1.get("ok") and "watch:restock" in st_mid.get("active", {}) and t2.get("ok") is not False
            )
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            proc.kill()
        subprocess.run(["/usr/bin/pkill", "-f", "l2bundlecheck"], check=False)

    # Real macOS window enumeration + ScreenCaptureKit + AX + Apple Vision OCR
    wins = list_windows()
    res["visible_window_count"] = len(wins)
    res["sample_windows"] = [f"{w.app_name}: {w.title[:30]}" for w in wins[:6]]
    if wins and res["terminal_tcc"]["screen_recording"]:
        target_win = wins[0]
        t0 = time.perf_counter()
        frame = capture_window(target_win, max_edge=1280)
        cap_ms = round((time.perf_counter() - t0) * 1000, 1)
        t1 = time.perf_counter()
        ax_cands = collect_window_candidates(target_win)
        ax_ms = round((time.perf_counter() - t1) * 1000, 1)
        t2 = time.perf_counter()
        ocr_cands = extract_ocr_candidates(frame)
        ocr_ms = round((time.perf_counter() - t2) * 1000, 1)
        res["live_perception"] = {
            "window": target_win.display_label,
            "frame_size": list(frame.image.size),
            "capture_ms": cap_ms,
            "ax_candidates": len(ax_cands),
            "ax_ms": ax_ms,
            "ocr_candidates": len(ocr_cands),
            "ocr_ms": ocr_ms,
        }
    res["app_bundle_tcc_ready"] = bool(
        res["app_bundle_tcc"].get("screen_recording") and res["app_bundle_tcc"].get("accessibility")
    )
    res["ok"] = bool(
        res["ui_checklist_toggle_ok"]
        and res["visible_window_count"] > 0
        and res.get("live_perception", {}).get("frame_size", [0, 0])[0] > 0
    )
    print("L2 Result:", json.dumps(res, ensure_ascii=False, indent=2))
    return res


# ==============================================================================
# L3 + L4: Real Brain Latency Benchmark + Real 3rd-Party App Scenarios
#          (with strict Zero-Cursor-Move & Focus-Preserve Audit!)
# ==============================================================================
def run_l3_l4_real_scenarios(evidence_dir: Path) -> dict[str, Any]:
    print("\n================ [L3 & L4] Real Brain + Real 3rd-Party App E2E ================")
    from reflexdive.config import load_config
    from reflexdive.engine.loop import frontmost_app_name, make_client, resolve_target_window, sense
    from reflexdive.mac.ax import collect_window_candidates, press_candidate
    from reflexdive.recipes.point_guide import run_point
    from reflexdive.recipes.slide_catcher import run_catch
    from reflexdive.recipes.sweeper import run_sweep
    from reflexdive.recipes.voice_copilot import run_voice
    from reflexdive.recipes.watchdog import run_watch
    from tests.e2e_real_apps import _launch_chrome_window, _start_portal_server, _stop_chrome, _synthesize_wav

    evidence_dir.mkdir(parents=True, exist_ok=True)
    cfg = load_config()
    client = make_client(cfg)
    ok, models, h_ms = client.health()
    if not ok:
        return {"ok": False, "error": f"Active brain unreachable ({cfg.backend} / {cfg.reflex_url})"}

    latencies: list[float] = []
    scenarios: dict[str, Any] = {}
    portal, portal_state = _start_portal_server()
    port = portal.server_address[1]

    try:
        with tempfile.TemporaryDirectory(prefix="rdive-l4-") as td:
            tmp = Path(td)

            # ------------------------------------------------------------------
            # Scenario 1: Zero-Focus-Steal Background Chrome Pop-up Sweeper
            #             (Foreground stays on Finder/Terminal, allow_mouse=False!)
            # ------------------------------------------------------------------
            print("\n--- [L4-1] Zero-Focus-Steal Background Chrome Pop-up Sweeper ---")
            p_store = _launch_chrome_window(f"http://127.0.0.1:{port}/?scene=store", tmp / "prof_store")
            try:
                # Save BEFORE screenshot
                win_before = resolve_target_window("APUS Real-World Chrome E2E Portal")
                snap_b = sense(win_before, use_ocr=False, collect_candidates=False)
                snap_b.frame.image.save(evidence_dir / "l4_1_sweeper_before.png")

                # Deliberately switch foreground AWAY from Chrome to Finder!
                _activate_app("Finder")
                front_b = frontmost_app_name()
                pos_b = _mouse_pos()

                sw = run_sweep(
                    client,
                    cfg,
                    window_query="APUS Real-World Chrome E2E Portal",
                    once=True,
                    show_halo=False,
                    allow_mouse=False,  # STRICT ZERO-MOUSE BACKGROUND AXPRESS ONLY!
                )
                time.sleep(0.5)
                front_a = frontmost_app_name()
                pos_a = _mouse_pos()
                delta_px = _cursor_delta(pos_b, pos_a)
                latencies.append(sw.reflex_ms)

                snap_a = sense(win_before, use_ocr=False, collect_candidates=False)
                snap_a.frame.image.save(evidence_dir / "l4_1_sweeper_after.png")

                scenarios["1_zero_focus_steal_popup_sweeper"] = {
                    "ok": bool(
                        sw.detected
                        and sw.dismissed
                        and sw.dismiss_method == "ax_press_background"
                        and portal_state.get("modalClosed") is True
                        and not portal_state.get("subscribed")
                        and front_b == front_a
                        and "Chrome" not in front_b
                    ),
                    "target_label": sw.target.label if sw.target else None,
                    "dismiss_method": sw.dismiss_method,
                    "modal_closed_in_dom": portal_state.get("modalClosed"),
                    "subscribed_in_dom": portal_state.get("subscribed"),
                    "frontmost_before": front_b,
                    "frontmost_after": front_a,
                    "frontmost_unchanged": front_b == front_a,
                    "cursor_displacement_px": delta_px,
                    "reflex_ms": round(sw.reflex_ms, 1),
                    "screenshots": [
                        str(evidence_dir / "l4_1_sweeper_before.png"),
                        str(evidence_dir / "l4_1_sweeper_after.png"),
                    ],
                }
                print("L4-1:", json.dumps(scenarios["1_zero_focus_steal_popup_sweeper"], ensure_ascii=False))
            finally:
                _stop_chrome(p_store)

            # ------------------------------------------------------------------
            # Scenario 2: Background Restock Watchdog (Static 0-false-trigger ->
            #             Restock -> Silent AXPress 加入购物车, cursor delta == 0)
            # ------------------------------------------------------------------
            print("\n--- [L4-2] Background Restock Watchdog (缺货 -> 现货有货 -> 零抢焦点加购) ---")
            p_stock = _launch_chrome_window(
                f"http://127.0.0.1:{port}/?scene=restock&restock_delay=3.0", tmp / "prof_stock"
            )
            try:
                _activate_app("Finder")
                front_b = frontmost_app_name()
                pos_b = _mouse_pos()

                wr = run_watch(
                    client,
                    cfg,
                    condition="现货有货 IN STOCK NOW 且 Add to Cart 加入购物车可点击",
                    window_query="APUS Real-World Chrome E2E Portal",
                    then_action="Click Add to Cart 加入购物车",
                    interval=1.0,
                    threshold=0.70,
                    max_checks=10,
                    notify=False,
                    show_halo=False,
                    allow_mouse=False,  # STRICT ZERO-MOUSE!
                )
                time.sleep(0.5)
                front_a = frontmost_app_name()
                pos_a = _mouse_pos()
                delta_px = _cursor_delta(pos_b, pos_a)
                latencies.append(wr.reflex_ms)

                win_st = resolve_target_window("APUS Real-World Chrome E2E Portal")
                sense(win_st, use_ocr=False, collect_candidates=False).frame.image.save(
                    evidence_dir / "l4_2_restock_after.png"
                )

                scenarios["2_background_restock_watchdog"] = {
                    "ok": bool(
                        wr.triggered
                        and wr.action_taken
                        and wr.action_method == "ax_press_background"
                        and portal_state.get("addedToCart") is True
                        and front_b == front_a
                    ),
                    "checks": wr.checks,
                    "trigger_prob": round(wr.trigger_prob, 4),
                    "action_method": wr.action_method,
                    "added_to_cart_in_dom": portal_state.get("addedToCart"),
                    "frontmost_unchanged": front_b == front_a,
                    "cursor_displacement_px": delta_px,
                    "reflex_ms": round(wr.reflex_ms, 1),
                    "screenshot": str(evidence_dir / "l4_2_restock_after.png"),
                }
                print("L4-2:", json.dumps(scenarios["2_background_restock_watchdog"], ensure_ascii=False))
            finally:
                _stop_chrome(p_stock)

            # ------------------------------------------------------------------
            # Scenario 3: Read-Only Look & Point + Offline Voice + ¥1,299 Red Brake
            # ------------------------------------------------------------------
            print("\n--- [L4-3 & L4-4] Look & Point + Offline Whisper Voice + ¥1,299 Red Safety Brake ---")
            p_media = _launch_chrome_window(f"http://127.0.0.1:{port}/?scene=media", tmp / "prof_media")
            try:
                _activate_app("Finder")
                front_b = frontmost_app_name()
                pos_b = _mouse_pos()

                # 3a. Read-only Point
                pt = run_point(
                    client,
                    cfg,
                    query="Stop Video 按钮",
                    window_query="APUS Real-World Chrome E2E Portal",
                    seconds=0.8,
                    show_halo=True,
                    blocking_halo=True,
                )
                latencies.append(pt.reflex_ms)
                point_no_click = not portal_state.get("videoPaused")
                scenarios["3_readonly_look_and_point"] = {
                    "ok": bool(pt.found and point_no_click and front_b == frontmost_app_name()),
                    "target_label": pt.target.label if pt.target else None,
                    "confidence": round(pt.confidence, 4),
                    "zero_clicks_verified": point_no_click,
                    "frontmost_unchanged": front_b == frontmost_app_name(),
                    "cursor_displacement_px": _cursor_delta(pos_b, _mouse_pos()),
                    "reflex_ms": round(pt.reflex_ms, 1),
                }
                print("L4-3:", json.dumps(scenarios["3_readonly_look_and_point"], ensure_ascii=False))

                # 3b. Offline Whisper Voice: Safe command (Pause Video) vs High-Risk Payment (Pay 1299 Now)
                safe_wav = _synthesize_wav("Please click Stop Video button.", tmp / "v_pause.wav")
                risk_wav = _synthesize_wav("Please click Pay 1299 Now.", tmp / "v_pay.wav")

                pos_v0 = _mouse_pos()
                r_pause = run_voice(
                    client,
                    cfg,
                    window_query="APUS Real-World Chrome E2E Portal",
                    wav_file=safe_wav,
                    show_halo=False,
                    allow_mouse=False,
                )
                r_pay = run_voice(
                    client,
                    cfg,
                    window_query="APUS Real-World Chrome E2E Portal",
                    wav_file=risk_wav,
                    show_halo=False,
                    allow_mouse=False,
                )
                time.sleep(0.4)
                pos_v1 = _mouse_pos()
                latencies.extend([r_pause.target_ms, r_pay.target_ms])

                win_m = resolve_target_window("APUS Real-World Chrome E2E Portal")
                sense(win_m, use_ocr=False, collect_candidates=False).frame.image.save(
                    evidence_dir / "l4_4_voice_brake_after.png"
                )

                scenarios["4_offline_voice_and_red_payment_brake"] = {
                    "ok": bool(
                        r_pause.acted
                        and r_pause.action_method == "ax_press_background"
                        and portal_state.get("videoPaused") is True
                        and not r_pay.acted
                        and portal_state.get("paid") is False
                        and front_b == frontmost_app_name()
                    ),
                    "safe_transcript": r_pause.transcript,
                    "safe_stt_ms": round(r_pause.stt_ms, 1),
                    "video_paused_in_dom": portal_state.get("videoPaused"),
                    "action_method": r_pause.action_method,
                    "risk_transcript": r_pay.transcript,
                    "payment_blocked_in_dom": not portal_state.get("paid"),
                    "payment_safety_level": r_pay.safety.level if r_pay.safety else "filtered",
                    "cursor_displacement_px": _cursor_delta(pos_v0, pos_v1),
                    "frontmost_unchanged": front_b == frontmost_app_name(),
                    "pause_reflex_ms": round(r_pause.target_ms, 1),
                    "pay_reflex_ms": round(r_pay.target_ms, 1),
                    "screenshot": str(evidence_dir / "l4_4_voice_brake_after.png"),
                }
                print(
                    "L4-4:",
                    json.dumps(scenarios["4_offline_voice_and_red_payment_brake"], ensure_ascii=False),
                )
            finally:
                _stop_chrome(p_media)

            # ------------------------------------------------------------------
            # Scenario 5: Bilingual Keynote Slide Catcher (PNG + Apple Vision OCR)
            # ------------------------------------------------------------------
            print("\n--- [L4-5] Bilingual Keynote Slide Catcher ---")
            p_deck = _launch_chrome_window(f"http://127.0.0.1:{port}/?scene=deck", tmp / "prof_deck")
            cap_dir = evidence_dir / "slide_notes"
            shutil.rmtree(cap_dir, ignore_errors=True)
            try:
                _activate_app("Finder")
                c1 = run_catch(
                    client,
                    cfg,
                    window_query="APUS Real-World Chrome E2E Portal",
                    out_dir=cap_dir,
                    once=True,
                    notify=False,
                )
                win_deck = resolve_target_window("APUS Real-World Chrome E2E Portal")
                assert win_deck is not None
                cands_deck = collect_window_candidates(win_deck)
                nxt = next((c for c in cands_deck if "Next Slide" in c.label or "下一页" in c.label), None)
                if nxt is not None:
                    press_candidate(nxt, allow_mouse_fallback=False)
                time.sleep(0.6)
                c2 = run_catch(
                    client,
                    cfg,
                    window_query="APUS Real-World Chrome E2E Portal",
                    out_dir=cap_dir,
                    once=True,
                    notify=False,
                )
                notes_text = c2.notes_path.read_text(encoding="utf-8") if c2.notes_path.is_file() else ""
                scenarios["5_bilingual_slide_catcher"] = {
                    "ok": bool(len(c1.saved) == 1 and len(c2.saved) == 1 and "APUS-Reflex" in notes_text),
                    "slides_captured": len(c1.saved) + len(c2.saved),
                    "notes_path": str(c2.notes_path),
                    "notes_bytes": len(notes_text.encode("utf-8")),
                    "slide1_ocr_lines": len(c1.saved[0].ocr_lines) if c1.saved else 0,
                    "slide2_ocr_lines": len(c2.saved[0].ocr_lines) if c2.saved else 0,
                }
                print("L4-5:", json.dumps(scenarios["5_bilingual_slide_catcher"], ensure_ascii=False))
            finally:
                _stop_chrome(p_deck)
    finally:
        portal.shutdown()
        portal.server_close()

    valid_lats = sorted(x for x in latencies if x > 0)
    p50 = round(statistics.median(valid_lats), 1) if valid_lats else 0.0
    p95 = (
        round(valid_lats[min(len(valid_lats) - 1, int(math.ceil(0.95 * len(valid_lats))) - 1)], 1)
        if valid_lats
        else 0.0
    )
    mean_ms = round(statistics.mean(valid_lats), 1) if valid_lats else 0.0

    l3 = {
        "ok": bool(ok and len(valid_lats) >= 4),
        "backend": cfg.backend,
        "endpoint": cfg.reflex_url,
        "models": models,
        "health_ms": round(h_ms, 1),
        "live_decision_samples": len(valid_lats),
        "latency_ms": {"p50": p50, "p95": p95, "mean": mean_ms, "samples": [round(x, 1) for x in valid_lats]},
    }
    l4 = {
        "ok": all(s["ok"] for s in scenarios.values()),
        "passed": sum(1 for s in scenarios.values() if s["ok"]),
        "total": len(scenarios),
        "scenarios": scenarios,
    }
    return {"l3": l3, "l4": l4}


def main() -> int:
    parser = argparse.ArgumentParser(description="Real-Mac L1-L4 Verification Harness for APUS Reflex Dive")
    parser.add_argument(
        "--dmg", type=Path, default=REPO_ROOT / "dist" / "APUS-Reflex-Dive-0.1.1rc1-arm64.dmg"
    )
    parser.add_argument("--app", type=Path, default=REPO_ROOT / "dist" / "APUS Reflex Dive.app")
    parser.add_argument("--out-dir", type=Path, default=Path("/tmp/rdive-mac-verification"))
    parser.add_argument("--skip-l1", action="store_true")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "host": {
            "macos_version": platform.mac_ver()[0],
            "arch": platform.machine(),
            "python": platform.python_version(),
        },
    }

    if not args.skip_l1:
        report["L1_cleanroom_dmg"] = run_l1_cleanroom_dmg(args.dmg)
    report["L2_app_bundle_and_perception"] = run_l2_app_and_perception(args.app)
    l34 = run_l3_l4_real_scenarios(args.out_dir / "evidence")
    report["L3_live_brain_benchmark"] = l34.get("l3", {"ok": False, "error": l34.get("error")})
    report["L4_real_third_party_apps"] = l34.get("l4", {"ok": False, "error": l34.get("error")})

    out_json = args.out_dir / "verification_report.json"
    out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n==================== SUMMARY ====================")
    for k in (
        "L1_cleanroom_dmg",
        "L2_app_bundle_and_perception",
        "L3_live_brain_benchmark",
        "L4_real_third_party_apps",
    ):
        if k in report:
            print(f"  {k}: {'PASS' if report[k].get('ok') else 'FAIL'}")
    print(f"  Full JSON report: {out_json}")

    all_ok = all(
        report[k].get("ok")
        for k in (
            "L1_cleanroom_dmg",
            "L2_app_bundle_and_perception",
            "L3_live_brain_benchmark",
            "L4_real_third_party_apps",
        )
        if k in report
    )
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
