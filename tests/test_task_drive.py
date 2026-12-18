from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from reflexdive.client.planner import PlannedAction, PlannerError
from reflexdive.client.reflex import ReflexError, ReflexResponse
from reflexdive.config import Config
from reflexdive.engine.loop import PerceptionSnapshot
from reflexdive.engine.session import TaskSession
from reflexdive.recipes import dual_brain as d
from reflexdive.types import Candidate, CapturedFrame, Rect, WindowInfo

WIN = WindowInfo(7, 10, "Demo", "test.app", "Reports", Rect(10, 20, 400, 350))
BUTTON = Candidate(
    "c0", 0, "Preview", "Button", "ax", Rect(10, 10, 80, 28), Rect(20, 30, 80, 28), 120, 75, object()
)
OTHER = replace(BUTTON, cid="c1", index=1, label="Next", global_rect=Rect(20, 130, 80, 28))
AREA = replace(
    BUTTON,
    cid="s0",
    label="Document",
    role="ScrollArea",
    local_rect=Rect(0, 0, 400, 350),
    global_rect=WIN.bounds,
)
RISK = ReflexResponse({"risk": {"noul": 0.001}}, 1, "test", {})


def image(color="white", window=WIN):
    return CapturedFrame(Image.new("RGB", (400, 350), color), window.bounds, window)


def shot(color="white", buttons=None, window=WIN):
    return PerceptionSnapshot(image(color, window), [BUTTON, OTHER] if buttons is None else buttons, 0, 0, 0)


def step(action="click", cid="c0", **kw):
    return PlannedAction(action, cid, **kw)


def plan(*steps):
    return list(steps), 10, "codex"


@pytest.fixture
def h(monkeypatch):
    cfg = Config(planner_provider="codex")
    h = SimpleNamespace(
        client=Mock(),
        cfg=cfg,
        planner=Mock(),
        click=Mock(return_value=(True, "ax_press_background")),
        scroll=Mock(return_value=(True, "ax_scroll")),
        snap=shot(),
        areas=[],
        session=TaskSession(4),
    )
    h.client.ask.return_value = RISK
    h.client.decide_target.return_value = (BUTTON, 0.99, 0.01, 0.01, RISK)
    h.client.verify_completion.return_value = (0.99, RISK)
    h.planner.plan.return_value = plan(step())
    monkeypatch.setattr(d, "SlowBrainPlanner", lambda *a, **kw: h.planner)
    monkeypatch.setattr(d, "resolve_target_window", lambda *a, **kw: WIN)
    monkeypatch.setattr(d, "notify_macos", Mock(), raising=False)
    monkeypatch.setattr(d, "show_point_overlay", Mock(), raising=False)
    monkeypatch.setattr(h.session, "wait", lambda *_: h.session.check())
    monkeypatch.setattr(d, "sense", lambda *a, **kw: h.snap, raising=False)
    from reflexdive.engine import perception

    h.capture = Mock(side_effect=lambda *a, **kw: h.snap)
    monkeypatch.setattr(perception, "sense", h.capture)
    monkeypatch.setattr(d, "scroll_containers", lambda *_: h.areas, raising=False)
    monkeypatch.setattr(d, "has_dialog_above", lambda *_: False, raising=False)
    monkeypatch.setattr(d, "scroll_window", h.scroll, raising=False)
    monkeypatch.setattr(
        d,
        "execute_safe_click",
        lambda *a, **kw: (*h.click(*a, **kw), SimpleNamespace(allowed=True)),
        raising=False,
    )

    def run(**options):
        return d.run_do(
            h.client,
            h.cfg,
            goal=options.pop("goal", "Preview the report"),
            window_query="7",
            force_planner=options.pop("force_planner", True),
            show_halo=False,
            **options,
        )

    h.run = run
    return h


def test_done_proposal_must_not_skip_verification(h):
    h.planner.plan.return_value = plan(step("done", ""))
    h.client.verify_completion.return_value = (0.0017, RISK)
    assert not h.run().completed


def test_fast_click_not_a_receipt(h, monkeypatch):
    monkeypatch.setattr(
        d,
        "execute_safe_click",
        Mock(return_value=(True, "ax_press", SimpleNamespace(allowed=True))),
        raising=False,
    )
    h.client.verify_completion.return_value = (0.0017, RISK)
    assert not h.run(force_planner=False).completed


