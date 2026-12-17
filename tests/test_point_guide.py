"""Look & Point stays read-only and uses only the selected window and visible controls."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from reflexdive.config import Config
from reflexdive.engine.loop import PerceptionSnapshot
from reflexdive.engine.session import TaskStopped
from reflexdive.recipes import point_guide as point
from reflexdive.types import Candidate, CapturedFrame, Rect, WindowInfo

WIN = WindowInfo(42, 23, "Demo", "org.fixture", "Reports", Rect(50, 60, 480, 300))
BUTTON = Candidate("c0", 0, "导出", "Button", "ax", Rect(30, 30, 80, 36), Rect(80, 90, 80, 36), 150, 160)


@pytest.fixture
def guide(monkeypatch):
    frame = CapturedFrame(Image.new("RGB", (480, 300)), WIN.bounds, WIN)
    h = SimpleNamespace(
        cfg=Config(max_edge=960, use_ocr=True),
        snap=PerceptionSnapshot(frame, [BUTTON], 12, 2, 7),
        resolve=Mock(return_value=WIN),
        model=Mock(),
        overlay=Mock(),
        log=Mock(),
    )
    h.capture = Mock(return_value=h.snap)
    monkeypatch.setattr(point, "resolve_target_window", h.resolve)
    monkeypatch.setattr(point, "sense", h.capture)
    monkeypatch.setattr(point, "show_point_overlay", h.overlay)

    def locate(target=BUTTON, confidence=0.94, **options):
        h.model.decide_target.return_value = (target, confidence, 0.99, 0.01, SimpleNamespace(latency_ms=123))
        return point.run_point(h.model, h.cfg, query="导出按钮", window_query="Reports", log=h.log, **options)

    h.locate = locate
    return h


def test_locate_rechecks_numeric_window_and_places_requested_halo(guide):
    result = guide.locate(seconds=2.75, blocking_halo=True)
    assert result.found and result.target == BUTTON and result.candidate_count == 1
    assert (result.confidence, result.capture_ms, result.reflex_ms) == (0.94, 12, 123)
    assert [c.args[0] for c in guide.resolve.call_args_list] == ["Reports", "42"]
    guide.capture.assert_called_once_with(WIN, max_edge=960, use_ocr=True, collect_candidates=True)
    guide.overlay.assert_called_once_with(
        BUTTON.global_rect, label="Reflex: 导出", seconds=2.75, color="cyan", blocking=True
    )
    assert guide.model.decide_target.call_args.kwargs["goal"].endswith("导出按钮")


def test_explicit_no_halo_is_respected_on_read_only_local_window(guide):
    guide.cfg = Config(backend="mlx", mlx_mode="inprocess", privacy_policies={"Demo": "read_only"})
    result = guide.locate(show_halo=False)
    assert result.found and result.target == BUTTON
    guide.overlay.assert_not_called()


@pytest.mark.parametrize(
    "target,confidence",
    [(None, 1.0), (BUTTON, 0.349), (replace(BUTTON, cid="unknown"), 0.98), (BUTTON, float("nan"))],
)
def test_absent_weak_and_invented_matches_do_not_draw_feedback(guide, target, confidence):
    result = guide.locate(target, confidence)
    assert not result.found and result.target is None
    guide.overlay.assert_not_called()


def test_secure_and_off_window_candidates_never_reach_model_or_halo(guide):
    private = replace(BUTTON, cid="c1", label="PRIVATE", is_secure=True, global_rect=Rect(300, 80, 90, 20))
    secure_role = replace(private, cid="c2", is_secure=False, role="SecureTextField")
    offscreen = replace(BUTTON, cid="c3", global_rect=Rect(590, 90, 60, 20))
    guide.snap.candidates.extend([private, secure_role, offscreen])
    assert not guide.locate(private).found
    assert guide.model.decide_target.call_args.kwargs["candidates"] == [BUTTON]
    assert "PRIVATE" not in str(guide.log.call_args_list)
    guide.overlay.assert_not_called()


@pytest.mark.parametrize("policy", ["exclude", "local_only", "read_only"])
def test_forbidden_remote_point_stops_before_receiving_pixels(guide, policy):
    guide.cfg.privacy_policies = {"org.fixture": policy}
    with pytest.raises(TaskStopped):
        guide.locate()
    guide.capture.assert_not_called()
    guide.model.decide_target.assert_not_called()
    guide.overlay.assert_not_called()


@pytest.mark.parametrize(
    "change",
    [{"bounds": Rect(100, 100, 480, 300)}, {"pid": 24}, {"title": "Different report"}, {"on_screen": False}],
)
def test_window_changed_while_choosing_a_target_never_gets_overlay(guide, change):
    guide.resolve.side_effect = [WIN, replace(WIN, **change)]
    with pytest.raises(TaskStopped):
        guide.locate()
    guide.model.decide_target.assert_called_once()
    guide.overlay.assert_not_called()


def test_post_capture_privacy_transition_blocks_model(guide):
    guide.snap.frame.window = replace(WIN, title="1Password")
    with pytest.raises(TaskStopped):
        guide.locate()
    guide.model.decide_target.assert_not_called()
    guide.overlay.assert_not_called()


def test_ocr_crossing_secure_regions_and_ax_secure_roles_are_filtered(guide):
    field = replace(
        BUTTON, cid="c1", label="Secure input", role="AXSecureTextField", global_rect=Rect(295, 155, 90, 35)
    )
    ocr = replace(
        field,
        cid="c2",
        label="PRIVATE",
        role="VisibleText",
        source="ocr",
        global_rect=Rect(370, 155, 135, 35),
    )
    guide.snap.candidates.extend([field, ocr])
    result = guide.locate(ocr)
    assert guide.model.decide_target.call_args.kwargs["candidates"] == [BUTTON]
    assert not result.found and result.target is None
    guide.overlay.assert_not_called()
