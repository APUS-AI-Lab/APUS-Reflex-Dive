"""验证实拍入口更换视频、限制机位和拒绝无效轨迹的行为。"""

from io import BytesIO

import pytest
from PIL import Image

from reflexdive.sim.pipeline import VideoPredictionPipeline
from reflexdive.sim.video_io import DecodedVideo, VideoMetadata
from reflexdive.ui.server import UIRuntime


def test_full_view_stops_before_the_cut():
    from reflexdive.sim.clip import first_cut

    wide = Image.new("RGB", (320, 180), "navy")
    close = Image.new("RGB", (320, 180), "gold")
    frames = [(k / 25, wide if k < 37 else close) for k in range(75)]
    assert first_cut(frames) == 37
    assert first_cut(frames[:37]) is None


def test_stream_upload_rejects_partial_files():
    runtime = UIRuntime()
    upload = runtime.save_sim_upload("test.mp4", BytesIO(b"example"), length=7)
    assert runtime.get_sim_upload(upload["upload_id"]).read_bytes() == b"example"
    with pytest.raises(ValueError):
        runtime.save_sim_upload("test.mp4", BytesIO(b"bad"), length=7)


def test_no_measurements_no_number():
    frames = [(k / 25, Image.new("RGB", (256, 144), "black")) for k in range(60)]
    video = DecodedVideo(VideoMetadata("blank", 256, 144, 25, 2.4, 60, False, 0), frames, b"", 0)
    report, _ = VideoPredictionPipeline(tracker_mode="motion").run_decoded(video)
    assert report.locked_prediction is None
    assert all(s.ball_xy is None and not s.locked for s in report.timeline)


def test_live_full_view_keeps_uncropped_frame_and_stops_on_cut():
    from reflexdive.sim.live_watch import LiveWindowPredictor
    from reflexdive.types import Rect, WindowInfo

    wide = Image.new("RGB", (320, 180), "navy")
    zoom = Image.new("RGB", (320, 180), "gold")
    frames = iter((i / 30, wide if i < 30 else zoom, b"", 16000) for i in range(50))
    live = LiveWindowPredictor(
        WindowInfo(1, 2, "Player", "test", "spin", Rect(0, 0, 320, 180)),
        crop_box=(0, 0, 0.52, 1),
        frame_source=lambda: next(frames, None),
        full_view=True,
    )
    live._run_loop()
    result = live.snapshot()
    assert result["error"] is None
    assert result["preview_size"] == wide.size
    assert result["view_ended"]
    assert result["frames_processed"] <= 30
    assert result["locked_prediction"] is None


def test_expired_window_id_never_selects_another_window_by_title(monkeypatch):
    from reflexdive.types import Rect, WindowInfo

    other = WindowInfo(81, 20, "Player", "test", "clip 123", Rect(0, 0, 320, 180))
    monkeypatch.setattr("reflexdive.ui.server.list_windows", lambda **kwargs: [other])
    monkeypatch.setattr("reflexdive.sim.live_watch.LiveWindowPredictor.start", lambda self: None)
    with pytest.raises(ValueError):
        UIRuntime().start_sim_live({"window": "123", "full_view": True})


def test_browser_feed_does_not_capture_desktop_or_reuse_old_session(monkeypatch):
    import base64
    import time

    def forbid(*args, **kwargs):
        pytest.fail("共享窗口只能读取浏览器主动送来的画面")

    monkeypatch.setattr("reflexdive.ui.server.list_windows", forbid)
    monkeypatch.setattr("reflexdive.ui.server.make_client", forbid)
    monkeypatch.setattr("reflexdive.sim.live_watch.WindowStream", forbid)
    runtime = UIRuntime()
    buf = BytesIO()
    Image.new("RGB", (320, 180), "navy").save(buf, format="JPEG")
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    try:
        live = runtime.start_sim_live({"source": "share", "use_reflex": True})
        frame = {"session": live["session"], "t": 0.1, "jpeg": encoded}
        with pytest.raises(ValueError):
            runtime.submit_sim_frame({**frame, "session": "stale"})
        with pytest.raises(ValueError):
            runtime.submit_sim_frame({**frame, "jpeg": "invalid"})
        assert runtime.submit_sim_frame(frame)["ok"]
        limit = time.monotonic() + 2
        while not runtime.sim_live_status()["live"]["preview"] and time.monotonic() < limit:
            time.sleep(0.01)
        snap = runtime.sim_live_status()["live"]
        assert snap["preview_size"] == (320, 180)
        assert snap["frames_processed"] == 1
        assert not snap["error"]
        runtime.stop_sim_live()
        with pytest.raises(ValueError):
            runtime.submit_sim_frame(frame)
    finally:
        runtime.stop_sim_live()


