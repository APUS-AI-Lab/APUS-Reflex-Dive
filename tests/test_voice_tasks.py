"""Voice input, routing and interruption tests. No microphone, model or OS input."""

from dataclasses import replace
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reflexdive.config import Config
from reflexdive.engine.session import TaskSession, TaskStopped
from reflexdive.recipes import voice_copilot as voice
from reflexdive.types import Candidate, Rect, SafetyVerdict, WindowInfo

WIN = WindowInfo(7, 11, "Reports", "test.app", "Private report", Rect(10, 20, 500, 320))
BUTTON = Candidate("c0", 0, "Preview", "Button", "ax", Rect(20, 30, 80, 28), Rect(30, 50, 80, 28), 100, 200)
RESPONSE = SimpleNamespace(latency_ms=51)
GATE = (0.94, 0.96, "click_ui", 0.92, RESPONSE)
SCROLL = "Please scroll down until you see the blue marker. Click Finish once. Stop when you see Completed."


@pytest.fixture
def h(monkeypatch):
    monkeypatch.setattr(voice, "desktop_available", lambda: True)
    h = SimpleNamespace(
        client=Mock(),
        cfg=Config(),
        log=Mock(),
        session=TaskSession(5),
        stt=Mock(last_ms=133),
        resolve=Mock(return_value=WIN),
        halo=Mock(),
        record=Mock(return_value=b"pcm"),
        sense=Mock(return_value=SimpleNamespace(frame=SimpleNamespace(window=WIN), candidates=[BUTTON])),
    )
    h.client.decide_speech.return_value = GATE
    h.client.decide_target.return_value = (BUTTON, 0.90, 0.02, 0.01, RESPONSE)
    h.task = SimpleNamespace(
        completed=True,
        used_slow_planner=False,
        status="completed",
        notes="Verified",
        steps_executed=["click"],
        turns=1,
        safety=None,
        total_ms=123,
        acted=True,
        action_method="ax_press",
        target=BUTTON,
        target_conf=0.90,
    )
    h.do = Mock(return_value=h.task)
    monkeypatch.setattr(voice, "run_do", h.do, raising=False)
    monkeypatch.setattr(voice, "resolve_target_window", h.resolve)
    monkeypatch.setattr(voice, "frontmost_app_name", lambda: "Secret App", raising=False)
    monkeypatch.setattr(voice, "sense", h.sense)
    monkeypatch.setattr(voice, "show_point_overlay", h.halo)
    monkeypatch.setattr(voice, "LocalWhisperSTT", lambda model: h.stt)
    monkeypatch.setattr(voice, "record_utterance_vad", h.record)
    monkeypatch.setattr(
        voice, "execute_safe_click", Mock(side_effect=AssertionError("bypassed run_do")), raising=False
    )

    def run(**kw):
        return voice.run_voice(h.client, h.cfg, window_query="Reports", log=h.log, session=h.session, **kw)

    h.run = run
    return h


@pytest.mark.parametrize(
    "goal,forced",
    [
        ("Please click Stop Video button.", False),
        (SCROLL, False),
        ("Scroll down two pages.", True),
        ("搜索报告并打开第二个结果", False),
    ],
)
def test_writes_share_the_task_execution_and_pinned_window(h, goal, forced):
    result = h.run(
        text_override=goal,
        max_turns=5,
        dry_run=True,
        force_planner=forced,
        foreground=True,
        allow_mouse=True,
        show_halo=False,
    )
    h.do.assert_called_once_with(
        h.client,
        h.cfg,
        goal=goal,
        window_query="7",
        max_turns=5,
        dry_run=True,
        allow_mouse=True,
        force_planner=forced,
        foreground=True,
        show_halo=False,
        session=h.session,
        log=h.log,
    )
    assert h.session.target == WIN
    assert result.task is h.task and result.target == BUTTON and result.target_conf == 0.9
    assert result.target_ms == 123 and result.acted and result.action_method == "ax_press"
    assert result.speech_gate_ms == 51 and not result.filtered
    assert "Private report" not in str(h.client.decide_speech.call_args)
    assert "Secret App" not in str(h.client.decide_speech.call_args)
    assert goal not in str(h.log.mock_calls)
    h.sense.assert_not_called()
    h.stt.ensure_loaded.assert_not_called()


