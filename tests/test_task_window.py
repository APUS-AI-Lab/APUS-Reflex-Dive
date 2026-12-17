"""Single-window evidence checks with synthetic AX and OCR rows only."""

from dataclasses import replace

import pytest
from PIL import Image

from reflexdive.engine import task_window as tw
from reflexdive.engine.loop import PerceptionSnapshot
from reflexdive.engine.session import TaskStopped
from reflexdive.types import Candidate, CapturedFrame, Rect, WindowInfo

WIN = WindowInfo(9, 18, "Demo", "test.demo", "Library", Rect(0, 0, 800, 420))


def control(i, label, x=560, y=50, role="Button", secure=False):
    r = Rect(x, y, 120, 30)
    source = "ocr" if role == "VisibleText" else "ax"
    return Candidate(
        f"c{i}", i, label, role, source, r, r, 500, 500, None if source == "ocr" else object(), secure
    )


def row(i, text, button="Preview", role="Button", label_role="StaticText"):
    y = 50 + i * 60
    return [control(i * 2, button, y=y, role=role), control(i * 2 + 1, text, x=100, y=y, role=label_role)]


def shot(*candidates, window=WIN, color="white"):
    frame = CapturedFrame(Image.new("RGB", (80, 42), color), window.bounds, window)
    return PerceptionSnapshot(frame, list(candidates), 0, 0, 0)


@pytest.mark.parametrize(
    "goal,wrong,right",
    [
        ("Preview December 2026", "March 2026", "Dec. 2026"),
        ("打开 2026 年 12 月报告", "2025 年 12 月", "2026 年十二月"),
        ("预览二〇二六年三月报告", "2026 年四月", "March 2026"),
        ("Open 2026-03", "2026/4", "2026 年 3 月"),
        ("Find Sep 2026", "08/2026", "2026-09"),
        ("Open report INV-583", "INV-581", "inv-583"),
        ("Open ID: 4578", "ID: 4579", "ID: 4578"),
        ("预览文档 AC-2026-12-A", "AC-2026-12-B", "AC-2026-12-A"),
    ],
)
def test_refuses_a_conflicting_detail_even_on_the_only_row(goal, wrong, right):
    candidates = row(0, wrong)
    with pytest.raises(TaskStopped):
        tw.match_goal_details(goal, candidates[0], candidates)
    candidates = row(0, right)
    tw.match_goal_details(goal, candidates[0], candidates)


@pytest.mark.parametrize("role", ["Button", "AXButton", "Link", "StaticText", "VisibleText"])
def test_direct_target_label_is_checked_for_ax_and_ocr(role):
    target = control(2, "December 2025", role=role)
    with pytest.raises(TaskStopped):
        tw.match_goal_details("Preview December 2026", target, [target])


def test_same_month_two_years_requires_clarification_but_different_month_does_not():
    candidates = row(0, "December 2025") + row(1, "December 2026") + row(2, "October 2025")
    with pytest.raises(TaskStopped):
        tw.match_goal_details("Preview December", candidates[0], candidates)
    tw.match_goal_details("Preview December 2026", candidates[2], candidates)
    tw.match_goal_details("Preview October", candidates[4], candidates)
    with pytest.raises(TaskStopped):
        tw.match_goal_details("Preview October 2025", candidates[0], candidates)


def test_same_month_two_documents_require_disambiguating_identifier():
    candidates = row(0, "Dec 2026 · BOOK-11") + row(1, "Dec 2026 · BOOK-12")
    with pytest.raises(TaskStopped):
        tw.match_goal_details("Preview December 2026", candidates[0], candidates)
    tw.match_goal_details("Open BOOK-12", candidates[2], candidates)


def test_row_description_is_scoped_to_the_control_and_strips_secure_data_and_handles():
    first = row(0, "December", label_role="VisibleText")
    year = control(2, "2026", x=270, role="AXStaticText")
    secret = control(3, "PRIVATE", x=410, role="StaticText", secure=True)
    secure_role = control(4, "FIELD_SECRET", x=410, y=150, role="AXSecureTextField")
    other = control(5, "2024", x=100, y=115, role="VisibleText")
    candidates = first + [year, secret, secure_role, other]
    exposed = tw.describe_rows(candidates)
    assert "December" in exposed[0].label and "2026" in exposed[0].label
    assert "2024" not in exposed[0].label
    assert all(not c.ax_ref and "PRIVATE" not in c.label and "FIELD_SECRET" not in c.label for c in exposed)
    assert first[0].label == "Preview" and first[0].ax_ref is not None


def test_side_by_side_panes_do_not_share_labels():
    left = control(0, "Preview", x=210)
    right = control(1, "Preview", x=620)
    cells = [
        left,
        right,
        control(2, "March 2026", x=60, role="Label"),
        control(3, "June 2025", x=350, role="Text"),
    ]
    described = tw.describe_rows(cells)
    assert "2026" in described[0].label and "2025" not in described[0].label
    assert "2025" in described[1].label and "2026" not in described[1].label


@pytest.mark.parametrize("role", ["VisibleText", "StaticText", "AXStaticText"])
def test_result_checks_new_preview_headers_only(role):
    goal = "Open the May 2026 report"
    old = control(2, "Preview opened · April 2025", role=role)
    new = control(3, "已打开预览 · 2026 年 4 月", role=role)
    before = shot(old)
    with pytest.raises(TaskStopped):
        tw.check_result_details(goal, before, shot(new))
    tw.check_result_details(goal, before, shot(old, control(4, "April 2025", role=role)))
    tw.check_result_details(goal, before, shot(control(3, "Preview opened · May 2026", role=role)))
    tw.check_result_details("Scroll the list", before, shot(new))


