"""Causal physics simulator, multi-angle view normalizer, audio DSP, and Studio lab tests."""

from __future__ import annotations

import math
from unittest.mock import Mock

import pytest
from PIL import Image

from reflexdive.client.reflex import ReflexResponse
from reflexdive.sim.live_watch import LiveWindowPredictor, list_simulator_plugins
from reflexdive.sim.pipeline import VideoPredictionPipeline, run_multi_angle_benchmark
from reflexdive.sim.roulette import (
    EUROPEAN_WHEEL,
    RouletteParams,
    RouletteSimulator,
    ball_travel_and_speed,
    signed_pocket_distance,
    time_to_drop,
)
from reflexdive.sim.synthetic import generate_synthetic_spin
from reflexdive.sim.video_io import DecodedVideo, analyze_audio_track
from reflexdive.sim.view_normalizer import EllipseModel, ViewNormalizer, fit_ellipse_from_rim_points
from reflexdive.types import Rect, WindowInfo
from reflexdive.ui.server import UIRuntime


def test_closed_form_deceleration_matches_numerical_integration():
    v0, c0, c1, dt_total = 7.2, 0.44, 0.018, 3.5
    delta_exact, v_exact = ball_travel_and_speed(v0, c0, c1, dt_total)

    steps = 10_000
    dt = dt_total / steps
    v = v0
    theta = 0.0
    for _ in range(steps):
        a = -(c0 + c1 * v * v)
        theta += v * dt + 0.5 * a * dt * dt
        v = max(0.0, v + a * dt)

    assert abs(delta_exact - theta) < 1e-3
    assert abs(v_exact - v) < 1e-3

    t_drop = time_to_drop(v0, 2.4, c0, c1)
    _, v_at_drop = ball_travel_and_speed(v0, c0, c1, t_drop)
    assert abs(v_at_drop - 2.4) < 1e-3


def test_ellipse_projection_and_rim_fit_handle_tilted_rotated_views():
    el = EllipseModel(cx=210.5, cy=148.0, rx=135.0, ry=72.0, rot_rad=0.27)
    pts = [el.polar_to_image(2.0 * math.pi * k / 12.0, 1.0) for k in range(12)]
    for idx, (x, y) in enumerate(pts):
        th, rn = el.image_to_polar(x, y)
        expected = (2.0 * math.pi * idx / 12.0) % (2.0 * math.pi)
        assert abs(((th - expected + math.pi) % (2.0 * math.pi)) - math.pi) < 1e-6
        assert abs(rn - 1.0) < 1e-6

    fitted = fit_ellipse_from_rim_points(pts)
    assert abs(fitted.cx - el.cx) < 1e-2
    assert abs(fitted.cy - el.cy) < 1e-2
    assert abs(max(fitted.rx, fitted.ry) - max(el.rx, el.ry)) < 1e-1
    assert abs(min(fitted.rx, fitted.ry) - min(el.rx, el.ry)) < 1e-1


def test_strict_causal_invariant_mutating_future_frames_never_changes_locked_prediction():
    decoded, truth = generate_synthetic_spin(angle_preset="oblique_45", seed=77, bounce_std_override=0.6)
    params = RouletteParams(bounce_std_pockets=0.6, lock_lead_s=4.2, mc_rollouts=400)

    rep_orig, _ = VideoPredictionPipeline(simulator=RouletteSimulator(params)).run_decoded(
        decoded, actual_outcome_hint=str(truth.actual_pocket), actual_drop_t_hint=truth.true_drop_t
    )
    assert rep_orig.locked_prediction is not None
    lock_idx = rep_orig.locked_prediction.frame_index
    assert lock_idx < len(decoded.frames) - 10

    # Replace EVERY frame and audio byte strictly after `t_lock` with blank black frames / silence!
    mutated_frames = []
    for i, (t, img) in enumerate(decoded.frames):
        if i > lock_idx:
            mutated_frames.append((t, Image.new("RGB", img.size, (0, 0, 0))))
        else:
            mutated_frames.append((t, img))
    cut_byte = int(rep_orig.locked_prediction.t_lock * decoded.audio_rate) * 2
    mutated_audio = decoded.audio_pcm[:cut_byte] + (b"\x00" * max(0, len(decoded.audio_pcm) - cut_byte))
    mutated_video = DecodedVideo(
        meta=decoded.meta, frames=mutated_frames, audio_pcm=mutated_audio, audio_rate=decoded.audio_rate
    )

    rep_mut, _ = VideoPredictionPipeline(simulator=RouletteSimulator(params)).run_decoded(
        mutated_video, actual_outcome_hint=str(truth.actual_pocket), actual_drop_t_hint=truth.true_drop_t
    )
    assert rep_mut.locked_prediction == rep_orig.locked_prediction


