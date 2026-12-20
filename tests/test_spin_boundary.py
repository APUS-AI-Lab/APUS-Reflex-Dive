"""全景模式不能把锁后的画面送回原局，也不能把暂停当成新局。"""

from math import tau

import pytest
from PIL import Image

from reflexdive.sim.base import FrameObservation
from reflexdive.sim.browser_feed import BrowserFrameFeed
from reflexdive.sim.live_watch import LiveWindowPredictor
from reflexdive.sim.roulette import ball_travel_and_speed
from reflexdive.sim.view_normalizer import DualEllipseGeometry, EllipseModel, RouletteFrameTracker
from reflexdive.types import Rect, WindowInfo


@pytest.mark.parametrize("second", ["same", "reverse", "glare", "pause", "occlusion"])
def test_full_view_requires_a_real_new_launch(monkeypatch, second):
    class Feed(BrowserFrameFeed):
        def __call__(self):
            return next(samples, None)

    win = WindowInfo(1, 1, "Player", "test", "", Rect(0, 0, 200, 150))
    live = LiveWindowPredictor(win, frame_source=Feed(), tracker_mode="motion", full_view=True)
    ellipse = EllipseModel(100, 75, 86, 55)
    geom = DualEllipseGeometry(ellipse, ellipse, 200, 150, 0.95, "moving_pockets")
    monkeypatch.setattr(live.normalizer, "calibrate_from_window", lambda images: geom)
    states = []

    def pictures():
        for i in range(405):
            if i in (115, 245):
                states.append(live.snapshot())
            paused = second == "pause" and 125 < i < 245
            yield i / 24, Image.new("RGB", (200, 150), (20 + (0 if paused else i % 6), 50, 40)), b"", 0

    def observe(self, t, frame_index, image, audio):
        u = t if t < 10 else t - 10
        direction = -1 if second == "reverse" and t >= 10 else 1
        angle = direction * ball_travel_and_speed(5.45, 0.42, 0.015, u)[0] % tau
        if 6.5 <= t < 10:
            angle = None
        if second == "occlusion" and 4.6 < t < 5.3:
            angle = None
        if second in ("glare", "pause", "occlusion") and t >= 10:
            angle = 0.2 if second == "glare" else 1.8 * t % tau
        return FrameObservation(
            t,
            frame_index,
            ball_angle=angle,
            ball_radius_norm=0.96,
            ball_confidence=0.95,
            rotor_angle=-direction * t % tau,
            rotor_confidence=0.98,
            tracker_backend="motion",
        )

    monkeypatch.setattr(RouletteFrameTracker, "observe_frame", observe)
    samples = pictures()
    old_step = live.simulator.step
    after = []

    def step(obs):
        if live.simulator.locked_snapshot() is not None:
            after.append(obs.t)
        return old_step(obs)

    monkeypatch.setattr(live.simulator, "step", step)
    live._run_loop()
    final = live.snapshot()
    assert final["error"] is None, final["error"]
    assert states[0]["locked_prediction"]
    assert states[0]["locked_prediction"] == states[1]["locked_prediction"]
    assert not after
    expected = 2 if second in ("same", "reverse") else 1
    assert final["spin_count"] == len(final["history"]) == expected
    assert final["history"][-1] == states[0]["history"][0]
    assert final["locked_prediction"]
    assert final["locked_prediction"]["t_lock"] >= (10 if expected == 2 else 0)
    assert final["locks_total"] == expected
    for item in final["history"]:
        stats = item["tracking"]
        assert 12 <= stats["updates"] < 175
        assert 0 < stats["mean_ms"] <= stats["max_ms"]
        assert stats["ball_points"] <= stats["updates"]
        assert 0 < stats["effective_fps"] <= 24.1
        assert stats["first_frame"] >= (240 if item["spin"] == 2 else 16)
        assert item["fit_rmse_rad"] <= 0.34


def test_intermittent_visible_orbit_cannot_be_counted_as_two_launches():
    from reflexdive.sim.spin_boundary import SpinBoundary

    separate = SpinBoundary()
    new_launches = []
    for i in range(220):
        t = i / 20
        # 连续得到的高质量观测不足以拟合速度，但每隔几帧都看得见同一颗球。
        if 100 <= i < 160 and i % 8 >= 3:
            continue
        obs = FrameObservation(t, i, ball_angle=(t * 4.1) % tau, ball_radius_norm=0.96, ball_confidence=1)
        if separate.observe(obs, None):
            new_launches.append(t)
    assert new_launches == []
