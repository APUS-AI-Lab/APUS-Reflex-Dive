"""用模拟窗口和模拟客户端检查实时确认，禁止桌面采集和网络请求。"""

import math
import threading
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from reflexdive.client.reflex import ReflexResponse
from reflexdive.config import Config
from reflexdive.mac.stream import StreamFrame
from reflexdive.sim import live_watch
from reflexdive.sim.base import FrameObservation
from reflexdive.sim.browser_feed import BrowserFrameFeed
from reflexdive.sim.roulette import RouletteParams, ball_travel_and_speed
from reflexdive.sim.view_normalizer import DualEllipseGeometry, EllipseModel, RouletteFrameTracker
from reflexdive.types import CapturedFrame, Rect, WindowInfo
from reflexdive.ui import server

WINDOW = WindowInfo(72, 82, "Player", "example.player", "Roulette", Rect(0, 0, 200, 150))
DRAG = {"source": "drag", "window": "72", "pid": 82, "tracker_mode": "motion"}


def _answer(phase="spinning_on_track", probability=0.92, latency=30):
    return ReflexResponse(
        answers={"phase": {"choice": phase, "confidence": 0.98}, "lock_ready": {"noul": probability}},
        latency_ms=latency,
        model="fake",
        usage={},
    )


@pytest.fixture
def rig(monkeypatch):
    run = SimpleNamespace(
        window=WINDOW,
        captured=WINDOW,
        cfg=Config(),
        clock=150.0,
        n=142,
        live=None,
        client=Mock(),
        audio_queries=[],
        observed_rms=[],
        black=False,
        scene_cut=False,
        before_read=lambda i: None,
    )
    run.client.ask.return_value = _answer()
    run.make_client = Mock(return_value=run.client)
    for mod in (server, live_watch):
        monkeypatch.setattr(mod, "load_config", lambda: run.cfg, raising=False)
        monkeypatch.setattr(mod, "list_windows", lambda **kw: [run.window], raising=False)
    monkeypatch.setattr(server, "make_client", run.make_client)
    monkeypatch.setattr(live_watch, "time", SimpleNamespace(monotonic=lambda: run.clock))
    monkeypatch.setattr(live_watch.LiveWindowPredictor, "start", lambda self: None)
    ellipse = EllipseModel(100, 75, 86, 55)
    geom = DualEllipseGeometry(ellipse, ellipse, 200, 150, 0.95, "moving_pockets")
    monkeypatch.setattr(live_watch.ViewNormalizer, "calibrate_from_window", lambda self, images: geom)

    class FakeStream:
        def __init__(self, window, **kw):
            assert window == WINDOW
            run.capture_audio = kw["capture_audio"]
            self.index = 0

        def start(self):
            pass

        def close(self):
            pass

        def recent_audio_pcm(self, **kw):
            run.audio_queries.append(kw)
            return b"\xff\x3f" * 320, 16000

        def read(self, **kw):
            i = self.index
            run.before_read(i)
            self.index += 1
            if self.index >= run.n:
                run.live._stop_evt.set()
            color = (40 + i % 6, 80, 60) if not run.black or not 20 <= i < 55 else (0, 0, 0)
            img = Image.new("RGB", (200, 150), color)
            frame = CapturedFrame(img, WINDOW.bounds, window=run.captured)
            run.clock = 150.0 + i / 24
            return StreamFrame(frame, i + 1, 1, False, run.clock)

    monkeypatch.setattr(live_watch, "WindowStream", FakeStream)

    def observe(self, t, frame_index, image, audio):
        run.observed_rms.append(audio.rms)
        u = t if t < 10 else t - 10
        if run.black and frame_index >= 55:
            u = t - 55 / 24
        angle = ball_travel_and_speed(5.45, 0.42, 0.015, u)[0] % math.tau
        return FrameObservation(
            t=t,
            frame_index=frame_index,
            ball_angle=None if 6.5 <= t < 10 else angle,
            ball_radius_norm=0.96,
            ball_confidence=0.95,
            rotor_angle=-t % math.tau,
            rotor_confidence=0.98,
            audio_rms=audio.rms,
            tracker_backend="motion",
            scene_cut=run.scene_cut and 49 <= frame_index < 116,
        )

    monkeypatch.setattr(RouletteFrameTracker, "observe_frame", observe)
    return run


