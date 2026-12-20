"""用解析运动和受控测量误差核对低阻力、固定基线与概率分布。"""

import math

import pytest

from reflexdive.sim.base import FrameObservation
from reflexdive.sim.roulette import RouletteParams, RouletteSimulator, ball_travel_and_speed, time_to_drop


def _run(params, online=True, start_speed=3.46, noise=0):
    sim = RouletteSimulator(params, allow_online_fitting=online)
    for i in range(16):
        t = i / 6
        dist, _ = ball_travel_and_speed(start_speed, params.c0, params.c1, t)
        a = dist + noise * math.sin(dist + 1.8)
        f = sim.step(
            FrameObservation(
                t=t,
                frame_index=i,
                ball_angle=a % math.tau,
                ball_radius_norm=0.96,
                ball_confidence=1,
                rotor_angle=(-1.11 * t) % math.tau,
                rotor_confidence=1,
                tracker_backend="motion",
            )
        )
        if f.locked:
            break
    return sim, f


def test_fixed_baseline_does_not_change_drop_speed():
    p = RouletteParams()
    sim, _ = _run(p, online=False, start_speed=3.17)
    assert sim.params.omega_drop == p.omega_drop
    assert sim._fitted_c0 == p.c0


@pytest.mark.parametrize("noise", [0.0, 0.045])
def test_low_drag_short_observations_respect_calibration(noise):
    p = RouletteParams(c0=0.03, c1=0.008, omega_drop=2.75, lock_lead_s=12)
    sim, f = _run(p, noise=noise)
    expected = time_to_drop(3.46, 2.75, 0.03, 0.008)
    assert f.locked
    assert sim.params.omega_drop == 2.75
    assert abs(f.params["fitted_c0"] - 0.03) < 0.01
    assert abs(f.t + f.estimated_drop_in_s - expected) < (0.65 if noise else 0.02)


def test_small_seed_change_cannot_move_diffuse_motion_peak():
    def test_seed(seed):
        sim, f = _run(RouletteParams(c0=0.03, c1=0.008, omega_drop=2.75, lock_lead_s=12, seed=seed))
        assert f.locked
        assert sum(sim._last_probs.values()) == pytest.approx(1.0)
        assert min(sim._last_probs.values()) >= 0
        return f.top5

    assert test_seed(11) == test_seed(12)


def test_numerical_ties_use_the_projected_angle_instead_of_zero():
    sim = RouletteSimulator()
    sim._last_pred_landing_angle = math.pi / 2
    sim._motion_tracking = True
    uniform = {n: 1 / len(sim.wheel) for n in sim.wheel}
    top, sector3, _, sector5, _ = sim._rank_outcomes_and_sectors(uniform)
    assert top[0].outcome_id == "34"
    assert sector3[1] == sector5[2] == "34"
    assert all(o.probability == round(1 / 37, 4) for o in top)