def test_live_rechecks_window_privacy_before_start(monkeypatch):
    from reflexdive.config import Config
    from reflexdive.types import Rect, WindowInfo

    blocked = WindowInfo(77, 20, "Player", "example", "Passwords", Rect(0, 0, 320, 180))
    monkeypatch.setattr("reflexdive.ui.server.load_config", lambda: Config())
    monkeypatch.setattr("reflexdive.ui.server.list_windows", lambda **kwargs: [blocked])
    runtime = UIRuntime()
    assert runtime.window_snapshot()["windows"] == []
    with pytest.raises(ValueError, match="隐私"):
        runtime.start_sim_live({"window": "77", "full_view": True})


@pytest.mark.parametrize("resize_at", [8, 21])
def test_live_window_resize_restarts_calibration(resize_at):
    from reflexdive.sim.live_watch import LiveWindowPredictor
    from reflexdive.types import Rect, WindowInfo

    before = Image.new("RGB", (480, 270), "navy")
    after = Image.new("RGB", (480, 300), "navy")
    frames = iter((k / 30, before if k < resize_at else after, b"", 0) for k in range(45))
    live = LiveWindowPredictor(
        WindowInfo(1, 2, "Player", "test", "spin", Rect(0, 0, 480, 270)),
        frame_source=lambda: next(frames, None),
        full_view=True,
        tracker_mode="classic",
    )
    live._run_loop()
    snap = live.snapshot()
    assert snap["error"] is None
    assert snap["preview_size"] == after.size
    assert snap["frames_processed"] == 45
    assert snap["geometry"]["height"] == 300
    assert not snap["view_ended"]


def test_drag_requires_exact_owner_and_uses_only_selected_feed(monkeypatch):
    from reflexdive.config import Config
    from reflexdive.types import Rect, WindowInfo

    win = WindowInfo(902, 113, "Video", "test", "Spin", Rect(3, 9, 520, 310))
    monkeypatch.setattr("reflexdive.ui.server.load_config", lambda: Config())
    monkeypatch.setattr("reflexdive.ui.server.list_windows", lambda **kw: [win])
    monkeypatch.setattr("reflexdive.sim.live_watch.WindowStream", lambda *a, **kw: None)
    runtime = UIRuntime()
    source = {"window": "902", "pid": 114, "source": "drag"}
    try:
        with pytest.raises(ValueError, match="窗口"):
            runtime.start_sim_live(source)
        with pytest.raises(ValueError, match="窗口"):
            runtime.start_sim_live({**source, "pid": 113, "window": "Video"})
        with pytest.raises(ValueError, match="窗口"):
            runtime.start_sim_live({"source": "drag", "window": "902"})
        answer = runtime.start_sim_live({**source, "pid": 113})
        assert answer["live"]["window"]["window_id"] == 902
        assert answer["session"]
        assert not runtime._sim_live.use_reflex
        assert runtime._sim_live.browser_feed is not None
    finally:
        runtime.stop_sim_live()