@pytest.mark.parametrize("angle", ["overhead_90", "oblique_45", "steep_30", "camera_cut"])
def test_multi_angle_and_camera_cut_pipeline_locks_before_drop(angle):
    decoded, truth = generate_synthetic_spin(angle_preset=angle, seed=108, bounce_std_override=0.5)
    params = RouletteParams(bounce_std_pockets=0.6, lock_lead_s=4.5, mc_rollouts=400)
    rep, _ = VideoPredictionPipeline(simulator=RouletteSimulator(params)).run_decoded(
        decoded,
        actual_outcome_hint=str(truth.actual_pocket),
        actual_drop_t_hint=truth.true_drop_t,
    )
    assert rep.locked_prediction is not None, f"Failed to lock for angle={angle}"
    assert rep.actual_lead_s is not None and rep.actual_lead_s >= 0.4
    assert len(rep.locked_prediction.top5) == 5
    assert len(rep.locked_prediction.sector_top3) == 3
    assert len(rep.locked_prediction.sector_top5) == 5
    if angle == "camera_cut":
        assert len(rep.scene_cuts) >= 1


def test_causal_audio_dsp_detects_drop_impulse_without_future_leakage():
    decoded, truth = generate_synthetic_spin(angle_preset="overhead_90", seed=19)
    times = [t for t, _ in decoded.frames]
    feats = analyze_audio_track(decoded.audio_pcm, decoded.audio_rate, times)
    assert len(feats) == len(times)
    # Impulse peak should appear near drop window (within 0.6s after true_drop_t)
    drop_window_imp = [
        f.impulse for t, f in zip(times, feats) if truth.true_drop_t - 0.1 <= t <= truth.true_drop_t + 0.6
    ]
    assert max(drop_window_imp) > 1.8


def test_reflex_pre_lock_gate_and_settled_outcome_calibration():
    decoded, truth = generate_synthetic_spin(angle_preset="overhead_90", seed=55, bounce_std_override=0.4)
    fake_client = Mock()
    # First pre-lock gate says occluded (defer lock), second says clear (allow lock), final reads settled pocket.
    gate_responses = [
        ReflexResponse(
            answers={
                "phase": {"choice": "occluded", "confidence": 0.91, "probabilities": {"occluded": 0.91}},
                "lock_ready": {"noul": 0.12},
            },
            latency_ms=110.0,
            model="APUS-Reflex2.1",
            usage={},
        ),
        ReflexResponse(
            answers={
                "phase": {
                    "choice": "spinning_on_track",
                    "confidence": 0.96,
                    "probabilities": {"spinning_on_track": 0.96},
                },
                "lock_ready": {"noul": 0.94},
            },
            latency_ms=118.0,
            model="APUS-Reflex2.1",
            usage={},
        ),
        ReflexResponse(
            answers={
                "settled_pocket": {
                    "choice": str(truth.actual_pocket),
                    "confidence": 0.89,
                    "probabilities": {str(truth.actual_pocket): 0.89},
                }
            },
            latency_ms=132.0,
            model="APUS-Reflex2.1",
            usage={},
        ),
    ]
    fake_client.ask.side_effect = gate_responses

    params = RouletteParams(bounce_std_pockets=0.6, lock_lead_s=4.5, mc_rollouts=300)
    pipe = VideoPredictionPipeline(
        simulator=RouletteSimulator(params),
        reflex_client=fake_client,
        use_reflex=True,
    )
    rep, _ = pipe.run_decoded(decoded, actual_drop_t_hint=truth.true_drop_t)
    assert rep.locked_prediction is not None
    assert rep.locked_prediction.reflex_lock_prob == pytest.approx(0.94, abs=1e-3)
    assert rep.actual_outcome == str(truth.actual_pocket)
    assert len(rep.reflex_calls) == 3
    assert rep.reflex_calls[0]["phase"] == "occluded"
    assert rep.reflex_calls[1]["phase"] == "spinning_on_track"
    assert rep.reflex_calls[2]["checkpoint"] == "settled_outcome_read"