def _run(rig, *, use_reflex=True):
    rig.live = live_watch.LiveWindowPredictor(
        WINDOW,
        params=RouletteParams(mc_rollouts=64),
        tracker_mode="motion",
        full_view=True,
        use_reflex=use_reflex,
        reflex_client=rig.client,
    )
    rig.live._run_loop()
    return rig.live.snapshot()


@pytest.mark.parametrize(
    "source", [{**DRAG}, {**DRAG, "use_reflex": False}, {"source": "share", "use_reflex": True}]
)
def test_default_drag_and_anonymous_share_stay_local(rig, source):
    runtime = server.UIRuntime()
    try:
        result = runtime.start_sim_live(source)
        assert result["session"] and not runtime._sim_live.use_reflex
        rig.make_client.assert_not_called()
    finally:
        runtime.stop_sim_live()


def test_drag_gate_uses_verified_stream_and_recovers_after_black_screen(rig):
    runtime = server.UIRuntime()
    try:
        result = runtime.start_sim_live({**DRAG, "use_reflex": True})
        assert result["session"] is None and result["live"]["use_reflex"]
        rig.live = runtime._sim_live
        assert rig.live.full_view and rig.live.browser_feed is None
        assert not rig.live.capture_audio and not rig.live.notify_on_lock
        with pytest.raises(ValueError):
            runtime.submit_sim_frame({"session": None, "jpeg": "injected", "t": 0})
        rig.black = True
        rig.n = 170
        rig.live._run_loop()
        state = rig.live.snapshot()
        assert not state["error"] and not state["view_ended"]
        assert state["frames_processed"] == rig.n
        assert not rig.audio_queries and not rig.capture_audio
        assert state["locked_prediction"]["reflex_lock_prob"] == 0.92
        assert rig.client.ask.call_count == 1
    finally:
        runtime.stop_sim_live()


def test_only_literal_true_enables_assistance(rig):
    runtime = server.UIRuntime()
    try:
        with pytest.raises(ValueError):
            runtime.start_sim_live({"window": "72", "use_reflex": "false"})
        rig.make_client.assert_not_called()
    finally:
        runtime.stop_sim_live()


def test_wechat_cannot_enable_remote_drag(rig):
    rig.window = replace(WINDOW, app_name="微信", bundle_id="com.tencent.xinWeChat")
    with pytest.raises(ValueError, match="本地"):
        server.UIRuntime().start_sim_live({**DRAG, "use_reflex": True})
    rig.make_client.assert_not_called()


def test_browser_frames_cannot_enter_gate_even_if_directly_requested(rig):
    with pytest.raises(ValueError):
        live_watch.LiveWindowPredictor(
            WINDOW,
            frame_source=BrowserFrameFeed(),
            use_reflex=True,
            reflex_client=rig.client,
        )
    rig.client.ask.assert_not_called()


def test_unsupported_plugin_or_missing_client_must_not_silently_lock(rig):
    with pytest.raises(ValueError):
        live_watch.LiveWindowPredictor(WINDOW, use_reflex=True)
    with pytest.raises(ValueError):
        server.UIRuntime().start_sim_live({**DRAG, "use_reflex": True, "plugin_id": "universal_2d"})
    rig.make_client.assert_not_called()


def test_local_path_needs_no_client_request(rig):
    result = _run(rig, use_reflex=False)
    assert not result["error"] and result["locked_prediction"]
    rig.client.ask.assert_not_called()


