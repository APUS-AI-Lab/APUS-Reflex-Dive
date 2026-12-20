"""验证移动镜头、木质边框和静态反光下的轮盘定位。"""

import math

import numpy as np
import pytest
from PIL import Image, ImageDraw

from reflexdive.sim.view_normalizer import EllipseModel, RouletteFrameTracker, ViewNormalizer


def wheel_frame(i, wheel, *, wood=False):
    y, x = np.mgrid[:180, :320]
    u = (x - wheel.cx) / wheel.rx
    v = (y - wheel.cy) / wheel.ry
    angle = np.arctan2(v, u)
    radius = np.hypot(u, v)
    mask = (radius > 0.68) & (radius < 1)
    rgb = np.full((180, 320, 3), 125, dtype=np.uint8)
    if wood:
        rgb[~mask] = (166 + (i % 2) * 60, 81, 28)
    slots = ((angle * 37 / math.tau - i * 0.6) % 37).astype(int)
    rgb[mask] = (36, 33, 31)
    rgb[mask & (slots % 2 == 1)] = (224, 55, 56)
    rgb[mask & (slots == 0)] = (23, 147, 51)
    return Image.fromarray(rgb)


@pytest.mark.parametrize("pan,wood", [(0, False), (0, True), (6, False)])
def test_motion_tracks_latest_visible_pockets(pan, wood):
    wheels = [EllipseModel(194 - pan * (15 - i), 91, 73, 39, 0) for i in range(16)]
    frames = [wheel_frame(i, wheel, wood=wood) for i, wheel in enumerate(wheels)]
    geom = ViewNormalizer(motion=True).calibrate_from_window(frames)
    assert geom.method == "moving_pockets"
    inner = geom.inner_rotor
    assert abs(inner.cx - wheels[-1].cx) < 5
    assert abs(inner.cy - wheels[-1].cy) < 4
    assert abs(inner.rx - wheels[-1].rx) < 7
    assert abs(inner.ry - wheels[-1].ry) < 5


def test_motion_rejects_static_wheel_and_reflected_light():
    wheel = EllipseModel(175, 90, 71, 42, 0)
    frames = [wheel_frame(0, wheel) for _ in range(16)]
    for i, frame in enumerate(frames):
        draw = ImageDraw.Draw(frame)
        draw.ellipse((12 + i, 20, 28 + i, 40), fill="white")
        draw.rectangle((11, 92 + i, 58, 121 + i), fill=(211, 34, 35))
    geom = ViewNormalizer(motion=True).calibrate_from_window(frames)
    assert geom.method == "centered_fallback"
    tracker = RouletteFrameTracker(geom, motion=True)
    for i, frame in enumerate(frames):
        obs = tracker.observe_frame(i / 30, i, frame)
        assert obs.ball_xy is None
        assert obs.rotor_zero_xy is None


def test_ball_track_preserves_known_location_and_ignores_fixed_glare():
    wheel = EllipseModel(160, 90, 74, 42, 0)
    frames = [wheel_frame(i, wheel) for i in range(16)]
    geom = ViewNormalizer(motion=True).calibrate_from_window(frames)
    tracker = RouletteFrameTracker(geom, motion=True)
    for i in range(20):
        frame = wheel_frame(i + 16, wheel)
        draw = ImageDraw.Draw(frame)
        draw.ellipse((155, 28, 166, 39), fill="white")
        x, y = wheel.polar_to_image(0.24 * i, 1.35)
        if i:
            draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill="white")
        obs = tracker.observe_frame(i / 30, i, frame)
        if not i:
            assert obs.ball_xy is None
        else:
            assert obs.ball_xy is not None
            assert math.dist(obs.ball_xy, (x, y)) < 2


@pytest.mark.parametrize("visible", [True, False])
def test_broad_reflection_does_not_hide_ball_on_dark_track(visible):
    wheel = EllipseModel(160, 90, 74, 42, 0)
    frames = [wheel_frame(i, wheel) for i in range(16)]
    geom = ViewNormalizer(motion=True).calibrate_from_window(frames)
    tracker = RouletteFrameTracker(geom, motion=True)
    base = Image.new("RGB", (320, 180), (24, 20, 16))
    ImageDraw.Draw(base).ellipse((49, 87, 55, 93), fill="white")
    tracker.observe_frame(0, 0, base)
    moved = base.copy()
    draw = ImageDraw.Draw(moved)
    draw.rectangle((232, 63, 278, 118), fill=(209, 189, 157))
    if visible:
        draw.ellipse((157, 25, 163, 31), fill="white")
    obs = tracker.observe_frame(1 / 30, 1, moved)
    if visible:
        assert obs.ball_xy is not None
        assert math.dist(obs.ball_xy, (160, 28)) < 2
    else:
        assert obs.ball_xy is None