def test_multi_angle_benchmark_substantially_beats_random_baseline():
    bench = run_multi_angle_benchmark(spins_per_angle=5, bounce_std=0.85)
    ov = bench["online_fitted_simulator"]
    fx = bench["fixed_param_baseline"]
    assert ov["lock_rate"] >= 0.75
    assert ov["top5_acc"] >= 0.35  # >2.5x random 13.5% baseline across all 4 angles
    assert ov["top5_acc"] > fx["top5_acc"]  # online fitting strictly beats uncalibrated fixed-param baseline
    assert ov["mean_lead_s"] >= 2.0
    assert set(bench["per_angle"]) == {"overhead_90", "oblique_45", "steep_30", "camera_cut"}


def test_ui_runtime_sim_upload_and_run_endpoints(tmp_path):
    rt = UIRuntime(auth_token="tok")
    up = rt.save_sim_upload("clip.mp4", b"fake-mp4-bytes")
    assert up["ok"] and rt.get_sim_upload(up["upload_id"]).read_bytes() == b"fake-mp4-bytes"
    with pytest.raises(ValueError):
        rt.save_sim_upload("malware.exe", b"nope")

    res = rt.run_sim_prediction({"preset": "oblique_45", "seed": 21, "params": {"lock_lead_s": 4.2}})
    assert res["ok"]
    assert res["report"]["locked_prediction"] is not None
    assert len(res["previews"]) > 0


def test_european_wheel_geometry_invariants():
    assert len(EUROPEAN_WHEEL) == 37
    assert len(set(EUROPEAN_WHEEL)) == 37
    assert signed_pocket_distance(34, 6) == 1
    assert signed_pocket_distance(34, 17) == -1
    assert (
        ViewNormalizer(manual_outer_points=[(0, 50), (100, 50), (50, 0), (50, 100)])
        .calibrate_from_window([Image.new("RGB", (120, 120), (0, 0, 0))])
        .method
        == "manual_points"
    )