def test_query_and_confirm_same_observation_once_per_spin(rig, monkeypatch):
    rig.n = 405
    seen = []
    orig = live_watch.RouletteSimulator.step

    def verify(sim, obs, **kw):
        seen.append(obs.frame_index)
        return orig(sim, obs, **kw)

    monkeypatch.setattr(live_watch.RouletteSimulator, "step", verify)
    result = _run(rig)
    assert not result["error"] and result["spin_count"] == 2
    assert len(seen) == len(set(seen))
    assert rig.client.ask.call_count == len(result["history"]) == 2
    for call, entry in zip(rig.client.ask.call_args_list, reversed(result["history"])):
        assert call.kwargs["state"]["timestamp_s"] == entry["t_lock"]
        assert len(call.kwargs["images"]) == 1
        assert set(call.kwargs["questions"]) == {"phase", "lock_ready"}
    assert result["lock_frame"]["frame_index"] == result["locked_prediction"]["frame_index"]
    assert result["locked_prediction"]["reflex_lock_prob"] == 0.92


@pytest.mark.parametrize(
    "bad",
    [
        _answer("occluded"),
        _answer("dropping"),
        _answer("settled"),
        _answer("waiting"),
        _answer(probability=0.12),
        _answer(latency=5000),
        TimeoutError("fake timeout"),
    ],
)
def test_rejected_or_expired_answer_never_locks_but_next_eligible_frame_can(rig, bad):
    rig.client.ask.side_effect = [bad, _answer()]
    result = _run(rig)
    assert not result["error"]
    assert rig.client.ask.call_count == 2
    calls = rig.client.ask.call_args_list
    assert calls[1].kwargs["state"]["timestamp_s"] > calls[0].kwargs["state"]["timestamp_s"]
    assert result["history"][0]["t_lock"] == calls[1].kwargs["state"]["timestamp_s"]


@pytest.mark.parametrize("changed", ["captured", "owner", "title", "rule", "missing"])
def test_revoked_or_mismatched_source_never_leaves_device(rig, changed):
    def change(i):
        if i == 26:
            if changed == "captured":
                rig.captured = replace(WINDOW, title="微信")
            elif changed == "owner":
                rig.window = replace(WINDOW, pid=97)
            elif changed == "title":
                rig.window = replace(WINDOW, title="Bank")
            elif changed == "rule":
                rig.cfg.privacy_policies = {"example.player": "local_only"}
            else:
                rig.captured = None

    rig.before_read = change
    result = _run(rig)
    rig.client.ask.assert_not_called()
    assert not result["locked_prediction"] and not result["history"]


@pytest.mark.parametrize("invalidated", ["reset", "switched", "stopped"])
def test_response_cannot_commit_after_source_or_spin_changes(rig, invalidated):
    def invalidate(**kw):
        if invalidated == "reset":
            rig.live.simulator.reset()
        elif invalidated == "switched":
            rig.window = replace(WINDOW, title="Bank")
        else:
            rig.live._stop_evt.set()
        return _answer()

    rig.client.ask.side_effect = invalidate
    result = _run(rig)
    assert rig.client.ask.called
    assert not result["locked_prediction"] and not result["history"]


def test_scene_cut_never_requests_confirmation(rig):
    rig.scene_cut = True
    rig.n = 112
    result = _run(rig)
    assert not result["error"] and not result["locked_prediction"]
    rig.client.ask.assert_not_called()


def test_unresponsive_client_cannot_freeze_monitor_or_commit_late(rig, monkeypatch):
    hold = threading.Event()
    done = threading.Event()

    def stalled(**kw):
        hold.wait(3)
        done.set()
        return _answer()

    monkeypatch.setattr(live_watch, "_GATE_MAX_AGE", 0.08, raising=False)
    rig.client.ask.side_effect = stalled
    try:
        result = _run(rig)
        assert not done.is_set() and result["frames_processed"] == rig.n
        assert not result["error"] and not result["locked_prediction"]
        assert rig.client.ask.call_count == 1
    finally:
        hold.set()
    assert done.wait(1)
    assert not rig.live.snapshot()["history"]


