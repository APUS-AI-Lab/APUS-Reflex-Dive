"""检验轮盘局部转动、加载页和真正的切镜。"""

import pytest
from PIL import Image, ImageDraw

from reflexdive.sim.clip import ShotDetector, first_cut


def _wheel(angle: int = 0) -> Image.Image:
    image = Image.new("RGB", (384, 216), (14, 10, 12))
    draw = ImageDraw.Draw(image)
    draw.ellipse((16, 8, 368, 208), fill=(71, 51, 12))
    for i in range(36):
        start = i * 10 + angle
        color = (195, 24, 38) if i % 2 else (12, 8, 7)
        draw.pieslice((28, 12, 356, 204), start, start + 10, fill=color)
        draw.pieslice((28, 12, 356, 204), start, start + 1, fill=(228, 207, 193))
    draw.ellipse((84, 45, 300, 171), fill=(20, 12, 12))
    draw.ellipse((179, 48, 205, 114), fill=(180, 171, 158))
    return image


def test_duplicate_frames_then_rotating_pockets_are_one_shot():
    # 解码重复帧之后，轮盘格一次移动数度，背景和转塔仍保持原位。
    frames = [(i / 30, _wheel((i // 2) * 3)) for i in range(30)]
    assert first_cut(frames) is None
    detector = ShotDetector()
    assert not any(detector.changed(frame) for _, frame in frames)


@pytest.mark.parametrize("color", ["black", "white"])
def test_one_loading_frame_and_return_are_two_immediate_cuts(color):
    detector = ShotDetector()
    wheel = _wheel()
    page = Image.new("RGB", wheel.size, color)
    assert not detector.changed(wheel)
    assert detector.changed(page)
    assert detector.changed(wheel)
    assert not detector.changed(wheel)


def test_cut_limited_to_embedded_player_after_static_frames():
    # 全景中的小播放器切到黑屏，浏览器周边没有变化。
    playing = Image.new("RGB", (320, 180), (16, 16, 16))
    loading = playing.copy()
    ImageDraw.Draw(playing).rectangle((80, 45, 239, 134), fill=(75, 75, 75))
    ImageDraw.Draw(loading).rectangle((80, 45, 239, 134), fill="black")
    assert first_cut([(0.0, playing), (0.1, playing), (0.2, loading)]) == 2


def test_global_cut_can_keep_the_same_average_color():
    views = []
    for phase in (0, 1):
        frame = Image.new("RGB", (64, 36))
        for x in range(64):
            value = 100 if (x + phase) % 2 else 128
            ImageDraw.Draw(frame).line((x, 0, x, 35), fill=(value,) * 3)
        views.append(frame)
    assert first_cut(list(enumerate(views))) == 1
