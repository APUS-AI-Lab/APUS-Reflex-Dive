"""锁定后只记录落轨与结算，不能用后续帧重算预测。"""

import math
from dataclasses import replace

import pytest

from reflexdive.sim.base import FrameObservation
from reflexdive.sim.roulette import RouletteParams, RouletteSimulator
from reflexdive.sim.video_io import AudioFrameFeatures, analyze_audio_track


def _observation(i):
    t = i / 20
    return FrameObservation(
        t=t,
        frame_index=i,
        ball_angle=(5 * t - 0.4 * t**2) % math.tau,
        ball_radius_norm=0.93,
        ball_confidence=1.0,
        rotor_angle=(-t) % math.tau,
        rotor_confidence=1.0,
    )


def _locked_round():
    sim = RouletteSimulator(RouletteParams(c0=0.8, c1=0, mc_rollouts=64))
    for i in range(80):
        frame = sim.step(_observation(i))
        if frame.locked:
            assert frame.predicted_path_angles
            return sim, frame
    pytest.fail("匀减速样本没有在落轨前锁定")


def test_no_post_lock_fit_or_sampling(monkeypatch):
    sim, frame = _locked_round()

    def unexpected(*args, **kwargs):
        pytest.fail("锁定后仍在采样、拟合或预测")

    for method in (
        "_append_unwrapped",
        "_fit_ball",
        "_fit_rotor",
        "_predict_distribution",
        "_rank_outcomes_and_sectors",
        "_motion_sample",
    ):
        monkeypatch.setattr(sim, method, unexpected)
    for offset, backend in enumerate(("classic", "motion"), 1):
        obs = replace(_observation(frame.frame_index + offset), tracker_backend=backend)
        sim.step(obs, reflex_lock_prob=0.0, external_probs={"00": 1.0})


def test_cut_and_conflicting_future_do_not_change_prediction_or_fit():
    sim, frame = _locked_round()
    lock = sim.locked_snapshot()

    def fitted_state():
        return (
            sim.current_params(),
            sim._ball_pts.copy(),
            sim._rotor_pts.copy(),
            sim._orbit_r_samples.copy(),
            sim._audio_cadence_hist.copy(),
            sim._prior_c0_live,
            sim._last_probs.copy(),
            sim._last_mc_frame,
        )

    before = fitted_state()
    for i in range(1, 8):
        obs = replace(
            _observation(frame.frame_index + i),
            scene_cut=i == 3,
            wheel_pockets=38,
            ball_angle=0.01,
            rotor_angle=1.2,
            audio_cadence_hz=2.5,
        )
        now = sim.step(obs)
        assert (now.t, now.frame_index, now.scene_cut) == (obs.t, obs.frame_index, obs.scene_cut)
        assert now.locked and now.phase == "locked" and sim.locked_snapshot() == lock
        assert now.top5 == frame.top5 and now.params == frame.params
        assert now.predicted_landing_angle_rad == frame.predicted_landing_angle_rad
        assert now.predicted_drop_angle_rad == frame.predicted_drop_angle_rad
        assert now.predicted_path_angles == frame.predicted_path_angles
        assert fitted_state() == before


@pytest.mark.parametrize("audio_only", [False, True])
def test_drop_settle_and_explicit_calibration_survive_freeze(audio_only):
    sim, frame = _locked_round()
    lock = sim.locked_snapshot()
    t = lock.t_lock + lock.lead_seconds + 0.1
    obs = FrameObservation(
        t=t,
        frame_index=100,
        ball_radius_norm=None if audio_only else 0.35,
        ball_confidence=1,
        audio_impulse=6 if audio_only else 0,
    )
    first = sim.step(obs)
    assert first.phase == ("dropping" if audio_only else "locked")
    second = sim.step(replace(obs, frame_index=101, t=t + 0.05))
    assert second.phase == "dropping"
    assert sim._drop_detected_t == (t if audio_only else t + 0.05)
    settled = sim.step(replace(obs, frame_index=140, t=t + 2.0))
    assert settled.phase == "settled" and settled.top5 == frame.top5
    index = round(frame.predicted_landing_angle_rad / math.tau * len(sim.wheel))
    actual = str(sim.wheel[(index + 2) % len(sim.wheel)])
    assert sim.calibrate_from_outcome(actual)["bounce_mean_pockets"] == pytest.approx(0.5)
    assert sim.step(replace(obs, t=t + 2.1, frame_index=142)).params == frame.params
    assert sim.locked_snapshot() == lock
    sim.reset()
    assert sim.locked_snapshot() is None and sim._drop_detected_t is None
    assert not sim.step(_observation(0)).locked
    assert sim.params.bounce_mean_pockets == pytest.approx(0.5)


def test_lock_params_are_not_writable_through_public_snapshots():
    sim, frame = _locked_round()
    lock = sim.locked_snapshot()
    expected = dict(lock.params_snapshot)
    lock.params_snapshot.clear()
    frame.params.clear()
    assert sim.locked_snapshot().params_snapshot == expected
    assert sim.step(_observation(frame.frame_index + 1)).params == expected


def test_audio_only_uses_whole_bins_at_or_before_each_timestamp():
    block = b"\x00\x00" + b"\xff\x3f" * 319
    times = [-1, 0, 0.01, math.nextafter(0.02, 0), 0.02]
    out = analyze_audio_track(block, 16000, times)
    assert out[:-1] == [AudioFrameFeatures()] * 4
    assert out[-1].rms > 0.99
    assert analyze_audio_track(block[:-2], 16000, [0.02]) == [AudioFrameFeatures()]


def test_later_audio_does_not_change_earlier_normalization_when_queries_are_reordered():
    pcm = b"\x01\x01" * 320 + b"\xff\x7f" * 320
    ordered = analyze_audio_track(pcm, 16000, [0.02, 0.04])
    assert analyze_audio_track(pcm, 16000, [0.04, 0.02]) == ordered[::-1]


def test_lock_distribution_is_independent_of_playback_origin():
    def replay(offset):
        sim = RouletteSimulator(RouletteParams(c0=0.8, c1=0, mc_rollouts=64))
        for i in range(80):
            o = replace(_observation(i), t=offset + i / 20, frame_index=offset * 20 + i)
            if sim.step(o).locked:
                return sim.locked_snapshot()
        pytest.fail("同一局未能锁定")

    first, second = replay(0), replay(11)
    assert second.t_lock == pytest.approx(first.t_lock + 11)
    assert second.top5 == first.top5
    assert second.sector_top5_prob == pytest.approx(first.sector_top5_prob)


def test_gate_commits_only_current_measurement_and_calibration_angle():
    sim = RouletteSimulator(RouletteParams(c0=0.8, c1=0, mc_rollouts=64))
    for i in range(70):
        obs = _observation(i)
        pending = sim.step(obs, reflex_lock_prob=0)
        if sim.is_physically_ready_for_lock(obs.t) and i % 5:
            break
    assert not pending.locked
    assert sim.is_physically_ready_for_lock(obs.t)
    angle = sim._predict_distribution(obs.t)[-1]
    assert pending.predicted_landing_angle_rad == pytest.approx(angle)
    assert not sim.confirm_lock(pending, 0.2).locked
    assert not sim.confirm_lock(replace(pending, t=0), 0.94).locked
    assert not sim.confirm_lock(pending, float("nan")).locked
    locked = sim.confirm_lock(pending, 0.94)
    assert locked.locked and locked.t == pending.t
    assert locked.top5 == pending.top5
    assert sim._last_pred_landing_angle == angle
    assert sim.step(_observation(i + 1)).predicted_landing_angle_rad == angle