@pytest.mark.parametrize(
    "goal", ["Scroll down a page", "向下滚动", "先找文件，再打开", "Search for books", "Play chess"]
)
def test_complex_requests_go_to_planner(goal):
    assert d.needs_planner(goal)


def test_completed_only_after_action_and_changed_verified_frame(h):
    h.click.side_effect = lambda *a, **k: (setattr(h, "snap", shot("blue")) or True, "ax_press")
    result = h.run(session=h.session)
    assert result.completed and result.turns == 1 and result.action_method == "ax_press"
    assert not h.session.pending and result.evidence
    assert result.public()["status"] == "completed"
    assert h.client.verify_completion.call_args.kwargs["frame"].image.getpixel((0, 0)) == (0, 0, 255)


def test_dry_run_not_delivered_or_complete(h):
    result = h.run(session=h.session, dry_run=True)
    assert result.status == "dry_run" and not result.completed and not result.acted
    assert not h.session.pending and not h.click.called


def test_no_effect_cannot_be_success_even_if_model_agrees(h):
    result = h.run(session=h.session)
    assert result.status == "paused" and not result.completed and h.click.call_count == 1
    assert h.session.pending and not h.session.snapshot()["can_resume"]


def test_click_failure_invalidates_batch(h):
    h.planner.plan.return_value = plan(step(), step("click", "c1"))
    h.click.return_value = (False, "failed")
    result = h.run(session=h.session)
    assert result.status == "paused" and not result.completed and not result.acted
    assert h.click.call_count == 1 and not h.client.verify_completion.called


def test_new_modal_rejects_old_candidate(h):
    h.planner.plan.return_value = plan(step(), step("click", "c1"))
    h.click.side_effect = lambda *a, **k: (
        setattr(h, "snap", shot("blue", [replace(OTHER, label="Delete")])) or True,
        "ax_press",
    )
    h.client.verify_completion.return_value = (0, RISK)
    h.planner.plan.side_effect = [h.planner.plan.return_value, plan(step("clarify", "", reason="New screen"))]
    assert not h.run(session=h.session).completed and h.click.call_count == 1


@pytest.mark.parametrize("change", ["frame", "moved", "duplicate", "secure", "closed", "owner", "overlay"])
def test_change_during_planning_blocks_input(h, monkeypatch, change):
    def changed(**kw):
        if change == "frame":
            h.snap = shot("red")
        if change == "moved":
            h.snap = shot(window=replace(WIN, bounds=Rect(40, 40, 400, 350)))
        if change == "duplicate":
            h.snap = shot(buttons=[BUTTON, BUTTON])
        if change == "secure":
            h.snap = shot(buttons=[replace(BUTTON, is_secure=True)])
        if change == "closed":
            h.snap = shot(window=replace(WIN, on_screen=False))
        if change == "owner":
            h.snap = shot(window=replace(WIN, pid=22))
        if change == "overlay":
            monkeypatch.setattr(d, "has_dialog_above", lambda *_: True)
        return plan(step())

    h.planner.plan.side_effect = changed
    result = h.run(session=h.session)
    assert result.status in ("blocked", "paused") and not h.click.called


@pytest.mark.parametrize("label", ["Delete", "支付", "删除", "发送", "Password", "Subscribe"])
def test_no_model_dispatch_for_obviously_unsafe_target(h, label):
    h.snap = shot(buttons=[replace(BUTTON, label=label)])
    assert h.run(session=h.session).status == "blocked"
    assert not h.client.ask.called and not h.click.called


def test_privacy_precedes_observation(h):
    h.cfg.privacy_policies = {"Demo": "exclude"}
    assert h.run(session=h.session).status == "blocked"
    assert not h.capture.called and not h.planner.plan.called


def test_cancel_while_planning(h):
    def stop(**kw):
        h.session.cancel()
        return plan(step())

    h.planner.plan.side_effect = stop
    assert h.run(session=h.session).status == "cancelled" and not h.click.called