def test_paused_native_window_can_resume_after_ten_seconds(monkeypatch):
    import base64
    import time

    from reflexdive.config import Config
    from reflexdive.types import Rect, WindowInfo

    win = WindowInfo(380, 57, "Player", "test", "Pause", Rect(0, 0, 320, 180))
    monkeypatch.setattr("reflexdive.ui.server.load_config", lambda: Config())
    monkeypatch.setattr("reflexdive.ui.server.list_windows", lambda **kw: [win])
    runtime = UIRuntime()
    buf = BytesIO()
    Image.new("RGB", (320, 180), "navy").save(buf, format="JPEG")
    jpeg = base64.b64encode(buf.getvalue()).decode("ascii")
    try:
        started = runtime.start_sim_live({"source": "drag", "window": "380", "pid": 57})
        frame = {"session": started["session"], "t": 0, "jpeg": jpeg}
        for index, stamp in enumerate((0, 11), start=1):
            if index == 2:
                time.sleep(10.3)
            assert runtime.sim_live_status()["running"]
            assert runtime.submit_sim_frame({**frame, "t": stamp})["ok"]
            deadline = time.monotonic() + 2
            while (
                time.monotonic() < deadline and runtime.sim_live_status()["live"]["frames_processed"] < index
            ):
                time.sleep(0.01)
            assert runtime.sim_live_status()["live"]["frames_processed"] == index
    finally:
        runtime.stop_sim_live()
    assert not runtime.sim_live_status()["running"]
    with pytest.raises(ValueError):
        runtime.submit_sim_frame(frame)


@pytest.mark.parametrize("source", ["drag", "share"])
def test_player_error_and_reload_keep_the_selected_window(monkeypatch, source):
    import base64
    import time

    from reflexdive.config import Config
    from reflexdive.types import Rect, WindowInfo

    win = WindowInfo(380, 57, "Player", "test", "Reload", Rect(0, 0, 320, 180))
    monkeypatch.setattr("reflexdive.ui.server.load_config", lambda: Config())
    monkeypatch.setattr("reflexdive.ui.server.list_windows", lambda **kw: [win])
    runtime = UIRuntime()
    try:
        started = runtime.start_sim_live(
            {"source": source, "window": "380", "pid": 57, "tracker_mode": "motion"}
        )
        previews = []
        for i, color in enumerate(["forestgreen", "black", "white", "navy"]):
            buf = BytesIO()
            Image.new("RGB", (320, 180), color).save(buf, format="JPEG")
            frame = {"session": started["session"], "t": i, "jpeg": base64.b64encode(buf.getvalue()).decode()}
            assert runtime.submit_sim_frame(frame)["ok"]
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                state = runtime.sim_live_status()
                if not state["running"] or state["live"]["frames_processed"] > i:
                    break
                time.sleep(0.01)
            assert state["running"], state["live"]["error"]
            live = state["live"]
            assert live["window"] == started["live"]["window"]
            assert live["frames_processed"] == i + 1
            assert not live["view_ended"] and not live["locked_prediction"]
            previews.append(live["preview"])
        assert len(set(previews)) == 4
    finally:
        runtime.stop_sim_live()


def test_motion_isolates_zero_from_reflections_and_opposite_double_zero():
    import numpy as np

    from reflexdive.sim.view_normalizer import _zero_sector

    # 0 的两侧是黑格，00 的两侧是红格。把更亮的 00 放在另一侧，避免只挑最亮的绿色。
    angle = np.repeat((np.arange(152) + 0.5) * np.pi / 76, 8)
    rgb = np.zeros((len(angle), 3), dtype=float)
    rgb[:16] = [30, 100, 50]
    rgb[-16:] = [30, 100, 50]
    rgb[74 * 8 : 78 * 8] = [40, 200, 50]
    rgb[70 * 8 : 74 * 8] = rgb[78 * 8 : 82 * 8] = [200, 35, 30]
    mask, pockets = _zero_sector(rgb, angle)
    assert pockets == 38 and mask.sum() == 32 and not mask[76 * 8]
    rgb[74 * 8 : 78 * 8] = [40, 52, 45]
    mask, pockets = _zero_sector(rgb, angle)
    assert pockets == 37 and mask.sum() == 32
    rgb[:] = [30, 120, 20]
    mask, pockets = _zero_sector(rgb, angle)
    assert pockets == 0 and not mask.any()


def test_motion_double_zero_number_and_sectors_do_not_collapse_to_zero():
    from reflexdive.sim.roulette import AMERICAN_WHEEL, RouletteSimulator

    sim = RouletteSimulator()
    assert len(set(AMERICAN_WHEEL)) == 38
    sim.wheel = AMERICAN_WHEEL
    scores = dict.fromkeys(sim.wheel, 0.0)
    scores.update({"00": 0.8, 1: 0.1, 27: 0.1})
    ranked, sector, *_ = sim._rank_outcomes_and_sectors(scores)
    assert ranked[0].outcome_id == "00" and ranked[0].color == "green"
    assert sector == ("1", "00", "27")
    sim.reset()
    assert len(sim.wheel) == 37