@pytest.mark.parametrize(
    "gate,status",
    [
        ((0.999, 0.23, "click_ui", 0.99, RESPONSE), "paused"),
        ((0.999, float("nan"), "click_ui", 0.99, RESPONSE), "paused"),
        ((0.1, 0.99, "click_ui", 0.99, RESPONSE), "filtered"),
        ((0.99, 0.99, "ignore", 0.99, RESPONSE), "filtered"),
        ((0.99, 0.99, "unknown", 0.99, RESPONSE), "paused"),
        ((0.99, 0.99, "watch_screen", 0.99, RESPONSE), "paused"),
    ],
)
def test_gate_never_exposes_screen_on_incomplete_background_or_unknown_intent(h, gate, status):
    h.client.decide_speech.return_value = gate
    result = h.run(text_override="Open Preview")
    assert result.task.status == h.session.status == status and result.filtered
    assert not result.task.completed and not result.acted
    h.sense.assert_not_called()
    h.do.assert_not_called()


@pytest.mark.parametrize(
    "sentence",
    [
        "Please open the preview of the December report for the year.",
        "Click the…",
        "Scroll down and then",
        "请先点击预览然后",
        "打开那个",
        "click it",
        "Click Preview, actually, click Print.",
        "点击预览，不对，改成打印",
        "   ",
    ],
)
def test_dangling_or_ambiguous_directives_wait_for_clarification_even_with_high_scores(h, sentence):
    result = h.run(text_override=sentence)
    assert result.task.status == "paused" and not result.acted
    h.sense.assert_not_called()
    h.do.assert_not_called()


@pytest.mark.parametrize("word", ["停！", "停止。", "取消", "先别点击", "Stop now.", "Wait!", "Never mind"])
def test_stop_is_local_before_window_model_and_capture(h, word):
    result = h.run(text_override=word)
    assert result.task.status == "cancelled" and not result.acted and h.session.cancelled()
    h.resolve.assert_not_called()
    h.client.decide_speech.assert_not_called()
    h.sense.assert_not_called()
    h.do.assert_not_called()


@pytest.mark.parametrize(
    "word,intent,flag",
    [
        ("只看预览按钮，别点击", "click_ui", False),
        ("Just show me Preview.", "click_ui", False),
        ("Click Preview", "point_only", False),
        ("Click Preview", "click_ui", True),
    ],
)
def test_point_always_stays_read_only_even_when_forced(h, word, intent, flag):
    h.client.decide_speech.return_value = (0.95, 0.96, intent, 0.99, RESPONSE)
    result = h.run(text_override=word, force_planner=True, foreground=True, allow_mouse=True, point_only=flag)
    assert result.task.completed and result.target == BUTTON and result.action_method == "point_overlay"
    h.halo.assert_called_once()
    h.do.assert_not_called()


def test_point_no_confident_match_does_not_click_or_overlay(h):
    h.client.decide_target.return_value = (None, 0.05, 0.01, 0.01, RESPONSE)
    result = h.run(text_override="Show me Preview", point_only=True)
    assert result.task.status == "paused" and not result.acted
    h.halo.assert_not_called()
    h.do.assert_not_called()


@pytest.mark.parametrize(
    "window,status",
    [
        (None, "paused"),
        (replace(WIN, app_name="1Password"), "blocked"),
        (replace(WIN, title="Bank Account"), "blocked"),
        (replace(WIN, app_name="WeChat"), "blocked"),
    ],
)
def test_privacy_and_binding_checked_before_speech_gate(h, window, status):
    h.resolve.return_value = window
    result = h.run(text_override="Click Preview")
    assert result.task.status == status and not result.acted
    h.client.decide_speech.assert_not_called()
    h.sense.assert_not_called()
    h.do.assert_not_called()