def test_click_verification_outage_never_replays(h):
    h.click.side_effect = lambda *a, **k: (setattr(h, "snap", shot("green")) or True, "ax_press")
    h.client.verify_completion.side_effect = ReflexError("network lost")
    result = h.run(session=h.session)
    assert result.status == "paused" and h.click.call_count == 1
    with pytest.raises(ValueError):
        h.session.resume()


def test_planning_outage_allows_resume_preserving_budget(h):
    h.planner.plan.side_effect = PlannerError("timeout")
    result = h.run(session=h.session)
    assert result.status == "paused" and not h.click.called
    assert h.session.resume().turns == 1


def test_wait_respects_limit(h):
    h.planner.plan.return_value = plan(step("wait", ""))
    h.client.verify_completion.return_value = (0.01, RISK)
    result = h.run(session=h.session)
    assert result.status == "budget_exhausted" and result.turns == 4 and not result.completed


def test_scroll_does_not_confirm_click_goal(h):
    h.areas = [AREA]
    h.planner.plan.side_effect = [plan(step("scroll", "s0", direction="down")), plan(step())]
    h.scroll.side_effect = lambda *a, **k: (setattr(h, "snap", shot("red")) or True, "ax_scroll")
    h.click.side_effect = lambda *a, **k: (setattr(h, "snap", shot("blue")) or True, "ax_press")
    result = h.run(session=h.session, goal="Scroll down and click Preview")
    assert result.completed and result.turns == 2
    assert h.click.call_count == h.scroll.call_count == 1


def test_scroll_boundary_stops_without_click(h):
    h.areas = [AREA]
    h.planner.plan.return_value = plan(step("scroll", "s0", direction="down"))
    h.scroll.return_value = (False, "scroll_boundary")
    assert h.run(session=h.session).status == "paused" and not h.click.called


def test_type_prevent_unrequested_text_and_submit(h, monkeypatch):
    field = replace(BUTTON, role="TextField")
    h.snap = shot(buttons=[field])
    submit = Mock()
    monkeypatch.setattr(d, "set_candidate_text", submit)
    h.planner.plan.return_value = plan(step("type", text="surprise", submit=True))
    assert h.run(goal="Type hello", session=h.session).status == "blocked" and not submit.called


@pytest.mark.parametrize("kind", ["wait", "done"])
def test_explicit_action_needs_a_dispatch_even_if_model_says_complete(h, kind):
    h.planner.plan.return_value = plan(step(kind, ""))
    result = h.run(session=h.session, goal="Click Preview once")
    assert not result.completed and not h.click.called


def test_scroll_then_done_cannot_complete_a_click(h):
    h.areas = [AREA]
    h.planner.plan.side_effect = [plan(step("scroll", "s0", direction="down")), plan(step("done", ""))]
    h.scroll.side_effect = lambda *a, **k: (setattr(h, "snap", shot("red")) or True, "ax_scroll")
    r = h.run(session=h.session, goal="Scroll down and click Preview")
    assert not r.completed and not h.click.called


def test_effectful_step_does_not_repeat_on_background_animation(h):
    h.click.side_effect = lambda *a, **kw: (
        setattr(h, "snap", shot("blue" if h.click.call_count % 2 else "red")) or True,
        "ax_press",
    )
    h.client.verify_completion.return_value = (0.1, RISK)
    r = h.run(session=h.session, goal="Open preview and then confirm it opened")
    assert h.click.call_count == 1 and r.status == "paused" and h.session.pending


def test_scroll_boundary_does_not_clear_previous_unverified_write(h):
    h.areas = [AREA]
    h.click.side_effect = lambda *a, **kw: (setattr(h, "snap", shot("blue")) or True, "ax_press")
    h.client.verify_completion.return_value = (0.1, RISK)
    h.planner.plan.side_effect = [plan(step()), plan(step("scroll", "s0", direction="down"))]
    h.scroll.return_value = False, "scroll_boundary"
    r = h.run(session=h.session, goal="Open preview and scroll down")
    assert not r.completed and h.session.pending and not h.session.snapshot()["can_resume"]


@pytest.mark.parametrize(
    "goal",
    [
        "Check whether export is complete",
        "看看有没有完成",
        "只看，不要点击",
        "Scroll down one page",
        "Please do not click",
    ],
)
def test_inspection_and_scrolling_never_authorize_click(h, goal):
    h.run(session=h.session, goal=goal, force_planner=False)
    assert not h.click.called