@pytest.mark.parametrize("assisted", [False, True])
def test_explicit_drag_audio_stays_local_and_ends_at_the_current_frame(rig, assisted):
    runtime = server.UIRuntime()
    try:
        result = runtime.start_sim_live({**DRAG, "capture_audio": True, "use_reflex": assisted})
        assert result["session"] is None and result["live"]["capture_audio"]
        rig.live = runtime._sim_live
        rig.black = True
        rig.n = 170
        rig.live._run_loop()
        state = rig.live.snapshot()
        assert not state["error"] and state["frames_processed"] == rig.n
        assert state["locked_prediction"] and rig.capture_audio
        assert rig.audio_queries == [{"max_seconds": 2.5, "through": 150 + i / 24} for i in range(rig.n)]
        assert max(rig.observed_rms) > 0.9
        if assisted:
            rig.client.ask.assert_called_once()
            fields = rig.client.ask.call_args.kwargs
            assert set(fields) == {"images", "state", "questions"}
            assert not any(key.startswith("audio") for key in fields["state"])
        else:
            rig.make_client.assert_not_called()
            rig.client.ask.assert_not_called()
    finally:
        runtime.stop_sim_live()


@pytest.mark.parametrize(
    "payload",
    [
        {"source": "share", "capture_audio": True},
        {**DRAG, "capture_audio": "true"},
        {**DRAG, "capture_audio": 1},
    ],
)
def test_unverified_or_non_boolean_audio_does_not_capture(rig, payload):
    runtime = server.UIRuntime()
    try:
        result = runtime.start_sim_live(payload)
        assert result["session"] and not result["live"]["capture_audio"]
        rig.make_client.assert_not_called()
    finally:
        runtime.stop_sim_live()


@pytest.mark.parametrize("audio", [True, False])
def test_regular_live_window_keeps_audio_default_and_respects_disable(rig, audio):
    runtime = server.UIRuntime()
    try:
        payload = {"window": "72", "tracker_mode": "motion", "notify_on_lock": False}
        if not audio:
            payload["capture_audio"] = False
        runtime.start_sim_live(payload)
        rig.live = runtime._sim_live
        rig.live._run_loop()
        assert not rig.live.snapshot()["error"]
        assert rig.capture_audio is audio and bool(rig.audio_queries) is audio
        if not audio:
            assert max(rig.observed_rms) == 0
        rig.make_client.assert_not_called()
    finally:
        runtime.stop_sim_live()


@pytest.mark.parametrize("stale", ["index", "time"])
def test_tracker_output_must_describe_current_pixels(rig, monkeypatch, stale):
    observe = RouletteFrameTracker.observe_frame

    def wrong_frame(self, t, frame_index, image, audio):
        obs = observe(self, t, frame_index, image, audio)
        if stale == "index":
            return replace(obs, frame_index=frame_index - 1)
        return replace(obs, t=t - 1 / 24)

    monkeypatch.setattr(RouletteFrameTracker, "observe_frame", wrong_frame)
    result = _run(rig)
    assert result["frames_processed"] == rig.n and not result["error"]
    assert not result["locked_prediction"]
    rig.client.ask.assert_not_called()


def test_clock_expiry_cannot_confirm_even_when_reported_latency_is_small(rig):
    def stale(**kwargs):
        rig.clock += 1.0
        return _answer()

    rig.client.ask.side_effect = stale
    result = _run(rig)
    assert rig.client.ask.called and not result["error"]
    assert not result["locked_prediction"]


def test_changed_permissions_during_encoding_block_the_request(rig, monkeypatch):
    from reflexdive.sim import pipeline

    encode = pipeline.encode_image_data_url

    def revoke(*args, **kwargs):
        rig.cfg.privacy_policies = {"example.player": "local_only"}
        return encode(*args, **kwargs)

    monkeypatch.setattr(pipeline, "encode_image_data_url", revoke)
    result = _run(rig)
    assert not result["locked_prediction"]
    rig.client.ask.assert_not_called()


def test_occlusion_at_the_lock_boundary_waits_for_current_ball_evidence(rig, monkeypatch):
    observe = RouletteFrameTracker.observe_frame

    def observe_covered(self, t, frame_index, image, audio):
        obs = observe(self, t, frame_index, image, audio)
        if 53 <= frame_index < 58:
            return replace(obs, ball_angle=None, ball_radius_norm=None, ball_confidence=0.0)
        return obs

    monkeypatch.setattr(RouletteFrameTracker, "observe_frame", observe_covered)
    result = _run(rig)
    assert not result["error"] and result["locked_prediction"]
    assert result["locked_prediction"]["frame_index"] >= 58
    assert rig.client.ask.call_count == 1