def test_result_checks_document_id_in_changed_window_title():
    with pytest.raises(TaskStopped):
        tw.check_result_details("Preview QA-710", shot(), shot(window=replace(WIN, title="Preview — QA-711")))
    tw.check_result_details("Preview QA-710", shot(), shot(window=replace(WIN, title="Preview — QA-710")))


def test_navigation_other_apps_and_scroll_are_not_document_controls():
    for target in (control(0, "Next"), control(2, "2025 inbox", role="ScrollArea")):
        tw.match_goal_details("Find March 2026", target, [target])
    items = row(0, "March 2026") + row(1, "March 2025")
    next_button = control(7, "Next", y=320)
    tw.match_goal_details("Click Next", next_button, [*items, next_button])
    tw.check_result_details(
        "Find March 2026", shot(), shot(control(6, "December 2025 Preview", role="Button"))
    )


def test_dialog_above_and_observation_identity(monkeypatch):
    sibling = replace(WIN, window_id=12)
    monkeypatch.setattr(tw, "list_windows", lambda **kw: [sibling, WIN])
    assert tw.has_dialog_above(WIN)
    monkeypatch.setattr(tw, "list_windows", lambda **kw: [replace(sibling, pid=99), WIN])
    assert not tw.has_dialog_above(WIN)
    monkeypatch.setattr(tw, "list_windows", lambda **kw: [])
    assert tw.has_dialog_above(WIN)
    assert tw.same_view(shot(), shot()) and not tw.same_view(shot(), shot(color="blue"))


def test_revalidation_needs_unique_accessible_visible_control():
    original = control(0, "Preview")
    current = replace(original, cid="c8", ax_ref=object())
    assert tw.fresh_candidate(original, shot(current)) is current
    for group in (
        [current, current],
        [],
        [replace(current, ax_ref=None)],
        [replace(current, is_secure=True)],
    ):
        with pytest.raises(TaskStopped):
            tw.fresh_candidate(original, shot(*group))
    offscreen = control(0, "Preview", x=810)
    with pytest.raises(TaskStopped):
        tw.fresh_candidate(offscreen, shot(offscreen))


def test_unresolved_document_and_duplicate_rows_require_clarification():
    for cells in (
        row(0, "Annual report"),
        row(0, "March 2026") + row(1, "March 2026"),
    ):
        with pytest.raises(TaskStopped):
            tw.match_goal_details("Open March 2026", cells[0], cells)
    cells = row(0, "March 2026")
    with pytest.raises(TaskStopped):
        tw.match_goal_details("Preview March 2026 document INV-55", cells[0], cells)


def test_may_as_a_modal_does_not_authorize_opening_the_wrong_month():
    cells = row(0, "May 2026")
    with pytest.raises(TaskStopped):
        tw.match_goal_details("May I open December 2026?", cells[0], cells)


def test_ocr_overlay_on_secure_field_is_not_planning_context_or_actionable():
    hidden = control(1, "Hidden", x=100, role="SecureTextField")
    text = control(2, "PRIVATE", x=100, role="VisibleText")
    cells = [control(0, "Preview"), hidden, text]
    assert [c.label for c in tw.describe_rows(cells)] == ["Preview"]
    with pytest.raises(TaskStopped):
        tw.match_goal_details("Click Preview", text, cells)


def test_split_ocr_header_changes_identifier_without_repeating_the_title():
    label = control(0, "Preview opened", x=10, role="VisibleText")
    old = control(1, "INV-578", x=210, role="VisibleText")
    new = replace(old, label="INV-579")
    with pytest.raises(TaskStopped):
        tw.check_result_details("Open INV-578", shot(label, old), shot(label, new))
    tw.check_result_details(
        "Open INV-578", shot(label, old), shot(label, replace(new, global_rect=Rect(210, 170, 120, 28)))
    )


def test_single_right_hand_date_is_bound_to_control():
    cells = [
        control(0, "Preview", x=10, role="VisibleText"),
        control(1, "Apr 2026", x=230, role="VisibleText"),
    ]
    with pytest.raises(TaskStopped):
        tw.match_goal_details("Open December 2026", cells[0], cells)


def test_ocr_line_crossing_a_secure_field_is_not_forwarded():
    field = control(1, "Password", x=100, role="AXSecureTextField")
    line = replace(control(2, "PRIVATE", role="VisibleText"), global_rect=Rect(190, 50, 280, 30))
    assert tw.describe_rows([field, line]) == []
    with pytest.raises(TaskStopped):
        tw.match_goal_details("Click Preview", field, [field, line])


def test_surrounding_rows_do_not_override_an_explicit_document_id():
    cells = row(0, "May 2026 · QA-2026-05-A") + row(1, "May 2026 · QA-2026-05-B")
    tw.match_goal_details("Open QA-2026-05-B", cells[2], cells)
    with pytest.raises(TaskStopped):
        tw.match_goal_details("Open QA-2026-05-B", cells[0], cells)


def test_preview_receipt_uses_only_new_matching_month_not_unrelated_content():
    goal = "Open the December 2026 report. Stop when the preview title is visible."
    title = control(3, "Preview opened · December 2026 · Internal payroll note", role="StaticText")
    assert tw.check_result_details(goal, shot(), shot(title)) == "Preview 2026-12"
    with pytest.raises(TaskStopped):
        tw.check_result_details(goal, shot(title), shot(title))
    with pytest.raises(TaskStopped):
        tw.check_result_details(goal, shot(), shot(control(4, "December 2026", role="StaticText")))


def test_new_preview_requires_chinese_date_confirmation():
    title = control(0, "已打开预览 · 2026 年 2 月 · 工作资料", role="VisibleText")
    assert (
        tw.check_result_details("打开 2026 年 2 月的报告，看到预览标题后停止", shot(), shot(title))
        == "Preview 2026-02"
    )