def test_local_read_only_can_point_but_never_dispatch(h):
    h.cfg = Config(backend="mlx", mlx_mode="inprocess", privacy_policies={"reports": "read_only"})
    result = h.run(text_override="Click Preview")
    assert result.task.status == "blocked" and not result.acted
    h.do.assert_not_called()
    h.session = TaskSession()
    result = h.run(text_override="Show me Preview", point_only=True)
    assert result.task.completed and result.target == BUTTON
    h.do.assert_not_called()


def test_recheck_privacy_after_model_returns(h):
    def gate(**kwargs):
        h.resolve.return_value = replace(WIN, title="1Password")
        return GATE

    h.client.decide_speech.side_effect = gate
    result = h.run(text_override="Click Preview")
    assert result.task.status == "blocked"
    h.sense.assert_not_called()
    h.do.assert_not_called()


def test_cancellation_during_grounding_prevents_late_overlay(h):
    def late(**kwargs):
        h.session.cancel()
        return BUTTON, 0.93, 0.01, 0.01, RESPONSE

    h.client.decide_target.side_effect = late
    result = h.run(text_override="Show me Preview", point_only=True)
    assert result.task.status == "cancelled" and not result.acted
    h.halo.assert_not_called()
    h.do.assert_not_called()


def test_wav_preserves_stt_and_safety_results(h):
    h.stt.transcribe_wav.return_value = "Please click Pay 1299 Now."
    h.task.completed = h.task.acted = False
    h.task.status = "blocked"
    h.task.safety = SafetyVerdict("red", False, 0.99, "Payment")
    result = h.run(wav_file="pay.wav")
    h.stt.transcribe_wav.assert_called_once_with("pay.wav")
    h.record.assert_not_called()
    assert result.stt_ms == 133 and result.task.status == "blocked"
    assert not result.acted and not result.safety.allowed


def test_mic_one_shot_preserves_interface(h):
    h.stt.transcribe_pcm.return_value = "Click Preview"
    result = voice.run_voice(h.client, h.cfg, window_query="Reports", show_halo=False)
    assert result.stt_ms == 133 and result.acted
    assert h.do.call_args.kwargs["max_turns"] == 4
    h.stt.transcribe_pcm.assert_called_once_with(b"pcm")


@pytest.mark.parametrize("pcm,transcript,error", [(None, "", "No speech"), (b"pcm", "", "transcribed")])
def test_mic_one_shot_no_input(h, pcm, transcript, error):
    h.record.return_value = pcm
    h.stt.transcribe_pcm.return_value = transcript
    with pytest.raises(RuntimeError, match=error):
        h.run()
    h.do.assert_not_called()


def test_mic_loop_cancels_old_task_before_transcribing_next_phrase(h):
    entered = Event()
    late = Event()
    blocked = Event()
    sent = []
    active = []

    def drive(*args, session, **kwargs):
        active.append(session)
        entered.set()
        assert late.wait(2)
        try:
            with session.dispatch():
                sent.append("late click")
        except TaskStopped:
            blocked.set()
        return h.task

    def record(**kwargs):
        if h.record.call_count == 1:
            return b"first"
        assert entered.wait(2)
        return b"stop"

    def transcribe(pcm):
        if pcm == b"first":
            return "Click Preview"
        assert active[0].cancelled()
        late.set()
        return "停"

    h.record.side_effect = record
    h.stt.transcribe_pcm.side_effect = transcribe
    h.do.side_effect = drive
    result = h.run(loop=True)
    assert result.task.status == "cancelled" and blocked.wait(2)
    assert not sent and h.client.decide_speech.call_count == 1


def test_cancel_while_gating_never_reaches_model_or_screen(h):
    def gate(**kwargs):
        h.session.cancel()
        return GATE

    h.client.decide_speech.side_effect = gate
    result = h.run(text_override="Click Preview")
    assert result.task.status == h.session.status == "cancelled"
    h.do.assert_not_called()
    h.sense.assert_not_called()


def test_cancelled_session_never_opens_microphone(h):
    h.session.cancel()
    assert h.run(loop=True).task.status == "cancelled"
    h.stt.ensure_loaded.assert_not_called()
    h.record.assert_not_called()