def test_live_window_predictor_streams_simulated_youtube_window_and_locks():
    import time

    assert any(p["id"] == "roulette" for p in list_simulator_plugins())
    decoded, truth = generate_synthetic_spin(angle_preset="oblique_45", seed=88, bounce_std_override=0.5)
    # Place the spinning wheel inside a larger mock YouTube browser viewport with static chrome/sidebar!
    yt_frames = []
    for t, frame in decoded.frames:
        browser = Image.new("RGB", (640, 400), (18, 18, 22))  # static dark YouTube UI + sidebar
        browser.paste(frame, (24, 56))
        yt_frames.append((t, browser))

    idx = {"i": 0}

    def next_sample():
        i = idx["i"]
        if i >= len(yt_frames):
            return None
        idx["i"] = i + 1
        t, img = yt_frames[i]
        return (t, img, b"", 16_000)

    win = WindowInfo(
        999, 1234, "Google Chrome", "com.google.Chrome", "YouTube - Roulette Spin", Rect(0, 0, 640, 400)
    )
    live = LiveWindowPredictor(
        win,
        params=RouletteParams(bounce_std_pockets=0.6, lock_lead_s=4.5, mc_rollouts=200),
        frame_source=next_sample,
        notify_on_lock=False,
    )
    live.start()
    deadline = time.monotonic() + 12.0
    while time.monotonic() < deadline:
        st = live.snapshot()
        if not st["running"] and st["frames_processed"] > 0:
            break
        time.sleep(0.05)
    live.stop()

    final = live.snapshot()
    assert final["error"] is None
    assert final["frames_processed"] == len(yt_frames)
    assert final["geometry"] is not None
    assert final["locked_prediction"] is not None
    first_lock = final["lock_frame"]
    assert first_lock["frame_index"] == final["locked_prediction"]["frame_index"]
    assert first_lock["top5"][0] == final["locked_prediction"]["primary_outcome"]
    assert first_lock["frame_index"] < final["snapshot"]["frame_index"]
    assert len(final["history"]) >= 1
    assert final["preview"].startswith("data:image/jpeg;base64,")


def test_reflex_client_sends_custom_user_agent_and_supports_loop_and_video_fields(monkeypatch):
    from reflexdive.client.reflex import ReflexClient

    captured: dict = {}

    class FakeResp:
        status = 200
        will_close = False

        def read(self):
            return b'{"model":"APUS-Reflex2.1","answers":{"ok":{"noul":0.99}}}'

    class FakeConn:
        def request(self, method, target, body=None, headers=None):
            captured["method"] = method
            captured["target"] = target
            captured["headers"] = dict(headers or {})
            captured["body"] = body

        def getresponse(self):
            return FakeResp()

    client = ReflexClient("https://example.invalid", model="APUS-Reflex2.1", api_key="tok")
    monkeypatch.setattr(client, "_connect", lambda: FakeConn())
    resp = client.ask(
        state="test",
        questions={"ok": {"type": "noul", "instructions": "Ready?"}},
        videos=["data:video/mp4;base64,AAAA"],
        passes=2,
        tau_loop=0.6,
    )
    assert resp.prob("ok") == pytest.approx(0.99)
    assert captured["headers"].get("User-Agent") == "APUS-Reflex-Dive/0.1"
    import json

    payload = json.loads(captured["body"])
    assert payload["videos"] == ["data:video/mp4;base64,AAAA"]
    assert payload["passes"] == 2
    assert payload["tau_loop"] == pytest.approx(0.6)


def test_coreml_letterbox_and_vision_coordinate_inverse_projection():
    from reflexdive.sim.coreml_detector import prepare_square_letterbox_crop, vision_bbox_to_full_frame

    # 1920x1080 image with a wheel ROI at (800, 120, 1400, 620) -> 600x500 crop
    img = Image.new("RGB", (1920, 1080), (15, 20, 28))
    roi = (800.0, 120.0, 1400.0, 620.0)
    sq, rx0, ry0, scale, pad_x, pad_y = prepare_square_letterbox_crop(img, roi, target_size=512)
    assert sq.size == (512, 512)
    assert rx0 == 800.0 and ry0 == 120.0

    # Place a point at exact full-frame (1100, 370) == exact center of the 600x500 ROI -> (0.5, 0.5) in square
    cx, cy, x1, y1, x2, y2 = vision_bbox_to_full_frame(
        0.48,
        0.48,
        0.04,
        0.04,
        target_size=512,
        roi_x0=rx0,
        roi_y0=ry0,
        scale=scale,
        pad_x=pad_x,
        pad_y=pad_y,
        full_w=1920,
        full_h=1080,
    )
    assert cx == pytest.approx(1100.0, abs=1.5)
    assert cy == pytest.approx(370.0, abs=1.5)
    assert x2 > x1 and y2 > y1

    # Verify Vision bottom-left Y inversion: vy_bottom near 0.8 (top of image) -> low full-frame Y!
    _, cy_top, *_ = vision_bbox_to_full_frame(
        0.48,
        0.80,
        0.04,
        0.04,
        target_size=512,
        roi_x0=rx0,
        roi_y0=ry0,
        scale=scale,
        pad_x=pad_x,
        pad_y=pad_y,
        full_w=1920,
        full_h=1080,
    )
    assert cy_top < cy


