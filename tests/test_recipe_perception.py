from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from reflexdive.config import Config, load_config, render_config_toml
from reflexdive.engine import perception as p
from reflexdive.mac import stream
from reflexdive.recipes import slide_catcher, sweeper, watchdog
from reflexdive.types import Candidate, CapturedFrame, Rect, WindowInfo

WIN = WindowInfo(4, 23, "Fixture", "test.id", "Overlay", Rect(8, 9, 100, 100))
RESP = SimpleNamespace(latency_ms=12)
BUTTON = Candidate(
    "c2", 2, "Close", "Button", "ax", Rect(0, 0, 30, 20), Rect(8, 9, 30, 20), 150, 100, object()
)


def frame(color="white"):
    return CapturedFrame(Image.new("RGB", (100, 100), color), WIN.bounds, WIN)


def snap(image, targets=None):
    return p.PerceptionSnapshot(image, targets or [], 0, 0, 0)


@pytest.fixture
def fake(monkeypatch):
    for module in (watchdog, sweeper, slide_catcher):
        monkeypatch.setattr(module, "resolve_target_window", lambda _: WIN)
    monkeypatch.setattr(p, "sense", lambda *a, **kw: snap(frame()))
    camera = Mock()
    monkeypatch.setattr(stream, "WindowStream", Mock(return_value=camera))
    camera.read.side_effect = [stream.StreamFrame(frame(), i, 1, False, i) for i in range(1, 9)]
    return camera


def test_config(tmp_path, monkeypatch):
    path = tmp_path / "config.toml"
    assert not Config().stream_capture and not Config().incremental_ocr
    path.write_text(render_config_toml(Config(stream_capture=True, incremental_ocr=True)))
    assert load_config(path).stream_capture and load_config(path).incremental_ocr
    monkeypatch.setenv("REFLEXDIVE_STREAM_CAPTURE", "0")
    monkeypatch.setenv("REFLEXDIVE_INCREMENTAL_OCR", "0")
    assert not load_config(path).stream_capture and not load_config(path).incremental_ocr


def test_stream_watch_skips_before_ax_ocr_and_periodically_refreshes(fake, monkeypatch):
    client = Mock()
    client.decide_watch.return_value = (False, 0, None, 0, 0, RESP)
    ax = Mock(return_value=[])
    monkeypatch.setattr(p, "collect_window_candidates", ax)
    cache = Mock()
    cache.extract.return_value = []
    monkeypatch.setattr(p, "IncrementalOCR", lambda: cache)
    result = watchdog.run_watch(
        client,
        Config(stream_capture=True, incremental_ocr=True),
        condition="done",
        then_action="open",
        interval=0,
        max_checks=2,
    )
    assert result.skipped_static == 4 and result.checks == 2
    assert fake.read.call_count == 6 and ax.call_count == cache.extract.call_count == 2
    assert [c.kwargs["force"] for c in cache.extract.call_args_list] == [False, True]
    fake.close.assert_called_once()
    cache.reset.assert_called_once()


def test_stream_disabled_once_and_display(fake, monkeypatch):
    cfg = Config(stream_capture=True, incremental_ocr=True)
    capture = Mock(return_value=snap(frame()))
    monkeypatch.setattr(p, "sense", capture)
    for window, once in [(WIN, True), (None, False)]:
        with p.PerceptionSession(window, cfg, once=once, candidates=True, log=print) as session:
            assert not session.active
            session.capture()
            assert capture.call_args.kwargs["collect_candidates"]
    fake.start.assert_not_called()


def test_stream_failure_and_privacy(fake):
    cfg = Config(stream_capture=True, privacy_policies={"fixture": "exclude"})
    with (
        pytest.raises(PermissionError),
        p.PerceptionSession(WIN, cfg, once=False, candidates=False, log=print),
    ):
        pytest.fail()
    fake.start.assert_not_called()
    cfg.privacy_policies.clear()
    fake.start.side_effect = RuntimeError("offline")
    with pytest.raises(RuntimeError), p.PerceptionSession(WIN, cfg, once=False, candidates=False, log=print):
        pytest.fail()
    fake.close.assert_called_once()