def test_changed_pid_cannot_replace_window_while_gating(h):
    h.resolve.side_effect = [WIN, replace(WIN, pid=1234)]
    assert h.run(text_override="Click Preview").task.status == "blocked"
    h.do.assert_not_called()


def test_changed_geometry_prevents_stale_overlay(h):
    def late(**kwargs):
        h.resolve.return_value = replace(WIN, bounds=Rect(45, 50, 375, 200))
        return BUTTON, 0.99, 0.01, 0.1, RESPONSE

    h.client.decide_target.side_effect = late
    result = h.run(text_override="Show me Preview.", point_only=True)
    assert result.task.status == "paused" and not result.acted
    h.halo.assert_not_called()


def test_point_only_no_halo_no_input_or_false_click(h):
    result = h.run(text_override="Just show me Preview, don't click.", show_halo=False)
    assert result.task.completed and result.task.action_method == "point_target" and not result.acted
    h.halo.assert_not_called()
    h.do.assert_not_called()


@pytest.mark.parametrize("error,status", [(RuntimeError, "paused"), (PermissionError, "blocked")])
def test_model_or_capture_error_suppresses_private_details_and_stops(h, error, status):
    h.sense.side_effect = error("private document")
    result = h.run(text_override="Show me Preview", point_only=True)
    assert result.task.status == status and "private document" not in str(h.log.mock_calls)
    h.halo.assert_not_called()
    h.do.assert_not_called()


def test_loop_replacement_is_read_only_and_serial(h):
    planning = Event()
    started_point = Event()
    first = []

    def busy(*args, session, **kwargs):
        first.append(session)
        planning.set()
        with pytest.raises(TaskStopped):
            session.wait(2)
        return h.task

    def record(**kwargs):
        match h.record.call_count:
            case 1:
                return b"send"
            case 2:
                assert planning.wait(2)
                return b"only"
            case _:
                assert started_point.wait(2)
                return b"stop"

    h.record.side_effect = record
    h.do.side_effect = busy
    h.stt.transcribe_pcm.side_effect = ["Send this report.", "改口，只看预览位置", "停"]
    h.halo.side_effect = lambda *args, **kwargs: started_point.set()
    result = h.run(loop=True)
    assert result.task.status == "cancelled" and first[0].cancelled()
    assert h.do.call_count == h.halo.call_count == 1


def test_loop_does_not_follow_same_name_to_another_window(h):
    h.session.bind(WIN)
    gate = Event()
    h.resolve.return_value = replace(WIN, window_id=42)

    def record(**kwargs):
        if h.record.call_count == 1:
            return b"click"
        assert gate.wait(2)
        return b"stop"

    def collect(log):
        if "blocked" in log or "addressed=" in log:
            gate.set()

    h.log.side_effect = collect
    h.record.side_effect = record
    h.stt.transcribe_pcm.side_effect = ["Click Preview", "Stop"]
    result = h.run(loop=True)
    assert result.task.status == "cancelled"
    h.client.decide_speech.assert_not_called()
    h.do.assert_not_called()


def test_scroll_and_action_is_distinct_from_passive_monitoring(h):
    h.client.decide_speech.return_value = (0.94, 0.96, "drive_ui", 0.94, RESPONSE)
    result = h.run(text_override=SCROLL)
    assert result.task.completed and h.do.call_args.kwargs["goal"] == SCROLL


def test_speech_gate_has_an_active_navigation_option():
    from reflexdive.client.reflex import ReflexClient

    client = ReflexClient("http://localhost")
    client.ask = Mock(
        return_value=Mock(prob=Mock(return_value=0.95), choice=Mock(return_value=("drive_ui", 0.9, {})))
    )
    client.decide_speech(transcript=SCROLL)
    options = client.ask.call_args.kwargs["questions"]["intent"]["criteria"]
    assert "scroll" in options["drive_ui"].lower() and "watch_screen" in options


def test_point_capture_must_belong_to_the_authorized_window(h):
    h.sense.return_value.frame.window = replace(WIN, pid=19, app_name="1Password")
    result = h.run(text_override="Please point to Preview", point_only=True)
    assert result.task.status == "blocked" and not result.acted
    h.client.decide_target.assert_not_called()
    h.halo.assert_not_called()