def test_coreml_hybrid_tracker_rejects_static_glare_and_preserves_causal_lock():
    from reflexdive.sim.coreml_detector import DetectedBox, FrameDetections
    from reflexdive.sim.view_normalizer import DualEllipseGeometry, RouletteFrameTracker

    # Build a synthetic oblique spin and drive tracker through a mock 2-class detector that ALSO injects
    # a persistent static false-positive reflection spot on every frame.
    decoded, truth = generate_synthetic_spin(angle_preset="oblique_45", seed=202, bounce_std_override=0.5)
    w, h = decoded.meta.width, decoded.meta.height
    geom = DualEllipseGeometry(truth.outer_ellipse, truth.inner_ellipse, w, h, 0.95, "test")

    class GlareInjectingDetector:
        available = True

        def __init__(self):
            self._classic = RouletteFrameTracker(geom)
            self._idx = 0

        def detect(self, image, *, roi_box=None, conf_threshold=0.15):
            t_cur = self._idx / max(1.0, decoded.meta.fps)
            obs = self._classic.observe_frame(t_cur, self._idx, image)
            self._idx += 1
            balls = []
            # Inject a static low-conf chrome reflection at fixed theta=0.8 rad on outer rim
            gx, gy = truth.outer_ellipse.polar_to_image(0.8, 1.0)
            balls.append(DetectedBox("ball", 0.30, gx, gy, gx - 5, gy - 5, gx + 5, gy + 5))
            if obs.ball_xy is not None:
                bx, by = obs.ball_xy
                balls.append(DetectedBox("ball", 0.88, bx, by, bx - 6, by - 6, bx + 6, by + 6))
            zeros = []
            if obs.rotor_zero_xy is not None:
                zx, zy = obs.rotor_zero_xy
                zeros.append(DetectedBox("zero_pocket", 0.91, zx, zy, zx - 9, zy - 9, zx + 9, zy + 9))
            return FrameDetections(balls=tuple(balls), zeros=tuple(zeros), inference_ms=2.4, backend="mock")

    params = RouletteParams(bounce_std_pockets=0.5, lock_lead_s=4.5, mc_rollouts=300)
    pipe = VideoPredictionPipeline(
        simulator=RouletteSimulator(params),
        tracker_mode="coreml",
        detector=GlareInjectingDetector(),
    )
    rep, _ = pipe.run_decoded(
        decoded, actual_outcome_hint=str(truth.actual_pocket), actual_drop_t_hint=truth.true_drop_t
    )
    assert rep.locked_prediction is not None
    assert rep.locked_prediction.fit_rmse_rad < 0.08
    assert rep.actual_lead_s is not None and rep.actual_lead_s >= 1.0