def test_session_rechecks_identity_and_invalidates_cache(fake):
    changed = replace(frame(), window=replace(WIN, pid=500))
    fake.read.side_effect = [
        stream.StreamFrame(f, i, i, True, i, True) for i, f in enumerate([frame(), frame(), changed], 1)
    ]
    with p.PerceptionSession(
        WIN, Config(stream_capture=True, incremental_ocr=True), once=False, candidates=True, log=print
    ) as session:
        session.ocr = Mock()
        session.capture()
        session.capture()
        assert session.discontinuous and session.ocr.reset.call_count == 2
        with pytest.raises(p.CaptureError):
            session.capture()
    fake.close.assert_called_once()


def test_catch_orders_frames_and_never_reuses_archive_text(fake, tmp_path, monkeypatch):
    client = Mock()
    client.decide_slide.return_value = (1, 1, "slide", 1, RESP)
    archive = Mock(return_value=[BUTTON])
    monkeypatch.setattr(slide_catcher, "extract_ocr_candidates", archive)
    result = slide_catcher.run_catch(
        client,
        Config(stream_capture=True, incremental_ocr=True),
        out_dir=tmp_path,
        max_checks=1,
        notify=False,
    )
    assert fake.read.call_args.kwargs["ordered"]
    assert result.saved[0].ocr_lines == ["Close"] and archive.call_args.kwargs["accurate"]


def test_sweep_with_changed_pixels_blocks_even_when_mouse_requested(fake, monkeypatch):
    client = Mock()
    client.decide_sweep.return_value = (1, BUTTON, 1, 0, RESP)
    source = Mock()
    source.collect_candidates.return_value = ([BUTTON], 1, 2)
    monkeypatch.setattr(p, "default_source", lambda: source)
    monkeypatch.setattr(p, "sense", Mock(side_effect=[snap(frame()), snap(frame("black"), [BUTTON])]))
    result = sweeper.run_sweep(
        client, Config(stream_capture=True), max_checks=1, show_halo=False, allow_mouse=True
    )
    assert result.detected and not result.dismissed and result.safety.level == "red"


@pytest.mark.parametrize(
    "targets", [[], [BUTTON, BUTTON], [replace(BUTTON, ax_ref=None)], [replace(BUTTON, is_secure=True)]]
)
def test_ambiguous_or_inaccessible_controls_blocked(fake, monkeypatch, targets):
    monkeypatch.setattr(p, "sense", lambda *a, **kw: snap(frame(), targets))
    with p.PerceptionSession(
        WIN, Config(stream_capture=True), once=False, candidates=True, log=print
    ) as session:
        assert session._revalidate(frame(), BUTTON) is None


def test_incremental_only_watch_uses_fresh_ax_handle(monkeypatch, fake):
    client = Mock()
    client.decide_watch.return_value = (True, 1, BUTTON, 1, 0, RESP)
    current = replace(BUTTON, ax_ref=object(), cid="c0", index=0)
    monkeypatch.setattr(p, "sense", Mock(side_effect=[snap(frame()), snap(frame(), [current])]))
    monkeypatch.setattr(p, "collect_window_candidates", lambda window: [BUTTON])
    monkeypatch.setattr(p.IncrementalOCR, "extract", lambda *a, **kw: [])
    actuator = Mock()
    actuator.is_locked.return_value = False
    actuator.click.return_value = (True, "ax_press_background")
    factory = Mock(return_value=actuator)
    monkeypatch.setattr(p, "MacActionActuator", factory)
    result = watchdog.run_watch(
        client,
        Config(incremental_ocr=True),
        condition="done",
        then_action="Close",
        notify=False,
        show_halo=False,
    )
    assert result.action_taken and actuator.click.call_args.args[0].ax_ref is current.ax_ref
    factory.assert_called_once_with(retained_only=True)
    fake.start.assert_not_called()


def test_detect_equal_luminance_status_change():
    from reflexdive.mac.capture import frame_diff_score

    red = Image.new("RGB", (128, 128), (255, 0, 0))
    green = Image.new("RGB", (128, 128), (0, 130, 0))
    assert frame_diff_score(red, green) == 0
    assert frame_diff_score(red, green, color=True) == 1


def test_retained_only_cannot_hit_another_window(monkeypatch):
    import sys

    from reflexdive.mac.ax import press_candidate

    monkeypatch.setattr("reflexdive.mac.ax.desktop_available", lambda: True)

    services = Mock()
    services.AXUIElementCopyAttributeValue.return_value = (0, True)
    services.AXUIElementPerformAction.return_value = 1
    monkeypatch.setitem(sys.modules, "ApplicationServices", services)
    assert not press_candidate(BUTTON, retained_only=True, allow_mouse_fallback=True)[0]
    services.AXUIElementPerformAction.assert_called_once()
    services.AXUIElementCreateSystemWide.assert_not_called()
    services.AXUIElementCopyAttributeValue.return_value = (0, False)
    assert not press_candidate(BUTTON, retained_only=True)[0]
    services.AXUIElementPerformAction.assert_called_once()