@pytest.mark.parametrize(
    "invalid", [replace(BUTTON, is_secure=True), replace(BUTTON, global_rect=Rect(-400, -400, 25, 20))]
)
def test_no_point_overlay_for_private_or_off_window_target(h, invalid):
    h.sense.return_value.candidates = [invalid]
    h.client.decide_target.return_value = (invalid, 0.94, 0.1, 0.3, RESPONSE)
    result = h.run(text_override="Just show me Preview")
    assert result.task.status in ("paused", "blocked") and not result.acted
    h.halo.assert_not_called()


@pytest.mark.parametrize("options", [{}, {"loop": True}, {"wav_file": "input.wav"}])
def test_cancel_during_whisper_load_never_opens_audio_or_transcribes(h, options):
    h.stt.ensure_loaded.side_effect = h.session.cancel
    h.stt.transcribe_wav.return_value = "Click Preview"
    h.stt.transcribe_pcm.return_value = "Click Preview"
    result = h.run(**options)
    assert result.task.status == "cancelled" and not result.transcript
    h.record.assert_not_called()
    h.stt.transcribe_pcm.assert_not_called()
    h.stt.transcribe_wav.assert_not_called()
    h.client.decide_speech.assert_not_called()


def test_cancel_immediately_before_opening_microphone(h):
    def notify(log):
        if "Listening" in log:
            h.session.cancel()

    h.log.side_effect = notify
    h.stt.transcribe_pcm.return_value = "Click Preview"
    assert h.run().task.status == "cancelled"
    h.record.assert_not_called()


@pytest.mark.parametrize("loop", [False, True])
@pytest.mark.parametrize("pcm", [None, b"pcm"])
def test_cancel_while_recording_prevents_transcription_and_is_not_a_timeout(h, loop, pcm):
    def capture(**options):
        h.session.cancel()
        return pcm

    h.record.side_effect = capture
    h.stt.transcribe_pcm.return_value = "Click Preview"
    result = h.run(loop=loop)
    assert result.task.status == "cancelled" and result.transcript == ""
    assert h.record.call_args.kwargs["cancelled"]()
    h.stt.transcribe_pcm.assert_not_called()
    h.client.decide_speech.assert_not_called()


@pytest.mark.parametrize("options", [{}, {"wav_file": "input.wav"}, {"loop": True}])
def test_cancel_during_transcription_discards_private_text(h, options):
    def transcribe(audio):
        h.session.cancel()
        return "Private dictated text"

    h.stt.transcribe_wav.side_effect = transcribe
    h.stt.transcribe_pcm.side_effect = transcribe
    result = h.run(**options)
    assert result.task.status == "cancelled" and result.transcript == ""
    h.client.decide_speech.assert_not_called()
    h.do.assert_not_called()


@pytest.fixture
def microphone(monkeypatch):
    import sys
    from unittest.mock import MagicMock

    from reflexdive.audio import stt

    stream = MagicMock()
    device = MagicMock()
    device.InputStream.return_value.__enter__.return_value = stream
    numeric = MagicMock()
    numeric.square.side_effect = lambda frame: frame.energy**2
    numeric.mean.side_effect = lambda value: value
    numeric.sqrt.side_effect = lambda value: value**0.5
    monkeypatch.setitem(sys.modules, "numpy", numeric)
    monkeypatch.setitem(sys.modules, "sounddevice", device)
    return SimpleNamespace(stt=stt, device=device, stream=stream, numeric=numeric)


def test_cancelled_vad_never_opens_device(microphone):
    assert microphone.stt.record_utterance_vad(cancelled=lambda: True) is None
    microphone.device.InputStream.assert_not_called()