@pytest.mark.parametrize(
    "goal,text,submit",
    [
        ("Type red apple in the search field without submitting", "apple", True),
        ("Type red apple in the search field without submitting", "red apple", True),
        ("Type red apple", "apple", False),
        ("Type red apple and press Enter", "red", False),
        ("请在搜索框输入红苹果，不要提交", "红苹果", True),
        ('Type "hello"', "hello\n", False),
    ],
)
def test_text_binding_and_explicit_submission(h, goal, text, submit, monkeypatch):
    field = replace(BUTTON, role="SearchField")
    h.snap = shot(buttons=[field])
    write = Mock(return_value=(True, "ax_set"))
    monkeypatch.setattr(d, "set_candidate_text", write)
    h.planner.plan.return_value = plan(step("type", text=text, submit=submit))
    assert h.run(goal=goal, session=h.session).status == "blocked" and not write.called


def test_field_value_not_in_history_or_public_result(h, monkeypatch):
    field = replace(BUTTON, label="PRIOR_PRIVATE_FIELD_VALUE", role="SearchField")
    h.snap = shot(buttons=[field])
    write = Mock(side_effect=lambda *a, **kw: (setattr(h, "snap", shot("green")) or True, "ax_set"))
    monkeypatch.setattr(d, "set_candidate_text", write)
    h.planner.plan.return_value = plan(step("type", text="private query"))
    result = h.run(goal='Type "private query"', session=h.session)
    assert result.completed and write.call_count == 1
    for text in ("PRIOR_PRIVATE_FIELD_VALUE", "private query"):
        assert text not in str(result.public()) + str(h.session.history)


def test_reverse_direction_blocked_before_motion(h):
    h.areas = [AREA]
    h.planner.plan.return_value = plan(step("scroll", "s0", direction="up"))
    result = h.run(goal="Scroll down", session=h.session)
    assert not h.scroll.called and not result.completed


def test_repeated_scroll_view_stops_before_third_input(h):
    h.areas = [AREA]
    h.planner.plan.side_effect = [
        plan(step("scroll", "s0", direction=d)) for d in ["down", "up", "down", "up"]
    ]
    h.scroll.side_effect = lambda *a, **kw: (
        setattr(h, "snap", shot("blue" if h.scroll.call_count % 2 else "white")) or True,
        "ax_scroll",
    )
    h.client.verify_completion.return_value = (0.01, RISK)
    result = h.run(goal="Find the missing document", session=h.session)
    assert result.status == "paused" and h.scroll.call_count <= 2


def test_preview_evidence_surfaces_actual_date_not_user_text(h):
    row = replace(OTHER, label="December 2026", role="StaticText", global_rect=Rect(25, 30, 160, 24))
    button = replace(BUTTON, global_rect=Rect(210, 30, 100, 24))
    h.snap = shot(buttons=[button, row])
    title = replace(
        row, label="Preview opened · December 2026 · Private label", global_rect=Rect(25, 240, 330, 24)
    )
    h.click.side_effect = lambda *a, **kw: (setattr(h, "snap", shot("green", [title])) or True, "ax_press")
    result = h.run(goal="Open December 2026. Stop when its preview title is visible.", session=h.session)
    assert result.completed and result.evidence.endswith(" | Preview 2026-12")
    assert "Private label" not in str(result.public())


def test_wheel_event_and_unrelated_color_change_are_not_progress(h):
    h.areas = [AREA]
    h.planner.plan.return_value = plan(step("scroll", "s0", direction="down"))
    h.scroll.side_effect = lambda *a, **kw: (setattr(h, "snap", shot("red")) or True, "quartz_scroll")
    result = h.run(goal="Scroll down", session=h.session, foreground=True)
    assert not result.completed and h.scroll.call_count == 1
    assert not h.client.verify_completion.called