def test_continuous_updates_periodically_refresh_ocr(monkeypatch):
    monkeypatch.setattr(p, "collect_window_candidates", lambda window: [])
    with p.PerceptionSession(
        WIN, Config(incremental_ocr=True), once=False, candidates=True, log=print
    ) as session:
        session.ocr = Mock()
        session.ocr.extract.return_value = []
        for _ in range(5):
            session.enrich(snap(frame()))
        assert [c.kwargs["force"] for c in session.ocr.extract.call_args_list] == [False] * 4 + [True]


def test_window_change_during_snapshot_vetoes_decision(fake, monkeypatch):
    changed = replace(frame(), window=replace(WIN, title="changed"))
    monkeypatch.setattr(p, "sense", lambda *a, **kw: snap(changed))
    with p.PerceptionSession(
        WIN, Config(stream_capture=True), once=False, candidates=True, log=print
    ) as session:
        with pytest.raises(p.CaptureError):
            session.enrich(session.capture())


def test_decision_and_click_use_same_snapshot_producer(fake, monkeypatch):
    source = Mock()
    source.collect_candidates.return_value = ([BUTTON], 0, 0)
    monkeypatch.setattr(p, "default_source", lambda: source)
    sensor = Mock(side_effect=[snap(frame((232,) * 3)), snap(frame((233,) * 3), [BUTTON])])
    monkeypatch.setattr(p, "sense", sensor)
    with p.PerceptionSession(
        WIN, Config(stream_capture=True), once=False, candidates=True, log=print
    ) as session:
        first = session.capture()
        session.enrich(first)
        assert first.frame.image.getpixel((0, 0)) == (232,) * 3
        assert fake.read.call_count == 1
        assert session._revalidate(first.frame, BUTTON) is None


@pytest.mark.parametrize("once", [False, True])
def test_default_capture_respects_app_policy_without_feature_flags(monkeypatch, once):
    capture = Mock(return_value=snap(frame()))
    monkeypatch.setattr(p, "sense", capture)
    with (
        pytest.raises(PermissionError),
        p.PerceptionSession(
            WIN, Config(privacy_policies={"fixture": "exclude"}), once=once, candidates=False, log=print
        ) as session,
    ):
        session.capture()
    capture.assert_not_called()


def test_default_capture_rechecks_live_title_before_exposing_new_content(monkeypatch):
    changed = replace(frame(), window=replace(WIN, title="1Password"))
    monkeypatch.setattr(p, "sense", lambda *a, **kw: snap(changed))
    with (
        pytest.raises(PermissionError),
        p.PerceptionSession(WIN, Config(), once=True, candidates=False, log=print) as session,
    ):
        session.capture()


def test_default_click_fails_when_control_changed(monkeypatch):
    monkeypatch.setattr(p, "sense", lambda *a, **kw: snap(frame("red"), [BUTTON]))
    action = Mock(return_value=(True, "ax", None))
    monkeypatch.setattr(p, "execute_safe_click", action)
    with p.PerceptionSession(WIN, Config(), once=True, candidates=True, log=print) as session:
        ok, _, _ = session.click(
            frame(), BUTTON, risk_prob=0, action_text="Close", dry_run=False, allow_mouse=None
        )
    assert not ok and not action.called


@pytest.mark.parametrize(
    "initial,new", [(None, None), (replace(WIN, title="1Password"), WIN), (WIN, replace(WIN, title="bank"))]
)
def test_point_cannot_export_excluded_or_missing_window(monkeypatch, initial, new):
    from reflexdive.engine.session import TaskStopped
    from reflexdive.recipes import point_guide

    monkeypatch.setattr(point_guide, "resolve_target_window", lambda _: initial)
    capture = Mock(return_value=snap(replace(frame(), window=new)))
    monkeypatch.setattr(point_guide, "sense", capture)
    client = Mock()
    with pytest.raises(TaskStopped):
        point_guide.run_point(client, Config(), query="find", window_query="4")
    assert not client.decide_target.called
    if initial != WIN:
        assert not capture.called