@pytest.mark.parametrize("level", [0, 0.2])
def test_vad_cancellation_mid_block_closes_device_and_discards_partial_audio(microphone, level):
    stop = Event()
    onset = Mock()

    def read(count):
        assert count == 800  # 50ms at 16kHz
        if microphone.stream.read.call_count == 3:
            stop.set()
        elif microphone.stream.read.call_count > 3:
            pytest.fail("VAD read another block after cancellation")
        return Mock(energy=level), False

    microphone.stream.read.side_effect = read
    assert microphone.stt.record_utterance_vad(cancelled=stop.is_set, on_speech_start=onset) is None
    assert onset.call_count == int(level > 0)
    assert microphone.stream.read.call_count == 3
    microphone.device.InputStream.return_value.__exit__.assert_called_once()
    microphone.numeric.concatenate.assert_not_called()


def test_vad_default_still_returns_pcm(microphone, monkeypatch):
    monkeypatch.setattr(microphone.stt, "time", SimpleNamespace(monotonic=Mock(side_effect=[0, 0.05, 0.85])))
    microphone.stream.read.side_effect = [(Mock(energy=0.2), False), (Mock(energy=0), False)]
    output = microphone.numeric.clip.return_value.__mul__.return_value.astype.return_value
    output.tobytes.return_value = b"recorded"
    assert microphone.stt.record_utterance_vad() == b"recorded"
    microphone.device.InputStream.return_value.__exit__.assert_called_once()


def test_second_speech_onset_interrupts_before_vad_returns_pcm(h):
    started = Event()
    active = []

    def execute(*args, session, **kwargs):
        active.append(session)
        started.set()
        with pytest.raises(TaskStopped):
            session.wait(2)
        return h.task

    def capture(**options):
        if h.record.call_count == 1:
            return b"command"
        assert started.wait(2)
        options["on_speech_start"]()
        assert active[0].cancelled()
        return b"stop"

    h.record.side_effect = capture
    h.stt.transcribe_pcm.side_effect = ["Click Preview", "stop"]
    h.do.side_effect = execute
    assert h.run(loop=True).task.status == "cancelled"
    assert h.do.call_count == 1


@pytest.mark.parametrize("phase", ["capture", "target"])
def test_point_rechecks_live_window_privacy_before_upload_and_before_overlay(h, phase):
    def restrict(**kwargs):
        h.resolve.return_value = replace(WIN, title="1Password")
        return BUTTON, 0.99, 0.01, 0.01, RESPONSE

    if phase == "capture":

        def capture(window, **kwargs):
            restrict()
            return h.sense.return_value

        h.sense.side_effect = capture
    else:
        h.client.decide_target.side_effect = restrict
    result = h.run(text_override="Just show me Preview")
    assert result.task.status == "blocked" and not result.acted
    assert h.client.decide_target.call_count == int(phase == "target")
    h.halo.assert_not_called()
    h.do.assert_not_called()


@pytest.mark.parametrize("phase", ["frame", "before_grounding", "after_grounding"])
def test_point_refuses_stale_document_or_geometry_in_same_window(h, phase):
    unrelated = replace(WIN, title="Other report")
    if phase == "frame":
        h.sense.return_value.frame.window = unrelated
    if phase == "before_grounding":
        h.resolve.side_effect = [WIN, WIN, replace(WIN, bounds=Rect(40, 45, 500, 320)), WIN]
    if phase == "after_grounding":
        h.resolve.side_effect = [WIN, WIN, WIN, unrelated]
    result = h.run(text_override="Just show me Preview")
    assert result.task.status == "paused" and not result.acted
    assert h.client.decide_target.call_count == int(phase == "after_grounding")
    h.halo.assert_not_called()


def test_vad_cancel_during_import_or_stream_opening(microphone):
    stop = Mock(side_effect=[False, True])
    assert microphone.stt.record_utterance_vad(cancelled=stop) is None
    microphone.device.InputStream.assert_not_called()
    stop = Mock(side_effect=[False, False, True])
    assert microphone.stt.record_utterance_vad(cancelled=stop) is None
    microphone.stream.read.assert_not_called()
    microphone.device.InputStream.return_value.__exit__.assert_called_once()


def test_vad_timeout_keeps_default_no_speech_result(microphone, monkeypatch):
    monkeypatch.setattr(microphone.stt, "time", SimpleNamespace(monotonic=Mock(side_effect=[0, 21])))
    assert microphone.stt.record_utterance_vad() is None
    microphone.stream.read.assert_not_called()