def test_only_one_scroll_when_new_visible_rows_confirm_move(h):
    h.areas = [AREA]
    h.planner.plan.return_value = plan(step("scroll", "s0", direction="down"))
    new = replace(OTHER, label="Next paper", role="VisibleText")
    h.scroll.side_effect = lambda *a, **kw: (setattr(h, "snap", shot("red", [new])) or True, "quartz_scroll")
    result = h.run(goal="Scroll down", session=h.session, foreground=True)
    assert result.completed and h.scroll.call_count == 1


def test_direct_scroll_request_cannot_succeed_without_action(h):
    h.planner.plan.return_value = plan(step("done", ""))
    result = h.run(goal="Scroll down one page", session=h.session)
    assert not result.completed and not h.scroll.called


def test_stale_post_scroll_plan_is_discarded_and_replanned_from_new_frame(h):
    h.areas = [AREA]
    h.scroll.side_effect = lambda *a, **kw: (setattr(h, "snap", shot("red")) or True, "ax_scroll")

    def plan_next(**kw):
        if h.planner.plan.call_count == 1:
            return plan(step("scroll", "s0", direction="down"))
        if h.planner.plan.call_count == 2:
            h.snap = shot("blue", [OTHER])
            return plan(step())
        assert kw["frame"].image.getpixel((0, 0)) == (0, 0, 255)
        return plan(step("click", "c1"))

    def click(c, **kw):
        assert c.cid == "c1"
        h.snap = shot("green")
        return True, "ax_press"

    h.planner.plan.side_effect = plan_next
    h.click.side_effect = click
    r = h.run(goal="Scroll down and click the matching button", session=h.session)
    assert r.completed and r.turns == 3 and h.click.call_count == 1
    assert r.public()["reobservations"] == 1
    assert r.public()["reflex_calls"] == 4 and r.public()["planner_calls"] == 3


def test_reobserve_after_scroll_does_not_consume_unbounded_turns_or_cross_windows(h):
    h.areas = [AREA]
    h.scroll.side_effect = lambda *a, **kw: (setattr(h, "snap", shot("red")) or True, "ax_scroll")

    def plan_next(**kw):
        if h.planner.plan.call_count == 1:
            return plan(step("scroll", "s0", direction="down"))
        h.snap = shot("blue" if h.planner.plan.call_count % 2 == 0 else "red")
        return plan(step())

    h.planner.plan.side_effect = plan_next
    r = h.run(goal="Scroll down and click Preview", session=h.session)
    assert not r.completed and r.turns == 3 and r.status == "paused"
    assert h.click.call_count == 0 and h.scroll.call_count == 1


def test_geometry_change_after_scroll_never_restarts_the_plan(h):
    h.areas = [AREA]
    h.scroll.side_effect = lambda *a, **kw: (setattr(h, "snap", shot("red")) or True, "ax_scroll")

    def plan_next(**kw):
        if h.planner.plan.call_count == 1:
            return plan(step("scroll", "s0", direction="down"))
        h.snap = shot("blue", window=replace(WIN, bounds=Rect(20, 10, 400, 350)))
        return plan(step())

    h.planner.plan.side_effect = plan_next
    r = h.run(goal="Scroll down and click Preview", session=h.session)
    assert not r.completed and r.turns == 2 and h.click.call_count == 0


def test_post_scroll_observation_waits_for_native_scroller_fade(h, monkeypatch):
    h.areas = [AREA]
    waits = []
    monkeypatch.setattr(h.session, "wait", lambda duration: waits.append(duration))
    h.planner.plan.side_effect = [plan(step("scroll", "s0", direction="down")), plan(step())]
    h.scroll.side_effect = lambda *a, **kw: (setattr(h, "snap", shot("red")) or True, "ax_scroll")
    h.click.side_effect = lambda *a, **kw: (setattr(h, "snap", shot("blue")) or True, "ax_press")
    assert h.run(goal="Scroll down and click Preview", session=h.session).completed
    assert 0.80 <= waits[0] <= 1.2 and waits[1] < 0.5


