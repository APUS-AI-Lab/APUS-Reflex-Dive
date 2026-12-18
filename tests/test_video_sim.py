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
            model="APUS-Reflex-2.1-Think-S",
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
            model="APUS-Reflex-2.1-Think-S",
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
            model="APUS-Reflex-2.1-Think-S",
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
    assert len(final["history"]) >= 1
    assert final["preview"].startswith("data:image/jpeg;base64,")


def test_reflex_client_sends_custom_user_agent_and_supports_loop_and_video_fields(monkeypatch):
    from reflexdive.client.reflex import ReflexClient

    captured: dict = {}

    class FakeResp:
        status = 200
        will_close = False

        def read(self):
            return b'{"model":"APUS-Reflex-2.1-Think-S","answers":{"ok":{"noul":0.99}}}'

    class FakeConn:
        def request(self, method, target, body=None, headers=None):
            captured["method"] = method
            captured["target"] = target
            captured["headers"] = dict(headers or {})
            captured["body"] = body

        def getresponse(self):
            return FakeResp()

    client = ReflexClient("https://example.invalid", model="APUS-Reflex-2.1-Think-S", api_key="tok")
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