def test_scheme_b_vision_coords_caption_mask_and_universal_2d_simulator():
    import numpy as np

    from reflexdive.sim.base import FrameObservation
    from reflexdive.sim.vision_tracker import (
        UniversalTrajectorySimulator,
        compute_caption_hud_exclusion_mask,
        top_left_box_to_vision_rect,
        vision_rect_to_top_left_box,
    )

    # 1. Exact Vision bottom-left <-> top-left roundtrip
    vx, vy, vw, vh = top_left_box_to_vision_rect(320.0, 90.0, 28.0, 24.0, 640, 360)
    cx, cy, bw, bh = vision_rect_to_top_left_box(vx, vy, vw, vh, 640, 360)
    assert cx == pytest.approx(320.0, abs=0.5)
    assert cy == pytest.approx(90.0, abs=0.5)
    assert bw == pytest.approx(28.0, abs=0.5)
    assert bh == pytest.approx(24.0, abs=0.5)

    # 2. YouTube closed-caption bar exclusion mask suppresses lower subtitle strip without masking wheel center
    rgb = np.full((120, 200, 3), 80.0, dtype=np.float32)
    # Draw simulated dark caption box with bright white text in lower 20%
    rgb[95:108, 25:165, :] = 18.0
    rgb[99:103, 40:150:6, :] = 240.0
    luma = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
    safe = compute_caption_hud_exclusion_mask(rgb, luma)
    assert safe is not None
    assert bool(safe[50, 100]) is True  # wheel center stays unmasked
    assert bool(safe[101, 70]) is False  # caption strip masked out

    # 3. Cross-domain UniversalTrajectorySimulator fits 2D parabolic motion and locks onto target zone
    sim = UniversalTrajectorySimulator(horizon_s=1.0, width=600, height=300)
    for i in range(18):
        t = i * 0.1
        # Parabolic arc moving smoothly toward BOT-RIGHT
        x = 60.0 + 210.0 * t
        y = 40.0 + 40.0 * t + 35.0 * t * t
        snap = sim.step(FrameObservation(t=t, frame_index=i, ball_xy=(x, y), ball_confidence=0.9))
    assert sim.locked_snapshot() is not None
    assert snap.converged is True
    assert snap.locked is True
    assert snap.top5[0].outcome_id in ("BOT-RIGHT", "MID-RIGHT", "BOT-CENTER")


def test_pipeline_exposes_dashed_trajectory_arc_pre_lock_diagnostics_and_scheme_b_backend():
    decoded, truth = generate_synthetic_spin(angle_preset="overhead_90", seed=88, bounce_std_override=0.5)
    params = RouletteParams(bounce_std_pockets=0.5, lock_lead_s=4.0, mc_rollouts=200)
    pipe = VideoPredictionPipeline(simulator=RouletteSimulator(params), tracker_mode="vision")
    rep, _ = pipe.run_decoded(
        decoded, actual_outcome_hint=str(truth.actual_pocket), actual_drop_t_hint=truth.true_drop_t
    )
    assert rep.locked_prediction is not None
    # Verify real physics trajectory arc & drop marker are populated for UI dashed rendering
    locked_snaps = [s for s in rep.timeline if s.locked]
    assert locked_snaps
    assert len(locked_snaps[0].predicted_path_angles) >= 8
    assert locked_snaps[0].predicted_drop_angle_rad is not None
    assert locked_snaps[0].converged is True
    assert locked_snaps[0].tracker_backend in ("vision_zero_shot", "classic")
    # Early frames before convergence must NOT falsely claim converged
    assert rep.timeline[0].converged is False
    assert rep.timeline[0].lock_block_reason != ""


def test_file_off_track_rejection_and_no_lookup_before_scoring():
    decoded, _ = generate_synthetic_spin(angle_preset="overhead_90", seed=55, bounce_std_override=0.4)
    fake = Mock()
    fake.ask.return_value = ReflexResponse(
        answers={"phase": {"choice": "dropping", "confidence": 0.99}, "lock_ready": {"noul": 0.95}},
        latency_ms=123,
        model="fake",
        usage={},
    )
    pipe = VideoPredictionPipeline(reflex_client=fake, use_reflex=True)
    rep, _ = pipe.run_decoded(decoded, actual_outcome_hint="1")
    assert fake.ask.called
    assert rep.locked_prediction is None


