import sys
import time
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PIL import Image

from reflexdive.mac import stream as mod
from reflexdive.types import CapturedFrame, Rect, WindowInfo


@pytest.fixture
def target():
    return WindowInfo(35, 99, "Test", "org.test", "Sample", Rect(4, 5, 64, 40))


@pytest.fixture
def session(target, monkeypatch):
    monkeypatch.setattr(mod, "_live", lambda window: (window, 1))
    monkeypatch.setattr(mod.WindowStream, "_open", lambda self: None)
    return mod.WindowStream(target).start()


def test_ring_order_and_gap(session):
    now = time.monotonic()
    image = Image.new("RGB", (64, 40))
    for i in range(6):
        session._publish(image, now - 0.6 + i * 0.08, 1)
    assert len(session._frames) == 4
    first = session.read(ordered=True)
    assert first.seq == 3 and first.gap
    assert not session.read(3, ordered=True).gap
    for ts, gen in [(now - 0.4, 1), (now - 10, 1), (now, 0), (now + 10, 1)]:
        session._publish(image, ts, gen)
    session._publish(image.resize((10, 10)), now, 1)
    assert session.read(5, ordered=True).seq == 6
    session.close()
    session.close()
    assert not session._frames
    with pytest.raises(mod.CaptureError):
        session.read()


def test_geometry_invalidation_and_stale_fallback(session, monkeypatch):
    moved = replace(session.window, bounds=Rect(80, 5, 64, 40))
    frame = CapturedFrame(Image.new("RGB", (64, 40)), moved.bounds, moved)
    session._publish(frame.image, time.monotonic(), 1)
    monkeypatch.setattr(mod, "_live", lambda window: (moved, 1))
    monkeypatch.setattr(mod.capture, "capture_window", lambda window, max_edge: frame)
    item = session.read()
    assert item.frame.window == moved and item.generation == 2
    assert item.fallback and item.gap and item.seq == 2
    session._publish(frame.image, time.monotonic(), 1)
    assert not session._frames
    session._publish(frame.image, time.monotonic(), 2)
    assert not session.read(2, ordered=True).fallback
    monkeypatch.setattr(mod, "_MAX_AGE", 0)
    assert session.read(2, ordered=True).fallback


def test_changed_during_screenshot(session, monkeypatch):
    def snap(window, max_edge):
        return CapturedFrame(Image.new("RGB", (4, 5)), Rect(4, 5, 4, 5), window)

    monkeypatch.setattr(mod.capture, "capture_window", snap)
    with pytest.raises(mod.CaptureError, match="changed"):
        session.read()
    assert session._closed


def test_pixel_budget_and_startup_error(session, monkeypatch):
    def fail():
        raise RuntimeError()

    monkeypatch.setattr(session, "_open", fail)
    session._reset(replace(session.window, bounds=Rect(0, 0, 3000, 3000)), 1)
    assert session._generation == 3 and session._stream is None
    session.max_edge = 4096
    session._reset(replace(session.window, bounds=Rect(0, 0, 4096, 4096)), 1)
    assert session._generation == 4


def test_identity_and_permission(target, monkeypatch):
    row = dict(
        kCGWindowOwnerPID=target.pid,
        kCGWindowNumber=35,
        kCGWindowBounds=dict(X=4, Y=5, Width=64, Height=40),
        kCGWindowIsOnscreen=True,
        kCGWindowName="Next",
    )
    monkeypatch.setitem(
        sys.modules,
        "Quartz",
        SimpleNamespace(
            CGSessionCopyCurrentDictionary=lambda: {"kCGSessionOnConsoleKey": True},
            kCGWindowListOptionIncludingWindow=1,
            CGWindowListCopyWindowInfo=lambda *args: [row],
        ),
    )
    monkeypatch.setattr(mod.capture, "screen_recording_granted", lambda: True)
    monkeypatch.setattr(mod.capture, "primary_display_bounds", lambda: (None, 2))
    assert mod._live(target) == (replace(target, title="Next"), 2)
    row["kCGWindowIsOnscreen"] = False
    with pytest.raises(mod.CaptureError, match="observable"):
        mod._live(target)
    row["kCGWindowOwnerPID"] = 40
    with pytest.raises(mod.CaptureError, match="owner"):
        mod._live(target)
    monkeypatch.setattr(mod.capture, "screen_recording_granted", lambda: False)
    with pytest.raises(mod.CaptureError, match="permission"):
        mod._live(target)


def test_stream_lifecycle(target, monkeypatch):
    for name in ("Quartz", "CoreMedia", "ScreenCaptureKit"):
        monkeypatch.setitem(sys.modules, name, MagicMock())
    monkeypatch.setattr(mod, "_live", lambda window: (window, 1))
    native = MagicMock()
    native.windowID.return_value = target.window_id
    native.owningApplication.return_value.processID.return_value = target.pid
    monkeypatch.setattr(
        mod.capture, "_get_shareable_content", lambda: SimpleNamespace(windows=lambda: [native])
    )
    output = SimpleNamespace()
    monkeypatch.setattr(
        mod, "_output_class", lambda: SimpleNamespace(alloc=lambda: SimpleNamespace(init=lambda: output))
    )
    stream = (
        sys.modules["ScreenCaptureKit"].SCStream.alloc().initWithFilter_configuration_delegate_.return_value
    )
    stream.addStreamOutput_type_sampleHandlerQueue_error_.return_value = (True, None)
    stream.startCaptureWithCompletionHandler_.side_effect = lambda cb: cb(None)
    stream.stopCaptureWithCompletionHandler_.side_effect = lambda cb: cb(None)
    session = mod.WindowStream(target).start()
    output.publish(Image.new("RGB", (64, 40)), time.monotonic())

    def publish_new(ready, timeout):
        assert not ready()
        output.publish(Image.new("RGB", (64, 40), "red"), time.monotonic())
        assert ready()

    monkeypatch.setattr(session._cv, "wait_for", publish_new)
    latest = session.read()
    assert not latest.fallback and not latest.gap and latest.seq == 2
    assert latest.frame.image.getpixel((0, 0)) == (255, 0, 0)
    late_callback = output.publish
    session.close()
    late_callback(Image.new("RGB", (64, 40)), time.monotonic())
    stream.stopCaptureWithCompletionHandler_.assert_called_once()
    output.publish(None, None)
    assert not session._frames