@pytest.mark.parametrize(
    "goal,label",
    [
        ("Do not close the window", "Close"),
        ("Don't tap Next", "Next"),
        ("Do NOT select Preview", "Preview"),
        ("不要关闭窗口", "关闭"),
        ("别选择下一步", "下一步"),
        ("不要按下继续", "继续"),
        ("Click Preview", "Next"),
        ("Click Preview once.", "Preview All"),
        ("Click Preview", "Preview 2"),
        ("Click the “See details” button.", "See details in shop"),
        ("点击预览", "下一步"),
        ("点击“预览”按钮。", "预览全部"),
        ("Click Preview then click Next", "Next"),
        ("请点击预览然后点击下一步", "下一步"),
        ('Type "click Preview"', "Preview"),
    ],
)
@pytest.mark.parametrize("force", [True, False])
def test_named_and_negated_controls_cannot_be_replaced_by_the_model(h, goal, label, force):
    bad = replace(BUTTON, label=label)
    h.snap = shot(buttons=[bad])
    h.client.decide_target.return_value = (bad, 0.99, 0.001, 0.01, RISK)
    result = h.run(goal=goal, session=h.session, force_planner=force)
    assert not result.completed and not h.click.called and not h.session.pending


@pytest.mark.parametrize(
    "goal", ["Do not scroll down", "不要向下滚动", "Don't scroll, just read", "只看，禁止滚动"]
)
def test_explicit_no_scroll_never_changes_the_view(h, goal):
    h.areas = [AREA]
    h.planner.plan.return_value = plan(step("scroll", "s0", direction="down"))
    result = h.run(goal=goal, session=h.session)
    assert not h.scroll.called and not result.completed


@pytest.mark.parametrize(
    "goal,first,second",
    [
        ("Click Preview then click Next", "Preview", "Next"),
        ("Click the “See details” button, then click Next once.", "See details", "Next"),
        ("请点击预览然后点击下一步", "预览", "下一步"),
        ("点击“预览”按钮，然后点击「下一步」。", "预览", "下一步"),
    ],
)
def test_all_named_clicks_require_distinct_receipts_even_when_verifier_agrees(h, goal, first, second):
    buttons = [replace(BUTTON, label=first), replace(OTHER, label=second)]
    h.snap = shot(buttons=buttons)
    h.planner.plan.side_effect = [plan(step()), plan(step("click", "c1"))]

    def click(c, **kw):
        h.snap = shot("blue" if c.cid == "c0" else "red", buttons)
        return True, "ax_press"

    h.click.side_effect = click
    result = h.run(goal=goal, session=h.session)
    assert result.completed and result.turns == 2
    assert [call.args[0].label for call in h.click.call_args_list] == [first, second]


def test_wrong_second_click_rejected_before_dispatch(h):
    h.planner.plan.side_effect = [plan(step()), plan(step("click", "c1"))]
    h.click.side_effect = lambda *a, **kw: (setattr(h, "snap", shot("blue")) or True, "ax_press")
    result = h.run(goal="Click Preview then click Finish", session=h.session)
    assert not result.completed and h.click.call_count == 1 and h.session.pending


def test_no_early_click_before_requested_scroll(h):
    result = h.run(goal="Scroll down and click Preview", session=h.session)
    assert not result.completed and not h.click.called


def test_press_enter_in_a_search_is_one_submit_not_an_additional_click(h, monkeypatch):
    h.snap = shot(buttons=[replace(BUTTON, role="SearchField", label="Search")])
    write = Mock(side_effect=lambda *a, **kw: (setattr(h, "snap", shot("blue")) or True, "ax_set"))
    monkeypatch.setattr(d, "set_candidate_text", write)
    h.planner.plan.side_effect = [plan(step("type", text="red apple", submit=True)), plan(step())]
    result = h.run(goal='Search for "red apple" and press Enter', session=h.session)
    assert result.completed and write.call_count == 1 and not h.click.called


def test_screen_recording_permission_error_blocks_task_without_retry_loop(h):
    from reflexdive.mac.capture import SCREEN_RECORDING_PERMISSION_MSG, ScreenRecordingPermissionError

    h.capture.side_effect = ScreenRecordingPermissionError(SCREEN_RECORDING_PERMISSION_MSG)
    result = h.run(goal="你好", session=h.session)
    assert not result.completed
    assert result.status == "blocked"
    assert result.stopped_by_safety
    assert result.turns == 1
    assert result.notes == SCREEN_RECORDING_PERMISSION_MSG
    assert not h.session.snapshot()["can_resume"]
    assert not h.client.decide_target.called
    assert not h.planner.plan.called