def test_second_confirmation_does_not_reuse_track_behind_occlusion(rig, monkeypatch):
    observe = RouletteFrameTracker.observe_frame

    def observe_covered(self, t, frame_index, image, audio):
        obs = observe(self, t, frame_index, image, audio)
        if 64 <= frame_index < 69:
            return replace(obs, ball_angle=None, ball_radius_norm=None, ball_confidence=0.0)
        return obs

    monkeypatch.setattr(RouletteFrameTracker, "observe_frame", observe_covered)
    rig.client.ask.side_effect = [_answer("occluded"), _answer()]
    result = _run(rig)
    assert not result["error"] and result["locked_prediction"]
    assert result["locked_prediction"]["frame_index"] >= 69
    assert rig.client.ask.call_count == 2


def _sector_answer(selection="s3"):
    response = _answer()
    response.answers["sector"] = {
        "choice": selection,
        "confidence": 0.92,
        "probabilities": {
            **{f"s{i}": 0.92 if selection == f"s{i}" else 0.01 for i in range(8)},
            "unknown": 0.92 if selection == "unknown" else 0.01,
        },
    }
    return response


def test_ranked_current_frame_only(rig):
    rig.client.ask.return_value = _sector_answer()
    rt = server.UIRuntime()
    try:
        rt.start_sim_live({**DRAG, "use_reflex": True, "rank_with_reflex": True})
        rig.live = rt._sim_live
        rig.live._run_loop()
        state = rig.live.snapshot()
        assert not state["error"] and state["history"]
        call = rig.client.ask.call_args
        assert set(call.kwargs["questions"]) == {"phase", "lock_ready", "sector"}
        assert not any(key.startswith("audio") for key in call.kwargs["state"])
        trajectory = call.kwargs["state"]["motion"]
        assert 4 <= len(trajectory["ball"]) <= 16
        assert max(t for t, _ in trajectory["ball"]) <= 0
        entry = state["history"][0]
        assert entry["decision"]["sector"] == "s3"
        assert entry["decision"]["applied"]
        assert entry["top5"] == state["locked_prediction"]["top5"] == state["lock_frame"]["top5"]
        assert entry["primary"] == entry["top5"][0]["label"]
    finally:
        rt.stop_sim_live()


@pytest.mark.parametrize(
    "payload",
    [
        {**DRAG, "rank_with_reflex": True},
        {"source": "share", "rank_with_reflex": True, "use_reflex": True},
        {**DRAG, "rank_with_reflex": "true", "use_reflex": True},
    ],
)
def test_no_implicit_consent_for_ranking(rig, payload):
    rt = server.UIRuntime()
    try:
        with pytest.raises(ValueError):
            rt.start_sim_live(payload)
        rig.make_client.assert_not_called()
    finally:
        rt.stop_sim_live()


@pytest.mark.parametrize("phase", ["dropping", "waiting", "settled", "occluded", "invalid"])
def test_live_gate_never_locks_off_track(rig, phase):
    rig.client.ask.return_value = _answer(phase)
    assert not _run(rig)["history"]
    call = rig.client.ask.call_args
    assert call is not None
    assert rig.live._gate_status != "画面已确认"