def test_vad_max_duration_preserves_pre_roll_limit(microphone, monkeypatch):
    clock = [0, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.40, 13]
    monkeypatch.setattr(microphone.stt, "time", SimpleNamespace(monotonic=Mock(side_effect=clock)))
    microphone.stream.read.side_effect = [(Mock(energy=0), False)] * 7 + [(Mock(energy=0.2), False)]
    output = microphone.numeric.clip.return_value.__mul__.return_value.astype.return_value
    output.tobytes.return_value = b"bounded"
    assert microphone.stt.record_utterance_vad() == b"bounded"
    assert len(microphone.numeric.concatenate.call_args.args[0]) == 6


@pytest.mark.parametrize("loop", [False, True])
def test_locked_desktop_does_not_open_microphone(h, monkeypatch, loop):
    monkeypatch.setattr(voice, "desktop_available", lambda: False, raising=False)
    h.record.side_effect = AssertionError("mic opened while locked")
    result = h.run(loop=loop)
    assert result.task.status == "cancelled" and not h.record.called
    assert not h.stt.transcribe_pcm.called and not h.do.called


@pytest.mark.parametrize("loop", [False, True])
def test_desktop_lock_discards_current_audio(h, monkeypatch, loop):
    available = [True]
    monkeypatch.setattr(voice, "desktop_available", lambda: available[0], raising=False)

    def record(**kwargs):
        available[0] = False
        assert kwargs["cancelled"]()
        return b"stale"

    h.record.side_effect = record
    result = h.run(loop=loop)
    assert result.task.status == "cancelled" and not h.stt.transcribe_pcm.called
    assert not h.do.called


@pytest.mark.parametrize("title", ["Bank portal", "1Password", "WeChat"])
@pytest.mark.parametrize("changed", ["before_recording", "during_transcription"])
def test_bound_window_privacy_survives_title_change_before_speech_gate(h, title, changed):
    # Same PID, bundle and window ID. Switching a browser tab must not let the
    # original private request be sent to the remote gate under its public title.
    private = replace(WIN, title=title)
    public = replace(WIN, title="Public reports")
    h.cfg = Config(backend="remote")
    h.session.bind(private)
    h.resolve.return_value = private if changed == "during_transcription" else public

    def transcribe(_pcm):
        h.resolve.return_value = public
        return "Click Preview"

    h.stt.transcribe_pcm.side_effect = transcribe
    result = h.run()
    status = result.task.status
    h.client.decide_speech.assert_not_called()
    h.client.decide_target.assert_not_called()
    h.sense.assert_not_called()
    h.do.assert_not_called()
    assert status == "blocked"


def test_new_voice_session_pins_private_title_before_local_transcription(h):
    # CLI voice sessions do not arrive with a target already bound by the menu.
    h.resolve.return_value = replace(WIN, title="Bank portal")

    def transcribe(_pcm):
        h.resolve.return_value = WIN
        return "Click Preview"

    h.stt.transcribe_pcm.side_effect = transcribe
    result = h.run()
    status = result.task.status
    h.client.decide_speech.assert_not_called()
    h.do.assert_not_called()
    assert status == "blocked"


@pytest.mark.parametrize("loop", [False, True])
def test_private_title_at_voice_onset_cannot_be_erased_by_a_later_tab_switch(h, loop):
    command_seen = Event()
    h.session.bind(WIN)

    def record(**options):
        if h.record.call_count > 1:
            assert command_seen.wait(2)
            return b"stop"
        h.resolve.return_value = replace(WIN, title="Bank portal")
        if onset := options.get("on_speech_start"):
            onset()
        h.resolve.return_value = WIN
        return b"command"

    def logged(message):
        if "blocked" in message or "addressed=" in message:
            command_seen.set()

    h.record.side_effect = record
    h.stt.transcribe_pcm.side_effect = ["Click Preview", "stop"]
    h.log.side_effect = logged
    result = h.run(loop=loop)
    h.client.decide_speech.assert_not_called()
    h.sense.assert_not_called()
    h.do.assert_not_called()
    assert result.task.status == ("cancelled" if loop else "blocked")