@pytest.mark.parametrize("missing,reason", [("ball", "小球"), ("zero", "零号格"), ("static", "转动")])
def test_motion_lost_reference_cannot_show_ready_progress(missing, reason):
    from reflexdive.sim.base import FrameObservation
    from reflexdive.sim.roulette import RouletteSimulator, ball_travel_and_speed

    sim = RouletteSimulator()
    for i in range(49):
        t = i / 24
        ball = ball_travel_and_speed(5, 0.42, 0.015, t)[0]
        snap = sim.step(
            FrameObservation(
                t,
                i,
                ball_angle=None if missing == "ball" and i > 30 else ball,
                ball_confidence=1,
                rotor_angle=None if missing == "zero" and i > 30 else (0 if missing == "static" else -t),
                rotor_confidence=1,
                tracker_backend="motion",
            )
        )
    assert not snap.locked and reason in snap.lock_block_reason
    assert not snap.converged and not snap.pre_lock_alert and snap.progress_pct < 96
    if missing == "ball":
        assert snap.ball_angle_rad is None and not snap.ball_rev_s


def test_identical_window_frames_pause_and_recover_without_stopping():
    from reflexdive.sim.browser_feed import BrowserFrameFeed
    from reflexdive.sim.live_watch import LiveWindowPredictor
    from reflexdive.types import Rect, WindowInfo

    image = Image.new("RGB", (320, 180), "navy")
    states = []

    class Input(BrowserFrameFeed):
        def __call__(self):
            return next(frames, None)

    def samples():
        for i in range(36):
            yield i / 24, image, b"", 0
        states.append(live.snapshot())
        yield 1.6, Image.new("RGB", (320, 180), "blue"), b"", 0

    frames = samples()
    win = WindowInfo(1, 1, "Player", "test", "", Rect(0, 0, 320, 180))
    live = LiveWindowPredictor(win, frame_source=Input(), tracker_mode="motion", full_view=True)
    live._run_loop()
    assert not live.snapshot()["error"]
    assert states[0]["waiting_for_motion"] and not states[0]["locked_prediction"]
    assert not live.snapshot()["waiting_for_motion"] and live.snapshot()["frames_processed"] == 37


def test_recent_zero_with_short_occlusion_still_locks():
    from reflexdive.sim.base import FrameObservation
    from reflexdive.sim.roulette import RouletteSimulator, ball_travel_and_speed

    sim = RouletteSimulator()
    for i in range(49):
        t = i / 24
        snap = sim.step(
            FrameObservation(
                t,
                i,
                ball_angle=ball_travel_and_speed(5, 0.42, 0.015, t)[0],
                ball_confidence=1,
                rotor_angle=-t if i <= 36 else None,
                rotor_confidence=1,
                tracker_backend="motion",
            )
        )
    assert snap.locked and 1.55 <= sim.locked_snapshot().t_lock <= 1.75


def test_motion_new_orbit_after_hand_does_not_use_hand_as_launch():
    import math

    from reflexdive.sim.base import FrameObservation
    from reflexdive.sim.roulette import RouletteSimulator, ball_travel_and_speed

    sim = RouletteSimulator()
    for i in range(144):
        t = i / 24
        # 伸手、收手，再发球。手和球之间没有停播或切镜。
        hand = t < 3
        angle = 0.75 * math.sin(5 * t) if hand else 2 + ball_travel_and_speed(5, 0.42, 0.015, t - 3)[0]
        radius = 1.10 + 0.12 * math.sin(13 * t) if hand else 0.91
        if i == 93:
            angle, radius = 0.2, 1.19
        snap = sim.step(
            FrameObservation(
                t,
                i,
                ball_angle=angle,
                ball_radius_norm=radius,
                ball_confidence=1,
                rotor_angle=-t,
                rotor_confidence=1,
                tracker_backend="motion",
                wheel_pockets=38,
            )
        )
        if t < 4.55:
            assert not snap.locked
    assert snap.locked and snap.params["wheel_pockets"] == 38
    assert 4.55 <= sim.locked_snapshot().t_lock < 5.8