def test_ranked_observation_stays_frozen_during_network_wait(rig):
    released = threading.Event()
    entered = threading.Event()
    seen = []

    def delayed(**kwargs):
        seen.append(kwargs["state"]["timestamp_s"])
        entered.set()
        if not released.wait(0.3):
            raise TimeoutError("采集被阻塞")
        return _sector_answer()

    def on_read(index):
        if entered.is_set() and index > (seen[0] + 0.22) * 24:
            released.set()

    rig.client.ask.side_effect = delayed
    rig.before_read = on_read
    rig.live = live_watch.LiveWindowPredictor(
        WINDOW,
        tracker_mode="motion",
        full_view=True,
        use_reflex=True,
        reflex_client=rig.client,
        rank_with_reflex=True,
    )
    rig.live._run_loop()
    state = rig.live.snapshot()
    assert not state["error"] and released.is_set()
    assert state["history"] and len(seen) == 1
    first = state["history"][0]
    assert first["t_lock"] == seen[0]
    assert first["decision"]["delay_s"] >= 0.2
    assert first["decision"]["lead_at_decision"] < first["lead_seconds"]


@pytest.mark.parametrize("invalid", ["weak", "unknown", "partial", "bad", "missing"])
def test_invalid_or_weak_sector_preserves_physics(rig, invalid):
    answer = _sector_answer("unknown" if invalid == "unknown" else "s3")
    votes = answer.answers["sector"]["probabilities"]
    if invalid == "weak":
        votes.update(s3=0.42, s2=0.51)
    if invalid == "partial":
        del votes["s5"]
    if invalid == "bad":
        votes["s6"] = float("nan")
    if invalid == "missing":
        del answer.answers["sector"]
    rig.client.ask.return_value = answer
    rig.live = live_watch.LiveWindowPredictor(
        WINDOW,
        tracker_mode="motion",
        full_view=True,
        use_reflex=True,
        reflex_client=rig.client,
        rank_with_reflex=True,
    )
    rig.live._run_loop()
    state = rig.live.snapshot()
    assert not state["error"] and len(state["history"]) == 1
    decision = state["history"][0]["decision"]
    assert not decision["applied"] and decision["before"] == decision["after"]


@pytest.mark.parametrize("wheel_size", [37, 38])
def test_sector_map_covers_wheel_including_double_zero(wheel_size):
    from reflexdive.sim.reflex_rank import sector_groups, sector_vote
    from reflexdive.sim.roulette import AMERICAN_WHEEL, EUROPEAN_WHEEL

    wheel = AMERICAN_WHEEL if wheel_size == 38 else EUROPEAN_WHEEL
    groups = sector_groups(wheel)
    assert sum(groups.values(), []) == list(map(str, wheel))
    vote = sector_vote(_sector_answer(), groups)
    assert len(vote["weights"]) == wheel_size
    assert ("00" in vote["weights"]) == (wheel_size == 38)
    assert sum(vote["weights"].values()) == pytest.approx(1)


@pytest.mark.parametrize("case", ["expired", "cut", "no", "timeout", "wrong_owner"])
def test_ranked_refuses_stale_or_interrupted_reply(rig, case):
    def respond(**kwargs):
        if case == "timeout":
            raise TimeoutError()
        if case == "wrong_owner":
            rig.window = replace(WINDOW, pid=188)
        if case == "cut":
            rig.live.simulator.reset()
        answer = _sector_answer()
        if case == "expired":
            answer.latency_ms = 2100
        if case == "no":
            answer.answers["phase"]["choice"] = "dropping"
        return answer

    rig.client.ask.side_effect = respond
    rig.live = live_watch.LiveWindowPredictor(
        WINDOW,
        tracker_mode="motion",
        full_view=True,
        use_reflex=True,
        reflex_client=rig.client,
        rank_with_reflex=True,
    )
    rig.live._run_loop()
    assert rig.client.ask.call_count == 1 and not rig.live.snapshot()["history"]


def test_no_retransmit_of_ranked_image_on_lost_connection(rig, monkeypatch):
    from reflexdive.client.reflex import ReflexClient, ReflexError

    client = ReflexClient("http://127.0.0.1:8100")
    conn = Mock()
    conn.request.side_effect = TimeoutError()
    monkeypatch.setattr(client, "_connect", lambda: conn)
    live = live_watch.LiveWindowPredictor(
        WINDOW, use_reflex=True, rank_with_reflex=True, reflex_client=client
    )
    with pytest.raises(ReflexError):
        live.reflex_client.ask(state={}, questions={}, images=["fake"])
    assert conn.request.call_count == 1