def test_zero_sector_and_wheel_pocket_voting_rejects_glare_and_recovers_with_hysteresis():
    import numpy as np

    from reflexdive.sim.base import FrameObservation
    from reflexdive.sim.roulette import AMERICAN_WHEEL
    from reflexdive.sim.view_normalizer import DualEllipseGeometry, RouletteFrameTracker, _zero_sector

    # 1. Off-axis (~165 deg) or faint metallic green glare on a European wheel must NOT vote 38.
    angle = np.repeat((np.arange(152) + 0.5) * np.pi / 76, 8)
    rgb = np.zeros((len(angle), 3), dtype=float)
    rgb[:16] = [30, 120, 50]
    rgb[-16:] = [30, 120, 50]
    # Glare off-axis by 6 bins (~14 deg off 180 deg) with strong red neighbors
    rgb[68 * 8 : 72 * 8] = [40, 120, 50]
    rgb[64 * 8 : 68 * 8] = rgb[72 * 8 : 76 * 8] = [210, 35, 30]
    _, pockets_off_axis = _zero_sector(rgb, angle)
    assert pockets_off_axis != 38

    # Faint opposite metallic tint (excess = 8 < 10) must NOT vote 38.
    rgb[:] = 0.0
    rgb[:16] = [30, 62, 42]
    rgb[-16:] = [30, 62, 42]
    rgb[74 * 8 : 78 * 8] = [40, 53, 45]
    rgb[70 * 8 : 74 * 8] = rgb[78 * 8 : 82 * 8] = [210, 35, 30]
    _, pockets_faint = _zero_sector(rgb, angle)
    assert pockets_faint != 38

    # 2. Tracker hysteresis: 5 consecutive 38-votes switch to 38; 3 transient 37-votes hold 38;
    #    8 consecutive 37-votes recover back to 37.
    outer = EllipseModel(160.0, 90.0, 74.0, 42.0, 0.0)
    inner = EllipseModel(160.0, 90.0, 52.0, 30.0, 0.0)
    geom = DualEllipseGeometry(outer, inner, 320, 180, 0.9, "moving_pockets")
    tracker = RouletteFrameTracker(geom, motion=True)

    def _wheel_img(double_zero: bool, step_i: int) -> Image.Image:
        yy, xx = np.mgrid[:180, :320]
        u = (xx - inner.cx) / inner.rx
        v = (yy - inner.cy) / inner.ry
        th = np.arctan2(v, u)
        rr = np.hypot(u, v)
        ring = (rr >= 0.72) & (rr <= 0.98)
        arr = np.full((180, 320, 3), 24, dtype=np.uint8)
        bins = ((th * 38 / math.tau + step_i * 0.2) % 38).astype(int)
        arr[ring] = (32, 30, 28)
        # Flank bin 19 (opposite 0) with bright red so double-zero contrast is unambiguous
        arr[ring & ((bins == 18) | (bins == 20))] = (220, 35, 30)
        arr[ring & (bins == 0)] = (25, 160, 45)
        if double_zero:
            arr[ring & (bins == 19)] = (25, 170, 45)
        return Image.fromarray(arr)

    # Frame 0 initializes background; frames 1..5 deliver 5 consecutive 38-votes.
    tracker.observe_frame(0.0, 0, _wheel_img(True, 0))
    obs_pockets: list[int] = []
    for k in range(1, 6):
        obs_pockets.append(tracker.observe_frame(k / 30.0, k, _wheel_img(True, k)).wheel_pockets)
    assert obs_pockets[:4] == [37, 37, 37, 37]
    assert obs_pockets[4] == 38

    # 3 transient single-zero frames stay latched at 38
    for k in range(6, 9):
        assert tracker.observe_frame(k / 30.0, k, _wheel_img(False, k)).wheel_pockets == 38

    # 5 more consecutive single-zero frames (total 8) cleanly recover to 37
    recovered = [tracker.observe_frame(k / 30.0, k, _wheel_img(False, k)).wheel_pockets for k in range(9, 14)]
    assert recovered[-1] == 37

    # 3. Pre-lock RouletteSimulator switches 37 -> 38 -> 37 reversibly
    sim = RouletteSimulator()
    sim.step(FrameObservation(t=0.1, frame_index=1, wheel_pockets=38))
    assert sim.wheel == AMERICAN_WHEEL
    sim.step(FrameObservation(t=0.2, frame_index=2, wheel_pockets=37))
    assert sim.wheel == EUROPEAN_WHEEL