@pytest.mark.skipif(sys.platform != "darwin", reason="Quartz")
def test_native_copy_and_registration():
    import Quartz as Q

    _, px = Q.CVPixelBufferCreate(None, 30, 30, Q.kCVPixelFormatType_32BGRA, None, None)
    assert mod._copy_pixels(px).size == (30, 30)
    assert mod._output_class().alloc().init() is not None


def test_title_changed_during_wait(session, monkeypatch):
    prev = session.window
    next_window = replace(prev, title="Updated")
    live = iter([prev, next_window, next_window])
    monkeypatch.setattr(mod, "_live", lambda window: (next(live), 1))
    monkeypatch.setattr(
        mod.capture,
        "capture_window",
        lambda window, max_edge: CapturedFrame(Image.new("RGB", (64, 40)), window.bounds, window),
    )
    session._publish(Image.new("RGB", (64, 40)), time.monotonic(), 1)
    item = session.read()
    assert item.frame.window == next_window and item.generation == 2 and item.fallback


def test_fallback_discards_transient_geometry(session, monkeypatch):
    win = session.window
    good = CapturedFrame(Image.new("RGB", (64, 40)), win.bounds, win)
    frames = iter([replace(good, bounds=Rect(9, 8, 64, 40)), good])
    monkeypatch.setattr(mod.capture, "capture_window", lambda window, max_edge: next(frames))
    result = session.read()
    assert result.generation == 2 and result.frame is good and result.gap


def _no_callback():
    mod.capture._wait_completion(lambda callback: None, timeout=0)


def test_latest_frame_timeout_recovers_once_with_fresh_pixels_and_audio(session, monkeypatch):
    before = session._generation
    session._audio_chunks.append((time.monotonic(), b"old"))
    fresh = CapturedFrame(Image.new("RGB", (64, 40), "blue"), session.window.bounds, session.window)
    calls = []

    def screenshot(window, max_edge):
        calls.append(window.window_id)
        if len(calls) == 1:
            _no_callback()
        return fresh

    monkeypatch.setattr(mod.capture, "capture_window", screenshot)
    result = session.read()
    assert calls == [35, 35]
    assert not session._closed and result.gap and result.fallback
    assert result.generation > before and result.frame is fresh and not session._audio_chunks
    session._publish(fresh.image, time.monotonic(), before)
    assert not session._frames
    session._publish(fresh.image, time.monotonic(), result.generation)
    assert session.read(result.seq, ordered=True).seq == result.seq + 1


@pytest.mark.parametrize("ordered,expected", [(True, 1), (False, 2)])
def test_timeout_budget_and_history(session, monkeypatch, ordered, expected):
    capture_one = MagicMock(side_effect=lambda *a, **kw: _no_callback())
    monkeypatch.setattr(mod.capture, "capture_window", capture_one)
    with pytest.raises(mod.CaptureError, match="timed out"):
        session.read(ordered=ordered)
    assert session._closed and capture_one.call_count == expected


@pytest.mark.parametrize("condition", ["permission", "title", "owner", "stop", "unknown"])
def test_timeout_never_follows_another_window(session, monkeypatch, condition):
    previous = session.window

    def screenshot(window, max_edge):
        if condition == "permission":
            raise mod.ScreenRecordingPermissionError("denied")
        if condition == "unknown":
            raise mod.CaptureError("unexpected")
        if condition == "stop":
            session.close()
        if condition == "title":
            monkeypatch.setattr(mod, "_live", lambda w: (replace(w, title="Another"), 1))
        if condition == "owner":
            monkeypatch.setattr(mod, "_live", lambda w: (replace(w, pid=867), 1))
        _no_callback()

    sample = MagicMock(side_effect=screenshot)
    monkeypatch.setattr(mod.capture, "capture_window", sample)
    with pytest.raises(mod.CaptureError):
        session.read()
    assert session._closed and sample.call_count == 1 and session.window == previous


@pytest.mark.parametrize(
    "error",
    [
        mod.ScreenRecordingPermissionError("denied"),
        mod.CaptureError("TCC -3801"),
    ],
)
def test_permission_refusal_does_not_trigger_screenshot(session, monkeypatch, error):
    sample = MagicMock()
    monkeypatch.setattr(mod.capture, "capture_window", sample)
    monkeypatch.setattr(session, "_open", MagicMock(side_effect=error))
    session._scale = None
    with pytest.raises(mod.ScreenRecordingPermissionError):
        session.start()
    assert session._closed
    sample.assert_not_called()