def test_post_lock_scene_cut_preserves_locked_report_geometry():
    decoded, truth = generate_synthetic_spin(angle_preset="overhead_90", seed=77, bounce_std_override=0.5)
    params = RouletteParams(bounce_std_pockets=0.5, lock_lead_s=4.0, mc_rollouts=128)
    clean_pipe = VideoPredictionPipeline(simulator=RouletteSimulator(params), tracker_mode="classic")
    clean_rep, _ = clean_pipe.run_decoded(decoded, actual_outcome_hint=str(truth.actual_pocket))
    assert clean_rep.locked_prediction is not None
    lock_idx = clean_rep.locked_prediction.frame_index

    # Replace frames well AFTER lock with an abrupt bright solid-color camera cut (betting table cutaway)
    cut_start = min(len(decoded.frames) - 15, lock_idx + 12)
    assert cut_start > lock_idx
    cut_img = Image.new("RGB", (decoded.meta.width, decoded.meta.height), (225, 225, 225))
    mutated_frames = [(t, cut_img if i >= cut_start else img) for i, (t, img) in enumerate(decoded.frames)]
    from dataclasses import replace

    mutated = replace(decoded, frames=mutated_frames)
    cut_pipe = VideoPredictionPipeline(simulator=RouletteSimulator(params), tracker_mode="classic")
    cut_rep, _ = cut_pipe.run_decoded(mutated, actual_outcome_hint=str(truth.actual_pocket))
    assert cut_rep.locked_prediction is not None
    assert len(cut_rep.scene_cuts) >= 1
    # Locked geometry must survive the post-lock scene cut unchanged
    assert cut_rep.geometry["method"] == clean_rep.geometry["method"]
    assert cut_rep.geometry["outer_track"]["cx"] == pytest.approx(clean_rep.geometry["outer_track"]["cx"])
    assert cut_rep.geometry["outer_track"]["rx"] == pytest.approx(clean_rep.geometry["outer_track"]["rx"])


def test_high_speed_visual_trajectory_subdivides_smoothly_without_center_chords():
    from reflexdive.sim.base import FrameObservation
    from reflexdive.sim.roulette import angle_diff

    params = RouletteParams(c0=0.40, c1=0.012, omega_drop=2.40, lock_lead_s=4.0, mc_rollouts=64)
    sim = RouletteSimulator(params, allow_online_fitting=False)
    v0 = 11.5  # Very high speed (~1.8 rev/s, >30 rad travel over 4.5s)
    snap = None
    for i in range(25):
        t = i / 20.0
        dist, _ = ball_travel_and_speed(v0, params.c0, params.c1, t)
        snap = sim.step(
            FrameObservation(
                t=t,
                frame_index=i,
                ball_angle=dist % math.tau,
                ball_radius_norm=0.95,
                ball_confidence=1.0,
                rotor_angle=(-1.2 * t) % math.tau,
                rotor_confidence=1.0,
            )
        )
    assert snap is not None
    assert len(snap.predicted_path_angles) >= 15
    assert snap.predicted_drop_angle_rad is not None
    step_deltas = [
        abs(angle_diff(snap.predicted_path_angles[k + 1], snap.predicted_path_angles[k]))
        for k in range(len(snap.predicted_path_angles) - 1)
    ]
    assert max(step_deltas) <= 0.26  # <= ~15 deg per segment -> zero straight chords across wheel center
    assert sum(step_deltas) <= 1.5 * math.tau + 1e-3
